"""手动待办：自己加的事（不来自邮件）。

- 一句话添加：「周五前催张三交报价」→ 自动认出截止时间、分组、联系人、优先级、重复规则；
- 粘贴提取：把聊天记录 / 会议纪要粘进来，拆出几件事（开了 AI 用 AI，没开按行用规则）；
- 重复待办：每天 / 每个工作日 / 每周几 / 每月几号 / 每月底，完成一次自动生成下一次；
- 备注、标签（分组）、相关的人。

手动待办和邮件待办放在同一个 st["todos"] 里，kind = "todo"，manual = True，msg_ids 为空（也可以关联邮件）。
key 用 "manual|<id>"，扫描邮件时不会把它和邮件待办合并，也不会被「已发送同主题邮件」判成疑似完成。
"""
import calendar
import datetime as dt
import re
import uuid

from . import engine, llm
from .dates import ai_time, find_deadline, _time_of

WD = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}
CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
TIME_RE = r"(?:\s*(?:早上|上午|中午|下午|晚上|下班)?\s*(?:\d{1,2}[:：点]\d{0,2}(?:分|半)?)?)"
REPEAT_LABEL = {"daily": "每天", "workday": "每个工作日", "weekly": "每周", "monthly": "每月", "monthend": "每月底"}


def _n(s):
    s = str(s)
    if s.isdigit():
        return int(s)
    if s.startswith("十"):
        return 10 + CN_NUM.get(s[1:], 0)
    if "十" in s:
        a, b = s.split("十", 1)
        return CN_NUM.get(a, 1) * 10 + CN_NUM.get(b, 0)
    return CN_NUM.get(s, 0)


def _hm(txt, default=(18, 0)):
    """时间：没写就用默认（18:00，和邮件待办一致）。"""
    if not re.search(r"\d{1,2}[:：点]|早上|上午|中午|下午|晚上|下班", txt or ""):
        return default
    h, mi = _time_of(txt)
    if re.search(r"\d{1,2}点半", txt or ""):
        mi = 30
    if "早上" in (txt or "") and h == 18:
        h, mi = 9, 0
    return h, mi


def _at(d, frag):
    h, mi = _hm(frag)
    return dt.datetime(d.year, d.month, d.day, h, mi)


# ---------------- 重复规则 ----------------
def _parse_repeat(text):
    """返回 (规则 dict, 原文片段) 或 (None, None)。"""
    m = re.search(r"每(?:个)?工作日" + TIME_RE, text)
    if m:
        return {"type": "workday"}, m.group(0)
    m = re.search(r"每(?:天|日)" + TIME_RE, text)
    if m:
        return {"type": "daily"}, m.group(0)
    m = re.search(r"每(?:周|星期|礼拜)([一二三四五六日天1-7])" + TIME_RE, text)
    if m:
        return {"type": "weekly", "day": WD[m.group(1)]}, m.group(0)
    m = re.search(r"每(?:个)?月(?:底|末)" + TIME_RE, text)
    if m:
        return {"type": "monthend"}, m.group(0)
    m = re.search(r"每(?:个)?月\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]" + TIME_RE, text)
    if m:
        return {"type": "monthly", "day": max(1, min(31, _n(m.group(1))))}, m.group(0)
    return None, None


def repeat_label(rule):
    if not rule:
        return ""
    t = rule.get("type")
    if t == "weekly":
        return "每周" + "一二三四五六日"[int(rule.get("day", 0)) % 7]
    if t == "monthly":
        return f"每月 {rule.get('day', 1)} 号"
    return REPEAT_LABEL.get(t, "")


def next_occurrence(rule, after, hm=(18, 0)):
    """严格晚于 after 的下一次时间。"""
    h, mi = hm
    d = after.date()
    for _ in range(400):
        cand = dt.datetime(d.year, d.month, d.day, h, mi)
        t = rule.get("type")
        ok = (t == "daily" or (t == "workday" and d.weekday() < 5)
              or (t == "weekly" and d.weekday() == int(rule.get("day", 0)) % 7)
              or (t == "monthly" and d.day == min(int(rule.get("day", 1)), calendar.monthrange(d.year, d.month)[1]))
              or (t == "monthend" and d.day == calendar.monthrange(d.year, d.month)[1]))
        if ok and cand > after:
            return cand
        d += dt.timedelta(days=1)
    return None


