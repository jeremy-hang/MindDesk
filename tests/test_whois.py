"""表里写着、通讯录里没有的人：能不能找对、会不会找错人、存进通讯录后下次认不认得。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import base64
import io
import os
import unittest
from unittest import mock

import openpyxl

from mailbot import contacts, engine, forward, library, mail, newmail, whois

ME = "me@corp.test"


def card(i, sender, name, **k):
    return dict({"id": str(i), "time": f"2026-11-{i % 28 + 1:02d}T10:00:00", "subject": f"事项{i}", "sender": sender, "sender_name": name, "category": "info", "priority": 3,
                 "summary": "", "digest": "", "facts": "", "topics": [], "attachments": [], "body": "", "engine": "rules", "enriched": True, "source": "t", "recipients": []}, **k)


def book(rows, cols=("姓名", "任务", "数量")):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "任务"
    ws.append(list(cols))
    for r in rows:
        ws.append(list(r))
    b = io.BytesIO()
    wb.save(b)
    return base64.b64encode(b.getvalue()).decode()


class 底(unittest.TestCase):
    def setUp(self):
        self.cfg = {"account": ME, "my_name": "周本人", "mail": {"kind": "demo"}, "groups": [], "directory": [], "ai": {"enabled": False}}
        engine.save_config(self.cfg)
        engine.save_state({"messages": {}, "todos": {}})
        with library.opened() as c:
            for t in ("cards", "cards_fts"):
                c.execute(f"DELETE FROM {t}")
        whois._book.update(at=0.0, list=[], job=None, err="")
        for k, v in {"list_contacts": [], "header_people": ([], []), "find_person": []}.items():
            p = mock.patch.object(mail, k, create=True, side_effect=None, return_value=v)
            setattr(self, k, p.start())
            self.addCleanup(p.stop)

    def mails(self, *cards):
        for c in cards:
            library.add([c])

    def dirs(self, *xs, groups=()):
        c = engine.load_config()
        c["directory"] = contacts.normalize([dict(x) for x in xs])
        c["groups"] = [dict(g) for g in groups]
        contacts.derive_groups(c)
        engine.save_config(c)

    def one(self, v, by="姓名", **k):
        return whois.match([{"value": v, "by": by}], **k)["rows"][0]


class 找人(底):
    def test_来往过的同事_直接有把握(self):
        self.mails(card(1, "zs@corp.test", "San Zhang(张三)"), card(2, "zs@corp.test", "San Zhang(张三)"), card(3, "ls@corp.test", "李四-华东"), card(4, "ww@corp.test", "市场部 王五"))
        for v, e in {"张三": "zs", "张 三": "zs", "张三（上海）": "zs", "张三 1001": "zs", "李四": "ls", "王五": "ww"}.items():
            p = self.one(v)["parts"][0]
            self.assertEqual((p["sure"], len(p["found"])), (e + "@corp.test", 1), v)
        self.assertEqual(self.one("张三")["parts"][0]["found"][0]["count"], 2)

    def test_重名_外部_只像一半的都不替你定(self):
        self.mails(card(1, "zs1@corp.test", "张三"), card(2, "zs2@corp.test", "张三"), card(3, "li@other.test", "李四"), card(4, "x@corp.test", "王五丰"))
        a, b, c = (self.one(v)["parts"][0] for v in ("张三", "李四", "王五"))
        self.assertEqual((a["sure"], len(a["found"])), ("", 2))
        self.assertEqual((b["sure"], b["found"][0]["outside"], b["found"][0]["exact"]), ("", True, True))
        self.assertEqual((c["sure"], c["found"][0]["exact"]), ("", False))

    def test_公共邮箱的后缀不算同一家公司(self):
        self.cfg["account"] = "me@qq.com"
        engine.save_config(self.cfg)
        self.mails(card(1, "zs@qq.com", "张三"))
        self.assertEqual(self.one("张三")["parts"][0]["sure"], "")
        st = engine.load_state()
        st["new_mails"] = {"9": {"to": ["zs@qq.com"], "sent": True}}
        engine.save_state(st)
        self.assertEqual(self.one("张三")["parts"][0]["sure"], "zs@qq.com")                # 你给他发过信

    def test_以前邮件里带出来的收件人(self):
        self.mails(card(1, "a@corp.test", "甲某", body="发件人: 甲某 <a@corp.test>\n收件人: 赵六 <zl@corp.test>; 钱七 <qq@corp.test>\n主题: 旧"))
        self.assertEqual(self.one("钱七")["parts"][0]["sure"], "qq@corp.test")
        self.assertEqual(self.one("钱七")["parts"][0]["found"][0]["src"], "seen")

    def test_几个人写在一格(self):
        self.mails(card(1, "zs@corp.test", "张三"), card(2, "ls@corp.test", "李四"))
        for v in ("张三、李四", "张三/李四", "张三，李四", "张三\n李四"):
            r = self.one(v)
            self.assertEqual([p["sure"] for p in r["parts"]], ["zs@corp.test", "ls@corp.test"], v)
            self.assertTrue(r["person"])

    def test_部门产品不当人找_也不去问邮箱(self):
        r = whois.match([{"value": v, "by": "分组"} for v in ("外协组", "华东", "研发部/测试部", "黄金", "项目2025")], deep=True)
        self.assertEqual([x["person"] for x in r["rows"]], [False] * 5)
        self.assertEqual([len(x["parts"]) for x in r["rows"]], [1] * 5)
        self.list_contacts.assert_not_called()
        self.find_person.assert_not_called()

    def test_是你自己(self):
        self.assertTrue(self.one("周本人")["me"])

    def test_系统邮箱和自己不当候选(self):
        self.mails(card(1, "noreply@corp.test", "张三"), card(2, ME, "张三"))
        self.assertEqual(self.one("张三")["parts"][0]["found"], [])

    def test_称呼只列出来不替你定(self):
        self.mails(card(1, "lm@corp.test", "李明"), card(2, "ll@corp.test", "李雷"))
        p = self.one("李总", "负责人")["parts"][0]
        self.assertEqual((p["sure"], len(p["found"])), ("", 2))

    def test_英文名前后颠倒(self):
        self.mails(card(1, "san@corp.test", "Zhang, San"))
        self.assertEqual(self.one("San Zhang")["parts"][0]["sure"], "san@corp.test")


class 用完就关(底):
    def test_找完人不占着资料库(self):
        import sqlite3
        self.mails(card(1, "zs@corp.test", "张三"))
        real, got = sqlite3.connect, []
        with mock.patch.object(library.sqlite3, "connect", side_effect=lambda *a, **k: got.append(real(*a, **k)) or got[-1]):
            whois.match([{"value": "张三", "by": "姓名"}, {"value": "李四", "by": "姓名"}], deep=True)
            contacts.search_people(engine.load_config(), engine.load_state(), "张三")
        self.assertGreater(len(got), 2)
        for c in got:
            with self.assertRaises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")


class 问邮箱(底):
    def test_本机没有时依次去问(self):
        self.list_contacts.return_value = [{"name": "张三", "email": "zs@corp.test", "title": "主管", "department": ""}]
        self.find_person.side_effect = lambda n: [{"name": n, "email": "ls@corp.test", "title": "", "department": ""}] if n == "李四" else []
        self.header_people.return_value = ([("王五", "ww@corp.test")], [])
        self.mails(card(1, ME, "我", category="sent", recipients=["王五"]))
        ask = [{"value": v, "by": "姓名"} for v in ("张三", "李四", "王五", "赵没有")]
        self.assertEqual(whois.match(ask)["left"], ["张三", "李四", "王五", "赵没有"])
        self.list_contacts.assert_not_called()                                          # 没让它去问就不问
        r = whois.match(ask, deep=True)
        self.assertEqual([x["parts"][0]["sure"] for x in r["rows"]], ["zs@corp.test", "ls@corp.test", "ww@corp.test", ""])
        self.assertEqual((r["left"], r["more"], r["why"]), (["赵没有"], False, []))

    def test_问不成要说明原因_别的照样给(self):
        self.mails(card(1, "zs@corp.test", "张三"))
        self.list_contacts.side_effect = RuntimeError("Outlook 没有打开")
        r = whois.match([{"value": "张三", "by": "姓名"}, {"value": "李四", "by": "姓名"}], deep=True)
        self.assertEqual(r["rows"][0]["parts"][0]["sure"], "zs@corp.test")
        self.assertIn("Outlook", r["why"][0])

    def test_联系人很多时不会一直等(self):
        import time
        self.list_contacts.side_effect = lambda: time.sleep(1.5) or [{"name": "李四", "email": "ls@corp.test"}]
        t = time.monotonic()
        r = whois.match([{"value": "李四", "by": "姓名"}], deep=True, limit=0.4)
        self.assertLess(time.monotonic() - t, 1.2)
        self.assertIn("还在读", r["why"][0])
        whois._book["job"].join()
        self.assertEqual(whois.match([{"value": "李四", "by": "姓名"}], deep=True)["rows"][0]["parts"][0]["sure"], "ls@corp.test")      # 读完了，下次马上有
        self.assertEqual(self.list_contacts.call_count, 1)


class 公司地址簿(unittest.TestCase):
    """Windows 的 Outlook：能对上一个人才返回；重名、没有、只有内部地址的都不返回。"""

    def ask(self, ok=True, addr="ZS@corp.test", user=True):
        from types import SimpleNamespace as N
        from mailbot import outwin
        u = N(JobTitle="主管", Department="市场部") if user else None
        r = N(Resolve=lambda: ok, Address=addr, Name="张三", AddressEntry=N(GetExchangeUser=lambda: u))
        with mock.patch.object(outwin, "_stop", create=True):
            return outwin.find_person.__wrapped__(N(CreateRecipient=lambda n: r), "张三")

    def test_对上一个人(self):
        self.assertEqual(self.ask(), [{"name": "张三", "email": "zs@corp.test", "title": "主管", "department": "市场部"}])
        self.assertEqual(self.ask(user=False)[0]["title"], "")

    def test_对不上的不返回(self):
        self.assertEqual(self.ask(ok=False), [])

    def test_别的邮箱没有这个功能时返回空的(self):
        engine.save_config({"account": ME, "mail": {"kind": "demo"}, "groups": [], "directory": []})
        self.assertEqual(mail.find_person("张三"), [])


class 存通讯录(底):
    def book(self):
        return {x["name"]: x for x in engine.load_config()["directory"]}

    def test_新的人存进去_下次自动认出来(self):
        fid = newmail.upload("任务.xlsx", book([("张三", "甲", 1), ("李 四", "乙", 2), ("张三", "丙", 3)]))["id"]
        self.assertIsNone(newmail.analyze(fid)["values"][0]["match"] if newmail.analyze(fid)["values"] else None)
        r = whois.keep([{"value": "张三", "email": "ZS@corp.test", "name": "San Zhang", "title": "主管", "person": True}, {"value": "李 四", "email": "ls@corp.test", "person": True}])
        self.assertEqual((len(r["saved"]), r["skipped"]), (2, []))
        self.assertEqual((self.book()["张三"]["email"], self.book()["张三"]["title"]), ("zs@corp.test", "主管"))
        a = newmail.analyze(fid)
        self.assertEqual({v["value"]: v["match"]["to"] for v in a["values"]}, {"张三": ["zs@corp.test"], "李 四": ["ls@corp.test"]})

    def test_同一个邮箱不存两遍_写法不同记成也叫(self):
        self.dirs({"name": "Sam", "email": "zs@corp.test", "note": "备注留着"})
        r = whois.keep([{"value": "张三", "email": "zs@corp.test", "person": True}])
        self.assertEqual(r["saved"][0]["as"], "alias")
        x = self.book()
        self.assertEqual((len(x), x["Sam"]["aliases"], x["Sam"]["note"]), (1, ["张三"], "备注留着"))
        self.assertEqual(newmail._resolve(["张三"], engine.load_config(), set())[0], ["zs@corp.test"])
        whois.keep([{"value": "张三", "email": "zs@corp.test", "person": True}])
        self.assertEqual(self.book()["Sam"]["aliases"], ["张三"])

    def test_称呼按真名存(self):
        whois.keep([{"value": "李总", "email": "lm@corp.test", "name": "李明", "person": True}])
        self.assertEqual(self.book()["李明"]["aliases"], ["李总"])

    def test_有名字没邮箱的补上(self):
        self.dirs({"name": "张三", "email": "", "title": "老资料"})
        whois.keep([{"value": "张三", "email": "zs@corp.test", "person": True}])
        self.assertEqual([(x["name"], x["email"], x["title"]) for x in engine.load_config()["directory"]], [("张三", "zs@corp.test", "老资料")])

    def test_存进去会分不清的不存_并说明原因(self):
        self.dirs({"name": "张三", "email": "zs1@corp.test"}, {"name": "Sam", "email": "sam@corp.test"})
        r = whois.keep([{"value": "张三", "email": "zs2@corp.test", "person": True}, {"value": "张三", "email": "sam@corp.test", "person": True},
                        {"value": "李四", "email": "不是邮箱", "person": True}, {"value": "王五", "email": ME, "person": True}])
        self.assertEqual((r["saved"], len(r["skipped"])), ([], 4))
        self.assertTrue(all(x["why"] for x in r["skipped"]))

    def test_部门存成分组(self):
        self.dirs({"name": "赵抄送", "email": "cc@corp.test", "groups": ["甲组"], "relay": "cc"}, groups=[{"name": "甲组", "aliases": []}])
        r = whois.keep([{"value": "外协组", "email": "wx@corp.test", "name": "钱七", "person": False}, {"value": "乙组", "email": "cc@corp.test", "person": False}])
        self.assertEqual([x["value"] for x in r["saved"]], ["外协组"])
        self.assertIn("抄送", r["skipped"][0]["why"])
        t = {x["name"]: x for x in newmail.targets()}
        self.assertEqual((t["外协组"]["to"], t["外协组"]["kind"]), (["wx@corp.test"], "group"))

    def test_通讯录页面再保存_也叫不会丢(self):
        from mailbot import web
        self.dirs({"name": "Sam", "email": "zs@corp.test", "aliases": ["张三"]})
        web._p_directory({"contacts": engine.load_config()["directory"]})
        self.assertEqual(self.book()["Sam"]["aliases"], ["张三"])

    def test_也叫撞上真名时听真名的(self):
        self.dirs({"name": "Sam", "email": "sam@corp.test", "aliases": ["张三", "老张"]}, {"name": "张三", "email": "zs@corp.test"}, {"name": "Tom", "email": "tom@corp.test", "aliases": ["老张"]})
        t = {x["name"]: x["aliases"] for x in contacts.split_targets(engine.load_config())}
        self.assertEqual(t, {"Sam": [], "张三": [], "Tom": []})


class 认得出写人名的列(底):
    def col(self, rows, cols):
        fid = newmail.upload("表.xlsx", book(rows, cols))["id"]
        a = newmail.analyze(fid)
        return next((h["name"] for h in a["headers"] if h["col"] == a["col"]), None)

    def test_各种表头(self):
        many = [("张三", "甲", 1), ("李四", "乙", 2), ("王五", "丙", 3)]
        self.assertEqual(self.col(many, ("姓名", "任务", "数量")), "姓名")
        self.assertEqual(self.col([(b, a, c) for a, b, c in many], ("任务", "跟进负责人", "数量")), "跟进负责人")
        self.assertEqual(self.col([("张三", "赵一", 1), ("李四", "赵一", 2), ("王五", "赵二", 3)], ("员工", "主管", "数量")), "员工")
        self.assertEqual(self.col([("Kevin", "a", 1), ("Amy", "b", 2)], ("Owner", "Task", "Qty")), "Owner")
        self.assertIsNone(self.col([("销售部", "甲", 1), ("研发部", "乙", 2)], ("负责人", "任务", "数量")))                   # 列名像人，里面其实是部门
        self.assertIsNone(self.col([("黄金", "甲", 1), ("白菜", "乙", 2)], ("品类", "任务", "数量")))
        self.assertIsNone(self.col([("张三", "甲", 1), ("待定", "乙", 2), ("", "丙", 3)], ("负责人", "事项", "数量")))        # 只有一个人


class 整个流程(底):
    def test_写邮件_没有通讯录也能按姓名拆_每人只拿到自己的(self):
        self.mails(card(1, "zs@corp.test", "张三"), card(2, "ls@corp.test", "李四"))
        fid = newmail.upload("任务.xlsx", book([("张三", "甲", 1), ("李四", "乙", 2), ("张三", "丙", 3), ("张三、李四", "合做", 4), ("合计", "", 10)]))["id"]
        a = newmail.analyze(fid, col=1)
        vals = [v["value"] for v in a["values"] if not v["summary"]]
        self.assertEqual(vals, ["张三", "李四", "张三、李四"])
        rows = whois.match([{"value": v, "by": "姓名"} for v in vals])["rows"]
        pieces = [{"name": r["value"], "values": [r["value"]], "to": [p["sure"] for p in r["parts"]], "names": [p["name"] for p in r["parts"]]} for r in rows]
        with mock.patch.object(mail, "create_draft", side_effect=range(1, 9)) as mk, mock.patch.object(mail, "signature_html", return_value=""):
            newmail.save({"mode": "each", "subject": "任务", "body": "{称呼}，你好：请看附件", "pieces": pieces, "files": [{"id": fid}], "split_file": fid, "split": {"sheet": a["sheet"], "col": 1}})
        got = {}
        for c in mk.call_args_list:
            ws = openpyxl.load_workbook(c[0][4][0]).active
            got[tuple(c[0][2])] = [r[1] for r in ws.iter_rows(min_row=2, values_only=True) if r[1]]
            self.assertIn("、".join(p["names"] if (p := next(p for p in pieces if p["to"] == c[0][2])) else []), c[0][1])
        self.assertEqual(got, {("zs@corp.test",): ["甲", "丙"], ("ls@corp.test",): ["乙"], ("zs@corp.test", "ls@corp.test"): ["合做"]})

    def ask(self, j, draft=None):
        c = engine.load_config()
        c["ai"] = {"enabled": True, "active": "m", "models": [{"id": "m", "name": "假", "api_type": "openai", "base_url": "http://127.0.0.1:9/v1", "api_key": "x", "model": "m"}]}
        engine.save_config(c)
        with mock.patch.object(newmail.writer, "ask", return_value=dict({"say": "好", "to": [], "cc": [], "targets": [], "subject": "事", "body": "{称呼}，你好"}, **j)):
            return newmail.turn([{"role": "user", "content": "发一下"}], draft or {})

    def test_说按姓名拆_列名带得过去_抄送里不认识的人也列出来(self):
        fid = newmail.upload("任务.xlsx", book([("张三", "甲", 1), ("李四", "乙", 2)]))["id"]
        r = self.ask({"mode": "each", "split_col": "姓名", "targets": ["张三", "李四"], "cc": ["王五"]}, {"files": [{"id": fid, "name": "任务.xlsx"}], "split_file": fid, "mode": "each"})
        self.assertEqual((r["draft"]["mode"], r["draft"]["split_col"], r["unresolved"]), ("each", "姓名", [{"name": "王五", "as": "cc"}]))

    def test_分别发给不认识的人_不会并成一封群发(self):
        self.dirs({"name": "张三", "email": "zs@corp.test"})
        for j in ({"targets": ["张三", "李四"]}, {"targets": ["张三"], "unresolved": ["李四"]}, {"targets": ["张三"], "unresolved": [{"name": "李四"}]}):
            r = self.ask({"mode": "each", **j})
            self.assertEqual((r["draft"]["mode"], r["draft"]["targets"]), ("each", ["张三", "李四"]))
        r = self.ask({"mode": "one", "to": ["李四"], "cc": ["王五"]})
        self.assertEqual((r["draft"]["mode"], r["unresolved"]), ("one", [{"name": "李四", "as": "to"}, {"name": "王五", "as": "cc"}]))

    def test_转发拆分_认识一半_补上以后就都有份(self):
        self.dirs({"name": "张三", "email": "zs@corp.test"})
        p = os.path.join(sandbox.HOME, "任务清单.xlsx")
        with open(p, "wb") as f:
            f.write(base64.b64decode(book([("张三", "甲", 1), ("李四", "乙", 2), ("王五", "丙", 3)])))
        st = engine.load_state()
        st["messages"]["5"] = {"id": "5", "subject": "任务清单", "time": "2026-12-20T10:00:00", "sender": "b@corp.test", "sender_name": "发件人", "category": "todo", "attachments": ["任务清单.xlsx"], "snippet": ""}
        engine.save_state(st)
        run = lambda o=None: forward.prepare("5", split_opts=o)
        with mock.patch.object(mail, "save_attachments", return_value=[p], create=True), mock.patch.object(mail, "read_body", return_value="请看", create=True):
            r = run()
            sh = r["checks"][0]["sheets"][0]
            self.assertEqual((sh["mode"], sh["people"]), ("drop", {"col": 1, "name": "姓名", "n": 3}))      # 认得的太少，不自己拆，但认得出这一列写的是人
            self.assertIn("姓名", forward.none_why(r))
            sheets = lambda **k: {"任务清单.xlsx": {"sheets": {sh["sheet"]: {"mode": "split", "col": 1, **k}}}}
            self.assertEqual(run(sheets(own=True))["new_objects"], ["李四", "王五"])
            whois.keep([{"value": "李四", "email": "ls@corp.test", "person": True}])                 # 存进通讯录的：重拆就认得
            r = run()
            self.assertEqual(r["checks"][0]["sheets"][0]["unknown"], {"王五": 1})
            self.assertEqual({i["group"]: i["to"] for i in r["items"] if any(f["rows"] for f in i["files"])}, {"张三": ["zs@corp.test"], "李四": ["ls@corp.test"]})
            r = run(sheets(own=True))                                                                 # 不存的：单独成一份
            self.assertEqual(sorted(i["group"] for i in r["items"] if any(f["rows"] for f in i["files"])), ["张三", "李四", "王五"])
            self.assertEqual(r["new_objects"], ["王五"])


if __name__ == "__main__":
    unittest.main()
