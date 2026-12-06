# -*- coding: utf-8 -*-
"""派发门禁（2026-12-06）

背景实测：主控会把"功能需求"改判成「排查/小改」，绕开"后端/前端/联调三卡"，
导致前端卡永远不出现（三条需求前端遗漏 2/3）。

门禁 1：功能卡必须带前端证据（`链路|` 断言或前端文件路径），否则拒绝派发并回执原因。
门禁 2：排查卡结论为"可行/建议实现"时，自动提醒主控补派实现卡。
"""
import re
from typing import Any, Dict, Optional

# 只认「机器断言里的前端文件路径」，不认人工说明里提到的“前端”二字
_FRONTEND_HINTS = (".vue", "index.html", ".html", "templates/", "static/", ".tsx", ".jsx", ".js", ".ts")
_FEATURE_TYPES = ("功能", "feature", "开发")


def _log_rejection(card: Dict[str, Any]) -> None:
    try:
        import json as _json, os as _os, sys as _sys, time as _time
        base = _os.path.dirname(_sys.executable) if getattr(_sys, "frozen", False) else _os.path.dirname(_os.path.abspath(__file__))
        d = _os.path.join(base, "logs")
        _os.makedirs(d, exist_ok=True)
        row = {"ts": _time.strftime("%Y-%m-%d %H:%M:%S"),
               "type": (card or {}).get("type"),
               "assignee": (card or {}).get("assignee"),
               "goal": str((card or {}).get("goal") or "")[:120],
               "verify": str((card or {}).get("verify") or "")[:300]}
        with open(_os.path.join(d, "gate_advice.jsonl"), "a", encoding="utf-8") as f:
            f.write(_json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def is_feature(card: Dict[str, Any]) -> bool:
    return str((card or {}).get("type") or "").strip() in _FEATURE_TYPES


def _machine_part(verify: str) -> str:
    """只取 人工| 之前的机器断言部分（人工说明里的文字不算证据）。"""
    return str(verify or "").split("人工|")[0]


def has_frontend_evidence(card: Dict[str, Any]) -> bool:
    """机器断言里是否含 链路| 或前端文件路径（不看人工说明）。"""
    verify = _machine_part((card or {}).get("verify"))
    if "链路|" in verify or "link|" in verify.lower():
        return True
    low = verify.lower()
    return any(h in low for h in _FRONTEND_HINTS)


# 审查/文档/调研/媒体岗：不实现前端，不适用"功能卡前端证据"门禁
_NON_IMPL_ROLES = ("审查", "文档", "调研", "图片视频", "图片视频处理", "测试")


def is_non_impl_role(card: Dict[str, Any]) -> bool:
    who = str((card or {}).get("assignee") or "").strip()
    return any(r in who for r in _NON_IMPL_ROLES)


_DEV_ROLE = "开发"
_RESEARCH_ROLE = "调研"


def role_advice(card: Dict[str, Any]) -> Optional[str]:
    """任务类型与角色不匹配时给提示（提示制，不阻断）。"""
    t = str((card or {}).get("type") or "").strip()
    who = str((card or {}).get("assignee") or "").strip()
    if t == "排查" and _RESEARCH_ROLE in who:
        return ("提示：这是代码排查（定位 bug/根因），建议派**开发**而不是调研；"
                "调研只做外部检索与资料汇总。排查完由同一开发续修复。")
    if t == "调研" and _DEV_ROLE in who:
        return ("提示：这是调研（外部资料/方案对比），建议派**调研**而不是开发；"
                "开发应专注代码排查与修复。")
    return None


def validate(card: Dict[str, Any]) -> Optional[str]:
    """返回提示原因（提示制，不阻断派发）；None 表示无需提示。

    - 功能卡：有 链路|/前端路径 → 通过；
              有 `纯后端:理由` 且验收含可执行证据（命令|/文件|）→ 通过（记录理由）；
              两者都没有 → 拒绝。
    - 小改/排查/文档等：不拦。
    """
    _ra = role_advice(card)
    if _ra:
        return _ra
    if not is_feature(card):
        return None
    if is_non_impl_role(card):
        return None  # 审查/文档/调研不写前端，免门禁
    if has_frontend_evidence(card):
        return None
    goal = str((card or {}).get("goal") or "")[:60]
    _log_rejection(card)
    reason = str((card or {}).get("backend_only") or "").strip()
    if reason:
        verify = str((card or {}).get("verify") or "")
        if ("命令|" in verify) or ("文件|" in verify):
            print(f"[Gate] 纯后端功能放行（理由:{reason[:40]}）")
            return None
        return (f"提示：功能卡「{goal}」声明了纯后端（理由:{reason[:40]}），但验收缺少可执行证据。"
                f"请补 `命令|…` 或 `文件|…` 断言后重派。")
    return (f"提示：功能卡「{goal}」缺少前端/链路验收，建议补卡。验收建议用 `链路|后端文件::文本::前端文件::文本`"
            f"或明确的前端文件路径（如 templates/index.html）。"
            f"确属纯后端（定时任务/爬虫/CLI/数据管道）时，请写 `纯后端:理由` 并补 命令|/文件| 断言。"
            f"或拆成 后端/前端/联调 三卡并用 `链:`/`链序:` 串联；由你判断是否补派。")


_IMPL_HINTS = ("可行", "可以实现", "建议实现", "可落地", "实施建议", "可以实施", "推荐实现")
_NEG_HINTS = ("不可行", "不建议", "无法实现", "不建议实现", "不建议落地", "不可实施")


def report_suggests_impl(report: str) -> bool:
    txt = str(report or "")
    if not txt:
        return False
    # 否定词优先：「不可行」里含「可行」，必须先排除
    if any(n in txt for n in _NEG_HINTS):
        return False
    return any(h in txt for h in _IMPL_HINTS)


def impl_reminder(task_id: str, goal: str) -> str:
    return (f"【排查结论·待补实现】{task_id}（{str(goal or '')[:40]}）的报告显示「可行/建议实现」。"
            f"请补派实现卡：功能类要带 `链路|` 验收，并用 `链:`/`链序:` 串联后端/前端/联调。")
