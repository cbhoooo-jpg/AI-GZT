# -*- coding: utf-8 -*-
"""统计清空单测。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import stats_reset as SR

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
    tmp = tempfile.mkdtemp(prefix="gzt_stats_")
    SR._LOGS = tmp
    for n in SR.FILES:
        with open(os.path.join(tmp, n), "w", encoding="utf-8") as f:
            f.write('{"x":1}\n')
    # 预置旧备份，验证会被清理
    for n in SR.FILES:
        with open(os.path.join(tmp, n + ".bak_20260101_000000"), "w", encoding="utf-8") as f:
            f.write("old")

    done = SR.reset()
    check("返回已清空文件", set(done) == set(SR.FILES), done)
    for n in SR.FILES:
        p = os.path.join(tmp, n)
        check(f"{n} 已清空", os.path.getsize(p) == 0)
    baks = [f for f in os.listdir(tmp) if ".bak_" in f]
    check("不产生备份文件", baks == [], baks)

    # 再清一次（空文件不应报错）
    done2 = SR.reset()
    check("空文件重复清空不报错", set(done2) == set(SR.FILES), done2)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
