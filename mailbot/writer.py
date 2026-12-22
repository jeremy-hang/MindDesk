"""四个写信的地方（处理邮件、写新邮件、拆分转达、改草稿）共用的部分：给 AI 带什么资料、怎么问、怎么收拾正文。
以后要改「写信时 AI 能参考什么」，只改这里。"""
import re

from . import boards, engine, llm, memory, plugins


def model(cfg, where):
    """当前的大模型；没开就告诉用户还能怎么做。"""
    ai = engine.ai_conf(cfg)
    if not llm.ready(ai):
        raise ValueError(f"AI 模式未开启：可以直接在{where}，或在「设置 → 大模型」里打开 AI 模式")
    return ai


def said(history, n=0):
    """用户说过的话（不含 AI 的回答）；n=最近几条。"""
    return [h.get("content", "") for h in (history[-n:] if n else history) if h.get("role") == "user"]


def extra(topic, cfg, mem=None):
    """和这件事有关的：记忆、看板插件、业务数据。mem=挑记忆时用的另一段文字。"""
    return memory.block(topic if mem is None else mem) + plugins.prompt(topic, cfg) + boards.prompt_block(topic, cfg)


def ask(ai, system, context, hello, history, **kw):
    """带上原始资料和最近十轮对话，问一次，拿回 JSON。
    「出错了」是界面上给用户看的，不给 AI 看；去掉后连着的几句合成一句，你说「继续」它就知道继续什么。"""
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": context}, {"role": "assistant", "content": hello}]
    talk = [h for h in history if h.get("content") and not (h.get("role") == "assistant" and h["content"].startswith("出错了："))]
    for h in talk[-10:]:
        if h["role"] == "user" and msgs[-1]["role"] == "user":
            msgs[-1]["content"] += "\n" + h["content"]
        else:
            msgs.append({"role": h["role"], "content": h["content"]})
    kw.setdefault("effort", "low")                  # 要的是结果，不用想太久
    return llm.ask_json(ai, msgs, **kw)


def tidy(body):
    return re.sub(r"\n{3,}", "\n\n", (body or "").strip())
