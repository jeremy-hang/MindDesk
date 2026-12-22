"""检测和安装新版本。更新来源是 GitHub 仓库的 Releases。

- 每 6 小时自动查一次（可以关）；查询只访问 api.github.com，不带任何个人信息；
- 只有你点「更新」才会下载安装；只替换程序文件，data/（邮件、待办、记忆）和 config.json 不动；
- 更新前把旧程序备份到 data/backup/程序-<版本号>/，新程序有语法错误或安装中途出错就换回旧的。
"""
import datetime as dt
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import ssl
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
CODE = "https://codeload.github.com"
HOSTS = ("api.github.com", "github.com", "codeload.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")
PACK = "MindDesk-mac.zip"                    # 发布页里的源码包，各系统通用：和 GitHub 按标签现打的包内容一样，但能断点续传、能核对
MAX_ZIP = 60_000_000
KEEP = {"data", "config.json", "data-location.json", ".git", ".venv"}          # 更新时绝不碰的
_state = {"info": None, "checked": None, "next": 0}
_lock = threading.Lock()
BY_HAND = "可以换个网络再试；还不行就点「在网页上查看」，用浏览器下载新版，解压后双击新文件夹里的「启动MindDesk」，设置和数据会自动接过来"
JOB = {"state": "", "text": "", "error": "", "to": "", "pct": None}        # 正在进行的更新：run 进行中 / done 装好了 / fail 没成功
MAX_WAIT = 2700                                               # 下载最多等 45 分钟；完全没动静的 40 秒就停


def repo(cfg=None):
    r = str(((cfg or engine.load_config()).get("update") or {}).get("repo") or REPO or "").strip()
    r = re.sub(r"^https?://github\.com/|\.git$|/+$", "", r)
    return r if re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", r) and ".." not in r else ""


def _ver(v):
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+){0,3})", str(v or ""))
    return tuple(int(x) for x in (m.group(1).split(".") + ["0"] * 4)[:4]) if m else (0, 0, 0, 0)


def _get(url, limit=3_000_000, wait=60, show=None, raw=None, accept="application/vnd.github+json, */*"):
    """下载。wait 是总共最多等几秒：只限制每次读取的话，网速很慢时会没完没了。
    raw：已经收到的部分，会接着往后下；中途断开时，收到的都留在里面。"""
    end, raw = time.monotonic() + wait, bytearray() if raw is None else raw
    head = {"User-Agent": "MindDesk", "Accept": accept, **({"Range": f"bytes={len(raw)}-"} if raw else {})}
    with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=40) as r:
        u = urllib.parse.urlparse(r.geturl())            # 中途被转到别处的一律不要
        if u.scheme != "https" or u.hostname not in HOSTS:
            raise ValueError("更新地址被转到了 GitHub 以外的网站，已停止")
        if raw and r.status != 206:                      # 对方不支持接着下：从头来
            raw.clear()
        while True:
            part = r.read1(65536)
            if not part:
                break
            raw += part
            if len(raw) > limit:
                raise ValueError("下载的文件太大，已停止")
            if time.monotonic() > end:
                raise TimeoutError("下载太慢")
            if show:
                show(len(raw))
    return bytes(raw)


def _reason(e):
    """没连上的原因，说成看得懂的话。"""
    e = e.reason if isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), Exception) else e
    if isinstance(e, urllib.error.HTTPError):
        return f"服务器返回错误 {e.code}"
    if isinstance(e, (json.JSONDecodeError, UnicodeError)):
        return "收到的不是更新信息，可能被公司网络拦下了"
    if isinstance(e, ssl.SSLCertVerificationError):
        return "网站证书没有通过核对，常见于公司的安全软件或代理"
    if isinstance(e, socket.gaierror):
        return "找不到服务器的地址"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "服务器没有回应，或者网速太慢"
    if isinstance(e, ConnectionRefusedError):
        return "连接被拒绝"
    if isinstance(e, (ConnectionError, http.client.HTTPException, ssl.SSLError)):
        return "连接中途被断开"
    return str(e)[:100] or type(e).__name__


def _lines(info):
    """能下到更新包的几条线路：(名字, 地址, Accept)。它们先连的服务器各不相同，常见的是 github.com 不通、别的通；
    所以前两条不经过 github.com。都是 GitHub 自己的服务器，下完都要核对：发布包对指纹（没有指纹的不用），源码包逐个文件对（_genuine）。
    发布包能接着下，源码包不能。"""
    out, rp, tag = [], info["repo"], info["tag"]
    pack = info.get("size") and info.get("sha")
    if pack and info.get("asset"):
        out.append(("发布包", f"{API}/repos/{rp}/releases/assets/{info['asset']}", "application/octet-stream"))       # 刚从这里查到新版本，多半是通的
    out.append(("源码包", f"{CODE}/{rp}/zip/refs/tags/{tag}", "*/*"))
    if pack:
        out.append(("发布包", f"{WEB}/{rp}/releases/download/{tag}/{PACK}", "*/*"))
    return out


