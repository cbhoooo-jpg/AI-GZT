# -*- coding: utf-8 -*-
"""RAG 写入队列单测：去重、防抖、flush 立即冲刷。"""
import os
import sys
import tempfile
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import rag_write_queue as Q

ok = fail = 0
CALLS = []


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    tmp = tempfile.mkdtemp(prefix="gzt_rq_")
    f1 = os.path.join(tmp, "a.js")
    f2 = os.path.join(tmp, "b.py")
    for p in (f1, f2):
        with open(p, "w", encoding="utf-8") as f:
            f.write("x")

    Q.configure(lambda p: CALLS.append(p), debounce_sec=0.3)
    Q.enqueue(f1)
    Q.enqueue(f1)   # 去重
    Q.enqueue(f2)
    check("去重后待处理 2 个", Q.pending() == 2, Q.pending())

    Q.flush()
    time.sleep(1.2)
    check("flush 后已索引 2 个文件", len(CALLS) == 2, CALLS)
    check("flush 后队列清空", Q.pending() == 0, Q.pending())

    # 防抖自动冲刷
    CALLS.clear()
    Q.enqueue(f1)
    time.sleep(1.2)
    check("防抖到点自动索引", len(CALLS) == 1 and CALLS[0].endswith("a.js"), CALLS)

    # 空路径忽略
    CALLS.clear()
    Q.enqueue("")
    Q.flush()
    time.sleep(0.8)
    check("空路径不入队", len(CALLS) == 0, CALLS)


    # 边界冲刷模式：没有 flush 且未到空闲阈值 → 不索引
    CALLS.clear()
    Q.configure(lambda x: CALLS.append(x), debounce_sec=30)
    Q.enqueue(f1)
    time.sleep(1.0)
    check("未到边界不索引", len(CALLS) == 0, CALLS)
    Q.flush()
    time.sleep(1.0)
    check("flush 后索引", len(CALLS) == 1, CALLS)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
