"""大表：拖着一百万空行、没写范围、表头上面有数据，都要拆得对、不吃内存。数据全是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import collections
import glob
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import openpyxl
from openpyxl.styles import PatternFill

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mailbot import forward, osutil, splitter, tables, wincheck  # noqa: E402

WHO = ["苏晴", "王二", "孙三"]
TG = [{"name": n, "aliases": [n], "kind": "group"} for n in WHO]


def edit(path, out, fn):
    """改第一张表的原文，做出别的软件导出的那种不规范文件。"""
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        for n in z.namelist():
            d = z.read(n)
            o.writestr(n, fn(d) if n.endswith("sheet1.xml") else d)
    return out


def tail(n, last):
    """在后面拖 n 行只有格式的空行，最后一行是第 last 行。"""
    rows = b"".join(b'<row r="%d"><c r="A%d" s="1"/><c r="B%d" s="1"/></row>' % (r, r, r) for r in range(last - n + 1, last + 1))
    return lambda d: re.sub(rb'ref="A1:[A-Z]+\d+"', b'ref="A1:XFD%d"' % last, d.replace(b"</sheetData>", rows + b"</sheetData>"), count=1)


def cells(path):
    wb = openpyxl.load_workbook(path)
    out = {ws.title: {k: (c.value, c.fill.fgColor.rgb) for k, c in ws._cells.items() if c.value is not None} for ws in wb.worksheets}
    wb.close()
    return out


class 大表(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory()
        d = cls.d = cls.t.name
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "明细"
        ws.append(["事项", "负责人", "部门", "数量"])
        for i in range(60):
            ws.append([f"事项{i}", WHO[i % 3], f"部门{i % 5}", i])
        for c in ws[5]:
            c.fill = PatternFill("solid", fgColor="FFFF00")
        w2 = wb.create_sheet("汇总")
        w2.append(["部门", "负责人", "合计"])
        for i in range(6):
            w2.append([f"部门{i % 5}", WHO[i % 3], i * 10])
        cls.src = os.path.join(d, "src.xlsx")
        wb.save(cls.src)

    @classmethod
    def tearDownClass(cls):
        cls.t.cleanup()

    def split(self, path, sheet="明细", col=2, **kw):
        out = tempfile.mkdtemp(dir=self.d)
        return splitter.split_excel(path, TG, out, opts={"sheets": {sheet: dict({"mode": "split"}, **({"col": col} if col else {}))}}, **kw)

    def test_系统导出没写范围_写成一格_都认得全(self):
        for k, new in enumerate((b"", b'<dimension ref="A1"/>')):
            p = edit(self.src, os.path.join(self.d, f"dim{k}.xlsx"), lambda d: re.sub(rb"<dimension[^>]*/>", new, d))
            wb = tables.open_book(p)
            self.assertEqual((wb.worksheets[0].max_row, wb.worksheets[0].max_column), (61, 4))
            wb.close()
            self.assertEqual({n: v["rows"] for n, v in self.split(p)["by_group"].items()}, {n: 22 for n in WHO})

    def test_拖着大片空行_只看有内容的(self):
        p = edit(self.src, os.path.join(self.d, "tail.xlsx"), tail(9000, 1048576))
        wb = tables.open_book(p)
        self.assertEqual(wb.worksheets[0].max_row, 61)
        self.assertLessEqual(wb.worksheets[0].max_column, 300)
        wb.close()
        full = splitter.open_full(p)
        self.assertEqual(full.worksheets[0].max_row, 61)
        self.assertEqual(full.worksheets[0]["A5"].fill.fgColor.rgb, "00FFFF00")
        full.close()

    def test_留着给人填的几行空格子还在(self):
        p = edit(self.src, os.path.join(self.d, "few.xlsx"), tail(30, 91))
        wb = splitter.open_full(p)
        self.assertEqual(wb.worksheets[0].max_row, 91)
        wb.close()

    def test_三十万空行_内存不涨(self):
        """整张读要占四百多 MB；真到一百万行，后台就把电脑拖死了。"""
        p = edit(self.src, os.path.join(self.d, "huge.xlsx"), tail(300000, 1048576))
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nfrom mailbot import splitter, tables\nimport tracemalloc; tracemalloc.start()\n"
                "tables._table_digest(sys.argv[2], 9000); splitter.look(sys.argv[2], [{'name': '苏晴', 'aliases': ['苏晴'], 'kind': 'group'}]); splitter.open_full(sys.argv[2]).close()\n"
                "print(tracemalloc.get_traced_memory()[1] >> 20)")
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", code, ROOT, p], capture_output=True, text=True, timeout=300, env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertLess(int(r.stdout.strip().splitlines()[-1]), 120)

    def test_表头上面有别人的数据_不带进去(self):
        """以前表头上面那几行原样留给每个人，里面要是有真数据，就整批被复核拦下。"""
        wb = openpyxl.load_workbook(self.src)
        wb["明细"].insert_rows(1)
        for c, v in enumerate(["模板行", "王二", "部门1", 999], 1):
            wb["明细"].cell(1, c, v)
        p = os.path.join(self.d, "above.xlsx")
        wb.save(p)
        by = self.split(p)["by_group"]
        self.assertEqual({n: bool(v.get("blocked")) for n, v in by.items()}, {n: False for n in WHO})
        for n in ("苏晴", "孙三"):
            t = str(cells(by[n]["file"]))
            self.assertNotIn("王二", t)
            self.assertNotIn("999", t)
        self.assertIn("999", str(cells(by["王二"]["file"])))

    def test_别的表有同名的列_一起按它拆(self):
        by = self.split(self.src)["by_group"]
        for n in WHO:
            got = cells(by[n]["file"])
            self.assertEqual(set(got), {"明细", "汇总"})
            self.assertEqual([w for w in WHO if w != n and w in str(got)], [])

    def test_瘦身和老办法_结果一模一样(self):
        a = self.split(self.src)["by_group"]
        with mock.patch.object(splitter, "_thin", side_effect=ValueError("不瘦身")):
            b = self.split(self.src)["by_group"]
        for n in WHO:
            self.assertEqual(cells(a[n]["file"]), cells(b[n]["file"]))
            self.assertEqual(a[n]["rows"], b[n]["rows"])

    def test_复核仍然会拦下别人的数据(self):
        """省内存不能放松复核：故意多留一行别人的，必须拦下。"""
        p = self.split(self.src)["by_group"]["苏晴"]["file"]
        wb = openpyxl.load_workbook(p)
        wb["明细"].append(["混进来的", "王二", "部门1", 5])
        wb.save(p)
        v = splitter.verify_split(p, [("明细", 2, 2), ("汇总", 2, 2)], {"苏晴"}, splitter.Matcher(TG))
        self.assertFalse(v["ok"])
        self.assertIn("王二", str(v["problems"]))


class 读表只有一个入口(unittest.TestCase):
    def test_不直接打开(self):
        """自己调 load_workbook，遇到一百万空行或没写范围的表就会撑爆内存、读成空表。"""
        for f in glob.glob(os.path.join(ROOT, "mailbot", "*.py")):
            n = os.path.basename(f)
            with open(f, encoding="utf-8") as fh:
                got = [x.strip() for x in fh if "load_workbook(" in x and '"""' not in x]
            want = {"tables.py": 1, "splitter.py": 2, "collect.py": 1}.get(n, 0)
            self.assertEqual(len(got), want, f"{n} 要用 tables.open_book / splitter.open_full：{got}")

    def test_打开的数据库用完都要关(self):
        """没关的话 Windows 上文件一直被占着：换数据位置、清理会失败。with 连接 只提交、不关闭，不算。"""
        import ast
        bad = []
        for f in glob.glob(os.path.join(ROOT, "mailbot", "*.py")):
            with open(f, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for fn in [x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef) and x.name not in ("_conn", "_db", "__init__")]:
                name = lambda c: getattr(c.func, "attr", getattr(c.func, "id", "")) if isinstance(c, ast.Call) else ""
                opens = [x for x in ast.walk(fn) if name(x) == "_conn" or name(x) == "connect" and getattr(getattr(x.func, "value", None), "id", "") == "sqlite3"]
                shut = [x for t in ast.walk(fn) if isinstance(t, ast.Try) for y in t.finalbody for x in ast.walk(y) if name(x) == "close"]
                if opens and not shut or any(name(i.context_expr) == "_conn" for w in ast.walk(fn) if isinstance(w, ast.With) for i in w.items):
                    bad.append(f"{os.path.basename(f)} {fn.name}")
        self.assertEqual(bad, [])

    def test_模块里没有的函数不许调(self):
        """1.3.1 调了一个已经搬走的函数，附件内容就读不出来了；只在用到时才报错，所以这里全查一遍。"""
        import ast
        import importlib
        names = {os.path.basename(f)[:-3] for f in glob.glob(os.path.join(ROOT, "mailbot", "*.py"))} - {"__init__", "__main__"}
        bad = []
        for n in sorted(names):
            with open(os.path.join(ROOT, "mailbot", n + ".py"), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            alias = collections.defaultdict(set)
            for x in ast.walk(tree):
                if isinstance(x, ast.ImportFrom) and x.level == 1 and not x.module:
                    for a in x.names:
                        if a.name in names:
                            alias[a.asname or a.name].add(a.name)
            taken = {x.id for x in ast.walk(tree) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)} | {x.arg for x in ast.walk(tree) if isinstance(x, ast.arg)}
            for x in ast.walk(tree):
                if isinstance(x, ast.Attribute) and isinstance(x.ctx, ast.Load) and isinstance(x.value, ast.Name) and x.value.id in alias and x.value.id not in taken:
                    for real in alias[x.value.id]:
                        try:
                            m = importlib.import_module("mailbot." + real)
                        except ImportError:                              # 只在 Windows 上有的
                            continue
                        if not hasattr(m, x.attr) and not hasattr(m, "__getattr__"):
                            bad.append(f"{n}.py:{x.lineno} {real}.{x.attr}")
        self.assertEqual(bad, [])


