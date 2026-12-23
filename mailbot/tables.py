"""读表格：全项目只用这一套。

表头可能有两行（上面是「ICMA认证」这样的大类，下面是「目标人数 / 达成人数」），列可能很多，行可能被发件人隐藏。
这些情况都在这里处理好，别的模块不要自己再写一遍「取第一行当表头」「只看前 12 列」。
"""
import os
import re

from . import osutil


SMALL_TABLE = 150       # 数据行不超过这个数，整张表原样给 AI；更大的表先由程序算汇总


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip().replace(",", "")
        if re.fullmatch(r"-?\d+(\.\d+)?", t):
            return float(t)
    return None


def _fmt_n(x):
    return f"{x:,.0f}" if abs(x) >= 1000 or float(x).is_integer() else f"{x:,.2f}"


def flat_heads(rows, ncol):
    """把一行或几行表头合成每列一个完整的名字：上面是「ICMA认证-销售」、下面是「目标人数」→「ICMA认证-销售·目标人数」。"""
    txt = lambda r, i: str(r[i]).strip() if i < len(r) and r[i] not in (None, "") else ""
    rows = [r for r in rows if sum(1 for i in range(ncol) if txt(r, i)) > 1] or rows[-1:]      # 只有一格的是大标题，不是列名
    out = []
    for i in range(ncol):
        parts = []
        for k, r in enumerate(rows):
            v = txt(r, i)
            if not v and any(txt(x, i) for x in rows[k + 1:]):        # 横向合并的大类：往左找
                v = next((txt(r, x) for x in range(i, -1, -1) if txt(r, x)), "")
            if v and v not in parts:
                parts.append(v)
        out.append("·".join(parts) or f"第{i + 1}列")
    return out


def _t(v):
    return "" if v is None else str(v).strip()


def is_subheader(up, down):
    """down 是不是 up 的第二行表头：up 里有横向合并的大类（右边空着），空着的位置 down 有小标题，其余列 down 是空的或和 up 一样。"""
    n = max(len(up), len(down))
    u, d = [_t(v) for v in up] + [""] * (n - len(up)), [_t(v) for v in down] + [""] * (n - len(down))
    if sum(1 for v in u if v) < 2 or any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in down) or any(hasattr(v, "year") for v in down):
        return False
    gaps = [i for i in range(n) if not u[i] and d[i]]
    if len(gaps) < 2 or not any(u[:gaps[0]]):
        return False
    under = set(gaps)                                      # 大类覆盖到的列：空着的，加上它左边写着大类名字的那一格
    for i in gaps:
        k = i
        while k >= 0 and not u[k]:
            k -= 1
        under.add(k)
    if any(not d[i] for i in under if i >= 0):
        return False
    return all(not d[i] or d[i] == u[i] for i in range(n) if i not in under)


def header_span(rows, hi):
    """已知 rows[hi] 是表头，返回 (表头第一行, 表头最后一行, 每列完整的名字)。行号从 0 数。"""
    first = last = hi
    if hi + 1 < len(rows) and is_subheader(rows[hi], rows[hi + 1]):
        last = hi + 1
    elif hi > 0 and is_subheader(rows[hi - 1], rows[hi]):
        first = hi - 1
    ncol = max([i + 1 for r in rows[first:last + 1] for i, v in enumerate(r) if _t(v)] + [1])
    return first, last, flat_heads(rows[first:last + 1], ncol)


def find_header(rows):
    """自己找表头：前 12 行里有两行表头的先认；否则取非空最多的一行。"""
    top = rows[:13]
    for i in range(len(top) - 1):
        if is_subheader(top[i], top[i + 1]):
            return header_span(rows, i)
    return header_span(rows, max(range(min(12, len(rows))), key=lambda i: sum(1 for v in rows[i] if _t(v))))


