"""与 Windows 上的 Outlook 经典版通信（通过 Outlook 自带的 COM 接口，需要 pywin32）。

对外提供的函数和 outlook.py 一一对应（见 mail.py）。新版 Outlook 没有这个接口，读不了。

【安全红线】和 outlook.py 一致：只读邮件、存附件、写草稿、写日历提醒、改旗标和分类。
所有 Outlook 对象都包在 _Safe 里，碰到发送、删除、移动、回复、转发等指令直接拦截，不可关闭。
例外只有两处：send_to_self()（收件人锁死为你自己）和 send_confirmed_draft()（你在界面上二次确认之后，或你单独打开了直接发出的自动化）。
"""
import datetime as dt
import hashlib
import html as _html
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import zlib

from . import osutil
from .osutil import notify  # noqa: F401  统一接口的一部分（见 mail.py）
from .outlook import SafetyViolation, _ctl

SENT, CALENDAR = 2, 1                     # 上层按编号取「已发送」和日历，这里是固定值
F_DELETED, F_SENT, F_INBOX, F_CALENDAR, F_CONTACTS, F_DRAFTS, F_JUNK = 3, 5, 6, 9, 10, 16, 23
P = "http://schemas.microsoft.com/mapi/proptag/0x"
SMTP, CID, HIDDEN, MSGID, VERB = P + "39FE001F", P + "3712001F", P + "7FFE000B", P + "1035001F", P + "10810003"
SENDER_SMTP, REPLY_TO, REFS = P + "5D01001F", P + "1042001F", P + "1039001F"
NEW_OUTLOOK_MSG = ("连不上 Outlook 经典版。请确认电脑上装的是「Outlook（classic）」并且已经登录邮箱；"
                   "如果打开的是新版 Outlook，请关掉窗口右上角的「新 Outlook」开关，切回经典版")


class OutlookError(RuntimeError):
    pass


class Blocked(OutlookError):
    """Outlook 弹出安全提示（或别的弹窗），读取被拦住。继续读只会不停地弹，所以要停下来。"""


BLOCKED_MSG = "Outlook 弹出了安全提示，读取被拦住了，自动同步已暂停。请在弹窗里勾选「允许访问」并点「允许」，再点「立即同步」"


# ---------------- 安全红线 ----------------
_FORBIDDEN = {"send", "delete", "move", "moveto", "reply", "replyall", "forward", "respond", "remove", "removeall", "permanentlydelete",
              "execute", "sendandreceive", "forwardasvcal", "forwardasbusinesscard", "quit", "logoff"}
_BUSY = (-2147418111, -2147417846)        # Outlook 正忙，这一次没有执行，等一下再试


def _code(e):
    return getattr(e, "hresult", None) or (e.args[0] if e.args and isinstance(e.args[0], int) else None)


def _denied(e):
    """在 Outlook 的安全提示里点了「拒绝」：返回「操作被中止」，外面可能还包了一层。"""
    info = getattr(e, "excepinfo", None)
    return -2147467260 in (_code(e), info[5] if info and len(info) > 5 else None)


def _stop(e):
    """单封出错可以跳过；被安全红线或 Outlook 拦下的不能跳过，否则会存下一批没有发件人和正文的邮件。"""
    if isinstance(e, (SafetyViolation, Blocked)):
        raise e
    if _denied(e):
        raise Blocked(BLOCKED_MSG) from e


def _patient(f, *a):
    for i in range(40):
        try:
            return f(*a)
        except Exception as e:
            if _code(e) not in _BUSY or i == 39:
                raise
            time.sleep(0.25)


class _Safe:
    """包住一个 Outlook 对象：取到的下一级对象也会自动包住，禁止的指令在这里就停下。"""
    __slots__ = ("_o",)

    def __init__(self, o):
        object.__setattr__(self, "_o", o)

    @staticmethod
    def _check(name):
        if name.lower() in _FORBIDDEN:
            raise SafetyViolation(f"安全红线拦截：检测到禁止的 Outlook 指令「{name}」，本工具只允许写草稿，不允许发送/删除/移动邮件。")

    def __getattr__(self, name):
        self._check(name)
        v = _patient(getattr, self._o, name)
        if callable(v) and not hasattr(v, "_oleobj_"):
            return lambda *a: _wrap(_patient(v, *[x._o if isinstance(x, _Safe) else x for x in a]))
        return _wrap(v)

    def __setattr__(self, name, value):
        self._check(name)
        _patient(setattr, self._o, name, value._o if isinstance(value, _Safe) else value)


def _wrap(v):
    return _Safe(v) if hasattr(v, "_oleobj_") else v


# ---------------- 连接：所有 Outlook 操作排队在同一个线程里做（COM 的要求，也免得互相打架） ----------------
_jobs, _state, _start = queue.Queue(), {"thread": None, "app": None}, threading.Lock()


# 弹过安全提示就记下来（存成文件，重启电脑也算数）：后台不再自己去读，等本人点「立即同步」
_user = {"on": False, "hit": False}          # on 本人点的同步正在进行；hit 这次有没有又弹出来
GIVE_UP = 60                                 # 弹窗开着没人点，等这么久就放弃，不占着后面的操作


