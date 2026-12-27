"""你在发出的邮件里答应别人的事：写得明确的才记，客套话、别人的事、做完的事都不记；后来办了会问你。从写信发出走到待办。"""
import sandbox                                              # 必须在最前面：用临时文件夹，不碰正式数据
import datetime as dt
import os
import unittest
from unittest import mock

import realbox
from mailbot import compose, defaults, engine, library, llm, newmail, promises, waits

AT = dt.datetime(2026, 12, 23, 10, 0)                      # 周三
YES = {
    "报价单我明天上午发给您": "12-24", "我周五前给你答复": "12-25 18:00", "好的，稍后把合同发你": "12-23 18:00", "这份数据我今天下班前整理好发给您": "12-23",
    "我会尽快把修改后的方案发给你": None, "收到，我们这边下周二之前提供测试报告给贵司": "12-29", "下周一我把名单补给你": "12-28", "另外，样品我们会在12月28日前寄给您": "12-28",
    "我先核对一下，晚点回复你": "12-23", "明天我把会议纪要同步给大家": "12-24", "改好以后我发你一版": None, "我争取月底前完成验收": "12-31", "1. 发票我25号寄给你": "12-25",
    "请查收附件。剩下两张表我后天补发给你": "12-25", "这个问题我确认后，周四给你准信": "12-24"}
NO = """请您明天把报价发给我
您周五前给我答复就行
昨天已经把合同发给您了
报价单已发您，请查收
如果需要，我可以明天发给您
后续有进展及时同步给你
后续进展我及时向你同步
有问题随时联系我
祝您周末愉快
麻烦你周五前反馈给我
张三会在明天把表发给你们
财务明天把发票寄给您
小王会尽快把表发给你
系统会在每天早上发给大家
我们需要在下周五前完成调研
能不能明天给你？
这个我明天给不了你
我觉得还是按照之前给你的模板来
我刚才给你打了电话
我们计划明年扩大合作
本周五下午三点开会，我们在三楼
各位同事请于周五前提交
上周我给你发过一版
我明天不在公司
附件是我们的方案，供您参考
我周五给你的那份表有错，以这份为准
写好总结，必须先搞清楚领导给你出这道题的意图：""".split("\n")


class 认得准(unittest.TestCase):
    def test_答应了的_和日子(self):
        for s, day in YES.items():
            with self.subTest(s):
                r = promises.find(s, AT)
                self.assertEqual(len(r), 1)
                got = r[0]["deadline"]
                self.assertTrue(got is None if day is None else f"{got:%m-%d %H:%M}".startswith(day), got)

    def test_不是答应的(self):
        for s in NO:
            with self.subTest(s):
                self.assertEqual(promises.find(s, AT), [])

    def test_下班以后说稍后_算到下一个工作日(self):
        r = promises.find("稍后我把合同发你", dt.datetime(2026, 12, 25, 21, 0))      # 周五晚上
        self.assertEqual(r[0]["deadline"], dt.datetime(2026, 12, 28, 12, 0))

    def test_一封里不会记一堆(self):
        self.assertEqual(len(promises.find("\n".join(YES), AT)), promises.MOST)


