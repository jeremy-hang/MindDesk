"""从每天的备份里把误删、误改的东西放回来。

不是整份倒回那一天：那样会丢掉之后的新待办，自动化也会把已经转发、发出的邮件再做一遍。
所以只放回你挑的那几样，邮件记录和自动化做过什么一律不动。动手前先把现在的样子存一份（恢复前-日期-时间），恢复错了还能再恢复回来。
"""
import contextlib
import copy
import datetime as dt
import json
import os
import re
import shutil
import threading

from . import accounts, engine, osutil

DAY = re.compile(r"\d{4}-\d\d-\d\d")
UNDO = re.compile(r"恢复前-(\d{8})-(\d{6})(-\d+)?")
KEEP_UNDO = 5                 # 恢复前存的那份，最多留几份
# 设置里能单独放回的几块：编号、名字、包含哪些设置项、按哪一项数个数
PARTS = (("people", "联系人和团队", ("directory", "groups", "all_regions", "group_merge", "relay_cc_default", "forward_cc", "vip_senders", "low_priority_senders"), "directory"),
         ("rules", "自动化和到点写邮件", ("auto_rules", "regulars", "auto_ignored", "learned_rules", "split_memory"), "auto_rules"),
         ("scene", "场景、分类和回复模板", ("scene", "tpl_by_scene", "reply_templates"), "reply_templates"),
         ("home", "工作台、数据与应用", ("home", "boards"), "boards"),
         ("me", "职位和签名", ("my_role", "signature_text", "signature_name"), None),
         ("ai", "大模型", ("ai",), None))


def _root():
    return os.path.join(engine.DATA, "backup")


def _file(name):
    return engine.CONFIG if name == "config.json" else os.path.join(os.path.dirname(engine.STATE), name)


def _read(folder, name):
    """备份里的一份文件；没有或者坏了就是 None。"""
    try:
        d = json.loads(osutil.read_text(os.path.join(folder, name)))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _folder(pid):
    if not (DAY.fullmatch(str(pid)) or UNDO.fullmatch(str(pid))):
        raise ValueError("没有找到这份备份，请刷新页面")
    p = os.path.join(_root(), str(pid))
    if not os.path.isdir(p):
        raise ValueError("这份备份已经不在了，请刷新页面")
    if not engine.mine(p):
        raise ValueError("这是以前另一个邮箱的备份，不能放到现在的邮箱里")
    return p


def points():
    """有哪些备份可以用，新的在前。"""
    out = []
    for n in os.listdir(_root()) if os.path.isdir(_root()) else []:
        p = os.path.join(_root(), n)
        u = UNDO.fullmatch(n)
        if not (u or DAY.fullmatch(n)) or not os.path.exists(os.path.join(p, "state.json")) or not engine.mine(p):
            continue
        try:
            if u:
                t = dt.datetime.strptime(u[1] + u[2], "%Y%m%d%H%M%S")
            else:                                       # 日期看名字：文件夹的时间，搬过数据位置就变了
                t, m = dt.datetime.fromisoformat(n), dt.datetime.fromtimestamp(os.path.getmtime(os.path.join(p, "state.json")))
                t = m if m.date() == t.date() else t
        except ValueError:
            continue
        out.append({"id": n, "time": t.isoformat(timespec="seconds"), "undo": bool(u)})
    return sorted(out, key=lambda x: x["time"], reverse=True)


def _todos(old, now_):
    """那天的待办和现在差在哪。已经并进别的待办的不算没了。"""
    cur, out = now_.get("todos") or {}, []
    taken = {m for t in cur.values() for m in t.get("msg_ids") or []}
    for i, t in (old.get("todos") or {}).items():
        c = cur.get(i)
        if not c:
            if not set(t.get("msg_ids") or []) & taken:
                out.append((i, t, "gone", "现在没有了"))
        elif t.get("status") != "done" and c.get("status") == "done":
            out.append((i, t, "done", "现在已完成"))
        elif t.get("status") == "done" and c.get("status") != "done":
            out.append((i, t, "open", "那时已完成"))
        elif t.get("title") != c.get("title") or t.get("deadline") != c.get("deadline"):
            out.append((i, t, "edit", "标题或截止时间改过"))
    return out


def _day(s):
    return s[:16].replace("T", " ") if s else "没有截止时间"


def _slim(cfg, keys):
    """拿来比较的样子：自动化跑过几次、上次什么时候跑的不算改动。"""
    out = {k: copy.deepcopy(cfg.get(k)) for k in keys}
    for k in ("auto_rules", "regulars"):
        for r in out.get(k) or []:
            for x in ("runs", "last"):
                r.pop(x, None)
    if isinstance(out.get("home"), dict):
        out["home"] = {x: out["home"].get(x) for x in ("layout", "list")}
    if "ai" in out:
        out["ai"] = {"models": (out["ai"] or {}).get("models"), "active": (out["ai"] or {}).get("active")}
    return out


