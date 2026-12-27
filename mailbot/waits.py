"""等待回复：转达 / 转发出去之后，盯着每个人有没有回信；到期前一键给没回的人生成催办草稿。

数据放在 state["waits"]，以原邮件 id 为键：
  {msg_id, subject, created, deadline, status: open|closed,
   people: {邮箱: {name, label, draft_id, replied_at, reply_msg, files: [附件名]}}}
- 收表（collect 有值）：发出去的是要填的表。要求交表的（need），只回一句话不算交；先回话后交表、重新交一份、
  同事代交、换了主题但附件名对得上的都认；一份表发给几个人的，有一个人交了就算齐。
- 转达（拆分分发）和转发生成草稿时自动加入；回复勾选「追踪对方回复」时加入；
- 扫描到某人对同一主题的回信 -> 打勾，记下他回信里的附件（之后可以合并回收的表）；
- 草稿有没有真的发出，从邮件的处理记录（actions）里看。
"""
import datetime as dt
import re

from . import dates, engine, sheetfile
from .analyzer import clean_subject

def _norm(s):
    return re.sub(r"[\s【】\[\]（）()：:,，。.、\-—_/]", "", clean_subject(s or "")).lower()


def _core(subject):
    """用来匹配回信的主题核心：去掉 回复/转发 前缀和（浙江区）这类后缀。"""
    s = re.sub(r"[（(][^）)]{1,12}[)）]\s*$", "", clean_subject(subject or ""))
    return _norm(s)[:24]


AUTO_REPLY = re.compile(r"^\s*(?:自动回复|自动答复|自动应答|外出|休假回复|automatic reply|auto[- ]?reply|autoreply|out of (?:the )?office|ooo)\b|^\s*(?:自动回复|自动答复|自动应答)", re.I)
_MARK = re.compile(r"^\s*(?:[【\[(（]\s*(?:外部邮件|外部|external|ext|caution)[^】\])）]*[】\])）]\s*)+", re.I)      # 邮件网关加的标记
_TAIL = re.compile(r"[（(]([^）)]{1,12})[)）]\s*$")


def same_mail(sent, reply, person=None):
    """reply 是不是对 sent 这个主题的回信。只认整个主题一样；末尾括号不同时，括号里要是这个人的名字或分组。
    「通知」不会配上「放假通知」，「项目（一期）」不会配上「项目（二期）」。"""
    a, b = clean_subject(_MARK.sub("", clean_subject(sent or ""))), clean_subject(_MARK.sub("", clean_subject(reply or "")))
    if not _norm(a) or not _norm(b):
        return False
    if _norm(a) == _norm(b):
        return True
    if _norm(_TAIL.sub("", a)) != _norm(_TAIL.sub("", b)):
        return False
    tails = [x.group(1) for x in (_TAIL.search(a), _TAIL.search(b)) if x]
    mine = [x for x in re.split("[、,，]", (person or {}).get("label") or "") + [(person or {}).get("name") or ""] if x]
    return any(any(m in t or t.rstrip("区部组") in m for m in mine) for t in tails[-1:])


