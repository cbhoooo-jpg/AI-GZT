# -*- coding: utf-8 -*-
"""T-179 api_tools 域路由（tools 3 / recipes 3 / mcp 4 / browser 1 / screenshot 1 / utils 2），从 api_server.py 拆出。
共享符号在函数内 import api_server as _api 读；不改业务逻辑与返回结构。"""
import asyncio
import json
import os
import re
import sys
import time
import platform
import traceback
from datetime import datetime
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Any, Dict, List

router = APIRouter()

class ToolDownloadRequest(BaseModel):
    name: str = ""

class MCPServersPayload(BaseModel):
    servers: List[dict]

class BrowserOpenRequest(BaseModel):
    url: str = "https://www.bing.com"

class ChineseToPinyinRequest(BaseModel):
    text: str

class SelectPathRequest(BaseModel):
    select_dir: bool = False # 是否选择文件夹，false为选择文件

def _tool_status_one(name: str, item: Dict[str, Any]) -> Dict[str, Any]:
    """单个工具的就绪/进度状态（只读文件系统；任何异常降级为未安装，绝不抛）"""
    import api_server as _api  # noqa: E402
    target_dir = _api._tools_target_dir(name)
    mode = str(item.get("mode") or "").strip().lower()
    expected = int(item.get("expected_size") or 0)
    targets: List[str] = []
    try:
        if mode == "archive":
            for m in (item.get("members") or []):
                targets.append(os.path.join(target_dir, str(m.get("dest") or "")))
        else:
            targets.append(os.path.join(target_dir, str(item.get("filename") or "")))
    except Exception:
        targets = []

    installed = bool(targets)
    for p in targets:
        try:
            if not (os.path.isfile(p) and os.path.getsize(p) > 0):
                installed = False
                break
        except Exception:
            installed = False
            break

    # 探测兜底（PACK-SLIM-001 阶段 F-1）:
    # 为何需要:target_dir 只是「下载落盘目录」，而真实文件可能位于 find_ffmpeg 的其它候选
    #   （旧版本包把 bin 打进 _internal、或用户手动放到 EXE 同级 bin）。仅按 target_dir 直查会误判「未下载」。
    # 做法:复用 media_reader.find_ffmpeg 的 5 级探测做二次确认，全部成员都命中才算已安装，
    #   并把真实目录回填到 target_dir / files，保证页面显示的路径与实际位置一致。
    # 注意:本兜底只做「存在性确认」，不做执行校验，不引入任何外部命令调用（检测接口必须只读且轻量）。
    if not installed and mode == "archive" and targets:
        try:
            import media_reader as _mr
            _found_dir = ""
            for _p in targets:
                _stem = os.path.splitext(os.path.basename(_p))[0]
                if not _stem:
                    _found_dir = ""
                    break
                _hit = _mr.find_ffmpeg(_stem)
                if not _hit:
                    _found_dir = ""
                    break
                if not _found_dir:
                    _found_dir = os.path.dirname(_hit)
            if _found_dir:
                installed = True
                target_dir = _found_dir
                targets = [os.path.join(_found_dir, os.path.basename(x)) for x in targets]
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _api._exc_trace("opt_import", _e)

    downloaded = 0
    if installed:
        downloaded = expected if expected > 0 else 0
    else:
        # 未完成:统计临时包 .part 字节（archive 为 _tmp_<name>.zip.part；file 为 <filename>.part）
        if mode == "archive":
            _part_names = ["_tmp_%s.zip.part" % name]
        else:
            _part_names = [str(item.get("filename") or "") + ".part"]
        for pn in _part_names:
            pp = os.path.join(target_dir, pn)
            try:
                if os.path.isfile(pp):
                    downloaded = max(downloaded, os.path.getsize(pp))
            except Exception as _e:
                _api._exc_trace("tool_status_filesize", _e)

    total_bytes = expected if expected > 0 else 0
    if total_bytes > 0:
        progress_percent = round(min(100.0, max(0.0, downloaded * 100.0 / total_bytes)), 2)
    else:
        progress_percent = 100.0 if installed else 0.0
    downloading = (not installed) and downloaded > 0
    if installed:
        message = "已就位"
    elif downloading:
        message = "下载中（%s MB）" % round(downloaded / 1048576.0, 1)
    else:
        message = "未下载"
    return {
        "name": name,
        "mode": mode,
        "installed": installed,
        "target_dir": target_dir,
        "files": targets,
        "expected_size": expected,
        "downloaded_bytes": downloaded,
        "total_bytes": total_bytes,
        "progress_percent": progress_percent,
        "downloading": downloading,
        "message": message,
    }

