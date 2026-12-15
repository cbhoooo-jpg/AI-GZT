# -*- coding: utf-8 -*-
"""MCP 配置与工具测试（不联网）。"""
import os, sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import mcp_store, mcp_tools
ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", name)
    else: fail += 1; print("  FAIL", name, extra)
check("预设存在", {"playwright","fetch","filesystem"} <= set(mcp_store.PRESETS))
check("预设结构", all("command" in v and "args" in v for v in mcp_store.PRESETS.values()))
check("未知预设提示", "未知预设" in mcp_tools.install_preset("nope"))
check("运行环境检查", "node:" in mcp_tools.runtime_check())
check("配置可读", isinstance(mcp_store.load(), list))
print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