def add(st, msg_id, action, cfg=None):
    """记录一次需要等回复的发送（在 record_action 里调用，st 已加锁）。"""
    if action.get("track") is not True:           # 只有你明确要求「追踪回复」的才追踪
        return
    rec = st["messages"].get(str(msg_id)) or {}
    from . import accounts
    me = accounts.mine(cfg or {})
    w = st.setdefault("waits", {}).get(str(msg_id))
    if not w or w.get("status") == "closed":
        td = st["todos"].get(rec.get("todo_id") or "") or {}
        w = {"msg_id": str(msg_id), "subject": rec.get("subject", action.get("subject", "")),
             "sent_subject": action.get("subject", ""), "created": action.get("time") or engine.now().isoformat(),
             "deadline": td.get("deadline"), "status": "open", "people": {}}
        st["waits"][str(msg_id)] = w
    names = {}
    for x in ((cfg or {}).get("directory") or []):
        names[(x.get("email") or "").lower()] = x.get("name") or ""
    labels = action.get("groups") or []
    for e in action.get("to") or []:
        e = e.lower()
        if not e or e in me:
            continue
        p = w["people"].setdefault(e, {"name": names.get(e) or e.split("@")[0], "label": "", "replied_at": None,
                                       "reply_msg": None, "files": []})
        if p.pop("off", None):                    # 上次那封点了「不发了」，这次又重新写了：接着等
            p["ignored"] = False
        if action.get("collect"):                 # 一个人可能管好几份
            p["pieces"] = list(dict.fromkeys((p.get("pieces") or []) + labels))
            labels = p["pieces"]
        p["label"] = "、".join(labels) if labels else p.get("label", "")
        p["draft_id"] = str(action.get("draft_id") or "")
        if action.get("subject"):
            p["subject"] = action["subject"]
        p["asked_at"] = action.get("time") or engine.now().isoformat()
        labels = action.get("groups") or []
    if action.get("collect"):
        c = w.setdefault("collect", {"split": True, "need": False, "pieces": {}})
        c["need"] = bool(c.get("need") or action["collect"].get("need"))
        c["pieces"].update(action["collect"].get("pieces") or {})


def moved(st, msg_id, action, cfg=None):
    """草稿在原处改过：收件人换了，等的人跟着换；不用追踪了就不等。已经回复的留着。st 已加锁。"""
    w, i = (st.get("waits") or {}).get(str(msg_id)), str(action.get("draft_id") or "")
    if w:
        to = {str(e).lower() for e in action.get("to") or []} if action.get("track") is True else set()
        w["people"] = {e: p for e, p in w["people"].items() if str(p.get("draft_id")) != i or p.get("replied_at") or e in to}
        if not w["people"]:
            st["waits"].pop(str(msg_id))
    add(st, msg_id, action, cfg)


BOUNCE = re.compile(r"^\s*(?:退信|系统退信|投递失败|邮件投递失败|未送达|无法投递|undeliver|delivery (?:status|failure|has failed)|mail delivery (?:failed|failure|subsystem)|failure notice|returned mail)", re.I)
FILL_RE = re.compile(r"(填|补充|补齐|补全|回传|完善|交回|上报|报送|提交|更新)[^。！!?？\n]{0,20}|please (?:fill|complete|update|return)", re.I)
ACK = re.compile(r"^\W*(?:[^，。,\n]{0,10}[，,：:]\s*)?(?:收到|好的?|明白|知道了|了解|没问题|稍后|稍等|晚点|明天|今天|尽快|马上|ok\b|got it|noted|will do|sure)", re.I)
AS_IS = re.compile(r"^\W*(?:[^，。,\n]{0,12}[，,：:\s])?(?:没有?(?:变化|变动|问题|修改|补充|需要(?:填|改)的)|无(?:变化|变动|修改|补充|异议|误)|确认无误|不用改|不需要(?:改|调整|修改)|no changes?\b)", re.I)


def tables_in(files):
    return [f for f in files or [] if sheetfile.is_table(f)]


def got_in(p, m, by=""):
    """记下这个人交来的一封（同一个人可以交几次，都留着）。"""
    p["replied_at"], p["reply_msg"], p["files"] = m["time"], m["id"], list(m.get("attachments") or m.get("files") or [])
    if tables_in(p["files"]):
        p["mails"] = [x for x in p.get("mails") or [] if x["id"] != m["id"]] + [{"id": m["id"], "time": m["time"], "files": p["files"], **({"by": by} if by else {})}]
    if by:
        p["by"] = by
    p.pop("bounced", None)


def _stem(name):
    return re.sub(r"\W", "", re.sub(r"\.\w{2,5}$", "", str(name))).lower()


