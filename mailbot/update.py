"""检测和安装新版本。更新来源是 GitHub 仓库的 Releases。

- 每 6 小时自动查一次（可以关）；查询只访问 api.github.com，不带任何个人信息；
- 只有你点「更新」才会下载安装；只替换程序文件，data/（邮件、待办、记忆）和 config.json 不动；
- 更新前把旧程序备份到 data/backup/程序-<版本号>/，新程序有语法错误或安装中途出错就换回旧的。
"""
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import REPO, __version__, engine, osutil

API = "https://api.github.com"
WEB = "https://github.com"
HOSTS = ("api.github.com", "github.com", "codeload.github.com")
MAX_ZIP = 60_000_000
KEEP = {"data", "config.json", "data-location.json", ".git", ".venv"}          # 更新时绝不碰的
_state = {"info": None, "checked": None, "next": 0}
_lock = threading.Lock()


def repo(cfg=None):
    r = str(((cfg or engine.load_config()).get("update") or {}).get("repo") or REPO or "").strip()
    r = re.sub(r"^https?://github\.com/|\.git$|/+$", "", r)
    return r if re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", r) and ".." not in r else ""


def _ver(v):
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+){0,3})", str(v or ""))
    return tuple(int(x) for x in (m.group(1).split(".") + ["0"] * 4)[:4]) if m else (0, 0, 0, 0)


def _get(url, limit=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "MindDesk", "Accept": "application/vnd.github+json, */*"})
    with urllib.request.urlopen(req, timeout=40) as r:
        u = urllib.parse.urlparse(r.geturl())            # 中途被转到别处的一律不要
        if u.scheme != "https" or u.hostname not in HOSTS:
            raise ValueError("更新地址被转到了 GitHub 以外的网站，已停止")
        raw = r.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("下载的文件太大，已停止")
    return raw


