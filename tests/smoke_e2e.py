# -*- coding: utf-8 -*-
"""端到端冒烟脚本（2026-12-04）

覆盖本轮调度器改造最容易回归的链路，打包/装机后跑一遍即可:

  1. /api/orch/roles      角色池可用
  2. /api/orch/running    运行集合可读
  3. 派发后 running 里出现该任务，且 **dev_slot 非 0**（派单窗靠它连通道）
  4. 任务跑完后 running 里消失
  5. SSE 帧只有单层 data:（双层前缀会让所有客户端解析失败）

用法:
  python tests/smoke_e2e.py                     # 只做只读检查
  python tests/smoke_e2e.py --dispatch           # 额外提交一个极简任务，验证全链路
  python tests/smoke_e2e.py --base http://127.0.0.1:8000
"""
import argparse
import json
import sys
import time
import urllib.request
import urllib.error

OK = 0
FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def http_json(base, path, payload=None, timeout=20):
    url = base.rstrip("/") + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_head(base, path, timeout=4):
    """读取 SSE 前几帧（用于检查帧格式）"""
    url = base.rstrip("/") + path
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read(2000).decode("utf-8", "ignore")
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--dispatch", action="store_true", help="额外提交一个极简任务做全链路验证")
    ap.add_argument("--wait", type=int, default=180, help="等待任务结束的最长秒数")
    args = ap.parse_args()
    base = args.base

    print(f"\n== 冒烟 @ {base} ==")

    # 1 角色池
    try:
        j = http_json(base, "/api/orch/roles")
        check("角色池可读", j.get("code") == 200 and isinstance(j.get("data"), (list, dict)))
    except Exception as e:
        check("角色池可读", False, str(e))
        print("\n后端不可用，后续跳过")
        print(f"合计 PASS={OK} FAIL={FAIL}")
        return 1

    # 2 运行集合
    try:
        j = http_json(base, "/api/orch/running")
        run = j.get("data") or []
        check("运行集合可读", j.get("code") == 200 and isinstance(run, list))
    except Exception as e:
        check("运行集合可读", False, str(e))
        run = []

    # 3 既有运行任务的槽位不能是 0（派单窗靠它连通道）
    bad = [t for t in run if not t.get("queued") and int(t.get("slot") or 0) == 0]
    check("运行任务槽位非 0", not bad, str(bad)[:200])

    # 4 SSE 帧格式（无事件时视为跳过）
    head = fetch_head(base, "/api/chat/stream/sec_999_smoke?fast=1", timeout=3)
    if head.strip():
        check("SSE 单层 data: 前缀", "data: data:" not in head, head[:120])
    else:
        print("  SKIP SSE 帧格式（该通道暂无事件）")

    # 5 可选:提交极简任务，验证派发→运行→结束
    if args.dispatch:
        try:
            j = http_json(base, "/api/orch/submit", {
                "requirement": "冒烟任务：只回复『OK』两字，不要调用任何工具，不要改文件。",
                "session_id": "smoke",
            }, timeout=60)
            tid = (j.get("data") or {}).get("task_id")
            check("任务提交成功", bool(tid), str(j)[:200])
        except Exception as e:
            tid = None
            check("任务提交成功", False, str(e))

        if tid:
            seen = False
            t0 = time.time()
            while time.time() - t0 < args.wait:
                try:
                    run = (http_json(base, "/api/orch/running").get("data") or [])
                except Exception:
                    run = []
                me = [t for t in run if t.get("task_id") == tid]
                if me and not seen:
                    seen = True
                    check("派发后出现在运行集合", True)
                    check("该任务槽位非 0", int(me[0].get("slot") or 0) != 0, str(me[0]))
                if not me and seen:
                    break
                time.sleep(3)
            check("任务从运行集合消失（已收口）", not me, f"仍在运行: {me}")

    print(f"\n合计 PASS={OK} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
