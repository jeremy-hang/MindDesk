"""通讯录：姓名、职位、负责的分组、邮箱、备注。

- 转达对接人由通讯录决定：forward=True 且负责某个分组的人，就是该分组的转达收件人；
- 可以从收到的邮件里自动收集常联系的人，补上职位和分组即可；
- AI 处理「转发给谁、抄送谁」时，用通讯录把人名解析成邮箱。
"""
import re
import uuid

SYSTEM_SENDERS = re.compile(r"^(crm|noreply|no-reply|donotreply|do-not-reply|notice|notification|notify|system|admin|postmaster|mailer-daemon|office|service|alert|robot)", re.I)


def is_system_sender(email, cfg=None):
    """系统 / 群发类发件人（不进通讯录建议）。公司特有的前缀放在设置 system_senders 里。"""
    e = (email or "").lower()
    if SYSTEM_SENDERS.match(e):
        return True
    return any(e.startswith(p.lower()) for p in ((cfg or {}).get("system_senders") or []) if p)


def _id():
    return "c" + uuid.uuid4().hex[:8]


def parse_name(display, email=""):
    """'Kay(张三)' / 'san zhang (张三)' / '某某公司行政审批' -> 中文名优先"""
    d = display or ""
    m = re.search(r"[（(]([一-龥]{2,4})[)）]", d)
    if m:
        return m.group(1)
    m = re.match(r"^\s*([一-龥]{2,4})\s*$", d)
    if m:
        return m.group(1)
    d = re.sub(r"\s*[-—].*$", "", d).strip()
    return d or (email.split("@")[0] if email else "")


def migrate(cfg):
    """首次：用分组联系人建立通讯录。之后：分组联系人从通讯录推导。"""
    if "directory" not in cfg:
        directory = []
        for p in cfg.get("groups", []):
            for c in p.get("contacts", []):
                e = c["email"].lower()
                hit = next((x for x in directory if x["email"] == e), None)
                if hit:
                    hit["groups"].append(p["name"])
                else:
                    directory.append({"id": _id(), "name": c["name"], "title": "", "groups": [p["name"]],
                                      "email": e, "phone": "", "note": "", "forward": True})
        cfg["directory"] = directory
    merge = cfg.get("group_merge") or {}
    for x in cfg["directory"]:
        provs = []
        for p in x.get("groups") or []:
            p = merge.get(p, p)
            if p not in provs:
                provs.append(p)
        x["groups"] = provs
    derive_groups(cfg)
    return cfg


def titles_of(x):
    """一个人可以有多个岗位：「销售总监、培训负责人」→ 两个。"""
    return [t for t in re.split(r"\s*[、,，;；/|\n]\s*", (x.get("title") or "").strip()) if t]


def relay_role(x):
    """转达角色：to=收件，cc=抄送，''=不参与（兼容旧的 forward 开关）。"""
    r = x.get("relay")
    if r in ("to", "cc", ""):
        return r
    return "to" if x.get("forward") else ""


def derive_groups(cfg):
    for p in cfg.get("groups", []):
        mine = [x for x in cfg.get("directory", []) if p["name"] in (x.get("groups") or []) and x.get("email")]
        p["contacts"] = [{"name": x["name"], "email": x["email"]} for x in mine if relay_role(x) == "to"]
        p["cc"] = [x["email"] for x in mine if relay_role(x) == "cc"]
    return cfg


def normalize(entries):
    out, seen = [], set()
    for x in entries:
        e = (x.get("email") or "").strip().lower()
        n = (x.get("name") or "").strip()
        if not n and not e:
            continue
        if e and e in seen:
            continue
        seen.add(e)
        provs = x.get("groups") or []
        if isinstance(provs, str):
            provs = [s for s in re.split(r"[,，、;；\s]+", provs) if s]
        out.append({"id": x.get("id") or _id(), "name": n, "title": "、".join(dict.fromkeys(t for t in re.split(r"\s*[、,，;；\n]\s*", (x.get("title") or "").strip()) if t)), "groups": provs,
                    "email": e, "phone": (x.get("phone") or "").strip(), "note": (x.get("note") or "").strip(),
                    "relay": relay_role(x), "forward": relay_role(x) == "to"})
        also = [str(a).strip()[:40] for a in x.get("aliases") or [] if str(a).strip() and str(a).strip() != n] if isinstance(x.get("aliases"), list) else []
        if also:
            out[-1]["aliases"] = list(dict.fromkeys(also))[:20]      # 也叫：表格里、别人嘴里的其他写法
    return out