def _sheet_digest(title, rows, first, last, names):
    """一张大表的汇总：每列的合计 / 分布，再按「省区、类型」这类列分组小计，最后附几行样例。全部由程序算，AI 只负责读结论。"""
    import datetime as dt
    from .splitter import _is_sum_row
    from .forward import fmt_cell
    data = [(rn, vals) for rn, vals in rows[last + 1:] if any(v not in (None, "") for v in vals) and not _is_sum_row(vals)]
    hrow = rows[last][1]
    ncol = max([i + 1 for i, v in enumerate(hrow) if v not in (None, "")] +
               [i + 1 for _, r in data[:500] for i, v in enumerate(r) if v not in (None, "")] + [1])   # 去掉右边整列空白
    head = (names + [f"第{i + 1}列" for i in range(len(names), ncol)])[:ncol]
    idlike = lambda name: bool(re.search(r"序号|编号|^id$|单号|订单号|电话|手机|邮编|工号|身份证", name, re.I))
    cols = []
    for c in range(ncol):
        vals = [r[c] for _, r in data if c < len(r) and r[c] not in (None, "")]
        nums = [x for x in (_num(v) for v in vals) if x is not None]
        dates = [v for v in vals if isinstance(v, (dt.date, dt.datetime))]
        kind = "num" if vals and len(nums) >= 0.7 * len(vals) else "date" if vals and len(dates) >= 0.7 * len(vals) else "text"
        cols.append({"name": head[c], "kind": kind, "vals": vals, "nums": nums, "dates": dates})
    out = [f"【工作表 {title}】共 {len(data)} 行数据（表太大，下面是程序把整张表算好的汇总，数字以这里为准；最后的样例只是前几行，不要拿样例去数）"]
    out.append("列：" + " | ".join(head))
    for c in cols:
        if not c["vals"]:
            continue
        if idlike(c["name"]) or (c["kind"] != "num" and len(set(map(str, c["vals"]))) == len(c["vals"]) > 50):
            out.append(f"· {c['name']}（编号类，{len(c['vals'])} 个，每行各不相同）")
            continue
        if c["kind"] == "num":
            n = c["nums"]
            out.append(f"· {c['name']}（数字，{len(n)} 个）：合计 {_fmt_n(sum(n))}，平均 {_fmt_n(sum(n) / len(n))}，最小 {_fmt_n(min(n))}，最大 {_fmt_n(max(n))}")
        elif c["kind"] == "date":
            d = sorted(x.date() if isinstance(x, dt.datetime) else x for x in c["dates"])
            out.append(f"· {c['name']}（日期）：{d[0]} 到 {d[-1]}")
        else:
            cnt = {}
            for v in c["vals"]:
                k = str(v).strip()[:30]
                cnt[k] = cnt.get(k, 0) + 1
            top = sorted(cnt.items(), key=lambda x: -x[1])
            if len(cnt) <= 40:
                out.append(f"· {c['name']}（{len(cnt)} 种）：" + "、".join(f"{k} {n}" for k, n in top[:40]))
            else:
                out.append(f"· {c['name']}（{len(cnt)} 个不同值，出现最多的）：" + "、".join(f"{k} {n}" for k, n in top[:12]))
            c["distinct"] = len(cnt)
    # 分组小计：挑 1~2 个「种类不多」的文字列（省区、类型、状态这类），算每组的行数和数字列合计
    numc = [i for i, c in enumerate(cols) if c["kind"] == "num" and not idlike(c["name"])][:5]
    order = ["省", "地区", "大区", "区域", "片区", "城市", "状态", "是否", "阶段", "类型", "类别", "型号", "产品", "渠道", "行业"]
    pref = lambda c: next((k for k, w in enumerate(order) if w in c["name"]), len(order))
    gcols = sorted([i for i, c in enumerate(cols) if c["kind"] == "text" and not idlike(c["name"]) and 2 <= c.get("distinct", 0) <= 40],
                   key=lambda i: (pref(cols[i]), cols[i]["distinct"]))[:2]
    for g in gcols:
        grp = {}
        for _, r in data:
            k = str(r[g]).strip()[:30] if g < len(r) and r[g] not in (None, "") else "（空）"
            a = grp.setdefault(k, [0] + [0.0] * len(numc))
            a[0] += 1
            for j, c in enumerate(numc):
                x = _num(r[c]) if c < len(r) else None
                if x is not None:
                    a[j + 1] += x
        hdr = " | ".join(["行数"] + [cols[c]["name"] for c in numc])
        by = (lambda x: -x[1][-1]) if numc else (lambda x: -x[1][0])
        lines = [f"{n}. {k}：" + " | ".join([str(a[0])] + [_fmt_n(x) for x in a[1:]]) for n, (k, a) in enumerate(sorted(grp.items(), key=by), 1)]
        tops = []
        for j, c in enumerate(["行数"] + [cols[c]["name"] for c in numc]):
            hi = max(grp.items(), key=lambda x: x[1][j])
            lo = min(grp.items(), key=lambda x: x[1][j])
            tops.append(f"{c}最高 {hi[0]}、最低 {lo[0]}")
        out.append(f"按「{cols[g]['name']}」分组小计（{hdr}；已按{(cols[numc[-1]]['name'] if numc else '行数')}从高到低排好，排名直接用这里的，不要自己比）：\n"
                   + "\n".join(lines) + "\n" + "；".join(tops))
    if len(gcols) == 2 and numc:
        a, b = gcols
        cross, m = {}, numc[-1]          # 最后一个数字列通常是金额
        for _, r in data:
            ka = str(r[a]).strip()[:20] if a < len(r) and r[a] not in (None, "") else "（空）"
            kb = str(r[b]).strip()[:20] if b < len(r) and r[b] not in (None, "") else "（空）"
            v = cross.setdefault((ka, kb), [0, 0.0])
            v[0] += 1
            v[1] += (_num(r[m]) if m < len(r) else None) or 0
        if len(cross) <= 150:
            out.append(f"按「{cols[a]['name']} × {cols[b]['name']}」交叉（行数 / {cols[m]['name']}合计）：" + "；".join(f"{x}/{y} {n[0]} / {_fmt_n(n[1])}" for (x, y), n in sorted(cross.items())))
    out.append("样例（前 15 行）：\n" + "\n".join(" | ".join(fmt_cell(v)[:16] for v in r[:ncol]).rstrip(" |") for _, r in data[:15]))
    return "\n".join(out)


