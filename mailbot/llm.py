"""大模型调用（OpenAI 兼容接口 / Anthropic 接口），支持工具调用。

内部统一使用 OpenAI 风格的消息格式：
  {"role": "system"|"user"|"assistant"|"tool", "content": str, "tool_calls": [...], "tool_call_id": str}
"""
import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import reason


class LLMError(Exception):
    def __init__(self, msg, again=False, code=0):
        super().__init__(msg)
        self.again, self.code, self.down = again, code, False
        self.text = ""                   # AI 没按格式回、只写了一段话时，这里是它写的话


# 这些公开的服务一定要 Key；其他地址（这台电脑、公司内部自己搭的）有的不要，不填也让用。页面上「快速填写」里有的，这里都要有
PUBLIC = ("deepseek.com", "aliyuncs.com", "volces.com", "moonshot.cn", "moonshot.ai", "anthropic.com", "openai.com", "bigmodel.cn", "z.ai", "minimax.chat", "minimaxi.com",
          "siliconflow.cn", "openrouter.ai", "googleapis.com", "x.ai", "mistral.ai", "groq.com", "baidubce.com", "hunyuan.cloud.tencent.com", "stepfun.com", "lingyiwanwu.com")


def needs_key(url) -> bool:
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in PUBLIC)


def missing(ai: dict) -> str:
    """正在用的模型还差什么没填。都填了返回空。"""
    if not ai or not (ai.get("base_url") or ai.get("model") or ai.get("api_key")):
        return "还没有添加模型，请先到「设置 → 大模型」添加"
    lack = [n for k, n in (("base_url", "接口地址"), ("model", "模型名称")) if not ai.get(k)]
    if not ai.get("api_key") and needs_key(ai.get("base_url")):
        lack.append("API Key")
    return f"模型「{ai.get('name') or ai.get('model') or '未命名'}」还没填{'、'.join(lack)}，请到「设置 → 大模型」填好" if lack else ""


def ready(ai: dict) -> bool:
    return bool(ai and ai.get("enabled") and not missing(ai))


