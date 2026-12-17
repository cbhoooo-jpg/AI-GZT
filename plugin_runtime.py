# -*- coding: utf-8 -*-
"""插件运行时适配器：native-python 保留同进程调用；cli/exe 使用子进程 JSON 通信。"""
import json
import os
import shlex
import subprocess
from typing import Any, Dict


def _plugin_dir(plugin_id: str) -> str:
    from tool_template_manager import tool_template_manager as ttm
    return os.path.join(ttm.PLUGIN_DIR, plugin_id)


def execute_cli(plugin_id: str, params: Dict[str, Any]) -> str:
    """执行 runtime=cli/exe 插件：stdin JSON 参数，stdout 作为结果。"""
    from tool_template_manager import tool_template_manager as ttm
    cfg = ttm.get_plugin_config(plugin_id)
    if not cfg:
        return f"❌ 插件不存在:{plugin_id}"
    if not ttm.is_enabled(plugin_id):
        return f"❌ 插件已禁用:{cfg.get('name', plugin_id)}"
    runtime = str(cfg.get("runtime") or "python").lower()
    if runtime not in ("cli", "exe", "python-venv"):
        return f"❌ 插件运行时不是 CLI:{runtime}"
    command = cfg.get("command") or cfg.get("entry") or ""
    if not command:
        return "❌ CLI 插件缺少 command/entry"
    if isinstance(command, str):
        command = shlex.split(command, posix=False)
    args = cfg.get("args") or cfg.get("arguments") or []
    if isinstance(args, str):
        args = shlex.split(args, posix=False)
    argv = list(command) + [str(x) for x in args]
    cwd = cfg.get("cwd") or _plugin_dir(plugin_id)
    if not os.path.isabs(cwd):
        cwd = os.path.join(_plugin_dir(plugin_id), cwd)
    env = os.environ.copy()
    for k, v in (cfg.get("env") or {}).items():
        env[str(k)] = str(v)
    try:
        timeout = int(cfg.get("timeout") or 120)
    except Exception:
        timeout = 120
    try:
        r = subprocess.run(
            argv, input=json.dumps(params or {}, ensure_ascii=False),
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, cwd=cwd if os.path.isdir(cwd) else None,
            env=env, timeout=timeout, shell=False,
        )
    except Exception as e:
        return f"❌ CLI 插件执行失败:{e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return f"❌ CLI 插件退出码 {r.returncode}: {(err or out)[:2000]}"
    return out or err or "(CLI 插件无输出)"
