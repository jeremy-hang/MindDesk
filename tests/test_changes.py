"""和上一期比：行、列、表的顺序怎么变都要对得上，数字要一分不差；不是前后两期的不能硬比；自动化管的邮件来了要自己比好、告诉你。"""
import sandbox                                              # 必须在最前面：用临时文件夹，不碰正式数据
import datetime as dt
import os
import random
import re
import shutil
import unittest
from unittest import mock

import openpyxl
import realbox
from mailbot import assistant, autorules, changes, defaults, engine, library, llm, mail

HEAD = ["日期", "订单号", "客户名称", "团队", "金额", "完成率"]


def rows(n=30, seed=1):
    r = random.Random(seed)
    return [[dt.datetime(2026, 11, 1) + dt.timedelta(days=i), f"DD{26000 + i}", f"客户{i:02d}有限公司", f"团队{i % 4}", r.randint(100, 9000), r.randint(1, 99) / 100] for i in range(n)]


def book(path, sheets):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for t, rs in sheets.items():
        ws = wb.create_sheet(t)
        for r in rs:
            ws.append(r)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, float) and c.value < 1:
                    c.number_format = "0%"
    wb.save(path)
    return path


class 表格(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(engine.DATA, "比表")
        shutil.rmtree(self.dir, True)

    def diff(self, old, new):
        wrap = lambda x: x if isinstance(x, dict) else {"明细": x}
        a, b = book(os.path.join(self.dir, "a.xlsx"), wrap(old)), book(os.path.join(self.dir, "b.xlsx"), wrap(new))
        return changes.books(a, b, os.path.join(self.dir, "w"))

    def one(self, old, new):
        return self.diff(old, new)["sheets"][0]

    def test_一模一样(self):
        self.assertTrue(self.one([HEAD] + rows(), [HEAD] + rows()).get("same"))

    def test_只换了顺序_插了序号列_日期写成文字_都算没变(self):
        new = rows()
        random.Random(3).shuffle(new)
        new = [[i + 1, f"{r[0].year}/{r[0].month}/{r[0].day} 0:00:00"] + r[1:] for i, r in enumerate(new)]
        s = self.one([HEAD] + rows(), [["序号"] + HEAD] + new)
        self.assertEqual((s["n_add"], s["n_del"], s["n"], s["cols"]), (0, 0, 0, []))

    def test_加两行_删一行_改一个数_合计对得上(self):
        old, new = rows(), rows()
        new[5][4] += 1000
        gone = new.pop(9)
        new = [[dt.datetime(2026, 12, 20), "DD90001", "新客户甲有限公司", "团队1", 500, .5], [dt.datetime(2026, 12, 21), "DD90002", "新客户乙有限公司", "团队2", 700, .6]] + new
        s = self.one([HEAD] + old, [HEAD] + new)
        self.assertEqual((s["n_add"], s["n_del"], s["n"]), (2, 1, 1))
        self.assertIn("新客户甲", s["add"][0]["name"])
        self.assertIn(gone[2], s["del"][0]["name"])
        c = next(c for c in s["cols"] if c["name"] == "金额")
        self.assertEqual(c["total"], [sum(r[4] for r in old), sum(r[4] for r in new)])
        self.assertEqual((c["n"], c["cells"][0]["d"]), (1, 1000.0))
        self.assertIn("客户05", c["cells"][0]["row"])
        self.assertFalse([c for c in s["cols"] if c["name"] == "完成率" and c["total"]])          # 比例不能加起来

    def test_随便怎么改_都和照着改的一样(self):
        for seed in range(12):
            with self.subTest(seed):
                r = random.Random(seed)
                old, new = rows(40, seed), rows(40, seed)
                hit = r.sample(range(40), 9)
                for i in hit[:5]:
                    new[i][4] += r.choice([-50, 7, 300])
                dead = {id(new[i]) for i in hit[5:]}
                new = [x for x in new if id(x) not in dead] + [[dt.datetime(2026, 12, 9), f"DD9{seed:03d}{k}", f"新来{k}公司", "团队0", 10 + k, .1] for k in range(3)]
                r.shuffle(new)
                order = list(range(6))
                r.shuffle(order)
                s = self.one([HEAD] + old, [[HEAD[i] for i in order]] + [[x[i] for i in order] for x in new])
                self.assertEqual((s["n_add"], s["n_del"], s["n"]), (3, 4, 5))
                self.assertEqual(next(c for c in s["cols"] if c["name"] == "金额")["total"], [sum(x[4] for x in old), sum(x[4] for x in new)])

    def test_后来补填的列_不当成一删一增(self):
        old = [["产品", "型号", "客户", "单号", "数量"]] + [[f"产品{i % 3}", f"型号{i}", "甲公司" if i % 2 else "乙公司", None if i % 3 else f"A{i}00", 0] for i in range(12)]
        new = [old[0]] + [[a, b, c, d or f"B{i}00", 5 if not d else 0] for i, (a, b, c, d, _) in enumerate(old[1:])]
        s = self.one(old, new)
        self.assertEqual((s["n_add"], s["n_del"], s["n"]), (0, 0, 8))

    def test_合计行不当成数据_表里写的合计优先(self):
        t = lambda n: [["分组", "数量"]] + [[f"第{i}组", i * n] for i in range(1, 7)] + [["合计", sum(i * n for i in range(1, 7))]]
        s = self.one(t(2), t(3))
        self.assertEqual((s["rows"], s["n"]), ([6, 6], 6))
        self.assertEqual(s["cols"][0]["total"], [42.0, 63.0])

    def test_工作表改名_多了少了_列名带日期(self):
        t = lambda d, k: [["客户", f"截至{d}回款", "备注"]] + [[f"客户{i}", i * k, ""] for i in range(1, 9)]
        d = self.diff({"明细1223": t("12.23", 10), "说明": [["写点什么", "甲"], ["乙", "丙"]]}, {"明细1224": t("12.24", 11), "待办": [["事项", "谁"], ["催款", "丁"]]})
        self.assertEqual((d["sheets_new"], d["sheets_gone"]), (["待办"], ["说明"]))
        self.assertEqual(d["sheets"][0]["cols"][0]["total"], [360.0, 396.0])

    def test_两张不相干的表_不硬比(self):
        s = self.one([["姓名", "电话", "住址"], ["甲", "1", "东"], ["乙", "2", "西"]], [["日期", "金额", "渠道"], ["1月", 5, "线上"], ["2月", 6, "线下"]])
        self.assertTrue(s.get("differ"))

    def test_几百行的明细_几秒内比完(self):
        import time
        t = time.time()
        s = self.one([HEAD] + rows(3000), [HEAD] + rows(3000)[1:])
        self.assertEqual((s["n_add"], s["n_del"]), (0, 1))
        self.assertLess(time.time() - t, 20)


class 正文(unittest.TestCase):
    OLD = "各位好：\n12月1日-12月8日新增入库7家。\n累计签约1602家，达成率112%\n12月拜访416家，拜访达成率30%\n请大家继续推进"

    def test_数字变了说得出从多少到多少(self):
        d = changes.text(self.OLD, self.OLD.replace("12月1日-12月8日", "12月9日-12月16日").replace("7家", "15家").replace("416", "619").replace("30%", "44%"))
        self.assertEqual([m["moves"] for m in d["moved"]], [[["7", "15"]], [["416", "619"], ["30%", "44%"]]])                  # 日期变了不算

    def test_没变就是没变(self):
        d = changes.text(self.OLD, self.OLD.replace("\n", "\n\n").replace("新增", "新增 "))
        self.assertEqual((d["moved"], d["add"], d["del"]), ([], [], []))

    def test_同一个模板的另一件事_不比(self):
        t = "请登录系统审批商机：{}，7日内完成\n金额：{}万元\n提交人：{}"
        self.assertIsNone(changes.text(t.format("0250943191", 14, "甲"), t.format("0250922812", 35, "乙")))

    def test_来回几句话_不比(self):
        self.assertIsNone(changes.text("好的，收到\n我周三前给你3份", "价格已维护\n请确认一下这5条"))


class 走完整流程(unittest.TestCase):
    def setUp(self):
        for d in ("attachments", "changes", "来件"):
            shutil.rmtree(os.path.join(engine.DATA, d), True)
        engine.save_config(defaults.fill_defaults({"account": realbox.ME, "my_name": "林一", "setup_done": True, "signature_name": "标准", "sent_folder_id": 1, "calendar_id": 1,
                                                   "directory": [{"name": "苏晴", "email": "su@test.cn", "groups": []}, {"name": "王五", "email": "wang@test.cn", "groups": []}]}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})
        with library.opened() as c:
            c.execute("DELETE FROM cards")
            c.commit()
        engine._SENT.clear()
        self.box, self.n = realbox.install(self), 0
        self.past = lambda d: dt.datetime.now() - dt.timedelta(days=d)
        self.box.arrive("在吗", "林一好，周五一起吃饭。", sender=("z@test.cn", "郑七"), when=self.past(9))
        engine.scan()

    def xlsx(self, name, rs):
        return book(os.path.join(engine.DATA, "来件", name), {"明细": [HEAD] + rs})

    def mail(self, day, more=0, days_ago=0.01, text="苏晴的周报，请查收附件", **k):
        i = self.box.arrive(f"团队周报-{day}", text, files=[self.xlsx(f"团队周报{day}.xlsx", rows(20 + more))], when=self.past(days_ago), **k)
        engine.scan()
        t = changes._job["t"]
        t and t.join(60)
        return i

    def notes(self):
        return [n for n in engine.load_state()["notices"] if (n.get("go") or {}).get("diff")]

    def test_设了自动化_每来一期自己比好告诉我(self):
        a = self.mail("1201", days_ago=1)
        self.assertEqual(self.notes(), [])                                    # 没设自动化的不打扰
        rid = autorules.add("changes", msg_id=a)["id"]
        self.assertEqual(engine.load_config()["learned_rules"], [])           # 只是想知道变化，不改这类邮件的分类
        b = self.mail("1208", 2)
        self.assertEqual(len(self.notes()), 1)
        n = self.notes()[0]
        self.assertIn("新增 2 行", n["text"])
        self.assertEqual(n["go"]["mid"], b)
        m = next(m for m in autorules.history(rid) if m["id"] == b)
        self.assertIn("新增 2 行", m["diff"]["line"])
        self.assertEqual(autorules._rule(rid)["runs"], 1)
        self.assertEqual(self.box.drafts, {})                                 # 只比，不写草稿、不发信
        engine.scan()
        self.assertEqual(len(self.notes()), 1)                                # 再同步不重复说

    def test_没有变化也说一声_第一期说明原因(self):
        autorules.add("changes", sender="su@test.cn", keyword="团队周报")
        self.mail("1201", days_ago=1)
        self.assertIn("没有收到过同一类", self.notes()[0]["text"])
        self.mail("1208")
        self.assertIn("没有变化", self.notes()[1]["text"])

    def test_转发的自动化也会比_草稿照写(self):
        self.mail("1201", days_ago=1)
        autorules.add("forward_to", sender="su@test.cn", keyword="团队周报", to=["wang@test.cn"])
        self.mail("1208", 3)
        self.assertEqual(len(self.box.drafts), 1)
        self.assertIn("新增 3 行", self.notes()[0]["text"])

    def test_自动化删了_关了_就不比(self):
        self.mail("1201", days_ago=1)
        rid = autorules.add("changes", sender="su@test.cn", keyword="团队周报")["id"]
        autorules.update(rid, on=False)
        self.mail("1208", 1)
        self.assertEqual(self.notes(), [])

    def test_比到一半退出_下次接着比(self):
        self.mail("1201", days_ago=1)
        autorules.add("changes", sender="su@test.cn", keyword="团队周报")
        with mock.patch.object(changes, "catch_up", lambda: None):
            self.mail("1208", 1)
        self.assertEqual(self.notes(), [])
        engine.scan()
        changes._job["t"].join(60)
        self.assertEqual(len(self.notes()), 1)

    def test_附件取不到_说清楚原因(self):
        self.mail("1201", days_ago=1)
        autorules.add("changes", sender="su@test.cn", keyword="团队周报")
        with mock.patch.object(mail, "save_attachments", side_effect=ValueError("邮箱没反应"), create=True):
            self.mail("1208", 1)
        self.assertRegex(self.notes()[0]["text"], "没有和上期比：.*附件读不了")
        with mock.patch.object(llm, "ready", lambda ai: False):
            self.assertIn("新增 1 行", changes.run(self.notes()[0]["go"]["mid"])["line"])             # 点「再试一次」就好

    def test_正文里贴的表格也比(self):
        t = lambda k: [["团队", "目标", "完成"], ["东", 10, k], ["西", 20, 5], ["南", 30, 9]]
        a = self.box.arrive("进展通报1201", "各位好，进展如下", table=t(3), when=self.past(1))
        b = self.box.arrive("进展通报1208", "各位好，进展如下", table=t(8), when=self.past(.01))
        engine.scan()
        d = changes.run(b, ai=False)
        self.assertEqual(d["prev"]["id"], a)
        s = d["files"][0]["sheets"][0]
        self.assertEqual((s["cols"][0]["name"], s["cols"][0]["total"], s["cols"][0]["cells"][0]["row"]), ("完成", [17.0, 22.0], "东"))

    def test_AI编的数字不用(self):
        self.mail("1201", days_ago=1)
        b = self.mail("1208", 2)
        with mock.patch.object(llm, "ready", lambda ai: True):
            with mock.patch.object(llm, "ask_json", lambda *a, **k: {"say": "金额涨了 98765 元"}):
                self.assertEqual(changes.run(b)["say"], "")
            with mock.patch.object(llm, "ask_json", lambda *a, **k: {"say": "多了 2 行，都是新客户"}):
                self.assertIn("新客户", changes.run(b, again=True)["say"])

    def test_回信和别的团队的周报_不当成上一期(self):
        self.mail("1201", days_ago=1)
        self.box.arrive("回复: 团队周报-1201", "收到，谢谢", sender=("wang@test.cn", "王五"), when=self.past(.9))
        self.box.arrive("甲项目情况", "进度 30%\n完成 12 项\n风险 2 个", when=self.past(.8))
        b = self.box.arrive("乙项目情况", "进度 50%\n完成 14 项\n风险 1 个", when=self.past(.01))
        engine.scan()
        self.assertIsNone(changes.before(b))

    def test_助理也能问_页面接口也通(self):
        from mailbot import web
        a = self.mail("1201", days_ago=1)
        b = self.mail("1208", 2)
        p = web._p_changes({"id": b})["result"]
        self.assertEqual((p["prev"]["id"], p["done"], p["auto"], p["can"]), (a, None, False, True))
        self.assertIn("新增 2 行", str(assistant.run_tool("compare_with_last", {"email_id": b}, engine.load_config(), [])["changes"]))
        self.assertIn("新增 2 行", web._p_changes({"id": b, "op": "run"})["result"]["line"])
        self.assertIsNone(web._p_changes({"id": a})["result"]["prev"])


if __name__ == "__main__":
    unittest.main()
