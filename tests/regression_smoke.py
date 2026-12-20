# -*- coding: utf-8 -*-
"""只读接口冒烟回归（T-168 基线 / T-169 加重试与总时长保护）

用法:
  .\.venv\Scripts\python.exe tests\regression_smoke.py
  .\.venv\Scripts\python.exe tests\regression_smoke.py --base http://127.0.0.1:8000
  .\.venv\Scripts\python.exe tests\regression_smoke.py --timeout 3 --retry 2 --max-total 60

约束:
  - 只发送 GET 只读请求，不写配置、不提交任务、不改任何文件
  - 只用标准库（urllib + json），不依赖 pytest，可单文件运行
  - 校验接口清单与 tests/route_baseline.json 对齐（不在基线即 FAIL）
  - 【T-169】只对「超时/连接失败」重试；HTTP 4xx/5xx 是真实响应，**不重试**
  - 【T-169】整轮受 --max-total 总时长保护，超限即中止剩余请求并计 FAIL
"""
import argparse
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE_PATH = os.path.join(HERE, "route_baseline.json")

# ---- T-169 重试与总时长保护（模块常量作为默认值，可被命令行覆盖） ----
DEFAULT_TIMEOUT = 15.0        # 单请求超时（秒）
DEFAULT_RETRY = 2             # 超时/连接失败重试次数（不含首次）→ 最多尝试 3 次
DEFAULT_RETRY_INTERVAL = 0.5  # 两次尝试之间的等待（秒）
DEFAULT_MAX_TOTAL = 60.0      # 整轮冒烟总时长上限（秒）；<=0 表示不限制

# (接口, 校验类型)
#   health  统一包装 code==200 且 data.status=="ok" 且 data.version 非空
#   code    响应 JSON 为对象且 code == 200
#   list    响应 JSON 为数组
#   mem     响应 JSON 为对象且含 memories 字段（/api/memory/list 未用统一 code 包装）
CHECKS = [
    ("/api/health", "health"),
    ("/api/version", "code"),
    ("/api/orch/roles", "code"),
    ("/api/orch/running", "code"),
    ("/api/orch/list", "code"),
    ("/api/orch/usage", "code"),
    ("/api/orch/metrics", "code"),
    ("/api/models/list", "code"),
    ("/api/models/roles", "code"),
    ("/api/plugin/list", "code"),
    ("/api/tools/list", "code"),
    ("/api/tools/status", "code"),
    ("/api/recipes/list", "code"),
    ("/api/mcp/servers", "code"),
    ("/api/mcp/servers_detail", "code"),
    ("/api/project/list", "code"),
    ("/api/project/current", "code"),
    ("/api/scheduler/tasks", "list"),
    ("/api/backup2/projects", "code"),
    ("/api/backup2/overview", "code"),
    ("/api/prompt/templates", "code"),
    ("/api/local_models/status", "code"),
    ("/api/log/list", "code"),
    ("/api/digest/status", "code"),
]


