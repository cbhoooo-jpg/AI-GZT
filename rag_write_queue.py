# -*- coding: utf-8 -*-
"""RAG 写入队列（2026-12-07）

背景：每次编辑文件都立刻触发该文件的向量索引。900KB 文件一次要切 27 批、约 100 秒；
连续改 5 次就索引 5 次，且会与对话/流式输出抢 CPU，表现为"卡住"。

做法：
- 编辑只登记"脏文件"，不立即索引；
- 防抖 15 秒（可配），同一文件只保留最后一次；
- 对话/任务结束调用 flush() 立即冲刷，保证最终一致；
- 单个后台线程串行消费，复用 rag_manager.add_file。
"""
import os
import threading
import time
from typing import Callable, List, Optional, Set

# 语义（2026-12-07 修正）:
#   只在"对话轮结束 / 任务结束"这类边界 flush，不按空闲时间勤快冲刷；
#   否则一次任务里多次编辑（间隔可能几分钟）会被拆成多次索引，正是卡顿来源。
_IDLE_FLUSH_SEC = 900.0   # 保底:15 分钟没有任何边界事件也冲一次
_MAX_WAIT_SEC = 900.0

_LOCK = threading.Lock()
_PENDING: Set[str] = set()
_LAST_ADD = 0.0
_FORCE = False
_STARTED = False
_ADD_FN: Optional[Callable[[str], object]] = None
_THREAD: Optional[threading.Thread] = None
_DONE_COUNT = 0


def configure(add_fn: Callable[[str], object], debounce_sec: float = 0.0) -> None:
    """注入实际索引函数（通常是 rag_manager.add_file），只需调用一次。

    debounce_sec: 空闲冲刷阈值（秒）。<=0 表示只在 flush() 边界冲刷。
    """
    global _ADD_FN, _IDLE_FLUSH_SEC
    _ADD_FN = add_fn
    _IDLE_FLUSH_SEC = float(debounce_sec) if (debounce_sec and debounce_sec > 0) else 900.0
    start()


def start() -> None:
    global _STARTED, _THREAD
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
        _THREAD = threading.Thread(target=_worker, name="rag-write-queue", daemon=True)
    _THREAD.start()


def enqueue(path: str) -> None:
    """登记一个待索引文件（去重，不立即执行）。"""
    global _LAST_ADD
    p = str(path or "").strip()
    if not p:
        return
    try:
        p = os.path.normpath(os.path.abspath(p)).replace("\\", "/")
    except Exception:
        return
    with _LOCK:
        _PENDING.add(p)
        _LAST_ADD = time.time()


def flush() -> int:
    """请求立即冲刷（后台线程执行，不阻塞调用方）。"""
    global _FORCE
    with _LOCK:
        _FORCE = True
        n = len(_PENDING)
    return n


def pending() -> int:
    with _LOCK:
        return len(_PENDING)


def done_count() -> int:
    return _DONE_COUNT


def _should_flush(now: float) -> bool:
    global _FORCE
    with _LOCK:
        if not _PENDING:
            _FORCE = False   # 空队列时清掉遗留的强制标记，避免下一次 enqueue 被立即冲刷
            return False
        if _FORCE:
            return True
        # 保底:长时间没有边界事件也冲一次，避免脏文件永远不落索引
        waited = now - _LAST_ADD
        return waited >= _IDLE_FLUSH_SEC


def _drain() -> None:
    global _DONE_COUNT, _FORCE
    with _LOCK:
        items: List[str] = sorted(_PENDING)
        _PENDING.clear()
        _FORCE = False
    fn = _ADD_FN
    if fn is None:
        return
    for p in items:
        try:
            fn(p)
            _DONE_COUNT += 1
        except Exception as e:
            print(f"[RAGQueue] 索引失败 {p}: {e}")


def _worker() -> None:
    while True:
        time.sleep(0.5)
        now = time.time()
        try:
            if _should_flush(now):
                _drain()
        except Exception as e:
            print(f"[RAGQueue] 队列异常: {e}")
