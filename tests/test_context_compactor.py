# -*- coding: utf-8 -*-
"""上下文压缩单测：轮数统计、切分、兜底摘要、摘要落盘。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import context_compactor as C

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
    msgs = []
    for i in range(1, 6):
        msgs.append({"role": "user", "content": f"问{i}"})
        msgs.append({"role": "assistant", "content": f"答{i}"})
    check("轮数按 user 计", C.count_rounds(msgs) == 5, C.count_rounds(msgs))

    head, rest = C.split_first_rounds(msgs, 2)
    check("切出前2轮", len(head) == 4 and head[-1]["content"] == "答2", head)
    check("剩余3轮", len(rest) == 6 and rest[0]["content"] == "问3", rest)
    head2, rest2 = C.split_first_rounds(msgs, 10)
    check("保留数大于总量时全切", len(head2) == 10 and rest2 == [])

    txt = C.messages_to_text(msgs)
    check("文本含角色标记", "[user]" in txt and "[assistant]" in txt, txt[:60])

    fb = C.fallback_digest("旧决策：用方案A", "过程\n决策：改用方案B\n闲聊", 10000)
    check("兜底保留决策行", "方案B" in fb and "旧决策" in fb, fb)
    fb2 = C.fallback_digest("", "x" * 500, 100)
    check("兜底受字数上限", len(fb2) <= 100, len(fb2))

    tmp = tempfile.mkdtemp(prefix="gzt_digest_")
    C._DIGEST_DIR = tmp
    C.save_digest("项目A", "default", "摘要内容", 15)
    check("摘要可读回", C.load_digest("项目A", "default") == "摘要内容", C.load_digest("项目A", "default"))
    check("摘要文件存在", os.path.exists(C.digest_path("项目A", "default")))
    m = C.digest_message("摘要内容")
    check("摘要消息格式", m["role"] == "system" and "摘要内容" in m["content"], m)


    # 动态一半规则
    check("30 → 压15留15", C.plan_half(30) == (15, 15), C.plan_half(30))
    check("31 → 压15留16", C.plan_half(31) == (15, 16), C.plan_half(31))
    check("28 → 压14留14", C.plan_half(28) == (14, 14), C.plan_half(28))
    check("1 → 压0留1", C.plan_half(1) == (0, 1), C.plan_half(1))
    check("截断检测:半句判截断", C._looks_truncated("根因并非未落盘，") is True)
    check("截断检测:完整句不判", C._looks_truncated("这是完整的一句话。" * 12) is False)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
