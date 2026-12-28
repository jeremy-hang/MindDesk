"""按任意一列拆分 Excel：地区、部门、客户、人名都可以（支持多工作表、城市名、人工指定、AI 辅助）。
下面注释里的「省 / 省区」泛指拆分对象。

策略（为保证数据安全和正确）：
- 拆出来的文件是「数值版」：公式替换为 Excel 已算好的结果，避免删行后公式错乱；
- 隐藏的工作表一律删除（常含其他分组的数据）；
- 每个可见工作表单独处理，方式可以人工指定：
    split = 按某一列拆分（默认自动找拆分列）
    all   = 整张表发给每个省（比如说明页）
    drop  = 不附这张表
  找不到拆分列的表默认 drop（不附），由你在「拆分检查」里决定，避免把别的省数据带出去；
- 拆分列里写城市名（西安、包头……）也能识别；认不出的值单独统计，可以人工指定归属或让 AI 判断；
- 统计全表行数做核对：原表行数 = 各分组 + 其他分组 + 未识别 + 空白。
"""
import bisect
import os
import re
import shutil
import tempfile

from . import openview, osutil, plugins, scenes, tables

openpyxl = osutil.lazy("openpyxl")

ALL_REGIONS = ["北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江", "江苏", "浙江", "安徽",
                 "福建", "江西", "山东", "河南", "湖北", "湖南", "广东", "海南", "四川", "贵州", "云南", "陕西",
                 "甘肃", "青海", "台湾", "内蒙古", "广西", "西藏", "宁夏", "新疆", "香港", "澳门", "深圳", "青岛",
                 "大连", "宁波", "厦门"]
HEADER_HINTS = ["省区", "省份", "所属省区", "地区", "区域", "省"] + plugins.words("columns") + scenes.words("columns")

# 地级市 -> 省（表格里写城市名时也能归到对应地区）
CITY = {
    "北京": "", "天津": "", "上海": "", "重庆": "万州 涪陵 黔江",
    "河北": "石家庄 唐山 秦皇岛 邯郸 邢台 保定 张家口 承德 沧州 廊坊 衡水 雄安",
    "山西": "太原 大同 阳泉 长治 晋城 朔州 晋中 运城 忻州 临汾 吕梁",
    "内蒙古": "呼和浩特 包头 乌海 赤峰 通辽 鄂尔多斯 呼伦贝尔 巴彦淖尔 乌兰察布 兴安盟 锡林郭勒 阿拉善 满洲里 二连浩特",
    "辽宁": "沈阳 鞍山 抚顺 本溪 丹东 锦州 营口 阜新 辽阳 盘锦 铁岭 葫芦岛",
    "吉林": "长春 吉林市 四平 辽源 通化 白山 松原 白城 延边",
    "黑龙江": "哈尔滨 齐齐哈尔 鸡西 鹤岗 双鸭山 大庆 伊春 佳木斯 七台河 牡丹江 黑河 绥化 大兴安岭",
    "江苏": "南京 无锡 徐州 常州 苏州 南通 连云港 淮安 盐城 扬州 镇江 泰州 宿迁 昆山 江阴 张家港",
    "浙江": "杭州 温州 嘉兴 湖州 绍兴 金华 衢州 舟山 台州 丽水 义乌",
    "安徽": "合肥 芜湖 蚌埠 淮南 马鞍山 淮北 铜陵 安庆 黄山 滁州 阜阳 宿州 六安 亳州 池州 宣城",
    "福建": "福州 莆田 三明 泉州 漳州 南平 龙岩 宁德 晋江",
    "江西": "南昌 景德镇 萍乡 九江 新余 鹰潭 赣州 吉安 宜春 抚州 上饶",
    "山东": "济南 淄博 枣庄 东营 烟台 潍坊 济宁 泰安 威海 日照 临沂 德州 聊城 滨州 菏泽",
    "河南": "郑州 开封 洛阳 平顶山 安阳 鹤壁 新乡 焦作 濮阳 许昌 漯河 三门峡 南阳 商丘 信阳 周口 驻马店 济源",
    "湖北": "武汉 黄石 十堰 宜昌 襄阳 鄂州 荆门 孝感 荆州 黄冈 咸宁 随州 恩施 仙桃 潜江 天门",
    "湖南": "长沙 株洲 湘潭 衡阳 邵阳 岳阳 常德 张家界 益阳 郴州 永州 怀化 娄底 湘西",
    "广东": "广州 韶关 珠海 汕头 佛山 江门 湛江 茂名 肇庆 惠州 梅州 汕尾 河源 阳江 清远 东莞 中山 潮州 揭阳 云浮",
    "广西": "南宁 柳州 桂林 梧州 北海 防城港 钦州 贵港 玉林 百色 贺州 河池 来宾 崇左",
    "海南": "海口 三亚 三沙 儋州 琼海 万宁 文昌",
    "四川": "成都 自贡 攀枝花 泸州 德阳 绵阳 广元 遂宁 内江 乐山 南充 眉山 宜宾 广安 达州 雅安 巴中 资阳 阿坝 甘孜 凉山",
    "贵州": "贵阳 六盘水 遵义 安顺 毕节 铜仁 黔西南 黔东南 黔南",
    "云南": "昆明 曲靖 玉溪 保山 昭通 丽江 普洱 临沧 楚雄 红河 文山 西双版纳 大理 德宏 怒江 迪庆",
    "西藏": "拉萨 日喀则 昌都 林芝 山南 那曲 阿里",
    "陕西": "西安 宝鸡 咸阳 铜川 渭南 延安 汉中 榆林 安康 商洛 杨凌 韩城 西咸",
    "甘肃": "兰州 嘉峪关 金昌 白银 天水 武威 张掖 平凉 酒泉 庆阳 定西 陇南 临夏 甘南",
    "青海": "西宁 海东 海西 海北 海南州 黄南 果洛 玉树 格尔木",
    "宁夏": "银川 石嘴山 吴忠 固原 中卫",
    "新疆": "乌鲁木齐 克拉玛依 吐鲁番 哈密 昌吉 博尔塔拉 巴音郭楞 阿克苏 克孜勒苏 喀什 和田 伊犁 塔城 阿勒泰 石河子",
}
CITY_MAP = {c: p for p, cs in CITY.items() for c in cs.split() if c != p}
# 「西安高新」「包头分公司」这类以城市名开头的写法：长的城市名优先，一次正则匹配，不用逐个城市比
CITY_PREFIX = re.compile("^(" + "|".join(map(re.escape, sorted(CITY_MAP, key=len, reverse=True))) + ")")
IGNORE = "忽略"
SUMMARY_RE = re.compile(r"(汇总|总计|合计|小计|累计|^#|^[\d.\-+%]+$|^(" + "|".join(map(re.escape, [h for h in HEADER_HINTS if h != "省"])) + r")$)")


def norm_prov(v):
    """把单元格值规整成省名（浙江区/浙江省/内蒙古自治区 -> 浙江/内蒙古），不是省名则返回 None。"""
    if v is None:
        return None
    s = str(v).strip()
    if not s or len(s) > 12:
        return None
    s2 = re.sub(r"(壮族|回族|维吾尔)?(自治区|特别行政区|省|市|区|办事处|办)$", "", s)
    if s2 in ALL_REGIONS:
        return s2
    if s2 == "内蒙":
        return "内蒙古"
    return None


SUB_RE = re.compile(r"^\s*(.{2,6}?)\s*(省|区|片区)?\s*[-—_（(]?\s*(小计|合计|汇总)\s*[)）]?\s*$")


PERSON_HINTS = ["姓名", "负责人", "对接人", "联系人", "经理", "销售", "人员", "员工", "业务员", "部门", "团队", "小组", "客户", "代表", "主管"]
HEADER_WORDS = set(HEADER_HINTS) | {"姓名", "负责人", "对接人", "联系人", "客户经理", "销售经理", "渠道经理", "片区经理", "销售",
                                     "人员", "员工", "业务员", "部门", "所属部门", "团队", "小组", "客户", "客户名称", "销售代表"}


def _nkey(s):
    return re.sub(r"\s+", "", str(s)).lower()


class Matcher:
    """把单元格的值对应到「拆分对象」：分组（地区、部门、客户…）或个人。
    targets: [{"name": 对象名, "aliases": [别名…], "kind": "group" | "person"}]
    - 先看你手动指定过的（value_map）；
    - 再按对象名 / 别名精确匹配（不区分空格大小写）；
    - 地区类还认省份全称、简称、地级市（「浙江省」「杭州市」都归到对应分组）；
    - 别的省认得出但不在你的对象里 -> 返回省名，记作「其他」，不会发出去。"""

    def __init__(self, targets, value_map=None):
        self.vmap = dict(value_map or {})
        self.index, self.region, self.kinds, self.links = {}, {}, {}, {}
        for t in targets:
            name = t["name"]
            self.kinds[name] = t.get("kind") or "group"
            for n in [name] + list(t.get("aliases") or []):
                if not n:
                    continue
                self.index.setdefault(_nkey(n), name)
                if self.kinds[name] != "person":
                    p = norm_prov(n)
                    if p:
                        self.region.setdefault(p, name)

    def kind(self, key):
        return self.kinds.get(key, "group")

    def at(self, sheet):
        """这张表怎么认：没写归谁、靠别的表学来的，用学到的对应关系。"""
        return self.links.get(sheet, self)

    def dim(self, key):
        """属于哪个维度：人 / 地区 / 其他分组。按部门拆时，别的列里写着地区是正常的，不用提醒。"""
        if self.kind(key) == "person":
            return "person"
        return "region" if norm_prov(key) or key in self.region.values() else "group"

    def resolve(self, v):
        if v is None:
            return None
        raw = str(v).strip()
        if not raw:
            return None
        if raw in self.vmap:
            return self.vmap[raw] or IGNORE
        k = self.index.get(_nkey(raw))
        if k:
            return k
        p = resolve(raw)                                    # 省 / 城市 / 「浙江小计」
        if p:
            return self.region.get(p, p)
        m = re.match(r"^([一-龥A-Za-z·]{2,12})\s*[（(]", raw) or SUB_RE.match(raw)   # 「张三（西安）」「张三 小计」
        if m:
            k = self.index.get(_nkey(m.group(1)))
            if k:
                return k
        return None


