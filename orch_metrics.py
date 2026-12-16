# -*- coding: utf-8 -*-
"""编排度量（B0）：每个任务落一行 JSONL，用于回答"协调到底贵在哪"。

字段：
  ts / task_id / type / lane / roles / rounds / model_calls / tokens /
  confirms / rework / verify_pass / verify_fail / wall_ms / status

设计原则：
- **只追加、不覆盖**，写失败绝不影响主流程（全部 try/except 吞掉）；
- 文件在 `logs/orch_metrics.jsonl`（`logs/` 已在 .gitignore）；
- token 目前仅云端非流式调用可得，流式一律记 None，后续接入 usage 再补。
"""

import json
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

# 与 orchestrator 同口径:打包版写到 exe 同级（不写 _internal，避免升级安装被覆盖）
if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_METRICS_DIR = os.path.join(_BASE_DIR, "logs")
_METRICS_FILE = os.path.join(_METRICS_DIR, "orch_metrics.jsonl")
_WRITE_LOCK = threading.Lock()


def record(task_id: str, **fields: Any) -> None:
    """追加一条任务度量；任何异常都在此吞掉，绝不影响编排主流程。"""
    try:
        os.makedirs(_METRICS_DIR, exist_ok=True)
        row: Dict[str, Any] = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "task_id": str(task_id or "")}
        row.update(fields)
        line = json.dumps(row, ensure_ascii=False)
        with _WRITE_LOCK:
            with open(_METRICS_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception as e:
        try:
            print(f"[Metrics] 写入度量失败（不影响主流程）: {e}")
        except Exception:
            pass


def recent(limit: int = 50) -> List[Dict[str, Any]]:
    """读取最近 N 条度量（供排查/报表用，失败返回空列表）。"""
    try:
        if not os.path.exists(_METRICS_FILE):
            return []
        with open(_METRICS_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()[-max(1, int(limit)):]
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []


def summary(limit: int = 0) -> Dict[str, Any]:
    """聚合度量（供 /api/orch/metrics 与报表使用）。

    limit>0 时只看最近 N 条；limit<=0 看全部。
    返回: total / closed / aborted / abort_rate / avg_wall_min /
          verify_total / verify_passed / verify_failed / rework_tasks /
          rework_rate / payload_avg / interrupt_overridden。
    """
    try:
        if not os.path.exists(_METRICS_FILE):
            return {"total": 0}
        with open(_METRICS_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if limit and limit > 0:
            lines = lines[-int(limit):]
        rows = []
        for ln in lines:
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
        total = len(rows)
        if not total:
            return {"total": 0}
        closed = sum(1 for r in rows if str(r.get("status") or "") == "已闭环")
        aborted = total - closed
        vt = 0
        vp = 0
        vf = 0
        vs = 0
        for r in rows:
            _t = int(r.get("verify_total") or 0)
            _p = int(r.get("verify_passed") or 0)
            _f = int(r.get("verify_failed") or 0)
            _s = int(r.get("verify_skipped") or 0)
            if not _s:
                _s = max(0, _t - _p - _f)
            vt += _t; vp += _p; vf += _f; vs += _s
        rework = sum(1 for r in rows if int(r.get("rework") or 0) > 0)
        pl = [int(r.get("payload_len") or 0) for r in rows if int(r.get("payload_len") or 0) > 0]
        wall = sum(int(r.get("wall_ms") or 0) for r in rows)
        return {
            "total": total,
            "closed": closed,
            "aborted": aborted,
            "abort_rate": round(aborted * 100.0 / total, 1),
            "avg_wall_min": round(wall / total / 60000.0, 1),
            "verify_total": vt,
            "verify_passed": vp,
            "verify_failed": vf,
            "verify_skipped": vs,
            "rework_tasks": rework,
            "rework_rate": round(rework * 100.0 / total, 1),
            "payload_avg": (sum(pl) // len(pl)) if pl else 0,
            "interrupt_overridden": sum(1 for r in rows if r.get("interrupt_overridden")),
        }
    except Exception as e:
        try:
            print(f"[Metrics] 聚合失败: {e}")
        except Exception:
            pass
        return {"total": 0}
