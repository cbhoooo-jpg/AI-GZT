# -*- coding: utf-8 -*-
"""卡片链单测。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import card_chain as CC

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
    tmp = tempfile.mkdtemp(prefix="gzt_chain_")
    CC._FILE = os.path.join(tmp, "chains.json")
    proj = "测试项目"

    CC.register(proj, "功能看板", 1, 3, "T-1")
    CC.register(proj, "功能看板", 2, 3, "T-2")
    p = CC.pending(proj)
    check("登记两张后缺第3张", len(p) == 1 and p[0]["missing"] == [3], p)

    CC.mark_done("T-1")
    p = CC.pending(proj)
    check("完成一张仍缺3", p and p[0]["done"] == [1] and p[0]["missing"] == [3], p)

    CC.register(proj, "功能看板", 3, 3, "T-3")
    p = CC.pending(proj)
    check("三张登记齐则无缺号", p == [], p)

    CC.mark_done("T-3")
    p = CC.pending(proj)
    check("全部完成仍无缺号", p == [], p)

    # 缺号场景：只登记 1、3
    CC.reset()
    CC.register(proj, "另一链", 1, 2, "T-9")
    p = CC.pending(proj)
    check("缺号被识别", p and p[0]["missing"] == [2], p)

    # 其它项目互不影响
    check("项目隔离", CC.pending("别的项目") == [])

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
