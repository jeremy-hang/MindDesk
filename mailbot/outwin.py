"""与 Windows 上的 Outlook 经典版通信（通过 Outlook 自带的 COM 接口，需要 pywin32）。

对外提供的函数和 outlook.py 一一对应（见 mail.py）。新版 Outlook 没有这个接口，读不了。

【安全红线】和 outlook.py 一致：只读邮件、存附件、写草稿、写日历提醒、改旗标和分类。
所有 Outlook 对象都包在 _Safe 里，碰到发送、删除、移动、回复、转发等指令直接拦截，不可关闭。
例外只有三处：send_to_self()（收件人锁死为你自己）、send_confirmed_draft()（你在界面上二次确认之后，或你单独打开了直接发出的自动化）、
_cut()（删草稿箱里的一封草稿，进「已删除邮件」；或者换它里面的附件、收件人。先核对没发出、确实在草稿箱里）。
"""
import contextlib
import datetime as dt
import email
import email.utils
import hashlib
import html as _html
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zlib

from . import accounts, markup, osutil
from .osutil import notify  # noqa: F401  统一接口的一部分（见 mail.py）
from .outlook import Later, NotInPlace, SafetyViolation, _ctl

SENT, CALENDAR = 2, 1                     # 上层按编号取「已发送」和日历，这里是固定值
F_DELETED, F_SENT, F_INBOX, F_CALENDAR, F_CONTACTS, F_DRAFTS, F_JUNK = 3, 5, 6, 9, 10, 16, 23
P = "http://schemas.microsoft.com/mapi/proptag/0x"
SMTP, CID, HIDDEN, MSGID, VERB = P + "39FE001F", P + "3712001F", P + "7FFE000B", P + "1035001F", P + "10810003"
TO_ME, CC_ME = P + "0057000B", P + "0058000B"
HEADERS, HAS_ATT = P + "007D001F", P + "0E1B000B"
BODY = P + "1000001F"                        # 正文。列表里只给开头 255 个字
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
    if isinstance(e, (SafetyViolation, Blocked, Later)):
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


# 读一个属性要跨进程问 Outlook，来回次数就是读信快慢的关键。通用的写法每拿到一个对象，都要先问三四次「你是什么类型」，
# 每个属性再问一次编号。这里直接调用：同一类对象的属性编号是固定的，问过一次就记住。
_METHODS = set("""Activate ActiveExplorer Add ClearTaskFlag Close CreateRecipient Display GetArray GetDefaultFolder GetExchangeDistributionList GetExchangeUser GetFirst GetFolderFromID GetItemFromID
    GetNamespace GetNext GetOrganizer GetProperty GetRootFolder GetTable Item MarkAsTask Resolve ResolveAll Restrict Save SaveAsFile SetProperty Sort""".split())
_TYPES = {"GetNamespace": "ns", "Accounts": "accs", "DeliveryStore": "store", "GetDefaultFolder": "folder", "GetFolderFromID": "folder", "GetRootFolder": "folder", "GetTable": "table",
          "Columns": "cols", "Recipients": "rcps", "Attachments": "atts", "PropertyAccessor": "pa", "Items": "items", "Restrict": "items", "Folders": "folders",
          "AddressEntry": "ae", "Sender": "ae", "GetOrganizer": "ae", "GetExchangeUser": "eu", "GetExchangeDistributionList": "edl", "CreateRecipient": "rcp"}
_MEMBER = {"accs": "acc", "cols": "col", "rcps": "rcp", "atts": "att", "folders": "folder"}      # 集合里取出来的是哪一类；邮件夹里什么都有，不记
_dispid = {}


def _is_raw(o):
    return type(o).__name__ == "PyIDispatch"


class _Safe:
    """包住一个 Outlook 对象：取到的下一级对象也会自动包住，禁止的指令在这里就停下。"""
    __slots__ = ("_o", "_t", "_own")

    def __init__(self, o, t=None):
        object.__setattr__(self, "_o", o)
        object.__setattr__(self, "_t", t)
        object.__setattr__(self, "_own", {} if t is None else _dispid.setdefault(t, {}))

    def _ask(self, name, flags, *a):
        i = self._own.get(name)
        if i is None:
            i = self._own[name] = _patient(self._o.GetIDsOfNames, 0, name)
        return _patient(self._o.Invoke, i, 0, flags, flags != 4, *a)

    @staticmethod
    def _check(name):
        if name.lower() in _FORBIDDEN:
            raise SafetyViolation(f"安全红线拦截：检测到禁止的 Outlook 指令「{name}」，本工具只允许写草稿，不允许发送/删除/移动邮件。")

    def __getattr__(self, name):
        self._check(name)
        if _is_raw(self._o):
            t = _TYPES.get(name) or (_MEMBER.get(self._t) if name in ("Item", "Add") else None)
            if name in _METHODS:
                return lambda *a: _wrap(self._ask(name, 3, *[x._o if isinstance(x, _Safe) else x for x in a]), t)
            return _wrap(self._ask(name, 2), t)
        v = _patient(getattr, self._o, name)
        if callable(v) and not hasattr(v, "_oleobj_"):
            return lambda *a: _wrap(_patient(v, *[x._o if isinstance(x, _Safe) else x for x in a]))
        return _wrap(v)

    def __setattr__(self, name, value):
        self._check(name)
        if _is_raw(self._o):
            self._ask(name, 4, value._o if isinstance(value, _Safe) else value)
            return
        _patient(setattr, self._o, name, value._o if isinstance(value, _Safe) else value)


def _wrap(v, t=None):
    return _Safe(v, t) if _is_raw(v) or hasattr(v, "_oleobj_") else v


# ---------------- 连接：所有 Outlook 操作排队在同一个线程里做（COM 的要求，也免得互相打架） ----------------
# 你在界面上点的排在前面，后台成批读取的排在后面；后台每读完一封，也会先让出来
_jobs, _state, _start = queue.PriorityQueue(), {"thread": None, "app": None, "n": 0}, threading.Lock()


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
        o = dyn.Dispatch("Outlook.Application")
        return getattr(o, "_oleobj_", None) or o
    except Exception as e:
        raise OutlookError(NEW_OUTLOOK_MSG) from e


def _app():
    if _state["app"] is not None:
        try:
            _Safe(_state["app"], "app").Version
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
        _do(_jobs.get()[2])


def _do(job):
    if not job["lock"].acquire(blocking=False):            # 等太久，调用的人已经放弃了：不要再做
        return
    if job.get("level") == 2 and not osutil.away():         # 排队的时候你回来了
        job["error"] = Later(LATER)
        job["done"].set()
        return
    t0, keep = time.monotonic(), {k: _state.get(k) for k in ("level", "quick", "rest", "wait", "last")}
    _state.update(level=job.get("level", 0), quick=job.get("quick"), rest=0.0, wait=0.0, last=t0)
    try:
        with accounts.using(job["box"]):                     # 交代这件事的人在操作哪个邮箱，这里就对着哪个
            job["result"] = job["f"](_ns(), *job["a"], **job["k"])
    except SafetyViolation as e:
        job["error"] = e
    except Exception as e:
        if isinstance(e, Blocked) or _denied(e):            # 点了「拒绝」：别再接着读，免得一直弹
            _hold()
            _user["on"] = False
            e = Blocked(BLOCKED_MSG)
        job["error"] = e if isinstance(e, (RuntimeError, ValueError)) else OutlookError("Outlook 出错：" + _why(e))
    late = isinstance(job.get("error"), Later)
    _timed(job["f"].__name__ + (HISTORY if job.get("level") == 2 else ""), time.monotonic() - t0 - _state["rest"], "error" in job and not late)
    _state.update(keep)
    job["done"].set()


def _ns():
    return _Safe(_app(), "app").GetNamespace("MAPI")


_front = {"at": 0.0, "on": False}


def _using():
    """你是不是正在用 Outlook：它的窗口在最前面，而且最近 20 秒动过键盘鼠标。"""
    if time.time() - _front["at"] > 1:
        _front.update(at=time.time(), on=osutil.front_app() == "outlook.exe" and osutil.idle_seconds() < 20)
    return _front["on"]