# ---------------- 宽松的日期识别（自己写的待办，不一定带「前」「截止」） ----------------
def _loose_date(text, ref):
    """返回 (datetime, 原文片段) 或 (None, None)。"""
    today = ref.date()
    pats = []
    m = re.search(r"(今天|今日|今晚|明天|明日|明早|后天|大后天)" + TIME_RE, text)
    if m:
        add = {"今天": 0, "今日": 0, "今晚": 0, "明天": 1, "明日": 1, "明早": 1, "后天": 2, "大后天": 3}[m.group(1)]
        frag = m.group(0) + ("晚上" if m.group(1) == "今晚" else "") + ("早上" if m.group(1) == "明早" else "")
        pats.append((_at(today + dt.timedelta(days=add), frag), m.group(0)))
    m = re.search(r"(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*(天|个工作日|周|个星期)(?:后|之后|以后|内)", text)
    if m:
        n = _n(m.group(1))
        if m.group(2) in ("周", "个星期"):
            d = today + dt.timedelta(days=7 * n)
        elif m.group(2) == "个工作日":
            d, left = today, n
            while left:
                d += dt.timedelta(days=1)
                left -= d.weekday() < 5
        else:
            d = today + dt.timedelta(days=n)
        pats.append((_at(d, ""), m.group(0)))
    m = re.search(r"(本|这|这个|下下个?|下个?)?\s*(?:周|星期|礼拜)([一二三四五六日天1-7])" + TIME_RE, text)
    if m and not re.search(r"每\s*(?:个)?$", text[:m.start()]):
        wd = WD[m.group(2)]
        if m.group(1):
            base = today - dt.timedelta(days=today.weekday())
            d = base + dt.timedelta(days=7 * (2 if m.group(1).startswith("下下") else 1 if m.group(1).startswith("下") else 0) + wd)
        else:
            d = today + dt.timedelta(days=(wd - today.weekday()) % 7)
        pats.append((_at(d, m.group(0)), m.group(0)))
    m = re.search(r"(?:(20\d{2})\s*[年\-/.]\s*)?(\d{1,2})\s*[月/.]\s*(\d{1,2})\s*[日号]?" + TIME_RE, text)
    if m and not re.search(r"每\s*(?:个)?$", text[:m.start()]):
        try:
            y = int(m.group(1)) if m.group(1) else today.year
            d = dt.date(y, int(m.group(2)), int(m.group(3)))
            if not m.group(1) and d < today - dt.timedelta(days=60):
                d = dt.date(y + 1, d.month, d.day)
            pats.append((_at(d, m.group(0)[m.group(0).find(m.group(3)) + len(m.group(3)):]), m.group(0)))
        except ValueError:
            pass
    else:
        m = re.search(r"(?<![月\d每])(\d{1,2})\s*[号日]" + TIME_RE, text)
        if m and 1 <= int(m.group(1)) <= 31:
            dd, y, mo = int(m.group(1)), today.year, today.month
            if dd < today.day:
                mo += 1
                if mo > 12:
                    y, mo = y + 1, 1
            try:
                pats.append((_at(dt.date(y, mo, dd), m.group(0)), m.group(0)))
            except ValueError:
                pass
    m = re.search(r"(本月底|月底|月末|这个月底)", text)
    if m and "每" not in text[max(0, m.start() - 2):m.start()]:
        pats.append((dt.datetime(today.year, today.month, calendar.monthrange(today.year, today.month)[1], 18, 0), m.group(0)))
    m = re.search(r"(本周内|这周内|本周之内|这周)(?![一二三四五六日天])", text)
    if m:
        d = today - dt.timedelta(days=today.weekday()) + dt.timedelta(days=4)
        pats.append((dt.datetime(d.year, d.month, d.day, 18, 0), m.group(0)))
    if not pats:
        return None, None
    return min(pats, key=lambda p: p[0])


def _tags_people(text, cfg):
    tags, people = [], []
    for p in cfg.get("groups", []):
        names = [p["name"]] + list(p.get("aliases") or [])
        if any(len(n) >= 2 and n in text for n in names):
            tags.append(p["name"])
    for c in cfg.get("directory") or []:
        n = (c.get("name") or "").strip()
        if len(n) >= 2 and n in text and n not in people:
            people.append(n)
    return tags, people


