# -*- coding: utf-8 -*-
"""工具配方测试（不联网）。"""
import os, sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import tool_recipes as R
ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", name)
    else: fail += 1; print("  FAIL", name, extra)
rs = R.enabled()
check("内置 smoke_page", any(r["name"] == "smoke_page" for r in rs))
check("注册名带前缀", any(t["name"] == "recipe__smoke_page" for t in R.render_for_registry()))
check("步骤非空", all(r.get("steps") for r in rs))
code, out, err = R.execute("no_such", {}), "", ""
check("未知配方报错", "未找到" in R.execute("no_such", {}))
print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
