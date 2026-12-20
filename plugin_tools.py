# -*- coding: utf-8 -*-
"""插件/能力发现与安装工具（MCP 优先的多来源入口）。

- plugin_search：查已安装插件、插件市场、MCP 预设
- plugin_install：安装市场插件或 MCP 预设并启用
- plugin_set_enabled：启用/停用原生插件或 MCP 服务
"""
import json
import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _load_audit(pid: str) -> Dict[str, Any]:
    try:
        import plugin_audit
        return plugin_audit.get_audit(pid)
    except Exception:
        return {}


def _auto_audit(pid: str) -> str:
    try:
        import plugin_audit
        r = plugin_audit.run_audit(pid, True)
        return f"\n静态审查: {r.get('status')}（可在插件页查看详情/点击审查）"
    except Exception as e:
        return f"\n静态审查未执行: {e}"


def _installed() -> List[Dict[str, Any]]:
    try:
        from tool_template_manager import tool_template_manager as ttm
        out = []
        for pid, tpl in ttm._plugin_templates.items():
            c = tpl.get("plugin_config") or {}
            out.append({
                "plugin_id": pid,
                "name": c.get("name", pid),
                "description": c.get("description", ""),
                "runtime": c.get("runtime", "python"),
                "capabilities": c.get("capabilities", []),
                "enabled": ttm.is_enabled(pid),
                "audit": (_load_audit(pid) or {}),
            })
        return out
    except Exception:
        return []


def _market() -> List[Dict[str, Any]]:
    try:
        import api_server as _api
        m = _api._fetch_market_manifest(False)
        return list(m.get("plugins") or [])
    except Exception:
        return []


def _mcp_presets() -> Dict[str, Any]:
    try:
        import mcp_store
        return dict(mcp_store.PRESETS)
    except Exception:
        return {}


def _match(q: str, *parts) -> bool:
    if not q:
        return True
    hay = " ".join(str(x or "") for x in parts).lower()
    return all(w in hay for w in q.lower().split())


def search(query: str = "") -> str:
    q = str(query or "").strip()
    lines = ["【能力/插件搜索结果】"]
    installed = _installed()
    hits = [x for x in installed if _match(q, x["plugin_id"], x["name"], x["description"], x["capabilities"])]
    lines.append("已安装插件：")
    if hits:
        for x in hits:
            caps = ",".join(x["capabilities"]) or "-"
            lines.append(f"- {x['plugin_id']} | {x['name']} | {x['runtime']} | "
                         f"{'启用' if x['enabled'] else '已禁用'} | 审查:{(x.get('audit') or {}).get('status', '未审查')} | 能力:{caps}")
    else:
        lines.append("- 无匹配")
    lines.append("插件市场（可安装）：")
    market = _market()
    mhits = [x for x in market if _match(q, x.get("plugin_id"), x.get("name"), x.get("description"))]
    if mhits:
        for x in mhits[:20]:
            lines.append(f"- {x.get('plugin_id')} | {x.get('name')} | v{x.get('version')} | "
                         f"{str(x.get('description') or '')[:100]}")
    else:
        lines.append("- 无匹配或市场不可达")
    try:
        import mcp_store as _ms
        _servers = _ms.load()
    except Exception:
        _servers = []
    lines.append("已配置 MCP 服务：")
    if _servers:
        for _sv in _servers:
            if _match(q, _sv.get("name"), _sv.get("command"), _sv.get("args")):
                lines.append(f"- {_sv.get('name')} | command:{_sv.get('command')} | "
                             f"{'启用' if _sv.get('enabled', True) else '停用'}")
    else:
        lines.append("- 无")
    lines.append("MCP 预设（可安装）：")
    presets = _mcp_presets()
    phits = [(k, v) for k, v in presets.items() if _match(q, k, (v or {}).get("command"), (v or {}).get("args"))]
    if phits:
        for k, v in phits:
            lines.append(f"- {k} | command:{(v or {}).get('command')} | "
                         f"args:{' '.join((v or {}).get('args') or [])}")
    else:
        lines.append("- 无匹配")
    lines.append("缺少工具时：先向用户说明候选来源与权限，再执行 plugin_install(plugin_id, kind)。"
                 "kind=plugin 安装插件市场插件；kind=mcp_preset 安装 MCP 预设。")
    return "\n".join(lines)[:8000]


