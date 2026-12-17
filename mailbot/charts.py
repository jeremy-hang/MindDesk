"""图表：把一份表格变成折线、柱状、条形、占比图要用的数据；每天记一次数字，用来画变化趋势。

不懂任何行业，只认三件事：哪一列（或哪几个列名）是日期，哪些列是数字，每行叫什么。
画法在看板设置的 chart 里：
  ""      自动：数据里有日期 / 月份就画折线，没有就照原来的样子显示
  table   表格        line   折线      column 柱状      bar    条形（横着排，适合名称长的）
  share   占比        trend  每天变化（用 MindDesk 自己记下的历史数字）
历史存在 data/boards/<编号>.hist.json，只在本机，删除时一起删。
"""
import datetime as dt
import json
import os
import re
import threading

KINDS = ("", "table", "line", "column", "bar", "share", "trend")
MAX_SERIES, MAX_BARS, MAX_SLICES, MAX_POINTS, MAX_DAYS, MAX_KEYS = 5, 12, 6, 400, 400, 60
_T = [re.compile(p, re.I) for p in (
    r"(?:19|20)\d{2}[-/.年](?:1[0-2]|0?[1-9])(?:[-/.月](?:3[01]|[12]\d|0?[1-9])日?|月)?(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?",
    r"(?:19|20)\d{2}(?:年|财年)?", r"(?:1[0-2]|0?[1-9])月(?:(?:3[01]|[12]\d|0?[1-9])日?)?", r"(?:(?:19|20)\d{2}[-年 ]?)?(?:第?\d{1,2}周|W\d{1,2})",
    r"(?:(?:19|20)\d{2}[-年 ]?)?(?:Q[1-4]|第?[一二三四1-4]季度)", r"(?:(?:19|20)\d{2}[-年 ]?)?(?:[一二三四五六七八九十]|十一|十二)月",
    r"(?:周|星期)[一二三四五六日天]", r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?: \d{4})?")]
_lock = threading.Lock()


def is_time(v):
    v = str(v or "").strip()
    return bool(v) and any(p.fullmatch(v) for p in _T)


def _date(v):
    """能排先后的日期；只有「3月」「周一」这种没有年份的返回 None，按原来的顺序。"""
    m = re.match(r"((?:19|20)\d{2})(?:[-/.年](1[0-2]|0?[1-9])(?:[-/.月](3[01]|[12]\d|0?[1-9]))?)?", str(v).strip())
    return (int(m[1]), int(m[2] or 0), int(m[3] or 0)) if m and not re.search(r"Q|季|周|W|[一二三四五六七八九十]月", str(v), re.I) else None


def _val(v, fmt=""):
    """格子里的数字；百分比统一成 86 这种写法。"""
    from .boards import _num
    n = _num(v)
    if n is None:
        return None
    return round(n * 100, 4) if str(v).strip().endswith("%") or fmt == "pct" else n


def _unit(s, i, fmt=""):
    return "%" if fmt or sum(str(r[i]).strip().endswith("%") for r in s["rows"]) * 2 > len(s["rows"]) else ""


def _numeric(s, i):
    vs = [r[i] for r in s["rows"] if str(r[i]).strip()]
    return bool(vs) and sum(_val(v) is not None for v in vs) > 0.5 * len(vs)


def shape(s):
    """日期在哪：("wide", [列…]) 列名就是日期；("time", 列) 有一列是日期；没有返回 None。"""
    w = [i for i, h in enumerate(s["headers"]) if is_time(h) and _numeric(s, i)]
    if len(w) >= 3:
        return "wide", w
    for i, h in enumerate(s["headers"]):
        vs = [r[i] for r in s["rows"] if str(r[i]).strip()]
        if len(set(vs)) >= 3 and sum(is_time(v) for v in vs) >= 0.8 * len(vs):
            return "time", i
    return None


def _series_cols(s, use, skip=()):
    """要画的数字列：选过的列里是数字的；一列都没有就取前几个数字列。"""
    pick = [(s["headers"].index(c["h"]), c.get("label") or c["h"], c.get("fmt") or "") for c in use["cols"]]
    out = [x for x in pick if x[0] not in skip and _numeric(s, x[0])]
    return (out or [(i, s["labels"].get(h) or h, "") for i, h in enumerate(s["headers"]) if h and i not in skip and _numeric(s, i)])[:MAX_SERIES]


def _rows(s, k, names, limit):
    by = {}
    for r in s["rows"]:
        if r[k]:
            by.setdefault(r[k], r)
    return [by[n] for n in names if n in by] or list(by.values())[:limit]


def kinds(s, name_col, use):
    """这份数据能画哪几种图，给编辑页和看板页的切换按钮用。"""
    if not s:
        return []
    t = shape(s)
    cols = _series_cols(s, use, (name_col, t[1]) if t and t[0] == "time" else (name_col,))
    if not cols:
        return ["", "table"]
    out = ["", "table"] + (["line"] if t else []) + ["column", "bar"]
    i, _, f = cols[0]
    vs = [v for v in (_val(r[i]) for r in s["rows"]) if v is not None]
    if not _unit(s, i, f) and len(vs) > 1 and min(vs) >= 0 and sum(vs) > 0 and not (t and t[0] == "time"):
        out.append("share")
    return out + ([] if t else ["trend"])


def build(s, name_col, use, kind, history=None):
    """画图要用的数据 {kind, x, series: [{name, unit, v}], note}；不该画图时返回 None。"""
    if not s or kind == "table":
        return None
    t = shape(s)
    if kind == "trend":
        return _trend(history or {}, use)
    if kind == "line" or (not kind and t):
        return _line(s, t, name_col, use, auto=not kind)
    if not kind:
        return None
    tc = t[1] if t and t[0] == "time" else None
    k = tc if tc is not None else name_col
    cols = _series_cols(s, use, (k, name_col))
    if not cols:
        return None
    rows = _rows(s, k, use["rows"], MAX_BARS)
    if tc is not None:
        rows = _rows(s, k, [], 10 ** 6)[-MAX_BARS:]
    total = len({r[k] for r in s["rows"] if r[k]})
    note = f"共 {total} 项，显示{'最近' if tc is not None else '其中'} {len(rows)} 项" if total > len(rows) else ""
    if kind == "share":
        i, label, _ = cols[0]
        pts = sorted(((r[k], _val(r[i]) or 0) for r in (_rows(s, k, use["rows"], 10 ** 6))), key=lambda p: -p[1])
        pts = [p for p in pts if p[1] > 0]
        if not pts or any((_val(r[i]) or 0) < 0 for r in s["rows"]):
            return None
        if len(pts) > MAX_SLICES:
            pts = pts[:MAX_SLICES - 1] + [("其他", sum(p[1] for p in pts[MAX_SLICES - 1:]))]
        return {"kind": "share", "x": [p[0] for p in pts], "series": [{"name": label, "unit": "", "v": [p[1] for p in pts]}], "note": ""}
    return {"kind": kind, "x": [r[k] for r in rows], "note": note,
            "series": [{"name": label, "unit": _unit(s, i, f), "v": [_val(r[i], f) for r in rows]} for i, label, f in cols]}


def _line(s, t, k, use, auto):
    if t and t[0] == "wide":
        xs = t[1]
        rows = _rows(s, k, use["rows"], MAX_SERIES)[:MAX_SERIES]
        n = len({r[k] for r in s["rows"] if r[k]})
        return {"kind": "line", "x": [s["headers"][i] for i in xs], "note": f"共 {n} 项，显示其中 {len(rows)} 项" if n > len(rows) else "",
                "series": [{"name": r[k], "unit": _unit(s, xs[0]), "v": [_val(r[i]) for i in xs]} for r in rows]}
    tc = t[1] if t else k
    rows = [r for r in s["rows"] if str(r[tc]).strip()]
    if all(_date(r[tc]) for r in rows):
        rows = sorted(rows, key=lambda r: (_date(r[tc]), str(r[tc])))
    xs = list(dict.fromkeys(r[tc] for r in rows))
    cols = _series_cols(s, use, (tc,))
    if not cols or not xs:
        return None
    note = ""
    if len(xs) < 0.9 * len(rows):                                # 同一天有好几行：按类别分成几条线，分不开的加起来
        cat = _category(s, rows, tc, {c[0] for c in cols})
        i, label, f = cols[0]
        unit = _unit(s, i, f)
        if cat is None and auto:
            return None
        if cat is not None:
            total = {}
            for r in rows:
                total[r[cat]] = total.get(r[cat], 0) + abs(_val(r[i], f) or 0)
            names = [n for n in use["rows"] if n in total][:MAX_SERIES] or sorted(total, key=lambda n: -total[n])[:MAX_SERIES]
            if len(total) > len(names):
                note = f"共 {len(total)} 类，显示其中 {len(names)} 类"
        else:
            names, note = [label], f"同一时间有多行，按{'平均' if unit else '合计'}显示"
        got = {}
        for r in rows:
            v = _val(r[i], f)
            if v is not None:
                got.setdefault((r[cat] if cat is not None else label, r[tc]), []).append(v)
        one = lambda v: None if not v else round(sum(v) / len(v), 4) if unit else round(sum(v), 4)
        series = [{"name": n, "unit": unit, "v": [one(got.get((n, x))) for x in xs]} for n in names]
        if cat is not None and len(cols) > 1:
            note = "、".join(x for x in (note, f"画的是「{label}」") if x)
    else:
        by = {}
        for r in rows:
            by.setdefault(r[tc], r)
        series = [{"name": label, "unit": _unit(s, i, f), "v": [_val(by[x][i], f) for x in xs]} for i, label, f in cols]
    return {"kind": "line", "x": xs[-MAX_POINTS:], "series": [dict(z, v=z["v"][-MAX_POINTS:]) for z in series], "note": note}


def _category(s, rows, tc, skip):
    """同一天有多行时，按哪一列分成几条线：和日期合起来基本不重复、种类最少的文字列。"""
    best = None
    for i in range(len(s["headers"])):
        if i == tc or i in skip or _numeric(s, i):
            continue
        n = len({r[i] for r in rows})
        if 2 <= n <= 60 and len({(r[tc], r[i]) for r in rows}) >= 0.9 * len(rows) and (best is None or n < best[0]):
            best = (n, i)
    return best and best[1]


# ---------------- 每天记一次 ----------------
def _path(bid):
    from . import engine
    d = os.path.join(engine.DATA, "boards")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return os.path.join(d, re.sub(r"\W", "", str(bid)) + ".hist.json")


def history(bid):
    """{"days": {"2026-12-16": {名称: 数值}}, "unit": {名称: 单位}}"""
    try:
        with open(_path(bid), encoding="utf-8") as f:
            h = json.load(f)
        return h if isinstance(h.get("days"), dict) else {"days": {}, "unit": {}}
    except (OSError, ValueError):
        return {"days": {}, "unit": {}}


def record(bid, day, vals, units):
    """记下某一天的数字；同一天再记就覆盖，没有变化不写盘。"""
    if not vals or not re.fullmatch(r"\d{4}-\d\d-\d\d", day or ""):
        return
    vals = dict(list(vals.items())[:MAX_KEYS])
    with _lock:
        h = history(bid)
        unit = {**h.get("unit", {}), **{k: u for k, u in units.items() if k in vals}}
        now = {**h["days"].get(day, {}), **vals}
        if h["days"].get(day) == now and unit == h.get("unit"):
            return
        h["days"][day] = now
        h["days"] = dict(sorted(h["days"].items())[-MAX_DAYS:])
        _save(bid, {"days": h["days"], "unit": unit})


def _save(bid, h):
    p = _path(bid)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False)
    os.chmod(p + ".tmp", 0o600)
    os.replace(p + ".tmp", p)


