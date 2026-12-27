"""邮件页的「已发送」「草稿箱」能做的事：
- 草稿箱：和 AI 对话优化草稿，改好后写回 Outlook 里的同一封草稿（只改主题和正文，不发送）；
- 已发送：设成「等待回复」追踪、找到这封对应的追踪状态。
"""
import html as _html
import re

from . import engine, mail, mailhtml, markup, reason, waits, writer
from .analyzer import strip_quoted


# ---------------- 草稿箱：AI 优化 ----------------
def draft_text(draft_id):
    """草稿的正文（去掉下面引用的历史邮件），用来编辑；历史邮件另外给 AI 参考。"""
    from . import quote
    full = mail.read_body(str(int(draft_id)), 20000)
    body = strip_quoted(full).strip()
    try:
        html, blocks = quote.parts(mail.read_html(str(int(draft_id))))
    except Exception as e:                                 # 读不到格式：当纯文字改
        engine.log(f"读取草稿格式失败：{e}")
        html, blocks = "", []
    if blocks:                                             # 表格不能当文字改：换成占位，存的时候原样放回去
        ctx = full[len(body):].strip() if full.startswith(body) else ""
        return {"body": _body(html), "context": ctx[:4000], "keep": len(blocks)}
    ctx = full[len(body):].strip() if full.startswith(body) else full.replace(body, "", 1).strip()
    rich = markup.cut_quote(markup.from_html(html)[0])[0] if html else ""
    flat = lambda t: re.sub(r"[\W_]+", "", t)
    if markup.is_rich(rich) and flat(body)[:60] not in flat(markup.plain(rich)):      # 按格式读出来的缺了开头：宁可不要格式，不能丢字
        engine.log(f"草稿 {draft_id} 按格式读出来的正文不全，改用纯文字")
        rich = ""
    return {"body": rich if markup.is_rich(rich) else body, "context": ctx[:4000], "keep": 0}


HOLD = re.compile(r"\{保留内容(\d+)\}")


def _text(h):
    """HTML 正文 → 文字，段落和换行照旧。"""
    h = re.sub(r"\s+", " ", h)
    h = re.sub(r"(?i)<br\b[^>]*>|</(div|tr|li|h[1-6])\s*>", "\n", h)
    h = re.sub(r"(?i)</p\s*>", "\n\n", h)
    t = _html.unescape(re.sub(r"<[^>]+>", "", h)).replace("\xa0", " ")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]*\n[ \t]*", "\n", t)).strip()


def _body(h):
    """有加粗、标黄、层级的，连格式一起带出来改；平常的草稿还是普通文字。"""
    t = markup.from_html(h)[0]
    return t if markup.is_rich(t) else _text(h)


REFINE_SYS = """你是{name}的邮件助理，帮他修改一封还没发出的邮件草稿。
按他的要求改主题和正文，没让改的地方尽量保持原样；不编造事实和数字，不确定的地方用【】标出来让他补。
正文里的 {{保留内容1}} 这类是原文的表格，原样留着，位置可以挪；正文保留原来的称呼和落款；不要写引用的历史邮件。
只输出 JSON：{{"reply": "一两句话说明改了什么", "subject": "主题", "body": "正文（换行用 \\n）"}}
""" + markup.HOWTO.replace("{", "{{").replace("}", "}}") + "\n草稿里原来有的格式记号要保留。"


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
    if j.get("answer"):
        return {"reply": j["answer"], "subject": subject, "body": body}
    new = writer.tidy(j.get("body") or body)
    return {"reply": str(j.get("reply") or "改好了").strip(),
            "subject": (j.get("subject") or subject).strip(),
            "body": hold(new, body)}


def hold(new, old):
    """AI 重写正文时漏掉的表格占位补回来，不能把表格写没了。"""
    return "\n\n".join([new] + [x[0] for x in HOLD.finditer(old or "") if x[0] not in new])


def fill(body, raw):
    """改好的正文 → HTML：「{保留内容1}」换回草稿原来的表格，字体、字号、标色照原来的。raw：草稿现在的 HTML。"""
    from . import quote
    blocks = quote.parts(raw)[1] if HOLD.search(body) else []
    if any(not 0 < int(n) <= len(blocks) for n in HOLD.findall(body)):
        raise ValueError("这封草稿刚在邮箱里改过，请重新打开再改")
    look = markup.from_html(raw)[1]
    return "".join(blocks[int(x) - 1] if i % 2 else engine.text_to_html(x, look if markup.is_rich(body) else None) if x.strip() else "" for i, x in enumerate(HOLD.split(body)))


def update_draft(draft_id, subject, body=None, to=None, cc=None, drop=(), add=()):
    """把改好的主题、正文、收件人、附件写回草稿箱里的这封草稿（下面引用的历史邮件保留），没给的不动。不发送。
    add：先上传好的文件编号。返回 {draft_id, files: 现在的附件}。"""
    from .newmail import _path
    did = str(int(draft_id))
    if not mail.drafts_exist([did]).get(did):
        raise ValueError("这封草稿已经不在草稿箱里了（可能已发出），请刷新列表")
    from . import quote as quote_
    html = None
    if body is not None:
        raw = mail.read_html(did)
        kept, html = quote_.keep(raw), fill(body, raw)
        quote = "" if kept else mailhtml.sanitize(raw)["quote"]
        if kept:                                           # 原邮件按原格式保留，表格、图片、字体都不变
            html += kept
        elif quote:
            html += '<br><div style="border-top:1px solid #e1e1e1;padding-top:6px;margin-top:10px">' + quote + "</div>"
    files = None
    if to is None and cc is None and not drop and not add:
        mail.update_draft(did, subject, html) if html is not None else mail.edit_draft(did, subject)
    else:
        try:
            files = mail.edit_draft(did, subject, html, to, cc, drop, [_path(x) for x in add])
        except mail.NotInPlace as e:
            raise ValueError(f"邮箱没有改成（{reason.why(e)}）。请点「在 Outlook 里打开」自己改") from e
        _same(did, subject, to, cc, files)
    engine.log(f"已修改草稿（未发送）：{subject}")
    return {"draft_id": did, "files": files}


def _same(did, subject, to, cc, files):
    """改的是 MindDesk 写的草稿：记录里的收件人、附件跟着改，不然页面上还是旧的，跟进也会等错人。"""
    with engine._lock:
        st = engine.load_state()
        mid = (st.get("draft_index") or {}).get(did)
        for a in (st["messages"].get(mid or "") or {}).get("actions") or []:
            if str(a.get("draft_id")) == did:
                a.update({k: v for k, v in (("subject", subject), ("to", to), ("cc", cc)) if v is not None})
                a["files"] = [n for n in a.get("files") or [] if n in files]
                waits.moved(st, mid, a, engine.load_config())
        nm = (st.get("new_mails") or {}).get(did)
        if nm:
            nm.update({k: v for k, v in (("subject", subject), ("to", to)) if v is not None})
        engine.save_state(st)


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
    from . import accounts
    me = accounts.mine(cfg)
    to = [e.lower() for e in m.get("to") or [] if e and e.lower() not in me]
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
