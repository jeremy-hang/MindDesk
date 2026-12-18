"""发布到 GitHub 时用的说明：从 CHANGELOG.md 里取出这一版（主要更新 + 改进和修复）。
用法：python tools/release_notes.py v1.2.7 > notes.md"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mailbot.update import section  # noqa: E402

text = section(sys.argv[1])
if not text:
    sys.exit(f"CHANGELOG.md 里没有 {sys.argv[1]} 这一版的说明")
sys.stdout.reconfigure(encoding="utf-8")
print(text)
