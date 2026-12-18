"""自动化：新邮件到了自动做什么，一句话一条——「当 谁 发来 什么样的邮件 → 就 做什么」。

- 动作最多做到「放进草稿箱」，绝不自动发送；每执行一次在「消息」里留一条；
- 分类类的动作（算待办 / 不提醒 / 低优先级）存在 learned_rules 里，和「从你的操作里学到的」是同一套，所以列表里一起显示；
- 会生成草稿或标重点的动作（自动拆分、转给某人、标为重点）存在 auto_rules 里，扫描新邮件时执行；
- 建议：把最近的邮件按「谁 + 主题里不变的那段」分类（不变的那段是几封邮件主题比出来的，不靠写死的日期格式、词表），
  看你每类实际怎么处理（拆分、转发、回复、说不用管、改分类、标重点），处理方式稳定的就问你要不要设成自动；开了 AI 的，再请 AI 挑一遍、写理由。
"""
import datetime as dt
import difflib
import hashlib
import threading
import time
import unicodedata
import uuid

from . import engine, learn, llm
from .analyzer import clean_subject

MAX = 100
# 动作：标签、分类（写进 learned_rules 的）、是否在 auto_rules 里执行
ACTIONS = {
    "split": ("自动拆好，放进草稿箱", "forward", True),
    "forward_to": ("转发给 {to}，放进草稿箱", "forward", True),
    "star": ("加进待办，标为重点", "todo", True),
    "todo": ("加进待办", "todo", False),
    "forward": ("算「需要转发」", "forward", False),
    "fyi": ("不提醒（归到仅供知悉）", "fyi", False),
    "low": ("归到低优先级", "low", False),
    "meeting": ("算会议 / 培训", "meeting", False),
}


# ---------------- 从你的邮件里找规律（不靠写死的词表、日期格式） ----------------
_OPEN, _CLOSE = "（(【[「『《<", "）)】]」』》>"


def _trim(t):
    """公共片段去掉两头的数字、符号、空格，括号只开不关的从那里截断。"""
    depth, cut = [], len(t)
    for i, ch in enumerate(t):
        if ch in _OPEN:
            depth.append(i)
        elif ch in _CLOSE:
            if depth:
                depth.pop()
            else:
                t, depth, cut = " " * (i + 1) + t[i + 1:], [], len(t)        # 只有关括号：前面的不要
    if depth:
        cut = depth[0]
    t = t[:cut]
    edge = lambda ch: unicodedata.category(ch)[0] in "PNZS" or ch in _OPEN + _CLOSE
    a, b = 0, len(t)
    while a < b and edge(t[a]):
        a += 1
    while b > a and edge(t[b - 1]):
        b -= 1
    return t[a:b]


def _shared(a, b):
    """两封邮件主题里都有的最长一段（每段都试，挑整理后最长的）。"""
    best = ""
    for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        t = _trim(a[m.a:m.a + m.size])
        if len(learn.subject_key(t)) >= 4 and len(t) > len(best):
            best = t
    return best


def _common(subs):
    """几个主题里都有的那一段。"""
    kw = subs[0] if subs else ""
    for x in subs[1:]:
        kw = kw if kw in x else _shared(kw, x)
        if not kw:
            break
    return kw


def families(msgs):
    """把同一个人发来的邮件按主题分成几类：每类的主题是这些邮件里都有的那一段（从数据比出来的）。
    msgs：同一发件人的邮件，新的在前。返回 [{"kw", "ids"}]，邮件多的类在前。"""
    fams = []
    for m in msgs:
        sub = clean_subject(m.get("subject") or "")
        best = None
        for f in fams:
            t = f["kw"] if f["kw"] in sub else _shared(f["kw"], sub)
            if t and (not best or len(t) > len(best[1])):
                best = (f, t)
        if best:
            best[0]["kw"] = best[1]
            best[0]["ids"].append(m["id"])
        else:
            fams.append({"kw": sub, "ids": [m["id"]]})
    subs = {m["id"]: clean_subject(m.get("subject") or "") for m in msgs}
    for f in fams:
        if len(f["ids"]) >= 2:
            f["kw"] = _tighten(f["kw"], [subs[i] for i in f["ids"]], [v for k, v in subs.items() if k not in f["ids"]])
    return sorted(fams, key=lambda f: -len(f["ids"]))


