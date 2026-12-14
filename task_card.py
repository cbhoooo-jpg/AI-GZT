# -*- coding: utf-8 -*-
"""任务单协议（B1）：从主控回复中解析【派发】块，并把任务类型映射为流程通道。

设计原则（与《多模型协调效率优化方案》一致）：
1. **零回归**：解析不到【派发】块 → 返回 None，调用方完全走旧逻辑（整段原文派发）。
2. **不引入 JSON**：沿用中文方括号协议，避免与"禁自行拼接 JSON"的工具拦截规则冲突。
3. **只收敛不扩权**：未知/缺失类型一律按「功能」处理（标准道），是最保守的一档。
4. **验收必填**：没有验收字段的任务单视为不合格，回退到旧逻辑并在返回值里给出原因。
"""

import os
import re
from typing import Any, Dict, Optional

# 旧链路（只写 @角色、没写任务单）自动补最小验收用:
# 只有"写意图 + 具体路径"同时出现才生成断言，避免把只读任务误判成"文件不存在"。
_WRITE_INTENT_RE = re.compile(r"(写入|写到|生成|创建|新建|归档|保存到|落到|输出到)")
_PATH_TOKEN_RE = re.compile(r"[A-Za-z]:[\\/][^\s，。；、`'\")\]}>;；|]+")


def _classify_path(path: str) -> str:
    """粗分文件/目录:有短扩展名 → 文件；以斜杠结尾或无扩展名 → 目录。"""
    p = str(path or "").rstrip("\\/")
    name = os.path.basename(p)
    if "." in name:
        ext = name.rsplit(".", 1)[1]
        if 1 <= len(ext) <= 6 and ext.isalnum():
            return "file"
    return "dir"


