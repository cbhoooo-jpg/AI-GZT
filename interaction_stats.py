# -*- coding: utf-8 -*-
"""主控交互打点（2026-12-06）

目的：验证「少请示」是否真的做到。
每轮主控回复记录：是否派发、是否在向用户提问、是否在给方案。
"""
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_FILE = os.path.join(_BASE, "logs", "interactions.jsonl")
_LOCK = threading.Lock()

_ASK_MARKS = ("请确认", "需要你", "你选", "要不要", "你希望", "是否要", "确认一下")


def classify(response: str, dispatched: bool) -> Dict[str, Any]:
    txt = str(response or "")
    ask = (not dispatched) and (any(m in txt for m in _ASK_MARKS) or txt.rstrip().endswith(("?", "？")))
    plan = (not dispatched) and ("方案" in txt) and any(k in txt for k in ("步骤", "验收", "预计", "多久"))
    return {"dispatch": bool(dispatched), "ask": bool(ask), "plan": bool(plan), "chars": len(txt)}


def record(project: str, session_id: str, response: str, dispatched: bool) -> None:
    try:
        row = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "project": project,
               "session": session_id}
        row.update(classify(response, dispatched))
        with _LOCK:
            os.makedirs(os.path.dirname(_FILE), exist_ok=True)
            with open(_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def summary(project: str = "") -> Dict[str, Any]:
    try:
        rows = []
        if not os.path.exists(_FILE):
            return {"turns": 0}
        with open(_FILE, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if project and r.get("project") != project:
                    continue
                rows.append(r)
        n = len(rows)
        if not n:
            return {"turns": 0}
        return {
            "turns": n,
            "ask_rate": round(100.0 * sum(1 for r in rows if r.get("ask")) / n, 1),
            "dispatch_rate": round(100.0 * sum(1 for r in rows if r.get("dispatch")) / n, 1),
            "plan_rate": round(100.0 * sum(1 for r in rows if r.get("plan")) / n, 1),
        }
    except Exception:
        return {"turns": 0}
