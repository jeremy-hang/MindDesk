"""虚构邮箱：演示模式和自动测试用。函数名和 outlook.py / imapbox.py 一致，数据只有一个本机文件，什么都不会真的发出去。"""
import datetime as dt
import html as _html
import json
import os
import re
import threading
import zlib

from . import osutil
from .outlook import SafetyViolation

_lock = threading.RLock()
ME = "me@demo.test"


def _me():
    from . import accounts
    c = accounts.conf()
    return (c.get("account") if (c.get("mail") or {}).get("kind") == "demo" else ME).strip().lower()


def base(acc):
    """和真的邮箱一样，每个账号的编号错开。"""
    return 1000 if acc.strip().lower() == ME else 10 ** 6 + zlib.crc32(acc.strip().lower().encode()) % 1000 * 10 ** 5


def owns(acc, i):
    return base(acc) <= i < (10 ** 6 if base(acc) == 1000 else base(acc) + 10 ** 5)


def _path():
    from .engine import DATA
    return os.path.join(DATA, "demo.json" if _me() == ME else f"demo-{base(_me())}.json")


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"mails": {}, "drafts": {}, "sent": {}, "events": {}, "n": base(_me())}


class _Box:
    """读出来，改完自动存回去。"""

    def __enter__(self):
        _lock.acquire()
        self.d = _load()
        return self.d

    def __exit__(self, kind, *a):
        try:
            if kind is None:
                os.makedirs(os.path.dirname(_path()), exist_ok=True)
                osutil.write_json(_path(), self.d)
        finally:
            _lock.release()


def _new(d):
    d["n"] += 1
    return str(d["n"])


def fill(demo, now=None):
    """按场景包里的 demo 造一批邮件。day 是几天前，at 是几点；正文里的 {+3} 换成三天后的日期。"""
    now = now or dt.datetime.now()
    who = {p["name"]: p for p in demo["people"]}
    day = lambda n: (lambda d: f"{d.month}月{d.day}日")(now + dt.timedelta(days=int(n)))
    with _Box() as d:
        d.update(mails={}, drafts={}, sent={}, events={}, n=base(_me()))
        for m in demo["mails"]:
            t = now - dt.timedelta(days=m.get("day", 0))
            if m.get("at"):
                t = t.replace(hour=int(m["at"][:2]), minute=int(m["at"][3:]), second=0)
            t = min(t, now - dt.timedelta(minutes=5)).replace(microsecond=0)
            i, p = _new(d), who[m["from"]]
            sub = lambda s: re.sub(r"\{\+(\d+)\}", lambda x: day(x[1]), s)
            subj = sub(m["subject"])
            d["mails"][i] = {"id": i, "time": t.isoformat(), "subject": subj, "sender": p["email"], "sender_name": p["name"],
                             "conversation": re.sub(r"^(回复|转发)[:：]\s*", "", subj), "to": [_me()] + m.get("to", []), "cc": [], "body": sub(m["body"]),
                             "attachments": [a["name"] for a in m.get("files", [])], "files": m.get("files", []), "replied": False, "forwarded": False,
                             "flag": "not flagged", "late": bool(m.get("late"))}


def arrive():
    """把留着的几封「晚到」的邮件放进收件箱，用来演示补收。"""
    with _Box() as d:
        for m in d["mails"].values():
            m["late"] = False


def _order(folder="inbox"):
    d = _load()
    box = d["sent"] if str(folder).startswith("mail folder id") else {k: m for k, m in d["mails"].items() if not m.get("late")}
    return sorted(box.values(), key=lambda m: m["time"], reverse=True)


def _view(m, max_body=3000, with_body=True):
    r = {k: v for k, v in m.items() if k not in ("files", "late", "flag", "html")}
    r["body"] = m.get("body", "")[:max_body] if with_body else ""
    return dict(r, flag=m.get("flag", "not flagged"))


def _get(i):
    d = _load()
    m = d["mails"].get(str(i)) or d["sent"].get(str(i)) or d["drafts"].get(str(i))
    if not m:
        raise ValueError("找不到这封邮件")
    return m


# ---------------- 读 ----------------
def inbox_expr(account):
    return "inbox"


def recent_ids(folder, n, start=1):
    return [m["id"] for m in _order(folder)[start - 1:start - 1 + n]]


def iter_folder(folder, days, max_body=3000, with_body=True, batch=50, known=()):
    cut = (dt.datetime.now() - dt.timedelta(days=days)).isoformat()
    out = [_view(m, max_body, with_body) for m in _order(folder) if m["time"] >= cut and m["id"] not in known]
    for i in range(0, len(out), batch):
        yield out[i:i + batch]


def iter_new(folder, known, days, max_body=3000, with_body=True, batch=50):
    return iter_folder(folder, days, max_body, with_body, batch, known)


def fetch_sent(sent_folder_id, days):
    return [m for b in iter_folder("mail folder id 1", days) for m in b]


def read_body(msg_id, max_len=6000):
    return _get(msg_id)["body"][:max_len]


def read_html(msg_id):
    m = _get(msg_id)
    return m.get("html") or "<div>" + _html.escape(m["body"]).replace("\n", "<br>") + "</div>"


def get_recipients(msg_id):
    m = _get(msg_id)
    return m["to"], m["cc"]


def header_people(msg_id):
    m = _get(msg_id)
    return [("", e) for e in m["to"]], [("", e) for e in m["cc"]]


def message_class(msg_id):
    return "incoming message"


def inline_images(msg_id, cids, dest):
    return {}


