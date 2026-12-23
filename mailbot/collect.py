"""收表：把各人回信里交回的表合并成一张总表（拆分分发的反向操作）。

发出去时留一份底（keep），每次同步后看谁交了（sweep），收齐了自动合并：
- 拆总表发出去的：填回总表原来的位置，见 fillback；
- 发的是同一张空表，或者没有留底、对不上的：把各人的行接在一起（_stack），做法如下。

- 以第一份交回的表为模板（保留表头、列宽、格式），其他人的数据行按顺序接在后面，格式一起带上；
- 每张表按自动识别的拆分列（地区 / 分组 / 人名）找数据从哪一行开始；
- 第一张加「回收情况」：谁交了、交了几行、谁还没交；交回的表里混进别人数据的，标出来；
- 只读交回的附件，生成新文件，不改任何原件。
"""
import copy
import datetime as dt
import os
import re
import shutil

from . import engine, mail, osutil, reason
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


def _row(ws, r):
    t = [str(c.value).strip() if c.value is not None else "" for c in ws[r][:80]]
    while t and not t[-1]:
        t.pop()
    return tuple(t)


def _dir(wid, *sub):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(wid)):
        raise ValueError("找不到这条等待记录")
    return os.path.join(engine.DATA, "attachments", str(wid), *sub)


def _safe(name):
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", str(name)).strip("._")[:60] or "未命名"


def _is_table(f):
    return str(f).lower().endswith(TABLE_EXT)


def keep(wid, jobs, masters, body, split=True, hint=None):
    """发出要填的表时留一份底：每份发出去的样子、原来的总表。返回记在等待记录里的 collect；没有表、不用收的返回 {}。
    jobs：[(哪一份, 附件路径)]；masters 空着时用这封邮件的原件。"""
    from . import waits
    pieces = {}
    for label, files in jobs:
        for f in files:
            if not _is_table(f):
                continue
            d = _dir(wid, "发出", _safe(label or "共同"))
            os.makedirs(d, exist_ok=True)
            shutil.copy2(f, os.path.join(d, os.path.basename(f)))
            pieces.setdefault(label or "", []).append(os.path.basename(f))
    if not pieces:
        return {}
    for f in masters:
        d = _dir(wid, "原件")
        os.makedirs(d, exist_ok=True)
        shutil.copy2(f, os.path.join(d, os.path.basename(f)))
    return {"split": bool(split), "need": bool(waits.FILL_RE.search(body or "")), "pieces": pieces, **({"hint": {k: v for k, v in hint.items() if k and v}} if hint else {})}


def _sent(w):
    """{哪一份: [发给他的表]}"""
    c = w.get("collect") or {}
    out = {}
    for label, names in (c.get("pieces") or {}).items():
        d = _dir(w["msg_id"], "发出", _safe(label or "共同"))
        fs = [os.path.join(d, n) for n in names if os.path.exists(os.path.join(d, n))]
        if fs:
            out[label] = fs
    return out


def _master(w, sent):
    """哪一张是总表：发出去的文件名都是「总表名-哪一份」。"""
    import glob
    names = [os.path.splitext(os.path.basename(f))[0] for fs in sent.values() for f in fs]
    best = None
    for f in sorted(glob.glob(_dir(w["msg_id"], "原件", "*.xls*")) + glob.glob(_dir(w["msg_id"], "转换", "*.xlsx"))):
        stem = os.path.splitext(os.path.basename(f))[0]
        stem = re.sub(r"\s*-?\s*拆分版\s*", "", stem).strip(" -_") or stem
        n = sum(1 for x in names if x.startswith(stem))
        if f.lower().endswith((".xlsx", ".xlsm")) and n and (best is None or (n, len(stem)) > best[:2]):
            best = (n, len(stem), f)
    return best[2] if best else None


def _hint(w, master, cfg):
    """当时是按哪一列拆的、数据从第几行开始。"""
    from . import splitter
    from .forward import targets_of
    c = w.get("collect") or {}
    tg = list(targets_of(cfg).values())
    tg += [{"name": k, "aliases": [], "kind": "group"} for k in c.get("pieces") or {} if k and k not in {t["name"] for t in tg}]
    opts = {"sheets": {k: {"col": int(v), "mode": "split"} for k, v in (c.get("hint") or {}).items()}}
    return {s["sheet"]: (s["data_row"], s["col"]) for s in splitter.analyze_workbook(master, opts, {t["name"] for t in tg}, splitter.Matcher(tg)) if not s.get("hidden") and s.get("col")}


