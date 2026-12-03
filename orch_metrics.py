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
