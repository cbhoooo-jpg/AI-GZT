# -*- coding: utf-8 -*-
"""api_core 域（T-171 第 1 步，从 api_server.py 拆出）：config 7 条 + docs 2 条 + health / version / diag + 根路由 3 条。

装配：api_server.py 末尾 `app.include_router(api_core.router)`。
共用符号（load_config / save_config / BASE_DIR / SYSTEM_PROMPT_CONFIG ...）留在 api_server.py，
本模块在函数内 `import api_server as _api` 读取（避免模块加载期循环 import）。
"""
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

router = APIRouter()

@router.get("/logo.png", include_in_schema=False)
async def get_logo():
    import api_server as _api
    return FileResponse(os.path.join(_api.BASE_DIR, "logo.png"))

@router.get("/", include_in_schema=False)
async def root_redirect():
    return RedirectResponse(url="/webapp/")

@router.get("/chat", include_in_schema=False)
async def redirect_chat():
    return RedirectResponse(url="/webapp/")

_APP_START_TIME = time.time()

def _cfg_summary_readonly() -> dict:
    """只读统计 config.json 与 _default_config 的键数差异（不写文件、不改内存配置）。"""
    import api_server as _api
    info = {"exists": False, "loaded": False, "key_count": 0,
            "default_key_count": 0, "missing_count": 0, "extra_count": 0,
            "matches_default": False}
    try:
        _default_keys = set(_api._default_config().keys())
        info["default_key_count"] = len(_default_keys)
    except Exception as _e:
        print(f"[Health] 读取 default_config 失败: {_e}")
        _default_keys = set()
    if not os.path.exists(_api.CONFIG_PATH):
        return info
    info["exists"] = True
    try:
        with open(_api.CONFIG_PATH, "r", encoding="utf-8") as _f:
            _user = json.load(_f)
        if not isinstance(_user, dict):
            return info
        _user_keys = set(_user.keys())
        info["loaded"] = True
        info["key_count"] = len(_user_keys)
        info["missing_count"] = len(_default_keys - _user_keys)
        info["extra_count"] = len(_user_keys - _default_keys)
        info["matches_default"] = (_user_keys == _default_keys)
    except Exception as _e:
        print(f"[Health] 只读统计 config.json 失败: {_e}")
    return info

@router.get("/api/health")
async def api_health():
    """【HEALTH-001】只读健康检查：版本、运行时长、配置摘要（仅键数/加载状态）、插件/工具计数。"""
    import api_server as _api
    data = {
        "status": "ok",
        "version": str(getattr(_api.app, "version", "") or ""),
        "uptime_seconds": int(max(0.0, time.time() - _APP_START_TIME)),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_APP_START_TIME)),
        "config": _cfg_summary_readonly(),
        "plugins": {"installed": 0, "enabled": 0},
        "tools": {"builtin": 0, "merged": 0},
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform,
                    "frozen": bool(getattr(sys, "frozen", False))},
        "threads": threading.active_count(),
    }
    try:
        import tool_template_manager as _ttm_mod
        _tm = getattr(_ttm_mod, "tool_template_manager", None)
        if _tm is not None:
            data["plugins"] = {
                "installed": len(getattr(_tm, "_plugin_templates", {}) or {}),
                "enabled": len(getattr(_tm, "_enabled_plugins", set()) or set()),
            }
    except Exception as _e:
        print(f"[Health] 统计插件数失败: {_e}")
    try:
        import tool_registry as _trh
        data["tools"]["builtin"] = len(getattr(_trh, "TOOLS", {}) or {})
    except Exception as _e:
        print(f"[Health] 统计内置工具数失败: {_e}")
    try:
        import tool_template_manager as _ttm2
        data["tools"]["merged"] = len(_ttm2.tool_template_manager.get_merged_tool_list() or [])
    except Exception as _e:
        print(f"[Health] 统计合并工具数失败: {_e}")
    return {"code": 200, "msg": "ok", "data": data}

@router.get("/api/version")
async def api_version():
    """【HEALTH-001】只读版本信息。
    版本号统一取 FastAPI 实例的 version（app = FastAPI(version=...)），与 /docs 同源，
    避免再维护一份常量导致两处版本号漂移。"""
    import api_server as _api
    return {"code": 200, "msg": "ok", "data": {
        "version": str(getattr(_api.app, "version", "") or ""),
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "frozen": bool(getattr(sys, "frozen", False)),
        "uptime_seconds": int(max(0.0, time.time() - _APP_START_TIME)),
    }}

