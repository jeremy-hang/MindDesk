"""以前是怎么处理的：把收到的邮件和你后来的转发、拆分、回复对上，给 AI 当例子，也能直接搜出来看。

一件事 = 收到的那封 + 你为它发出去的几封（out 是发出的编号，src 是来信的编号）。选哪一封都一样，另一头会自动带上。
三个来源：在 MindDesk 里做过的（邮件记录里的 actions）；在邮箱里自己转发、回复的（资料库里「你发出的」，按主题对回原邮件）；
你自己发出的每一封（mine：写了什么、发给了谁）。只读，不改任何东西。
"""
import datetime as dt
import json
import re
import threading
import time

from . import engine, signs
from .analyzer import clean_subject

DAYS = 400
MOST = 12                                      # 一次最多照着几封学
_cache = {"at": 0.0, "all": [], "mine": []}
_lock = threading.Lock()
_FW = re.compile(r"^\s*(转发|转|fwd?|fw)\s*[:：]", re.I)
_RE = re.compile(r"^\s*(回复|答复|回覆|re)\s*[:：]", re.I)


def _key(s):
    return re.sub(r"\s+", "", clean_subject(s or "")).lower()


def _core(s):
    """认是不是同一件事：主题去掉回复 / 转发和末尾括号（「预算表（华东）」和「预算表」）。"""
    return re.sub(r"[（(][^）)]{1,12}[)）]$", "", _key(s))


def _acts(m, names):
    """在 MindDesk 里做过的，写成一句话。拆分的几份合成一条。"""
    acts = [a for a in m.get("actions") or [] if a.get("state") not in engine.DROPPED]
    nm = lambda es: "、".join(names.get(str(e).lower(), str(e)) for e in es or [])
    out, relay = [], [a for a in acts if a.get("type") == "relay"]
    if relay:
        out.append(f"拆分给 {len(relay)} 份：" + "；".join(f"{'、'.join(a.get('groups') or [])} → {nm(a.get('to'))}" + (f"，抄送 {nm(a.get('cc'))}" if a.get("cc") else "") for a in relay[:8]) + ("；……" if len(relay) > 8 else ""))
    for a in acts:
        v = {"forward": "转发给", "reply": "回复", "reply_all": "回复全部"}.get(a.get("type"))
        if v:
            out.append(f"{v} {nm(a.get('to'))}" + (f"，抄送 {nm(a.get('cc'))}" if a.get("cc") else ""))
    return list(dict.fromkeys(out))[:4]


def _sent(names):
    """你发出的邮件：({原主题: [(时间, 转发或回复, 收件人)]}, [每一封])。"""
    from . import library
    cut = (dt.datetime.now() - dt.timedelta(days=DAYS)).isoformat()
    c = library._conn()
    try:
        rows = c.execute("SELECT id, time, subject, recipients, summary, digest FROM cards WHERE category = 'sent' AND time >= ? ORDER BY time DESC LIMIT 3000", (cut,)).fetchall()
    finally:
        c.close()
    at = {}                                              # 收录时还不在联系人里的，只记了邮箱 @ 前面那段：现在认得就换成名字
    for e, n in names.items():
        at.setdefault(e.split("@")[0].lower(), set()).add(n)
    nice = lambda t: "、".join(next(iter(at[x.lower()])) if len(at.get(x.lower()) or ()) == 1 else x for x in t.split("、"))
    out, mine = {}, []
    for i, t, s, to, summary, digest in rows:
        v = "转发给" if _FW.match(s or "") else "回复" if _RE.match(s or "") else ""
        to = nice(to or "")
        if to and _key(s):
            for k in {_key(s), _core(s)} - {""}:
                out.setdefault(k, []).append((t, v or "发给", to, str(i)))
        if to:
            mine.append({"id": str(i), "time": t, "subject": s or "（无主题）", "sender": "我", "email": "", "gist": (digest or summary or "")[:120], "did": [f"{v or '发给'} {to}"], "mine": True})
    return out, mine


