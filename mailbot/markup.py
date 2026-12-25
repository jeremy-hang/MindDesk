"""正文里的格式：邮件的 HTML ↔ 一种人和 AI 都能直接改的文字写法。整个项目只用这一套。

写法（没用到就是普通文字，发出来和以前完全一样）：
  **加粗**   ==标黄==   %%标红%%   行首「## 」是小标题   行首每两个空格往里缩一级
  | 列 | 列 |  一行一条，连着两行以上就是表格，第一行是表头
- read(邮件编号) / from_html：把以前的邮件读成这种写法，另外认出它用的字体、字号、标色、表头颜色（style）；
- to_html：写好的正文变成邮件 HTML；给了 style 就照那封的样子排。
"""
import html as _html
import re
from html.parser import HTMLParser

FONT = '"PingFang SC","Microsoft YaHei",微软雅黑,sans-serif'
HOWTO = """正文的格式写法（平常的邮件不用，照以前的格式写、或内容多要分层时才用）：**加粗**；==标黄==；%%标红%%；行首「## 」是小标题；行首每两个空格往里缩一级；
表格写成 | 列 | 列 |，一行一条，第一行是表头，不要写 |---| 这一行。除此之外不用别的 Markdown 符号；项目符号照原来的样子写（➢ ● 1. 一、 这些）。"""

# Word 的项目符号用的是符号字体，直接取文字会变成 Ø、l 这样的怪字母
_WING = {"Ø": "➢", "l": "●", "n": "■", "u": "◆", "ü": "✔", "v": "❖", "q": "❑", "§": "▪", "à": "➜", "F": "☞", "J": "☺", "·": "•", "²": "◇", "\uf0d8": "➢", "\uf06c": "●", "\uf06e": "■",
         "\uf075": "◆", "\uf0fc": "✔", "\uf076": "❖", "\uf071": "❑", "\uf0a7": "▪", "\uf0b7": "•", "\uf0e0": "➜", "\uf0b2": "◇"}
BULLET = re.compile(r"^(?:[➢➤●○•■□◆◇✔❖❑▪►▶★☆\-–—·*]\s*|[（(]?(?:\d{1,2}|[一二三四五六七八九十]{1,3}|[a-zA-Z①-⑳])[.、)）．]\s*|[①-⑳]\s*)(?=\S)")
_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_SEP = re.compile(r"^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$")
_URL = re.compile(r"https?://[^\s<>\"'，。；）】]+")


# ---------------- 文字 → 邮件 HTML ----------------
def _spans(text):
    """一行里的标记换成标签。网址里碰巧有 == 的不算。"""
    urls = []

    def hold(m):
        urls.append(m[0])
        return f"\x00{len(urls) - 1}\x00"
    t = _html.escape(_URL.sub(hold, text), quote=False)
    return t, urls


def _inline(text, style=None):
    t, urls = _spans(text)
    hl = (style or {}).get("hl") or "#ffff00"
    for mark, tag in (("**", "<b>{}</b>"), ("==", f'<span style="background:{hl}">{{}}</span>'), ("%%", '<span style="color:#d00000">{}</span>')):
        m = re.escape(mark)
        t = re.sub(rf"{m}(?=[^\s])((?:(?!{m}).)+?)(?<=[^\s]){m}", lambda x: tag.replace("{}", x[1]), t)
    return re.sub(r"\x00(\d+)\x00", lambda m: _html.escape(urls[int(m[1])], quote=False), t)


def clean_style(style):
    """样子是从邮件里读来的，会写进新邮件的 HTML：不认识的写法不要。"""
    return {k: v for k, v in (style or {}).items() if k in ("font", "size", "hl", "head_bg", "th_bg", "th_ink") and isinstance(v, str) and re.fullmatch(r"[\w #.\-一-鿿]{1,40}", v)}