def forget(bid, day=None):
    """删掉某一天的记录；不给日期就全部删掉。"""
    with _lock:
        if day:
            h = history(bid)
            if h["days"].pop(day, None) is not None:
                _save(bid, h)
        elif os.path.exists(_path(bid)):
            os.remove(_path(bid))


def points(s, name_col, use):
    """一份表格里每天要记的数字：选中的行（没选就前几行）× 选中的数字列。"""
    if not s or shape(s):                                        # 自己带日期的不用记
        return {}, {}
    cols = _series_cols(s, use, (name_col,))
    vals, units = {}, {}
    for r in _rows(s, name_col, use["rows"], MAX_BARS):
        for i, label, f in cols:
            v = _val(r[i], f)
            if v is not None:
                key = r[name_col] if len(cols) == 1 else f"{r[name_col]} {label}"
                vals[key], units[key] = v, _unit(s, i, f)
    return vals, units


def _trend(h, use):
    days = sorted(h.get("days") or {})[-MAX_POINTS:]
    if not days:
        return {"kind": "line", "x": [], "series": [], "note": "从今天开始每天记一次，明天起能看到变化"}
    last = h["days"][days[-1]]
    labels = [c.get("label") or c["h"] for c in use["cols"]]
    first = next((l for l in labels if any(k.endswith(" " + l) for k in last)), "")     # 有好几列时画第一个数字列
    keys = [k for k in last if not first or k.endswith(" " + first)]
    names = keys[:MAX_SERIES]
    cut = len(first) + 1 if first else 0
    return {"kind": "line", "x": days, "note": "、".join(x for x in ("从今天开始每天记一次，明天起能看到变化" if len(days) < 2 else "", f"共 {len(keys)} 项，显示其中 {len(names)} 项" if len(keys) > len(names) else "", f"画的是「{first}」" if first else "") if x),
            "series": [{"name": k[:-cut] if cut else k, "unit": (h.get("unit") or {}).get(k, ""), "v": [h["days"][d].get(k) for d in days]} for k in names]}


def spark(bid, names, limit=60):
    """手动指标的历史：{x: [日期…], v: {名称: [数值…]}}，少于两天就不给。"""
    h = history(bid)
    days = sorted(h["days"])[-limit:]
    return {"x": days, "v": {n: [h["days"][d].get(n) for d in days] for n in names}} if len(days) > 1 else None


def today():
    return dt.date.today().isoformat()