def _tighten(kw, mine, others):
    """一类邮件的公共部分再收一收，让下次变了标题也认得出：
    - 紧挨着一个会变的数字的字不要（「11月」「12月」比出来的「月」）；
    - 公共部分里能单独认出这一类的最短一段就够了（这个人别的邮件里都没有它）。"""
    def stuck(i, step):
        near = [x[j + i + step] if (j := x.find(kw)) >= 0 and 0 <= j + i + step < len(x) else "" for x in mine]
        return all(c.isdigit() for c in near) and len(set(near)) > 1
    while len(kw) > 1 and stuck(0, -1):
        kw = kw[1:]
    while len(kw) > 1 and stuck(len(kw) - 1, 1):
        kw = kw[:-1]
    kw = _trim(kw) or kw
    parts, cur = [], ""
    for ch in kw + "。":
        if unicodedata.category(ch)[0] in "PS" or ch in _OPEN + _CLOSE or ch == " " and (not cur or not cur[-1].isascii()):
            if cur.strip():
                parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    ok = [t for t in parts if len(learn.subject_key(t)) >= 4 and all(t in x for x in mine) and not any(t in x for x in others)]
    return min(ok, key=len) if ok else kw


def _by_sender(st, days=120, per=80):
    cut = (engine.now() - dt.timedelta(days=days)).isoformat()
    out = {}
    for m in sorted(st["messages"].values(), key=lambda m: m["time"], reverse=True):
        s = (m.get("sender") or "").lower()
        if s and m["time"] >= cut and len(out.setdefault(s, [])) < per:
            out[s].append(m)
    return out


def pattern_of(rec, st=None):
    """这封邮件属于哪一类、这一类主题里不变的是哪一段。看同一个人以前发来的邮件比出来；
    以前没有同类的，请 AI 判断哪部分会变；AI 也没开，就用整个主题（你可以自己改短）。"""
    st = st or engine.load_state()
    mine = [m for m in _by_sender(st).get((rec.get("sender") or "").lower(), []) if m["id"] != rec["id"]]
    for f in families([rec] + mine):
        if rec["id"] in f["ids"] and len(f["ids"]) >= 2:
            return f["kw"]
    sub = clean_subject(rec.get("subject") or "")
    ai = engine.load_config().get("ai") or {}
    if llm.ready(ai):
        try:
            r = llm.ask_json(ai, "下面是一封邮件的主题。同一类邮件以后还会再来，主题里日期、编号、轮次、人名、地区这类会变，"
                             "请找出不会变、能代表这一类邮件的那一段（必须是原文里连续的一段，不要改写）。"
                             f'只回 JSON：{{"keyword": "..."}}\n\n主题：{sub}', max_tokens=200)
            kw = str((r or {}).get("keyword") or "").strip()
            if kw and kw in sub and len(learn.subject_key(kw)) >= 2:
                return kw
        except Exception:
            pass
    return sub


def _did(m, st, skip):
    """你对这封邮件做过什么（从实际操作里看）。"""
    out = set()
    acts = [a for a in m.get("actions") or [] if a.get("state") in ("draft", "sent")]
    if any(a.get("type") == "relay" for a in acts):
        out.add("split")
    if any(a.get("type") == "forward" for a in acts) or m.get("ol_forwarded"):
        out.add("forward")
    if any(str(a.get("type", "")).startswith("reply") for a in acts) or m.get("ol_replied"):
        out.add("reply")
    if m["id"] in skip or (m.get("manual_done") and not acts and not m.get("ol_replied") and not m.get("ol_forwarded")):
        out.add("skip")
    if str(m.get("reason") or "").startswith("你改为"):
        out.add("cat:" + m.get("category", ""))
    td = st["todos"].get(m.get("todo_id") or "")
    if td and td.get("star"):
        out.add("star")
    return out


def _key(rec):
    return (rec.get("sender") or "").lower(), learn.subject_key(rec.get("subject"))


def same_kind(k, rk):
    return learn.same_kind(k, rk)


