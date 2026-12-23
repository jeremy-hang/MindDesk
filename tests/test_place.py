"""更改数据位置（place.py）：搬得完整、出错不丢、换得回来、硬盘没插时不从头开始。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import engine, place  # noqa: E402


class 数据位置(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "app")
        self.dst = os.path.join(self.tmp.name, "新 位置")
        os.makedirs(self.dst)
        self.ps = [mock.patch.object(engine, "DEMO", False), mock.patch.object(engine, "ROOT", self.root),
                   mock.patch.object(engine, "POINTER", os.path.join(self.root, "data-location.json")), mock.patch.object(engine, "log", lambda *a: None)]
        for p in self.ps:
            p.start()
        self.old = (engine.HOME, engine.DATA, engine.CONFIG)
        self.boot(self.root)
        self.put("data/state.json", "{1}")
        self.put("data/attachments/1/原件/表.xlsx", "x" * 5000)
        self.put("data/run.log", "日志")
        self.db = sqlite3.connect(os.path.join(self.root, "data", "library.db"))
        self.db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE t(a); INSERT INTO t VALUES(7);")      # 一直开着，内容还在 -wal 里
        self.put("config.json", "{2}")

    def tearDown(self):
        self.db.close()
        engine.HOME, engine.DATA, engine.CONFIG = self.old
        for p in self.ps:
            p.stop()
        self.tmp.cleanup()

    def boot(self, home):
        engine.HOME, engine.DATA, engine.CONFIG = home, os.path.join(home, "data"), os.path.join(home, "config.json")

    def put(self, name, text):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def go(self, folder):
        r = place.check(folder)
        place.switch(r["path"], r["mode"])
        return r

    def test_搬过去_再搬回来(self):
        self.assertEqual(self.go(self.dst)["mode"], "move")
        self.assertTrue(place.is_home(self.root))                 # 重启成功之前旧的还在
        self.assertEqual(engine._home(), self.dst)
        self.db.close()
        self.boot(engine._home())
        place.finish()
        self.assertFalse(os.path.exists(os.path.join(self.root, "data")) or os.path.exists(os.path.join(self.root, "config.json")))
        self.assertEqual(os.path.getsize(os.path.join(self.dst, "data", "attachments", "1", "原件", "表.xlsx")), 5000)
        c = sqlite3.connect(os.path.join(self.dst, "data", "library.db"))
        self.assertEqual(c.execute("SELECT a FROM t").fetchone()[0], 7)
        c.close()
        self.go(self.root)
        self.boot(engine._home())
        self.assertEqual(engine.HOME, self.root)
        place.finish()
        self.assertTrue(place.is_home(self.root))
        self.assertFalse(place.is_home(self.dst) or os.path.exists(engine.POINTER))

    def test_复制出错_还用原来的_不留半截(self):
        real = place._copy

        def bad(a, b):
            if a.endswith(".xlsx"):
                raise OSError("磁盘断开")
            real(a, b)
        with mock.patch.object(place, "_copy", bad), self.assertRaisesRegex(ValueError, "仍然用原来的位置"):
            self.go(self.dst)
        self.assertEqual((engine._home(), os.listdir(self.dst)), (self.root, []))
        self.assertTrue(place.is_home(self.root))

    def test_有别的文件就建子文件夹_已有数据就换用(self):
        with open(os.path.join(self.dst, "别的.txt"), "w") as f:
            f.write("x")
        self.assertEqual(place.check(self.dst)["path"], os.path.join(self.dst, place.SUB))
        os.makedirs(os.path.join(self.dst, place.SUB, "data"))
        with self.assertRaisesRegex(ValueError, "不完整"):
            place.check(self.dst)
        with open(os.path.join(self.dst, place.SUB, "config.json"), "w") as f:
            f.write("{}")
        self.assertEqual(self.go(self.dst)["mode"], "use")
        self.boot(engine._home())
        place.finish()
        self.assertTrue(place.is_home(self.root))                 # 只是换用，原来那份留着

    def test_不合适的位置(self):
        os.makedirs(os.path.join(self.root, "mailbot"))
        for p in ("", "相对路径", os.path.join(self.tmp.name, "没有"), self.root, os.path.join(self.root, "mailbot"), os.path.join(self.root, "data", "attachments")):
            with self.assertRaises(ValueError, msg=p):
                place.check(p)
        with mock.patch.object(place.shutil, "disk_usage", lambda p: mock.Mock(free=10)), self.assertRaisesRegex(ValueError, "空间不够"):
            place.check(self.dst)

    def test_硬盘没插_记录坏了_都不从头开始(self):
        self.go(self.dst)
        self.boot(os.path.join(self.tmp.name, "拔掉的硬盘"))
        self.assertTrue(place.missing())
        place.finish()
        self.assertTrue(place.is_home(self.root))                 # 新位置不在，旧的绝不删
        with open(engine.POINTER, "w") as f:
            f.write("{坏")
        with self.assertRaises(SystemExit):
            engine._home()


if __name__ == "__main__":
    unittest.main()
