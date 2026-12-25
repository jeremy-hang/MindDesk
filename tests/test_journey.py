"""从收到信到发出去，完整走一遍，只看最后发出的那封信对不对。邮箱用 realbox：和真的 Outlook 一样签名带网页外壳、草稿换不了附件。

真出过的事都是「每一段单独看都对，连起来发出去就错」：正文没了、签名两遍、信里混进样式代码、写好直接发出从来没发成过。
所以这里不许把「读草稿正文」「发送」换成假的。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import ast
import base64
import datetime as dt
import glob
import io
import os
import re
import shutil
import unittest
from unittest import mock

import openpyxl
import realbox

from mailbot import autorules, boxes, collect, compose, defaults, engine, find, forward, imapbox, library, llm, mail, mailhtml, markup, newmail, outlook, quote, regular, writer

TEAMS = {"设计组": ("d", "李一一"), "研发组": ("y", "周五五"), "测试组": ("t", "吴九九")}
TEXT = "各位好\n1. 附件请核对\n2. 25日前回复我\n苏晴"


def xlsx(name, rows, more=None):
    p = os.path.join(engine.DATA, "来件", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    wb = openpyxl.Workbook()
    wb.active.title = "进度"
    for r in rows:
        wb.active.append(r)
    for t, rs in (more or {}).items():
        w = wb.create_sheet(t)
        for r in rs:
            w.append(r)
    wb.save(p)
    return p


def table(extra=()):
    return [["分组", "经手", "事项", "数量"]] + [[g, f"同事{i}", f"{g}事项{i}", i + 1] for i in range(4) for g in TEAMS] + list(extra)


class 走完整流程(unittest.TestCase):
    def setUp(self):
        for d in ("attachments", "outgoing", "来件"):
            shutil.rmtree(os.path.join(engine.DATA, d), True)
        people = [{"name": w, "email": f"{e}@test.cn", "groups": [n], "relay": "to"} for n, (e, w) in TEAMS.items()]
        engine.save_config(defaults.fill_defaults({
            "account": realbox.ME, "my_name": "林一", "setup_done": True, "signature_name": "标准", "sent_folder_id": 1, "calendar_id": 1, "directory": people,
            "groups": [{"name": p["groups"][0], "contacts": [{"name": p["name"], "email": p["email"]}]} for p in people], "allow_send_after_confirm": True, "allow_auto_send": True}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})
        forward._PREPS.clear()
        compose._OUT.clear()
        engine._SENT.clear()
        engine._STATUS.update(at=0.0, marks={}, since=0.0, owed=True)
        self.box, self.logs = realbox.install(self), []
        p = mock.patch.object(engine, "log", lambda m: self.logs.append(str(m)))
        p.start()
        self.addCleanup(p.stop)
        self.box.arrive("在吗", "林一好，周五一起吃饭。", sender=("z@test.cn", "郑七"), when=dt.datetime.now() - dt.timedelta(hours=3))
        engine.scan()                                      # 第一次同步只收信，不自动处理

    def get(self, subject, text=TEXT, **k):
        i = self.box.arrive(subject, text, **k)
        engine.scan()
        self.assertIn(i, engine.load_state()["messages"])
        return i

    def send(self, ids):
        pre = compose.send_prepare_batch(ids)
        n = len(self.box.sent)
        for x in compose.send_confirm_batch([{"draft_id": p["draft_id"], "token": p["token"]} for p in pre]):
            self.assertTrue(x["ok"], x)
        return self.box.sent[n:]

    def good(self, letters, n=None):
        self.assertTrue(letters, self.logs[-5:])
        if n:
            self.assertEqual(len(letters), n)
        for m in letters:
            self.assertEqual(realbox.wrong(m), [], (m["subject"], realbox.seen(m["html"])[:500]))

    def rows(self, m, sheet="进度"):
        raw = next(v for k, v in m["bytes"].items() if k.endswith(".xlsx"))
        return [tuple(r) for r in realbox.book(raw)[sheet].iter_rows(min_row=2, values_only=True) if any(r)]

    def test_拆分_改归属_发出_一行不多一行不少(self):
        extra = ["外协", "孙", "外协事项", 9]
        i = self.get("汇总进度", files=[xlsx("汇总进度1223.xlsx", table([extra]))])
        p = forward.prepare(i)
        forward.create(i, [dict(it, files=[f["name"] for f in it["files"]]) for it in p["items"]])
        self.assertEqual(forward.assign(i, "外协", "设计组")["changed"], ["设计组"])
        ids = [a["draft_id"] for a in engine.load_state()["messages"][i]["actions"] if a["state"] == "draft"]
        out = self.send(ids)
        self.good(out, 3)
        self.assertEqual(sorted(sum((self.rows(m) for m in out), [])), sorted(tuple(r) for r in table([extra])[1:]))
        for m in out:
            g = next(g for g, (e, _) in TEAMS.items() if m["to"] == [f"{e}@test.cn"])
            self.assertEqual({r[0] for r in self.rows(m)} - {"外协"}, {g})
        self.assertEqual([d["subject"][:8] for d in self.box.drafts.values()], ["【已作废，请删除"])      # 旧的那封没跟着发出去

    def test_回复和转发_原文一个字不少(self):
        i = self.get("数据核对", table=[["事项", "数量"], ["甲", "12"]], files=[xlsx("数据.xlsx", table())])
        for body in ("苏晴好：\n\n数据已核对，没有问题。", "苏晴好：\n\n数据已核对。\n\n" + realbox.SIGN_TEXT):      # AI 有时把签名也写进正文
            for act in ("reply", "forward"):
                for q in (None, True, False):
                    with self.subTest(act=act, q=q, body=body[-8:]):
                        d = compose.save(i, {"action": act, "to": ["su@test.cn"], "cc": ["y@test.cn"], "subject": "数据核对", "body": body, "attach_original": True, **({} if q is None else {"quote": q})})
                        m, = self.send([d["draft_id"]])
                        self.good([m])
                        self.assertEqual(len(m["bytes"]), 1 if act == "forward" else 0)
                        said = realbox.seen(m["html"])
                        for w in ("各位好", "附件请核对", "25日前回复我"):
                            self.assertEqual(w in said, q if q is not None else act == "reply")
                        self.assertEqual("12" in said, act == "forward" or q is not False)

    def test_草稿反复改_再发(self):
        i = self.get("数据核对", table=[["事项", "数量"], ["甲", "12"]])
        for act in ("reply", "forward"):
            did = compose.save(i, {"action": act, "to": ["su@test.cn"], "cc": [], "subject": "数据", "body": "苏晴好：\n\n收到，已核对。"})["draft_id"]
            for k in range(3):
                boxes.update_draft(did, f"数据{k}", boxes.draft_text(did)["body"].replace("收到", "好的，收到", 1))
            m, = self.send([did])
            self.good([m])
            said = realbox.seen(m["html"])
            self.assertEqual((said.count("好的，"), said.count("甲\t12"), m["subject"], "附件请核对" in said), (3, 1, "数据2", act == "reply"))

    def test_发表格让大家填_收齐填回总表(self):
        f = xlsx("总表.xlsx", table())
        with open(f, "rb") as fh:
            up = newmail.upload("总表.xlsx", base64.b64encode(fh.read()).decode())["id"]
        a = newmail.analyze(up)
        made = newmail.save({"mode": "each", "subject": "进度填报", "body": "{称呼}好：\n\n附件请填好后回复我。", "split_file": up, "files": [up], "split": {"sheet": a["sheet"], "col": a["col"]}, "track": True,
                             "pieces": [{"name": v["value"], **{k: v["match"][k] for k in ("to", "names", "cc")}} for v in a["values"]]})
        out = self.send([x["draft_id"] for x in made])
        self.good(out, 3)
        for m in out:
            self.assertEqual((len({r[0] for r in self.rows(m)}), realbox.seen(m["html"])[:3] in {w for _, w in TEAMS.values()}), (1, True))
            name, raw = next(iter(m["bytes"].items()))
            wb = openpyxl.load_workbook(io.BytesIO(raw))
            for r in range(2, wb.active.max_row + 1):
                wb.active.cell(r, 4).value += 100
            p = os.path.join(engine.DATA, "来件", m["to"][0], name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            wb.save(p)
            self.box.arrive("回复：" + m["subject"], "林一好\n1. 已填好\n请查收", sender=(m["to"][0], "对方"), files=[p], when=dt.datetime.now() + dt.timedelta(seconds=2))
        engine.scan()
        r = collect.merge(next(iter(engine.load_state()["waits"])))
        got = [x[3] for x in openpyxl.load_workbook(r["file"]).active.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(got, [x[3] + 100 for x in table()[1:]])

    def test_自动拆分直接发出_再同步不会重发(self):
        rid = autorules.add("split", sender="su@test.cn", keyword="汇总进度")["id"]
        cfg = engine.load_config()
        r = next(x for x in cfg["auto_rules"] if x["id"] == rid)
        r["send_to"] = {g: {"to": [f"{e}@test.cn"], "cc": []} for g, (e, _) in TEAMS.items()}
        r["send"] = autorules._sig(r)
        engine.save_config(cfg)
        self.get("汇总进度", files=[xlsx("汇总进度1224.xlsx", table())])
        engine.scan()
        self.good(self.box.sent, 3)
        self.assertEqual(self.box.drafts, {})

    def test_自动整封转发_直接发出(self):
        rid = autorules.add("forward_to", sender="su@test.cn", keyword="值班安排", to=["d@test.cn"], cc=["y@test.cn"])["id"]
        autorules.set_send(rid, True, {"": {"to": ["d@test.cn"], "cc": ["y@test.cn"]}})
        self.get("12月值班安排", files=[xlsx("值班.xlsx", table())])
        self.good(self.box.sent, 1)
        self.assertIn("25日前回复我", realbox.seen(self.box.sent[0]["html"]))
        self.assertEqual(list(self.box.sent[0]["bytes"]), ["值班.xlsx"])

    def test_到点写好_真的发得出去(self):
        """真出过的事：发送的安全检查只认 compose，定期进展从自己那里发，每次都被拦下，功能上线以后一次都没发成过。"""
        rid = regular.save({"name": "项目周报", "like": [], "to": ["d@test.cn"], "cc": ["y@test.cn"], "every": "week", "days": [dt.datetime.now().weekday()], "gap": 1, "day": 1, "time": "00:01", "about": "", "ask": ""})["id"]
        ai = {"subject": "项目周报", "body": "各位好：\n\n## 进展\n1. 联调完成\n\n" + realbox.SIGN_TEXT, "used": []}
        with mock.patch.object(writer, "model", lambda *a: {}), mock.patch.object(writer, "ask", lambda *a, **k: ai), mock.patch.object(llm, "ready", lambda *a: True), mock.patch.object(regular, "_choose", lambda *a: []):
            regular.note(rid, "联调完成")
            run = regular.write(rid)
            self.good(self.send([newmail.save({"mode": "one", "regular": {"id": rid, "run": run["id"]}, **{k: run[k] for k in ("to", "cc", "subject", "body", "look")}})[0]["draft_id"]]))
            regular.set_send(rid, True)
            for week, change in ((1, None), (2, "关掉")):
                regular.note(rid, "又联调了一次")
                if change:
                    cfg = engine.load_config()
                    cfg["allow_auto_send"] = False
                    engine.save_config(cfg)
                self.assertEqual(regular.tick(dt.datetime.now() + dt.timedelta(days=7 * week)), 1)
                self.good(self.box.sent, 2)                    # 第一周发出；关掉以后只写不发
        self.assertEqual(self.box.drafts, {})

    def test_新邮件_分类和自动化判断同时问AI(self):
        """两样互不依赖，排队问要多等一轮。这里让它们互相等对方：排队的话会超时。"""
        import threading
        from mailbot import accounts, topics
        meet, seen, met = threading.Barrier(2, timeout=5), [], []
        real, box = engine.analyze, object()

        def analyze(m, cfg):
            meet.wait()
            met.append("分类")
            return real(m, cfg)

        def match(cfg, msgs):
            seen.extend(m["subject"] for m in msgs)
            meet.wait()
            met.append("自动化")
            return {}, []
        with mock.patch.object(llm, "ready", lambda *a: True), mock.patch.object(engine, "analyze", analyze), mock.patch.object(topics, "match", match), mock.patch.object(engine, "_retry_ai", lambda *a: None):
            self.get("四季度场地租赁合同")
        self.assertEqual((seen, sorted(met)), (["四季度场地租赁合同"], ["分类", "自动化"]))
        with mock.patch.object(topics, "match", lambda c, m: seen.append(accounts.current()) or ({}, [])), mock.patch.object(autorules, "ai_match", side_effect=RuntimeError("断网")):
            self.assertEqual(engine._which_auto({}, [], box), ({}, {}, []))          # 一样出错不影响另一样
        self.assertIs(seen[-1], box)                                              # 收了几个邮箱时，读附件对着这封所在的那个

    def test_没填的地方_发送前提醒(self):
        did = newmail.save({"mode": "one", "to": ["d@test.cn"], "cc": [], "subject": "开会", "body": "一一好：\n\n会议定在【具体日期】，请{称呼}参加。"})[0]["draft_id"]
        self.assertEqual(compose.send_prepare(did)["gaps"], ["【具体日期】", "{称呼}"])
        i = self.get("【通知】开会", "各位好\n会议定在【三楼】")
        did = compose.save(i, {"action": "reply", "to": ["su@test.cn"], "cc": [], "subject": "回复", "body": "苏晴好：\n\n收到。"})["draft_id"]
        self.assertNotIn("gaps", compose.send_prepare(did))      # 原邮件里的【】不算

    def test_助理也能搜到口语和人名(self):
        self.get("四季度场地租赁合同")
        for q in ("苏晴发的场地租赁的邮件", "苏晴 场地合同", "帮我找一下场地租赁合同"):
            self.assertEqual(library.search(q)[0]["subject"], "四季度场地租赁合同", q)
            self.assertTrue(any(g["k"] == "mail" for g in find.find(q)["groups"]), q)


class Word写的信不丢字(unittest.TestCase):
    """真出过的事：信里有编号列表的，Python 的网页解析器把前面的正文整段吞掉，看信、转发、收信都少一大截。"""
    RAW = realbox.word(TEXT)

    def test_每个读网页格式的地方(self):
        shown = {"看邮件": mailhtml.sanitize(self.RAW)["html"], "转发带原文": quote._load("1", raw=self.RAW)[0]["html"], "直连邮箱收信": imapbox.html_text(self.RAW), "改草稿": markup.from_html(self.RAW)[0]}
        for where, got in shown.items():
            for w in ("各位好", "附件请核对", "25日前回复我", "苏晴"):
                self.assertIn(w, got, where)
        self.assertIn("<![endif]-->", self.RAW)      # 信里真有惹祸的标记。新版 Python 自己修好了解析，所以只认标记，不认「老办法一定出错」
        self.assertNotIn("<![", markup.bare(self.RAW))

    def test_不经过统一清理的不许直接解析(self):
        for f in glob.glob(os.path.join(sandbox.ROOT, "mailbot", "*.py")):
            with open(f, encoding="utf-8") as fh:
                src = fh.read()
            for ln in re.findall(r".*\b\w+\.feed\(.*", src):
                self.assertTrue("bare(" in ln or os.path.basename(f) == "markup.py", f"{os.path.basename(f)}：{ln.strip()}")

    def test_正文带大表格的不截断(self):
        raw = realbox.word("开头", [[f"第{i}行"] + ["数据" * 20] * 6 for i in range(2500)]) + "<p>结尾在这</p>"
        self.assertGreater(len(raw), 900_000)
        self.assertIn("结尾在这", mailhtml.sanitize(raw)["html"])
        cut = mailhtml.clip("<table>" + "<tr><td>格子</td></tr>" * 100 + "</table>", 500)
        self.assertTrue(cut.count("<tr>") == cut.count("</tr>") and "太长" in cut, cut[-80:])

    def test_纯文字里的样式代码去掉_正常的尖括号留着(self):
        self.assertEqual(outlook.plain("邮箱：<color: rgb(5, 99, 193); margin-top: 0px; margin-bottom: 0px;>a@b.cn <https://x.cn> <注意: 周五> <text-decoration:none>完"), "邮箱：a@b.cn <https://x.cn> <注意: 周五> 完")

    def test_以前存下的也洗干净(self):
        with library.opened() as c:
            library._put(c, {"id": "77", "time": "2026-12-01T09:00:00", "subject": "旧信", "body": "林一<color: rgb(5, 99, 193); margin-top: 0px;>签名"})
            c.execute("INSERT INTO cards_fts(id, subject) VALUES('没有这张卡片', '多余')")
            c.execute("DELETE FROM meta WHERE k='washed'")
        library._wash()
        with library.opened() as c:
            self.assertEqual([c.execute(f"SELECT body FROM {t} WHERE id='77'").fetchone()[0] for t in ("cards", "cards_fts")], ["林一签名"] * 2)
            self.assertEqual(c.execute("SELECT count(*) FROM cards_fts WHERE id='没有这张卡片'").fetchone()[0], 0)


class 发送只有一个出口(unittest.TestCase):
    def test_只有compose的两个函数会发(self):
        """各个邮箱的发送函数只认这两个调用者：别处写了也发不出去，还会骗人说「不确定发出去没有」。"""
        at = []
        for f in glob.glob(os.path.join(sandbox.ROOT, "mailbot", "*.py")):
            with open(f, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for fn in [x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef)]:
                at += [(os.path.basename(f), fn.name) for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "send_confirmed_draft"]
        self.assertEqual(sorted(at), [("compose.py", "send_auto"), ("compose.py", "send_confirm")])


if __name__ == "__main__":
    unittest.main()
