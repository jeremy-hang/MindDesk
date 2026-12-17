"""自动同步：定时从外部取数据，给「数据与应用」用。任何人、任何业务都能接，不含具体公司的逻辑。

来源（看板里的 via）：
  - url ：接口地址，返回 JSON / CSV / xlsx，可以带访问令牌
  - mcp ：MCP 服务（网址，或本机启动命令），定时调用你选的那个查询工具
  - file：共享文件夹里的 JSON 文件（网盘、局域网共享），文件更新后自动跟着变
取回来的内容统一整理成表格 {headers, rows, metrics, as_of}；如果是插件的数据包（见 plugins.py），用插件的样子显示。
数据缓存在 data/boards/ 下，断网时继续显示上一次的。
"""
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import engine, osutil, plugins, tables

VIAS = ("url", "mcp", "file")
MAX_BYTES, MAX_ROWS, MAX_COLS = 20 * 1024 * 1024, 2000, 60
_busy, _lock = set(), threading.Lock()


# ---------------- 取数据 ----------------
def _auth(token):
    """令牌：默认作为 Bearer；写成「X-Api-Key: 值」就按这个请求头发。"""
    token = (token or "").strip()
    if not token:
        return {}
    m = re.match(r"^([A-Za-z][A-Za-z0-9\-]*)\s*:\s*(.+)$", token)
    return {m.group(1): m.group(2)} if m else {"Authorization": token if " " in token else "Bearer " + token}


def _open(url, token="", data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=dict({"User-Agent": "MindDesk"}, **(headers or {})))
    for k, v in _auth(token).items():
        req.add_unredirected_header(k, v)                 # 跳转到别的网址时不带令牌
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise ValueError({401: "访问令牌不对或已过期（401）", 403: "没有访问权限（403）", 404: "地址不存在（404）"}.get(e.code, f"对方返回错误 {e.code}"))
    except Exception as e:
        raise ValueError(f"连不上这个地址：{str(getattr(e, 'reason', e))[:80]}")


def _from_url(b):
    with _open(b["url"], b.get("token")) as r:
        raw, ctype = r.read(MAX_BYTES + 1), (r.headers.get("Content-Type") or "").lower()
    if len(raw) > MAX_BYTES:
        raise ValueError("返回的内容超过 20MB，请换一个汇总后的接口")
    path = urlparse(b["url"]).path.lower()
    if raw[:2] == b"PK" or path.endswith(".xlsx"):
        return _via_table(raw, ".xlsx")
    if "csv" in ctype or path.endswith(".csv"):
        return _via_table(raw, ".csv")
    if "html" in ctype or raw.lstrip()[:1] == b"<":
        raise ValueError("这个地址返回的是网页，不是数据。网页请选「网页」类型；要同步数据请填接口地址")
    return shape(_parse(raw.decode("utf-8-sig", "replace")))


def _via_table(raw, ext):
    from . import boards
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "data" + ext)
        with open(p, "wb") as fh:
            fh.write(raw)
        out = dict(boards._read_table({"path": p}))
    out["as_of"] = _now()
    return out


def _from_file(b):
    if os.path.getsize(b["path"]) > MAX_BYTES:
        raise ValueError("文件超过 20MB")
    with open(b["path"], encoding="utf-8-sig") as fh:
        out = shape(_parse(fh.read()))
    out.setdefault("as_of", dt.datetime.fromtimestamp(os.path.getmtime(b["path"])).isoformat(timespec="minutes"))
    return out


def _from_mcp(b):
    with Mcp(b) as m:
        tool = next((t for t in m.tools() if t["name"] == b.get("tool")), None)
        if not tool:
            raise ValueError(f"这个 MCP 服务里没有「{b.get('tool')}」这个工具，请重新读取工具列表")
        if tool["writes"]:
            raise ValueError("这个工具会修改数据，不能用来定时同步，请选查询类的工具")
        r = m.call(b["tool"], b.get("args") or {})
    text = "\n".join(c.get("text") or "" for c in r.get("content") or [] if c.get("type") == "text")
    if r.get("isError"):
        raise ValueError("工具返回错误：" + text[:120])
    return shape(r["structuredContent"] if r.get("structuredContent") is not None else _parse(text))