def _hit(r, s, k):
    return (r.get("sender") == s or not r.get("sender")) and learn.same_kind(k, r.get("key"), bool(r.get("sender")))


def match(cfg, rec):
    """这封邮件命中哪条开着的、要执行的自动化（拆分 / 转给某人 / 标重点）。"""
    s, k = _key(rec)
    if not k:
        return None
    return next((r for r in reversed(cfg.get("auto_rules") or []) if r.get("on", True) and _hit(r, s, k)), None)


def find(msg_id):
    """这封邮件有没有设过自动转发（开着关着都算）。"""
    rec = engine.load_state()["messages"].get(str(msg_id))
    if not rec:
        return None
    s, k = _key(rec)
    return next((r for r in reversed(engine.load_config().get("auto_rules") or [])
                 if r.get("action", "split") in ("split", "forward_to") and _hit(r, s, k)), None)


def _names():
    out = {}
    for m in engine.load_state()["messages"].values():
        if m.get("sender") and m.get("sender_name"):
            out[m["sender"].lower()] = engine.cn_name(m["sender_name"])
    for c in engine.load_config().get("directory") or []:
        if c.get("email") and c.get("name"):
            out.setdefault(c["email"].lower(), c["name"])
    return out


def add(action, msg_id=None, sender="", keyword="", to=None, example=""):
    """新建一条。可以从一封邮件建（发件人、主题从邮件里取），也可以自己填发件人和主题关键词。"""
    if action not in ACTIONS:
        raise ValueError("不支持这个动作")
    if msg_id:
        rec = engine.load_state()["messages"].get(str(msg_id))
        if not rec:
            raise ValueError("找不到这封邮件")
        s, kw = _key(rec)[0], pattern_of(rec)
        example = clean_subject(rec["subject"])[:40]
        who = engine.cn_name(rec.get("sender_name") or "")
    else:
        s, kw = str(sender or "").strip().lower(), str(keyword or "").strip()[:30]
        example = str(example or keyword or "").strip()[:40]
        who = _names().get(s, "")
    k = learn.subject_key(kw)
    if not k:
        raise ValueError("主题太短，认不出是哪一类邮件。换一封，或者多写几个字")
    if not s and len(k) < 4:
        raise ValueError("不限发件人时，主题关键词至少写 4 个字，免得误伤别的邮件")
    if s and "@" not in s:
        raise ValueError("发件人要写邮箱地址")
    from .forward import _emails
    to = _emails(to) if action == "forward_to" else []
    if action == "forward_to" and not to:
        raise ValueError("要写转发给谁（邮箱）")
    label, cat, runs = ACTIONS[action]
    rid = uuid.uuid4().hex[:8]
    now = engine.now().isoformat(timespec="seconds")
    with engine._lock:
        cfg = engine.load_config()
        same = lambda r: r.get("sender", "") == s and r.get("key") == k
        drop = {r["id"] for r in cfg.get("auto_rules") or [] if same(r)}       # 同一类只留一条：新的替换旧的
        cfg["auto_rules"] = [r for r in cfg.get("auto_rules") or [] if not same(r)]
        cfg["learned_rules"] = [r for r in cfg.get("learned_rules") or [] if not same(r) and r.get("by") not in drop]
        lr = {"id": uuid.uuid4().hex[:8], "sender": s, "key": k, "kw": kw, "category": cat, "example": example, "src": "user"}
        if runs:
            cfg["auto_rules"] = (cfg["auto_rules"] + [{"id": rid, "action": action, "sender": s, "sender_name": who, "key": k, "kw": kw, "example": example,
                                                       "to": to, "on": True, "created": now, "runs": 0, "last": None}])[-MAX:]
            lr["by"] = rid                                    # 跟着这条走：删了一起删，列表里不重复显示
        cfg["learned_rules"] = (cfg["learned_rules"] + [lr])[-300:]
        engine.save_config(cfg)
    return {"id": rid if runs else lr["id"]}


