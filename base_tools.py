# -*- coding: utf-8 -*-
"""基础工具集（2026-12-08）

目标：把"改完读整文件确认、反复跑命令解析输出"等高消耗动作，换成
一次调用 + 一段摘要。所有函数返回**字符串**（给工具协议直接回灌）。

已实现:
- verify_edit   改完确认（diff 摘要 + 语法 + 可选 grep）
- run_tests     跑测试（只回通过/失败 + 日志路径）
- repo_probe    项目结构/文件/关键词探测
- grep_callers  查符号调用点
- run_checks    复用验收器跑断言
- mainline_edit 主线增/删任务行
- digest_append 要点查重入库

约定:
- 路径必须落在仓库根内（防越界）；
- 摘要 ≤2KB，完整内容落 logs/tool/；
- 失败返回 "❌ ..." 或 JSON 字符串，不抛异常。
"""
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

if getattr(sys, "frozen", False):
    _BASE = os.path.dirname(sys.executable)
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
_LOGS = os.path.join(_BASE, "logs")
_SNAPS = os.path.join(_LOGS, "snapshots")
_TOOL_LOGS = os.path.join(_LOGS, "tool")

_NOISE_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build",
               ".idea", ".vscode", "logs", "temp", "backup", ".pytest_cache"}
_TEXT_EXT = {".py", ".js", ".ts", ".vue", ".html", ".css", ".json", ".md", ".txt",
             ".yaml", ".yml", ".bat", ".sh", ".ini", ".toml"}


def _work_root() -> str:
    """当前工作根:优先当前项目目录，其次仓库根。"""
    try:
        import api_server as _api
        cp = getattr(_api, "CURRENT_PROJECT", None) or {}
        pr = str(cp.get("project_root") or "").strip()
        if pr and os.path.isdir(pr):
            return os.path.normpath(pr)
    except Exception:
        pass
    return _repo_root()


def _safe_path(path: str) -> Optional[str]:
    """把路径解析到工作根内；越界返回 None。相对路径按当前项目根解析。"""
    try:
        root = _repo_root()
        p = str(path or "").strip().strip('"').strip("'")
        if not p:
            return None
        if p == ".":
            return _work_root()
        if not os.path.isabs(p):
            p = os.path.join(_work_root(), p)
        p = os.path.normpath(p)
        if not (p == root or p.startswith(root + os.sep)):
            return None
        return p
    except Exception:
        return None


def _repo_root() -> str:
    try:
        p = os.path.join(_BASE, "config.json")
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            r = str(d.get("repository_path") or "").strip()
            if r and os.path.isdir(r):
                return os.path.normpath(r)
    except Exception:
        pass
    return os.path.dirname(_BASE)




def _py_exe(root: str = "") -> Optional[str]:
    """找可用的 Python 解释器。

    打包后 sys.executable 是 AI_GZT.exe，绝不能拿它跑 -m pytest（会再启动一个工作台）。
    优先项目内 venv，其次 PATH 里的 python/py。
    """
    try:
        if not getattr(sys, "frozen", False):
            return sys.executable
    except Exception:
        pass
    cands = []
    for base in (root, os.path.dirname(_repo_root())):
        if not base:
            continue
        cands += [os.path.join(base, ".venv", "Scripts", "python.exe"),
                  os.path.join(base, "venv", "Scripts", "python.exe"),
                  os.path.join(base, ".venv", "bin", "python")]
    for c in cands:
        if os.path.isfile(c):
            return c
    import shutil
    for name in ("python", "python3", "py"):
        w = shutil.which(name)
        if w:
            return w
    return None


def _write_log(name: str, text: str) -> str:
    try:
        os.makedirs(_TOOL_LOGS, exist_ok=True)
        p = os.path.join(_TOOL_LOGS, f"{time.strftime('%Y%m%d_%H%M%S')}_{name}.log")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p
    except Exception:
        return ""