def _clean_title(text, frags):
    t = text
    for f in frags:
        if f:
            t = re.sub(re.escape(f) + r"\s*(?:之前|以前|前|截止|为止)?", " ", t, count=1)
    for _ in range(3):
        t = re.sub(r"^\s*(?:请)?(?:提醒我|提醒一下|记得|帮我记一下|记一下|待办[:：]?|todo[:：]?)\s*", "", t, flags=re.I)
        t = re.sub(r"^\s*(?:之前|以前|前|截止|为止|要|需要)\s*", "", t)
    t = re.sub(r"[!！]+|（?紧急）?|【紧急】|\(紧急\)", " ", t)
    t = re.sub(r"\s*(?:要|需要|得)?\s*$", "", t)
    t = re.sub(r"\s+", " ", t).strip(" ，,。；;:：、")
    t = re.sub(r"(?<=[一-龥])\s+(?=[一-龥])", "", t)
    return t or text.strip()


def parse(text, cfg=None, ref=None):
    """一句话 → 待办字段（只用规则，很快）。"""
    cfg = cfg or engine.load_config()
    ref = ref or dt.datetime.now().replace(second=0, microsecond=0)
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        raise ValueError("请写一下要做什么")
    frags = []
    rule, rfrag = _parse_repeat(raw)
    if rule:
        frags.append(rfrag)
        hm = _hm(rfrag)
        rule["time"] = f"{hm[0]:02d}:{hm[1]:02d}"
        when = next_occurrence(rule, ref - dt.timedelta(minutes=1), hm)
        dl_text = rfrag.strip()
    else:
        when, dl_text = _loose_date(raw, ref)
        if not when:
            when, dl_text = find_deadline(raw, ref)
        # 周五晚上写「周五前」：说的是下周五，不是今天已经过去的时间
        if when and when < ref and dl_text and re.search(r"(?<![本这])(?:周|星期|礼拜)[一二三四五六日天1-7]", dl_text):
            when += dt.timedelta(days=7)
        if dl_text:
            frags.append(dl_text)
    pri = 1 if re.search(r"紧急|重要|加急|尽快|马上|立刻|[!！]{1,}|急", raw) else 2
    tags, people = _tags_people(raw, cfg)
    return {"title": _clean_title(raw, frags)[:80], "deadline": when.isoformat() if when else None,
            "deadline_text": (dl_text or "").strip(), "priority": pri, "tags": tags, "people": people,
            "repeat": rule, "detail": ""}


EXTRACT_PROMPT = """下面是{name}粘贴进来的一段文字（可能是聊天记录、会议纪要、自己的笔记）。现在是 {now}。
请找出其中**需要{name}本人去做或跟进**的事情，每件事一条，最多 10 条：
- 明确写了是{name}做的 → 要；
- 没写是谁做的、像是自己的笔记或安排 → 默认是{name}的，要；
- 明确写了由别人负责、和{name}无关的 → 不要；
- 别人答应要给{name}东西、回复{name}的（如「张三明天把表发过来」）→ 记成一条「跟进：…」，截止时间用对方答应的时间；
- 只是通知、背景信息 → 不要。

要求：
- title：动词开头的一句话，具体到对象，例如「催张三交下季度预算表」，不超过 30 个字
- deadline：能推出具体时间就写 "YYYY-MM-DDTHH:MM"，没说几点用 18:00；推不出就写 null
- deadline_text：原文里关于时间的说法，没有就写 ""
- priority：明确说紧急 / 重要的写 1，其他写 2
- detail：一句补充（背景、要交给谁、注意什么），没有就写 ""
- repeat：如果是周期性的事，写原文的说法（如「每周一」「每月5号」「每个工作日」），否则写 ""
- source：这件事在原文里对应的那句话（原样摘录，不超过 40 字）

只输出 JSON：{{"items":[{{"title":"","deadline":null,"deadline_text":"","priority":2,"detail":"","repeat":"","source":""}}]}}

原文：
<<<
{text}
>>>"""


