# -*- coding: utf-8 -*-
import os, sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import schedule_tools as S

class FakeMgr:
    def __init__(self): self.tasks = []
    def create_task(self, data):
        t = {"id": "t1", **data, "status": "active", "next_run_time": "2026-01-01 00:00:00"}
        self.tasks.append(t); return t
    def get_all_tasks(self): return self.tasks
    def get_task(self, tid): return next((x for x in self.tasks if x["id"] == tid), None)
    def delete_task(self, tid):
        t = self.get_task(tid)
        if not t: return False
        self.tasks.remove(t); return True
    def cancel_task(self, tid):
        t = self.get_task(tid)
        if not t: return False
        t["status"] = "cancelled"; return True

fm = FakeMgr(); S._mgr = lambda: fm
ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("  PASS", name)
    else: fail += 1; print("  FAIL", name)
r = S.create_task("测试", "查看微信", delay_minutes="10")
check("延迟创建", "已创建一次性" in r and fm.tasks[0]["type"] == "one_time")
check("delay 10 分钟", ":" in fm.tasks[0]["schedule"]["run_date"])
check("列表", "[t1]" in S.list_tasks())
r2 = S.create_task("每日", "日报", hour="9", minute="30")
check("循环创建", "循环" in r2 and fm.tasks[-1]["type"] == "long_term")
check("取消", "已取消" in S.cancel_task("t1"))
check("删除", "已删除" in S.delete_task("t1") and len(fm.tasks) == 1)
check("缺 prompt", "缺少 prompt" in S.create_task("x", ""))
print(f"\n合计 PASS={ok} FAIL={fail}")
sys.exit(0 if fail == 0 else 1)
