# -*- coding: utf-8 -*-
"""消息账本（方案 B / 2026-12-06）

目的:让"下一轮请求"就是"上一轮请求 + 新消息"，而不是每轮从记忆重建。

原理:
- 每轮结束把**实际发送的消息列表**（含工具结果）原样存入账本；
- 下一轮直接读账本作为历史前缀，只追加新的用户消息；
- 这样相邻两轮请求的公共前缀 = 上一轮的全部消息，缓存命中可达 80%+。

与记忆系统的关系:
- 账本是"发送用缓存"，记忆仍是"长期归档"，两者不冲突；
- 账本超预算时从**最老**裁剪（会破坏一次前缀，但之后重新稳定）。
"""
import json
import os
import re
import sys
import threading
from typing import Any, Dict, List

if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LEDGER_DIR = os.path.join(_BASE_DIR, "sessions", "ledger")
_LOCK = threading.Lock()

_ALLOWED_ROLES = ("user", "assistant", "system", "tool")
_DIGEST_MARK = "【会话摘要"
_IMAGE_OMITTED = "[图片已省略：图片 base64 数据不写入消息账本，原始附件仍保存在附件目录]"


def _sanitize_content(content):
    """账本只保存可重放的文本/引用，不保存图片 base64。"""
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict) and str(part.get("type") or "") in (
                "image_url", "image", "input_image"
            ):
                out.append({"type": "text", "text": _IMAGE_OMITTED})
            else:
                out.append(part)
        return out
    if isinstance(content, dict) and str(content.get("type") or "") in (
        "image_url", "image", "input_image"
    ):
        return {"type": "text", "text": _IMAGE_OMITTED}
    return content


def _sanitize_message(message: Dict[str, Any]) -> Dict[str, Any]:
    """复制消息并去除图片 base64，避免账本被截图内容撑爆。"""
    mm = dict(message)
    if "content" in mm:
        mm["content"] = _sanitize_content(mm.get("content"))
    return mm


def _safe(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fa5_.-]+", "_", str(name or ""))[:80]
    return s or "default"


def ledger_path(project: str, session_id: str) -> str:
    return os.path.join(_LEDGER_DIR, f"{_safe(project)}__{_safe(session_id)}.json")


def load(project: str, session_id: str) -> List[Dict[str, Any]]:
    """读取账本消息（失败/不存在返回空列表）。"""
    try:
        p = ledger_path(project, session_id)
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        out = []
        for m in data:
            if not (isinstance(m, dict) and m.get("role") in _ALLOWED_ROLES and m.get("content") is not None):
                continue
            # 【2026-12-08】摘要不落账本:剔除历史里已混入的摘要消息（自愈）
            c = m.get("content")
            if isinstance(c, str) and c.startswith(_DIGEST_MARK):
                continue
            out.append(_sanitize_message(m))
        return out
    except Exception:
        return []


def save(project: str, session_id: str, messages: List[Dict[str, Any]],
         max_chars: int = 120000) -> int:
    """保存账本（超预算从最老裁剪）。返回保存后的消息条数。"""
    try:
        msgs = []
        for m in (messages or []):
            if not (isinstance(m, dict) and m.get("role") in _ALLOWED_ROLES and m.get("content") is not None):
                continue
            c = m.get("content")
            if isinstance(c, str) and c.startswith(_DIGEST_MARK):
                continue  # 摘要由 context_compactor 单独存，不进账本
            msgs.append(_sanitize_message(m))
        if not msgs:
            return 0

        def _len(m):
            c = m.get("content")
            return len(c) if isinstance(c, str) else len(json.dumps(c, ensure_ascii=False))

        # 超预算:从最老的开始丢，但保留第一条 system（身份/规则）
        while len(msgs) > 2 and sum(_len(m) for m in msgs) > max_chars:
            if msgs[0].get("role") == "system":
                if len(msgs) <= 2:
                    break
                msgs.pop(1)
            else:
                msgs.pop(0)
        with _LOCK:
            os.makedirs(_LEDGER_DIR, exist_ok=True)
            p = ledger_path(project, session_id)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(msgs, f, ensure_ascii=False)
            os.replace(tmp, p)
        return len(msgs)
    except Exception as e:
        try:
            print(f"[Ledger] 保存失败（不影响对话）: {e}")
        except Exception:
            pass
        return 0


def clear(project: str, session_id: str) -> bool:
    try:
        p = ledger_path(project, session_id)
        if os.path.exists(p):
            os.remove(p)
        return True
    except Exception:
        return False
