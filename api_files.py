# -*- coding: utf-8 -*-
"""T-180 api_files 域路由（file 13 / isolation 3 / repo 1），从 api_server.py 拆出。
共享符号（配置/全局态/工具函数）留在 api_server.py，运行期按属性读取（_api.xxx），
不做值快照，避免全局态变化后读到旧值；不改业务逻辑、路由路径与返回结构。"""
import asyncio
import json
import mimetypes
import os
import platform
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sse_starlette import EventSourceResponse
from pydantic import BaseModel

router = APIRouter()

import api_server as _api  # noqa: E402

@router.get("/api/file/change/sse")
async def file_change_sse(request: Request):
    """文件变动SSE推送接口，前端监听实现自动刷新"""
    # 【FIX-SSE-DISCONNECT-001·B】request 由 FastAPI 自动注入，前端调用方式零影响
    import asyncio
    queue = asyncio.Queue()
    _api.FILE_CHANGE_CONNECTIONS.add(queue)
    
    async def event_generator():
        try:
            while True:
                # 【FIX-SSE-DISCONNECT-001·B】主动断连检测，前端断开立即退出
                if await request.is_disconnected():
                    return
                try:
                    # 【FIX-SSE-DISCONNECT-001·B】15 秒无文件变动即下发心跳，避免长空闲被判死连接
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    # 心跳超时:下发心跳包后 continue（严禁 break，否则该接口 15 秒必断）
                    yield 'data: {"type": "heartbeat"}\n\n'
                    continue
                json_str = json.dumps(data, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                yield f"data: {json_str}\n\n"
        except asyncio.CancelledError:
            # 正常取消，忽略
            pass
        except Exception as e:
            # 【FIX-SSE-DISCONNECT-001·C】客户端断连的协议级异常兜底（类名/模块名白名单）
            _ename = type(e).__name__
            _emod = type(e).__module__ or ""
            if _ename in ("LocalProtocolError", "ConnectionClosed", "ClientDisconnected", "ClientDisconnect") \
                    or _emod.startswith("h11") or _emod.startswith("uvicorn"):
                return
            # 非断连类真错误:打印上下文后上抛，绝不静默吞掉
            print(f"⚠️ 文件变动SSE连接异常断开，错误: {str(e)}")
            raise
        finally:
            # 无论正常还是异常，都清理连接，避免残留无效队列导致内存泄漏
            if queue in _api.FILE_CHANGE_CONNECTIONS:
                _api.FILE_CHANGE_CONNECTIONS.remove(queue)
    
    return EventSourceResponse(event_generator(), media_type="text/event-stream")

# -------------------------- 文件操作接口 --------------------------
@router.get("/api/file/list")
async def get_file_list(path: str = ""):
    """获取仓库目录结构"""
    # 【SEC-02】path 为空 = 仓库根；其余必须落在仓库内（防止 .. 列举系统目录）
    target_path = (_api.safe_repo_path(path, operation="read", must_exist=True)
                   if str(path or "").strip() else os.path.realpath(_api.REPOSITORY_PATH))
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="路径不存在")
    if not os.path.isdir(target_path):
        raise HTTPException(status_code=400, detail="路径不是文件夹")
    
    file_list = []
    for item in os.listdir(target_path):
        item_path = os.path.join(target_path, item)
        is_dir = os.path.isdir(item_path)
        stat = os.stat(item_path)
        # 文件树"只标记不过滤":被隔离条目照常返回，前端淡显+标注"已隔离"，
        # 保证用户仍可右键解除隔离（若此处直接隐藏会形成"无法解除"的死锁）
        file_list.append({
            "name": item,
            "path": os.path.relpath(item_path, _api.REPOSITORY_PATH).replace("\\", "/"),
            "is_dir": is_dir,
            "size": stat.st_size if not is_dir else 0,
            "modify_time": stat.st_mtime,
            "is_isolated": _api.file_filter_config.is_isolated_path(item_path)
        })
    sorted_list = sorted(file_list, key=lambda x: (-x["is_dir"], x["name"]))
    # 自动建议:条目数超过阈值时提示"建议隔离"（阈值统一来自 isolation_config.json，前端不硬编码）
    _iso_cfg = _api.isolation_manager.list_paths()
    return {
        "code": 200,
        "data": sorted_list,
        "suggest_threshold": _iso_cfg.get("suggest_threshold", 300),
        "suggest_isolation": _api.isolation_manager.check_suggest(len(sorted_list))
    }


