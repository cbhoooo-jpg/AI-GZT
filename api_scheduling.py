# -*- coding: utf-8 -*-
"""T-174 api_scheduling routes (scheduler 9 + project 4 + project-manual 3).
Split from api_server.py; shared symbols read via lazy `import api_server as _api`."""
import os
import sys
import json
import time
import re
import platform
import traceback
import asyncio
import threading
import logging
import datetime as _datetime
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter()

class SwitchProjectRequest(BaseModel):
    project_name: str
    project_root: str
    manual_path: str

class DeleteProjectRequest(BaseModel):
    project_name: str
    project_root: str

class ProjectManualCreateRequest(BaseModel):
    project_name: str
    save_path: str = "" # 保存路径，空则默认保存到项目根目录

class ProjectManualSyncRequest(BaseModel):
    manual_path: str

@router.get("/api/scheduler/reports")
async def scheduler_reports(range: str = "all", date: str = "", limit: int = 200):
    import api_server as _api  # T-174
    try:
        import task_reports as _tr
        return {"code": 200, "data": _tr.list_reports(limit=limit, range_=range, date=date)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取报告失败: {e}")

@router.post("/api/scheduler/reports/cleanup")
async def scheduler_reports_cleanup(payload: dict = None):
    import api_server as _api  # T-174
    try:
        import task_reports as _tr
        days = int((payload or {}).get("days") or 30)
        return {"code": 200, "msg": _tr.cleanup_reports(days)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理报告失败: {e}")

@router.get("/api/scheduler/reports/{filename}")
async def scheduler_report_detail(filename: str):
    import api_server as _api  # T-174
    try:
        import task_reports as _tr
        return {"code": 200, "data": _tr.read_report(filename)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取报告失败: {e}")

@router.delete("/api/scheduler/reports/{filename}")
async def scheduler_report_delete(filename: str):
    import api_server as _api  # T-174
    try:
        import task_reports as _tr
        msg = _tr.delete_report(filename)
        return {"code": 200 if msg.startswith("✅") else 400, "msg": msg}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除报告失败: {e}")

@router.get("/api/scheduler/tasks")
async def get_scheduler_tasks():
    import api_server as _api  # T-174
    """获取所有定时任务列表"""
    return _api.scheduler_manager.get_all_tasks()

@router.post("/api/scheduler/tasks")
async def create_scheduler_task(req: Request):
    import api_server as _api  # T-174
    """创建定时任务"""
    data = await req.json()
    # 【T-275】未显式指定项目/会话 → 记创建时的当前项目与 default 会话（兼容老前端）
    if not str((data or {}).get("project_name") or "").strip():
        data["project_name"] = str((_api.CURRENT_PROJECT or {}).get("project_name") or "")
    if not str((data or {}).get("session_id") or "").strip():
        data["session_id"] = "default"
    task = _api.scheduler_manager.create_task(data)
    _api.add_operation_log("定时任务", f"✅ 创建定时任务成功:{task['name']}")
    return task

@router.put("/api/scheduler/tasks/{task_id}")
async def update_scheduler_task(task_id: str, req: Request):
    import api_server as _api  # T-174
    """更新定时任务"""
    data = await req.json()
    task = _api.scheduler_manager.update_task(task_id, data)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    _api.add_operation_log("定时任务", f"✅ 更新定时任务成功:{task['name']}")
    return task

@router.post("/api/scheduler/tasks/{task_id}/cancel")
async def cancel_scheduler_task(task_id: str):
    import api_server as _api  # T-174
    """取消定时任务"""
    success = _api.scheduler_manager.cancel_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="任务不存在")
    _api.add_operation_log("定时任务", f"✅ 取消定时任务成功:{task_id}")
    return {"code": 200, "msg": "任务已取消"}

@router.delete("/api/scheduler/tasks/{task_id}")
async def delete_scheduler_task(task_id: str):
    import api_server as _api  # T-174
    """删除定时任务"""
    success = _api.scheduler_manager.delete_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="任务不存在")
    _api.add_operation_log("定时任务", f"✅ 删除定时任务成功:{task_id}")
    return {"code": 200, "msg": "任务已删除"}

@router.get("/api/project/list")
async def get_project_list():
    import api_server as _api  # T-174
    """获取所有可开发项目列表（自动识别包含项目手册的文件夹）"""
    try:
        project_list = []
        for root, dirs, files in os.walk(_api.REPOSITORY_PATH):
            # 剪枝:排除虚拟环境/.git/打包产物等噪音目录，避免遍历数万依赖文件；
            # 传入 root 后叠加"项目信息隔离"判断，被隔离目录整棵子树直接跳过
            _api.file_filter_config.prune_walk_dirs(dirs, root)
            for file in files:
                if file.endswith("项目手册.md"):
                    project_name = os.path.basename(root)
                    project_root = os.path.relpath(root, _api.REPOSITORY_PATH).replace("\\", "/")
                    manual_path = os.path.join(project_root, file).replace("\\", "/")
                    project_list.append({
                        "project_name": project_name,
                        "project_root": project_root,
                        "manual_path": manual_path
                    })
        return {"code": 200, "data": project_list}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取项目列表失败: {str(e)}")

@router.get("/api/project/current")
async def get_current_project():
    import api_server as _api  # T-174
    """获取当前项目（只读，不改全局状态、不写日志、不广播）"""
    proj = _api.CURRENT_PROJECT if isinstance(_api.CURRENT_PROJECT, dict) else {}
    return {
        "code": 200,
        "project_name": proj.get("project_name") or "",
        "project_root": proj.get("project_root") or "",
        "file_list": proj.get("file_list") or []
    }

@router.post("/api/project/switch")
async def switch_project(req: SwitchProjectRequest):
    import api_server as _api  # T-174
    """切换当前开发项目"""
    try:
        # 【SEC-02】手册与项目根都必须落在仓库内（防 .. 与绝对路径把当前项目切到任意目录）
        try:
            abs_manual_path = _api.safe_repo_path(req.manual_path, operation="read", must_exist=True).replace("\\", "/")
            _root_abs = (_api.safe_repo_path(req.project_root, operation="read", must_exist=True).replace("\\", "/")
                         if str(req.project_root or "").strip()
                         else os.path.realpath(_api.REPOSITORY_PATH).replace("\\", "/"))
        except HTTPException as _e:
            raise HTTPException(status_code=403, detail=f"项目路径不合法:{_e.detail}")
        file_list = _api.project_manual_manager.parse_file_overview_table(abs_manual_path)
        # 更新全局状态（必须写回 api_server 模块级全局，本文件无全局同名变量）
        _api.CURRENT_PROJECT = {
            "project_name": req.project_name,
            "project_root": _root_abs,
            "manual_path": abs_manual_path,
            "file_list": file_list
        }
        # 新增:如果新项目不存在于session_context中，自动初始化空的会话池
        if req.project_name not in _api.session_context:
            _api.session_context[req.project_name] = {}
        _api.add_operation_log("项目管理", f"切换到项目：{req.project_name}")
        # 【强绑定·B1】切换成功 → 向 default 通道广播 project_switched（主窗 + 悬浮窗实时同达）
        # 复用现成 push_sse_message/SSE_CONNECTIONS 订阅池，不新建通道；该事件不在回放白名单，不写历史
        # 位置固定在成功分支内，异常分支不广播（避免把失败切换同步出去）
        # 【T-271】会话键复合后，切项目广播必须发给所有主通道（不分项目），否则旧项目通道收不到
        _api.broadcast_project_switched(req.project_name)
        print(f"✅ 已切换到项目【{req.project_name}】，根目录:{_api.CURRENT_PROJECT['project_root']}")
        return {"code": 200, "msg": f"已切换到项目【{req.project_name}】", "file_list": file_list}
    except Exception as e:
        _api.add_operation_log("项目管理", f"切换项目失败，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"切换项目失败: {str(e)}")

@router.post("/api/project/delete")
async def delete_project(req: DeleteProjectRequest):
    import api_server as _api  # T-174
    """删除项目并同步清理所有关联数据"""
    try:
        # 1. 【SEC-02】路径安全校验:统一走包含性校验（禁止绝对路径与 .. 逃逸，且禁止删除仓库根）
        project_abs_path = _api.safe_repo_path(req.project_root, operation="write", must_exist=True)
        
        # 2. 如果删除的是当前选中项目，自动切回default默认项目
        if _api.CURRENT_PROJECT.get("project_name") == req.project_name:
            _api.CURRENT_PROJECT = {
                "project_name": "default",
                "project_root": "",
                "manual_path": "",
                "file_list": []
            }
            _api.add_operation_log("项目管理", f"删除项目【{req.project_name}】为当前项目，自动切回默认项目")
        
        # 3. 删除仓库中的项目文件夹
        import shutil
        shutil.rmtree(project_abs_path)
        
        # 4. 同步删除对应项目的记忆历史文件
        safe_project_name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", req.project_name)
        project_history_file = os.path.join(_api.BASE_DIR, f"latest_chat_history_{safe_project_name}.json")
        if os.path.exists(project_history_file):
            os.remove(project_history_file)
        
        # 5. 清理内存中该项目的所有会话缓存
        if req.project_name in _api.session_context:
            del _api.session_context[req.project_name]
        
        # 6. 清理该项目的所有RAG索引
        import asyncio
        asyncio.create_task(_api._run_rag(_api.rag_manager.delete_project, req.project_name))
        
        # 7. 清理总记忆库中所有属于该项目的记忆（匹配标签project:项目名）
        meta_path = "./memory_meta.json"
        memories = {}
        if os.path.exists(meta_path):
            with open(meta_path, 'r', encoding='utf-8') as f:
                memories = json.load(f)
        to_delete_ids = []
        project_tag = f"project:{req.project_name}"
        for mid, mem in memories.items():
            if project_tag in mem.get("tags", []):
                to_delete_ids.append(mid)
        for mid in to_delete_ids:
            del memories[mid]
        with open(meta_path, 'w', encoding='utf-8') as f:
            json.dump(memories, f, ensure_ascii=False, indent=2)
        
        _api.add_operation_log("项目管理", f"✅ 删除项目成功:{req.project_name}，关联记忆文件/会话缓存/总库记忆已同步清理")
        _api.broadcast_file_change()
        return {"code": 200, "msg": f"项目【{req.project_name}】已成功删除，所有关联数据已清理"}
    except Exception as e:
        _api.add_operation_log("项目管理", f"❌ 删除项目失败:{req.project_name}，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除项目失败:{str(e)}")

@router.post("/api/project-manual/create")
async def create_project_manual(req: ProjectManualCreateRequest):
    import api_server as _api  # T-174
    """创建标准化项目手册"""
    success, result = _api.project_manual_manager.generate_template(req.project_name, req.save_path)
    if success:
        # 自动加入RAG索引
        import asyncio
        _api._rag_queue.enqueue(result)
        # 触发文件变动广播，前端自动刷新
        _api.broadcast_file_change()
        return {"code": 200, "msg": "✅ 项目手册创建成功", "path": os.path.relpath(result, _api.REPOSITORY_PATH).replace("\\", "/")}
    return {"code": 500, "msg": result}

@router.post("/api/project-manual/sync-detail")
async def sync_manual_detail(req: ProjectManualSyncRequest):
    import api_server as _api  # T-174
    """同步更新手册的明细清单（手动入口:立即执行，不走监听防抖队列）"""
    try:
        result = await asyncio.to_thread(_api.project_manual_manager.update_manual_detail_table, req.manual_path)
        result_code = result.get("code", 200)
        # 乐观锁冲突:AST扫描期间手册被外部手写修改，本轮已放弃，提示前端稍后重试
        if result_code == 409:
            return {"code": 409, "msg": f"⚠️ {result.get('msg', '手册在扫描期间被外部修改，本轮已放弃')}，请稍后重试", "data": result}
        # 手册在处理过程中被删除
        if result_code == 404:
            return {"code": 404, "msg": f"❌ {result.get('msg', '手册不存在')}", "data": result}
        # 管理器内部其他错误
        if result_code != 200:
            return {"code": 500, "msg": f"❌ 同步失败:{result.get('msg', '未知错误')}", "data": result}
        # 仅内容真实变化才广播SSE，无变化不打扰前端（与监听串行调度器广播条件完全对齐）
        if result.get("changed"):
            _api.broadcast_file_change()
            return {"code": 200, "msg": "✅ 同步成功，手册内容已更新", "data": result}
        return {"code": 200, "msg": "✅ 手册内容无变化，无需更新", "data": result}
    except Exception as e:
        return {"code": 500, "msg": f"❌ 同步失败:{str(e)}"}

@router.get("/api/project-manual/backup-list")
async def get_manual_backup_list(manual_path: str):
    import api_server as _api  # T-174
    """获取手册的备份列表，支持回滚"""
    return {"code": 200, "data": []}