def _lkey(v):
    """拿来对照的写法：「浙江省」「浙江小计」和「浙江」算同一个；客户名里带地名的不算地区。"""
    raw = str(v).strip()
    m = SUB_RE.match(raw)
    return norm_prov(raw) or (norm_prov(m[1]) or _nkey(m[1]) if m else _nkey(raw))


class Linked(Matcher):
    """这张表没写归谁，只写了他管的东西（地区、部门、客户…）：按从别的表学到的「它归谁」来认。
    owner：{值: 归谁}；multi：{值: [好几位]}，这种不猜，留给人定。你手动指定过的优先。"""

    def __init__(self, base, owner, multi):
        self.__dict__.update(base.__dict__)
        self.owner, self.multi, self.links = owner, multi, {}

    def resolve(self, v):
        raw = "" if v is None else str(v).strip()
        if not raw:
            return None
        if raw in self.vmap:
            return self.vmap[raw] or IGNORE
        return self.owner.get(_lkey(raw))

    def unsure(self, v):
        """像是有归属、但说不准归谁的。"""
        raw = "" if v is None else str(v).strip()
        return bool(raw) and self.resolve(raw) is None and (_lkey(raw) in self.multi or norm_prov(raw) is not None)


def resolve(v, value_map=None):
    """单元格值 -> 省名；忽略的值返回 IGNORE；认不出返回 None。传入 Matcher 时按拆分对象匹配。"""
    if isinstance(value_map, Matcher):
        return value_map.resolve(v)
    if v is None:
        return None
    raw = str(v).strip()
    if not raw:
        return None
    if value_map and raw in value_map:
        return value_map[raw] or IGNORE
    p = norm_prov(raw)
    if p:
        return p
    s2 = re.sub(r"(市|地区|盟|州|区|县|办事处|办)$", "", raw)
    if s2 in CITY_MAP:
        return CITY_MAP[s2]
    m = CITY_PREFIX.match(raw) if len(raw) <= 12 else None
    if m:
        return CITY_MAP[m.group(1)]
    m = SUB_RE.match(raw)          # 「浙江小计」「浙江区 合计」属于浙江自己
    if m:
        p = norm_prov(m.group(1))
        if p:
            return p
    return None


ROW_SUM_RE = re.compile(r"(合计|总计|小计|汇总|^全国$|^总部$|^全公司$)")
ERR_VALUES = ("#N/A", "#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#NUM!", "#NULL!")


def is_header_word(v):
    return isinstance(v, str) and v.strip() in HEADER_WORDS


def _nonempty(vals):
    return any(v not in (None, "") for v in vals)


def _has_num(vals):
    for v in vals:
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            return True
        if isinstance(v, str) and v.strip() in ERR_VALUES:
            return True
    return False


def _is_sum_row(vals):
    return any(isinstance(v, str) and ROW_SUM_RE.search(v.strip()) for v in vals)


def effective_groups(rows, col, vmap=None, merge_top=None, fill_down=True):
    """每一行实际属于哪个省：{行号: (省名或 None, 来源)}。
    来源：cell=拆分列本身；merge=合并单元格；fill=拆分列空着、按上一行的省（同一组数据只写一次省名的表）；
    blank=空行；summary=汇总行；header=表头；empty=拆分列空、又没法归属。
    rows: [(行号, [单元格值...])]，按行号顺序。"""
    out, top_val, last = {}, {}, None
    merge_top = merge_top or {}
    # 「标识列」：写了省名的行里，大多数都有文字的列（城市、客户、产品…）。
    # 拆分列空着的行只有在这些列里也有自己的文字时，才算同组的延续；只有数字的行多半是没写「合计」的汇总行，不归任何省。
    labeled, txt_cnt = 0, {}
    for rn, vals in rows:
        v = vals[col - 1] if col - 1 < len(vals) else None
        if v not in (None, "") and resolve(v, vmap) not in (None, IGNORE):
            labeled += 1
            for ci, x in enumerate(vals[:60]):
                if ci != col - 1 and isinstance(x, str) and x.strip() and x.strip() not in ERR_VALUES:
                    txt_cnt[ci] = txt_cnt.get(ci, 0) + 1
    id_cols = {ci for ci, n in txt_cnt.items() if labeled and n >= max(1, labeled * 0.6)}

    def own_label(vals):
        for ci in id_cols:
            x = vals[ci] if ci < len(vals) else None
            if isinstance(x, str) and x.strip() and x.strip() not in ERR_VALUES and not norm_prov(x) \
                    and not ROW_SUM_RE.search(x.strip()):
                return True
        return False

    for rn, vals in rows:
        v = vals[col - 1] if col - 1 < len(vals) else None
        top_val[rn] = v
        if not _nonempty(vals):
            out[rn] = (None, "blank")
            last = None                      # 空行断开分组
            continue
        how = "cell"
        if v in (None, "") and rn in merge_top:
            v, how = top_val.get(merge_top[rn]), "merge"
        if v not in (None, ""):
            p = resolve(v, vmap)
            out[rn] = (p, how if p else ("header" if is_header_word(v) else how))
            if p and p != IGNORE and not SUB_RE.match(str(v)):
                last = p
            else:
                last = None                  # 小计 / 认不出 / 表头之后不再往下归属
            continue
        if _is_sum_row(vals):
            out[rn] = (None, "summary")
            last = None
            continue
        if fill_down and last and own_label(vals):
            out[rn] = (last, "fill")
            continue
        out[rn] = (None, "nolabel" if _has_num(vals) else "empty")
        if _has_num(vals):
            last = None                      # 汇总行之后不再往下归属
    return out

def _hint_score(v, prefer):
    """表头文字的加分：你上次选过的列名 > 省区类 > 人名/部门类。"""
    if not isinstance(v, str) or norm_prov(v):
        return 0
    t = v.strip()
    if prefer and t in prefer:
        return 3000
    if any(h in t for h in HEADER_HINTS):
        return 1000
    if any(h in t for h in PERSON_HINTS):
        return 500
    return 0


def _below_head(rows, header, col, first):
    """表头下面的数据从第几行开始。只有拆分列空着、又不像数据的才算小表头；写了别人名字的、有数字的，都是数据——当成表头会发给所有人。"""
    r = header + 1
    while r < first:
        row = rows[r - 1]
        nums = [v for v in row if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if (row[col] if col < len(row) else None) not in (None, "") or any(not (float(v).is_integer() and (1 <= v <= 31 or 1990 <= v <= 2100)) for v in nums) \
                or nums and any(isinstance(v, str) and v.strip() for v in row) or any(isinstance(v, str) and v.strip() in ERR_VALUES for v in row) or _is_sum_row(row):
            break
        r += 1
    return r


def _one_row(rows, c, at, prefer):
    """整张表只有一行数据：数不出规律，但上面紧挨着就是写着「地区、部门」这类字的表头，就按它拆。at：这一行是第几行（从 1 数）。"""
    if at < 2:
        return False
    up, row = rows[at - 2], rows[at - 1]
    heads = [v for v in up if v not in (None, "")]
    return len(heads) >= 2 and all(isinstance(v, str) for v in heads) and sum(1 for v in row if v not in (None, "")) >= 2 \
        and _hint_score(up[c] if c < len(up) else None, prefer) > 0 and not any(_nonempty(r) and not _is_sum_row(r) for r in rows[at:]) \
        and not any(sum(1 for v in r if v not in (None, "")) > 1 for r in rows[:at - 2])


def _detect(ws, scan_rows=400, matcher=None, prefer=None, only=None):
    """自动找按哪一列拆：返回 (列号, 表头行号, 数据起始行号) 或 None。only：你指定了按哪一列，只看这一列。
    每一列数一数有多少格能对上拆分对象（地区、分组、人名），再按表头文字加分。"""
    max_c = min(ws.max_column or 1, 120)
    rows = list(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, scan_rows), max_col=max_c, values_only=True))
    best = None

    def hit(v):
        if matcher is not None:
            r = matcher.resolve(v) if v not in (None, "") else None
            return r is not None and r != IGNORE and not is_header_word(v)
        return bool(norm_prov(v))

    for c in range(max_c) if only is None else [only - 1]:
        total, first, keys, filled = 0, None, set(), 0
        for i, row in enumerate(rows):
            v = row[c] if c < len(row) else None
            if hit(v):
                total += 1
                first = first or i + 1
                keys.add(matcher.resolve(v) if matcher is not None else norm_prov(v))
            if first and v not in (None, "") and not is_header_word(v):
                filled += 1
        if total < 1:
            continue
        # 证据要够：至少 2 行对得上，并且（对上了好几个不同对象，或这一列大部分都对得上）；
        # 一列里偶尔出现一个人名（如会议纪要里的「负责人」）不算，留给你手动选
        ratio = total / max(filled, 1)
        if only is None and (total < 2 or ratio < 0.3 or (len(keys) < 2 and ratio < 0.6)) and not (total == 1 and _one_row(rows, c, first, prefer)):
            continue
        # 表头 = 第一个匹配值上方、离它最近的带表头字样的那一行（多段表格里后面几段的表头不能算）
        header, bonus = None, 0
        for i in range(first - 1, max(0, first - 13), -1):
            v = rows[i - 1][c] if c < len(rows[i - 1]) else None
            sc = _hint_score(v, prefer)
            if sc:
                header, bonus = i, sc
                break
        start = first
        if header is None:
            # 表头在第一个匹配值下面（上方先有几行数据）：表头只用来取列名，数据从第一个匹配值开始
            for i in range(first + 1, min(first + 13, len(rows) + 1)):
                v = rows[i - 1][c] if c < len(rows[i - 1]) else None
                sc = _hint_score(v, prefer)
                if sc:
                    header, bonus = i, sc
                    break
        else:
            start = _below_head(rows, header, c, max(first, header + 1))     # 表头和第一个值之间的小表头行（如「X86」）属于表头区
        score = total + bonus
        if best is None or score > best[0]:
            best = (score, c + 1, header, start)
    if not best or best[0] < 2 and only is None:
        return None
    _, col, header, start = best
    if header is None:                          # 表头不是常见的字样：第一个匹配值上面，格子填得最满的那行里最靠上的
        n = [sum(1 for v in row if v not in (None, "")) for row in rows[:start - 1]]
        header = n.index(max(n)) + 1 if n and max(n) else start - 1
        start = _below_head(rows, header, col - 1, start)
    return col, header, start


