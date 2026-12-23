"""安全：别的网页碰不到本机后台、危险附件不打开、更新包只认 GitHub。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import osutil, update, web  # noqa: E402


class 安全(unittest.TestCase):
    def test_别的网页碰不到后台(self):
        srv = web._Server(("127.0.0.1", 0), web.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def ask(path, data=None, **h):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=data, headers={k.replace("_", "-"): v for k, v in h.items()})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    r.read()
                    return r.status, r.headers
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.headers
        try:
            code, h = ask("/")
            self.assertEqual(code, 200)
            self.assertIn("frame-ancestors 'self'", h["Content-Security-Policy"])
            self.assertIn("connect-src 'self'", h["Content-Security-Policy"])
            self.assertIsNone(h["Access-Control-Allow-Origin"])
            self.assertEqual(ask("/api/ping", Sec_Fetch_Site="same-origin")[0], 200)
            self.assertEqual(ask("/api/ping", Sec_Fetch_Site="cross-site")[0], 403)
            self.assertEqual(ask("/api/ping", Host="evil.example")[0], 403)
            self.assertEqual(ask("/api/quit", b"{}")[0], 403)                 # 没有自定义请求头
        finally:
            srv.shutdown()
            srv.server_close()

    def test_会运行程序的附件不打开(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(osutil, "open_path") as op:
            for n in ("a.exe", "报价.xlsx.VBS", "a.lnk", "a.hta", "a.command", "a.exe. "):
                with self.assertRaises(ValueError, msg=n):
                    osutil.open_attachment(os.path.join(d, n))
            op.assert_not_called()
            p = os.path.join(d, "表.xlsx")
            with open(p, "wb") as f:
                f.write(b"x")
            osutil.open_attachment(p)
            op.assert_called_once_with(p)
            if osutil.WIN:
                with open(p + ":Zone.Identifier", encoding="ascii") as f:
                    self.assertIn("ZoneId=3", f.read())

    def test_更新只认GitHub(self):
        for url, ok in (("https://codeload.github.com/a/b", True), ("http://github.com/a", False), ("https://github.com.evil.cn/a", False)):
            r = mock.MagicMock()
            r.__enter__.return_value = r
            r.geturl.return_value, r.read1.side_effect = url, [b"1", b""]
            with mock.patch.object(update.urllib.request, "urlopen", lambda *a, **k: r):
                if ok:
                    self.assertEqual(update._get("https://github.com/x"), b"1")
                else:
                    with self.assertRaises(ValueError):
                        update._get("https://github.com/x")


if __name__ == "__main__":
    unittest.main()
