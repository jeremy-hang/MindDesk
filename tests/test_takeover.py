"""新版下载到另一个文件夹：旧版关得掉，设置和数据接着用；不误关别的程序。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import run  # noqa: E402
from mailbot import engine, place, schedule  # noqa: E402

FAKE = '''import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"<title>%s</title>")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
'''


class 新旧版并存(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, self.new = os.path.join(self.tmp.name, "旧版 MindDesk"), os.path.join(self.tmp.name, "新版")
        for d in (self.old, self.new):
            os.makedirs(os.path.join(d, "mailbot"))
            open(os.path.join(d, "mailbot", "engine.py"), "w", encoding="utf-8").close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.keep = (engine.HOME, engine.DATA, engine.CONFIG, engine.STATE)
        # 开机启动登记全部换成假的：测试不能碰这台电脑上真正在用的 MindDesk
        self.ps = [mock.patch.object(run, "_port", lambda: self.port), mock.patch.object(schedule, "stop_web", lambda: None),
                   mock.patch.object(schedule, "registered", lambda: ""), mock.patch.object(engine, "DEMO", False), mock.patch.object(engine, "ROOT", self.new),
                   mock.patch.object(engine, "POINTER", os.path.join(self.new, "data-location.json")), mock.patch("builtins.print")]
        for p in self.ps:
            p.start()
        self.boot(self.new)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()
        for p in self.ps:
            p.stop()
        engine.HOME, engine.DATA, engine.CONFIG, engine.STATE = self.keep
        self.tmp.cleanup()

    def boot(self, h):
        engine.HOME, engine.DATA, engine.CONFIG = h, os.path.join(h, "data"), os.path.join(h, "config.json")

    def data(self, d, **cfg):
        os.makedirs(os.path.join(d, "data"), exist_ok=True)
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with open(os.path.join(d, "data", "state.json"), "w", encoding="utf-8") as f:
            f.write("{}")

    def serve(self, d, title="MindDesk", name="run.py"):
        f = os.path.join(d, name)
        with open(f, "w", encoding="utf-8") as x:
            x.write(FAKE % title)
        p = subprocess.Popen([sys.executable, f, "serve", str(self.port)])
        self.procs.append(p)
        self.assertTrue(run._wait_up(10))
        return p

    def test_关掉旧版_接着用旧数据(self):
        self.data(self.old, setup_done=True, account="me@x.com")
        p = self.serve(self.old)
        self.assertEqual([d for _, d in run._others()], [self.old] if os.path.exists(self.old) else [])
        self.assertTrue(run._take_over())
        p.wait(5)
        self.assertTrue(place._used(self.new) and os.path.exists(os.path.join(self.new, "data", "state.json")))
        self.assertTrue(place.is_home(self.old))                          # 旧文件夹原样留着

    def test_新版已经设置过_不覆盖(self):
        self.data(self.old, setup_done=True, account="old@x.com")
        self.data(self.new, setup_done=True, account="new@x.com")
        self.serve(self.old)
        self.assertTrue(run._take_over())
        with open(engine.CONFIG, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["account"], "new@x.com")

    def test_新版打开过但没设置_旧版没在运行(self):
        self.data(self.old, setup_done=True, account="old@x.com")
        self.data(self.new, setup_done=False, account="")
        with mock.patch.object(schedule, "registered", lambda: self.old):
            self.assertTrue(run._take_over())
        with open(engine.CONFIG, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["account"], "old@x.com")
        self.assertTrue([n for n in os.listdir(engine.DATA) if n.startswith("backup-before")])

    def test_旧版数据放在别处_直接指过去(self):
        far = os.path.join(self.tmp.name, "别处")
        self.data(far, setup_done=True)
        with open(os.path.join(self.old, "data-location.json"), "w", encoding="utf-8") as f:
            json.dump({"home": far}, f)
        self.assertTrue(place.adopt(self.old))
        self.assertEqual(engine._home(), far)

    def test_旧文件夹已经删了_也关得掉(self):
        p = self.serve(self.old)
        shutil.rmtree(self.old, ignore_errors=True)
        self.assertTrue(run._stop_others())
        p.wait(5)

    def test_别的程序不关(self):
        os.remove(os.path.join(self.old, "mailbot", "engine.py"))
        p = self.serve(self.old, title="Other")
        self.assertEqual(run._others(), [])
        self.assertTrue(run._stop_others())
        time.sleep(0.3)
        self.assertIsNone(p.poll())

    def test_从启动命令认文件夹(self):
        f = os.path.join(self.old, "run.py")
        open(f, "w", encoding="utf-8").close()
        for cmd in (f'"/x/pythonw" -X utf8 "{f}" serve', f"/x/python {f} serve", f'CreateObject("WScript.Shell").Run """/x/w"" -X utf8 ""{f}"" serve", 0, False'):
            self.assertEqual(schedule.folder_of(cmd), self.old, cmd)
        self.assertEqual(schedule.folder_of(f"/x/python {f} demo"), "")


if __name__ == "__main__":
    unittest.main()
