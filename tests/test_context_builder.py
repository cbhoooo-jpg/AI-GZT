# -*- coding: utf-8 -*-
"""上下文构造单测（方案 A）:真实历史消息 + 预算裁剪。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import context_builder as CB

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
    hist = [
        {"content": "用户问:第一问\n回答:第一答"},
        {"content": "用户问:第二问\n回答:第二答"},
        {"content": "用户问:第三问\n回答:第三答"},
    ]
    msgs = CB.build_real_history_msgs(hist, rounds=2)
    check("取最近2轮=4条", len(msgs) == 4, msgs)
    check("顺序从旧到新", msgs[0]["content"] == "第二问" and msgs[-1]["content"] == "第三答", msgs)
    check("角色正确", msgs[0]["role"] == "user" and msgs[1]["role"] == "assistant", msgs)

    check("rounds=0 返回空", CB.build_real_history_msgs(hist, rounds=0) == [])

    # 预算裁剪:每轮 2 条 * 每条 4 字，预算 10 字 → 只留最后 1 轮
    small = CB.build_real_history_msgs(hist, rounds=3, max_chars=10)
    check("预算裁剪从最老丢", len(small) == 2 and small[0]["content"] == "第三问", small)

    # 单条截断
    long_hist = [{"content": "用户问:" + "x" * 100 + "\n回答:" + "y" * 100}]
    trimmed = CB.build_real_history_msgs(long_hist, rounds=1, per_msg_chars=10)
    check("单条截断到10字", all(len(m["content"]) == 10 for m in trimmed), trimmed)

    check("空历史返回空", CB.build_real_history_msgs([], rounds=6) == [])
    check("脏数据不抛异常", CB.build_real_history_msgs([None, {}, {"content": ""}], rounds=6) == [])
    check("标记文案存在", "仅作背景" in CB.real_history_marker())

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
