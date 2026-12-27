"""分情况处理的自动化、照以前的做法学、对话里读附件、写了一半不丢。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import contextlib
import datetime as dt
import glob
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import accounts, asks, attach, autorules, compose, defaults, engine, forward, library, llm, mail, outlook, signs, topics, ways, web, writer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = dt.datetime.now().isoformat(timespec="seconds")
cp = lambda x: json.loads(json.dumps(x))


def msg(i, subject, body="", sender="su@test.cn", name="苏晴", **kw):
    return dict({"id": i, "sender": sender, "sender_name": name, "subject": subject, "snippet": body, "body": body, "time": NOW, "actions": [], "attachments": []}, **kw)


class 底子(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = defaults.fill_defaults({"account": "me@x.com", "setup_done": True, "groups": [
            {"name": "研发部", "aliases": ["研发中心"], "contacts": [{"name": "李一", "email": "li@x.com"}]},
            {"name": "客服部", "aliases": [], "contacts": [{"name": "王二", "email": "wang@x.com"}]},
            {"name": "空组", "aliases": [], "contacts": []}],
            "directory": [{"name": "李一", "email": "li@x.com", "title": "经理"}, {"name": "王二", "email": "wang@x.com"}, {"name": "赵小明", "email": "zhao@x.com"}, {"name": "赵小红", "email": "hong@x.com"}]})
        self.st = {"messages": {}, "todos": {}, "draft_index": {}}
        self.ready, self.said, self.asked = True, {}, []
        def ask(ai, p, **k):
            self.asked.append(p)
            r = self.said.pop(0) if isinstance(self.said, list) else self.said
            if isinstance(r, Exception):
                raise r
            return cp(r)
        self.ps = [mock.patch.object(engine, "load_config", lambda: cp(self.cfg)), mock.patch.object(engine, "save_config", lambda c: self.__dict__.update(cfg=cp(c))),
                   mock.patch.object(engine, "load_state", lambda: cp(self.st)), mock.patch.object(engine, "save_state", lambda s: self.__dict__.update(st=cp(s))),
                   mock.patch.object(engine, "log", lambda *a: None), mock.patch.object(engine, "DATA", self.tmp.name), mock.patch.object(library, "DB", os.path.join(self.tmp.name, "l.db")),
                   mock.patch.object(library, "_ready", False), mock.patch.object(llm, "ready", lambda ai: self.ready), mock.patch.object(llm, "ask_json", ask)]
        for p in self.ps:
            p.start()
        ways._cache["at"] = 0

    def tearDown(self):
        for p in self.ps:
            p.stop()
        ways._cache["at"] = 0
        self.tmp.cleanup()

    def rule(self, **kw):
        i = autorules.add("to_group", **kw)["id"]
        return next(r for r in self.cfg["auto_rules"] if r["id"] == i)


class 自动发(底子):
    """看懂内容再处理的，也能自动发送：拿得准的直接发，有一点疑问就留在草稿箱、写明原因。"""

    def setUp(self):
        super().setUp()
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        self.box, self.sent = {}, []
        def create(i, items, ok=True):
            out = []
            for x in items:
                d = str(100 + len(self.box))
                self.box[d] = {"to": x["to"], "cc": x["cc"], "subject": "s"}
                out += [{"group": g, "draft_id": d, "to": x["to"], "files": x["files"]} for g in x["groups"]]
            return {"drafts": out, "skipped": [], "warnings": []}
        more = [mock.patch.object(forward, "prepare", lambda i: {"whole": {"subject": "转发：事", "body": "正文", "files": [{"name": f} for f in self.files]}, "deadline": ""}),
                mock.patch.object(forward, "create", create), mock.patch.object(mail, "get_recipients", lambda i: (self.had, []), create=True),
                mock.patch.object(mail, "draft_info", lambda d: self.box[d], create=True), mock.patch.object(mail, "for_draft", lambda d: contextlib.nullcontext(), create=True),
                mock.patch.object(mail, "send_confirmed_draft", lambda d: self.sent.append(d), create=True), mock.patch.object(engine, "mark_draft_sent", lambda *a, **k: None)]
        self.files, self.had = [], []
        for p in more:
            p.start()
            self.addCleanup(p.stop)

    def go(self, only, hit, sender="su@x.com", sure=True, **kw):
        r = self.rule(only=only, **kw)
        autorules.set_send(r["id"], True, autorules._now_to(r))
        self.st["messages"]["a"] = msg("a", "事", sender=sender)
        r = next(x for x in self.cfg["auto_rules"] if x["id"] == r["id"])
        engine.auto_forward_one("a", dict(r, hit=hit, sure=sure), "事")
        return (self.st["messages"]["a"].get("auto_note") or {}).get("text", "")

    ONE = [{"name": "报价", "when": "讲报价的", "to": ["赵小明"]}]

    def test_拿得准的直接发出(self):
        self.assertEqual((self.go(self.ONE, ["报价"]), self.sent), ("", ["100"]))
        self.assertIn("发出 1 封", self.st["notices"][-1]["text"])

    def test_有疑问的留在草稿箱_写明原因(self):
        for word, kw in (("拿不准", {"sure": False}), ("不是你们公司的", {"sender": "who@evil.cn"})):
            self.st.pop("notices", None)
            self.assertIn(word, self.go(self.ONE, ["报价"], **kw))
            self.assertIn(word, self.st["notices"][-1]["text"])
        self.files = ["总表.xlsx"]                                                   # 同一份附件整份发给几个分组：可能带着别人的数据
        self.assertIn("别的分组", self.go(["研发部", "客服部"], ["研发部", "客服部"]))
        self.assertEqual(self.sent, [])

    def test_外面的人_在联系人里或者学过的才算信得过(self):
        self.cfg["directory"].append({"name": "客户", "email": "a@out.cn"})
        ok = lambda s, r={}: topics.known_sender(self.cfg, r, {"sender": s})
        self.assertEqual([ok("new@x.com"), ok("a@out.cn"), ok("b@out.cn"), ok(""), ok("b@out.cn", {"learn": [{"email": "b@out.cn"}]}), ok("b@out.cn", {"cases": {"x": {"from": "b@out.cn"}}})], [True, True, False, False, True, True])
        with mock.patch.object(accounts, "mine", lambda c: {"me@qq.com"}):             # 公共邮箱后缀一样不算同公司
            self.assertFalse(ok("stranger@qq.com"))

    def test_已经收到的人去掉_还能发(self):
        self.had = ["wang@x.com"]
        self.go([{"name": "报价", "when": "x", "to": ["赵小明", "王二"]}], ["报价"])
        self.assertEqual((self.sent, self.box["100"]["to"]), (["100"], ["zhao@x.com"]))

    def test_几个分组合写的一封只发一次(self):
        self.go(["研发部", {"name": "也给李一", "when": "x", "to": ["li@x.com"]}], ["研发部", "也给李一"])
        self.assertEqual(self.sent, ["100"])

    def test_多出来的人不发_特殊要求点了名的可以(self):
        want = {"to": ["zhao@x.com"], "cc": []}
        t, s = {"action": "to_group"}, {"action": "split"}
        info = {"to": ["zhao@x.com"], "cc": ["li@x.com"]}
        self.assertEqual([autorules.fits(t, info, want), autorules.fits(t, info, want, ["li@x.com"]), autorules.fits(s, info, want, ["li@x.com"]), autorules.fits(t, {"to": [], "cc": []}, want)], [False, True, False, False])

    def test_回复是AI现写的_不自动发(self):
        with mock.patch.object(asks, "reply", lambda *a: {"to": ["su@x.com"], "cc": [], "subject": "回复", "body": "收到"}), mock.patch.object(compose, "save", lambda i, d: {"draft_id": "r1"}):
            why = self.go([dict(self.ONE[0], also=["reply"])], ["报价"])
        self.assertEqual(self.sent, ["100"])
        self.assertIn("回复是 AI 现写的", why)

    def test_没开自动发送的照旧只写草稿(self):
        r = self.rule(only=self.ONE)
        self.st["messages"]["a"] = msg("a", "事", sender="su@x.com")
        engine.auto_forward_one("a", dict(r, hit=["报价"], sure=True), "事")
        self.assertEqual((self.sent, len(self.box)), ([], 1))

    def test_AI没说有没有把握_按没把握算(self):
        r = self.rule(only=self.ONE)
        self.said = [{"hits": [{"i": 0, "rule": "R0", "cases": ["报价"]}]}, {"hits": [{"i": 0, "rule": "R0", "cases": ["报价"], "sure": True}]}]
        m = [msg("a", "报价", "请看一下这次的报价，" * 9)]
        self.assertEqual([topics.match(self.cfg, m)[0]["a"][0]["sure"] for _ in "12"], [False, True])


class 转达不替人加后果(unittest.TestCase):
    """真发生过：原邮件只说「本周内反馈」，AI 写成「逾期视为不再保留」。能自动发送以后，这种话会直接发到别人手里。"""

    def test_原文没说的后果去掉_说了的留着(self):
        f = writer.no_threat
        self.assertEqual(f("请核对，于本周内反馈给我，逾期视为不再保留。\n附件请查收。", "请核对，本周内反馈"), "请核对，于本周内反馈给我。\n附件请查收。")
        self.assertEqual(f("请于周五前用完，否则清零。", "到期没用完的话，否则清零"), "请于周五前用完，否则清零。")
        for x in ("", "请查收，谢谢！", "一共 3 项：\n\n1. 甲；\n2. 乙"):
            self.assertEqual(f(x, ""), x)


class AI没说清是哪种情况(底子):
    """真发生过：AI 说符合这条、情况却留空，程序不声不响就丢了，用户只看到「没有自动处理」。"""

    def hit(self, only, *cases, **kw):
        r, n = self.rule(only=only, **kw), len(self.asked)
        self.said = [{"hits": [{"i": 0, "rule": "R0", "cases": c, "sure": True}]} for c in cases]
        got = topics.match(self.cfg, [msg("a", "事", "这次的报价请大家看一下，" * 9)], [r])[0].get("a")
        return got and got[2], len(self.asked) - n

    ONE = [{"name": "报价", "when": "讲报价的", "to": ["赵小明"]}]
    TWO = ONE + [{"name": "合同", "when": "讲合同的", "to": ["王二"]}]

    def test_只有一种情况_留空也算(self):
        self.assertEqual(self.hit(self.ONE, []), (["报价"], 1))

    def test_几种情况_再问一次_还说不清就不处理(self):
        self.assertEqual(self.hit(self.TWO, [], ["合同"]), (["合同"], 2))
        self.assertEqual(self.hit(self.TWO, [], []), (None, 2))
        self.assertEqual(self.hit(["研发部"], [], []), (None, 2))                       # 只有分组名字的：可能是没点名，不能替它认

    def test_名字写得不完全一样也认_编出来的不认(self):
        for x in ("情况「报价」", "报价。", " 报价 "):
            self.assertEqual(self.hit(self.TWO, [x]), (["报价"], 1), x)
        self.assertEqual(self.hit(self.ONE, ["别的事"], ["别的事"]), (None, 2))


class 说自动发送(底子):
    def test_说法认得准(self):
        f, only = autorules.said_send, autorules.only_send
        for t in ("设置为自动发送", "改成自动发送吧", "不用我确认，直接发出去", "不用确认直接发送", "Set this to auto-send"):
            self.assertEqual((f(t), only(t)), (True, True), t)
        for t in ("不要自动发送", "先放草稿箱", "关掉自动发送"):
            self.assertEqual((f(t), only(t)), (False, False), t)
        for t in ("自动转发给对应的人", "讲报价的直接发给李工", "每封都转给王二"):
            self.assertIsNone(f(t), t)
        self.assertEqual((f("再抄送王二，并自动发送"), only("再抄送王二，并自动发送")), (True, None))
        self.assertEqual((f("报价的转给王二", True), f("自动发给各组", True)), (None, True))      # AI 说要，也得他自己提到过

    def test_只说了自动发送_不问AI_别的不动(self):
        self.assertEqual(autorules.ai_draft("设置为自动发送", base={"by": "cases", "cases": []}), {"only_send": True})
        self.assertEqual(self.asked, [])
        self.said = {"by": "cases", "cases": [{"name": "报价", "when": "讲报价", "do": "forward", "to": ["赵小明"]}]}
        self.assertEqual(autorules.ai_draft("讲报价的转给赵小明，不用确认直接发送")["send"], True)
        self.assertIsNone(autorules.ai_draft("讲报价的转给赵小明")["send"])


class 学到的要有出处(unittest.TestCase):
    SRC = [{"n": 1, "subject": "额度清单", "text": "请在本周提报需找回额度的名单", "sent": "拆分给 2 份 请核对后反馈名单，同时抄送我"},
           {"n": 2, "subject": "额度提醒", "text": "请及时使用剩余额度，否则清零", "sent": ""}, {"n": 3, "subject": "额度提醒", "text": "请尽快用完剩余额度或续签", "sent": ""}]

    def go(self, *a):
        return [(x["text"], x["n"], x["of"]) for x in ways.proven([dict(zip(("text", "kind", "proof"), (t, k, [{"n": n, "quote": q} for n, q in p]))) for t, k, p in a], self.SRC)]

    def test_一封这样不能说成都是(self):
        self.assertEqual(self.go(("这几封都要提报需找回额度的名单", "about", [(1, "提报需找回额度的名单")])), [("要提报需找回额度的名单", 1, 3)])
        self.assertEqual(self.go(("都在讲剩余额度", "about", [(2, "剩余额度"), (3, "剩余额度"), (1, "剩余额度")])), [("讲剩余额度", 2, 3)])      # 第 1 封里没有这句：不算

    def test_对不上原文的_讲签名的不要(self):
        self.assertEqual(self.go(("要交周报", "about", [(1, "每周五交周报")]), ("没有依据", "about", []), ("结尾署名并附联系方式", "do", [(1, "同时抄送我")]), ("编号不对", "about", [(9, "剩余额度")])), [])

    def test_怎么处理只看处理过的(self):
        self.assertEqual(self.go(("都请对方反馈时抄送你", "do", [(1, "同时抄送我")]), ("都让人续签", "do", [(3, "剩余额度或续签")])), [("都请对方反馈时抄送你", 1, 1)])
        self.assertEqual([ways.proven(x, self.SRC) for x in (None, "x", ["一句话"], [{"text": "a", "proof": "b"}])], [[], [], [], []])
        self.assertEqual(ways.shown(["结尾署名某某", "要求本周反馈"]), [{"text": "要求本周反馈"}])


class 签名只出现一次(unittest.TestCase):
    SIG = "Ming Wang | 王小明\n产品部\nT：138-0000-1111\nE：wxm@corp.test"

    def test_正文里已经有的去掉(self):
        cut = lambda b, **k: signs.cut(b, self.SIG, "王小明", **k)
        body = "李一，你好：\n请查收。\n谢谢！"
        for tail in ("\n" + self.SIG, "\n\n王小明\n产品部\n电话：138 0000 1111", "\nMing Wang | 王小明\n产品部", "\n--\n王小明\nwxm@corp.test\n\n"):
            self.assertEqual(cut(body + tail), body, tail)
        for keep in (body, body + "\n王小明", "你好：\n有事打我电话 138-0000-1111", "你好：\n请转给\n产品部", self.SIG, ""):      # 你自己写的一个名字、正文里提到电话部门的，不动
            self.assertEqual(cut(keep), keep)
        self.assertEqual(cut(body + "\n王小明", bare=True), body)
        self.assertEqual((signs.ready(self.SIG, self.SIG), signs.ready("王小明", self.SIG)), ("", "王小明"))       # 整封只有签名：后面还会加，不能变成两遍
        self.assertEqual(signs.cut(body + "\n王小明", "", "王小明", bare=True), body + "\n王小明")                # 没设签名：不会另外加，就留着

    def test_每个写草稿的地方都过一遍(self):
        for f, n in (("compose.py", 1), ("forward.py", 1), ("newmail.py", 1)):
            with open(os.path.join(ROOT, "mailbot", f), encoding="utf-8") as fh:
                s = fh.read()
            self.assertEqual((s.count("mail.signature_html(") - s.count("signs.blank("), s.count("signs.ready(")), (n, n), f)      # signs.blank：发送前看是不是只有签名，不写草稿
        used = [f for f in glob.glob(os.path.join(ROOT, "mailbot", "*.py")) if "mail.signature_html(" in pathlib.Path(f).read_text(encoding="utf-8")]
        self.assertEqual(len(used), 3)                                                          # 新加了写草稿的地方，也要去重

    def test_给AI看以前的邮件_不带签名(self):
        c = {"my_name": "王小明", "signature_name": "标准", "account": "none@x"}
        self.assertEqual(signs.strip("你好：\n请查收。\nMing Wang | 王小明\n产品部\nT：1", c), "你好：\n请查收。")
        self.assertEqual(signs.strip("你好：\n王小明那份请查收。\n谢谢", c), "你好：\n王小明那份请查收。\n谢谢")


class 分情况(底子):
    def test_不管谁发来的_讲到哪个分组就给哪个分组(self):
        r = self.rule()
        self.said = {"hits": [{"i": 0, "rule": "R0", "cases": ["研发部", "编的部门"], "why": "研发排期"}, {"i": 1, "rule": "R0", "cases": []}, {"i": 9, "rule": "R0", "cases": ["研发部"]}]}
        self.said = [self.said, {"hits": []}]                                          # 没写情况的会单独再问一次
        hits, miss = topics.match(self.cfg, [msg("a", "排期"), msg("b", "午饭", sender="x@y.cn")])
        self.assertEqual({k: v[2] for k, v in hits.items()}, {"a": ["研发部"]})         # 编出来的名字、没点名的、序号不对的都不算
        self.assertEqual((miss, hits["a"][0]["id"]), ([], r["id"]))
        self.assertIsNone(autorules.match(self.cfg, msg("a", "排期")))                    # 不会被当成按主题认的

    def test_同一个人发来的_讲的不同给不同的人(self):
        self.rule(only=[{"name": "报价", "from": "su@test.cn", "when": "讲报价的", "to": ["赵小明"]}, {"name": "其他", "from": "苏晴 <su@test.cn>", "when": "别的事", "to": ["hong@x.com"], "cc": ["李一"]},
                        {"name": "别人的", "from": "bo@test.cn", "do": "fyi"}])
        self.said = {"hits": [{"i": 0, "rule": "R0", "cases": ["报价", "别人的"]}]}
        hits, _ = topics.match(self.cfg, [msg("a", "新价格"), msg("c", "无关", sender="no@test.cn")])
        self.assertEqual(hits["a"][2], ["报价"])                                          # 发件人对不上的情况不算
        self.assertNotIn("无关", self.asked[0])                                          # 每种情况都限定了发件人：不相干的人的邮件不拿去问
        tg = topics.targets(self.cfg, hits["a"][0])
        self.assertEqual((tg["报价"]["to"], tg["其他"]["cc"], topics.todo(self.cfg, hits["a"][0], ["别人的"])), (["zhao@x.com"], ["li@x.com"], ("fyi", False)))

    def test_没开AI只认写明的名字_正文带一次不算(self):
        self.ready = False
        self.rule()
        hits, _ = topics.match(self.cfg, [msg("a", "研发中心排期"), msg("b", "通知", "苏晴\n客服部"), msg("c", "通知", "客服部的事，请客服部看"), msg("d", "表", attachments=["研发部.xlsx"])])
        self.assertEqual({k: v[2] for k, v in hits.items()}, {"a": ["研发部"], "c": ["客服部"], "d": ["研发部"]})

    def test_AI没回应时写了情况的不瞎猜_并说有几封没判断(self):
        self.rule(only=[{"name": "研发部", "when": "只要排期"}])
        self.said = RuntimeError("断网")
        self.assertEqual(topics.match(self.cfg, [msg("a", "研发部排期")]), ({}, ["a"]))

    def test_写草稿_跳过发件人和已经收到的人_同一批人只写一封(self):
        r = self.rule(only=["研发部", "客服部", {"name": "也给王二", "when": "x", "to": ["wang@x.com"]}])
        self.st["messages"]["a"] = msg("a", "排期")
        made = []
        ps = [mock.patch.object(forward, "prepare", lambda i: {"whole": {"subject": "转发：排期", "body": "正文", "files": []}, "deadline": ""}),
              mock.patch.object(forward, "create", lambda i, items: made.extend(items) or {"drafts": [{"group": g, "draft_id": n} for n, x in enumerate(items) for g in x["groups"]], "skipped": []}),
              mock.patch.object(mail, "get_recipients", lambda i: (["LI@x.com"], []), create=True)]
        for p in ps:
            p.start()
        try:
            d = topics.drafts("a", r, ["研发部", "客服部", "也给王二"])
        finally:
            for p in ps:
                p.stop()
        self.assertEqual([(x["to"], x["groups"]) for x in made], [(["wang@x.com"], ["客服部", "也给王二"])])
        self.assertIn("已经收到", d["note"])

    def test_自动发送_要核对过收件人才打得开_改了内容自动关(self):
        r = self.rule(only=["研发部", {"name": "报价", "when": "讲报价的", "to": ["赵小明"]}, {"name": "记一下", "when": "x", "do": "todo"}])
        cur = lambda: next(x for x in self.cfg["auto_rules"] if x["id"] == r["id"])
        seen = {"研发部": {"to": ["li@x.com"], "cc": []}, "报价": {"to": ["zhao@x.com"], "cc": []}}
        with self.assertRaisesRegex(ValueError, "允许自动发送"):
            autorules.set_send(r["id"], True, seen)
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        for bad in ({}, dict(seen, 报价={"to": ["hong@x.com"], "cc": []})):
            with self.assertRaisesRegex(ValueError, "收件人刚刚变了"):
                autorules.set_send(r["id"], True, bad)
        autorules.set_send(r["id"], True, seen)
        self.assertTrue(autorules.sends(self.cfg, cur()) and autorules.view()["items"][0]["send"])
        self.assertTrue(autorules.follow(self.cfg, {"研发部": "产研部"}) and autorules.sends(self.cfg, cur()))      # 分组改名不影响
        n = autorules.edit(r["id"], only=[{"name": "报价", "when": "讲什么都算", "to": ["赵小明"]}])
        self.assertTrue(n["send_off"] and not n["send"])
        t = self.rule(only=[{"name": "记一下", "when": "x", "do": "todo"}])
        with self.assertRaisesRegex(ValueError, "没有要自动发的"):
            autorules.set_send(t["id"], True, {})

    def test_保存时说清楚缺什么(self):
        for only, word in (([{"name": "新情况", "when": "x"}], "新情况"), ([{"name": "a", "to": ["赵"]}], "赵小明"), (["空组"], "空组")):
            with self.assertRaises(ValueError) as e:
                autorules.add("to_group", only=only)
            self.assertIn(word, str(e.exception))
        r = self.rule(only=[{"name": "研发部", "cc": ["王二"]}])                             # 只加抄送：收件人还是分组里的人
        self.assertEqual([(t["to"], t["cc"]) for t in topics.targets(self.cfg, r).values()], [(["li@x.com"], ["wang@x.com"])])
        self.rule(only=[{"name": "自己办", "when": "x", "do": "todo"}])                     # 不发邮件的不用写收件人

    def test_改一项其他不变_改过的收件人跟着走(self):
        r = self.rule(only=[{"name": "研发部", "when": "排期"}, {"name": "客服部"}], quote=True)
        autorules.set_route(r["id"], "客服部", ["赵小明"], [])
        n = autorules.edit(r["id"], about="项目")["id"]
        r = next(x for x in self.cfg["auto_rules"] if x["id"] == n)
        self.assertEqual((len(self.cfg["auto_rules"]), r["about"], r["quote"], r["cases"]["研发部"]["when"], r["route"]["客服部"]["to"]), (1, "项目", True, "排期", ["zhao@x.com"]))
        autorules.migrate()
        v = autorules.view()["items"][0]
        self.assertTrue(v["topic"] and v["example"] and v["mails"] and not v["block"])
        g = autorules.detail(n)["plan"]["groups"]
        self.assertEqual([x["to_e"] for x in g], [["li@x.com"], ["zhao@x.com"]])


class 按分组来(底子):
    """「拆分给对应分组的人」以前存成了「整封转发给所有分组」：规则里没有地方记怎么拆、给哪几个。"""
    SPLIT = {"name": "清单", "when": "讲清单的", "do": "split", "groups": ["研发部", "客服部"]}

    def setUp(self):
        super().setUp()
        self.cfg["groups"][2]["contacts"] = [{"name": "赵小红", "email": "hong@x.com"}]

    def test_说了拆分就存成拆分_只有点名的分组(self):
        self.said = {"by": "cases", "cases": [{"name": "清单", "when": "讲清单的", "do": "each", "groups": ["研发中心", "客服部", "编的部门"]}]}
        r = autorules.ai_draft("清单按部门拆分给对应的人")                          # AI 答成了整封转发：以他说的为准
        self.assertEqual((r["only"][0]["do"], r["only"][0]["groups"]), ("split", ["研发部", "客服部"]))
        self.assertIn("编的部门", r["unsure"])
        self.assertEqual(autorules.ai_draft("清单不用拆，直接转给对应部门")["only"][0]["do"], "each")
        x = self.rule(only=r["only"])
        self.assertEqual([(t["label"], t["do"], t["to"]) for _, t in topics.rows(self.cfg, x)], [("研发部", "split", ["li@x.com"]), ("客服部", "split", ["wang@x.com"])])
        v = autorules.view()["items"][0]
        self.assertEqual((v["label"], v["cases"][0]["groups"]), ("拆分给各人", ["研发部", "客服部"]))

    def test_全选等于不限_选的分组没人要说清楚(self):
        x = self.rule(only=[dict(self.SPLIT, groups=["研发部", "客服部", "空组"])])
        self.assertFalse(x["cases"]["清单"].get("groups"))
        self.cfg["groups"][2]["contacts"] = []
        with self.assertRaisesRegex(ValueError, "空组"):
            autorules.add("to_group", only=[dict(self.SPLIT, groups=["空组"])])
        with self.assertRaisesRegex(ValueError, "不在联系人里"):
            autorules.add("to_group", only=[dict(self.SPLIT, groups=["没有的"])])

    def test_整封转给讲到的分组_AI从选中的里面挑(self):
        self.rule(only=[{"name": "项目", "when": "讲项目的", "do": "each", "groups": ["研发部", "客服部"]}])
        self.said = {"hits": [{"i": 0, "rule": "R0", "cases": ["项目 › 研发部", "项目 › 空组"], "why": "x"}]}
        hits, _ = topics.match(self.cfg, [msg("a", "排期")])
        r, _, gs = hits["a"]
        self.assertEqual((gs, topics.groups_of(self.cfg, r, gs)), (["项目 › 研发部"], ["研发部"]))
        self.assertIn("研发中心", self.asked[0])
        self.assertNotIn("空组", self.asked[0])

    def test_改名和单独改的收件人都跟着(self):
        x = self.rule(only=[self.SPLIT])
        autorules.set_route(x["id"], "清单 › 客服部", ["赵小明"], [])
        n = autorules.edit(x["id"], only=[dict(self.SPLIT, when="讲问题清单的")])["id"]
        x = next(r for r in self.cfg["auto_rules"] if r["id"] == n)
        self.assertEqual(x["route"]["清单 › 客服部"]["to"], ["zhao@x.com"])
        autorules.follow(self.cfg, {"客服部": "服务部"})
        x = self.cfg["auto_rules"][0]
        self.assertEqual((x["cases"]["清单"]["groups"], list(x["route"])), (["研发部", "服务部"], ["清单 › 服务部"]))

    def prep(self, mode="split", named=()):
        it = lambda g, e, n: {"group": g, "to": [e], "cc": [], "subject": g, "body": "", "skip": "", "selected": True, "files": [{"name": g + ".xlsx", "rows": n}]}
        return {"recommend": mode, "named": list(named), "deadline": "", "whole": {"subject": "转发", "body": "", "files": []},
                "items": [it("研发部", "li@x.com", 3), it("客服部", "wang@x.com", 2), it("空组", "hong@x.com", 5)]}

    def test_只写给选中的分组_没拆开的不群发(self):
        got = [(i["group"], i["to"]) for i in forward.pick(self.prep(), ["研发部", "客服部"], ["wang@x.com", "li@x.com"])]
        self.assertEqual(got, [("研发部", ["li@x.com"])])                      # 客服部的人就是发件人；研发部的人收过总表，但没收过自己那份
        self.assertEqual(forward.beyond(self.prep(), ["研发部", "客服部"]), ["空组"])
        self.assertEqual(forward.pick(self.prep("whole"), ["研发部", "客服部"]), [])
        self.assertEqual([i["group"] for i in forward.pick(self.prep("whole", ["客服部"]), ["研发部", "客服部"])], ["客服部"])
        self.assertEqual(len(forward.pick(self.prep("whole"))), 3)                  # 平时的转发不受影响

    def test_写草稿时把选中的分组带过去(self):
        x, seen = self.rule(only=[self.SPLIT]), {}
        self.st["messages"]["a"] = msg("a", "清单")
        with mock.patch.object(forward, "prepare", lambda i, **k: self.prep()), mock.patch.object(mail, "get_recipients", lambda i: ([], [])), \
                mock.patch.object(engine, "make_forward_drafts", lambda i, route=None, tpl="", only=None, skip=(): seen.update(only=only, skip=list(skip)) or {"drafts": [{"group": "研发部", "draft_id": 1}], "left": ["空组"]}):
            d = topics.drafts("a", x, ["清单"])
        self.assertEqual(seen, {"only": ["研发部", "客服部"], "skip": ["su@test.cn"]})
        self.assertIn("空组", d["note"])

    def test_试一下_列出每封给谁_没认出的例子也列_不写草稿(self):
        library.add([{"id": "old", "time": NOW, "subject": "以前的清单", "sender": "su@test.cn", "sender_name": "苏晴", "recipients": ["我"], "category": "fyi", "summary": "", "body": "清单在附件"}])
        self.st["messages"].update(a=msg("a", "清单"), b=msg("b", "午饭"))
        self.said = {"hits": [{"i": 1, "rule": "R0", "cases": ["清单"], "why": "清单"}]}
        rule = autorules.topic_rule(only=[self.SPLIT], strict=False)
        with mock.patch.object(forward, "prepare", lambda i, **k: self.prep()), mock.patch.object(mail, "get_recipients", lambda i: ([], [])), \
                mock.patch.object(forward, "create", lambda *a: self.fail("试一下写了草稿")), mock.patch.object(engine, "save_config", lambda c: self.fail("改了设置")):
            r = topics.try_out(rule, ids=["old"])
        self.assertEqual([(m["id"], m["example"], m["hit"]) for m in r["mails"]], [("old", True, False), ("a", False, True)])
        self.assertEqual([(g["name"], g["to"]) for g in r["mails"][1]["go"]], [("研发部", ["李一"]), ("客服部", ["王二"])])

    def test_页面_选人名单姓名不折行_只亮一行(self):
        d = os.path.join(os.path.dirname(web.__file__), "static")
        css = open(os.path.join(d, "app.css"), encoding="utf-8").read()
        js = open(os.path.join(d, "app.js"), encoding="utf-8").read()
        self.assertNotIn(".rcp .dd .op:hover", css)                      # 鼠标一行、键盘一行会同时亮
        self.assertIn("onmousemove", js[js.index("function drawRcp"):js.index("function rcpDone")])
        self.assertRegex(css, r"\.rcp \.dd \.opt b,[^{]*\{[^}]*white-space:nowrap")

    def test_页面_修改在详情里_切走就收起(self):
        js = open(os.path.join(os.path.dirname(web.__file__), "static", "app.js"), encoding="utf-8").read()
        sel = js[js.index("function ruSel(id)"):js.index("function ruDetail()")]
        self.assertIn("RN.edit!==id", sel)
        self.assertIn('id="ruEd"', js[js.index("function ruDetail()"):js.index("let RU_KW")])


class 一句话(底子):
    def test_认不出的人不让整条失败_给出可能是谁(self):
        self.said = {"by": "cases", "cases": [{"name": "报价", "when": "讲报价", "to": ["小明", "李一", "查无此人"], "cc": ["编的@evil.cn"]}, {"name": "研发中心"}], "say": "好"}
        r = autorules.ai_draft("讲报价的给小明、李一、查无此人，讲研发的给研发")
        self.assertEqual((r["action"], [x["name"] for x in r["only"]], r["only"][0]["to"], r["only"][0]["cc"]), ("to_group", ["报价", "研发部"], ["li@x.com"], []))
        self.assertEqual({m["name"]: [c["email"] for c in m["cands"]] for m in r["missing"]}, {"小明": ["zhao@x.com"], "查无此人": [], "编的@evil.cn": []})

    def test_写很长也不截断太早_也能只挑例子不说话(self):
        self.said = {"by": "cases", "cases": []}
        autorules.ai_draft("一" * 800 + "最后一句")
        self.assertIn("最后一句", self.asked[-1])
        with self.assertRaises(ValueError):
            autorules.ai_draft("  ")
        self.st["messages"]["m"] = msg("m", "合同", "合同内容在此", actions=[{"type": "forward", "to": ["zhao@x.com"], "draft_id": "1", "state": "sent"}])
        ways._cache["at"] = 0
        with mock.patch.object(mail, "read_body", lambda *a: "合同内容在此", create=True):
            autorules.ai_draft("", ["m"])
        self.assertIn("合同内容在此", self.asked[-1])
        self.assertIn("转发给 赵小明", self.asked[-1])

    def test_认人(self):
        f = lambda v: autorules.find_people(v)
        self.assertEqual(f("李一（经理）")[0], ["li@x.com"])
        self.assertEqual(f("李一 <LI@x.com>")[0], ["li@x.com"])
        self.assertEqual({x["email"] for x in f("赵总")[1]}, {"zhao@x.com", "hong@x.com"})   # 有两位：不猜，让你选
        self.assertEqual(f("")[0], [])


class 以前的做法(底子):
    def setUp(self):
        super().setUp()
        self.st["messages"]["m1"] = msg("m1", "周报 第3期", actions=[{"type": "relay", "groups": ["研发部"], "to": ["li@x.com"]}, {"type": "relay", "groups": ["客服部"], "to": ["wang@x.com"]}])
        old = (dt.datetime.now() - dt.timedelta(days=60)).isoformat(timespec="seconds")
        later = (dt.datetime.now() - dt.timedelta(days=59)).isoformat(timespec="seconds")
        base = {"priority": 3, "body": "报价内容", "source": "scan"}
        library.add([dict(base, id="o1", time=old, subject="新品报价单", sender="su@test.cn", sender_name="苏晴", category="todo"),
                     dict(base, id="s1", time=later, subject="转发：新品报价单", sender="me@x.com", sender_name="我", category="sent", recipients=["赵小明"]),
                     dict(base, id="o2", time=old, subject="没处理的报价", sender="su@test.cn", sender_name="苏晴", category="fyi")])
        ways._cache["at"] = 0

    def test_把收到的和后来的处理对上(self):
        h = {x["id"]: x["did"] for x in ways.handled()}
        self.assertEqual(h["o1"], ["转发给 赵小明"])
        self.assertIn("拆分给 2 份：研发部 → 李一；客服部 → 王二", h["m1"][0])

    def test_能搜内容_发件人_当时发给了谁(self):
        self.assertEqual([x["id"] for x in ways.search("报价")], ["o1", "o2"])               # 处理过的在前
        self.assertEqual([x["id"] for x in ways.search("赵小明")], ["o1"])
        self.assertIn("o1", [x["id"] for x in ways.search("苏晴")])
        self.assertEqual({x["id"] for x in ways.search("")}, {"m1", "o1"})

    def test_例子跟着规则存下来_判断新邮件时给AI看(self):
        self.rule(only=[{"name": "报价", "when": "讲报价", "to": ["赵小明"]}], learn_ids=["o1", "没有的"])
        self.said = {"hits": []}
        topics.match(self.cfg, [msg("a", "x")])
        self.assertIn("以前的例子：苏晴《新品报价单》", self.asked[0])


class 附件(底子):
    def ask(self, text, replies, names=("名单.csv", "logo.png"), auto=True):
        d = os.path.join(self.tmp.name, "attachments", "7", "原件")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "名单.csv"), "w", encoding="utf-8-sig") as f:
            f.write("姓名,目标\n甲,120\n乙,80\n")
        self.said = list(replies)
        return writer.ask({}, "系统", "资料", "好", [{"role": "user", "content": text}], files=attach.MailFiles("7", list(names)[:1], auto))

    def test_问到附件就直接读内容(self):
        self.assertEqual(self.ask("附件的内容也总结一下", [{"answer": "两个人"}])["answer"], "两个人")
        self.assertIn("甲 | 120", self.asked[0][1]["content"])

    def test_没提附件_AI说要看才读(self):
        r = self.ask("这封说了啥", [{"need_files": ["名单.csv"], "answer": "看不到"}, {"answer": "合计两百"}])
        self.assertEqual((r["answer"], len(self.asked)), ("合计两百", 2))
        self.assertNotIn("甲", self.asked[0][1]["content"])
        self.assertIn("甲 | 120", self.asked[1][1]["content"])

    def test_只是说带上附件的不去读(self):
        for t in ("转发给李一，带上附件", "不带附件", "附上原附件发给他"):
            self.assertFalse(attach.MailFiles("7", ["名单.csv"]).asked(t), t)
        for t in ("附件讲了什么", "名单里有几个人", "表格合计多少"):
            self.assertTrue(attach.MailFiles("7", ["名单.csv"]).asked(t), t)

    def test_读不出来写明原因(self):
        with mock.patch.object(mail, "save_attachments", lambda *a: [], create=True):
            self.assertIn("读不出来：没能从邮箱里取出", attach.MailFiles("8", ["坏.xlsx"]).read())


class 代码(unittest.TestCase):
    def test_没有调用不存在的函数(self):
        """「模块.名字」里的名字必须真有：Excel 上传给助理曾经因为写错模块，一直读不出来。"""
        import ast
        import importlib
        d, bad = os.path.dirname(web.__file__), []
        mods = {f[:-3] for f in os.listdir(d) if f.endswith(".py") and f != "__init__.py"}
        lazy = {"mail"}                                           # 按邮箱类型转发到各自的实现，名字是运行时才有的
        for f in sorted(mods):
            with open(os.path.join(d, f + ".py"), encoding="utf-8") as h:
                tree = ast.parse(h.read())
            names = {(a.asname or a.name): a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 1 and not n.module for a in n.names if a.name in mods - lazy}
            local = {a.arg for n in ast.walk(tree) if isinstance(n, ast.arguments) for a in n.args + n.kwonlyargs} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in names and n.value.id not in local:
                    try:
                        m = importlib.import_module("mailbot." + names[n.value.id])
                    except ImportError:                           # 只有另一个系统上才有的
                        continue
                    if not hasattr(m, n.attr):
                        bad.append(f"{f}.py:{n.lineno} {n.value.id}.{n.attr}")
        self.assertEqual(bad, [])


class 界面(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(os.path.dirname(web.__file__), "static", "app.js"), encoding="utf-8") as f:
            self.js = f.read()

    def test_选字拖到框外不会把弹窗关掉(self):
        self.assertEqual(re.findall(r"if\((?:e|event)\.target===(?:m|this|d)\b(?!&&MASK)", self.js), [])       # 点空白关闭一律走 maskHit

    def test_写的内容随手存_保存成功才清(self):
        self.assertIn('oninput="RN.text=this.value;rnKeep();', self.js)
        save = self.js[self.js.index("async function rnSave"):self.js.index("/* ---------- 消息：替你做了什么")]
        self.assertLess(save.index("if(!r.ok)"), save.index("rnDrop()"))


class 自己发出的(底子):
    def setUp(self):
        super().setUp()
        to = [f"p{i}@x.com" for i in range(20)]
        mk = lambda i, s, body, es, d: library.sent_card({"id": i, "time": (dt.datetime.now() - dt.timedelta(days=d)).isoformat(timespec="seconds"), "subject": s, "to": es, "cc": [], "body": body, "attachments": []}, self.cfg)
        library.add([mk("s1", "智能化转型进展通报", "本期重点：搭建平台", to, 3), mk("s2", "转发：平台周报", "请看", ["li@x.com"], 1)])
        self.st["messages"]["r1"] = msg("r1", "平台周报", time=(dt.datetime.now() - dt.timedelta(days=2)).isoformat(timespec="seconds"))
        ways._cache["at"] = 0

    def test_能搜到_能只看发出的_群发收件人不截断(self):
        ids = lambda q, w="": [x["id"] for x in ways.search(q, who=w)]
        self.assertEqual(ids("转型"), ["s1"])
        self.assertEqual(ids("搭建平台", "mine"), ["s1"])                      # 正文里的字
        self.assertEqual(ids("p19", "mine"), ["s1"])                          # 第 20 个收件人
        self.assertEqual(ids("平台周报"), ["r1"])                              # 转发已经写在原邮件那行，不重复列
        self.assertEqual(ids("平台周报", "mine"), ["s2"])
        self.assertNotIn("s1", ids("", "in"))

    def test_能拿来学_收件人以邮箱里的为准(self):
        with mock.patch.object(mail, "get_recipients", lambda i: (["li@x.com", "out@y.com"], [])), mock.patch.object(mail, "read_body", lambda *a: "本期重点"):
            self.assertEqual(ways.full("s1")["to"], ["li@x.com", "out@y.com"])
            self.said = {"by": "cases", "cases": [{"name": "转型进展", "when": "讲转型进展", "do": "forward", "to": ["li@x.com", "out@y.com", "bian@z.com"]}]}
            r = autorules.ai_draft("", ["s1"])
        self.assertIn("他自己发出的", self.asked[-1])
        self.assertEqual(r["only"][0]["to"], ["li@x.com", "out@y.com"])       # 他真的发过的外部邮箱算数，AI 编的不算
        x = self.rule(only=[{"name": "转型进展", "when": "讲转型", "to": ["li@x.com"]}], learn_ids=["s1"])
        self.assertTrue(x["learn"][0]["mine"])

    def test_回复不会把自己发出的当成收到的(self):
        self.assertFalse([x for x in ways.handled() if x.get("mine")])


class 已发送不用每次重读(底子):
    def setUp(self):
        super().setUp()
        self.cfg["sent_folder_id"] = 1
        web._BOX_CACHE.clear()
        self.box, self.n = [self.one(1), self.one(2)], []
        def full(f, days, *a, **k):
            self.n.append("全部")
            yield list(self.box)
        def new(f, known, days, *a, **k):
            self.n.append("新的")
            yield [m for m in self.box if m["id"] not in known]
        for n, f in (("iter_folder", full), ("iter_new", new)):
            p = mock.patch.object(mail, n, f)
            p.start()
            self.ps.append(p)

    def tearDown(self):
        super().tearDown()
        web._BOX_CACHE.clear()

    def one(self, i):
        return {"id": str(i), "time": (dt.datetime.now() - dt.timedelta(hours=9 - i)).isoformat(timespec="seconds"), "subject": f"第{i}封", "to": ["li@x.com"], "cc": [], "attachments": []}

    def test_先给上次的_再只补新的(self):
        self.assertIsNone(web.api_box("sent", saved=True)["result"])
        web.api_box("sent")
        self.box.append(self.one(3))
        self.assertEqual(len(web.api_box("sent")["result"]), 2)                # 一分钟内不再去问邮箱
        next(iter(web._BOX_CACHE.values()))["at"] = 0
        self.assertEqual([m["id"] for m in web.api_box("sent")["result"]], ["3", "2", "1"])
        self.assertEqual(self.n, ["全部", "新的"])
        web._BOX_CACHE.clear()                                                 # 重启以后：马上有上次的，后面再核对
        self.assertEqual(len(web.api_box("sent", saved=True)["result"]), 3)
        self.assertEqual(self.n, ["全部", "新的"])
        self.box.pop(0)
        self.assertEqual([m["id"] for m in web.api_box("sent")["result"]], ["3", "2"])     # 在邮箱里删掉的跟着没了
        self.assertEqual(os.stat(web._box_file()).st_mode & 0o777, 0o600) if os.name != "nt" else None

    def test_换了邮箱_不显示上一个的(self):
        web.api_box("sent")
        web._BOX_CACHE.clear()
        self.cfg["account"] = "other@x.com"
        self.assertIsNone(web.api_box("sent", saved=True)["result"])
        self.assertIn("boxlist.json", engine.SWAP)


class 界面位置(unittest.TestCase):
    def setUp(self):
        d = os.path.join(os.path.dirname(mail.__file__), "static")
        self.js, self.css = (open(os.path.join(d, n), encoding="utf-8").read() for n in ("app.js", "app.css"))

    def test_自动化详情不套滚动框_编辑在标题下面(self):
        rule = re.search(r"^\.audtl\{([^}]*)\}", self.css, re.M)[1]
        self.assertNotRegex(rule, "max-height|overflow")
        self.assertNotIn("修改这条", self.js)
        f = self.js[self.js.index("function ruDetail()"):self.js.index("let RU_KW")]
        self.assertLess(f.index('class="auedit"'), f.index("ruFlow(x,h,pend)"))

    def test_附件跟着那句话(self):
        f = self.js[self.js.index("function drawNewMail()"):self.js.index("function nmEachHtml()")]
        self.assertIn("bubFiles(h)", f)
        self.assertIn("const fs=nmNew()", f)


class 断线后补判断(底子):
    def test_AI恢复后照着做_处理过的不再动(self):
        self.rule()
        self.cfg.setdefault("ai", {})["enabled"] = True
        self.st["messages"] = {"a": msg("a", "排期", topic_miss=True, category="fyi", todo_id=None), "b": msg("b", "别的", topic_miss=True, category="fyi", todo_id=None, manual_done=NOW), "c": msg("c", "刚到", topic_miss=True, category="fyi", todo_id=None)}
        res = {"category": "fyi", "priority": 3, "summary": "", "reason": "", "engine": "ai", "evidence": [], "forward": None, "todo": None, "tag": ""}
        go, new = [], []
        with mock.patch.object(engine, "analyze", lambda m, c: cp(res)), mock.patch.object(mail, "read_body", lambda *a: "研发的排期"):
            self.said = RuntimeError("断线")
            cut = (dt.datetime.now() - dt.timedelta(days=2)).isoformat()
            engine._retry_topics(self.cfg, new, go, [], cut, {"c"})
            self.assertTrue(self.st["messages"]["a"]["topic_miss"])              # 还是没回应：留着下次再问
            self.assertNotIn("topic_miss", self.st["messages"]["b"])
            self.said = {"hits": [{"i": 0, "rule": "R0", "cases": ["研发部"], "why": "排期"}]}
            engine._retry_topics(self.cfg, new, go, [], cut, {"c"})
        self.assertEqual([(i, r["hit"]) for i, r, _ in go], [("a", ["研发部"])])
        self.assertEqual((self.st["messages"]["a"]["category"], len(new)), ("forward", 1))
        self.assertNotIn("topic_miss", self.st["messages"]["a"])
        self.assertTrue(self.st["messages"]["c"]["topic_miss"])


class 特殊要求(底子):
    """选项装不下的例外写成大白话，AI 说改哪里，改不改得成由程序把关。"""
    def setUp(self):
        super().setUp()
        self.cfg["groups"][0]["cc"] = ["zhao@x.com"]
        L = lambda n, e, **k: dict({"name": n, "to": [e], "cc": [], "subject": f"清单（{n}）", "body": "你好：\n请查收。", "files": [n + ".xlsx"], "own": True}, **k)
        self.two = [L("研发部", "li@x.com", leaders=["zhao@x.com"]), L("客服部", "wang@x.com")]
        self.one = [{"name": "报销", "to": ["li@x.com"], "cc": [], "subject": "转发：报销", "body": "你好：\n{原文}", "files": ["单据.pdf", "说明.docx"]}]

    def go(self, ask, said, letters=None, m=None):
        self.said = said
        return asks.adjust(self.cfg, m or msg("a", "报销"), ask, cp(letters or self.two))

    def test_加人只认要求里点过名的和设好的领导(self):
        ls, r = self.go("研发部抄送领导，客服部抄送赵小明", {"edits": [{"name": "研发部", "cc_add": ["赵小明"]}, {"name": "客服部", "cc_add": ["赵小明", "赵小红", "evil@bad.cn"], "to_add": ["李一"]}]})
        self.assertEqual([x["cc"] for x in ls], [["zhao@x.com"], ["zhao@x.com"]])
        self.assertEqual([x["to"] for x in ls], [["li@x.com"], ["wang@x.com"]])           # 要求里没提的人，AI 说加也不加
        self.assertIn("认不准", r["undone"])
        self.assertIn("研发部、客服部多抄送赵小明", r["did"])

    def test_附件只能减_不能加_去掉人不能去空(self):
        ls, r = self.go("不带单据", {"edits": [{"name": "报销", "files_off": ["单据.pdf", "没有的.pdf"], "remove": ["李一"]}]}, self.one)
        self.assertEqual((ls[0]["files"], ls[0]["to"]), (["说明.docx"], ["li@x.com"]))
        self.assertIn("没有收件人", r["undone"])
        self.assertEqual(r["did"], ["没带《单据.pdf》"])

    def test_拆开的正文不能提别的分组(self):
        ls, r = self.go("写上各有几条", {"edits": [{"name": "研发部", "body": "你好：你有 3 条，客服部有 2 条"}, {"name": "客服部", "body": "你好：你有 2 条"}]})
        self.assertEqual([x["body"] for x in ls], ["你好：\n请查收。", "你好：你有 2 条"])
        self.assertIn("会提到客服部", r["undone"])

    def test_先不写_只认明确的_其中一份不发不影响别的(self):
        self.assertEqual(self.go("超过 10 万先别写", {"hold": "8 万没超过，正常转"}, self.one)[0], self.one)     # 说了一句话不等于要扣下
        ls, r = self.go("超过 10 万先别写", {"hold": True, "why": "金额 25 万"}, self.one)
        self.assertEqual((ls, r["hold"]), ([], "金额 25 万"))
        ls, r = self.go("客服部的先不发", {"hold": True, "why": "客服部那份先不发"})
        self.assertEqual(([x["name"] for x in ls], r["hold"], r["did"]), (["研发部"], "", ["客服部没有写"]))
        self.assertEqual(self.go("客服部有超期的，整封都先别写", {"hold": True, "why": "客服部有超期的"})[0], [])

    def test_AI没开或没回应_草稿照写并说清楚(self):
        for bad in (llm.LLMError("超时") if hasattr(llm, "LLMError") else RuntimeError("超时"), {}, None):
            ls, r = self.go("客气一点", bad)
            self.assertEqual(ls, self.two)
        self.assertIn("没有照着做", self.go("客气一点", RuntimeError("超时"))[1]["undone"])
        self.ready = False
        self.assertIn("没开 AI", self.go("客气一点", {})[1]["undone"])
        self.assertEqual(asks.adjust(self.cfg, msg("a", "x"), "", self.two)[1]["undone"], "")      # 没写要求：不问 AI，也不提醒

    def test_判断时知道是什么时候收到的(self):
        self.go("周末收到的先别写", {}, m=msg("a", "x", time="2026-12-26T21:30:00"))
        self.assertIn("2026-12-26 21:30 周六", self.asked[-1])

    def test_写草稿时_照要求调整_标重点_给发件人回复(self):
        r = self.rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"], "ask": "抄送赵小明，标重点", "also": ["reply"]}])
        self.st["messages"]["a"] = msg("a", "报销", "8 万", todo_id="t")
        self.st["todos"]["t"] = {"id": "t", "title": "报销"}
        whole, made, back = {"recommend": "whole", "named": [], "deadline": "", "whole": {"subject": "转发：报销", "body": "", "files": []}, "items": []}, [], []
        create = lambda i, items: made.extend(items) or {"drafts": [{"group": x["name"], "draft_id": 1, "to": x["to"]} for x in items], "skipped": [], "warnings": []}
        self.said = {"star": True, "edits": [{"name": "报销", "cc_add": ["赵小明"]}]}
        with mock.patch.object(forward, "prepare", lambda i, **k: cp(whole)), mock.patch.object(forward, "create", create), mock.patch.object(mail, "get_recipients", lambda i: ([], [])), \
                mock.patch.object(compose, "turn", lambda i, h, d: {"draft": dict(d, body="收到，在办了", to=["evil@bad.cn"], cc=["evil@bad.cn"])}), mock.patch.object(compose, "save", lambda i, d: back.append(d) or {"draft_id": 2}):
            d = topics.drafts("a", r, ["报销"])
            self.assertEqual((made[0]["to"], made[0]["cc"], self.st["todos"]["t"]["star"]), (["li@x.com"], ["zhao@x.com"], True))
            self.assertEqual((back[0]["to"], back[0]["cc"], len(d["drafts"])), (["su@test.cn"], [], 2))       # 回复只发给发件人
            made.clear(), back.clear()
            self.said = {"hold": True, "why": "要先看"}
            d = topics.drafts("a", r, ["报销"])
            self.assertEqual((made, back, d["drafts"], d["hold"]), ([], [], [], True))

    def test_转发的要求不会写进给发件人的回复(self):
        f = asks.about_reply
        self.assertEqual(f("都抄送周总；正文请大家三天内回复；另外回复苏晴说已经分下去了"), ["另外回复苏晴说已经分下去了"])
        self.assertEqual(f("抄送赵敏，回客户说两天内给答复，语气客气点"), ["回客户说两天内给答复，语气客气点"])
        self.assertEqual(f("不带附件；超过 10 万先别写"), [])
        case = lambda **k: {"x": dict({"do": "forward", "also": ["reply"], "ask": "都抄送周总；回复说收到了"}, **k)}
        self.assertEqual(topics._replies(case(), ["x"]), (True, "回复说收到了"))
        self.assertEqual(topics._replies(case(do="reply", also=[]), ["x"]), (True, "都抄送周总；回复说收到了"))       # 只写回复的，整段都是讲回复的
        self.assertEqual(topics._replies(case(also=[]), ["x"]), (False, ""))
        self.assertEqual(topics._replies(case(off=True), ["x"]), (False, ""))

    def test_规则存得住_到时照着做(self):
        r = self.rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"], "ask": " 超过 10 万\n先别写 ", "also": ["star", "reply", "瞎写的"]}, {"name": "通知", "when": "讲通知的", "do": "fyi", "ask": "没用的", "also": ["star"]}])
        self.assertEqual((r["cases"]["报销"]["ask"], r["cases"]["报销"]["also"]), ("超过 10 万 先别写", ["star", "reply"]))
        self.assertFalse(r["cases"]["通知"].get("ask") or r["cases"]["通知"].get("also"))              # 不写邮件的情况用不上
        self.assertTrue(topics.writes(self.cfg, r, ["报销"]))
        self.assertFalse(topics.writes(self.cfg, r, ["通知"]))

    def test_试一下_写了什么看得到_先不写的说明原因(self):
        self.st["messages"]["a"] = msg("a", "报销", "金额 25 万")
        rule = autorules.topic_rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"], "ask": "超过 10 万先别写"}], strict=False)
        hit = {"hits": [{"i": 0, "rule": "R0", "cases": ["报销"]}]}
        whole = {"recommend": "whole", "named": [], "deadline": "", "whole": {"subject": "转发：报销", "body": "", "files": []}, "items": []}
        with mock.patch.object(forward, "prepare", lambda i, **k: cp(whole)), mock.patch.object(mail, "get_recipients", lambda i: ([], [])), mock.patch.object(forward, "create", lambda *a: self.fail("试一下写了草稿")):
            self.said = [hit, {"hold": False, "edits": []}]
            m = topics.try_out(rule)["mails"][0]
            self.assertEqual((m["go"][0]["to"], m["hold"]), (["李一"], False))
            self.assertIn("金额 25 万", m["go"][0]["body"])                                    # 看到的是真的正文，不是 {原文}
            self.said = [hit, {"hold": True, "why": "金额 25 万"}]
            m = topics.try_out(rule)["mails"][0]
            self.assertEqual((m["go"], m["hold"]), ([], True))
            self.assertIn("金额 25 万", m["note"])


class 说话改规则(底子):
    """AI 听错时按原话核对：说了不发的一定去掉，没提到的不能自己加，没说限定发件人就不限定。"""
    BASE = {"by": "cases", "cases": [{"name": "清单", "when": "讲清单的", "do": "split", "groups": ["研发部", "客服部"]}]}

    def setUp(self):
        super().setUp()
        self.cfg["groups"][2]["contacts"] = [{"name": "赵小红", "email": "hong@x.com"}]
        self.st["messages"]["z"] = msg("z", "清单")

    def go(self, text, groups, base=None, **kw):
        self.said = {"by": "cases", "say": "拆给研发部、客服部、空组", "cases": [dict({"name": "清单", "when": "讲清单的", "do": "split", "groups": groups}, **kw)]}
        return autorules.ai_draft(text, base=base)

    def test_说了不发的分组一定去掉(self):
        self.assertEqual(self.go("客服部不用发了", ["研发部", "客服部"], self.BASE)["only"][0]["groups"], ["研发部"])
        self.assertEqual(self.go("除了空组都拆分发出去", ["研发部", "客服部", "空组"])["only"][0]["groups"], ["研发部", "客服部"])
        for t in ("研发部没有数据的不用发", "客服部不用抄送赵小明", "给客服部，不用拆", "不要客服部的附件"):
            self.assertEqual(autorules.said_groups(t, {"研发部": "研发部", "客服部": "客服部"})[1], set(), t)

    def test_没提到的分组不会自己冒出来_理解也不乱说(self):
        r = self.go("语气客气一点", [], self.BASE)
        self.assertEqual((r["only"][0]["groups"], r["say"]), (["研发部", "客服部"], ""))
        self.assertEqual(self.go("再加上空组", ["研发部", "客服部", "空组"], self.BASE)["only"][0]["groups"], [])      # 三个全选就是不限
        self.assertEqual(self.go("所有分组都发", [], self.BASE)["only"][0]["groups"], [])

    def test_去掉的分组不在要求里再写一遍(self):
        c = self.go("清单拆分，研发部抄送赵小明，客服部的先不发", ["研发部", "客服部"], ask="研发部抄送赵小明；客服部那份先不发")["only"][0]
        self.assertEqual((c["groups"], c["ask"]), (["研发部"], "研发部抄送赵小明"))

    def test_改的时候没提到的都不变(self):
        base = {"by": "cases", "cases": [dict(self.BASE["cases"][0], ask="没有数据的不发", also=["star"])]}
        c = self.go("语气客气一点", [], base, do="each", ask="语气客气一点")["only"][0]                       # AI 换了做法、漏了旧要求和标重点
        self.assertEqual((c["do"], c["ask"], c["also"], c["groups"]), ("split", "没有数据的不发；语气客气一点", ["star"], ["研发部", "客服部"]))
        c = self.go("不拆了，整封转", [], base, do="each", ask="没有数据的不发")["only"][0]
        self.assertEqual((c["do"], c["ask"]), ("each", "没有数据的不发"))
        self.assertEqual(self.go("没有数据的也要发", [], base)["only"][0]["ask"], "")                          # 说的就是这一条：听他的
        self.assertEqual(self.go("不用标重点了", [], base)["only"][0]["also"], [])
        r = self.go("客服部不用发了，也给空组发", ["研发部", "客服部"], base)                                    # AI 漏了要加的、留着要去的
        self.assertEqual(set(r["only"][0]["groups"]), {"研发部", "空组"})
        self.assertEqual(r["say"], "")

    def test_说了的事不能只写在复述里(self):
        self.said = {"by": "cases", "cases": [{"name": "合同", "when": "讲合同的", "do": "reply", "ask": "说收到了；同时把邮件转给李一"}]}
        c = autorules.ai_draft("收到合同就回复对方说收到了，同时转给李一")["only"][0]                          # 又回复又转发
        self.assertEqual((c["do"], c["to"], c["also"]), ("forward", ["li@x.com"], ["reply"]))
        c = self.go("清单拆分，都抄送赵小明", ["研发部"], cc=["赵小明"])["only"][0]                             # 按分组发的，固定抄送写进特殊要求
        self.assertIn("多抄送赵小明", c["ask"])
        self.assertIn("赵小明", self.go("清单拆分，都抄送赵小明", ["研发部"])["unsure"])                         # AI 漏了：说清楚
        r = self.go("清单不用管，讲停机的标重点", [], do="fyi", ask="讲停机的标重点")
        self.assertIn("单独加一种情况", r["unsure"])

    def test_没说谁发来的就不限定发件人(self):
        self.assertEqual(self.go("清单拆分给对应的人", ["研发部"], **{"from": "su@test.cn"})["only"][0]["from"], "")
        self.assertEqual(self.go("苏晴发来的清单拆分给对应的人", ["研发部"], **{"from": "su@test.cn"})["only"][0]["from"], "su@test.cn")
        self.assertEqual(self.go("不管谁发来的清单都拆分", ["研发部"], **{"from": "su@test.cn"})["only"][0]["from"], "")

    def test_只说姓也能给出可能是谁(self):
        self.assertEqual({c["name"] for c in autorules.find_people("小赵", self.cfg)[1]}, {"赵小明", "赵小红"})


class 默认写法(底子):
    """页面上看到的默认写法，就是真正发出去的写法。"""
    def test_编辑里改了写法真的存下来(self):
        x = self.rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"]}])
        n = autorules.edit(x["id"], tpl="{称呼}：\n{原文}\n辛苦了")["id"]
        self.assertIn("辛苦了", next(r for r in self.cfg["auto_rules"] if r["id"] == n)["tpl"])
        n = autorules.edit(n, only=[{"name": "报销", "when": "讲报销", "do": "forward", "to": ["李一"]}])["id"]         # 改别的，写法还在
        self.assertIn("辛苦了", next(r for r in self.cfg["auto_rules"] if r["id"] == n)["tpl"])

    def test_页面拿得到三种默认写法_空的行不留(self):
        w = autorules.view()["write"]
        self.assertEqual((w["split"], w["quote"], w["relay"]), (forward.SPLIT_TPL, forward.QUOTE_TPL, autorules.RELAY))
        self.assertEqual(autorules.fill("{称呼}，你好：\n{要求}\n请在{截止时间}前回复\n谢谢", {"称呼": "李一"}), "李一，你好：\n谢谢")
        self.assertEqual(autorules.fill("请在{截止时间}前回复", {"截止时间": "12月5日前"}), "请在12月5日前回复")

    def test_AI改写法_不认识的空格不要_少了原文要说(self):
        self.said = {"tpl": "{称呼}：\n{金额}请核对\n请尽快看。", "say": "短一点"}
        r = autorules.write_tpl("短一点", autorules.RELAY, "relay")
        self.assertNotIn("金额", r["tpl"])
        self.assertEqual(r["lost"], ["原文"])
        self.ready = False
        with self.assertRaisesRegex(ValueError, "开启 AI"):
            autorules.write_tpl("短一点", autorules.RELAY, "relay")


class 学到了什么(底子):
    def test_数得出来的规律(self):
        a = lambda to, cc=(), t="forward": [{"type": t, "to": [to], "cc": list(cc), "state": "sent", "groups": ["研发部"]}]
        self.st["messages"].update(p=msg("p", "第3周报销汇总", actions=a("li@x.com", ["zhao@x.com"])), q=msg("q", "第4周报销汇总", actions=a("li@x.com")))
        t = "\n".join(ways.facts(ways.pick(["p", "q"])))
        for w in ("报销汇总", "苏晴", "李一", "赵小明"):
            self.assertIn(w, t)
        self.assertIn("「报销汇总」", t)
        self.assertIn("每封都转发", t)
        self.assertEqual(ways.facts([]), [])
        ways._cache["at"] = 0
        self.st["messages"].update(p=msg("p", "报销汇总", actions=a("li@x.com", ["zhao@x.com"], "relay")))      # 拆开发的，抄送给谁也要看得到
        t = "\n".join(ways.facts(ways.pick(["p"])))
        self.assertTrue("拆开分别发" in t and "赵小明" in t and "李一" in t, t)

    def test_规律跟着规则存下来(self):
        self.st["messages"]["p"] = msg("p", "报销")
        x = self.rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"]}], learn_ids=["p"], found=["每周一封", "x" * 300, "", "3", "4", "5", "6"])
        self.assertTrue(x["found"][0] == "每周一封" and len(x["found"]) <= 5 and max(map(len, x["found"])) <= 100)
        self.assertEqual(autorules.view()["items"][0]["found"], ways.shown(x["found"]))


class 撤销(底子):
    def test_删掉能找回_收件人改了能退回(self):
        x = self.rule(only=[{"name": "报销", "when": "讲报销的", "do": "forward", "to": ["李一"]}])
        u = autorules.update(x["id"], delete=True)["undo"]
        self.assertEqual(self.cfg["auto_rules"], [])
        autorules.restore(u)
        self.assertEqual(self.cfg["auto_rules"][0]["cases"], x["cases"])
        with self.assertRaises(ValueError):
            autorules.restore("没有的")


class 联系人变了自动化跟着变(底子):
    def test_分组改名_设置和自动化都跟着(self):
        self.cfg["groups"][0]["extra"] = 1
        for g, c in (("研发部", 0), ("客服部", 1)):
            self.cfg["directory"][c].update(groups=[g], relay="to", id=f"i{c}")
        self.rule(only=[{"name": "研发部", "when": "讲排期"}])
        people = cp(self.cfg["directory"])
        people[0]["groups"] = ["产研中心"]
        web._p_directory({"contacts": people, "groups": [{"name": "产研中心", "was": "研发部", "aliases": []}, {"name": "客服部", "was": "客服部", "aliases": []}]})
        r = self.cfg["auto_rules"][0]
        self.assertEqual((r["only"], list(r["cases"])), (["产研中心"], ["产研中心"]))
        self.assertIn("产研中心", r["example"])
        self.assertEqual(self.cfg["groups"][0]["extra"], 1)
        self.assertEqual(topics.targets(self.cfg, r)["产研中心"]["to"], ["li@x.com"])

    def test_换了邮箱_收件人跟着换_自动发送先停(self):
        self.cfg["directory"][0]["id"] = "i0"
        i = autorules.add("forward_to", sender="su@test.cn", keyword="平台周报", to=["li@x.com"])["id"]
        r = next(x for x in self.cfg["auto_rules"] if x["id"] == i)
        r["send"] = "已打开"
        people = cp(self.cfg["directory"])
        people[0]["email"] = "li.new@x.com"
        web._p_directory({"contacts": people})
        r = next(x for x in self.cfg["auto_rules"] if x["id"] == i)
        self.assertEqual(r["to"], ["li.new@x.com"])
        self.assertFalse(r.get("send"))
        web._p_directory({"contacts": people[1:]})                                # 只是从联系人里删掉：自动化里写明的人不动
        self.assertEqual(self.cfg["auto_rules"][0]["to"], ["li.new@x.com"])


class 附件接着读(底子):
    def test_读过一个_还能再读另一个_点名的先读(self):
        f = attach.MailFiles("m1", ["甲表.xlsx", "乙方案.docx"] + [f"其他{i}.pdf" for i in range(8)])
        got = []
        def one(n):
            got.append(n)
            return "文件", "内容" + n
        f._one, f.seen = one, lambda: ["甲表.xlsx"]
        self.said = [{"need_files": ["乙方案.docx"]}, {"answer": "好了"}]
        r = writer.ask({}, "", "资料", "你好", [{"role": "user", "content": "两个对得上吗"}], files=f)
        self.assertEqual((r["answer"], got), ("好了", ["甲表.xlsx", "乙方案.docx"]))
        got.clear()
        self.said = {"answer": "好"}
        writer.ask({}, "", "资料", "你好", [{"role": "user", "content": "附件 其他7.pdf 说了什么"}], files=f)
        self.assertEqual(got, ["其他7.pdf"])


class 少占Outlook(unittest.TestCase):
    def setUp(self):
        outlook._OLD.clear()

    def test_成批核对_取的时候来了新邮件就不用(self):
        ids, asked = [str(i) for i in range(1, 31)], []
        ok = "\n".join(["收件箱", ",".join(ids), ",".join(["true"] + ["false"] * 29), ",".join(["false"] * 30), ",".join(["completed"] + ["not flagged"] * 29), ",".join(ids)])
        one = lambda part: asked.append(list(part)) or {}
        with mock.patch.object(outlook, "folder_count", lambda b: 30), mock.patch.object(outlook, "_states_one_by_one", one):
            with mock.patch.object(outlook, "_osa", lambda s, timeout=0: outlook._safety_check(s) or ok):
                r = outlook.message_states(ids + ["99"])
            self.assertEqual((len(r), r["1"]["replied"], r["1"]["flag"], r["2"]["flag"], asked), (30, True, "completed", "not flagged", [["99"]]))
            asked.clear()
            with mock.patch.object(outlook, "_osa", lambda s, timeout=0: ok.rsplit("\n", 1)[0] + "\n31," + ",".join(ids[:-1])):
                outlook.message_states(ids)
            self.assertEqual(asked, [ids])

    def test_边界上的老邮件不反复读(self):
        t = lambda d: (dt.datetime.now() - dt.timedelta(days=d)).isoformat(timespec="seconds")
        box, n = [{"id": str(i), "time": t(i)} for i in range(1, 20)], []
        with mock.patch.object(outlook, "recent_ids", lambda f, k, s=1: [m["id"] for m in box][s - 1:s - 1 + k]), \
                mock.patch.object(outlook, "_fetch_range", lambda f, a, b, *x: n.append(1) or box[a - 1:b]):
            got = {m["id"]: m["time"] for b in outlook.iter_new("sent", {}, 7) for m in b}
            self.assertEqual(list(outlook.iter_new("sent", got, 7)), [])
            self.assertEqual(len(n), 1)
            more = [m["id"] for b in outlook.iter_new("sent", got, 12) for m in b]        # 要的范围变大：记住的老邮件照样给
            self.assertEqual(more[0], "7") if "7" in more else self.assertIn("8", more)
            self.assertIn("11", more)


class 看附件再判断(底子):
    def test_正文没说清楚的才打开附件(self):
        self.rule()
        self.said = [{"hits": [], "look": []}, {"hits": [{"i": 0, "rule": "R0", "cases": ["研发部"], "why": "表里是研发排期"}]}]
        read = []
        with mock.patch.object(attach.MailFiles, "_one", lambda f, n: read.append((f.id, n)) or ("表格", "研发部排期")):
            ms = [msg("a", "见附件", body="见附件"), msg("b", "长信", body="这封信正文写得清清楚楚，" * 10)]
            for m in ms:
                m["attachments"] = ["排期.xlsx", "照片.png"]
            hits, miss = topics.match(self.cfg, ms)
        self.assertEqual((list(hits), miss, read, len(self.asked)), (["a"], [], [("a", "排期.xlsx")], 2))
        self.assertIn("研发部排期", self.asked[1])
        self.assertNotIn("长信", self.asked[1])


class 一件事(底子):
    def setUp(self):
        super().setUp()
        t = lambda d, h=9: (dt.datetime.now() - dt.timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0).isoformat()
        for i in range(1, 6):
            self.st["messages"][f"m{i}"] = msg(f"m{i}", f"第{i}周项目进度表", sender="su@x.cn", time=t(i * 7), summary="各组项目进度")
        self.st["messages"]["z"] = msg("z", "午餐报名", sender="su@x.cn", time=t(3), summary="中午吃什么")
        library.add([{"id": f"s{i}", "time": t(i * 7, 11), "subject": s.format(i), "sender": "me@x.com", "sender_name": "我", "recipients": ["李一"], "category": "sent", "summary": "请看", "body": "请看"}
                     for i, s in enumerate(["转发：第{}周项目进度表", "转发：第{}周项目进度表", "第{}周项目进度表（研发部）", "转发：第{}周项目进度表", "转发：第{}周项目进度表"], 1)] +
                    [{"id": "own", "time": t(2, 12), "subject": "团建安排", "sender": "me@x.com", "sender_name": "我", "recipients": ["王二"], "category": "sent", "summary": "", "body": "团建"}])
        ways._cache["at"] = 0

    def test_来信和我发出去的合成一条_选哪头都一样(self):
        r = ways.search("进度表")
        self.assertEqual([x["id"] for x in r], ["m1", "m2", "m3", "m4", "m5"])
        self.assertTrue(all(x["did"] for x in r))
        self.assertEqual([x["id"] for x in ways.pick(["s3", "m3", "own"])], ["m3", "own"])

    def test_挑一封_同一类的都找出来_不相干的不要(self):
        r = ways.alike(["s2"])
        self.assertEqual([x["id"] for x in r], ["m1", "m3", "m4", "m5"])
        self.assertIn("同一类", r[0]["why"])
        self.assertEqual([x["id"] for x in ways.alike(["m1", "m2", "m3", "m4"])], ["m5"])

    def test_学的时候看得到当时真正发给了谁写了什么(self):
        self.said = {"by": "cases", "cases": [{"name": "进度", "when": "项目进度", "to": ["li@x.com"]}]}
        with mock.patch.object(mail, "get_recipients", lambda i: (["li@x.com"], ["me@x.com"])), mock.patch.object(mail, "read_body", lambda i, n=0: "请按表推进" if i[0] == "s" else "进度如下"):
            autorules.ai_draft("", ["m1", "s2"])
        self.assertIn("<li@x.com>：请按表推进", self.asked[0])
        self.assertEqual(self.asked[0].count("进度如下"), 2)

    def test_没有处理记录的也能拿来学(self):
        library.add([{"id": "old", "time": NOW, "subject": "季度奖励通知", "sender": "w@x.cn", "sender_name": "王二", "recipients": ["我"], "category": "fyi", "summary": "奖励发放", "body": "名单见附件"}])
        self.assertEqual([(x["id"], x["did"]) for x in ways.pick(["old", "z", "m1", "没有这封"])], [("old", []), ("z", []), ("m1", ["转发给 李一"])])
        self.said = {"by": "cases", "cases": [{"name": "奖励", "when": "讲奖励发放", "to": ["li@x.com"]}]}
        with mock.patch.object(mail, "get_recipients", lambda i: ([], [])), mock.patch.object(mail, "read_body", lambda i, n=0: "名单见附件"):
            with self.assertRaisesRegex(ValueError, "怎么处理"):                      # 没说、例子里也没有：AI 只能乱猜，先问清楚
                autorules.ai_draft("", ["old"])
            self.assertEqual(self.asked, [])
            r = autorules.ai_draft("都转给李一", ["old", "z"])
        self.assertIn("名单见附件", self.asked[0])
        self.assertEqual(r["only"][0]["to"], ["li@x.com"])
        i = autorules.add("to_group", only=r["only"], learn_ids=["old", "z"])["id"]
        x = next(x for x in self.cfg["auto_rules"] if x["id"] == i)
        self.assertEqual([y["id"] for y in x["learn"]], ["old", "z"])                    # 保存时也不丢
        self.said = {"hits": []}
        topics.match(self.cfg, [msg("n", "新的奖励")])
        self.assertIn("季度奖励通知", self.asked[-1])
        self.assertNotIn("没处理", self.asked[-1])                                       # 不能让 AI 以为这类不用管

    def test_新建时换了说法_和修改已有的分开对待(self):
        self.said = {"by": "cases", "cases": [{"name": "奖励", "when": "讲奖励", "to": ["li@x.com"]}]}
        base = {"by": "cases", "cases": [{"name": "通报", "to": ["wang@x.com"]}]}
        autorules.ai_draft("奖励的都给李一", base=base, before="通报给王二")
        autorules.ai_draft("再抄送王二", base=base)
        self.assertTrue("通报给王二" in self.asked[0] and "一律不要留" in self.asked[0])
        self.assertTrue("只改那一处" in self.asked[1] and "一律不要留" not in self.asked[1])

    def test_后台代码里没有重名_后面的会悄悄盖掉前面的(self):
        import ast
        d = os.path.dirname(web.__file__)
        for f in sorted(x for x in os.listdir(d) if x.endswith(".py")):
            with open(os.path.join(d, f), encoding="utf-8") as h:
                tree = ast.parse(h.read())
            seen = set()
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    names = [n.name]
                elif isinstance(n, ast.Assign):
                    names = [t.id for t in n.targets if isinstance(t, ast.Name) and t.id.isupper()]
                else:
                    continue
                for x in names:
                    if x != "_":
                        self.assertNotIn(x, seen, f)
                        seen.add(x)

    def test_页面上_改过之后不再显示上一次的提醒(self):
        js = open(os.path.join(os.path.dirname(web.__file__), "static", "app.js"), encoding="utf-8").read()
        air = js[js.index("function rnAir()"):js.index("function rnWho(")]
        self.assertIn("rnStale()", air)
        self.assertNotIn('class="bad">${esc(a.unsure)', air)                             # 提醒不是出错，不用红字
        past = js[js.index("function rnPastDraw()"):js.index("async function rnFind()")]
        self.assertNotRegex(past, r"did\.length\?`<button")                              # 每一封都有「拿来学」


class 页面代码(unittest.TestCase):
    def test_没有重名的函数(self):                                                  # 后一个会悄悄盖掉前一个，按钮点了没反应
        import collections
        import re
        d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mailbot", "static")
        names = collections.Counter(n for f in os.listdir(d) if f.endswith(".js") for n in re.findall(r"^(?:async )?function (\w+)", open(os.path.join(d, f), encoding="utf-8").read(), re.M))
        self.assertEqual([n for n, c in names.items() if c > 1], [])


if __name__ == "__main__":
    unittest.main()
