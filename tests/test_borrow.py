"""有的表没写归谁、只写了他管的地区或客户：从同时写着两样的表里学出对应关系再拆。宁可不发，也不能发错人。数据全是编的。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import os
import random
import sys
import tempfile
import unittest

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot import splitter  # noqa: E402

AREA = ["浙江", "江苏", "山东", "福建", "湖南", "湖北", "四川", "云南", "吉林", "甘肃"]
WHO = ["苏晴", "王二", "孙三"]
OWN = {a: WHO[i % 3] for i, a in enumerate(AREA)}


class 学对应关系(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.t.cleanup()

    def split(self, sheets, who=WHO, lead="明细", col=1, more=None, merge=(), **opts):
        """sheets：{表名: [行…]}。按 lead 这张表的第 col 列拆，返回 (结果, {人: {表名: 行}})。"""
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for n, rows in sheets.items():
            ws = wb.create_sheet(n)
            for r in rows:
                ws.append(r)
        for n, ref in merge:
            wb[n].merge_cells(ref)
        p = os.path.join(self.t.name, "表.xlsx")
        wb.save(p)
        r = splitter.split_excel(p, [{"name": n, "aliases": [n], "kind": "group"} for n in who], tempfile.mkdtemp(dir=self.t.name),
                                 opts=dict({"sheets": dict({lead: {"col": col, "mode": "split"}}, **(more or {}))}, **opts))
        out = {}
        for n, v in r["by_group"].items():
            self.assertFalse(v.get("blocked"), v)
            out[n] = {}
            if v.get("file"):
                b = openpyxl.load_workbook(v["file"])
                out[n] = {ws.title: [[c for c in x] for x in ws.iter_rows(values_only=True)] for ws in b.worksheets}
                b.close()
        return r, out

    def main(self, own=OWN, n=3):
        return [["负责人", "地区", "客户", "数量"]] + [[p, a, f"{a}客户{k}", k * 7 + 1] for a, p in own.items() for k in range(n)]

    def info(self, r, name):
        return next(s for s in r["check"]["sheets"] if s["sheet"] == name)

    def test_只写了地区的表_按学到的负责人拆(self):
        r, out = self.split({"明细": self.main(), "目标": [["地区", "目标"]] + [[a, i * 100] for i, a in enumerate(AREA)]})
        for n in WHO:
            self.assertEqual({x[0] for x in out[n]["目标"][1:]}, {a for a in AREA if OWN[a] == n})
        self.assertEqual(self.info(r, "目标")["via"]["by"], "地区")
        self.assertIn("没写负责人，按「地区」找到对应的人来拆", "".join(r["notes"]))

    def test_部门和客户也一样_不认死地区(self):
        dept = {"市场部": "苏晴", "研发部": "王二", "财务部": "孙三", "采购部": "苏晴"}
        r, out = self.split({"明细": [["姓名", "部门", "金额"]] + [[p, d, 5] for d, p in dept.items() for _ in range(3)],
                             "预算": [["部门", "预算"]] + [[d, 9] for d in dept]})
        self.assertEqual({x[0] for x in out["苏晴"]["预算"][1:]}, {"市场部", "采购部"})
        r, out = self.split({"明细": self.main(), "回访": [["客户", "满意度"]] + [[f"{a}客户1", 5] for a in AREA]})
        for n in WHO:
            self.assertEqual({x[0] for x in out[n]["回访"][1:]}, {f"{a}客户1" for a in AREA if OWN[a] == n})

    def test_一个地区对应好几位_不猜_列出来(self):
        rows = self.main() + [["王二", "浙江", "浙江客户9", 1]]
        r, out = self.split({"明细": rows, "目标": [["地区", "目标"]] + [[a, 1] for a in AREA]})
        for n in WHO:
            self.assertNotIn("浙江", str(out[n]["目标"]))
        self.assertEqual(self.info(r, "目标")["via"]["multi"], {"浙江": ["王二", "苏晴"]})
        self.assertIn("浙江（王二、苏晴）", "".join(r["notes"]))
        r, out = self.split({"明细": rows, "目标": [["地区", "目标"]] + [[a, 1] for a in AREA]}, value_map={"浙江": "苏晴"})     # 你定了归谁
        self.assertIn("浙江", str(out["苏晴"]["目标"]))
        self.assertNotIn("浙江", str(out["王二"]["目标"]))

    def test_没学到的地区_不发(self):
        r, out = self.split({"明细": self.main(), "目标": [["地区", "目标"]] + [[a, 1] for a in AREA + ["青海"]]})
        self.assertNotIn("青海", str([v["目标"] for v in out.values()]))
        self.assertEqual(self.info(r, "目标")["unknown"], {"青海": 1})

    def test_别的人也管着_只选了一部分人时不能算到他们头上(self):
        rows = self.main() + [["赵六", "青海", "青海客户", 1], ["赵六", "江苏", "江苏客户", 1]]
        r, out = self.split({"明细": rows, "目标": [["地区", "目标"]] + [[a, 1] for a in AREA + ["青海"]]}, who=["苏晴", "王二"])
        t = str([v["目标"] for v in out.values()])
        self.assertNotIn("青海", t)
        self.assertNotIn("江苏", t)                                                         # 王二和没选的赵六都管江苏

    def test_同一行写着另一位_不发(self):
        rows = [["地区", "目标", "跟进人"]] + [[a, 1, "王二" if a == "浙江" else OWN[a]] for a in AREA]
        rows[0][2] = "备注"
        r, out = self.split({"明细": self.main(), "目标": rows})
        self.assertNotIn("浙江", str([v["目标"] for v in out.values()]))
        self.assertIn("浙江", self.info(r, "目标")["via"]["clash"])

    def test_写着名字但没有列名的那一列_直接按它拆(self):
        t = [["地区", "目标", None]] + [[a, 1, OWN[a]] for a in AREA] + [["青海", 1, "王二"], ["合计", 11, None]]
        r, out = self.split({"明细": self.main(), "目标": t})
        self.assertIn("青海", str(out["王二"]["目标"]))
        self.assertNotIn("青海", str(out["苏晴"]["目标"]))
        self.assertIn("C 列写着名字（没有列名）", "".join(r["notes"]))
        for n in WHO:
            self.assertEqual({x[0] for x in out[n]["目标"][1:]} - {"青海"}, {a for a in AREA if OWN[a] == n})
        r, out = self.split({"明细": self.main(), "人数": [["地区", "人数"], ["青海", 3], ["浙江", 5]], "目标": t})     # 青海归谁只有「目标」写了，「人数」也用得上
        self.assertIn("青海", str(out["王二"]["人数"]))

    def test_左右并排两块没对齐_不带出别人的(self):
        b = AREA[1:] + AREA[:1]
        r, out = self.split({"明细": self.main(), "目标": [["地区", "目标", None, "地区", "完成"]] + [[a, 1, None, x, 2] for a, x in zip(AREA, b)]})
        for n in WHO:
            t = str(out[n].get("目标", ""))
            self.assertEqual([a for a in AREA if a in t and OWN[a] != n], [])

    def test_合并单元格_同组只写一次_都按整块算(self):
        rows, at, merge = [["负责人", "地区", "数量"]], 2, []
        for a in AREA:                                                                     # 浙江这一块里有两位
            for k in range(3):
                rows.append(["王二" if a == "浙江" and k == 2 else OWN[a], a if k == 0 else None, k])
            merge.append(("明细", f"B{at}:B{at + 2}"))
            at += 3
        for m in (merge, ()):
            r, out = self.split({"明细": rows, "目标": [["地区", "目标"]] + [[a, 1] for a in AREA]}, merge=m)
            self.assertNotIn("浙江", str([v["目标"] for v in out.values()]))
            self.assertIn("江苏", str(out["王二"]["目标"]))

    def test_状态备注这类列_不能拿来认人(self):
        st = {"苏晴": "进行中", "王二": "已完成", "孙三": "未开始"}
        r, out = self.split({"明细": [["负责人", "状态", "数量"]] + [[n, st[n], 1] for n in WHO], "说明": [["状态", "说明"]] + [[s, "x"] for s in st.values()]})
        self.assertEqual([n for n in WHO if "说明" in out[n]], [])
        r, out = self.split({"明细": [["负责人", "批次", "数量"]] + [[n, st[n], 1] for n in WHO for _ in range(20)], "说明": [["批次", "说明"]] + [[s, "x"] for s in st.values()]})
        self.assertEqual([n for n in WHO if "说明" in out[n]], [])

    def test_只有一个人的表_推不出对应关系(self):
        r, out = self.split({"明细": self.main({a: "苏晴" for a in AREA}), "目标": [["地区", "目标"]] + [[a, 1] for a in AREA + ["青海"]]})
        self.assertNotIn("目标", out["苏晴"])

    def test_你指定整表发或不附_照你的(self):
        t = [["地区", "目标"]] + [[a, 1] for a in AREA]
        r, out = self.split({"明细": self.main(), "目标": t}, more={"目标": {"mode": "drop"}})
        self.assertEqual([n for n in WHO if "目标" in out[n]], [])
        r, out = self.split({"明细": self.main(), "目标": t}, more={"目标": {"mode": "all"}})
        self.assertEqual({len(out[n]["目标"]) for n in WHO}, {len(t)})

    def test_按地区拆时_只写了人的表不会乱拆(self):
        """一个人管好几个地区，反过来推不出是哪个地区。"""
        r, out = self.split({"明细": self.main(), "考勤": [["负责人", "天数"]] + [[n, 20] for n in WHO]}, who=AREA, col=2)
        self.assertEqual([a for a in AREA if "考勤" in out[a]], [])

    def test_随便编的表_永远不会把别人的发出去(self):
        for seed in range(60):
            R = random.Random(seed)
            who, area = R.sample(["苏晴", "王二", "孙三", "李一", "周五"], R.randint(2, 5)), R.sample(AREA, R.randint(3, 10))
            own = {a: {R.choice(who)} for a in area}
            for a in area:
                if R.random() < .15:
                    own[a].add(R.choice(who))
            rows = [[p, a if R.random() < .97 else None, R.choice(["甲", "乙"]), R.randint(1, 99)] for a in area for p in own[a] for _ in range(R.randint(1, 5))]
            R.shuffle(rows)
            tgt = [[a + R.choice(["", "省"]), R.randint(1, 9), R.choice(["甲", "乙"])] for a in area + ["青海"] for _ in range(R.randint(1, 3))]
            R.shuffle(tgt)
            if R.random() < .4:
                tgt.append(["合计", 100, None])
            pick = R.sample(who, R.randint(1, len(who)))
            r, out = self.split({"明细": [["负责人", "地区", "类别", "数量"]] + rows, "目标": [["地区", "目标", "类别"]] + tgt}, who=pick)
            seen = {(p, a) for p, a, *_ in rows if a}
            for n in pick:
                for x in (out[n].get("目标") or [])[1:]:
                    a = (x[0] or "").replace("省", "")
                    self.assertEqual({p for p, b in seen if b == a}, {n}, (seed, n, a))

    def test_写邮件时指定的归属_真的按它发(self):
        """说不准归谁的，选了给谁就进谁那一份；选给没勾选的人，就谁也不发。"""
        from mailbot import newmail
        rows = self.main() + [["王二", "浙江", "甲", 5]]
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "明细"
        [ws.append(r) for r in rows]
        t = wb.create_sheet("目标")
        [t.append(r) for r in [["地区", "目标"]] + [[a, i] for i, a in enumerate(AREA + ["青海"])]]
        p = os.path.join(self.t.name, "分工.xlsx")
        wb.save(p)
        old = newmail._table, newmail.UP_DIR
        newmail._table, newmail.UP_DIR = lambda f: p, self.t.name          # 别写进正式目录
        try:
            also = splitter.look(p, [], "明细", 1)[5]
            self.assertEqual([(a["sheet"], a["how"], sorted(a["ask"])) for a in also], [("目标", "via", sorted(["浙江", "青海"]))])
            self.assertEqual(sorted(also[0]["ask"]["浙江"]), sorted(["苏晴", "王二"]))

            def got(who, vals):
                by, _ = newmail.split_pieces("x", "明细", 1, [{"name": n, "values": [n]} for n in who], vals)
                out = {}
                for n in who:
                    self.assertFalse(by[n]["blocked"], (n, by[n]["blocked"]))
                    w = openpyxl.load_workbook(by[n]["file"])
                    out[n] = {r[0] for r in w["目标"].iter_rows(min_row=2, values_only=True)} & {"浙江", "青海"} if "目标" in w.sheetnames else set()
                return out
            self.assertEqual(got(WHO, {}), {"苏晴": set(), "王二": set(), "孙三": set()})
            self.assertEqual(got(WHO, {"浙江": "苏晴", "青海": "孙三"}), {"苏晴": {"浙江"}, "王二": set(), "孙三": {"青海"}})
            self.assertEqual(got(["苏晴", "王二"], {"浙江": "王二", "青海": "孙三"}), {"苏晴": set(), "王二": {"浙江"}})
            self.assertEqual(got(["苏晴"], {"浙江": "苏晴"}), {"苏晴": {"浙江"}})
        finally:
            newmail._table, newmail.UP_DIR = old


if __name__ == "__main__":
    unittest.main()
