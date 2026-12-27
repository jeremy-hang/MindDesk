"""邮箱统一入口：其他模块只调用这里，由设置决定实际走哪一种。

- outlook：本机的 Outlook。Mac 上是旧版（outlook.py，AppleScript），Windows 上是经典版（outwin.py，COM）
- imap：QQ、网易、企业邮箱、Gmail 等（imapbox.py），Mac 和 Windows 都能用
- demo：虚构邮箱（demobox.py），演示和测试用
各模块的函数名和返回格式一致；要支持新的邮箱，照着写一个同样的模块，登记到 KINDS 即可（tests 会核对函数齐不齐）。
"""
import contextlib
import functools
import importlib

from . import accounts, osutil
from .accounts import using  # noqa: F401
from .outlook import Later, NotInPlace, SafetyViolation  # noqa: F401

KINDS = {"outlook": "outlook", "imap": "imapbox", "demo": "demobox"}          # 设置里的写法 → 模块


def can_outlook():
    """这个系统能不能读本机的 Outlook。"""
    return osutil.MAC or osutil.WIN


def kind(cfg=None):
    """用哪种方式读这个邮箱。没指明就是现在正在操作的邮箱（mail.using），再没有就是默认邮箱。"""
    if cfg is None:
        cfg = accounts.current() or accounts.raw()
    k = (cfg.get("mail") or {}).get("kind")
    return k if k in KINDS and not (k == "outlook" and not can_outlook()) else "outlook" if osutil.MAC else "imap"


def backend(cfg=None):
    k = kind(cfg)
    return importlib.import_module("." + ("outwin" if k == "outlook" and osutil.WIN else KINDS[k]), __package__)


def _outlook():
    """几个邮箱里只要有一个走本机 Outlook，就给出读 Outlook 的那个模块；没有就给默认邮箱的。"""
    if accounts.current() is None and accounts.many():
        for b in accounts.each():
            if kind(b) == "outlook":
                return backend(b)
    return backend()


def held():
    """后台读取是不是被 Outlook 的安全提示拦住、暂停了（只有 Windows 的 Outlook 经典版会）。"""
    return getattr(_outlook(), "held", lambda: False)()


def blocked():
    """后台现在一个邮箱都不能读。还有别的邮箱能读时，不能因为 Outlook 暂停就都不读了。"""
    return held() and all(accounts.why_not(b, auto=True) for b in accounts.each())


def low():
    """不着急的后台任务包在里面：让着同步和你点的操作（Windows 的 Outlook 一次只能做一件事）。你回来用电脑时会抛出 Later。"""
    return getattr(_outlook(), "low", contextlib.nullcontext)()


def only_away():
    """补历史邮件时，每一批之前调用：要经过本机 Outlook 的，你在用电脑就先停下（抛出 Later）。直接连邮箱的不经过 Outlook，不用等。"""
    if kind() == "outlook" and not osutil.away():
        raise Later("你正在用电脑，等你离开时再接着补")


def marks():
    """现在这个邮箱的变动记号（只有 Windows 的 Outlook 给得出）；没有就是空的。"""
    return getattr(backend(), "marks", dict)()


def tells():
    """能不能很快看出「你刚发了信、标了旗」。能的话，状态一变就核对；不能的照旧每次同步时核对。"""
    return hasattr(_outlook(), "marks")


def outline(folder, since, until):
    """一段时间里的邮件列表，一封都不打开。不支持成批取的（Mac）就是 None。"""
    f = getattr(backend(), "outline", None)
    return f(folder, since, until) if f else None


def glance(folder):
    """看一眼文件夹有没有变动，比取编号轻得多。看不出来的（别的邮箱、Windows）是 None，照旧取编号。"""
    return getattr(backend(), "glance", lambda f: None)(folder)


def in_use():
    """你正在用 Outlook：不着急的同步先等等。"""
    return getattr(_outlook(), "in_use", lambda: False)()