def match_replies(st, msgs):
    """扫描到的新邮件里，找等待中的人对同一主题的回信（st 已加锁）。返回打勾的人数。"""
    waits = [w for w in (st.get("waits") or {}).values() if w.get("status") == "open"]
    if not waits:
        return 0
    n = 0
    for m in msgs:
        sender = (m.get("sender") or "").lower()
        subj, sheets = m.get("subject") or "", tables_in(m.get("attachments"))
        if AUTO_REPLY.search(subj):                           # 对方休假的自动回复，不算回了你
            continue
        if BOUNCE.search(subj) or sender.split("@")[0] in ("mailer-daemon", "postmaster"):
            text = " ".join([subj, str(m.get("body") or m.get("snippet") or "")]).lower()
            for w in waits:                                   # 没送到：不能一直等下去
                for e, p in w["people"].items():
                    if e in text and not p.get("replied_at") and m["time"] >= (p.get("asked_at") or w["created"])[:19]:
                        p["bounced"] = m["time"]
            continue
        for w in waits:
            c, p = w.get("collect"), w["people"].get(sender)
            late = m["time"] < ((p or {}).get("asked_at") or w["created"])[:19]
            if late or p and p.get("replied_at") and not (sheets and m["id"] != p.get("reply_msg")) or not p and not (c and sheets):
                continue
            asked = [x for x in dict.fromkeys([(p or {}).get("subject"), w.get("sent_subject"), w["subject"]]) if x]
            same = any(same_mail(x, subj, p) for x in asked)
            named = bool(c) and any(_stem(f) and _stem(f) in _stem(x) for x in sheets for fs in c["pieces"].values() for f in fs)
            if not p or not same and not named:
                # 收表时：同事代交的、主题和文件名都改了的，先记下来，打开表比过再认（见 collect.sweep）
                if c and sheets and (p or same or named or any(same_mail(q.get("subject") or "", subj, q) for q in w["people"].values())):
                    w.setdefault("maybe", []).append({"id": m["id"], "time": m["time"], "email": sender, "name": m.get("sender_name") or sender, "files": list(m.get("attachments") or [])})
                continue
            rec = st["messages"].get(m["id"])
            if c and c.get("need") and not sheets and not AS_IS.search(str(m.get("body") or m.get("snippet") or "")[:60]):
                p["said_at"], p["said_msg"] = m["time"], m["id"]        # 回了话，表还没交：接着等；问了问题的照常当新邮件处理
                from .analyzer import strip_quoted
                text = strip_quoted(str(m.get("body") or m.get("snippet") or "")).strip()
                if rec is not None and len(text) <= 60 and ACK.search(text) and not re.search(r"[？?]|怎么|如何|哪[个些里]|是否|能不能|可否|请(?!放心)", text):
                    rec["reply_to_wait"], rec["ack"] = w["msg_id"], True
                continue
            if not p.get("replied_at"):
                n += 1
            got_in(p, m)
            if rec is not None:
                rec["reply_to_wait"] = w["msg_id"]
    for w in waits:
        if w["people"] and not still(w):
            w["all_replied_at"] = w.get("all_replied_at") or engine.now().isoformat()
    return n


def still(w):
    """还在等谁：没回、也没说不用等的。同一份发给几个人时，有一个人交了，其他人就不用等了。"""
    done = {x for p in w["people"].values() if p.get("replied_at") for x in p.get("pieces") or []}
    return [e for e, p in w["people"].items() if not p.get("replied_at") and not p.get("ignored") and not (p.get("pieces") and set(p["pieces"]) <= done)]


def _sent_state(st, w, p):
    if w.get("kind") == "sent":
        return "sent"
    if w.get("kind") == "new":
        nm = (st.get("new_mails") or {}).get(str(p.get("draft_id"))) or {}
        return "sent" if nm.get("sent") else "gone" if nm.get("gone") or nm.get("off") else "draft"
    rec = st["messages"].get(w["msg_id"]) or {}
    for a in rec.get("actions") or []:
        if str(a.get("draft_id")) == str(p.get("draft_id")):
            return a.get("state") or "draft"
    return "sent" if not p.get("draft_id") else "draft"


