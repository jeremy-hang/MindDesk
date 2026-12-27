"""系统差异都放在这里：Mac 和 Windows 上打开文件、弹通知、找后台进程的做法不同，其他模块只调用这里。"""
import base64
import os
import subprocess
import sys
import threading
import time

MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if WIN else 0          # Windows 上运行系统命令时不闪黑窗口


class lazy:
    """用到时才载入的组件。读写 Excel 的组件有上百个文件，占了后台启动一大半时间，打开看板却用不到它。"""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, k):
        import importlib
        return getattr(importlib.import_module(self._name), k)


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


_ASIDE = threading.Lock()


def aside(fn, *args, when=True):
    """又吃 CPU 又吃内存的活（拆大表）：放到单独的低优先级进程里做，一次只做一件，做完进程就关、内存全还给电脑。
    when=False（活不大）或者电脑不让另开进程时，就在这里直接做。fn 要是模块里的函数，参数和结果都是普通数据。"""
    if not when:
        return fn(*args)
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    with _ASIDE:
        try:
            with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"), initializer=gentle) as pool:
                pool.submit(os.getpid).result(60)                  # 先确认进程真的开得起来
                try:
                    return pool.submit(fn, *args).result()
                except BrokenProcessPool:
                    raise
                except Exception as e:                             # 活本身出的错：照样报给调用的人
                    err = e
        except Exception:
            err = None
    if err is not None:
        raise err
    return fn(*args)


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


def _quiet(script):
    try:
        powershell(script, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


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
            # 通知要显示九秒才收起，不能让同步站在这里等
            s = _TOAST.replace("__T__", ps_quote(t)).replace("__M__", ps_quote(message))
            threading.Thread(target=_quiet, args=(s,), daemon=True).start()
        else:
            subprocess.run(["notify-send", title, (subtitle + "\n" if subtitle else "") + message], capture_output=True, timeout=10)
    except Exception:
        pass


def _mac_processes():
    import ctypes
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    uid, one = os.getuid(), ctypes.sizeof(ctypes.c_int)
    n = lib.proc_listpids(4, uid, None, 0) // one                     # 4：只要自己的，别的用户开着的不算
    pids, path, out = (ctypes.c_int * (n + 64))(), ctypes.create_string_buffer(4096), set()
    n = lib.proc_listpids(4, uid, pids, ctypes.sizeof(pids)) // one
    for p in pids[:max(n, 0)]:
        if p and lib.proc_pidpath(p, path, len(path)) > 0:
            out.add(os.path.basename(path.value).decode("utf-8", "replace").lower())
    return out


def processes():
    """正在运行的程序名（小写）。直接问系统，几毫秒；另起一个程序去查，慢的电脑要一两秒。问不到就是空的。"""
    if MAC:
        try:
            return _mac_processes()
        except (OSError, AttributeError):
            return set()
    if not WIN:
        return set()
    import ctypes
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("pri", w.LONG), ("flags", w.DWORD), ("exe", w.WCHAR * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes, k.CreateToolhelp32Snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes = [w.HANDLE]
    h = k.CreateToolhelp32Snapshot(2, 0)
    if h in (None, w.HANDLE(-1).value):
        return set()
    out, e = set(), Entry()
    e.dwSize = ctypes.sizeof(Entry)
    try:
        ok = k.Process32FirstW(h, ctypes.byref(e))
        while ok:
            out.add(e.exe.lower())
            ok = k.Process32NextW(h, ctypes.byref(e))
    finally:
        k.CloseHandle(h)
    return out


def _port_pids(port):
    """Windows：在监听这个端口的进程号，直接查系统的连接表。查不了返回 None。"""
    import ctypes
    import struct
    try:
        ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
        out = []
        for family, size, at_port, at_pid in ((2, 24, 8, 20), (23, 56, 20, 52)):       # IPv4、IPv6
            n = ctypes.c_ulong(0)
            for _ in range(5):                                      # 第一次问要多大地方；问完又有新连接，就再来一次
                buf = ctypes.create_string_buffer(max(n.value, 4))
                rc = ask(buf, ctypes.byref(n), 0, family, 3, 0)
                if rc != 122:
                    break
            if rc:
                if family == 2:
                    return None
                continue
            raw = buf.raw
            for k in range(struct.unpack_from("<I", raw)[0]):
                at = 4 + k * size
                if struct.unpack_from(">H", raw, at + at_port)[0] == int(port):
                    out.append(struct.unpack_from("<I", raw, at + at_pid)[0])
        return list(dict.fromkeys(out))
    except (OSError, AttributeError, struct.error):
        return None


def _cmdline(pid):
    """Windows：进程的启动命令。没有权限或系统太旧就返回空。"""
    import ctypes
    from ctypes import wintypes as w
    try:
        k, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
        k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        nt.NtQueryInformationProcess.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG)]
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        try:
            buf, n = ctypes.create_string_buffer(70000), w.ULONG(0)
            if nt.NtQueryInformationProcess(h, 60, buf, len(buf), ctypes.byref(n)):
                return ""
            size = ctypes.c_ushort.from_buffer(buf).value          # 开头是长度和地址，文字紧跟在后面
            return ctypes.string_at(ctypes.c_void_p.from_buffer(buf, ctypes.sizeof(ctypes.c_void_p)).value, size).decode("utf-16-le", "replace") if size else ""
        finally:
            k.CloseHandle(h)
    except (OSError, AttributeError, ValueError):
        return ""