def _people_col(ws, headers, first):
    """哪一列写着人名：列名像（姓名、负责人…），下面大半也真是人名。返回 {col, name, n 几个人}。"""
    from . import whois
    hs = [h for h in headers if whois._HINT.search(h["name"])]
    if not hs:
        return None
    seen = {h["col"]: [] for h in hs}
    for row in ws.iter_rows(min_row=first, max_row=first + 400, max_col=max(seen), values_only=True):
        for c, l in seen.items():
            v = str(row[c - 1]).strip() if c <= len(row) and row[c - 1] is not None else ""
            if v and not ROW_SUM_RE.search(v) and not SUMMARY_RE.search(v):
                l.append(v)
    best = None
    for h in hs:
        l = seen[h["col"]]
        ok = [v for v in l if all(whois.is_person(n, h["name"]) for n in whois.parts(v, h["name"]))]
        n = len({whois.clean(v) for v in ok})
        if n >= 2 and len(ok) >= 0.7 * len(l):
            k = (bool(whois._NAMED.search(h["name"])), len(ok) / len(l))
            if best is None or k > best[0]:
                best = (k, {"col": h["col"], "name": h["name"], "n": n})
    return best and best[1]


def _guess_header(ws):
    """没有拆分列时，猜表头行：前 12 行里非空单元格最多的一行。"""
    best, row_no = 0, 1
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 12), max_col=60, values_only=True)):
        n = sum(1 for v in row if v not in (None, ""))
        if n > best:
            best, row_no = n, i + 1
    return row_no


def sheet_meta(path):
    """直接读文件结构（大文件也快）：每张表的隐藏行、合并单元格、没有计算结果的公式数；整本是否有图表/透视表/外部链接。"""
    import zipfile
    import xml.etree.ElementTree as ET
    from openpyxl.utils.cell import range_boundaries
    out = {"sheets": {}, "pivots": False, "charts": False, "external": False}
    try:
        with zipfile.ZipFile(path) as z:          # 用完就关，看板常驻时不留打开的文件
            names = z.namelist()
            out["pivots"] = any(n.startswith("xl/pivotCache") or n.startswith("xl/pivotTables") for n in names)
            out["charts"] = any(n.startswith("xl/charts/") for n in names)
            out["external"] = any(n.startswith("xl/externalLinks/") for n in names)
            ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
                  "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
            wbx = ET.fromstring(z.read("xl/workbook.xml"))
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            target = {r.get("Id"): r.get("Target") for r in rels}
            for sh in wbx.find("m:sheets", ns):
                rid = sh.get("{%s}id" % ns["r"])
                t = (target.get(rid, "") or "").lstrip("/")
                t = t if t.startswith("xl/") else "xl/" + t
                hid, merges, uncomputed, hcols, view = set(), [], 0, set(), [None, 0, 0]
                try:
                    with z.open(t) as fh:
                        data = None
                        for ev, el in ET.iterparse(fh, events=("start", "end")):
                            tag = el.tag.rsplit("}", 1)[-1]
                            if ev == "start":
                                data = el if tag == "sheetData" else data
                                if tag == "sheetView":
                                    view[0] = view[0] or el.get("topLeftCell")
                                elif tag == "pane" and str(el.get("state")).startswith("frozen"):
                                    view[1:] = [int(float(el.get(k) or 0)) for k in ("ySplit", "xSplit")]
                                continue
                            if tag == "c":
                                kids = {k.tag.rsplit("}", 1)[-1]: k for k in el}
                                # 没有 <v>，或 <v> 空着又不是文字类型（Excel 算出空字符串时会标 t="str"，那不算）
                                if "f" in kids and ("v" not in kids or (not kids["v"].text and el.get("t") not in ("str", "inlineStr", "s"))):
                                    uncomputed += 1
                            elif tag == "row":
                                if el.get("hidden") in ("1", "true"):
                                    hid.add(int(el.get("r")))
                                el.clear()
                                if data is not None:
                                    data.clear()                          # 看过的行就扔掉，一百多万行也不占内存
                            elif tag == "col" and el.get("hidden") in ("1", "true"):
                                hcols.update(range(int(el.get("min", 0)), int(el.get("max", 0)) + 1))
                            elif tag == "mergeCell":
                                try:
                                    c1, r1, c2, r2 = range_boundaries(el.get("ref"))
                                    merges.append((r1, c1, r2, c2))
                                except Exception:
                                    pass
                except Exception:
                    pass
                out["sheets"][sh.get("name")] = {"hidden": hid, "merges": merges, "uncomputed": uncomputed,
                                                 "hidden_cols": {c for c in hcols if c < 16385}, "view": view}
    except Exception:
        pass
    return out


def hidden_rows(path):
    return {k: v["hidden"] for k, v in sheet_meta(path)["sheets"].items()}


def _merge_top(merges, col):
    """拆分列上的纵向合并：{被合并的行: 合并区域第一行}。"""
    m = {}
    for r1, c1, r2, c2 in merges:
        if c1 <= col <= c2 and r2 > r1:
            for r in range(r1 + 1, r2 + 1):
                m[r] = r1
    return m


NUMLIKE = re.compile(r"^[-+¥$]?[\d,.]+%?$|^\d{2,4}[-/.年]\d{1,2}")


def column_values(path, sheets, limit=60, scan=5000):
    """每张可见表里，哪些列适合用来拆（值有重复、种类不多、不是数字日期）。
    返回 {表名: [{col, name, n, values}]}，给页面选列和 AI 分析用。"""
    wb = tables.open_book(path)
    out = {}
    try:
        for sh in sheets:
            if sh.get("hidden") or not sh.get("headers") or sh["sheet"] not in wb.sheetnames:
                continue
            heads = [h for h in sh["headers"] if h["col"] <= 60]
            seen, rows = {h["col"]: {} for h in heads}, 0
            start = (sh.get("header_last") or sh.get("header_row") or 1) + 1
            for vals in wb[sh["sheet"]].iter_rows(min_row=start, max_row=start + scan, max_col=60, values_only=True):
                if not _nonempty(vals) or _is_sum_row(vals):
                    continue
                rows += 1
                for h in heads:
                    v = vals[h["col"] - 1] if h["col"] - 1 < len(vals) else None
                    d = seen[h["col"]]
                    if v not in (None, "") and len(d) <= limit:
                        k = str(v).strip()
                        d[k] = d.get(k, 0) + 1
            cols = []
            for h in heads:
                d = seen[h["col"]]
                if not 1 <= len(d) <= limit or (len(d) == rows and rows > 12):
                    continue
                if sum(bool(NUMLIKE.match(k)) or len(k) > 30 for k in d) > len(d) * 0.3:
                    continue
                cols.append({"col": h["col"], "name": h["name"], "n": len(d), "values": list(d)})
            out[sh["sheet"]] = cols
    finally:
        wb.close()
    return out


def _inner(merges, frm):
    """合并区域里除了第一格都不算数（有的文件里还留着旧值）：{行: [(从哪列, 到哪列)]}。"""
    out = {}
    for r1, c1, r2, c2 in merges:
        for r in range(max(r1, frm), min(r2, r1 + 200000) + 1):
            out.setdefault(r, []).append((c1 + (r == r1), c2))
    return out


def _t(v):
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


def _same_cols(ws, names):
    """前 12 行里，列名和这几个一样的是哪几列。"""
    if not names:
        return []
    return list(dict.fromkeys(ci for row in ws.iter_rows(min_row=1, max_row=12, max_col=200, values_only=True) for ci, v in enumerate(row, 1) if _t(v) in names))


def _cell_text(v):
    """拿来认归属的文字：数字、日期、汇总、表头字样都不算。"""
    if not isinstance(v, str):
        return ""
    t = v.strip()
    ok = 0 < len(t) <= 40 and re.search(r"[^\W\d_]", t) and t not in ERR_VALUES and not is_header_word(t) and not ROW_SUM_RE.search(t) and not SUMMARY_RE.search(t)
    return t if ok else ""


_col_key = lambda name: _t((name or "").split("·")[-1])
_keyish = lambda name: any(h in name for h in HEADER_HINTS + PERSON_HINTS)


def _learn(src, read, matcher):
    """从同时写着「归谁」和别的内容的表里，学出每个地区、部门、客户…归谁。
    返回 {列名: {owner: {值: 谁}, multi: {值: [好几位]}, region: 是不是地区, from: [工作表…]}}，只留靠得住的列。"""
    from math import log10
    got, share, names = {}, {}, {}
    for s in src:
        rows, eff, merges = read[s["sheet"]]
        who = {}
        for rn, vals in rows:
            p, how = eff[rn]
            v = vals[s["col"] - 1] if s["col"] - 1 < len(vals) else None
            if how in ("blank", "summary", "header") or p == IGNORE or v not in (None, "") and SUB_RE.match(str(v)):
                continue
            p = p or _cell_text(v)                                       # 不在这次名单里的人也要记：他的那些不能算成别人的
            if p:
                who[rn] = p
                share[p] = share.get(p, 0) + 1
                names[_nkey(p)] = p
        for h in s["headers"]:
            c, key = h["col"], _col_key(h["name"])
            if c == s["col"] or not key:
                continue
            top, last, cells = _merge_top(merges, c), None, []
            val = {rn: vals[c - 1] if c - 1 < len(vals) else None for rn, vals in rows}
            for rn in who:
                v = val[top[rn]] if val[rn] in (None, "") and rn in top and top[rn] in val else val[rn]
                cells.append((rn, _cell_text(v), v in (None, "")))
            sparse = sum(1 for x in cells if x[2]) >= len(cells) * .2      # 同一组只写一次的写法：空着的算上一个的
            for rn, t, empty in cells:
                t = last if empty and sparse else t
                last = t
                if t:
                    d = got.setdefault(key, {"n": {}, "from": [], "seen": 0})
                    o = d["n"].setdefault(_lkey(t), {})
                    o[who[rn]] = o.get(who[rn], 0) + 1
                    if s["sheet"] not in d["from"]:
                        d["from"].append(s["sheet"])
    out, total = {}, sum(share.values()) or 1
    for key, d in got.items():
        owner = {v: next(iter(o)) for v, o in d["n"].items() if len(o) == 1}
        multi = {v: sorted(o) for v, o in d["n"].items() if len(o) > 1}
        region = sum(1 for v in d["n"] if norm_prov(v)) >= len(d["n"]) * .8
        near = region or _keyish(key)
        # 同一个值反复出现、每次都是同一个人，才不像是碰巧（状态、备注这类列也可能碰巧一人一种）
        sure = sum((sum(d["n"][v].values()) - 1) * -log10(share[p] / total) for v, p in owner.items())
        if len(set(owner.values())) < 2 or len(multi) > len(d["n"]) * (.6 if near else .2) or not near and (sure < 3 or len(owner) < 4):
            continue
        out[key] = {"owner": owner, "multi": multi, "region": region, "near": near, "from": d["from"]}
    return out, names