def whole_line(text):
    """「一、**标题**」改成「**一、标题**」：整行都标了的，编号也算在里面，和人写的一样。"""
    return re.sub(r"(?m)^([ \t　]*)((?:[一二三四五六七八九十]{1,3}、|\d{1,2}[.、]|[（(][一二三四五六七八九十\d]{1,2}[)）])\s*)((?:\*\*|==|%%)+)((?:(?!\*\*|==|%%).)+)((?:\*\*|==|%%)+)[ \t]*$",
                  lambda m: f"{m[1]}{m[3]}{m[2]}{m[4]}{m[5]}" if len(m[3]) == len(m[5]) else m[0], text or "")


def is_rich(text):
    """正文里有没有用到格式写法。"""
    t = _URL.sub("", text or "")
    if any(re.search(rf"{m}(?=\S)[^\n]+?(?<=\S){m}", t) for m in (r"\*\*", "==", "%%")) or re.search(r"(?m)^## \S", t):
        return True
    rows = [bool(_ROW.match(l)) for l in t.split("\n")]
    return any(a and b for a, b in zip(rows, rows[1:])) or any(l.startswith("  ") and BULLET.match(l.strip()) for l in t.split("\n"))


def cells(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", _ROW.match(line)[1])]


def _table(rows, style):
    s, rows = style or {}, [cells(r) for r in rows if not _SEP.match(r)]
    n = max((len(r) for r in rows), default=0)
    out = ['<table cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin:4px 0 10px">']
    for i, r in enumerate(rows):
        tag, look = "td" if i else "th", f"border:1px solid #bfbfbf;padding:5px 10px;font-size:{s.get('size') or '14px'};font-family:{_css_font(s)};vertical-align:middle"
        if not i:
            look += f";text-align:center;background:{s.get('th_bg') or '#f0f2f5'};color:{s.get('th_ink') or '#222222'}"
        out.append("<tr>" + "".join(f"<{tag} style='{look}'>" + "<br>".join(_inline(x, s) for x in re.split(r"<br\s*/?>", c)) + f"</{tag}>" for c in r + [""] * (n - len(r))) + "</tr>")
    return "".join(out) + "</table>"


def _css_font(style):
    f = (style or {}).get("font")
    return f'"{f}",{FONT}' if f else FONT


def to_html(text, style=None, rich=True):
    """正文变成邮件 HTML。没用到格式写法的，排版和以前一样：段落之间一个正常间距。"""
    text = re.sub(r"[ \t]+\n", "\n", (text or "").replace("\r", "")).strip("\n").rstrip()
    s = clean_style(style)
    out, base = [], f"font-family:{_css_font(s)};font-size:{s.get('size') or '14px'};color:#222"
    if not rich or not is_rich(text):
        for p in re.split(r"\n\s*\n", text.strip()):
            if p.strip():
                out.append("<p style='margin:0 0 10px;line-height:1.7'>" + "<br>".join(_html.escape(l) for l in p.strip().split("\n")) + "</p>")
        return f"<div style='{base}'>" + "".join(out) + "</div>"
    for block in re.split(r"\n\s*\n", text):
        lines, i = block.split("\n"), 0
        while i < len(lines):
            j = i
            while j < len(lines) and _ROW.match(lines[j]):
                j += 1
            if j - i >= 2:
                out.append(_table(lines[i:j], s))
                i = j
                continue
            raw, i = lines[i], i + 1
            line = raw.strip()
            if not line:
                continue
            pad = (len(raw) - len(raw.lstrip(" "))) // 2 * 18
            gap = 10 if i == len(lines) else 3
            if line.startswith("## "):
                bg = f";background:{s['head_bg']};padding:3px 6px" if s.get("head_bg") else ""
                out.append(f"<p style='margin:{0 if len(out) == 0 else 6}px 0 {max(gap, 5)}px {pad}pt;line-height:1.7;font-size:{s.get('head_size') or s.get('size') or '15px'}{bg}'><b>{_inline(line[3:], s)}</b></p>")
                continue
            hang = 14 if BULLET.match(re.sub(r"^(?:\*\*|==|%%)+", "", line)) else 0
            out.append(f"<p style='margin:0 0 {gap}px {pad + hang}pt;line-height:1.7" + (f";text-indent:-{hang}pt" if hang else "") + f"'>{_inline(line, s)}</p>")
    return f"<div style='{base}'>" + "".join(out) + "</div>"


def plain(text):
    """去掉格式记号，只剩文字（比长短、核对数字、给别处当摘要用）。"""
    t = re.sub(r"(?m)^## ", "", text or "")
    for m in (r"\*\*", "==", "%%"):
        t = re.sub(rf"{m}(?=\S)([^\n]+?)(?<=\S){m}", r"\1", t)
    return t


# ---------------- 邮件 HTML → 文字 ----------------
TOO_LONG = 5_000_000         # 正文带大表格的邮件，网页格式常有一百多万字符；这里只防极端情况
_NOTE = re.compile(r"(?is)(<style\b[^>]*>.*?</style\s*>)|<!--(?:-?>|.*?--!?>)|<![^>]*>")


def bare(raw):
    """去掉网页里的注释和 Word 的条件标记，和浏览器的规则一样：<!-- 到 --> 是注释，别的 <!…> 到第一个 > 为止。
    凡是要解析邮件网页的地方都先过这一步：Python 自带的解析器遇到落单的 <![endif]-->，会一直吞到下一个 ]>，
    Word 写的信里只要有编号，前面的正文就整段没了。样式表里的注释不动。"""
    return _NOTE.sub(lambda m: m[1] or "", raw or "")


_YELLOW = re.compile(r"yellow|lime|aqua|cyan|turquoise|fuchsia|#(?:ff0|ffff[0-9a-f]{2}|fff2cc|ffe699|ffd966|ffc000|0ff|00ffff|0f0|00ff00)\b", re.I)


def _rgb(v):
    v = (v or "").strip().lower()
    m = re.search(r"#([0-9a-f]{6}|[0-9a-f]{3})\b", v)
    if m:
        h = m[1] if len(m[1]) == 6 else "".join(c * 2 for c in m[1])
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.search(r"rgba?\(\s*(\d+)\D+(\d+)\D+(\d+)", v)
    if m:
        return tuple(int(x) for x in m.groups())
    return {"red": (255, 0, 0), "yellow": (255, 255, 0), "white": (255, 255, 255), "black": (0, 0, 0), "lime": (0, 255, 0), "aqua": (0, 255, 255), "cyan": (0, 255, 255), "darkred": (139, 0, 0)}.get(v)


def _hex(c):
    return "#%02x%02x%02x" % c


def _red(v):
    c = _rgb(v)
    return bool(c and c[0] >= 170 and c[1] <= 70 and c[2] <= 70)


def _paint(v):
    """底色：白的、没颜色的不算。"""
    c = _rgb(v)
    return _hex(c) if c and min(c) < 246 else ""


def _pt(v):
    m = re.search(r"(-?[\d.]+)\s*(pt|px|cm|mm|in|em)?", v or "")
    return float(m[1]) * {"px": .75, "cm": 28.35, "mm": 2.835, "in": 72, "em": 11}.get(m[2], 1) if m else 0.0


class _Read(HTMLParser):
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "center"}
    SKIP = {"script", "style", "head", "title", "xml", "noscript", "iframe", "object", "svg"}
    VOID = {"br", "img", "meta", "link", "hr", "input", "col", "area", "base", "wbr", "source", "embed"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.st = [{"b": False, "hl": "", "red": False, "wing": False, "font": "", "size": 0.0, "at": 0.0, "bg": ""}]
        self.tags, self.skip = [], 0
        self.lines, self.runs, self.at, self.first, self.head, self.bg = [], [], 0.0, 0.0, 0, ""
        self.lists, self.tables, self.mark = [], [], ""
        self.fonts, self.sizes, self.hls, self.th, self.heads = {}, {}, {}, [], []

    # 一行结束
    def _flush(self, always=False):
        text = "".join(t for t, *_ in self.runs)
        if text.strip(" \xa0\t\n") or self.mark and always:
            self.lines.append({"runs": self.runs, "at": self.at + self.first, "head": self.head, "bg": self.bg, "mark": self.mark})
            self.mark = ""
        elif always and self.lines and self.lines[-1]:
            self.lines.append(None)                                  # 空行
        self.runs = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        d = {k.lower(): v or "" for k, v in attrs}
        css = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in d.get("style", "").split(";")) if v}
        if tag == "br":
            return self._flush(True)
        if tag in self.VOID:
            return
        s = dict(self.st[-1])
        if tag in ("b", "strong", "th", "h1", "h2", "h3", "h4") or re.match(r"bold|[6-9]00", css.get("font-weight", "")):
            s["b"] = tag != "th"
        elif re.match(r"normal|[1-5]00", css.get("font-weight", "")):
            s["b"] = False
        bg = css.get("mso-highlight") or css.get("background-color") or css.get("background") or d.get("bgcolor", "")
        if tag in ("span", "font", "b", "strong", "mark", "u", "i", "em"):
            if bg or tag == "mark":
                s["hl"] = _paint(bg) or ("#ffff00" if tag == "mark" or _YELLOW.search(bg) else "") or ""
        ink = css.get("color") or d.get("color", "")
        if ink:
            s["red"] = _red(ink)
        fam = (css.get("font-family") or d.get("face", "")).split(",")[0].strip(" \"'")
        if fam:
            s["wing"] = bool(re.match(r"(?i)wingdings|symbol|webdings", fam))
            s["font"] = "" if s["wing"] else fam
        if css.get("font-size"):
            s["size"] = _pt(css["font-size"])
        if tag == "table":
            self._flush()
            self.tables.append({"rows": [], "save": (self.lines, self.at, self.first, self.head, self.bg)})
            self.lines = []
        elif tag == "tr" and self.tables:
            self.tables[-1]["rows"].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]["rows"]:
            self.lines, self.runs, self.at, self.first, self.head, self.bg = [], [], 0.0, 0.0, 0, ""
            span = int(d["colspan"]) if d.get("colspan", "").isdigit() else 1
            self.tables[-1]["span"] = min(span, 30)
            if len(self.tables[-1]["rows"]) == 1:
                self.th.append(_paint(bg))
        elif tag in ("ul", "ol"):
            self._flush()
            self.lists.append([tag, int(d["start"]) if d.get("start", "").isdigit() else 1])
        elif tag in self.BLOCK:
            self._flush()
            if tag == "li" and self.lists:
                kind = self.lists[-1]
                self.mark = f"{kind[1]}. " if kind[0] == "ol" else "● " if len(self.lists) < 2 else "○ "
                kind[1] += 1
            left = _pt(css["margin-left"]) if "margin-left" in css else _pt((css.get("margin") or "0 0 0 0").split()[3]) if len((css.get("margin") or "").split()) == 4 else 0.0
            self.at = max(0.0, left) + (21 * (len(self.lists) - 1) if tag == "li" and self.lists else 0)
            self.first = _pt(css.get("text-indent"))
            self.head = int(tag[1]) if re.fullmatch(r"h[1-6]", tag) else 0
            self.bg = _paint(bg) if tag in ("p", "div", "h1", "h2", "h3", "h4") and tag != "div" else self.bg if tag == "div" else ""
        self.tags.append(tag)
        self.st.append(s)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in self.VOID or tag not in self.tags:
            return
        while self.tags:
            t = self.tags.pop()
            self.st.pop()
            self._close(t, always=t == tag)
            if t == tag:
                break

    def _close(self, tag, always=True):
        if tag in self.BLOCK:
            self._flush(tag != "div")
            self.at = self.first = 0.0
            self.head, self.bg = 0, ""
        elif tag in ("td", "th") and self.tables and self.tables[-1]["rows"]:
            self._flush()
            row = self.tables[-1]["rows"][-1]
            row.append("<br>".join(x for x in (_line(l) for l in self.lines if l) if x.strip()))
            row += [""] * (self.tables[-1].get("span", 1) - 1)
            self.lines = []
        elif tag in ("ul", "ol") and self.lists:
            self._flush()
            self.lists.pop()
        elif tag == "table" and self.tables:
            t = self.tables.pop()
            self.lines, self.at, self.first, self.head, self.bg = t["save"]
            rows = [r for r in t["rows"] if any(c.strip() for c in r)]
            wide = max((len(r) for r in rows), default=0)
            if wide <= 1 or len(rows) < 2:                         # 只是用来排版的表：里面的文字照常一行行放
                for r in rows:
                    for c in r:
                        for x in c.split("<br>"):
                            if x.strip():
                                self.lines.append({"text": x.strip(), "at": 0.0})
            else:
                bare = lambda r: [c.replace("**", "") for c in r] if all(c.startswith("**") for c in r if c.strip()) else r      # 整行都粗的（表头）不用每格都标
                self.lines += [{"row": [c.replace("|", "／") for c in bare(r)] + [""] * (wide - len(r))} for r in rows] + [None]

    def handle_data(self, data):
        if self.skip:
            return
        s = self.st[-1]
        data = re.sub(r"[\r\n\t ]+", " ", data)
        if s["wing"]:
            data = "".join(_WING.get(c, c) for c in data)
        if not data:
            return
        if data.strip(" \xa0"):
            n = len(data.strip())
            if s["font"]:
                self.fonts[s["font"]] = self.fonts.get(s["font"], 0) + n
            if s["size"]:
                self.sizes[s["size"]] = self.sizes.get(s["size"], 0) + n
            if s["hl"] and not self.tables:
                self.hls[s["hl"]] = self.hls.get(s["hl"], 0) + n
        self.runs.append((data, s["b"], bool(s["hl"]) and not self.tables, s["red"]))


