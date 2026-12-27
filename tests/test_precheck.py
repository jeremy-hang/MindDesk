"""发出前查一遍：该提醒的要提醒，正常的信一句都不多说；从写信、存草稿、确认到自动发送都管用。"""
import sandbox                                              # 必须在最前面：用临时文件夹，不碰正式数据
import datetime as dt
import os
import unittest
from unittest import mock

import realbox
from mailbot import autorules, compose, defaults, engine, mail, newmail, precheck, whois

NOW = dt.datetime(2026, 12, 27, 10)
BOOK = [("zhangsan@corp.test", "张三"), ("liwei@corp.test", "San Li(李伟)"), ("wangjg@corp.test", "王建国"), ("ouyang@corp.test", "欧阳娜娜"), ("kay@client.test", "Kay Chen")]
ZS = ("zhangsan@corp.test",)


class 规则(unittest.TestCase):
    def setUp(self):
        self.pool = whois.Pool({"account": "me@corp.test", "boxes": [], "directory": []})
        for e, n in BOOK:
            self.pool.add(e, n, "book")
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})

    def look(self, text, to=ZS, cc=(), files=()):
        return precheck.look(text, to, cc, lambda: list(files), lambda: self.pool, NOW)

    def kinds(self, *a, **k):
        return [x["kind"] for x in self.look(*a, **k)]

    def all(self, want, texts, **k):
        for t in texts:
            with self.subTest(t):
                self.assertEqual(self.kinds(t, **k), want)

    def test_说了有附件却没带(self):
        has = ["报价见附件", "附件是本周报表，请查收。", "请查收附件", "已附上合同", "现将附件发给你", "材料随信附上", "附件：报价单.xlsx", "Please find attached the report.", "The file is attached."]
        self.all(["attach"], ["张三，你好：\n" + t for t in has])
        self.all([], ["张三，你好：\n" + t for t in has], files=["a.xlsx"])

    def test_说的是别人的附件_不提醒(self):
        self.all([], ["张三：\n" + t for t in ("你发的附件我看了", "附件收到，谢谢", "附件打不开，麻烦重发", "请把附件发我一份", "请以附件形式发我", "上次的附件里有三处要改",
                                            "这封没有附件", "是不是忘了带附件？", "报价如下", "Please resend your attachment")])

    def test_没提附件就不去问邮箱(self):
        def boom():
            raise AssertionError("没提到附件，不该去问邮箱")
        with mock.patch.object(engine, "log", self.fail):
            self.assertEqual(precheck.look("张三：\n收到，谢谢", ZS, (), boom, lambda: self.pool, NOW), [])

    def test_称呼和收件人对不上(self):
        self.all(["hello"], [t + "\n请看一下" for t in ("李总好，", "王建国，你好：", "建国总好：", "李伟：", "欧阳老师：", "赵六，您好：", "尊敬的王总：", "Hi 李伟，", "哈喽李伟，", "张珊，你好：")])
        self.assertIn("张三", self.look("李总好，\n请看")[0]["say"])

    def test_称呼没错或者不是称呼_不提醒(self):
        self.all([], [t + "\n请看一下" for t in ("张三，你好：", "张总好，", "小张，", "三哥好，", "尊敬的张三先生：", "各位好：", "各位领导：", "您好：", "早上好，", "报价如下：", "好的，", "收到，谢谢",
                                              "Hi all,", "周末好，", "辛苦了，", "单价：", "谢谢，", "时间：", "任务：", "应该，", "水电费：", "路上，", "方案已改好，请看")])
        self.assertEqual(self.kinds("王建国，你好：\n请看", cc=("wangjg@corp.test",)), [])         # 写给抄送里的人也行
        self.assertEqual(self.kinds("赵总：\n看", to=("kay@client.test",)), [])                     # 只知道英文名，比不出来就不说
        self.assertEqual(self.kinds("李伟：\n看", to=("liwei02@corp.test",)), ["address"][:0])       # 同一个人的另一个邮箱

    def test_日期和星期对不上(self):
        self.all(["week"], ["张三：\n" + t for t in ("12月30日（周五）前", "周五（12月30日）开会", "本周五12月30日", "2027年1月1日星期四", "12月30号，周四", "2月30日周二开会")])
        self.assertIn("12月30日是周三", self.look("张三：\n12月30日（周五）")[0]["say"])
        self.all([], ["张三：\n" + t for t in ("12月30日（周三）", "周三（12月30日）", "12月29日周二、12月30日周三", "周一至周五（12月28日-1月1日）", "2027年1月1日星期五", "12月21日—25日周五", "周五之前，12月30日我出差")])

    def test_期限已经过了(self):
        self.all(["past"], ["张三：\n" + t for t in ("请在12月20日前反馈", "麻烦12月26日前给我")])
        self.all([], ["张三：\n" + t for t in ("请在12月30日前反馈", "请在12月27日前反馈", "12月20日前的数据请核对", "请核对12月20日以前的数据", "请于1月5日前反馈")])

    def test_陌生地址和像是打错的地址(self):
        with mock.patch.object(precheck, "_wrote", lambda es: (set(), 50)):
            self.assertIn("只差一点", self.look("你好", to=("kay@cleint.test",))[0]["say"])
            self.assertIn("没有和这个地址来往过", self.look("你好", to=("new@other.test",))[0]["say"])
            self.assertEqual(self.look("你好", to=("kay@client.test", "newbie@corp.test")), [])         # 来往过的、同公司的不说
        with mock.patch.object(precheck, "_wrote", lambda es: (set(), 3)):
            self.assertEqual(self.look("你好", to=("new@other.test",)), [])                           # 刚开始用，谁都是第一次
        with mock.patch.object(precheck, "_wrote", lambda es: ({"new@other.test"}, 50)):
            self.assertEqual(self.look("你好", to=("new@other.test",)), [])

    def test_一项出错_别的照查(self):
        def bad(x):
            raise RuntimeError("坏了")
        with mock.patch.dict(precheck.RULES, {"attach": bad}), mock.patch.object(engine, "log") as log:
            self.assertEqual(self.kinds("张三：\n12月30日（周五）开会"), ["week"])
        self.assertIn("坏了", log.call_args[0][0])


