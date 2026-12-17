# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import mainline_ensure as M
ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", name)
    else: fail += 1; print("  FAIL", name, extra)
tmp = tempfile.mkdtemp()
try:
    p = M.canonical(tmp)
    check("首次创建", M.ensure_mainline(tmp) is True and os.path.exists(p))
    content = open(p, encoding="utf-8").read()
    check("模板含章节", "## 一、目标" in content and "## 三、任务" in content)
    check("第二次不重复创建", M.ensure_mainline(tmp) is False)
    open(p, "w", encoding="utf-8").write("# 自定义\n内容\n")
    M.ensure_mainline(tmp)
    check("不覆盖已有主线", "自定义" in open(p, encoding="utf-8").read())
    legacy_root = tempfile.mkdtemp()
    open(os.path.join(legacy_root, "项目主线.md"), "w", encoding="utf-8").write("# 旧主线\n")
    check("旧根目录主线迁移", (M.ensure_mainline(legacy_root) is False) and os.path.exists(M.canonical(legacy_root)))
    shutil.rmtree(legacy_root, ignore_errors=True)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
