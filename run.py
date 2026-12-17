#!/usr/bin/env python3
"""MindDesk 命令入口。

  python3 run.py open          打开看板（必要时启动），并开始一次扫描
  python3 run.py toggle        开关：运行中就关闭，关着就打开（双击「启动MindDesk」用的就是它）
  python3 run.py stop          关闭看板（重启电脑后会自动再打开）
  python3 run.py scan          扫描邮件（--full 重新扫描整个范围，--dry 试运行不写 Outlook）
  python3 run.py briefing      立即生成晨报（草稿 + 打开网页）
  python3 run.py serve         启动看板服务
  python3 run.py install       安装：看板常驻（开机自动启动，按设置的间隔自动扫描）
  python3 run.py uninstall     卸载看板常驻
  python3 run.py demo [场景]  演示：虚构邮箱，不用填任何东西，不碰你的数据（场景：pm、teacher、sales、hr、service、freelancer）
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
from mailbot import engine, osutil  # noqa: E402


def _port():
    return engine.load_config().get("web_port", 8765)


def _server_up():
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
    if _server_up():
        return True
    from mailbot import schedule
    schedule.install_web(engine.load_config())
    for _ in range(20):
        time.sleep(0.5)
        if _server_up():
            return True
    osutil.spawn([sys.executable, os.path.abspath(__file__), "serve"])      # 常驻服务不可用时，直接后台启动
    for _ in range(20):
        time.sleep(0.5)
        if _server_up():
            return True
    return False


def _wait_down(secs):
    for _ in range(secs * 2):
        if not _server_up():
            return True
        time.sleep(0.5)
    return not _server_up()


def stop_server():
    """关闭看板。先停常驻服务；如果是直接后台启动的，确认是本程序后再结束它。"""
    from mailbot import schedule
    schedule.stop_web()
    if _wait_down(8):
        return True
    import signal
    me = os.path.abspath(__file__)
    for pid, cmd in osutil.listeners(_port()):
        if me.lower() in cmd.lower() and "serve" in cmd:
            os.kill(pid, signal.SIGTERM)
    return _wait_down(5)


def _scanning():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_port()}/api/scan_status", timeout=2) as r:
            return bool(json.loads(r.read().decode()).get("running"))
    except Exception:
        return False


def _stale():
    """正在运行的后台是不是旧版本（启动之后代码又更新过）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_port()}/api/data", timeout=20) as r:
            return json.loads(r.read().decode()).get("stale", True)
    except Exception:
        return False


def toggle():
    if not _server_up():
        print("正在打开 MindDesk……")
        open_board()
        return
    stale = _stale()
    if _scanning():
        print("MindDesk 正在扫描邮件，等它完成再继续（最多等 2 分钟）……")
        for _ in range(60):
            if not _scanning():
                break
            time.sleep(2)
        else:
            print("还没扫描完，这次先不动它。请过一会儿再双击。")
            return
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
        print("没有启动成功，请再试一次。")
        return
    try:
        _post("/api/scan")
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
    url = f"http://127.0.0.1:{port}"
    print(f"演示已打开：{url}  （关掉这个窗口就结束，不会碰你的邮箱和数据）", flush=True)
    if not os.environ.get("MINDDESK_NO_OPEN"):
        osutil.open_path(url)
    web.serve(port)


def main():
    osutil.setup()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "open"
    if cmd == "demo":
        return demo(*sys.argv[2:3])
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
        import subprocess
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
        sys.exit(max(subprocess.call([sys.executable, os.path.join(here, f)]) for f in sorted(os.listdir(here)) if re.fullmatch(r"test_\w+\.py", f)))
    elif cmd == "install":
        from mailbot import schedule
        cfg = engine.load_config()
        print("看板常驻：", "成功" if schedule.install_web(cfg) else "失败")
    elif cmd == "uninstall":
        from mailbot import schedule
        schedule.uninstall()
        print("已卸载看板常驻")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
