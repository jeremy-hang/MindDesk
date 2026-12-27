"""用 IMAP / SMTP 直接连邮箱（QQ、网易、企业邮箱、Gmail……），不需要安装 Outlook，Mac 和 Windows 都能用。

- 邮件的基本信息和正文同步到本机的小数据库 data/mailbox/<账号>.db；附件用到时才下载；
- 对外提供的函数和 outlook.py 一一对应（见 mail.py），其他模块不用关心现在用的是哪种邮箱；
- IMAP 没有日历，日程存在本机的同一个数据库里，到点弹系统通知。

【安全红线】和 outlook.py 一致：
- 只会写草稿；发送只有两条路：send_confirmed_draft（你在界面上二次确认后）和 send_to_self（收件人锁死为你自己）；
- 不删除、不移动收到的邮件。唯一会从草稿箱里移走的，是改过以后被替换的、已经发出的，和你说了要删的那一封草稿（删的进「已删除」，能找回）；
- 全程加密连接，服务器不支持加密就不连。
"""
import base64
import datetime as dt
import email
import hashlib
import html as _html
import imaplib
import mimetypes
import os
import quopri
import re
import smtplib
import sqlite3
import ssl
import threading
import time
import urllib.parse
import zlib
from email import policy
from email.header import decode_header
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser

from . import osutil, reason
from .osutil import notify  # noqa: F401  统一接口的一部分
from .markup import bare
from .outlook import SafetyViolation

# 名称、IMAP、端口、SMTP、端口、怎么拿密码
PRESETS = {
    "qq": ("QQ 邮箱", "imap.qq.com", 993, "smtp.qq.com", 465, "在 QQ 邮箱网页版「设置 → 账号」里开启 IMAP，生成授权码"),
    "163": ("网易 163", "imap.163.com", 993, "smtp.163.com", 465, "在网页版「设置 → POP3/SMTP/IMAP」里开启 IMAP，新增授权密码"),
    "126": ("网易 126", "imap.126.com", 993, "smtp.126.com", 465, "在网页版「设置 → POP3/SMTP/IMAP」里开启 IMAP，新增授权密码"),
    "exmail": ("腾讯企业邮箱", "imap.exmail.qq.com", 993, "smtp.exmail.qq.com", 465, "在网页版「设置 → 客户端设置」里开启 IMAP，生成客户端专用密码"),
    "qiye163": ("网易企业邮箱", "imap.qiye.163.com", 993, "smtp.qiye.163.com", 994, "在网页版「设置 → 客户端设置」里开启 IMAP，使用客户端授权密码"),
    "aliyun": ("阿里企业邮箱", "imap.qiye.aliyun.com", 993, "smtp.qiye.aliyun.com", 465, "使用邮箱密码；管理员开启了三方客户端安全密码时，用安全密码"),
    "gmail": ("Gmail", "imap.gmail.com", 993, "smtp.gmail.com", 465, "先开启两步验证，再生成「应用专用密码」"),
    "icloud": ("iCloud", "imap.mail.me.com", 993, "smtp.mail.me.com", 587, "在 Apple 账户里生成「App 专用密码」"),
    "custom": ("其他邮箱", "", 993, "", 465, "向邮箱管理员要 IMAP 和 SMTP 服务器地址；很多邮箱要用授权码，不是登录密码"),
}
DOMAINS = {"qq.com": "qq", "vip.qq.com": "qq", "foxmail.com": "qq", "163.com": "163", "126.com": "126", "gmail.com": "gmail",
           "icloud.com": "icloud", "me.com": "icloud"}
SENT, CALENDAR = 2, 1                         # 「已发送」和日历的编号（上层按编号取，IMAP 下是固定值）
LOCAL = ("127.0.0.1", "localhost")
BODY_LIMIT = 400000
NAMES = {
    "sent": ("sent", "sent messages", "sent items", "sent mail", "已发送", "已发送邮件", "已寄出", "寄件备份"),
    "drafts": ("drafts", "draft", "草稿箱", "草稿", "草稿夹"),
    "trash": ("trash", "deleted messages", "deleted items", "deleted", "已删除", "已删除邮件", "垃圾桶"),
}
_lock = threading.RLock()
_conns = {}                                               # {账号: {"lock", "c" 连接, "t" 上次用的时间}}，每个账号一条，互不等待
_ready = set()
imaplib.Commands.setdefault("ID", ("NONAUTH", "AUTH", "SELECTED"))
imaplib._MAXLINE = max(imaplib._MAXLINE, 20_000_000)     # 邮箱很大时，搜索结果一行会很长


class MailError(RuntimeError):
    """能直接给用户看的错误。"""


# ---------------- 设置 ----------------
def _cfg():
    from . import accounts
    return accounts.conf()


def base(acc):
    """这个账号的邮件编号从哪儿开始。从很大的数开始，每个账号错开：不会和 Outlook 或其他账号的编号相同，附件文件夹也就不会混在一起。"""
    return 10 ** 10 + zlib.crc32(acc.strip().lower().encode()) % 100000 * 10 ** 8


def owns(acc, i):
    return base(acc) <= i < base(acc) + 10 ** 8


def conf(cfg=None):
    cfg = cfg or _cfg()
    m = dict(cfg.get("mail") or {})
    m["account"] = (cfg.get("account") or m.get("user") or "").strip().lower()
    return m


def guess(address):
    """按邮箱地址猜是哪一家。"""
    return DOMAINS.get((address or "").rsplit("@", 1)[-1].strip().lower(), "custom")


def _host(h):
    h = str(h or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9.\-]*[a-z0-9])?", h):
        raise MailError("服务器地址不对，比如 imap.example.com")
    return h


def clean(body, old=None):
    """整理向导里填的内容；密码留空表示不改（只有服务器和账号都没变时才沿用旧密码）。"""
    old = old or {}
    preset = body.get("preset") if body.get("preset") in PRESETS else "custom"
    p = PRESETS[preset]
    user = str(body.get("user") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", user):
        raise MailError("请填写完整的邮箱地址")
    try:
        out = {"kind": "imap", "preset": preset, "user": user,
               "login": str(body.get("login") or "").strip() or user,
               "imap_host": _host(p[1] or body.get("imap_host")), "imap_port": int(p[2] if p[1] else body.get("imap_port") or 993),
               "smtp_host": _host(p[3] or body.get("smtp_host")), "smtp_port": int(p[4] if p[3] else body.get("smtp_port") or 465),
               "signature": str(body.get("signature") if body.get("signature") is not None else old.get("signature") or "")[:2000]}
    except (TypeError, ValueError):
        raise MailError("端口要填数字")
    pwd = str(body.get("password") or "").strip()
    if preset in ("qq", "163", "126", "gmail", "icloud"):
        pwd = pwd.replace(" ", "")                         # 授权码复制出来常带空格
    if not pwd and all(old.get(k) == out[k] for k in ("login", "imap_host", "smtp_host")):
        pwd = old.get("password") or ""
    if not pwd:
        raise MailError("请填写授权码或密码")
    out["password"] = pwd
    return out


# ---------------- 连接 ----------------
def _login_error(e):
    t = e.args[0] if e.args else e
    t = t.decode("utf-8", "replace") if isinstance(t, bytes) else str(t)
    return MailError("登录没有成功：请检查授权码（多数邮箱要用授权码，不是登录密码），并确认已在邮箱设置里开启 IMAP。"
                     f"服务器返回：{t[:120]}")


def _net_error(host, e):
    if isinstance(e, ssl.SSLError):
        return MailError(f"和 {host} 建立加密连接失败，请检查端口是否正确")
    return MailError(f"连不上 {host}，请检查网络和服务器地址")


def _imap_open(m):
    host, port = m["imap_host"], int(m["imap_port"])
    try:
        if port == 993:
            c = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=40)
        else:
            c = imaplib.IMAP4(host, port, timeout=40)
            if host not in LOCAL:
                c.starttls(ssl.create_default_context())
    except (OSError, imaplib.IMAP4.error) as e:
        raise _net_error(host, e)
    try:
        c.login(m.get("login") or m["user"], m["password"])
    except (OSError, imaplib.IMAP4.abort) as e:            # 登录到一半断开，不是授权码的问题
        raise _net_error(host, e)
    except imaplib.IMAP4.error as e:
        raise _login_error(e)
    except UnicodeEncodeError:
        raise MailError("授权码里有中文或全角字符，请重新复制")
    try:                                                   # 网易要求客户端先报上名字，否则不让打开文件夹
        c._simple_command("ID", '("name" "MindDesk" "version" "1.0" "vendor" "MindDesk")')
    except imaplib.IMAP4.error:
        pass
    return c


