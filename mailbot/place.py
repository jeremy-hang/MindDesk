"""数据和设置放在哪：默认和程序放一起，可以在「设置 → 运行与更新」里换到别的文件夹。

位置记在程序文件夹的 data-location.json（engine 启动时读）。换位置的步骤：
等手上的操作做完 → 整份复制到新位置 → 逐个核对 → 改记录 → 重启 → 新后台起来以后才删旧的。
哪一步出错都还用原来的，不会两边都没有。
"""
import json
import os
import shutil
import sqlite3
import subprocess
import time

from . import engine, osutil, reason

SUB = "MindDesk-data"                              # 选的文件夹里有别的东西时，在里面建这个
LOGS = ("run.log", "run.log.1", "web.log", "launchd.log", "crash.log")
SKIP = ("update_tmp",)


def is_home(p):
    """这里有没有一份 MindDesk 的数据。"""
    return os.path.isfile(os.path.join(p, "config.json")) and os.path.isdir(os.path.join(p, "data"))


def missing():
    """换过位置，但那个文件夹现在找不到（移动硬盘没插、网络盘没连）。"""
    return not engine.DEMO and engine.HOME != engine.ROOT and not is_home(engine.HOME)


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _inside(p, d):
    p, d = (os.path.normcase(os.path.realpath(x)) for x in (p, d))
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


def _write(home, old=None):
    if _same(home, engine.ROOT):
        home = ""                                  # 空 = 和程序放一起；程序文件夹以后整个挪走也不受影响
    if home or old:
        osutil.write_json(engine.POINTER, dict({"home": home}, **({"old": old} if old else {})))
    elif os.path.exists(engine.POINTER):
        os.remove(engine.POINTER)


def pick():
    """弹出系统自带的选文件夹窗口。取消返回空。"""
    if osutil.WIN:
        r = osutil.powershell("Add-Type -AssemblyName System.Windows.Forms;$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;"
                              "$d=New-Object System.Windows.Forms.FolderBrowserDialog;$d.Description='MindDesk';$d.ShowNewFolderButton=$true;"
                              "if($d.ShowDialog($o) -eq 'OK'){[Console]::Out.Write($d.SelectedPath)}", timeout=600)
    elif osutil.MAC:
        r = subprocess.run(["osascript", "-e", "activate", "-e", "POSIX path of (choose folder)"],
                           capture_output=True, text=True, timeout=600)
        if r.returncode and "-128" in r.stderr:    # 点了取消
            return ""
    else:
        raise ValueError("这个系统不能弹出选择窗口")
    if r.returncode:
        raise ValueError("没能打开选择窗口")
    return r.stdout.strip()


def check(folder):
    """选好文件夹后先看能不能用：{"path": 实际放哪, "mode": "move" 搬过去 / "use" 用那里已有的, "size": 字节数}"""
    if engine.DEMO:
        raise ValueError("演示模式不能更改数据位置")
    folder = os.path.expanduser(str(folder or "").strip().strip('"'))
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError("找不到这个文件夹，请填写完整路径")
    folder = os.path.abspath(folder)
    p = folder
    if not is_home(p) and not _same(p, engine.ROOT) and [n for n in os.listdir(p) if n not in (".DS_Store", "desktop.ini")]:
        p = os.path.join(p, SUB)
    if _same(p, engine.HOME) or _same(folder, engine.HOME):
        raise ValueError("数据现在就放在这里")
    if _inside(p, engine.DATA) or (_inside(p, engine.ROOT) and not _same(p, engine.ROOT)):
        raise ValueError("不能放在 MindDesk 自己的文件夹里面，请选别的地方")
    if is_home(p):
        return {"path": p, "mode": "use", "size": 0}
    if os.path.lexists(os.path.join(p, "data")) or os.path.lexists(os.path.join(p, "config.json")) or (os.path.isdir(p) and p != folder and os.listdir(p)):
        raise ValueError(f"那里有以前留下的、不完整的文件，请先挪走再试：{p}")
    try:                                           # 真的写一下，没有权限当场说
        t = os.path.join(folder, f".minddesk-{os.getpid()}.tmp")
        with open(t, "w", encoding="utf-8") as f:
            f.write("x")
        os.remove(t)
    except OSError as e:
        raise ValueError("这个文件夹不能写入，请换一个") from e
    size = engine.folder_size(engine.DATA)
    if shutil.disk_usage(folder).free < size * 1.1 + 50_000_000:
        raise ValueError("那个磁盘的剩余空间不够")
    return {"path": p, "mode": "move", "size": size}


# ---------------- 沿用另一个文件夹里旧版的数据 ----------------
def _used(home):
    """这份数据是不是已经设置过、在用的。"""
    try:
        with open(os.path.join(home, "config.json"), encoding="utf-8") as f:
            c = json.load(f)
        return bool(c.get("setup_done") or c.get("account"))
    except (OSError, ValueError, AttributeError):
        return False


def fresh():
    """这个文件夹是刚下载的，还没有设置过。"""
    return not engine.DEMO and not os.path.exists(engine.POINTER) and not _used(engine.ROOT)


def home_of(root):
    """那个文件夹的 MindDesk 把数据放在哪；没有在用的数据就返回空。"""
    home = root
    try:
        with open(os.path.join(root, "data-location.json"), encoding="utf-8") as f:
            home = json.load(f).get("home") or root
    except (OSError, ValueError, AttributeError):
        pass
    return home if root and is_home(home) and _used(home) else ""


