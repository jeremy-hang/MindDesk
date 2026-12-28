"""自动化要一眼看懂：邮件写什么直接选（只放原文 / 先说几句再放原文 / 带上整封），收件人抄送能拖着换先后。

真出过的事：默认写法其实就会放原文，可是写成「{原文}」，用的人看不出来；跟 AI 说「直接放原文」它也听不懂。
另外只换了收件人的先后顺序，被当成没改，不保存。
"""
import sandbox  # noqa: F401  一定放第一行，见 sandbox.py
import json
import shutil
import subprocess
import unittest
from unittest import mock

import realbox
import test_passed as P

from mailbot import autorules, engine, llm


class 直接放原文(unittest.TestCase):
    def test_听得懂_也不乱听(self):
        for t in ("直接放原文", "邮件内容直接放原文就行", "转给四个组长，原文直接转过去", "原封不动转发给他们", "用原文就好"):
            self.assertEqual(autorules.said_write(t), "{原文}", t)
        for t in ("", "不要放原文", "别直接放原文", "放原文，前面加一句请查收", "原文里的表格转给他", "讲报价的转给魏一", "原文没写截止时间的先别发", "正文只写一句请查收"):
            self.assertIsNone(autorules.said_write(t), t)

    def draft(self, said, **case):
        cfg = engine.load_config()
        cfg.update(groups=[], directory=[{"name": "魏一", "email": "wei@test.cn"}], ai={**(cfg.get("ai") or {}), "enabled": True})
        engine.save_config(cfg)
        ans = {"by": "cases", "cases": [{"name": "通报", "when": "讲进展的", "do": "forward", "to": ["魏一"], **case}], "with_original": True, "say": "转给魏一"}
        with mock.patch.object(llm, "ready", lambda c: True), mock.patch.object(llm, "ask_json", lambda *a, **k: json.loads(json.dumps(ans))):
            return autorules.ai_draft(said)

    def test_新建时说一句就设好_不再每封都让AI改正文(self):
        r = self.draft("进展通报都转给魏一，直接放原文", ask="直接放原文；金额超过 10 万的先别写")
        self.assertEqual((r["tpl"], r["quote"], r["only"][0]["ask"]), ("{原文}", False, "金额超过 10 万的先别写"))
        r = self.draft("进展通报都转给魏一，带上原邮件")
        self.assertEqual((r["tpl"], r["quote"]), (None, True))


class 真发一封(unittest.TestCase):
    """仿真邮箱从收信走到发出，只看最后那封信。"""
    def setUp(self):
        self.p = P.转出去()
        self.p.setUp()
        self.addCleanup(self.p.doCleanups)
        self.addCleanup(self.p.tearDown)

    def test_只放原文_没有多余的话_原文表格附件都在(self):
        for kw in ({"do": "each"}, {"do": "each", "passed": True}):
            with self.subTest(**kw):
                ms, _ = self.p.by_group(tpl="{原文}", **kw)
                self.assertEqual([m["to"] for m in ms], [["wei@test.cn"]])
                t = realbox.seen(ms[0]["html"])
                self.assertIn("甲区申请新增以下客户", t)
                self.assertIn("样例二号", t)
                self.assertTrue(ms[0]["files"])
                for bad in ("{", "你好", "请查看"):
                    self.assertNotIn(bad, t)

    def test_拖过的先后顺序_存得住_发出去也是这个顺序(self):
        cfg = engine.load_config()
        cfg.update(auto_rules=[], learned_rules=[], allow_auto_send=True, directory=[{"name": n, "email": e} for n, e in (("魏一", "wei@test.cn"), ("钱二", "qian@test.cn"), ("孙三", "sun@test.cn"), ("周四", "zhou@test.cn"))])
        engine.save_config(cfg)
        rid = autorules.add("forward_to", sender="su@test.cn", keyword="名单公示", to=["wei@test.cn", "qian@test.cn"], cc=["sun@test.cn", "zhou@test.cn"])["id"]
        autorules.set_send(rid, True, autorules._now_to(autorules._rule(rid)))
        to, cc = ["qian@test.cn", "wei@test.cn"], ["zhou@test.cn", "sun@test.cn"]
        r = autorules.set_route(rid, "整封", to, cc, keep={"to": to, "cc": cc})
        self.assertEqual((r["send"], r["send_off"]), (True, False))                       # 只换了先后，自动发送不用重开
        n = len(self.p.box.sent)
        self.p.get("名单公示", "<html><body><p>请核对</p></body></html>")
        engine.scan()
        self.assertEqual([(m["to"], m["cc"]) for m in self.p.box.sent[n:]], [(to, cc)])


