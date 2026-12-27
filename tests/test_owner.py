"""表里某个写法归谁：AI 不许推翻你设好的；哪儿不对就在哪儿改，已经写好的草稿跟着换，说一句话也行。数据都是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import types
import unittest
from unittest import mock

import openpyxl
import test_autowhy as T

from mailbot import autorules, boxes, compose, engine, forward, mail, quote, signs

OPS = types.SimpleNamespace(**vars(T.没自动发要说清楚))      # 只借用它造数据的办法，它自己的检查不重跑


class 改归属(unittest.TestCase):
    table, run_it, plan = OPS.table, OPS.run_it, OPS.plan

    def setUp(self):
        OPS.setUp(self)
        self.swaps, self.dropped, self.extra, self.gone, self.outlook = [], [], {}, {}, False

        def edit(i, subject=None, html=None, to=None, cc=None, drop=(), add=(), inline=None):
            if self.outlook:
                raise mail.NotInPlace("没有换成")
            self.swaps.append(i)
            self.made[i].update({k: v for k, v in (("subject", subject), ("html", html), ("to", to), ("cc", cc)) if v is not None})
            self.made[i]["files"] = [f for f in self.made[i]["files"] if os.path.basename(f) not in drop] + list(add)
            return [os.path.basename(f) for f in self.made[i]["files"]]

        def drop(i):
            self.dropped.append(i)
            self.gone[i] = self.made.pop(i)
        for n, f in (("edit_draft", edit), ("delete_draft", drop), ("draft_files", lambda i: [os.path.basename(f) for f in self.made[i]["files"]] + self.extra.get(i, [])), ("drafts_exist", lambda l: {str(x): str(x) in self.made for x in l})):
            p = mock.patch.object(mail, n, f, create=True)
            p.start()
            self.addCleanup(p.stop)

    def alias(self, g, *names):
        cfg = engine.load_config()
        next(x for x in cfg["groups"] if x["name"] == g)["aliases"] = list(names)
        engine.save_config(cfg)

    def said(self, i):
        """这封草稿的附件里，分组那一列写着哪些。"""
        ws = openpyxl.load_workbook(self.made[i]["files"][0])["进度"]
        return [r[0] for r in ws.iter_rows(min_row=2, values_only=True)]

    def rec(self):
        return engine.load_state()["messages"]["71"]

    def test_别名对得上的_AI不能改(self):
        """真出过的事：别名里写着归这个组，AI 说不用发给谁，那几行就从草稿里漏掉了。"""
        self.alias("设计组", "外协")
        for to in ("忽略", "研发组"):
            with self.subTest(to):
                self.setUp()
                self.alias("设计组", "外协")
                self.table(["外协", "丙丙丙", "事项9", 9])
                self.plan(外协=to)
                note, _ = self.run_it()
                self.assertEqual((note, len(self.sent)), (None, 2))
                self.assertIn("外协", self.said("1"))
                self.assertNotIn("外协", self.said("2"))

    def ignored(self):
        """AI 觉得「外协」不用发给谁：草稿写好了，没有发。"""
        self.table(["外协", "丙丙丙", "事项9", 9], ["外协", "丙丙丙", "事项10", 10])
        self.plan(外协="忽略")
        return self.run_it()[0]

    def test_在提示里改成归谁_只换受影响的那封_不发送_以后照做(self):
        note = self.ignored()
        self.assertEqual((note["where"][0]["value"], self.sent), ("外协", []))
        r = forward.assign("71", "外协", "设计组")
        self.assertEqual((r["n"], r["now"], r["changed"], self.swaps, self.sent), (2, "设计组", ["设计组"], ["1"], []))
        self.assertEqual(self.said("1").count("外协"), 2)
        self.assertNotIn("外协", self.said("2"))
        self.assertIsNone(self.rec().get("auto_note"))                       # 就这一处疑问，定好了提示就没了
        self.assertEqual(engine.load_config()["split_memory"]["by_file"]["汇总进度"]["外协"], "设计组")
        OPS.again(self)                                                       # 下一期同样的表：AI 还是说不用发，也照你定的
        self.assertEqual(len(self.sent), 2)

    def test_撤销_回到原来的样子(self):
        self.ignored()
        was = self.said("1")
        r = forward.assign("71", "外协", "设计组")
        forward.assign("71", "外协", r["back"]["group"], r["back"]["keep"])
        self.assertEqual(self.said("1"), was)
        self.assertNotIn("外协", str(engine.load_config()["split_memory"].get("by_file")))

    def test_从一组挪到另一组_两封都换(self):
        self.ignored()
        forward.assign("71", "外协", "设计组")
        r = forward.assign("71", "外协", "研发组")
        self.assertEqual(sorted(r["changed"]), ["研发组", "设计组"])
        self.assertEqual(("外协" in self.said("1"), "外协" in self.said("2")), (False, True))

    def test_已经发出的不动_说出来(self):
        self.ignored()
        engine.mark_draft_sent("1", via="user")
        r = forward.assign("71", "外协", "设计组")
        self.assertEqual((r["sent"], r["changed"], self.swaps), (["设计组"], [], []))

    def test_一封没换成_说清楚_再选一次就重试(self):
        self.ignored()
        with mock.patch.object(mail, "edit_draft", side_effect=RuntimeError("邮箱没有响应")):
            r = forward.assign("71", "外协", "设计组")
        self.assertEqual((r["fail"], r["changed"]), ({"设计组": "邮箱没有响应"}, []))
        self.assertTrue(self.rec().get("auto_note"))                         # 没改成，提示要留着
        self.assertEqual(forward.assign("71", "外协", "设计组")["changed"], ["设计组"])
        self.assertIn("外协", self.said("1"))

    def test_不能在原处换附件_另写一封_旧的删掉(self):
        """正文、收件人照你在邮箱里改过的来，草稿箱里最后还是只有一封。"""
        self.ignored()
        self.outlook = True
        self.made["1"].update(subject="我改过的标题", to=["other@test.cn"])
        with mock.patch.object(boxes, "draft_text", lambda i: {"body": f"我改过的第{i}封", "context": "", "keep": 0}):
            r = forward.assign("71", "外协", "设计组")
        self.assertEqual((r["changed"], r["left"], r["fail"], self.dropped), (["设计组"], {}, {}, ["1"]))
        self.assertEqual((self.made["3"]["subject"], self.made["3"]["to"], sorted(self.made)), ("我改过的标题", ["other@test.cn"], ["2", "3"]))
        self.assertIn("外协", self.said("3"))
        self.assertEqual({a["draft_id"]: a["state"] for a in self.rec()["actions"]}, {"1": "gone", "2": "draft", "3": "draft"})
        self.assertEqual(self.sent, [])

    SIG = '<p style="margin:0"><b>Ming Wang</b> | 王小明</p><p>产品部</p><p>T：138-0000-1111</p>'
    SHELLS = {"没有外壳": "{}", "整套外壳": "<html><body>{}</body></html>", "带样式的外壳": "<!DOCTYPE html><html><head><title>签名</title><style>p{{margin:0}}</style></head><body style='color:#333' lang=ZH>{}</body></html>",
              "head没写完": "<html><head><meta charset=utf-8><body>{}</body></html>"}
    OLD = "<div style='font-size:14px'><p>李一，你好：<br>附件是你们组的数据，请查收。{}<br>谢谢！</p></div>"

    def real(self, html):
        """像真的 Outlook 那样读草稿：写进去什么，读出来就是什么。"""
        self.made["1"]["html"] = html
        text = lambda i: signs.text_of(self.made[str(i)]["html"]) if str(i) in self.made else "请分给各组"
        return mock.patch.multiple(mail, read_html=lambda i: self.made[str(i)]["html"], read_body=lambda i, *a: text(i))

    def test_Outlook另写一封_正文一个字不少_签名只有一遍(self):
        """真出过的事：签名自带 <html><body>，另写的那封把前面的正文丢了，只剩两遍签名，还发了出去。"""
        for name, shell in self.SHELLS.items():
            for mid in ("", "<b>周五前</b>反馈", "<table><tr><td>甲</td><td>12</td></tr></table>"):
                with self.subTest(name, mid=mid):
                    self.setUp()
                    self.ignored()
                    self.outlook = True
                    with self.real(self.OLD.format(mid) + shell.format(self.SIG)), mock.patch.object(mail, "signature_html", lambda *a: quote.unshell(shell.format(self.SIG))):
                        r = forward.assign("71", "外协", "设计组")
                        self.assertEqual((r["changed"], r["fail"]), (["设计组"], {}))
                        again = forward.assign("71", "外协", "研发组")                       # 再改一次，拿刚写的那封接着改
                        self.assertNotIn("设计组", again["fail"])
                        mine = [a["draft_id"] for a in self.rec()["actions"] if a.get("groups") == ["设计组"]]
                        self.assertEqual(len(mine), 3)
                        for i in mine[1:]:
                            h = (self.made.get(i) or self.gone.get(i))["html"]
                            self.assertEqual([h.count(x) for x in ("李一，你好", "请查收", "谢谢！", "产品部")], [1, 1, 1, 1], (i, h))
                            self.assertIn(mid, h)
                            self.assertNotIn("<html", h)

    def test_Outlook读不到原来的正文_不换_说清楚(self):
        for html in ("", self.SIG, "<html><body>" + self.SIG + "</body></html>"):
            with self.subTest(html[:20]):
                self.setUp()
                self.ignored()
                self.outlook = True
                n = len(self.made)
                with self.real(html), mock.patch.object(mail, "signature_html", lambda *a: self.SIG):
                    r = forward.assign("71", "外协", "设计组")
                if not html:
                    self.assertEqual((list(r["fail"]), len(self.made), self.dropped), (["设计组"], n, []))
                    self.assertIn("正文", r["fail"]["设计组"])
                else:                                                      # 你本来就只留了签名：照抄，不会变成两遍
                    self.assertEqual(self.made["3"]["html"].count("产品部"), 1)

    def test_AI改草稿_转发_也不丢签名前面的正文(self):
        for name, shell in self.SHELLS.items():
            with self.subTest(name):
                self.setUp()
                self.ignored()
                raw = self.OLD.format("<b>要紧</b>") + shell.format(self.SIG)
                with self.real(raw):
                    self.assertIn("李一，你好", boxes.draft_text(1)["body"])
                    self.assertIn("李一，你好", quote._load("1")[0]["html"])
        raw = "<html><head><style>p{color:red}</style></head><body>你好</body></html>"
        self.assertEqual(quote._clean(raw)[1], "你好")

    def test_自动发送_草稿里没有正文的不发_写明原因(self):
        self.table()
        self.plan()
        self.assertEqual((self.run_it()[0], len(self.sent)), (None, 2))                  # 平常的照发
        self.setUp()
        self.table()
        self.plan()
        with mock.patch.object(compose, "_says", lambda *a, **k: {"blank": True, "say": ""}):
            note, _ = self.run_it()
        self.assertEqual(self.sent, [])
        self.assertIn("没有正文", str(note))

    def test_只有签名的_发之前说出来(self):
        self.ignored()
        with self.real("<html><body>" + self.SIG + "</body></html>"), mock.patch.object(mail, "signature_html", lambda *a: self.SIG):
            self.assertTrue(compose._says("1", {})["blank"])
            self.made["1"]["html"] = self.OLD.format("") + self.SIG
            x = compose._says("1", {})
            self.assertEqual((x["blank"], x["say"][:5]), (False, "李一，你好"))
            with mock.patch.object(mail, "read_body", side_effect=RuntimeError("没有响应")):
                self.assertFalse(compose._says("1", {})["blank"])                        # 读不到就不说，不耽误发

    def test_Outlook草稿正文里有表格_不乱改_说清楚(self):
        self.ignored()
        self.outlook = True
        with mock.patch.object(boxes, "draft_text", lambda i: {"body": "x\n\n{保留内容1}", "context": "", "keep": 1}), mock.patch.object(mail, "read_html", side_effect=RuntimeError("没有响应")):
            r = forward.assign("71", "外协", "设计组")
        self.assertEqual((list(r["fail"]), self.dropped, len(self.made)), (["设计组"], [], 2))
        self.assertTrue(self.rec().get("auto_note"))

    def test_你另外加的附件不碰(self):
        self.ignored()
        mine = os.path.join(engine.DATA, "说明.docx")
        self.made["1"]["files"].append(mine)
        forward.assign("71", "外协", "设计组")
        self.assertIn(mine, self.made["1"]["files"])

    def test_以前的版本写好的草稿_也能改(self):
        self.ignored()
        with engine._lock:
            st = engine.load_state()
            m = st["messages"]["71"]
            m.pop("split_opts")
            for w in m["auto_note"]["where"]:
                w.pop("value")
            engine.save_state(st)
        self.assertEqual(forward.assign("71", "外协", "设计组")["changed"], ["设计组"])
        self.assertIsNone(self.rec().get("auto_note"))

    def test_表里没有的写法_没有的对象_直接说(self):
        self.ignored()
        for v, g in (("没有的", "设计组"), ("外协", "没有的组")):
            with self.assertRaises(ValueError):
                forward.assign("71", v, g)

    def test_清单里每个写法归谁_都看得到(self):
        self.alias("研发组", "平台")
        self.table(["外协", "丙", "事项9", 9], ["平台", "丁", "事项10", 10])
        got = {o["value"]: (o["to"], o["by"], o["rows"]) for o in forward.prepare("71")["owners"]}
        self.assertEqual(got, {"外协": ("", "none", [8]), "平台": ("研发组", "name", [9])})

    def test_听得懂怎么说(self):
        self.table(["外协", "丙", "事项9", 9])
        chk = forward.prepare("71")["checks"]
        ok = [("外协", "设计组")]
        for t, want, rest in (("把外协算到设计组里", ok, ""), ("以后外协都归设计组", ok, ""), ("「外协」给设计组，以后都这样", ok, ""), ("外协不用发", [("外协", "忽略")], ""),
                              ("外协划到设计组，正文加一句周五前回复", ok, "正文加一句周五前回复"), ("外协不要给设计组", [], "外协不要给设计组"), ("去掉设计组", [], "去掉设计组"),
                              ("外协是什么意思", [], "外协是什么意思"), ("外协和设计组的数字对不上", [], "外协和设计组的数字对不上")):
            with self.subTest(t):
                self.assertEqual(forward.said_owner(t, chk, ["设计组", "研发组"]), (want, rest))

    def chat(self, text, **more):
        prep = forward.prepare("71", None, forward._keep_opts(self.rec()))
        snap = {"checks": prep["checks"], "drafted": True, "files": {i["group"]: [f["name"] for f in i["files"]] for i in prep["items"]},
                "items": {i["group"]: {"on": True, "to": i["to"], "cc": [], "subject": i["subject"], "body": i["body"]} for i in prep["items"]}, **more}
        return forward.chat("71", [{"role": "user", "content": text}], snap)

    def test_说归谁_不用等AI_后半句不丢(self):
        self.ignored()
        n = self.asked
        r = self.chat("外协算到设计组里，正文加一句周五前回复")
        self.assertEqual((r["owner"], r["rest"], self.asked), ([{"value": "外协", "group": "设计组"}], "正文加一句周五前回复", n))

    def test_草稿写好后再说要改_从草稿现在的内容改(self):
        self.ignored()
        got = {}

        def ask(ai, sys, ctx, *a, **k):
            got["ctx"] = ctx
            return {"say": "好", "ops": []}
        with mock.patch.object(boxes, "draft_text", lambda i: {"body": f"我在邮箱里改过的第{i}封", "context": "", "keep": 0}), mock.patch.object(forward.writer, "ask", ask):
            r = self.chat("语气正式一点")
        self.assertEqual(r["seed"]["设计组"]["body"], "我在邮箱里改过的第1封")
        self.assertIn("我在邮箱里改过的第2封", got["ctx"])

    def redo(self, groups=("设计组", "研发组")):
        old = [a["draft_id"] for a in self.rec()["actions"]]
        prep = forward.prepare("71")
        r = forward.create("71", [{"group": i["group"], "to": i["to"], "cc": [], "subject": "s", "body": "b", "files": [f["name"] for f in i["files"]]} for i in prep["items"] if i["group"] in groups], replace=True)
        return old, forward.retire("71", [d["draft_id"] for d in r["drafts"]])

    def test_更新草稿_直接改原来那封(self):
        self.ignored()
        self.extra = {"1": ["我加的.docx"]}                                  # 你自己另外加的附件：原样留着
        old, left = self.redo()
        self.assertEqual((left, self.dropped, self.swaps, sorted(self.made)), ({"left": {}}, [], old, old))
        self.assertEqual([(a["draft_id"], a["state"], a["subject"]) for a in self.rec()["actions"]], [(i, "draft", "s") for i in old])
        self.assertEqual({(d["subject"], len(d["files"])) for d in self.made.values()}, {("s", 1)})

    def test_更新草稿_少发一份_那一份的草稿删掉(self):
        self.ignored()
        self.assertEqual((self.redo(("设计组",))[1], self.dropped, list(self.made)), ({"left": {}}, ["2"], ["1"]))

    def test_更新草稿_不能在原处改_另写再删掉旧的(self):
        self.ignored()
        self.outlook = True
        old, left = self.redo()
        self.assertEqual((left, self.dropped, len(self.made)), ({"left": {}}, old, 2))
        self.assertEqual([a["state"] for a in self.rec()["actions"]], ["gone", "gone", "draft", "draft"])

    def test_更新草稿_另写时_有你另外加附件的不删_说原因(self):
        self.ignored()
        self.outlook, self.extra = True, {"1": ["我加的.docx", "image001.png"]}
        _, left = self.redo()
        self.assertEqual((list(left["left"]), self.dropped), (["设计组"], ["2"]))
        self.assertIn("我加的.docx", left["left"]["设计组"])

    def test_更新草稿_已发出的和整封转发的不碰(self):
        self.ignored()
        engine.mark_draft_sent("1", via="user")
        with engine._lock:
            st = engine.load_state()
            st["messages"]["71"]["actions"].append({"type": "forward", "draft_id": "88", "state": "draft", "groups": []})
            engine.save_state(st)
        self.made["88"] = {"files": []}
        self.redo()
        self.assertEqual((self.dropped, self.swaps, self.made["88"]), ([], ["2"], {"files": []}))


if __name__ == "__main__":
    unittest.main()