class IsolationPathReq(BaseModel):
    """项目信息隔离接口请求体:统一承载单条路径"""
    path: str = ""


def _trigger_manual_resync(trigger_path: str = ""):
    """隔离清单变更后立即触发一次当前项目手册同步

    作用:让手册第二/三章中"已被隔离路径"的原有条目在本次变更后立刻消失，
    而不是等到下一次文件事件才消失（无内容变化时内部短路，不会产生冗余写盘）。
    参数 trigger_path:被隔离/解除隔离的相对路径，用于反推目标项目根定位手册；
    为空时回退到当前选中项目，保证既有无参调用点行为不变。
    """
    try:
        manual_file = ""
        project_root = ""
        # 优先:从被隔离路径反推项目根定位手册（与 /api/file/write 同款反推逻辑，不依赖 _api.CURRENT_PROJECT）
        if trigger_path:
            candidate = os.path.normpath(os.path.join(_api.REPOSITORY_PATH, trigger_path))
            current_dir = candidate if os.path.isdir(candidate) else os.path.dirname(candidate)
            repo_root = os.path.normpath(_api.REPOSITORY_PATH)
            while current_dir.startswith(repo_root):
                manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                if manual_files:
                    project_root = current_dir
                    manual_file = manual_files[0]
                    break
                parent_dir = os.path.dirname(current_dir)
                if parent_dir == current_dir:
                    break
                current_dir = parent_dir
        # 回退:按当前选中项目定位手册（兼容无参调用）
        if not manual_file:
            project_root = (_api.CURRENT_PROJECT or {}).get("project_root") or ""
            if project_root and os.path.isdir(project_root):
                for name in os.listdir(project_root):
                    if name.endswith("项目手册.md"):
                        manual_file = name
                        break
        if not project_root or not manual_file:
            return
        # 懒加载手册管理器，避免模块级循环依赖
        from _api.project_manual_manager import ProjectManualManager
        manual_rel = os.path.relpath(
            os.path.join(project_root, manual_file), _api.REPOSITORY_PATH
        ).replace("\\", "/")
        ProjectManualManager().update_manual_detail_table(manual_rel)
        _api.add_operation_log("文件操作", "✅ 隔离清单变更后已同步项目手册")
        # 主动广播文件变动，让前端及时重载当前预览（与文件写入端点口径一致）
        _api.broadcast_file_change()
    except Exception as e:
        print(f"⚠️ 隔离清单变更后同步手册失败:{str(e)}")


@router.get("/api/isolation/list")
async def get_isolation_list():
    """查询当前"项目信息隔离"清单、阈值与启用状态（供文件仓库页面加载时渲染）"""
    data = _api.isolation_manager.list_paths()
    data["repository_path"] = _api.REPOSITORY_PATH.replace("\\", "/")
    return {"code": 200, "data": data}


