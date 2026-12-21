"""Outlook 不让程序打开的邮件（最常见的是带数字签名又要求回执的），改从邮箱数据里直接读原文，只在 Windows 上用。

Outlook 的自动化接口打开这类邮件时要先弹窗处理回执，后台没法弹，就整封拒绝。MAPI 是更底层的读取方式，
不经过「打开」这一步，所以不会弹窗，也不会替你发回执。

单独一个进程运行（outwin._raw 启动它）：这里要载入 Outlook 自己的组件，万一卡住或崩溃，不影响后台。
只读：邮箱和邮件都按只读打开，这里没有任何写入、发送、删除的调用。

输入（标准输入，JSON）：{entry, store, dest}；dest 有值时把附件存进去。
输出（标准输出，JSON）：{subject, sender, sender_name, people: [[1 收件人/2 抄送, 姓名, 邮箱]], body, html, atts: [{name, cid, file}]}，或 {error}
"""
import email
import email.policy
import json
import os
import re
import sys

SIGNED = bytes.fromhex("2a864886f70d010702")         # 数字签名
ENVELOPED = (bytes.fromhex("2a864886f70d010703"), bytes.fromhex("2a864886f70d0109100117"))      # 加密


class Unreadable(Exception):
    pass


# ---------------- 数字签名的外壳 ----------------
def _tlv(b, i):
    """取一段：(标签, 内容开始, 内容结束, 下一段开始)。长度没写明的，找到结束标记为止。"""
    tag, n, i = b[i], b[i + 1], i + 2
    if n == 0x80:
        s = i
        while b[i:i + 2] != b"\0\0":
            i = _tlv(b, i)[3]
        return tag, s, i, i + 2
    if n > 0x80:
        k = n & 0x7F
        n, i = int.from_bytes(b[i:i + k], "big"), i + k
    if i + n > len(b):
        raise Unreadable("签名数据不完整")
    return tag, i, i + n, i + n


def _kids(b, s, e):
    while s < e:
        t = _tlv(b, s)
        yield t
        s = t[3]


def _octets(b, t):
    """文字内容可能被切成好几段，拼回来。"""
    return b[t[1]:t[2]] if not t[0] & 0x20 else b"".join(_octets(b, x) for x in _kids(b, t[1], t[2]))


def unwrap(b):
    """从签名文件（smime.p7m）里取出原来的邮件。加密的取不了。"""
    try:
        top = _tlv(b, 0)
        oid, body = list(_kids(b, top[1], top[2]))[:2]
        kind = b[oid[1]:oid[2]]
        if kind in ENVELOPED:
            raise Unreadable("这封邮件是加密的，要用你的证书才能打开")
        if kind != SIGNED:
            raise Unreadable("认不出这种签名格式")
        data = next(_kids(b, body[1], body[2]))
        inner = next(t for t in list(_kids(b, data[1], data[2]))[1:] if t[0] == 0x30)
        got = list(_kids(b, inner[1], inner[2]))
        if len(got) < 2:
            raise Unreadable("签名里没有邮件内容")
        return _octets(b, next(_kids(b, got[1][1], got[1][2])))
    except (IndexError, StopIteration, ValueError) as e:
        raise Unreadable("签名数据不完整") from e


