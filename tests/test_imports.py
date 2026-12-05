# -*- coding: utf-8 -*-
"""导入自检:确保核心模块在「导入期」不抛异常。

背景（2026-12-05）:api_server 顶部引用了 sys 但未 import，打包后启动即崩，
而原有测试只 import orchestrator，完全没覆盖到 → 加此测试守住导入期错误。
"""
import importlib
import os
import sys
import traceback

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

MODULES = [
    "task_card",
    "verifier",
    "context_builder",
    "cache_diag",
    "usage_stats",
    "digest_box",
    "orch_metrics",
    "orchestrator",
    "api_server",
]

ok = fail = 0


def main():
    global ok, fail
    for name in MODULES:
        try:
            importlib.import_module(name)
            ok += 1
            print(f"  PASS import {name}")
        except Exception as e:
            fail += 1
            print(f"  FAIL import {name}: {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
