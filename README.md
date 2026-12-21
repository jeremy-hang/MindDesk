<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mailbot/static/logo-full-dark.png">
  <img src="mailbot/static/logo-full-light.png" width="300" alt="MindDesk">
</picture>

### 本地运行的 AI 邮件工作台<br>找出要办的事，备好回复、转发和拆分，由你确认后发出

[![最新版本](https://img.shields.io/github/v/release/jeremy-hang/MindDesk?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC&color=4f46e5)](https://github.com/jeremy-hang/MindDesk/releases/latest)
[![测试](https://github.com/jeremy-hang/MindDesk/actions/workflows/check.yml/badge.svg)](https://github.com/jeremy-hang/MindDesk/actions/workflows/check.yml)
[![许可证](https://img.shields.io/badge/license-MIT-16a34a)](LICENSE)
[![平台](https://img.shields.io/badge/Windows%20%7C%20macOS-0f172a)](#开始使用)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab)](requirements.txt)
[![数据不出本机](https://img.shields.io/badge/%E6%95%B0%E6%8D%AE-%E4%B8%8D%E5%87%BA%E6%9C%AC%E6%9C%BA-0891b2)](#安全设计)

中文 | [English](README.en.md)

[开始使用](#开始使用) · [核心能力](#核心能力) · [安全设计](#安全设计) · [使用说明](使用说明.md) · [更新记录](CHANGELOG.md)

</div>

<br>

![工作台](docs/images/home.png)

## 为什么做 MindDesk

每天上百封邮件里，真正要你动手的往往只有几件，却混在通知、抄送和群发里。要办的事要自己摘，截止时间要自己记，一张总表要按部门拆开再一封封转发，发出去的邮件谁没回也得自己盯。

MindDesk 把这些重复劳动交给程序和 AI：读邮件、判断轻重、提前写好草稿、拆好附件、盯住回复。你只做判断和确认。

它和常见方案的区别：

| | 邮箱自带规则 | 云端 AI 邮件助手 | **MindDesk** |
|---|---|---|---|
| 邮件存在哪 | 邮件服务商 | 第三方云端 | **只在你自己的电脑上** |
| 能看懂邮件内容 | 只认关键词 | 能 | **能，也能不用 AI 只用本地规则** |
| 认出待办和截止时间 | 不能 | 部分 | **能，并写明依据** |
| 按列拆分 Excel，分别发给各负责人 | 不能 | 不能 | **能** |
| 从你的操作里找出可以自动化的规律 | 不能 | 少见 | **能** |
| 会不会替你把邮件发出去 | 规则会自动转发 | 有的会 | **默认不会，只放进草稿箱；要自动发，得你逐条打开** |
| 换哪个大模型 | 不适用 | 厂商指定 | **任选：Claude 或任何 OpenAI 兼容接口，包括公司内部模型** |

## 核心能力

### 1. 从收件箱里认出要办的事

每封邮件会被分成待办、需要转发、审批、仅供知悉、低优先级，截止时间从「周五下班前」「下周三上午」这类说法里解析出来，并且注明为什么这样判断。首页按紧急程度排出「今日工作建议」，日程和到期事项放在同一张日历上。

### 2. 逐个过，一次只看一件事

按 `逐个过`，每件事单独打开，着急的已经写好回复草稿。看一眼，用键盘决定：发送、明天再说、办完了、不用管。

![逐个过](docs/images/review.png)

### 3. 一封邮件，拆给多个人

收到一张总表、要分给各部门时，MindDesk 会识别该按哪一列拆（部门、地区、客户、负责人，任意一列都行），每个人只收到属于自己的那几行，附件、正文、收件人、抄送分别准备好。拆分前会核对每一行都分了出去，没对应上的会标出来。

![拆分分发](docs/images/split.png)

### 4. 自动化：从你的操作里找规律

同一个人定期发来的同一类邮件，你每次都拆分、转发或标重点，MindDesk 会把这些邮件的主题互相比对，找出不变的部分（日期、编号、轮次这类会变的内容自动排除），然后建议「以后这类邮件一到就自动处理」。开启 AI 后，由 AI 再挑选一遍并写明理由。

也可以直接跟 AI 说一句「小王每周发的销售周报，按部门拆好分给各部门负责人」，AI 认出发件人、主题和动作，填好让你确认。每条自动化写明每次的步骤：拆成几份、每份发给谁、抄送谁、带哪个附件，每一份的收件人和抄送都能单独改，也可以说一句「华东加抄送小李」让 AI 改。

认邮件用规则加 AI：主题关键词对得上就按规则，快而且准；同一个人发来、但主题换了说法的，AI 判断是不是同一类，认出来的会标明「AI 认出」。

自动化做好的草稿集中在一处，可以逐封预览，确认后一键发送；每条自动化的历史邮件、处理记录、发出情况都能查看。

![自动化](docs/images/automation.png)

### 5. 还有这些

- **AI 写作**：按往来记录起草回复、转发说明、催办邮件；记住你的写作习惯和签名
- **跟进回复**：你发出、要求对方回复的邮件，自动跟踪谁回了、谁没回、是否过期
- **日程和会议**：读取日历，会前自动汇总参会人最近的邮件和相关待办，会后整理纪要和跟进邮件
- **报告**：每日总结、周报、会议纪要，从勾选的邮件和待办生成
- **资料库**：邮件、附件、会议纪要自动整理成可检索的资料，AI 助理回答时可以引用
- **AI 助理**：直接问「今天先做什么」「张三最近找我什么事」，它查邮件、待办和日程作答，涉及操作只给按钮，由你点
- **工作场景**：内置项目经理、老师、销售、人事、客服、自由职业者 6 套场景，分类、识别词和回复模板跟着场景走；也可以让 AI 读你的邮件推荐场景
- **数据卡片**：把 Excel、网页报表、接口或 MCP 服务的数据接进工作台，自动画图，AI 回答时可以参考

## 安全设计

MindDesk 会接触你的全部邮件，所以安全边界写在代码里，并有自动测试守着，不靠设置项：

- **默认不自动发送**：AI、自动化、定时任务只把邮件放进草稿箱。你也可以允许某条自动化直接发出，要先打开总开关、再逐条核对收件人；AI 改不了这两个开关，拆分有疑问的会留在草稿箱。除此之外，发送只有一个入口：你在确认框里看过每封的收件人和抄送（外部地址会标出来）之后点确认，且需要先在设置里打开「允许发送邮件」
- **不删除、不移动**你收到的邮件，不改动你的日历
- **数据只在本机**：邮件、待办、记忆、设置都存在本地文件夹，网页只监听 `127.0.0.1`，同一网络里的其他电脑打不开
- **AI 可选**：关闭时全部用本地规则处理，邮件内容不离开电脑。开启时，只把处理当前任务需要的内容发给你自己选的模型服务，密钥只存在本机
- **开源可查**：所有代码公开，MIT 许可证

## 开始使用

### 先看演示

不用填邮箱、不用 AI，邮件都是虚构的，什么都不会真的发出去。

- **macOS**：双击「演示MindDesk.command」
- **Windows**：双击「演示MindDesk.bat」
- **命令行**：`python3 run.py demo`，可以加岗位：`pm` 项目经理、`teacher` 老师、`sales` 销售、`hr` 人事、`service` 客服、`freelancer` 自由职业者

### 安装

| 系统 | 下载 | 打开 |
|---|---|---|
| Windows 10 / 11 | [下载 Windows 版](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-windows.zip) | 解压后双击「启动MindDesk.bat」，已自带 Python |
| macOS | [下载 Mac 版](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-mac.zip) | 解压后双击「启动MindDesk.command」。第一次会自动安装组件；系统提示安装「命令行开发者工具」时点安装，装完再双击一次 |

安装包没有付费签名，第一次打开系统可能会拦一下：

- **Windows** 提示「已保护你的电脑」：点「更多信息 → 仍要运行」
- **Mac** 提示无法打开：到「系统设置 → 隐私与安全性」，在页面下方点「仍要打开」

浏览器会打开 <http://127.0.0.1:8765>，按向导连接邮箱、选择工作场景、开启 AI。运行中再双击一次就是关闭；不想用了，双击「卸载MindDesk」。有新版本时会在应用里提示，一键更新。

### 支持的邮箱

| 邮箱 | 连接方式 |
|---|---|
| Gmail、iCloud、QQ、网易 163 / 126、腾讯 / 网易 / 阿里企业邮箱，以及其他支持 IMAP 的邮箱 | Mac 和 Windows 都可以。先在网页版邮箱里开启 IMAP，用授权码登录（不是登录密码）。可以保存多个账号，随时切换 |
| Outlook.com、Microsoft 365、Exchange | 直接读取电脑上已登录的 Outlook，不用授权码。Windows 用 Outlook 经典版（classic），Mac 用旧版 Outlook |

### 支持的大模型

Claude，以及任何 OpenAI 兼容接口：DeepSeek、通义千问、豆包、Kimi、OpenAI、公司内部部署的模型等。可以保存多个，随时切换。

## 技术说明

- 后台是 Python 标准库写的本地服务，页面是原生 JavaScript，不依赖任何前端框架和云服务，依赖只有读写 Excel、PDF 的几个库
- 界面支持中文和英文，翻译放在一个文本词库里，加一种语言只需要复制一份翻译
- 场景包、语言、数据来源、邮箱都可以扩展，见 [怎么扩展](docs/扩展.md)
- 每次提交都在 Windows 和 macOS 上运行 150 多项自动测试，覆盖识别、拆分、安全边界和隐私检查

## 参与

- 退出、卸载、Outlook 弹窗、AI 用不了：先看 [常见问题](mailbot/static/faq.md)
- 遇到问题或有建议：[提 Issue](https://github.com/jeremy-hang/MindDesk/issues)
- 想参与开发：先看 [参与开发](CONTRIBUTING.md)

## 关于作者

杰瑞米（JeremyHang）。探索 AI 时代的组织形态与工作方式，让智能深入真实业务，连接信息、流程与人。其他项目见 [jeremyhang.online](https://jeremyhang.online)。

| 微信公众号：识野 Insight（产品更新） | 个人微信（问题反馈） |
|:---:|:---:|
| <img src="mailbot/static/qr-gzh.png" width="160" alt="微信公众号「识野 Insight」二维码"> | <img src="mailbot/static/qr-wechat.png" width="160" alt="个人微信二维码"> |

## 许可证

[MIT](LICENSE)
