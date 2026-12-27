"""从邮件里识别截止日期和会议时间（中文、英文）。

先用 days() 找出文字里所有的「日子」，截止日期和会议时间都从这里挑，只是语气要求不同。
要支持新的写法，加在 days() 里就行，两处同时生效。
"""
import calendar
import datetime as dt
import re

WD = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
EN_WD = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
EN_MO = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
CN = "一二三四五六七八九十"
CN_D = rf"(?:[{CN}]{{1,3}})"
EN_WDS = r"(mon|tue|wed|thu|fri|sat|sun)(?:[a-z]*day)?\b"
EN_MOS = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"

_PART = r"(?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚|夜里)"
_CLOCK = r"(?:\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*[点时](?!间)\s*(?:\d{1,2}\s*分?|半|整|一刻|三刻)?)"
_EN_CLOCK = r"(?:\d{1,2}(?::\d{2})?\s*[ap]\.?m\b\.?|\d{1,2}:\d{2}|noon|midnight|eod|cob|end of (?:the )?day|close of business)"
# 紧跟在日子后面的钟点：「下午3点」「18:30」「下班」「at 5pm」
TIME = re.compile(rf"\s*(?:[（(][^）)]{{0,8}}[）)]|(?:周|星期)[一二三四五六日天])?\s*[,，]?\s*(?:{_PART}?\s*{_CLOCK}|{_PART}|下班|(?:at\s+|by\s+)?{_EN_CLOCK})", re.I)
AFTER = re.compile(r"\s*(?:[（(][^）)]{0,8}[）)])?\s*(?:之前|以前|前|截止|为止|完成|反馈|提交|回复|内)")
BEFORE = re.compile(r"(?:(?:截止(?:时间|日期)?[为是:：]?|请于|请在|务必于|务必在|需于|需在|于|在|最晚|最迟|不晚于)\s*"
                    r"|\b(?:by|before|until|due(?:\s+date)?(?:\s+is|\s+on|\s*:)?|deadline(?:\s+is|\s*:)?|no later than)\s+(?:" + _EN_CLOCK + r"\s*(?:on\s+)?)?)$", re.I)

# 「项目进展截止12月15日」「截至12月15日的数据」说的是统计到哪天，不是要求哪天前完成
_ASOF_WORD = r"(?:进展|进度|数据|情况|统计|业绩|库存|明细|累计|回款|金额|口径|报表)"
ASOF_BEFORE = re.compile(_ASOF_WORD + r"[\s更新均为]{0,3}(?:截止|截至)(?:日期|时间)?[到至为是:：]*\s*$|截至[到]?\s*$|\bas of\s*$", re.I)
ASOF_AFTER = re.compile(r"^\s*[）)]?\s*的?" + _ASOF_WORD)


def _is_asof(text, start, end):
    """这个日期是不是统计口径。后面明确写了「前」的仍然算期限。"""
    before, after = text[max(0, start - 14): start], text[end: end + 10]
    if re.match(r"\s*(之前|以前|前)", after):
        return False
    return bool(ASOF_BEFORE.search(before) or (re.search(r"(截止|截至)[到至]?\s*$", before) and ASOF_AFTER.match(after)))


def asof_dates(text, ref):
    """正文里作为统计口径出现的日期集合，用来核对 AI 给出的期限。"""
    return {d for s, e, d, k in days(text or "", ref, loose=True) if k == "date" and _is_asof(text, s, e)}


def cn_int(s):
    s = str(s)
    if s.isdigit():
        return int(s)
    v = {c: i + 1 for i, c in enumerate(CN)}
    v["两"] = 2
    if "十" not in s:
        return v.get(s, 0)
    a, b = s.split("十", 1)
    return (v.get(a, 0) if a else 1) * 10 + (v.get(b, 0) if b else 0)


