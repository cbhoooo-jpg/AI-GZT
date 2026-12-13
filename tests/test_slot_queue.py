# -*- coding: utf-8 -*-
"""A 方案（槽位队列）单元测试:只测调度函数，不起线程。"""
import sys, os, tempfile
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import orchestrator as O

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  PASS {name}")
    else: fail += 1; print(f"  FAIL {name} {extra}")

def reset():
    with O._SLOT_LOCK:
        O._SLOT_RUNNING.clear(); O._SLOT_QUEUES.clear()

# 1. 同槽位串行 + 排队位置 + 上限 3
reset()
check("首任务占位", O._acquire_slot("T-1", 2) == "started")
check("同槽第二个排队", O._acquire_slot("T-2", 2) == "queued")
check("排队位置=1", O._queue_position(2, "T-2") == 1)
O._acquire_slot("T-3", 2); O._acquire_slot("T-4", 2)
check("超过上限 3 拒绝", O._acquire_slot("T-5", 2) == "full")

# 2. 释放后出队（返回可启动任务）
launches = O._release_slot(2, "T-1")
check("释放后出队一个", launches == [("T-2", 2)], launches)
check("出队后该槽位又忙", O._SLOT_RUNNING.get(2) == "T-2")

# 3. 不同槽位可并行（总并发上限 3）
reset()
check("槽2启动", O._acquire_slot("T-10", 2) == "started")
check("槽3启动", O._acquire_slot("T-11", 3) == "started")
check("槽4启动", O._acquire_slot("T-12", 4) == "started")
check("槽5因全局并发满而排队", O._acquire_slot("T-13", 5) == "queued")
launches = O._release_slot(3, "T-11")
check("腾出槽3后拉起槽5队首", ("T-13", 5) in launches, launches)

# 4. 队列中的任务不被超时守护扫掉
reset()
tmp = tempfile.mkdtemp(prefix="gzt_q_")
O.SESSIONS_DIR = tmp
O.TASKS_DIR = os.path.join(tmp, "tasks")
os.makedirs(O.TASKS_DIR, exist_ok=True)
meta = O.create_task("排队测试", "default", "p")
O.advance(meta["task_id"], O.STATE_DISPATCH_PENDING, "排队中", state_name="排队中", queued=True)
# 把 deadline 改成过去，模拟"排队很久"
O._set_task_fields(meta["task_id"], deadline_at=1)
killed = O.tick_timeout()
check("排队任务不被判超时", meta["task_id"] not in killed, killed)
O._set_task_fields(meta["task_id"], queued=False, deadline_at=1)
killed2 = O.tick_timeout()
check("取消排队后也不再判超时（任务无截止时间）", meta["task_id"] not in killed2, killed2)


# ---- B4-lite:依赖解析 / 路径冲突 ----
check("依赖解析去重排序", O.extract_dep_ids("依赖 T-1, t-2；T-1") == ["T-1", "T-2"], O.extract_dep_ids("依赖 T-1, t-2；T-1"))
check("路径提取", O._task_paths({"scope": "D:/a/b.md;D:/c"}) == ["D:/a/b.md", "D:/c"], O._task_paths({"scope": "D:/a/b.md;D:/c"}))
check("路径重叠-父子", O._paths_overlap("D:/a/b", "D:/a/b/c") is True)
check("路径重叠-前缀不算", O._paths_overlap("D:/a/b", "D:/a/bc") is False)


check("角色匹配容忍前导@", O.match_role_slot(
    [{"slot": 2, "persona_name": "开发", "display_name": "开发", "available": True}], "@开发") == 2)


check("包含断言取纯路径", O._task_paths({"verify": "包含|D:/a/b.md::文本"}) == ["D:/a/b.md"], O._task_paths({"verify": "包含|D:/a/b.md::文本"}))

print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
