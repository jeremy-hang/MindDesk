"""看板和每日总结共用的待办分组、截止时间文案（网页与邮件都按这里的口径）。"""
import datetime as dt

WEEK = "一二三四五六日"
KIND_LABEL = {"todo": "待办", "forward": "转发", "approve": "审批"}


def _d(iso):
    return dt.datetime.fromisoformat(iso) if iso else None


def eff_deadline(t):
    """实际截止时间：推迟过的，以推迟到的时间为准（推迟 = 把这件事挪到新的时间）。没有截止时间的推迟只是暂时不看，不算截止。"""
    dl, sz = t.get("deadline"), t.get("snooze_until")
    return sz if dl and sz and sz > dl else dl


STALE_DAYS = 7          # 收到超过这么多天还没处理，算「放久了」


def age_days(t, now=None):
    """这条待办从收到第一封相关邮件到现在过了几天。"""
    now = now or dt.datetime.now()
    try:
        return max(0, (now.date() - dt.datetime.fromisoformat(str(t.get("first_time"))[:19]).date()).days)
    except (TypeError, ValueError):
        return 0


def fmt_dl(iso):
    d = _d(iso)
    if not d:
        return ""
    t = "" if (d.hour, d.minute) in ((18, 0), (0, 0)) else f" {d:%H:%M}"          # 18:00 / 00:00 视为「当天」，不显示时间（和网页一致）
    return f"{d.month}月{d.day}日(周{WEEK[d.weekday()]}){t}"


def due_label(iso, now, warn=7):
    """到期文案和分档。分档：over 已逾期 / today 今天 / soon 截止预警天数以内 / later 更晚。warn 和设置里的「截止预警提前天数」一致。"""
    d = _d(iso)
    if not d:
        return "", ""
    days = (d.date() - now.date()).days
    if d < now:
        od = (now.date() - d.date()).days
        return ("已逾期 %d 天" % od if od > 0 else "今天已过时间"), "over"
    if days == 0:
        return "今天到期", "today"
    if days == 1:
        return "明天到期", "soon"
    return f"{days} 天后到期", "soon" if days <= warn else "later"


def build(st, cfg, now=None):
    now = now or dt.datetime.now()
    warn = int(cfg.get("deadline_warn_days", 7))
    todos = [t for t in st["todos"].values()]
    nowiso = now.isoformat()
    is_snz = lambda t: (t.get("snooze_until") or "") > nowiso
    snoozed = [t for t in todos if t["status"] == "open" and is_snz(t)]
    # 推迟中的：待办数、截止预警、待转发、待审批都先不算，到点一起回来；它们仍在各自那一类里（排最后），不会丢。
    # 这样截止预警永远是「进行中」里的一部分，不会出现待办 2 件、截止预警 3 件
    active = [t for t in todos if t["status"] == "open"]
    alerts, forwards, mine, approves = [], [], [], []
    for t in active:
        d = _d(eff_deadline(t))
        if d and not is_snz(t) and (d < now or (d.date() - now.date()).days <= warn):
            alerts.append(t)
        elif t["kind"] == "forward":
            forwards.append(t)
        elif t["kind"] == "approve":
            approves.append(t)
        else:
            mine.append(t)
    alerts.sort(key=eff_deadline)
    forwards.sort(key=lambda t: t["last_time"], reverse=True)
    mine.sort(key=lambda t: t["last_time"], reverse=True)
    mine.sort(key=lambda t: t.get("deadline") is None)
    approves.sort(key=lambda t: t["last_time"], reverse=True)
    for lst in (forwards, mine, approves):
        lst.sort(key=is_snz)                       # 稳定排序：推迟中的挪到最后，其余顺序不变
    suspected = sorted([t for t in todos if t["status"] == "suspected"], key=lambda t: t["last_time"], reverse=True)
    today_done = [t for t in todos if t["status"] == "done" and (t.get("done_at") or "")[:10] == now.date().isoformat()]
    stats = {
        "open": len(active),
        "active": len(active) - len(snoozed),          # 进行中（不含推迟中的）：侧栏、首页、待办页统一用这个数
        "overdue": sum(1 for t in alerts if _d(eff_deadline(t)) < now),
        "today": sum(1 for t in alerts if _d(eff_deadline(t)).date() == now.date() and _d(eff_deadline(t)) >= now),
        "soon": sum(1 for t in alerts if _d(eff_deadline(t)).date() > now.date()),
        "forward": sum(1 for t in active if t["kind"] == "forward" and not is_snz(t)),
        "approve": sum(1 for t in active if t["kind"] == "approve" and not is_snz(t)),
        "suspected": len(suspected),
        "done_today": len(today_done),
        "snoozed": len(snoozed),
    }
    return {"now": now, "snoozed": sorted(snoozed, key=lambda t: t.get("snooze_until") or ""), "alerts": alerts, "forwards": forwards, "mine": mine, "approves": approves,
            "suspected": suspected, "stats": stats, "last_scan": st.get("last_scan")}
