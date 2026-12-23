"""一次管几个邮箱。

- 设置里最外层的 account / mail / sent_folder_id / calendar_id 是默认邮箱，和只有一个邮箱时一样；其他邮箱放在 boxes 里。
- each(cfg) 给出每个邮箱的「视角」：一份设置的副本，account、mail 这几项换成这个邮箱的。原来按一个邮箱写的代码，拿着它就能照常用。
  副本不能存回设置（engine.save_config 会拦）。
- 每封邮件的编号属于哪个邮箱是固定的（各家编号错开，见 imapbox、outwin），所以按编号操作时能认出该去哪个邮箱；认不出就报错，不拿别的邮箱顶替。
"""
import contextlib
import json
import re
import threading
import time

from . import osutil, reason

FIELDS = ("account", "mail", "sent_folder_id", "calendar_id")
_ctx = threading.local()
_raw = {"sig": None, "cfg": {}}


def raw():
    """设置文件里的原样内容，只读，不要改它。文件没变就不重读。"""
    from . import engine
    try:
        sig = osutil.sig(engine.CONFIG)
        if not sig or sig != _raw["sig"]:
            _raw.update(cfg=json.loads(osutil.read_text(engine.CONFIG)), sig=sig)
        return _raw["cfg"]
    except (OSError, ValueError):
        return {}


def many(cfg=None):
    """是不是不止一个邮箱（停用的也算）。"""
    return bool((raw() if cfg is None else cfg).get("boxes"))


def routed(cfg=None):
    """要不要先认清是哪个邮箱再动手。移除过邮箱的也要认：留下来的旧邮件不能拿现在这个邮箱去回。"""
    c = raw() if cfg is None else cfg
    return bool(c.get("boxes") or c.get("boxes_gone"))


def key(cfg):
    from . import engine
    return cfg.get("_box") or engine.account_key(cfg)


def _view(cfg, b, k):
    return dict(cfg, **{f: b.get(f) for f in FIELDS}, _box=k, _name=b.get("name") or "", _on=b.get("on", True), _mine=sorted(mine(cfg)),
                signature_text=b.get("signature") or "", signature_name="")


def each(cfg=None, off=False):
    """每个邮箱一份设置，默认邮箱在最前。off：停用的也要。只有一个邮箱时就是设置本身。"""
    if cfg is None:
        from . import engine
        cfg = engine.load_config()
    if cfg.get("_box") or not cfg.get("boxes"):
        return [cfg]
    from . import engine
    out = [dict(cfg, _box=engine.account_key(cfg), _name=cfg.get("box_name") or "", _on=True, _mine=sorted(mine(cfg)))]
    for b in cfg["boxes"]:
        if off or b.get("on", True):
            out.append(_view(cfg, b, engine.account_key(b)))
    return out


def mine(cfg):
    """我所有的邮箱地址（小写）：判断「是不是我自己」要用它，不能只看默认邮箱。"""
    if "_mine" in cfg:
        return set(cfg["_mine"])
    return {x.strip().lower() for x in [cfg.get("account") or ""] + [b.get("account") or "" for b in cfg.get("boxes") or []] if x.strip()}


# ---------------- 现在在操作哪个邮箱 ----------------
def current():
    return getattr(_ctx, "box", None)


@contextlib.contextmanager
def using(box):
    """这一段里的邮箱操作都对着 box（each 给出来的一份）。只对当前线程有效。"""
    old = current()
    _ctx.box = box
    try:
        yield box
    finally:
        _ctx.box = old


def conf():
    """现在这个邮箱的设置：指定了就用指定的，没指定就是默认邮箱。"""
    if current() is not None:
        return current()
    from . import engine
    return engine.load_config()


# ---------------- 一个编号、一封邮件属于哪个邮箱 ----------------
class Gone(ValueError):
    """这封邮件所在的邮箱已经移除了。"""


def _owns(b, i):
    from . import mail
    return mail.backend(b).owns(b.get("account") or "", i)


