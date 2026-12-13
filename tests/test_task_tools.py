# -*- coding: utf-8 -*-
"""任务文档工具测试：open/append/read/claim/state/close。"""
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
    tmp = tempfile.mkdtemp(prefix="gzt_task_")
    B._work_root = lambda: tmp
    B._repo_root = lambda: tmp
    open(os.path.join(tmp, "a.txt"), "w", encoding="utf-8").write("hello target")

    r = json.loads(B.task_open(goal="测试目标", done_when="包含|a.txt::hello target",
                               scope="仅测试", owner=""))
    tid = r.get("task_id")
    check("建任务成功", r.get("ok") and tid, r)

    a = json.loads(B.task_append(tid, "第一条进度", role="开发"))
    check("追加进度", a.get("ok") and "第 1 条" in a.get("summary", ""), a)
    B.task_append(tid, "第二条进度", role="审查")

    rd = json.loads(B.task_read(tid, "5"))
    check("读取含目标", rd.get("goal") == "测试目标", rd)
    check("读取含最近进度", len(rd.get("recent") or []) == 2, rd.get("recent"))

    c1 = json.loads(B.task_claim(tid, "开发"))
    check("首次认领", c1.get("ok") is True, c1)
    c2 = json.loads(B.task_claim(tid, "审查"))
    check("重复认领被拒", c2.get("ok") is False, c2)

    st = json.loads(B.task_state(tid, "待审查"))
    check("改状态", st.get("ok") and st.get("status") == "待审查", st)
    bad_raw = B.task_state(tid, "乱写")
    check("非法状态被拒", '"ok": true' not in bad_raw, bad_raw)

    # 完成条件不满足 → 拒绝关闭
    r2 = json.loads(B.task_open(goal="失败任务", done_when="包含|a.txt::不存在的词"))
    tid2 = r2.get("task_id")
    cl = json.loads(B.task_close(tid2))
    check("完成条件未过也允许关闭（用户确认即归档）", cl.get("ok") is True, cl)

    # 人工项不应阻止关闭
    r3 = json.loads(B.task_open(goal="人工项任务", done_when="包含|a.txt::hello target;人工|看一眼"))
    tid3 = r3.get("task_id")
    cl3 = json.loads(B.task_close(tid3))
    check("人工项不阻止关闭", cl3.get("ok") is True, cl3)

    # 满足 → 关闭归档
    cl2 = json.loads(B.task_close(tid))
    check("关闭成功", cl2.get("ok") is True, cl2)
    check("已归档", "归档区" in str(cl2.get("archived")), cl2)

    # 多行 / 整段【派发】原文传入时，字段应被归一化并解析
    raw_goal = "【派发】\n类型:小改\n目标:行归一化测试\n完成条件:包含|a.txt::hello target\n边界:仅测试\n【/派发】"
    r4 = json.loads(B.task_open(goal=raw_goal))
    tid4 = r4.get("task_id")
    rd4 = json.loads(B.task_read(tid4))
    check("goal 无换行", "\n" not in str(rd4.get("goal")), rd4.get("goal"))
    check("从派发原文解析 goal", "行归一化测试" in str(rd4.get("goal")), rd4.get("goal"))
    check("从派发原文解析完成条件", "hello target" in str(rd4.get("done_when")), rd4.get("done_when"))

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
