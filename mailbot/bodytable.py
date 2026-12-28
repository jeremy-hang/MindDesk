"""直接贴在邮件正文里的表，也能按分组、按人拆开：每个人的邮件里只有自己那几行，字体、底色、边框、合并的格子都和原来一样。

- 先照原样抄成一个 .xlsx（一行对一行），拆分、复核、改归属、记住怎么拆，全走和附件一样的那一套，不另写一份；
- 拆完只拿行号回来，从原来的 HTML 里挑出这几行（pick）；
- 放进草稿时外面套一个记号（MARK）：以后改了归属，整块换成新的（swap），不会旧的还在、也不会放两遍。
"""
import hashlib
import html as _html
import os
import re

from . import osutil

openpyxl = osutil.lazy("openpyxl")

NAME = "正文里的表格"
MARK = "mdSplitRows"
MOST = 3000                                       # 超过这么多行的不拆：没人会在正文里贴这么长，多半是写坏的格式
_TOK = re.compile(r"(?is)<(/?)(table|tr|td|th|caption)\b[^>]*>")
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def is_piece(name):
    """这个名字是不是正文里的表（不是真的附件）。"""
    return str(name).startswith(NAME + "（") and str(name).endswith(".xlsx")


def real(files):
    """只留真的附件。"""
    return [f for f in files or [] if not is_piece(os.path.basename(f))]


def _span(tag, k):
    m = re.search(rf"(?i)\b{k}\s*=\s*[\"']?\s*(\d+)", tag)
    return max(1, min(int(m[1]), 1000)) if m else 1


def _text(h):
    h = re.sub(r"(?i)<br\b[^>]*>|</(p|div|li)\s*>", "\n", re.sub(r"\s+", " ", h))
    t = _html.unescape(re.sub(r"(?s)<[^>]+>", "", h)).replace("\xa0", " ").replace("\u3000", " ")
    return _BAD.sub("", "\n".join(x.strip() for x in t.split("\n") if x.strip()))


class Table:
    """一张 HTML 表：rows[行] = {"open": <tr…>, "cells": [{"col", "w", "h", "open", "inner", "tag"}]}，行列都从 0 数，合并的格子占的位置已经算好。"""

    def __init__(self, h):
        self.rows, taken = [], {}
        row = cell = None
        at, self.head, self.tail, cap = 0, "", "", None
        start = 0

        def close(i):
            nonlocal cell
            if cell is not None:
                cell["inner"] = h[at:i]
                cell = None
        for m in _TOK.finditer(h):
            end, tag = bool(m[1]), m[2].lower()
            if tag == "caption":                                 # 表的标题可能写着别人：不带
                if not end:
                    cap = m.start()
                elif cap is not None and not self.rows:
                    self.head, start, cap = self.head + h[start:cap], m.end(), None
                continue
            if tag == "tr" and not end:
                close(m.start())
                if not self.rows:
                    self.head += h[start:m.start()]
                row = {"open": m[0], "cells": []}
                self.rows.append(row)
            elif tag in ("td", "th") and not end and row is not None:
                close(m.start())
                r, c = len(self.rows) - 1, 0
                while (r, c) in taken:
                    c += 1
                cell = {"col": c, "w": _span(m[0], "colspan"), "h": _span(m[0], "rowspan"), "open": m[0], "inner": "", "tag": tag}
                for y in range(r, r + cell["h"]):
                    for x in range(c, c + cell["w"]):
                        taken[(y, x)] = 1
                row["cells"].append(cell)
                at = m.end()
            elif tag in ("tr", "td", "th") and end:
                close(m.start())
            elif tag == "table" and end:
                close(m.start())
                self.tail = h[m.start():]
                break
        for r, x in enumerate(self.rows):                         # 写着合并 5 行、下面其实只剩 2 行的
            for c in x["cells"]:
                c["h"] = min(c["h"], len(self.rows) - r)

    def write(self, ws):
        from .forward import as_number
        for r, x in enumerate(self.rows):
            for c in x["cells"]:
                v = as_number(_text(c["inner"]))
                if v != "":
                    k = ws.cell(r + 1, c["col"] + 1, v)
                    if isinstance(v, str):
                        k.data_type = "s"                          # 「=」开头的也是字，不是公式
                if c["w"] > 1 or c["h"] > 1:
                    try:
                        ws.merge_cells(start_row=r + 1, start_column=c["col"] + 1, end_row=r + c["h"], end_column=c["col"] + c["w"])
                    except Exception:                               # 写坏了、互相压着的合并：不合并也能拆
                        pass

    def pick(self, keep):
        """只留这几行（从 1 数），别的一个字都不带。竖着合并的格子跨着别人的行：缩到留下的那几行，字还在。"""
        keep = sorted({r - 1 for r in keep if 0 < r <= len(self.rows)})
        out = {r: [] for r in keep}
        for r, x in enumerate(self.rows):
            for c in x["cells"]:
                mine = [k for k in keep if r <= k < r + c["h"]]
                if mine:
                    out[mine[0]].append((c["col"], len(mine), c))
        h = ""
        for r in keep:
            h += self.rows[r]["open"]
            for _, n, c in sorted(out[r], key=lambda x: x[0]):
                tag = c["open"]
                if n != c["h"]:
                    tag = re.sub(r"(?i)\s*\browspan\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", tag)
                    if n > 1:
                        tag = tag[:-1] + f' rowspan="{n}">'
                h += tag + c["inner"] + f"</{c['tag']}>"
            h += "</tr>"
        return re.sub(r"(?i)<(?:thead|tbody|tfoot)\b[^>]*>\s*$", "", self.head) + "<tbody>" + h + "</tbody>" + self.tail


