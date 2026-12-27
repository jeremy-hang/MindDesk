"""不能停在那里、不能悄悄丢：点了同步一定有个结果；资料库、记忆、对话坏了能换回来；模型没填好当场说。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import http.client
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import unittest
from unittest import mock

from mailbot import accounts, chats, defaults, demobox, engine, flow, library, llm, mail, memory, reason, web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = {"id": "m", "name": "本机模型", "api_type": "openai", "base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "x"}
CLOUD = dict(LOCAL, name="云模型", base_url="https://api.deepseek.com/v1")


def fresh(**k):
    engine.save_config(defaults.fill_defaults({"account": demobox.ME, "my_name": "小明", "setup_done": True, "mail": {"kind": "demo"}, "sent_folder_id": 1, "calendar_id": 1, "notify": False, **k}))
    engine.save_state({"v": 2, "last_scan": None, "messages": {}, "todos": {}, "drafts": [], "briefings": {}})
    engine.SCAN_STATUS.update(running=False, last_error="", msg="")


def until(f, sec=10):
    end = time.time() + sec
    while time.time() < end:
        if f():
            return True
        time.sleep(0.02)
    return False


def settled():
    return until(lambda: not engine.SCAN_STATUS["running"])


class 不会一直显示正在扫描(unittest.TestCase):
    def setUp(self):
        fresh()
        for p in (mock.patch.object(flow, "prepare", lambda: None), mock.patch.object(web, "_library_bg", lambda: None), mock.patch.object(web, "_kb_backfill", lambda: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_正在核对状态时点同步_等它做完就扫(self):
        go, inside, ran = threading.Event(), threading.Event(), []

        def slow(*a):
            inside.set()
            go.wait(5)
        with mock.patch.object(engine, "_check_status", slow), mock.patch.object(engine, "_scan", lambda *a: ran.append(1) or {"new": 0}):
            t = threading.Thread(target=engine.refresh_status)
            t.start()
            inside.wait(5)
            self.assertEqual(web.POST["/api/scan"]({}), {})
            self.assertEqual(web.POST["/api/scan"]({})["error"], "正在扫描中")        # 连点两下，第二下当场说
            time.sleep(0.7)                                                            # 核对要花一会儿，不能等一下就放弃
            self.assertTrue(engine.SCAN_STATUS["running"])
            go.set()
            t.join()
            self.assertTrue(settled())
        self.assertEqual((ran, engine.SCAN_STATUS["last_error"]), ([1], ""))

    def test_锁被别的事占着_会放开并说明原因(self):
        for path, body in (("/api/scan", {}), ("/api/scan", {"auto": True}), ("/api/reclassify", {})):
            fresh(ai={"enabled": True, "active": "m", "models": [LOCAL]})
            with engine._scan_lock:                                                    # 比如正在装更新
                self.assertEqual(web.POST[path](body) or {}, {}, path)
                self.assertTrue(settled(), path)
            self.assertIn("再点一次", engine.SCAN_STATUS["last_error"], path)
            self.assertTrue(web._idle(), path)                                         # 后面的重启、更新不受影响

    def test_扫描出错也会放开(self):
        with mock.patch.object(engine, "_scan", side_effect=OSError("断了")):
            web.POST["/api/scan"]({})
            self.assertTrue(settled())
        self.assertTrue(engine.SCAN_STATUS["last_error"])
        with mock.patch.object(engine, "_scan", return_value={"new": 0}):
            web.POST["/api/scan"]({})
            self.assertTrue(settled())
        self.assertEqual(engine.SCAN_STATUS["last_error"], "")                         # 好了提示就消失

    def test_AI没开或没填好时点重新分类_当场说差什么(self):
        for ai, say in (({"enabled": False, "active": "m", "models": [LOCAL]}, "没开"), ({"enabled": True, "active": "m", "models": [CLOUD]}, "API Key"), ({"enabled": True, "models": []}, "还没有添加模型")):
            fresh(ai=ai)
            r = web.POST["/api/reclassify"]({"days": 7})
            self.assertFalse(r["ok"])
            self.assertIn(say, r["error"])
            self.assertFalse(engine.SCAN_STATUS["running"])

    def test_打开AI_没填好就不说已开启_填好了补完会放开(self):
        fresh(ai={"enabled": False, "active": "m", "models": [CLOUD], "off_since": "2026-12-20T00:00:00"})
        r = web.POST["/api/ai_mode"]({"enabled": True})
        self.assertIn("「云模型」还没填API Key", r["error"])
        self.assertEqual((engine.load_config()["ai"]["enabled"], engine.SCAN_STATUS["running"]), (False, False))
        fresh(ai={"enabled": False, "active": "m", "models": [LOCAL], "off_since": "2026-12-20T00:00:00"})
        self.assertTrue(web.POST["/api/ai_mode"]({"enabled": True})["reclassify"])
        self.assertTrue(settled())
        self.assertTrue(engine.load_config()["ai"]["enabled"])

    def test_占用标记只有一个地方能改(self):
        """自己写 running=True 就又会有忘了放开的：都走 claim / _hold / leave。"""
        d = os.path.join(ROOT, "mailbot")
        for f in sorted(os.listdir(d)):
            if f.endswith(".py"):
                with open(os.path.join(d, f), encoding="utf-8") as h:
                    s = h.read()
                n = len(re.findall(r'SCAN_STATUS\.update\([^)]*running=|SCAN_STATUS\["running"\]\s*=[^=]', s))
                self.assertEqual(n, 3 if f == "engine.py" else 0, f)


class 资料坏了能换回来(unittest.TestCase):
    def setUp(self):
        fresh()
        self.root = os.path.join(engine.DATA, "backup")
        self.clean()
        self.addCleanup(self.clean)

    def clean(self):
        shutil.rmtree(self.root, ignore_errors=True)
        for f in os.listdir(engine.DATA):
            if f.startswith(("library.db", "memory.json", "chats.json", "state.json.", "config.json.")):
                os.remove(os.path.join(engine.DATA, f))
        library._ready = library._bad = False

    def card(self, i):
        return {"id": str(i), "time": "2026-12-20T10:00:00", "subject": f"第{i}封合同续签", "body": "正文" * 300}

    def spoil(self, p, head=True):
        for x in ("-wal", "-shm"):
            if os.path.exists(p + x):
                os.remove(p + x)
        with open(p, "r+b") as f:
            size = os.path.getsize(p)
            f.seek(0 if head else size // 3 // 4096 * 4096)
            f.write(b"\x00" * (size if head else size // 3))

    def test_每天的备份里都有_资料库只留两份(self):
        library.add([self.card(i) for i in range(50)])
        memory._save({"items": [{"text": "落款写全名"}]})
        chats._save({"abcdef": {"msgs": []}})
        import datetime as dt
        real = engine.now()
        for k in range(4):
            with mock.patch.object(engine, "now", lambda k=k: real + dt.timedelta(days=k)):
                day = engine.daily_backup()
        self.assertEqual(sorted(os.listdir(day)), ["chats.json", "config.json", "library.db", "memory.json", "state.json"])
        self.assertEqual(sum(os.path.exists(os.path.join(self.root, d, "library.db")) for d in os.listdir(self.root)), 2)
        c = sqlite3.connect(os.path.join(day, "library.db"))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 50)
        c.close()

    def test_资料库坏了_换回备份_缺的会再补(self):
        library.add([self.card(i) for i in range(50)])
        with library.opened() as c:
            library._meta(c, "backfill", "2026-12-01")
            library._meta(c, "washed", "1")
        engine.daily_backup()
        library.add([self.card(99)])
        self.spoil(library.DB)
        library._ready = False                                                          # 相当于重启
        self.assertEqual(len(library.have([str(i) for i in range(50)])), 50)
        with library.opened() as c:
            self.assertEqual((library._meta(c, "backfill"), library._meta(c, "washed")), (None, "1"))
        self.assertTrue([f for f in os.listdir(engine.DATA) if f.startswith("library.db.损坏")])
        library.add([self.card(99)])                                                    # 能接着写
        self.assertEqual(library.have(["99"]), {"99"})

    def test_没有备份就从空的开始_不会一直报错(self):
        library.add([self.card(1)])
        self.spoil(library.DB)
        library._ready = False
        self.assertEqual(library.have(["1"]), set())
        library.add([self.card(1)])
        self.assertEqual(library.have(["1"]), {"1"})

    def test_备份时发现已经坏了_不把坏的当备份(self):
        for head in (True, False):                                                      # 整个坏、只坏中间一段
            with self.subTest(head=head):
                self.clean()
                library.add([self.card(i) for i in range(50)])
                os.makedirs(os.path.join(self.root, "2026-12-01"))
                library.backup(self.root, "2026-12-01")
                with library.opened() as c:
                    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self.spoil(library.DB, head)                                            # 开着的时候坏的
                engine.daily_backup()
                self.assertEqual(len(library.have([str(i) for i in range(50)])), 50)
                self.assertEqual([d for d in os.listdir(self.root) if os.path.exists(os.path.join(self.root, d, "library.db"))], ["2026-12-01"])

    def test_正忙不算坏(self):
        library.add([self.card(1)])
        c = sqlite3.connect(library.DB, isolation_level=None)
        c.execute("BEGIN IMMEDIATE")
        library._ready = False
        self.assertFalse(library.broken(sqlite3.OperationalError("database is locked")))
        self.assertTrue(library._sound(library.DB))
        c.execute("ROLLBACK")
        c.close()

    def test_不会换成别的邮箱的备份(self):
        library.add([self.card(1)])
        d = os.path.join(self.root, "2026-12-01")
        os.makedirs(d)
        library.backup(self.root, "2026-12-01")
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"account": "other@demo.test", "mail": {"kind": "demo"}}, f)
        with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 2, "messages": {}, "todos": {"别人的": {}}}, f)
        self.spoil(library.DB)
        library._ready = False
        self.assertEqual(library.have(["1"]), set())
        with open(engine.STATE, "w", encoding="utf-8") as f:
            f.write("{坏")
        self.assertEqual(engine.load_state()["todos"], {})

    def test_记忆和对话坏了_换回备份(self):
        memory._save({"items": [{"text": "落款写全名"}]})
        chats._save({"abcdef": {"msgs": []}})
        engine.daily_backup()
        for p in (memory._path(), chats._path()):
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"items": [')
        self.assertEqual(memory.load()["items"][0]["text"], "落款写全名")
        self.assertIn("abcdef", chats._load())

    def test_几处同时读到坏文件_只换一次_换完做的事不丢(self):
        os.makedirs(os.path.join(self.root, "2026-12-01"))
        with open(os.path.join(self.root, "2026-12-01", "state.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 2, "messages": {}, "todos": {"旧": {}}}, f)
        with open(engine.STATE, "w", encoding="utf-8") as f:
            f.write("{坏")
        ts = []
        with engine._lock:                                                              # 几处都读到坏的，一起等锁
            for _ in range(5):
                ts.append(threading.Thread(target=engine.load_state))
                ts[-1].start()
            time.sleep(0.3)
            st = engine.load_state()
            st["todos"]["刚加的"] = {}
            engine.save_state(st)
        for t in ts:
            t.join()
        self.assertEqual(set(engine.load_state()["todos"]), {"旧", "刚加的"})


class 模型(unittest.TestCase):
    def test_自己搭的不要Key_公开的一定要(self):
        on = lambda **k: llm.ready(dict(LOCAL, enabled=True, **k))
        for u in ("http://127.0.0.1:11434/v1", "http://localhost:1234/v1", "http://192.168.1.5:8000/v1", "http://llm.corp.test/v1"):
            self.assertTrue(on(base_url=u), u)
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            urls = re.findall(r"'(https://[^']+)'", re.search(r"const PRESETS=.*", f.read()).group())
        self.assertGreaterEqual(len(urls), 5)
        for u in urls:                                                                  # 页面上能一键填的公开服务，后台都认得
            self.assertFalse(on(base_url=u), u)
            self.assertTrue(on(base_url=u, api_key="k"), u)
        self.assertFalse(on(model=""))

    def test_没有Key时不带空的授权头(self):
        for key, want in (("", None), ("k", "Bearer k")):
            with mock.patch.object(llm, "_post", return_value={"choices": [{"message": {"content": "好"}}]}) as p:
                llm.chat(dict(LOCAL, api_key=key), [{"role": "user", "content": "x"}])
            self.assertEqual(p.call_args[0][1].get("Authorization"), want)

    def test_参数给的是文字还是对象都认(self):
        for raw in ('{"q": "合同"}', {"q": "合同"}):
            with mock.patch.object(llm, "_post", return_value={"choices": [{"message": {"content": None, "tool_calls": [{"function": {"name": "find", "arguments": raw}}]}}]}):
                self.assertEqual(llm.chat(LOCAL, [{"role": "user", "content": "x"}])["tool_calls"][0]["arguments"], {"q": "合同"})
        for raw in (None, "", "{坏", "[1]", 3):
            self.assertEqual(llm._args(raw), {})

    def test_回的是空的_说得清楚(self):
        with mock.patch.object(llm, "_post", return_value={"choices": [{"message": None}]}), self.assertRaises(llm.LLMError) as e:
            llm.chat(LOCAL, [{"role": "user", "content": "x"}])
        self.assertIn("无法识别", str(e.exception))


class 请求没传完整(unittest.TestCase):
    def test_当场说_设置一个字不动(self):
        fresh()
        srv = web._Server(("127.0.0.1", 0), web.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        with open(engine.CONFIG, "rb") as f:
            old = f.read()
        port = srv.server_address[1]
        for bad in ('{"my_name": "小', "[1, 2]", "null", b"\xff\xfe"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("POST", "/api/config", bad.encode() if isinstance(bad, str) else bad, {"X-Mailbot": "1", "Host": f"127.0.0.1:{port}"})
            r = json.loads(c.getresponse().read())
            c.close()
            self.assertFalse(r["ok"])
            self.assertIn("再点一次", r["error"])
        with open(engine.CONFIG, "rb") as f:
            self.assertEqual(f.read(), old)


if __name__ == "__main__":
    unittest.main()
