"""让看板常驻后台、开机自动启动。扫描由看板按「自动同步」间隔自己做。

- Mac：launchd（挂了自动拉起）
- Windows：登记在当前用户的开机启动项里（任务管理器 → 启动应用 能看到），不需要管理员权限
"""
import os
import plistlib
import re
import subprocess
import sys
import time

from . import osutil
from .engine import ROOT, DATA

AGENTS = os.path.expanduser("~/Library/LaunchAgents")
WEB_LABEL = "com.minddesk.web"
# 日志不能放在「文稿」里：电脑重启后 macOS 会拦住 launchd 打开那里的文件，服务还没启动就失败（退出码 78）
LOG_DIR = os.path.expanduser("~/Library/Logs/MindDesk")       # 只有 Mac 用
# 旧版本用过的标签：旧的看板常驻，和已经去掉的固定时间扫描。安装时顺手卸掉
LEGACY = {WEB_LABEL: "com.jeremy.mailbot.web"}
OLD_SCAN = ("com.minddesk.scan", "com.jeremy.mailbot.scan")
PY = sys.executable or "/usr/bin/python3"
RUN = os.path.join(ROOT, "run.py")


def _plist_path(label):
    return os.path.join(AGENTS, label + ".plist")


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _write_plist():
    os.makedirs(AGENTS, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(_plist_path(WEB_LABEL), "wb") as f:
        plistlib.dump({
            "Label": WEB_LABEL,
            "ProgramArguments": [PY, RUN, "serve"],
            "WorkingDirectory": ROOT,
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": os.path.join(LOG_DIR, "web.log"),
            "StandardErrorPath": os.path.join(LOG_DIR, "web.log"),
        }, f)


def _load(label):
    os.makedirs(DATA, exist_ok=True)
    _write_plist()
    path = _plist_path(label)
    uid = str(os.getuid())
    if label in LEGACY:
        _unload(LEGACY[label])
    for old in OLD_SCAN:
        _unload(old)
    _launchctl("bootout", f"gui/{uid}/{label}")
    for _ in range(10):                 # 卸载旧服务是异步的，刚卸完马上加载会失败，等一会再试
        r = _launchctl("bootstrap", f"gui/{uid}", path)
        if r.returncode == 0 or "already" in (r.stderr or ""):
            return True
        time.sleep(0.5)
    return False


def _unload(label):
    _launchctl("bootout", f"gui/{os.getuid()}/{label}")
    p = _plist_path(label)
    if os.path.exists(p):
        os.remove(p)


def _win_old():
    """旧版放在「启动」文件夹里的脚本。这种写法容易被杀毒软件拦，已经改用启动项。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    return os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "MindDesk.vbs")


def _win_python():
    """用不带黑窗口的 pythonw。"""
    w = os.path.join(os.path.dirname(PY), "pythonw.exe")
    return w if os.path.exists(w) else PY


def _win_run(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        if on:
            winreg.SetValueEx(k, "MindDesk", 0, winreg.REG_SZ, f'"{_win_python()}" -E -X utf8 "{RUN}" serve')
        else:
            try:
                winreg.DeleteValue(k, "MindDesk")
            except FileNotFoundError:
                pass
    if os.path.exists(_win_old()):
        os.remove(_win_old())


def folder_of(cmd):
    """从启动命令里认出是哪个文件夹的 MindDesk；不是 MindDesk、或文件夹已经删了，返回空。"""
    m = re.search(r'run\.py(?="*\s+serve\b)', cmd or "")
    for i in range(m.end() if m else 0):             # 路径里可能有空格又没加引号：从左往右试，真有这个文件才算
        if i and cmd[i - 1] not in ' "':
            continue
        p = cmd[i:m.end()]
        if os.path.isabs(p) and os.path.isfile(p) and os.path.isfile(os.path.join(os.path.dirname(p), "mailbot", "engine.py")):
            return os.path.dirname(p)
    return ""


def registered():
    """开机启动里登记的是哪个文件夹的 MindDesk（可能是以前装在别处的旧版）。"""
    try:
        if osutil.MAC:
            with open(_plist_path(WEB_LABEL), "rb") as f:
                return folder_of(" ".join(plistlib.load(f)["ProgramArguments"]))
        if osutil.WIN:
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                    return folder_of(winreg.QueryValueEx(k, "MindDesk")[0])
            except FileNotFoundError:
                with open(_win_old(), encoding="utf-16") as f:
                    return folder_of(f.read())
    except (OSError, ValueError, KeyError):
        pass
    return ""


def set_autostart(on):
    """登录电脑后要不要自动运行。只改登记，不影响正在运行的后台。"""
    if osutil.WIN:
        _win_run(on)
    elif osutil.MAC:
        if on:
            _write_plist()
        elif os.path.exists(_plist_path(WEB_LABEL)):
            os.remove(_plist_path(WEB_LABEL))


def install_web(cfg):
    on = cfg.get("autostart", True)
    if osutil.MAC and on:
        return _load(WEB_LABEL)
    if osutil.WIN or osutil.MAC:
        try:
            set_autostart(on)
        except OSError:
            pass                   # 公司电脑可能不让改启动项：这次照常打开，只是开机不自动运行
    return bool(osutil.spawn([_win_python(), "-E", "-X", "utf8", RUN, "serve"] if osutil.WIN else [PY, RUN, "serve"]))


def stop_web():
    """关闭看板，但不卸载：下次双击或重启电脑会再打开。"""
    if not osutil.MAC:
        return                     # 没有常驻服务要停，run.py 会结束后台进程
    for label in (WEB_LABEL, *LEGACY.values()):
        _launchctl("bootout", f"gui/{os.getuid()}/{label}")


def uninstall():
    if not osutil.MAC:
        set_autostart(False)
        return
    for label in (WEB_LABEL, *LEGACY.values(), *OLD_SCAN):
        _unload(label)
