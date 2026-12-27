"""几个邮箱一起用：不能回错邮箱，邮件不能串，一个出错不影响别的，授权码不能到页面上。
演示邮箱走一遍全流程，再用两台本机的假 IMAP / SMTP 服务器走一遍真的收发。不联网。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import email
import json
import os
import re
import socketserver
import sys
import tempfile
import threading
import unittest
from email.message import EmailMessage
from email.utils import format_datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import accounts, compose, defaults, demobox, engine, forward, imapbox, library, llm, mail, newmail, outlook, outwin, web  # noqa: E402

A, B = "me@demo.test", "home@demo.test"


# ---------------- 假的邮件服务器 ----------------
class Mailbox:
    """一台邮件服务器，只有一个账号。IMAP 和 SMTP 各占一个端口。"""

    def __init__(self, user, pwd):
        self.user, self.pwd, self.n, self.sent, self.down, self.logins = user, pwd, 0, [], False, 0
        self.box = {"INBOX": {}, "Sent": {}, "Drafts": {}, "Trash": {}}
        srv = type("S", (socketserver.ThreadingTCPServer,), {"daemon_threads": True, "allow_reuse_address": True})
        self.imap = srv(("127.0.0.1", 0), type("I", (_Imap,), {"mb": self}))
        self.smtp = srv(("127.0.0.1", 0), type("P", (_Smtp,), {"mb": self}))
        for s in (self.imap, self.smtp):
            threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def put(self, folder, raw, flags=""):
        self.n += 1
        self.box[folder][self.n] = [raw, set(flags.split())]

    def arrive(self, subject, body, frm="tang@test.cn", to=None):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = frm, to or self.user, subject, f"<{self.n}.{id(self)}@test.cn>"
        m["Date"] = format_datetime(dt.datetime.now().astimezone() - dt.timedelta(minutes=30))
        m.set_content(body)
        self.put("INBOX", m.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    def conf(self):
        return {"kind": "imap", "preset": "custom", "user": self.user, "login": self.user, "password": self.pwd, "imap_host": "127.0.0.1", "imap_port": self.imap.server_address[1],
                "smtp_host": "127.0.0.1", "smtp_port": self.smtp.server_address[1]}

    def stop(self):
        for s in (self.imap, self.smtp):
            s.shutdown()
            s.server_close()


def _struct(p):
    if p.is_multipart():
        return "(" + "".join(_struct(x) for x in p.get_payload()) + f' "{p.get_content_subtype()}" NIL NIL NIL)'
    body = p.get_payload().encode()
    tail = f" {body.count(b'1')}" if p.get_content_maintype() == "text" else ""
    return f'("{p.get_content_maintype()}" "{p.get_content_subtype()}" ("charset" "{p.get_content_charset() or "utf-8"}") NIL NIL "{p.get("Content-Transfer-Encoding") or "7bit"}" {len(body)}{tail} NIL NIL NIL)'


class _Imap(socketserver.StreamRequestHandler):
    def handle(self):
        mb, cur = self.mb, None
        say = lambda s: self.wfile.write(s if isinstance(s, bytes) else s.encode() + b"\r\n")
        say("* OK hi")
        while True:
            line = self.rfile.readline()
            if not line or mb.down:
                return
            lit = b""
            m = re.search(rb"\{(\d+)\}\r\n$", line)
            if m:
                say("+ go")
                lit = self.rfile.read(int(m[1]))
                self.rfile.readline()
            tag, _, rest = line.decode().strip().partition(" ")
            cmd, _, arg = rest.partition(" ")
            cmd = cmd.upper()
            if cmd == "UID":
                cmd, _, arg = arg.partition(" ")
                cmd = cmd.upper()
            if cmd == "CAPABILITY":
                say("* CAPABILITY IMAP4rev1 UIDPLUS")
            elif cmd == "LOGIN":
                mb.logins += 1
                if arg.replace('"', "") != f"{mb.user} {mb.pwd}":
                    say(f"{tag} NO bad password")
                    continue
            elif cmd == "LIST":
                for f in mb.box:
                    say(f'* LIST ({ {"Sent": chr(92) + "Sent", "Drafts": chr(92) + "Drafts"}.get(f, "")}) "/" "{f}"')
            elif cmd in ("SELECT", "EXAMINE"):
                cur = mb.box[arg.strip('"')]
                say(f"* {len(cur)} EXISTS")
                say("* OK [UIDVALIDITY 7] ok")
            elif cmd == "SEARCH":
                w = re.search(r'Message-ID "?([^"]+)"?$', arg, re.I)
                hit = [u for u, (raw, _) in cur.items() if not w or w[1].encode() in raw]
                say("* SEARCH " + " ".join(map(str, hit)))
            elif cmd == "APPEND":
                f = re.match(r'"?(\w+)"? \(?([^)]*)\)?', arg)
                mb.put(f[1], lit, f[2])
            elif cmd == "STORE":
                u, op, fl = arg.split(" ", 2)
                s = cur[int(u)][1]
                (s.update if op[0] == "+" else s.difference_update)(fl.strip("()").split())
            elif cmd == "COPY":
                u, f = arg.split(" ", 1)
                if f.strip('"') not in mb.box:
                    say(f"{tag} NO no such mailbox")
                    continue
                mb.put(f.strip('"'), cur[int(u)][0], " ".join(cur[int(u)][1]))
            elif cmd == "EXPUNGE":
                for u in [u for u, x in cur.items() if "\\Deleted" in x[1]]:
                    del cur[u]
            elif cmd == "FETCH":
                ids, want = arg.split(" ", 1)
                for u in map(int, ids.split(",")):
                    if u not in cur:
                        continue
                    raw, flags = cur[u]
                    msg, out = email.message_from_bytes(raw), f"UID {u}".encode()
                    if "FLAGS" in want:
                        out += f" FLAGS ({' '.join(flags)})".encode()
                    if "INTERNALDATE" in want:
                        out += b' INTERNALDATE "' + dt.datetime.now().astimezone().strftime("%d-%b-%Y %H:%M:%S %z").encode() + b'"'
                    if "BODYSTRUCTURE" in want:
                        out += b" BODYSTRUCTURE " + _struct(msg).encode()
                    for sec in re.findall(r"BODY\.PEEK\[([^\]]*)\]", want):
                        part = msg
                        if sec.startswith("HEADER"):
                            data = raw.split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                        elif not sec:
                            data = raw
                        else:
                            for n in sec.split("."):
                                part = part.get_payload()[int(n) - 1] if part.is_multipart() else part
                            data = part.get_payload().encode()
                        out += f" BODY[{sec}] {{{len(data)}}}\r\n".encode() + data
                    say(b"* 1 FETCH (" + out + b")\r\n")
            say(f"{tag} OK done")
            if cmd == "LOGOUT":
                return


class _Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        say = lambda s: self.wfile.write(s.encode() + b"\r\n")
        say("220 hi")
        frm = None
        while True:
            line = self.rfile.readline().decode().strip()
            up = line.upper()
            if not line or up == "QUIT":
                return say("221 bye")
            if up.startswith("EHLO"):
                say("250-hi")
                say("250 AUTH PLAIN")
            elif up.startswith("AUTH"):
                say("235 ok")
            elif up.startswith("MAIL"):
                frm = re.search(r"<(.*?)>", line)[1]
                say("250 ok")
            elif up == "DATA":
                say("354 go")
                data = b""
                while not data.endswith(b"\r\n.\r\n"):
                    data += self.rfile.readline()
                self.mb.sent.append((frm, data))
                say("250 ok")
            else:
                say("250 ok")


# ---------------- 公用 ----------------
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory()
        h = self.tmp.name
        d = os.path.join(h, "data")
        os.makedirs(d)
        for p in (mock.patch.multiple(engine, HOME=h, DATA=d, CONFIG=os.path.join(h, "config.json"), STATE=os.path.join(d, "state.json"), LOG=os.path.join(d, "run.log")),
                  mock.patch.object(llm, "_post", mock.Mock(side_effect=AssertionError("检查时不允许联网"))), mock.patch("time.sleep"),
                  mock.patch.object(web, "_library_bg", lambda *a: None), mock.patch.object(web, "_bg", lambda f, *a, **k: None),
                  mock.patch.object(web, "_sync_bg", lambda *a, **k: True),          # 后台不自己同步：检查里自己调 scan，不然两边抢，慢的电脑上收不到信
                  mock.patch.object(engine, "notify", lambda *a, **k: None, create=True),
                  mock.patch.object(library, "_conn", library._conn)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: (accounts.ERR.clear(), engine.SCAN_STATUS.update(running=False, last_error=""), web._BOX_CACHE.clear(), imapbox._conns.clear(), imapbox._ready.clear()))
        accounts._raw.update(sig=None, cfg={})
        engine._TRIED.clear()

    def tearDown(self):
        for x in imapbox._conns.values():
            imapbox._drop(x)
        try:
            self.tmp.cleanup()
        except OSError:                       # Windows 上数据库文件可能还没放开
            pass

    def cfg(self):
        return engine.load_config()

    def msg(self, word):
        return next(m for m in engine.load_state()["messages"].values() if word in m["subject"])

    def reply(self, m, **k):
        return compose.save(m["id"], dict({"action": "reply", "to": [m["sender"]], "cc": [], "subject": "回复：" + m["subject"], "body": "收到"}, **k))


def put(acc, *mails):
    """往演示邮箱里放几封信。"""
    with mail.using({"account": acc, "mail": {"kind": "demo"}, "_box": "x"}), demobox._Box() as d:
        for subject, sender in mails:
            i = demobox._new(d)
            d["mails"][i] = {"id": i, "time": (dt.datetime.now() - dt.timedelta(minutes=9)).isoformat(timespec="seconds"), "subject": subject, "sender": sender, "sender_name": sender.split("@")[0],
                             "conversation": subject, "to": [acc], "cc": [], "body": f"请你在明天下班前把{subject}发给我。", "attachments": [], "files": [], "replied": False, "forwarded": False, "flag": "not flagged", "late": False}


def drafts(acc, folder="drafts"):
    with mail.using({"account": acc, "mail": {"kind": "demo"}, "_box": "x"}):
        return list(demobox._load()[folder].values())


class 两个邮箱(Base):
    def setUp(self):
        super().setUp()
        engine.save_config(defaults.fill_defaults({"account": A, "my_name": "小明", "setup_done": True, "mail": {"kind": "demo"}, "sent_folder_id": 1, "calendar_id": 1, "signature_text": "公司签名"}))
        put(A, ("公司报表", "boss@corp.test"))
        engine.scan()
        self.old = self.msg("公司报表")["id"]
        put(B, ("物业缴费", "wy@home.test"))

    def add(self, **k):
        self.k = web._p_boxes(dict({"op": "add", "account": B}, **k))["key"]
        engine.SCAN_STATUS["running"] = False
        engine.scan()

    def test_只有一个邮箱时_和以前一样(self):
        c = self.cfg()
        self.assertEqual(accounts.each(c), [c])
        self.assertNotIn("box", self.msg("公司报表"))
        self.assertIs(mail.read_body, demobox.read_body)
        with mock.patch.object(demobox, "iter_new", side_effect=RuntimeError("连不上")), self.assertRaises(RuntimeError):
            engine.scan()

    def test_正在用Outlook时来信_只收信_停下来马上核对状态(self):
        n, real, use = [], demobox.message_states, [True]
        with mock.patch.object(demobox, "message_states", lambda ids: (n.append(1), real(ids))[1]), mock.patch.object(mail, "in_use", lambda: use[0]):
            put(A, ("库存明细", "li@corp.test"))
            with mock.patch.object(mail, "tells", lambda: True), mock.patch.object(engine, "_marks", lambda c: {"a": {"sent": 1, "inbox": 1}}):
                self.assertEqual((engine.scan(auto=True)["new"], len(n)), (1, 0))
                self.assertTrue(self.msg("库存明细")["todo_id"])           # 收信、生成待办照常
                self.assertFalse(engine.touched(self.cfg()))
                use[0] = False
                self.assertTrue(engine.touched(self.cfg()))
                with mail.using(None):
                    d = demobox._Box()
                    with d as x:
                        next(m for m in x["mails"].values() if m["subject"] == "库存明细")["replied"] = True
                engine.refresh_status()                                   # 你回复了：待办马上变
                self.assertEqual((len(n), engine.load_state()["todos"][self.msg("库存明细")["todo_id"]]["status"]), (1, "suspected"))
                self.assertFalse(engine.touched(self.cfg()))
            self.assertFalse(engine.touched(self.cfg()))                  # 看不出变动的（Mac）：没有推迟过就不用补
            use[0] = True
            engine.scan(auto=True)
            self.assertEqual((len(n), engine.touched(self.cfg())), (1, False))      # 正在用：先不核对
            use[0] = False
            self.assertTrue(engine.touched(self.cfg()))                   # 停下来就补上
            engine.refresh_status()
            self.assertEqual((len(n), engine.touched(self.cfg())), (2, False))
            use[0] = True
            engine.scan(auto=True)
            with mock.patch.object(engine.time, "time", lambda t=engine.time.time(): t + 601):
                self.assertTrue(engine.touched(self.cfg()))               # 一直在用：最多等十分钟
            engine.scan()                                                 # 自己点的同步：不等
            self.assertEqual(len(n), 3)

    def test_加邮箱_旧数据留着_新邮件标明来自哪个(self):
        todo = self.msg("公司报表")["todo_id"]
        self.add()
        a, b = self.msg("公司报表"), self.msg("物业缴费")
        self.assertEqual((a["id"], a["todo_id"]), (self.old, todo))
        self.assertEqual((a["box"], b["box"]), (engine.account_key(self.cfg()), self.k))
        self.assertTrue(b["to_me"])                                   # 按收到它的邮箱判断是不是发给我
        self.assertEqual(b["category"], "todo")
        d = web.api_data()
        self.assertEqual([x["account"] for x in d["boxes"]], [A, B])
        self.assertNotIn("password", json.dumps(d["boxes"]))
        self.assertIn("明天", mail.read_body(b["id"]))
        self.assertEqual({k: v["flag"] for k, v in mail.message_states([a["id"], b["id"]]).items()}, {a["id"]: "not flagged", b["id"]: "not flagged"})

    def test_从哪收就从哪回_签名不混用(self):
        self.add()
        self.reply(self.msg("物业缴费"))
        self.assertEqual((len(drafts(A)), len(drafts(B))), (0, 1))
        self.assertNotIn("公司签名", drafts(B)[0]["html"])
        self.assertEqual(drafts(B)[0]["sender"], B)
        self.reply(self.msg("公司报表"))
        self.assertEqual((len(drafts(A)), len(drafts(B))), (1, 1))
        self.assertIn("公司签名", drafts(A)[0]["html"])
        self.assertEqual(compose.start(self.msg("物业缴费")["id"])["from_box"]["account"], B)

    def test_回信不会发给自己的另一个邮箱(self):
        self.add()
        self.reply(self.msg("物业缴费"), cc=[A, "third@x.test"])
        self.assertEqual(drafts(B)[0]["cc"], ["third@x.test"])

    def test_底层再拦一道_不能用别的邮箱回(self):
        self.add()
        with self.assertRaises(mail.SafetyViolation):
            mail.create_draft("回复", "x", ["a@b.test"], account=A, ref=(self.msg("物业缴费")["id"], "reply"))
        with self.assertRaises(mail.SafetyViolation):
            mail.create_draft("新", "x", ["a@b.test"], account="other@x.test")
        with self.assertRaises(accounts.Gone):
            mail.read_body("99999999999999")
        self.assertEqual(drafts(A) + drafts(B), [])

    def test_确认后从草稿所在的邮箱发出(self):
        self.add()
        c = self.cfg()
        c["allow_send_after_confirm"] = True
        engine.save_config(c)
        self.reply(self.msg("物业缴费"))
        i = drafts(B)[0]["id"]
        p = compose.send_prepare(i)
        self.assertEqual(p["from"], B)
        compose.send_confirm(i, p["token"])
        self.assertEqual((len(drafts(A, "sent")), len(drafts(B, "sent"))), (0, 1))
        with self.assertRaises(mail.SafetyViolation), mail.for_draft(i):       # 红线还在：别处不能发
            mail.send_confirmed_draft(i)

    def test_写新邮件_默认邮箱_也可以选(self):
        self.add()
        d = {"mode": "one", "to": ["x@y.test"], "cc": [], "subject": "你好", "body": "正文"}
        newmail.save(d)
        newmail.save(dict(d, box=self.k))
        self.assertEqual((len(drafts(A)), len(drafts(B))), (1, 1))
        with self.assertRaises(ValueError):
            newmail.save(dict(d, box="nope"))

    def test_一个出错_别的照收_并且写明(self):
        self.add()
        real = demobox.iter_new

        def one_bad(*a, **k):
            if demobox._me() == A:
                raise RuntimeError("密码过期")
            return real(*a, **k)
        put(A, ("公司第二封", "boss@corp.test"))
        put(B, ("物业第二封", "wy@home.test"))
        with mock.patch.object(demobox, "iter_new", one_bad):
            engine.scan()
        self.msg("物业第二封")
        with self.assertRaises(StopIteration):
            self.msg("公司第二封")
        self.assertIn("密码过期", {x["account"]: x["error"] for x in accounts.view(self.cfg())}[A])
        self.assertIn("密码过期", engine.SCAN_STATUS["last_error"])
        engine.scan()                                                   # 好了以后补上，提示也消失
        self.msg("公司第二封")
        self.assertEqual([x["error"] for x in accounts.view(self.cfg())], ["", ""])
        with mock.patch.object(demobox, "iter_new", side_effect=RuntimeError("断网")), self.assertRaises(RuntimeError):
            engine.scan()                                               # 全都没收成才算失败

    def test_一个邮箱读不到_它的待办不当成已删除(self):
        self.add()
        real = demobox.message_states
        with mock.patch.object(demobox, "message_states", lambda ids: {} if demobox._me() == B else real(ids)):
            engine.sync_flags()
        st = engine.load_state()
        self.assertEqual(st["todos"][self.msg("物业缴费")["todo_id"]]["status"], "open")

    def test_已发送和草稿箱_合在一起_少了要说(self):
        self.add()
        self.reply(self.msg("物业缴费"))
        self.reply(self.msg("公司报表"))
        r = web.api_box("drafts", force=True)
        self.assertEqual({x["box"] for x in r["result"]}, {engine.account_key(self.cfg()), self.k})
        self.assertEqual(r["warn"], "")
        real = demobox.list_drafts
        with mock.patch.object(demobox, "list_drafts", lambda a: real(a) if a == A else (_ for _ in ()).throw(RuntimeError("超时"))):
            r = web.api_box("drafts", force=True)
        self.assertEqual(len(r["result"]), 2)                               # 没读到的先显示上次的，同时写明
        self.assertIn("超时", r["warn"])

    def test_停用_不再收_还能看和回(self):
        self.add()
        web._p_boxes({"op": "set", "key": self.k, "on": False})
        put(B, ("停用后来的", "wy@home.test"))
        engine.scan()
        with self.assertRaises(StopIteration):
            self.msg("停用后来的")
        m = self.msg("物业缴费")
        self.assertIn("明天", mail.read_body(m["id"]))
        self.reply(m)
        self.assertEqual(len(drafts(B)), 1)
        web._p_boxes({"op": "set", "key": self.k, "on": True})
        engine.scan()
        self.msg("停用后来的")

    def test_移除_记录留着_不会从别的邮箱回(self):
        self.add()
        web._p_boxes({"op": "remove", "key": self.k})
        self.assertFalse(accounts.many(self.cfg()))
        m = self.msg("物业缴费")
        engine.sync_flags()
        self.assertEqual(engine.load_state()["todos"][m["todo_id"]]["status"], "open")
        with self.assertRaises(Exception):
            self.reply(m)
        with self.assertRaises(Exception):
            forward.create(m["id"], [{"group": "", "to": ["x@y.test"], "cc": [], "subject": "转", "body": "x", "files": []}])
        self.assertEqual(drafts(A), [])
        self.add()                                                       # 加回来又能回
        self.reply(self.msg("物业缴费"))
        self.assertEqual(len(drafts(B)), 1)

    def test_换默认邮箱_记录和签名跟着各自的邮箱(self):
        self.add()
        web._p_boxes({"op": "set", "key": self.k, "signature": "家里签名"})
        web._p_boxes({"op": "main", "key": self.k})
        c = self.cfg()
        self.assertEqual((c["account"], c["boxes"][0]["account"], c["signature_text"], c["boxes"][0]["signature"]), (B, A, "家里签名", "公司签名"))
        self.reply(self.msg("公司报表"))
        self.assertEqual((len(drafts(A)), len(drafts(B))), (1, 0))
        self.assertIn("公司签名", drafts(A)[0]["html"])
        n = len(engine.load_state()["messages"])
        engine.scan()
        self.assertEqual(len(engine.load_state()["messages"]), n)          # 不会重新收一遍
        with self.assertRaises(ValueError):
            web._p_boxes({"op": "remove", "key": self.k})                 # 默认的不能直接移除、停用
        with self.assertRaises(ValueError):
            web._p_boxes({"op": "set", "key": self.k, "on": False})

    def test_同一个邮箱不能加两次(self):
        self.add()
        with self.assertRaises(ValueError):
            web._p_boxes({"op": "add", "account": A})
        self.add()                                                       # 再加一次已有的：只是更新
        self.assertEqual(len(self.cfg()["boxes"]), 1)

    def test_单个邮箱的设置不能存成全部设置(self):
        self.add()
        with self.assertRaises(ValueError):
            engine.save_config(accounts.each()[1])


class 编号(unittest.TestCase):
    C = {"account": "a@x.test", "mail": {"kind": "outlook"}, "boxes": [{"account": "b@163.com", "mail": {"kind": "imap"}}, {"account": "c@qq.com", "mail": {"kind": "imap"}}]}

    def test_各家的编号不重叠(self):
        for win, mine in ((False, 12345), (True, outwin.base("a@x.test") + 7)):             # 两种系统都要说清楚，在哪台电脑上跑结果都一样
            with mock.patch.object(mail.osutil, "WIN", win), mock.patch.object(mail.osutil, "MAC", not win):
                for acc, i in (("a@x.test", mine), ("b@163.com", imapbox.base("b@163.com") + 7), ("c@qq.com", imapbox.base("c@qq.com") + 7)):
                    self.assertEqual((accounts.owner(i, self.C) or {}).get("account"), acc)
        self.assertFalse(outlook.owns("", imapbox.base("b@163.com")))
        self.assertFalse(imapbox.owns("b@163.com", outwin.base("b@163.com")))
        self.assertTrue(outwin.owns("A@x.test", outwin.base("a@x.test") + 1))

    def test_认不出的不猜(self):
        self.assertIsNone(accounts.owner(imapbox.base("nobody@z.test") + 1, self.C))
        with self.assertRaises(accounts.Gone):
            accounts.of_message(imapbox.base("nobody@z.test") + 1, self.C, {})

    def test_操作里换了线程_仍对着原来的邮箱(self):
        src = open(outwin.__file__, encoding="utf-8").read()
        self.assertIn('"box": accounts.current()', src)
        self.assertIn('with accounts.using(job["box"])', src)

    def test_统一入口每个函数都分到了该去的邮箱(self):
        """后端新加一个按编号操作的函数，要写进 mail.ONE / MANY，不然会问到默认邮箱去。"""
        import inspect
        miss = []
        for n, f in inspect.getmembers(imapbox, inspect.isfunction):
            p = list(inspect.signature(f).parameters)
            if not n.startswith("_") and p and p[0] in ("msg_id", "msg_ids", "draft_id", "draft_ids", "event_id") and n not in mail.ONE | mail.MANY | {"send_confirmed_draft"}:
                miss.append(n)
        self.assertEqual(miss, [])


class 真的收发(Base):
    def setUp(self):
        super().setUp()
        self.s1, self.s2 = Mailbox("work@corp.test", "pw" + "-one"), Mailbox("life@home.test", "pw" + "-two")
        self.addCleanup(self.s1.stop)
        self.addCleanup(self.s2.stop)
        self.s1.arrive("季度预算", "请你在明天下班前把季度预算发给我。")
        self.s2.arrive("水电账单", "请你在明天下班前把水电账单付掉。")
        engine.save_config(defaults.fill_defaults({"account": self.s1.user, "my_name": "小明", "setup_done": True, "mail": self.s1.conf(), "sent_folder_id": imapbox.SENT, "calendar_id": imapbox.CALENDAR,
                                                   "allow_send_after_confirm": True}))
        engine.scan()
        self.k = web._p_boxes({"op": "add", "kind": "imap", "mail": self.s2.conf()})["key"]
        engine.SCAN_STATUS["running"] = False
        engine.scan()

    def test_收进来_回出去_都在各自的服务器(self):
        a, b = self.msg("季度预算"), self.msg("水电账单")
        self.assertNotEqual(a["box"], b["box"])
        self.assertIn("付掉", mail.read_body(b["id"]))
        self.assertIn("发给我", mail.read_body(a["id"]))
        self.reply(b)
        self.assertEqual((len(self.s1.box["Drafts"]), len(self.s2.box["Drafts"])), (0, 1))
        i = web.api_box("drafts", force=True)["result"][0]["id"]
        p = compose.send_prepare(i)
        self.assertEqual((p["from"], p["to"]), (self.s2.user, ["tang@test.cn"]))
        compose.send_confirm(i, p["token"])
        self.assertEqual((len(self.s1.sent), len(self.s2.sent)), (0, 1))
        self.assertEqual(self.s2.sent[0][0], self.s2.user)
        self.assertIn(b"From: ", self.s2.sent[0][1])
        self.assertIn(self.s2.user.encode(), self.s2.sent[0][1])
        self.assertNotIn(self.s1.user.encode(), self.s2.sent[0][1])
        self.assertIn("\\Answered", next(iter(self.s2.box["INBOX"].values()))[1])

    def test_换草稿附件_正文收件人不变_清掉旧草稿(self):
        b = self.msg("水电账单")
        old, new = (os.path.join(self.tmp.name if hasattr(self, "tmp") else tempfile.mkdtemp(), n) for n in ("明细.xlsx", "x"))
        os.makedirs(new, exist_ok=True)
        new = os.path.join(new, "明细.xlsx")                                     # 新旧同名：留下的必须是新的
        for p, t in ((old, b"old"), (new, b"new")):
            with open(p, "wb") as f:
                f.write(t)
        with accounts.using(accounts.of_message(b["id"], engine.load_config())):
            i = imapbox.create_draft("请核对", "<p>第一段<b>加粗</b></p>", ["tang@test.cn"], ["wu@test.cn"], [old])
        self.assertEqual(mail.edit_draft(i, drop=["明细.xlsx"], add=[new]), ["明细.xlsx"])
        box = self.s1.box["Drafts"] or self.s2.box["Drafts"]
        self.assertEqual(len(box), 1)
        m = email.message_from_bytes(next(iter(box.values()))[0], policy=email.policy.default)
        self.assertEqual([p.get_payload(decode=True) for p in m.iter_attachments()], [b"new"])
        self.assertIn("<b>加粗</b>", m.get_body(("html",)).get_content())
        self.assertEqual((m["To"], m["Cc"], mail.draft_info(i)["subject"], mail.draft_files(i)), ("tang@test.cn", "wu@test.cn", "请核对", ["明细.xlsx"]))
        mail.edit_draft(i, "改了", None, ["li@test.cn"], [])                      # 换收件人、去掉抄送，正文和附件不动，编号也不变
        m = email.message_from_bytes(next(iter(box.values()))[0], policy=email.policy.default)
        self.assertEqual((len(box), mail.draft_info(i)["subject"], m["To"], m["Cc"], [p.get_payload(decode=True) for p in m.iter_attachments()], "<b>加粗</b>" in m.get_body(("html",)).get_content()),
                         (1, "改了", "li@test.cn", None, [b"new"], True))
        srv = self.s1 if self.s1.box["Drafts"] else self.s2
        keep = srv.box.pop("Trash")
        for b_ in accounts.each(engine.load_config()):
            imapbox._conns.clear()
        with self.assertRaisesRegex(RuntimeError, "已删除"):                       # 没有「已删除」文件夹：删了找不回来，不删
            mail.delete_draft(i)
        self.assertEqual(len(box), 1)
        srv.box["Trash"] = keep
        imapbox._conns.clear()
        mail.delete_draft(i)
        self.assertEqual((len(box), len(keep), mail.drafts_exist([i])[str(i)]), (0, 1, False))      # 进了「已删除」，能找回来

    def test_正文里的图片去掉了_不会变成附件(self):
        b = self.msg("水电账单")
        p = os.path.join(tempfile.mkdtemp(), "图.png")
        with open(p, "wb") as f:
            f.write(b"x" * 9000)
        with accounts.using(accounts.of_message(b["id"], engine.load_config())):
            i = imapbox.create_draft("请核对", '<p>看图<img src="cid:p1"></p>', ["tang@test.cn"], [], [], inline=[("p1", p)])
        self.assertEqual((mail.draft_files(i), mail.edit_draft(i, html="<p>不要图了</p>"), mail.draft_files(i)), ([], [], []))

    def test_来回读两个邮箱_不反复登录(self):
        n = self.s1.logins, self.s2.logins
        a, b = self.msg("季度预算"), self.msg("水电账单")
        for _ in range(5):
            mail.message_states([a["id"], b["id"]])
        self.assertEqual((self.s1.logins, self.s2.logins), n)

    def test_一台断了_另一台照收(self):
        self.s1.down = True
        self.s1.pwd = "changed"
        self.s2.arrive("又来一封账单", "请你在明天下班前付掉。")
        engine.scan()
        self.msg("又来一封账单")
        self.assertTrue(accounts.view(self.cfg())[0]["error"])

    def test_授权码不会到页面上(self):
        for x in (web.api_data(), accounts.view(self.cfg()), web._p_boxes({"op": "set", "key": self.k, "name": "生活"})):
            s = json.dumps(x, ensure_ascii=False, default=str)
            self.assertNotIn(self.s1.pwd, s)
            self.assertNotIn(self.s2.pwd, s)
        self.assertEqual(accounts.view(self.cfg())[1]["name"], "生活")
        web._p_boxes({"op": "remove", "key": self.k})
        with open(engine.CONFIG, encoding="utf-8") as f:
            self.assertNotIn(self.s2.pwd, f.read())                        # 移除后授权码不留在电脑上

    def test_密码不对_当场说_不加进来(self):
        with self.assertRaises(imapbox.MailError):
            web._p_boxes({"op": "add", "kind": "imap", "mail": dict(self.s2.conf(), user="new@home.test", login="new@home.test")})
        self.assertEqual(len(self.cfg()["boxes"]), 1)


if __name__ == "__main__":
    unittest.main()
