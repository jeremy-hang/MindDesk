"""核心流程：扫描邮件 -> 分析 -> 待办/日历/分类 -> 转达草稿；待办状态管理。"""
import contextlib
import datetime as dt
import json
import marshal
import os
import sys
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import accounts, mail, osutil, reason, signs
from .analyzer import CAT_LABEL, SELF_SUBJECTS, analyze, clean_subject, forward_title, is_self_mail, letter, strip_quoted

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = bool(os.environ.get("MINDDESK_HOME"))            # 演示和测试用单独的文件夹
POINTER = os.path.join(ROOT, "data-location.json")       # 换过数据位置才有（见 place.py）


def _home():
    """你的数据和设置放哪：默认和程序放一起，可以在设置里换。"""
    if DEMO:
        return os.environ["MINDDESK_HOME"]
    try:
        with open(POINTER, encoding="utf-8") as f:
            return json.load(f).get("home") or ROOT
    except FileNotFoundError:
        return ROOT
    except (OSError, ValueError, AttributeError) as e:     # 读不出来时不能当成没换过：会像新用户一样从头开始
        sys.exit(f"读不出数据位置，请检查 {POINTER}：{e}")


def use_home():
    """换了数据文件夹以后，几个位置要一起换，日志也不能还写在旧地方。"""
    global HOME, DATA, CONFIG, STATE, LOG
    HOME = _home()
    DATA, CONFIG = os.path.join(HOME, "data"), os.path.join(HOME, "config.json")
    STATE = os.path.join(DATA, "state.json")
    LOG = os.path.join(DATA, "run.log")


HOME = _home()
DATA = os.path.join(HOME, "data")
STATE = os.environ.get("MAILBOT_STATE") or os.path.join(DATA, "state.json")
CONFIG = os.path.join(HOME, "config.json")
LOG = os.path.join(os.path.dirname(STATE), "run.log")
_lock = threading.RLock()
_st_lock = threading.Lock()


# ---------------- 配置 / 状态 ----------------
# 分组以前叫 provinces（省区），后来改成谁都能用的 groups。旧设置、旧数据读进来时自动换成新名字
_OLD_KEYS = {"prov" + "inces": "groups", "prov" + "ince": "group", "draft_prov" + "inces": "draft_groups", "forward_prov" + "inces": "forward_groups",
             "other_prov" + "inces": "other_groups", "by_prov" + "ince": "by_group", "all_prov" + "inces": "all_regions", "prov" + "ince_merge": "group_merge"}


def rename_old(x):
    if isinstance(x, dict):
        return {(_OLD_KEYS.get(k, k) if isinstance(k, str) and _OLD_KEYS.get(k) not in x else k): rename_old(v) for k, v in x.items()}
    return [rename_old(v) for v in x] if isinstance(x, list) else x


def upgrade(cfg):
    """旧版本存下的设置换成现在的写法，缺的补上默认值。读正式的和读备份里的都走这里。"""
    from . import boards, contacts, defaults, scenes
    if any(k in cfg for k in _OLD_KEYS):
        cfg = rename_old(cfg)
    if "setup_done" not in cfg:               # 向导上线前就在用的老配置：已经配好了
        cfg["setup_done"] = bool(cfg.get("account"))
    return contacts.migrate(migrate_ai(defaults.fill_defaults(scenes.own_templates(scenes.fold_low(boards.migrate(cfg))))))


def load_config():
    from . import defaults
    if not os.path.exists(CONFIG):            # 第一次运行：用默认配置建一个，等向导填写
        save_config(defaults.fill_defaults({}))
    try:
        cfg = json.loads(osutil.read_text(CONFIG))
    except ValueError:
        with _lock:
            try:
                cfg = json.loads(osutil.read_text(CONFIG))      # 等锁的时候，别处可能已经换回来了
            except ValueError:
                cfg = _rescue(CONFIG) or defaults.fill_defaults({})
                cfg.pop("rescued", None)
                save_config(cfg)
    return upgrade(cfg)


def whoami(cfg):
    """给 AI 的自我介绍：「职位 + 姓名」，比如「销售经理张三」；没填职位就只写姓名。"""
    return f"{(cfg.get('my_role') or '').strip()}{cfg.get('my_name') or '我'}"


def migrate_ai(cfg):
    """旧版单模型配置 -> 多模型配置：{enabled, active, models:[...]}"""
    ai = cfg.get("ai") or {}
    if "models" not in ai:
        models = []
        if ai.get("base_url") or ai.get("api_key") or ai.get("model"):
            models.append({"id": "m1", "name": ai.get("model") or "我的模型", "api_type": ai.get("api_type", "openai"),
                           "base_url": ai.get("base_url", ""), "api_key": ai.get("api_key", ""),
                           "model": ai.get("model", ""), "timeout": ai.get("timeout", 60)})
        cfg["ai"] = {"enabled": bool(ai.get("enabled")) and bool(models), "active": models[0]["id"] if models else "",
                     "models": models, "only_candidates": ai.get("only_candidates", True)}
    return cfg


def ai_conf(cfg):
    """当前生效的大模型配置（扁平字典，给 llm 模块用）。AI 模式关闭时 enabled=False。"""
    ai = cfg.get("ai") or {}
    models = ai.get("models") or []
    m = next((x for x in models if x.get("id") == ai.get("active")), models[0] if models else None)
    if not m:
        return {"enabled": False}
    out = dict(m)
    out["enabled"] = bool(ai.get("enabled"))
    out["only_candidates"] = ai.get("only_candidates", True)
    return out


def save_config(cfg):
    if cfg.get("_box"):                             # 某个邮箱视角的副本（见 accounts.py），存下来会把别的邮箱盖掉
        raise ValueError("这是单个邮箱的设置，不能当成全部设置保存")
    osutil.write_json(CONFIG, cfg, indent=2)       # 含 API Key / 授权码：只有本人可读


def mine(folder):
    """这天的备份是不是现在这个邮箱的。换过邮箱的话，以前邮箱的待办和资料不能换到这边来。"""
    try:
        old = json.loads(osutil.read_text(os.path.join(folder, "config.json")))
        now_ = load_config()
        return not old.get("account") or bool({account_key(b) for b in accounts.each(old)} & {account_key(b) for b in accounts.each(now_)})
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return True                          # 看不出来：照旧用


def _rescue(path):
    """文件损坏（断电、磁盘满）：坏的另存一份，换回最近一份完好的备份。没有备份就返回 None。"""
    import shutil
    root, name = os.path.join(DATA, "backup"), os.path.basename(path)
    with _lock:
        bad = f"{path}.损坏-{now():%m%d-%H%M%S}"
        shutil.copy2(path, bad)
        for day in sorted((d for d in (os.listdir(root) if os.path.isdir(root) else []) if re.fullmatch(r"\d{4}-\d\d-\d\d", d)), reverse=True):
            p = os.path.join(root, day, name)
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and (path == CONFIG or mine(os.path.join(root, day))):
                log(f"{name} 损坏，已换回 {day} 的备份；损坏的文件另存为 {os.path.basename(bad)}")
                d["rescued"] = {"day": day, "at": now().isoformat()}
                return d
        log(f"{name} 损坏，也没有可用的备份；损坏的文件另存为 {os.path.basename(bad)}")
    return None


_st_cache = {"key": None, "gen": 0, "raw": b""}


def load_state():
    """每次都给一份新的，改它不影响别处。文件没变过就不再重读：页面一次刷新要用好几回，文件又可能有好几兆。"""
    gen, key = _st_cache["gen"], osutil.sig(STATE)
    if key:
        try:
            if key == _st_cache["key"]:
                return marshal.loads(_st_cache["raw"])
            st = json.loads(osutil.read_text(STATE))
            raw = marshal.dumps(st)
            with _st_lock:
                if gen == _st_cache["gen"] and key == osutil.sig(STATE) and st.get("v", 1) >= 2:      # 读的时候又被改过，就不记
                    _st_cache.update(key=key, raw=raw)
            if st.get("v", 1) < 2:
                st = dict(rename_old(st), v=2)
            return st
        except ValueError:
            with _lock:
                try:
                    return json.loads(osutil.read_text(STATE))  # 等锁的时候，别处可能已经换回来了：再换一次会把刚做的事盖掉
                except ValueError:
                    st = _rescue(STATE) or {"v": 2, "last_scan": None, "messages": {}, "todos": {}, "drafts": [], "briefings": {}}
                    save_state(st)
            return st
    return {"v": 2, "last_scan": None, "messages": {}, "todos": {}, "drafts": [], "briefings": {}}


def save_state(st):
    osutil.write_json(STATE, st)                       # 含邮件摘要：只有本人可读
    with _st_lock:
        _st_cache.update(key=None, gen=_st_cache["gen"] + 1)


def secure_data_dirs():
    """邮件附件、写信上传的文件只给本人读写（同一台电脑上的其他账号看不到）。"""
    for d in (DATA, os.path.join(DATA, "attachments"), os.path.join(DATA, "outgoing"), os.path.join(DATA, "backup"),
              os.path.join(DATA, "mailbox")):
        try:
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o700)
        except OSError:
            pass


SWAP = ("state.json", "library.db", "library.db-wal", "library.db-shm", "kb", "chats.json", "boxlist.json")


def account_key(cfg):
    import hashlib
    return hashlib.md5(f"{mail.kind(cfg)}:{(cfg.get('account') or '').lower()}".encode()).hexdigest()[:12]


def finish_switch():
    """换邮箱后第一次启动：把上一个账号的待办、邮件记录和资料收进 data/accounts/<账号>/，换回这个账号原来的（有的话）。
    通讯录、分组、看板和设置是共用的，不动。"""
    import shutil
    with _lock:
        cfg = load_config()
        old = cfg.get("switch_from")
        if not old:
            return
        new = account_key(cfg)
        if old != new and re.fullmatch(r"[0-9a-f]{12}", old):
            base = os.path.dirname(STATE)
            out, back = os.path.join(base, "accounts", old), os.path.join(base, "accounts", new)
            os.makedirs(out, mode=0o700, exist_ok=True)
            for n in SWAP:
                p = os.path.join(base, n)
                if os.path.exists(p) and not os.path.exists(os.path.join(out, n)):
                    shutil.move(p, os.path.join(out, n))
            for n in SWAP:
                if os.path.exists(os.path.join(back, n)) and not os.path.exists(os.path.join(base, n)):
                    shutil.move(os.path.join(back, n), os.path.join(base, n))
            log("已切换邮箱账号，上一个账号的记录单独保存")
        cfg.pop("switch_from", None)
        save_config(cfg)


