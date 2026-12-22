# -*- coding: utf-8 -*-
"""T-175 api_models 域路由（models 5 / prompt 2 / local_models 1 / asr 1），从 api_server.py 拆出。共享符号在函数内 import api_server as _api 读取。"""
import asyncio
import json
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from llm_client import llm

router = APIRouter()





# T-175 Request classes moved from api_server.py
class AsrModelActionRequest(BaseModel):
    action: str = "status"
class ModelConfigSaveRequest(BaseModel):
    """单槽位模型配置保存请求体（字段与 models_config.json 槽位同构，全部可选）"""
    slot: int
    display_name: Optional[str] = None
    api_url: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    timeout: Optional[int] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    max_reply_rounds: Optional[int] = None
    reasoning_mode: Optional[str] = None
    context_window_tokens: Optional[int] = None
    compact_threshold_ratio: Optional[float] = None
    compact_retain_ratio: Optional[float] = None
    stream_output: Optional[bool] = None
    persona_name: Optional[str] = None
    persona_prompt: Optional[str] = None
    fixed_prompt_1: Optional[str] = None
    fixed_prompt_2: Optional[str] = None
    fixed_prompt_3: Optional[str] = None
    enabled_plugins: Optional[List[str]] = None
    enabled_tools: Optional[List[str]] = None
class ModelVerifyRequest(BaseModel):
    slot: int
class PromptSaveRequest(BaseModel):
    tpl_id: str
    content: str


@router.get("/api/local_models/status")
async def get_model_status():
    import api_server as _api  # noqa: E402
    is_loaded = getattr(llm, 'is_loaded', False)
    current_model = getattr(llm, 'current_model_name', "")
    vram_usage = getattr(llm, 'vram_usage', "0MB")
    return {
        "code": 200,
        "data": {
            "is_loaded": is_loaded,
            "current_model": current_model,
            "vram_usage": vram_usage
        }
    }

@router.post("/api/asr/model")
async def asr_model_action(req: AsrModelActionRequest):
    """语音识别模型管理（阶段3B）:action = status / download / remove，返回结构与 /api/config/* 一致"""
    import api_server as _api  # noqa: E402
    try:
        import asr_manager as _asr
        _action = str(req.action or "").strip().lower()
        if _action == "status":
            _data = _asr.status()
        elif _action == "download":
            # P0 修正:download() 是同步阻塞函数（分块下载 939MB 级大文件），
            # 若直接调用会卡死整个 FastAPI 事件循环，导致前端轮询 status 也拿不到响应、进度条不动。
            # 照抄项目已有先例（L6351 / L7138）丢线程池执行。
            _data = await asyncio.to_thread(_asr.download)
        elif _action == "remove":
            _data = _asr.remove()
        else:
            return {"code": 400, "msg": f"不支持的操作:{req.action}（仅支持 status / download / remove）", "data": None}
        _ok = bool(_data.get("ok"))
        _msg = _data.get("message") or ("操作成功" if _ok else "操作失败")
        # 阶段 2B-4:status 是只读轮询（前端每次切页 / 下载中每秒都会调一次），
        # 不能写操作日志——否则日志被"模型已就位"刷屏，用户就看不到真实的下载/删除动作。
        # 仅 download / remove 这两种真实用户操作才记录；异常分支（下方 except）保留，因为异常是真问题。
        if _action != "status":
            _api.add_operation_log("模型管理", f"语音识别模型{_action}:{_msg}", "info" if _ok else "warning")
        return {"code": 200 if _ok else 500, "msg": _msg, "data": _data}
    except Exception as e:
        _api.add_operation_log("模型管理", f"语音识别模型操作异常:{str(e)}", "error")
        return {"code": 500, "msg": f"语音识别模型操作异常: {str(e)}", "data": None}