# 每种 Outlook 操作做了几次、一共多久、最慢一次多久、出错几次：卡的时候看这个就知道是谁占着
TIMES, _told = {}, {"at": 0.0}
HISTORY = "（补历史）"                                       # 这类只在你离开电脑时做，和平时的分开记


def _timed(name, s, bad):
    """s：真正占着 Outlook 的秒数，中间歇着和让出去的不算。"""
    n = TIMES.setdefault(name, {"n": 0, "sum": 0.0, "max": 0.0, "bad": 0})
    n["n"], n["sum"], n["max"], n["bad"] = n["n"] + 1, n["sum"] + s, max(n["max"], s), n["bad"] + bad
    from .engine import log
    if s > (20 if name.startswith("_load") else 2):                 # 成批读信本来就要几秒，中间会让出来
        log(f"Outlook 操作慢：{name} 用了 {s:.0f} 秒{'（你当时正在用 Outlook）' if _front['on'] else ''}")
    if time.time() - _told["at"] > 3600:                   # 每小时记一笔，重启以后也查得到
        if _told["at"]:
            log("Outlook 各项耗时（次数/共几秒/最慢）：" + "，".join(f"{k} {v['n']}/{v['sum']:.0f}/{v['max']:.1f}" for k, v in sorted(TIMES.items(), key=lambda x: -x[1]["sum"])[:8]))
        _told["at"] = time.time()


HANDS, WAIT_ONE, WAIT_JOB = 1.2, 4, 60        # 手停下这么久才去读；一封最多等几秒；一件事里一共最多等几秒


def _let():
    """后台每读一封就看一下：有更要紧的（你点的操作、正在同步的新邮件）在等，先做它。
    Outlook 一次只能做一件事，我们问的时候它的窗口就动不了，所以：
    - 补历史邮件这类不着急的，你一回来用电脑就停，等你离开再接着补；
    - 平时收新邮件，你正在 Outlook 里打字、点鼠标时，等手停下来再读下一封；
    - 其他时候，读得越慢歇得越久，不连着占。"""
    me, t0 = _state.get("level", 0), time.monotonic()
    try:
        while me:
            try:
                x = _jobs.get_nowait()
            except queue.Empty:
                break
            if x[0] >= me:
                _jobs.put(x)
                break
            _do(x[2])
        if me == 2 and not osutil.away():
            raise Later(LATER)
        if not me or _state.get("quick"):
            time.sleep(0.002)
        elif me == 1 and _using():
            while _state["wait"] < WAIT_JOB and time.monotonic() - t0 < WAIT_ONE and osutil.idle_seconds() < HANDS and _jobs.empty():
                time.sleep(0.1)
                _state["wait"] += 0.1
        else:
            time.sleep(0.04 if me == 2 else min(0.5, max(0.002, (t0 - (_state.get("last") or t0)) / 2)))
    finally:
        _state["last"] = time.monotonic()
        _state["rest"] = (_state.get("rest") or 0) + _state["last"] - t0


def in_use():
    """你正在用 Outlook：不着急的同步先等等。"""
    return osutil.WIN and _using()


LATER = "你正在用电脑，等你离开时再接着补"
_mine = threading.local()


@contextlib.contextmanager
def low():
    """不着急的后台任务（补收半年的历史邮件这些）包在里面：排在最后，而且只在你离开电脑时做，你在用时会抛出 Later。"""
    _mine.low = True
    try:
        yield
    finally:
        _mine.low = False


def _why(e):
    info = getattr(e, "excepinfo", None)
    return str((info[2] if info and len(info) > 2 and info[2] else None) or getattr(e, "strerror", None) or e)[:300]


def _com(wait=300, bulk=False, give=False):
    """放到 Outlook 专用线程里执行；第一个参数 ns 由这里给。
    bulk：成批读取、后台会自己调用的。弹过安全提示后，这些要等本人点同步才做；单独打开一封、写草稿不受影响。
    give：你点的，但要读很多条：中间会让出来，别的操作不用干等。"""
    def deco(f):
        import functools

        @functools.wraps(f)
        def run(*a, **k):
            if threading.current_thread() is _state["thread"]:
                return f(_ns(), *a, **k)
            if bulk and held() and not _user["on"]:
                raise Blocked(BLOCKED_MSG)
            with _start:
                if not (_state["thread"] and _state["thread"].is_alive()):
                    _state["thread"] = threading.Thread(target=_loop, daemon=True, name="outlook")
                    _state["thread"].start()
            level = 2 if getattr(_mine, "low", False) else int(bulk or give)
            if level == 2 and not osutil.away():
                raise Later(LATER)
            job = {"f": f, "a": a, "k": k, "box": accounts.current(), "done": threading.Event(), "lock": threading.Lock(), "level": level, "quick": give}
            with _start:
                _state["n"] += 1
                _jobs.put((level, _state["n"], job))
            late = _await(job, max(wait, 600) if level == 2 else wait)       # 不着急的排在最后，多等一会儿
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
    return (accounts.conf().get("account") or "").strip().lower()


def base(acc):
    """这个账号的邮件编号从哪儿开始。每个账号错开，附件文件夹不会和别的账号混在一起。"""
    return 2 * 10 ** 13 + zlib.crc32(("outlook:" + acc.strip().lower()).encode()) % 100000 * 10 ** 8


