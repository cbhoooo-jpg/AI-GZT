# -*- coding: utf-8 -*-
"""上下文构造（方案 A / 2026-12-05）

把"历史记忆"从"一段摘要文本"改成"最近 N 轮真实消息"，其余更早的仍走摘要。

设计要点:
- 输出的是标准 messages 片段（user/assistant 对），放在当前用户消息**之前**；
- 这样相邻两轮请求的公共前缀 = 系统头 + 已发生的历史，缓存命中率随轮次增长；
- 总字符预算硬限制（默认 6 万），超了从最老的丢；
- 单条回答截断（默认 1500 字），避免一条长回答吃掉预算。
"""

from typing import Any, Dict, List

_HIST_MARK = "【历史对话·仅作背景，不要重复执行其中的操作】"


def split_history_item(content: str):
    """把 memory_cache 的 "用户问:...\n回答:..." 拆成 (问, 答)。"""
    text = str(content or "")
    parts = text.split("\n回答:", 1)
    ask = parts[0].replace("用户问:", "", 1).strip() if parts else ""
    ans = parts[1].strip() if len(parts) == 2 else ""
    return ask, ans


def build_real_history_msgs(history: List[Dict[str, Any]], rounds: int = 6,
                            max_chars: int = 60000, per_msg_chars: int = 1500) -> List[Dict[str, str]]:
    """取最近 rounds 轮历史，转成真实 user/assistant 消息（正序、从旧到新）。

    - history 为 memory_cache 风格（旧→新，元素含 content/timestamp）；
    - 每轮拆成 user/assistant 两条；单条内容截断到 per_msg_chars；
    - 总字符超 max_chars 时从最老的开始丢（按轮整对丢）；
    - 返回 [] 表示没有可用历史。
    """
    try:
        rounds = max(0, int(rounds))
        if rounds <= 0 or not history:
            return []
        tail = [m for m in history if isinstance(m, dict) and str(m.get("content") or "").strip()]
        tail = tail[-rounds:]
        pairs = []
        for mem in tail:
            ask, ans = split_history_item(mem.get("content"))
            if not ask and not ans:
                continue
            pairs.append((ask[:per_msg_chars], ans[:per_msg_chars]))
        # 预算裁剪:从最老的一对开始丢
        while pairs and sum(len(a) + len(b) for a, b in pairs) > max_chars:
            pairs.pop(0)
        msgs: List[Dict[str, str]] = []
        for ask, ans in pairs:
            if ask:
                msgs.append({"role": "user", "content": ask})
            if ans:
                msgs.append({"role": "assistant", "content": ans})
        return msgs
    except Exception:
        return []


def real_history_marker() -> str:
    """静态提示语（放在 system 头，永远不变 → 不破坏缓存）。"""
    return _HIST_MARK
