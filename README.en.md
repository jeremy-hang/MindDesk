[中文](README.md) | English

# MindDesk

Turn your inbox into a list you can finish. MindDesk runs on your own computer, reads your mail, works out what you need to do, what to pass on and when it is due, and drafts replies for you to check before anything is sent.

![Demo: review tasks one by one, confirm, then split a sheet between teams](docs/images/demo.gif)

## Try it first

No mailbox and no AI needed. Every email in the demo is made up and nothing is really sent.

```bash
python3 run.py demo
```

You can add a role: `pm`, `teacher`, `sales`, `hr`, `service` or `freelancer`. On macOS you can also double-click `演示MindDesk.command`, on Windows `演示MindDesk.bat`. The demo emails are in Chinese; the interface follows your browser language and can be changed in Settings.

## What it does

- **Finds the work in your mail**: tasks, due dates, things to pass on and approvals, each with the reason it was picked
- **Review one by one**: one item at a time, urgent ones already drafted, all from the keyboard
- **Smart email handling**: works out whether an email needs a reply, a forward or a split, and prepares the draft. It splits a master sheet by team, class, customer, owner or any other column, so each person only gets their own rows
- **Tracks replies**: who hasn't answered, what is overdue, and a one-click reminder draft
- **Summaries and reports**: daily summary, weekly report, meeting prep and minutes
- **Fits your job**: six role packs, plus your own categories and keywords that you can export and share
- **Learns from you**: remembers your writing style, and stops turning a kind of email into a task after you dismiss it three times in a row. You can undo this at any time

| Home | Smart email handling |
|---|---|
| ![Home](docs/images/home-en.png) | ![Smart email handling](docs/images/split-en.png) |

## Safety and privacy

- Mail, tasks, memory and settings stay on your computer, and only that computer can open the page
- Only drafts are saved by default. With sending turned on, you still confirm the recipients of every email. AI and scheduled jobs cannot send
- It never deletes or moves mail you receive
- AI is optional. It works with Claude and any OpenAI-compatible API, using your own address and key. When it is on, the relevant mail and attachments are sent to the service you chose. When it is off, only local rules are used

## Getting started

| System | Download | Open |
|---|---|---|
| Windows 10 / 11 | [Download for Windows](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-windows.zip) | Unzip and double-click `启动MindDesk.bat`. Python is included |
| macOS | [Download for Mac](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-mac.zip) | Unzip and double-click `启动MindDesk.command`. If macOS offers to install the command line developer tools, accept and double-click again when done |

The packages are not code-signed. Windows may show "Windows protected your PC": choose More info, then Run anyway. On a Mac, go to System Settings > Privacy & Security and choose Open Anyway.

Your browser opens <http://127.0.0.1:8765>. Follow the steps to connect a mailbox. Double-click again to stop MindDesk.

| Mailbox | Support |
|---|---|
| Gmail, iCloud, QQ, NetEase, Tencent / Alibaba business mail and other IMAP mailboxes | macOS and Windows. Turn on IMAP and use an app password, not your login password |
| Outlook.com, Microsoft 365, Exchange | Reads the Outlook already signed in on your computer, no app password needed. Windows: Outlook (classic). Mac: legacy Outlook |

## More

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) (Chinese) · [MIT license](LICENSE)

## Contact

| WeChat official account | WeChat |
|:---:|:---:|
| <img src="mailbot/static/qr-gzh.png" width="180" alt="WeChat official account QR code"> | <img src="mailbot/static/qr-wechat.png" width="180" alt="WeChat QR code"> |