def _time_of(txt: str):
    """文字里的钟点。没写就是 18:00；「上午」10 点、「中午」12 点、「下班」17:30。"""
    txt = (txt or "").lower()
    m = re.search(r"(\d{1,2})\s*[:：点时]\s*(\d{1,2}|半|一刻|三刻)?", txt)
    en = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m", txt)
    if en:
        h, mi = int(en.group(1)) % 12 + (12 if en.group(3) == "p" else 0), int(en.group(2) or 0)
        if h < 24 and mi < 60:
            return h, mi
    elif m:
        h, mi = int(m.group(1)), {"半": 30, "一刻": 15, "三刻": 45}.get(m.group(2)) or int((m.group(2) or "0") if (m.group(2) or "0").isdigit() else 0)
        night = re.search("晚|夜里", txt)
        if (h == 12 and night) or h == 24:
            return 23, 59                            # 「晚上12点前」是当天结束
        if h < 12 and (night or re.search("下午|傍晚", txt)):
            h += 12
        if h < 24 and mi < 60:
            return h, mi
    for k, v in (("中午", (12, 0)), ("noon", (12, 0)), ("midnight", (23, 59)), ("早上", (9, 0)), ("早晨", (9, 0)), ("凌晨", (9, 0)), ("上午", (10, 0)),
                 ("下班", (17, 30)), ("傍晚", (18, 0)), ("晚", (20, 0))):
        if k in txt:
            return v
    return 18, 0


_MIDNIGHT = re.compile(r"(?<!\d)(?:0{1,2}|24)\s*(?:[:：]\s*00|[点时])|零点|零时|午夜|晚上?\s*(?:12|十二)\s*点|midnight", re.I)


def ai_time(s, text=""):
    """AI 写的截止时间，认不出就是 None。只给了日期、或者写成 0 点的，是原文没说几点：按原文里的钟点，也没有就 18:00。
    不然「周三前反馈」一到周三 0 点就算逾期了。text：原文里说时间的那几个字。"""
    try:
        d = dt.datetime.fromisoformat(str(s or "").strip().replace(" ", "T").replace("Z", "")[:16])
    except ValueError:
        return None
    if (d.hour, d.minute) == (0, 0) and not _MIDNIGHT.search(text or ""):
        h, m = _time_of(_YMD.sub(" ", text or ""))
        d = d.replace(hour=h, minute=m)
    return d


_YMD = re.compile(r"(?:20\d{2}\s*[年\-/.]\s*)?\d{1,2}\s*[月\-/.]\s*\d{1,2}\s*[日号]?")


def _mk(y, mo, d, ref: dt.datetime):
    if y is None:
        y = ref.year
        # 1 月份收到"12月20日"之类，视为去年；11 月收到"1月5日"视为明年
        if mo - ref.month > 6:
            y -= 1
        elif ref.month - mo > 6:
            y += 1
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def _workdays(d, n):
    while n > 0:
        d += dt.timedelta(days=1)
        n -= d.weekday() < 5
    return d


_PATS = [(k, re.compile(p, re.I)) for k, p in (
    ("ymd", r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})(?!\d)\s*[日号]?"),
    ("md", r"(?<![\d年.])(\d{1,2})\s*月\s*(\d{1,2})(?!\d)\s*[日号]"),
    ("md", rf"(?<![{CN}])({CN_D})月({CN_D})[日号]"),
    ("slash", r"(?<![\d./\-vV本])(\d{1,2})([/.\-])(\d{1,2})(?![\d./\-:：%]|\s*(?:天|个|人|点|周|月|年|分|元|万|次|份|条|级|章|版|kg|%))"),
    ("day", r"(?:(本月|这个月|当月|下个?月)\s*|(?<![\d月.\-/:：第]))(\d{1,2})\s*[号日](?![线楼院店机房码车线])"),
    ("rel", r"(大后天|后天|今天|今日|今晚|今早|当天|明天|明日|明晚|明早)"),
    ("week", r"(本周|这周|这个星期|本星期|下下周|下周|下个星期|下星期|上周|上星期)\s*([一二三四五六日天])(?![周个天])"),
    ("wd", r"(?<![本这下上每个])(?:周|星期|礼拜)([一二三四五六日天])(?![周个天])"),
    ("in", rf"(?<![\d第近过去前{CN}])(\d{{1,2}}|{CN_D}|两)\s*个?(工作日|小时|天|日|周|星期)\s*(?:之内|以内|内)"),
    ("span", r"(本周之?内|这周之?内|本周完成|本周底|本周末前|本月底|这个月底|月底之?前|本月之?内|年底前)"),
    ("off", r"(?:^|(?<=[\s，,。；;：:！!请在于]))(下班)(?=之?前)"),
    ("enmd", EN_MOS + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s*(20\d{2}))?"),
    ("endm", r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + EN_MOS + r"(?:\s+(20\d{2}))?(?![a-z])"),
    ("enrel", r"\b(today|tonight|tomorrow)\b"),
    ("enwd", r"\b(?:(this|next)\s+)?" + EN_WDS),
    ("enin", r"\bwithin\s+(\d{1,2})\s+(hours?|days?|business days?|working days?|weeks?)\b"),
    ("enend", r"\b(?:end of (?:the |this )?(week|month)|(eod|cob)(?!\s+(?:today|tomorrow|mon|tue|wed|thu|fri|sat|sun)))\b"),
)]
# 这些说法本身就带着期限的意思，不用再写「前」
SELF_TONE = {"in", "span", "off", "enin", "enend"}


