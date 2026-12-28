"""把各人交回的表填回原来的总表（拆分分发的反向操作）。

拆出去时每人只拿到自己那几行；交回来以后，一格一格和当初发出去的那份比，只把填了、改了的写回总表对应的位置：
- 总表的顺序、格式、公式、没拆的行都不动；公式还是公式，打开时重新算；
- 对方排过序、插过列、改过列名、少交几行都认得，按内容对，不按行号对；
- 对方自己加的行，接在他那一段后面，公式和合并单元格的范围跟着往下移；
- 拿不准的不自作主张：改了原来就有的内容、清空的格子、两个人填得不一样、该填数字却写了字，都列出来给人看。
只读交回的文件，写出一份新文件，不改任何原件。
"""
import bisect
import copy
import datetime as dt
import re

from . import openview, osutil, splitter
from .splitter import _is_sum_row, sheet_meta

openpyxl = osutil.lazy("openpyxl")


class NotFit(ValueError):
    """这份表和当初发出去的对不上。"""


def norm(v):
    """比较两个格子用：空格、千分位、日期写法不同不算不同。"""
    if v is None or isinstance(v, str) and not v.strip():
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6) + 0.0
    if isinstance(v, dt.datetime):
        return v.isoformat(timespec="seconds").replace("T00:00:00", "")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    s = re.sub(r"\s+", " ", str(v)).strip()
    n = number(s)
    if n is not None and "%" not in s and not re.match(r"[-+]?0\d", s):          # 「007」这种编号不当成数字
        return round(n, 6) + 0.0
    m = re.fullmatch(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?:[ T]0{1,2}:00(?::00)?)?", s)
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else s


def number(s):
    """「1,200」「12%」这类文字 → 数字；不是干净的数字返回 None。"""
    s = str(s).strip().replace(",", "").replace("，", "")
    m = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)([%％]?)", s)
    return float(m[1]) / (100 if m[2] else 1) if m else None


def _grid(ws):
    """{行: {列: 值}}，只有有内容的格子。不用 iter_rows：它会给每个空位置都建格子，大表很慢。"""
    out = {}
    for (r, c), cell in ws._cells.items():
        if norm(cell.value) is not None:
            out.setdefault(r, {})[c] = cell.value
    return out


def _key(row):
    return tuple(sorted((c, str(norm(v))) for c, v in row.items()))


def _where(master, sent, merges=()):
    """发出去的每一行在总表的第几行。拆分只删行、不改内容，所以按顺序找一模一样的。
    竖着合并的格子（大区那一列）上半截被拆掉时，值会写到留下来的第一行，也要认得。"""
    at, top = {}, {}
    for a, c, b, _ in merges:
        v = (master.get(a) or {}).get(c)
        for r in range(a + 1, b + 1) if v is not None else ():
            top.setdefault(r, {})[c] = v
    for r in sorted(set(master) | set(top)):
        row, fill = master.get(r) or {}, top.get(r) or {}
        for x in [row] + [{**row, c: v} for c, v in fill.items()] + ([{**row, **fill}] if len(fill) > 1 else []):
            if x:
                at.setdefault(_key(x), []).append(r)
    out, last = {}, 0
    for r in sorted(sent):
        rows = at.get(_key(sent[r])) or []
        i = bisect.bisect_right(rows, last)
        if i < len(rows):
            out[r] = last = rows[i]
    return out


def _columns(sent, back, head):
    """{发出去的列: 交回的列}、交回的表头在第几行、多出来的列 {列: 名字}。对方插了列、挪了列，按列名找。"""
    if not head:
        return None, 0, {}
    top = max(head)
    want = {c: str(norm(v)) for c, v in sent[top].items()}
    if not want:
        return None, top, {}
    best = max(sorted(back)[:60] or [0], key=lambda r: (len(set(want.values()) & {str(norm(v)) for v in back.get(r, {}).values()}), -abs(r - top)))
    has = {c: str(norm(v)) for c, v in back.get(best, {}).items()}
    if len(set(want.values()) & set(has.values())) < max(1, len(set(want.values())) * .5):
        raise NotFit("表头和发出去的对不上")
    if all(has.get(c) == t for c, t in want.items()):
        cols = {c: c for c in range(1, max(max(want), max((c for r in sent.values() for c in r), default=1)) + 1)}
    else:
        cols, used = {}, set()
        for c in sorted(want):                                  # 同名的列按先后对
            j = next((j for j in sorted(has) if j not in used and has[j] == want[c]), None)
            if j:
                cols[c] = j
                used.add(j)
        for c in sorted({c for r in sent.values() for c in r} - set(want)):       # 没有列名的：跟着左边那一列走
            left = max((x for x in cols if x < c), default=0)
            j = cols.get(left, 0) + c - left
            if left and j not in used and j not in has:
                cols[c] = j
                used.add(j)
    seen = set(cols.values())
    return cols, best, {c: str(v).strip() for c, v in back.get(best, {}).items() if c not in seen and has[c] not in want.values()}


