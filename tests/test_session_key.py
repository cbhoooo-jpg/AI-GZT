# -*- coding: utf-8 -*-
"""T-271 会话键复合测试：(project, session_id) → "project::session_id"。

覆盖:键格式/幂等、主控回合锁按项目隔离（同名会话跨项目不再互相阻塞）、
pending 队列按项目隔离、空转计数归一化、SSE 推送与快照按复合键落桶、
旧调用（不带 project）仍按当前项目归一化。
"""
import asyncio
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import api_server as A  # noqa: E402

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
    _saved_cp = A.CURRENT_PROJECT
    try:
        A.CURRENT_PROJECT = {"project_name": "ProjA", "project_root": "/tmp/a",
                             "manual_path": "", "file_list": []}

        # 1) 键格式与幂等
        check("复合键格式", A.session_key("default", "ProjB") == "ProjB::default")
        check("幂等（已复合键原样返回）", A.session_key("ProjB::default") == "ProjB::default")
        check("缺省 project 取当前项目", A.session_key("default") == "ProjA::default")
        check("空 session_id → default", A.session_key("", "ProjB") == "ProjB::default")
        check("sec_ 通道原样返回", A.session_key("sec_2_ProjA") == "sec_2_ProjA")

        # 2) 主控回合锁：同名会话跨项目各自一把锁（不互相阻塞）
        lk_a = A._get_main_turn_lock("default", "ProjA")
        lk_b = A._get_main_turn_lock("default", "ProjB")
        check("不同项目同名会话锁不同对象", lk_a is not lk_b)
        check("同项目同会话锁复用", A._get_main_turn_lock("default", "ProjA") is lk_a)
        check("旧调用（不带 project）落到当前项目锁", A._get_main_turn_lock("default") is lk_a)

        async def _lock_probe():
            await lk_a.acquire()
            try:
                return lk_a.locked(), lk_b.locked()
            finally:
                lk_a.release()

        a_locked, b_locked = asyncio.get_event_loop().run_until_complete(_lock_probe()) \
            if False else asyncio.run(_lock_probe())
        check("ProjA 持锁时 ProjB 同名会话不被阻塞", a_locked is True and b_locked is False,
              (a_locked, b_locked))

        # 3) pending 队列按项目隔离
        mid = A._pending_user_push("default", "hello-A", project="ProjA")
        check("ProjB 读不到 ProjA 的 pending", A._pending_user_pop("default", project="ProjB") == [])
        check("ProjA 能读到自己的 pending",
              any(x.get("id") == mid for x in A._pending_user_pop("default", project="ProjA")))

        # 4) 空转计数：_SessionKeyDict 自动归一化（旧调用 pop(session_id) 也能命中）
        A._MAIN_TURNS_SINCE_DISPATCH.clear()
        A._MAIN_TURNS_SINCE_DISPATCH["ProjA::default"] = 3
        check("旧形态 key 能命中复合桶", A._MAIN_TURNS_SINCE_DISPATCH.pop("default", 0) == 3)
        check("pop 后桶已清空", A._MAIN_TURNS_SINCE_DISPATCH.pop("default", 0) == 0)

        # 5) SSE 推送/快照按复合键落桶（无事件循环时只落 SESSION_LAST_OUTPUT）
        A.SESSION_LAST_OUTPUT.pop("ProjA::default", None)
        A.push_sse_message("default", {"type": "dispatch", "content": "q-A"})
        snap = A.SESSION_LAST_OUTPUT.get("ProjA::default")
        check("push_sse_message 落复合键快照", bool(snap) and snap.get("query") == "q-A", snap)
        check("未落到未复合键", "default" not in A.SESSION_LAST_OUTPUT)
        check("sec_ 通道键不被复合", A.session_key("sec_dispatch_signal") == "sec_dispatch_signal")
    finally:
        A.CURRENT_PROJECT = _saved_cp
        for k in ("ProjA::default",):
            A.SESSION_LAST_OUTPUT.pop(k, None)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