def _tool_download_bg(name: str) -> None:
    """后台线程池里真正执行下载（异常必须内部兜住，否则 task 异常无人回收）"""
    import api_server as _api  # noqa: E402
    try:
        import download_manager as _dm
        item = (_dm.TOOL_MANIFESTS or {}).get(name)
        if not isinstance(item, dict):
            _api.add_operation_log("工具下载", "%s:清单中不存在该工具" % name, "error")
            return
        r = _dm.download_item(item, _api._tools_target_dir(name))
        _ok = bool(r.get("ok"))
        _msg = r.get("message") or ("下载完成" if _ok else "下载失败")
        _api.add_operation_log("工具下载", "%s:%s" % (name, _msg), "info" if _ok else "warning")
    except Exception as e:
        _api.add_operation_log("工具下载", "%s:下载异常 %s" % (name, str(e)), "error")

def select_path_dialog(select_dir: bool = False) -> str:
    """系统原生文件/文件夹选择框（Win32 公共对话框，不依赖 Tcl/Tk，可在 API 线程调用）。"""
    import api_server as _api  # noqa: E402
    try:
        import ctypes
        import ctypes.wintypes as wt
        from ctypes import wintypes

        ole32 = ctypes.windll.ole32
        try:
            ole32.OleInitialize(None)
        except Exception as _e:
            _api._exc_trace("ole_init", _e)

        class BROWSEINFOW(ctypes.Structure):
            _fields_ = [
                ("hwndOwner", wintypes.HWND), ("pidlRoot", ctypes.c_void_p),
                ("pszDisplayName", wintypes.LPWSTR), ("lpszTitle", wintypes.LPCWSTR),
                ("ulFlags", wintypes.UINT), ("lpfn", ctypes.c_void_p),
                ("lParam", wintypes.LPARAM), ("iImage", ctypes.c_int),
            ]

        class OPENFILENAMEW(ctypes.Structure):
            _fields_ = [
                ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
                ("hInstance", ctypes.c_void_p), ("lpstrFilter", wintypes.LPCWSTR),
                ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
                ("nFilterIndex", wintypes.DWORD), ("lpstrFile", wintypes.LPWSTR),
                ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR),
                ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
                ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
                ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
                ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
                ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
                ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD),
                ("FlagsEx", wintypes.DWORD),
            ]

        if select_dir:
            name_buf = ctypes.create_unicode_buffer(260)
            bi = BROWSEINFOW()
            bi.hwndOwner = 0
            bi.pszDisplayName = name_buf
            bi.lpszTitle = "选择要禁止操作的文件夹"
            bi.ulFlags = 0x00000001 | 0x00000040
            pidl = ctypes.windll.shell32.SHBrowseForFolderW(ctypes.byref(bi))
            if not pidl:
                return ""
            out_buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetPathFromIDListW(ctypes.c_void_p(pidl), out_buf)
            try:
                ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(pidl))
            except Exception as _e:
                _api._exc_trace("com_mem_free", _e)
            path = out_buf.value
        else:
            buf = ctypes.create_unicode_buffer(1024)
            ofn = OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
            ofn.hwndOwner = 0
            ofn.lpstrFile = buf
            ofn.nMaxFile = 1024
            ofn.lpstrTitle = "选择要禁止操作的文件"
            ofn.Flags = 0x00080000 | 0x00001000 | 0x00000008  # FILEMUSTEXIST|PATHMUSTEXIST|NOCHANGEDIR
            ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
            path = buf.value if ok else ""
        return os.path.normpath(path) if path else ""
    except Exception as e:
        print(f"文件选择对话框调用失败（可能无图形界面）:{str(e)}")
        return ""

@router.get("/api/tools/status")
async def tools_status():
    """查询全部按需下载工具的就绪状态与进度（只读轮询接口，不写操作日志）"""
    import api_server as _api  # noqa: E402
    try:
        import download_manager as _dm
        items = []
        for _name, _item in (_dm.TOOL_MANIFESTS or {}).items():
            try:
                items.append(_tool_status_one(_name, _item))
            except Exception as _e:
                items.append({"name": _name, "installed": False,
                              "downloading": False, "progress_percent": 0.0,
                              "message": "状态查询异常:%s" % _e})
        return {"code": 200, "msg": "ok", "data": {"tools": items}}
    except Exception as e:
        return {"code": 500, "msg": "工具状态查询失败: %s" % str(e), "data": None}