@router.get("/api/models/list")
async def list_models():
    """列出 9 槽位模型配置（api_key 脱敏返回，供列表页展示）"""
    import api_server as _api  # noqa: E402
    try:
        data = _api._load_models_config()
        safe_list = []
        for m in data.get("models", []):
            item = dict(m)
            item["api_key"] = _api._mask_api_key(item.get("api_key"))
            safe_list.append(item)
        return {"code": 200, "data": safe_list}
    except Exception as e:
        _api.add_operation_log("模型配置", f"❌ 读取模型列表失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"读取模型列表失败: {str(e)}")

@router.get("/api/models/get")
async def get_model(slot: int):
    """读取指定槽位完整配置（api_key 明文返回，供编辑页回填）"""
    import api_server as _api  # noqa: E402
    try:
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        data = _api._load_models_config()
        for m in data.get("models", []):
            if int(m.get("slot", 0)) == slot:
                return {"code": 200, "data": m}
        return {"code": 404, "msg": f"未找到 slot={slot} 的配置"}
    except Exception as e:
        _api.add_operation_log("模型配置", f"❌ 读取模型配置失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"读取模型配置失败: {str(e)}")

@router.post("/api/models/save")
async def save_model(request: ModelConfigSaveRequest):
    """保存指定槽位配置（api_key 为空/脱敏形态时保留原值，防止误清空）"""
    import api_server as _api  # noqa: E402
    try:
        slot = int(request.slot)
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        data = _api._load_models_config()
        models = data.get("models", [])
        target = None
        for m in models:
            if int(m.get("slot", 0)) == slot:
                target = m
                break
        if target is None:
            target = _api._default_model_slot(slot)
            models.append(target)
        # 提交数据按字段合并；api_key 特殊处理（空值/脱敏形态 → 保留原值）
        payload = request.dict(exclude_unset=True)
        for k, v in payload.items():
            if k == "slot":
                continue
            if k == "api_key":
                if _api._is_masked_or_empty(v):
                    continue
                target["api_key"] = v
                continue
            if k in _api._MODEL_SLOT_FIELDS and v is not None:
                target[k] = v
        data["models"] = models
        _api._save_models_config(data)
        # 保存后清除该槽位客户端缓存（热更新范围隔离:只失效被改的 slot，其余槽位客户端不受影响）
        try:
            from model_registry import invalidate as _invalidate_slot
            _invalidate_slot(slot)
        except Exception as _inv_err:
            print(f"⚠️ 模型客户端缓存失效失败 slot={slot}:{_inv_err}")
        _api.add_operation_log("模型配置", f"✅ 保存模型{slot}配置")
        safe = dict(target)
        safe["api_key"] = _api._mask_api_key(safe.get("api_key"))
        # 保存后探测一次：只做页面提示，不影响槽位可用性判断
        probe_ok, probe_msg = None, ""
        try:
            import orchestrator as _o_probe
            probe_ok, probe_msg = await asyncio.wait_for(
                asyncio.to_thread(_o_probe.probe_slot, slot, True), timeout=20)
        except Exception as _pe:
            probe_ok, probe_msg = None, f"检测超时/失败（不影响使用）: {str(_pe)[:80]}"
        return {"code": 200, "msg": f"模型{slot}配置保存成功", "data": safe,
                "probe_ok": probe_ok, "probe_msg": str(probe_msg or "")[:200]}
    except Exception as e:
        _api.add_operation_log("模型配置", f"❌ 保存模型配置失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"保存模型配置失败: {str(e)}")

@router.get("/api/models/roles")
async def list_model_roles():
    """列出已填写 persona_name 的槽位（供任务模式选角色；只返回有内容的）"""
    import api_server as _api  # noqa: E402
    try:
        data = _api._load_models_config()
        roles = [
            {"slot": m.get("slot"), "persona_name": m.get("persona_name", "")}
            for m in data.get("models", [])
            if m.get("persona_name")
        ]
        return {"code": 200, "data": roles}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取角色列表失败: {str(e)}")

@router.post("/api/models/verify")
async def verify_model(request: ModelVerifyRequest):
    """按 slot 发起一次极短真实请求:验证该槽位客户端可用（保存后确认可用），并支持并发隔离验收

    返回:ok / slot / model_name / api_url / api_key_prefix（前4位+脱敏）/ elapsed_ms / 错误摘要。
    独立走 model_registry.get_client 取客户端（不走全局单例），并发打多个 slot 时
    可直接比对 model_name 与密钥前缀是否各自正确，用于判定「是否串味」。
    """
    import api_server as _api  # noqa: E402
    import time as _time
    base = None
    try:
        slot = int(request.slot)
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        from model_registry import get_slot_config
        from llm_client import chat_with
        cfg = get_slot_config(slot)
        if not cfg:
            return {"code": 404, "msg": f"未找到 slot={slot} 的配置", "data": {"ok": False, "slot": slot}}
        api_key = str(cfg.get("api_key", "") or "")
        base = {
            "slot": slot,
            "model_name": cfg.get("model_name", ""),
            "api_url": cfg.get("api_url", ""),
            "api_key_prefix": (api_key[:4] + "****") if api_key else "",
        }
        started = _time.time()
        # 探针用极短输出（16 tokens）:不改变配置里 max_tokens=0=自动 的口径，仅验证连通性
        reply = chat_with(
            slot,
            [{"role": "user", "content": "hi"}],
            temperature=0.1,
            max_tokens=16,
            stream=False,
        )
        content = ""
        try:
            content = reply.get("choices", [{}])[0].get("message", {}).get("content", "")
        except Exception:
            content = ""
        base["ok"] = True
        base["elapsed_ms"] = int((_time.time() - started) * 1000)
        base["reply_preview"] = str(content or "")[:50]
        return {"code": 200, "msg": f"模型{slot}连接正常", "data": base}
    except Exception as e:
        if not base:
            base = {"slot": int(request.slot), "model_name": "", "api_url": "", "api_key_prefix": ""}
        base["ok"] = False
        base["error"] = str(e)[:200]
        return {"code": 500, "msg": f"模型连接失败:{str(e)[:200]}", "data": base}

@router.get("/api/prompt/templates")
async def get_prompt_templates():
    import api_server as _api  # noqa: E402
    tpls = _api.load_prompt_tpl()
    return {"code": 200, "data": tpls}

@router.post("/api/prompt/save")
async def save_prompt_template(req: PromptSaveRequest):
    import api_server as _api  # noqa: E402
    tpls = _api.load_prompt_tpl()
    # 查找系统模板
    found = False
    for tpl in tpls["system_templates"]:
        if tpl["id"] == req.tpl_id:
            tpl["content"] = req.content.strip()
            found = True
            break
    # 没找到查自定义模板
    if not found:
        for tpl in tpls["custom_templates"]:
            if tpl["id"] == req.tpl_id:
                tpl["content"] = req.content.strip()
                found = True
                break
    if not found:
        raise HTTPException(status_code=404, detail="模板不存在")
    # 写入文件
    with open(_api.PROMPT_TPL_PATH, "w", encoding="utf-8") as f:
        json.dump(tpls, f, ensure_ascii=False, indent=2)
    _api.add_operation_log("配置修改", f"修改Prompt模板：{req.tpl_id}")
    return {"code": 200, "msg": "模板保存成功"}