def owner(i, cfg=None):
    """这个编号的邮件、草稿、日程在哪个邮箱里。认不出返回 None；所在邮箱已移除就报错。"""
    i = str(i).strip()
    if not i.isdigit():
        return None
    if cfg is None:
        from . import engine
        cfg = engine.load_config()
    hit = next((b for b in each(cfg, off=True) if _owns(b, int(i))), None)
    if hit is None:
        g = next((g for g in cfg.get("boxes_gone") or [] if _owns(g, int(i))), None)
        if g:
            raise Gone(f"这封邮件在 {g['account']} 里，这个邮箱已经从 MindDesk 移除，读不到了")
    return hit


def of_message(mid, cfg=None, rec=None):
    """收到这封邮件的那个邮箱：回复、转发都从它发出。"""
    if cfg is None:
        from . import engine
        cfg = engine.load_config()
    if not routed(cfg) or cfg.get("_box"):
        return cfg
    if rec is None:
        from . import engine
        rec = engine.load_state()["messages"].get(str(mid)) or {}
    if rec.get("box"):
        for b in each(cfg, off=True):
            if key(b) == rec["box"]:
                return b
        g = next((g for g in cfg.get("boxes_gone") or [] if g["key"] == rec["box"]), None)
        raise Gone(f"这封邮件是 {g['account'] if g else '别的邮箱'} 收到的，这个邮箱已经从 MindDesk 移除，不能从这里回复或转发")
    b = owner(mid, cfg)
    if b is None:
        raise Gone("认不出这封邮件是哪个邮箱收到的，为免用错邮箱，没有继续")
    return b


def seen_by(rec, cfg):
    """按收到它的那个邮箱来看这封邮件（重新分类要判断「是不是发给我」）。邮箱移除了就按默认邮箱。"""
    return next((b for b in each(cfg, off=True) if key(b) == rec["box"]), cfg) if rec.get("box") else cfg


def by_account(account, cfg=None):
    a = (account or "").strip().lower()
    return next((b for b in each(cfg, off=True) if (b.get("account") or "").strip().lower() == a), None)


def by_key(k, cfg):
    """按编号找一个在用的邮箱；没填就是默认邮箱。"""
    lst = each(cfg)
    if not k:
        return lst[0]
    b = next((b for b in lst if key(b) == k), None)
    if b is None:
        raise ValueError("找不到要用的邮箱，它可能刚被停用或移除，请重新选一个")
    return b


# ---------------- 能不能读 ----------------
_run = {"at": 0.0, "on": False}


def _outlook_on(b):
    if time.time() - _run["at"] > 5:
        from . import mail
        _run.update(at=time.time(), on=bool(mail.backend(b).outlook_running()))
    return _run["on"]


def why_not(b, auto=False):
    """这个邮箱现在为什么读不了；能读就是空。auto：后台自己读的，Outlook 弹过安全提示就不去碰。"""
    from . import mail
    if mail.kind(b) != "outlook":
        return ""
    if not _outlook_on(b):
        return "Outlook 没有打开"
    if auto and getattr(mail.backend(b), "held", lambda: False)():
        return "Outlook 弹过安全提示，等你点「立即同步」"
    return ""


ERR = {}                          # {邮箱: (时间, 原因)}：最近一次没收成的


def failed(b, e):
    from . import engine
    ERR[key(b)] = (engine.now().isoformat(), reason.why(e))


def fine(b):
    ERR.pop(key(b), None)


def loop(cfg=None, what="", need=False):
    """挨个邮箱做一件事：一个出错只记下来，不影响别的。只有一个邮箱时，出错照原样抛出。
    用法：for b in loop(cfg, "读草稿箱"): with b: …（在 with 里出的错归这个邮箱）。need：全都没做成时，把第一个错误抛出来。"""
    lst, errs = each(cfg), []
    for b in lst:
        one = _One(b, what, len(lst) > 1, errs)
        yield one
    if need and errs and len(errs) == len(lst):
        raise errs[0]