@router.post("/api/isolation/add")
async def add_isolation(req: IsolationPathReq):
    """把指定路径加入"项目信息隔离"清单（目录则整棵子树由前缀匹配自动命中）

    加入后:该路径及其全部子孙不再进入 AI 上下文/项目手册第二三章/RAG索引。
    """
    rel_path = (req.path or "").strip()
    if not rel_path:
        raise HTTPException(status_code=400, detail="路径不能为空")
    # 边界保护:禁止隔离仓库根目录（会导致手册二/三章被清空）
    _root_norm = os.path.normpath(_api.REPOSITORY_PATH).replace("\\", "/").lower()
    _target_norm = os.path.normpath(os.path.join(_api.REPOSITORY_PATH, rel_path)).replace("\\", "/").lower()
    if _target_norm == _root_norm:
        raise HTTPException(status_code=400, detail="不允许隔离仓库根目录")
    data = _api.isolation_manager.add_path(rel_path)
    _api.add_operation_log("文件操作", f"✅ 已加入项目信息隔离:{rel_path}")
    # P0-2 同源补丁:手册同步内部含 AST 全扫，改线程池执行，避免阻塞事件循环
    await asyncio.to_thread(_trigger_manual_resync, rel_path)
    # 顺序铁律:先刷手册（上一行）→ 再重建 file_list，确保 AI 上下文实时不含被隔离文件
    _api.update_current_project_file_list()
    return {"code": 200, "data": data, "msg": "已加入项目信息隔离"}


@router.post("/api/isolation/remove")
async def remove_isolation(req: IsolationPathReq):
    """解除"项目信息隔离"（同时清理该路径下的全部子路径，避免残留悬挂项）"""
    rel_path = (req.path or "").strip()
    if not rel_path:
        raise HTTPException(status_code=400, detail="路径不能为空")
    data = _api.isolation_manager.remove_path(rel_path)
    _api.add_operation_log("文件操作", f"✅ 已解除项目信息隔离:{rel_path}")
    # P0-2 同源补丁:手册同步内部含 AST 全扫，改线程池执行，避免阻塞事件循环
    await asyncio.to_thread(_trigger_manual_resync, rel_path)
    # 顺序铁律:先刷手册（上一行）→ 再重建 file_list，确保 AI 上下文实时不含被隔离文件
    _api.update_current_project_file_list()
    return {"code": 200, "data": data, "msg": "已解除项目信息隔离"}

@router.get("/api/file/read")
async def read_file(path: str, start_line: int = None, end_line: int = None, show_line_num: bool = False):
    """读取文件内容，支持按行范围读取，show_line_num=true时返回带行号的内容（仅AI定位用）"""
    # 【SEC-02】强制路径包含性校验:只允许仓库内相对路径
    file_path = _api.safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能读取文件夹")
    
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        total_lines = len(lines)
        # 处理行范围参数
        if start_line is not None and end_line is not None:
            start_idx = max(0, start_line - 1)
            end_idx = min(total_lines, end_line)
            lines = lines[start_idx:end_idx]
        # 根据参数决定是否返回带行号的内容
        if show_line_num:
            # AI场景：返回带行号的内容用于定位
            content = ""
            current_line_num = start_line if start_line else 1
            for line in lines:
                content += f"[{current_line_num}] {line}"
                current_line_num += 1
        else:
            # 前端/正常场景：返回纯原始内容，无行号
            content = "".join(lines)
        return {"code": 200, "data": content, "total_lines": total_lines, "path": path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文件失败: {str(e)}")
@router.get("/api/file/preview")
async def preview_file(path: str):
    """文件预览接口，自动识别MIME类型，支持Range分片加载，大文件秒开"""
    # 【SEC-02/SEC-03】原实现优先 os.path.join(_api.BASE_DIR, path)，使
    #   GET /api/file/preview?path=config.json 可直接下载含 TOS AK/SK / api_key 的配置文件。
    #   现改为:程序目录只放行显式白名单资源，其余一律按仓库内相对路径做包含性校验。
    file_path = None
    if path in _api._PREVIEW_PROGRAM_ASSETS:
        _candidate = os.path.join(_api.BASE_DIR, path)
        if os.path.exists(_candidate):
            file_path = _candidate
    if not file_path:
        file_path = _api.safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    # 自动识别文件MIME类型
    mime_type, _ = mimetypes.guess_type(file_path)
    media_type = mime_type if mime_type else "application/octet-stream"
    # 开启Range分片支持，添加缓存头，大文件秒开
    return FileResponse(
        file_path, 
        media_type=media_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "public, max-age=3600"
        }
    )
