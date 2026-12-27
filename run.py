#!/usr/bin/env python3
"""MindDesk 命令入口。

  python3 run.py open          打开看板（必要时启动），并开始一次扫描
  python3 run.py toggle        开关：运行中就关闭，关着就打开（双击「启动MindDesk」用的就是它）
  python3 run.py stop          关闭看板（重启电脑后会自动再打开）
  python3 run.py scan          扫描邮件（--full 重新扫描整个范围，--dry 试运行不写 Outlook）
  python3 run.py briefing      立即生成晨报（草稿 + 打开网页）
  python3 run.py serve         启动看板服务
  python3 run.py install       安装：看板常驻（开机自动启动，按设置的间隔自动扫描）
  python3 run.py uninstall     卸载：退出后台、取消开机启动，再问要不要删除本机数据
  python3 run.py demo [场景]  开发用：虚构邮箱，自动检查也靠它，不碰你的数据（场景：pm、teacher、sales、hr、service、freelancer）
  python3 run.py check         自动检查：改完代码后核对以前出过的问题有没有再出现（不联网、不碰邮箱和数据）
"""
import json
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.argv[1:2] == ["demo"]:                       # 演示用单独的数据文件夹，要在载入程序前定好
    os.environ["MINDDESK_HOME"] = os.environ.get("MINDDESK_DEMO_HOME") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "demo")
    os.environ.pop("MAILBOT_STATE", None)
from mailbot import engine, osutil, place  # noqa: E402


def _port():
    if place.missing() or not os.path.exists(engine.CONFIG):       # 还没设置过：别为了看端口就建出一份空设置
        return 8765
    return engine.load_config().get("web_port", 8765)


def _server_up():
    if osutil.port_idle(_port()):
        return False
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{_port()}/api/scan_status", timeout=2)
        return True
    except Exception:
        return False


def _post(path, data=None):
    req = urllib.request.Request(f"http://127.0.0.1:{_port()}{path}", data=json.dumps(data or {}).encode(),
                                 headers={"X-Mailbot": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode())


def ensure_server():
    if not _take_over():
        return False
    if _server_up():
        return True
    if _ours():                     # 后台还在、却没有回应：多等一会，仍不回应就结束它，不然新的占不到端口
        if _wait_up(5):
            return True
        _kill()
        _wait_down(5)
    from mailbot import schedule
    schedule.install_web(engine.load_config())
    for _ in range(50):
        time.sleep(0.2)
        if _server_up():
            return True
    osutil.spawn([sys.executable, os.path.abspath(__file__), "serve"])      # 常驻服务不可用时，直接后台启动
    for _ in range(50):
        time.sleep(0.2)
        if _server_up():
            return True
    return False


def _wait_up(secs):
    for _ in range(secs * 2):
        if _server_up():
            return True
        time.sleep(0.5)
    return False


def _ours():
    """占着端口的本程序后台进程（别的程序不算）。"""
    me = os.path.abspath(__file__).lower()
    return [pid for pid, cmd in osutil.listeners(_port()) if me in cmd.lower() and "serve" in cmd]


def _others():
    """占着端口的、别的文件夹里的 MindDesk（多半是以前下载的旧版）：[(进程号, 文件夹)]，文件夹已经删了的是空。"""
    import socket
    from mailbot import schedule
    if osutil.port_idle(_port()):
        return []
    try:                            # 端口上什么都没有就不用细查（在 Windows 上查进程要一两秒）
        socket.create_connection(("127.0.0.1", _port()), timeout=2).close()
    except OSError:
        return []
    out, mine = [], os.path.dirname(os.path.abspath(__file__))
    for pid, cmd in osutil.listeners(_port()):
        d = schedule.folder_of(cmd)
        if d and not place._same(d, mine):
            out.append((pid, d))
        elif not d and mine.lower() not in cmd.lower() and re.search(r'run\.py"*\s+serve\b', cmd) and _looks_ours():
            out.append((pid, ""))
    return out


def _looks_ours():
    """端口上回应的是不是 MindDesk 的页面。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_port()}/", timeout=3) as r:
            return b"<title>MindDesk" in r.read(3000)
    except Exception:
        return False


def _stop_others():
    """让别的文件夹里的 MindDesk 退出。没有就直接算成功。"""
    old = _others()
    if not old:
        return True
    from mailbot import schedule
    try:                            # 新一些的版本会先把手上的草稿写完再退出
        _post("/api/quit")
        _wait_down(22)
    except Exception:
        pass
    schedule.stop_web()
    for pid, _ in _others():        # 重新认一遍：只结束确认是 MindDesk 的
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    return _wait_down(8) and not _others()


def _take_over():
    """新版下载到另一个文件夹时：关掉还在运行的旧版，并接着用旧版的设置和数据。"""
    from mailbot import schedule
    old = _others()
    was = next((d for _, d in old if d), "")
    if old:
        print("另一个文件夹里的 MindDesk 正在运行，先关掉它：" + (was or "（那个文件夹已经删了）"))
        if not _stop_others():
            print("旧的没有关掉。请重启电脑后，再双击这个文件夹里的「启动MindDesk」。")
            return False
    if not place.fresh():
        return True
    was = was or schedule.registered()
    if was and place.home_of(was) and not place._same(was, engine.ROOT):
        print("正在沿用原来的设置和数据（原来的文件夹不动）：" + was)
        try:
            place.adopt(was)
        except (OSError, ValueError) as e:
            print(f"没有复制成功：{e}\n先不打开新版，免得从头开始。原来的数据没有动。")
            return False
        engine.use_home()
    return True


def _kill():
    import signal
    for pid in _ours():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _wait_down(secs):
    for _ in range(secs * 2):
        if not _server_up():
            return True
        time.sleep(0.5)
    return not _server_up()


def stop_server():
    """关闭看板。先请它自己退出（正在扫描也能停），不回应再结束进程。"""
    if not _stop_others():
        return False
    try:
        _post("/api/quit")
        if _wait_down(22):
            return True
    except Exception:               # 旧版后台没有这个接口，或者已经卡住
        pass
    from mailbot import schedule
    schedule.stop_web()
    if osutil.MAC and _wait_down(5):
        return True
    _kill()
    return _wait_down(5) and not _ours()


def _stale():
    """正在运行的后台是不是旧版本（启动之后代码又更新过）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_port()}/api/ping", timeout=20) as r:
            return json.loads(r.read().decode()).get("stale", True)
    except Exception:
        return False


