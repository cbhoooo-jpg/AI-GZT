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

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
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


# ---------------- 清理上限（模块常量，按用户裁定不进配置中心） ----------------
CLEANUP_RETENTION_DAYS = 30        # 默认按天数保留
CLEANUP_MAX_ENTRIES = 5000         # 条数上限（标签不计入删除）
CLEANUP_MAX_SIZE_MB = 200          # 总体积上限（MB）


def is_tagged(entry: Dict[str, Any]) -> bool:
    """「标签」保护条目：manifest 行带 tag 字段，或来源以 [TAG] 开头；cleanup 永不删除。"""
    try:
        if entry.get("tag"):
            return True
        return str(entry.get("source") or "").startswith("[TAG]")
    except Exception:
        return False


def mark_tag(entry_id: str, note: str = "") -> str:
    """把一条文件快照标记为「标签」（清理跳过，只删普通快照）。"""
    rows = _read_manifest()
    hit = False
    for x in rows:
        if x.get("id") == entry_id:
            x["tag"] = str(note or "标签")
            hit = True
            break
    if not hit:
        return f"❌ 记录不存在: {entry_id}"
    try:
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in rows:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        return f"✅ 已标记为标签: {entry_id}"
    except Exception as e:
        return f"❌ 标记失败: {e}"


def _gc_objects(keep: List[Dict[str, Any]]) -> None:
    """删除 manifest 不再引用的对象文件（影子 git 的 .git 目录在 git/ 下，不受影响）。"""
    try:
        used = {x.get("hash") for x in keep}
        od = objects_dir()
        if not os.path.isdir(od):
            return
        for sub in os.listdir(od):
            sd = os.path.join(od, sub)
            if not os.path.isdir(sd):
                continue
            for fn in os.listdir(sd):
                if fn not in used:
                    try:
                        os.remove(os.path.join(sd, fn))
                    except Exception as e:
                        print(f"[Backup] GC 对象删除失败: {e}")
    except Exception as e:
        print(f"[Backup] GC 异常: {e}")


def cleanup(days: int = CLEANUP_RETENTION_DAYS, max_entries: int = CLEANUP_MAX_ENTRIES,
            max_size_mb: int = CLEANUP_MAX_SIZE_MB) -> str:
    """按「天数 → 条数 → 体积」三道上限清理旧备份；标签条目（is_tagged）跳过、永不删除。

    - days: 早于该天数的普通快照删除
    - max_entries: 快照总条数超过该值时，从最旧的普通快照删起
    - max_size_mb: 快照总大小超过该值时，从最旧的普通快照删起
    """
    rows = _read_manifest()
    cutoff = datetime.now() - timedelta(days=int(days or CLEANUP_RETENTION_DAYS))
    removed_days = 0
    keep: List[Dict[str, Any]] = []
    for x in rows:
        try:
            t = datetime.strptime(str(x.get("time")), "%Y-%m-%d %H:%M:%S")
            if t < cutoff and not is_tagged(x):
                removed_days += 1
                continue
        except Exception as e:
            print(f"[Backup] 解析快照时间失败: {e}")
        keep.append(x)
    # 条数上限：从最旧删起，跳过标签
    removed_count = 0
    if max_entries and int(max_entries) > 0:
        idx = 0
        while len(keep) > int(max_entries) and idx < len(keep):
            if is_tagged(keep[idx]):
                idx += 1
                continue
            keep.pop(idx)
            removed_count += 1
    # 体积上限：从最旧删起，跳过标签
    removed_size = 0
    if max_size_mb and int(max_size_mb) > 0:
        cap = int(max_size_mb) * 1024 * 1024
        cur = sum(int(i.get("size") or 0) for i in keep)
        idx = 0
        while cur > cap and idx < len(keep):
            if is_tagged(keep[idx]):
                idx += 1
                continue
            cur -= int(keep[idx].get("size") or 0)
            keep.pop(idx)
            removed_size += 1
    try:
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in keep:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        _gc_objects(keep)
        total_removed = removed_days + removed_count + removed_size
        return (f"✅ 已清理 {total_removed} 条旧备份（超{days}天 {removed_days} 条 / "
                f"超{max_entries}条 {removed_count} 条 / 超{max_size_mb}MB {removed_size} 条）")
    except Exception as e:
        return f"❌ 清理失败: {e}"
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
                          timeout=timeout, env=env, encoding="utf-8", errors="ignore",
                          creationflags=CREATE_NO_WINDOW)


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


