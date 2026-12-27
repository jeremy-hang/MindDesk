"""与 Mac 旧版 Outlook 通信（通过 AppleScript / osascript）。

【安全红线】本模块只允许：读取邮件、保存附件、写草稿改草稿、创建日历事项、设置分类。
任何包含 send / delete 等指令的 AppleScript 在执行前都会被拦截，不可关闭。
例外一：send_to_self()，收件人锁死为你自己，发前核对实际收件人。
例外二：send_confirmed_draft()：只发送一封指定的草稿，且只能由 compose.send_confirm() 在你于界面上
二次确认（一次性确认码）之后调用；设置里没打开「允许发送邮件」时它也会拒绝。AI 和自动任务没有调用它的途径。
例外三：_on_draft()：删一封草稿（进「已删除邮件」，能找回）、换草稿里的附件和收件人。脚本开头固定先核对：没发出、确实在草稿箱里；
收到的、已发送的邮件走不了这条路。
"""
import datetime as dt
import os
import re
import subprocess
import time
import unicodedata

from .osutil import notify  # noqa: F401  统一接口的一部分（见 mail.py）

FS = "\x1f"  # 字段分隔
RS = "\x1e"  # 记录分隔
LS = "\x1d"  # 列表分隔

# ---------------- 安全红线 ----------------
_FORBIDDEN = re.compile(r"\b(send|delete|permanently|move|redirect|reply|forward)\b", re.I)


class Later(RuntimeError):
    """不着急的后台读取：你回来用电脑了，先停下，等你离开再接着做。不是出错。"""


class SafetyViolation(Exception):
    pass


class NotInPlace(RuntimeError):
    """这封草稿没能在原处改成：由上层照着另写一封，再把原来的删掉。"""


def _strip_literals(script: str) -> str:
    """去掉字符串字面量和注释，只留下真正的指令部分用于安全检查。"""
    s = re.sub(r'"(?:\\.|[^"\\])*"', '""', script)
    s = re.sub(r"--[^\n]*", "", s)
    return s


def _safety_check(script: str):
    code = _strip_literals(script)
    # 允许读取属性 "replied to" / "forwarded" / "send read receipt"
    code = re.sub(r"\b(replied to|replied to all|forwarded|send read receipt)\s+of\b", "", code, flags=re.I)
    hit = _FORBIDDEN.search(code)
    if hit:
        raise SafetyViolation(f"安全红线拦截：检测到禁止的 Outlook 指令「{hit.group(0)}」，本工具只允许写草稿，不允许发送/删除/移动邮件。")


def _osa(script: str, timeout: int = 600) -> str:
    _safety_check(script)
    return _exec(script, timeout)


def _exec(script, timeout):
    """只由 _osa 和 _on_draft 调用，两边都先过了安全检查。"""
    p = subprocess.run(["osascript", "-"], input=script, capture_output=True,
                       text=True, timeout=timeout)
    if p.returncode != 0:
        err = p.stderr.strip()
        if "-1728" in err and "account" in err:
            if _new_outlook():
                raise RuntimeError(NEW_OUTLOOK_MSG)
            raise RuntimeError("Outlook 里找不到配置的邮箱账号：Outlook 可能还没登录完，或者账号改了。等 Outlook 收完邮件再同步；还不行就到「设置」里核对邮箱地址")
        raise RuntimeError("AppleScript 出错: " + err)
    return p.stdout.rstrip("\n")


NEW_OUTLOOK_MSG = ("Outlook 被切换成了「新版 Outlook」，它不支持本工具读取邮件。"
                   "请在 Outlook 顶部菜单点「Outlook」，取消勾选「新版 Outlook」，切回旧版后再点同步")


