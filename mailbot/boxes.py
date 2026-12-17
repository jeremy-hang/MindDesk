"""邮件页的「已发送」「草稿箱」能做的事：
- 草稿箱：和 AI 对话优化草稿，改好后写回 Outlook 里的同一封草稿（只改主题和正文，不发送）；
- 已发送：设成「等待回复」追踪、找到这封对应的追踪状态。
"""
from . import engine, mail, mailhtml, waits, writer
from .analyzer import strip_quoted


# ---------------- 草稿箱：AI 优化 ----------------
def draft_text(draft_id):
    """草稿的正文（去掉下面引用的历史邮件），用来编辑；历史邮件另外给 AI 参考。"""
    full = mail.read_body(str(int(draft_id)), 20000)
    body = strip_quoted(full).strip()
    ctx = full[len(body):].strip() if full.startswith(body) else full.replace(body, "", 1).strip()
    return {"body": body, "context": ctx[:4000]}


REFINE_SYS = """你是{name}的邮件助理，帮他修改一封还没发出的邮件草稿。
按他的要求改主题和正文，没让改的地方尽量保持原样；不编造事实和数字，不确定的地方用【】标出来让他补。
正文保留原来的称呼和落款；不要写引用的历史邮件。
只输出 JSON：{{"reply": "一两句话说明改了什么", "subject": "主题", "body": "正文（纯文本，换行用 \\n）"}}"""


def refine(history, subject, body, to_names=None, context="", files=None):
    cfg = engine.load_config()
    ai = writer.model(cfg, "下面手动改")
    sys = REFINE_SYS.format(name=engine.whoami(cfg)) + engine.style_hint()
    ask = " ".join(writer.said(history, 6)) + " " + subject
    sys += writer.extra(ask + " " + body[:500], cfg, mem=ask + " " + " ".join(to_names or []))
    ctx = (f"今天是 {engine.now():%Y}年{engine.now():%m}月{engine.now():%d}日。\n收件人：{'、'.join(to_names or []) or '（未填）'}\n"
           f"附件：{'、'.join(files or []) or '没有（正文不要提附件）'}\n当前主题：{subject}\n当前正文：\n{body[:6000] or '（还没写，按要求起草）'}"
           + (f"\n\n【下面引用的历史邮件，只作参考，不要写进正文】\n{context[:4000]}" if context else ""))
    j = writer.ask(ai, sys, ctx, "好的，要怎么改？", history, max_tokens=3000)
    return {"reply": str(j.get("reply") or "改好了").strip(),
            "subject": (j.get("subject") or subject).strip(),
            "body": writer.tidy(j.get("body") or body)}


def update_draft(draft_id, subject, body):
    """把改好的主题和正文写回 Outlook 里的这封草稿（下面引用的历史邮件保留）。不发送。"""
    did = str(int(draft_id))
    if not mail.drafts_exist([did]).get(did):
        raise ValueError("这封草稿已经不在草稿箱里了（可能已发出），请刷新列表")
    from . import quote as quote_
    raw = mail.read_html(did)
    html, kept = engine.text_to_html(body), quote_.keep(raw)
    quote = "" if kept else mailhtml.sanitize(raw)["quote"]
    if kept:                                               # 原邮件按原格式保留，表格、图片、字体都不变
        html += kept
    elif quote:
        html += '<br><div style="border-top:1px solid #e1e1e1;padding-top:6px;margin-top:10px">' + quote + "</div>"
    mail.update_draft(did, subject, html)
    engine.log(f"已修改草稿（未发送）：{subject}")
    return {"draft_id": did}


# ---------------- 已发送：追踪回复 ----------------
def wait_for(st, m):
    """这封已发送邮件对应的「等待回复」：按 id，或同主题、收件人对得上的。"""
    ws = st.get("waits") or {}
    w = ws.get("s" + m["id"])
    if not w:
        core = waits._core(m["subject"])
        to = {e.lower() for e in m.get("to") or []}
        for x in ws.values():
            if core and core == waits._core(x.get("sent_subject") or x.get("subject")) and to & set(x.get("people") or {}):
                w = x
                break
    if not w:
        return None
    ppl = [p for p in (w.get("people") or {}).values() if not p.get("ignored")]
    return {"key": w["msg_id"], "status": w.get("status"), "deadline": w.get("deadline"),
            "replied": sum(1 for p in ppl if p.get("replied_at")), "total": len(ppl),
            "people": [{"name": p.get("name"), "replied": bool(p.get("replied_at"))} for p in ppl]}


def track(m, deadline=None):
    """把一封已发送邮件加入「等待回复」，并对一下已经收到的回信。"""
    cfg = engine.load_config()
    me = (cfg.get("account") or "").lower()
    to = [e.lower() for e in m.get("to") or [] if e and e.lower() != me]
    if not to:
        raise ValueError("这封邮件没有收件人，不用追踪")
    names = {(x.get("email") or "").lower(): x.get("name") or "" for x in cfg.get("directory") or []}
    key = "s" + str(int(m["id"]))
    with engine._lock:
        st = engine.load_state()
        w = st.setdefault("waits", {}).get(key)
        if w:
            w["status"] = "open"
            if deadline:
                w["deadline"] = deadline
        else:
            st["waits"][key] = {"msg_id": key, "sent_id": str(m["id"]), "kind": "sent", "subject": m["subject"],
                                "sent_subject": m["subject"], "created": m["time"], "deadline": deadline or None,
                                "status": "open", "reason": "你在已发送里设成了追踪回复", "people": {
                                    e: {"name": names.get(e) or e.split("@")[0], "label": "", "replied_at": None,
                                        "reply_msg": None, "files": [], "asked_at": m["time"]} for e in to}}
        later = [x for x in st["messages"].values() if x.get("time", "") >= m["time"][:19]]
        waits.match_replies(st, later)
        engine.save_state(st)
        return wait_for(st, m)