_CELL = re.compile(rb"\sr=[\"']([A-Z]{1,3})(\d{1,7})[\"']")
_FILLED = re.compile(rb"<(?:\w+:)?c\b[^>]*?\sr=[\"']([A-Z]{1,3})\d{1,7}[\"'][^>]*(?<!/)>(?!</)")
_LETTERS = {}


def _real_size(wb, ws, cols):
    """真正有内容的最后一行、最后一列（cols=False 就不数列）。只翻一遍原文找位置，不解析，几十万行也只要零点几秒。"""
    row = col = 0
    with wb._archive.open(ws._worksheet_path) as fh:
        left = b""
        while True:
            more = fh.read(1 << 22)
            left += more
            at = max(left.rfind(b"</v>"), left.rfind(b":v>"), left.rfind(b"</is>"), left.rfind(b":is>"))
            if at >= 0:
                near = _CELL.findall(left, max(0, at - 40000), at)
                row = int(near[-1][1]) if near else row
            if cols:
                for x in set(_FILLED.findall(left)):
                    if x not in _LETTERS:
                        _LETTERS[x] = sum((c - 64) * 26 ** k for k, c in enumerate(reversed(x)))
                    col = max(col, _LETTERS[x])
            left = left[-400:]
            if not more:
                return row, col


