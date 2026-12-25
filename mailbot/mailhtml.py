"""把 Outlook 里邮件的 HTML 正文整理成可以安全显示的样子：

- 只读（AppleScript 读 content，不改邮件）；
- 只保留排版用的标签（段落、换行、表格、列表、加粗……），去掉所有脚本、样式、事件、图片、外链以外的属性；
- 到「原始邮件 / 发件人：…发送时间：」处切开：上面是这一封，下面是引用的历史邮件（界面里默认折叠）。
"""
import html as _html
import re
from html.parser import HTMLParser

from . import markup
from .analyzer import HEADER_NEXT, HEADER_START, QUOTE_MARKERS

KEEP = {"p", "br", "div", "span", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "b", "strong", "i", "em", "u",
        "ul", "ol", "li", "a", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "blockquote", "pre", "font", "sup", "sub", "caption"}
VOID = {"br", "hr"}
DROP_VOID = {"meta", "link", "img", "embed", "base", "input", "col", "area", "source", "wbr"}
DROP = {"script", "style", "head", "title", "meta", "link", "xml", "o:p", "noscript", "iframe", "object", "embed", "svg", "img"}
BLOCK = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "table", "blockquote"}
QUOTE_RE = [re.compile(p, re.I) for p in QUOTE_MARKERS]


def _look(tag, d):
    """写信的人特意标出来的：标黄、标红、缩进。只认出有没有、几级，原来的样式一概不带。"""
    css = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in (d.get("style") or "").split(";")) if v}
    if tag in ("span", "b", "strong", "i", "em", "u"):
        bg, ink = css.get("mso-highlight") or css.get("background-color") or css.get("background") or "", css.get("color") or d.get("color") or ""
        c = [k for k, on in (("hl", bg and (markup._paint(bg) or markup._YELLOW.search(bg))), ("rtr", ink and markup._red(ink))) if on]
        return f' class="{" ".join(c)}"' if c else ""
    if tag in ("p", "div"):
        m = (css.get("margin") or "").split()
        left = markup._pt(css["margin-left"]) if "margin-left" in css else markup._pt(m[3]) if len(m) == 4 else 0
        n = min(6, round((left + min(0, markup._pt(css.get("text-indent")))) / 21)) if left else 0
        return f' data-l="{n}"' if n > 0 else ""
    return ""


class _San(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.skip = [], [], 0
        self.cut = None            # 历史邮件开始的位置（out 里的下标）
        self.line = ""             # 当前这一行的纯文本（用来认「发件人：」）
        self.pending_hdr = None    # 看到「发件人：」时记下位置，下一行是「发送时间：」才算引用

    def _newline(self):
        ln = self.line.strip()
        if ln and self.cut is None:
            if self.pending_hdr is not None and HEADER_NEXT.search(ln):
                self.cut = self.pending_hdr
            elif any(r.search(ln) for r in QUOTE_RE):
                self.cut = self.mark
            self.pending_hdr = self.mark if HEADER_START.search(ln) else None
        if ln:
            self.line = ""
        self.mark = len(self.out)

    mark = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_VOID:
            return
        if tag in DROP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in BLOCK:
            self._newline()
        if tag not in KEEP:
            return
        if tag == "font":
            tag = "span"
        a = ""
        d = dict(attrs)
        if tag in ("td", "th"):
            for k in ("colspan", "rowspan"):
                v = (d.get(k) or "").strip()
                if v.isdigit() and int(v) < 100:
                    a += f' {k}="{v}"'
        if tag == "a":
            href = (d.get("href") or "").strip()
            if re.match(r"(?i)^(https?:|mailto:)", href):
                a = f' href="{_html.escape(href, quote=True)}" target="_blank" rel="noopener noreferrer"'
        if tag in VOID:
            self.out.append(f"<{tag}>")
            return
        a += _look(tag, d)
        self.out.append(f"<{tag}{a}>")
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() in VOID and not self.skip:
            self._newline()
            self.out.append(f"<{tag.lower()}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_VOID:
            return
        if tag in DROP:
            if self.skip:
                self.skip -= 1
            return
        if self.skip:
            return
        if tag == "font":
            tag = "span"
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break
        if tag in BLOCK:
            self._newline()

    def handle_data(self, data):
        if self.skip:
            return
        self.line += data
        self.out.append(_html.escape(data, quote=False))

    def result(self):
        self._newline()
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return self.out


def _tidy(s):
    s = re.sub(r"(?:\s|&nbsp;|\xa0)+(?=</)", "", s)
    s = re.sub(r"<(p|div|span|b|strong|i|em|u)>\s*</\1>", "", s)          # 空段落
    s = re.sub(r"(<br>\s*){3,}", "<br><br>", s)
    for _ in range(3):
        s = re.sub(r"<(p|div)>\s*(<br>\s*)*</\1>", "", s)
    return s.strip()


def clip(s, most):
    """太长的只显示前面一段：在一行或一段的末尾断开，并写明后面还有，不能悄悄少一截。"""
    if len(s) <= most:
        return s
    ends = [m.end() for m in re.finditer(r"</(?:tr|p|div|li|table)>|<br>", s[:most])]
    return s[:ends[-1] if ends else s.rfind("<", 0, most)] + '</table><p><b>（这封邮件太长，后面的没有显示，请在邮箱里打开看全文）</b></p>'


def sanitize(raw, max_len=markup.TOO_LONG):
    """返回 {"html": 这一封, "quote": 历史邮件（可能为空）}。"""
    p = _San()
    try:
        p.feed(markup.bare(raw)[:max_len])
        p.close()
    except Exception:
        pass
    out = p.result()
    if p.cut is not None and p.cut > 0:
        main, quote = out[:p.cut], out[p.cut:]
    else:
        main, quote = out, []
    main_s = _tidy("".join(main))
    # 前半段可能有没闭合的标签：交给浏览器容错；后半段开头的孤立闭合标签去掉
    quote_s = _tidy(re.sub(r"^(\s*</[a-z0-9]+>)+", "", "".join(quote)))
    return {"html": main_s, "quote": quote_s}