def _ok(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


# ---------------- 快照 ----------------

def _snap_path(path: str) -> str:
    h = hashlib.sha1(path.encode("utf-8", "ignore")).hexdigest()[:16]
    return os.path.join(_SNAPS, f"{h}.snap")


def snapshot_before(path: str) -> None:
    """写入/编辑前保存当前内容，供 verify_edit 做基线。"""
    try:
        ap = _safe_path(path)
        if not ap or not os.path.isfile(ap):
            return
        os.makedirs(_SNAPS, exist_ok=True)
        with open(ap, "r", encoding="utf-8", errors="ignore") as f:
            data = f.read()
        with open(_snap_path(ap), "w", encoding="utf-8") as f:
            f.write(data)
    except Exception:
        pass


# ---------------- verify_edit ----------------

def verify_edit(path: str, grep: str = "") -> str:
    """对比快照与当前文件，返回变更摘要（只回变更块，不回整文件）。"""
    ap = _safe_path(path)
    if not ap or not os.path.isfile(ap):
        return f"❌ 文件不存在或路径非法: {path}"
    try:
        with open(ap, "r", encoding="utf-8", errors="ignore") as f:
            after = f.read()
    except Exception as e:
        return f"❌ 读取失败: {e}"

    snap = _snap_path(ap)
    if not os.path.exists(snap):
        return _ok({"ok": False, "changed": None,
                    "summary": "无编辑基线（该文件未经本工具写入，或基线已清理）；可先 edit 再 verify",
                    "file": os.path.relpath(ap, _repo_root()),
                    "lines": after.count("\n") + 1})
    try:
        with open(snap, "r", encoding="utf-8", errors="ignore") as f:
            before = f.read()
    except Exception:
        before = ""

    if before == after:
        return _ok({"ok": True, "changed": False, "summary": "文件与基线一致（无改动）",
                    "file": os.path.relpath(ap, _repo_root())})

    diff = list(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                     fromfile="before", tofile="after", lineterm="", n=1))
    added = sum(1 for ln in diff if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff if ln.startswith("-") and not ln.startswith("---"))
    hunks = []
    cur = None
    for ln in diff:
        if ln.startswith("@@"):
            if cur:
                hunks.append(cur)
            cur = {"at": ln, "lines": []}
        elif cur is not None and len(cur["lines"]) < 6:
            cur["lines"].append(ln[:200])
    if cur:
        hunks.append(cur)

    syntax = "skip"
    ext = os.path.splitext(ap)[1].lower()
    try:
        if ext == ".py":
            _pyc = _py_exe(os.path.dirname(ap)) or sys.executable
            r = subprocess.run([_pyc, "-m", "py_compile", ap],
                               capture_output=True, text=True, timeout=60,
                               encoding="utf-8", errors="ignore")
            syntax = "ok" if r.returncode == 0 else f"失败: {(r.stderr or '')[-300:]}"
        elif ext in (".js", ".ts"):
            r = subprocess.run(["node", "--check", ap], capture_output=True,
                               text=True, timeout=60, encoding="utf-8", errors="ignore")
            syntax = "ok" if r.returncode == 0 else f"失败: {(r.stderr or '')[-300:]}"
    except Exception as e:
        syntax = f"检查失败: {str(e)[:100]}"

    matches = []
    if grep.strip():
        try:
            root = _repo_root()
            for dirpath, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in _NOISE_DIRS]
                for fn in files:
                    if os.path.splitext(fn)[1].lower() not in _TEXT_EXT:
                        continue
                    fp = os.path.join(dirpath, fn)
                    try:
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            for i, ln in enumerate(f, 1):
                                if grep in ln:
                                    matches.append(f"{os.path.relpath(fp, root)}:{i}: {ln.strip()[:80]}")
                                    if len(matches) >= 20:
                                        raise StopIteration
                    except StopIteration:
                        break
                    except Exception:
                        continue
                if len(matches) >= 20:
                    break
        except Exception:
            pass

    detail = _write_log("verify", "\n".join(diff))
    summary = (f"{os.path.relpath(ap, _repo_root())}: +{added} -{removed} "
               f"（{len(hunks)} 处变更）")
    return _ok({"ok": syntax in ("ok", "skip"), "changed": True, "summary": summary,
                "stats": {"added": added, "removed": removed, "hunks": len(hunks)},
                "hunks": hunks[:6], "syntax": syntax, "matches": matches[:10],
                "detail_path": detail})


