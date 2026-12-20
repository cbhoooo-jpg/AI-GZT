# -*- coding: utf-8 -*-
"""T-181 api_memory 域路由（env_check 1 / rag 3 / digest 1），从 api_server.py 拆出。
共享符号（配置/全局态/工具函数）留在 api_server.py，运行期按属性读取（_api.xxx），
不做值快照，避免全局态变化后读到旧值；不改业务逻辑、路由路径与返回结构。"""
import asyncio
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from sse_starlette import EventSourceResponse
from pydantic import BaseModel

router = APIRouter()

import api_server as _api  # noqa: E402

# -------------------------- 记忆接口 --------------------------
@router.get("/api/memory/env_check")
async def check_vector_env():
    """检测向量检索环境状态，前端设置页根据此结果展示完整模式/降级模式"""
    # 检测本地中文语义向量模型文件是否存在
    model_candidates = [os.path.join(_api.BASE_DIR, "gte-small-zh"), "./gte-small-zh"]
    if getattr(_api._sys, 'frozen', False):
        model_candidates.insert(1, os.path.join(_api._exe_dir, "gte-small-zh"))
    model_installed = any(
        os.path.exists(os.path.join(d, "pytorch_model.bin")) for d in model_candidates
    )
    result = {
        "python_version": f"{_api._sys.version_info.major}.{_api._sys.version_info.minor}",
        "python_matched": True,  # 打包后固定为True，开发环境也是True
        "torch_installed": False,
        "sentence_transformers_installed": False,
        "transformers_installed": False,
        "model_installed": model_installed,
        "current_mode": "full" if model_installed else "degraded"
    }
    
    # 开发环境直接读取当前进程的导入状态
    if not getattr(_api._sys, 'frozen', False):
        try:
            import torch
            result["torch_installed"] = True
        except ImportError:
            pass
        try:
            import sentence_transformers
            result["sentence_transformers_installed"] = True
        except ImportError:
            pass
        try:
            import transformers
            result["transformers_installed"] = True
        except ImportError:
            pass
    else:
        # 打包环境直接检测当前进程内已导入的模块状态（所有依赖已被PyInstaller内置，无需调用外部Python）
        try:
            import torch
            result["torch_installed"] = True
        except ImportError:
            pass
        try:
            import sentence_transformers
            result["sentence_transformers_installed"] = True
        except ImportError:
            pass
        try:
            import transformers
            result["transformers_installed"] = True
        except ImportError:
            pass
    
    return {"code": 200, "data": result}


@router.get("/api/rag/build")
async def build_rag_index():
    """全量构建项目代码RAG索引"""
    if _api.RAG_BUILD_STATUS == "running":
        return {"code": 400, "msg": "❌ RAG索引构建已经在运行中，请稍后再试"}
    _api.RAG_BUILD_STATUS = "running"
    _api.RAG_BUILD_RESULT = {}
    
    # 异步执行构建
    def run_build():
        try:
            # 先清空索引（含增量更新时间缓存），再全量重建:确保"重建"是真正的全量，且顺带清掉历史存量重复条目
            _api.rag_manager.clear_index()
            result = _api.rag_manager.build_full_index()
            _api.RAG_BUILD_RESULT = result
            _api.RAG_BUILD_STATUS = "success"
        except Exception as e:
            _api.RAG_BUILD_RESULT = {"error": str(e)}
            _api.RAG_BUILD_STATUS = "error"
    
    import threading
    threading.Thread(target=run_build, daemon=True).start()
    return {"code": 200, "msg": "✅ 全量RAG索引构建已启动，后台异步执行，不会阻塞服务"}
@router.get("/api/rag/build/status")
async def get_rag_build_status():
    """获取RAG索引构建状态"""
    return {
        "code": 200,
        "status": _api.RAG_BUILD_STATUS,
        "result": _api.RAG_BUILD_RESULT
    }

@router.post("/api/rag/build/project")
async def build_rag_index_for_project(request: Request):
    """项目级RAG增量入库:仅扫描指定项目目录（不清空全库），供文件仓库右键"RAG项目入库"使用

    与全库"清空+重建"的区别:绝不调用 clear_index()，避免把其它项目索引一并清空；
    build_full_index 自带路径级增量缓存（LAST_UPDATE_CACHE），已入库且未修改的文件会自动跳过，
    因此"复制新项目进仓库 → 右键入库"只会处理这个新目录，不会触发全库重编码。
    """
    data = await request.json()
    project_dir = (data.get("path") or "").strip()
    if not project_dir:
        return {"code": 400, "msg": "❌ 缺少项目路径参数"}
    # 路径基准统一:前端传来的是相对仓库根目录的相对路径（如"AI可视化数据"），
    # 直接 os.path.abspath 会以进程工作目录（免安装exe形态下为程序安装目录）解析，
    # 拼出程序安装目录下的假路径导致校验失败，故相对路径先与仓库根 _api.REPOSITORY_PATH 拼接补全
    # 【SEC-02】路径基准统一 + 包含性校验:相对/绝对都收敛到仓库内，防止把项目切到任意目录
    try:
        _root_fallback = os.path.realpath(_api.REPOSITORY_PATH)
        project_dir = _api.safe_repo_path(project_dir, operation="read", must_exist=True) if str(project_dir or "").strip() else _root_fallback
    except HTTPException as _e:
        return {"code": 400, "msg": f"❌ 路径不合法:{_e.detail}"}
    norm_dir = os.path.normpath(os.path.abspath(project_dir)).replace("\\", "/")
    if not os.path.isdir(norm_dir):
        return {"code": 400, "msg": f"❌ 路径不存在或不是文件夹: {norm_dir}"}

    def run_project_build():
        try:
            _api.rag_manager.build_full_index(root_dir=norm_dir)
        except Exception as _e:
            _api._exc_trace("rag_build_index", _e)

    import threading
    threading.Thread(target=run_project_build, daemon=True).start()
    return {"code": 200, "msg": f"✅ 项目「{os.path.basename(norm_dir)}」RAG入库已启动，后台异步执行"}

# ========================== 沉淀箱（B2） ==========================
@router.get("/api/digest/status")
async def digest_status(project: str = ""):
    """沉淀箱状态:按项目查看待入库条数（project 为空时取当前项目）。

    返回:
      repo_file     该项目沉淀箱绝对路径（项目根优先，全局落仓库根）
      repo_pending  该项目待入库条数
      legacy_file   仓库根是否残留旧版"混装"文件（需一次性迁移）
    """
    try:
        import digest_box
        _repo = str(_api.REPOSITORY_PATH or "")
        _proj = project or str((_api.CURRENT_PROJECT or {}).get("project_name") or "")
        _app_file = str(getattr(_api._orch, "DIGEST_FILE", "") or "")
        _app_count = 0
        if _app_file and os.path.exists(_app_file):
            with open(_app_file, "r", encoding="utf-8") as f:
                _app_count = sum(1 for ln in f if ln.strip())
        _legacy = os.path.join(_repo, digest_box.FILE_NAME) if _repo else ""
        return {"code": 200, "data": {
            "project": _proj,
            "repo_file": digest_box.target_path(_repo, _proj),
            "repo_pending": digest_box.count(_repo, _proj),
            "legacy_file": _legacy if (_legacy and os.path.exists(_legacy)) else "",
            "app_file": _app_file,
            "app_count": _app_count,
            "batch_size": 5,
        }}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取沉淀箱状态失败: {str(e)}")

