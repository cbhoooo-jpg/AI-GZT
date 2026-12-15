# -*- coding: utf-8 -*-
"""工具配方（P1）：把重复步骤固化为一个可调用工具。

存储：tool_recipes.json
执行：步骤复用 MCP / MCP 管理 / assert。
"""
import json
import os
import sys
import time
from typing import Any, Dict, List

_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(_BASE, "tool_recipes.json")
PREFIX = "recipe__"


CODE = "async (page) => { const errs=[];page.on('pageerror', e=>errs.push('PAGEERROR: '+e.message));page.on('console', m=>{if(m.type()==='error') errs.push('CONSOLE: '+m.text());});await page.goto('{url}'); await page.waitForTimeout(2000);await page.screenshot({path:'{shot}', fullPage:true});const st=await page.evaluate(()=>({title:document.title,canvas:document.querySelectorAll('canvas').length,text:document.body.innerText.trim().length}));return JSON.stringify({title:st.title,errs,st}); }"


def _default() -> dict:
    return {
        "version": 1,
        "recipes": [
            {
                "name": "smoke_page",
                "description": "打开页面，等待 2 秒，截图，收集 console 错误并断言无 pageerror。",
                "params": {"url": "string"},
                "steps": [
                    {"tool": "mcp__playwright__browser_run_code_unsafe", "args": {"code": CODE}},
                    {"tool": "assert", "args": {"not_contains": '"errs":["PAGEERROR'}}
                ],
                "enabled": True,
                "source": "builtin",
            }
        ],
    }


def _migrate() -> None:
    if not os.path.exists(STORE):
        s = _default()
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)


def load() -> List[dict]:
    _migrate()
    try:
        d = json.load(open(STORE, encoding="utf-8"))
        rs = list(d.get("recipes") or [])
        for i, r in enumerate(rs):
            if r.get("name") == "smoke_page" and r.get("source") == "builtin":
                if any(st.get("tool") == "mcp__playwright__browser_navigate" for st in (r.get("steps") or [])):
                    rs[i] = _default()["recipes"][0]
                    tmp = STORE + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({"version": 1, "recipes": rs}, f, ensure_ascii=False, indent=2)
                    os.replace(tmp, STORE)
                    print("[Recipe] 已升级内置 smoke_page 配方")
                    break
        return rs
    except Exception as e:
        print(f"[Recipe] 读取失败: {e}")
        return []


def save(recipes: List[dict]) -> None:
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "recipes": recipes or []}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE)


def enabled() -> List[dict]:
    return [r for r in load() if r.get("enabled", True) and r.get("name")]


def get(name: str) -> dict:
    return next((r for r in load() if str(r.get("name")) == str(name)), None)


def upsert(recipe: dict) -> str:
    name = str(recipe.get("name") or "").strip()
    if not name:
        return "❌ 配方缺少 name"
    if not recipe.get("steps"):
        return "❌ 配方缺少 steps"
    rs = load()
    rs = [r for r in rs if str(r.get("name")) != name] + [recipe]
    save(rs)
    return f"✅ 配方已保存: {name}"


def set_enabled(name: str, enabled: bool) -> str:
    rs = load()
    found = False
    for r in rs:
        if str(r.get("name")) == str(name):
            r["enabled"] = bool(enabled)
            found = True
    if not found:
        return f"❌ 未找到配方: {name}"
    save(rs)
    return f"✅ 配方 {name} 已{'启用' if enabled else '停用'}"


def _fill(args: Any, ctx: Dict[str, str]) -> Any:
    if isinstance(args, str):
        for k, v in ctx.items():
            args = args.replace("{" + k + "}", str(v))
        return args
    if isinstance(args, list):
        return [_fill(x, ctx) for x in args]
    if isinstance(args, dict):
        return {k: _fill(v, ctx) for k, v in args.items()}
    return args