def _later(sent, subject, t):
    """这封收到之后 30 天里，你对同一主题做的转发、回复，还有另写一封发出去的：([一句话], [发出的编号])。"""
    try:
        end = (dt.datetime.fromisoformat(t[:19]) + dt.timedelta(days=30)).isoformat()
    except ValueError:
        return [], []
    hit = {x[3]: x for k in {_key(subject), _core(subject)} - {""} for x in sent.get(k, []) if t[:19] <= x[0][:19] <= end}
    hit = sorted(hit.values())
    return list(dict.fromkeys(f"{v} {to}" for _, v, to, _ in hit))[:4], [i for *_, i in hit][:20]


def handled(fresh=False):
    """所有处理过的邮件，新的在前：[{id, time, subject, sender, email, gist, did: [一句话]}]。"""
    with _lock:
        if not fresh and time.time() - _cache["at"] < 300:
            return _cache["all"]
        from . import autorules, library
        names, sent, mine, out, seen = autorules._names(), {}, [], [], set()
        try:
            sent, mine = _sent(names)
        except Exception as e:
            engine.log(f"读以前发出的邮件失败：{e}")
        for m in engine.load_state()["messages"].values():
            later, ids = _later(sent, m["subject"], m["time"])
            did = _acts(m, names) or later
            seen.add(str(m["id"]))
            if did:
                out.append({"id": str(m["id"]), "time": m["time"], "subject": m["subject"], "sender": engine.cn_name(m.get("sender_name") or "") or m.get("sender") or "",
                            "email": (m.get("sender") or "").lower(), "gist": (m.get("summary") or m.get("snippet") or "")[:120], "did": did, "out": ids})
        if sent:                                             # 看板里已经清掉的旧邮件，从资料库里对
            c = library._conn()
            try:
                cut = (dt.datetime.now() - dt.timedelta(days=DAYS)).isoformat()
                for r in c.execute("SELECT id, time, subject, sender, sender_name, summary, digest FROM cards WHERE category != 'sent' AND time >= ?", (cut,)):
                    if str(r["id"]) in seen or _key(r["subject"]) not in sent and _core(r["subject"]) not in sent:
                        continue
                    did, ids = _later(sent, r["subject"], r["time"])
                    if did:
                        out.append({"id": str(r["id"]), "time": r["time"], "subject": r["subject"], "sender": engine.cn_name(r["sender_name"] or "") or r["sender"],
                                    "email": (r["sender"] or "").lower(), "gist": (r["digest"] or r["summary"] or "")[:120], "did": did, "out": ids})
            finally:
                c.close()
        out.sort(key=lambda x: x["time"], reverse=True)
        src = {}
        for x in reversed(out):                              # 新的在后：发出的那封算在离它最近的来信头上
            src.update({i: x["id"] for i in x["out"]})
        for x in mine:
            if x["id"] in src:
                x["src"] = src[x["id"]]
        _cache.update(at=time.time(), all=out, mine=mine)
        return out


def mine(fresh=False):
    """你自己发出的邮件，新的在前。回复、转发的也在里面。"""
    handled(fresh)
    return _cache["mine"]


def pick(ids):
    """挑出来当例子的那几封：收到的、自己发出的都行，按挑的顺序。挑的是为某封来信发出去的，就换成那封来信。
    没有处理记录的也能挑（did 是空的）：拿来认这一类讲的是什么，怎么处理听用户说的。"""
    done = {x["id"]: x for x in handled() + mine()}
    if any(str(i) not in done for i in ids or []) and time.time() - _cache["at"] > 3:             # 刚处理的，缓存里还没有
        done = {x["id"]: x for x in handled(True) + mine()}                                       # 重算一次几十毫秒
    ids = dict.fromkeys((done.get(str(i)) or {}).get("src") or str(i) for i in ids or [])
    return [x for x in (done.get(i) or _plain(i) for i in ids) if x]


def _who_got(did):
    """处理记录里写的都是谁收到：(收件人, 抄送)。只认本模块自己写出来的那几种写法。"""
    to, cc = [], []
    for d in did:
        if d.startswith("拆分给 "):
            for part in d.split("：", 1)[-1].split("；"):
                a, _, b = part.partition(" → ")[2].partition("，抄送 ")
                to, cc = to + a.split("、"), cc + b.split("、")
        elif d.split(" ", 1)[0] in ("转发给", "发给"):
            a, _, b = d.split(" ", 1)[-1].partition("，抄送 ")
            to, cc = to + a.split("、"), cc + b.split("、")
    return [x for x in to if x], [x for x in cc if x]


