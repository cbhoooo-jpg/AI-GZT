# -*- coding: utf-8 -*-
"""T-276 测试：定时任务回合写入对话页历史（source=scheduled）+ 与前端 history/save 合并。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import api_server as API  # noqa: E402
import api_chat as CH  # noqa: E402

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
    tmp = tempfile.mkdtemp(prefix="gzt_t276_")
    old_base = API.BASE_DIR
    try:
        API.BASE_DIR = tmp
        path = CH._safe_chat_history_file("projA")
        # 预置一条普通对话
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"type": "user", "content": "你好", "client_msg_id": "u1"},
                       {"type": "ai", "content": "你好呀"}], f, ensure_ascii=False)

        # 1) 追加触发条 + 回复条
        r1 = CH.append_scheduled_history(
            "projA", "t1", "每日日报", prompt="汇总今日",
            reply="今日汇总如下…", status="success",
            report_file="20261222_090000_t1_每日日报.md",
            executed_at="2026-12-22 09:00:05")
        data = json.load(open(path, encoding="utf-8"))
        check("追加成功返回 True", r1 is True)
        check("追加 2 条（触发条+回复条）", len(data) == 4, len(data))
        trig, rep = data[2], data[3]
        check("触发条 type=scheduled/source=scheduled",
              trig.get("type") == "scheduled" and trig.get("source") == "scheduled", trig)
        check("触发条内容含任务名", "每日日报" in str(trig.get("content")) and "已触发" in str(trig.get("content")), trig)
        check("触发条 time=HH:MM", trig.get("time") == "09:00", trig.get("time"))
        check("触发条带 report_file/sched_key",
              trig.get("report_file", "").endswith(".md")
              and trig.get("sched_key") == "t1@2026-12-22 09:00:05", trig)
        check("回复条 type=ai/source=scheduled",
              rep.get("type") == "ai" and rep.get("source") == "scheduled"
              and rep.get("content") == "今日汇总如下…", rep)
        check("回复条带 task_id/task_name/status",
              rep.get("task_id") == "t1" and rep.get("task_name") == "每日日报"
              and rep.get("status") == "success", rep)

        # 2) 幂等：同 task_id + 同 executed_at 不重复写
        r2 = CH.append_scheduled_history("projA", "t1", "每日日报", prompt="汇总今日",
                                         reply="今日汇总如下…", status="success",
                                         executed_at="2026-12-22 09:00:05")
        data2 = json.load(open(path, encoding="utf-8"))
        check("同 sched_key 重复调用返回 False", r2 is False)
        check("同 sched_key 不重复追加", len(data2) == 4, len(data2))

        # 3) 不同执行时间（同一 task_id 下一轮）→ 正常追加
        r3 = CH.append_scheduled_history("projA", "t1", "每日日报", prompt="汇总今日",
                                         reply="第二轮汇总", status="success",
                                         executed_at="2026-12-23 09:00:02")
        data3 = json.load(open(path, encoding="utf-8"))
        check("不同 executed_at 可再写一轮", r3 is True and len(data3) == 6, len(data3))

        # 4) 失败场景：无回复时自动补错误文案，status=fail
        r4 = CH.append_scheduled_history("projA", "t2", "失败任务", prompt="x",
                                         reply="", status="fail", error="HTTP 500",
                                         executed_at="2026-12-23 10:00:00")
        data4 = json.load(open(path, encoding="utf-8"))
        check("失败场景也写入", r4 is True and len(data4) == 8, len(data4))
        check("失败回复条 status=fail 且含错误文案",
              data4[-1].get("status") == "fail" and "执行失败" in str(data4[-1].get("content"))
              and "HTTP 500" in str(data4[-1].get("content")), data4[-1])
        check("失败触发条 status=fail", data4[-2].get("status") == "fail", data4[-2])

        # 5) 前端 history/save 旧数组落盘 → 合并保留定时任务条目
        frontend_msgs = [{"type": "user", "content": "你好", "client_msg_id": "u1"},
                         {"type": "ai", "content": "你好呀"},
                         {"type": "user", "content": "后发一句", "client_msg_id": "u2"}]
        CH._write_chat_history_file_merged(path, frontend_msgs)
        merged = json.load(open(path, encoding="utf-8"))
        check("前端旧数组落盘不丢定时任务条目",
              len(merged) == len(frontend_msgs) + 6, len(merged))
        check("合并后仍含触发条",
              any(m.get("type") == "scheduled" and m.get("sched_key") == "t1@2026-12-22 09:00:05" for m in merged))
        # 前端已含定时任务条目（切回项目后回读）→ 不重复补
        CH._write_chat_history_file_merged(path, merged)
        merged2 = json.load(open(path, encoding="utf-8"))
        check("前端已含 sched_key 时不重复补", len(merged2) == len(merged), len(merged2))

        # 6) 文件不存在时合并写等价于直接写
        path_new = CH._safe_chat_history_file("projEmpty")
        CH._write_chat_history_file_merged(path_new, frontend_msgs)
        got = json.load(open(path_new, encoding="utf-8"))
        check("文件不存在时直接写入", got == frontend_msgs)
    finally:
        API.BASE_DIR = old_base
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
