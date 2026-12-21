"""打包 Windows 免安装版：程序 + 自带的 Python + 组件，解压后双击「启动MindDesk.bat」就能用。

只在 Windows 上运行（GitHub Actions 的 release 流程会自动跑）：python tools/make_portable.py MindDesk-windows.zip
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMBED = "3.12.10"          # 自带的 Python 版本：python.org 上要有 embed-amd64.zip 的（只出源码的维护版没有）
SKIP = {".git", ".github", ".venv", "data", "config.json", "data-location.json", "docs", "__pycache__", ".DS_Store", "runtime"}


def main():
    if sys.platform != "win32" or len(sys.argv) != 2:
        sys.exit(__doc__)
    out, ver = os.path.abspath(sys.argv[1]), EMBED
    with tempfile.TemporaryDirectory() as tmp:
        app = os.path.join(tmp, "MindDesk")
        shutil.copytree(ROOT, app, ignore=lambda d, ns: [n for n in ns if n in SKIP or n.endswith((".pyc", ".zip"))])
        rt = os.path.join(app, "runtime")
        with urllib.request.urlopen(f"https://www.python.org/ftp/python/{ver}/python-{ver}-embed-amd64.zip", timeout=120) as r:
            zipfile.ZipFile(io.BytesIO(r.read())).extractall(rt)
        site = os.path.join(rt, "Lib", "site-packages")
        # 精简版 Python 默认不找第三方组件，在它的路径文件里加上；pip 也带着，以后更新组件用
        pth = next(n for n in os.listdir(rt) if n.endswith("._pth"))
        with open(os.path.join(rt, pth), "a", encoding="ascii") as f:
            f.write("\nLib\\site-packages\nimport site\n")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--target", site, "pip", "-r", os.path.join(ROOT, "requirements.txt")])
        shutil.copy2(os.path.join(ROOT, "requirements.txt"), os.path.join(rt, "installed.txt"))
        subprocess.check_call([os.path.join(rt, "python.exe"), "-c", "import openpyxl, xlrd, pypdf, dateutil, tzdata, pythoncom, win32com.client.dynamic as d; d.Dispatch('Scripting.FileSystemObject')"])
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for base, _, fs in os.walk(app):
                for n in fs:
                    p = os.path.join(base, n)
                    z.write(p, os.path.relpath(p, tmp))
    print(f"已打包：{out}（{os.path.getsize(out) / 1e6:.0f} MB）")


if __name__ == "__main__":
    main()