def _mark():
    from .engine import DATA
    return os.path.join(DATA, "outlook-blocked")


def held():
    """后台读取是不是因为 Outlook 弹窗暂停了。"""
    return os.path.exists(_mark())


def _hold():
    _user["hit"] = True
    if not held():
        os.makedirs(os.path.dirname(_mark()), exist_ok=True)
        with open(_mark(), "w", encoding="utf-8") as f:
            f.write(dt.datetime.now().isoformat(timespec="seconds"))


def resume():
    """本人点了同步：放行这一次。"""
    _user.update(on=True, hit=False)


def settled(ok):
    """这次同步结束。顺利读完、一次都没弹，才恢复自动同步。"""
    if ok and _user["on"] and not _user["hit"] and held():
        os.remove(_mark())
    _user["on"] = False


def dialog_open():
    """Outlook 是不是正开着一个等人点的弹窗。只看窗口在不在，不去点它。"""
    if not osutil.WIN:
        return False
    try:
        import ctypes
        from ctypes import wintypes as w
        u, k, hit = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32"), []
        kind = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumWindows.argtypes = [kind, w.LPARAM]
        u.IsWindowVisible.argtypes = [w.HWND]
        u.GetClassNameW.argtypes = u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.CloseHandle.argtypes = [w.HANDLE]

        def look(h, _):
            b = ctypes.create_unicode_buffer(600)
            u.GetClassNameW(h, b, 600)
            if b.value != "#32770" or not u.IsWindowVisible(h):
                return True
            u.GetWindowTextW(h, b, 600)
            if b.value != "Microsoft Outlook":       # 日历提醒等窗口标题不一样，不会挡住读取
                return True
            pid, n = w.DWORD(), w.DWORD(600)
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            p = k.OpenProcess(0x1000, False, pid.value)
            if p:
                if k.QueryFullProcessImageNameW(p, 0, b, ctypes.byref(n)) and b.value.lower().endswith("\\outlook.exe"):
                    hit.append(h)
                k.CloseHandle(p)
            return not hit
        u.EnumWindows(kind(look), 0)
        return bool(hit)
    except Exception:
        return False


def _await(job, wait):
    """等结果。发现弹窗就说明白，弹窗一直没人点就早点放弃。"""
    end, seen = time.time() + wait, None
    while not job["done"].wait(max(0.01, min(2, end - time.time()))):
        if dialog_open():
            seen = seen or time.time()
            _hold()
            from .engine import SCAN_STATUS
            if SCAN_STATUS["running"]:
                SCAN_STATUS["msg"] = "Outlook 弹出了安全提示，请勾选「允许访问」并点「允许」"
            if time.time() - seen >= GIVE_UP:
                return Blocked(BLOCKED_MSG)
        else:
            seen = None
        if time.time() >= end:
            return OutlookError("Outlook 一直没有响应，可能有弹窗在等你确认，请切到 Outlook 看一下")
    return None


def _connect():
    try:
        import win32com.client.dynamic as dyn
    except ImportError as e:
        raise OutlookError("缺少连接 Outlook 的组件，请关掉 MindDesk，重新双击「启动MindDesk.bat」，它会自动安装") from e
    try:
        return dyn.Dispatch("Outlook.Application")
    except Exception as e:
        raise OutlookError(NEW_OUTLOOK_MSG) from e


def _app():
    if _state["app"] is not None:
        try:
            _patient(getattr, _state["app"], "Version")
            return _state["app"]
        except Exception:                 # Outlook 被关掉过，重新连
            _state["app"] = None
    _state["app"] = _connect()
    return _state["app"]


def _loop():
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except ImportError:
        pass
    while True:
        job = _jobs.get()
        if not job["lock"].acquire(blocking=False):        # 等太久，调用的人已经放弃了：不要再做
            continue
        try:
            job["result"] = job["f"](_Safe(_app()).GetNamespace("MAPI"), *job["a"], **job["k"])
        except SafetyViolation as e:
            job["error"] = e
        except Exception as e:
            if isinstance(e, Blocked) or _denied(e):        # 点了「拒绝」：别再接着读，免得一直弹
                _hold()
                _user["on"] = False
                e = Blocked(BLOCKED_MSG)
            job["error"] = e if isinstance(e, (RuntimeError, ValueError)) else OutlookError("Outlook 出错：" + _why(e))
        job["done"].set()


def _why(e):
    info = getattr(e, "excepinfo", None)
    return str((info[2] if info and len(info) > 2 and info[2] else None) or getattr(e, "strerror", None) or e)[:300]


