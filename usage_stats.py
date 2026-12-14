# -*- coding: utf-8 -*-
"""模型用量统计（2026-12-05）

记录每次模型调用的真实 usage（若 API 返回）：
  prompt_tokens / completion_tokens / prompt_cache_hit_tokens / prompt_cache_miss_tokens

DeepSeek 兼容接口在 `stream_options.include_usage=true` 时，最后一个 chunk 会带 usage，
其中 prompt_cache_hit_tokens 即"缓存命中的输入 token 数"。

只记录、不改行为；写盘失败全部吞掉。
看板接口:GET /api/orch/usage
"""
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
_LOG_FILE = os.path.join(_LOG_DIR, "usage_stats.jsonl")
_LOCK = threading.Lock()


def record(slot, model: str = "", prompt_tokens: int = 0, completion_tokens: int = 0,
           cache_hit: int = 0, cache_miss: int = 0, source: str = "api",
           session_id: str = "", calls: int = 0) -> None:
    try:
        row = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "slot": int(slot or 0),
            "model": str(model or ""),
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "cache_hit_tokens": int(cache_hit or 0),
            "cache_miss_tokens": int(cache_miss or 0),
            "calls": int(calls or 0),
            "source": source,
            "session_id": str(session_id or ""),
        }
        with _LOCK:
            os.makedirs(_LOG_DIR, exist_ok=True)
            with open(_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        try:
            print(f"[UsageStats] 记录失败（不影响主流程）: {e}")
        except Exception:
            pass


def summary() -> dict:
    """按槽位聚合:调用次数/输入输出 token/缓存命中率。"""
    try:
        if not os.path.exists(_LOG_FILE):
            return {"slots": [], "totals": {}}
        rows = []
        with open(_LOG_FILE, encoding="utf-8") as f:
            for ln in f:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    continue
        by = {}
        for r in rows:
            s = int(r.get("slot") or 0)
            d = by.setdefault(s, {"slot": s, "model": r.get("model") or "", "calls": 0,
                                  "prompt_tokens": 0, "completion_tokens": 0,
                                  "cache_hit_tokens": 0, "cache_miss_tokens": 0, "api_calls": 0})
            d["calls"] += 1
            d["prompt_tokens"] += int(r.get("prompt_tokens") or 0)
            d["completion_tokens"] += int(r.get("completion_tokens") or 0)
            d["cache_hit_tokens"] += int(r.get("cache_hit_tokens") or 0)
            d["cache_miss_tokens"] += int(r.get("cache_miss_tokens") or 0)
            if r.get("source") == "api":
                d["api_calls"] += 1
        slots = []
        for d in by.values():
            total_in = d["cache_hit_tokens"] + d["cache_miss_tokens"]
            d["cache_hit_rate"] = round(d["cache_hit_tokens"] * 100.0 / total_in, 1) if total_in else None
            slots.append(d)
        slots.sort(key=lambda x: x["slot"])
        totals = {
            "calls": sum(d["calls"] for d in slots),
            "prompt_tokens": sum(d["prompt_tokens"] for d in slots),
            "completion_tokens": sum(d["completion_tokens"] for d in slots),
            "cache_hit_tokens": sum(d["cache_hit_tokens"] for d in slots),
            "cache_miss_tokens": sum(d["cache_miss_tokens"] for d in slots),
        }
        tin = totals["cache_hit_tokens"] + totals["cache_miss_tokens"]
        totals["cache_hit_rate"] = round(totals["cache_hit_tokens"] * 100.0 / tin, 1) if tin else None
        return {"slots": slots, "totals": totals}
    except Exception as e:
        try:
            print(f"[UsageStats] 聚合失败: {e}")
        except Exception:
            pass
        return {"slots": [], "totals": {}}
