# -*- coding: utf-8 -*-
"""前缀缓存诊断（2026-12-05）

目的:回答"为什么工作台缓存命中率只有 30%"——是前缀不稳定，还是接口/模型层问题。

做法:每次调用模型前，记录三件事的哈希与长度:
  · sys_hash   : 所有 system 消息拼接
  · prefix_hash: 「除最后一条 user 之外」的全部消息（近似厂商前缀缓存的范围）
  · 以及消息条数/字符数

只记录、不改行为；写盘失败全部吞掉。默认开启，可用环境变量 GZT_CACHE_DIAG=0 关闭。
报告:python tests/cache_diag_report.py
"""
import hashlib
import json
import os
import sys
import threading
import time

if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LOG_DIR = os.path.join(_BASE_DIR, "logs")
_LOG_FILE = os.path.join(_LOG_DIR, "cache_prefix_diag.jsonl")
_LOCK = threading.Lock()

_ENABLED = str(os.environ.get("GZT_CACHE_DIAG", "1")).strip() not in ("0", "false", "False", "off")


def enabled() -> bool:
    return _ENABLED


def _h(text: str) -> str:
    try:
        return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()[:16]
    except Exception:
        return ""


def _msg_text(m) -> str:
    try:
        c = m.get("content")
        if isinstance(c, str):
            return c
        return json.dumps(c, ensure_ascii=False)[:20000]
    except Exception:
        return ""


def record(slot, session_id: str, messages, tag: str = "") -> None:
    """记录一次请求的前缀指纹。任何异常都不允许影响主流程。"""
    if not _ENABLED or not messages:
        return
    try:
        sys_text = "\n".join(_msg_text(m) for m in messages
                             if isinstance(m, dict) and m.get("role") == "system")
        # 前缀 = 除最后一条之外的全部消息（厂商通常缓存"已生成的对话前缀"）
        prefix = list(messages)[:-1] if len(messages) > 1 else []
        prefix_text = "\n".join(f"{m.get('role')}:{_msg_text(m)}"
                                for m in prefix if isinstance(m, dict))
        # 逐条消息指纹:用于算"与上次调用的最长公共前缀"（真正的缓存命中口径）
        msg_hashes = [_h(f"{m.get('role')}:{_msg_text(m)}") for m in messages if isinstance(m, dict)]
        msg_lens = [len(_msg_text(m)) for m in messages if isinstance(m, dict)]
        row = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "msg_hashes": msg_hashes,
            "msg_lens": msg_lens,
            # 最前面两条消息的独立指纹：区分“系统头变化”和“后面的历史变化”。
            "head_hash": msg_hashes[0] if msg_hashes else "",
            "second_hash": msg_hashes[1] if len(msg_hashes) > 1 else "",
            "slot": slot,
            "session_id": str(session_id or ""),
            "tag": tag,
            "sys_hash": _h(sys_text),
            "sys_len": len(sys_text),
            "prefix_hash": _h(prefix_text),
            "prefix_len": len(prefix_text),
            "msgs": len(messages),
        }
        with _LOCK:
            os.makedirs(_LOG_DIR, exist_ok=True)
            with open(_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        try:
            print(f"[CacheDiag] 记录失败（不影响主流程）: {e}")
        except Exception:
            pass

def estimate_by_slot() -> dict:
    """按槽位用「最长公共前缀」估算缓存命中率（API 不返回缓存字段时兜底）。

    返回 {slot: {"calls": n, "hit_rate": 0-100, "avg_prefix_chars": n}}
    """
    try:
        if not os.path.exists(_LOG_FILE):
            return {}
        rows = []
        with open(_LOG_FILE, encoding="utf-8") as f:
            for ln in f:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    continue
        rows = [r for r in rows if r.get("msg_hashes")]
        groups = {}
        for r in rows:
            groups.setdefault(int(r.get("slot") or 0), []).append(r)
        out = {}
        for slot, rs in groups.items():
            hits = []
            for i in range(1, len(rs)):
                a = rs[i - 1].get("msg_hashes") or []
                b = rs[i].get("msg_hashes") or []
                n = 0
                for x, y in zip(a, b):
                    if x != y:
                        break
                    n += 1
                common = sum((rs[i].get("msg_lens") or [])[:n])
                total = sum(rs[i].get("msg_lens") or []) or 1
                hits.append(common / total)
            out[slot] = {
                "calls": len(rs),
                "hit_rate": round(sum(hits) * 100.0 / len(hits), 1) if hits else None,
                "avg_prefix_chars": sum(r.get("prefix_len", 0) for r in rs) // max(1, len(rs)),
            }
        return out
    except Exception:
        return {}