def _com(wait=300, bulk=False):
    """放到 Outlook 专用线程里执行；第一个参数 ns 由这里给。
    bulk：成批读取、后台会自己调用的。弹过安全提示后，这些要等本人点同步才做；单独打开一封、写草稿不受影响。"""
    def deco(f):
        import functools

        @functools.wraps(f)
        def run(*a, **k):
            if threading.current_thread() is _state["thread"]:
                return f(_Safe(_app()).GetNamespace("MAPI"), *a, **k)
            if bulk and held() and not _user["on"]:
                raise Blocked(BLOCKED_MSG)
            with _start:
                if not (_state["thread"] and _state["thread"].is_alive()):
                    _state["thread"] = threading.Thread(target=_loop, daemon=True, name="outlook")
                    _state["thread"].start()
            job = {"f": f, "a": a, "k": k, "done": threading.Event(), "lock": threading.Lock()}
            _jobs.put(job)
            late = _await(job, wait)
            if late:
                began = not job["lock"].acquire(blocking=False)
                if isinstance(late, Blocked):
                    _user["on"] = False
                raise type(late)(str(late) + ("。刚才的操作可能已经完成，请先核对再重试" if began and not bulk else ""))
            if "error" in job:
                raise job["error"]
            return job.get("result")
        import inspect
        sig = inspect.signature(f)
        run.__signature__ = sig.replace(parameters=list(sig.parameters.values())[1:])
        return run
    return deco


# ---------------- 编号：Outlook 用很长的文字编号，上层只认数字，这里做一张对照表 ----------------
_ready = set()


def _account():
    from .engine import load_config
    return (load_config().get("account") or "").strip().lower()


class _DB:
    def __init__(self):
        from .engine import DATA
        acc = "outlook:" + _account()
        p = os.path.join(DATA, "mailbox", "ol-" + hashlib.md5(acc.encode()).hexdigest()[:12] + ".db")
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        self.c = sqlite3.connect(p, timeout=30)
        self.c.row_factory = sqlite3.Row
        if p not in _ready:
            self.c.executescript("""
            CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, entry TEXT UNIQUE, store TEXT, mid TEXT, lost TEXT);
            """)
            if not self.c.execute("SELECT 1 FROM sqlite_sequence WHERE name='items'").fetchone():
                # 每个账号的编号错开，附件文件夹不会和别的账号混在一起
                self.c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('items', ?)", (2 * 10 ** 13 + zlib.crc32(acc.encode()) % 100000 * 10 ** 8,))
            self.c.commit()
            _ready.add(p)

    def __enter__(self):
        return self.c

    def __exit__(self, et, e, tb):
        (self.c.rollback if et else self.c.commit)()
        self.c.close()


def _ids(entries, store):
    """一批 Outlook 编号换成数字编号，没见过的新分配。"""
    with _DB() as d:
        for e in entries:
            d.execute("INSERT INTO items(entry, store) SELECT ?, ? WHERE NOT EXISTS(SELECT 1 FROM items WHERE entry=?)", (e, store, e))
        return [str(d.execute("SELECT id FROM items WHERE entry=?", (e,)).fetchone()[0]) for e in entries]


def _store(ns, account=None):
    """这个账号自己的邮箱数据（电脑上可能登录了好几个账号）。"""
    acc = (account or _account()).strip().lower()
    accs = ns.Accounts
    for i in range(1, accs.Count + 1):
        a = accs.Item(i)
        if acc in (_try(lambda: a.SmtpAddress, "").lower(), _try(lambda: a.DisplayName, "").lower()):
            return a.DeliveryStore
    raise OutlookError("Outlook 里找不到这个邮箱账号：可能还没登录完，或者账号改了。还不行就到「设置」里核对邮箱地址")


def _try(f, default=None):
    try:
        v = f()
        return default if v is None else v
    except Exception as e:
        _stop(e)
        return default


def _prop(o, name, default=""):
    return _try(lambda: o.PropertyAccessor.GetProperty(name), default)


def _time(v):
    """Outlook 给的是本地时间，但会被标成 UTC：只取数字，不做时区换算。"""
    return dt.datetime(v.year, v.month, v.day, v.hour, v.minute, v.second)


def _find(ns, mid):
    """邮件被移到别的文件夹后编号会变：按邮件自带的 Message-ID 找回来。"""
    flt = "@SQL=\"" + MSGID + "\" = '" + mid.replace("'", "''") + "'"
    st = _store(ns)
    todo, seen = [_try(lambda k=k: st.GetDefaultFolder(k)) for k in (F_INBOX, F_DELETED, F_JUNK)] + [_try(lambda: st.GetRootFolder())], set()
    while todo and len(seen) < 150:
        f = todo.pop(0)
        if f is None or f.EntryID in seen:
            continue
        seen.add(f.EntryID)
        if _try(lambda: f.DefaultItemType, 0) == 0:
            hit = _try(lambda: f.Items.Restrict(flt).GetFirst())
            if hit is not None:
                return hit
        subs = _try(lambda: f.Folders)
        todo += [subs.Item(i) for i in range(1, subs.Count + 1)] if subs is not None else []
    return None


def _item(ns, i, find=True):
    with _DB() as d:
        r = d.execute("SELECT * FROM items WHERE id=?", (int(i),)).fetchone()
    if not r:
        raise OutlookError("找不到这封邮件，它可能属于之前用的邮箱")
    it = _try(lambda: ns.GetItemFromID(r["entry"], r["store"]))
    today = dt.date.today().isoformat()
    if it is None and find and r["mid"] and r["lost"] != today:
        it = _find(ns, r["mid"])
        with _DB() as d:
            if it is None:                                 # 今天找过、没有：不反复翻所有文件夹
                d.execute("UPDATE items SET lost=? WHERE id=?", (today, r["id"]))
            else:
                d.execute("DELETE FROM items WHERE entry=? AND id<>?", (it.EntryID, r["id"]))
                d.execute("UPDATE items SET entry=?, lost=NULL WHERE id=?", (it.EntryID, r["id"]))
    if it is None:
        raise OutlookError("这封邮件在 Outlook 里找不到了，可能已经删除，或者移到了别的邮箱")
    return it