def _chats(d):
    return {k: v for k, v in (d or {}).items() if isinstance(v, dict)}


def preview(pid):
    """这份备份和现在差在哪，一样的不列出来。"""
    p = _folder(pid)
    st, cfg = _read(p, "state.json"), _read(p, "config.json")
    now_, ncfg = engine.load_state(), engine.load_config()
    todos = [{"id": i, "title": t.get("title") or "", "why": why, "kind": kind, "status": t.get("status"), "deadline": _day(t.get("deadline")),
              "was": [x for x in (t.get("title") != (now_["todos"].get(i) or {}).get("title") and f"现在的标题：{now_['todos'][i].get('title')}",
                                  t.get("deadline") != (now_["todos"].get(i) or {}).get("deadline") and f"现在的截止：{_day(now_['todos'][i].get('deadline'))}") if x] if kind == "edit" else []}
             for i, t, kind, why in _todos(st or {}, now_)]
    todos.sort(key=lambda x: (("gone", "edit", "open", "done").index(x["kind"]), x["status"] == "done"))
    parts = []
    if cfg:
        cfg = engine.upgrade(cfg)
        for k, label, keys, count in PARTS:
            if _slim(cfg, keys) != _slim(ncfg, keys):
                n = [len(x.get(count) or []) for x in (cfg, ncfg)] if count else None
                parts.append({"id": k, "name": label, "text": f"那时 {n[0]} 个，现在 {n[1]} 个" if n and n[0] != n[1] else "内容改过"})
    from . import chats, memory
    m = _read(p, "memory.json")
    if m is not None and (m.get("items") or []) != memory.load()["items"]:
        parts.append({"id": "memory", "name": "AI 记忆", "text": f"那时 {len(m.get('items') or [])} 条，现在 {len(memory.load()['items'])} 条"})
    lost = set(_chats(_read(p, "chats.json"))) - set(_chats(chats._load()))
    if lost:
        parts.append({"id": "chats", "name": "助理对话", "text": f"有 {len(lost)} 个现在没有了，会加回来"})
    notes = _notes(st or {}, now_)
    if notes:
        parts.append({"id": "notes", "name": "会议记录和报告", "text": f"有 {sum(map(len, notes.values()))} 份现在没有了，会加回来"})
    return {"id": pid, "todos": todos[:200], "more": max(0, len(todos) - 200), "parts": parts, "broken": [n for n, d in (("待办", st), ("设置", cfg)) if d is None]}


def _notes(old, now_):
    out = {}
    for k in ("meetings", "reports"):
        a, b = old.get(k), now_.get(k) or {}
        if isinstance(a, dict) and isinstance(b, dict):
            x = {i: v for i, v in a.items() if i not in b}
            if x:
                out[k] = x
    return out


def snapshot():
    """把现在的样子存一份，恢复错了能再恢复回来。"""
    now_ = engine.now()
    base = name = f"恢复前-{now_:%Y%m%d-%H%M%S}"
    k = 1
    while os.path.exists(os.path.join(_root(), name)):
        k += 1
        name = f"{base}-{k}"
    dst = os.path.join(_root(), name)
    os.makedirs(dst, mode=0o700)
    for n in ("config.json", "state.json", "memory.json", "chats.json"):
        if os.path.exists(_file(n)):
            shutil.copy2(_file(n), os.path.join(dst, n))
            os.chmod(os.path.join(dst, n), 0o600)
    old = sorted(d for d in os.listdir(_root()) if UNDO.fullmatch(d))
    for d in [d for d in old if d != name][:-(KEEP_UNDO - 1)]:
        shutil.rmtree(os.path.join(_root(), d), ignore_errors=True)
    return name


def _there(b):
    """上传的表格还在不在（删掉看板时文件一起删了）。"""
    from . import boardfile
    try:
        return not b.get("up") or bool(boardfile.path(b["up"]))
    except ValueError:
        return False


