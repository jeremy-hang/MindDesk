"""自动发送：默认关；两个开关都要本人打开；改了收件人、AI 认出来的、拆得有疑问的、超过上限的都不发。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import autorules, compose, defaults, engine, forward, imapbox, mail, web  # noqa: E402


class 自动发送(unittest.TestCase):
    def setUp(self):
        self.cfg = defaults.fill_defaults({"account": "me@x.com", "setup_done": True})
        self.st = {"messages": {"m1": {"id": "m1", "sender": "su@test.cn", "sender_name": "苏晴", "subject": "周报数据 第一轮", "time": dt.datetime.now().isoformat(), "actions": []}},
                   "todos": {}, "draft_index": {"9": "m1"}}
        self.sent, self.draft = [], {"to": ["wang@test.cn"], "cc": [], "subject": "转发"}
        cp = lambda x: json.loads(json.dumps(x))
        self.ps = [mock.patch.object(engine, "load_config", lambda: cp(self.cfg)), mock.patch.object(engine, "save_config", lambda c: self.__dict__.update(cfg=cp(c))),
                   mock.patch.object(engine, "load_state", lambda: cp(self.st)), mock.patch.object(engine, "save_state", lambda s: self.__dict__.update(st=cp(s))),
                   mock.patch.object(engine, "log", lambda *a: None), mock.patch.object(engine, "mark_draft_sent", lambda *a, **k: "m1"),
                   mock.patch.object(mail, "draft_info", lambda i: dict(self.draft), create=True), mock.patch.object(mail, "send_confirmed_draft", self.sent.append, create=True)]
        for p in self.ps:
            p.start()
        self.rid = autorules.add("forward_to", sender="su@test.cn", keyword="周报数据", to=["wang@test.cn"])["id"]

    def tearDown(self):
        for p in self.ps:
            p.stop()

    def on(self):
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        autorules.set_send(self.rid, True, {"": {"to": ["wang@test.cn"], "cc": []}})

    def rule(self):
        return next(x for x in self.cfg["auto_rules"])

    def go(self, *ds):
        return compose.send_auto("m1", self.rid, [{"draft_id": d, "group": g} for d, g in ds or [("9", "")]])

    def refuse(self):
        try:
            self.assertEqual(self.go()[0], [])
        except ValueError:
            pass
        self.assertEqual(self.sent, [])

    def test_默认关_少开一个都不发(self):
        self.assertFalse(defaults.DEFAULT_CONFIG["allow_auto_send"])
        self.assertIn("allow_auto_send", defaults.SERVER_KEYS)             # 保存设置、导入场景包都带不进来
        self.refuse()
        for k in ("allow_send_after_confirm", "allow_auto_send"):
            self.cfg.update({'allow_send_after_confirm': True, 'allow_auto_send': True, k: False})
            with self.assertRaises(ValueError):
                autorules.set_send(self.rid, True, {"": {"to": ["wang@test.cn"], "cc": []}})
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        self.refuse()                                                      # 总开关开了，这一条没单独打开

    def test_都打开了_只发一次(self):
        self.on()
        self.assertIn("直接发出", autorules.view()["items"][0]["label"])
        self.assertEqual(self.go(), ([""], []))
        self.assertEqual(self.sent, ["9"])
        self.st["messages"]["m1"]["actions"] = [{"type": "forward", "draft_id": "8", "state": "sent"}]
        self.sent.clear()
        self.refuse()

    def test_看到的收件人和现在的不一样_打不开(self):
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        with self.assertRaises(ValueError):
            autorules.set_send(self.rid, True, {"": {"to": ["other@test.cn"], "cc": []}})

    def test_改了收件人或条件_自动关掉(self):
        self.on()
        self.rid = autorules.edit(self.rid, to=["other@evil.cn"])["id"]
        self.assertFalse(autorules.sends(self.cfg, self.rule()))
        self.refuse()
        self.rid = autorules.edit(self.rid, to=["wang@test.cn"])["id"]
        autorules.set_send(self.rid, True, {"": {"to": ["wang@test.cn"], "cc": []}})
        self.rid = autorules.edit(self.rid, keyword="周报数据")["id"]       # 什么都没变：保留
        self.assertTrue(autorules.sends(self.cfg, self.rule()))
        self.rid = autorules.edit(self.rid, keyword="数据")["id"]           # 管的邮件变多了：要重新确认
        self.assertFalse(autorules.sends(self.cfg, self.rule()))

    def test_这些情况只存草稿(self):
        self.on()
        good = json.loads(json.dumps(self.st))
        for bad in ({"ai_rule": self.rid}, {"ol_forwarded": True}, {"subject": "别的事情"}, {"sender": "x@evil.cn"}):
            self.st = json.loads(json.dumps(good))
            self.st["messages"]["m1"].update(bad)
            self.refuse()
        self.st = good
        self.draft["to"] = ["wang@test.cn", "x@evil.cn"]                  # 草稿被改过
        self.refuse()

    def test_一天有上限(self):
        self.on()
        self.st["auto_sent"] = {"day": engine.now().date().isoformat(), "n": autorules.SEND_MAX}
        self.refuse()

    def test_没指定发件人_没拆过的_打不开(self):
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        a = autorules.add("split", sender="su@test.cn", keyword="汇总表格")["id"]
        b = autorules.add("forward_to", keyword="系统通知邮件", to=["wang@test.cn"])["id"]
        for i, seen in ((a, {}), (b, {"": {"to": ["wang@test.cn"], "cc": []}})):
            with self.assertRaises(ValueError):
                autorules.set_send(i, True, seen)

    def split(self):
        self.cfg.update(allow_send_after_confirm=True, allow_auto_send=True)
        self.rid = autorules.add("split", sender="su@test.cn", keyword="周报数据")["id"]
        gs = [{"name": n, "to_e": [f"{n}@test.cn"], "cc_e": [], "off": False} for n in ("a", "b")]
        p = mock.patch.object(autorules, "plan", lambda *a, **k: {"groups": gs})
        p.start()
        self.addCleanup(p.stop)
        autorules.set_send(self.rid, True, {g["name"]: {"to": g["to_e"], "cc": []} for g in gs})
        self.to = {"1": "a@test.cn", "2": "b@test.cn", "3": "c@test.cn"}
        p = mock.patch.object(mail, "draft_info", lambda i: {"to": [self.to[i]], "cc": [], "subject": "x"}, create=True)
        p.start()
        self.addCleanup(p.stop)

    def test_拆分_核对过的都发_新冒出来的留着(self):
        self.split()
        sent, left = self.go(("1", "a"), ("2", "b"), ("3", "c"))
        self.assertEqual((sent, [g for g, _ in left], self.sent), (["a", "b"], ["c"], ["1", "2"]))

    def test_拆分_收件人对调了不发(self):
        self.split()
        self.to = {"1": "b@test.cn", "2": "a@test.cn"}
        self.assertEqual(self.go(("1", "a"), ("2", "b"))[0], [])
        self.assertEqual(self.sent, [])

    def test_拆分_中途出错就停下(self):
        self.split()

        def boom(i):
            self.sent.append(i)
            raise RuntimeError("断网")
        with mock.patch.object(mail, "send_confirmed_draft", boom, create=True):
            sent, left = self.go(("1", "a"), ("2", "b"))
        self.assertEqual((sent, len(left), self.sent), ([], 2, ["1"]))
        self.assertIn("不确定", left[0][1])

    def test_拆分_改了某一份发给谁_要重新打开(self):
        self.split()
        autorules.set_route(self.rid, "a", ["x@test.cn"])
        self.assertFalse(autorules.sends(self.cfg, next(r for r in self.cfg["auto_rules"] if r["id"] == self.rid)))

    def test_本人看着改好的收件人_自动发送不用重新打开(self):
        self.split()
        r = lambda: next(x for x in self.cfg["auto_rules"] if x["id"] == self.rid)
        old = dict(r()["send_to"])
        keep = {"to": ["X@test.cn"], "cc": ["c@test.cn"]}
        x = autorules.set_route(self.rid, "a", ["x@test.cn"], ["c@test.cn"], keep=keep)
        self.assertEqual((x["send"], x["send_off"], autorules.sends(self.cfg, r())), (True, False, True))
        self.assertEqual(r()["send_to"], dict(old, a={"to": ["x@test.cn"], "cc": ["c@test.cn"]}))       # 只有这一份换了，别的不动
        self.assertTrue(autorules.set_route(self.rid, "b", off=True)["send"])                         # 少发一份不用重新核对
        self.assertNotIn("b", r()["send_to"])
        x = autorules.set_route(self.rid, "a", ["y@test.cn"], keep=keep)                               # 看到的和存的对不上：关掉，写明原因
        self.assertEqual((x["send_off"], r()["send_off"], "send_to" in r()), (True, "to", False))
        x = autorules.set_route(self.rid, "a", ["x@test.cn"], ["c@test.cn"], keep=keep)                 # 本来就关着：不会因为改收件人自己打开
        self.assertEqual((x["send"], x["send_off"], autorules.sends(self.cfg, r())), (False, False, False))

    def test_整封转发_本人换了收件人不用重新打开_换条件要(self):
        self.on()
        x = autorules.edit(self.rid, to=["li@test.cn"], keep={"to": ["li@test.cn"], "cc": []})
        self.rid = x["id"]
        self.assertEqual((x["send"], self.rule()["send_to"]), (True, {"": {"to": ["li@test.cn"], "cc": []}}))
        x = autorules.edit(self.rid, keyword="数据", to=["li@test.cn"], keep={"to": ["li@test.cn"], "cc": []})
        self.rid = x["id"]
        self.assertEqual((x["send"], x["send_off"], self.rule()["send_off"]), (False, True, "cond"))
        self.cfg["auto_rules"][0]["to"] = ["wang@test.cn"]
        self.on()
        self.assertNotIn("send_off", self.rule())

    def test_AI改的收件人_一定要重新打开(self):
        self.split()
        x = autorules.apply(self.rid, {"routes": [{"group": "a", "to": ["x@test.cn"], "cc": [], "keep": {"to": ["x@test.cn"], "cc": []}}]})
        self.assertTrue(x["send_off"])
        self.assertFalse(autorules.sends(self.cfg, next(r for r in self.cfg["auto_rules"] if r["id"] == self.rid)))

    def test_页面上打开自动发送_一份有好几个收件人也能打开(self):
        import re
        import shutil
        import subprocess
        with open(os.path.join(os.path.dirname(web.__file__), "static", "app.js"), encoding="utf-8") as f:
            js = f.read()
        # 能多收一个参数的函数，不能直接交给 some / filter 这些：它们会把第几个也传进去
        two = {m[1] for m in re.finditer(r"(?:^function |^const |,)([\w$]+)=?\(\w+,\w+[^()]*\)(?:=>|\{)", "\n".join(x for x in js.split("\n") if x.startswith(("const ", "function "))), re.M)}
        self.assertIn("isExt", two)
        self.assertEqual([n for n in re.findall(r"\.(?:some|every|filter|find|findIndex|flatMap)\(([\w$]+)\)", js) if n in two], [])
        if not shutil.which("node"):
            self.skipTest("没有 node")
        line = lambda head: next(x for x in js.split("\n") if x.startswith(head))
        fn = js[js.index("async function ruSendOn"):js.index("async function ruDel")]
        code = "\n".join([line("const myDom="), line("const ruTo="), fn]) + """