class 走完整流程(unittest.TestCase):
    def setUp(self):
        engine.save_config(defaults.fill_defaults({"account": realbox.ME, "my_name": "林一", "setup_done": True, "signature_name": "标准", "sent_folder_id": 1, "calendar_id": 1, "allow_send_after_confirm": True,
                                                   "directory": [{"name": "苏晴", "email": "su@test.cn", "groups": []}, {"name": "王五", "email": "wang@test.cn", "groups": []}]}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})
        with library.opened() as c:
            c.execute("DELETE FROM cards")
            c.commit()
        engine._SENT.clear()
        compose._OUT.clear()
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        self.box = realbox.install(self)
        self.box.arrive("在吗", "林一好", sender=("wang@test.cn", "王五"), when=dt.datetime.now() - dt.timedelta(hours=3))
        engine.scan()

    def go(self, draft_id):
        p = compose.send_prepare(draft_id)
        n = len(self.box.sent)
        compose.send_confirm(draft_id, p["token"])
        self.assertEqual(len(self.box.sent), n + 1)
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        engine.scan()

    def write(self, body, to="su@test.cn", subject="报价", files=()):
        self.go(newmail.save({"mode": "one", "to": [to], "cc": [], "subject": subject, "body": body, "files": list(files)})[0]["draft_id"])

    def mine(self):
        return [t for t in engine.load_state()["todos"].values() if t.get("promise")]

    def upload(self, name):
        import base64
        return newmail.upload(name, base64.b64encode(b"x").decode())["id"]

    def test_写信答应_记进待办_再发过去就问办完没(self):
        self.write("苏晴好：\n\n资料收到了。报价单我明天整理好发给您。")
        t, = self.mine()
        tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        self.assertEqual((t["status"], t["deadline"][:10], t["people"]), ("open", tomorrow, ["苏晴"]))
        self.assertEqual(t["title"], "答应苏晴：报价单整理好发给您")             # 不留「明天」：过一天就不对了
        self.assertIn("报价单我明天整理好发给您", t["detail"])
        self.assertTrue([n for n in engine.load_state()["notices"] if (n.get("go") or {}).get("todo") == t["id"]])
        engine.scan()
        self.assertEqual(len(self.mine()), 1)                                  # 再同步不重复记
        self.write("王五好，报价单见附件", to="wang@test.cn", files=[self.upload("报价单.xlsx")])
        self.assertEqual(self.mine()[0]["status"], "open")                     # 发给别人的不算
        self.write("苏晴好，周五一起吃饭", subject="吃饭")
        self.assertEqual(self.mine()[0]["status"], "open")                     # 说的是别的事
        self.write("苏晴好：\n\n报价单见附件，请查收。", files=[self.upload("报价单.xlsx")])
        t, = self.mine()
        self.assertEqual(t["status"], "suspected")                             # 只是问一句，不替你划掉
        self.assertIn("又给对方发了", t["suspect_reason"])

    def test_回信里答应的也记_原文里对方说的不算(self):
        i = self.box.arrive("合同进度", "林一好，我明天把合同发给你。", when=dt.datetime.now() - dt.timedelta(hours=1))
        engine.scan()
        self.go(compose.save(i, {"action": "reply", "to": ["su@test.cn"], "cc": [], "subject": "回复: 合同进度", "body": "苏晴好：\n\n收到，我后天前给你答复。", "quote": True})["draft_id"])
        self.assertEqual([t["promise"]["say"] for t in self.mine()], ["我后天前给你答复"])

    def test_不在联系人里的_用往来邮件里的名字(self):
        self.box.arrive("你好", "林一好", sender=("zq@out.cn", "郑七七"), when=dt.datetime.now() - dt.timedelta(hours=1))
        engine.scan()
        self.write("你好，样品我周五前寄给你。", to="zq@out.cn")
        self.assertEqual([t["title"] for t in self.mine()], ["答应郑七七：样品寄给你"])

    def test_又回一句再等等_不当成办完了(self):
        self.write("苏晴好，合同我明天发给您。", subject="合同")
        self.write("苏晴好，合同还在盖章，我后天发给您。", subject="合同")
        self.assertEqual([t["status"] for t in self.mine()], ["open", "open"])

    def test_关掉就不记_等待回复照旧(self):
        cfg = engine.load_config()
        engine.save_config(dict(cfg, track_promises=False))
        self.write("苏晴好，报价我明天发给您。")
        self.assertEqual(self.mine(), [])

    def test_删掉的不会又冒出来(self):
        from mailbot import manual
        self.write("苏晴好，报价我明天发给您。")
        manual.delete(self.mine()[0]["id"])
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        engine.scan()
        self.assertEqual(self.mine(), [])

    def test_记到一半退出_下次接着记(self):
        with mock.patch.object(waits, "track_sent", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.write("苏晴好，报价我明天发给您。")
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        engine.scan()
        self.assertEqual(len(self.mine()), 1)

    def test_AI说不是就不记_AI没回应按规则记(self):
        with mock.patch.object(llm, "ready", lambda ai: True), mock.patch.object(waits, "needs_reply", lambda *a: (False, None, "")):
            with mock.patch.object(llm, "ask_json", lambda *a, **k: {"items": [{"i": 0, "yes": False}]}):
                self.write("苏晴好，报价我明天发给您。", subject="一")
            self.assertEqual(self.mine(), [])
            with mock.patch.object(llm, "ask_json", lambda *a, **k: {"items": [{"i": 0, "yes": True, "title": "把报价发给苏晴"}]}):
                self.write("苏晴好，报价我明天发给您。", subject="二")
            self.assertEqual([t["title"] for t in self.mine()], ["把报价发给苏晴"])
            with mock.patch.object(llm, "ask_json", side_effect=OSError("断网")):
                self.write("苏晴好，合同我明天寄给您。", subject="三")
            self.assertEqual(len(self.mine()), 2)


if __name__ == "__main__":
    unittest.main()
