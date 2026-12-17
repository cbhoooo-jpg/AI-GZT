# -*- coding: utf-8 -*-
"""插件静态审查：权限声明与代码风险检查。

说明：这是安装/启用前的声明式审查，不是运行时沙箱。原生 Python 插件仍能在主进程执行任意代码；
真正隔离需要后续将不可信插件放到独立子进程/虚拟环境中运行。
"""
import datetime
import json
import os
import re
from typing import Any, Dict, List, Tuple

AUDIT_FILE = "plugin_audit.json"

# 风险类别 -> (manifest 可声明权限, 正则)
RISK_RULES = {
    "network": {
        "perms": {"network"},
        "pattern": re.compile(r"(?i)\b(requests|httpx|aiohttp|urllib|socket|http\.client)\b"),
        "label": "网络访问",
    },
    "process": {
        "perms": {"process_run", "process", "subprocess", "read_process", "terminate_process"},
        "pattern": re.compile(r"(?i)\b(subprocess|Popen|os\.system|os\.popen|ctypes)\b"),
        "label": "进程/系统调用",
    },
    "file": {
        "perms": {"file_read", "file_write", "read_file", "write_file"},
        "pattern": re.compile(r"(?i)\b(open\s*\(|shutil\.|os\.remove|os\.rename|os\.makedirs|Path\s*\(|read_text|write_text)"),
        "label": "文件读写",
    },
    "desktop": {
        "perms": {"desktop_control", "screen_capture", "screen_record", "clipboard", "desktop"},
        "pattern": re.compile(r"(?i)\b(pyautogui|win32api|win32gui|uiautomation|pyperclip|mss)\b"),
        "label": "桌面/剪贴板控制",
    },
    "dynamic": {
        "perms": set(),
        "pattern": re.compile(r"(?i)\b(eval|exec)\s*\(|__import__\s*\("),
        "label": "动态代码执行",
    },
}
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules", "runtime", "logs", ".pytest_cache"}
CODE_EXTS = (".py", ".js", ".ts", ".ps1", ".bat", ".cmd", ".sh")


def _base_dir() -> str:
    from tool_template_manager import tool_template_manager as ttm
    return os.path.dirname(os.path.abspath(ttm.PLUGIN_DIR))


def _audit_path() -> str:
    return os.path.join(_base_dir(), AUDIT_FILE)