def _genuine(raw, info):
    """源码包是 GitHub 现打的，没有整包指纹：拿这一版的官方文件清单，逐个核对内容。多一个、少一个、改过一个字，都不装。"""
    tree = json.loads(_get(f"{API}/repos/{info['repo']}/git/trees/{info['tag']}?recursive=1").decode("utf-8"))
    want = {e["path"]: e["sha"] for e in tree.get("tree") or [] if e.get("type") == "blob"}
    mark = lambda d: hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()
    seen = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 300_000_000:
            return False
        for i in z.infolist():
            if i.is_dir():
                continue
            path, d = i.filename.partition("/")[2], z.read(i)
            if want.get(path) not in (mark(d), mark(d.replace(b"\r\n", b"\n"))):      # .bat 打包时换成了 Windows 的换行
                return False
            seen.add(path)
    return bool(want) and not tree.get("truncated") and all(p.startswith("docs/") for p in set(want) - seen)      # 说明文档的截图本来就不进包


def _download(info, show):
    """下载更新包。几条线路轮着试，最多三轮：不通就马上换下一条；断了但有进展的，接着往下下。"""
    end, why, lines = time.monotonic() + MAX_WAIT, "", _lines(info)
    size, sha, pack = info.get("size") or 0, info.get("sha") or "", bytearray()        # pack：发布包收到的部分，换线路也能接着用
    for turn in range(3):
        for line in list(lines):
            name, url, accept = line
            whole = name == "发布包"
            while True:
                raw = pack if whole else bytearray()
                had = len(raw)
                try:
                    _get(url, MAX_ZIP, max(1, end - time.monotonic()), show, raw, accept)
                    if whole and len(raw) < size:
                        raise ConnectionResetError("没有收完就断了")
                    if whole and (len(raw) != size or sha and hashlib.sha256(raw).hexdigest() != sha):
                        raise ValueError("收到的文件和发布的不一样")
                    if raw[:2] != b"PK":
                        raise ValueError("收到的不是更新包，可能被公司网络拦下了")
                    if not whole and not _genuine(bytes(raw), info):
                        raise ValueError("收到的文件和发布的不一样")
                    return bytes(raw)
                except (OSError, http.client.HTTPException, ValueError) as e:
                    why = _reason(e)
                    engine.log(f"更新包没有下完（{name}，{urllib.parse.urlparse(url).hostname}，已收到 {len(raw) / 1e6:.1f} MB）：{why}（{type(e).__name__} {str(e)[:120]}）")
                    if time.monotonic() >= end:
                        raise ValueError("到 GitHub 的网络太慢，下载没有完成。" + BY_HAND) from e
                    if isinstance(e, ValueError):                    # 内容不对：收到的不能要
                        raw.clear()
                    if isinstance(e, ValueError) or isinstance(e, urllib.error.HTTPError) and e.code < 500:      # 再试也一样：这条不用了
                        lines.remove(line)
                        break
                if not whole or len(raw) - had < 65536:
                    break
                JOB["text"] = "网络断了，正在接着下载"
                time.sleep(1)
            JOB["text"] = "这条线路不通，正在换一条"
        if not lines:
            break
        time.sleep(min(3 * turn + 2, max(0, end - time.monotonic())))
    raise ValueError(f"下载没有成功：{why}。" + BY_HAND)


