"""顶部搜索框的查找：待办（含已完成）、邮件（含资料库里的旧邮件和你发出的）、联系人、资料、日程，一次查完。

只查本机已经有的数据，不读 Outlook，所以边打字边出结果也不会占用邮箱。
怎么算找到：
- 可以写几个词，不分先后（李工 报价）；口语里的「帮我找一下……的邮件」这类字会自动去掉；
- 差一两个字也算（激活提升目 → 激活提升目标达成），但排在一字不差的后面；
- 每个词都要对得上；一条都没有时，才放宽到对上大半的，并标明「相近的」。
"""
import datetime as dt
import re

from . import engine
from .analyzer import clean_subject

FILLER = re.compile(r"^(?:请|麻烦)?(?:帮我|给我|我想|我要)?(?:找一?下|找找|找到|找出|搜一?下|搜索|查一?下|查找|看一?下|搜|找|查)(?!到|不)"
                    r"|(?:的|那)?(?:那封|那个|那份|这封|相关的?|有关的?)?(?:邮件|来信|待办|会议|附件)(?:在哪里?|呢|吗)?[？?]?$|在哪里?[？?]?$")
SPLIT = re.compile(r"[\s，。、；;,!！?？（）()\"'“”‘’《》【】\[\]：:|/]+")
INNER = re.compile(r"(?:关于|有关|发来的?|发给|发的|转发的?|回复的?|上周|本周|这周|昨天|前天|的)")
WORD = re.compile(r"[a-z0-9][a-z0-9._@+-]*|[^\x00-\x7f]+")
LIMIT = {"todo": 6, "mail": 30, "person": 6, "file": 10, "event": 5}
ENOUGH = 0.6                                         # 差几个字的，至少要对上这么多


def terms(q):
    """一句话拆成要找的词。去掉口语字以后什么都不剩，就用原话。"""
    q = re.sub(r"\s+", " ", str(q or "")).strip().lower()[:80]
    cut = FILLER.sub("", FILLER.sub("", q)).strip() or q
    cut = re.sub(r"(?<=[a-z]{2})(?=[一-鿿]{2})|(?<=[一-鿿]{2})(?=[a-z]{2})", " ", cut)         # CRM审批 → CRM、审批
    out = []
    for w in SPLIT.split(cut):
        for p in ([w] if len(w) < 5 else [x for x in INNER.split(w) if x] or [w]):
            if p and p not in out:
                out.append(p)
    long = [w for w in out if len(w) > 1]
    return (long or [w for w in out if w not in "的了是在和与给我有"])[:6]


def _pairs(t):
    """中文按两个字一组拆开比；英文和数字整个比，免得 2026 和 2025 算成差不多。"""
    out = []
    for w in WORD.findall(t):
        out += [w] if w[0].isascii() or len(w) < 2 else [w[i:i + 2] for i in range(len(w) - 1)]
    return out


class _Query:
    def __init__(self, q):
        self.terms = terms(q)
        self.pairs = {t: _pairs(t) for t in self.terms}

    def one(self, t, text):
        """一个词在这段字里对上了多少：1 是一字不差。"""
        if t in text:
            return 1.0
        ps = self.pairs[t]
        if len(ps) < 3:                                # 太短的词差一个字就是另一个词了
            return 0.0
        r = sum(p in text for p in ps) / len(ps)
        return r * 0.8 if r >= ENOUGH else 0.0

    def cards(self, c, where=(), args=(), cols="*", order=""):
        """资料库里可能对得上的卡片。先把一张卡片的字连在一起粗筛一遍，明显没有的不取出来，几万封也不慢；只会多、不会少，准不准由 score 再算。"""
        tests, names = [(t, self.pairs[t] if len(self.pairs[t]) >= 3 else []) for t in self.terms], {}
        tests = [(t, ps, sum(k < len(ps) * ENOUGH for k in range(len(ps)))) for t, ps in tests]      # 最后一个：至少要对上几组

        def maybe(text, name):
            if "\\" in text:                                             # 附件名里有转义过的字，留给后面细看
                return 1
            if name not in names:
                names[name] = engine.cn_name(name or "").lower()
            text = f"{text.lower()} {names[name]}"
            for t, ps, need in tests:
                if t in text:
                    return 1
                spare = len(ps) - need                                 # 还能差几组，差多了就不用往下看
                for p in ps:
                    if p not in text:
                        spare -= 1
                        if spare < 0:
                            break
                else:
                    if ps:
                        return 1
            return 0
        c.create_function("maybe", 2, maybe)
        full = "||' '||".join(f"ifnull({k},'')" for k in ("subject", "sender", "sender_name", "recipients", "topics", "attachments", "digest", "summary", "facts", "body"))
        cond = " AND ".join([*where, f"maybe({full}, sender_name)"])
        return c.execute(f"SELECT {cols} FROM cards WHERE {cond} {order}", list(args)).fetchall()

    def score(self, fields):
        """fields：[(文字, 分量)]。返回 (分数, 有几个词对上了)。"""
        total, hit = 0.0, 0
        fields = [((x or "").lower(), w) for x, w in fields]
        for t in self.terms:
            best = max((self.one(t, x) * w for x, w in fields if x), default=0.0)
            hit += best > 0
            total += best
        return total / max(1, len(self.terms)), hit


