"""属性测试：把修过的每一类问题写成「无论数据怎样都必须成立」的规律，用大量随机数据去找反例。

随机种子固定，结果可以重现；失败时会打印出反例。全部用虚构数据，不联网、不碰你的邮箱和设置。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_core as core
from mailbot import analyzer, boards, briefing, dates, defaults, engine, imapbox, learn, llm, mail, mailhtml, manual, osutil, outlook, outwin, quote, splitter, waits

REF = dt.datetime(2026, 12, 16, 10)          # 周三
TMP = core.TMP
setUpModule = core.setUpModule


def iso(d):
    return d.isoformat(timespec="seconds")


class FakeBox:
    """假邮箱：按 Outlook 的样子工作——邮件按时间倒序排，可以随时「补下载」旧邮件。"""

    def __init__(self):
        self.m = {}

    def add(self, i, t, **k):
        self.m[str(i)] = dict({"id": str(i), "time": iso(t), "subject": f"事项{i}", "sender": "a@test.cn", "sender_name": "甲", "conversation": f"c{i}",
                               "to": ["me@test.cn"], "cc": [], "attachments": [], "body": "请于明天前反馈", "replied": False, "forwarded": False}, **k)

    def order(self):
        return sorted(self.m.values(), key=lambda x: x["time"], reverse=True)

    def recent_ids(self, folder, n, start=1):
        return [m["id"] for m in self.order()[start - 1:start - 1 + n]] if "inbox" in folder else []

    def fetch(self, folder, a, b, *k, **kw):
        return [dict(m) for m in self.order()[a - 1:b]] if "inbox" in folder else []


class 不漏邮件(unittest.TestCase):
    def test_编号比对_任意到达顺序都不漏不重(self):
        rnd = random.Random(1)
        for case in range(300):
            box, known, seen = FakeBox(), {}, []
            outlook._OLD.clear()
            now = dt.datetime.now()
            with mock.patch.object(outlook, "recent_ids", box.recent_ids), mock.patch.object(outlook, "_fetch_range", box.fetch):
                for step in range(rnd.randint(1, 5)):
                    for _ in range(rnd.choice([0, 1, 3, 60, 130])):      # 每次随机到几封，时间随机落在过去 9 天里
                        box.add(len(box.m) + 1, now - dt.timedelta(hours=rnd.uniform(0, 216)))
                    got = [m for b in outlook.iter_new("inbox", known, 7, batch=rnd.choice([7, 50])) for m in b]
                    seen += [m["id"] for m in got]
                    known.update({m["id"]: m["time"] for m in got})
            want = sorted(i for i, m in box.m.items() if m["time"] > iso(now - dt.timedelta(days=7)) )
            self.assertEqual(len(seen), len(set(seen)), f"第 {case} 组有邮件读了两次")
            self.assertEqual(sorted(seen), want, f"第 {case} 组漏了邮件")

    def test_IMAP_晚进收件箱的也不漏(self):
        rnd = random.Random(2)
        with mock.patch.object(imapbox, "_sync", lambda c, w, days: {r[0] for r in imapbox._db().execute("SELECT uid FROM msgs WHERE uid IS NOT NULL")}), \
                mock.patch.object(imapbox, "_Session", mock.MagicMock()):
            now, known, seen = dt.datetime.now(), {}, []
            with imapbox._DB() as d:
                d.execute("DELETE FROM msgs")
            for step in range(6):
                with imapbox._DB() as d:
                    for _ in range(rnd.randint(1, 30)):
                        d.execute("INSERT INTO msgs(folder, uid, mid, time, subject, rto, rcc, atts, body) VALUES('inbox', ?, ?, ?, 's', '[]', '[]', '[]', 'x')",
                                  (rnd.randint(1, 10**9), str(rnd.random()), iso(now - dt.timedelta(hours=rnd.uniform(0, 160)))))
                got = [m for b in imapbox.iter_new("inbox", known, 7) for m in b]
                seen += [m["id"] for m in got]
                known.update({m["id"]: m["time"] for m in got})
            with imapbox._DB() as d:
                want = sorted(str(r[0]) for r in d.execute("SELECT id FROM msgs"))
        self.assertEqual(sorted(seen), want)

    def scan(self, box, st=None):
        if st is not None:
            engine.save_state(st)
        cfg = dict(core.CFG, setup_done=True, sent_folder_id=1, scan_days=30, ai={"enabled": False})
        with mock.patch.object(outlook, "recent_ids", box.recent_ids), mock.patch.object(outlook, "_fetch_range", box.fetch), \
                mock.patch.object(mail, "backend", lambda *a: outlook), mock.patch.object(engine, "load_config", lambda: defaults.fill_defaults(json.loads(json.dumps(cfg)))), \
                mock.patch.object(engine, "ai_conf", lambda c=None: {"enabled": False}), mock.patch.object(engine, "sync_status", lambda *a, **k: None), \
                mock.patch.object(engine, "notify_new", lambda *a: None), mock.patch.object(engine, "daily_backup", lambda: None), \
                mock.patch.object(engine, "refresh_style", lambda: None), mock.patch.object(outlook, "message_flags", lambda ids: {}), \
                mock.patch.object(outlook, "set_category", lambda *a: None), mock.patch.object(outlook, "create_event", lambda *a, **k: "1"):
            return engine.scan(), engine.load_state()

    def test_扫描_刚晚到的照常进待办_以前漏掉的先进补收(self):
        now = dt.datetime.now()
        box = FakeBox()
        box.add(1, now - dt.timedelta(hours=1))
        r, st = self.scan(box, {"last_scan": iso(now - dt.timedelta(hours=1)), "messages": {}, "todos": {}, "drafts": [], "briefings": {}})
        box.add(2, now - dt.timedelta(hours=9))                # 晚到 9 小时：旧做法只回看 6 小时，会漏
        box.add(3, now - dt.timedelta(days=10))                # 十天前漏掉的
        with mock.patch.object(engine, "_TRIED", set()):
            st["audit_day"] = ""
            r, st = self.scan(box, st)
        self.assertEqual({m for t in st["todos"].values() for m in t["msg_ids"]}, {"1", "2"})
        self.assertEqual([x["id"] for x in engine.late_list(st)], ["3"])
        self.assertEqual(engine.late_decide(["3"], True), 1)
        st = engine.load_state()
        self.assertEqual({m for t in st["todos"].values() for m in t["msg_ids"]}, {"1", "2", "3"})
        self.assertEqual(engine.late_list(st), [])

    def test_读不到正文的邮件_先收下并提醒_能读了自动补上(self):
        now, why = dt.datetime.now(), "数字签名邮件包含回执要求"
        box = FakeBox()
        box.add(1, now - dt.timedelta(hours=1), subject="合同会签", body=outwin.unread_text(why), unreadable=why)
        r, st = self.scan(box, {"last_scan": iso(now - dt.timedelta(hours=2)), "messages": {}, "todos": {}, "drafts": [], "briefings": {}})
        rec = st["messages"]["1"]
        self.assertEqual((rec["subject"], rec["unreadable"]), ("合同会签", why))
        self.assertIn(why, rec["snippet"])
        self.assertEqual([n["go"]["mid"] for n in st["notices"] if "读不到正文" in n["text"]], ["1"])
        with mock.patch.object(engine, "_TRIED", set()):
            r, st = self.scan(box, st)                          # 还读不到：不重复收、不重复提醒
            self.assertEqual((len(st["messages"]), len([n for n in st["notices"] if "读不到正文" in n["text"]])), (1, 1))
            box.add(1, now - dt.timedelta(hours=1), subject="合同会签", body="请于明天前反馈合同意见")
            r, st = self.scan(box, st)
        rec = st["messages"]["1"]
        self.assertNotIn("unreadable", rec)
        self.assertIn("合同意见", rec["snippet"])
        self.assertEqual([t["msg_ids"] for t in st["todos"].values()], [["1"]])

    def test_Mac_一封读不了_同批的照常_这封也收下(self):
        rnd = random.Random(5)
        for case in range(60):
            n = rnd.randint(1, 40)
            bad = set(rnd.sample(range(1, n + 1), rnd.randint(0, min(n, 3))))

            def part(f, a, b, *k, **kw):
                if bad & set(range(a, b + 1)):
                    raise RuntimeError("AppleScript 出错: 坏了一封。")
                return [{"id": str(i), "time": iso(REF)} for i in range(a, b + 1)]
            with mock.patch.object(outlook, "_fetch_part", part), mock.patch.object(outlook, "recent_ids", lambda f, k, s=1: [str(i) for i in range(s, min(s + k, n + 1))]), \
                    mock.patch.object(outlook, "_time_of", lambda *a: iso(REF)):
                got = outlook._fetch_range("x", 1, n, 100)
            self.assertEqual([m["id"] for m in got], [str(i) for i in range(1, n + 1)])
            self.assertEqual({int(m["id"]) for m in got if m.get("unreadable")}, bad)
        with mock.patch.object(outlook, "_fetch_part", side_effect=RuntimeError("断开")), mock.patch.object(outlook, "recent_ids", side_effect=RuntimeError("断开")), \
                self.assertRaises(RuntimeError):
            outlook._fetch_range("x", 1, 9, 100)
        with mock.patch.object(outlook, "_fetch_part", side_effect=RuntimeError("全坏")), mock.patch.object(outlook, "recent_ids", lambda f, k, s=1: ["1"] * k), \
                mock.patch.object(outlook, "_time_of", lambda *a: iso(REF)), self.assertRaises(RuntimeError):
            outlook._fetch_range("x", 1, 9, 100)
        F, R = "\x1f", "\x1e"
        ok = F.join(["1", "2026-12-16T10:00:00", "好的", "甲", "A@x.cn", "", "", "", "true,false,false", "c", "正文"])
        no = F.join(["2", "2026-12-16T09:00:00", "坏的", "", "", "", "", "", "false,false,false,bad", "", "取不到会话"])
        a, b = outlook._parse(ok + R + no)
        self.assertEqual((a["body"], "unreadable" in a, b["subject"], b["unreadable"]), ("正文", False, "坏的", "取不到会话"))

    def test_读到一半断开_已读到的照常处理完_下次接着读(self):
        now, box, made = dt.datetime.now(), FakeBox(), []
        for k in range(1, 81):
            box.add(k, now - dt.timedelta(hours=k))
        real, n = box.fetch, []

        def fetch(*a, **k):
            n.append(1)
            if len(n) == 2:
                raise RuntimeError("Outlook 正忙")
            return real(*a, **k)
        old = {"last_scan": iso(now - dt.timedelta(hours=100)), "messages": {}, "todos": {}, "drafts": [], "briefings": {}}
        notify = lambda ids: made.extend(ids)
        box.fetch = fetch
        with mock.patch.object(engine, "_TRIED", set()), self.assertRaisesRegex(RuntimeError, "正忙"):
            engine.save_state(old)
            cfg = dict(core.CFG, setup_done=True, sent_folder_id=1, scan_days=30, ai={"enabled": False})
            with mock.patch.object(outlook, "recent_ids", box.recent_ids), mock.patch.object(outlook, "_fetch_range", box.fetch), mock.patch.object(mail, "backend", lambda *a: outlook), \
                    mock.patch.object(engine, "load_config", lambda: defaults.fill_defaults(json.loads(json.dumps(cfg)))), mock.patch.object(engine, "sync_status", lambda *a, **k: None), \
                    mock.patch.object(engine, "notify_new", notify), mock.patch.object(engine, "daily_backup", lambda: None), mock.patch.object(engine, "refresh_style", lambda: None), \
                    mock.patch.object(outlook, "message_flags", lambda ids: {}), mock.patch.object(outlook, "set_category", lambda *a: None), mock.patch.object(outlook, "create_event", lambda *a, **k: "1"):
                engine.scan()
        st = engine.load_state()
        self.assertEqual((len(st["messages"]), st["last_scan"]), (50, old["last_scan"]))      # 没读完，不算扫过
        self.assertEqual(len(made), len(st["todos"]))                                          # 前一批的收尾没有漏做
        box.fetch = real
        self.assertEqual(len(self.scan(box)[1]["messages"]), 80)

    def test_诊断信息_不带出私人内容(self):
        from mailbot import diag
        engine.save_state({"v": 2, "messages": {"1": {"subject": "回复: 明年的报价方案", "sender_name": "林小满"}}, "todos": {"a": {"title": "核对合同金额", "status": "open", "msg_ids": ["1"]}}})
        cfg = {"my_name": "周一鸣", "account": "me@corp.cn", "directory": [{"name": "陈大文", "email": "c@corp.cn"}], "groups": [], "mail": {"kind": "imap", "password": "p-secret-1"},
               "ai": {"enabled": True, "models": [{"api_key": "sk-" + "abcdefgh12345678"}]}}
        log = ["转发「明年的报价方案」给陈大文 c@corp.cn，附件 报价明细.xlsx", "周一鸣 核对合同金额", "出错 sk-" + "abcdefgh12345678", os.path.expanduser("~") + "/x", "同步完成"]
        with mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(diag, "_log", lambda *a: log):
            t = diag.text()
        for x in ("报价", "陈大文", "周一鸣", "林小满", "corp.cn", "合同", "sk-abc", "p-secret", os.path.expanduser("~")):
            self.assertNotIn(x, t)
        self.assertIn("同步完成", t)
        self.assertIn(engine.__name__ and "MindDesk ", t)

    def test_后台崩了_日志里查得到原因(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code = ("import sys, os, threading; sys.path.insert(0, sys.argv[1])\nfrom mailbot import engine, diag\nengine.DATA = sys.argv[2]\ndiag.watch()\n"
                    "def boom(): raise RuntimeError('线程里坏了')\nt = threading.Thread(target=boom); t.start(); t.join()\nimport faulthandler; assert faulthandler.is_enabled(); faulthandler.dump_traceback(diag._crash['f'])")
            r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            self.assertEqual(r.returncode, 0)                    # 不真的弄崩：系统会弹「意外退出」的窗口
            read = lambda n: open(os.path.join(d, n), encoding="utf-8", errors="replace").read()
            self.assertIn("线程里坏了", read("run.log"))
            self.assertIn("most recent call first", read("crash.log"))

    def test_诊断_能看出是电脑还是杀毒软件的原因(self):
        from mailbot import osutil, wincheck
        got = {"memory": {"total": 8, "free": 0.4, "boot": "20261220"}, "disk": 3, "guards": ["360 安全卫士", "火绒"], "antivirus": ["火绒（开着）"],
               "busy": [("360tray", 45, 300), ("OUTLOOK", 5, 900)], "events": ([("12-21 15:30", "卡死", ""), ("12-20 09:00", "崩溃", "abc.dll")], "")}
        t = "\n".join(wincheck.judge(got, {"size": 30e9, "cached": False, "addins": ["x"] * 9}, {"_flag": {"max": 9}}, True))
        for x in ("卡死过 1 次", "abc.dll", "内存快用完", "磁盘只剩", "360 安全卫士） 正占着 45%", "好几个杀毒", "30 GB", "缓存模式", "9 个加载项", "最慢 9 秒", "分类标签"):
            self.assertIn(x, t)
        ok = {"memory": {"total": 16, "free": 8, "boot": ""}, "disk": 100, "guards": ["Windows 自带的 Defender"], "busy": [("a", 3, 10)], "events": ([], "")}
        self.assertEqual(wincheck.judge(ok, {"size": 1e9, "cached": True, "addins": []}, {}), [])         # 没问题就不乱猜
        self.assertIn("火绒（开着）", "\n".join(wincheck.lines(got, {})))
        self.assertIn("没权限", "\n".join(wincheck.lines({}, {"antivirus": "没权限"})))                    # 查不到：写明，不报错
        self.assertEqual(wincheck.guards({"hipstray.exe", "word.exe"}), ["火绒"])
        if osutil.WIN:                                                                                     # 真的 Windows 上：至少查得到内存、程序占用和系统记录
            got, err = wincheck.collect(60)
            self.assertTrue({"memory", "busy", "events", "disk"} <= set(got), err)
            self.assertGreater(got["memory"]["total"], 0.5)
            wincheck.lines(got, err)

    def test_诊断信息_近几天的报错都在_重复的合并(self):
        from mailbot import diag
        t = lambda d, s: f"[{dt.datetime.now() - dt.timedelta(days=d):%Y-%m-%d %H:%M:%S}] {s}"
        run = [t(20, "扫描出错：太早的"), t(3, "扫描出错：Traceback"), "  File x", "RuntimeError: 原因甲", t(2, "Outlook 操作慢：_a 用了 8 秒"), t(1, "Outlook 操作慢：_a 用了 9 秒"), t(0, "新邮件 1 封")]
        with mock.patch.object(diag, "_log", lambda n, name="run.log", size=0: run if name == "run.log" else []):
            got = diag._errors()
        self.assertEqual([x[22:] if x.startswith("[") else x for x in got], ["扫描出错：Traceback", "  File x", "RuntimeError: 原因甲", "Outlook 操作慢：_a 用了 9 秒（7 天内共 2 次）"])

    def test_分类标签默认关_老设置只关一次(self):
        self.assertFalse(defaults.fill_defaults({})["outlook_categories"])
        old = defaults.fill_defaults({"outlook_categories": True})
        self.assertFalse(old["outlook_categories"])
        old["outlook_categories"] = True                          # 自己又打开了：以后不再动
        self.assertTrue(defaults.fill_defaults(old)["outlook_categories"])

    def test_关掉分类标签_能把以前打的清掉(self):
        import time
        off, cfg = [], {"outlook_categories": True, "category_todo": "待办", "category_forward": "待转达"}
        engine.save_state({"v": 2, "messages": {}, "todos": {"a": {"msg_ids": ["1", "2"]}, "b": {"msg_ids": ["2"]}, "c": {"manual": True}}})
        with mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(mail, "set_category", lambda i, c, on=True: off.append((i, c, on)), create=True):
            with self.assertRaises(ValueError):                                    # 开着的时候不清
                engine.clear_labels()
            cfg["outlook_categories"] = False
            engine.clear_labels()
            for _ in range(300):
                if not engine.LABELS["running"]:
                    break
                time.sleep(0.01)
        self.assertEqual(sorted(off), [(i, c, False) for i in "12" for c in ("待办", "待转达")])

    def test_待办进不进日历由你定_关了也能单条加(self):
        from mailbot import manual
        self.assertFalse(defaults.fill_defaults({"calendar_sync": False})["meeting_sync"])      # 以前关着的，拆成两个以后都还是关
        self.assertTrue(defaults.fill_defaults({})["meeting_sync"])
        self.assertTrue(defaults.fill_defaults({"calendar_sync": False, "meeting_sync": True})["meeting_sync"])
        made, soon = [], iso(dt.datetime.now() + dt.timedelta(days=2))
        cfg = {"calendar_sync": False, "calendar_id": 1, "account": "me@test.cn"}
        T = lambda **k: dict({"id": "t", "title": "交报告", "status": "open", "deadline": soon, "manual": True, "msg_ids": []}, **k)
        box = mock.Mock(create_event=lambda *a: made.append(a) or 77)
        with mock.patch.object(mail, "backend", lambda *a: box), mock.patch.object(engine, "load_config", lambda: cfg):
            engine.save_state({"v": 2, "messages": {}, "todos": {"t": T(), "old": T(id="old", deadline="2020-01-01T10:00:00"), "no": T(id="no", deadline=None)}})
            manual._calendar(T(), cfg)
            self.assertEqual(made, [])                                                          # 关了：不自动写
            manual.to_calendar("t"), manual.to_calendar("t")
            self.assertEqual((len(made), engine.load_state()["todos"]["t"]["event_id"]), (1, "77"))      # 点两次只建一条
            manual._calendar_follow(engine.load_state()["todos"]["t"], cfg, True)
            self.assertTrue(box.set_event_time.called and box.set_event_subject.called)         # 关着也照样跟着变
            for i, why in (("old", "已经过了"), ("no", "截止时间"), ("x", "找不到")):
                with self.assertRaisesRegex(ValueError, why):
                    manual.to_calendar(i)
            self.assertEqual(len(made), 1)

    def test_页面发来的内容不对_不会存进去把页面弄坏(self):
        from mailbot import waits, web
        for bad in ([], "x", None, {"title": ["a"]}, {"key": {"a": 1}}, {"text": True}):
            with self.assertRaises(ValueError):
                web._tidy("/api/x", bad)
        self.assertEqual(web._tidy("/api/x", {"id": 5, "text": None}), {"id": "5", "text": None})
        with mock.patch.object(engine, "load_config", lambda: {"ai": {}, "groups": [], "my_name": "甲"}), mock.patch.object(engine, "save_config", side_effect=AssertionError("不该保存")):
            for bad in ({"ai": []}, {"ai": None}, {"ai": "x"}):
                with self.assertRaisesRegex(ValueError, "没有保存"):
                    web._p_config(dict(bad, my_name="甲"))
        for f in (lambda: waits.set_deadline("1", "乱写"), lambda: waits.set_status("1", "乱写"), lambda: engine.set_todo_status("1", "乱写"), lambda: engine.put_edit("cmp:1", "乱写")):
            self.assertRaises(ValueError, f)
        with mock.patch.object(engine, "log"):
            self.assertIn("没有做成", web._oops("/x", AttributeError("'str' object has no attribute 'get'")))
            self.assertEqual(web._oops("/x", ValueError("姓名不能空着")), "姓名不能空着")

    def test_更新时有文件正被占用_程序原样留着(self):
        import tempfile
        from mailbot import osutil, update
        with tempfile.TemporaryDirectory() as d:
            def make(root, v):
                for n in ("a.txt", "mailbot/x.py", "z.txt"):
                    p = os.path.join(root, n)
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "w") as f:
                        f.write(v)
            see = lambda root: {n: open(os.path.join(root, n)).read() for n in ("a.txt", "mailbot/x.py", "z.txt")}
            app, new = os.path.join(d, "app"), os.path.join(d, "new")
            make(app, "旧"), make(new, "新")
            real = osutil.replace

            def busy(a, b):
                if a.endswith("mailbot"):
                    raise PermissionError("被占用")
                return real(a, b)
            with mock.patch.object(engine, "ROOT", app), mock.patch.object(engine, "DATA", os.path.join(d, "data")):
                with mock.patch.object(osutil, "replace", busy), self.assertRaises(PermissionError):
                    update._replace(new)
                self.assertEqual(set(see(app).values()), {"旧"})
                make(new, "新")
                bak = update._replace(new)
                self.assertEqual((set(see(app).values()), set(see(bak).values())), ({"新"}, {"旧"}))
                self.assertEqual(sorted(os.listdir(app)), ["a.txt", "mailbot", "z.txt"])

    def test_不着急的核对和补历史_不影响你用电脑(self):
        import time
        from mailbot import kb, library, mail, osutil, web, wincheck
        cfg, here, clock, now = {"sync_minutes": 30, "setup_done": True}, [False], [10_000.0], {}
        first = {"a": {"inbox": (1, 0, "t1"), "sent": (5, 0, "t1")}}
        with mock.patch.object(engine, "_STATUS", {"at": 10_000.0, "marks": first, "since": 0.0, "owed": False}), mock.patch.object(mail, "in_use", lambda: here[0]), \
                mock.patch.object(mail, "tells", lambda: True), mock.patch.object(engine, "_marks", lambda c: now), mock.patch.object(time, "time", lambda: clock[0]):
            def seen(sec, inbox="t1", sent="t1"):
                clock[0] = 10_000 + sec
                now.update(a={"inbox": (1, 0, inbox), "sent": (5, 0, sent)})
                return engine.touched(cfg)
            self.assertEqual([seen(60), seen(3000)], [False, False])                   # 没人动过：不核对
            self.assertTrue(seen(60, sent="t2"))                                       # 刚发了信：马上核对，不等半小时
            self.assertEqual([seen(100, inbox="t2"), seen(301, inbox="t2")], [False, True])      # 收件箱有变动：最多五分钟
            seen(302)
            here[0] = True                                                             # 正在用 Outlook：等你停下来，但不会一直等
            self.assertEqual([seen(400, sent="t2"), seen(900, sent="t2"), seen(1001, sent="t2")], [False, False, True])
        ran = []
        with mock.patch.object(web, "_bg", ran.append), mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(mail, "outlook_running", lambda: True), \
                mock.patch.object(mail, "blocked", lambda: False), mock.patch.object(library, "left", lambda c=None: True), mock.patch.dict(web._HISTORY, {"next": 0}), \
                mock.patch.dict(engine.SCAN_STATUS, {"running": False}), mock.patch.object(osutil, "away", lambda: not here[0]):
            web._history()
            self.assertEqual(ran, [])                                                  # 人在：不补
            here[0] = False
            web._history(), web._history()
            self.assertEqual(len(ran), 1)                                              # 人走了才补，不反复起
        with mock.patch.object(osutil, "away", lambda: False):
            with mock.patch.object(mail, "kind", lambda c=None: "outlook"), self.assertRaises(mail.Later):
                mail.only_away()
            with mock.patch.object(mail, "kind", lambda c=None: "imap"):
                mail.only_away()                                                       # 不经过 Outlook 的不用等
        with mock.patch.object(mail, "read_body", side_effect=mail.Later("回来了")), self.assertRaises(mail.Later):
            kb._read_text({"id": "1", "body": "半截"})                                  # 停下的不能当成读到了
        done = []
        with mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(library, "_fill_box", side_effect=mail.Later("回来了")), \
                mock.patch.object(library, "enrich", lambda: done.append(1)), mock.patch.object(engine, "log", lambda s: done.append(s)):
            library._background()
        self.assertEqual(done, [1])                                                    # 历史先不补，已经收下的照常整理，也不当成出错
        self.assertIn("占运行时间的 20%", "\n".join(wincheck.judge({}, {}, {}, False, (0.2, "message_states", 7200))))
        self.assertEqual(wincheck.judge({}, {}, {}, False, (0.01, "_heads", 7200)), [])

    def test_历史邮件先收列表就能搜到_问到时读全文(self):
        import sqlite3
        import tempfile
        from mailbot import accounts, kb, library, mail
        cfg = {"account": "me@x.com", "my_name": "小明", "setup_done": True, "sent_folder_id": 2, "directory": [], "groups": [], "ai": {}}
        asked, use, read = [], [False], []
        light = lambda i, t, s, **k: dict({"id": i, "time": t.isoformat(timespec="seconds"), "subject": s, "sender_name": "王工", "sender": "w@x.com", "to": ["me@x.com"], "cc": [], "attachments": [],
                                           "conversation": "", "body": "开头一段", "partial": True}, **k)

        def outline(folder, since, until):
            asked.append((folder, since))
            use[0] = len(asked) == 5                                                   # 取到一半你去用 Outlook 了
            t = since + (until - since) / 2
            if len(asked) == 1:
                return [light("1", t, "设备验收安排"), light("2", t, "项目例会纪要"), light("9", t, "已经有全文的")]
            return [light("3", t, "给客户的方案", to=[], to_names=["李雷", "小明"])] if folder == "sent" and "3" not in read else []

        def fill(ms, size=3000):
            read.extend(m["id"] for m in ms)
            return [dict(m, body="完整的正文，验收在三号楼", attachments=["清单.xlsx"], partial=False) for m in ms]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(library, "DB", os.path.join(d, "l.db")), mock.patch.object(library, "_ready", False), \
                mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(accounts, "each", lambda c=None, **k: [cfg]), mock.patch.object(accounts, "many", lambda c=None: False), \
                mock.patch.object(accounts, "routed", lambda c=None: False), mock.patch.object(accounts, "tag", lambda b, c: ""), mock.patch.object(mail, "kind", lambda c=None: "outlook"), \
                mock.patch.object(mail, "outline", outline), mock.patch.object(mail, "in_use", lambda: use[0]), mock.patch.object(mail, "fill", fill), \
                mock.patch.object(mail, "read_body", lambda i, n=0: "完整的纪要"), mock.patch.object(library.time, "sleep", lambda s: None), mock.patch.object(engine, "log", lambda s: None):
            engine.save_state({"v": 2, "messages": {}, "todos": {}})
            library.add([dict(light("9", engine.now(), "已经有全文的"), body="全文在这", source="scan")])
            library.outline()
            self.assertEqual(len(asked), 5)
            self.assertTrue(library.outline_left())
            use[0] = False
            library.outline()
            self.assertFalse(library.outline_left())
            self.assertEqual(len({x for x in asked}), len(asked))                       # 接着取，不从头来
            self.assertEqual({f for f, _ in asked}, {"inbox", "sent"})
            self.assertEqual([x["id"] for x in library.search("设备验收")], ["1"])         # 马上能搜到
            self.assertEqual(library.search("给客户的方案")[0]["to"], ["李雷"])
            self.assertEqual(library.get("9")["body"], "全文在这")                       # 有全文的不会被盖掉
            self.assertEqual((library._times().keys(), library.have(["1", "9"]), library.stats()["pending"]), ({"9"}, {"9"}, 1))     # 全文还要补，AI 不整理半截的
            self.assertEqual(kb.get_doc("minutes", "2")["text"], "完整的纪要")            # 纪要打开时读全文
            self.assertNotIn("partial", engine.load_state()["kb_notes"]["2"])
            read.clear()
            library.complete(["1", "9"])
            self.assertEqual((read, library.get("1")["attachments"], [x["id"] for x in library.search("三号楼")]), (["1"], ["清单.xlsx"], ["1"]))
            library.complete(["1"])
            self.assertEqual(read, ["1"])                                               # 读过一次就存下来

    def test_更新在后台做_慢了会停_重复点接着看进度(self):
        import threading
        import time
        from mailbot import update
        go, ran, after = threading.Event(), [], []
        wait = lambda s: [time.sleep(0.01) for _ in range(300) if update.JOB["state"] != s]
        with mock.patch.object(update, "install", lambda tag: (ran.append(tag), go.wait(5))):
            update.start("v9", lambda: after.append(1)), update.start("v9", lambda: after.append(1))
            self.assertEqual((update.JOB["state"], len(ran)), ("run", 1))                # 点两次只更新一次，也不报错
            go.set(), wait("done")
        time.sleep(0.05)
        self.assertEqual(after, [1])
        with mock.patch.object(update, "install", mock.Mock(side_effect=ValueError("网络太慢"))):
            update.start("v9", lambda: after.append(2)), wait("fail")
        self.assertEqual((update.JOB["error"], after), ("网络太慢", [1]))                  # 没成功：说明原因，不重启
        update.JOB.update(state="", error="")
        r = mock.MagicMock()
        r.__enter__.return_value = r
        r.geturl.return_value = "https://github.com/x"
        r.read1.side_effect = lambda n: time.sleep(0.02) or b"1"                         # 一直有数据但永远下不完
        with mock.patch.object(update.urllib.request, "urlopen", lambda *a, **k: r), self.assertRaises(TimeoutError):
            update._get("https://github.com/x", wait=0.2)
        with mock.patch.object(update.time, "monotonic", mock.Mock(side_effect=[0, 60])):
            update._progress(1000)(250)
        self.assertEqual((update.JOB["text"], update.JOB["pct"]), ("正在下载 25%，大约还要 3 分钟", 25))
        update.JOB.update(state="", text="", pct=None)
        self.assertEqual(update._need(b"a>=1\r\nb\r\n"), update._need(b"# x\na>=1\nb\n"))

    def test_更新下载断了接着下_连不上就换地址_收坏了不装(self):
        import hashlib
        import http.client
        import urllib.error
        from mailbot import update
        data = b"PK" + bytes(range(256)) * 1000                                        # 256 KB
        asked, logs = [], []

        def server(plan, pack=data):
            """plan：每次连接收到多少就断开；None 是收完，异常是连不上。"""
            left = list(plan)

            def urlopen(req, timeout=0):
                at = int((req.get_header("Range") or "bytes=0-")[6:-1])
                kind = {"api.github.com": "接口", "codeload.github.com": "码", "github.com": "包"}[req.host]
                self.assertEqual(req.get_header("Accept") == "application/octet-stream", kind == "接口")
                asked.append((kind, at))
                what = left.pop(0)
                if isinstance(what, Exception):
                    raise what
                at = at if kind != "码" else 0                                          # 源码包的地址不支持接着下
                body, r = [pack[at:] if what is None else pack[at:at + what]], mock.MagicMock()
                r.__enter__.return_value = r
                r.status, r.geturl.return_value = 206 if at else 200, "https://release-assets.githubusercontent.com/x"

                def read1(n):
                    if body[0]:
                        got, body[0] = body[0][:n], body[0][n:]
                        return got
                    if what is not None and kind == "码":
                        raise http.client.IncompleteRead(b"")
                    return b""
                r.read1.side_effect = read1
                return r
            return mock.patch.object(update.urllib.request, "urlopen", urlopen)

        def go(plan, pack=data, **k):
            asked.clear(), logs.clear()
            info = dict({"repo": "a/b", "tag": "v9", "asset": 7, "size": len(data), "sha": hashlib.sha256(data).hexdigest()}, **k)
            with server(plan, pack), mock.patch.object(update, "_genuine", lambda raw, info: raw == data), mock.patch.object(update.time, "sleep", lambda s: None), mock.patch.object(engine, "log", logs.append):
                return update._download(info, lambda n: None)
        self.addCleanup(update.JOB.update, state="", text="", pct=None)
        dns, reset = urllib.error.URLError(__import__("socket").gaierror(11001, "getaddrinfo failed")), ConnectionResetError(10054, "reset")
        self.assertEqual(go([100000, 70000, None]), data)                              # 断两次：从断的地方接着下
        self.assertEqual(asked, [("接口", 0), ("接口", 100000), ("接口", 170000)])
        self.assertEqual(len(logs), 2)
        self.assertEqual(go([dns, None]), data)                                        # 一条不通：马上换下一条，不在原地反复等
        self.assertEqual(asked, [("接口", 0), ("码", 0)])
        self.assertEqual(go([70000, dns, 5000, None]), data)                           # 发布包换了线路，收到的还接着用
        self.assertEqual(asked, [("接口", 0), ("接口", 70000), ("码", 0), ("包", 70000)])
        gone = urllib.error.HTTPError("https://github.com/x", 404, "", {}, None)
        self.assertEqual(go([gone, reset, reset, reset, None]), data)                  # 没有这个文件的线路，第二轮不再试
        self.assertEqual([k for k, _ in asked], ["接口", "码", "包", "码", "包"])
        self.assertEqual(go([None], size=0, sha=""), data)                             # 发布里没有包：照旧下源码包
        self.assertEqual(asked, [("码", 0)])
        go([None], sha="")                                                             # 发布包没有指纹、核对不了：不用它
        self.assertEqual(asked, [("码", 0)])
        for only in ("接口", "码", "包"):                                                # 只要有一条通，就能下到
            self.assertEqual(go([None if k == only else reset for k in ("接口", "码", "包")]), data)
        with self.assertRaisesRegex(ValueError, "找不到服务器的地址.*在网页上查看"):          # 都不行：写明原因和怎么办
            go([reset] * 6 + [dns] * 3)
        self.assertEqual(len(asked), 9)
        self.assertIn("10054", logs[0])
        self.assertIn("api.github.com", logs[0])
        page = b"<html>blocked</html>"                                                 # 公司网络换成了拦截页面：不能当成更新包
        with self.assertRaisesRegex(ValueError, "拦下"):
            go([None] * 3, page, size=0)
        with self.assertRaises(ValueError):
            go([None] * 3, b"x" * len(data))                                          # 核对不上的都不用
        with mock.patch.object(update, "MAX_WAIT", -1), self.assertRaisesRegex(ValueError, "网络太慢"):
            go([reset])

    def test_源码包逐个文件核对_改过一个字都不装(self):
        import hashlib
        import io
        import zipfile
        from mailbot import update
        files = {"run.py": b"print(1)\n", "启动.bat": b"@echo\r\n", "mailbot/a.py": b"x = 1\n"}
        mark = lambda d: hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()
        tree = [{"path": p, "type": "blob", "sha": mark(d.replace(b"\r\n", b"\n"))} for p, d in files.items()] + [{"path": "docs/images/a.png", "type": "blob", "sha": "0"}, {"path": "mailbot", "type": "tree", "sha": "1"}]

        def ok(change, **k):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                for p, d in dict(files, **change).items():
                    if d is not None:
                        z.writestr("MindDesk-9/" + p, d)
            with mock.patch.object(update, "_get", lambda url, *a: json.dumps(dict({"tree": tree, "truncated": False}, **k)).encode()):
                return update._genuine(b.getvalue(), {"repo": "a/b", "tag": "v9"})
        self.assertTrue(ok({}))
        for bad in ({"run.py": b"print(2)\n"}, {"mailbot/evil.py": b"1"}, {"mailbot/a.py": None}):      # 改过、多了、少了
            self.assertFalse(ok(bad))
        self.assertFalse(ok({}, truncated=True))
        self.assertFalse(ok({}, tree=[]))

    def test_装好没重启_会写明(self):
        import tempfile
        from mailbot import update
        with tempfile.TemporaryDirectory() as d, mock.patch.object(engine, "ROOT", d):
            os.makedirs(os.path.join(d, "mailbot"))
            for v, want in (("99.0.0", "99.0.0"), (update.__version__, "")):
                with open(os.path.join(d, "mailbot", "__init__.py"), "w") as f:
                    f.write(f'__version__ = "{v}"\n')
                self.assertEqual(update.ready(), want)

    def test_边读边存_不丢不坏_读到的都是完整的一份(self):
        import threading
        engine.save_state({"v": 2, "messages": {}, "todos": {}, "n": 0})
        stop, bad = threading.Event(), []

        def rd():
            last = 0
            while not stop.is_set():
                try:
                    s = engine.load_state()
                    if s["n"] < last or len(s["messages"]) != s["n"]:
                        bad.append((last, s["n"], len(s["messages"])))
                    last = s["n"]
                    s["messages"]["乱改"] = 1                    # 改自己手上这份，不能影响别人
                except Exception as e:
                    bad.append(repr(e))
        ts = [threading.Thread(target=rd) for _ in range(4)]
        [t.start() for t in ts]
        for k in range(1, 80):
            with engine._lock:
                st = engine.load_state()
                st["n"], st["messages"] = k, {str(i): {} for i in range(k)}
                engine.save_state(st)
            self.assertEqual(engine.load_state()["n"], k)         # 存完马上读，必须是新的
        stop.set()
        [t.join() for t in ts]
        self.assertEqual(bad, [])
        self.assertEqual([n for n in os.listdir(os.path.dirname(engine.STATE)) if n.endswith(".tmp")], [])

    def test_IMAP_格式解析不了的邮件也收下(self):
        raw = b"From: =?utf-8?B?5byg5LiJ?= <Zhang@x.cn>\r\nSubject: =?utf-8?B?5ZCI5ZCM?=\r\n\r\n"
        r = {b"UID": b"77", b"BODY[HEADER.FIELDS (FROM)]": raw, b"INTERNALDATE": b"bad"}
        with imapbox._DB() as d:
            d.execute("DELETE FROM msgs")
            imapbox._store_bad(d, "inbox", r, "坏掉的结构")
            m = imapbox._msg(d.execute("SELECT * FROM msgs").fetchone())
            d.execute("DELETE FROM msgs")
        self.assertEqual((m["subject"], m["sender"], m["sender_name"], m["unreadable"]), ("合同", "zhang@x.cn", "张三", "坏掉的结构"))
        self.assertIn("坏掉的结构", m["body"])

    def test_批量完成和撤销(self):
        t = lambda i, s: {"id": i, "kind": "todo", "title": i, "status": s, "msg_ids": [], "done_at": None}
        engine.save_state({"messages": {}, "todos": {i: t(i, s) for i, s in (("a", "open"), ("b", "suspected"), ("c", "done"))}})
        with mock.patch.object(engine, "_after_many", lambda ids: None):
            u = engine.set_many({i: "done" for i in ("a", "b", "c", "没有的")})
            self.assertEqual({x["id"]: x["prev"] for x in u}, {"a": "open", "b": "suspected"})       # 本来就完成的不算
            self.assertEqual({x["status"] for x in engine.load_state()["todos"].values()}, {"done"})
            self.assertEqual(engine.undo_batch({"todos": u}), 2)
        self.assertEqual({i: x["status"] for i, x in engine.load_state()["todos"].items()}, {"a": "open", "b": "suspected", "c": "done"})

    def test_没有新邮件时不再反复触发(self):
        box = FakeBox()
        box.add(1, dt.datetime.now())
        engine.save_state({"messages": {}, "todos": {}})
        look, asked = ["1:1"], []
        ids = lambda *a: asked.append(1) or box.recent_ids(*a)
        with mock.patch.object(outlook, "recent_ids", ids), mock.patch.object(outlook, "glance", lambda f: look[0]), mock.patch.object(mail, "backend", lambda *a: outlook), \
                mock.patch.object(engine, "_TRIED", set()), mock.patch.object(engine, "_GLANCE", {}):
            self.assertEqual([engine.has_new(core.CFG), engine.has_new(core.CFG), len(asked)], [1, 0, 1])     # 没变动：看一眼就够，不再取一周的编号
            box.add(2, dt.datetime.now() - dt.timedelta(days=3))                                             # 断线后补下载回来的老邮件，不在最上面
            look[0] = "2:1"
            self.assertEqual([engine.has_new(core.CFG), len(asked)], [1, 2])


class 截止时间(unittest.TestCase):
    def test_常见写法全部认对(self):
        cases = [("请在今天下午3点前反馈", "12-16 15:00"), ("明天下午3点前给我", "12-17 15:00"), ("明天晚上8点前提交", "12-17 20:00"), ("后天上午10点前反馈", "12-18 10:00"),
                 ("周五下午3点前回复", "12-18 15:00"), ("下周一上午9点前提交", "12-21 09:00"), ("请于12月20日下午3点前反馈", "12-20 15:00"),
                 ("请于12月20日晚上12点前反馈", "12-20 23:59"), ("12/20前反馈", "12-20 18:00"), ("12-20前反馈", "12-20 18:00"), ("请于本月25日前反馈", "12-25 18:00"),
                 ("25号前给我", "12-25 18:00"), ("十二月二十日前反馈", "12-20 18:00"), ("三天内反馈", "12-19 18:00"), ("今晚8点前", "12-16 20:00"),
                 ("请于2026年12月20日18:30前", "12-20 18:30"), ("下周三前反馈", "12-23 18:00"), ("下班前反馈", "12-16 17:30"), ("EOD tomorrow", "12-17 18:00"),
                 ("please reply by Dec 20", "12-20 18:00"), ("by Friday 5pm", "12-18 17:00"), ("reply by 5pm Friday", "12-18 17:00"), ("请在12月18日（周五）17:00前", "12-18 17:00"),
                 ("12月14日（下周一）下班前", None), ("24小时内回复", "12-17 10:00"), ("两个工作日内", "12-18 18:00"), ("请于1月5日前", "01-05 18:00")]
        not_dl = ["12月20日 14:00 会议", "数据截至12月15日", "项目进展截止12月15日", "第3号楼", "版本1.2前", "过去三天内", "近7天内", "60天内未回款的客户", "12月10日的会议纪要", "报价10-12元"]
        for t, w in cases + [(x, None) for x in not_dl]:
            d, _ = dates.find_deadline(t, REF)
            if t == "12月14日（下周一）下班前":
                self.assertIsNone(d)            # 已经过去两天
            else:
                self.assertEqual(d and d.strftime("%m-%d %H:%M"), w, t)

    def test_随机日期和钟点都还原得出来(self):
        rnd = random.Random(3)
        forms = [lambda d: f"{d.month}月{d.day}日", lambda d: f"{d.year}年{d.month}月{d.day}日", lambda d: f"{d.year}-{d.month:02d}-{d.day:02d} ", lambda d: f"{d.month}/{d.day} ",
                 lambda d: d.strftime("%b ") + str(d.day) + " "]
        clocks = [lambda h: (f"{h}:30", h, 30), lambda h: (f"{h}点", h, 0), lambda h: (f"下午{h - 12}点", h, 0) if h > 12 else (f"上午{h}点", h, 0), lambda h: ("", 18, 0)]
        for _ in range(5000):
            d, h = (REF + dt.timedelta(days=rnd.randint(1, 150))).date(), rnd.randint(8, 22)
            c, hh, mm = rnd.choice(clocks)(h)
            s = rnd.choice(["请于", "", "麻烦在", "务必于"]) + rnd.choice(forms)(d) + c + "前反馈"
            got, _ = dates.find_deadline(s, REF)
            self.assertEqual(got, dt.datetime.combine(d, dt.time(hh, mm)), s)

    def test_又写开会又写期限的_以要交的为准(self):
        for s, want in (("请于明天下午5点前反馈意见，谢谢。\n会议时间：明天上午10点", "12-17 17:00"), ("请于后天下午5点前反馈意见。会议时间：明天上午10点，地点：301。", "12-18 17:00"),
                        ("明日上午10点开会，请周五前交材料", "12-18"), ("项目例会明天上午10点召开，请各位会后于周五前提交材料", "12-18"),
                        ("The meeting is tomorrow at 10am. Please send your comments by Friday", "12-18"),
                        ("会议时间：后天上午10点。请于明天下午5点前反馈参会人员", "12-17 17:00"),
                        ("明天上午10点开会前把材料给我，周五前交终稿", "12-17 10:00"),                 # 「开会前」就是期限
                        ("会议时间：明天上午10点，请准时参加", "12-17 10:00")):                         # 只写了开会时间：照旧
            d, _ = dates.find_deadline(s, REF)
            self.assertTrue(d and d.strftime("%m-%d %H:%M").startswith(want), (s, d))

    def test_统计口径永远不算截止(self):
        rnd = random.Random(4)
        for _ in range(2000):
            m, d = rnd.randint(1, 12), rnd.randint(1, 28)
            s = rnd.choice(["数据截至{}", "项目进展截止{}", "截至{}的库存情况如下", "业绩统计截止到{}"]).format(f"{m}月{d}日")
            self.assertEqual(dates.find_deadline(s, REF), (None, None), s)

    def test_乱码文字不崩溃(self):
        rnd = random.Random(5)
        z = "请于在前截止12月日号点周五下午：3/-.年2026今明后天本每个一二十\n（）by fri dec 5pm within days<>&\"'{}[]@"
        for _ in range(8000):
            s = "".join(rnd.choice(z) for _ in range(rnd.randint(0, 60)))
            dates.find_deadline(s, REF), dates.find_meeting_time(s, REF)
            try:
                manual.parse(s, {"directory": [], "groups": [], "teams": []}, REF)
            except ValueError:
                pass                                                  # 没写要做什么：提示补充，不算出错
            a = analyzer.clean_subject(s)
            self.assertEqual(analyzer.clean_subject(a), a)


class 待办不丢不乱(unittest.TestCase):
    def msg(self, i, t, **k):
        return dict({"id": str(i), "subject": "项目材料", "sender": "a@test.cn", "sender_name": "甲", "conversation": "c1", "time": iso(t)}, **k)

    def res(self, dl=None):
        return {"category": "todo", "priority": 2, "todo": {"title": "交材料", "deadline": dl and iso(dl), "deadline_text": "x"}}

    def test_截止时间永远以最新来信为准(self):
        rnd = random.Random(6)
        for _ in range(1000):
            ms = [(REF + dt.timedelta(hours=k), rnd.choice([None, REF + dt.timedelta(days=rnd.randint(1, 20))])) for k in range(rnd.randint(1, 6))]
            st = {"todos": {}, "messages": {}}
            for k, (t, d) in enumerate(ms):
                td, _ = engine.upsert_todo(st, self.msg(k, t), self.res(d))
            self.assertEqual(len(st["todos"]), 1)
            last = [d for _, d in ms if d]
            self.assertEqual(td["deadline"], iso(last[-1]) if last else None)

    def test_自己改过的时间不被来信覆盖(self):
        st = {"todos": {}, "messages": {}}
        td, _ = engine.upsert_todo(st, self.msg(1, REF), self.res(REF + dt.timedelta(days=5)))
        td.update(deadline=iso(REF + dt.timedelta(days=3)), deadline_mine=True)
        engine.upsert_todo(st, self.msg(2, REF + dt.timedelta(hours=1)), self.res(REF + dt.timedelta(days=9)))
        self.assertEqual(td["deadline"], iso(REF + dt.timedelta(days=3)))
        self.assertIn("新来信写的是 12-25", td["deadline_text"])

    def test_又来新要求时放回待办(self):
        for before in ({"status": "suspected", "suspect_reason": "x"}, {"snooze_until": "2027-02-01T09:00:00"}):
            st = {"todos": {}, "messages": {}}
            td, _ = engine.upsert_todo(st, self.msg(1, REF), self.res())
            td.update(before)
            engine.upsert_todo(st, self.msg(1, REF), self.res())                    # 同一封再分析一次：不变
            self.assertEqual(td.get("status"), before.get("status", "open"))
            engine.upsert_todo(st, self.msg(2, REF + dt.timedelta(hours=2)), self.res())
            self.assertEqual((td["status"], td.get("snooze_until")), ("open", None))

    def test_说了没办完就不会再被改回去(self):
        rnd = random.Random(7)
        cfg = dict(core.CFG)
        for _ in range(300):
            st = {"todos": {}, "messages": {}}
            td, _ = engine.upsert_todo(st, self.msg(1, REF), self.res())
            st["messages"]["1"] = self.msg(1, REF)
            sent = [{"subject": "回复: 项目材料", "to": [], "time": iso(REF + dt.timedelta(hours=h))} for h in (rnd.randint(1, 50) for _ in range(rnd.randint(0, 3)))]
            flags = {"1": (rnd.random() < .5, rnd.random() < .5)}
            engine._detect_handled(st, cfg, sent, flags)
            self.assertEqual(td["status"], "suspected" if sent or any(flags["1"]) else "open")
            td.update(status="open", not_done_at=iso(REF + dt.timedelta(hours=60)))       # 你说没办完
            engine._detect_handled(st, cfg, sent, flags)
            self.assertEqual(td["status"], "open")
            engine._detect_handled(st, cfg, sent + [{"subject": "回复: 项目材料", "to": [], "time": iso(REF + dt.timedelta(hours=61))}], flags)
            self.assertEqual(td["status"], "suspected")                                   # 之后又回了一封，才再问你

    def test_不同人的同名邮件不会并成一条(self):
        st = {"todos": {}, "messages": {i: dict(self.msg(i, REF, subject="通知", sender=f"{i}@test.cn", conversation="v" + i), category="fyi", todo_id=None) for i in "abc"}}
        engine.save_state(st)
        with mock.patch.object(mail, "set_category", lambda *a, **k: None, create=True), mock.patch.object(engine, "save_config", lambda c: None):
            for i in "abc":
                engine.set_category(i, "todo", learn_it=False)
        self.assertEqual(len(engine.load_state()["todos"]), 3)

    def test_每条没办完的待办恰好出现在一组(self):
        rnd = random.Random(8)
        for _ in range(1500):
            f = lambda: rnd.choice([None, iso(REF + dt.timedelta(hours=rnd.randint(-400, 600)))])
            T = {str(i): dict(id=str(i), status=rnd.choice(["open", "done", "suspected"]), kind=rnd.choice(["todo", "forward", "approve"]), deadline=f(),
                              snooze_until=f(), last_time=iso(REF), done_at=None) for i in range(rnd.randint(0, 12))}
            b = briefing.build({"todos": T}, {}, REF)
            got = sorted(t["id"] for k in ("alerts", "forwards", "mine", "approves") for t in b[k])
            self.assertEqual(got, sorted(i for i, t in T.items() if t["status"] == "open"), T)
            # 首页几个数用同一个口径：推迟中的都不算，截止预警不会比待办还多
            on = [t for t in T.values() if t["status"] == "open" and not (t["snooze_until"] or "") > REF.isoformat()]
            s = b["stats"]
            self.assertEqual((s["active"], s["snoozed"]), (len(on), s["open"] - len(on)))
            self.assertTrue({t["id"] for t in b["alerts"]} <= {t["id"] for t in on}, T)
            self.assertEqual(s["overdue"] + s["today"] + s["soon"], len(b["alerts"]))
            self.assertEqual((s["forward"], s["approve"]), tuple(sum(1 for t in on if t["kind"] == k) for k in ("forward", "approve")))

    def test_推迟的到点就回到截止预警(self):
        t = dict(id="1", status="open", kind="todo", deadline=iso(REF + dt.timedelta(days=1)), snooze_until=iso(REF + dt.timedelta(hours=5)), last_time=iso(REF), done_at=None)
        n = lambda h: [len(briefing.build({"todos": {"1": t}}, {}, REF + dt.timedelta(hours=h))[k]) for k in ("alerts", "mine", "snoozed")]
        self.assertEqual((n(1), n(6)), ([0, 1, 1], [1, 0, 0]))

    def test_截止时间只有日期的_不能一早就算逾期(self):
        for s, text, want in (("2026-12-23", "明天周三前反馈我一版", "2026-12-23T18:00:00"), ("2026-12-23 00:00", "请于12月23日前反馈", "2026-12-23T18:00:00"),
                              ("2026-12-23T00:00", "23日下午3点前", "2026-12-23T15:00:00"), ("2026-12-23 09:30", "", "2026-12-23T09:30:00"),
                              ("2026-12-24T00:00", "23日24点前", "2026-12-24T00:00:00"), ("2026-12-23T00:00", "零点切换", "2026-12-23T00:00:00")):
            self.assertEqual(dates.ai_time(s, text).isoformat(), want, (s, text))
        for s in (None, "", "null", "下周", "2026-13-40"):
            self.assertIsNone(dates.ai_time(s))

    def test_存成0点的旧待办改过来_只改一次_你定的不动(self):
        T = lambda **k: dict(dict(id="1", status="open", deadline="2026-12-23T00:00:00", deadline_text="周三前反馈"), **k)
        engine.save_state({"messages": {}, "todos": {"a": T(), "b": T(deadline_mine=True), "c": T(manual=True), "d": T(status="done"), "e": T(deadline="2026-12-23T09:00:00")}})
        engine.fix_midnight_deadlines()
        got = {k: v["deadline"][11:16] for k, v in engine.load_state()["todos"].items()}
        self.assertEqual(got, {"a": "18:00", "b": "00:00", "c": "00:00", "d": "00:00", "e": "09:00"})
        st = engine.load_state()
        st["todos"]["a"]["deadline"] = "2026-12-25T00:00:00"
        engine.save_state(st)
        engine.fix_midnight_deadlines()
        self.assertEqual(engine.load_state()["todos"]["a"]["deadline"], "2026-12-25T00:00:00")


class 认回信(unittest.TestCase):
    def hit(self, sent, reply, **p):
        w = {"waits": {"w": {"msg_id": "w", "subject": sent, "sent_subject": sent, "created": iso(REF), "status": "open",
                             "people": {"b@test.cn": dict({"name": "张伟", "replied_at": None, "files": []}, **p)}}}, "messages": {}}
        return bool(waits.match_replies(w, [{"id": "r", "sender": "b@test.cn", "subject": reply, "time": iso(REF + dt.timedelta(days=1))}]))

    def test_只认同一个主题的真回信(self):
        for a, b, want in [("设备清点结果", "自动回复: 设备清点结果", False), ("设备清点结果", "Automatic reply: 设备清点结果", False), ("通知", "关于春节放假的通知", False),
                           ("周报", "回复: 周报", True), ("预算", "12月部门预算表请确认", False), ("Re: budget plan", "RE: Budget Plan", True),
                           ("项目（一期）", "回复: 项目（二期）", False), ("设备清点结果", "答复: [外部邮件] 设备清点结果", True), ("设备清点结果", "转发: 设备清点结果", True)]:
            self.assertEqual(self.hit(a, b), want, (a, b))
        self.assertTrue(self.hit("销售数据（北组）", "回复: 销售数据（南组）", label="南组"))         # 每组一封、末尾是组名
        self.assertFalse(self.hit("销售数据（北组）", "回复: 销售数据（东组）", label="南组"))

    def test_随机主题只和自己对上(self):
        rnd = random.Random(9)
        for _ in range(3000):
            a, b = ("".join(rnd.choice("预算项目通知一二期12月表") for _ in range(rnd.randint(1, 6))) for _ in range(2))
            self.assertTrue(self.hit(a, "回复: " + a), a)
            if a != b:
                self.assertFalse(self.hit(a, "回复: " + b), (a, b))


    def test_随口一问不自动记成等回复(self):
        with mock.patch.object(llm, "ready", lambda a: False):
            for t, want in (("这个型号能否评估一下？", False), ("转给你看看，麻烦确认", False), ("请于12月20日前反馈结果", True), ("收到请回复", True), ("资料见附件，无需回复", False)):
                self.assertEqual(waits.needs_reply("x", t, REF, core.CFG)[0], want, t)


class 数据安全(unittest.TestCase):
    def test_文件损坏自动换回备份(self):
        root = os.path.join(engine.DATA, "backup")
        for day, txt in (("2026-12-14", '{"messages": {}, "todos": {"好": {}}}'), ("2026-12-15", '{"messages": {')):
            os.makedirs(os.path.join(root, day), exist_ok=True)
            with open(os.path.join(root, day, "state.json"), "w", encoding="utf-8") as f:
                f.write(txt)
        for bad in ('{"messages": {', "", "\x00" * 50):
            with open(engine.STATE, "w", encoding="utf-8") as f:
                f.write(bad)
            st = engine.load_state()                           # 最近一份备份也坏了，要继续往前找
            self.assertEqual((st["todos"], st["rescued"]["day"]), ({"好": {}}, "2026-12-14"))
        shutil.rmtree(root)
        engine.save_state({"messages": {}, "todos": {}})

    def test_保存再读取和原来一样(self):
        rnd = random.Random(10)
        for _ in range(200):
            d = {"v": 2, "messages": {}, "todos": {str(i): {"t": "".join(chr(rnd.choice([34, 92, 10, 0x4e00 + rnd.randint(0, 999), 0x1F600])) for _ in range(8))} for i in range(5)}}
            engine.save_state(d)
            self.assertEqual(engine.load_state(), d)


    def test_旧数据自动换成新名字_内容不变(self):
        old = {"messages": {"1": {"forward": {"prov" + "inces": ["甲"]}}}, "todos": {"t": {"draft_prov" + "inces": ["甲"], "forward_prov" + "inces": ["乙"]}}}
        with open(engine.STATE, "w", encoding="utf-8") as f:
            json.dump(old, f)
        st = engine.load_state()
        self.assertEqual((st["messages"]["1"]["forward"]["groups"], st["todos"]["t"]), (["甲"], {"draft_groups": ["甲"], "forward_groups": ["乙"]}))
        self.assertEqual(engine.rename_old(st), st)                     # 换过的再换一次不变


class 越用越懂(unittest.TestCase):
    """从操作里学：次数够了才学，处理过、撤销过就不算，学到的能删。"""

    def setUp(self):
        engine.save_state({"v": 2, "messages": {}, "todos": {}})
        self.cfg = defaults.fill_defaults({"account": "me@test.cn"})
        self.ps = [mock.patch.object(engine, "load_config", lambda: self.cfg), mock.patch.object(engine, "save_config", lambda c: self.cfg.update(c))]
        for p in self.ps:
            p.start()
            self.addCleanup(p.stop)

    def rec(self, i, subject="系统周报 第%d期", who="bot@test.cn"):
        return {"id": str(i), "subject": subject % i if "%" in subject else subject, "sender": who}

    def test_随机操作_只有连续三次不用管才学会(self):
        from mailbot import flow
        rnd = random.Random(7)
        for case in range(200):
            engine.save_state({"v": 2, "messages": {}, "todos": {}})
            self.cfg["learned_rules"], live = [], []
            for i in range(rnd.randint(1, 9)):
                op = rnd.choice(["skip", "skip", "act", "undo"])
                if op == "skip":
                    learned = flow.dismissed([self.rec(i)])
                    live.append(str(i))
                    self.assertEqual(bool(learned), len(live) >= flow.TIMES, (case, live))
                    if learned:
                        break
                elif op == "act":
                    flow.acted(self.rec(i))
                    live = []
                elif live:
                    flow.unskip([live.pop()])
            self.assertEqual(bool(self.cfg["learned_rules"]), len(live) >= flow.TIMES)

    def test_同一封点几次只算一次_不同发件人不混(self):
        from mailbot import flow
        for _ in range(5):
            flow.dismissed([self.rec(1)])
        for k in range(5):
            flow.dismissed([self.rec(9, who=f"p{k}@test.cn")])
        self.assertEqual(self.cfg["learned_rules"], [])

    def test_提前备的草稿_不覆盖你已经写的(self):
        from mailbot import flow
        st, t = {"edits": {"cmp:1": {"data": {"draft": {"body": "我写的"}}}}}, {}
        flow.keep(st, t, {"mid": "1", "time": "", "say": ""}, {"body": "AI 写的"})
        self.assertEqual(st["edits"]["cmp:1"]["data"]["draft"]["body"], "我写的")


class 大模型(unittest.TestCase):
    AI = dict(core.AI, base_url="http://127.0.0.1:1/v1")

    def test_断线任意一次都能接上_不重复(self):
        ok = {"choices": [{"message": {"content": "好"}}]}
        for fails in range(3):
            seq = [llm.LLMError("连不上", again=True)] * fails + [ok]
            with mock.patch.object(llm, "_post_once", mock.Mock(side_effect=seq)) as p, mock.patch.object(llm, "RETRY_WAIT", (0, 0)):
                llm_post = core.mock.DEFAULT  # noqa: F841
                with mock.patch.object(llm, "_post", REAL_POST):
                    self.assertEqual(llm.chat(self.AI, [{"role": "user", "content": "x"}])["content"], "好")
                self.assertEqual(p.call_count, fails + 1)

    def test_参数错误不重试(self):
        with mock.patch.object(llm, "_post_once", mock.Mock(side_effect=llm.LLMError("模型接口返回 401"))) as p, mock.patch.object(llm, "_post", REAL_POST):
            with self.assertRaises(llm.LLMError):
                llm.chat(self.AI, [{"role": "user", "content": "x"}])
            self.assertEqual(p.call_count, 1)

    def test_网关临时404_思考太长_自己接着做完(self):
        """用真的本机接口走一遍：404 网页 → 重试；思考用完字数 → 放宽再问；接口不认的参数、上限小的，退一步再试。"""
        import http.server
        import threading
        from mailbot import writer
        got, plan = [], []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                got.append(b)
                code, out = plan.pop(0)
                raw = out.encode() if isinstance(out, str) else json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        ai = dict(self.AI, base_url=f"http://127.0.0.1:{srv.server_port}/v1")
        page, long = (404, "404 page not found"), (200, {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})
        ok = (200, {"choices": [{"message": {"content": '{"say": "拆好了"}'}, "finish_reason": "stop"}]})
        bad = (400, {"error": "unsupported parameter"})

        def go(*steps, hist=None, **k):
            got.clear()
            plan[:] = steps
            if not k.pop("keep", False):
                llm._know.clear()
            with mock.patch.object(llm, "_post", REAL_POST), mock.patch.object(llm, "RETRY_WAIT", (0, 0)):
                return writer.ask(dict(ai, **k), "s", "资料", "好的", hist or [{"role": "user", "content": "按片区经理拆分"}], max_tokens=3000)["say"]
        size = lambda: [b["max_tokens"] for b in got]
        self.assertEqual(go(page, ok), "拆好了")                                         # 网关临时 404：自己再试；一上来就给足字数
        self.assertEqual(size(), [32000, 32000])
        self.assertEqual(go(long, ok), "拆好了")                                         # 还不够：放宽一倍
        self.assertEqual(size(), [32000, 64000])
        self.assertEqual(go(bad, ok), "拆好了")                                          # 不认「少想一点」：去掉，以后都不带
        self.assertEqual((size(), "reasoning_effort" in got[1]), ([32000, 32000], False))
        self.assertEqual((go(ok, keep=True), len(got), "reasoning_effort" in got[0]), ("拆好了", 1, False))
        self.assertEqual(go(bad, bad, ok), "拆好了")                                     # 单次上限小：减下来，并记住
        self.assertEqual((go(ok, keep=True), size()), ("拆好了", [8000]))
        self.assertEqual(go(ok, max_out=100000), "拆好了")                               # 自己填了上限：照填的来
        self.assertEqual(size(), [100000])
        go(long, ok, max_out=5000)
        self.assertEqual(size(), [5000, 5000])                                          # 不超过你填的，只让它少想一点
        need = (400, {"error": {"message": "The reasoning_content in the thinking mode must be passed back to the API."}})
        self.assertEqual(go(need, ok), "拆好了")                                         # 要以前的思考、又没有：关掉思考再问
        self.assertEqual((got[0].get("thinking"), got[1]["thinking"]), (None, {"type": "disabled"}))
        with self.assertRaisesRegex(llm.LLMError, "回答上限"):
            go(long, long)
        with self.assertRaisesRegex(llm.LLMError, "核对接口地址"):
            go(page, page, page)
        with self.assertRaisesRegex(llm.LLMError, "404.*no such model"):                  # 模型名写错：重试没用，马上说
            go((404, {"error": "no such model"}))
        go(ok, hist=[{"role": "user", "content": "按片区经理拆分"}, {"role": "assistant", "content": "出错了：模型接口返回 404"}, {"role": "user", "content": "继续"}])
        self.assertEqual((got[0]["messages"][-1]["content"], len(got[0]["messages"])), ("按片区经理拆分\n继续", 4))      # 报错不给 AI 看
        a_long, a_ok = (200, {"content": [], "stop_reason": "max_tokens"}), (200, {"content": [{"type": "text", "text": '{"say": "好"}'}], "stop_reason": "end_turn"})
        self.assertEqual(go(a_long, a_ok, api_type="anthropic"), "好")
        with self.assertRaisesRegex(llm.LLMError, "回答上限"):
            go(a_long, a_long, api_type="anthropic")

    def test_建议最多两步_凑数的不占位_以前存的也精简(self):
        from mailbot import plan
        s = lambda *acts: [plan._step(str(i) + a, "me" if a == "me" else "ai", "none" if a == "me" else a) for i, a in enumerate(acts)]
        got = lambda main, *acts: [x["text"][1:] for x in plan._brief({"primary": {"action": main}, "steps": s(*acts)})["steps"]]
        self.assertEqual(got("split", "search", "split", "me"), ["split", "me"])
        self.assertEqual(got("done", "me", "done"), ["me"])
        self.assertEqual(got("reply", "me", "compose", "reply", "done"), ["me", "reply"])       # 主要的那一步不能丢
        self.assertEqual(got("search", "search", "compose", "done"), ["search", "compose"])
        self.assertEqual(got("done", "done"), ["done"])                                         # 只有这一步的，不能变成空的
        self.assertEqual(got("none", "me", "me", "me"), ["me", "me"])
        t = {"id": "t", "title": "提交名单", "kind": "todo", "msg_ids": [], "detail": "", "status": "open"}
        st = {"messages": {}, "todos": {"t": t}, "plans": {"todo:t": {"fp": plan._fp("todo", t), "time": engine.now().isoformat(), "hint": "", "primary": {"label": "回复", "action": "reply"}, "steps": s("search", "me", "reply", "done")}}}
        self.assertEqual([x["text"][1:] for x in plan.cached_hint("todo", t, st)["steps"]], ["me", "reply"])
        for title in ("转发通知", "审批合同", "组织会议", "提交名单", "随便"):
            for kind in ("todo", "forward", "approve"):
                for manual in (True, False):
                    self.assertIn(len(plan.rule_plan_todo(dict(t, title=title, kind=kind, manual=manual), st, {})["steps"]), (1, 2))
        self.assertFalse([x for x in plan.rule_plan_todo(dict(t, kind="forward"), st, {})["steps"] if x["text"].startswith("发出时")])      # 提醒放小字，不占一步

    def test_随口问一句_四处对话都直接回答_不动草稿(self):
        """他只是提问，AI 按格式回答或直接说话都行：给他看回答，草稿一个字不改；写到一半的 JSON 仍然算出错。"""
        from mailbot import boxes, compose, forward, newmail, writer
        cfg = dict(core.CFG if hasattr(core, "CFG") else {}, account="me@x.com", my_name="我", directory=[], groups=[])
        d = {"action": "reply", "to": ["a@x.com"], "cc": [], "subject": "回复：材料", "body": "我写的", "mode": "one"}
        ask = [{"role": "user", "content": "这邮件说了啥"}]
        m = {"id": "1", "subject": "材料", "sender": "a@x.com", "sender_name": "甲", "time": iso(REF), "attachments": [], "snippet": ""}
        st = {"messages": {"1": m}, "todos": {}}
        for raw in ('{"answer": "让你交材料"}', "让你交材料"):
            with mock.patch.object(llm, "chat", lambda *a, **k: {"content": raw, "tool_calls": []}), mock.patch.object(engine, "ai_conf", lambda c: dict(self.AI, enabled=True)), \
                    mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(engine, "load_state", lambda: st), mock.patch.object(compose, "_original", lambda i: (m, "请交材料", [], [])):
                r = compose.turn("1", ask, dict(d))
                self.assertEqual((r["switch"], r["say"], r["draft"]), ("none", "让你交材料", d))
                r = newmail.turn(ask, dict(d))
                self.assertEqual((r["answer"], r["say"], r["draft"]), (True, "让你交材料", d))
                r = boxes.refine(ask, "材料", "我写的")
                self.assertEqual(r, {"reply": "让你交材料", "subject": "材料", "body": "我写的"})
                r = forward.chat("1", ask, {"items": {}})
                self.assertEqual((r["say"], r["ops"], r["pick"]), ("让你交材料", [], None))
                if raw[0] != "{":                                  # 「智能处理」要的是草稿，不能拿一段话充数
                    with self.assertRaises(llm.LLMError):
                        compose.turn("1", ask, dict(d), auto=True)
        for raw in ('{"say": "写到一半', ""):
            with mock.patch.object(llm, "chat", lambda *a, **k: {"content": raw, "tool_calls": []}), self.assertRaises(llm.LLMError):
                writer.ask(self.AI, "s", "资料", "好的", ask)
        with mock.patch.object(llm, "chat", lambda *a, **k: {"content": '{"answer": "好", "draft": {"body": "改了"}}', "tool_calls": []}):
            self.assertEqual(writer.ask(self.AI, "s", "资料", "好的", ask), {"draft": {"body": "改了"}})

    def test_助理查资料时_把思考带回去(self):
        from mailbot import assistant
        sent, plan = [], [{"content": "", "reasoning": "先看待办", "tool_calls": [{"id": "1", "name": "list_todos", "arguments": {}}]}, {"content": "没有待办", "tool_calls": []}]

        def chat(ai, msgs, **k):
            sent.append(json.loads(json.dumps(msgs)))
            return plan.pop(0)
        with mock.patch.object(llm, "chat", chat), mock.patch.object(assistant, "run_tool", lambda *a: {}), mock.patch.object(engine, "ai_conf", lambda c: dict(self.AI, enabled=True)):
            assistant.chat([{"role": "user", "content": "有什么待办"}])
        self.assertEqual([m.get("reasoning_content") for m in sent[1] if m["role"] == "assistant"], ["先看待办"])

    def test_连不上时先用规则_恢复后补做(self):
        m = {"id": "9", "time": iso(REF), "subject": "材料", "sender": "a@test.cn", "sender_name": "甲", "conversation": "c", "attachments": [], "category": "fyi",
             "reason": "x（AI 调用失败）", "engine": "rules", "to_me": True, "todo_id": None, "ai_failed": True}
        engine.save_state({"messages": {"9": m}, "todos": {}})
        good = {"category": "todo", "priority": 1, "summary": "s", "todo": {"title": "交材料", "deadline": None}, "forward": None, "reason": "AI 判断", "engine": "ai", "evidence": []}
        made = []
        with mock.patch.object(mail, "read_body", lambda *a: "正文", create=True), mock.patch.object(engine, "analyze", lambda *a: dict(good, ai_failed=True)):
            engine._retry_ai(core.CFG, made)
            self.assertTrue(engine.load_state()["messages"]["9"]["ai_failed"])        # 还是连不上：留着下次再试
        with mock.patch.object(mail, "read_body", lambda *a: "正文", create=True), mock.patch.object(engine, "analyze", lambda *a: good):
            engine._retry_ai(core.CFG, made)
            engine._retry_ai(core.CFG, made)
        st = engine.load_state()
        self.assertEqual((len(made), len(st["todos"]), "ai_failed" in st["messages"]["9"]), (1, 1, False))

    def test_JSON放在任何文字里都取得出来(self):
        rnd = random.Random(11)
        z = "请{}[]\"\\'\n：a，"
        R = lambda n: "".join(rnd.choice(z) for _ in range(rnd.randint(0, n)))
        for _ in range(2000):
            o = {R(8): rnd.choice([R(20), 1, None, [R(5)], {"a": R(10)}]) for _ in range(3)}
            raw = rnd.choice(["", "```json\n", "好的："]) + json.dumps(o, ensure_ascii=False) + rnd.choice(["", "\n```", " 完毕"])
            self.assertEqual(llm.parse_json(raw), o, raw)


class 拆表(unittest.TestCase):
    def test_每行恰好归到一份_合起来等于原表(self):
        import openpyxl
        rnd = random.Random(12)
        names = ["市场部", "人事部", "一班", "二班", "张伟"]
        groups = [{"name": n, "aliases": [], "contacts": [{"name": n, "email": f"{i}@test.cn"}]} for i, n in enumerate(names)]
        done = 0
        for k in range(40):
            wb = openpyxl.Workbook()
            ws = wb.active
            nc = rnd.randint(2, 30)                                   # 列很多、有没有标题行都要读全
            col = rnd.randint(0, nc - 1)
            if rnd.random() < .3:
                ws.append(["标题说明"])
            ws.append(["归属" if i == col else f"列{i}" for i in range(nc)])
            rows = []
            for i in range(rnd.randint(2, 25)):
                r = [rnd.choice(["文字", rnd.randint(1, 999), None]) for _ in range(nc)]
                r[col], r[(col + 1) % nc] = rnd.choice(names), f"U{k}-{i}"
                rows.append((r[(col + 1) % nc], r[col]))
                ws.append(r)
            p, out = os.path.join(TMP, "s.xlsx"), os.path.join(TMP, "out")
            wb.save(p)
            shutil.rmtree(out, True)
            os.makedirs(out)
            try:
                splitter.split_excel(p, groups, out)
            except ValueError:
                continue                                              # 认不出就明说，不硬拆
            done += 1
            seen = {}
            for f in os.listdir(out):
                g = next((n for n in names if n in f), None)
                for w in openpyxl.load_workbook(os.path.join(out, f)).worksheets:
                    for c in (c for row in w.iter_rows(values_only=True) for c in row if isinstance(c, str) and c.startswith("U")):
                        seen.setdefault(c, set()).add(g)
            self.assertEqual(seen, {u: {g} for u, g in rows}, f"第 {k} 份")
        self.assertGreater(done, 30)


class 邮件内容(unittest.TestCase):
    def test_净化后没有脚本(self):
        rnd = random.Random(13)
        bits = ["<script>", "</script>", "<img src=x onerror=alert(1)>", '<a href="java\nscript:alert(1)">', "<svg onload=a>", "<b", ">", "<iframe src=//x>", '" onclick="x',
                "<style>@import url(//x)", "</style>", "text", "<a href=javascript:1>", '<math><mi//xlink:href="data:x,<script>">', "<form action=//x>", "<meta http-equiv=refresh>"]
        bad = re.compile(r"<\s*(script|iframe|meta|form|svg|object|embed)|<[^>]*\son\w+\s*=|<[^>]*(?:href|src)\s*=\s*[\"']?\s*java", re.I)
        for _ in range(4000):
            h = "".join(rnd.choice(bits) for _ in range(rnd.randint(1, 8)))
            self.assertIsNone(bad.search(str(mailhtml.sanitize(h))), h)

    def test_转发后原文的文字和表格一个不少(self):
        rnd = random.Random(14)
        for _ in range(300):
            cells = [f"格{rnd.randint(0, 10**6)}" for _ in range(rnd.randint(1, 12))]
            raw = "<html><head><style>p{color:red}</style></head><body><p>正文A</p><table>" + "".join(f"<tr><td>{c}</td></tr>" for c in cells) + "</table><img src='cid:x1'></body></html>"
            out = quote._clean(raw)
            out = out if isinstance(out, str) else "".join(map(str, out))
            for c in cells + ["正文A", "<table", "cid:x1"]:
                self.assertIn(c, out)


class 布局(unittest.TestCase):
    def test_存下的布局永远合法_再存一次不变(self):
        rnd = random.Random(15)
        for _ in range(8000):
            ly = {"cards": [rnd.choice([{"id": rnd.choice("abc"), "w": rnd.choice([3, 5, 99, "x", None]), "h": rnd.choice([0, 50, 9999, "x", None, True]),
                                         "x": rnd.choice([1, 9, 13, -1, "x", None, True])}, 3, None, "a"]) for _ in range(rnd.randint(0, 5))]}
            o = boards.clean_layout(ly)
            if o:
                self.assertEqual(len({c["id"] for c in o["cards"]}), len(o["cards"]))
                self.assertEqual(boards.clean_layout(o), o)
                self.assertFalse([c for c in o["cards"] if c.get("x", 1) + c["w"] > 13], ly)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_拖动宽度_任意布局都不重叠不越界(self):
        r = subprocess.run(["node", os.path.join(core.ROOT, "tests", "layout.js"), os.path.join(core.ROOT, "mailbot", "static", "app.js")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout + r.stderr)


class 两个系统(unittest.TestCase):
    def test_两种邮箱的函数一一对应(self):
        """其他模块通过 mail 调用的每个函数，Outlook 和 IMAP 都要有，参数也要对得上。"""
        import inspect
        used = set()
        for n in os.listdir(os.path.join(core.ROOT, "mailbot")):
            if n.endswith(".py"):
                with open(os.path.join(core.ROOT, "mailbot", n), encoding="utf-8") as f:
                    used |= set(re.findall(r"(?<![\w.])mail\.([a-z_]\w*)\(", f.read()))
        used -= {k for k in vars(mail) if not k.startswith("_")}
        for n in sorted(used):
            if n == "notify":
                continue
            a, b, w = (getattr(x, n, None) for x in (outlook, imapbox, outwin))
            self.assertTrue(a and b and w, f"{n} 有一种邮箱没有实现")
            pa, pb, pw = ([p.name for p in inspect.signature(f).parameters.values() if p.default is p.empty and p.kind != p.VAR_KEYWORD] for f in (a, b, w))
            self.assertTrue(len(pa) == len(pb) == len(pw), f"{n} 的必填参数不一致")

    def test_文件读写都写明编码(self):
        """Windows 默认编码不是 UTF-8，漏写就会乱码或报错。"""
        bad = []
        for base, _, fs in os.walk(os.path.join(core.ROOT, "mailbot")):
            for n in fs:
                if n.endswith(".py"):
                    with open(os.path.join(base, n), encoding="utf-8") as f:
                        for i, line in enumerate(f, 1):
                            for m in re.finditer(r"(?<![\w.])open\((.*)", line):
                                if "encoding" not in line and "description" not in line and not re.search(r'["\'][rwa]b\+?["\']', line):
                                    bad.append(f"{n}:{i} {line.strip()[:80]}")
        self.assertEqual(bad, [])

    def test_只在Mac有的命令不会在Windows上跑(self):
        with mock.patch.object(osutil, "MAC", False), mock.patch.object(osutil, "WIN", True):
            self.assertEqual(mail.backend({"mail": {"kind": "outlook"}}).__name__, "mailbot.outwin")
            self.assertEqual(mail.kind({}), "imap")


REAL_POST = llm._post        # setUpModule 会把 _post 换成「不许联网」，这里留一份原来的

if __name__ == "__main__":
    unittest.main(verbosity=1)