def edit(rid, keyword=None, action=None, to=None):
    """改关键词、动作或收件人：换成新的一条，执行记录和开关状态带过去。"""
    cfg = engine.load_config()
    ar = next((x for x in cfg.get("auto_rules") or [] if x["id"] == rid), None)
    lr = next((x for x in cfg.get("learned_rules") or [] if x.get("id") == rid), None)
    old = ar or lr
    if not old:
        raise ValueError("这一条已经不在了，请刷新")
    cur = (ar or {}).get("action") or {"forward": "forward", "todo": "todo", "fyi": "fyi", "low": "low", "meeting": "meeting"}.get(lr.get("category"), "todo")
    new = add(action or cur, sender=old.get("sender") or "", keyword=keyword if keyword is not None else (old.get("kw") or old.get("example") or ""),
              to=to if to is not None else (old.get("to") or []), example=old.get("example") or "")
    if new["id"] != rid:
        try:
            update(rid, delete=True)
        except ValueError:
            pass                                      # 同一类的旧的已经被新的替换掉了
    with engine._lock:
        cfg = engine.load_config()
        n = next((x for x in cfg.get("auto_rules") or [] if x["id"] == new["id"]), None)
        if n and ar:
            n.update(runs=ar.get("runs") or 0, last=ar.get("last"), on=ar.get("on", True), created=ar.get("created") or n["created"])
            engine.save_config(cfg)
    return new


def update(rid, on=None, delete=False):
    """开关或删除一条（自动执行的和分类的都行）。"""
    with engine._lock:
        cfg = engine.load_config()
        ar = next((x for x in cfg.get("auto_rules") or [] if x["id"] == rid), None)
        lr = next((x for x in cfg.get("learned_rules") or [] if x.get("id") == rid), None)
        if not ar and not lr:
            raise ValueError("这一条已经不在了，请刷新")
        kids = [x for x in cfg.get("learned_rules") or [] if ar and x.get("by") == rid]
        if delete:
            cfg["auto_rules"] = [x for x in cfg.get("auto_rules") or [] if x is not ar]
            cfg["learned_rules"] = [x for x in cfg.get("learned_rules") or [] if x is not lr and x not in kids]
        elif on is not None:
            if ar:
                ar["on"] = bool(on)
            for x in kids + ([lr] if lr else []):
                if on:
                    x.pop("off", None)
                else:
                    x["off"] = True
        engine.save_config(cfg)


def ran(rid, n, mid=None):
    """记一次执行；邮件上记下是哪条自动化处理的，详情里能看出来。"""
    with engine._lock:
        cfg = engine.load_config()
        r = next((x for x in cfg.get("auto_rules") or [] if x["id"] == rid), None)
        if r:
            r["runs"] = int(r.get("runs") or 0) + 1
            r["last"] = {"time": engine.now().isoformat(timespec="seconds"), "drafts": n, "mid": mid}
            engine.save_config(cfg)
        if mid:
            st = engine.load_state()
            if str(mid) in st["messages"]:
                st["messages"][str(mid)]["auto_by"] = rid
                engine.save_state(st)


def forward_to(msg_id, rule):
    """「转发给某人」：整封转发（带原附件），只存草稿。"""
    from . import forward
    prep = forward.prepare(msg_id)
    w = prep["whole"]
    names = _names()
    return forward.create(msg_id, [{"mode": "whole", "to": rule["to"], "cc": [], "subject": w["subject"], "body": w["body"],
                                    "files": [f["name"] for f in w["files"]], "groups": ["、".join(names.get(e, e) for e in rule["to"])]}])


# ---------------- 建议 ----------------
def _sid(*a):
    return hashlib.md5("|".join(a).encode()).hexdigest()[:10]


# 你的操作 → 建议的自动化
_FROM_DID = [("split", "split", "拆分"), ("forward", "forward_to", "转发"), ("star", "star", "标为重点"), ("cat:todo", "todo", "改成待办"),
             ("reply", "todo", "回复"), ("skip", "fyi", "说不用管"), ("cat:fyi", "fyi", "改成仅供知悉"), ("cat:low", "low", "改成低优先级"),
             ("cat:meeting", "meeting", "改成会议")]