def labels_left():
    """还有几封排着队等着改分类标签（只有 Windows 的 Outlook 会排队）。"""
    return getattr(_outlook(), "labels_left", lambda: 0)()


def signatures():
    b = _outlook()
    return b.signatures() if hasattr(b, "signatures") and b.outlook_running() else []


def list_contacts():
    return _outlook().list_contacts()


def find_person(name):
    """去公司通讯录里按姓名找：[{name, email, title, department}]。只有 Windows 的 Outlook 查得到，别的返回空的。"""
    f = getattr(_outlook(), "find_person", None)
    return f(name) if f else []


def outlook_running():
    """邮箱现在能不能读。有几个邮箱时，有一个能读就算。"""
    if accounts.current() is None and accounts.many():
        return any(not accounts.why_not(b) for b in accounts.each())
    return backend().outlook_running()


def due_reminders():
    """到时间的日程提醒，每个邮箱都看。"""
    out = []
    for one in accounts.loop(what="看日程提醒"):
        with one:
            out += backend().due_reminders()
    return out


def fill(msgs, size=3000):
    """列表里只有标题的邮件，补全正文、附件和收件人。"""
    return getattr(backend(), "fill", lambda x, n: x)(msgs, size)


def user_sync(run):
    """本人点的同步：Outlook 弹过安全提示后，只有这样才会再去读。"""
    b = _outlook()
    getattr(b, "resume", lambda: None)()
    ok = False
    try:
        run()
        ok = True
    finally:
        getattr(b, "settled", lambda ok: None)(ok)


def sent_expr(cfg):
    """「已发送」文件夹。"""
    return f"mail folder id {int(cfg['sent_folder_id'])}"


def wording(text):
    """界面文字里的「Outlook」按实际邮箱改说法。只用在程序自己的文字上，不能用在邮件内容上。"""
    import re
    if kind() == "outlook":
        return text.replace("旧版 Outlook", "Outlook 经典版") if osutil.WIN else text
    for a, b in (("本机 Outlook 发给自己", "用当前邮箱发给自己"), ("在 Outlook 中打开", "用邮件软件打开"), ("在 Outlook 里打开", "用邮件软件打开"),
                 ("在 Outlook 打开", "用邮件软件打开"), ("旧版 Outlook", "旧版 _OL_"), ("新版 Outlook", "新版 _OL_"),
                 ("新 Outlook", "新 _OL_"), ("Outlook 经典版", "_OL_ 经典版"), ("Outlook（classic）", "_OL_（classic）")):      # 软件的名字，不能改
        text = text.replace(a, b)
    text = re.sub(r"(?<![A-Za-z_]) ?(?<![A-Za-z_])Outlook(?![A-Za-z_(/.]) ?(?=草稿箱|日历|「草稿」|收件箱|联系人)", "", text)
    text = re.sub(r" ?(?<![A-Za-z_])Outlook(?![A-Za-z_(/.]) ?", "邮箱", text)
    return text.replace("_OL_", "Outlook")


def signature_html(name=None, cfg=None):
    """加在每封草稿末尾的签名：自己写的优先，其次是 Outlook 里选的那个。cfg：从哪个邮箱发，就用哪个邮箱的签名。"""
    import html
    from . import engine
    cfg = cfg or engine.load_config()
    t = (cfg.get("signature_text") or "").strip()
    if t:
        return ("<div style='font-family:\"PingFang SC\",\"Microsoft YaHei\",微软雅黑,sans-serif;font-size:14px;color:#222;line-height:1.7;margin-top:14px'>"
                + html.escape(t).replace("\n", "<br>") + "</div>")
    from .quote import unshell                              # 签名要接在正文后面，不能带着整套网页外壳
    if cfg.get("_box"):
        with using(cfg):
            return unshell(backend().signature_html(name))
    return unshell(backend().signature_html(name))


