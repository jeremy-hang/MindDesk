中文 | [English](README.en.md)

# MindDesk

把收件箱变成一张做得完的清单。MindDesk 在你自己的电脑上读邮件，找出哪些要你办、哪些要转给别人、哪天截止，提前写好草稿，等你看一眼再发。

![演示：逐个过待办，确认后发送，再把总表拆给各组](docs/images/demo.gif)

## 先试一下

不用填邮箱、不用 AI，邮件都是虚构的，什么都不会真的发出去。

- **macOS**：双击「演示MindDesk.command」
- **Windows**：双击「演示MindDesk.bat」
- 或者运行 `python3 run.py demo`，后面可以加岗位：`pm` 项目经理、`teacher` 老师、`sales` 销售、`hr` 人事、`service` 客服、`freelancer` 自由职业者

## 它能做什么

- **认出要办的事**：从邮件里找出待办、截止时间、要转发和要审批的，并写明为什么这样判断
- **逐个过**：一次只看一件，着急的已经写好草稿，用键盘就能发送、推迟或标记不用管
- **邮件智能处理**：看懂这封邮件该回复、转发还是分给多人，写好对应的草稿；一张总表按部门、班级、客户、负责人或任意一列拆开，每个人只收到自己那份
- **跟踪回复**：谁还没回、过没过期，点一下生成催办草稿
- **总结和报告**：每日总结、周报、会前准备、会议纪要
- **按岗位调整**：自带 6 个场景包，也可以自己加分类和识别词，导出给同事用
- **越用越合适**：记住你的写作习惯；同类邮件连续三次点「不用管」，以后就不再当成待办，随时可以改回来

| 工作台 | 邮件智能处理 |
|---|---|
| ![工作台](docs/images/home.png) | ![邮件智能处理](docs/images/split.png) |

## 安全和隐私

- 邮件、待办、记忆和设置都存在自己的电脑上，网页只有本机能打开
- 默认只存草稿。打开「允许发送邮件」后，每一封仍然要你在弹窗里确认收件人；AI 和自动任务不能发送
- 不删除、不移动你收到的邮件
- AI 是可选的，支持 OpenAI 兼容接口和 Claude，自己填地址和密钥。打开后，相关邮件和附件内容会发给你选的模型服务；关掉时只用本地规则

## 开始使用

| 系统 | 下载 | 打开 |
|---|---|---|
| Windows 10 / 11 | [下载 Windows 版](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-windows.zip) | 解压后双击「启动MindDesk.bat」，不用装 Python |
| macOS | [下载 Mac 版](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-mac.zip) | 解压后双击「启动MindDesk.command」。第一次会自动安装组件；系统提示安装「命令行开发者工具」时点安装，装完再双击一次 |

安装包没有付费签名，第一次打开系统可能会拦一下：

- **Windows** 提示「已保护你的电脑」：点「更多信息 → 仍要运行」
- **Mac** 提示无法打开：到「系统设置 → 隐私与安全性」，在页面下方点「仍要打开」

浏览器会打开 <http://127.0.0.1:8765>，按向导连接邮箱。运行中再双击一次就是关闭。

| 邮箱 | 支持情况 |
|---|---|
| QQ、网易 163 / 126、腾讯 / 网易 / 阿里企业邮箱、Gmail、iCloud、其他支持 IMAP 的邮箱 | Mac 和 Windows 都行。先在网页版里开启 IMAP，用授权码，不是登录密码 |
| Outlook.com、Microsoft 365、Exchange | 读取电脑上已登录的 Outlook，不用授权码。Windows 用 Outlook 经典版（classic），Mac 用旧版 Outlook |

## 更多

- [使用说明](使用说明.md) · [更新记录](CHANGELOG.md)
- [参与开发](CONTRIBUTING.md) · [怎么扩展](docs/扩展.md)：做场景包、加语言、接数据、接邮箱

## 联系开发者

使用中遇到问题、有想法，或者想一起完善，欢迎扫码联系。

| 微信公众号：识野 Insight | 个人微信：Jeremy |
|:---:|:---:|
| <img src="mailbot/static/qr-gzh.png" width="180" alt="微信公众号「识野 Insight」二维码"> | <img src="mailbot/static/qr-wechat.png" width="180" alt="个人微信二维码"> |

## 许可证

[MIT](LICENSE)