def _line(l):
    """一行的几段文字合起来，相同格式的连在一起。整行一个样的，记号放在项目符号后面。"""
    if "text" in l:
        return l["text"]
    runs = []
    for t, b, h, r in l["runs"]:
        t = t.replace("\xa0", " ").replace("\u200b", "")
        if not t:
            continue
        if not t.strip() and runs:
            b, h, r = runs[-1][1:]
        if runs and runs[-1][1:] == (b, h, r):
            runs[-1] = (runs[-1][0] + t, b, h, r)
        else:
            runs.append((t, b, h, r))
    text = "".join(t for t, *_ in runs)
    m = BULLET.match(text.strip())
    lead = (len(text) - len(text.lstrip())) + (m.end() if m else 0)
    if l.get("mark") and m:
        l["mark"] = ""
    if m and runs and any(runs[0][1:]) and re.match(r"[\d一二三四五六七八九十（(]", m[0]) and len(runs[0][0]) - (len(text) - len(text.lstrip())) > m.end():
        lead = len(text) - len(text.lstrip())                      # 「一、标题」连编号一起加粗标黄的，编号也算在里面
    out, at = l.get("mark") or "", 0
    for t, b, h, r in runs:
        cut = max(0, min(len(t), lead - at))                       # 行首的空格、项目符号不加记号
        at += len(t)
        out += t[:cut]
        t = t[cut:]
        if not t.strip():
            out += t
            continue
        a, z = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
        core = t.strip()
        b = b and not l.get("head")
        for on, k in ((r, "%%"), (h, "=="), (b, "**")):
            if on and k not in core:
                core = k + core + k
        out += a + core + z
    out = re.sub(r"[ \t]{2,}", " ", out.strip())
    return re.sub(r"^([➢➤●○•■◆✔❖❑▪])(?=\S)", r"\1 ", out)


