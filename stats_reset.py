# -*- coding: utf-8 -*-
"""统计清空（2026-12-07）

看板测试用：把编排度量 / 用量 / 缓存诊断三类统计文件备份后清空。
只动统计文件，不动任务、记忆、配置。
"""
import os
import shutil
import sys
import time
from typing import List

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_LOGS = os.path.join(_BASE, "logs")

FILES = ("usage_stats.jsonl", "cache_prefix_diag.jsonl", "orch_metrics.jsonl")


def reset() -> List[str]:
    """备份并清空统计文件，返回被处理的文件名列表。"""
    ts = time.strftime("%Y%m%d_%H%M%S")
    done = []
    try:
        os.makedirs(_LOGS, exist_ok=True)
    except Exception:
        return done
    for name in FILES:
        p = os.path.join(_LOGS, name)
        try:
            if os.path.exists(p) and os.path.getsize(p) > 0:
                shutil.move(p, f"{p}.bak_{ts}")
            # 建空文件，避免各模块 append 时报错
            with open(p, "w", encoding="utf-8"):
                pass
            done.append(name)
        except Exception as e:
            print(f"[StatsReset] {name} 清空失败: {e}")
    return done