def view(st=None, include_closed=False):
    st = st or engine.load_state()
    now = engine.now()
    out = []
    for w in (st.get("waits") or {}).values():
        if w.get("status") in ("closed", "ignored") and not include_closed:
            continue
        people, left = [], set(still(w))
        for e, p in w["people"].items():
            if p.get("off"):                                 # 那封不发了，不列
                continue
            state = _sent_state(st, w, p)
            people.append({"email": e, "name": p.get("name"), "label": p.get("label"), "replied_at": p.get("replied_at"),
                           "ignored": bool(p.get("ignored")),
                           "reply_msg": p.get("reply_msg"), "files": p.get("files") or [],
                           "sent": state == "sent", "gone": state == "gone", "reminded_at": p.get("reminded_at"),
                           "said_at": p.get("said_at"), "said_msg": p.get("said_msg"), "bounced": p.get("bounced"), "by": p.get("by"), "times": len(p.get("mails") or []),
                           "covered": e not in left and not p.get("replied_at") and not p.get("ignored")})
        if not people and w["people"]:
            continue
        people.sort(key=lambda x: (bool(x["replied_at"]), x["label"] or "", x["name"] or ""))
        done = sum(1 for p in people if p["replied_at"])
        waiting = sum(1 for p in people if p["email"] in left and p["sent"])
        dl = w.get("deadline")
        over = bool(dl and dt.datetime.fromisoformat(dl[:19]) < now and waiting)
        out.append({"msg_id": w["msg_id"], "subject": w["subject"], "created": w["created"], "deadline": dl,
                    "overdue": over, "people": people, "replied": done, "total": len(people), "waiting": waiting,
                    "unsent": sum(1 for p in people if not p["sent"] and p["email"] in left), "left": len(left),
                    "collect": bool(w.get("collect")), "need": bool((w.get("collect") or {}).get("need")), "merge_err": w.get("merge_err"),
                    "status": w.get("status", "open"), "merged": w.get("merged"), "kind": w.get("kind", "tool"),
                    "sent_id": w.get("sent_id"), "reason": w.get("reason", "")})
    out.sort(key=lambda x: (not x["left"], not x["overdue"], x["deadline"] or "9", x["created"]))
    return out


def remind_preview(msg_id):
    """催办邮件的内容（收件人 = 还没回复的人）。只生成内容，不存草稿：界面里你看过、改过，再决定存草稿或发送。"""
    st = engine.load_state()
    w = (st.get("waits") or {}).get(str(msg_id))
    if not w:
        raise ValueError("找不到这条等待记录")
    left = [(e, w["people"][e]) for e in still(w) if _sent_state(st, w, w["people"][e]) == "sent"]
    if left and all(p.get("bounced") for _, p in left):
        raise ValueError("给 " + "、".join(p.get("name") or e for e, p in left) + " 的邮件没有送到，先在「联系人」里检查一下邮箱")
    left = [x for x in left if not x[1].get("bounced")]
    if not left:
        raise ValueError("没有需要催办的人（都已回复，或者草稿还没发出）")
    names = "、".join(p.get("name") or e for e, p in left)
    subj = clean_subject(w["subject"])
    dl = ""
    if w.get("deadline"):
        d = dt.datetime.fromisoformat(w["deadline"])
        dl = f"截止时间是{d.month}月{d.day}日，"
    need = (w.get("collect") or {}).get("need")
    body = f"{names}，你好：\n关于《{subj}》，还没有收到你" + (f"填好的表。{dl}麻烦填好后直接回复这封邮件，把表带上" if need else f"的反馈。{dl}麻烦尽快回复") + "，有问题随时沟通。\n谢谢！"
    return {"to": [e for e, _ in left], "subject": f"催办：{subj}", "body": body}


