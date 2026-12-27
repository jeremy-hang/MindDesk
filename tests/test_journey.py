"""从收到信到发出去，完整走一遍，只看最后发出的那封信对不对。邮箱用 realbox：和真的 Outlook 一样签名带网页外壳、草稿的附件有时换不了（stiff）。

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
import subprocess
import tempfile
import unittest
from unittest import mock

import openpyxl
import realbox

from mailbot import autorules, boxes, collect, compose, defaults, dropped, engine, find, forward, imapbox, library, llm, mail, mailhtml, markup, newmail, outlook, quote, regular, waits, web, writer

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
        for self.box.stiff, who in ((False, "外协"), (True, "外包")):      # 能在原处换附件的；不能的（另写一封，旧的删掉）
            with self.subTest(self.box.stiff):
                self.owner_changed(who)

    def owner_changed(self, who):
        n = len(self.box.trash)
        extra = [who, "孙", "外协事项", 9]
        i = self.get("汇总进度", files=[xlsx("汇总进度1223.xlsx", table([extra]))])
        p = forward.prepare(i)
        forward.create(i, [dict(it, files=[f["name"] for f in it["files"]]) for it in p["items"]])
        self.assertEqual(forward.assign(i, who, "设计组")["changed"], ["设计组"])
        ids = [a["draft_id"] for a in engine.load_state()["messages"][i]["actions"] if a["state"] == "draft"]
        out = self.send(ids)
        self.good(out, 3)
        self.assertEqual(sorted(sum((self.rows(m) for m in out), [])), sorted(tuple(r) for r in table([extra])[1:]))
        for m in out:
            g = next(g for g, (e, _) in TEAMS.items() if m["to"] == [f"{e}@test.cn"])
            self.assertEqual({r[0] for r in self.rows(m)} - {who}, {g})
        self.assertEqual((self.box.drafts, len(self.box.trash) - n), ({}, int(self.box.stiff)))      # 草稿箱里不留多余的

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

    def split(self, subject="汇总进度"):
        """自动化拆好三封、等你发送；邮件带一条转发待办，还在追踪回复。返回 (自动化编号, 邮件编号, {组: 草稿编号})。"""
        rid = autorules.add("split", sender="su@test.cn", keyword=subject)["id"]
        i = self.get(subject, files=[xlsx(f"{subject}1225.xlsx", table())])
        with engine._lock:
            st = engine.load_state()
            m = st["messages"][i]
            for t in [t for t in st["todos"].values() if i in t["msg_ids"]]:
                del st["todos"][t["id"]]
            td = {"id": "t1", "key": "forward|x", "kind": "forward", "title": subject, "status": "open", "suspect_reason": "", "created": m["time"], "updated": m["time"],
                     "first_time": m["time"], "last_time": m["time"], "msg_ids": [i], "subject": subject, "sender": "su@test.cn", "sender_name": "苏晴", "deadline": None, "done_at": None, "event_id": None, "priority": 2, "draft_groups": sorted(TEAMS)}
            st["todos"]["t1"], m["todo_id"] = td, "t1"
            for a in m["actions"]:
                a["track"] = True
                waits.add(st, i, a, engine.load_config())
            engine.save_state(st)
        return rid, i, {a["groups"][0]: str(a["draft_id"]) for a in m["actions"]}

    def pend(self, rid):
        n = len(autorules.detail(rid)["pending"])
        self.assertEqual(next(x["wait"] for x in autorules.view()["items"] if x["id"] == rid), n)      # 左边列表上的数字和右边一致
        return n

    def test_不发了_能撤销_过后草稿真的删掉(self):
        rid, i, ds = self.split()
        old = {k: d["subject"] for k, d in self.box.drafts.items()}
        one, rest = ds["设计组"], [ds["研发组"], ds["测试组"]]
        self.assertEqual(self.pend(rid), 3)
        pre = compose.send_prepare(one)                                    # 发送确认框开着的时候，在别处点了不发
        self.assertEqual({k: v for k, v in dropped.drop([one]).items() if k != "off"}, {"sent": [], "todo": False})
        with self.assertRaisesRegex(ValueError, "不发了"):
            compose.send_confirm(one, pre["token"])
        with self.assertRaisesRegex(ValueError, "不发了"):
            compose.send_prepare(one)
        st = engine.load_state()
        self.assertEqual((self.pend(rid), st["todos"]["t1"]["draft_groups"]), (2, ["测试组", "研发组"]))
        self.assertEqual([p["label"] for w in waits.view(st) for p in w["people"]].count("设计组"), 0)
        r = dropped.drop(rest)
        st = engine.load_state()
        self.assertEqual((r["todo"], st["todos"]["t1"]["status"], self.pend(rid), waits.view(st), engine.msg_status(st["messages"][i])), (True, "done", 0, [], []))
        engine.sync_status()                                               # 撤销的时间还没过：同步也不会急着删
        self.assertEqual({k: d["subject"] for k, d in self.box.drafts.items()}, old)
        r = dropped.restore([one, *rest])
        st = engine.load_state()
        self.assertEqual((len(r["back"]), r["left"], r["todo"], st["todos"]["t1"]["status"], st["todos"]["t1"]["draft_groups"]), (3, {}, True, "open", sorted(TEAMS)))
        self.assertEqual((self.pend(rid), len(waits.view(st)[0]["people"]), dropped.sweep(0), len(self.box.drafts)), (3, 3, 0, 3))      # 撤销了的不会再被删
        dropped.drop([one, rest[0]])
        self.assertEqual((dropped.sweep(0), list(self.box.drafts), len(self.box.trash), dropped.left(ds.values())), (2, [rest[1]], 2, {}))
        engine.sync_status()
        engine.scan()                                                      # 再同步：不会又写一遍，也不会变回等你发送
        self.assertEqual((len(self.box.drafts), self.pend(rid), self.box.sent), (1, 1, []))
        self.assertEqual({(d["off"], d["erased"]) for d in autorules.detail(rid)["mails"][0]["drafts"]}, {(True, True), (False, False)})
        self.assertIn("已删除邮件", "".join(dropped.restore([one])["left"].values()))
        self.good(self.send([rest[1]]), 1)
        self.assertEqual(dropped.drop([rest[1]])["sent"], ["测试组"])      # 已经发出去的：说来不及，不装作取消了

    def test_不发了_各种意外都说清楚(self):
        rid, i, ds = self.split()
        a, b, c = ds.values()
        dropped.drop([a])
        with mock.patch.object(self.box, "delete_draft", side_effect=RuntimeError("Outlook 没有响应")):
            self.assertEqual(dropped.sweep(0), 0)
        self.assertIn("没有响应", dropped.left([a])[a])                    # 没删成：写明原因，仍然发不出去，下次同步接着删
        self.assertIn("没有响应", next(d["why"] for d in autorules.detail(rid)["mails"][0]["drafts"] if d["id"] == a))
        with self.assertRaisesRegex(ValueError, "不发了"):
            compose.send_prepare(a)
        with mock.patch.object(dropped.accounts, "why_not", lambda b, auto=False: "Outlook 没有打开"), mock.patch.object(mail, "drafts_exist", side_effect=AssertionError("没开就不该去碰它")):
            self.assertEqual((dropped.sweep(0), dropped.left([a])), (0, {a: "Outlook 没有打开"}))
        with mock.patch.object(dropped, "WAIT", 0):
            dropped.sweep(0)
        self.assertEqual((dropped.left([a]), a in self.box.drafts), ({}, False))
        dropped.drop([b, c])
        del self.box.drafts[b]                                             # 你在草稿箱里先删了
        self.assertIn("已经删掉了", "".join(dropped.restore([b])["left"].values()))
        self.box.sent.append(dict(self.box.drafts.pop(c), time=dt.datetime.now().isoformat(timespec="seconds")))      # 你又在 Outlook 里自己发出去了
        dropped.sweep(0)
        engine.sync_status()
        got = {str(x["draft_id"]): (x["state"], bool(x.get("erased"))) for x in engine.load_state()["messages"][i]["actions"]}
        self.assertEqual(got, {a: ("off", True), b: ("off", True), c: ("sent", False)})

    def test_不发了以后又重新写了_旧的不能恢复(self):
        rid, i, ds = self.split()
        dropped.drop(list(ds.values()))
        p = forward.prepare(i)
        forward.create(i, [dict(it, files=[f["name"] for f in it["files"]]) for it in p["items"]])
        self.assertIn("发重复", "".join(dropped.restore([ds["设计组"]])["left"].values()))
        self.assertEqual((dropped.sweep(0), len(self.box.drafts)), (3, 3))       # 旧的删掉，新写的一封不动

    def test_草稿箱里删自己写的_写邮件存的也行(self):
        mine = self.box.create_draft("自己写的", "<p>x</p>", ["d@test.cn"])
        did = newmail.save({"mode": "one", "to": ["d@test.cn"], "cc": [], "subject": "周会", "body": "好", "track": True})[0]["draft_id"]
        self.assertEqual(len(waits.view()), 1)
        self.assertEqual(sorted(dropped.drop([mine, did])["off"]), sorted([mine, did]))
        self.assertEqual((waits.view(), [dropped.hidden(engine.load_state(), x, "9999") for x in (mine, did, "1")]), ([], [True, True, False]))
        dropped.restore([did])
        self.assertEqual((len(waits.view()), dropped.sweep(0), list(self.box.drafts)), (1, 1, [did]))
        self.assertEqual([dropped.hidden(engine.load_state(), mine, t) for t in ("2020", "9999")], [True, False])      # 删之前读的列表里不再显示
        del self.box.drafts[did]                                           # 在邮箱里直接删了：不能当成发出去了
        engine.sync_status()
        nm = engine.load_state()["new_mails"][did]
        self.assertEqual((nm["sent"], bool(nm["gone"]), waits.view()[0]["people"][0]["gone"]), (False, True, True))

    def test_草稿没了_已发送没读到就先不下结论(self):
        rid, i, ds = self.split()
        a, b, _ = ds.values()
        letter = dict(self.box.drafts.pop(a), time=dt.datetime.now().isoformat(timespec="seconds"))
        state = lambda x: next(y["state"] for y in engine.load_state()["messages"][i]["actions"] if str(y["draft_id"]) == x)
        with mock.patch.object(self.box, "fetch_sent", side_effect=RuntimeError("读不了")):
            engine.sync_status()
        self.assertEqual(state(a), "draft")
        engine.sync_status()
        self.assertEqual(state(a), "gone")
        self.box.sent.append(letter)                                       # 刚发出的信晚一步才出现在已发送里
        engine.sync_status()
        self.assertEqual((state(a), state(b)), ("sent", "draft"))

    def test_更新草稿_原处改_正文没动就不碰(self):
        rid, i, ds = self.split()
        one = ds["设计组"]
        tbl = "<table border=1><tr><td>甲</td><td>12</td></tr><tr><td>乙</td><td>13</td></tr></table>"
        self.box.drafts[one]["html"] = "<p>你好：</p><p>请看<b>下表</b></p>" + tbl + "<p>谢谢</p>"
        self.box.drafts[one]["files"].append(xlsx("我加的.xlsx", table()))
        was = self.box.drafts[one]["html"]
        seed = forward.drafted(i)
        self.assertIn("{保留内容1}", seed["设计组"]["body"])
        p = forward.prepare(i)
        item = lambda body, same: [dict(it, to=["d@test.cn"] if it["group"] == "设计组" else it["to"], body=body if it["group"] == "设计组" else seed[it["group"]]["body"],
                                        same=same, files=[f["name"] for f in it["files"]], track=True) for it in p["items"]]
        for self.box.stiff in (False, True):
            n = set(self.box.drafts)
            forward.create(i, item(seed["设计组"]["body"], True), replace=True)
            if not self.box.stiff:
                d = self.box.drafts[one]
                self.assertEqual((set(self.box.drafts), d["html"], d["to"], [os.path.basename(f) for f in d["files"]].count("我加的.xlsx")), (n, was, ["d@test.cn"], 1))
                self.assertEqual(sorted(e for w in waits.view() for x in w["people"] for e in [x["email"]] if x["label"] == "设计组"), ["d@test.cn"])      # 收件人换了，等的人也换
                forward.create(i, item(seed["设计组"]["body"].replace("请看", "请核对"), False), replace=True)
                self.assertEqual((d["html"].count("请核对"), d["html"].count("<table"), "保留内容" in d["html"]), (1, 1, False))
            else:
                new = next(d for d in self.box.drafts.values() if d["id"] not in n and d["to"] == ["d@test.cn"])
                self.assertEqual((new["html"].count("<table"), new["html"].count("请核对")), (1, 1))      # 另写的那封也一个字不少
        warn = forward.create(i, item("表格：\n{保留内容1}", False))["warnings"]                          # 原来那封不在了：不能把占位的字发给对方
        self.assertTrue(any("表格没有带过来" in w for w in warn))
        self.assertFalse(any("保留内容" in d["html"] for d in self.box.drafts.values()))

    def test_草稿箱里改收件人和附件_就在那一封上(self):
        rid, i, ds = self.split()
        one, up = ds["设计组"], newmail.upload("补充.txt", base64.b64encode(b"x").decode())["id"]
        was, name = self.box.drafts[one]["html"], self.box.draft_files(one)[0]
        r = boxes.update_draft(one, "改了标题", None, ["d@test.cn"], [], [name], [up])
        d = self.box.drafts[one]
        self.assertEqual((r["files"], d["subject"], d["to"], d["cc"], d["html"], len(self.box.drafts)), (["补充.txt"], "改了标题", ["d@test.cn"], [], was, 3))
        a = next(x for x in engine.load_state()["messages"][i]["actions"] if str(x["draft_id"]) == one)
        self.assertEqual((a["to"], a["files"], a["subject"]), (["d@test.cn"], [], "改了标题"))
        text = boxes.draft_text(one)["body"]
        web._p_box_update_draft({"id": one, "subject": "再改", "body": text, "keep_body": True})                  # 页面说正文没动：格式原样
        self.assertEqual((d["subject"], d["html"]), ("再改", was))
        web._p_box_update_draft({"id": one, "subject": "再改", "body": "只剩这句", "keep_body": False})
        self.assertIn("只剩这句", d["html"])
        self.box.stiff = True
        with self.assertRaisesRegex(ValueError, "自己改"):
            boxes.update_draft(one, "x", None, ["y@test.cn"])

    def test_不发了_自动发送也不会发(self):
        rid, i, ds = self.split()
        cfg = engine.load_config()
        r = next(x for x in cfg["auto_rules"] if x["id"] == rid)
        r["send_to"] = {g: {"to": [f"{e}@test.cn"], "cc": []} for g, (e, _) in TEAMS.items()}
        r["send"] = autorules._sig(r)
        engine.save_config(cfg)
        dropped.drop([ds["研发组"]])
        sent, left = compose.send_auto(i, rid, [{"draft_id": d, "group": g} for g, d in ds.items()])
        self.assertEqual((sorted(sent), [g for g, w in left if "不发了" in w]), (["测试组", "设计组"], ["研发组"]))
        self.good(self.box.sent, 2)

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


class Mac的Outlook草稿(unittest.TestCase):
    """只许动草稿箱里的那一封：别的邮件，这条路走不通。"""
    def run_(self, f, info=None, files=None):
        did = []
        files = iter(files or [])
        ps = [mock.patch.object(outlook, "_exec", lambda s, t: did.append(s) or ""), mock.patch.object(outlook, "draft_files", lambda i: next(files)),
              mock.patch.object(outlook, "draft_info", lambda i: dict(info or {}))]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        try:
            return did, f()
        finally:
            for p in ps:
                p.stop()

    def test_只有草稿能删_别的指令照样拦(self):
        did, _ = self.run_(lambda: outlook.delete_draft("77"))
        self.assertEqual((did[0].count("delete m"), did[0].count("outgoing message id 77"), did[0].index("NOT-A-DRAFT") < did[0].index("delete m")), (1, 1, True))
        for bad in ("delete message id 5", "permanently delete m", "delete m2", "delete attachment 1 of message id 5", "delete folder 1", "send m", "move m to f", "delete m & delete message 1"):
            with self.subTest(bad), mock.patch.object(outlook, "_exec", side_effect=AssertionError("不该执行到这里")):
                with self.assertRaises(outlook.SafetyViolation):
                    outlook._on_draft("77", [bad])
                with self.assertRaises(outlook.SafetyViolation):
                    outlook._osa(bad)
        with mock.patch.object(outlook, "_exec", side_effect=AssertionError("不该执行到这里")), self.assertRaises(outlook.SafetyViolation):
            outlook._osa("delete m")                       # 平常的路子上，删草稿也不行
        with open(outlook.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertEqual((src.count("_exec("), src.count("_on_draft("), src.count("permanently")), (3, 5, 1))      # 多一处调用就要重新想清楚；permanently 只出现在拦截表里
        with mock.patch.object(outlook, "_exec", side_effect=RuntimeError("AppleScript 出错: NOT-A-DRAFT (9001)")), self.assertRaisesRegex(ValueError, "不在草稿箱"):
            outlook.delete_draft("77")

    def test_原处改_只改变了的_改完核对(self):
        info = {"subject": '进度 "12月"', "to": ["a@test.cn"], "cc": []}
        did, got = self.run_(lambda: outlook.edit_draft("77", '进度 "12月"', None, ["A@test.cn"], [], ["甲.xlsx"], ["/x/甲.xlsx"]), info, [["甲.xlsx", "我加的.docx"], ["我加的.docx", "甲.xlsx"]])
        self.assertEqual((len(did), got), (1, ["我加的.docx", "甲.xlsx"]))
        self.assertNotRegex(did[0], "set subject|set content|make new (to|cc)")                                       # 没变的不碰
        self.assertLess(did[0].index("make new attachment"), did[0].index("delete attachment"))                      # 先加后删
        self.assertNotRegex(did[0], r"items? \d.*thru .* of \((name|id) of every")                                    # 真实 Outlook 会报「无效的范围」，要先存下来再取
        did, _ = self.run_(lambda: outlook.edit_draft("77", '进度 "12月"', None, ["a@test.cn"]), info, [["甲.xlsx"]])
        self.assertEqual(did, [])
        for after in (["我加的.docx"], ["甲.xlsx", "甲.xlsx", "我加的.docx"]):                                         # 没加上、旧的没去掉
            with self.assertRaises(outlook.NotInPlace):
                self.run_(lambda: outlook.edit_draft("77", drop=["甲.xlsx"], add=["/x/甲.xlsx"]), info, [["甲.xlsx", "我加的.docx"], after])
        with self.assertRaises(outlook.NotInPlace):
            self.run_(lambda: outlook.edit_draft("77", to=["b@test.cn"]), info, [["甲.xlsx"], ["甲.xlsx"]])

    def test_换附件中途出错_刚加的收回去(self):
        info, was = {"subject": "旧", "to": [], "cc": []}, ["甲.xlsx", "我加的.docx"]
        for now, want in ((was + ["甲.xlsx"], ["repeat with k from 3 to 3 by -1"]), (was, []), (["甲.xlsx"] + was, [])):      # 第三种顺序对不上，认不准就不碰
            did = []
            def go(s, t):
                did.append(s)
                if len(did) == 1:
                    raise RuntimeError("AppleScript 出错: 无效的范围。 (-1720)")
                return ""
            files = iter([was, now])
            with self.subTest(now), mock.patch.object(outlook, "_exec", go), mock.patch.object(outlook, "draft_info", lambda i: dict(info)), mock.patch.object(outlook, "draft_files", lambda i: next(files)):
                with self.assertRaisesRegex(outlook.NotInPlace, "无效的范围"):
                    outlook.edit_draft("77", "新", drop=["甲.xlsx"], add=["/x/甲.xlsx"])
                self.assertLess(did[0].index("attachment"), did[0].index("set subject"))                              # 附件先改，出错时别的还没动
                self.assertEqual([x.strip() for s in did[1:] for x in s.split("\n") if "repeat with k" in x], want)

    @unittest.skipUnless(os.path.exists("/Applications/Microsoft Outlook.app") and shutil.which("osacompile"), "没有装 Mac 版 Outlook")
    def test_脚本语法对得上(self):
        """只编译，不执行。"""
        full = []
        with mock.patch.object(outlook, "_exec", lambda s, t: full.append(s) or ""), mock.patch.object(outlook, "draft_info", lambda i: {"subject": "", "to": ["a@x.cn"], "cc": ["d@x.cn"]}), mock.patch.object(outlook, "draft_files", lambda i: ["甲.xlsx"]):
            for f in (lambda: outlook.edit_draft("77", 'a"b', "<p>x</p>", ["b@x.cn"], ["c@x.cn"], ["甲.xlsx"], ["/x/甲.xlsx"]), lambda: outlook.delete_draft("77")):
                try:
                    f()
                except outlook.NotInPlace:
                    pass
        self.assertEqual(len(full), 3)
        with tempfile.TemporaryDirectory() as d:
            for s in full:
                p = subprocess.run(["osacompile", "-o", os.path.join(d, "x.scpt"), "-"], input=s, capture_output=True, text=True)
                self.assertEqual((p.returncode, p.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
