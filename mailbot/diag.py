"""诊断信息：一份可以直接发给作者的文字，用来查「卡」「读不到」「更新不了」这类问题。
只在你点了「导出」时才生成，不会自动上传。不含邮件标题、正文、人名、邮箱地址和密钥；导出前页面上会整份显示给你看。"""
import datetime as dt
import faulthandler
import os
import platform
import re
import sys
import threading
import time
import traceback

from . import __version__, accounts, engine, mail, osutil

START = time.time()
_crash = {"f": None}


def watch():
    """后台启动时调用：没人接住的错误写进运行记录；程序整个崩掉时，把停在哪一行写进 crash.log。
    Windows 上后台没有输出窗口，不这样做，崩溃就什么都不会留下。"""
    def note(kind, e, tb, where):
        if not issubclass(kind, (SystemExit, KeyboardInterrupt)):
            engine.log(f"后台意外出错（{where}）：" + "".join(traceback.format_exception(kind, e, tb)).rstrip())
    sys.excepthook = lambda k, e, tb: note(k, e, tb, "主程序")
    threading.excepthook = lambda a: note(a.exc_type, a.exc_value, a.exc_traceback, a.thread.name if a.thread else "?")
    try:
        p = os.path.join(engine.DATA, "crash.log")
        big = os.path.exists(p) and os.path.getsize(p) > 200_000
        _crash["f"] = open(p, "w" if big else "a", encoding="utf-8")       # 一直开着：崩溃的那一刻来不及再打开
        _crash["f"].write(f"[{engine.now():%Y-%m-%d %H:%M:%S}] 启动 {__version__}\n")
        _crash["f"].flush()
        faulthandler.enable(_crash["f"])
    except (OSError, ValueError) as e:
        engine.log(f"崩溃记录没有打开：{e}")
MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
FILE = re.compile(r"[^\s，。：:；、（）()「」《》\"'/\\]+\.(?:xlsx?|csv|docx?|pptx?|pdf|zip|rar|msg|eml|txt|png|jpe?g)\b", re.I)
SECRET = re.compile(r"(?i)\b(?:sk-|bearer\s+|key[=:]\s*)[\w.-]{8,}")


def _words(cfg, st):
    """要遮住的字：我的姓名、联系人姓名、邮件和待办的标题。长的先换，免得换掉一半。"""
    w = {cfg.get("my_name"), cfg.get("my_role")} | {p.get("name") for p in cfg.get("directory") or []}
    w |= {g.get("name") for g in cfg.get("groups") or []}
    for m in st["messages"].values():
        s = str(m.get("subject") or "")
        w |= {s, engine.clean_subject(s), m.get("sender_name")}
    w |= {t.get("title") for t in st["todos"].values()}
    return sorted((x.strip() for x in w if isinstance(x, str) and len(x.strip()) >= 2), key=len, reverse=True)


def hide(text, words=()):
    for a in {os.path.expanduser("~"), os.path.expanduser("~").replace("\\", "/")}:
        text = text.replace(a, "~")
    text = SECRET.sub("<密钥>", MAIL.sub("<邮箱>", text))
    for k in range(0, len(words), 400):
        text = re.sub("|".join(map(re.escape, words[k:k + 400])), "<…>", text)
    return FILE.sub("<文件>", text)


def _log(n, name="run.log", size=300_000):
    """一个日志文件的最后 n 行。"""
    try:
        with open(os.path.join(engine.DATA, name), "rb") as f:
            f.seek(max(0, os.path.getsize(f.name) - size))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


BAD = re.compile(r"出错|意外|失败|没有成功|没有做完|操作慢|各项耗时|取消|停一下|不让程序打开|重启后台|看板已启动|已更新到|Error|Traceback")


def _errors(days=7, most=200):
    """最近几天的报错、慢操作和重启。同样的话只留最后一次，写上一共几次，免得一种报错刷满。"""
    since, seen = f"[{engine.now() - dt.timedelta(days=days):%Y-%m-%d}", {}
    lines = _log(10 ** 9, "run.log.1", 2_500_000) + _log(10 ** 9, "run.log", 2_500_000)
    for i, x in enumerate(lines):
        if not x.startswith("[2") or x < since or not BAD.search(x):
            continue
        more = []                                              # 出错后面跟着的几行是出错位置，最后一行是原因
        for y in lines[i + 1:i + 60]:
            if y.startswith("[2"):
                break
            more.append(y)
        k = re.sub(r"\d+", "#", x[21:])
        n = seen.pop(k, (0,))[0] + 1
        seen[k] = (n, x + (f"（7 天内共 {n} 次）" if n > 1 else ""), more[-6:])
    return [y for _, x, more in list(seen.values())[-most:] for y in [x, *more]]


