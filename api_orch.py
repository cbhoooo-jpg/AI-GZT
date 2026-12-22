# -*- coding: utf-8 -*-
"""T-183 api_orch 域路由（orch 11 / task 4 / bg_task 3），从 api_server.py 拆出。
共享符号（全局态/工具函数）留在 api_server.py，运行期按属性读取（_api.xxx），
不做值快照；不改业务逻辑、路由路径与返回结构。"""
import asyncio
import json
import os
import threading
import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import background_task_manager
import command_runner

router = APIRouter()

import api_server as _api  # noqa: E402
from api_server import TaskSubmitRequest  # noqa: E402  共用 Request 模型留原地，按名引用

# ========================== 异步任务接口 ==========================
@router.post("/api/task/submit")
async def submit_task(req: TaskSubmitRequest, session_id: str = "default"):
    """提交异步任务，立刻返回task_id，不阻塞"""
    task_id = str(_api.TASK_ID_COUNTER)
    _api.TASK_ID_COUNTER += 1
    # 初始化任务
    _api.TASK_STORAGE[task_id] = {
        "task_id": task_id,
        "task_type": req.task_type,
        "status": _api.TASK_STATUS_PENDING,
        "progress": "🔄 任务排队中...",
        "result": None,
        "create_time": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    # 异步执行任务
    def run_task():
        try:
            _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_RUNNING
            if req.task_type == "chat":
                # 执行聊天任务
                _api.TASK_STORAGE[task_id]["progress"] = "🔄 正在处理对话请求..."
                # 直接在子线程中创建新的事件循环运行chat协程，彻底解决TestClient导致的跨事件循环SSE消息丢失问题
                import asyncio
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    chat_req = _api.ChatRequest(
                        query=req.params.get("query", ""),
                        system_prompt=req.params.get("system_prompt", ""),
                        session_id=session_id,
                        attachments=req.params.get("attachments", [])
                    )
                    chat_result = loop.run_until_complete(_api.chat(chat_req))
                    _api.TASK_STORAGE[task_id]["result"] = chat_result
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_SUCCESS
                    _api.TASK_STORAGE[task_id]["progress"] = "✅ 任务执行完成"
                except Exception as e:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 任务失败:{str(e)}"
                finally:
                    loop.close()
            elif req.task_type == "read_file":
                # 读取文件工具
                _api.TASK_STORAGE[task_id]["progress"] = "🔄 正在读取文件..."
                file_name = req.params.get("file_name", "")
                if not file_name:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name参数"
                    return
                file_path = _api.safe_repo_path(file_name, operation="read", must_exist=True)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    _api.TASK_STORAGE[task_id]["result"] = {"file_name": file_name, "content": content}
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_SUCCESS
                    _api.TASK_STORAGE[task_id]["progress"] = f"✅ 读取{file_name}成功，共{len(content)}字符"
                except FileNotFoundError:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 读取失败：文件{file_name}不存在"
                except UnicodeDecodeError:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 读取失败：文件{file_name}编码不支持，请转为UTF-8编码"
                except Exception as e:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 读取{file_name}失败：{str(e)}"
            elif req.task_type == "write_file":
                # 写入/修改文件工具
                _api.TASK_STORAGE[task_id]["progress"] = "🔄 正在写入文件..."
                file_name = req.params.get("file_name", "")
                content = req.params.get("content", "")
                append = req.params.get("append", False)
                if not file_name or content is None:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name或content参数"
                    return
                file_path = _api.safe_repo_path(file_name, operation="write")
                try:
                    mode = "a" if append else "w"
                    with open(file_path, mode, encoding="utf-8") as f:
                        f.write(content)
                    _api.TASK_STORAGE[task_id]["result"] = {"file_name": file_name, "write_len": len(content), "append": append}
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_SUCCESS
                    _api.TASK_STORAGE[task_id]["progress"] = f"✅ {'追加写入' if append else '写入'} {file_name}成功，共写入{len(content)}字符"
                except PermissionError:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 写入失败：没有{file_name}的写入权限"
                except Exception as e:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 写入{file_name}失败：{str(e)}"
            elif req.task_type == "delete_file":
                # 删除文件工具
                _api.TASK_STORAGE[task_id]["progress"] = "🔄 正在删除文件..."
                file_name = req.params.get("file_name", "")
                if not file_name:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name参数"
                    return
                file_path = _api.safe_repo_path(file_name, operation="write", must_exist=True)
                try:
                    os.remove(file_path)
                    _api.TASK_STORAGE[task_id]["result"] = {"file_name": file_name}
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_SUCCESS
                    _api.TASK_STORAGE[task_id]["progress"] = f"✅ 删除{file_name}成功"
                except FileNotFoundError:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 删除失败：文件{file_name}不存在"
                except PermissionError:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 删除失败：没有{file_name}的删除权限"
                except Exception as e:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 删除{file_name}失败：{str(e)}"
            elif req.task_type == "run_command":
                # 执行终端命令工具
                _api.TASK_STORAGE[task_id]["progress"] = "🔄 正在执行终端命令..."
                command = req.params.get("command", "")
                timeout = req.params.get("timeout", 30)
                # 安全审核修复:command必须是非空字符串，杜绝数组/对象等异常类型透传
                if not command or not isinstance(command, str) or not command.strip():
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = "❌ 参数错误:缺少command参数或参数类型非法"
                    return
                command = command.strip()
                # 安全审核修复:与对话链路exec_cmd同一防护标准——段首危险程序名匹配
                # 【2026-10-12 调整】按用户要求取消 & 命令拼接拦截，仅保留危险程序段首匹配保护。
                _lower_cmd = command.lower()
                if _api._contains_dangerous_command(command):
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = "❌ 禁止执行危险命令，仅允许执行查询类命令"
                    _api.add_operation_log("AI执行命令", f"网页异步任务拦截危险命令:{command}", "error")
                    return
                # 安全审核修复:timeout整数归一+钳制到1~1800秒（上限与后台任务硬超时一致），非法值回退30秒
                try:
                    timeout = int(timeout)
                except (TypeError, ValueError):
                    timeout = 30
                timeout = max(1, min(timeout, 1800))
                try:
                    # P0阶段:网页异步任务同款缺陷一并修复，改走进程树执行器，超时递归终止整树
                    _web_task_id = "webtask_%s_%06d" % (time.strftime("%Y%m%d%H%M%S"),
                                                        int.from_bytes(os.urandom(3), "big") % 1000000)
                    _handle = command_runner.start_command(command, cwd=None, task_id=_web_task_id)
                    _wait_r = command_runner.wait_or_promote(_handle, timeout)
                    if not _wait_r.get("finished"):
                        command_runner.terminate_tree(_handle)
                        _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                        _api.TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行超时（超过{timeout}秒），系统已递归终止整棵进程树"
                        _api.TASK_STORAGE[task_id]["result"] = {"command": command, "output": _wait_r.get("tail", ""), "returncode": None}
                    else:
                        output = command_runner.read_tail(_handle, lines=100000)
                        rc = _wait_r.get("returncode")
                        _api.TASK_STORAGE[task_id]["result"] = {"command": command, "output": output, "returncode": rc}
                        if rc == 0:
                            _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_SUCCESS
                            _api.TASK_STORAGE[task_id]["progress"] = f"✅ 命令执行成功，返回{len(output)}字符输出"
                        else:
                            _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                            _api.TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行失败，返回码:{rc}，错误信息:{output[:200]}"
                except Exception as e:
                    _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                    _api.TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行失败：{str(e)}"
            # 未知任务类型
            else:
                _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
                _api.TASK_STORAGE[task_id]["progress"] = f"❌ 不支持的任务类型：{req.task_type}"
        except Exception as e:
            _api.TASK_STORAGE[task_id]["status"] = _api.TASK_STATUS_FAILED
            _api.TASK_STORAGE[task_id]["progress"] = f"❌ 任务执行异常：{str(e)}"
    threading.Thread(target=run_task, daemon=True).start()
    return {"code": 200, "task_id": task_id, "msg": "任务已提交"}

@router.get("/api/task/detail")
async def api_task_detail(task_id: str):
    """任务详情：meta + 任务文档摘要（供右侧抽屉展示）"""
    try:
        tid = str(task_id or "").strip()
        if not tid:
            return {"ok": False, "summary": "缺少 task_id"}
        import orchestrator as orch
        meta = orch.get_task(tid) or {}
        import base_tools as _bt
        raw = _bt.task_read(tid, "8")
        try:
            import json as _json
            doc = _json.loads(raw)
        except Exception:
            doc = {"ok": False, "summary": str(raw)[:200]}
        card = meta.get("card") or {}
        if not card:
            # 详情兜底：需求原文里可能内嵌【派发】任务单，尝试再解析一次
            try:
                import task_card as _tc
                _parsed = _tc.parse_card(str(meta.get("requirement") or ""))
                if _parsed:
                    card = _parsed
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
        if not (doc.get("ok") and (doc.get("goal") or doc.get("done_when"))):
            # 文档缺失/为空时，回读任务单或需求原文，保证详情不空白
            doc = {
                "ok": True,
                "goal": card.get("goal") or str(meta.get("requirement") or "")[:200],
                "done_when": card.get("verify") or "",
                "scope": card.get("scope") or "",
                "recent": [],
                "fallback": True,
            }
        return {"ok": True, "task_id": tid, "meta": {
            "state_name": meta.get("state_name", ""),
            "project_name": meta.get("project_name", ""),
            "doc_state": meta.get("doc_state", ""),
            "archived_path": meta.get("archived_path", ""),
            "created_at": meta.get("created_at"),
            "card": card,
        }, "doc": doc}
    except Exception as e:
        return {"ok": False, "summary": f"读取任务详情失败：{e}"}

@router.post("/api/task/close")
async def api_task_close(payload: dict):
    """用户显式确认完成：只做归档+改状态，不写主线（主线由 doc_commit 负责）。"""
    try:
        task_id = str(payload.get("task_id") or "").strip()
        if not task_id:
            return {"ok": False, "summary": "缺少 task_id"}
        # 已归档的任务再次确认 → 直接返回，不重复归档、不重复唤醒
        try:
            import orchestrator as _orch_dup
            _t_dup = _orch_dup.get_task(task_id)
            if _t_dup and str(_t_dup.get("doc_state") or "") == "已完成":
                return {"ok": True, "task_id": task_id,
                        "archived": str(_t_dup.get("archived_path") or ""),
                        "already": True,
                        "summary": "该任务已归档，无需重复确认"}
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _api._exc_trace("opt_import", _e)
        import base_tools as _bt
        try:
            import mainline_ensure as _me1
            _ml_created = _me1.ensure_mainline()
        except Exception:
            _ml_created = False
        raw = await asyncio.to_thread(_bt.task_close, task_id)
        # task_close 对"文档不存在"返回的是纯文本 → 先自愈，再谈解析
        if "任务不存在" in str(raw):
            try:
                import orchestrator as _orch0
                if _orch0.get_task(task_id):
                    _orch0.advance(task_id, _orch0.STATE_CLOSED,
                                   note="任务文档缺失，清理待确认状态",
                                   doc_state="已完成", archived_path="")
                    return {"ok": True, "task_id": task_id, "archived": "",
                            "summary": "任务文档已不存在，已清理待确认状态"}
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
            return {"ok": False, "summary": str(raw)[:200]}
        try:
            import json as _json
            res = _json.loads(raw)
        except Exception:
            return {"ok": False, "summary": str(raw)[:200]}
        # 任务文档已被清理但 meta 仍停在待确认：直接自愈，避免用户看到"任务不存在"
        if not res.get("ok") and "任务不存在" in str(res.get("summary") or ""):
            try:
                import orchestrator as _orch
                _m = _orch.get_task(task_id)
                if _m:
                    _orch.advance(task_id, _orch.STATE_CLOSED, note="任务文档缺失，清理待确认状态",
                                  doc_state="已完成", archived_path="")
                    return {"ok": True, "task_id": task_id, "archived": "",
                            "summary": "任务文档已不存在，已清理待确认状态"}
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
        if res.get("ok"):
            try:
                import orchestrator as _orch
                _meta_tc = _orch.get_task(task_id) or {}
                _proj_tc = str(_meta_tc.get("project_name") or "default")
                _orch.advance(task_id, _orch.STATE_CLOSED, note="用户确认收口",
                              doc_state="已完成", archived_path=res.get("archived", ""),
                              verify_passed=(res.get("verify") or {}).get("passed"),
                              verify_total=(res.get("verify") or {}).get("total"))
                # 系统通知：主控下一轮会看到（不唤醒模型、不额外消耗调用）
                try:
                    import system_notice as _sn_tc
                    _ml_note = ""
                    if _ml_created or res.get("mainline_created"):
                        _ml_note = "；系统已创建项目主线骨架，请补全目标/阶段/任务/关键决策/文件索引"
                    _sn_tc.push(_proj_tc,
                                f"任务 {task_id} 已由用户确认完成并归档：{res.get('archived', '')}；"
                                f"请在项目主线用 mainline_edit 写一行留痕（目标/结果/归档路径），不要写过程。{_ml_note}")
                    # 唤醒主控：把任务信息发给它，让它立刻写主线留痕
                    try:
                        _card_tc = _meta_tc.get("card") or {}
                        _goal_tc = str(_card_tc.get("goal") or "")[:80]
                        _body_tc = (f"任务 {task_id} 已归档。请在项目主线用 mainline_edit 写一行："
                                    f"{task_id} | {_goal_tc} | 已完成 | {res.get('archived', '')}；"
                                    f"不要写过程，不要新开任务。{_ml_note}@主控")
                        _woke = False
                        try:
                            _woke = _orch.wake_main_with_task(_body_tc, "系统", task_id)
                        except Exception as _wake_e:
                            print(f"[task_close] 直接唤醒异常: {_wake_e}")
                        if not _woke:
                            _orch.push_secondary_to_main("default", "系统", _body_tc, task_id, 0)
                    except Exception as _wk_e:
                        print(f"[task_close] 唤醒主控写主线失败: {_wk_e}")
                except Exception as _e:
                    if not isinstance(_e, ModuleNotFoundError):
                        _api._exc_trace("opt_import", _e)
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
        if _ml_created:
            res["mainline_created"] = True
        return res
    except Exception as e:
        return {"ok": False, "summary": f"收口失败：{e}"}

@router.get("/api/task/status")
async def get_task_status(task_id: str):
    """查询异步任务进度和结果"""
    if task_id not in _api.TASK_STORAGE:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"code": 200, "data": _api.TASK_STORAGE[task_id]}