# ---------------- run_tests ----------------

def run_tests(root: str = ".", args: str = "", timeout: str = "300") -> str:
    ap = _safe_path(root) or _repo_root()
    if not os.path.isdir(ap):
        return f"❌ 目录不存在: {root}"
    _py = _py_exe(ap)
    if not _py:
        return "❌ 未找到可用的 Python（项目内无 .venv，PATH 里也没有 python）"
    cmd = [_py, "-m", "pytest", "-q"]
    if args.strip():
        cmd += args.split()
    try:
        r = subprocess.run(cmd, cwd=ap, capture_output=True, text=True,
                           timeout=int(timeout or 300), encoding="utf-8", errors="ignore")
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        tail = out[-1500:]
        if "No module named pytest" in out:
            return ("❌ 当前 Python 环境没有 pytest。请先在项目里安装依赖"
                    "（pip install pytest），或为项目创建 .venv 后再试。")
        m = re.search(r"(\d+) passed", out)
        f = re.search(r"(\d+) failed", out)
        passed = int(m.group(1)) if m else 0
        failed = int(f.group(1)) if f else 0
        _approx = False
        if not m:
            # pytest -q 某些版本只输出点阵（每个点=通过），没有 "N passed" 汇总行
            _dots = 0
            for _ln in out.splitlines():
                _t = _ln.strip()
                if _t and set(_t) <= set(".sxFEX"):
                    _dots += len(_t)
            if _dots:
                passed = _dots
                _approx = True
        detail = _write_log("pytest", out)
        summary = (f"pytest: 约 {passed} 个用例通过（-q 无汇总行，exit {r.returncode}）"
                   if _approx else f"pytest: {passed} passed, {failed} failed（exit {r.returncode}）")
        return _ok({"ok": r.returncode == 0, "summary": summary,
                    "stats": {"passed": passed, "failed": failed}, "tail": tail,
                    "detail_path": detail})
    except subprocess.TimeoutExpired:
        return f"❌ pytest 超时（>{timeout}s）"
    except Exception as e:
        return f"❌ pytest 执行失败: {e}"


# ---------------- repo_probe ----------------

def repo_probe(root: str = ".", depth: str = "2", pattern: str = "") -> str:
    ap = _safe_path(root) or _repo_root()
    if not os.path.isdir(ap):
        return f"❌ 目录不存在: {root}"
    try:
        max_depth = int(depth or 2)
    except Exception:
        max_depth = 2
    try:
        tree: List[str] = []
        ext_count: Dict[str, int] = {}
        total = 0
        base = os.path.normpath(ap)
        for dirpath, dirs, files in os.walk(ap):
            dirs[:] = [d for d in dirs if d not in _NOISE_DIRS]
            rel = os.path.relpath(dirpath, base)
            d = 0 if rel == "." else rel.count(os.sep) + 1
            if d > max_depth:
                dirs[:] = []
                continue
            if d <= max_depth and files:
                tree.append(f"{rel}/ ({len(files)} files)")
            for fn in files:
                total += 1
                ext = os.path.splitext(fn)[1].lower() or "(无后缀)"
                ext_count[ext] = ext_count.get(ext, 0) + 1
        matches = []
        if pattern.strip():
            for dirpath, dirs, files in os.walk(ap):
                dirs[:] = [x for x in dirs if x not in _NOISE_DIRS]
                for fn in files:
                    fp = os.path.join(dirpath, fn)
                    if os.path.splitext(fn)[1].lower() not in _TEXT_EXT:
                        continue
                    try:
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            for i, ln in enumerate(f, 1):
                                if pattern in ln:
                                    matches.append(f"{os.path.relpath(fp, base)}:{i}: {ln.strip()[:100]}")
                                    if len(matches) >= 30:
                                        raise StopIteration
                    except StopIteration:
                        break
                    except Exception:
                        continue
                if len(matches) >= 30:
                    break
        stat = ", ".join(f"{k}:{v}" for k, v in sorted(ext_count.items(), key=lambda x: -x[1])[:8])
        return _ok({"ok": True, "summary": f"{os.path.relpath(ap, _repo_root()) or '.'}: {total} 文件；{stat}",
                    "dirs": tree[:20], "matches": matches, "total": total})
    except Exception as e:
        return f"❌ 探测失败: {e}"