def _borrow(wb, info, read, sheet_opts, mine, matcher, prefer):
    """没写归谁的表，用哪一列、按什么对应关系来认：逐张给出 (第几张, 设置, 认法, 核对函数)。"""
    vis = [s for s in info if not s.get("hidden")]
    dims = lambda s: {matcher.dim(k) for k in s["counts"] if k != IGNORE}
    has = [s for s in vis if s["mode"] == "split" and s["col"] and any(k in mine for k in s["counts"])]
    lead = [s for s in has if (sheet_opts.get(s["sheet"]) or {}).get("col") or prefer and s["col_name"] in prefer] or has
    want = {matcher.dim(k) for s in lead for k in s["counts"] if k in mine}
    # 你手动指定过归谁的值不算「这张表自己写着归谁」：不然指定了一个，其余的反而都不认了
    said = lambda s: any(v not in matcher.vmap and matcher.dim(matcher.resolve(v)) in want for v in
                         {str(vals[s["col"] - 1]).strip() for _, vals in read[s["sheet"]][0] if s["col"] - 1 < len(vals) and vals[s["col"] - 1] is not None}
                         if matcher.resolve(v) not in (None, IGNORE)) if s["col"] and s["sheet"] in read else False
    src = [s for s in has if dims(s) & want and said(s)]
    todo = []
    for i, s in enumerate(info):
        so = sheet_opts.get(s["sheet"]) or {}
        if not s.get("hidden") and s not in src and so.get("mode") in (None, "split") and not so.get("own") and not said(s) and not (so.get("col") and any(k in mine for k in s["counts"]) and dims(s) - want):
            todo.append((i, s, so))
    if not todo or not src:
        return
    learned, names = _learn(src, read, matcher)
    title = next((s["col_name"] for s in lead if s["col_name"]), "")
    person = lambda x: names.get(_nkey(x)) or next((k for k in [matcher.index.get(_nkey(x))] if k and matcher.dim(k) in want), None) if isinstance(x, str) and x.strip() else None

    def look_up(s, so):
        """这张表里哪一列能用学到的对应关系：(列, 列名, 对应关系, 每列的列名, 每行)。"""
        ws, best = wb[s["sheet"]], None
        rows = [vals for _, vals in read[s["sheet"]][0]] if s["sheet"] in read else list(ws.iter_rows(max_row=5000, max_col=60, values_only=True))
        heads = {h["col"]: _col_key(h["name"]) for h in s["headers"]}
        for key in learned:
            for c in _same_cols(ws, {key}):
                heads.setdefault(c, key)
        for c in [int(so["col"])] if so.get("col") else sorted(heads):
            texts = [_lkey(t) for t in (_cell_text(r[c - 1]) if c - 1 < len(r) else "" for r in rows) if t]
            for key, d in learned.items():
                if not texts or heads.get(c) != key and not (d["region"] and sum(1 for t in texts if norm_prov(t)) >= len(texts) * .8):
                    continue
                hit = sum(1 for t in texts if t in d["owner"] or t in d["multi"])
                if hit >= len(texts) * (.5 if d["near"] else .8):
                    sc = (sum(1 for t in texts if t in d["owner"]), d["near"], -c)
                    if best is None or sc > best[0]:
                        best = (sc, c, key, d)
        return best and best[1:], heads, rows

    def written(best, rows):
        """其实写着名字、只是没有列名的那一列。学到的对应关系能对上的行必须全都一致；有两列都像就不用。"""
        full, seen = [r for r in rows if _nonempty(r)], {}
        for r in full:
            by = best[2]["owner"].get(_lkey(r[best[0] - 1])) if best and best[0] - 1 < len(r) and _cell_text(r[best[0] - 1]) else None
            for ci, x in enumerate(r[:200]):
                p = person(x)
                if p or by or _cell_text(x):
                    e = seen.setdefault(ci + 1, [0, 0, 0, 0])                 # 写着名字的、别的文字、和对应关系一致的、应该有却没写或不一致的
                    e[0] += bool(p)
                    e[1] += not p and bool(_cell_text(x))
                    e[2] += bool(p and by and p == by)
                    e[3] += bool(by and p != by)
        got = [c for c, e in seen.items() if e[0] >= 3 and e[0] >= e[1] * 9 and (e[2] >= 3 and not e[3] if best else e[0] >= len(full) * .6)]
        return got[0] if len(got) == 1 else None

    rest = []
    for i, s, so in todo:
        best, _, rows = look_up(s, so)
        c = None if so.get("col") else written(best, rows)
        if not c:
            rest.append((i, s, so))
            continue

        def note(s, rows, eff, c=c):
            if not s["col_name"]:
                s["named"] = s["col_name"] = _col_letter(c) + " 列"
                s["headers"] = sorted(s["headers"] + [{"col": c, "name": s["col_name"]}], key=lambda h: h["col"])
        yield i, dict(so, col=c, mode="split"), matcher, note
        src.append(info[i])
    if len(rest) < len(todo):                                                 # 这些表里也写着谁管什么，再学一遍
        learned, names = _learn(src, read, matcher)
    for i, s, so in rest:
        best, heads, _ = look_up(s, so)
        if not best:
            continue
        c, key, d = best
        link = Linked(matcher, d["owner"], d["multi"])
        twins = [x for x, k in heads.items() if x != c and k == key]          # 左右并排放着两块，行没对齐就会带出别人的

        def tune(s, rows, eff, c=c, d=d, link=link, twins=twins, key=key):
            clash, people = {}, {}
            for rn, vals in rows:
                p = eff[rn][0]
                v = str(vals[c - 1]).strip() if c - 1 < len(vals) and vals[c - 1] is not None else ""
                if p and p != IGNORE and v not in link.vmap:
                    near = {names.get(_nkey(x)) or (matcher.index.get(_nkey(x)) if matcher.dim(p) == matcher.dim(matcher.index.get(_nkey(x))) else None)
                            for ci, x in enumerate(vals) if ci != c - 1 and isinstance(x, str) and x.strip()}
                    near |= {d["owner"].get(_lkey(vals[x - 1])) for x in twins if x - 1 < len(vals) and _cell_text(vals[x - 1])}
                    near -= {None, p}
                    if near:                                                 # 同一行别处写着另一位：不猜
                        eff[rn] = (None, "clash")
                        clash.setdefault(v or p, sorted({p, *near}))
                if v and _lkey(v) in d["multi"] and eff[rn][0] is None:
                    people[v] = d["multi"][_lkey(v)]
            s["link"], s["via"] = link, {"who": title, "by": s["col_name"] or key, "from": d["from"][:3], "multi": dict(list(people.items())[:30]), "clash": dict(list(clash.items())[:30])}
        yield i, dict(so, col=c, mode="split"), link, tune