def check():
    """查最新版本。返回给页面显示的信息。"""
    rp = repo()
    if not rp:
        raise ValueError("还没有设置更新地址")
    try:
        j = json.loads(_get(f"{API}/repos/{rp}/releases/latest").decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ValueError({404: "这个仓库不存在，或者还没有发布过版本", 403: "查询太频繁，请过一会儿再试"}.get(e.code, f"更新服务器返回错误 {e.code}"))
    except (OSError, ValueError) as e:
        raise ValueError("连不上更新服务器，请检查网络") from e
    tag = str(j.get("tag_name") or "")
    if not re.fullmatch(r"[\w.\-+]{1,60}", tag):
        raise ValueError("最新版本的编号不对，请联系作者")
    info = {"latest": tag.lstrip("vV"), "tag": tag, "new": _ver(tag) > _ver(__version__), "notes": str(j.get("body") or "")[:4000], **notes(str(j.get("body") or "")[:4000]),
            "date": str(j.get("published_at") or "")[:10], "repo": rp, "url": f"{WEB}/{rp}/releases/tag/{tag}"}
    _state.update(info=info, checked=dt.datetime.now().isoformat(timespec="seconds"))
    return info


def notes(text):
    """一版的更新说明分两部分：主要更新（「### 改进和修复」之前的）和改进和修复。界面上只列主要更新，其余只说有几处。"""
    parts = re.split(r"^###\s*改进和修复\s*$", text or "", maxsplit=1, flags=re.M)
    main, rest = parts[0], (parts[1] if len(parts) > 1 else "")
    pick = lambda t: [re.sub(r"\*\*|`", "", x).split("；")[0].strip(" 。") for x in re.findall(r"^[-*] (.+)", t, flags=re.M)]
    return {"items": pick(main), "minor": pick(rest)}


def section(version, path=None):
    """CHANGELOG 里某一版的原文（发布到 GitHub 时用作说明）。"""
    with open(path or os.path.join(engine.ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        for p in re.split(r"^## ", f.read(), flags=re.M)[1:]:
            if p.startswith(version.lstrip("vV")):
                return p.split("\n", 1)[1].strip() if "\n" in p else ""
    return ""


def history(n=6):
    """更新记录里最近几个版本：主要更新逐条列出，改进和修复只给条数。"""
    try:
        with open(os.path.join(engine.ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            parts = re.split(r"^## ", f.read(), flags=re.M)[1:n + 1]
    except OSError:
        return []
    out = []
    for p in parts:
        m = re.match(r"([\d.]+)(?:（([\d-]+)）)?", p)
        if m:
            out.append({"version": m.group(1), "date": m.group(2) or "", **notes(p.split("\n", 1)[-1])})
    return out


def view():
    cfg = engine.load_config()
    u = cfg.get("update") or {}
    info = _state["info"] if _state["info"] and _state["info"]["repo"] == repo(cfg) else None
    return {"version": __version__, "repo": repo(cfg), "builtin": bool(REPO), "log": history(), "auto": u.get("auto", True), "info": info, "checked": _state["checked"],
            "git": os.path.isdir(os.path.join(engine.ROOT, ".git"))}


def save(body):
    with engine._lock:
        cfg = engine.load_config()
        u = cfg.setdefault("update", {})
        if "auto" in body:
            u["auto"] = bool(body["auto"])
        if "repo" in body:
            r = str(body["repo"] or "").strip()
            if r and not repo({"update": {"repo": r}}):
                raise ValueError("更新地址要写成 https://github.com/用户名/仓库名")
            u["repo"] = r
        engine.save_config(cfg)


def daily():
    """后台每隔几小时查一次，页面上会亮小红点；每个新版本只弹一次通知。没连上网的一小时后再试。"""
    if time.time() < _state["next"]:
        return
    _state["next"] = time.time() + 3600
    cfg = engine.load_config()
    if not (cfg.get("update") or {}).get("auto", True) or not repo(cfg):
        return
    try:
        i = check()
    except ValueError:
        return
    _state["next"] = time.time() + 6 * 3600
    if i["new"] and (cfg.get("update") or {}).get("told") != i["tag"]:
        from . import notices                         # 弹不弹系统通知跟着「设置 → 通知」走
        notices.safe("system", f"有新版本 {i['latest']}，到「设置 → 版本更新」里点一下就能更新", {"set": "版本更新"}, key=f"ver:{i['tag']}", popup=True)
        with engine._lock:
            cfg = engine.load_config()
            cfg.setdefault("update", {})["told"] = i["tag"]
            engine.save_config(cfg)


# ---------------- 安装 ----------------
def _user_site():
    """组件装到个人目录才找得到的只有系统自带的 Python；独立环境和 Windows 免安装版要装在它自己里面。"""
    import site
    return sys.prefix == sys.base_prefix and bool(site.ENABLE_USER_SITE)


def _git(*a):
    r = subprocess.run(["git", *a], cwd=engine.ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=120, creationflags=osutil.NO_WINDOW)
    if r.returncode:
        raise ValueError("git 更新没有成功：" + (r.stderr or r.stdout).strip()[:200])
    return r.stdout.strip()


def _unpack(raw, dest):
    """解压到临时文件夹，返回程序所在目录。路径越界、链接文件一律拒绝。"""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 300_000_000:
            raise ValueError("更新包解压后太大，已停止")
        for i in z.infolist():
            name = i.filename.replace("\\", "/")
            if name.startswith("/") or ":" in name or ".." in name.split("/") or (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("更新包里有不安全的文件，已停止")
        z.extractall(dest)
    tops = [os.path.join(dest, n) for n in os.listdir(dest)]
    root = tops[0] if len(tops) == 1 and os.path.isdir(tops[0]) else dest
    if not (os.path.isfile(os.path.join(root, "run.py")) and os.path.isfile(os.path.join(root, "mailbot", "__init__.py"))):
        raise ValueError("更新包不完整，已停止")
    for base, _, fs in os.walk(root):
        for n in fs:
            if n.endswith(".py"):
                with open(os.path.join(base, n), encoding="utf-8") as f:
                    try:
                        compile(f.read(), n, "exec")
                    except SyntaxError as e:
                        raise ValueError(f"新版本的 {n} 有语法错误，已停止") from e
    return root


def _replace(root):
    """逐项换成新的，旧的先在原地改个名，全部换好再收进备份；中途出错就全部改回来。
    改名要么成功要么没动。直接搬去备份的话，Windows 上有文件正被占用时会搬一半删一半，程序就坏了。"""
    bak = os.path.join(engine.DATA, "backup", f"程序-{__version__}")
    if os.path.exists(bak):
        bak += f"-{dt.datetime.now():%m%d%H%M%S}"
    os.makedirs(bak)
    done = []
    try:
        for n in sorted(os.listdir(root)):
            if n.lower() in KEEP:
                continue
            src, dst = os.path.join(root, n), os.path.join(engine.ROOT, n)
            if n == "plugins" and os.path.isdir(dst):      # 你自己加的插件留着，只换同名的
                subs = [(os.path.join(src, x), os.path.join(dst, x), os.path.join(bak, n, x)) for x in os.listdir(src)]
            else:
                subs = [(src, dst, os.path.join(bak, n))]
            for s, d, b in subs:
                os.makedirs(os.path.dirname(b), exist_ok=True)
                old = d + ".旧版"
                _drop(old)                                     # 上次更新没收走的
                had = os.path.exists(d)
                if had:
                    osutil.replace(d, old)
                done.append((d, old if had else None, b))
                shutil.move(s, d)
                if d.endswith(".command"):
                    os.chmod(d, 0o755)
    except Exception:
        for d, old, _ in reversed(done):
            try:
                _drop(d)
                if old:
                    osutil.replace(old, d)
            except OSError as e:                               # 一项换不回来，别的照样换回来
                engine.log(f"更新没有成功，{os.path.basename(d)} 也没有换回来：{e}")
        raise
    for d, old, b in done:
        if old:
            try:
                shutil.move(old, b)
            except (OSError, shutil.Error) as e:               # 新版已经装好，旧的收不走不要紧
                engine.log(f"旧程序没有全部收进备份：{e}")
    return bak


def _drop(p):
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    elif os.path.exists(p):
        os.remove(p)


def install(tag):
    """安装指定版本（必须是刚查到的那个）。装好后由调用方重启后台。"""
    if not _lock.acquire(blocking=False):
        raise ValueError("正在更新，请稍等")
    try:
        info = check()
        if info["tag"] != tag:
            raise ValueError("又有更新的版本了，请重新查看说明后再更新")
        if not info["new"]:
            raise ValueError("已经是最新版本")
        req = os.path.join(engine.ROOT, "requirements.txt")
        old = open(req, "rb").read() if os.path.exists(req) else b""
        if os.path.isdir(os.path.join(engine.ROOT, ".git")):
            if _git("status", "--porcelain", "--untracked-files=no"):
                raise ValueError("程序文件有你自己改过、还没提交的内容，为了不覆盖它们，没有更新。请先提交，或者用 git 手动合并")
            _git("pull", "--ff-only")
            where = "git"
        else:
            try:
                raw = _get(f"{WEB}/{info['repo']}/archive/refs/tags/{tag}.zip", MAX_ZIP)
            except OSError as e:
                raise ValueError("下载没有成功，请检查网络后再试") from e
            tmp = os.path.join(engine.DATA, "update_tmp")
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            try:
                try:
                    root = _unpack(raw, tmp)
                except zipfile.BadZipFile as e:
                    raise ValueError("下载的更新包已损坏，请再试一次") from e
                where = _replace(root)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        new = open(req, "rb").read() if os.path.exists(req) else b""
        if new != old:                                     # 新版本需要新的组件
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check"]
                               + (["--user"] if _user_site() else []) + ["-r", req],
                               capture_output=True, timeout=600, creationflags=osutil.NO_WINDOW)
            if r.returncode:
                engine.log("新版本的组件没有装好：" + r.stderr.decode("utf-8", "replace")[-300:])
            elif not _user_site():                         # 启动脚本靠这份记录判断组件装没装过
                shutil.copy2(req, os.path.join(os.path.dirname(sys.executable), "installed.txt"))
        engine.log(f"已更新到 {info['latest']}，旧程序备份在 {where}")
        return info
    finally:
        _lock.release()