@router.get("/api/file/open_external")
async def open_file_external(path: str):
    """调用系统默认程序打开文件，无默认关联程序时自动弹出系统选择打开方式对话框"""
    import subprocess
    file_path = None
    # 【SEC-02/SEC-03】原实现优先取 _api.BASE_DIR（可打开 config.json 等敏感文件）。
    # 现改为:程序目录只放行白名单资源；其余按仓库内相对路径解析（含包含性校验）。
    if path in _api._PREVIEW_PROGRAM_ASSETS:
        _candidate = os.path.join(_api.BASE_DIR, path)
        if os.path.exists(_candidate):
            file_path = _candidate
    if not file_path:
        try:
            file_path = _api.safe_repo_path(path, operation="read", must_exist=True)
        except HTTPException:
            # 兼容插件生成到「上传文件夹」的文件（独立根，按 basename 收敛，防目录穿越）
            _upload_candidate = os.path.realpath(os.path.join(_api.UPLOAD_ROOT, os.path.basename(str(path or ""))))
            if os.path.exists(_upload_candidate):
                file_path = _upload_candidate
            else:
                raise
    
    # 基础校验
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能打开文件夹，仅支持文件")
    
    # 安全校验:只读打开操作走分级拦截规则，非可执行文件自动放行
    forbidden, reason = _api.is_path_forbidden(file_path, operation_type="read")
    if forbidden:
        _api.add_file_operation_log("open_external", path, "fail", reason)
        raise HTTPException(status_code=403, detail=reason)
    
    try:
        system = platform.system()
        if system == "Windows":
            # Windows系统:os.startfile会自动调用默认关联程序，无关联时弹出选择打开方式对话框
            os.startfile(file_path)
        elif system == "Darwin":
            # macOS系统:调用open命令
            subprocess.run(["open", file_path], check=True, capture_output=True, timeout=5)
        else:
            # Linux系统:调用xdg-open命令
            subprocess.run(["xdg-open", file_path], check=True, capture_output=True, timeout=5)
        
        _api.add_file_operation_log("open_external", path, "success", f"外部打开成功，路径:{file_path}")
        return {"code": 200, "msg": "已调用系统程序打开文件", "file_path": file_path}
    except subprocess.TimeoutExpired:
        err_msg = "打开文件超时，请重试"
        _api.add_file_operation_log("open_external", path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)
    except Exception as e:
        err_msg = f"打开文件失败: {str(e)}"
        _api.add_file_operation_log("open_external", path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)
@router.get("/api/file/open_repository")
async def open_repository_folder():
    """用系统资源管理器打开仓库根目录"""
    import subprocess
    repo_path = _api.REPOSITORY_PATH
    if not repo_path or not os.path.exists(repo_path):
        raise HTTPException(status_code=404, detail="仓库目录不存在")
    try:
        system = platform.system()
        if system == "Windows":
            os.startfile(repo_path)
        elif system == "Darwin":
            subprocess.run(["open", repo_path], check=True, capture_output=True, timeout=5)
        else:
            subprocess.run(["xdg-open", repo_path], check=True, capture_output=True, timeout=5)
        _api.add_file_operation_log("open_repository", repo_path, "success", f"打开仓库目录成功，路径:{repo_path}")
        return {"code": 200, "msg": "已用资源管理器打开仓库目录", "repo_path": repo_path}
    except Exception as e:
        err_msg = f"打开仓库目录失败: {str(e)}"
        _api.add_file_operation_log("open_repository", repo_path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)

