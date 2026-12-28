"""别人把表直接贴在正文里、一张表里有好几个分组：每个人的邮件里只有自己那几行，样子不变；空白模板每人一份；只有一行的表也认得。

真出过的事：公示邮件的名单贴在正文里，附件是空白的反馈表。自动化拆不了，要么不写，要么把表丢了。
从收信走到发出（realbox），只看最后那封信。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import copy
import io
import os
import re
import unittest
from unittest import mock

import openpyxl
import realbox
import test_passed as base

from mailbot import asks, autorules, bodytable, compose, engine, forward, llm

WHO = [("魏一", "wei@test.cn", "甲区"), ("钱二", "qian@test.cn", "乙区"), ("孙三", "sun@test.cn", "丙区")]
HEAD = ["序号", "区域", "客户编号", "客户名称"]
ROWS = [["1", "甲区", "80801", "样例一号"], ["2", "乙区", "80802", "样例二号"], ["3", "甲区", "80803", "样例三号"], ["4", "丙区", "80804", "样例四号"]]
OF = {"wei@test.cn": ["80801", "80803"], "qian@test.cn": ["80802"], "sun@test.cn": ["80804"]}
SAY = base.para("各部门：请核对下列新增客户，25日前反馈。")
FORM = "附件二：意见反馈表.xlsx"


def nums(t):
    return sorted(set(re.findall(r"8080\d", t)))


class 底子(unittest.TestCase):
    setUp_ = base.转出去.setUp
    get, send = base.转出去.get, base.转出去.send

    def setUp(self):
        self.setUp_()
        self.people()

    def people(self, who=WHO, alias=None):
        cfg = engine.load_config()
        cfg.update(auto_rules=[], learned_rules=[], allow_auto_send=True, groups=[{"name": g, "aliases": (alias or {}).get(g, []), "contacts": [{"name": n, "email": e}]} for n, e, g in who],
                   directory=[{"name": n, "email": e, "groups": [g], "relay": "to"} for n, e, g in who])
        engine.save_config(cfg)

    def xl(self, name, rows, sheets=None, hide=()):
        p = os.path.join(engine.DATA, "来件", name)
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for t, rs in (sheets or {"明细": rows}).items():
            ws = wb.create_sheet(t)
            for r in rs:
                ws.append(r)
            ws.sheet_state = "hidden" if t in hide else "visible"
        wb.save(p)
        return p

    def auto(self, body, files=(), passed=False, subject="公示：新增客户", send=True, ask="", edit=None):
        """设一条「把表拆开，各人只收自己那份」的自动化，再收这封信。返回（发出去的几封, 消息, 邮件编号）。"""
        cfg = engine.load_config()
        cfg["auto_rules"] = []
        engine.save_config(cfg)
        rid = autorules.add("to_group", only=[{"name": "新增客户", "when": "讲新增客户的", "do": "split", "ask": ask}])["id"]
        if send:
            autorules.set_send(rid, True, autorules._now_to(autorules._rule(rid)))

        def answer(ai, p, **k):
            p = p if isinstance(p, str) else p[-1]["content"]
            if "【自动化】" in p:
                return {"hits": [{"i": int(n), "rule": "R0", "cases": ["新增客户"], "why": "新增客户", "sure": True} for n in re.findall(r"^(\d+)｜发件人", p, re.M)], "look": []}
            return {"edits": edit or []} if "【特殊要求】" in p else {}
        a = len(self.box.sent)
        with mock.patch.object(llm, "ready", lambda c: True), mock.patch.object(llm, "ask_json", answer):
            i = self.get(("转发: " if passed else "") + subject, base.page(inner=body, subject=subject) if passed else f"<html><body>{body}</body></html>", files=list(files))
        return self.box.sent[a:], "".join(x["text"] for x in engine.load_state()["notices"] if (x.get("go") or {}).get("mid") == i), i

    def each(self, ms, of=OF, style=True):
        """每个人都只收到自己那几行，只有一遍，还是原来那张表的样子。"""
        self.assertEqual(sorted(m["to"][0] for m in ms), sorted(of))
        for m in ms:
            said = realbox.seen(m["html"])
            self.assertEqual(nums(said), of[m["to"][0]], said)
            self.assertEqual(said.count("客户编号\t客户名称"), 1, said)
            self.assertEqual("#2F6EBA" in m["html"], style)
            self.assertEqual(realbox.wrong(m), [])

    def drafts(self, i):
        return {a["groups"][0]: a for a in engine.load_state()["messages"][i]["actions"] if a["type"] == "relay" and a.get("state") != "gone"}


class 正文里的表(底子):
    def test_各人只收到自己那几行_空白模板每人一份(self):
        for passed in (False, True):
            with self.subTest(passed=passed):
                ms, said, _ = self.auto(SAY + base.tab([HEAD] + ROWS), [self.file], passed)
                self.each(ms)
                self.assertEqual([list(m["bytes"]) for m in ms], [[FORM]] * 3, said)
                self.assertIn("下面的表格是", realbox.seen(ms[0]["html"]))

    def test_没有附件也行_只有一行也行(self):
        self.each(self.auto(SAY + base.tab([HEAD] + ROWS))[0])
        self.each(self.auto(SAY + base.tab([HEAD, ROWS[1]]), [self.file])[0], {"qian@test.cn": ["80802"]})

    def test_正文和附件都有表_各拆各的(self):
        ms, _, _ = self.auto(SAY + base.tab([HEAD] + ROWS), [self.xl("名单.xlsx", [HEAD] + ROWS), self.file])
        self.each(ms)
        for m in ms:
            self.assertEqual(len(m["bytes"]), 2)
            b = next(v for k, v in m["bytes"].items() if k.startswith("名单"))
            self.assertEqual(nums(str(list(openpyxl.load_workbook(io.BytesIO(b)).active.values))), OF[m["to"][0]])

    def test_合并的格子_两张表(self):
        cell = lambda t, x="": f'<td style="background:#2F6EBA"{x}>{t}</td>'
        merged = "<table><thead><tr>" + "".join(cell(h) for h in HEAD) + "</tr></thead><tbody><tr>" + cell("1") + cell("甲区", ' rowspan="2"') + cell("80801") + cell("样例一号") + "</tr><tr>" + cell("2") + cell("80803") + cell("样例三号") \
            + "</tr><tr>" + cell("3") + cell("乙区") + cell("80802") + cell("样例二号", " rowspan=2") + "</tr><tr>" + cell("4") + cell("丙区") + cell("80804") + "</tr></tbody></table>"
        ms, _, _ = self.auto(SAY + merged)
        self.each(ms)
        by = {m["to"][0]: realbox.seen(m["html"]) for m in ms}
        self.assertIn('rowspan="2"', next(m["html"] for m in ms if m["to"] == ["wei@test.cn"]))
        self.assertIn("80804\t样例二号", by["sun@test.cn"])                    # 竖着合并、第一行归别人的：字还在
        two = base.tab([HEAD] + ROWS[:2]) + "<p>另外：</p>" + base.tab([["区域", "编号", "备注"], ["甲区", "80805", "x"], ["丙区", "80806", "y"]])
        ms, _, _ = self.auto(SAY + two)
        self.assertEqual({m["to"][0]: nums(realbox.seen(m["html"])) for m in ms}, {"wei@test.cn": ["80801", "80805"], "qian@test.cn": ["80802"], "sun@test.cn": ["80806"]})

    def test_认不出归谁的_不自动发(self):
        self.people(WHO[:2])
        ms, said, _ = self.auto(SAY + base.tab([HEAD] + ROWS), [self.file])
        self.assertEqual(ms, [])
        self.assertIn("「丙区」，不知道归谁", said)
        self.people()
        ms, said, _ = self.auto(SAY + base.tab([HEAD + ["对接方"]] + [r + ["乙区" if r[1] == "甲区" else r[1]] for r in ROWS]))      # 别的列里写着别人：不敢发
        self.assertEqual(ms, [], said)

    def test_签名小表不碍事_别的数据表没带要说(self):
        f = self.xl("名单.xlsx", [HEAD] + ROWS)
        ms, said, _ = self.auto(SAY + base.tab([["苏晴", "运营部"], ["电话", "138-0000-1111"]]), [f])
        self.assertEqual((len(ms), "没有带上" in said), (3, False), said)
        ms, said, _ = self.auto(SAY + base.tab([["产品", "单价", "库存"], ["样品一", "12", "30"], ["样品二", "15", "40"]]), [f])
        self.assertEqual((len(ms), "没写归哪个分组，没有带上" in said), (3, True), said)
        self.assertFalse(any("样品一" in realbox.seen(m["html"]) for m in ms))

    def test_特殊要求说不带附件_正文里的表还在(self):
        piece = next(iter(self.drafts(self.auto(SAY + base.tab([HEAD] + ROWS), [self.file], send=False)[2])["甲区"]["inbody"]))
        ms, _, _ = self.auto(SAY + base.tab([HEAD] + ROWS), [self.file], ask="不用带附件", edit=[{"name": g, "files_off": [FORM, piece, piece.replace("甲区", g)]} for _, _, g in WHO])
        self.each(ms)
        self.assertEqual([list(m["bytes"]) for m in ms], [[]] * 3)
        n = "正文里的表格（x）-甲区.xlsx"
        self.assertEqual([asks._off(a, n) for a in ("只发正文，不带附件", "正文里的表格不要带")], [False, True])

    def test_写得怪的表(self):
        t = bodytable.Table('<div><table border=1><caption>甲区乙区</caption><tr><th>区<th>名<tr><td rowspan=9>甲<td>=1+1<tr><td>2<tr></table></div>')
        self.assertEqual(len(t.rows), 4)
        self.assertNotIn("甲区乙区", t.pick([1, 2]))
        self.assertEqual(t.pick([1, 3]).count("甲"), 1)
        ws = openpyxl.Workbook().active
        t.write(ws)
        self.assertEqual((ws["B2"].value, ws["B2"].data_type), ("=1+1", "s"))


class 写好以后再改(底子):
    BAD = [["1", "甲区", "80801", "样例一号"], ["2", "乙区", "80802", "样例二号"], ["3", "新区", "80803", "样例三号"]]

    def html(self, a):
        return self.box.read_html(a["draft_id"])

    def test_改了归属_正文里的表跟着换_别的字不动(self):
        for stiff in (False, True):                                          # 真的 Outlook 有时不让在原处改，要另写一封
            with self.subTest(stiff=stiff):
                _, _, i = self.auto(SAY + base.tab([HEAD] + self.BAD), [self.file], send=False, subject=f"公示：新增客户{'乙' if stiff else '甲'}批")
                was = self.drafts(i)
                self.assertEqual({g: nums(realbox.seen(self.html(a))) for g, a in was.items()}, {"甲区": ["80801"], "乙区": ["80802"]})
                self.box.stiff = stiff
                r = forward.assign(i, "新区", "乙区")
                self.box.stiff = False
                self.assertEqual((r["fail"], r["changed"]), ({}, ["乙区"]), r)
                now = self.drafts(i)
                said = realbox.seen(self.html(now["乙区"]))
                self.assertEqual(nums(said), ["80802", "80803"])
                self.assertEqual((said.count("客户编号\t客户名称"), said.count("钱二，你好")), (1, 1), said)
                self.assertEqual(nums(realbox.seen(self.html(now["甲区"]))), ["80801"])
                self.assertEqual([os.path.basename(f) for f in self.box.draft_files(now["乙区"]["draft_id"])], [FORM])

    def test_回到编辑再更新草稿_表不会变成两张(self):
        _, _, i = self.auto(SAY + base.tab([HEAD] + ROWS), [self.file], send=False)
        d = forward.drafted(i)["甲区"]
        self.assertNotIn("保留内容", d["body"])
        self.assertEqual(len(d["files"]), 2)
        for body, same in ((d["body"], True), (d["body"].replace("请查收", "请核对"), False)):
            forward.prepare(i)
            forward.create(i, [dict(d, group="甲区", body=body, same=same)], replace=True)
            said = realbox.seen(self.html(self.drafts(i)["甲区"]))
            self.assertEqual((nums(said), said.count("客户编号\t客户名称")), (["80801", "80803"], 1), said)
        forward.create(i, [dict(d, group="甲区", files=[FORM], same=True)], replace=True)          # 自己勾掉了那张表
        self.assertEqual(nums(realbox.seen(self.html(self.drafts(i)["甲区"]))), [])


class 空白模板(底子):
    def test_什么算空白(self):
        ok = [("表.xlsx", [["意见", "说明"]]), ("表.xlsx", [["意见反馈表"], ["序号", "意见", "说明"], [1], [2], [3]]), ("附件二：说明模板.xlsx", [["材料清单"], ["单位名称", "", "填写人", ""], ["情况说明", ""], ["", "请写明理由"]])]
        no = [("表.xlsx", [["意见", "说明"], ["同意", "无"]]), ("模板.xlsx", [["单位", "编号"], ["样例", "80801"]]), ("模板.xlsx", [["单位", "金额"], ["样例", 1200]]), ("模板.xlsx", [["单位", "地区"], ["样例", "甲区"]]),
              ("模板.xlsx", [["单位", "地区"], ["样例", "上海"]]), ("表.xlsx", [["状态", "备注", None], ["某单位", "完成", "已核"]]), ("空.xlsx", [])]
        for want, l in ((True, ok), (False, no)):
            for n, rows in l:
                with self.subTest(n, rows=rows):
                    self.assertEqual(forward.blank_form(self.xl(n, rows), ["甲区", "魏一"]), want)
        self.assertFalse(forward.blank_form(self.xl("模板.xlsx", None, {"填写": [["意见", "说明"]], "名单": [["某人", "数据"]]}, hide=["名单"]), []))      # 藏着别的表

    def test_有数据又认不出归谁的_先不发(self):
        ms, said, _ = self.auto(SAY + base.tab([HEAD] + ROWS), [self.xl("别的表.xlsx", [["单位", "金额"], ["样例单位", 1200], ["样例二", 900]])])
        self.assertEqual(ms, [])
        self.assertIn("《别的表.xlsx》没有附上", said)

    def test_一行的表_不能随便认(self):
        cfg = [{"name": g, "aliases": [], "kind": "group"} for _, _, g in WHO]
        from mailbot.splitter import split_excel
        for rows, want in (([HEAD, ROWS[0]], True), ([["说明", "甲区"]], False), ([["标题一", "标题二"], ["甲区", "x"]], False), ([HEAD, ["1", "别处", "80801", "x"]], False)):
            with self.subTest(rows=rows):
                r = split_excel(self.xl("一行.xlsx", rows), copy.deepcopy(cfg), os.path.join(engine.DATA, "拆"))
                self.assertEqual(any(v["rows"] for v in r["by_group"].values()), want)


if __name__ == "__main__":
    unittest.main()