def _rows(sent, back, cols, first, top, split_col):
    """{发出去的行: 交回的行}、多出来的行。先认一模一样的，再认最像的：原来的内容对上一半以上才算同一行。"""
    inv = {j: c for c, j in cols.items()} if cols else None
    see = lambda row: {inv[j]: v for j, v in row.items() if j in inv} if inv else dict(row)
    S = {r: {c: str(norm(v)) for c, v in sent[r].items()} for r in sorted(sent) if r >= first}
    B = {r: {c: str(norm(v)) for c, v in see(back[r]).items()} for r in sorted(back) if r > top}
    B = {r: v for r, v in B.items() if v}
    out, left = {}, dict(B)
    fits = lambda s, b: all(b.get(c) == v for c, v in s.items())
    order, places = list(S), list(B)
    for i, r in enumerate(order):                               # 顺序没动的（绝大多数）
        if i < len(places) and fits(S[r], B[places[i]]):
            out[r] = places[i]
            left.pop(places[i], None)
    idx = {}
    for b, row in left.items():
        for c, v in row.items():
            idx.setdefault((c, v), []).append(b)
    nth = {b: i for i, b in enumerate(places)}
    todo = []
    for i, r in enumerate(order):
        if r in out:
            continue
        score = {}
        for c, v in S[r].items():
            hits = idx.get((c, v)) or []
            for b in hits if len(hits) <= 400 else [b for b in hits if abs(nth[b] - i) <= 50]:
                score[b] = score.get(b, 0) + 1
        for b, n in score.items():
            near, only = abs(nth[b] - i), all(B[b].get(c) != v for c, v in S[r].items() if c != split_col)
            if (n * 2 >= len(S[r]) or near == 0 and not only and len(S) == len(B)) and not (only and len(S[r]) > 1 and near > 2):        # 只有拆分列一样：位置还得差不多
                todo.append((-n / len(S[r]), near, r, b))
    for _, _, r, b in sorted(todo):
        if r not in out and b in left:
            out[r] = b
            del left[b]
    return out, sorted(left), S


def fit(sent_ws, back_ws, first, split_col=None):
    """一张交回的表和发出去的那张怎么对。返回 {rows, cols, extra, more, missing, same}；对不上抛 NotFit。"""
    sent, back = _grid(sent_ws), _grid(back_ws)
    if not back:
        raise NotFit("是空表")
    cols, top, more = _columns(sent, back, [r for r in sent if r < first])
    rows, extra, S = _rows(sent, back, cols, first, top, split_col)
    if S and not rows:
        raise NotFit("里面没有发出去的那些行")
    return {"sent": sent, "back": back, "rows": rows, "cols": cols, "extra": extra, "more": more,
            "missing": [r for r in S if r not in rows], "same": len(rows) / len(S) if S else 0.0}


_REF = re.compile(r"(\$?[A-Za-z]{1,3}\$?)(\d+)")


def _shift(text, new):
    """一个引用（A3、$B$2:$B$9）里的行号换成新的。范围正好到插入的位置为止时一起变长，合计才不会漏掉新加的行。"""
    a, _, b = text.partition(":")
    if not b:
        return _REF.sub(lambda m: m[1] + str(new(int(m[2]))), a)
    r1, r2 = _REF.search(a), _REF.search(b)
    if not r1 or not r2:                                        # A:C 这种整列的不用动
        return text
    lo, hi = int(r1[2]), int(r2[2])
    return _REF.sub(lambda m: m[1] + str(new(lo)), a) + ":" + _REF.sub(lambda m: m[1] + str(new(hi + 1) - 1 if hi > lo else new(hi)), b)