# ---------------- 邮件原文 ----------------
def _text(p):
    raw, cs = p.get_payload(decode=True) or b"", (p.get_content_charset() or "utf-8").lower()
    for enc in ({"gb2312": "gb18030", "gbk": "gb18030"}.get(cs, cs), "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def parts(raw, depth=0):
    """邮件原文 → (文字正文, 网页正文, [(附件名, 图片编号, 内容)])。签名里再套签名的，一层层拆开。"""
    text, html, atts = [], [], []
    todo = [email.message_from_bytes(raw, policy=email.policy.default)]
    while todo:
        p = todo.pop(0)
        kind = p.get_content_type()
        if kind == "message/rfc822" and p is not None:
            inner = p.get_payload()
            m = inner[0] if isinstance(inner, list) and inner else None
            atts.append((p.get_filename() or f"{(m and m.get('Subject')) or '邮件'}.eml", "", m.as_bytes() if m is not None else b""))
            continue
        if p.is_multipart():
            todo = list(p.get_payload()) + todo
            continue
        name, cid = p.get_filename(), (p.get("Content-ID") or "").strip().strip("<>")
        if kind in ("application/pkcs7-signature", "application/x-pkcs7-signature"):
            continue
        if kind in ("application/pkcs7-mime", "application/x-pkcs7-mime") and depth < 4:
            t, h, a = parts(unwrap(p.get_payload(decode=True) or b""), depth + 1)
            text.append(t)
            html.append(h)
            atts += a
        elif kind in ("text/plain", "text/html") and p.get_content_disposition() != "attachment" and not name:
            (html if kind == "text/html" else text).append(_text(p))
        else:
            atts.append((str(name or "附件"), cid if cid and kind.startswith("image/") else "", p.get_payload(decode=True) or b""))
    return "\n".join(x for x in text if x), "\n".join(x for x in html if x), atts


# ---------------- 从邮箱数据里读 ----------------
T = {"class": 0x001A001F, "subject": 0x0037001F, "name": 0x0C1A001F, "addr": 0x0C1F001F, "smtp": 0x5D01001F, "body": 0x1000001F, "html": 0x10130102, "cp": 0x3FDE0003}
A_NUM, A_NAME, A_LONG, A_CID, A_DATA, A_HIDDEN = 0x0E210003, 0x3704001F, 0x3707001F, 0x3712001F, 0x37010102, 0x7FFE000B
R_TYPE, R_NAME, R_SMTP, R_ADDR = 0x0C150003, 0x3001001F, 0x39FE001F, 0x3003001F


def _stream(o, tag):
    import pythoncom
    try:
        s = o.OpenProperty(tag, pythoncom.IID_IStream, 0, 0)
    except pythoncom.com_error:
        return b""
    out = []
    while True:
        b = s.Read(1 << 20)
        if not b:
            return b"".join(out)
        out.append(b)


def _props(o, tags):
    """{属性: 内容}。没有的不给；太长、要单独读的用 _stream 读。"""
    return {t: v for t, (got, v) in zip(tags, o.GetProps(tuple(tags), 0)[1]) if got & 0xFFFF != 10 and got >> 16 == t >> 16}


def _rows(mapi, table, tags):
    return [dict((t, v) for t, v in r if t & 0xFFFF != 10) for r in mapi.HrQueryAllRows(table, tuple(tags), None, None, 0)]


def _web(raw, cp):
    try:
        return raw.decode({936: "gb18030", 65001: "utf-8", 0: "utf-8"}.get(cp or 0, f"cp{cp}"), "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def read(entry, store, dest=""):
    from win32com.mapi import mapi
    mapi.MAPIInitialize(None)
    # 不给登录窗口的选项：连不上就直接失败，不弹任何东西
    ses = mapi.MAPILogonEx(0, None, None, mapi.MAPI_EXTENDED | mapi.MAPI_USE_DEFAULT)
    box = ses.OpenMsgStore(0, bytes.fromhex(store), None, mapi.MDB_NO_DIALOG)
    msg = box.OpenEntry(bytes.fromhex(entry), None, 0)
    p = _props(msg, T.values())
    g = lambda k: p.get(T[k]) or ""
    body = g("body") or _stream(msg, T["body"]).decode("utf-16-le", "replace")
    html = g("html") or _stream(msg, T["html"])
    html = _web(html, p.get(T["cp"])) if isinstance(html, bytes) else html
    ppl = [[r.get(R_TYPE, 1), r.get(R_NAME) or "", next((x for x in (r.get(R_SMTP), r.get(R_ADDR)) if x and "@" in x), "")]
           for r in _rows(mapi, msg.GetRecipientTable(0), (R_TYPE, R_NAME, R_SMTP, R_ADDR))]
    atts, smime = [], "SMIME" in g("class").upper()
    for r in _rows(mapi, msg.GetAttachmentTable(0), (A_NUM, A_NAME, A_LONG, A_CID, A_HIDDEN)):
        name, cid = r.get(A_LONG) or r.get(A_NAME) or "附件", r.get(A_CID) or ""
        data = _stream(msg.OpenAttach(r[A_NUM], None, 0), A_DATA) if dest or smime else b""
        if smime and data:                                    # 签名邮件：真正的正文和附件都在这一个文件里
            raw = data if re.match(rb"\s*[\w-]+:", data) else unwrap(data)
            t, h, inner = parts(raw)
            if t or h or inner:
                body, html, atts = t or body, h or html, inner
                break
        atts.append((name, cid if cid and (("cid:" + cid) in html or r.get(A_HIDDEN)) else "", data))
    addr = g("smtp") or g("addr")
    return {"subject": g("subject"), "sender": addr.lower() if "@" in addr else "", "sender_name": g("name"), "people": ppl, "body": body, "html": html,
            "atts": [dict(name=n, cid=c, file=_put(dest, k, d)) for k, (n, c, d) in enumerate(atts)]}


def _put(dest, k, data):
    if not dest:
        return ""
    p = os.path.join(dest, f"{k}.bin")                        # 名字来自外部，这里只用序号，由上层改成安全的名字
    with open(p, "wb") as f:
        f.write(data)
    return p


def main():
    try:
        q = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        out = read(q["entry"], q["store"], q.get("dest") or "")
    except Exception as e:
        out = {"error": str(e)[:300]}
    sys.stdout.buffer.write(json.dumps(out).encode("ascii"))
    sys.stdout.buffer.flush()
    os._exit(0)                                               # 直接结束，不等 Outlook 组件收尾


if __name__ == "__main__":
    main()