@router.get("/api/diag/threads")
async def diag_threads():
    """诊断用:输出所有线程的调用栈（排查"任务卡住不动"）。"""
    try:
        import sys as _sys, traceback as _tb, threading as _th
        frames = _sys._current_frames()
        out = []
        for t in _th.enumerate():
            fr = frames.get(t.ident)
            stack = "".join(_tb.format_stack(fr, limit=8)) if fr else ""
            out.append({"thread": t.name, "daemon": t.daemon,
                        "stack": stack[-3000:]})
        return {"code": 200, "msg": "ok", "data": out}
    except Exception as e:
        return {"code": 500, "msg": f"线程栈获取失败:{e}", "data": None}

@router.get("/docs/user_guide")
async def view_user_guide():
    """内置页面显示使用说明文档，无需外部程序打开"""
    import api_server as _api
    file_path = os.path.join(_api.DOCS_DIR, "AI_GZT_User_Guide.md")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="使用说明文档不存在")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            md_content = f.read()
        # 简单Markdown转HTML，无需第三方库
        html_content = md_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = html_content.split("\n")
        formatted_lines = []
        for line in lines:
            if line.startswith("# "):
                formatted_lines.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                formatted_lines.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                formatted_lines.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("- "):
                formatted_lines.append(f"<p style='margin-left:20px'>• {line[2:]}</p>")
            elif line.strip() == "":
                formatted_lines.append("<br>")
            else:
                formatted_lines.append(f"<p>{line}</p>")
        body_content = "\n".join(formatted_lines)
        full_html = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI智能助手 - 使用说明</title>
    <style>
        body {{ font-family: "Microsoft Yahei", sans-serif; max-width: 900px; margin: 0 auto; padding: 30px; line-height: 1.6; color: #333; }}
        h1 {{ color: #409EFF; border-bottom: 2px solid #409EFF; padding-bottom: 10px; }}
        h2 {{ color: #303133; margin-top: 30px; }}
        h3 {{ color: #606266; }}
        p {{ margin: 10px 0; }}
        br {{ margin: 5px 0; }}
    </style>
</head>
<body>
{body_content}
</body>
</html>
        """
        return HTMLResponse(content=full_html, status_code=200)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文档失败: {str(e)}")

@router.get("/docs/third_party_licenses")
async def view_third_party_licenses():
    """内置页面显示第三方开源声明文档，无需外部程序打开"""
    import api_server as _api
    file_path = os.path.join(_api.DOCS_DIR, "THIRD_PARTY_LICENSES.md")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="第三方开源声明文档不存在")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            md_content = f.read()
        # 简单Markdown转HTML，无需第三方库
        html_content = md_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = html_content.split("\n")
        formatted_lines = []
        for line in lines:
            if line.startswith("# "):
                formatted_lines.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                formatted_lines.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                formatted_lines.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("- "):
                formatted_lines.append(f"<p style='margin-left:20px'>• {line[2:]}</p>")
            elif line.strip() == "":
                formatted_lines.append("<br>")
            else:
                formatted_lines.append(f"<p>{line}</p>")
        body_content = "\n".join(formatted_lines)
        full_html = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI智能助手 - 第三方开源声明</title>
    <style>
        body {{ font-family: "Microsoft Yahei", sans-serif; max-width: 900px; margin: 0 auto; padding: 30px; line-height: 1.6; color: #333; }}
        h1 {{ color: #67C23A; border-bottom: 2px solid #67C23A; padding-bottom: 10px; }}
        h2 {{ color: #303133; margin-top: 30px; }}
        h3 {{ color: #606266; }}
        p {{ margin: 10px 0; }}
        br {{ margin: 5px 0; }}
        pre {{ background: #f5f7fa; padding: 15px; border-radius: 4px; overflow-x: auto; }}
    </style>
</head>
<body>
{body_content}
</body>
</html>
        """
        return HTMLResponse(content=full_html, status_code=200)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文档失败: {str(e)}")

@router.get("/api/config/get")
async def get_config():
    """获取所有系统配置"""
    import api_server as _api
    return {"code": 200, "data": _api.load_config()}

class ConfigSetRequest(BaseModel):
    config: Dict[str, Any]

@router.post("/api/config/set")
async def set_config(request: ConfigSetRequest):
    """修改系统配置，download_path修改时实时同步到内置浏览器"""
    import api_server as _api
    try:
        old_config = _api.load_config()
        # 检查是否修改了下载路径
        new_download_path = request.config.get("download_path", "")
        old_download_path = old_config.get("download_path", "")
        # 记录修改前的主题主色（用于判断是否需要热更新Qt外壳样式）
        old_theme_color = old_config.get("theme_primary_color", "")
        old_config.update(request.config)
        _api.save_config(old_config)
        
        # 如果下载路径发生变化，实时通知浏览器更新，无需重启立即生效
        if new_download_path and new_download_path != old_download_path and os.path.exists(new_download_path):
            try:
                import main
                if main.browser_window:
                    # 通过QMetaObject.invokeMethod投递到UI主线程执行，避免跨线程操作Qt对象
                    from PySide6.QtCore import QMetaObject, Qt, Q_ARG
                    QMetaObject.invokeMethod(
                        main.browser_window,
                        "update_download_path",
                        Qt.QueuedConnection,
                        Q_ARG(str, new_download_path)
                    )
                    _api.add_operation_log("配置修改", f"下载路径已实时同步到浏览器: {new_download_path}")
            except Exception as e:
                print(f"⚠️ 同步下载路径到浏览器失败: {str(e)}")
                _api.add_operation_log("配置修改", f"下载路径配置已保存，但同步到浏览器失败: {str(e)}", "warning")
        
        # 如果主题主色发生变化，实时通知Qt外壳重设样式表，无需重启立即生效
        new_theme_color = request.config.get("theme_primary_color", "")
        if new_theme_color and new_theme_color != old_theme_color:
            try:
                import main
                if main.browser_window:
                    # 复用QMetaObject.invokeMethod投递到UI主线程，避免跨线程操作Qt对象
                    from PySide6.QtCore import QMetaObject, Qt, Q_ARG
                    QMetaObject.invokeMethod(
                        main.browser_window,
                        "apply_theme",
                        Qt.QueuedConnection,
                        Q_ARG(str, new_theme_color)
                    )
                    _api.add_operation_log("配置修改", f"主题主色已实时同步到外壳: {new_theme_color}")
            except Exception as e:
                print(f"⚠️ 同步主题主色到外壳失败: {str(e)}")
                _api.add_operation_log("配置修改", f"主题主色已保存，但同步到外壳失败: {str(e)}", "warning")
        
        _api.add_operation_log("配置修改", "更新系统配置")
        return {"code": 200, "msg": "配置修改成功，即时生效"}
    except Exception as e:
        _api.add_operation_log("配置修改", f"配置修改失败，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"配置修改失败: {str(e)}")

class RepositoryPathSetRequest(BaseModel):
    new_path: str
    migrate_files: bool = False # 是否迁移原有仓库文件到新路径

class RepositoryPathSetRequest(BaseModel):
    new_path: str
    migrate_files: bool = False # 是否迁移原有仓库文件到新路径

@router.post("/api/config/repository/set")
async def set_repository_path(req: RepositoryPathSetRequest):
    """设置仓库存储路径，支持可选迁移原有文件"""
    import api_server as _api
    # T-171: global REPOSITORY_PATH 已移除（经 _api.REPOSITORY_PATH 读取）
    try:
        new_path = os.path.normpath(req.new_path).replace("\\", "/")
        old_path = _api.REPOSITORY_PATH
        # 校验新路径合法性:不能在禁止目录下
        forbidden, reason = _api.is_path_forbidden(new_path)
        if forbidden:
            return {"code": 400, "msg": f"新仓库路径不合法:{reason}"}
        # 校验新路径不是程序自身目录
        if new_path.startswith(os.path.normpath(_api.BASE_DIR).replace("\\", "/") + "/") or new_path == os.path.normpath(_api.BASE_DIR).replace("\\", "/"):
            return {"code": 400, "msg": "仓库路径不能设置在AI程序自身目录下，请选择其他目录"}
        # 如果需要迁移文件且旧路径存在
        if req.migrate_files and os.path.exists(old_path) and old_path != new_path:
            import shutil
            # 自动创建新目录
            os.makedirs(new_path, exist_ok=True)
            # 复制所有文件到新路径
            for item in os.listdir(old_path):
                s = os.path.join(old_path, item)
                d = os.path.join(new_path, item)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)
            _api.add_operation_log("仓库配置", f"✅ 仓库路径从{old_path}迁移到{new_path}，所有文件已复制完成")
        # 更新配置
        config = _api.load_config()
        config["repository_path"] = new_path
        _api.save_config(config)
        # PERF-003:统一广播仓库路径变更（修复原实现"只声明 global 却未赋值"缺陷）
        # 广播对象:api_server 自身 + project_manual_manager + auto_sync_monitor + isolation_manager 上下文重注入
        _api.apply_repository_path_change(new_path)
        # 重新初始化白名单（新仓库路径自动加入白名单）
        _api.init_whitelist_paths()
        # 重新构建RAG索引（异步执行）
        import asyncio
        asyncio.create_task(_api._run_rag(_api.rag_manager.build_full_index))
        _api.add_operation_log("仓库配置", f"✅ 仓库路径已更新为:{new_path}")
        _api.broadcast_file_change()
        return {"code": 200, "msg": f"仓库路径设置成功，当前路径:{new_path}", "data": {"repository_path": new_path}}
    except Exception as e:
        _api.add_operation_log("仓库配置", f"❌ 设置仓库路径失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"设置仓库路径失败: {str(e)}")

class ForbiddenPathAddRequest(BaseModel):
    path: str

@router.post("/api/config/forbidden/add")
async def add_forbidden_path(req: ForbiddenPathAddRequest):
    """添加禁止操作路径"""
    import api_server as _api
    try:
        add_path = os.path.normpath(req.path).replace("\\", "/")
        # 校验路径不能是白名单内路径
        for allowed in _api.GLOBAL_WHITELIST_PATHS:
            if add_path == allowed or add_path.startswith(allowed + "/"):
                return {"code": 400, "msg": f"路径【{add_path}】属于系统核心运行路径，禁止加入禁止列表"}
        config = _api.load_config()
        forbidden_list = config.get("forbidden_paths", [])
        # 去重
        norm_list = [os.path.normpath(p).replace("\\", "/") for p in forbidden_list]
        if add_path in norm_list:
            return {"code": 400, "msg": "该路径已在禁止列表中"}
        forbidden_list.append(add_path)
        config["forbidden_paths"] = forbidden_list
        _api.save_config(config)
        _api.add_operation_log("安全配置", f"✅ 添加禁止路径：{add_path}")
        return {"code": 200, "msg": "禁止路径添加成功", "data": {"forbidden_paths": forbidden_list}}
    except Exception as e:
        _api.add_operation_log("安全配置", f"❌ 添加禁止路径失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"添加禁止路径失败: {str(e)}")

class ForbiddenPathDeleteRequest(BaseModel):
    path: str

@router.post("/api/config/forbidden/delete")
async def delete_forbidden_path(req: ForbiddenPathDeleteRequest):
    """删除禁止操作路径"""
    import api_server as _api
    try:
        del_path = os.path.normpath(req.path).replace("\\", "/")
        config = _api.load_config()
        forbidden_list = config.get("forbidden_paths", [])
        # 标准化后匹配删除
        new_list = []
        for p in forbidden_list:
            if os.path.normpath(p).replace("\\", "/") != del_path:
                new_list.append(p)
        if len(new_list) == len(forbidden_list):
            return {"code": 400, "msg": "该路径不在禁止列表中"}
        config["forbidden_paths"] = new_list
        _api.save_config(config)
        _api.add_operation_log("安全配置", f"✅ 删除禁止路径：{del_path}")
        return {"code": 200, "msg": "禁止路径删除成功", "data": {"forbidden_paths": new_list}}
    except Exception as e:
        _api.add_operation_log("安全配置", f"❌ 删除禁止路径失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除禁止路径失败: {str(e)}")

@router.get("/api/config/system_prompt")
async def get_system_prompt():
    import api_server as _api
    with open(_api.SYSTEM_PROMPT_CONFIG, "r", encoding="utf-8") as f:
        config = json.load(f)
    return {"code": 200, "data": config["default_prompt"]}

@router.post("/api/config/system_prompt")
async def update_system_prompt(request: Request):
    import api_server as _api
    data = await request.json()
    new_prompt = data.get("prompt", "").strip()
    if not new_prompt:
        return {"code": 400, "msg": "提示词不能为空"}
    with open(_api.SYSTEM_PROMPT_CONFIG, "w", encoding="utf-8") as f:
        json.dump({"default_prompt": new_prompt}, f, ensure_ascii=False, indent=2)
    _api.add_operation_log("配置修改", "更新全局系统提示词")
    return {"code": 200, "msg": "✅ 全局系统提示词修改成功，下次对话自动生效"}