# ==================== 阶段4 任务编排器接口（任务状态记录 + 异常兜底）====================
# 注意:与上方旧「工具任务」(/api/task/*) 路径严格分离,互不覆盖

class OrchestratorSubmitRequest(BaseModel):
    requirement: str  # 开发需求描述
    session_id: str = "default"


@router.post("/api/orch/submit")
async def orch_submit(req: OrchestratorSubmitRequest):
    """提交编排任务:建任务 + 异步派发（主控→开发→审查→裁决），立即返回 task_id（不阻塞）"""
    try:
        import orchestrator as orch
        result = orch.submit_task(req.requirement, req.session_id)
        if not result.get("ok"):
            _api.add_operation_log("任务编排", f"❌ 提交失败:{result.get('msg')}", "error")
            return {"code": 400, "msg": result.get("msg", "提交失败"), "data": None}
        _api.add_operation_log("任务编排", f"✅ 提交任务 #{result.get('task_id')}")
        return {"code": 200, "msg": "任务已提交", "data": result}
    except Exception as e:
        _api.add_operation_log("任务编排", f"❌ 提交异常:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"任务编排提交失败: {str(e)}")


@router.get("/api/orch/query")
async def orch_query(task_id: str):
    """查询编排任务:meta 快照（state/history）+ 开发/审查次级会话全文"""
    try:
        import orchestrator as orch
        result = orch.query_task(task_id)
        if not result.get("ok"):
            raise HTTPException(status_code=404, detail=result.get("msg", "任务不存在"))
        return {"code": 200, "msg": "ok", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务查询失败: {str(e)}")


@router.get("/api/orch/list")
async def orch_list(session_id: str = "default", project_name: str = ""):
    """列出指定会话下的编排任务；project_name 非空时按项目过滤"""
    try:
        import orchestrator as orch
        pn = str(project_name or "").strip() or None
        return {"code": 200, "msg": "ok", "data": orch.list_tasks(session_id, pn)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务列表失败: {str(e)}")


@router.post("/api/orch/abort")
async def orch_abort(req: Request):
    """中止编排任务；body: {task_id}"""
    try:
        data = await req.json()
        task_id = (data.get("task_id") or "").strip()
        if not task_id:
            raise HTTPException(status_code=400, detail="缺少 task_id")
        import orchestrator as orch
        result = orch.abort_task(task_id)
        if not result.get("ok"):
            return {"code": 400, "msg": result.get("msg", "中止失败"), "data": None}
        _api.add_operation_log("任务编排", f"🛑 用户中止任务 #{task_id}")
        return {"code": 200, "msg": "任务已中止", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务中止失败: {str(e)}")


@router.get("/api/orch/metrics")
async def orch_metrics_api(limit: int = 0):
    """编排度量聚合（任务数/中止率/验收/重试/载荷），供日志页看板与外部报表使用。

    limit=0 表示全部历史；limit>0 只看最近 N 条。
    """
    try:
        import orch_metrics as _om
        return {"code": 200, "msg": "ok", "data": _om.summary(int(limit or 0))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"度量聚合失败: {str(e)}")

@router.post("/api/orch/stats/reset")
async def reset_orch_stats():
    """清空统计看板数据（备份后清空，便于测试观察）。"""
    try:
        import stats_reset as _sr
        done = _sr.reset()
        _api.add_operation_log("统计", "已清空统计看板数据:" + ",".join(done), "info")
        return {"code": 200, "msg": f"已清空 {len(done)} 个统计文件", "data": done}
    except Exception as e:
        return {"code": 500, "msg": f"清空失败:{e}", "data": None}

@router.get("/api/orch/usage")
async def orch_usage():
    """模型用量与缓存命中看板数据（真实 usage 优先，次级为估算）。"""
    try:
        import usage_stats as _us
        data = _us.summary()
        # 【2026-12-05】渠道不返回缓存字段时，用前缀诊断的 LCP 估算兜底（标注 source=est）
        try:
            import cache_diag as _cd
            est = _cd.estimate_by_slot()
        except Exception:
            est = {}
        for d in data.get("slots", []):
            if not d.get("cache_hit_tokens") and not d.get("cache_miss_tokens"):
                e = est.get(int(d.get("slot") or 0))
                if e and e.get("hit_rate") is not None:
                    d["cache_hit_rate"] = e["hit_rate"]
                    d["cache_hit_source"] = "est"
        return {"code": 200, "msg": "ok", "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"用量聚合失败: {str(e)}")


@router.get("/api/orch/ledger_sizes")
async def orch_ledger_sizes(project_name: str = ""):
    """当前项目各模型账本占用（主控 default + 次级 sec_slotN，只读）。"""
    try:
        import ledger_stats as _ls
        proj = str(project_name or "").strip() or str((_api.CURRENT_PROJECT or {}).get("project_name") or "default")
        return {"code": 200, "msg": "ok", "data": _ls.build_ledger_sizes(proj)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"账本占用统计失败: {str(e)}")

@router.get("/api/orch/running")
async def orch_running():
    """正在执行 + 排队中的任务快照（派单窗轮询用，不依赖 SSE 信号）"""
    try:
        import orchestrator as orch
        return {"code": 200, "msg": "ok", "data": orch.running_tasks(),
                "meta": {"max_concurrency": orch._max_concurrency()}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"运行任务查询失败: {str(e)}")

@router.get("/api/orch/roles")
async def orch_roles():
    """当前可用角色池快照（槽位 / 人设 / 连通状态），供前端展示当前可接活儿的角色"""
    try:
        import orchestrator as orch
        return {"code": 200, "msg": "ok", "data": orch.get_role_pool_brief()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"角色池查询失败: {str(e)}")

@router.get("/api/orch/secondary_history")
async def orch_secondary_history(session_id: str = "default", slot: int = 0, project_name: str = ""):
    """次级对话页历史回读（方案A/B-1）:按会话+槽位筛选次级会话（dev/review）历史消息，补齐 SSE 无回溯缺口

    - project_name（新增,可选）:非空时按项目维度再多筛一层，实现「项目 × 槽位」双维度隔离；
      不传 → 保持原行为（旧调用零回归）。
    """
    try:
        import orchestrator as orch
        # 次级历史读取含文件 I/O（压缩/落盘期间可能短暂等待）；必须丢线程池，
        # 绝不能在 uvicorn 事件循环线程同步等待，否则会拖死整个前端。
        _data = await asyncio.to_thread(
            orch.get_secondary_history, session_id, slot, project_name
        )
        return {"code": 200, "msg": "ok", "data": _data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"次级会话历史回读失败: {str(e)}")

# ==================== P1 后台任务 HTTP 接口（供 P2 任务卡片/前端查询，核心对话链路不依赖）====================

@router.get("/api/bg_task/list")
async def bg_task_list(session_id: str = "default"):
    """列出指定会话的全部后台任务（不含进程句柄），按开始时间升序"""
    items = background_task_manager.background_task_manager.list_session(session_id)
    return {"code": 200, "data": items}


@router.post("/api/bg_task/cancel")
async def bg_task_cancel(req: Request):
    """手动取消后台任务（递归终止整棵进程树）；body: {session_id, task_id}"""
    data = await req.json()
    session_id = (data.get("session_id") or "default").strip() or "default"
    task_id = (data.get("task_id") or "").strip()
    if not task_id:
        raise HTTPException(status_code=400, detail="缺少 task_id")
    snap = background_task_manager.background_task_manager.cancel(task_id, session_id)
    if not snap:
        raise HTTPException(status_code=404, detail="未找到属于当前会话的后台任务")
    _api.add_operation_log("AI执行命令", f"🛑 用户手动终止后台任务[{task_id}]")
    return {"code": 200, "data": snap, "msg": "任务已递归终止"}


@router.get("/api/bg_task/logs")
async def bg_task_logs(task_id: str, session_id: str = "default", lines: int = 200):
    """读取后台任务日志尾部（会话隔离，只能读本会话任务）"""
    tail = background_task_manager.background_task_manager.read_logs(task_id, session_id, lines)
    if tail is None:
        raise HTTPException(status_code=404, detail="未找到属于当前会话的后台任务")
    return {"code": 200, "data": {"task_id": task_id, "tail": tail}}
