"""系统差异都放在这里：Mac 和 Windows 上打开文件、弹通知、找后台进程的做法不同，其他模块只调用这里。"""
import base64
import os
import subprocess
import sys

MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if WIN else 0          # Windows 上运行系统命令时不闪黑窗口


def setup():
    """Windows 的默认编码不是 UTF-8：日期格式里的「年月日」会报错，日志会乱码。启动时先设好。"""
    if not WIN:
        return
    import locale
    for name in (".UTF-8", ""):
        try:
            locale.setlocale(locale.LC_CTYPE, name)
            break
        except locale.Error:
            continue
    for s in (sys.stdout, sys.stderr):
        if s is not None and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")


def powershell(script, timeout=60):
    """运行一段 PowerShell。用编码后的命令传入，引号和中文都不会出错；参数请先用 ps_quote 处理。"""
    pre = "$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    enc = base64.b64encode((pre + script).encode("utf-16-le")).decode()
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)


def ps_quote(s):
    """PowerShell 单引号字符串：里面的单引号写两遍，弯引号也会被当成引号，一起处理。"""
    for q in "'‘’‚‛":
        s = str(s).replace(q, q * 2)
    return "'" + s + "'"


def open_path(path):
    """用默认程序打开文件、文件夹或网址。"""
    if WIN:
        os.startfile(path)                     # noqa：只有 Windows 上有
    else:
        subprocess.run(["open" if MAC else "xdg-open", path])


# 双击就会运行程序的类型：邮件里来的绝不直接打开
RISKY = set("exe com scr pif bat cmd ps1 psm1 vbs vbe js jse wsf wsh hta msi msp msix appx appinstaller lnk url reg cpl dll jar jnlp chm hlp inf scf iso img vhd vhdx "
            "settingcontent-ms library-ms search-ms xll wll diagcab application gadget command tool sh zsh bash terminal scpt scptd applescript workflow action app pkg mpkg dmg "
            "mobileconfig webloc inetloc fileloc py pyw rb pl desktop".split())


def open_attachment(path):
    """打开邮件里来的文件。会运行程序的不打开；Windows 上标明来自网络，Office 会用「受保护的视图」打开，不直接运行宏。"""
    ext = os.path.basename(path).rstrip(". ").rpartition(".")[2].lower()
    if ext in RISKY:
        raise ValueError("这类文件会在电脑上运行程序，为了安全不直接打开。确认来源可靠的话，请在邮箱里自己打开")
    if WIN:
        try:
            st = os.stat(path)
            with open(path + ":Zone.Identifier", "w", encoding="ascii") as f:
                f.write("[ZoneTransfer]\r\nZoneId=3\r\n")
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))      # 修改时间不变，拆分缓存靠它判断
        except OSError:                                              # 移动硬盘的格式可能不支持
            pass
    open_path(path)


def reveal(path):
    """在访达 / 资源管理器里定位到这个文件。"""
    if MAC:
        subprocess.run(["open", "-R", path])
    elif WIN:
        subprocess.run(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        open_path(os.path.dirname(path))


_TOAST = """
Add-Type -AssemblyName System.Windows.Forms;Add-Type -AssemblyName System.Drawing
$n=New-Object System.Windows.Forms.NotifyIcon
$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true
$n.ShowBalloonTip(8000,__T__,__M__,'Info');Start-Sleep -Seconds 9;$n.Dispose()
"""


def notify(title, message, subtitle=""):
    """右上角 / 右下角的系统通知。失败不影响主流程。"""
    title, message, subtitle = str(title)[:60], str(message)[:220], str(subtitle)[:80]
    try:
        if MAC:
            q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
            subprocess.run(["osascript", "-e", f"display notification {q(message)} with title {q(title)}"
                            + (f" subtitle {q(subtitle)}" if subtitle else "")], capture_output=True, timeout=20)
        elif WIN:
            t = title + (" · " + subtitle if subtitle else "")
            powershell(_TOAST.replace("__T__", ps_quote(t)).replace("__M__", ps_quote(message)), timeout=30)
        else:
            subprocess.run(["notify-send", title, (subtitle + "\n" if subtitle else "") + message], capture_output=True, timeout=10)
    except Exception:
        pass


def listeners(port):
    """哪些进程在监听这个端口：[(进程号, 启动命令)]。"""
    out = []
    if WIN:
        r = powershell(f"Get-NetTCPConnection -State Listen -LocalPort {int(port)} -ErrorAction SilentlyContinue | ForEach-Object "
                       "{ $p=Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.OwningProcess)\"; \"$($p.ProcessId)`t$($p.CommandLine)\" }")
        for line in (r.stdout or "").splitlines():
            pid, _, cmd = line.partition("\t")
            if pid.strip().isdigit():
                out.append((int(pid), cmd))
    else:
        r = subprocess.run(["lsof", "-nP", f"-tiTCP:{int(port)}", "-sTCP:LISTEN"], capture_output=True, text=True)
        env = dict(os.environ, LC_ALL="en_US.UTF-8")            # 不指定的话，路径里的中文可能变成乱码，认不出是不是自己
        for pid in r.stdout.split():
            out.append((int(pid), subprocess.run(["ps", "-ww", "-o", "command=", "-p", pid], capture_output=True, encoding="utf-8", errors="replace", env=env).stdout))
    return out


def spawn(args):
    """在后台启动一个独立的进程（关掉终端窗口也继续运行）。"""
    kw = {"creationflags": NO_WINDOW | 0x00000200} if WIN else {"start_new_session": True}
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **kw)


def idle_seconds():
    """键盘鼠标多久没动了。查不到就当作正在用（返回 0）。"""
    try:
        if MAC:
            r = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4", "-r"], capture_output=True, text=True, timeout=5)
            import re
            m = re.search(r'"HIDIdleTime" = (\d+)', r.stdout)
            return int(m.group(1)) / 1e9 if m else 0
        if WIN:
            import ctypes

            class Info(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
            i = Info(ctypes.sizeof(Info), 0)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(i)):
                return ((ctypes.windll.kernel32.GetTickCount() - i.tick) & 0xFFFFFFFF) / 1000
    except Exception:
        pass
    return 0


def write_json(path, data, **kw):
    """整份写好再替换原文件，只有本人能读；写到一半断电也不会留下半截文件。"""
    import json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, **kw)
    os.replace(path + ".tmp", path)


def has_outlook():
    """首次设置时要不要默认选「读取 Outlook」：Mac 看装没装；Windows 上经典版要装了并且开着，免得把它叫起来。"""
    if MAC:
        return os.path.isdir("/Applications/Microsoft Outlook.app")
    if WIN:
        from . import outwin
        return outwin.installed() and outwin.outlook_running()
    return False