def adopt(root):
    """新版放在了另一个文件夹：把旧版的设置和数据拿过来接着用。旧文件夹里的原样留着。"""
    home = home_of(root)
    if not home or not fresh() or _same(root, engine.ROOT):
        return False
    if not _same(home, root):                      # 旧版的数据本来就放在别处：直接用那一份
        _write(home)
        return True
    if shutil.disk_usage(engine.ROOT).free < engine.folder_size(os.path.join(home, "data")) * 1.1 + 50_000_000:
        raise ValueError("磁盘剩余空间不够")
    aside = os.path.join(engine.ROOT, f"data-{int(time.time())}")
    had = os.path.isdir(os.path.join(engine.ROOT, "data"))
    if had:                                        # 新版已经打开过一次，留下了空的数据文件夹
        os.rename(os.path.join(engine.ROOT, "data"), aside)
    try:
        copy(engine.ROOT, home=home)
    except ValueError:
        if had:
            os.rename(aside, os.path.join(engine.ROOT, "data"))
        raise
    if had:
        os.rename(aside, os.path.join(engine.ROOT, "data", "backup-before-" + os.path.basename(aside)))
    return True


# ---------------- 复制 ----------------
def _files(src):
    """{相对路径: (大小, 修改时间)}。数据库的临时文件算在数据库头上，日志不参加核对。"""
    out = {}
    for base, ds, fs in os.walk(src):
        if base == src:
            ds[:] = [d for d in ds if d not in SKIP]
        for n in fs:
            p = os.path.join(base, n)
            if n.endswith((".tmp", ".db-shm", ".db-wal")):
                continue
            try:
                s = os.stat(p)
                w = os.stat(p + "-wal") if n.endswith(".db") and os.path.exists(p + "-wal") else None
            except FileNotFoundError:
                continue
            out[os.path.relpath(p, src)] = (s.st_size, s.st_mtime_ns, w and (w.st_size, w.st_mtime_ns))
    return out


def _copy(a, b):
    os.makedirs(os.path.dirname(b), exist_ok=True)
    if a.endswith(".db"):                          # 数据库可能正开着：用它自己的备份功能，拿到的一定是完整的
        if os.path.exists(b):
            os.remove(b)
        x, y = sqlite3.connect(a, timeout=30), sqlite3.connect(b)
        try:
            x.backup(y)
            if y.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise OSError("数据库核对不通过")
        finally:
            y.close()
            x.close()
        os.chmod(b, 0o600)
    else:
        shutil.copy2(a, b)


def copy(dst, say=lambda pct: None, home=None):
    """整份复制到 dst 并核对。复制途中又变了的再补一遍；没成功就清掉复制了一半的，抛出原因。"""
    src, to = os.path.join(home, "data") if home else engine.DATA, os.path.join(dst, "data")
    made = not os.path.isdir(dst)
    try:
        os.makedirs(to, mode=0o700)
        done = {}
        for _ in range(6):
            now = _files(src)
            for n in set(done) - set(now):         # 复制以后又被删掉的
                os.remove(os.path.join(to, n))
                del done[n]
            todo = [n for n in now if done.get(n) != now[n] and not (n in LOGS and n in done)]
            if not todo:
                break
            total, k = sum(now[n][0] for n in todo) or 1, 0
            for n in todo:
                try:
                    _copy(os.path.join(src, n), os.path.join(to, n))
                    done[n] = now[n]
                except FileNotFoundError:          # 刚好被清理掉
                    pass
                k += now[n][0]
                say(min(99, int(100 * k / total)))
        else:
            raise ValueError("有文件一直在变，请稍后再试")
        for n, (size, *_) in done.items():
            if n not in LOGS and not n.endswith(".db") and os.path.getsize(os.path.join(to, n)) != size:
                raise ValueError(f"核对不通过：{n}")
        for base, _, _ in os.walk(to):
            os.chmod(base, 0o700)
        shutil.copy2(os.path.join(home, "config.json") if home else engine.CONFIG, os.path.join(dst, "config.json"))      # 最后才放设置：有它才算一份完整的数据
    except Exception as e:
        shutil.rmtree(to, ignore_errors=True)
        if os.path.exists(os.path.join(dst, "config.json")):
            os.remove(os.path.join(dst, "config.json"))
        if made and os.path.isdir(dst) and not os.listdir(dst):
            os.rmdir(dst)
        raise ValueError(f"没有搬成功，仍然用原来的位置：{reason.why(e)}") from e


def switch(path, mode, say=lambda pct: None):
    """搬过去或改用那里已有的。返回后要马上重启，新位置才生效。"""
    now = check(path)                              # 等待期间情况可能变了，再看一次
    if now["mode"] != mode or now["path"] != path:
        raise ValueError("那个文件夹的内容变了，请重新选择")
    if mode == "move":
        copy(path, say)
    _write(path, engine.HOME if mode == "move" else None)


def finish():
    """搬完后第一次启动：新位置好好的，才删旧的。没删掉的下次启动再试。"""
    if engine.DEMO or not os.path.exists(engine.POINTER):
        return
    with open(engine.POINTER, encoding="utf-8") as f:
        old = json.load(f).get("old")
    if not old:
        return
    if not is_home(engine.HOME) or _same(old, engine.HOME) or _inside(engine.HOME, os.path.join(old, "data")):
        return
    d, c = os.path.join(old, "data"), os.path.join(old, "config.json")
    for _ in range(10):                            # Windows 上旧后台刚退出，文件可能还占着
        shutil.rmtree(d, ignore_errors=True)
        try:
            if os.path.exists(c):
                os.remove(c)
        except OSError:
            pass
        if not os.path.exists(d) and not os.path.exists(c):
            break
        time.sleep(0.5)
    else:
        engine.log(f"数据已搬到新位置，旧的没有删干净，下次启动再试：{old}")
        return
    if os.path.basename(old) == SUB and os.path.isdir(old) and not os.listdir(old):
        os.rmdir(old)
    _write(engine.HOME)
    engine.log(f"数据已搬到 {engine.HOME}")
