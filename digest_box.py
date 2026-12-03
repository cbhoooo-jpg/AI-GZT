# -*- coding: utf-8 -*-
"""沉淀箱（B2）：把快车道任务的三行沉淀写到「所属项目根」，供文档岗批量消费。

路径规则（2026-12-03 按多项目并行修正）：
- 项目内任务 → `<仓库>/<项目名>/沉淀箱.jsonl`（每个项目一个文件，互不混装）
- 全局/默认任务（project 为空、default、全局）→ `<仓库>/沉淀箱.jsonl`
- 为什么放项目根：AI 的 read_file 相对路径基准 = 当前项目根（get_real_physical_path），
  文档岗用裸文件名 `沉淀箱.jsonl` 就能读到，不需要跨目录猜路径。

两份存储的分工：
- 应用侧 `pending_digest.jsonl`（orchestrator.DIGEST_FILE）:真源与审计留存，永不清理；
- 仓库侧 `沉淀箱.jsonl`:工作副本，供 AI 直接读；文档岗批量入库后归档并删除（下次自动重建）。

兼容：仓库根可能残留旧版"混装"文件，用 migrate_legacy() 按 project 字段拆分到各项目。
任何异常都吞掉，绝不影响任务收尾。
"""

import json
import os
import re
import threading
from typing import Any, Dict

_LOCK = threading.Lock()
FILE_NAME = "沉淀箱.jsonl"
_GLOBAL_NAMES = ("default", "global", "全局", "（全局）")


def _norm_root(repo_root: str) -> str:
    root = str(repo_root or "").strip()
    return os.path.normpath(root) if root else ""


def safe_project(project: str) -> str:
    """项目名转安全目录名；全局/默认返回空串（表示用仓库根）。"""
    name = str(project or "").strip()
    if not name or name.lower() in _GLOBAL_NAMES:
        return ""
    name = re.sub(r'[\\/:*?"<>|]', "_", name).strip(" .")
    if not name or name in (".", ".."):
        return ""
    return name


def project_dir(repo_root: str, project: str) -> str:
    """项目目录（不存在或为全局时返回空串）。"""
    root = _norm_root(repo_root)
    name = safe_project(project)
    if not root or not name:
        return ""
    d = os.path.join(root, name)
    return d if os.path.isdir(d) else ""


def target_path(repo_root: str, project: str = "") -> str:
    """沉淀箱目标路径:项目根优先，其次仓库根。"""
    root = _norm_root(repo_root)
    if not root:
        return ""
    d = project_dir(root, project)
    return os.path.join(d or root, FILE_NAME)


def count(repo_root: str, project: str = "") -> int:
    """指定项目（或全局）待入库条数。"""
    try:
        p = target_path(repo_root, project)
        if not p or not os.path.exists(p):
            return 0
        with open(p, "r", encoding="utf-8") as f:
            return sum(1 for ln in f if ln.strip())
    except Exception:
        return 0


def append(repo_root: str, project: str, row: Dict[str, Any]) -> int:
    """追加一条到项目沉淀箱，返回该项目追加后的条数；失败返回 -1。"""
    try:
        p = target_path(repo_root, project)
        if not p:
            return -1
        line = json.dumps(row, ensure_ascii=False)
        with _LOCK:
            with open(p, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        return count(repo_root, project)
    except Exception as e:
        print(f"[DigestBox] 追加失败（不影响任务）: {e}")
        return -1


def migrate_legacy(repo_root: str) -> Dict[str, int]:
    """把仓库根旧版"混装"沉淀箱按 project 拆分到各项目根。

    返回 {项目名: 迁移条数}。无法归类（项目目录不存在）的行原样保留在根文件。
    文件不存在或为空时返回 {}。整个过程幂等:迁移后根文件只剩未归类行或被删除。
    """
    moved: Dict[str, int] = {}
    try:
        root = _norm_root(repo_root)
        if not root:
            return moved
        legacy = os.path.join(root, FILE_NAME)
        if not os.path.exists(legacy):
            return moved
        rows = []
        with open(legacy, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append((ln, json.loads(ln)))
                except Exception:
                    rows.append((ln, None))
        keep = []
        with _LOCK:
            for line, obj in rows:
                proj = str((obj or {}).get("project") or "") if isinstance(obj, dict) else ""
                d = project_dir(root, proj)
                if not d:
                    keep.append(line)
                    continue
                with open(os.path.join(d, FILE_NAME), "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                moved[proj] = moved.get(proj, 0) + 1
            tmp = legacy + ".tmp"
            if keep:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("\n".join(keep) + "\n")
                os.replace(tmp, legacy)
            else:
                os.remove(legacy)
        if moved:
            print(f"[DigestBox] 旧混装沉淀已按项目拆分: {moved}")
        return moved
    except Exception as e:
        print(f"[DigestBox] 迁移旧沉淀失败（可手工处理）: {e}")
        return moved
