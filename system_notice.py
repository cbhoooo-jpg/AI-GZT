# -*- coding: utf-8 -*-
"""系统通知队列（2026-12-08）

问题:任务收尾时「次级模型报告」和「沉淀箱积压提醒」几乎同时推送，
两条消息抢主控上下文，后者把前者的任务提交信息挤掉（约每 5 次任务出现一次）。

做法:
- 所有"系统级提醒"（沉淀箱积压、工具健康度等）不再直接写给主控，
  改为进入队列；
- 主控下一次对话时，把队列里的提醒**合并成一条**放进 tail 区（动态块），
  不占对话轮次、不唤醒、不与报告竞争；
- 同 key 提醒在 30 分钟内去重，避免刷屏。
"""
import json
import os
import sys
import threading
import time
from typing import Dict, List, Optional

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_FILE = os.path.join(_BASE, "logs", "system_notices.json")
_LOCK = threading.RLock()
_DEDUPE_SEC = 1800


def _load() -> Dict[str, list]:
    try:
        if os.path.exists(_FILE):
            d = json.load(open(_FILE, encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def _save(d: Dict[str, list]) -> None:
    try:
        os.makedirs(os.path.dirname(_FILE), exist_ok=True)
        tmp = _FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _FILE)
    except Exception as e:
        print(f"[NoticeQueue] 保存失败（不影响对话）: {e}")


def push(project: str, text: str, key: str = "") -> bool:
    """入队一条系统通知；同 key 在去重窗口内只保留一条。"""
    try:
        proj = str(project or "default")
        body = str(text or "").strip()
        if not body:
            return False
        key = str(key or body[:60])
        now = time.time()
        with _LOCK:
            d = _load()
            items = d.get(proj) or []
            items = [it for it in items if now - float(it.get("ts", 0)) < _DEDUPE_SEC]
            if any(it.get("key") == key for it in items):
                d[proj] = items
                _save(d)
                return False
            items.append({"key": key, "text": body, "ts": now})
            d[proj] = items[-20:]
            _save(d)
        return True
    except Exception as e:
        print(f"[NoticeQueue] 入队失败（忽略）: {e}")
        return False


def take(project: str) -> List[str]:
    """取出并清空该项目的通知（返回文本列表）。"""
    try:
        proj = str(project or "default")
        with _LOCK:
            d = _load()
            items = d.pop(proj, []) or []
            _save(d)
        return [str(it.get("text") or "") for it in items if it.get("text")]
    except Exception:
        return []


def pending(project: str = "") -> int:
    try:
        d = _load()
        if project:
            return len(d.get(str(project)) or [])
        return sum(len(v or []) for v in d.values())
    except Exception:
        return 0


def clear(project: str = "") -> None:
    try:
        with _LOCK:
            d = _load()
            if project:
                d.pop(str(project), None)
            else:
                d = {}
            _save(d)
    except Exception:
        pass
