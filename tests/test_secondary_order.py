# -*- coding: utf-8 -*-
"""次级上下文顺序单测：历史必须在用户任务之前（与主控账本对齐）。"""
import os
import sys
import tempfile
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)
import orchestrator as om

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
    tmp = tempfile.mkdtemp(prefix="gzt_sec_order_")
    om._BASE_DIR = tmp
    om._build_secondary_sys_tail = lambda slot: "HEAD_RULES"
    om._build_project_context = lambda: "PROJ_CTX"
    om._build_secondary_history_text = lambda h: "SHOULD_NOT_BE_USED"

    proj = "测试项目"
    hist = [
        {"content": "用户问:第一个问题\n回答:第一个回答", "timestamp": int(time.time() * 1000) - 2000},
        {"content": "用户问:第二个问题\n回答:第二个回答", "timestamp": int(time.time() * 1000) - 1000},
    ]
    om._atomic_write_json(om.secondary_history_path(2, proj), {"digest": "历史摘要内容", "messages": hist})

    msgs = om._build_secondary_messages(2, proj, "本轮任务单")
    roles = [m.get("role") for m in msgs]
    texts = [str(m.get("content") or "") for m in msgs]

    check("首条是 head", roles[0] == "system" and "HEAD_RULES" in texts[0], roles)
    check("摘要紧随其后", any("历史摘要内容" in t for t in texts[:3]), texts[:3])
    # 用户任务必须是最后一条 user，且历史消息在它之前
    task_idx = None
    for i, t in enumerate(texts):
        if t == "本轮任务单":
            task_idx = i
    check("任务单是最后一条 user", task_idx is not None and roles[task_idx] == "user" and
          all(r != "user" for r in roles[task_idx + 1:]), (roles, task_idx))
    hist_positions = [i for i, t in enumerate(texts) if "第一个问题" in t or "第二个问题" in t]
    check("历史消息在任务单之前", hist_positions and max(hist_positions) < task_idx, (hist_positions, task_idx))
    check("历史不再塞进 tail 文本", "SHOULD_NOT_BE_USED" not in " ".join(texts), texts[-1][:60])
    check("tail 含项目上下文", any("PROJ_CTX" in t for t in texts[task_idx:]), texts[-1][:60])

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