def _formula(f, home, sheet, new):
    """公式里指向 sheet 这张表的引用跟着行走。home 是公式自己在哪张表。"""
    from openpyxl.formula import Tokenizer
    try:
        t = Tokenizer(f)
    except Exception:
        return f
    for x in t.items:
        if x.type == "OPERAND" and x.subtype == "RANGE":
            where, bang, ref = x.value.rpartition("!")
            name = where.strip("'").replace("''", "'") if bang else home
            if name == sheet and "[" not in ref:                # 表格写法（Table1[金额]）不带行号
                x.value = where + bang + _shift(ref, new)
    return "=" + "".join(x.value for x in t.items)


def insert_rows(ws, adds):
    """在总表里插入行：adds = {在第几行后面: 插几行}。格子、行高、合并、公式、条件格式、下拉框、筛选都跟着走。返回 旧行号 → 新行号 的函数。"""
    from openpyxl.worksheet.cell_range import CellRange, MultiCellRange
    from openpyxl.worksheet.formula import ArrayFormula
    from openpyxl.formatting.formatting import ConditionalFormattingList
    marks = sorted(adds)
    before = [0]
    for m in marks:
        before.append(before[-1] + adds[m])
    new = lambda r: r + before[bisect.bisect_left(marks, r)]
    end = lambda lo, hi: new(hi + 1) - 1 if hi > lo else new(hi)
    span = lambda cr: CellRange(min_col=cr.min_col, max_col=cr.max_col, min_row=new(cr.min_row), max_row=end(cr.min_row, cr.max_row)).coord
    merged = [CellRange(m.coord) for m in ws.merged_cells.ranges]
    for m in merged:
        ws.unmerge_cells(m.coord)
    cells = {}
    for (r, c), cell in ws._cells.items():
        cell.row = new(r)
        cells[(cell.row, c)] = cell
        if getattr(cell, "_hyperlink", None) is not None:
            cell._hyperlink.ref = cell.coordinate
    ws._cells = cells
    dims = {r: d for r, d in ws.row_dimensions.items()}
    for r in list(ws.row_dimensions.keys()):
        del ws.row_dimensions[r]
    for r, d in dims.items():
        d.index = new(r)
        ws.row_dimensions[new(r)] = d
    for w in ws.parent.worksheets:
        for cell in list(w._cells.values()):
            v = cell.value
            if isinstance(v, str) and v.startswith("=") and cell.data_type == "f":
                cell.value = _formula(v, w.title, ws.title, new)
            elif isinstance(v, ArrayFormula):
                v.text = _formula(v.text if v.text.startswith("=") else "=" + v.text, w.title, ws.title, new)
                if w is ws:
                    v.ref = _shift(v.ref, new)
    for m in merged:                                            # 竖着合并的：新加的行正好在它下面，不跟着变长，只有夹在中间的才变长
        ws.merge_cells(start_row=new(m.min_row), end_row=new(m.max_row), start_column=m.min_col, end_column=m.max_col)
    openview.follow(ws, new)
    cfs = ConditionalFormattingList()
    for cf in ws.conditional_formatting:
        for rule in cf.rules:
            if getattr(rule, "formula", None):
                rule.formula = [_formula("=" + str(f), ws.title, ws.title, new)[1:] for f in rule.formula]
            cfs.add(" ".join(span(cr) for cr in cf.sqref.ranges), rule)
    ws.conditional_formatting = cfs
    for v in ws.data_validations.dataValidation:
        v.sqref = MultiCellRange(" ".join(span(cr) for cr in v.sqref.ranges))
    for t in ws.tables.values():
        t.ref = span(CellRange(t.ref))
        if t.autoFilter is not None:
            t.autoFilter.ref = t.ref
    if ws.auto_filter and ws.auto_filter.ref:
        ws.auto_filter.ref = span(CellRange(ws.auto_filter.ref))
    return new


def _specs(master, hint):
    """{工作表: (数据从第几行开始, 拆分列)}。hint 是拆的时候用的设置，没有就自己认。"""
    from . import splitter
    out = {}
    for s in splitter.analyze_workbook(master, {}, set(), splitter.Matcher([])):
        if not s.get("hidden"):
            out[s["sheet"]] = (max(s.get("header_row") or 1, s.get("header_last") or 0) + 1, None)
    for k, (first, col) in (hint or {}).items():
        out[k] = (int(first), int(col) if col else None)
    return out


