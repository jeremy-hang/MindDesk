"""回收汇总：把各人回信里交回的表合并成一张总表（拆分分发的反向操作）。

- 以第一份交回的表为模板（保留表头、列宽、格式），其他人的数据行按顺序接在后面，格式一起带上；
- 每张表按自动识别的拆分列（地区 / 分组 / 人名）找数据从哪一行开始；
- 第一张加「回收情况」：谁交了、交了几行、谁还没交；交回的表里混进别人数据的，标出来；
- 只读交回的附件，生成新文件，不改任何原件。
"""
import copy
import datetime as dt
import os
import re

from . import engine, mail, osutil
from .analyzer import clean_subject

openpyxl = osutil.lazy("openpyxl")

TABLE_EXT = (".xlsx", ".xlsm", ".xls", ".csv")


def _to_xlsx(path, work):
    from .forward import csv_to_xlsx, xls_to_xlsx
    low = path.lower()
    if low.endswith(".xls"):
        return xls_to_xlsx(path, os.path.join(work, "转换"))
    if low.endswith(".csv"):
        return csv_to_xlsx(path, os.path.join(work, "转换"))
    return path


def _copy_cell(src, dst):
    dst.value = src.value
    if src.has_style:
        dst.font = copy.copy(src.font)
        dst.fill = copy.copy(src.fill)
        dst.border = copy.copy(src.border)
        dst.alignment = copy.copy(src.alignment)
        dst.number_format = src.number_format


def _last_row(ws, start):
    last = start - 1
    for row in ws.iter_rows(min_row=start, max_row=ws.max_row):
        if any(c.value not in (None, "") for c in row[:80]):
            last = row[0].row
    return last


