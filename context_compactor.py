# -*- coding: utf-8 -*-
"""上下文压缩（2026-12-08）

口径（用户拍板）:
- 主控: 30 轮上限，达到后把最早 15 轮（一半）压成摘要，摘要 ≤10000 字；
- 次级: 16 轮上限，达到后把最早 8 轮（一半）压成摘要，摘要 ≤5000 字；
- 只留：目标/阶段、关键决策、用户偏好、待确认问题；
- 每次压缩都重写摘要（不在旧摘要后追加），体积恒定；
- 摘要进入上下文（作为首条 system 消息）；不自动写入长期记忆。
"""
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_DIGEST_DIR = os.path.join(_BASE, "sessions", "digest")

MAIN_MAX_ROUNDS = 30
MAIN_KEEP = 15
MAIN_MAX_CHARS = 10000
SUB_MAX_ROUNDS = 16
SUB_KEEP = 8
SUB_MAX_CHARS = 5000

_PROMPT = """你是上下文压缩器。把「旧摘要」和「新增对话」合并重写成一份新的会话摘要。

固定五段，顺序不变：
1) 目标：当前任务要达成什么
2) 已完成：做过什么 + 产出路径（路径/文件名/函数名/命令必须原样保留）
3) 关键决策：定了什么、为什么（含被否方案一句话）
4) 未决/下一步：还差什么、卡在哪、需要用户拍板什么
5) 用户约束与偏好：用户明确说过的要求、禁忌

必须丢弃：工具输出原文、过程流水、重复分析、寒暄。
能合并的合并，已过时的删除；不要罗列时间线。
总长度不超过 {max_chars} 字，直接输出摘要正文，不要解释。"""


def count_rounds(messages: List[Dict[str, Any]]) -> int:
    """按 user 消息数计轮。"""
    return sum(1 for m in (messages or []) if isinstance(m, dict) and m.get("role") == "user")


def split_first_rounds(messages: List[Dict[str, Any]], rounds: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """把前 rounds 轮（含其后的 assistant/工具消息）与剩余部分切开。"""
    if rounds <= 0:
        return [], list(messages or [])
    seen = 0
    idx = 0
    for i, m in enumerate(messages or []):
        if isinstance(m, dict) and m.get("role") == "user":
            seen += 1
            if seen == rounds + 1:
                idx = i
                break
    else:
        return list(messages or []), []
    return list(messages[:idx]), list(messages[idx:])


def plan_half(rounds: int) -> Tuple[int, int]:
    """按"一半"规则算压缩/保留轮数。

    - 偶数: 压缩 = 轮数/2，保留 = 轮数/2（30 → 压15 留15）
    - 奇数: 压缩 = (轮数-1)/2，保留 = 轮数-压缩（31 → 压15 留16）
    """
    n = max(0, int(rounds))
    comp = n // 2
    return comp, n - comp


def messages_to_text(messages: List[Dict[str, Any]], limit_chars: int = 24000) -> str:
    parts = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        c = m.get("content")
        text = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        text = text.replace("\n", " ")[:1200]
        parts.append(f"[{role}] {text}")
    out = "\n".join(parts)
    return out[-limit_chars:]


def fallback_digest(old: str, chunk_text: str, max_chars: int) -> str:
    """模型不可用时的兜底：抽决策/偏好关键词行 + 旧摘要。"""
    keys = ("决策", "决定", "不要", "必须", "偏好", "记住", "用户要求", "定下", "改用")
    lines = []
    for ln in (chunk_text or "").split("\n"):
        if any(k in ln for k in keys):
            lines.append(ln.strip()[:200])
        if len(lines) >= 40:
            break
    body = "；".join(lines)
    out = (str(old or "").strip() + "\n" + body).strip()
    return out[-max_chars:] if len(out) > max_chars else out


def _looks_truncated(text: str) -> bool:
    t = str(text or "").strip()
    if len(t) < 80:
        return True
    return not t.endswith(("。", "！", "？", "；", "…"))


def summarize(slot: int, old_digest: str, chunk_text: str, max_chars: int,
              max_tokens: int = 8192) -> str:
    """调用指定槽位模型重写摘要；截断则重试一次；失败回退规则摘要。"""
    from llm_client import chat_with
    base_user = f"【旧摘要】\n{old_digest or '（无）'}\n\n【新增对话】\n{chunk_text}"
    for attempt in (1, 2):
        try:
            sys_prompt = _PROMPT.format(max_chars=max_chars)
            if attempt == 2:
                sys_prompt += "\n上次输出被截断。这次务必写成完整句子，结尾必须是句号。"
            messages = [{"role": "system", "content": sys_prompt},
                        {"role": "user", "content": base_user}]
            resp = chat_with(slot, messages, temperature=0.2,
                             max_tokens=int(max_tokens or 8192), stream=False)
            content = ""
            try:
                content = (resp.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            except Exception:
                content = ""
            content = str(content).strip()
            if content and not _looks_truncated(content):
                return content[:max_chars]
            print(f"[Compactor] 摘要疑似截断（第{attempt}次，{len(content)} 字），重试")
        except Exception as e:
            print(f"[Compactor] 模型压缩失败（第{attempt}次）: {e}")
    return fallback_digest(old_digest, chunk_text, max_chars)


# ---------------- 主控摘要文件 ----------------

def _safe(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fa5_.-]+", "_", str(name or ""))[:80] or "default"


def digest_path(project: str, session: str) -> str:
    return os.path.join(_DIGEST_DIR, f"{_safe(project)}__{_safe(session)}.json")


def load_digest(project: str, session: str) -> str:
    try:
        p = digest_path(project, session)
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            return str(d.get("summary") or "")
    except Exception:
        pass
    return ""


def save_digest(project: str, session: str, summary: str, rounds: int = 0) -> None:
    try:
        os.makedirs(_DIGEST_DIR, exist_ok=True)
        p = digest_path(project, session)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"summary": str(summary or ""), "compacted_rounds": int(rounds or 0)},
                      f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except Exception as e:
        print(f"[Compactor] 摘要保存失败: {e}")


def digest_message(summary: str) -> Dict[str, str]:
    return {"role": "system",
            "content": "【会话摘要·本会话权威背景】\n" + str(summary or "")}
