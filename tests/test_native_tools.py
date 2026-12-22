# -*- coding: utf-8 -*-
"""Native tool schema builder tests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import native_tools as nt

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
    tools = nt.build_native_tools(1)
    names = {t["function"]["name"] for t in tools}
    check("生成工具列表", len(tools) > 0)
    check("包含 exec_cmd", "exec_cmd" in names)
    check("schema 格式", all(t.get("type") == "function" and t.get("function", {}).get("name") for t in tools))
    read = next((t for t in tools if t["function"]["name"] == "read_file"), None)
    check("read_file 参数", read and "file_name" in read["function"]["parameters"]["properties"])
    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
