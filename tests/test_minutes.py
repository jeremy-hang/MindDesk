"""会议纪要：转写稿整理成纪要，原文随时换得回来；入会按钮不能被别的按钮盖住。数据都是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import re
import shutil
import unittest
from unittest import mock

from mailbot import agenda, defaults, engine, llm

M = {"key": "e1@2026-12-24", "event_id": "e1", "subject": "发布评审", "start": "2026-12-24T15:00:00", "end": "2026-12-24T16:00:00", "mine": False, "organizer": "", "attendees": [{"name": "苏晴", "email": "su@test.cn"}]}


class 整理纪要(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(os.path.join(engine.DATA, "meetings"), True)
        engine.save_config(defaults.fill_defaults({"account": "me@test.cn", "setup_done": True}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": [], "meetings": {
            "e1@2026-12-17": {"subject": "发布评审", "start": "2026-12-17T15:00:00", "notes": "【上周定的】\n- 旧内容"}}})
        self.said, self.ready = [], True

        def ask(ai, prompt, **k):
            self.said.append(prompt)
            return "结论\n- 照计划发布"
        for o, n, f in ((agenda, "get", lambda k: M), (llm, "ready", lambda a: self.ready), (llm, "complete", ask)):
            p = mock.patch.object(o, n, f)
            p.start()
            self.addCleanup(p.stop)

    def test_整理好存下来_原文换得回来_格式照上一次的(self):
        raw = "苏晴：我们周五发布吧，大家有没有意见。\n" * 3
        r = agenda.tidy_notes(M["key"], raw)
        got = agenda.get_notes(M["key"])
        self.assertEqual((r["notes"], got["notes"], got["raw"]), ("结论\n- 照计划发布",) * 2 + (True,))
        self.assertEqual(agenda.raw_notes(M["key"]), raw.strip())
        self.assertIn("【上周定的】", self.said[0])
        self.assertIn("苏晴", self.said[0])

    def test_很长的转写稿_分段整理_一个字不漏(self):
        lines = [f"第{i}句：讨论内容" for i in range(6000)]
        agenda.tidy_notes(M["key"], "\n".join(lines))
        self.assertGreater(len(self.said), 2)
        seen = "\n".join(self.said[:-1])
        self.assertEqual([x for x in lines if x not in seen], [])
        self.assertEqual("".join(agenda._parts("长" * 50000)), "长" * 50000)

    def test_没整理成_原来的记录不动_说清原因(self):
        agenda.save_notes(M["key"], "我随手记的")
        long = "足够长的一段会议记录，用来测试整理失败时会怎样。"
        with mock.patch.object(llm, "complete", side_effect=llm.LLMError("余额不足")), self.assertRaisesRegex(Exception, "余额不足"):
            agenda.tidy_notes(M["key"], long)
        with mock.patch.object(llm, "complete", lambda *a, **k: "  "), self.assertRaisesRegex(ValueError, "没有写出内容"):
            agenda.tidy_notes(M["key"], long)
        self.ready = False
        with self.assertRaisesRegex(ValueError, "大模型"):
            agenda.tidy_notes(M["key"], long)
        self.assertEqual((agenda.get_notes(M["key"])["notes"], agenda.raw_notes(M["key"])), ("我随手记的", ""))

    def test_粘贴很长的内容_保存时不会悄悄截掉(self):
        agenda.save_notes(M["key"], "字" * 60000)
        self.assertEqual(len(agenda.get_notes(M["key"])["notes"]), 60000)

    def test_时间线上的按钮_不浮在标题和入会上面(self):
        """真出过的事：鼠标一移上去，「会前准备 / 记纪要」盖住会议标题和「入会」，点不到入会。"""
        d = os.path.join(os.path.dirname(agenda.__file__), "static")
        with open(os.path.join(d, "app.css"), encoding="utf-8") as f:
            css = f.read()
        rule = "".join(re.findall(r"\.agtl \.aga[^{]*\{([^}]*)\}", css))
        self.assertNotRegex(rule, r"top:50%|(?<!-)right:|box-shadow")
        with open(os.path.join(d, "app.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn('${jb?`<div class="aga keep"', js)                     # 入会单独占位，一直看得见
        self.assertRegex(js, r'<div class="agm">[^\n]*</div>\$\{more\}</div>')     # 更多按钮只待在标题那一栏里


if __name__ == "__main__":
    unittest.main()