def _excerpt(q, text, room=46):
    """正文里对上的那一小段，标题里看不出为什么找到时给你看。"""
    text = re.sub(r"\s+", " ", text or "").strip()
    low = text.lower()
    at = next((low.find(t) for t in q.terms if t in low), -1)
    if at < 0:
        at = next((low.find(p) for t in q.terms for p in q.pairs[t] if p in low), 0)
    a = max(0, at - 10)
    return ("…" if a else "") + text[a:a + room] + ("…" if len(text) > a + room else "")


def _fresh(t, now, days):
    """越新分越高，最多加 0.6。"""
    try:
        return max(0.0, 0.6 * (1 - (now - dt.datetime.fromisoformat(str(t)[:19])).days / days))
    except ValueError:
        return 0.0


def _todos(q, st, now):
    for t in st.get("todos", {}).values():
        if t.get("merged_into") or t.get("status") not in ("open", "done"):
            continue
        s, n = q.score([(t.get("title"), 3), (t.get("subject"), 2), (" ".join([t.get("sender_name") or ""] + [str(p) for p in t.get("people") or []]), 2),
                        (" ".join(str(x) for x in t.get("tags") or []), 1.5), (t.get("detail"), 1)])
        if n:
            done = t["status"] == "done"
            yield s + (0 if done else 1) + _fresh(t.get("last_time") or t.get("created"), now, 60), n, {
                "k": "todo", "id": t["id"], "title": t["title"], "done": done, "due": t.get("deadline") or "", "time": t.get("done_at") or t.get("last_time") or "",
                "who": engine.cn_name(t.get("sender_name") or "")}


def _mails(q, st, now):
    from . import library
    live = {str(k): m for k, m in st.get("messages", {}).items()}
    best = {}

    def put(s, n, x, subject):
        k = clean_subject(subject).lower() or x["id"]                 # 同一件事来回好几封，只列最合适的一封
        x["n"] = 1
        o = best.get(k)
        if o:
            x["n"] = o[2]["n"] + 1
            if (o[1], o[0]) >= (n, s):
                o[2]["n"] = x["n"]
                return
        best[k] = (s, n, x)

    def look(i, time, subject, who, extra, gist, body, sent, low):
        s, n = q.score([(subject, 3), (who, 2.5), (extra, 2), (gist, 1.5), (body, 1)])
        if n:
            head = f"{subject} {who}".lower()
            put(s + _fresh(time, now, 180) - (1 if low else 0), n, {
                "k": "mail", "id": i, "title": subject or "（无主题）", "who": who.split(" ")[0], "time": time, "sent": sent, "live": i in live,
                "why": "" if all(q.one(t, head) for t in q.terms) else next((_excerpt(q, x) for x in (extra, gist, body) if any(q.one(t, (x or "").lower()) for t in q.terms if not q.one(t, head))), "")}, subject)
    seen = set()
    try:
        with library.opened() as c:
            rows = q.cards(c, cols="id,time,subject,sender,sender_name,recipients,category,summary,digest,topics,attachments,body")
            seen = {str(r[0]) for r in c.execute("SELECT id FROM cards")}
    except Exception as e:
        engine.log(f"搜索时读不了资料库：{e}")
        rows = []
    for r in rows:
        sent = r["category"] == "sent"
        who = (r["recipients"] or "") if sent else f"{engine.cn_name(r['sender_name'] or '')} {r['sender_name'] or ''} {r['sender'] or ''}"
        look(str(r["id"]), r["time"], r["subject"] or "", who, " ".join([r["topics"] or "", _names(r["attachments"])]),
             f"{r['digest'] or ''} {r['summary'] or ''}", r["body"], sent, r["category"] == "low")
    for i, m in live.items():                                         # 刚收到、资料库还没收的
        if i not in seen:
            look(i, m["time"], m.get("subject") or "", f"{engine.cn_name(m.get('sender_name') or '')} {m.get('sender_name') or ''} {m.get('sender') or ''}",
                 " ".join(a.get("name", "") if isinstance(a, dict) else str(a) for a in m.get("attachments") or []), m.get("summary"), m.get("snippet"), False, m.get("category") == "low")
    return best.values()


