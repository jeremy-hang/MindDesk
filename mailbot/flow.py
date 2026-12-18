"""省人时间的两件事：新邮件一到就把草稿备好；从你平时的操作里学会哪些不用管、该发给谁。

- 备好的草稿只放在本机的「未完成的编辑」里，打开那封邮件就能看到；不存草稿箱，更不会发送。
- 学到的规律都列在「设置 → AI 记忆」里，随时可以删掉。
"""
import datetime as dt

from . import engine, learn, llm
from .analyzer import clean_subject

BATCH, DAILY = 4, 20            # 每次扫描最多备几封、一天最多备几封（每封问一次 AI）
TIMES = 3                       # 同一个人的同类邮件，连续几次「不用管」就记住
ASK = [{"role": "user", "content": "看一下这封邮件，判断该怎么处理，并直接准备好。", "shown": "提前备好"}]


# ---------------- 提前备好 ----------------
def worth(t, st, now=None):
    """要不要提前备：只备着急的（高优先级，或 3 天内到期），转达的另有拆分流程。"""
    now = now or engine.now()
    if t.get("status") != "open" or t.get("manual") or t.get("ready") or t.get("kind") == "forward" or not t.get("msg_ids"):
        return False
    if (t.get("snooze_until") or "") > now.isoformat():
        return False
    dl = t.get("deadline")
    return t.get("priority") == 1 or bool(dl and dl <= (now + dt.timedelta(days=3)).isoformat())


def mail_of(t, st):
    """这条待办现在该回的是哪封：最新的一封。"""
    ms = [st["messages"][i] for i in t.get("msg_ids") or [] if i in st["messages"]]
    return max(ms, key=lambda m: m["time"])["id"] if ms else None


def prepare(limit=BATCH):
    """给着急的新待办提前写好处理草稿。返回备好几封。"""
    from . import compose
    cfg = engine.load_config()
    if not cfg.get("auto_prepare", True) or not llm.ready(engine.ai_conf(cfg)):
        return 0
    today = engine.now().date().isoformat()
    n = 0
    while n < limit:
        st = engine.load_state()
        used = st.get("prepared") or {}
        if used.get("day") == today and used.get("n", 0) >= DAILY:
            break
        pick = None
        for t in sorted(st["todos"].values(), key=lambda t: (t.get("deadline") or "9", t["last_time"])):
            mid = worth(t, st) and mail_of(t, st)
            if mid and not (st.get("edits") or {}).get("cmp:" + mid) and not (st["messages"][mid].get("actions") or st["messages"][mid].get("ol_replied")):
                pick = (t["id"], mid)
                break
        if not pick:
            break
        tid, mid = pick
        mark = {"mid": mid, "time": engine.now().isoformat()}
        try:
            d0 = compose.start(mid)["draft"]
            r = compose.turn(mid, ASK, d0, auto=True)
            mark.update(act=r.get("switch") or r["draft"]["action"], say=r.get("say") or "")
        except llm.LLMError as e:
            engine.log(f"提前备草稿没成功，下次再试：{e}")
            break
        except Exception as e:
            engine.log(f"提前备草稿跳过一封：{e}")
            mark.update(act="skip", say="")
            r = None
        with engine._lock:
            st = engine.load_state()
            t = st["todos"].get(tid)
            used = st.get("prepared") or {}
            st["prepared"] = {"day": today, "n": (used.get("n", 0) if used.get("day") == today else 0) + 1}
            if t and t["status"] == "open":
                keep(st, t, mark, r["draft"] if r and not r.get("switch") else None)
            engine.save_state(st)
        if r and t and mark.get("act") != "skip":
            from . import notices
            notices.safe("confirm", f"AI 提前备好了「{t['title'][:30]}」的处理草稿，打开看看合不合适", {"mid": mid}, key=f"prep:{mid}")
        n += 1
    if n:
        engine.log(f"提前备好 {n} 封处理草稿（只在本机，没有存草稿箱）")
    return n


def keep(st, t, mark, draft):
    """放进「未完成的编辑」。你已经自己动手写了：不覆盖。"""
    t["ready"], key = mark, "cmp:" + mark["mid"]
    if draft and key not in (st.get("edits") or {}):
        hist = ASK + [{"role": "assistant", "content": mark["say"] or "已写好"}]
        st.setdefault("edits", {})[key] = {"time": mark["time"], "data": {"mid": mark["mid"], "draft": draft, "hist": hist, "saved": None, "sent": False}}


def ready_view(t, st):
    """给界面看的：备好的草稿。来了新邮件、或者你改过清掉了，就不算数。"""
    r = t.get("ready")
    if not r or r.get("act") == "skip" or mail_of(t, st) != r.get("mid"):
        return None
    if r["act"] in ("none", "split"):
        return {"act": r["act"], "say": r.get("say"), "mid": r["mid"]}
    e = ((st.get("edits") or {}).get("cmp:" + r["mid"]) or {}).get("data") or {}
    d = e.get("draft") if str(e.get("mid") or r["mid"]) == str(r["mid"]) else None
    return {"act": d["action"], "say": r.get("say"), "mid": r["mid"], "draft": d} if d and (d.get("body") or "").strip() and not e.get("sent") else None


