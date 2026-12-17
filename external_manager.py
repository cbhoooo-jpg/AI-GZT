# -*- coding: utf-8 -*-
"""外部插件管理器（独立项目）的只读接入层。

工作台通过 plugin_manager.json 读取外部管理器状态，并可将管理器注册为 MCP Server。
管理器本身不在主项目内运行；工作台不加载其插件代码。
"""
import json
import os
from typing import Any, Dict


def _base_dir() -> str:
    from tool_template_manager import tool_template_manager as ttm
    return os.path.dirname(os.path.abspath(ttm.PLUGIN_DIR))


def config_path() -> str:
    return os.environ.get("GZT_PLUGIN_MANAGER_CONFIG") or os.path.join(_base_dir(), "plugin_manager.json")


def load_config() -> Dict[str, Any]:
    path = config_path()
    try:
        if os.path.isfile(path):
            data = json.load(open(path, encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _resolve_path(path: str, base: str) -> str:
    if not path:
        return ""
    if os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(base, path))


def get_state_path(cfg: Dict[str, Any], base: str) -> str:
    return _resolve_path(str(cfg.get("state_path") or ""), base)


def get_summary() -> Dict[str, Any]:
    base = _base_dir()
    cfg = load_config()
    if not cfg or not cfg.get("enabled", True):
        return {
            "enabled": False,
            "config_path": config_path(),
            "providers": [],
            "tools": [],
            "plugins": [],
            "error": "",
        }
    state_path = get_state_path(cfg, base)
    data: Dict[str, Any] = {}
    err = ""
    if state_path and os.path.isfile(state_path):
        try:
            data = json.load(open(state_path, encoding="utf-8"))
        except Exception as e:
            err = f"读取管理器状态失败: {e}"
    elif state_path:
        err = f"管理器状态文件不存在: {state_path}"
    providers = data.get("providers") or []
    tools = data.get("tools") or []
    plugins = []
    for p in providers:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "")
        plugins.append({
            "plugin_id": pid,
            "name": pid,
            "description": "外部插件管理器 provider",
            "runtime": "external-mcp",
            "enabled": bool(p.get("running")),
            "source": {"type": "external-manager"},
            "capabilities": list(p.get("tools") or []),
            "tools": list(p.get("tools") or []),
            "error": p.get("error", ""),
            "audit": p.get("audit") or {"status": "external", "message": "由外部管理器负责审查/权限"},
            "permissions": p.get("permissions") or [],
        })
    return {
        "enabled": True,
        "config_path": config_path(),
        "state_path": state_path,
        "name": data.get("name", cfg.get("name", "AI-GZT Plugin Manager")),
        "version": data.get("version", cfg.get("version", "")),
        "ok": data.get("ok", False),
        "providers": providers,
        "tools": tools,
        "plugins": plugins,
        "tool_count": data.get("tool_count", len(tools)),
        "error": err,
        "mcp": cfg.get("mcp") or {},
    }


def register_mcp_server() -> str:
    """把配置中的管理器 MCP Server 写入工作台 MCP 配置并刷新工具。"""
    cfg = load_config()
    mcp = cfg.get("mcp") or {}
    if not cfg:
        return "❌ 未找到 plugin_manager.json"
    name = str(mcp.get("name") or "plugin_manager").strip()
    command = str(mcp.get("command") or "").strip()
    args = [str(x) for x in (mcp.get("args") or [])]
    if not command:
        return "❌ plugin_manager.json 缺少 mcp.command"
    if not os.path.isabs(command) and os.path.sep in command:
        command = os.path.normpath(os.path.join(_base_dir(), command))
    try:
        import mcp_store
        servers = [s for s in mcp_store.load() if str(s.get("name")) != name]
        entry = {
            "name": name,
            "command": command,
            "args": args,
            "env": mcp.get("env") or {},
            "enabled": bool(mcp.get("enabled", True)),
        }
        servers.append(entry)
        mcp_store.save(servers)
        try:
            import mcp_client
            mcp_client.refresh()
            # 立即做一次同步发现，避免下一次对话仍拿到空的/旧的工具清单；
            # 管理器通常只需首次启动几秒，注册动作本来就是显式操作。
            mcp_client.list_tools(force=True)
        except Exception:
            pass
        return f"✅ 已注册管理器 MCP Server: {name}"
    except Exception as e:
        return f"❌ 注册管理器 MCP Server 失败: {e}"