@router.get("/api/file/hex_read")
async def read_file_hex(path: str, offset: int = 0, limit: int = 1024*16):
    """读取二进制文件的十六进制格式内容，默认读取前16KB内容，支持偏移分页"""
    # 【SEC-02】强制路径包含性校验
    file_path = _api.safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能读取文件夹")
    
    try:
        with open(file_path, "rb") as f:
            f.seek(offset)
            content = f.read(limit)
            total_size = os.path.getsize(file_path)
            
            # 转换为十六进制视图格式
            hex_lines = []
            ascii_lines = []
            line = []
            ascii_line = []
            for i, b in enumerate(content):
                line.append(f"{b:02x}")
                # 转换为可显示的ASCII字符，不可见字符用.代替
                ascii_line.append(chr(b) if 32 <= b <= 126 else '.')
                if (i + 1) % 16 == 0:
                    hex_lines.append(" ".join(line))
                    ascii_lines.append("".join(ascii_line))
                    line = []
                    ascii_line = []
            if line:
                # 补全最后一行空格对齐
                hex_lines.append(" ".join(line).ljust(16*3 -1))
                ascii_lines.append("".join(ascii_line))
            
            return {
                "code": 200,
                "data": {
                    "hex_lines": hex_lines,
                    "ascii_lines": ascii_lines,
                    "offset": offset,
                    "total_size": total_size,
                    "read_size": len(content)
                }
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取二进制文件失败: {str(e)}")

class FileWriteRequest(BaseModel):
    path: str
    content: str

@router.post("/api/file/write")
async def write_file(request: FileWriteRequest):
    """写入文件内容"""
    # 【SEC-02】强制路径包含性校验（绝对路径 / .. 逃逸 / 禁止目录一律 403）
    file_path = _api.safe_repo_path(request.path, operation="write")
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(request.content)
        # 异步更新RAG索引
        import asyncio
        _api._rag_queue.enqueue(file_path)
        
        # 新增：自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 仅处理代码文件：自动同步所属项目的手册明细（正向绑定保留）
                if "项目手册.md" not in request.path:
                    # 向上递归查找最近的项目手册（直到仓库根目录）
                    current_dir = os.path.dirname(file_path)
                    manual_path = ""
                    while current_dir.startswith(_api.REPOSITORY_PATH):
                        manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                        if manual_files:
                            # 计算相对仓库的路径
                            rel_manual_dir = os.path.relpath(current_dir, _api.REPOSITORY_PATH)
                            manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                            break
                        # 向上一级
                        parent_dir = os.path.dirname(current_dir)
                        if parent_dir == current_dir: # 到达根目录停止
                            break
                        current_dir = parent_dir
                    if manual_path:
                        await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                # 同步异常直接忽略，不影响主流程
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        _api.update_current_project_file_list()
        _api.add_operation_log("文件操作", f"写入文件：{request.path}")
        # 主动触发文件变动广播
        _api.broadcast_file_change()
        return {"code": 200, "msg": "写入成功", "path": request.path}
    except Exception as e:
        _api.add_operation_log("文件操作", f"写入文件失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"写入文件失败: {str(e)}")

class FileCreateRequest(BaseModel):
    path: str
    is_dir: bool = False
    content: Optional[str] = "" # 新增content字段，可选，默认空

@router.post("/api/file/create")
async def create_file(request: FileCreateRequest):
    """新建文件或文件夹"""
    # 【SEC-02】强制路径包含性校验
    target_path = _api.safe_repo_path(request.path, operation="write")
    if os.path.exists(target_path):
        raise HTTPException(status_code=400, detail="路径已存在")
    
    try:
        if request.is_dir:
            os.makedirs(target_path, exist_ok=True)
            _api.add_operation_log("文件操作", f"创建文件夹：{request.path}")
        else:
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            # 写入传入的内容，空则创建空文件
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(request.content)
            if request.content:
                _api.add_operation_log("文件操作", f"创建+写入文件成功：{request.path}，共写入{len(request.content)}字符")
            else:
                _api.add_operation_log("文件操作", f"创建空文件成功：{request.path}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        import asyncio
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(_api.REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, _api.REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        _api.update_current_project_file_list()
        # 主动触发文件变动广播
        _api.broadcast_file_change()
        return {"code": 200, "msg": "创建成功"}
    except Exception as e:
        _api.add_operation_log("文件操作", f"创建失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"创建失败: {str(e)}")

class FileDeleteRequest(BaseModel):
    path: str

@router.post("/api/file/delete")
async def delete_file(request: FileDeleteRequest):
    """删除文件或文件夹"""
    # 【SEC-02】强制路径包含性校验（含"禁止删除仓库根"）
    target_path = _api.safe_repo_path(request.path, operation="write", must_exist=True)
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="路径不存在")
    
    try:
        if os.path.isdir(target_path):
            import shutil
            shutil.rmtree(target_path)
        else:
            os.remove(target_path)
        # 异步更新RAG索引
        import asyncio
        asyncio.create_task(_api._run_rag(_api.rag_manager.delete_file, target_path))
        _api.add_operation_log("文件操作", f"删除文件/文件夹：{request.path}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(_api.REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, _api.REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        _api.update_current_project_file_list()
        # 主动触发文件变动广播
        _api.broadcast_file_change()
        return {"code": 200, "msg": "删除成功"}
    except Exception as e:
        _api.add_operation_log("文件操作", f"删除失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除失败: {str(e)}")

class FileRenameRequest(BaseModel):
    old_path: str
    new_name: str

@router.post("/api/file/rename")
async def rename_file(request: FileRenameRequest):
    """重命名文件或文件夹"""
    # 【SEC-02】旧路径做包含性校验；新名称必须是纯文件名（禁止携带分隔符或 ..）
    old_path = _api.safe_repo_path(request.old_path, operation="write", must_exist=True)
    _new_name = str(request.new_name or "").strip()
    if (not _new_name) or ("/" in _new_name) or ("\\" in _new_name) or (_new_name in (".", "..")):
        raise HTTPException(status_code=400, detail="新名称非法（只能是文件名，不能包含路径分隔符）")
    new_path = os.path.join(os.path.dirname(old_path), _new_name)
    
    if not os.path.exists(old_path):
        raise HTTPException(status_code=404, detail="原路径不存在")
    if os.path.exists(new_path):
        raise HTTPException(status_code=400, detail="新路径已存在")
    
    try:
        os.rename(old_path, new_path)
        # verify_edit 基线跟随重命名迁移，避免改名后“无编辑基线”
        try:
            import base_tools as _bt_rn
            _bt_rn.migrate_snapshot(old_path, new_path)
            import backup_service as _bs_rn2
            _bs_rn2.rename_path(old_path, new_path)
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _api._exc_trace("opt_import", _e)
        # 异步更新RAG索引
        import asyncio
        asyncio.create_task(_api._run_rag(_api.rag_manager.delete_file, old_path))
        _api._rag_queue.enqueue(new_path)
        _api.add_operation_log("文件操作", f"重命名:{request.old_path} → {request.new_name}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(new_path)
                manual_path = ""
                while current_dir.startswith(_api.REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, _api.REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常：{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        _api.update_current_project_file_list()
        # 主动触发文件变动广播
        _api.broadcast_file_change()
        return {"code": 200, "msg": "重命名成功"}
    except Exception as e:
        _api.add_operation_log("文件操作", f"重命名失败：{request.old_path} → {request.new_name}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"重命名失败: {str(e)}")


# -------------------------- 文件复制（粘贴）接口 --------------------------
class FileCopyRequest(BaseModel):
    src_path: str
    dest_dir: str


@router.post("/api/file/copy")
async def copy_file(request: FileCopyRequest):
    """复制文件或文件夹到指定目录（源保留），供文件仓库右键"复制/粘贴"使用"""
    # 【SEC-02】源与目标统一走包含性校验（dest_dir 为空 = 仓库根，单独放行）
    repo_root = os.path.realpath(_api.REPOSITORY_PATH)
    src_path = _api.safe_repo_path(request.src_path, operation="read", must_exist=True)
    _dest_rel = str(request.dest_dir or "").strip()
    dest_dir = repo_root if not _dest_rel else _api.safe_repo_path(_dest_rel, operation="write", must_exist=True)
    if not os.path.exists(src_path):
        raise HTTPException(status_code=404, detail="源路径不存在")
    if not os.path.isdir(dest_dir):
        raise HTTPException(status_code=404, detail="目标文件夹不存在")

    # 自复制拦截:目标目录是源自身，或源为目录时目标在其内部，会造成递归复制
    if dest_dir == src_path or (os.path.isdir(src_path) and dest_dir.startswith(src_path + os.sep)):
        raise HTTPException(status_code=400, detail="不能复制到自身或自身的子目录中")

    # 同名冲突:明确报错，不覆盖（与 rename 接口"新路径已存在"风格一致）
    target_path = os.path.join(dest_dir, os.path.basename(src_path))
    if os.path.exists(target_path):
        raise HTTPException(status_code=400, detail=f"目标文件夹中已存在同名项:{os.path.basename(src_path)}")

    try:
        import shutil
        if os.path.isdir(src_path):
            shutil.copytree(src_path, target_path)
        else:
            shutil.copy2(src_path, target_path)
        # 异步更新RAG索引
        import asyncio
        _api._rag_queue.enqueue(target_path)
        _api.add_operation_log("文件操作", f"复制:{request.src_path} → {request.dest_dir}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(_api.REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, _api.REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        _api.update_current_project_file_list()
        # 主动触发文件变动广播
        _api.broadcast_file_change()
        return {"code": 200, "msg": "复制成功"}
    except Exception as e:
        _api.add_operation_log("文件操作", f"复制失败:{request.src_path} → {request.dest_dir}，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"复制失败: {str(e)}")


# -------------------------- 智能内容编辑接口 --------------------------
class FileEditRequest(BaseModel):
    path: str
    operation: str # delete/insert_before/insert_after/replace/insert_start/insert_end
    target_block: Optional[str] = None # insert_start/insert_end不需要传
    content: Optional[str] = None

@router.post("/api/file/edit")
async def edit_file(request: FileEditRequest):
    """智能编辑文件，纯内容锚点定位，无需行号，内置自动备份/回滚/重试机制"""
    # 安全校验：优先当前项目
    if _api.CURRENT_PROJECT["project_root"]:
        # 【SEC-02】项目根转成「仓库内相对路径」后再拼 request.path，统一做包含性校验
        _proj_root = os.path.realpath(_api.CURRENT_PROJECT["project_root"])
        _rel_from_repo = os.path.relpath(_proj_root, os.path.realpath(_api.REPOSITORY_PATH))
        _rel_target = os.path.normpath(os.path.join(_rel_from_repo, request.path)) if _rel_from_repo not in (".", "") else request.path
        op_path = _api.safe_repo_path(_rel_target, operation="write")
        # 新增文件自动加入清单
        if request.path not in _api.CURRENT_PROJECT["file_list"] and os.path.exists(op_path):
            _api.CURRENT_PROJECT["file_list"].append(request.path)
            _api.update_current_project_file_list()
    else:
        # 无选中项目时默认编辑仓库根目录下的文件
        op_path = _api.safe_repo_path(request.path, operation="write")
    # 调用智能编辑引擎【FRONTEND-PERF-003 阶段一】备份+读写全同步磁盘IO（copy2/读全文），投递线程池避免阻塞事件循环
    success, msg = await asyncio.to_thread(
        _api.intelligent_file_editor.edit_file,
        file_path=op_path,
        operation=request.operation,
        target_block=request.target_block,
        content=request.content
    )
    if not success:
        raise HTTPException(status_code=500, detail=msg)
    # 异步更新RAG和项目手册【FRONTEND-PERF-003 返工】原此处有局部 import asyncio，会遮蔽全局并在 L5141 触发 UnboundLocalError，已删除（全局 L15 已导入）
    # 【SEC-02】op_path 已在编辑前通过 _api.safe_repo_path 校验，此处直接复用，避免二次拼接绕过校验
    _api._rag_queue.enqueue(op_path)
    _api.add_operation_log("文件操作", f"{request.operation}操作:{request.path}")


# -------------------------- 功能操作接口 --------------------------
@router.get("/api/repo/backup")
async def repo_backup():
    """全库备份接口（预留实现）"""
    # TODO：后续实现全库压缩打包、下载功能
    return {"code": 200, "msg": "✅ 全库备份功能开发中，敬请期待"}

