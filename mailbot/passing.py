"""转发：原邮件的附件和表格一样都不能少。

- 有人在「写邮件」或 AI 助理里说「把某某那封转发给谁」：那里写的是一封新邮件，带不了原附件和原表格，AI 只能把表格抄成几行字。
  所以先认出这是转发哪一封（find），改走真正的转发；
- 真有没带上的（附件从邮箱里取不出来、当成新邮件写了），写草稿时记下来（note），存草稿和发送前都写明是哪个（lost）。
"""
import re

from . import engine
from .analyzer import absent, clean_subject, is_pass, real_attachments

_SAY = re.compile(r"(?:转发|转给|转一下|转一份|转到|转出去|\bfwd?\b|\bforward\b)", re.I)
_NO = re.compile(r"(?:不要|不用|别|无需|不是|禁止|请勿|勿|让|请|叫|由|麻烦)(?:他们?|她们?|你们?|您|大家|各位|对方|再|直接)*(?:转发|转给|转到)")      # 「请他们转发给各组」是正文内容，不是让我转


def _core(s):
    return re.sub(r"[\W_]+", "", clean_subject(re.sub(r"^\s*转\s*[:：]", "", s or ""))).lower()


def wants(said):
    """他这句话是不是要转发一封收到的邮件。"""
    return bool(_SAY.search(_NO.sub("", said or "")))


def find(said, subject, refs=()):
    """写成新邮件的这一封，其实是在转发收到的哪一封；不是转发、或者说不准是哪一封，就是 None。refs：AI 写的时候照着的那几封的编号。"""
    if not (is_pass(subject) or wants(said)):
        return None
    ms = engine.load_state()["messages"]
    core = _core(subject)
    same = [m for m in ms.values() if len(core) >= 2 and _core(m.get("subject")) == core]
    if not same and wants(said):
        same = [ms[str(i)] for i in refs if str(i) in ms][:1]
    return max(same, key=lambda m: (bool(real_attachments(m.get("attachments") or [])), m.get("time") or ""), default=None)


def note(subject, files, html):
    """当成新邮件写的转发：原邮件有、这封里没有的。返回 [附件名或「正文里的表格」]。"""
    m = find("", subject)
    if not m:
        return []
    from . import quote
    out = absent(real_attachments(m.get("attachments") or []), list(files))
    try:
        if "<table" not in (html or "").lower() and quote.tables(m["id"]):
            out.append(TABLE)
    except Exception as e:
        engine.log(f"核对原邮件里有没有表格没做成：{e}")
    return out


TABLE = "正文里的表格"


def say(lost):
    """没带上的，用一句话说清楚。"""
    f = [x for x in lost if x != TABLE]
    return "原邮件" + "和".join((["的附件" + "".join(f"《{x}》" for x in f[:3]) + (f"等 {len(f)} 个" if len(f) > 3 else "")] if f else []) + ([TABLE] if TABLE in lost else [])) + "没有带上"


def lost(draft_id, files):
    """这封草稿写的时候少带的，你后来补上的不算。files：用到时才去取附件名。"""
    st, d = engine.load_state(), str(draft_id)
    rec = st["messages"].get((st.get("draft_index") or {}).get(d) or "") or {}
    got = ((st.get("new_mails") or {}).get(d) or {}).get("lost") or next((a.get("lost") for a in reversed(rec.get("actions") or []) if str(a.get("draft_id")) == d and a.get("lost")), None)
    if not got:
        return []
    left = absent([x for x in got if x != TABLE], files()) + [x for x in got if x == TABLE]
    return [say(left)] if left else []
