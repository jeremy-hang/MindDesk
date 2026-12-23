<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mailbot/static/logo-full-dark.png">
  <img src="mailbot/static/logo-full-light.png" width="300" alt="MindDesk">
</picture>

### A local-first AI email workbench<br>It finds the work in your inbox and prepares every reply, forward and split for you to approve

[![Latest release](https://img.shields.io/github/v/release/jeremy-hang/MindDesk?color=4f46e5)](https://github.com/jeremy-hang/MindDesk/releases/latest)
[![Tests](https://github.com/jeremy-hang/MindDesk/actions/workflows/check.yml/badge.svg)](https://github.com/jeremy-hang/MindDesk/actions/workflows/check.yml)
[![License](https://img.shields.io/badge/license-MIT-16a34a)](LICENSE)
[![Platform](https://img.shields.io/badge/Windows%20%7C%20macOS-0f172a)](#getting-started)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab)](requirements.txt)
[![Local first](https://img.shields.io/badge/data-stays%20on%20your%20computer-0891b2)](#safety-by-design)

[中文](README.md) | English

[Getting started](#getting-started) · [Features](#features) · [Safety](#safety-by-design) · [Changelog](CHANGELOG.md) (Chinese)

</div>

<br>

![Home](docs/images/home-en.png)

## Why MindDesk

Out of a hundred emails a day, only a handful need you, and they are buried in notifications, CCs and mailing lists. You pick out the tasks yourself, keep track of due dates yourself, split a master sheet by team and forward each part by hand, and chase people who haven't replied.

MindDesk hands that repetitive work to software and AI. It reads your mail, sorts what matters, drafts replies in advance, splits attachments and keeps an eye on replies. You make the decisions and approve.

How it compares:

| | Mailbox rules | Cloud AI email assistants | **MindDesk** |
|---|---|---|---|
| Where your mail lives | Your provider | A third-party cloud | **Only on your own computer** |
| Understands the content | Keywords only | Yes | **Yes, and works with local rules when AI is off** |
| Finds tasks and due dates | No | Partly | **Yes, and shows why** |
| Splits an Excel sheet by column and sends each person their rows | No | No | **Yes** |
| Spots patterns in what you do and suggests automations | No | Rarely | **Yes** |
| Sends mail on its own | Rules auto-forward | Some do | **Not by default, it only saves drafts. Automatic sending has to be turned on for each automation** |
| Choice of model | n/a | Fixed by the vendor | **Yours: Claude or any OpenAI-compatible API, including in-house models** |

## Features

### 1. Finds the work in your inbox

Every email is sorted into tasks, things to forward, approvals, FYI or low priority. Due dates are parsed from phrases like "before Friday close of business", and each decision comes with its reason. Home ranks the most urgent items as Today's focus and puts meetings and due dates on one calendar.

### 2. Review one item at a time

Press `Review one by one` to open each item on its own, with replies already drafted for urgent ones. Glance at it and decide from the keyboard: send, snooze, done or dismiss.

![Review one by one](docs/images/review-en.png)

### 3. One email, split for many people

When a master sheet needs to go out to several teams, MindDesk works out which column to split by (team, region, customer, owner, any column) so each person gets only their rows, each with its own attachment, body, recipients and CC. Before anything is created it checks that every row went somewhere and flags anything that didn't match.

![Split & send](docs/images/split-en.png)

### 4. Automation that learns from you

If you split, forward or star the same kind of email from the same person every time, MindDesk compares those subjects, keeps the part that stays the same (dates, numbers and rounds drop out on their own) and suggests handling that kind automatically. With AI on, the model reviews the suggestions and explains each one.

You can also just tell the AI: "split Alex's weekly sales report by department and send each part to its owner". It works out the sender, subject and action, and fills them in for you to confirm. Each automation spells out its steps: how many parts, who gets each one, who is copied and which attachment goes with it. You can change the recipients and CC of any part, or just tell the AI "CC Sam on the East part".

Matching combines rules and AI. A subject keyword match is handled by the rule, fast and exact. When the same person sends the same kind of email under a different subject, the AI decides whether it belongs, and marks it "AI match".

Drafts made by automations wait in one place. Preview each one, then send them all at once after confirming. Every automation shows its past emails, what it did and what was sent.

![Automation](docs/images/automation-en.png)

### 5. And more

- **Several mailboxes together**: one list, labelled by mailbox, and replies go out from the mailbox that received the email
- **Forwards that keep their format**: table colours, borders and widths stay the same; include the original or not, and give automatic forwards your own template
- **AI writing**: drafts replies, forwards and reminders from the thread history, and learns your style and signature
- **Reply tracking**: for mail you sent that needs an answer, shows who replied, who hasn't and what is overdue
- **Collect filled-in sheets**: send each person their rows, tick replies off as they arrive, and put the answers back into the original sheet with formulas and formatting kept
- **Calendar and meetings**: before a meeting it gathers recent mail and open tasks for the attendees; afterwards it turns notes into minutes and a follow-up email
- **Reports**: daily summary, weekly report and minutes, built from the mail and tasks you pick
- **Library**: mail, attachments and meeting notes become searchable records the assistant can cite
- **Assistant**: ask "what should I do first today?" or "what has Alex been asking me about?". It answers from your mail, tasks and calendar, and any action comes back as a button for you to click
- **Role packs**: six built-in packs (project manager, teacher, sales, HR, customer service, freelancer) set categories, keywords and reply templates, or let AI suggest one from your mail
- **Data cards**: bring in Excel files, web reports, APIs or MCP servers, chart them automatically and let the assistant use them

## Safety by design

MindDesk sees all of your mail, so its limits are written into the code and guarded by automated tests rather than left to settings:

- **No automatic sending by default.** AI, automations and scheduled jobs only save drafts. You can let a specific automation send directly, but only after turning on a global switch and checking the recipients for that automation. AI cannot change either switch, and doubtful splits stay in drafts. Otherwise there is one way to send: you review the recipients and CC of every email in a confirmation dialog (external addresses are flagged) and click confirm, after turning on "Allow sending" in Settings
- **Never deletes or moves** mail you receive, and never changes your calendar
- **Your data stays local.** Mail, tasks, memory and settings are stored in a local folder, and the web page listens only on `127.0.0.1`, so other computers on your network can't open it
- **AI is optional.** When off, everything runs on local rules and no mail content leaves your computer. When on, only what the current task needs goes to the model service you chose, and your key stays on your computer
- **Open source** under the MIT license

## Getting started

### Install

| System | Download | Open |
|---|---|---|
| Windows 10 / 11 | [Download for Windows](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-windows.zip) | Unzip and double-click `启动MindDesk.bat`. Python is included. To remove it, use `卸载MindDesk.bat` |
| macOS | [Download for Mac](https://github.com/jeremy-hang/MindDesk/releases/latest/download/MindDesk-mac.zip) | Unzip and double-click `启动MindDesk.command`. The first run installs what it needs. If macOS offers to install the command line developer tools, accept, then double-click again |

The packages are not code-signed. Windows may show "Windows protected your PC": choose More info, then Run anyway. On a Mac, go to System Settings > Privacy & Security and choose Open Anyway.

Your browser opens <http://127.0.0.1:8765>. Follow the setup to connect a mailbox, pick a role and turn on AI. Double-click again to stop MindDesk. New versions are announced in the app and install with one click.

### Mailboxes

| Mailbox | How it connects |
|---|---|
| Gmail, iCloud, QQ, NetEase, Tencent / Alibaba business mail and any other IMAP mailbox | macOS and Windows. Turn on IMAP in webmail and sign in with an app password, not your login password. Use several at once |
| Outlook.com, Microsoft 365, Exchange | Reads the Outlook already signed in on your computer, with no app password. Windows: Outlook (classic). Mac: legacy Outlook |

### Models

Claude, plus any OpenAI-compatible API: OpenAI, DeepSeek, Qwen, Doubao, Kimi, or a model hosted inside your company. Save several and switch at any time.

## Under the hood

- The backend is a local server written with the Python standard library; the page is plain JavaScript with no front-end framework and no cloud service. The only dependencies are a few libraries for reading Excel and PDF files
- The interface comes in Chinese and English. Translations live in one plain-text file, so adding a language means translating one copy
- Role packs, languages, data sources and mailboxes are all extensible; see [extending MindDesk](docs/扩展.md) (Chinese)
- Every commit runs more than 150 automated tests on Windows and macOS, covering detection, splitting, the safety limits and privacy checks

## Contributing

- Quitting, uninstalling, Outlook prompts, AI not working: see the [FAQ](mailbot/static/faq.en.md)
- Bugs and ideas: [open an issue](https://github.com/jeremy-hang/MindDesk/issues)
- Want to help build it: start with [CONTRIBUTING](CONTRIBUTING.md)

## About the author

Built by JeremyHang, who explores how organizations and people work in the age of AI, bringing intelligence into real business by connecting information, processes and people. More projects at [jeremyhang.online](https://jeremyhang.online).

| WeChat official account (updates) | WeChat (feedback) |
|:---:|:---:|
| <img src="mailbot/static/qr-gzh.png" width="160" alt="WeChat official account QR code"> | <img src="mailbot/static/qr-wechat.png" width="160" alt="WeChat QR code"> |

## License

[MIT](LICENSE)
