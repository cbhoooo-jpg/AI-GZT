# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import backup_service as B
tmp = tempfile.mkdtemp(); old = B.repo_root; B.repo_root = lambda: tmp
try:
    proj = os.path.join(tmp, "proj"); os.makedirs(proj)
    f = os.path.join(proj, "a.txt"); open(f, "w", encoding="utf-8").write("v1")
    rid = B.snapshot(f, source="edit_file")
    assert rid and B.latest_id(f) == rid
    open(f, "w", encoding="utf-8").write("v2")
    assert B.restore(rid).startswith("✅") and open(f, encoding="utf-8").read() == "v1"
    assert B.delete_entry(rid).startswith("✅")
    assert B.git_commit(proj, "[test] backup").startswith("✅")
    print("PASS backup service")
finally:
    B.repo_root = old; shutil.rmtree(tmp, ignore_errors=True)