def _smtp_open(m):
    host, port = m["smtp_host"], int(m["smtp_port"])
    try:
        if port in (465, 994):
            s = smtplib.SMTP_SSL(host, port, timeout=60, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(host, port, timeout=60)
            if host not in LOCAL:
                s.starttls(context=ssl.create_default_context())
    except (OSError, smtplib.SMTPException) as e:
        raise _net_error(host, e)
    try:
        s.login(m.get("login") or m["user"], m["password"])
    except smtplib.SMTPNotSupportedError:
        if host not in LOCAL:
            raise MailError("发信服务器不支持登录，请检查 SMTP 地址和端口")
    except smtplib.SMTPAuthenticationError as e:
        raise _login_error(Exception(e.smtp_error))
    except (OSError, smtplib.SMTPServerDisconnected) as e:
        raise _net_error(host, e)
    return s


def _key(m):
    return (m["imap_host"], m["imap_port"], m.get("login"), hashlib.sha256(m["password"].encode()).hexdigest())


class _Session:
    """复用一个连接；断了就重连一次。用法：with _Session() as c。整段持有锁，IMAP 连接不能同时给两个线程用。"""

    def __enter__(self):
        m = conf()
        if m.get("kind") != "imap" or not m.get("password"):
            raise MailError("还没有设置邮箱，请到「设置」里填写")
        with _lock:
            self.x = x = _conns.setdefault(m["account"], {"lock": threading.RLock(), "k": None, "c": None, "t": 0})
        x["lock"].acquire()
        try:
            k = _key(m)
            if x["c"] and x["k"] == k and time.time() - x["t"] < 600:
                try:
                    if x["c"].noop()[0] == "OK":
                        x["t"] = time.time()
                        return x["c"]
                except (OSError, imaplib.IMAP4.error):
                    pass
            _drop(x)
            x.update(c=_imap_open(m), k=k, t=time.time())
            return x["c"]
        except BaseException:
            x["lock"].release()
            raise

    def __exit__(self, et, e, tb):
        try:
            if et and issubclass(et, (OSError, imaplib.IMAP4.error)):
                _drop(self.x)
                if not issubclass(et, MailError):
                    raise MailError(f"和邮箱的连接中断了，请稍后再试（{reason.why(e, 80)}）") from e
        finally:
            self.x["lock"].release()


def _drop(x):
    c, x["c"] = x["c"], None
    if c:
        try:
            c.logout()                                # 不用 CLOSE：它会顺带清除标记为删除的邮件
        except Exception:
            pass


def test(m):
    """向导里「连接」：收信和发信都试着登录一次，返回找到的文件夹。"""
    c = _imap_open(m)
    try:
        f = _folders(c)
        if not f.get("sent"):
            raise MailError("没有找到「已发送」文件夹，请确认这个邮箱开启了 IMAP 并能看到全部文件夹")
        typ, d = c.select('"INBOX"', readonly=True)
        if typ != "OK":
            raise MailError("打不开收件箱：" + _txt(d)[:100])
        n = int(d[0] or 0)
    finally:
        try:
            c.logout()
        except Exception:
            pass
    s = _smtp_open(m)
    try:
        s.quit()
    except smtplib.SMTPException:
        pass
    return {"inbox": n, "folders": {k: _mutf7(v) for k, v in f.items()}}


# ---------------- IMAP 解析 ----------------
def _txt(d):
    return " ".join(x.decode("utf-8", "replace") for x in d or [] if isinstance(x, bytes))


def _mutf7(s):
    """IMAP 文件夹名用的编码（&XfJT0ZAB- → 已发送）。"""
    def one(m):
        if not m.group(1):
            return "&"
        b = m.group(1).replace(",", "/")
        return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be", "replace")
    return re.sub(r"&([^-]*)-", one, s)


def _quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _folders(c):
    """找出已发送、草稿箱、已删除：先看服务器标的用途，再按常见名字。"""
    typ, data = c.list()
    if typ != "OK":
        raise MailError("读不到邮箱的文件夹")
    rows = []
    for x in data or []:
        raw, lit = (x[0], x[1]) if isinstance(x, tuple) else (x, None)
        m = re.match(rb'\((.*?)\) (?:"(?:\\.|[^"])*"|NIL) ?(.*)', raw or b"", re.S)
        if not m:
            continue
        name = (lit if lit is not None else m.group(2)).decode("ascii", "replace").strip()
        if lit is None and name[:1] == '"':
            name = re.sub(r"\\(.)", r"\1", name[1:-1])
        rows.append((m.group(1).decode("ascii", "replace").lower(), name))
    out = {}
    for k, names in NAMES.items():
        hit = next((n for f, n in rows if "\\" + k in f.split()), None) or \
              next((n for w in names for f, n in rows if re.split(r"[/.]", _mutf7(n))[-1].strip().lower() == w), None)
        if hit:
            out[k] = hit
    return out


def _folder(c, which):
    if which == "inbox":
        return "INBOX"
    f = getattr(c, "_mind_folders", None)
    if f is None:
        f = c._mind_folders = _folders(c)
    if which not in f:
        raise MailError({"sent": "没有找到「已发送」文件夹", "drafts": "这个邮箱没有「草稿箱」文件夹，请先在网页版里建一个"}.get(which, "没有找到文件夹"))
    return f[which]


def _select(c, which, write=False):
    typ, d = c.select(_quote(_folder(c, which)), readonly=not write)
    if typ != "OK":
        raise MailError("打不开邮箱文件夹：" + _txt(d)[:100])
    v = c.response("UIDVALIDITY")[1]
    return int(v[0]) if v and v[0] else 0


def _tokens(data):
    """FETCH 的返回 → 嵌套列表。data 里 bytes 是普通文字，tuple 是（文字, 原样内容）。"""
    stack = [[]]
    for seg in data:
        raw, lit = (re.sub(rb"\{\d+\}$", b"", seg[0]), seg[1]) if isinstance(seg, tuple) else (seg, None)
        i, n = 0, len(raw or b"")
        while i < n:
            ch = raw[i:i + 1]
            if ch == b"(":
                stack.append([])
                i += 1
            elif ch == b")":
                if len(stack) > 1:
                    top = stack.pop()
                    stack[-1].append(top)
                i += 1
            elif ch.isspace():
                i += 1
            elif ch == b'"':
                m = re.compile(rb'"((?:\\.|[^"\\])*)"', re.S).match(raw, i)
                if not m:
                    break
                stack[-1].append(re.sub(rb"\\(.)", rb"\1", m.group(1), flags=re.S))
                i = m.end()
            else:
                m = re.compile(rb"[^\s()\[]*(?:\[[^\]]*\](?:<\d+>)?)?", re.S).match(raw, i)
                w = m.group(0) or ch
                stack[-1].append(None if w.upper() == b"NIL" else w)
                i += len(w)
        if lit is not None:
            stack[-1].append(lit)
    while len(stack) > 1:
        top = stack.pop()
        stack[-1].append(top)
    return stack[0]


def _records(data):
    """每封邮件一个 dict：{b"UID": ..., b"FLAGS": [...], ...}。"""
    for x in _tokens([d for d in data if d]):
        if isinstance(x, list) and len(x) >= 2:
            r = {}
            for k, v in zip(x[::2], x[1::2]):
                if isinstance(k, bytes):
                    r[re.sub(rb"<\d+>$", b"", k.upper())] = v
            if b"UID" in r:
                yield r


def _decode(raw, charset=None):
    cs = (charset or "").lower().strip("\"' ")
    cs = {"gb2312": "gb18030", "gbk": "gb18030", "x-gbk": "gb18030", "unicode-1-1-utf-7": "utf-7"}.get(cs, cs)
    for e in (cs, "utf-8", "gb18030"):
        if e:
            try:
                return raw.decode(e)
            except (UnicodeDecodeError, LookupError):
                continue
    return raw.decode(cs if cs in ("utf-8", "gb18030", "big5") else "utf-8", "replace")


def _hdr(v):
    """邮件头里的编码文字 → 普通文字。"""
    if v is None:
        return ""
    if isinstance(v, bytes):
        v = _decode(v)
    v = re.sub(r"\r?\n[ \t]+", " ", v)
    try:
        out = ""
        for b, cs in decode_header(v):
            out += _decode(b, cs) if isinstance(b, bytes) else b
        return re.sub(r"[\x00-\x1f\x7f]", "", out).strip()
    except Exception:
        return v.strip()


def _params(p):
    out = {}
    for k, v in zip((p or [])[::2], (p or [])[1::2]):
        if isinstance(k, bytes) and isinstance(v, bytes):
            out[k.decode("ascii", "replace").lower()] = v
    return out


def _filename(*ps):
    """附件名：有的写成 filename*=utf-8''%E6…，有的分成几段 filename*0*、filename*1*。"""
    for p in ps:
        for key in ("filename", "name"):
            if p.get(key):
                return _hdr(p[key])
            seg = sorted((int(re.search(r"\*(\d+)", k).group(1)) if re.search(r"\*(\d+)", k) else 0, k) for k in p if k.startswith(key + "*"))
            if seg:
                s = "".join(p[k].decode("ascii", "replace") for _, k in seg)
                cs, sep, rest = s.partition("''")
                return _decode(urllib.parse.unquote_to_bytes(rest if sep else s), cs if sep else None)
    return ""


def _leaves(b, no=""):
    """BODYSTRUCTURE → 每个部分：{no, type, charset, enc, name, attach}。"""
    if not isinstance(b, list) or not b:
        return
    if isinstance(b[0], list):
        for i, x in enumerate([y for y in b if isinstance(y, list) and y and isinstance(y[0], (list, bytes))], 1):
            if isinstance(x[0], bytes) and (len(x) < 6 or x[0].lower() not in (b"text", b"image", b"application", b"audio", b"video", b"message", b"font", b"model")):
                break                                      # 后面是 multipart 自己的参数，不是正文部分
            yield from _leaves(x, f"{no}.{i}" if no else str(i))
        return
    s = lambda v: v.decode("ascii", "replace").lower() if isinstance(v, bytes) else ""
    p = _params(b[2] if len(b) > 2 and isinstance(b[2], list) else [])
    disp = next((x for x in b[7:] if isinstance(x, list) and x and s(x[0]) in ("attachment", "inline")), None)
    dp = _params(disp[1] if disp and len(disp) > 1 and isinstance(disp[1], list) else [])
    name = _filename(dp, p)
    typ = s(b[0]) + "/" + s(b[1])
    if typ == "message/rfc822" and not name:
        name = "转发的邮件.eml"
    yield {"no": no or "1", "type": typ, "charset": (p.get("charset") or b"").decode("ascii", "replace"),
           "enc": s(b[5]) if len(b) > 5 else "", "name": name,
           "attach": bool(name) or bool(disp and s(disp[0]) == "attachment")}


def _unenc(raw, enc):
    if enc == "base64":
        raw = re.sub(rb"[^A-Za-z0-9+/=]", b"", raw)
        try:
            return base64.b64decode(raw[:len(raw) // 4 * 4])
        except ValueError:
            return b""
    return quopri.decodestring(raw) if enc == "quoted-printable" else raw


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote", "hr"):
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append("\t")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("p", "div", "table", "blockquote"):
            self.out.append("\n")

    def handle_data(self, d):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", d))


def html_text(h, old=False):
    p = _Text()
    p.feed((h or "") if old else bare(h))
    p.close()
    t = "".join(p.out).replace("\xa0", " ")
    t = re.sub(r"\n[ \t]+\n", "\n\n", re.sub(r"[ ]+\n", "\n", t))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\n[ ]+", "\n", t)).strip()


# ---------------- 本机数据库 ----------------
def _db(account=None):
    from .engine import DATA
    acc = account or conf()["account"]
    p = os.path.join(DATA, "mailbox", hashlib.md5(acc.encode()).hexdigest()[:12] + ".db")
    new = p not in _ready
    if new:
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    c = sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    if new:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS msgs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, folder TEXT, uid INTEGER, mid TEXT, time TEXT, subject TEXT, sender_name TEXT,
          sender TEXT, rto TEXT, rcc TEXT, atts TEXT, conv TEXT, refs TEXT, parts TEXT, body TEXT, html TEXT,
          answered INTEGER DEFAULT 0, forwarded INTEGER DEFAULT 0, flagged INTEGER DEFAULT 0, done INTEGER DEFAULT 0,
          ref_id INTEGER, ref_kind TEXT);
        CREATE INDEX IF NOT EXISTS msgs_uid ON msgs(folder, uid);
        CREATE INDEX IF NOT EXISTS msgs_time ON msgs(folder, time);
        CREATE INDEX IF NOT EXISTS msgs_mid ON msgs(mid);
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT, start TEXT, end TEXT, notes TEXT, remind TEXT, told INTEGER DEFAULT 0);
        """)
        if not c.execute("SELECT 1 FROM sqlite_sequence WHERE name='msgs'").fetchone():
            c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('msgs', ?)", (base(acc),))
            c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('events', ?)", (base(acc),))
        if not c.execute("SELECT 1 FROM meta WHERE k='whole'").fetchone():        # 以前收的 Word 邮件，正文可能少了一大段（见 markup.bare）：按存着的网页格式重新取一遍，只做一次
            for r in c.execute("SELECT id, body, html FROM msgs WHERE html LIKE '%<![endif]-->%'").fetchall():
                if r["body"] == html_text(r["html"], old=True):
                    c.execute("UPDATE msgs SET body=? WHERE id=?", (html_text(r["html"]), r["id"]))
            c.execute("INSERT INTO meta(k, v) VALUES('whole', '1')")
        c.commit()
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        _ready.add(p)
    return c


class _DB:
    def __init__(self, account=None):
        self.c = _db(account)

    def __enter__(self):
        return self.c

    def __exit__(self, et, e, tb):
        (self.c.rollback if et else self.c.commit)()
        self.c.close()


def _row(i):
    with _DB() as d:
        r = d.execute("SELECT * FROM msgs WHERE id=?", (int(i),)).fetchone()
    if not r:
        raise MailError("找不到这封邮件，它可能属于之前用的邮箱")
    return dict(r)


import json as _json  # noqa: E402


def _msg(r, max_body=3000, with_body=True):
    bad = _json.loads(r["parts"] or "{}").get("bad")
    text = f"（这封邮件的格式解析不了，正文和附件读不到。请到邮箱里打开查看。原因：{bad}）" if bad else r["body"] or ""
    return {**({"unreadable": bad} if bad else {}), "id": str(r["id"]), "time": r["time"], "subject": r["subject"] or "", "sender_name": r["sender_name"] or "",
            "sender": r["sender"] or "", "to": _json.loads(r["rto"] or "[]"), "cc": _json.loads(r["rcc"] or "[]"),
            "attachments": _json.loads(r["atts"] or "[]"), "is_read": True, "replied": bool(r["answered"]),
            "forwarded": bool(r["forwarded"]), "conversation": r["conv"] or "",
            "body": text[:max_body] if with_body else ""}


_HEAD = "BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)]"


def _flags(v):
    f = {x.decode("ascii", "replace").lower() for x in v or [] if isinstance(x, bytes)}
    return {"answered": int("\\answered" in f), "forwarded": int("$forwarded" in f or "forwarded" in f),
            "flagged": int("\\flagged" in f), "deleted": "\\deleted" in f}


def _local_time(r, h, which):
    """收件按服务器收到的时间，已发送按邮件上写的时间。统一成本机时间。"""
    t = None
    d = r.get(b"INTERNALDATE")
    if isinstance(d, bytes) and which != "sent":
        x = imaplib.Internaldate2tuple(b'INTERNALDATE "' + d + b'"')
        t = dt.datetime.fromtimestamp(time.mktime(x)) if x else None
    if t is None:
        try:
            t = parsedate_to_datetime(str(h["Date"]))
            t = t.astimezone().replace(tzinfo=None) if t.tzinfo else t
        except (TypeError, ValueError, KeyError, OverflowError):
            x = imaplib.Internaldate2tuple(b'INTERNALDATE "' + d + b'"') if isinstance(d, bytes) else None
            t = dt.datetime.fromtimestamp(time.mktime(x)) if x else dt.datetime.now()
    return t.isoformat(timespec="seconds")


def _uid(c, *a):
    typ, data = c.uid(*a)
    if typ != "OK":
        raise MailError("邮箱没有响应这个请求：" + _txt(data)[:100])
    return data


def _search(c, *crit):
    d = _uid(c, "SEARCH", None, *crit)
    return [int(x) for x in b" ".join(x for x in d if x).split()]


def _addrs(h, key):
    return [(n, a.strip().lower()) for n, a in getaddresses([_hdr_raw(v) for v in h.get_all(key, [])]) if "@" in a]


def _hdr_raw(v):
    return re.sub(r"\r?\n[ \t]+", " ", str(v))


def _store(d, which, r):
    raw = next((v for k, v in r.items() if k.startswith(b"BODY[HEADER")), None) or b""
    h = email.message_from_bytes(raw if isinstance(raw, bytes) else b"", policy=policy.compat32)
    frm = (_addrs(h, "From") or [("", "")])[0]
    mid = _hdr_raw(h.get("Message-ID") or "").strip()
    refs = re.findall(r"<[^<>\s]+>", _hdr_raw(h.get("References") or "")) or re.findall(r"<[^<>\s]+>", _hdr_raw(h.get("In-Reply-To") or ""))
    parts = list(_leaves(r.get(b"BODYSTRUCTURE")))
    pick = lambda t: next((p for p in parts if p["type"] == t and not p["attach"]), None)
    f, uid = _flags(r.get(b"FLAGS")), int(r[b"UID"])
    row = {"folder": which, "uid": uid, "mid": mid, "time": _local_time(r, h, which), "subject": _hdr(h.get("Subject")),
           "sender_name": _hdr(frm[0]), "sender": frm[1], "rto": _json.dumps([a for _, a in _addrs(h, "To")]),
           "rcc": _json.dumps([a for _, a in _addrs(h, "Cc")]),
           "atts": _json.dumps([p["name"] or "附件" for p in parts if p["attach"]], ensure_ascii=False),
           "conv": hashlib.md5((refs[0] if refs else mid or str(uid)).encode()).hexdigest()[:16], "refs": " ".join(refs[-20:]),
           "parts": _json.dumps({"text": pick("text/plain"), "html": pick("text/html"), "atts": [p for p in parts if p["attach"]]}, ensure_ascii=False),
           "answered": f["answered"], "forwarded": f["forwarded"], "flagged": f["flagged"]}
    # 服务器重新编号、或者草稿换了编号时，用 Message-ID 认出是同一封，编号沿用原来的
    old = d.execute("SELECT id FROM msgs WHERE folder=? AND mid=? AND (uid IS NULL OR uid=?)", (which, mid, uid)).fetchone() if mid else None
    if old:
        d.execute(f"UPDATE msgs SET {','.join(k + '=?' for k in row)} WHERE id=?", (*row.values(), old["id"]))
        return old["id"]
    return d.execute(f"INSERT INTO msgs({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values())).lastrowid


def _store_bad(d, which, r, why):
    """格式太怪、解析不了的邮件：也收进来，标题和发件人能认多少算多少，写明原因，不能悄悄漏掉。"""
    raw = next((v for k, v in r.items() if isinstance(k, bytes) and k.startswith(b"BODY[HEADER")), None)
    txt = re.sub(r"\r?\n[ \t]+", " ", raw.decode("utf-8", "replace") if isinstance(raw, bytes) else "")

    def head(k):
        m = re.search(rf"^{k}:[ \t]*(.*)$", txt, re.I | re.M)
        try:
            return _hdr(m[1].strip()) if m else ""
        except Exception:
            return m[1].strip()
    try:
        t = _local_time(r, {}, "inbox")
    except Exception:
        t = dt.datetime.now().isoformat(timespec="seconds")
    frm = head("From")
    addr = re.search(r"[\w.+-]+@[\w.-]+", frm)
    row = {"folder": which, "uid": int(r[b"UID"]), "mid": "", "time": t, "subject": head("Subject") or "（标题读不到）",
           "sender_name": re.sub(r"\s*<.*", "", frm).strip('" ') , "sender": addr[0].lower() if addr else "", "rto": "[]", "rcc": "[]", "atts": "[]",
           "conv": str(r[b"UID"]), "refs": "", "parts": _json.dumps({"bad": why[:200]}, ensure_ascii=False), "answered": 0, "forwarded": 0, "flagged": 0}
    d.execute(f"INSERT INTO msgs({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


def _sync(c, which, days):
    """把这个文件夹最近几天里还没有的邮件信息取回来（不含正文）。返回服务器上现有的编号。"""
    v = _select(c, which)
    with _DB() as d:
        k = "v:" + which
        old = d.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        if not old or old[0] != str(v):                    # 服务器重新编号了：旧编号作废，按 Message-ID 重新对上
            d.execute("UPDATE msgs SET uid=NULL WHERE folder=?", (which,))
            d.execute("INSERT OR REPLACE INTO meta(k, v) VALUES(?, ?)", (k, str(v)))
        have = {r[0] for r in d.execute("SELECT uid FROM msgs WHERE folder=? AND uid IS NOT NULL", (which,))}
    if days is None:
        uids = _search(c, "UNDELETED")
    else:
        since = dt.date.today() - dt.timedelta(days=int(days) + 1)
        mon = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[since.month - 1]   # 不能用本地语言的月份名
        uids = _search(c, "SINCE", f"{since.day:02d}-{mon}-{since.year}")
    need = sorted(set(uids) - have, reverse=True)
    for i in range(0, len(need), 60):
        data = _uid(c, "FETCH", ",".join(map(str, need[i:i + 60])), f"(UID FLAGS INTERNALDATE BODYSTRUCTURE {_HEAD})")
        with _DB() as d:
            for r in _records(data):
                try:
                    _store(d, which, r)
                except Exception as e:                     # 个别格式怪异的邮件不影响其他的
                    from .engine import log
                    log(f"有一封邮件解析失败，先收下能认出的部分（编号 {r.get(b'UID')}）：{e}")
                    try:
                        _store_bad(d, which, r, str(e))
                    except Exception as e2:
                        log(f"这封没有收下来：{e2}")
    return set(uids)


def _load_bodies(c, which, rows):
    """补上正文。正文所在位置相同的邮件放在一起取，减少来回次数。"""
    groups = {}
    for r in rows:
        if r["body"] is None and r["uid"]:
            p = _json.loads(r["parts"] or "{}")
            t, h = p.get("text"), p.get("html")
            groups.setdefault((t and t["no"], h and h["no"]), []).append((r, t, h))
    for (tn, hn), lst in groups.items():
        want = " ".join(f"BODY.PEEK[{n}]<0.{BODY_LIMIT}>" for n in (tn, hn) if n)
        for i in range(0, len(lst), 20):
            part = {r["uid"]: (r, t, h) for r, t, h in lst[i:i + 20]}
            got = {}
            if want:
                for x in _records(_uid(c, "FETCH", ",".join(map(str, part)), f"(UID {want})")):
                    got[int(x[b"UID"])] = x
            with _DB() as d:
                for u, (r, t, h) in part.items():
                    val = lambda p: _decode(_unenc((got.get(u, {}).get(f"BODY[{p['no']}]".encode()) or b""), p["enc"]), p["charset"]) if p else ""
                    html, text = val(h), val(t)
                    if not text.strip() and html:
                        text = html_text(html)
                    r["body"], r["html"] = text.replace("\r\n", "\n").replace("\r", "\n"), html
                    if want and u not in got:
                        continue                           # 这封这次没取到，下次再试
                    d.execute("UPDATE msgs SET body=?, html=? WHERE id=?", (r["body"], r["html"], r["id"]))


# ---------------- 读邮件（和 outlook.py 对应） ----------------
def inbox_expr(account):
    return "inbox"


def recent_ids(folder, n, start=1):
    """最新 n 封邮件的编号。先和服务器核对一次（只取新邮件的信息，不取正文）。"""
    which = "inbox" if folder == "inbox" else "sent"
    with _Session() as c:
        live = _sync(c, which, 7)
    with _DB() as d:
        rows = d.execute("SELECT id, uid FROM msgs WHERE folder=? AND uid IS NOT NULL ORDER BY time DESC LIMIT ?", (which, n + start - 1)).fetchall()
    return [str(r["id"]) for r in rows[start - 1:] if r["uid"] in live]


def iter_new(folder, known, days, max_body=3000, with_body=True, batch=50):
    """最近 days 天里还没记录过的邮件。known：{已有的邮件编号: 时间}。"""
    return iter_folder(folder, days, max_body, with_body, batch, known)


def iter_folder(folder, days, max_body=3000, with_body=True, batch=50, known=()):
    """从最新的邮件开始一批批往前给，直到超出 days 天。"""
    which = "inbox" if folder == "inbox" else "sent"
    cutoff = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    with _Session() as c:
        live = _sync(c, which, days)
    with _DB() as d:
        rows = [dict(r) for r in d.execute("SELECT * FROM msgs WHERE folder=? AND time>? AND uid IS NOT NULL ORDER BY time DESC", (which, cutoff))]
    rows = [r for r in rows if r["uid"] in live and str(r["id"]) not in known]           # 在服务器上已经删掉的不再给
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        if with_body and any(r["body"] is None for r in part):
            with _Session() as c:
                _select(c, which)
                _load_bodies(c, which, part)
        yield [_msg(r, max_body, with_body) for r in part]


def fetch_sent(sent_folder_id, days):
    return [m for b in iter_folder("sent", days, 0, with_body=False, batch=100) for m in b]


def _body_row(i):
    r = _row(i)
    if r["body"] is None:
        if not r["uid"]:
            raise MailError("这封邮件在邮箱里找不到了")
        with _Session() as c:
            _select(c, r["folder"])
            _load_bodies(c, r["folder"], [r])
    return r


def read_body(msg_id, max_len=6000):
    return (_body_row(msg_id)["body"] or "")[:max_len]


def read_html(msg_id):
    r = _body_row(msg_id)
    return r["html"] or "<div>" + _html.escape(r["body"] or "").replace("\n", "<br>") + "</div>"


def get_recipients(msg_id):
    r = _row(msg_id)
    return _json.loads(r["rto"]), _json.loads(r["rcc"])


def header_people(msg_id):
    """收件人、抄送的姓名和地址：([(姓名, 邮箱)], [(姓名, 邮箱)])。"""
    r = _row(msg_id)
    with _Session() as c:
        _select(c, r["folder"])
        recs = _records(_uid(c, "FETCH", str(r["uid"]), f"(UID {_HEAD})"))
    raw = next((v for x in recs for k, v in x.items() if k.startswith(b"BODY[HEADER") and isinstance(v, bytes)), None)
    if raw is None:
        raise MailError("这封邮件在邮箱里找不到了")
    h = email.message_from_bytes(raw, policy=policy.compat32)
    return tuple([(_hdr(n), a) for n, a in _addrs(h, k)] for k in ("To", "Cc"))


def _raw(c, r):
    """整封邮件的原始内容。"""
    _select(c, r["folder"])
    for x in _records(_uid(c, "FETCH", str(r["uid"]), "(UID BODY.PEEK[])")):
        if isinstance(x.get(b"BODY[]"), bytes):
            return x[b"BODY[]"]
    raise MailError("这封邮件在邮箱里找不到了")


def save_attachments(msg_id, dest_dir):
    """下载这封邮件的附件。附件名来自外部，去掉路径后再保存。"""
    from .newmail import _safe
    r = _row(msg_id)
    parts = _json.loads(r["parts"] or "{}").get("atts") or []
    os.makedirs(dest_dir, exist_ok=True)
    out, used = [], set()
    if not parts or not r["uid"]:
        return out
    with _Session() as c:
        _select(c, r["folder"])
        for p in parts:
            name = _safe(p["name"] or "附件").lstrip(".") or "附件"
            stem, ext = os.path.splitext(name)
            n = 1
            while name.lower() in used:                    # 同一封里有重名的附件
                n += 1
                name = f"{stem}({n}){ext}"
            used.add(name.lower())
            path = os.path.join(dest_dir, name)
            if not os.path.exists(path):
                raw = next((x.get(f"BODY[{p['no']}]".encode()) for x in _records(
                    _uid(c, "FETCH", str(r["uid"]), f"(UID BODY.PEEK[{p['no']}])"))), None)
                if not isinstance(raw, bytes):
                    continue
                with open(path + ".part", "wb") as f:
                    f.write(_unenc(raw, p["enc"]))
                osutil.replace(path + ".part", path)
            out.append(path)
    return out


def _fetch_flags(c, which, uids):
    out = {}
    for i in range(0, len(uids), 200):
        for x in _records(_uid(c, "FETCH", ",".join(map(str, uids[i:i + 200])), "(UID FLAGS)")):
            out[int(x[b"UID"])] = _flags(x.get(b"FLAGS"))
    return out


def message_states(msg_ids):
    ids = [int(i) for i in msg_ids]
    if not ids:
        return {}
    with _DB() as d:
        rows = [dict(r) for r in d.execute(f"SELECT id,uid,mid,done,folder FROM msgs WHERE id IN ({','.join('?' * len(ids))})", ids)]
    rows = [r for r in rows if r["folder"] == "inbox" and r["uid"]]
    res = {}
    if not rows:
        return res
    with _Session() as c:
        _select(c, "inbox")
        fl = _fetch_flags(c, "inbox", [r["uid"] for r in rows])
        gone = [r for r in rows if r["uid"] not in fl]
        trashed = set()
        if gone:
            try:
                _select(c, "trash")
                for r in gone[:30]:
                    if r["mid"] and _search(c, "HEADER", "Message-ID", _quote(r["mid"])):
                        trashed.add(r["id"])
            except MailError:
                pass
    with _DB() as d:
        for r in rows:
            f = fl.get(r["uid"])
            if f:
                d.execute("UPDATE msgs SET answered=?, forwarded=?, flagged=?, done=? WHERE id=?",
                          (f["answered"], f["forwarded"], f["flagged"], 0 if f["flagged"] else r["done"], r["id"]))
                res[str(r["id"])] = {"replied": bool(f["answered"]), "forwarded": bool(f["forwarded"]), "folder": "INBOX", "deleted": f["deleted"],
                                     "flag": "not completed" if f["flagged"] else "completed" if r["done"] else "not flagged"}
            elif r["id"] in trashed:
                res[str(r["id"])] = {"replied": False, "forwarded": False, "folder": "已删除", "deleted": True, "flag": "not flagged"}
    return res


def message_flags(msg_ids):
    return {k: (v["replied"], v["forwarded"]) for k, v in message_states(msg_ids).items() if not v["deleted"]}


def set_flag(msg_id, state):
    if state not in ("not flagged", "not completed", "completed"):
        raise ValueError("旗标状态不对")
    r = _row(msg_id)
    with _Session() as c:
        _select(c, r["folder"], write=True)
        _uid(c, "STORE", str(r["uid"]), "+FLAGS.SILENT" if state == "not completed" else "-FLAGS.SILENT", r"(\Flagged)")
    with _DB() as d:
        d.execute("UPDATE msgs SET flagged=?, done=? WHERE id=?", (int(state == "not completed"), int(state == "completed"), r["id"]))


def set_category(msg_id, category, on=True):
    """IMAP 没有统一的分类标签，不处理。"""


def message_class(msg_id):
    return "incoming message"


def open_message(msg_id):
    """存成 .eml，用系统默认的邮件软件打开。"""
    from .engine import DATA
    from .osutil import open_path
    r = _row(msg_id)
    with _Session() as c:
        raw = _raw(c, r)
    d = os.path.join(DATA, "attachments", str(int(msg_id)))
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, "原邮件.eml")
    with open(p, "wb") as f:
        f.write(raw)
    open_path(p)


# ---------------- 草稿 ----------------
def _inline_data(lst):
    out = []
    for cid, path in lst or []:
        with open(path, "rb") as fh:
            out.append((cid, os.path.basename(path), fh.read()))
    return out


def inline_images(msg_id, cids, dest):
    """正文里的图片存成文件：{cid: 路径}。"""
    from .newmail import _safe
    with _Session() as c:
        msg = email.message_from_bytes(_raw(c, _row(msg_id)), policy=policy.compat32)
    os.makedirs(dest, exist_ok=True)
    out = {}
    for p in msg.walk():
        cid = (p.get("Content-ID") or "").strip().strip("<>")
        if cid in cids and cid not in out and p.get_content_maintype() == "image":
            name = _safe(_hdr(p.get_filename() or "") or f"image{len(out) + 1:03d}{mimetypes.guess_extension(p.get_content_type()) or '.png'}")
            path = os.path.join(dest, name if not os.path.join(dest, name) in out.values() else f"{len(out)}-{name}")
            with open(path, "wb") as fh:
                fh.write(p.get_payload(decode=True) or b"")
            out[cid] = path
    return out


def _build(m, subject, html, to, cc=(), attachments=(), ref=None, mid=None, files=(), inline=()):
    msg = EmailMessage(policy=policy.SMTP)
    one = lambda s: re.sub(r"[\r\n]+", " ", str(s or "")).strip()
    msg["From"] = formataddr((one(m.get("name")), m["account"]))
    msg["To"] = ", ".join(one(x) for x in to)
    if cc:
        msg["Cc"] = ", ".join(one(x) for x in cc)
    msg["Subject"] = one(subject)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = mid or make_msgid(domain=m["account"].rsplit("@", 1)[-1])
    if ref and ref.get("mid"):
        msg["In-Reply-To"] = ref["mid"]
        msg["References"] = " ".join(((ref.get("refs") or "").split() + [ref["mid"]])[-20:])
    msg.set_content(html_text(html) or " ")
    msg.add_alternative(html or " ", subtype="html")
    for cid, name, data in inline or ():                  # 正文里的图片：放在正文原来的位置
        t = (mimetypes.guess_type(name)[0] or "image/png").split("/", 1)
        if t[0] == "image":
            msg.get_payload()[1].add_related(data, maintype="image", subtype=t[1], cid=f"<{cid}>", filename=name, disposition="inline")
    for f in attachments:
        with open(f, "rb") as fh:
            files = [*files, (os.path.basename(f), fh.read())]
    for name, data in files:
        t = (mimetypes.guess_type(name)[0] or "application/octet-stream").split("/", 1)
        if t[0] in ("text", "message", "multipart"):
            t = ["application", "octet-stream"]
        msg.add_attachment(data, maintype=t[0], subtype=t[1], filename=name)
    return msg


def _append(c, which, raw, flags):
    """放进文件夹，返回它的编号。"""
    mid = email.message_from_bytes(raw[:20000]).get("Message-ID") or ""
    typ, d = c.append(_quote(_folder(c, which)), flags, imaplib.Time2Internaldate(time.time()), raw)
    if typ != "OK":
        raise MailError("没有存进邮箱：" + _txt(d)[:120])
    _select(c, which)
    hit = _search(c, "HEADER", "Message-ID", _quote(mid.strip()))
    if not hit:                                            # 有的邮箱不支持按编号搜：看最后几封
        for u in sorted(_search(c, "ALL"))[-5:]:
            for x in _records(_uid(c, "FETCH", str(u), "(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")):
                if mid.strip().encode() in (next((v for k, v in x.items() if k.startswith(b"BODY[")), b"") or b""):
                    hit = [u]
    if not hit:
        raise MailError("草稿已存进邮箱，但没能确认它的位置，请在邮箱草稿箱里查看")
    return max(hit)


def _me(cfg=None):
    cfg = cfg or _cfg()
    return dict(conf(cfg), name=cfg.get("my_name") or "")


def create_draft(subject, html, to, cc=None, attachments=None, account=None, ref=None, inline=None):
    """在邮箱的草稿箱里存一封草稿（不发送），返回草稿编号。ref=(原邮件编号, "reply" 或 "forward")。"""
    m, orig = _me(), None
    if ref:
        try:
            orig = _row(ref[0])
        except (MailError, ValueError):
            orig = None
    raw = _build(m, subject, html, to, cc or [], attachments or [], orig if orig and ref[1] == "reply" else None, inline=_inline_data(inline)).as_bytes()
    with _Session() as c:
        uid = _append(c, "drafts", raw, r"(\Draft \Seen)")
        _sync(c, "drafts", None)
    with _DB() as d:
        r = d.execute("SELECT id FROM msgs WHERE folder='drafts' AND uid=?", (uid,)).fetchone()
        if not r:
            raise MailError("草稿已存进邮箱，但没能读回来，请在邮箱草稿箱里查看")
        if orig:
            d.execute("UPDATE msgs SET ref_id=?, ref_kind=? WHERE id=?", (orig["id"], ref[1], r["id"]))
        return str(r["id"])


def _live_drafts(c):
    """草稿箱现在有哪些：{uid}。"""
    return _sync(c, "drafts", None)


def list_drafts(account, limit=200):
    with _Session() as c:
        live = _live_drafts(c)
    with _DB() as d:
        rows = [dict(r) for r in d.execute("SELECT * FROM msgs WHERE folder='drafts' AND uid IS NOT NULL ORDER BY time DESC")]
    return [{k: x[k] for k in ("id", "time", "subject", "to", "cc", "attachments")} for x in
            (_msg(r, 0, False) for r in rows if r["uid"] in live)][:limit]


def drafts_exist(draft_ids):
    ids = [str(i).strip() for i in draft_ids if str(i).strip().isdigit()]
    if not ids:
        return {}
    with _Session() as c:
        live = _live_drafts(c)
    with _DB() as d:
        rows = {str(r["id"]): r["uid"] for r in d.execute(f"SELECT id, uid FROM msgs WHERE folder='drafts' AND id IN ({','.join('?' * len(ids))})", [int(i) for i in ids])}
    return {i: rows.get(i) in live for i in ids}


def _draft(i):
    if not drafts_exist([i]).get(str(i)):
        raise MailError("这封草稿已经不在草稿箱里了（可能已发出或在别处改过），请刷新列表")
    return _row(i)


def draft_info(draft_id):
    r = _draft(draft_id)
    with _Session() as c:
        msg = email.message_from_bytes(_raw(c, r), policy=policy.compat32)
    return {"draft_id": str(draft_id), "subject": _hdr(msg.get("Subject")), "to": [a for _, a in _addrs(msg, "To")],
            "cc": [a for _, a in _addrs(msg, "Cc")] + [a for _, a in _addrs(msg, "Bcc")]}


def _remove_draft(c, uid):
    """移除本工具替换掉或已发出的那一封草稿，只动这一封。"""
    _select(c, "drafts", write=True)
    _uid(c, "STORE", str(int(uid)), "+FLAGS.SILENT", r"(\Deleted)")
    if "UIDPLUS" in c.capabilities:                        # 只清除指定的这一封；不支持时只做标记，不冒险清除别的
        c.uid("EXPUNGE", str(int(uid)))


def draft_files(draft_id):
    """这封草稿现在有哪些附件（只读），正文里的图片不算。看的是草稿原文，不靠服务器给的目录。"""
    r = _draft(draft_id)
    with _Session() as c:
        old = email.message_from_bytes(_raw(c, r), policy=policy.default)
    part = old.get_body(("html",))
    return [n for n, _ in _files(old, part.get_content() if part is not None else "")[0]]


def _files(m, html, was=""):
    """([(附件名, 内容)], [正文里用到的图片])。was：改之前的正文，那时在正文里、现在不用了的图片，不能变成附件。"""
    cid_of = lambda p: (p.get("Content-ID") or "").strip().strip("<>")
    used = lambda h: [p for p in m.walk() if p.get_content_maintype() == "image" and cid_of(p) and ("cid:" + cid_of(p)) in h]
    pics, old = used(html), used(was)
    return ([(p.get_filename() or "附件", p.get_payload(decode=True) or b"") for p in m.walk()
             if not p.is_multipart() and p not in pics and p not in old and (p.get_filename() or p.get_content_disposition() == "attachment")],
            [(cid_of(p), p.get_filename() or "image.png", p.get_payload(decode=True) or b"") for p in pics])


def delete_draft(draft_id):
    """删掉草稿箱里的一封草稿：先放进「已删除」，放好了才从草稿箱移走，能找回来。"""
    r = _draft(draft_id)
    with _Session() as c:
        try:
            bin_ = _folder(c, "trash")
        except MailError:
            raise MailError("这个邮箱没有「已删除」文件夹，删了找不回来，所以没有删。请在邮箱里自己删")
        _select(c, "drafts")
        typ, d = c.uid("COPY", str(int(r["uid"])), _quote(bin_))
        if typ != "OK":
            raise MailError("没能放进「已删除」，草稿还在草稿箱里：" + _txt(d)[:100])
        _remove_draft(c, r["uid"])


def update_draft(draft_id, subject, html):
    """改主题和正文，收件人、附件、引用关系不变。"""
    edit_draft(draft_id, subject, html)


def edit_draft(draft_id, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
    """在原来那封草稿上改，不给的不动。drop：去掉叫这些名字的附件；add：加上的文件。返回现在的附件名。
    IMAP 不能原地修改：先存新的，确认存好了再移除旧的，编号不变。"""
    got = []
    for f in add:
        with open(f, "rb") as fh:
            got.append((os.path.basename(f), fh.read()))
    r = _draft(draft_id)
    with _Session() as c:
        old = email.message_from_bytes(_raw(c, r), policy=policy.default)
        part = old.get_body(("html", "plain"))
        was = part.get_content() if part is not None else ""
        if part is not None and part.get_content_type() != "text/html":
            was = _html.escape(was).replace("\n", "<br>")
        subject, html = _hdr(old.get("Subject")) if subject is None else subject, was if html is None else html
        files, pics = _files(old, html, was)
        files = [f for f in files if f[0] not in drop] + got
        have = {p[0] for p in pics}
        pics += [p for p in _inline_data(inline) if p[0] not in have]
        ppl = lambda new, k: [a for _, a in _addrs(old, k)] if new is None else new
        msg = _build(_me(), subject, html, ppl(to, "To"), ppl(cc, "Cc"), files=files, inline=pics)
        for k in ("In-Reply-To", "References"):
            if old.get(k):
                msg[k] = re.sub(r"\s+", " ", str(old[k]))
        if old.get("Bcc"):
            msg["Bcc"] = str(old["Bcc"])
        uid = _append(c, "drafts", msg.as_bytes(), r"(\Draft \Seen)")
        _remove_draft(c, r["uid"])
        with _DB() as d:
            d.execute("DELETE FROM msgs WHERE folder='drafts' AND uid=?", (uid,))
            d.execute("UPDATE msgs SET uid=?, mid=?, subject=?, body=NULL, html=NULL WHERE id=?", (uid, str(msg["Message-ID"]), subject, r["id"]))
            x = next(_records(_uid_fetch_head(c, uid)), None)
            if x:
                _store(d, "drafts", x)                     # 正文位置等信息按新的更新，编号不变
    return [n for n, _ in files]


def _uid_fetch_head(c, uid):
    _select(c, "drafts")
    return _uid(c, "FETCH", str(uid), f"(UID FLAGS INTERNALDATE BODYSTRUCTURE {_HEAD})")


# ---------------- 发送（只有两条路） ----------------
UNSURE = "发送途中连接断了，不确定发出去没有。先到「已发送」里看一下，没有再重发"


def send_confirmed_draft(draft_id):
    """发送一封草稿。只能由 compose.send_confirm（你二次确认后）或 compose.send_auto（你单独打开了直接发出的自动化）调用。"""
    import inspect
    caller = inspect.stack()[1]
    if not (caller.function in ("send_confirm", "send_auto") and caller.filename.endswith("compose.py")):
        raise SafetyViolation("安全红线拦截：发送只能由「你在界面上确认」或「你打开了直接发出的那条自动化」触发")
    from .engine import log
    m, r = _me(), _draft(draft_id)
    with _Session() as c:
        raw = _raw(c, r)
    msg = email.message_from_bytes(raw, policy=policy.SMTP)
    rcpt = list(dict.fromkeys(a for k in ("To", "Cc", "Bcc") for _, a in _addrs(msg, k)))
    if not rcpt:
        raise MailError("这封草稿没有收件人")
    del msg["Bcc"]
    del msg["Date"]
    msg["Date"] = formatdate(localtime=True)
    bad = _smtp_send(m, rcpt, msg)
    # 到这里邮件已经发出去了：后面的收尾就算失败，也不能报「发送失败」，免得重复发送
    try:
        with _Session() as c:
            mid = str(msg["Message-ID"] or "").strip()
            time.sleep(2)
            _select(c, "sent")
            if not (mid and _search(c, "HEADER", "Message-ID", _quote(mid))):     # 有的邮箱会自动存一份到已发送，没有才自己存
                c.append(_quote(_folder(c, "sent")), r"(\Seen)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            _remove_draft(c, r["uid"])
            if r["ref_id"]:
                o = _row(r["ref_id"])
                _select(c, o["folder"], write=True)
                c.uid("STORE", str(o["uid"]), "+FLAGS.SILENT", r"(\Answered)" if r["ref_kind"] == "reply" else "($Forwarded)")
    except Exception as e:
        log(f"邮件已发出，但整理草稿箱或已发送时出错：{e}")
    return bad


def _smtp_send(m, rcpt, msg):
    """发出去，返回被邮箱拒收的收件人（别的人照常收到）。没发出去、不确定发没发出去，都抛出说清楚的错误。"""
    s = _smtp_open(m)
    try:
        bad = s.sendmail(m["account"], rcpt, msg.as_bytes())
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError("收件人被邮箱拒绝：" + "、".join(e.recipients))
    except (smtplib.SMTPServerDisconnected, OSError) as e:       # 信交到一半断的：服务器可能已经收下了
        if isinstance(e, smtplib.SMTPException) and not isinstance(e, smtplib.SMTPServerDisconnected):
            raise MailError(f"发送没有成功：{reason.why(e)}")
        raise MailError(f"{UNSURE}（{reason.why(e)}）")
    finally:
        try:
            s.quit()
        except Exception:
            pass
    if bad:                                                # 部分收件人没收到：要告诉用户，但不能当成全部失败
        from .engine import log
        log("这些收件人被邮箱拒绝，没有发到：" + "、".join(bad))
    return list(bad)


def send_to_self(account, subject, html_body):
    """发给自己（每日总结）。收件人锁死为当前账号。"""
    m = _me()
    if not m["account"] or (account or "").strip().lower() != m["account"]:
        raise SafetyViolation("安全红线拦截：只能发给你自己")
    _smtp_send(m, [m["account"]], _build(m, subject, html_body, [m["account"]]))
    return {"to": m["account"], "via": "邮箱"}


# ---------------- 账号、签名 ----------------
def outlook_running():
    """邮箱是否可以用（对应 Outlook 是否打开）。"""
    return bool(conf().get("password"))


def list_accounts():
    m = conf()
    return [{"name": m["account"], "email": m["account"], "kind": "imap", "supported": True}] if m.get("password") else []


def detect_ids(account):
    return {"sent_folder_id": SENT, "calendar_id": CALENDAR}


def list_contacts():
    return []


def signature_html(name=""):
    s = (conf().get("signature") or "").strip()
    return "<br>" + _html.escape(s).replace("\n", "<br>") if s else ""


# ---------------- 日历（存在本机） ----------------
def create_event(calendar_id, subject, start, minutes=30, notes="", reminder_minutes=1440):
    end = start + dt.timedelta(minutes=minutes)
    remind = start - dt.timedelta(minutes=int(reminder_minutes))
    with _DB() as d:
        return str(d.execute("INSERT INTO events(subject, start, end, notes, remind, told) VALUES(?,?,?,?,?,?)",
                             (subject, start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"), notes,
                              remind.isoformat(timespec="seconds"), int(end < dt.datetime.now()))).lastrowid)


def set_event_subject(event_id, subject):
    with _DB() as d:
        d.execute("UPDATE events SET subject=? WHERE id=?", (subject, int(event_id)))


def set_event_time(event_id, start, minutes=30):
    with _DB() as d:
        r = d.execute("SELECT start, remind FROM events WHERE id=?", (int(event_id),)).fetchone()
        if r:
            lead = dt.datetime.fromisoformat(r["start"]) - dt.datetime.fromisoformat(r["remind"])
            d.execute("UPDATE events SET start=?, end=?, remind=?, told=0 WHERE id=?",
                      (start.isoformat(timespec="seconds"), (start + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds"),
                       (start - lead).isoformat(timespec="seconds"), int(event_id)))


def fetch_calendar(calendar_id, start, end):
    with _DB() as d:
        rows = d.execute("SELECT * FROM events WHERE start>=? AND start<=? ORDER BY start", (start.isoformat(), end.isoformat())).fetchall()
    return [{"id": str(r["id"]), "subject": r["subject"], "start": r["start"], "end": r["end"], "location": "", "all_day": False,
             "recurring": False, "organizer": "", "ical": "", "content": r["notes"] or ""} for r in rows]


def due_reminders():
    """到了提醒时间、还没提醒过的日程（每条只给一次）。"""
    now = dt.datetime.now().isoformat(timespec="seconds")
    with _DB() as d:
        rows = [dict(r) for r in d.execute("SELECT * FROM events WHERE told=0 AND remind<=? ORDER BY start", (now,))]
        d.executemany("UPDATE events SET told=1 WHERE id=?", [(r["id"],) for r in rows])
    return [r for r in rows if r["end"] >= now and not re.match(r"\[(已完成|已删除)\]", r["subject"])]
