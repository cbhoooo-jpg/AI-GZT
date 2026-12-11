# -*- coding: utf-8 -*-
"""阶段一工具层测试：预算分流、ps: 转换、编辑 diff 回执。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)
import api_server as A
import base_tools as B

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
    # 1) 预算分流：exec_cmd 6000 截断；read_file 6000 不截断
    log_text = "\n".join(f"log line {i}" for i in range(1000))
    out_log = A.truncate_tool_output("exec_cmd", 1, log_text)
    check("exec_cmd 超 6k 被截断", len(out_log) < len(log_text), len(out_log))
    check("exec_cmd 保留省略提示", "省略" in out_log, out_log[:80])

    file_text = "\n".join(f"code line {i}" for i in range(500))
    out_file = A.truncate_tool_output("read_file", 1, file_text)
    check("read_file 不按日志预算截断", out_file == file_text, len(out_file))

    # 2) ps: 转换
    ps_cmd = A._to_ps_command("ps: Get-ChildItem -Name")
    check("ps: 转到 powershell -File", "powershell.exe" in ps_cmd and "-File" in ps_cmd, ps_cmd)
    ps1 = ps_cmd.split('"')[1]
    check("临时 ps1 已生成", os.path.exists(ps1), ps1)
    if os.path.exists(ps1):
        txt = open(ps1, encoding="utf-8-sig").read()
        check("ps1 内容去前缀", txt.strip() == "Get-ChildItem -Name", txt)
        os.remove(ps1)

    # 3) 编辑 diff
    B._repo_root = lambda: _ROOT
    B._work_root = lambda: _ROOT
    tmp = os.path.join(_ROOT, "logs", "tmp")
    os.makedirs(tmp, exist_ok=True)
    f = os.path.join(tmp, "_stage1_diff_test.py")
    open(f, "w", encoding="utf-8").write("def a():\n    return 1\n")
    B.snapshot_before(f)
    open(f, "w", encoding="utf-8").write("def a():\n    return 2\n")
    d = A._edit_diff_summary(f)
    check("diff 回执非空", bool(d) and "变更" in d, d)
    check("diff 含增删行", "+" in d and "-" in d, d)
    os.remove(f)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