def patterns(cfg=None, st=None):
    """把最近的邮件按「谁 + 主题里不变的那段」分类，统计每类你实际是怎么处理的。只回有规律的（同一种处理至少 2 次、占一半以上）。"""
    cfg, st = cfg or engine.load_config(), st or engine.load_state()
    skip = {i for ids in ((st.get("habits") or {}).get("skip") or {}).values() for i in ids}
    names, out = _names(), []
    for s, msgs in _by_sender(st).items():
        for f in families(msgs):
            if len(f["ids"]) < 2:
                continue
            ms = [st["messages"][i] for i in f["ids"]]
            did = [_did(m, st, skip) for m in ms]
            for tag, act, verb in _FROM_DID:
                c = sum(tag in d for d in did)
                if c < 2 or c * 2 < len(ms):
                    continue
                if act == "todo" and tag == "reply" and sum(m.get("category") == "todo" for m in ms) * 2 >= len(ms):
                    continue                                          # 本来就算待办，不用再建议
                to = [e for m in ms for a in m.get("actions") or [] if a.get("type") == "forward" for e in a.get("to") or []]
                if act == "forward_to" and not to:
                    act = "forward"                                   # 在邮箱里转发的，不知道转给谁：先算「需要转发」
                out.append({"sender": s, "who": names.get(s, engine.cn_name(ms[0].get("sender_name") or "") or s), "kw": f["kw"],
                            "key": learn.subject_key(f["kw"]), "action": act, "to": list(dict.fromkeys(to))[:5] if act == "forward_to" else [],
                            "n": len(ms), "c": c, "example": clean_subject(ms[0]["subject"])[:40], "ids": f["ids"][:8],
                            "why": f"最近 {len(ms)} 封里，你{verb}了 {c} 封"})
                break
    return sorted(out, key=lambda x: (-x["c"], -x["n"]))


_ai = {"time": 0, "sig": "", "items": [], "busy": False}


def _ai_review(cfg, found):
    """请 AI 看一遍这些规律：哪些值得自动化、用哪个动作、一句话说明。结果放在内存里，半天看一次。"""
    ai = cfg.get("ai") or {}
    sig = hashlib.md5("|".join(f"{x['sender']}{x['kw']}{x['action']}{x['c']}" for x in found).encode()).hexdigest()
    if not llm.ready(ai) or not found or _ai["busy"] or (_ai["sig"] == sig and time.time() - _ai["time"] < 12 * 3600):
        return sig

    def run():
        _ai["busy"] = True
        try:
            rows = "\n".join(f"{i}. 发件人：{x['who']}；这类主题里不变的部分：「{x['kw']}」；最近的主题：{x['example']}；"
                             f"共 {x['n']} 封，你{x['why'].split('你', 1)[-1]}；统计推测的动作：{ACTIONS[x['action']][0]}" for i, x in enumerate(found[:20]))
            acts = "；".join(f"{k}={v[0]}" for k, v in ACTIONS.items())
            r = llm.ask_json(ai, "你在帮用户整理邮件自动化。下面是从他最近的邮件和操作里统计出的规律。请判断哪些值得设成自动（重复出现、处理方式稳定、"
                             "设了能省事），给出：用哪个动作、主题关键词（必须是原文「不变的部分」里连续的一段，可以更短更通用，不要改写）、一句话理由（像同事提醒，20 字内）。"
                             f"不值得的不要列。动作只能从这里选：{acts}\n\n{rows}\n\n"
                             '只回 JSON：{"items": [{"i": 序号, "action": "...", "keyword": "...", "why": "..."}]}', max_tokens=1200)
            items = []
            for it in (r or {}).get("items") or []:
                try:
                    x = dict(found[int(it["i"])])
                except (KeyError, ValueError, IndexError, TypeError):
                    continue
                kw = str(it.get("keyword") or "").strip()
                if kw and kw in x["kw"] and len(learn.subject_key(kw)) >= 2:
                    x["kw"], x["key"] = kw, learn.subject_key(kw)
                if it.get("action") in ACTIONS and (it["action"] != "forward_to" or x["to"]):
                    x["action"] = it["action"]
                x["why"], x["ai"] = (str(it.get("why") or "").strip()[:40] or x["why"]), True
                items.append(x)
            _ai.update(items=items, sig=sig, ok=sig, time=time.time())
        except Exception as e:
            engine.log(f"自动化：AI 总结规律没成功（{e}）")
            _ai.update(sig=sig, time=time.time() - 11 * 3600)       # 一小时后再试
        finally:
            _ai["busy"] = False
    threading.Thread(target=run, daemon=True).start()
    return sig


