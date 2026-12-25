"""半路出岔子也不能丢事、不能重复：自动处理做到一半退出、发出去以后记录写不进去、信交到一半断线、模型不认某个参数。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import io
import json
import os
import re
import smtplib
import ssl
import subprocess
import tempfile
import unittest
import urllib.error
from unittest import mock

from mailbot import agenda, autorules, compose, defaults, demobox, engine, imapbox, llm, mail, notices, reason, web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = dt.datetime.now().replace(microsecond=0)


def put(subject, sender="su@demo.test", hours=0.1, body="请看附件，谢谢。"):
    with demobox._Box() as d:
        i = demobox._new(d)
        d["mails"][i] = {"id": i, "time": (NOW - dt.timedelta(hours=hours)).isoformat(), "subject": subject, "sender": sender, "sender_name": "苏晴", "conversation": subject,
                         "to": [demobox.ME], "cc": [], "body": body, "attachments": [], "files": [], "replied": False, "forwarded": False, "flag": "not flagged", "late": False}
    return i


class 做到一半(unittest.TestCase):
    def setUp(self):
        for f in (engine.STATE, os.path.join(engine.DATA, "demo.json")):
            if os.path.exists(f):
                os.remove(f)
        engine.save_config(defaults.fill_defaults({"account": demobox.ME, "my_name": "小明", "setup_done": True, "mail": {"kind": "demo"}, "sent_folder_id": 1, "notify": False}))
        self.old = put("上周的事", hours=30)
        engine.scan()                                                     # 第一次只收信，不自动处理
        self.rid = autorules.add("forward_to", sender="su@demo.test", keyword="进度汇总", to=["wang@demo.test"])["id"]

    def rec(self, i):
        return engine.load_state()["messages"][i]

    def drafts(self):
        return list(demobox._load()["drafts"].values())

    def cut_off(self, where="auto_forward_one"):
        with mock.patch.object(engine, where, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):      # 相当于这时关机、退出
            engine.scan()

    def test_平时_做完就划掉(self):
        i = put("进度汇总 第一周")
        self.assertEqual(engine.scan()["drafts"], 1)
        self.assertNotIn("auto_pending", self.rec(i))

    def test_还没写草稿就退出了_下次接着做_而且只做一次(self):
        i = put("进度汇总 第二周")
        self.cut_off()
        self.assertEqual((len(self.drafts()), self.rec(i)["auto_pending"]["rule"]), (0, self.rid))
        engine.scan()
        self.assertEqual([d["to"] for d in self.drafts()], [["wang@demo.test"]])
        self.assertNotIn("auto_pending", self.rec(i))
        engine.scan()
        self.assertEqual(len(self.drafts()), 1)

    def test_日历那一步就断了_也接着做(self):
        i = put("进度汇总 第三周")
        self.cut_off("_check_status")
        self.assertTrue(self.rec(i)["auto_pending"])
        engine.scan()
        self.assertEqual(len(self.drafts()), 1)

    def test_草稿写好了才退出_不重写_告诉他去看(self):
        i, real = put("进度汇总 第四周"), engine.auto_forward_one

        def half(*a):
            real(*a)
            raise KeyboardInterrupt
        with mock.patch.object(engine, "auto_forward_one", half), self.assertRaises(KeyboardInterrupt):
            engine.scan()
        engine.scan()
        self.assertEqual(len(self.drafts()), 1)
        self.assertIn("处理到一半", self.rec(i)["auto_note"]["text"])
        self.assertTrue([n for n in engine.load_state()["notices"] if "没有自动处理完" in n["text"]])

    def test_等的时候情况变了_不硬做(self):
        for case, change in (("你办完了", lambda st, r: st["todos"][r["todo_id"]].update(status="done")), ("你回过了", lambda st, r: r.update(ol_replied=True)),
                             ("隔得太久", lambda st, r: r.update(time=(NOW - dt.timedelta(hours=80)).isoformat())), ("自动化关了", None)):
            with self.subTest(case):
                i = put(f"进度汇总 {case}")
                self.cut_off()
                if change:
                    st = engine.load_state()
                    change(st, st["messages"][i])
                    engine.save_state(st)
                else:
                    cfg = engine.load_config()
                    cfg["auto_rules"][0]["on"] = False
                    engine.save_config(cfg)
                go = []
                engine._resume(engine.load_config(), go, (NOW - dt.timedelta(hours=48)).isoformat())
                self.assertEqual(go, [])
                self.assertNotIn("auto_pending", self.rec(i))
                self.assertEqual("隔得太久" in ((self.rec(i).get("auto_note") or {}).get("text") or ""), case == "隔得太久")

    def test_正文一时读不到_读到了补做(self):
        i, real = put("进度汇总 第五周"), demobox.iter_new
        blur = lambda *a, **k: ([dict(m, body="", unreadable="还没下载完") if m["id"] == i else m for m in b] for b in real(*a, **k))
        with mock.patch.object(demobox, "iter_new", blur):
            engine.scan()
        self.assertEqual(self.drafts(), [])
        engine.scan()
        self.assertNotIn("unreadable", self.rec(i))
        self.assertEqual(len(self.drafts()), 1)

    def test_试运行不写草稿_正式扫描再做(self):
        i = put("进度汇总 第六周")
        with mock.patch.object(engine, "auto_forward_one", side_effect=AssertionError("试运行不能动邮箱")):
            engine.scan(dry_run=True)
        self.assertTrue(self.rec(i)["auto_pending"])
        engine.scan()
        self.assertEqual(len(self.drafts()), 1)

    def test_标签打不上_不耽误后面的(self):
        put("进度汇总 第七周")
        cfg = engine.load_config()
        cfg["outlook_categories"] = True
        engine.save_config(cfg)
        with mock.patch.object(demobox, "set_category", side_effect=RuntimeError("Outlook 正忙")):
            self.assertEqual(engine.scan()["drafts"], 1)

    def test_已经删掉的邮件_不会每次都去补分类(self):
        st = engine.load_state()
        st["messages"][self.old]["ai_failed"] = True
        engine.save_state(st)
        read = mock.Mock(side_effect=RuntimeError("找不到这封邮件"))
        with mock.patch.object(mail, "read_body", read):
            engine._retry_ai(engine.load_config(), [])
            self.assertTrue(self.rec(self.old)["ai_failed"])                   # 头两天还会再试：也许只是一时读不到
            with mock.patch.object(engine, "now", lambda: NOW + dt.timedelta(days=2)):
                engine._retry_ai(engine.load_config(), [])
            engine._retry_ai(engine.load_config(), [])
        self.assertEqual(read.call_count, 2)
        self.assertNotIn("ai_failed", self.rec(self.old))


class 发出去以后(unittest.TestCase):
    def setUp(self):
        compose._OUT.clear()
        self.out, self.told = [], []
        info = {"subject": "周报", "to": ["a@test.cn", "b@test.cn"], "cc": []}
        for p in (mock.patch.object(engine, "load_config", lambda: defaults.fill_defaults({"account": "me@test.cn", "allow_send_after_confirm": True})),
                  mock.patch.object(engine, "load_state", lambda: {"messages": {}, "todos": {}}), mock.patch.object(mail, "draft_info", lambda i: dict(info), create=True),
                  mock.patch.object(mail, "send_confirmed_draft", lambda i: self.send(i), create=True), mock.patch.object(notices, "safe", lambda k, t, *a, **kw: self.told.append(t))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(compose._OUT.clear)

    def send(self, i):
        self.out.append(i)

    def go(self):
        return compose.send_confirm_batch([{"draft_id": x["draft_id"], "token": x["token"]} for x in [dict(compose.send_prepare("9"), draft_id="9")]])[0]

    def test_记录写不进去_算发出了_不会再发一次(self):
        with mock.patch.object(engine, "mark_draft_sent", side_effect=OSError(28, "No space left")):
            self.assertTrue(self.go()["ok"])
        with self.assertRaisesRegex(ValueError, "已经发送过"):
            self.go()
        self.assertEqual(self.out, ["9"])

    def test_有人被拒收_要说出来(self):
        self.send = lambda i: ["b@test.cn"]
        r = self.go()
        self.assertEqual((r["ok"], r["refused"]), (True, ["b@test.cn"]))
        self.assertIn("b@test.cn", self.told[0])

    def test_没发成_说人话(self):
        def bad(i):
            raise subprocess.TimeoutExpired(["osascript", "-"], 120)
        self.send = bad
        e = self.go()["error"]
        self.assertIn("没有回应", e)
        self.assertNotIn("osascript", e)

    def test_交到一半断线_不能说成没发出(self):
        s = mock.Mock()
        with mock.patch.object(imapbox, "_smtp_open", lambda m: s):
            for e, want in ((smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), "不确定"), (TimeoutError("timed out"), "不确定"), (ssl.SSLError("EOF"), "不确定"),
                            (smtplib.SMTPDataError(554, "内容被拒绝".encode()), "没有成功"), (smtplib.SMTPRecipientsRefused({"a@test.cn": (550, b"no")}), "a@test.cn")):
                s.sendmail.side_effect = e
                with self.assertRaisesRegex(imapbox.MailError, want):
                    imapbox._smtp_send({"account": "me@test.cn"}, ["a@test.cn"], mock.Mock())
            s.sendmail.side_effect, s.sendmail.return_value = None, {"b@test.cn": (550, b"no")}
            self.assertEqual(imapbox._smtp_send({"account": "me@test.cn"}, ["a@test.cn", "b@test.cn"], mock.Mock()), ["b@test.cn"])


OK = {"choices": [{"message": {"content": "好"}, "finish_reason": "stop"}]}


class 各家模型(unittest.TestCase):
    def ask(self, rules, api="openai"):
        """rules：这家的规矩 [(这样的请求不收, 它回的话)]。返回 (答案, 每次请求)。"""
        got, ai = [], {"enabled": True, "base_url": "https://ai.test/v1", "api_key": "k", "model": "m", "api_type": api}

        def server(url, headers, p, timeout):
            got.append(p)
            for no, said in rules:
                if no(p):
                    raise llm.LLMError(llm._refused(400, json.dumps({"error": {"message": said}})), code=400)
            return OK if api == "openai" else {"content": [{"type": "text", "text": "好"}], "stop_reason": "end_turn"}
        llm._know.clear()
        self.addCleanup(llm._know.clear)
        with mock.patch.object(llm, "_post", server):
            out = [llm.complete(ai, "x", effort="low") for _ in range(2)]
        return out, got

    def test_不认字数上限的老名字_不许设温度_换个写法就能用(self):
        name = (lambda p: "max_tokens" in p, "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.")
        temp = (lambda p: "temperature" in p, "Unsupported value: 'temperature' does not support 0.2 with this model.")
        out, got = self.ask([name, temp])
        self.assertEqual((out, len(got)), (["好", "好"], 4))                   # 试出来以后记住，第二次一问就成
        self.assertEqual(({"max_tokens", "temperature"} & set(got[-1]), got[-1]["max_completion_tokens"]), (set(), llm.ROOM))
        out, got = self.ask([(lambda p: "temperature" in p, "`temperature` is deprecated for this model.")], "anthropic")
        self.assertEqual((out, len(got), "max_tokens" in got[-1]), (["好", "好"], 3, True))

    def test_换了写法还是不收_不会没完没了(self):
        with self.assertRaises(llm.LLMError):
            self.ask([(lambda p: True, "temperature and max_completion_tokens are both wrong")])

    def test_连不上和被拒绝_都说人话(self):
        def why(e):
            with mock.patch.object(llm.urllib.request, "urlopen", side_effect=e), self.assertRaises(llm.LLMError) as c:
                llm._post_once("https://ai.test/v1", {}, {}, 1)
            return str(c.exception), c.exception.again
        s, again = why(urllib.error.URLError(ssl.SSLError("EOF occurred in violation of protocol (_ssl.c:1129)")))
        self.assertTrue(again and "中途被断开" in s and "EOF" not in s, s)
        http = lambda code, body: urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body.encode()))
        for code, want in ((401, "API Key 不对"), (402, "余额不足"), (429, "过几分钟再试"), (503, "不是你这边的问题")):
            s, again = why(http(code, '{"error": {"message": "raw words"}}'))
            self.assertTrue(want in s and "raw words" in s and "{" not in s, s)
            self.assertEqual(again, code in (429, 503))


class 别的(unittest.TestCase):
    def test_找不到的东西_不说成缺参数(self):
        def boom(f):
            try:
                f()
            except KeyError as e:
                return web._oops("/api/x", e)
        self.assertIn("可能已经被清理", boom(lambda: {}["32399"]))
        self.assertIn("缺少参数", boom(lambda: web._p_todo({})))

    def test_隔了一夜的日历先拿来用_后台重读(self):
        self.assertGreaterEqual(agenda.STALE_SECONDS, 24 * 3600)

    def test_资料库_同一封再写不重复_英文不分大小写排前面(self):
        from mailbot import library
        c = lambda i, s, b: {"id": i, "time": NOW.isoformat(), "subject": s, "body": b, "category": "todo"}
        library.add([c("k1", "别的事", "顺带提了一句 budget 的安排"), c("k2", "BUDGET 初稿", "见附件")])
        library.add([c("k2", "BUDGET 终稿", "见附件")])
        self.assertEqual([x["subject"] for x in library.search("budget")], ["BUDGET 终稿", "别的事"])
        self.assertEqual(library.search("初稿"), [])                                      # 改写以前的标题搜不到了
        self.assertEqual([x["subject"] for x in library.search("终稿 budget")], ["BUDGET 终稿", "别的事"])      # 每个词都对上的在前，只对上一个的在后
        with library.opened() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM cards_fts WHERE id='k2'").fetchone()[0], 1)

    def test_拆分页_只看过不算改过_动过的只存那几项(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("没有装 node")
        with open(os.path.join(ROOT, "mailbot/static/app.js"), encoding="utf8") as f:
            js = f.read()
        cut = lambda a, b: js[js.index(a):js.index(b, js.index(a))]
        code = cut("function fwdSnapshot(", "/* 只存你动过") + cut("function fwdDiff(", "function fwdPut(") + cut("function applyFwdEdit(", "let fwdSaveH") + r"""
