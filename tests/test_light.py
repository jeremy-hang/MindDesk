"""轻不轻：后台每分钟做的事、同步时问邮箱的次数、页面刷新的计算量，都不能悄悄变重。
数次数，不掐时间：快慢跟电脑有关，次数不会骗人。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import os
import subprocess
import sys
import unittest
from unittest import mock

import test_core as core
from mailbot import boardshow, engine, library, mail, notices, osutil, outlook, web

CFG = dict(core.CFG, setup_done=True)


class 后台(unittest.TestCase):
    @unittest.skipUnless(osutil.MAC, "只有 Mac 用这种问法")
    def test_问人在不在和Outlook开着没_不另起程序(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("另起了程序")):
            self.assertGreaterEqual(osutil.idle_seconds(), 0)
            names = osutil.processes()
            self.assertIn(os.path.basename(os.path.realpath(sys.executable)).lower()[:6], {n[:6] for n in names})
            self.assertIn(outlook.outlook_running(), (True, False))

    def test_直接问不到时_还有原来的办法(self):
        run = lambda a, **k: mock.Mock(returncode=0, stdout="true" if a[0] == "osascript" else '"HIDIdleTime" = 7000000000')
        with mock.patch.object(osutil, "MAC", True), mock.patch.object(osutil, "WIN", False), mock.patch.object(osutil, "_mac_idle", side_effect=OSError), \
                mock.patch.object(osutil, "_mac_processes", side_effect=OSError), mock.patch.object(subprocess, "run", run):
            self.assertEqual((osutil.idle_seconds(), osutil.processes(), outlook.outlook_running()), (7.0, set(), True))

    def test_取编号只问一次(self):
        asked = []
        with mock.patch.object(outlook, "_osa", lambda s, timeout=0: outlook._safety_check(s) or asked.append(s) or "3, 2,1"):
            self.assertEqual((outlook.recent_ids("inbox", 200), len(asked)), (["3", "2", "1"], 1))
        with mock.patch.object(outlook, "_osa", lambda s, timeout=0: ""):
            self.assertEqual(outlook.recent_ids("inbox", 10, 999), [])

    @unittest.skipIf(osutil.WIN, "Windows 有自己的问法")
    def test_正在用Outlook才让路_用别的软件不耽误(self):
        for front, idle, want in (("com.microsoft.Outlook", 2, True), ("com.microsoft.Outlook", 60, False), ("com.apple.finder", 2, False), ("", 2, False)):
            outlook._front["at"] = 0
            with mock.patch.object(osutil, "idle_seconds", lambda: idle), mock.patch.object(subprocess, "run", lambda a, **k: mock.Mock(stdout=f'"CFBundleIdentifier"="{front}"')):
                self.assertEqual(outlook.in_use(), want, (front, idle))
        outlook._front["at"] = 0


class 同步(unittest.TestCase):
    def test_没有新发出的信_已发送只看一遍_有了就照常收(self):
        now, asked = dt.datetime.now(), []
        one = lambda i, h: {"id": str(i), "time": (now - dt.timedelta(hours=h)).isoformat(timespec="seconds"), "subject": f"周报{i}", "sender": CFG["account"], "sender_name": "我",
                            "to": ["li@corp.test"], "cc": [], "attachments": [], "body": "请查收。", "conversation": "", "replied": False, "forwarded": False}
        box = [one(9001, 5)]

        def new(folder, known, days, *a, **k):
            asked.append(folder)
            got = [m for m in box if m["id"] not in known]
            return iter([got] if got else [])
        cfg = dict(CFG, sent_folder_id="7", auto_track_sent=True)
        engine.save_config(cfg)
        engine.save_state({"v": 2, "messages": {}, "todos": {}, "drafts": [], "briefings": {}, "last_scan": None})
        with mock.patch.dict(engine._SENT, {}, clear=True), mock.patch.object(outlook, "iter_new", new), \
                mock.patch.object(outlook, "message_states", lambda ids: {}), mock.patch.object(outlook, "message_flags", lambda ids: {}), \
                mock.patch.object(mail, "kind", lambda c=None: "outlook"), mock.patch.object(mail, "backend", lambda c=None: outlook):
            def go():
                del asked[:]
                engine._check_status(engine.load_config(), False)
                return len(asked)
            self.assertEqual(go(), 3)                                  # 第一次：列表、要不要等回复、收进资料库
            self.assertEqual(library.have(["9001"]), {"9001"})
            self.assertEqual(go(), 1)                                  # 没有新的：看一遍列表就够
            box.insert(0, one(9002, 1))
            self.assertEqual(go(), 3)                                  # 又发了一封：照样判断、照样收
            self.assertEqual(library.have(["9001", "9002"]), {"9001", "9002"})
            self.assertIn("9002", engine.load_state()["sent_seen"])


class 页面(unittest.TestCase):
    def test_看板再长_名字列也只找一次(self):
        def cost(n):
            s = {"name": "", "headers": ["名称", "数"], "rows": [[f"甲组{i}", str(i)] for i in range(n)], "n": n, "labels": {}}
            d, c = {"sets": [s]}, [0]
            real = boardshow._name_col
            with mock.patch.object(boardshow, "_name_col", lambda x: c.__setitem__(0, c[0] + 1) or real(x)):
                show = boardshow.default(d, ("甲组",))
                boardshow.clean(show, d), boardshow.peek(d), boardshow.card(d, show, ("甲组",))
            return c[0]
        self.assertEqual(cost(20), cost(400))

    def test_刷新一次_整份数据只读一遍(self):
        engine.save_config(CFG)
        n, real = [], engine.load_state
        with mock.patch.object(engine, "load_state", lambda: n.append(1) or real()), mock.patch.object(web, "_tips", lambda *a: []):
            web.api_data()
        self.assertEqual(len(n), 1)
        self.assertEqual(notices.unread({"notices": [{"read": False}, {"read": True}]}), 1)


if __name__ == "__main__":
    unittest.main()
