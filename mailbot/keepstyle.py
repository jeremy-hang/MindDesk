"""让邮件正文离开原邮件以后，样子一点不变。

从 Excel、WPS、网页贴进邮件的表格，底色、边框、列宽常常写在邮件开头的样式表里（class="xl65"），表格自己身上没有。
转发时样式表被对方的邮箱丢掉，表格就变样了。这里把样式表里的每一条都写到用它的那个标签上，表格走到哪儿都一样；
顺便认出「这一封写的」和「下面引用的历史邮件」，以及这一封里有哪些表格，转达时可以只带表格。
"""
import html as _html
import re
from html.parser import HTMLParser

from . import markup
from .analyzer import HEADER_NEXT, HEADER_START, QUOTE_MARKERS, Head, is_pass, passed_on

VOID = {"br", "hr", "img", "col", "area", "source", "wbr", "input", "meta", "link", "base", "embed"}
BLOCK = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "table", "blockquote"}
INHERIT = re.compile(r"font|color$|line-height|text-align|direction|white-space|letter-spacing|border-collapse|border-spacing", re.I)
QUOTE_RE = [re.compile(p, re.I) for p in QUOTE_MARKERS]
_SEL = re.compile(r"([a-zA-Z][\w-]*|\*)?((?:[.#][\w-]+)*)$")
MAX = 3_000_000


def _decls(s):
    """样式拆成 [(名字, 值)]。引号、括号里的分号不算。"""
    out = []
    for x in re.findall(r"(?:[^;\"'(]|\"[^\"]*\"|'[^']*'|\([^)]*\))+", s or ""):
        k, _, v = x.partition(":")
        k, v = k.strip().lower(), v.strip()
        if v and re.fullmatch(r"-?[a-z][a-z-]*", k) and not k.startswith("mso-"):
            out.append((k, v))
    return out


def rules(css):
    """样式表 → [(优先级, 选择器, 样式)]，按该用的先后排好。认不出的选择器（:hover 这类）不管，它们不影响静态的样子。"""
    css = re.sub(r"(?s)/\*.*?\*/|<!--|-->", "", css or "")
    css = re.sub(r"(?s)(?:^|(?<=[;}]))\s*@(?:[^{};]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}|[^;{}]*;)", "", css)      # 只认写在一条开头的 @，格子格式里的 @ 不是
    out = []
    for n, (sel, body) in enumerate(re.findall(r"([^{}]+)\{([^{}]*)\}", css)):
        d = _decls(body)
        for s in sel.split(",") if d else ():
            parts = []
            for p in s.replace(">", " > ").split():
                m = None if p == ">" else _SEL.match(p)
                if p != ">" and not m:
                    parts = None
                    break
                parts.append(">" if p == ">" else ((m[1] or "*").lower(), frozenset(re.findall(r"\.([\w-]+)", m[2])), frozenset(re.findall(r"#([\w-]+)", m[2]))))
            if parts and parts[0] != ">" and parts[-1] != ">":
                real = [p for p in parts if p != ">"]
                w = (sum(len(p[2]) for p in real), sum(len(p[1]) for p in real), sum(p[0] != "*" for p in real))
                out.append((w, n, parts, d))
    return sorted(out, key=lambda x: x[:2])


def _one(p, el):
    return p[0] in ("*", el[0]) and p[1] <= el[1] and p[2] <= el[2]


def _hit(parts, chain):
    """chain：从最外层到这个标签。"""
    def go(i, j):
        if not _one(parts[i], chain[j]):
            return False
        if i == 0:
            return True
        if parts[i - 1] == ">":
            return j > 0 and go(i - 2, j - 1)
        return any(go(i - 1, k) for k in range(j - 1, -1, -1))
    return go(len(parts) - 1, len(chain) - 1)


def _join(ds):
    """后写的盖住先写的；标了 !important 的最大。"""
    out = {}
    for k, v in ds:
        if k in out and "!important" in out[k] and "!important" not in v:
            continue
        out.pop(k, None)                                  # 简写和细项（border / border-left）要保持先后
        out[k] = v
    return out