def suggest(cfg=None, st=None, limit=4):
    """从你最近的邮件和操作里找出的规律，问你要不要设成自动。开了 AI 的，再请 AI 挑一遍、写理由。"""
    cfg, st = cfg or engine.load_config(), st or engine.load_state()
    ignored, out = set(cfg.get("auto_ignored") or []), []
    rules = (cfg.get("auto_rules") or []) + (cfg.get("learned_rules") or [])
    found = [x for x in patterns(cfg, st) if not any(_hit(r, x["sender"], x["key"]) for r in rules)]
    sig = _ai_review(cfg, found)
    pool = _ai["items"] if _ai.get("ok") == sig and llm.ready(cfg.get("ai") or {}) else found     # AI 看过这批：按 AI 挑的（它觉得不值得的就不提）
    for x in pool:
        sid = _sid(x["action"], x["sender"], x["key"])
        if sid in ignored or any(_hit(r, x["sender"], x["key"]) for r in rules) or any(o["sender"] == x["sender"] and o["key"] == x["key"] for o in out):
            continue
        out.append(dict(x, sid=sid))
    return out[:limit]


def ignore(sid):
    with engine._lock:
        cfg = engine.load_config()
        cfg["auto_ignored"] = ((cfg.get("auto_ignored") or []) + [str(sid)])[-300:]
        engine.save_config(cfg)


def accept(sid):
    x = next((x for x in suggest(limit=50) if x["sid"] == sid), None)
    if not x:
        raise ValueError("这条建议已经不在了，请刷新")
    return add(x["action"], sender=x["sender"], keyword=x["kw"] or x["key"], to=x["to"], example=x["example"])


# ---------------- 历史 ----------------
def _rule(rid):
    cfg = engine.load_config()
    r = next((x for x in (cfg.get("auto_rules") or []) + (cfg.get("learned_rules") or []) if x.get("id") == rid), None)
    if not r:
        raise ValueError("这一条已经不在了，请刷新")
    return r


def history(rid=None, sender="", keyword="", limit=30):
    """这一类以前来过哪些邮件、每封怎么处理的、生成了哪些草稿（收件人、附件、发没发）。新的在前。"""
    if rid:
        r = _rule(rid)
        sender, k = r.get("sender") or "", r.get("key")
    else:
        k = learn.subject_key(keyword)
    st, names, out = engine.load_state(), _names(), []
    done = {"relay": "拆分", "forward": "转发", "reply": "回复", "reply_all": "回复"}
    for m in sorted(st["messages"].values(), key=lambda m: m["time"], reverse=True):
        s2, k2 = _key(m)
        if not ((not sender or s2 == sender) and learn.same_kind(k2, k, bool(sender))):
            continue
        acts = [a for a in m.get("actions") or [] if a.get("state") != "gone"]
        sent = [a for a in acts if a.get("state") == "sent"]
        groups = list(dict.fromkeys(g for a in acts for g in a.get("groups") or []))
        who = list(dict.fromkeys(names.get(e, e) for a in acts for e in a.get("to") or []))
        verb = next((done[a["type"]] for a in acts if a.get("type") in done), "")
        drafts = [{"id": str(a["draft_id"]), "kind": done.get(a.get("type"), ""), "to": a.get("to") or [], "cc": a.get("cc") or [],
                   "groups": a.get("groups") or [], "files": a.get("files") or [], "sent": a.get("state") == "sent", "time": a.get("time") or ""}
                  for a in acts if a.get("draft_id")]
        out.append({"id": m["id"], "time": m["time"], "subject": m["subject"], "category": m.get("category"), "auto": bool(m.get("auto_by")),
                    "did": (f"{verb}给 {'、'.join(groups or who)[:60]}" if verb else ("已在邮箱里处理" if m.get("ol_replied") or m.get("ol_forwarded") else "")),
                    "state": ("已发送" if sent and len(sent) == len(acts) else "草稿" if acts else ""), "n": len(acts), "drafts": drafts})
        if len(out) >= limit:
            break
    return out