class _One:
    def __init__(self, b, what, guard, errs):
        self.b, self.what, self.guard, self.errs, self.err = b, what, guard, errs, None

    def __enter__(self):
        self.old = current()
        if self.guard:
            _ctx.box = self.b
        return self.b

    def __exit__(self, kind, e, tb):
        _ctx.box = self.old
        if e is None or not self.guard or not isinstance(e, Exception):
            return False
        from . import engine
        from .outlook import SafetyViolation
        if isinstance(e, SafetyViolation):                 # 安全红线：不能当普通错误略过
            return False
        self.errs.append(e)
        self.err = e
        engine.log(f"{self.what or '读邮箱'}失败（{name(self.b)}）：{e}")
        return True


def skip_closed(b):
    """放在 with 里第一行：有几个邮箱时，Outlook 没开就跳过它，不把它叫起来。"""
    if many():
        w = why_not(b)
        if w:
            raise RuntimeError(w)


# ---------------- 给人看的 ----------------
def name(b):
    """短名字：自己起的，没起就用邮箱地址里 @ 后面那一段。"""
    if b.get("_name"):
        return b["_name"]
    m = re.search(r"@([^.@]+)", b.get("account") or "")
    return {"qq": "QQ", "gmail": "Gmail", "icloud": "iCloud", "outlook": "Outlook"}.get(m[1].lower(), m[1]) if m else b.get("account") or "邮箱"


def view(cfg):
    """设置页和各个列表用。不带授权码。只有一个邮箱时也给一条。"""
    from . import mail
    out, seen = [], {}
    for n, b in enumerate(each(cfg, off=True)):
        k, m, s = key(b), b.get("mail") or {}, name(b)
        seen[s] = seen.get(s, 0) + 1
        e = ERR.get(k)
        out.append({"key": k, "account": b.get("account") or "", "name": s, "named": b.get("_name") or "", "kind": mail.kind(b), "main": n == 0, "on": bool(b.get("_on", True)),
                    "signature": "" if n == 0 else b.get("signature_text") or "", "error": e[1] if e and b.get("_on", True) else "", "error_at": e[0] if e else "",
                    "mail": {x: m.get(x) for x in ("preset", "user", "login", "imap_host", "imap_port", "smtp_host", "smtp_port") if m.get(x)}})
    for x in out:                                          # 同一家的两个邮箱：短名字分不清，用完整地址
        if seen[x["name"]] > 1:
            x["name"] = x["account"]
    return out


def tag(b, cfg):
    """补收历史这类「每个邮箱只做一次」的记号的后缀。最早那个邮箱沿用以前的记号，不加后缀。"""
    k = key(b)
    return "" if not cfg.get("box_first") or k == cfg["box_first"] else ":" + k


# ---------------- 增加、停用、移除、换默认 ----------------
def _stamp(cfg):
    """第一次有第二个邮箱时：以前收到的都是默认邮箱的，先写明，之后换默认也不会乱。"""
    from . import engine
    k = engine.account_key(cfg)
    st, n = engine.load_state(), 0
    for r in st["messages"].values():
        if not r.get("box"):
            r["box"], n = k, n + 1
    if n:
        engine.save_state(st)
    cfg.setdefault("box_first", k)


def _busy():
    from . import engine
    if engine.SCAN_STATUS["running"]:
        raise ValueError("正在同步邮件，等它完成再改邮箱")


def add(acc, m, ids, label=""):
    """加一个邮箱（已经试过能登录）。同一个地址再加一次，就是更新授权码或连接方式。"""
    from . import engine, mail
    _busy()
    with engine._lock:
        cfg = engine.load_config()
        b = {"account": acc, "mail": m, "sent_folder_id": ids["sent_folder_id"], "calendar_id": ids["calendar_id"], "on": True}
        k = engine.account_key(b)
        boxes = cfg.setdefault("boxes", [])
        low = acc.strip().lower()
        if low == (cfg.get("account") or "").strip().lower():
            raise ValueError("这个邮箱已经在用了")
        old = next((x for x in boxes if (x.get("account") or "").strip().lower() == low), None)
        if old and engine.account_key(old) != k:
            raise ValueError("这个邮箱已经用另一种方式连着了，请先移除原来的，再重新添加")
        for x in each(dict(cfg, boxes=[y for y in boxes if y is not old] or None), off=True) + [g for g in cfg.get("boxes_gone") or [] if g["key"] != k]:
            if mail.kind(x) == mail.kind(b) and getattr(mail.backend(b), "base", lambda a: a)(acc) == getattr(mail.backend(b), "base", lambda a: a)(x["account"]):
                raise ValueError(f"这个邮箱和 {x['account']} 的编号正好重了（十万分之一的巧合），没法一起用")
        if old:
            old.update({f: b[f] for f in FIELDS}, on=True)
            if label:
                old["name"] = label
        else:
            _stamp(cfg)
            boxes.append(dict(b, **({"name": label} if label else {})))
        cfg["boxes_gone"] = [g for g in cfg.get("boxes_gone") or [] if g["key"] != k]
        ERR.pop(k, None)
        engine.save_config(cfg)
    engine.log(f"{'更新' if old else '添加'}了一个邮箱，现在共 {len(boxes) + 1} 个")
    return k