def fetch(b):
    """取一次最新数据；失败时抛出能直接给用户看的提示。"""
    out = {"url": _from_url, "mcp": _from_mcp, "file": _from_file}[b["via"]](b)
    out.setdefault("as_of", _now())
    return out


# ---------------- MCP 客户端 ----------------
class Mcp:
    """最小的 MCP 客户端：只用到「列出工具」和「调用工具」。网址走 Streamable HTTP，其他内容当作本机命令（不经过 shell）。"""

    def __init__(self, b, timeout=45):
        self.target, self.token, self.timeout = b["server"], b.get("token"), timeout
        self.http = self.target.startswith(("http://", "https://"))
        self.n, self.session, self.proto, self.p = 0, None, "2025-06-18", None

    def __enter__(self):
        try:
            if not self.http:
                env = dict(os.environ)
                env["PATH"] = os.pathsep.join([env.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")])
                try:
                    import shutil
                    cmd = shlex.split(self.target, posix=not osutil.WIN)
                    cmd = [c.strip('"') for c in cmd] if osutil.WIN else cmd   # Windows 路径里的反斜杠要原样保留
                    exe = shutil.which(cmd[0], path=env["PATH"])
                    if not exe:
                        raise FileNotFoundError
                    self.p = subprocess.Popen([exe] + cmd[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              stderr=subprocess.DEVNULL, env=env, creationflags=osutil.NO_WINDOW)
                except (OSError, ValueError, IndexError):
                    raise ValueError("启动不了这个命令，请检查写法和是否已安装")
                self.killer = threading.Timer(self.timeout, self.p.kill)   # 一直不回话就结束它
                self.killer.daemon = True
                self.killer.start()
            r = self.rpc("initialize", {"protocolVersion": self.proto, "capabilities": {},
                                        "clientInfo": {"name": "MindDesk", "version": "1"}})
            self.proto = r.get("protocolVersion") or self.proto
            self.rpc("notifications/initialized", None, notify=True)
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *a):
        if self.p:
            self.killer.cancel()
            try:
                self.p.stdin.close()
            except OSError:
                pass
            try:
                self.p.wait(2)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
            self.p.stdout.close()

    def rpc(self, method, params, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        got = self._http(msg, notify) if self.http else self._stdio(msg, notify)
        if notify:
            return None
        if got.get("error"):
            raise ValueError("MCP 服务返回错误：" + str(got["error"].get("message"))[:120])
        return got.get("result") or {}

    def _http(self, msg, notify):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            h["Mcp-Session-Id"] = self.session
        if self.n > 1 or notify:
            h["MCP-Protocol-Version"] = self.proto
        with _open(self.target, self.token, json.dumps(msg).encode(), h, self.timeout) as r:
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            if notify:
                return None
            if "event-stream" in (r.headers.get("Content-Type") or ""):
                data = []
                for line in r:
                    line = line.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("data:"):
                        data.append(line[5:].strip())
                    elif not line and data:
                        got = self._mine("\n".join(data), msg["id"])
                        data = []
                        if got:
                            return got
                got = self._mine("\n".join(data), msg["id"]) if data else None
            else:
                got = self._mine(r.read(MAX_BYTES).decode("utf-8", "replace"), msg["id"])
        if not got:
            raise ValueError("这个地址不像是 MCP 服务，没有收到有效的回复")
        return got

    def _stdio(self, msg, notify):
        try:
            self.p.stdin.write((json.dumps(msg) + "\n").encode())
            self.p.stdin.flush()
        except OSError:
            raise ValueError("MCP 服务启动后就退出了，请检查命令")
        while not notify:
            line = self.p.stdout.readline()
            if not line:
                raise ValueError("MCP 服务没有回复就退出了，请检查命令")
            got = self._mine(line.decode("utf-8", "replace"), msg["id"])
            if got:
                return got

    @staticmethod
    def _mine(text, mid):
        try:
            j = json.loads(text)
        except ValueError:
            return None
        for x in j if isinstance(j, list) else [j]:
            if isinstance(x, dict) and x.get("id") == mid and ("result" in x or "error" in x):
                return x
        return None

    def tools(self):
        out, cur = [], None
        for _ in range(10):
            r = self.rpc("tools/list", {"cursor": cur} if cur else {})
            for t in r.get("tools") or []:
                an = t.get("annotations") or {}
                out.append({"name": t["name"], "desc": str(t.get("title") or t.get("description") or "").strip()[:120],
                            "params": list(((t.get("inputSchema") or {}).get("properties") or {}))[:12],
                            "need": (t.get("inputSchema") or {}).get("required") or [],
                            "writes": an.get("readOnlyHint") is False or (an.get("destructiveHint") is True and not an.get("readOnlyHint"))})
            cur = r.get("nextCursor")
            if not cur:
                break
        return out

    def call(self, name, args):
        return self.rpc("tools/call", {"name": name, "arguments": args})


def tools(server, token=""):
    with Mcp({"server": server, "token": token}) as m:
        return m.tools()


# ---------------- 整理成表格 ----------------
def _now():
    return dt.datetime.now().isoformat(timespec="minutes")


def _parse(text):
    """文字 → 数据：JSON、Markdown 表格、CSV 都认。"""
    t = re.sub(r"^```\w*\s*|\s*```$", "", (text or "").strip())
    if not t:
        raise ValueError("对方返回了空内容")
    try:
        return json.loads(t)
    except ValueError:
        pass
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    md = [l for l in lines if l.startswith("|") and l.count("|") >= 3]
    if len(md) >= 3 and re.fullmatch(r"[|\s:\-]+", md[1]):
        return [[c.strip() for c in l.strip("|").split("|")] for l in [md[0]] + md[2:]]
    import csv
    for sep in ("\t", ","):
        if len(lines) >= 2 and lines[0].count(sep) and lines[0].count(sep) == lines[1].count(sep):
            return list(csv.reader(lines, delimiter=sep))
    raise ValueError("返回的内容不是表格数据，需要 JSON 或 CSV")


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return f"{v:.10g}"
    return (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v))[:80]


def _find(obj, depth=0):
    """在一层层的 JSON 里找出最像数据的那个列表（行数最多的）。"""
    if isinstance(obj, list):
        return [obj] if obj and all(isinstance(x, (dict, list)) for x in obj) else []
    out = []
    if isinstance(obj, dict) and depth < 5:
        for v in obj.values():
            out += _find(v, depth + 1)
    return out


def shape(obj):
    """整理成 {headers, rows, metrics}；插件的数据包原样带上。"""
    from . import boards
    if isinstance(obj, str):
        obj = _parse(obj)
    plug = plugins.by_format(obj)
    if plug:
        if not plug.valid(obj):
            raise ValueError("数据包不完整，请让对方重新导出")
        return {"packet": obj, "headers": [], "rows": [], "metrics": [], "as_of": _now()}
    if isinstance(obj, dict) and isinstance(obj.get("headers"), list) and isinstance(obj.get("rows"), list):
        table = [obj["headers"]] + [r if isinstance(r, list) else [r] for r in obj["rows"]]
    else:
        lists = _find(obj)
        best = max(lists, key=len) if lists else None
        if best and isinstance(best[0], dict):
            keys = list(dict.fromkeys(k for r in best[:50] if isinstance(r, dict) for k in r))
            table = [keys] + [[r.get(k) for k in keys] for r in best if isinstance(r, dict)]
        elif best:
            table = [r for r in best if isinstance(r, list)]
        elif isinstance(obj, dict):                       # {"签约数": 12, "报名数": 300}
            flat = {k: v for k, v in obj.items() if not isinstance(v, (dict, list))} or \
                   next((v for v in obj.values() if isinstance(v, dict)), {})
            nums = [(k, boards._num(v)) for k, v in flat.items() if not isinstance(v, (dict, list))]
            ms = [boards._metric(str(k)[:30], v, None, "") for k, v in nums if v is not None]
            if not ms:
                raise ValueError("返回的内容里没有找到可以显示的数据")
            return {"headers": [], "rows": [], "metrics": ms[:50], "more": False}
        else:
            raise ValueError("返回的内容里没有找到表格数据")
    if len(table) < 1 or not table[0]:
        raise ValueError("返回的内容里没有找到表格数据")
    w = min(MAX_COLS, max(len(r) for r in table[:MAX_ROWS + 1]))
    pad = lambda r: (list(r) + [None] * w)[:w]
    if len(table) > 1 and tables.is_subheader(table[0], table[1]):
        table = [tables.flat_heads(table[:2], max(len(r) for r in table[:2]))] + table[2:]
    headers, body = [_cell(v) for v in pad(table[0])], [pad(r) for r in table[1:]]
    return {"headers": headers, "rows": [[_cell(v) for v in r] for r in body[:MAX_ROWS]], "more": len(body) > MAX_ROWS, "more_cols": max(len(r) for r in table[:MAX_ROWS + 1]) > MAX_COLS,
            "metrics": boards._table_metrics(headers, body[:MAX_ROWS])}


# ---------------- 缓存和定时 ----------------
def _path(bid):
    d = os.path.join(engine.DATA, "boards")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return os.path.join(d, re.sub(r"\W", "", str(bid)) + ".json")


def _write(path, obj):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def store(bid, data):
    _write(_path(bid), {"time": time.time(), "data": data, "error": ""})


def cached(bid):
    """上次同步的结果：{time, data, error}；还没同步过返回 None。"""
    try:
        with open(_path(bid), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def drop(bid):
    try:
        os.remove(_path(bid))
    except OSError:
        pass


def refresh(b):
    """立即同步一次。失败时保留上一次的数据，只记下原因。"""
    with _lock:
        if b["id"] in _busy:
            return cached(b["id"])
        _busy.add(b["id"])
    try:
        from . import boards
        data = fetch(b)
        if bool(data.get("packet")) != boards.is_plugin(b):
            raise ValueError("对方返回的数据格式变了，请在设置里重新保存这一项")
        store(b["id"], data)
        boards.snapshot(b)
    except Exception as e:
        msg = "文件不在原来的位置了" if isinstance(e, FileNotFoundError) else str(e)[:160]
        old = cached(b["id"]) or {"data": None}
        if old.get("error") != msg:
            engine.log(f"同步看板「{b.get('name')}」失败：{msg}")
        _write(_path(b["id"]), dict(old, time=time.time(), error=msg))
    finally:
        with _lock:
            _busy.discard(b["id"])
    return cached(b["id"])


def due(b):
    c = cached(b["id"])
    if not c:
        return True
    if b["via"] == "file" and not c.get("error"):
        try:
            return os.path.getmtime(b["path"]) > c["time"]
        except OSError:
            return True
    return time.time() - c["time"] >= max(5, int(b.get("every") or 60)) * 60


def loop():
    """后台每分钟看一次：到点的看板去同步，插件有定时任务的一起跑；每半小时把各项数字记进历史。"""
    from . import boards
    n = 0
    while True:
        try:
            for b in boards.enabled(engine.load_config()):
                if b.get("via") in VIAS and due(b):
                    threading.Thread(target=refresh, args=(b,), daemon=True).start()
                elif n % 30 == 0:
                    boards.snapshot(b)
            n += 1
            for m in plugins.found().values():
                if hasattr(m, "publish"):
                    m.publish()
        except Exception as e:
            engine.log(f"自动同步出错：{e}")
        time.sleep(60)
