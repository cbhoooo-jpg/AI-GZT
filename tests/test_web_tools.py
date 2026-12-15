# -*- coding: utf-8 -*-
"""网络工具测试（不发外部请求）。"""
import os, sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import web_tools as W
ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", name)
    else: fail += 1; print("  FAIL", name, extra)
check("拒绝非 http", "只支持 http/https" in W.web_fetch("file:///etc/passwd"))
check("拒绝内网", "内网" in W.web_fetch("http://127.0.0.1:8000/") or "内网" in W._cfg().get("allow_private", ""))
check("搜索缺 query", "缺少 query" in W.web_search(""))
check("默认 provider auto", W._cfg().get("provider", "auto") in ("auto", "bing", "baidu", "ddg", "brave", "tavily"))
print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
