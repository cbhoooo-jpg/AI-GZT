# -*- coding: utf-8 -*-
"""主控交互打点单测。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import interaction_stats as IS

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
    # 派发回合不算提问
    c = IS.classify("【派发】类型:功能 派给:开发 目标:x 【/派发】", dispatched=True)
    check("派发回合 ask=False", c["ask"] is False and c["dispatch"] is True, c)

    # 提问
    c = IS.classify("这个功能你是要 A 还是 B？请确认", dispatched=False)
    check("提问被识别", c["ask"] is True, c)

    # 方案
    c = IS.classify("方案如下：步骤 1…2…3…，预计 5 分钟，验收方式…", dispatched=False)
    check("方案被识别", c["plan"] is True, c)

    # 记录与汇总
    tmp = tempfile.mkdtemp(prefix="gzt_inter_")
    IS._FILE = os.path.join(tmp, "interactions.jsonl")
    IS.record("项目A", "default", "方案：步骤…预计…", False)
    IS.record("项目A", "default", "【派发】…【/派发】", True)
    IS.record("项目A", "default", "你要 A 还是 B？", False)
    s = IS.summary("项目A")
    check("汇总轮数", s["turns"] == 3, s)
    check("提问率", abs(s["ask_rate"] - 33.3) < 0.2, s)
    check("派发率", abs(s["dispatch_rate"] - 33.3) < 0.2, s)
    check("项目隔离", IS.summary("项目B")["turns"] == 0)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