def book(tabs, subject, out_dir):
    """把正文里的几张表抄成一个 .xlsx。返回 (文件, {工作表名: Table})；没有表就是 (None, {})。内容没变就用上次抄好的。"""
    from .analyzer import clean_subject
    ts = [t for t in (Table(h) for h in tabs) if 1 < len(t.rows) <= MOST]
    if not ts:
        return None, {}
    names = {(NAME if len(ts) == 1 else f"{NAME}{i}"): t for i, t in enumerate(ts, 1)}
    title = re.sub(r"[\\/:*?\"<>|\s（）]+", "", clean_subject(subject or ""))[:24].strip(".") or "邮件"
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{NAME}（{title}）.xlsx")
    mark, want = os.path.join(out_dir, "." + os.path.basename(out) + ".md5"), hashlib.md5("\n".join(["2"] + list(tabs)).encode("utf-8", "replace")).hexdigest()
    try:
        with open(mark, encoding="utf-8") as f:
            if f.read() == want and os.path.exists(out):
                return out, names
    except OSError:
        pass
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for n, t in names.items():
        t.write(wb.create_sheet(n))
    wb.save(out + ".tmp.xlsx")
    osutil.replace(out + ".tmp.xlsx", out)
    with open(mark, "w", encoding="utf-8") as f:
        f.write(want)
    return out, names


def rows_of(names, kept):
    """这一份的几张表。kept：{工作表名: 留哪几行；None 是整张都给}。"""
    return "".join(f'<div style="margin:10px 0">{names[n].pick(range(1, len(names[n].rows) + 1) if ks is None else ks)}</div>' for n, ks in kept.items() if n in names)


def block(html):
    return f'<div id="{MARK}">{html}</div>' if html else ""


def _find(raw):
    from .quote import _block_end
    m = re.search(rf"(?i)<div\b[^>]*\bid\s*=\s*[\"']?(?:x_)*{MARK}\b[^>]*>", raw or "")
    return (m.start(), _block_end(raw, m.start(), "div")) if m else None


def has(raw):
    return bool(_find(raw))


def swap(raw, new):
    """草稿里那一块换成新的（new 空的就是去掉）。草稿里找不到那一块，返回 None。"""
    at = _find(raw)
    return raw[:at[0]] + block(new) + raw[at[1]:] if at else None
