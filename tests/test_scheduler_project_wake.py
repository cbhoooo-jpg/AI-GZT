# -*- coding: utf-8 -*-
"""T-275 测试：定时任务按项目归属并静默唤醒原会话。

覆盖:
  A) scheduler_manager.create_task 记录 project_name / session_id 并持久化；
     update_task 传了才更新；老任务无字段 → .get 返回 None（回退当前项目）
  B) schedule_tools.create_task 透传 project_name / session_id
  C) 到点唤醒链路: _enqueue_scheduled_task → _enqueue_main_wake（复合队列键 + 条目带 project/session_id）
     → _build_main_chat_payload 带 project
  D) 静默不切全局项目: _resolve_turn_project 按 project 构造快照且不改 CURRENT_PROJECT；
     项目不存在 → 回退当前项目
"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import scheduler_manager as SM  # noqa: E402
import schedule_tools as ST  # noqa: E402
import api_server as API  # noqa: E402
import api_chat as CH  # noqa: E402
import project_context as PC  # noqa: E402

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
    tmp = tempfile.mkdtemp(prefix="gzt_t275_")
    old_tf = SM.TASKS_FILE
    old_tasks = list(SM.scheduler_manager.tasks)
    old_port = API._SERVER_PORT
    old_wake = API._wake_worker
    old_cp = API.CURRENT_PROJECT
    try:
        SM.TASKS_FILE = os.path.join(tmp, "scheduler_tasks.json")
        SM.scheduler_manager.tasks = []

        # A) create_task 记录字段并持久化
        mgr = SM.scheduler_manager
        t = mgr.create_task({"name": "日报", "type": "one_time",
                             "schedule": {"run_date": "2030-01-01T09:00"},
                             "prompt": "汇总", "project_name": "projA", "session_id": "s1"})
        check("create_task 记录 project_name", t.get("project_name") == "projA", t)
        check("create_task 记录 session_id", t.get("session_id") == "s1", t)
        saved = json.load(open(SM.TASKS_FILE, encoding="utf-8"))
        check("project_name 已持久化", saved[0].get("project_name") == "projA", saved[0])

        # 老任务（无 project 字段）→ 不报错、回退
        old = {"id": "old1", "name": "老任务", "type": "one_time",
               "schedule": {"run_date": "2030-01-01T09:00"}, "prompt": "x", "status": "active"}
        check("老任务 .get 为 None", old.get("project_name") is None)

        # update_task 传了才更新
        mgr.update_task(t["id"], {"name": "日报2", "type": "one_time",
                                  "schedule": {"run_date": "2030-01-01T09:00"},
                                  "prompt": "汇总2", "project_name": "projB"})
        check("update_task 更新 project_name", t.get("project_name") == "projB", t)
        check("update_task 保留 session_id", t.get("session_id") == "s1", t)

        # B) schedule_tools 透传
        class FakeMgr:
            def __init__(self):
                self.tasks = []

            def create_task(self, data):
                t = {"id": "t1", **data, "status": "active", "next_run_time": None}
                self.tasks.append(t)
                return t

            def get_all_tasks(self):
                return self.tasks

            def get_task(self, tid):
                return next((x for x in self.tasks if x["id"] == tid), None)

        fm = FakeMgr()
        old_st_mgr = ST._mgr
        ST._mgr = lambda: fm
        try:
            ST.create_task("n", "p", delay_minutes="5", project_name="projA", session_id="s1")
            check("schedule_tools 一次性透传 project/session",
                  fm.tasks[-1].get("project_name") == "projA"
                  and fm.tasks[-1].get("session_id") == "s1", fm.tasks[-1])
            ST.create_task("n2", "p2", hour="9", minute="0",
                           project_name="projC", session_id="s2")
            check("schedule_tools 循环透传 project/session",
                  fm.tasks[-1].get("project_name") == "projC"
                  and fm.tasks[-1].get("session_id") == "s2", fm.tasks[-1])
        finally:
            ST._mgr = old_st_mgr

        # C) 到点唤醒链路
        API._SERVER_PORT = 0
        API._wake_worker = lambda sid: None  # 不真起线程去 POST
        API._WAKE_QUEUE.clear()
        API._WAKE_WORKERS.clear()
        API._enqueue_scheduled_task({"id": "t9", "prompt": "干活",
                                     "project_name": "projA", "session_id": "s1"})
        key = API.session_key("s1", "projA")
        q = API._WAKE_QUEUE.get(key) or []
        check("wake 队列键为复合键 project::session", key == "projA::s1", key)
        check("队列条目带 project/session_id",
              bool(q) and q[0].get("project") == "projA" and q[0].get("session_id") == "s1", q)
        p1 = API._build_main_chat_payload("q", "s1", "projA")
        check("请求体带 project", p1.get("project") == "projA" and p1.get("session_id") == "s1", p1)
        p0 = API._build_main_chat_payload("q", "default")
        check("无 project 时不带 project 键（旧行为不变）", "project" not in p0, p0)

        # 老任务（无 project 字段）→ 队列键仍为旧形态、条目 project 为空
        API._WAKE_QUEUE.clear()
        API._enqueue_scheduled_task({"id": "t8", "prompt": "老任务"})
        check("老任务回退: 队列键 default", "default" in API._WAKE_QUEUE, list(API._WAKE_QUEUE))
        check("老任务条目 project 为空",
              API._WAKE_QUEUE["default"][0].get("project") == "")

        # D) 静默不切全局项目
        old_cp_ref = API.CURRENT_PROJECT
        API.CURRENT_PROJECT = {"project_name": "projB", "project_root": tmp,
                               "manual_path": "", "file_list": []}
        snap = PC.snapshot_by_name("AI智能助手", r"D:\AI仓库文件夹")
        check("snapshot_by_name 命中 AI智能助手",
              snap is not None and snap.project_name == "AI智能助手"
              and "AI智能助手" in snap.project_root, snap)
        check("snapshot_by_name 不存在的项目返回 None",
              PC.snapshot_by_name("不存在项目_xyz", r"D:\AI仓库文件夹") is None)

        class _Req:
            project = "AI智能助手"
            session_id = "s1"

        s2 = CH._resolve_turn_project(_Req())
        check("_resolve_turn_project 用目标项目快照",
              s2.project_name == "AI智能助手", s2)
        check("未切全局 CURRENT_PROJECT",
              API.CURRENT_PROJECT.get("project_name") == "projB", API.CURRENT_PROJECT)

        class _Req2:
            project = "不存在项目_xyz"
            session_id = "s1"

        s3 = CH._resolve_turn_project(_Req2())
        check("项目不存在 → 回退当前项目",
              s3.project_name == "projB", s3)

        # ChatRequest 可接受可选 project 字段（向后兼容）
        cr = CH.ChatRequest(query="hi", session_id="default")
        check("ChatRequest 默认 project 为空", str(cr.project or "") == "")
        cr2 = CH.ChatRequest(query="hi", session_id="s1", project="AI智能助手")
        check("ChatRequest 接受 project 字段", cr2.project == "AI智能助手")
    finally:
        SM.TASKS_FILE = old_tf
        SM.scheduler_manager.tasks = old_tasks
        API._SERVER_PORT = old_port
        API._wake_worker = old_wake
        API.CURRENT_PROJECT = old_cp
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