def extract(text, cfg=None):
    """从一大段文字里拆出几件待办。返回 {items, engine}。"""
    cfg = cfg or engine.load_config()
    text = (text or "").strip()
    if not text:
        raise ValueError("请先粘贴内容")
    ai = engine.ai_conf(cfg)
    now = dt.datetime.now().replace(second=0, microsecond=0)
    if llm.ready(ai):
        try:
            got = llm.ask_json(ai, EXTRACT_PROMPT.format(name=engine.whoami(cfg), text=text[:6000],
                                                         now=f"{now:%Y-%m-%d %H:%M} 周{'一二三四五六日'[now.weekday()]}"),
                               max_tokens=1500)
            items = []
            for x in (got.get("items") or [])[:10]:
                title = str(x.get("title") or "").strip()[:80]
                if not title:
                    continue
                dl = ai_time(x.get("deadline"), x.get("deadline_text"))
                dl = dl and dl.isoformat()
                tags, people = _tags_people(title + " " + str(x.get("detail") or ""), cfg)
                rule, _ = _parse_repeat(str(x.get("repeat") or ""))
                if rule:
                    hm = (dt.datetime.fromisoformat(dl).hour, dt.datetime.fromisoformat(dl).minute) if dl else (18, 0)
                    rule["time"] = f"{hm[0]:02d}:{hm[1]:02d}"
                    nxt = next_occurrence(rule, now - dt.timedelta(minutes=1), hm)
                    dl = nxt.isoformat() if nxt else dl
                items.append({"title": title, "deadline": dl, "deadline_text": str(x.get("deadline_text") or "")[:40],
                              "priority": 1 if x.get("priority") == 1 else 2, "detail": str(x.get("detail") or "")[:300],
                              "source": str(x.get("source") or "")[:80], "tags": tags, "people": people,
                              "repeat": rule})
            return {"items": items, "engine": "ai"}
        except Exception as e:
            engine.log(f"AI 提取待办失败，改用规则：{e}")
    # 规则：按行 / 分号拆，留下像「要做的事」的句子
    parts = [p.strip(" -*·•\t0123456789.、)）") for p in re.split(r"[\n；;]+", text)]
    verbs = r"(要|需要|请|记得|提醒|催|交|报|提交|发|回复|反馈|确认|整理|核对|准备|安排|联系|跟进|落实|完成|处理|对接|上报|汇总|更新|下单|报备|预约|约)"
    items = []
    for p in parts:
        p = re.sub(r"^[^：:]{1,10}[：:]\s*", "", p) if re.match(r"^[^：:]{1,10}[：:]", p) else p
        if 4 <= len(p) <= 120 and re.search(verbs, p):
            it = parse(p, cfg, now)
            it["source"] = p[:80]
            items.append(it)
        if len(items) >= 10:
            break
    return {"items": items, "engine": "rules"}


# ---------------- 增删改 ----------------
def _clean_fields(f, cfg):
    out = {}
    if "title" in f:
        out["title"] = str(f.get("title") or "").strip()[:120]
        if not out["title"]:
            raise ValueError("标题不能为空")
    if "detail" in f:
        out["detail"] = str(f.get("detail") or "")[:2000]
    if "deadline" in f:
        dl = f.get("deadline")
        if dl:
            dl = str(dl)
            if len(dl) == 10:
                dl += "T18:00"
            out["deadline"] = dt.datetime.fromisoformat(dl[:16]).isoformat()
        else:
            out["deadline"] = None
    if "deadline_text" in f:
        out["deadline_text"] = str(f.get("deadline_text") or "")[:60]
    if "priority" in f:
        out["priority"] = 1 if int(f.get("priority") or 2) == 1 else 2
    if "star" in f:
        out["star"] = bool(f.get("star"))      # 你自己标的重点：排最前，AI 重新整理也不动它
    if "tags" in f:
        out["tags"] = [str(x)[:20] for x in (f.get("tags") or []) if str(x).strip()][:8]
    if "people" in f:
        out["people"] = [str(x)[:20] for x in (f.get("people") or []) if str(x).strip()][:8]
    if "repeat" in f:
        r = f.get("repeat") or None
        if r and r.get("type") in REPEAT_LABEL:
            rr = {"type": r["type"]}
            if r["type"] == "weekly":
                rr["day"] = int(r.get("day", 0)) % 7
            if r["type"] == "monthly":
                rr["day"] = max(1, min(31, int(r.get("day", 1))))
            if re.match(r"^\d{1,2}:\d{2}$", str(r.get("time") or "")):
                rr["time"] = r["time"]
            out["repeat"] = rr
        else:
            out["repeat"] = None
    if "msg_ids" in f:
        out["msg_ids"] = [str(m) for m in (f.get("msg_ids") or []) if str(m).isdigit()][:10]
    return out


