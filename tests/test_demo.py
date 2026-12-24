"""整套流程：启动演示模式（虚构邮箱），像页面一样通过接口走一遍。Mac 和 Windows 都跑，不联网、不碰真实数据。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeAI(BaseHTTPRequestHandler):
    """假的大模型：第一次故意断开，之后按问题类型给固定回答。"""
    calls = 0

    def do_POST(self):
        FakeAI.calls += 1
        ask = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if FakeAI.calls == 1:
            return self.connection.close()
        if "todo_title" in ask:
            out = {"category": "todo", "priority": 1, "summary": "要处理", "todo_title": "AI 认出的事", "deadline": "", "tag": "客户沟通", "reason": "测试", "facts": [], "topics": []}
        else:
            out = {"say": "写好了", "draft": {"action": "reply", "to": ["tang@demo.test", "hacker@evil.com"], "cc": [], "subject": "回复", "body": "唐经理好：\n收到。"}, "unresolved": []}
        data = json.dumps({"choices": [{"message": {"content": json.dumps(out, ensure_ascii=False)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class 演示(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="minddesk-demo-")
        cls.home, cls.port = os.path.join(cls.tmp, "demo"), free_port()
        env = dict(os.environ, MINDDESK_DEMO_HOME=cls.home, MINDDESK_PORT=str(cls.port), MINDDESK_NO_OPEN="1", MINDDESK_WITH_STDIN="1", PYTHONUTF8="1")
        cls.out = open(os.path.join(cls.tmp, "out.txt"), "w+b")
        cls.p = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py"), "demo", "pm"], env=env, stdin=subprocess.PIPE, stdout=cls.out, stderr=cls.out)
        for _ in range(80):
            time.sleep(0.25)
            try:
                cls.get("/api/scan_status")
                return
            except OSError:
                if cls.p.poll() is not None:
                    break
        cls.out.seek(0)
        raise AssertionError("演示没有启动：" + cls.out.read().decode("utf-8", "replace")[-2000:])

    @classmethod
    def tearDownClass(cls):
        cls.p.stdin.close()                         # 检查被强行中断时也是这样断开的：演示要自己退出，不能一直留在电脑上
        cls.p.wait(10)
        cls.out.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def call(cls, path, body=None, head=None):
        req = urllib.request.Request(f"http://127.0.0.1:{cls.port}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers=head if head is not None else {"X-Mailbot": "1", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()

    @classmethod
    def get(cls, path):
        return json.loads(cls.call(path))

    def ok(self, path, **body):
        r = json.loads(self.call(path, body))
        self.assertTrue(r.get("ok"), f"{path} 失败：{r}")
        return r.get("result", r)

    def todo(self, title):
        return next(t for t in self.get("/api/data")["open_all"] if title in t["title"])

    def mid(self, subject):
        return next(m["id"] for m in self.get("/api/messages?days=30") if subject in m["subject"])

    def send(self, ids):
        p = self.ok("/api/send/prepare_batch", draft_ids=ids)
        return self.ok("/api/send/confirm_batch", items=[{"draft_id": x["draft_id"], "token": x["token"]} for x in p])

    def scan(self):
        self.ok("/api/scan")
        for _ in range(60):
            time.sleep(0.25)
            if not self.get("/api/scan_status")["running"]:
                return

    def test_1_首页数据(self):
        d = self.get("/api/data")
        self.assertEqual((d["mail_kind"], d["setup_needed"], len(d["late"])), ("demo", False, 1))
        self.assertEqual(len(d["open_all"]), 5)
        self.assertEqual(self.todo("年底项目进度")["ready"]["act"], "reply")
        self.assertIn("风险", next(m for m in self.get("/api/messages?days=30") if "延期" in m["subject"])["tag"])

    def test_2_所有页面用到的读取接口都正常(self):
        for p in ("/api/config", "/api/directory", "/api/waits", "/api/reports", "/api/kb", "/api/memory", "/api/update", "/api/setup", "/api/boards", "/api/summaries", "/api/done",
                  "/api/agenda", "/api/summary", "/api/newmail/targets", "/api/chats", "/api/box?box=sent", "/api/box?box=drafts", "/api/report/sources"):
            r = self.get(p)
            self.assertFalse(isinstance(r, dict) and r.get("error"), f"{p}：{r}" [:300])
        self.assertIn("MindDesk".encode(), self.call("/"))
        for p in glob.glob(os.path.join(ROOT, "mailbot", "static", "*.js")) + glob.glob(os.path.join(ROOT, "mailbot", "static", "*.css")):
            self.assertGreater(len(self.call("/static/" + os.path.basename(p))), 100)

    def test_3_回复并发送_必须先取确认码(self):
        m = self.mid("年底项目进度")
        d = self.todo("年底项目进度")["ready"]["draft"]
        s = self.ok("/api/compose/save", email_id=m, draft=d)
        bad = json.loads(self.call("/api/send/confirm_batch", {"items": [{"draft_id": s["draft_id"], "token": "猜的"}]}))
        self.assertFalse(bad["result"][0]["ok"], bad)
        self.assertEqual(self.get("/api/box?box=sent&force=1")["result"], [])
        self.send([s["draft_id"]])
        self.assertEqual([x["subject"] for x in self.get("/api/box?box=sent&force=1")["result"]], ["回复：年底项目进度"])
        self.scan()
        self.assertFalse([t for t in self.get("/api/data")["open_all"] if "年底项目进度" in t["title"] and t["status"] == "open"])

    def test_4_拆分分发_每人只拿到自己的数据(self):
        import openpyxl
        m = self.mid("待修复问题清单")
        p = self.ok("/api/forward/preview", msg_id=m)
        items = [x for x in p["items"] if not x["skip"]]
        self.assertEqual({x["group"] for x in items}, {"设计组", "研发组"})
        r = self.ok("/api/forward/create", msg_id=m, items=[{"group": x["group"], "to": x["to"], "cc": [], "subject": x["subject"], "body": x["body"],
                                                             "files": [f["name"] for f in x["files"]], "track": True} for x in items])
        self.assertEqual(len(r["drafts"]), 2, r)
        seen = {}
        for f in glob.glob(os.path.join(self.home, "data", "attachments", m, "**", "*.xlsx"), recursive=True):
            for g in ("设计组", "研发组"):
                if g in os.path.basename(f):
                    wb = openpyxl.load_workbook(f)
                    seen[g] = {row[0] for ws in wb for row in ws.iter_rows(min_row=2, values_only=True) if row[0]}
        self.assertEqual(seen, {"设计组": {"设计组"}, "研发组": {"研发组"}})

    def test_5_待办_补收_不用管_推迟_都能撤销或生效(self):
        self.ok("/api/late", ids=[self.get("/api/data")["late"][0]["id"]], add=True)
        t = self.todo("验收材料")
        r = self.ok("/api/todo/skip", id=t["id"])
        self.assertFalse([x for x in self.get("/api/data")["open_all"] if x["id"] == t["id"]])
        self.ok("/api/todo/undo", undo=r["undo"])
        self.assertTrue(self.todo("验收材料"))

    def test_6_场景_换成老师_分类能改能导出(self):
        r = self.ok("/api/scene/use", id="teacher")
        self.assertEqual(r["scene"]["name"], "老师")
        self.ok("/api/scene/edit", tags=[{"name": "家长", "words": "家长、孩子", "as": "todo"}], labels={"forward": "转告"})
        self.assertEqual(self.get("/api/data")["labels"]["forward"], "转告")
        self.assertNotIn("demo.test", json.dumps(self.ok("/api/scene/export")))
        self.ok("/api/scene/use", id="pm")

    def test_7_安全(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/api/scan", {}, head={"Content-Type": "application/json"})          # 没有自定义请求头：别的网页伪造的
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/static/../engine.py")
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/api/data", head={"Host": "evil.com"})
        self.assertFalse(json.loads(self.call("/api/setup", {"account": "x", "my_name": "x"}))["ok"])      # 演示里不能连真实邮箱
        self.ok("/api/safety", on=True)
        m = self.mid("新增需求")
        s = self.ok("/api/compose/save", email_id=m, draft=self.ok("/api/compose/start", email_id=m)["draft"])
        r = json.loads(self.call("/api/send/prepare_batch", {"draft_ids": [s["draft_id"]]}))
        self.assertFalse(r["ok"], "关掉发送后不能再发")
        self.ok("/api/safety", on=False)

    def test_8_接上大模型_断线会重试_提前备好草稿_不编收件人(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeAI)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            cfg = self.get("/api/config")
            cfg["ai"] = {"enabled": True, "active": "f", "models": [{"id": "f", "name": "假", "api_type": "openai", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x", "model": "x"}]}
            self.ok("/api/config", **cfg)
            self.scan()
            for _ in range(60):
                t = self.todo("验收材料")
                if t["ready"]:
                    break
                time.sleep(0.25)
            self.assertEqual((t["ready"]["act"], t["ready"]["draft"]["to"]), ("reply", ["tang@demo.test"]))      # 模型编出来的外部地址被拦下
            self.assertGreater(FakeAI.calls, 1)
            self.assertFalse([x for x in self.get("/api/box?box=drafts&force=1")["result"] if "验收材料" in x["subject"]], "只能放本机，不能进草稿箱")
        finally:
            srv.shutdown()
            cfg["ai"]["enabled"] = False
            self.ok("/api/config", **cfg)


if __name__ == "__main__":
    unittest.main()