def auto_card_from_text(text: str, max_paths: int = 2) -> Optional[Dict[str, Any]]:
    """旧链路兜底:从派发文本里提炼"最小任务单"（只用于验收，不改变流程通道）。

    规则:路径前 40 字内出现写意图词才采纳（最多 max_paths 条）；
    提炼不到路径时返回 None（调用方保持原样并留痕）。
    """
    body = str(text or "")
    if not body:
        return None
    picked = []
    for m in _PATH_TOKEN_RE.finditer(body):
        path = m.group(0).rstrip("，。；、").split("::")[0].strip()
        if path in picked:
            continue
        prefix = body[max(0, m.start() - 40):m.start()]
        if not _WRITE_INTENT_RE.search(prefix):
            continue
        kind = _classify_path(path)
        picked.append((kind, path))
        if len(picked) >= max_paths:
            break
    if not picked:
        return None
    verify = ";".join((f"目录|{p}" if k == "dir" else f"文件|{p}") for k, p in picked)
    return {
        "type": "小改",
        "lane": "标准道",
        "verify": verify,
        "goal": "（旧链路派发，未写任务单）按原指令执行",
        "auto": True,
        "raw": "（自动补的最小验收：仅校验产出路径存在）",
    }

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
    "验收": "verify", "验收标准": "verify", "完成条件": "verify",
    "acceptance": "verify", "verify": "verify", "done_when": "verify",
    "范围": "scope", "边界": "scope", "限制": "scope", "scope": "scope",
    "产出": "output", "output": "output", "out": "output",
    "依赖": "depends", "depends": "depends",
    # 【2026-12-04】显式执行角色:派发不再只依赖正文里的行首 @角色，
    #   模型在任务单里写「派给:审查」即可被代码识别（@ 作为兜底）。
    "派给": "assignee", "交给": "assignee", "指派": "assignee",
    "执行": "assignee", "执行者": "assignee", "角色": "assignee",
    "负责人": "assignee", "assign": "assignee", "assignee": "assignee",
    # 【2026-12-05】跨项目派发:任务单可显式声明目标项目（默认用当前工作台项目）。
    #   根因:主控让文档去处理「文件生成」项目的沉淀箱，meta.project_name 却被记成当前项目
    #   「动画视频引擎」→ 度量分组、沉淀分流都会错位。
    "项目": "project", "项目名": "project", "目标项目": "project", "project": "project",
    # 【2026-12-12】复用未完成任务：派发卡写「任务:T-057」即追加到同一张卡
    "任务": "task_ref", "任务号": "task_ref", "复用": "task_ref", "task": "task_ref", "task_id": "task_ref",
    # 【2026-12-06】卡片链:同一功能拆多张卡时，用「链:名称 链序:1/3」串联，
    #   代码据此提醒主控补派缺号卡（防"后端做完、前端卡忘了派"）。
    "链": "chain", "卡片链": "chain", "chain": "chain",
    # 【2026-12-06】纯后端功能声明:定时任务/爬虫/CLI/数据管道等无页面入口，显式写明理由
    "纯后端": "backend_only", "仅后端": "backend_only", "免前端": "backend_only",
    "backend_only": "backend_only",
    "链序": "chain_seq", "卡序": "chain_seq", "chain_seq": "chain_seq",
    # 【2026-12-14】补齐提示词里实际会写的字段，避免未知字段让续行挂错
    "参考": "ref", "参考文件": "ref", "ref": "ref",
    "本次增量": "delta", "增量": "delta", "delta": "delta",
    "说明": "note", "备注": "note", "note": "note",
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
    last_field = ""
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # 续行：以 - / * 开头的条目，追加到上一个字段（支持「完成条件:」下一行写多条断言）
        if line[:1] in ("-", "*") and last_field:
            item = line[1:].strip()
            if item:
                prev = str(card.get(last_field) or "").strip()
                card[last_field] = (prev + "；" if prev else "") + item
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
            # 未知字段：清空"上一字段"，防止后续 - 列表被误挂到任务号/验收上
            last_field = ""
            continue
        last_field = field
        val = val.strip()
        if val[:2] in ("- ", "* "):
            val = val[2:].strip()
        elif val[:1] in ("-", "*") and len(val) > 1:
            val = val[1:].strip()
        card[field] = val

    # task_ref 只保留任务号（T-123），后面的增量文字一律丢弃
    if card.get("task_ref"):
        import re as _re_tr
        _m_tr = _re_tr.search(r"T-\d+", str(card.get("task_ref")))
        card["task_ref"] = _m_tr.group(0) if _m_tr else ""

    if not str(card.get("verify") or "").strip():
        # 没有验收 = 任务没想清楚，不进入结构化通道（回退旧逻辑，由主控按提示词自行细化）
        return None
    card["type"] = normalize_type(str(card.get("type") or ""))
    card["lane"] = lane_of(card["type"])
    card["fast_lane"] = is_fast_lane(card["type"])
    card["assignee"] = str(card.get("assignee") or "").strip().lstrip("@＠").strip()
    # 链序格式 "1/3" 或 "1"
    _seq_raw = str(card.get("chain_seq") or "").strip()
    _chain_total = 0
    _chain_seq = 0
    if _seq_raw:
        if "/" in _seq_raw:
            a, b = _seq_raw.split("/", 1)
            try:
                _chain_seq, _chain_total = int(a.strip()), int(b.strip())
            except (TypeError, ValueError):
                _chain_seq = _chain_total = 0
        else:
            try:
                _chain_seq = int(_seq_raw)
            except (TypeError, ValueError):
                _chain_seq = 0
    card["chain_seq"] = _chain_seq
    card["chain_total"] = _chain_total or (_chain_seq if _chain_seq else 0)
    # 【2026-12-05】项目字段只取项目名本身:模型常写成「文件生成（项目外路径…）」
    _proj = str(card.get("project") or "").strip()
    if _proj:
        _proj = re.split(r"[（(\s，,、;；:：/]+", _proj)[0].strip()
        if _proj:
            card["project"] = _proj
        else:
            card.pop("project", None)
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
    _proj = str(card.get("project") or "").strip()
    if _proj:
        lines.insert(2, f"项目:{_proj}")
    depends = str(card.get("depends") or "").strip()
    if depends:
        lines.append(f"依赖:{depends}")
    lines.append("【/任务单】")
    return "\n".join(lines)


def role_blocked_in_fast_lane(persona_name: str) -> bool:
    """快车道下，目标角色是否属于禁止派发的审查/文档岗。"""
    name = str(persona_name or "")
    return any(k in name for k in FAST_LANE_BLOCKED_ROLES)
