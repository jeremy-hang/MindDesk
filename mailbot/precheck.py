"""发出前查一遍：说了有附件却没带、称呼和收件人对不上、日期和星期对不上、期限已经过了、地址是第一次发或者像是打错了。

只用本机的规则和往来记录，不问 AI，不联网。只提醒，发不发由你定。
宁可少说：拿不准的不提，免得每次都弹、你就不看了。新加一种检查，照着写一个函数放进 RULES。
"""
import datetime as dt
import re

from . import accounts, dates, whois

# ---------------- 附件 ----------------
_HAS = re.compile(r"(?:见|如|详见|参见|参考|参阅|查收|查阅|查看|填写|看|在|随信|随函|随邮件|现将|已将|把)(?:一下|下|本邮件|邮件|下方|以下)?的?附件|附件(?:是|为|里是|中是|中为|如下|请查|供|发您|发你|发给|中的|里的|所示)|(?:随信|随函|随邮件)附|附上|附件[：:]"
                  r"|(?:please (?:find|see)|see|find|i(?:'ve| have)|is|are|enclosed|here (?:is|are))[^.\n]{0,24}\battach(?:ed|ment)", re.I)
# 说的是别人的、以前的附件，或者就是在说没有附件
_NOT_MINE = re.compile(r"(?:你|您|他|她|对方|客户|之前|上次|上封|上一封|昨天|前面|原邮件|原来|刚才|刚刚)[^，。；！\n]{0,14}附件|附件[^，。；！\n]{0,8}(?:收到|打不开|没收到|没看到|没有|看不到|下载不了|已阅|回传|发我|给我|发回|返回)"
                       r"|(?:没有|没带|没|无|不带|不用|无需|忘|漏|缺|少|收到)[^，。；！\n]{0,6}附件|(?:作为|以|用|添加|上传|粘贴|放|写)[^，。；！\n]{0,6}附件(?:形式|的形式|里发|发我)|your attach|附件[^，。；！\n]{0,10}(?:吗|？|\?)", re.I)


def attach(x):
    s = next((s for s in re.split(r"[。！!；;\n]", x["text"]) if _HAS.search(s) and not _NOT_MINE.search(s)), "")
    if s and not x["files"]():
        return [f"正文写了「{_cut(s)}」，但没有带附件"]


# ---------------- 称呼 ----------------
_TITLE = re.compile(r"(?:总监|总经理|副总|经理|老师|主任|部长|处长|科长|局长|院长|校长|所长|主管|组长|队长|店长|书记|工程师|教授|博士|医生|律师|先生|女士|小姐|同学|师傅|总|董|工|姐|哥)$")
_HELLO = re.compile(r"^\s*(?:尊敬的|敬爱的|亲爱的|hi|hello|hey|dear|哈[喽啰罗]|嗨|嘿|你好|您好)?[\s,，~～!！]*([^，,。！!：:\n]{1,24}?)\s*(?:[，,：:]?\s*(?:您好|你好|大家好|早上好|上午好|中午好|下午好|晚上好)|好(?=[，,。！!：:\s]|$)|[：:，,])", re.I)
_ALL = re.compile(r"各位|大家|所有|全体|诸位|同事|同仁|团队|领导|老板|客户|伙伴|朋友|亲$|你们|部|组|公司")


_NOT_NAME = re.compile(r"^(?:周末|新年|节日|时间|单价|任务|项目|小[计结时程]|施工|谢谢|辛苦|方案|金额|常规|安[装排]|任何|全部|应[该收付]|平[均时]|高[级峰]|明[天细日])")


def _names(text, known=lambda n: None):
    """第一行称呼里的人：[(称呼原样, 去掉职务的名字, 带没带职务)]。认不准就是空的：
    带职务的（张总、张三老师）要是姓氏开头，或者是你认识的人；不带的还得后面跟着「你好」，不然「单价：」「谢谢，」都像人名。"""
    m = _HELLO.match(text.lstrip())
    if not m or _ALL.search(m[1]):
        return []
    out, polite = [], "好" in m[0][m.end(1) - m.start():]
    for w in re.split(r"[、/／&和及\s]+", m[1].strip()):
        n = re.sub(r"^[老小阿](?=[一-龥]$)", "", _TITLE.sub("", w))
        titled = n != w
        last = n[:1] in whois.SURNAMES or n[:2] in whois.SURNAMES
        ok = re.fullmatch(r"[一-龥]{1,4}", n) and not _NOT_NAME.match(w) and (last and (titled or polite and len(n) > 1) or len(n) > 1 and known(n))
        if not ok:
            return []                                       # 有一个不像人名，整行就不当称呼
        out.append((w, n, titled))
    return out


def _is(n, titled, who):
    """这个名字是不是这个人：全名、名字后两个字、带职务时只叫姓或者一个字（超哥）。"""
    return any(n == f or len(n) >= 2 and (n in f or f in n) or titled and len(n) == 1 and n in f for f in who if re.search(r"[一-龥]", f))


def _stem(e):
    """zhangsan02@a.com → zhangsan：同一个人常有几个差不多的邮箱。"""
    return re.sub(r"[\d._-]+", "", e.split("@")[0])


def hello(x):
    if not _HELLO.match(x["text"].lstrip()):
        return []
    pool, all_, out = x["pool"](), x["to"] + x["cc"], []
    find = lambda n: next((p for p in pool.by.values() if any(n == f or len(f) == 3 and f.endswith(n) for f in p["forms"])), None)
    to = [pool.by.get(e) for e in all_]
    for w, n, titled in _names(x["text"], find):
        if any(t and _is(n, titled, t["forms"]) for t in to):
            continue
        known = len(n) > 1 and find(n)
        if all(t and re.search(r"[一-龥]", t["name"]) and whois.is_person(t["name"]) for t in to):
            who = "、".join(dict.fromkeys(t["name"] for t in to[:3])) + ("等人" if len(to) > 3 else "")
            out.append(f"称呼写的是「{w}」，收件人是{who}")
        elif known and not any(_stem(known["email"]) == _stem(e) for e in all_):      # 有认不出是谁的地址：只有称呼是你认识的另一个人才说
            out.append(f"称呼写的是「{w}」，收件人里没有 {known['email']}")
    return out[:2]