def detail(rid=None, sender="", keyword=""):
    """详情：概况（来过几封、处理了几封、自动做了几次、发出去几封）、还没发的草稿、历史。"""
    h = history(rid, sender, keyword, limit=60)
    pend = [dict(d, mid=m["id"], subject=m["subject"], mtime=m["time"]) for m in h for d in m["drafts"] if not d["sent"]]
    r = _rule(rid) if rid else {}
    return {"mails": h[:30], "pending": pend[:30],
            "stats": {"n": len(h), "handled": sum(1 for m in h if m["did"]), "auto": sum(1 for m in h if m["auto"]),
                      "sent": sum(1 for m in h for d in m["drafts"] if d["sent"]), "first": h[-1]["time"] if h else "",
                      "runs": r.get("runs") or 0, "created": r.get("created") or r.get("time") or "", "last": r.get("last")}}


def migrate():
    """规则里存的「主题里有」换成从你的邮件里比出来的那一段（以前存的是整个主题或按固定格式截的）。"""
    with engine._lock:
        cfg = engine.load_config()
        changed, st = False, None
        for r in (cfg.get("auto_rules") or []) + (cfg.get("learned_rules") or []):
            if not r.get("id"):
                r["id"], changed = uuid.uuid4().hex[:8], True
            if r.get("kwv") != 2 and r.get("sender"):
                st = st or engine.load_state()
                subs = [clean_subject(m["subject"]) for m in _by_sender(st).get(r["sender"], [])]
                mine = [x for x in subs if learn.same_kind(learn.subject_key(x), r.get("key"), True)]     # 只看原来就认的这些，不扩大范围
                kw = _common(mine)
                if len(mine) >= 2 and len(learn.subject_key(kw)) >= 4:
                    kw = _tighten(kw, mine, [x for x in subs if x not in mine])
                    r["kw"], r["key"] = kw, learn.subject_key(kw)
                r["kw"] = r.get("kw") or (r.get("example") or "")[:30]
                r["kwv"], changed = 2, True
        if changed:
            engine.save_config(cfg)
        return cfg


# ---------------- 列表 ----------------
def view():
    """一个列表：你设的和自动学到的放在一起，新的在前。"""
    cfg = migrate()
    names = _names()
    cat2act = {"forward": "forward", "todo": "todo", "fyi": "fyi", "low": "low", "meeting": "meeting"}
    items = []
    for r in cfg.get("auto_rules") or []:
        act = r.get("action", "split")
        items.append({"id": r["id"], "action": act, "label": ACTIONS[act][0].replace("{to}", "、".join(names.get(e, e) for e in r.get("to") or [])),
                      "who": r.get("sender_name") or names.get(r.get("sender") or "", r.get("sender") or ""), "sender": r.get("sender") or "",
                      "example": r.get("example") or r.get("key"), "kw": r.get("kw") or r.get("example"), "to": r.get("to") or [], "on": r.get("on", True), "src": "user", "runs": r.get("runs") or 0,
                      "last": r.get("last"), "time": r.get("created") or ""})
    for r in cfg.get("learned_rules") or []:
        if r.get("by"):
            continue
        act = cat2act.get(r.get("category"), "todo")
        items.append({"id": r["id"], "action": act, "label": ACTIONS[act][0], "who": names.get(r.get("sender") or "", r.get("sender") or ""),
                      "sender": r.get("sender") or "", "example": r.get("example") or r.get("key"), "kw": r.get("kw") or r.get("example"), "to": [], "on": not r.get("off"),
                      "src": r.get("src") or ("learned" if r.get("auto") else "edit"), "runs": 0, "last": None, "time": r.get("time") or ""})
    mine = [x for x in items if x["src"] == "user"][::-1]       # 你设的在前，自动学到的在后；各自新的在前
    return {"items": mine + [x for x in items if x["src"] != "user"][::-1], "suggest": suggest(cfg), "actions": {k: v[0] for k, v in ACTIONS.items()}}
