"""收表：拆出去、交回来、填回总表、谁交了谁没交、收齐自动合并。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import os
import random
import shutil
import sys
import tempfile
import unittest
from copy import deepcopy as cp
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import openpyxl                                                       # noqa: E402
from openpyxl.styles import PatternFill                               # noqa: E402

from mailbot import collect, engine, fillback, mail, newmail, notices, splitter, waits                                # noqa: E402

HEAD = ["部门", "项目", "目标", "完成", "完成率", "说明"]


def save(path, rows, **more):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = more.get("title", "数据")
    for r in rows:
        ws.append(r)
    if more.get("do"):
        more["do"](wb, ws)
    wb.save(path)
    return path


def table(path, sheet=None):
    wb = openpyxl.load_workbook(path)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    return [[c.value for c in r] for r in ws.iter_rows()]


class 桌面(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def p(self, n):
        return os.path.join(self.d, n)

    def split(self, master, names, col=1):
        r = splitter.split_excel(master, [{"name": n, "aliases": [], "kind": "group"} for n in names], self.p("拆"), opts={"sheets": {"数据": {"col": col, "mode": "split"}}})
        return {n: v["file"] for n, v in r["by_group"].items()}

    def back(self, sent, do, name=None):
        wb = openpyxl.load_workbook(sent)
        do(wb.worksheets[0])
        f = self.p(name or f"交回{random.random()}.xlsx")
        wb.save(f)
        return f

    def fill(self, master, parts, first=2, col=1):
        out = self.p(f"总{random.random()}.xlsx")
        r = fillback.fill(master, out, [dict({"who": w, "label": n, "sent": s, "back": b, "time": str(i)}) for i, (w, n, s, b) in enumerate(parts)], {"数据": (first, col)})
        return r, out


class 填回总表(桌面):
    def setUp(self):
        super().setUp()
        rows = [HEAD, ["研发部", "甲", 10, None, "=D2/C2", None], ["客服部", "乙", 20, None, "=D3/C3", None], ["研发部", "丙", 30, None, "=D4/C4", None],
                ["客服部", "丁", 40, None, "=D5/C5", None], ["合计", None, "=SUM(C2:C5)", "=SUM(D2:D5)", None, None]]
        self.m = save(self.p("总表.xlsx"), rows)
        self.s = self.split(self.m, ["研发部", "客服部"])

    def test_按原来的位置填回去_公式和顺序都不动(self):
        def a(ws):
            ws["D2"], ws["D3"], ws["F3"] = 5, "1,200", "追加了"
        def b(ws):
            ws["D2"], ws["D3"] = 7, 8
        r, out = self.fill(self.m, [("李工", "研发部", self.s["研发部"], self.back(self.s["研发部"], a)), ("王姐", "客服部", self.s["客服部"], self.back(self.s["客服部"], b))])
        t = table(out)
        self.assertEqual([x[3] for x in t[1:5]], [5, 7, 1200, 8])
        self.assertEqual((t[1][4], t[5][3], t[3][5]), ("=D2/C2", "=SUM(D2:D5)", "追加了"))
        self.assertEqual((r["filled"], r["notes"], r["same"], r["blank"].get("王姐")), (5, [], [], None))

    def test_排过序_插了列_改了名的也认得(self):
        def a(ws):
            ws.insert_cols(3)
            ws["C1"] = "备注"
            rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
            rows[0][4], rows[1][4], rows[1][2] = 1, 2, "丙的备注"
            for i, row in enumerate(reversed(rows), 2):
                for j, v in enumerate(row, 1):
                    ws.cell(i, j).value = v
            ws.title = "我的数据"
        r, out = self.fill(self.m, [("李工", "研发部", self.s["研发部"], self.back(self.s["研发部"], a))])
        t = table(out)
        self.assertEqual([x[3] for x in t[1:5]], [1, None, 2, None])
        self.assertEqual((t[0][6], t[3][6]), ("备注", "丙的备注"))

    def test_加了行_接在他那段后面_合计跟着变(self):
        def b(ws):
            ws["D2"], ws["D3"] = 7, 8
            ws["G1"] = "负责人"
            ws.append([None, "新项目", 5, 5, None, "新写的说明", "王姐"])
            ws.append(["合计", None, 65, 20])
        r, out = self.fill(self.m, [("王姐", "客服部", self.s["客服部"], self.back(self.s["客服部"], b))])
        t = table(out)
        self.assertEqual((t[0][6], t[5]), ("负责人", ["客服部", "新项目", 5, 5, "=D6/C6", "新写的说明", "王姐"]))
        self.assertEqual(t[6][:4], ["合计", None, "=SUM(C2:C6)", "=SUM(D2:D6)"])
        self.assertIn("加了 1 行", "".join(r["notes"]))
        self.assertIn("合计行没有放进总表", "".join(r["notes"]))

    def test_可疑的都列出来_不自作主张(self):
        def a(ws):
            ws["C2"], ws["D2"], ws["B3"], ws["E2"], ws["A3"] = 99, "约五成", None, 0.5, "客服部"
        r, out = self.fill(self.m, [("李工", "研发部", self.s["研发部"], self.back(self.s["研发部"], a)),
                                    ("王姐", "客服部", self.s["客服部"], self.back(self.s["客服部"], lambda ws: [ws.cell(i, 4, i) for i in (2, 3)]))])
        t, n = table(out), "\n".join(r["notes"])
        self.assertEqual((t[1][2], t[3][1], t[3][0], t[1][4]), (99, "丙", "研发部", "=D2/C2"))
        for w in ("10 → 99", "清空了", "用来分人", "保留公式", "不是数字"):
            self.assertIn(w, n)
        self.assertEqual(r["blank"], {"李工": ["数据 D4"]})

    def test_没填就交回_少了行_两个人填得不一样(self):
        same = self.back(self.s["研发部"], lambda ws: None)
        r, _ = self.fill(self.m, [("李工", "研发部", self.s["研发部"], same)])
        self.assertEqual((r["same"], r["filled"]), (["李工"], 0))
        def one(ws):
            ws["D2"] = 1
            ws.delete_rows(3)
        two = self.back(self.s["研发部"], lambda ws: ws.__setitem__("D2", 2))
        r, out = self.fill(self.m, [("李工", "研发部", self.s["研发部"], self.back(self.s["研发部"], one)), ("赵工", "研发部", self.s["研发部"], two)])
        self.assertEqual(table(out)[1][3], 2)
        self.assertIn("少了 1 行", "".join(r["notes"]))
        self.assertIn("先用了后交的", "".join(r["notes"]))

    def test_重复交_以最后一次为准(self):
        x = [self.back(self.s["研发部"], lambda ws, v=v: (ws.__setitem__("D2", v), ws.append(["研发部", "加的", v]))) for v in (1, 2)]
        r, out = self.fill(self.m, [("李工", "研发部", self.s["研发部"], f) for f in x])
        t = table(out)
        self.assertEqual((t[1][3], len(t), r["added"]), (2, 7, 1))

    def test_不是这张表_不硬合(self):
        bad = save(self.p("别的.xlsx"), [["姓名", "电话"], ["张三", 1]])
        with self.assertRaises(fillback.NotFit):
            self.fill(self.m, [("李工", "研发部", self.s["研发部"], bad)])
        self.assertEqual(fillback.quality(self.s["研发部"], bad), 0.0)
        self.assertLess(fillback.quality(self.s["研发部"], self.s["客服部"], {"数据": (2, 1)}), .6)
        self.assertEqual(fillback.quality(self.s["研发部"], self.s["研发部"], {"数据": (2, 1)}), 1.0)


class 复杂的总表(桌面):
    def test_大区合并单元格_两行表头_别的表引用_下拉框(self):
        def do(wb, ws):
            ws.merge_cells("A3:A6")
            ws.merge_cells("C1:D1")
            from openpyxl.worksheet.datavalidation import DataValidation
            from openpyxl.formatting.rule import FormulaRule
            v = DataValidation(type="list", formula1='"是,否"')
            v.add("D3:D6")
            ws.add_data_validation(v)
            ws.conditional_formatting.add("C3:C6", FormulaRule(formula=["C3>5"], fill=PatternFill("solid", start_color="FF0000")))
            ws.auto_filter.ref = "A2:D6"
            w2 = wb.create_sheet("总览")
            w2["A1"], w2["A2"] = "=SUM(数据!C3:C6)", "=数据!C6"
            w2["A3"] = "=\"第3行A5\"&数据!B5"
        m = save(self.p("总表.xlsx"), [["大区", "部门", "一季度", None], [None, None, "数量", "是否"], ["东区", "研发部", None, None], [None, "研发部", None, None],
                                   [None, "客服部", None, None], [None, "客服部", None, None], ["西区", "市场部", 9, "否"]], do=do)
        s = self.split(m, ["研发部", "客服部", "市场部"], col=2)
        def b(ws):
            ws["C3"], ws["D3"], ws["C4"], ws["D4"] = 1, "是", 2, "否"
        def a(ws):
            ws["C3"], ws["C4"], ws["D3"], ws["D4"] = 3, 4, "是", "是"
            ws.append([None, "研发部", 5, "否"])
        r, out = self.fill(m, [("王姐", "客服部", s["客服部"], self.back(s["客服部"], b)), ("李工", "研发部", s["研发部"], self.back(s["研发部"], a))], first=3, col=2)
        t = table(out, "数据")
        self.assertEqual([x[1:4] for x in t[2:]], [["研发部", 3, "是"], ["研发部", 4, "是"], ["研发部", 5, "否"], ["客服部", 1, "是"], ["客服部", 2, "否"], ["市场部", 9, "否"]])
        wb = openpyxl.load_workbook(out)
        ws = wb["数据"]
        self.assertEqual(sorted(str(x) for x in ws.merged_cells.ranges), ["A3:A7", "C1:D1"])
        self.assertEqual((wb["总览"]["A1"].value, wb["总览"]["A2"].value, wb["总览"]["A3"].value), ("=SUM(数据!C3:C7)", "=数据!C7", "=\"第3行A5\"&数据!B6"))
        self.assertEqual((str(ws.data_validations.dataValidation[0].sqref), str(list(ws.conditional_formatting)[0].sqref), ws.auto_filter.ref), ("D3:D7", "C3:C7", "A2:D7"))

    def test_随便填随便动_结果都和直接在总表上改一样(self):
        rnd = random.Random(7)
        for k in range(60):
            names, n = ["甲部", "乙部", "丙部", "丁部"][:rnd.randint(2, 4)], rnd.randint(3, 40)
            rows = [["部门", "编号", "名称", "数量", "备注"]] + [[rnd.choice(names), f"{i:03d}", rnd.choice("红黄蓝绿") + str(rnd.randint(1, 5)), rnd.choice([None, None, i]), None] for i in range(n)]
            if k % 3 == 0:                                                      # 没有编号、好多行一模一样
                rows = [[r[0], None, r[2], None, None] for r in rows[:1]] + [[r[0], None, r[2][0], None, None] for r in rows[1:]]
                rows[0] = ["部门", "编号", "名称", "数量", "备注"]
            m = save(self.p(f"m{k}.xlsx"), rows)
            s, want, parts = self.split(m, names), cp(rows), []
            for who in names:
                mine = [i for i, r in enumerate(rows) if i and r[0] == who]
                if not mine or not s.get(who):
                    continue
                order = list(range(len(mine)))
                if k % 3 and rnd.random() < .5:
                    rnd.shuffle(order)
                vals = {i: (rnd.randint(1000, 9999), rnd.choice([None, "好"])) for i in mine}
                wide = rnd.random() < .3
                def do(ws):
                    got = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
                    for i, row in zip(mine, got):
                        if row[3] is None:
                            row[3] = vals[i][0]
                            want[i][3] = vals[i][0]
                        row[4] = want[i][4] = vals[i][1]
                    for y, o in enumerate(order, 2):
                        for x, v in enumerate(got[o], 1):
                            ws.cell(y, x).value = v
                    if wide:
                        ws.insert_cols(rnd.randint(1, 5))
                parts.append((who, who, s[who], self.back(s[who], do)))
            r, out = self.fill(m, parts)
            self.assertEqual(table(out), want, (k, r["notes"]))


def boxed(n, email, subject, files=(), body="", at=None, name=""):
    return {"id": n, "time": at or (dt.datetime.now() + dt.timedelta(seconds=2)).isoformat(timespec="seconds"), "sender": email, "sender_name": name or email, "subject": subject, "attachments": list(files), "body": body}


class 收表(桌面):
    """从拆总表发出去，到收齐自动合并，全程不碰真邮箱。"""
    def setUp(self):
        super().setUp()
        ppl = [("李工", "li@x.com", "研发部"), ("赵工", "zhao@x.com", "研发部"), ("王姐", "wang@x.com", "客服部"), ("孙总", "sun@x.com", "市场部")]
        self.cfg = {"account": "me@x.com", "directory": [{"name": n, "email": e, "groups": [g]} for n, e, g in ppl], "groups": [], "ai": {"enabled": False}}
        self.st, self.files, self.said, n = {"messages": {}, "todos": {}}, {}, [], iter(range(100, 999))
        def load():
            return cp(self.st)
        def put(s):
            self.st = cp(s)
        def save_atts(mid, d):
            os.makedirs(d, exist_ok=True)
            return [shutil.copy2(f, os.path.join(d, os.path.basename(f))) for f in self.files.get(mid, [])]
        for a in [mock.patch.object(engine, "load_state", load), mock.patch.object(engine, "save_state", put), mock.patch.object(engine, "load_config", lambda: cp(self.cfg)),
                  mock.patch.object(engine, "DATA", self.d), mock.patch.object(newmail, "UP_DIR", self.p("上传")), mock.patch.object(engine, "log", lambda *a: None),
                  mock.patch.object(mail, "create_draft", lambda *a, **k: next(n)), mock.patch.object(mail, "signature_html", lambda *a, **k: ""),
                  mock.patch.object(mail, "save_attachments", save_atts), mock.patch.object(notices, "safe", lambda k, text, *a, **kw: self.said.append(text))]:
            a.start()
            self.addCleanup(a.stop)

    def send(self, body="{称呼}，你好：请填好完成列，周五前回传。", ps=(("研发部", ["li@x.com", "zhao@x.com"]), ("客服部", ["wang@x.com"]), ("市场部", ["sun@x.com"])), **more):
        import base64
        rows = [["部门", "项目", "目标", "完成"], ["研发部", "甲", 10, None], ["客服部", "乙", 20, None], ["市场部", "丙", 30, None], ["研发部", "丁", 40, None], ["合计", None, "=SUM(C2:C5)", "=SUM(D2:D5)"]]
        f = newmail.upload("年度目标.xlsx", base64.b64encode(open(save(self.p("年度目标.xlsx"), rows), "rb").read()).decode())
        d = {"mode": "each", "subject": "年度目标", "body": body, "split_file": f["id"], "files": [f], "split": {"sheet": "数据", "col": 1}, "track": True,
             "pieces": [{"name": n, "to": to, "values": [n], "subject": f"{n}：年度目标填报"} for n, to in ps], **more}
        newmail.save(d)
        for x in self.st["new_mails"].values():
            x["sent"] = True
        self.w = next(iter(self.st["waits"]))
        return self.st["waits"][self.w]

    def sent(self, label):
        return collect._sent(self.st["waits"][self.w])[label][0]

    def comes(self, m, file=None, rows=None):
        if file:
            self.files[m["id"]] = [file]
            m["attachments"] = [os.path.basename(file)]
        self.st["messages"][m["id"]] = dict(m, category="todo", todo_id="t" + m["id"])
        self.st["todos"] = {"t" + m["id"]: {"id": "t" + m["id"], "status": "open", "msg_ids": [m["id"]]}}
        n = waits.match_replies(self.st, [m])
        collect.sweep()
        return n

    def filled(self, label, name="交回.xlsx", *vals):
        def do(ws):
            for i, v in enumerate(vals, 2):
                ws.cell(i, 4).value = v
        return self.back(self.sent(label), do, name)

    def left(self):
        return waits.still(self.st["waits"][self.w])

    def test_收齐自动合并_补交再合并_主题各不一样也对得上(self):
        w = self.send()
        self.assertTrue(w["collect"]["need"])
        self.assertEqual(self.comes(boxed("r0", "li@x.com", "回复：研发部：年度目标填报", body="收到，明天给你")), 0)       # 先回一句话：不算交
        self.assertEqual((self.st["waits"][self.w]["people"]["li@x.com"]["said_msg"], len(self.left())), ("r0", 4))
        self.assertEqual(self.comes(boxed("r1", "zhao@x.com", "回复：研发部：年度目标填报"), self.filled("研发部", "a.xlsx", 1, 2)), 1)
        self.assertEqual(sorted(self.left()), ["sun@x.com", "wang@x.com"])                                         # 同一份有一个人交了就行
        self.comes(boxed("r2", "wang@x.com", "表填好了"), self.filled("客服部", "年度目标-客服部(1).xlsx", 3))              # 换了主题，文件名对得上
        self.assertEqual((self.left(), self.said), (["sun@x.com"], []))
        self.comes(boxed("r3", "wen@y.com", "回复：市场部：年度目标填报", name="小文"), self.filled("市场部", "b.xlsx", 4))      # 同事代交
        self.assertEqual((self.left(), self.st["waits"][self.w]["people"]["sun@x.com"]["by"]), ([], "小文"))
        self.assertEqual((self.st["messages"]["r3"]["category"], self.st["messages"]["r3"]["reply_to_wait"], self.st["todos"]), ("fyi", self.w, {}))
        self.assertTrue(self.st["messages"]["r0"]["ack"])
        m = self.st["waits"][self.w]["merged"]
        self.assertEqual(([x[3] for x in table(m["file"])], m["missing"], m["way"]), (["完成", 1, 3, 4, 2, "=SUM(D2:D5)"], [], "fill"))
        self.assertIn("都交齐了", self.said[0])
        collect.sweep()
        self.assertEqual(len(self.said), 1)                                                                     # 没有新的就不重复合并
        self.comes(boxed("r4", "wang@x.com", "Re: 客服部：年度目标填报", at=(dt.datetime.now() + dt.timedelta(minutes=5)).isoformat(timespec="seconds")), self.filled("客服部", "c.xlsx", 33))
        self.assertEqual(table(self.st["waits"][self.w]["merged"]["file"])[2][3], 33)
        v = waits.view(self.st)[0]
        self.assertEqual((v["left"], v["waiting"], next(p["times"] for p in v["people"] if p["email"] == "wang@x.com")), (0, 0, 2))

    def test_退信_自动回复_没有变化_别的表不算(self):
        self.send()
        self.comes(boxed("b", "postmaster@x.com", "退信：研发部：年度目标填报", body="无法送达 li@x.com"))
        self.assertTrue(self.st["waits"][self.w]["people"]["li@x.com"]["bounced"])
        self.assertEqual(self.comes(boxed("o", "wang@x.com", "自动回复：客服部：年度目标填报")), 0)
        self.comes(boxed("n", "sun@x.com", "回复：市场部：年度目标填报", body="没有变化，按原来的"))
        self.assertNotIn("sun@x.com", self.left())
        self.comes(boxed("x", "wang@x.com", "请看看这个"), save(self.p("报销.xlsx"), [["姓名", "金额"], ["甲", 3]]))              # 他发来的另一张表：打开比过，不是
        self.assertIn("wang@x.com", self.left())
        self.assertFalse(self.st["waits"][self.w].get("maybe"))
        self.comes(boxed("y", "wang@x.com", "数据"), self.filled("客服部", "新建.xlsx", 5))                                    # 主题文件名都变了，内容是这张
        self.assertNotIn("wang@x.com", self.left())

    def test_一人两份_加密打不开_手动传_自己先合并(self):
        self.send(ps=(("研发部", ["li@x.com"]), ("客服部", ["li@x.com"]), ("市场部", ["sun@x.com"])))
        self.assertEqual(self.st["waits"][self.w]["people"]["li@x.com"]["pieces"], ["研发部", "客服部"])
        a, b = self.filled("研发部", "一.xlsx", 1, 2), self.filled("客服部", "二.xlsx", 3)
        self.files["r1"] = [a, b]
        self.comes(boxed("r1", "li@x.com", "回复：客服部：年度目标填报", ["一.xlsx", "二.xlsx"]))
        r = collect.merge(self.w)
        self.assertEqual(([x[3] for x in table(r["file"])][1:5], r["missing"]), ([1, 3, None, 2], ["市场部"]))
        bad = self.p("加密.xlsx")
        open(bad, "wb").write(b"\xd0\xcf\x11\xe0" + b"0" * 600)
        self.comes(boxed("r2", "sun@x.com", "回复：市场部：年度目标填报"), bad)
        self.assertIn("打不开", "".join(self.st["waits"][self.w]["merged"]["notes"]))
        import base64
        collect.hand(self.w, "sun@x.com", "../微信.xlsx", base64.b64encode(open(self.filled("市场部", "z.xlsx", 9), "rb").read()).decode())
        self.assertEqual(table(self.st["waits"][self.w]["merged"]["file"])[3][3], 9)
        self.assertEqual(self.st["waits"][self.w]["merged"]["missing"], [])

    def test_只要确认的_回一句话就算(self):
        w = self.send(body="{称呼}，你好：请核对，有问题告诉我。")
        self.assertFalse(w["collect"]["need"])
        self.assertEqual(self.comes(boxed("r1", "wang@x.com", "回复：客服部：年度目标填报", body="没问题")), 1)

    def test_发同一张空表_各填几行_接在一起写明是谁的(self):
        import base64
        rows = [["姓名", "日期", "事项"], ["示例", "2026-01-01", "写这里"]]
        f = newmail.upload("报名.xlsx", base64.b64encode(open(save(self.p("报名.xlsx"), rows), "rb").read()).decode())
        newmail.save({"mode": "one", "subject": "报名表", "body": "请大家填好回传", "to": ["li@x.com", "wang@x.com"], "files": [f], "track": True})
        self.w = next(iter(self.st["waits"]))
        for i, (e, k) in enumerate((("li@x.com", 2), ("wang@x.com", 1))):
            self.comes(boxed(f"r{i}", e, "回复：报名表"), save(self.p(f"报名{i}.xlsx"), rows + [[f"人{i}{j}", "2026-02-0" + str(j + 1), "事"] for j in range(k)]))
        t = table(self.st["waits"][self.w]["merged"]["file"], "数据")
        self.assertEqual([[r[0], r[3]] for r in t], [["姓名", "谁交的"], ["人00", "李工"], ["人01", "李工"], ["人10", "王姐"]])

    def test_催办写明要交表_催的是没交的(self):
        self.send()
        self.comes(boxed("r1", "zhao@x.com", "回复：研发部：年度目标填报"), self.filled("研发部", "a.xlsx", 1, 2))
        r = waits.remind_preview(self.w)
        self.assertEqual(sorted(r["to"]), ["sun@x.com", "wang@x.com"])
        self.assertIn("把表带上", r["body"])


class 不泄露(桌面):
    def test_最前面几行没认出来的_不当表头发给所有人(self):
        for head in ("部门", "归口"):
            m = save(self.p("t.xlsx"), [[head, "客户", "金额"], ["外包组", "机密客户", 999], [None, "机密二", 5000], ["研发部", "甲", 1], ["客服部", "乙", 2], ["研发部", "丙", 3], ["客服部", "丁", 4]])
            for opts in ({}, {"sheets": {"数据": {"col": 1, "mode": "split"}}}):
                r = splitter.split_excel(m, [{"name": n, "aliases": [], "kind": "group"} for n in ("研发部", "客服部")], self.p("o"), opts=opts)
                for v in r["by_group"].values():
                    self.assertEqual([x[0] for x in table(v["file"])][1:], [os.path.basename(v["file"])[2:5]] * 2, (head, opts))


if __name__ == "__main__":
    unittest.main()
