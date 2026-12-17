"""插件：和某个行业、某套系统绑定的内容放在 plugins/<名字>/ 里，核心程序里一句不提；没装插件就完全没有。

一个插件可以有（都是可选的，参考 plugins/compass）：
  __init__.py   「数据与应用」的插件，提供：
      TYPE、NAME          看板类型和默认名称（TYPE 只用小写字母，同时也是页面编号）
      FORMAT              能识别的数据包格式（JSON 里 format 字段的值）
      summary()           看板页的数据               brief()             工作台卡片的数据
      prompt(text, cfg)   写邮件时给 AI 的资料        tips(data, cfg)     今日工作建议用的资料和要求
      TOOLS、RULES、run_tool(name, args, cfg)        给 AI 助理的工具
      local(cfg)          这台电脑上能不能直接读到数据  managers()、share(...)  导出给同事
      publish(force)      定时任务                  migrate(cfg)        老配置升级
  plugin.js / plugin.css    页面上的显示，登记到 PLUG[TYPE]
  words.json                识别邮件和表格用的行业词语：approve（审批类主题）、columns（表头）
"""
import importlib.util
import json
import os
import re
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "plugins")
_lock = threading.RLock()
_mods = None


def _dirs():
    try:
        return [os.path.join(DIR, n) for n in sorted(os.listdir(DIR)) if re.fullmatch(r"[a-z][a-z0-9_]*", n) and os.path.isdir(os.path.join(DIR, n))]
    except OSError:
        return []


def found():
    """装了哪些看板插件：{类型: 模块}。某个插件有错误时跳过它，不影响其他功能。"""
    global _mods
    with _lock:
        if _mods is None:
            _mods = {}
            for d in _dirs():
                p = os.path.join(d, "__init__.py")
                if not os.path.isfile(p):
                    continue
                name = "minddesk_plugin_" + os.path.basename(d)
                try:
                    spec = importlib.util.spec_from_file_location(name, p, submodule_search_locations=[d])
                    m = importlib.util.module_from_spec(spec)
                    sys.modules[name] = m
                    spec.loader.exec_module(m)
                    _mods[m.TYPE] = m
                except Exception as e:
                    from . import engine
                    engine.log(f"插件 {os.path.basename(d)} 没有加载成功：{e}")
        return _mods


def board(cfg, ai=False):
    """启用中的插件看板：(看板设置, 插件)；没有就是 (None, None)。ai=True 时还要求勾选了「AI 可参考」。"""
    for b in cfg.get("boards") or []:
        if b.get("enabled", True) and b.get("type") in found() and (b.get("ai") or not ai):
            return b, found()[b["type"]]
    return None, None


def by_format(obj):
    """这份 JSON 是哪个插件的数据包。"""
    f = obj.get("format") if isinstance(obj, dict) else None
    return next((m for m in found().values() if f and getattr(m, "FORMAT", None) == f), None)


def local(cfg):
    """这台电脑上能直接读到数据的插件。"""
    for m in found().values():
        try:
            if hasattr(m, "local") and m.local(cfg):
                return m
        except Exception:
            continue
    return None


def prompt(text, cfg):
    """写邮件时给 AI 的资料；没有插件、没启用或读不到都返回空。"""
    _, m = board(cfg, ai=True)
    if not m:
        return ""
    try:
        return m.prompt(text, cfg)
    except Exception as e:
        from . import engine
        engine.log(f"读取看板插件的数据失败：{e}")
        return ""


def words(key):
    """各插件 words.json 里的词语。拆分表格时在子进程里也会用到，所以只读文件，不加载插件。"""
    out = []
    for d in _dirs():
        try:
            with open(os.path.join(d, "words.json"), encoding="utf-8") as f:
                out += [str(x) for x in json.load(f).get(key) or []]
        except (OSError, ValueError, AttributeError):
            continue
    return out


def asset(ext):
    """页面用的脚本 / 样式：各插件的拼在一起。"""
    out = ["var PLUG={};"] if ext == "js" else []
    for d in _dirs():
        try:
            with open(os.path.join(d, "plugin." + ext), encoding="utf-8") as f:
                out.append(f.read())
        except OSError:
            continue
    return "\n".join(out)


def files():
    return [os.path.join(b, n) for d in _dirs() for b, _, fs in os.walk(d) for n in fs if n.endswith(".py")]
