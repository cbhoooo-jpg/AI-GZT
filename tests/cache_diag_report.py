# -*- coding: utf-8 -*-
"""前缀缓存诊断报告（修正版 2026-12-05）

关键口径修正:
  缓存命中的不是"整段前缀哈希相同"，而是"与**上一次调用**相同的开头部分"。
  历史只会追加，所以整段哈希每轮都会变——真正要看的是**最长公共前缀（LCP）占比**。

指标:
  · 命中估算 = 与上次调用相同的字符数 / 本次总字符数（近似 cached_tokens / prompt_tokens）
  · system 版本数 = system 内容变化次数（变一次就会打断缓存）
  · 逐次明细给出"公共前缀条数/总条数"

用法:
  python tests/cache_diag_report.py [--file path] [--tail N]
"""
import argparse
import json
import os
from collections import defaultdict


def default_file():
    local = os.environ.get("LOCALAPPDATA") or ""
    cand = os.path.join(local, "Programs", "AI_GZT", "logs", "cache_prefix_diag.jsonl") if local else ""
    if cand and os.path.exists(cand):
        return cand
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "cache_prefix_diag.jsonl")


def lcp_len(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=default_file())
    ap.add_argument("--tail", type=int, default=15)
    args = ap.parse_args()
    if not os.path.exists(args.file):
        print(f"诊断文件不存在: {args.file}\n（先让工作台跑几轮对话/任务，再来看）")
        return 1
    rows = []
    with open(args.file, encoding="utf-8") as f:
        for ln in f:
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    rows = [r for r in rows if r.get("msg_hashes")]
    if not rows:
        print("没有可用的逐消息指纹（可能还是旧格式，跑几轮新任务后再看）")
        return 1

    groups = defaultdict(list)
    for r in rows:
        groups[(r.get("slot"), r.get("session_id"))].append(r)

    print(f"== 前缀缓存诊断（{len(rows)} 次调用，{len(groups)} 组）==\n")
    for (slot, sid), rs in groups.items():
        hits = []
        for i in range(1, len(rs)):
            prev, cur = rs[i - 1], rs[i]
            n = lcp_len(prev.get("msg_hashes") or [], cur.get("msg_hashes") or [])
            common_chars = sum((cur.get("msg_lens") or [])[:n])
            total_chars = sum(cur.get("msg_lens") or []) or 1
            hits.append(common_chars / total_chars)
        sys_versions = len({r.get("sys_hash") for r in rs})
        avg = (sum(hits) / len(hits) * 100) if hits else 0
        print(f"槽位 {slot} / 会话 {sid}: {len(rs)} 次调用")
        print(f"  估算缓存命中率: {avg:.0f}%   （基于与上一次调用的公共前缀占比）")
        print(f"  不同 system 版本: {sys_versions} 个" + ("（稳定 ✅）" if sys_versions == 1 else "（不稳定 ⚠️）"))
        if hits:
            print(f"  命中率分布: 最低 {min(hits)*100:.0f}% / 最高 {max(hits)*100:.0f}%")
        print()

    print(f"== 最近 {min(args.tail, len(rows))} 次调用 ==")
    prev = {}
    for r in rows[-args.tail:]:
        key = (r.get("slot"), r.get("session_id"))
        p = prev.get(key)
        if p is None:
            note = "首次"
            ratio = 0.0
        else:
            n = lcp_len(p.get("msg_hashes") or [], r.get("msg_hashes") or [])
            common = sum((r.get("msg_lens") or [])[:n])
            total = sum(r.get("msg_lens") or []) or 1
            ratio = common / total
            note = f"公共前缀 {n}/{len(r.get('msg_hashes') or [])} 条"
            if p.get("sys_hash") != r.get("sys_hash"):
                note += " | system 变了 ❌"
        prev[key] = r
        print(f"  {r.get('ts')} slot={r.get('slot')} 预算命中 {ratio*100:.0f}%  {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
