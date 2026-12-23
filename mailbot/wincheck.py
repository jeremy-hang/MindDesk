"""诊断用：看看这台 Windows 电脑本身有没有让 Outlook 变卡的原因。全部只读，不改任何东西，也不看文件和邮件内容。
每一项单独查，查不到就写明，不影响别的。"""
import datetime as dt
import os
import shutil
import threading

from . import engine, osutil

# 杀毒和管控软件的进程名开头（小写）→ 叫什么。系统登记里查不到的（公司统一装的管控软件常常不登记）靠它认
GUARDS = {"360tray": "360 安全卫士", "360sd": "360 杀毒", "360entclient": "360 企业版", "zhudongfangyu": "360 主动防御", "hipstray": "火绒", "hipsdaemon": "火绒", "wsctrl": "火绒",
          "qqpctray": "腾讯电脑管家", "qqpcrtp": "腾讯电脑管家", "kxetray": "金山毒霸", "kxescore": "金山毒霸", "qaxtray": "奇安信", "qaxentclient": "奇安信", "tqclient": "奇安信天擎", "tray_ent": "奇安信天擎",
          "sfavtray": "深信服", "edr_monitor": "深信服 EDR", "sangfor": "深信服", "avp": "卡巴斯基", "kavtray": "卡巴斯基", "ccsvchst": "赛门铁克", "smc": "赛门铁克", "mcshield": "迈克菲", "mfetp": "迈克菲",
          "ntrtscan": "趋势科技", "pccntmon": "趋势科技", "ekrn": "ESET", "avastsvc": "Avast", "avgsvc": "AVG", "csfalconservice": "CrowdStrike", "sentinelagent": "SentinelOne",
          "msmpeng": "Windows 自带的 Defender", "ldaptray": "联软", "uniaccess": "联软", "ipguard": "IP-guard", "winrdlv3": "IP-guard", "esafenet": "亿赛通", "cobradlp": "亿赛通", "dlpagent": "数据防泄漏软件"}


def guards(names):
    """正在运行的程序里，哪些是杀毒或管控软件。"""
    return sorted({v for n in names for k, v in GUARDS.items() if n.lower().startswith(k)})


def _wmi(space, q):
    import win32com.client
    return list(win32com.client.GetObject("winmgmts:\\\\.\\root\\" + space).ExecQuery(q))


def _antivirus():
    return [f"{x.displayName}（{'开着' if int(x.productState) >> 12 & 15 == 1 else '没开'}）" for x in _wmi("SecurityCenter2", "SELECT displayName, productState FROM AntiVirusProduct")]


def _memory():
    o = _wmi("cimv2", "SELECT TotalVisibleMemorySize, FreePhysicalMemory, LastBootUpTime FROM Win32_OperatingSystem")[0]
    return {"total": int(o.TotalVisibleMemorySize) / 1e6, "free": int(o.FreePhysicalMemory) / 1e6, "boot": str(o.LastBootUpTime)[:8]}


def _busy():
    """[(程序, CPU 百分比, 内存 MB)]，同名的合在一起。"""
    cores, got = os.cpu_count() or 1, {}
    for p in _wmi("cimv2", "SELECT Name, PercentProcessorTime, WorkingSetPrivate FROM Win32_PerfFormattedData_PerfProc_Process"):
        n = str(p.Name).split("#")[0]
        if n in ("_Total", "Idle"):
            continue
        c, m = got.get(n, (0, 0))
        got[n] = (c + int(p.PercentProcessorTime or 0) / cores, m + int(p.WorkingSetPrivate or 0) / 1e6)
    return [(n, c, m) for n, (c, m) in got.items()]


def _events(days=7):
    """系统记下的 Outlook 卡死和崩溃：[(时间, 卡死/崩溃, 出问题的组件)]，还有 Outlook 自己记的加载项启动耗时。"""
    import win32evtlog as w
    h, out, load, n = w.OpenEventLog(None, "Application"), [], "", 0
    since = dt.datetime.now() - dt.timedelta(days=days)
    try:
        while n < 30000:
            got = w.ReadEventLog(h, w.EVENTLOG_BACKWARDS_READ | w.EVENTLOG_SEQUENTIAL_READ, 0)
            if not got:
                break
            for e in got:
                n += 1
                t, i, s = e.TimeGenerated.replace(tzinfo=None), e.EventID & 0xFFFF, [str(x) for x in e.StringInserts or ()]
                if t < since:
                    return out, load
                if e.SourceName == "Outlook" and i == 45 and not load:
                    load = " ".join(" ".join(s).split())[:1500]
                elif s and s[0].lower() == "outlook.exe" and (e.SourceName, i) in (("Application Hang", 1002), ("Application Error", 1000)):
                    out.append((f"{t:%m-%d %H:%M}", "卡死" if i == 1002 else "崩溃", s[3] if i == 1000 and len(s) > 3 else ""))
    finally:
        w.CloseEventLog(h)
    return out, load


def collect(wait=25):
    """一项项查。最多等 wait 秒：个别电脑上系统查询很慢，不能让页面一直等。"""
    got, err = {}, {}

    def work():
        import pythoncom
        pythoncom.CoInitialize()
        for k, f in (("memory", _memory), ("events", _events), ("antivirus", _antivirus), ("busy", _busy)):
            try:
                got[k] = f()
            except Exception as e:
                err[k] = str(e)[:150]
    try:
        got["guards"] = guards(osutil.processes())
        got["disk"] = shutil.disk_usage(engine.DATA).free / 1e9
    except Exception as e:
        err["guards"] = str(e)[:150]
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(wait)
    return dict(got), dict(err)


