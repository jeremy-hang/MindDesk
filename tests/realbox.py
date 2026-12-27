"""和真的 Outlook（Mac）一样「难伺候」的模拟邮箱，走完整流程的检查用。

以前的检查把邮箱换成了简化的假数据，真出过的问题一个都看不见。这里照着真的来：
- 签名自带一整套 <html><body>；正文是 Word 写的，带条件标记和编号列表；
- 纯文字正文里混着样式代码；草稿里的附件、收件人有时不让在原处换（stiff）；删掉的草稿进 trash；
- 编号不存在就报错；发出去的草稿不再在草稿箱里；附件要真的有那个文件，发出时的内容另存一份。
检查只看 sent：最后发出去的那封信，收件人会看到什么。
"""
import datetime as dt
import html as _html
import io
import os
import re
import sys
from unittest import mock

from mailbot import engine, mail, outlook, quote

ME = "me@test.cn"
SIGN_TEXT = "林一\n渠道协作组\nT：138-0000-0000\nE：me@test.cn"
SIGN = ('<html xmlns:o="urn:schemas-microsoft-com:office:office"><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"><title>标准</title>'
        "<style><!--\np.MsoNormal {margin:0cm; font-size:10.5pt;}\n--></style></head><body lang=\"ZH-CN\" style=\"word-wrap:break-word\"><div class=\"WordSection1\">"
        + "".join(f'<p class="MsoNormal"><span style="font-family:等线">{x}</span></p>' for x in SIGN_TEXT.split("\n")[:-1])
        + '<p class="MsoNormal">E：<a href="mailto:me@test.cn" style="color: rgb(5, 99, 193); margin-top: 0px;">me@test.cn</a></p></div></body></html>')
WORD = ("<html><head><!--[if !mso]><style>v\\:* {behavior:url(#default#VML);}<style><!--\np.MsoNormal {margin:0cm;}\n--></style><![endif]-->"
        "<style><!--\np.MsoNormal {margin:0cm; font-size:11pt;}\n--></style></head><body lang=\"ZH-CN\"><div class=\"WordSection1\">%s</div></body></html>")


def word(text, table=None):
    """照 Word 的写法把几行字写成邮件：「1. 」开头的写成编号列表，带条件标记。"""
    out = ""
    for x in text.split("\n"):
        m = re.match(r"(\d+\. ?)(.*)", x)
        out += (f'<p class="MsoListParagraph"><![if !supportLists]><span>{m[1]}</span><![endif]>{_html.escape(m[2])}</p>' if m
                else f'<p class="MsoNormal"><span lang="EN-US">{_html.escape(x) or "<o:p>&nbsp;</o:p>"}</span></p>')
    if table:
        out += "<table>" + "".join("<tr>" + "".join(f'<td style="border:solid windowtext 1.0pt">{_html.escape(str(c))}</td>' for c in r) + "</tr>" for r in table) + "</table>"
    return WORD % out


