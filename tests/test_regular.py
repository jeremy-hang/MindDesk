"""定期进展：到点该写就写、不漏不重；没把握不直接发；记过的话不会丢。时间是模拟的，AI 是假的，数据全是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import random
import unittest
from unittest import mock

import test_core as core
from mailbot import engine, library, llm, markup, newmail, notices, regular, writer

setUpModule = core.setUpModule
D = dt.datetime
BASE = D(2026, 12, 14, 8)                 # 周一


class 场地(unittest.TestCase):
    def setUp(self):
        self.t, self.cfg = BASE, {**json.loads(json.dumps(core.CFG)), "allow_send_after_confirm": True, "allow_auto_send": True, "regulars": []}
        self.told, self.sent, self.body, self.fail, self.mails = [], [], "本周完成 12 件", None, [self.mail("m1", "平台上线进展", "本周完成 12 件")]
        self.n = 0
        c = library._conn()
        try:
            c.execute("DELETE FROM cards")
            c.commit()
        finally:
            c.close()
        with engine._lock:
            st = engine.load_state()
            st.update(regulars={}, new_mails={}, auto_sent={})
            engine.save_state(st)
        regular._tried.clear()

        def ask(ai, sys_, ctx, hello, hist, **k):
            self.asked = ctx
            if self.fail:
                raise self.fail
            return {"body": self.body, "subject": "", "used": [1], "gaps": [], "say": ""}

        def save(d):
            self.n += 1
            did = f"d{self.n}"
            with engine._lock:
                st = engine.load_state()
                st.setdefault("new_mails", {})[did] = {"subject": d["subject"]}
                engine.save_state(st)
            regular.saved(d["regular"]["id"], d["regular"]["run"], did, d)
            self.draft = d
            return [{"draft_id": did}]
        for p in (mock.patch.object(engine, "now", lambda: self.t), mock.patch.object(engine, "load_config", lambda *a, **k: json.loads(json.dumps(self.cfg))),
                  mock.patch.object(engine, "save_config", self.keep), mock.patch.object(writer, "ask", ask), mock.patch.object(writer, "model", lambda *a: core.AI),
                  mock.patch.object(regular, "_choose", lambda ai, cfg, r, t, s, f: self.mails), mock.patch.object(regular, "gather", lambda *a, **k: []),
                  mock.patch.object(notices, "safe", lambda kind, text, go=None, **k: self.told.append(text)), mock.patch.object(newmail, "save", save),
                  mock.patch("mailbot.mail.draft_info", lambda did: {"to": self.draft["to"], "cc": self.draft["cc"]}), mock.patch("mailbot.mail.for_draft", mock.MagicMock()),
                  mock.patch("mailbot.mail.send_confirmed_draft", lambda did: self.sent.append(did))):
            p.start()
            self.addCleanup(p.stop)

    def keep(self, c):
        self.cfg = json.loads(json.dumps(c))

    def mail(self, i, s, b):
        return {"id": i, "subject": s, "sender": "苏晴", "email": "su@test.cn", "mine": False, "time": BASE.isoformat(), "to": [], "facts": [], "summary": b, "body": b, "text": b, "score": 1, "attachments": []}

    def new(self, **k):
        return regular.save(dict({"name": "平台进展", "every": "week", "days": [4], "time": "17:00", "to": ["a@test.cn"], "about": "平台上线"}, **k))["id"]

    def runs(self, rid):
        return regular._st(engine.load_state(), rid)["runs"]

    def at(self, t):
        self.t = t
        return regular.tick(t)

    def send(self, rid, t, run=None, card=True, known=True):
        """在 t 这个时刻把这一期发出去：先放草稿箱再发。"""
        self.t = t
        x = run or self.runs(rid)[-1]
        did = newmail.save({"mode": "one", "to": x["to"], "cc": [], "subject": x["subject"], "body": x["body"], "regular": {"id": rid, "run": x["id"]}})[0]["draft_id"]
        if known:
            engine.mark_draft_sent(did)
        if card:
            self.own(x["subject"], t)

    def own(self, subject, t):
        """自己在邮箱里发了一封。"""
        library.add([{"id": f"s{t:%m%d%H%M}", "time": t.isoformat(), "subject": subject, "sender": "me@test.cn", "sender_name": "测试", "recipients": ["a@test.cn"],
                      "category": "sent", "body": "以前写的正文，" * 12, "source": "scan"}])


class 到点(场地):
    def test_没到不写_到了写一次_写过不重复(self):
        rid = self.new()
        self.assertEqual(self.at(D(2026, 12, 18, 16, 59)), 0)
        self.assertEqual(self.at(D(2026, 12, 18, 17, 0)), 1)
        for m in (1, 2, 30, 600):
            self.assertEqual(self.at(D(2026, 12, 18, 17, 0) + dt.timedelta(minutes=m)), 0)
        self.assertEqual(len(self.runs(rid)), 1)
        self.assertEqual(len(self.told), 1)
        self.assertIn("看一眼再发", self.told[0])
        self.assertEqual(self.sent, [], "没打开直接发出，绝不能发")

    def test_电脑没开_开机后补写_隔太久就不补(self):
        rid = self.new()
        self.assertEqual(self.at(D(2026, 12, 20, 9)), 1)                 # 周五没开机，周日开
        self.assertEqual(self.at(D(2026, 12, 30, 9)), 0)                 # 上周五的已经过了五天
        self.assertEqual(len(self.runs(rid)), 1)

    def test_刚设好的_不补以前的(self):
        self.t = D(2026, 12, 18, 18)
        self.new()
        self.assertEqual(self.at(D(2026, 12, 18, 18, 5)), 0)

    def test_停了再打开_不补停着的时候错过的(self):
        rid = self.new()
        regular.switch(rid, False)
        self.assertEqual(self.at(D(2026, 12, 18, 17, 1)), 0)
        self.t = D(2026, 12, 18, 18)
        regular.switch(rid, True)
        self.assertEqual(self.at(D(2026, 12, 18, 18, 5)), 0)
        self.assertEqual(self.at(D(2026, 12, 25, 17, 1)), 1)

    def test_自己已经发过这一期_不再写(self):
        rid = self.new()
        self.at(D(2026, 12, 18, 17))
        self.send(rid, D(2026, 12, 18, 17, 30))
        self.own("平台进展", D(2026, 12, 25, 11))
        self.assertEqual(self.at(D(2026, 12, 25, 17, 1)), 0)

    def test_上一期拖到很晚才发_这一期照样写(self):
        """每天九点写的，昨天那份晚上十点才发出去，今天的不能跟着漏掉。"""
        for card in (True, False):
            for known in (True, False):
                with self.subTest(资料库里有=card, 知道发了=known):
                    self.setUp()
                    rid = self.new(days=[0, 1, 2, 3, 4], time="09:00")
                    self.assertEqual(self.at(D(2026, 12, 15, 9)), 1)
                    self.send(rid, D(2026, 12, 15, 22), card=card, known=known)
                    self.assertEqual(self.at(D(2026, 12, 16, 9)), 1)

    def test_重写上一期_不算这一期(self):
        rid = self.new(days=[0, 1, 2, 3, 4], time="09:00")
        self.at(D(2026, 12, 15, 9))
        self.t = D(2026, 12, 15, 23)
        regular.write(rid, say="短一点")
        self.assertEqual(len(self.runs(rid)), 1)
        self.send(rid, D(2026, 12, 15, 23, 10))
        self.assertEqual(self.at(D(2026, 12, 16, 9)), 1)

    def test_没写成_隔一阵再试_不一直试(self):
        rid = self.new()
        self.fail = llm.LLMError("连不上")
        t0, tries = D(2026, 12, 18, 17), 0
        real = regular.write
        with mock.patch.object(regular, "write", side_effect=lambda *a, **k: real(*a, **k)) as w:
            for m in range(0, 300):
                self.at(t0 + dt.timedelta(minutes=m))
            tries = w.call_count
        self.assertTrue(3 <= tries <= 5, tries)
        self.assertEqual(self.runs(rid), [])
        self.assertTrue(self.told and "没写成" in self.told[0])
        self.assertTrue(regular.view(self.t)[0]["err"])
        self.fail = None
        self.assertEqual(self.at(t0 + dt.timedelta(hours=9)), 1)
        self.assertFalse(regular.view(self.t)[0]["err"])

    def test_随便怎么设_模拟一整年_每一期刚好一次(self):
        """电脑一直开着：每个该写的时间点都写、只写一次。"""
        for seed in range(12):
            R = random.Random(seed)
            self.setUp()
            f = {"every": "month", "day": R.choice([0, 1, 15, 29, 30, 31])} if seed % 4 == 0 else {"days": sorted(R.sample(range(7), R.randint(1, 7))), "gap": R.choice([1, 1, 2])}
            with self.subTest(设置=f):
                self.new(**f, time=f"{R.randint(0, 23):02d}:{R.choice(['00', '30', '59'])}")
                r = self.cfg["regulars"][0]
                want = []
                s = regular.next_slot(r, BASE)
                while s and s < BASE + dt.timedelta(days=366):
                    want.append(s)
                    s = regular.next_slot(r, s)
                made, runs = [], []
                with mock.patch.object(regular, "write", lambda rid, by, now, slot: made.append(slot) or runs.append(1) or self.fake(rid, now, slot)):
                    for s in want:
                        for m in (-1, 0, 1, 45):
                            self.at(s + dt.timedelta(minutes=m))
                self.assertEqual(made, [s.isoformat() for s in want])
                if f.get("day") == 0:
                    self.assertTrue(all((s + dt.timedelta(days=1)).day == 1 for s in want))

    def fake(self, rid, now, slot):
        with engine._lock:
            st = engine.load_state()
            s = regular._st(st, rid)
            run = {"id": str(len(s["runs"])), "time": now.isoformat(), "slot": slot, "subject": "平台进展", "body": "x", "from": [1], "notes": [], "check": [], "draft": None}
            s["runs"] = (s["runs"] + [run])[-regular.KEEP:]
            engine.save_state(st)
        return run


class 随手记(场地):
    def test_记的都写进去_发出去才算用过(self):
        rid = self.new()
        regular.note(rid, "新机房谈妥了")
        self.t = D(2026, 12, 16, 10)
        regular.write(rid)                                                # 先试写一版看看，没发
        self.assertIn("新机房谈妥了", self.asked)
        regular.note(rid, "周四停机两小时")
        self.assertEqual(self.at(D(2026, 12, 18, 17)), 1)
        self.assertIn("新机房谈妥了", self.asked, "试写过没发的，到点那一期还得带上")
        self.assertIn("周四停机两小时", self.asked)
        self.send(rid, D(2026, 12, 18, 18))
        self.assertEqual(self.at(D(2026, 12, 25, 17)), 1)
        self.assertNotIn("新机房谈妥了", self.asked, "发出去过的，不再重复讲")
        self.assertNotIn("周四停机两小时", self.asked)

    def test_一直没发的那期_记的留到下一期(self):
        rid = self.new()
        regular.note(rid, "新机房谈妥了")
        self.at(D(2026, 12, 18, 17))
        self.at(D(2026, 12, 25, 17))
        self.assertIn("新机房谈妥了", self.asked)

    def test_这期不发了_不再提醒_记的留到下一期(self):
        rid = self.new()
        regular.note(rid, "新机房谈妥了")
        self.at(D(2026, 12, 18, 17))
        see = lambda: next(((x["wait"], x["runs"][0]["state"]) for x in regular.view() if x["id"] == rid))
        run = next(x for x in regular.view() if x["id"] == rid)["runs"][0]["id"]
        self.assertEqual(see(), (1, "new"))
        regular.skip(rid, run)
        self.assertEqual(see(), (0, "skip"))
        regular.skip(rid, run, False)
        self.assertEqual(see(), (1, "new"))
        regular.skip(rid, run)
        self.at(D(2026, 12, 25, 17))
        self.assertEqual(see(), (1, "new"))
        self.assertIn("新机房谈妥了", self.asked)

    def test_删了能撤销(self):
        rid = self.new()
        a, b = regular.note(rid, "甲")["note"], regular.note(rid, "乙")["note"]
        got = regular.note_del(rid, a["id"])["note"]
        self.assertEqual([n["text"] for n in regular.view(self.t)[0]["notes"]], ["乙"])
        regular.note_back(rid, got)
        regular.note_back(rid, got)
        self.assertEqual(sorted(n["text"] for n in regular.view(self.t)[0]["notes"]), sorted(["乙", "甲"]))
        self.assertEqual(b["text"], "乙")

    def test_没说记到哪条_只有一条就记它_有几条就问(self):
        self.new()
        self.assertEqual(regular.note("", "一句")["name"], "平台进展")
        self.new(name="人员周报")
        with self.assertRaisesRegex(ValueError, "记到哪一条"):
            regular.note("", "一句")
        self.assertEqual(regular.note("人员周报", "一句")["name"], "人员周报")


class 直接发出(场地):
    def ready(self, **k):
        """先亲手发过一期，再打开直接发出。"""
        rid = self.new(**k)
        self.at(D(2026, 12, 18, 17))
        with self.assertRaisesRegex(ValueError, "先自己看过"):
            regular.set_send(rid, True)
        self.send(rid, D(2026, 12, 18, 17, 30))
        regular.set_send(rid, True)
        self.told.clear()
        return rid

    def test_打开后到点发出_只发一次(self):
        self.ready()
        for m in range(0, 90, 7):
            self.at(D(2026, 12, 25, 17) + dt.timedelta(minutes=m))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.told), 1)
        self.assertIn("已经写好并发出", self.told[0])

    def test_有一点没把握_就留给你看(self):
        for why, setup in {"待补": lambda: setattr(self, "body", "进度【待补：多少】"), "数字在资料里没找到": lambda: setattr(self, "body", "本周完成 987 件"), "没有新的资料": lambda: setattr(self, "mails", [])}.items():
            with self.subTest(why):
                self.setUp()
                self.ready()
                setup()
                self.assertEqual(self.at(D(2026, 12, 25, 17)), 1)
                self.assertEqual(self.sent, [])
                self.assertEqual(len(self.told), 1)

    def test_改了发给谁或写什么_自动关掉(self):
        for k in ({"to": ["b@test.cn"]}, {"cc": ["c@test.cn"]}, {"about": "另一件事"}, {"ask": "写长一点"}):
            with self.subTest(k):
                self.setUp()
                rid = self.ready()
                self.t = D(2026, 12, 21, 9)
                regular.save(dict(self.cfg["regulars"][0], **k), rid)
                self.at(D(2026, 12, 25, 17))
                self.assertEqual(self.sent, [])
        self.setUp()                                                      # 只改时间、名字的，不影响
        rid = self.ready()
        self.t = D(2026, 12, 21, 9)
        regular.save(dict(self.cfg["regulars"][0], time="18:00"), rid)
        self.at(D(2026, 12, 25, 18))
        self.assertEqual(len(self.sent), 1)

    def test_总开关关了_停用了_到上限了_都不发(self):
        from mailbot import autorules
        for name, off in {"总开关": lambda rid: self.cfg.update(allow_auto_send=False), "写的时候刚关掉": None, "上限": lambda rid: self.full()}.items():
            with self.subTest(name):
                self.setUp()
                rid = self.ready()
                if off:
                    off(rid)
                else:
                    real = newmail.save
                    p = mock.patch.object(newmail, "save", lambda d: (regular.set_send(rid, False), real(d))[1])
                    p.start()
                    self.addCleanup(p.stop)
                self.at(D(2026, 12, 25, 17))
                self.assertEqual(self.sent, [])
        self.assertTrue(autorules.SEND_MAX > 0)

    def full(self):
        from mailbot import autorules
        with engine._lock:
            st = engine.load_state()
            st["auto_sent"] = {"day": "2026-12-25", "n": autorules.SEND_MAX}
            engine.save_state(st)

    def test_草稿的收件人对不上_不发(self):
        self.ready()
        with mock.patch("mailbot.mail.draft_info", lambda did: {"to": ["别人@test.cn"], "cc": []}):
            self.at(D(2026, 12, 25, 17))
        self.assertEqual(self.sent, [])

    def test_发的时候出错_不说没发(self):
        self.ready()
        with mock.patch("mailbot.mail.send_confirmed_draft", side_effect=RuntimeError("断了")):
            self.at(D(2026, 12, 25, 17))
        self.assertIn("不确定发出去没有", self.told[0])
        self.assertEqual(self.at(D(2026, 12, 25, 18)), 0, "说不准发没发的，不能再发一遍")

    def test_删掉再撤销_直接发出要重新打开(self):
        rid = self.ready()
        u = regular.delete(rid)["undo"]
        self.assertEqual(self.cfg["regulars"], [])
        regular.restore(u)
        regular.restore(u)
        self.assertEqual(len(self.cfg["regulars"]), 1)
        self.assertEqual(len(self.runs(rid)), 1, "写过的也一起回来")
        self.at(D(2026, 12, 25, 17))
        self.assertEqual(self.sent, [])


class 听懂时间(unittest.TestCase):
    def test_各种说法(self):
        P = regular.parse_when
        for t, want in {"每周五下午五点发进展": ("week", [4], 1, "17:00"), "每个工作日早上8点半": ("week", [0, 1, 2, 3, 4], 1, "08:30"), "每周一、周四 9:15": ("week", [0, 3], 1, "09:15"),
                        "每两周的周三上午十点": ("week", [2], 2, "10:00"), "隔周周五": ("week", [4], 2, ""), "每天晚上8点": ("week", list(range(7)), 1, "20:00"), "每周日中午12点": ("week", [6], 1, "12:00"),
                        "every Friday at 5pm": ("week", [4], 1, "17:00")}.items():
            x = P(t)
            self.assertEqual((x["every"], x["days"], x["gap"], x["time"]), want, t)
        for t, day in {"每月最后一天下午3点": 0, "每个月15号": 15, "每月五号上午": 5, "月底发月报": 0}.items():
            x = P(t)
            self.assertEqual((x["every"], x["day"]), ("month", day), t)
        for t in ("周五前反馈", "明天下午三点开会", "这周把方案发我", "上周的进展怎么样", ""):
            self.assertEqual(P(t), {}, t)

    def test_说的和设的对得上(self):
        for d in ([4], [0, 1, 2, 3, 4], [0, 3], list(range(7))):
            for gap in (1, 2) if len(d) < 5 else (1,):
                r = {"every": "week", "days": d, "gap": gap, "time": "17:00"}
                x = regular.parse_when(regular.words(r))
                self.assertEqual((x["days"], x["gap"], x["time"]), (d, gap, "17:00"), regular.words(r))
        for day in (0, 1, 15, 31):
            r = {"every": "month", "day": day, "time": "09:00"}
            self.assertEqual(regular.parse_when(regular.words(r)), r, regular.words(r))


class 主题和数字(unittest.TestCase):
    def test_主题只换日期期数(self):
        N = regular.next_subject
        was, now = "2026-12-20T20:00:00", D(2026, 12, 27, 20)
        for a, b in {"平台进展12.20": "平台进展12.27", "平台进展 2026-12-20": "平台进展 2026-12-27", "平台进展（12月20日）": "平台进展（12月27日）", "平台进展-1220": "平台进展-1227", "平台进展20261220": "平台进展20261227",
                     "第51周工作进展": "第52周工作进展", "项目简报第8期": "项目简报第9期", "转发：平台进展12.20": "平台进展12.27", "平台 V2.10 进展": "平台 V2.10 进展", "5G 完成 98.5% 进展": "5G 完成 98.5% 进展", "平台进展": "平台进展"}.items():
            self.assertEqual(N(a, was, now), b, a)
        self.assertEqual(N("11月经营月报", "2026-12-02T09:00:00", D(2027, 1, 3, 9)), "12月经营月报")
        self.assertEqual(N("12月经营月报", "2027-01-02T09:00:00", D(2027, 2, 3, 9)), "1月经营月报")
        self.assertEqual(N("平台进展12.27", "2026-12-27T20:00:00", D(2027, 1, 3, 20)), "平台进展1.3")

    def test_资料里没有的数字能查出来(self):
        F = regular._facts_ok
        self.assertEqual(F("完成 **1,234** 件，还差【待补：多少】", "一共 1234 件"), [])
        self.assertEqual(F("完成 88 件", "完成 77 件"), ["88"])
        self.assertEqual(F("12月20日完成 77 件", "完成 77 件"), [])
        self.assertTrue(markup.plain("**粗**") == "粗")


if __name__ == "__main__":
    unittest.main()
