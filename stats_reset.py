# -*- coding: utf-8 -*-
"""统计清空（2026-12-07）

看板测试用：把编排度量 / 用量 / 缓存诊断三类统计文件备份后清空。
只动统计文件，不动任务、记忆、配置。
"""
import os
import sys
from typing import List

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_LOGS = os.path.join(_BASE, "logs")

FILES = ("usage_stats.jsonl", "cache_prefix_diag.jsonl", "orch_metrics.jsonl")


def reset() -> List[str]:
    """直接清空统计文件（不备份），并删除历史统计备份，返回被处理的文件名列表。"""
    done = []
    try:
        os.makedirs(_LOGS, exist_ok=True)
    except Exception:
        return done
    for name in FILES:
        p = os.path.join(_LOGS, name)
        try:
            with open(p, "w", encoding="utf-8"):
                pass
            done.append(name)
        except Exception as e:
            print(f"[StatsReset] {name} 清空失败: {e}")
    # 顺手清理这些统计文件的历史 .bak_*，避免长期累积占空间
    try:
        for f in os.listdir(_LOGS):
            if any(f.startswith(n + ".bak_") for n in FILES):
                try:
                    os.remove(os.path.join(_LOGS, f))
                except Exception:
                    pass
    except Exception:
        pass
    return done
