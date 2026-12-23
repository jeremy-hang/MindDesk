"""按姓名找人：表格里写着、通讯录里没有的人，去哪儿找他的邮箱；你确认后存进通讯录，下次自动认出来。

先看本机已有的（通讯录、来往邮件、以前邮件里带出来的收件人），马上有结果；
还找不到的再问邮箱（公司通讯录、Outlook 联系人、提到过他的那几封邮件的收件人栏），有时间上限。
只有「姓名一字不差、只有一个人、而且是同公司的或你给他发过信」才算有把握（sure），其他的都列出来让你选：
发件人的显示名可以随便写，不能因为叫这个名字就把别人的数据发过去。
"""
import re
import threading
import time

from . import accounts, contacts, engine, mail, reason

MAX_NAMES, MAX_FOUND = 60, 5
_PUBLIC = {"qq.com", "foxmail.com", "163.com", "126.com", "yeah.net", "sina.com", "sina.cn", "sohu.com", "139.com", "189.cn", "aliyun.com", "gmail.com", "outlook.com",
           "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com", "yahoo.com", "proton.me"}      # 谁都能注册，同一个后缀不等于同一家公司
_book = {"at": 0.0, "list": [], "job": None, "err": ""}          # Outlook 联系人读一次要几秒，记半小时
_book_lock = threading.Lock()

SURNAMES = set("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公肖佟仝佘覃丘岳帅亢况郇琴商牟佴墨哈谯笪年爱阳言福闫涂付代兰仉麦候苑揭操原鹿"
               ) | {"欧阳", "上官", "司马", "诸葛", "东方", "皇甫", "尉迟", "公孙", "令狐", "慕容", "司徒", "夏侯", "端木", "南宫", "长孙", "宇文", "轩辕"}
_NOT = re.compile(r"(部|组|区|省|市|县|司|处|室|店|厂|队|中心|集团|办|业务|项目|事业|渠道|客户|产品)$|(小计|合计|总计|汇总|其他|其它|待定|未定|未知|空缺|离职|公共|全部|所有)|^(暂无|没有|无)$|^[东西南北中华]{2}$|^(海外|国内|国际|总部)")
_MAYBE = re.compile(r"(科|院|校)$")                    # 「王科」是人，「计划科」不是：看这一列是不是姓名
_NAMED = re.compile(r"姓名|名字|人员|员工|name", re.I)
_HINT = re.compile(r"姓名|名字|负责人|对接人|联系人|经理|销售|人员|员工|业务员|代表|主管|经办|跟进人|责任人|填报人|owner|name|person", re.I)
_TITLE = re.compile(r"(总监|老师|经理|主任|部长|主管|工程师|总|工|姐|哥)$")
_SEP = re.compile(r"\s*[、，,;；/／&＆|\n]\s*")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_INLINE = re.compile(r"""([^\n<>;；,，:：]{2,40}?)["'”\s]*<(?:mailto:)?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)>""")
_BOX = re.compile(r"[（(\[【［].*?[）)\]】］]")


def clean(t):
    return re.sub(r"[\s·•.．\"'“”‘’]+", "", str(t or "")).lower()


def core(v):
    """「张三（西安）」「张三 1001」「@张 三」→ 张三。"""
    v = _BOX.sub("", str(v or "")).strip().lstrip("@＠").strip()
    v = re.sub(r"(?<=[一-龥A-Za-z])[\s\-_#]*\d{2,}$|^\d{2,}[\s\-_]+", "", v).strip()
    return re.sub(r"\s+", "", v) if re.fullmatch(r"[一-龥\s·]+", v) else re.sub(r"\s+", " ", v)


def is_person(v, by=""):
    """这个值像不像人名（不像的多半是部门、地区，存进通讯录时建成分组）。by：表里这一列叫什么。"""
    from .splitter import norm_prov
    c = core(v)
    if not c or _NOT.search(c) or norm_prov(c) or _MAYBE.search(c) and not _NAMED.search(by or ""):
        return False
    hint = bool(_HINT.search(by or ""))
    if re.fullmatch(r"[一-龥]{2,4}", c):
        return hint or c[0] in SURNAMES or c[:2] in SURNAMES
    if re.fullmatch(r"[一-龥]{1,10}·[一-龥·]{1,12}", c):
        return True
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z.'’-]+(,? [A-Za-z][A-Za-z.'’-]*){0,3}", c)) and (hint or not c.isupper() or " " in c)