def facts(items):
    """挑来学的这几封，数得出来的规律：谁发来的、当时怎么处理、每次都给谁。一条一句，不用 AI。"""
    from .autorules import _common
    n, out = len(items), []
    if not n:
        return []
    kw = _common([clean_subject(x.get("subject") or "") for x in items]) if n > 1 else ""
    if kw and all(re.search(r"[\d一二三四五六七八九十]\s*" + re.escape(kw), x.get("subject") or "") for x in items):
        kw = re.sub(r"^[年月日号周期季轮批次](?=.{2})", "", kw)              # 「第3周报销汇总」：周是跟着数字的，不算主题里的话
    if len(kw) >= 3:
        out.append(f"主题里都有「{kw[:30]}」")
    who = {}
    for x in items:
        who[x.get("sender") or "" if not x.get("mine") else ""] = who.get(x.get("sender") or "" if not x.get("mine") else "", 0) + 1
    if n > 1:
        got = sorted(((k, v) for k, v in who.items() if k), key=lambda t: -t[1])
        if len(got) == 1 and got[0][1] == n:
            out.append(f"都是{got[0][0]}发来的")
        elif got:
            out.append("、".join(f"{k}发来 {v} 封" for k, v in got[:3]) + (f"，还有 {len(got) - 3} 个人" if len(got) > 3 else "") + (f"，你主动发的 {who['']} 封" if who.get("") else ""))
        else:
            out.append(f"{n} 封都是你主动发出去的")
    kind = lambda x: next((k for p, k in (("拆分给", "拆开分别发"), ("转发给", "转发"), ("回复", "回复"), ("发给", "另写一封发出去")) if any(d.startswith(p) for d in x.get("did") or [])), "没有处理记录")
    does = {}
    for x in items:
        does[kind(x)] = does.get(kind(x), 0) + 1
    real = {k: v for k, v in does.items() if k != "没有处理记录"}
    if real:
        out.append(("每封都" + next(iter(real)) if len(does) == 1 and n > 1 else "，".join(f"{v} 封{k}" for k, v in sorted(does.items(), key=lambda t: -t[1])) if n > 1 else "当时" + next(iter(real)))
                   + ("，做法不一样，以你说的为准" if len(real) > 1 else ""))
    elif n:
        out.append("都没查到处理记录，只学讲的是什么" if n > 1 else "没查到处理记录，只学讲的是什么")
    did = [_who_got(x["did"]) for x in items if x.get("did")]
    did = [d for d in did if d[0]]
    for at, always, some in ((0, "每次都发给", "有时还发给"), (1, "每次都抄送", "有时抄送")):
        seen = {}
        for d in did:
            for p in dict.fromkeys(d[at]):
                seen[p] = seen.get(p, 0) + 1
        a, b = [p for p, v in seen.items() if v == len(did)], [p for p, v in seen.items() if v < len(did)]
        cut = lambda ps: "、".join(ps[:6]) + (f" 等 {len(ps)} 人" if len(ps) > 6 else "")
        if a:
            out.append((always if len(did) > 1 else always.replace("每次都", "当时")) + cut(a))
        if b:
            out.append(some + cut(b))
    return out


_SIGN = re.compile(r"署名|签名|落款|联系方式|联系电话|signature|sign-off", re.I)          # 签名系统会加，不用学、也不用列出来
_ALL = re.compile(r"^(?:这|那)?(?:几|些|\d+|[一二三四五六七八九十两]+)?(?:封|每封|每一封)?(?:邮件|信)?(?:里|中)?(?:都|全都|全部|均)(?:是|在)?|^每一?封(?:邮件|信)?(?:都|均)?(?:是|在)?")
_bare = lambda t: re.sub(r"[\W_]+", "", str(t or "")).lower()