# ---------------- 有几个邮箱时：每个操作送到该去的那个 ----------------
# 第一个参数是编号：编号在哪个邮箱，就去哪个邮箱
ONE = {"read_body", "read_html", "get_recipients", "header_people", "save_attachments", "inline_images", "open_message", "message_class", "set_flag", "set_category",
       "draft_info", "update_draft", "edit_draft", "draft_files", "delete_draft", "set_event_subject", "set_event_time"}
MANY = {"message_states", "message_flags", "drafts_exist"}               # 第一个参数是一批编号：分到各个邮箱问，再合起来
ACCOUNT = {"list_drafts", "send_to_self"}                                # 第一个参数是邮箱地址
ITER = {"iter_new", "iter_folder"}


def _home(i):
    b = accounts.owner(i)
    if b is None:
        raise accounts.Gone("认不出这封邮件在哪个邮箱里，为免弄错，没有继续")
    return b


def _account_box(a):
    b = accounts.by_account(a)
    if b is None:
        raise SafetyViolation(f"安全红线拦截：{a or '（空）'} 不是你在 MindDesk 里连接的邮箱")
    return b


def for_draft(draft_id):
    """发送之前用：with mail.for_draft(编号): mail.send_confirmed_draft(编号)。草稿在哪个邮箱，就从哪个邮箱发出去。
    发送函数会核对是谁在调用它，所以这里只指明邮箱，不替它转手。"""
    return using(_home(draft_id)) if accounts.routed() else contextlib.nullcontext()


def split_ids(ids):
    """一批编号按邮箱分开：[(邮箱, [编号])]。邮箱已移除、停用的不问；Outlook 没开的也不问，免得把它叫起来。"""
    got = {}
    cfg = accounts.conf()
    on = {accounts.key(b): b for b in accounts.each(cfg)}
    for i in ids:
        try:
            b = accounts.owner(i, cfg)
        except accounts.Gone:
            continue
        if b is not None and accounts.key(b) in on:
            got.setdefault(accounts.key(b), []).append(i)
    return [(on[k], v) for k, v in got.items() if not accounts.why_not(on[k])]


def _route(name):
    if name in ONE:
        def run(i, *a, **k):
            with using(_home(i)):
                return getattr(backend(), name)(i, *a, **k)
    elif name in MANY:
        def run(ids, *a, **k):
            out, errs, parts = {}, [], split_ids(ids)
            for b, part in parts:
                try:
                    with using(b):
                        out.update(getattr(backend(), name)(part, *a, **k))
                except SafetyViolation:
                    raise
                except Exception as e:
                    errs.append(e)
            if errs and len(errs) == len(parts):
                raise errs[0]
            return out
    elif name in ACCOUNT:
        def run(a, *r, **k):
            with using(_account_box(a)):
                return getattr(backend(), name)(a, *r, **k)
    elif name == "create_draft":
        def run(*a, account=None, ref=None, **k):
            b = _account_box(account)
            if ref and accounts.key(accounts.of_message(ref[0])) != accounts.key(b):
                raise SafetyViolation("安全红线拦截：这封邮件是另一个邮箱收到的，不能从这个邮箱回复或转发")
            with using(b):
                return backend().create_draft(*a, account=account, ref=ref, **k)
    elif name == "create_event":                                         # 日历统一写到默认邮箱
        def run(*a, **k):
            with using(accounts.each()[0]):
                return backend().create_event(*a, **k)
    else:
        return None
    return functools.wraps(getattr(backend(), name))(run)


def _held(name):
    """边读边给的：每取下一批，都要先换回开始读的那个邮箱，不受中途别的操作影响。"""
    box = accounts.current()

    def run(*a, **k):
        it = getattr(backend(box), name)(*a, **k)
        while True:
            with using(box):
                try:
                    x = next(it)
                except StopIteration:
                    return
            yield x
    return run


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    if accounts.routed():
        return _held(name) if name in ITER else _route(name) or getattr(backend(), name)
    return getattr(backend(), name)
