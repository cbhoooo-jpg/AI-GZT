# -*- coding: utf-8 -*-
"""压缩专线（2026-12-08）

用户口径:压缩是一次后台维护，不是一次对话——
- 不计入对话/任务，不写记忆文件，不推前端，不占派单窗口；
- 用独立单线程串行执行，不阻塞对话与任务闭环；
- 同一份历史已有压缩在跑时不重复投递（去重键）。

行为:达到上限 → 只投递任务 → 立即返回；压缩完成后再裁剪旧消息，
因此裁剪晚一轮生效，但旧数据在完成前始终保留，不会丢。
"""
import threading
import time
import traceback
from typing import Callable, Dict, Optional

_QUEUE: "list[tuple[str, Callable[..., object], tuple]]" = []
_LOCK = threading.Lock()
_INFLIGHT: Dict[str, float] = {}
_THREAD: Optional[threading.Thread] = None
_STARTED = False
_DONE = 0
_FAILED = 0


def start() -> None:
    global _STARTED, _THREAD
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
        _THREAD = threading.Thread(target=_worker, name="compact-worker", daemon=True)
    _THREAD.start()


def submit(key: str, fn: Callable[..., object], *args) -> bool:
    """投递一个压缩任务；同 key 在跑/排队时不重复投递。"""
    start()
    k = str(key or "default")
    with _LOCK:
        if k in _INFLIGHT:
            return False
        _INFLIGHT[k] = time.time()
        _QUEUE.append((k, fn, args))
    return True


def inflight(key: str) -> bool:
    with _LOCK:
        return str(key) in _INFLIGHT


def pending() -> int:
    with _LOCK:
        return len(_QUEUE)


def stats() -> Dict[str, int]:
    with _LOCK:
        return {"queued": len(_QUEUE), "inflight": len(_INFLIGHT),
                "done": _DONE, "failed": _FAILED}


def _worker() -> None:
    global _DONE, _FAILED
    while True:
        job = None
        with _LOCK:
            if _QUEUE:
                job = _QUEUE.pop(0)
        if job is None:
            time.sleep(0.5)
            continue
        key, fn, args = job
        try:
            fn(*args)
            with _LOCK:
                _DONE += 1
        except Exception as e:
            with _LOCK:
                _FAILED += 1
            print(f"[CompactWorker] 任务失败 key={key}: {e}")
            traceback.print_exc()
        finally:
            with _LOCK:
                _INFLIGHT.pop(key, None)