def toggle():
    if _others():                   # 运行着的是别处的旧版：换成这一份，而不是只关掉
        open_board()
        return
    if not _server_up():
        print("正在打开 MindDesk……")
        open_board()
        return
    stale = _stale()
    if stale:
        print("MindDesk 有更新，正在重启……")
        if stop_server():
            open_board()
        else:
            print("没有重启成功，请再试一次。")
        return
    print("正在关闭 MindDesk……")
    print("已关闭。再双击一次就会打开。" if stop_server() else "没有关闭成功，请再试一次。")


def open_board():
    if not ensure_server():
        who = [cmd.strip()[:120] for _, cmd in osutil.listeners(_port())]
        print("没有启动成功，请再试一次。" + (f"\n端口 {_port()} 正被这个程序占用：{who[0]}" if who else ""))
        return
    try:
        _post("/api/scan", {"auto": True})
    except Exception:
        pass
    osutil.open_path(f"http://127.0.0.1:{_port()}")
    print("已打开。再双击一次就会关闭。")


def _demo_ready(mails):
    """演示没有接大模型：用场景包里写好的几封，展示「草稿已备好」是什么样。"""
    from mailbot import compose, flow
    st = engine.load_state()
    for t in st["todos"].values():
        mid = flow.mail_of(t, st)
        text = next((m["ready"] for m in mails if m.get("ready") and m["subject"] == st["messages"][mid]["subject"]), None)
        if text:
            flow.keep(st, t, {"mid": mid, "time": engine.now().isoformat(), "act": "reply", "say": "已按邮件内容写好回复，请核对"}, dict(compose.start(mid)["draft"], action="reply", body=text))
    engine.save_state(st)