def seen(raw):
    """收件人看到的字。独立写的，不用程序里的任何一个整理函数，免得错成一样。"""
    t = re.sub(r"(?is)<(style|script|title)\b.*?</\1\s*>", "", raw or "")
    t = re.sub(r"(?s)<!--.*?-->|<![^>]*>", "", t)
    t = re.sub(r"(?i)<br\b[^>]*>|</(p|div|tr|li|h\d|table)\s*>", "\n", re.sub(r"(?i)</t[dh]\s*>", "\t", t))
    return re.sub(r"\n\s*\n+", "\n", _html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")).strip()


class Box:
    def __init__(self):
        self.mails, self.drafts, self.sent, self.events, self.n = {}, {}, [], {}, 32000
        self.trash, self.stiff = [], False

    def _id(self):
        self.n += 1
        return str(self.n)

    # 造信
    def arrive(self, subject, text, sender=("su@test.cn", "苏晴"), files=(), to=None, cc=(), table=None, when=None, html=None):
        i = self._id()
        raw = html or word(text, table)
        self.mails[i] = {"id": i, "time": (when or dt.datetime.now()).isoformat(timespec="seconds"), "subject": subject, "sender": sender[0], "sender_name": sender[1],
                         "conversation": re.sub(r"^((回复|答复|转发|Re|Fw)[:：]\s*)+", "", subject, flags=re.I), "to": list(to or [ME]), "cc": list(cc), "html": raw,
                         "files": list(files), "replied": False, "forwarded": False, "flag": "not flagged"}
        return i

    def _get(self, i):
        i = str(int(i))
        m = self.mails.get(i) or self.drafts.get(i) or next((x for x in self.sent if x["id"] == i), None)
        if not m:
            raise RuntimeError(f"AppleScript 出错: 47:54: execution error: “Microsoft Outlook”遇到一个错误：不能获得“message id {i}”。 (-1728)")
        return m

    def _plain(self, m):
        """真的 Outlook 会把链接的样式当成字留在纯文字里。"""
        t = re.sub(r'(?i)<a\b[^>]*\bstyle="([^"]*)"[^>]*>', lambda x: f"&lt;{x[1]}&gt;", m["html"])
        return getattr(outlook, "plain", str)(seen(t))

    def _view(self, m, most=3000, body=True):
        return {**{k: m[k] for k in ("id", "time", "subject", "sender", "sender_name", "conversation", "to", "cc", "replied", "forwarded")}, "is_read": True,
                "attachments": [os.path.basename(f) for f in m["files"]], "body": self._plain(m)[:most] if body else ""}

    # 读
    def inbox_expr(self, account):
        return "inbox"

    def _all(self, folder):
        return sorted(self.sent if str(folder).startswith("mail folder id") else self.mails.values(), key=lambda m: m["time"], reverse=True)

    def recent_ids(self, folder, n, start=1):
        return [m["id"] for m in self._all(folder)[start - 1:start - 1 + n]]

    def iter_folder(self, folder, days, max_body=3000, with_body=True, batch=50, known=()):
        cut = (dt.datetime.now() - dt.timedelta(days=days)).isoformat()
        out = [self._view(m, max_body, with_body) for m in self._all(folder) if m["time"] >= cut and m["id"] not in known]
        for i in range(0, len(out), batch):
            yield out[i:i + batch]

    def iter_new(self, folder, known, days, max_body=3000, with_body=True, batch=50):
        return self.iter_folder(folder, days, max_body, with_body, batch, known)

    def fetch_sent(self, folder, days):
        return [m for b in self.iter_folder("mail folder id 1", days) for m in b]

    def read_body(self, i, max_len=6000):
        return self._plain(self._get(i))[:max_len]

    def read_html(self, i):
        return self._get(i)["html"]

    def get_recipients(self, i):
        return list(self._get(i)["to"]), list(self._get(i)["cc"])

    def header_people(self, i):
        m = self._get(i)
        return [("", e) for e in m["to"]], [("", e) for e in m["cc"]]

    def message_class(self, i):
        return "incoming message"

    def inline_images(self, i, cids, dest):
        return {}

    def save_attachments(self, i, dest):
        os.makedirs(dest, exist_ok=True)
        out = []
        for f in self._get(i)["files"]:
            p = os.path.join(dest, os.path.basename(f))
            with open(f, "rb") as a, open(p, "wb") as b:
                b.write(a.read())
            out.append(p)
        return out

    def message_states(self, ids):
        return {str(i): {"replied": m["replied"], "forwarded": m["forwarded"], "folder": "INBOX", "deleted": False, "flag": m["flag"]} for i in ids for m in [self.mails.get(str(i))] if m}

    def message_flags(self, ids):
        return {k: (v["replied"], v["forwarded"]) for k, v in self.message_states(ids).items()}

    def set_flag(self, i, state):
        self._get(i)["flag"] = state

    def set_category(self, i, category, on=True):
        pass

    # 写
    def create_draft(self, subject, html, to, cc=None, attachments=None, account=None, ref=None, inline=None):
        if "cid:" in html:
            html = quote.place_holder(html, {c: os.path.basename(p) for c, p in inline or []})
        i, files = self._id(), list(attachments or [])
        for f in files:                                    # 真的 Outlook 在这一刻把文件读进草稿里
            if not os.path.isabs(f) or not os.path.exists(f):
                raise RuntimeError(f"AppleScript 出错: 不能获得文件 {f}")
        self.drafts[i] = {"id": i, "time": dt.datetime.now().isoformat(timespec="seconds"), "subject": subject, "html": html, "to": [x.lower() for x in to or []], "cc": [x.lower() for x in cc or []],
                          "sender": ME, "sender_name": "林一", "conversation": subject, "files": files, "bytes": {os.path.basename(f): open(f, "rb").read() for f in files}, "ref": ref,
                          "replied": False, "forwarded": False, "flag": "not flagged"}
        return i

    def _draft(self, i):
        if str(int(i)) not in self.drafts:
            raise RuntimeError(f"AppleScript 出错: 不能获得“outgoing message id {i}”。 (-1728)")
        return self.drafts[str(int(i))]

    def update_draft(self, i, subject, html):
        self._draft(i).update(subject=subject, html=html)

    def draft_files(self, i):
        return [os.path.basename(f) for f in self._draft(i)["files"]]

    def edit_draft(self, i, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
        d = self._draft(i)
        if self.stiff:                                     # 真的 Outlook 有时不让在原处换附件、收件人
            raise mail.NotInPlace("Outlook 没有换成")
        if html is not None and "cid:" in html:
            html = quote.place_holder(html, {c: os.path.basename(p) for c, p in inline or []})
        d.update({k: v for k, v in (("subject", subject), ("html", html), ("to", to and [x.lower() for x in to]), ("cc", cc and [x.lower() for x in cc])) if v is not None})
        d["files"] = [f for f in d["files"] if os.path.basename(f) not in drop] + list(add)
        d["bytes"] = {**{k: v for k, v in d["bytes"].items() if k not in drop}, **{os.path.basename(f): open(f, "rb").read() for f in add}}
        return self.draft_files(i)

    def delete_draft(self, i):
        d = self._draft(i)
        self.trash.append(self.drafts.pop(d["id"]))

    def list_drafts(self, account, limit=200):
        return [{**{k: m[k] for k in ("id", "time", "subject", "to", "cc")}, "attachments": self.draft_files(m["id"])} for m in sorted(self.drafts.values(), key=lambda m: m["time"], reverse=True)][:limit]

    def drafts_exist(self, ids):
        return {str(i): str(i) in self.drafts for i in ids}

    def draft_info(self, i):
        m = self._draft(i)
        return {"draft_id": str(i), "subject": m["subject"], "to": list(m["to"]), "cc": list(m["cc"])}

    def send_confirmed_draft(self, i):
        import inspect
        c = inspect.stack()[1]
        if not (c.function in ("send_confirm", "send_auto") and c.filename.endswith("compose.py")):
            raise mail.SafetyViolation("安全红线拦截")
        m = self.drafts.pop(self._draft(i)["id"])
        m["time"] = dt.datetime.now().isoformat(timespec="seconds")
        self.sent.append(m)
        if m.get("ref") and str(m["ref"][0]) in self.mails:
            self.mails[str(m["ref"][0])]["replied" if m["ref"][1] == "reply" else "forwarded"] = True

    def send_to_self(self, account, subject, html_body):
        return {"to": ME, "via": "outlook"}

    # 其他
    def outlook_running(self):
        return True

    def owns(self, account, i):
        return True

    def list_accounts(self):
        return [{"name": ME, "email": ME, "kind": "exchange", "supported": True}]

    def detect_ids(self, account):
        return {"sent_folder_id": 1, "calendar_id": 1}

    def list_contacts(self):
        return []

    def signature_html(self, name=""):
        return SIGN if name else ""

    def fetch_calendar(self, *a):
        return []

    def due_reminders(self):
        return []

    def notify(self, *a, **k):
        pass

    def create_event(self, *a, **k):
        return self._id()

    def set_event_subject(self, *a):
        pass

    set_event_time = set_event_subject


def book(raw):
    import openpyxl
    return openpyxl.load_workbook(io.BytesIO(raw), data_only=True)


def install(case):
    """这份检查里，邮箱换成一个新的模拟 Outlook。"""
    b = Box()
    for o, n, f in ((mail, "backend", lambda cfg=None: b), (mail, "kind", lambda cfg=None: "outlook"), (engine.osutil if hasattr(engine, "osutil") else mail.osutil, "notify", lambda *a, **k: None)):
        p = mock.patch.object(o, n, f)
        p.start()
        case.addCleanup(p.stop)
    return b


def wrong(m, sign=SIGN_TEXT):
    """一封发出去的信有哪些不对。空的就是没问题。这是每个流程最后都要过的一关。"""
    out, t = [], seen(m["html"])
    mine = re.split(r"(?m)^\s*发件人[:：]", t)[0]                    # 自己写的部分，不含下面引用的原邮件
    flat = lambda s: re.sub(r"\s", "", s)
    n = flat(mine).count(flat(sign))
    if n != 1:
        out.append(f"签名出现了 {n} 遍")
    said = flat(mine).replace(flat(sign), "")
    if len(said) < 4:
        out.append("除了签名没有正文")
    for x in re.findall(r"【[^】]*】|\{[^{}\n]{1,20}\}|\bNone\b|\bundefined\b|<[^>\n]{2,60}:[^>\n]*>", mine + "\n" + m["subject"]):
        out.append(f"有没填的或不该出现的字：{x}")
    if not m["to"]:
        out.append("没有收件人")
    if set(m["to"]) & set(m["cc"]):
        out.append("同一个人既是收件人又是抄送")
    if ME in m["to"] + m["cc"]:
        out.append("发给了自己")
    if not m["subject"].strip():
        out.append("没有主题")
    if len(set(m["bytes"])) != len(m["files"]):
        out.append("附件重名")
    return out


if __name__ == "__main__":
    sys.exit("这是给别的检查用的，不能单独跑")
