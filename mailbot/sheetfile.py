"""表格文件的统一入口：不管扩展名写的是什么，按文件里实际的内容认，都变成 .xlsx 给后面用。

系统导出的「.xls」常常其实是网页、文字或老式的 XML；也有把 .xls 直接改名成 .xlsx 的；WPS 的 .et 和旧版 .xls 是同一种格式。
以前只看扩展名，这些都会失败，让人自己用 Excel 另存一遍。别的模块不要再自己判断扩展名。
"""
import os
import re
import shutil
import zipfile
from html.parser import HTMLParser

from . import markup, osutil, reason

openpyxl = osutil.lazy("openpyxl")

NEW = (".xlsx", ".xlsm")
EXT = NEW + (".xls", ".et", ".csv")
UNZIP_MAX, UNZIP_SIZE = 30, 200_000_000      # 压缩包最多取几张表、展开后最多多大


def is_table(name):
    return str(name).lower().endswith(EXT)


def kind(path):
    """实际是什么：xlsx（zip）、xls（旧版）、html、xml（Excel 2003 的 XML 表格）、text。"""
    with open(path, "rb") as f:
        head = f.read(4096)
    if head[:2] == b"PK":
        return "xlsx"
    if head[:4] == b"\xd0\xcf\x11\xe0" or head[:2] == b"\x09\x08":
        return "xls"
    t = head
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        t = head.decode("utf-16", "ignore").encode("utf-8")
    t = t.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if t.startswith(b"<?xml") and b"office:spreadsheet" in t:
        return "xml"
    if t.startswith((b"<html", b"<!doctype", b"<table", b"<?xml", b"<meta", b"<head", b"<style")) or b"<table" in t:
        return "html"
    return "text" if b"\0" not in head or head[:2] in (b"\xff\xfe", b"\xfe\xff") else ""


def as_xlsx(path, out_dir):
    """变成能拆、能看的 .xlsx，返回路径；本来就是的原样返回。转不了抛出写明原因的错误。"""
    from . import forward
    low = path.lower()
    try:
        k = kind(path)
    except OSError as e:
        raise ValueError(reason.why(e)) from e
    if low.endswith(NEW) and k in ("xlsx", ""):
        return path
    if not os.path.getsize(path):
        raise ValueError(reason.of_file(path, ValueError("empty")))
    if k == "xls":
        with open(path, "rb") as f:
            if "EncryptedPackage".encode("utf-16-le") in f.read(3_000_000):
                raise ValueError(reason.of_file(path, ValueError("encrypted")))
        out = forward.xls_to_xlsx(path, out_dir)
        if not out:
            raise ValueError("这台电脑少装了读旧版 .xls 的部件，重新运行一次启动文件会自动装上")
        return out
    if k == "text":
        with open(path, "rb") as f:
            if not low.endswith(".csv") and not re.search(rb"[\t,;|]", f.read(4096).replace(b"\0", b"")):      # 一堆连在一起的字，不是表
                raise ValueError("认不出这个文件的格式，可能没传完整。用 Excel 打开后另存为 .xlsx 再试")
        return forward.csv_to_xlsx(path, out_dir)
    if k in ("html", "xml", "xlsx"):
        out = forward._made(path, out_dir)
        if forward._fresh(path, out):
            return out
        os.makedirs(out_dir, exist_ok=True)
        if k == "xlsx":                                            # 新格式，名字却写成 .xls
            shutil.copyfile(path, out + ".tmp.xlsx")
            osutil.replace(out + ".tmp.xlsx", out)
            return forward._mark(path, out)
        books = _html(path) if k == "html" else _xml(path)
        if not books:
            raise ValueError("这个文件其实是网页，里面没有表格")
        return forward._save_new(_book(books), out, path)
    raise ValueError(reason.of_file(path, ValueError("认不出这个文件的格式。用 Excel 打开后另存为 .xlsx 再试")))


