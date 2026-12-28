"""做出来的表，对方打开就能看到内容。

Excel、WPS 会把「从第几行开始显示、冻结到哪儿」一起存进文件。拆表、合表会删行挪行，这些不跟着改，
冻结线上面的行就再也滚不出来：打开是一张空表，预览里却好好的。凡是动过行的表，存之前都从这里过一遍。
"""
import re

ROWS = 15                  # 为了看得到上面的行，冻结的部分最多放宽到这么多行；再多就占满屏幕了，不如不冻结
WIDE = 90                  # 左边同理，最多这么宽（大约这么多个字符）


def spot(ref):
    """「AW378」→ (378, 49)。没写就是左上角。"""
    c, r = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)", ref or "A1").groups()
    n = 0
    for x in c.upper():
        n = n * 26 + ord(x) - 64
    return int(r), n


def _name(r, c):
    from openpyxl.utils import get_column_letter
    return f"{get_column_letter(c)}{r}"


def frozen(v):
    """冻结了几行、几列。能分别滚动的「拆分窗口」不算，它滚得出来。"""
    p = v.pane
    return (int(p.ySplit or 0), int(p.xSplit or 0)) if p is not None and p.state in ("frozen", "frozenSplit") else (0, 0)


def unseen(top, left, ys, xs, rows, cols):
    """冻结以后滚不出来的有几行、几列。rows、cols：有内容、又没藏起来的行号和列号。"""
    return sum(1 for r in rows if r < top) if ys else 0, sum(1 for c in cols if c < left) if xs else 0


def _shown(ws):
    """有内容、又没藏起来的行和列。"""
    full = [k for k, x in ws._cells.items() if x.value not in (None, "")]
    gone = {c for k, d in ws.column_dimensions.items() if d.hidden for c in range(d.min or spot(k + "1")[1], (d.max or d.min or spot(k + "1")[1]) + 1)}
    off = {r for r, d in ws.row_dimensions.items() if d.hidden}
    return sorted({r for r, _ in full} - off), sorted({c for _, c in full} - gone)


def _side(top, n, seen, at, fits):
    """一个方向（行或列）从哪儿开始显示、冻结几行。top、n 是原来的；at：原来的第几行 → 现在它和它上面一共还剩几行。"""
    if not n or not seen:
        return 1, 0
    first, now, left = seen[0], at(top - 1) + 1, at(top + n - 1) - at(top - 1)
    if now > seen[-1]:                                       # 记着的位置已经在内容外面：从头显示，照样冻结那么几行
        return (first, n) if n < len(seen) and fits(seen[:n]) else (1, 0)
    if left <= 0:                                            # 冻住的那几行都不在了
        return 1, 0
    if now <= first:
        return now, left
    more = [r for r in seen if r < now]                      # 上面还有滚不出来的：一起放进冻结的部分
    return (first, left + len(more)) if fits(more + list(range(now, now + left))) else (1, 0)


def start(ws, at=None):
    """打开停在开头，冻结的还是原来那几行表头，没有滚不出来的内容。at：删过行时，原来的第几行 → 它和它上面还剩几行。"""
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.views import Pane, Selection
    rows, cols = _shown(ws)
    size = lambda c: getattr(ws.column_dimensions.get(get_column_letter(c)), "width", None) or 9
    for v in ws.views.sheetView:
        (top, left), (ys, xs) = spot(v.topLeftCell), frozen(v)
        top, ys = _side(top, ys, rows, at or (lambda r: r), lambda l: len(l) <= ROWS)
        left, xs = _side(left, xs, cols, lambda c: c, lambda l: sum(map(size, l)) <= WIDE)
        v.topLeftCell = None if (top, left) == (1, 1) else _name(top, left)
        if ys or xs:
            low = _name(top + ys, left + xs)
            part = "bottomRight" if ys and xs else "bottomLeft" if ys else "topRight"
            v.pane = Pane(xSplit=xs or None, ySplit=ys or None, topLeftCell=low, activePane=part, state="frozen")
            v.selection = [Selection(pane=p, activeCell=low, sqref=low) for p in (("topRight", "bottomLeft", part) if ys and xs else (part,))]
        else:
            v.pane, v.selection = None, [Selection(activeCell="A1", sqref="A1")]


def mend(ws):
    """只有真的有内容滚不出来才改，别的一概不动。人家自己的总表用这个。"""
    rows, cols = _shown(ws)
    if any(any(unseen(*spot(v.topLeftCell), *frozen(v), rows, cols)) for v in ws.views.sheetView):
        start(ws)


def follow(ws, new):
    """插过行：显示的位置跟着往下挪。new：旧行号 → 新行号。"""
    for v in ws.views.sheetView:
        for x in (v, v.pane):
            if x is not None and x.topLeftCell:
                r, c = spot(x.topLeftCell)
                x.topLeftCell = _name(new(r), c)


def unhide(ws, first):
    """第 first 行往后的内容全藏着（总表是筛着别人那一组存的）：对方打开是空表，放出来，筛选条件也去掉。"""
    rows = {r for (r, _), x in ws._cells.items() if x.value not in (None, "")}
    off = {r for r, d in ws.row_dimensions.items() if d.hidden}
    data, head = {r for r in rows if r >= first}, {r for r in rows if r < first}
    if not data or data - off:
        return False
    for r in data | (head if not head - off else set()):
        ws.row_dimensions[r].hidden = False
    if ws.auto_filter is not None:
        ws.auto_filter.filterColumn = []
    return True


def tabs(wb):
    """停在第一张表，下面的表名标签和滚动条都看得到。"""
    wb.active = 0
    for b in wb.views:
        b.activeTab = b.firstSheet = 0
        b.visibility, b.minimized = "visible", False
        b.showSheetTabs = b.showHorizontalScroll = b.showVerticalScroll = True
    for ws in wb.worksheets:
        for v in ws.views.sheetView:
            v.tabSelected = ws is wb.worksheets[0]
