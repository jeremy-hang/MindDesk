"""场景包：每个岗位的虚构邮件都要分对、认对日子；别人给的包不能改动安全设置。"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import datetime as dt
import json
import os
import unittest

import test_core as core
from mailbot import analyzer, defaults, demobox, mail, scenes, splitter

setUpModule = core.setUpModule
NOW = dt.datetime(2026, 12, 16, 12)          # 周三


def cfg_of(i):
    return scenes.apply(defaults.fill_defaults({"account": demobox.ME, "my_name": "我", "setup_done": True}), i)


class 场景包(unittest.TestCase):
    def test_每个岗位的虚构邮件都分对(self):
        bad = []
        for p in scenes.packs():
            cfg, demo = cfg_of(p["id"]), scenes.read(p["id"])["demo"]
            demobox.fill(demo, NOW)
            got = sorted(demobox._load()["mails"].values(), key=lambda m: int(m["id"]))
            for m, want in zip(got, demo["mails"]):
                r = analyzer.analyze(m, cfg)
                if r["category"] != want["expect"] or (want.get("tag") and r["tag"] != want["tag"]):
                    bad.append(f"{p['name']}《{m['subject']}》应为 {want['expect']}/{want.get('tag')}，得到 {r['category']}/{r['tag']}（{r['reason']}）")
                if "{+" in want["body"] and r["category"] in ("todo", "forward") and not r["todo"]["deadline"]:
                    bad.append(f"{p['name']}《{m['subject']}》没认出期限")
        self.assertEqual(bad, [])

    def test_附件都能按分组拆开(self):
        for p in scenes.packs():
            demo = scenes.read(p["id"])["demo"]
            demobox.fill(demo, NOW)
            for m in demobox._load()["mails"].values():
                for f in m["files"]:
                    self.assertTrue(os.path.getsize(demobox.save_attachments(m["id"], os.path.join(core.TMP, p["id"]))[0]), f["name"])

    def test_包里夹带别的设置一律不要(self):
        evil = {"id": "../../x", "name": "坏包", "allow_send_after_confirm": True, "account": "x@x.cn", "ai": {"base_url": "http://x"}, "mail": {}, "tags": [{"name": "a", "as": "send"}, 3, None],
                "words": {"todo": ["好", "", None, "需要办"], "bad": ["x"]}, "home": {"layout": "<script>"}, "labels": {"todo": "x" * 99, "zz": "1"}}
        x = scenes.clean(evil)
        self.assertEqual(x["id"], "x")
        self.assertEqual(x["tags"], [{"name": "a", "words": [], "as": ""}])
        self.assertEqual((set(x["words"]), x["home"], len(x["labels"]["todo"])), ({"todo"}, {}, 10))
        i = scenes.put(evil)
        base = defaults.fill_defaults({"account": "me@test.cn"})
        new = scenes.apply(json.loads(json.dumps(base)), i)
        self.assertEqual({k for k in new if new[k] != base.get(k)} - {"scene", "groups", "my_role", "reply_templates", "home"}, set())
        os.remove(os.path.join(scenes._mine(), i + ".json"))

    def test_换场景不动已有的分组和岗位_导出不含隐私(self):
        cfg = cfg_of("teacher")
        cfg.update(groups=[{"name": "甲组", "contacts": [{"email": "secret@x.cn"}]}], my_role="校长")
        cfg = scenes.apply(cfg, "sales")
        self.assertEqual((cfg["groups"][0]["name"], cfg["my_role"], cfg["scene"]["id"]), ("甲组", "校长", "sales"))
        out = json.dumps(scenes.export(cfg), ensure_ascii=False)
        self.assertNotIn("secret", out)
        self.assertNotIn(demobox.ME, out)
        self.assertIn("甲组", out)

    def test_自己建的场景_换来换去不丢_能删(self):
        cfg = cfg_of("sales")
        cfg["scene"]["tags"].append({"name": "招投标", "words": ["标书"], "as": ""})
        scenes.keep(cfg)                                            # 改过自带的：换走前存回去
        scenes.apply(cfg, "teacher")
        scenes.apply(cfg, "sales")
        self.assertIn("招投标", [x["name"] for x in cfg["scene"]["tags"]])
        self.assertTrue(next(p for p in scenes.packs() if p["id"] == "sales")["changed"])
        scenes.remove(cfg, "sales")                                 # 恢复成自带的
        self.assertNotIn("招投标", [x["name"] for x in cfg["scene"]["tags"]])
        self.assertTrue(scenes.read("sales")["demo"])
        i = scenes.new({"name": "采购", "tags": [{"name": "供应商", "words": ["报价单"]}], "account": "x@x.cn"})
        with self.assertRaises(ValueError):
            scenes.new({"name": "采购"})
        with self.assertRaises(ValueError):
            scenes.new({"name": " "})
        scenes.apply(cfg, i)
        self.assertEqual(cfg["scene"]["name"], "采购")
        scenes.remove(cfg, i)
        self.assertEqual((cfg["scene"], [p for p in scenes.packs() if p["id"] == i]), ({}, []))

    def test_AI推荐的分类_对不上邮件的不要_已分好的不动(self):
        from unittest import mock
        from mailbot import engine, llm
        now = engine.now().isoformat()
        ms = [{"id": str(i), "time": now, "subject": f"{w}第{i}期", "summary": "", "snippet": "", "category": "fyi"} for i, w in enumerate(["投标文件", "投标保证金", "培训通知", "培训签到", "出差报销", "报销退回"])]
        ans = {"name": "商务", "allow_send_after_confirm": True, "tags": [{"name": "投标", "words": ["投标"], "as": "todo", "why": "标书往来"}, {"name": "编的", "words": ["火星"]}, {"name": "培训", "words": ["培训"], "as": "send"}]}
        cfg = cfg_of("sales")
        with mock.patch.object(llm, "ready", lambda a: True), mock.patch.object(llm, "ask_json", lambda *a, **k: ans):
            r = scenes.suggest(cfg, ms)
            with self.assertRaises(ValueError):
                scenes.suggest(cfg, ms[:2])
        self.assertEqual([(t["name"], t["n"], t["as"]) for t in r["tags"]], [("投标", 2, "todo"), ("培训", 2, "")])
        self.assertNotIn("allow_send_after_confirm", r)
        self.assertEqual(cfg["scene"]["name"], "销售")                # 只是推荐，没有改设置
        cfg["scene"] = {"tags": r["tags"]}
        ms[4]["tag"] = "培训"
        self.assertEqual(scenes.retag(ms, cfg), 4)
        self.assertEqual([m.get("tag") for m in ms], ["投标", "投标", "培训", "培训", "培训", ""])

    def test_回复模板跟着场景走(self):
        names = lambda c, sc=None: [t["name"] for t in c["reply_templates"] if sc is None or bool(t.get("sc")) == sc]
        cfg = cfg_of("freelancer")
        common = names(cfg, False)
        self.assertTrue(common and names(cfg, True))
        one = list(cfg["reply_templates"])
        for i in ("sales", "teacher", "freelancer"):
            scenes.keep(cfg)
            scenes.apply(cfg, i)
            self.assertEqual(names(cfg, True), [t["name"] for t in scenes.read(i)["templates"]])
            self.assertEqual(names(cfg, False), common)
        self.assertEqual(cfg["reply_templates"], one)
        cfg["reply_templates"].insert(0, {"name": "新加的", "text": "{称呼}好：", "sc": True})      # 改过的各自记着
        scenes.keep(cfg)
        scenes.apply(cfg, "sales")
        self.assertNotIn("新加的", names(cfg))
        scenes.apply(cfg, "freelancer")
        self.assertIn("新加的", names(cfg, True))
        scenes.remove(cfg, "freelancer")
        scenes.off(cfg)
        self.assertEqual(names(cfg), common)

    def test_以前堆进来的模板_只清没改过的(self):
        t = lambda i: scenes.read(i)["templates"]
        mine = {"name": "发报价", "text": "我改过的"}
        c = {"scene": {"id": "sales"}, "reply_templates": t("freelancer") + t("sales") + [mine, {"name": "同意", "text": "同意"}]}
        scenes.own_templates(c)
        self.assertEqual(c["reply_templates"], [dict(x, sc=True) for x in t("sales")] + [mine, {"name": "同意", "text": "同意"}])
        c["reply_templates"] += t("freelancer")
        self.assertEqual(len(scenes.own_templates(c)["reply_templates"]), len(t("sales")) + 2 + len(t("freelancer")))     # 只理一次，之后不再动

    def test_低优先级词并进分类_只并一次(self):
        c = {"low_priority_subjects": ["每日动态&资讯", "工会"], "scene": {"id": "x", "words": {"low": ["周刊"], "todo": ["请办"]}, "tags": [{"name": "简报", "words": ["每日动态"], "as": "low"}]}}
        scenes.fold_low(c)
        once = json.dumps(c, ensure_ascii=False)
        self.assertEqual((c["scene"]["tags"][0]["words"], c["scene"]["words"]), (["每日动态", "工会", "周刊"], {"todo": ["请办"]}))
        self.assertNotIn("low_priority_subjects", scenes.fold_low(c))
        self.assertEqual(json.dumps(c, ensure_ascii=False), once)
        self.assertEqual(scenes.fold_low({"low_priority_subjects": ["工会"]})["scene"]["tags"], [{"name": "订阅推广", "words": ["工会"], "as": "low"}])
        self.assertEqual(scenes.clean({"words": {"low": ["周刊"]}})["tags"][0]["as"], "low")      # 别人给的旧包

    def test_分类后面选的算什么_开着AI也算数_但不会漏事(self):
        from unittest import mock
        cfg = cfg_of("pm")
        cfg.update(low_priority_senders=["ad@x.cn"], scene={"tags": [{"name": "简报", "words": ["资讯"], "as": "low"}, {"name": "需求", "words": ["变更"], "as": ""}]})
        seen = {}

        def go(subj, cat, tag="", body="请看附件", sender="a@x.cn"):
            def ask(ai, prompt):
                seen["p"] = prompt
                return {"category": cat, "tag": tag, "todo_title": "办"}
            m = {"id": "1", "time": NOW.isoformat(), "subject": subj, "body": body, "sender": sender, "sender_name": "甲", "to": [demobox.ME], "cc": [], "attachments": []}
            with mock.patch.object(analyzer, "_call_llm", ask):
                r = analyzer.analyze_ai(m, cfg, analyzer.analyze_rules(m, cfg))
            return r["category"], r["tag"]
        self.assertEqual(go("每日资讯", "fyi", "简报"), ("low", "简报"))
        self.assertIn("这一类的 category 填 low", seen["p"])
        self.assertEqual(go("每日资讯", "todo", "简报"), ("todo", "简报"))           # AI 认为要办：不压下去
        self.assertEqual(go("随便一封", "fyi"), ("fyi", ""))                        # 不在分类里：照常按内容
        self.assertEqual(go("随便一封", "todo"), ("todo", ""))
        self.assertEqual(go("项目进展", "fyi", "", "顺便看看资讯"), ("fyi", ""))      # 正文提到不算低优先级
        self.assertEqual(go("新品", "fyi", sender="ad@x.cn")[0], "low")
        self.assertIn("低优先级的发件人", seen["p"])

    def test_英文词库_数字占位对得上(self):
        p = os.path.join(os.path.dirname(mail.__file__), "static", "lang", "en.txt")
        with open(p, encoding="utf-8") as f:
            rows = [x.rstrip("\n").split(" = ", 1) for x in f if " = " in x and not x.startswith("# 界面")]
        self.assertGreater(len(rows), 400)
        for k, v in rows:
            self.assertFalse(set("一二三四五六七八九十") & set(v.replace("【】", "")), v)
            self.assertLessEqual(v.count("#"), k.count("#"), k)
            self.assertEqual(v.count("*"), k.count("*"), k)
        self.assertEqual(len(rows), len({k for k, _ in rows}), [k for k in {k for k, _ in rows} if [x for x, _ in rows].count(k) > 1])

    def test_常见问题_中英文条目对得上(self):
        d = os.path.join(os.path.dirname(mail.__file__), "static")
        heads = []
        for n in ("faq.md", "faq.en.md"):
            with open(os.path.join(d, n), encoding="utf-8") as f:
                heads.append([x.split(" ")[0] for x in f if x.startswith("#")])
        self.assertEqual(*heads)
        self.assertGreater(heads[0].count("###"), 8)

    def test_设置每一块都归了组(self):
        import re
        with open(os.path.join(os.path.dirname(mail.__file__), "static", "app.js"), encoding="utf-8") as f:
            js = f.read()
        page = js[js.index("async function settingsView("):js.index("/* 设置页顶部的分区导航")]
        grp = re.search(r"const SETG=(\[.*\]);", js).group(1)
        names = re.findall(r"'([^']+)'", ",".join(re.findall(r"',\[([^\[\]]+)\]", grp)))
        self.assertEqual(sorted(names), sorted(re.findall(r"<h2>([^<]+)</h2>", page)))          # 不多不少

    def test_手机上_并排的页面都变成一栏(self):
        with open(os.path.join(os.path.dirname(mail.__file__), "static", "app.css"), encoding="utf-8") as f:
            css = f.read()
        last = css.rindex("minmax(0,1fr)}", 0, css.rindex(".kbask,.tmpage>div:last-child{grid-column:auto}"))
        for cls in (".kb", ".tmpage", ".tdbox"):
            self.assertIn(cls, css[css.rindex("@media", 0, last):last])
            self.assertGreater(last, css.rindex(cls + "{grid-template-columns"), cls + " 后面又被改成多栏")

    def test_三种邮箱的函数一样齐(self):
        import inspect
        import re
        used = set()
        d = os.path.dirname(mail.__file__)
        for n in os.listdir(d):
            if n.endswith(".py"):
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    used |= set(re.findall(r"(?<![\w.])mail\.([a-z]\w*)\(", f.read()))
        for k in mail.KINDS:
            mod = mail.backend({"mail": {"kind": k}})
            for u in used - set(vars(mail)) - {"signatures"}:
                self.assertTrue(hasattr(mod, u), f"{mod.__name__} 缺 {u}")
                if k == "demo":
                    from mailbot import imapbox
                    self.assertEqual(list(inspect.signature(getattr(mod, u)).parameters), list(inspect.signature(getattr(imapbox, u)).parameters), u)


if __name__ == "__main__":
    unittest.main()
