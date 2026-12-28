"""对方自己没写什么、直接转来的邮件：内容和表格都在下面那一封里，再转出去时一样都不能少，附件也要带上。

真出过的事：同事把一封带表格的通知原样转来，再转给别人，表格变成几行字，附件也没了。
原因是「下面引用的」一律当成历史邮件切掉，对这种邮件来说等于整封都切没了。
从收到走到发出（realbox），只看最后那封信。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import os
import re
import shutil
import unittest
from unittest import mock

import openpyxl
import realbox

from mailbot import analyzer, assistant, autorules, compose, defaults, engine, forward, library, llm, mail, newmail, outwin, passing, quote, topics

ROWS = [["申请部门", "编号", "名称"], ["甲部", "80801", "样例一号"], ["乙部", "80802", "样例二号"]]
ASK = "各部门：请核对下表，有不同意见请填写附件，25日前反馈。"
NOTE = "请看下面，帮忙处理。\n苏晴\n运营部\nT：138-0000-1111"
LONG = "这件事上周例会已经定了，下面是当时的通知，其中第二条不再执行，改为各组自己安排时间，做完以后在群里说一声就可以，不用另外写材料，也不用再发邮件确认，月底前我会统一看一遍结果。"


def tab(rows=ROWS):
    return "<table style='border-collapse:collapse'>" + "".join("<tr>" + "".join(f"<td class=c style='background:#2F6EBA'>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


def para(t):
    return "".join(f'<p class="MsoNormal"><span>{x}</span></p>' for x in t.split("\n"))


def head(style="outlook", subject="名单公示"):
    who = [("发件人", "何老师 &lt;he@test.cn&gt;"), ("发送时间", "2026年12月22日 8:59"), ("收件人", "苏晴 &lt;su@test.cn&gt;; 李一 &lt;li@test.cn&gt;"), ("抄送", "王二 &lt;wang2@test.cn&gt;"), ("主题", subject)]
    if style == "outlook":              # 几行写在同一段里，外面套一层带横线的框
        return ('<div><div style="border:none;border-top:solid #E1E1E1 1.0pt;padding:3.0pt 0cm 0cm 0cm"><p class="MsoNormal"><span>'
                + "<br>".join(f"<b>{k}<span lang=EN-US>:</span></b> {v}" for k, v in who) + "</span></p></div></div><p>&nbsp;</p>")
    if style == "lines":                # 每行一段（Mac 版、网页版）
        return '<div id="divRplyFwdMsg">' + "".join(f"<div><b>{k}：</b>{v}</div>" for k, v in who) + "</div><div><br></div>"
    if style == "english":
        return "<div><p>" + "<br>".join(f"<b>{k}:</b> {v}" for k, v in (("From", "He &lt;he@test.cn&gt;"), ("Sent", "Tuesday, December 22, 2026 8:59 AM"), ("To", "Su &lt;su@test.cn&gt;"), ("Subject", subject))) + "</p></div>"
    if style == "gmail":                # 主题在收件人前面
        return '<div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message ---------<br>' + "<br>".join(f"{k}: {v}" for k, v in (("From", "He &lt;he@test.cn&gt;"), ("Date", "Tue, Dec 22, 2026"), ("Subject", subject), ("To", "Su &lt;su@test.cn&gt;"))) + "<br></div><br><br>"
    mark = {"netease": "-------- 转发邮件信息 --------", "qq": "------------------ 原始邮件 ------------------"}[style]
    return f"<div>{mark}</div>" + "".join(f"<div>{k}：{v}</div>" for k, v in who) + "<div><br></div>"


STYLES = ("outlook", "lines", "english", "gmail", "netease", "qq")


def page(own="", style="outlook", inner=None, subject="名单公示"):
    return ("<html><head><style><!--\np.MsoNormal{margin:0cm;font-size:10.5pt}\n.c{border:solid windowtext 1.0pt}\n--></style></head><body lang=ZH-CN><div class=WordSection1 style='font-family:等线'>"
            + (para(own) if own else "<p class=MsoNormal><span lang=EN-US><o:p>&nbsp;</o:p></span></p>") + head(style, subject) + (inner if inner is not None else para(ASK) + tab()) + "</div></body></html>")


def text(raw):
    return realbox.seen(raw)


class 认出转来的内容(unittest.TestCase):
    def both(self, raw, subject):
        """纯文字和按格式读的，两条路要得到一样的结论。"""
        k = quote._load("1", raw=raw, subject=subject)[0]
        return analyzer.letter(text(raw), subject), text(k["main"]), k["tables"]

    def test_各家邮箱转来的_内容和表格都在_不带谁发给谁(self):
        for s in STYLES:
            for subj in ("转发: 名单公示", "FW: 名单公示", "Fwd：名单公示", "名单公示"):       # 有的人转的时候把前缀删了
                with self.subTest(s, subj=subj):
                    t, main, tabs = self.both(page(style=s), subj)
                    for x in (t, main):
                        self.assertIn(ASK, x)
                        self.assertIn("样例二号", x)
                        for bad in ("he@test.cn", "su@test.cn", "发送时间", "主题", "Subject", "2026年12月22日", "Forwarded", "转发邮件信息", "原始邮件"):
                            self.assertNotIn(bad, x)
                    self.assertEqual(len(tabs), 1)
                    self.assertIn("solid windowtext", tabs[0])                          # 样式还在
                    self.assertIn("#2F6EBA", tabs[0])

    def test_转了又转_一层层往下找(self):
        for s in STYLES:
            with self.subTest(s):
                raw = page(style=s, subject="转发: 名单公示", inner=head("outlook") + para(ASK) + tab())
                t, main, tabs = self.both(raw, "转发: 转发: 名单公示")
                self.assertTrue(ASK in t and ASK in main and len(tabs) == 1)
                self.assertNotIn("he@test.cn", t + main)

    def test_只写了一句请看下面(self):
        t, main, tabs = self.both(page(NOTE), "转发: 名单公示")
        for x in (t, main):
            self.assertLess(x.index("请看下面"), x.index(ASK))
        self.assertEqual(len(tabs), 1)

    def test_自己写了一大段的_正文照旧_表格还能带(self):
        t, main, tabs = self.both(page(LONG), "转发: 名单公示")
        for x in (t, main):
            self.assertIn("月底前", x)
            self.assertNotIn(ASK, x)
        self.assertEqual(len(tabs), 1)

    def test_回复不算转来的(self):
        """空着正文只带附件的回复：下面是我自己写过的话，不能当成对方说的。"""
        for subj in ("回复: 名单公示", "RE: 名单公示", "回复: 转发: 名单公示"):
            t, main, tabs = self.both(page(), subj)
            self.assertEqual((t.strip(), main.strip(), tabs), ("", "", []))

    def test_更早的往来还是不带(self):
        old = head("outlook", "更早的") + para("更早的内部讨论") + tab([["旧1", "旧2"], ["旧3", "旧4"]])
        t, main, tabs = self.both(page(inner=para(ASK) + tab() + old), "转发: 名单公示")
        self.assertNotIn("更早的内部讨论", t + main)
        self.assertEqual((len(tabs), "旧1" in tabs[0]), (1, False))

    def test_正文里像邮件头的话不会被当成邮件头去掉(self):
        body = "时间：周五下午三点\n收件人：各班班主任\n请准时参加，这次要定下学期的安排。"
        for s in STYLES:
            with self.subTest(s):
                t, main, _ = self.both(page(style=s, inner="<p>&nbsp;</p>" + para(body)), "转发: 名单公示")
                for x in (t, main):
                    self.assertIn("周五下午三点", x)
                    self.assertIn("各班班主任", x)

    def test_邮件头折成好几行(self):
        raw = "\n".join(["发件人: 何老师 <he@test.cn>", "发送时间: 2026年12月22日 8:59", "收件人: 苏晴 <su@test.cn>; 李一", "<li@test.cn>; 王二 <wang2@test.cn>", "主题: 转发:", "【公示】名单公示", "", ASK])
        self.assertEqual(analyzer.letter(raw, "转发: 转发: 【公示】名单公示"), ASK)

    def test_标签配得上对(self):
        for s in STYLES:
            m = quote._load("1", raw=page(style=s), subject="转发: x")[0]["main"]
            for g in ("div", "table", "span"):
                self.assertEqual(len(re.findall(rf"<{g}\b", m)), m.count(f"</{g}>"), (s, g))
            self.assertNotIn(quote.MARK, m)

    def test_页面上也认得(self):
        self.assertTrue(compose._html_body_of(page(), "转发: 名单公示")["passed"])
        self.assertFalse(compose._html_body_of(page(), "回复: 名单公示")["passed"])
        self.assertFalse(compose._html_body_of(page(LONG), "转发: 名单公示")["passed"])


class 转出去(unittest.TestCase):
    def setUp(self):
        for d in ("attachments", "outgoing", "来件"):
            shutil.rmtree(os.path.join(engine.DATA, d), True)
        engine.save_config(defaults.fill_defaults({
            "account": realbox.ME, "my_name": "林一", "setup_done": True, "signature_name": "标准", "sent_folder_id": 1, "calendar_id": 1, "allow_send_after_confirm": True,
            "directory": [{"name": "魏一", "email": "wei@test.cn"}]}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})
        forward._PREPS.clear()
        compose._OUT.clear()
        engine._SENT.clear()
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        self.box = realbox.install(self)
        self.box.arrive("在吗", "林一好，周五一起吃饭。", sender=("z@test.cn", "郑七"), when=dt.datetime.now() - dt.timedelta(hours=3))
        engine.scan()
        p = os.path.join(engine.DATA, "来件", "附件二：意见反馈表.xlsx")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        wb = openpyxl.Workbook()
        wb.active.append(["意见", "说明"])
        wb.save(p)
        self.file = p
        self.i = self.get()

    def get(self, subject="转发: 名单公示", raw=None, files=None):
        i = self.box.arrive(subject, "", html=raw or page(), files=[self.file] if files is None else files)
        engine.scan()
        return i

    def send(self, did):
        t = compose.send_prepare_batch([did])[0]
        self.assertTrue(compose.send_confirm_batch([{"draft_id": t["draft_id"], "token": t["token"]}])[0]["ok"])
        m = self.box.sent[-1]
        self.assertEqual(realbox.wrong(m), [])
        return m

    def full(self, m, asked=True):
        said = realbox.seen(m["html"])
        self.assertIn("80801\t样例一号", said)                         # 还是一张表，不是几行字
        self.assertEqual(said.count("样例一号"), 1)
        self.assertIn("#2F6EBA", m["html"])
        self.assertEqual(list(m["bytes"]), ["附件二：意见反馈表.xlsx"])
        if asked:
            self.assertIn(ASK, said)

    def save(self, **d):
        return compose.save(self.i, {"action": "forward", "to": ["wei@test.cn"], "cc": [], "subject": "转发：名单公示", "body": "魏一，你好：\n{原文}\n谢谢！", "attach_original": True, **d})

    def test_手动转发(self):
        self.full(self.send(self.save()["draft_id"]))
        self.full(self.send(self.save(body="魏一，你好：\n见下表。")["draft_id"]), asked=False)
        m = self.send(self.save(quote=True)["draft_id"])                 # 带原邮件的：完整原件，也只有一遍
        self.full(m)
        self.assertIn("he@test.cn", m["html"])

    def turn(self, draft, say="转发给魏一", cur=None, auto=False):
        seen = {}

        def ask(ai, msgs, **k):
            seen["sys"], seen["ctx"] = msgs[0]["content"], msgs[1]["content"]
            return {"say": "已写好", "draft": draft}
        with mock.patch.object(llm, "ready", lambda a: True), mock.patch.object(llm, "ask_json", ask):
            return compose.turn(self.i, [{"role": "user", "content": say}], cur or {"action": "reply", "to": ["su@test.cn"]}, auto), seen

    AI = {"action": "forward", "to": ["wei@test.cn"], "body": "魏一，你好：\n请核对下表，有不同意见请填写附件。"}

    def test_让AI转发_附件和表格由程序带_AI漏写也不丢(self):
        for extra in ({}, {"attach_original": False}, {"attach_original": True}, {"attach_original": None}):
            for auto in (False, True):
                with self.subTest(extra, auto=auto):
                    r, seen = self.turn({**self.AI, **extra}, auto=auto)
                    self.assertTrue(r["draft"]["attach_original"])
                    self.full(self.send(compose.save(self.i, r["draft"])["draft_id"]), asked=False)
                    self.assertIn(ASK, seen["ctx"].split("原文结束>>>")[0])          # AI 读到的正文不是空的
                    self.assertIn("1 张表格会由程序原样放在正文后面", seen["sys"])

    def test_他说了不带附件_或自己去掉过_就不带(self):
        self.assertFalse(self.turn({**self.AI, "attach_original": False}, "转发给魏一，不用带附件")[0]["draft"]["attach_original"])
        cur = {"action": "forward", "to": ["wei@test.cn"], "body": "x", "attach_original": False}
        self.assertFalse(self.turn(self.AI, "语气正式一点", cur)[0]["draft"]["attach_original"])
        self.assertFalse(self.turn({**self.AI, "attach_original": True}, "语气正式一点", cur)[0]["draft"]["attach_original"])
        self.assertTrue(self.turn({**self.AI, "attach_original": True}, "把附件也带上", cur)[0]["draft"]["attach_original"])

    def test_自动化转发(self):
        for q in (False, True):
            with self.subTest(q):
                cfg = engine.load_config()
                cfg["auto_rules"] = []
                engine.save_config(cfg)
                rid = autorules.add("forward_to", sender="su@test.cn", keyword="名单公示", to=["wei@test.cn"], quote=q)["id"]
                r = autorules.forward_to(self.i, next(x for x in engine.load_config()["auto_rules"] if x["id"] == rid))
                self.assertEqual(r["doubt"], "")
                self.full(self.send(r["drafts"][0]["draft_id"]))

    def by_group(self, edit=None, ask="", do="each", subject="【公示】甲区新增客户", said="各部门：甲区申请新增以下客户，请反馈。", passed=False, ai=True, hit=("甲区",), sender=("su@test.cn", "苏晴"), tpl="", quote=False):
        """讲到哪个区就整封转给哪个区的负责人，直接发出。返回（发出去的几封, 消息）。"""
        cfg = engine.load_config()
        who = [("魏一", "wei@test.cn", "甲区"), ("钱二", "qian@test.cn", "乙区")]
        cfg.update(auto_rules=[], learned_rules=[], allow_auto_send=True, groups=[{"name": g, "contacts": [{"name": n, "email": e}]} for n, e, g in who], directory=[{"name": n, "email": e, "groups": [g], "relay": "to"} for n, e, g in who])
        engine.save_config(cfg)
        rid = autorules.add("to_group", only=[{"name": "公示", "do": do, "ask": ask}], quote=quote, tpl=tpl)["id"]
        autorules.set_send(rid, True, autorules._now_to(autorules._rule(rid)))

        def answer(ai_, p, **k):
            p = p if isinstance(p, str) else p[-1]["content"]
            if "【自动化】" in p:
                return {"hits": [{"i": int(n), "rule": "R0", "cases": [f"公示 › {g}" for g in hit] if do == "each" else ["公示"], "why": "新增客户", "sure": True} for n in re.findall(r"^(\d+)｜发件人", p, re.M)] if hit else [], "look": []}
            return {"edits": [{"name": g, **(edit or {})} for g in hit]} if "【特殊要求】" in p else {}
        inner, a = para(said) + tab(), len(self.box.sent)
        with mock.patch.object(llm, "ready", lambda c: ai), mock.patch.object(llm, "ask_json", answer):
            i = self.get(("转发: " if passed else "") + subject, page(inner=inner, subject=subject) if passed else f"<html><body>{inner}</body></html>") if sender[0] == "su@test.cn" else self.box.arrive(subject, "", html=f"<html><body>{inner}</body></html>", files=[self.file], sender=sender)
            engine.scan()
        return self.box.sent[a:], "".join(x["text"] for x in engine.load_state()["notices"] if (x.get("go") or {}).get("mid") == i)

    def test_讲到哪个区就转给哪个区的人_附件原表原文都在(self):
        new = "魏总：\n甲区申请新增以下客户，请反馈意见，如有不同意见请填写附件。\n编号：80801"                 # AI 照特殊要求重写了正文，还把表格抄成了字
        for passed in (False, True):
            for kw in ({}, {"quote": True}, {"ask": "称呼写魏总", "edit": {"body": new}}, {"ask": "称呼写魏总，请他反馈", "edit": {"files_off": ["附件二：意见反馈表.xlsx"]}}):
                with self.subTest(passed=passed, **kw):
                    ms, _ = self.by_group(passed=passed, **kw)
                    self.assertEqual([m["to"] for m in ms], [["wei@test.cn"]])
                    self.full(ms[0], asked=False)
                    self.assertIn("甲区申请新增以下客户", realbox.seen(ms[0]["html"]))
        ms, _ = self.by_group(subject="【公示】乙区新增客户", said="乙区申请新增以下客户。", hit=("乙区",))
        self.assertEqual([m["to"] for m in ms], [["qian@test.cn"]])
        ms, _ = self.by_group(ask="称呼写魏总，不用带附件", edit={"files_off": ["附件二：意见反馈表.xlsx"]})      # 要求里说了不带的，照办
        self.assertEqual([list(m["bytes"]) for m in ms], [[]])

    def test_没自动发出的_写明原因和怎么办(self):
        for word, kw in (("别的分组", {"hit": ("甲区", "乙区")}), ("没有经过 AI 判断", {"ai": False}), ("不是你们公司的", {"sender": ("x@evil.cn", "某人")}), ("整封转给讲到的那个分组", {"do": "split", "subject": "【公示】新增客户"})):
            with self.subTest(word):
                ms, said = self.by_group(**kw)
                self.assertEqual((ms, said.count(word)), ([], 1), said)
        self.assertEqual(self.by_group(hit=(), subject="甲区周会"), ([], ""))

    def test_附件取不出来_要说是哪个(self):
        with mock.patch.object(self.box, "save_attachments", lambda i, d: []):
            r = self.save()
            said = compose.send_prepare_batch([r["draft_id"]])[0]["warn"]
            self.assertTrue(any("附件二：意见反馈表.xlsx" in w and "没有带上" in w for w in said), said)
            self.assertEqual(r["missing"], ["附件二：意见反馈表.xlsx"])
            p = forward.prepare(self.i)
            self.assertTrue(any("附件二：意见反馈表.xlsx" in n and "没有取出来" in n for n in p["notes"]), p["notes"])
        self.assertEqual(self.save()["missing"], [])

    def test_同步时读到的正文不是空的(self):
        self.assertIn(ASK, engine.load_state()["messages"][self.i]["snippet"])
        self.assertIn(ASK, (library.get(self.i) or {}).get("body") or "")
        self.assertIn(ASK, topics._text({"subject": "转发: 名单公示", "body": text(page())}))
        self.assertIn(ASK, compose.start(self.i)["body"])
        self.assertEqual(len(compose.start(self.i)["tables"]), 1)

    # ---- 从右下角助理、写邮件里说「转发」
    def tool(self, name, said="", **a):
        acts = []
        r = assistant.run_tool(name, a, engine.load_config(), acts, said)
        return r, acts

    def test_助理转发_是真的转发(self):
        _, acts = self.tool("suggest_forward", email_id=self.i, to=["魏一"], body="魏一，你好：\n见下表。")
        self.assertEqual((acts[0]["type"], acts[0]["to"], acts[0]["whole"]), ("forward", ["wei@test.cn"], True))
        _, acts = self.tool("suggest_forward", email_id=self.i)                       # 没说给谁：还是打开拆分分发
        self.assertFalse(acts[0].get("whole"))

    def test_助理把转发写成新邮件_改回转发(self):
        for s in ("转发: 名单公示", "转发：名单公示", "Fw: 名单公示"):
            _, acts = self.tool("suggest_new_mail", to=["魏一"], subject=s, body="魏一，你好：\n申请部门：甲部")
            self.assertEqual((acts[0]["type"], acts[0]["email_id"], acts[0]["to"]), ("forward", self.i, ["wei@test.cn"]))
        _, acts = self.tool("suggest_new_mail", "把苏晴的名单公示转发给魏一", to=["魏一"], subject="名单公示", body="x")      # 主题没写「转发」，可他说了
        self.assertEqual((acts[0]["type"], acts[0]["say"]), ("forward", "把苏晴的名单公示转发给魏一"))
        for said, s in (("写封信说说名单公示的进展", "名单公示的进展"), ("写封信催一下名单公示", "名单公示"), ("把周报转发给魏一", "周报")):
            _, acts = self.tool("suggest_new_mail", said, to=["魏一"], subject=s, body="x")
            self.assertEqual(acts[0]["type"], "new_mail", said)

    def write(self, said, draft=None, **j):
        """在「写邮件」里说一句话，AI 按 j 写。"""
        with mock.patch.object(llm, "ready", lambda a: True), mock.patch.object(llm, "ask_json", lambda ai, msgs, **k: {"say": "已写好", "mode": "one", "to": ["魏一"], **j}):
            return newmail.turn([{"role": "user", "content": said}], draft or {})

    def test_写邮件里说转发_换到真正的转发(self):
        """真出过的事：表格被抄成几行字，附件没了，正文还写着「请填写附件」。"""
        text_ = "魏总：\n请反馈意见，如有不同意见请填写附件。\n申请部门：甲部\n编号：80801"
        r = self.write("把苏晴那封名单公示转发给魏一", subject="转发: 名单公示", body=text_)
        f = r["forward"]
        self.assertEqual((f["email_id"], f["to"], r["draft"]), (self.i, ["wei@test.cn"], {}))
        d = self.turn(self.AI, f["say"], {"action": "forward", "to": f["to"], "attach_original": True, "quote": False})[0]["draft"]      # 页面接着做的：把这句话交给转发页
        self.full(self.send(compose.save(f["email_id"], d)["draft_id"]), asked=False)
        for said, s in (("写一封名单公示的提醒", "名单公示提醒"), ("通知魏一周五开会，请他们转发给各组", "周五开会"), ("写封信问问名单公示", "名单公示")):
            self.assertNotIn("forward", self.write(said, subject=s, body="魏一，你好：\n说明一下。"), said)
        self.assertNotIn("forward", self.write("把名单公示转发给魏一", {"files": [{"id": "0" * 16, "name": "我自己加的.xlsx"}]}, subject="转发: 名单公示", body=text_))      # 自己另外加了附件的，照他的来

    def test_手写成新邮件的转发_存草稿和发送前都写明少了什么(self):
        r = newmail.save({"mode": "one", "to": ["wei@test.cn"], "cc": [], "subject": "转发: 名单公示", "body": "魏一，你好：\n申请部门：甲部"})[0]
        self.assertEqual(r["lost"], ["附件二：意见反馈表.xlsx", passing.TABLE])
        w = compose.send_prepare_batch([r["draft_id"]])[0]["warn"]
        self.assertTrue(any("附件二：意见反馈表.xlsx" in x and "正文里的表格" in x for x in w), w)
        self.assertNotIn("lost", newmail.save({"mode": "one", "to": ["wei@test.cn"], "cc": [], "subject": "周五开会", "body": "魏一，你好：\n周五开会。"})[0])

    def test_原发件人直接发来的_每条路都不少(self):
        """不是转来的，是对方直接写的：表格、附件本来就在这一封里。"""
        raw = "<html><body>" + para(ASK) + tab() + "</body></html>"
        self.i = self.get("另一份公示", raw)
        self.full(self.send(self.save()["draft_id"]))
        for auto in (False, True):
            self.full(self.send(compose.save(self.i, self.turn({**self.AI, "attach_original": False}, auto=auto)[0]["draft"])["draft_id"]), asked=False)
        self.assertEqual(self.write("把另一份公示转发给魏一", subject="转发: 另一份公示", body="x")["forward"]["email_id"], self.i)

    def test_拆分时没带上的要写明(self):
        wb = openpyxl.load_workbook(self.file)                # 里面有数据、又没写归谁的；空白表每人一份，不算没带上
        wb.active.append(["样例单位", 1200])
        wb.save(self.file)
        self.i = self.get()
        cfg = engine.load_config()
        cfg["groups"] = [{"name": "甲部", "contacts": [{"name": "魏一", "email": "wei@test.cn"}]}]
        engine.save_config(cfg)
        p = forward.prepare(self.i)
        r = forward.create(self.i, [dict(next(x for x in p["items"] if x["group"] == "甲部"), files=[], to=["wei@test.cn"])])
        self.assertTrue(any("附件二：意见反馈表.xlsx" in w for w in r["warnings"]), r["warnings"])
        w = compose.send_prepare_batch([r["drafts"][0]["draft_id"]])[0]["warn"]
        self.assertTrue(any("没有带上" in x for x in w), w)


class 普通附件不当成正文图片(unittest.TestCase):
    def test_表格带了图片编号也还是附件(self):
        class A:
            def __init__(self, n):
                self.FileName = self.DisplayName = n
        got = {"表.xlsx": "c1", "说明.pdf": "c2", "图.png": "c3", "logo": "c4"}
        atts = [A(n) for n in got]

        class It:
            HTMLBody = "".join(f'<img src="cid:{c}">' for c in got.values())

            class Attachments:
                Count = len(atts)
                Item = staticmethod(lambda i: atts[i - 1])
        with mock.patch.object(outwin, "_prop", lambda a, k, d="": got[a.FileName] if k == outwin.CID else d):
            self.assertEqual([(n, bool(c)) for _, n, c in outwin._atts(It)], [("表.xlsx", False), ("说明.pdf", False), ("图.png", True), ("logo", True)])


if __name__ == "__main__":
    unittest.main()
