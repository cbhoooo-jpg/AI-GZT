# -*- coding: utf-8 -*-
"""RAG 忙标记单测（供流式卡住检测避让）。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import rag_manager as R

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    check("初始不忙", R.rag_busy() is False)
    R._busy_enter()
    check("进入后忙", R.rag_busy() is True)
    R._busy_enter()
    check("可重入仍忙", R.rag_busy() is True)
    R._busy_exit()
    check("退出一层仍忙", R.rag_busy() is True)
    R._busy_exit()
    check("全部退出后不忙", R.rag_busy() is False)
    R._busy_exit()
    check("多退不越界", R.rag_busy() is False)
    check("add_file 未再整方法加锁", not hasattr(R.CodeRAGManager.add_file, "__wrapped__"),
          "add_file 仍是装饰后的包装函数")

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
