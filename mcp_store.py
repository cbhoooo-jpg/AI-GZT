# -*- coding: utf-8 -*-
"""MCP 配置文件（mcp_servers.json）+ 预设。

与 config.json 分离：模型改小文件、可校验、可迁移。
"""
import json
import os
import sys
from typing import Any, Dict, List

_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(_BASE, "mcp_servers.json")
LEGACY = os.path.join(_BASE, "config.json")

PRESETS: Dict[str, Dict[str, Any]] = {
    "playwright": {
        "command": "npx",
        "args": ["-y", "@playwright/mcp@latest"],
        "requires": ["node", "npx"],
        "install": ["npx", "-y", "@playwright/mcp@latest", "--help"],
    },
    "fetch": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-fetch"],
        "requires": ["node", "npx"],
        "install": ["npx", "-y", "@modelcontextprotocol/server-fetch", "--help"],
    },
    "filesystem": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
        "requires": ["node", "npx"],
        "install": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "."],
    },
}


def _migrate() -> None:
    try:
        if os.path.exists(STORE):
            return
        if not os.path.exists(LEGACY):
            return
        d = json.load(open(LEGACY, encoding="utf-8"))
        servers = d.get("mcp_servers") or []
        if servers:
            save(servers)
            print(f"[MCP] 已从 config.json 迁移 {len(servers)} 个服务到 mcp_servers.json")
    except Exception as e:
        print(f"[MCP] 迁移失败: {e}")


def load() -> List[dict]:
    _migrate()
    try:
        if os.path.exists(STORE):
            d = json.load(open(STORE, encoding="utf-8"))
            if isinstance(d, dict):
                _sv = d.get("servers") or []
                if isinstance(_sv, dict):
                    _sv = _sv.get("servers") or []
                return list(_sv)
            if isinstance(d, list):
                return d
    except Exception as e:
        print(f"[MCP] 读取配置失败: {e}")
    return []


def save(servers: List[dict]) -> None:
    data = {"version": 1, "servers": servers or []}
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE)


def enabled() -> List[dict]:
    return [s for s in load() if isinstance(s, dict) and s.get("enabled", True)
            and s.get("name") and s.get("command")]