def analyze_workbook(path, opts=None, mine=None, matcher=None, prefer=None, read=None):
    """每个工作表：处理方式、按哪列拆、各对象行数、认不出的值、核对数。read：给一个空字典，就把读到的每一行也留给后面拆分用。
    有的表没写归谁、只写了他管的地区或客户：从同时写着两样的表里学出对应关系，再用过来（s["via"]、s["link"]）。"""
    opts = opts or {}
    sheet_opts = opts.get("sheets") or {}
    vmap = matcher if matcher is not None else (opts.get("value_map") or {})
    mine = mine or set()
    read = {} if read is None else read
    wb = tables.open_book(path)
    meta = sheet_meta(path)
    info, same = [], []
    order = {ws.title: i for i, ws in enumerate(wb.worksheets)}

    def one(ws, so, m, tune=None):
        sm = meta["sheets"].get(ws.title) or {"hidden": set(), "merges": [], "uncomputed": 0}
        hid_rows = sm["hidden"]
        det = _detect(ws, matcher=m, prefer=prefer)
        if not so.get("col") and m is not None:                # 你指定了按哪一列，别的表里有同名的列也按它
            for c in _same_cols(ws, same):
                d = _detect(ws, matcher=m, prefer=prefer, only=c)
                if d and any(m.resolve(r[0]) in mine for r in ws.iter_rows(min_row=d[2], max_row=d[2] + 400, min_col=c, max_col=c, values_only=True)):
                    det = d
                    break
        auto = det
        if so.get("col") and (not det or det[0] != int(so["col"])):
            det = _detect(ws, matcher=m, prefer=prefer, only=int(so["col"])) or det
        header = det[1] if det else _guess_header(ws)
        if so.get("header_row"):
            header = int(so["header_row"])
        headers = []
        base, last = max(header - 2, 0), header            # 表头可能是两行：上面是大类、下面是小标题，合成完整的列名
        near = list(ws.iter_rows(min_row=base + 1, max_row=header + 1, max_col=60, values_only=True))
        if header - 1 - base < len(near) and header >= 1:
            a, b, names = tables.header_span(near, header - 1 - base)
            last = base + b + 1
            cut_ = 40 if b > a else 20
            headers = [{"col": i + 1, "name": n[:cut_]} for i, n in enumerate(names) if any(i < len(r) and r[i] not in (None, "") for r in near[a:b + 1])]
        col = so.get("col") or (det[0] if det else None)
        mode = so.get("mode") or ("split" if col else "drop")
        data_row = (det[2] if det and int(so.get("col") or det[0]) == det[0] and not so.get("header_row") else max(header, last) + 1)
        fill = so.get("fill_down", True) is not False
        s = {"sheet": ws.title, "hidden": False, "mode": mode, "col": col, "auto_col": auto[0] if auto else None,
             "header_row": header, "header_last": last, "data_row": data_row, "headers": headers,
             "col_name": next((h["name"] for h in headers if h["col"] == col), None),
             "counts": {}, "unknown": {}, "blank": 0, "total": 0, "filled": 0, "merged": 0,
             "fill_down": fill, "uncomputed": sm["uncomputed"]}
        if so.get("col") and s["col_name"]:
            same.append(_t(s["col_name"].split("·")[-1]))
        if not col:
            who = _people_col(ws, headers, data_row)              # 写着人名、只是联系人里还没有这些人：告诉你可以按这一列拆
            if who:
                s["people"] = who
            # 找不到拆分列：看看是不是省名横着排在表头上（每个省一列），提示人工处理
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 12), max_col=120, values_only=True):
                n = sum(1 for v in row if norm_prov(v))
                if n >= 3:
                    s["horizontal"] = True
                    break
        if col:
            anomalies = {}
            rows, cell_rows = [], {}
            merges = [m for m in sm["merges"] if m[2] >= data_row]
            inner = _inner(merges, data_row)
            for ri, cells in enumerate(ws.iter_rows(min_row=data_row, max_col=max(col, 60, min(200, ws.max_column or 0)))):
                rn = data_row + ri
                vals = [c.value for c in cells]
                for c1, c2 in inner.get(rn, ()):
                    for c in range(c1, min(c2, len(vals)) + 1):
                        vals[c - 1] = None
                odd = [(ci, f"错误值 {v.strip()}" if isinstance(v, str) else "百分比超过 1000%") for ci, v in enumerate(vals[:60])
                       if isinstance(v, str) and v.strip() in ERR_VALUES
                       or isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 10 and "%" in str(getattr(cells[ci], "number_format", ""))]
                if odd:
                    cell_rows[rn] = odd
                while vals and vals[-1] is None:                       # 后面空着的格子不留，大表能省一大半内存
                    vals.pop()
                if not vals and rows and not rows[-1][1]:                # 连着的空行只记最后一行：有的表范围一直拉到第一百多万行
                    rows.pop()
                rows.append((rn, vals))
            eff = effective_groups(rows, col, m if m is not None else vmap, _merge_top(merges, col), fill)
            if tune:
                tune(s, rows, eff)
            read[ws.title] = (rows, eff, merges)
            for rn, vals in rows:
                p, how = eff[rn]
                if how == "blank":
                    continue
                s["total"] += 1
                if how == "fill" and p:
                    s["filled"] += 1
                if how == "merge" and p:
                    s["merged"] += 1
                # 原表数据异常：错误值、离谱的百分比（只看自己的分组、且没被发件人隐藏的行）
                if rn in hid_rows:
                    s["hidden_rows"] = s.get("hidden_rows", 0) + 1
                elif p and p != IGNORE and p in mine:
                    for _, issue in cell_rows.get(rn, ()):
                        a = anomalies.setdefault((p, issue), {"group": p, "issue": issue, "rows": [], "cells": 0})
                        a["cells"] += 1
                        if rn not in a["rows"] and len(a["rows"]) < 8:
                            a["rows"].append(rn)
                v = vals[col - 1] if col - 1 < len(vals) else None
                k = "" if v is None else str(v).strip()
                if p and k and p != k and len(k) <= 60 and how not in ("fill", "merge", "summary", "header") and (k in s.setdefault("said", {}) or len(s["said"]) < 80):
                    x = s["said"].setdefault(k, {"to": p, "n": 0, "rows": []})      # 写法和对象名字不一样的，记下归了谁：界面上能看、能改
                    x["n"] += 1
                    x["rows"] += [rn] if len(x["rows"]) < 8 else []
                if p is None:
                    if how in ("summary",) or (v not in (None, "") and SUMMARY_RE.search(str(v).strip())):
                        s["summary"] = s.get("summary", 0) + 1
                    elif how == "nolabel":
                        s["nolabel"] = s.get("nolabel", 0) + 1
                    elif how in ("empty", "header") or v in (None, ""):
                        s["blank"] += 1
                    else:
                        k = str(v).strip()[:30]
                        s["unknown"][k] = s["unknown"].get(k, 0) + 1
                        at = s.setdefault("unknown_at", {}).setdefault(k, [])
                        if len(at) < 8:
                            at.append(rn)
                elif p == IGNORE:
                    s["counts"][IGNORE] = s["counts"].get(IGNORE, 0) + 1
                else:
                    s["counts"][p] = s["counts"].get(p, 0) + 1
            s["anomalies"] = list(anomalies.values())
        else:
            for row in ws.iter_rows(min_row=last + 1, max_col=60, values_only=True):
                if any(v not in (None, "") for v in row[:60]):
                    s["total"] += 1
        return s

    for ws in sorted(wb.worksheets, key=lambda w: not (sheet_opts.get(w.title) or {}).get("col")):     # 你指定了列的先看
        if ws.sheet_state != "visible":
            info.append({"sheet": ws.title, "hidden": True, "mode": "drop"})
            continue
        info.append(one(ws, sheet_opts.get(ws.title) or {}, matcher))
    if matcher is not None and mine:
        for i, so, link, tune in _borrow(wb, info, read, sheet_opts, mine, matcher, prefer):
            s = one(wb[info[i]["sheet"]], so, link, tune)
            s["auto_col"] = s["auto_col"] or s["col"]
            info[i] = s
    wb.close()
    info.sort(key=lambda s: order[s["sheet"]])
    info_meta = {k: meta[k] for k in ("pivots", "charts", "external")}
    for s in info:
        s.setdefault("book", info_meta)
    return info


def _also(path, sheet, col, names, vals):
    """选了这张表的这一列以后，同一个文件里别的表会怎么拆：[{sheet, how, by, ask: {说不准的值: [可能是谁]}}]。
    how：same 自己写着；via 靠对应关系；none 找不到归谁，不附。"""
    tg = [{"name": n, "aliases": [n], "kind": "group"} for n in names]
    out = []
    for s in analyze_workbook(path, {"sheets": {sheet: {"col": int(col), "mode": "split"}}, "value_map": vals or {}}, set(names), Matcher(tg, vals)):
        if s.get("hidden") or s["sheet"] == sheet:
            continue
        v = s.get("via") or {}
        ok = s["mode"] == "split" and any(k in names for k in s["counts"])
        ask = {k: v["multi"].get(k) or v["clash"].get(k) or [] for k in s["unknown"] if k in v["multi"] or k in v["clash"] or norm_prov(k) or v["by"] and _keyish(v["by"]) and len(s["unknown"]) <= 5} if ok and v else {}
        out.append({"sheet": s["sheet"], "how": "none" if not ok else "via" if v else "same", "by": s["col_name"] or "", "ask": dict(list(ask.items())[:20])})
    return out


def look(path, targets, sheet=None, col=None, vals=None):
    """拆分前看一眼：用哪张表、按哪一列、列名、数据从第几行开始、这一列每个值几行、别的表怎么拆。"""
    plan = [x for x in analyze_workbook(path, {}, {t["name"] for t in targets}, Matcher(targets)) if not x.get("hidden")]
    if not plan:
        raise ValueError("这个文件里没有可见的工作表")
    sh = next((x for x in plan if x["sheet"] == sheet), None) or next((x for x in plan if x.get("col")), None) or next((x for x in plan if x.get("people")), plan[0])
    c = int(col) if col else sh.get("col") or (sh.get("people") or {}).get("col")
    data_row = sh.get("data_row") if (not col or int(col) == sh.get("col")) else max(sh.get("header_row") or 1, sh.get("header_last") or 0) + 1
    counts = {}
    if c:
        wb = tables.open_book(path)
        for row in wb[sh["sheet"]].iter_rows(min_row=data_row, min_col=c, max_col=c, values_only=True):
            t = str(row[0]).strip() if row[0] is not None else ""
            if t and not is_header_word(t):
                counts[t] = counts.get(t, 0) + 1
        wb.close()
    names = [v for v in counts if not ROW_SUM_RE.search(v) and not (SUMMARY_RE.search(v) and not norm_prov(v))]
    also = _also(path, sh["sheet"], c, names[:300], vals) if len(plan) > 1 and 1 < len(names) else []
    return sh, c, sh.get("headers") or [], data_row, counts, also, [{"sheet": x["sheet"], "col": x.get("col"), "headers": x.get("headers", [])} for x in plan]


SPLIT_VERSION = "2026-12-28.2"   # 拆分逻辑有改动就改这个号，旧的拆分缓存自动失效


def _remap_ranges(ranges, rowmap, keep_from):
    """把一组单元格范围按 rowmap（旧行号 -> 新行号）搬过去；保留下来的行合成连续的小块。"""
    from openpyxl.worksheet.cell_range import CellRange
    out = []
    for cr in ranges:
        kept = sorted(rowmap[r] if r >= keep_from else r for r in range(cr.min_row, cr.max_row + 1)
                      if r < keep_from or r in rowmap)
        if not kept:
            continue
        a = b = kept[0]
        for r in kept[1:] + [None]:
            if r is not None and r == b + 1:
                b = r
                continue
            out.append(CellRange(min_col=cr.min_col, max_col=cr.max_col, min_row=a, max_row=b).coord)
            if r is not None:
                a = b = r
    return out


def _remap_conditional_formatting(ws, rowmap, keep_from):
    """删行后把条件格式的范围和公式里的行号同步过去，避免颜色标错行。"""
    from openpyxl.formatting.formatting import ConditionalFormattingList
    old = ws.conditional_formatting
    new = ConditionalFormattingList()
    ref_re = re.compile(r"(?<![A-Za-z_])(\$?[A-Z]{1,3}\$?)(\d+)(?![\d(])")

    def fix(m):
        r = int(m.group(2))
        nr = r if r < keep_from else rowmap.get(r)
        return m.group(1) + str(nr if nr else r)

    for cf in old:
        ranges = _remap_ranges(cf.sqref.ranges, rowmap, keep_from)
        if not ranges:
            continue
        for rule in cf.rules:
            if getattr(rule, "formula", None):
                rule.formula = [ref_re.sub(fix, f) for f in rule.formula]
            new.add(" ".join(ranges), rule)
    ws.conditional_formatting = new


def _remap_validations(ws, rowmap, keep_from):
    """下拉框 / 数据验证跟着行走。"""
    from openpyxl.worksheet.cell_range import MultiCellRange
    dv = ws.data_validations
    keep = []
    for v in list(dv.dataValidation):
        rs = _remap_ranges(v.sqref.ranges, rowmap, keep_from)
        if rs:
            v.sqref = MultiCellRange(" ".join(rs))
            keep.append(v)
    dv.dataValidation = keep


def _row_text(vals):
    return " ".join(str(v) for v in vals if isinstance(v, str))


def _others_named(text, wanted):
    """文字里有没有提到别的省（用于判断表头 / 标题行能不能保留）。"""
    for n in ALL_REGIONS:
        if n in text and n not in wanted and not any(n in w or w in n for w in wanted):
            return n
    return None


