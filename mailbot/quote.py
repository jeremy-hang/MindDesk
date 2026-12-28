"""转发、回复时正文下方的原邮件：和邮件软件自己转发的一样。

- 完整的邮件头（发件人、发送时间、收件人、抄送、主题）；
- 原邮件的正文原样带上：字体、颜色、表格、更早的往来记录都不变（样式写到每个标签上，见 keepstyle.py）；
- 对方自己没写什么、直接转来的：下面那一封写的就是原文，{原文}、表格都从那里取；
- 不带原邮件（转达）：只有你写的话，加上原文里的表格，表格的样子不变；模板里可以用 {原文}、{表格} 指定放哪儿；
- 正文里的图片一起带上（inline 交给邮箱模块放进草稿）；
- 去掉脚本和会影响新正文的整页样式。
"""
import html as _html
import os
import re

from . import bodytable, engine, keepstyle, mail, markup

MARK = "divRplyFwdMsg"        # 各家 Outlook 通用的「原邮件从这里开始」标记，改草稿时靠它原样保留下面的内容
KEEP = "mdKeepBlock"          # 转达时放进正文的原文、表格：改草稿时按原样式放回去
_IMG = re.compile(r"(?is)<img\b[^>]*?\bsrc\s*=\s*[\"']?cid:([^\"'\s>]+)[^>]*>")


def unshell(raw):
    """去掉网页外壳（html、head、body 这些），里面的内容和样式一个字不少。
    Outlook 的签名自带一整套外壳，拼在正文后面就成了「正文 + <html><body>签名」：只认 body 里面的，会把前面的正文丢掉。"""
    raw = re.sub(r"(?is)<!doctype[^>]*>|<title\b.*?</title\s*>", "", raw or "")
    raw = re.sub(r"(?is)<head\b[^>]*>(.*?)(?:</head\s*>|(?=<body\b))", lambda m: "".join(re.findall(r"(?is)<style\b.*?</style\s*>", m[1])), raw)
    raw = re.sub(r"(?is)<body\b[^>]*?\sstyle\s*=\s*(\"[^\"]*\"|'[^']*')[^>]*>(.*?)(?=</body|<body\b|\Z)", r"<div style=\1>\2</div>", raw)
    return re.sub(r"(?is)</?(html|body|meta|link|base)\b[^>]*>", "", raw).strip()


def _clean(raw):
    """(样式, 正文, 整页默认的字体等)：去掉脚本、事件、VML 和整页设置。"""
    raw = re.sub(r"(?is)<(script|iframe|object|embed|form|title)\b.*?</\1\s*>", "", raw or "")
    raw = markup.bare(raw)                                                                  # 注释、只给旧软件看的部分
    css = "\n".join(re.sub(r"<!--|-->", "", x) for x in re.findall(r"(?is)<style\b[^>]*>(.*?)</style\s*>", raw))
    page = re.search(r"(?is)<body\b[^>]*?\sstyle\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", raw)
    base = {k: v for w, _, p, d in keepstyle.rules(css) if len(p) == 1 and p[0][0] in ("body", "html", "*") and not p[0][1] and not p[0][2] for k, v in d}
    base.update(keepstyle._decls((page[1] or page[2] or "") if page else ""))
    raw = re.sub(r"(?is)<style\b.*?</style\s*>|<head\b.*?(?:</head\s*>|(?=<body\b))", "", raw)
    body = re.sub(r"(?is)</?(html|body|meta|link|base)\b[^>]*>|<!doctype[^>]*>", "", raw)      # 不能只取 body 里面的，见 unshell
    body = re.sub(r"(?is)(<[a-z][^>]*?)\s+on[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", r"\1", body)
    body = re.sub(r"(?is)(href\s*=\s*[\"']?)\s*javascript:[^\"'\s>]*", r"\1#", body)
    css = re.sub(r"(?s)/\*.*?\*/", "", css)
    css = re.sub(r"(?is)(?:^|(?<=\}))\s*(?:html|body|\*)\s*\{[^}]*\}", "", css)              # 会改到新写的正文
    css = re.sub(r"(?i)[^{};]*expression\([^;}]*|@import[^;]*;", "", css)
    return css.strip(), body.strip(), base


