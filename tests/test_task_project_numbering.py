# -*- coding: utf-8 -*-
"""T-273 测试：任务号按项目独立编号（新老并存）。

覆盖:
  A) 目录结构与取号规则: sessions/tasks/<项目>/T-001（项目内连续），两个项目互不影响
  B) 跨项目派发按目标项目取号（project_name 传谁就扫谁的目录）
  C) 新老并存: 根下老任务 sessions/tasks/T-111 仍可被 get_task / query_task /
     debug_tools.task_state_get / advance 读写；list_tasks / _iter_task_dirs 同时枚举新老
  D) 老任务目录不被迁移、不改写
"""
import json
import os
import shutil
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import orchestrator as O  # noqa: E402
import base_tools as BT  # noqa: E402
import debug_tools as DT  # noqa: E402
import api_server  # noqa: E402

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
    tmp = tempfile.mkdtemp(prefix="gzt_t273_")
    old_tasks_dir = O.TASKS_DIR
    old_sessions_dir = O.SESSIONS_DIR
    old_cp = api_server.CURRENT_PROJECT
    prev_ov = getattr(BT._WORK_ROOT_TLS, "override", None)
    try:
        O.SESSIONS_DIR = tmp
        O.TASKS_DIR = os.path.join(tmp, "tasks")
        os.makedirs(O.TASKS_DIR, exist_ok=True)
        # 任务文档写进临时工作根，别污染真实项目目录
        BT._WORK_ROOT_TLS.override = tmp
        api_server.CURRENT_PROJECT = {"project_name": "projA", "project_root": tmp}

        # A) 两个项目各建一个任务：号都从 T-001 起
        mA = O.create_task("项目A任务", "default", "projA")
        mB = O.create_task("项目B任务", "default", "projB")
        check("项目A 首个任务 T-001", mA["task_id"] == "T-001", mA["task_id"])
        check("项目B 首个任务 T-001", mB["task_id"] == "T-001", mB["task_id"])
        pA = os.path.join(O.TASKS_DIR, "projA", "T-001", "meta.json")
        pB = os.path.join(O.TASKS_DIR, "projB", "T-001", "meta.json")
        check("A 目录 sessions/tasks/projA/T-001/meta.json", os.path.isfile(pA), pA)
        check("B 目录 sessions/tasks/projB/T-001/meta.json", os.path.isfile(pB), pB)

        # 项目内连续
        mA2 = O.create_task("项目A任务2", "default", "projA")
        mB2 = O.create_task("项目B任务2", "default", "projB")
        check("项目A 第二个 T-002", mA2["task_id"] == "T-002", mA2["task_id"])
        check("项目B 第二个 T-002", mB2["task_id"] == "T-002", mB2["task_id"])

        # B) 跨项目派发按目标项目取号：当前项目 A，目标项目 B
        mCross = O.create_task("跨项目派发", "default", "projC")
        check("跨项目按目标项目取号（projC → T-001）", mCross["task_id"] == "T-001", mCross["task_id"])
        check("projC 目录落盘",
              os.path.isfile(os.path.join(O.TASKS_DIR, "projC", "T-001", "meta.json")))
        check("A 的号未被 projC 影响", O._new_task_id("projA") == "T-003", O._new_task_id("projA"))

        # 按项目精确取任务（同号不同项目互不串）
        gA = O.get_task("T-001", "projA") or {}
        gB = O.get_task("T-001", "projB") or {}
        check("get_task 带项目取到各自 meta",
              gA.get("requirement") == "项目A任务" and gB.get("requirement") == "项目B任务",
              (gA.get("requirement"), gB.get("requirement")))

        # C) 新老并存：手工放一个根下老任务
        old_dir = os.path.join(O.TASKS_DIR, "T-111")
        os.makedirs(old_dir, exist_ok=True)
        with open(os.path.join(old_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"task_id": "T-111", "session_id": "default", "project_name": "oldproj",
                       "requirement": "老任务", "state": 1, "state_name": "开发中",
                       "created_at": 1, "updated_at": 1, "history": []}, f, ensure_ascii=False)

        gOld = O.get_task("T-111") or {}
        check("老任务 get_task 可读", gOld.get("requirement") == "老任务", gOld)
        check("老任务 task_dir 仍在根", os.path.normcase(O.task_dir("T-111")) ==
              os.path.normcase(old_dir), O.task_dir("T-111"))
        qOld = O.query_task("T-111")
        check("老任务 query_task 可读", qOld.get("ok") is True, qOld.get("msg"))
        sOld = DT.task_state_get("T-111")
        check("老任务 task_state_get 可读", "开发中" in sOld, sOld[:120])
        O.advance("T-111", O.STATE_DEV_RUNNING, "老任务流转")
        check("老任务 advance 仍写回根目录",
              (O.get_task("T-111") or {}).get("state_name") == "开发中"
              and os.path.isfile(os.path.join(old_dir, "meta.json")))

        # list_tasks 同时枚举新老
        rows = (O.list_tasks() or {}).get("data") or []
        ids = {(r.get("project_name"), r.get("task_id")) for r in rows}
        check("list_tasks 含新任务", ("projA", "T-001") in ids and ("projB", "T-001") in ids, ids)
        check("list_tasks 含老任务", ("oldproj", "T-111") in ids, ids)
        check("_iter_task_dirs 同时枚举新老",
              any(os.path.basename(p) == "T-111" for _n, p in O._iter_task_dirs())
              and any(os.path.basename(p) == "T-001" for _n, p in O._iter_task_dirs()))

        # 清理逻辑按新老目录统一计数（不报错）
        removed = O._prune_old_tasks()
        check("_prune_old_tasks 兼容新老目录（不抛异常）", isinstance(removed, int), removed)

        # 老任务未被迁移/改写（仍在根，不在任何项目子目录下）
        check("老任务未被迁移", os.path.isfile(os.path.join(old_dir, "meta.json"))
              and not os.path.exists(os.path.join(O.TASKS_DIR, "oldproj", "T-111")))
    finally:
        O.TASKS_DIR = old_tasks_dir
        O.SESSIONS_DIR = old_sessions_dir
        api_server.CURRENT_PROJECT = old_cp
        BT._WORK_ROOT_TLS.override = prev_ov
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