def _keep_rows(rows, eff, col, wanted, keep_from):
    """这一份要留下哪些行：(行号的集合, 其中数据有几行)。
    表中间的分段表头（拆分列写着「省区」的行 + 紧跟的小表头 + 上面一行标题）在这一段有本省数据时保留。"""
    keep = {rn for rn, _ in rows if eff[rn][0] in wanted}
    n_data = len(keep)
    # 分段表头：拆分列是「省区」等表头字样、且整行没有数字
    pos = {rn: i for i, (rn, _) in enumerate(rows)}
    heads = [i for i, (rn, vals) in enumerate(rows)
             if is_header_word(vals[col - 1] if col - 1 < len(vals) else None) and not _has_num(vals)]
    for k, i in enumerate(heads):
        run = [rows[i][0]]
        j = i + 1
        while j < len(rows) and _nonempty(rows[j][1]) and not _has_num(rows[j][1]) \
                and (rows[j][1][col - 1] if col - 1 < len(rows[j][1]) else None) in (None, "") and eff[rows[j][0]][0] is None:
            run.append(rows[j][0])
            j += 1
        nxt = heads[k + 1] if k + 1 < len(heads) else len(rows)
        if not any(rows[x][0] in keep for x in range(j, nxt)):
            continue                                  # 这一段没有本省数据，表头也不要
        t = i - 1
        if t >= 0 and _nonempty(rows[t][1]) and not _has_num(rows[t][1]) and rows[t][0] not in keep \
                and sum(1 for v in rows[t][1] if v not in (None, "")) <= 2 and eff[rows[t][0]][1] != "summary":
            run.insert(0, rows[t][0])                 # 段标题
        if any(_others_named(_row_text(rows[pos[r]][1]), wanted) for r in run):
            continue
        b = pos[run[0]] - 1
        if b >= 0 and not _nonempty(rows[b][1]) and rows[b][0] != keep_from and any(r in keep for r in range(keep_from, rows[b][0])):
            run.insert(0, rows[b][0])                 # 和上一段之间留一个空行
        keep.update(run)
    return keep, n_data


def _filter_rows(ws, keep_from, col, wanted, vmap, fill_down=True, count_data_only=False, ready=None):
    """删除 keep_from 行之后、不属于 wanted 省的行。ready：已经算好的 (留哪些行, 数据几行)，没给就现算。
    - 拆分列是合并单元格、或同一组只写一次省名：按所在组归属；
    - 行高、隐藏、分组层级、合并单元格、条件格式、下拉框、表格、筛选范围都跟着保留下来的行移动。
    返回本省数据行数。"""
    maxc = min(max(ws.max_column or 1, col), 200)
    merges = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in ws.merged_cells.ranges if m.max_row >= keep_from]
    merge_vals = {m: ws.cell(m[0], m[1]).value for m in merges}
    if ready is None:
        # 直接从单元格表里取值（ws.iter_rows 会给每个空位置都创建单元格，大表很慢）
        rv = {}
        for (r, c), cell in ws._cells.items():
            if r >= keep_from and c <= maxc and cell.value is not None:
                rv.setdefault(r, [None] * maxc)[c - 1] = cell.value
        empty, rows, at = [None] * maxc, [], keep_from
        for r in sorted(rv):                                          # 连着的空行只记最后一行
            if r > at:
                rows.append((r - 1, empty))
            rows.append((r, rv[r]))
            at = r + 1
        ready = _keep_rows(rows, effective_groups(rows, col, vmap.at(ws.title) if isinstance(vmap, Matcher) else vmap, _merge_top(merges, col), fill_down), col, wanted, keep_from)
    keep, n_data = ready
    for m in merges:
        ws.unmerge_cells(start_row=m[0], start_column=m[1], end_row=m[2], end_column=m[3])

    keep_rows = sorted(keep)
    # 记下保留行原来的行格式（高度 / 隐藏 / 分组）
    dims = {}
    for r in keep_rows:
        if r in ws.row_dimensions:
            d = ws.row_dimensions[r]
            dims[r] = (d.height, d.hidden, d.outlineLevel)
    rowmap = {old: keep_from + i for i, old in enumerate(keep_rows)}
    # 一次性把保留的单元格搬到新位置（逐块 delete_rows 在几万行、隔行交错时会非常慢）
    newcells = {}
    for (r, c), cell in ws._cells.items():
        if r < keep_from:
            newcells[(r, c)] = cell
        elif r in rowmap:
            nr = rowmap[r]
            cell.row = nr
            newcells[(nr, c)] = cell
    ws._cells = newcells
    # 行格式：清掉数据区旧的，再按新位置写回
    for r in [r for r in list(ws.row_dimensions.keys()) if r >= keep_from]:
        del ws.row_dimensions[r]
    for old, new in rowmap.items():
        if old in dims:
            h, hid, lvl = dims[old]
            rd = ws.row_dimensions[new]
            if h:
                rd.height = h
            rd.hidden = bool(hid)
            if lvl:
                rd.outlineLevel = lvl
    # 合并单元格：保留下来的部分重新合并；合并区第一行被删了就把值写到新的第一行
    for m in merges:
        r1, c1, r2, c2 = m
        new_rows = sorted((r if r < keep_from else rowmap[r]) for r in range(r1, r2 + 1) if r < keep_from or r in rowmap)
        runs, cur = [], []
        for r in new_rows:
            if cur and r == cur[-1] + 1:
                cur.append(r)
            else:
                if cur:
                    runs.append(cur)
                cur = [r]
        if cur:
            runs.append(cur)
        for run in runs:
            top = ws.cell(run[0], c1)
            if top.value in (None, "") and merge_vals[m] not in (None, ""):
                top.value = merge_vals[m]
            if len(run) > 1 or c2 > c1:
                try:
                    ws.merge_cells(start_row=run[0], start_column=c1, end_row=run[-1], end_column=c2)
                except Exception:
                    pass
    new_last = keep_from + len(keep_rows) - 1
    # 超链接：openpyxl 删行时不会更新链接的位置，按单元格新位置改过来
    for c in list(ws._cells.values()):
        hl = getattr(c, "_hyperlink", None)
        if hl is not None:
            hl.ref = c.coordinate
    for fn in (_remap_conditional_formatting, _remap_validations):
        try:
            fn(ws, rowmap, keep_from)
        except Exception:
            if fn is _remap_conditional_formatting:
                ws.conditional_formatting = type(ws.conditional_formatting)()   # 实在调不了就去掉，避免标错颜色
            else:
                ws.data_validations.dataValidation = []
    # 表格（Ctrl+T 的那种）和筛选：范围收到新的最后一行
    from openpyxl.utils.cell import range_boundaries, get_column_letter
    for name in list(ws.tables.keys()):
        t = ws.tables[name]
        try:
            c1, r1, c2, r2 = range_boundaries(t.ref)
            if r2 >= keep_from:
                r2n = max(r1 + 1, min(new_last, max([rowmap[r] for r in rowmap if r <= r2] or [r1 + 1])))
                t.ref = f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{r2n}"
                if t.autoFilter is not None:
                    t.autoFilter.ref = t.ref
        except Exception:
            del ws.tables[name]
    if ws.auto_filter and ws.auto_filter.ref:
        try:
            c1, r1, c2, r2 = range_boundaries(ws.auto_filter.ref)
            r1 = r1 if r1 < keep_from else rowmap.get(r1)          # 筛选的表头挪了位置就跟着走，不在了就不要筛选
            ws.auto_filter.ref = f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{max(r1, new_last)}" if r1 else None
        except Exception:
            ws.auto_filter.ref = None
    openview.unhide(ws, keep_from)
    openview.start(ws, lambda r: r if r < keep_from else keep_from - 1 + bisect.bisect_right(keep_rows, r))
    return n_data if count_data_only else len(keep_rows)


def _strip_risky(wb, split_sheets):
    """去掉可能带出全表数据的东西：透视表（缓存里有整张源数据）、图表（缓存里有原始数值）、外部链接、
    指向已删工作表的名称；拆分的表上图片位置会错乱，一并去掉。返回去掉了什么。"""
    removed = set()
    for ws in wb.worksheets:
        if getattr(ws, "_pivots", None):
            ws._pivots = []
            removed.add("透视表")
        if getattr(ws, "_charts", None):
            ws._charts = []
            removed.add("图表")
        if ws.title in split_sheets and getattr(ws, "_images", None):
            ws._images = []
            removed.add("图片")
        if ws.title in split_sheets and getattr(ws, "_print_area", None):
            ws._print_area = None
    if getattr(wb, "_external_links", None):
        wb._external_links = []
        removed.add("外部链接")
    titles = {ws.title for ws in wb.worksheets}
    sheet_ref = re.compile(r"(?:'((?:[^']|'')+)'|([^\s'!,()=+\-*/&<>^]+))!")

    def bad(val):
        val = val or ""
        if "#REF!" in val or "[" in val:
            return True
        return any((a.replace("''", "'") if a else b) not in titles for a, b in sheet_ref.findall(val))
    try:
        for name in list(wb.defined_names.keys()):
            if bad(wb.defined_names[name].attr_text):
                del wb.defined_names[name]
        for ws in wb.worksheets:
            for name in list(ws.defined_names.keys()):
                if bad(ws.defined_names[name].attr_text):
                    del ws.defined_names[name]
    except Exception:
        pass
    return sorted(removed)


ORG_TAIL = re.compile(r"^(市|地区|省区|区|大区|片区)?(分公司|公司|办事处|分部|团队|组|部)?$")


def _place_prefix(v, vmap):
    """只是名字以地名开头的（「苏州银行」「杭州小笼包店」这类客户名）：地名是它名字的一部分，不等于这一行归那个地区。
    「苏州分公司」「杭州市」这种说的就是地区，不算。"""
    raw = str(v).strip()
    if isinstance(vmap, Matcher) and (raw in vmap.vmap or _nkey(raw) in vmap.index):
        return False
    m = CITY_PREFIX.match(raw)
    return bool(m) and norm_prov(raw) is None and not SUB_RE.match(raw) and not ORG_TAIL.match(raw[m.end():])