def port_idle(port):
    """这个端口确定没有程序在用。Windows 上去连一个没人用的端口要白等两秒，启动时要问好几次；查系统的连接表立刻就知道。"""
    return WIN and _port_pids(port) == []        # 别的系统连接会马上被拒绝，不用这个办法


def _linux_listeners(port, root="/proc"):
    """没有 lsof 时，从 /proc 里找谁在监听这个端口。查不到就当没有。"""
    socks, out = set(), []
    for f in ("tcp", "tcp6"):
        try:
            with open(f"{root}/net/{f}", encoding="ascii", errors="ignore") as fh:
                for x in (line.split() for line in fh.readlines()[1:]):
                    if len(x) > 9 and x[3] == "0A" and int(x[1].rsplit(":", 1)[-1], 16) == int(port):
                        socks.add(f"socket:[{x[9]}]")
        except (OSError, ValueError):
            pass
    for pid in (os.listdir(root) if socks and os.path.isdir(root) else []):
        if pid.isdigit():
            try:
                if any(os.readlink(f"{root}/{pid}/fd/{n}") in socks for n in os.listdir(f"{root}/{pid}/fd")):
                    with open(f"{root}/{pid}/cmdline", "rb") as fh:
                        out.append((int(pid), fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()))
            except OSError:
                pass                                            # 别人的进程，或者刚好退出了
    return out


def listeners(port):
    """哪些进程在监听这个端口：[(进程号, 启动命令)]。"""
    out = []
    if WIN:
        pids = _port_pids(port)
        if pids is not None:
            out = [(p, _cmdline(p)) for p in pids]
            if all(c for _, c in out):
                return out
            out = []
        r = powershell(f"Get-NetTCPConnection -State Listen -LocalPort {int(port)} -ErrorAction SilentlyContinue | ForEach-Object "
                       "{ $p=Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.OwningProcess)\"; \"$($p.ProcessId)`t$($p.CommandLine)\" }")
        for line in (r.stdout or "").splitlines():
            pid, _, cmd = line.partition("\t")
            if pid.strip().isdigit():
                out.append((int(pid), cmd))
    else:
        try:
            r = subprocess.run(["lsof", "-nP", f"-tiTCP:{int(port)}", "-sTCP:LISTEN"], capture_output=True, text=True)
        except OSError:                                         # 精简的 Linux 没有 lsof：自己查系统的连接表
            return _linux_listeners(port)
        env = dict(os.environ, LC_ALL="en_US.UTF-8")            # 不指定的话，路径里的中文可能变成乱码，认不出是不是自己
        for pid in r.stdout.split():
            out.append((int(pid), subprocess.run(["ps", "-ww", "-o", "command=", "-p", pid], capture_output=True, encoding="utf-8", errors="replace", env=env).stdout))
    return out