def add(fields, ref=None):
    """新建一条手动待办，返回它。"""
    cfg = engine.load_config()
    f = _clean_fields(dict({"title": "", "detail": "", "deadline": None, "priority": 2, "tags": [], "people": [],
                            "repeat": None, "msg_ids": []}, **fields), cfg)
    rule = f.get("repeat")
    if rule and not f.get("deadline"):
        hm = tuple(int(x) for x in (rule.get("time") or "18:00").split(":"))
        nxt = next_occurrence(rule, dt.datetime.now() - dt.timedelta(minutes=1), hm)
        f["deadline"] = nxt.isoformat() if nxt else None
    n = engine.now().isoformat()
    tid = uuid.uuid4().hex[:10]
    td = {"id": tid, "key": "manual|" + tid, "kind": "todo", "manual": True, "status": "open", "suspect_reason": "",
          "created": n, "updated": n, "first_time": n, "last_time": n, "sender_name": "", "subject": "", "sender": "",
          "conversation": "", "event_id": None, "done_at": None, "deadline_text": "", **f}
    if fields.get("source"):
        td["source"] = str(fields["source"])[:200]
    if fields.get("promise"):
        td["promise"] = fields["promise"]                     # 你在发出的邮件里答应的，见 promises
    if fields.get("meeting"):
        td["meeting"] = str(fields["meeting"])[:40]
    if fields.get("series"):
        td["series"] = str(fields["series"])[:20]
    elif rule:
        td["series"] = tid
    with engine._lock:
        st = engine.load_state()
        st["todos"][tid] = td
        for mid in td["msg_ids"]:
            rec = st["messages"].get(mid)
            if rec and not rec.get("todo_id"):
                rec["todo_id"] = tid
        if td.get("meeting"):
            mr = st.setdefault("meetings", {}).setdefault(td["meeting"], {})
            mr["todo_ids"] = list(dict.fromkeys((mr.get("todo_ids") or []) + [tid]))
        engine.save_state(st)
    _calendar(td, cfg)
    return td


def make_event(td, cfg):
    """给一条待办建日历事项，返回事项编号。自动同步和手动「加入日历」都走这里。"""
    from . import mail
    start = dt.datetime.fromisoformat(td["deadline"]) - dt.timedelta(minutes=30)
    notes = "自己添加的待办\n" + (td.get("detail") or "") if td.get("manual") else \
        f"来自邮件：{td.get('subject', '')}\n发件人：{td.get('sender_name', '')}\n{td.get('deadline_text') or ''}\n{td.get('detail') or ''}"
    return str(mail.create_event(cfg["calendar_id"], "[待办] " + td["title"], start, 30, notes, cfg.get("reminder_minutes", 1440)))


_adding = set()


def to_calendar(todo_id):
    """你在单条待办上点了「加入日历」。不看自动同步开没开；加进去以后，改时间、点完成一样会跟着更新。"""
    cfg = engine.load_config()
    with engine._lock:
        td = engine.load_state()["todos"].get(todo_id)
        if not td:
            raise ValueError("找不到这条待办")
        if td.get("event_id"):
            return dict(td)
        if td["status"] == "done":
            raise ValueError("这条待办已经完成了")
        if not td.get("deadline"):
            raise ValueError("请先设一个截止时间，再加入日历")
        if td["deadline"] < engine.now().isoformat():
            raise ValueError("截止时间已经过了，请先改时间，再加入日历")
        if not cfg.get("calendar_id"):
            raise ValueError("还没有连上日历，请到「设置」里重新选一下邮箱")
        if todo_id in _adding:                     # 连点两下，不建两条
            raise ValueError("正在加入日历，请稍等")
        _adding.add(todo_id)
    try:
        eid = make_event(td, cfg)
        with engine._lock:
            st = engine.load_state()
            now = st["todos"].get(todo_id)
            if now:
                now["event_id"] = eid
                engine.save_state(st)
    finally:
        _adding.discard(todo_id)
    if now and (now["deadline"], now["title"], now["status"]) != (td["deadline"], td["title"], td["status"]):      # 写日历的几秒里你又改了
        _calendar_follow(now, cfg, now["deadline"] != td["deadline"])
    return dict(now or td, event_id=eid)


