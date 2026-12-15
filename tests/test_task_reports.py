# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import task_reports as T
tmp = tempfile.mkdtemp(); old = T._repo_root; T._repo_root = lambda: tmp
try:
    p = T.write_report("T-001", "测试任务", "success", summary="摘要", detail="详情")
    assert os.path.exists(p) and "定时任务报告" in p
    assert "## 结果摘要" in open(p, encoding="utf-8").read()
    open(os.path.join(tmp, "定时任务报告", "项目手册.md"), "w", encoding="utf-8").write("x")
    rs = T.list_reports()
    assert len(rs) == 1 and rs[0]["name"] == "测试任务" and rs[0]["status"] == "成功"
    assert len(T.list_reports(range_="today")) == 1
    assert len(T.list_reports(range_="week")) == 1
    assert "项目手册" not in T.read_report(rs[0]["file"])
    print("PASS task_reports filter/read")
    old_days = T.cleanup_reports(30); assert "0 份" in old_days
    be = T.delete_report(rs[0]["file"]); assert be.startswith("✅") and not os.path.exists(p)
    print("PASS delete/cleanup")
finally:
    T._repo_root = old
    shutil.rmtree(tmp, ignore_errors=True)
