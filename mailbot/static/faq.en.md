# FAQ

## Opening, quitting and uninstalling

### How do I quit? Does closing the page quit?
No. Closing the page leaves MindDesk running in the background. To quit:
- Double-click `启动MindDesk` again
- Or choose Quit MindDesk in Settings → Running & updates

### What is the background process called?
In Windows Task Manager it is `pythonw.exe` or `python.exe`, located in the MindDesk folder (or in your Python install folder if you run from source). On a Mac it is `Python`.

### How do I stop it from starting at login?
Turn off Start at login in Settings → Running & updates. MindDesk then runs only when you double-click `启动MindDesk`.

### The assistant says "404" or "the answer was cut off"?
This comes from the AI service, not from your email or attachment. MindDesk retries on its own first and only then shows the message.
- **404**: if it normally works, the provider is probably having a temporary problem, so try again later. If it keeps happening, check the API address (it usually ends in /v1) and the model name in Settings → AI models
- **Cut off**: the model used up its answer limit while thinking. In Settings → AI models, choose Edit and raise or clear Answer limit. This is separate from how much the model can read (its context)
- In a hurry, you can work without AI: choose the column to split by and fill in recipients and text on the right

### Updates keep failing to download?
Updates come from GitHub, which some networks (company networks especially) block or slow down.
1. Try again on another network, such as a phone hotspot
2. Still failing: in Settings, open the update section and click View online. Download the new version in your browser, unzip it and double-click the start file in the new folder. It closes the old version and carries over your settings and data. Delete the old folder once everything works
3. To find out why, export the diagnostics from Settings → Running & updates and send them to the author

### How do I uninstall it?
Double-click `卸载MindDesk` in the MindDesk folder. It quits the app, turns off start at login, and asks whether to delete the local data. Then delete the MindDesk folder. Mail in your mailbox is not affected.

### An old version will not close, even after a restart. What can I do?
Download the latest version, unzip it and double-click the start file in the new folder. It closes the old version and carries over your settings and data. Delete the old folder once everything works.
To close it by hand on Windows:
- Press `Ctrl+Shift+Esc`, find `pythonw.exe` or `python.exe` under Details, right-click and open the file location. End the task only if it belongs to MindDesk
- Press `Win+R`, enter `shell:startup` and delete `MindDesk.vbs` to stop it from starting at sign-in

### I already have Python installed. Will they conflict?
No. The portable Windows version uses its own Python. The source version creates a separate environment inside the MindDesk folder. Neither changes your existing Python nor depends on its settings.

## Reading mail

### Outlook on Windows says a program is trying to access e-mail address information
Outlook's Programmatic Access setting decides whether this appears. Allowing 10 minutes only covers one sync. For a lasting fix, open File → Options → Trust Center → Trust Center Settings → Programmatic Access in Outlook and check the antivirus status at the bottom:
- Status is Invalid: the most common case. Outlook cannot find a working antivirus program. Turn on and update protection in Windows Security → Virus & threat protection, or update your other antivirus program. Restart Outlook. Once the status is Valid, the prompt stops
- Status is Valid but it still appears: check whether "Always warn me" is selected, and switch to the option marked as recommended
- Antivirus works but the status stays Invalid: you can choose "Never warn me". The cost is that any program on this computer can read your Outlook mail and send with it unnoticed, so make sure the computer is safe first
- The options are greyed out: close Outlook, right-click its icon and choose Run as administrator, change the setting, then reopen Outlook normally. If they are still grey, your company manages them, so ask IT
- You would rather not change Outlook: if your mailbox supports IMAP, use Change mailbox in Settings → General to connect directly. Without Outlook in between, there is no prompt
Then click the sync button at the bottom left of MindDesk. Auto sync resumes after one clean sync.

### It keeps loading, or no mail appears
- With Outlook: make sure it is open and signed in, with no dialog waiting for you
- Windows needs Outlook (classic) and Mac needs legacy Outlook. The new versions cannot be read
- The first sync reads a longer period and can be slow with a lot of mail. Results appear as they are read
- Hover over the sync status at the bottom left to see the error