# ---------------- 从操作里学 ----------------
def _key(rec):
    return (rec.get("sender") or "").lower() + "|" + learn.subject_key(rec.get("subject"))


def dismissed(recs):
    """你说「不用管」的邮件。同一个人的同类邮件连续说了几次，以后自动归到「仅供知悉」。返回新学到的例子。"""
    new = []
    with engine._lock:
        st, cfg = engine.load_state(), engine.load_config()
        h = st.setdefault("habits", {}).setdefault("skip", {})
        for r in recs:
            k = _key(r)
            if k.startswith("|") or k.endswith("|") or learn.find(cfg, r.get("sender"), r["subject"]):
                continue
            ids = [i for i in h.get(k, []) if i != r["id"]] + [r["id"]]
            h[k] = ids[-TIMES:]
            if len(ids) >= TIMES and learn.remember(cfg, r.get("sender"), r["subject"], "fyi", auto=True):
                new.append(clean_subject(r["subject"]))
                del h[k]
        st["habits"]["skip"] = dict(list(h.items())[-300:])
        engine.save_state(st)
        if new:
            engine.save_config(cfg)
    if new:
        engine.log("学到：以后不再提醒 " + "、".join(new))
        from . import notices
        for x in new:
            notices.safe("system", f"学到一条规律：「{x[:30]}」这类邮件你连续几次都不用管，以后自动归到「仅供知悉」", {"view": "rules"}, key=f"skip:{x}")
    return new


def unskip(mids):
    """撤销了「不用管」：这一次不算数。"""
    with engine._lock:
        st = engine.load_state()
        h = (st.get("habits") or {}).get("skip") or {}
        for k in list(h):
            h[k] = [i for i in h[k] if i not in mids]
            if not h[k]:
                del h[k]
        engine.save_state(st)


def acted(rec):
    """你真的处理了这封（回复、转发）：之前「不用管」的次数作废。st 已加锁。"""
    with engine._lock:
        st = engine.load_state()
        if (st.get("habits") or {}).get("skip", {}).pop(_key(rec), None):
            engine.save_state(st)


def sent_to(rec, draft):
    """记下这类邮件你最后发给了谁，下次 AI 先按这个来。"""
    k = _key(rec)
    if k.startswith("|") or k.endswith("|") or draft.get("action") != "forward" or not draft.get("to"):
        return
    with engine._lock:
        st = engine.load_state()
        h = st.setdefault("habits", {}).setdefault("to", {})
        h.pop(k, None)
        h[k] = {"to": draft["to"][:20], "cc": (draft.get("cc") or [])[:20], "example": clean_subject(rec["subject"])[:40], "sender": rec.get("sender") or "", "time": engine.now().isoformat()[:19]}
        st["habits"]["to"] = dict(list(h.items())[-200:])
        engine.save_state(st)


def last_to(rec):
    return ((engine.load_state().get("habits") or {}).get("to") or {}).get(_key(rec))


def habits():
    """「设置 → AI 记忆」里列出来的：这类邮件上次发给了谁。"""
    h = (engine.load_state().get("habits") or {}).get("to") or {}
    return [dict(v, key=k) for k, v in reversed(list(h.items()))]


def forget(key):
    with engine._lock:
        st = engine.load_state()
        if ((st.get("habits") or {}).get("to") or {}).pop(key, None):
            engine.save_state(st)


# ---------------- 用得怎么样（只在本机统计） ----------------
def stats(days=30, now=None):
    now = now or engine.now()
    st, cut = engine.load_state(), (now - dt.timedelta(days=days)).isoformat()
    ts = [t for t in st["todos"].values() if not t.get("manual") and t.get("created", "") >= cut]
    done = [t for t in ts if t["status"] == "done" and t.get("done_at")]
    hours = sorted((dt.datetime.fromisoformat(t["done_at"][:19]) - dt.datetime.fromisoformat(t["first_time"][:19])).total_seconds() / 3600 for t in done)
    due = [t for t in ts if t.get("deadline") and t["deadline"] < now.isoformat()]
    late = [t for t in due if t["status"] != "done" or t["done_at"][:19] > t["deadline"][:19]]
    ws = [w for w in (st.get("waits") or {}).values() if w.get("kind") == "sent" and w.get("created", "") >= cut]
    used = [t for t in ts if (t.get("ready") or {}).get("act") in ("reply", "reply_all", "forward")]
    ok = [t for t in used if any(a.get("state") == "sent" or a.get("draft_id") for a in (st["messages"].get(t["ready"]["mid"]) or {}).get("actions") or [])]
    pct = lambda a, b: round(100 * len(a) / len(b)) if b else None
    return {"days": days, "mails": sum(1 for m in st["messages"].values() if m["time"] >= cut), "todos": len(ts), "done": len(done),
            "median_hours": round(hours[len(hours) // 2], 1) if hours else None,
            "ontime": 100 - pct(late, due) if due else None, "due": len(due),
            "found_late": sum(1 for m in st["messages"].values() if m["time"] >= cut and m.get("was_late")),
            "ready_used": pct(ok, used), "ready": len(used),
            "wait_wrong": pct([w for w in ws if w.get("status") == "ignored"], ws), "waits": len(ws)}
