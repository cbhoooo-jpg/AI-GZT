# -*- coding: utf-8 -*-
"""卡片链（2026-12-06）

背景：功能类任务通常要拆成「后端 → 前端 → 联调」多张卡。主控如果等前一张完成再派下一张，
一旦有新需求插入，后续卡就会被静默搁置（实测出现：后端+审查闭环后，前端卡一直没派）。

做法：
- 任务单里可选写 `链:功能看板  链序:1/3`；
- 代码记录同一链下已注册的卡与完成状态；
- 每轮给主控注入「未完成卡链」，提示它把缺的序号补派出去；
- 依赖等待（已有能力）负责执行顺序，卡片链只负责"别忘"。
"""
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List

if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_FILE = os.path.join(_BASE_DIR, "logs", "card_chains.json")
_LOCK = threading.RLock()


def _load() -> Dict[str, Any]:
    try:
        if not os.path.exists(_FILE):
            return {}
        with open(_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(_FILE), exist_ok=True)
        tmp = _FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _FILE)
    except Exception as e:
        print(f"[CardChain] 保存失败（不影响任务）: {e}")


def register(project: str, chain: str, seq: int, total: int, task_id: str) -> None:
    """登记某张卡属于哪个链。seq 从 1 开始。"""
    try:
        project = str(project or "default")
        chain = str(chain or "").strip()
        if not chain or not task_id:
            return
        seq = int(seq or 1)
        total = max(int(total or seq), seq)
        with _LOCK:
            data = _load()
            bucket = data.setdefault(project, {}).setdefault(
                chain, {"total": total, "cards": {}})
            bucket["total"] = max(int(bucket.get("total") or 0), total)
            bucket["cards"][str(seq)] = {"task": str(task_id), "done": False,
                                         "registered_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            _save(data)
    except Exception as e:
        print(f"[CardChain] 登记失败（不影响任务）: {e}")


def mark_done(task_id: str) -> None:
    """任务进入终态 → 把对应卡标记完成。"""
    try:
        tid = str(task_id or "")
        if not tid:
            return
        with _LOCK:
            data = _load()
            changed = False
            for bucket in data.values():
                for ch in bucket.values():
                    for seq, info in (ch.get("cards") or {}).items():
                        if isinstance(info, dict) and info.get("task") == tid and not info.get("done"):
                            info["done"] = True
                            changed = True
            if changed:
                _save(data)
    except Exception as e:
        print(f"[CardChain] 标记完成失败（不影响任务）: {e}")


def pending(project: str) -> List[Dict[str, Any]]:
    """返回仍有缺号的链：{chain,total,done:[seq],missing:[seq]}。"""
    try:
        project = str(project or "default")
        with _LOCK:
            data = _load()
        out = []
        for chain, ch in (data.get(project) or {}).items():
            total = int(ch.get("total") or 0)
            cards = ch.get("cards") or {}
            if total <= 0:
                continue
            done = sorted(int(s) for s, i in cards.items() if isinstance(i, dict) and i.get("done"))
            have = sorted(int(s) for s in cards.keys())
            missing = [s for s in range(1, total + 1) if s not in have]
            if missing:
                out.append({"chain": chain, "total": total,
                            "done": done, "have": have, "missing": missing})
        return out
    except Exception:
        return []


def reset(project: str = "") -> None:
    """测试用：清空全部或某个项目。"""
    try:
        with _LOCK:
            data = _load()
            if project:
                data.pop(str(project), None)
            else:
                data = {}
            _save(data)
    except Exception:
        pass