def owns(acc, i):
    return base(acc) <= i < base(acc) + 10 ** 8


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
            CREATE TABLE IF NOT EXISTS bad(id INTEGER PRIMARY KEY, n INTEGER);
            CREATE TABLE IF NOT EXISTS heads(id INTEGER PRIMARY KEY, time TEXT, j TEXT);
            """)
            if "at" not in [r[1] for r in self.c.execute("PRAGMA table_info(items)")]:      # 收到的时间；「-」是不在收件箱里
                self.c.execute("ALTER TABLE items ADD COLUMN at TEXT")
                self.c.execute("ALTER TABLE items ADD COLUMN folder TEXT")            # 移到了哪个文件夹
            if not self.c.execute("SELECT 1 FROM sqlite_sequence WHERE name='items'").fetchone():
                self.c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('items', ?)", (base(_account()),))
            self.c.commit()
            _ready.add(p)

    def __enter__(self):
        return self.c

    def __exit__(self, et, e, tb):
        (self.c.rollback if et else self.c.commit)()
        self.c.close()


def _ids(entries, store, times=()):
    """一批 Outlook 编号换成数字编号，没见过的新分配。times：各是什么时候收到的，记下来，以后只查需要的那一段。"""
    with _DB() as d:
        for e in entries:
            d.execute("INSERT INTO items(entry, store) SELECT ?, ? WHERE NOT EXISTS(SELECT 1 FROM items WHERE entry=?)", (e, store, e))
        d.executemany("UPDATE items SET at=? WHERE entry=? AND (at IS NULL OR at='-')", list(zip(times, entries)))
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


def _find(ns, mids):
    """邮件被移到别的文件夹后编号会变：按邮件自带的 Message-ID 找回来。{Message-ID: 邮件}。
    一次找一批：翻一遍文件夹就够，不用每封都从头翻。"""
    want, got = list(dict.fromkeys(mids)), {}
    st = _store(ns)
    todo, seen = [_try(lambda k=k: st.GetDefaultFolder(k)) for k in (F_INBOX, F_DELETED, F_JUNK)] + [_try(lambda: st.GetRootFolder())], set()
    while todo and len(seen) < 150 and len(got) < len(want):
        _let()
        f = todo.pop(0)
        if f is None or f.EntryID in seen:
            continue
        seen.add(f.EntryID)
        if _try(lambda: f.DefaultItemType, 0) == 0:
            left = [m for m in want if m not in got]
            for k in range(0, len(left), 20):
                flt = "@SQL=" + " OR ".join("\"" + MSGID + "\" = '" + m.replace("'", "''") + "'" for m in left[k:k + 20])
                hits = _try(lambda: f.Items.Restrict(flt))
                it = _try(lambda: hits.GetFirst()) if hits is not None else None
                while it is not None:
                    got.setdefault(left[0] if len(left) == 1 else _prop(it, MSGID), it)
                    it = _try(lambda: hits.GetNext())
        subs = _try(lambda: f.Folders)
        todo += [subs.Item(i) for i in range(1, subs.Count + 1)] if subs is not None else []
    return got


def _refind(ns, rows):
    """编号失效的几封按 Message-ID 一起找回来，换成新编号。今天找过没找到的，不再反复翻所有文件夹。{编号: 邮件}"""
    today, out = dt.date.today().isoformat(), {}
    rows = [r for r in rows if r["mid"] and r["lost"] != today]
    got = _find(ns, [r["mid"] for r in rows]) if rows else {}
    with _DB() as d:
        for r in rows:
            it = got.get(r["mid"])
            if it is None:
                d.execute("UPDATE items SET lost=? WHERE id=?", (today, r["id"]))
            else:
                e = it.EntryID
                d.execute("DELETE FROM items WHERE entry=? AND id<>?", (e, r["id"]))
                d.execute("UPDATE items SET entry=?, lost=NULL WHERE id=?", (e, r["id"]))
                out[str(r["id"])] = it
    return out


def _item(ns, i, find=True):
    with _DB() as d:
        r = d.execute("SELECT * FROM items WHERE id=?", (int(i),)).fetchone()
    if not r:
        raise OutlookError("找不到这封邮件，它可能属于之前用的邮箱")
    it = _try(lambda: ns.GetItemFromID(r["entry"], r["store"]))
    if it is None and find:
        it = _refind(ns, [r]).get(str(r["id"]))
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


def _people(it, names=True):
    """[(种类, 姓名, 邮箱)]，种类 1 收件人、2 抄送、3 密送。"""
    rs = it.Recipients
    return [(r.Type, _ctl(_try(lambda: r.Name, "")) if names else "", _addr(r)) for r in (rs.Item(i) for i in range(1, rs.Count + 1))]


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


_DOC = re.compile(r"\.(xlsx?|xlsm|xlsb|csv|et|docx?|wps|pptx?|dps|pdf|zip|rar|7z|txt|msg|eml)$", re.I)


def _atts(it, html=None):
    """[(附件, 文件名, 图片编号)]，图片编号不为空表示它是正文里的图片。"""
    at = it.Attachments
    if not at.Count:
        return []
    out = []
    for i in range(1, at.Count + 1):
        a = at.Item(i)
        cid = _prop(a, CID)
        if cid and html is None:                               # 有图片编号才需要看正文，正文可能很大
            html = _try(lambda: it.HTMLBody, "") or ""
        name = _ctl(_try(lambda: a.FileName, "") or _try(lambda: a.DisplayName, "") or "附件")
        pic = ("cid:" + cid) in (html or "") and not _DOC.search(name)        # 有的邮件里，表格、文档也带着图片编号
        out.append((a, name, cid if cid and (pic or _prop(a, HIDDEN, False)) else ""))
    return out


def _flag(it):
    return {1: "completed", 2: "not completed"}.get(_try(lambda: it.FlagStatus, 0), "not flagged")


def _head_people(h):
    """从邮件头里一次取出收件人和抄送：几十个收件人一个个问 Outlook 很慢，公司内部地址还要联网查。取不到就是 None。"""
    k = re.search(r"(?m)^[A-Za-z][\w-]*:", h or "")           # 有的开头多一行说明
    if not k:
        return None
    try:
        m = email.message_from_string(h[k.start():])
        to, cc = ([a.lower() for _, a in email.utils.getaddresses([str(v) for v in m.get_all(n, [])]) if "@" in a] for n in ("To", "Cc"))
    except (ValueError, TypeError, IndexError):
        return None
    return (to, cc) if to or cc else None


def _msg(it, i, t, max_body, with_body, meta=None):
    """meta：列表里已经取到的内容，有的就不再打开邮件问一遍。"""
    m, pa = meta or {}, it.PropertyAccessor
    body = _clean(it.Body)[:max_body] if with_body else ""       # 打不开的邮件在这里就会报错
    have = lambda k: m.get(k) is not None
    ps = _head_people(_try(lambda: pa.GetProperty(HEADERS), "")) if with_body else None
    if ps is None:
        ps = [[], []]
        for k, _, a in _people(it, False):
            if k in (1, 2) and a:
                ps[k - 1].append(a)
    me = _account()
    if me and me not in ps[0] + ps[1]:                           # 发到我的别名时，邮件头里不是我的主地址
        for k, lst in (("to_me", ps[0]), ("cc_me", ps[1])):
            if m.get(k):
                lst.append(me)
                break
    verb = (m["verb"] if have("verb") else _prop(it, VERB, 0)) or 0
    subj = str(m.get("subject") or "")
    addr = str(m.get("smtp") or m.get("addr") or "").lower()
    return {"id": i, "time": t, "subject": _ctl(subj if subj and len(subj) < 250 else _try(lambda: it.Subject, "")),      # 列表里的文字最多 255 个字
            "sender_name": _ctl(str(m.get("name") or "") or _try(lambda: it.SenderName, "")),
            "sender": addr if "@" in addr and not addr.startswith("/") else _sender(it), "to": ps[0], "cc": ps[1],
            "attachments": [] if m.get("att") is False else [n for _, n, cid in _atts(it) if not cid],
            "is_read": not (m["unread"] if have("unread") else _try(lambda: it.UnRead, False)),
            "replied": verb in (102, 103), "forwarded": verb == 104,
            "conversation": str(_try(lambda: it.ConversationID, "") or _try(lambda: it.ConversationTopic, "")), "body": body,
            "_mid": m.get("mid") if m.get("mid") and len(m["mid"]) < 250 else _try(lambda: pa.GetProperty(MSGID), "")}


def _clean(s):
    return _ctl((s or "").replace("\r\n", "\n").replace("\r", "\n"))


def _text(it):
    return _clean(_try(lambda: it.Body, ""))


# 列表里能一次取到的内容。有的邮箱不支持其中几列，取不到的读邮件时再问
_COLS = {"subject": "Subject", "name": "SenderName", "addr": "SenderEmailAddress", "smtp": SENDER_SMTP, "unread": "UnRead", "to_me": TO_ME, "cc_me": CC_ME,
         "verb": VERB, "mid": MSGID, "att": HAS_ATT, "talk": "ConversationTopic"}
_meta = {}


_lists = {}                                  # {(邮箱, 文件夹, 几天, …): (变动记号, 时间, 列表, 标题这些)}


def _heads(folder, days, limit=0, full=False):
    """从新到旧：[(编号, 时间, Outlook 编号)]。full：顺便把标题、发件人这些记在 _meta 里。
    先看文件夹有没有变过：没变就用上次的，不用把列表重新筛选、排序。正好收一封删一封可能看不出来，所以最多用十分钟。"""
    k, now = (_account(), folder, days, limit, full), time.time()
    mark = _folder_mark(folder)
    old = _lists.get(k)
    if old and mark and old[0] == mark and now - old[1] < 600 and not _user["on"]:
        if full:
            _meta.clear()
            _meta.update(old[3])
        return list(old[2])
    got = _heads_read(folder, days, limit, full)
    if days <= 60:
        while len(_lists) >= 20:
            _lists.pop(next(iter(_lists)))
        _lists[k] = mark, now, got, dict(_meta) if full else {}
    return list(got)


@_com(bulk=True)
def _heads_read(ns, folder, days, limit=0, full=False):
    """一次成批取，几千封也很快。"""
    st = _store(ns)
    f = st.GetDefaultFolder(F_INBOX if folder == "inbox" else F_SENT)
    since = dt.datetime.now() - dt.timedelta(days=days)
    tb = f.GetTable(f"[ReceivedTime] >= '{since:%Y-%m-%d %H:%M}'")
    tb.Columns.Add("ReceivedTime")
    for n in _COLS.values() if full else ():
        if n != "Subject":                                     # 这一列本来就有
            _try(lambda: tb.Columns.Add(n))
    tb.Sort("ReceivedTime", True)
    out, names = [], [tb.Columns.Item(i).Name for i in range(1, tb.Columns.Count + 1)]
    e, t, c = (names.index(x) for x in ("EntryID", "ReceivedTime", "MessageClass"))
    at = {k: names.index(n) for k, n in _COLS.items() if n in names} if full else {}
    while not tb.EndOfTable and not (limit and len(out) >= limit):
        _let()
        for r in tb.GetArray(200) or ():
            if r[t] is not None and str(r[c] or "").startswith(("IPM.Note", "IPM.Schedule.Meeting")):
                out.append((r[e], _time(r[t]).isoformat(timespec="seconds"), dict({k: r[p] for k, p in at.items()}, cls="mail" if str(r[c]).startswith("IPM.Note") else "meeting")))
    ids = _ids([x[0] for x in out], st.StoreID, [x[1] for x in out])
    if full:
        _meta.clear()
        _meta.update((i, x[2]) for i, x in zip(ids, out))
    return [(i, t, e) for i, (e, t, _) in zip(ids, out)]


@_com(bulk=True)
def _load(ns, part, max_body, with_body, folder="inbox"):
    """有的邮件 Outlook 就是不让程序打开（比如带数字签名又要求回执的）：不能让整次同步失败，也不能漏掉。
    用邮件列表里看得到的标题、发件人先收进来，标上 unreadable（原因）；上层每次同步会再试，能读了就补全。"""
    out, bad, sid = [], [], _store(ns).StoreID
    for i, t, e_ in part:
        try:
            _let()
        except Later:                                       # 你回来了：读到哪算哪，剩下的下次再读
            break
        try:
            it = ns.GetItemFromID(e_, sid)
            if it is None:
                raise OutlookError("这封邮件在 Outlook 里找不到了")
            m = _meta.get(i) or {}
            if m.get("cls") and isinstance(it, _Safe):
                it = _Safe(it._o, m["cls"])                     # 同一类邮件的属性编号一样，不用每封重新问
            out.append(_msg(it, i, t, max_body, with_body, m))
        except Exception as e:
            _stop(e)
            bad.append((i, t, e_, e))
    with _DB() as d:
        d.executemany("UPDATE items SET mid=? WHERE id=?", [(m.pop("_mid"), int(m["id"])) for m in out if m.get("_mid") or m.pop("_mid", None)])
    if not bad:
        return out
    try:
        box = _store(ns).GetDefaultFolder(F_INBOX if folder == "inbox" else F_SENT)
        box.EntryID
    except Exception as e:                 # 是 Outlook 断开了，不是邮件的问题
        _stop(e)
        raise OutlookError("读取邮件失败：" + _why(e)) from e
    from .engine import log
    first = 0
    with _DB() as d:
        for i, t, e_, e in bad:
            r = d.execute("SELECT n FROM bad WHERE id=?", (int(i),)).fetchone()
            d.execute("INSERT OR REPLACE INTO bad(id, n) VALUES(?, ?)", (int(i), (r[0] if r else 0) + 1))
            if not r:
                first += 1
                log(f"有一封邮件 Outlook 不让程序打开，改为直接读原文（编号 {i}）：{_why(e)}")
    lost = not out and first == len(bad) >= 5
    for i, t, e_, e in bad:
        m = _brief(box, i, t, e_)
        lost = lost and not m
        m = m or {"id": i, "time": t, "subject": "（标题读不到）", "sender_name": "", "sender": "", "to": [], "cc": [], "attachments": [],
                                      "is_read": False, "replied": False, "forwarded": False, "conversation": ""}
        raw = _raw(e_, sid)
        lost = lost and not raw
        if raw:                                             # 绕开「打开」，直接读到了原文
            who = lambda k: [a.lower() for n, _, a in raw["people"] if n == k and a]
            out.append(dict(m, subject=raw["subject"] or m["subject"], sender_name=raw["sender_name"] or m["sender_name"], sender=raw["sender"] or m["sender"],
                            to=who(1) or m["to"], cc=who(2) or m["cc"], attachments=[a["name"] for a in raw["atts"] if not a["cid"]],
                            body=raw["body"][:max_body] if with_body else ""))
            continue
        out.append(dict(m, unreadable=_why(e), body=unread_text(_why(e), m.get("body") or "") if with_body else ""))
    if lost:                                                # 一批好几封，头一次就连标题都没有一封取得到：是 Outlook 出了问题，这次先报错，下次再收
        raise OutlookError("读取邮件失败：" + _why(bad[0][3]))
    return out


def unread_text(why, head=""):
    """head：邮件列表里能看到的开头一小段。raw：直接读原文为什么也没成功，写出来才好查。"""
    raw = _RAW_OFF["why"].rstrip("。. ")
    s = f"（Outlook 不让程序打开这封邮件，{'只读到开头一小段' if head else '正文和附件读不到'}。请在 Outlook 里打开查看；以后能读到了，这里会自动补上。" \
        f"原因：{why.rstrip('。. ')}{'；直接读原文也没成功：' + raw if raw else ''}）"
    return f"{head}……\n\n{s}" if head else s


_raws, _RAW_OFF = {}, {"at": 0, "why": ""}


def _exe():
    """OUTLOOK.EXE 装在哪。找不到就是空的。"""
    try:
        import winreg
    except ImportError:
        return ""
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE", 0, winreg.KEY_READ | view) as k:
                    p = os.path.expandvars(str(winreg.QueryValueEx(k, "")[0])).strip('"')
            except OSError:
                continue
            if os.path.isfile(p) and os.path.basename(p).lower() == "outlook.exe":
                return p
    return ""


def _exe_bits(path):
    """程序文件是 64 位还是 32 位：看文件开头写的，比注册表里的记录可靠（重装过的会留下旧记录）。看不出来就是 0。"""
    try:
        with open(path, "rb") as f:
            b = f.read(4096)
        at = int.from_bytes(b[60:64], "little")
        return {0x8664: 64, 0xAA64: 64, 0x14C: 32}.get(int.from_bytes(b[at + 4:at + 6], "little"), 0) if b[:2] == b"MZ" and b[at:at + 4] == b"PE\0\0" else 0
    except OSError:
        return 0


def _same_bits():
    """Outlook 和我们是不是同样的位数（64 / 32 位）。不一样就载入不了它的组件，系统还会弹窗，所以先看清楚。"""
    n = _exe_bits(_exe())
    if n:
        return n == (64 if sys.maxsize > 2 ** 32 else 32)
    try:
        import winreg
    except ImportError:
        return False
    for path, name in ((r"SOFTWARE\Microsoft\Office\ClickToRun\Configuration", "Platform"), (r"SOFTWARE\Microsoft\Office\16.0\Outlook", "Bitness"),
                       (r"SOFTWARE\Microsoft\Office\15.0\Outlook", "Bitness")):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | view) as k:
                    return str(winreg.QueryValueEx(k, name)[0]).lower() == ("x64" if sys.maxsize > 2 ** 32 else "x86")
            except OSError:
                continue
    return False


def _raw(entry, store, dest=""):
    """Outlook 不让打开的邮件，直接从邮箱数据里读原文（见 mapiread.py）。读不到就是 None。"""
    if entry in _raws and not dest:
        return _raws[entry]
    if time.time() - _RAW_OFF["at"] < 1800:
        return None
    from .engine import ROOT, log
    if not _same_bits():
        if not _RAW_OFF["why"]:
            log("直接读原文用不了：Outlook 和 MindDesk 的位数不同（一个 32 位，一个 64 位）")
        _RAW_OFF["why"] = "Outlook 和 MindDesk 的位数不同"
        return None
    _RAW_OFF["why"] = ""
    exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
    try:
        r = subprocess.run([exe if os.path.exists(exe) else sys.executable, "-X", "utf8", os.path.join(ROOT, "mailbot", "mapiread.py")],
                           input=json.dumps({"entry": entry, "store": store, "dest": dest}).encode(), capture_output=True, timeout=40, creationflags=osutil.NO_WINDOW)
        got = json.loads(r.stdout.decode("ascii") or '{"error": "没有结果"}')
    except subprocess.TimeoutExpired:
        _RAW_OFF["at"] = time.time()                            # 卡住了：先不用这个办法，免得每封都等
        got = {"error": "没有回应"}
    except (OSError, ValueError) as e:
        got = {"error": str(e)}
    if "error" in got:
        _RAW_OFF["why"] = str(got["error"])[:120]
        log(f"直接读原文没有成功：{got['error']}")
        return None
    got["body"] = _clean(got["body"])
    if not got["body"].strip() and got["html"]:
        from .imapbox import html_text
        got["body"] = html_text(got["html"])
    got["subject"], got["sender_name"] = _ctl(got["subject"]), _ctl(got["sender_name"])
    for a in got["atts"]:
        a["name"] = _ctl(a["name"])
    if not dest:
        while len(_raws) >= 20:
            _raws.pop(next(iter(_raws)))
        _raws[entry] = got
    return got


def _read(ns, i, f, g):
    """先按正常办法读 f(邮件)；Outlook 不让打开，就直接读原文 g(内容)。"""
    try:
        return f(_item(ns, i))
    except Exception as e:
        _stop(e)
        with _DB() as d:
            r = d.execute("SELECT entry, store FROM items WHERE id=?", (int(i),)).fetchone()
        raw = _raw(r["entry"], r["store"]) if r else None
        if raw is None:
            if isinstance(e, OutlookError):
                raise
            raise OutlookError(unread_text(_why(e)).strip("（）")) from e
        return g(raw)


def _raw_files(ns, i, dest, used, pick):
    """直接读原文时存附件：pick(附件) 为真的才留下。返回 [(附件, 路径)]。"""
    from .newmail import _safe
    with _DB() as d:
        r = d.execute("SELECT entry, store FROM items WHERE id=?", (int(i),)).fetchone()
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        got = _raw(r["entry"], r["store"], tmp)
        for a in (got or {}).get("atts") or []:
            if pick(a):
                p = _name(_safe(a["name"]), dest, used)
                if not os.path.exists(p):
                    shutil.copyfile(a["file"], p)
                out.append((a, p))
    return out


def _brief(box, i, t, entry):
    """不打开邮件，只从邮件列表里取标题、发件人和正文开头。找不到就是 None。有的邮箱列表里不给正文，就只取前面几样。"""
    return _brief_row(box, i, t, entry, True) or _brief_row(box, i, t, entry, False)


def _brief_row(box, i, t, entry, text):
    try:
        at = dt.datetime.fromisoformat(t)
        tb = box.GetTable(f"[ReceivedTime] >= '{at - dt.timedelta(minutes=1):%Y-%m-%d %H:%M}'")
        want = {"subject": "Subject", "name": "SenderName", "addr": "SenderEmailAddress", "smtp": SENDER_SMTP, "unread": "UnRead",
                "to_me": TO_ME, "cc_me": CC_ME, "verb": VERB, "talk": "ConversationTopic", **({"text": BODY} if text else {})}
        have = [tb.Columns.Item(k).Name for k in range(1, tb.Columns.Count + 1)]
        pos = {}
        for k, name in want.items():
            if name not in have:
                if _try(lambda: tb.Columns.Add(name)) is None:      # 有的列取不到就算了
                    continue
                have.append(name)
            pos[k] = have.index(name)
        tb.Columns.Add("ReceivedTime")
        tb.Sort("ReceivedTime", False)
        e = have.index("EntryID")
        row = None
        while row is None and not tb.EndOfTable:
            row = next((r for r in tb.GetArray(200) or () if r[e] == entry), None)
    except Exception as x:
        _stop(x)
        return None
    if row is None:
        return None
    v = lambda k: row[pos[k]] if k in pos else None
    addr, me, verb = str(v("smtp") or v("addr") or "").lower(), _account(), v("verb") or 0
    return {"id": i, "time": t, "subject": _ctl(str(v("subject") or "")), "sender_name": _ctl(str(v("name") or "")),
            "sender": addr, "to": [me] if v("to_me") else [], "cc": [me] if v("cc_me") else [], "attachments": [],
            "is_read": not v("unread"), "replied": verb in (102, 103), "forwarded": verb == 104, "conversation": str(v("talk") or ""), "body": _clean(str(v("text") or "")).strip()}


def inbox_expr(account):
    return "inbox"


def recent_ids(folder, n, start=1):
    return [x[0] for x in _heads(folder, 14, n + start - 1)[start - 1:start - 1 + n]]


def _stamp_of(f):
    """文件夹里有几封、几封没读、最后一次变动是什么时候。只问文件夹自己，不碰里面的邮件。问不到就是空的。"""
    n, unread, at = (_prop(f, P + x, None) for x in ("36020003", "36030003", "670A0040"))
    return (n, unread, str(at or "")) if n is not None and unread is not None else None


@_com(60, bulk=True)
def _folder_mark(ns, folder):
    return _stamp_of(_store(ns).GetDefaultFolder(F_INBOX if folder == "inbox" else F_SENT))


def marks():
    """收件箱和已发送的变动记号。和上次不一样，就是有人动过：来了信、发了信、标了旗、回复了。"""
    return {k: _folder_mark(k) for k in ("inbox", "sent")}


TO_NAMES = P + "0E04001F"


@_com(60, bulk=True)
def outline(ns, folder, since, until):
    """一段时间里的邮件列表：标题、发件人、收件人姓名和正文开头一小段。成批取，一封都不打开。有的邮箱列表里不给正文，就只取前面几样。"""
    try:
        return _outline(ns, folder, since, until, True)
    except Exception as e:
        _stop(e)
        return _outline(ns, folder, since, until, False)


def _outline(ns, folder, since, until, text):
    st = _store(ns)
    tb = st.GetDefaultFolder(F_INBOX if folder == "inbox" else F_SENT).GetTable(f"[ReceivedTime] >= '{since:%Y-%m-%d %H:%M}' AND [ReceivedTime] < '{until:%Y-%m-%d %H:%M}'")
    tb.Columns.Add("ReceivedTime")
    cols = dict(_COLS, names=TO_NAMES, **({"text": BODY} if text else {}))
    for n in cols.values():
        if n != "Subject":
            _try(lambda: tb.Columns.Add(n))
    names, out = [tb.Columns.Item(i).Name for i in range(1, tb.Columns.Count + 1)], []
    at = {k: names.index(n) for k, n in cols.items() if n in names}
    e, t, c = (names.index(x) for x in ("EntryID", "ReceivedTime", "MessageClass"))
    while not tb.EndOfTable:
        _let()
        for r in tb.GetArray(100) or ():
            if r[t] is not None and str(r[c] or "").startswith("IPM.Note"):
                out.append((r[e], _time(r[t]).isoformat(timespec="seconds"), {k: r[p] for k, p in at.items()}))
    ids = _ids([x[0] for x in out], st.StoreID, [x[1] for x in out])
    return [dict(_light(i, at_, m), body=_clean(str(m.get("text") or "")).strip(), to_names=[_ctl(x.strip()) for x in str(m.get("names") or "").split(";") if x.strip()])
            for i, (_, at_, m) in zip(ids, out)]


def _parts(rows, step, *a):
    """一批批读。你回来用电脑时读到一半会停：先把读到的交出去，再说明剩下的以后读。"""
    k = 0
    while k < len(rows):
        part = rows[k:k + step]
        got = _load(part, *a)
        if got:
            yield got
        if len(got) < len(part):
            raise Later(LATER)
        k += step


def iter_new(folder, known, days, max_body=3000, with_body=True, batch=50):
    """最近 days 天里还没记录过的邮件，一批批给。known：{已有的邮件编号: 时间}。"""
    return iter_folder(folder, days, max_body, with_body, batch, known)


def iter_folder(folder, days, max_body=3000, with_body=True, batch=50, known=()):
    rows = [x for x in _heads(folder, days, 0, True) if x[0] not in known]
    if not with_body and folder == "inbox":      # 只要标题、发件人这些：列表里都有，一封都不用打开
        meta = dict(_meta)
        for k in range(0, len(rows), batch):
            yield [_light(i, t, meta.get(i) or {}) for i, t, _ in rows[k:k + batch]]
        return
    if not with_body:                            # 已发送的收件人要打开邮件才知道，读过的存下来，下次启动不用重读
        with _DB() as d:
            old = {str(r["id"]): json.loads(r["j"]) for r in d.execute("SELECT id, j FROM heads")}
            d.execute("DELETE FROM heads WHERE time < ?", ((dt.datetime.now() - dt.timedelta(days=200)).isoformat(),))
        got = [old[x[0]] for x in rows if x[0] in old]
        if got:
            yield got
        rows = [x for x in rows if x[0] not in old]
    for got in _parts(rows, min(batch, 10), max_body, with_body, folder):      # 批次小一点，界面上的操作不用等太久
        if not with_body:
            with _DB() as d:
                d.executemany("INSERT OR REPLACE INTO heads(id, time, j) VALUES(?, ?, ?)",
                              [(int(m["id"]), m["time"], json.dumps(m, ensure_ascii=False)) for m in got if not m.get("unreadable")])
        yield got


def _light(i, t, m):
    """只用列表里的内容拼一封，partial 表示附件和收件人还没读，要用时再 fill。"""
    me, verb = _account(), m.get("verb") or 0
    return {"id": i, "time": t, "subject": _ctl(str(m.get("subject") or "")), "sender_name": _ctl(str(m.get("name") or "")),
            "sender": str(m.get("smtp") or m.get("addr") or "").lower(), "to": [me] if m.get("to_me") else [], "cc": [me] if m.get("cc_me") else [], "attachments": [],
            "is_read": not m.get("unread"), "replied": verb in (102, 103), "forwarded": verb == 104, "conversation": str(m.get("talk") or ""), "body": "", "partial": True}


def fill(msgs, size=3000):
    """把只有标题的几封补全。size：正文最多要多少字。"""
    ids = [m["id"] for m in msgs if m.get("partial")]
    if not ids:
        return msgs
    with _DB() as d:
        e = {i: d.execute("SELECT entry FROM items WHERE id=?", (int(i),)).fetchone()[0] for i in ids}
    full = {}
    rows = [(m["id"], m["time"], e[m["id"]]) for m in msgs if m["id"] in e]
    for got in _parts(rows, 10, size, True):
        full.update((x["id"], x) for x in got)
    return [full.get(m["id"], m) for m in msgs]


def fetch_sent(sent_folder_id, days):
    return [m for b in iter_folder("sent", days, 0, with_body=False) for m in b]


@_com(60)
def read_body(ns, msg_id, max_len=6000):
    return _read(ns, msg_id, lambda it: _clean(it.Body), lambda r: r["body"])[:max_len]


@_com(60)
def read_html(ns, msg_id):
    plain = lambda t: "<div>" + _html.escape(t).replace("\n", "<br>") + "</div>"
    return _read(ns, msg_id, lambda it: it.HTMLBody or plain(_text(it)), lambda r: r["html"] or plain(r["body"]))


@_com(60)
def get_recipients(ns, msg_id):
    ps = _read(ns, msg_id, _people, lambda r: r["people"])
    return [a.lower() for k, _, a in ps if k == 1 and a], [a.lower() for k, _, a in ps if k == 2 and a]


@_com(60)
def header_people(ns, msg_id):
    ps = _read(ns, msg_id, _people, lambda r: r["people"])
    return [(n, a.lower()) for k, n, a in ps if k == 1], [(n, a.lower()) for k, n, a in ps if k == 2]


def _name(name, dest, used):
    """附件名来自外部，去掉路径后再用；同一封里重名的加序号。"""
    from .newmail import _safe
    name = _safe(name).lstrip(".") or "附件"
    stem, ext = os.path.splitext(name)
    n = 1
    while name.lower() in used:
        n += 1
        name = f"{stem}({n}){ext}"
    used.add(name.lower())
    return os.path.abspath(os.path.join(dest, name))


def _save(a, name, dest, used):
    path = _name(name, dest, used)
    if not os.path.exists(path):
        a.SaveAsFile(path)
    return path


@_com()
def save_attachments(ns, msg_id, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    used, out = set(), []
    files = _read(ns, msg_id, _atts, lambda r: None)
    if files is None:
        return [p for _, p in _raw_files(ns, msg_id, dest_dir, used, lambda a: not a["cid"])]
    for a, name, cid in files:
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
    files = _read(ns, msg_id, _atts, lambda r: None)
    if files is None:
        return {a["cid"]: p for a, p in _raw_files(ns, msg_id, dest, used, lambda a: a["cid"] in cids)}
    for a, name, cid in files:
        if cid in cids and cid not in out:
            p = _try(lambda: _save(a, name, dest, used))
            if p:
                out[cid] = p
    return out


_seen = {"at": 0, "key": None, "box": None, "days": 0}
FLAG = P + "10900003"
SPANS = (8, 35, 100, 400)                     # 查状态往回看几天：够用就行，不每次都把几千封翻一遍


def _table_states(f, days):
    """一个文件夹最近 days 天的 ({Outlook 编号: (旗标, 回复标记)}, {Outlook 编号: 时间})；days 是 0 就看最近 6000 封。成批取，不打开邮件。"""
    out, at = {}, {}
    try:
        tb = f.GetTable(f"[ReceivedTime] >= '{dt.datetime.now() - dt.timedelta(days=days):%Y-%m-%d %H:%M}'") if days else f.GetTable()
        for n in (FLAG, VERB, "ReceivedTime"):
            tb.Columns.Add(n)
        tb.Sort("ReceivedTime", True)
        names = [tb.Columns.Item(i).Name for i in range(1, tb.Columns.Count + 1)]
        e, a, b, t = (names.index(x) for x in ("EntryID", FLAG, VERB, "ReceivedTime"))
        while not tb.EndOfTable and len(out) < 6000:
            for r in tb.GetArray(200) or ():
                out[r[e]] = (r[a] or 0, r[b] or 0)
                if not days and r[t] is not None:
                    at[r[e]] = _time(r[t]).isoformat(timespec="seconds")
            _let()
    except Exception as x:                 # 有的邮箱取不到这两列：退回一封封看
        _stop(x)
        return {}, {}
    return out, at


def _inbox_states(st, days):
    """收件箱的状态。同一次同步会分几批来问，一分钟内用同一份；收件箱没动过的，十分钟内也不重新取。"""
    f, key, age = st.GetDefaultFolder(F_INBOX), _account(), time.time() - _seen["at"]
    mark = _stamp_of(f)
    same = age < 60 or age < 600 and mark and mark[2] and mark == _seen.get("mark") and not _user["on"]
    if _seen["key"] == key and same and (not _seen["days"] or days and days <= _seen["days"]):
        return _seen["box"]
    rows, at = _table_states(f, days)
    box = {"name": _try(lambda: f.Name, ""), "rows": rows, "at": at}
    _seen.update(at=time.time(), key=key, box=box, days=days, mark=mark)
    return box


def _span(rows):
    """这几封最早是哪天收到的，决定往回看几天。有一封不知道时间，就看全部（只有第一次会这样，看完就记下来了）。"""
    if any(r["at"] is None for r in rows):
        return 0
    old = min((r["at"] for r in rows if r["at"] != "-"), default=None)
    need = (dt.datetime.now() - dt.datetime.fromisoformat(old)).total_seconds() / 86400 + 1 if old else 1
    return next((d for d in SPANS if d >= need), 0)


@_com(bulk=True)
def message_states(ns, msg_ids):
    if not msg_ids:
        return {}
    res, st = {}, _store(ns)
    ids = [str(i) for i in msg_ids if str(i).isdigit()]
    with _DB() as d:
        rows = {str(r["id"]): r for k in range(0, len(ids), 500) for r in
                d.execute(f"SELECT * FROM items WHERE id IN ({','.join('?' * len(ids[k:k + 500]))})", ids[k:k + 500])}
    state = lambda x, name, deleted: {"replied": x[1] in (102, 103), "forwarded": x[1] == 104, "flag": {1: "completed", 2: "not completed"}.get(x[0], "not flagged"),
                                      "folder": name, "deleted": deleted}
    # 还在收件箱里的，一次把旗标和回复标记整列取回来，不用一封封打开
    stay = [r for r in rows.values() if not r["folder"]]
    days = _span(stay)
    box = _inbox_states(st, days)
    if not days and box["rows"]:
        with _DB() as d:
            d.executemany("UPDATE items SET at=? WHERE id=? AND at IS NULL", [(box["at"].get(r["entry"], "-"), r["id"]) for r in stay if r["at"] is None])
    for i, r in rows.items():
        if r["entry"] in box["rows"]:
            res[i] = state(box["rows"][r["entry"]], box["name"], False)
    left = [i for i in rows if i not in res]
    gone = [p for p in (_try(lambda k=k: st.GetDefaultFolder(k).FolderPath, "") for k in (F_DELETED, F_JUNK)) if p] if left else []
    dead = lambda path: any(path == p or path.startswith(p + "\\") for p in gone)
    # 移到别的文件夹里的：记得在哪个文件夹，也是一个文件夹一次取回来
    where = {}
    for i in left:
        if rows[i]["folder"]:
            where.setdefault((rows[i]["folder"], rows[i]["store"]), []).append(i)
    for (fid, sid), part in where.items():
        _let()
        f = _try(lambda: ns.GetFolderFromID(fid, sid))
        if f is None:
            continue
        got, name, bad = _table_states(f, _span([rows[i] for i in part]))[0], _try(lambda: f.Name, ""), dead(_try(lambda: f.FolderPath, ""))
        res.update((i, state(got[rows[i]["entry"]], name, bad)) for i in part if rows[i]["entry"] in got)
    # 剩下的是刚移走、刚删掉的，单独找一次，顺便记下在哪个文件夹
    lost = [r for i, r in rows.items() if i not in res and _try(lambda: ns.GetItemFromID(r["entry"], r["store"])) is None]
    _refind(ns, lost)
    new = []
    for i in [i for i in ids if i not in res]:
        _let()
        try:
            it = _item(ns, i, False)                           # 上面已经一起找过了
            f, verb = it.Parent, _prop(it, VERB, 0)
            res[i] = {"replied": verb in (102, 103), "forwarded": verb == 104, "flag": _flag(it), "folder": _try(lambda: f.Name, ""), "deleted": dead(_try(lambda: f.FolderPath, ""))}
            at = _try(lambda: _time(it.ReceivedTime).isoformat(timespec="seconds"))
            if at:
                new.append((_try(lambda: f.EntryID), at, int(i)))
        except Exception as e:
            _stop(e)
            continue
    with _DB() as d:
        d.executemany("UPDATE items SET folder=?, at=? WHERE id=?", new)
    return res


def message_flags(msg_ids):
    return {k: (v["replied"], v["forwarded"]) for k, v in message_states(msg_ids).items()}


@_com(60)
def set_flag(ns, msg_id, state):
    _seen["at"] = 0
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


# 打标签要改原邮件。你正在看、正在回复的邮件被改了，Outlook 会卡，发送时还可能报「邮件已被更改」。
# 所以先记下来（存成文件，重启也不丢），等你不在用 Outlook 时，再一封一封慢慢改；开着的、有没写完回复的都不碰。
_lab = {"thread": None}
_lab_lock = threading.Lock()
LABEL_GAP, LABEL_REST = 1.0, 30                            # 每封之间歇几秒；不方便的时候隔多久再看


def _lab_file():
    from .engine import DATA
    return os.path.join(DATA, "labels.json")


def _lab_load():
    try:
        d = json.loads(osutil.read_text(_lab_file()))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def labels_left():
    """还有几封排着队等着改标签。顺便保证有人在干活。"""
    with _lab_lock:
        d = _lab_load()
        if d and not (_lab["thread"] and _lab["thread"].is_alive()):
            _lab["thread"] = threading.Thread(target=_lab_work, daemon=True, name="labels")
            _lab["thread"].start()
    return len(d)


def set_category(msg_id, category, on=True):
    """给原邮件添加/去掉分类标签（Outlook 里的颜色类别）。只是排上队，不会马上改。"""
    with _lab_lock:
        d = _lab_load()
        d.setdefault(str(msg_id), {})[category] = bool(on)
        osutil.write_json(_lab_file(), d)
    labels_left()


@_com(60)
def _writing(ns):
    """正在写回复、或者单独开着邮件窗口：这时候一封都不改。返回 (要不要等, 正选中的那几封)。"""
    if ns.Application.Inspectors.Count:
        return True, []
    x = _try(lambda: ns.Application.ActiveExplorer())
    if x is None:
        return False, []
    if _try(lambda: x.ActiveInlineResponse) is not None:
        return True, []
    sel = _try(lambda: x.Selection)
    return False, [_try(lambda: sel.Item(i).EntryID, "") for i in range(1, min(sel.Count, 20) + 1)] if sel is not None else []


def _lab_step():
    """改一封。返回 True：接着改下一封；False：现在不方便，过会儿再看。"""
    if _using() or held() or not osutil.WIN and not _lab.get("test"):
        return False
    busy, sel = _writing()
    if busy:
        return False
    with _lab_lock:
        d = _lab_load()
    home, i = {}, None
    for x in d:
        try:
            home[x] = accounts.owner(x) if accounts.routed() else None
        except accounts.Gone:                                          # 邮箱移除了：不用再改
            home[x] = "gone"
        with accounts.using(home[x] if home[x] != "gone" else None), _DB() as c:
            e = c.execute("SELECT entry FROM items WHERE id=?", (int(x),)).fetchone()
        if (e[0] if e else "") not in sel:                             # 正选中的那封先跳过
            i = x
            break
    if i is None:
        return False
    bad = False
    from .engine import load_config
    can = load_config().get("outlook_categories", True)
    for cat, on in d[i].items():
        if on and not can:                                     # 排队的时候你把开关关了：不再打新的
            continue
        if home[i] == "gone":
            break
        try:
            with accounts.using(home[i]):
                _set_category(i, cat, on)
        except (SafetyViolation, Blocked):
            raise
        except Exception:                                      # 邮件被移走、删掉了，或者 Outlook 不让改：不再试
            bad = True
    with _lab_lock:
        now = _lab_load()
        if now.get(i) == d[i] or bad:                          # 改的这一会儿又变了，就留着再改一次
            now.pop(i, None)
            osutil.write_json(_lab_file(), now)
    from .engine import log
    log(f"改了 1 封邮件的分类标签{'（没改成）' if bad else ''}，还剩 {len(now)} 封")
    return True


def _lab_work():
    while _lab_load():
        try:
            time.sleep(LABEL_GAP if _lab_step() else LABEL_REST)
        except Exception as e:
            from .engine import log
            log(f"改分类标签先停一下：{e}")
            time.sleep(LABEL_REST * 10)


@_com(20)
def about(ns):
    """诊断用：Outlook 的版本、装了哪些加载项、收件箱有多少封。只读，不看邮件内容。"""
    app, st = ns.Application, _store(ns)
    adds = _try(lambda: app.COMAddIns)
    names = [(_try(lambda: adds.Item(i).Description, "") or "?") + ("" if _try(lambda: adds.Item(i).Connect, False) else "（没启用）")
             for i in range(1, (adds.Count if adds is not None else 0) + 1)]
    p = _try(lambda: st.FilePath, "") or ""                    # 只看多大，路径里有邮箱地址，不带出去
    return {"size": os.path.getsize(p) if os.path.isfile(p) else 0, "version": _try(lambda: app.Version, ""), "addins": names, "cached": _try(lambda: st.IsCachedExchange),
            "inbox": _try(lambda: st.GetDefaultFolder(F_INBOX).Items.Count)}


@_com(30)
def message_class(ns, msg_id):
    return "incoming message" if str(_item(ns, msg_id).MessageClass).startswith("IPM.Note") else "meeting message"


@_com(60)
def open_message(ns, msg_id):
    try:
        it = _item(ns, msg_id)
        it.Display()
    except Exception as e:
        _stop(e)
        with _DB() as d:
            r = d.execute("SELECT entry FROM items WHERE id=?", (int(msg_id),)).fetchone()
        exe = _exe()
        if not r or not exe or not re.fullmatch(r"[0-9A-Fa-f]+", r["entry"] or ""):
            raise
        # 带签名又要求回执的，程序里打开会被拒绝：交给 Outlook 自己打开，和你双击它一样，要不要发回执由你在 Outlook 里选
        osutil.spawn([exe, "/select", "outlook:" + r["entry"]])
        return
    _try(lambda: it.GetInspector.Activate())


# ---------------- 草稿 ----------------
_known = {}                                 # {(邮箱, 编号, 修改时间, …): 上次读到的内容}


def _once(key, read):
    """没改过的日程、草稿不用重新读：日历每几分钟就要看一遍，几百场会议的参会人和正文一项项问，Outlook 会跟着卡。
    最多用一小时：万一有一次没读全，也会自己补上。"""
    key, now = (_account(), *key), time.time()
    if key not in _known or now - _known[key][0] > 3600:
        v = read()
        while len(_known) >= 4000:
            _known.pop(next(iter(_known)))
        _known[key] = now, v
    return dict(_known[key][1])


def _typed(o, t):
    """同一类对象的属性编号一样，记住就少问一半。"""
    return _Safe(o._o, t) if isinstance(o, _Safe) else o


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


@_com(give=True)
def list_drafts(ns, account, limit=200):
    st = _store(ns, account)
    items, out, sid = st.GetDefaultFolder(F_DRAFTS).Items, [], st.StoreID
    items.Sort("[LastModificationTime]", True)
    for k in range(1, min(items.Count, limit) + 1):
        _let()
        try:
            it = _typed(items.Item(k), "mail")
            e, at = it.EntryID, _time(it.LastModificationTime).isoformat(timespec="seconds")

            def read():
                if not str(it.MessageClass).startswith("IPM.Note"):
                    return {}
                ps = _people(it)
                return {"id": _ids([e], sid)[0], "time": at, "subject": _ctl(_try(lambda: it.Subject, "")), "to": [a for t, _, a in ps if t == 1],
                        "cc": [a for t, _, a in ps if t == 2], "attachments": [n for _, n, cid in _atts(it) if not cid]}
            got = _once(("draft", e, at), read)
            if got:
                out.append(got)
        except Exception as e:
            _stop(e)
            continue
    return sorted(out, key=lambda x: x["time"], reverse=True)


def _draft(ns, i):
    """还在草稿箱里、没发出去的那一封；不在就是 None。"""
    it = _try(lambda: _item(ns, i, False))
    return it if it is not None and _in_drafts(ns, it) else None


def _in_drafts(ns, it):
    return not _try(lambda: it.Sent, True) and _try(lambda: it.Parent.EntryID, "") == _store(ns).GetDefaultFolder(F_DRAFTS).EntryID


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


def _cut(ns, it, part=None):
    """全程序唯一会删东西的地方：只认还在草稿箱里、没发出的那一封（进「已删除邮件」，能找回来），或者它里面的一个附件、收件人。"""
    if not _in_drafts(ns, it):
        raise SafetyViolation("安全红线拦截：只能删草稿箱里还没发出的草稿")
    o = (it if part is None else part)._o
    if _is_raw(o):
        _patient(o.Invoke, o.GetIDsOfNames(0, "Delete"), 0, 1, False)
    else:
        _patient(o.Delete)


@_com(60)
def delete_draft(ns, draft_id):
    """删掉草稿箱里的一封草稿，进「已删除邮件」，能找回来。"""
    _cut(ns, _must_draft(ns, draft_id))


@_com(180)
def edit_draft(ns, draft_id, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
    """在原来那封草稿上改，不给的不动。drop：去掉叫这些名字的附件；add：加上的文件。返回现在的附件名。
    全改好、核对过才存；对不上就不存（草稿还是原样），抛出 NotInPlace。"""
    it = _must_draft(ns, draft_id)
    names = lambda: [n for _, n, pic in _atts(it) if not pic]
    try:
        ats = _atts(it)
        want = [n for _, n, pic in ats if not pic and n not in drop] + [os.path.basename(f) for f in add]
        for i in range(len(ats), 0, -1):
            if not ats[i - 1][2] and ats[i - 1][1] in drop:
                _cut(ns, it, it.Attachments.Item(i))
        for f in add:
            it.Attachments.Add(os.path.abspath(f), 1)
        ppl = {}
        for kind, new in ((1, to), (2, cc)):
            ps = _people(it)
            if new is None or sorted(x.lower() for x in new) == sorted(a for k, _, a in ps if k == kind):
                continue
            ppl[kind] = sorted(x.lower() for x in new)
            for i in range(len(ps), 0, -1):
                if ps[i - 1][0] == kind:
                    _cut(ns, it, it.Recipients.Item(i))
            for x in new:
                it.Recipients.Add(x).Type = kind
        if ppl:
            it.Recipients.ResolveAll()
        if subject is not None:
            it.Subject = str(subject)
        if html is not None:
            it.HTMLBody = _put_pics(it, html, inline)
        now = _people(it) if ppl else []
        if sorted(names()) != sorted(want) or any(sorted(a for k, _, a in now if k == kind) != v for kind, v in ppl.items()):
            raise NotInPlace("改完以后核对，附件或收件人和要改的对不上")
        it.Save()
    except Exception as e:
        _try(lambda: it.Close(1))                              # 不存：草稿还是原来的样子
        _stop(e)
        if isinstance(e, NotInPlace):
            raise
        raise NotInPlace(str(e)) from e
    return names()


@_com(60)
def draft_files(ns, draft_id):
    """这封草稿现在有哪些附件（只读），正文里的图片不算。"""
    return [n for _, n, pic in _atts(_must_draft(ns, draft_id)) if not pic]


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
    _out(it)


def _out(it):
    """全程序唯一真正发出邮件的地方，只由 _submit 核对完收件人后调用。"""
    if _is_raw(it._o):
        it._o.Invoke(it._o.GetIDsOfNames(0, "Send"), 0, 1, False)
    else:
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
    return "outlook.exe" in osutil.processes()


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
                        "store": hashlib.md5(str(_try(lambda: a.DeliveryStore.StoreID, "") or mail).encode()).hexdigest()[:12],      # 两个账号共用一个收件箱时认得出来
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
    s = markup.bare(s)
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


@_com(give=True)
def list_contacts(ns):
    items, out = _store(ns).GetDefaultFolder(F_CONTACTS).Items, []
    for i in range(1, min(items.Count, 5000) + 1):
        if i % 20 == 0:
            _let()
        c = _typed(_try(lambda: items.Item(i)), "contact")
        if c is None or _try(lambda: c.Class, 0) != 40:    # 40 = 联系人（通讯组等跳过）
            continue
        e = _try(lambda: c.Email1Address, "") or ""
        if "@" not in e and e:
            r = _try(lambda: ns.CreateRecipient(e))
            e = _addr(r) if r is not None and _try(lambda: r.Resolve(), False) else ""
        name = _ctl(_try(lambda: c.FullName, "") or "").strip()
        if name and "@" in e:
            out.append({"name": name, "email": e.lower(), "title": _try(lambda: c.JobTitle, "").strip(), "department": _try(lambda: c.Department, "").strip()})
    return out


@_com(20, bulk=True)
def find_person(ns, name):
    """公司通讯录里叫这个名字的人。重名或没有时 Outlook 认不出来，返回空的。"""
    r = _try(lambda: ns.CreateRecipient(name))
    if r is None or not _try(lambda: r.Resolve(), False):
        return []
    e, u = _addr(r), _try(lambda: r.AddressEntry.GetExchangeUser())
    if "@" not in e or e.startswith("/"):
        return []
    get = lambda f: _ctl(_try(f, "") or "").strip() if u is not None else ""
    return [{"name": _ctl(_try(lambda: r.Name, "") or "").strip() or name, "email": e.lower(), "title": get(lambda: u.JobTitle), "department": get(lambda: u.Department)}]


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
        _let()
        ev = _typed(ev, "event")
        span = _try(lambda: (_time(ev.Start), _time(ev.End), ev.EntryID))       # 个别日程读不了，只跳过这一个
        if span and span[0] <= end and span[1] >= start:
            s, e, k = span
            if k not in ids:
                ids[k] = _ids([k], st)[0]

            def read():
                ps = _try(lambda: _people(ev), []) if _try(lambda: ev.MeetingStatus, 0) else []
                return {"location": _ctl(_try(lambda: ev.Location, "")), "all_day": bool(_try(lambda: ev.AllDayEvent, False)),
                        "recurring": bool(_try(lambda: ev.IsRecurring, False)), "organizer": _org(_try(lambda: ev.GetOrganizer())),
                        "ical": _ical(ps), "content": _text(ev)[:2500]}
            at = _try(lambda: str(ev.LastModificationTime))
            out.append(dict(_once(("event", k, str(s), str(e), at), read) if at else read(), id=ids[k], subject=_ctl(_try(lambda: ev.Subject, "")),
                            start=s.isoformat(timespec="seconds"), end=e.isoformat(timespec="seconds")))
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