def _outlook(cfg):
    """Windows 上 Outlook 和这台电脑的情况：(初步判断, 明细)。问不到就写明，不影响其他内容。"""
    from . import outwin, wincheck
    exe, a = outwin._exe(), {}
    out = [f"Outlook 程序：{ {64: '64 位', 32: '32 位'}.get(outwin._exe_bits(exe), '看不出位数') if exe else '没找到'}；MindDesk 用的 Python：{64 if sys.maxsize > 2 ** 32 else 32} 位"]
    try:
        a = outwin.about()
        out.append(f"Outlook 版本 {a['version'] or '?'}；缓存模式 { {True: '是', False: '否'}.get(a['cached'], '?')}；收件箱 {a['inbox'] if a['inbox'] is not None else '?'} 封；邮箱文件 {a['size'] / 1e9:.1f} GB")
        out.append("加载项：" + ("、".join(a["addins"]) or "没有"))
    except Exception as e:
        out.append(f"问不到 Outlook：{e}")
    out.append(f"直接读原文：{outwin._RAW_OFF['why'] or '没有报错'}；排队等着改的标签 {outwin.labels_left()} 封；安全提示暂停同步：{'是' if outwin.held() else '否'}")
    up, hist = max(1, time.time() - START), outwin.HISTORY
    used = {k: v["sum"] for k, v in outwin.TIMES.items() if not k.endswith(hist)}
    share = sum(used.values()) / up, max(used, key=used.get, default=""), up
    from . import library
    out.append(f"MindDesk 占着 Outlook 的时间：平时 {sum(used.values()):.0f} 秒，占运行时间的 {share[0]:.1%}；你离开时补历史邮件 {sum(v['sum'] for k, v in outwin.TIMES.items() if k.endswith(hist)):.0f} 秒；历史邮件{'还没补完' if library.left(cfg) else '已经补完'}")
    out.append("各项 Outlook 操作（次数 / 平均秒 / 最慢秒 / 出错；歇着的时间不算）：")
    for k, v in sorted(outwin.TIMES.items(), key=lambda x: -x[1]["sum"]):
        out.append(f"  {k}：{v['n']} / {v['sum'] / v['n']:.2f} / {v['max']:.1f} / {v['bad']}")
    got, err = wincheck.collect()
    tips = wincheck.judge(got, a, outwin.TIMES, bool(cfg.get("outlook_categories")), share)
    return tips or ["没看出明显的原因"], out + ["", "【这台电脑】"] + wincheck.lines(got, err)


def text():
    cfg, st = engine.load_config(), engine.load_state()
    yes = lambda k, d=True: "开" if cfg.get(k, d) else "关"
    s = engine.SCAN_STATUS
    out = [f"MindDesk {__version__}　{engine.now():%Y-%m-%d %H:%M}　已运行 {(time.time() - START) / 3600:.1f} 小时",
           f"系统 {platform.platform()}；Python {platform.python_version()}",
           f"邮箱方式 {(cfg.get('mail') or {}).get('kind') or 'outlook'}；邮件 {len(st['messages'])} 封，待办 {len(st['todos'])} 条（未完成 {sum(t['status'] == 'open' for t in st['todos'].values())}）；数据 {engine.folder_size(engine.DATA) / 1e6:.0f} MB",
           f"同步间隔 {cfg.get('sync_minutes')} 分钟，读最近 {cfg.get('scan_days')} 天；上次同步 {st.get('last_scan') or '没有'}；现在{'正在同步：' + str(s.get('msg')) if s['running'] else '没在同步'}",
           f"分类标签 {yes('outlook_categories')}；待办写日历 {yes('calendar_sync')}；会议写日历 {yes('meeting_sync')}；提前写草稿 {yes('auto_prepare')}；转发草稿 {yes('auto_create_forward_drafts', False)}；AI {'开' if (cfg.get('ai') or {}).get('enabled') else '关'}"]
    if accounts.many(cfg):                                 # 几个邮箱各是什么情况；账号不写出来，用编号
        for n, b in enumerate(accounts.each(cfg, off=True), 1):
            k = accounts.key(b)
            got = sum(1 for m in st["messages"].values() if (m.get("box") or accounts.key(cfg)) == k)
            err = (accounts.ERR.get(k) or ["", ""])
            out.append(f"邮箱 {n}{'（默认）' if k == accounts.key(cfg) else ''}：{(b.get('mail') or {}).get('kind') or 'outlook'}；{'启用' if b.get('on', True) else '停用'}；邮件 {got} 封；上次读取 {((st.get('box_scan') or {}).get(k) or {}).get('last') or st.get('last_scan') or '没有'}；{'没读到：' + str(err) if any(err) else '正常'}")
    if mail.kind(cfg) == "outlook" and osutil.WIN:
        tips, more = _outlook(cfg)
        out += ["", "【初步判断】只是线索，要结合当时的情况看"] + [f"- {x}" for x in tips] + ["", "【Outlook】"] + more
    out += ["", "【最近 7 天的报错、慢操作和重启】"] + (_errors() or ["没有"])
    out += ["", "【后台程序的输出，崩溃时原因在这里】"] + (_log(60, "crash.log") + _log(60, "web.log") or ["没有"])
    out += ["", "【最近的运行记录】"] + _log(500)
    return hide("\n".join(out), _words(cfg, st))