def _names(s):
    import json
    try:
        return " ".join(str(x) for x in json.loads(s))
    except ValueError:
        return ""


def _people(q, cfg):
    for c in cfg.get("directory") or []:
        s, n = q.score([(c.get("name"), 3), (c.get("email"), 2), (" ".join(c.get("groups") or []), 1.5), (c.get("title"), 1.5)])
        if n:
            yield s, n, {"k": "person", "id": c.get("email") or "", "title": c.get("name") or c.get("email") or "", "who": " · ".join([x for x in ["、".join(c.get("groups") or []), c.get("title") or ""] if x]), "email": c.get("email") or ""}


def _files(q, now):
    from . import kb
    for x in kb.items():
        s, n = q.score([(x["name"], 3), (x.get("subject"), 1.5), (x.get("who"), 2), (x.get("snippet"), 1)])
        if n:
            yield s + _fresh(x.get("time"), now, 180), n, {"k": "file", "id": x["id"], "title": x["name"], "who": x.get("who") or "", "time": x.get("time") or "", "type": x.get("type") or ""}


def _events(q, now):
    from . import agenda
    seen = set()
    for hit in list(agenda._cache):                                   # 只看已经读到的，不为搜索去读日历
        for m in hit["data"]:
            if m["key"] in seen:
                continue
            seen.add(m["key"])
            s, n = q.score([(m.get("subject"), 3), (" ".join(str(a.get("name", "") if isinstance(a, dict) else a) for a in m.get("attendees") or []), 1.5), (m.get("location"), 1)])
            if n:
                yield s + (0.6 if m["start"] >= now.isoformat() else 0), n, {"k": "event", "id": m["key"], "title": m.get("subject") or "会议", "time": m["start"]}


def find(text):
    """返回 {"terms", "loose", "groups": [{"k", "items", "total"}]}。最对得上的那一类排在最前面。"""
    q, now = _Query(text), dt.datetime.now()
    if not q.terms:
        return {"terms": [], "loose": False, "groups": []}
    cfg, st = engine.load_config(), engine.load_state()
    got = {}
    for k, fn in (("todo", lambda: _todos(q, st, now)), ("mail", lambda: _mails(q, st, now)), ("person", lambda: _people(q, cfg)),
                  ("file", lambda: _files(q, now)), ("event", lambda: _events(q, now))):
        try:
            got[k] = list(fn())
        except Exception as e:                                        # 一类出错，别的照常
            engine.log(f"搜索{k}出错：{type(e).__name__} {e}")
            got[k] = []
    need = len(q.terms)
    loose = not any(n == need for v in got.values() for _, n, _ in v)
    if loose:
        need = max(1, (need + 1) // 2)
    out = []
    for k, v in got.items():
        v = sorted([x for x in v if x[1] >= need], key=lambda x: (x[1], x[0], str(x[2].get("time") or "")), reverse=True)
        if v:
            out.append((v[0][1], v[0][0], {"k": k, "items": [x[2] for x in v[:LIMIT[k]]], "total": len(v)}))
    out.sort(key=lambda x: x[:2], reverse=True)
    pairs = sorted({p for t in q.terms if len(q.pairs[t]) >= 3 for p in q.pairs[t]})
    return {"terms": q.terms, "pairs": pairs, "loose": loose, "groups": [x[2] for x in out]}