def _fetch(wid, x):
    """交回来的那封里的表（存过的不再下载）。"""
    d = _dir(wid, "回收", _safe(x["id"]))
    have = [os.path.join(d, f) for f in sorted(os.listdir(d))] if os.path.isdir(d) else []
    if not have and not str(x["id"]).startswith("hand"):
        have = mail.save_attachments(x["id"], d)
    out = []
    for f in have:
        if _is_table(f) and os.path.isfile(f):
            y = _to_xlsx(f, d)
            if y and y not in out:
                out.append(y)
    return out


def _back(w):
    """交回来的都在哪：([{who, label, name, email, file, time, id, pieces}], 有问题的)。"""
    got, notes = [], []
    for e, p in w["people"].items():
        who = p.get("label") if p.get("label") and not (w.get("collect") or {}).get("pieces", {}).get("") else p.get("name") or e
        mails = p.get("mails") or ([{"id": p["reply_msg"], "time": p.get("replied_at") or "", "files": p.get("files") or []}] if p.get("reply_msg") and any(map(_is_table, p.get("files") or [])) else [])
        for x in mails:
            try:
                fs = _fetch(w["msg_id"], x)
            except Exception as ex:
                notes.append(f"{who} 的附件读取失败：{reason.why(ex)}")
                continue
            for f in fs:
                try:
                    openpyxl.load_workbook(f, read_only=True).close()
                except Exception as ex:
                    notes.append(f"{who} 的「{os.path.basename(f)}」打不开：{reason.of_file(f, ex)}")
                    continue
                got.append({"who": who, "label": p.get("label") or "", "name": p.get("name") or "", "email": e, "file": f, "time": x.get("time") or "", "pieces": p.get("pieces") or []})
    return got, notes


def merge(msg_id):
    """合并交回来的表。拆总表发出去的，填回总表原来的位置；发的是同一张空表的，把各人填的行接在一起。"""
    from . import fillback, waits
    cfg = engine.load_config()
    w = (engine.load_state().get("waits") or {}).get(str(msg_id))
    if not w:
        raise ValueError("找不到这条等待记录")
    got, notes = _back(w)
    if not got:
        raise ValueError("还没有人交回表格" + ("（" + "；".join(notes) + "）" if notes else ""))
    left = set(waits.still(w))
    has = {g["email"] for g in got}
    who = lambda e: (w["people"][e].get("label") if len(w["people"][e].get("pieces") or []) else "") or w["people"][e].get("name") or e
    covered = {x for g in got for x in g["pieces"]}
    missing = [who(e) for e, p in w["people"].items() if e not in has and not (p.get("pieces") and set(p["pieces"]) <= covered)]
    said = [who(e) for e, p in w["people"].items() if e not in has and e not in left and p.get("replied_at")]
    if said:
        notes.append(f"{'、'.join(said)} 回了信但没有附表，总表里是原来的内容")
    work = _dir(w["msg_id"], "回收")
    os.makedirs(work, exist_ok=True)
    stem = _safe(clean_subject(w["subject"]))[:40]
    out = os.path.join(work, f"汇总-{stem}-{dt.datetime.now():%m%d-%H%M%S}.xlsx")
    info = None
    sent = _sent(w)
    master = _master(w, sent) if sent and (w.get("collect") or {}).get("split") else None
    if master:
        try:
            hint = _hint(w, master, cfg)
            parts, odd = [], []
            for g in got:
                mine = [(l, f) for l in g["pieces"] or sent for f in sent.get(l) or []]
                score, label, base = max(((fillback.quality(f, g["file"], hint), l, f) for l, f in mine), default=(0, "", ""), key=lambda x: x[0])
                if base and (score > 0 or len(mine) == 1):
                    parts.append({"who": g["who"], "label": label, "sent": base, "back": g["file"], "time": g["time"]})
                else:
                    odd.append(f"{g['who']} 的「{os.path.basename(g['file'])}」和发给他的不是同一张表，没有合进来")
            if not parts:
                raise fillback.NotFit("；".join(odd))
            out = out[:-5] + os.path.splitext(master)[1].lower()
            r = fillback.fill(master, out, parts, hint)
            notes += [f"{x} 交回的表和发出去时一样，一格都没填" for x in r["same"]]
            notes += [f"{k} 还有 {len(v)} 格没填：{'、'.join(x.split(' ', 1)[1] for x in v[:6])}{' 等' if len(v) > 6 else ''}" for k, v in r["blank"].items() if k not in r["same"]]
            info = {"file": out, "got": list(dict.fromkeys(x["who"] for x in parts)), "rows": r["rows"], "warnings": r["notes"] + odd, "notes": notes, "filled": r["filled"], "added": r["added"], "way": "fill"}
        except fillback.NotFit as e:
            engine.log(f"填不回原来的总表，改成接在一起：{e}")
            notes.append("没法按原来的位置填回总表，改成把各人的行接在一起")
    if not info:
        info = _stack(w, got, missing, notes, work, out if out.endswith(".xlsx") else os.path.splitext(out)[0] + ".xlsx", cfg)
        info["way"] = "stack"
    info.update(time=engine.now().isoformat(), missing=missing, sig=_sig(w))
    with engine._lock:
        st = engine.load_state()
        x = st["waits"].get(str(msg_id))
        if x:
            x["merged"] = info
            x.pop("merge_err", None)
            engine.save_state(st)
    engine.log(f"已合并交回的表：{info['file']}（{len(info['got'])} 份，缺 {len(missing)} 份）")
    return info


