# -*- coding: utf-8 -*-
"""原生工具协议检测：只检测、不转换。

严格模式：平台格式（【工具调用开始】）优先；出现原生调用 → 要求模型重发。
误检处理：仅记录，不打断；只有同时出现平台块才视为正常。
"""
import json
import os
import re
import time

_BASE = os.path.dirname(os.path.abspath(__file__))

# 平台标记
_PLATFORM_OPEN = "【" + "工具调用开始" + "】"

_FENCE_RE = re.compile(r"```.*?```", re.S)
_INLINE_RE = re.compile(r"`[^`\n]{0,200}`")


def _strip_code(text: str) -> str:
    try:
        t = _FENCE_RE.sub(" ", str(text or ""))
        return _INLINE_RE.sub(" ", t)
    except Exception:
        return str(text or "")


_PATTERNS = [
    # 兼容两种真实输出：<｜DSML｜ invoke ...>（单竖线）和
    # <｜｜DSML｜｜ invoke ...>（双竖线/旧格式）；两者都是同一原生协议。
    ("dsml", re.compile(r"<\s*[｜|]+\s*DSML\s*[｜|]+\s*invoke\b", re.I)),
    ("openai_tool_calls", re.compile(r'"tool_calls"\s*:\s*\[', re.I)),
    ("openai_function_call", re.compile(r'"function_call"\s*:\s*\{', re.I)),
    ("qwen_tool_call", re.compile(r"<\s*tool_call\s*>", re.I)),
    ("hermes_tool_call", re.compile(r"<\s*/?\s*tool_call\s*>", re.I)),
    ("claude_function_calls", re.compile(r"<\s*function_calls\s*>|<\s*invoke\b[^>]*name\s*=", re.I)),
    ("generic_xml", re.compile(r"<\s*(function_call|tool_use|tool_name)\b", re.I)),
    ("llama_tool_calls", re.compile(r"\[TOOL_CALLS\]|<\|\s*python_tag\s*\|>", re.I)),
    ("gemini_function_call", re.compile(r'"functionCall"\s*:\s*\{', re.I)),
]

# 宽泛兜底：有调用意图特征的 JSON / XML
_BROAD_JSON = re.compile(r'\{\s*"name"\s*:\s*"[^"]+"\s*,\s*"(arguments|parameters)"\s*:', re.I)
_BROAD_XML = re.compile(r"<\s*invoke\b[^>]*name\s*=|<\s*tool\b[^>]*name\s*=", re.I)


def _log(rec: dict) -> None:
    try:
        d = os.path.join(_BASE, "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "protocol_violation.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def has_platform_block(text: str) -> bool:
    return _PLATFORM_OPEN in str(text or "")


def detect_native_tool_call(text: str) -> dict | None:
    """返回 {format, snippet, ok} 或 None。仅检测，不修改文本。"""
    raw = str(text or "")
    if not raw.strip() or has_platform_block(raw):
        return None
    clean = _strip_code(raw)
    for fmt, rx in _PATTERNS:
        m = rx.search(clean)
        if m:
            rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "format": fmt,
                   "snippet": clean[max(0, m.start() - 40): m.start() + 160]}
            _log(rec)
            return {"format": fmt, "snippet": rec["snippet"]}
    for fmt, rx in (("broad_json", _BROAD_JSON), ("broad_xml", _BROAD_XML)):
        m = rx.search(clean)
        if m:
            rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "format": fmt,
                   "snippet": clean[max(0, m.start() - 40): m.start() + 160]}
            _log(rec)
            return {"format": fmt, "snippet": rec["snippet"]}
    return None


def correction_message(fmt: str) -> str:
    return (f"⚠️ 检测到原生工具调用（格式：{fmt}），本工作台不支持这种写法。\n"
            "注意：工具本身可用，只是格式不对；请用平台格式重新输出**同一个工具调用**，\n"
            "不要因为格式问题改用 write_file / edit_file 重写文件。\n"
            "【工具调用开始】\n工具名称:工具名\n参数列表:\n参数名:参数值\n【工具调用结束】")
