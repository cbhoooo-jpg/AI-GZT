# -*- coding: utf-8 -*-
"""验收质量报表:统计「机器可判断言」占比，用于验收质量专项前后对比。

用法:
  python tests/verify_quality_report.py            # 最近 20 个任务
  python tests/verify_quality_report.py --n 50
  python tests/verify_quality_report.py --since "2026-12-04 19:00"
"""
import argparse
import datetime
import json
import os
import sys

MACHINE_TYPES = {"file", "contains", "not_contains", "count", "lines", "same", "no_files", "cmd"}


def default_home():
    local = os.environ.get("LOCALAPPDATA") or ""
    cand = os.path.join(local, "Programs", "AI_GZT") if local else ""
    return cand if os.path.isdir(cand) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--since", default="")
    ap.add_argument("--home", default=default_home())
    args = ap.parse_args()

    base = os.path.join(args.home, "sessions", "tasks")
    if not os.path.isdir(base):
        print(f"找不到任务目录: {base}")
        return 1

    since = None
    if args.since:
        since = datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M").timestamp()

    rows = []
    for d in sorted(os.listdir(base), key=lambda x: int(x.split("-")[1]) if x.startswith("T-") and x.split("-")[1].isdigit() else 0):
        p = os.path.join(base, d, "meta.json")
        if not os.path.exists(p):
            continue
        try:
            m = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if since and float(m.get("created_at") or 0) < since:
            continue
        items = m.get("verify_items") or []
        if not items:
            continue
        mach = sum(1 for it in items if str(it.get("type")) in MACHINE_TYPES)
        rows.append({
            "id": d,
            "total": len(items),
            "machine": mach,
            "manual": len(items) - mach,
            "passed": m.get("verify_passed", sum(1 for it in items if it.get("ok") is True)),
            "failed": m.get("verify_failed", sum(1 for it in items if it.get("ok") is False)),
            "state": m.get("state_name", ""),
        })

    rows = rows[-args.n:]
    total = sum(r["total"] for r in rows)
    mach = sum(r["machine"] for r in rows)
    passed = sum(r["passed"] for r in rows)
    failed = sum(r["failed"] for r in rows)
    print(f"\n== 验收质量报表（{len(rows)} 个任务，目录 {args.home}）==")
    for r in rows:
        print(f"  {r['id']:>7} 断言 {r['total']:>2} 机器 {r['machine']:>2} 人工 {r['manual']:>2} "
              f"过 {r['passed']:>2} 败 {r['failed']:>2} {r['state']}")
    if total:
        print(f"\n合计: 断言 {total} | 机器可判 {mach} ({mach*100//total}%) | 人工 {total-mach} ({(total-mach)*100//total}%)")
        print(f"      通过 {passed} | 失败 {failed} | 未判 {total-passed-failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
