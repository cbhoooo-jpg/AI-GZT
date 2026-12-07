# -*- coding: utf-8 -*-
"""压缩专线单测：执行、去重、在跑标记。"""
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import compact_worker as W

ok = fail = 0
DONE = []


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def _slow_job(tag, delay=0.4):
    time.sleep(delay)
    DONE.append(tag)


def main():
    W.start()
    check("初始无在跑", W.pending() == 0 and not W.inflight("k1"))

    ok1 = W.submit("k1", _slow_job, "a")
    check("首次投递成功", ok1 is True)
    check("同 key 去重", W.submit("k1", _slow_job, "a2") is False)
    check("投递后标记在跑", W.inflight("k1") is True)

    time.sleep(1.5)
    check("任务已执行", DONE == ["a"], DONE)
    check("执行后在跑解除", W.inflight("k1") is False)

    ok2 = W.submit("k1", _slow_job, "b")
    check("完成后可再次投递", ok2 is True)
    time.sleep(1.5)
    check("第二次也执行", DONE == ["a", "b"], DONE)

    s = W.stats()
    check("统计有完成数", s["done"] >= 2, s)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
