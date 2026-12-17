"""「数据与应用」里直接上传的文件：存在 data/boards/files/<编号>/ 下，只在本机，删除看板时一起删除。

- 表格（xlsx / xls / csv）和 JSON：读成表格；
- 网页报表（html）、PDF、图片：原样显示，并取出表格或文字，给工作台卡片和 AI 用；
- JSON 如果是插件的数据包，就用插件的样子显示。
上传的网页可能带脚本：显示时放进沙盒（见 web.py 的 /api/boards/file），它读不到 MindDesk 里的任何数据。
"""
import base64
import datetime as dt
import json
import os
import re
import shutil
import time
import uuid
from html.parser import HTMLParser

from . import engine

TABLE = (".xlsx", ".xlsm", ".xls", ".csv")
HTML = (".html", ".htm")
IMAGE = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
EXT = TABLE + HTML + (".json", ".pdf") + tuple(IMAGE)
MAX = 20 * 1024 * 1024


def _root():
    return os.path.join(engine.DATA, "boards", "files")


def put(name, data_b64):
    """存下上传的文件，返回 {up, file}；保存看板时才真正用上，没用上的会自动清理。"""
    from .newmail import _safe
    name = _safe(name).lstrip(".") or "文件"
    if not name.lower().endswith(EXT):
        raise ValueError("支持 Excel、CSV、JSON、HTML、PDF 和图片，这个文件的格式不支持")
    try:
        raw = base64.b64decode(str(data_b64 or "").split(",", 1)[-1])
    except ValueError:
        raise ValueError("文件没有传完整，请再试一次")
    if not raw:
        raise ValueError("这个文件是空的")
    if len(raw) > MAX:
        raise ValueError("文件超过 20MB，请换一份小一点的")
    up = uuid.uuid4().hex[:16]
    d = os.path.join(_root(), up)
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "wb") as f:
        f.write(raw)
    os.chmod(p, 0o600)
    return {"up": up, "file": name}


def path(up):
    d = os.path.join(_root(), str(up)) if re.fullmatch(r"[0-9a-f]{16}", str(up or "")) else ""
    files = [f for f in os.listdir(d) if not f.startswith(".")] if d and os.path.isdir(d) else []
    if not files:
        raise ValueError("上传的文件不见了，请重新上传")
    return os.path.join(d, files[0])


def doc(name):
    """要原样显示的类型：html / pdf / image；表格类返回空。"""
    ext = os.path.splitext(name or "")[1].lower()
    return "html" if ext in HTML else "pdf" if ext == ".pdf" else "image" if ext in IMAGE else ""


def charset(raw):
    """网页没写编码、内容又是 UTF-8 时补上，免得中文乱码。"""
    if re.search(rb"charset=", raw[:2048], re.I):
        return ""
    try:
        raw.decode("utf-8")
        return "; charset=utf-8"
    except UnicodeDecodeError:
        return ""


def mime(p):
    ext = os.path.splitext(p)[1].lower()
    return "text/html" if ext in HTML else "application/pdf" if ext == ".pdf" else IMAGE.get(ext, "application/octet-stream")


def cleanup(keep, drop=()):
    """删掉没有看板在用的文件：drop 里的马上删，其余（传了没保存的）过一小时再删。"""
    root = _root()
    for d in os.listdir(root) if os.path.isdir(root) else []:
        p = os.path.join(root, d)
        try:
            if d not in keep and (d in drop or time.time() - os.path.getmtime(p) > 3600):
                shutil.rmtree(p)
        except OSError:
            pass


class _Html(HTMLParser):
    """取出网页里的表格和文字；写在脚本里的数据由 boardshow.from_scripts 取。"""
    SKIP = ("script", "style", "noscript", "template", "title")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack, self.text, self.skip = [], [], [], 0

    def _close_cell(self):
        t = self.stack[-1]
        if t["cell"] is not None:
            t["row"].append(re.sub(r"\s+", " ", "".join(t["cell"])).strip())
            t["cell"] = None

    def _close_row(self):
        t = self.stack[-1]
        self._close_cell()
        if any(t["row"]):
            t["rows"].append(t["row"])
        t["row"] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "table":
            self.stack.append({"rows": [], "row": [], "cell": None})
        elif self.stack and tag == "tr":
            self._close_row()
        elif self.stack and tag in ("td", "th"):
            self._close_cell()
            self.stack[-1]["cell"] = []
        if tag in ("td", "th"):
            self.text.append(" ")
        elif tag in ("p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "section"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "table" and self.stack:
            self._close_row()
            self.tables.append(self.stack.pop()["rows"])
        elif self.stack and tag == "tr":
            self._close_row()
        elif self.stack and tag in ("td", "th"):
            self._close_cell()

    def handle_data(self, s):
        if self.skip:
            return
        self.text.append(s)
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(s)


def _decode(raw):
    m = re.search(rb"charset=[\"']?([\w-]+)", raw[:2048], re.I)
    for enc in ((m.group(1).decode() if m else "utf-8-sig"), "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def _read_html(p):
    from . import boardshow, sync
    with open(p, "rb") as f:
        src = _decode(f.read())
    h = _Html()
    h.feed(src)
    h.close()
    out = {"headers": [], "rows": [], "metrics": [], "more": False}
    good, found = [t for t in h.tables if len(t) >= 2 and len(t[0]) >= 2], []
    for i, t in enumerate(sorted(good, key=len, reverse=True)[:boardshow.MAX_SETS]):
        try:
            x = sync.shape({"headers": t[0], "rows": t[1:]})
        except ValueError:
            continue
        if not found:
            out = x
        found.append({"name": f"表格 {i + 1}", "headers": x["headers"], "rows": x["rows"], "n": len(t) - 1, "labels": {}})
    found = (found + boardshow.from_scripts(src))[:boardshow.MAX_SETS]
    if len(found) > 1 or (found and not out["rows"]):
        out = dict(out, sets=found)
    text = "\n".join(x for x in (re.sub(r"[ \t\xa0]+", " ", l).strip() for l in "".join(h.text).splitlines()) if x)
    return dict(out, text=text[:6000])


def load(b):
    """读一个上传的文件 → {headers, rows, metrics, as_of, text?, packet?}。结果存在旁边，不用每次重新识别。"""
    p = path(b["up"])
    low, as_of = p.lower(), dt.datetime.fromtimestamp(os.path.getmtime(p)).isoformat(timespec="minutes")
    if low.endswith(TABLE):
        from . import boards
        return boards._read_table(dict(b, path=p))
    memo = os.path.join(os.path.dirname(p), ".data3.json")       # 读法变了就换个名字，旧结果作废
    try:
        with open(memo, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    if low.endswith(".json"):
        from . import sync
        with open(p, "rb") as f:
            try:
                d = sync.shape(json.loads(_decode(f.read())))
            except json.JSONDecodeError:
                raise ValueError("这个 JSON 文件的内容不完整或格式不对")
    elif low.endswith(HTML):
        d = _read_html(p)
    else:
        from . import attach
        try:
            text = attach.extract(p)[1]
        except Exception as e:                       # 认不出文字不影响显示
            engine.log(f"看板文件没有取到文字：{e}")
            text = ""
        d = {"headers": [], "rows": [], "metrics": [], "more": False, "text": (text or "").strip()[:6000]}
    d["as_of"] = as_of
    with open(memo, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.chmod(memo, 0o600)
    return d