def parts(v, by=""):
    """一格里写着几个人：「张三、李四」→ 两个。拆开以后每个都得像人名，不然当成一个整体。"""
    ps = [p for p in _SEP.split(_BOX.sub("", str(v or ""))) if p.strip()]
    ps = list(dict.fromkeys(core(p) for p in ps if len(core(p)) >= 2))
    return ps if 1 < len(ps) <= 8 and all(is_person(p, by) for p in ps) else [core(v) if is_person(v, by) else str(v or "").strip()]


def _forms(display, email=""):
    """一个显示名里可能的写法：「San Zhang(张三)」「张三-华东」「市场部 张三」「Zhang, San」。"""
    d = str(display or "").strip()
    out = {clean(d), clean(contacts.parse_name(d, "")), clean(_BOX.sub("", d))}
    bits = re.findall(r"[（(\[【［](.*?)[）)\]】］]", d) + re.split(r"[\s\-—–_/|]+", _BOX.sub(" ", d))
    out |= {b for b in (clean(x) for x in bits) if re.fullmatch(r"[一-龥]{2,4}", b)}
    w = re.findall(r"[A-Za-z]+", _BOX.sub("", d))
    if len(w) > 1 and not re.search(r"[一-龥]", _BOX.sub("", d)):
        out.add("~" + "".join(sorted(x.lower() for x in w)))
    return out - {""}


def _want(n):
    w = re.findall(r"[A-Za-z]+", n)
    return {clean(n)} | ({"~" + "".join(sorted(x.lower() for x in w))} if len(w) > 1 and not re.search(r"[一-龥]", n) else set())


class Pool:
    """见过的人：邮箱 → {写法, 姓名, 几封, 最近一次, 从哪儿知道的}。"""

    def __init__(self, cfg):
        self.cfg, self.me, self.by = cfg, accounts.mine(cfg), {}
        self.home = {e.split("@")[-1] for e in self.me if "@" in e} - _PUBLIC
        self.sent = set()                                      # 你给他发过信的

    def add(self, email, display, src, n=0, last="", title=""):
        e = str(email or "").strip().lower()
        if not _EMAIL.fullmatch(e) or e in self.me or contacts.is_system_sender(e, self.cfg):
            return
        x = self.by.setdefault(e, {"email": e, "name": "", "forms": set(), "count": 0, "last": "", "src": src, "title": ""})
        fs = _forms(display, e)
        x["forms"] |= fs
        name = contacts.parse_name(display, "") if display and "@" not in display else ""
        if name and (not x["name"] or src == "book"):
            x["name"] = name
        x["count"], x["last"], x["title"] = max(x["count"], n), max(x["last"], last or ""), x["title"] or title or ""
        if src == "book":
            x["src"] = src

    def outside(self, e):
        return bool(self.home) and e.split("@")[-1] not in self.home

    def find(self, n, person=True):
        """一个名字可能是谁：(候选, 有把握的那个)。"""
        want, c = _want(n), clean(n)
        same = [x for x in self.by.values() if (want & x["forms"] if person else c == clean(x["name"]))]
        near = []
        if not same and len(c) >= 2:
            t = _TITLE.sub("", c)
            near = [x for x in self.by.values() if any(c in f for f in x["forms"] if not f.startswith("~"))
                    or t and t != c and any(f.startswith(t) and 2 <= len(f) <= 4 for f in x["forms"])]
        rank = lambda x: (x["src"] != "book", -x["count"], x["name"])
        out = [{"name": x["name"] or n, "email": x["email"], "title": x["title"], "count": x["count"], "last": x["last"][:10], "src": x["src"], "exact": bool(same),
                "outside": self.outside(x["email"])} for x in sorted(same or near, key=rank)[:MAX_FOUND]]
        ok = len(same) == 1 and person and (same[0]["src"] in ("book", "company") or same[0]["email"] in self.sent or same[0]["email"].split("@")[-1] in self.home)
        return out, out[0]["email"] if ok else ""


def _local(cfg):
    """本机已有的：通讯录、看板和资料库里的来往邮件、正文里带出来的「姓名 <邮箱>」。"""
    p = Pool(cfg)
    for x in cfg.get("directory") or []:
        for n in [x.get("name")] + list(x.get("aliases") or []):
            p.add(x.get("email"), n, "book", title=x.get("title"))
    cnt = {}
    st = engine.load_state()
    for m in st.get("messages", {}).values():
        k = ((m.get("sender") or "").lower(), m.get("sender_name") or "")
        a = cnt.setdefault(k, [0, ""])
        a[0], a[1] = a[0] + 1, max(a[1], m.get("time") or "")
    for (e, d), (n, t) in cnt.items():
        p.add(e, d, "mail", n, t)
    for m in (st.get("new_mails") or {}).values():
        p.sent |= {str(e).lower() for e in m.get("to") or [] if m.get("sent")}
    try:
        from . import library
        with library.opened() as c:
            for r in c.execute("SELECT sender, sender_name, COUNT(*), MAX(time) FROM cards WHERE category != 'sent' GROUP BY sender, sender_name"):
                p.add(r[0], r[1], "mail", r[2], r[3])
            for r in c.execute("SELECT body, time FROM cards WHERE body LIKE '%<%@%>%' ORDER BY time DESC LIMIT 3000"):
                for d, e in _INLINE.findall(r[0] or ""):
                    p.add(e, d, "seen", 0, r[1])
    except Exception as e:
        engine.log(f"在资料库里找人失败：{reason.why(e)}")
    return p


