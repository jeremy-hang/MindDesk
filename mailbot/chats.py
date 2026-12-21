# -*- coding: utf-8 -*-
"""AI 助理的历史对话：存在本机 data/chats.json，可以查看、接着聊、删除。换邮箱时跟着账号走（engine.SWAP）。"""
import json
import os
import re
import threading

from . import engine, osutil

KEEP = 200            # 最多留多少个对话，再多就去掉最旧的
MSGS = 200            # 每个对话最多留多少条
_lock = threading.RLock()


def _path():
    return os.path.join(os.path.dirname(engine.STATE), "chats.json")


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:                                 # 文件坏了：留一份，不直接盖掉
        osutil.replace(_path(), _path() + ".bad")
        engine.log("历史对话文件读不出来，已另存为 chats.json.bad")
        return {}
    return d if isinstance(d, dict) else {}


def _save(d):
    osutil.write_json(_path(), d)


def _id(cid):
    if not re.fullmatch(r"[a-z0-9]{6,32}", str(cid or "")):
        raise ValueError("对话编号不对")
    return cid


def view():
    """列表，最近的在前；不带对话内容。"""
    with _lock:
        d = _load()
    return sorted(({"id": k, "title": c["title"], "time": c["time"], "n": sum(m["role"] == "user" for m in c["msgs"])}
                   for k, c in d.items()), key=lambda x: x["time"], reverse=True)


def get(cid):
    with _lock:
        c = _load().get(_id(cid))
    if not c:
        raise ValueError("这个对话已经删除了")
    return {"id": cid, "msgs": c["msgs"]}


def put(cid, msgs):
    _id(cid)
    msgs = [m for m in msgs or [] if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-MSGS:]
    first = next((str(m.get("content") or "").strip() for m in msgs if m["role"] == "user"), "")
    if not first:
        return
    with _lock:
        d = _load()
        old = d.get(cid)
        # 只是点了里面的按钮（没有新消息），不改时间，免得旧对话跳到最前面
        time = old["time"] if old and len(old["msgs"]) == len(msgs) else engine.now().isoformat()
        d[cid] = {"title": old["title"] if old else re.sub(r"\s+", " ", first)[:60], "time": time, "msgs": msgs}
        for k in sorted(d, key=lambda k: d[k]["time"], reverse=True)[KEEP:]:
            del d[k]
        _save(d)


def remove(cid):
    with _lock:
        d = _load()
        if d.pop(_id(cid), None):
            _save(d)


def clear():
    with _lock:
        _save({})