# ---------------- grep_callers ----------------

def grep_callers(symbol: str, root: str = ".", ext: str = "") -> str:
    if not symbol.strip():
        return "❌ 缺少参数 symbol"
    ap = _safe_path(root) or _repo_root()
    if not os.path.isdir(ap):
        return f"❌ 目录不存在: {root}"
    exts = [e.strip().lower() for e in ext.split(",") if e.strip()] if ext else []
    hits: List[str] = []
    try:
        for dirpath, dirs, files in os.walk(ap):
            dirs[:] = [d for d in dirs if d not in _NOISE_DIRS]
            for fn in files:
                e = os.path.splitext(fn)[1].lower()
                if exts and e not in exts:
                    continue
                if not exts and e not in _TEXT_EXT:
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        for i, ln in enumerate(f, 1):
                            if symbol in ln:
                                hits.append(f"{os.path.relpath(fp, _repo_root())}:{i}: {ln.strip()[:100]}")
                                if len(hits) >= 40:
                                    raise StopIteration
                except StopIteration:
                    break
                except Exception:
                    continue
            if len(hits) >= 40:
                break
        return _ok({"ok": True, "summary": f"「{symbol}」命中 {len(hits)} 处",
                    "matches": hits})
    except Exception as e:
        return f"❌ 检索失败: {e}"


# ---------------- run_checks ----------------

def run_checks(expr: str, base: str = ".") -> str:
    if not str(expr or "").strip():
        return "❌ 缺少验收表达式"
    ap = _safe_path(base) or _repo_root()
    try:
        import verifier as V
        res = V.run(V.parse_assertions(str(expr)), ap)
        items = [{"ok": it.get("ok"), "raw": it.get("raw"), "detail": str(it.get("detail"))[:160]}
                 for it in (res.get("items") or [])]
        return _ok({"ok": res.get("failed", 0) == 0, "summary":
                    f"验收 {res.get('passed', 0)}/{res.get('total', 0)} 通过，失败 {res.get('failed', 0)}",
                    "items": items[:20]})
    except Exception as e:
        return f"❌ 验收执行失败: {e}"


# ---------------- mainline_edit ----------------

