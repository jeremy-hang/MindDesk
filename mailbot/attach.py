"""AI 助理对话框里上传的附件：把内容转成文字交给 AI 看（只读）。

- 表格（xlsx / xls / csv）：按行转成文字，跳过发件人隐藏的行；
- 图片（截图、照片）：用系统自带的文字识别（Mac 的 Vision、Windows 的 OCR）认出文字，按行排好；不联网，不需要模型支持看图；
- PDF：Mac 用系统自带的 PDFKit，Windows 用 pypdf；
- Word（docx）、网页、纯文本：自己解析；老的 doc / rtf 只有 Mac 能读。
文件存在 data/outgoing/<id>/（和「写邮件」的附件同一个地方），所以助理写好的邮件可以直接带上这些附件。
"""
import os
import re
import subprocess
import zipfile

from . import engine, newmail, osutil

MAX_CHARS = 12000
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".heic", ".gif", ".bmp", ".tif", ".tiff", ".webp")
TABLE_EXT = (".xlsx", ".xlsm", ".xls", ".csv")

_OCR_JS = r"""
ObjC.import('Vision');ObjC.import('Foundation');
function run(argv){
  const req=$.VNRecognizeTextRequest.alloc.init;
  req.recognitionLevel=0; req.usesLanguageCorrection=true;
  req.recognitionLanguages=$(['zh-Hans','en-US']);
  const h=$.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(argv[0]),$({}));
  if(!h.performRequestsError($([req]),Ref()))return '';
  const res=req.results,out=[];
  for(let i=0;i<res.count;i++){const o=res.objectAtIndex(i),b=o.boundingBox;
    out.push([(1-b.origin.y-b.size.height).toFixed(4),b.origin.x.toFixed(4),ObjC.unwrap(o.topCandidates(1).objectAtIndex(0).string)].join('\t'))}
  return out.join('\n');
}
"""

_PDF_JS = r"""
ObjC.import('PDFKit');ObjC.import('Foundation');
function run(argv){const d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));return d.isNil()?'':ObjC.unwrap(d.string)}
"""


