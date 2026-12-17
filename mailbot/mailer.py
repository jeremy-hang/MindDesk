"""用另一个邮箱（SMTP）把每日总结发给自己。

【限制】这是唯一会真正发出邮件的地方，并且：
- 收件人在代码里锁死为 config 里你自己的邮箱（account），不接受任何其他收件人；
- 只用于发送「每日总结」和「测试邮件」；
- 不经过 Outlook，Outlook 的「只写草稿」红线不受影响。
"""
import smtplib
import ssl
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

class SendLocked(Exception):
    pass


def method(cfg) -> str:
    m = cfg.get("summary_mail") or {}
    return m.get("method") or ("smtp" if m.get("smtp_host") else "outlook")


def ready(cfg) -> bool:
    m = cfg.get("summary_mail") or {}
    if not m.get("enabled"):
        return False
    if method(cfg) == "outlook":
        return True
    return bool(m.get("smtp_host") and m.get("user") and m.get("password"))


def deliver(cfg, subject: str, html_body: str):
    """按设置的方式把邮件发给自己：本机 Outlook（默认）或第三方 SMTP。收件人都只能是你自己。"""
    if method(cfg) == "outlook":
        from . import mail
        return mail.send_to_self(cfg["account"], subject, html_body)
    return send_to_self(cfg, subject, html_body)


def send_to_self(cfg, subject: str, html_body: str):
    m = cfg.get("summary_mail") or {}
    me = (cfg.get("account") or "").strip()
    if not me or "@" not in me:
        raise SendLocked("没有配置你自己的邮箱地址")
    to = [me]  # 锁死：只发给自己
    if not (m.get("smtp_host") and m.get("user") and m.get("password")):
        raise ValueError("发信邮箱还没配置完整（服务器、账号、授权码）")
    msg = MIMEText(html_body, "html", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header(m.get("from_name") or "MindDesk", "utf-8")), m["user"]))
    msg["To"] = me
    host, port = m["smtp_host"], int(m.get("port") or 465)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) as s:
            s.login(m["user"], m["password"])
            s.sendmail(m["user"], to, msg.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(m["user"], m["password"])
            s.sendmail(m["user"], to, msg.as_string())
    return {"to": me, "from": m["user"]}
