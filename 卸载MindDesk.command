#!/bin/bash
# 双击卸载：退出后台、取消开机启动，再问要不要删除本机数据
exec "$(cd -P "$(dirname "$0")" && pwd)/启动MindDesk.command" uninstall