def _call_tool(tool: str, args: dict, session_id: str = "") -> str:
    if str(tool).startswith("mcp__"):
        import mcp_client
        return mcp_client.call_tool(str(tool), args or {})
    if tool in ("mcp_runtime_check", "mcp_install_preset", "mcp_test_server",
                "mcp_enable", "mcp_config_get", "mcp_config_save"):
        import mcp_tools
        return mcp_tools.dispatch(str(tool), args or {})
    if str(tool).startswith("recipe__"):
        return execute(str(tool)[len(PREFIX):], args or {}, session_id)
    try:
        import base_tools
        return base_tools.dispatch(str(tool), args or {}) or f"❌ 未实现工具: {tool}"
    except Exception:
        return f"❌ 未识别工具: {tool}"


def execute(name: str, params: Dict[str, Any], session_id: str = "", ignore_enabled: bool = False) -> str:
    r = get(name)
    if not r:
        return f"❌ 未找到配方: {name}"
    if not r.get("enabled", True) and not ignore_enabled:
        return f"❌ 配方未启用: {name}"
    p = dict(r.get("params") or {})
    out = []
    ctx = {str(k): str(v) for k, v in (params or {}).items()}
    # JS 字符串里反斜杠会被转义，路径统一用正斜杠
    ctx.setdefault("shot", os.path.join(_BASE, "logs", f"smoke_{int(time.time())}.png").replace("\\", "/"))
    for i, step in enumerate(r.get("steps") or [], 1):
        tool = str(step.get("tool") or "")
        args = _fill(step.get("args") or {}, ctx)
        if tool == "assert":
            text = "\n".join(out)
            for key, val in (args or {}).items():
                if key == "not_contains" and str(val) in text:
                    return f"❌ 步骤{i} 断言失败: 结果包含 {val}\n{text[-500:]}"
                if key == "contains" and str(val) not in text:
                    return f"❌ 步骤{i} 断言失败: 结果不包含 {val}\n{text[-500:]}"
            out.append("✅ assert 通过")
            continue
        res = _call_tool(tool, args, session_id)
        out.append(f"【步骤{i} {tool}】\n{res}")
        if (res.startswith("❌") or res.startswith("Error") or res.startswith("error")
                or "### Error" in res):
            return f"❌ 步骤{i} {tool} 失败\n" + "\n".join(out)[-1500:]
    return "\n".join(out)[-6000:]


def render_for_registry() -> List[dict]:
    out = []
    for r in enabled():
        sig = ", ".join((r.get("params") or {}).keys())
        out.append({"name": PREFIX + str(r["name"]), "group": "配方工具",
                    "desc": str(r.get("description") or ""), "sig": sig})
    return out


def create_from_json(text: str) -> str:
    try:
        data = json.loads(text)
        if isinstance(data, list):
            for d in data:
                msg = upsert(d)
                if msg.startswith("❌"):
                    return msg
            return f"✅ 已保存 {len(data)} 个配方"
        return upsert(data)
    except Exception as e:
        return f"❌ 配方解析失败: {e}"


def list_recipes() -> str:
    rs = enabled()
    lines = [f"{r['name']}: {r.get('description','')}" for r in rs]
    return "\n".join(lines) or "(无配方)"


def dispatch_admin(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "tool_recipe_create":
        cfg = p.get("config", p.get("text"))
        if isinstance(cfg, (dict, list)):
            import json as _j
            cfg = _j.dumps(cfg, ensure_ascii=False)
        return create_from_json(str(cfg or ""))
    if name == "tool_recipe_list":
        return list_recipes()
    if name == "tool_recipe_test":
        return execute(str(p.get("name") or ""), dict(p.get("params") or {}), ignore_enabled=True)
    if name == "tool_recipe_enable":
        v = str(p.get("enabled", "true")).strip().lower() in ("true", "1", "yes", "启用")
        return set_enabled(str(p.get("name") or ""), v)
    if name == "tool_recipe_get":
        r = get(str(p.get("name") or ""))
        return json.dumps(r, ensure_ascii=False, indent=2) if r else f"❌ 未找到配方: {p.get('name')}"
    return f"❌ 未知配方管理工具: {name}"