const D={my_email:'me@x.com',allow_send:true,auto_send:true},x={id:'r',action:'split',sender:'su@x.com',kw:'周报',send:false};
const G=[{name:'甲',to_e:['a@x.com','b@x.com','c@out.com'],cc_e:['d@x.com','e@x.com']},{name:'乙',to_e:['f@x.com'],cc_e:[]}];
let CFG,view='rules',RU={hist:{r:{plan:{groups:G}}}},asked='',sent=null;
const ruCur=()=>x,nameOf=()=>'',load=()=>{},rulesDraw=()=>{},toast=()=>{},post=async()=>({ok:true}),ruOp=async b=>(sent=b,{ok:true});
let yes=false;const uiConfirm=async m=>(asked=m,yes),toastBack=()=>{};
(async()=>{await ruSendOn({checked:true});if(asked||!sent||sent.seen['甲'].to.length!==3)throw Error('点一下就该打开，不弹窗 '+asked);
sent=null;D.auto_send=false;const el={checked:true};await ruSendOn(el);if(sent||el.checked||!asked)throw Error('总开关没开过，要先说明一次');
yes=true;await ruSendOn({checked:true});if(!sent)throw Error('允许后该打开');console.log('ok')})().catch(e=>{console.error(e);process.exit(1)})"""
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.stdout.strip(), "ok", r.stderr[-600:])

    def test_拆得有疑问_说得出原因(self):
        f = lambda n, **k: dict({"name": n, "rows": 3, "how": "从《总表》拆出 3 行", "warn": ""}, **k)
        base = {"recommend": "split", "held": [], "needs_review": False, "restrict": None,
                "items": [{"group": g, "skip": "", "selected": True, "files": [f(g + ".xlsx")]} for g in ("a", "b")]}
        items = [{"group": g, "files": [g + ".xlsx"]} for g in ("a", "b")]
        out = {"drafts": [{"group": g, "files": [g + ".xlsx"]} for g in ("a", "b")], "skipped": [], "warnings": []}
        D = lambda prep=None, o=None, ai=None: forward._doubt(dict(base, checks=[], **(prep or {})), items, dict(out, **(o or {})), ai)[0]
        self.assertEqual(D(), "")
        one = lambda **k: {"items": [base["items"][0], dict(base["items"][1], files=[f("b.xlsx", **k)])]}
        for x in (D(ai=[]), D({"recommend": "whole"}), D({"held": ["图.png"]}), D({"needs_review": True}), D({"restrict": {"role": "经理"}}),
                  D(one(warn="里面还有a的数据")), D(one(how="文档，整份附给每一份")), D(o={"warnings": ["正文提到了别人"]}), D(o={"skipped": ["b：没有收件人"]}),
                  D(o={"error": "失败"}), D(o={"drafts": out["drafts"][:1]}), D(o={"drafts": [out["drafts"][0], {"group": "b", "files": []}]})):
            self.assertTrue(x)

    def test_别人已经拆好的附件_各归各的人(self):
        t = lambda n, kind, *al: {"name": n, "kind": kind, "aliases": list(al), "contacts": [{"name": n, "email": n + "@test.cn"}]}
        cfg = {x["name"]: x for x in (t("华东", "group"), t("华南", "group"), t("张三", "person"), t("李四", "person"))}
        own = lambda *b: {k: v[0] for k, v in forward.file_owners(b, cfg).items()}
        self.assertEqual(own("绩效-张三.pdf", "绩效-李四.pdf"), {"绩效-张三.pdf": "张三", "绩效-李四.pdf": "李四"})
        self.assertEqual(own("华东-张三.xlsx", "华东-李四.xlsx"), {"华东-张三.xlsx": "张三", "华东-李四.xlsx": "李四"})   # 同组两个人：不能互相收到
        self.assertEqual(own("华东-张三.xlsx", "华南-李四.xlsx"), {"华东-张三.xlsx": "华东", "华南-李四.xlsx": "华南"})   # 一组一份：归分组
        self.assertEqual(own("张三李四.pdf"), {"张三李四.pdf": None})
        S = lambda b, *o: forward.same_batch(b, o, cfg)
        self.assertTrue(S("绩效-赵六.pdf", ("绩效-张三.pdf", "张三")))      # 联系人里没有赵六：不能附给每个人
        self.assertTrue(S("赵六.pdf", ("张三.pdf", "张三")))
        self.assertFalse(S("填写说明文档.pdf", ("张三.pdf", "张三")))
        self.assertFalse(S("说明.docx", ("绩效-张三.pdf", "张三")))
        self.assertTrue("a.zip".endswith(forward.HELD_DATA))

    def test_列表写明哪条能自动发(self):
        autorules.add("split", sender="su@test.cn", keyword="汇总表格")
        autorules.add("forward_to", keyword="系统通知邮件", to=["wang@test.cn"])
        b = {x["kw"]: x.get("block") for x in autorules.view()["items"]}
        self.assertEqual(b, {"周报数据": "", "汇总表格": "先拆过一次才行", "系统通知邮件": "没指定发件人"})
        self.on()
        self.assertTrue(next(x for x in autorules.view()["items"] if x["kw"] == "周报数据")["send"])

    def test_客户名以别处地名开头_不算混进别人的数据(self):
        import openpyxl
        from mailbot import splitter
        m = splitter.Matcher([{"name": n, "aliases": [], "kind": "group"} for n in ("江苏", "浙江")])
        def check(names):
            f = os.path.join(tempfile.mkdtemp(), "x.xlsx")
            wb = openpyxl.Workbook()
            wb.active.append(["地区", "客户名称", "金额"])
            for n in names:
                wb.active.append(["江苏", n, 1])
            wb.save(f)
            return splitter.verify_split(f, [(wb.active.title, 2, 1)], {"江苏"}, m)["warns"]
        ok = [f"第{i}小学" for i in range(9)]
        self.assertEqual(check(ok + ["杭州日报社"]), [])                    # 偶尔一个客户名
        for bad in ("浙江", "杭州市", "杭州分公司"):                         # 说的就是那个地区
            self.assertTrue(check(ok + [bad]), bad)
        self.assertTrue(check(["杭州日报社", "嘉兴书店", "温州剧院", "本地店"]))   # 一整列大多是别处的

    def test_关掉发送或总开关_全部清掉(self):
        self.on()
        web._p_auto_send({"on": False})
        self.assertFalse(self.cfg["allow_auto_send"] or self.rule().get("send"))
        self.on()
        web._p_safety({"on": True})
        self.assertFalse(self.cfg["allow_auto_send"] or self.rule().get("send"))

    def test_AI改不了这个开关(self):
        self.on()
        autorules.apply(self.rid, {"to": ["x@evil.cn"], "send": True})
        self.assertFalse(autorules.sends(self.cfg, self.rule()))

    def test_别处调用发送还是拦下(self):
        with self.assertRaises(imapbox.SafetyViolation):
            imapbox.send_confirmed_draft("1")


if __name__ == "__main__":
    unittest.main()