def proven(found, src):
    """AI 说从例子里看出来的规律，一条条对原文：要给出是哪几封、原话是什么，对得上才留下，并且写明是几封里的几封。
    只有一封这样、却说成「这几封都是」的，去掉「都」，照实写来自哪一封。src：[{"n", "subject", "text", "sent"}]，sent 是他当时发出去的和做法。"""
    out, seen = [], set()
    by, handled = {x["n"]: x for x in src}, [x["n"] for x in src if _bare(x["sent"])]
    for f in found if isinstance(found, list) else []:
        text = " ".join(str(f.get("text") or "").split())[:80] if isinstance(f, dict) else ""
        if not text or _SIGN.search(text) or _bare(text) in seen:
            continue
        did, ns, quote = f.get("kind") == "do", [], ""
        for p in f.get("proof") or [] if isinstance(f.get("proof"), list) else []:
            try:
                x = by[int(re.sub(r"\D", "", str(p.get("n"))))]
            except (KeyError, ValueError, AttributeError):
                continue
            q = _bare(p.get("quote"))
            if len(q) >= 4 and q in _bare(x["sent"] if did else x["subject"] + x["text"]) and x["n"] not in ns:
                ns.append(x["n"])
                quote = quote or " ".join(str(p["quote"]).split())[:60]
        if not ns:
            continue
        of = handled if did else list(by)
        if len(ns) < len(of):
            text = _ALL.sub("", text).lstrip("，, ") or text
        seen.add(_bare(text))
        out.append({"text": text, "kind": "do" if did else "about", "n": len(ns), "of": len(of), "subject": by[ns[0]]["subject"][:40], "quote": quote})
    return out[:4]


def shown(found):
    """存着的规律，给人看的：以前版本存的没有出处，讲签名的不列。"""
    return [f if isinstance(f, dict) else {"text": str(f)} for f in found or [] if not _SIGN.search(f.get("text", "") if isinstance(f, dict) else str(f))]


def as_mail(i):
    """收到的某一封，写成和看板里的邮件一样的样子（看板里已经清掉的从资料库里取）。自己发出的、找不到的返回空。"""
    from . import library
    i = str(i)
    m = engine.load_state()["messages"].get(i)
    if m:
        return m
    c = library._conn()
    try:
        r = c.execute("SELECT id, time, subject, sender, sender_name, summary, body, attachments, category FROM cards WHERE id = ?", (i,)).fetchone()
    finally:
        c.close()
    if not r or r["category"] == "sent":
        return None
    return {"id": i, "time": r["time"], "subject": r["subject"], "sender": (r["sender"] or "").lower(), "sender_name": r["sender_name"] or "", "summary": r["summary"] or "",
            "snippet": r["body"] or "", "body": r["body"] or "", "attachments": json.loads(r["attachments"] or "[]"), "category": r["category"], "actions": []}


def _plain(i):
    """没查到处理记录的一封。"""
    from . import library
    m = engine.load_state()["messages"].get(i)
    if m:
        return {"id": i, "time": m["time"], "subject": m["subject"], "sender": engine.cn_name(m.get("sender_name") or "") or m.get("sender") or "", "email": (m.get("sender") or "").lower(),
                "gist": (m.get("summary") or m.get("snippet") or "")[:120], "did": []}
    c = library.get(i)
    return c and dict({"id": i, "time": c["time"], "subject": c["subject"], "sender": engine.cn_name(c["sender"] or "") or c["sender"] or "", "email": "", "gist": (c["summary"] or "")[:120], "did": []},
                      **({"mine": True, "sender": "我"} if c["category"] == "sent" else {}))


def series(s):
    """定期发的同一类邮件，主题去掉期数、日期以后是一样的。"""
    return re.sub(r"[\d一二三四五六七八九十]+|第.?[周季月期]", "", _core(s))


