"""消息：MindDesk 替你做了什么、要提醒你什么，都在左侧「消息」里留一条，错过系统通知也找得回来。

- 三类：等你确认（草稿已备好）、提醒（快到期、日程）、系统（新版本、同步出错、学到新规律）；
- 同一件事只记一次（key 相同不重复记）；只保留最近 30 天、最多 300 条，都只存在本机。
"""
import datetime as dt
import uuid

from . import engine, osutil

KINDS = {"confirm": "等你确认", "remind": "提醒", "system": "系统"}
KEEP_DAYS, KEEP_N = 30, 300


def push(kind, text, go=None, key=None, popup=False, sub=""):
    """记一条消息；popup=True 时同时弹系统通知（只给要紧的）。返回这条消息，重复的返回 None。"""
    if kind not in KINDS or not str(text or "").strip():
        return None
    now = engine.now()
    with engine._lock:
        st = engine.load_state()
        cut = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
        lst = [n for n in st.get("notices") or [] if n.get("time", "") >= cut]
        if key and any(n.get("key") == key for n in lst):
            return None
        n = {"id": uuid.uuid4().hex[:10], "time": now.isoformat(timespec="seconds"), "kind": kind,
             "text": str(text).strip()[:240], "go": go or {}, "read": False, **({"key": str(key)[:120]} if key else {})}
        st["notices"] = (lst + [n])[-KEEP_N:]
        engine.save_state(st)
    if popup and engine.load_config().get("notify", True):
        osutil.notify("MindDesk", n["text"], sub or KINDS[kind])
    return n


def unread(st=None):
    return sum(1 for n in (st or engine.load_state()).get("notices") or [] if not n.get("read"))


def view():
    lst = engine.load_state().get("notices") or []
    return {"items": list(reversed(lst)), "unread": sum(1 for n in lst if not n.get("read")), "kinds": KINDS}


def read(ids=None):
    """标为已读：ids 为空就是全部。"""
    want = None if ids is None else {str(i) for i in ids}
    with engine._lock:
        st = engine.load_state()
        for n in st.get("notices") or []:
            if want is None or n["id"] in want:
                n["read"] = True
        engine.save_state(st)


def remove(ids):
    want = {str(i) for i in ids or []}
    with engine._lock:
        st = engine.load_state()
        st["notices"] = [n for n in st.get("notices") or [] if n["id"] not in want]
        engine.save_state(st)


def safe(*a, **k):
    """后台各处调用用这个：记消息失败不影响主流程。"""
    try:
        return push(*a, **k)
    except Exception as e:
        engine.log(f"记消息失败：{e}")
        return None
