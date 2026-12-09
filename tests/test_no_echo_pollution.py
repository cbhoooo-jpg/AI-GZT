# -*- coding: utf-8 -*-
"""防回归：指令 JSON / 编辑内容不得回显进 response（会污染对话历史）。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("api_server.py",)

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
        src = open(p, encoding="utf-8").read()
        check(f"{name} 无指令JSON回显",
              'response += f"{json.dumps(func_call' not in src)
        check(f"{name} 无编辑内容回显",
              "response += f\"🔧 **修改操作" not in src)
        check(f"{name} 仍保留直接分发",
              "base_tools as _bt_direct" in src or "base_tools as _bt_mod" in src)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