# ---------------- 读邮件 ----------------
_ex = {}                                   # 公司内部地址 → 邮箱地址


def _entry_smtp(ae):
    u = _try(lambda: ae.GetExchangeUser()) or _try(lambda: ae.GetExchangeDistributionList())
    return _try(lambda: u.PrimarySmtpAddress, "") if u is not None else ""


def _addr(r):
    """收件人的邮箱地址：公司内部的人在 Outlook 里是一串内部地址，要换成普通邮箱地址。"""
    a = _try(lambda: r.Address, "") or ""
    if "@" in a and not a.startswith("/"):
        return a.lower()
    if a not in _ex:
        got = _prop(r, SMTP) or _entry_smtp(_try(lambda: r.AddressEntry))
        if not got:
            return a.lower()
        _ex[a] = got.lower()
    return _ex[a]


def _people(it):
    """[(种类, 姓名, 邮箱)]，种类 1 收件人、2 抄送、3 密送。"""
    rs = it.Recipients
    return [(r.Type, _ctl(_try(lambda: r.Name, "")), _addr(r)) for r in (rs.Item(i) for i in range(1, rs.Count + 1))]


def _sender(it):
    a = _try(lambda: it.SenderEmailAddress, "") or ""
    if "@" in a and not a.startswith("/"):
        return a.lower()
    if a not in _ex:
        got = _prop(it, SENDER_SMTP) or _entry_smtp(_try(lambda: it.Sender))
        if not got:
            return a.lower()
        _ex[a] = got.lower()
    return _ex[a]


def _atts(it, html=None):
    """[(附件, 文件名, 图片编号)]，图片编号不为空表示它是正文里的图片。"""
    at = it.Attachments
    if not at.Count:
        return []
    html = (_try(lambda: it.HTMLBody, "") if html is None else html) or ""
    out = []
    for i in range(1, at.Count + 1):
        a = at.Item(i)
        cid = _prop(a, CID)
        out.append((a, _ctl(_try(lambda: a.FileName, "") or _try(lambda: a.DisplayName, "") or "附件"),
                    cid if cid and (("cid:" + cid) in html or _prop(a, HIDDEN, False)) else ""))
    return out


def _flag(it):
    return {1: "completed", 2: "not completed"}.get(_try(lambda: it.FlagStatus, 0), "not flagged")


def _msg(it, i, t, max_body, with_body):
    ps, verb = _people(it), _prop(it, VERB, 0)
    mid = _prop(it, MSGID)
    if mid:
        with _DB() as d:
            d.execute("UPDATE items SET mid=? WHERE id=?", (mid, int(i)))
    return {"id": i, "time": t, "subject": _ctl(_try(lambda: it.Subject, "")), "sender_name": _ctl(_try(lambda: it.SenderName, "")),
            "sender": _sender(it), "to": [a for k, _, a in ps if k == 1 and a], "cc": [a for k, _, a in ps if k == 2 and a],
            "attachments": [n for _, n, cid in _atts(it) if not cid], "is_read": not _try(lambda: it.UnRead, False),
            "replied": verb in (102, 103), "forwarded": verb == 104,
            "conversation": str(_try(lambda: it.ConversationID, "") or _try(lambda: it.ConversationTopic, "")),
            "body": _text(it)[:max_body] if with_body else ""}


def _text(it):
    return _ctl((_try(lambda: it.Body, "") or "").replace("\r\n", "\n").replace("\r", "\n"))


@_com(bulk=True)
def _heads(ns, folder, days, limit=0):
    """从新到旧：[(编号, 时间, Outlook 编号)]。一次成批取，几千封也很快。"""
    st = _store(ns)
    f = st.GetDefaultFolder(F_INBOX if folder == "inbox" else F_SENT)
    since = dt.datetime.now() - dt.timedelta(days=days)
    tb = f.GetTable(f"[ReceivedTime] >= '{since:%Y-%m-%d %H:%M}'")
    tb.Columns.Add("ReceivedTime")
    tb.Sort("ReceivedTime", True)
    out, names = [], [tb.Columns.Item(i).Name for i in range(1, tb.Columns.Count + 1)]
    e, t, c = (names.index(x) for x in ("EntryID", "ReceivedTime", "MessageClass"))
    while not tb.EndOfTable and not (limit and len(out) >= limit):
        for r in tb.GetArray(200) or ():
            if r[t] is not None and str(r[c] or "").startswith(("IPM.Note", "IPM.Schedule.Meeting")):
                out.append((r[e], _time(r[t]).isoformat(timespec="seconds")))
    return [(i, t, e) for i, (e, t) in zip(_ids([e for e, _ in out], st.StoreID), out)]


