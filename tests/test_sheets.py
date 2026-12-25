"""表格文件不看扩展名、看内容：系统导出的假 .xls、改错名的、.et、CSV、压缩包里的，都拆得了、看得到。数据都是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import re
import tempfile
import unittest
import zipfile

import openpyxl
import test_journey as J

from mailbot import forward, sheetfile

HEAD, ROWS = ["分组", "编号", "事项", "数量"], [["设计组", "001", "甲&乙", 1234.5], ["研发组", "002", "丙", 7], ["测试组", "003", "=丁", 8]]
esc = lambda s: str(s).replace("&", "&amp;")


def page(rows=ROWS, merged=False):
    """有的系统把网页存成 .xls：GBK 编码、td 不写结束标签、编号用样式标成文字、分组跨两行。"""
    out = "<meta http-equiv=Content-Type content='text/html; charset=gb2312'><style>td{mso-number-format:General}</style><table border=1><tr>" + "".join(f"<th>{h}" for h in HEAD) + "</tr>"
    for g, no, what, n in rows:
        out += f"<tr><td{' rowspan=2' if merged else ''}>{g}</td><td style=\"mso-number-format:'\\@'\">{no}</td><td>{esc(what)}<td>{n:,}</tr>"
        out += "<tr><td>补</td><td>第二行</td><td>1</td></tr>" if merged else ""
    return out + "</table>"


def xml2003():
    cell = lambda v: f'<Cell><Data ss:Type="{"String" if isinstance(v, str) else "Number"}">{esc(v)}</Data></Cell>'
    return ('<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="进度"><Table>'
            + "".join("<Row>" + "".join(map(cell, r)) + "</Row>" for r in [HEAD] + ROWS) + "</Table></Worksheet></Workbook>")


class 按内容认表格(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def put(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def read(self, p):
        ws = openpyxl.load_workbook(sheetfile.as_xlsx(p, os.path.join(self.d, "转"))).worksheets[0]
        return [[c.value for c in r] for r in ws.iter_rows()]

    def test_假的xls都转得了_数字是数字_编号是文字(self):
        text = "\n".join("\t".join(map(str, r)) for r in [HEAD] + ROWS)
        for name, raw in (("网页.xls", page().encode("gb18030")), ("老式.xls", xml2003().encode()), ("文字.xls", text.encode("gb18030")), ("文字2.xls", b"\xff\xfe" + text.encode("utf-16-le")), ("逗号.csv", text.replace("\t", ",").encode("gb18030"))):
            with self.subTest(name):
                self.assertEqual(self.read(self.put(name, raw)), [HEAD] + ROWS)

    def test_网页里合并的格子不错位(self):
        got = self.read(self.put("合并.xls", page(merged=True).encode("gb18030")))
        self.assertEqual(got[1:3], [["设计组", "001", "甲&乙", 1234.5], [None, "补", "第二行", 1]])

    def test_新格式写成xls(self):
        with open(J.xlsx("a.xlsx", [HEAD] + ROWS[:2]), "rb") as f:
            self.assertEqual(self.read(self.put("新.xls", f.read())), [HEAD] + ROWS[:2])

    def test_真的打不开_说清原因(self):
        for name, raw, why in (("空.xls", b"", "是空的"), ("乱.xls", b"abcdefg" * 50, "没传完整"), ("密.xlsx", b"\xd0\xcf\x11\xe0" + "EncryptedPackage".encode("utf-16-le"), "密码"), ("网.xls", b"<html><body>please log in</body></html>", "没有表格")):
            with self.subTest(name), self.assertRaises(ValueError) as e:
                sheetfile.as_xlsx(self.put(name, raw), self.d)
            self.assertIn(why, str(e.exception))
        with self.assertRaises(ValueError) as e:
            forward.preview_path(self.put("坏.xlsx", b"PK\x03\x04" + b"0" * 300), "坏.xlsx")
        self.assertIn("只传了一半", str(e.exception))

    def test_预览中文不乱码(self):
        for name, raw in (("a.csv", "分组,事项\n设计组,核对".encode("gb18030")), ("b.xls", page().encode("gb18030"))):
            rows = forward.preview_path(self.put(name, raw), name)["sheets"][0]["rows"]
            self.assertEqual((rows[0]["c"][0], rows[1]["c"][0]), ("分组", "设计组"))

    def test_压缩包_只取表格_中文名认得出(self):
        p = os.path.join(self.d, "资料.zip")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr(zipfile.ZipInfo("资料/说明.docx"), b"x")
            z.writestr("__MACOSX/._a.xlsx", b"x")
            z.writestr("../../逃出去.csv", "a,b".encode())
            z.writestr("一/重名.csv", b"a,b")
            z.writestr("二/重名.csv", b"c,d")
        got, rest, why = sheetfile.unzip(p, os.path.join(self.d, "包"))
        self.assertEqual(([os.path.basename(x) for x in got], rest, why), (["逃出去.csv", "重名.csv", "重名(2).csv"], ["说明.docx"], ""))
        self.assertTrue(all(os.path.dirname(x) == os.path.join(self.d, "包") for x in got))
        bad = self.put("坏.zip", b"PK123")
        self.assertIn("没传完整", sheetfile.unzip(bad, self.d)[2])

    def test_别处不许自己按扩展名转(self):
        for n in os.listdir(os.path.join(sandbox.ROOT, "mailbot")):
            if n.endswith(".py") and n not in ("sheetfile.py", "forward.py"):
                with open(os.path.join(sandbox.ROOT, "mailbot", n), encoding="utf-8") as f:
                    self.assertFalse(re.search(r"(xls|csv)_to_xlsx\(", f.read()), n)


class 从邮件拆到发出(J.走完整流程):
    """借用它的模拟邮箱；它自己的检查在那边跑。"""

    def test_假xls和压缩包_拆开发出_各看各的(self):
        src = os.path.join(sandbox.HOME, "来件2")
        os.makedirs(src, exist_ok=True)
        a, b = os.path.join(src, "导出.xls"), os.path.join(src, "打包.zip")
        with open(a, "wb") as f:
            f.write(page().encode("gb18030"))
        with zipfile.ZipFile(b, "w") as z:
            z.write(J.xlsx("汇总进度1223.xlsx", J.table()), "资料/汇总进度1223.xlsx")
            z.writestr("资料/内部说明.txt", "别外传")
        for f, n in ((a, 1), (b, 4)):
            with self.subTest(os.path.basename(f)):
                i = self.get("数据" + os.path.basename(f), files=[f])
                p = forward.prepare(i)
                self.assertNotIn("内部说明.txt", str([x["files"] for x in p["items"]]))
                self.assertEqual("内部说明.txt" in " ".join(p["notes"]), f == b)
                forward.create(i, [dict(it, files=[x["name"] for x in it["files"]]) for it in p["items"]])
                out = self.send([x["draft_id"] for x in engine_actions(i)])
                self.good(out, 3)
                for m in out:
                    raw = next(iter(m["bytes"].values()))
                    rows = [r for r in J.realbox.book(raw).worksheets[0].iter_rows(min_row=2, values_only=True) if any(r)]
                    self.assertEqual((len(rows), len({r[0] for r in rows})), (n, 1))


def engine_actions(i):
    from mailbot import engine
    return [a for a in engine.load_state()["messages"][i]["actions"] if a["state"] == "draft"]


for _n in [n for n in dir(J.走完整流程) if n.startswith("test_")]:
    setattr(从邮件拆到发出, _n, None)

if __name__ == "__main__":
    unittest.main()
