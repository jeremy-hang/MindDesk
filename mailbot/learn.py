"""从你的修改中学习：你改过分类的邮件，记下「发件人 + 主题规律 → 分类」，下次同类邮件自动照做。

- 规律 = 去掉回复/转发前缀、日期、编号、数字后的主题前 16 个字（「优选进展通报数据1126」和「…1203」算同一类）；
- 只认同一个发件人，避免误伤；最多记 300 条，新的覆盖旧的；
- 学到「仅供知悉 / 低优先级」的，分类时直接用，不再调用 AI。
"""
import re

from .analyzer import clean_subject
from .scenes import LABEL


def subject_key(subject):
    s = clean_subject(subject or "")
    s = re.sub(r"\d{1,4}[年/\-.月]\d{1,2}[日号]?|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", "", s)
    s = re.sub(r"[\d\s【】\[\]（）()：:,，。.、\-—_/#No.]+", "", s)
    return s[:16]


def find(cfg, sender, subject):
    k = subject_key(subject)
    if not k:
        return None
    s = (sender or "").lower()
    for r in reversed(cfg.get("learned_rules") or []):
        if r.get("sender") == s and r.get("key") == k:
            return r
    return None


def remember(cfg, sender, subject, category, auto=False):
    k = subject_key(subject)
    if not k or category not in LABEL:
        return False
    s = (sender or "").lower()
    rules = [r for r in (cfg.get("learned_rules") or []) if not (r.get("sender") == s and r.get("key") == k)]
    rules.append({"sender": s, "key": k, "category": category, "example": (subject or "")[:40], **({"auto": True} if auto else {})})
    cfg["learned_rules"] = rules[-300:]
    return True


def apply(res, rule, msg, cfg):
    """按学到的规则改分析结果。"""
    cat = rule["category"]
    res["category"] = cat
    ev = f"按你之前的修改：{rule.get('example') or '同类邮件'} → {LABEL.get(cat, cat)}"
    res["evidence"] = [ev] + [e for e in (res.get("evidence") or []) if e != ev][:3]
    res["reason"] = ev
    subj = clean_subject(msg.get("subject", ""))
    if cat in ("fyi", "low", "meeting"):
        res["todo"], res["forward"] = None, None
        res["priority"] = 5 if cat == "low" else max(res.get("priority", 3), 3)
    elif cat == "todo":
        res["forward"] = None
        if not res.get("todo") or res["todo"].get("kind") == "forward":
            res["todo"] = {"title": subj, "deadline": None, "deadline_text": "", "kind": "todo"}
    elif cat == "forward":
        res["forward"] = res.get("forward") or {"groups": [p["name"] for p in cfg.get("groups", [])], "note": ""}
        res["todo"] = {"title": "转达：" + subj, "deadline": (res.get("todo") or {}).get("deadline"),
                       "deadline_text": (res.get("todo") or {}).get("deadline_text", ""), "kind": "forward"}
    return res
