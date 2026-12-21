"""邮箱统一入口：其他模块只调用这里，由设置决定实际走哪一种。

- outlook：本机的 Outlook。Mac 上是旧版（outlook.py，AppleScript），Windows 上是经典版（outwin.py，COM）
- imap：QQ、网易、企业邮箱、Gmail 等（imapbox.py），Mac 和 Windows 都能用
- demo：虚构邮箱（demobox.py），演示和测试用
各模块的函数名和返回格式一致；要支持新的邮箱，照着写一个同样的模块，登记到 KINDS 即可（tests 会核对函数齐不齐）。
"""
import contextlib
import importlib
import json

from . import osutil
from .outlook import SafetyViolation  # noqa: F401

KINDS = {"outlook": "outlook", "imap": "imapbox", "demo": "demobox"}          # 设置里的写法 → 模块
_cache = {"sig": None, "kind": None}


def can_outlook():
    """这个系统能不能读本机的 Outlook。"""
    return osutil.MAC or osutil.WIN


def kind(cfg=None):
    if cfg is None:
        from . import engine
        try:
            sig = osutil.sig(engine.CONFIG)
            if sig and _cache["sig"] == sig:
                return _cache["kind"]
            cfg = json.loads(osutil.read_text(engine.CONFIG))
            _cache.update(sig=sig, kind=kind(cfg))
            return _cache["kind"]
        except (OSError, ValueError):
            cfg = {}
    k = (cfg.get("mail") or {}).get("kind")
    return k if k in KINDS and not (k == "outlook" and not can_outlook()) else "outlook" if osutil.MAC else "imap"


def backend(cfg=None):
    k = kind(cfg)
    return importlib.import_module("." + ("outwin" if k == "outlook" and osutil.WIN else KINDS[k]), __package__)


def held():
    """后台读取是不是被 Outlook 的安全提示拦住、暂停了（只有 Windows 的 Outlook 经典版会）。"""
    return getattr(backend(), "held", lambda: False)()


def low():
    """不着急的后台任务包在里面：让着同步和你点的操作（Windows 的 Outlook 一次只能做一件事）。"""
    return getattr(backend(), "low", contextlib.nullcontext)()


def fill(msgs):
    """列表里只有标题的邮件，补全附件和收件人。"""
    return getattr(backend(), "fill", lambda x: x)(msgs)


def user_sync(run):
    """本人点的同步：Outlook 弹过安全提示后，只有这样才会再去读。"""
    b = backend()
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


def signature_html(name=None):
    """加在每封草稿末尾的签名：自己写的优先，其次是 Outlook 里选的那个。"""
    import html
    from . import engine
    t = (engine.load_config().get("signature_text") or "").strip()
    if t:
        return ("<div style='font-family:\"PingFang SC\",\"Microsoft YaHei\",微软雅黑,sans-serif;font-size:14px;color:#222;line-height:1.7;margin-top:14px'>"
                + html.escape(t).replace("\n", "<br>") + "</div>")
    return backend().signature_html(name)


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(backend(), name)