def days(text, ref, loose=False):
    """文字里提到的日子：[(开始位置, 结束位置, 日期, 种类)]。种类 date 是具体日期，其他是相对说法。
    loose=True 时，「12/20」这种容易和数字混淆的写法不再要求后面跟着「前」。"""
    text, today, out = text.replace("　", " "), ref.date(), []
    monday = today - dt.timedelta(days=today.weekday())
    month_end = lambda y, m: dt.date(y, m, calendar.monthrange(y, m)[1])
    for kind, pat in _PATS:
        for m in pat.finditer(text):
            g, d, k = m.groups(), None, kind
            if kind == "ymd":
                d, k = _mk(int(g[0]), int(g[1]), int(g[2]), ref), "date"
            elif kind == "md":
                d, k = _mk(None, cn_int(g[0]), cn_int(g[1]), ref), "date"
            elif kind == "slash":
                tail = TIME.match(text, m.end())
                if not loose and not AFTER.match(text, tail.end() if tail else m.end()) and not re.search(r"\b(by|before|due)\s+$", text[:m.start()], re.I):
                    continue
                d, k = _mk(None, int(g[0]), int(g[2]), ref), "date"
            elif kind == "day":
                y, mo, dd = today.year, today.month, int(g[1])
                if (g[0] or "").startswith("下") or (not g[0] and dd < today.day):
                    y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
                try:
                    d = dt.date(y, mo, dd)
                except ValueError:
                    continue
            elif kind == "rel":
                d = today + dt.timedelta(days={"大": 3, "后": 2, "明": 1}.get(g[0][0], 0))
            elif kind == "week":
                d = monday + dt.timedelta(days=7 * (2 if g[0].startswith("下下") else {"下": 1, "上": -1}.get(g[0][0], 0)) + WD[g[1]])
            elif kind == "wd":
                d = today + dt.timedelta(days=(WD[g[0]] - today.weekday()) % 7)
            elif kind in ("in", "enin"):
                n, u = cn_int(g[0]), g[1].lower()
                if n > 31:                       # 「60 天内未回款的」是条件，不是要求
                    continue
                if "工作日" in u or "business" in u or "working" in u:
                    d = _workdays(today, n)
                elif "时" in u or "hour" in u:
                    d = (ref + dt.timedelta(hours=n)).date()
                else:
                    d = today + dt.timedelta(days=n * (7 if u in ("周", "星期") or "week" in u else 1))
            elif kind == "span":
                d = dt.date(today.year, 12, 31) if "年" in g[0] else month_end(today.year, today.month) if "月" in g[0] else monday + dt.timedelta(days=4)
            elif kind == "off":
                d = today
            elif kind == "enmd":
                d, k = _mk(int(g[2]) if g[2] else None, EN_MO[g[0][:3].lower()], int(g[1]), ref), "date"
            elif kind == "endm":
                d, k = _mk(int(g[2]) if g[2] else None, EN_MO[g[1][:3].lower()], int(g[0]), ref), "date"
            elif kind == "enrel":
                d = today + dt.timedelta(days=g[0].lower() == "tomorrow")
            elif kind == "enwd":
                w = EN_WD[g[1].lower()]
                d = monday + dt.timedelta(days=7 + w) if (g[0] or "").lower() == "next" else today + dt.timedelta(days=(w - today.weekday()) % 7)
            elif kind == "enend":
                d = today if g[1] else monday + dt.timedelta(days=4) if g[0].lower() == "week" else month_end(today.year, today.month)
            if d:
                out.append((m.start(), m.end(), d, k))
    # 同一处被两种写法认出时，留长的那个（「12月20日」里的「20日」不再单独算）
    out.sort(key=lambda x: (x[0], -x[1]))
    keep = []
    for x in out:
        note = keep and keep[-1][3] == "date" and re.fullmatch(r"\s*[（(]\s*", text[keep[-1][1]:x[0]])      # 「12月14日（下周一）」说的是同一天
        if not note and not any(a[0] <= x[0] and x[1] <= a[1] for a in keep):
            keep.append(x)
    return keep