def mainline_edit(path: str, action: str = "add", text: str = "",
                  task_id: str = "", max_lines: str = "150") -> str:
    ap = _safe_path(path)
    if not ap:
        return f"❌ 路径非法: {path}"
    try:
        lines = open(ap, encoding="utf-8").read().splitlines() if os.path.exists(ap) else []
    except Exception as e:
        return f"❌ 读取失败: {e}"
    act = str(action or "add").lower()
    before_n = len(lines)
    if act == "add":
        if not text.strip():
            return "❌ add 需要 text"
        lines.append(text.strip())
    elif act == "remove":
        if not task_id.strip():
            return "❌ remove 需要 task_id"
        lines = [ln for ln in lines if task_id not in ln]
    else:
        return "❌ action 仅支持 add/remove"
    try:
        os.makedirs(os.path.dirname(ap), exist_ok=True)
        with open(ap, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
    except Exception as e:
        return f"❌ 写入失败: {e}"
    return _ok({"ok": True, "summary": f"主线 {before_n} → {len(lines)} 行（{act}）",
                "path": os.path.relpath(ap, _repo_root()),
                "over_limit": len(lines) > int(max_lines or 150)})


# ---------------- digest_append ----------------

def digest_append(path: str, text: str, dedupe: str = "1") -> str:
    ap = _safe_path(path)
    if not ap or not str(text or "").strip():
        return "❌ 参数不合法（path/text）"
    body = str(text).strip()
    try:
        old = open(ap, encoding="utf-8").read() if os.path.exists(ap) else ""
    except Exception:
        old = ""
    if str(dedupe) not in ("0", "false", "False") and body[:40] in old:
        return _ok({"ok": True, "summary": "重复条目，已跳过", "path": os.path.relpath(ap, _repo_root())})
    num = len([ln for ln in old.splitlines() if ln.strip()]) + 1
    try:
        os.makedirs(os.path.dirname(ap), exist_ok=True)
        with open(ap, "a", encoding="utf-8") as f:
            f.write(f"{num}. {body}\n")
    except Exception as e:
        return f"❌ 写入失败: {e}"
    return _ok({"ok": True, "summary": f"已入库第 {num} 条", "path": os.path.relpath(ap, _repo_root())})



# ---------------- 文档工作流工具（2026-12-09） ----------------

def _doc_paths(root: str) -> Dict[str, str]:
    doc = os.path.join(root, "项目文档")
    return {
        "dir": doc,
        "digest": os.path.join(doc, "知识区", "要点集.md"),
        "mainline": os.path.join(doc, "项目主线.md"),
        "archive": os.path.join(doc, "归档区", time.strftime("%Y-%m")),
    }


def _doc_digest_append(path: str, lines: List[str]) -> int:
    """追加要点（去重、编号），返回新增条数。"""
    if not lines:
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = ""
    if os.path.exists(path):
        old = open(path, encoding="utf-8").read()
    num = len([ln for ln in old.splitlines() if ln.strip()])
    added = 0
    with open(path, "a", encoding="utf-8") as f:
        for ln in lines:
            t = str(ln).strip()
            if not t:
                continue
            if t[:40] in old:
                continue
            num += 1
            added += 1
            f.write(f"{num}. {t}\n")
            old += f"{num}. {t}\n"
    return added


def _doc_mainline_update(path: str, task_id: str, row: str) -> bool:
    """按 task_id 更新主线行：已存在则替换，否则追加。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
    new_row = str(row or "").strip() or f"- {task_id}"
    hit = False
    for i, ln in enumerate(lines):
        if task_id and task_id in ln:
            lines[i] = new_row
            hit = True
            break
    if not hit:
        lines.append(new_row)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    return True


def _doc_archive(src: str, archive_dir: str, task_id: str) -> str:
    """把报告复制进归档区，返回归档路径（失败返回空串）。"""
    try:
        if not src or not os.path.isfile(src):
            return ""
        os.makedirs(archive_dir, exist_ok=True)
        base = os.path.basename(src)
        dst = os.path.join(archive_dir, f"{time.strftime('%Y-%m-%d')}-{task_id or 'task'}-{base}")
        if not os.path.exists(dst):
            import shutil
            shutil.copy2(src, dst)
        return dst
    except Exception:
        return ""


def doc_commit(task_id: str = "", digest: str = "", mainline: str = "",
               report: str = "", conclusion: str = "",
               manual: str = "", manual_anchor: str = "",
               manual_path: str = "") -> str:
    """一次完成文档三步：归档报告 + 要点入库 + 主线更新。"""
    root = _work_root()
    paths = _doc_paths(root)

    # 1) 归档
    archived = ""
    rep_abs = _safe_path(report) if report.strip() else ""
    if rep_abs:
        archived = _doc_archive(rep_abs, paths["archive"], task_id)

    # 2) 要点（结论 + 多行要点，去重）
    lines: List[str] = []
    if conclusion.strip():
        lines.append(conclusion.strip())
    for seg in re.split(r"[\n;,；]", str(digest or "")):
        if seg.strip():
            lines.append(seg.strip())
    added = _doc_digest_append(paths["digest"], lines) if lines else 0

    # 3) 主线
    updated = False
    if mainline.strip() or task_id.strip():
        updated = _doc_mainline_update(paths["mainline"], task_id.strip(), mainline)

    # 4) 项目手册（可选）
    manual_updated = ""
    if str(manual or "").strip():
        mp = _safe_path(manual_path) if manual_path.strip() else ""
        if not mp:
            try:
                for fn in os.listdir(root):
                    if fn.endswith("项目手册.md"):
                        mp = os.path.join(root, fn)
                        break
            except Exception:
                mp = ""
        if mp:
            try:
                lines = open(mp, encoding="utf-8").read().splitlines() if os.path.exists(mp) else []
                row = str(manual).strip()
                hit = False
                if manual_anchor.strip():
                    for i, ln in enumerate(lines):
                        if manual_anchor.strip() in ln:
                            lines[i] = row
                            hit = True
                            break
                if not hit:
                    _idx = next((i for i, ln in enumerate(lines) if ln.startswith("## 二、")), -1)
                    if _idx > 0:
                        lines.insert(_idx, row)
                    else:
                        lines.append(row)
                with open(mp, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + ("\n" if lines else ""))
                manual_updated = mp
            except Exception:
                manual_updated = ""

    return _ok({"ok": True,
                "summary": f"归档{'✓' if archived else '—'} 要点+{added}条 主线{'✓' if updated else '—'} 手册{'✓' if manual_updated else '—'}",
                "archived": archived, "digest_added": added,
                "mainline": paths["mainline"] if updated else "",
                "manual": os.path.relpath(manual_updated, root) if manual_updated else "",
                "paths": paths})


def doc_batch(count: str = "5", archive: str = "1") -> str:
    """批量消费沉淀箱：逐条归档+要点+主线，处理后删除已消费行。"""
    root = _work_root()
    box = os.path.join(root, "沉淀箱.jsonl")
    if not os.path.exists(box):
        return _ok({"ok": False, "summary": "沉淀箱不存在（无需入库）"})
    try:
        n = max(1, int(count or 5))
    except Exception:
        n = 5
    rows = []
    for ln in open(box, encoding="utf-8"):
        ln = ln.strip()
        if ln:
            rows.append(ln)
    if not rows:
        return _ok({"ok": True, "summary": "沉淀箱为空"})
    take, rest = rows[:n], rows[n:]
    paths = _doc_paths(root)
    processed = added_total = archived_n = 0
    for ln in take:
        try:
            r = json.loads(ln)
        except Exception:
            continue
        processed += 1
        tid = str(r.get("task_id") or "")
        lines = [x for x in (r.get("conclusion"), r.get("points")) if str(x or "").strip()]
        added_total += _doc_digest_append(paths["digest"], lines)
        _doc_mainline_update(paths["mainline"], tid,
                             f"- {tid} {str(r.get('conclusion') or r.get('points') or '')[:60]}".strip())
        rep = str(r.get("archive") or "")
        if archive not in ("0", "false", "False") and rep:
            ra = _safe_path(rep)
            if ra and _doc_archive(ra, paths["archive"], tid):
                archived_n += 1
    try:
        with open(box, "w", encoding="utf-8") as f:
            f.write("\n".join(rest) + ("\n" if rest else ""))
    except Exception:
        pass
    return _ok({"ok": True,
                "summary": f"批量入库 {processed} 条，新增要点 {added_total} 条，归档 {archived_n} 份，剩余 {len(rest)} 条",
                "processed": processed, "added": added_total,
                "archived": archived_n, "remaining": len(rest)})


TOOL_NAMES = ("verify_edit", "run_tests", "repo_probe", "grep_callers",
              "run_checks", "mainline_edit", "digest_append", "doc_commit", "doc_batch")


_MUTATING_TOOLS = {"edit_file", "write_file", "create_file", "replace_text",
                   "append_file", "delete_file", "rename_file"}


def _diag(msg: str) -> None:
    try:
        os.makedirs(_TOOL_LOGS, exist_ok=True)
        with open(os.path.join(_TOOL_LOGS, "dispatch.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def dispatch(name: str, params: Dict[str, Any]) -> Optional[str]:
    """按工具名分发；非本模块工具返回 None（但写类工具会先存快照）。"""
    p = params or {}
    if name in TOOL_NAMES:
        _diag(f"ENTER {name} params={json.dumps(p, ensure_ascii=False)[:300]}")
    # 写类工具：执行前保存基线，供 verify_edit 对比
    if name in _MUTATING_TOOLS:
        try:
            _pth = (p.get("file_name") or p.get("path") or p.get("file")
                    or p.get("old_path") or p.get("source") or "")
            if _pth:
                snapshot_before(str(_pth))
        except Exception:
            pass
        return None

    def g(*keys, default=""):
        for k in keys:
            if k in p and p[k] not in (None, ""):
                return p[k]
        return default

    try:
        _res = _dispatch_impl(name, p)
        if _res is not None:
            _diag(f"RESULT {name} ok={str(_res)[:200]!r}")
        return _res
    except Exception as e:
        _diag(f"ERROR {name}: {e}")
        return f"❌ 工具 {name} 执行异常: {e}"


def _dispatch_impl(name: str, p: Dict[str, Any]) -> Optional[str]:
    def g(*keys, default=""):
        for k in keys:
            if k in p and p[k] not in (None, ""):
                return p[k]
        return default
    try:
        if name == "verify_edit":
            return verify_edit(str(g("path", "file", "file_name")), str(g("grep", default="")))
        if name == "run_tests":
            return run_tests(str(g("root", "path", "dir", default=".")),
                             str(g("args", "arg", default="")), str(g("timeout", default="300")))
        if name == "repo_probe":
            return repo_probe(str(g("root", "path", default=".")),
                              str(g("depth", default="2")), str(g("pattern", "keyword", default="")))
        if name == "grep_callers":
            return grep_callers(str(g("symbol", "name", "pattern")),
                                str(g("root", "path", default=".")), str(g("ext", default="")))
        if name == "run_checks":
            return run_checks(str(g("expr", "checks", "verify")), str(g("base", "root", "path", default=".")))
        if name == "mainline_edit":
            return mainline_edit(str(g("path", "file")), str(g("action", default="add")),
                                 str(g("text", "content", default="")),
                                 str(g("task_id", "task", default="")),
                                 str(g("max_lines", default="150")))
        if name == "doc_commit":
            return doc_commit(str(g("task_id", "task", default="")),
                              str(g("digest", "points", default="")),
                              str(g("mainline", "row", default="")),
                              str(g("report", "source", default="")),
                              str(g("conclusion", default="")),
                              str(g("manual", default="")),
                              str(g("manual_anchor", "anchor", default="")),
                              str(g("manual_path", "manual_file", default="")))
        if name == "doc_batch":
            return doc_batch(str(g("count", default="5")), str(g("archive", default="1")))
        if name == "digest_append":
            return digest_append(str(g("path", "file")), str(g("text", "content")),
                                 str(g("dedupe", default="1")))
    except Exception as e:
        return f"❌ 工具 {name} 执行异常: {e}"
    return None
