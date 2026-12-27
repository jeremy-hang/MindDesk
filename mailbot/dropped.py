"""写好的草稿「不发了」、草稿箱里点「删除」：点了马上生效，过一小会儿（留着撤销）再真的从草稿箱删掉。

删掉的进邮箱的「已删除邮件」，能找回来；只删草稿箱里还没发出的草稿，收到的、已发送的邮件碰不到（见 outlook.py 的说明）。
这会儿没删成的（Outlook 没打开、没响应）记下原因，下次同步接着删；删掉之前在 MindDesk 里也发不出去。
"""
import datetime as dt
import threading

from . import accounts, compose, engine, mail, reason

WAIT = 15                                                  # 秒：给「撤销」留的时间，页面上的提示比它短一点
TRIES = 30
_LOCK = threading.Lock()                                   # 刚点「不发了」又点撤销：按先后来


def _find(st, ids):
    """这些编号对应的处理记录：[(邮件编号, 记录)]。st 已加锁。"""
    ids = {str(i) for i in ids}
    return [(mid, a) for mid in {(st.get("draft_index") or {}).get(i) for i in ids} for a in (st["messages"].get(mid or "") or {}).get("actions") or [] if str(a.get("draft_id")) in ids]


def _name(a):
    return "、".join(a.get("groups") or []) or "这封"


def _people(w, i, off):
    """跟进里等着回这封草稿的人：不发了就不等，恢复了接着等。"""
    for p in ((w or {}).get("people") or {}).values():
        if str(p.get("draft_id")) == i and not p.get("replied_at"):
            if off and not p.get("ignored"):
                p["ignored"] = p["off"] = True
            elif not off and p.pop("off", None):
                p["ignored"] = False


def _follow(st, mid, a, off):
    """跟着变的：待办里记的「已写好草稿的几份」、跟进里在等谁回复。st 已加锁。"""
    rec, gs = st["messages"][mid], a.get("groups") or []
    td = st["todos"].get(rec.get("todo_id") or "")
    if td and a.get("type") in ("relay", "forward"):
        live = {g for m in td["msg_ids"] for x in (st["messages"].get(m) or {}).get("actions") or [] if x.get("state") in ("draft", "sent") for g in x.get("groups") or []}
        have = set(td.get("draft_groups") or [])
        td["draft_groups"] = sorted(have - (set(gs) - live) if off else have | set(gs))
    _people((st.get("waits") or {}).get(mid), str(a["draft_id"]), off)


def follow_new(st, i, off):
    """「写邮件」存的草稿：记录、跟进、「到点写邮件」的那一期一起变。st 已加锁。"""
    from . import regular
    nm = (st.get("new_mails") or {}).get(i)
    if nm is None:
        return
    nm["off"] = off
    for w in (st.get("waits") or {}).values():
        if w.get("kind") == "new":
            _people(w, i, off)
    regular.dropped(st, i, off)


def drop(ids):
    """不发了（草稿箱里点「删除」也走这里，用户自己写的草稿也行）。返回 {off: [编号], sent: [已经发出、来不及的], todo: 待办是不是也跟着完成了}。"""
    ids = [str(int(i)) for i in ids]
    out = {"off": [], "sent": [], "todo": False}
    with _LOCK:
        with compose._SEND_LOCK, engine._lock:             # 正在发的那一封先发完，再看它是发了还是没发
            st, mids = engine.load_state(), set()
            got = _find(st, ids)
            names = {str(a["draft_id"]): _name(a) for _, a in got}
            out["sent"] = [names.get(i, "这封") for i in ids if compose._already_sent(i)]
            for i in ids:
                if compose._already_sent(i):
                    continue
                for mid, a in got:
                    if str(a["draft_id"]) == i and a.get("state") == "draft":
                        a["state"] = "off"
                        _follow(st, mid, a, True)
                        mids.add(mid)
                follow_new(st, i, True)
                st.setdefault("erase", {})[i] = {"at": engine.now().isoformat(), "why": "", "n": 0}
                out["off"].append(i)
            engine.save_state(st)
        out["todo"] = _close(mids)
    if out["off"]:
        t = threading.Timer(WAIT + 0.5, _quiet)
        t.daemon = True
        t.start()
    return out


def _close(mids):
    """转发类的待办，几份草稿都有了结果（发了或不发了）：跟着完成，恢复草稿时再打开。"""
    did = False
    for mid in mids:
        st = engine.load_state()
        td = st["todos"].get(st["messages"][mid].get("todo_id") or "")
        if not td or td["kind"] != "forward" or td["status"] == "done" or any(engine.drafts_left(m) for m in td["msg_ids"]):
            continue
        for x in engine.set_many({td["id"]: "done"}):
            did = True
            with engine._lock:
                st = engine.load_state()
                st["messages"][mid]["off_todo"] = x
                engine.save_state(st)
    return did


def _quiet():
    try:
        sweep()
    except Exception as e:
        engine.log(f"删除草稿没做完，下次同步接着删：{reason.why(e)}")


