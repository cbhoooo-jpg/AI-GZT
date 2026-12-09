# -*- coding: utf-8 -*-
"""提示词同步（2026-12-09）

目标:升级安装后，把 9 个模型的「人设 / 固定提示词」更新到安装包内的新版，
API Key、模型名、地址等用户配置一律不动。

规则:
- 安装包内模板 `_internal/models_config.example.json` 作为提示词来源；
- 启动时比较提示词指纹，不同则弹窗询问「是否覆盖提示词」；
- 选择「否」记录 skipped 版本，同一版本不再询问；
- 覆盖前备份，原子写入；只改提示词字段，其余字段原样保留。
"""
import hashlib
import json
import os
import shutil
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
    _TPL = os.path.join(_BASE, "_internal", "models_config.example.json")
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
    _TPL = os.path.join(_BASE, "models_config.example.json")

CONFIG = os.path.join(_BASE, "models_config.json")
FRESH_FLAG = os.path.join(_BASE, "install_fresh.flag")
_PROMPT_FIELDS = ("persona_name", "persona_prompt", "fixed_prompt_1",
                  "fixed_prompt_2", "fixed_prompt_3")


def _load(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _slots(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    arr = cfg.get("models")
    return [m for m in arr if isinstance(m, dict)] if isinstance(arr, list) else []


def _prompt_blob(slot: Dict[str, Any]) -> str:
    return "\x1f".join(str(slot.get(k) or "") for k in _PROMPT_FIELDS)


def fingerprint(cfg: Dict[str, Any]) -> str:
    """所有槽位提示词字段的指纹（槽位号 + 内容）。"""
    h = hashlib.sha1()
    for m in sorted(_slots(cfg), key=lambda x: int(x.get("slot") or 0)):
        h.update(str(m.get("slot") or "").encode())
        h.update(_prompt_blob(m).encode("utf-8", "ignore"))
    return h.hexdigest()[:16]


def check() -> Tuple[bool, str, int]:
    """返回 (是否有更新, 新版本号, 变化槽位数)。"""
    user = _load(CONFIG)
    tpl = _load(_TPL)
    if not user or not tpl:
        return False, "", 0
    new_fp = fingerprint(tpl)
    if str(user.get("prompts_version") or "") == new_fp:
        return False, new_fp, 0
    if str(user.get("prompts_skipped_version") or "") == new_fp:
        return False, new_fp, 0
    changed = 0
    by_slot = {int(m.get("slot") or 0): m for m in _slots(user)}
    for tm in _slots(tpl):
        # 模板空槽位不参与更新（预设只有 6 个角色，不能拿空槽覆盖用户已配置的槽位）
        if not _prompt_blob(tm).strip():
            continue
        s = int(tm.get("slot") or 0)
        um = by_slot.get(s)
        if not um or _prompt_blob(um) != _prompt_blob(tm):
            changed += 1
    return True, new_fp, changed


def apply() -> bool:
    """把模板中的提示词字段覆盖到用户配置；API Key 等字段保持不变。"""
    user = _load(CONFIG)
    tpl = _load(_TPL)
    if not user or not tpl:
        return False
    try:
        bak = CONFIG + ".bak_prompts_" + time.strftime("%Y%m%d_%H%M%S")
        shutil.copy2(CONFIG, bak)
    except Exception:
        bak = ""
    by_slot = {int(m.get("slot") or 0): m for m in _slots(user)}
    for tm in _slots(tpl):
        # 空模板槽位不覆盖用户配置
        if not _prompt_blob(tm).strip():
            continue
        s = int(tm.get("slot") or 0)
        um = by_slot.get(s)
        if not um:
            continue
        for k in _PROMPT_FIELDS:
            if k in tm:
                um[k] = tm[k]
    user["prompts_version"] = fingerprint(tpl)
    user.pop("prompts_skipped_version", None)
    try:
        tmp = CONFIG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(user, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG)
        return True
    except Exception as e:
        print(f"[PromptSync] 写入失败（配置未变）: {e}")
        return False


def skip(version: str) -> bool:
    """记录跳过的版本，同一版本不再询问。"""
    user = _load(CONFIG)
    if not user:
        return False
    user["prompts_skipped_version"] = str(version or "")
    try:
        tmp = CONFIG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(user, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG)
        return True
    except Exception:
        return False


def _ask_yes_no(text: str, title: str) -> bool:
    """无 Qt 依赖的 Windows 询问框；非 Windows 默认不覆盖。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            MB_YESNO = 0x4
            MB_ICONQUESTION = 0x20
            MB_TOPMOST = 0x40000
            r = ctypes.windll.user32.MessageBoxW(
                0, str(text), str(title), MB_YESNO | MB_ICONQUESTION | MB_TOPMOST)
            return r == 6
    except Exception:
        pass
    return False


def ask_and_apply(force: bool = False) -> str:
    """检查并询问是否覆盖提示词。

    force=True：安装程序调用，不依赖首次启动标记；
    force=False：保留给手动调用（需要 install_fresh.flag）。
    """
    try:
        if not force and not os.path.exists(FRESH_FLAG):
            return "not_fresh_install"
        has, ver, changed = check()
        if not has:
            try:
                os.remove(FRESH_FLAG)
            except Exception:
                pass
            return "no_update"
        if not has:
            return "no_update"
        text = ("系统检测到新版提示词（人设 / 固定提示词）。\n\n"
                f"将更新 {changed} 个模型槽位的提示词；\n"
                "你的 API Key、模型名、接口地址等配置不会被改动。\n\n"
                "是否覆盖更新？\n（选择“否”将跳过本次，下次版本更新再提示）")
        try:
            os.remove(FRESH_FLAG)
        except Exception:
            pass
        if _ask_yes_no(text, "提示词更新"):
            ok = apply()
            print(f"[PromptSync] 提示词已更新到 {ver}" if ok else "[PromptSync] 提示词更新失败")
            return "applied" if ok else "failed"
        skip(ver)
        print(f"[PromptSync] 用户跳过提示词更新 {ver}")
        return "skipped"
    except Exception as e:
        print(f"[PromptSync] 检查失败（不影响启动）: {e}")
        return "error"