def _jxa(script, path):
    p = subprocess.run(["osascript", "-l", "JavaScript", "-", path], input=script, capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise ValueError((p.stderr or "系统识别失败").strip()[:200])
    return p.stdout


# Windows 自带的文字识别。异步接口要转成 Task 才能在 PowerShell 里等结果
_OCR_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function W($o,$t){$k=$m.MakeGenericMethod($t).Invoke($null,@($o));$k.Wait()|Out-Null;$k.Result}
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]|Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]|Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]|Out-Null
$f=W ([Windows.Storage.StorageFile]::GetFileFromPathAsync(__P__)) ([Windows.Storage.StorageFile])
$s=W ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$d=W ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$b=W ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if($e -eq $null){throw '系统没有安装文字识别组件'}
$r=W ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
foreach($l in $r.Lines){$w=$l.Words[0].BoundingRect;'{0}`t{1}`t{2}' -f ($w.Y/$b.PixelHeight).ToString([cultureinfo]::InvariantCulture),($w.X/$b.PixelWidth).ToString([cultureinfo]::InvariantCulture),$l.Text}
"""


def _ocr_lines(path):
    if osutil.MAC:
        return _jxa(_OCR_JS, path)
    if not osutil.WIN:
        raise ValueError("这个系统上还不能识别图片里的文字")
    p = osutil.powershell(_OCR_PS.replace("__P__", osutil.ps_quote(os.path.abspath(path))), timeout=90)
    if p.returncode != 0 or (p.stderr and not p.stdout):
        raise ValueError("Windows 没能识别这张图片里的文字，请在系统「语言」设置里确认已安装中文和它的「光学字符识别」")
    # 中文识别结果会在每个字之间加空格，去掉
    return re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", "", p.stdout)


def _pdf(path):
    if osutil.MAC:
        return _jxa(_PDF_JS, path)
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("还没有安装读取 PDF 的组件，请重新双击「启动MindDesk」，它会自动安装")
    try:
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(path).pages[:60])
    except Exception as e:
        raise ValueError("这个 PDF 打不开，可能已损坏或有密码") from e


def _docx(path):
    """docx 就是一个压缩包，正文在 word/document.xml 里。"""
    with zipfile.ZipFile(path) as z:
        if z.getinfo("word/document.xml").file_size > 50_000_000:
            raise ValueError("这个 Word 文件太大了")
        x = z.read("word/document.xml").decode("utf-8", "replace")
    x = re.sub(r"<w:tab\b[^>]*/>|</w:tc>", "\t", x)
    x = re.sub(r"<w:br\b[^>]*/>|</w:p>", "\n", x)
    x = re.sub(r"<w:(instrText|delText)\b.*?</w:\1>", "", x, flags=re.S)
    import html
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\n\t", "\t", html.unescape(re.sub(r"<[^>]+>", "", x)))).strip()


def ocr(path):
    """图片文字识别，按版面一行一行排好（同一行的几块文字用 | 隔开，表格截图读起来就是一行一条）。"""
    items = []
    for line in _ocr_lines(path).splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[2].strip():
            items.append((float(parts[0]), float(parts[1]), parts[2].strip()))
    rows = []
    for y, x, t in sorted(items):
        if rows and abs(rows[-1][0] - y) < 0.012:
            rows[-1][1].append((x, t))
        else:
            rows.append([y, [(x, t)]])
    return "\n".join(" | ".join(t for _, t in sorted(r[1])) for r in rows)


def extract(path):
    """返回 (类型说明, 文字)。"""
    low = path.lower()
    if low.endswith(TABLE_EXT):
        fid = os.path.basename(os.path.dirname(path))
        return "表格", newmail.table_digest(newmail._table(fid), max_chars=MAX_CHARS)
    if low.endswith(IMAGE_EXT):
        return "图片，以下是文字识别结果，个别字可能认错", ocr(path)
    if low.endswith(".pdf"):
        return "PDF", _pdf(path)
    if low.endswith((".docx", ".doc", ".rtf", ".txt", ".md", ".html", ".htm")):
        if low.endswith((".txt", ".md")):
            with open(path, encoding="utf-8", errors="replace") as f:
                return "文本", f.read()
        if low.endswith((".html", ".htm")):
            from .boardfile import _read_html
            return "网页", _read_html(path)["text"]
        if low.endswith(".docx"):
            return "文档", _docx(path)
        if not osutil.MAC:
            raise ValueError("Windows 上还读不了老格式的 doc 和 rtf，请另存为 docx 再试")
        p = subprocess.run(["textutil", "-convert", "txt", "-stdout", path], capture_output=True, text=True, timeout=60)
        return "文档", p.stdout
    raise ValueError("这种文件还读不了：支持表格（xlsx / xls / csv）、图片、PDF、Word 和纯文本")


def upload(name, data_b64):
    """存下附件并取出文字；文字另存一份（隐藏文件），对话时按 id 取，不用每轮都重新识别。"""
    info = newmail.upload(name, data_b64)
    path = newmail._path(info["id"])
    try:
        kind, text = extract(path)
    except ValueError:
        raise
    except Exception as e:
        engine.log(f"读取上传的附件失败 {info['name']}：{e}")
        raise ValueError(f"读不出这个文件的内容：{e}")
    text = (text or "").strip()
    if not text:
        raise ValueError("这个文件里没有读到文字" + ("（图片太模糊或者没有字）" if kind.startswith("图片") else ""))
    with open(os.path.join(os.path.dirname(path), ".text.txt"), "w", encoding="utf-8") as f:
        f.write(kind + "\n" + text[:MAX_CHARS])
    return dict(info, kind=kind.split("，")[0], chars=len(text))


def text_of(fid):
    """(文件名, 类型说明, 文字)；找不到返回 None。"""
    try:
        path = newmail._path(fid)
        with open(os.path.join(os.path.dirname(path), ".text.txt"), encoding="utf-8") as f:
            kind, _, text = f.read().partition("\n")
        return os.path.basename(path), kind, text
    except (OSError, ValueError):
        return None


def ensure_text(fid):
    """(文件名, 类型说明, 文字)：已经读过就直接拿，没读过就现在读一次并存起来；读不出来返回 None。
    「写邮件」右边加的附件走的是普通上传，第一次让 AI 看时才在这里读。"""
    got = text_of(fid)
    if got:
        return got
    try:
        path = newmail._path(fid)
        kind, text = extract(path)
        text = (text or "").strip()
        if not text:
            return None
        with open(os.path.join(os.path.dirname(path), ".text.txt"), "w", encoding="utf-8") as f:
            f.write(kind + "\n" + text[:MAX_CHARS])
        return os.path.basename(path), kind, text[:MAX_CHARS]
    except Exception as e:
        engine.log(f"写邮件：读取附件内容失败 {fid}：{e}")
        return None
