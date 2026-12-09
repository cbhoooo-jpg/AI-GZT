# -*- coding: utf-8 -*-
"""系统通知队列单测：入队/去重/合并取出/清空。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import system_notice as N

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
    tmp = tempfile.mkdtemp(prefix="gzt_notice_")
    N._FILE = os.path.join(tmp, "notices.json")

    check("初始为空", N.pending("P") == 0)
    check("入队成功", N.push("P", "沉淀箱积压 5 条", key="digest") is True)
    check("待处理 1 条", N.pending("P") == 1)
    check("同 key 去重", N.push("P", "沉淀箱积压 5 条", key="digest") is False)
    check("不同 key 可入队", N.push("P", "工具健康度告警", key="tool") is True)
    check("待处理 2 条", N.pending("P") == 2)

    items = N.take("P")
    check("取出合并 2 条", len(items) == 2, items)
    check("取出后清空", N.pending("P") == 0)
    check("再次取出为空", N.take("P") == [])

    N.push("P", "x", key="a")
    N.push("Q", "y", key="b")
    check("项目隔离", N.pending("P") == 1 and N.pending("Q") == 1)
    N.clear("P")
    check("clear 只清指定项目", N.pending("P") == 0 and N.pending("Q") == 1)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
