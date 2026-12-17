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
    """带上原始资料和最近十轮对话，问一次，拿回 JSON。"""
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": context}, {"role": "assistant", "content": hello}]
    return llm.ask_json(ai, msgs + [{"role": h["role"], "content": h["content"]} for h in history[-10:] if h.get("content")], **kw)


def tidy(body):
    return re.sub(r"\n{3,}", "\n\n", (body or "").strip())
