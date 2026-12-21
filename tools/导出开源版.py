"""导出一份可以公开的干净副本：只含核心程序，不含你的数据、设置、行业插件和 Git 历史。

用法：python3 tools/导出开源版.py 目标文件夹
会拿你的通讯录、邮箱和分组名逐个比对，代码里还有真实姓名、邮箱或手机号就列出来，不导出。
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["run.py", "requirements.txt", "README.md", "README.en.md", "CHANGELOG.md", "CONTRIBUTING.md", "LICENSE", "使用说明.md", "启动MindDesk.command", "启动MindDesk.bat", "演示MindDesk.command", "演示MindDesk.bat", "卸载MindDesk.command", "卸载MindDesk.bat", ".gitignore", ".gitattributes"]
sys.path.insert(0, ROOT)
from mailbot.engine import CONFIG, STATE  # noqa: E402  数据可能换过位置，不能只看程序文件夹

SKIP = {"__pycache__", ".DS_Store"}
TEXT = (".py", ".js", ".css", ".html", ".md", ".txt", ".command", ".bat", ".json", ".yml")


def private_words():
    """从你自己的设置和记录里找出不该公开的词。"""
    out = set()
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return out
    people = list(cfg.get("directory") or []) + [c for p in cfg.get("groups") or cfg.get("provinces") or [] for c in p.get("contacts") or []]
    try:
        with open(STATE, encoding="utf-8") as f:
            people += [{"name": re.split(r"[(（/|\s]", m.get("sender_name") or "")[0], "email": m.get("sender")} for m in json.load(f).get("messages", {}).values()]
    except (OSError, ValueError):
        pass
    known = len(cfg.get("directory") or [])              # 通讯录里的两个字的姓名也查；只在来信里出现过的不查，容易和普通词撞上
    for i, x in enumerate(people):
        n, e = (x.get("name") or "").strip(), (x.get("email") or "").strip().lower()
        if re.fullmatch(r"[一-鿿]{2,4}" if i < known else r"[一-鿿]{3,4}", n) and n != cfg.get("my_name"):
            out.add(n)
        if "@" in e:
            out.add(e)
    dom = (cfg.get("account") or "").rsplit("@", 1)[-1].lower()
    if dom and dom not in ("qq.com", "163.com", "126.com", "gmail.com", "outlook.com", "icloud.com", "foxmail.com"):
        out.add(dom)
    return out


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    dest = os.path.abspath(os.path.expanduser(sys.argv[1]))
    if os.path.exists(dest) and os.listdir(dest):
        sys.exit("目标文件夹不是空的，请换一个")
    if subprocess.call([sys.executable, os.path.join(ROOT, "run.py"), "check"]):
        sys.exit("自动检查没有通过，先修好再导出")
    src = [f for f in FILES if os.path.isfile(os.path.join(ROOT, f))]
    for top in ("mailbot", "tools", "tests", "docs", ".github"):
        for base, ds, fs in os.walk(os.path.join(ROOT, top)):
            ds[:] = [d for d in ds if d not in SKIP]
            src += [os.path.relpath(os.path.join(base, n), ROOT) for n in fs if n not in SKIP and not n.endswith(".pyc")]
    words, bad = private_words(), []
    for f in src:
        if f.endswith(TEXT):
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    low = line.lower()
                    hit = [w for w in words if w in low] + re.findall(r"(?<![\d.])1[3-9]\d{9}(?!\d)", line) + re.findall(r"\bsk-[A-Za-z0-9]{16,}", line)
                    bad += [f"  {f}:{i}  {w}" for w in hit]
    if bad:
        sys.exit("这些地方可能有真实信息，请先改掉：\n" + "\n".join(bad[:60]))
    for f in src:
        os.makedirs(os.path.dirname(os.path.join(dest, f)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), os.path.join(dest, f))
    print(f"已导出 {len(src)} 个文件到 {dest}")
    print("公开前还要做的：在 mailbot/__init__.py 的 REPO 里填上仓库地址；在新文件夹里重新 git init，不要带上原来的历史。")


if __name__ == "__main__":
    main()