def _outlook_book(wait):
    """Outlook 里的联系人。人多的要读很久：放到后台读，最多等 wait 秒，读完了下次直接用。"""
    def run():
        try:
            _book["list"], _book["err"] = mail.list_contacts(), ""
            _book["at"] = time.time()
        except Exception as e:
            _book["err"] = reason.why(e)
    with _book_lock:
        if time.time() - _book["at"] <= 1800:
            return _book["list"]
        t = _book["job"]
        if not t or not t.is_alive():
            t = _book["job"] = threading.Thread(target=run, daemon=True, name="outlook-book")
            t.start()
    t.join(max(wait, 0.1))
    if t.is_alive():
        raise ValueError("联系人比较多，还在读，过一会儿再找一次")
    if _book["err"]:
        raise ValueError(_book["err"])
    return _book["list"]


def _mails_about(n):
    """收件人栏里可能有他的邮件：先是你发给他的，再是提到他的，新的在前。"""
    from . import library
    like = f"%{n}%"
    with library.opened() as c:
        return [(r[0], r[1]) for r in c.execute(
            "SELECT id, category = 'sent' FROM cards WHERE recipients LIKE ? OR body LIKE ? OR subject LIKE ? ORDER BY (recipients LIKE ?) DESC, time DESC LIMIT 3", (like, like, like, like))]


def _ask_mailbox(p, names, limit):
    """还找不到的，去邮箱里问。返回没问完的名字和没问成的原因。"""
    end, why, seen = time.monotonic() + limit, [], set()
    left = lambda: [n for n in names if not any(x["exact"] for x in p.find(n)[0])]

    def tell(what, e):
        t = f"{what}没查成：{reason.why(e)}"
        if t not in why:
            why.append(t)
            engine.log(t)
    try:
        for x in _outlook_book(limit / 2):
            p.add(x.get("email"), x.get("name"), "outlook", title=x.get("title") or x.get("department"))
    except Exception as e:
        tell("Outlook 联系人", e)
    bad = 0
    for n in left():
        if time.monotonic() > end:
            break
        try:
            for x in mail.find_person(n):                       # 公司通讯录（Windows 的 Outlook 查得到）
                p.add(x["email"], x["name"], "company", title=x.get("title") or x.get("department"))
        except Exception as e:
            tell("公司地址簿", e)
            break
    for n in left():
        if time.monotonic() > end:
            return left(), why
        for mid, mine in _mails_about(n):
            if time.monotonic() > end or bad >= 3:
                return left(), why
            if mid in seen:
                continue
            seen.add(mid)
            try:
                to, cc = mail.header_people(mid)
            except Exception as e:                               # 这一封可能删了、挪了：换下一封，连着几封都不行就不问了
                bad += 1
                if bad >= 3:
                    tell("以前邮件的收件人", e)
                continue
            for d, e in to + cc:
                p.add(e, d, "seen")
                if mine:
                    p.sent.add(str(e).lower())
            if any(x["exact"] for x in p.find(n)[0]):
                break
    return [], why