def _sig(w):
    """交来的有没有变化：每封交表的邮件编号。"""
    return "|".join(sorted(x["id"] for p in w["people"].values() for x in p.get("mails") or [])) + "#" + str(len([1 for p in w["people"].values() if p.get("replied_at")]))


def _claim(w, cfg):
    """拿不准是不是交表的那些邮件（同事代交、换了主题和文件名）：打开表和发出去的比，像才算。返回 {邮件编号: (算谁的, 是不是代交)}。"""
    from . import fillback
    out, sent = {}, _sent(w)
    if not sent:
        return out
    master = _master(w, sent) if (w.get("collect") or {}).get("split") else None
    hint = _hint(w, master, cfg) if master else None
    for x in w.get("maybe") or []:
        best = (0, "")
        for f in _fetch(w["msg_id"], x):
            for l, fs in sent.items():
                for s in fs:
                    try:
                        best = max(best, (fillback.quality(s, f, hint), l))
                    except Exception:
                        continue
        if best[0] < .6:
            continue
        if x["email"] in w["people"]:
            out[x["id"]] = (x["email"], False)
        else:
            own = [e for e, p in w["people"].items() if best[1] in (p.get("pieces") or [])]
            if own and best[1]:
                out[x["id"]] = (own[0], True)
    return out


def hand(msg_id, email, name, data_b64):
    """对方用别的方式交来的表（微信、当面）：你替他传上来，算他交了。"""
    import base64
    from . import waits
    if not _is_table(name):
        raise ValueError("请选 Excel 或 CSV 表格")
    raw = base64.b64decode(str(data_b64).split(",", 1)[-1])
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("文件太大（超过 25MB）")
    hid = f"hand{dt.datetime.now():%m%d%H%M%S%f}"
    st = engine.load_state()
    if email.lower() not in ((st.get("waits") or {}).get(str(msg_id)) or {}).get("people", {}):
        raise ValueError("找不到这条等待记录")
    d = _dir(msg_id, "回收", hid)
    os.makedirs(d, exist_ok=True)
    fn = _safe(os.path.splitext(os.path.basename(name))[0]) + os.path.splitext(name)[1].lower()
    with open(os.path.join(d, fn), "wb") as f:
        f.write(raw)
    with engine._lock:
        st = engine.load_state()
        waits.got_in(st["waits"][str(msg_id)]["people"][email.lower()], {"id": hid, "time": engine.now().isoformat()[:19], "attachments": [fn]}, by="你传的")
        engine.save_state(st)
    sweep([str(msg_id)])
    return True


def sweep(only=None):
    """每次同步后：认一认拿不准的，收齐了就自动合并，之后又有人补交就重新合并。返回合并了几件。"""
    from . import notices, waits
    cfg, n = engine.load_config(), 0
    for wid, w in list((engine.load_state().get("waits") or {}).items()):
        if not w.get("collect") or w.get("status") != "open" or only and wid not in only:
            continue
        try:
            if w.get("maybe"):
                who = _claim(w, cfg)
                with engine._lock:
                    st = engine.load_state()
                    w = st["waits"][wid]
                    seen = {x["id"] for x in w.pop("maybe", [])}
                    old = {x["id"]: x for x in (engine.load_state()["waits"][wid].get("maybe") or [])}
                    for i, (e, proxy) in who.items():
                        x = old.get(i)
                        if x and i in seen:
                            waits.got_in(w["people"][e], x, by=x["name"] if proxy else "")
                            rec = st["messages"].get(i)
                            if rec:                                        # 是来交表的：不用再当新邮件处理，顺手收掉刚生成的待办
                                rec["reply_to_wait"], rec["category"] = wid, "fyi"
                                rec["reason"] = f"交来了《{clean_subject(w['subject'])[:30]}》的表，已在「跟进」里打勾"
                                rec["evidence"] = [rec["reason"]]
                                td = st["todos"].get(rec.get("todo_id") or "")
                                if td and td.get("status") == "open" and td.get("msg_ids") == [i] and not rec.get("actions"):
                                    st["todos"].pop(rec.pop("todo_id"), None)
                    if w["people"] and not waits.still(w):
                        w["all_replied_at"] = w.get("all_replied_at") or engine.now().isoformat()
                    engine.save_state(st)
            tabs = [p for p in w["people"].values() if p.get("mails")]
            sig, old = _sig(w), w.get("merged") or {}
            if not tabs or sig in (old.get("sig"), w.get("merge_try")) or not old and (waits.still(w) or len(tabs) < 2 and not w["collect"].get("split")):
                continue
            with engine._lock:
                st = engine.load_state()
                st["waits"][wid]["merge_try"] = sig                      # 合不成的不要每次同步都再试
                engine.save_state(st)
            subj, go = clean_subject(w["subject"])[:30], {"waits": wid}
            try:
                r = merge(wid)
            except Exception as e:
                with engine._lock:
                    st = engine.load_state()
                    st["waits"][wid]["merge_err"] = reason.why(e)
                    engine.save_state(st)
                engine.log(f"自动合并失败 {wid}：{e}")
                notices.safe("system", f"「{subj}」交回的表没有自动合成：{reason.why(e)}", go, key=f"merge:{wid}:{sig}")
                continue
            n += 1
            look = len(r["warnings"]) + len(r["notes"])
            done = not r["missing"]
            notices.safe("confirm", f"「{subj}」" + (f"都交齐了，{len(r['got'])} 份已经合并好" if done else f"又收到新交的，已重新合并，还缺 {'、'.join(r['missing'])[:40]}") + (f"，有 {look} 处要你看一眼" if look else ""),
                         go, key=f"merge:{wid}:{sig}", popup=True)
        except Exception as e:
            engine.log(f"收表处理失败 {wid}：{e}")
    return n


