# -*- coding: utf-8 -*-
"""MCP 客户端（P1）：按配置启动 stdio Server，发现工具并调用。

配置（config.json）：
  "mcp_servers": [
    {"name": "echo", "command": "python", "args": ["tests/mcp_echo_server.py"],
     "env": {}, "enabled": true}
  ]
"""
import asyncio
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
_CONFIG = os.path.join(_BASE, "config.json")

_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {"ts": 0.0, "tools": []}
_TTL = 300
_PREFIX = "mcp__"
_CACHE_FILE = os.path.join(_BASE, "logs", "mcp_tools_cache.json")
_REFRESHING = False


def _load_tools_cache() -> None:
    try:
        if os.path.exists(_CACHE_FILE):
            d = json.load(open(_CACHE_FILE, encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("tools"), list):
                _CACHE["tools"] = d["tools"]
                _CACHE["ts"] = float(d.get("ts") or 0)
    except Exception:
        pass


def _save_tools_cache() -> None:
    try:
        os.makedirs(os.path.dirname(_CACHE_FILE), exist_ok=True)
        with _LOCK:
            data = {"ts": _CACHE["ts"], "tools": _CACHE["tools"]}
        tmp = _CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, _CACHE_FILE)
    except Exception:
        pass


_load_tools_cache()


def _refresh_tools_bg() -> None:
    global _REFRESHING
    with _LOCK:
        if _REFRESHING:
            return
        _REFRESHING = True

    def _run_bg():
        global _REFRESHING
        try:
            list_tools(force=True)
        except Exception as e:
            print(f"[MCP] 后台刷新工具失败: {e}")
        finally:
            with _LOCK:
                _REFRESHING = False

    try:
        threading.Thread(target=_run_bg, daemon=True, name="mcp-refresh").start()
    except Exception:
        with _LOCK:
            _REFRESHING = False


def list_tools_fast() -> List[Dict[str, Any]]:
    """主控提示词注入用：先返回缓存，过期则后台刷新，绝不阻塞事件循环。"""
    with _LOCK:
        tools = list(_CACHE["tools"])
        fresh = bool(tools) and (time.time() - float(_CACHE["ts"] or 0) < _TTL)
    if fresh:
        return tools
    _refresh_tools_bg()
    return tools


def _servers() -> List[dict]:
    try:
        import mcp_store
        return [s for s in mcp_store.enabled() if isinstance(s, dict)]
    except Exception:
        return []


def _run(coro):
    """在独立线程的事件循环里跑，避免调用方已有 loop。"""
    box = {}

    def _target():
        try:
            box["v"] = asyncio.run(coro)
        except Exception as e:
            box["e"] = e

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box.get("v")


async def _with_session(server: dict, fn):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=server["command"],
                                   args=list(server.get("args") or []),
                                   env=server.get("env") or None)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


def _tool_schema(tool) -> str:
    try:
        _schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
        props = _schema.get("properties") or {}
        req = set(_schema.get("required") or [])
        parts = []
        for k in props:
            parts.append(k + ("" if k in req else "?"))
        return ", ".join(parts)
    except Exception:
        return ""


def list_tools(force: bool = False) -> List[Dict[str, Any]]:
    """返回 [{name(qualified), server, tool, desc, sig, group}]，带 TTL 缓存。"""
    with _LOCK:
        if not force and _CACHE["tools"] and time.time() - _CACHE["ts"] < _TTL:
            return list(_CACHE["tools"])
    tools: List[Dict[str, Any]] = []
    for s in _servers():
        try:
            import mcp_manager as _mm
            res = _mm.list_tools(s)
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "mcp_debug.log"), "a", encoding="utf-8") as _f:
                    _f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} list {s['name']} tools=" +
                             ",".join(f"{getattr(t,'name','')}({_tool_schema(t)})" for t in (getattr(res,"tools",[]) or [])) + "\n")
            except Exception:
                pass
            for t in getattr(res, "tools", []) or []:
                tools.append({
                    "name": f"{_PREFIX}{s['name']}__{t.name}",
                    "server": s["name"],
                    "tool": t.name,
                    "desc": str(getattr(t, "description", "") or "")[:120],
                    "sig": _tool_schema(t),
                    "group": f"MCP:{s['name']}",
                })
        except Exception as e:
            print(f"[MCP] 列出 {s.get('name')} 工具失败: {e}")
    with _LOCK:
        _CACHE["tools"] = tools
        _CACHE["ts"] = time.time()
    _save_tools_cache()
    return tools


def call_tool(qualified: str, args: Dict[str, Any], timeout: int = 120) -> str:
    """调用 mcp__server__tool，返回文本结果。"""
    q = str(qualified or "")
    if not q.startswith(_PREFIX):
        return f"❌ 不是 MCP 工具: {q}"
    rest = q[len(_PREFIX):]
    if "__" not in rest:
        return f"❌ MCP 工具名格式错误: {q}"
    server_name, tool_name = rest.split("__", 1)
    server = next((s for s in _servers() if s["name"] == server_name), None)
    if not server:
        return f"❌ MCP Server 未启用或不存在: {server_name}"

    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "mcp_debug.log"), "a", encoding="utf-8") as _f:
            _f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} call {qualified} args={json.dumps(args or {}, ensure_ascii=False)[:500]}\n")
    except Exception:
        pass

    import mcp_manager as _mm
    try:
        res = _mm.call_tool(server, tool_name, args or {}, timeout=timeout)
    except Exception as e:
        # 持久会话失效：关闭后重连一次
        try:
            _mm.close_server(server_name)
            res = _mm.call_tool(server, tool_name, args or {}, timeout=timeout)
        except Exception as e2:
            return f"❌ MCP 调用失败: {e2}"
    parts = []
    for c in getattr(res, "content", []) or []:
        txt = getattr(c, "text", None)
        if txt:
            parts.append(str(txt))
        else:
            parts.append(str(c))
    out = "\n".join(parts).strip() or str(res)
    return out[:8000]


def brief(tools: Optional[List[Dict[str, Any]]] = None) -> str:
    tools = tools if tools is not None else list_tools()
    if not tools:
        return ""
    lines = ["[MCP 工具]"]
    for t in tools:
        sig = f"({t['sig']})" if t["sig"] else "()"
        lines.append(f"- {t['name']}{sig}：{t['desc']}")
    return "\n".join(lines)


def refresh() -> None:
    with _LOCK:
        _CACHE["tools"] = []
        _CACHE["ts"] = 0.0


def test_server(server: dict) -> List[str]:
    """临时启动一个 server，返回工具名；失败抛异常。"""
    res = _run(_with_session(server, lambda sess: sess.list_tools()))
    return [t.name for t in (getattr(res, "tools", []) or [])]
