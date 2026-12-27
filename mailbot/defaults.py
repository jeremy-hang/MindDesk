"""默认配置（新用户第一次运行时用；老配置缺的项也从这里补）。这里不放任何个人或公司信息。"""
import copy

# 设置页点「保存」时整份配置一起交上来。下面这些是程序在别处写的（自动化、场景、记忆、看板……），
# 保存设置时一律用服务器上最新的值，免得页面上开着的旧数据把它们盖回去。
# 新加一个由程序写入的配置项，要放进这里；设置页自己编辑的放进 SETTINGS_KEYS。检查会核对两边都没漏。
SERVER_KEYS = ("directory", "groups", "all_regions", "group_merge", "relay_cc_default", "split_memory",
               "boxes", "boxes_gone", "box_first", "box_name", "setup_done", "allow_send_after_confirm", "allow_auto_send", "learned_rules", "boards", "home", "sent_folder_id", "calendar_id", "account",
               "mail", "switch_from", "update", "scene", "tpl_by_scene", "signature_name", "signature_text",
               "auto_rules", "auto_ignored", "regulars", "scene_ai", "autostart", "labels_asked")
SETTINGS_KEYS = ("ai", "my_role", "reply_templates", "low_priority_subjects", "summary_mail", "meeting_sync")

DEFAULT_CONFIG = {
    "autostart": True,            # 登录电脑后自动在后台运行
    "setup_done": False,          # 首次使用向导是否完成
    "account": "",                # Outlook 里的邮箱账号（向导里选）
    "my_name": "",
    "my_role": "",                # 职位，比如「项目经理」，给 AI 用来理解你的工作
    "calendar_id": None,          # 向导里自动检测
    "sent_folder_id": None,       # 向导里自动检测
    "signature_name": "",         # 用旧版 Outlook 里哪一个签名
    "signature_text": "",         # 自己写的签名，填了就用它
    "signature_markers": [],      # 学习写作风格时，从这些字样开始的内容当作签名去掉
    "system_senders": [],         # 额外的系统发件人前缀（这些发件人不会出现在通讯录建议里）
    "scan_days": 30,
    "sync_minutes": 30,           # 看板开着时每隔多少分钟自动同步一次新邮件和处理状态（0 = 关闭）
    "schedule": {"briefing_time": "09:00"},
    "deadline_warn_days": 7,
    "calendar_sync": True,        # 有截止时间的新待办自动写进日历；关掉后可以在单条待办上手动加
    "reminder_minutes": 1440,
    "outlook_categories": False,  # 给原邮件打「待办」「待转达」标签。要改原邮件，默认不做，想用的自己打开
    "category_todo": "待办",
    "category_forward": "待转达",
    "auto_create_forward_drafts": False,
    "track_promises": True,       # 你在发出的邮件里答应别人的事，自动记成待办（见 promises.py）
    "auto_prepare": True,         # 着急的新邮件一到，就让 AI 先写好处理草稿（只放本机）
    "briefing_open_web": True,
    "briefing_draft_email": True,
    "web_port": 8765,
    "groups": [],              # 分组（地区、部门、客户……），拆分分发按这些分组匹配
    "directory": [],              # 通讯录
    "all_regions": [],
    "group_merge": {},         # 某个地区的数据并到另一个分组，比如 {"海南": "广东"}
    "forward_cc": [],
    "relay_cc_default": False,
    "vip_senders": [],
    "low_priority_senders": [],
    "auto_draft_recent_hours": 48,
    "allow_send_after_confirm": False,
    "allow_auto_send": False,     # 自动发送的总开关；每条自动化还要单独打开（见 autorules.set_send）
    "notify": True,
    "weekly_summary": {"enabled": True, "weekday": 4, "time": "14:00"},
    "summary_mail": {"method": "outlook", "enabled": False},
    "ai": {"enabled": False, "active": "", "models": [], "only_candidates": True},
    "home": {"tips": True, "agenda": True, "list": True, "guide": True, "layout": None},   # 工作台显示哪些卡片、放在哪（看板卡片在各看板里开关；layout 为空用默认排法）
    "boards": [],                 # 数据与应用：使用者自己添加，默认没有（见 boards.py）
    "split_memory": {"values": {}, "cols": {}},
    "scene": {},                  # 场景包：自己的分类、词语、叫法（见 scenes.py）
    "update": {"repo": "", "auto": True},      # 版本更新（见 update.py）
    "learned_rules": [],          # 从你的修改中学到的「发件人 + 主题规律 → 分类」
    "reply_templates": [
        {"name": "收到，马上处理", "text": "{称呼}好：\n收到，我这边马上处理，【时间】前反馈结果。\n谢谢！"},
        {"name": "已知悉", "text": "{称呼}好：\n已知悉，按要求推进。\n谢谢！"},
        {"name": "已转达相关同事", "text": "{称呼}好：\n收到，已转达相关同事落实，有进展第一时间反馈。\n谢谢！"},
        {"name": "需要再确认", "text": "{称呼}好：\n收到。关于【问题】还需要再确认一下，【时间】前给您答复。\n谢谢！"},
        {"name": "附件已更新", "text": "{称呼}好：\n附件是更新后的【内容】，请查收。\n谢谢！"},
    ],
}


def fill_defaults(cfg):
    """把默认配置里有、但 cfg 里没有的项补上（只补缺的，不覆盖你的设置）。"""
    if "labels_asked" not in cfg:            # 1.2.9 以前默认就开着，不是本人选的：统一关一次，之后听本人的
        cfg.update(labels_asked=True, outlook_categories=False)
    if "meeting_sync" not in cfg:            # 邮件里的会议通知写不写进日历：以前和待办共用一个开关，第一次拆开时沿用原来的选择
        cfg["meeting_sync"] = bool(cfg.get("calendar_sync", True) and cfg.get("meeting_to_calendar", True))
    for k, v in DEFAULT_CONFIG.items():
        if k not in cfg:
            cfg[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(cfg[k], dict):
            for k2, v2 in v.items():
                cfg[k].setdefault(k2, copy.deepcopy(v2))
    return cfg
