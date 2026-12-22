# -*- coding: utf-8 -*-
"""T-184 api_chat 域路由（chat 8 / ctx 2 / /v1 2 / /api/v1 1），从 api_server.py 拆出。
共享符号（全局态/工具函数）留在 api_server.py，运行期按属性读取（_api.xxx），
不做值快照；不改业务逻辑、SSE 事件格式与返回结构。"""
import asyncio
import base64
import json
import os
import re
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request, HTTPException, File, Form, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator
from sse_starlette import EventSourceResponse

router = APIRouter()

import api_server as _api  # noqa: E402
import message_context as _msgctx  # noqa: E402
import native_tools as _native_tools_mod  # noqa: E402
import project_context as _projctx  # noqa: E402

# ==================== 【T-206】原生 tools 模式:固定提示协议段改写 ====================
# 固定提示（models_config.json 的 fixed_prompt_1 / 工具调用规则.md）教的是「文本工具块」协议。
# 原生 tools 模式下如果再照抄这套文本协议，模型会同时看到两套互相冲突的调用格式。
# 这里就地把它改写成原生协议（不再靠 sys_tail 末尾追加去覆盖），其余规则逐字保留。
_NATIVE_L1_SECTION = """## L1 调用格式（API tools 原生 tool calls，照抄，不改结构）
当前模型使用 API tools 原生工具调用（function calling），**不使用任何文本工具块**。
- 需要调用工具时直接发起原生 tool call:函数名取 API `tools` 里声明的 name，参数取 `parameters.properties` 里的键。
- 必填参数由 `parameters.required` 声明:必填参数不全不许发，不要猜默认值。
- 一次回复可发起多个原生 tool call；工具结果由系统以 role=tool 消息回传，正文禁止自己写工具结果。
- 禁止用 DSML / XML tool_call / 正文 JSON 代码块 / 【工具调用开始】文本块代替原生 tool call。
"""


def _adapt_fixed_prompt_for_native(text: str) -> str:
    """把固定提示里的文本工具协议改写成 API tools 原生协议，返回改写后的文本。

    - L1「调用格式」整段替换为原生 tool calls 说明（不再教模型输出【工具调用开始】文本块）
    - L0 第 2/3 条、L6 两条与原生协议冲突的表述就地改写；其余规则逐字保留
      （禁正文写工具结果 / 禁自拼 JSON / 禁 reasoning 里放调用 / 必填参数不全不许发 / 一次回复只处理一个功能链）
    """
    lines = str(text or "").split("\n")
    out = []
    i = 0
    n = len(lines)
    while i < n:
        raw = lines[i]
        s = raw.strip()
        # ① L1 调用格式段整段替换（到下一个 "## " 标题为止）
        if s.startswith("## L1"):
            j = i + 1
            while j < n and not lines[j].lstrip().startswith("## "):
                j += 1
            out.append(_NATIVE_L1_SECTION)
            i = j
            continue
        # ② L0 第 2 条:保留「禁自拼 JSON」，去掉「只按 L1 文本格式输出」
        if s.startswith("2. 禁自行拼接 JSON"):
            out.append("2. 禁自行拼接 JSON/工具指令结构:工具调用只走 API tools 原生 tool calls；正文里自行生成的 JSON/XML 一律拦截。")
            i += 1
            continue
        # ③ L0 第 3 条:保留「禁 reasoning 里放调用」，去掉「写在正式回复正文」
        if s.startswith("3. 思考内容（reasoning_content）"):
            out.append("3. 思考内容（reasoning_content）只放推理与判断，可以想「要用什么工具、为什么」；工具调用只走原生 tool calls，不得在思考内容里写出调用结构本身。")
            i += 1
            continue
        # ④ L6「不支持任何原生工具协议」:原生模式下正好相反
        if s.startswith("- 不支持任何原生工具协议"):
            out.append("- 只支持 API tools 原生工具调用；出现【工具调用开始】文本块或 DSML / XML tool_call / 正文 JSON tool_calls 即判格式错误，需改用原生 tool calls 重发。")
            i += 1
            continue
        # ⑤ L6「禁工具调用与自然语言混排，须独立成段」:文本块时代的规则，改成正文本与调用分离
        if s.startswith("- 禁工具调用与自然语言混排"):
            out.append("- 正文只写面向用户的说明文字，不写任何调用结构（原生 tool call 由 API 单独承载）。")
            i += 1
            continue
        out.append(raw)
        i += 1
    return "\n".join(out)


def _proj_file_list_sync(proj, add=None, remove=None, refresh=False):
    """【T-207】回合内项目文件清单更新:先改快照副本；只有全局仍指向同一项目时才同步全局。

    - 回合进行中用户切了项目 → 全局 CURRENT_PROJECT 已是新项目，绝不能被本回合的旧项目写脏
    - refresh=True 时才刷新全局清单缓存（沿用原 update_current_project_file_list 语义）
    """
    changed = False
    if add and add not in proj.file_list:
        proj.file_list.append(add)
        changed = True
    if remove and remove in proj.file_list:
        proj.file_list.remove(remove)
        changed = True
    if not _projctx.same_project(_api.CURRENT_PROJECT, proj):
        return
    try:
        if changed:
            _api.CURRENT_PROJECT["file_list"] = list(proj.file_list)
        if refresh:
            _api.update_current_project_file_list()
    except Exception as _e:
        _api._exc_trace("proj_file_list_sync", _e)


# OpenAI兼容接口请求模型
class ChatCompletionMessage(BaseModel):
    role: str
    content: str

class ChatCompletionRequest(BaseModel):
    model: str
    messages: List[ChatCompletionMessage]
    temperature: Optional[float] = 0.5
    top_p: Optional[float] = 1.0
    max_tokens: Optional[int] = None
    stream: Optional[bool] = True
    user: Optional[str] = None

# ========================== OpenAI兼容对外接口 ==========================
@router.get("/v1/models")
async def get_models():
    """兼容OpenAI模型列表接口
    模型名统一取自 models_config.json 槽位1（与 /api/models/* 唯一数据源一致）；
    单模型时代的 config["model_name"] 已废弃，避免删字段后 KeyError
    """
    _models = _api._load_models_config().get("models", []) or []
    _slot1 = next((m for m in _models if int(m.get("slot", 0) or 0) == 1), None)
    if _slot1 is None and _models:
        _slot1 = _models[0]
    _model_name = str((_slot1 or {}).get("model_name", "") or "unknown")
    return {
        "object": "list",
        "data": [
            {
                "id": _model_name,
                "object": "model",
                "created": 1677610605,
                "owned_by": "openai",
                "permission": [],
                "root": _model_name,
                "parent": None
            }
        ]
    }

# 兼容原有接口请求结构体
class ChatRequest(BaseModel):
    # 消 Pydantic v2 的 model_ 命名空间冲突警告（model_slot 等字段会触发 UserWarning，此处显式放行，零副作用）
    model_config = {"protected_namespaces": ()}
    query: str
    system_prompt: Optional[str] = "" # 自定义系统提示词，不传用默认值
    session_id: Optional[str] = "default" # 会话ID，不传默认用公共会话
    attachments: list = []  # 附件列表，支持多文件/图片上传
    task_name: Optional[str] = "" # 定时任务名称，仅定时任务触发时携带（用于系统提示文案，默认空对普通对话无影响）
    thinking: bool = False # AI思考模式开关:开启后透传 reasoning_effort="high" 驱动模型深度思考，默认关闭保证向后兼容
    model_slot: int = 1 # 模型槽位（主对话固定 1，系统自动按该槽位读 models_config.json 的人设/3固定提示/温度/回复上限/api_url/model_name/api_key，用户无感）
    project: Optional[str] = "" # 【T-275】目标项目名（定时任务静默唤醒用）:非空且与当前项目不同 → 本回合按该项目跑，不切全局 CURRENT_PROJECT

def _dispatch_from_response(req, response_text, round_texts, current_project_name):
    """【T-205】从主控回复解析任务单并派发（原 _chat_impl 内联块原样抽出，供轮内提前派发复用）。

    返回是否已派发；任何异常只打印，不影响主流程返回。
    """
    _dispatched = False
    try:
        _resp_txt = str(response_text or "")
        # 【P2·根因修复 + R7 口径统一】派发前净化:检测与投递均改用净化版 _resp_txt_clean；
        #   目的:避免"轮次标记 + 工具调用原文 + 前几轮全文 + edit_file 可视化块"污染检测与次级对话窗口。
        #   净化规则已抽到 _clean_dispatch_text（与「按轮挑选」共用同一把尺子）。
        _resp_txt_clean = _api._clean_dispatch_text(_resp_txt) or _resp_txt.strip()
        print(f"[DISPATCH-DIAG] enter sid={req.session_id} resp_len={len(_resp_txt)}")
        if _resp_txt.strip():
            _pool = _api._orch.build_role_pool()
            print(f"[DISPATCH-DIAG] pool_len={len(_pool)} slots={[it.get('slot') for it in _pool]}")
            # 【2026-12-04】按轮挑选派发文本:只派「含【派发】任务单或行首@角色」的那一轮（从后往前取最近）。
            #   依据是内容特征而非位置:任务单可能不在最后一轮（最后一轮常是收尾话）。
            #   轮文本同样要净化后再判断，避免工具块里的 @ 被误当派发。
            #   config.dispatch.payload_mode = full 可一键回退到整段派发。
            _payload = _resp_txt_clean
            _payload_src = "full"
            try:
                _pmode = str((_api.load_config().get("dispatch") or {}).get("payload_mode") or "round").lower()
            except Exception:
                _pmode = "round"
            _payload, _payload_src = _api._select_dispatch_payload(round_texts, _resp_txt_clean, _pool, _pmode)
            print(f"[Dispatch] payload={_payload_src} len={len(_payload)}")
            # 【R7·根因修复】派发检测改用净化版（与投递口径统一）:块内@角色不再误命中；块外合法派发行净化后保留，不误伤。
            # 【B1】任务单先解析一次，派发定槽与后续校验共用（解析失败按旧逻辑，零回归）
            _card = None
            try:
                _tc = _api.task_card
                _card = _tc.parse_card(_payload) if _tc is not None else None
            except Exception as _ce:
                print(f"[Dispatch] 任务单解析失败（按旧逻辑派发）: {_ce}")
            # 【T-205】原文含【派发】但净化后解析不出任务单 → 显式留痕，禁止静默丢单
            if _card is None and "【派发】" in _resp_txt:
                try:
                    _api.add_operation_log("编排", "回复含【派发】标记但任务单解析失败（可能被净化截断），未派发", "warn")
                except Exception:
                    pass
                print("[Dispatch] 含【派发】但任务单解析失败，已留痕")
            # 【2026-12-04 多单派发】同一轮可以写多张任务单（一人一张），分别派发。
            #   根因:旧实现只取第一个 @角色/派给 → 主控写了「审查」「调研」两张单，只派出一个。
            _multi_done = False
            _cards_all = []
            try:
                if _api.task_card is not None:
                    _cards_all = _api.task_card.parse_cards(_payload) or []
            except Exception as _mce:
                _cards_all = []
                print(f"[Dispatch] 多任务单解析失败（按单卡处理）: {_mce}")
            if len(_cards_all) >= 2:
                _turns_multi = int(_api._MAIN_TURNS_SINCE_DISPATCH.pop(req.session_id, 0) or 0)
                _seen_slots = set()
                for _ci, _cc in enumerate(_cards_all, 1):
                    _asg = str(_cc.get("assignee") or "").strip()
                    _s2 = None
                    if _asg:
                        try:
                            _s2 = _api._orch.match_role_slot(_pool, _asg)
                        except Exception:
                            _s2 = None
                    if _s2 is None:
                        print(f"[Dispatch] 第{_ci}张任务单未匹配到角色（派给={_asg!r}），跳过")
                        continue
                    if _s2 in _seen_slots:
                        print(f"[Dispatch] 第{_ci}张任务单角色重复(slot={_s2})，跳过")
                        continue
                    _seen_slots.add(_s2)
                    _req2 = str(_cc.get("_raw") or "") or _payload
                    try:
                        _disp2 = _api._orch.submit_by_mention(
                            _req2, req.session_id, forced_slot=_s2,
                            project_name=(str(_cc.get("project") or "").strip() or current_project_name), card=_cc,
                            main_turns=_turns_multi, payload_len=len(_req2))
                        print(f"[Dispatch] 多单派发 #{_ci}: slot={_s2} 角色={_asg} "
                              f"任务={(_disp2 or {}).get('task_id')} 排队={(_disp2 or {}).get('queued')}")
                        if (_disp2 or {}).get("ok"):
                            _multi_done = True
                        else:
                            _m2msg = str((_disp2 or {}).get("msg") or "未知派发错误")
                            _api.add_operation_log("编排", f"任务派发失败: {_m2msg}", "error")
                            try:
                                if getattr(_api._orch, "_MAIN_INJECTOR", None):
                                    _api._orch._MAIN_INJECTOR(f"【派发失败】{_m2msg}", "系统")
                            except Exception as _e:
                                _api._exc_trace("inject_dispatch_fail", _e)
                    except Exception as _me2:
                        print(f"[Dispatch] 第{_ci}张任务单派发失败: {_me2}")
                if _multi_done:
                    try:
                        _api.add_operation_log("编排", f"同一轮派发 {len(_seen_slots)} 个任务（多任务单）", "info")
                    except Exception as _e:
                        _api._exc_trace("oplog_multi_dispatch", _e)
            _slot = None if _multi_done else _api._orch.extract_dispatch_mentions(_payload, _pool)
            if _multi_done:
                _dispatched = True
            # 【2026-12-04】兜底定槽:正文没有行首 @角色 时，用任务单里的「派给:角色」定槽。
            #   根因:派发只依赖 @角色 一个约定，模型换行/全角/口头描述就会静默丢任务。
            #   ⚠️ 多单已派发时必须跳过本兜底，否则会按第一张单再派一次整段文本 → 同一角色收到两次。
            if _slot is None and not _multi_done and isinstance(_card, dict):
                _assignee = str(_card.get("assignee") or "").strip()
                if _assignee:
                    try:
                        _slot = _api._orch.match_role_slot(_pool, _assignee)
                    except Exception as _ae:
                        print(f"[Dispatch] 按『派给』字段匹配角色失败: {_ae}")
                    if _slot is not None:
                        print(f"[Dispatch] 按任务单『派给:{_assignee}』定槽 slot={_slot}")
            # 既没有 @角色 也没有「派给」，但确实写了任务单 → 留痕说明为何没派发（原先完全静默）
            if _slot is None and not _multi_done and isinstance(_card, dict):
                try:
                    _api.add_operation_log("编排", "回复含【派发】任务单但未指定执行角色（无行首@角色、无派给字段），未派发", "warn")
                except Exception as _e:
                    _api._exc_trace("oplog_no_role_dispatch", _e)
                print("[Dispatch] 有任务单但无执行角色，未派发（已留痕）")
            print(f"[DISPATCH-DIAG] extract_slot={_slot} resp_head={_resp_txt_clean[:200]!r}")
            if _slot is not None:
                # 透传当前项目名，任务 meta 记录归属项目 → 次级对话按「项目 × 槽位」双维度隔离
                # 【P2·根因修复】投递净化版文本（不含轮次标记与工具调用原文块），避免次级被主控中间态污染
                if _card is None:
                    # 【B1】任务单缺失:仍按旧链路派发（不阻断），只留痕 + 计数。
                    # 【2026-12-05】先尝试自动补一张"最小任务单":从文本里识别"写入/生成 + 路径"，
                    #   生成 文件|/目录| 断言，让旧链路派发也至少有客观验收（识别不到则保持原样）。
                    _auto_card = None
                    try:
                        _auto_card = _api.task_card.auto_card_from_text(_payload) if _api.task_card is not None else None
                    except Exception:
                        _auto_card = None
                    if _auto_card:
                        _card = _auto_card
                        try:
                            _api.add_operation_log("编排", f"旧链路派发已自动补最小验收：{_auto_card.get('verify')}", "info")
                        except Exception as _e:
                            _api._exc_trace("oplog_autofill_verify", _e)
                        print(f"[Dispatch] 旧链路派发，自动补最小验收: {_auto_card.get('verify')}")
                    else:
                        # ⚠️ 严禁在此调用 push_secondary_to_main / wake_main:
                        #   本函数运行在 uvicorn 事件循环线程，而 wake_main 是同步 httpx 自调用 /api/chat
                        #   （timeout=300），会占住事件循环导致自调用永远排不上 → 整个工作台卡死。
                        try:
                            _api.add_operation_log("编排", f"派发缺少【派发】任务单，已按旧链路执行（slot={_slot}）", "warn")
                        except Exception as _e:
                            _api._exc_trace("oplog_legacy_dispatch", _e)
                        print(f"[Dispatch] 缺少任务单，按旧链路派发 slot={_slot}（仅留痕，不唤醒主控）")
                # 【B1 修正 2026-12-04】快车道只约束「流程环节」，不禁止「角色身份」:
                #   排查/小改可以派给审查或文档作为执行者（例:让审查岗回报其任务状态），
                #   之前的角色硬拦截把这类合法派发整条丢掉，属设计错误，已取消。
                elif _card.get("fast_lane") and _api.task_card is not None:
                    try:
                        _target = next((it for it in (_pool or [])
                                        if int(it.get("slot", 0) or 0) == int(_slot)), None)
                        _persona = str((_target or {}).get("persona_name", "") or "")
                        if _persona and _api.task_card.role_blocked_in_fast_lane(_persona):
                            _api.add_operation_log(
                                "编排",
                                f"快车道任务派给「{_persona}」作为执行者，已放行（不转审查/文档环节）",
                                "info")
                    except Exception as _e:
                        _api._exc_trace("oplog_fastlane_assignee", _e)
                # 【B2】带走"派发前问了几轮"，用于确认预算度量；取完清零
                _turns_before = int(_api._MAIN_TURNS_SINCE_DISPATCH.pop(req.session_id, 0) or 0)
                # 【2026-12-05】跨项目派发:任务单写了「项目:xxx」就按目标项目归属，否则用当前项目
                _task_project = (str((_card or {}).get("project") or "").strip()
                                 or current_project_name)
                # 校验:目标项目必须是仓库下真实存在的目录，否则回退当前项目（避免模型写描述性文字当项目名）
                if _task_project != current_project_name:
                    try:
                        _cand = os.path.join(str(_api.REPOSITORY_PATH or ""), _task_project)
                        if not (_api.REPOSITORY_PATH and os.path.isdir(_cand)):
                            _api.add_operation_log(
                                "编排",
                                f"任务单项目「{_task_project}」不是仓库下的有效目录，已回退当前项目「{current_project_name}」",
                                "warning")
                            _task_project = current_project_name
                    except Exception:
                        _task_project = current_project_name
                _disp = _api._orch.submit_by_mention(_payload, req.session_id, forced_slot=_slot,
                                                project_name=_task_project, card=_card,
                                                main_turns=_turns_before,
                                                payload_len=len(_payload))
                _disp_ok = bool((_disp or {}).get("ok"))
                if _disp_ok:
                    _dispatched = True
                    _req_ref = str((_card or {}).get("task_ref") or "").strip()
                    if _req_ref and not (_disp or {}).get("reused"):
                        _actual_tid = str((_disp or {}).get("task_id") or "")
                        if _actual_tid and _actual_tid != _req_ref:
                            _ref_msg = (f"任务 {_req_ref} 不存在，已按新任务创建为 {_actual_tid}；"
                                        f"请使用实际任务号。")
                        else:
                            _ref_msg = f"任务 {_req_ref} 不存在，已按新任务创建 {_actual_tid}。"
                        _api.add_operation_log("编排", _ref_msg, "warning")
                        try:
                            if getattr(_api._orch, "_MAIN_INJECTOR", None):
                                _api._orch._MAIN_INJECTOR(f"【派发提示】{_ref_msg}", "系统")
                        except Exception as _e:
                            _api._exc_trace("inject_dispatch_hint", _e)
                else:
                    _disp_msg = str((_disp or {}).get("msg") or "未知派发错误")
                    _api.add_operation_log("编排", f"任务派发失败: {_disp_msg}", "error")
                    try:
                        if getattr(_api._orch, "_MAIN_INJECTOR", None):
                            _api._orch._MAIN_INJECTOR(f"【派发失败】{_disp_msg}", "系统")
                    except Exception as _e:
                        _api._exc_trace("inject_dispatch_fail2", _e)
                # 【2026-12-05 B4-lite】依赖等待 / 同文件冲突 → 显式留痕（不唤醒主控，避免事件循环死锁）
                try:
                    if (_disp or {}).get("waiting"):
                        _api.add_operation_log(
                            "编排",
                            f"任务 #{_disp.get('task_id')} 进入等待依赖：{','.join(_disp.get('deps') or [])}",
                            "info")
                    _cf = (_disp or {}).get("conflicts") or []
                    if _cf:
                        _desc = "；".join(
                            f"{c.get('my_path')} 与 #{c.get('other_task')} 的 {c.get('other_path')}"
                            for c in _cf[:3])
                        _api.add_operation_log(
                            "编排",
                            f"⚠️ 任务 #{_disp.get('task_id')} 与运行中任务路径有交集：{_desc}",
                            "warning")
                except Exception as _e:
                    _api._exc_trace("oplog_path_conflict", _e)
                print(f"[DISPATCH-DIAG] submit ok={_disp.get('ok')} msg={_disp.get('msg')} task_id={_disp.get('task_id')}")
                print(f"[Dispatch] mention派发 slot={_slot} ok={_disp.get('ok')} task_id={_disp.get('task_id')} main_turns={_turns_before}")
        else:
            print(f"[DISPATCH-DIAG] empty response, skip dispatch")
    except Exception as _e:
        import traceback as _tb
        print(f"[DISPATCH-DIAG] EXCEPTION: {_e}")
        print(_tb.format_exc())
        print(f"[Dispatch] mention派发失败（已忽略，不影响对话）: {_e}")
    return _dispatched


def _resolve_turn_project(req):
    """【T-275】回合级项目快照解析:
    - 请求带 project 且与当前项目不同 → 按项目名构造快照（静默在目标项目跑，不切全局 CURRENT_PROJECT、不切界面）;
    - 未指定 / 项目不存在 → 回退当前项目快照（现状行为，老任务不报错）。
    """
    _req_proj = str(getattr(req, "project", "") or "").strip()
    _cur = _api.CURRENT_PROJECT if isinstance(_api.CURRENT_PROJECT, dict) else {}
    if _req_proj and _req_proj != str(_cur.get("project_name") or "").strip():
        try:
            _snap = _projctx.snapshot_by_name(_req_proj, str(getattr(_api, "REPOSITORY_PATH", "") or ""))
            if _snap is not None:
                return _snap
        except Exception as _pe:
            print(f"[Chat] 目标项目快照构造失败（回退当前项目）: {str(_pe)[:120]}")
    return _projctx.capture(_api.CURRENT_PROJECT)


# 兼容原有对话接口，保证工作台内聊天功能正常
@router.post("/api/chat")
async def chat(req: ChatRequest):
    """主控回合入口（B 方案 2026-12-04）:同一会话串行执行。

    用户消息与「次级回报唤醒」共用同一把会话锁:
    - 回报唤醒由 _wake_worker 在后台线程发起，若当前有回合在跑会排队等待;
    - 用户消息不抢占，等当前回合结束后自然轮到（按用户拍板口径）。
    这样从根上消除"两个主控回合并发执行"导致的双派发/历史交错。
    """
    _api._trace_sched(f"chat_enter session={req.session_id} query={str(req.query)[:40]!r}")
    _api._ensure_diag_watch()
    _t0 = time.time()
    # 【T-271】会话键复合:(project, session_id) → "project::session_id"
    #   不同项目的同名会话各自一把锁 / 各自一份 pending 队列，互不排队、不串消息
    # 【T-275】定时任务静默唤醒:请求带 project → 按该项目解析回合快照与会话键（不切全局 CURRENT_PROJECT）
    _proj_req = _resolve_turn_project(req)
    _skey = _api.session_key(req.session_id, _proj_req.project_name)
    _lk = _api._get_main_turn_lock(_skey)
    if _lk.locked():
        _mid = _api._pending_user_push(_skey, req.query)
        _api._trace_sched(f"user_queued session={req.session_id} key={_skey} id={_mid}")
        try:
            threading.Thread(target=_api._user_queue_fallback, args=(_skey, _mid, req.query),
                             daemon=True, name="user-queue-fallback").start()
        except Exception as _e:
            _api._exc_trace("user_queue_fallback_thread", _e)
        return {"response": "⏳ 你的补充信息已收到，将在当前任务的下一次工具回执时送达主控（若本回合没有工具调用，将在回合结束后送达）。",
                "queued": True, "queued_id": _mid}
    async with _lk:
        _api._trace_sched(f"chat_lock_acquired session={req.session_id} key={_skey} wait={time.time()-_t0:.2f}s")
        return await _chat_impl(req, _skey, _proj_req)

