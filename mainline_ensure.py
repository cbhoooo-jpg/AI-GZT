# -*- coding: utf-8 -*-
"""项目主线的系统级兜底：缺失时按标准模板创建，永不覆盖已有主线。"""
import os
import shutil
import sys
from typing import Optional

_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))

_FALLBACK = """# 项目主线

> 写者：玲珑；读者：全员只读。

## 一、目标

## 二、阶段

## 三、任务

| 任务号 | 状态 | 摘要 | 归档路径 |
| --- | --- | --- | --- |

## 四、关键决策

## 五、文件索引
"""


def _template() -> str:
    try:
        p = os.path.join(_BASE, "项目文档", "提示词设计", "项目主线模板.md")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return f.read()
    except Exception:
        pass
    return _FALLBACK


def canonical(root: str) -> str:
    return os.path.join(root, "项目文档", "项目主线.md")


def ensure_mainline(root: Optional[str] = None) -> bool:
    """主线不存在则创建标准骨架；返回是否新创建（旧根目录主线会被迁移）。"""
    if not root:
        try:
            import base_tools as _bt
            root = _bt._work_root()
        except Exception:
            root = os.getcwd()
    canonical_path = canonical(root)
    if os.path.exists(canonical_path):
        return False
    os.makedirs(os.path.dirname(canonical_path), exist_ok=True)
    legacy = os.path.join(root, "项目主线.md")
    if os.path.exists(legacy):
        try:
            shutil.move(legacy, canonical_path)
            return False
        except Exception:
            try:
                shutil.copy2(legacy, canonical_path)
                return False
            except Exception:
                pass
    with open(canonical_path, "w", encoding="utf-8") as f:
        f.write(_template())
    print(f"[Mainline] 已创建项目主线骨架: {canonical_path}")
    return True


def reminder(created: bool) -> str:
    if not created:
        return ""
    return ("系统检测到项目主线不存在，已创建标准骨架（项目文档/项目主线.md）。"
            "请用 mainline_edit 补全其中的目标、阶段、任务、关键决策、文件索引等信息。")