def _stack(w, got, missing, notes, work, out, cfg):
    """把各人填的行接在一起：以第一份交回的表为模板，格式一起带上。每人只用最后交的那份。"""
    from . import splitter
    from .forward import targets_of
    last = {}
    for g in sorted(got, key=lambda x: x["time"] or ""):
        last[g["who"]] = g
    got = list(last.values())
    msg_id = w["msg_id"]
    tg = targets_of(cfg)
    matcher = splitter.Matcher(list(tg.values()))
    sent = _sent(w)
    blank = next((fs[0] for fs in sent.values()), None) if not (w.get("collect") or {}).get("split") else None

    # 模板：第一份交回的表；每张表按「段」合并：表头区只取模板的，每段的段表头只取一次，各人这一段的数据放在一起
    base = splitter.open_full(got[0]["file"], data_only=True)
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
    plain = {}                                         # 发的是同一张空表：表头到第几行、表里原来就有的示例行，按发出去的那张来
    if blank:
        try:
            wb0 = splitter.open_full(blank, data_only=True)
            for s in splitter.analyze_workbook(blank, {}, set(tg), matcher):
                if not s.get("hidden"):
                    first = max(s["header_row"], s.get("header_last") or 0) + 1
                    plain[s["sheet"]] = (first, {_row(wb0[s["sheet"]], r) for r in range(first, _last_row(wb0[s["sheet"]], first) + 1)})
            wb0.close()
        except Exception as ex:
            engine.log(f"看不出空表的表头，按交回的表认：{ex}")
    plans = {}
    for g in got:
        own = {s["sheet"]: s for s in splitter.analyze_workbook(g["file"], {}, set(tg), matcher) if not s.get("hidden")}
        plans[g["file"]] = {k: ({"col": None, "data_row": plain[k][0]} if k in plain else orig.get(k) if orig.get(k) else v) for k, v in own.items()}
    books = {got[0]["file"]: base}
    for g in got[1:]:
        try:
            books[g["file"]] = splitter.open_full(g["file"], data_only=True)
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
                    and k != g["name"] and matcher.dim(k) == matcher.dim(g["label"].split("、")[0]) and len(warn) < 12:      # 按人拆的表里写着地区很正常
                warn.append(f"{g['who']} 交回的「{ws.title}」第 {r} 行是 {k} 的数据")
            if _row(ws, r) in plain.get(ws.title, (0, ()))[1] or ws.title in plain and splitter._is_sum_row(vals):
                continue                               # 空表里本来就有的示例、各人自己加的合计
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
        order, whose = [], {}                          # 新表的行：(来源表, 行号)；这一行是谁交的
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
                whose.update({len(order) + i: g["who"] for i in range(1, len(data) + 1)})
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
        if ws.title in plain and whose:                # 行里看不出是谁的：最右边写上谁交的
            c = max((x.column for r in new.iter_rows(max_row=max(whose)) for x in r if x.value not in (None, "")), default=0) + 1
            new.cell(max(1, data_row - 1), c, "谁交的")
            for i2, who in whose.items():
                new.cell(i2, c, who)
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
    base.save(out)
    base.close()
    return {"file": out, "got": [g["who"] for g in got], "rows": rows_by, "warnings": warn, "notes": notes}