def log(msg):
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    if sys.stdout and sys.stdout.isatty():       # 只在终端里运行时打印；后台服务的输出会被写进 web.log，再打印就记了两份
        print(line, flush=True)
    try:                                          # run.log 超过 2MB 时换一份（保留上一份 run.log.1）
        p = os.path.join(DATA, "run.log")          # 跟着数据位置走；跑自动检查时数据在临时文件夹，也不会混进你的记录
        if os.path.getsize(p) > 2 * 1024 * 1024:
            os.replace(p, p + ".1")
    except OSError:
        pass
    try:                                          # 记不了日志（磁盘满、文件被占用）不能连累正在做的事
        os.makedirs(DATA, exist_ok=True)
        with open(os.path.join(DATA, "run.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def now():
    return dt.datetime.now().replace(microsecond=0)


def cn_name(sender_name):
    """称呼用的中文名：先按通讯录的统一规则解析（括号里的中文名、去掉「-部门」后缀），再取其中的中文部分。"""
    from .contacts import parse_name
    n = parse_name(sender_name)
    m = re.search(r"[一-龥]{2,6}", n)
    return m.group(0) if m else n


# ---------------- 待办 ----------------
def subject_key(subject):
    """主题去掉回复/转发前缀和括号、空白后的比较用文本（合并同一件事、比对已发送邮件都用它）。"""
    return re.sub(r"[\s【】\[\]（）()：:]", "", clean_subject(subject))


def _todo_key(kind, title):
    return kind + "|" + subject_key(title)


def _same_thread(td, msg):
    """同主题的邮件是不是同一件事：同一会话或同一发件人才合并。
    避免「通知」「请查收」这类通用主题把不同人的事并成一条。旧待办没记会话 / 发件人的，照旧合并。"""
    c1, c2 = td.get("conversation"), msg.get("conversation")
    if c1 and c2 and c1 == c2:
        return True
    s1, s2 = td.get("sender") or "", (msg.get("sender") or "").lower()
    if s1 and s2 and s1 == s2:
        return True
    return not (c1 and c2) and not (s1 and s2)


def _msg_of(rec):
    """从邮件记录取出建待办要用的信息。发件人和会话一定要带上，不然同名的邮件会被并成一件事。"""
    return {k: rec.get(k) or "" for k in ("id", "subject", "time", "sender_name", "sender", "conversation")}


def upsert_todo(st, msg, res):
    t = res["todo"]
    kind = t.get("kind") or ("forward" if res["category"] == "forward" else "todo")
    key = _todo_key(kind, msg["subject"])
    for td in st["todos"].values():
        if td["key"] == key and td["status"] != "done" and _same_thread(td, msg):
            fresh = msg["id"] not in td["msg_ids"]
            if fresh:
                td["msg_ids"].append(msg["id"])
            newest = msg["time"] >= td.get("last_time", "")
            td["last_time"] = max(td.get("last_time", ""), msg["time"])
            td["first_time"] = min(td.get("first_time") or msg["time"], msg["time"])
            new_dl = t.get("deadline")
            # 以最新一封邮件写的截止时间为准（提前、推后都跟）；你自己改过的时间不动，只提醒你新邮件写了什么
            if new_dl and new_dl != td.get("deadline"):
                if td.get("deadline_mine"):
                    if newest and fresh:
                        td["deadline_text"] = f"新来信写的是 {new_dl[5:16].replace('T', ' ')}，你改过时间，没有自动改"
                elif newest or not td.get("deadline"):
                    td["deadline"], td["deadline_text"] = new_dl, t.get("deadline_text")
            # 「可能已办完」或推迟着的时候，对方又来信提了要求：重新放回待办
            if fresh and newest:
                if td["status"] == "suspected":
                    td["status"], td["suspect_reason"] = "open", ""
                td["snooze_until"] = None
            td["updated"] = now().isoformat()
            return td, False
    tid = uuid.uuid4().hex[:10]
    td = {
        "id": tid, "key": key, "kind": kind, "title": t["title"], "detail": t.get("detail", ""),
        "deadline": t.get("deadline"), "deadline_text": t.get("deadline_text"),
        "status": "open", "suspect_reason": "", "created": now().isoformat(), "updated": now().isoformat(),
        "first_time": msg["time"], "last_time": msg["time"], "msg_ids": [msg["id"]],
        "sender_name": msg.get("sender_name", ""), "subject": msg.get("subject", ""),
        "sender": (msg.get("sender") or "").lower(), "conversation": msg.get("conversation") or "",
        "priority": res.get("priority", 2), "event_id": None, "done_at": None,
    }
    st["todos"][tid] = td
    return td, True


def _mark(td, status):
    if status == "open" and td["status"] in ("suspected", "done"):
        td["not_done_at"] = now().isoformat()            # 你说了没办完：在这之前的回复、转发不再当作办完的依据
    td["status"] = status
    td["done_at"] = now().isoformat() if status == "done" else None
    if status != "suspected":
        td["suspect_reason"] = "" if status == "open" else td.get("suspect_reason", "")


def set_many(want):
    """一次改很多件待办 {编号: 状态}：只存一次盘，页面马上能用；邮箱里的分类、旗标在后台慢慢改。返回撤销用的 [{id, prev}]。"""
    with _lock:
        st, out = load_state(), []
        for i, s in want.items():
            td = st["todos"].get(str(i))
            if td and td["status"] != s and s in ("open", "done", "suspected"):
                out.append({"id": td["id"], "prev": td["status"]})
                _mark(td, s)
        save_state(st)
    ids = [x["id"] for x in out]
    if ids:
        threading.Thread(target=_after_many, args=(ids,), daemon=True).start()
    return out


_after_lock = threading.Lock()


def _after_many(ids):
    with _after_lock:                                    # 刚完成又撤销：一批批按顺序来，以最后的状态为准
        cfg = load_config()
        for i in ids:
            td = load_state()["todos"].get(i)
            if td:
                _next_round(td, td["status"])
                try:
                    _after_status(cfg, td, td["status"])
                except Exception as e:
                    log(f"同步待办状态到邮箱失败：{e}")


def set_todo_status(todo_id, status):
    """改一件待办。存好就返回，邮箱里的分类、旗标、日历在后台改：Outlook 正忙时，点一下「完成」不用跟着等。"""
    if status not in ("open", "done", "suspected"):
        raise ValueError("待办状态不对，请刷新页面后重试")
    with _lock:
        st = load_state()
        td = st["todos"].get(todo_id)
        if not td:
            return False
        _mark(td, status)
        save_state(st)
    _next_round(td, status)                              # 重复待办的下一次要马上出现在列表里
    threading.Thread(target=_after_many, args=([todo_id],), daemon=True).start()
    return True


def _next_round(td, status):
    if status == "done" and td.get("manual") and td.get("repeat"):
        try:
            from . import manual
            manual.on_done(td)
        except Exception as e:
            log(f"生成下一次重复待办失败：{e}")


LABELS = {"running": False, "done": 0, "total": 0, "left": 0}


def clear_labels():
    """你关掉了分类标签：把以前打上的「待办」「待转达」从邮件上去掉。只动本工具记过待办的邮件，你自己的其他标签不碰。"""
    cfg = load_config()
    if cfg.get("outlook_categories"):
        raise ValueError("请先关掉「给邮件打分类标签」")
    with _lock:
        if LABELS["running"]:
            return
        cats = (cfg["category_todo"], cfg["category_forward"])
        ids = sorted({m for t in load_state()["todos"].values() for m in t.get("msg_ids") or []})
        LABELS.update(running=True, done=0, total=len(ids))

    def work():
        try:
            with mail.low():
                for i in ids:
                    if load_config().get("outlook_categories"):          # 中途又打开了：停下，不和新打的标签打架
                        break
                    for c in cats:
                        mail.set_category(i, c, on=False)
                    LABELS["done"] += 1
            left = mail.labels_left                                          # Windows 上排着队，等你不用 Outlook 时一封封改
            while LABELS["done"] == len(ids) and left():
                LABELS["left"] = left()
                time.sleep(1)
        except Exception as e:
            log(f"清分类标签没有做完：{e}")
        finally:
            LABELS.update(running=False, left=0)
    threading.Thread(target=work, daemon=True).start()


def _after_status(cfg, td, status):
    if cfg.get("outlook_categories"):
        cat = cfg["category_forward"] if td["kind"] == "forward" else cfg["category_todo"]
        for mid in td["msg_ids"]:
            mail.set_category(mid, cat, on=(status != "done"))
    if td.get("event_id") and status in ("done", "open"):
        try:
            mail.set_event_subject(td["event_id"], ("[已完成] " if status == "done" else "[待办] ") + td["title"])
        except Exception as e:
            log(f"同步日历标题失败：{e}")
    _push_flags(td, status)


def _push_flags(td, status):
    """待办完成 / 重新打开时，把 Outlook 里对应邮件的旗标一起改（只改你在 Outlook 里插过旗的邮件）。"""
    st = load_state()
    for mid in td.get("msg_ids", []):
        rec = st["messages"].get(mid) or {}
        cur = rec.get("ol_flag")
        want = None
        if status == "done" and cur == "not completed":
            want = "completed"
        elif status == "open" and cur == "completed":
            want = "not completed"
        if not want:
            continue
        try:
            mail.set_flag(mid, want)
            with _lock:
                st2 = load_state()
                if mid in st2["messages"]:
                    st2["messages"][mid]["ol_flag"] = want
                    save_state(st2)
        except Exception as e:
            log(f"同步 Outlook 旗标失败：{e}")


def sync_flags(days=7, extra_ids=(), out=None):
    """Outlook -> 这里：插旗未完成的邮件变成待办；旗标标为完成的，待办跟着完成；原邮件被删了，待办标为待确认。
    extra_ids：顺便一起查的邮件；out：传入一个 dict，把查到的状态（含已回复 / 已转发）交回去，省得再查一遍 Outlook。"""
    st = load_state()
    cut = (now() - dt.timedelta(days=days)).isoformat()
    live = [t for t in st["todos"].values() if t["status"] in ("open", "suspected")]
    ids = sorted({m for t in live for m in t["msg_ids"]} | {mid for mid, r in st["messages"].items() if r["time"] >= cut} | set(extra_ids))
    states, sure = {}, set()
    for b, part in mail.split_ids(ids) if accounts.routed() else [(None, ids)]:
        try:
            got = {}
            step = getattr(mail.backend(b), "STATES_AT_ONCE", 80)
            for i in range(0, len(part), step):
                got.update(mail.message_states(part[i:i + step]))
        except Exception as e:
            log(f"读取 Outlook 旗标失败：{e}")
            continue
        states.update(got)
        if len(got) >= len(part) * 0.6:            # 一大半都查不到时，多半是没开或出错，不当成删除
            sure.update(part)
    if not states:
        return 0
    if out is not None:
        out.update(states)
    to_done, reopen, changed = [], [], 0
    with _lock:
        st = load_state()
        prev = {}
        for mid, x in states.items():
            rec = st["messages"].get(mid)
            if not rec:
                continue
            prev[mid] = rec.get("ol_flag", "__first__")
            if (rec.get("ol_flag"), rec.get("ol_folder")) != (x["flag"], x["folder"]):
                rec["ol_flag"], rec["ol_folder"] = x["flag"], x["folder"]
                changed += 1
        # 1) 已有待办：旗标完成 -> 完成；邮件删了 -> 待确认
        for t in st["todos"].values():
            if t["status"] not in ("open", "suspected"):
                continue
            xs = [states.get(m) for m in t["msg_ids"]]
            if any(x and x["flag"] == "completed" and prev.get(m) != "completed" for m, x in zip(t["msg_ids"], xs)):
                to_done.append(t["id"])
                t["done_reason"] = mail.wording("你在 Outlook 里把旗标标为完成")
            elif t.get("not_done_at"):                        # 你说过没办完：原邮件删了也照样留着
                continue
            elif t["status"] == "open" and xs and all(x and x["deleted"] for x in xs):
                t["status"], t["suspect_reason"] = "suspected", mail.wording("原邮件已在 Outlook 里删除")
                changed += 1
            elif t["status"] == "open" and xs and all(x is None for x in xs) and sure.issuperset(t["msg_ids"]):
                t["status"], t["suspect_reason"] = "suspected", mail.wording("原邮件在 Outlook 里找不到了（可能已删除）")
                changed += 1
        # 2) 插了旗的邮件 -> 待办
        for mid, x in states.items():
            rec = st["messages"].get(mid)
            if not rec or x["flag"] != "not completed" or x["deleted"]:
                continue
            td = st["todos"].get(rec.get("todo_id") or "")
            newly = prev.get(mid) not in ("not completed", "__first__")
            if td and td["status"] != "done":
                continue
            if td and td["status"] == "done":
                if newly:                                  # 完成后你又在 Outlook 里插了旗：重新打开
                    reopen.append(td["id"])
                continue
            msg = _msg_of(rec)
            res = {"category": "todo", "priority": 2,
                   "todo": {"title": clean_subject(rec["subject"]), "deadline": None, "deadline_text": "", "kind": "todo",
                            "detail": mail.wording("你在 Outlook 里给这封邮件插了旗")}}
            td, _ = upsert_todo(st, msg, res)
            td["from_flag"] = True
            rec["todo_id"] = td["id"]
            if rec.get("category") in ("fyi", "low", "meeting"):
                rec["category"] = "todo"
            changed += 1
        if changed or to_done:
            save_state(st)
    for tid in reopen:
        set_todo_status(tid, "open")
    for tid in to_done:
        set_todo_status(tid, "done")
    return changed + len(to_done)


def snooze_todo(todo_id, when):
    """推迟待办：when = tomorrow / 3d / monday / 具体时间(ISO)；到点自动回到待办列表。"""
    n = now()
    if when == "tomorrow":
        until = (n + dt.timedelta(days=1)).replace(hour=9, minute=0, second=0)
    elif when == "3d":
        until = (n + dt.timedelta(days=3)).replace(hour=9, minute=0, second=0)
    elif when == "monday":
        until = (n + dt.timedelta(days=(7 - n.weekday()) or 7)).replace(hour=9, minute=0, second=0)
    elif when in ("", None, "cancel"):
        until = None
    else:
        until = dt.datetime.fromisoformat(when)
    with _lock:
        st = load_state()
        td = st["todos"].get(todo_id)
        if not td:
            return None
        td["snooze_until"] = until.isoformat() if until else None
        save_state(st)
    return td["snooze_until"]


def notify_new(created_ids):
    """新出现的紧急事项（今天到期 / 已逾期 / 高优先级），弹系统通知。"""
    cfg = load_config()
    if not cfg.get("notify", True) or not created_ids:
        return
    st = load_state()
    n = now()
    urgent = []
    for tid in created_ids:
        t = st["todos"].get(tid)
        if not t or t["status"] != "open":
            continue
        d = dt.datetime.fromisoformat(t["deadline"]) if t.get("deadline") else None
        if (d and d.date() <= n.date()) or t.get("priority") == 1:
            urgent.append(t)
    if urgent:
        lines = "；".join(t["title"][:24] for t in urgent[:3])
        mail.notify("MindDesk", lines + ("……" if len(urgent) > 3 else ""), f"{len(urgent)} 件紧急事项需要处理")
    from . import notices
    for t in urgent[:10]:
        due = "已逾期" if t.get("deadline") and t["deadline"] < n.isoformat() else "今天到期" if t.get("deadline") else "重要"
        notices.safe("remind", f"{due}：{t['title'][:40]}", {"todo": t["id"]}, key=f"urgent:{t['id']}")


def daily_backup(keep=7):
    """每天备份一次设置、待办、记忆、对话（保留最近 7 天）和资料库（比较大，只留最近 2 天）。"""
    import shutil
    root = os.path.join(DATA, "backup")
    day = now().date().isoformat()
    dst = os.path.join(root, day)
    if os.path.isdir(dst):
        return None
    os.makedirs(dst, exist_ok=True)
    os.chmod(root, 0o700)
    near = os.path.dirname(STATE)
    for f in (CONFIG, STATE, os.path.join(near, "memory.json"), os.path.join(near, "chats.json")):
        if os.path.exists(f):
            shutil.copy2(f, os.path.join(dst, os.path.basename(f)))
            os.chmod(os.path.join(dst, os.path.basename(f)), 0o600)
    try:
        from . import library
        library.backup(root, day)
    except Exception as e:
        log(f"备份资料库失败：{reason.why(e)}")
    # 只轮换按日期命名的；「程序-版本号」是更新时留的旧程序，混在一起排会把每天的备份挤掉
    for old in sorted(d for d in os.listdir(root) if re.fullmatch(r"\d{4}-\d\d-\d\d", d))[:-keep]:
        shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    log(f"已备份设置和数据：data/backup/{day}")
    try:
        clean_caches()
    except Exception as e:
        log(f"清理附件缓存失败：{e}")
    return dst


CACHE_DIRS = ("拆分", "转换", "核对", "草稿", "正文图片", "对比")         # 都能用原件或原邮件重新生成


def folder_size(p):
    n = 0
    for base, _, fs in os.walk(p):
        for f in fs:
            try:
                n += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return n


def clean_now():
    """本人点「清理缓存」：清掉能重新生成的附件缓存、更新留下的旧程序（留最近一份）、上一份日志。返回腾出的字节数。
    待办、记录、资料库、附件原件、每天的备份都不动。"""
    import shutil
    if SCAN_STATUS["running"]:
        raise ValueError("正在扫描邮件，等它完成后再清理")
    before = folder_size(DATA)
    clean_caches(0)
    root = os.path.join(DATA, "backup")
    old = [os.path.join(root, d) for d in (os.listdir(root) if os.path.isdir(root) else []) if re.fullmatch(r"程序-\d+(\.\d+)+(-\d+)?", d)]
    for d in sorted(old, key=os.path.getmtime)[:-1]:
        shutil.rmtree(d, ignore_errors=True)
    if os.path.exists(LOG + ".1"):
        os.remove(LOG + ".1")
    return max(0, before - folder_size(DATA))


def clean_caches(days=30):
    """每天一次，只清理能重新生成的附件缓存（CACHE_DIRS）。

    只动「邮件记录已过期（不在扫描范围、也没有未完成的待办 / 等待回复）」且 30 天没动过的；
    原件、交回的表（回收）、汇总表一律不删。"""
    import shutil
    import time
    root = os.path.join(DATA, "attachments")
    if not os.path.isdir(root):
        return 0
    st = load_state()
    keep = set(st.get("messages") or {}) | {str(w.get("msg_id")) for w in (st.get("waits") or {}).values()}
    cut = time.time() - days * 86400
    n = 0
    for mid in os.listdir(root):
        if mid in keep or not mid.isdigit():
            continue
        for sub in CACHE_DIRS:
            d = os.path.join(root, mid, sub)
            if os.path.isdir(d) and os.path.getmtime(d) <= cut:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    if n:
        log(f"已清理 {n} 个过期的附件缓存（原件和交回的表都保留）")
    return n


def _sent_batches(cfg):
    for one in accounts.loop(cfg, "读取写作风格样本"):
        with one as b:
            accounts.skip_closed(b)
            yield from mail.iter_folder(mail.sent_expr(b), 30, 2000, with_body=True, batch=50)


def refresh_style(force=False):
    """从你最近发出的邮件里取一些例子，让 AI 模仿你的写法（每天更新一次）。"""
    cfg = load_config()
    st = load_state()
    if not force and (st.get("style_updated") or "")[:10] == now().date().isoformat():
        return st.get("style_samples") or []
    samples = []
    try:
        for batch in _sent_batches(cfg):
            for m in batch:
                body = strip_quoted(m.get("body", ""))
                body = re.sub(r"\n{2,}", "\n", body).strip()
                body = signs.strip(body, cfg).strip()                  # 签名不用学，写的时候系统会加
                if 25 <= len(body) <= 600 and not m["subject"].startswith(SELF_SUBJECTS + ("自动回复",)):
                    samples.append({"subject": m["subject"][:40], "to": m["to"][:2], "body": body})
            if len(samples) >= 12:
                break
    except Exception as e:
        log(f"读取写作风格样本失败：{e}")
        return st.get("style_samples") or []
    with _lock:
        st = load_state()
        st["style_samples"] = samples[:12]
        st["style_updated"] = now().isoformat()
        save_state(st)
    return samples[:12]


def style_hint(n=5):
    """给 AI 的写作风格参考（他最近写的几封邮件正文）。"""
    sm = (load_state().get("style_samples") or [])[:n]
    if not sm:
        return ""
    ex = "\n---\n".join(x["body"][:300] for x in sm)
    return ("\n\n【他平时写邮件的例子，请模仿他的称呼习惯和语气，但不要照抄内容；该说明清楚的事照样写清楚，不要因为例子短就省略】\n" + ex)


def confirm_all_suspected():
    """把所有「可能已办完」的标为完成。返回撤销用的记录 [{id, prev}]。"""
    with _lock:
        st = load_state()
    return set_many({t["id"]: "done" for t in st["todos"].values() if t["status"] == "suspected"})


def complete_group(kind):
    """把某一类没做完的待办全部标为完成。返回撤销用的记录 [{id, prev}]。"""
    with _lock:
        st = load_state()
    return set_many({t["id"]: "done" for t in st["todos"].values() if t["kind"] == kind and t["status"] != "done"})


def undo_batch(undo):
    """撤销一次批量操作：待办恢复到原来的状态，邮件去掉「不需要回复」标记。重复待办完成时已生成的下一次不撤销。"""
    msgs = [str(m) for m in (undo.get("msgs") or [])]
    if msgs:
        with _lock:
            st = load_state()
            for mid in msgs:
                rec = st["messages"].get(mid)
                if rec:
                    rec.pop("manual_done", None)
            save_state(st)
    if undo.get("cats"):                                    # 撤销「不是转发」：分类放回去，刚记住的也忘掉
        from . import learn
        with _lock:
            st = load_state()
            for x in undo["cats"]:
                rec = st["messages"].get(str(x.get("id")))
                if rec and x.get("category"):
                    rec["category"], rec["reason"] = x["category"], x.get("reason") or ""
            save_state(st)
            rec, c2 = st["messages"].get(str(undo.get("learned") or "")), load_config()
            if rec and learn.forget_rule(c2, rec.get("sender"), rec.get("subject")):
                save_config(c2)
    if undo.get("skips"):
        from . import flow
        flow.unskip([str(m) for m in undo["skips"]])
    return len(set_many({str(x["id"]): x["prev"] for x in undo.get("todos") or [] if x.get("id") and x.get("prev") in ("open", "suspected")}))


def _detect_handled(st, cfg, sent_msgs, flags=None):
    """根据"已回复/已转发"标记和已发送邮件，把可能已完成的待办标为"疑似已完成"（需你确认）。"""
    open_todos = [t for t in st["todos"].values() if t["status"] == "open" and not t.get("manual")]   # 自己加的待办只由你自己完成
    if not open_todos:
        return 0
    if flags is None:
        ids = sorted({m for t in open_todos for m in t["msg_ids"]})
        flags = {}
        try:
            for i in range(0, len(ids), 80):
                flags.update(mail.message_flags(ids[i:i + 80]))
        except Exception as e:
            log(f"读取回复标记失败：{e}")
    sent_by_key = {}
    for s in sent_msgs:
        k = subject_key(s["subject"])
        sent_by_key.setdefault(k, []).append(s)
    n = 0
    for t in open_todos:
        # 只认「最新一封来信之后、你上次说没办完之后」的回复：回过旧邮件，不代表新要求办完了
        reason, since = "", max(t["last_time"], (t.get("not_done_at") or "")[:19])
        if since == t["last_time"]:
            for mid in t["msg_ids"]:
                if (st["messages"].get(mid) or {}).get("time", since) < since:
                    continue
                r, f = flags.get(mid, (False, False))
                if r or f:
                    reason = "你已" + ("回复" if r else "转发") + "过这封邮件"
                    break
        if not reason:
            k = t["key"].split("|", 1)[1]
            hits = [s for s in sent_by_key.get(k, []) if s["time"] >= since]
            if t["kind"] == "forward":
                # 转达类：看发给各分组联系人的邮件是否都发出
                prov_emails = {p["name"]: {c["email"].lower() for c in p.get("contacts", [])} for p in cfg["groups"]}
                need = set(t.get("draft_groups") or [])
                done = {pn for pn, em in prov_emails.items() if pn in need and any(set(s["to"]) & em for s in hits)}
                if need and done >= need:
                    reason = "转发邮件均已发出"
            elif hits:
                reason = "已发送邮件中有同主题的回复（" + hits[-1]["time"][5:16].replace("T", " ") + "）"
        if reason:
            t["status"] = "suspected"
            t["suspect_reason"] = reason
            n += 1
    return n


# ---------------- 扫描 ----------------
_scan_lock = threading.Lock()
SCAN_STATUS = {"running": False, "msg": "", "last_error": "", "pct": 0, "finished": None}
_hold_lock, _HOLD = threading.Lock(), [0]     # 有几处正占着「正在扫描」。只由 claim / _hold / leave 改，谁占的谁放，不会忘在那里
_checking = threading.Event()                 # 占着扫描锁的只是在核对已发送和旗标，几秒就好


def claim(msg):
    """你点了同步、重新分类：先占住「正在扫描」，页面马上有反应。已经有人在扫就返回 False；占到了，做完必须 leave()。"""
    with _hold_lock:
        if SCAN_STATUS["running"]:
            return False
        _HOLD[0] = 1
        SCAN_STATUS.update(running=True, msg=msg, last_error="", pct=1)
        return True


def _hold(**kw):
    with _hold_lock:
        _HOLD[0] = _HOLD[0] + 1 if SCAN_STATUS["running"] else 1
        SCAN_STATUS.update(running=True, last_error="", **kw)


def leave():
    with _hold_lock:
        _HOLD[0] = max(0, _HOLD[0] - 1)
        SCAN_STATUS["running"] = _HOLD[0] > 0


def _take():
    """拿扫描锁。碰上正在核对已发送和旗标的，等它做完再扫，不能因为这个就把你点的同步丢掉；别的情况不等。"""
    end = time.time() + 180
    while not _scan_lock.acquire(timeout=0.2):
        if not _checking.is_set() or time.time() > end:
            return _scan_lock.acquire(blocking=False)
    return True


BUSY = "邮箱这会儿正忙（在同步、装更新或搬数据），等它做完再点一次"


def scan(full=False, progress=None, dry_run=False, auto=False):
    if not _take():
        return {"error": BUSY}
    _hold(msg=mail.wording("正在读取 Outlook 邮件……"), pct=1)
    try:
        return _scan(full, progress, dry_run, auto)
    except Exception as e:
        SCAN_STATUS["last_error"] = reason.why(e)
        log("扫描出错：" + traceback.format_exc())
        raise
    finally:
        leave()
        _scan_lock.release()
        mail.labels_left()                                       # 上次没改完的分类标签接着改


WINDOW = 7                 # 平时回看几天
_SENT = {}                 # 已发送邮件的信息（不含正文），只在内存里，省得每次扫描重读一个月
_GLANCE = {}               # {邮箱: 上次看一眼的结果}：一样就是没来新邮件
_TRIED = set()             # 看到过但没读成功的编号：不为同一封反复触发扫描


_STATUS = {"at": 0.0, "marks": {}, "since": 0.0, "owed": True}      # 上次核对已发送、旗标和回复标记的情况


def _marks(cfg):
    out = {}
    for b in accounts.each(cfg):
        if mail.kind(b) == "outlook" and not accounts.why_not(b, auto=True):
            with accounts.using(b) if accounts.many(cfg) else contextlib.nullcontext():
                out[accounts.key(b)] = mail.marks()
    return out


def touched(cfg):
    """你是不是刚发了信、标了旗、回复了。只问文件夹的变动记号，不翻邮件，所以每分钟都能看一次。
    发了信马上核对；收件箱有变动（读一封信也算）最多五分钟核对一次。你正在用 Outlook 时等你停下来，最多等十分钟。"""
    if not mail.tells():                                        # 看不出变动的（Mac）：只补上同步时因为你在用而推迟的那次
        return bool(_STATUS["since"]) and (not mail.in_use() or time.time() - _STATUS["since"] >= 600)
    cur, old, t = _marks(cfg), _STATUS["marks"], time.time()
    moved = lambda k: any(v.get(k) != (old.get(b) or {}).get(k) for b, v in cur.items())
    if not cur or not (_STATUS["owed"] or moved("sent") or moved("inbox") and t - _STATUS["at"] >= 300):
        _STATUS["since"] = 0.0
        return False
    _STATUS["since"] = _STATUS["since"] or t
    return not mail.in_use() or t - _STATUS["since"] >= 600


def refresh_status():
    """不收信，只核对已发送、旗标和回复标记，待办马上跟着变。正在扫描就不用做，扫描里本来就有。"""
    if not _scan_lock.acquire(blocking=False):
        return None
    _checking.set()
    keep = {k: SCAN_STATUS.get(k) for k in ("pct", "msg")}
    try:
        return _check_status(load_config(), False)
    finally:
        if not SCAN_STATUS["running"]:                          # 这时你点了同步：页面上已经是它的进度，别换回旧的
            SCAN_STATUS.update(keep)
        _checking.clear()
        _scan_lock.release()


def sent_heads(cfg, days):
    """最近 days 天发出的邮件（不含正文）。读过的留在内存里，每次只补新的。"""
    box = _SENT.setdefault((mail.kind(cfg), cfg["account"], cfg["sent_folder_id"]), {})
    for b in mail.iter_new(mail.sent_expr(cfg), {i: m["time"] for i, m in box.items()}, days, 0, with_body=False, batch=100):
        box.update({m["id"]: m for m in b})
    cut = (now() - dt.timedelta(days=days)).isoformat()
    for i in [i for i, m in box.items() if m["time"] <= cut]:
        del box[i]
    return sorted(box.values(), key=lambda m: m["time"], reverse=True)


def main_failed():
    """默认邮箱最近一次没收成（只在有几个邮箱时记）。"""
    return accounts.many() and account_key(load_config()) in accounts.ERR


def has_new(cfg):
    """只比对编号，看有没有还没读过的邮件。不读正文，零点几秒。"""
    cut = (now() - dt.timedelta(days=WINDOW)).isoformat()
    known = load_state()["messages"]
    n = sum(1 for r in known.values() if r["time"] > cut)
    miss = set()
    for one in accounts.loop(cfg, "查看新邮件", need=True):
        with one as b:
            if not (accounts.many(cfg) and accounts.why_not(b, auto=True)):
                box, k = mail.inbox_expr(b["account"]), accounts.key(b)
                g = mail.glance(box)
                if g and g == _GLANCE.get(k):
                    continue
                miss |= {i for i in mail.recent_ids(box, max(n, 20)) if i not in known}
                _GLANCE[k] = g
    miss -= _TRIED
    _TRIED.update(miss)
    return len(miss)


def _fill_unread(cfg, msgs, created_ids):
    """以前读不到正文、现在读得到的邮件：补全内容，重新判断一次。你已经处理过的只补内容，不动待办。"""
    if not msgs:
        return
    got = [(m, analyze(m, cfg)) for m in msgs]
    with _lock:
        st = load_state()
        for m, res in got:
            rec = st["messages"].get(m["id"])
            if not rec or not rec.pop("unreadable", None):
                continue
            rec.update({k: m[k] for k in ("subject", "sender_name", "sender", "attachments", "conversation")}, snippet=letter(m["body"], m["subject"])[:400],
                       to_me=cfg["account"].lower() in m["to"], cc_me=cfg["account"].lower() in m["cc"])
            td = st["todos"].get(rec.get("todo_id") or "")
            if not (rec.get("manual_done") or rec.get("late") or str(rec.get("reason", "")).startswith("你改为") or (td and td["status"] == "done")):
                _reapply(st, rec, m, res, created_ids)
        save_state(st)
    log(f"补全 {len(msgs)} 封以前读不到正文的邮件")


def _retry_ai(cfg, created_ids, limit=40):
    """上次连不上 AI、先用规则分类的邮件：现在连上了就补做。你已经处理过或改过的不动。
    邮件已经删掉、读不到的排到最后，两天都读不到就按规则的结果算，不然每次扫描都白读一遍，还占着别的邮件的位置。"""
    st = load_state()
    ids = sorted((i for i, r in st["messages"].items() if r.get("ai_failed")), key=lambda i: bool(st["messages"][i].get("ai_miss")))
    todo, miss, today = [], [], now().date()
    for i in ids[:limit]:
        r = st["messages"][i]
        td = st["todos"].get(r.get("todo_id") or "")
        if r.get("manual_done") or r.get("late") or str(r.get("reason", "")).startswith("你改为") or (td and td["status"] == "done"):
            todo.append((i, None))
            continue
        bc = accounts.seen_by(r, cfg)
        me = bc["account"].lower()
        try:
            body = mail.read_body(i, 3000)
        except Exception as e:                             # 这一封读不了，不耽误后面的
            if type(e).__name__ == "Blocked":              # Outlook 弹窗拦住了：别再一封封试
                raise
            if not r.get("ai_miss"):
                log(f"补做 AI 分类时有一封读不了（编号 {i}）：{e}")
            miss.append(i)
            continue
        m = dict(_msg_of(r), body=body, attachments=r.get("attachments") or [], to=[me] if r.get("to_me") else [], cc=[me] if r.get("cc_me") else [])
        res = analyze(m, bc)
        if res.get("ai_failed"):                           # 还是连不上：这次不再试了
            break
        todo.append((i, (m, res)))
    if not todo and not miss:
        return 0
    with _lock:
        st = load_state()
        for i in miss:
            rec = st["messages"].get(i)
            if rec and (today - dt.date.fromisoformat(rec.setdefault("ai_miss", today.isoformat()))).days >= 2:
                rec.pop("ai_failed", None)
                rec.pop("ai_miss")
        for i, x in todo:
            rec = st["messages"].get(i)
            if rec and rec.pop("ai_failed", None):
                rec.pop("ai_miss", None)
                if x:
                    _reapply(st, rec, x[0], x[1], created_ids)
        save_state(st)
    n = sum(1 for _, x in todo if x)
    if n:
        log(f"AI 恢复，补分类 {n} 封")
    return n


def _retry_topics(cfg, created_ids, auto_forward, starred, recent_cut, skip=()):
    """AI 没回应时没判断出来的邮件：再问一次，符合哪条自动化就照着做。太久以前的、你已经处理过的不再动。skip：这次刚收到的，等下次。"""
    from . import learn, topics
    st = load_state()
    ids = [i for i, r in st["messages"].items() if r.get("topic_miss") and i not in skip]
    if not ids:
        return 0
    drop, ms, boxes = [], [], {}
    for i in ids:
        r = st["messages"][i]
        td = st["todos"].get(r.get("todo_id") or "")
        if r["time"] < recent_cut or r.get("manual_done") or r.get("actions") or r.get("ol_replied") or r.get("ol_forwarded") or (td and td["status"] == "done"):
            drop.append(i)
            continue
        bc = accounts.seen_by(r, cfg)
        try:
            body = mail.read_body(i, 3000)
        except Exception as e:
            if type(e).__name__ == "Blocked":
                raise
            log(f"补判断自动化时有一封读不了（编号 {i}）：{e}")
            continue
        me = bc["account"].lower()
        boxes[i] = bc
        ms.append(dict(_msg_of(r), body=body, attachments=r.get("attachments") or [], to=[me] if r.get("to_me") else [], cc=[me] if r.get("cc_me") else []))
    hits, missed = topics.match(cfg, ms)
    got = {}
    for m in ms:
        if m["id"] in hits:
            r, why, gs = hits[m["id"]]
            res = analyze(m, boxes[m["id"]])
            learn.apply(res, {"category": topics.todo(cfg, r, gs)[0], "example": topics.title(r)}, m, cfg)
            if res.get("forward"):
                res["forward"]["groups"] = topics.groups_of(cfg, r, gs) or res["forward"]["groups"]
            ev = f"符合自动化「{topics.title(r)}」" + (f"：{why}" if why else "")
            res["evidence"], res["reason"] = [ev] + (res.get("evidence") or [])[1:3], ev
            got[m["id"]] = (m, res, r, gs)
    with _lock:
        st = load_state()
        for i in drop + [m["id"] for m in ms if m["id"] not in missed]:
            rec = st["messages"].get(i)
            if not rec or not rec.pop("topic_miss", None) or i not in got:
                continue
            m, res, rule, gs = got[i]
            _reapply(st, rec, m, res, created_ids)
            rec["ai_rule"] = rule["id"]
            td = st["todos"].get(rec.get("todo_id") or "")
            if td and topics.todo(cfg, rule, gs)[1]:
                td["star"] = True
                starred.append((rule["id"], td["id"], td["title"], i))
            if topics.writes(cfg, rule, gs):
                _will(rec, auto_forward, dict(rule, hit=gs))
        save_state(st)
    if got:
        log(f"AI 恢复，补做按内容的自动化 {len(got)} 封")
    return len(got)


def _will(rec, todo, rule):
    """这封要自动处理：先记在邮件上，做完才划掉。做到一半退出、断电、报错，下次扫描接着做（见 _resume）。正文读不到的先记着，读到了再做。"""
    rec["auto_pending"] = {"rule": (rule or {}).get("id"), **{k: rule[k] for k in ("hit", "sure") if rule and k in rule}}
    if not rec.get("unreadable"):
        todo.append((rec["id"], rule, rec["subject"]))


def _settle(mid, begin=False):
    """begin：开始处理这一封了；不带就是处理完了。"""
    with _lock:
        st = load_state()
        rec = st["messages"].get(str(mid)) or {}
        if not rec.get("auto_pending"):
            return
        if begin:
            rec["auto_pending"]["begun"] = True
        else:
            rec.pop("auto_pending")
        save_state(st)


def _resume(cfg, auto_forward, recent_cut):
    """上次记下要自动处理、却没做完的：接着做。已经写了草稿的不重写，也不替你发，告诉你去看；隔得太久的不再动，也告诉你。"""
    from . import autorules, notices
    have, rules = {x[0] for x in auto_forward}, {r["id"]: r for r in cfg.get("auto_rules") or [] if r.get("on", True)}
    tell, n, drop = [], 0, False
    with _lock:
        st = load_state()
        for i, rec in st["messages"].items():
            p = rec.get("auto_pending")
            if not p or i in have or rec.get("unreadable") and rec["time"] >= recent_cut:
                continue
            td, rule = st["todos"].get(rec.get("todo_id") or "") or {}, rules.get(p.get("rule"))
            if p.get("begun") and rec.get("actions"):
                tell.append((i, rec["subject"], "上次处理到一半程序退出了。写好的草稿在草稿箱，还没发出的请看过再发"))
            elif rec.get("unreadable") or rec.get("actions") or rec.get("manual_done") or rec.get("ol_replied") or rec.get("ol_forwarded") or rec.get("reply_to_wait") or td.get("status") == "done":
                pass                                            # 你已经处理了
            elif p.get("rule") and not rule or not p.get("rule") and not (cfg.get("auto_create_forward_drafts") and rec.get("category") == "forward"):
                pass                                            # 这条自动化关了、删了
            elif rec["time"] < recent_cut:
                tell.append((i, rec["subject"], "上次处理到一半程序退出了，隔得太久，没有再自动处理。要处理请打开这封邮件"))
            else:
                auto_forward.append((i, dict(rule, **{k: p[k] for k in ("hit", "sure") if k in p}) if rule else None, rec["subject"]))
                n += 1
                continue
            rec.pop("auto_pending")
            drop = True
        if drop:
            save_state(st)
    for i, subj, why in tell:
        autorules.noted(i, why, fail=True)
        notices.safe("confirm", f"「{clean_subject(subj)[:30]}」没有自动处理完：{why}", {"mid": i, "tab": "split"}, key=f"half:{i}", popup=True)
    if n:
        log(f"接着做上次没做完的自动处理：{n} 封")
    return n


def late_list(st):
    """「补收」：以前漏掉、看起来要处理的邮件。"""
    return sorted((r for r in st["messages"].values() if r.get("late")), key=lambda r: r["time"], reverse=True)


def late_decide(ids, add):
    """补收的邮件：加入待办，或者不用管。"""
    n, gone = 0, []
    with _lock:
        st = load_state()
        for i in ids:
            rec = st["messages"].get(str(i))
            res = rec and rec.pop("late", None)
            if not res:
                continue
            n += 1
            if add:
                td, _ = upsert_todo(st, _msg_of(rec), res)
                rec["todo_id"] = td["id"]
                if res["category"] == "forward":
                    td["forward_msg"], td["forward_groups"] = rec["id"], res["forward"]["groups"]
            else:
                rec["manual_done"] = now().isoformat()
                gone.append(dict(rec))
        save_state(st)
    if gone:
        from . import flow
        flow.dismissed(gone)
    return n


def _till_broken(batches, broke):
    """读到一半断开（Outlook 正忙、网络断了）时，先把已经读到的处理完，错误留到最后再报。
    不然前面几批存下来以后就算「读过」了，它们的自动转发、写日历再也不会补做。"""
    try:
        yield from batches
    except mail.SafetyViolation:
        raise
    except Exception as e:
        broke.append(e)


def _span(st, bc, cfg, scan_days, started, full):
    """这个邮箱这次往回看多久：(是不是第一次, 上次时间, 天数, 比这还早的算以前漏掉的)。每个邮箱各记各的，新加的邮箱按第一次来。"""
    if bc.get("account") == cfg.get("account"):
        at, audit = st.get("last_scan"), st.get("audit_day")
    else:
        x = (st.get("box_scan") or {}).get(accounts.key(bc)) or {}
        at, audit = x.get("last"), x.get("audit")
    if not at:
        return True, None, scan_days, ""
    last = dt.datetime.fromisoformat(at)
    # 每天第一次核对整个范围，平时看最近 7 天。按编号比对，已有的不再读，范围大也不慢
    days = scan_days if full or audit != started.date().isoformat() else min(scan_days, max(WINDOW, (started - last).total_seconds() / 86400 + 0.25))
    return False, last, days, (last - dt.timedelta(days=2)).isoformat()


def _check_status(cfg, dry_run):
    """核对已发送邮件、旗标、已回复 / 已转发，找出「可能已经办完」的待办。返回找到几件。"""
    # Outlook 查询在锁外，写入时再合并
    try:
        marks = _marks(cfg) if mail.tells() else {}            # 先记下记号：核对的时候又有变动，下次还会再看
    except mail.SafetyViolation:
        raise
    except Exception as e:
        log(f"看不出邮箱有没有变动：{e}")
        marks = {}
    SCAN_STATUS.update(pct=88, msg="正在核对已发送邮件……")
    sent_at = {}
    try:
        sent, whole = [], True
        for one in accounts.loop(cfg, "读取已发送邮件"):
            with one as b:
                accounts.skip_closed(b)
                sent += sent_heads(b, 37)
            whole = whole and not one.err
        sent.sort(key=lambda m: m["time"], reverse=True)
        sent_at = {m["id"]: m["time"] for m in sent}
    except Exception as e:
        log(f"读取已发送邮件失败：{e}")
        sent, whole = [], False
    # 我发出去的新邮件：需要对方回复的，自动加入「等待回复」
    track = cfg.get("auto_track_sent", True)
    if (track or cfg.get("track_promises", True)) and not dry_run:
        try:
            SCAN_STATUS.update(msg="正在检查你发出的邮件是否需要等回复……")
            st_ = load_state()
            seen = set(st_.get("sent_seen") or [])
            fresh, near = [], (now() - dt.timedelta(days=3)).isoformat()
            new = not whole or any(m["time"] > near and m["id"] not in seen for m in sent)          # 刚读过的列表里没有新发出的，就不用再翻一遍
            for one in accounts.loop(cfg, "检查发出的邮件") if new else ():
                with one as b:
                    accounts.skip_closed(b)
                    fresh += [m for x in mail.iter_new(mail.sent_expr(b), {i: t for i, t in sent_at.items() if i in seen}, 3) for m in x if m["id"] not in seen]
            if fresh:
                from . import waits

                def judge(m):
                    try:
                        m["_track"], m["_deadline"], m["_reason"] = waits.needs_reply(
                            m["subject"], m.get("body", ""), dt.datetime.fromisoformat(m["time"][:19]), cfg) if track else (False, None, "")
                    except Exception as e:
                        m["_track"] = False
                        log(f"判断是否等回复失败：{e}")
                    return m
                with ThreadPoolExecutor(max_workers=4) as pool:
                    fresh = list(pool.map(judge, fresh))
                if cfg.get("track_promises", True):          # 放在「看过了」记下来之前：中途退出，下次还会再看
                    from . import promises
                    try:
                        n = promises.take(fresh, cfg)
                        if n:
                            log(f"你答应别人的事：记了 {n} 件")
                    except Exception as e:
                        log(f"记你答应别人的事失败：{e}")
                with _lock:
                    st = load_state()
                    n = waits.track_sent(st, fresh, cfg)
                    st["sent_tracking_init"] = True
                    save_state(st)
                if n:
                    log(f"等待回复：新增 {n} 件（你发出的邮件里要求对方回复）")
        except Exception as e:
            log(f"检查发出的邮件失败：{e}")

    if not dry_run:                       # 你发出的新邮件也写进资料库（带正文，只读）
        try:
            from . import library
            library.capture_sent(WINDOW, heads=sent, whole=whole)
        except Exception as e:
            log(f"资料库收录已发送邮件失败：{e}")
    # 旗标、已回复 / 已转发一次查完（sync_status 里），再据此找「可能已办完」的待办
    flags = {}
    try:
        SCAN_STATUS.update(pct=90, msg="正在同步已回复 / 已转发状态……")
        sync_status(sent, out_flags=flags, whole=whole)
    except Exception as e:
        log(f"同步处理状态失败：{e}")
    with _lock:
        st = load_state()
        suspected = _detect_handled(st, cfg, sent, flags or None)
        save_state(st)
    _STATUS.update(at=time.time(), marks=marks, since=0.0, owed=False)
    return suspected


def _which_auto(cfg, msgs, box=None):
    """这批新邮件各归哪条自动化：({编号: (自动化, 理由)}, {编号: (自动化, 理由, 分组)}, [AI 没回应、下次再问的])。
    前一个是规则 + AI（关键词没对上、但发件人是某条自动化管的人，让 AI 看是不是同一类）；后一个按内容认，不管谁发来的。
    和 AI 分类同时跑（见 _scan），所以只能看原邮件，不能用分类的结果。box：收了几个邮箱时，读附件要对着哪个。"""
    from . import autorules, topics
    ai_hits, topic_hits, missed = {}, {}, []
    with accounts.using(box) if box else contextlib.nullcontext():
        try:
            ai_hits = autorules.ai_match(cfg, msgs)
        except Exception as e:
            log(f"AI 判断自动化失败，只按关键词：{e}")
        try:
            topic_hits, missed = topics.match(cfg, [m for m in msgs if m["id"] not in ai_hits and not autorules.match(cfg, m)])
        except Exception as e:
            log(f"按内容判断自动化失败：{e}")
    return ai_hits, topic_hits, missed


def _scan(full, progress, dry_run=False, auto=False):
    cfg = load_config()
    if not cfg.get("setup_done") or not cfg.get("account"):
        raise ValueError("还没有完成首次设置：请在网页上选择邮箱账号")
    if dry_run:  # 试运行：不写日历、不打分类、不建草稿
        cfg.update(calendar_sync=False, meeting_sync=False, outlook_categories=False, auto_create_forward_drafts=False)
    st = load_state()
    st0_ = st
    scan_days = float(cfg.get("scan_days", 30))
    started = now()
    today = started.date().isoformat()
    log(f"开始扫描：最近 {_span(st, accounts.each(cfg)[0], cfg, scan_days, started, full)[2]:.0f} 天")
    SCAN_STATUS.update(stage="read", pct=2, msg="正在读取最新邮件……")

    created_ids, auto_forward, follow, starred, unread_new = [], [], [], [], []
    fetched = new_count = 0
    from . import llm
    ai_on = llm.ready(ai_conf(cfg))
    recent_cut = (now() - dt.timedelta(hours=cfg.get("auto_draft_recent_hours", 48))).isoformat()
    old_cut = (now() - dt.timedelta(days=cfg.get("first_run_recent_days", 7))).isoformat()
    # 从最新的邮件开始一批批读：每批读完立刻分析并保存，看板上马上能看到。
    # 读邮件、AI 分析在锁外做；写入时重新读取最新状态再合并，避免覆盖你在看板上同时做的修改。
    all_new = []
    late_n = 0
    unread = {i for i, r in st["messages"].items() if r.get("unreadable")}       # 上次读不到正文的，这次再试
    broke, errs, done = [], [], []
    boxes = accounts.each(cfg)
    multi = len(boxes) > 1
    for bc in boxes:
        first_run, last, days, late_cut = _span(st0_, bc, cfg, scan_days, started, full)
        why = accounts.why_not(bc, auto) if multi else ""
        if why:                                              # Outlook 没开时不去叫醒它，别的邮箱照常收
            errs.append((bc, RuntimeError(why)))
            continue
        broke = []
        if multi:
            SCAN_STATUS.update(msg=f"正在读取 {accounts.name(bc)} 的邮件……")
        with accounts.using(bc) if multi else contextlib.nullcontext():
            for batch in _till_broken(mail.iter_new(mail.inbox_expr(bc["account"]), {i: r["time"] for i, r in st["messages"].items() if i not in unread}, days), broke):
                fetched += len(batch)
                if unread and not dry_run:
                    _fill_unread(bc, [m for m in batch if m["id"] in unread and not m.get("unreadable")], created_ids)
                known = set(load_state()["messages"])
                new_msgs = [m for m in batch if m["id"] not in known]
                new_count += len(new_msgs)
                ordered = sorted(new_msgs, key=lambda x: x["time"])
                all_new += ordered
                if ai_on and ordered:
                    SCAN_STATUS["msg"] = f"AI 正在分类 {len(ordered)} 封邮件……"
                with ThreadPoolExecutor(max_workers=7 if ai_on else 1) as pool:
                    # 「符合哪条自动化」和「算哪一类」互不依赖：一起问 AI，不排队，新邮件更快处理完
                    autos = pool.submit(_which_auto, cfg, ordered, bc if multi else None) if ordered and not first_run and not dry_run else None
                    results = list(pool.map(lambda x: analyze(dict(x, body="") if x.get("unreadable") else x, bc), ordered))
                # 每封新邮件写一张资料库卡片（长期保存，不随邮件记录清理）
                if not dry_run:
                    try:
                        from . import library
                        library.add([library.card_from(m, r) for m, r in zip(ordered, results) if not is_self_mail(m, cfg)])
                    except Exception as e:
                        log(f"写资料库失败：{e}")
                ai_hits, topic_hits, missed = autos.result() if autos else ({}, {}, [])
                if ai_hits or topic_hits:
                    from . import autorules, learn, topics
                    for m, res in zip(ordered, results):
                        try:
                            if m["id"] in ai_hits:
                                r, why = ai_hits[m["id"]]
                                autorules.ACTIONS[r.get("action", "split")][1] and learn.apply(res, {"category": autorules.ACTIONS[r.get("action", "split")][1], "example": r.get("kw")}, m, cfg)
                                ev = f"AI 认出是「{r.get('kw')}」这一类" + (f"：{why}" if why else "")
                            elif m["id"] in topic_hits:
                                r, why, gs = topic_hits[m["id"]]
                                learn.apply(res, {"category": topics.todo(cfg, r, gs)[0], "example": topics.title(r)}, m, cfg)
                                if res.get("forward"):
                                    res["forward"]["groups"] = topics.groups_of(cfg, r, gs) or res["forward"]["groups"]
                                ev = f"符合自动化「{topics.title(r)}」" + (f"：{why}" if why else "")
                            else:
                                continue
                            res["evidence"], res["reason"] = [ev] + (res.get("evidence") or [])[1:3], ev
                        except Exception as e:                       # 一封没弄成，不影响别的；这封当没认出来，不自动处理
                            log(f"按自动化分类失败 {m['id']}：{e}")
                            ai_hits.pop(m["id"], None), topic_hits.pop(m["id"], None)
                if missed:
                    from . import notices
                    notices.safe("remind", f"AI 没有回应，有 {len(missed)} 封新邮件还没按内容判断要不要自动处理，下次同步会再试", {}, key=f"topic:{today}")
                with _lock:
                    st = load_state()
                    for m, res in zip(ordered, results):
                        if m["id"] in st["messages"]:
                            continue
                        rec = {k: m[k] for k in ("id", "time", "subject", "sender_name", "sender", "attachments", "conversation")}
                        rec.update(to_me=bc["account"].lower() in m["to"], cc_me=bc["account"].lower() in m["cc"],
                                   snippet=letter(m["body"], m["subject"])[:400], category=res["category"], tag=res.get("tag") or "", priority=res["priority"],
                                   summary=res["summary"], reason=res["reason"], engine=res["engine"], forward=res.get("forward"),
                                   evidence=res.get("evidence", []), ol_replied=m.get("replied"), ol_forwarded=m.get("forwarded"),
                                   todo_id=None)
                        if res.get("ai_failed"):
                            rec["ai_failed"] = True                 # 连不上 AI 时先用规则分的，下次扫描再补
                        if m["id"] in missed:
                            rec["topic_miss"] = True                # 该不该自动处理还没判断出来，下次再问
                        if m.get("unreadable"):                     # 正文读不到：照样收下，写明原因，提醒你去看
                            rec["unreadable"] = str(m["unreadable"])[:200]
                            rec["snippet"] = m["body"][:400]
                            if not first_run and not dry_run:
                                unread_new.append((m["id"], m["subject"]))
                        if accounts.routed(cfg):
                            rec["box"] = accounts.key(bc)
                        st["messages"][m["id"]] = rec
                        if not first_run and not dry_run and m["time"] >= recent_cut and not m.get("unreadable"):
                            from . import autorules, changes
                            r = autorules.match(cfg, m) or (ai_hits.get(m["id"]) or topic_hits.get(m["id"]) or (None,))[0]
                            if r:                                   # 自动化管的这一类：同步完和上一期比，见 changes
                                changes.mark(rec, r)
                                if m["id"] in ai_hits or m["id"] in topic_hits:
                                    rec["ai_rule"] = r["id"]
                        if m.get("sender", "").lower() not in accounts.mine(cfg):
                            try:
                                from . import waits
                                n_in = waits.match_replies(st, [m])
                                if rec.pop("ack", None):
                                    rec["category"] = "fyi"
                                    rec["reason"] = "对方说收到了，表还没交，接着在「跟进」里等"
                                    rec["evidence"] = [rec["reason"]]
                                    res = dict(res, todo=None, category="fyi")
                                elif n_in or rec.get("reply_to_wait"):
                                    # 你在等的回信：在「等待回复」里打勾就够了，不再单独生成待办
                                    ws = st["waits"].get(rec.get("reply_to_wait") or "") or {}
                                    rec["category"] = "fyi"
                                    rec["reason"] = f"对《{ws.get('subject', '')}》的回复，已在「跟进」里打勾"
                                    rec["evidence"] = [rec["reason"]]
                                    res = dict(res, todo=None, category="fyi")
                            except Exception as e:
                                log(f"匹配回复失败：{e}")
                        if res.get("todo") and m["time"] < late_cut:
                            # 以前漏掉的旧邮件：先放进「补收」，加不加待办由你定，不会一下子冒出一堆旧事
                            rec["was_late"] = True
                            rec["late"] = {k: res.get(k) for k in ("category", "priority", "todo", "forward")}
                            late_n += 1
                        elif res.get("todo"):
                            td, is_new = upsert_todo(st, m, res)
                            rec["todo_id"] = td["id"]
                            if td.get("event_id") and td.get("deadline") and not is_new:
                                follow.append(td["id"])
                            if is_new:
                                created_ids.append(td["id"])
                                if first_run and m["time"] < old_cut:
                                    td["status"] = "suspected"
                                    td["suspect_reason"] = "首次导入的历史邮件（超过 7 天），请确认是否已经处理"
                            from . import autorules, topics
                            rule = None if first_run else (autorules.match(cfg, m) or (ai_hits.get(m["id"]) or topic_hits.get(m["id"]) or (None,))[0])
                            if rule and (m["id"] in ai_hits or m["id"] in topic_hits):
                                rec["ai_rule"] = rule["id"]
                            if rule and is_new and (rule.get("action") == "star" or rule.get("action") == "to_group" and topics.todo(cfg, rule, topic_hits[m["id"]][2])[1]):
                                td["star"] = True                       # 你设的自动化：这类邮件一来就标重点
                                starred.append((rule["id"], td["id"], td["title"], m["id"]))
                            if res["category"] == "forward":
                                td["forward_msg"] = m["id"]
                                td["forward_groups"] = res["forward"]["groups"]
                                frule = rule if rule and rule.get("action", "split") in ("split", "forward_to", "to_group") else None
                                if frule and frule.get("action") == "to_group":
                                    frule = dict(frule, hit=topic_hits[m["id"]][2])
                                if (cfg.get("auto_create_forward_drafts") or frule) and not first_run and m["time"] >= recent_cut and not m.get("forwarded"):
                                    _will(rec, auto_forward, frule)
                            elif (rule and rule.get("action") == "to_group" and m["id"] in topic_hits and topics.writes(cfg, rule, topic_hits[m["id"]][2])
                                  and m["time"] >= recent_cut and not m.get("replied")):
                                _will(rec, auto_forward, dict(rule, hit=topic_hits[m["id"]][2]))      # 只要写回复的，不归「需要转发」
                    save_state(st)
                oldest = dt.datetime.fromisoformat(min(m["time"] for m in batch))
                covered = (now() - oldest).total_seconds() / 86400
                SCAN_STATUS.update(pct=min(85, int(5 + 80 * covered / max(days, 0.01))),
                                   msg=f"新邮件 {new_count} 封（到 {oldest.month}月{oldest.day}日）")
        if broke:
            errs.append((bc, broke[0]))
        else:
            done.append((bc, days))
            accounts.fine(bc)
    broke = [e for _, e in errs]
    for bc, e in errs if multi else ():
        accounts.failed(bc, e)
        log(f"{accounts.name(bc)} 没有收完：{e}")
    if multi and done:
        broke = []                                           # 有邮箱收好了：照常往下走，没收成的在页面上单独写明
    if broke and not new_count:                              # 一封新的都没读到：没有要善后的，直接报错
        raise broke[0]
    from . import notices
    for mid, subj in unread_new:
        notices.safe("remind", f"「{clean_subject(subj)[:30]}」读不到正文，请在邮箱里打开看", {"mid": mid, "tab": "reply"}, key=f"unread:{mid}")
    log(f"新邮件 {new_count} 封" + (f"，其中 {late_n} 封以前漏掉的旧邮件放进「补收」" if late_n else ""))
    if ai_on and not dry_run:
        try:
            _retry_ai(cfg, created_ids)
        except Exception as e:
            log(f"补做 AI 分类失败：{e}")
        try:
            _retry_topics(cfg, created_ids, auto_forward, starred, recent_cut, {m["id"] for m in all_new})
        except Exception as e:
            log(f"补做按内容的自动化失败：{e}")
    if not dry_run:
        _resume(cfg, auto_forward, recent_cut)
    # 新来的会议纪要存一份全文到「资料」（不随邮件记录清理）
    if not dry_run:
        try:
            from . import kb
            kb.capture(all_new)
        except Exception as e:
            log(f"存会议纪要失败：{e}")

    # 你正在用 Outlook 时，自动同步只收新邮件；状态等你停下来马上核对（见 touched）
    light = auto and not dry_run and bool(st0_.get("last_scan")) and mail.in_use()
    if light:
        _STATUS.update(owed=True, since=_STATUS["since"] or time.time())
    suspected = 0 if light else _check_status(cfg, dry_run)

    # 日历 & 分类（Outlook 操作在锁外）
    SCAN_STATUS.update(pct=93, msg="正在写入日历和分类……")
    events, event_ids = 0, {}
    st0 = load_state()
    for tid in created_ids:
        td = st0["todos"].get(tid)
        if not td or td["status"] != "open":
            continue
        if cfg.get("calendar_sync") and cfg.get("calendar_id") and td.get("deadline") and td["deadline"] >= now().isoformat() and not td.get("event_id"):
            try:
                from . import manual
                event_ids[tid] = manual.make_event(td, cfg)
                events += 1
            except Exception as e:
                log(f"写日历失败：{e}")
        if cfg.get("outlook_categories"):
            cat = cfg["category_forward"] if td["kind"] == "forward" else cfg["category_todo"]
            for mid in td["msg_ids"]:
                try:
                    mail.set_category(mid, cat, True)
                except Exception as e:                          # 标签没打上不要紧，后面的自动处理和存盘要照常做
                    log(f"打分类标签失败 {mid}：{e}")

    # 会议 / 培训通知（不是 Outlook 会议邀请的那种）：识别出时间就加进日历，提前 30 分钟提醒
    meet_events = {}
    if cfg.get("meeting_sync") and cfg.get("calendar_id"):
        from .dates import find_meeting_time
        for m in all_new:
            rec0 = st0["messages"].get(m["id"]) or {}
            if rec0.get("category") != "meeting" or rec0.get("meeting_event"):
                continue
            try:
                when, minutes, src = find_meeting_time(m["subject"] + "\n" + letter(m.get("body", ""), m["subject"])[:3000],
                                                       dt.datetime.fromisoformat(m["time"][:19]))
                if not when or when < now():
                    continue
                if mail.message_class(m["id"]) != "incoming message":
                    continue                      # 正式会议邀请本来就在日历里
                notes = f"来自邮件：{m['subject']}\n发件人：{m.get('sender_name', '')}\n时间：{src}\n\n{letter(m.get('body', ''), m['subject'])[:800]}"
                meet_events[m["id"]] = mail.create_event(cfg["calendar_id"], "[会议] " + clean_subject(m["subject"]),
                                                            when, minutes or 60, notes, 30)
                events += 1
            except Exception as e:
                log(f"会议写日历失败：{e}")

    with _lock:
        st = load_state()
        for mid, eid in meet_events.items():
            if mid in st["messages"]:
                st["messages"][mid]["meeting_event"] = str(eid)
        for tid, eid in event_ids.items():
            if tid in st["todos"]:
                st["todos"][tid]["event_id"] = eid
        for bc, days in done:                                # 没读完就不算扫过，下次从头核对
            if bc["account"] == cfg["account"]:
                st["last_scan"] = started.isoformat()
                if days >= scan_days:
                    st["audit_day"] = today
            else:
                x = st.setdefault("box_scan", {}).setdefault(accounts.key(bc), {})
                x["last"] = started.isoformat()
                if days >= scan_days:
                    x["audit"] = today
        _prune(st, cfg)
        save_state(st)

    from . import manual
    st = load_state()
    for tid in dict.fromkeys(follow) if not dry_run else ():                     # 截止时间跟着新来信变了：日历事项一起挪
        if tid in st["todos"]:
            manual._calendar_follow(st["todos"][tid], cfg, True)

    if not dry_run and any(w.get("collect") and w.get("status") == "open" for w in (st.get("waits") or {}).values()):
        from . import collect
        try:
            collect.sweep()                                # 发出去要填的表：谁交了、收齐了没有
        except Exception as e:
            log(f"收表处理失败：{e}")
        now_ = load_state()["messages"]
        for x in [x for x in auto_forward if (now_.get(x[0]) or {}).get("reply_to_wait")]:        # 认出来是同事代交的表：不能再当新邮件拆一遍
            auto_forward.remove(x)
            _settle(x[0])
    drafts = 0
    from . import autorules, notices
    for rid, tid, title, smid in starred:                  # 存好待办以后再记，免得和上面写入的数据互相覆盖
        autorules.ran(rid, 0, smid)
        notices.safe("remind", f"按你设的自动化，把「{title[:30]}」加进待办并标为重点", {"todo": tid}, key=f"star:{tid}")
    for mid, rule, subj in auto_forward:
        if dry_run:                                        # 试运行：不写草稿、不发信；记号还在，下次正式扫描会做
            break
        _settle(mid, begin=True)
        drafts += auto_forward_one(mid, rule, subj)
        _settle(mid)

    if not dry_run:
        from . import changes
        changes.catch_up()
        try:
            notify_new(created_ids)
        except Exception as e:
            log(f"通知失败：{e}")
        for fn in (daily_backup, refresh_style):
            try:
                fn()
            except Exception as e:
                log(f"{fn.__name__} 失败：{e}")
    summary = {"fetched": fetched, "new": new_count, "late": late_n, "new_todos": len(created_ids),
               "suspected": suspected, "events": events, "drafts": drafts}
    if broke:
        log(f"只读到一部分（已处理 {new_count} 封），下次接着读：" + json.dumps(summary, ensure_ascii=False))
        raise broke[0]
    log("扫描完成：" + json.dumps(summary, ensure_ascii=False))
    SCAN_STATUS["pct"] = 100
    SCAN_STATUS["finished"] = now().isoformat()
    if errs:
        SCAN_STATUS["last_error"] = "；".join(f"{accounts.name(b)} 没收到：{reason.why(e)}" for b, e in errs) + "。其他邮箱已收好"
    SCAN_STATUS["msg"] = (f"完成：新邮件 {new_count} 封，新待办 {len(created_ids)} 条，"
                          f"写入日历 {events} 条，生成草稿 {drafts} 封")
    return summary


def _prune(st, cfg):
    """邮件记录只保留扫描范围内的；待办（包括已完成的）关联的邮件永远保留，已完成的待办也不再删除。"""
    keep_days = max(float(cfg.get("scan_days", 30)), 7) + 5
    cut = (now() - dt.timedelta(days=keep_days)).isoformat()
    linked = {m for t in st["todos"].values() for m in t["msg_ids"]}
    for mid in list(st["messages"]):
        if st["messages"][mid]["time"] < cut and mid not in linked:
            del st["messages"][mid]
    # 已不存在的邮件，清掉草稿索引
    di = st.get("draft_index") or {}
    for k in [k for k, v in di.items() if v not in st["messages"]]:
        del di[k]


# ---------------- 转达草稿 ----------------
def text_to_html(text, style=None):
    """正文转成邮件 HTML。加粗、标黄、表格这些格式写法见 markup.py；style：照以前某封邮件的样子排。"""
    from . import markup
    return markup.to_html(text, style)


def auto_forward_one(mid, rule, subj):
    """按自动化处理一封新邮件：写草稿、能直接发的发出去、发不了的把原因记下来并告诉你。返回写了几封草稿。"""
    from . import autorules, notices, topics
    from .analyzer import clean_subject as _cs
    made = 0
    rid = rule and rule["id"]
    why = "按你设的自动化" if rid else "按「要转发的邮件自动写好草稿」"
    try:
        SCAN_STATUS.update(msg="正在生成转发草稿……", writing=True)      # 写草稿时退出会留下重复的草稿，退出前等它写完这一件
        by_topic = bool(rule) and rule.get("action") == "to_group"
        r = topics.drafts(mid, rule, rule["hit"]) if by_topic else autorules.forward_to(mid, rule) if rule and rule.get("action") == "forward_to" else make_forward_drafts(mid, (rule or {}).get("route"), (rule or {}).get("tpl") or "", must=bool(rule))
        n = len({d.get("draft_id") for d in r.get("drafts", [])})
        made = len(r.get("drafts", []))
        if rid:
            autorules.ran(rid, n, mid)
        sent, left, note, whole = [], [], "", bool(rule) and rule.get("action") == "forward_to"
        if n and rule and autorules.sends(load_config(), rule):
            from . import compose
            try:
                if not by_topic and (load_state()["messages"].get(str(mid)) or {}).get("ai_rule") == rid:
                    raise ValueError(f"主题里没有「{rule.get('kw') or rule.get('example') or ''}」，是 AI 觉得像这一类，要你看一眼" + (f"。另外，{r['doubt']}" if r.get("doubt") else ""))
                if r.get("doubt", "没有核对过"):
                    raise ValueError(r.get("doubt") or "没有核对过")
                one = {}                                       # 几个分组合写的一封，只发一次
                for d in r["drafts"]:
                    one.setdefault(d["draft_id"], []).append(d)
                sent, left = compose.send_auto(mid, rid, [{"draft_id": i, "group": "" if whole else "、".join(d["group"] for d in ds), **({"key": ds[0]["key"]} if "key" in ds[0] else {})} for i, ds in one.items()], r.get("extra") or ())
                note = left[0][1] if left else ""
            except Exception as e:
                note = reason.why(e)
                log(f"没有自动发出 {mid}：{e}" + "".join(f"；{autorules.at(w)}" for w in r.get("where") or []))
            autorules.noted(mid, note, r.get("where") if not sent else (), left, missed=r.get("missed"), then=r.get("next") if note else "")
        elif n:
            autorules.noted(mid, "", missed=r.get("missed"))
        names = r["drafts"][0]["group"] if whole and n else "、".join(sent)
        go = {"mid": mid, "tab": "split"}
        miss = r.get("missed") or {}
        less = f"。还有 {len(miss)} 份没写草稿：" + "；".join(f"{g}，{w}" for g, w in list(miss.items())[:3]) if miss and n else ""
        tell = "；".join(x for x in str(r.get("note") or "").split("；") if x and x != note)      # 没发出的原因已经说过的，不再说一遍
        less += f"。{r['tell']}" if r.get("tell") and n else ""
        more = f"。{tell}" if by_topic and tell else ""
        if by_topic and not sent and not note:
            gs, extra = "、".join(dict.fromkeys(d["group"] for d in r["drafts"])), "".join(f"。{r[k]}" for k in ("note", "tell") if r.get(k))
            notices.safe("confirm" if n else "remind" if r.get("hold") else "system", f"「{_cs(subj)[:30]}」符合{gs or '、'.join(rule['hit'])}，" + (f"写好了 {n} 封草稿，检查后再发送{extra}" if n else f"没有写草稿{extra}"),
                         go, key=f"fwd:{mid}", popup=bool(n or r.get("hold")))
        elif sent and not left:
            notices.safe("system", f"{why}，已把「{_cs(subj)[:30]}」" + (f"转发给 {names[:40]}" if whole else f"发出 {len(sent)} 封：{names[:80]}" if by_topic else f"拆成 {len(sent)} 份发出：{names[:80]}") + less + more, go, key=f"fwd:{mid}", popup=True)
        elif sent:
            notices.safe("confirm", f"「{_cs(subj)[:30]}」已自动发出 {len(sent)} 份，还有 {len(left)} 份等你确认：{'、'.join(g for g, _ in left)[:40]}，{note}{less}{more}", go, key=f"fwd:{mid}", popup=True)
        elif note:
            notices.safe("confirm", f"「{_cs(subj)[:30]}」没有自动发出，草稿在草稿箱：{note}" + (f"（{autorules.at(r['where'][0])}）" if r.get("where") else "") + less + more, go, key=f"fwd:{mid}", popup=True)
        elif n and rule and rule.get("action") == "forward_to":
            notices.safe("confirm", f"{why}写好了「{_cs(subj)[:30]}」的转发草稿，检查后再发送", {"mid": mid, "tab": "split"}, key=f"fwd:{mid}", popup=True)
        elif n:
            notices.safe("confirm", f"{why}拆好了「{_cs(subj)[:30]}」：{n} 封草稿在草稿箱，检查后再发送{less}", {"mid": mid, "tab": "split"}, key=f"fwd:{mid}", popup=True)
        else:
            no = "；".join(str(x) for x in [r.get("error"), *(r.get("warnings") or []), *(r.get("skipped") or [])] if x)[:200] or "没有写出草稿，请打开这封邮件手动拆分"
            autorules.noted(mid, no, fail=True)
            notices.safe("system", f"{why}处理「{_cs(subj)[:30]}」时没拆出能发的草稿：{no}", {"mid": mid, "tab": "split"}, key=f"fwd:{mid}")
    except Exception as e:
        log(f"生成转达草稿失败 {mid}：{type(e).__name__} {e}")
        autorules.noted(mid, reason.why(e), fail=True)
        notices.safe("system", f"{why}自动拆分「{_cs(subj)[:30]}」没成功：{reason.why(e)}", {"mid": mid, "tab": "split"}, key=f"fwd:{mid}")
    finally:
        SCAN_STATUS["writing"] = False
    return made


def make_forward_drafts(msg_id, route=None, tpl="", only=None, skip=(), tweak=None, must=False):
    """定时扫描自动生成：默认正文 + 默认附件（只存草稿箱）。route：自动化里单独改过的收件人；tpl：自动化里设的邮件模板；only：只写给这几个分组；must：说好了是拆开分发，拆不开就不写。"""
    from . import forward
    return forward.auto(msg_id, route, tpl, only, skip, tweak, must)


def backfill_evidence():
    """为旧记录补上"识别依据"（只补依据，不改变分类）。看板服务启动时调用。"""
    from .analyzer import analyze_rules
    cfg = load_config()
    with _lock:
        st = load_state()
        n = 0
        for rec in st["messages"].values():
            if rec.get("evidence") is not None:
                continue
            bc = accounts.seen_by(rec, cfg)
            me = bc["account"].lower()
            m = {"subject": rec["subject"], "body": rec.get("snippet", ""), "time": rec["time"],
                 "to": [me] if rec.get("to_me") else [], "cc": [me] if rec.get("cc_me") else [],
                 "attachments": rec.get("attachments", []), "sender": rec.get("sender", "")}
            r = analyze_rules(m, bc)
            ev = r.get("evidence", [])
            if r["category"] != rec["category"]:
                ev = [f"识别结果：{rec.get('reason', '')}"] + [e for e in ev if e.startswith(("你在", "原文", "附件", "截止", "有 Excel"))]
            rec["evidence"] = ev
            n += 1
        if n:
            save_state(st)
    return n


def _reapply(st, rec, m, res, created_ids):
    """用新的分类结果更新邮件记录和待办（st 已加锁）。不会直接删待办，改判成不用处理的放进「可能已办完」。"""
    out = {"changed": int(rec["category"] != res["category"]), "new_todos": 0, "to_confirm": 0}
    rec.update({k: res.get(k) for k in ("category", "tag", "priority", "summary", "reason", "engine", "forward")}, evidence=res.get("evidence", []))
    if not res.get("ai_failed"):
        rec.pop("ai_failed", None)
    td = st["todos"].get(rec.get("todo_id") or "")
    if res.get("todo") and not (td and td["status"] != "done"):
        td2, is_new = upsert_todo(st, m, res)
        rec["todo_id"] = td2["id"]
        if res["category"] == "forward":
            td2["forward_msg"] = m["id"]
            td2["forward_groups"] = res["forward"]["groups"]
        if is_new:
            out["new_todos"] = 1
            created_ids.append(td2["id"])
    elif res.get("todo") and td:
        if res["todo"].get("deadline") and not td.get("deadline"):
            td["deadline"], td["deadline_text"] = res["todo"]["deadline"], res["todo"].get("deadline_text")
        nt = res["todo"]["title"] or td["title"]
        if td["kind"] == "forward":
            nt = forward_title(nt)
        td["title"] = nt
    elif not res.get("todo") and td and td["status"] == "open":
        td["status"] = "suspected"
        td["suspect_reason"] = f"AI 重新判断为「{CAT_LABEL.get(res['category'], res['category'])}」：{res['reason'].replace('AI 判断：', '')[:60]}"
        out["to_confirm"] = 1
    return out


def reclassify(days=7, since=None):
    """开启 AI 模式后：用 AI 重新分类最近 days 天的邮件，以及所有未完成待办关联的邮件。

    - 原来不是待办、AI 认为需要处理的 -> 新建待办
    - 原来是待办、AI 认为不需要处理的 -> 放进「待确认完成」，由你确认（不会直接删）
    since：只补分类这个时间之后到的、当时是用规则分类的邮件（重新打开 AI 模式时用），别的一律不动。
    """
    from . import llm
    cfg = load_config()
    if not llm.ready(ai_conf(cfg)):
        return {"error": llm.missing(ai_conf(cfg)) or "AI 模式未开启"}
    if not _take():
        return {"error": BUSY}
    _hold(pct=3, msg="AI 重新分类：正在读取邮件……")
    try:
        st = load_state()
        open_ids = {m for t in st["todos"].values() if t["status"] == "open" for m in t["msg_ids"]}
        if since:
            # 只补 AI 关闭期间进来、用规则分类的邮件；AI 分过的、你手动改过的都不动
            keep = {mid for mid, r in st["messages"].items() if r["time"] >= since[:19]
                    and r.get("engine") == "rules" and not str(r.get("reason", "")).startswith("你改为")
                    and not r.get("reply_to_wait")}
            if not keep:
                SCAN_STATUS.update(pct=100, msg="AI 模式已开启：关闭期间没有需要补分类的邮件")
                return {"total": 0}
            open_ids = keep
            days = max(0.01, (now() - dt.datetime.fromisoformat(since[:19])).total_seconds() / 86400)
        oldest_open = min([st["messages"][m]["time"] for m in open_ids if m in st["messages"]] or [now().isoformat()])
        span = max(days, (now() - dt.datetime.fromisoformat(oldest_open)).total_seconds() / 86400 + 0.5)
        cut = (now() - dt.timedelta(days=days)).isoformat()
        targets = []
        home = {}
        for one in accounts.loop(cfg, "重新分类时读邮件", need=True):
            with one as b:
                accounts.skip_closed(b)
                for batch in mail.iter_folder(mail.inbox_expr(b["account"]), span):
                    got = [m for m in batch if m["id"] in open_ids or not since and m["time"] >= cut]
                    targets += got
                    home.update((m["id"], b) for m in got)
                    SCAN_STATUS["msg"] = f"AI 重新分类：已读取 {len(targets)} 封……"
        total = len(targets)
        done = [0]

        def work(m):
            r = analyze(m, home[m["id"]])
            done[0] += 1
            SCAN_STATUS.update(pct=5 + int(85 * done[0] / max(total, 1)), msg=f"AI 正在分类 {done[0]}/{total}")
            return r
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(work, targets))
        try:                                   # 重新分类时 AI 顺带写的卡片内容，也更新到资料库
            from . import library
            library.add([library.card_from(m, r) for m, r in zip(targets, results) if not is_self_mail(m, cfg)])
        except Exception as e:
            log(f"写资料库失败：{e}")
        stats = {"total": total, "new_todos": 0, "to_confirm": 0, "changed": 0}
        with _lock:
            st = load_state()
            for m, res in zip(targets, results):
                rec = st["messages"].get(m["id"])
                if not rec:
                    continue
                for k, v in _reapply(st, rec, m, res, []).items():
                    stats[k] += v
            save_state(st)
        SCAN_STATUS.update(pct=100, msg=f"AI 重新分类完成：{total} 封，分类有变化 {stats['changed']} 封，"
                                        f"新待办 {stats['new_todos']} 条，待你确认 {stats['to_confirm']} 条")
        log("AI 重新分类：" + json.dumps(stats, ensure_ascii=False))
        return stats
    except Exception as e:
        SCAN_STATUS["last_error"] = reason.why(e)
        log("AI 重新分类出错：" + traceback.format_exc())
        raise
    finally:
        leave()
        _scan_lock.release()


def mark_handled(ids):
    """把一批邮件标为已处理（不改分类）；对应的待办一起完成。返回处理的邮件数。"""
    todo_ids = set()
    with _lock:
        st = load_state()
        n = 0
        for mid in ids:
            rec = st["messages"].get(mid)
            if not rec:
                continue
            rec["manual_done"] = now().isoformat()
            n += 1
            td = st["todos"].get(rec.get("todo_id") or "")
            if td and td["status"] != "done":
                todo_ids.add((td["id"], td["status"]))
        save_state(st)
    for tid, _ in todo_ids:
        set_todo_status(tid, "done")
    return n, {"msgs": [m for m in ids if m in st["messages"]], "todos": [{"id": i, "prev": p} for i, p in todo_ids]}


def set_category(msg_id, category, learn_it=True, unlearn=False):
    """你手动改邮件分类：改分类、相应地关闭或生成待办，并记住这类邮件以后怎么分。"""
    from . import learn
    from .analyzer import clean_subject as _cs
    cfg = load_config()
    close_tid, open_tid = None, None
    with _lock:
        st = load_state()
        rec = st["messages"].get(str(msg_id))
        if not rec:
            raise ValueError("找不到这封邮件")
        old = rec.get("category")
        rec["category"] = category
        rec["reason"] = f"你改为「{learn.LABEL.get(category, category)}」"
        rec["evidence"] = [rec["reason"]] + (rec.get("evidence") or [])[:3]
        td = st["todos"].get(rec.get("todo_id") or "")
        if category in ("fyi", "low", "meeting"):
            if td and td["status"] != "done":
                close_tid = td["id"]
                td["done_reason"] = "你标记为不需要处理"
        elif not td or td["status"] == "done" or (category == "forward") != (td.get("kind") == "forward"):
            if td and td["status"] != "done":
                close_tid = td["id"]
            kind = "forward" if category == "forward" else "todo"
            title = forward_title(_cs(rec["subject"])) if kind == "forward" else _cs(rec["subject"])
            msg = _msg_of(rec)
            from . import dates
            try:
                when, frag = dates.find_deadline(f"{rec['subject']}\n{rec.get('snippet') or ''}", dt.datetime.fromisoformat(rec["time"][:19]))
            except Exception:
                when, frag = None, None
            res = {"category": category, "priority": 2, "todo": {"title": title, "deadline": when.isoformat(timespec="minutes") if when else None, "deadline_text": frag or "", "kind": kind}}
            ntd, _ = upsert_todo(st, msg, res)
            ntd["status"] = "open"
            if kind == "forward":
                ntd["forward_msg"] = rec["id"]
                rec["forward"] = rec.get("forward") or {"groups": [p["name"] for p in cfg["groups"]], "note": ""}
            rec["todo_id"] = ntd["id"]
            open_tid = ntd["id"]
        save_state(st)
    if close_tid:
        set_todo_status(close_tid, "done")
    try:
        from . import library
        library.set_category(msg_id, category)
    except Exception as e:
        log(f"资料库同步分类失败：{e}")
    learned = False
    if (learn_it and old != category) or unlearn:
        with _lock:
            c2 = load_config()
            if learn.forget_rule(c2, rec.get("sender"), rec["subject"]) if unlearn else learn.remember(c2, rec.get("sender"), rec["subject"], category):
                save_config(c2)
                learned = not unlearn
    return {"closed": close_tid, "opened": open_tid, "old": old, "learned": learned}


def dismiss_forward(todo_id):
    """「不是转达」：关掉这条转达待办，邮件改为仅供知悉。"""
    with _lock:
        st = load_state()
        td = st["todos"].get(todo_id)
        if not td:
            raise ValueError("找不到这条待办，可能已经被清理。请刷新页面")
        undo = {"todos": [{"id": td["id"], "prev": td["status"]}],
                "cats": [{"id": m, "category": st["messages"][m].get("category"), "reason": st["messages"][m].get("reason", "")} for m in td["msg_ids"] if m in st["messages"]]}
        td["status"] = "done"
        td["done_at"] = now().isoformat()
        td["suspect_reason"] = "你标记为「不用转发」"
        for mid in td["msg_ids"]:
            if mid in st["messages"]:
                st["messages"][mid]["category"] = "fyi"
                st["messages"][mid]["reason"] = "你标记为不需要转发"
        save_state(st)
    try:
        from . import learn
        rec0 = st["messages"].get(td["msg_ids"][0]) or {}
        with _lock:
            c2 = load_config()
            if learn.remember(c2, rec0.get("sender"), rec0.get("subject"), "fyi"):
                save_config(c2)
                undo["learned"] = td["msg_ids"][0]
    except Exception as e:
        log(f"记住分类失败：{e}")
    cfg = load_config()
    if cfg.get("outlook_categories"):
        for mid in td["msg_ids"]:
            mail.set_category(mid, cfg["category_forward"], on=False)
    if td.get("event_id"):                       # 和「完成」一样：日历标题、Outlook 旗标跟着改
        try:
            mail.set_event_subject(td["event_id"], "[已完成] " + td["title"])
        except Exception as e:
            log(f"同步日历标题失败：{e}")
    _push_flags(td, "done")
    return undo


# ---------------- 处理记录：已回复 / 已转发 / 已转达（草稿或已发送） ----------------
DROPPED = ("gone", "off")          # 草稿没了（被换掉、在邮箱里删了）、你点了「不发了」
ACTION_LABEL = {"reply": "已回复", "reply_all": "已回复全部", "forward": "已转发", "relay": "已分发"}


def record_action(msg_id, action):
    """action: {type, to, cc, draft_id, groups?}；状态先记为草稿。"""
    with _lock:
        st = load_state()
        rec = st["messages"].get(str(msg_id))
        if not rec:
            return
        a = dict(action, time=now().isoformat(), state="draft")
        rec.setdefault("actions", []).append(a)
        if a.get("draft_id"):
            st.setdefault("draft_index", {})[str(a["draft_id"])] = str(msg_id)
        try:
            from . import waits
            waits.add(st, msg_id, a, load_config())
        except Exception as e:
            log(f"记录等待回复失败：{e}")
        save_state(st)


def mark_draft_sent(draft_id, via="system"):
    """草稿已发送：更新对应邮件的处理记录。返回邮件 id。"""
    with _lock:
        st = load_state()
        nm = (st.get("new_mails") or {}).get(str(draft_id))
        if nm is not None:
            nm["sent"], nm["sent_time"] = True, now().isoformat()
            save_state(st)
        mid, gs = (st.get("draft_index") or {}).get(str(draft_id)), []
        rec = st["messages"].get(mid or "")
        if not rec:
            return None
        for a in rec.get("actions", []):
            if str(a.get("draft_id")) == str(draft_id):
                a["state"] = "sent"
                a["sent_time"] = now().isoformat()
                a["via"] = via
                gs = a.get("groups") or []
        save_state(st)
        if rec.get("split_learn"):
            from . import forward
            forward.approve(mid, gs)
        return mid


def drafts_left(mid):
    """这封邮件还有几份写好没发的草稿。"""
    rec = load_state()["messages"].get(str(mid or "")) or {}
    return sum(1 for a in rec.get("actions", []) if a.get("draft_id") and a.get("state") not in ("sent", *DROPPED))


def msg_status(rec):
    """把处理记录汇总成界面上的状态标签。"""
    out = {}
    for a in rec.get("actions", []):
        if a.get("state") in DROPPED:
            continue
        lab = ACTION_LABEL.get(a.get("type"), "已处理")
        cur = out.setdefault(lab, {"label": lab, "sent": False, "draft": False, "groups": [], "time": ""})
        cur["sent"] |= a.get("state") == "sent"
        cur["draft"] |= a.get("state") == "draft"
        cur["groups"] += [p for p in a.get("groups", []) if p not in cur["groups"]]
        cur["time"] = max(cur["time"], a.get("sent_time") or a.get("time") or "")
    if rec.get("ol_replied") and "已回复" not in out and "已回复全部" not in out:
        out["已回复"] = {"label": "已回复", "sent": True, "draft": False, "groups": [], "time": "", "outlook": True}
    if rec.get("ol_forwarded") and "已转发" not in out and "已分发" not in out:
        out["已转发"] = {"label": "已转发", "sent": True, "draft": False, "groups": [], "time": "", "outlook": True}
    return list(out.values())


def fix_asof_deadlines():
    """以前把「数据截止 12 月 15 日」误当成期限的待办：去掉错误的期限（只做一次）。"""
    from .dates import asof_dates
    with _lock:
        st = load_state()
        if st.get("asof_fixed"):
            return
        for td in st["todos"].values():
            if td.get("manual") or td["status"] == "done" or not td.get("deadline") or not td.get("first_time"):
                continue
            ref = dt.datetime.fromisoformat(td["first_time"][:19])
            if dt.datetime.fromisoformat(td["deadline"][:19]).date() in asof_dates(td.get("deadline_text"), ref):
                td["deadline"], td["deadline_text"] = None, ""
                td.setdefault("log", []).append({"time": now().isoformat(timespec="seconds"), "text": "去掉了误判的截止时间（原文说的是数据统计日期）"})
        st["asof_fixed"] = True
        save_state(st)


def fix_midnight_deadlines():
    """以前 AI 只给了日期、没给钟点的，截止时间存成了当天 0 点，当天一早就算逾期：改成原文说的钟点，没说就 18:00（只做一次）。"""
    from . import manual
    from .dates import ai_time
    moved = []
    with _lock:
        st = load_state()
        if st.get("midnight_fixed"):
            return
        for td in st["todos"].values():
            if td.get("manual") or td.get("deadline_mine") or td["status"] == "done" or not str(td.get("deadline") or "")[10:].startswith("T00:00"):
                continue
            new = ai_time(td["deadline"], td.get("deadline_text")).isoformat()
            if new != td["deadline"]:
                td["deadline"] = new
                td.setdefault("log", []).append({"time": now().isoformat(timespec="seconds"), "text": f"原文没说几点，截止时间改成当天 {new[11:16]}"})
                if td.get("event_id"):
                    moved.append(dict(td))
        st["midnight_fixed"] = True
        save_state(st)
    cfg = load_config()
    for td in moved:                                       # 写进日历的那条跟着挪
        try:
            manual._calendar_follow(td, cfg, True)
        except Exception as e:
            log(f"日历事项没有跟着改时间：{e}")


def migrate_actions():
    """把以前生成过的转达草稿补进处理记录（只做一次）。"""
    with _lock:
        st = load_state()
        if st.get("actions_migrated"):
            return 0
        n = 0
        for d in st.get("drafts", []):
            rec = st["messages"].get(str(d.get("msg_id")))
            if not rec:
                continue
            known = {str(a.get("draft_id")) for a in rec.get("actions", [])}
            for x in (d.get("result") or {}).get("drafts", []):
                if str(x.get("draft_id")) in known or not x.get("draft_id"):
                    continue
                rec.setdefault("actions", []).append({"type": "forward" if x.get("mode") == "whole" else "relay",
                                                      "to": x.get("to", []), "cc": [], "draft_id": str(x["draft_id"]),
                                                      "groups": [x.get("group")] if x.get("group") else [],
                                                      "subject": "", "time": d.get("created", now().isoformat()), "state": "draft"})
                st.setdefault("draft_index", {})[str(x["draft_id"])] = str(d["msg_id"])
                known.add(str(x["draft_id"]))
                n += 1
        st["actions_migrated"] = True
        save_state(st)
    return n


def sync_status(sent_msgs=None, days=7, out_flags=None, whole=True):
    """同步处理状态：Outlook 的已回复/已转发标记 + 旗标 + 系统草稿是否已从草稿箱发出。
    旗标和已回复/已转发一次查回来（message_states）；out_flags 传入 dict 时，把 {id: (已回复, 已转发)} 交给调用方。
    whole：已发送有没有读全。没读全的话，找不到就不能说草稿是删掉的。"""
    cfg = load_config()
    try:
        from . import dropped
        dropped.sweep()                                    # 「不发了」当时没删成的，接着删
    except Exception as e:
        log(f"删除不发的草稿失败：{e}")
    st = load_state()
    cut = (now() - dt.timedelta(days=days)).isoformat()
    open_ids = {m for t in st["todos"].values() if t["status"] != "done" for m in t["msg_ids"]}
    ids = [mid for mid, r in st["messages"].items() if r["time"] >= cut or mid in open_ids]
    states = {}
    try:
        sync_flags(days, ids, states)
    except Exception as e:
        log(f"同步 Outlook 旗标失败：{e}")
    flags = {mid: (x["replied"], x["forwarded"]) for mid, x in states.items()}
    if not flags:                                  # 上面没查到（Outlook 出错等），退回只查回复标记
        for i in range(0, len(ids), 80):
            try:
                flags.update(mail.message_flags(ids[i:i + 80]))
            except Exception as e:
                log(f"同步回复标记失败：{e}")
    if out_flags is not None:
        out_flags.update(flags)
    st = load_state()
    pending = [(mid, a) for mid, r in st["messages"].items() for a in r.get("actions", [])
               if a.get("state") in ("draft", "off") and a.get("draft_id") and not a.get("erased")]          # 不发了的也看：可能又在邮箱里发出去了
    new_pending = [d for d, v in (st.get("new_mails") or {}).items() if not v.get("sent") and not v.get("off") and not v.get("gone")]
    recent = (now() - dt.timedelta(days=1)).isoformat()    # 草稿没了、当时也没在已发送里找到的：过一天之内再看看，刚发出的信有时晚一步才出现
    late = {str(a["draft_id"]) for r in st["messages"].values() for a in r.get("actions", []) if a.get("state") == "gone" and (a.get("gone_time") or "") > recent}
    late |= {d for d, v in (st.get("new_mails") or {}).items() if (v.get("gone") or "") > recent}
    gone = {}
    if pending or new_pending:
        try:
            gone = mail.drafts_exist([a["draft_id"] for _, a in pending] + new_pending)
        except Exception as e:
            log(f"检查草稿状态失败：{e}")
    if sent_msgs is None and not late and all(gone.get(str(d), True) for d in [a["draft_id"] for _, a in pending] + new_pending):
        sent_msgs = []                                     # 都还在草稿箱里，不用去翻已发送
    if sent_msgs is None:
        try:
            sent_msgs = []
            for one in accounts.loop(cfg, "读取已发送邮件"):
                with one as b:
                    accounts.skip_closed(b)
                    sent_msgs += mail.fetch_sent(b["sent_folder_id"], days + 1)
                whole = whole and not one.err
        except Exception:
            sent_msgs, whole = [], False
    changed = 0
    with _lock:
        st = load_state()
        for mid, (r, f) in flags.items():
            rec = st["messages"].get(mid)
            if rec and (rec.get("ol_replied"), rec.get("ol_forwarded")) != (r, f):
                rec["ol_replied"], rec["ol_forwarded"] = r, f
                changed += 1
        seen = []                                         # 你在 Outlook 里自己发出去的：这次的拆法算认可了
        out = {str(a["draft_id"]) for _, a in pending if not gone.get(str(a["draft_id"]), True)} | late
        for mid, rec in st["messages"].items() if out else ():
            for a in rec.get("actions", []):
                if str(a.get("draft_id")) not in out or a.get("state") not in ("draft", "off", "gone"):
                    continue
                subj = re.sub(r"\s", "", clean_subject(a.get("subject") or rec["subject"]))
                hit = [m for m in sent_msgs if m["time"] >= a["time"][:19]
                       and subj[:12] in re.sub(r"\s", "", clean_subject(m["subject"]))
                       and (not a.get("to") or set(a["to"]) & set(m["to"]))]
                if hit and any(x is not a and x.get("state") == "sent" and x.get("type") == a.get("type") and x.get("groups") == a.get("groups") and set(x.get("to") or []) == set(a.get("to") or []) for x in rec["actions"]):
                    hit = []                                       # 找到的是后来重新写、已经发出的那一封
                if not hit and (a["state"] == "gone" or not whole):
                    continue
                if not hit and a["state"] == "off":                # 不发了的，你自己在邮箱里先删了
                    a["erased"] = now().isoformat()
                    changed += 1
                    continue
                a["state"] = "sent" if hit else "gone"
                a["via"] = "outlook"
                a.pop("gone_time", None)
                if not hit:
                    a["gone_time"] = now().isoformat()
                if hit:
                    a["sent_time"] = hit[0]["time"]
                    if rec.get("split_learn"):
                        seen.append((mid, a.get("groups") or []))
                changed += 1
        for d, nm in (st.get("new_mails") or {}).items():          # 「写邮件」存的草稿没了：在已发送里找得到才算发出了，否则是删掉了
            if nm.get("sent") or nm.get("off") or not (d in late or d in new_pending and not gone.get(d, True)):
                continue
            to, core = {x.lower() for x in nm.get("to") or []}, re.sub(r"\s", "", clean_subject(nm.get("subject") or ""))
            hit = next((m for m in sent_msgs if m["time"] >= (nm.get("time") or "")[:19] and to & {x.lower() for x in m["to"]}
                        and (to == {x.lower() for x in m["to"]} or core[:12] in re.sub(r"\s", "", clean_subject(m["subject"])))), None)
            if not hit and (nm.get("gone") or not whole):
                continue
            nm.pop("gone", None)
            nm.update({"sent": True, "sent_time": hit["time"]} if hit else {"gone": now().isoformat()})
            from . import regular
            regular.dropped(st, d, not hit)
            changed += 1
        if changed:
            save_state(st)
        if seen:
            from . import forward
            for mid, gs in seen:
                forward.approve(mid, gs)
    return changed


# ---------------- 未完成的编辑（转达 / 回复窗口里的修改，关掉再打开能恢复） ----------------
def get_edit(key):
    with _lock:
        return (load_state().get("edits") or {}).get(key)


def put_edit(key, data):
    if data is not None and not isinstance(data, dict):
        raise ValueError("草稿内容不对，没有保存")
    kind, _, mid = str(key).partition(":")
    if kind in ("cmp", "fwd") and isinstance(data, dict) and data.get("mid") and str(data["mid"]) != mid:
        raise ValueError("这份草稿属于另一封邮件，没有保存")      # 最后一道关：页面万一弄混了，也存不进来
    with _lock:
        st = load_state()
        ed = st.setdefault("edits", {})
        if data is None:
            ed.pop(key, None)
        else:
            ed[key] = {"time": now().isoformat(), "data": data}
        # 只保留最近 30 天
        cut = (now() - dt.timedelta(days=30)).isoformat()
        for k in [k for k, v in ed.items() if v.get("time", "") < cut]:
            del ed[k]
        save_state(st)


# ---------------- 晨报 ----------------
def _attempt_key(kind, now_=None):
    n = now_ or dt.datetime.now()
    return f"{kind}:{n.date().isoformat()}"


def mark_attempt(kind):
    with _lock:
        st = load_state()
        at = st.setdefault("auto_attempts", {})
        at[_attempt_key(kind)] = now().isoformat()
        for k in sorted(at)[:-20]:
            del at[k]
        save_state(st)


def _recently_tried(st, kind, n, hours=2):
    t = (st.get("auto_attempts") or {}).get(_attempt_key(kind, n))
    try:
        return bool(t) and (n - dt.datetime.fromisoformat(t)).total_seconds() < hours * 3600
    except ValueError:
        return False


def briefing_due(cfg, st, now_=None):
    """每日总结到点了吗：开着、今天在设定的星期里、过了设定时间（提前 5 分钟内也算）、今天还没生成过、不晚于 23 点。"""
    sch = cfg.get("schedule") or {}
    if sch.get("briefing_enabled") is False:
        return False
    n = now_ or dt.datetime.now()
    days = sch.get("briefing_days")
    if days is not None and n.weekday() not in [int(x) for x in days]:
        return False
    try:
        h, m = [int(x) for x in str(sch.get("briefing_time") or "09:00").split(":")[:2]]
    except ValueError:
        h, m = 9, 0
    at = n.replace(hour=h, minute=m, second=0, microsecond=0)
    return at - dt.timedelta(minutes=5) <= n <= n.replace(hour=23, minute=0) and \
        n.date().isoformat() not in (st.get("briefings") or {}) and not _recently_tried(st, "brief", n)


def weekly_due(cfg, st, now_=None):
    w = cfg.get("weekly_summary") or {}
    if not w.get("enabled", True):
        return False
    n = now_ or dt.datetime.now()
    if n.weekday() != int(w.get("weekday", 4)):
        return False
    try:
        h, m = [int(x) for x in str(w.get("time", "14:00")).split(":")[:2]]
    except ValueError:
        h, m = 14, 0
    if n < n.replace(hour=h, minute=m, second=0) - dt.timedelta(minutes=5):
        return False
    start = (n - dt.timedelta(days=6)).date().isoformat()
    return ("W-" + start) not in (st.get("summaries") or {}) and not _recently_tried(st, "week", n)


def make_briefing(force=False, open_web=None):
    """每日总结（原晨报）：AI 写内容，存一封草稿，并打开看板的「每日总结」页。"""
    from . import summary
    cfg = load_config()
    today = now().date().isoformat()
    with _lock:
        st = load_state()
        if not force and today in st.get("briefings", {}):
            return {"skipped": "今天已生成过每日总结"}
    from . import mailer
    send = mailer.ready(cfg)
    rec = summary.generate(save_draft=cfg.get("briefing_draft_email", True) and not send, send_mail=send)
    if open_web if open_web is not None else cfg.get("briefing_open_web", True):
        osutil.open_path(f"http://127.0.0.1:{cfg.get('web_port', 8765)}/#summary")
    return {"draft_id": rec.get("draft_id"), "model": rec.get("model"), "error": rec.get("error")}
