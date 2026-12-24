"""签名只能出现一次：系统会在每封草稿末尾加上你的签名，所以正文里自带的那一段要先去掉。

正文里会自带签名，是因为 AI 照着你以前发出的邮件写，连签名一起学了。所以两头都管：
- 给 AI 看以前的邮件之前，先去掉签名（strip）；
- 写草稿、加签名的那一步，正文末尾如果已经有同样的签名，去掉再加（cut）。
只看末尾，并且要和你的签名对得上才去掉；没有设置签名的，正文一个字都不动。
"""
import html
import re

_seen = {}                                     # {邮箱: 签名的文字}：写草稿时读到过的，给 AI 写正文那一步用，不为这个再去问 Outlook
_LABEL = re.compile(r"^(电话|手机|座机|邮箱|邮件|地址|传真|微信|tel|t|m|e|mobile|mob|phone|email|mail|fax|add|address|wechat)$", re.I)


def text_of(sig_html):
    t = re.sub(r"(?is)<(style|script|head|title)\b.*?</\1>|<!--.*?-->", "", str(sig_html or ""))
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", t)
    return html.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ").strip()


def _flat(t):
    return re.sub(r"\s+", "", t).lower()


def _like(line, sig):
    """这一行是不是签名里的：每一段字都在签名里；电话、邮箱对得上也算。"""
    if len(line) > 80:
        return False
    num = re.sub(r"\D", "", line)
    mail = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", line)
    if len(num) >= 7 and num in re.sub(r"\D", "", sig) or mail and mail[0].lower() in sig:
        return True
    parts = [p for p in re.split(r"[\s|｜,，:：/、·•—_*-]+", line.lower()) if p and not _LABEL.match(p)]
    return bool(parts) and sum(map(len, parts)) >= 2 and all(p in sig for p in parts)


def cut(body, sig, name="", bare=False):
    """去掉正文末尾和签名重复的那几行。sig 是签名的文字；bare：只写了一个名字的也去掉（AI 写的才这样，你自己写的留着）。"""
    body, flat, name = str(body or ""), _flat(sig or ""), _flat(name or "")
    if len(flat) < 2:
        return body
    lines = body.rstrip().split("\n")
    n, got = len(lines), []
    while n > 0:
        s = lines[n - 1].strip().strip("-—_ ")
        if s and not (_flat(s) == name or _like(s, flat)):
            break
        got += [_flat(s)] if s else []
        n -= 1
    if not got or n == 0:                                      # 整封都像签名：不敢动
        return body
    if len(got) < 2 and got[0] != flat and not (bare and name and name in got[0]):      # 只有一行沾边（比如「有事打我电话 138…」）：是正文
        return body
    return "\n".join(lines[:n]).rstrip()


def blank(text, sig_html, name=""):
    """这封信除了签名，是不是一个字都没写。"""
    sig, name = _flat(text_of(sig_html)), _flat(name or "")
    lines = [x.strip().strip("-—_ ") for x in str(text or "").replace("\r", "\n").split("\n")]
    return all(not x or name and _flat(x) == name or len(sig) >= 2 and _like(re.sub(r"<[^>]*>", "", x).strip() or x, sig) for x in lines)


def _key(box):
    return str((box or {}).get("account") or "").lower()


def ready(body, sig_html, box=None, cfg=None):
    """写草稿、马上要加签名时用：正文里已经有同样的签名就先去掉。"""
    t = text_of(sig_html)
    _seen[_key(box)] = t
    name = (cfg or box or {}).get("my_name") or ""
    if len([x for x in str(body or "").split("\n") if x.strip()]) > 1 and blank(body, sig_html, name):
        return ""                              # 整封只有签名：签名后面会加，别变成两遍
    return cut(body, t, name)


def known(cfg):
    """现在的签名文字；没设置签名的是空。用 Outlook 里的签名、这次还没读到过的，只知道有。"""
    return str(cfg.get("signature_text") or "").strip() or (_seen.get(_key(cfg)) or cfg.get("my_name") or "" if cfg.get("signature_name") else "")


def strip(body, cfg):
    """以前发出的邮件，给 AI 看之前去掉签名：照你的签名认；没设签名的，按名字和「写作风格」里设的记号认。"""
    name, sig = str(cfg.get("my_name") or "").strip(), known(cfg)
    out = cut(body, sig, name, bare=True) if sig else str(body or "")
    marks = [m for m in [name] + [str(x).strip() for x in cfg.get("signature_markers") or []] if m]
    if marks:                                  # 从只写了名字、或者以记号开头的那一行起，后面全是签名
        m = re.search(r"\n[ \t　]*(?:[^\n|｜]{0,30}[|｜][ \t]*)?(?:" + "|".join(map(re.escape, marks)) + r")[ \t]*(?:[|｜][^\n]*)?(?=\n|$)", out)
        if m and m.start() > 0 and len(out) - m.start() < 500:
            out = out[:m.start()].rstrip()
    return out