def install_git(url: str, ref: str = "", subdir: str = "") -> str:
    """从 Git 仓库安装插件（可选 branch/tag 与仓库内子目录）。"""
    u = str(url or "").strip()
    if not u or not (u.startswith(("http://", "https://", "git@", "ssh://", "file://", "git://"))):
        return "❌ 仅支持 http/https/ssh/git@/file:// 开头的 Git 地址"
    if not shutil.which("git"):
        return "❌ 未找到 git，无法安装 Git 插件"
    tmp = tempfile.mkdtemp(prefix="aigt_plugin_git_")
    try:
        cmd = ["git", "clone", "--depth", "1"]
        if str(ref or "").strip():
            cmd += ["--branch", str(ref).strip()]
        cmd += [u, tmp]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180, stdin=subprocess.DEVNULL,
                           creationflags=CREATE_NO_WINDOW)
        if r.returncode != 0:
            return f"❌ git clone 失败: {(r.stderr or r.stdout or '')[-1500:]}"
        root = os.path.join(tmp, str(subdir).strip()) if str(subdir or "").strip() else tmp
        mf = os.path.join(root, "plugin.json")
        if not os.path.isfile(mf):
            # 仓库根没有时，允许唯一一层子目录
            cands = []
            for name in os.listdir(root):
                d = os.path.join(root, name)
                if os.path.isdir(d) and os.path.isfile(os.path.join(d, "plugin.json")):
                    cands.append(d)
            if len(cands) == 1:
                root = cands[0]
                mf = os.path.join(root, "plugin.json")
        if not os.path.isfile(mf):
            return "❌ Git 仓库中未找到 plugin.json（多插件仓库请传 subdir=插件目录名）"
        try:
            cfg = json.load(open(mf, encoding="utf-8"))
        except Exception as e:
            return f"❌ plugin.json 解析失败: {e}"
        for field in ("plugin_id", "name", "description", "parameters", "entry"):
            if field not in cfg:
                return f"❌ plugin.json 缺少字段:{field}"
        pid = str(cfg["plugin_id"])
        import tool_template_manager as _tm
        from tool_template_manager import tool_template_manager as _ttm
        target = os.path.join(_tm.ToolTemplateManager.PLUGIN_DIR, pid)
        old_cfg = os.path.join(target, "user_config.json")
        backup = None
        if os.path.isfile(old_cfg):
            backup = old_cfg + ".aigt_keep"
            shutil.copy2(old_cfg, backup)
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.makedirs(_tm.ToolTemplateManager.PLUGIN_DIR, exist_ok=True)
        shutil.copytree(root, target)
        if backup and os.path.isfile(backup):
            shutil.copy2(backup, old_cfg)
            os.remove(backup)
        # 写入来源元数据（保持插件清单可追踪）
        cfg["source"] = {"type": "git", "url": u, "ref": str(ref or ""), "subdir": str(subdir or "")}
        with open(os.path.join(target, "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        _ttm.load_plugins()
        if pid in _ttm._plugin_templates:
            _ttm.set_plugin_enabled(pid, True)
            return f"✅ 已从 Git 安装并启用插件: {pid} ({u})" + _auto_audit(pid)
        return "文件已复制但插件加载失败，请检查 plugin.json 与依赖"
    except Exception as e:
        return f"❌ Git 插件安装失败: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(plugin_id: str, kind: str = "plugin", **kwargs) -> str:
    pid = str(plugin_id or "").strip()
    k = str(kind or "plugin").strip().lower()
    if not pid:
        return "❌ 缺少 plugin_id"
    # 未显式指定 kind 且不是已安装原生插件时，若命中 MCP 预设则自动走 MCP 安装
    if k == "plugin":
        try:
            from tool_template_manager import tool_template_manager as _ttm
            if pid not in _ttm._plugin_templates and pid in _mcp_presets():
                k = "mcp_preset"
        except Exception:
            pass
    try:
        if k in ("mcp", "mcp_preset", "mcp-preset") or (k not in ("plugin",) and pid in _mcp_presets()):
            import mcp_tools
            r = mcp_tools.install_preset(pid)
            try:
                mcp_tools.set_enabled(pid, True)
            except Exception:
                pass
            return str(r) + "\n✅ 已尝试启用该 MCP 预设"
        from tool_template_manager import tool_template_manager as ttm
        if pid in ttm._plugin_templates:
            if not ttm.is_enabled(pid):
                ttm.set_plugin_enabled(pid, True)
                return f"✅ 插件已安装但此前禁用，现已启用: {pid}" + _auto_audit(pid)
            return f"✅ 插件已安装并启用: {pid}" + _auto_audit(pid)
        import api_server as _api
        res = _api._install_market_plugin(pid)
        msg = str((res or {}).get("msg") or res)
        if (res or {}).get("code") == 200:
            # 新安装的插件默认按 manifest/state 处理；确保处于启用态
            try:
                from tool_template_manager import tool_template_manager as _ttm
                if pid in _ttm._plugin_templates and not _ttm.is_enabled(pid):
                    _ttm.set_plugin_enabled(pid, True)
            except Exception:
                pass
            msg = msg + _auto_audit(pid)
        return msg
    except Exception as e:
        return f"❌ 安装插件失败: {e}"


def set_enabled(plugin_id: str, enabled: Any) -> str:
    pid = str(plugin_id or "").strip()
    flag = str(enabled).strip().lower() in ("1", "true", "yes", "on", "启用", "是")
    if not pid:
        return "❌ 缺少 plugin_id"
    try:
        from tool_template_manager import tool_template_manager as ttm
        if pid in ttm._plugin_templates:
            # 【FIX-PLUGIN-AUDIT-001】审查状态与启用挂钩（原实现两者脱钩，未审查也能启用）:
            #   启用前必须有静态审查结论；没有就先跑一次；failed 直接拦截；warning/passed 放行并带状态。
            _note = ""
            if flag:
                try:
                    import plugin_audit as _pa
                    _au = _pa.get_audit(pid) or {}
                    if not _au:
                        _au = _pa.run_audit(pid, True) or {}
                    _st = str(_au.get("status") or "未审查")
                    if _st == "failed":
                        return (f"❌ 插件 {pid} 静态审查未通过（failed），拒绝启用；"
                                f"请先处理审查问题: plugin_audit(plugin_id=\"{pid}\")")
                    _note = f"（静态审查 {_st}）"
                except Exception as _e:
                    _note = f"（审查未执行: {str(_e)[:60]}）"
            ttm.set_plugin_enabled(pid, flag)
            # 【FIX-PLUGIN-ENVPOOL-001】启用时保证依赖环境就绪（requires 为空=纯标准库，不建环境）
            _env_note = ""
            if flag:
                try:
                    import plugin_envs as _pe
                    _r = _pe.ensure_env(pid, ttm.get_plugin_config(pid) or {})
                    if _r.get("ok"):
                        if _r.get("env"):
                            _env_note = f"；插件环境: {_r.get('msg')}"
                    else:
                        _env_note = f"；⚠️ 依赖环境未就绪: {_r.get('msg')}"
                except Exception as _e2:
                    _env_note = f"；⚠️ 环境池异常: {str(_e2)[:80]}"
            return f"✅ 插件 {pid} 已{'启用' if flag else '停用'}（状态已持久化）{_note}{_env_note}"
    except Exception:
        pass
    try:
        import mcp_tools
        import mcp_store
        if any(str(s.get("name")) == pid for s in mcp_store.load()):
            return mcp_tools.set_enabled(pid, flag)
    except Exception:
        pass
    return f"❌ 未找到插件或 MCP 服务: {pid}"


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "plugin_search":
        return search(str(p.get("query") or ""))
    if name == "plugin_audit":
        import plugin_audit as _pa
        return _pa.audit(str(p.get("plugin_id") or ""))
    if name == "plugin_inspect":
        import plugin_audit as _pa2
        return _pa2.inspect_plugin(str(p.get("plugin_id") or ""))
    if name == "plugin_install":
        return install(str(p.get("plugin_id") or ""), str(p.get("kind") or "plugin"))
    if name == "plugin_install_git":
        return install_git(str(p.get("url") or ""), str(p.get("ref") or ""), str(p.get("subdir") or ""))
    if name == "plugin_set_enabled":
        return set_enabled(str(p.get("plugin_id") or ""), p.get("enabled", False))
    return f"❌ 未知插件工具: {name}"