# ---------------- 项目汇总 / 标签版本（T-167） ----------------
TAG_PREFIX = "[AI-GZT][TAG] "
TAG_NAMESPACE = "ai-gzt-"


def project_root_of(project: str) -> str:
    """项目名 → 项目根目录（项目位于仓库根下一级；找不到返回空串）。"""
    try:
        name = str(project or "").strip()
        if not name:
            return ""
        p = os.path.join(repo_root(), name)
        return p if os.path.isdir(p) else ""
    except Exception as e:
        print(f"[Backup] 解析项目根失败: {e}")
        return ""


def project_overview() -> List[Dict[str, Any]]:
    """两层页第一层数据：每个项目的快照条数 / 体积 / 最近时间 / 标签数与最近影子提交。"""
    agg: Dict[str, Dict[str, Any]] = {}
    try:
        for x in _read_manifest():
            proj = str(x.get("project") or "未知")
            it = agg.setdefault(proj, {"project": proj, "count": 0, "size": 0,
                                       "last_time": "", "tags": 0, "git_last": "",
                                       "project_root": ""})
            it["count"] += 1
            try:
                it["size"] += int(x.get("size") or 0)
            except Exception as e:
                print(f"[Backup] 快照大小解析失败: {e}")
            t = str(x.get("time") or "")
            if t > str(it["last_time"]):
                it["last_time"] = t
        for proj, it in agg.items():
            root = project_root_of(proj)
            it["project_root"] = root
            if root:
                it["tags"] = len(list_tags(root))
                it["git_last"] = git_status(root)
        return sorted(agg.values(), key=lambda i: (-i["count"], i["project"]))
    except Exception as e:
        print(f"[Backup] 项目汇总失败: {e}")
        return []


def clean_project(project: str) -> str:
    """清理某项目的全部文件级快照（不碰其它项目；已打标签的条目保留）。"""
    try:
        name = str(project or "").strip()
        if not name:
            return "❌ 项目名为空"
        rows = _read_manifest()
        keep = []
        removed = 0
        kept_tag = 0
        for x in rows:
            if str(x.get("project") or "未知") != name:
                keep.append(x)
                continue
            if is_tagged(x):
                kept_tag += 1
                keep.append(x)
                continue
            removed += 1
        tmp = manifest_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for x in keep:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        os.replace(tmp, manifest_path())
        _gc_objects(keep)
        tip = f"（保留 {kept_tag} 条标签快照）" if kept_tag else ""
        return f"✅ 已清理项目「{name}」的 {removed} 条快照{tip}"
    except Exception as e:
        return f"❌ 清理项目失败: {e}"


def tag_project(project_root: str, note: str = "") -> Dict[str, Any]:
    """给整个项目打标签：影子 git 提交「[AI-GZT][TAG] 说明」并建附注 tag 指向该提交。"""
    try:
        if not project_root or not os.path.isdir(project_root):
            return {"ok": False, "msg": "❌ 项目目录不存在"}
        note_txt = str(note or "").strip() or "手动标签"
        gd = _ensure_repo(project_root)
        if not gd:
            return {"ok": False, "msg": "❌ 影子仓库初始化失败"}
        _run_git(["add", "-A"], gd, project_root, timeout=60)
        r = _run_git(["commit", "--allow-empty", "-m", TAG_PREFIX + note_txt, "--no-verify"],
                     gd, project_root, timeout=60)
        if r.returncode != 0:
            return {"ok": False, "msg": f"❌ 标签提交失败: {(r.stderr or r.stdout)[:200]}"}
        commit = _run_git(["rev-parse", "HEAD"], gd, project_root).stdout.strip()[:40]
        tag_name = TAG_NAMESPACE + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        rt = _run_git(["tag", "-a", tag_name, "-m", note_txt, commit], gd, project_root)
        if rt.returncode != 0:
            return {"ok": False, "commit": commit,
                    "msg": f"❌ 创建标签失败: {(rt.stderr or rt.stdout)[:200]}"}
        return {"ok": True, "commit": commit, "tag": tag_name,
                "msg": f"✅ 已打标签「{note_txt}」（{tag_name}，{commit[:7]}）"}
    except Exception as e:
        return {"ok": False, "msg": f"❌ 打标签异常: {e}"}