class 单独的进程(unittest.TestCase):
    def test_做完就还_出错照样报(self):
        self.assertEqual(osutil.aside(len, "abc", when=False), 3)
        self.assertNotEqual(osutil.aside(os.getpid), os.getpid())
        with self.assertRaises(ZeroDivisionError):
            osutil.aside(divmod, 1, 0)


class 转换(unittest.TestCase):
    def test_转过的不重复转_原文件变了再转_同名的不串(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/a"), os.makedirs(d + "/out")
            p = d + "/a/名单.csv"
            with open(p, "w", encoding="utf-8") as f:
                f.write("姓名,数量\n苏晴,1\n")
            out = forward.csv_to_xlsx(p, d + "/out")
            t = os.path.getmtime(out)
            os.utime(out, (t - 100, t - 100))
            self.assertEqual(os.path.getmtime(forward.csv_to_xlsx(p, d + "/out")), os.path.getmtime(out))
            self.assertLess(os.path.getmtime(out), t)
            with open(p, "w", encoding="utf-8") as f:
                f.write("姓名,数量\n王二,22\n")
            forward.csv_to_xlsx(p, d + "/out")
            self.assertIn("王二", str(cells(out)))
            self.assertEqual([x for x in os.listdir(d + "/out") if ".tmp" in x], [])


class 诊断(unittest.TestCase):
    def test_自己占内存多要写出来(self):
        got = {"busy": [("pythonw", 1, 1617)], "memory": {"total": 16, "free": 8, "boot": ""}}
        self.assertIn("MindDesk 占着 1617 MB", " ".join(wincheck.judge(got)))
        self.assertNotIn("MindDesk 占着", " ".join(wincheck.judge(dict(got, busy=[("pythonw", 1, 150)]))))


if __name__ == "__main__":
    unittest.main()
