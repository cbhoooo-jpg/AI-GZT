# -*- coding: utf-8 -*-
"""MCP 管理工具（供模型调用）：环境检查、预设安装、测试、启用、配置读写。"""
import json
import os
import shutil
import subprocess
import time
from typing import Any, Dict, List

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

import mcp_store
import mcp_client

NAMES = {"mcp_runtime_check", "mcp_install_preset", "mcp_test_server",
         "mcp_enable", "mcp_config_get", "mcp_config_save",
         "mcp_add_server", "mcp_remove_server"}


def runtime_check() -> str:
    out = []
    for cmd in ("node", "npx", "python", "java"):
        p = shutil.which(cmd)
        out.append(f"{cmd}: {'已安装' if p else '未找到'}")
    return "运行环境检查：\n" + "\n".join(out)


def _run(cmd: List[str], timeout: int = 180) -> tuple:
    try:
        # Windows 下 npx 是 npx.cmd，直接 subprocess 会 WinError 2，先解析真实路径
        import shutil as _sh
        _exe = _sh.which(str(cmd[0])) if cmd else None
        if not _exe:
            return -1, "", f"未找到可执行文件: {cmd[0] if cmd else ''}"
        cmd = [_exe] + list(cmd[1:])
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="ignore", timeout=timeout,
                           creationflags=CREATE_NO_WINDOW)
        return r.returncode, (r.stdout or "")[-1500:], (r.stderr or "")[-1500:]
    except Exception as e:
        return -1, "", str(e)


def install_preset(name: str) -> str:
    preset = mcp_store.PRESETS.get(str(name))
    if not preset:
        return f"❌ 未知预设: {name}；可用: {', '.join(mcp_store.PRESETS)}"
    missing = [c for c in preset.get("requires", []) if not shutil.which(c)]
    if missing:
        return (f"❌ 缺少运行环境: {', '.join(missing)}。"
                "请向用户请示是否安装该环境；本轮未做任何安装。")
    rc, out, err = _run(preset.get("install") or [])
    if rc != 0:
        return f"❌ 安装/下载失败（exit={rc}）\n{out}\n{err}"
    servers = mcp_store.load()
    entry = {"name": str(name), "command": preset["command"], "args": list(preset.get("args") or []),
             "env": {}, "enabled": False, "preset": str(name)}
    servers = [s for s in servers if str(s.get("name")) != str(name)] + [entry]
    mcp_store.save(servers)
    mcp_client.refresh()
    tools = mcp_client.test_server(entry)
    return (f"✅ 预设 {name} 已安装并加入配置（当前未启用）\n"
            f"检测到工具: {', '.join(tools) or '无'}\n"
            f"如需启用，请调用 mcp_enable(name=\"{name}\", enabled=true)")


def test_server(name: str) -> str:
    srv = next((s for s in mcp_store.load() if str(s.get("name")) == str(name)), None)
    if not srv:
        return f"❌ 未找到 MCP 服务: {name}"
    try:
        tools = mcp_client.test_server(srv)
        return f"✅ {name} 连接成功；工具: {', '.join(tools) or '无'}"
    except Exception as e:
        return f"❌ {name} 连接失败: {e}"


def set_enabled(name: str, enabled: bool) -> str:
    servers = mcp_store.load()
    found = False
    for s in servers:
        if str(s.get("name")) == str(name):
            s["enabled"] = bool(enabled)
            found = True
    if not found:
        return f"❌ 未找到 MCP 服务: {name}"
    mcp_store.save(servers)
    mcp_client.refresh()
    return f"✅ {name} 已{'启用' if enabled else '停用'}"


def add_server(name: str, command: str, args: Any = None, env: Any = None,
               enabled: bool = True, timeout: Any = None) -> str:
    """登记自定义 MCP 服务（适合图像生成、Git、数据库等尚未内置预设的服务）。"""
    n = str(name or "").strip()
    c = str(command or "").strip()
    if not n or not c:
        return "❌ 需要 name 和 command"
    if isinstance(args, str):
        try:
            _a = json.loads(args)
            args = _a if isinstance(_a, list) else [args]
        except Exception:
            args = [args]
    if args is None:
        args = []
    if not isinstance(args, list):
        args = [args]
    if isinstance(env, str):
        try:
            env = json.loads(env)
        except Exception:
            env = {}
    if not isinstance(env, dict):
        env = {}
    entry = {"name": n, "command": c, "args": [str(x) for x in args],
             "env": env, "enabled": bool(enabled)}
    if timeout:
        try:
            entry["timeout"] = int(timeout)
        except Exception:
            pass
    servers = [x for x in mcp_store.load() if str(x.get("name")) != n] + [entry]
    mcp_store.save(servers)
    try:
        mcp_client.refresh()
    except Exception:
        pass
    return f"✅ MCP 服务 {n} 已登记（enabled={bool(enabled)}）；请用 mcp_test_server 验证连接"


def remove_server(name: str) -> str:
    n = str(name or "").strip()
    servers = mcp_store.load()
    kept = [x for x in servers if str(x.get("name")) != n]
    if len(kept) == len(servers):
        return f"❌ 未找到 MCP 服务: {n}"
    mcp_store.save(kept)
    try:
        mcp_client.refresh()
    except Exception:
        pass
    return f"✅ MCP 服务 {n} 已移除"


def config_get() -> str:
    return json.dumps({"version": 1, "servers": mcp_store.load()}, ensure_ascii=False, indent=2)


def config_save(text: str) -> str:
    try:
        data = json.loads(text) if isinstance(text, str) else text
        servers = data.get("servers") if isinstance(data, dict) else data
        if not isinstance(servers, list):
            return "❌ 配置必须是 {servers:[...]} 或服务器数组"
        for s in servers:
            if not isinstance(s, dict) or not s.get("name") or not s.get("command"):
                return "❌ 每个服务需要 name 和 command"
        mcp_store.save(servers)
        mcp_client.refresh()
        return f"✅ MCP 配置已保存（{len(servers)} 个服务）"
    except Exception as e:
        return f"❌ 配置解析失败: {e}"


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "mcp_runtime_check":
        return runtime_check()
    if name == "mcp_install_preset":
        return install_preset(str(p.get("name") or ""))
    if name == "mcp_test_server":
        return test_server(str(p.get("name") or ""))
    if name == "mcp_enable":
        v = str(p.get("enabled", "true")).strip().lower() in ("true", "1", "yes", "启用")
        return set_enabled(str(p.get("name") or ""), v)
    if name == "mcp_config_get":
        return config_get()
    if name == "mcp_add_server":
        return add_server(str(p.get("name") or ""), str(p.get("command") or ""),
                          p.get("args"), p.get("env"), p.get("enabled", True), p.get("timeout"))
    if name == "mcp_remove_server":
        return remove_server(str(p.get("name") or ""))
    if name == "mcp_config_save":
        cfg = p.get("config", p.get("text"))
        if isinstance(cfg, (dict, list)):
            import json as _j
            cfg = _j.dumps(cfg, ensure_ascii=False)
        return config_save(str(cfg or ""))
    return f"❌ 未知 MCP 管理工具: {name}"
