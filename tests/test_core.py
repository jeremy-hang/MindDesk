"""防复发检查：每一条都对应一个真实出过的问题。全部用虚构数据，不连邮箱、不连大模型、不碰你的设置和数据。

运行：python3 run.py check
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="minddesk-test-")
os.environ["MAILBOT_STATE"] = os.path.join(TMP, "state.json")

import openpyxl  # noqa: E402

from mailbot import analyzer, boards, boardshow, boxes, charts, compose, engine, forward, llm, mail, memory, newmail, plugins, quote, splitrules, splitter, tables  # noqa: E402

GROUPS = ["江苏", "浙江", "安徽", "福建"]
CFG = {"account": "me@test.cn", "my_name": "测试", "directory": [{"name": f"{g}对接", "email": f"{i}@test.cn"} for i, g in enumerate(GROUPS)],
       "groups": [{"name": g, "contacts": [{"name": f"{g}对接", "email": f"{i}@test.cn"}]} for i, g in enumerate(GROUPS)]}
AI = {"enabled": True, "base_url": "http://127.0.0.1:1", "api_key": "x", "model": "x"}
BIG = ["认证甲", "认证乙", "认证丙", "认证丁", "认证戊"]


def setUpModule():
    ps = [mock.patch.object(engine, "DATA", TMP), mock.patch.object(engine, "log", lambda *a, **k: None),
          mock.patch.object(engine, "load_config", lambda *a, **k: json.loads(json.dumps(CFG))), mock.patch.object(engine, "ai_conf", lambda c=None: AI),
          mock.patch.object(engine, "style_hint", lambda *a, **k: ""), mock.patch.object(newmail, "UP_DIR", os.path.join(TMP, "outgoing")),
          mock.patch.object(memory, "block", lambda *a, **k: ""), mock.patch.object(plugins, "prompt", lambda *a, **k: ""),
          mock.patch.object(boards, "prompt_block", lambda *a, **k: ""),
          mock.patch.object(llm, "_post", mock.Mock(side_effect=AssertionError("检查时不允许联网")))]
    for p in ps:
        p.start()
        unittest.addModuleCleanup(p.stop)
    unittest.addModuleCleanup(shutil.rmtree, TMP, True)


def book(rows, name, hide=()):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    for n in hide:
        wb.active.row_dimensions[n].hidden = True
    p = os.path.join(TMP, name)
    wb.save(p)
    return p


def cert_rows(filled=False, n=3):
    """22 列、两行表头的表：大类横向合并，小标题每组都一样。最右边一组有没达标的。"""
    base = ["级别", "省区", "编号", "单位", "类型", "等级", "产品线"]
    up = base + [x for b in BIG for x in (b, None, None)]
    down = (base if filled else [None] * 7) + ["目标人数", "达成人数", "达标状况"] * 5
    rows = [up, down]
    for g in GROUPS:
        for k in range(n):
            rows.append(["A", g + "区", 1000 + k, f"{g}虚构公司{k}", "单位", "金牌", "存储"] + [2, 5, "达标"] * 4 + [3, 1, "-2"])
    return rows


def upload(rows):
    fid = "ab" * 8
    d = os.path.join(TMP, "outgoing", fid)
    shutil.rmtree(d, True)
    os.makedirs(d)
    shutil.copy(book(rows, "up.xlsx"), os.path.join(d, "虚构认证进展1215.xlsx"))
    return fid


def says(*answers):
    """假大模型：依次给出这些回答。"""
    it = iter(answers)
    return mock.patch.object(llm, "chat", lambda *a, **k: {"content": (lambda x: x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))(next(it)), "tool_calls": []})


class 读表格(unittest.TestCase):
    def test_两行表头每列都有完整名字(self):
        for filled in (False, True):
            _, last, names = tables.find_header(cert_rows(filled))
            self.assertEqual(last, 1)
            self.assertEqual(names[1], "省区")
            self.assertEqual(names[19:22], ["认证戊·目标人数", "认证戊·达成人数", "认证戊·达标状况"])
            self.assertEqual(len(set(names)), 22)

    def test_普通表头不会误认成两行(self):
        for rows in ([["姓名", "部门", "", ""], ["张三", "销售", "备注一", "备注二"]], [["省区", "数量", "金额"], ["江苏", 3, 5]],
                     [["省区", "", ""], ["江苏", 3, 5]], [["姓名", "部门", "电话"], ["张三", "", "无"]]):
            first, last, _ = tables.find_header(rows)
            self.assertEqual(first, last, rows)

    def test_给AI的一份数据不漏掉右边的列(self):
        t = tables.piece_text(book(cert_rows(), "a.xlsx"))
        self.assertIn("认证戊·达标状况：-2", t)
        self.assertIn("共 12 行", t)

    def test_隐藏的行不给AI(self):
        t = tables.piece_text(book([["省区", "单位", "数量"], ["江苏", "公开公司", 1], ["江苏", "隐藏公司", 2]], "h.xlsx", hide=[3]))
        self.assertIn("公开公司", t)
        self.assertNotIn("隐藏公司", t)

    def test_大表汇总也用完整列名(self):
        t = tables.table_digest(book(cert_rows(n=60), "big.xlsx"))
        self.assertIn("共 240 行", t)
        self.assertIn("认证甲·目标人数", t)

    def test_按列拆时列名和数据起始行正确(self):
        for filled in (False, True):
            s = splitter.analyze_workbook(book(cert_rows(filled), "s.xlsx"), {"sheets": {"Sheet": {"col": 4}}})[0]
            self.assertEqual(s["data_row"], 3)
            self.assertIn("认证乙·达成人数", [h["name"] for h in s["headers"]])

    def test_助理读附件能看全列名(self):
        from mailbot import assistant
        d = os.path.join(TMP, "attachments", "7", "原件")
        os.makedirs(d, exist_ok=True)
        shutil.copy(book(cert_rows(), "x.xlsx"), os.path.join(d, "虚构.xlsx"))
        t = assistant._read_attachment("7", "", "")
        self.assertIn("认证戊·达标状况", t["content"])
        self.assertIn("江苏虚构公司0", t["content"])

    def test_看板读两行表头(self):
        p = book([["大标题"]] + cert_rows(), "b.xlsx")
        d = boards._read_table({"path": p, "type": "file", "id": "t"})
        self.assertEqual(d["headers"][21], "认证戊·达标状况")
        self.assertEqual(len(d["rows"]), 12)


class 拆分规则(unittest.TestCase):
    OLD = "{称呼}，你好：\n附件是你们的数据。\n全表 120 家单位，只有 101 家达标，56 家还差 1~4 人。请在12月18日18:00前反馈。\n谢谢！"

    def test_范围格式(self):
        self.assertEqual(splitrules.parse_pick({"how": "only", "names": ["江苏", ""]}), {"how": "only", "names": ["江苏"]})
        for bad in (None, "江苏", {"how": "only", "names": []}, {"how": "x", "names": ["江苏"]}):
            self.assertIsNone(splitrules.parse_pick(bad))

    def test_只改语气不算改范围(self):
        for t in ("正文写短一点", "语气正式一点", "再加一句谢谢"):
            self.assertFalse(splitrules.about_who(t, GROUPS), t)
        for t in ("去掉安徽", "其他的也发", "只发给江苏"):
            self.assertTrue(splitrules.about_who(t, GROUPS), t)

    def test_底稿不带总表统计(self):
        t = splitrules.neutral(self.OLD, "虚构认证进展1215")
        self.assertNotRegex(t, "120|101|56")
        self.assertIn("12月18日18:00前反馈", t)

    def test_照抄总表数字会重写(self):
        got = []
        def write(base):
            got.append(base)
            return "全表120家" if base else "江苏有1家没达标"
        self.assertEqual(splitrules.write_checked(write, "江苏 1 行", self.OLD), "江苏有1家没达标")
        self.assertEqual(len(got), 2)

    def test_AI拟的时间一直标着(self):
        self.assertIn("【12月18日】", splitrules.write_checked(lambda b: "请12月18日前反馈", "", "【12月18日】前反馈"))


class 写邮件拆分(unittest.TestCase):
    def turn(self, say, ans, **draft):
        d = {"mode": "each", "split_file": upload(cert_rows()), "files": [], "pieces": [], "subject": "", "body": "", **draft}
        with says(ans):
            return newmail.turn([{"role": "user", "content": say}], d)["draft"]

    def test_点名谁就只有谁(self):
        a = {"mode": "each", "body": "x", "subject": "s", "pick": {"how": "only", "names": ["江苏", "安徽"]}}
        self.assertEqual(self.turn("拆分，发给江苏安徽", a)["pick"], {"how": "only", "names": ["江苏", "安徽"]})

    def test_AI漏写范围也不会变成全部(self):
        d = self.turn("拆分，发给江苏安徽", {"mode": "each", "body": "x", "subject": "s", "targets": ["江苏", "安徽"]})
        self.assertEqual(d["pick"], {"how": "only", "names": ["江苏", "安徽"]})

    def test_改语气不动手动勾选(self):
        ps = [{"name": g, "on": g == "江苏"} for g in GROUPS]
        d = self.turn("正文写短一点", {"mode": "each", "body": "x", "subject": "s", "pick": {"how": "only", "names": ["福建"]}, "rewrite": True}, pieces=ps)
        self.assertIsNone(d["pick"])
        self.assertTrue(d["rewrite"])

    def test_通用底稿去掉总表统计(self):
        self.assertNotIn("120", self.turn("拆分发给江苏", {"mode": "each", "subject": "s", "body": "{称呼}，你好：\n总共120家。请核对。"})["body"])

    def test_每份正文只拿到自己的数据(self):
        seen = {}
        def chat(ai, msgs, **k):
            t = msgs[-1]["content"]
            g = re.search(r"这一份是「(.+?)」", t).group(1)
            seen[g] = t[t.index("这一份的数据："):]
            return {"content": f"{g}对接，你好：\n有3家差人。\n谢谢！"}
        with mock.patch.object(llm, "chat", chat):
            r = newmail.ai_bodies(upload(cert_rows()), "Sheet", 2, [{"name": g, "values": [g + "区"]} for g in ("江苏", "安徽")], "主题", "底稿")
        self.assertEqual(set(r["bodies"]), {"江苏", "安徽"})
        self.assertIn("认证戊·达标状况：-2", seen["江苏"])
        self.assertNotIn("安徽虚构公司", seen["江苏"])
        self.assertNotIn("江苏虚构公司", seen["安徽"])


class 邮件转达(unittest.TestCase):
    def chat(self, say, ans, on=GROUPS):
        snap = {"items": {g: {"on": g in on, "to": [], "cc": [], "body": "", "subject": ""} for g in GROUPS}, "whole": {}}
        st = {"messages": {"1": {"id": "1", "subject": "虚构通知", "sender_name": "某人", "snippet": ""}}, "todos": {}}
        with says(ans), mock.patch.object(engine, "load_state", lambda: st):
            return forward.chat("1", [{"role": "user", "content": say}], snap)

    def test_点名谁就只有谁(self):
        r = self.chat("只发给江苏和安徽", {"say": "好", "pick": {"how": "only", "names": ["江苏", "安徽"]}, "ops": []})
        self.assertEqual(r["pick"], {"how": "only", "names": ["江苏", "安徽"]})

    def test_旧写法的开关也会生效(self):
        r = self.chat("不发福建", {"say": "好", "ops": [{"group": "福建", "on": False}]})
        self.assertEqual(r["pick"], {"how": "remove", "names": ["福建"]})

    def test_一段正文不会盖到所有人(self):
        r = self.chat("正文写短一点", {"say": "好", "ops": [{"group": "all", "body": "江苏有120家没完成"}]})
        self.assertEqual(r["rewrite"], {"names": [], "how": "正文写短一点"})
        self.assertFalse(any("body" in o for o in r["ops"]))

    def test_AI写正文能看到最右边的列(self):
        st = {"messages": {"1": {"id": "1", "subject": "虚构通知", "sender_name": "某人", "snippet": ""}}, "todos": {}}
        p = book(cert_rows(), "江苏.xlsx")
        seen = []
        def chat(ai, msgs, **k):
            seen.append(msgs[-1]["content"])
            return {"content": "江苏对接，你好：\n谢谢！"}
        with mock.patch.object(llm, "chat", chat), mock.patch.object(engine, "load_state", lambda: st), \
                mock.patch.object(mail, "read_body", lambda *a: "请处理"), mock.patch.dict(forward._PREPS, {"1": {"allowed": {"江苏": {"江苏.xlsx": p}}}}):
            forward.ai_body("1", "江苏", "", "写短一点")
        self.assertIn("认证戊·达标状况：-2", seen[0])
        self.assertIn("写短一点", seen[0])


class 转发格式(unittest.TestCase):
    REC = {"id": "1", "subject": "虚构申请", "sender": "a@test.cn", "sender_name": "某人", "time": "2026-12-16T16:11:00"}
    HTML = "<html><head><style>p.M{margin:0}body{color:red}</style></head><body onload=x()><script>bad()</script><table border=1><tr><td>数据</td></tr></table></body></html>"

    def build(self):
        with mock.patch.object(mail, "read_html", lambda i: self.HTML), mock.patch.object(mail, "header_people", lambda i: ([("李四", "b@test.cn")], [("王五", "c@test.cn")]), create=True):
            return quote.build("1", self.REC)[0]

    def test_完整邮件头和原格式(self):
        h = self.build()
        for x in ("发件人:", "2026年12月16日 16:11", "李四 &lt;b@test.cn&gt;", "抄送:", "<table border=1>", "p.M{margin:0}"):
            self.assertIn(x, h)
        for x in ("<script", "onload", "color:red"):
            self.assertNotIn(x, h)

    def test_改草稿保留下面的原邮件(self):
        got = {}
        with mock.patch.object(mail, "drafts_exist", lambda l: {l[0]: True}), mock.patch.object(mail, "read_html", lambda i: "<p>旧正文</p>" + self.build_once), \
                mock.patch.object(mail, "update_draft", lambda d, s, h: got.update(h=h)):
            boxes.update_draft("5", "转发：虚构申请", "新正文")
        self.assertIn("新正文", got["h"])
        self.assertIn("<table border=1>", got["h"])
        self.assertNotIn("旧正文", got["h"])

    def setUp(self):
        self.build_once = self.build()

    def test_主题沿用原主题(self):
        f = compose._subject
        self.assertEqual(f("AI 另起的", {}, "forward", "reply", "回复: 虚构申请", "转给张三"), "转发：虚构申请")
        self.assertEqual(f("新主题", {"subject": "转发：虚构申请"}, "forward", "forward", "虚构申请", "主题改成新主题"), "转发：新主题")


class 大模型回复(unittest.TestCase):
    def test_格式写坏会自动再问一次(self):
        with says("好的，已处理", {"a": 1}):
            self.assertEqual(llm.ask_json(AI, "x"), {"a": 1})
        with says("坏", "还是坏"), self.assertRaises(llm.LLMError):
            llm.ask_json(AI, "x")

    def test_正文里直接换行也能读(self):
        self.assertEqual(llm.parse_json('{"a":"一\n二"}'), {"a": "一\n二"})


class 页面勾选(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_按范围真正勾选(self):
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            s = f.read()
        fn = s[s.index("function pickFind("):s.index("const nmInfo=")]
        js = fn + """