def from_html(raw):
    """返回 (正文文字, 样子)。样子：font 字体、size 字号、hl 标色、head_bg 小标题底色、th_bg / th_ink 表头颜色。读不出的就没有。"""
    raw = bare(raw)
    p = _Read()
    try:
        p.feed(raw[:TOO_LONG])
        p.close()
        p._flush()
    except Exception:
        pass
    ls = p.lines
    pos = []
    for l in ls:                                                       # 缩进：Word 里数值很乱，只看有几档
        if l and "row" not in l:
            t = "".join(x[0] for x in l.get("runs") or [])
            if not t.strip(" \xa0\u200b\ufeff") and "text" not in l:
                continue
            l["at"] = max(0.0, l["at"]) + 5 * (len(t) - len(t.lstrip(" \xa0")))
            pos.append(l["at"])
    levels = []
    for x in sorted(set(pos)):
        if not levels or x - levels[-1][-1] > 11:
            levels.append([x])
        else:
            levels[-1].append(x)
    rank = {x: i for i, g in enumerate(levels) for x in g}
    size = max(p.sizes, key=p.sizes.get) if p.sizes else 0
    out, head_bg = [], ""
    for l in ls:                                                       # 逐行写出来
        if l is None:
            out.append("")
            continue
        if "row" in l:
            out.append("| " + " | ".join(l["row"]) + " |")
            continue
        t = _line(l)
        if not t.strip():
            continue
        if l.get("bg") and len(t) <= 60 or l.get("head"):
            head_bg = head_bg or l.get("bg") or ""
            t = "## " + re.sub(r"\*\*", "", t)
            out.append(t)
            continue
        out.append("  " * min(rank.get(l["at"], 0), 5) + t)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip("\n")
    th = next((a for a in p.th if a), "")
    style = {"font": max(p.fonts, key=p.fonts.get) if p.fonts else "", "size": f"{size:g}pt" if 8 <= size <= 18 else "", "hl": max(p.hls, key=p.hls.get) if p.hls else "",
             "head_bg": head_bg, "th_bg": th, "th_ink": "#ffffff" if th and sum(_rgb(th)) < 420 else ""}
    return text, clean_style(style)


