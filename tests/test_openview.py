"""拆出来、合出来的表，对方用 Excel、WPS 打开就能看到内容。
表里记着「从第几行开始显示、冻结到哪儿」，删了行以后这些都要跟着改：冻结以后，冻结线上面的行是滚不出来的。数据全是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import openpyxl
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
from openpyxl.worksheet.views import Pane, Selection

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import collect, engine, fillback, forward, splitter  # noqa: E402

WHO = ["甲组", "乙组", "丙组", "丁组"]
TG = [{"name": n, "aliases": [n], "kind": "group"} for n in WHO]
HEAD = ["部门", "客户", "数量"]


def spot(ref):
    c, r = coordinate_from_string(ref or "A1")
    return r, column_index_from_string(c)


def look(ws, top=None, ys=0, xs=0, low=None):
    """照 Excel 存的样子写：从 top 开始显示，冻结 ys 行、xs 列，下面那块滚到了 low。"""
    v = ws.sheet_view
    v.topLeftCell = top
    if ys or xs:
        at = "bottomRight" if ys and xs else "bottomLeft" if ys else "topRight"
        v.pane = Pane(xSplit=xs or None, ySplit=ys or None, topLeftCell=low, activePane=at, state="frozen")
        v.selection = [Selection(pane=at, activeCell=low, sqref=low)]


def unseen(ws):
    """打开以后怎么滚都看不到的内容（藏起来的行列不算）；和一打开停在哪一行。"""
    v = ws.sheet_view
    (top, left), p = spot(v.topLeftCell), v.pane
    ys, xs = (int(p.ySplit or 0), int(p.xSplit or 0)) if p is not None and p.state == "frozen" else (0, 0)
    gone = {c for d in ws.column_dimensions.values() if d.hidden for c in range(d.min or 0, (d.max or 0) + 1)}
    lost = [(r, c) for (r, c), x in ws._cells.items() if x.value is not None and not ws.row_dimensions[r].hidden and c not in gone
            and (ys and r < top or xs and c < left)]
    return lost, (spot(p.topLeftCell) if ys or xs else (top, left))


class 打开就能看到(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def split(self, do, n=30, opts=None, sheets=("明细",)):
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for name in sheets:
            ws = wb.create_sheet(name)
            ws.append(HEAD)
            for i in range(n):
                ws.append([WHO[i % 4], f"客户{i}", i + 1])
        do(wb)
        p = os.path.join(self.d, "总表.xlsx")
        wb.save(p)
        r = splitter.split_excel(p, TG, os.path.join(self.d, "拆"), opts=opts)
        return {k: openpyxl.load_workbook(v["file"]) for k, v in r["by_group"].items() if v.get("file")}

    def ok(self, ws, rows=None):
        lost, at = unseen(ws)
        self.assertEqual(lost, [], ws.sheet_view)
        self.assertLessEqual(at[0], ws.max_row + 1)
        seen = [r for r in range(2, ws.max_row + 1) if ws.cell(r, 2).value and not ws.row_dimensions[r].hidden]
        if rows is not None:
            self.assertEqual(len(seen), rows)
        return at

    def two_part(self, hide=True, gap=0):
        """上面一段旧的藏着，下面一段才是看的：从下面那段的表头冻结。"""
        def do(wb):
            ws = wb["明细"]
            ws.delete_rows(1, 99)
            ws._current_row = 0                                          # 不然会接着原来的行号往下写
            for tag in ("旧", "新"):
                ws.append(HEAD)
                for i in range(40):
                    ws.append([WHO[i % 4], f"{tag}客户{i}", i + 1])
            for r in range(1, 42):
                ws.row_dimensions[r].hidden = hide
            look(ws, f"A{42 + gap}", ys=1, low=f"A{43 + gap}")
        return do

    def test_从藏起来的那段下面冻结_表头还冻着_数据看得见(self):
        for n, wb in self.split(self.two_part()).items():
            ws = wb["明细"]
            self.ok(ws, 11)                                              # 10 行数据和一行表头
            top = spot(ws.sheet_view.topLeftCell)[0]
            self.assertEqual((ws.cell(top, 1).value, int(ws.sheet_view.pane.ySplit), ws.cell(top + 1, 2).value[:1]), ("部门", 1, "新"), n)

    def test_筛选的箭头跟着表头走(self):
        def do(wb):
            self.two_part()(wb)
            wb["明细"].auto_filter.ref = "A42:C82"
        for wb in self.split(do).values():
            ws = wb["明细"]
            self.assertEqual(ws.auto_filter.ref, f"A{spot(ws.sheet_view.topLeftCell)[0]}:C{ws.max_row}")

    def test_上面那段没藏_也不能滚不出来(self):
        for wb in self.split(self.two_part(hide=False)).values():
            self.ok(wb["明细"])

    def test_收到时冻结位置就在数据外面_拆出来是好的(self):
        """别人用别的工具拆过一道，位置早就不对了。"""
        for wb in self.split(self.two_part(gap=300)).values():
            ws = wb["明细"]
            self.ok(ws, 11)
            self.assertEqual(int(ws.sheet_view.pane.ySplit), 1)

    def test_滚到很下面存的_打开从头看(self):
        def do(wb):
            look(wb["明细"], ys=1, xs=1, low="C900")
            look(wb["整张"], top="A700")
        for wb in self.split(do, opts={"sheets": {"明细": {"col": 1, "mode": "split"}, "整张": {"mode": "all"}}}, sheets=("明细", "整张")).values():
            self.assertEqual(self.ok(wb["明细"]), (2, 2))
            self.assertEqual(self.ok(wb["整张"]), (1, 1))

    def test_左边冻结在外面的列也看得到(self):
        for wb in self.split(lambda wb: look(wb["明细"], top="C1", xs=1, low="D1")).values():
            self.ok(wb["明细"])

    def test_正常的冻结不动(self):
        for wb in self.split(lambda wb: setattr(wb["明细"], "freeze_panes", "B2")).values():
            p = wb["明细"].sheet_view.pane
            self.assertEqual((p.xSplit, p.ySplit, p.topLeftCell, p.state), (1, 1, "B2", "frozen"))

    def test_冻结线落在别人的行里_不会冻住一整屏(self):
        for wb in self.split(lambda wb: look(wb["明细"], ys=25, low="A26")).values():
            ws = wb["明细"]
            self.ok(ws)
            self.assertLess(int(ws.sheet_view.pane.ySplit or 0), 10)

    def test_总表筛着别的组存的_自己的行也看得到(self):
        def do(wb):
            ws = wb["明细"]
            ws.auto_filter.ref = "A1:C31"
            ws.auto_filter.add_filter_column(0, ["甲组"])
            for r in range(2, 32):
                ws.row_dimensions[r].hidden = ws.cell(r, 1).value != "甲组"
        got = self.split(do)
        for n, wb in got.items():
            self.ok(wb["明细"], sum(WHO[i % 4] == n for i in range(30)))
        self.assertFalse(got["乙组"]["明细"].auto_filter.filterColumn)

    def test_只藏了几行的_照旧藏着(self):
        def do(wb):
            for r in (2, 3, 4, 5):
                wb["明细"].row_dimensions[r].hidden = True
        for wb in self.split(do).values():
            self.assertTrue(wb["明细"].row_dimensions[2].hidden)
            self.assertFalse(wb["明细"].row_dimensions[3].hidden)

    def test_下面的表名标签看得到(self):
        def do(wb):
            wb.views[0].showSheetTabs, wb.views[0].firstSheet = False, 1
        for wb in self.split(do, sheets=("明细", "二")).values():
            self.assertEqual((wb.views[0].showSheetTabs, wb.views[0].firstSheet, wb.views[0].activeTab), (True, 0, 0))

    def test_收上来合成一张_冻结的还是表头(self):
        got = self.split(lambda wb: look(wb["明细"], ys=1, xs=1, low="C20"))
        files = []
        for n, wb in got.items():
            f = os.path.join(self.d, f"{n}交回.xlsx")
            wb["明细"].sheet_view.pane.topLeftCell = "C20"             # 对方滚到下面存的
            wb.save(f)
            files.append({"who": n, "label": n, "name": n, "file": f, "time": ""})
        out = self.merged(files)
        p = out["明细"].sheet_view.pane
        self.assertEqual((int(p.xSplit), int(p.ySplit), p.topLeftCell), (1, 1, "B2"))
        self.ok(out["明细"])

    def merged(self, files):
        out = os.path.join(self.d, "合并.xlsx")
        w = {"msg_id": "没有这封", "collect": {"split": True}}
        cfg = engine.load_config()
        cfg["groups"] = [{"name": n, "contacts": []} for n in WHO]
        collect._stack(w, files, [], [], self.d, out, cfg)
        return openpyxl.load_workbook(out)

    def test_填回总表_插了行冻结的还是表头(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        for i in range(60):
            ws.append([f"旧{i}", i])
            ws.row_dimensions[i + 1].hidden = True
        ws.append(HEAD)
        for i in range(5):
            ws.append([WHO[0], f"客户{i}", i])
        look(ws, "A61", ys=1, low="A62")
        fillback.insert_rows(ws, {30: 3})
        v = ws.sheet_view
        self.assertEqual((v.topLeftCell, v.pane.topLeftCell, ws["A64"].value), ("A64", "A65", "部门"))

    def test_预览里说清楚这张表打开会看不到(self):
        self.split(self.two_part(gap=300))
        p = os.path.join(self.d, "总表.xlsx")
        self.assertEqual(forward.preview_path(p, "总表.xlsx")["sheets"][0]["lost"], 41)
        self.split(self.two_part())                                      # 藏起来的本来就不给看，不算
        self.assertEqual(forward.preview_path(p, "总表.xlsx")["sheets"][0]["lost"], 0)

    @unittest.skipUnless(shutil.which("node"), "没有安装 node")
    def test_预览页面上看得到这句提醒(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mailbot", "static", "app.js"), encoding="utf-8") as f:
            js = f.read()
        i = js.index("function renderPreview()")
        code = js[i:js.index("async function openFileExt", i)] + r"""
const box={innerHTML:''},$=()=>box,esc=x=>String(x??''),ic=()=>'',jsArg=JSON.stringify,emptyBox=x=>x;let PV;
const show=x=>{PV={name:'表.xlsx',si:0,sheets:[{name:'一',rows:[{r:1,h:false,c:['部门']}],total:1,hidden_rows:0,hcols:[],lost:0,lost_cols:0,...x}]};renderPreview();return (box.innerHTML.match(/打开时(.*?)看不到/)||[])[1]||''};
console.log(JSON.stringify([show({}),show({lost:8}),show({lost:8,lost_cols:2}),show({lost:undefined,lost_cols:undefined})]))"""
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.stdout.strip(), '["","上面 8 行","上面 8 行、左边 2 列",""]', r.stderr[-900:])


if __name__ == "__main__":
    unittest.main()
