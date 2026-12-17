#!/bin/bash
# 双击体验：虚构的邮箱，不用填任何东西，不碰你的数据。关掉窗口就结束
exec "$(cd -P "$(dirname "$0")" && pwd)/启动MindDesk.command" demo