def fix_bullets(text):
    """只存了纯文字的旧邮件：行首的 Ø、l 换回看得懂的项目符号。"""
    return re.sub(r"(?m)^(\s*)([Ølnüvq§])[ \t]+(?=\S)", lambda m: m[1] + _WING.get(m[2], m[2]) + " ", text or "")


def cut_quote(text):
    """(这一封写的, 下面引用的)。"""
    from .analyzer import HEADER_NEXT, HEADER_START, QUOTE_MARKERS
    marks, lines, prev = [re.compile(x, re.I) for x in QUOTE_MARKERS], text.split("\n"), None
    for i, raw in enumerate(lines):
        ln = plain(raw).strip()
        if not ln:
            continue
        if prev is not None and HEADER_NEXT.search(ln):
            return "\n".join(lines[:prev]).rstrip(), "\n".join(lines[prev:])
        if any(r.search(ln) for r in marks):
            return "\n".join(lines[:i]).rstrip(), "\n".join(lines[i:])
        prev = i if HEADER_START.search(ln) else None
    return text, ""


def read(msg_id):
    """一封以前的邮件：(正文文字, 样子)。优先按原来的格式读；读不到就用资料库里存的纯文字。"""
    from . import library, mail
    try:
        text, style = from_html(mail.read_html(str(msg_id)))
        text, quote = cut_quote(text)
        if len(plain(text)) < 60 and len(quote) > 80:                 # 自己没写几句、只是转发：内容在下面那封里
            text = (text + "\n\n" + cut_quote(re.sub(r"(?m)\A(?:.*(?:发件人|From|发送时间|Sent|日期|Date|收件人|To|抄送|Cc|主题|Subject)\s*[:：].*\n|\s*\n)+", "", quote))[0]).strip()
        if plain(text).strip():
            return text, style
    except Exception as e:
        from . import engine
        engine.log(f"按原格式读邮件失败，改用纯文字：{e}")
    c = library.get(msg_id) or {}
    return fix_bullets(c.get("body") or ""), {}