def _state(i, st):
    """这一封现在能不能去删：空的能删，否则是等什么。"""
    try:
        b = accounts.owner(i, st) or st
    except accounts.Gone as e:
        return str(e)
    return accounts.why_not(b)


def sweep(wait=WAIT):
    """把「不发了」的草稿真的删掉。撤销的时间还没过的先不动；没删成的记下原因，下次再试。返回删掉了几封。"""
    n = 0
    with _LOCK:
        now, cfg = engine.now(), engine.load_config()
        todo = [i for i, x in (engine.load_state().get("erase") or {}).items() if (now - dt.datetime.fromisoformat(x["at"])).total_seconds() >= wait]
        if not todo:
            return 0
        why = {i: _state(i, cfg) for i in todo}
        ask = [i for i in todo if not why[i]]
        try:
            live = mail.drafts_exist(ask) if ask else {}
        except Exception as e:
            live, why = {}, {**why, **{i: reason.why(e) for i in ask}}
        for i in ask:
            if live.get(i):
                try:
                    mail.delete_draft(i)
                    n += 1
                except Exception as e:
                    why[i] = reason.why(e)
            elif i not in live and not why[i]:
                why[i] = "没有查到这封草稿在不在"
        with engine._lock:
            st = engine.load_state()
            for i in todo:
                x = (st.get("erase") or {}).get(i)
                if not x:
                    continue
                if why[i]:
                    if x["why"] != why[i]:
                        engine.log(f"草稿还没删掉（编号 {i}）：{why[i]}")
                    x.update(why=why[i], n=x["n"] + (0 if "没有打开" in why[i] else 1))
                    if x["n"] < TRIES:
                        continue
                    engine.log(f"草稿试了 {TRIES} 次都没删掉，不再试了（编号 {i}）")
                st["erase"].pop(i)
                if live.get(i) and not why[i]:              # 本来就不在的不算：可能是在邮箱里发出去了，由同步状态时核对
                    for _, a in _find(st, [i]):
                        a["erased"] = now.isoformat()
                    st["erased"] = dict([*(st.get("erased") or {}).items(), (i, now.isoformat())][-300:])
            engine.save_state(st)
    if n:
        engine.log(f"已从草稿箱删掉 {n} 封不发的草稿（在邮箱的「已删除邮件」里能找回）")
    return n


def left(ids):
    """这几封里还没删掉的：{编号: 原因}，正在等撤销时间的原因是空的。"""
    q = engine.load_state().get("erase") or {}
    return {str(i): q[str(i)]["why"] for i in ids if str(i) in q}


def hidden(st, i, read_at):
    """草稿箱列表里不用再显示的：已经说了要删，或者列表是删掉之前读的。"""
    return i in (st.get("erase") or {}) or str((st.get("erased") or {}).get(i) or "") > str(read_at or "")


def restore(ids):
    """撤销「不发了」。返回 {back: [编号], left: {对象: 为什么没恢复}, todo: 待办是不是也重新打开了}。"""
    out, open_ = {"back": [], "left": {}, "todo": False}, {}
    ids = [str(int(i)) for i in ids]
    with _LOCK:
        st = engine.load_state()
        recs = {str(a["draft_id"]): (mid, a) for mid, a in _find(st, ids) if a.get("state") == "off"}
        ids = [i for i in ids if i in recs or i in (st.get("erase") or {})]
        if not ids:
            raise ValueError("这几封已经不是「不发了」的状态，请刷新页面")
        ask = [i for i in ids if not (recs.get(i) or ({}, {}))[1].get("erased")]
        live = mail.drafts_exist(ask) if ask else {}
        for i in ids:
            mid, a = recs.get(i) or (None, {})
            gs = set(a.get("groups") or [])
            try:
                if not live.get(i):
                    raise ValueError("草稿已经删掉了，在邮箱的「已删除邮件」里能找回来。要重新写，打开这封邮件再写一遍" if a else "草稿已经删掉了，在邮箱的「已删除邮件」里能找回来")
                if a and any(x is not a and x.get("type") == a.get("type") and x.get("state") in ("draft", "sent") and (gs & set(x.get("groups") or []) or not gs) for x in st["messages"][mid]["actions"]):
                    raise ValueError("后来又写了新的，恢复这封会发重复")
            except Exception as e:
                out["left"][_name(a)] = reason.why(e)
                continue
            with engine._lock:
                s2 = engine.load_state()
                (s2.get("erase") or {}).pop(i, None)
                for m2, b in _find(s2, [i]):
                    if b.get("state") == "off":
                        b["state"] = "draft"
                        _follow(s2, m2, b, False)
                follow_new(s2, i, False)
                x = s2["messages"][mid].pop("off_todo", None) if mid else None
                if x:
                    open_[x["id"]] = x["prev"]
                engine.save_state(s2)
            out["back"].append(i)
    out["todo"] = bool(open_ and engine.set_many(open_))
    return out