def lines(got, err):
    miss = lambda k: f"查不到（{err.get(k) or '等太久'}）"
    m, out = got.get("memory"), []
    out.append(f"内存 {m['total']:.0f} GB，还剩 {m['free']:.1f} GB；上次开机 {m['boot']}" if m else "内存：" + miss("memory"))
    out.append(f"数据所在的盘还剩 {got['disk']:.0f} GB" if "disk" in got else "磁盘：查不到")
    out.append("杀毒软件：" + ("、".join(got["antivirus"]) or "没有登记") if "antivirus" in got else "杀毒软件：" + miss("antivirus"))
    out.append("正在运行的杀毒和管控软件：" + ("、".join(got.get("guards") or []) or "没认出来"))
    if "busy" in got:
        out.append("最占 CPU 的程序：" + "，".join(f"{n} {c:.0f}%" for n, c, _ in sorted(got["busy"], key=lambda x: -x[1])[:6]))
        out.append("最占内存的程序：" + "，".join(f"{n} {v:.0f} MB" for n, _, v in sorted(got["busy"], key=lambda x: -x[2])[:6]))
    else:
        out.append("各程序占用：" + miss("busy"))
    if "events" in got:
        ev, load = got["events"]
        out.append(f"最近 7 天系统记下的 Outlook 卡死和崩溃：{len(ev)} 次" + "".join(f"\n  {t} {k}{'，出在 ' + c if c else ''}" for t, k, c in ev[:15]))
        out.append("加载项启动耗时（Outlook 自己记的）：" + (load or "没有记录"))
    else:
        out.append("Outlook 卡死记录：" + miss("events"))
    return out


def judge(got, about=None, times=None, tagging=False, share=None):
    """初步判断：只列有数据支持的，写明依据。都是线索，不是结论。
    share：(MindDesk 平时占着 Outlook 的时间比例, 占得最多的操作, 运行了多少秒)。"""
    out, a, m = [], about or {}, got.get("memory")
    ev = (got.get("events") or ([], ""))[0]
    hang, bad = [x for x in ev if x[1] == "卡死"], [x[2] for x in ev if x[2]]
    if hang:
        out.append(f"Outlook 最近 7 天卡死过 {len(hang)} 次，最近一次 {hang[0][0]}。可以和 MindDesk 的运行记录对一下时间")
    if bad:
        c = max(set(bad), key=bad.count)
        out.append(f"Outlook 崩溃过 {len(bad)} 次，最多的一次出在 {c}" + ("" if c.lower() in ("outlook.exe", "ntdll.dll", "kernelbase.dll", "unknown") else "，看看它是哪个加载项或安全软件的"))
    if m and (m["free"] < 1 or m["free"] / m["total"] < 0.1):
        out.append(f"内存快用完了，只剩 {m['free']:.1f} GB，整台电脑都会卡")
    own = next((x[2] for x in got.get("busy") or [] if x[0].lower() in ("pythonw", "python")), 0)
    if own > 800:
        out.append(f"MindDesk 占着 {own:.0f} MB 内存，平时只要一两百 MB，多半是刚处理过很大的表格；重启 MindDesk 就会还回来")
    if got.get("disk", 99) < 5:
        out.append(f"磁盘只剩 {got['disk']:.0f} GB，Outlook 会变慢")
    for n, c, _ in sorted(got.get("busy") or [], key=lambda x: -x[1])[:3]:
        if c >= 30:
            who = guards([n])
            out.append(f"{n}{'（' + who[0] + '）' if who else ''} 正占着 {c:.0f}% 的 CPU")
    g = [x for x in got.get("guards") or [] if "Defender" not in x]
    if len(g) > 1:
        out.append("同时开着好几个杀毒或管控软件：" + "、".join(g) + "。它们会检查每次读写邮件，容易互相拖慢")
    if (a.get("size") or 0) > 20e9:
        out.append(f"Outlook 的邮箱文件有 {a['size'] / 1e9:.0f} GB，太大了，Outlook 自己就会慢")
    if a.get("cached") is False:
        out.append("没有开缓存模式：每次打开邮件都要连服务器，网络慢就会卡")
    on = [x for x in a.get("addins") or [] if "没启用" not in x]
    if len(on) > 8:
        out.append(f"Outlook 开着 {len(on)} 个加载项，可以先停用不常用的再试")
    slow = [(k, v) for k, v in (times or {}).items() if v["max"] > 5 and not k.startswith("_load") and not k.endswith("（补历史）")]
    if slow:
        k, v = max(slow, key=lambda x: x[1]["max"])
        out.append(f"MindDesk 有的操作让 Outlook 忙了较久：{k} 最慢 {v['max']:.0f} 秒")
    if share and share[0] > 0.05 and share[2] > 600:           # 刚启动时头一次同步占得多，不算
        out.append(f"MindDesk 占着 Outlook 的时间偏多：占运行时间的 {share[0]:.0%}，最多的是 {share[1]}")
    if tagging:
        out.append("「给邮件打分类标签」开着，可以先关掉试试")
    return out