### Outlook is slow, or mail won't send, while MindDesk is running
MindDesk stays out of your way: older mail is first listed by title and opening lines, so you can search it within minutes, and the full text is read when you ask about it. The rest is filled in only after you have been away from the computer for 3 minutes, and stops as soon as you return. New mail is read when your hands pause in Outlook. The first sync reads the last month of mail, so Outlook may be a little slow then. If it is still slow:
1. Turn off "Label mail in Outlook" in Settings, General, then try again
2. Still slow: quit MindDesk in Settings and see whether Outlook recovers. If not, MindDesk is not the cause
3. Click "Export diagnostics" on the same page and send it to the author, with the time, what you were doing and any message shown

Labels are added one at a time while you are not using Outlook. Mail you are reading or replying to is left alone.

### An email is marked "Text unavailable"

Outlook doesn't let other programs open some emails, such as signed mail that asks for a read receipt. On Windows, MindDesk then reads the original message directly, which works for most of them. For encrypted mail, or if that fails too, it still saves the subject, sender and time, shows the reason and reminds you, so nothing is missed. Open it in Outlook to see the text and attachments. If it becomes readable, it is filled in here.

### Can I use several mailboxes at once?
Yes. Choose Add mailbox in Settings → Mailboxes. You can add several Outlook accounts, NetEase, QQ and Gmail. Mail and tasks appear together, or you can show one mailbox only.
- Replies and forwards go out from the mailbox that received the email. New mail uses the default mailbox, and you can switch
- If one cannot connect, only that one shows a warning. The others keep working
- Pausing or removing a mailbox does not touch the mail in it

### Sign-in says the password is wrong
QQ, NetEase, Gmail, iCloud and others need an app password, not your normal password. Turn on IMAP in webmail first, then create one. Outlook.com and Microsoft 365 cannot connect this way; choose to read Outlook on your computer.

## AI

### I added a model, but AI still does not work
You also need to turn on AI mode in Settings → Models. Use Test next to the model to check the address, API key and model name.

### Can I use it without AI?
Yes. With AI mode off, local rules find tasks and deadlines, and mail never leaves your computer. Drafting, summaries and the assistant are limited.

## Forwarding

### How do I forward without the original email?
That is the default: they see only what you write, the attachments and the tables from the original. To include the full original, choose With original under How to forward. Write {原文} in the text to place the original content there.
Each automation has its own setting.

### Can it send emails to different people based on what they are about?
Yes, once AI is on. At the top of Automations, just say it, for example "From Alex: quotes go to Lee, anything about another team goes to that team". AI looks at how you handled similar emails before and turns it into a table you can check before saving.
You can also click "Learn from past emails" and pick one you already handled; similar ones are listed automatically so you can use them together. By default the result is saved as a draft. You can also choose Send automatically: mail is sent when AI is sure and the sender is trusted, and the rest waits for you.

### Can I split a table by name if those people are not in my contacts?
Yes. Each person still gets a separate part. MindDesk looks for their email address in your past mail, in earlier recipients and in your Outlook contacts. Outlook on Windows also checks the company address book.
Matches are listed first. They are filled in only after you choose Confirm, and saved to Contacts so the names are recognized next time. If two people share a name, or the address is outside your company, you choose. If nobody is found, type the address.

### Can it send a sheet out for people to fill in, then merge it?
Yes. In To-dos → Follow-ups, click "Send a sheet to fill in" and choose the column to split by. Each person only gets their own rows. Replies are ticked off as they arrive, and once everyone has answered the values go back into the original sheet, with formulas and formatting kept. Anything uncertain is listed for you to check.
If someone hands you the file another way, click their name and add it for them.