def merge(msg_id):
    from . import splitter
    from .forward import targets_of
    cfg = engine.load_config()
    st = engine.load_state()
    w = (st.get("waits") or {}).get(str(msg_id))
    if not w:
        raise ValueError("找不到这条等待记录")
    work = os.path.join(engine.DATA, "attachments", str(msg_id), "回收")
    os.makedirs(work, exist_ok=True)
    tg = targets_of(cfg)
    matcher = splitter.Matcher(list(tg.values()))

    got, missing, notes = [], [], []
    for e, p in w["people"].items():
        who = p.get("label") or p.get("name") or e
        if not p.get("reply_msg"):
            missing.append(who)
            continue
        tables = [f for f in (p.get("files") or []) if f.lower().endswith(TABLE_EXT)]
        if not tables:
            notes.append(f"{who} 回信了，但没有附表格")
            missing.append(who)
            continue
        d = os.path.join(work, re.sub(r"[\\/:*?\"<>|]", "_", who))
        try:
            saved = mail.save_attachments(p["reply_msg"], d)
        except Exception as ex:
            notes.append(f"{who} 的附件读取失败：{ex}")
            missing.append(who)
            continue
        for f in saved:
            if f.lower().endswith(TABLE_EXT):
                x = _to_xlsx(f, work)
                if x:
                    got.append({"who": who, "label": p.get("label") or "", "name": p.get("name") or "", "file": x,
                                "time": p.get("replied_at")})
                break
    if not got:
        raise ValueError("还没有人交回表格" + ("（" + "；".join(notes) + "）" if notes else ""))

    # 模板：第一份交回的表；每张表按「段」合并：表头区只取模板的，每段的段表头只取一次，各人这一段的数据放在一起
    base = openpyxl.load_workbook(got[0]["file"], data_only=True)
    # 结构（按哪一列、数据从第几行开始）优先用原始总表的：拆出去的文件表头和原表一模一样，
    # 而交回的表可能只剩一两行数据，单靠它自己认不准
    orig = {}
    import glob
    for f in sorted(glob.glob(os.path.join(engine.DATA, "attachments", str(msg_id), "原件", "*.xls*")) +
                    glob.glob(os.path.join(engine.DATA, "attachments", str(msg_id), "转换", "*.xlsx"))):
        if not f.lower().endswith((".xlsx", ".xlsm")):
            continue
        try:
            for sh in splitter.analyze_workbook(f, {}, set(tg), matcher):
                if not sh.get("hidden") and sh.get("col") and sh["sheet"] not in orig:
                    orig[sh["sheet"]] = sh
        except Exception:
            pass
    plans = {}
    for g in got:
        own = {s["sheet"]: s for s in splitter.analyze_workbook(g["file"], {}, set(tg), matcher) if not s.get("hidden")}
        plans[g["file"]] = {k: (orig.get(k) if orig.get(k) else v) for k, v in own.items()}
    books = {got[0]["file"]: base}
    for g in got[1:]:
        try:
            books[g["file"]] = openpyxl.load_workbook(g["file"], data_only=True)
        except Exception as ex:
            notes.append(f"{g['who']} 的表打不开：{ex}")
    rows_by = {g["who"]: 0 for g in got}
    warn = []

    def sections(ws, data_row, col, g):
        """把一张表的数据区分成段：[(段号, 段表头行[], 数据行[])]；同时检查混进来的别人数据。"""
        secs, cur = [], [0, [], []]
        last = _last_row(ws, data_row)
        in_head = False
        for r in range(data_row, last + 1):
            vals = [c.value for c in ws[r][:80]]
            if not any(v not in (None, "") for v in vals):
                in_head = False
                continue
            v = ws.cell(r, col).value if col else None
            if col and splitter.is_header_word(v) and not splitter._has_num(vals):
                secs.append(cur)
                cur = [cur[0] + 1, [r], []]
                in_head = True
                continue
            k = splitter.resolve(v, matcher) if col else None
            if in_head and k is None and not splitter._has_num(vals):
                cur[1].append(r)                       # 段表头下面的小表头
                continue
            in_head = False
            if col and k is None and not splitter._has_num(vals):
                continue                               # 段标题 / 说明文字：用模板里的
            if col and k and k != splitter.IGNORE and g["label"] and k not in g["label"].split("、") \
                    and k != g["name"] and len(warn) < 12:
                warn.append(f"{g['who']} 交回的「{ws.title}」第 {r} 行是 {k} 的数据")
            cur[2].append(r)
        secs.append(cur)
        return secs

    for idx, ws in enumerate(list(base.worksheets)):
        sp = plans[got[0]["file"]].get(ws.title) or {}
        col, data_row = sp.get("col"), sp.get("data_row") or 2
        parts = []                                     # (来源表, 来源 g, 段)
        for g in got:
            wb2 = books.get(g["file"])
            if not wb2:
                continue
            ws2 = wb2[ws.title] if ws.title in wb2.sheetnames else (
                wb2.worksheets[0] if len(wb2.sheetnames) == 1 and len(base.sheetnames) == 1 else None)
            if ws2 is None:
                continue
            sp2 = plans[g["file"]].get(ws2.title) or {}
            parts.append((ws2, g, sections(ws2, sp2.get("data_row") or data_row, sp2.get("col") or col, g)))
        order = []                                     # 新表的行：(来源表, 行号)
        for r in range(1, data_row):
            order.append((ws, r))
        n_secs = max((len(p[2]) for p in parts), default=1)
        for k in range(n_secs):
            head_done = False
            for ws2, g, secs in parts:
                if k >= len(secs):
                    continue
                _, heads, data = secs[k]
                if heads and not head_done:
                    if order and k > 0:
                        order.append((None, None))     # 段之间空一行
                    order += [(ws2, r) for r in heads]
                    head_done = True
                order += [(ws2, r) for r in data]
                rows_by[g["who"]] += len(data)
        new = base.create_sheet(ws.title + "_合并", idx)
        for key, dim in ws.column_dimensions.items():
            new.column_dimensions[key].width = dim.width
            new.column_dimensions[key].hidden = dim.hidden
        new.sheet_format = copy.copy(ws.sheet_format)
        new.freeze_panes = ws.freeze_panes
        for m in ws.merged_cells.ranges:               # 表头区的合并单元格保留
            if m.max_row < data_row:
                new.merge_cells(str(m))
        for i2, (src, r) in enumerate(order, 1):
            if src is None:
                continue
            for c in src[r][:max(src.max_column, 1)]:
                if c.__class__.__name__ == "MergedCell":
                    continue
                _copy_cell(c, new.cell(i2, c.column))
            d = src.row_dimensions[r]
            if d.height:
                new.row_dimensions[i2].height = d.height
            if d.hidden:
                new.row_dimensions[i2].hidden = True
        title = ws.title
        base.remove(ws)
        new.title = title
    for f, b in books.items():
        if b is not base:
            b.close()

    # 回收情况
    from openpyxl.styles import Alignment, Font, PatternFill
    sm = base.create_sheet("回收情况", 0)
    head = ["对象", "姓名", "回复时间", "交回行数", "状态"]
    sm.append(head)
    for c in sm[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="4F46E5")
        c.alignment = Alignment(horizontal="center")
    for g in got:
        sm.append([g["label"] or g["who"], g["name"], (g["time"] or "").replace("T", " ")[:16], rows_by.get(g["who"], 0), "已交回"])
        sm.cell(sm.max_row, 4).number_format = "0"
    for m in missing:
        sm.append([m, "", "", 0, "未交"])
        sm.cell(sm.max_row, 4).number_format = "0"
        for c in sm[sm.max_row]:
            c.font = Font(color="E5484D")
    if warn or notes:
        sm.append([])
        for x in warn + notes:
            sm.append([x])
    for i, wdt in enumerate([16, 12, 18, 10, 10], 1):
        sm.column_dimensions[openpyxl.utils.get_column_letter(i)].width = wdt
    base.active = 0
    stem = re.sub(r"[\\/:*?\"<>|]", "_", clean_subject(w["subject"]))[:40]
    out = os.path.join(work, f"汇总-{stem}-{dt.datetime.now():%m%d-%H%M}.xlsx")
    base.save(out)
    base.close()
    info = {"file": out, "time": engine.now().isoformat(), "got": [g["who"] for g in got], "missing": missing,
            "rows": rows_by, "warnings": warn, "notes": notes}
    with engine._lock:
        st = engine.load_state()
        st["waits"][str(msg_id)]["merged"] = info
        engine.save_state(st)
    engine.log(f"已合并回收的表：{out}（{len(got)} 份，缺 {len(missing)} 份）")
    return info