def verify_split(out, specs, wanted, vmap):
    """拆完再打开检查一遍：
    - 拆分列（整列，包括表头区）出现别的省 -> 文件作废；
    - 其他列里有单元格正好是别的对象名 -> 提醒你确认（可能是拆分列选错了）；
    - 只是以别处地名开头的（客户名常这样）偶尔出现不算，同一列里占到三成才提醒。"""
    problems, warns = [], []
    wb = tables.open_book(out)
    try:
        for sheet, data_row, col in specs:
            if sheet not in wb.sheetnames:
                continue
            ws = wb[sheet]
            loose, filled = {}, {}
            own = vmap.at(sheet) if isinstance(vmap, Matcher) else vmap
            for rn, vals in enumerate(ws.iter_rows(min_row=1, max_col=min(200, max(col, ws.max_column or col)), values_only=True), 1):
                v = vals[col - 1] if col - 1 < len(vals) else None
                p = resolve(v, own)
                if p and p != IGNORE and p not in wanted and not SUB_RE.match(str(v)):
                    problems.append(f"「{sheet}」第 {rn} 行是 {p} 的")
                    break
                if isinstance(own, Linked) and rn >= data_row and own.unsure(v):
                    problems.append(f"「{sheet}」第 {rn} 行的「{str(v).strip()[:20]}」说不准归谁")
                    break
                if rn >= data_row and len(warns) < 3:
                    for ci, cv in enumerate(vals):
                        if ci != col - 1 and isinstance(cv, str) and cv.strip():
                            filled[ci] = filled.get(ci, 0) + 1
                            q = resolve(cv, vmap) if isinstance(vmap, Matcher) else norm_prov(cv)
                            same_kind = not isinstance(vmap, Matcher) or \
                                {vmap.dim(q)} == {vmap.dim(w) for w in wanted}
                            if q and q != IGNORE and q not in wanted and same_kind and not is_header_word(cv):
                                if _place_prefix(cv, vmap):
                                    loose.setdefault(ci, []).append((rn, cv.strip()))
                                    continue
                                warns.append(f"「{sheet}」第 {rn} 行第 {ci + 1} 列写着「{cv.strip()}」")
                                break
            for ci, hits in loose.items():
                if len(hits) >= 3 and len(hits) >= filled[ci] * 0.3:
                    warns.append(f"「{sheet}」第 {ci + 1} 列有 {len(hits)} 行像是别处的，比如第 {hits[0][0]} 行「{hits[0][1]}」")
    finally:
        wb.close()
    return {"ok": not problems, "problems": problems, "warns": warns}


def _part_of(z):
    """工作表名 -> 它在文件里的位置。"""
    import xml.etree.ElementTree as ET
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    to = {r.get("Id"): r.get("Target") or "" for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sh in ET.fromstring(z.read("xl/workbook.xml")).iter():
        if sh.tag.endswith("}sheet"):
            t = to.get(sh.get(rel), "").lstrip("/")
            out[sh.get("name")] = t if t.startswith("xl/") else "xl/" + t
    return out


_ROW = re.compile(rb"<(?:\w+:)?row\b(?:[^>]*?\sr=[\"'](\d+)[\"'])?[^>]*?(?:/>|>.*?</(?:\w+:)?row>)", re.S)
_FULL = re.compile(rb"<(?:\w+:)?(?:v|is|f)[\s/>]")          # 这一行里有内容（不只是格式）
_ROW_OPEN = re.compile(rb"<(?:\w+:)?row[\s/>]")


MANY_BLANK = 2000          # 连着这么多空行就不带了：多半是整列设过格式，范围被拉到第一百多万行，打开一次要占一两个 GB


def _thin(path, outs):
    """大表先瘦身：一份只留自己的行，别人的行不带进来，后面打开时又快又省内存。行号不变，格式和合并都不动。
    outs：[(输出文件, {工作表名: (从第几行开始, 留哪些行)})]，没写到的工作表清空（后面本来就要删掉）。行上没写行号的不敢动，报错退回老办法。"""
    import zipfile
    with zipfile.ZipFile(path) as z:
        sheets = {part: name for name, part in _part_of(z).items()}
        dst = [zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED, compresslevel=1) for o, _ in outs]
        try:
            for it in z.infolist():
                name = sheets.get(it.filename)
                if name is None:
                    raw = z.read(it)
                    for d in dst:
                        d.writestr(it.filename, raw)
                    continue
                rules = [r.get(name, (1, ())) for _, r in outs]
                bufs, blank, end, full = [[] for _ in outs], [], 0, 0      # end：这一段空行到第几行；full：上一个有内容的是第几行

                def flush():
                    if end - full <= MANY_BLANK:                           # 表格末尾留着给人填的几行空格子照样带上
                        for r, b in blank:
                            for x, (frm, keep) in zip(bufs, rules):
                                if r < frm or r in keep:
                                    x.append(b)
                    blank.clear()

                def put(b):
                    if b:
                        for x in bufs:
                            x.append(b)
                with z.open(it) as fh:
                    left = b""
                    while True:
                        more = fh.read(1 << 20)
                        left, at = left + more, 0
                        for m in _ROW.finditer(left):
                            if m[1] is None:
                                raise ValueError("行上没有行号")
                            r, gap = int(m[1]), left[at:m.start()]
                            at = m.end()
                            if gap:
                                flush()
                                put(gap)
                            if not _FULL.search(m[0]):
                                end = r
                                if r - full <= MANY_BLANK:
                                    blank.append((r, m[0]))
                                continue
                            flush()
                            full = end = r
                            for x, (frm, keep) in zip(bufs, rules):
                                if r < frm or r in keep:
                                    x.append(m[0])
                        left = left[at:]
                        if not more:
                            flush()
                            put(left)
                            break
                        s = _ROW_OPEN.search(left)                      # 一行读到一半：留着和下一块接起来
                        cut = s.start() if s else max(left.rfind(b"<"), 0)
                        if cut:
                            flush()
                            put(left[:cut])
                        left = left[cut:]
                for d, x in zip(dst, bufs):
                    d.writestr(it.filename, b"".join(x))
        finally:
            for d in dst:
                d.close()


def open_full(path, **kw):
    """整张打开（要改内容、留格式时用），不要自己调 load_workbook。后面拖着成千上万行空格子的先去掉，不然几十 KB 的表也能吃掉一两个 GB。"""
    import io
    import zipfile
    import openpyxl
    try:
        with zipfile.ZipFile(path) as z:
            names = _part_of(z)
            far = lambda p: max([int(n) for n in re.findall(rb"<(?:\w+:)?row\b[^>]*?\sr=[\"'](\d+)", z.read(p)[-60000:])] or [0]) > 5000
            fat = any(z.getinfo(p).file_size > 5_000_000 or far(p) for p in names.values())
        if fat:
            buf = io.BytesIO()
            _thin(path, [(buf, {n: (1 << 30, ()) for n in names})])
            buf.seek(0)
            return openpyxl.load_workbook(buf, **kw)
    except (ValueError, KeyError, zipfile.BadZipFile):                    # 写法特别的不瘦身，照常打开
        pass
    return openpyxl.load_workbook(path, **kw)


def _plan_rows(read, specs, wants):
    """每一份在每张表里要留哪些行：{份名: {表名: (留哪些行, 数据几行)}}，和要多带的行（合并单元格第一行的字要用）。
    read 是分析时已经读出来的 {表名: (每行的值, 每行归谁, 合并单元格)}，不用再读一遍原表。"""
    out, more = {n: {} for n in wants}, {n: {} for n in wants}
    for sheet, frm, col in specs:
        rows, eff, merges = read[sheet]
        for name, wanted in wants.items():
            keep, _ = out[name][sheet] = _keep_rows(rows, eff, col, wanted, frm)
            more[name][sheet] = {m[0] for m in merges if any(r in keep for r in range(m[0], m[2] + 1))}
    return out, more


def _make_group(path, out, keep, split_specs, wanted, vmap, fills=None, ready=None):
    """生成某一份的文件。ready：{表名: (留哪些行, 数据几行)}，已经算好的就不再算。返回 (文件, 本省行数, 去掉的对象, 复核结果)。"""
    fills, ready = fills or {}, ready or {}
    wb = open_full(path, data_only=True)
    for ws in list(wb.worksheets):
        if ws.title not in keep or ws.sheet_state != "visible":
            wb.remove(ws)
    if not wb.worksheets:
        wb.close()
        return None, 0, [], {"ok": True, "problems": [], "warns": []}
    kept_total = 0
    split_names = {sh for sh, _, _ in split_specs if sh in keep}
    for sheet, data_row, col in split_specs:
        if sheet in keep:
            kept_total += _filter_rows(wb[sheet], data_row, col, wanted, vmap, fills.get(sheet, True), count_data_only=True, ready=ready.get(sheet))
    removed = _strip_risky(wb, split_names)
    for ws in wb.worksheets:
        if ws.title not in split_names:                    # 拆过的在拆的时候就调好了
            openview.start(ws)
    openview.tabs(wb)
    wb.save(out)
    wb.close()
    ver = verify_split(out, [x for x in split_specs if x[0] in keep], wanted, vmap)
    if not ver["ok"]:
        try:
            os.remove(out)             # 复核发现别人的数据：文件作废，绝不附上
        except OSError:
            pass
        return None, kept_total, removed, ver
    return out, kept_total, removed, ver


BIG = 400_000              # 大过这么多字节的表：放到单独的低优先级进程里拆，拆完就把内存还给电脑
AT_ONCE = 8                # 瘦身时一次写几份


def split_excel(path, groups_cfg, out_dir, only=None, opts=None):
    """按省区拆分。返回 by_group / notes / other_groups / check（拆分检查数据）。"""
    return osutil.aside(_split_excel, path, groups_cfg, out_dir, only, opts, when=os.path.getsize(path) > BIG)