# ---------------- 日期 ----------------
_WEEK = r"(?:周|星期|礼拜)([一二三四五六日天])"
_DAY = r"(?:(20\d\d)\s*年\s*)?(1[0-2]|0?[1-9])\s*月\s*(3[01]|[12]\d|0?[1-9])\s*[日号]?(?!\d)"
_PAIR = re.compile(rf"(?<![\d\-~～—至到]){_DAY}\s*[（(,，]?\s*(?:本|下|上|这)?{_WEEK}(?!\s*[\-~～—至到、/])|(?<![\-~～—至到、/每]){_WEEK}\s*[（(,，]?\s*{_DAY}(?!\s*[\-~～—至到、/])")


def week(x):
    out = []
    for m in _PAIR.finditer(x["text"]):
        y, mo, d, w = (m[1], m[2], m[3], m[4]) if m[4] else (m[6], m[7], m[8], m[5])
        day = dates._mk(int(y) if y else None, int(mo), int(d), x["now"])
        if day is None:
            out.append(f"「{_cut(m[0])}」：没有这一天")
        elif day.weekday() != dates.WD[w]:
            out.append(f"「{_cut(m[0])}」：{day.month}月{day.day}日是周{'一二三四五六日'[day.weekday()]}")
    return list(dict.fromkeys(out))[:2]


_ASK = re.compile(rf"(?:请|烦请|麻烦|务必|需|望)[^。；！\n]{{0,16}}?{_DAY}[^。；！\n]{{0,8}}?(?:之前|以前|前)(?![期面的])")


def past(x):
    for m in _ASK.finditer(x["text"]):
        day = dates._mk(int(m[1]) if m[1] else None, int(m[2]), int(m[3]), x["now"])
        if day and 0 < (x["now"].date() - day).days <= 120:
            return [f"「{_cut(m[0])}」：这个日期已经过了"]


# ---------------- 地址 ----------------
def _near(a, b):
    """只差一个字符（多打、少打、打错、两个字母颠倒）。"""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = next((k for k, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:] or a[i + 2:] == b[i + 2:] and a[i:i + 2] == b[i:i + 2][::-1]


def _wrote(emails):
    """资料库里你给谁发过信：(发过的那几个, 一共发过几封)。资料库里记的收件人是名字，不在通讯录里的记 @ 前面那段。"""
    from . import engine, library
    st = engine.load_state()
    done = {str(e).lower() for r in st["messages"].values() for a in r.get("actions") or [] if a.get("state") == "sent" for e in (a.get("to") or []) + (a.get("cc") or [])}
    done |= {str(e).lower() for b in engine._SENT.values() for m in b.values() for e in (m.get("to") or []) + (m.get("cc") or [])}
    with library.opened() as c:
        n = c.execute("SELECT COUNT(*) FROM cards WHERE category = 'sent'").fetchone()[0]
        for e in emails:
            if e not in done and any(e.split("@")[0] in (r[0] or "").lower().split("、") for r in c.execute("SELECT recipients FROM cards WHERE category = 'sent' AND recipients LIKE ?", (f"%{e.split('@')[0]}%",))):
                done.add(e)
    return done, n


def address(x):
    pool, out = x["pool"](), []
    new = [e for e in x["to"] + x["cc"] if e not in pool.me and e not in pool.by and e not in pool.sent]
    if not new:
        return out
    done, n = _wrote(new)
    seen = {e.split("@")[-1] for e in pool.by} | {e.split("@")[-1] for e in pool.me} | whois._PUBLIC
    for e in new:
        dom = e.split("@")[-1]
        if e in done:
            continue
        like = next((d for d in sorted(seen) if dom not in seen and _near(dom, d)), "")
        if like:
            out.append(f"{e}：和常见的 @{like} 只差一点，是不是打错了")
        elif pool.outside(e) or not pool.home:
            if n >= 20:                                     # 刚开始用，谁都是第一次，就不说
                out.append(f"{e}：没有和这个地址来往过，核对一下有没有写错")
    return out[:3]


def _cut(s, n=24):
    s = re.sub(r"\s+", " ", s).strip(" ，,：:")
    return s if len(s) <= n else s[:n] + "…"


RULES = {"attach": attach, "hello": hello, "week": week, "past": past, "address": address}


def people(cfg):
    """往来过的人。用到时才去翻（要零点几秒），一次发好几封只翻一遍。"""
    keep = []

    def get():
        if not keep:
            keep.append(whois._local(cfg))
        return keep[0]
    return get


def look(text, to, cc=(), files=list, who=None, now=None, only=()):
    """text：你自己写的正文，不含引用的原邮件。files：用到时才去取附件名。who：见 people。返回 [{kind, say}]；某一项出错不影响别的，更不影响发送。"""
    from . import engine
    low = lambda l: list(dict.fromkeys(str(e).strip().lower() for e in l or [] if str(e).strip()))
    x = {"text": text or "", "to": low(to), "cc": low(cc), "files": files, "now": now or engine.now(), "pool": who or people(engine.load_config())}
    out = []
    for k, f in RULES.items():
        if only and k not in only:
            continue
        try:
            out += [{"kind": k, "say": s} for s in f(x) or []]
        except Exception as e:
            engine.log(f"发出前检查「{k}」没做成：{type(e).__name__} {e}")
    return out