def mark_reminded(msg_id, to, draft_ids=None):
    """你在界面里把催办存成草稿后调用：记下催过谁、什么时候。"""
    with engine._lock:
        st = engine.load_state()
        w = (st.get("waits") or {}).get(str(msg_id))
        if not w:
            return False
        for e in to or []:
            if e in w["people"]:
                w["people"][e]["reminded_at"] = engine.now().isoformat()
        engine.save_state(st)
    # 每封催办草稿各记一条（以前把几个草稿 id 用逗号拼成一个，会让「草稿发出没有」的检查整批失败）
    for did in [str(x) for x in draft_ids or [] if str(x).strip()] or [""]:
        engine.record_action(msg_id, {"type": "remind", "to": list(to or []), "cc": [], "draft_id": did, "subject": "催办"})
    engine.log(f"已存催办草稿（未发送）：{msg_id} -> {to}")
    return True


def set_status(msg_id, status):
    if status not in ("open", "closed", "ignored"):
        raise ValueError("状态不对，请刷新页面后重试")
    with engine._lock:
        st = engine.load_state()
        w = (st.get("waits") or {}).get(str(msg_id))
        if not w:
            return False
        w["status"] = status
        engine.save_state(st)
    return True


def late(st):
    """首页要提醒催办的：过了截止还没回，和「等待回复」页同一口径。三天内催过的、点过「不再提醒」的不算；改了截止时间会重新提醒。"""
    recent = (engine.now() - dt.timedelta(days=3)).isoformat()
    raw = st.get("waits") or {}
    out = []
    for w in view(st):
        left = [p for p in w["people"] if not p["replied_at"] and p["sent"] and not p["ignored"] and not p["covered"]]
        if w["status"] == "open" and w["overdue"] and (raw.get(str(w["msg_id"])) or {}).get("late_ack") != w["deadline"] and any((p["reminded_at"] or "") < recent for p in left):
            out.append(w)
    return out


def ack(ids):
    """首页不再提醒这几件；它们还留在「等待回复」里。"""
    with engine._lock:
        st = engine.load_state()
        hit = [w for w in (st.get("waits") or {}).values() if str(w["msg_id"]) in {str(i) for i in ids}]
        for w in hit:
            w["late_ack"] = w.get("deadline")
        engine.save_state(st)
    return True


def set_deadline(msg_id, deadline):
    if deadline:                                 # 存进一个不对的日期，跟进页以后每次都打不开
        try:
            deadline = dt.datetime.fromisoformat(str(deadline)[:19]).isoformat(timespec="seconds")
        except ValueError:
            raise ValueError("截止时间写得不对")
    with engine._lock:
        st = engine.load_state()
        w = (st.get("waits") or {}).get(str(msg_id))
        if not w:
            return False
        w["deadline"] = deadline or None
        engine.save_state(st)
    return True


def mark_replied(msg_id, email, replied=True):
    """手动打勾 / 取消（比如对方电话里回复了）。"""
    with engine._lock:
        st = engine.load_state()
        p = ((st.get("waits") or {}).get(str(msg_id)) or {}).get("people", {}).get(email.lower())
        if not p:
            return False
        p["replied_at"] = engine.now().isoformat()[:19] if replied else None
        if not replied:
            p["reply_msg"], p["files"], p["mails"] = None, [], []
        engine.save_state(st)
    return True

# ---------------- 发出的邮件：判断要不要等对方回复 ----------------
ASK_RE = re.compile(r"(请|烦请|麻烦|务必|尽快|及时|辛苦)[^。！!\n]{0,12}(反馈|回复|回传|确认|提交|上报|报送|填写|告知|提供|补充|核对|回执)"
                    r"|请于|请在[^。\n]{0,10}前|截止|盼复|待.{0,4}确认|收到请回复|是否可以|能否|可否|[？?]")
NO_ASK_RE = re.compile(r"(无需|不用|不必)(回复|反馈)|仅供参考|供参考|知悉即可|供知悉|请知悉$")