### Can automatic forwards use my own template?
Yes. Open an automation and edit it under "How the email is written", or ask AI to change it. You can use {称呼} (recipient's name), {主题} (subject), {发件人} (sender), {截止时间} (deadline), {原文} (original content) and {表格} (tables), or pick a saved template. Splits cannot include the original or its tables, because they may hold other people's data.

### What about exceptions in an automation?
Write them under "Special instructions" for that case, in your own words, such as "over 100,000, don't write it, remind me first" or "no attachments, body only". AI adjusts each draft accordingly and tells you what it could not do.
To check the result first, click "Try with past emails". You can see exactly what each email would say, and no drafts are created.

### Can it write a progress report on a schedule?
Yes. At the top of Automations, switch to "On a schedule", pick a past report (yours or a colleague's) and choose how often. When it is due, MindDesk follows the format of the latest issue and summarises related mail from that period.
Jot things down under Quick notes and they go into the next issue. Each issue waits for your review until you turn on "Send when written".

## Data and safety

### Where is my data?
In the MindDesk folder by default. Settings → Running & updates shows the location and can open it.
- `config.json`: settings, including API keys and mailbox passwords. Do not share it
- `data`: tasks, library, attachments and backups. Do not delete it directly

### Can I keep the data somewhere else?
Yes. Choose Change in Settings → Running & updates and pick a folder. MindDesk moves the data, restarts, and removes the old copy only after checking the new one.
- If the folder already holds MindDesk data, you are asked whether to use that instead
- Do not use a cloud-synced folder. Syncing can damage data that is in use
- If it is on an external drive, connect the drive before opening MindDesk

### How do I clear the cache?
Choose Clear cache in Settings → Running & updates. It removes only files that can be rebuilt and old program copies. Tasks, library and original attachments stay.

### Is my mail uploaded anywhere?
MindDesk has no server of its own, and your data stays on your computer. Only when AI mode is on is relevant mail and attachment content sent to the model you chose.

### Will it send mail by itself?
Not by default. Drafts wait in your drafts folder, and you confirm each one before it is sent. Summary mail goes only to you.
Mail is forwarded, or split and sent, without confirmation only if you turn on Allow automatic sending in Settings → Safety and then turn on direct sending for a specific automation.

### What are the risks of automatic sending?
- Sent mail cannot be recalled. When a whole email is forwarded, its content and attachments go with it. With original also includes the thread
- Splitting is done by software and cannot be guaranteed to be right every time
- A sender can be impersonated, and a matching subject will still be sent
- Some companies forbid automatic sending, especially to outside addresses. Check the rules first
With keyword automations, AI guesses are never sent. With content automations, nothing is sent when AI is unsure, or when the sender is outside your company and not in your contacts. MindDesk sends at most 100 emails a day, only to recipients you have checked. If you change the recipients yourself, it keeps sending to the new ones once you save. Changing the condition or the email content, or letting AI make the change, means turning it on again. If a split contains unrecognised values, other people's data, mismatched row counts, a file that goes to everyone in full, or AI changes the split and the result differs, the whole batch stays in drafts for you to check.

### Automatic sending is on. Why was nothing sent?
Anything doubtful is kept as a draft. Open the automation: the drafts waiting for you are at the top, with the reason, file, sheet and row numbers. Click "Show these rows" to open the table with those rows highlighted.
If it looks right, click Send. An owner guessed by AI only counts as approved after you send that part yourself. The same case will not stop again. For outside senders, add them to your contacts and their mail will be handled directly.

### A sheet was split the wrong way. How do I fix it?
Open the email and type what you want in "Tell AI what to change", such as "put contractors under Design". You can also pick a team right after the notice. Drafts already written are updated, and similar sheets follow your choice from then on. Nothing is sent automatically.

With Outlook, MindDesk never deletes mail, so it writes a new draft and renames the old one to "【已作废，请删除】…" (void, please delete). Delete that one yourself.

### Can it write meeting minutes for me?
It can write them up, but it can't record yet. Paste the transcript from your meeting app into Calendar → the meeting → Minutes, then choose "Turn into minutes". The transcript is sent to the AI model you set up.

### Will my signature appear twice?
No. The signature is added once at the end. If the text already ends with the same signature, that copy is removed first.
