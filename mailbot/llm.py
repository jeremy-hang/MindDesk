"""大模型调用（OpenAI 兼容接口 / Anthropic 接口），支持工具调用。

内部统一使用 OpenAI 风格的消息格式：
  {"role": "system"|"user"|"assistant"|"tool", "content": str, "tool_calls": [...], "tool_call_id": str}
"""
import http.client
import json
import socket
import ssl
import time
import urllib.error
import urllib.request


class LLMError(Exception):
    def __init__(self, msg, again=False):
        super().__init__(msg)
        self.again = again


def ready(ai: dict) -> bool:
    return bool(ai and ai.get("enabled") and ai.get("base_url") and ai.get("api_key") and ai.get("model"))


RETRY_WAIT = (1, 3)                    # 连接被断开、服务器忙时，隔几秒自动再试


def _post(url, headers, payload, timeout):
    """发一次请求。断线、服务器忙（429 / 5xx）这类过一会就好的问题自动再试两次；等太久超时和参数错误不重试。"""
    for i in range(len(RETRY_WAIT) + 1):
        try:
            return _post_once(url, headers, payload, timeout)
        except LLMError as e:
            if i == len(RETRY_WAIT) or not e.again:
                raise
        time.sleep(RETRY_WAIT[i])


def _post_once(url, headers, payload, timeout):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        raise LLMError(f"模型接口返回 {e.code}：{body}", again=e.code in (429, 500, 502, 503, 504, 529))
    except (socket.timeout, TimeoutError):
        raise LLMError("模型太久没有回答（timed out），请稍后再试")
    except (urllib.error.URLError, ConnectionError, http.client.HTTPException, ssl.SSLError) as e:
        why = getattr(e, "reason", None) or e
        raise LLMError(f"连不上模型接口：{why}", again=not isinstance(why, (socket.timeout, TimeoutError, ssl.SSLCertVerificationError)))
    except ValueError:
        raise LLMError("模型接口返回的不是有效数据，可能连接中途断开", again=True)


def chat(ai: dict, messages: list, tools: list = None, max_tokens: int = 2000, temperature: float = 0.2, effort: str = None) -> dict:
    """返回 {"content": str, "tool_calls": [{"id", "name", "arguments": dict}]}"""
    if ai.get("lang") not in (None, "", "zh"):              # 界面不是中文：AI 说给用户听的话也换语言；JSON 的字段名和固定取值不能变
        messages = [{"role": "system", "content": f"Write everything the user will read in this language: {ai['lang']}. For email text, use the language of the email thread unless the user asks "
                     "otherwise. Keep JSON keys and the fixed option values exactly as specified below."}] + messages
    base = ai["base_url"].rstrip("/")
    timeout = max(int(ai.get("timeout", 60) or 60), 150)   # 推理型模型写长回复常超过 1 分钟
    if effort:
        timeout = max(timeout, 300)                        # 长文写作：额度给得多，等得也久一点
    if ai.get("api_type") == "anthropic":
        return _chat_anthropic(ai, base, messages, tools, max_tokens, temperature, timeout)
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + ai["api_key"]}
    # 推理类模型（会先输出思考过程）的思考也计入 max_tokens，额度给足，避免正式回答被截空
    payload = {"model": ai["model"], "messages": messages, "temperature": temperature,
               "max_tokens": max(max_tokens, 6000)}
    if tools:
        payload["tools"] = [{"type": "function", "function": t} for t in tools]
    if effort:                       # 推理类模型：长文写作时让它少想一点，免得思考把额度用完、正文被截空
        payload["reasoning_effort"] = effort
    try:
        data = _post(url, headers, payload, timeout)
    except LLMError as e:
        if not effort or "400" not in str(e)[:20]:
            raise
        payload.pop("reasoning_effort", None)   # 这个接口不认这个参数：去掉再试
        data = _post(url, headers, payload, timeout)
    try:
        msg = data["choices"][0]["message"]
    except Exception:
        raise LLMError("模型返回格式无法识别：" + json.dumps(data, ensure_ascii=False)[:200])
    if not msg.get("content") and not msg.get("tool_calls") and data["choices"][0].get("finish_reason") == "length":
        raise LLMError("模型的思考过程太长，回答被截断了，请换一个模型或稍后重试")
    calls = []
    for c in msg.get("tool_calls") or []:
        fn = c.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            args = {}
        calls.append({"id": c.get("id") or fn.get("name"), "name": fn.get("name"), "arguments": args})
    return {"content": msg.get("content") or "", "tool_calls": calls}