def _calendar(td, cfg):
    """和邮件待办一样：开了日历同步、有截止时间的写进 Outlook 日历。"""
    if not (cfg.get("calendar_sync") and cfg.get("calendar_id") and td.get("deadline")):
        return
    if td["deadline"] < engine.now().isoformat():
        return
    try:
        eid = make_event(td, cfg)
        with engine._lock:
            st = engine.load_state()
            if td["id"] in st["todos"]:
                st["todos"][td["id"]]["event_id"] = eid
                engine.save_state(st)
    except Exception as e:
        engine.log(f"手动待办写日历失败：{e}")


def update(todo_id, fields):
    """改一条待办。手动待办什么都能改；邮件待办只改标题、截止、备注、优先级、标签。"""
    cfg = engine.load_config()
    with engine._lock:
        st = engine.load_state()
        td = st["todos"].get(todo_id)
        if not td:
            raise ValueError("找不到这条待办")
        allow = None if td.get("manual") else {"title", "deadline", "detail", "priority", "tags", "people", "star"}
        f = _clean_fields({k: v for k, v in fields.items() if allow is None or k in allow}, cfg)
        moved = "deadline" in f and f["deadline"] != td.get("deadline")
        if moved:
            td["deadline_mine"] = not td.get("manual")   # 邮件待办的时间由你改过：以后来信不再自动改它
            td["snooze_until"] = None                    # 改了截止时间，原来的推迟就不算了
            td["deadline_text"] = f.get("deadline_text", "") if td.get("manual") else td.get("deadline_text", "")
        if f.get("repeat") and not td.get("series"):
            td["series"] = td["id"]
        td.update(f)
        td["updated"] = engine.now().isoformat()
        engine.save_state(st)
        td = dict(td)
    if moved or "title" in f:
        _calendar_follow(td, cfg, moved)
    return td


def _calendar_follow(td, cfg, moved):
    """改了截止时间或标题后，让日历事项跟着变：已有事项就挪时间 / 改标题，没有的（手动待办）按新截止时间补建。"""
    from . import mail
    eid = td.get("event_id")
    if not eid:
        if moved and td.get("manual"):
            _calendar(td, cfg)
        return
    try:
        if moved and td.get("deadline"):
            mail.set_event_time(eid, dt.datetime.fromisoformat(td["deadline"]) - dt.timedelta(minutes=30), 30)
        mail.set_event_subject(eid, ("[已完成] " if td.get("status") == "done" else "[待办] ") + td["title"])
    except Exception as e:
        engine.log(f"同步日历事项失败：{e}")


def delete(todo_id):
    """只能删手动待办（邮件待办请用「完成」或「不需要处理」）。"""
    with engine._lock:
        st = engine.load_state()
        td = st["todos"].get(todo_id)
        if not td:
            return False
        if not td.get("manual"):
            raise ValueError("邮件里来的待办不能删除，可以标记完成")
        for mid in td.get("msg_ids") or []:
            rec = st["messages"].get(mid)
            if rec and rec.get("todo_id") == todo_id:
                rec["todo_id"] = None
        del st["todos"][todo_id]
        engine.save_state(st)
    if td.get("event_id"):                       # 系统不删除 Outlook 里的东西：日历标题改成「已删除」，你可以自己删掉
        try:
            from . import mail
            mail.set_event_subject(td["event_id"], "[已删除] " + td["title"])
        except Exception as e:
            engine.log(f"更新日历标题失败：{e}")
    return True


def on_done(td):
    """重复待办完成后，生成下一次（同一个系列只保留一条未完成的）。返回新待办或 None。"""
    rule = td.get("repeat")
    if not (td.get("manual") and rule):
        return None
    series = td.get("series") or td["id"]
    st = engine.load_state()
    if any(t.get("series") == series and t["status"] == "open" and t["id"] != td["id"] for t in st["todos"].values()):
        return None
    hm = tuple(int(x) for x in (rule.get("time") or "18:00").split(":"))
    base = max(dt.datetime.fromisoformat(td["deadline"]) if td.get("deadline") else dt.datetime.now(), dt.datetime.now())
    nxt = next_occurrence(rule, base, hm)
    if not nxt:
        return None
    return add({"title": td["title"], "detail": td.get("detail", ""), "deadline": nxt.isoformat(),
                "priority": td.get("priority", 2), "tags": td.get("tags") or [], "people": td.get("people") or [],
                "repeat": rule, "series": series, "meeting": td.get("meeting")})