def list_tags(project_root: str) -> List[Dict[str, Any]]:
    """列出项目标签（影子 git 附注 tag），新的在前：name/commit/time/note。"""
    out: List[Dict[str, Any]] = []
    try:
        gd = _git_dir(project_root)
        if not os.path.isdir(gd):
            return out
        # 【T-167】分隔符用 "|||"（git for Windows 不解释 %x1f，会原样输出）
        sep = "|||"
        fmt = sep.join(["%(refname:short)", "%(*objectname)", "%(objectname)",
                        "%(creatordate:iso8601)", "%(subject)"])
        r = _run_git(["for-each-ref", "refs/tags", "--format=" + fmt], gd, project_root)
        for ln in (r.stdout or "").splitlines():
            parts = ln.split(sep)
            if len(parts) < 5:
                continue
            name, peeled, obj, when, subject = parts[0], parts[1], parts[2], parts[3], sep.join(parts[4:])
            out.append({"name": name, "commit": peeled or obj,
                        "time": when[:19].replace("T", " "), "note": subject})
        out.sort(key=lambda t: t["time"], reverse=True)
    except Exception as e:
        print(f"[Backup] 列出标签失败: {e}")
    return out


def delete_tag(project_root: str, tag_name: str) -> str:
    try:
        gd = _git_dir(project_root)
        if not os.path.isdir(gd):
            return "❌ 影子仓库不存在"
        r = _run_git(["tag", "-d", str(tag_name or "")], gd, project_root)
        if r.returncode != 0:
            return f"❌ 删除标签失败: {(r.stderr or r.stdout)[:200]}"
        return f"✅ 已删除标签 {tag_name}"
    except Exception as e:
        return f"❌ 删除标签异常: {e}"


def restore_project(project_root: str, commit: str) -> Dict[str, Any]:
    """还原整个项目到指定提交：先自动提交当前状态（还原前快照），再 reset --hard 到目标提交。"""
    try:
        if not project_root or not os.path.isdir(project_root):
            return {"ok": False, "msg": "❌ 项目目录不存在"}
        target = str(commit or "").strip()
        if not target:
            return {"ok": False, "msg": "❌ 缺少提交号"}
        gd = _git_dir(project_root)
        if not os.path.isdir(gd):
            return {"ok": False, "msg": "❌ 影子仓库不存在"}
        if _run_git(["cat-file", "-e", target + "^{commit}"], gd, project_root).returncode != 0:
            return {"ok": False, "msg": f"❌ 提交不存在: {target}"}
        _run_git(["add", "-A"], gd, project_root, timeout=60)
        _run_git(["commit", "--allow-empty", "-m", "[AI-GZT] 还原前自动快照", "--no-verify"],
                 gd, project_root, timeout=60)
        pre = _run_git(["rev-parse", "HEAD"], gd, project_root).stdout.strip()[:40]
        rr = _run_git(["reset", "--hard", target], gd, project_root, timeout=120)
        if rr.returncode != 0:
            return {"ok": False, "pre_snapshot": pre,
                    "msg": f"❌ 还原失败: {(rr.stderr or rr.stdout)[:200]}"}
        return {"ok": True, "pre_snapshot": pre,
                "msg": f"✅ 已还原整个项目到 {target[:7]}（还原前状态已快照 {pre[:7]}，可据此还原回来）"}
    except Exception as e:
        return {"ok": False, "msg": f"❌ 还原项目异常: {e}"}
