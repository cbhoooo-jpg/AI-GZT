# -*- coding: utf-8 -*-
"""派发门禁单测。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import dispatch_gate as G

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
    # 功能卡：有链路断言 → 通过
    c1 = {"type": "功能", "goal": "加导出",
          "verify": "链路|app.py::/api/x::templates/index.html::/api/x"}
    check("功能卡带链路通过", G.validate(c1) is None, G.validate(c1))

    # 功能卡：只有前端路径也算通过
    c2 = {"type": "功能", "goal": "改页面", "verify": "包含|templates/index.html::按钮"}
    check("功能卡带前端路径通过", G.validate(c2) is None, G.validate(c2))

    # 功能卡：纯后端口径 → 拒绝
    c3 = {"type": "功能", "goal": "加接口", "verify": "包含|app.py::/api/x;命令|pytest"}
    reason = G.validate(c3)
    check("纯后端功能卡返回提示", reason is not None and "前端" in reason, reason)

    # 非功能卡不受限
    c4 = {"type": "小改", "goal": "改文档", "verify": "包含|a.md::x"}
    check("小改卡不拦", G.validate(c4) is None, G.validate(c4))
    c5 = {"type": "排查", "goal": "查", "verify": "人工|核"}
    check("排查卡不拦", G.validate(c5) is None, G.validate(c5))

    # 大小写/英文类型
    c6 = {"type": "feature", "goal": "x", "verify": "file|app.py"}
    check("feature 卡同规则", G.validate(c6) is not None, G.validate(c6))

    # 排查报告关键词
    check("报告含可行→提醒", G.report_suggests_impl("结论：可以实现，建议补充接口") is True)
    check("报告无关键词→不提醒", G.report_suggests_impl("结论：不可行，数据缺失") is False)
    check("空报告不提醒", G.report_suggests_impl("") is False)
    check("提醒文案含链", "链:" in G.impl_reminder("T-1", "做导出"))


    # 纯后端声明
    c7 = {"type": "功能", "goal": "定时任务", "backend_only": "定时清理，无页面",
          "verify": "命令|python -m pytest -q"}
    check("纯后端+命令证据通过", G.validate(c7) is None, G.validate(c7))
    c8 = {"type": "功能", "goal": "定时任务", "backend_only": "定时清理",
          "verify": "人工|看一眼"}
    check("纯后端缺证据返回提示", G.validate(c8) is not None, G.validate(c8))
    c9 = {"type": "功能", "goal": "加页面", "verify": "包含|app.py::x"}
    check("无证据无声明返回提示", G.validate(c9) is not None, G.validate(c9))


    # 人工说明里提到“前端”不算证据
    c10 = {"type": "功能", "goal": "加筛选",
           "verify": "包含|app.py::date_from;人工|前端后续再补，界面要加日期框"}
    check("人工提前端不算证据（返回提示）", G.validate(c10) is not None, G.validate(c10))

    # 机器断言里有前端文件路径 → 通过
    c11 = {"type": "功能", "goal": "加筛选",
           "verify": "包含|app.py::date_from;包含|templates/index.html::date_from;人工|核对"}
    check("机器断言含前端路径通过", G.validate(c11) is None, G.validate(c11))


    # 审查/文档/调研卡豁免前端门禁（它们不写前端）
    for role in ("审查", "文档", "调研", "图片视频处理"):
        c = {"type": "功能", "assignee": role, "goal": "核验后端",
             "verify": "包含|app.py::x;命令|pytest"}
        check(f"{role}卡免门禁", G.validate(c) is None, G.validate(c))
    # 开发卡仍受限
    c = {"type": "功能", "assignee": "开发", "goal": "加接口", "verify": "包含|app.py::x"}
    check("开发卡仍会提示", G.validate(c) is not None)

    # 提示制：返回值是提示文案，不是拒绝
    c12 = {"type": "功能", "assignee": "开发", "goal": "x", "verify": "包含|app.py::x"}
    r12 = G.validate(c12)
    check("提示文案以「提示」开头", bool(r12) and r12.startswith("提示"), r12)


    # 排查/调研 角色分工提示
    c13 = {"type": "排查", "assignee": "调研", "goal": "查 bug", "verify": "人工|核"}
    r13 = G.validate(c13)
    check("排查派调研→提示", bool(r13) and "开发" in r13, r13)
    c14 = {"type": "调研", "assignee": "开发", "goal": "查资料", "verify": "人工|核"}
    r14 = G.validate(c14)
    check("调研派开发→提示", bool(r14) and "调研" in r14, r14)
    c15 = {"type": "排查", "assignee": "开发", "goal": "查 bug", "verify": "人工|核"}
    check("排查派开发→不提示", G.validate(c15) is None, G.validate(c15))

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