const histFix=x=>x||[],A=require('assert');let FP,FI=0;const C=x=>JSON.parse(JSON.stringify(x));
const mk=(to)=>{const it=g=>({group:g,on:true,to:[to],cc:[],subject:'转发 '+g,body:'好',edited:false,fileOn:{[g+'.xlsx']:true},files:[{name:g+'.xlsx'}]});
  FI=0;FP={msg_id:'9',mode:'split',leaderOn:false,leader_cc_on:false,splitOpts:{},opts0:'{}',chat:[],items:[it('一组'),it('二组')],whole:{provs:{},to:[],cc:[],subject:'x',body:'y',fileOn:{},files:[],quote:false,toEdited:false}};FP.base=C(fwdSnapshot())};
mk('旧');A.equal(fwdDiff(),null);FI=1;A.equal(fwdDiff(),null);
FP.items[1].body='改过';FP.items[0].on=false;const d=C(fwdDiff());A.deepEqual(d.items,{'一组':{on:false},'二组':{body:'改过'}});A.ok(!d.whole);
mk('新');applyFwdEdit(d,'t');A.equal(FP.restored,'t');A.equal(FP.items[0].on,false);A.equal(FP.items[1].body,'改过');A.equal(FP.items[1].on,true);A.deepEqual(FP.items[1].to,['新']);
mk('新');FP.splitOpts={'a.xlsx':{sheets:{}}};const e=C(fwdDiff());A.ok(e.splitOpts);mk('新');applyFwdEdit(e,'t');A.ok(!FP.restored);
mk('旧');const whole=C(fwdSnapshot());mk('旧');applyFwdEdit(whole,'t');A.equal(fwdDiff(),null);
"""
        r = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-900:])

    def test_不是转发_能撤销_分类和学到的都放回去(self):
        with engine._lock:
            st = engine.load_state()
            st["messages"]["f1"] = {"id": "f1", "sender": "su@test.cn", "subject": "请转给各组", "category": "forward", "reason": "要分发", "time": NOW.isoformat(),
                                    "actions": [{"type": "relay", "draft_id": "9", "state": "draft"}, {"type": "relay", "draft_id": "8", "state": "sent"}, {"type": "relay", "draft_id": "7", "state": "gone"}]}
            st["todos"]["t1"] = {"id": "t1", "title": "转发：请转给各组", "status": "open", "msg_ids": ["f1"]}
            engine.save_state(st)
        self.assertEqual((engine.drafts_left("f1"), engine.drafts_left("没有"), engine.drafts_left(None)), (1, 0, 0))
        undo = engine.dismiss_forward("t1")
        st = engine.load_state()
        self.assertEqual((st["messages"]["f1"]["category"], st["todos"]["t1"]["status"]), ("fyi", "done"))
        self.assertTrue([r for r in engine.load_config().get("learned_rules") or [] if r["sender"] == "su@test.cn"])
        engine.undo_batch(undo)
        st = engine.load_state()
        self.assertEqual((st["messages"]["f1"]["category"], st["messages"]["f1"]["reason"], st["todos"]["t1"]["status"]), ("forward", "要分发", "open"))
        self.assertFalse([r for r in engine.load_config().get("learned_rules") or [] if r["sender"] == "su@test.cn"])
        self.assertRaisesRegex(ValueError, "找不到这条待办", engine.dismiss_forward, "没有")

    def test_检查建的临时文件夹_都在自己那一处(self):
        self.assertTrue(os.path.realpath(tempfile.gettempdir()).startswith(sandbox.HOME))

    def test_给人看的地方_不直接写原始报错(self):
        bad = []
        for n in sorted(os.listdir(os.path.join(ROOT, "mailbot"))):
            if n.endswith(".py") and n not in ("reason.py", "mapiread.py", "outwin.py", "engine.py"):      # 后面两个里只有写给日志、启动时的
                with open(os.path.join(ROOT, "mailbot", n), encoding="utf-8") as f:
                    for i, line in enumerate(f, 1):
                        if "log(" not in line and re.search(r'(raise \w*Error\(f".*|"error": .*|error=.*|note\.append\(f".*)(\{(e|ex)\}|str\((e|ex)\))', line) and "SafetyViolation" not in line \
                                and "isinstance(e, ValueError)" not in line and '{"ok": False, "error": str(e)}' not in line:
                            bad.append(f"{n}:{i} 用 reason.why(e)")
        self.assertEqual(bad, [])
        self.assertIn("没有回应", reason.why(subprocess.TimeoutExpired(["x"], 3)))


if __name__ == "__main__":
    unittest.main()
