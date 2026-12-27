"""出错的原因，说成看得懂的话。

凡是要告诉用户「没成功」的地方，都用 why(e) 取原因：是什么原因、接下来怎么办。不要自己写 str(e)[:60]：
有的错误本身没有文字（超时），有的是一串英文，截短了更看不出是什么。检查 tests/test_reason.py 会拦住漏用的地方。
"""
import errno
import http.client
import json
import os
import re
import smtplib
import socket
import sqlite3
import ssl
import urllib.error

CN = re.compile("[\u4e00-\u9fff]")
BAD_FILE = "这个文件打不开：可能没传完整、加了密码，或者只是改过扩展名。用 Excel 打开后另存为 .xlsx 再试"


def _text(e):
    """错误自带的文字：对方服务器回的是字节，也解开。"""
    t = e.smtp_error if isinstance(e, smtplib.SMTPResponseException) else e
    return (t.decode("utf-8", "replace") if isinstance(t, bytes) else str(t)).strip()


def _known(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"服务器返回错误 {e.code}"
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "邮箱不认这个授权码或密码，请到「设置」里重新填一次"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "收件人被邮箱服务器拒绝：" + "、".join(e.recipients)
    if isinstance(e, smtplib.SMTPServerDisconnected):
        return "邮箱服务器中途断开了连接，过一会再试"
    if isinstance(e, smtplib.SMTPResponseException):
        return f"邮箱服务器没有接受（{e.smtp_code}）：{_text(e)}"
    if isinstance(e, ssl.SSLCertVerificationError):
        return "网站证书没有通过核对，常见于公司的安全软件或代理"
    if isinstance(e, socket.gaierror):
        return "找不到服务器的地址，请检查网络，或者地址是不是写错了"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "对方没有回应，或者网速太慢，过一会再试"
    if type(e).__name__ == "TimeoutExpired":                # 叫别的程序（Outlook）做事，它一直没回话
        return "等了很久没有回应，可能正忙或者弹着窗口。看一眼再试"
    if isinstance(e, ConnectionRefusedError):
        return "连接被拒绝，对方的服务可能没有开"
    if isinstance(e, (ConnectionError, http.client.HTTPException, ssl.SSLError)):
        return "连接中途被断开，过一会再试"
    if type(e).__name__ in ("BadZipFile", "InvalidFileException", "XLRDError", "CompDocError") or "in the archive" in str(e):
        return BAD_FILE
    if isinstance(e, MemoryError) or type(e).__name__ == "BrokenProcessPool":
        return "这台电脑剩下的内存不够处理这么大的文件，先关掉一些程序再试"
    if isinstance(e, OSError):
        if isinstance(e, PermissionError):
            return "文件正被别的程序占着，关掉它再试"
        if isinstance(e, FileNotFoundError):
            return "文件不在原来的位置了" + (f"：{str(e.filename).replace(chr(92), '/').rsplit('/', 1)[-1]}" if e.filename else "")
        if e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
            return "磁盘空间满了，清理一些文件再试"
    if isinstance(e, sqlite3.DatabaseError) and re.search("malformed|not a database", str(e)):
        return "资料库文件坏了。重启 MindDesk 会自动换回最近的备份，缺的邮件会在后台补收"
    if isinstance(e, sqlite3.Error):
        return "资料库正忙，过一会再试" if "locked" in str(e) else "磁盘空间满了，清理一些文件再试" if "full" in str(e) else f"资料库读写出错：{e}"
    return ""


def of_file(path, e):
    """表格打不开是因为什么：看一眼文件本身就能分清，不用让人去猜「可能是这个，也可能是那个」。"""
    if isinstance(e, (PermissionError, FileNotFoundError, MemoryError)) or CN.search(str(e)):
        return why(e)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(3_000_000)
    except OSError as x:
        return why(x)
    if not size:
        return "这个文件是空的，没有传完整。请重新下载或让对方重发"
    if "encrypted" in str(e).lower() or "EncryptedPackage".encode("utf-16-le") in head:
        return "这个文件加了密码。用 Excel 打开、去掉密码后另存一份再试"
    if head.lstrip()[:200].lower().startswith((b"<html", b"<!doctype", b"<table", b"<?xml", b"\xef\xbb\xbf<")):
        return "这个文件其实是网页，只是名字写成了表格（有些系统导出来就是这样）。用 Excel 打开后另存为 .xlsx 再试"
    if head[:4] == b"\xd0\xcf\x11\xe0" and path.lower().endswith((".xlsx", ".xlsm")):
        return "这个文件打不开：可能加了密码，或者没传完整。用 Excel 打开后另存为 .xlsx 再试"
    if head[:2] == b"PK" and path.lower().endswith((".xlsx", ".xlsm")) and type(e).__name__ == "BadZipFile":
        return "这个文件只传了一半，后面的内容缺了。请重新下载或让对方重发"
    return why(e)


def why(e, n=300):
    """这个错误是什么原因。程序自己写的中文提示原样给；英文的换成人话，认不出的留着原文好查。"""
    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
        inner = getattr(e, "reason", None)
        e = inner if isinstance(inner, Exception) else e
    s = _text(e)
    if CN.search(s) and not isinstance(e, (smtplib.SMTPException, KeyError)) and getattr(e, "errno", None) is None:      # 系统自己报的错里带着中文路径，不算写好的提示
        return s[:n]
    known = _known(e)
    if known:
        return known[:n]
    if isinstance(e, (json.JSONDecodeError, UnicodeError)):
        return "收到的内容认不出来，可能被公司网络拦下了，或者文件编码不对"
    if isinstance(e, (TypeError, AttributeError, LookupError, ArithmeticError, AssertionError)) or type(e) is ValueError or not s:
        return f"程序没有处理好这种情况，请到「关于」里反馈（{type(e).__name__}{'：' + s[:120] if s else ''}）"
    return s[:n]
