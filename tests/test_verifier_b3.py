# -*- coding: utf-8 -*-
"""B3 冒烟:验收器解析/执行/白名单/格式化/重试提示。"""
import os, sys, tempfile, shutil
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import verifier as V

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  PASS {name}")
    else: fail += 1; print(f"  FAIL {name} {extra}")

root = tempfile.mkdtemp(prefix="gzt_verify_")
os.makedirs(os.path.join(root, "src"), exist_ok=True)
open(os.path.join(root, "src", "a.py"), "w", encoding="utf-8").write("def main():\n    pass\n")

# 1. 解析:标签式 + 散文式（散文退化为人工）
text = "文件|src/a.py; 包含|src/a.py::def main; 人工|按钮文案；行数与字节回显"
items = V.parse_assertions(text)
check("解析出 4 条断言（3 显式 + 1 散文）", len(items) == 4, len(items))
check("文件类型", items[0]["type"] == "file")
check("包含类型", items[1]["type"] == "contains")
check("散文退化为人工", items[3]["type"] == "manual", items[3])

# 2. 执行:全过
res = V.run(items, root)
check("4 项 2 过 0 败 2 待人工", (res["total"], res["passed"], res["failed"], res["skipped"]) == (4, 2, 0, 2), res)

# 3. 执行:文件不存在 / 包含未命中 / 路径越界
bad = V.parse_assertions("文件|src/nope.py; 包含|src/a.py::def nope; 文件|../escape.txt")
res2 = V.run(bad, root)
check("三条全败", res2["failed"] == 3, res2)

# 4. 命令白名单与元字符拦截
res3 = V.run(V.parse_assertions("命令|python -c \"print(1)\""), root)
print("    cmd python -c ->", res3["items"][0]["detail"][:80])
res4 = V.run(V.parse_assertions("命令|powershell -c \"Remove-Item x\""), root)
check("powershell 未执行(待人工)", res4["skipped"] == 1 and "白名单" in res4["items"][0]["detail"], res4["items"][0]["detail"])
res5 = V.run(V.parse_assertions("命令|python -c \"x\" && del a.txt"), root)
check("链式元字符未执行(待人工)", res5["skipped"] == 1 and "元字符" in res5["items"][0]["detail"], res5["items"][0]["detail"])

# 5. 反引号路径可解析（模型常写 `src/a.py`）
res6 = V.run(V.parse_assertions("文件|`src/a.py`"), root)
check("反引号路径可识别", res6["passed"] == 1, res6)

# 6. 格式化与重试提示
fmt = V.format_result(res2)
check("格式化含失败标记", "【验收】" in fmt and "❌" in fmt)
rp = V.retry_prompt(res2, "原任务单内容")
check("重试提示含失败证据", "验收未通过" in rp and "原任务单内容" in rp)

print(f"\n合计 PASS={ok} FAIL={fail}")
shutil.rmtree(root, ignore_errors=True)
sys.exit(0 if fail == 0 else 1)


