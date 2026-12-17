# -*- coding: utf-8 -*-
"""用量统计单测：流式累计 usage 去重、旧日志修复、汇总口径。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import usage_stats as US

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    # extract_usage 兼容 dict / 对象字段，并把缺失 cache_miss 补为 prompt-hit
    u = US.extract_usage({"prompt_tokens": 100, "completion_tokens": 20,
                          "prompt_cache_hit_tokens": 60})
    check("usage 字段提取", u == {"prompt": 100, "completion": 20, "hit": 60, "miss": 40}, u)

    tmp = tempfile.mkdtemp(prefix="gzt_usage_")
    US._LOG_DIR = tmp
    US._LOG_FILE = os.path.join(tmp, "usage_stats.jsonl")
    rows = [
        # 同一次流式调用：每个 chunk 累计 completion 递增
        {"ts": "2026-12-17 09:28:02", "slot": 1, "model": "m", "prompt_tokens": 100,
         "completion_tokens": 1, "cache_hit_tokens": 0, "cache_miss_tokens": 100,
         "calls": 1, "source": "api_call", "session_id": "s"},
        {"ts": "2026-12-17 09:28:03", "slot": 1, "model": "m", "prompt_tokens": 100,
         "completion_tokens": 10, "cache_hit_tokens": 80, "cache_miss_tokens": 20,
         "calls": 1, "source": "api_call", "session_id": "s"},
        {"ts": "2026-12-17 09:28:03", "slot": 1, "model": "m", "prompt_tokens": 100,
         "completion_tokens": 20, "cache_hit_tokens": 80, "cache_miss_tokens": 20,
         "calls": 1, "source": "api_call", "session_id": "s"},
        # 旧版轮末重复汇总
        {"ts": "2026-12-17 09:28:04", "slot": 1, "model": "m", "prompt_tokens": 300,
         "completion_tokens": 31, "cache_hit_tokens": 80, "cache_miss_tokens": 220,
         "calls": 3, "source": "api_turn", "session_id": "s"},
        # 次级估算记录
        {"ts": "2026-12-17 09:28:05", "slot": 5, "model": "", "prompt_tokens": 10,
         "completion_tokens": 2, "cache_hit_tokens": 0, "cache_miss_tokens": 0,
         "calls": 0, "source": "est", "session_id": ""},
    ]
    with open(US._LOG_FILE, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 汇总忽略 api_turn，不会被轮末汇总重复计算
    s = US.summary()
    slot1 = [x for x in s["slots"] if x["slot"] == 1][0]
    check("汇总忽略 api_turn", slot1["calls"] == 3 and slot1["prompt_tokens"] == 300,
          slot1)
    check("汇总 api_calls 只统计 api_call", slot1["api_calls"] == 3, slot1)

    # 修复旧日志后，同一流只保留最后一条，api_turn 删除，est 保留
    res = US.repair_legacy()
    check("修复行数", res["before"] == 5 and res["after"] == 2, res)
    with open(US._LOG_FILE, encoding="utf-8") as f:
        fixed = [json.loads(ln) for ln in f if ln.strip()]
    check("修复后保留流最后快照", fixed[0]["completion_tokens"] == 20 and
          fixed[0]["cache_hit_tokens"] == 80, fixed[0])
    check("修复后保留 estimate", fixed[1]["source"] == "est" and fixed[1]["slot"] == 5,
          fixed[1])

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