def load_audits() -> Dict[str, Dict[str, Any]]:
    try:
        p = _audit_path()
        if os.path.isfile(p):
            data = json.load(open(p, encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def get_audit(plugin_id: str) -> Dict[str, Any]:
    return dict(load_audits().get(str(plugin_id), {}))


def _save_audit(result: Dict[str, Any]) -> None:
    try:
        data = load_audits()
        data[str(result.get("plugin_id"))] = result
        p = _audit_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except Exception:
        pass


def _iter_code_files(plugin_dir: str) -> List[str]:
    out: List[str] = []
    for root, dirs, files in os.walk(plugin_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            if name.lower().endswith(CODE_EXTS):
                out.append(os.path.join(root, name))
            if len(out) >= 200:
                return out
    return out


def _scan_code(plugin_dir: str) -> Dict[str, List[str]]:
    hits: Dict[str, List[str]] = {k: [] for k in RISK_RULES}
    for fp in _iter_code_files(plugin_dir):
        rel = os.path.relpath(fp, plugin_dir).replace("\\", "/")
        try:
            if os.path.getsize(fp) > 1024 * 1024:
                continue
            text = open(fp, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        for cat, rule in RISK_RULES.items():
            m = rule["pattern"].search(text)
            if not m:
                continue
            line_no = text.count("\n", 0, m.start()) + 1
            if len(hits[cat]) < 10:
                hits[cat].append(f"{rel}:{line_no}")
    return hits


def run_audit(plugin_id: str, persist: bool = True) -> Dict[str, Any]:
    from tool_template_manager import tool_template_manager as ttm
    pid = str(plugin_id or "")
    cfg = ttm.get_plugin_config(pid)
    now = datetime.datetime.now().isoformat(timespec="seconds")
    if not cfg:
        result = {"plugin_id": pid, "status": "failed", "ts": now,
                  "findings": [{"level": "error", "category": "manifest", "message": "插件不存在或未加载"}],
                  "checked_files": [], "permissions": []}
        if persist:
            _save_audit(result)
        return result

    plugin_dir = os.path.join(ttm.PLUGIN_DIR, pid)
    perms = {str(x) for x in (cfg.get("permissions") or [])}
    runtime = str(cfg.get("runtime") or "python").lower()
    entry = str(cfg.get("entry") or "")
    findings: List[Dict[str, str]] = []

    def add(level: str, category: str, message: str) -> None:
        findings.append({"level": level, "category": category, "message": message})

    # 入口/运行时检查
    if runtime in ("python", "native-python", "python-venv", "python-venv-stdio"):
        if entry and not os.path.isfile(os.path.join(plugin_dir, entry)):
            add("error", "entry", f"入口文件不存在: {entry}")
    elif runtime in ("cli", "exe"):
        if not cfg.get("command") and not entry:
            add("error", "runtime", "CLI/EXE 插件缺少 command 或 entry")
    else:
        add("warning", "runtime", f"未知运行时: {runtime}")

    if not cfg.get("capabilities"):
        add("warning", "manifest", "未声明 capabilities，模型能力发现可能无法定位该插件")
    if not cfg.get("source"):
        add("info", "manifest", "未记录 source 来源信息")

    # 依赖检查（只声明/提示，本轮不自动安装）
    deps = cfg.get("dependencies")
    if deps:
        add("info", "dependencies", f"声明了依赖: {json.dumps(deps, ensure_ascii=False)[:300]}")
    req = os.path.join(plugin_dir, "requirements.txt")
    if os.path.isfile(req):
        try:
            req_lines = [x.strip() for x in open(req, encoding="utf-8").read().splitlines() if x.strip() and not x.strip().startswith("#")]
            if req_lines:
                add("info", "dependencies", f"存在 requirements.txt（{len(req_lines)} 项），当前不会自动安装")
        except Exception:
            pass

    # 代码风险扫描 + 权限声明对比
    hits = _scan_code(plugin_dir)
    for cat, locations in hits.items():
        if not locations:
            continue
        rule = RISK_RULES[cat]
        if cat == "dynamic":
            add("warning", "dynamic", f"发现{rule['label']}（{', '.join(locations[:4])}），建议人工复核")
            continue
        if not (perms & rule["perms"]):
            add("warning", cat, f"代码使用{rule['label']}，但 permissions 未声明相关权限（{', '.join(locations[:4])}）")
        else:
            add("info", cat, f"代码使用{rule['label']}，已声明权限（{', '.join(locations[:4])}）")

    if any(f["level"] == "error" for f in findings):
        status = "failed"
    elif any(f["level"] == "warning" for f in findings):
        status = "warning"
    else:
        status = "passed"

    result = {
        "plugin_id": pid,
        "name": cfg.get("name", pid),
        "version": cfg.get("version", "1.0.0"),
        "runtime": runtime,
        "status": status,
        "ts": now,
        "permissions": sorted(perms),
        "declared_capabilities": list(cfg.get("capabilities") or []),
        "checked_files": [os.path.relpath(f, plugin_dir).replace("\\", "/") for f in _iter_code_files(plugin_dir)],
        "findings": findings,
        "note": "静态审查不等于运行时沙箱；原生 Python 插件仍同进程执行。",
    }
    if persist:
        _save_audit(result)
    return result


def format_report(result: Dict[str, Any]) -> str:
    lines = [
        f"【插件审查报告】{result.get('name', result.get('plugin_id'))} ({result.get('plugin_id')})",
        f"状态: {result.get('status')} | 运行时: {result.get('runtime')} | 时间: {result.get('ts')}",
        f"声明权限: {', '.join(result.get('permissions') or []) or '无'}",
        "检查文件: " + (", ".join(result.get("checked_files") or []) or "无"),
        "发现：",
    ]
    findings = result.get("findings") or []
    if findings:
        for f in findings:
            lines.append(f"- [{f.get('level')}] {f.get('message')}")
    else:
        lines.append("- 未发现风险")
    lines.append("说明: 该报告是安装/启用前静态审查，不是运行时权限沙箱。")
    return "\n".join(lines)


def audit(plugin_id: str) -> str:
    return format_report(run_audit(plugin_id, persist=True))


def inspect_plugin(plugin_id: str) -> str:
    from tool_template_manager import tool_template_manager as ttm
    pid = str(plugin_id or "")
    cfg = ttm.get_plugin_config(pid)
    if not cfg:
        return f"❌ 插件不存在或未加载: {pid}"
    plugin_dir = os.path.join(ttm.PLUGIN_DIR, pid)
    files = [os.path.relpath(f, plugin_dir).replace("\\", "/") for f in _iter_code_files(plugin_dir)]
    audit_data = get_audit(pid)
    lines = [
        f"【插件信息】{cfg.get('name')} ({pid})",
        f"版本: {cfg.get('version', '1.0.0')} | 运行时: {cfg.get('runtime', 'python')} | API: {cfg.get('api_version', '1')}",
        f"描述: {cfg.get('description', '')}",
        f"来源: {json.dumps(cfg.get('source') or {}, ensure_ascii=False)}",
        f"权限: {', '.join(cfg.get('permissions') or []) or '无'}",
        f"能力: {', '.join(cfg.get('capabilities') or []) or '无'}",
        f"入口: {cfg.get('entry', '')} | 命令: {cfg.get('command', '')}",
        f"文件: {', '.join(files[:30]) or '无'}",
        "审查: " + (f"{audit_data.get('status')}（{audit_data.get('ts')}）" if audit_data else "尚未审查，调用 plugin_audit 执行"),
    ]
    return "\n".join(lines)


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    pid = str(p.get("plugin_id") or "")
    if name == "plugin_audit":
        return audit(pid)
    if name == "plugin_inspect":
        return inspect_plugin(pid)
    return f"❌ 未知审查工具: {name}"
