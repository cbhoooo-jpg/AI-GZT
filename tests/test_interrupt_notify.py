# -*- coding: utf-8 -*-
"""中断通知策略单测：中断时不得 @主控（避免与自动重试撞车）。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)
import orchestrator as om

ok = fail = 0
CALLS = {"bubble": 0, "main": 0}


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    om.push_secondary_event = lambda *a, **k: CALLS.__setitem__("bubble", CALLS["bubble"] + 1)
    om.push_secondary_to_main = lambda *a, **k: CALLS.__setitem__("main", CALLS["main"] + 1)

    reason = om._on_secondary_interrupt("default", 2,
                                        "< | DSML | invoke name=\"exec_cmd\"> x",
                                        task_id="T-9999", project="测试", sender="开发")
    check("中断只推次级窗口", CALLS["bubble"] == 1, CALLS)
    check("中断不通知主控", CALLS["main"] == 0, CALLS)
    check("返回中断原因", bool(reason) and "无工具" in reason, reason)

    # 再调一次也不通知主控
    om._on_secondary_interrupt("default", 2, "空转", task_id="T-9999", project="测试", sender="开发")
    check("多次中断仍不通知主控", CALLS["main"] == 0, CALLS)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