def _args(raw):
    """工具的参数：标准是一段 JSON 文字，有的接口（多见于自己搭的）直接给对象。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


RETRY_WAIT = (1, 3)                    # 连接被断开、服务器忙时，隔几秒自动再试


def _post(url, headers, payload, timeout):
    """发一次请求。断线、服务器忙（429 / 5xx）这类过一会就好的问题自动再试两次；等太久超时和参数错误不重试。"""
    for i in range(len(RETRY_WAIT) + 1):
        try:
            return _post_once(url, headers, payload, timeout)
        except LLMError as e:
            if i == len(RETRY_WAIT) or not e.again:
                e.down = e.code not in (400, 413, 422)     # 不是这次问的内容有问题，是整个用不了
                raise
        time.sleep(RETRY_WAIT[i])


SAID = {401: "模型的 API Key 不对，或者已经失效。请到「设置 → 大模型」重新填", 402: "模型账户余额不足，请到服务商那里充值，或者换一个模型",
        403: "这个 API Key 没有权限用这个模型，请到「设置 → 大模型」核对", 413: "这次给模型的内容太长了，请换一个能读更长内容的模型",
        429: "模型这会儿不接新的请求：可能问得太密，也可能额度用完了。过几分钟再试，一直这样就到服务商那里看一下额度"}


def _refused(code, body):
    """服务商为什么不答：先说人话，再带上它的原话，方便对照。"""
    try:
        j = json.loads(body)
        e = j.get("error") if isinstance(j, dict) else None
        raw = str((e.get("message") if isinstance(e, dict) else e) or j.get("message") or body)
    except (ValueError, AttributeError):
        raw = body
    raw = " ".join(raw.split())[:300]
    head = SAID.get(code) or ("模型服务这会儿有故障，不是你这边的问题，过一会再试" if code >= 500 else "模型没有接受这次请求")
    return f"{head}（返回 {code}{'：' + raw if raw else ''}）"


def _post_once(url, headers, payload, timeout):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:3000]
        if e.code == 404 and not body.lstrip().startswith("{"):      # 不是模型服务回的，是中间的网关没找到它：常常是服务商临时出问题
            raise LLMError("模型接口返回 404：没有找到模型服务。平时能用的话，多半是服务商临时出问题，过一会再试；一直这样，就到「设置 → 大模型」核对接口地址（一般以 /v1 结尾）", again=True, code=404)
        raise LLMError(_refused(e.code, body), again=e.code in (429, 500, 502, 503, 504, 529), code=e.code)
    except (socket.timeout, TimeoutError):
        raise LLMError("模型太久没有回答（timed out），请稍后再试")
    except (urllib.error.URLError, ConnectionError, http.client.HTTPException, ssl.SSLError) as e:
        why = getattr(e, "reason", None) or e
        slow = isinstance(why, (socket.timeout, TimeoutError))
        raise LLMError(f"连不上模型接口：{reason.why(why) if isinstance(why, Exception) else why}{'（timed out）' if slow else ''}", again=not slow and not isinstance(why, ssl.SSLCertVerificationError))
    except ValueError:
        raise LLMError("模型接口返回的不是有效数据，可能连接中途断开", again=True)


_ill = {}                    # 正用不了的模型：{(地址, 模型): {"since", "why", "n", "code"}}。只在内存里，通了就清掉
FIX = (401, 402, 403, 404)   # 等也没用，要去设置里改


def trouble(ai):
    """正在用的模型是不是用不了：{"since", "why", "fix"}，好的就是 None。偶尔断一次不算，连着两次才算。"""
    x = _ill.get((ai.get("base_url"), ai.get("model"))) if ready(ai) else None
    return {"since": x["since"], "why": x["why"], "fix": x["code"] in FIX} if x and (x["n"] > 1 or x["code"] in FIX) else None


def chat(ai: dict, *a, **k) -> dict:
    """问一次模型。返回 {"content": str, "tool_calls": [{"id", "name", "arguments": dict}]}。顺便记下它现在能不能用。"""
    key = (ai.get("base_url"), ai.get("model"))
    try:
        out = _chat(ai, *a, **k)
    except LLMError as e:
        if e.down:
            old = _ill.get(key) or {"since": time.strftime("%Y-%m-%dT%H:%M:%S"), "n": 0}
            _ill[key] = dict(old, n=old["n"] + 1, why=str(e), code=e.code)
        else:
            _ill.pop(key, None)                    # 能回话，只是这次没答好
        raise
    _ill.pop(key, None)
    return out


def _chat(ai: dict, messages: list, tools: list = None, max_tokens: int = 2000, temperature: float = 0.2, effort: str = None) -> dict:
    base = ai["base_url"].rstrip("/")
    timeout = max(int(ai.get("timeout", 60) or 60), 300)   # 推理型模型想一想再写，常超过 1 分钟；字数给得多，等得也久一点
    if ai.get("api_type") == "anthropic":
        return _chat_anthropic(ai, base, messages, tools, max_tokens, temperature, timeout)
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + ai["api_key"]} if ai.get("api_key") else {})}
    payload = {"model": ai["model"], "messages": messages, "temperature": temperature}
    if tools:
        payload["tools"] = [{"type": "function", "function": t} for t in tools]
    first = lambda d: ((d.get("choices") or [{}])[0] or {}) if isinstance(d, dict) else {}
    said = lambda d: (first(d).get("message") or {}).get("content") or (first(d).get("message") or {}).get("tool_calls")
    data = _fit(ai, url, headers, payload, timeout, max(max_tokens, 6000), effort, lambda d: first(d).get("finish_reason") == "length", said)
    try:
        msg = data["choices"][0]["message"]
        if not isinstance(msg, dict):
            raise ValueError("没有回答")
    except Exception:
        raise LLMError("模型返回格式无法识别：" + json.dumps(data, ensure_ascii=False)[:200])
    calls = []
    for c in msg.get("tool_calls") or []:
        fn = c.get("function") or {}
        calls.append({"id": c.get("id") or fn.get("name"), "name": fn.get("name"), "arguments": _args(fn.get("arguments"))})
    out = {"content": msg.get("content") or "", "tool_calls": calls}
    if msg.get("reasoning_content"):               # 带工具的对话，下一轮要把思考原样带回去，不然有的接口报错（DeepSeek）
        out["reasoning"] = msg["reasoning_content"]
    return out


TOO_LONG = "模型的思考过程太长，回答没有写完。已经自动放宽再试过，还是不够。请到「设置 → 大模型」把这个模型的「回答上限」调大或清空，还不行就换一个模型"
ROOM = 32000                 # 一次回答最多写多少 token，思考也算在里面。只是上限，用不到不花钱；给小了，爱思考的模型想完就没地方写答案
_know = {}                   # 试出来的：{(地址, 模型): {"max": 单次上限, "no_effort": 不认「少想一点」, "no_think": 要关掉思考, "cap": 字数上限叫什么, "no_temp": 不许设温度}}，重启后重新试


def _limit(e):
    """是不是「给的字数超过它的上限」或「不认某个参数」这类换个参数就好的错误。"""
    return e.code in (400, 413, 422) or e.code == 429 and re.search(r"max_tokens|too large|tokens per min", str(e), re.I)


def _fit(ai, url, headers, payload, timeout, want, effort, cut, said, low="low"):
    """按模型能写多长来问：先给足，接口说太多就减到 8000、再减到 want；回答还是被截断，放宽一倍并让它少想一点，再问一次。
    ai["max_out"] 是用户自己填的回答上限，填了就不超过它。cut 看有没有写到一半，said 看写出内容没有。"""
    own = int(ai.get("max_out") or 0)
    top, know = own or max(want, ROOM), _know.setdefault((url, ai["model"]), {})

    def send(n, low):
        p = dict({k: v for k, v in payload.items() if k != "temperature" or not know.get("no_temp")}, **{know.get("cap", "max_tokens"): n}, **({"reasoning_effort": low} if low else {}), **({"thinking": {"type": "disabled"}} if know.get("no_think") else {}))
        try:
            return _post(url, headers, p, timeout)
        except LLMError as e:
            s = str(e).lower() if e.code in (400, 422) else ""
            if "max_completion_tokens" in s and "cap" not in know:
                know["cap"] = "max_completion_tokens"      # 有的新模型把字数上限换了个名字
            elif "temperature" in s and "temperature" in p:
                know["no_temp"] = True             # 有的模型不许设温度，或者只许用它默认的
            elif "reasoning_content" in s and not know.get("no_think"):
                know["no_think"] = True            # 要求带上以前每一轮的思考，可是没有：这个模型以后不开思考
            else:
                raise
            return send(n, low)

    def ladder(most, low):
        sizes = sorted({n for n in (most, 8000, want) if n <= most}, reverse=True)
        sizes = [n for n in sizes if n <= know.get("max", most)] or [min(know["max"], most)]
        err = None
        for n in sizes:
            for lo in ([low, None] if low and not know.get("no_effort") else [None]):
                try:
                    data = send(n, lo)
                except LLMError as e:
                    if not _limit(e):
                        raise
                    err = err or e
                    continue
                if err and n < sizes[0]:
                    know["max"] = n
                elif err:
                    know["no_effort"] = True
                return data, n
        raise err

    data, n = ladder(top, effort)
    if cut(data) and (not said(data) or n < 16000):         # 长报告写了大半的，不从头重写
        know.pop("max", None)
        try:
            more, _ = ladder(own or (top if n < top else top * 2), low)
            data = more if said(more) or not said(data) else data
        except LLMError:
            pass
    if cut(data) and not said(data):
        raise LLMError(TOO_LONG)
    return data


def _chat_anthropic(ai, base, messages, tools, max_tokens, temperature, timeout):
    url = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    headers = {"Content-Type": "application/json", "x-api-key": ai.get("api_key") or "", "anthropic-version": "2023-06-01"}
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
                               "input": _args(c["function"]["arguments"])})
            conv.append({"role": "assistant", "content": blocks})
        else:
            conv.append({"role": m["role"], "content": m["content"]})
    payload = {"model": ai["model"], "temperature": temperature, "messages": conv}
    if system:
        payload["system"] = system
    if tools:
        payload["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                            for t in tools]
    data = _fit(ai, url, headers, payload, timeout, max(max_tokens, 4000), None, lambda d: isinstance(d, dict) and d.get("stop_reason") == "max_tokens",
                lambda d: any(b.get("text") or b.get("type") == "tool_use" for b in d.get("content") or []), low=None)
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
        except Exception as e:           # 超时：再试一次（断线在 _post 里、被截断在 chat 里已经重试过）
            if i >= retries or "timed out" not in str(e):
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
    txt = (raw or "").strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
    start = txt.find("{")
    if start < 0:
        e = LLMError("AI 返回的内容格式不对，请再试一次")
        e.text = txt
        raise e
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
