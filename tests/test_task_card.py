# -*- coding: utf-8 -*-
"""B1 任务单协议 + B0 度量 冒烟（使用临时目录，不触碰真实 sessions）。"""
import os, sys, tempfile, json
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import task_card
from task_card import parse_card, render_card, role_blocked_in_fast_lane

ok = 0; fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1; print(f"  PASS {name}")
    else:
        fail += 1; print(f"  FAIL {name} {extra}")

full = """先看一下这个排查项。

【派发】
类型：排查
目标：确认主控唤醒注入为什么丢历史
验收：产出文件存在 项目文档/x.md；含三处行号依据
范围：（只读，无改动）
产出：项目文档/x.md
依赖：无
【/派发】

@开发
"""
c = parse_card(full)
check("解析出任务单", c is not None)
check("类型=排查", c and c["type"] == "排查", c and c["type"])
check("通道=快车道", c and c["lane"] == "快车道")
check("fast_lane=True", c and c["fast_lane"] is True)
check("验收字段", c and "行号" in c["verify"])
check("渲染含任务单", "【任务单】" in render_card(c))

no_verify = "【派发】\n类型：小改\n目标：改个文案\n【/派发】"
check("缺验收→None", parse_card(no_verify) is None)

check("无任务单→None", parse_card("直接说句话 @开发") is None)

half = "【派发】\n类型:小修\n验收:文件存在 a.py\n【/派发】"
c2 = parse_card(half)
check("小修归一为小改", c2 and c2["type"] == "小改")
check("半角冒号可解析", c2 and c2["verify"] == "文件存在 a.py")

c3 = parse_card("【派发】\n类型：重构\n验收：x\n【/派发】")
check("重构归一为大改", c3 and c3["type"] == "大改" and c3["fast_lane"] is False)

check("快车道拦截审查", role_blocked_in_fast_lane("审查") is True)
check("快车道拦截文档", role_blocked_in_fast_lane("文档") is True)
check("开发不拦截", role_blocked_in_fast_lane("开发") is False)

# ---- 度量 + create_task 集成（临时目录） ----
import orchestrator, orch_metrics
tmp = tempfile.mkdtemp(prefix="gzt_orch_")
orchestrator.SESSIONS_DIR = tmp
orchestrator.TASKS_DIR = os.path.join(tmp, "tasks")
os.makedirs(orchestrator.TASKS_DIR, exist_ok=True)
orch_metrics._METRICS_DIR = tmp
orch_metrics._METRICS_FILE = os.path.join(tmp, "orch_metrics.jsonl")

meta = orchestrator.create_task("需求原文", "default", "测试项目", card=c)
check("create_task 写入 type", meta.get("type") == "排查", meta.get("type"))
check("create_task 写入 lane", meta.get("lane") == "快车道")
check("create_task 写入 card", isinstance(meta.get("card"), dict))

os.makedirs(os.path.dirname(orch_metrics._METRICS_FILE), exist_ok=True)
orch_metrics.record(meta["task_id"], type=meta["type"], lane=meta["lane"], wall_ms=12)
rows = orch_metrics.recent(5)
check("度量落盘", len(rows) == 1 and rows[0]["type"] == "排查", rows)

# 沉淀解析
rep = "完成了。\n【沉淀】\n结论：根因是 X\n要点：old 分支不绕标记\n档案：项目文档/x.md"
d = orchestrator._extract_digest(rep)
check("沉淀-结论", d["conclusion"] == "根因是 X", d)
check("沉淀-档案", d["archive"] == "项目文档/x.md", d)

# ---- 2026-12-05:项目字段 + 旧链路自动补最小验收 ----
c = parse_card("【派发】\n类型:小改\n项目:文件生成\n目标:x\n验收:人工|核\n【/派发】")
check("任务单项目字段", c is not None and c.get("project") == "文件生成", c)
a1 = task_card.auto_card_from_text("写入 D:/AI仓库文件夹/文件生成/项目文档/归档区/2026-12/ 并更新索引")
check("自动补目录断言", a1 is not None and a1["verify"].startswith("目录|"), a1)
a2 = task_card.auto_card_from_text("生成报告到 D:/AI仓库文件夹/文件生成/项目文档/报告.md")
check("自动补文件断言", a2 is not None and a2["verify"].startswith("文件|"), a2)
a3 = task_card.auto_card_from_text("只读核验 D:/AI仓库文件夹/文件生成/项目文档/项目主线.md 的行数")
check("只读不生成断言", a3 is None, a3)


# ---- 2026-12-05:派给写成 @角色 也要能解析 ----
c2 = parse_card("【派发】\n类型:小改\n派给:@开发\n目标:x\n验收:人工|核\n【/派发】")
check("派给带@也剥净", c2 is not None and c2.get("assignee") == "开发", c2)


# ---- 2026-12-06:卡片链字段 ----
_c1 = parse_card("【派发】\n类型:功能\n派给:开发\n链:功能看板\n链序:2/3\n目标:前端卡\n验收:人工|核\n【/派发】")
check("chain 名称", _c1 and _c1.get("chain") == "功能看板", _c1)
check("chain_seq/total", _c1 and _c1.get("chain_seq") == 2 and _c1.get("chain_total") == 3, _c1)
_c2 = parse_card("【派发】\n类型:功能\n派给:开发\n链序:1\n目标:x\n验收:人工|核\n【/派发】")
check("链序无斜杠按1处理", _c2 and _c2.get("chain_seq") == 1, _c2)


# ---- 2026-12-06:纯后端声明字段 ----
_c3 = parse_card("【派发】\n类型:功能\n派给:开发\n纯后端:定时任务无页面\n目标:x\n验收:命令|pytest\n【/派发】")
check("纯后端字段解析", _c3 and _c3.get("backend_only") == "定时任务无页面", _c3)

# ---- 2026-12-14:复用卡带「本次增量」列表，task_ref 只取任务号 ----
_c4 = parse_card("【派发】\n类型:小改\n派给:开发\n任务:T-088\n本次增量:\n- 改成 15%\n- 保留参数\n目标:x\n完成条件:包含|README.md::15%\n参考:README.md\n【/派发】")
check("复用+本次增量 task_ref", _c4 and _c4.get("task_ref") == "T-088", _c4)
check("本次增量进 delta", _c4 and "15%" in str(_c4.get("delta")), _c4)
check("参考字段解析", _c4 and _c4.get("ref") == "README.md", _c4)

print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