def load_baseline():
    try:
        with open(BASELINE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def fetch(base, path, timeout):
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return resp.status, raw.decode("utf-8", "ignore")


def fetch_with_retry(base, path, timeout, retry=DEFAULT_RETRY,
                     retry_interval=DEFAULT_RETRY_INTERVAL,
                     deadline=None, max_total=DEFAULT_MAX_TOTAL):
    """带重试的只读 GET。

    - 只对「超时 / 连接失败」类异常重试；retry 为额外重试次数（最多尝试 retry+1 次）
    - HTTP 4xx/5xx 属真实业务响应，**不重试**，直接抛 HTTPError 由调用方判 FAIL
    - deadline / max_total 为总时长保护:已超上限即抛 TimeoutError 中止
    """
    last_exc = None
    attempts = max(1, int(retry) + 1)
    for i in range(attempts):
        if deadline is not None and time.time() >= deadline:
            raise TimeoutError("超过总时长上限 max_total=%.1fs，中止请求" % max_total)
        try:
            return fetch(base, path, timeout)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            last_exc = e
            if i + 1 >= attempts:
                break
            if deadline is not None and time.time() + retry_interval >= deadline:
                break
            time.sleep(retry_interval)
    raise last_exc if last_exc is not None else TimeoutError("请求失败")

def validate(kind, body):
    """返回 (ok, detail)"""
    if kind == "list":
        ok = isinstance(body, list)
        return ok, ("数组 %d 项" % len(body)) if ok else "响应非数组"
    if not isinstance(body, dict):
        return False, "响应非 JSON 对象"
    if kind == "mem":
        ok = "memories" in body
        return ok, ("memories=%d" % len(body.get("memories") or [])) if ok else "缺 memories 字段"
    if kind == "health":
        d = body.get("data") or {}
        ok = str(body.get("code")) == "200" and d.get("status") == "ok" and bool(d.get("version"))
        return ok, "version=%s uptime=%s" % (d.get("version"), d.get("uptime_seconds"))
    return str(body.get("code")) == "200", "code=%s" % body.get("code")


def main():
    ap = argparse.ArgumentParser(description="只读接口冒烟回归（T-168 / T-169）")
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                    help="单请求超时（秒），默认 %(default)s")
    ap.add_argument("--retry", type=int, default=DEFAULT_RETRY,
                    help="超时/连接失败的重试次数（不含首次），默认 %(default)s")
    ap.add_argument("--retry-interval", type=float, default=DEFAULT_RETRY_INTERVAL,
                    help="重试间隔（秒），默认 %(default)s")
    ap.add_argument("--max-total", type=float, default=DEFAULT_MAX_TOTAL,
                    help="整轮冒烟总时长上限（秒），<=0 不限制，默认 %(default)s")
    args = ap.parse_args()
    base = args.base

    t0 = time.time()
    max_total = float(args.max_total or 0)
    deadline = (t0 + max_total) if max_total > 0 else None
    print("== 只读接口冒烟 @ %s ==" % base)
    print("   timeout=%.1fs retry=%d interval=%.2fs max_total=%.1fs"
          % (args.timeout, args.retry, args.retry_interval, max_total))
    passed = 0
    failed = 0

    baseline = load_baseline()
    if baseline and isinstance(baseline.get("routes"), list):
        bpaths = {str(r.get("path")) for r in baseline["routes"] if r.get("method") == "GET"}
        missing = [p for p, _ in CHECKS if p not in bpaths]
        if missing:
            failed += 1
            print("  FAIL 基线覆盖  不在 route_baseline.json 内: %s" % ", ".join(missing))
        else:
            passed += 1
            print("  PASS 基线覆盖  冒烟 %d 个接口均在基线（GET 共 %d 条）内" % (len(CHECKS), len(bpaths)))
    else:
        failed += 1
        print("  FAIL 基线文件  未读到 %s" % BASELINE_PATH)

    for idx, (path, kind) in enumerate(CHECKS):
        if deadline is not None and time.time() >= deadline:
            rest = len(CHECKS) - idx
            failed += rest
            print("  FAIL 总时长保护  已超过 %.1fs 上限，剩余 %d 个请求未执行（首个: %s）"
                  % (max_total, rest, path))
            break
        try:
            status, text = fetch_with_retry(
                base, path, args.timeout,
                retry=args.retry, retry_interval=args.retry_interval,
                deadline=deadline, max_total=max_total)
            try:
                body = json.loads(text)
            except Exception:
                body = None
            ok, detail = validate(kind, body)
            ok = ok and status == 200
            if ok:
                passed += 1
                print("  PASS %-28s %s" % (path, detail))
            else:
                failed += 1
                print("  FAIL %-28s HTTP %s %s | %s" % (path, status, detail, text[:120].replace("\n", " ")))
        except urllib.error.HTTPError as e:
            failed += 1
            print("  FAIL %-28s HTTP %s" % (path, e.code))
        except Exception as e:
            failed += 1
            print("  FAIL %-28s %s: %s" % (path, type(e).__name__, str(e)[:100]))

    total = passed + failed
    print("-- 合计 %d 项，PASS=%d FAIL=%d，耗时 %.1fs" % (total, passed, failed, time.time() - t0))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())