def _pick(wb, title, only):
    """交回的文件里对应哪张表：先看名字；改了名、只有一张的，就是那张。"""
    if title in wb.sheetnames:
        return wb[title]
    vis = [w for w in wb.worksheets if w.sheet_state == "visible"]
    return vis[0] if only and len(vis) == 1 else None


def quality(sent_path, back_path, hint=None):
    """这份交回的表有多像发出去的那份：0 完全不沾边，1 每一行都在。"""
    specs = _specs(sent_path, hint)
    a, b = splitter.open_full(sent_path, data_only=True), splitter.open_full(back_path, data_only=True)
    try:
        got = []
        for ws in a.worksheets:
            w2 = _pick(b, ws.title, len(a.worksheets) == 1)
            if w2 is None:
                continue
            try:
                f = fit(ws, w2, *specs.get(ws.title, (2, None)))
                exact = sum(1 for r, x in f["rows"].items() if all(norm(f["back"][x].get((f["cols"] or {}).get(c, c))) == norm(v) for c, v in f["sent"][r].items()))
                n = len(f["rows"]) + len(f["missing"])
                got.append(exact / n if n else 1.0 if f["cols"] else 0.0)          # 发出去的是只有表头的空表：表头对得上就算
            except NotFit:
                got.append(0.0)
        return max(got, default=0.0)
    finally:
        a.close()
        b.close()


def _ref(c, r):
    from openpyxl.utils import get_column_letter
    return f"{get_column_letter(c)}{r}"