# 没写期限时，只有明说「回我一封」的才自动等。随口一问、转给别人看看的不算，想等可以写信时勾「追踪回复」
STRONG_RE = re.compile(r"收到请回复|请(?:各位|大家)?回复|盼复|请(?:书面|邮件)(?:回复|反馈|确认)|等(?:你|您|大家)的?(?:回复|反馈)|(?:look(?:ing)? forward to|awaiting|wait(?:ing)? for) your (?:reply|response|feedback)|please (?:reply|confirm)", re.I)


def _examples():
    """你以前对「等待回复」的取舍：忽略过的和真等到了的，给 AI 当例子。"""
    ws = [w for w in (engine.load_state().get("waits") or {}).values() if w.get("kind") == "sent"]
    no = [w["subject"][:40] for w in ws if w.get("status") == "ignored"][-8:]
    yes = [w["subject"][:40] for w in ws if any(p.get("replied_at") for p in w["people"].values())][-5:]
    return (f"\n我以前觉得不用等的：{'；'.join(no)}" if no else "") + (f"\n我以前确实在等的：{'；'.join(yes)}" if yes else "")


def needs_reply(subject, body, ref=None, cfg=None):
    """发出去的邮件要不要等对方回复：返回 (是否追踪, 截止时间 ISO 或 None, 依据)。
    规则先判断；开着 AI 时让 AI 复核（AI 出错就用规则的结果）。宁可少记，不把随口一问都记成待跟进。"""
    from .analyzer import strip_quoted
    from .dates import find_deadline
    text = strip_quoted(body or "")[:2000]
    ref = ref or engine.now()
    dl, dl_txt = find_deadline(text, ref)
    if NO_ASK_RE.search(text):
        return False, None, "正文写了不需要回复"
    m = ASK_RE.search(text)
    strong = STRONG_RE.search(text)
    track = bool(dl and m or strong)
    m = strong or m
    reason = f"正文里有「{(m.group(0) if m else dl_txt)[:12]}」" if track else ""
    try:
        from . import llm
        ai = engine.ai_conf(cfg or engine.load_config())
        if llm.ready(ai) and text.strip():
            prompt = ("下面是我发出去的一封邮件。判断我是否在等对方「回信」：要求对方反馈结果、确认、提交材料或数据、回答问题，"
                      "也就是对方需要回一封邮件给我的。只是通知、转发资料、告知结果，或者布置任务让对方去做、但没要求回信告诉我的，都不算。"
                      "只输出 JSON："
                      '{"track": true/false, "deadline": "YYYY-MM-DD HH:MM 或 null", "reason": "10 字以内"}\n\n'
                      f"今天是 {ref:%Y-%m-%d}。{_examples()}\n主题：{subject}\n正文：\n{text[:1500]}")
            j = llm.ask_json(ai, prompt, max_tokens=6000)
            if isinstance(j.get("track"), bool):
                track = j["track"] and bool(strong or dl or (j.get("deadline") or "null") != "null")
                reason = "AI：" + str(j.get("reason") or "")[:20] if track else ""
                if track:
                    dl = dates.ai_time(j.get("deadline")) or dl
    except Exception as e:
        engine.log(f"AI 判断是否等回复失败，用规则结果：{e}")
    return track, (dl.isoformat() if (track and dl) else None), reason


