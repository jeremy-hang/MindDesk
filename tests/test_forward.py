"""转发：表格样式不能变；默认不带原邮件；每条自动化可以单独设带不带、设模板；拆分不带出别人的数据。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import autorules, boxes, compose, defaults, engine, forward, keepstyle, mail, quote  # noqa: E402

HTML = '''<html><head><style><!-- body{font-family:等线;font-size:10.5pt} p.N{margin:0} table{border-collapse:collapse}
.xl65{mso-number-format:"\\@";border:.5pt solid black;text-align:center;background:#2F6EBA;color:white;font-weight:700}
.xl66{background:#EBB48C} tr > td.xl67{border:1px solid;padding:0 5pt} a:hover{color:red} @media print{.xl65{color:red}} --></style></head>
<body style="color:#111"><div><p class=N>各部门：请反馈 A&amp;B</p>
<table width=700><col width=120><tr height=22><td class="xl65" style='width:90pt;color:yellow'>申请部门</td><td class="xl65 xl66">标识</td></tr>
<tr><td class=xl67>甲组</td><td class=xl67>808</td></tr></table><p>谢谢</p>
<div><p><b>发件人:</b> 某人 &lt;z@test.cn&gt;<br><b>发送时间:</b> 2026年12月1日 10:00<br><b>主题:</b> 旧</p>
<table><tr><td>旧1</td><td>旧2</td></tr><tr><td>旧3</td><td>旧4</td></tr></table></div></div></body></html>'''


def cell(h, text):
    """这个格子自己身上的样式。"""
    m = re.search(r"<td\b([^>]*)>" + text, h)
    s = re.search(r'style="([^"]*)"', m[1])
    return dict(keepstyle._decls(s[1])) if s else {}


class 样式不变(unittest.TestCase):
    def setUp(self):
        self.k = quote._load("1", raw=HTML)[0]

    def test_样式写到每个格子上(self):
        for h in (self.k["html"], self.k["tables"][0]):
            a, b, c = cell(h, "申请部门"), cell(h, "标识"), cell(h, "甲组")
            self.assertEqual((a["background"], a["color"], a["border"], a["width"]), ("#2F6EBA", "yellow", ".5pt solid black", "90pt"))   # 格子自己写的最大
            self.assertEqual((b["background"], b["color"], b["font-weight"]), ("#EBB48C", "white", "700"))
            self.assertEqual(c["border"], "1px solid")
            self.assertIn("width=700", h)
            self.assertIn("border-collapse: collapse", h)

    def test_单拿出来的表格_字体跟着走_不含历史邮件(self):
        self.assertEqual(len(self.k["tables"]), 1)
        self.assertIn("等线", self.k["tables"][0])
        self.assertNotIn("旧1", self.k["main"])
        self.assertIn("旧1", self.k["html"])
        self.assertEqual(self.k["main"].count("<div"), self.k["main"].count("</div"))

    def test_没有样式表的一个字不动(self):
        h = '<p style="color:red">a &amp; b&nbsp;&#8226;</p><table border=1><tr><td>x</td></tr></table><img src="cid:1">'
        self.assertEqual(keepstyle.keep("", h)["html"], h)

    def test_优先级(self):
        f = lambda css, h: dict(keepstyle._decls(re.findall(r'style="([^"]*)"', keepstyle.keep(css, h)["html"])[-1]))
        self.assertEqual(f("#a{color:red}.b{color:blue}p{color:green}", '<p id=a class=b>x</p>')["color"], "red")
        self.assertEqual(f("p{color:green!important}", '<p style="color:red">x</p>')["color"], "green!important")
        self.assertEqual(list(f("td{border:1px solid}.l{border-left:none}", '<table><tr><td class=l>x</td></tr></table>')), ["border", "border-left"])

    def test_排版用的外框不算表格(self):
        frame = '<table><tr><td>左</td><td>右</td></tr></table>'
        self.assertEqual(keepstyle.keep("", frame)["tables"], [])
        data = "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table>"
        self.assertEqual(keepstyle.keep("", f"<table><tr><td>{data}</td></tr></table>")["tables"], [data])


class 转发两种(unittest.TestCase):
    def setUp(self):
        self.cfg = defaults.fill_defaults({"account": "me@test.cn", "setup_done": True, "directory": [{"name": "王五", "email": "wang@test.cn"}]})
        self.st = {"messages": {"1": {"id": "1", "sender": "su@test.cn", "sender_name": "苏晴", "subject": "周报数据 {原文}", "time": dt.datetime.now().isoformat(), "actions": []}}, "todos": {}}
        self.made, self.upd = [], {}
        cp = lambda x: json.loads(json.dumps(x))
        d = tempfile.mkdtemp()
        def make(subject, html, to, cc=None, files=None, **k):
            self.made.append(html)
            return "9"
        for o, n, f in ((engine, "load_config", lambda: cp(self.cfg)), (engine, "save_config", lambda c: self.__dict__.update(cfg=cp(c))), (engine, "load_state", lambda: cp(self.st)),
                        (engine, "save_state", lambda s: self.__dict__.update(st=cp(s))), (engine, "log", lambda *a: None), (engine, "record_action", lambda *a, **k: None), (engine, "DATA", d),
                        (mail, "read_html", lambda i: self.made[-1] if str(i) == "9" else HTML), (mail, "read_body", lambda *a: "各部门：请反馈"), (mail, "get_recipients", lambda i: ([], [])),
                        (mail, "header_people", lambda i: ([], [])), (mail, "signature_html", lambda *a: "<p>签名</p>"), (mail, "create_draft", make),
                        (mail, "drafts_exist", lambda l: {x: True for x in l}), (mail, "update_draft", lambda i, s, h: self.upd.update(h=h)), (mail, "save_attachments", lambda *a, **k: [])):
            p = mock.patch.object(o, n, f, create=True)
            p.start()
            self.addCleanup(p.stop)

    def save(self, **d):
        compose.save("1", dict({"action": "forward", "to": ["wang@test.cn"], "cc": [], "subject": "转发", "body": "请看下表"}, **d))
        return self.made[-1]

    def test_默认不带原邮件_表格原样带上(self):
        h = self.save()
        self.assertNotIn(quote.MARK, h)
        self.assertNotIn("su@test.cn", h)
        self.assertNotIn("旧1", h)
        self.assertEqual(cell(h, "申请部门")["background"], "#2F6EBA")
        self.assertLess(h.index("申请部门"), h.index("签名"))
        self.assertNotIn("申请部门", self.save(tables=False))

    def test_带原邮件_只放一遍(self):
        h = self.save(quote=True, body="请看\n{原文}")
        self.assertIn(quote.MARK, h)
        self.assertEqual(h.count("申请部门"), 1)
        self.assertNotIn("{原文}", h[:h.index(quote.MARK)])

    def test_原文放在写的位置(self):
        h = self.save(body="你好\n{原文}\n谢谢配合")
        self.assertTrue(h.index("你好") < h.index("请反馈") < h.index("申请部门") < h.index("谢谢配合"))
        self.assertEqual(h.count("申请部门"), 1)
        self.assertNotIn("旧1", h)

    def test_回复还是默认带原邮件(self):
        self.assertIn(quote.MARK, self.save(action="reply"))
        self.assertFalse(compose.with_quote({"action": "reply", "quote": True}, "forward"))      # 从回复换成转发，不沿用回复的
        self.assertTrue(compose.with_quote({"action": "forward", "quote": True}, "forward"))

    def test_在草稿箱改文字_表格还是原样(self):
        self.save()
        t = boxes.draft_text("9")
        self.assertEqual(t["keep"], 1)
        self.assertIn("{保留内容1}", t["body"])
        self.assertNotIn("申请部门", t["body"])
        boxes.update_draft("9", "转发", t["body"].replace("请看下表", "改过的话"))
        self.assertIn("改过的话", self.upd["h"])
        self.assertEqual(cell(self.upd["h"], "申请部门")["background"], "#2F6EBA")
        with self.assertRaises(ValueError):
            boxes.update_draft("9", "转发", "{保留内容7}")

    # ---- 自动化
    def rule(self, **k):
        self.cfg["auto_rules"] = []
        rid = autorules.add("forward_to", sender="su@test.cn", keyword="周报数据", to=["wang@test.cn"], **k)["id"]
        return next(x for x in self.cfg["auto_rules"] if x["id"] == rid)

    def run_rule(self, r):
        prep = {"whole": {"subject": "转发：周报", "body": "各位好：\n{原文}", "files": []}, "deadline": ""}
        with mock.patch.object(forward, "prepare", lambda *a: prep), mock.patch.dict(forward._PREPS, {"1": {"allowed": {"__whole__": {}}, "original": ""}}):
            autorules.forward_to("1", r)
        return self.made[-1]

    def test_自动化_新建默认不带_以前建的照旧带(self):
        r = self.rule()
        h = self.run_rule(r)
        self.assertNotIn(quote.MARK, h)
        self.assertIn("申请部门", h)
        self.assertIn("王五，你好", h)
        self.assertIn(quote.MARK, self.run_rule({k: v for k, v in r.items() if k != "quote"}))
        self.assertIn(quote.MARK, self.run_rule(self.rule(quote=True)))

    def test_自动化_模板(self):
        h = self.run_rule(self.rule(tpl="{称呼}：{发件人}发来《{主题}》\n请在{截止时间}前回\n{表格}\n辛苦"))
        self.assertIn("王五：苏晴发来", h)
        self.assertNotIn("请在", h)                                          # 没有截止时间：这一行去掉
        self.assertEqual(h.count("申请部门"), 1)                              # 主题里写着 {原文} 也不会被当成模板
        self.assertLess(h.index("申请部门"), h.index("辛苦"))

    def test_模板写错了不让存_拆分不能放原文(self):
        for act, t in (("forward_to", "{名字}你好"), ("split", "{原文}"), ("split", "看 {表格}")):
            with self.assertRaises(ValueError):
                autorules.check_tpl(act, t)
        self.assertEqual(autorules.check_tpl("split", "{称呼}，{分组}的数据见附件"), "{称呼}，{分组}的数据见附件")

    def test_改了邮件内容_自动发送要重新打开(self):
        r = self.rule()
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        for kw in ({"quote": True}, {"tpl": "{称呼}好\n{原文}"}):
            autorules.set_send(r["id"], True, {"": {"to": ["wang@test.cn"], "cc": []}})
            self.assertTrue(autorules.view()["items"][0]["send"])
            self.assertTrue(autorules.set_mail(r["id"], **kw)["send_off"])
            self.assertFalse(autorules.view()["items"][0]["send"])

    def test_改关键词_模板和带不带都留着(self):
        r = self.rule(quote=True, tpl="{称呼}好\n{表格}")
        n = autorules.edit(r["id"], "周报", None, None, None)["id"]
        x = next(x for x in self.cfg["auto_rules"] if x["id"] == n)
        self.assertEqual((x["quote"], x["tpl"]), (True, "{称呼}好\n{表格}"))
        n = autorules.edit(n, None, "split", None, None)["id"]                 # 改成拆分：带表格的模板不能接着用
        self.assertFalse(next(x for x in self.cfg["auto_rules"] if x["id"] == n).get("tpl"))


if __name__ == "__main__":
    unittest.main()
