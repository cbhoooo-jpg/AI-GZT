# -*- coding: utf-8 -*-
"""MCP 持久会话管理器：每个 Server 常驻一个进程 + ClientSession。

- 独立线程的事件循环；
- 每个 server 一个 runner task，串行处理请求；
- 空闲超时自动关闭；进程异常下次重连。
"""
import asyncio
import threading
import time
from typing import Any, Dict, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

IDLE_SECONDS = 900


class _Conn:
    def __init__(self, server: dict):
        self.server = server
        self.queue: Optional[asyncio.Queue] = None
        self.ready: Optional[asyncio.Future] = None
        self.task: Optional[asyncio.Task] = None
        self.last_used = time.time()
        self.lock = threading.Lock()


_LOOP = None
_THREAD = None
_CONNS: Dict[str, _Conn] = {}
_LOCK = threading.Lock()


def _loop() -> asyncio.AbstractEventLoop:
    global _LOOP, _THREAD
    with _LOCK:
        if _LOOP is None:
            _LOOP = asyncio.new_event_loop()
            _THREAD = threading.Thread(target=_LOOP.run_forever, daemon=True, name="mcp-loop")
            _THREAD.start()
        return _LOOP


async def _runner(server: dict, q: asyncio.Queue, ready: asyncio.Future):
    params = StdioServerParameters(command=server["command"],
                                   args=list(server.get("args") or []),
                                   env=server.get("env") or None)
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as sess:
                await sess.initialize()
                if not ready.done():
                    ready.set_result(True)
                while True:
                    kind, payload, fut = await q.get()
                    if kind == "close":
                        if not fut.done():
                            fut.set_result(None)
                        break
                    try:
                        if kind == "list":
                            fut.set_result(await sess.list_tools())
                        elif kind == "call":
                            name, args = payload
                            fut.set_result(await sess.call_tool(name, args or {}))
                        else:
                            fut.set_exception(ValueError(f"unknown kind {kind}"))
                    except Exception as e:
                        if not fut.done():
                            fut.set_exception(e)
    except Exception as e:
        if not ready.done():
            ready.set_exception(e)
        while not q.empty():
            _, _, fut = q.get_nowait()
            if not fut.done():
                fut.set_exception(e)
    finally:
        if not ready.done():
            ready.set_exception(RuntimeError("MCP 会话已关闭"))


def _ensure(server: dict) -> _Conn:
    name = str(server.get("name") or "")
    loop = _loop()
    with _LOCK:
        conn = _CONNS.get(name)
        if conn and conn.task and not conn.task.done() and conn.queue is not None:
            return conn
        conn = _Conn(server)
        conn.queue = asyncio.Queue()

        async def _start():
            conn.ready = loop.create_future()
            conn.queue = asyncio.Queue()
            conn.task = asyncio.create_task(_runner(server, conn.queue, conn.ready))
            await conn.ready
        fut = asyncio.run_coroutine_threadsafe(_start(), loop)
        fut.result(timeout=30)
        _CONNS[name] = conn
        return conn


def _request(server: dict, kind: str, payload: Any = None, timeout: int = 120):
    loop = _loop()
    conn = _ensure(server)
    conn.last_used = time.time()

    async def _enqueue():
        f = loop.create_future()
        await conn.queue.put((kind, payload, f))
        return await f

    fut = asyncio.run_coroutine_threadsafe(_enqueue(), loop)
    return fut.result(timeout=timeout)


def list_tools(server: dict):
    return _request(server, "list", None, timeout=60)


def call_tool(server: dict, tool: str, args: dict, timeout: int = 120):
    return _request(server, "call", (tool, args or {}), timeout=timeout)


def close_server(name: str) -> None:
    loop = _loop()
    with _LOCK:
        conn = _CONNS.pop(name, None)
    if not conn or not conn.queue:
        return

    async def _close():
        f = loop.create_future()
        await conn.queue.put(("close", None, f))
        try:
            await asyncio.wait_for(f, 5)
        except Exception:
            pass

    try:
        asyncio.run_coroutine_threadsafe(_close(), loop).result(timeout=10)
    except Exception as e:
        print(f"[MCP] 关闭 {name} 失败: {e}")


def close_all() -> None:
    for n in list(_CONNS.keys()):
        close_server(n)


def idle_reap() -> None:
    now = time.time()
    for n, c in list(_CONNS.items()):
        if now - c.last_used > IDLE_SECONDS:
            close_server(n)


def _watchdog():
    while True:
        time.sleep(60)
        try:
            idle_reap()
        except Exception:
            pass


threading.Thread(target=_watchdog, daemon=True, name="mcp-watchdog").start()