class _Inline(HTMLParser):
    def __init__(self, css):
        super().__init__(convert_charrefs=False)
        self.rules, self.cache = rules(css), {}
        by = {}                                           # 先按最后一段分好，不用每个标签都比一遍所有样式
        for n, r in enumerate(self.rules):
            p = r[2][-1]
            by.setdefault("#" + min(p[2]) if p[2] else "." + min(p[1]) if p[1] else p[0], []).append(n)
        self.by = by
        self.out, self.stack = [], []                     # stack: (标签, class, id, 会往下传的样式)
        self.line, self.mark, self.mark_stack, self.pend = "", 0, [], None
        self.cut, self.cut_stack, self.tables, self.open = None, [], [], []
        self.head, self.subject, self.inner, self.inner_stack = None, "", None, []      # 引用的那一封，去掉「发件人…主题」几行以后从哪儿开始

    # ---- 历史邮件从哪儿开始（和 mailhtml 同一套判断）
    def _cut(self, at, stack):
        if self.cut is None:
            self.cut, self.cut_stack = at, list(stack)
            self.head = Head()

    def _newline(self):
        ln = _html.unescape(self.line).strip()
        if ln:
            if self.pend and HEADER_NEXT.search(ln):
                self._cut(*self.pend[:2])
                if self.inner is None and self.head:
                    self.head.take(self.pend[2])
            elif any(r.search(ln) for r in QUOTE_RE):
                self._cut(self.mark, self.mark_stack)
            self.pend = (self.mark, list(self.mark_stack), ln) if HEADER_START.search(ln) else None
        if self.head and (ln or "\xa0" in _html.unescape(self.line)):
            if not self.head.take(ln):
                self.head, self.subject = None, self.head.subject
            elif ln:
                self.inner, self.inner_stack = len(self.out), list(self.stack)
        if ln:
            self.line = ""
        self.mark, self.mark_stack = len(self.out), list(self.stack)

    def _style(self, el, own):
        keys = [el[0], "*"] + ["." + c for c in el[1]] + ["#" + i for i in el[2]]
        nums = sorted({n for k in keys for n in self.by.get(k, ())})
        if not nums:
            return own
        chain = [s[:3] for s in self.stack] + [el]
        ds = [d for n in nums if _hit(self.rules[n][2], chain) for d in self.rules[n][3]]
        return _join(ds + list(own.items())) if ds else own

    def handle_starttag(self, tag, attrs):
        d = {k: v or "" for k, v in attrs}
        ident = (d.get("id") or "") + " " + (d.get("class") or "")
        if re.search(r"divRplyFwdMsg|appendonsend|gmail_quote|moz-cite-prefix|OLK_SRC_BODY_SECTION", ident) or tag == "blockquote" and d.get("type") == "cite":
            self._newline()
            self._cut(len(self.out), self.stack)
        if tag in BLOCK:
            self._newline()
        el = (tag, frozenset((d.get("class") or "").split()), frozenset((d.get("id") or "").split()))
        own = _join(_decls(d.get("style")))
        st = self._style(el, own)
        raw = self.get_starttag_text()
        if st != own:                                     # 有样式表里的样式要写上来才改，别的标签一个字不动
            text = _html.escape("; ".join(f"{k}: {v}" for k, v in st.items()), quote=False).replace('"', "'")
            raw = re.sub(r"(?is)\sstyle\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", raw)
            raw = re.sub(r"(?s)\s*(/?)>$", lambda m: f' style="{text}"{m[1]}>', raw)
        if tag == "table":
            up = {}
            for s in self.stack:
                up.update(s[3])
            self.open.append((len(self.out), up, len(self.line)))
        self.out.append(raw)
        if tag not in VOID and not raw.endswith("/>"):
            down = {k: v for k, v in st.items() if INHERIT.search(k) and not k.startswith("border")}
            if tag == "font":
                down.update({k: v for k, v in (("color", d.get("color")), ("font-family", d.get("face"))) if v})
            if tag in ("b", "strong"):
                down["font-weight"] = "bold"
            self.stack.append((*el, down))

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        self.out.append(f"</{tag}>")
        if any(s[0] == tag for s in self.stack):
            while self.stack.pop()[0] != tag:
                pass
        if tag == "table" and self.open:
            a, up, _ = self.open.pop()
            if not self.open:
                self.tables.append((a, len(self.out), up))
        if tag in BLOCK:
            self._newline()

    def handle_data(self, s):
        self.line += s
        self.out.append(s)

    def handle_entityref(self, s):
        self.line += f"&{s};"
        self.out.append(f"&{s};")

    def handle_charref(self, s):
        self.line += f"&#{s};"
        self.out.append(f"&#{s};")