def fill(master, out, parts, hint=None):
    """parts：[{who, label, sent: 发给他的文件, back: 他交回的文件, time}]，按时间先后。
    返回 {filled: 填了几格, rows: {谁: 对上几行}, blank: {谁: 还空着的格子}, same: [一个字没填的], notes: [要看一眼的], added: 新加几行}。"""
    specs = _specs(master, hint)
    meta = sheet_meta(master)
    book = splitter.open_full(master, keep_vba=master.lower().endswith(".xlsm"))
    vals = splitter.open_full(master, data_only=True)
    base = {ws.title: _grid(ws) for ws in vals.worksheets}
    vals.close()
    notes, writes, extra, more = [], {}, {}, {}
    rows_of, did, seen, touched = {}, {}, {}, {}
    formula = lambda v: isinstance(v, str) and v.startswith("=") or v is not None and type(v).__name__ in ("ArrayFormula", "DataTableFormula")
    newest = {}                                                 # 同一个人同一张表交了几次：以最后一次为准
    plans = []
    for p in sorted(parts, key=lambda x: x.get("time") or ""):
        who = p["who"]
        a, b = splitter.open_full(p["sent"], data_only=True), splitter.open_full(p["back"], data_only=True)
        hit, why = 0, ""
        for ws in a.worksheets:
            w2 = _pick(b, ws.title, len(a.worksheets) == 1)
            if ws.title not in base or w2 is None:
                continue
            first, col = specs.get(ws.title, (2, None))
            try:
                f = fit(ws, w2, first, col)
            except NotFit as e:
                why = str(e)
                continue
            f.update(who=who, label=p.get("label") or who, sheet=ws.title, first=first, col=col, at=_where(base[ws.title], f["sent"], (meta["sheets"].get(ws.title) or {}).get("merges") or ()), time=p.get("time") or "")
            if any(r not in f["at"] for r in f["rows"]):
                raise NotFit(f"{who} 的「{ws.title}」放不回原来的位置")
            newest[(who, f["label"], ws.title)] = f["time"]
            plans.append(f)
            hit += 1
        hid = sheet_meta(p["back"])
        n = sum(x.get("uncomputed", 0) for x in hid["sheets"].values())
        if n:
            notes.append(f"{who} 的表里有 {n} 个公式没有算好的结果，这些格子当作空的")
        a.close()
        b.close()
        if not hit:
            notes.append(f"{who} 交回的表和发给他的不是同一张（{why or '找不到对应的工作表'}），没有合进来")
    plans = [f for f in plans if newest[(f["who"], f["label"], f["sheet"])] == f["time"]]
    if not plans:
        raise NotFit("交回的表和发出去的对不上：" + "；".join(notes))
    for f in plans:
        who, name, ws, sent, back = f["who"], f["sheet"], book[f["sheet"]], f["sent"], f["back"]
        cols = f["cols"] or {c: c for c in range(1, max([c for r in list(sent.values()) + list(back.values()) for c in r] + [1]) + 1)}
        rows_of[who] = rows_of.get(who, 0) + len(f["rows"])
        seen.setdefault(who, []).append(f)
        gone, formed, fixed = [], [], []
        for r, x in f["rows"].items():
            m = f["at"][r]
            for c, j in cols.items():
                sv, bv = sent[r].get(c), back[x].get(j)
                if norm(sv) == norm(bv):
                    continue
                cell = ws.cell(m, c)
                if type(cell).__name__ == "MergedCell":
                    continue
                if norm(bv) is None:
                    gone.append(_ref(c, m))
                elif formula(cell.value):
                    formed.append(_ref(c, m))
                elif c == f["col"] and norm(sv) is not None:
                    fixed.append(f"{_ref(c, m)}（{sv} → {bv}，这一列用来分人，没有改）")
                else:
                    did[who] = did.get(who, 0) + 1
                    old = writes.get((name, m, c))
                    if old and norm(old[0]) != norm(bv) and old[1] != who:
                        notes.append(f"「{name}」{_ref(c, m)}：{old[1]} 填的是 {old[0]}，{who} 填的是 {bv}，先用了后交的")
                    writes[(name, m, c)] = (bv, who)
                    if norm(sv) is not None:
                        fixed.append(f"{_ref(c, m)}（{sv} → {bv}）")
        if fixed:
            notes.append(f"{who} 改了「{name}」里原来就有的内容：{'、'.join(fixed[:6])}" + (f" 等 {len(fixed)} 处" if len(fixed) > 6 else ""))
        if gone:
            notes.append(f"{who} 清空了「{name}」的 {'、'.join(gone[:6])}" + (f" 等 {len(gone)} 格" if len(gone) > 6 else "") + "，总表里保留原来的内容")
        if formed:
            notes.append(f"{who} 改了「{name}」里公式算出来的 {'、'.join(formed[:6])}" + (f" 等 {len(formed)} 格" if len(formed) > 6 else "") + "，总表里保留公式")
        if f["missing"]:
            notes.append(f"{who} 的「{name}」少了 {len(f['missing'])} 行（总表第 {'、'.join(str(f['at'].get(r, '?')) for r in f['missing'][:8])} 行{'等' if len(f['missing']) > 8 else ''}），总表里保留原样")
        mine = [f["at"][r] for r in f["rows"]]
        lab = next((sent[r][f["col"]] for r in f["rows"] if f["col"] and f["col"] in sent[r]), None)
        for x in f["extra"]:
            row = {c: back[x][j] for c, j in cols.items() if j in back[x]}
            if not row:
                continue
            plus = {t: back[x][j] for j, t in f["more"].items() if j in back[x]}      # 他自己加的列，在新加的行里也有内容
            if _is_sum_row(list(row.values())):
                notes.append(f"{who} 在「{name}」加的合计行没有放进总表，免得算两遍")
                continue
            if set(row) <= {f["col"]}:
                continue
            if f["col"] and lab is not None and norm(row.get(f["col"])) is None:
                row[f["col"]] = lab
            at = max(mine) if mine else max(base[name] or [1])
            same = extra.setdefault(name, {}).setdefault(at, [])
            if not any(_key(row) == _key(o) for o, *_ in same):
                same.append((row, who, plus))
                for t in plus:
                    more.setdefault(name, {}).setdefault(t, {})
                did[who] = did.get(who, 0) + len(row)
        for j, title in f["more"].items():
            put = {f["at"][r]: back[x][j] for r, x in f["rows"].items() if j in back[x]}
            if put:
                more.setdefault(name, {}).setdefault(title, {}).update(put)
                did[who] = did.get(who, 0) + len(put)
                notes.append(f"{who} 在「{name}」加了一列「{title}」，放在总表最右边")
    # 该填数字的列：「1,200」这种转成数字；转不了的列出来
    by = {}
    for (name, m, c), (v, who) in writes.items():
        by.setdefault((name, c), []).append((m, v, who))
    for (name, c), items in by.items():
        first = specs.get(name, (2, None))[0]
        have = [base[name][r].get(c) for r in base[name] if r >= first and c in base[name][r]] + [v for _, v, _ in items]
        nums = sum(1 for v in have if isinstance(v, (int, float)) and not isinstance(v, bool) or isinstance(v, str) and number(v) is not None)
        if nums < 2 or nums <= .5 * len(have) or all(isinstance(v, str) for v in have):
            continue
        for m, v, who in items:
            if isinstance(v, str):
                n = number(v)
                if n is None:
                    notes.append(f"{who} 在「{name}」{_ref(c, m)} 填的是「{v[:20]}」，不是数字，合计时不会算进去")
                else:
                    writes[(name, m, c)] = (int(n) if n.is_integer() and "%" not in v and "％" not in v else n, who)
    for (name, m, c), (v, _) in writes.items():
        book[name].cell(m, c).value = v
        if isinstance(v, str) and v.startswith("="):            # 对方写的字以等号开头：当文字，不当公式
            book[name].cell(m, c).data_type = "s"
        touched.setdefault(name, set()).add(c)
    side = {}
    for name, new_cols in more.items():
        ws, first = book[name], specs.get(name, (2, None))[0]
        edge = max([c for r in base[name].values() for c in r] + [1])
        for title, put in new_cols.items():
            edge += 1
            h, like = ws.cell(max(1, first - 1), edge), ws.cell(max(1, first - 1), edge - 1)
            h.value = title
            side[(name, title)] = edge
            if like.has_style:
                h._style = copy.copy(like._style)
            for m, v in put.items():
                ws.cell(m, edge).value = v
    added = 0
    for name, at in extra.items():
        at = {k: v for k, v in at.items() if v}
        if not at:
            continue
        ws = book[name]
        new = insert_rows(ws, {k: len(v) for k, v in at.items()})
        for k, rows in at.items():
            for i, (row, who, plus) in enumerate(rows, 1):
                r = new(k) + i
                row = {**row, **{side[(name, t)]: v for t, v in plus.items()}}
                for c in range(1, max([x for (y, x) in ws._cells if y == new(k)] + list(row)) + 1):
                    like, cell = ws.cell(new(k), c), ws.cell(r, c)
                    if type(cell).__name__ == "MergedCell":
                        continue
                    if like.has_style:
                        cell._style = copy.copy(like._style)
                    if isinstance(like.value, str) and like.value.startswith("="):
                        from openpyxl.formula.translate import Translator
                        cell.value = Translator(like.value, like.coordinate).translate_formula(cell.coordinate)
                    elif c in row:
                        cell.value = row[c]
                if ws.row_dimensions[new(k)].height:
                    ws.row_dimensions[r].height = ws.row_dimensions[new(k)].height
                added += 1
            notes.append(f"{'、'.join(dict.fromkeys(x[1] for x in rows))} 在「{name}」加了 {len(rows)} 行，放在总表第 {new(k) + 1} 行起")
    # 还空着的：别人都填了、他没填的格子
    blank = {}
    for who, fs in seen.items():
        for f in fs:
            all_rows = sum(len(x["rows"]) for x in plans if x["sheet"] == f["sheet"])
            ask = {c for c in touched.get(f["sheet"], ()) if sum(1 for (n, _, k) in writes if n == f["sheet"] and k == c) * 2 >= all_rows}      # 大家多半都填了的列才算要填的
            for r in f["rows"]:
                m = f["at"][r]
                for c in sorted(ask):
                    if norm(book[f["sheet"]].cell(m, c).value if f["sheet"] not in extra else writes.get((f["sheet"], m, c), (f["sent"][r].get(c),))[0]) is None \
                            and len(f["sent"][r]) > 1:
                        blank.setdefault(who, []).append(f"{f['sheet']} {_ref(c, m)}")
    if meta["charts"] or meta["pivots"]:
        notes.append("原来的总表里有图表或透视表，合并出来的这份里不带，需要的话把数据贴回原表")
    if book.calculation is not None:
        book.calculation.fullCalcOnLoad = True                  # 打开时把公式重新算一遍
    for ws in book.worksheets:
        openview.mend(ws)
    book.save(out)
    book.close()
    return {"filled": sum(did.values()), "rows": rows_of, "blank": blank, "same": [w for w in seen if not did.get(w)], "notes": list(dict.fromkeys(notes)), "added": added}
