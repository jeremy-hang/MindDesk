#!/bin/bash
# 双击开关：关着就打开 MindDesk 并扫描一次邮件，运行中就关闭
SRC="$0"
while [ -L "$SRC" ]; do          # 从桌面快捷方式打开时，找到真正的项目文件夹
  DIR="$(cd -P "$(dirname "$SRC")" && pwd)"
  SRC="$(readlink "$SRC")"
  case "$SRC" in /*) ;; *) SRC="$DIR/$SRC" ;; esac
done
cd -P "$(dirname "$SRC")" || exit 1
PY=/usr/bin/python3
unset PYTHONHOME PYTHONPATH          # 电脑上别的 Python 留下的设置会让这里读错组件
"$PY" -c "import openpyxl, xlrd" 2>/dev/null || { echo "第一次运行，正在安装读表格的组件……"; "$PY" -m pip install -q --user -r requirements.txt || echo "组件没有装好，读取表格附件会受影响，请检查网络后重新双击。"; }
if [ "$1" = demo ]; then exec "$PY" run.py demo; fi
if [ "$1" = uninstall ]; then exec "$PY" run.py uninstall; fi
"$PY" run.py toggle