def demo(scene="pm"):
    """虚构邮箱的完整演示。数据放在 data/demo，每次从头开始。"""
    from mailbot import defaults, demobox, scenes, web
    if not os.environ.get("MINDDESK_HOME") or os.path.basename(engine.HOME) != "demo":
        sys.exit("演示模式要用单独的数据文件夹")             # 绝不能写到真实数据里
    import shutil
    shutil.rmtree(engine.HOME, ignore_errors=True)
    os.makedirs(engine.DATA)
    pack = scenes.read(scene)
    port = int(os.environ.get("MINDDESK_PORT") or 8766)
    cfg = scenes.apply(defaults.fill_defaults({"account": demobox.ME, "my_name": "小明", "setup_done": True, "mail": {"kind": "demo"}, "sent_folder_id": 1, "calendar_id": 1,
                                              "web_port": port, "notify": False, "briefing_open_web": False, "allow_send_after_confirm": True}), scene)
    cfg["directory"] = [dict(p, id=f"d{i}", relay="to" if p["groups"] else "", note="", phone="") for i, p in enumerate(pack["demo"]["people"]) if p["title"]]
    engine.save_config(cfg)
    demobox.fill(pack["demo"])
    engine.scan()
    demobox.arrive()
    engine.scan(full=True)
    _demo_ready(pack["demo"]["mails"])
    if os.environ.get("MINDDESK_WITH_STDIN"):          # 自动检查启动的：那边结束了（哪怕是被强行中断），这里跟着退出
        import threading
        threading.Thread(target=lambda: (sys.stdin.buffer.read(), os._exit(0)), daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    print(f"演示已打开：{url}  （关掉这个窗口就结束，不会碰你的邮箱和数据）", flush=True)
    if not os.environ.get("MINDDESK_NO_OPEN"):
        osutil.open_path(url)
    web.serve(port)


def uninstall():
    from mailbot import schedule
    print("正在退出 MindDesk……")
    ok = not (_server_up() or _ours() or _others()) or stop_server()
    schedule.uninstall()
    print("已取消开机启动。")
    if not ok:
        print("后台没有退出成功，数据没有动。请重启电脑，再运行一次卸载。")
        return
    print("后台已退出。")
    if place.missing():
        print(f"数据文件夹现在找不到，没有动它：{engine.HOME}")
    elif sys.stdin and sys.stdin.isatty():
        print("\n要不要把本机数据也删掉？位置：" + engine.HOME + "\n包括待办、资料库、下载的附件、邮箱授权码和 AI 密钥。删除后不能恢复，邮箱里的邮件不受影响。")
        if input("输入「删除」并回车就删掉；直接回车则保留：").strip() == "删除":
            import shutil
            shutil.rmtree(engine.DATA, ignore_errors=True)
            if os.path.exists(engine.CONFIG):
                os.remove(engine.CONFIG)
            if os.path.exists(engine.POINTER) and not os.path.exists(engine.DATA):
                os.remove(engine.POINTER)
            if osutil.MAC:
                shutil.rmtree(schedule.LOG_DIR, ignore_errors=True)
            print("没有删干净，请关掉打开着的附件，再手动删除 data 文件夹。" if os.path.exists(engine.DATA) else "本机数据已删除。")
        else:
            print("数据保留着，以后还能接着用。")
    print("\n最后把整个 MindDesk 文件夹删掉，就卸载干净了：" + engine.ROOT)


def check(only=()):
    """跑全部检查，几份同时跑（各用各的临时文件夹，互不影响）；后面写名字就只跑那几份，比如 check props boxes。"""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor, as_completed
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
    fs = [f for f in os.listdir(here) if re.fullmatch(r"test_\w+\.py", f) and (not only or any(f in (x, f"test_{x}.py") for x in only))]
    if not fs:
        sys.exit("没有这份检查：" + "、".join(only))
    fs.sort(key=lambda f: -os.path.getsize(os.path.join(here, f)))          # 大的先跑，最后不用干等它
    t0, bad = time.time(), []

    def one(f):
        t = time.time()
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(here, f)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return f, r.returncode, r.stdout.decode("utf-8", "replace"), time.time() - t
    with ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as pool:      # 留一半给你干别的
        for job in as_completed([pool.submit(one, f) for f in fs]):
            f, code, text, sec = job.result()
            n = re.findall(r"^Ran (\d+) test", text, re.M)
            if code or not n:                                               # 中途崩掉、一条都没跑到的也算没过
                bad.append(f)
                print(f"✘ {f}（{sec:.0f} 秒）没有通过：\n{text}", flush=True)
            else:
                print(f"✔ {f}：{n[-1]} 项，{sec:.0f} 秒", flush=True)
    print(f"\n{len(fs) - len(bad)}/{len(fs)} 份通过，用时 {time.time() - t0:.0f} 秒" + (f"。没有通过：{'、'.join(sorted(bad))}" if bad else ""))
    sys.exit(1 if bad else 0)


def main():
    osutil.setup()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "open"
    if cmd == "demo":
        return demo(*sys.argv[2:3])
    if place.missing() and cmd == "serve":                 # 开机时移动硬盘、网络盘可能还没连上：等它，不能当成新用户从头开始
        for i in range(10 ** 9):
            if i == 12:
                osutil.notify("MindDesk 还没启动", f"找不到数据文件夹：{engine.HOME}")
            time.sleep(5)
            if not place.missing():
                break
    if place.missing() and cmd not in ("uninstall", "check"):
        print(f"找不到数据文件夹：{engine.HOME}\n如果它在移动硬盘或网络盘上，请先连好再打开。\n"
              f"如果已经不要那份数据了，删掉这个文件就会从头开始：{engine.POINTER}")
        return
    if cmd == "serve":
        from mailbot import web
        web.serve(_port())
    elif cmd == "scan":
        if _server_up() and "--dry" not in sys.argv:          # 后台开着就让后台扫，两个进程不同时改数据
            print(_post("/api/scan", {"full": "--full" in sys.argv}))
        else:
            print(engine.scan(full="--full" in sys.argv, dry_run="--dry" in sys.argv))
    elif cmd == "briefing":
        ensure_server()
        print(engine.make_briefing(force=True))
    elif cmd == "open":
        open_board()
    elif cmd == "toggle":
        toggle()
    elif cmd == "stop":
        print("已关闭" if stop_server() else "没有关闭成功")
    elif cmd == "check":                                  # 改完代码跑一遍：以前出过的问题有没有再出现
        check(sys.argv[2:])
    elif cmd == "install":
        from mailbot import schedule
        cfg = dict(engine.load_config(), autostart=True)
        engine.save_config(cfg)
        print("看板常驻：", "成功" if schedule.install_web(cfg) else "失败")
    elif cmd == "uninstall":
        uninstall()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