@_com(bulk=True)
def _load(ns, part, max_body, with_body):
    out, err = [], None
    for i, t, _ in part:
        try:
            out.append(_msg(_item(ns, i, False), i, t, max_body, with_body))
        except Exception as e:             # 单独一封读不了就跳过；整批都读不了才报错
            _stop(e)
            err = e
    if err and not out:
        raise OutlookError("读取邮件失败：" + _why(err))
    return out


def inbox_expr(account):
    return "inbox"


def recent_ids(folder, n, start=1):
    return [x[0] for x in _heads(folder, 14, n + start - 1)[start - 1:start - 1 + n]]


def iter_new(folder, known, days, max_body=3000, with_body=True, batch=50):
    """最近 days 天里还没记录过的邮件，一批批给。known：{已有的邮件编号: 时间}。"""
    return iter_folder(folder, days, max_body, with_body, batch, known)


def iter_folder(folder, days, max_body=3000, with_body=True, batch=50, known=()):
    rows = [x for x in _heads(folder, days) if x[0] not in known]
    step = min(batch, 25)                  # 批次小一点，界面上的操作不用等太久
    for k in range(0, len(rows), step):
        got = _load(rows[k:k + step], max_body, with_body)
        if got:
            yield got


def fetch_sent(sent_folder_id, days):
    return [m for b in iter_folder("sent", days, 0, with_body=False) for m in b]


@_com(60)
def read_body(ns, msg_id, max_len=6000):
    return _text(_item(ns, msg_id))[:max_len]


@_com(60)
def read_html(ns, msg_id):
    it = _item(ns, msg_id)
    return _try(lambda: it.HTMLBody, "") or "<div>" + _html.escape(_text(it)).replace("\n", "<br>") + "</div>"


@_com(60)
def get_recipients(ns, msg_id):
    ps = _people(_item(ns, msg_id))
    return [a for k, _, a in ps if k == 1], [a for k, _, a in ps if k == 2]


@_com(60)
def header_people(ns, msg_id):
    ps = _people(_item(ns, msg_id))
    return [(n, a) for k, n, a in ps if k == 1], [(n, a) for k, n, a in ps if k == 2]


def _save(a, name, dest, used):
    """附件名来自外部，去掉路径后再保存；同一封里重名的加序号。"""
    from .newmail import _safe
    name = _safe(name).lstrip(".") or "附件"
    stem, ext = os.path.splitext(name)
    n = 1
    while name.lower() in used:
        n += 1
        name = f"{stem}({n}){ext}"
    used.add(name.lower())
    path = os.path.abspath(os.path.join(dest, name))
    if not os.path.exists(path):
        a.SaveAsFile(path)
    return path