def _link_new_mail(st, m, tos):
    """发出的这封是不是本系统存的草稿（主题可能在 Outlook 里改过）：收件人完全一样、存草稿后 7 天内发出、还没对上过。
    对上了就记下实际发出的主题，追踪记录也换成这个主题。"""
    if not tos:
        return False
    t = m.get("time") or ""
    best = None
    for did, nm in (st.get("new_mails") or {}).items():
        if nm.get("sent_id") or nm.get("off") or frozenset(x.lower() for x in nm.get("to") or []) != tos:
            continue
        nt = nm.get("time") or ""
        if not nt or not (nt[:19] <= t[:19]) or (dt.datetime.fromisoformat(t[:19]) - dt.datetime.fromisoformat(nt[:19])).days > 7:
            continue
        if best is None or nt > best[1].get("time", ""):
            best = (did, nm)
    if not best:
        return False
    did, nm = best
    nm["sent_id"], nm["sent_subject"] = m["id"], m["subject"]
    if nm.pop("gone", None):
        nm.update(sent=True, sent_time=m["time"])
    for w in (st.get("waits") or {}).values():
        if w.get("kind") == "new" and not w.get("sent_id") and any(p.get("draft_id") == did for p in (w.get("people") or {}).values()):
            w["sent_id"] = m["id"]
            for p in w["people"].values():
                if p.get("draft_id") == did:
                    p["subject"] = m["subject"]
            if len({p.get("draft_id") for p in w["people"].values()}) > 1:
                continue                               # 每人一封、主题各不一样的：各记各的
            if _core(w.get("sent_subject")) != _core(m["subject"]):
                w["draft_subject"] = w.get("sent_subject")
                w["subject"] = w["sent_subject"] = m["subject"]
    return True


def track_sent(st, sent_msgs, cfg):
    """扫描到的、我发出去的新邮件：需要对方回复的，自动加入「等待回复」（st 已加锁；sent_msgs 已带判断结果）。"""
    from . import accounts
    me = accounts.mine(cfg)
    seen = st.setdefault("sent_seen", [])
    seen_set = set(seen)
    names = {(x.get("email") or "").lower(): x.get("name") or "" for x in cfg.get("directory") or []}
    # 本系统写的草稿（不管有没有勾追踪）按你在窗口里的选择来，不在这里重复判断
    tool_sent = []
    for rec in st["messages"].values():
        for a in rec.get("actions") or []:
            cores = {c for c in (_core(a.get("subject")), _core(rec.get("subject"))) if c}
            tool_sent.append((cores, frozenset(x.lower() for x in a.get("to") or [])))
    for nm in (st.get("new_mails") or {}).values():          # 在本系统写的新邮件：按你写信时的选择
        tool_sent.append(({_core(nm.get("subject"))} - {""}, frozenset(x.lower() for x in nm.get("to") or [])))
    n = 0
    for m in sent_msgs:
        if m["id"] in seen_set:
            continue
        seen.append(m["id"])
        to = [e for e in (m.get("to") or []) if e and e.lower() not in me]
        if not to or not m.get("_track"):
            continue
        subj, tos = _norm(m["subject"]), frozenset(e.lower() for e in m.get("to") or [])
        if _link_new_mail(st, m, tos):
            continue                                   # 本系统写的草稿，在 Outlook 里改了主题才发出：认作同一封，不重复追踪
        if any(t == tos and any(c in subj for c in cores) for cores, t in tool_sent):
            continue                                   # 本系统写的草稿：按你在窗口里的选择
        key = "s" + m["id"]
        if key in st.setdefault("waits", {}):
            continue
        st["waits"][key] = {"msg_id": key, "sent_id": m["id"], "kind": "sent", "subject": m["subject"],
                            "sent_subject": m["subject"], "created": m["time"], "deadline": m.get("_deadline"),
                            "status": "open", "reason": m.get("_reason", ""), "people": {
                                e.lower(): {"name": names.get(e.lower()) or e.split("@")[0], "label": "", "replied_at": None,
                                            "reply_msg": None, "files": [], "asked_at": m["time"]} for e in to}}
        n += 1
    st["sent_seen"] = seen[-3000:]
    return n


def ignore_person(msg_id, email, on=True):
    """「不用等他」：这个人不再算在未回复里。"""
    with engine._lock:
        st = engine.load_state()
        p = ((st.get("waits") or {}).get(str(msg_id)) or {}).get("people", {}).get(email.lower())
        if not p:
            return False
        p["ignored"] = bool(on)
        engine.save_state(st)
    return True
