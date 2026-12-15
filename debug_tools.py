# -*- coding: utf-8 -*-
"""只读调试工具：日志、任务状态、调度器状态、系统健康。"""
import os
import sys
from typing import Any, Dict


def _base() -> str:
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


def _log_candidates(kind: str):
    b = _base()
    internal = os.path.join(b, "_internal", "logs")
    outer = os.path.join(b, "logs")
    if b.endswith("_internal"):
        internal = os.path.join(b, "logs")
        outer = os.path.join(os.path.dirname(b), "logs")
    kmap = {
        "trace": ["sched_trace.log", "wake_worker.log"],
        "wake": ["wake_worker.log"],
        "compaction": ["compaction_events.jsonl"],
        "mcp": ["mcp_debug.log"],
        "tool": ["tool/dispatch.log", "tool/dispatch.log"],
        "events": ["system_notices.json", "usage_stats.jsonl"],
    }
    names = kmap.get(str(kind or "trace").lower(), ["sched_trace.log"])
    out = []
    for n in names:
        if "/" in n:
            out += [os.path.join(internal, n), os.path.join(outer, n)]
        else:
            out += [os.path.join(internal, n), os.path.join(outer, n)]
    return out


def log_tail(kind: str = "trace", lines: str = "80") -> str:
    try:
        n = max(1, min(2000, int(lines or 80)))
        tried = []
        for p in _log_candidates(kind):
            tried.append(p)
            if os.path.isfile(p):
                data = open(p, encoding="utf-8", errors="ignore").read().splitlines()
                return f"日志: {p}\n" + "\n".join(data[-n:])
        return "未找到日志: " + "; ".join(tried)
    except Exception as e:
        return f"❌ 读取日志失败: {e}"


def task_state_list(state: str = "", limit: str = "30") -> str:
    try:
        import orchestrator as _o
        _res = _o.list_tasks("default")
        rows = (_res.get("data") if isinstance(_res, dict) else _res) or []
        if not isinstance(rows, list):
            rows = []
        st = str(state or "").strip()
        if st:
            rows = [r for r in rows if st in str(r.get("state_name") or "") or st in str(r.get("doc_state") or "")]
        rows = sorted(rows, key=lambda r: str(r.get("task_id") or ""), reverse=True)[:max(1, int(limit or 30))]
        if not rows:
            return "（无匹配任务）"
        lines = []
        for r in rows:
            lines.append(f"{r.get('task_id')} | {r.get('state_name')} | 文档={r.get('doc_state')} | "
                         f"{(r.get('card') or {}).get('goal', '')[:60]}")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ 读取任务列表失败: {e}"


def task_state_get(task_id: str = "") -> str:
    try:
        import orchestrator as _o
        r = _o.query_task(str(task_id or ""))
        if not r.get("ok"):
            return f"❌ {r.get('msg') or '任务不存在: ' + str(task_id)}"
        m = r.get("data") or r.get("meta") or r.get("task") or {}
        keys = ("task_id", "state_name", "state", "doc_state", "archived_path", "updated_at", "title")
        out = {k: m.get(k) for k in keys if k in m}
        card = m.get("card") or {}
        if card:
            out["goal"] = card.get("goal", "")
            out["verify"] = card.get("verify", "")
        hist = m.get("history") or []
        if hist:
            out["last_history"] = hist[-3:]
        return str(out)[:4000]
    except Exception as e:
        return f"❌ 查询任务失败: {e}"


def scheduler_status() -> str:
    try:
        import scheduler_manager as _sm
        mgr = _sm.scheduler_manager
        tasks = mgr.get_all_tasks()
        active = [t for t in tasks if t.get("status") == "active"]
        lines = [f"调度器运行中: {bool(mgr.scheduler.running)}；任务总数 {len(tasks)}，活跃 {len(active)}"]
        for t in active[:20]:
            lines.append(f"{t.get('id')} | {t.get('name')} | {t.get('type')} | next={t.get('next_run_time')} | "
                         f"last={t.get('last_executed')}")
        recent = []
        for t in tasks:
            for h in (t.get("history") or [])[:1]:
                recent.append((h.get("executed_at", ""), t.get("name"), h.get("status"), h.get("error", "")))
        recent.sort(reverse=True)
        for r in recent[:10]:
            lines.append(f"历史 {r[0]} | {r[1]} | {r[2]} | {str(r[3])[:80]}")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ 读取调度器状态失败: {e}"


def system_health() -> str:
    try:
        out = {}
        try:
            import scheduler_manager as _sm
            out["scheduler_running"] = bool(_sm.scheduler_manager.scheduler.running)
        except Exception as e:
            out["scheduler"] = str(e)
        try:
            import mcp_manager as _mm
            out["mcp_sessions"] = list((getattr(_mm, "_CONNS", {}) or {}).keys())
        except Exception as e:
            out["mcp"] = str(e)
        try:
            import backup_service as _bs
            out["backup_records"] = len(_bs.list_entries(limit=100000))
            out["backup_dir"] = _bs.base_dir()
        except Exception as e:
            out["backup"] = str(e)
        try:
            import task_reports as _tr
            out["report_count"] = len(_tr.list_reports(limit=100000))
        except Exception as e:
            out["reports"] = str(e)
        return str(out)
    except Exception as e:
        return f"❌ 读取系统健康失败: {e}"


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "log_tail":
        return log_tail(str(p.get("kind") or "trace"), str(p.get("lines") or "80"))
    if name == "task_state_list":
        return task_state_list(str(p.get("state") or ""), str(p.get("limit") or "30"))
    if name == "task_state_get":
        return task_state_get(str(p.get("task_id") or ""))
    if name == "scheduler_status":
        return scheduler_status()
    if name == "system_health":
        return system_health()
    return f"❌ 未知调试工具: {name}"
