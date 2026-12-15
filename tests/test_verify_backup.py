# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import base_tools as bt, backup_service as bs
tmp = tempfile.mkdtemp()
old = (bt._safe_path, bt._repo_root, bt._work_root, bs.repo_root)
bt._safe_path = lambda p: os.path.join(tmp, str(p))
bt._repo_root = lambda: tmp
bt._work_root = lambda: tmp
bs.repo_root = lambda: tmp
try:
    f = os.path.join(tmp, "a.txt")
    open(f, "w", encoding="utf-8").write("v1\n")
    bt.snapshot_before("a.txt")
    open(f, "w", encoding="utf-8").write("v1\nv2\n")
    r = bt.verify_edit("a.txt")
    assert '"changed": true' in r, r
    assert "+1" in r, r
    print("PASS verify_edit unified backup")
finally:
    bt._safe_path, bt._repo_root, bt._work_root, bs.repo_root = old
    shutil.rmtree(tmp, ignore_errors=True)
