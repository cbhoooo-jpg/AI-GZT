# -*- coding: utf-8 -*-
"""定时任务工具：让 AI 自行创建/查看/取消/删除定时任务。"""
from datetime import datetime, timedelta
from typing import Any, Dict


def _mgr():
    from scheduler_manager import scheduler_manager
    return scheduler_manager


def _fmt(t: dict) -> str:
    sc = t.get("schedule") or {}
    if t.get("type") == "long_term":
        sched = f"hour={sc.get('hour')} minute={sc.get('minute')}"
        for k in ("day_of_week", "day", "month"):
            if sc.get(k) not in (None, ""):
                sched += f" {k}={sc.get(k)}"
    else:
        sched = str(sc.get("run_date") or "")
    return (f"[{t.get('id')}] {t.get('name')} | {t.get('type')} | {sched} | "
            f"状态={t.get('status')} | 下次={t.get('next_run_time')} | prompt={str(t.get('prompt') or '')[:80]}")


def create_task(name: str = "", prompt: str = "", delay_minutes: str = "",
                run_date: str = "", hour: str = "", minute: str = "",
                day_of_week: str = "") -> str:
    mgr = _mgr()
    name = str(name or "").strip() or "定时任务"
    prompt = str(prompt or "").strip()
    if not prompt:
        return "❌ 缺少 prompt（到点要执行的指令）"
    if len(name) > 100:
        return "❌ name 过长（最多 100 字）"
    if len(prompt) > 4000:
        return "❌ prompt 过长（最多 4000 字）"
    try:
        if len(mgr.get_all_tasks()) >= 100:
            return "❌ 定时任务数量已达上限（100），请先删除旧任务"
    except Exception:
        pass
    try:
        if str(hour or "").strip() != "":
            # 循环任务（支持每天；day_of_week 传 0-6 或 mon,tue...）
            data = {
                "name": name, "type": "long_term", "prompt": prompt,
                "schedule": {
                    "hour": int(hour),
                    "minute": int(minute or 0),
                },
            }
            if str(day_of_week or "").strip() != "":
                data["schedule"]["day_of_week"] = str(day_of_week).strip()
            t = mgr.create_task(data)
            return f"✅ 已创建循环定时任务\n{_fmt(t)}"
        if str(delay_minutes or "").strip() != "":
            mins = float(delay_minutes)
            if mins <= 0:
                return "❌ delay_minutes 必须大于 0"
            dt = datetime.now() + timedelta(minutes=mins)
        else:
            raw = str(run_date or "").strip().replace("/", "-").replace("T", " ")
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    dt = datetime.strptime(raw[:len(fmt) + 2], fmt)
                    break
                except Exception:
                    dt = None
            if dt is None:
                return "❌ 需要 delay_minutes（如 10）或 run_date（YYYY-MM-DD HH:MM）或 hour/minute"
            if dt < datetime.now() - timedelta(minutes=1):
                return f"❌ 时间已过去: {dt:%Y-%m-%d %H:%M}"
        t = mgr.create_task({
            "name": name, "type": "one_time", "prompt": prompt,
            "schedule": {"run_date": dt.strftime("%Y-%m-%dT%H:%M")},
        })
        return f"✅ 已创建一次性定时任务（{dt:%Y-%m-%d %H:%M}）\n{_fmt(t)}"
    except Exception as e:
        return f"❌ 创建定时任务失败: {e}"


def list_tasks() -> str:
    try:
        tasks = _mgr().get_all_tasks()
        if not tasks:
            return "（暂无定时任务）"
        return "\n".join(_fmt(t) for t in tasks)
    except Exception as e:
        return f"❌ 读取定时任务失败: {e}"


def delete_task(task_id: str = "") -> str:
    tid = str(task_id or "").strip()
    if not tid:
        return "❌ 缺少 task_id"
    try:
        mgr = _mgr()
        t = mgr.get_task(tid)
        if not t:
            return f"❌ 任务不存在: {tid}"
        ok = mgr.delete_task(tid)
        return f"✅ 已删除定时任务: {tid}" if ok else f"❌ 删除失败: {tid}"
    except Exception as e:
        return f"❌ 删除失败: {e}"


def cancel_task(task_id: str = "") -> str:
    tid = str(task_id or "").strip()
    if not tid:
        return "❌ 缺少 task_id"
    try:
        mgr = _mgr()
        t = mgr.get_task(tid)
        if not t:
            return f"❌ 任务不存在: {tid}"
        ok = mgr.cancel_task(tid)
        return f"✅ 已取消定时任务: {tid}" if ok else f"❌ 取消失败: {tid}"
    except Exception as e:
        return f"❌ 取消失败: {e}"


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "schedule_task_create":
        return create_task(str(p.get("name") or ""), str(p.get("prompt") or ""),
                           str(p.get("delay_minutes") or ""), str(p.get("run_date") or ""),
                           str(p.get("hour") or ""), str(p.get("minute") or ""),
                           str(p.get("day_of_week") or ""))
    if name == "schedule_task_list":
        return list_tasks()
    if name == "schedule_task_delete":
        return delete_task(str(p.get("task_id") or ""))
    if name == "schedule_task_cancel":
        return cancel_task(str(p.get("task_id") or ""))
    return f"❌ 未知定时任务工具: {name}"