def how(path):
    """转成 .xlsx 时怎么跟人说：这个文件原来是什么。"""
    k, low = kind(path), path.lower()
    if k == "html":
        return "其实是网页（有些系统导出来就是这样），已自动转成 .xlsx 再拆分"
    if k == "xml":
        return "是老式的 XML 表格，已自动转成 .xlsx 再拆分"
    if k == "text":
        return "是 CSV，已转成 .xlsx 再拆分" if low.endswith(".csv") else "其实是文字格式，已自动转成 .xlsx 再拆分"
    if k == "xlsx":
        return "其实是新版格式，已按 .xlsx 拆分"
    return f"是{'WPS 的 .et' if low.endswith('.et') else '旧版 .xls'}，已自动转成 .xlsx 再拆分（保留了原来的字体、颜色、边框、合并单元格和列宽）"


# ---------------- 网页、老式 XML → 表格 ----------------
def decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    m = re.search(rb"(?:charset|encoding)\s*=\s*[\"']?([\w-]+)", raw[:4096], re.I)
    said = m.group(1).decode().lower() if m else ""
    for enc in ("utf-8-sig", {"gb2312": "gb18030", "gbk": "gb18030"}.get(said, said) or "gb18030", "gb18030"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


class _Tables(HTMLParser):
    """网页里的表格：[(行, [(行, 列, 占几行, 占几列)])]。合并的格子要认，不然后面的列会错位。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.done, self.open, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "title"):
            self.skip += 1
        elif tag == "table":
            self.open.append({"rows": {}, "r": -1, "c": 0, "cell": None, "merge": [], "held": set()})
        elif not self.open:
            return
        elif tag == "tr":
            self._cell()
            t = self.open[-1]
            t["r"], t["c"] = t["r"] + 1, 0
        elif tag in ("td", "th"):
            self._cell()
            t, d = self.open[-1], dict(attrs)
            n = lambda k: min(int(d[k]), 1000) if str(d.get(k) or "").isdigit() and int(d[k]) > 0 else 1
            t["r"] = max(t["r"], 0)
            while (t["r"], t["c"]) in t["held"]:
                t["c"] += 1
            t["cell"], t["span"], t["as_text"] = [], (n("rowspan"), n("colspan")), "@" in (d.get("style") or "")
        elif tag == "br" and self.open[-1]["cell"] is not None:
            self.open[-1]["cell"].append("\n")

    def _cell(self):
        t = self.open[-1]
        if t["cell"] is None:
            return
        v = re.sub(r"[ \t\r\f\v\xa0]*\n[ \t\r\f\v\xa0]*", "\n", re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(t["cell"]))).strip()
        (h, w), r, c = t["span"], t["r"], t["c"]
        if v:
            t["rows"].setdefault(r, {})[c] = v if t["as_text"] else _value(v)
        if h > 1 or w > 1:
            t["merge"].append((r, c, h, w))
            t["held"] |= {(r + i, c + j) for i in range(h) for j in range(w)}
        t["c"], t["cell"] = c + w, None

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skip = max(0, self.skip - 1)
        elif self.open and tag in ("td", "th", "tr"):
            self._cell()
        elif self.open and tag == "table":
            self._cell()
            t = self.open.pop()
            if t["rows"]:
                self.done.append((t["rows"], t["merge"]))

    def handle_data(self, s):
        if not self.skip and self.open and self.open[-1]["cell"] is not None:
            self.open[-1]["cell"].append(re.sub(r"\s+", " ", s))


def _value(v):
    from .forward import as_number
    return as_number(v)


def _html(path):
    with open(path, "rb") as f:
        src = decode(f.read())
    p = _Tables()
    p.feed(markup.bare(src))
    p.close()
    while p.open:                                                   # 少写了结束标签的
        p.handle_endtag("table")
    names = re.findall(r"(?is)<x:Name>(.*?)</x:Name>", src)
    return [(names[i] if len(names) == len(p.done) else f"Sheet{i + 1}", *t) for i, t in enumerate(p.done)]


def _xml(path):
    import xml.etree.ElementTree as ET
    ns = "{urn:schemas-microsoft-com:office:spreadsheet}"
    out = []
    for n, ws in enumerate(ET.parse(path).getroot().iter(ns + "Worksheet")):
        rows, merge, r = {}, [], -1
        for row in ws.iter(ns + "Row"):
            r = int(row.get(ns + "Index") or r + 2) - 1
            c = -1
            for cell in row.findall(ns + "Cell"):
                c = int(cell.get(ns + "Index") or c + 2) - 1
                d = cell.find(ns + "Data")
                v = "".join(d.itertext()).strip() if d is not None else ""
                if v:
                    t = d.get(ns + "Type")
                    rows.setdefault(r, {})[c] = _value(v) if t == "Number" else _date(v) if t == "DateTime" else v
                w, h = int(cell.get(ns + "MergeAcross") or 0) + 1, int(cell.get(ns + "MergeDown") or 0) + 1
                if h > 1 or w > 1:
                    merge.append((r, c, h, w))
                c += w - 1
        if rows:
            out.append((ws.get(ns + "Name") or f"Sheet{n + 1}", rows, merge))
    return out


def _date(v):
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(v.split(".")[0])
    except ValueError:
        return v


def _book(books):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    used = set()
    for name, rows, merge in books:
        t = base = re.sub(r"[\[\]:*?/\\]", " ", name).strip()[:28] or "Sheet"
        i = 1
        while t.lower() in used:
            i += 1
            t = f"{base}{i}"
        used.add(t.lower())
        ws = wb.create_sheet(t)
        for r, cells in rows.items():
            for c, v in cells.items():
                x = ws.cell(r + 1, c + 1)
                x.value = v
                if isinstance(v, str) and v[:1] == "=":              # 网页里写的是字，不是公式
                    x.data_type = "s"
        for r, c, h, w in merge:
            ws.merge_cells(start_row=r + 1, end_row=r + h, start_column=c + 1, end_column=c + w)
    return wb


# ---------------- 压缩包 ----------------
def unzip(path, out_dir):
    """把压缩包里的表格取出来：([路径], [没取的文件名], 没取成的原因)。只取表格；别的文件里可能有大家的数据，留给人自己看。"""
    got, rest = [], []
    if not path.lower().endswith(".zip"):
        return got, rest, "这种压缩包打不开，只能自动取 .zip 里的表格"
    try:
        with zipfile.ZipFile(path) as z:
            size = 0
            for x in z.infolist():
                name = x.filename
                if not x.flag_bits & 0x800:                         # Windows 打的包，中文名是按 GBK 存的
                    try:
                        name = name.encode("cp437").decode("gb18030")
                    except (UnicodeEncodeError, UnicodeDecodeError):
                        pass
                base = os.path.basename(name.replace("\\", "/"))
                if x.is_dir() or not base or base.startswith((".", "~$")) or "__MACOSX" in name:
                    continue
                if not is_table(base):
                    rest.append(base)
                    continue
                if x.flag_bits & 1:
                    return [], rest, "压缩包加了密码。请解压后再发，或者自己解压出来手动拆"
                size += x.file_size
                if len(got) >= UNZIP_MAX or size > UNZIP_SIZE:
                    return got, rest + [base], f"里面的表太多或太大，只取了前 {len(got)} 张"
                os.makedirs(out_dir, exist_ok=True)
                base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", base)
                stem, ext = os.path.splitext(base)
                i, out = 1, os.path.join(out_dir, base)
                while out in got:                                   # 不同文件夹里的同名文件
                    i += 1
                    out = os.path.join(out_dir, f"{stem}({i}){ext}")
                with z.open(x) as a, open(out + ".tmp", "wb") as b:
                    shutil.copyfileobj(a, b)
                osutil.replace(out + ".tmp", out)
                got.append(out)
        return got, rest, "" if got else "里面没有表格"
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError) as e:
        return [], rest, "压缩包打不开，可能没传完整" if isinstance(e, (zipfile.BadZipFile, EOFError)) else "压缩包的格式打不开，请解压后再发"