async def _chat_impl(req: ChatRequest, _skey: str = "", _proj_req=None):
    _api._trace_sched(f"impl_start session={req.session_id}")
    # 【T-207】回合级项目上下文快照:请求进入即拍一份 project(name/root/manual_path/file_list)，
    #   本回合后续所有项目相关读写（路径解析/清单/手册/RAG/账本/提示词）只读 _proj；
    #   全局 CURRENT_PROJECT 仍由 switch_project 写回，仅作 UI 默认值，切项目不再影响正在跑的回合。
    # 【T-275】定时任务静默唤醒:请求带 project → 用该项目的回合快照（不改全局 CURRENT_PROJECT）
    _proj = _proj_req if _proj_req is not None else _resolve_turn_project(req)
    # 【T-271】复合会话键:SSE 订阅池 / 停止信号 / pending / 空转计数 统一用 project::session_id
    _skey = _skey or _api.session_key(req.session_id, _proj.project_name)
    # 【PERF-002 阶段二·返工】原此处局部 import asyncio 冗余（全局 L15 已导入），已删除，避免 symtable 误报 is_local=True
    # ⚠️ 工具清单同步提醒（新增工具必须同步，缺一处即故障）
    # 新增工具后，必须同步到 orchestrator.py 的 _execute_tool_sync（次级执行器），
    # 否则次级模型调用会报「❌ 未识别的工具:xxx」
    # 另需同步:tool_template_manager.py 的 FIXED_TEMPLATES（注册表）、
    #         models_config.json 各槽位 fixed_prompt_1（模型声明，JSON 无法写注释需人工核对）
    # 方案A:初始化/重置本轮会话输出快照（供前端切回后按query补齐断线期间丢弃的流式增量）
    _api.SESSION_LAST_OUTPUT[_skey] = {"query": req.query, "reasoning": "", "output": "", "done": False}
    # 判断是否为定时任务触发
    is_scheduler_task = req.session_id == "scheduler_task"
    # 定时任务使用独立会话ID，禁止劫持用户工作台会话，避免污染用户对话流、抢占用户SSE推送通道
    if is_scheduler_task:
        req.session_id = "scheduler_task"
        # 广播一条系统通知到所有活跃工作台会话（仅临时UI气泡，不写历史、不注入推理流）
        _api.broadcast_scheduler_notice(f"⏰ AI 开始执行定时任务:{req.task_name or '定时任务'}")
    # 新对话发起时自动终止同会话的上一个未完成任务:先发送停止信号通知旧任务退出
    # 注意:定时任务不触发停止信号，避免中断用户当前正在进行的对话
    if not is_scheduler_task:
        _api.CHAT_STOP_SIGNALS.add(_skey)
        # 等待最多1秒，直到旧任务完全终止并清理停止信号（旧任务退出时会在finally中自动discard信号）
        for _ in range(10):
            await asyncio.sleep(0.1)
            if _skey not in _api.CHAT_STOP_SIGNALS:
                break
        # 等待结束后主动清理一次停止信号，确保无旧任务场景下信号不会残留导致新任务自终止
        _api.CHAT_STOP_SIGNALS.discard(_skey)
    # 注意:正常运行时集合中无当前session_id，停止信号仅在用户点击停止/新请求发起终止旧任务时才会临时添加
    # 1. 合并当前会话历史+全局持久化历史，自动去重保留最近N轮，重启永不丢失
    # 上下文轮数:使用全局 history_context_rounds（旧 max_chat_rounds 已移除）
    from model_registry import get_slot_config as _get_slot_cfg_hist
    _hist_slot_cfg = _get_slot_cfg_hist(int(getattr(req, "model_slot", 1) or 1)) or {}
    history_rounds = 10 ** 9  # 由压缩阈值控制，不再按轮数截断
    # 向量记忆缓存已下线：上下文统一走账本模式，旧历史恒为空
    session_history = []
    global_history = []
    # 合并去重：相同内容的历史只保留1份，按时间戳排序取最新的N轮
    all_history = session_history + global_history
    seen_content = set()
    unique_history = []
    for item in sorted(all_history, key=lambda x: x["timestamp"]):
        if item["content"] not in seen_content:
            seen_content.add(item["content"])
            unique_history.append(item)
    session_history = unique_history[-history_rounds:] if len(unique_history) >= history_rounds else unique_history
    # 升序:最早的对话在前，最新的在后，保证上下文逻辑正确
    # （unique_history 已按 timestamp 升序排序并取最近 N 条，此处不再反转）
    # 格式转换为会话上下文格式，支持自动注入时间戳
    current_session = []
    _ctx_cfg_hist = {}
    try:
        _ctx_cfg_hist = (_api.load_config().get("context") or {})
    except Exception:
        _ctx_cfg_hist = {}
    show_timestamp = bool(_ctx_cfg_hist.get("show_timestamp_in_context", True))
    for mem in session_history:
            # 拆分用户提问和AI回答
            # 【修复·根因级】兜底赋值:历史里可能存在非"用户问:...\n回答:..."标准格式的记录
            # （例如只有用户侧提问、或内容里含多个"回答:"导致 split 出 3 段以上）。
            # 旧代码在 len(parts) != 2 时不赋值，随后 if show_timestamp 分支直接引用
            # user_content / ai_content → UnboundLocalError → FastAPI 500，
            # 表现为"主控派发过一次任务后，第二次对话直接断开、必须切项目才能再发"。
            # 现改为:先兜底置空，split 成功才覆盖；非标准格式整段作为用户内容，
            #          不生成空字符串的 AI 回复，避免污染上下文。
            user_content = ""
            ai_content = ""
            parts = mem["content"].split("\n回答:")
            if len(parts) == 2:
                user_content = parts[0].replace("用户问:", "")
                ai_content = parts[1]
            else:
                user_content = str(mem.get("content") or "").replace("用户问:", "")
            # 开启时间戳则格式化注入
            if show_timestamp:
                # 时间戳格式:[YYYY-MM-DD HH:MM] 极简显示不占空间
                time_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(mem["timestamp"] / 1000))
                if user_content:
                    user_content = f"[{time_str}] {user_content}"
                if ai_content:
                    ai_content = f"[{time_str}] {ai_content}"
            # 仅在内容非空时入上下文，防止出现 {"role":"assistant","content":""} 这类空消息
            if user_content:
                current_session.append({"role": "user", "content": user_content})
            if ai_content:
                current_session.append({"role": "assistant", "content": ai_content})
    
    # P1:跨轮"完成回灌"——取出本会话所有已结束后台任务的真实结果，成对注入历史之后、当前提问之前；
    # 只进本轮上下文、不写向量记忆库，drain一次性清空，AI下一轮即可看到真实退出码/耗时/日志尾部
    for _done_task in _api.background_task_manager.background_task_manager.drain_pending(req.session_id):
        _done_notice = _api.background_task_manager.background_task_manager.build_pending_notice(_done_task)
        current_session.append({"role": "user", "content": _done_notice})
        current_session.append({"role": "assistant", "content": "已收到该后台任务的真实结果，我将结合退出码与日志向用户汇报或继续后续步骤。"})
    # 新增：记录AI接收用户提问日志
    # 2. 召回记忆：向量记忆已下线，recall_result 恒为空结构（后续逻辑保持不变）
    # 【T-207】项目名取自回合快照，不再读全局 CURRENT_PROJECT
    current_project_name = _proj.project_name or "default"
    _ctx_flags = {}
    try:
        _ctx_flags = (_api.load_config().get("context") or {})
    except Exception:
        _ctx_flags = {}
    recall_result = {"memory_recall": [], "fixed_recall": []}
    trigger_rounds = int(_ctx_flags.get("recall_trigger_rounds", 2) or 2)
    # 会话轮数不足时自动跳过向量召回，避免资源浪费（current_session长度是轮数*2，除以2得到实际轮数）
    if len(current_session) // 2 < trigger_rounds:
        recall_result["memory_recall"] = []
    # 【模块0前置:按模型槽位读配置（人设/3个固定提示）——主对话自动分配 model_slot=1，用户无感】
    from model_registry import get_slot_config as _get_slot_config
    _slot_no = int(getattr(req, "model_slot", 1) or 1)
    _slot_cfg = _get_slot_config(_slot_no) or {}
    _reasoning_mode = _msgctx.get_reasoning_mode(_slot_no)
    _native_mode = _reasoning_mode == _msgctx.REASONING_MODE_NATIVE
    _persona_name = str(_slot_cfg.get("persona_name", "") or "")
    _persona_prompt = str(_slot_cfg.get("persona_prompt", "") or "").strip()
    # 固定召回（工具+预留插槽）拼入系统prompt，不占用上下文配额
    # 【唯一数据源】按模型槽位读 models_config.json 的 fixed_prompt_1/2/3（memory_config.fixed_recall 仅作兜底）
    _slot_fixed_parts = []
    for _fk in ("fixed_prompt_1", "fixed_prompt_2", "fixed_prompt_3"):
        _fv = str(_slot_cfg.get(_fk, "") or "").strip()
        if _fv:
            _slot_fixed_parts.append(_fv)
    if _slot_fixed_parts:
        fixed_prompt = "\n".join(_slot_fixed_parts)
    else:
        fixed_prompt = "\n".join([item["content"] for item in recall_result["fixed_recall"]])
    # 新增:追加已启用插件列表描述
    # 【插件按槽位过滤】enabled_plugins 缺失/非list/空数组 → 全量注入（向后兼容，防误清空致模型裸奔）
    merged_tools = _api.tool_template_manager.get_merged_tool_list()
    _enabled_plugins = _slot_cfg.get("enabled_plugins")
    if isinstance(_enabled_plugins, list) and len(_enabled_plugins) > 0:
        _allowed_plugins = set(str(x) for x in _enabled_plugins)
        _filtered_tools = {}
        for _tid, _tpl in merged_tools.items():
            _pid = str((_tpl.get("plugin_config") or {}).get("plugin_id", _tid))
            if _pid in _allowed_plugins or str(_tid) in _allowed_plugins:
                _filtered_tools[_tid] = _tpl
        merged_tools = _filtered_tools
    plugin_desc = []
    for tool_id, template in merged_tools.items():
        if "plugin_config" in template:
            config = template["plugin_config"]
            # 生成详细的参数描述，让大模型明确每个参数的要求
            param_desc_list = []
            for param in config["parameters"]:
                required_tag = "必填" if param.get("required", False) else "可选"
                param_desc_list.append(f"{param['name']}（{required_tag}，{param['description']}）")
            params_desc = "；".join(param_desc_list)
            trigger_words = "、".join(config.get("trigger_words", []))
            plugin_desc.append(f"【插件】工具名:{config['plugin_id']}，名称:{config['name']}，描述:{config['description']}，参数要求:{params_desc}，触发关键词:{trigger_words}，调用时工具名称必须填写工具名！")
    if plugin_desc:
        fixed_prompt += "\n【可用插件列表】\n" + "\n".join(plugin_desc)
    # 【T-206】原生 tools 模式：把固定提示里的「文本工具协议」段就地改写成原生协议，
    #   让系统提示里只有一套调用协议（不再靠 sys_tail 末尾追加去覆盖前面的文本协议）。
    #   fallback_text 模式（_native_mode=False）逐字不变。
    if _native_mode and fixed_prompt.strip():
        fixed_prompt = _adapt_fixed_prompt_for_native(fixed_prompt)
    # 向量召回记忆拼入上下文头部，不占用会话轮数配额
    memory_prompt = "\n【历史关联记忆召回】召回记忆作为参考\n" + "\n".join([mem["content"] for mem in recall_result["memory_recall"]]) if recall_result["memory_recall"] else ""
    
    # 构造当前开发项目上下文Prompt（仅选中项目时生成，不占用会话轮数配额）
    # 【2026-12-05】按用户口径取消「项目文件清单 + 绝对路径」注入:
    #   早期这么做是因为模型不会主动查文件、常拼错路径；现在模型会自己 read_file/get_project_tree，
    #   继续注入整份清单既占上下文又拖累缓存命中。
    #   默认只保留一行"项目身份"（名称 + 根目录）；要恢复旧行为把 context.inject_project_files 设为 true。
    _proj_files_on = bool((_api.load_config().get("context") or {}).get("inject_project_files", False))
    project_context_prompt = ""
    # 【T-207】项目身份/清单全部取自回合快照 _proj，切项目不影响本回合上下文
    if _proj.project_name:
        project_root = os.path.normpath(_proj.project_root).replace("\\", "/")
        file_list = list(_proj.file_list)
        if not _proj_files_on:
            # 只保留一行项目身份（名称 + 根目录），不注入文件清单
            project_context_prompt = (f"\n【当前项目】{_proj.project_name}"
                                      f"（根目录 {project_root}）\n")
        else:
            # 生成所有文件的标准化绝对路径，统一/分隔符跨平台兼容
            abs_file_list = []
            for rel_path in file_list:
                abs_path = os.path.normpath(os.path.join(project_root, rel_path)).replace("\\", "/")
                # 二次兜底过滤:隔离清单变更后，即使 file_list 尚未重建，也不向 AI 上下文注入被隔离文件
                if _api.file_filter_config.is_isolated_path(abs_path):
                    continue
                abs_file_list.append(abs_path)
            # 拼接上下文内容
            project_context_prompt = "\n========== 当前开发项目上下文 ==========\n"
            project_context_prompt += f"当前开发项目名称:{_proj.project_name}\n"
            project_context_prompt += f"项目根目录完整绝对路径:{project_root}\n"
            project_context_prompt += "项目文件清单（均为标准化绝对路径，可直接调用文件操作工具使用）:\n"
            if not abs_file_list:
                project_context_prompt += "✅ 当前为全局状态，如要进行项目开发请提醒用户选择相关项目，工作台使用项目隔离记忆方式\n"
            else:
                # 文件数超过100个自动截断，避免占用过多上下文Token
                if len(abs_file_list) > 100:
                    show_files = abs_file_list[:100]
                    project_context_prompt += "\n".join([f"- {p}" for p in show_files])
                    project_context_prompt += f"\n... 文件过多，仅显示前100个，可调用get_project_tree获取完整目录树\n"
                else:
                    project_context_prompt += "\n".join([f"- {p}" for p in abs_file_list]) + "\n"
            project_context_prompt += "💡 以上所有文件路径均为标准化绝对路径，统一使用/分隔符，可直接调用文件操作工具使用，无需自行拼接路径\n"
            project_context_prompt += "==================================\n"

    # 4. 拼接记忆到prompt
    # 【sys_tail / sys_head:inject_order 开关】
    # - old:与改造前逐字一致（head=项目上下文+记忆召回；tail=人设+system_prompt+固定召回+角色清单）
    # - new:head=人设+system_prompt+固定召回（含插件）；tail=记忆召回(倒序)+项目上下文+角色清单+规则锚
    _orchestrator_cfg = {}
    try:
        _orchestrator_cfg = _api.load_config().get("orchestrator") or {}
    except Exception:
        _orchestrator_cfg = {}
    _inject_order = str(_orchestrator_cfg.get("inject_order", "new") or "new")

    # 【方案A 2026-12-05】上下文结构:最近 N 轮用真实消息（可缓存），更早的仍走摘要
    _ctx_cfg = {}
    try:
        _ctx_cfg = _api.load_config().get("context") or {}
    except Exception:
        _ctx_cfg = {}
    _real_hist_on = bool(_ctx_cfg.get("real_history", True))
    # 【2026-12-14】取消历史轮数/字符上限：历史只追加，达到 token 阈值由压缩器处理
    _real_rounds = 10 ** 9
    _real_max_chars = 10 ** 9
    _real_msgs = []
    _anchor = 0
    if _real_hist_on:
        try:
            import context_builder as _cb
            _total = len(session_history or [])
            _ctx_key = f"{current_project_name}:{req.session_id}"  # 按项目+会话隔离锚点
            _anchor = _api._ctx_anchor_get(_ctx_key, _total, _real_rounds)
            _slice = list(session_history or [])[_anchor:]
            _real_msgs = _cb.build_real_history_msgs(_slice, rounds=10 ** 6,
                                                     max_chars=_real_max_chars)
            _chars = sum(len(m["content"]) for m in _real_msgs)
            # 超预算 → 整体压缩一次:锚点重新落到最近 N 轮（此后又稳定追加）
            if _chars > _real_max_chars and _total > _real_rounds:
                _anchor = max(0, _total - _real_rounds)
                _api._ctx_anchor_set(_ctx_key, _anchor)
                _real_msgs = _cb.build_real_history_msgs(list(session_history)[_anchor:],
                                                         rounds=10 ** 6, max_chars=_real_max_chars)
                _chars = sum(len(m["content"]) for m in _real_msgs)
                print(f"[CTX] 历史超预算，已压缩并重设锚点 anchor={_anchor}")
            print(f"[CTX] 真实历史 {len(_real_msgs)} 条 / {_chars} 字符（anchor={_anchor}）")
        except Exception as _cb_err:
            print(f"⚠️ 真实历史构造失败（回退摘要）: {_cb_err}")
            _real_msgs = []
            _real_hist_on = False

    # 人设段
    # 【方案B】历史记忆文本块（倒序，最新在前）:new 时放 tail 前部；old 时历史回 messages
    _history_text = ""
    if _inject_order != "old":
        try:
            _history_text = _api._build_history_text(
                (list(session_history or [])[:_anchor] if (_real_msgs and _anchor > 0) else session_history))
        except Exception as _he:
            print(f"⚠️ 历史记忆文本块构造失败（不影响主对话）: {_he}")
            _history_text = ""
    # 【方案B 2026-12-06】消息账本优先:直接复用上一轮实际发送的消息（含工具结果），
    #   让"新一轮请求 = 上一轮请求 + 新消息"，缓存前缀才能连续命中。
    _ledger_on = bool(_ctx_cfg.get("ledger", True))
    # 【2026-12-06】按 token 预算换算字符上限:窗口 × 60% ÷ (1 字符≈1.6 token)
    try:
        _win_tokens = int(
            (_slot_cfg or {}).get("context_window_tokens")
            or _ctx_cfg.get("context_window_tokens", 0)
            or 0
        )
        _ledger_max_cfg = int(_ctx_cfg.get("ledger_max_chars", 400000) or 400000)
        # 账本不再按 60% 窗口裁剪，保留到窗口上限，由压缩器决定何时压
        _ledger_budget = (int(_win_tokens * 1.8) if _win_tokens > 0 else 10 ** 9)
        print(f"[CTX] 账本预算 {_ledger_budget} 字符（窗口 {_win_tokens or '未配置'} token）")
    except Exception:
        _ledger_budget = 400000
    if _ledger_on and _inject_order != "old":
        try:
            import msg_ledger as _ml
            _lm = _ml.load(current_project_name, req.session_id)
            if _lm:
                _real_msgs = _lm
                _history_text = ""   # 账本已含历史，不再拼摘要文本
                print(f"[CTX] 账本历史 {len(_lm)} 条 / {sum(len(str(m.get('content') or '')) for m in _lm)} 字符")
                # 【2026-12-13】token 压力同步压缩：发请求前判断，超阈值才压
                _compaction_announced = False
                try:
                    import context_compactor as _cc
                    import context_compactor_tokens as _cct
                    _win = int(
                        (_slot_cfg or {}).get("context_window_tokens")
                        or _ctx_cfg.get("context_window_tokens", 1000000)
                        or 1000000
                    )
                    _cmp = (_slot_cfg.get("compaction") or {}) if isinstance(_slot_cfg, dict) else {}
                    _ratio = float((_slot_cfg or {}).get("compact_threshold_ratio")
                                   or _cmp.get("threshold_ratio") or 0.7)
                    _retain = float((_slot_cfg or {}).get("compact_retain_ratio")
                                    or _cmp.get("retain_ratio") or 0.2)
                    _sum_cap = int(_cmp.get("summary_max_chars") or 20000)
                    try:
                        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "compaction_events.jsonl"), "a", encoding="utf-8") as _cf:
                            _cf.write(__import__("json").dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event": "enter",
                                                                "msgs": len(_lm), "win": _win, "ratio": _ratio,
                                                                "retain": _retain}, ensure_ascii=False) + "\n")
                    except Exception as _e:
                        _api._exc_trace("compaction_event_log", _e)
                    _api._trace_sched(f"compaction_start session={req.session_id} msgs={len(_lm)}")
                    try:
                        _est_now = _cct.estimate_tokens(_lm)
                        _threshold_now = min(
                            int(_win * float(_ratio or 0.8)),
                            int(_win) - int(_cct.OUTPUT_RESERVE_TOKENS) - int(_cct.SAFETY_TOKENS),
                        )
                        if _est_now > _threshold_now:
                            _compaction_announced = True
                            _api.push_sse_message(_skey, {
                                "type": "context_compacting",
                                "content": "上下文已达到压缩阈值，正在整理并压缩记忆",
                                "before_tokens": _est_now,
                                "threshold": _threshold_now,
                                "window": _win,
                                "timestamp": time.time(),
                            })
                    except Exception as _e:
                        _api._exc_trace("compaction_event_post", _e)
                    _rest = await asyncio.to_thread(
                        _cct.compact_sync, current_project_name, req.session_id,
                        _slot_no, _win, _ratio, _retain,
                        max_summary_chars=_sum_cap)
                    _api._trace_sched(f"compaction_done session={req.session_id}")
                    if _rest is not None:
                        _real_msgs = _rest
                    else:
                        if _compaction_announced:
                            _api.push_sse_message(_skey, {
                                "type": "context_compacted",
                                "ok": False,
                                "content": "记忆压缩未产生摘要，已保留原上下文",
                                "before_tokens": locals().get("_est_now", 0),
                                "timestamp": time.time(),
                            })
                    _dg = _cc.load_digest(current_project_name, req.session_id)
                    if _dg:
                        _real_msgs = [_cc.digest_message(_dg)] + list(_real_msgs)
                    if _rest is not None and _compaction_announced:
                        try:
                            _after_tokens = _cct.estimate_tokens(_rest)
                        except Exception:
                            _after_tokens = 0
                        _api.push_sse_message(_skey, {
                            "type": "context_compacted",
                            "ok": True,
                            "content": "记忆压缩完成，摘要已进入当前上下文",
                            "before_tokens": locals().get("_est_now", 0),
                            "after_tokens": _after_tokens,
                            "summary_chars": len(_dg or ""),
                            "timestamp": time.time(),
                        })
                except Exception as _ce:
                    print(f"⚠️ 主控压缩失败（保留原账本）: {_ce}")
                    if locals().get("_compaction_announced"):
                        _api.push_sse_message(_skey, {
                            "type": "context_compacted",
                            "ok": False,
                            "content": f"记忆压缩失败，已保留原上下文: {str(_ce)[:160]}",
                            "timestamp": time.time(),
                        })
                    try:
                        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "compaction_events.jsonl"), "a", encoding="utf-8") as _cf:
                            _cf.write(__import__("json").dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                                "event": "error", "msg": str(_ce)[:300]},
                                                               ensure_ascii=False) + "\n")
                    except Exception as _e:
                        _api._exc_trace("compaction_event_log_write", _e)
        except Exception as _le:
            print(f"⚠️ 账本读取失败（回退重建）: {_le}")

    _persona_block = ""
    if _persona_prompt:
        _persona_block += f"========== 模型人设（{_persona_name or _slot_cfg.get('display_name', '')}）==========\n{_persona_prompt}\n==================================\n"
    # 固定召回段（fixed_prompt 顶部已拼入插件清单）
    _fixed_block = ""
    if fixed_prompt.strip():
        _fixed_block += "\n========== 固定召回内容 ==========\n"
        _fixed_block += fixed_prompt + "\n"
        _fixed_block += "==================================\n"
    # 工具清单（按槽位 enabled_tools 过滤，空=全部）
    try:
        import tool_registry as _tr
        _mcp_tools = []
        try:
            import mcp_client as _mc
            _mcp_tools = _mc.list_tools_fast()
        except Exception as _mce:
            print(f"⚠️ MCP 工具发现失败（忽略）: {_mce}")
        _extra_tools = list(_mcp_tools or [])
        try:
            import tool_recipes as _trc
            _extra_tools += _trc.render_for_registry()
        except Exception as _tre:
            print(f"⚠️ 配方工具注入失败（忽略）: {_tre}")
        _tools_text = _tr.render((_slot_cfg or {}).get("enabled_tools") or [], extra=_extra_tools)
        _api._trace_sched(f"tools_ready session={req.session_id} count={len(_extra_tools)}")
        if _tools_text.strip():
            _fixed_block += "\n" + _tools_text + "\n"
    except Exception as _tre:
        print(f"⚠️ 工具清单注入失败（不影响对话）: {_tre}")
    # 可派发角色清单段
    _roles_block = ""
    try:
        _dispatchable = [r for r in _api._orch.build_role_pool() if int(r.get("slot", 0) or 0) != _slot_no]
        if _dispatchable:
            _roles_block += "\n========== 可派发角色清单 ==========\n"
            _roles_block += _api._orch.pool_brief(_dispatchable) + "\n"
            _roles_block += "【派发协议】如需把任务派给某角色，请在回复正文中以 @人设名 标记（如 @开发），系统会自动派发。\n"
            _roles_block += "==================================\n"
    except Exception as _rp_err:
        print(f"⚠️ 可派发角色清单注入失败（不影响主对话）: {_rp_err}")

    # 记忆召回（倒序）
    _mem_items = [mem["content"] for mem in recall_result["memory_recall"]]
    _mem_items.reverse()
    _memory_reversed = ""
    if _mem_items:
        _memory_reversed = "\n【历史关联记忆召回】召回记忆作为参考\n" + "\n".join(_mem_items)

    _rule_anchor = "以上规则已在开头完整给出，最后重申：禁正文写工具结果、禁自拼 JSON、禁 reasoning 里放调用。"
    # 【2026-12-14】动态内容统一放当前用户消息尾部，系统头保持稳定（缓存友好）
    _dyn_tail = ""

    if _inject_order == "old":
        sys_tail = _persona_block
        if req.system_prompt:
            sys_tail += req.system_prompt
        sys_tail += _fixed_block
        _dyn_tail += _roles_block
        # 【阶段二】用户确认时提醒主控：先 task_close 归档，再补要点
        try:
            import base_tools as _bt_pc
            import glob as _glob_pc
            _tdir_pc = os.path.join(_bt_pc._work_root(), "项目文档", "任务")
            _pend_pc = []
            for _f_pc in _glob_pc.glob(os.path.join(_tdir_pc, "*.md")):
                try:
                    if "状态: 待确认" in open(_f_pc, encoding="utf-8").read():
                        _pend_pc.append(os.path.basename(_f_pc)[:-3])
                except Exception:
                    continue
            _confirm_words = ("可以了", "确认", "完成", "收口", "定稿", "归档")
            if _pend_pc and any(w in str(req.query or "") for w in _confirm_words):
                sys_tail += (f"\n任务 {','.join(_pend_pc[:3])} 已到「待确认」，等你确认。"
                             f"确认完成后可用 task_close 归档（系统不会自动归档）；要点可在归档后补。\n")
        except Exception as _pc_e:
            print(f"[CTX] 待确认任务提醒注入失败（忽略）: {str(_pc_e)[:100]}")
        sys_head = ""
        if project_context_prompt.strip():
            sys_head += project_context_prompt
        if memory_prompt.strip():
            sys_head += memory_prompt + "\n"
    else:
        sys_head = _persona_block
        if req.system_prompt:
            sys_head += req.system_prompt
        sys_head += _fixed_block
        if _real_msgs:
            try:
                import context_builder as _cb2
                sys_head += "\n" + _cb2.real_history_marker() + "\n"
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
        sys_tail = ""
        if _history_text.strip():
            sys_tail += _history_text + "\n"
        if _memory_reversed.strip():
            sys_tail += _memory_reversed + "\n"
        if project_context_prompt.strip():
            sys_tail += project_context_prompt
        _dyn_tail += _roles_block
        sys_tail += "\n" + _rule_anchor + "\n"
    # 【2026-12-04】注入「进行中任务」:主控据此避让忙碌角色、回答"在跑什么"。
    try:
        _dyn_tail += _api._build_running_tasks_block()
    except Exception as _rbe:
        print(f"⚠️ 进行中任务注入失败（不影响主对话）: {_rbe}")
    # 【2026-12-08】系统通知（合并注入，不占对话轮次、不唤醒）
    try:
        import system_notice as _sn2
        _notices = _sn2.take(current_project_name)
        if _notices:
            _dyn_tail += "\n========== 系统通知 ==========\n"
            for _nt in _notices[:5]:
                _dyn_tail += f"- {_nt}\n"
            _dyn_tail += "==================================\n"
    except Exception as _ne2:
        print(f"⚠️ 系统通知注入失败（不影响对话）: {_ne2}")
    # 【2026-12-06】未完成卡片链提醒
    try:
        _dyn_tail += _api._build_card_chains_block()
    except Exception as _cbe:
        print(f"⚠️ 卡片链注入失败（不影响主对话）: {_cbe}")
    # 【历史对话】不再拼成字符串塞进 system（原「最近N轮对话」段已删除），
    # 改为下方 conv_msgs 构造的真实 user/assistant 消息对，保证历史在前、身份规则在后紧邻生成
    # 【T-206】原生模式下协议已在 fixed_prompt 里就地替换（见 _adapt_fixed_prompt_for_native），
    #   这里不再追加第二套说明，避免"前面文本协议 + 末尾追加覆盖"的两套并存。

    # 4. 先打印调试上下文，再调用模型推理
    # 调试用:打印最终传给模型的两段 system（head/tail），不需要可以注释
    print("\n========== 传给AI的完整上下文(sys_head) ==========\n", sys_head, "\n=======================================\n")
    print("\n========== 传给AI的完整上下文(sys_tail) ==========\n", sys_tail, "\n=======================================\n")
    # 附件智能分流处理：自动判断直传/工具调用
    content_list = [{"type": "text", "text": req.query}]
    use_direct_mode = False # 标记是否使用直传模式
    _image_hints = []  # 【多图修正】收集所有图片附件的提示文案，循环结束后统一前置，避免后图覆盖前图提示导致顺序颠倒
    
    if req.attachments:
        for att in req.attachments:
            ext = att['ext'].lower()
            size = att['size']
            local_path = att['local_path']
            original_name = att['original_name']
            
            # 判断是否符合图片直传条件
            if ext in _api.DIRECT_UPLOAD_CONFIG['image']['exts'] and size <= _api.DIRECT_UPLOAD_CONFIG['image']['max_size']:
                use_direct_mode = True
                # 【多图修正】每张图片各收集一条提示（顺序即发送顺序），循环结束后统一前置到提问原文上方
                # 图片本体不再写入账本；提示文本保留只读路径，便于后续按需重新读取。
                _image_hints.append(f"{original_name}（本地路径:{local_path}）")
                # 图片转base64直传
                with open(local_path, "rb") as f:
                    base64_data = base64.b64encode(f.read()).decode('utf-8')
                    content_list.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:image/{ext};base64,{base64_data}"}
                    })
            # 判断是否符合文本文件直传条件
            elif ext in _api.DIRECT_UPLOAD_CONFIG['text']['exts'] and size <= _api.DIRECT_UPLOAD_CONFIG['text']['max_size']:
                # 文本文件直接读内容拼到提问
                with open(local_path, "r", encoding="utf-8", errors="ignore") as f:
                    text_content = f.read()
                content_list[0]['text'] = f"📎 上传的文件【{original_name}】内容：\n```\n{text_content}\n```\n\n用户提问：{content_list[0]['text']}"
            # 不符合直传条件，传路径给AI调用工具
            else:
                content_list[0]['text'] = f"📎 上传的文件【{original_name}】本地路径:{local_path}\n请调用对应工具读取文件内容后响应用户提问。\n\n用户提问:{content_list[0]['text']}"
        # 【多图修正】所有附件处理完毕后统一前置图片提示:每张图独立一行，顺序与发送顺序一致（图A→图B→→原文）
        if _image_hints:
            _hint_block = "\n".join([f"（用户上传了图片【{_n}】）" for _n in _image_hints])
            content_list[0]['text'] = f"{_hint_block}\n\n{content_list[0]['text']}"
    
    # CTX-ORDER-001:会话累积区（历史正序 + 当前用户消息），工具结果跨轮追加于此，永不清空
    # messages 每轮由 _compose_chat_messages 临时组装，保证末尾 system（身份+工具+规则）恒紧邻生成
    conv_msgs = []
    # 【方案B】new:历史记忆已转文本块放 tail，messages 只装当前任务；old:历史回 messages（改造前口径）
    if _inject_order == "old":
        if _api.ENABLE_SHORT_CONTEXT and current_session:
            for _m in current_session:
                if isinstance(_m, dict) and _m.get("role") in ("user", "assistant") and _m.get("content"):
                    conv_msgs.append({"role": _m["role"], "content": _m["content"]})
    if _real_msgs:
        conv_msgs.extend(_real_msgs)
    if _dyn_tail.strip():
        content_list[0]['text'] = (content_list[0].get('text') or "") + "\n\n" + _dyn_tail
    conv_msgs.append({"role": "user", "content": content_list if use_direct_mode else content_list[0]['text']})

    # 【2026-12-04】按轮留存本轮的模型原文，供派发时挑选「含任务单/@角色」的那一轮。
    #   原实现把多轮文本 + 工具调用 JSON 全量累积进 response 后整段派发，
    #   次级模型会照抄前面的格式；这里只用于挑选，不改落盘与展示口径。
    _round_texts = []
    _early_dispatched = False  # 【T-205】原生模式轮内已提前派发 → 结尾不再重复派发

    # 从槽位配置读取每轮回复最大次数（承接页面「回复上限」语义 max_reply_rounds），缺失时回退 20
    config = _api.load_config()
    max_tool_calls = int(_slot_cfg.get("max_reply_rounds", 20) or 20) if _slot_cfg else int(config.get("max_reply_rounds", 20) or 20)
    current_calls = 0
    response = ""
    last_tool_calls = [] # 记录最近2次工具调用，检测重复调用死循环
    consecutive_errors = 0 # 连续错误计数，超过2次自动停止
    _usage_snapshot = None  # 最近一次 usage
    # 【2026-12-06】按次累加:一轮可能有多回工具调用，之前只记最后一次导致用量被低估
    _usage_total = {"prompt": 0, "completion": 0, "hit": 0, "miss": 0, "calls": 0}
    current_round = 1  # 记录当前交互轮次
    structured_content = ""  # 存储结构化的交互内容，用于记忆写入
    _empty_body_retried = False
    _native_retry = 0
    _loop_retry_count = 0
    while current_calls < max_tool_calls:
        # CTX-ORDER-001:每轮调用模型前重新组装 messages（末尾 system 恒紧邻生成）
        messages = _api._compose_chat_messages(sys_head, conv_msgs, sys_tail, _api.SUPPORT_MULTI_SYSTEM)
        # 内部消息使用 reasoning/tool_calls 字段；真正发往 provider 时再按模式转换。
        messages = _msgctx.to_provider_messages(messages, _reasoning_mode)
        # 连续50次错误自动停止，避免死循环
        if consecutive_errors >= 50:
            response += "\n⚠️ 已连续50次执行错误，自动停止当前任务，请检查指令是否正确。"
            break
        # 检查是否收到停止信号，收到立即终止整个任务
        if _skey in _api.CHAT_STOP_SIGNALS:
            response += "\n\n[已手动终止输出]"
            break
        try:
            # 模型推理（按模型槽位调用独立客户端:api_url/model_name/api_key/timeout/temperature/max_tokens 全部来自 models_config.json）
            # AI思考模式开关:开启（thinking=True）时通过 extra_body 透传 reasoning_effort="high" 驱动深度思考；
            # 关闭时完全不带该参数（而非传 None），避免部分推理客户端拒绝空值导致调用失败
            # 【甲+乙】标准 OpenAI SDK 的 chat.completions.create() 不认顶层 reasoning_effort（会抛 unexpected keyword argument）；
            #   甲:统一放进 extra_body 官方透传口子，网关不认也仅是无害参数，不报错；
            #   乙:万一某客户端连 extra_body 都不支持 → try/except TypeError 去掉该参数原样重试一次，兜底绝不崩。
            _reasoning_on = bool(getattr(req, "thinking", False))
            from model_registry import get_client as _get_slot_client
            _slot_client = _get_slot_client(_slot_no)
            _slot_max_tokens = int(_slot_cfg.get("max_tokens", 0) or 0)
            try:
                import cache_diag as _cd_main
                _cd_main.record(getattr(req, "model_slot", 1), req.session_id, messages, tag="main")
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _api._exc_trace("opt_import", _e)
            if current_calls == 0:
                _api._trace_sched(f"model_call_start session={req.session_id}")
            _slot_call_kwargs = {
                "model": _slot_cfg.get("model_name", ""),
                "messages": messages,
                "temperature": float(_slot_cfg.get("temperature", 0.5) or 0.5),
                "top_p": 0.9,
                "stream": True,
                "stream_options": {"include_usage": True},
                "timeout": int(_slot_cfg.get("timeout", 200) or 200),
            }
            if _slot_max_tokens > 0:
                _slot_call_kwargs["max_tokens"] = _slot_max_tokens
            if _reasoning_on:
                # 双保险口径:方舟（doubao-seed 系）认 thinking；OpenAI 系认 reasoning_effort；互不认均为无害透传
                _slot_call_kwargs["extra_body"] = {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
            if _native_mode:
                _slot_call_kwargs["tools"] = _native_tools_mod.build_native_tools(_slot_no)
            # 【2026-12-05】统一容错:任何可选参数（stream_options / extra_body）不被支持时，
            #   去掉该参数原样重试一次，绝不因为"想统计用量"而让整轮对话失败。
            async def _create_stream_with(kw):
                return await asyncio.to_thread(lambda: _slot_client.chat.completions.create(**kw))

            # 流式连接尚未建立时也要能响应用户中断：上游 create() 可能长时间不返回，
            # 不能等第一个 chunk 才检查停止信号。
            async def _create_stream_with_stop(kw):
                _ctask = asyncio.create_task(_create_stream_with(kw))
                while not _ctask.done():
                    if _skey in _api.CHAT_STOP_SIGNALS:
                        _ctask.cancel()
                        def _consume_cancelled(_t):
                            try:
                                _t.exception()
                            except Exception as _e:
                                _api._exc_trace("consume_cancelled_exc", _e)
                        _ctask.add_done_callback(_consume_cancelled)
                        return None
                    await asyncio.sleep(0.2)
                return await _ctask

            try:
                output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                if output_stream is not None and current_calls == 0:
                    _api._trace_sched(f"model_stream_open session={req.session_id}")
            except Exception as _call_err:
                _emsg = str(_call_err)
                _dropped = False
                if "stream_options" in _emsg:
                    _slot_call_kwargs.pop("stream_options", None)
                    _dropped = True
                if _reasoning_on and ("reasoning_effort" in _emsg or "extra_body" in _emsg or "thinking" in _emsg):
                    _slot_call_kwargs.pop("extra_body", None)
                    _dropped = True
                if _dropped:
                    print(f"⚠️ 部分调用参数不被支持，已去掉后重试:{_emsg[:120]}")
                    output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                elif any(k in _emsg.lower() for k in
                         ("context length", "context_length", "maximum context", "too long",
                          "context window", "tokens exceed")):
                    # 【2026-12-06】超窗自动压缩:保留 system + 最近 40 条，砍半账本后重试一次
                    _all_msgs = list(_slot_call_kwargs.get("messages") or [])
                    _sys_msgs = [m for m in _all_msgs if isinstance(m, dict) and m.get("role") == "system"]
                    _tail_msgs = _all_msgs[-40:] if len(_all_msgs) > 40 else _all_msgs
                    _slot_call_kwargs["messages"] = _sys_msgs + _tail_msgs
                    try:
                        import msg_ledger as _mlc
                        _mlc.save(current_project_name, req.session_id,
                                  _slot_call_kwargs["messages"],
                                  max_chars=10 ** 9)
                    except Exception as _e:
                        _api._exc_trace("compact_ledger_save", _e)
                    print(f"⚠️ 上下文超窗，已压缩到 {len(_slot_call_kwargs['messages'])} 条后重试:{_emsg[:120]}")
                    output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                else:
                    raise

            if output_stream is None:
                print(f"[API] 模型连接建立前收到停止信号（session={req.session_id}）")
                break

            current_response = ""
            _manual_stop = False
            _loop_hit = None
            _usage_snapshot = None
            current_calls += 1
            # 流式接收输出，逐块推送前端
            reasoning_content = ""
            _native_tool_acc = {}
            
            # 用独立线程执行同步流式生成器，主事件循环只 await 队列，避免同步 next() 独占事件循环导致全站卡死
            _chunk_queue = asyncio.Queue()
            _consumer_loop = asyncio.get_running_loop()
            _chunk_sentinel = object()
            _stream_stop = threading.Event()

            def _produce_chunks():
                try:
                    for _chunk in output_stream:
                        if _stream_stop.is_set():
                            break
                        _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, _chunk)
                except Exception as _err:
                    _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, ("__stream_error__", _err))
                finally:
                    _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, _chunk_sentinel)

            _producer_thread = threading.Thread(target=_produce_chunks, daemon=True)
            _producer_thread.start()

            # 【2026-12-06】流式卡住检测:上游只发了 usage 却不结束流时，避免线程永久等待
            try:
                _stall_sec = int((_api.load_config().get("llm") or {}).get("stream_stall_sec", 180) or 180)
            except Exception:
                _stall_sec = 180
            _last_chunk_at = time.time()
            while True:
                # 等待 chunk 时也轮询停止信号；否则上游迟迟不返回首块时，
                # 用户点中断后界面会一直停在“连接中”，新消息还会被当成补充信息排队。
                if _skey in _api.CHAT_STOP_SIGNALS:
                    _stream_stop.set()
                    _manual_stop = True
                    break
                try:
                    chunk = await asyncio.wait_for(_chunk_queue.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    if time.time() - _last_chunk_at < _stall_sec:
                        continue
                    # 【2026-12-06 P0】RAG 建索引期间不判卡住（避免误杀正常任务）
                    try:
                        import rag_manager as _rm
                        _rag_busy = bool(_rm.rag_busy())
                    except Exception:
                        _rag_busy = False
                    if _rag_busy:
                        print(f"[LLM] {_stall_sec}s 无输出，但 RAG 正在建索引，继续等待（槽位 {_slot_no}）")
                        continue
                    _stream_stop.set()
                    print(f"⚠️ 模型流式输出卡住超过 {_stall_sec}s（槽位 {_slot_no}），按中断处理")
                    raise RuntimeError(f"模型流式输出卡住超过 {_stall_sec}s（上游未结束流）")
                _last_chunk_at = time.time()
                if current_calls == 0 and not locals().get("_first_chunk_traced"):
                    _first_chunk_traced = True
                    _api._trace_sched(f"model_first_chunk session={req.session_id}")
                if chunk is _chunk_sentinel:
                    break
                if isinstance(chunk, tuple) and len(chunk) == 2 and chunk[0] == "__stream_error__":
                    raise chunk[1]
                # 检查停止信号，收到立即终止流式输出
                if _skey in _api.CHAT_STOP_SIGNALS:
                    _stream_stop.set()
                    _manual_stop = True
                    break
                # 兼容 OpenAI SDK 对象（ChatCompletionChunk）与 dict 两种返回形态:SDK 对象属性访问优先，dict 下标兜底
                # （切换 get_client(slot) 后返回的是 SDK 对象，chunk["choices"] 会抛 not subscriptable）
                _u = getattr(chunk, "usage", None)
                if _u is None and isinstance(chunk, dict):
                    _u = chunk.get("usage")
                if _u:
                    # 只保留当前流最后一个 usage 快照。部分兼容接口会在每个
                    # chunk 都返回累计 usage，逐块累加会把一次调用放大几百倍。
                    _usage_snapshot = _u
                _choices = getattr(chunk, "choices", None)
                if _choices is None and isinstance(chunk, dict):
                    _choices = chunk.get("choices") or []
                if not _choices:
                    continue
                _choice = _choices[0]
                _delta = getattr(_choice, "delta", None)
                if _delta is None and isinstance(_choice, dict):
                    _delta = _choice.get("delta")
                if _delta is None:
                    continue
                delta_content = (getattr(_delta, "content", None) if not isinstance(_delta, dict) else _delta.get("content")) or ""
                # 直接读取模型返回的专用思考内容字段（豆包/深度思考模型原生支持，无需自己解析<|im_start|>标签）
                delta_reasoning = (getattr(_delta, "reasoning_content", None) if not isinstance(_delta, dict) else _delta.get("reasoning_content")) or ""
                # 原生 tools 模式：累计流式 tool_calls（按 index 合并 name/arguments）。
                delta_tool_calls = (getattr(_delta, "tool_calls", None) if not isinstance(_delta, dict) else _delta.get("tool_calls")) or []
                for _tc in delta_tool_calls:
                    try:
                        if isinstance(_tc, dict):
                            _tidx = int(_tc.get("index", 0) or 0)
                            _tid = str(_tc.get("id") or "")
                            _tfn = _tc.get("function") or {}
                            _tname = str(_tfn.get("name") or "") if isinstance(_tfn, dict) else ""
                            _targs = str(_tfn.get("arguments") or "") if isinstance(_tfn, dict) else ""
                        else:
                            _tidx = int(getattr(_tc, "index", 0) or 0)
                            _tid = str(getattr(_tc, "id", "") or "")
                            _tfn = getattr(_tc, "function", None)
                            _tname = str(getattr(_tfn, "name", "") or "") if _tfn is not None else ""
                            _targs = str(getattr(_tfn, "arguments", "") or "") if _tfn is not None else ""
                        _acc = _native_tool_acc.setdefault(_tidx, {"id": "", "name": "", "arguments": ""})
                        if _tid:
                            _acc["id"] = _tid
                        if _tname:
                            _acc["name"] = _tname
                        if _targs:
                            _acc["arguments"] += _targs
                    except Exception:
                        pass
                current_response += delta_content
                
                # 推送思考内容（增量推送，无需等全部输出完）
                if delta_reasoning:
                    reasoning_content += delta_reasoning
                    _api.push_sse_message(_skey, {
                        "type": "ai_reasoning",
                        "content": delta_reasoning,
                        "timestamp": time.time()
                    })
                
                # 推送实时正式内容（永远不会被思考逻辑打断，代码里的<|im_start|>字符串再也不会被误判）
                if delta_content:
                    _api.push_sse_message(_skey, {
                        "type": "ai_output_stream",
                        "content": delta_content,
                        "timestamp": time.time()
                    })

                # 思考/正文退化重复检测：模型持续输出重复字符或短模式时，
                # 不等待上游自然结束，立即中止本轮流。
                if not _loop_hit:
                    _loop_hit = _api._loop_guard.detect_repetition(reasoning_content, "reasoning")
                if not _loop_hit:
                    _loop_hit = _api._loop_guard.detect_repetition(current_response, "content")
                if _loop_hit:
                    _stream_stop.set()
                    break
                
                # 不在 finish_reason 处提前退出：OpenAI/部分兼容渠道会在 finish_reason
                # 之后再补一个只带 usage 的 chunk。提前 break 会导致主控用量和
                # prompt_cache_hit_tokens 丢失，统计看板只剩次级模型记录。
            # 通知生产者线程停止，释放底层流式连接
            _stream_stop.set()

            # 当前 API 调用结束后只记一次真实用量（取最后一个累计快照）。
            if _usage_snapshot is not None:
                try:
                    import usage_stats as _us_call
                    _uv = _us_call.extract_usage(_usage_snapshot)
                    _usage_total["prompt"] += _uv["prompt"]
                    _usage_total["completion"] += _uv["completion"]
                    _usage_total["hit"] += _uv["hit"]
                    _usage_total["miss"] += _uv["miss"]
                    _usage_total["calls"] += 1
                    _us_call.record(
                        slot=_slot_no,
                        model=str(_slot_cfg.get("model_name", "")),
                        prompt_tokens=_uv["prompt"],
                        completion_tokens=_uv["completion"],
                        cache_hit=_uv["hit"],
                        cache_miss=_uv["miss"],
                        source="api_call",
                        session_id=req.session_id,
                        calls=1,
                    )
                except Exception as _e:
                    if not isinstance(_e, ModuleNotFoundError):
                        _api._exc_trace("opt_import", _e)

            if _manual_stop:
                # 用户主动中断：不继续解析/执行本轮半截工具调用。
                response += current_response
                print(f"[API] 用户手动中断模型输出（session={req.session_id}）")
                break

            if _loop_hit:
                _loop_kind = str(_loop_hit.get("kind") or "repeat")
                _loop_msg = (
                    "检测到思考输出连续重复（" + _loop_kind + "），已中止本轮。"
                    if _loop_hit.get("source") == "reasoning"
                    else "检测到回复输出连续重复（" + _loop_kind + "），已中止本轮。"
                )
                _will_retry = _loop_retry_count < 1
                _api.push_sse_message(_skey, {
                    "type": "ai_loop_detected",
                    "content": _loop_msg,
                    "source": _loop_hit.get("source"),
                    "kind": _loop_kind,
                    "retry": _will_retry,
                    "timestamp": time.time(),
                })
                if _will_retry:
                    _loop_retry_count += 1
                    # 只把简短纠正反馈给模型；绝不把重复出来的大段内容回灌上下文。
                    conv_msgs.append({
                        "role": "system",
                        "content": (
                            "【系统检测】上一轮思考/回复出现连续重复，已被中止。"
                            "请重新分析当前任务，只输出简洁结论和必要的下一步，"
                            "避免重复输出同一字符或同一段内容。"
                        ),
                    })
                    print(f"[API] 检测到输出循环，已中止并重试（session={req.session_id}）")
                    continue
                response += "\n\n⚠️ " + _loop_msg
                print(f"[API] 检测到输出循环，重试后仍重复，停止（session={req.session_id}）")
                break
            
            # 最后推送完整的正式内容，对齐原有逻辑
            _api.push_sse_message(_skey, {
                "type": "ai_output",
                "content": current_response.strip(),
                "timestamp": time.time()
            })

            if _native_mode:
                _native_calls = []
                for _nidx in sorted(_native_tool_acc):
                    _nc = _native_tool_acc[_nidx]
                    if not _nc.get("name"):
                        continue
                    _native_calls.append({
                        "id": str(_nc.get("id") or f"call_{current_calls}_{_nidx}"),
                        "type": "function",
                        "function": {
                            "name": str(_nc.get("name") or ""),
                            "arguments": str(_nc.get("arguments") or "{}"),
                        },
                    })
                if _native_calls:
                    # 【T-205】任务单与工具调用同轮出现时，派发不再等整个工具循环结束:
                    #   本轮正文已有完整任务单就立刻派发，避免"先跑完所有工具轮、最后才派"的延迟与丢单。
                    if ("【派发】" in str(current_response or "")
                            and "【/派发】" in str(current_response or "")):
                        try:
                            if _dispatch_from_response(req, str(current_response or ""),
                                                       [str(current_response or "")], current_project_name):
                                _early_dispatched = True
                                print("[Dispatch] 原生模式轮内提前派发完成（不等工具循环结束）")
                        except Exception as _ed:
                            print(f"[Dispatch] 轮内提前派发失败（已忽略）: {_ed}")
                    # 原生模式：assistant 保留完整 reasoning + tool_calls；工具结果走 role=tool。
                    conv_msgs.append(_msgctx.assistant_message(
                        current_response, reasoning_content, _native_calls, _reasoning_mode))
                    response += current_response
                    try:
                        import orchestrator as _orch_native
                    except Exception as _one:
                        _orch_native = None
                    for _ncall in _native_calls:
                        _nname = str((_ncall.get("function") or {}).get("name") or "")
                        _nargs_raw = str((_ncall.get("function") or {}).get("arguments") or "{}")
                        _nres = ""
                        try:
                            _nargs = json.loads(_nargs_raw) if _nargs_raw.strip() else {}
                            if not isinstance(_nargs, dict):
                                _nargs = {}
                        except Exception as _nje:
                            _nargs = {}
                            _nres = f"❌ 原生工具参数不是合法 JSON: {str(_nje)[:160]}"
                        if not _nres:
                            try:
                                if _orch_native is None:
                                    _nres = "❌ 原生工具执行器不可用"
                                else:
                                    _nres = await asyncio.to_thread(
                                        _orch_native._execute_tool_sync, _nname, _nargs, req.session_id)
                            except Exception as _nte:
                                _nres = f"❌ 原生工具执行异常: {str(_nte)[:200]}"
                        conv_msgs.append(_msgctx.tool_message(str(_nres or ""), str(_ncall.get("id") or ""), _nname))
                    continue
                # 正常最终回答：整段 reasoning 与正文分别保存。
                if current_response.strip():
                    conv_msgs.append(_msgctx.assistant_message(
                        current_response, reasoning_content, None, _reasoning_mode))
                    response += current_response
                break

            all_exec_results = []
            # 新增:处理纯文本格式的工具调用请求，自动转换为模板生成的合法JSON指令
            import re
            # 【P0 兜底 2026-10-12】解析前先做一次"未闭合补足":AI 输出可能被模型/网络原生截断，
            #   或 AI 漏写结束标记 → 下方全量匹配会把这部分块静默丢弃 → 文件没写成 / 任务中断。
            #   这里只补结束标记、不补内容；残缺内容由 AI 在回读校验环节自行发现并续写剩余部分。
            # 严格协议模式：检测到原生工具调用 → 不执行，要求模型用平台格式重发
            try:
                import tool_protocol_guard as _tpg
                _native = _tpg.detect_native_tool_call(current_response)
                if _native and not _tpg.has_platform_block(current_response):
                    _native_retry += 1
                    if _native_retry > 2:
                        _raw_snip = str(_native.get("snippet") or "")[:400]
                        response = (f"❌ 模型未按工具协议输出（{_native.get('format')}）。\n"
                                    f"原始片段：\n{_raw_snip}\n"
                                    "请改用平台格式，或换一个支持文本工具协议的模型。")
                        break
                    # 历史去污：不把原生调用原文留在对话里，避免模型下一轮模仿
                    conv_msgs.append({"role": "assistant",
                                      "content": "[原生工具调用已拦截，已要求改用平台格式]"})
                    conv_msgs.append({"role": "user",
                                      "content": _tpg.correction_message(str(_native.get("format")))})
                    print(f"[API] 原生工具协议({_native.get('format')})，已要求重发 {_native_retry}/2")
                    continue
            except Exception as _tpg_e:
                print(f"[API] 协议检测失败（忽略）: {_tpg_e}")
            _autoclosed_response, _autoclose_padded = _api._autoclose_tool_blocks(current_response)
            if _autoclose_padded > 0:
                # 未补足时函数返回原文，此分支不进入，行为与改动前 100% 一致
                current_response = _autoclosed_response
                # 提示不带❌前缀，不参与连续错误计数，避免长任务被连续误杀
                all_exec_results.append(
                    f"⚠️ 系统检测到本轮回复中有 {_autoclose_padded} 个工具块缺少结束标记，"
                    "已在解析前自动补全（仅补标记，不补内容）。"
                    "如本轮写入结果不完整，请对本轮工具执行结果进行回读校验，并继续补写剩余内容。"
                )
            # [A2B-B] 成对代码围栏保护:反引号内不参与识别，识别后逐块还原
            _a2b_fence_store = []
            def _a2b_fence_hide(_m):
                _a2b_fence_store.append(_m.group(0))
                return "__A2B_FENCE_" + str(len(_a2b_fence_store) - 1) + "__"
            _a2b_scan_text = re.sub(r"```[\s\S]*?```", _a2b_fence_hide, current_response)
            # [A2B-A] 结构校验:块内首个非空行必须是 工具名称<冒号>xxx，否则静默丢弃
            _a2b_tk_o = chr(0x3010) + "工具调用" + "开始" + chr(0x3011)
            _a2b_tk_c = chr(0x3010) + "工具调用" + "结束" + chr(0x3011)
            _a2b_colon = chr(0xFF1A)
            # 【2026-10-12 切块口径统一】由"非贪婪正则"改为"行首独占逐行扫描":
            #   正则 .*? 会把相邻两个块跨块合并成一个大块（首行变成叙述文字）→ 结构校验整批丢弃。
            #   改为与补全器同一套口径（行 strip 后与标记整行全等才算起止），保证每块首行即工具名。
            _a2b_raw = []
            _a2b_in_block = False
            _a2b_buf = []
            for _a2b_scan_line in _a2b_scan_text.splitlines():
                _a2b_s = _a2b_scan_line.strip()
                if _a2b_s == _a2b_tk_o:
                    _a2b_in_block = True
                    _a2b_buf = []
                elif _a2b_s == _a2b_tk_c:
                    if _a2b_in_block:
                        _a2b_raw.append("\n".join(_a2b_buf))
                        _a2b_in_block = False
                        _a2b_buf = []
                elif _a2b_in_block:
                    _a2b_buf.append(_a2b_scan_line)
            tool_blocks = []
            for _a2b_b in _a2b_raw:
                _a2b_b_restored = re.sub(r"__A2B_FENCE_(\d+)__", lambda _m: _a2b_fence_store[int(_m.group(1))], _a2b_b)
                _a2b_first = ""
                for _a2b_ln in _a2b_b_restored.splitlines():
                    if _a2b_ln.strip():
                        _a2b_first = _a2b_ln.strip()
                        break
                if re.match("^工具名称[" + _a2b_colon + r":]\s*\w+", _a2b_first):
                    tool_blocks.append(_a2b_b_restored)
            # 初始化待执行指令列表，仅接收自定义标记解析出来的合法指令
            json_blocks = []
            
            for block_content in tool_blocks:
                block_content = block_content.strip()
                tool_name = ""
                params = {}
                parse_success = False
                # 提取工具名
                tool_name_match = re.search(r'工具名称[：:]\s*(\w+)', block_content)
                if not tool_name_match:
                    all_exec_results.append('❌ 工具指令解析失败：缺少工具名称字段')
                    continue
                tool_name = tool_name_match.group(1).strip()
                # 提取参数列表
                params_match = re.search(r'参数列表[：:]\s*(.*)', block_content, re.S)
                if not params_match:
                    all_exec_results.append(f'❌ 工具指令解析失败：{tool_name}缺少参数列表字段')
                    continue
                params_str = params_match.group(1).strip()
                params = {}
                parse_success = False
                # 【FIX-MCP-SCHEMA-PARSE-001】MCP 参数名集合（解析前准备）
                _mcp_schema_names = None
                _mcp_required_names = []
                _mcp_unknown_keys = []

                # ========== 分通道解析：高风险编辑类工具走专用稳定通道，其他走通用灵活通道 ==========
                if tool_name in ("edit_file", "create_file"):
                    # 编辑专用解析通道：100%稳定优先，核心长参数直接按位置提取，杜绝内容误截断
                    try:
                        # 仅预处理短参数部分的全角冒号，长内容完全保留原始字符
                        params_str_norm = params_str.replace('：', ':', 50)
                        if tool_name == "edit_file":
                            # 提取短参数:file_name、operation
                            fn_match = re.search(r'^[ \t]*file_name[：:][ \t]*(.*?)(?=\n[ \t]*(operation|gzt_anchor|gzt_newtext|target_block|content)[：:]|\Z)', params_str_norm, re.S | re.M)
                            if fn_match:
                                params["file_name"] = fn_match.group(1).strip()
                            op_match = re.search(r'^[ \t]*operation[：:][ \t]*(.*?)(?=\n[ \t]*(gzt_anchor|gzt_newtext|target_block|content)[：:]|\Z)', params_str_norm, re.S | re.M)
                            if op_match:
                                params["operation"] = op_match.group(1).strip()
                            # 提取gzt_anchor:从gzt_anchor:后到gzt_newtext:前/块结束的所有内容，完全保留原始格式
                            tb_match = re.search(r'^[ \t]*gzt_anchor[：:][ \t]*(.*?)(?=\n[ \t]*gzt_newtext[：:]|\Z)', params_str_norm, re.S | re.M)
                            if tb_match:
                                tb_content = tb_match.group(1)
                                # 修复:如果内容以换行开头，去掉第一个换行符（保留后续缩进）
                                if tb_content.startswith('\n'):
                                    tb_content = tb_content[1:]
                                params["gzt_anchor"] = tb_content.rstrip('\n')
                            # 提取gzt_newtext:从gzt_newtext:后一直到块结束，一字不差保留
                            ct_match = re.search(r'^[ \t]*gzt_newtext[：:](.*)', params_str_norm, re.S | re.M)
                            if ct_match:
                                ct_content = ct_match.group(1)
                                # 修复:如果内容以换行开头，去掉第一个换行符（保留后续缩进）
                                if ct_content.startswith('\n'):
                                    ct_content = ct_content[1:]
                                params["gzt_newtext"] = ct_content.rstrip('\n')
                            # 校验必填参数:非首尾插入操作必须有gzt_anchor
                            op = params.get("operation", "")
                            required_params = ["file_name", "operation"]
                            if op not in ("insert_start", "insert_end"):
                                required_params.append("gzt_anchor")
                            parse_success = all(k in params for k in required_params)
                        
                        elif tool_name == "create_file":
                            # 提取短参数:path、is_dir
                            p_match = re.search(r'^[ \t]*path[：:][ \t]*(.*?)(?=\n[ \t]*(is_dir|gzt_newtext|content)[：:])', params_str_norm, re.S | re.M)
                            if p_match:
                                params["path"] = p_match.group(1).strip()
                            id_match = re.search(r'^[ \t]*is_dir[：:][ \t]*(.*?)(?=\n[ \t]*(?:gzt_newtext|content)[：:]|$)', params_str_norm, re.S | re.M)
                            if id_match:
                                id_val = id_match.group(1).strip()
                                # 专用通道内完成布尔类型转换，避免后续重复处理报错
                                if isinstance(id_val, str):
                                    params["is_dir"] = id_val.lower() in ("true", "1", "yes")
                                else:
                                    params["is_dir"] = bool(id_val)
                            # 提取gzt_newtext参数
                            c_match = re.search(r'^[ \t]*(?:gzt_newtext|content)[：:][ \t]*(.*)', params_str_norm, re.S | re.M)
                            if c_match:
                                content_val = c_match.group(1)
                                # 去掉开头换行符，保留所有原始缩进格式
                                if content_val.startswith('\n'):
                                    content_val = content_val[1:]
                                params["gzt_newtext"] = content_val.rstrip()
                            # 校验必填参数
                            parse_success = "path" in params
                    except Exception:
                        # 专用通道解析异常，自动回退到通用通道
                        parse_success = False

                # ========== 非编辑类工具/专用通道解析失败，走通用灵活解析通道 ==========
                if not parse_success:
                    # 预定义内置工具参数名，插件参数动态加载
                    ALL_PARAM_NAMES = {"file_name", "operation", "target_block", "content", "gzt_anchor", "gzt_newtext", "path", "is_dir", "old_path", "new_name", "query", "cmd",
                             # 基础提效工具参数（2026-12-08）
                             "root", "depth", "pattern", "symbol", "ext", "expr", "base",
                             "action", "text", "task_id", "max_lines", "dedupe", "grep", "args", "timeout",
                             "digest", "mainline", "report", "conclusion", "count", "archive", "source",
                             "goal", "done_when", "done", "scope", "boundary", "owner", "role", "state", "limit", "section",
                             "manual", "manual_anchor", "manual_path", "anchor", "manual_file"}
                    # 动态添加当前插件的所有参数名（如果是插件调用）
                    try:
                        import tool_registry as _trp
                        current_param_names = ALL_PARAM_NAMES | set(_trp.param_names(tool_name))
                    except Exception:
                        current_param_names = ALL_PARAM_NAMES.copy()
                    # 翻页参数仅read_file需要，按工具名放行，避免进入全局白名单污染其它工具的参数解析
                    if tool_name == "read_file":
                        current_param_names.update({"start_line", "end_line"})
                    # 符号定位参数仅locate_symbol需要，按工具名放行（file为通用词，避免进入全局白名单污染其它工具）
                    if tool_name == "locate_symbol":
                        current_param_names.update({"symbol", "file", "with_content"})
                    # 视频区间参数仅 read_media 需要，按工具名放行（FIX-VIDEO-RANGE-008）
                    if tool_name == "read_media":
                        current_param_names.update({"start", "duration"})
                    plugin_config = _api.tool_template_manager.get_plugin_config(tool_name)
                    if plugin_config:
                        plugin_params = [p["name"] for p in plugin_config["parameters"]]
                        current_param_names.update(plugin_params)
                    
                    # 【FIX-MCP-SCHEMA-PARSE-001】MCP 工具的参数名以服务端 inputSchema 为准:
                    # 旧规则「任何顶格 key: 行都算新参数」会把脚本里的 for x: / if y: 当参数，
                    # 导致 code 被静默截断。schema 不可用时回退旧行为（任意顶格 key 均算参数）。
                    if str(tool_name).startswith("mcp__"):
                        try:
                            import mcp_client as _mc_schema
                            _sn, _sr = _mc_schema.tool_param_names(tool_name)
                            if _sn:
                                _mcp_schema_names = set(_sn)
                                _mcp_required_names = list(_sr or [])
                        except Exception:
                            _mcp_schema_names = None
                    _name_set_for_colon = set(current_param_names) | set(_mcp_schema_names or ())
                    current_param = None
                    current_value = []
                    for line in params_str.split('\n'):
                        # 仅替换行首参数名后的全角冒号，内容内部全角冒号完全保留
                        line_for_check = line
                        for p_name in _name_set_for_colon:
                            if line.lstrip().startswith(f"{p_name}："):
                                line_for_check = line.replace('：', ':', 1)
                                break
                        line_stripped = line_for_check.strip()
                        is_new_param = False
                        # 严格规则：只有顶格（无缩进）、是当前工具合法参数、未被解析过的行才判定为新参数
                        if not line.startswith((' ', '\t')) and ':' in line_stripped:
                            k_part, v_part = line_for_check.split(':', 1)
                            k = k_part.strip()
                            _is_mcp = str(tool_name).startswith("mcp__") or str(tool_name).startswith("recipe__")
                            if _mcp_schema_names is not None:
                                # schema 可用:只认 schema 里的参数名，其余顶格 key: 行按续行内容追加
                                _k_ok = bool(k) and (k in _mcp_schema_names) and (k not in params)
                                if k and (k not in params) and not _k_ok:
                                    _mcp_unknown_keys.append(k)
                            else:
                                # schema 不可用:回退旧行为，任意顶格 key: 都算新参数
                                _k_ok = (bool(k) and _is_mcp and (k not in params)) or (k in current_param_names and k not in params)
                            if _k_ok:
                                # 保存上一个参数内容
                                if current_param is not None:
                                    params[current_param] = '\n'.join(current_value).rstrip('\n')
                                current_param = k
                                current_value = [v_part]
                                is_new_param = True
                        # 非新参数行，原始内容直接追加，保留所有换行/缩进/特殊字符
                        if not is_new_param and current_param is not None:
                            current_value.append(line)
                    # 保存最后一个参数
                    if current_param is not None:
                        params[current_param] = '\n'.join(current_value).rstrip('\n')
                    parse_success = True
                # ========== 统一后置参数处理（所有通道通用） ==========
                # 兼容delete操作无需content字段，自动补全避免模板生成失败
                if tool_name == "edit_file" and params.get("operation") == "delete":
                    params["content"] = params.get("content", "")
                # 统一处理is_dir参数：字符串转布尔值，避免"False"被判定为True
                if "is_dir" in params and isinstance(params["is_dir"], str):
                    params["is_dir"] = params["is_dir"].strip().lower() == "true"
                # 自动识别JSON格式参数（数组/对象/数字/布尔值），兼容插件非字符串类型参数
                import json as _json
                for k, v in list(params.items()):
                    # 跳过content、target_block参数，避免文件内容/锚点被解析为Python对象导致写入/匹配失败
                    if k in ("content", "target_block", "gzt_newtext", "gzt_anchor"):
                        continue
                    if not isinstance(v, str):
                        continue
                    v_stripped = v.strip()
                    # 仅尝试解析以{/[/数字/true/false/null开头的内容，减少无效解析
                    if v_stripped and (v_stripped[0] in '{["0123456789-tfn' or v_stripped in ('true', 'false', 'null')):
                        try:
                            parsed_v = _json.loads(v_stripped)
                            # 仅替换非字符串类型的解析结果，普通字符串解析后还是字符串不替换，避免破坏普通文本参数
                            if not isinstance(parsed_v, str):
                                params[k] = parsed_v
                        except (_json.JSONDecodeError, ValueError):
                            # 解析失败说明是普通字符串，保留原值
                            pass
                # 动态获取当前工具的必填参数（内置工具+插件）
                current_required_params = []
                plugin_config = _api.tool_template_manager.get_plugin_config(tool_name)
                if plugin_config:
                    current_required_params = [p["name"] for p in plugin_config["parameters"] if p.get("required", False)]
                else:
                    # 内置工具必填参数映射
                    builtin_required = {
                        "edit_file": ["file_name", "operation"],
                        "create_file": ["path"],
                        "read_file": ["file_name"],
                        "delete_file": ["file_name"],
                        "write_file": ["file_name", "content"],
                        "rename_file": ["old_path", "new_name"],
                        "exec_cmd": ["cmd"],
                        "rag_search": ["query"],
                        "locate_symbol": ["symbol"],
                        "get_project_tree": [],
                        "query_background_task": ["task_id"],
                        "cancel_background_task": ["task_id"]
                    }
                    current_required_params = builtin_required.get(tool_name, [])
                # 校验必填参数
                # 【FIX-MCP-SCHEMA-PARSE-001】MCP 工具额外按 inputSchema 的 required 校验，
                # 缺参数时把「未识别/疑似拼错的参数名」一并报出，避免静默吞掉。
                _req_check_list = list(current_required_params or [])
                if _mcp_required_names:
                    _req_check_list = list(dict.fromkeys(_req_check_list + list(_mcp_required_names)))
                for p in _req_check_list:
                    if p not in params or not str(params[p]).strip():
                        _tip = ""
                        if _mcp_unknown_keys:
                            _kw = {"if", "else", "elif", "for", "while", "try", "except", "finally", "def",
                                   "class", "with", "return", "import", "from", "raise", "assert", "break",
                                   "continue", "pass", "print"}
                            _sus = [x for x in dict.fromkeys(_mcp_unknown_keys)
                                    if str(x).isidentifier() and str(x) not in _kw]
                            if _sus:
                                _tip = "；检测到未识别的参数名（可能拼错）:" + "、".join(_sus[:5])
                        all_exec_results.append(f'❌ 参数解析失败:{p}参数值为空，请检查格式是否正确（参数名必须顶格写，冒号使用英文/中文冒号均可）{_tip}')
                        parse_success = False
                        break
                # 兼容delete操作无需content字段，自动补全避免模板生成失败
                if tool_name == "edit_file" and params.get("operation") == "delete":
                    params["content"] = params.get("content", "")
                # is_dir参数已在create_file专用通道和通用类型转换逻辑中完成处理，无需重复处理
                if parse_success:
                    # 【2026-12-09】基础工具直达:不走模板生成/回显链路，避免被判"块不完整"
                    _BASE_NAMES = ("verify_edit", "run_tests", "repo_probe", "grep_callers",
                                   "run_checks", "mainline_edit", "digest_append",
                                   "doc_commit", "doc_batch", "task_archive",
                                   "backup_list", "backup_restore",
                                   "log_tail", "task_state_list", "task_state_get",
                                   "scheduler_status", "system_health")
                    if tool_name in _BASE_NAMES:
                        try:
                            import base_tools as _bt_direct
                            # 【T-170】基础工具可能同步跑 run_checks/verifier 等长耗时调用（可数分钟），
                            # 必须投递线程池，否则阻塞事件循环导致整个工作台卡死（与下方 4220 行口径一致）
                            _direct_out = await asyncio.to_thread(_bt_direct.dispatch, tool_name, params)
                            all_exec_results.append(_direct_out if _direct_out is not None
                                                    else f"❌ 工具 {tool_name} 未实现")
                            _api.add_operation_log("工具执行", f"✅ 基础工具 {tool_name} 已执行")
                        except Exception as _de:
                            all_exec_results.append(f"❌ 工具 {tool_name} 执行异常: {_de}")
                        continue
                    # 调用模板管理器生成合法指令
                    legal_json = _api.tool_template_manager.generate_command(tool_name, params)
                    # 校验生成的指令是否有效
                    if legal_json:
                        # 仅将自定义标记生成的合法指令加入待执行列表
                        json_blocks.append(legal_json)
                    else:
                        # 生成失败直接加入错误结果，不产生无效JSON块
                        all_exec_results.append(f'❌ 工具指令生成失败：工具名称{tool_name}或参数不合法')
                        _api.add_operation_log("工具执行", f'❌ 工具指令生成失败：工具名称{tool_name}或参数不合法')
            
            response += current_response + "\n" # 换行分隔指令:同步保留本轮AI原文（含工具调用原文）
            _round_texts.append(str(current_response or ""))
            # 追加当前轮AI输出到结构化记忆
            structured_content += f"【第{current_round}轮交互】\nAI输出:{current_response}\n"
            current_round += 1
            
            # 循环执行每一个工具调用
            for json_str in json_blocks:
                try:
                    # 所有指令均由ToolTemplateManager生成，100%合法无需额外修复
                    func_call_raw = json.loads(json_str)
                    # 兼容批量指令数组格式 + 单指令对象格式
                    func_call_list = func_call_raw if isinstance(func_call_raw, list) else [func_call_raw]                    
                    # 循环处理每一条指令
                    for func_call in func_call_list:
                        # 新增：仅允许模板生成的带合法标识的指令执行，非法指令直接拦截
                        valid_check = _api.tool_template_manager.validate_command(json.dumps(func_call))
                        if not valid_check:
                            exec_result = "❌ 非法指令，仅允许模板生成的合规指令执行"
                            all_exec_results.append(exec_result)
                            _api.add_operation_log("工具执行", exec_result, "error")
                            # 实时推送错误到前端日志面板
                            _api.push_sse_message(_skey, {
                                "type": "operation_log",
                                "oper_type": "工具执行",
                                "content": exec_result,
                                "status": "error",
                                "timestamp": time.time()
                            })
                            continue

                        # 把当前指令返回给前端展示，新增edit_file内容可视化还原（和文件格式100%对齐）
                        if func_call.get("name") == "edit_file":
                            params = func_call["parameters"]
                            content = params.get("gzt_newtext") or params.get("content", "")
                            file_name = params.get("file_name", "")
                            operation = params.get("operation", "")
                            if content:
                                # 转义字符无损还原，保留原始缩进、换行、空格
                                formatted_content = content.replace("\\n", "\n").replace("\\t", "    ").replace('\\"', '"')
                                # 自动识别代码语言，高亮显示
                                ext = os.path.splitext(file_name)[1].lower()
                                lang = {
                                    ".py": "python",
                                    ".html": "html",
                                    ".js": "javascript",
                                    ".css": "css",
                                    ".vue": "vue",
                                    ".ts": "typescript",
                                    ".md": "markdown",
                                    ".json": "json"
                                }.get(ext, "")
                                # 【2026-12-09】不再把编辑内容回显进 response:
                                #   回显会写进对话历史，模型会模仿它，导致工具块结构被污染（"块不完整"）。
                                #   编辑内容已在工具调用块与执行结果中可见。

                        # 【2026-12-09】不再把生成的指令 JSON 拼进 response:
                        #   这是"回显污染历史 → 模型模仿 → 块不完整"的根因；指令本身已执行并回灌结果。
                        
                        # 统一处理工具调用逻辑
                        exec_result = ""
                        # 重复调用检测，仅修改类工具做拦截，防止死循环
                        MODIFY_TOOLS = {"edit_file", "create_file", "delete_file", "rename_file", "write_file"}                         
                        current_tool_name = func_call.get("name", "")
                        current_call_signature = json.dumps(func_call, sort_keys=True)
                        
                        # 保留最近3次调用记录
                        last_tool_calls.append(current_call_signature)
                        if len(last_tool_calls) > 3:
                            last_tool_calls.pop(0)

                        # 仅修改类工具、连续3次完全相同调用才判定为死循环
                        if current_tool_name in MODIFY_TOOLS and len(last_tool_calls) >=50 and last_tool_calls[0] == last_tool_calls[1] == last_tool_calls[2]:
                            intercept_data = {
                                "is_intercepted": True,
                                "intercept_reason": "连续50次相同修改类指令触发防死循环拦截",
                                "suggestion": "如需执行请修改指令参数后重试"
                            }
                            stop_msg = json.dumps(intercept_data, ensure_ascii=False)
                            # 写入全局操作日志，web_log.html历史日志可查询
                            _api.add_operation_log("工具执行", intercept_data["intercept_reason"], "warning")
                            exec_result = stop_msg
                            all_exec_results.append(exec_result)
                            consecutive_errors = 50 # 标记为错误上限直接停止
                            # 实时推送警告通知到前端日志面板
                            _api.push_sse_message(_skey, {
                                "type": "operation_log",
                                "oper_type": "工具执行",
                                "content": intercept_data["intercept_reason"],
                                "status": "warning",
                                "timestamp": time.time()
                            })
                            break

                        # 【2026-12-08】基础工具优先分发（verify_edit/run_tests/repo_probe/grep_callers/run_checks/mainline_edit/digest_append）
                        _base_tool_out = None
                        try:
                            import base_tools as _bt_mod
                            # 基础工具可能同步执行 run_checks/verifier/磁盘扫描，耗时可达数分钟；
                            # 必须投递线程池，否则会阻塞主事件循环，导致整个工作台卡死。
                            _base_tool_out = await asyncio.to_thread(
                                _bt_mod.dispatch,
                                str(func_call.get("name") or ""),
                                func_call.get("parameters") or {},
                                _proj.project_root,  # T-207:base 工具工作根取回合快照
                            )
                        except Exception as _bte:
                            print(f"⚠️ 基础工具分发异常（回退原链路）: {_bte}")
                        if _base_tool_out is not None:
                            exec_result = _base_tool_out
                        elif func_call.get("name") == "get_project_tree":
                            # 优先取回合快照里的项目根（T-207），没选中则取仓库根目录
                            if _proj.project_root:
                                root_path = _proj.project_root
                                root_name = _proj.project_name
                                root_tag = "current_project"
                            else:
                                root_path = _api.REPOSITORY_PATH
                                root_name = "仓库根目录"
                                root_tag = "repo_root"
                            # 生成树形结构+全量路径映射表
                            tree_children, path_map = _api.build_simple_tree(root_path, tag=root_tag)
                            # 补充根目录信息到路径映射
                            root_abs_path = os.path.normpath(root_path).replace("\\", "/")
                            path_map[""] = {
                                "abs_path": root_abs_path,
                                "tag": root_tag,
                                "is_dir": True
                            }
                            # 完全保留原有树形结构，零破坏性兼容
                            tree_data = {root_name: tree_children}
                            # 构造返回结果，新增路径映射表，AI可直接使用abs_path调用工具，无需自行拼接路径
                            return_data = {
                                "tree": tree_data,
                                "path_map": path_map,
                                "tip": "💡 所有文件/文件夹的绝对路径已在path_map中给出，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径，路径已统一标准化为/分隔符"
                            }
                            exec_result = f"✅ 文件列表读取成功:{json.dumps(return_data, ensure_ascii=False, indent=2)}"
                            _api.add_operation_log("文件操作", f"✅ 文件列表读取成功，共返回{len(path_map)}个路径条目")
                            # P0-1: 进messages前统一截断+完整结果落盘（大仓库目录树兜底）
                            all_exec_results.append(_api.truncate_tool_output("get_project_tree", len(all_exec_results) + 1, exec_result))
                            continue

                        elif func_call.get("name") == "edit_file":
                            params = func_call["parameters"]
                            file_name = params.get("file_name", "").strip()
                            operation = params.get("operation", "").strip()
                            target_block = params.get("gzt_anchor") or params.get("target_block", "")
                            content = params.get("gzt_newtext") or params.get("content", "")
                            
                            # 安全转义还原：自动区分传输层转义和代码内部转义，完全避免正则/字符串转义被误替换
                            formatted_target_block = _api.safe_escape_restore(target_block)
                            formatted_content = _api.safe_escape_restore(content)
                            
                            # 必填参数校验
                            if not file_name or not operation:
                                exec_result = "⚠️ 参数错误：file_name和operation为必填参数"
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 操作类型校验
                            allowed_operations = ["delete", "insert_before", "insert_after", "replace", "insert_start", "insert_end"]
                            if operation not in allowed_operations:
                                exec_result = f"⚠️ 不支持的操作类型：{operation}，可选值：{','.join(allowed_operations)}"
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 锚点校验：非首尾插入/替换/删除需要target_block
                            if operation not in ["insert_start", "insert_end"] and not target_block:
                                exec_result = "⚠️ 参数错误：delete/insert_before/insert_after/replace操作必须传入gzt_anchor参数"  
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 路径处理:自动识别绝对路径/相对路径，支持任意非禁止目录操作
                            op_path = _api.get_real_physical_path(file_name, base_root=_proj.project_root)
                            # 校验是否为禁止操作路径（全目录生效，不管是项目内还是项目外）
                            forbidden, reason = _api.is_path_forbidden(op_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止操作，请向用户说明"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log(operation, file_name, "fail", reason)
                                continue
                            # 如果路径在回合项目目录下，自动更新项目清单（T-207:读快照，写回仅当全局仍是同一项目）
                            if _proj.project_root and op_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                rel_file_name = os.path.relpath(op_path, _proj.project_root).replace("\\", "/")
                                if rel_file_name not in _proj.file_list and os.path.exists(op_path):
                                    _proj_file_list_sync(_proj, add=rel_file_name, refresh=True)

                            # 调用智能编辑引擎【FRONTEND-PERF-003 阶段一】备份+读写全同步磁盘IO（copy2/读全文），投递线程池避免阻塞事件循环
                            try:
                                success, msg = await asyncio.to_thread(
                                    _api.intelligent_file_editor.edit_file,
                                    file_path=op_path,
                                    operation=operation,
                                    target_block=formatted_target_block,
                                    content=formatted_content
                                )
                                if success:
                                    # 自动补全标准化绝对路径（T-207:相对路径基准取回合快照项目根）
                                    op_abs_path = _api.get_real_physical_path(file_name, base_root=_proj.project_root) if os.path.isabs(file_name) else _api.get_real_physical_path(os.path.relpath(op_path, _proj.project_root if _proj.project_root else _api.REPOSITORY_PATH), base_root=_proj.project_root)
                                    exec_result = f"✅ {operation}操作成功:{file_name}\n{msg}\n📂 文件绝对路径:{op_abs_path}"
                                    _df = _api._edit_diff_summary(op_abs_path)
                                    if _df:
                                        exec_result += "\n" + _df
                                    else:
                                        exec_result += "\n确认改动:可调 verify_edit 对比（只回变更块），或按需回读。"
                                    _api.add_operation_log("文件操作", f"✅ {operation}操作成功:{file_name}，绝对路径:{op_abs_path}")
                                    # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                    _api._rag_queue.enqueue(op_path)
                                    # 自动更新当前项目文件清单缓存（T-207:仅当全局仍是同一项目才写回）
                                    _proj_file_list_sync(_proj, refresh=True)
                                    # 触发文件变动广播
                                    _api.broadcast_file_change()
                                else:
                                    _api.add_operation_log("文件操作", f"❌ {operation}操作失败：{file_name}，错误：{msg}", "error")          
                                    exec_result = f"❌ {operation}操作失败：{file_name}\n{msg}\n⚠️ 分析工具调用失败原因：\n1.指令执行错误（锚点错误，：符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性，锚点内容必须整行），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"                                               
                            except Exception as e:
                                exec_result = f"❌ 编辑文件异常：{str(e)}\n⚠️ 分析工具调用失败原因：\n1. 指令执行错误（锚点错误，：符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性锚点内容必须整行），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                _api.add_operation_log("文件操作", f"❌ 编辑文件异常：{file_name}，错误：{str(e)}", "error")
                            
                            all_exec_results.append(exec_result)
                            continue
                        # ==================== 定时任务工具 ====================
                        _sch_name = str(func_call.get("name") or "")
                        if _sch_name in ("schedule_task_create", "schedule_task_list", "schedule_task_cancel", "schedule_task_delete"):
                            try:
                                import schedule_tools as _st
                                _sch_params = dict(func_call.get("parameters") or {})
                                if _sch_name == "schedule_task_create":
                                    # 【T-275】记录创建时的项目与会话 → 到点静默唤醒该项目的原会话
                                    _sch_params.setdefault("project_name", current_project_name)
                                    _sch_params.setdefault("session_id", str(req.session_id or "default"))
                                _sch_res = await asyncio.to_thread(_st.dispatch, _sch_name, _sch_params)
                                all_exec_results.append(f"🔧 定时任务结果（{_sch_name}）：\n{_sch_res}")
                            except Exception as _ste:
                                all_exec_results.append(f"❌ 定时任务工具失败: {_ste}")
                            continue

                        # ==================== 桌面工具 ====================
                        _desk_name = str(func_call.get("name") or "")
                        if _desk_name in ("screenshot_full", "screenshot_window", "list_windows", "focus_window",
                                          "mouse_click", "key_type", "hotkey", "clipboard_write", "clipboard_read", "ui_tree",
                                          "clipboard_write_image", "clipboard_read_image", "uia_tree", "uia_action",
                                          "screen_info", "wechat_search_contact"):
                            try:
                                import desktop_tools as _dt
                                _desk_res = await asyncio.to_thread(_dt.dispatch, _desk_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 桌面结果（{_desk_name}）：\n{_desk_res}")
                            except Exception as _dte:
                                all_exec_results.append(f"❌ 桌面工具失败: {_dte}")
                            continue

                        # ==================== 网络工具 ====================
                        _web_name = str(func_call.get("name") or "")
                        if _web_name in ("web_fetch", "web_search"):
                            try:
                                import web_tools as _wt
                                _web_res = await asyncio.to_thread(_wt.dispatch, _web_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 网络结果（{_web_name}）:\n{_web_res}")
                            except Exception as _wte:
                                all_exec_results.append(f"❌ 网络工具失败: {_wte}")
                            continue

                        # ==================== 配方 / 配方管理 ====================
                        _rec_name = str(func_call.get("name") or "")
                        if _rec_name in ("tool_recipe_create", "tool_recipe_list", "tool_recipe_test",
                                         "tool_recipe_enable", "tool_recipe_get") or _rec_name.startswith("recipe__"):
                            try:
                                import tool_recipes as _trc2
                                if _rec_name.startswith("recipe__"):
                                    _rec_res = await asyncio.to_thread(
                                        _trc2.execute, _rec_name[len("recipe__"):],
                                        func_call.get("parameters") or {}, req.session_id)
                                else:
                                    _rec_res = await asyncio.to_thread(
                                        _trc2.dispatch_admin, _rec_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 配方结果（{_rec_name}）:\n{_rec_res}")
                            except Exception as _rce:
                                all_exec_results.append(f"❌ 配方执行失败: {_rce}")
                            continue

                        # ==================== 插件能力发现 / 安装 / 启用 ====================
                        _plug_name = str(func_call.get("name") or "")
                        if _plug_name in ("plugin_search", "plugin_install", "plugin_install_git", "plugin_set_enabled", "plugin_inspect", "plugin_audit"):
                            try:
                                import plugin_tools as _pt
                                _plug_res = await asyncio.to_thread(
                                    _pt.dispatch, _plug_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 插件能力结果（{_plug_name}）：\n{_plug_res}")
                            except Exception as _pte:
                                all_exec_results.append(f"❌ 插件工具失败: {_pte}")
                            continue

                        # ==================== MCP 管理工具 ====================
                        _mcp_admin = str(func_call.get("name") or "")
                        if _mcp_admin in ("mcp_runtime_check", "mcp_install_preset", "mcp_test_server",
                                          "mcp_enable", "mcp_config_get", "mcp_config_save",
                                          "mcp_add_server", "mcp_remove_server"):
                            try:
                                import mcp_tools as _mt
                                _mcp_admin_res = await asyncio.to_thread(_mt.dispatch, _mcp_admin, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 MCP 管理结果（{_mcp_admin}）:\n{_mcp_admin_res}")
                            except Exception as _mte:
                                all_exec_results.append(f"❌ MCP 管理工具失败: {_mte}")
                            continue

                        # ==================== MCP 工具 ====================
                        _mcp_name = str(func_call.get("name") or "")
                        if _mcp_name.startswith("mcp__"):
                            try:
                                import mcp_client as _mc2
                                _mcp_args = func_call.get("parameters") or {}
                                _low = _mcp_name.lower()
                                _need_cp = any(k in _low for k in (
                                    "write", "edit", "delete", "move", "copy", "upload",
                                    "download", "save", "create", "remove", "rename",
                                    "run_code", "evaluate", "install", "execute", "shell"))
                                if _need_cp:
                                    await asyncio.to_thread(_api._external_checkpoint, f"before {_mcp_name}")
                                _mcp_res = await asyncio.to_thread(_mc2.call_tool, _mcp_name, _mcp_args)
                                if _need_cp:
                                    await asyncio.to_thread(_api._external_checkpoint, f"after {_mcp_name}")
                                all_exec_results.append(f"🔧 MCP 结果（{_mcp_name}）:\n{_mcp_res}")
                            except Exception as _mcp_err:
                                all_exec_results.append(f"❌ MCP 调用失败: {_mcp_err}")
                            continue

                        # ==================== 媒体读取（read_media）:图片直通 / 视频抽帧 ====================
                        # 设计要点:工具层只做「转码 + 登记像素 + 返回文字」，像素由消息构造层补插一条 user 多模态消息送达模型
                        if func_call.get("name") == "read_media":
                            media_params = func_call.get("parameters") or {}
                            media_path = (media_params.get("path") or "").strip()
                            media_start = media_params.get("start") or ""
                            media_duration = media_params.get("duration") or ""
                            # 宿主层可能为未传的可选参数注入空串，统一转字符串再 strip，避免被误判为"已传参"
                            media_start = (media_start if isinstance(media_start, str) else str(media_start)).strip()
                            media_duration = (media_duration if isinstance(media_duration, str) else str(media_duration)).strip()
                            if not media_path:
                                all_exec_results.append("❌ 参数错误:read_media 缺少必填参数 path（媒体文件路径，如 D:/xxx/a.png 或 D:/xxx/a.mp4）")
                                continue
                            # 路径标准化（与 read_file 同源入口，自动处理绝对/相对路径与斜杠格式）
                            media_abs_path = _api.get_real_physical_path(media_path, base_root=_proj.project_root)
                            if not media_abs_path:
                                all_exec_results.append(f"❌ 路径为空:{media_path}")
                                continue
                            # 复用统一禁止路径校验:读取类操作，仅拦截保护目录下的高危可执行文件
                            media_forbidden, media_reason = _api.is_path_forbidden(media_abs_path, operation_type="read")
                            if media_forbidden:
                                _api.add_file_operation_log("read", media_path, "fail", media_reason)
                                all_exec_results.append(f"⚠️ {media_reason}，禁止读取")
                                continue
                            if not os.path.exists(media_abs_path):
                                all_exec_results.append(f"❌ 媒体文件不存在:{media_path}（标准化后路径:{media_abs_path}）\n⚠️ 请检查路径拼写是否正确，或文件是否已被移动，确认后重新调用。")
                                continue
                            if not os.path.isfile(media_abs_path):
                                all_exec_results.append(f"❌ 路径是文件夹不是文件:{media_path}（标准化后路径:{media_abs_path}）")
                                continue
                            # 扩展名一级粗分流:图片 / 视频 / 其他（真实类型以转码或探测结果为准）
                            media_ext = os.path.splitext(media_abs_path)[1].lower()
                            # 图片与视频扩展名集合（视频集合统一取 media_reader 内定义，避免重复维护）
                            import media_reader as _mr
                            _IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".ico", ".psd", ".tga", ".pcx", ".dds", ".qoi", ".icns"}
                            if media_ext in _IMG_EXTS:
                                # 图片分支:三级降级转码（像素级 → 质量级 → 兜底只返元信息）
                                try:
                                    media_b64, media_meta = _mr.media_image_to_base64(media_abs_path)
                                except Exception as e:
                                    all_exec_results.append(f"❌ 图片读取失败:{media_path}（绝对路径:{media_abs_path}）\n原因:{e}\n💡 heic/avif/svg/相机RAW 等格式 PIL 无法解码，请先转换为 PNG/JPG 后再读取。")
                                    continue
                                _mtip = f"尺寸 {media_meta.get('width')}x{media_meta.get('height')}｜格式 {media_meta.get('format')}｜原始 {media_meta.get('original_size_mb')}MB｜输出 {media_meta.get('final_size_mb')}MB"
                                if not media_b64:
                                    # 第三级兜底:仅返回元信息文字，不登记像素（永不 OOM、永不爆 token）
                                    media_log_msg = f"✅ 读取图片成功（已降级为元信息）:{media_path}\n📸 {_mtip}\n⚠️ {media_meta.get('degrade_reason')}"
                                else:
                                    # 登记像素，由消息构造层补插一条 user 多模态消息送达模型
                                    _mr.register_media("image", media_abs_path, media_b64, media_meta)
                                    media_log_msg = f"✅ 读取图片文件成功:{media_path}（绝对路径:{media_abs_path}）\n📸 {_mtip}\n💡 图片像素已随本消息传入，可直接识别其中的文字、场景、物体与图表，无需再次读取。"
                                _api.add_operation_log("文件操作", media_log_msg)
                                all_exec_results.append(media_log_msg)
                                continue
                            elif media_ext in _mr.VIDEO_EXTENSIONS:
                                # 视频分支（阶段B）:ffprobe 探测 → 停滞段扫描 → 五道闸门智能抽帧 → 逐帧三级降级 → 登记像素
                                # 起止时间支持纯秒数 / 分:秒 / 时:分:秒 三种写法，非法写法由 media_reader 返回明确纠正
                                _vres = _mr.extract_video_frames(media_abs_path, media_start or None, media_duration or None)
                                if _vres.get("ok"):
                                    _vframes = _vres.get("frames") or []
                                    _vstamps = [f.get("timestamp") for f in _vframes if isinstance(f, dict)]
                                    # 阶段 2E:语音转写透出兜底
                                    # report 已内嵌转写文字时 render_asr_block 返回空串 → 绝不重复拼接；
                                    # 仅在 report 缺失转写时按同一格式补齐，保证「转写了模型一定读得到」。
                                    _asr_extra = _mr.render_asr_block(_vres)
                                    _asr_line = (_asr_extra + "\n") if _asr_extra else ""
                                    media_log_msg = (
                                        f"✅ 读取视频文件成功:{media_path}（绝对路径:{media_abs_path}）\n"
                                        f"{_vres.get('report') or _vres.get('message')}\n"
                                        f"{_asr_line}"
                                        f"💡 已抽取 {len(_vframes)} 帧（时间戳(s): {_vstamps}），帧像素已随本消息传入，可直接识别画面内容，无需再次读取。"
                                    )
                                else:
                                    # 阶段 2E:失败分支同样透出转写状态，禁止静默
                                    _asr_extra = _mr.render_asr_block(_vres)
                                    media_log_msg = f"⚠️ 视频读取暂不可用:{media_path}\n{_vres.get('message')}" + (f"\n{_asr_extra}" if _asr_extra else "")
                                _api.add_operation_log("文件操作", media_log_msg)
                                all_exec_results.append(media_log_msg)
                                continue
                            else:
                                all_exec_results.append(f"⚠️ read_media 不支持该类型:{media_ext or '无扩展名'}（{media_path}）\n💡 支持图片（jpg/png/webp/gif/bmp 等）与视频（mp4/mov/mkv 等）；其他文件请改用 read_file 按文本读取。")
                                continue
                        if func_call.get("name") == "read_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            # P0-2: 可选按行翻页参数（大文件分段读取，避免全量内容撑爆上下文）
                            raw_start_line = func_call["parameters"].get("start_line")
                            raw_end_line = func_call["parameters"].get("end_line")
                            # 宿主层可能为未传的可选翻页参数注入空串，统一归一化为None，避免被误判为"已传参"
                            if isinstance(raw_start_line, str) and not raw_start_line.strip():
                                raw_start_line = None
                            if isinstance(raw_end_line, str) and not raw_end_line.strip():
                                raw_end_line = None
                            page_start, page_end = None, None
                            if raw_start_line is not None or raw_end_line is not None:
                                try:
                                    # 通配符*支持:双*=强制完整读取（显式传值可对抗宿主层对缺省参数自动注入历史行号）；
                                    # start数字+end*=从指定行读到文件末尾（由后续min(page_end,total_lines)钳制）；start*+end数字=1到N
                                    is_start_wild = isinstance(raw_start_line, str) and raw_start_line.strip() == "*"
                                    is_end_wild = isinstance(raw_end_line, str) and raw_end_line.strip() == "*"
                                    if is_start_wild and is_end_wild:
                                        # 双通配:保持None，走无分页完整读取分支
                                        page_start, page_end = None, None
                                    else:
                                        if raw_start_line is None or raw_end_line is None:
                                            raise ValueError("必须同时提供start_line和end_line")
                                        page_start = 1 if is_start_wild else int(raw_start_line)
                                        # 末尾通配给足够大的行号，由min(page_end, total_lines)钳制到真实末尾，翻页提示天然正常
                                        page_end = 10 ** 12 if is_end_wild else int(raw_end_line)
                                        if page_start < 1 or page_end < page_start:
                                            raise ValueError("行号范围非法")
                                except (TypeError, ValueError):
                                    all_exec_results.append("❌ 参数错误:read_file翻页参数非法，start_line/end_line必须同时为正整数且end_line≥start_line（行号从1开始）；需要完整读取文件时显式传start_line=*和end_line=*（可规避翻页参数被自动补全导致的超界错误），请修正参数后重试")
                                    continue
                            # 新增:记录AI读取文件日志
                            # 安全读取文件（优先读取当前选中项目下的文件，符合项目隔离要求）
                            def read_file_safe(fname, page_start=None, page_end=None):
                                # 标准化路径，自动处理绝对/相对路径、斜杠格式、相对符号（T-207:基准取回合快照项目根）
                                target_file_path = _api.get_real_physical_path(fname, base_root=_proj.project_root)
                                if not target_file_path:
                                    return f"❌ 路径为空:{fname}"
                                # 校验是否为禁止操作路径
                                forbidden, reason = _api.is_path_forbidden(target_file_path)
                                if forbidden:
                                    _api.add_file_operation_log("read", fname, "fail", reason)
                                    return f"⚠️ {reason}，禁止读取"
                                # 校验文件是否存在且是文件
                                if not os.path.exists(target_file_path):
                                    err_msg = f"❌ 文件不存在:{fname}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径拼写错误/文件不存在），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    _api.add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，文件不存在")
                                    return err_msg
                                if not os.path.isfile(target_file_path):
                                    err_msg = f"❌ 路径是文件夹不是文件:{fname}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径指向文件夹而非文件），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    _api.add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，路径是文件夹")
                                    return err_msg
                                # 读取文件内容
                                try:
                                    # 自动识别图片文件，转多模态格式，避免按文本读取返回乱码
                                    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
                                    file_ext = os.path.splitext(target_file_path)[1].lower()
                                    if file_ext in IMAGE_EXTENSIONS:
                                        from llm_client import image_to_base64
                                        b64_str, img_meta = image_to_base64(target_file_path)
                                        # 构造图片识别提示
                                        if _proj.project_root and target_file_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                            log_msg = f"✅ 读取当前项目图片文件成功:{fname}（绝对路径:{target_file_path}）"
                                        else:
                                            log_msg = f"✅ 读取图片文件成功:{fname}（绝对路径:{target_file_path}）"
                                        img_tip = f"{log_msg}\n"
                                        img_tip += f"📸 图片元信息:\n"
                                        img_tip += f"- 尺寸: {img_meta['width']}x{img_meta['height']}\n"
                                        img_tip += f"- 格式: {img_meta['format']}\n"
                                        img_tip += f"- 原始大小: {img_meta['original_size_mb']}MB\n"
                                        if img_meta['compressed']:
                                            img_tip += f"- 已自动压缩到: {img_meta['final_size_mb']}MB（避免超出模型上下文限制）\n"
                                        img_tip += "\n💡 图片已自动转换为OpenAI标准多模态格式传入上下文，你可以直接识别图片中的所有内容（文字、场景、物体、图表等），无需额外处理。\n📢 这是图片文件，直接根据图片内容回答用户问题即可，无需执行其他读取操作。"
                                        _api.add_operation_log("文件操作", log_msg)
                                        return img_tip
                                    # 非图片文件按原有文本逻辑读取
                                    with open(target_file_path, "r", encoding="utf-8", errors="ignore") as f:
                                        content = f.read()
                                    # P0-2: 按行翻页（严格行边界切片，保证edit_file整行锚点不被截断）
                                    if page_start is not None:
                                        all_lines = content.split("\n")
                                        total_lines = len(all_lines)
                                        if page_start > total_lines:
                                            _api.add_operation_log("文件操作", f"⚠️ 翻页超出文件末尾:{fname}，共{total_lines}行")
                                            return f"❌ 参数错误:start_line={page_start}超出文件总行数{total_lines}，请用1-{total_lines}范围内的行号重新读取"
                                        seg_start = max(1, page_start)
                                        seg_end = min(page_end, total_lines)
                                        sliced = "\n".join(all_lines[seg_start - 1:seg_end])
                                        if _proj.project_root and target_file_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                            page_log_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）"
                                        else:
                                            page_log_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）"
                                        step = seg_end - seg_start + 1
                                        prev_tip = f"上一段start_line={max(1, seg_start - step)}&end_line={seg_start - 1}" if seg_start > 1 else "已是文件开头"
                                        next_tip = f"下一段start_line={seg_end + 1}&end_line={min(total_lines, seg_end + step)}" if seg_end < total_lines else "已是文件末尾"
                                        _api.add_operation_log("文件操作", page_log_msg + f"，翻页第{seg_start}-{seg_end}行/共{total_lines}行")
                                        return (f"{page_log_msg}\n📄 文件共{total_lines}行，当前显示第{seg_start}-{seg_end}行\n"
                                                f"📍 翻页提示:{prev_tip}；{next_tip}\n内容:\n{sliced}\n"
                                                f"📢 以上为文件第{seg_start}-{seg_end}行片段，需要其他段落用start_line/end_line继续翻页；根据读取信息执行下一步指令（注意:修改指令代码缩进要和原文匹配）。")
                                    _total_lines = content.count("\n") + 1
                                    _len_hint = ("（内容较长，可用 start_line/end_line 分段读取，也可整读）"
                                                 if _total_lines > 300 else "")
                                    # 判断文件所属位置，返回对应提示
                                    if _proj.project_root and target_file_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                        log_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）"
                                        return_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配） 。"
                                    else:
                                        log_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）"
                                        return_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配）。"
                                    _api.add_operation_log("文件操作", log_msg)
                                    return return_msg
                                except Exception as e:
                                    err_msg = f"❌ 读取文件失败:{fname}（绝对路径:{target_file_path}），错误:{str(e)}\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（文件权限不足/文件被占用），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    _api.add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，错误:{str(e)}", "error")
                                    return err_msg
                            file_content = read_file_safe(file_name, page_start, page_end)
                            # P0-1: 进messages前统一截断+完整结果落盘（翻页片段通常不超长，截断为兜底）
                            all_exec_results.append(_api.truncate_tool_output("read_file", len(all_exec_results) + 1, file_content))
                            continue                

                        elif func_call.get("name") == "rag_search":
                            query = func_call["parameters"]["query"].strip()
                            # 新增:仅返回当前选中项目的检索结果，避免跨项目数据混杂（T-207:项目名取回合快照）
                            current_project = _proj.project_name or None
                            results = _api.rag_manager.search(query, project_name=current_project)
                            exec_result = f"✅ 代码检索结果:\n"
                            _api.add_operation_log("文件操作",f"✅ 代码检索结果:\n")
                            for res in results:
                                # 自动补全标准化绝对路径，AI可直接使用无需拼接
                                file_abs_path = _api.get_real_physical_path(res['file_name'], base_root=_proj.project_root)
                                res['abs_path'] = file_abs_path
                                exec_result += f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n"
                                _api.add_operation_log("文件操作",f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n")
                            exec_result += "\n💡 检索结果已自动补全文件绝对路径，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径"
                            # P0-1: 进messages前统一截断+完整结果落盘（RAG命中大文件片段时兜底）
                            all_exec_results.append(_api.truncate_tool_output("rag_search", len(all_exec_results) + 1, exec_result))
                            continue
                        elif func_call.get("name") == "locate_symbol":
                            symbol = func_call["parameters"]["symbol"].strip()
                            file_arg = str(func_call["parameters"].get("file", "") or "").strip()
                            with_content = func_call["parameters"].get("with_content", True)
                            # 参数类型兜底:文本协议下布尔值可能以字符串传入
                            if isinstance(with_content, str):
                                with_content = with_content.strip().lower() not in ("false", "0", "no", "")
                            locate_result = _api.ast_symbol_index.locate_symbol(symbol, file=file_arg or None, with_content=bool(with_content))
                            if not locate_result.get("found"):
                                exec_result = f"❌ 未定位到符号「{symbol}」:{locate_result.get('message', '')}"
                                # 【FIX-LOG-GROUP-001】按工具组落表，不再写死「文件操作」（M-5）
                                _api.add_operation_log(_api._log_group_for_tool("locate_symbol"), exec_result, "error")
                                all_exec_results.append(exec_result)
                                continue
                            exec_result = f"✅ 符号定位结果（共 {locate_result['match_count']} 处，匹配方式:{locate_result.get('match_type')}）:\n"
                            # 【FIX-LOG-GROUP-001】同上：成功分支也按组落表（M-5）
                            _api.add_operation_log(_api._log_group_for_tool("locate_symbol"), f"✅ 符号定位结果:{symbol}\n")
                            for m in locate_result["matches"]:
                                header = (f"📄 符号:{m['qualified_name']}（类型:{m['type']}）\n"
                                          f"   文件:{m['file']}（绝对路径:{m['abs_path']}）\n"
                                          f"   行号:{m['start_line']}-{m['end_line']}\n"
                                          f"   签名:{m['signature']}\n")
                                exec_result += header
                                _api.add_operation_log("文件操作", header)
                                if m.get("content"):
                                    exec_result += f"```\n{m['content']}\n```\n"
                            exec_result += "\n💡 已补齐文件绝对路径与精确行号:可直接用 read_file（start_line/end_line）读取，或用 edit_file（signature 整行作锚点）精确修改"
                            all_exec_results.append(_api.truncate_tool_output("locate_symbol", len(all_exec_results) + 1, exec_result))
                            continue
                        elif func_call.get("name") == "exec_cmd":
                            cmd = func_call["parameters"]["cmd"].strip()
                            exec_result = ""
                            # P0-3: 危险命令判定改用段首程序名匹配，避免\bformat\b误杀Format-Table等PowerShell cmdlet
                            lower_cmd = cmd.lower()
                            is_dangerous = _api._contains_dangerous_command(cmd)
                            # 【2026-10-12 调整】按用户要求取消 & 命令拼接拦截（原「仅允许执行单条查询类命令」过严），
                            #   危险程序（rm/del/format/mkfs/dd 等）保护仍由 _contains_dangerous_command 段首匹配生效。
                            if is_dangerous:
                                exec_result = "❌ 禁止执行危险命令，仅允许执行查询类命令"
                                _api.add_operation_log("AI执行命令", exec_result, "error")
                                all_exec_results.append(exec_result)
                                continue

                            # 域名白名单已于2026-09-15按用户要求取消:curl/wget允许访问任意网站
                            # P0-3: 超时时间从配置读取（默认60秒，前端配置中心可调）
                            try:
                                _exec_timeout = int(_api._get_tool_output_config().get("exec_cmd_timeout", 60))
                            except Exception:
                                _exec_timeout = 60
                            try:
                                # P0阶段:改用进程树执行器（Popen独立进程组+stdin=DEVNULL+stdout/stderr合并落盘），
                                # 超时后taskkill /F /T递归终止整棵进程树，杜绝孙进程持管道导致的永久阻塞
                                _tmp_task_id = "tmp_%s_%06d" % (time.strftime("%Y%m%d%H%M%S"),
                                                                 int.from_bytes(os.urandom(3), "big") % 1000000)
                                _run_cmd = cmd
                                if str(cmd).lower().startswith("ps:"):
                                    # ps: 走 PowerShell，但危险命令检查同样作用于去掉前缀后的正文
                                    if _api._contains_dangerous_command(str(cmd)[3:]):
                                        all_exec_results.append("❌ 禁止执行危险命令（ps: 通道）")
                                        continue
                                    _run_cmd = _api._to_ps_command(cmd)
                                _exec_cwd = (_proj.project_root or _api.REPOSITORY_PATH)
                                _handle = _api.command_runner.start_command(_run_cmd, cwd=_exec_cwd, task_id=_tmp_task_id)
                                # 【FRONTEND-PERF-001 阶段一-改动1】原同步死等会独占 uvicorn 唯一事件循环（最长 60 秒），
                                #   wait_or_promote 内部仅 proc.poll() 轮询 + 本地文件 IO，无跨线程独占资源，安全丢线程池执行。
                                _wait_r = await asyncio.to_thread(_api.command_runner.wait_or_promote, _handle, _exec_timeout)
                                if _wait_r.get("finished"):
                                    # 窗口内结束:读完整日志（runner内部双解码），继续走下方truncate_tool_output统一截断+完整落盘
                                    _output = _api.command_runner.read_tail(_handle, lines=100000)
                                    _rc = _wait_r.get("returncode")
                                    # P0-3: returncode≠0必须如实报❌失败（原逻辑无视返回码永远报成功，AI拿着假成功继续干活导致任务跑偏）
                                    if _rc == 0:
                                        exec_result = f"✅ 命令执行成功:命令:{cmd} 标准输出:{_output} "
                                        _api.add_operation_log("AI执行命令", f"执行命令成功:{cmd}")
                                    else:
                                        exec_result = (f"❌ 命令执行失败:命令:{cmd}，返回码:{_rc}\n"
                                                      f"输出（标准输出与标准错误按控制台顺序合并）:{_output}\n"
                                                      f"⚠️ 请根据返回码和错误信息分析失败原因、修正命令后重试，不要重复执行完全相同的失败命令")
                                        _api.add_operation_log("AI执行命令", f"❌ 命令执行失败:{cmd}，返回码:{_rc}，错误:{_output[:200]}", "error")
                                else:
                                    # P1:等待窗口内未结束——自动提升为后台任务（不杀进程），对话当轮立即释放、任务继续跑完
                                    # 开关默认开；P2再下沉config.json的bg_task节点+设置页，此处读取失败一律按"开启"处理
                                    _bg_enabled = True
                                    try:
                                        _bg_enabled = bool(_api.load_config().get("bg_task", {}).get("enabled", True))
                                    except Exception:
                                        _bg_enabled = True
                                    _bg_tid = None
                                    if _bg_enabled:
                                        _bg_tid = _api.background_task_manager.background_task_manager.register_and_promote(
                                            _handle, cmd, req.session_id)
                                    if _bg_tid:
                                        # 提升成功:进程存活，返回§6.5结构化文案（含任务ID与两个工具用法、行为约束①-⑤）
                                        exec_result = _api.background_task_manager.background_task_manager.build_promote_text(
                                            _bg_tid, cmd, _exec_timeout)
                                        _api.add_operation_log("AI执行命令", f"🟢 命令已提升后台运行[{_bg_tid}]:{cmd}", "warning")
                                    else:
                                        # 开关关闭或同会话并发超限:回退P0行为，递归杀树并如实告知
                                        _api.command_runner.terminate_tree(_handle)
                                        exec_result = (f"⏱️ 命令执行超时（超过{_exec_timeout}秒未结束），系统已递归终止整棵进程树（taskkill /F /T，cmd及其子进程、孙进程一并结束）:{cmd}\n"
                                                      f"终止前输出（最后200行）:{_wait_r.get('tail', '')}\n"
                                                      f"建议:①缩小输出范围（加过滤条件/head/tail/Select-Object -First等）；"
                                                      f"②改用read_file的start_line/end_line分页读取文件；"
                                                      f"③确属长耗时命令，可在配置tool_output.exec_cmd_timeout调大超时秒数")
                                        _api.add_operation_log("AI执行命令", f"⏱️ 命令执行超时（{_exec_timeout}秒）已递归终止进程树:{cmd}", "warning")
                            except Exception as e:
                                exec_result = f"❌ 命令执行失败:{str(e)}向用户说明执行指令后得到结构化信息"
                                _api.add_operation_log("AI执行命令",f"❌ 命令执行失败:{str(e)}")
                            # P0-1: 进messages前统一截断+完整结果落盘（超长终端输出的核心兜底）
                            all_exec_results.append(_api.truncate_tool_output("exec_cmd", len(all_exec_results) + 1, exec_result))
                            continue

                        elif func_call.get("name") == "query_background_task":
                            # P1:查询后台任务状态/真实退出码/日志尾部（会话隔离，只能查本会话任务）
                            _bg_tid = (func_call["parameters"].get("task_id") or "").strip()
                            _snap = _api.background_task_manager.background_task_manager.query(_bg_tid, req.session_id)
                            if not _snap:
                                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}（请核对任务ID，或该任务已过保留期被清理）"
                            else:
                                _tail = _api.background_task_manager.background_task_manager.read_logs(_bg_tid, req.session_id, 200)
                                exec_result = _api.background_task_manager.background_task_manager.build_query_text(_snap, _tail)
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "cancel_background_task":
                            # P1:用户手动终止——递归结束整棵进程树，文案明确"用户手动终止"
                            _bg_tid = (func_call["parameters"].get("task_id") or "").strip()
                            _snap = _api.background_task_manager.background_task_manager.cancel(_bg_tid, req.session_id)
                            if not _snap:
                                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}，无法取消（请核对任务ID）"
                            else:
                                _tail = _api.background_task_manager.background_task_manager.read_logs(_bg_tid, req.session_id, 200)
                                exec_result = _api.background_task_manager.background_task_manager.build_cancel_text(_snap, _tail)
                                _api.add_operation_log("AI执行命令", f"🛑 用户手动终止后台任务[{_bg_tid}]")
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "write_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            content = func_call["parameters"]["content"]
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径写入
                            write_path = _api.get_real_physical_path(file_name, base_root=_proj.project_root)
                            # 校验是否为禁止操作路径
                            forbidden, reason = _api.is_path_forbidden(write_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止写入"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("write", file_name, "fail", reason)
                                continue
                            try:
                                import base_tools as _bt_wf
                                _bt_wf.write_text_file(write_path, content,
                                                       func_call.get("parameters", {}).get("append", False))
                                # 自动补全绝对路径返回
                                write_abs_path = _api.get_real_physical_path(write_path, base_root=_proj.project_root)
                                exec_result = f"✅ 写入文件成功:{file_name}（绝对路径:{write_abs_path}）"
                                try:
                                    import backup_service as _bs_w
                                    _bid = _bs_w.latest_id(write_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 修改前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _api._exc_trace("opt_import", _e)
                                _api.add_operation_log("文件操作", f"✅ 写入文件成功:{file_name}，绝对路径:{write_abs_path}")
                                # 异步更新RAG（局部 import asyncio 已删，改用全局 L15）
                                _api._rag_queue.enqueue(write_path)
                                # 如果路径在回合项目目录下，自动更新项目清单和手册（T-207:读快照）
                                if _proj.project_root and write_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    #  · 直接同步调用改统一入口 → 与 watchdog 走同一串行调度器（双跑消除）
                                    #  · 调度器在独立工作线程执行 → 不再阻塞事件循环
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(_proj.manual_path)
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _api._exc_trace("opt_import", _e)
                                    # 自动将新文件加入清单并更新缓存（T-207:改快照副本，全局仅在同项目时同步）
                                    rel_file_name = os.path.relpath(write_path, _proj.project_root).replace("\\", "/")
                                    _proj_file_list_sync(_proj, add=rel_file_name, refresh=True)
                                # 触发文件变动广播
                                _api.broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 写入文件失败:{str(e)}，路径:{write_path}"
                                _api.add_operation_log("文件操作", f"❌ 写入文件失败:{str(e)}，路径:{write_path}", "error")
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "create_file":
                            path = func_call["parameters"]["path"].strip()
                            raw_is_dir = func_call["parameters"].get("is_dir", False)
                            # 统一转换is_dir为布尔值，兼容字符串类型的true/false
                            if isinstance(raw_is_dir, str):
                                is_dir = raw_is_dir.strip().lower() == "true"
                            else:
                                is_dir = bool(raw_is_dir)
                            content = func_call["parameters"].get("gzt_newtext") or func_call["parameters"].get("content", "")
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径创建
                            create_path = _api.get_real_physical_path(path, base_root=_proj.project_root)
                            # 校验是否为禁止操作路径
                            forbidden, reason = _api.is_path_forbidden(create_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止创建"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("create", path, "fail", reason)
                                continue
                            # 校验路径是否已存在
                            if os.path.exists(create_path):
                                exec_result = f"❌ 创建失败:路径【{path}】已存在（标准化后路径:{create_path}）"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("create", path, "fail", "路径已存在")
                                continue
                            try:
                                if is_dir:
                                    os.makedirs(create_path, exist_ok=True)
                                    # 自动补全绝对路径返回
                                    create_abs_path = _api.get_real_physical_path(create_path, base_root=_proj.project_root)
                                    exec_result = f"✅ 文件夹创建成功:{path}（绝对路径:{create_abs_path}）"
                                    _api.add_operation_log("文件操作", f"✅ 文件夹创建成功:{path}，绝对路径:{create_abs_path}")
                                else:
                                    os.makedirs(os.path.dirname(create_path), exist_ok=True)
                                    # 支持直接写入传入内容，空则创建空文件
                                    with open(create_path, "w", encoding="utf-8") as f:
                                        f.write(content)
                                    create_abs_path = _api.get_real_physical_path(create_path, base_root=_proj.project_root)
                                    if content:
                                        exec_result = f"✅ 文件创建+写入成功:{path}（绝对路径:{create_abs_path}），共写入{len(content)}字符"
                                        try:
                                            import backup_service as _bs_c
                                            _bid = _bs_c.latest_id(create_abs_path)
                                            if _bid:
                                                exec_result += f"\n🧷 创建前快照:{_bid}（统一备份 .ai_backup）"
                                        except Exception as _e:
                                            if not isinstance(_e, ModuleNotFoundError):
                                                _api._exc_trace("opt_import", _e)
                                        _api.add_operation_log("文件操作", f"✅ 文件创建+写入成功:{path}，绝对路径:{create_abs_path}")
                                    else:
                                        exec_result = f"✅ 空文件创建成功:{path}（绝对路径:{create_abs_path}）"
                                        _api.add_operation_log("文件操作", f"✅ 空文件创建成功:{path}，绝对路径:{create_abs_path}")
                                # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                _api._rag_queue.enqueue(create_path)
                                # 如果路径在回合项目目录下，自动更新项目清单和手册（T-207:读快照）
                                if _proj.project_root and create_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(_proj.manual_path)
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _api._exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存（T-207:仅当全局仍是同一项目才写回）
                                    _proj_file_list_sync(_proj, refresh=True)
                                # 触发文件变动广播
                                _api.broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 创建失败:{str(e)}，路径:{create_path}"
                                _api.add_operation_log("文件操作", f"❌ 创建失败:{str(e)}，路径:{create_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        elif func_call.get("name") == "delete_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径删除
                            delete_path = _api.get_real_physical_path(file_name, base_root=_proj.project_root)
                            # 校验是否为禁止操作路径
                            forbidden, reason = _api.is_path_forbidden(delete_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止删除"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("delete", file_name, "fail", reason)
                                continue
                            # 校验路径是否存在
                            if not os.path.exists(delete_path):
                                exec_result = f"❌ 删除失败:路径【{file_name}】不存在（标准化后路径:{delete_path}）"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("delete", file_name, "fail", "路径不存在")
                                continue
                            try:
                                if os.path.isdir(delete_path):
                                    import shutil
                                    shutil.rmtree(delete_path)
                                else:
                                    os.remove(delete_path)
                                # 自动补全绝对路径返回
                                delete_abs_path = _api.get_real_physical_path(delete_path, base_root=_proj.project_root)
                                exec_result = f"✅ 删除成功:{file_name}（绝对路径:{delete_abs_path}）"
                                try:
                                    import backup_service as _bs_d
                                    _bid = _bs_d.latest_id(delete_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 删除前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _api._exc_trace("opt_import", _e)
                                _api.add_operation_log("文件操作", f"✅ 删除成功:{file_name}，绝对路径:{delete_abs_path}")
                                # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                asyncio.create_task(_api._run_rag(_api.rag_manager.delete_file, delete_path))
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if _proj.project_root and delete_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                    # 删除后同步移除清单中的文件（T-207:读快照）
                                    rel_file_name = os.path.relpath(delete_path, _proj.project_root).replace("\\", "/")
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(_proj.manual_path)
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _api._exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存（T-207:仅当全局仍是同一项目才写回）
                                    _proj_file_list_sync(_proj, remove=rel_file_name, refresh=True)
                                # 触发文件变动广播
                                _api.broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 删除失败:{str(e)}，路径:{delete_path}"
                                _api.add_operation_log("文件操作", f"❌ 删除失败:{str(e)}，路径:{delete_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        elif func_call.get("name") == "rename_file":
                            old_path = func_call["parameters"]["old_path"].strip()
                            new_name = func_call["parameters"]["new_name"].strip()
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径重命名
                            old_abs_path = _api.get_real_physical_path(old_path, base_root=_proj.project_root)
                            new_abs_path = os.path.join(os.path.dirname(old_abs_path), new_name).replace("\\", "/")
                            # 校验原路径是否存在
                            if not os.path.exists(old_abs_path):
                                exec_result = f"❌ 重命名失败:原路径【{old_path}】不存在（标准化后路径:{old_abs_path}）"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("rename", old_path, "fail", "原路径不存在")
                                continue
                            # 校验新路径是否已存在
                            if os.path.exists(new_abs_path):
                                exec_result = f"❌ 重命名失败:目标路径【{new_name}】已存在（标准化后路径:{new_abs_path}）"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("rename", old_path, "fail", "目标路径已存在")
                                continue
                            # 校验原路径是否禁止操作
                            forbidden_old, reason_old = _api.is_path_forbidden(old_abs_path)
                            if forbidden_old:
                                exec_result = f"⚠️ {reason_old}，禁止重命名"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("rename", old_path, "fail", reason_old)
                                continue
                            # 校验新路径是否禁止操作
                            forbidden_new, reason_new = _api.is_path_forbidden(new_abs_path)
                            if forbidden_new:
                                exec_result = f"⚠️ {reason_new}，目标路径禁止操作"
                                all_exec_results.append(exec_result)
                                _api.add_file_operation_log("rename", old_path, "fail", reason_new)
                                continue
                            try:
                                os.rename(old_abs_path, new_abs_path)
                                # verify_edit 基线随重命名迁移（统一备份 + 旧快照兜底）
                                try:
                                    import base_tools as _bt_rn2
                                    _bt_rn2.migrate_snapshot(old_abs_path, new_abs_path)
                                    import backup_service as _bs_rn
                                    _bs_rn.rename_path(old_abs_path, new_abs_path)
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _api._exc_trace("opt_import", _e)
                                # 自动补全绝对路径返回
                                new_abs_path_std = _api.get_real_physical_path(new_abs_path, base_root=_proj.project_root)
                                exec_result = f"✅ 重命名成功:{old_path} → {new_name}（新路径绝对路径:{new_abs_path_std}）"
                                try:
                                    import backup_service as _bs_r
                                    _bid = _bs_r.latest_id(new_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 重命名前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _api._exc_trace("opt_import", _e)
                                _api.add_operation_log("文件操作", f"✅ 重命名成功:{old_path} → {new_name}，新路径:{new_abs_path_std}")
                                # 异步更新RAG索引（删除旧路径，添加新路径，局部 import asyncio 已删，改用全局 L15）
                                asyncio.create_task(_api._run_rag(_api.rag_manager.delete_file, old_abs_path))
                                _api._rag_queue.enqueue(new_abs_path)
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if _proj.project_root and old_abs_path.startswith(os.path.normpath(_proj.project_root).replace("\\", "/")):
                                    # 更新文件清单:移除旧相对路径，添加新相对路径（T-207:读快照）
                                    rel_old_path = os.path.relpath(old_abs_path, _proj.project_root).replace("\\", "/")
                                    rel_new_path = os.path.relpath(new_abs_path, _proj.project_root).replace("\\", "/")
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(_proj.manual_path)
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _api._exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存（T-207:仅当全局仍是同一项目才写回）
                                    _proj_file_list_sync(_proj, add=rel_new_path, remove=rel_old_path, refresh=True)
                                # 触发文件变动广播
                                _api.broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}"
                                _api.add_operation_log("文件操作", f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        else:
                            # 判断是否是插件
                            plugin_config = _api.tool_template_manager.get_plugin_config(current_tool_name)
                            if plugin_config:
                                if not _api.tool_template_manager.is_enabled(current_tool_name):
                                    exec_result = f"❌ 插件已禁用:{plugin_config.get('name', current_tool_name)}（请在插件页或 plugin_set_enabled 中启用）"
                                    all_exec_results.append(exec_result)
                                    continue
                                if str(plugin_config.get("runtime") or "python").lower() in ("cli", "exe"):
                                    # 【FIX-PLUGIN-LOG-002】cli/exe 分支补齐「插件执行」日志与 SSE（开始/成功/失败）
                                    _pname_c = plugin_config.get('name', current_tool_name)
                                    try:
                                        _cstart = f"🔄 开始执行插件【{_pname_c}({current_tool_name})】，参数:{json.dumps(func_call.get('parameters') or {}, ensure_ascii=False)}"
                                        _api.add_operation_log("插件执行", _cstart)
                                        try:
                                            _api.push_sse_message(_skey, {
                                                "type": "operation_log",
                                                "oper_type": "插件执行",
                                                "content": _cstart,
                                                "status": "running",
                                                "timestamp": time.time()
                                            })
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_running_inner", _e)
                                    except Exception as _e:
                                        _api._exc_trace("plugin_oplog_running_outer", _e)
                                    try:
                                        import plugin_runtime as _pr
                                        # 【FIX-PLUGIN-OKFLAG-001】用 (ok, text)，不按「❌」前缀猜成败
                                        _cli_ok, _cli_out = await asyncio.to_thread(
                                            _pr.execute_cli_ex, current_tool_name,
                                            func_call.get("parameters") or {})
                                        try:
                                            if not _cli_ok:
                                                _cfail = f"❌ 执行插件【{_pname_c}】失败:{str(_cli_out)[:500]}"
                                                _api.add_operation_log("插件执行", _cfail, "error")
                                                try:
                                                    _api.push_sse_message(_skey, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _cfail,
                                                        "status": "error",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _api._exc_trace("plugin_oplog_fail", _e)
                                            else:
                                                _csuc = f"✅ 执行插件【{_pname_c}】成功，返回结果:{str(_cli_out)[:200]}"
                                                _api.add_operation_log("插件执行", _csuc)
                                                try:
                                                    _api.push_sse_message(_skey, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _csuc,
                                                        "status": "success",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _api._exc_trace("plugin_oplog_success", _e)
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_outer", _e)
                                        all_exec_results.append(f"🔧 插件结果（{current_tool_name}）:\n{_cli_out}")
                                    except Exception as _pre:
                                        try:
                                            _cexc = f"❌ 执行插件【{_pname_c}】异常:{_pre}"
                                            _api.add_operation_log("插件执行", _cexc, "error")
                                            try:
                                                _api.push_sse_message(_skey, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _cexc,
                                                    "status": "error",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _api._exc_trace("plugin_oplog_po", _e)
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_po_outer", _e)
                                        all_exec_results.append(f"❌ 插件执行失败: {_pre}")
                                    continue
                                if str(plugin_config.get("runtime") or "python").lower() in (
                                        "native-python", "python", "python-venv", "python-venv-stdio"):
                                    # 【FIX-PLUGIN-SUBPROC-001】native-python 改走子进程：插件崩溃/退出/死循环
                                    # 不再连累工作台主进程（超时 kill）。协议见 plugin_runtime.execute_native。
                                    try:
                                        import plugin_runtime as _prn
                                        # 【FIX-PLUGIN-LOG-001】补回「插件执行」日志与 SSE：
                                        # 子进程改造后旧同进程块被跳过，开始/成功/失败三类日志全部丢失。
                                        try:
                                            _pname = plugin_config.get('name', current_tool_name)
                                            _pstart = f"🔄 开始执行插件【{_pname}({current_tool_name})】，参数:{json.dumps(func_call.get('parameters') or {}, ensure_ascii=False)}"
                                            _api.add_operation_log("插件执行", _pstart)
                                            try:
                                                _api.push_sse_message(_skey, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _pstart,
                                                    "status": "running",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _api._exc_trace("plugin_oplog_running2_inner", _e)
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_running2_outer", _e)
                                        _wp = any("write" in str(x).lower()
                                                  for x in (plugin_config.get("permissions") or []))
                                        if _wp:
                                            await asyncio.to_thread(_api._external_checkpoint, f"before plugin {current_tool_name}")
                                        # 【FIX-PLUGIN-OKFLAG-001】改用 (ok, text):不再靠「以 ❌ 开头」猜成败，
                                        # 插件自身返回以 ❌ 开头的结果（如 video_editor 失败回执）不再被误判。
                                        _nat_ok, _nat_out = await asyncio.to_thread(
                                            _prn.execute_native_ex, current_tool_name,
                                            func_call.get("parameters") or {})
                                        if _wp:
                                            await asyncio.to_thread(_api._external_checkpoint, f"after plugin {current_tool_name}")
                                        _nat_res = (f"✅ 插件执行成功:{current_tool_name}\n{_nat_out}"
                                                    if _nat_ok else
                                                    f"❌ 插件执行失败:{current_tool_name}\n{_nat_out}")
                                        # 【FIX-PLUGIN-LOG-001】按 execute_native_ex 的 ok 标记区分成功/失败
                                        try:
                                            _pname2 = plugin_config.get('name', current_tool_name)
                                            _rs = str(_nat_out)
                                            if not _nat_ok:
                                                _pfail = f"❌ 执行插件【{_pname2}】失败:{_rs[:500]}"
                                                _api.add_operation_log("插件执行", _pfail, "error")
                                                try:
                                                    _api.push_sse_message(_skey, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _pfail,
                                                        "status": "error",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _api._exc_trace("plugin_oplog_fail2", _e)
                                            else:
                                                _psuc = f"✅ 执行插件【{_pname2}】成功，返回结果:{_rs[:200]}{'...' if len(_rs) > 200 else ''}"
                                                _api.add_operation_log("插件执行", _psuc)
                                                try:
                                                    _api.push_sse_message(_skey, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _psuc,
                                                        "status": "success",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _api._exc_trace("plugin_oplog_success2", _e)
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_outer2", _e)
                                        all_exec_results.append(_api.truncate_tool_output(
                                            current_tool_name, len(all_exec_results) + 1, _nat_res))
                                    except Exception as _prner:
                                        # 【FIX-PLUGIN-LOG-001】异常分支同样落日志+SSE，日志带错误摘要
                                        try:
                                            _pname3 = plugin_config.get('name', current_tool_name)
                                            _pexc = f"❌ 执行插件【{_pname3}】异常:{_prner}"
                                            _api.add_operation_log("插件执行", _pexc, "error")
                                            try:
                                                _api.push_sse_message(_skey, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _pexc,
                                                    "status": "error",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _api._exc_trace("plugin_oplog_nat_fail", _e)
                                        except Exception as _e:
                                            _api._exc_trace("plugin_oplog_nat_fail_outer", _e)
                                        all_exec_results.append(f"❌ 插件执行失败: {_prner}")
                                    continue
                                # 权限校验
                                allowed_perms = plugin_config.get("permissions", [])
                                # 校验插件是否有执行权限（可扩展用户授权逻辑）
                                try:
                                    # 记录插件执行开始日志
                                    params_str = json.dumps(func_call["parameters"], ensure_ascii=False)
                                    start_log_content = f"🔄 开始执行插件【{plugin_config['name']}({current_tool_name})】，参数:{params_str}"
                                    _api.add_operation_log("插件执行", start_log_content)
                                    # 实时推送到前端日志
                                    _api.push_sse_message(_skey, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": start_log_content,
                                        "status": "running",
                                        "timestamp": time.time()
                                    })
                                    
                                    # 加载插件入口代码，沙箱执行
                                    plugin_path = os.path.join(_api.tool_template_manager.PLUGIN_DIR, current_tool_name, plugin_config["entry"])
                                    if not os.path.exists(plugin_path):
                                        exec_result = f"❌ 插件入口文件不存在:{plugin_config['entry']}"
                                        # 记录失败日志
                                        fail_log_content = f"❌ 执行插件【{plugin_config['name']}】失败:{exec_result}"
                                        _api.add_operation_log("插件执行", fail_log_content, "error")
                                        # 推送失败日志
                                        _api.push_sse_message(_skey, {
                                            "type": "operation_log",
                                            "oper_type": "插件执行",
                                            "content": fail_log_content,
                                            "status": "error",
                                            "timestamp": time.time()
                                        })
                                        all_exec_results.append(exec_result)
                                        continue
                                    # 导入插件模块执行，强制清理缓存保证是最新代码/配置
                                    import importlib.util
                                    import sys
                                    plugin_module_name = f"plugin_{current_tool_name}"
                                    # 清理模块缓存，避免复用旧的配置和代码
                                    if plugin_module_name in sys.modules:
                                        del sys.modules[plugin_module_name]
                                    spec = importlib.util.spec_from_file_location(plugin_module_name, plugin_path)
                                    plugin_module = importlib.util.module_from_spec(spec)
                                    spec.loader.exec_module(plugin_module)
                                    # 注入合并后的用户配置（默认配置+用户修改配置）到插件模块
                                    plugin_module.plugin_config = plugin_config["merged_config"]
                                    # 调用插件主函数，传入参数（封装为字典符合插件接口定义）
                                    _write_perm = any("write" in str(x).lower()
                                                      for x in (plugin_config.get("permissions") or []))
                                    if _write_perm:
                                        await asyncio.to_thread(_api._external_checkpoint, f"before plugin {current_tool_name}")
                                    exec_result = await asyncio.to_thread(plugin_module.run, func_call["parameters"])
                                    if _write_perm:
                                        await asyncio.to_thread(_api._external_checkpoint, f"after plugin {current_tool_name}")
                                    # 记录成功日志
                                    result_str = str(exec_result)
                                    success_log_content = f"✅ 执行插件【{plugin_config['name']}】成功，返回结果:{result_str[:200]}{'...' if len(result_str)>200 else ''}"
                                    _api.add_operation_log("插件执行", success_log_content)
                                    # 推送成功日志
                                    _api.push_sse_message(_skey, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": success_log_content,
                                        "status": "success",
                                        "timestamp": time.time()
                                    })
                                    # P0-1: 插件返回进messages前统一截断+完整结果落盘（插件输出不可控，必须兜底）
                                    plugin_exec_result = f"✅ 插件执行成功:{current_tool_name}\n{exec_result}"
                                    all_exec_results.append(_api.truncate_tool_output(current_tool_name, len(all_exec_results) + 1, plugin_exec_result))
                                    continue
                                except Exception as e:
                                    exec_result = f"❌ 插件执行失败:{str(e)}"
                                    # 记录异常日志
                                    fail_log_content = f"❌ 执行插件【{plugin_config.get('name', current_tool_name)}】异常:{str(e)}"
                                    _api.add_operation_log("插件执行", fail_log_content, "error")
                                    # 推送异常日志
                                    _api.push_sse_message(_skey, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": fail_log_content,
                                        "status": "error",
                                        "timestamp": time.time()
                                    })
                                    all_exec_results.append(exec_result)
                                    continue
                            # 未知工具类型:本轮AI原文已在上方统一追加进response，此处不再重复追加
                            break
                except json.JSONDecodeError as e:
                    # 单条指令解析失败，上报错误后跳过继续执行其他指令
                    error_msg = f"❌ 指令解析失败：JSON语法错误，错误详情：{str(e)}，原始指令前200字符：{json_str[:200]}...向用户说明工具调用失败原因"
                    _api.add_operation_log("工具执行", error_msg, "error")
                    # 实时推送错误到前端日志面板
                    _api.push_sse_message(_skey, {
                        "type": "operation_log",
                        "oper_type": "工具执行",
                        "content": error_msg,
                        "status": "error",
                        "timestamp": time.time()
                    })
                    all_exec_results.append(error_msg)
                    continue

            # 所有工具执行完成后，合并结果加入上下文继续推理
            if all_exec_results:
                # P1-9.3: 错误计数精细化——仅真正的执行失败（含❌且非参数/路径/格式纠正提示）才计数；
                # 路径拦截⚠️、参数错误、解析失败等给AI的纠正信号一律不计，避免长任务被连续3次误杀
                has_error = any(
                    "❌" in res and not any(marker in res for marker in _api._NON_FATAL_RESULT_MARKERS)
                    for res in all_exec_results
                )
                if has_error:
                    consecutive_errors += 1
                else:
                    consecutive_errors = 0
                # 达到错误上限直接停止
                if consecutive_errors >=5:   # 2026-12-05:3 太激进，改 5（50 次硬停仍在）
                    final_result = "\n".join([f"🔹 指令{i+1}执行结果：{res}" for i, res in enumerate(all_exec_results)])
                    # 追加工具执行结果到结构化记忆
                    structured_content += f"工具执行结果：{final_result}\n"
                    response += final_result
                    break
                final_result = "\n".join([f"🔹 指令{i+1}执行结果:{res}" for i, res in enumerate(all_exec_results)])
                
                # 注入回复进度信息，让AI助手感知当前调用次数和剩余次数，自主规划收尾
                remaining_calls = max_tool_calls - current_calls
                if remaining_calls == 1:
                    # 倒数第二次工具结果回灌时注入强制收尾指令（上限10即第9次工具后、上限20即第19次后，自动适配任意max_chat_rounds配置）
                    progress_info = (
                        f"\n🛑【系统强制提示】工具调用轮次已经用完，当前第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次，仅剩1次回复机会。"
                        "下一轮禁止再出现【工具调用开始】等任何工具调用标记，必须立即停止调用工具，"
                        "直接输出当前任务的阶段性总结:①已完成的内容与执行结果；②未完成的事项明确告知用户，顺延到下一轮任务中执行。"
                    )
                elif remaining_calls <= 3:
                    progress_info = f"\n⚠️ 当前轮次回复次数即将用尽，当前第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次（剩余{remaining_calls}次），请优先完成核心任务并准备收尾总结，收尾总结内容中向用户说明任务进度"
                else:
                    progress_info = f"\n📊 当前进度:第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次（剩余{remaining_calls}次）"
                final_result += progress_info
                # 用户紧急补充：在主控下一次工具回执时合并送入
                try:
                    _puser = _api._pending_user_pop(_skey)
                    if _puser:
                        _ulines = "\n".join(f"- {str(x.get('query') or '')}" for x in _puser)
                        final_result += ("\n\n【用户紧急补充信息（任务执行中追加，请优先处理）】\n" + _ulines)
                        _api._trace_sched(f"user_injected session={req.session_id} count={len(_puser)}")
                except Exception as _e:
                    _api._exc_trace("pending_user_pop", _e)
                
                # ✅ 全量追加所有工具执行结果到结构化记忆
                structured_content += f"工具执行结果:{final_result}\n"
                conv_msgs.append({"role": "assistant", "content": current_response})
                conv_msgs.append({"role": "user", "content": final_result})
                # P0-6: 媒体像素补插——read_media 登记的图片/视频帧只能落在 user 角色多模态消息内（工具角色消息不接受 image_url 块）
                # 媒体像素消息插入在工具结果回灌之后、下一轮模型调用之前；无登记则零开销跳过
                try:
                    import media_reader as _mr_push
                    _pending_media = _mr_push.take_media()
                    if _pending_media:
                        _media_cfg = _mr_push.get_media_config()
                        # 总量红线闸门:超出 media_total_max_mb 时按登记顺序裁剪（至少保留1项）
                        _total_limit = int(float(_media_cfg.get("media_total_max_mb", 12.0)) * 1024 * 1024)
                        _kept_media, _used_bytes, _dropped_cnt = [], 0, 0
                        for _item in _pending_media:
                            _item_bytes = int(len(_item.get("b64", "")) * 3 / 4)
                            if _kept_media and _used_bytes + _item_bytes > _total_limit:
                                _dropped_cnt += 1
                                continue
                            _kept_media.append(_item)
                            _used_bytes += _item_bytes
                        # 组装:第一块为文字说明，其后每项媒体一个 image_url 块
                        _media_lines = [f"📎 本次共读取 {len(_pending_media)} 项媒体，随本消息传入 {len(_kept_media)} 项:"]
                        _media_blocks = [{"type": "text", "text": ""}]
                        for _idx, _item in enumerate(_kept_media, 1):
                            _m = _item.get("meta") or {}
                            _kind_cn = "图片" if _item.get("kind") == "image" else "视频帧"
                            _media_lines.append(
                                f"{_idx}. [{_kind_cn}] {_item.get('path')}｜"
                                f"{_m.get('width')}x{_m.get('height')}｜输出 {_m.get('final_size_mb')}MB"
                            )
                            _media_blocks.append({
                                "type": "image_url",
                                "image_url": {"url": f"data:{_m.get('mime', 'image/jpeg')};base64,{_item.get('b64')}"},
                            })
                        if _dropped_cnt:
                            _media_lines.append(f"⚠️ 受总量上限 {_media_cfg.get('media_total_max_mb')}MB 限制，已裁剪 {_dropped_cnt} 项未传入")
                        _media_blocks[0]["text"] = "\n".join(_media_lines)
                        conv_msgs.append({"role": "user", "content": _media_blocks})
                        _api.add_operation_log("文件操作", f"✅ 已补插多模态消息:{len(_kept_media)} 项媒体像素传入模型")
                except Exception as _media_e:
                    # 补插失败不阻断主流程（工具文字结果里已说明读取情况），仅记录日志便于排查
                    _api.add_operation_log("文件操作", f"⚠️ 媒体像素补插失败:{_media_e}", "error")
                continue
            # ========== 无工具调用直接停止 ==========
            # 【2026-10-13 根因修复·取消静默收尾（主控侧对齐次级侧已验证口径）】
            # 原逻辑:all_exec_results 为空 → 直接 break 收尾。存在一种盲区:
            #   模型输出里有工具调用开始标记（_a2b_tk_o），却因生成被截断（连"独占一行"的
            #   完整开始标记都没成形）→ 补全器够不着、A2B 切块也扫不到 → all_exec_results 为空
            #   → 被误判成"模型已给出总结" → 静默 break → 主控链路断开、用户永久失联。
            # 按用户口径:闭环只能由「模型不再调工具、给出总结」体现，代码不得代判。
            #   ① 输出里无开始标记 → 真·模型已给总结 → 正常 break（唯一合法闭环出口）;
            #   ② 输出里有开始标记但本轮零可执行块 → 截断异常，回灌纠错提示让模型重发。
            #   轮次上限（max_tool_calls，配置项）天然封顶;不设深度上限，回到模型自己判断。
            if _a2b_tk_o in current_response:
                print("[API] 检测到工具调用开始标记但本轮无完整可执行块，已回灌纠错提示要求模型重发")
                conv_msgs.append({"role": "assistant", "content": current_response})
                conv_msgs.append({"role": "user", "content": (
                    "⚠️【系统提示】你上一条回复中的工具调用块不完整:缺少"
                    "「工具名称」/「参数列表」/「" + _a2b_tk_c + "」中的一项或多项，系统无法执行。"
                    "请重新完整输出该工具调用块（四部分必须齐全），不要输出任何额外解释。")})
                continue
            # 没有任何工具执行结果，说明AI已经返回最终答案，直接停止循环
            # 本轮AI原文已在上方统一追加进response；此处仅在response为空时兜底，避免重复追加
            if not response.strip():
                response = current_response.strip()
            # 只有思考、没有正文：重试一次，明确要求输出正文
            if (not str(current_response or "").strip()
                    and not _empty_body_retried
                    and str(reasoning_content or "").strip()):
                _empty_body_retried = True
                conv_msgs.append({"role": "assistant", "content": ""})
                conv_msgs.append({"role": "user",
                                  "content": "请直接输出正文（不要只输出思考）。"})
                continue
            break

        except Exception as llm_e:
            # LLM调用全局异常捕获:所有错误友好提示，不会直接500无响应
            import traceback
            error_detail = str(llm_e)
            # 常见错误友好提示
            if "context_length" in error_detail.lower() or "context length" in error_detail.lower() or "max_tokens" in error_detail.lower() or "超出上下文" in error_detail or "上下文超限" in error_detail:
                error_msg = "❌ 上下文长度超出限制，请清空部分对话历史或新建会话后重试"
            elif "api_key" in error_detail.lower() or "unauthorized" in error_detail.lower() or "401" in error_detail:
                error_msg = "❌ API密钥无效，请检查配置中的API密钥是否正确"
            elif "timeout" in error_detail.lower() or "timed out" in error_detail.lower():
                error_msg = "❌ 请求超时，请检查网络连接后重试"
            elif "connection" in error_detail.lower() or "connect" in error_detail.lower():
                error_msg = "❌ 网络连接失败，请检查网络是否正常、API地址是否可访问"
            elif "model" in error_detail.lower() and ("not found" in error_detail.lower() or "invalid" in error_detail.lower()):
                error_msg = "❌ 模型名称无效，请检查配置中的模型名是否正确"
            else:
                error_msg = "❌ 未知错误，请稍后重试"
            # 推送完整正式内容
            _api.push_sse_message(_skey, {
                "type": "ai_output",
                "content": error_msg,
                "timestamp": time.time()
            })
            _api.add_operation_log("AI调用", error_msg, "error")
            print(f"❌ LLM调用异常:{str(llm_e)}")
            traceback.print_exc()
            response = error_msg
            # P0-4: 致命错误必须跳出while，否则下一轮带着异常上下文继续推理，造成任务假死/中途断流
            break

    # 【方案B】保存本轮实际发送的消息（含工具结果），供下一轮原样复用
    try:
        if _ledger_on and _inject_order != "old":
            # 补：最终回答（不含工具调用的收尾文本）也要进账本，否则下一轮只看到工具结果
            _final_txt = str(current_response or "").strip()
            if _final_txt and (not conv_msgs or conv_msgs[-1].get("role") != "assistant"):
                conv_msgs.append({"role": "assistant", "content": _final_txt})
            import msg_ledger as _ml2
            # 账本不再按字符数裁剪历史；上下文规模由 token 压缩器统一控制。
            _saved = _ml2.save(current_project_name, req.session_id, conv_msgs,
                               max_chars=10 ** 9)
            print(f"[CTX] 账本已保存 {_saved} 条")
    except Exception as _lse:
        print(f"⚠️ 账本保存失败（不影响对话）: {_lse}")

    # 每次 API 调用已在流结束时单独记账；这里仅打印本轮汇总，不能再写一条
    # api_turn 汇总，否则看板会把同一批 token 重复统计一遍。
    try:
        if _usage_total["calls"] > 0:
            print(f"[Usage] 本轮 {_usage_total['calls']} 次调用累计: "
                  f"in={_usage_total['prompt']} out={_usage_total['completion']}")
    except Exception as _ue:
        print(f"[UsageStats] 主控用量记录失败（忽略）: {_ue}")

    # P0-4: done事件从循环内finally移到while外，整轮任务只推送一次
    # （原位置每轮工具调用都推done，前端误判任务结束提前关闭通道/熄灭能量条，是任务中断的核心原因之一）
    _api.push_sse_message(_skey, {
        "type": "done",
        "timestamp": time.time()
    })
    _api.CHAT_STOP_SIGNALS.discard(_skey)

    # 4. 自动将所有对话内容写入记忆库，无任何限制
    final_structured = structured_content.strip()
    # 只要有对话内容（哪怕被打断/短内容）都写入记忆库
    if req.query.strip() or final_structured.strip():
        # 结构化记忆内容生成，外层格式完全保留原有规范
        import re
        # 【P1·根因修复】上下文净化（顺序调整:摘要替换提前、裸JSON剥离与空行收敛后置）
        #   ① 保留「第N轮交互」轮次标记（结构化多轮，便于日后排查），仅去掉"AI输出:"前缀
        #   ② 去掉工具调用原文块（严格成对匹配「工具调用开始…工具调用结束」），工具结果摘要行保留
        #   ③ 空行收敛改到摘要替换之后统一执行（见下方后置净化）
        final_structured = re.sub(r'(【第\d+轮交互】)\s*\n?AI输出[:\uFF1A]\s*', r'\1\n', final_structured)
        # 标记拆分拼接:规避外层指令解析截断（源码中不出现连续完整标记）
        _TK_O = chr(0x3010) + "工具调用" + "开始" + chr(0x3011)
        _TK_C = chr(0x3010) + "工具调用" + "结束" + chr(0x3011)
        # T-1526:工具调用块由「成对整块删除」改为「压成一行结构摘要」——保留工具名与成败，压缩不是清空
        def _tk_summary(_m):
            _blk = _m.group(0)
            _name_m = re.search(r'工具名称[:：]\s*([^\n\r]+)', _blk)
            _name = _name_m.group(1).strip() if _name_m else "未知工具"
            # T-1528【低危修复】成败按「本块在本轮中的序号 = 指令N」精确对齐:
            #   序号取本轮起点到本块结尾之间的块数（1 基），再到本轮全段里找「指令N执行结果」；
            #   找不到即「未确认」——不再借首条结果兜底（不许猜，避免把他块成败安到本块头上）。
            _rs = _m.string.rfind('【第', 0, _m.start())
            _s0 = _rs if _rs != -1 else 0
            _nx = re.search(r'【第\d+轮交互】', _m.string[_m.end():])
            _s1 = _m.end() + _nx.start() if _nx else len(_m.string)
            _seq = len(re.findall(_TK_O, _m.string[_s0:_m.end()]))
            _hit = re.search(r'🔹 指令' + str(_seq) + r'执行结果[:\uFF1A]\s*([✅❌])', _m.string[_s0:_s1])
            if _hit:
                _state = "失败" if _hit.group(1) == "❌" else "成功"
            else:
                _state = "未确认"
            # T-1569【用户拍板 B·标记后补全】由单行摘要改「标准调用格式骨架」落盘:
            #   目的——历史里给出可模仿的正确调用形状；硬前置是 _build_history_text 外层的
            #   「【历史记录·仅作格式参考·勿重复执行】」包裹标记（已先落，无标记不得单独合入本段）。
            #   仍守关键决策2「压缩不是清空」:工具名、参数、成败三样全留痕，缺一不可。
            #   参数只留骨架:逐行截断 + 总量封顶，防大文件内容/长命令把上下文重新撑爆
            #   （否则等于逆转 T-1526 摘要化的立意）。
            #   标记复用 _TK_O/_TK_C 闭包变量，源码不出现连续完整标记（对齐 L3486~3487 拆分拼接约定）。
            _PARAM_MAX_LINES = 10      # 参数行数上限；如需改走配置中心须另派（本轮限定只动落盘链路）
            _PARAM_MAX_CHARS = 120     # 单参数行字符上限；同上
            _plines = []
            _pm = re.search(r'参数列表[:\uFF1A][ \t]*\n?([\s\S]*)', _blk)
            if _pm:
                _pbody = _pm.group(1)
                _pci = _pbody.rfind(_TK_C)
                if _pci != -1:
                    _pbody = _pbody[:_pci]
                for _ln in _pbody.splitlines():
                    _ln = _ln.strip()
                    if not _ln:
                        continue
                    if len(_ln) > _PARAM_MAX_CHARS:
                        _ln = _ln[:_PARAM_MAX_CHARS] + "…（已截断）"
                    _plines.append(_ln)
                    if len(_plines) >= _PARAM_MAX_LINES:
                        _plines.append("……（其余参数已省略）")
                        break
            _out = [_TK_O, "工具名称:" + _name, "参数列表:"]
            _out.extend(_plines if _plines else ["（无参数）"])
            _out.append(_TK_C)
            _out.append("🔧 执行结果:" + _state)
            return "\n".join(_out) + "\n"
        final_structured = re.sub(_TK_O + r'[\s\S]*?' + _TK_C + r'\s*', _tk_summary, final_structured)
        # T-1528:行首「工具执行结果:」前缀的剥离已后置到 _strip_naked_tool_json 之后（见下方），
        #   此处改为保留该字样，供括号配对的越界屏障（_strip_naked_tool_json 约束3）使用。
        # 🔹 修复1:兼容全角/半角冒号，匹配所有读取文件成功场景（当前项目/全局/白名单/仓库根目录/全路径/跨目录），正确提取文件名
        # T-1532【收口前瞻加固】原前瞻 (?=\n🔹 指令|\n【第|\Z) 强制要求前置换行；裸贴形态（结果行紧贴下一轮标记）下
        #   前置净化已把行尾换行吃掉，两个分支均失配 → 只剩 \Z 收口 → 吞掉下一轮整段。改为 \n? 可选前导换行，
        #   仅放宽「【第」分支（\n? 可选前导换行 + 锚定完整轮次标记，不误伤正文里的裸「【第」），
        #   「🔹 指令」分支仍要求前置换行，避免正文同行出现该字样时提前截断。
        # T-1532【自验暴露·真实代码缺陷修复】裸贴形态（结果行紧贴下一轮标记、中间无换行）下:
        #   原「成功[:：](.+?)\n」强制要求文件名后跟换行，而该换行只存在于「下一轮标记之后」→
        #   文件名捕获把「【第N轮交互】」连同其后整段吞进 group1，[\s\S]*? 只能靠 \Z 收口 → 下一轮被整段删除。
        #   改为「文件名捕获以换行或轮次标记为界」:裸贴时 group1 止于标记前，边界交还下方 \n?【第 前瞻，两轮内容全留。
        final_structured = re.sub(
            # T-1532【二次加固·实跑暴露】前瞻「【第」分支再收紧:真轮次标记经前置换行净化后其后恒为换行，
            #   故要求标记后接 (?=\s*(?:\n|\Z))；正文同行出现的「【第N轮交互】」字样不再被当轮界提前收口（防残留）。
            r'🔹 指令\d+执行结果[:：]✅ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|文件)成功[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 读取文件「\1」成功，完整内容已在对话中返回，可随时重新调用查看',
            final_structured
        )
        # 🔹 修复2:兼容全角/半角冒号，匹配所有读取文件失败场景，替换长错误栈为摘要（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】同 修复1:失败分支同步收窄文件名捕获边界 + 轮界须为真标记（其后接换行/文末）
            r'🔹 指令\d+执行结果[:：]❌ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|项目文件|仓库文件|文件)失败[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：❌ 读取文件「\1」失败，可重新调用工具查看详细错误信息',
            final_structured
        )
        # 🔹 新增：替换文件编辑/写入/创建/删除/重命名类操作的长内容为摘要，避免大段JSON/代码存入记忆
        # T-1532【收口前瞻加固】同 修复1:仅放宽「【第」分支（\n? + 完整轮次标记锚定），裸贴形态不再落到 \Z 吞下一轮
        final_structured = re.sub(
            # T-1532【二次加固】同 修复1:操作类分支同步收窄文件名捕获边界 + 轮界须为真标记
            r'🔹 指令\d+执行结果[:：]✅ (?:edit_file|write_file|create_file|delete_file|rename_file)操作成功[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ \1操作成功，操作详情可查看操作日志',
            final_structured
        )
        # 🔹 新增：替换RAG检索长代码片段为摘要，避免大段检索结果占满记忆（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】检索分支:轮界须为真标记（其后接换行/文末），正文同行字样不提前收口
            r'🔹 指令\d+执行结果[:：]✅ 代码检索结果[:：]\n[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 代码检索完成，匹配结果已在对话中返回，可随时重新检索',
            final_structured
        )
        # 🔹 新增：替换命令执行长输出为摘要，避免大段终端输出存入记忆（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】命令分支:轮界须为真标记（其后接换行/文末），正文同行字样不提前收口
            r'🔹 指令\d+执行结果[:：]✅ 命令执行成功[:：]命令[:：].+?标准输出[:：][\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 命令执行成功，输出结果已在对话中返回',
            final_structured
        )
        # 【M2·根因修复·后置】剥离"无标记包裹的裸工具调用对象"（模板版本字段形态）:
        #   已后置到全部摘要替换之后（大段含 `{` 的原文已被压成一行），误命中率降到接近 0
        final_structured = _api._strip_naked_tool_json(final_structured)
        # T-1528【时序回归修复·方案A】剥离残留的行首「工具执行结果:」前缀（全/半角冒号），行首锚定不误伤正文提及:
        #   原位置在两处摘要替换之间，会提前抹掉「工具执行结果」字样 —— 而该字样正是 _strip_naked_tool_json
        #   约束3 的越界屏障；屏障一旦失配，裸对象未闭合时括号配对会跨过结果行整段删除（结果行丢失）。
        #   后置到本函数之后屏障即恢复；五条兜底正则起点为「🔹 指令\d+执行结果」，不依赖该前缀，位置调整不影响命中。
        #   冒号用 \uFF1A 转义书写:等价于原 [半角/全角] 字符类，避免全角冒号在编辑链路中被转成半角而削弱匹配
        final_structured = re.sub(r'(?m)^工具执行结果[:\uFF1A]\s*', '', final_structured)
        # 收敛连续空行，避免历史里出现大片空白（后置到净化最后一步）
        final_structured = re.sub(r'\n{3,}', '\n\n', final_structured).strip()
        content = f"用户问:{req.query}\n回答:{final_structured}"
        tags = []
        # 自动判断内容类型打标签
        if any(key in content for key in [".py", ".md", "函数", "接口", "代码", "变量", "类"]):
            tags.append("code")
        if any(key in content for key in ["工具调用", "exec_cmd", "rag_search", "read_file", "write_file"]):
            tags.append("tool")
        if any(key in content for key in ["阈值", "配置", "参数", "设置", "config"]):
            tags.append("config")
        # 默认加chat标签
        if not tags:
            tags.append("chat")
        # 新增:自动注入当前项目名作为记忆标签
        # 【T-207】记忆标签项目名取回合快照
        project_name = _proj.project_name or "default"
        tags.append(f"project:{project_name}")
        # 旧对话向量记忆已停用：上下文只使用 msg_ledger
    # 同步更新全局持久化历史，自动按配置轮数轮动（使用全局 history_context_rounds）
    from model_registry import get_slot_config as _get_slot_cfg_save
    _save_slot_cfg = _get_slot_cfg_save(int(getattr(req, "model_slot", 1) or 1)) or {}
    _save_hist_rounds = 10 ** 9  # 由压缩阈值控制_rounds"]
    # 【PERF-004 卡顿修复·方案A】原为裸同步调用:函数内部 load_global_history 读盘 +
    # json.dump 全量写盘，在事件循环线程执行会阻塞 SSE 推送与页面切换。
    # 改用 asyncio.to_thread 丢默认线程池（函数无返回值，无需接住）。
    # 旧全局历史已停用：上下文只使用 msg_ledger

    # 记忆落盘后推送"整轮真正结束"信号:前端收到memory_saved事件才熄灭能量条
    # add_memory在全部工具链完成后同步执行，是比ai_output/done更晚的业务终态；
    # 置于if块外无条件发送（即使本轮无记忆写入），对话确实结束，能量条不会卡死
    _api.push_sse_message(_skey, {
        "type": "memory_saved",
        "timestamp": time.time()
    })

    # T4: 解析主控回复中的 @角色 → 自动派发（对话驱动主线 甲-2/甲-2a/Q3）
    # 旁路派发:仅当主控回复命中可用角色 mention 时触发;任何异常只打印,绝不改原返回值
    # [DISPATCH-DIAG] 临时诊断日志（定位"回复带 @角色却没派发"真因，定位后删除本段）
    _dispatched = False
    if _early_dispatched:
        _dispatched = True
    else:
        _dispatched = _dispatch_from_response(req, str(response or ""), _round_texts, current_project_name)
    # 【B2】本轮没有派发 → 记一次"主控空转轮"（问问题、讨论、解释都算），派发时随任务带走
    if not _dispatched:
        try:
            if len(_api._MAIN_TURNS_SINCE_DISPATCH) > 200:
                _api._MAIN_TURNS_SINCE_DISPATCH.clear()
            # 【T-271】空转计数按复合键落桶（_SessionKeyDict 自动归一化）
            _sid_key = _skey
            _api._MAIN_TURNS_SINCE_DISPATCH[_sid_key] = _api._MAIN_TURNS_SINCE_DISPATCH.get(_sid_key, 0) + 1
        except Exception as _e:
            _api._exc_trace("main_turns_counter", _e)

    # 【2026-12-07】对话结束冲刷 RAG 写队列（后台线程执行，不阻塞返回）
    try:
        _api._rag_queue.flush()
    except Exception as _e:
        _api._exc_trace("rag_queue_flush", _e)

    # 【T-191】旧交互打点已下线（半死埋点，数据落冻结目录，随 T-191 一并清理）。
    # 新增:记录AI回复完成日志
    return {"response": response, "recalled_memory_count": len(recall_result["memory_recall"]), "session_id": req.session_id}

@router.get("/api/chat/stream/{session_id}")
async def chat_stream(session_id: str, request: Request, fast: bool = False, project: str = ""):
    # 【FIX-SSE-DISCONNECT-001·B】request 由 FastAPI 自动注入，不进查询串，前端调用方式零影响
    """SSE流式推送AI输出通道，完全独立于推理逻辑，实现显示与推理100%解耦

    【方案A·回放提速】fast 参数（query: ?fast=1）:
      · 仅影响「建连时的历史快照回放节奏」，与实时流式完全无关（实时 chunk 不受任何影响）；
      · fast=False（默认）:保持原 18ms/条 打字机节奏；
      · fast=True（前端切回/刷新时使用）:回放 0ms 快发，整体从秒级压到毫秒级；
      · 回放的内容 / 顺序 / 条数 100% 不变，仅改下发节奏 —— 前端气泡最终形态与逐字回放完全一致。
    """
    import asyncio
    _api.global_event_loop = asyncio.get_running_loop()
    _api._EVENT_LOOP_THREAD_ID = threading.get_ident()
    queue = asyncio.Queue()
    # 【T-271】订阅键复合:project 查询参数（前端建连时带上当前项目）缺省取当前项目
    _skey = _api.session_key(session_id, project)
    # 订阅池模式:同一会话可挂多个窗口队列，实现双窗实时同达（对齐 RECALL_SUBSCRIBERS 范式）
    _api.SSE_CONNECTIONS.setdefault(_skey, set()).add(queue)
    
    async def event_generator():
        # 【新增·根因级】连接建立时，对「次级通道 sec_{slot}」一次性重放当前轮快照。
        # 根因:次级事件由编排器在后台线程主动推送（先于浏览器 EventSource 建连），
        #      旧实现在"无订阅者"时直接丢弃 → 用户必须切页回读才能看到内容。
        # 范围:仅 sec_ 前缀通道；主控 default 保持原状（它已有 syncLastOutput 快照拉取兜底，
        #      若此处也重放会造成双通道重复显示，故显式排除）。
        if session_id.startswith("sec_"):
            try:
                _snap0 = _api.SESSION_LAST_OUTPUT.get(session_id)
                _rev = list(_snap0.get("events") or []) if _snap0 else []
                if _rev:
                    # 【回放节奏真实化·新增】先下发"回放开始"标记与总条数，
                    # 前端据此进入"回放期"（期间不做整段重建式合并，保护逐字气泡不被旧落盘内容顶掉）。
                    _begin = json.dumps({"type": "sec_replay_begin", "total": len(_rev)},
                                        ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _api._sse_frame(_begin)
                    # 【回放节奏真实化·重写】按事件类型分速回放（替换原"固定 5ms / 超 300 条压到 1.5s"口径）:
                    #   · ai_output_stream / ai_reasoning / think（逐字正文与思考）→ 18ms/条（≈55 字/秒，接近真人打字节奏）；
                    #   · dispatch / report / ai_output / secondary_summary（结构性节点）→ 5ms/条；
                    #   · 总时长上限 12 秒:超出按比例整体压缩，单条下限保底 2ms（长任务回放不至于久等）。
                    # 【方案A·回放提速】节奏常量按 fast 参数分支（默认保持原口径不变）:
                    #   · 默认（fast=False）:18ms/5ms 打字机节奏 + 12s 总时长上限（实时任务进行中的流式观感不受影响）；
                    #   · fast=True:正文 2ms/条 + 元事件 0ms + 1.5s 总上限 → 毫秒级铺完但不 0ms 全量灌入（SEC-HOST-002 收敛卡顿）；
                    #     配合下方循环体的"每 50 条 sleep(0) 让出事件循环"，避免一次性大量 yield 堵住 asyncio 主循环。
                    if fast:
                        _IV_TEXT = 0.002
                        _IV_META = 0.0
                        _TOTAL_CAP = 1.5
                        _IV_FLOOR = 0.0
                    else:
                        _IV_TEXT = 0.018
                        _IV_META = 0.005
                        _TOTAL_CAP = 12.0
                        _IV_FLOOR = 0.002
                    _text_kinds = ("ai_output_stream", "ai_reasoning", "think")
                    _est_total = 0.0
                    for _ev in _rev:
                        _et0 = str(_ev.get("type") or "") if isinstance(_ev, dict) else ""
                        _est_total += _IV_TEXT if _et0 in _text_kinds else _IV_META
                    _scale = (_TOTAL_CAP / _est_total) if (_est_total > _TOTAL_CAP and _est_total > 0) else 1.0
                    # 【回放期排空实时队列·新增】每回放一条前，先排空一次 queue 并暂存到 _pending_live:
                    #   避免"回放期间生成器停在 for 循环里、不消费实时队列"，
                    #   导致回放期间新到的实时 chunk 全堆在 queue、回放结束时一次性涌出（又一次整段蹦出）。
                    _pending_live = []
                    # 【方案A·回放提速】_emitted:统计已下发条数，仅 fast 模式（_iv==0）时使用——
                    #   每 50 条主动 sleep(0) 让出事件循环一次，保证毫秒级铺完的同时不阻塞心跳/取消信号处理。
                    _emitted = 0
                    for _ev in _rev:
                        try:
                            while True:
                                try:
                                    _pending_live.append(queue.get_nowait())
                                except asyncio.QueueEmpty:
                                    break
                            _et = str(_ev.get("type") or "") if isinstance(_ev, dict) else ""
                            _base = _IV_TEXT if _et in _text_kinds else _IV_META
                            _iv = max(_IV_FLOOR, _base * _scale)
                            _es = json.dumps(_ev, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                            yield _api._sse_frame(_es)
                            # 【方案A·回放提速】分发节奏分支:
                            #   · _iv > 0（默认 fast=False）→ 走原有单条 sleep 节奏，观感完全不变；
                            #   · _iv == 0（fast=True）→ 每 50 条 sleep(0)，避免一次性大量 yield 把
                            #     asyncio 事件循环堵住（否则心包/取消信号将无法及时处理）。
                            if _iv > 0:
                                await asyncio.sleep(_iv)
                            else:
                                _emitted += 1
                                if _emitted % 50 == 0:
                                    await asyncio.sleep(0)
                        except Exception:
                            continue
                    # 【回放期排空实时队列·新增】回放结束后，先把暂存的实时事件按原序补发，
                    #   再进入下方 while True 实时循环（既不堆积堆爆内存，也不丢事件）。
                    for _pd in _pending_live:
                        try:
                            _ps = json.dumps(_pd, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                            yield _api._sse_frame(_ps)
                        except Exception:
                            continue
                    # 【回放节奏真实化·新增】下发"回放结束"标记，前端据此解除保护并做一次最终对齐。
                    _end = json.dumps({"type": "sec_replay_end"}, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _api._sse_frame(_end)
                elif _snap0 and (_snap0.get("query") or _snap0.get("reasoning") or _snap0.get("output")):
                    # 兼容老会话（本次改动前产生的快照无 events 字段）→ 退回单条 sec_snapshot 补齐
                    _replay = {
                        "type": "sec_snapshot",
                        "query": _snap0.get("query") or "",
                        "reasoning": _snap0.get("reasoning") or "",
                        "output": _snap0.get("output") or "",
                        "done": bool(_snap0.get("done")),
                    }
                    _rs = json.dumps(_replay, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _api._sse_frame(_rs)
            except Exception as _re:
                print(f"[SSE] 次级快照重放失败（已忽略，不影响实时流）: {_re}")
        try:
            while True:
                # 【FIX-SSE-DISCONNECT-001·B】主动断连检测:前端关闭/切页后立即退出，
                # 避免继续向已关闭连接 yield 触发 h11 LocalProtocolError 刷屏
                if await request.is_disconnected():
                    return
                # 等待消息或30秒超时（心跳间隔）
                get_task = asyncio.create_task(queue.get())
                done, pending = await asyncio.wait(
                    [get_task],
                    timeout=30,
                    return_when=asyncio.FIRST_COMPLETED
                )
                # 主动取消pending任务，避免残留报pending销毁错误
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                if done:
                    # 有消息推送正常发送
                    data = done.pop().result()
                    json_str = json.dumps(data, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {json_str}\n\n"
                else:
                    # 无消息发送心跳包保活
                    heartbeat = json.dumps({"type": "heartbeat", "timestamp": time.time()}).replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {heartbeat}\n\n"
        except asyncio.CancelledError:
            # 正常取消，忽略
            pass
        except Exception as e:
            # 【FIX-SSE-DISCONNECT-001·C】客户端断连的协议级异常兜底:
            # h11.LocalProtocolError / h11.ConnectionClosed 均继承自 Exception（非 ConnectionError 子类），
            # 必须按「类名 + 模块名前缀」白名单识别；循环外 except 不能用 break，return 等价安全退出。
            _ename = type(e).__name__
            _emod = type(e).__module__ or ""
            if _ename in ("LocalProtocolError", "ConnectionClosed", "ClientDisconnected", "ClientDisconnect") \
                    or _emod.startswith("h11") or _emod.startswith("uvicorn"):
                return
            # 非断连类真错误:打印上下文后上抛，绝不静默吞掉
            print(f"⚠️ SSE连接异常断开: session_id={session_id}, 错误: {str(e)}")
            raise
        finally:
            # 无论正常还是异常，都清理本连接，避免残留无效队列导致消息丢失
            # 订阅池模式:仅移除本连接队列，不影响同会话其他窗口
            _qs = _api.SSE_CONNECTIONS.get(_skey)
            if _qs is not None:
                _qs.discard(queue)
                if not _qs:
                    _api.SSE_CONNECTIONS.pop(_skey, None)
    
    return EventSourceResponse(event_generator(), media_type="text/event-stream")

@router.get("/api/chat/last_output/{session_id}")
async def get_last_output(session_id: str, project: str = ""):
    """方案A:返回指定会话本轮输出的实时快照（query/reasoning/output/done），供前端切回后补齐断线期间丢弃的流式增量"""
    # 【T-271】按复合键取快照（project 可选，缺省取当前项目）
    snap = _api.SESSION_LAST_OUTPUT.get(_api.session_key(session_id, project))
    if not snap:
        return {"code": 200, "data": None}
    return {"code": 200, "data": snap}

# ===== 会话消息持久化（方案A:重启后对话不丢，与 latest_chat_history_*.json 记忆文件完全隔离）=====
class ChatHistorySaveRequest(BaseModel):
    project: str = "default"
    messages: List[Dict[str, Any]] = []
    # 【T-1391·B】跨窗用户消息广播所需字段（老前端不传时按默认值兜底，行为与改前完全一致）:
    #   session_id       —— 对话通道名，决定广播投到哪个订阅池（主对话页恒为 "default"）
    #   last_user_msg_id —— 本次落盘中"最后一条 user 消息"的 client_msg_id，作为跨窗去重唯一键
    session_id: str = "default"
    last_user_msg_id: str = ""

    @field_validator("messages")
    @classmethod
    def _cap_messages(cls, v):
        """PERF-FIX-002 P0-A-2:兜底条数上限。
        中间件依赖 Content-Length，chunked 传输或代理改写时该头可能缺失，
        此处在对象构造阶段再兜一层，超限直接 422 拒绝，绝不进入写盘逻辑。
        """
        if v and len(v) > 400:
            raise ValueError("messages 超过 400 条上限")
        return v

def _safe_chat_history_file(project: str) -> str:
    """获取项目对应的会话消息持久化文件路径（sessions/chat_{项目}.json）"""
    safe = re.sub(r'[\\/*?:"<>|]', "_", project or "default")
    safe = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", safe) or "default"
    sessions_dir = os.path.join(_api.BASE_DIR, "sessions")
    os.makedirs(sessions_dir, exist_ok=True)
    return os.path.join(sessions_dir, f"chat_{safe}.json")

def _write_chat_history_file(path: str, messages, do_fsync: bool = True) -> None:
    """串行化会话历史文件写入，避免并发 to_thread 同时占用同一 .tmp 文件。

    PERF-FIX-002 P1-2:do_fsync 默认 True 保持兼容（其它调用点零改动）；
    合并写盘路径传 False —— 会话历史非关键数据，前端 localStorage 仍有副本，不值得付 fsync 代价。
    """
    with _api._CHAT_HISTORY_WRITE_LOCK:
        _api._atomic_write_json(path, messages, None, do_fsync)


def _merge_scheduled_locked(path: str, messages) -> list:
    """【T-276】前端落盘前合并:把文件里已有的定时任务条目（source == "scheduled"）补回前端数组，
    避免前端旧数组把后端追加的定时任务回合覆盖掉。调用方须已持有 _CHAT_HISTORY_WRITE_LOCK。
    已在前端数组里的（同 sched_key）不重复补。"""
    _incoming = list(messages or [])
    try:
        if not os.path.exists(path):
            return _incoming
        with open(path, "r", encoding="utf-8") as _f:
            _cur = json.load(_f)
        if not isinstance(_cur, list):
            return _incoming
        _have = set()
        for _m in _incoming:
            if isinstance(_m, dict) and _m.get("sched_key"):
                _have.add(str(_m.get("sched_key")))
        _missing = [m for m in _cur
                    if isinstance(m, dict) and m.get("source") == "scheduled"
                    and str(m.get("sched_key") or "") and str(m.get("sched_key")) not in _have]
        return (_incoming + _missing) if _missing else _incoming
    except Exception as _e:
        print(f"[scheduled_history] 合并定时任务历史失败(已忽略): {str(_e)[:120]}")
        return _incoming


def _write_chat_history_file_merged(path: str, messages) -> None:
    """【T-276】读-合并-写在同一次锁内完成（与 append_scheduled_history 共用同一把写锁，避免互相覆盖）。"""
    with _api._CHAT_HISTORY_WRITE_LOCK:
        _merged = _merge_scheduled_locked(path, messages)
        _api._atomic_write_json(path, _merged, None, False)


def append_scheduled_history(project: str, task_id: str, task_name: str,
                             prompt: str = "", reply: str = "", status: str = "success",
                             error: str = "", report_file: str = "",
                             executed_at: str = "") -> bool:
    """【T-276】定时任务回合落盘:把「触发条 + 主控回复」追加写入目标项目对话历史文件。

    - 落盘位置:sessions/chat_<project>.json（与前端 /api/chat/history/save 同一文件、同一数组结构）
    - 触发条:{"type": "scheduled", "source": "scheduled", "content": "⏰ 定时任务「名称」已触发",
              "task_id", "task_name", "time": "HH:MM", "scheduled_at", "status", "report_file", "sched_key"}
    - 回复条:{"type": "ai", "source": "scheduled", "content": 主控回复, "task_id", "task_name",
              "time", "scheduled_at", "status", "report_file", "sched_key"}
    - 幂等:sched_key = f"{task_id}@{executed_at}"，文件里已有同 key → 跳过（同一 task_id 同一轮不重复写）
    - 并发:读-追加-写在 _CHAT_HISTORY_WRITE_LOCK 内完成（与 _write_chat_history_file 同一把锁）
    """
    try:
        _at = str(executed_at or "").strip() or time.strftime("%Y-%m-%d %H:%M:%S")
        _hhmm = _at[11:16] if len(_at) >= 16 else ""
        _key = f"{task_id}@{_at}"
        _name = str(task_name or "定时任务")
        _st = "fail" if str(status or "").lower() in ("fail", "failed", "error") else "success"
        _reply = str(reply or "").strip()
        if not _reply:
            _reply = (f"⚠️ 定时任务「{_name}」执行失败：{str(error or '未知错误')[:500]}"
                      if _st == "fail" else "（无回复）")
        _base = {"source": "scheduled", "task_id": str(task_id or ""), "task_name": _name,
                 "time": _hhmm, "scheduled_at": _at, "status": _st,
                 "report_file": str(report_file or ""), "sched_key": _key}
        _trigger = dict(_base, type="scheduled",
                        content=f"⏰ 定时任务「{_name}」已触发",
                        prompt=str(prompt or "")[:300])
        _reply_msg = dict(_base, type="ai", content=_reply)
        if _st == "fail":
            _reply_msg["error"] = str(error or "")[:300]
        _path = _safe_chat_history_file(project)
        with _api._CHAT_HISTORY_WRITE_LOCK:
            _cur = []
            try:
                if os.path.exists(_path):
                    with open(_path, "r", encoding="utf-8") as _f:
                        _d = json.load(_f)
                    if isinstance(_d, list):
                        _cur = _d
            except Exception:
                _cur = []
            if any(isinstance(x, dict) and str(x.get("sched_key") or "") == _key for x in _cur):
                return False
            _api._atomic_write_json(_path, list(_cur) + [_trigger, _reply_msg], None, False)
        return True
    except Exception as _e:
        print(f"[scheduled_history] 追加定时任务对话历史失败: {str(_e)[:160]}")
        return False

async def _schedule_history_flush(project: str, messages: list) -> None:
    """登记待落盘消息；已有等待中的合并任务时直接复用，不再新建（保证窗口内只写一次）。"""
    _api._HISTORY_PENDING[project] = messages
    if _api._HISTORY_FLUSH_TASK is not None and not _api._HISTORY_FLUSH_TASK.done():
        return
    _api._HISTORY_FLUSH_TASK = asyncio.create_task(_flush_history_later())

async def _flush_history_later() -> None:
    """PERF-FIX-002 收尾:改为循环消费——写盘期间新登记的请求由下一轮带走，
    避免"最后一次请求恰在写盘期间到达且此后无新请求"导致永久滞留不落盘。"""
    try:
        while True:
            await asyncio.sleep(0.5)
            async with _api._HISTORY_FLUSH_LOCK:
                pending = dict(_api._HISTORY_PENDING)
                _api._HISTORY_PENDING.clear()
            if not pending:
                return
            for _proj, _msgs in pending.items():
                try:
                    _path = _safe_chat_history_file(_proj)
                    # 【T-276】前端旧数组落盘时合并保留后端追加的定时任务条目（同锁读-合并-写）
                    await asyncio.to_thread(_write_chat_history_file_merged, _path, _msgs)
                except Exception as _e:
                    print(f"[history/save] 合并写盘失败(已忽略): {str(_e)[:120]}")
    finally:
        _api._HISTORY_FLUSH_TASK = None

# ===== 【批4-C2·T-1424】主窗输入投递中继（写权归悬浮窗）=====
# 主窗（isFloat=false）不再直调 /api/chat，改为把用户输入投递到本端点；本端点纯转发，
# 由悬浮窗实例落盘 + 调模型 + 广播，主窗靠 user_message_saved 回读 + pending 兜底。
# 硬约束（与下方 user_message_saved 广播段同口径，逐条对齐）:
#   ① 不改 SSE_CONNECTIONS、不入回放白名单（push_sse_message 内 _stype 白名单只列既有 6 类）；
#   ② 零落盘、零模型调用、零 history/save 调用，纯转发；
#   ③ client_msg_id 必须非空（前端 pending 与悬浮窗落盘 id 一致，是幂等去重的前提）。
class RelayInputRequest(BaseModel):
    project: str = "default"
    session_id: str = "default"
    client_msg_id: str = ""
    content: str = ""
    attachments: List[Dict[str, Any]] = []


@router.post("/api/chat/relay_input")
async def relay_chat_input(req: RelayInputRequest):
    """主窗输入投递中继:经订阅池转给悬浮窗执行（本端点零写盘、零模型调用、不写 SSE_CONNECTIONS）"""
    _mid = str(req.client_msg_id or "").strip()
    if not _mid:
        return JSONResponse(status_code=400, content={"code": 400, "msg": "client_msg_id 不能为空"})
    _sid = str(req.session_id or "default")
    _api.push_sse_message(_sid, {
        "type": "float_relay_input",
        "project_name": str(req.project or "default"),
        "session_id": _sid,
        "msg_id": _mid,
        "content": req.content,
        "attachments": req.attachments or [],
    })
    return {"code": 200}

@router.post("/api/chat/history/save")
async def save_chat_history(req: ChatHistorySaveRequest):
    """方案A:持久化前端对话消息数组（user/ai/think/task），与 origin/端口无关，重启后前端可回读

    PERF-FIX-001:原实现为 async 函数内同步 json.dump(indent=2)，会阻塞 FastAPI 单线程事件循环，
    叠加前端每 300ms 一次全量 POST 导致全局卡顿。现改为:
      1) asyncio.to_thread 丢到线程池执行，事件循环不再被阻塞；
      2) 复用 _atomic_write_json（临时文件 + fsync + os.replace）保证不写坏原文件；
      3) indent=None 紧凑格式，体积显著减小。
    路由 / 请求模型 / 返回体 / 文件路径均保持不变，读接口零影响。
    """
    import asyncio
    try:
        # PERF-FIX-002 P1-2:只登记不直接写盘，由 500ms 合并任务统一落盘；
        # 路由立即返回，事件循环与线程池均不再被高频写盘占用。
        # 请求模型 / 返回体结构 / 文件路径均保持不变，读接口零影响。
        await _schedule_history_flush(req.project, req.messages)
        # 【T-1391·B】用户消息跨窗广播（缺口②治本）:
        #   用户消息此前"只落盘、不广播"，另一窗口（主窗↔悬浮窗）收不到 → 只有发送窗口能看到。
        #   AI 消息本就经 push_sse_message 走订阅池双窗同达，此处把 user 消息补齐到同一机制。
        # 硬约束:
        #   ① 不改 SSE_CONNECTIONS、不入回放白名单（页面没开时丢包可接受，重开由 history/load 补齐）；
        #   ② 同一 client_msg_id 只广播一次（前端兜底落盘会重复调本接口，否则广播量放大）；
        #   ③ 广播体只带渲染必需字段，接收端命中同 id 直接跳过（防发送方自己的气泡被重复插入）。
        _mid = str(req.last_user_msg_id or "").strip()
        if _mid:
            _proj_key = str(req.project or "default")
            _seen_ids = _api._LAST_BROADCAST_USER_MSG.get(_proj_key)
            if _seen_ids is None:
                # 【T-1431】按 project 惰性建 deque，超 _BROADCAST_USER_MSG_KEEP 自动淘汰最旧
                _seen_ids = deque(maxlen=_api._BROADCAST_USER_MSG_KEEP)
                _api._LAST_BROADCAST_USER_MSG[_proj_key] = _seen_ids
            if _mid not in _seen_ids:
                _hit_msg = None
                for _m in (req.messages or []):
                    if isinstance(_m, dict) and str(_m.get("client_msg_id") or "") == _mid:
                        _hit_msg = _m
                        break
                if _hit_msg is not None:
                    # 【T-1431】记入小集合（deque 满自动淘汰最旧），后续乱序重发同 id 命中即跳过
                    _seen_ids.append(_mid)
                    _sid = str(req.session_id or "default")
                    _api.push_sse_message(_sid, {
                        "type": "user_message_saved",
                        "project_name": _proj_key,
                        "session_id": _sid,
                        "msg_id": _mid,
                        "content": _hit_msg.get("content"),
                        "attachments": _hit_msg.get("attachments") or [],
                    })
        return {"code": 200, "msg": "ok"}
    except (OSError, IOError) as e:
        return JSONResponse(status_code=500, content={"code": 500, "msg": f"保存失败:{e}"})
    except Exception as e:  # 兜底:写盘异常不得向上抛，避免影响调用方与主流程
        print(f"[history/save] 写入异常: {e}")
        return JSONResponse(status_code=500, content={"code": 500, "msg": f"保存失败:{e}"})

@router.get("/api/chat/history/load")
async def load_chat_history(project: str = "default"):
    """方案A:读取指定项目的会话消息数组，供前端启动时回读（localStorage 为空时的兜底）"""
    try:
        path = _safe_chat_history_file(project)
        if not os.path.exists(path):
            return {"code": 200, "data": []}
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {"code": 200, "data": data if isinstance(data, list) else []}
    except (json.JSONDecodeError, OSError, IOError):
        return {"code": 200, "data": []}

# 终止对话请求模型
class ChatStopRequest(BaseModel):
    session_id: str

@router.post("/api/chat/stop")
async def stop_chat(req: ChatStopRequest):
    """强制终止指定会话的AI输出"""
    # 【T-271】停止信号按复合键落（与回合内检查同键）
    _api.CHAT_STOP_SIGNALS.add(_api.session_key(req.session_id))
    return {"code": 200, "msg": "已发送停止信号，AI输出将立即终止"}

# 通用聊天附件上传接口（统一支持所有文件格式，图片/文档/音频等共用）
@router.post("/api/chat/upload_file")
async def upload_chat_file(file: UploadFile = File(...)):
    """
    通用聊天附件上传接口，所有文件/图片共用
    支持格式：所有常用格式，最大20MB
    """
    # 允许的所有格式（可按需扩展，全场景覆盖）
    ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "pdf", "docx", "xlsx", "txt", "md", "mp3", "mp4", "wav", "py", "js", "html", "css", "sql", "yml", "yaml", "go", "java", "cpp", "c", "sh", "json", "zip", "rar", "7z"}
    MAX_FILE_SIZE = 20 * 1024 * 1024 # 20MB
    
    # 自动识别文件类型
    def get_file_type(ext: str) -> str:
        if ext in {"jpg", "jpeg", "png", "gif", "webp"}:
            return "image"
        elif ext in {"pdf", "docx", "xlsx", "txt", "md"}:
            return "document"
        elif ext in {"mp3", "wav", "flac"}:
            return "audio"
        elif ext in {"mp4", "mov", "avi"}:
            return "video"
        else:
            return "other"
    
    # 校验文件格式
    ext = file.filename.split(".")[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件格式，仅允许：{','.join(ALLOWED_EXTENSIONS)}")
    
    # 读取文件内容校验大小
    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过限制，最大支持20MB")
    
    # 生成UUID唯一文件名，避免冲突覆盖
    file_name = f"{uuid.uuid4().hex}.{ext}"
    file_path = os.path.join(_api.UPLOAD_ROOT, file_name)
    
    # 保存文件到本地
    with open(file_path, "wb") as f:
        f.write(file_content)
    
    # 上传后清理超量旧文件（保留最新 100 个）
    _api._cleanup_upload_dir()
    
    # 返回可直接访问的静态URL+文件类型，前后端统一处理
    access_url = f"/upload/{file_name}"
    file_type = get_file_type(ext)
    return JSONResponse(content={
        "code": 200,
        "msg": "上传成功",
        "data": {
            "url": access_url,
            "file_type": file_type,
            "original_name": file.filename,
            "ext": ext,
            "size": len(file_content),
            "local_path": file_path
        }
    })

@router.post("/api/v1/common/upload")
async def common_upload(
    file: Optional[UploadFile] = File(None),
    local_path: Optional[str] = Form(None),
    file_type: Optional[str] = Form("other"),
    override: Optional[bool] = Form(False)
):
    """
    通用文件上传接口，支持两种场景:
    1. 前端传文件流:传file参数
    2. 后端插件传本地路径:传local_path参数
    返回:本地路径、公网URL、文件ID、上传时间
    """
    # 参数校验:二选一必填
    if not file and not local_path:
        raise HTTPException(status_code=400, detail="参数错误:file和local_path不能同时为空")
    if file and local_path:
        raise HTTPException(status_code=400, detail="参数错误:file和local_path只能传一个")
    
    real_local_path = ""
    file_ext = ""
    file_size = 0
    original_name = ""
    
    # 场景1:前端传文件流
    if file:
        original_name = file.filename
        file_ext = original_name.split(".")[-1].lower()
        file_content = await file.read()
        file_size = len(file_content)
        # 保存到本地临时目录
        temp_file_name = f"{uuid.uuid4().hex}.{file_ext}"
        real_local_path = os.path.join(_api.UPLOAD_ROOT, temp_file_name)
        with open(real_local_path, "wb") as f:
            f.write(file_content)
        _api._cleanup_upload_dir()
    # 场景2:后端插件传本地路径
    else:
        # 转换为真实物理路径
        real_local_path = _api.get_real_physical_path(local_path)
        if not os.path.exists(real_local_path) or not os.path.isfile(real_local_path):
            raise HTTPException(status_code=404, detail=f"文件不存在:拼接后的路径为{real_local_path}")
        original_name = os.path.basename(real_local_path)
        file_ext = original_name.split(".")[-1].lower()
        file_size = os.path.getsize(real_local_path)
    
    # 加载现有映射表
    upload_map = _api.load_upload_map()
    # 检查是否已上传过，且不覆盖的话直接返回已有URL
    if real_local_path in upload_map and not override:
        return JSONResponse(content={
            "code": 200,
            "msg": "文件已存在，返回历史上传结果",
            "data": upload_map[real_local_path]
        })
    
    # 统一上传到TOS对象存储，未配置或失败直接报错，由调用方决定是否降级到本地转码
    public_url = _api.upload_file_to_tos(real_local_path, file_type)
    if not public_url:
        raise HTTPException(status_code=500, detail="TOS对象存储未配置或上传失败，请在系统设置中配置TOS存储桶信息")
    
    # 生成返回结果
    result = {
        "local_path": real_local_path,
        "public_url": public_url,
        "file_id": uuid.uuid4().hex,
        "upload_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "original_name": original_name,
        "file_type": file_type,
        "size": file_size
    }
    # 保存到映射表
    upload_map[real_local_path] = result
    _api.save_upload_map(upload_map)
    
    # 记录操作日志
    _api.add_operation_log("文件上传", f"✅ 上传文件成功:{original_name}，公网URL:{public_url}")
    
    return JSONResponse(content={
        "code": 200,
        "msg": "上传成功",
        "data": result
    })

@router.post("/api/ctx/compact")
async def manual_compact(project: str = "", session: str = "default", slot: int = 1):
    """手动触发压缩:按当前轮数的一半压缩（测试用）。"""
    try:
        import context_compactor as _cc
        import msg_ledger as _ml
        proj = project or (_api.CURRENT_PROJECT or {}).get("project_name") or ""
        if not proj:
            return {"code": 400, "msg": "未指定项目", "data": None}
        msgs = _ml.load(proj, session)
        rounds_now = _cc.count_rounds(msgs)
        if rounds_now < 2:
            return {"code": 400, "msg": f"轮数不足（{rounds_now}），无法压缩", "data": None}
        comp, keep = _cc.plan_half(rounds_now)
        chunk, rest = _cc.split_first_rounds(msgs, comp)
        old = _cc.load_digest(proj, session)
        dig = _cc.summarize(int(slot), old, _cc.messages_to_text(chunk), 10000)
        _cc.save_digest(proj, session, dig, comp)
        _ml.save(proj, session, rest, max_chars=10 ** 9)
        _pruned = _api._prune_memory_file(proj, keep)
        print(f"[Compactor] 手动压缩：{rounds_now} 轮 → 压 {comp} 留 {keep}，摘要 {len(dig)} 字，记忆文件 {_pruned} 条")
        return {"code": 200, "msg": "已压缩",
                "data": {"rounds": rounds_now, "compressed": comp, "kept": keep, "summary_len": len(dig)}}
    except Exception as e:
        return {"code": 500, "msg": f"压缩失败:{e}", "data": None}

@router.post("/api/ctx/compact_sub")
async def manual_compact_sub(project: str = "", slot: int = 2):
    """手动触发次级历史压缩（测试用）:按当前条数的一半压缩。"""
    try:
        import context_compactor as _cc
        import orchestrator as _om
        proj = project or (_api.CURRENT_PROJECT or {}).get("project_name") or ""
        if not proj:
            return {"code": 400, "msg": "未指定项目", "data": None}
        if int(slot) <= 0:
            return {"code": 400, "msg": "slot 无效", "data": None}
        msgs = _om._load_secondary_history(int(slot), proj)
        n = len(msgs)
        if n < 2:
            return {"code": 400, "msg": f"次级历史不足（{n} 条）", "data": None}
        comp, keep = _cc.plan_half(n)
        if comp <= 0:
            return {"code": 400, "msg": "无可压缩条目", "data": None}
        old = _om._load_secondary_digest(int(slot), proj)
        chunk_text = "\n".join(str(m.get("content") or "") for m in msgs[:comp])
        dig = _cc.summarize(int(slot), old, chunk_text, 5000)
        rest = msgs[comp:]
        _om._save_secondary_state(int(slot), proj, rest, dig)
        print(f"[Compactor] 手动次级压缩：槽位{slot} {n} 条 → 压 {comp} 留 {keep}，摘要 {len(dig)} 字")
        return {"code": 200, "msg": "已压缩",
                "data": {"slot": int(slot), "items": n, "compressed": comp,
                         "kept": keep, "summary_len": len(dig)}}
    except Exception as e:
        return {"code": 500, "msg": f"压缩失败:{e}", "data": None}

# 修复OpenAI兼容接口逻辑（去掉不存在的chat_handler依赖）
@router.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    """兼容OpenAI标准对话接口，支持流式输出"""
    try:
        # 直接调用主服务的LLM实例处理请求
        messages = [m.dict() for m in request.messages]
        output = _api.llm.create_chat_completion(
            messages=messages,
            temperature=request.temperature,
            top_p=request.top_p,
            stream=request.stream
        )
        return output
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