def spawn(args):
    """在后台启动一个独立的进程（关掉终端窗口也继续运行）。"""
    kw = {"creationflags": NO_WINDOW | 0x00000200} if WIN else {"start_new_session": True}
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **kw)


def front_app():
    """你正在用的窗口是哪个程序（小写的文件名），只用在 Windows 上。看不出来就是空的。"""
    if not WIN:
        return ""
    try:
        import ctypes
        from ctypes import wintypes as w
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.CloseHandle.argtypes = [w.HANDLE]
        pid, n, b = w.DWORD(), w.DWORD(600), ctypes.create_unicode_buffer(600)
        u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
        p = k.OpenProcess(0x1000, False, pid.value)
        if not p:
            return ""
        try:
            return b.value.rsplit("\\", 1)[-1].lower() if k.QueryFullProcessImageNameW(p, 0, b, ctypes.byref(n)) else ""
        finally:
            k.CloseHandle(p)
    except (OSError, AttributeError):
        return ""


def _mac_idle():
    import ctypes
    f = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics").CGEventSourceSecondsSinceLastEventType
    f.restype, f.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
    return f(1, 0xFFFFFFFF)                                            # 1：真的键盘鼠标；后面是随便哪种操作


def idle_seconds():
    """键盘鼠标多久没动了。查不到就当作正在用（返回 0）。每分钟都要问，能直接问系统就不另起程序。"""
    try:
        if MAC:
            try:
                return max(0.0, _mac_idle())
            except (OSError, AttributeError):
                pass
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


AWAY = 180                                    # 键盘鼠标这么多秒没动，才算你离开了


def away():
    """你是不是没在用电脑。费时间的后台活只在这时候做；查不到就当作正在用。"""
    return idle_seconds() >= AWAY


def gentle():
    """后台程序让着你正在用的软件：电脑忙的时候，先紧着它们。"""
    try:
        if WIN:
            import ctypes
            k = ctypes.WinDLL("kernel32")
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            return bool(k.SetPriorityClass(k.GetCurrentProcess(), 0x4000))          # 低于正常
        os.setpriority(os.PRIO_PROCESS, 0, 5)
        return True
    except (OSError, AttributeError):
        return False


def write_json(path, data, **kw):
    """整份写好再替换原文件，只有本人能读；写到一半断电也不会留下半截文件。"""
    import json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, **kw)              # 先整份转成文字：比边转边写快好几倍，转换出错也不会动到文件
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"      # 几个地方同时保存，也不会写到同一个临时文件里
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())                                   # 真正写到硬盘再替换，不然突然断电可能只剩一个空文件
        replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


_io = threading.Lock()             # 自己的几个线程之间，读和替换不同时进行


def _again(f):
    """Windows 上文件正被别处打开（另一个请求在读、杀毒软件在扫描）时，替换和打开都会被拒绝，等一下就好。"""
    for i in range(50):
        try:
            return f()
        except PermissionError:
            if not WIN or i == 49:
                raise
            time.sleep(0.01 if i < 20 else 0.1)


def replace(a, b):
    with _io:
        _again(lambda: os.replace(a, b))


def read_text(path):
    def go():
        with open(path, encoding="utf-8") as f:
            return f.read()
    with _io:
        return _again(go)


def sig(path):
    """文件变没变过的记号，没有这个文件就是 None。Windows 上看一眼时间也会短暂打开文件，挡住正要保存的，所以同样排队。"""
    def go():
        s = os.stat(path)
        return path, s.st_mtime_ns, s.st_size, s.st_ino      # 两次保存可能落在同一个时间刻度里，只看时间会用到旧的
    with _io:
        try:
            return _again(go)
        except FileNotFoundError:
            return None


def has_outlook():
    """首次设置时要不要默认选「读取 Outlook」：Mac 看装没装；Windows 上经典版要装了并且开着，免得把它叫起来。"""
    if MAC:
        return os.path.isdir("/Applications/Microsoft Outlook.app")
    if WIN:
        from . import outwin
        return outwin.installed() and outwin.outlook_running()
    return False
