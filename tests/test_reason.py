"""没成功的时候，一定说得出具体原因和接下来怎么办。前半截查各种错误说成什么话，后半截拦住以后又写回含糊的提示。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import glob
import json
import os
import re
import smtplib
import socket
import sqlite3
import ssl
import tempfile
import unittest
import urllib.error
import zipfile

import openpyxl

from mailbot import forward, reason, tables

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAGUE = ("未知原因", "未知错误", "出错了，请", "没有成功，请再试一次", "请稍后再试'")


class 原因说清楚(unittest.TestCase):
    def test_常见错误都说得出原因(self):
        mk = lambda c, n: c(n, "x")
        for e, want in ((socket.timeout(), "没有回应"), (urllib.error.URLError(socket.gaierror(8, "nodename")), "找不到服务器"),
                        (urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")), "证书"), (ConnectionResetError(54, "reset"), "断开"),
                        (smtplib.SMTPAuthenticationError(535, b"auth failed"), "授权码"), (smtplib.SMTPDataError(554, "信件被当成垃圾邮件".encode()), "554）：信件被当成垃圾邮件"),
                        (smtplib.SMTPRecipientsRefused({"a@test.cn": (550, b"no")}), "a@test.cn"), (mk(OSError, 28), "磁盘空间满了"), (PermissionError(13, "x"), "占着"),
                        (FileNotFoundError(2, "no", "/很/长/进度.xlsx"), "进度.xlsx"), (sqlite3.OperationalError("database is locked"), "正忙"), (MemoryError(), "内存不够"),
                        (zipfile.BadZipFile("File is not a zip file"), "打不开"), (json.JSONDecodeError("Expecting value", "", 0), "认不出来"),
                        (KeyError("col"), "没有处理好"), (AttributeError("'NoneType' object has no attribute 'x'"), "没有处理好"), (RuntimeError(), "没有处理好"),
                        (ValueError("这份还没有收件人"), "这份还没有收件人"), (RuntimeError("weird thing"), "weird thing")):
            got = reason.why(e)
            self.assertIn(want, got, repr(e))
            self.assertTrue(got.strip())
        self.assertNotIn("/很/长", reason.why(FileNotFoundError(2, "no", "/很/长/进度.xlsx")))
        self.assertEqual(len(reason.why(ValueError("长" * 999))), 300)

    def test_表格打不开_分得清是哪一种(self):
        d = tempfile.mkdtemp()

        def why(name, data):
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(data)
            try:
                if name.endswith(".xls"):
                    forward.xls_to_xlsx(p, d)
                else:
                    tables.open_book(p).close()
            except Exception as e:
                return reason.of_file(p, e)
            self.fail(name + " 居然打开了")
        wb = openpyxl.Workbook()
        for i in range(300):
            wb.active.append([i, f"事项{i}"])
        good = os.path.join(d, "好.xlsx")
        wb.save(good)
        with open(good, "rb") as f:
            good = f.read()
        ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600
        self.assertIn("是空的", why("空.xlsx", b""))
        self.assertIn("只传了一半", why("半.xlsx", good[:len(good) // 2]))
        self.assertIn("加了密码", why("密.xlsx", ole + "EncryptedPackage".encode("utf-16-le")))
        self.assertIn("可能加了密码", why("打不开.xlsx", ole))              # 只是改了扩展名的会自动转，见 sheetfile；到这里的是真打不开
        for n in ("导出.xls", "导出.xlsx"):
            self.assertIn("其实是网页", why(n, b"\xef\xbb\xbf<html><table><tr><td>1</td></tr></table></html>"))

    def test_以后也不许写回含糊的(self):
        bad = []
        for p in sorted(glob.glob(os.path.join(ROOT, "mailbot", "*.py"))):
            n = os.path.basename(p)
            with open(p, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if n not in ("reason.py", "mapiread.py", "wincheck.py") and "log(" not in line and re.search(r"str\((e|ex|err)\)\[:\d+\]", line) and "一直这样，请到" not in line:
                        bad.append(f"{n}:{i} 用 reason.why(e)")
        for p in sorted(glob.glob(os.path.join(ROOT, "mailbot", "static", "*.js"))):
            n = os.path.basename(p)
            with open(p, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if any(v in line for v in VAGUE) or re.search(r"toast\('(失败|出错了|没有成功|没写成)[^:：']{0,8}'", line):
                        bad.append(f"{n}:{i} 失败提示没写原因")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