def _load(email_id, fallback="", raw=None, subject=None):
    """原邮件的正文，样式都写到位：{"html", "main", "tables"}。读不到原格式时用纯文本。subject 不给就去邮件记录里取。"""
    if subject is None:
        subject = (engine.load_state()["messages"].get(str(email_id)) or {}).get("subject") or ""
    try:
        css, body, base = _clean(mail.read_html(email_id) if raw is None else raw)
    except Exception as e:
        engine.log(f"读取原邮件格式失败，改用纯文本：{e}")
        css, body, base = "", "", {}
    if not re.sub(r"(?s)<(?!img)[^>]+>|&nbsp;|\s", "", body):
        body = markup.to_html(fallback, rich=False)          # 别人写的原文，照字面放
    try:
        return keepstyle.keep(css, body, base, subject), css
    except Exception as e:                                 # 写法太怪、整理不了的：原样带上，不能因此转不出去
        engine.log(f"原邮件的样式没能写到标签上，按原来的写法带上：{e}")
        return {"html": body, "main": body, "tables": []}, css


def _images(email_id, html):
    """html 里用到的图片：[(cid, 文件路径)]。"""
    cids = list(dict.fromkeys(_IMG.findall(html)))
    if not cids:
        return []
    d = os.path.join(engine.DATA, "attachments", str(email_id), "正文图片")
    try:
        got = mail.inline_images(email_id, cids, d)
        return [(c, got[c]) for c in cids if c in got]
    except Exception as e:
        engine.log(f"读取正文图片失败：{e}")
        return []


def tables(email_id, raw=None, subject=None):
    """原文里的数据表（只算这一封写的和他直接转来的，不算更早的历史邮件），转达时原样带上。"""
    return _load(email_id, raw=raw, subject=subject)[0]["tables"]


SLOT = re.compile(r"\{(原文|表格)\}")


def plain(text):
    """下面已经附上完整原邮件时，正文里的 {原文}、{表格} 去掉，不放第二遍。"""
    return re.sub(r"\n?[ \t]*\{(原文|表格)\}", "", text or "")


def relay(email_id, text, fallback="", with_tables=True):
    """不带原邮件的转发（转达）：你写的话 + 原文里的表格。返回 (HTML, 图片)。
    text 里写了 {原文} 就在那里放原文（不含发件人那几行和历史邮件），写了 {表格} 就放表格；都没写，表格跟在最后。"""
    k = None
    if SLOT.search(text or "") or with_tables:
        k = _load(email_id, fallback)[0]
    parts = SLOT.split(text or "")
    gap = f"<div id=\"{KEEP}\" style=\"margin:10px 0\">{{}}</div>"
    out, used = "", False
    for n, x in enumerate(parts):
        if n % 2:
            used = True
            out += gap.format(k["main"]) if x == "原文" else "".join(gap.format(t) for t in k["tables"])
        elif x.strip():
            out += engine.text_to_html(x)
    if not used and with_tables:
        out += "".join(gap.format(t) for t in k["tables"])
    return out, _images(email_id, out)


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
    k, css = _load(email_id, fallback)
    body = k["html"]
    inline = _images(email_id, body)
    # 样式已经写到每个标签上了。样式表里只留带 class 的：只写标签名的（p、table）会改到上面新写的正文和签名
    css = re.sub(r"([^{}]+)\{[^{}]*\}", lambda m: m[0] if re.search(r"[.#@:]", m[1]) else "", css) if not re.search(r"@media", css) else ""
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


def _block_end(h, i, tag):
    """从 i 处的开始标签，找到和它配对的结束位置。"""
    n = 0
    for m in re.finditer(rf"(?i)<(/?){tag}\b[^>]*>", h[i:]):
        n += -1 if m[1] else 1
        if n == 0:
            return i + m.end()
    return len(h)


def parts(raw):
    """草稿正文里要按原样式留着的几块（转达带的原文、表格，也包括自己在邮箱里贴的表格）。
    返回 (正文 HTML，这几块换成了 {保留内容1} 这样的占位, [每一块的 HTML])。改草稿只能改文字，不能把表格变成一堆字。"""
    css, body, base = _clean(raw)
    h, out, blocks, at = keepstyle.keep(css, body, base)["main"], "", [], 0
    for m in re.finditer(rf"(?i)<div\b[^>]*\bid\s*=\s*[\"']?(?:x_)*(?:{KEEP}|{bodytable.MARK})\b[^>]*>|<table\b[^>]*>", h):
        if m.start() < at:
            continue
        div = m[0][:4].lower() == "<div"
        end = _block_end(h, m.start(), "div" if div else "table")
        x = h[m.start():end]
        if not div and not (keepstyle._is_table(x) or keepstyle._inner(x, {})):
            continue
        blocks.append(x)
        out += h[at:m.start()] + f"<p>{{保留内容{len(blocks)}}}</p>"
        at = end
    return out + h[at:], blocks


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
