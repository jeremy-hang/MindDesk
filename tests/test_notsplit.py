"""没必要拆的邮件不能自己拆，更不能给每个分组各写一封空话。

真出过的事：有一条「某人发来的预测更新，拆开分发」。同一个人又发来一封进展通报（同名的来过好几封，从没归过这一类），
AI 说它也是「预测更新」，依据是上次自己猜的那封。里面没有能拆的表，程序就给通讯录里每个分组各写了一封「请查收」。
从收信走到草稿箱（realbox）。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import unittest
from unittest import mock

import test_journey as base

from mailbot import autorules, engine, llm

TEXT = "各位好\n截止目前的进展如下，整体完成 133%，比两周前高 1%。\n苏晴"


class 不该拆的(unittest.TestCase):
    get = base.走完整流程.get

    def setUp(self):
        base.走完整流程.setUp(self)
        self.asked = []

    def rule(self, send=False):
        rid = autorules.add("split", sender="su@test.cn", keyword="预测更新")["id"]
        cfg = engine.load_config()
        r = next(x for x in cfg["auto_rules"] if x["id"] == rid)
        if send:
            r["send_to"] = {g: {"to": [f"{e}@test.cn"], "cc": []} for g, (e, _) in base.TEAMS.items()}
            r["send"] = autorules._sig(r)
        engine.save_config(cfg)
        return rid

    def ai(self, hit=True):
        """AI 总说「是同一类」（最坏的情况）。"""
        def answer(ai, p, **k):
            p = p if isinstance(p, str) else p[-1]["content"]
            if "【自动化】编号｜发件人｜关键词" in p:
                self.asked.append(p)
                return {"hits": [{"i": 0, "rule": "R0", "why": "数据一样"}] if hit else []}
            raise ValueError("别的不管")
        for x in (mock.patch.object(llm, "ready", lambda c: True), mock.patch.object(llm, "ask_json", answer)):
            x.start()
            self.addCleanup(x.stop)

    def said(self, i):
        return "".join(n["text"] for n in engine.load_state()["notices"] if (n.get("go") or {}).get("mid") == i)

    def test_同名的以前来过没归这一类_不再问AI_不写草稿(self):
        self.get("进展通报", TEXT)
        self.rule(send=True)
        self.ai()
        self.get("进展通报", TEXT)
        self.assertEqual((self.asked, self.box.drafts, self.box.sent), ([], {}, []))

    def test_同名的以前自己拆开发过_照样让AI看(self):
        i = self.get("最新一版数据", files=[base.xlsx("数据1223.xlsx", base.table())])
        with engine._lock:
            st = engine.load_state()
            st["messages"][i]["actions"] = [{"type": "relay", "state": "sent", "groups": ["设计组"], "to": ["d@test.cn"], "draft_id": "1"}]
            engine.save_state(st)
        self.rule()
        self.ai()
        self.get("最新一版数据", files=[base.xlsx("数据1224.xlsx", base.table())])
        self.assertEqual((len(self.asked), len(self.box.drafts)), (1, 3))

    def test_AI认成这一类_可是没东西拆_一封都不写_写明原因(self):
        self.rule(send=True)
        self.ai()
        i = self.get("进展通报", TEXT)
        self.assertEqual((len(self.asked), self.box.drafts, self.box.sent), (1, {}, []))
        self.assertIn("没有能按分组拆开的表格", self.said(i))
        self.assertIn("点「转发」", self.said(i))

    def test_主题对得上_可是没东西拆_也不写(self):
        self.rule()
        for text, files in ((TEXT, []), ("请转发给各组，25日前反馈。", []), (TEXT, [base.xlsx("数据.xlsx", [["项目", "数量"], ["样品一", 3], ["样品二", 5]])])):
            with self.subTest(text=text, files=files):
                i = self.get("预测更新", text, files=files)
                self.assertEqual((self.box.drafts, self.box.sent), ({}, []))
                self.assertTrue(self.said(i))

    def test_AI认出来的_拆得开也先留草稿(self):
        self.rule(send=True)
        self.ai()
        i = self.get("最新一版数据", files=[base.xlsx("数据1224.xlsx", base.table())])
        self.assertEqual((len(self.box.drafts), self.box.sent), (3, []))
        self.assertIn("主题里没有「预测更新」", self.said(i))
        i = self.get("预测更新", files=[base.xlsx("数据1225.xlsx", base.table())])      # 主题对得上的照常发
        self.assertEqual(len(self.box.sent), 3, self.said(i))

    def test_AI自己猜的_不当成以后的例子(self):
        self.rule()
        self.ai()
        self.get("预测更新", files=[base.xlsx("数据1224.xlsx", base.table())])
        self.get("去年那版", files=[base.xlsx("数据1225.xlsx", base.table())])
        self.get("又一封", TEXT)
        self.assertEqual(len(self.asked), 2)
        head = self.asked[-1].split("【新邮件】")[0]
        self.assertIn("预测更新", head)
        self.assertNotIn("去年那版", head)

    def test_没设自动化的转发邮件_说不出内容的不写(self):
        cfg = engine.load_config()
        cfg["auto_create_forward_drafts"] = True
        engine.save_config(cfg)
        i = self.get("名单", "请转发给设计组、研发组。")
        for d in self.box.drafts.values():
            self.assertNotRegex(d["html"], "转发苏晴的邮件《名单》，请查收")
        self.assertIsNotNone(i)


if __name__ == "__main__":
    unittest.main()