def open_book(path):
    """只读打开一个 Excel（只要数值，省内存）。读表都用这个，不要自己调 load_workbook(read_only=True)。
    文件自己写的「一共几行几列」常常不对：系统导出的没写或写成只有一格，会被当成空表；整列设过格式的写到第一百多万行、一万多列，
    照着读一遍能把内存撑爆。这两种都按真正有内容的范围来。"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        r, c = ws.max_row or 0, ws.max_column or 0
        if not hasattr(ws, "_worksheet_path") or 1 < r <= 5000 and 0 < c <= 300:
            continue
        rows, cols = _real_size(wb, ws, r <= 1 or not 0 < c <= 300)
        if rows:
            ws._max_row, ws._max_column = rows, cols or c
        elif r <= 1:                                                   # 每格都没写位置的：老老实实数一遍
            ws.reset_dimensions()
            try:
                ws.calculate_dimension(force=True)
            except Exception:
                pass
        else:
            ws._max_row, ws._max_column = min(r, 5000), min(c, 300) or 1
    return wb


def _sheets(path, max_col=80, max_rows=200000):
    """逐张读可见的工作表：(表名, [(行号, 值, 数字格式)])，跳过空行和发件人隐藏的行。"""
    from .splitter import hidden_rows
    hid = hidden_rows(path)
    wb = open_book(path)
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            skip, rows = hid.get(ws.title, set()), []
            for rn, row in enumerate(ws.iter_rows(max_col=max_col), 1):
                if rn in skip:
                    continue
                vals = [getattr(c, "value", None) for c in row]
                if any(v not in (None, "") for v in vals):
                    rows.append((rn, vals, [getattr(c, "number_format", None) for c in row]))
                if len(rows) >= max_rows:
                    break
            if rows:
                yield ws.title, rows
    finally:
        wb.close()


def _lines(rows, cell=20, keep=None):
    """表格转成一行行文字；两行表头合成一行完整的列名。keep：最多给几行数据，超出会写明。"""
    from .forward import fmt_cell
    first, last, names = find_header([r[1] for r in rows])
    row = lambda r: " | ".join(fmt_cell(v, nf)[:cell] for v, nf in zip(r[1], r[2])).rstrip(" |")
    out = [row(r) for r in rows[:first]]
    out.append(" | ".join(names) if last > first else row(rows[first]))
    body = rows[last + 1:]
    out += [row(r) for r in (body if keep is None else body[:keep])]
    if keep is not None and len(body) > keep:
        out.append(f"……（后面还有 {len(body) - keep} 行）")
    return out


def _cap(text, max_chars):
    return text if len(text) <= max_chars else text[:max_chars] + "\n……（内容太长，后面省略）"


def _big(path):
    return os.path.getsize(path) > 400_000


def preview_text(path, max_rows=25, max_chars=6000):
    """每张表的列名和前几行，给 AI 了解这是什么表。"""
    return osutil.aside(_preview_text, path, max_rows, max_chars, when=_big(path))


def _preview_text(path, max_rows, max_chars):
    return _cap("\n\n".join(f"【工作表 {t}】\n" + "\n".join(_lines(rows, keep=max_rows)) for t, rows in _sheets(path, max_rows=100000)), max_chars)


def table_digest(path, max_chars=12000):
    """给 AI 看的表格：小表整张原样给；大表（几百、几千行）由程序算好合计、分布、分组小计，再附几行样例。"""
    return osutil.aside(_table_digest, path, max_chars, when=_big(path))


def _table_digest(path, max_chars):
    parts = []
    for title, rows in _sheets(path):
        if len(rows) <= SMALL_TABLE:
            parts.append(f"【工作表 {title}】\n" + "\n".join(_lines(rows)))
        else:
            first, last, names = find_header([r[1] for r in rows])
            parts.append(_sheet_digest(title, [(rn, vals) for rn, vals, _ in rows], first, last, names))
    return _cap("\n\n".join(parts), max_chars)


def piece_text(path, max_rows=40, max_chars=14000):
    """一份拆出来的数据，给 AI 写正文用：每行写成「列名：值」，不会看错列，也不会漏掉靠右的列。行数多时改用汇总。"""
    from .forward import fmt_cell
    parts = []
    for title, rows in _sheets(path):
        first, last, names = find_header([r[1] for r in rows])
        body = rows[last + 1:]
        if len(body) > max_rows:
            return table_digest(path, max_chars)
        if sum(1 for v in rows[last][1] if _t(v)) < 3 or not body:        # 说明文字之类，不是数据表
            parts.append(f"【工作表 {title}】\n" + "\n".join(_lines(rows, cell=200)))
            continue
        name = lambda i: names[i] if i < len(names) else f"第{i + 1}列"
        parts.append(f"【工作表 {title}】共 {len(body)} 行数据\n" + "\n".join(
            f"{n}. " + "；".join(f"{name(i)}：{fmt_cell(v, nf)[:60]}" for i, (v, nf) in enumerate(zip(vals, nfs)) if v not in (None, ""))
            for n, (_, vals, nfs) in enumerate(body, 1)))
    text = "\n\n".join(parts)
    return text if len(text) <= max_chars else table_digest(path, max_chars)