def _is_table(h):
    """真的数据表：至少两行两列，里面有字。排版用的外框、签名里的小格子不算。"""
    if re.search(r"(?i)<table\b", h[6:]):                  # 套着别的表：看最里面有没有像样的
        return False
    rows = re.findall(r"(?is)<tr\b.*?(?=<tr\b|</table|$)", h)
    wide = [r for r in rows if len(re.findall(r"(?i)<t[dh]\b", r)) >= 2 and re.sub(r"(?s)<[^>]+>|&nbsp;|&#160;|\s", "", r)]
    return len(wide) >= 2


def _inner(h, up):
    """外框里套着的数据表，一张张取出来。"""
    out, depth, at = [], 0, None
    for m in re.finditer(r"(?i)<(/?)table\b[^>]*>", h):
        depth += -1 if m[1] else 1
        if not m[1]:
            at = m.start()
        elif at is not None:
            if _is_table(h[at:m.end()]):
                out.append((h[at:m.end()], up))
            at = None
    return out


def _whole(items, stack):
    """从中间截出来的一段：前面没头的结束标签去掉，后面没关的补上。截的地方外面套着的字体、字号接着用。"""
    out, opens, up, stack = [], [], {}, list(stack)
    for x in items:
        m = re.match(r"<(/?)([a-zA-Z][\w:-]*)", x)
        tag = m and m[2].lower()
        if m and m[1]:
            if tag not in opens:
                if not any(re.sub(r"\s|&nbsp;|&#160;", "", y) and y[:1] != "<" for y in out) and any(s[0] == tag for s in stack):
                    while stack.pop()[0] != tag:             # 正文还没开始就关掉的：只套着邮件头，不算
                        pass
                continue
            while True:
                t = opens.pop()
                out.append(f"</{t}>")
                if t == tag:
                    break
            continue
        if m and tag not in VOID and not x.endswith("/>"):
            opens.append(tag)
        out.append(x)
    for s in stack:
        up.update(s[3])
    style = "; ".join(f"{k}: {v}" for k, v in up.items()).replace('"', "'")
    h = "".join(out) + "".join(f"</{t}>" for t in reversed(opens))
    return f'<div style="{style}">{h}</div>' if style else h


def _words(h):
    """HTML 里的字，一段一行；有图片也算写了东西。"""
    h = re.sub(r"(?i)<img\b[^>]*>", "［图］", h)
    return _html.unescape(re.sub(r"(?s)<[^>]+>", "", re.sub(r"(?i)<br\b[^>]*>|</(p|div|tr|li|h\d|table)\s*>", "\n", re.sub(r"\s+", " ", h)))).replace("\xa0", " ").strip()


def keep(css, body, base=None, subject=None, deep=8):
    """返回 {"html": 样式写到位的正文, "main": 这一封写的部分, "tables": [这一封里的数据表]}。base：整页的默认字体等。
    subject：收到的邮件给主题。对方直接转来的，下面那一封写的也算这一封的（和 analyzer.letter 同一套判断）；不给就只看最上面写的。"""
    base = {k: v for k, v in (base or {}).items() if INHERIT.search(k)}
    box = "; ".join(f"{k}: {v}" for k, v in base.items()).replace('"', "'")
    wrap = lambda h, extra=None: (lambda s: f'<div style="{s}">{h}</div>' if s else h)("; ".join(f"{k}: {v}" for k, v in {**base, **(extra or {})}.items()).replace('"', "'"))
    if len(body) > MAX:
        return {"html": f'<div style="{box}">{body}</div>' if box else body, "main": body, "tables": []}
    p = _Inline(css)
    p.feed(markup.bare(body))
    p.close()
    p._newline()
    end = len(p.out) if p.cut is None else p.cut
    main = "".join(p.out[:end]) + "".join(f"</{s[0]}>" for s in reversed(p.cut_stack if p.cut is not None else []))
    tabs = []
    for a, b, up in p.tables:
        if b > end:
            continue
        h = "".join(p.out[a:b])
        tabs += [(h, up)] if _is_table(h) else _inner(h, up)
    tabs = [wrap(h, up) for h, up in tabs]
    if subject is not None and deep and p.inner is not None:
        said = _words(main)
        on = passed_on(said, subject)
        if on or not tabs and is_pass(subject):              # 转的人自己写了一大段：正文以他写的为准，他转的那张表还是要能带上
            x = keep("", _whole(p.out[p.inner:], p.inner_stack), None, p.head.subject if p.head else p.subject, deep - 1)
            tabs += [wrap(t) for t in x["tables"]]
            if on:
                main = (main if said else "") + x["main"]
    return {"html": wrap("".join(p.out)), "main": wrap(main), "tables": tabs}
