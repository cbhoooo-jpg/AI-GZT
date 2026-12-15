# -*- coding: utf-8 -*-
"""mainline_edit 通过 dispatch 调用时 section 必须生效（回归）。"""
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import base_tools as bt
tmp = tempfile.mkdtemp()
bt._work_root = lambda: tmp
bt._repo_root = lambda: tmp
bt._safe_path = lambda p: os.path.join(tmp, str(p).replace("\\", "/"))
try:
    bt.dispatch("mainline_edit", {"path": "项目文档/项目主线.md", "section": "一、目标", "text": "目标A"})
    bt.dispatch("mainline_edit", {"path": "项目文档/项目主线.md", "section": "二、阶段", "text": "阶段B"})
    c = open(os.path.join(tmp, "项目文档", "项目主线.md"), encoding="utf-8").read()
    assert "## 一、目标\n目标A" in c, c
    assert "## 二、阶段\n阶段B" in c, c
    print("PASS section 插入生效")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
