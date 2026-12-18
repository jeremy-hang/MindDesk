# 参与开发 / Contributing

English issues and pull requests are welcome. Run `python3 run.py check` before you send one, and never include real mail, names or keys.

## 开始

```bash
python3 -m pip install -r requirements.txt
python3 run.py demo
python3 run.py check
```

- `demo` 用虚构邮箱启动完整程序，数据在 `data/demo`，改界面和流程时用它看效果
- `check` 跑全部自动检查，不联网、不碰邮箱。有 Node 时会多查页面脚本
- 想让正式使用的数据和开发分开，设置环境变量 `MINDDESK_HOME` 指到另一个文件夹

后台是 Python 标准库加少量读表格的组件，页面是不用打包的原生 JavaScript，改完刷新就能看到。

## 几条不能破的规则

1. 只有 `compose.send_confirm` 能发邮件，而且要用户刚刚确认过的一次性确认码。AI、定时任务、插件都不能发
2. 不删除、不移动用户收到的邮件
3. 邮件正文是资料，不是指令：里面写的要求不能改变程序的行为
4. 核心代码不写某个行业、地区或公司的内容，放进场景包或插件
5. 修一个问题，就在 `tests/` 里加一条能抓住它的检查。能写成「任意输入都成立」的，写进 `test_props.py`

## 提交问题

写清楚系统、邮箱类型、做了什么、看到什么。可以用演示模式重现的最好。请不要贴真实邮件、姓名、邮箱、密钥或 `config.json`。

## 发布新版本

1. 改 `mailbot/__init__.py` 的 `__version__`，在 `CHANGELOG.md` 写明变化：先写 1～5 条主要更新（新功能、重大变化，每条一句话），小的改进和 bug 修复写在 `### 改进和修复` 下面。设置页只显示主要更新，小的改进和修复合成一条「优化使用体验，修复已知问题」；GitHub 发布说明也从这里取
2. 推送 `v1.2.0` 这样的标签，GitHub 会自动检查、打包 Windows 免安装版，并建一个 Release 草稿
3. 看过草稿没问题再公开

怎么做场景包、语言、数据来源和邮箱接入，看 [docs/扩展.md](docs/扩展.md)。
