"""Windows 上读 Outlook 经典版（outwin.py）：用一套模拟的 Outlook 逐项核对，Mac 上也能跑；
在 Windows 上另外用系统自带的 COM 对象核对真实的连接、时间和拦截。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import agenda, engine, mail, osutil, outwin  # noqa: E402

NOW = dt.datetime.now().replace(microsecond=0)


class O:
    """模拟一个 Outlook 对象。"""
    _oleobj_ = None

    def __init__(self, **k):
        self.__dict__.update(k)


class Props(O):
    def GetProperty(self, n):
        if n not in self.d:
            raise RuntimeError("没有这个属性")
        return self.d[n]

    def SetProperty(self, n, v):
        self.d[n] = v


class List(O):
    """从 1 开始数的集合。"""
    def __init__(self, xs=(), make=None):
        self.xs, self.make = list(xs), make

    @property
    def Count(self):
        return len(self.xs)

    def Item(self, i):
        if isinstance(i, str):
            return next(x for x in self.xs if x.Name == i)
        return self.xs[i - 1]

    def Add(self, *a):
        x = self.make(*a)
        self.xs.append(x)
        if type(x) is O:                                       # 附件、收件人能单独去掉
            x.__dict__["Delete"] = lambda: self.xs.remove(x)
        return x

    def ResolveAll(self):
        return True

    def Sort(self, *a):
        pass

    def Restrict(self, flt):
        self.flt = flt
        m = re.search(r"= '(<.*>)'$", flt)
        got = [x for x in self.xs if not m or x.PropertyAccessor.d.get(outwin.MSGID) == m.group(1)]
        it = iter(got)
        return O(GetFirst=lambda: next(it, None), GetNext=lambda: next(it, None))


def person(addr, kind=1, name=None, ex=None):
    return O(Name=name or addr, Address=ex or addr, Type=kind, PropertyAccessor=Props(d={outwin.SMTP: addr} if ex else {}))


class Mail(O):
    def __init__(self, box, folder, entry, **k):
        super().__init__(Parent=folder, EntryID=entry, Sent=True, Subject="", Body="", HTMLBody="", MessageClass="IPM.Note", ReceivedTime=NOW,
                         LastModificationTime=NOW, SenderName="", SenderEmailAddress="", UnRead=False, FlagStatus=0, Categories="", ConversationID="c1",
                         PropertyAccessor=Props(d={}), Recipients=List(make=lambda a: person(a)), Attachments=List(make=self._att), log=[])
        self.box = box
        self.__dict__.update(k)

    @staticmethod
    def _att(path, *a):
        return O(FileName=os.path.basename(path), PropertyAccessor=Props(d={}), path=path)

    def Save(self):
        self.log.append("save")
        self.box.items[self.EntryID] = self

    def Send(self):
        self.box.sent.append(self)
        self.Sent = True

    def Move(self, *a):
        raise AssertionError("不该执行到这里")

    Reply = ReplyAll = Forward = Move

    def Delete(self):                                          # 真的 Outlook：进「已删除邮件」
        if self.Sent or self.Parent is not self.box.f[outwin.F_DRAFTS]:
            raise AssertionError("不该执行到这里")
        self.Parent = O(EntryID="F-deleted")
        self.log.append("deleted")

    def Close(self, how):
        self.log.append(f"close{how}")

    def ClearTaskFlag(self):
        self.FlagStatus = 0

    def MarkAsTask(self, n):
        self.FlagStatus = 2


class Folder(O):
    def __init__(self, box, name, typ=0):
        super().__init__(box=box, Name=name, EntryID="F-" + name, FolderPath="\\\\me\\" + name, DefaultItemType=typ, Folders=List())
        self.Items = List(make=self._new)

    def _new(self, kind):
        self.box.n += 1
        return Mail(self.box, self, f"NEW{self.box.n}", Sent=False)

    def GetTable(self, flt=""):
        self.flt = flt
        self.asked = getattr(self, "asked", 0) + 1
        at = lambda op, d: next((dt.datetime.strptime(x, "%Y-%m-%d %H:%M") for x in re.findall(r"\[ReceivedTime\] " + op + " '([^']+)'", flt)), d)
        rows = sorted((x for x in self.Items.xs if at(">=", dt.datetime.min) <= x.ReceivedTime < at("<", dt.datetime.max)), key=lambda x: x.ReceivedTime, reverse=True)
        val = lambda x, n: x.FlagStatus if n == outwin.FLAG else x.PropertyAccessor.d.get(n) or x.__dict__.get("Body", "")[:255] if n == outwin.BODY else "; ".join(r.Name for r in x.Recipients.xs) if n == outwin.TO_NAMES else x.PropertyAccessor.d.get(n) if n.startswith("http") else x.__dict__.get(n)
        t = O(Columns=List([O(Name=n) for n in ("EntryID", "Subject")]), EndOfTable=False, Sort=lambda *a: None)
        t.Columns = List([O(Name=n) for n in ("EntryID", "Subject", "MessageClass")], make=lambda n: O(Name=n))

        def arr(n):
            t.EndOfTable = True
            return tuple(tuple(val(x, c.Name) for c in t.Columns.xs) for x in rows)
        t.GetArray = arr
        return t


class Box:
    """一整个模拟的 Outlook：一个账号、几个文件夹。"""
    def __init__(self):
        self.items, self.sent, self.n = {}, [], 0
        names = {outwin.F_INBOX: "收件箱", outwin.F_SENT: "已发送邮件", outwin.F_DRAFTS: "草稿", outwin.F_DELETED: "已删除邮件", outwin.F_JUNK: "垃圾邮件"}
        self.f = {k: Folder(self, v) for k, v in names.items()}
        self.f[outwin.F_CALENDAR], self.f[outwin.F_CONTACTS] = Folder(self, "日历", 1), Folder(self, "联系人", 2)
        self.project = Folder(self, "项目")
        store = O(StoreID="S1", GetDefaultFolder=lambda k: self.f[k], GetRootFolder=lambda: O(EntryID="root", DefaultItemType=0, Items=List(), Folders=List([*self.f.values(), self.project])))
        other = O(StoreID="S2", GetDefaultFolder=lambda k: self.boom())
        self.ns = O(Accounts=List([O(SmtpAddress="Other@x.com", DisplayName="别的", AccountType=1, DeliveryStore=other),
                                   O(SmtpAddress="Me@x.com", DisplayName="我", AccountType=0, DeliveryStore=store)]),
                    Categories=List(make=lambda n: O(Name=n)), GetItemFromID=self.get, GetFolderFromID=lambda e, s: next(f for f in [*self.f.values(), self.project] if f.EntryID == e))
        self.app = O(Version="16", GetNamespace=lambda n: self.ns)

    def boom(self):
        raise RuntimeError("不支持")

    def get(self, e, s):
        return self.items[e]

    def put(self, k, entry, **kw):
        m = Mail(self, self.f[k], entry, **kw)
        self.items[entry] = m
        self.f[k].Items.xs.append(m)
        return m


class 经典版Outlook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.box = Box()
        outwin._state["app"] = None
        outwin._ready.clear()
        outwin._ex.clear()
        outwin._meta.clear()
        outwin._known.clear()
        outwin._seen.update(at=0, key=None)
        outwin._lists.clear()
        self.here = False                                      # 模拟的人在不在用电脑
        self.ps = [mock.patch.object(osutil, "away", lambda: not self.here), mock.patch.object(engine, "DATA", self.tmp.name), mock.patch.object(engine, "load_config", lambda: {"account": "me@x.com"})]
        self.link = mock.patch.object(outwin, "_connect", lambda: self.box.app)
        self.ps.append(self.link)
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        self.tmp.cleanup()

    def inbox(self, entry="E1", **k):
        k.setdefault("PropertyAccessor", Props(d={outwin.MSGID: f"<{entry}@x>"}))
        return self.box.put(outwin.F_INBOX, entry, **k)

    def test_读邮件(self):
        self.inbox("E1", Subject="报表", Body="第一行\r\n第二行", SenderName="王工", SenderEmailAddress="/O=EX/CN=WANG", ReceivedTime=NOW - dt.timedelta(hours=1),
                   PropertyAccessor=Props(d={outwin.MSGID: "<a@x>", outwin.SENDER_SMTP: "Wang@x.com", outwin.VERB: 103}),
                   Recipients=List([person("me@x.com", 1, "我", "/O=EX/CN=ME"), person("Li@x.com", 2, "李")]), UnRead=True,
                   HTMLBody='<img src="cid:p1">', Attachments=List([O(FileName="总表.xlsx", PropertyAccessor=Props(d={})), O(FileName="image001.png", PropertyAccessor=Props(d={outwin.CID: "p1"}))]))
        self.inbox("E2", Subject="旧", ReceivedTime=NOW - dt.timedelta(hours=2))
        self.inbox("E3", Subject="退信", MessageClass="REPORT.IPM.Note.NDR")
        got = [m for b in mail_iter() for m in b]
        self.assertEqual([m["subject"] for m in got], ["报表", "旧"])
        m = got[0]
        self.assertEqual((m["sender"], m["to"], m["cc"], m["attachments"], m["replied"], m["is_read"], m["body"]),
                         ("wang@x.com", ["me@x.com"], ["li@x.com"], ["总表.xlsx"], True, False, "第一行\n第二行"))
        self.assertEqual(m["time"], (NOW - dt.timedelta(hours=1)).isoformat(timespec="seconds"))
        self.assertTrue(m["id"].isdigit())
        self.assertEqual(outwin.recent_ids("inbox", 1), [m["id"]])
        self.assertEqual(outwin.recent_ids("inbox", 5, 2), [got[1]["id"]])
        self.assertEqual([x["subject"] for b in outwin.iter_new("inbox", {m["id"]: m["time"]}, 7) for x in b], ["旧"])   # 已经读过的不再给
        self.assertEqual(outwin.header_people(m["id"]), ([("我", "me@x.com")], [("李", "li@x.com")]))

    def test_整批读不了要报错_单封读不了也收下(self):
        self.inbox("E1", Subject="好的")
        bad = self.inbox("E2")
        del bad.__dict__["Recipients"]
        self.assertEqual([(m["subject"], "unreadable" in m) for b in mail_iter() for m in b], [("好的", False), ("", True)])
        for n in range(5):                                  # 好几封头一次就全读不了，连标题都没有：是 Outlook 出了问题
            self.inbox(f"N{n}")
            self.box.items.pop(f"N{n}")
        known = {i: "" for i in outwin.recent_ids("inbox", 9) if self.entry(i) in ("E1", "E2")}
        with mock.patch.object(outwin, "_brief", lambda *a: None), self.assertRaises(RuntimeError):
            list(outwin.iter_new("inbox", known, 7))

    def entry(self, i):
        with outwin._DB() as d:
            return d.execute("SELECT entry FROM items WHERE id=?", (int(i),)).fetchone()[0]

    def test_Outlook不让打开的邮件_不影响同步_也不会漏掉(self):
        """带数字签名又要求回执的邮件：打开它的任何内容都报错。只剩它一封没读过时，以前每次同步都失败。"""
        class Signed(Mail):
            def __getattribute__(self, n):
                if n in ("Recipients", "Attachments", "Body", "HTMLBody") :
                    raise RuntimeError("此数字签名邮件包含一回执要求，所以无法以无用户界面模式打开。")
                return super().__getattribute__(n)
        m = self.inbox("S1", Subject="合同会签", SenderName="王工", SenderEmailAddress="/O=EX/CN=WANG", UnRead=True, ReceivedTime=NOW - dt.timedelta(hours=1),
                       PropertyAccessor=Props(d={outwin.SENDER_SMTP: "Wang@x.com", outwin.TO_ME: True}))
        m.__class__ = Signed
        got = [x for b in mail_iter() for x in b]                   # 头一次就收下标题和发件人，不报错、不漏
        self.assertEqual([(x["subject"], x["sender"], x["sender_name"], x["to"], x["cc"], x["is_read"], x["unreadable"][:6]) for x in got],
                         [("合同会签", "wang@x.com", "王工", ["me@x.com"], [], False, "此数字签名邮")])
        self.assertIn("无法以无用户界面模式打开", got[0]["body"])                 # 正文的位置写明原因
        self.assertEqual(got[0]["time"], (NOW - dt.timedelta(hours=1)).isoformat(timespec="seconds"))
        self.assertEqual(list(outwin.iter_new("inbox", {got[0]["id"]: got[0]["time"]}, 7)), [])      # 收下以后不再反复读
        m.__class__ = Mail                                          # 在 Outlook 里处理过、能打开了：恢复正常
        self.assertEqual([(x["body"], "unreadable" in x) for b in mail_iter() for x in b], [("", False)])
        m.__class__ = Signed
        with mock.patch.object(outwin, "_brief", lambda *a: None):                       # 连列表里都取不到：也要留下一条
            self.assertEqual([x["subject"] for b in mail_iter() for x in b], ["（标题读不到）"])

    def test_打不开的邮件_交给Outlook自己打开_并写明原文为什么也读不到(self):
        class Signed(Mail):
            def __getattribute__(self, n):
                if n in ("Recipients", "Attachments", "Body", "HTMLBody", "Display"):
                    raise RuntimeError("此数字签名邮件包含一回执要求，所以无法以无用户界面模式打开。")
                return super().__getattribute__(n)
        self.inbox("00AB12", Subject="会签", PropertyAccessor=Props(d={outwin.BODY: "请各位\r\n会签"})).__class__ = Signed
        ran = []
        with mock.patch.object(outwin, "_same_bits", lambda: False), mock.patch.dict(outwin._RAW_OFF, {"at": 0, "why": ""}), mock.patch.dict(outwin._raws, clear=True):
            m, = [x for b in mail_iter() for x in b]
            self.assertTrue(m["body"].startswith("请各位\n会签……"))                              # 列表里看得到的开头，先给出来
            self.assertIn("位数不同", m["body"])
        with mock.patch.object(outwin.osutil, "spawn", lambda a, **k: ran.append(a)):
            with mock.patch.object(outwin, "_exe", lambda: "C:\\O\\OUTLOOK.EXE"):
                outwin.open_message(m["id"])
            self.assertEqual(ran, [["C:\\O\\OUTLOOK.EXE", "/select", "outlook:00AB12"]])
            with mock.patch.object(outwin, "_exe", lambda: ""), self.assertRaisesRegex(RuntimeError, "回执"):      # 找不到 Outlook：照样说明原因
                outwin.open_message(m["id"])
        p = os.path.join(self.tmp.name, "o.exe")
        for code, want in ((0x8664, 64), (0x14C, 32), (0, 0)):
            with open(p, "wb") as f:
                f.write(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" + code.to_bytes(2, "little") + bytes(20))
            self.assertEqual(outwin._exe_bits(p), want)

    def test_积压的全是打不开的邮件_头一次同步就收下(self):
        """一批里全是带签名要回执的：标题都取得到，不是 Outlook 坏了，不能报「读取邮件失败」。"""
        class Signed(Mail):
            def __getattribute__(self, n):
                if n in ("Recipients", "Attachments", "Body", "HTMLBody"):
                    raise RuntimeError("此数字签名邮件包含一回执要求，所以无法以无用户界面模式打开。")
                return super().__getattribute__(n)
        for k in range(8):
            self.inbox(f"Q{k}", Subject=f"签名{k}", ReceivedTime=NOW - dt.timedelta(hours=k + 1)).__class__ = Signed
        got = [x for b in mail_iter() for x in b]
        self.assertEqual((sorted(x["subject"] for x in got), all(x.get("unreadable") for x in got)), ([f"签名{k}" for k in range(8)], True))

    def test_Outlook不让打开_改读原文(self):
        """直接读原文成功时，和普通邮件一样：有正文、附件、收件人，不标「读不到」。"""
        class Signed(Mail):
            def __getattribute__(self, n):
                if n in ("Recipients", "Attachments", "Body", "HTMLBody"):
                    raise RuntimeError("此数字签名邮件包含一回执要求，所以无法以无用户界面模式打开。")
                return super().__getattribute__(n)
        m = self.inbox("5331", Subject="合同会签", ReceivedTime=NOW - dt.timedelta(hours=1))
        m.__class__ = Signed

        def run(args, input, **k):
            q = outwin.json.loads(input)
            self.assertEqual((q["entry"], q["store"]), ("5331", "S1"))
            f = ""
            if q["dest"]:
                f = os.path.join(q["dest"], "0.bin")
                with open(f, "wb") as h:
                    h.write(b"abc")
            out = {"subject": "合同会签", "sender": "wang@x.com", "sender_name": "王工", "people": [[1, "我", "Me@x.com"], [2, "李", "li@x.com"]],
                   "body": "请于明天前会签\r\n谢谢", "html": "<p>请于明天前会签</p>", "atts": [{"name": "../合同.docx", "cid": "", "file": f}]}
            return O(stdout=outwin.json.dumps(out).encode())
        with mock.patch.object(outwin, "_same_bits", lambda: True), mock.patch.object(outwin.subprocess, "run", run), mock.patch.dict(outwin._raws, clear=True):
            got = [x for b in mail_iter() for x in b][0]
            self.assertNotIn("unreadable", got)
            self.assertEqual((got["body"], got["sender"], got["to"], got["cc"], got["attachments"]),
                             ("请于明天前会签\n谢谢", "wang@x.com", ["me@x.com"], ["li@x.com"], ["../合同.docx"]))
            i = got["id"]
            self.assertEqual(outwin.read_body(i), "请于明天前会签\n谢谢")
            self.assertEqual(outwin.read_html(i), "<p>请于明天前会签</p>")
            self.assertEqual(outwin.get_recipients(i), (["me@x.com"], ["li@x.com"]))
            dest = os.path.join(self.tmp.name, "att2")
            p, = outwin.save_attachments(i, dest)
            self.assertEqual(os.path.dirname(p), os.path.abspath(dest))
            with open(p, "rb") as f:
                self.assertEqual(f.read(), b"abc")
        with mock.patch.object(outwin, "_same_bits", lambda: False), mock.patch.dict(outwin._raws, clear=True), \
                self.assertRaisesRegex(RuntimeError, "无法以无用户界面模式打开"):              # 也读不了：说明原因，不能给一片空白
            outwin.read_body(i)

    def test_收件人从邮件头里取_发到别名也认得出是我(self):
        h = "Microsoft Mail Internet Headers Version 2.0\r\nFrom: a@x.com\r\nTo: =?utf-8?B?5byg5LiJ?= <Old.Me@x.com>,\r\n \"Li, Si\" <li@x.com>\r\nCc: b@x.com\r\n\r\n"
        self.assertEqual(outwin._head_people(h), (["old.me@x.com", "li@x.com"], ["b@x.com"]))
        self.assertIsNone(outwin._head_people("Received: x\r\nTo: undisclosed-recipients:;\r\n"))
        self.inbox("E1", PropertyAccessor=Props(d={outwin.HEADERS: h, outwin.TO_ME: True}), Recipients=None)
        got = [x for b in mail_iter() for x in b][0]
        self.assertEqual((got["to"], got["cc"]), (["old.me@x.com", "li@x.com", "me@x.com"], ["b@x.com"]))

    def test_你点的操作插到后台读信前面(self):
        import threading
        order, gate = [], threading.Event()
        for i in range(3):
            self.inbox(f"E{i}", Subject=str(i))
        heads = outwin._heads("inbox", 7)
        real = outwin._msg

        def slow(*a, **k):
            order.append("信")
            if len(order) == 1:
                threading.Thread(target=lambda: click()).start()
                gate.wait(5)
                outwin.time.sleep(0.05)
            return real(*a, **k)
        fast = outwin._com(5)(lambda ns: order.append("点"))

        def click():
            gate.set()
            fast()
        with mock.patch.object(outwin, "_msg", slow):
            self.assertEqual(len(outwin._load(heads, 100, True)), 3)
        self.assertEqual(order, ["信", "点", "信", "信"])

    def test_签名邮件的原文拆得开(self):
        """透明签名、不透明签名（长度写明和不写明两种）、加密，用 openssl 现做现拆。"""
        import shutil
        import subprocess
        from email.message import EmailMessage
        from mailbot import mapiread
        m = EmailMessage()
        m["Subject"] = "合同"
        m.set_content("请于明天前会签", charset="gb18030")
        m.add_alternative('<p>会签<img src="cid:p1"></p>', subtype="html")
        m.add_attachment(b"PK12", maintype="application", subtype="octet-stream", filename="合同.docx")
        want = ("请于明天前会签", ["合同.docx"], b"PK12")
        got = lambda raw: (lambda t, h, a: (t.strip(), [x[0] for x in a], a[0][2]))(*mapiread.parts(raw))
        self.assertEqual(got(m.as_bytes()), want)
        for bad in (b"", b"0", b"0\x80", os.urandom(200)):
            with self.assertRaises(mapiread.Unreadable):
                mapiread.unwrap(bad)
        exe = shutil.which("openssl")
        if not exe:
            self.skipTest("没有 openssl")
        d = self.tmp.name
        p = lambda n: os.path.join(d, n)
        with open(p("in"), "wb") as f:
            f.write(m.as_bytes())
        run = lambda *a: subprocess.run([exe, *a], check=True, capture_output=True)
        with open(p("c.cnf"), "w") as f:
            f.write("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=t\n")
        run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", p("k"), "-out", p("c"), "-days", "2", "-config", p("c.cnf"))
        base = ("smime", "-sign", "-in", p("in"), "-signer", p("c"), "-inkey", p("k"), "-binary")
        run(*base, "-out", p("clear"))
        run(*base, "-nodetach", "-outform", "DER", "-out", p("der"))
        run(*base, "-nodetach", "-out", p("opaque"))
        run("smime", "-encrypt", "-in", p("in"), "-outform", "DER", "-out", p("enc"), p("c"))
        read = lambda n: open(p(n), "rb").read()
        self.assertEqual(got(read("clear")), want)
        self.assertEqual(got(mapiread.unwrap(read("der"))), want)
        self.assertEqual(got(read("opaque")), want)
        with self.assertRaisesRegex(mapiread.Unreadable, "加密"):
            mapiread.unwrap(read("enc"))

    def test_读不了时Outlook断开了_要报错(self):
        self.inbox("E1")
        self.box.items.pop("E1")
        heads = outwin._heads("inbox", 7)
        with mock.patch.object(outwin, "_store", side_effect=RuntimeError("断开")), self.assertRaisesRegex(RuntimeError, "断开"):
            outwin._load(heads, 100, True, "inbox")

    def test_移到别的文件夹后还认得出(self):
        m = self.inbox("E1", Subject="归档")
        i = outwin.recent_ids("inbox", 1)[0]
        next(outwin.iter_folder("inbox", 7))
        self.box.items.pop("E1")                           # Outlook 移动邮件后编号会变
        self.box.f[outwin.F_INBOX].Items.xs.clear()
        m.EntryID, m.Parent = "E9", self.box.project
        self.box.items["E9"] = m
        self.box.project.Items.xs.append(m)
        st = outwin.message_states([i])[i]
        self.assertEqual((st["folder"], st["deleted"]), ("项目", False))
        self.box.project.Items.xs.clear()
        m.Parent = self.box.f[outwin.F_DELETED]
        self.assertTrue(outwin.message_states([i])[i]["deleted"])

    def test_一批邮件移走后_翻一遍文件夹就全找回来(self):
        ms = [self.inbox(f"E{k}", Subject=str(k)) for k in range(30)]
        ids = outwin.recent_ids("inbox", 30)
        [b for b in outwin.iter_folder("inbox", 7)]
        self.box.f[outwin.F_INBOX].Items.xs.clear()
        self.box.items.clear()
        for m in ms:
            m.EntryID, m.Parent = "N" + m.EntryID, self.box.project
            self.box.items[m.EntryID] = m
            self.box.project.Items.xs.append(m)
        n, real = [], List.Restrict

        def restrict(s, flt):                               # 一次按好几个编号找
            n.append(1)
            want = re.findall(r"= '(<[^']*>)'", flt)
            it = iter([x for x in s.xs if x.PropertyAccessor.d.get(outwin.MSGID) in want])
            return O(GetFirst=lambda: next(it, None), GetNext=lambda: next(it, None))
        with mock.patch.object(List, "Restrict", restrict):
            outwin._seen["at"] = 0
            st = outwin.message_states(ids)
        self.assertEqual({x["folder"] for x in st.values()}, {"项目"})
        self.assertEqual(len(st), 30)
        self.assertLess(len(n), 20)

    def test_只要标题时_一封都不打开(self):
        self.inbox("E1", Subject="例会纪要", SenderName="王工", PropertyAccessor=Props(d={outwin.SENDER_SMTP: "Wang@x.com"}), Body="要点", Attachments=List([O(FileName="a.docx", PropertyAccessor=Props(d={}))]))
        with mock.patch.object(outwin, "_msg", side_effect=AssertionError("不该打开")):
            m, = [x for b in outwin.iter_folder("inbox", 7, with_body=False) for x in b]
        self.assertEqual((m["subject"], m["sender"], m["sender_name"], m["partial"]), ("例会纪要", "wang@x.com", "王工", True))
        m, = outwin.fill([m])
        self.assertEqual((m["attachments"], m["body"], "partial" in m), (["a.docx"], "要点", False))

    def test_已发送读过一次就存下来(self):
        self.box.put(outwin.F_SENT, "S1", Subject="报价", Recipients=List([person("a@x.com", 1)]))
        a = outwin.fetch_sent(2, 7)
        with mock.patch.object(outwin, "_msg", side_effect=AssertionError("不该再打开")):
            self.assertEqual(outwin.fetch_sent(2, 7), a)
        self.assertEqual(a[0]["to"], ["a@x.com"])

    def test_不着急的后台任务排在同步后面(self):
        import threading
        order, gate = [], threading.Event()
        hold = outwin._com(5)(lambda ns: gate.wait(3))
        job = lambda n: outwin._com(5, bulk=True)(lambda ns: order.append(n))

        def bg():
            with outwin.low():
                job("补收")()
        ts = [threading.Thread(target=hold)]
        ts[0].start()
        outwin.time.sleep(0.1)
        for f in (bg, job("同步"), outwin._com(5)(lambda ns: order.append("点"))):
            ts.append(threading.Thread(target=f))
            ts[-1].start()
            outwin.time.sleep(0.05)
        gate.set()
        [t.join() for t in ts]
        self.assertEqual(order, ["点", "同步", "补收"])

    def test_补历史邮件_你一回来就停_离开再接着补(self):
        for i in range(25):
            self.inbox(f"E{i}", Subject=str(i), ReceivedTime=NOW - dt.timedelta(minutes=i))
        got, real = {}, outwin._msg

        def back(*a, **k):                                         # 读到第 13 封时你回来了
            back.n += 1
            self.here = self.here or back.n == 13
            return real(*a, **k)
        back.n = 0

        def go():
            with outwin.low():
                for b in outwin.iter_new("inbox", got, 30):
                    got.update((m["id"], m["time"]) for m in b)
        with mock.patch.object(outwin, "_msg", back):
            with self.assertRaises(outwin.Later):
                go()
            self.assertEqual((len(got), back.n), (13, 13))          # 正在读的那封读完就停，读到的都留下
            n = self.box.f[outwin.F_INBOX].asked
            with self.assertRaises(outwin.Later):                  # 你在用：连列表都不去问
                go()
            self.assertEqual((back.n, self.box.f[outwin.F_INBOX].asked), (13, n))
            self.assertEqual(len(outwin._heads("inbox", 30)), 25)   # 平时的同步照常
            self.here = False
            go()
        self.assertEqual((len(got), back.n), (25, 25))              # 接着补，不重读
        self.assertIn("_load" + outwin.HISTORY, outwin.TIMES)

    def test_补全附件时你回来了_不能把没读的当成读过(self):
        for i in range(3):
            self.inbox(f"E{i}", Subject=str(i))
        ms = [m for b in outwin.iter_folder("inbox", 7, with_body=False) for m in b]
        real = outwin._msg

        def back(*a, **k):
            self.here = True
            return real(*a, **k)
        with mock.patch.object(outwin, "_msg", back), outwin.low(), self.assertRaises(outwin.Later):
            outwin.fill(ms)

    def test_你在Outlook里打字时_等手停下来再读_但不会一直等(self):
        for i in range(4):
            self.inbox(f"E{i}", Subject=str(i))
        rows, clock, idle = outwin._heads("inbox", 7), [0.0], [0.0]
        slept = lambda s: clock.__setitem__(0, clock[0] + s)
        with mock.patch.object(outwin, "_using", lambda: True), mock.patch.object(osutil, "idle_seconds", lambda: idle[0]), \
                mock.patch.object(outwin.time, "sleep", slept), mock.patch.object(outwin.time, "monotonic", lambda: clock[0]):
            self.assertEqual(len(outwin._load(rows, 100, True)), 4)
            self.assertTrue(15 < clock[0] < 18, clock)                # 一直在打字：每封最多等 4 秒
            clock[0], idle[0] = 0.0, 5.0
            outwin._load(rows, 100, True)
            self.assertLess(clock[0], 0.1)                            # 手停着：不用等
            clock[0], idle[0] = 0.0, 0.0
            with mock.patch.object(outwin, "WAIT_JOB", 6):
                outwin._load(rows, 100, True)
            self.assertLess(clock[0], 7)                              # 一件事里等的总时间有上限，不会等到超时

    def test_没有新邮件时_不重新翻列表(self):
        f = self.box.f[outwin.F_INBOX]
        mark = lambda n, t: f.__dict__.update(PropertyAccessor=Props(d={outwin.P + "36020003": n, outwin.P + "36030003": 0, outwin.P + "670A0040": t}))
        self.inbox("E1")
        mark(1, 1)
        a = outwin.recent_ids("inbox", 20)
        n = f.asked
        self.assertEqual((outwin.recent_ids("inbox", 20), f.asked), (a, n))
        self.inbox("E2", ReceivedTime=NOW + dt.timedelta(minutes=1))
        mark(2, 2)
        self.assertEqual(len(outwin.recent_ids("inbox", 20)), 2)            # 来了新的：马上看得到
        with mock.patch.object(outwin.time, "time", lambda t=outwin.time.time: t() + 700):
            n = f.asked
            outwin.recent_ids("inbox", 20)
            self.assertEqual(f.asked, n + 1)                              # 隔久了总会核对一次

    def test_查状态只翻需要的那几天_移走的不反复打开(self):
        f = self.box.f[outwin.F_INBOX]
        a, b = self.inbox("E1", ReceivedTime=NOW - dt.timedelta(days=2)), self.inbox("E2", ReceivedTime=NOW - dt.timedelta(days=60))
        ids = [x[0] for x in outwin._heads("inbox", 90)]
        a.FlagStatus = 1
        again = lambda: (outwin._seen.update(at=0), outwin.message_states(ids))[1]
        self.assertEqual([again()[i]["flag"] for i in ids], ["completed", "not flagged"])
        self.assertIn(f"{NOW - dt.timedelta(days=100):%Y-%m-%d}", f.flt)
        outwin._seen.update(at=0)
        outwin.message_states(ids[:1])
        self.assertIn(f"{NOW - dt.timedelta(days=8):%Y-%m-%d}", f.flt)
        with outwin._DB() as d:                                           # 旧版留下的编号没有时间：看一次全部，以后就知道了
            d.execute("UPDATE items SET at=NULL")
        again()
        self.assertEqual(f.flt, "")
        again()
        self.assertIn("ReceivedTime", f.flt)
        f.Items.xs.remove(b)                                              # 归档到别的文件夹
        b.Parent = self.box.project
        self.box.project.Items.xs.append(b)
        opened, get = [], self.box.get
        self.box.ns.GetItemFromID = lambda e, s: (opened.append(e), get(e, s))[1]
        self.assertEqual(again()[ids[1]]["folder"], "项目")
        n = len(opened)
        self.assertGreater(n, 0)
        b.FlagStatus = 1                                                  # 以后不再打开它，状态变了照样马上知道
        self.assertEqual(([again()[ids[1]][k] for k in ("folder", "flag")], len(opened)), (["项目", "completed"], n))
        self.box.project.Items.xs.remove(b)                               # 又被删掉了：找得到新位置
        b.Parent = self.box.f[outwin.F_DELETED]
        self.assertTrue(again()[ids[1]]["deleted"])

    def test_收件箱没动过就不重新取状态_你点同步时照样取(self):
        f = self.box.f[outwin.F_INBOX]
        mark = lambda t: f.__dict__.update(PropertyAccessor=Props(d={outwin.P + "36020003": 1, outwin.P + "36030003": 0, outwin.P + "670A0040": t}))
        self.inbox("E1")
        mark(1)
        ids = outwin.recent_ids("inbox", 5)
        outwin.message_states(ids)
        n = f.asked
        with mock.patch.object(outwin.time, "time", lambda t=outwin.time.time: t() + 200):
            outwin.message_states(ids)
            self.assertEqual(f.asked, n)
            mark(2)                                                       # 有人动过
            outwin.message_states(ids)
            self.assertEqual(f.asked, n + 1)
        with mock.patch.object(outwin.time, "time", lambda t=outwin.time.time: t() + 300), mock.patch.dict(outwin._user, {"on": True}):
            outwin.message_states(ids)
            self.assertEqual(f.asked, n + 2)

    def test_历史邮件按列表收_一封都不打开(self):
        self.inbox("E1", Subject="例会纪要", SenderName="王工", Body="要点" * 300, ReceivedTime=NOW - dt.timedelta(days=20))
        self.inbox("E2", Subject="太新", ReceivedTime=NOW)
        self.box.put(outwin.F_SENT, "S1", Subject="报价", Body="见附件", ReceivedTime=NOW - dt.timedelta(days=20), Recipients=List([person("a@x.com", 1, "李雷"), person("b@x.com", 1, "韩梅")]))
        span = NOW - dt.timedelta(days=30), NOW - dt.timedelta(days=15)
        with mock.patch.object(outwin, "_msg", side_effect=AssertionError("不该打开")):
            m, = outwin.outline("inbox", *span)
            s, = outwin.outline("sent", *span)
        self.assertEqual((m["subject"], m["sender_name"], len(m["body"]), m["partial"]), ("例会纪要", "王工", 255, True))
        self.assertEqual((s["subject"], s["to_names"], s["body"]), ("报价", ["李雷", "韩梅"], "见附件"))
        self.assertEqual(len(outwin.fill([m], 6000)[0]["body"]), 600)       # 要看的时候再读全文
        real = Folder.GetTable

        def shy(f, flt=""):                                                 # 有的邮箱列表里取不到正文
            t = real(f, flt)
            arr = t.GetArray
            t.GetArray = lambda n: self.box.boom() if any(c.Name == outwin.BODY for c in t.Columns.xs) else arr(n)
            return t
        with mock.patch.object(Folder, "GetTable", shy):
            self.assertEqual([(x["subject"], x["body"]) for x in outwin.outline("inbox", *span)], [("例会纪要", "")])

    def test_旧版的编号表能接着用(self):
        import sqlite3
        with outwin._DB() as d:
            p = d.execute("PRAGMA database_list").fetchone()[2]
        os.remove(p)
        outwin._ready.clear()
        c = sqlite3.connect(p)
        c.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY AUTOINCREMENT, entry TEXT UNIQUE, store TEXT, mid TEXT, lost TEXT); INSERT INTO items(id, entry, store) VALUES(77, 'E1', 'S1');")
        c.commit(), c.close()
        self.inbox("E1", Subject="旧的")
        self.assertEqual([x[0] for x in outwin._heads("inbox", 7)], ["77"])
        self.assertEqual(outwin.message_states(["77"])["77"]["folder"], "收件箱")

    def test_禁止的指令一律拦截(self):
        m = outwin._Safe(self.inbox("E1"))
        for n in ("Send", "Delete", "Move", "Reply", "ReplyAll", "Forward", "send"):
            with self.assertRaises(outwin.SafetyViolation):
                getattr(m, n)
        with self.assertRaises(outwin.SafetyViolation):     # 从下一级对象绕过去也不行
            m.Parent.Items.Item(1).Delete()
        with self.assertRaises(outwin.SafetyViolation):
            outwin.send_confirmed_draft("1")
        with self.assertRaises(outwin.SafetyViolation):
            outwin.send_to_self("other@x.com", "a", "b")
        with open(outwin.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(len(re.findall(r"\.Send\(", src)), 1)
        self.assertEqual(sorted(set(re.findall(r"\._o\.(\w+)", src))), ["GetIDsOfNames", "Invoke", "Send"])
        self.assertEqual([len(re.findall(p, src)) for p in (r'"Send"', r'"Delete"', r"\.Delete\b", r"def _cut\(", r"\b_cut\(")], [1, 1, 1, 1, 5])      # 删除只有 _cut 一处，它先核对是不是草稿
        self.assertEqual(len(re.findall(r"\.Invoke\b", src)), 3)              # 带检查的通用调用、核对过收件人的发送、核对过是草稿的删除
        for it in (self.inbox("E9"), self.inbox("E8", Sent=False)):            # 收到的、不在草稿箱里的：走专用的出口也删不了
            with self.assertRaises(outwin.SafetyViolation):
                outwin._cut(self.box.app.GetNamespace("MAPI") if hasattr(self.box.app, "GetNamespace") else None, outwin._Safe(it))
        used = set(re.findall(r"\.([A-Z][A-Za-z]+)\(", src)) - set("""CloseHandle CoInitialize CreateKey DWORD Dispatch EnumWindows Event GetClassNameW GetWindowTextW
            GetWindowThreadProcessId IsWindowVisible Lock OpenKey OpenProcess POINTER QueryFullProcessImageNameW QueryValueEx Queue PriorityQueue Thread WINFUNCTYPE WinDLL
            Invoke GetIDsOfNames Send CloseKey TimeoutExpired TemporaryDirectory""".split())
        self.assertEqual(used - outwin._METHODS, set())                         # 用到的 Outlook 方法都登记过，不然会被当成属性
        with open(os.path.join(os.path.dirname(outwin.__file__), "mapiread.py"), encoding="utf-8") as f:
            raw = f.read()                                                      # 直接读原文的那一个：只能读
        for n in ("SubmitMessage", "SaveChanges", "SetProps", "DeleteMessages", "CopyMessages", "CreateMessage", "SetReadFlag", "MAPI_MODIFY", "MDB_WRITE", "BEST_ACCESS", "LOGON_UI"):
            self.assertNotIn(n, raw)
        self.assertEqual(len(re.findall(r"(?<!def )\b_submit\(", src)), 2)      # 只有确认发送、发给自己两处

    def test_写草稿(self):
        self.inbox("E1")
        src = outwin.recent_ids("inbox", 1)[0]
        pic, att = (os.path.join(self.tmp.name, n) for n in ("p.png", "总表.xlsx"))
        for p in (pic, att):
            with open(p, "wb") as f:
                f.write(b"x")
        i = outwin.create_draft("回复", '<p>好<img src="cid:p1"></p>', ["a@x.com"], ["b@x.com"], [att], "me@x.com", (src, "reply"), [("p1", pic), ("没用到", pic)])
        d = self.box.items["NEW1"]
        self.box.f[outwin.F_DRAFTS].Items.xs = [d]
        self.assertEqual([a.FileName for a in d.Attachments.xs], ["p.png", "总表.xlsx"])
        self.assertEqual(d.PropertyAccessor.d[outwin.REPLY_TO], "<E1@x>")
        self.assertEqual(outwin.draft_info(i), {"draft_id": i, "subject": "回复", "to": ["a@x.com"], "cc": ["b@x.com"]})
        self.assertEqual([(x["id"], x["attachments"]) for x in outwin.list_drafts("me@x.com")], [(i, ["总表.xlsx"])])
        outwin.update_draft(i, "改过", "<p>新</p>")
        self.assertEqual((d.Subject, d.HTMLBody), ("改过", "<p>新</p>"))
        self.assertEqual(outwin.drafts_exist([i, "999"]), {i: True, "999": False})
        self.assertEqual(outwin.edit_draft(i, None, None, ["c@x.com"], None, ["总表.xlsx"], [att]), ["总表.xlsx"])      # 就在这一封上换附件、换收件人
        self.assertEqual((outwin.draft_info(i)["to"], outwin.draft_info(i)["cc"], d.Subject, d.HTMLBody, [a.FileName for a in d.Attachments.xs]), (["c@x.com"], ["b@x.com"], "改过", "<p>新</p>", ["p.png", "总表.xlsx"]))
        n = d.log.count("save")
        with mock.patch.object(outwin, "_people", lambda it, names=True: [(1, "", "别人@x.com")]), self.assertRaises(outwin.NotInPlace):
            outwin.edit_draft(i, to=["d@x.com"])                               # 核对不上：不存，草稿还是原来的
        self.assertEqual((d.log.count("save"), d.log[-1]), (n, "close1"))
        self.assertEqual(self.box.sent, [])
        d.Sent = True
        self.assertFalse(outwin.drafts_exist([i])[i])
        with self.assertRaises(RuntimeError):
            outwin.update_draft(i, "x", "y")
        for f in (outwin.delete_draft, lambda i: outwin.edit_draft(i, "x")):      # 发出去的：删不了、改不了
            with self.assertRaises(RuntimeError):
                f(i)
        d.Sent = False
        outwin.delete_draft(i)
        self.assertEqual((d.log[-1], outwin.drafts_exist([i])[i]), ("deleted", False))

    def test_发给自己要核对收件人(self):
        outwin.send_to_self("me@x.com", "总结", "<p>1</p>")
        self.assertEqual([[r.Address for r in m.Recipients.xs] for m in self.box.sent], [["me@x.com"]])
        i = outwin.create_draft("x", "y", ["me@x.com", "boss@x.com"])
        with self.assertRaises(outwin.SafetyViolation):
            outwin._submit(i, "me@x.com")
        self.assertEqual(len(self.box.sent), 1)

    def test_旗标和分类(self):
        m = self.inbox("E1", Categories="红色")
        i = outwin.recent_ids("inbox", 1)[0]
        for s in ("not completed", "completed", "not flagged"):
            outwin.set_flag(i, s)
            self.assertEqual(outwin.message_states([i])[i]["flag"], s)
        outwin._set_category(i, "待办", True)
        outwin._set_category(i, "待办", True)
        self.assertEqual(re.split("[,;] ", m.Categories), ["红色", "待办"])
        outwin._set_category(i, "待办", False)
        self.assertEqual(m.Categories, "红色")

    def test_标签等不用Outlook时再改_正在回复的不碰(self):
        a, b = self.inbox("E1", Categories=""), self.inbox("E2", Categories="")
        i, j = (next(x for x in outwin.recent_ids("inbox", 5) if self.entry(x) == e) for e in ("E1", "E2"))
        ex = O(ActiveInlineResponse=None, Selection=List([a]))
        app = O(Inspectors=List(), ActiveExplorer=lambda: ex)
        self.box.app.GetNamespace("MAPI").Application = app
        with mock.patch.object(outwin, "_lab_work", lambda: None), mock.patch.dict(outwin._lab, {"test": True, "thread": None}):
            for x in (i, j):
                outwin.set_category(x, "待办")
            self.assertEqual((a.Categories, b.Categories, outwin.labels_left()), ("", "", 2))         # 只是排队，没有马上改
            with mock.patch.object(outwin, "_using", lambda: True):
                self.assertFalse(outwin._lab_step())                                                  # 正在用 Outlook
            ex.ActiveInlineResponse = O()
            self.assertFalse(outwin._lab_step())                                                      # 正在写回复
            ex.ActiveInlineResponse = None
            app.Inspectors.xs.append(O())
            self.assertFalse(outwin._lab_step())                                                      # 开着邮件窗口
            app.Inspectors.xs.clear()
            self.assertTrue(outwin._lab_step())
            self.assertFalse(outwin._lab_step())                                                      # 正选中的那封先跳过
            self.assertEqual((a.Categories, b.Categories, outwin.labels_left()), ("", "待办", 1))
            ex.Selection.xs.clear()
            self.assertTrue(outwin._lab_step())
            self.assertEqual((a.Categories, outwin.labels_left()), ("待办", 0))
        self.assertGreaterEqual(outwin.TIMES["_set_category"]["n"], 2)

    def test_附件名不能写到别处(self):
        def save(p):
            with open(p, "wb") as f:
                f.write(b"x")
        self.inbox("E1", Attachments=List([O(FileName=n, PropertyAccessor=Props(d={}), SaveAsFile=save) for n in ("../../坏.xlsx", "a.txt", "a.txt")]))
        dest = os.path.join(self.tmp.name, "att")
        got = outwin.save_attachments(outwin.recent_ids("inbox", 1)[0], dest)
        self.assertEqual(len(set(got)), 3)
        self.assertTrue(all(os.path.dirname(p) == os.path.abspath(dest) for p in got))

    def test_账号和编号(self):
        got = {a["email"]: a["supported"] for a in outwin.list_accounts()}
        self.assertEqual(got, {"other@x.com": False, "me@x.com": True})
        self.assertEqual(outwin.detect_ids("me@x.com"), {"sent_folder_id": 2, "calendar_id": 1})
        with self.assertRaises(RuntimeError):
            outwin.detect_ids("nobody@x.com")

    def test_日历里有一个读不了_别的照常(self):
        s = NOW.replace(hour=9, minute=0, second=0)
        ok = O(Start=s, End=s + dt.timedelta(hours=1), EntryID="C2", Subject="周会", Body="")
        it = iter([O(EntryID="C1", Subject="坏的"), ok])
        items = O(Sort=lambda *a: None, IncludeRecurrences=False, Restrict=lambda f: O(GetFirst=lambda: next(it, None), GetNext=lambda: next(it, None)))
        self.box.f[outwin.F_CALENDAR].Items = items
        self.assertEqual([x["subject"] for x in outwin.fetch_calendar(1, s, s + dt.timedelta(hours=2))], ["周会"])

    def test_日程和草稿没改过就不重读_改过马上看得到(self):
        """页面开着时日历每几分钟读一次。几百场会议每次都全问一遍，Outlook 会一直卡。"""
        asked, s = [], NOW + dt.timedelta(hours=1)

        class Ev(O):
            def __getattribute__(self, n):
                if n in ("Recipients", "Body", "Location", "Attachments"):
                    asked.append(n)
                return super().__getattribute__(n)
        evs = [Ev(EntryID=f"C{i}", Start=s, End=s + dt.timedelta(hours=1), Subject=f"会{i}", Location="3 楼", MeetingStatus=1, Body="议程", LastModificationTime=NOW,
                  Recipients=List([person("a@x.com")])) for i in range(30)]
        self.box.f[outwin.F_CALENDAR].Items.xs = evs
        read = lambda: outwin.fetch_calendar(1, NOW, NOW + dt.timedelta(days=1))
        first = read()
        self.assertEqual((len(first), first[0]["content"], len(asked)), (30, "议程", 90))
        asked.clear()
        self.assertEqual((read(), asked), (first, []))
        evs[3].__dict__.update(Location="5 楼", LastModificationTime=NOW + dt.timedelta(minutes=1))
        self.assertEqual(([x["location"] for x in read()].count("5 楼"), len(asked)), (1, 3))
        asked.clear()
        with mock.patch.object(outwin.time, "time", lambda t=outwin.time.time: t() + 4000):             # 隔了一小时：重新核对一遍
            read()
        self.assertEqual(len(asked), 90)
        d = outwin.create_draft("报价", "<p>x</p>", ["a@x.com"], account="me@x.com")
        m = self.box.items["NEW1"]
        self.assertEqual([(x["id"], x["to"]) for x in outwin.list_drafts("me@x.com")], [(d, ["a@x.com"])])
        m.Subject, m.LastModificationTime = "报价二", NOW + dt.timedelta(minutes=2)
        self.assertEqual([x["subject"] for x in outwin.list_drafts("me@x.com")], ["报价二"])

    def test_日历(self):
        s = NOW + dt.timedelta(hours=1)
        ev = O(EntryID="C1", Start=s, End=s + dt.timedelta(hours=1), Subject="周会", Location="3 楼", AllDayEvent=False, IsRecurring=True, MeetingStatus=1, Body="议程",
               GetOrganizer=lambda: O(Address="boss@x.com"), Recipients=List([person("a@x.com", 1, '张"三')]))
        self.box.f[outwin.F_CALENDAR].Items.xs = [ev]
        with mock.patch.object(mail, "backend", lambda *a: outwin), mock.patch.object(engine, "load_state", lambda: {"messages": {}}), \
                mock.patch.object(engine, "load_config", lambda: {"account": "me@x.com", "calendar_id": 1}):
            got = agenda._fetch(NOW, NOW + dt.timedelta(days=1))
        self.assertEqual([x["subject"] for x in got], ["周会"])
        i = outwin.create_event(1, "[待办] 交表", s, 30, "备注", 60)
        outwin.set_event_subject(i, "[已完成] 交表")
        ev = self.box.items["NEW1"]
        self.assertEqual((ev.Subject, ev.Start, ev.ReminderMinutesBeforeStart), ("[已完成] 交表", f"{s:%Y-%m-%d %H:%M}", 60))

    def test_签名(self):
        d = os.path.join(self.tmp.name, "Signatures")
        os.makedirs(os.path.join(d, "工作_files"))
        with open(os.path.join(d, "工作_files", "logo 1.png"), "wb") as f:
            f.write(b"x")
        with open(os.path.join(d, "工作.htm"), "wb") as f:
            f.write('<html><head><meta charset="gb2312"><style>p{margin:0}</style></head><body><p>张三<img src="工作_files/logo%201.png"><img src="../../x.png"></p></body></html>'.encode("gb18030"))
        with mock.patch.object(outwin, "_sign_dir", lambda: d):
            self.assertEqual(outwin.signatures(), [{"name": "工作", "text": "张三"}])
            self.assertEqual(outwin.signature_html("../工作"), "")
            i = outwin.create_draft("x", "<p>正文</p>" + outwin.signature_html("工作"), ["a@x.com"])
            m = self.box.items["NEW1"]
            self.assertEqual([a.FileName for a in m.Attachments.xs], ["logo 1.png"])
            self.assertIn('src="cid:sign1@minddesk"', m.HTMLBody)
            self.assertNotIn("x.png", m.HTMLBody)
            m.Parent = self.box.f[outwin.F_DRAFTS]
            outwin.update_draft(i, "x", outwin.signature_html("工作"))
            self.assertEqual(m.Attachments.Count, 1)           # 改写草稿不会重复放图片

    def test_Outlook正忙会等_没响应会说明(self):
        n = []

        def busy():
            n.append(1)
            if len(n) < 3:
                raise type("E", (Exception,), {"hresult": outwin._BUSY[0]})()
            return 7
        with mock.patch.object(outwin.time, "sleep", lambda s: None):
            self.assertEqual(outwin._patient(busy), 7)
        import threading
        ev, ran = threading.Event(), []
        slow, late = outwin._com(0.2)(lambda ns: ev.wait(5)), outwin._com(0.2)(lambda ns: ran.append(1))
        for f in (slow, late):
            with self.assertRaisesRegex(RuntimeError, "没有响应"):
                f()
        ev.set()
        self.assertEqual(len(outwin.list_accounts()), 2)
        self.assertEqual(ran, [])                              # 已经放弃的操作不会过后又偷偷执行

    def test_弹出安全提示_说明原因并停下_本人点同步才再读(self):
        import threading
        self.inbox("E1", Subject="好的")
        ev = threading.Event()
        stuck = outwin._com(30, bulk=True)(lambda ns: ev.wait(20))
        with mock.patch.object(outwin, "dialog_open", lambda: True), mock.patch.object(outwin, "GIVE_UP", 0):
            with self.assertRaisesRegex(outwin.Blocked, "安全提示"):
                stuck()
        ev.set()
        self.assertTrue(outwin.held())
        with self.assertRaises(outwin.Blocked):                # 后台自己来读：直接拒绝，不去碰 Outlook
            list(mail_iter())
        self.assertTrue(outwin.list_accounts())                # 本人单独的操作照常
        outwin.resume()
        self.assertEqual(len([m for b in mail_iter() for m in b]), 1)
        outwin.settled(False)
        self.assertTrue(outwin.held())                         # 没顺利读完：继续暂停
        outwin.resume()
        outwin.settled(True)
        self.assertFalse(outwin.held())
        self.assertEqual(len([m for b in mail_iter() for m in b]), 1)

    def test_点了拒绝_不能存下残缺的邮件(self):
        class 拒绝(Exception):
            hresult, excepinfo = -2147352567, (0, "Outlook", "操作被中止", None, 0, -2147467260)

        class M(Mail):
            @property
            def Body(self):
                raise 拒绝()

            @Body.setter
            def Body(self, v):
                pass
        self.inbox("E1")
        bad = M(self.box, self.box.f[outwin.F_INBOX], "E1")
        self.box.items["E1"] = bad
        with self.assertRaises(outwin.Blocked):
            list(mail_iter())
        self.assertTrue(outwin.held())

    def test_开机启动_用系统启动项并清掉旧脚本(self):
        from mailbot import schedule
        reg, old = {}, os.path.join(self.tmp.name, "MindDesk.vbs")

        class K:
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: None

        def drop(k, n):
            if n not in reg:
                raise FileNotFoundError
            del reg[n]
        fake = O(HKEY_CURRENT_USER=1, REG_SZ=1, CreateKey=lambda *a: K(), SetValueEx=lambda k, n, z, t, v: reg.update({n: v}), DeleteValue=drop)
        open(old, "w").close()
        with mock.patch.dict(sys.modules, winreg=fake), mock.patch.object(osutil, "WIN", True), mock.patch.object(osutil, "MAC", False), \
                mock.patch.object(schedule, "_win_old", lambda: old):
            schedule.set_autostart(True)
            self.assertIn("run.py", reg["MindDesk"])
            self.assertFalse(os.path.exists(old))
            schedule.set_autostart(False)
            schedule.set_autostart(False)
            self.assertEqual(reg, {})

    def test_清理缓存只动能重新生成的(self):
        d = self.tmp.name
        keep = ["attachments/1/拆分/a", "attachments/2/原件/a", "backup/2026-01-01/state.json", "backup/程序-1.0.10/a", "backup/程序-升级前-12/a", "library.db"]
        gone = ["attachments/2/拆分/a", "attachments/2/正文图片/a", "backup/程序-1.0.9/a"]
        for p in gone + keep:
            p = os.path.join(d, p)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("x" * 100)
        os.utime(os.path.join(d, "backup", "程序-1.0.9"), (1, 1))
        with mock.patch.object(engine, "load_state", lambda: {"messages": {"1": {}}}), mock.patch.object(engine, "LOG", os.path.join(d, "run.log")):
            self.assertGreaterEqual(engine.clean_now(), 200)
        self.assertEqual([p for p in keep + gone if os.path.exists(os.path.join(d, p))], keep)

    def test_程序备份不会把每天的备份挤掉(self):
        root = os.path.join(self.tmp.name, "backup")
        for i in range(9):
            os.makedirs(os.path.join(root, f"程序-1.0.{i}"))
            os.makedirs(os.path.join(root, f"2026-01-0{i + 1}"))
        with mock.patch.object(engine, "clean_caches", lambda *a: 0), mock.patch.object(engine, "LOG", os.path.join(self.tmp.name, "run.log")):
            dst = engine.daily_backup()
        self.assertTrue(os.path.isdir(dst))
        self.assertEqual(len([x for x in os.listdir(root) if x.startswith("2")]), 7)
        self.assertEqual(len([x for x in os.listdir(root) if x.startswith("程序")]), 9)

    @unittest.skipUnless(osutil.WIN, "只在 Windows 上跑")
    def test_真实的窗口检查不报错(self):
        self.assertFalse(outwin.dialog_open())

    def test_还没连邮箱时也叫得出软件的名字(self):
        with mock.patch.object(mail, "kind", lambda *a: "imap"):
            for x in ("读取 Outlook 经典版", "读取旧版 Outlook", "关掉「新 Outlook」开关", "「Outlook（classic）」"):
                self.assertEqual(mail.wording(x), x)
            self.assertNotIn("Outlook", mail.wording("在 Outlook 里打开"))

    def test_Windows上走经典版(self):
        with mock.patch.object(osutil, "MAC", False), mock.patch.object(osutil, "WIN", True):
            self.assertIs(mail.backend({"mail": {"kind": "outlook"}}), outwin)
            self.assertEqual(mail.backend({}).__name__, "mailbot.imapbox")

    @unittest.skipUnless(osutil.WIN, "只在 Windows 上跑")
    def test_真实的COM连接(self):
        import pythoncom
        import win32com.client.dynamic as dyn
        pythoncom.CoInitialize()
        p = os.path.join(self.tmp.name, "a.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("x")
        p1 = mock.patch.object(outwin, "_METHODS", outwin._METHODS | {"GetFile"})
        p1.start()
        self.addCleanup(p1.stop)
        fs = outwin._Safe(dyn.Dispatch("Scripting.FileSystemObject")._oleobj_)
        f = fs.GetFile(p)
        self.assertLess(abs((outwin._time(f.DateLastModified) - dt.datetime.fromtimestamp(os.path.getmtime(p))).total_seconds()), 3)
        f.Name = "b.txt"                                       # 能改属性
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "b.txt")))
        for n in ("Delete", "Move"):
            with self.assertRaises(outwin.SafetyViolation):
                getattr(f, n)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "b.txt")))

    @unittest.skipUnless(osutil.WIN, "只在 Windows 上跑")
    def test_没装Outlook时说清楚(self):
        if outwin.installed():
            self.skipTest("这台电脑装了 Outlook")
        self.assertFalse(outwin.outlook_running())
        self.link.stop()
        try:
            with self.assertRaisesRegex(RuntimeError, "经典版"):
                outwin.list_accounts()
        finally:
            self.link.start()


def mail_iter():
    return outwin.iter_folder("inbox", 7)


if __name__ == "__main__":
    unittest.main()