def match(names, deep=False, limit=12, extra=()):
    """names：[{value, by}] 或名字；extra：正在看的邮件里带出来的 [(姓名, 邮箱)]。返回 {rows, left, why}：每个名字可能是谁；left 是本机没找到、可以再去邮箱里问的。"""
    cfg = engine.load_config()
    ask, groups = [], {g["name"] for g in cfg.get("groups") or []}
    for x in (names or [])[:MAX_NAMES]:
        x = x if isinstance(x, dict) else {"value": x}
        v = str(x.get("value") or "").strip()[:60]
        if v and v not in [a[0] for a in ask]:
            ask.append((v, str(x.get("by") or "")[:40]))
    # 列名没说是人时看整列：大半都不像人名，那几个像的（「黄金」「白菜」）也不算
    like = lambda v, by: all(is_person(n, by) for n in parts(v, by))
    odd = {by for _, by in ask if not _HINT.search(by) and 2 * sum(like(v, b) for v, b in ask if b == by) < sum(b == by for _, b in ask)}
    human = lambda v, by: v not in groups and by not in odd and like(v, by)
    p = _local(cfg)
    for d, e in extra:
        p.add(e, d, "seen")
    want = list(dict.fromkeys(n for v, by in ask if human(v, by) for n in parts(v, by)))
    why, more = [], []
    if deep and want:
        more, why = _ask_mailbox(p, [n for n in want if not any(x["exact"] for x in p.find(n)[0])], limit)
    mine = clean(cfg.get("my_name") or "")
    rows = []
    for v, by in ask:
        person, ps = human(v, by), []
        for n in parts(v, by) if person else [v]:
            found, sure = p.find(n, person)
            ps.append({"name": n, "found": found, "sure": sure})
        rows.append({"value": v, "person": person, "group": v in groups, "parts": ps,
                     "me": bool(person and mine and len(ps) == 1 and clean(ps[0]["name"]) == mine)})
    left = [n for n in want if not any(x["exact"] for x in p.find(n)[0])]
    return {"rows": rows, "left": left, "more": bool(more), "why": why}


def keep(items):
    """你确认过的收件人存进通讯录：人名存成联系人，部门、地区这类存成分组和它的对接人。返回 {saved, skipped}。
    同一个邮箱不会存两遍：表里的写法和通讯录里的名字不一样时，记成这个人的「也叫」。"""
    saved, skipped = [], []
    with engine._lock:
        cfg = engine.load_config()
        me, book = accounts.mine(cfg), cfg.setdefault("directory", [])
        groups = {g["name"]: g for g in cfg.setdefault("groups", [])}
        for x in (items or [])[:200]:
            v, e = str(x.get("value") or "").strip(), str(x.get("email") or "").strip().lower()
            n = (core(v) or v) if x.get("person") else v
            real = str(x.get("name") or "").strip()
            skip = lambda why: skipped.append({"value": v, "why": why})
            if not v or not _EMAIL.fullmatch(e):
                skip("邮箱地址不完整")
                continue
            if e in me:
                skip("这是你自己的邮箱")
                continue
            had = next((c for c in book if (c.get("email") or "").lower() == e), None)
            if not x.get("person"):                               # 部门、地区：建成分组，他是对接人
                name = v
                if len(name) > 20:
                    skip("名称太长，当不了分组")
                    continue
                role = contacts.relay_role(had) if had else ""
                if had and name not in (had.get("groups") or []) and (role == "cc" or not role and had.get("groups")):
                    skip(f"{had['name']} 在联系人里设的是{'抄送' if role == 'cc' else '不参与分发'}，没有改动")
                    continue
                if name not in groups:
                    groups[name] = {"name": name, "aliases": []}
                    cfg["groups"].append(groups[name])
                if not had:
                    had = {"name": real or e.split("@")[0], "email": e, "groups": []}
                    book.append(had)
                had["groups"] = list(dict.fromkeys((had.get("groups") or []) + [name]))
                had["relay"] = "to"
                saved.append({"value": v, "name": had["name"], "email": e, "as": "group"})
                continue
            if had:
                if not had.get("name"):
                    had["name"] = n
                if clean(had["name"]) != clean(n) and clean(n) not in [clean(a) for a in had.get("aliases") or []]:
                    if any(c is not had and clean(n) in [clean(c.get("name"))] + [clean(a) for a in c.get("aliases") or []] for c in book):
                        skip(f"联系人里已经有别的「{n}」，再记会分不清")
                        continue
                    had["aliases"] = (had.get("aliases") or []) + [n]
                    saved.append({"value": v, "name": had["name"], "email": e, "as": "alias"})
                continue
            twin = next((c for c in book if clean(c.get("name")) == clean(n)), None)
            if twin and twin.get("email"):
                skip(f"联系人里已经有一个「{n}」，存进去以后会分不清是谁")
                continue
            title = str(x.get("title") or "").strip()
            if twin:                                              # 有这个人，只是没填邮箱
                twin["email"], twin["title"] = e, twin.get("title") or title
            else:
                nick = bool(_TITLE.search(n)) and real and clean(real) != clean(n) and is_person(real, "姓名")      # 表里写「李总」：按真名存，李总记成也叫
                book.append({"name": real if nick else n, "email": e, "title": title, "groups": [], "relay": "", **({"aliases": [n]} if nick else {})})
            saved.append({"value": v, "name": n, "email": e, "as": "person"})
        if saved:
            cfg["directory"] = contacts.normalize(book)
            contacts.derive_groups(cfg)
            engine.save_config(cfg)
    return {"saved": saved, "skipped": skipped}
