"""所有检查的第一行都是 import sandbox：先把数据位置换到临时文件夹，再载入程序。

真出过的事：有一份检查漏改了资料库的位置，在正式的资料库上执行了清空。所以除了换位置，这里还装了一道拦截：
检查运行时，不管哪段代码、用什么办法去打开正式的 data 文件夹或 config.json，都当场报错停下。
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.realpath(tempfile.mkdtemp(prefix="minddesk-check-"))
atexit.register(shutil.rmtree, HOME, True)
os.makedirs(os.path.join(HOME, "data"))
tempfile.tempdir = os.path.join(HOME, "tmp")          # 各份检查随手建的临时文件夹也放这里面，结束时一起清掉，不在电脑上越积越多
os.makedirs(tempfile.tempdir)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _real():
    """正式的数据在哪几个地方：和程序放一起的，和换过位置以后的。"""
    homes = [ROOT]
    try:
        with open(os.path.join(ROOT, "data-location.json"), encoding="utf-8") as f:
            homes.append(json.load(f).get("home") or ROOT)
    except (OSError, ValueError, AttributeError):
        pass
    return tuple(os.path.join(os.path.realpath(h), x) for h in homes for x in ("data", "config.json"))


REAL = _real()
_WATCH = {"open", "sqlite3.connect", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "shutil.rmtree", "shutil.move", "shutil.copyfile"}


class TouchedRealData(BaseException):
    """不用 Exception：程序里到处有「出错就记一笔、接着走」，那样会被吞掉。"""


def _guard(event, args):
    if event not in _WATCH:
        return
    # 清理临时文件夹时用的是「某个文件夹里的 data」这种相对名字，不是正式的那个
    inside = event == "open" and args[1] is None or event in ("os.remove", "os.rmdir", "os.mkdir") and args[-1] not in (-1, None) or event == "os.rename" and args[-1] not in (-1, None)
    for a in args[:2]:
        if isinstance(a, bytes):
            a = os.fsdecode(a)
        if not isinstance(a, str) or not a or a == ":memory:" or inside and not os.path.isabs(a):
            continue
        p = os.path.abspath(a[5:].split("?")[0] if a.startswith("file:") else a)
        if any(p == r or p.startswith(r + os.sep) for r in REAL):
            raise TouchedRealData(f"检查里碰到了正式数据，已拦下：{event} {p}")


sys.addaudithook(_guard)

os.environ["MINDDESK_HOME"] = HOME
os.environ.pop("MAILBOT_STATE", None)
from mailbot import engine, kb, library, newmail  # noqa: E402,F401  这几个在载入时就定好了位置，要赶在这时候载入

del os.environ["MINDDESK_HOME"]                    # 检查的是平时的样子，不是演示；检查里另外启动的程序各自指定位置
engine.DEMO = False
engine.POINTER = os.path.join(HOME, "data-location.json")
with open(engine.POINTER, "w", encoding="utf-8") as _f:
    json.dump({"home": HOME}, _f)


def _finish_first(call):
    """每一项检查做完，先等后台的同步和「和上期比」也做完，再收拾现场：不然它会写进下一项的数据，或者在假邮箱撤掉以后去找真的 Outlook。"""
    def go(self, method):
        try:
            return call(self, method)
        finally:
            for t in threading.enumerate():
                if t.name in ("changes", "sync"):
                    t.join(30)
    return go


unittest.TestCase._callTestMethod = _finish_first(unittest.TestCase._callTestMethod)
