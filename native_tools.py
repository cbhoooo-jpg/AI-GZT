# -*- coding: utf-8 -*-
"""Build OpenAI-compatible tool schemas from the AI_GZT tool registry."""
import re
from typing import Any, Dict, List, Tuple


def _parse_sig(sig: str) -> List[Tuple[str, bool]]:
    """解析工具签名，返回 [(参数名, 是否必填)]。

    约定（与 tool_registry.TOOLS 的 sig 一致）:带 `?` 后缀的是可选参数，不带 `?` 的是必填参数。
    例: "file_name, start_line?, end_line?" -> [("file_name", True), ("start_line", False), ("end_line", False)]
    """
    params: List[Tuple[str, bool]] = []
    for part in str(sig or "").split(","):
        raw = part.strip()
        if not raw:
            continue
        optional = raw.endswith("?")
        name = raw.rstrip("?").strip()
        if name:
            params.append((name, not optional))
    return params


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
        # 必填/可选来自签名里的 `?` 标记:不带 `?` 进 required，带 `?` 只进 properties。
        for pname, is_required in _parse_sig(sig):
            props[pname] = {"type": "string"}
            if is_required:
                required.append(pname)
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