def _put_config(cfg, old, want):
    """把选中的几块设置换成那时的。连哪个邮箱、能不能发送不在里面，永远用现在的。返回要告诉你的话。"""
    tell = []
    for k, label, keys, _ in PARTS:
        if k not in want:
            continue
        for key in keys:
            if key not in old:
                continue
            v = copy.deepcopy(old[key])
            if key == "ai":
                v = dict(cfg["ai"], models=v.get("models") or [], active=v.get("active"))
                if not v["models"]:
                    v["enabled"] = False
            if key == "home":                             # 只要布局；看过哪些引导和提示，按现在的
                v = dict(cfg["home"], **{x: v[x] for x in ("layout", "list") if x in v})
            if key == "boards":
                lost = [b.get("name") or "" for b in v if not _there(b)]
                v = [b for b in v if _there(b)]
                if lost:
                    tell.append(f"「{'」「'.join(lost)}」上传的文件已经删了，没有放回，请重新上传")
            if key in ("auto_rules", "regulars"):
                now_ = {r.get("id"): r for r in cfg.get(key) or []}
                same = lambda a, b: a and _slim({key: [a]}, (key,)) == _slim({key: [b]}, (key,))
                off = []
                for i, r in enumerate(v):
                    if same(now_.get(r.get("id")), r):
                        v[i] = now_[r["id"]]
                    elif r.pop("send", None):                 # 直接发出去收不回来：只能由你重新打开
                        r.pop("send_to", None)
                        off.append(r)
                if off:
                    tell.append(f"放回的自动化里有 {len(off)} 条原来会直接发出，现在只写草稿；还要直接发出的，请到「自动化」重新打开")
            cfg[key] = v
    return tell


def apply(pid, todos=(), parts=()):
    """放回选中的待办和设置。返回 {undo: 恢复前存的那份, n: 放回了几件待办, tell: [要告诉你的话]}。"""
    p, want, parts = _folder(pid), {str(i) for i in todos or []}, {str(x) for x in parts or []}
    if not want and not parts:
        raise ValueError("先勾选要放回的内容")
    if engine.SCAN_STATUS["running"]:
        raise ValueError("正在同步邮件，等它完成再恢复")
    from . import chats, memory
    st0, cfg0, mem = _read(p, "state.json"), _read(p, "config.json"), _read(p, "memory.json")
    sets = parts & {k for k, *_ in PARTS}
    if (want or "notes" in parts) and not st0 or sets and not cfg0 or "memory" in parts and mem is None:      # 都看好了再动手，不做一半
        raise ValueError("这份备份里要用的文件没有或者坏了，请换一天的")
    tell, back = [], []
    with engine._lock:
        undo = snapshot()
        if sets:
            cfg = engine.load_config()
            tell = _put_config(cfg, engine.upgrade(cfg0), sets)
            engine.save_config(cfg)
        st = engine.load_state()
        st0 = engine.rename_old(st0 or {})
        for i, t, kind, _ in _todos(st0, st):
            if i not in want:
                continue
            if kind == "gone":
                td = st["todos"][i] = copy.deepcopy(t)
                for m in td.get("msg_ids") or []:
                    if m in st["messages"] and not st["messages"][m].get("todo_id"):
                        st["messages"][m]["todo_id"] = i
            else:
                td = st["todos"][i]
                if kind in ("done", "open"):
                    engine._mark(td, "open" if kind == "done" else "done")
                td["title"] = t.get("title")
                if td.get("deadline") != t.get("deadline"):
                    td.update({k: t.get(k) for k in ("deadline", "deadline_text", "deadline_mine")})
            td["updated"] = engine.now().isoformat()
            back.append(i)
        notes = _notes(st0, st) if "notes" in parts else {}
        for k, x in notes.items():
            st.setdefault(k, {}).update(x)
        if back or notes:
            engine.save_state(st)
    if "memory" in parts:                                 # 各用各的锁，一把放开再拿下一把，不会互相等住
        with memory._lock:
            memory._save(dict(memory.load(), items=mem.get("items") or []))
    if "chats" in parts:
        with chats._lock:
            chats._save({**_chats(_read(p, "chats.json")), **chats._load()})
    engine.log(f"从备份 {pid} 放回：{len(back)} 件待办" + (f"，{'、'.join(sorted(parts))}" if parts else "") + f"；恢复前的样子存在 {undo}")
    if back:
        threading.Thread(target=_follow, args=(back,), daemon=True).start()
    return {"undo": undo, "n": len(back), "tell": tell}


def _follow(ids):
    """邮箱里的分类、日历跟着变。"""
    from . import manual
    cfg = engine.load_config()
    for i in ids:
        td = engine.load_state()["todos"].get(i)
        if not td:
            continue
        try:
            with accounts.using(accounts.owner(td["msg_ids"][0])) if accounts.routed() and td.get("msg_ids") else contextlib.nullcontext():
                engine._after_status(cfg, td, td["status"])
                if td.get("event_id"):
                    manual._calendar_follow(td, cfg, True)
        except Exception as e:
            engine.log(f"放回待办后，同步到邮箱失败：{e}")