class 走完整流程(unittest.TestCase):
    def setUp(self):
        engine.save_config(defaults.fill_defaults({
            "account": realbox.ME, "my_name": "林一", "setup_done": True, "signature_name": "标准", "sent_folder_id": 1, "calendar_id": 1,
            "directory": [{"name": "苏晴", "email": "su@test.cn", "groups": []}, {"name": "王建国", "email": "wang@test.cn", "groups": []}],
            "allow_send_after_confirm": True, "allow_auto_send": True}))
        engine.save_state({"messages": {}, "todos": {}, "draft_index": {}, "notices": []})
        compose._OUT.clear()
        engine._SENT.clear()
        self.box = realbox.install(self)
        self.box.arrive("在吗", "林一好，周五一起吃饭。", sender=("z@test.cn", "郑七"), when=dt.datetime.now() - dt.timedelta(hours=3))
        engine.scan()

    def draft(self, body, files=()):
        return newmail.save({"mode": "one", "to": ["su@test.cn"], "cc": [], "subject": "报价", "body": body, "files": list(files)})[0]["draft_id"]

    def test_存草稿时说一次_确认框里再说一次_还能照样发(self):
        did = self.draft("王总好：\n\n报价见附件。")
        self.assertEqual([x["draft_id"] for x in compose.check_drafts([did])], [did])
        p = compose.send_prepare_batch([did])[0]
        self.assertEqual(len(p["warn"]), 2, p)
        self.assertTrue(compose.send_confirm_batch([{"draft_id": did, "token": p["token"]}])[0]["ok"])           # 只提醒，不拦
        self.assertEqual(len(self.box.sent), 1)

    def test_带了附件_称呼也对_一句不多说(self):
        import base64
        f = newmail.upload("报价.txt", base64.b64encode("一百元".encode()).decode())
        did = self.draft("苏晴好：\n\n报价见附件。", [f["id"]])
        self.assertEqual(compose.check_drafts([did]), [])
        self.assertNotIn("warn", compose.send_prepare(did))

    def test_引用的原邮件里提到附件_不算你说的(self):
        i = self.box.arrive("报价", "林一好：\n报价见附件，请在1月1日（周八）前回。", sender=("su@test.cn", "苏晴"))
        engine.scan()
        did = compose.save(i, {"action": "reply", "to": ["su@test.cn"], "cc": [], "subject": "回复: 报价", "body": "苏晴好：\n\n收到。"})["draft_id"]
        p = compose.send_prepare(did)
        self.assertNotIn("warn", p)
        self.assertIn("收到", p["say"])
        self.assertNotIn("发件人", p["say"])                 # 确认框里只看自己写的，不带引用的原邮件
        self.assertNotIn("报价见附件", p["say"])

    def test_演示邮箱的草稿正文_尖括号照原样(self):
        from mailbot import demobox
        self.assertEqual(demobox._flat("<p>A &lt;a@b.cn&gt; &amp; C</p>").strip(), "A <a@b.cn> & C")

    def test_一次发好几封_来往的人只翻一遍(self):
        ids = [self.draft("王总好：\n\n第%d封" % n) for n in range(4)]
        with mock.patch.object(whois, "_local", wraps=whois._local) as m:
            self.assertEqual([len(p["warn"]) for p in compose.send_prepare_batch(ids)], [1] * 4)
        self.assertEqual(m.call_count, 1)

    def test_读附件失败_不耽误发(self):
        did = self.draft("苏晴好：\n\n报价见附件。")
        with mock.patch.object(mail, "draft_files", side_effect=RuntimeError("邮箱没反应"), create=True):
            p = compose.send_prepare(did)
        self.assertTrue(p["token"])
        self.assertNotIn("warn", p)


if __name__ == "__main__":
    unittest.main()
