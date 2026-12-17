# -*- coding: utf-8 -*-
"""统一备份服务：内容寻址快照 + 操作日志 + 影子 Git（不碰用户 .git）。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

_BASE = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.Lock()

_EXCLUDE_DIRS = {".ai_backup", ".git", "node_modules", ".venv", "venv", "dist", "build",
                 "logs", "__pycache__", "backups", "temp", "tmp", ".pytest_cache",
                 "models", "checkpoints", ".next", "out"}
_EXCLUDE_EXT = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".webm", ".flv", ".m4v",
                ".mp3", ".wav", ".flac", ".aac", ".ogg",
                ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".psd",
                ".zip", ".7z", ".rar", ".tar", ".gz", ".bz2",
                ".exe", ".dll", ".so", ".dylib", ".pyd", ".bin",
                ".gguf", ".pt", ".pth", ".safetensors", ".onnx", ".ckpt",
                ".db", ".sqlite", ".sqlite3", ".pkl", ".pyc"}
_MAX_FILE_BYTES = 5 * 1024 * 1024


def repo_root() -> str:
    try:
        import base_tools as _bt
        return _bt._repo_root()
    except Exception:
        return os.path.dirname(_BASE)


def base_dir() -> str:
    d = os.path.join(repo_root(), ".ai_backup")
    os.makedirs(os.path.join(d, "objects"), exist_ok=True)
    os.makedirs(os.path.join(d, "git"), exist_ok=True)
    return d


def objects_dir() -> str:
    return os.path.join(base_dir(), "objects")


def manifest_path() -> str:
    return os.path.join(base_dir(), "manifest.jsonl")


def _project_of(abs_path: str) -> str:
    try:
        rel = os.path.relpath(abs_path, repo_root())
        if rel.startswith(".."):
            return "外部"
        parts = rel.replace("\\", "/").split("/")
        return parts[0] if len(parts) > 1 else "根目录"
    except Exception:
        return "未知"


def excluded(abs_path: str) -> bool:
    try:
        if not abs_path or not os.path.isfile(abs_path):
            return True
        rel = os.path.relpath(abs_path, repo_root()).replace("\\", "/")
        parts = rel.split("/")
        if any(p in _EXCLUDE_DIRS for p in parts):
            return True
        if any(p.startswith(".ai_backup") for p in parts):
            return True
        if os.path.splitext(abs_path)[1].lower() in _EXCLUDE_EXT:
            return True
        if os.path.getsize(abs_path) > _MAX_FILE_BYTES:
            return True
        # 二进制启发式
        with open(abs_path, "rb") as f:
            head = f.read(4096)
        if b"\x00" in head:
            return True
        return False
    except Exception:
        return True


def _read_manifest() -> List[Dict[str, Any]]:
    try:
        p = manifest_path()
        if not os.path.exists(p):
            return []
        out = []
        for ln in open(p, encoding="utf-8"):
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
        return out
    except Exception:
        return []


def _append_manifest(entry: Dict[str, Any]) -> None:
    with _LOCK:
        with open(manifest_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def snapshot(path: str, project: str = "", source: str = "", session: str = "",
             task_id: str = "") -> Optional[str]:
    """修改前保存旧内容；返回记录 id（被排除/失败返回 None）。"""
    try:
        ap = os.path.abspath(str(path or "").strip())
        if not ap or excluded(ap):
            return None
        data = open(ap, "rb").read()
        h = hashlib.sha256(data).hexdigest()
        obj = os.path.join(objects_dir(), h[:2], h)
        os.makedirs(os.path.dirname(obj), exist_ok=True)
        if not os.path.exists(obj):
            tmp = obj + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, obj)
        try:
            rel = os.path.relpath(ap, repo_root())
        except Exception:
            rel = ap
        # 同一文件、同一内容 5 秒内合并为同一条（base_tools 与 editor 可能各调一次）
        try:
            now_ts = time.time()
            for x in reversed(_read_manifest()[-20:]):
                if (x.get("abs_path") == ap and x.get("hash") == h
                        and now_ts - float(x.get("_ts", now_ts)) < 5):
                    return x.get("id")
        except Exception:
            pass
        entry = {
            "id": uuid.uuid4().hex[:12],
            "_ts": time.time(),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "path": rel,
            "abs_path": ap,
            "project": project or _project_of(ap),
            "source": source or "",
            "session": session or "",
            "task_id": task_id or "",
            "hash": h,
            "size": len(data),
        }
        _append_manifest(entry)
        return entry["id"]
    except Exception as e:
        print(f"[Backup] 快照失败: {e}")
        return None


def latest_entry(path: str):
    """返回该路径最近一条快照记录（dict）。"""
    try:
        ap = os.path.abspath(str(path or "").strip())
        for x in reversed(_read_manifest()):
            if os.path.abspath(str(x.get("abs_path") or "")) == ap:
                return x
    except Exception:
        pass
    return None


def read_object(h: str) -> str:
    try:
        return open(_obj_path(str(h)), encoding="utf-8", errors="ignore").read()
    except Exception:
        return ""


def rename_path(old_path: str, new_path: str) -> bool:
    """把最近一条快照的身份迁到新路径（重命名不改变内容）。"""
    try:
        oa = os.path.abspath(str(old_path or "").strip())
        na = os.path.abspath(str(new_path or "").strip())
        rows = _read_manifest()
        hit = None
        for x in reversed(rows):
            if os.path.abspath(str(x.get("abs_path") or "")) == oa:
                hit = x
                break
        if not hit:
            return False
        hit["abs_path"] = na
        hit["path"] = os.path.relpath(na, repo_root())
        try:
            hit["project"] = _project_of(na)
        except Exception:
            pass
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in rows:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        return True
    except Exception:
        return False


def latest_id(path: str) -> str:
    """返回该路径最近一条快照 ID（无则空串）。"""
    try:
        ap = os.path.abspath(str(path or "").strip())
        for x in reversed(_read_manifest()):
            if os.path.abspath(str(x.get("abs_path") or "")) == ap:
                return str(x.get("id") or "")
    except Exception:
        pass
    return ""


def _obj_path(h: str) -> str:
    return os.path.join(objects_dir(), h[:2], h)


def list_entries(project: str = "", keyword: str = "", days: int = 0, limit: int = 500) -> List[Dict[str, Any]]:
    out = []
    cutoff = datetime.now() - timedelta(days=days) if days and days > 0 else None
    for e in reversed(_read_manifest()):
        if project and project not in ("全部", "all") and e.get("project") != project:
            continue
        if cutoff:
            try:
                if datetime.strptime(str(e.get("time")), "%Y-%m-%d %H:%M:%S") < cutoff:
                    continue
            except Exception:
                pass
        if keyword and keyword.lower() not in str(e.get("path", "")).lower() and keyword.lower() not in str(e.get("source", "")).lower():
            continue
        out.append(e)
        if len(out) >= limit:
            break
    return out


def restore(entry_id: str, dry_run: bool = False) -> str:
    """按快照 ID 恢复文件到修改前版本。
    【FIX-RESTORE-DRYRUN-001】dry_run=True 时只列出「将被覆盖的文件」与将被替换的现有内容概要，
    不写入任何文件 —— 供回归/验收安全验证备份能力。
    """
    e = next((x for x in reversed(_read_manifest()) if x.get("id") == entry_id), None)
    if not e:
        return f"❌ 备份记录不存在: {entry_id}"
    ap = e.get("abs_path") or ""
    # 【FIX-RESTORE-DRYRUN-002】越界边界补上「当前项目根」:
    # repo_root() 取 config.json 的 repository_path，可能不在项目根之上
    # （当前 = D:/仓库文件夹，项目实际在 D:/AI仓库文件夹/AI智能助手），
    # 合法快照会被误判「路径越界」→ dry_run 也拿不到结果。边界仍限定在
    # 仓库根或项目根之内，不放宽校验。
    _bounds = [os.path.normpath(repo_root())]
    try:
        import base_tools as _bt_b
        _wr = os.path.normpath(str(_bt_b._work_root() or ""))
        if _wr:
            _bounds.append(_wr)
    except Exception:
        pass
    _apn = os.path.normpath(ap) if ap else ""
    if not ap or not any(_apn == b or _apn.startswith(b + os.sep) for b in _bounds):
        return "❌ 路径越界，拒绝恢复"
    obj = _obj_path(str(e.get("hash")))
    if not os.path.exists(obj):
        return "❌ 备份对象缺失"
    if dry_run:
        exist = os.path.isfile(ap)
        backup_size = os.path.getsize(obj) if os.path.exists(obj) else 0
        cur_size = os.path.getsize(ap) if exist else 0
        try:
            with open(obj, "r", encoding="utf-8", errors="ignore") as f:
                _head = f.readline().strip()[:80]
        except Exception:
            _head = ""
        return (f"🧪 试运行（未写入任何文件）\n"
                f"将被覆盖的文件: {e.get('path')}\n"
                f"绝对路径: {ap}\n"
                f"文件当前是否存在: {'是' if exist else '否（将新建）'}\n"
                f"当前大小: {cur_size} 字节 → 快照大小: {backup_size} 字节\n"
                f"快照首行: {_head}\n"
                f"快照时间: {e.get('time')}　来源: {e.get('source') or '修改'}\n"
                f"确认无误后请去掉 dry_run 再调用一次执行真实恢复。")
    try:
        if os.path.isfile(ap):
            snapshot(ap, source="恢复前自动快照")
        else:
            os.makedirs(os.path.dirname(ap), exist_ok=True)
        shutil.copy2(obj, ap)
        return f"✅ 已恢复: {e.get('path')}"
    except Exception as ex:
        return f"❌ 恢复失败: {ex}"


def delete_entry(entry_id: str) -> str:
    rows = _read_manifest()
    keep = [x for x in rows if x.get("id") != entry_id]
    if len(keep) == len(rows):
        return f"❌ 记录不存在: {entry_id}"
    try:
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in keep:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        return f"✅ 已删除备份记录: {entry_id}"
    except Exception as e:
        return f"❌ 删除失败: {e}"


def cleanup(days: int = 30) -> str:
    cutoff = datetime.now() - timedelta(days=int(days or 30))
    rows = _read_manifest()
    keep = []
    removed = 0
    for x in rows:
        try:
            t = datetime.strptime(str(x.get("time")), "%Y-%m-%d %H:%M:%S")
            if t < cutoff:
                removed += 1
                continue
        except Exception:
            pass
        keep.append(x)
    try:
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in keep:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        # GC 无引用对象（只清理明显孤立的）
        used = {x.get("hash") for x in keep}
        for sub in os.listdir(objects_dir()):
            sd = os.path.join(objects_dir(), sub)
            if not os.path.isdir(sd):
                continue
            for fn in os.listdir(sd):
                if fn not in used:
                    try:
                        os.remove(os.path.join(sd, fn))
                    except Exception:
                        pass
        return f"✅ 已清理 {removed} 条旧备份（{days} 天前）"
    except Exception as e:
        return f"❌ 清理失败: {e}"


def projects() -> List[str]:
    return sorted({str(x.get("project") or "未知") for x in _read_manifest()})


# ---------------- 影子 Git ----------------
def _git_dir(project_root: str) -> str:
    key = re.sub(r'[\\/:*?"<>|\s]+', "_", os.path.basename(os.path.normpath(project_root))) or "project"
    return os.path.join(base_dir(), "git", key + ".git")


def _run_git(args: List[str], git_dir: str, work_tree: str, timeout: int = 30):
    env = dict(os.environ)
    env["GIT_DIR"] = git_dir
    if not args or args[0] != "init":
        env["GIT_WORK_TREE"] = work_tree
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(["git"] + args, capture_output=True, text=True,
                          timeout=timeout, env=env, encoding="utf-8", errors="ignore")


def _excludes_file() -> str:
    p = os.path.join(base_dir(), "excludes.txt")
    if not os.path.exists(p):
        dirs = " ".join(sorted(_EXCLUDE_DIRS))
        exts = "\n".join("*" + e for e in sorted(_EXCLUDE_EXT))
        with open(p, "w", encoding="utf-8") as f:
            f.write(dirs + "\n" + exts + "\n")
    return p


def _ensure_repo(project_root: str) -> Optional[str]:
    try:
        gd = _git_dir(project_root)
        if not os.path.isdir(gd):
            os.makedirs(gd, exist_ok=True)
            r = _run_git(["init", "--bare"], gd, project_root)
            if r.returncode != 0:
                return None
        _run_git(["config", "core.excludesFile", _excludes_file()], gd, project_root)
        _run_git(["config", "user.name", "AI-GZT"], gd, project_root)
        _run_git(["config", "user.email", "ai-gzt@local"], gd, project_root)
        return gd
    except Exception:
        return None


def git_commit(project_root: str, message: str = "AI-GZT snapshot") -> str:
    try:
        if not project_root or not os.path.isdir(project_root):
            return "❌ 项目目录不存在"
        gd = _ensure_repo(project_root)
        if not gd:
            return "❌ 影子仓库初始化失败"
        _run_git(["add", "-A"], gd, project_root, timeout=60)
        r = _run_git(["commit", "-m", message, "--no-verify"], gd, project_root, timeout=60)
        if r.returncode == 0:
            return "✅ 已提交影子快照"
        if "nothing to commit" in (r.stdout + r.stderr).lower():
            return "（无变化，未提交）"
        return f"❌ Git 提交失败: {(r.stderr or r.stdout)[:200]}"
    except Exception as e:
        return f"❌ Git 提交异常: {e}"


_GIT_TIMERS = {}


def schedule_git_commit(project_root: str, message: str = "AI-GZT snapshot") -> None:
    """输出文件后延迟合并提交，避免每次编辑都同步跑 git。"""
    try:
        key = os.path.normpath(project_root)
        if key in _GIT_TIMERS and _GIT_TIMERS[key]:
            return

        def _run():
            time.sleep(5)
            try:
                git_commit(key, message)
            finally:
                _GIT_TIMERS.pop(key, None)

        t = threading.Thread(target=_run, daemon=True, name="backup-git")
        _GIT_TIMERS[key] = t
        t.start()
    except Exception:
        pass


def git_status(project_root: str) -> str:
    try:
        gd = _git_dir(project_root)
        if not os.path.isdir(gd):
            return "（尚未创建影子仓库）"
        r = _run_git(["log", "-1", "--pretty=format:%h %ci %s"], gd, project_root)
        return r.stdout.strip() or "（无提交）"
    except Exception as e:
        return f"❌ {e}"
