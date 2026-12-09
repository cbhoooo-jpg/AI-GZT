# -*- coding: utf-8 -*-
"""手册瘦身单测：下划线/归档/数据库不入册，标题标注系统维护，上限生效。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import project_manual_manager as PM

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
    tmp = tempfile.mkdtemp(prefix="gzt_man_")
    PM.REPOSITORY_PATH = tmp
    os.makedirs(os.path.join(tmp, "_step_t1"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "归档区"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "src"), exist_ok=True)
    open(os.path.join(tmp, "_step_t1", "x.js"), "w", encoding="utf-8").write("var a=1")
    open(os.path.join(tmp, "归档区", "old.md"), "w", encoding="utf-8").write("# old")
    open(os.path.join(tmp, "data.db"), "wb").write(b"x")
    open(os.path.join(tmp, "沉淀箱.jsonl"), "w", encoding="utf-8").write("{}\n")
    open(os.path.join(tmp, "engine.js"), "w", encoding="utf-8").write("/** 引擎核心 */\nvar e=1\n")
    open(os.path.join(tmp, "index.html"), "w", encoding="utf-8").write("<!-- 入口 -->\n<html></html>")
    for i in range(60):
        open(os.path.join(tmp, "src", f"m{i}.js"), "w", encoding="utf-8").write(f"/** 模块{i} */\n")
    manual = os.path.join(tmp, "项目手册.md")
    open(manual, "w", encoding="utf-8").write(
        "# 项目手册\n\n## 一、项目核心信息\n1. 名称:测试\n\n"
        "## 二、全项目文件明细清单\n| 文件名称 | 所属项目 | 功能描述 |\n| --- | --- | --- |\n\n"
        "## 三、项目所有文件功能明细\n### 旧\n")

    r = PM.ProjectManualManager().update_manual_detail_table("项目手册.md")
    txt = open(manual, encoding="utf-8").read()
    check("更新成功", r.get("code") == 200, r)
    check("下划线目录不入册", "_step_t1" not in txt, "含 _step_t1")
    check("归档区不入册", "归档区" not in txt, "含 归档区")
    check("数据库不入册", "data.db" not in txt, "含 data.db")
    check("沉淀箱不入册", "沉淀箱" not in txt, "含 沉淀箱")
    check("核心文件在册", "engine.js" in txt and "index.html" in txt, "缺核心")
    check("第二章标题标注系统维护", "核心文件清单（系统维护，勿手改）" in txt, txt[:200])
    check("第三章标题标注系统维护", "核心模块说明（系统维护，勿手改）" in txt, "")
    check("出现按目录汇总", "按目录汇总" in txt, "无汇总")
    rows = [ln for ln in txt.splitlines() if ln.startswith("| ") and "---" not in ln]
    check("清单行数受控(<=41)", len(rows) <= 41, len(rows))
    check("第三章模块受控(<=15)", txt.count("### 📄 文件名:") <= 15, txt.count("### 📄 文件名:"))

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