def check():
    """查最新版本。返回给页面显示的信息。"""
    rp = repo()
    if not rp:
        raise ValueError("还没有设置更新地址")
    try:
        j = json.loads(_get(f"{API}/repos/{rp}/releases/latest").decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ValueError({404: "这个仓库不存在，或者还没有发布过版本", 403: "查询太频繁，请过一会儿再试"}.get(e.code, f"更新服务器返回错误 {e.code}"))
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise ValueError(f"连不上更新服务器：{_reason(e)}。请检查网络") from e
    tag = str(j.get("tag_name") or "")
    if not re.fullmatch(r"[\w.\-+]{1,60}", tag):
        raise ValueError("最新版本的编号不对，请联系作者")
    pack = next((a for a in j.get("assets") or [] if a.get("name") == PACK), {})
    size, sha = pack.get("size"), re.fullmatch(r"sha256:([0-9a-f]{64})", str(pack.get("digest") or ""))
    info = {"asset": pack.get("id") if isinstance(pack.get("id"), int) else 0, "size": size if isinstance(size, int) else 0, "sha": sha.group(1) if sha else "", "latest": tag.lstrip("vV"), "tag": tag, "new": _ver(tag) > _ver(__version__), "notes": str(j.get("body") or "")[:4000], **notes(str(j.get("body") or "")[:4000]),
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


def ready():
    """文件已经换成新版、只差重启时，返回新版本号。"""
    try:
        with open(os.path.join(engine.ROOT, "mailbot", "__init__.py"), encoding="utf-8") as f:
            m = re.search(r'__version__ = "([\d.]+)"', f.read())
    except OSError:
        return ""
    return m.group(1) if m and _ver(m.group(1)) > _ver(__version__) else ""


def view():
    cfg = engine.load_config()
    u = cfg.get("update") or {}
    info = _state["info"] if _state["info"] and _state["info"]["repo"] == repo(cfg) else None
    return {"version": __version__, "repo": repo(cfg), "builtin": bool(REPO), "log": history(), "auto": u.get("auto", True), "info": info, "checked": _state["checked"], "job": dict(JOB), "ready": ready(),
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


def _need(raw):
    """需要哪些组件。换行和注释不同不算变，免得每次更新都白装一遍。"""
    return sorted(x.split("#")[0].strip() for x in raw.decode("utf-8", "replace").splitlines() if x.split("#")[0].strip())


def _progress(total):
    """下载进度的文字：知道总大小就给百分比和大约还要多久，不知道就只说收到了多少。"""
    t0 = time.monotonic()

    def show(n):
        used = time.monotonic() - t0
        if not total:
            JOB.update(text=f"正在下载，已收到 {n / 1e6:.1f} MB", pct=None)
            return
        left = used / n * max(total - n, 0)
        when = "" if used < 8 or n >= total else "，大约还要不到 1 分钟" if left < 60 else f"，大约还要 {round(left / 60)} 分钟"
        JOB.update(text=f"正在下载 {min(99, n * 100 // total)}%{when}", pct=min(99, n * 100 // total))
    return show


def start(tag, after):
    """在后台更新，页面关掉、刷新都不影响，随时能看到进度。装好后调用 after（重启后台）。"""
    if not _lock.acquire(blocking=False):
        return                                                 # 已经在更新：页面接着显示那一次的进度
    JOB.update(state="run", text="正在准备", error="", pct=0, to=str(tag).lstrip("vV"))

    def work():
        try:
            install(tag)
            JOB.update(state="done", text="已装好，正在重启")
        except Exception as e:
            engine.log(f"更新没有成功：{type(e).__name__} {e}")
            JOB.update(state="fail", text="", error=str(e) if isinstance(e, ValueError) else f"没有装上，还是原来的版本（{e}）")
        finally:
            _lock.release()
        if JOB["state"] == "done":
            after()
    threading.Thread(target=work, daemon=True).start()


def install(tag):
    """安装指定版本（必须是刚查到的那个）。"""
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
        JOB["text"] = "正在下载"
        raw = _download(info, _progress(info.get("size") or 0))
        tmp = os.path.join(engine.DATA, "update_tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        try:
            try:
                root = _unpack(raw, tmp)
            except zipfile.BadZipFile as e:
                raise ValueError("下载的更新包已损坏，请再试一次") from e
            JOB.update(text="正在等邮件同步完成", pct=99)
            if not engine._scan_lock.acquire(timeout=600):          # 同步到一半不换程序
                raise ValueError("邮件一直在同步，这次先不更新，请稍后再试")
            try:
                JOB["text"] = "正在安装"
                where = _replace(root)
            finally:
                engine._scan_lock.release()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    new = open(req, "rb").read() if os.path.exists(req) else b""
    if _need(new) != _need(old):                       # 新版本需要新的组件
        JOB["text"] = "正在安装新组件"
        _pip(req)
    elif new != old:                                   # 只是换行不同：装过的记录跟着换，启动脚本才不会以为没装过
        rec = os.path.join(os.path.dirname(sys.executable), "installed.txt")
        if os.path.exists(rec) and open(rec, "rb").read() == old:
            shutil.copy2(req, rec)
    engine.log(f"已更新到 {info['latest']}，旧程序备份在 {where}")
    return info


def _pip(req):
    """程序文件这时已经换好了，组件没装上也不能当成更新失败；只记下来，启动脚本下次会再装。"""
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check"]
                           + (["--user"] if _user_site() else []) + ["-r", req],
                           capture_output=True, timeout=300, creationflags=osutil.NO_WINDOW)
        if r.returncode:
            engine.log("新版本的组件没有装好：" + r.stderr.decode("utf-8", "replace")[-300:])
        elif not _user_site():                         # 启动脚本靠这份记录判断组件装没装过
            shutil.copy2(req, os.path.join(os.path.dirname(sys.executable), "installed.txt"))
    except (OSError, subprocess.TimeoutExpired) as e:
        engine.log(f"新版本的组件没有装好：{e}")