class 页面(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "没有安装 node")
    def test_选哪种写法_拖动换顺序(self):
        with open("mailbot/static/app.js", encoding="utf-8") as f:
            js = f.read()
        line = lambda h: next(x for x in js.split("\n") if x.startswith(h))
        code = "\n".join(line(h) for h in ("const TPL_ORIG=", "const tplHas=", "const tplWay=", "const tplHead=", "const tplJoin=", "const ruEq=", "const rcpKin="))
        a = js.index("function rcpMove(")
        code += "\n" + js[a:js.index("document.addEventListener('pointerdown'", a)] + r"""
const assert=require('assert');
const O='{原文}',D='{称呼}，你好：\n下面这件事请查看：\n'+O;
assert.deepEqual([tplWay('relay',''),tplWay('relay',O),tplWay('relay','好\n'+O),tplWay('relay','好\n{表格}'),tplWay('relay','好'),tplWay('quote',''),tplWay('split','')],['say','only','say','say','none','quote','split']);
assert.equal(tplHead('say',D),'{称呼}，你好：\n下面这件事请查看：');assert.equal(tplJoin('say',tplHead('say',D)),D);      // 拆开给人看再拼回去，一个字不差
for(const t of ['请看\n{原文}\n谢谢','请看\n{表格}','{原文}\n{表格}'])assert.equal(tplJoin('say',tplHead('say',t)),t);
assert.equal(tplJoin('say','请查收'),'请查收\n'+O);assert.equal(tplJoin('say',''),O);assert.equal(tplJoin('none','请查收'),'请查收');
const RCP={},document={querySelectorAll:()=>[]},drawRcp=()=>{};let n=0,S={};
const box=(k,l)=>{S[k]=l;RCP[k]={get:()=>S[k],set:v=>{S[k]=v},changed:hit}};const hit=()=>{n++};
box('rt_to',['a','b','c']);box('rt_cc',['d','e']);
assert(rcpMove('rt_to','rt_to','c','a'));assert.deepEqual(S.rt_to,['c','a','b']);assert.equal(n,1);
assert(rcpMove('rt_to','rt_to','c',null));assert.deepEqual(S.rt_to,['a','b','c']);
n=0;assert(!rcpMove('rt_to','rt_to','a','b'));assert(!rcpMove('rt_to','rt_to','a','a'));assert.equal(n,0);      // 没挪动就不存
assert(rcpMove('rt_cc','rt_to','e','b'));assert.deepEqual([S.rt_to,S.rt_cc],[['a','e','b','c'],['d']]);assert.equal(n,1);      // 两栏一起改，只存一次
S.rt_cc=['d','a'];assert(rcpMove('rt_cc','rt_to','a',null));assert.deepEqual([S.rt_to,S.rt_cc],[['e','b','c','a'],['d']]);      // 两边都有的，只留一个
assert.deepEqual(['cp_to','cp_cc','rn_0_to','rn_1_cc','rn_0_from','nmp2','nmc2','rn_s','who1'].map(rcpKin),['cp_','cp_','rn_0_','rn_1_','','nm2','nm2','','']);
assert(!ruEq(['a','b'],['b','a']));assert(ruEq(['A'],['a']));console.log('ok')"""
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.stdout.strip(), "ok", r.stderr[-900:])


if __name__ == "__main__":
    unittest.main()
