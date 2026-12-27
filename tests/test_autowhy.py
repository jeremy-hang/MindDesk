"""自动拆分没直接发出去时：该发的别拦，该拦的说清楚是哪张表、哪几行、为什么；表格随时点得开。数据都是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import shutil
import unittest
from unittest import mock

import openpyxl

from mailbot import autorules, defaults, engine, forward, llm, mail, notices

FILE = "汇总进度1223.xlsx"


class 没自动发要说清楚(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(os.path.join(engine.DATA, "attachments"), True)
        gs = [{"name": n, "contacts": [{"name": n + "对接", "email": f"{i}@test.cn"}]} for i, n in enumerate(("设计组", "研发组"))]
        cfg = defaults.fill_defaults({"account": "me@test.cn", "setup_done": True, "groups": gs, "directory": [dict(c, groups=[g["name"]], relay="to") for g in gs for c in g["contacts"]], "allow_send_after_confirm": True, "allow_auto_send": True})
        engine.save_config(cfg)
        engine.save_state({"messages": {"71": {"id": "71", "sender": "su@test.cn", "sender_name": "苏晴", "subject": "汇总进度", "category": "forward", "time": dt.datetime.now().isoformat(),
                                               "attachments": [FILE], "actions": [], "snippet": "请分给各组"}}, "todos": {}, "draft_index": {}, "notices": []})
        forward._PREPS.clear()
        self.made, self.sent, self.ai, self.asked = {}, [], None, 0

        def make(subject, html, to, cc=None, files=None, **k):
            i = str(len(self.made) + len(getattr(self, "gone", ())) + 1)           # 删掉的草稿，编号不会再给别的用
            self.made[i] = {"subject": subject, "to": list(to), "cc": list(cc or []), "files": list(files or []), "html": html}
            return i

        def ask(*a, **k):
            self.asked += 1
            return self.ai
        for o, n, f in ((mail, "create_draft", make), (mail, "draft_info", lambda i: self.made[i]), (mail, "send_confirmed_draft", self.sent.append), (mail, "for_draft", mock.MagicMock()),
                        (mail, "read_body", lambda *a: "请分给各组"), (mail, "header_people", lambda i: ([], [])), (mail, "signature_html", lambda *a: ""), (mail, "get_recipients", lambda i: ([], [])),
                        (engine, "ai_conf", lambda c=None: {"enabled": True, "base_url": "x", "api_key": "x", "model": "x"}), (llm, "ask_json", ask), (llm, "chat", mock.Mock(side_effect=llm.LLMError("检查里不联网"))),
                        (notices.osutil, "notify", lambda *a, **k: None)):
            p = mock.patch.object(o, n, f, create=True)
            p.start()
            self.addCleanup(p.stop)

    def table(self, *extra, second=None):
        d = os.path.join(engine.DATA, "attachments", "71", "原件")
        os.makedirs(d, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "进度"
        ws.append(["分组", "负责人", "事项", "数量"])
        for i in range(6):
            ws.append([("设计组", "研发组")[i % 2], ("李一一", "周五五")[i // 3], f"事项{i}", i])
        for x in extra:
            ws.append(x)
        if second:
            w2 = wb.create_sheet("备注")
            for x in second:
                w2.append(x)
        wb.save(os.path.join(d, FILE))

    def run_it(self):
        rid = autorules.add("split", sender="su@test.cn", keyword="汇总进度")["id"]
        cfg = engine.load_config()
        r = cfg["auto_rules"][0]
        r["send_to"] = {g: {"to": [f"{i}@test.cn"], "cc": []} for i, g in enumerate(("设计组", "研发组"))}
        r["send"] = autorules._sig(r)
        engine.save_config(cfg)
        engine.auto_forward_one("71", dict(r, id=rid), "汇总进度")
        st = engine.load_state()
        return autorules.note_of(st["messages"]["71"], st), [n["text"] for n in st["notices"]]

    def plan(self, col=1, **mp):
        self.ai = {"sheets": [{"file": FILE, "sheet": "进度", "mode": "split", "col": col}], "map": mp, "say": "ok"}

    def test_公式错误值_AI说不用管_照常发出(self):
        """真出过的事：分组列有几行是公式错误，AI 说忽略，拆出来一模一样，却被当成换了拆法、没有发。"""
        self.table(["#REF!", "", "作废", 1], ["#N/A", "", "作废", 1])
        self.plan(**{"#REF!": "忽略", "#N/A": "忽略"})
        note, said = self.run_it()
        self.assertEqual(self.asked, 1)
        self.assertEqual((note, len(self.sent)), (None, 2), said)

    def test_AI想把能拆的表丢掉_不听它的(self):
        self.table(second=[["分组", "说明"], ["设计组", "一"], ["研发组", "二"]])
        self.plan()
        self.ai["sheets"].append({"file": FILE, "sheet": "备注", "mode": "drop"})
        note, _ = self.run_it()
        self.assertEqual((self.sent, note), (["1", "2"], None))
        for d, g in (("1", "设计组"), ("2", "研发组")):
            wb = openpyxl.load_workbook(self.made[d]["files"][0])
            self.assertEqual({r[0].value for ws in wb for r in ws.iter_rows(min_row=2)}, {g})
            self.assertEqual(wb.sheetnames, ["进度", "备注"])

    def test_AI换了一列_说得出从哪列换到哪列(self):
        self.table()
        prep = forward.prepare("71")
        w, = forward._where_ai("71", prep, {"split_opts": {FILE: {"sheets": {"进度": {"mode": "split", "col": 2}}, "value_map": {}}}})
        self.assertEqual((w["file"], w["sheet"]), (FILE, "进度"))
        self.assertTrue("「分组」" in w["text"] and "「负责人」" in w["text"], w["text"])
        self.assertIn("进度", autorules.at(w))

    def test_两列都像分组_不写草稿_说清楚是哪几份为什么(self):
        self.table()
        cfg = engine.load_config()
        cfg["groups"] += [{"name": n, "contacts": [{"name": n, "email": f"{k}@test.cn"}]} for k, n in enumerate(("李一一", "周五五"), 7)]
        cfg["directory"] += [{"name": n + "对接", "email": f"{k}@test.cn", "groups": [n], "relay": "to"} for k, n in enumerate(("李一一", "周五五"), 7)]
        engine.save_config(cfg)
        self.plan(col=2)
        note, said = self.run_it()
        self.assertEqual((self.made, note["fail"]), ({}, True))
        self.assertIn("李一一、周五五：其他列出现别的对象名", note["text"])

    def test_有认不出的人_指到哪几行(self):
        self.table(["运营组", "丙丙丙", "事项9", 9], ["设计组", "李一一", "事项10", 1], ["运营组", "丙丙丙", "事项11", 9])
        self.plan(**{"运营组": "忽略"})
        note, _ = self.run_it()
        if self.sent:                                     # 联系人里没有的分组算「不在这次名单里」也行，但不能两头不靠
            self.assertIsNone(note)
        else:
            self.assertEqual(note["where"][0]["rows"], [8, 10])
            self.assertIn("运营组", note["where"][0]["text"])

    def test_AI把认不出的归给某人_不直接发(self):
        self.table(["运营组", "丙丙丙", "事项9", 9])
        self.plan(**{"运营组": "设计组"})
        note, _ = self.run_it()
        self.assertEqual(self.sent, [])
        self.assertEqual((note["where"][0]["rows"], "归设计组" in note["where"][0]["text"]), ([8], True), note)
        self.assertEqual(list(self.made), ["1"])                           # 设计组那份混了 AI 猜的，先不写草稿——但要说出来
        self.assertIn("AI 判断的", note["missed"]["设计组"])

    def test_有一份没收件人_别的照发_这份要说出来(self):
        self.table()
        self.plan()
        cfg = engine.load_config()
        cfg["directory"] = [c for c in cfg["directory"] if "研发组" not in c["groups"]]
        engine.save_config(cfg)
        note, said = self.run_it()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual((note["text"], list(note["missed"])), ("", ["研发组"]))
        self.assertIn("没有收件人", note["missed"]["研发组"])
        self.assertTrue(any("研发组" in t and "没有收件人" in t for t in said), said)

    def test_自动化里单独填了收件人_联系人里没有也照写(self):
        self.table()
        cfg = engine.load_config()
        cfg["directory"] = [c for c in cfg["directory"] if "研发组" not in c["groups"]]
        engine.save_config(cfg)
        self.plan()
        r = forward.auto("71", {"研发组": {"to": ["z@test.cn"], "cc": []}})
        self.assertEqual([(d["group"], d["to"]) for d in r["drafts"]], [("设计组", ["0@test.cn"]), ("研发组", ["z@test.cn"])])
        self.assertEqual((r["missed"], r["doubt"]), ({}, ""))
        r = forward.auto("71", {"研发组": {"off": True, "to": ["z@test.cn"], "cc": []}})
        self.assertEqual(([d["group"] for d in r["drafts"]], r["missed"]), (["设计组"], {}))

    def test_拆不出来_也要写原因(self):
        self.table()
        with mock.patch.object(engine, "make_forward_drafts", side_effect=ValueError("文件加了密码，打不开")):
            note, said = self.run_it()
        self.assertTrue(note["fail"])
        self.assertIn("加了密码", note["text"])
        self.assertTrue(any("加了密码" in t for t in said))
        with mock.patch.object(engine, "make_forward_drafts", return_value={"drafts": [], "skipped": ["设计组：没有收件人"], "warnings": []}):
            self.assertIn("没有收件人", self.run_it()[0]["text"])

    def test_一封都没写出来_原因要说准(self):
        self.table()
        self.plan()
        cfg = engine.load_config()
        cfg["groups"], cfg["directory"] = [dict(g, contacts=[]) for g in cfg["groups"]], []
        engine.save_config(cfg)
        note, _ = self.run_it()
        self.assertTrue(note["fail"])
        self.assertIn("没有收件人", note["text"])
        self.assertIn("设计组", note["text"])

    def again(self, sent=()):
        """下一期来了同样的表：sent 里的草稿你已经点了发送。"""
        for d in sent:
            engine.mark_draft_sent(d, via="user")
        st = engine.load_state()
        st["messages"]["71"].update(actions=[], auto_note=None)
        engine.save_state(st)
        forward._PREPS.clear()
        self.sent.clear()
        engine.auto_forward_one("71", engine.load_config()["auto_rules"][0], "汇总进度")
        return engine.load_state()["messages"]["71"].get("auto_note")

    def test_AI猜的归属_你没发过那一份_下次还是不直接发(self):
        """以前写进草稿箱就算你认可了：第一次拦下，第二次同样的表就直接发出去，把别人的数据发给猜的那个人。"""
        self.table(["运营组", "丙丙丙", "事项9", 9])
        self.plan(**{"运营组": "设计组"})
        self.run_it()
        note = self.again()
        self.assertEqual((self.sent, note["where"][0]["rows"]), ([], [8]))
        self.assertNotIn("运营组", str(engine.load_config().get("split_memory")))
        note = self.again(["2"])                                            # 只发了研发组那份：不等于同意运营组归设计组
        self.assertEqual(self.sent, [])
        self.assertNotIn("运营组", str(engine.load_config()["split_memory"].get("by_file")))
        opts = forward.ai_plan("71")["split_opts"]                         # 自己打开、勾上、生成，才算同意
        prep = forward.prepare("71", None, opts)
        forward.create("71", [{"group": it["group"], "to": it["to"], "cc": [], "subject": "s", "body": "b", "files": [f["name"] for f in it["files"]]} for it in prep["items"]])
        self.assertEqual(engine.load_config()["split_memory"]["by_file"]["汇总进度"]["运营组"], "设计组")
        self.assertIsNone(self.again())
        self.assertEqual(len(self.sent), 2)

    def test_以前的版本记下的AI猜测_先让你看一次(self):
        self.table(["运营组", "丙丙丙", "事项9", 9])
        cfg = engine.load_config()
        cfg["split_memory"] = {"values": {}, "cols": {"汇总进度": ["分组"]}, "by_file": {"汇总进度": {"运营组": "设计组", "别的": "研发组"}}}
        engine.save_config(cfg)
        note, _ = self.run_it()
        self.assertEqual((self.asked, self.sent), (0, []))
        self.assertIn("还没经你确认", note["text"] + note["where"][0]["text"])
        self.assertEqual([w["rows"] for w in note["where"]], [[8]])         # 表里没出现的不提
        self.assertIsNotNone(self.again(["2"]))
        self.assertIsNone(self.again([str(len(self.made) - 1)]))            # 设计组那份你发了
        self.assertEqual(len(self.sent), 2)

    def test_多一张说明页_看过一次就不再拦(self):
        self.table(second=[["填写说明"], ["数量按件填"]])
        self.plan()
        note, _ = self.run_it()
        self.assertEqual((self.sent, note["where"][0]["sheet"]), ([], "备注"))
        self.assertEqual(self.again()["where"][0]["sheet"], "备注")          # 没发过，还是拦
        self.assertIsNone(self.again([str(len(self.made))]))
        self.assertEqual(len(self.sent), 2)
        self.table(second=[["填写说明"]] + [[f"第 {i} 条"] for i in range(60)])  # 突然多了很多行：可能变成正经数据了
        self.assertEqual(self.again()["where"][0]["sheet"], "备注")

    def test_文件坏了_说清楚坏在哪_别让人直接发(self):
        self.table()
        p = os.path.join(engine.DATA, "attachments", "71", "原件", FILE)
        with open(p, "rb") as f:
            b = f.read()
        with open(p, "wb") as f:
            f.write(b[:len(b) // 2])
        self.plan()
        note, _ = self.run_it()
        self.assertEqual(self.sent, [])
        self.assertIn("只传了一半", note["text"])
        if self.made:
            self.assertIn("先别直接发", note["next"])

    def test_草稿附件_重启后点得开_看到的就是草稿里那份(self):
        self.table(["设计组", "丙丙丙", "事项9", 9])
        self.plan(**{"设计组": "研发组"})
        self.run_it()
        name = os.path.basename(self.made["1"]["files"][0])
        want = forward.file_preview("71", name, "设计组", draft=True)["sheets"][0]["rows"]
        self.assertTrue(any("事项9" in r["c"] for r in want))
        forward._PREPS.clear()                                             # 重启了
        self.assertEqual(forward.file_preview("71", name, "设计组", draft=True)["sheets"][0]["rows"], want)
        forward.prepare("71")                                              # 又按别的办法重新拆，没生成草稿
        self.assertEqual(forward.file_preview("71", name, "设计组", draft=True)["sheets"][0]["rows"], want)
        self.assertEqual(forward.file_preview("71", FILE, rows=[8])["sheets"][0]["rows"][-1]["r"], 8)      # 原件也能看，点名的行一定在
        self.assertEqual([r["r"] for r in forward.file_preview("71", FILE, rows=[8], max_rows=2)["sheets"][0]["rows"]], [1, 2, 8])
        for bad in ("../../../config.json", "没有的.xlsx", "../原件/" + FILE):
            with self.assertRaises(ValueError):
                forward.file_preview("71", bad, "设计组", draft=True)
        with self.assertRaises(ValueError):
            forward.file_preview("../71", name, draft=True)

    def test_以前的版本只发过消息_也能看到原因(self):
        st = engine.load_state()
        st["messages"]["71"]["auto_by"] = "r1"
        st["notices"] = [{"id": "1", "time": "2026-12-23T15:51:53", "kind": "confirm", "key": "fwd:71", "text": "「汇总进度」没有自动发出，草稿在草稿箱：收件人变了"}]
        engine.save_state(st)
        self.assertEqual(autorules.note_of(st["messages"]["71"], st)["text"], "收件人变了")
        autorules.noted("71", "")                                          # 自己重新拆过了
        st = engine.load_state()
        self.assertIsNone(autorules.note_of(st["messages"]["71"], st))
        json.dumps(st)


if __name__ == "__main__":
    unittest.main()