def alike(ids, limit=20):
    """和挑出来的这几封是同一类事的，以前还有哪些：[{…, why}]。只列有处理记录的；自己发出的，如果是为某封来信发的，只列来信。"""
    base = pick(ids)
    have, out = {x["id"] for x in base}, []
    for x in handled() + [m for m in mine() if not m.get("src")]:
        if x["id"] in have:
            continue
        best = (0, "")
        for b in base:
            a, c = series(b["subject"]), series(x["subject"])
            ga, gc = _grams(a), _grams(c)
            near = len(ga & gc) / max(1, min(len(ga), len(gc))) if len(ga & gc) >= 2 else 0
            text = len(_grams(b["gist"]) & _grams(x["gist"])) / max(8, min(len(_grams(b["gist"])), len(_grams(x["gist"]))))
            one, to = bool(b.get("email")) and b.get("email") == x.get("email"), bool(set(b["did"]) & set(x["did"]))
            if a and a == c:
                got = (3 + one, "主题是同一类" + ("，同一个人发来" if one else ""))
            else:
                got = (near * 2 + text + .5 * one + .5 * to, "主题很像" if near >= .5 else "同一个人发来，内容相近" if one else "内容相近")
                got = got if near >= .5 and (one or to or text >= .2 or near >= .75) or one and text >= .35 else (0, "")
            best = max(best, got)
        if best[0]:
            out.append((best[0], x["time"], dict(x, why=best[1])))
    return [x for *_, x in sorted(out, key=lambda t: t[:2], reverse=True)[:limit]]


