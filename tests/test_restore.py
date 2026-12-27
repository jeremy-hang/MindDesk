"""从备份里放回：只放回你挑的，之后新加的不丢，已经发出的不会再发一遍，放错了能再放回来。AI 用不了时说得清楚。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import shutil
import time
import unittest
from unittest import mock

from mailbot import chats, defaults, demobox, engine, llm, memory, notices, osutil, restore, web

ROOT = os.path.join(engine.DATA, "backup")


def todo(i, **k):
    return {"id": i, "key": "todo|" + i, "kind": "todo", "title": "待办" + i, "detail": "", "deadline": "2026-12-20T18:00:00", "deadline_text": "", "status": "open", "suspect_reason": "", "created": "2026-12-10T09:00:00",
            "updated": "2026-12-10T09:00:00", "first_time": "2026-12-10T09:00:00", "last_time": "2026-12-10T09:00:00", "msg_ids": [], "priority": 2, "event_id": None, "done_at": None, "manual": True, **k}


class 放回(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(ROOT, ignore_errors=True)
        for p in (memory._path(), chats._path()):
            if os.path.exists(p):
                os.remove(p)
        engine.SCAN_STATUS["running"] = False
        self.cfg = defaults.fill_defaults({"account": demobox.ME, "my_name": "小明", "setup_done": True, "mail": {"kind": "demo"}, "sent_folder_id": 1, "notify": False, "allow_send_after_confirm": True, "allow_auto_send": True,
                                           "directory": [{"name": "甲", "email": "a@test.cn"}, {"name": "乙", "email": "b@test.cn"}],
                                           "auto_rules": [{"id": "r1", "action": "forward_to", "to": ["a@test.cn"], "on": True, "send": True, "send_to": ["a@test.cn"], "runs": 3},
                                                          {"id": "r2", "action": "forward_to", "to": ["b@test.cn"], "on": True, "send": True, "send_to": ["b@test.cn"], "runs": 1}]})
        engine.save_config(self.cfg)
        self.mail = {"id": "7", "time": "2026-12-10T09:00:00", "subject": "合同", "category": "todo", "todo_id": "c"}
        engine.save_state({"v": 2, "last_scan": None, "messages": {"7": dict(self.mail)}, "todos": {"a": todo("a"), "b": todo("b"), "c": todo("c", manual=False, msg_ids=["7"]), "d": todo("d"), "z": todo("z", status="done")},
                           "drafts": [], "briefings": {}, "meetings": {"m1": {"subject": "周会", "notes": "要点"}}})
        memory._save({"items": [{"id": "x", "text": "落款写全名"}]})
        chats._save({"abcdef": {"msgs": [1]}})
        engine.daily_backup()
        self.day = engine.now().date().isoformat()

    def change(self):
        """备份以后：删了一件、办完一件、改了一件、新加一件，自动化又转发了一封。"""
        st = engine.load_state()
        del st["todos"]["a"]
        st["todos"]["b"].update(status="done", done_at="2026-12-11T09:00:00")
        st["todos"]["d"].update(title="改过的名字", deadline="2026-12-25T18:00:00")
        st["todos"]["新"] = todo("新")
        st["messages"]["8"] = {"id": "8", "time": "2026-12-11T09:00:00", "subject": "已自动转发", "category": "fyi", "actions": [{"type": "relay", "state": "sent"}]}
        st["meetings"] = {"m2": {"subject": "新的会", "notes": "新要点"}}
        engine.save_state(st)

    def test_列出来的正好是不一样的(self):
        self.assertEqual({k: v for k, v in restore.preview(self.day).items() if k in ("todos", "parts", "broken")}, {"todos": [], "parts": [], "broken": []})
        self.change()
        x = restore.preview(self.day)
        self.assertEqual([(t["id"], t["kind"]) for t in x["todos"]], [("a", "gone"), ("d", "edit"), ("b", "done")])
        self.assertIn("改过的名字", x["todos"][1]["was"][0])
        self.assertEqual([p["id"] for p in x["parts"]], ["notes"])
        cfg = engine.load_config()
        cfg["directory"] = cfg["directory"][:1]
        cfg["auto_rules"][0]["runs"] = 99                                               # 只是又跑了几次，不算改过
        engine.save_config(cfg)
        memory._save({"items": []})
        self.assertEqual({p["id"]: p["text"][:12] for p in restore.preview(self.day)["parts"] if p["id"] != "notes"}, {"people": "那时 2 个，现在 1 ", "memory": "那时 1 条，现在 0 "})

    def test_只放回挑的_新加的和已经转发的记录都在(self):
        self.change()
        before = engine.load_state()
        r = restore.apply(self.day, ["a", "b"], [])
        st = engine.load_state()
        self.assertEqual((r["n"], st["todos"]["a"]["title"], st["todos"]["b"]["status"], st["todos"]["b"]["done_at"]), (2, "待办a", "open", None))
        self.assertEqual((st["todos"]["d"]["title"], "新" in st["todos"], st["meetings"]), ("改过的名字", True, before["meetings"]))
        self.assertEqual(st["messages"], before["messages"])                            # 少了这条记录，自动化会把同一封再转一遍
        restore.apply(self.day, ["d"], ["notes"])
        st = engine.load_state()
        self.assertEqual((st["todos"]["d"]["title"], st["todos"]["d"]["deadline"], sorted(st["meetings"])), ("待办d", "2026-12-20T18:00:00", ["m1", "m2"]))

    def test_放错了能再放回来(self):
        self.change()
        want = engine.load_state()["todos"]["d"]["title"]
        u = restore.apply(self.day, ["d"], [])["undo"]
        self.assertTrue(any(p["id"] == u and p["undo"] for p in restore.points()))
        restore.apply(u, ["d"], [])
        self.assertEqual(engine.load_state()["todos"]["d"]["title"], want)
        u = restore.apply(self.day, ["b"], [])["undo"]                                   # 办完的放回待办，也能退回已完成
        self.assertEqual([(t["id"], t["kind"]) for t in restore.preview(u)["todos"]], [("b", "open")])
        restore.apply(u, ["b"], [])
        self.assertEqual(engine.load_state()["todos"]["b"]["status"], "done")
        for _ in range(8):
            restore.snapshot()
        self.assertEqual(sum(p["undo"] for p in restore.points()), restore.KEEP_UNDO)
        self.assertIn(self.day, [p["id"] for p in restore.points()])                     # 每天的备份不会被挤掉

    def test_并进别的待办的不算没了(self):
        st = engine.load_state()
        del st["todos"]["c"]
        st["todos"]["e"] = todo("e", manual=False, msg_ids=["7", "9"])
        engine.save_state(st)
        self.assertEqual(restore.preview(self.day)["todos"], [])

    def test_设置放回_直接发出不会自己打开_邮箱和发送开关不动(self):
        cfg = engine.load_config()
        cfg.update(directory=[], allow_auto_send=False, allow_send_after_confirm=False, auto_rules=[r for r in cfg["auto_rules"] if r["id"] == "r1"])
        cfg["ai"].update(models=[{"id": "m", "base_url": "http://127.0.0.1:9", "model": "x", "api_key": ""}], enabled=True)
        engine.save_config(cfg)
        r = restore.apply(self.day, [], ["people", "rules"])
        c = engine.load_config()
        self.assertEqual([x["name"] for x in c["directory"]], ["甲", "乙"])
        self.assertEqual((c["allow_auto_send"], c["allow_send_after_confirm"], c["account"], c["ai"]["enabled"]), (False, False, demobox.ME, True))
        self.assertEqual([(x["id"], bool(x.get("send"))) for x in c["auto_rules"]], [("r1", True), ("r2", False)])      # 没变过的照旧；放回来的要你重新打开
        self.assertIn("1 条原来会直接发出", r["tell"][0])

    def test_记忆和对话(self):
        memory._save({"items": []})
        chats._save({"zzzzzz": {"msgs": [2]}})
        restore.apply(self.day, [], ["memory", "chats"])
        self.assertEqual((memory.load()["items"][0]["text"], sorted(chats._load())), ("落款写全名", ["abcdef", "zzzzzz"]))

    def test_做不了的当场说_什么都不改(self):
        self.change()
        old = engine.load_state(), engine.load_config()
        with open(os.path.join(ROOT, self.day, "state.json"), "w", encoding="utf-8") as f:
            f.write("{坏")
        self.assertEqual(restore.preview(self.day)["broken"], ["待办"])
        for pid, t, p in ((self.day, ["a"], []), (self.day, ["a"], ["people"]), (self.day, [], []), ("../../x", ["a"], []), ("2020-01-01", ["a"], []), (None, ["a"], [])):
            with self.assertRaises(ValueError):
                restore.apply(pid, t, p)
        with mock.patch.dict(engine.SCAN_STATUS, {"running": True}), self.assertRaises(ValueError):
            restore.apply(self.day, [], ["people"])
        self.assertEqual((engine.load_state(), engine.load_config()), old)
        self.assertFalse([p for p in restore.points() if p["undo"]])

    def test_别的邮箱的备份不列出来(self):
        with open(os.path.join(ROOT, self.day, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"account": "other@demo.test", "mail": {"kind": "demo"}}, f)
        self.assertEqual(restore.points(), [])
        with self.assertRaises(ValueError):
            restore.preview(self.day)

    def test_文件坏了自动换回时_不用恢复前存的那份(self):
        self.change()
        restore.snapshot()
        with open(engine.STATE, "w", encoding="utf-8") as f:
            f.write("{坏")
        self.assertEqual(engine.load_state()["rescued"]["day"], self.day)

    def test_搬过数据位置_先后顺序也不乱(self):
        for i, d in enumerate(("2026-12-01", "2026-12-03", "2026-12-02")):
            shutil.copytree(os.path.join(ROOT, self.day), os.path.join(ROOT, d))
            os.utime(os.path.join(ROOT, d), (time.time() + i, time.time() + i))
        got = [p["id"] for p in restore.points()]
        self.assertEqual([x for x in got if x != self.day], ["2026-12-03", "2026-12-02", "2026-12-01"])
        self.assertTrue(all(p["time"].startswith(p["id"]) for p in restore.points()))

    def test_接口走一遍(self):
        self.change()
        pid = web.POST["/api/restore"]({})["points"][0]["id"]
        self.assertTrue(web.POST["/api/restore"]({"op": "look", "id": pid})["result"]["todos"])
        self.assertEqual(web.POST["/api/restore"]({"op": "go", "id": pid, "todos": ["a"], "parts": []})["result"]["n"], 1)


class AI用不了(unittest.TestCase):
    AI = {"enabled": True, "base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "x"}
    OK = {"choices": [{"message": {"content": "正常"}}]}

    def setUp(self):
        llm._ill.clear()
        self.addCleanup(llm._ill.clear)
        p = mock.patch.object(llm, "RETRY_WAIT", ())
        p.start()
        self.addCleanup(p.stop)

    def ask(self, r, ai=None):
        with mock.patch.object(llm, "_post_once", side_effect=[r] * 9 if isinstance(r, Exception) else None, return_value=r):
            try:
                llm.chat(ai or self.AI, [{"role": "user", "content": "x"}])
            except llm.LLMError:
                pass
        return llm.trouble(self.AI)

    def test_连着断才说_通了就消失_别的模型不影响(self):
        off = llm.LLMError("连不上模型接口：断了", again=True)
        self.assertIsNone(self.ask(off))
        first = self.ask(off)
        self.assertEqual((first["fix"], first["why"]), (False, "连不上模型接口：断了"))
        self.assertEqual(self.ask(self.OK, dict(self.AI, model="y")), first)
        self.assertEqual(self.ask(off)["since"], first["since"])
        self.assertIsNone(self.ask(self.OK))

    def test_Key不对第一次就说_问的内容不合适不算(self):
        self.assertTrue(self.ask(llm.LLMError("Key 不对", code=401))["fix"])
        self.assertIsNone(self.ask(llm.LLMError("太长", code=413)))
        for _ in range(3):
            self.assertIsNone(self.ask(llm.LLMError("参数不对", code=400)))
        self.assertIsNone(llm.trouble(dict(self.AI, enabled=False)))

    def test_消息一天一次_断网半小时内不打扰(self):
        engine.save_config(defaults.fill_defaults({"account": demobox.ME, "setup_done": True, "mail": {"kind": "demo"}, "notify": False, "ai": {"enabled": True, "active": "m", "models": [dict(self.AI, id="m")]}}))
        engine.save_state({"v": 2, "messages": {}, "todos": {}})
        cfg = engine.load_config()
        say = lambda: (web._tell_ai(cfg), len(engine.load_state().get("notices") or []))[1]
        rec = {"since": time.strftime("%Y-%m-%dT%H:%M:%S"), "why": "断了", "n": 3, "code": 0}
        llm._ill[(self.AI["base_url"], "x")] = rec
        with mock.patch.object(osutil, "idle_seconds", lambda: 0):
            self.assertEqual(say(), 0)
            rec["since"] = (dt.datetime.now() - dt.timedelta(hours=1)).isoformat(timespec="seconds")
            with mock.patch.object(osutil, "idle_seconds", lambda: 9999):              # 夜里没人用电脑
                self.assertEqual(say(), 0)
            self.assertEqual((say(), say()), (1, 1))
        self.assertEqual(web.api_data()["ai_down"]["why"], "断了")


if __name__ == "__main__":
    unittest.main()