def change(k, **v):
    """改名字、签名、停用或启用。"""
    from . import engine
    with engine._lock:
        cfg = engine.load_config()
        if k == engine.account_key(cfg):
            if v.get("on") is False:
                raise ValueError("默认邮箱不能停用，请先把别的邮箱设为默认")
            if "name" in v:
                cfg["box_name"] = str(v["name"] or "").strip()[:20]
        else:
            b = next((b for b in cfg.get("boxes") or [] if engine.account_key(b) == k), None)
            if not b:
                raise ValueError("找不到这个邮箱，请刷新页面")
            for f, n in (("name", 20), ("signature", 2000)):
                if f in v:
                    b[f] = str(v[f] or "").strip()[:n]
            if "on" in v:
                _busy()
                b["on"] = bool(v["on"])
                ERR.pop(k, None)
        engine.save_config(cfg)


def remove(k):
    """不再读这个邮箱。邮箱里的邮件不动；已经生成的待办和资料留着。"""
    from . import engine, mail
    _busy()
    with engine._lock:
        cfg = engine.load_config()
        if k == engine.account_key(cfg):
            raise ValueError("这是默认邮箱，请先把别的邮箱设为默认，再移除它")
        b = next((b for b in cfg.get("boxes") or [] if engine.account_key(b) == k), None)
        if not b:
            raise ValueError("找不到这个邮箱，请刷新页面")
        cfg["boxes"] = [x for x in cfg["boxes"] if x is not b]
        cfg["boxes_gone"] = [g for g in cfg.get("boxes_gone") or [] if g["key"] != k] + [{"key": k, "account": b["account"], "mail": {"kind": mail.kind(b)}}]
        ERR.pop(k, None)
        engine.save_config(cfg)
        st = engine.load_state()
        (st.get("box_scan") or {}).pop(k, None)            # 以后再加回来，当作新加的重新核对
        engine.save_state(st)
    engine.log("移除了一个邮箱")


def make_main(k):
    """换默认邮箱：写新邮件、写日历、发每日总结都用它。只是换个位置，待办和资料都不动。"""
    from . import engine
    _busy()
    with engine._lock:
        cfg = engine.load_config()
        b = next((b for b in cfg.get("boxes") or [] if engine.account_key(b) == k), None)
        if not b:
            raise ValueError("找不到这个邮箱，请刷新页面")
        old = {f: cfg.get(f) for f in FIELDS}
        was = engine.account_key(cfg)
        # 签名跟着邮箱走：Outlook 里的签名只有文字版能带过去
        old.update(name=cfg.get("box_name") or "", signature=cfg.get("signature_text") or "", signature_name=cfg.get("signature_name") or "", on=True)
        cfg["boxes"][cfg["boxes"].index(b)] = old
        cfg.update({f: b.get(f) for f in FIELDS}, box_name=b.get("name") or "", signature_text=b.get("signature") or "", signature_name=b.get("signature_name") or "")
        engine.save_config(cfg)
        st = engine.load_state()                           # 「上次同步」跟着默认邮箱走
        bs = st.setdefault("box_scan", {})
        now = bs.pop(k, None) or {}
        bs[was] = {"last": st.get("last_scan"), "audit": st.get("audit_day")}
        st["last_scan"], st["audit_day"] = now.get("last"), now.get("audit")
        engine.save_state(st)
    engine.log("换了默认邮箱")