# 这一小句说的是什么时候开会，不是什么时候交东西；「开会前给我」不算
_EVENT = re.compile(r"会议|开会|召开|参会|举行|培训|[例周月晨早晚审动通论盘结贯谈头]会|\b(?:meeting|training|webinar)\b", re.I)
_ERE = re.compile(r"会议?\s*(?:之前|以前|前)")
_CUT = re.compile(r"[，,。；;！!？?\n]")


def _is_event(text, s, e):
    head = _CUT.split(text[max(0, s - 40): s])[-1]
    tail = _CUT.split(text[e: e + 40])[0]
    return bool(_EVENT.search(head + "|" + tail)) and not _ERE.search(tail)


def find_deadline(text: str, ref: dt.datetime):
    """返回 (datetime 截止时间, 原文片段) 或 (None, None)。

    只认"带截止语气"的日期（xx前 / 截止 / 请于 xx / by Friday），避免把会议时间、文件日期当作截止日。
    同一封里既写了几点开会、又写了几点前交：以要交的为准，哪怕会先开。只写了开会时间的，就用开会时间。
    """
    if not text:
        return None, None
    text, cands = text.replace("　", " "), []
    for s, e, d, kind in days(text, ref):
        t = TIME.match(text, e)
        end = t.end() if t else e
        a, b = AFTER.match(text, end), BEFORE.search(text[max(0, s - 24): s])
        ahead = kind in ("rel", "enrel") and d > ref.date() or kind == "week" and d >= ref.date()      # 「明天」「下周三」这样说也算
        if not (a or b or ahead or kind in SELF_TONE) or _is_asof(text, s, e):
            continue
        if kind in ("date", "day") and not a and d < ref.date():       # 收到邮件时已经过去、又没写「前」的，不是给你的期限
            continue
        if d < ref.date() - dt.timedelta(days=1):
            continue
        frag = text[s: a.end() if a else end]
        pre = re.search(r"(?:at |by )?(" + _EN_CLOCK + r")\s*(?:on\s+)?$", text[max(0, s - 16): s], re.I) if kind.startswith("en") or kind == "date" else None
        clock = text[e:end] + (pre.group(1) if pre and not t else "") + (text[s:e] if kind in ("rel", "off") else "")
        if kind in ("in", "enin") and re.search("小时|hour", text[s:e], re.I):
            when = ref + dt.timedelta(hours=cn_int(re.search(rf"\d+|{CN_D}|两", text[s:e]).group(0)))
        else:
            when = dt.datetime.combine(d, dt.time(*_time_of(clock)))
        cands.append((when, frag.strip(), not a and _is_event(text, s, end), bool(a or b)))
    if any(tone and not event for _, _, event, tone in cands):
        cands = [c for c in cands if not c[2]]
    return min(cands, key=lambda c: c[0])[:2] if cands else (None, None)


_SPAN = re.compile(r"\s*(?:[（(]?[周星期一二三四五六日天]{1,3}[)）]?)?\s*[,，]?\s*(上午|下午|晚上|中午)?\s*(\d{1,2})\s*[:：点]\s*(\d{0,2})\s*分?"
                   r"(?:\s*[-~—至到]\s*(上午|下午|晚上)?\s*(\d{1,2})\s*[:：点]\s*(\d{0,2}))?")


def find_meeting_time(text: str, ref: dt.datetime):
    """找会议 / 培训的开始时间和时长：必须有日期 + 明确的钟点（「12月3日 14:00-16:00」「下周二上午10点」）。
    返回 (开始时间, 分钟数, 原文片段) 或 (None, None, None)。找不准宁可不返回。"""
    if not text:
        return None, None, None
    text = text.replace("　", " ")

    def at(d, ap, h, mi):
        h, mi = int(h), int(mi or 0)
        if ap in ("下午", "晚上") and h < 12:
            h += 12
        return dt.datetime(d.year, d.month, d.day, h, mi) if h < 24 and mi < 60 else None

    cands = []
    for s, e, d, kind in days(text, ref):
        t = _SPAN.match(text, e) if kind in ("date", "rel", "week", "wd") else None
        start = t and at(d, t.group(1), t.group(2), t.group(3))
        if not start or start < ref - dt.timedelta(hours=1):
            continue
        end = at(d, t.group(4) or t.group(1), t.group(5), t.group(6)) if t.group(5) else None
        cands.append((kind != "date", start, int((end - start).total_seconds() // 60) if end and end > start else 60, text[s: t.end()]))
    # 写了具体日期的优先（「12月3日（周三）14:00」里的「周三」不再单独算）
    return min(cands)[1:] if cands else (None, None, None)
