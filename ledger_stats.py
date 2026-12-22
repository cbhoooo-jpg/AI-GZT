# -*- coding: utf-8 -*-
"""Read-only per-model ledger occupancy for the statistics dashboard."""
import os
import time
from typing import Any, Dict, List


def _threshold(window: int, ratio: float) -> int:
    try:
        import context_compactor_tokens as _cct
        return min(int(window * float(ratio or 0)),
                   int(window) - int(_cct.OUTPUT_RESERVE_TOKENS) - int(_cct.SAFETY_TOKENS))
    except Exception:
        return int(window * float(ratio or 0))


def build_ledger_sizes(project_name: str) -> Dict[str, Any]:
    """Return the current project's main + secondary ledgers for slots 1..9.

    This is deliberately read-only. Token estimates use the same function as
    the compaction gate, so reasoning/tool messages are included.
    """
    import context_compactor as _cc
    import context_compactor_tokens as _cct
    import msg_ledger as _ml
    import model_registry as _mr
    proj = str(project_name or "default")
    rows: List[Dict[str, Any]] = []
    for slot in range(1, 10):
        try:
            cfg = _mr.get_slot_config(slot) or {}
        except Exception:
            cfg = {}
        session = "default" if slot == 1 else f"sec_slot{slot}"
        try:
            msgs = _ml.load(proj, session)
        except Exception:
            msgs = []
        tokens = int(_cct.estimate_tokens(msgs)) if msgs else 0
        try:
            window = int(cfg.get("context_window_tokens") or 1000000)
        except Exception:
            window = 1000000
        default_ratio = 0.7 if slot == 1 else 0.5
        try:
            ratio = float(cfg.get("compact_threshold_ratio") or default_ratio)
        except Exception:
            ratio = default_ratio
        threshold = _threshold(window, ratio)
        try:
            digest = _cc.load_digest(proj, session) or ""
        except Exception:
            digest = ""
        try:
            ledger_path = _ml.ledger_path(proj, session)
            updated = time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.localtime(os.path.getmtime(ledger_path))) \
                if os.path.exists(ledger_path) else ""
        except Exception:
            updated = ""
        rows.append({
            "slot": slot,
            "session": session,
            "kind": "main" if slot == 1 else "secondary",
            "role_name": str(cfg.get("persona_name") or ("主控" if slot == 1 else f"slot{slot}")),
            "model_name": str(cfg.get("model_name") or ""),
            "reasoning_mode": str(cfg.get("reasoning_mode") or "fallback_text"),
            "messages": len(msgs),
            "tokens": tokens,
            "context_window_tokens": window,
            "threshold_tokens": threshold,
            "threshold_ratio": ratio,
            "window_usage_percent": round(tokens * 100.0 / window, 1) if window else None,
            "threshold_usage_percent": round(tokens * 100.0 / threshold, 1) if threshold > 0 else None,
            "reasoning_messages": sum(1 for m in msgs if m.get("reasoning") or m.get("reasoning_content")),
            "reasoning_chars": sum(len(str(m.get("reasoning") or m.get("reasoning_content") or "")) for m in msgs),
            "tool_messages": sum(1 for m in msgs if m.get("role") == "tool"),
            "digest_chars": len(str(digest)),
            "updated_at": updated,
        })
    return {"project_name": proj, "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "slots": rows}
