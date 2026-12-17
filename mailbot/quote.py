"""转发、回复时正文下方的原邮件：和邮件软件自己转发的一样。

- 完整的邮件头（发件人、发送时间、收件人、抄送、主题）；
- 原邮件的正文原样带上：字体、颜色、表格、更早的往来记录都不变；
- 正文里的图片一起带上（inline 交给邮箱模块放进草稿）；
- 去掉脚本和会影响新正文的整页样式。
"""
import html as _html
import os
import re

from . import engine, mail

MARK = "divRplyFwdMsg"        # 各家 Outlook 通用的「原邮件从这里开始」标记，改草稿时靠它原样保留下面的内容
_IMG = re.compile(r"(?is)<img\b[^>]*?\bsrc\s*=\s*[\"']?cid:([^\"'\s>]+)[^>]*>")


def _clean(raw):
    """(样式, 正文)：去掉脚本、事件、VML 和整页设置。"""
    raw = re.sub(r"(?is)<(script|iframe|object|embed|form|title)\b.*?</\1\s*>", "", raw or "")
    raw = re.sub(r"(?is)<!--\[if[^\]]*\]>(?:(?!<!\[endif\]).)*<!\[endif\]-->", "", raw)      # 只给旧软件看的部分
    css = "\n".join(re.sub(r"<!--|-->", "", x) for x in re.findall(r"(?is)<style\b[^>]*>(.*?)</style\s*>", raw))
    raw = re.sub(r"(?is)<style\b.*?</style\s*>|<head\b.*?</head\s*>", "", raw)
    m = re.search(r"(?is)<body\b[^>]*>(.*)", raw)
    body = re.sub(r"(?is)</?(html|body|meta|link|base)\b[^>]*>|<!doctype[^>]*>", "", m.group(1) if m else raw)
    body = re.sub(r"(?is)(<[a-z][^>]*?)\s+on[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", r"\1", body)
    body = re.sub(r"(?is)(href\s*=\s*[\"']?)\s*javascript:[^\"'\s>]*", r"\1#", body)
    css = re.sub(r"(?s)/\*.*?\*/", "", css)
    css = re.sub(r"(?is)(?:^|(?<=\}))\s*(?:html|body|\*)\s*\{[^}]*\}", "", css)              # 会改到新写的正文
    css = re.sub(r"(?i)[^{};]*expression\([^;}]*|@import[^;]*;", "", css)
    return css.strip(), body.strip()


def _people(email_id, rec):
    """收件人、抄送：[(姓名, 邮箱)]。"""
    try:
        return mail.header_people(email_id)
    except Exception:
        pass
    try:
        to, cc = mail.get_recipients(email_id)
    except Exception:
        return [], []
    names = {x["email"]: x["name"] for x in engine.load_config().get("directory", []) if x.get("email")}
    return [(names.get(e.lower(), ""), e) for e in to], [(names.get(e.lower(), ""), e) for e in cc]


def _who(lst):
    out = []
    for n, e in lst:
        n = re.sub(r"\s+", " ", n or "").strip()
        out.append(_html.escape(f"{n} <{e}>" if n and n.lower() != e.lower() else e))
    return "; ".join(out)


def build(email_id, rec, fallback=""):
    """返回 (加在正文后面的 HTML, 正文里的图片 [(cid, 文件路径)])。fallback：读不到原格式时用的纯文本。"""
    try:
        css, body = _clean(mail.read_html(email_id))
    except Exception as e:
        engine.log(f"读取原邮件格式失败，改用纯文本：{e}")
        css, body = "", ""
    if not re.sub(r"(?s)<(?!img)[^>]+>|&nbsp;|\s", "", body):
        body = engine.text_to_html(fallback)
    inline, cids = [], list(dict.fromkeys(_IMG.findall(body)))
    if cids:
        d = os.path.join(engine.DATA, "attachments", str(email_id), "正文图片")
        try:
            got = mail.inline_images(email_id, cids, d)
            inline = [(c, got[c]) for c in cids if c in got]
        except Exception as e:
            engine.log(f"读取正文图片失败：{e}")
    to, cc = _people(email_id, rec)
    t = (rec.get("time") or "").replace("T", " ")
    m = re.match(r"(\d+)-(\d+)-(\d+) (\d+:\d+)", t)
    when = f"{m.group(1)}年{int(m.group(2))}月{int(m.group(3))}日 {m.group(4)}" if m else t[:16]
    rows = [("发件人", _who([(rec.get("sender_name", ""), rec.get("sender", ""))])), ("发送时间", when), ("收件人", _who(to)),
            ("抄送", _who(cc)), ("主题", _html.escape(rec.get("subject", "")))]
    font = "font-family:等线,DengXian,\"PingFang SC\",\"Microsoft YaHei\",sans-serif;font-size:11pt;color:#000".replace('"', "'")
    head = "<br>".join(f"<b>{k}:</b> {v}" for k, v in rows if v)
    return ((f"<style>{css}</style>" if css else "") + "<br>"
            + f"<div id=\"{MARK}\" style=\"border:none;border-top:solid #B5C4DF 1.0pt;padding:8px 0 0 0\">"
            + f"<p style=\"margin:0;line-height:1.5;{font}\">{head}</p></div><br><div>{body}</div>"), inline


def keep(raw):
    """从一封草稿里取出下面引用的原邮件（原格式）；没有标记的返回空。"""
    i = re.search(rf"(?i)<div\b[^>]*\bid\s*=\s*[\"']?(?:x_)*{MARK}\b", raw or "")
    if not i:
        return ""
    css = "".join(re.findall(r"(?is)<style\b[^>]*>.*?</style\s*>", raw[:i.start()]))
    return css + "<br>" + re.sub(r"(?is)</(body|html)\s*>", "", raw[i.start():])


def place_holder(html, names):
    """邮箱模块没法把图片放回正文原来的位置时：原位置写明看哪个附件。names: {cid: 附件名}"""
    def f(m):
        n = names.get(m.group(1))
        return f"<span style=\"color:#777\">［图片见附件：{_html.escape(n)}］</span>" if n else ""
    return _IMG.sub(f, html)
