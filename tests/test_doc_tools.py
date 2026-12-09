# -*- coding: utf-8 -*-
"""文档工作流工具单测：doc_commit / doc_batch。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import base_tools as B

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
    tmp = tempfile.mkdtemp(prefix="gzt_doc_")
    B._work_root = lambda: tmp
    B._repo_root = lambda: tmp

    # 准备报告与主线
    os.makedirs(os.path.join(tmp, "项目文档"), exist_ok=True)
    rep = os.path.join(tmp, "报告.md")
    open(rep, "w", encoding="utf-8").write("# 报告\n内容")
    mainline = os.path.join(tmp, "项目文档", "项目主线.md")
    open(mainline, "w", encoding="utf-8").write("- T-0001 旧任务\n")

    r = json.loads(B.doc_commit(task_id="T-9001", digest="要点A;要点B",
                                mainline="- T-9001 新任务", report=rep,
                                conclusion="结论X"))
    check("doc_commit 成功", r.get("ok") is True, r)
    check("归档已生成", bool(r.get("archived")) and os.path.exists(r["archived"]), r.get("archived"))
    check("要点新增 3 条", r.get("digest_added") == 3, r.get("digest_added"))
    dg = open(os.path.join(tmp, "项目文档", "知识区", "要点集.md"), encoding="utf-8").read()
    check("要点内容落盘", "结论X" in dg and "要点A" in dg, dg)
    ml = open(mainline, encoding="utf-8").read()
    check("主线追加新行", "T-9001 新任务" in ml, ml)

    # 同 task_id 再提交 → 替换不重复
    B.doc_commit(task_id="T-9001", mainline="- T-9001 已更新")
    ml2 = open(mainline, encoding="utf-8").read()
    check("主线按 task_id 替换", ml2.count("T-9001") == 1 and "已更新" in ml2, ml2)

    # 去重：相同要点不重复写
    before = open(os.path.join(tmp, "项目文档", "知识区", "要点集.md"), encoding="utf-8").read()
    B.doc_commit(task_id="T-9002", digest="要点A")
    after = open(os.path.join(tmp, "项目文档", "知识区", "要点集.md"), encoding="utf-8").read()
    check("要点去重", before == after, after)

    # doc_batch
    box = os.path.join(tmp, "沉淀箱.jsonl")
    rows = [
        {"task_id": "T-9101", "conclusion": "批量结论1", "points": "批量要点1", "archive": rep},
        {"task_id": "T-9102", "conclusion": "批量结论2", "points": "", "archive": ""},
        {"task_id": "T-9103", "conclusion": "批量结论3", "points": "", "archive": ""},
    ]
    open(box, "w", encoding="utf-8").write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    rb = json.loads(B.doc_batch("2"))
    check("doc_batch 处理 2 条", rb.get("processed") == 2, rb)
    check("doc_batch 剩余 1 条", rb.get("remaining") == 1, rb)
    check("doc_batch 归档 1 份", rb.get("archived") == 1, rb)
    left = open(box, encoding="utf-8").read().strip()
    check("沉淀箱已删除已消费行", "T-9101" not in left and "T-9103" in left, left)

    # dispatch 可路由
    out = B.dispatch("doc_commit", {"task_id": "T-9200", "digest": "x"})
    check("dispatch 路由 doc_commit", out is not None and "summary" in str(out), out)


    # 手册更新（追加 + 替换）
    man = os.path.join(tmp, "游戏引擎项目手册.md")
    open(man, "w", encoding="utf-8").write("# 手册\n- 旧能力:无\n")
    r3 = json.loads(B.doc_commit(task_id="T-9300", manual="- 新能力:控制台", manual_path=man))
    check("手册追加成功", r3.get("manual") != "" and "新能力:控制台" in open(man, encoding="utf-8").read(), r3)
    r4 = json.loads(B.doc_commit(task_id="T-9301", manual="- 新能力:控制台+暂停",
                                 manual_anchor="新能力:控制台", manual_path=man))
    man_txt = open(man, encoding="utf-8").read()
    check("手册按关键字替换", "控制台+暂停" in man_txt and man_txt.count("新能力") == 1, man_txt)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
