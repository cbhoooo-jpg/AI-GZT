# -*- coding: utf-8 -*-
"""防回归:工具执行路径不得同步调用 rag_manager.add_file。

背景（2026-12-07）:orchestrator 的写入工具同步调用 add_file，改一次文件就阻塞约 100 秒，
索引结束后才执行下一条修改，表现为"每次修改间隔 2 分钟"。
所有写入必须走 rag_write_queue.enqueue；直接调用仅允许作为 enqueue 失败时的兜底。
"""
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("orchestrator.py", "api_server.py")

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
    for name in FILES:
        p = os.path.join(_ROOT, name)
        if not os.path.exists(p):
            check(f"{name} 存在", False, p)
            continue
        lines = open(p, encoding="utf-8").read().splitlines()
        bad = []
        for i, ln in enumerate(lines):
            if "rag_manager.add_file(" not in ln:
                continue
            prev = "\n".join(lines[max(0, i - 4):i])
            if "except Exception" in prev:
                continue  # 允许作为兜底
            bad.append((i + 1, ln.strip()))
        check(f"{name} 无同步 add_file", not bad, bad[:3])

    # 队列必须被真正使用
    orch = open(os.path.join(_ROOT, "orchestrator.py"), encoding="utf-8").read()
    check("orchestrator 走 enqueue", orch.count("enqueue(") >= 4, orch.count("enqueue("))
    api = open(os.path.join(_ROOT, "api_server.py"), encoding="utf-8").read()
    _n = api.count("_rag_queue.enqueue(") + api.count("rag_write_queue.enqueue(")
    check("api_server 走 enqueue", _n >= 9, _n)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
