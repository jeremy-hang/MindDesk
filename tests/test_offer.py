"""在处理邮件的对话框里说「这类邮件以后都自动转给谁，设成自动化」：要给「设成自动化」的按钮，不能叫人去邮箱设置里弄。

真出过的事：他说「把这类邮件自动转发给各组组长，同时设置为自动化」，AI 回「已写好转发草稿；自动转发需在邮箱设置里配置」。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import unittest
from unittest import mock

import test_passed as base

from mailbot import assistant, autorules, compose, forward, llm, newmail, writer

SAY = "把这类邮件自动转发给各组的经理，并抄送主管，同时设置为自动化"
WRONG = "已写好转发草稿；自动转发需在邮箱设置里配置"


def user(*said):
    return [{"role": "user", "content": x} for x in said]


class 说了以后都自动(unittest.TestCase):
    def setUp(self):
        base.转出去.setUp(self)

    get = base.转出去.get

    def test_哪些话算(self):
        for x in (SAY, "以后这类都转给魏一", "设成自动化", "把这个设为自动化", "以后他发来的自动拆给各组", "每次收到这种都帮我转给魏一抄送钱二", "做成一条自动化"):
            self.assertTrue(autorules.wants(x), x)
        for x in ("转发给魏一，抄送钱二", "回复他：以后这类都自动转给我", "语气再正式一点", "告诉他自动转发已经配置好了", "不要自动转发", "把自动化的进展写进去", "以后注意时间", "自动化怎么用", ""):
            self.assertFalse(autorules.wants(x), x)

    def ask(self, j):
        got = []

        def run(ai, sys, *a, **k):
            got.append(sys)
            return j
        for p in (mock.patch.object(writer, "ask", run), mock.patch.object(writer, "model", lambda *a, **k: {"id": "t"})):
            p.start()
            self.addCleanup(p.stop)
        return got

    def test_处理邮件_写好这一封_再给按钮(self):
        got = self.ask({"say": WRONG, "draft": {"action": "forward", "to": ["wei@test.cn"], "cc": [], "subject": "转发：名单公示", "body": "魏一，你好：\n请查收。"}})
        r = compose.turn(self.i, user(SAY), {"action": "reply", "to": [], "cc": [], "body": ""})
        self.assertEqual((r["rule"], r["draft"]["action"], r["draft"]["to"]), (SAY, "forward", ["wei@test.cn"]))
        self.assertIn("已写好转发草稿", r["say"])
        self.assertIn("「设成自动化」", r["say"])
        self.assertNotIn("邮箱设置", r["say"])
        self.assertIn("不要叫他去邮箱里设置规则", got[0])
        self.assertNotIn("rule", compose.turn(self.i, user("转发给魏一"), {"action": "reply", "to": [], "cc": [], "body": ""}))
        self.assertEqual(compose.turn(self.i, user("以后这类都拆分给各组，设成自动化"), {"action": "reply", "to": [], "cc": [], "body": ""})["switch"], "split")

    def test_只说设成自动化_不改草稿_带上前一句(self):
        got, d = self.ask({}), {"action": "forward", "to": ["wei@test.cn"], "cc": [], "body": "写好的"}
        h = user("转发给魏一，抄送钱二", "把这个设成自动化")
        r = compose.turn(self.i, h, d)
        self.assertEqual((r["switch"], r["draft"], r["rule"], got), ("none", d, "转发给魏一，抄送钱二；把这个设成自动化", []))
        for x in (forward.chat(self.i, h, {"items": {}}), newmail.turn(h, d)):
            self.assertEqual((x["answer"], x["rule"], got), (True, r["rule"], []))

    def test_助理和拆分分发里说_也给按钮(self):
        i = self.i
        got = self.ask({"say": "已去掉乙部；自动转发需在邮箱设置里配置", "ops": []})
        r = forward.chat(i, user(SAY), {"items": {}, "whole": {}})
        self.assertEqual(r["rule"], SAY)
        self.assertNotIn("邮箱设置", r["say"])
        self.assertIn("不要叫他去邮箱里设置规则", got[0])
        with mock.patch.object(llm, "ready", lambda c: True), mock.patch.object(llm, "chat", lambda *a, **k: {"content": "点下面的按钮就能设。", "tool_calls": []}):
            a = assistant.chat(user(SAY))["actions"]
            self.assertEqual([(x["type"], x["text"]) for x in a], [("rule", SAY)])
            self.assertEqual(assistant.chat(user("今天有什么事"))["actions"], [])


if __name__ == "__main__":
    unittest.main()
