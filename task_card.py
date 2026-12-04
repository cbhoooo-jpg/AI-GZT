# -*- coding: utf-8 -*-
"""任务单协议（B1）：从主控回复中解析【派发】块，并把任务类型映射为流程通道。

设计原则（与《多模型协调效率优化方案》一致）：
1. **零回归**：解析不到【派发】块 → 返回 None，调用方完全走旧逻辑（整段原文派发）。
2. **不引入 JSON**：沿用中文方括号协议，避免与"禁自行拼接 JSON"的工具拦截规则冲突。
3. **只收敛不扩权**：未知/缺失类型一律按「功能」处理（标准道），是最保守的一档。
4. **验收必填**：没有验收字段的任务单视为不合格，回退到旧逻辑并在返回值里给出原因。
"""

from typing import Any, Dict, Optional

CARD_OPEN = "【派发】"
CARD_CLOSE = "【/派发】"

TYPE_DIAG = "排查"      # 只读、产出是结论
TYPE_SMALL = "小改"     # 单文件、可逆
TYPE_FEATURE = "功能"   # 多文件
TYPE_MAJOR = "大改"     # 跨模块 / 不可逆 / 新方向

FAST_LANE = (TYPE_DIAG, TYPE_SMALL)
LANE_NAMES = {
    TYPE_DIAG: "快车道",
    TYPE_SMALL: "快车道",
    TYPE_FEATURE: "标准道",
    TYPE_MAJOR: "重装道",
}

# 快车道禁止派发的角色关键字（按人设名子串匹配）
FAST_LANE_BLOCKED_ROLES = ("审查", "文档")

_FIELD_ALIASES = {
    "类型": "type", "type": "type",
    "目标": "goal", "goal": "goal",
    "验收": "verify", "acceptance": "verify", "verify": "verify", "done_when": "verify",
    "范围": "scope", "scope": "scope",
    "产出": "output", "output": "output", "out": "output",
    "依赖": "depends", "depends": "depends",
    # 【2026-12-04】显式执行角色:派发不再只依赖正文里的行首 @角色，
    #   模型在任务单里写「派给:审查」即可被代码识别（@ 作为兜底）。
    "派给": "assignee", "交给": "assignee", "指派": "assignee",
    "执行": "assignee", "执行者": "assignee", "角色": "assignee",
    "负责人": "assignee", "assign": "assignee", "assignee": "assignee",
}


def normalize_type(raw: str) -> str:
    """把各种写法收敛到四个标准类型；未知一律按「功能」（标准道）处理。"""
    s = str(raw or "").strip()
    if not s:
        return TYPE_FEATURE
    if "大改" in s or "重构" in s:
        return TYPE_MAJOR
    if "排查" in s or "诊断" in s or "调研" in s:
        return TYPE_DIAG
    if "小改" in s or "小修" in s:
        return TYPE_SMALL
    if "功能" in s or "开发" in s:
        return TYPE_FEATURE
    return TYPE_FEATURE


def lane_of(type_name: str) -> str:
    return LANE_NAMES.get(normalize_type(type_name), "标准道")


def is_fast_lane(type_name: str) -> bool:
    return normalize_type(type_name) in FAST_LANE


def parse_cards(text: str) -> list:
    """解析回复里的**所有**【派发】块（同一轮可写多张任务单，一人一张）。

    返回 list[dict]，每项在 parse_card 结果基础上补 `_raw`（该块原文，含首尾标记），
    供多单派发时各派各的内容。解析不到的块直接跳过。
    """
    body = str(text or "")
    out = []
    if CARD_OPEN not in body:
        return out
    pos = 0
    while True:
        start = body.find(CARD_OPEN, pos)
        if start < 0:
            break
        end = body.find(CARD_CLOSE, start + len(CARD_OPEN))
        if end < 0:
            break
        block_text = body[start:end + len(CARD_CLOSE)]
        card = parse_card(block_text)
        if isinstance(card, dict):
            card["_raw"] = block_text.strip()
            out.append(card)
        pos = end + len(CARD_CLOSE)
    return out


def parse_card(text: str) -> Optional[Dict[str, Any]]:
    """从主控回复里解析【派发】块。

    返回 dict（含 type/lane/goal/verify/scope/output/depends 与 raw），
    解析不到、块为空、或缺少「验收」时返回 None（调用方回退旧逻辑）。
    """
    body = str(text or "")
    if CARD_OPEN not in body:
        return None
    start = body.find(CARD_OPEN)
    end = body.find(CARD_CLOSE, start + len(CARD_OPEN))
    if end < 0:
        return None
    block = body[start + len(CARD_OPEN):end]
    card: Dict[str, Any] = {"raw": block.strip()}
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # 同时支持全角/半角冒号
        idx_f = line.find("：")
        idx_h = line.find(":")
        if idx_f >= 0 and (idx_h < 0 or idx_f < idx_h):
            key, val = line[:idx_f], line[idx_f + 1:]
        elif idx_h >= 0:
            key, val = line[:idx_h], line[idx_h + 1:]
        else:
            continue
        field = _FIELD_ALIASES.get(key.strip().lower()) or _FIELD_ALIASES.get(key.strip())
        if not field:
            continue
        card[field] = val.strip()

    if not str(card.get("verify") or "").strip():
        # 没有验收 = 任务没想清楚，不进入结构化通道（回退旧逻辑，由主控按提示词自行细化）
        return None
    card["type"] = normalize_type(str(card.get("type") or ""))
    card["lane"] = lane_of(card["type"])
    card["fast_lane"] = is_fast_lane(card["type"])
    card["assignee"] = str(card.get("assignee") or "").strip()
    return card


def render_card(card: Dict[str, Any]) -> str:
    """把任务单重排成次级模型看的提示词（结构固定、字段齐全）。"""
    if not card:
        return ""
    t = normalize_type(str(card.get("type") or ""))
    lines = [
        "【任务单】",
        f"类型:{t}（{lane_of(t)}）",
        f"目标:{str(card.get('goal') or '').strip() or '（未填写）'}",
        f"验收:{str(card.get('verify') or '').strip()}",
        f"范围:{str(card.get('scope') or '').strip() or '（未限定）'}",
        f"产出:{str(card.get('output') or '').strip() or '（未指定）'}",
    ]
    depends = str(card.get("depends") or "").strip()
    if depends:
        lines.append(f"依赖:{depends}")
    lines.append("【/任务单】")
    return "\n".join(lines)


def role_blocked_in_fast_lane(persona_name: str) -> bool:
    """快车道下，目标角色是否属于禁止派发的审查/文档岗。"""
    name = str(persona_name or "")
    return any(k in name for k in FAST_LANE_BLOCKED_ROLES)
