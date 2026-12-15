# -*- coding: utf-8 -*-
"""工具注册表测试。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import tool_registry as R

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
    names = R.all_names()
    check("工具非空", len(names) > 10, names)
    check("空=全部", R.enabled_for([]) == names)
    check("子集过滤", R.enabled_for(["read_file", "exec_cmd"]) == ["read_file", "exec_cmd"])
    text = R.render(["read_file"])
    check("注入含 read_file", "read_file" in text)
    check("注入不含 write_file", "write_file" not in text)
    full = R.render([])
    for n in ("read_file", "write_file", "exec_cmd", "mainline_edit"):
        check(f"全量含 {n}", n in full)
    check("分组标题", "读与探" in full and "文档维护" in full)
    # 参数名 schema
    pn = R.param_names("read_file")
    check("read_file 参数", {"file_name", "start_line", "end_line"} <= pn, pn)
    check("write_file 含 content", "content" in R.param_names("write_file"))
    check("doc_commit 含 manual_anchor", "manual_anchor" in R.param_names("doc_commit"))
    check("未知工具参数为空", R.param_names("tcp_probe") == set())

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