@_com()
def save_attachments(ns, msg_id, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    used, out = set(), []
    for a, name, cid in _atts(_item(ns, msg_id)):
        if not cid:
            p = _try(lambda: _save(a, name, dest_dir, used))       # 云附件等存不下来的跳过
            if p and os.path.exists(p):
                out.append(p)
    return out


@_com()
def inline_images(ns, msg_id, cids, dest):
    """正文里的图片存成文件：{cid: 路径}。"""
    os.makedirs(dest, exist_ok=True)
    used, out = set(), {}
    for a, name, cid in _atts(_item(ns, msg_id)):
        if cid in cids and cid not in out:
            p = _try(lambda: _save(a, name, dest, used))
            if p:
                out[cid] = p
    return out


@_com(bulk=True)
def message_states(ns, msg_ids):
    res, st = {}, _store(ns) if msg_ids else None
    gone = [p for p in (_try(lambda k=k: st.GetDefaultFolder(k).FolderPath, "") for k in (F_DELETED, F_JUNK)) if p] if st else []
    for i in msg_ids:
        try:
            it = _item(ns, i)
            f, verb = it.Parent, _prop(it, VERB, 0)
            path = _try(lambda: f.FolderPath, "")
            res[str(i)] = {"replied": verb in (102, 103), "forwarded": verb == 104, "flag": _flag(it), "folder": _try(lambda: f.Name, ""),
                           "deleted": any(path == p or path.startswith(p + "\\") for p in gone)}
        except Exception as e:
            _stop(e)
            continue
    return res


def message_flags(msg_ids):
    return {k: (v["replied"], v["forwarded"]) for k, v in message_states(msg_ids).items()}


@_com(60)
def set_flag(ns, msg_id, state):
    if state not in ("not flagged", "not completed", "completed"):
        raise ValueError("旗标状态不对")
    it = _item(ns, msg_id)
    if state == "not flagged":
        it.ClearTaskFlag()
    elif state == "not completed":
        it.MarkAsTask(4)                   # 4 = 不带日期
    else:
        it.FlagStatus = 1
    it.Save()


def _sep():
    """分类之间的分隔符跟着 Windows 的地区设置走。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International") as k:
            return winreg.QueryValueEx(k, "sList")[0] or ","
    except (ImportError, OSError):
        return ","


@_com(60)
def _set_category(ns, msg_id, category, on):
    it = _item(ns, msg_id)
    cats = [x.strip() for x in re.split("[,;]", _try(lambda: it.Categories, "") or "") if x.strip()]
    if (category in cats) == bool(on):
        return
    if on and _try(lambda: ns.Categories.Item(category)) is None:
        _try(lambda: ns.Categories.Add(category))
    it.Categories = (_sep() + " ").join(cats + [category] if on else [x for x in cats if x != category])
    it.Save()


def set_category(msg_id, category, on=True):
    """给原邮件添加/去掉分类标签（Outlook 里的颜色类别），失败忽略。"""
    try:
        _set_category(msg_id, category, on)
    except SafetyViolation:
        raise
    except Exception:
        pass


@_com(30)
def message_class(ns, msg_id):
    return "incoming message" if str(_item(ns, msg_id).MessageClass).startswith("IPM.Note") else "meeting message"


@_com(60)
def open_message(ns, msg_id):
    it = _item(ns, msg_id)
    it.Display()
    _try(lambda: it.GetInspector.Activate())


# ---------------- 草稿 ----------------
def _put_pics(m, html, inline=None):
    """正文和签名里的图片放进邮件，已经有的不重复放。返回可以写进邮件的正文。"""
    html, sign = _sign_pics(html or " ")
    have = {cid for _, _, cid in _atts(m, html) if cid}
    for cid, path in list(inline or []) + sign:
        if ("cid:" + cid) in html and cid not in have:
            a = m.Attachments.Add(os.path.abspath(path), 1, 0)
            a.PropertyAccessor.SetProperty(CID, cid)
            _try(lambda: a.PropertyAccessor.SetProperty(HIDDEN, True))
    return html


@_com()
def create_draft(ns, subject, html, to, cc=None, attachments=None, account=None, ref=None, inline=None):
    """在这个账号的草稿箱里存一封草稿（绝不发送），返回草稿编号。正文里的图片放在原来的位置。"""
    st = _store(ns, account)
    m = st.GetDefaultFolder(F_DRAFTS).Items.Add(0)
    html = _put_pics(m, html, inline)
    for f in attachments or []:
        m.Attachments.Add(os.path.abspath(f), 1)
    m.Subject = str(subject or "")
    m.HTMLBody = html
    for kind, lst in ((1, to), (2, cc)):
        for x in lst or []:
            m.Recipients.Add(x).Type = kind
    m.Recipients.ResolveAll()
    if ref and ref[1] == "reply":
        mid = _try(lambda: _prop(_item(ns, ref[0]), MSGID), "")
        if mid:                            # 对方的邮件软件靠这个把回复归到同一个对话
            _try(lambda: m.PropertyAccessor.SetProperty(REPLY_TO, mid))
            _try(lambda: m.PropertyAccessor.SetProperty(REFS, mid))
    m.Save()
    return _ids([m.EntryID], st.StoreID)[0]


@_com()
def list_drafts(ns, account, limit=200):
    st = _store(ns, account)
    items, out = st.GetDefaultFolder(F_DRAFTS).Items, []
    items.Sort("[LastModificationTime]", True)
    for k in range(1, min(items.Count, limit) + 1):
        try:
            it = items.Item(k)
            if not str(it.MessageClass).startswith("IPM.Note"):
                continue
            ps = _people(it)
            out.append({"id": _ids([it.EntryID], st.StoreID)[0], "time": _time(it.LastModificationTime).isoformat(timespec="seconds"),
                        "subject": _ctl(_try(lambda: it.Subject, "")), "to": [a for t, _, a in ps if t == 1], "cc": [a for t, _, a in ps if t == 2],
                        "attachments": [n for _, n, cid in _atts(it) if not cid]})
        except Exception as e:
            _stop(e)
            continue
    return sorted(out, key=lambda x: x["time"], reverse=True)


def _draft(ns, i):
    """还在草稿箱里、没发出去的那一封；不在就是 None。"""
    it = _try(lambda: _item(ns, i, False))
    if it is None or _try(lambda: it.Sent, True):
        return None
    box = _store(ns).GetDefaultFolder(F_DRAFTS)
    return it if _try(lambda: it.Parent.EntryID, "") == box.EntryID else None


def _must_draft(ns, i):
    it = _draft(ns, i)
    if it is None:
        raise OutlookError("这封草稿已经不在草稿箱里了（可能已发出或删除），请刷新列表")
    return it


@_com(120, bulk=True)
def drafts_exist(ns, draft_ids):
    return {str(i).strip(): _draft(ns, i) is not None for i in draft_ids if str(i).strip().isdigit()}


def _info(it, draft_id):
    ps = _people(it)
    return {"draft_id": str(draft_id), "subject": _ctl(_try(lambda: it.Subject, "")), "to": [a for k, _, a in ps if k == 1],
            "cc": [a for k, _, a in ps if k in (2, 3)]}


@_com(60)
def draft_info(ns, draft_id):
    return _info(_must_draft(ns, draft_id), draft_id)


@_com(120)
def update_draft(ns, draft_id, subject, html):
    """改写一封草稿的主题和正文（不发送），收件人和附件不变。"""
    it = _must_draft(ns, draft_id)
    it.Subject = str(subject or "")
    it.HTMLBody = _put_pics(it, html)
    it.Save()


# ---------------- 发送（只有两条路） ----------------
@_com(120)
def _submit(ns, draft_id, only=None):
    """真正发出一封草稿。only：收件人必须正好是这一个。"""
    it = _must_draft(ns, draft_id)
    info = _info(it, draft_id)
    if only and (info["to"] != [only] or info["cc"]):
        raise SafetyViolation(f"安全红线拦截：收件人核对不通过 {info}，已停止发送（草稿留在草稿箱）")
    if not info["to"] and not info["cc"]:
        raise OutlookError("这封草稿没有收件人")
    it._o.Send()


def send_confirmed_draft(draft_id):
    """发送一封草稿。只能由 compose.send_confirm（你二次确认后）或 compose.send_auto（你单独打开了直接发出的自动化）调用（见模块说明）。"""
    import inspect
    caller = inspect.stack()[1]
    if not (caller.function in ("send_confirm", "send_auto") and caller.filename.endswith("compose.py")):
        raise SafetyViolation("安全红线拦截：发送只能由「你在界面上确认」或「你打开了直接发出的那条自动化」触发")
    _submit(draft_id)


def send_to_self(account, subject, html_body):
    """发一封邮件给自己（只用于每日总结 / 测试），发送前核对收件人只有你自己。"""
    me = _account()
    if not me or account.strip().lower() != me:
        raise SafetyViolation("安全红线拦截：本机发送只能发给你自己")
    _submit(create_draft(subject, html_body, [me], account=me), me)
    return {"to": me, "via": "outlook"}


# ---------------- 账号、签名、联系人 ----------------
def outlook_running():
    """Outlook 经典版是否已打开（不会把它启动起来）。"""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OUTLOOK.EXE", "/NH", "/FO", "CSV"], capture_output=True, timeout=20, creationflags=osutil.NO_WINDOW)
        return b"outlook.exe" in r.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def installed():
    """装没装 Outlook 经典版。"""
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"))
        return True
    except (ImportError, OSError):
        return False


@_com(120)
def list_accounts(ns):
    """Outlook 里的邮箱账号。能连上它自己的收件箱就支持，不分 Exchange、Microsoft 365、IMAP 还是 POP。"""
    out, accs = [], ns.Accounts
    for i in range(1, accs.Count + 1):
        a = accs.Item(i)
        mail = (_try(lambda: a.SmtpAddress, "") or "").lower()
        if mail and mail not in [x["email"] for x in out]:
            out.append({"name": mail, "email": mail, "kind": {0: "exchange", 1: "imap", 2: "pop"}.get(_try(lambda: a.AccountType, 5), "outlook"),
                        "supported": _try(lambda: a.DeliveryStore.GetDefaultFolder(F_INBOX)) is not None})
    return out


@_com(60)
def detect_ids(ns, account):
    st = _store(ns, account)
    return {"sent_folder_id": SENT if _try(lambda: st.GetDefaultFolder(F_SENT)) is not None else None,
            "calendar_id": CALENDAR if _try(lambda: st.GetDefaultFolder(F_CALENDAR)) is not None else None}


def _sign_dir():
    name = "Signatures"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Office\16.0\Common\General") as k:
            name = winreg.QueryValueEx(k, "Signatures")[0] or name
    except (ImportError, OSError):
        pass
    return os.path.join(os.environ.get("APPDATA") or "", "Microsoft", name)


def signature_html(name):
    """签名的原样内容；里面的图片先指到本机文件，写草稿时再放进邮件。"""
    if not name or name != os.path.basename(name):
        return ""
    d = _sign_dir()
    try:
        with open(os.path.join(d, name + ".htm"), "rb") as f:
            raw = f.read()
    except OSError:
        return ""
    cs = re.search(rb"charset=[\"']?([\w-]+)", raw[:3000])
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig" if raw[:3] == b"\xef\xbb\xbf" else cs.group(1).decode() if cs else "utf-8"
    try:
        s = raw.decode({"gb2312": "gb18030", "gbk": "gb18030"}.get(enc.lower(), enc), "replace")
    except LookupError:
        s = raw.decode("utf-8", "replace")
    s = re.sub(r"(?s)<!--\[if.*?<!\[endif\]-->|<!\[if[^>]*>|<!\[endif\]>", "", s)
    css = "".join(re.findall(r"(?is)<style\b.*?</style>", s.split("<body", 1)[0]))
    body = re.search(r"(?is)<body[^>]*>(.*?)</body>", s)

    def local(m):
        p = os.path.abspath(os.path.join(d, urllib.parse.unquote(m.group(2)).replace("\\", "/")))
        return f'src="{_FILE}{urllib.parse.quote(os.path.relpath(p, d).replace(os.sep, "/"))}"' if _inside(p, d) else 'src=""'
    return css + re.sub(r"""(?i)\bsrc=(["'])(?!https?:|data:|cid:)(.*?)\1""", local, body.group(1) if body else s)


_FILE = "mdsign:"


def _inside(p, d):
    return os.path.isfile(p) and os.path.realpath(p).startswith(os.path.realpath(d) + os.sep)


def _sign_pics(html):
    """签名里的图片换成邮件内的图片：(正文, [(cid, 路径)])。只认签名文件夹里的文件。"""
    d, pics = _sign_dir(), []

    def put(m):
        p = os.path.abspath(os.path.join(d, urllib.parse.unquote(m.group(1))))
        if not _inside(p, d):
            return 'src=""'
        cid = f"sign{len(pics) + 1}@minddesk"
        pics.append((cid, p))
        return f'src="cid:{cid}"'
    return re.sub(r'src="' + _FILE + r'([^"]*)"', put, html), pics


def signatures():
    """Outlook 里现有的签名（只读）：[{name, text}]，text 是去掉格式的预览。"""
    try:
        names = sorted(n[:-4] for n in os.listdir(_sign_dir()) if n.lower().endswith(".htm"))
    except OSError:
        return []
    out = []
    for n in names[:20]:
        t = re.sub(r"(?is)<(style|script|head|title)\b.*?</\1>|<!--.*?-->", "", signature_html(n))
        t = _html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br[^>]*>|</(p|div|tr)>", "\n", re.sub(r"\s*\n\s*", " ", t))))
        out.append({"name": n, "text": "\n".join(x.strip() for x in t.replace("\xa0", " ").splitlines() if x.strip())[:300]})
    return out


@_com()
def list_contacts(ns):
    items, out = _store(ns).GetDefaultFolder(F_CONTACTS).Items, []
    for i in range(1, min(items.Count, 5000) + 1):
        c = items.Item(i)
        if _try(lambda: c.Class, 0) != 40:                 # 40 = 联系人（通讯组等跳过）
            continue
        e = _try(lambda: c.Email1Address, "") or ""
        if "@" not in e and e:
            r = _try(lambda: ns.CreateRecipient(e))
            e = _addr(r) if r is not None and _try(lambda: r.Resolve(), False) else ""
        name = _ctl(_try(lambda: c.FullName, "") or "").strip()
        if name and "@" in e:
            out.append({"name": name, "email": e.lower(), "title": _try(lambda: c.JobTitle, "").strip(), "department": _try(lambda: c.Department, "").strip()})
    return out


# ---------------- 日历 ----------------
def _cal(ns):
    return _store(ns).GetDefaultFolder(F_CALENDAR)


@_com(60)
def create_event(ns, calendar_id, subject, start, minutes=30, notes="", reminder_minutes=1440):
    ev = _cal(ns).Items.Add(1)
    ev.Subject, ev.Start, ev.Duration, ev.Body = subject, f"{start:%Y-%m-%d %H:%M}", int(minutes), notes or ""
    ev.ReminderSet, ev.ReminderMinutesBeforeStart = True, int(reminder_minutes)
    ev.Save()
    return _ids([ev.EntryID], _store(ns).StoreID)[0]


@_com(60)
def set_event_subject(ns, event_id, subject):
    ev = _item(ns, event_id, False)
    ev.Subject = subject
    ev.Save()


@_com(60)
def set_event_time(ns, event_id, start, minutes=30):
    ev = _item(ns, event_id, False)
    ev.Start, ev.Duration = f"{start:%Y-%m-%d %H:%M}", int(minutes)
    ev.Save()


@_com(180, bulk=True)
def fetch_calendar(ns, calendar_id, start, end):
    """读取 [start, end] 之间的日程（只读）。重复会议由 Outlook 自己展开成每一次。"""
    items = _cal(ns).Items
    items.Sort("[Start]")                  # 先按开始时间排，再打开「展开重复」，顺序不能反
    items.IncludeRecurrences = True
    got = items.Restrict(f"[Start] <= '{end:%Y-%m-%d %H:%M}' AND [End] >= '{start:%Y-%m-%d %H:%M}'")
    out, ev, ids, st = [], got.GetFirst(), {}, _store(ns).StoreID
    while ev is not None and len(out) < 2000:
        s, e = _time(ev.Start), _time(ev.End)
        if s <= end and e >= start:
            k = ev.EntryID
            if k not in ids:
                ids[k] = _ids([k], st)[0]
            ps = _try(lambda: _people(ev), []) if _try(lambda: ev.MeetingStatus, 0) else []
            org = _try(lambda: ev.GetOrganizer())
            out.append({"id": ids[k], "subject": _ctl(_try(lambda: ev.Subject, "")), "start": s.isoformat(timespec="seconds"),
                        "end": e.isoformat(timespec="seconds"), "location": _ctl(_try(lambda: ev.Location, "")),
                        "all_day": bool(_try(lambda: ev.AllDayEvent, False)), "recurring": bool(_try(lambda: ev.IsRecurring, False)),
                        "organizer": _org(org), "ical": _ical(ps), "content": _text(ev)[:2500]})
        ev = got.GetNext()
    return out


def _org(ae):
    a = (_try(lambda: ae.Address, "") or "") if ae is not None else ""
    if "@" in a and not a.startswith("/"):
        return a.lower()
    if a and a not in _ex:
        _ex[a] = (_entry_smtp(ae) or "").lower()
    return _ex.get(a, "")


def _ical(ps):
    """参会人写成日历文件的格式，上层统一按这个格式读。"""
    clean = lambda n: re.sub(r'[";:\r\n]', " ", n)
    return "BEGIN:VEVENT\n" + "".join(f'ATTENDEE;CN="{clean(n)}":mailto:{a}\n' for _, n, a in ps if a) + "END:VEVENT\n"


def due_reminders():
    """Outlook 自己会弹日历提醒，这里不用管。"""
    return []
