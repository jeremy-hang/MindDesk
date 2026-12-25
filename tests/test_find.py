"""顶部搜索框：以前经常什么都查不到，这里把该找得到的都固定下来。数据都是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import copy
import datetime as dt
import os
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import agenda, defaults, engine, find, library, mail  # noqa: E402

T = lambda d: (dt.datetime.now() - dt.timedelta(days=d)).isoformat(timespec="seconds")
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mailbot", "static")


class 查找(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = defaults.fill_defaults({"account": "me@x.com", "setup_done": True, "directory": [{"name": "李一", "email": "li@x.com", "groups": ["研发部"], "title": "经理"}]})
        m = lambda i, s, d, **k: dict({"id": i, "subject": s, "time": T(d), "sender": "su@x.cn", "sender_name": "苏晴", "category": "todo", "summary": "", "snippet": "", "attachments": []}, **k)
        self.st = {"messages": {"1": m("1", "第三季度激活提升目标达成", 1), "2": m("2", "回复：第三季度激活提升目标达成", 0), "3": m("3", "见附件", 2, snippet="合同第七条要改", attachments=["供应商名单.xlsx"])},
                   "todos": {"a": {"id": "a", "title": "推动第三季度激活提升目标达成", "status": "open", "created": T(1)}, "b": {"id": "b", "title": "交验收材料", "status": "done", "done_at": T(3)},
                             "c": {"id": "c", "title": "交验收材料", "status": "open", "merged_into": "b"}}}
        self.ps = [mock.patch.object(engine, "load_config", lambda: copy.deepcopy(cfg)), mock.patch.object(engine, "load_state", lambda: copy.deepcopy(self.st)), mock.patch.object(engine, "log", lambda *a: self.fail(a)),
                   mock.patch.object(engine, "DATA", self.tmp.name), mock.patch.object(library, "DB", os.path.join(self.tmp.name, "l.db")), mock.patch.object(library, "_ready", False),
                   mock.patch.object(agenda, "_cache", [{"data": [{"key": "k", "subject": "方案评审会", "start": T(-1), "attendees": [{"name": "李一"}]}]}]),
                   mock.patch.object(agenda, "_fetch", lambda *a: self.fail("为了搜索去读了日历")), mock.patch.object(mail, "read_body", lambda *a, **k: self.fail("为了搜索去读了邮箱"))]
        for p in self.ps:
            p.start()
        library.add([{"id": "old", "time": T(150), "subject": "去年的报价单", "sender": "wang@x.cn", "sender_name": "王二", "recipients": ["我"], "category": "fyi", "summary": "", "body": "三号方案每台一千二"},
                     {"id": "s", "time": T(40), "subject": "合作条款", "sender": "me@x.com", "sender_name": "我", "recipients": ["赵小明"], "category": "sent", "summary": "", "body": "请看"}])

    def tearDown(self):
        for p in reversed(self.ps):
            p.stop()
        self.tmp.cleanup()

    def ids(self, q, k=None):
        return [x["id"] for g in find.find(q)["groups"] if k in (None, g["k"]) for x in g["items"]]

    def test_没写完_多写少写一两个字_都找得到(self):
        for q in ("第三季度激活提升目", "第三季度激活提升的目标达成", "推动第三季度激活目标达成"):
            self.assertIn("a", self.ids(q, "todo"), q)
            self.assertTrue(self.ids(q, "mail"), q)

    def test_几个词不分先后_口语字去掉(self):
        self.assertEqual(self.ids("激活 苏晴", "mail"), self.ids("苏晴 激活", "mail"))
        for q in ("帮我找一下关于报价单的邮件", "王二发来的报价单", "报价单在哪里？"):
            self.assertEqual(self.ids(q, "mail"), ["old"], q)

    def test_旧邮件_发出的_正文_附件名_已完成的_联系人_日程(self):
        self.assertEqual(self.ids("一千二"), ["old"])
        self.assertEqual(self.ids("赵小明"), ["s"])
        self.assertEqual(self.ids("供应商名单", "mail"), ["3"])
        self.assertEqual(self.ids("验收材料"), ["b"])                       # 合并掉的那条不出现
        self.assertIn("li@x.com", self.ids("研发部"))
        self.assertEqual(self.ids("评审会"), ["k"])
        x = find.find("第七条")["groups"][0]["items"][0]
        self.assertIn("第七条", x["why"])                                   # 标题里没有的，说明是哪里对上的

    def test_同一件事的来往只列一条(self):
        x = find.find("激活提升")["groups"]
        m = next(g for g in x if g["k"] == "mail")["items"]
        self.assertEqual((len(m), m[0]["n"]), (1, 2))

    def test_找不到就是找不到_不拿不相干的充数(self):
        for q in ("火星移民", "zzz", "", "  ，。", "的"):
            self.assertEqual(self.ids(q), [], q)
        self.assertEqual(find.find("2031")["groups"], [])
        r = find.find("报价单 火星移民")
        self.assertTrue(r["loose"] and self.ids("报价单 火星移民") == ["old"])   # 只对上一半的会标明

    def test_特殊字符不出错_很多邮件也快(self):
        for q in ("%_'\"*", "a\\b[", "(((", "x" * 5000):
            find.find(q)
        library.add([{"id": f"n{i}", "time": T(i % 170), "subject": f"第{i}批进度表", "sender": "a@x.cn", "sender_name": "甲", "recipients": ["我"], "category": "fyi", "summary": "进度", "body": "正文内容" * 80} for i in range(5000)])
        t = time.time()
        self.assertTrue(self.ids("进度表 甲"))
        self.assertLess(time.time() - t, 1.5)


class 搜索框界面(unittest.TestCase):
    def test_图标颜色的样式名不和别的重名(self):
        css, js = (open(os.path.join(STATIC, f), encoding="utf-8").read() for f in ("app.css", "app.js"))
        self.assertIn('class="oic o-${c}"', js)                              # 以前叫 brand，和左上角标志重名，图标就歪了
        for c in set(re.findall(r"oic\('[a-z]+','([a-z]+)'\)", js)) | set(re.findall(r"\['[^']+','[a-z]+','([a-z]+)'\]", js[js.index("const OM_G="):js.index("const OM_PAGES=")])):
            self.assertIn(f".oic.o-{c}{{", css, c)

    def test_能搜到的设置页都真的存在(self):
        js = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
        pages = js[js.index("const OM_PAGES="):js.index("const omAsks=")]
        names = {n for g in re.findall(r"\['[^']+',\[([^\]]+)\]\]", js[js.index("const SETG="):js.index("let SETI=")]) for n in re.findall(r"'([^']+)'", g)}
        for n in re.findall(r"goSet\('([^']+)'\)", pages):
            self.assertIn(n, names)


class 粗筛不漏(unittest.TestCase):
    """几万封邮件时先在资料库里粗筛一遍再细算。粗筛只许多、不许少：结果必须和一张张全看过的一模一样。"""

    def test_和全看一遍的结果一样(self):
        import random
        rnd = random.Random(5)
        words = ["场地", "租赁", "合同", "季度", "返点", "奖励", "项目", "进展", "通报", "Budget", "AI", "v2.5", "2026", "审批"]
        some = lambda n: "".join(rnd.choice(words) + rnd.choice(["", " ", "，"]) for _ in range(n))
        cards = [{"id": f"f{i}", "time": T(i % 90), "subject": some(3), "sender": rnd.choice(["su@x.cn", "Wang@X.cn"]), "sender_name": rnd.choice(["苏 晴(苏晴-行政部)", "Wang Er(王二)", "赵小明"]),
                  "recipients": ["郑七"] if i % 5 == 0 else [], "category": "sent" if i % 5 == 0 else "fyi", "summary": some(2), "facts": [some(1)], "topics": [some(1)],
                  "attachments": [rnd.choice(['报价"终稿".xlsx', "清单\\\\旧.pdf", "Ａ计划.docx"])], "body": some(12)} for i in range(300)]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(library, "DB", os.path.join(d, "l.db")), mock.patch.object(library, "_ready", False), mock.patch.object(engine, "load_state", lambda: {}), \
                mock.patch.object(engine, "load_config", lambda: {}), mock.patch.object(engine, "DATA", d), mock.patch.object(agenda, "_cache", []):
            library.add(cards)
            all_ = lambda q, c, where=(), args=(), cols="*", order="": c.execute(f"SELECT {cols} FROM cards {'WHERE ' + ' AND '.join(where) if where else ''} {order}", list(args)).fetchall()
            for q in ["苏晴 合同", "王二发的季度返点奖励", "budget", "租赁合同审批", "报价终稿", "ａ计划", "v2.5", "场地租赁奖励", "赵小明 项目进展通报", "郑七", "旧.pdf", "没有的东西"]:
                got = find.find(q)["groups"], library.search(q, limit=50), library.search(q, days=30, category="fyi")
                with mock.patch.object(find._Query, "cards", all_):
                    want = find.find(q)["groups"], library.search(q, limit=50), library.search(q, days=30, category="fyi")
                self.assertEqual(got, want, q)
                self.assertEqual(bool(got[1]), q != "没有的东西", q)


if __name__ == "__main__":
    unittest.main()
