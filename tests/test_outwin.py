"""Windows 上读 Outlook 经典版（outwin.py）：用一套模拟的 Outlook 逐项核对，Mac 上也能跑；
在 Windows 上另外用系统自带的 COM 对象核对真实的连接、时间和拦截。"""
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
        self.xs.append(self.make(*a))
        return self.xs[-1]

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

    def Delete(self):
        raise AssertionError("不该执行到这里")

    Move = Reply = ReplyAll = Forward = Delete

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

    def GetTable(self, flt):
        self.flt = flt
        rows = sorted(((x.EntryID, x.Subject, x.ReceivedTime, x.MessageClass) for x in self.Items.xs), key=lambda r: r[2], reverse=True)
        t = O(Columns=List([O(Name=n) for n in ("EntryID", "Subject")]), EndOfTable=False, Sort=lambda *a: None)
        t.Columns = List([O(Name=n) for n in ("EntryID", "Subject", "MessageClass")], make=lambda n: O(Name=n))

        def arr(n):
            t.EndOfTable = True
            return tuple((e, s, c, tm) for e, s, tm, c in rows)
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
                    Categories=List(make=lambda n: O(Name=n)), GetItemFromID=self.get)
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
        self.ps = [mock.patch.object(engine, "DATA", self.tmp.name), mock.patch.object(engine, "load_config", lambda: {"account": "me@x.com"}),
                   mock.patch.object(outwin, "_connect", lambda: self.box.app)]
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

    def test_整批读不了要报错_单封读不了跳过(self):
        self.inbox("E1", Subject="好的")
        bad = self.inbox("E2")
        del bad.__dict__["Recipients"]
        self.assertEqual([m["subject"] for b in mail_iter() for m in b], ["好的"])
        self.box.items.pop("E1")
        with self.assertRaises(RuntimeError):
            list(mail_iter())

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
        m.Parent = self.box.f[outwin.F_DELETED]
        self.assertTrue(outwin.message_states([i])[i]["deleted"])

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
        self.assertEqual(re.findall(r"\._o\.(\w+)", src), ["Send"])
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
        self.assertEqual(self.box.sent, [])
        d.Sent = True
        self.assertFalse(outwin.drafts_exist([i])[i])
        with self.assertRaises(RuntimeError):
            outwin.update_draft(i, "x", "y")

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
        outwin.set_category(i, "待办")
        outwin.set_category(i, "待办")
        self.assertEqual(re.split("[,;] ", m.Categories), ["红色", "待办"])
        outwin.set_category(i, "待办", False)
        self.assertEqual(m.Categories, "红色")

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
        fs = outwin._Safe(dyn.Dispatch("Scripting.FileSystemObject"))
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
        self.ps[2].stop()
        try:
            with self.assertRaisesRegex(RuntimeError, "经典版"):
                outwin.list_accounts()
        finally:
            self.ps[2].start()


def mail_iter():
    return outwin.iter_folder("inbox", 7)


if __name__ == "__main__":
    unittest.main()
