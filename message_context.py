# -*- coding: utf-8 -*-
"""Shared message/reasoning transport model for the main and secondary agents.

Internal message shape:
  assistant: {role, content, reasoning?, tool_calls?}
  tool:      {role: "tool", tool_call_id, content}

The provider wire format is produced only by ``to_provider_messages``:
  deepseek_native -> reasoning becomes reasoning_content; native tool fields are preserved
  fallback_text   -> reasoning/native tool fields are omitted
"""
from typing import Any, Dict, List, Optional

REASONING_MODE_NATIVE = "deepseek_native"
REASONING_MODE_FALLBACK = "fallback_text"
REASONING_MODES = (REASONING_MODE_NATIVE, REASONING_MODE_FALLBACK)


def normalize_reasoning_mode(value: Any, default: str = REASONING_MODE_FALLBACK) -> str:
    mode = str(value or "").strip().lower()
    if mode in REASONING_MODES:
        return mode
    return default


def get_reasoning_mode(slot: int) -> str:
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
        return normalize_reasoning_mode(cfg.get("reasoning_mode"))
    except Exception:
        return REASONING_MODE_FALLBACK


def assistant_message(content: str = "", reasoning: Optional[str] = None,
                      tool_calls: Optional[List[Dict[str, Any]]] = None,
                      mode: str = REASONING_MODE_FALLBACK) -> Dict[str, Any]:
    """Build a canonical assistant message.

    Reasoning is kept as a separate internal field. It is only emitted to the
    provider in deepseek_native mode; fallback mode never sends old reasoning.
    """
    mode = normalize_reasoning_mode(mode)
    msg: Dict[str, Any] = {"role": "assistant", "content": str(content or "")}
    if mode == REASONING_MODE_NATIVE and reasoning:
        msg["reasoning"] = str(reasoning)
    if tool_calls:
        msg["tool_calls"] = list(tool_calls)
    return msg


def tool_message(content: str, tool_call_id: str, name: str = "") -> Dict[str, Any]:
    msg: Dict[str, Any] = {"role": "tool", "tool_call_id": str(tool_call_id), "content": str(content or "")}
    if name:
        msg["name"] = str(name)
    return msg


def to_provider_messages(messages: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    """Convert canonical messages to provider-facing OpenAI-compatible messages."""
    mode = normalize_reasoning_mode(mode)
    out: List[Dict[str, Any]] = []
    for raw in messages or []:
        if not isinstance(raw, dict):
            continue
        m = dict(raw)
        if mode == REASONING_MODE_NATIVE:
            if "reasoning" in m:
                if m.get("reasoning"):
                    m["reasoning_content"] = m.pop("reasoning")
                else:
                    m.pop("reasoning", None)
            # Some callers may have written reasoning_content directly.
        else:
            m.pop("reasoning", None)
            m.pop("reasoning_content", None)
            # Fallback stays on the existing text tool protocol.
            m.pop("tool_calls", None)
            if m.get("role") == "tool":
                # Caller should not normally have canonical tool messages in
                # fallback mode; degrade to a visible user message if it does.
                tc = str(m.get("tool_call_id") or "")
                body = str(m.get("content") or "")
                m = {"role": "user", "content": (f"[tool_result:{tc}]\n{body}" if tc else body)}
        # Internal metadata must never leak to providers.
        m.pop("reasoning_truncated", None)
        out.append(m)
    return out


def canonical_tool_calls(raw_calls: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize provider tool_calls to the canonical internal representation."""
    out: List[Dict[str, Any]] = []
    for c in raw_calls or []:
        if not isinstance(c, dict):
            continue
        fn = c.get("function") if isinstance(c.get("function"), dict) else {}
        out.append({
            "id": str(c.get("id") or ""),
            "type": "function",
            "function": {
                "name": str(fn.get("name") or c.get("name") or ""),
                "arguments": str(fn.get("arguments") if fn.get("arguments") is not None else c.get("arguments") or ""),
            },
        })
    return out
