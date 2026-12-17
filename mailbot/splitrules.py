"""拆成好几份分别发时的共同规则。「写邮件」和「邮件转达」都用这一套：

1. 他说发给谁就只勾谁：AI 必须把范围写进 pick，由程序照着勾，不靠 AI 嘴上说；
2. 每封正文只写这一份自己的数据：总表的统计不带出去，用程序核对；
3. AI 自己拟的时间等用【】标着，等他确认。
"""
import re

PICK_RULE = """   - 他点名了对象（「发给江苏浙江」「只要市场部」「拆给张三」）→ {"how": "only", "names": [点到的每一个]}
   - 「除了某某都发」→ {"how": "except", "names": [不发的]}
   - 在现在勾选的基础上增减（「再加上福建」「去掉安徽」）→ {"how": "add", "names": [...]} 或 {"how": "remove", "names": [...]}；一句话里又加又减时，用 only 写出改完后的完整名单
   - 明确说全部、每个都发，或第一次要求拆分而没有点名 → {"how": "all", "names": []}
   - 【其中已勾选要发的】是他现在的选择（可能手动改过），比之前对话里说的范围更新，以它为准
   - 这句话和发给谁无关（只改语气、改主题）→ null，保持现在的勾选
   names 优先用【现在拆出的份】或表里的写法，连着写的要分开（「江苏浙江安徽」是三个）"""


def parse_pick(v):
    """AI 给的勾选范围，格式不对的当作没给。"""
    if not isinstance(v, dict) or v.get("how") not in ("only", "except", "add", "remove", "all"):
        return None
    names = [str(x).strip() for x in (v.get("names") or []) if str(x).strip()] if isinstance(v.get("names"), list) else []
    return {"how": v["how"], "names": names} if names or v["how"] == "all" else None


def about_who(text, names):
    """这句话说的是不是「发给谁」。只说改语气、改正文时，AI 即使给了范围也不采用，免得盖掉他手动改过的勾选。"""
    short = {re.sub(r"(?<=..)(自治区|省|市|区)$", "", str(n).strip()) for n in names if n}
    return any(len(n) > 1 and n in text for n in short) or bool(re.search(
        r"发给|[只都全]发|不发|别发|分别发|分发|重新拆|全部|所有|每个|每人|每份|除了|其他|其余|剩下|勾|范围|收件人", text))


_DATE = re.compile(r"\d+\s*年|\d+\s*月(?:\s*\d+\s*[日号])?|\d+\s*[日号]|\d+\s*[:：]\s*\d+|\d+\s*点|\d{4}-\d+-\d+|\d+/\d+")


def nums(text):
    """正文里的统计数字（两位以上，不算日期时间）。"""
    return set(re.findall(r"\d{2,}(?:\.\d+)?", _DATE.sub(" ", str(text or "")).replace(",", "")))


def neutral(body, allowed):
    """拆分分发的通用底稿会发给每一份的人：去掉写了总表统计的句子，别人的数据不能带出去。"""
    ok = set(re.findall(r"\d{2,}(?:\.\d+)?", allowed))
    out = []
    for line in body.split("\n"):
        parts = re.findall(r"[^。！？；]+[。！？；]?", line)
        keep = [x for x in parts if not (nums(x) - ok) and not re.search(r"全表|全国共|共\s*\d+\s*[家个户人条行]", x)]
        if keep or not parts:
            out.append("".join(keep))
    return "\n".join(out).strip()


def write_checked(write, data, base="", allowed=""):
    """写一份的正文并核对。write(底稿) -> 正文。
    底稿里的统计数字如果这一份的数据里没有（多半是总表的），正文又照抄了：去掉底稿重写一次。"""
    text = write(base)
    if nums(text) & (nums(base) - nums(data) - nums(allowed)):
        text = write("")
    for x in re.findall(r"【([^【】]{2,30})】", base):      # 底稿里标着要他确认的，写完继续标着
        if x in text and f"【{x}】" not in text and x not in allowed:
            text = text.replace(x, f"【{x}】")
    return text
