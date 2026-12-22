# -*- coding: utf-8 -*-
"""Build OpenAI-compatible tool schemas from the AI_GZT tool registry."""
import re
from typing import Any, Dict, List


def _parse_sig(sig: str) -> List[str]:
    names: List[str] = []
    for part in str(sig or "").split(","):
        name = part.strip()
        if not name:
            continue
        name = name.rstrip("?").strip()
        if name:
            names.append(name)
    return names


def build_native_tools(slot: int = 1) -> List[Dict[str, Any]]:
    import tool_registry
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
    except Exception:
        cfg = {}
    enabled = cfg.get("enabled_tools")
    allowed = set(str(x) for x in enabled) if isinstance(enabled, list) and enabled else None
    tools: List[Dict[str, Any]] = []
    for name, meta in (getattr(tool_registry, "TOOLS", {}) or {}).items():
        if allowed is not None and str(name) not in allowed:
            continue
        sig = str((meta or {}).get("sig") or "")
        props: Dict[str, Any] = {}
        required: List[str] = []
        # Keep every parameter as a string: the existing tool executor accepts
        # the same textual values used by the platform text protocol.
        for pname in _parse_sig(sig):
            props[pname] = {"type": "string"}
        # Required is deliberately left empty. Existing tools validate required
        # arguments and return an actionable error, which is safer than forcing
        # the model to guess schema-level defaults for complex tools.
        tools.append({
            "type": "function",
            "function": {
                "name": str(name),
                "description": str((meta or {}).get("desc") or name),
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                },
            },
        })
    return tools
