# -*- coding: utf-8 -*-
"""回合级项目上下文快照（T-207）。

背景: api_server.CURRENT_PROJECT 是全局单例 dict，/api/project/switch 会整体替换它。
一个 chat 回合是长过程（多轮模型调用 + 工具执行），期间用户切项目，
回合内后续读到的 CURRENT_PROJECT 就变成新项目 → 文件路径解析、项目清单、手册更新、
RAG 检索、账本键全部串台。

做法: 回合开始时 capture 一份 ProjectSnapshot（project_name / project_root /
manual_path / file_list 副本），回合内只读快照；全局 CURRENT_PROJECT 仍由
switch_project 写回，仅作 UI 默认值与回合外的读取（如 /api/project/current）。
"""

import os

_SNAP_KEYS = ("project_name", "project_root", "manual_path", "file_list")


class ProjectSnapshot:
    """项目上下文快照（dict 兼容只读访问，file_list 为回合内可写的副本）。"""

    __slots__ = ("project_name", "project_root", "manual_path", "file_list")

    def __init__(self, project_name="", project_root="", manual_path="", file_list=None):
        self.project_name = str(project_name or "")
        self.project_root = str(project_root or "")
        self.manual_path = str(manual_path or "")
        self.file_list = list(file_list or [])

    # ---- dict 兼容只读接口（沿用旧代码 CURRENT_PROJECT[...] / .get(...) 的写法）----
    def __getitem__(self, key):
        if key not in _SNAP_KEYS:
            raise KeyError(key)
        return getattr(self, key)

    def get(self, key, default=None):
        if key not in _SNAP_KEYS:
            return default
        return getattr(self, key)

    def __contains__(self, key):
        return key in _SNAP_KEYS

    def keys(self):
        return list(_SNAP_KEYS)

    def to_dict(self):
        return {
            "project_name": self.project_name,
            "project_root": self.project_root,
            "manual_path": self.manual_path,
            "file_list": list(self.file_list),
        }

    def __repr__(self):
        return f"<ProjectSnapshot name={self.project_name!r} root={self.project_root!r}>"


def capture(project=None) -> ProjectSnapshot:
    """从全局 CURRENT_PROJECT（或任意 dict）拍一份回合级快照。"""
    p = project if isinstance(project, dict) else {}
    return ProjectSnapshot(
        project_name=p.get("project_name", ""),
        project_root=p.get("project_root", ""),
        manual_path=p.get("manual_path", ""),
        file_list=p.get("file_list") or [],
    )


def same_project(project, snapshot) -> bool:
    """全局 CURRENT_PROJECT 是否仍指向快照里的同一个项目（回合内用户没切走）。"""
    if not isinstance(project, dict) or snapshot is None:
        return False
    return str(project.get("project_root") or "") == str(snapshot.project_root or "")


def snapshot_by_name(project_name: str, repo_path: str = ""):
    """【T-275】按项目名构造回合级快照（不读/不改全局 CURRENT_PROJECT）。

    - 项目目录 = <repo>/<项目名>（仓库内真实目录；找不到则浅层遍历同名目录）；
    - 手册 = 项目目录下 *项目手册.md（优先 <项目名>项目手册.md），并解析文件清单；
    - 找不到 → 返回 None（调用方回退当前项目快照，不报错）。
    """
    name = str(project_name or "").strip()
    repo = str(repo_path or "").strip()
    if not name or not repo or not os.path.isdir(repo):
        return None
    root = ""
    direct = os.path.join(repo, name)
    try:
        if os.path.isdir(direct) and any(str(f).endswith("项目手册.md") for f in os.listdir(direct)):
            root = direct
    except Exception:
        root = ""
    if not root:
        try:
            for cur, dirs, files in os.walk(repo):
                dirs[:] = [d for d in dirs if d not in (
                    ".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__")]
                if os.path.basename(cur) == name and any(str(f).endswith("项目手册.md") for f in files):
                    root = cur
                    break
        except Exception:
            root = ""
    if not root:
        return None
    root = os.path.normpath(root)
    manual = ""
    try:
        cands = sorted(f for f in os.listdir(root) if str(f).endswith("项目手册.md"))
        if cands:
            pref = f"{name}项目手册.md"
            pick = pref if pref in cands else cands[0]
            manual = os.path.join(root, pick).replace("\\", "/")
    except Exception:
        manual = ""
    file_list = []
    if manual:
        try:
            import project_manual_manager as _pmm
            file_list = _pmm.parse_file_overview_table(manual) or []
        except Exception:
            file_list = []
    return ProjectSnapshot(project_name=name, project_root=root,
                           manual_path=manual, file_list=file_list)