@router.post("/api/tools/download")
async def tools_download(req: ToolDownloadRequest):
    """触发按需下载:丢线程池后立即返回「已开始」，进度由 /api/tools/status 轮询"""
    import api_server as _api  # noqa: E402
    _name = str(req.name or "").strip()
    try:
        import download_manager as _dm
        _manifests = _dm.TOOL_MANIFESTS or {}
        if _name not in _manifests:
            return {"code": 400,
                    "msg": "未知工具:%s（仅支持 %s）" % (_name or "(空)", "/".join(_manifests.keys())),
                    "data": None}
        # 已就位就不重复下（114MB 外网包重复下载毫无意义）
        _st = _tool_status_one(_name, _manifests[_name])
        if _st.get("installed"):
            return {"code": 200, "msg": "%s:已就位，无需重复下载" % _name, "data": _st}
        # create_task 而非 await:await 会把请求挂到整包下载完（114MB 可能几十分钟）
        # 【FRONTEND-PERF-002 阶段一】按方案要求迁到 RAG 专用线程池:
        # 本函数只调 download_manager（不碰 rag_manager 内部状态），迁移的目的是它下载 114MB 外网包
        # 可能持续数十分钟，占着 asyncio 默认池 1 个槽位不放，会挤占阶段一 to_thread 的可用槽。
        # 走 _run_rag 后与 RAG 写任务共处独立池（max_workers=2），默认池彻底腾空。
        asyncio.create_task(_api._run_rag(_tool_download_bg, _name))
        _api.add_operation_log("工具下载", "%s:开始下载" % _name, "info")
        # 阶段 D 建议 1 修复:create_task 只是把任务投递给线程池，此刻后台线程尚未创建 .part，
        # 若直接返回上面取到的 _st，downloading 仍为 False、progress_percent 为 0，
        # 与 msg「已开始下载」语义错位 → 前端点「下载」第一帧显示「未下载」= 体感「点了没反应」。
        # 故这里显式构造「已开始」态返回（进度 0），真实进度随后由 /api/tools/status 轮询刷新。
        _started = dict(_st)
        _started["downloading"] = True
        _started["progress_percent"] = 0
        _started["message"] = "%s:已开始下载" % _name
        return {"code": 200,
                "msg": "%s:已开始下载，请轮询 /api/tools/status 查看进度" % _name,
                "data": _started}
    except Exception as e:
        _api.add_operation_log("工具下载", "%s:触发下载异常 %s" % (_name, str(e)), "error")
        return {"code": 500, "msg": "触发下载异常: %s" % str(e), "data": None}