def save_attachments(msg_id, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    out = []
    for a in _get(msg_id).get("files") or []:
        p = os.path.join(dest_dir, a["name"])
        if not os.path.exists(p):
            if a.get("rows"):
                import openpyxl
                wb = openpyxl.Workbook()
                wb.active.title = a.get("sheet") or "明细"
                for r in a["rows"]:
                    wb.active.append(r)
                wb.save(p)
            else:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(a.get("text") or "")
        out.append(p)
    return out


def message_states(msg_ids):
    d = _load()
    return {str(i): {"replied": m["replied"], "forwarded": m["forwarded"], "folder": "INBOX", "deleted": False, "flag": m["flag"]}
            for i in msg_ids for m in [d["mails"].get(str(i))] if m}


def message_flags(msg_ids):
    return {k: (v["replied"], v["forwarded"]) for k, v in message_states(msg_ids).items()}


# ---------------- 写（都只改本机的演示文件） ----------------
def set_flag(msg_id, state):
    if state not in ("not flagged", "not completed", "completed"):
        raise ValueError("旗标状态不对")
    with _Box() as d:
        d["mails"][str(msg_id)]["flag"] = state


def set_category(msg_id, category, on=True):
    pass


def open_message(msg_id):
    raise ValueError("演示模式里的邮件是虚构的，没有邮件软件可以打开")


def _flat(html):
    return _html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br ?/?>|</(p|div|tr)>", "\n", html)))


def create_draft(subject, html, to, cc=None, attachments=None, account=None, ref=None, inline=None):
    with _Box() as d:
        i = _new(d)
        d["drafts"][i] = {"id": i, "time": dt.datetime.now().isoformat(timespec="seconds"), "subject": subject, "html": html, "to": [x.lower() for x in to or []],
                          "cc": [x.lower() for x in cc or []], "body": _flat(html), "sender": _me(), "sender_name": "我",
                          "conversation": re.sub(r"^((回复|答复|转发|Re|Fw)[:：]\s*)+", "", subject, flags=re.I), "attachments": [os.path.basename(f) for f in attachments or []],
                          "ref": [str(ref[0]), ref[1]] if ref else None}
        return i


def update_draft(draft_id, subject, html):
    edit_draft(draft_id, subject, html)


def edit_draft(draft_id, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
    with _Box() as d:
        m = d["drafts"].get(str(draft_id))
        if not m:
            raise ValueError("这封草稿已经不在草稿箱里了")
        m.update({k: v for k, v in (("subject", subject), ("to", to), ("cc", cc)) if v is not None})
        if html is not None:
            m.update(html=html, body=_flat(html))
        m["attachments"] = [n for n in m["attachments"] if n not in set(drop)] + [os.path.basename(f) for f in add]
        return m["attachments"]


def draft_files(draft_id):
    return list(_load()["drafts"][str(draft_id)]["attachments"])


def delete_draft(draft_id):
    with _Box() as d:
        if not d["drafts"].pop(str(draft_id), None):
            raise ValueError("这封草稿已经不在草稿箱里了")


def list_drafts(account, limit=200):
    return [{k: m[k] for k in ("id", "time", "subject", "to", "cc", "attachments")} for m in sorted(_load()["drafts"].values(), key=lambda m: m["time"], reverse=True)][:limit]


def drafts_exist(draft_ids):
    d = _load()["drafts"]
    return {str(i): str(i) in d for i in draft_ids}


def draft_info(draft_id):
    m = _load()["drafts"].get(str(draft_id))
    if not m:
        raise ValueError("这封草稿已经不在草稿箱里了")
    return {"draft_id": str(draft_id), "subject": m["subject"], "to": m["to"], "cc": m["cc"]}


def send_confirmed_draft(draft_id):
    """演示：从草稿箱挪到已发送，不联网。仍然只认二次确认那一条路。"""
    import inspect
    caller = inspect.stack()[1]
    if not (caller.function in ("send_confirm", "send_auto") and caller.filename.endswith("compose.py")):
        raise SafetyViolation("安全红线拦截：发送只能由「你在界面上确认」或「你打开了直接发出的那条自动化」触发")
    with _Box() as d:
        m = d["drafts"].pop(str(draft_id))
        m["time"] = dt.datetime.now().isoformat(timespec="seconds")
        d["sent"][m["id"]] = m
        if m.get("ref") and m["ref"][0] in d["mails"]:
            d["mails"][m["ref"][0]]["replied" if m["ref"][1] == "reply" else "forwarded"] = True


def send_to_self(account, subject, html_body):
    return {"to": _me(), "via": "演示（没有真的发出）"}


# ---------------- 账号、日历 ----------------
def outlook_running():
    return True


def list_accounts():
    return [{"name": _me(), "email": _me(), "kind": "demo", "supported": True}]


def detect_ids(account):
    return {"sent_folder_id": 1, "calendar_id": 1}


def list_contacts():
    return []


def signature_html(name=""):
    return ""


def create_event(calendar_id, subject, start, minutes=30, notes="", reminder_minutes=1440):
    with _Box() as d:
        i = _new(d)
        d["events"][i] = {"id": i, "subject": subject, "start": start.isoformat(timespec="seconds"), "end": (start + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds"), "content": notes}
        return i


def set_event_subject(event_id, subject):
    with _Box() as d:
        d["events"][str(event_id)]["subject"] = subject


def set_event_time(event_id, start, minutes=30):
    with _Box() as d:
        d["events"][str(event_id)].update(start=start.isoformat(timespec="seconds"), end=(start + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds"))


def fetch_calendar(calendar_id, start, end):
    return [dict(e, location="", all_day=False, recurring=False, organizer="", ical="") for e in _load()["events"].values() if start.isoformat() <= e["start"] <= end.isoformat()]


def due_reminders():
    return []


def notify(title, message, subtitle=""):
    pass