def suggestions(cfg, st, limit=40):
    """从收到的邮件里找常联系、但还不在通讯录里的人。"""
    known = {x["email"] for x in cfg.get("directory", [])}
    from . import accounts
    me = accounts.mine(cfg)
    cnt = {}
    for m in st.get("messages", {}).values():
        e = (m.get("sender") or "").lower()
        if not e or e in me or e in known or is_system_sender(e, cfg):
            continue
        name = parse_name(m.get("sender_name"), e)
        c = cnt.setdefault(e, {"email": e, "name": name, "count": 0, "last": "", "groups": set()})
        c["count"] += 1
        c["last"] = max(c["last"], m["time"])
        # 从主题/署名猜省区
        for p in cfg.get("groups", []):
            if re.search(r"[-—(（]\s*" + re.escape(p["name"]) + r"(区|省)?\s*[)）]?\s*$", m.get("sender_name", "")):
                c["groups"].add(p["name"])
    res = sorted(cnt.values(), key=lambda c: (-c["count"], c["last"]), reverse=False)[:limit]
    for r in res:
        r["groups"] = sorted(r["groups"])
    return res


def find(cfg, text):
    """按姓名/邮箱/分组/职位查找。"""
    t = (text or "").strip().lower()
    if not t:
        return []
    return [x for x in cfg.get("directory", []) if t in (x["name"] + x["email"] + x.get("title", "") + "".join(x.get("groups", []))).lower()]


def for_prompt(cfg):
    """给 AI 的通讯录摘要：全部条目（最多 150 条），每行：姓名｜职位｜负责的分组｜邮箱"""
    rows = []
    for x in cfg.get("directory", [])[:150]:
        rows.append(f"{x['name']}｜{x.get('title') or '-'}{'（也叫' + '、'.join(x['aliases']) + '）' if x.get('aliases') else ''}｜{'、'.join(x.get('groups') or []) or '-'}｜{x['email']}")
    return "\n".join(rows) or "（通讯录为空）"


def split_targets(cfg):
    """拆分分发的对象：分组（地区、部门、客户…，来自「分组」设置）+ 通讯录里的每个人。
    返回 [{name, aliases, kind: group|person, region, contacts:[{name,email}], cc:[email]}]"""
    from .splitter import norm_prov
    from . import accounts
    me = accounts.mine(cfg)
    out, groups = [], set()
    for p in cfg.get("groups", []):
        groups.add(p["name"])
        out.append({"name": p["name"], "aliases": list(p.get("aliases") or []), "kind": "group",
                    "region": bool(norm_prov(p["name"])), "contacts": list(p.get("contacts") or []),
                    "cc": list(p.get("cc") or [])})
    by_name = {}
    for x in cfg.get("directory", []):
        e = (x.get("email") or "").lower()
        n = (x.get("name") or "").strip()
        if not e or e in me or len(n) < 2 or n in groups:
            continue
        by_name.setdefault(n, []).append(x)
    also = {}                                                    # 「也叫」只在不会和别人混的时候用
    for xs in by_name.values():
        for x in xs:
            for a in x.get("aliases") or []:
                also.setdefault(a, set()).add(x["email"].lower())
    for n, xs in by_name.items():
        for x in xs:
            # 重名的人用「姓名(邮箱前缀)」区分；表格里只写姓名时认不出，会让你手动指定
            label = n if len(xs) == 1 else f"{n}({x['email'].split('@')[0]})"
            out.append({"name": label, "aliases": [a for a in x.get("aliases") or [] if len(also[a]) == 1 and a not in by_name and a not in groups],
                        "kind": "person", "region": False, "title": x.get("title", ""),
                        "contacts": [{"name": n, "email": x["email"].lower()}], "cc": []})
    return out


def search_people(cfg, st, q, limit=30):
    """按姓名 / 邮箱在所有往来过的人里找（看板里的邮件 + 资料库半年多的邮件），排除已在通讯录里的、自己和系统发件人。"""
    from . import accounts, engine, library
    q = (q or "").strip().lower()
    if not q:
        return []
    known = {x["email"] for x in cfg.get("directory", [])}
    me = accounts.mine(cfg)
    got = {}

    def add(e, disp, n, last):
        e = (e or "").lower()
        if not e or e in me or e in known or is_system_sender(e, cfg):
            return
        name = parse_name(disp, e)
        if q not in (name + " " + (disp or "") + " " + e).lower():
            return
        c = got.setdefault(e, {"email": e, "name": name, "count": 0, "last": "", "groups": []})
        c["count"] = max(c["count"], n)
        c["last"] = max(c["last"], last or "")

    for m in st.get("messages", {}).values():
        add(m.get("sender"), m.get("sender_name"), 1, m.get("time"))
    like = f"%{q}%"
    try:
        with library.opened() as c:
            for r in c.execute("SELECT sender, MAX(sender_name), COUNT(*), MAX(time) FROM cards WHERE category != 'sent' "
                               "AND (LOWER(sender) LIKE ? OR LOWER(sender_name) LIKE ?) GROUP BY sender LIMIT 200", (like, like)):
                add(r[0], r[1], r[2], r[3])
    except Exception as e:
        engine.log(f"在资料库里找联系人失败：{e}")
    return sorted(got.values(), key=lambda x: (-x["count"], x["last"]))[:limit]