def _make_all(path, jobs, out_dir, read):
    """逐份生成。一次只有一份在内存里，而且只装它自己的行：表再大，占的内存也就是最大的那一份。"""
    outs, held = {}, {}
    specs = jobs[0][1][3] if jobs else []
    taught = [x for x in specs if x[0] in jobs[0][1][5].links]              # 靠学来的对应关系拆的表：留哪些行在分析时就定了（有冲突的已经剔掉）
    if taught:
        held = _plan_rows(read, taught, {n: a[4] for n, a in jobs})[0]
    if len(jobs) > 1 and os.path.getsize(path) > BIG // 4:
        tmp = tempfile.mkdtemp(prefix=".瘦身", dir=out_dir)
        try:
            ready, more = _plan_rows(read, specs, {n: a[4] for n, a in jobs})
            for i in range(0, len(jobs), AT_ONCE):
                part = [(n, a, os.path.join(tmp, f"{i + k}{os.path.splitext(path)[1]}")) for k, (n, a) in enumerate(jobs[i:i + AT_ONCE])]
                frm = {sh: r for sh, r, _ in specs}
                _thin(path, [(f, {sh: (frm[sh], ready[n][sh][0] | more[n][sh]) if sh in frm else (1 << 30, ()) for sh in a[2]}) for n, a, f in part])
                for n, a, f in part:
                    outs[n] = _make_group(f, *a[1:], ready=ready[n])
                    os.remove(f)
        except Exception as e:                                           # 少见的文件结构：退回一份一份整张读的老办法，慢一点但照样能拆
            from . import engine
            engine.log(f"拆表换成老办法 {os.path.basename(path)}：{type(e).__name__} {e}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    for n, a in jobs:
        if n not in outs:
            outs[n] = _make_group(*a, ready=held.get(n))
    return outs


def _col_letter(c):
    from openpyxl.utils import get_column_letter
    return get_column_letter(c)


def via_words(s):
    """靠对应关系拆的表，说清楚怎么认的、哪些没把握。"""
    v, who = s["via"], s["via"]["who"] or "归谁"
    out = [f"工作表「{s['sheet']}」没写{who}，按「{v['by']}」找到对应的人来拆（对应关系来自「{'」「'.join(v['from'])}」）。"]
    say = lambda d: "、".join(f"{k}（{'、'.join(p)}）" for k, p in list(d.items())[:5]) + (f" 等 {len(d)} 个" if len(d) > 5 else "")
    if v["multi"]:
        out.append(f"工作表「{s['sheet']}」里这些对应好几位，没有发给任何人，请指定归谁：{say(v['multi'])}。")
    if v["clash"]:
        out.append(f"工作表「{s['sheet']}」里这些行写着另一位，和对应关系不一致，没有发给任何人：{say(v['clash'])}。")
    left = sorted((k for k in s["unknown"] if k not in v["multi"] and k not in v["clash"]), key=lambda k: norm_prov(k) is None)
    if left:
        out.append(f"工作表「{s['sheet']}」里这些没找到归谁，没有发给任何人：{'、'.join(left[:8])}{f' 等 {len(left)} 个' if len(left) > 8 else ''}。")
    return out


def _split_excel(path, groups_cfg, out_dir, only=None, opts=None):
    os.makedirs(out_dir, exist_ok=True)
    opts = opts or {}
    vmap = opts.get("value_map") or {}
    base = os.path.basename(path)
    ext = os.path.splitext(path)[1].lower()
    result = {"by_group": {}, "notes": [], "other_groups": {}, "check": None}
    if ext not in (".xlsx", ".xlsm"):
        result["notes"].append(f"{base}：格式 {ext} 暂不支持自动拆分。")
        return result
    matcher = Matcher(groups_cfg, vmap)
    vmap = matcher
    tmap = {t["name"]: {t["name"]} for t in groups_cfg}
    mine = set(tmap)
    read = {}
    plan = analyze_workbook(path, opts, mine, matcher, prefer=opts.get("prefer_cols"), read=read)
    matcher.links = {s["sheet"]: s["link"] for s in plan if s.get("link")}
    # 这次是按哪类对象拆的（地区/分组 还是 个人）：只列出这一类，别把几十个人都列成「0 行」
    active = {matcher.kind(k) for s in plan if not s.get("hidden") and s.get("mode") == "split"
              for k, n in s.get("counts", {}).items() if k in mine and n} or {"group"}
    result["kinds"] = sorted(active)

    # 拆分检查数据
    sheets = []
    unknown_all = {}
    for s in plan:
        if s.get("hidden"):
            sheets.append({"sheet": s["sheet"], "hidden": True, "mode": "drop"})
            continue
        per = {p: sum(n for k, n in s["counts"].items() if k in tmap[p]) for p in tmap if matcher.kind(p) in active}
        per = {p: n for p, n in per.items() if n or matcher.kind(p) == "group"}   # 按人拆时不列 0 行的人
        other = {k: n for k, n in s["counts"].items() if k not in mine and k != IGNORE}
        for k, n in other.items():
            result["other_groups"][k] = result["other_groups"].get(k, 0) + n
        for k, n in s["unknown"].items():
            unknown_all[k] = unknown_all.get(k, 0) + n
        sheets.append({"sheet": s["sheet"], "hidden": False, "mode": s["mode"], "col": s["col"], "auto_col": s["auto_col"],
                       "col_name": s["col_name"], "headers": s["headers"], "header_row": s["header_row"],
                       "total": s["total"], "mine": per, "other": other, "ignored": s["counts"].get(IGNORE, 0),
                       "unknown": s["unknown"], "unknown_at": s.get("unknown_at") or {}, "said": s.get("said") or {}, "blank": s["blank"], "summary": s.get("summary", 0),
                       "anomalies": s.get("anomalies", []), "hidden_rows": s.get("hidden_rows", 0),
                       "filled": s.get("filled", 0), "merged": s.get("merged", 0), "nolabel": s.get("nolabel", 0), "fill_down": s.get("fill_down", True),
                       "uncomputed": s.get("uncomputed", 0), "horizontal": s.get("horizontal", False), "via": s.get("via"), "people": s.get("people")})
    result["check"] = {"file": base, "sheets": sheets, "unknown": unknown_all}

    split_sheets = [s for s in plan if not s.get("hidden") and s["mode"] == "split" and s["col"]]
    all_sheets = [s for s in plan if not s.get("hidden") and s["mode"] == "all"]
    if not split_sheets and not all_sheets:
        result["notes"].append(f"{base}：没有可以拆分的表（找不到拆分列），请在「拆分检查」里指定按哪一列拆，或选择整表发送。")
        return result
    for s in plan:
        if s.get("hidden"):
            result["notes"].append(f"{base}：隐藏表「{s['sheet']}」已删除（常含不该给别人看的数据）。")
        elif s["mode"] == "drop" and not s["col"]:
            result["notes"].append(f"{base}：工作表「{s['sheet']}」找不到拆分列，默认不附，请在「拆分检查」里确认。")
        elif s.get("via") and s["mode"] == "split":
            result["notes"] += [f"{base}：{x}" for x in via_words(s)]
        elif s.get("named"):
            result["notes"].append(f"{base}：工作表「{s['sheet']}」的 {s['named']}写着名字（没有列名），按它拆。")
        elif s["mode"] == "split" and s["unknown"]:
            n = sum(s["unknown"].values())
            result["notes"].append(f"{base}：工作表「{s['sheet']}」有 {n} 行认不出归谁，暂不发给任何人，请在「拆分检查」里处理。")

    stem = os.path.splitext(base)[0]
    stem = re.sub(r"\s*-?\s*拆分版\s*", "", stem).strip(" -_") or stem
    jobs, used = [], set()
    for pname, wanted in tmap.items():
        if only and pname not in only:
            continue
        if matcher.kind(pname) not in active:
            continue
        if matcher.kind(pname) == "person" and not any(s["counts"].get(pname) for s in split_sheets):
            continue
        rows_here = sum(sum(n for k, n in s["counts"].items() if k in wanted) for s in split_sheets)
        if rows_here == 0 and not all_sheets:
            result["by_group"][pname] = {"file": None, "rows": 0}
            continue
        keep = {s["sheet"] for s in split_sheets if sum(n for k, n in s["counts"].items() if k in wanted)} | \
               {s["sheet"] for s in all_sheets}
        specs = [(s["sheet"], s["data_row"], s["col"]) for s in split_sheets]
        fills = {s["sheet"]: s.get("fill_down", True) for s in split_sheets}
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", pname).strip("._") or "未命名"
        while safe.lower() in used:                        # 「A/B」和「A_B」不能写进同一个文件
            safe += "_2"
        used.add(safe.lower())
        out = os.path.join(out_dir, f"{stem}-{safe}{os.path.splitext(path)[1]}")
        jobs.append((pname, (path, out, keep, specs, wanted, vmap, fills)))
    outs = _make_all(path, jobs, out_dir, read)
    removed_all = set()
    for pname, (f, n, removed, ver) in outs.items():
        removed_all |= set(removed)
        expect = sum(sum(c for k, c in s["counts"].items() if k in tmap[pname]) for s in split_sheets)
        item = {"file": f, "rows": n}
        if not ver["ok"]:
            item["blocked"] = ver["problems"]
            result["notes"].append(f"{base}：{pname} 的拆分文件复核时发现别人的数据（{'；'.join(ver['problems'][:3])}），已作废，不会附上。请检查拆分列设置。")
        elif ver.get("warns"):
            item["warns"] = ver["warns"]
            result["notes"].append(f"{base}：{pname} 的文件里其他列出现了别的对象名（{'；'.join(ver['warns'])}），请确认拆分列选对了。")
        if ver["ok"] and n != expect:
            item["mismatch"] = [n, expect]
            result["notes"].append(f"{base}：{pname} 拆出 {n} 行，和统计的 {expect} 行对不上，请预览确认。")
        if f and opts.get("rows"):                         # 正文里的表：回头从原来的 HTML 里挑这几行（见 bodytable）
            item["kept"] = {s["sheet"]: None for s in all_sheets}
            for s in split_sheets:
                keep, k = _plan_rows(read, [(s["sheet"], s["data_row"], s["col"])], {pname: tmap[pname]})[0][pname][s["sheet"]]
                if k:
                    item["kept"][s["sheet"]] = list(range(1, s["data_row"])) + sorted(keep)
        result["by_group"][pname] = item
    if removed_all:
        result["notes"].append(f"{base}：为防止带出别人的数据，拆分文件里去掉了{'、'.join(sorted(removed_all))}（单元格里的数值都保留）。")
    for s in split_sheets:
        if s.get("filled"):
            result["notes"].append(f"{base}：工作表「{s['sheet']}」有 {s['filled']} 行拆分列空着，按同组上一行归属（这类表同一组只写一次）。")
    for s in plan:
        if not s.get("hidden") and s.get("uncomputed") and s["mode"] != "drop":
            result["notes"].append(f"{base}：工作表「{s['sheet']}」有 {s['uncomputed']} 个公式没有计算结果（文件可能是系统导出的），拆出来这些格子会是空的。用 Excel 打开原件保存一次后重新拆分即可。")
        if s.get("horizontal") and s["mode"] == "drop":
            result["notes"].append(f"{base}：工作表「{s['sheet']}」是横着排的（每个地区一列），不能按行拆，默认不附。")
    result["version"] = SPLIT_VERSION
    return result
