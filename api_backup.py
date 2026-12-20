# -*- coding: utf-8 -*-
"""T-173 api_backup 域路由（backup2 13 条 + /api/log 2 条），从 api_server.py 拆出。
共享符号在函数内 import api_server as _api 惰性读取；不改业务逻辑与返回结构。"""
from fastapi import APIRouter, HTTPException

router = APIRouter()

@router.get("/api/backup2/projects")
async def backup2_projects():
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.projects()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取项目失败: {e}")

@router.get("/api/backup2/list")
async def backup2_list(project: str = "", keyword: str = "", days: int = 0, limit: int = 500):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.list_entries(project=project, keyword=keyword, days=days, limit=limit)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取备份失败: {e}")

@router.post("/api/backup2/restore")
async def backup2_restore(payload: dict):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        return {"code": 200, "msg": _bs.restore(str((payload or {}).get("id") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复失败: {e}")

@router.post("/api/backup2/delete")
async def backup2_delete(payload: dict):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        return {"code": 200, "msg": _bs.delete_entry(str((payload or {}).get("id") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除失败: {e}")

@router.post("/api/backup2/cleanup")
async def backup2_cleanup(payload: dict = None):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        days = int((payload or {}).get("days") or 30)
        return {"code": 200, "msg": _bs.cleanup(days)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理失败: {e}")

@router.post("/api/backup2/git_commit")
async def backup2_git_commit(payload: dict = None):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        root = _api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH
        msg = str((payload or {}).get("message") or "[AI-GZT] 手动快照")
        return {"code": 200, "msg": _bs.git_commit(root, msg)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Git 快照失败: {e}")

@router.get("/api/backup2/git_status")
async def backup2_git_status():
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        root = _api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH
        return {"code": 200, "data": _bs.git_status(root)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 Git 状态失败: {e}")

@router.get("/api/backup2/overview")
async def backup2_overview():
    import api_server as _api  # T-173 lazy
    """第一层：按项目汇总（条数/体积/最近时间/标签数/影子提交）。"""
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.project_overview()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取项目汇总失败: {e}")

@router.post("/api/backup2/tag")
async def backup2_tag(payload: dict = None):
    """给整个项目打标签版本（影子 git commit + 附注 tag）。
    入参: {project: 项目名, note: 标签说明}
    import api_server as _api  # T-173 lazy
    返回: {code, data: {ok, commit, tag}, msg}"""
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (_api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH)
        res = _bs.tag_project(root, str(p.get("note") or p.get("message") or ""))
        return {"code": 200, "data": res, "msg": res.get("msg", "")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"打标签失败: {e}")

@router.get("/api/backup2/tags")
async def backup2_tags(project: str = ""):
    import api_server as _api  # T-173 lazy
    """列出项目标签（影子 git 附注 tag），新的在前。"""
    try:
        import backup_service as _bs
        root = _bs.project_root_of(project) if project else (_api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH)
        return {"code": 200, "data": _bs.list_tags(root)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取标签失败: {e}")

@router.post("/api/backup2/tag_delete")
async def backup2_tag_delete(payload: dict = None):
    import api_server as _api  # T-173 lazy
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (_api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH)
        return {"code": 200, "msg": _bs.delete_tag(root, str(p.get("tag") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除标签失败: {e}")

@router.post("/api/backup2/restore_project")
async def backup2_restore_project(payload: dict = None):
    import api_server as _api  # T-173 lazy
    """还原整个项目到指定提交（还原前自动提交当前状态）。入参: {project, commit}"""
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (_api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH)
        res = _bs.restore_project(root, str(p.get("commit") or p.get("tag") or ""))
        return {"code": 200, "data": res, "msg": res.get("msg", "")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"还原项目失败: {e}")

@router.post("/api/backup2/clean_project")
async def backup2_clean_project(payload: dict = None):
    import api_server as _api  # T-173 lazy
    """清理某项目的全部文件级快照（不碰其它项目；标签条目保留）。"""
    try:
        import backup_service as _bs
        p = payload or {}
        return {"code": 200, "msg": _bs.clean_project(str(p.get("project") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理项目失败: {e}")

@router.get("/api/log/list")
async def get_operation_log(keyword: str = "", page: int = 1, page_size: int = 50, last_id: int = 0):
    import api_server as _api  # T-173 lazy
    """分页获取操作日志列表，支持关键词搜索、增量拉取"""
    filtered = _api.OPERATION_LOGS
    if keyword:
        filtered = [log for log in _api.OPERATION_LOGS if keyword in log["content"] or keyword in log["oper_type"]]
    
    # 增量拉取逻辑:返回ID大于last_id的所有新日志
    if last_id > 0:
        filtered = [log for log in filtered if log["id"] > last_id]
        # 增量拉取不需要分页，最多返回100条；current_total为当前内存日志全量总数（滚动期精确，供前端覆盖分页器）
        return {
            "code": 200, 
            "data": {
                "list": filtered[:page_size], 
                "total": len(filtered),
                "current_total": len(_api.OPERATION_LOGS),
                "page": 1, 
                "page_size": page_size
            }
        }
    
    # 全量分页逻辑
    total = len(filtered)
    start = (page-1)*page_size
    end = start + page_size
    return {
        "code": 200, 
        "data": {
            "list": filtered[start:end], 
            "total": total, 
            "page": page, 
            "page_size": page_size
        }
    }

@router.post("/api/log/clear")
async def clear_operation_log():
    import api_server as _api  # T-173 lazy
    """清空所有操作日志（ID计数器不重置，杜绝ID回退重复），并立即落盘"""
    _api.OPERATION_LOGS = []
    _api.add_operation_log("日志管理", "清空所有操作日志")
    # PERF-FIX-002 P2-2:原 delay=0 会在事件循环线程内同步执行全量 json.dump，
    # 直接阻塞所有 async 接口；改为极短防抖 0.1s，由 Timer 线程落盘，事件循环立即释放。
    _api._schedule_log_persist(0.1)
    return {"code": 200, "msg": "✅ 所有操作日志已清空"}
