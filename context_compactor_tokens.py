# -*- coding: utf-8 -*-
"""Token 压力压缩（前缀稳定版）：按窗口比例触发，保留尾部，单摘要。"""
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from context_compactor import (
    digest_message, load_digest, save_digest, messages_to_text, summarize,
)

# 每 token 约 1.8 字符（中英混合经验值）
CHARS_PER_TOKEN = 1.8
MIN_SUMMARY_CHARS = 3000
MAX_SUMMARY_CHARS = 20000
CHUNK_TOKENS = 40000
OUTPUT_RESERVE_TOKENS = 8192
SAFETY_TOKENS = 65536


IMAGE_TOKEN_ESTIMATE = 1200


def estimate_tokens(messages: List[Dict[str, Any]]) -> int:
    """按内容块估算：文本按字符，图片按固定视觉 token，不把 base64 当文本。"""
    text_chars = 0
    image_tokens = 0
    for m in messages or []:
        try:
            c = m.get("content")
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        text_chars += len(str(b))
                        continue
                    if str(b.get("type") or "") in ("image_url", "image", "input_image"):
                        image_tokens += IMAGE_TOKEN_ESTIMATE
                    elif str(b.get("type") or "") == "text":
                        text_chars += len(str(b.get("text") or ""))
                    else:
                        text_chars += len(str(b))
            elif isinstance(c, dict):
                if str(c.get("type") or "") in ("image_url", "image", "input_image"):
                    image_tokens += IMAGE_TOKEN_ESTIMATE
                else:
                    text_chars += len(str(c))
            else:
                text_chars += len(str(c or ""))
        except Exception:
            pass
        # Native reasoning is part of the model-visible context and must count
        # toward the compaction budget even when content is empty.
        try:
            text_chars += len(str(m.get("reasoning") or ""))
            text_chars += len(str(m.get("reasoning_content") or ""))
        except Exception:
            pass
    return int(text_chars / CHARS_PER_TOKEN) + image_tokens + 8 * len(messages or [])


def summary_budget(chars: int) -> int:
    return max(MIN_SUMMARY_CHARS, min(MAX_SUMMARY_CHARS, int(chars * 0.03)))


def split_for_retain(messages: List[Dict[str, Any]], window: int,
                     retain_ratio: float) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """从尾部按 token 预算保留，切点落在 user 消息边界（整轮保留）。"""
    want = int(window * float(retain_ratio or 0.2))
    msgs = list(messages or [])
    acc = 0
    idx = len(msgs)
    for i in range(len(msgs) - 1, -1, -1):
        acc += estimate_tokens([msgs[i]])
        idx = i
        if acc >= want:
            break
    # 切点对齐到最近的 user 消息（仅当消息带 role 时；次级历史只有 content）
    if any("role" in m for m in msgs):
        while idx > 0 and msgs[idx].get("role") != "user":
            idx -= 1
    if idx <= 0:
        return [], msgs
    return msgs[:idx], msgs[idx:]


def _split_text_by_tokens(text: str, chunk_tokens: int) -> List[str]:
    limit = int(chunk_tokens * CHARS_PER_TOKEN)
    return [text[i:i + limit] for i in range(0, len(text), limit)] or [""]


def summarize_chunked(slot: int, old_digest: str, chunk_text: str, max_chars: int) -> str:
    """超过单段上限时先分段摘要，再合并为一份。"""
    if estimate_tokens([{"content": chunk_text}]) <= CHUNK_TOKENS:
        return summarize(slot, old_digest, chunk_text, max_chars)
    parts = _split_text_by_tokens(chunk_text, CHUNK_TOKENS)
    seg_summaries = []
    for i, part in enumerate(parts, 1):
        seg = summarize(slot, "", part, max(1200, max_chars // max(1, len(parts))))
        seg_summaries.append(f"段{i}：{seg}")
    merged = "\n".join(seg_summaries)
    if old_digest:
        merged = f"【旧摘要】\n{old_digest}\n\n【分段摘要】\n{merged}"
    return summarize(slot, "", merged, max_chars)


def compact_sync(project: str, session: str, slot: int, window: int,
                 threshold_ratio: float, retain_ratio: float,
                 output_reserve: int = OUTPUT_RESERVE_TOKENS,
                 safety: int = SAFETY_TOKENS,
                 max_summary_chars: int = MAX_SUMMARY_CHARS,
                 event_prefix: str = "") -> Optional[List[Dict[str, Any]]]:
    """需要时同步压缩，返回压缩后的消息；未触发返回 None。"""
    import msg_ledger as _ml
    msgs = _ml.load(project, session)
    if not msgs:
        return None
    est = estimate_tokens(msgs)
    threshold = min(int(window * float(threshold_ratio or 0.8)),
                    int(window) - int(output_reserve) - int(safety))
    try:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "compaction_events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "event": f"{event_prefix}check", "project": project, "session": session,
                                "slot": slot, "est_tokens": est, "threshold": threshold,
                                "ratio": threshold_ratio, "retain": retain_ratio},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass
    if est <= threshold:
        return None
    chunk, rest = split_for_retain(msgs, window, retain_ratio)
    if not chunk:
        return None
    old = load_digest(project, session)
    text = messages_to_text(chunk, limit_chars=10 ** 9)
    budget = summary_budget(len(text))
    budget = max(1200, min(int(max_summary_chars or MAX_SUMMARY_CHARS), budget))
    dig = summarize_chunked(int(slot), old, text, budget)
    save_digest(project, session, dig, len(chunk))
    while rest and len(rest) > 1 and estimate_tokens(rest) > threshold:
        rest = rest[1:]
    _ml.save(project, session, rest, max_chars=10 ** 9)
    try:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "compaction_events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                 "event": f"{event_prefix}compacted",
                                 "project": project, "session": session, "slot": slot,
                                "before_tokens": est, "after_tokens": estimate_tokens(rest),
                                "compressed_messages": len(chunk), "kept_messages": len(rest),
                                "summary_chars": len(dig)}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    print(f"[Compactor] 同步压缩：{est} → {estimate_tokens(rest)} token，"
          f"压 {len(chunk)} 条留 {len(rest)} 条，摘要 {len(dig)} 字", flush=True)
    return rest