@router.get("/api/mcp/servers")
async def mcp_servers_get():
    try:
        import api_server as _api  # noqa: E402
        import mcp_store
        return {"code": 200, "data": mcp_store.load()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 MCP 配置失败: {e}")

@router.post("/api/mcp/servers")
async def mcp_servers_save(payload: MCPServersPayload):
    try:
        import api_server as _api  # noqa: E402
        import mcp_store
        mcp_store.save(payload.servers or [])
        import mcp_client as _mc
        _mc.refresh()
        return {"code": 200, "msg": "MCP 配置已保存"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存 MCP 配置失败: {e}")

@router.get("/api/mcp/servers_detail")
async def mcp_servers_detail():
    """【FIX-PLUGINPAGE-TABS-001】MCP 服务列表 + 每个服务已发现的工具数。
    工具数取自 mcp_client 的 TTL 缓存（list_tools_fast 不阻塞事件循环）；
    缓存尚未建立时 tool_count 为 0，界面提示"刷新"后重新统计。"""
    import api_server as _api  # noqa: E402
    try:
        import mcp_store
        import mcp_client as _mc
        servers = mcp_store.load() or []
        counts = {}
        try:
            for t in _mc.list_tools_fast() or []:
                sv = str(t.get("server") or "")
                if sv:
                    counts[sv] = counts.get(sv, 0) + 1
        except Exception:
            counts = {}
        data = []
        for s in servers:
            if not isinstance(s, dict):
                continue
            item = dict(s)
            item["tool_count"] = int(counts.get(str(s.get("name") or ""), 0))
            data.append(item)
        return {"code": 200, "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 MCP 配置失败: {e}")

@router.post("/api/mcp/test")
async def mcp_test(payload: dict):
    try:
        import api_server as _api  # noqa: E402
        import mcp_client as _mc
        names = _mc.test_server(payload or {})
        return {"code": 200, "data": names}
    except Exception as e:
        return {"code": 500, "msg": f"连接失败: {e}"}

@router.get("/api/recipes/list")
async def recipes_list():
    try:
        import api_server as _api  # noqa: E402
        import tool_recipes as _tr
        return {"code": 200, "data": _tr.load()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取配方失败: {e}")

@router.post("/api/recipes/enable")
async def recipes_enable(payload: dict):
    try:
        import api_server as _api  # noqa: E402
        import tool_recipes as _tr
        return {"code": 200, "msg": _tr.set_enabled(str(payload.get("name") or ""),
                                                    bool(payload.get("enabled")))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"操作失败: {e}")

@router.post("/api/recipes/delete")
async def recipes_delete(payload: dict):
    try:
        import api_server as _api  # noqa: E402
        import tool_recipes as _tr
        name = str(payload.get("name") or "")
        rs = [r for r in _tr.load() if str(r.get("name")) != name]
        _tr.save(rs)
        return {"code": 200, "msg": f"已删除配方: {name}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除失败: {e}")

@router.get("/api/tools/list")
async def list_tools():
    """返回工具清单（按分组），供模型配置页勾选。"""
    import api_server as _api  # noqa: E402
    try:
        import tool_registry as _tr
        data = [{"name": n, "group": t["group"], "desc": t["desc"]}
                for n, t in _tr.TOOLS.items()]
        return {"code": 200, "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取工具清单失败: {e}")

@router.post("/api/browser/open")
async def open_browser(request: BrowserOpenRequest):
    """启动内置浏览器并打开指定URL"""
    import api_server as _api  # noqa: E402
    from main import browser_window
    browser_window.load_url(request.url)
    browser_window.show()
    return {"code": 200, "msg": "浏览器已启动"}

@router.post("/api/screenshot/trigger")
async def trigger_screenshot():
    """触发全局系统级截图，返回上传后的附件信息"""
    import api_server as _api  # noqa: E402
    try:
        # 截图选区使用 Tk：必须调度回 GUI 主线程执行，禁止在 API 工作线程直接创建 Tk
        _ui = None
        try:
            import sys as _sys_s
            _main_mod = _sys_s.modules.get("main") or _sys_s.modules.get("__main__")
            _ui = getattr(_main_mod, "ui_invoker", None)
        except Exception:
            _ui = None
        if _ui is None:
            return {"code": 500, "msg": "❌ 截图界面尚未就绪，请等待主窗口加载完成后重试"}
        img = await asyncio.to_thread(_ui.call, _api.qt_capture_selection)
        if not img:
            return {"code": 400, "msg": "❌ 用户取消了截图"}
        
        # 保存到临时文件并走现有上传逻辑
        file_name = f"截图_{int(time.time())}.png"
        temp_path = os.path.join(_api.UPLOAD_ROOT, file_name)
        img.save(temp_path, format="PNG", quality=95)
        
        # 截图后清理超量旧文件（保留最新 100 个）
        _api._cleanup_upload_dir()
        
        # 构造和上传接口一致的返回结构
        access_url = f"/upload/{file_name}"
        file_size = os.path.getsize(temp_path)
        return {
            "code": 200,
            "msg": "✅ 截图成功",
            "data": {
                "url": access_url,
                "file_type": "image",
                "original_name": file_name,
                "ext": "png",
                "size": file_size,
                "local_path": temp_path
            }
        }
    except Exception as e:
        return {"code": 500, "msg": f"❌ 截图失败：{str(e)}"}

@router.post("/api/utils/chinese_to_pinyin")
async def chinese_to_pinyin(req: ChineseToPinyinRequest):
    """中文转拼音，返回全小写、下划线连接的合规ID格式"""
    import api_server as _api  # noqa: E402
    if not req.text.strip():
        return {"code": 200, "data": ""}
    # 转拼音，不带声调
    pinyin_list = _api.pinyin(req.text, style=_api.Style.NORMAL, errors='default')
    # 拼合为字符串
    pinyin_str = '_'.join([item[0] for item in pinyin_list])
    # 过滤非法字符，替换为下划线，合并连续下划线
    result = re.sub(r'[^a-z0-9_]', '_', pinyin_str.lower())
    result = re.sub(r'_+', '_', result).strip('_')
    return {"code": 200, "data": result}

@router.post("/api/utils/select_path")
async def select_path(req: SelectPathRequest):
    """调用系统原生选择框选择文件/文件夹，返回绝对路径，无图形界面环境可手动输入路径"""
    import api_server as _api  # noqa: E402
    try:
        path = await asyncio.to_thread(select_path_dialog, req.select_dir)
        if not path:
            return {"code": 200, "data": "", "msg": "用户取消选择或无图形界面"}
        return {"code": 200, "data": path, "msg": "选择成功"}
    except Exception as e:
        return {"code": 500, "msg": f"打开选择框失败:{str(e)}"}