def _new_outlook():
    """新版 Outlook 不支持 AppleScript 读账号和邮件（Outlook 更新后有时会自动切过去）。"""
    try:
        r = subprocess.run(["defaults", "read", "com.microsoft.Outlook", "IsRunningNewOutlook"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "1"
    except Exception:
        return False


def _q(s) -> str:
    """转义为 AppleScript 字符串字面量。"""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


_HELPERS = '''
on isoDate(d)
  set y to year of d as integer
  set mo to month of d as integer
  set dd to day of d as integer
  set s to time of d
  return (y as string) & "-" & my pad(mo) & "-" & my pad(dd) & "T" & my pad(s div 3600) & ":" & my pad((s mod 3600) div 60) & ":" & my pad(s mod 60)
end isoDate
on pad(n)
  if n < 10 then return "0" & n
  return n as string
end pad
on joinList(lst, sep)
  set AppleScript's text item delimiters to sep
  set r to lst as string
  set AppleScript's text item delimiters to ""
  return r
end joinList
'''


_CTL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _ctl(s):
    return _CTL.sub("", s or "")


# Mac 版 Outlook 把网页转成纯文字时，会把一些标签的样式当成字留在里面：<color: rgb(5, 99, 193); margin-top: 0px;>
_CSS = re.compile(r"<(?:\s*(?:color|background(?:-color)?|(?:margin|padding|font|line|text|border|letter|word|white|mso)(?:-[a-z-]+)?)\s*:[^<>;\n]*;?)+\s*>", re.I)


def plain(s):
    """Outlook 给的纯文字正文：去掉控制字符和混进来的样式代码。"""
    return _CSS.sub("", _ctl(s))


def _parse(raw):
    msgs = []
    if not raw.strip():
        return msgs
    clean = lambda x: "" if x == "missing value" else x
    head = re.compile(r"^\s*\d+$")                       # 每条记录以数字邮件 id 开头
    for rec in raw.split(RS):
        parts = rec.split(FS)
        if len(parts) < 11 or not head.match(parts[0]) or not re.match(r"\d{4}-\d\d-\d\dT", parts[1]):
            # 正文里碰巧带了分隔用的控制字符，把一封邮件切成了两段：这一段是上一封正文的后半截，接回去
            if msgs and rec:
                msgs[-1]["body"] += "\n" + clean(rec).replace(FS, " ").replace("\r", "\n")
            continue
        mid, t, subj, sname, saddr, to, cc, atts, flags, conv = parts[:10]
        body = FS.join(parts[10:])
        fl = flags.split(",")
        if fl[3:] == ["bad"]:                            # 这一封读不出来：标题和时间先收下，写明原因，不能悄悄漏掉
            msgs.append(_unread(mid.strip(), t, _ctl(clean(subj)), body))
            continue
        msgs.append({
            "id": mid.strip(),
            "time": t,
            "subject": _ctl(clean(subj)),
            "sender_name": _ctl(clean(sname)),
            "sender": clean(saddr).lower(),
            "to": [x.lower() for x in to.split(LS) if x and x != "missing value"],
            "cc": [x.lower() for x in cc.split(LS) if x and x != "missing value"],
            "attachments": [x for x in atts.split(LS) if x and x != "missing value"],
            "is_read": fl[0] == "true",
            "replied": len(fl) > 1 and fl[1] == "true",
            "forwarded": len(fl) > 2 and fl[2] == "true",
            "conversation": conv,
            "body": plain(clean(body).replace("\r", "\n").replace(FS, " ")),
        })
    return msgs


def _unread(mid, t, subj, why):
    why = _ctl(why).strip()[:200] or "Outlook 没有说明原因"
    return {"id": mid, "time": t, "subject": subj or "（标题读不到）", "sender_name": "", "sender": "", "to": [], "cc": [], "attachments": [], "is_read": True,
            "replied": False, "forwarded": False, "conversation": "", "unreadable": why,
            "body": f"（Outlook 读不出这封邮件，正文和附件看不到。请在 Outlook 里打开查看；以后能读到了，这里会自动补上。原因：{why.rstrip('。. ')}）"}


def folder_count(folder_expr: str) -> int:
    return int(_osa(f'tell application "Microsoft Outlook" to return count of messages of ({folder_expr})', timeout=120))


_RANGE_TMPL = '''
set FS to (character id 31)
set RS to (character id 30)
set LS to (character id 29)
tell application "Microsoft Outlook"
  set fld to __FOLDER__
  set vId to id of __RNG__
  set vTime to time received of __RNG__
  set vSubj to subject of __RNG__
  set vSnd to sender of __RNG__
  set vRead to is read of __RNG__
  set vRep to replied to of __RNG__
  set vFw to forwarded of __RNG__
  set vConv to conversation id of __RNG__
  set vTo to email address of every to recipient of __RNG__
  set vCc to email address of every cc recipient of __RNG__
  set vAtt to name of every attachment of __RNG__
  __BODYGET__
end tell
using terms from application "Microsoft Outlook"
set out to {}
repeat with i from 1 to count of vId
  try
    set sName to ""
    set sAddr to ""
    try
      set sa to item i of vSnd
      try
        set sName to name of sa
      end try
      try
        set sAddr to address of sa
      end try
    end try
    set toL to {}
    try
      repeat with x in (item i of vTo)
        try
          set end of toL to (address of x)
        end try
      end repeat
    end try
    set ccL to {}
    try
      repeat with x in (item i of vCc)
        try
          set end of ccL to (address of x)
        end try
      end repeat
    end try
    set attL to {}
    try
      repeat with x in (item i of vAtt)
        set end of attL to (x as string)
      end repeat
    end try
    set bodyTxt to ""
    __BODYITEM__
    set flags to ((item i of vRead) as string) & "," & ((item i of vRep) as string) & "," & ((item i of vFw) as string)
    set subj to ""
    try
      set subj to (item i of vSubj) as string
    end try
    set rec to {(item i of vId) as string, my isoDate(item i of vTime), subj, sName, sAddr, my joinList(toL, LS), my joinList(ccL, LS), my joinList(attL, LS), flags, ((item i of vConv) as string), bodyTxt}
    set end of out to my joinList(rec, FS)
  on error errMsg
    set t0 to my isoDate(current date)
    try
      set t0 to my isoDate(item i of vTime)
    end try
    set s0 to ""
    try
      set s0 to (item i of vSubj) as string
    end try
    set end of out to my joinList({(item i of vId) as string, t0, s0, "", "", "", "", "", "false,false,false,bad", "", errMsg}, FS)
  end try
end repeat
return my joinList(out, RS)
end using terms from
'''

_BODY_ITEM = '''try
      set bodyTxt to item i of vBody
      if bodyTxt is missing value then set bodyTxt to ""
      if (length of bodyTxt) > __MAX__ then set bodyTxt to text 1 thru __MAX__ of bodyTxt
    end try'''


def _fetch_range(folder_expr: str, i1: int, i2: int, max_body: int, with_body: bool = True):
    """读一段。整段报错时一分为二再读，把读不出来的那一封单独找出来，不让它拖累同一批的其他邮件。"""
    try:
        return _fetch_part(folder_expr, i1, i2, max_body, with_body)
    except (SafetyViolation, subprocess.TimeoutExpired):
        raise
    except Exception as e:
        ids = recent_ids(folder_expr, i2 - i1 + 1, i1)      # 连编号都取不到，是 Outlook 的问题，照常报错
        if not ids:
            raise
        if i1 == i2:
            return [_unread(ids[0], _time_of(folder_expr, i1), "", str(e))]
        mid = (i1 + i2) // 2
        a, whole = None, e
        try:
            a = _fetch_range(folder_expr, i1, mid, max_body, with_body)
        except Exception:
            raise whole
        got = a + _fetch_range(folder_expr, mid + 1, i2, max_body, with_body)
        if len(got) >= 5 and all(m.get("unreadable") for m in got):      # 一批全读不了：更像 Outlook 出了问题，这次先报错，下次再收
            raise whole
        return got


def _time_of(folder_expr, i):
    try:
        t = _osa(_HELPERS + f'tell application "Microsoft Outlook" to set t to time received of message {int(i)} of ({folder_expr})\nreturn my isoDate(t)').strip()
        return dt.datetime.fromisoformat(t).isoformat(timespec="seconds")
    except Exception:
        return dt.datetime.now().isoformat(timespec="seconds")


def _fetch_part(folder_expr: str, i1: int, i2: int, max_body: int, with_body: bool = True):
    """按序号范围批量读取：每个字段一次取回整批，比逐封读取快 4 倍以上。序号 1 为最新邮件。"""
    rng = f"messages {int(i1)} thru {int(i2)} of fld"
    script = _HELPERS + (_RANGE_TMPL
                         .replace("__FOLDER__", folder_expr)
                         .replace("__RNG__", rng)
                         .replace("__BODYGET__", f"set vBody to plain text content of {rng}" if with_body else "set vBody to {}")
                         .replace("__BODYITEM__", _BODY_ITEM.replace("__MAX__", str(int(max_body))) if with_body else ""))
    return _parse(_osa(script))


def iter_folder(folder_expr: str, days: float, max_body: int = 3000, with_body: bool = True, batch: int = 50):
    """从最新邮件开始一批批往前读，直到超出 days 天。每批 yield 一个列表。"""
    cutoff = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    total = folder_count(folder_expr)
    i = 1
    while i <= total:
        j = min(i + batch - 1, total)
        msgs = _fetch_range(folder_expr, i, j, max_body, with_body)
        inside = [m for m in msgs if m["time"] > cutoff]
        if inside:
            yield inside
        # 文件夹按时间倒序：这一批里已经出现超出范围的邮件，就不用再往前读
        if not msgs or min(m["time"] for m in msgs) <= cutoff:
            break
        i = j + 1


def recent_ids(folder_expr: str, n: int, start: int = 1):
    """从第 start 封起最新 n 封邮件的编号。只取编号，几百封也只要零点几秒。"""
    raw = _osa(f'''tell application "Microsoft Outlook"
set f to {folder_expr}
set z to count of messages of f
if z > {int(start + n - 1)} then set z to {int(start + n - 1)}
if z < {int(start)} then return ""
set v to id of messages {int(start)} thru z of f
end tell
set AppleScript's text item delimiters to ","
return v as string''', timeout=120)
    return [x.strip() for x in raw.split(",") if x.strip().isdigit()]


def glance(folder_expr: str):
    """看一眼收件箱：一共几封、最上面 20 封是谁。和上次一样就是没来新的，不用每分钟都把一周的编号取一遍，占着 Outlook。
    半路补下载回来的老邮件，总数会变；刚好同时又删了一封的，半小时一次的同步会收到。"""
    return _osa(f'''tell application "Microsoft Outlook"
set f to {folder_expr}
set z to count of messages of f
if z < 1 then return "0"
set j to z
if j > 20 then set j to 20
set v to id of messages 1 thru j of f
end tell
set AppleScript's text item delimiters to ","
return (z as string) & ":" & (v as string)''', timeout=120)


_front = {"at": 0.0, "on": False}


def _in_front():
    """Outlook 是不是在最前面。看不出来就当不是。"""
    ask = lambda *a: subprocess.run(["lsappinfo", *a], capture_output=True, text=True, timeout=5).stdout
    try:
        return '"com.microsoft.outlook"' in ask("info", "-only", "bundleid", ask("front").strip()).lower()
    except (OSError, subprocess.SubprocessError):
        return False


def in_use():
    """你正在用 Outlook：它在最前面，而且最近 20 秒动过键盘鼠标。核对状态要占住 Outlook 几秒，先等等。"""
    from . import osutil
    if time.time() - _front["at"] > 1:
        _front.update(at=time.time(), on=osutil.idle_seconds() < 20 and _in_front())
    return _front["on"]


_OLD = {}                        # {文件夹: {编号: 时间}}：读到过、但比要的范围还早的。记住它们，不然边界上那一批每次都要重读


def iter_new(folder_expr: str, known: dict, days: float, max_body: int = 3000, with_body: bool = True, batch: int = 50):
    """最近 days 天里还没记录过的邮件，一批批给。known：{已有的邮件编号: 时间}。

    按编号比对，不看邮件时间：Outlook 断线后会把几小时前的邮件成批补下载回来，只看「上次扫描之后的邮件」会漏掉它们。"""
    cutoff, pos, step = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds"), 1, 200
    old = _OLD.setdefault(folder_expr, {})
    known = {**{i: t for i, t in old.items() if t <= cutoff}, **known}
    while True:
        ids = recent_ids(folder_expr, step, pos)
        for k in range(0, len(ids), batch):
            part = ids[k:k + batch]
            miss = [n for n, i in enumerate(part) if i not in known]
            if miss:
                msgs = _fetch_range(folder_expr, pos + k + miss[0], pos + k + miss[-1], max_body, with_body)
                fresh = [m for m in msgs if m["id"] not in known and m["time"] > cutoff]
                if fresh:
                    yield fresh
                late = {m["id"]: m["time"] for m in msgs if m["time"] <= cutoff}
                if late:
                    if len(old) > 2000:
                        old.clear()
                    old.update(late)
                    return
            elif min(known[i] for i in part) <= cutoff:
                return
        if len(ids) < step:
            return
        pos += step


def owns(account, i):
    """Mac 的 Outlook 里所有账号共用一套编号，都比较小（其他邮箱的从 100 亿开始）。"""
    return i < 10 ** 10


def inbox_expr(account: str) -> str:
    return f"inbox of (exchange account {_q(account)})"


def fetch_sent(sent_folder_id: int, days: float):
    """读取已发送邮件（只要主题/收件人，不要正文），用于判断待办是否已处理。"""
    return [m for b in iter_folder(f"mail folder id {int(sent_folder_id)}", days, 0, with_body=False, batch=100)
            for m in b]


_DRAFTS_TMPL = '''
set FS to (character id 31)
set RS to (character id 30)
set LS to (character id 29)
tell application "Microsoft Outlook"
  set fl to {}
  try
    set end of fl to drafts of (exchange account __ACC__)
  end try
  set out to {}
  set seen to {}
  repeat with f in fl
    try
      if seen does not contain (id of f) then
        set end of seen to (id of f)
        repeat with m in (messages 1 thru (count of messages of f) of f)
          try
            set toL to {}
            set vTo to email address of every to recipient of m
            repeat with x in vTo
              try
                set end of toL to (address of x)
              end try
            end repeat
            set ccL to {}
            set vCc to email address of every cc recipient of m
            repeat with x in vCc
              try
                set end of ccL to (address of x)
              end try
            end repeat
            set attL to {}
            repeat with x in (attachments of m)
              try
                set end of attL to (name of x)
              end try
            end repeat
            set subj to ""
            try
              set subj to (subject of m) as string
            end try
            if subj is "missing value" then set subj to ""
            set rec to {(id of m) as string, my isoDate(modification date of m), subj, my joinList(toL, LS), my joinList(ccL, LS), my joinList(attL, LS)}
            set end of out to my joinList(rec, FS)
          end try
        end repeat
      end if
    end try
  end repeat
end tell
return my joinList(out, RS)
'''


def list_drafts(account: str, limit: int = 200):
    """读取这个账号的草稿箱（只读），和 Outlook 里看到的一致；「在我的电脑上」的本地草稿不算。按最后修改时间倒序。"""
    raw = _osa(_HELPERS + _DRAFTS_TMPL.replace("__ACC__", _q(account)), timeout=180)
    out = []
    for rec in raw.split(RS) if raw.strip() else []:
        p = rec.split(FS)
        if len(p) < 6 or not p[0].strip().isdigit():
            continue
        sp = lambda s: [x.lower() for x in s.split(LS) if x and x != "missing value"]
        out.append({"id": p[0].strip(), "time": p[1], "subject": _ctl(p[2]), "to": sp(p[3]), "cc": sp(p[4]),
                    "attachments": [x for x in p[5].split(LS) if x and x != "missing value"]})
    out.sort(key=lambda m: m["time"], reverse=True)
    return out[:limit]


DELETED_FOLDERS = ("已删除邮件", "Deleted Items", "垃圾邮件", "Junk Email")


STATES_AT_ONCE = 2000            # 一次可以交给 message_states 多少封（里面自己分批）


def _inbox_states(want):
    """收件箱里最近的这些邮件，一次把编号、已回复、已转发、旗标成批取回来：几百封不到一秒，逐封问要好几秒，还占着 Outlook。
    取的过程中来了新邮件，前后就对不齐了：编号前后各取一次，不一样就不用这次的结果。"""
    from . import accounts
    box = inbox_expr(accounts.conf()["account"])
    n = min(folder_count(box), max(200, len(want) * 2))
    if n < 2:
        return {}
    r = f"messages 1 thru {n} of b"
    out = _osa(f'''tell application "Microsoft Outlook"
  set b to {box}
  set fn to name of b
  set a1 to id of {r}
  set a2 to replied to of {r}
  set a3 to forwarded of {r}
  set a4 to todo flag of {r}
  set a5 to id of {r}
end tell
set AppleScript's text item delimiters to ","
return fn & linefeed & (a1 as string) & linefeed & (a2 as string) & linefeed & (a3 as string) & linefeed & (a4 as string) & linefeed & (a5 as string)''', timeout=120).splitlines()
    if len(out) != 6 or out[1] != out[5]:
        return {}
    cols = [[x.strip() for x in ln.split(",")] for ln in out[1:5]]
    if len({len(c) for c in cols}) != 1:
        return {}
    fn = out[0].strip()
    return {i: {"replied": p == "true", "forwarded": f == "true", "flag": g, "folder": fn, "deleted": False} for i, p, f, g in zip(*cols) if i in want}


def message_states(msg_ids):
    """批量查询原邮件的状态：{id: {replied, forwarded, flag, folder, deleted}}。
    flag：not flagged / not completed（插了旗未完成）/ completed。找不到的 id 不在结果里。
    先从收件箱成批取，不在收件箱里的（挪走了、删掉了、更早的）再逐封问。"""
    ids, res = [str(int(i)) for i in msg_ids], {}
    if len(ids) > 12:
        try:
            res = _inbox_states(set(ids))
        except SafetyViolation:
            raise
        except Exception:                                  # 成批取不了：照旧逐封问
            res = {}
    rest = [i for i in ids if i not in res]
    for i in range(0, len(rest), 80):
        res.update(_states_one_by_one(rest[i:i + 80]))
    return res


def _states_one_by_one(msg_ids):
    ids = ", ".join(str(int(i)) for i in msg_ids)
    script = f'''
tell application "Microsoft Outlook"
  set out to ""
  repeat with i in {{{ids}}}
    try
      set m to message id i
      set fn to ""
      try
        set fn to name of folder of m
      end try
      set out to out & i & tab & ((replied to of m) as string) & tab & ((forwarded of m) as string) & tab & ((todo flag of m) as string) & tab & fn & linefeed
    end try
  end repeat
  return out
end tell
'''
    res = {}
    for line in _osa(script).splitlines():
        p = line.split("\t")
        if len(p) >= 5:
            res[p[0].strip()] = {"replied": p[1] == "true", "forwarded": p[2] == "true", "flag": p[3].strip(),
                                 "folder": p[4].strip(), "deleted": p[4].strip() in DELETED_FOLDERS}
    return res


def set_flag(msg_id, state):
    """设置 Outlook 旗标：not flagged / not completed / completed（只改旗标，不动邮件本身）。"""
    if state not in ("not flagged", "not completed", "completed"):
        raise ValueError("旗标状态不对")
    _osa(f'''tell application "Microsoft Outlook"
  set todo flag of (message id {int(msg_id)}) to {state}
end tell''', timeout=60)


def message_flags(msg_ids):
    """批量查询原邮件是否已回复/已转发。返回 {id: (replied, forwarded)}。"""
    if not msg_ids:
        return {}
    ids = ", ".join(str(int(i)) for i in msg_ids)
    script = f'''
tell application "Microsoft Outlook"
  set out to ""
  repeat with i in {{{ids}}}
    try
      set m to message id i
      set out to out & i & "," & ((replied to of m) as string) & "," & ((forwarded of m) as string) & linefeed
    end try
  end repeat
  return out
end tell
'''
    res = {}
    for line in _osa(script).splitlines():
        p = line.split(",")
        if len(p) == 3:
            res[p[0].strip()] = (p[1] == "true", p[2] == "true")
    return res


def save_attachments(msg_id: str, dest_dir: str):
    """把某封邮件的所有附件保存到 dest_dir，返回文件路径列表。

    附件名来自外部发件人：先把 / 和 : 换成 _、去掉开头的点，再确认保存位置确实在 dest_dir 里面，
    防止名字里带「../」把文件写到别处。"""
    os.makedirs(dest_dir, exist_ok=True)
    script = f'''
on safeName(n)
  set AppleScript's text item delimiters to "/"
  set parts to text items of n
  set AppleScript's text item delimiters to "_"
  set n to parts as string
  set AppleScript's text item delimiters to ":"
  set parts to text items of n
  set AppleScript's text item delimiters to "_"
  set n to parts as string
  set AppleScript's text item delimiters to ""
  repeat while n starts with "."
    set n to text 2 thru -1 of n
  end repeat
  if n is "" then set n to "附件"
  return n
end safeName
tell application "Microsoft Outlook"
  set m to message id {int(msg_id)}
  set out to ""
  repeat with att in (attachments of m)
    try
      set p to {_q(dest_dir.rstrip("/") + "/")} & my safeName((name of att) as string)
      save att in (POSIX file p)
      set out to out & p & linefeed
    end try
  end repeat
  return out
end tell
'''
    root = os.path.realpath(dest_dir)
    return [l for l in _osa(script).splitlines()
            if l.strip() and os.path.exists(l) and os.path.realpath(l).startswith(root + os.sep)]


def read_body(msg_id: str, max_len: int = 6000) -> str:
    """读取一封邮件的纯文本正文（只读）。"""
    txt = _osa(f'tell application "Microsoft Outlook" to return plain text content of message id {int(msg_id)}', timeout=60)
    return plain(txt.replace("\r", "\n"))[:max_len]


def read_html(msg_id: str) -> str:
    """读取一封邮件的 HTML 正文（只读），用于在界面里按原排版显示（表格等）。"""
    return _osa(f'tell application "Microsoft Outlook" to return content of message id {int(msg_id)}', timeout=60)


def header_people(msg_id: str):
    """收件人、抄送的姓名和地址（只读）：([(姓名, 邮箱)], [(姓名, 邮箱)])。"""
    out = _osa(f'''
on lst(rs, k)
  set out to ""
  repeat with r in rs
    tell application "Microsoft Outlook" to set e to email address of r
    using terms from application "Microsoft Outlook"
      set n to ""
      try
        set n to name of e
      end try
      set out to out & k & "{FS}" & n & "{FS}" & (address of e) & linefeed
    end using terms from
  end repeat
  return out
end lst
tell application "Microsoft Outlook"
  set m to message id {int(msg_id)}
  set a to to recipients of m
  set b to cc recipients of m
end tell
return my lst(a, "T") & my lst(b, "C")
''', timeout=60)
    got = [x.split(FS) for x in out.splitlines() if x.count(FS) == 2]
    return [(n, e) for k, n, e in got if k == "T"], [(n, e) for k, n, e in got if k == "C"]


def inline_images(msg_id: str, cids, dest):
    """正文里的图片存成文件：{cid: 路径}。Outlook 里图片的编号是「文件名@一串字符」，按文件名对上。"""
    files = {os.path.basename(f).lower(): f for f in save_attachments(msg_id, dest)}
    return {c: files[c.split("@")[0].lower()] for c in cids if c.split("@")[0].lower() in files}


def get_recipients(msg_id: str):
    """读取一封邮件的收件人和抄送地址（只读）。"""
    script = f'''
tell application "Microsoft Outlook"
  set m to message id {int(msg_id)}
  set vTo to email address of every to recipient of m
  set vCc to email address of every cc recipient of m
end tell
using terms from application "Microsoft Outlook"
set out to ""
repeat with x in vTo
  set out to out & "T" & (address of x) & linefeed
end repeat
repeat with x in vCc
  set out to out & "C" & (address of x) & linefeed
end repeat
return out
end using terms from
'''
    to, cc = [], []
    for line in _osa(script, timeout=60).splitlines():
        if line[:1] == "T":
            to.append(line[1:].strip().lower())
        elif line[:1] == "C":
            cc.append(line[1:].strip().lower())
    return to, cc


def draft_info(draft_id: str):
    """读取一封草稿的主题、收件人、抄送（只读）。"""
    script = f'''
tell application "Microsoft Outlook"
  set m to outgoing message id {int(draft_id)}
  set s to subject of m
  set vTo to email address of every to recipient of m
  set vCc to email address of every cc recipient of m
end tell
using terms from application "Microsoft Outlook"
set out to "S" & s & linefeed
repeat with x in vTo
  set out to out & "T" & (address of x) & linefeed
end repeat
repeat with x in vCc
  set out to out & "C" & (address of x) & linefeed
end repeat
return out
end using terms from
'''
    info = {"draft_id": str(draft_id), "subject": "", "to": [], "cc": []}
    for line in _osa(script, timeout=60).splitlines():
        k, v = line[:1], line[1:].strip()
        if k == "S":
            info["subject"] = v
        elif k == "T":
            info["to"].append(v.lower())
        elif k == "C":
            info["cc"].append(v.lower())
    return info


def send_confirmed_draft(draft_id: str):
    """发送一封草稿。只能由 compose.send_confirm（你二次确认后）或 compose.send_auto（你单独打开了直接发出的自动化）调用（见模块说明）。"""
    import inspect
    caller = inspect.stack()[1]
    if not (caller.function in ("send_confirm", "send_auto") and caller.filename.endswith("compose.py")):
        raise SafetyViolation("安全红线拦截：发送只能由「你在界面上确认」或「你打开了直接发出的那条自动化」触发")
    script = f'tell application "Microsoft Outlook" to send (outgoing message id {int(draft_id)})'
    try:
        p = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Outlook 太久没有回应，不确定发出去没有。先到「已发送」和「发件箱」里看一下，没有再重发")
    if p.returncode != 0:
        raise RuntimeError("发送失败：" + p.stderr.strip())


def _boxes(var, what):
    """各个账号的「草稿箱」或「已删除邮件」的编号，存进 var。「every account」它不认，要按种类一个个列。"""
    return "\n".join([f"  set {var} to {{}}", "  try", f"    set end of {var} to id of {what}", "  end try"] + [
        x for k in ("exchange", "imap", "pop") for x in ("  try", f"    repeat with a in (every {k} account)", "      try", f"        set end of {var} to id of ({what} of a)", "      end try", "    end repeat", "  end try")])


def drafts_exist(draft_ids):
    """返回 {草稿id: 是否还在草稿箱}。在 Outlook 里删掉的会挪到「已删除邮件」，编号还在，要看它在哪个文件夹。"""
    draft_ids = [str(i).strip() for i in draft_ids if str(i).strip().isdigit()]   # 不是数字的 id 跳过，免得整批查询失败
    if not draft_ids:
        return {}
    ids = ", ".join(str(int(i)) for i in draft_ids)
    script = f'''
tell application "Microsoft Outlook"
  set out to ""
{_boxes("bin", "deleted items")}
  repeat with i in {{{ids}}}
    set vExist to "0"
    try
      set m to outgoing message id i
      set vExist to "1"
      if (was sent of m) or bin contains (id of folder of m) then set vExist to "0"
    end try
    set out to out & i & "," & vExist & linefeed
  end repeat
  return out
end tell
'''
    res = {}
    for line in _osa(script, timeout=120).splitlines():
        p = line.split(",")
        if len(p) == 2:
            res[p[0].strip()] = p[1].strip() == "1"
    return res


def send_to_self(account: str, subject: str, html_body: str):
    """用本机 Outlook 发一封邮件给自己（只用于每日总结 / 测试）。

    收件人只能是 config 里你自己的邮箱：先建好邮件，读回实际收件人核对，确认只有你自己、没有抄送，才发送。
    """
    from . import accounts
    me = (accounts.conf().get("account") or "").strip().lower()
    if not me or account.strip().lower() != me:
        raise SafetyViolation("安全红线拦截：本机发送只能发给你自己")
    script = f'''
tell application "Microsoft Outlook"
  set m to make new outgoing message with properties {{subject:{_q(subject)}, content:{_q(html_body)}, account:(exchange account {_q(me)})}}
  make new to recipient at m with properties {{email address:{{address:{_q(me)}}}}}
  return id of m
end tell
'''
    did = _osa(script, timeout=120)  # 建草稿这一步照常经过安全检查
    info = draft_info(did)
    if info["to"] != [me] or info["cc"]:
        raise SafetyViolation(f"安全红线拦截：收件人核对不通过 {info}，已停止发送（草稿留在草稿箱）")
    p = subprocess.run(["osascript", "-"], input=f'tell application "Microsoft Outlook" to send (outgoing message id {int(did)})',
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError("发送失败：" + p.stderr.strip())
    return {"to": me, "via": "outlook"}


def outlook_running() -> bool:
    """Outlook 是否已打开（不会把它启动起来）。"""
    from . import osutil
    names = osutil.processes()
    if names:
        return "microsoft outlook" in names
    p = subprocess.run(["osascript", "-e", 'application "Microsoft Outlook" is running'],
                       capture_output=True, text=True, timeout=30)
    return p.stdout.strip() == "true"


def due_reminders():
    """Outlook 自己会弹日历提醒，这里不用管。"""
    return []


_UPDATE = '''tell application "Microsoft Outlook"
  set m to outgoing message id __ID__
  set subject of m to __SUBJ__
  set content of m to __HTML__
  return id of m
end tell'''


def update_draft(draft_id, subject, html):
    """改写一封草稿的主题和正文（不发送）。"""
    _osa(_UPDATE.replace("__ID__", str(int(draft_id))).replace("__SUBJ__", _q(subject)).replace("__HTML__", _q(html)), timeout=120)


# 只有这四句能放行，而且只能写在 _ON_DRAFT 里面：先核对过 m 是没发出、确实在草稿箱里的那一封
_CUT = ("delete m", "delete attachment k of m", "delete to recipient k of m", "delete cc recipient k of m")
_ON_DRAFT = '''tell application "Microsoft Outlook"
  set m to outgoing message id __ID__
__BOX__
  if (was sent of m) or (box does not contain (id of folder of m)) then error "NOT-A-DRAFT" number 9001
__DO__
end tell'''
GONE_MSG = "这封草稿已经不在草稿箱里了（可能已发出或者删掉了），请刷新"


def _on_draft(draft_id, lines, timeout=120):
    """对草稿箱里的一封草稿动手（见模块说明的例外三）。"""
    script = _ON_DRAFT.replace("__BOX__", _boxes("box", "drafts")).replace("__ID__", str(int(draft_id))).replace("__DO__", "\n".join("  " + x for x in lines))
    _safety_check("\n".join(x for x in script.split("\n") if x.strip() not in _CUT))
    try:
        return _exec(script, timeout)
    except RuntimeError as e:
        if "9001" in str(e) or "-1728" in str(e) and f"outgoing message id {int(draft_id)}" in str(e):
            raise ValueError(GONE_MSG) from e
        raise


def delete_draft(draft_id):
    """删掉草稿箱里的一封草稿，进「已删除邮件」，能找回来。"""
    _on_draft(draft_id, ["delete m"], 60)
    if drafts_exist([draft_id]).get(str(int(draft_id))):
        raise RuntimeError("Outlook 没有把这封草稿删掉，请在草稿箱里自己删")


def edit_draft(draft_id, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
    """在原来那封草稿上改，不给的不动。drop：去掉叫这些名字的附件；add：加上的文件。返回现在的附件名。
    改完读回来核对，对不上就抛出 NotInPlace。"""
    now, have = draft_info(draft_id), draft_files(draft_id)
    add, drop, do, files = list(add), set(drop) & set(have), [], []
    if subject is not None and subject != now["subject"]:
        do.append(f"set subject of m to {_q(subject)}")
    if html is not None:
        html, add = _pics(html, inline, add, [n for n in have if n not in drop])
        do.append(f"set content of m to {_q(html)}")
    want = {}
    for kind, new in (("to", to), ("cc", cc)):
        if new is None or sorted(x.lower() for x in new) == sorted(now[kind]):
            continue
        want[kind] = sorted(x.lower() for x in new)
        do += [f"repeat with k from (count of {kind} recipients of m) to 1 by -1", f"delete {kind} recipient k of m", "end repeat"]
        do += [f"make new {kind} recipient at m with properties {{email address:{{address:{_q(x)}}}}}" for x in new]
    if drop:
        files += ["set was to name of every attachment of m", "set n0 to count of was"]
    files += [f"make new attachment at m with properties {{file:(POSIX file {_q(f)})}}" for f in add]      # 先加后删：中途断了也不会少附件
    if drop:                                                   # 新加的排在后面才敢按位置删旧的：新旧常常同名
        files += ["set now_ to name of every attachment of m",     # 先存下来再取前几个：直接对附件取一段，Outlook 会报「无效的范围」
               "if (items 1 thru n0 of now_) is not was then error \"ORDER\" number 9002",
               "repeat with k from n0 to 1 by -1", f"if {{{', '.join(_q(n) for n in sorted(drop))}}} contains (name of attachment k of m) then", "delete attachment k of m", "end if", "end repeat"]
    if not do + files:
        return have
    try:
        _on_draft(draft_id, files + do, 180)                   # 附件最容易出错，放最前面
    except RuntimeError as e:
        if add:
            _take_back(draft_id, have, [os.path.basename(f) for f in add])
        raise NotInPlace(str(e)) from e
    after, left = draft_info(draft_id), draft_files(draft_id)
    nfc = lambda l: sorted(unicodedata.normalize("NFC", x) for x in l)
    if nfc(left) != nfc([n for n in have if n not in drop] + [os.path.basename(f) for f in add]) or any(sorted(after[k]) != v for k, v in want.items()):
        raise NotInPlace("改完以后核对，附件或收件人和要改的对不上")
    return left


def _take_back(draft_id, have, added):
    """附件换到一半出错：把刚加上的去掉，草稿回到原样。原来的附件还原样排在前面才动手。"""
    nfc = lambda l: [unicodedata.normalize("NFC", x) for x in l]
    try:
        now = draft_files(draft_id)
        n = len(have)
        if len(now) > n and now[:n] == have and nfc(now[n:]) == nfc(added)[:len(now) - n]:
            _on_draft(draft_id, [f"repeat with k from {len(now)} to {n + 1} by -1", "delete attachment k of m", "end repeat"], 60)
    except Exception:
        pass                                                   # 去不掉也不盖住真正的原因


def draft_files(draft_id):
    """这封草稿现在有哪些附件（只读）。"""
    return [x for x in _osa(f'''tell application "Microsoft Outlook" to set left_ to name of every attachment of (outgoing message id {int(draft_id)})
set text item delimiters to linefeed
return left_ as text''', timeout=60).replace("\r", "\n").split("\n") if x.strip()]


def set_event_subject(event_id: str, subject: str):
    """修改日历事项的标题（比如完成后加上「已完成」）。"""
    _osa(f'tell application "Microsoft Outlook" to set subject of (calendar event id {int(event_id)}) to {_q(subject)}', timeout=60)


def open_message(msg_id: str):
    """在 Outlook 中打开某封邮件（只是打开查看）。"""
    _osa(f'tell application "Microsoft Outlook"\nactivate\nopen message id {int(msg_id)}\nend tell', timeout=60)


def signatures():
    """Outlook 里现有的签名（只读）：[{name, text}]，text 是去掉格式的预览。"""
    import html as _h
    names = [x for x in _osa('tell application "Microsoft Outlook" to set ns to name of every signature\n'
                             'set text item delimiters to linefeed\nreturn ns as text', timeout=30).replace("\r", "\n").split("\n") if x.strip()]
    out = []
    for n in names[:20]:
        t = re.sub(r"(?is)<(style|script|head|title)\b.*?</\1>|<!--.*?-->", "", signature_html(n))
        t = _h.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br[^>]*>|</(p|div|tr)>", "\n", t)))
        t = "\n".join(x.strip() for x in t.replace("\xa0", " ").splitlines() if x.strip())
        out.append({"name": n, "text": t[:300]})
    return out


def signature_html(name: str) -> str:
    if not name:
        return ""
    try:
        return _osa(f'tell application "Microsoft Outlook" to return content of signature {_q(name)}', timeout=60)
    except Exception:
        return ""


def _pics(html, inline, attachments, have=()):
    """正文里的图片改成附件带上，原位置写明看哪个附件。have：草稿里已经有的附件名，不重复放。返回 (正文, 附件)。"""
    attachments = list(attachments)
    if "cid:" in html:
        from .quote import place_holder
        names = {}
        for cid, path in inline or []:
            if os.path.getsize(path) < 6000:               # 签名里的小图标、分隔线，不值得单独占一个附件
                continue
            names[cid] = os.path.basename(path)
            if names[cid] not in [*have, *(os.path.basename(x) for x in attachments)]:
                attachments.append(path)
        html = place_holder(html, names)
    return html, attachments


def create_draft(subject: str, html: str, to: list, cc: list = None, attachments: list = None,
                 account: str = None, ref=None, inline=None) -> str:
    """在草稿箱中创建一封草稿（只保存，绝不发送）。返回草稿 id。
    inline：原邮件正文里的图片 [(cid, 路径)]。Outlook 的脚本接口不能指定图片放在正文哪里，所以作为附件带上，原位置写明看哪个附件。"""
    cc = cc or []
    html, attachments = _pics(html, inline, attachments or [])
    lines = ['tell application "Microsoft Outlook"']
    props = f'subject:{_q(subject)}, content:{_q(html)}'
    if account:
        props += f', account:(exchange account {_q(account)})'
    lines.append(f'  set m to make new outgoing message with properties {{{props}}}')
    for a in to:
        lines.append(f'  make new to recipient at m with properties {{email address:{{address:{_q(a)}}}}}')
    for a in cc:
        lines.append(f'  make new cc recipient at m with properties {{email address:{{address:{_q(a)}}}}}')
    for f in attachments:
        lines.append(f'  make new attachment at m with properties {{file:(POSIX file {_q(f)})}}')
    lines.append('  return id of m')
    lines.append('end tell')
    return _osa("\n".join(lines))


def _as_date(var: str, d: dt.datetime) -> str:
    return (f'set {var} to current date\n'
            f'set day of {var} to 1\n'
            f'set year of {var} to {d.year}\n'
            f'set month of {var} to {d.month}\n'
            f'set day of {var} to {d.day}\n'
            f'set time of {var} to {d.hour * 3600 + d.minute * 60}\n')


def create_event(calendar_id: int, subject: str, start: dt.datetime, minutes: int = 30,
                 notes: str = "", reminder_minutes: int = 60 * 24) -> str:
    end = start + dt.timedelta(minutes=minutes)
    script = _as_date("s", start) + _as_date("e", end) + f'''
tell application "Microsoft Outlook"
  set ev to make new calendar event at (calendar id {int(calendar_id)}) with properties {{subject:{_q(subject)}, start time:s, end time:e, plain text content:{_q(notes)}, has reminder:true, reminder time:{int(reminder_minutes)}}}
  return id of ev
end tell
'''
    return _osa(script)


def set_event_time(event_id: str, start: dt.datetime, minutes: int = 30):
    """把日历事项挪到新的时间（改了截止时间时用）。先把结束时间放远，避免挪动中途出现「结束早于开始」。"""
    end = start + dt.timedelta(minutes=minutes)
    far = dt.datetime(2099, 1, 1)
    script = _as_date("s", start) + _as_date("e", end) + _as_date("f", far) + f'''
tell application "Microsoft Outlook"
  set ev to calendar event id {int(event_id)}
  set end time of ev to f
  set start time of ev to s
  set end time of ev to e
end tell
'''
    _osa(script, timeout=60)


def set_category(msg_id: str, category: str, on: bool = True):
    """给原邮件添加/去掉分类标签（Outlook 里的颜色类别），失败忽略。"""
    if on:
        action = 'if cats does not contain {c} then set category of m to cats & {c}'
    else:
        action = '''set newCats to {}
    repeat with x in cats
      if (name of x) is not (name of c) then set end of newCats to (contents of x)
    end repeat
    set category of m to newCats'''
    script = f'''
tell application "Microsoft Outlook"
  try
    set m to message id {int(msg_id)}
    set cats to category of m
    try
      set c to category {_q(category)}
    on error
      set c to make new category with properties {{name:{_q(category)}}}
    end try
    {action}
  end try
end tell
'''
    try:
        _osa(script, timeout=60)
    except SafetyViolation:
        raise
    except Exception:
        pass


# ---------------- 首次设置：自动识别账号、已发送文件夹、日历 ----------------
def list_accounts():
    """Outlook 里的邮箱账号：[{name, email, kind, supported}]。目前支持 Exchange（公司邮箱常见）。"""
    out = []
    for kind in ("exchange", "imap", "pop"):
        try:
            raw = _osa(f'''tell application "Microsoft Outlook"
  set r to ""
  repeat with a in {kind} accounts
    set r to r & (name of a) & tab & (email address of a) & linefeed
  end repeat
  return r
end tell''', timeout=60)
        except Exception:
            continue
        for line in raw.splitlines():
            if "\t" in line:
                n, e = line.split("\t", 1)
                if n.strip():
                    out.append({"name": n.strip(), "email": e.strip().lower(), "kind": kind, "supported": kind == "exchange"})
    seen, uniq = set(), []
    for a in out:
        if (a["kind"], a["name"]) not in seen:
            seen.add((a["kind"], a["name"]))
            uniq.append(a)
    return uniq


def detect_ids(account: str):
    """这个账号的「已发送」文件夹 id 和默认日历 id（以前要手填，现在自动找）。"""
    raw = _osa(f'''tell application "Microsoft Outlook"
  set a to exchange account {_q(account)}
  set s to ""
  try
    set s to (id of sent items of a) as string
  end try
  set c to ""
  try
    set c to (id of default calendar of a) as string
  end try
  return s & "," & c
end tell''', timeout=60)
    s, c = (raw.split(",") + ["", ""])[:2]
    return {"sent_folder_id": int(s) if s.strip().isdigit() else None,
            "calendar_id": int(c) if c.strip().isdigit() else None}


def message_class(msg_id):
    """incoming message（普通邮件）/ meeting message（会议邀请）等。"""
    return _osa(f'tell application "Microsoft Outlook" to return (class of message id {int(msg_id)}) as string', timeout=30).strip()


def list_contacts():
    """Outlook 本地联系人：[{name, email, title, department}]（只读）。"""
    raw = _osa('''tell application "Microsoft Outlook"
  set r to ""
  repeat with c in (every contact)
    try
      set es to ""
      repeat with e in (email addresses of c)
        set es to es & (address of e) & ","
      end repeat
      set jt to ""
      try
        set jt to job title of c
      end try
      set dp to ""
      try
        set dp to department of c
      end try
      set r to r & (display name of c) & tab & es & tab & jt & tab & dp & linefeed
    end try
  end repeat
  return r
end tell''', timeout=300)
    out = []
    for line in raw.splitlines():
        p = (line.split("\t") + ["", "", "", ""])[:4]
        emails = [e.strip().lower() for e in p[1].split(",") if "@" in e]
        if p[0].strip() and emails:
            clean = lambda x: "" if x == "missing value" else x.strip()
            out.append({"name": p[0].strip(), "email": emails[0], "title": clean(p[2]), "department": clean(p[3])})
    return out


# ---------------- 日历（只读） ----------------
_CAL_ITEM = '''
    set ev to item i of evs
    set v_eid to ""
    set v_sj to ""
    set v_st to ""
    set v_et to ""
    set v_lc to ""
    set v_ad to "false"
    set v_rc to "false"
    set v_og to ""
    set v_ic to ""
    set v_ct to ""
    try
      set v_eid to (id of ev) as string
      set v_sj to subject of ev
      set v_st to my isoDate(start time of ev)
      set v_et to my isoDate(end time of ev)
      set v_ad to (all day flag of ev) as string
      set v_rc to (is recurring of ev) as string
    end try
    try
      set v_lc to location of ev
    end try
    try
      set v_og to organizer of ev
    end try
    try
      set v_ic to icalendar data of ev
    end try
    try
      set v_ct to plain text content of ev
      if length of v_ct > 2500 then set v_ct to text 1 thru 2500 of v_ct
    end try
    set r to r & v_eid & FS & v_sj & FS & v_st & FS & v_et & FS & v_lc & FS & v_ad & FS & v_rc & FS & v_og & FS & v_ic & FS & v_ct & RS
'''


def fetch_calendar(calendar_id: int, start: dt.datetime, end: dt.datetime):
    """读取日历里 [start, end] 开始的事项，加上所有重复会议的母事项（由调用方按规则展开）。只读。"""
    script = _HELPERS + _as_date("d0", start) + _as_date("d1", end) + f'''
set FS to (ASCII character 31)
set RS to (ASCII character 30)
tell application "Microsoft Outlook"
  set cal to calendar id {int(calendar_id)}
  set r to ""
  set evs to (every calendar event of cal whose start time ≥ d0 and start time ≤ d1)
  repeat with i from 1 to count of evs
{_CAL_ITEM}
  end repeat
  set evs to (every calendar event of cal whose is recurring is true)
  repeat with i from 1 to count of evs
{_CAL_ITEM}
  end repeat
  return r
end tell
'''
    raw = _osa(script, timeout=180)
    out, seen = [], set()
    clean = lambda x: "" if x == "missing value" else x
    for rec in raw.split(RS):
        p = rec.split(FS)
        if len(p) < 10 or not p[0].strip().isdigit() or p[0] in seen:
            continue
        seen.add(p[0])
        out.append({"id": p[0].strip(), "subject": _ctl(clean(p[1])), "start": clean(p[2]), "end": clean(p[3]),
                    "location": _ctl(clean(p[4])), "all_day": p[5] == "true", "recurring": p[6] == "true",
                    "organizer": clean(p[7]).lower(), "ical": clean(p[8]).replace("\r", ""),
                    "content": _ctl(clean(FS.join(p[9:])).replace("\r", "\n"))})
    return out