def _chat_anthropic(ai, base, messages, tools, max_tokens, temperature, timeout):
    url = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    headers = {"Content-Type": "application/json", "x-api-key": ai["api_key"], "anthropic-version": "2023-06-01"}
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    conv = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "tool":
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
            if conv and conv[-1]["role"] == "user" and isinstance(conv[-1]["content"], list):
                conv[-1]["content"].append(block)
            else:
                conv.append({"role": "user", "content": [block]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            for c in m["tool_calls"]:
                blocks.append({"type": "tool_use", "id": c["id"], "name": c["function"]["name"],
                               "input": json.loads(c["function"]["arguments"] or "{}")})
            conv.append({"role": "assistant", "content": blocks})
        else:
            conv.append({"role": m["role"], "content": m["content"]})
    payload = {"model": ai["model"], "max_tokens": max(max_tokens, 4000), "temperature": temperature, "messages": conv}
    if system:
        payload["system"] = system
    if tools:
        payload["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                            for t in tools]
    data = _post(url, headers, payload, timeout)
    text, calls = "", []
    for b in data.get("content", []):
        if b.get("type") == "text":
            text += b.get("text", "")
        elif b.get("type") == "tool_use":
            calls.append({"id": b["id"], "name": b["name"], "arguments": b.get("input") or {}})
    return {"content": text, "tool_calls": calls}


def complete(ai: dict, prompt: str, system: str = None, max_tokens: int = 1200, effort: str = None, retries: int = 0) -> str:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    for i in range(retries + 1):
        try:
            return chat(ai, msgs, max_tokens=max_tokens, effort=effort)["content"]
        except Exception as e:           # 推理被截断、超时：再试一次（断线在 _post 里已经重试过）
            if i >= retries or not ("截断" in str(e) or "timed out" in str(e)):
                raise


def ask_json(ai: dict, ask, system: str = None, max_tokens: int = 1200, effort: str = None, retries: int = 0) -> dict:
    """问 AI 要一份 JSON。ask 是一段提示词或整组消息。AI 偶尔会把格式写坏：自动再问一次，不让用户自己重发。
    全项目要 JSON 都走这里，不要自己拼「complete + parse_json」。"""
    for i in (0, 1):
        raw = complete(ai, ask, system=system, max_tokens=max_tokens, effort=effort, retries=retries) if isinstance(ask, str) \
            else chat(ai, ask, max_tokens=max_tokens, effort=effort)["content"]
        try:
            return parse_json(raw)
        except LLMError:
            if i:
                raise


def parse_json(raw: str) -> dict:
    """从模型回复里稳妥地取出 JSON 对象（兼容 ```json 代码块、前后多余文字）。"""
    import re
    txt = (raw or "").strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
    start = txt.find("{")
    if start < 0:
        raise LLMError("AI 返回的内容格式不对，请再试一次")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(txt)):
        c = txt[i]
        if in_str:                       # 字符串里：\" 是转义的引号，不算字符串结束
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(txt[start:i + 1], strict=False)      # 正文里直接换行也能读
                except Exception:
                    break
    try:
        return json.loads(txt[start:txt.rfind("}") + 1], strict=False)
    except Exception:
        raise LLMError("AI 返回的内容格式不对（可能被截断），请再试一次")