const I=p=>({name:p.n,keys:[p.n,...(p.v||[])],people:p.who||[],to:p.to});
const mk=()=>[['江苏',['江苏区'],['张三']],['浙江',['浙江区'],['张三']],['安徽',['安徽区'],['李四']],['福建区',['福建区'],[]],['市场一部',[],['王五']],['市场二部',[],['赵六']]].map(([n,v,who])=>({n,v,who,to:who,on:true}));
const run=(how,names,pre)=>{const l=mk();if(pre)l.forEach(p=>p.on=pre.includes(p.n));const m=pickApply(l,{how,names},I);return [l.filter(p=>p.on).map(p=>p.n).join(),m]};
console.log(JSON.stringify([run('only',['浙江','安徽']),run('only',['福建省']),run('only',['张三']),run('except',['江苏']),run('add',['福建'],['江苏']),run('remove',['江苏'],['江苏','安徽']),run('only',['火星']),run('only',['市场']),run('add',['火星'],['江苏']),run('all',[],['江苏'])]))"""
        r = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual([x[0] for x in r], ["浙江,安徽", "福建区", "江苏,浙江", "浙江,安徽,福建区,市场一部,市场二部", "江苏,福建区", "安徽", "", "", "江苏",
                                             "江苏,浙江,安徽,福建区,市场一部,市场二部"])
        self.assertIn("已勾选 2 份：浙江、安徽，其余 4 份不发", r[0][1])
        self.assertIn("一份都没勾", r[6][1])


class 看板通用(unittest.TestCase):
    """换一个行业、换一个人也要能用：数据里是什么就显示什么"""
    PAGE = """<h1>课程</h1><button>返回</button><script>
      const COURSES = [{"course":"高数","passed":88.5,"credit":4,"same":0,"t":{"hours":60}},{"course":"英语","passed":72,"credit":2,"same":0,"t":{"hours":30}},
        {"course":"物理","passed":0.5,"credit":3,"same":0,"t":{"hours":45}},{"course":"体育","passed":99,"credit":1,"same":0,"t":{"hours":20}}];
      const CFG = {"color":"red","size":3}; alert(1); const cols=[{key:'credit', label:'学分'}];
      el.innerHTML = '及格率 ' + c.passed;
      </script>"""

    def data(self):
        return {"sets": boardshow.from_scripts(self.PAGE), "headers": [], "rows": []}

    def test_读出脚本里的数据(self):
        s, = self.data()["sets"]
        self.assertEqual((s["name"], s["n"], s["headers"]), ("COURSES", 4, ["course", "passed", "credit", "same", "hours"]))
        self.assertEqual((s["labels"], s["hints"].get("passed")), ({"credit": "学分"}, ["及格率"]))

    def test_没人选过也能显示_有自己的分组就先显示(self):
        c = boardshow.card(self.data(), None)
        self.assertEqual(c["headers"], ["course", "passed", "学分", "hours"])          # 每行都一样的列不要
        self.assertEqual([r[0] for r in boardshow.card(self.data(), None, ["物理"])["rows"]], ["物理"])

    def test_AI编的列和行不要(self):
        d = self.data()
        ans = {"set": "COURSES", "cols": [{"h": "passed", "label": "及格率", "fmt": "pct"}, {"h": "没有这列", "label": "x"}], "rows": ["英语", "化学"], "why": "看进度"}
        with mock.patch.object(llm, "ready", lambda a: True), mock.patch.object(llm, "ask_json", lambda *a, **k: ans):
            s = boardshow.suggest(d, "课程", {"my_role": "班主任"})
        self.assertEqual(([c["h"] for c in s["cols"]], s["rows"]), (["course", "passed"], ["英语"]))
        self.assertEqual(boardshow.card(d, s)["rows"], [["英语", "72"]])                # 72 不能再乘 100

    def test_换了文件_列对不上时退回通用挑法(self):
        c = boardshow.card(self.data(), {"set": "旧的", "cols": [{"h": "a"}], "rows": []})
        self.assertEqual(c["headers"][0], "course")

    def test_工作台排法(self):
        """位置乱填、重复、已删除的都不会弄坏首页；开关和位置一起存"""
        self.assertIsNone(boards.clean_layout({"cards": "x"}))
        self.assertEqual(boards.clean_layout({"cards": [{"id": "agenda", "w": 4, "h": 50}, {"id": "a b"}, 3, {"id": "agenda", "w": 6}, {"id": "list", "w": 7, "h": "高", "x": 6}, {"id": "tips", "w": 11, "x": 9}]}),
                         {"cards": [{"id": "agenda", "w": 4, "h": 160}, {"id": "list", "w": 7, "h": 0, "x": 6}, {"id": "tips", "w": 6, "h": 0}]})
        cfg, saved = {"home": {}, "boards": [{"id": "b1", "type": "table"}, {"id": "w1", "type": "web"}]}, []
        with mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(engine, "save_config", saved.append):
            boards.set_home({"layout": {"cards": [{"id": "b1", "w": 8}, {"id": "list", "w": 4}]}, "show": {"b1": True, "w1": True, "tips": False, "没有的": True}})
            self.assertEqual((cfg["home"]["tips"], [c["id"] for c in cfg["home"]["layout"]["cards"]], cfg["boards"][0]["home"], cfg["boards"][1]["home"]), (False, ["b1", "list"], True, False))
            with self.assertRaises(ValueError):
                boards.set_home({"key": "没有的", "on": True})
            boards.set_home({"layout": None})
        self.assertIsNone(cfg["home"]["layout"])

    def chart(self, heads, rows, kind="", show=None):
        return boardshow.chart({"headers": heads, "rows": rows}, show, [], kind, "c1")

    def test_有日期就画折线(self):
        c = self.chart(["月份", "语文", "数学"], [["2026-03", "83", "75"], ["2026-01", "81", ""], ["2026-02", "82", "74"]])
        self.assertEqual((c["kind"], c["x"], [s["v"] for s in c["series"]]), ("line", ["2026-01", "2026-02", "2026-03"], [[81, 82, 83], [None, 74, 75]]))   # 按先后排，空着的不当 0
        c = self.chart(["姓名", "1月", "2月", "3月"], [["甲", "1", "2", "3"], ["乙", "4", "5", "6"]])                    # 列名是月份：一人一条线
        self.assertEqual((c["x"], [(s["name"], s["v"]) for s in c["series"]]), (["1月", "2月", "3月"], [("甲", [1, 2, 3]), ("乙", [4, 5, 6])]))
        c = self.chart(["日期", "来源", "次数"], [[f"2026-01-0{d}", s, str(d * n)] for d in (1, 2, 3) for s, n in (("甲", 1), ("乙", 10))])   # 一天几行：按类别分开
        self.assertEqual([(s["name"], s["v"]) for s in c["series"]], [("乙", [10, 20, 30]), ("甲", [1, 2, 3])])
        self.assertIsNone(self.chart(["姓名", "分数"], [["甲", "1"], ["乙", "2"]]))                                     # 没有日期，照原来的表格显示

    def test_占比和百分数(self):
        rows = [[f"第{i}", str(i), f"{i}%"] for i in range(1, 10)]
        c = self.chart(["名称", "人数", "比例"], rows, "share")
        self.assertEqual((len(c["x"]), c["x"][-1], sum(c["series"][0]["v"])), (6, "其他", 45))
        self.assertEqual(self.chart(["名称", "人数", "比例"], rows, "bar")["series"][1], {"name": "比例", "unit": "%", "v": list(range(1, 10))})
        self.assertNotIn("share", boardshow.kinds({"headers": ["名称", "比例"], "rows": [[r[0], r[2]] for r in rows]}, None, []))      # 百分数加起来没有意义

    def test_每种卡片宽度都有样式(self):
        base = os.path.join(os.path.dirname(boards.__file__), "static")
        css, js = (open(os.path.join(base, f), encoding="utf-8").read() for f in ("app.css", "app.js"))
        for w in boards.WIDTHS:                          # 4 格是默认宽度
            self.assertTrue(w == 4 or f'.wc[data-w="{w}"]{{grid-column:auto/span {w}}}' in css, w)
        self.assertIn(str(list(boards.WIDTHS)).replace(" ", "") + ":HW_S", js)
        self.assertNotIn("behavior:'smooth'", js)          # 点了就到，不做滑动动画

    def test_过了截止的提醒能消掉(self):
        import datetime as dt
        from mailbot import engine, waits
        day = lambda n: (engine.now() + dt.timedelta(days=n)).isoformat()
        w = lambda i, n, **p: {"msg_id": i, "kind": "sent", "subject": i, "created": day(-9), "deadline": day(n), "status": "open", "people": {"a@x.com": dict({"name": "甲"}, **p)}}
        st = {"messages": {}, "waits": {k["msg_id"]: k for k in (w("过期", -1), w("没到期", 1), w("已回复", -1, replied_at=day(0)), w("刚催过", -1, reminded_at=day(-1)), w("催过很久", -1, reminded_at=day(-5)))}}
        self.assertEqual(sorted(x["msg_id"] for x in waits.late(st)), ["催过很久", "过期"])
        one = st["waits"]["过期"]
        one["late_ack"] = one["deadline"]
        self.assertEqual([x["msg_id"] for x in waits.late(st)], ["催过很久"])
        one["deadline"] = day(-2)                        # 改了截止时间，重新提醒
        self.assertEqual(len(waits.late(st)), 2)

    def test_每天记一次数字(self):
        charts.forget("c1")
        for day, v in (("2026-01-01", 5), ("2026-01-02", 6), ("2026-01-02", 7)):
            charts.record("c1", day, {"甲 人数": v, "甲 次数": 1}, {"甲 人数": "", "甲 次数": ""})
        show = {"set": "", "cols": [{"h": "名称"}, {"h": "人数"}, {"h": "次数"}]}
        c = self.chart(["名称", "人数", "次数"], [["甲", "7", "1"], ["乙", "2", "3"]], "trend", show)
        self.assertEqual((c["x"], c["series"]), (["2026-01-01", "2026-01-02"], [{"name": "甲", "unit": "", "v": [5, 7]}]))
        charts.forget("c1", "2026-01-01")
        self.assertEqual(list(charts.history("c1")["days"]), ["2026-01-02"])
        charts.forget("c1")
        self.assertEqual(charts.history("c1")["days"], {})

    def test_安全保护(self):
        """没允许发送，两步都拒绝；允许以后，AI 和自动任务也没有发送的途径"""
        with mock.patch.object(engine, "load_config", lambda: {"allow_send_after_confirm": False}):
            for f in (lambda: compose.send_prepare("1"), lambda: compose.send_confirm("1", "x")):
                with self.assertRaises(ValueError):
                    f()
        from mailbot import defaults, imapbox, outlook
        self.assertFalse(defaults.DEFAULT_CONFIG["allow_send_after_confirm"])
        for m in (imapbox, outlook):
            with self.assertRaises(m.SafetyViolation):
                m.send_confirmed_draft("1")
        for verb in ("send", "delete", "move"):
            with self.assertRaises(outlook.SafetyViolation):
                outlook._safety_check(f"{verb} message 1")

    @unittest.skipUnless(shutil.which("node"), "没有装 node")
    def test_页面脚本没有语法错误(self):
        """名字重复、少个括号，整个页面都打不开"""
        for f in glob.glob(os.path.join(ROOT, "mailbot", "static", "*.js")) + glob.glob(os.path.join(ROOT, "plugins", "*", "*.js")):
            r = subprocess.run(["node", "--check", f], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[:500])

    def test_改签名(self):
        from mailbot import web
        c = {"mail": {"kind": "imap", "signature": "旧"}, "signature_name": "标准"}
        web._set_sign(c, {"text": " 王小明 ", "name": "标准"})
        self.assertEqual((c["signature_text"], c["signature_name"], c["mail"]), ("王小明", "", {"kind": "imap"}))

    def test_转达不限定单位的叫法(self):
        f = analyzer.FORWARD_RE.findall
        for t in ("请通知各部门填报", "同步给各门店", "告知各班级家长", "提醒到各小组", "给到省区", "通知各省完成填报"):
            self.assertTrue(f(t), t)
        for t in ("通知各位老师", "提供给各位领导", "提醒各项注意", "转各自处理"):
            self.assertFalse(f(t), t)

    def test_核心程序不带某个行业的词(self):
        """行业专用的内容只能放 plugins/，核心里出现就拦住"""
        bad = []
        for base, _, fs in os.walk(os.path.join(ROOT, "mailbot")):
            for n in fs:
                if n.endswith((".py", ".js")):
                    with open(os.path.join(base, n), encoding="utf-8") as f:
                        bad += [f"{n}:{i}" for i, l in enumerate(f, 1) if re.search("分销商|特单|非指名|备货|签约省区|销售单位|经销商", l)]
        self.assertEqual(bad, [])


class 页面提示(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            self.js = f.read()

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_确认弹窗不丢内容(self):
        fn = self.js[self.js.index("function uiConfirm("):self.js.index("function uiPrompt(")]
        js = "const uiDialog=o=>o;" + fn + "console.log(JSON.stringify([uiConfirm('第一行\\n第二行',{title:'标题'}),uiConfirm('只有一行',{title:'标题'}),uiConfirm('问题？\\n说明')]))"
        r = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual([(x["title"], x["msg"]) for x in r], [("标题", "第一行\n第二行"), ("标题", "只有一行"), ("问题？", "说明")])

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_认得出还在用底稿的份(self):
        fn = self.js[self.js.index("function nmGeneric("):self.js.index("async function nmAIAll(")]
        js = "let D={ai_enabled:true},NM={split_file:'x',pieces:[{name:'甲',rows:3,body:null},{name:'乙',rows:3,body:'写好了'},{name:'丙',rows:3,on:false,body:null},{name:'丁',rows:null,body:null}]};" + fn \
            + "const a=nmGeneric().map(p=>p.name);NM.uniform=true;console.log(JSON.stringify([a,nmGeneric()]))"
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), [["甲"], []])

    def test_两个入口的正文旁边都能一次写全部(self):
        for a, b, w in (("function nmEachHtml(", "function nmLeaks(", "nmAIAll()"), ("function fwdFormHtml(", "function fwdBodyHtml(", "aiRewriteAllBtn()")):
            part = self.js[self.js.index(a):self.js.index(b)]
            self.assertGreater(part.index(w), part.index(">正文<"), "按钮要放在正文旁边，不能放在会滚走的顶部")

    def test_还有底稿时不能直接生成草稿(self):
        part = self.js[self.js.index("async function _nmSave("):self.js.index("async function _nmSend(")]
        self.assertLess(part.index("nmGeneric()"), part.index("/api/newmail/save"))


class 后台写和停在原处(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            self.js = f.read()

    def part(self, a, b):
        i = self.js.index(a)
        return self.js[i:self.js.index(b, i + len(a))]

    def node(self, code):
        return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_AI最多同时四个_其他操作不被堵住(self):
        js = self.part("const AI_API=", "const AIJ=") + """
        let now=0,max=0;const postNow=(p,b)=>new Promise(r=>{now++;max=Math.max(max,now);setTimeout(()=>{now--;r(b.n)},5)});
        Promise.all([...Array(9)].map((_,n)=>aiQueue('/api/compose/turn',{n}))).then(r=>console.log(JSON.stringify([max,r,AI_API.test('/api/forward/ai_body'),AI_API.test('/api/wait/status'),AI_API.test('/api/edit/put')])))"""
        self.assertEqual(self.node(js), [4, list(range(9)), True, False, False])

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_拆分结果写回自己那封(self):
        js = """let view='work',CP=null;const saved=[],post=(p,b)=>saved.push(b.key),fwdPut=()=>post('',{key:'fwd:'+FP.msg_id}),aiStart=()=>{},aiEnd=()=>{},openWork=()=>{};
        """ + self.part("let FP=null,FI=0", "async function openForward(") + """
        FP={msg_id:'1',sid:1,items:['甲'],v:'旧'};const J=fpJob(),off=fpBusy(J);FP={msg_id:'2',sid:2,items:['乙'],v:'正在看'};FI=3;
        fpIn(J,()=>{FP.v='新'});const a=[FPS.get('1').v,FP.v,FI,FP_BG,saved];
        FPS.set('1',{msg_id:'1',sid:9,items:[],v:'重置过'});fpIn(J,()=>{FP.v='不该写进来'});console.log(JSON.stringify([a,FPS.get('1').v,FP.v]))"""
        self.assertEqual(self.node(js), [["新", "正在看", 3, False, ["fwd:1"]], "重置过", "正在看"])

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_切换邮件时_草稿不会串到另一封(self):
        """甲的旧草稿还在读就切到乙：乙拿到的、存下的都只能是乙的。各种先后顺序都试一遍"""
        js = """const loadDir=async()=>{},loadPeople=async()=>{},toast=()=>{},histFix=h=>h||[],WB={},saved=[];let CP=null,DOM=null;
        const $=s=>s==='#cp_body'?DOM:s==='#cp_subj'?{value:DOM.subj}:null;
        let wait={};const post=(p,b)=>{if(p==='/api/edit/put'){saved.push([b.key,b.data&&b.data.draft.body]);return Promise.resolve({ok:true})}
          const id=b.email_id||b.key.slice(4);return new Promise(r=>setTimeout(()=>r({ok:true,result:p.endsWith('start')?{draft:{subject:id,body:'',to:[],cc:[]},id}:{time:1,data:{draft:{subject:id,body:id+'的草稿'},hist:[{role:'user',content:id}]}}}),wait[id+p.slice(-3)]||0))};
        """ + self.part("const CPS=new Map()", "async function resetCompose(") + self.part("function cpSaveNow(", "function setAction(") + """
        const bad=[];(async()=>{for(const a of [0,3,9])for(const b of [0,3,9])for(const c of [0,3,9])for(const gap of [0,4,12]){
          wait={'甲art':a,'甲get':b,'乙art':c,'乙get':c};CP=null;saved.length=0;
          const open=async id=>{if(CP)cpSaveNow();WB.mid=id;CP=null;await loadCompose(id);if(WB.mid===id&&CP)DOM={value:CP.draft.body,subj:CP.draft.subject,dataset:{mid:id}}};
          const x=open('甲');await new Promise(r=>setTimeout(r,gap));const y=open('乙');await x;await y;cpSaveNow();
          if(CP.id!=='乙'||CP.draft.body!=='乙的草稿'||CP.hist[0].content!=='乙'||saved.some(([k,v])=>v&&!v.startsWith(k.slice(4))))bad.push([a,b,c,gap,CP.id,CP.draft.body,saved.slice()])}
          DOM={value:'甲的内容',subj:'甲',dataset:{mid:'甲'}};syncCompose();console.log(JSON.stringify([bad,CP.draft.body]))})()"""
        self.assertEqual(self.node(js), [[], "乙的草稿"])

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_以前串了的草稿不会放进来_打开不刷新时间(self):
        js = """const loadDir=async()=>{},loadPeople=async()=>{},toast=()=>{},histFix=h=>h||[],WB={},saved=[];let CP=null,view='work',E=null;
        const $=s=>null,post=async(p,b)=>{if(p==='/api/edit/put'){saved.push([b.key,b.data&&b.data.draft.subject]);return {ok:true}}return {ok:true,result:p.endsWith('start')?{subject:'11月平台授信进展',draft:{subject:'回复：11月平台授信进展',body:'',to:[],cc:[]}}:E}};
        """ + self.part("const CPS=new Map()", "async function resetCompose(") + self.part("function cpSaveNow(", "function setAction(") + """
        const run=async(mid,subject)=>{saved.length=0;CP=null;WB.mid='7';E={time:'昨天',data:{mid,draft:{subject,body:'旧内容'},hist:[]}};await loadCompose('7');await 0;await 0;await 0;
          if(CP.restored)CP.last=JSON.stringify(cpSnapshot());const k=saved.slice();saved.length=0;cpSaveNow();return [CP.draft.body,!!CP.aside,k,CP.restored?saved.length:0]};
        (async()=>console.log(JSON.stringify([await run(undefined,'转发：服务器备货审批申请'),await run('9','回复：11月平台授信进展'),await run(undefined,'转发：11月平台授信进展'),await run('7','自己改的新主题叫法')])))()"""
        aside = ["", True]
        got = self.node(js)
        self.assertEqual([x[:2] for x in got], [aside, aside, ["旧内容", False], ["旧内容", False]])
        self.assertEqual([k for k, _ in got[0][2]], ["aside:7", "cmp:7"])          # 先另存，再清掉
        self.assertEqual([x[3] for x in got[2:]], [0, 0])                            # 没改过就不重新存

    @unittest.skipUnless(shutil.which("node"), "没有安装 node，跳过页面部分")
    def test_拆分草稿读到一半切走_不写进另一封(self):
        js = """const WB={},FPS=new Map(),FPN=new Map(),done=[];let FP=null,FI=0,FP_SID=0;const renderWork=()=>{},loadPeople=async()=>{},fwdCheckSplit=()=>{},fpInit=()=>{},fwdDiff=()=>null,autoSplit=()=>{},resplit=async()=>{await new Promise(r=>setTimeout(r,wait))};
        let wait=0;const applyFwdEdit=d=>done.push([FP.msg_id,d.v]),post=(p,b)=>new Promise(r=>setTimeout(()=>r({ok:true,result:p.endsWith('preview')?{items:[]}:{time:1,data:{v:b.key.slice(4),splitOpts:{a:1}}}}),wait));
        """ + self.part("async function loadSplit(", "function fwdSnapshot(") + """
        (async()=>{for(const gap of [0,3,7,11,16]){wait=5;WB.mid='甲';const x=loadSplit('甲');await new Promise(r=>setTimeout(r,gap));WB.mid='乙';wait=2;await loadSplit('乙');await x}console.log(JSON.stringify(done.filter(([a,b])=>a!==b).concat([done.length>=5])))})()"""
        self.assertEqual(self.node(js), [True])

    def test_后台不收别的邮件的草稿(self):
        for k in ("cmp:1", "fwd:1"):
            with self.assertRaises(ValueError):
                engine.put_edit(k, {"mid": "2", "draft": {}})

    def test_等AI时不认当前打开的那封(self):
        """等 AI 的时候可能已经切到别的邮件，之后只能用事先记下的 cp / J / nm"""
        after = self.part("const r=await post('/api/compose/turn'", "function addUnres(")
        self.assertNotRegex(after, r"(?<![A-Za-z_.])CP\.(draft|hist|busy|saved|warn)")
        for a, b in (("async function aiSplit(", "async function autoSplit("), ("async function aiRewriteAll(", "async function _createForward("), ("async function resplit(", "function anomalyList(")):
            part = self.part(a, b)
            self.assertNotIn("WB.mid", part)
            self.assertIn("fpIn(J", part[part.index("await post("):])

    def test_回顶部只有一个入口(self):
        """直接 scrollTo 到顶部、或者刷新时先清空列表，都会让页面跳走"""
        rest = self.js.replace(self.part("let PY=0;", "addEventListener('scroll'"), "").replace(self.part("function stay(fn)", "/* 整块重画前后"), "")
        self.assertEqual(self.part("function toTop()", "function keepPage").count("toTop()"), 1, "toTop 不能调用自己")
        self.assertNotRegex(rest, r"window\.scroll(To|By)?\(")
        self.assertNotIn("innerHTML=''", self.part("let WT=null", "/* 待办页「跟进」这一栏"))

    def test_推迟中的_所有计数用同一个口径(self):
        """以前首页「待办 2」「截止预警 3」：一个去掉了推迟的，一个没去"""
        self.assertEqual(re.findall(r"D\.alerts\.(?:length|filter\(match)", self.js), [], "数个数、列清单都要先过 live()")

    def test_首页重画时先撑住高度(self):
        s = self.part("function homeDraw(", "\n")
        a, b, c = s.index("v.style.minHeight=v.offsetHeight"), s.index("v.innerHTML=home()"), s.index("v.style.minHeight=''")
        self.assertTrue(a < b < s.index("homeAfter()") < c)
        self.assertEqual(self.js.count("$('#v-home').innerHTML="), self.js.count("if(!D)$('#v-home').innerHTML="), "重画首页只能走 homeDraw")

    def test_跟进只有一套操作_处处能忽略(self):
        """以前首页、联系人页各写各的按钮，只有「催一下」，没法忽略；待办页里也找不到跟进"""
        self.assertIn("'ignored'", self.part("const waitActs=", "\n"))
        self.assertEqual(self.js.count("${waitActs(w)}"), 2, "首页和联系人页都要用 waitActs")
        self.assertIn("['waits',LABEL.waits", self.part("function todosView(", "function tdGroupMenu("))
        self.assertIn("waits:'waits'", self.part("const OLD_VIEW=", "\n"))
        for line in self.js.splitlines():      # 改了任何一件，都要重新读并更新正在显示它的页面
            if re.search(r"post\('/api/wait/(status|ignore_person|mark|deadline)'", line):
                self.assertIn("waitsView()", line, line[:80])

    def test_界面上同一件事只有一个叫法(self):
        """「转达」统一叫「转发」，「等待回复」页并进「跟进」，「通讯录」和左侧菜单一样叫「联系人」"""
        import re
        ui = re.sub(r"/\^\(?转达[^/]*/|/\*.*?\*/|//[^\n]*|转\[发达\]", "", self.js, flags=re.S)
        for w in ("转达", "「等待回复」", "通讯录"):
            self.assertNotIn(w, ui)

    def test_待办标题点了去邮件(self):
        self.assertIn('onclick="tdOpenMail(event,this)"', self.part("function tdRow(", "\nfunction tdPick("))
        self.assertIn("openWork(", self.part("function tdOpenMail(", "\n"))

    def test_抄送不绑定Leader(self):
        self.assertNotRegex(self.js, r"[^a-zA-Z]Leader")

    def test_隔天的建议换算日期(self):
        from unittest import mock
        import datetime as d
        from mailbot import plan
        with mock.patch.object(plan.engine, "now", lambda: d.datetime(2026, 12, 17, 9)):
            f = lambda s, day: plan._today_words({"hint": s, "time": day}, day)["hint"]
            self.assertEqual(f("再在明天中午前回复", "2026-12-16"), "再在今天中午前回复")
            self.assertEqual(f("今天18:00前，后天再看", "2026-12-16"), "12月16日18:00前，明天再看")
            self.assertEqual(f("明天中午前回复", "2026-12-17"), "明天中午前回复")

    def test_设置分区里的每一项都能保存(self):
        """挪动设置项时不能丢：保存时要读的每个输入框，页面上都得有"""
        import re
        save = self.part("async function saveSettings(", "\n}")
        page = self.part("async function settingsView(", "/* 设置页顶部的分区导航")
        for i in set(re.findall(r"\$\('#(s_\w+)'\)", save)):
            self.assertTrue(f'id="{i}"' in page or f"sw('{i}'" in page, i)
            self.assertEqual(page.count(f'id="{i}"') + page.count(f"sw('{i}'"), 1, i + " 重复了")

    def test_联系人和设置改完就自动保存_不用再点保存(self):
        js = core_read("app.js") + core_read("scene.js")
        for old in ("有未保存的修改", "保存设置", "点「保存」", "右上角「保存」", "savebar", "CT.dirty"):
            self.assertNotIn(old, js)
        self.assertIn("vs.onchange=()=>SETS.touch()", js)
        self.assertIn("const ctDirty=()=>CTS.touch()", js)
        self.assertIn("!await saveAll()", self.part("async function restartBk(", "\n"))      # 重启前先存完

    def test_按钮代码里不能夹换行符(self):
        """模板字符串里的 \\n 会变成真换行，写在 onclick 里的字符串就断了，点了没反应"""
        import re
        d = os.path.join(os.path.dirname(engine.__file__), "static")
        for n in os.listdir(d):
            if n.endswith(".js"):
                self.assertEqual(re.findall(r'on(?:click|change|input)="[^"]*(?<!\\)\\n[^"]*"', core_read(n)), [], n)

    def test_日期格式里不能直接写中文(self):
        """Windows 上的旧版 Python 会报错：写成 f"{d:%m}月{d:%d}日"，不要写 f"{d:%m月%d日}" """
        import re
        d = os.path.dirname(engine.__file__)
        for n in os.listdir(d):
            if n.endswith(".py"):
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    bad = [i for i, x in enumerate(f, 1) if re.search(r":%[^{}\"']*[^\x00-\x7f{}\"'][^{}\"']*\}|strftime\([^)]*[^\x00-\x7f]", x)]
                self.assertEqual(bad, [], n)

    def test_日期格式里不能用去掉前导零的写法(self):
        """%-m、%-d 只有 Mac 认，Windows 直接报错：写成 f"{d.month}月{d.day}日"。检查脚本也要在 Windows 上跑，一起查"""
        import re
        for d in (os.path.join(ROOT, "mailbot"), os.path.join(ROOT, "tests"), os.path.join(ROOT, "tools"), ROOT):
            for n in os.listdir(d):
                if n.endswith(".py"):
                    with open(os.path.join(d, n), encoding="utf-8") as f:
                        bad = [i for i, x in enumerate(f, 1) if re.search(r"(?::|strftime\([\"'])[^{}\"']*%[-#][a-zA-Z]", x)]
                    self.assertEqual(bad, [], n)

    def test_有新版本会亮小红点_每个版本只弹一次通知(self):
        from mailbot import osutil, update
        cfg, told, n = {"update": {}}, [], []

        def check(ok=True):
            n.append(1)
            if not ok:
                raise ValueError("没网")
            return {"new": True, "tag": "v9.9", "latest": "9.9"}
        clock = [1000.0]
        with mock.patch.object(update, "check", check), mock.patch.object(update, "repo", lambda *a: "a/b"), mock.patch.object(engine, "load_config", lambda: cfg), \
                mock.patch.object(engine, "save_config", lambda c: None), mock.patch.object(osutil, "notify", lambda *a: told.append(a)), \
                mock.patch.object(update.time, "time", lambda: clock[0]), mock.patch.dict(update._state, {"next": 0}):
            update.daily()
            update.daily()
            self.assertEqual((len(n), len(told)), (1, 1))
            clock[0] += 6 * 3600
            update.daily()
            self.assertEqual((len(n), len(told)), (2, 1))
            clock[0] += 6 * 3600
            with mock.patch.object(update, "check", lambda: check(False)):
                update.daily()
            clock[0] += 3600
            update.daily()
            self.assertEqual(len(n), 4)
        self.assertIn("D.update", self.js[self.js.index("function renderNav("):][:1500])

    def test_程序写的配置_保存设置时不会被页面上的旧数据盖掉(self):
        import re
        from mailbot.defaults import SERVER_KEYS, SETTINGS_KEYS
        wrote = set()
        for f in glob.glob(os.path.join(ROOT, "mailbot", "*.py")) + glob.glob(os.path.join(ROOT, "plugins", "*", "*.py")):
            src = open(f, encoding="utf-8").read()
            wrote |= set(re.findall(r'\b(?:cfg|c2)\["([a-z_]+)"\]\s*=(?!=)', src))
            wrote |= set(re.findall(r'\b(?:cfg|c2)\.setdefault\("([a-z_]+)"', src))
            wrote |= set(re.findall(r'\b(?:cfg|c2)\["([a-z_]+)"\]\.(?:append|update|extend|insert)', src))
        self.assertEqual(wrote - set(SERVER_KEYS) - set(SETTINGS_KEYS) - {"rescued"}, set(),
                         "新写入的配置项要在 defaults.SERVER_KEYS（程序写的）或 SETTINGS_KEYS（设置页编辑的）里登记")
        self.assertIn("for k in SERVER_KEYS", self.web if hasattr(self, "web") else open(os.path.join(ROOT, "mailbot", "web.py"), encoding="utf-8").read())

    def test_手动选了场景后开了AI_提示一次可以让AI优化(self):
        from unittest import mock
        from mailbot import web, llm
        cfg = {"scene": {"id": "pm", "name": "项目经理"}, "ai": {}}
        with mock.patch.object(llm, "ready", return_value=True):
            self.assertTrue(web._scene_ai_tip(cfg))
            self.assertFalse(web._scene_ai_tip(dict(cfg, scene={})))            # 还没选场景：引导里那一步会提醒
            self.assertFalse(web._scene_ai_tip(dict(cfg, scene_ai="done")))     # 让 AI 识别过
            self.assertFalse(web._scene_ai_tip(dict(cfg, scene_ai="off")))      # 点了「不用了」
        with mock.patch.object(llm, "ready", return_value=False):
            self.assertFalse(web._scene_ai_tip(cfg))                             # 没开 AI 不提
        from mailbot.defaults import SERVER_KEYS
        self.assertIn("scene_ai", SERVER_KEYS)                                    # 保存设置时不会被盖回去
        self.assertIn("D.scene_ai_tip", open(os.path.join(ROOT, "mailbot", "static", "review.js"), encoding="utf-8").read())

    def test_新手引导有选场景这一步_选了就算完成(self):
        g = self.part("function guideCard(", "/* ---------- 列表页")
        self.assertIn("goSet('场景与分类')", g)
        self.assertIn("D.scene_name", g)
        self.assertIn('--n:${st.length}', g)                           # 加了步骤，栏数跟着变，不会挤到下一行
        web = open(os.path.join(ROOT, "mailbot", "web.py"), encoding="utf-8").read()
        self.assertIn('"scene_name": (cfg.get("scene") or {}).get("name")', web)

    def test_当前版本在更新记录里有说明(self):
        from mailbot import __version__, update
        top = update.history()[0]
        self.assertEqual(top["version"], __version__)
        # 每一版只列几条主要更新、每条一句话；小的改进和修复放进「### 改进和修复」，界面上只说有几处
        for v in update.history(20):
            self.assertTrue(1 <= len(v["items"]) <= 5 and all(len(x) <= 45 for x in v["items"]), (v["version"], v["items"]))
        self.assertTrue(update.section(__version__).startswith("- "))      # 发布到 GitHub 的说明也从这里取
        self.assertIn("release_notes.py", open(os.path.join(ROOT, ".github", "workflows", "release.yml"), encoding="utf-8").read())
        n = update.notes("- 新功能 A\n\n### 改进和修复\n\n- 小修 1\n- 小修 2")
        self.assertEqual((n["items"], len(n["minor"])), (["新功能 A"], 2))
        self.assertIn("优化使用体验，修复已知问题", self.part("function updItems(", "function updLog("))   # 小修小补合成一条，不报条数

    def test_设置里同一件事只有一个地方填(self):
        import re
        page = self.part("async function settingsView(", "/* 设置页顶部的分区导航")
        heads = re.findall(r"<h2>([^<]+)</h2>", page)
        self.assertEqual(len(heads), len(set(heads)))
        sc = core_read("scene.js")
        self.assertNotRegex(sc, r"SC_W=\{[^}]*low:")             # 不重要的词只在分类里填（算低优先级）
        self.assertNotIn("主题词", page)
        self.assertNotIn("保存分类", sc)                          # 整页一起自动保存
        self.assertRegex(sc, r"async function sceneDo\([^)]*\)\{if\(!await SETS\.flush\(\)\)return")
        self.assertIn("await sceneSave()", self.part("async function saveSettings(", "\n}"))


def core_read(n):
    with open(os.path.join(os.path.dirname(engine.__file__), "static", n), encoding="utf-8") as f:
        return f.read()


class 智能处理(unittest.TestCase):
    def go(self, draft, auto=True, cur=None, say="理由"):
        seen = {}

        def ask(ai, msgs, **k):
            seen["ctx"] = msgs[1]["content"]
            return {"say": say, "draft": draft}
        cfg = dict(json.loads(json.dumps(engine.DEFAULT_CONFIG if hasattr(engine, "DEFAULT_CONFIG") else {})), account="me@example.com", my_name="王小明",
                   groups=[], boards=[], directory=[{"name": "赵老师", "email": "zhao@example.com"}], ai={})
        m = {"id": "1", "sender": "li@example.com", "sender_name": "李老师", "time": "2026-12-16T10:00:00", "subject": "报名表", "attachments": ["报名表.xlsx"]}
        with mock.patch.object(engine, "load_config", lambda: cfg), mock.patch.object(engine, "load_state", lambda: {"messages": {"1": m}, "todos": {}}), \
                mock.patch.object(llm, "ready", lambda a: True), mock.patch.object(llm, "ask_json", ask), mock.patch.object(engine, "ai_conf", lambda c: {}), \
                mock.patch.object(compose, "_original", lambda i: (m, "请转给各班", ["me@example.com"], [])):
            r = compose.turn("1", [{"role": "user", "content": "看一下这封邮件，判断该怎么处理，并直接准备好。"}], cur or {"action": "reply", "to": ["li@example.com"]}, auto)
        return r, seen["ctx"]

    def test_不预设是回复(self):
        r, ctx = self.go({"action": "forward", "to": ["zhao@example.com"], "body": "赵老师，你好：", "attach_original": True})
        self.assertEqual((r["draft"]["action"], r["draft"]["to"], r["draft"]["attach_original"]), ("forward", ["zhao@example.com"], True))
        self.assertNotIn("保持这个操作", ctx)
        self.assertIn("不要默认回复", ctx)
        self.assertIn("保持这个操作", self.go({"action": "reply", "body": "好"}, auto=False)[1])

    def test_不用写时草稿不动_要拆分时转过去(self):
        cur = {"action": "reply", "to": ["li@example.com"], "body": "写了一半"}
        r, _ = self.go({"action": "none"}, cur=cur, say="只是通知")
        self.assertEqual((r["switch"], r["say"], r["draft"]), ("none", "只是通知", cur))
        self.assertEqual(self.go({"action": "split"})[0]["switch"], "split")
        # 说理由时提到「3 封」之类的字眼，不能被当成要拆分
        self.assertNotIn("switch", self.go({"action": "reply", "body": "好"}, say="对方催了 3 封，已写好回复")[0])


def _src(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


class 重复待办(unittest.TestCase):
    """页面每次刷新都要找重复。以前两两比较，两千条待办要十几秒，页面一直转圈。"""
    def plain(self, act):
        """最直白的两两比较：结果必须和它一模一样。"""
        from mailbot import plan
        out = {}
        for i, a in enumerate(act):
            for b in act[i + 1:]:
                if (a["kind"] == "forward") != (b["kind"] == "forward") or b["id"] in a["not_dupe_of"] or a["id"] in b["not_dupe_of"]:
                    continue
                same = plan._codes(a["title"]) & plan._codes(b["title"])
                if same or plan.similar(a["title"], b["title"]) >= 0.8:
                    why = f"单号相同：{sorted(same)[0]}" if same else "标题几乎一样"
                    out.setdefault(a["id"], (b["id"], why))
                    out.setdefault(b["id"], (a["id"], why))
        return out

    def make(self, r, n):
        words = "项目 进度 周报 审批 采购 合同 十二月 第一轮 第二轮 数据 反馈 请 整理 A".split()
        return [{"id": str(i), "status": "open", "kind": r.choice(["forward", "action", "action"]), "not_dupe_of": [str((i + 1) % n)] if r.random() < 0.1 else [],
                 "title": r.choice(["", "", "待审批："]) + "".join(r.choices(words, k=r.randint(0, 7))) + r.choice(["", "", f"PO-{r.randint(100000, 100009)}", f" {r.randint(1, 30)}"])} for i in range(n)]

    def test_和两两比较的结果一样(self):
        import random
        from mailbot import plan
        r = random.Random(7)
        for n in [5, 40, 80] * 12:
            act = self.make(r, n)
            self.assertEqual(plan.dupes({"todos": {t["id"]: t for t in act}}), self.plain(act))

    def test_几千条待办也很快(self):
        import time
        from mailbot import plan
        act = [{"id": str(i), "status": "open", "kind": "action", "not_dupe_of": [], "title": f"{('年底项目进度', '验收材料', '待修复问题清单', '导出功能')[i % 4]} 编号{i}"} for i in range(3000)]
        t = time.process_time()
        plan.dupes({"todos": {t["id"]: t for t in act}})
        self.assertLess(time.process_time() - t, 5)


class 待办和自动规则(unittest.TestCase):
    """手动加待办、星标重点、自动转发规则、消息：都只用临时数据。"""
    def setUp(self):
        self.cfg = json.loads(json.dumps(CFG))
        m = {"id": "m1", "sender": "Su@Test.cn", "sender_name": "苏晴", "time": "2026-12-16T10:00:00", "subject": "周报数据1216",
             "snippet": "请大家12月19日前反馈", "category": "fyi", "conversation": "c1", "attachments": []}
        engine.save_state({"messages": {"m1": m}, "todos": {}})
        ps = [mock.patch.object(engine, "load_config", lambda *a, **k: self.cfg), mock.patch.object(engine, "save_config", lambda c: self.cfg.update(c))]
        for x in ps:
            x.start()
            self.addCleanup(x.stop)

    def test_没识别的邮件能加进待办_截止时间自己找_撤销会忘掉规律(self):
        r = engine.set_category("m1", "todo")
        t = engine.load_state()["todos"][r["opened"]]
        self.assertEqual((t["status"], t["deadline"][:10], r["old"], r["learned"]), ("open", "2026-12-19", "fyi", True))
        self.assertTrue(self.cfg["learned_rules"])
        engine.set_category("m1", r["old"], False, True)
        self.assertFalse(self.cfg["learned_rules"])
        self.assertNotEqual(engine.load_state()["todos"][r["opened"]]["status"], "open")
        js = _src("mailbot/static/app.js")
        self.assertIn("mkTodo(", js[js.index("function wbNav("):][:1500])     # 邮件页上一定要有入口

    def test_邮件待办也能标重点_首页先排它(self):
        from mailbot import manual
        tid = engine.set_category("m1", "todo")["opened"]
        self.assertTrue(manual.update(tid, {"star": True, "status": "done"})["star"])
        self.assertEqual(engine.load_state()["todos"][tid]["status"], "open")    # 邮件待办只能改允许的字段
        web = _src("mailbot/web.py")
        tips = web[web.index("# 1) 今天的 3 件事"):][:600]
        self.assertLess(tips.index('t.get("star")'), tips.index('content.get("focus")'))

    def test_自动转发规则_只认同一个人的同一类_关了就不再触发(self):
        from mailbot import autorules, learn
        r = autorules.add("split", "m1")
        self.assertEqual(self.cfg["learned_rules"][-1]["category"], "forward")
        same = {"sender": "su@test.cn", "subject": "回复：周报数据1223"}
        self.assertEqual(autorules.match(self.cfg, same)["id"], r["id"])
        self.assertIsNone(autorules.match(self.cfg, dict(same, sender="other@test.cn")))
        self.assertIsNone(autorules.match(self.cfg, dict(same, subject="请假申请")))
        self.assertEqual(autorules.match(self.cfg, dict(same, subject="周报数据（第三轮）"))["id"], r["id"])    # 多了「第几轮」也算同一类
        self.assertIsNone(autorules.match(self.cfg, dict(same, subject="周报")))                              # 太短的不算
        autorules.ran(r["id"], 3)
        self.assertEqual((self.cfg["auto_rules"][0]["runs"], self.cfg["auto_rules"][0]["last"]["drafts"]), (1, 3))
        st = engine.load_state()
        st["messages"]["m2"] = dict(st["messages"]["m1"], id="m2", subject="周报数据（第三轮）")
        engine.save_state(st)
        self.assertEqual(autorules.find("m2")["id"], r["id"])          # 页面上判断「设没设过」和触发用同一套规则
        autorules.update(r["id"], on=False)                            # 暂停：自动拆分和分类都停
        self.assertIsNone(autorules.match(self.cfg, same))
        self.assertIsNone(learn.find(self.cfg, same["sender"], same["subject"]))
        v = autorules.view()["items"]
        self.assertEqual([(x["id"], x["on"]) for x in v], [(r["id"], False)])    # 跟着它的分类规律不重复显示
        autorules.update(r["id"], delete=True)
        self.assertEqual((self.cfg["auto_rules"], self.cfg["learned_rules"]), ([], []))
        # 扫描里只有一处能发，而且要先过 autorules.sends（两个开关都要本人打开，见 test_autosend.py）；拆分的始终只存草稿
        eng = _src("mailbot/engine.py")
        block = eng[eng.index("def auto_forward_one("):eng.index("def make_forward_drafts(")]
        self.assertIn("make_forward_drafts(mid,", block)
        self.assertEqual((eng.count("send_auto("), eng.count("send_confirm")), (1, 0))
        self.assertLess(block.index("autorules.sends(load_config(), rule)"), block.index("compose.send_auto("))
        self.assertNotIn("send_confirmed_draft", eng + _src("mailbot/autorules.py"))

    def test_自己新建_按关键词_不限发件人要写够字(self):
        from mailbot import autorules, learn
        with self.assertRaises(ValueError):
            autorules.add("fyi", keyword="周报")                   # 不限发件人又太短：会误伤
        with self.assertRaises(ValueError):
            autorules.add("forward_to", sender="su@test.cn", keyword="周报数据")      # 转给谁没写
        autorules.add("fyi", keyword="系统通知邮件")
        self.assertEqual(learn.find(self.cfg, "any@x.cn", "【系统通知邮件】1216")["category"], "fyi")
        with self.assertRaises(ValueError):                                          # 认不出的不悄悄丢掉，免得少发一个人
            autorules.add("forward_to", sender="su@test.cn", keyword="周报数据", to=["wang@test.cn", "坏地址"])
        r = autorules.add("forward_to", sender="su@test.cn", keyword="周报数据", to=["wang@test.cn", "江苏对接"])   # 姓名也认得
        self.assertEqual(next(x for x in self.cfg["auto_rules"] if x["id"] == r["id"])["to"], ["wang@test.cn", "0@test.cn"])
        autorules.add("star", sender="su@test.cn", keyword="周报数据")             # 同一类再设一次：替换，不叠两条
        self.assertEqual([x["action"] for x in self.cfg["auto_rules"]], ["star"])
        self.assertEqual(learn.find(self.cfg, "su@test.cn", "周报数据1223")["category"], "todo")

    def test_建议_从邮件和操作里找规律_忽略了不再提(self):
        from mailbot import autorules
        st = engine.load_state()
        for i, subj in enumerate(["周报数据（第二轮）", "周报数据1213", "回复：周报数据"]):
            st["messages"][f"r{i}"] = dict(st["messages"]["m1"], id=f"r{i}", subject=subj, time=f"2026-12-1{i}T10:00:00",
                                            actions=[{"type": "relay", "draft_id": f"d{i}", "state": "draft", "to": ["a@test.cn"]}])
        for i, subj in enumerate(["11月库存收集", "12月库存收集", "10月库存收集"]):      # 「月」挨着会变的数字，不算不变的部分
            st["messages"][f"c{i}"] = dict(st["messages"]["m1"], id=f"c{i}", sender="crm@test.cn", sender_name="CRM", subject=subj,
                                            time=f"2026-12-0{i + 1}T10:00:00", actions=[])
        st["messages"]["c9"] = dict(st["messages"]["c0"], id="c9", subject="请假申请")     # 同一个人别的邮件不算进来
        st["habits"] = {"skip": {"crm@test.cn|库存收集": ["c0", "c1"]}}
        engine.save_state(st)
        sg = autorules.suggest()
        self.assertEqual([(x["action"], x["sender"], x["kw"]) for x in sg], [("split", "su@test.cn", "周报数据"), ("fyi", "crm@test.cn", "库存收集")])
        self.assertEqual(sg[0]["why"], "最近 4 封里，你拆分了 3 封")
        autorules.ignore(sg[1]["sid"])
        autorules.accept(sg[0]["sid"])
        self.assertEqual(autorules.suggest(), [])                  # 设好的、忽略的都不再建议

    def test_开了AI_由AI挑规律写理由_不值得的不提(self):
        from unittest import mock
        import time
        from mailbot import autorules, llm
        st = engine.load_state()
        for i, subj in enumerate(["周报数据1209", "周报数据1213"]):
            st["messages"][f"r{i}"] = dict(st["messages"]["m1"], id=f"r{i}", subject=subj, time=f"2026-12-1{i}T10:00:00",
                                            actions=[{"type": "relay", "draft_id": f"d{i}", "state": "draft"}])
        engine.save_state(st)
        autorules._ai.update(time=0, sig="", ok="", items=[])
        ans = {"items": [{"i": 0, "action": "star", "keyword": "周报", "why": "每周都要拆，设了省事"}]}
        with mock.patch.object(llm, "ready", return_value=True), mock.patch.object(llm, "ask_json", return_value=ans) as ask:
            autorules.suggest()
            for _ in range(50):
                if not autorules._ai["busy"] and autorules._ai["ok"]:
                    break
                time.sleep(0.02)
            sg = autorules.suggest()
            self.assertEqual([(x["action"], x["kw"], x["why"], x["ai"]) for x in sg], [("star", "周报", "每周都要拆，设了省事", True)])
            self.assertIn("周报数据", ask.call_args[0][1])            # 给 AI 的是统计出来的规律
            ans["items"] = []
            autorules._ai.update(time=0, sig="")
            autorules.suggest()
            for _ in range(50):
                if not autorules._ai["busy"] and autorules._ai["time"]:
                    break
                time.sleep(0.02)
            self.assertEqual(autorules.suggest(), [])               # AI 觉得不值得：不提
        autorules._ai.update(time=0, sig="", ok="", items=[])

    def test_不变的部分是比出来的_不是写死的格式(self):
        from mailbot import autorules, learn
        fam = lambda subs: [f["kw"] for f in autorules.families([{"id": str(i), "subject": x} for i, x in enumerate(subs)]) if len(f["ids"]) > 1]
        self.assertEqual(fam(["月度报表（1-12月 + 明细）- 张三", "月度报表（1-11月 + 明细）- 李四", "请假申请"]), ["月度报表"])
        self.assertEqual(fam(["Q4项目进展跟进—1209", "Q4项目进展跟进—1216"]), ["Q4项目进展跟进"])
        self.assertEqual(fam(["会议纪要1209", "会议纪要1216"]), ["会议纪要"])          # 「要」后面的数字没变，不能误删
        self.assertEqual(fam(["Weekly sync notes 12/09", "Weekly sync notes 12/16", "Budget review"]), ["Weekly sync notes"])   # 不限中文
        # 以前的规则存的是整个主题：打开页面时按你的邮件比出不变的部分，范围不扩大
        st = engine.load_state()
        for i, subj in enumerate(["月度报表（1-11月 + 明细）- 李四", "月度报表（1-10月 + 明细）- 王五"]):
            st["messages"][f"o{i}"] = dict(st["messages"]["m1"], id=f"o{i}", subject=subj, time=f"2026-12-0{i + 1}T10:00:00")
        engine.save_state(st)
        self.cfg["auto_rules"] = [{"id": "old1", "action": "split", "sender": "su@test.cn", "key": learn.subject_key("月度报表"),
                                   "example": "月度报表（1-12月 + 明细）- 张三", "on": True}]
        autorules.view()
        self.assertEqual(self.cfg["auto_rules"][0]["kw"], "月度报表")
        self.assertTrue(autorules.match(self.cfg, {"sender": "su@test.cn", "subject": "月度报表（1-1月 + 明细）- 赵六"}))
        # 限定了发件人：两个字的关键词也行，但新邮件主题里要真的有这几个字
        autorules.add("todo", sender="su@test.cn", keyword="周报")
        self.assertEqual(learn.find(self.cfg, "su@test.cn", "第51周周报")["category"], "todo")
        self.assertIsNone(learn.find(self.cfg, "su@test.cn", "周会纪要"))

    def test_详情里看历史_能改关键词(self):
        from mailbot import autorules
        st = engine.load_state()
        st["messages"]["h1"] = dict(st["messages"]["m1"], id="h1", subject="周报数据1209", time="2026-12-09T10:00:00",
                                    actions=[{"type": "relay", "draft_id": "d1", "state": "sent", "groups": ["一组", "二组"], "to": ["a@test.cn"]}])
        st["messages"]["h2"] = dict(st["messages"]["m1"], id="h2", subject="请假申请", time="2026-12-10T10:00:00")
        engine.save_state(st)
        r = autorules.add("split", "m1")
        h = autorules.history(r["id"])
        self.assertEqual([x["id"] for x in h], ["m1", "h1"])          # 新的在前；别的主题不算
        self.assertEqual((h[1]["did"], h[1]["state"]), ("拆分给 一组、二组", "已发送"))
        st = engine.load_state()                                   # 自动拆的一封，草稿还没发
        st["messages"]["m1"]["actions"] = [{"type": "relay", "draft_id": "d2", "state": "draft", "groups": ["一组"], "to": ["a@test.cn"], "files": ["一组.xlsx"]}]
        engine.save_state(st)
        autorules.ran(r["id"], 1, "m1")
        d = autorules.detail(r["id"])
        self.assertEqual([(x["id"], x["mid"], x["files"]) for x in d["pending"]], [("d2", "m1", ["一组.xlsx"])])   # 详情里等你发的草稿
        self.assertEqual({k: d["stats"][k] for k in ("n", "handled", "auto", "sent", "runs")}, {"n": 2, "handled": 2, "auto": 1, "sent": 1, "runs": 1})
        self.assertTrue(d["mails"][0]["auto"])
        n = autorules.edit(r["id"], keyword="周报", action="star")
        self.assertEqual([(x["id"], x["action"], x["kw"], x["runs"]) for x in self.cfg["auto_rules"]], [(n["id"], "star", "周报", 1)])   # 执行记录带过去
        self.assertEqual(len([x for x in self.cfg["learned_rules"] if x.get("by")]), 1)              # 旧的跟随规律一起删了

    def test_一句话让AI新建自动化_只填表不保存(self):
        from mailbot import autorules, llm
        st = engine.load_state()
        st["messages"]["h1"] = dict(st["messages"]["m1"], id="h1", subject="周报数据1209", time="2026-12-09T10:00:00")
        engine.save_state(st)
        ans = {"sender": "苏晴", "keyword": "周报", "action": "forward_to", "to": ["江苏对接"], "cc": ["9@nowhere", "不认识的人"], "say": "苏晴的周报转给江苏"}
        with mock.patch.object(llm, "ask_json", return_value=ans) as ask:
            r = autorules.ai_draft("苏晴每周的周报数据直接转给江苏对接")
        self.assertEqual((r["sender"], r["keyword"], r["action"], r["to"], r["cc"], r["n"]),
                         ("su@test.cn", "周报数据", "forward_to", ["0@test.cn"], [], 2))     # 人名换成邮箱；关键词换成比出来的不变部分；认不出的收件人丢掉
        prompt = ask.call_args[0][1]
        self.assertIn("苏晴每周的周报数据直接转给江苏对接", prompt)
        self.assertIn("周报数据1216", prompt)                                  # 给 AI 看最近的发件人和主题
        self.assertEqual(self.cfg.get("auto_rules") or [], [])                # 只是填好表，不直接保存
        with mock.patch.object(engine, "ai_conf", lambda c=None: {"enabled": False}), self.assertRaises(ValueError):
            autorules.ai_draft("随便")

    def test_详情里写明每次怎么做_拆给谁_抄送谁_几封等你发(self):
        from mailbot import autorules
        r = autorules.add("split", "m1")
        self.assertEqual(autorules.detail(r["id"])["plan"]["groups"], [])     # 还没拆过：说明按联系人分组拆
        st = engine.load_state()
        st["messages"]["m1"]["actions"] = [{"type": "relay", "draft_id": "d1", "state": "draft", "groups": ["江苏"], "to": ["old@test.cn"], "files": ["江苏.xlsx"]},
                                           {"type": "relay", "draft_id": "d2", "state": "sent", "groups": ["浙江"], "to": ["1@test.cn"], "files": []}]
        engine.save_state(st)
        autorules.ran(r["id"], 2, "m1")
        self.cfg["forward_cc"] = ["boss@test.cn"]
        p = autorules.detail(r["id"])["plan"]
        self.assertEqual([(g["name"], g["to"], g["cc"], g["files"]) for g in p["groups"]],
                         [("江苏", ["江苏对接"], ["boss@test.cn"], ["江苏.xlsx"]), ("浙江", ["浙江对接"], ["boss@test.cn"], [])])   # 收件人按联系人里现在的分组
        self.assertEqual(p["from"]["id"], "m1")
        self.assertEqual(next(x for x in autorules.view()["items"] if x["id"] == r["id"])["wait"], 1)   # 列表里显示几封等你发
        f = autorules.add("forward_to", sender="su@test.cn", keyword="周报数据", to=["0@test.cn"], cc=["1@test.cn", "0@test.cn"])
        rule = next(x for x in self.cfg["auto_rules"] if x["id"] == f["id"])
        self.assertEqual((rule["to"], rule["cc"]), (["0@test.cn"], ["1@test.cn"]))          # 抄送去掉和收件人重复的
        g = autorules.detail(f["id"])["plan"]["groups"][0]
        self.assertEqual((g["to"], g["cc"]), (["江苏对接"], ["浙江对接"]))

    def test_流程里单独改某一份的收件人_只对这条生效_自动拆时照着用(self):
        from mailbot import autorules, forward
        r = autorules.add("split", "m1")
        st = engine.load_state()
        st["messages"]["m1"]["actions"] = [{"type": "relay", "draft_id": "d1", "state": "draft", "groups": ["江苏"], "to": ["0@test.cn"], "files": []},
                                           {"type": "relay", "draft_id": "d2", "state": "draft", "groups": ["浙江"], "to": ["1@test.cn"], "files": []}]
        engine.save_state(st)
        autorules.set_route(r["id"], "江苏", to=["浙江对接"], cc=["x@test.cn"])      # 写姓名也认得
        autorules.set_route(r["id"], "浙江", off=True)
        g = {x["name"]: x for x in autorules.detail(r["id"])["plan"]["groups"]}
        self.assertEqual((g["江苏"]["to"], g["江苏"]["cc"], g["江苏"]["own"]), (["浙江对接"], ["x@test.cn"], True))
        self.assertTrue(g["浙江"]["off"])
        with self.assertRaises(ValueError):
            autorules.set_route(r["id"], "江苏", to=["没这个人"])                   # 认不出不猜
        with self.assertRaises(ValueError):
            autorules.set_route(r["id"], "江苏", to=[])
        route = next(x for x in self.cfg["auto_rules"] if x["id"] == r["id"])["route"]
        items = [{"group": "江苏", "to": ["0@test.cn"], "cc": []}, {"group": "浙江", "to": ["1@test.cn"], "cc": []}, {"group": "上海", "to": ["s@test.cn"], "cc": []}]
        self.assertEqual([(i["group"], i["to"], i["cc"]) for i in autorules.apply_route(items, route)],
                         [("江苏", ["1@test.cn"], ["x@test.cn"]), ("上海", ["s@test.cn"], [])])
        with mock.patch.object(forward, "prepare", return_value={"items": [dict(i, subject="s", body="b", files=[], skip=False, selected=True) for i in items],
                                                                  "ai_ready": False, "checks": [], "known": True, "recommend": "split", "needs_review": False}), \
             mock.patch.object(forward, "create", side_effect=lambda mid, its, **k: {"drafts": its, "skipped": [], "warnings": []}):
            r2 = engine.make_forward_drafts("m1", route)
            self.assertEqual([i["group"] for i in r2["drafts"]], ["江苏", "上海"])   # 扫描自动拆时用上
            self.assertTrue(r2["doubt"])                            # 信息不全就当有疑问，不直接发
        new = autorules.edit(r["id"], keyword=next(x for x in self.cfg["auto_rules"] if x["id"] == r["id"])["kw"] + "表")
        self.assertEqual(next(x for x in self.cfg["auto_rules"] if x["id"] == new["id"])["route"], route)   # 改关键词不丢
        autorules.set_route(new["id"], "江苏", reset=True)
        self.assertNotIn("江苏", next(x for x in self.cfg["auto_rules"] if x["id"] == new["id"])["route"])

    def test_跟AI说一句话改自动化_先列出改法_应用才生效(self):
        from mailbot import autorules, llm
        r = autorules.add("split", "m1")
        st = engine.load_state()
        st["messages"]["m1"]["actions"] = [{"type": "relay", "draft_id": "d1", "state": "draft", "groups": ["江苏"], "to": ["0@test.cn"], "files": []},
                                           {"type": "relay", "draft_id": "d2", "state": "draft", "groups": ["浙江"], "to": ["1@test.cn"], "files": []}]
        engine.save_state(st)
        ans = {"groups": [{"name": "江苏", "cc_add": ["浙江对接"]}, {"name": "浙江", "off": True}, {"name": "火星", "to": ["x@test.cn"]},
                          {"name": "江苏", "to_add": ["不认识"]}], "say": "江苏加抄送，浙江不发"}
        with mock.patch.object(llm, "ask_json", return_value=ans) as ask:
            x = autorules.ai_edit(r["id"], "江苏加抄送浙江对接，浙江这份不发")
        self.assertIn("江苏｜江苏对接", ask.call_args[0][1])                    # 给 AI 看现在每份发给谁
        self.assertEqual(x["changes"], ["江苏：发给 江苏对接，抄送 浙江对接", "浙江：以后不发"])
        self.assertIn("火星", x["unsure"])
        self.assertIn("不认识", x["unsure"])                                    # 认不出的不猜，告诉你
        self.assertNotIn("route", next(a for a in self.cfg["auto_rules"] if a["id"] == r["id"]))   # 还没应用
        autorules.apply(r["id"], x["apply"])
        g = {y["name"]: y for y in autorules.detail(r["id"])["plan"]["groups"]}
        self.assertEqual((g["江苏"]["cc"], g["浙江"]["off"]), (["浙江对接"], True))
        with mock.patch.object(llm, "ask_json", return_value={"keyword": "周报", "say": ""}):
            x = autorules.ai_edit(r["id"], "关键词改成周报")
        new = autorules.apply(r["id"], x["apply"])
        rule = next(a for a in self.cfg["auto_rules"] if a["id"] == new["id"])
        self.assertEqual((rule["kw"], rule["route"]["浙江"]["off"]), ("周报", True))   # 换关键词，改过的收件人跟着走

    def test_规则加AI_关键词没对上时AI认同一个人的同类邮件(self):
        from mailbot import autorules, llm
        r = autorules.add("split", "m1")
        kw = next(a for a in self.cfg["auto_rules"] if a["id"] == r["id"])["kw"]
        base = engine.load_state()["messages"]["m1"]
        msgs = [dict(base, id="n1", subject="本周各区数据汇总", body="附件是本周数据，请分发"),       # 同一个人、主题换了说法
                dict(base, id="n2", subject="周末聚餐通知", body="周六吃饭"),
                dict(base, id="n3", subject="另一个人发的", sender="other@test.cn")]
        with mock.patch.object(llm, "ask_json", return_value={"hits": [{"i": 0, "rule": "R0", "why": "同是周数据"}, {"i": 9, "rule": "R0"}]}) as ask:
            hits = autorules.ai_match(self.cfg, msgs)
        self.assertEqual({k: v[0]["id"] for k, v in hits.items()}, {"n1": r["id"]})
        prompt = ask.call_args[0][1]
        self.assertIn(kw, prompt)
        self.assertNotIn("另一个人发的", prompt)                                 # 不是这个人发的不问 AI
        with mock.patch.object(llm, "ask_json") as ask:                       # 关键词对得上的按规则，不问 AI
            self.assertEqual(autorules.ai_match(self.cfg, [dict(base, id="n4")]), {})
            ask.assert_not_called()
        autorules.set_ai_match(r["id"], False)
        with mock.patch.object(llm, "ask_json") as ask:                       # 关掉了就只按关键词
            self.assertEqual(autorules.ai_match(self.cfg, msgs), {})
            ask.assert_not_called()
        st = engine.load_state()
        st["messages"]["n1"] = dict(msgs[0], ai_rule=r["id"])
        engine.save_state(st)
        self.assertTrue(next(m for m in autorules.history(r["id"]) if m["id"] == "n1")["ai"])   # 详情里能看到 AI 认出的
        eng = _src("mailbot/engine.py")
        self.assertIn("autorules.ai_match(cfg, msgs)", eng)                # 扫描时用上
        self.assertLess(eng.index("autorules.ai_match(cfg, msgs)"), eng.index("for m, res in zip(ordered, results):\n                        if m[\"id\"] in st[\"messages\"]"))   # 在锁外问 AI

    def test_用到大模型的地方都经过ai_conf(self):
        """设置里的大模型存成「多个模型 + 当前用哪个」，直接拿 cfg["ai"] 给 llm 永远是没开 AI。"""
        bad = []
        for fn in sorted(os.listdir(os.path.join(ROOT, "mailbot"))):
            if fn.endswith(".py") and fn != "engine.py":
                for i, line in enumerate(_src(os.path.join("mailbot", fn)).splitlines(), 1):
                    if re.search(r'llm\.\w+\([^)]*get\("ai"\)|^\s*ai\s*=\s*\S*\.get\("ai"\)', line):
                        bad.append(f"{fn}:{i}")
        self.assertEqual(bad, [])

    def test_系统通知都跟着通知开关走(self):
        """弹系统通知只走 notices.push(popup=True)，它会看「设置 → 通知」；别处直接弹就关不掉。"""
        bad = []
        for fn in sorted(os.listdir(os.path.join(ROOT, "mailbot"))):
            if fn.endswith(".py") and fn not in ("notices.py", "osutil.py"):
                src = _src(os.path.join("mailbot", fn))
                for i, line in enumerate(src.splitlines(), 1):
                    if re.search(r'(osutil|mail)\.notify\(', line) and not (fn == "engine.py" and 'cfg.get("notify", True)' in src):
                        bad.append(f"{fn}:{i}")
        self.assertEqual(bad, [])

    def test_要转发的待办标题统一写转发(self):
        from mailbot.analyzer import forward_title
        for t in ("转达：周报", "转达省区：周报", "转发：周报", " 转达: 周报", "周报"):
            self.assertEqual(forward_title(t), "转发：周报", t)
        for fn in ("analyzer.py", "learn.py", "engine.py", "web.py"):
            self.assertNotIn('"转达：" +', _src(os.path.join("mailbot", fn)), fn)

    def test_消息同一件事只记一次_已读_30天前的清掉(self):
        from mailbot import notices
        with mock.patch("mailbot.osutil.notify") as pop:
            self.assertTrue(notices.push("confirm", "拆好了", {"mid": "m1"}, key="fwd:m1", popup=True))
            self.assertIsNone(notices.push("confirm", "拆好了", key="fwd:m1"))
            self.assertEqual(pop.call_count, 1)
        notices.push("system", "有新版本")
        self.assertEqual(notices.unread(), 2)
        notices.read([notices.view()["items"][0]["id"]])
        self.assertEqual(notices.unread(), 1)
        st = engine.load_state()
        st["notices"][0]["time"] = "2000-01-01T00:00:00"
        engine.save_state(st)
        notices.push("remind", "快到期")
        self.assertEqual([n["text"] for n in notices.view()["items"]], ["快到期", "有新版本"])
        self.assertIsNone(notices.push("bad", "x"))


class 历史对话(unittest.TestCase):
    def test_存取删(self):
        from mailbot import chats
        with tempfile.TemporaryDirectory() as d, mock.patch.object(engine, "STATE", os.path.join(d, "state.json")):
            q = lambda t: {"role": "user", "content": t}
            chats.put("aaaaaa1", [q("第一个\n问题")])
            chats.put("bbbbbb2", [q("第二个"), {"role": "assistant", "content": "好"}])
            chats.put("cccccc3", [])                       # 没说过话的不留
            self.assertEqual({x["title"] for x in chats.view()}, {"第一个 问题", "第二个"})
            self.assertEqual(len(chats.get("bbbbbb2")["msgs"]), 2)
            if os.name != "nt":
                self.assertEqual(os.stat(os.path.join(d, "chats.json")).st_mode & 0o777, 0o600)
            chats.remove("aaaaaa1")
            self.assertEqual([x["id"] for x in chats.view()], ["bbbbbb2"])
            self.assertRaises(ValueError, chats.get, "aaaaaa1")
            self.assertRaises(ValueError, chats.put, "../x", [q("坏编号")])
            chats.clear()
            self.assertEqual(chats.view(), [])
        self.assertIn("chats.json", engine.SWAP)           # 换邮箱时不能看到上一个账号的对话


class 不许各写一套(unittest.TestCase):
    """同一件事只有一套写法。有人绕开公共模块另写一遍，这里就会报出来。"""

    def src(self):
        for p in sorted(glob.glob(os.path.join(ROOT, "mailbot", "*.py"))):
            with open(p, encoding="utf-8") as f:
                yield os.path.basename(p), f.read()

    def test_没有用到却没引入的名字(self):
        """少写一句 import，平时看不出来，走到那一行才报错。"""
        import builtins
        import importlib
        import types

        def walk(c):
            yield c
            for x in c.co_consts:
                if isinstance(x, types.CodeType):
                    yield from walk(x)
        import dis
        for n, s in self.src():
            if n == "mapiread.py" or n == "__init__.py":
                continue
            m = importlib.import_module("mailbot." + n[:-3])
            for c in walk(compile(s, n, "exec")):
                for i in dis.get_instructions(c):
                    if i.opname == "LOAD_GLOBAL" and not hasattr(m, i.argval) and not hasattr(builtins, i.argval):
                        self.fail(f"{n} 第 {c.co_firstlineno} 行起的 {c.co_name} 用了没引入的 {i.argval}")

    def test_打开看板不载入Excel组件(self):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import mailbot.web; print('openpyxl' in sys.modules)", ROOT],
                           capture_output=True, text=True, env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(r.stdout.strip(), "False", r.stderr[-500:])

    def test_设置和数据文件只走公共的读写(self):
        """Windows 上一边读一边存会互相挡住：读、看时间、保存都要走 osutil 里排队的那一套。"""
        for n, s in self.src():
            self.assertNotRegex(s, r"(?:open|os\.stat|getmtime|os\.replace)\((?:engine\.)?(?:CONFIG|STATE)\b", n)

    def test_要JSON只走ask_json(self):
        for n, s in self.src():
            if n not in ("llm.py", "web.py"):              # web.py 有一处要从被截断的回答里捞出已写完的部分
                self.assertNotIn("parse_json(", s, f"{n}：请改用 llm.ask_json，格式写坏时会自动重试")

    def test_多行表头只在tables里认(self):
        for n, s in self.src():
            if n != "tables.py":
                self.assertNotRegex(s, r"def (_table_text|_file_preview|table_digest|piece_text|flat_heads)\(", f"{n}：读表给 AI 请用 tables.py")

    def test_拆分的两个入口都用同一套规则(self):
        for n, s in self.src():
            if n in ("newmail.py", "forward.py"):
                for w in ("splitrules.PICK_RULE", "splitrules.parse_pick", "splitrules.about_who", "splitrules.write_checked", "tables.piece_text"):
                    self.assertIn(w, s, f"{n} 没有用 {w}")
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            self.assertGreaterEqual(f.read().count("pickApply("), 3)

    def test_对话输入框共用一套变高(self):
        with open(os.path.join(ROOT, "mailbot", "static", "app.js"), encoding="utf-8") as f:
            js = f.read()
        for t in re.findall(r'<textarea id="\w+_ask"[^>]*', js):
            if 'class="fin' not in t:
                self.assertNotRegex(t, r"style=|style\.height", "输入框高度统一由 dinFit 管")
        self.assertEqual(js.count("function dinFit("), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
