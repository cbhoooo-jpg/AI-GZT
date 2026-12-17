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


def extract_usage(usage) -> dict:
    """从 OpenAI/DeepSeek usage 对象或字典中提取单次调用的最终用量。

    流式接口有的实现只在最后一个 chunk 给 usage，也有的会在多个 chunk
    重复给出累计 usage；调用方只能取当前流最后一次快照，不能累加。
    """
    def _get(key):
        v = getattr(usage, key, None)
        if v is None and isinstance(usage, dict):
            v = usage.get(key)
        return int(v or 0)

    prompt = _get("prompt_tokens")
    completion = _get("completion_tokens")
    hit = _get("prompt_cache_hit_tokens")
    miss = _get("prompt_cache_miss_tokens")
    if not hit:
        try:
            det = getattr(usage, "prompt_tokens_details", None)
            if det is None and isinstance(usage, dict):
                det = usage.get("prompt_tokens_details")
            if det is not None:
                hit = int((getattr(det, "cached_tokens", 0)
                           if not isinstance(det, dict)
                           else det.get("cached_tokens", 0)) or 0)
        except Exception:
            pass
    if not miss:
        miss = max(0, prompt - hit)
    return {"prompt": prompt, "completion": completion, "hit": hit, "miss": miss}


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
            # 旧版每轮汇总记录；它和 api_call 明细重复，展示时忽略。
            if r.get("source") == "api_turn":
                continue
            s = int(r.get("slot") or 0)
            d = by.setdefault(s, {"slot": s, "model": r.get("model") or "", "calls": 0,
                                  "prompt_tokens": 0, "completion_tokens": 0,
                                  "cache_hit_tokens": 0, "cache_miss_tokens": 0, "api_calls": 0})
            d["calls"] += 1
            d["prompt_tokens"] += int(r.get("prompt_tokens") or 0)
            d["completion_tokens"] += int(r.get("completion_tokens") or 0)
            d["cache_hit_tokens"] += int(r.get("cache_hit_tokens") or 0)
            d["cache_miss_tokens"] += int(r.get("cache_miss_tokens") or 0)
            if r.get("source") == "api_call":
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


def repair_legacy(path: str = "") -> dict:
    """修复旧版流式 usage 记录：每个 API 调用只保留最后一个累计快照。

    旧日志把每个流式 chunk 的累计 usage 当成一次调用，并额外写了一条
    api_turn 汇总，导致看板把一次调用放大成几十/几百次。此函数只处理
    历史日志；新日志每次调用本来就只有一条 api_call 记录。
    """
    p = path or _LOG_FILE
    rows = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    out = []
    cur = None
    cur_sig = None
    cur_comp = -1

    def flush():
        nonlocal cur
        if cur is not None:
            out.append(cur)
            cur = None

    for r in rows:
        src = r.get("source")
        if src == "api_turn":
            flush()
            cur_sig = None
            cur_comp = -1
            continue
        if src != "api_call":
            flush()
            cur_sig = None
            cur_comp = -1
            out.append(r)
            continue
        comp = int(r.get("completion_tokens") or 0)
        sig = (r.get("slot"), r.get("model"), r.get("session_id"),
               r.get("prompt_tokens"))
        if cur is not None and sig == cur_sig and comp >= cur_comp:
            # 同一流的后续累计快照，保留更完整的最后一条。
            cur = r
            cur_comp = comp
        else:
            flush()
            cur = r
            cur_sig = sig
            cur_comp = comp
    flush()

    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, p)
    return {"before": len(rows), "after": len(out)}
