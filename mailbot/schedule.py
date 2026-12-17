"""让看板常驻后台、开机自动启动。扫描由看板按「自动同步」间隔自己做。

- Mac：launchd（挂了自动拉起）
- Windows：在「启动」文件夹放一个快捷脚本，登录后自动在后台运行，不需要管理员权限
"""
import os
import plistlib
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


def _load(label, plist):
    os.makedirs(AGENTS, exist_ok=True)
    os.makedirs(DATA, exist_ok=True)
    path = _plist_path(label)
    with open(path, "wb") as f:
        plistlib.dump(plist, f)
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


def _win_startup():
    base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    return os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "MindDesk.vbs")


def _win_python():
    """用不带黑窗口的 pythonw。"""
    w = os.path.join(os.path.dirname(PY), "pythonw.exe")
    return w if os.path.exists(w) else PY


def _install_win():
    p = _win_startup()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    cmd = f'"{_win_python()}" -X utf8 "{RUN}" serve'.replace('"', '""')
    # vbs 用 UTF-16 保存：路径里有中文也能认
    with open(p, "w", encoding="utf-16") as f:
        f.write(f'CreateObject("WScript.Shell").Run "{cmd}", 0, False\r\n')
    osutil.spawn([_win_python(), "-X", "utf8", RUN, "serve"])
    return True


def install_web(cfg):
    if not osutil.MAC:
        return _install_win() if osutil.WIN else bool(osutil.spawn([PY, RUN, "serve"]))
    os.makedirs(LOG_DIR, exist_ok=True)
    return _load(WEB_LABEL, {
        "Label": WEB_LABEL,
        "ProgramArguments": [PY, RUN, "serve"],
        "WorkingDirectory": ROOT,
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": os.path.join(LOG_DIR, "web.log"),
        "StandardErrorPath": os.path.join(LOG_DIR, "web.log"),
    })


def stop_web():
    """关闭看板，但不卸载：下次双击或重启电脑会再打开。"""
    if not osutil.MAC:
        return                     # 没有常驻服务要停，run.py 会结束后台进程
    for label in (WEB_LABEL, *LEGACY.values()):
        _launchctl("bootout", f"gui/{os.getuid()}/{label}")


def uninstall():
    if not osutil.MAC:
        if osutil.WIN and os.path.exists(_win_startup()):
            os.remove(_win_startup())
        return
    for label in (WEB_LABEL, *LEGACY.values(), *OLD_SCAN):
        _unload(label)
