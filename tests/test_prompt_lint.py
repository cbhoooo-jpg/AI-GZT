# -*- coding: utf-8 -*-
"""提示词冲突检查单测。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import prompt_lint as PL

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
    # 同一文件里两条互斥短语 → 报冲突
    w = PL.scan_text("一次只派一个角色…但一轮可多张卡", "x.md")
    check("派发数量冲突被检出", len(w) == 1 and w[0]["rule"] == "派发数量", w)

    # 只有一条 → 不报
    check("单条不报", PL.scan_text("一轮可多张，一人一张", "x.md") == [])

    # 并行口径冲突
    w = PL.scan_text("不许并行。同轮可派多张卡。", "x.md")
    check("并行口径冲突被检出", any(x["rule"] == "并行口径" for x in w), w)

    # 修复后的正式文案 → 无冲突
    fixed = ("一次回复只处理一个功能链；同轮可派多张卡，但同一角色同轮最多一张；"
             "不同角色用 依赖:T-xxxx 串联执行顺序。禁止两个功能链并行。")
    check("修复后文案无冲突", PL.scan_text(fixed, "x.md") == [], PL.scan_text(fixed))

    # 目录扫描
    d = tempfile.mkdtemp(prefix="gzt_lint_")
    with open(os.path.join(d, "bad.md"), "w", encoding="utf-8") as f:
        f.write("每步都要确认。完成后自主执行。")
    with open(os.path.join(d, "ok.md"), "w", encoding="utf-8") as f:
        f.write("普通内容，无冲突。")
    ws = PL.scan_dir(d)
    check("目录扫描只报坏文件", len(ws) >= 1 and all(x["file"] == "bad.md" for x in ws), ws)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