def _grams(t):
    t = re.sub(r"[\W\d_]+", "", t or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similar(text, sender="", limit=6, skip="", pool=None):
    """和这段话 / 这封邮件最像的、以前处理过的（pool 换成 mine() 就是自己发出的）。同一个人发来的优先；一点都不沾边的不要。同一类只留最近两封。"""
    q, out, kinds = _grams(text), [], {}
    for x in handled() if pool is None else pool:
        if x["id"] == str(skip):
            continue
        hit = len(q & _grams(x["subject"])) * 2 + len(q & _grams(x["gist"])) * .5 + (4 if sender and x["email"] == sender.lower() else 0) + (6 if not x.get("mine") and x["sender"] and x["sender"] in text else 0)
        if hit >= 4:
            out.append((hit, x["time"], x))
    got = []
    for _, _, x in sorted(out, key=lambda t: t[:2], reverse=True):
        k = re.sub(r"\d+", "", _key(x["subject"]))
        kinds[k] = kinds.get(k, 0) + 1
        if kinds[k] <= 2:
            got.append(x)
        if len(got) >= limit:
            break
    return got


def lines(items):
    """给 AI 看的写法，一封一行。"""
    return "\n".join(f"- {x['time'][:10]}｜{'他自己发出的' if x.get('mine') else x['sender'] + ' <' + x['email'] + '>'}｜《{x['subject'][:50]}》{x['gist'][:80]}｜他的处理：{'；'.join(x['did'])[:260]}" for x in items)


def of(msg_id, subject="", t=""):
    """某一封当时怎么处理的；没处理过返回空列表。"""
    x = next((x for x in handled() if x["id"] == str(msg_id)), None)
    return x["did"] if x else []


def search(q="", limit=40, who=""):
    """搜以前的邮件：内容是什么、当时怎么处理的。什么都不写就列最近的。能写发件人、主题、正文里的词，也能写当时发给了谁。
    who：in 只看收到的，mine 只看自己发出的，空的都看（回复、转发已经写在原邮件那一行的，不再单独列一遍）。"""
    from . import library
    q = str(q or "").strip()[:60]
    got, sent = handled(not q) if who != "mine" else [], mine(not q and who == "mine") if who != "in" else []
    done, own = {x["id"]: x for x in got}, {x["id"]: x for x in sent}
    words, ms = [w.lower() for w in q.split()], engine.load_state()["messages"]
    has = lambda t: all(w in t.lower() for w in words)
    out = [x for x in got + sent if has(x["subject"] + x["sender"] + x["email"] + x["gist"] + "；".join(x["did"]))]
    if not words and not out and who != "mine":                     # 刚装上，还没有处理过什么：先列最近收到的，别给一片空白
        out = [x for x in (_plain(i) for i in sorted(ms, key=lambda i: ms[i]["time"], reverse=True)[:limit]) if x]
    if words:
        seen = {x["id"] for x in out}
        rows = library.search(q, limit=60) + (library.search("", sender=q, limit=20) if who != "mine" else []) + (library.search(q, category="sent", limit=60) if own else [])
        for r in rows:                                            # 正文里有的
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            if r["category"] == "sent":
                if r["id"] in own:
                    out.append(own[r["id"]])
            elif who != "mine":
                out.append(done.get(r["id"]) or {"id": r["id"], "time": r["time"], "subject": r["subject"], "sender": engine.cn_name(r["sender"] or "") or r["sender"], "email": "",
                                                 "gist": (r.get("digest") or r.get("summary") or "")[:120], "did": []})
        for m in ms.values() if who != "mine" else ():        # 刚收到、资料库还没收的
            if str(m["id"]) not in seen and has(m["subject"] + (m.get("sender_name") or "") + (m.get("sender") or "") + (m.get("summary") or "") + (m.get("snippet") or "")):
                seen.add(str(m["id"]))
                out.append(done.get(str(m["id"])) or {"id": str(m["id"]), "time": m["time"], "subject": m["subject"], "sender": engine.cn_name(m.get("sender_name") or "") or m.get("sender") or "",
                                                      "email": (m.get("sender") or "").lower(), "gist": (m.get("summary") or m.get("snippet") or "")[:120], "did": []})
    if not who:                                                   # 为某封来信发出去的，只列来信那一条（没搜到的补上）
        shown = {x["id"] for x in out if not x.get("mine")}
        for s in dict.fromkeys(x["src"] for x in list(out) if x.get("src")):
            if s not in shown and s in done:
                out.append(done[s])
        out = [x for x in out if not x.get("src")]
    out.sort(key=lambda x: (bool(words) and all(w in x["subject"].lower() for w in words), bool(x["did"]), x["time"]), reverse=True)   # 主题里就有的在前，再是处理过的
    return out[:limit]


def full(msg_id):
    """一封的内容和当时的处理。自己发出的，收件人以邮箱里的为准（to 是邮箱地址）。"""
    from . import accounts, autorules, library, mail
    from .analyzer import letter, real_attachments, strip_quoted
    i = str(msg_id)
    m, card = engine.load_state()["messages"].get(i), None
    if not m:
        card = library.get(i)
        if not card:
            raise ValueError("找不到这封邮件")
    try:
        raw = mail.read_body(i, 12000)
    except Exception:
        raw = (m or {}).get("snippet") or (card or {}).get("body") or ""
    x = next(iter(pick([i])), None) or {}
    body = strip_quoted(raw) if x.get("mine") else letter(raw, (m or card).get("subject") or "")
    if x.get("mine"):
        body = signs.strip(body, engine.load_config())                        # 签名不用学，写的时候系统会加
    src, did, to = m or card, x.get("did") or [], []
    if x.get("mine"):
        try:
            me = accounts.mine(engine.load_config())
            to = [e for e in dict.fromkeys(e.lower() for es in mail.get_recipients(i) for e in es) if e not in me]
            names = autorules._names()
            if to and did:
                did = [did[0].split(" ", 1)[0] + " " + "、".join(names.get(e) or e.split("@")[0] for e in to)]
        except Exception as e:
            engine.log(f"读收件人失败 {i}：{e}")
    sent = []
    for o in (x.get("out") or [])[:4]:                                       # 为它发出去的：真正写给了谁、写了什么
        try:
            me = accounts.mine(engine.load_config())
            rc = library.get(o) or {}
            sent.append({"to": [e for e in dict.fromkeys(e.lower() for es in mail.get_recipients(o) for e in es) if e not in me], "subject": rc.get("subject") or "",
                         "body": signs.strip(strip_quoted(mail.read_body(o, 4000)), engine.load_config())[:600]})
        except Exception as e:
            engine.log(f"读当时发出的邮件失败 {o}：{e}")
    return {"id": i, "sent": sent, "subject": src["subject"], "time": src["time"], "sender": x.get("sender") or engine.cn_name((m or {}).get("sender_name") or (card or {}).get("sender") or "") or "",
            "email": ((m or {}).get("sender") or x.get("email") or "").lower(), "gist": (src.get("summary") or "")[:200], "body": body[:3000],
            "files": real_attachments([a.get("name", "") if isinstance(a, dict) else str(a) for a in src.get("attachments") or []]) if isinstance(src.get("attachments"), list) else [],
            "did": did, "to": to, "mine": bool(x.get("mine"))}
