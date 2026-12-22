# -*- coding: utf-8 -*-
"""定时任务执行报告：系统统一写入仓库根「定时任务报告/」。"""
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List

_BASE = os.path.dirname(os.path.abspath(__file__))


def _repo_root() -> str:
    try:
        import base_tools as _bt
        return _bt._repo_root()
    except Exception:
        return os.path.dirname(_BASE)


def report_dir() -> str:
    d = os.path.join(_repo_root(), "定时任务报告")
    os.makedirs(d, exist_ok=True)
    return d


def _safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\r\n]+', "_", str(s or "任务")).strip()[:40] or "任务"


def write_report(task_id: str, task_name: str, status: str, summary: str = "",
                 detail: str = "", error: str = "", triggered_at: str = "",
                 batch_ids: List[str] = None, project_name: str = "") -> str:
    try:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        d = report_dir()
        fn = f"{time.strftime('%Y%m%d_%H%M%S')}_{_safe_name(task_id)}_{_safe_name(task_name)}.md"
        path = os.path.join(d, fn)
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(d, fn[:-3] + f"_{n}.md")
        lines = [
            "# 定时任务报告", "",
            f"- 任务ID：{task_id}",
            f"- 任务名：{task_name}",
            f"- 执行时间：{triggered_at or now}",
            f"- 报告时间：{now}",
            f"- 状态：{'成功' if status == 'success' else '失败'}",
            "- 触发方式：定时任务",
        ]
        if str(project_name or "").strip():
            lines.append(f"- 所属项目：{str(project_name).strip()}")
        if batch_ids and len(batch_ids) > 1:
            lines.append(f"- 合并执行任务：{', '.join(batch_ids)}")
        lines += ["", "## 结果摘要", "", (summary or "（无）")[:500], "", "## 执行详情", "", (detail or "（无）")[:20000], ""]
        if error:
            lines += ["## 错误信息", "", str(error)[:2000], ""]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return path
    except Exception as e:
        print(f"[task_reports] 写报告失败: {e}")
        return ""


def _report_files() -> List[str]:
    d = report_dir()
    return sorted([f for f in os.listdir(d)
                   if f.endswith(".md") and re.match(r"\d{8}_\d{6}_", f)], reverse=True)


def _parse_dt(txt: str):
    try:
        return datetime.strptime(str(txt or "").strip(), "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def list_reports(limit: int = 200, range_: str = "all", date: str = "") -> List[Dict[str, Any]]:
    try:
        files = _report_files()
        now = datetime.now()
        low = None
        if range_ == "today":
            low = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif range_ == "week":
            low = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        elif range_ == "month":
            low = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        want_date = str(date or "").strip()
        out = []
        for fn in files:
            p = os.path.join(report_dir(), fn)
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
                meta = {}
                for key in ("任务ID", "任务名", "执行时间", "报告时间", "状态", "触发方式"):
                    m = re.search(rf"^- {key}：(.*)$", txt, re.M)
                    if m:
                        meta[key] = m.group(1).strip()
                m = re.search(r"## 结果摘要\s*\n+(.*?)(?=\n## |\Z)", txt, re.S)
                summary = (m.group(1).strip() if m else "")
                dt = _parse_dt(meta.get("执行时间", "")) or _parse_dt(meta.get("报告时间", ""))
                if low is not None and dt is not None and dt < low:
                    continue
                if want_date:
                    if dt is None or dt.strftime("%Y-%m-%d") != want_date:
                        continue
                out.append({"file": fn, "path": p, "task_id": meta.get("任务ID", ""),
                            "name": meta.get("任务名", ""), "executed_at": meta.get("执行时间", ""),
                            "status": meta.get("状态", ""), "summary": summary[:300],
                            "size": os.path.getsize(p)})
            except Exception:
                continue
        out.sort(key=lambda x: x.get("executed_at") or "", reverse=True)
        return out[:limit]
    except Exception as e:
        print(f"[task_reports] 列报告失败: {e}")
        return []


def delete_report(filename: str) -> str:
    fn = os.path.basename(str(filename or "").strip())
    if not re.match(r"\d{8}_\d{6}_.*\.md$", fn):
        return "❌ 只能删除定时任务报告文件"
    p = os.path.join(report_dir(), fn)
    if not os.path.isfile(p):
        return f"❌ 报告不存在: {fn}"
    try:
        os.remove(p)
        return f"✅ 已删除报告: {fn}"
    except Exception as e:
        return f"❌ 删除失败: {e}"


def cleanup_reports(days: int = 30) -> str:
    try:
        cutoff = datetime.now() - timedelta(days=int(days or 30))
        deleted = 0
        for fn in _report_files():
            p = os.path.join(report_dir(), fn)
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
                m = re.search(r"^- 执行时间：(.*)$", txt, re.M) or re.search(r"^- 报告时间：(.*)$", txt, re.M)
                dt = _parse_dt(m.group(1)) if m else None
                if dt is None:
                    try:
                        dt = datetime.fromtimestamp(os.path.getmtime(p))
                    except Exception:
                        continue
                if dt < cutoff:
                    os.remove(p)
                    deleted += 1
            except Exception:
                continue
        return f"✅ 已清理 {days} 天前的报告 {deleted} 份"
    except Exception as e:
        return f"❌ 清理失败: {e}"


def read_report(filename: str) -> str:
    try:
        d = report_dir()
        p = os.path.normpath(os.path.join(d, os.path.basename(filename)))
        if not p.startswith(os.path.normpath(d) + os.sep) or not os.path.isfile(p):
            return f"❌ 报告不存在: {filename}"
        return open(p, encoding="utf-8", errors="ignore").read()
    except Exception as e:
        return f"❌ 读取报告失败: {e}"
