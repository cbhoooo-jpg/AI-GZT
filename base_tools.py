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
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0，避免 ValueError）
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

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

# repo_probe 扫描上限：防止 AI 误把父目录/整盘当根导致事件循环长时间阻塞
_REPO_PROBE_MAX_FILES = 3000
# 【FIX-REPOPROBE-LIMIT-001】原 2.0 秒过低：475 个文件就触顶 truncated=true（大项目检索必漏）。
# 实测单次 walk 3000 文件 < 1 秒，放宽到 8 秒；仍保留上限防 API 阻塞。
_REPO_PROBE_MAX_SECONDS = 8.0


# 【T-207】回合级项目快照根覆盖（线程局部）:dispatch(work_root=...) 在本线程内生效
_WORK_ROOT_TLS = threading.local()


def _work_root() -> str:
    """当前工作根:优先当前项目目录，其次仓库根。

    【T-207】若本线程已注入回合快照根（dispatch(work_root=...)），以快照为准，
    不再读全局 CURRENT_PROJECT，避免回合内切项目导致 base 工具写到新项目。
    """
    try:
        _ov = getattr(_WORK_ROOT_TLS, "override", None)
        if _ov is not None:
            return os.path.normpath(_ov) if str(_ov).strip() else _repo_root()
    except Exception:
        pass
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


def write_text_file(path: str, content: str, append: bool = False) -> None:
    """统一写入：append=true 追加，否则覆盖；供主控/次级 write_file 共用。"""
    ap = str(path or "")
    os.makedirs(os.path.dirname(ap), exist_ok=True)
    flag = str(append).strip().lower() in ("1", "true", "yes", "on", "是")
    body = str(content if content is not None else "")
    if flag and body and os.path.isfile(ap) and os.path.getsize(ap) > 0:
        # 追加时若旧文件末尾没有换行且新内容不以换行开头，补一个换行，避免行粘连
        try:
            with open(ap, "rb") as _fb:
                _fb.seek(-1, os.SEEK_END)
                _tail = _fb.read(1)
            if _tail not in (b"\n", b"\r") and not body.startswith(("\n", "\r")):
                body = "\n" + body
        except Exception:
            pass
    with open(ap, "a" if flag else "w", encoding="utf-8") as f:
        f.write(body)


def snapshot_before(path: str) -> None:
    """修改前保存基线（统一备份 .ai_backup）。"""
    try:
        ap = _safe_path(path)
        if not ap or not os.path.isfile(ap):
            return
        import backup_service as _bs
        _bs.snapshot(ap, source="verify_baseline")
    except Exception:
        pass


# ---------------- verify_edit ----------------

def migrate_snapshot(old_path: str, new_path: str) -> None:
    """重命名时迁移 verify_edit 基线（兼容正/反斜杠路径）。"""
    try:
        import shutil as _sh
        src = None
        for cand in {old_path, os.path.normpath(old_path),
                     old_path.replace("/", "\\").replace("\\\\", "\\")}:
            sp = _snap_path(cand)
            if os.path.exists(sp):
                src = sp
                break
        if src:
            dst = _snap_path(os.path.normpath(new_path))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            _sh.copy2(src, dst)
    except Exception:
        pass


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

    before = ""
    _has_baseline = False
    try:
        import backup_service as _bs_v
        _ent = _bs_v.latest_entry(ap)
        if _ent:
            before = _bs_v.read_object(_ent.get("hash", ""))
            _has_baseline = True
    except Exception:
        pass
    if not _has_baseline:
        # 兼容旧数据：回退到 logs/snapshots
        snap = _snap_path(ap)
        if os.path.exists(snap):
            try:
                with open(snap, "r", encoding="utf-8", errors="ignore") as f:
                    before = f.read()
                _has_baseline = True
            except Exception:
                before = ""
    if not _has_baseline:
        # 【FIX-VERIFY-NOBASE-001】「无基线」≠「校验失败」：ok 置 True，另给 baseline/reason 标记，
        # 旧实现返回 ok:False，容易被调用方误判为校验未通过。
        return _ok({"ok": True, "changed": None, "baseline": False, "reason": "no_baseline",
                    "summary": "无编辑基线（该文件未经本工具写入，或基线已清理）；可先 edit 再 verify",
                    "file": os.path.relpath(ap, _repo_root()),
                    "lines": after.count("\n") + 1})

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
                               encoding="utf-8", errors="ignore",
                               creationflags=CREATE_NO_WINDOW)
            syntax = "ok" if r.returncode == 0 else f"失败: {(r.stderr or '')[-300:]}"
        elif ext in (".js", ".ts"):
            r = subprocess.run(["node", "--check", ap], capture_output=True,
                               text=True, timeout=60, encoding="utf-8", errors="ignore",
                               creationflags=CREATE_NO_WINDOW)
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
                           timeout=int(timeout or 300), encoding="utf-8", errors="ignore",
                           creationflags=CREATE_NO_WINDOW)
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        _pytest_compat = ""
        if 'lineno" missing from alias' in out or "lineno' missing from alias" in out:
            # pytest 4.x 在 Python 3.11 下断言重写失败 → 关闭断言重写重试
            cmd2 = list(cmd) + ["--assert=plain"]
            _env2 = dict(os.environ)
            _env2["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
            r = subprocess.run(cmd2, cwd=ap, capture_output=True, text=True,
                               timeout=int(timeout or 300), encoding="utf-8", errors="ignore",
                               env=_env2, creationflags=CREATE_NO_WINDOW)
            out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
            _pytest_compat = "旧版 pytest 与 Python 3.11 不兼容，已自动用 --assert=plain 并禁用第三方插件重试；建议升级 pytest>=7。"
        tail = out[-1500:]
        if "No module named pytest" in out:
            return ("❌ 当前 Python 环境没有 pytest。请先在项目里安装依赖"
                    "（pip install pytest），或为项目创建 .venv 后再试。")
        _out_clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)
        m = re.search(r"(\d+) passed", _out_clean)
        f = re.search(r"(\d+) failed", _out_clean)
        passed = int(m.group(1)) if m else 0
        failed = int(f.group(1)) if f else 0
        _approx = False
        if not m:
            # pytest -q 只输出点阵（每个点=通过），可能带 [100%] 进度标记
            _dots = 0
            for _ln in _out_clean.splitlines():
                _t = _ln.strip()
                _mm = re.match(r"^[.sxXF]+", _t)
                if _mm:
                    _dots += len(_mm.group(0))
            if _dots:
                passed = _dots
                _approx = True
            if _dots:
                passed = _dots
                _approx = True
        detail = _write_log("pytest", out)
        if r.returncode != 0 and ("lineno" in out and "missing from alias" in out or "load_setuptools_entrypoints" in out) and passed == 0 and failed == 0:
            return (f"❌ pytest 环境与当前 Python 不兼容（旧版 pytest 4.x）。"
                    f"请在该 Python 环境执行:python -m pip install -U pytest；"
                    f"已尝试 --assert=plain 与禁用插件，仍未跑起来（exit {r.returncode}）。")
        # 【FIX-RUNTESTS-COLLECT-001】exit 5 = pytest 没收集到任何用例。
        # 本项目 tests/ 大量脚本是 main() 风格（无 def test_），pytest 会收集到 0 条并返回 exit 5，
        # 旧实现只回 "0 passed, 0 failed（exit 5）"，看不出是"环境坏了"还是"没有用例"。
        if r.returncode == 5 or "no tests ran" in out.lower():
            return _ok({"ok": False,
                        "summary": ("pytest 未收集到任何用例（exit 5）——不是环境故障。"
                                    "本仓库 tests/ 多数脚本是 main() 风格（无 def test_ 函数），"
                                    "pytest 收集不到；可直接运行单个脚本，"
                                    "或传 args 指定用例文件，例如 args='tests/test_imports.py'。"),
                        "stats": {"passed": passed, "failed": failed}, "tail": tail,
                        "detail_path": detail})
        # 【FIX-RUNTESTS-COLLECT-001】收集阶段被执行 sys.exit() 的脚本打断 → pytest INTERNALERROR。
        if "INTERNALERROR" in out and "SystemExit" in out:
            return _ok({"ok": False,
                        "summary": ("pytest 收集阶段被脚本内的 sys.exit() 打断（INTERNALERROR → SystemExit）:"
                                    "tests/ 里有脚本在模块顶层直接执行 sys.exit，属 main() 风格。"
                                    "请用 args 指定单个可被收集的用例文件，或直接运行该脚本。"),
                        "stats": {"passed": passed, "failed": failed}, "tail": tail,
                        "detail_path": detail})
        summary = (f"pytest: 约 {passed} 个用例通过（-q 无汇总行，exit {r.returncode}）"
                   if _approx else f"pytest: {passed} passed, {failed} failed（exit {r.returncode}）")
        if _pytest_compat:
            summary += "；" + _pytest_compat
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
        truncated = False
        scanned = 0
        deadline = time.monotonic() + _REPO_PROBE_MAX_SECONDS
        if pattern.strip():
            for dirpath, dirs, files in os.walk(ap):
                if time.monotonic() > deadline or scanned >= _REPO_PROBE_MAX_FILES:
                    truncated = True
                    break
                dirs[:] = [x for x in dirs if x not in _NOISE_DIRS]
                for fn in files:
                    if time.monotonic() > deadline or scanned >= _REPO_PROBE_MAX_FILES:
                        truncated = True
                        break
                    fp = os.path.join(dirpath, fn)
                    if os.path.splitext(fn)[1].lower() not in _TEXT_EXT:
                        continue
                    scanned += 1
                    try:
                        if os.path.getsize(fp) > 1024 * 1024:
                            continue
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            for i, ln in enumerate(f, 1):
                                if pattern in ln:
                                    matches.append(f"{os.path.relpath(fp, base)}:{i}: {ln.strip()[:100]}")
                                    if len(matches) >= 30:
                                        break
                                if i % 200 == 0 and time.monotonic() > deadline:
                                    truncated = True
                                    break
                    except Exception:
                        continue
                    if truncated or len(matches) >= 30:
                        break
                if truncated or len(matches) >= 30:
                    break
        stat = ", ".join(f"{k}:{v}" for k, v in sorted(ext_count.items(), key=lambda x: -x[1])[:8])
        note = "扫描已达到时间/文件上限，结果可能不完整" if truncated else ""
        return _ok({"ok": True, "summary": f"{os.path.relpath(ap, _repo_root()) or '.'}: {total} 文件；{stat}",
                    "dirs": tree[:20], "matches": matches, "total": total,
                    "truncated": truncated, "note": note})
    except Exception as e:
        return f"❌ 探测失败: {e}"


# ---------------- grep_callers ----------------

def grep_callers(symbol: str, root: str = ".", ext: str = "") -> str:
    if not symbol.strip():
        return "❌ 缺少参数 symbol"
    # 【FIX-GREP-EXT-002】路径越界/不存在时必须报错，不能静默回落到 _repo_root()：
    # 旧实现 `_safe_path(root) or _repo_root()` 在 root 解析失败时改成扫仓库根，
    # 结果表现为「0 命中」，调用方会误判为「没有调用点」（T-112 P-2 的真正触发原因）。
    ap = _safe_path(root)
    if ap is None:
        # 【FIX-GREP-EXT-003】_safe_path 的越界边界是仓库根(repository_path)，相对路径却按
        # 当前项目根(_work_root)解析；当项目根不在仓库根之下（如 repository_path=D:/仓库文件夹
        # 而项目在 D:/AI仓库文件夹/AI智能助手）时，所有相对路径都会被拒。
        # 这里补一条「按当前项目根解析」的兜底，且仍限制在项目根内，不放宽越界。
        _w = _work_root()
        _cand = os.path.normpath(root if os.path.isabs(root) else os.path.join(_w, root))
        if _cand == _w or _cand.startswith(_w + os.sep):
            ap = _cand
    if ap is None:
        return (f"❌ 路径被拒: {root}（仓库根 {_repo_root()}；项目根 {_work_root()}）")
    if not os.path.isdir(ap):
        return f"❌ 目录不存在: {root}（解析为 {ap}）"
    # 【FIX-GREP-EXT-001】ext 归一化补前导点:os.path.splitext 返回的是 ".vue"，
    # 旧实现传 ext=vue 得到 ["vue"] 与 ".vue" 永不匹配 → 恒 0 命中。
    exts = [("." + e.strip().lower().lstrip(".")) for e in ext.split(",") if e.strip()] if ext else []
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
        # 【FIX-GREP-EXT-001】0 命中时给出可能被 ext/路径过滤排除的提示，避免误判"没有调用点"
        _note = ""
        if not hits:
            _note = ("（0 命中；若确认存在，请检查 ext 参数与 root 路径是否过滤掉了目标文件，"
                     "ext 可留空以扫描默认文本类型）")
        return _ok({"ok": True, "summary": f"「{symbol}」命中 {len(hits)} 处{_note}",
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
                  task_id: str = "", max_lines: str = "150",
                  section: str = "", old: str = "") -> str:
    """主线增删改：按任务号覆盖、按章节插入、按 section+旧文本定位替换一行。"""
    try:
        import mainline_ensure as _me
        _ml_created = _me.ensure_mainline()
    except Exception:
        _ml_created = False
    ap = _safe_path(path)
    if not ap:
        return f"❌ 路径非法: {path}"
    try:
        lines = open(ap, encoding="utf-8").read().splitlines() if os.path.exists(ap) else []
    except Exception as e:
        return f"❌ 读取失败: {e}"
    # 【FIX-MAINLINE-UPDATE-002】归一化后回写 action，检索/日志可直接按 action == "update" 识别
    action = str(action or "add").lower()
    before_n = len(lines)
    tid = str(task_id or "").strip()

    def _section_bounds(keyword: str):
        head = -1
        for i, ln in enumerate(lines):
            if ln.strip().startswith("## ") and keyword in ln:
                head = i
                break
        if head < 0:
            return -1, -1
        tail = len(lines)
        for j in range(head + 1, len(lines)):
            if lines[j].strip().startswith("## "):
                tail = j
                break
        return head, tail

    if action == "add":
        row = str(text or "").strip()
        if not row:
            return "❌ add 需要 text"
        sec = str(section or "").strip() or ("任务" if tid else "")
        replaced = False
        if tid:
            for i, ln in enumerate(lines):
                if tid in ln and ln.strip().startswith("|"):
                    lines[i] = row
                    replaced = True
                    break
            if not replaced:
                for i, ln in enumerate(lines):
                    if tid in ln:
                        lines[i] = row
                        replaced = True
                        break
        if not replaced:
            if sec:
                head, tail = _section_bounds(sec)
                if head >= 0:
                    insert_at = tail
                    while insert_at > head + 1 and not lines[insert_at - 1].strip():
                        insert_at -= 1
                    lines.insert(insert_at, row)
                else:
                    lines.append(row)
            else:
                lines.append(row)
    elif action == "remove":
        if not tid:
            return "❌ remove 需要 task_id"
        lines = [ln for ln in lines if tid not in ln]
    elif action == "update":
        # 【FIX-MAINLINE-UPDATE-001】按 section + 旧文本定位，替换整行为 text
        needle = str(old or "").strip() or tid
        if not needle:
            return "❌ update 需要 old（旧文本）或 task_id 用于定位"
        row = str(text or "").strip()
        if not row:
            return "❌ update 需要 text（新行内容）"
        sec = str(section or "").strip()
        lo, hi = 0, len(lines)
        if sec:
            head, tail = _section_bounds(sec)
            if head < 0:
                return f"❌ 未找到章节: {sec}"
            lo, hi = head + 1, tail
        hit = -1
        for i in range(lo, hi):
            if needle in lines[i]:
                hit = i
                break
        if hit < 0:
            return (f"❌ update 未找到匹配行: {needle[:60]}"
                    f"（section={sec or '全文件'}）")
        _old_row = lines[hit]
        lines[hit] = row
        tid = f"第 {hit + 1} 行"
    else:
        return "❌ action 仅支持 add/remove/update"

    try:
        os.makedirs(os.path.dirname(ap), exist_ok=True)
        with open(ap, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
    except Exception as e:
        return f"❌ 写入失败: {e}"
    _summary = f"主线 {before_n} → {len(lines)} 行（{action}{'/' + str(section or '任务') if section or tid else ''}）"
    if _ml_created:
        _summary += "；系统已创建主线骨架，请补全目标/阶段/任务/关键决策/文件索引"
    return _ok({"ok": True,
                "summary": _summary,
                "path": os.path.relpath(ap, _repo_root()),
                "mainline_created": _ml_created,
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
    """一次完成文档三步：归档报告 + 要点入库 + 项目手册。
    主线不在这里写：主线由主控用 mainline_edit 在用户确认后写一行。"""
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

    # 3) 主线：按口径不在这里写（唯一入口是 mainline_edit）
    updated = False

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

    # 若带 task_id 且任务文档存在：同步关闭任务并清掉待确认列表（主控手动归档入口）
    task_closed = ""
    if task_id and _task_find(task_id):
        try:
            _raw_close = task_close(task_id)
            _rc = json.loads(_raw_close)
            if _rc.get("ok"):
                task_closed = _rc.get("archived", "")
                try:
                    import orchestrator as _o_dc
                    _o_dc.advance(task_id, _o_dc.STATE_CLOSED, note="主控手动归档",
                                   doc_state="已完成", archived_path=task_closed)
                except Exception:
                    pass
        except Exception:
            pass
    return _ok({"ok": True,
                "summary": f"归档{'✓' if archived else '—'} 要点+{added}条 主线{'✓' if updated else '—'} 手册{'✓' if manual_updated else '—'}" + (" 任务已关闭" if task_closed else ""),
                "archived": archived, "digest_added": added,
                "task_closed": task_closed,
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



# ---------------- 任务文档（阶段二 P1） ----------------

import threading as _task_th
_TASK_LOCK = _task_th.RLock()
_TASK_STATES = ("待认领", "进行中", "待审查", "待确认", "已完成", "已中止")
_CLAIM_TTL_SEC = 30 * 60


def _task_dir() -> str:
    d = os.path.join(_work_root(), "项目文档", "任务")
    os.makedirs(d, exist_ok=True)
    return d


def _task_files() -> List[str]:
    d = _task_dir()
    try:
        return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".md"))
    except Exception:
        return []


def _task_find(task_id: str) -> str:
    tid = str(task_id or "").strip()
    if not tid:
        return ""
    for f in _task_files():
        if os.path.basename(f).startswith(tid):
            return f
    for f in _task_files():
        if tid in os.path.basename(f):
            return f
    return ""


def _task_parse(path: str) -> Dict[str, Any]:
    out = {"status": "", "goal": "", "done_when": "", "scope": "", "owner": "",
           "claim_at": "", "created": "", "progress": []}
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except Exception:
        return out
    in_prog = False
    for ln in lines:
        t = ln.strip()
        if t.startswith("## "):
            in_prog = (t == "## 进度")
            continue
        if in_prog and t.startswith("- "):
            out["progress"].append(t[2:])
            continue
        for key, field in (("状态:", "status"), ("目标:", "goal"), ("完成条件:", "done_when"),
                           ("边界:", "scope"), ("负责人:", "owner"),
                           ("认领时间:", "claim_at"), ("创建:", "created")):
            if t.startswith(key):
                out[field] = t[len(key):].strip()
    return out


def _task_set_field(path: str, key: str, value: str) -> None:
    lines = open(path, encoding="utf-8").read().splitlines()
    hit = False
    for i, ln in enumerate(lines):
        if ln.strip().startswith(key):
            lines[i] = f"{key} {value}"
            hit = True
            break
    if not hit:
        lines.insert(1, f"{key} {value}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _task_new_id() -> str:
    day = time.strftime("%Y%m%d")
    prefix = f"T-{day}-"
    n = 1
    names = [os.path.basename(f) for f in _task_files()]
    while any(x.startswith(prefix + f"{n:02d}") for x in names):
        n += 1
    return prefix + f"{n:02d}"


def _task_one_line(text: str) -> str:
    """多行字段压成单行：换行/多余空白统一为「；」，避免任务文档被拆行后解析为空。"""
    parts = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    return "；".join(parts)


def task_open(goal: str = "", done_when: str = "", scope: str = "",
              owner: str = "", task_id: str = "") -> str:
    # 主控若把整段【派发】原文当 goal 传进来，先按原始多行文本解析，再归一化
    _goal_raw = str(goal or "")
    if "【派发】" in _goal_raw:
        try:
            import task_card as _tc
            _c = _tc.parse_card(_goal_raw) or {}
            goal = str(_c.get("goal") or goal)
            done_when = done_when or str(_c.get("verify") or "")
            scope = scope or str(_c.get("scope") or "")
        except Exception:
            pass
    goal, done_when, scope = _task_one_line(goal), _task_one_line(done_when), _task_one_line(scope)
    if not str(goal or "").strip():
        return "❌ task_open 需要 goal"
    with _TASK_LOCK:
        tid = str(task_id or "").strip() or _task_new_id()
        path = os.path.join(_task_dir(), f"{tid}.md")
        if os.path.exists(path):
            return _ok({"ok": False, "summary": f"任务已存在:{tid}", "task_id": tid})
        body = (f"# 任务 {tid}\n"
                f"状态: 待认领\n"
                f"目标: {str(goal).strip()}\n"
                f"完成条件: {str(done_when).strip()}\n"
                f"边界: {str(scope).strip()}\n"
                f"负责人: {str(owner).strip()}\n"
                f"认领时间: \n"
                f"创建: {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"## 进度\n\n## 待确认\n\n## 交付物\n")
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        return _ok({"ok": True, "task_id": tid,
                    "summary": f"已建任务 {tid}（{os.path.relpath(path, _work_root())}）",
                    "path": os.path.relpath(path, _work_root())})


def task_append(task_id: str = "", text: str = "", role: str = "") -> str:
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    line = " ".join(str(text or "").split())
    if not line:
        return "❌ task_append 需要 text"
    if len(line) > 300:
        line = line[:300] + "…"
    with _TASK_LOCK:
        info = _task_parse(path)
        tag = f"[{role}] " if str(role or "").strip() else ""
        entry = f"- {time.strftime('%H:%M')} {tag}{line}"
        lines = open(path, encoding="utf-8").read().splitlines()
        try:
            start = next(i for i, ln in enumerate(lines) if ln.strip() == "## 进度")
            end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
            insert_at = end
            while insert_at > start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, entry)
        except StopIteration:
            lines.append(entry)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        # 心跳续约
        try:
            _task_set_field(path, "认领时间:", str(int(time.time())))
        except Exception:
            pass
        return _ok({"ok": True, "task_id": os.path.basename(path)[:-3],
                    "status": info.get("status"),
                    "summary": f"已追加到 {os.path.basename(path)[:-3]}（第 {len(info.get('progress') or []) + 1} 条进度）"})


def task_read(task_id: str = "", limit: str = "5") -> str:
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    info = _task_parse(path)
    try:
        n = max(1, int(limit or 5))
    except Exception:
        n = 5
    recent = (info.get("progress") or [])[-n:]
    return _ok({"ok": True, "task_id": os.path.basename(path)[:-3],
                "status": info.get("status"), "goal": info.get("goal"),
                "done_when": info.get("done_when"), "scope": info.get("scope"),
                "owner": info.get("owner"), "recent": recent,
                "progress_count": len(info.get("progress") or []),
                "summary": f"{info.get('status')} | {info.get('goal')[:60]} | 进度 {len(info.get('progress') or [])} 条"})


def task_state(task_id: str = "", state: str = "") -> str:
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    st = str(state or "").strip()
    if st not in _TASK_STATES:
        return f"❌ 状态非法:{st}（可选:{'/'.join(_TASK_STATES)}）"
    with _TASK_LOCK:
        _task_set_field(path, "状态:", st)
    return _ok({"ok": True, "task_id": os.path.basename(path)[:-3], "status": st,
                "summary": f"{os.path.basename(path)[:-3]} → {st}"})


def task_claim(task_id: str = "", role: str = "") -> str:
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    r = str(role or "").strip()
    if not r:
        return "❌ task_claim 需要 role"
    with _TASK_LOCK:
        info = _task_parse(path)
        owner = str(info.get("owner") or "").strip()
        try:
            claimed_at = int(str(info.get("claim_at") or "0") or 0)
        except Exception:
            claimed_at = 0
        expired = (time.time() - claimed_at) > _CLAIM_TTL_SEC if claimed_at else True
        if owner and owner != r and not expired:
            return _ok({"ok": False, "summary": f"已被 {owner} 认领，未超时（{_CLAIM_TTL_SEC // 60} 分钟）",
                        "task_id": os.path.basename(path)[:-3]})
        _task_set_field(path, "负责人:", r)
        _task_set_field(path, "认领时间:", str(int(time.time())))
        _task_set_field(path, "状态:", "进行中")
    return _ok({"ok": True, "task_id": os.path.basename(path)[:-3], "owner": r,
                "summary": f"{r} 已认领 {os.path.basename(path)[:-3]}"})


def task_release(task_id: str = "", role: str = "") -> str:
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    with _TASK_LOCK:
        _task_set_field(path, "负责人:", "")
        _task_set_field(path, "认领时间:", "")
    return _ok({"ok": True, "task_id": os.path.basename(path)[:-3], "summary": "已释放"})


def task_list(state: str = "") -> str:
    rows = []
    for f in _task_files():
        info = _task_parse(f)
        if state and info.get("status") != state:
            continue
        rows.append({"task_id": os.path.basename(f)[:-3], "status": info.get("status"),
                     "goal": (info.get("goal") or "")[:50], "owner": info.get("owner")})
    return _ok({"ok": True, "count": len(rows), "tasks": rows[:20],
                "summary": f"共 {len(rows)} 个任务"})


def task_close(task_id: str = "") -> str:
    try:
        import mainline_ensure as _me
        _ml_created = _me.ensure_mainline()
    except Exception:
        _ml_created = False
    path = _task_find(task_id)
    if not path:
        return f"❌ 任务不存在:{task_id}"
    info = _task_parse(path)
    # 完成条件自检
    dw = str(info.get("done_when") or "").strip()
    failed = []
    if dw:
        try:
            import verifier as _v
            _asserts = []
            _expensive = ("make_narrated_video", "start.py", "render", "ffmpeg",
                          "export_from_template", "video_editor")
            for a in _v.parse_assertions(dw):
                raw = str(a.get("raw") or "")
                if raw.startswith("人工|") or str(a.get("type") or "") == "manual":
                    # 描述性条件/人工项不参与自动判定，交给用户确认
                    continue
                if raw.startswith(("命令|", "命令含|")) and any(k in raw for k in _expensive):
                    # 生成长任务不作为关闭阻塞条件，记待人工
                    continue
                _asserts.append(a)
            res = _v.run(_asserts, _work_root(), cmd_timeout=20)
            failed = [it for it in (res.get("items") or []) if not it.get("ok")]
            # 用户确认即归档：验收只记录结果，不阻止关闭
            _verify_stats = {"passed": res.get("passed"), "total": res.get("total"),
                             "failed": [{"raw": it.get("raw"),
                                         "detail": str(it.get("detail"))[:120]}
                                        for it in failed[:8]]}
        except Exception as e:
            print(f"[task_close] 验收自检异常（不拦关闭）: {e}")
            _verify_stats = {"error": str(e)[:120]}
    else:
        _verify_stats = {}
    with _TASK_LOCK:
        _task_set_field(path, "状态:", "已完成")
        arch = os.path.join(_work_root(), "项目文档", "归档区", time.strftime("%Y-%m"))
        os.makedirs(arch, exist_ok=True)
        dst = os.path.join(arch, os.path.basename(path))
        try:
            import shutil as _sh
            _sh.move(path, dst)
        except Exception:
            dst = path
    return _ok({"ok": True, "task_id": os.path.basename(path)[:-3],
                "archived": os.path.relpath(dst, _work_root()),
                "mainline_created": _ml_created,
                "verify": _verify_stats,
                "summary": f"已关闭并归档:{os.path.relpath(dst, _work_root())}"})


TOOL_NAMES = ("verify_edit", "run_tests", "repo_probe", "grep_callers",
              "run_checks", "mainline_edit", "digest_append", "doc_commit", "doc_batch",
              "task_archive", "backup_list", "backup_restore",
              "log_tail", "task_state_list", "task_state_get", "scheduler_status", "system_health",
              )


def backup_list(keyword: str = "", limit: str = "20") -> str:
    try:
        import backup_service as _bs
        rows = _bs.list_entries(keyword=str(keyword or ""), limit=int(limit or 20))
        if not rows:
            return "（暂无备份记录）"
        lines = []
        for x in rows:
            lines.append(f"[{x.get('id')}] {x.get('time')} {x.get('path')} ({x.get('source') or '修改'})")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ 读取备份失败: {e}"


def backup_restore(entry_id: str = "", dry_run: str = "") -> str:
    """【FIX-RESTORE-DRYRUN-001】dry_run 为真时只列出将被覆盖的文件，不写入任何文件。"""
    try:
        import backup_service as _bs
        _dry = str(dry_run or "").strip().lower() in ("1", "true", "yes", "y", "on")
        return _bs.restore(str(entry_id or ""), dry_run=_dry)
    except Exception as e:
        return f"❌ 恢复备份失败: {e}"


def task_archive(task_ids: str = "", task_id: str = "") -> str:
    """主控手动归档：关闭任务文档并同步 meta（清掉待确认列表）。支持多个 ID。"""
    raw_ids = str(task_ids or task_id or "").strip()
    ids = [x for x in re.split(r"[,，;；\s、]+", raw_ids) if x.strip()]
    if not ids:
        return "❌ 需要 task_ids（如 T-091,T-092）"
    ok_n, items, fails = 0, [], []
    for tid in ids:
        raw = task_close(tid)
        try:
            res = json.loads(raw)
        except Exception:
            res = {"ok": False, "summary": str(raw)[:200]}
        if res.get("ok"):
            ok_n += 1
            try:
                import orchestrator as _o
                _o.advance(tid, _o.STATE_CLOSED, note="主控手动归档",
                           doc_state="已完成", archived_path=res.get("archived", ""))
            except Exception:
                pass
            items.append({"task_id": tid, "archived": res.get("archived", "")})
        else:
            # 幂等：任务已归档时 task_close 会报"任务不存在"，按已归档成功处理
            _already = False
            try:
                import orchestrator as _o2
                _m2 = _o2.get_task(tid) or {}
                if _m2 and (str(_m2.get("doc_state") or "") == "已完成"
                            or str(_m2.get("state_name") or "") == "已闭环"):
                    _already = True
                    ok_n += 1
                    items.append({"task_id": tid, "already": True,
                                  "archived": _m2.get("archived_path", "")})
            except Exception:
                pass
            if not _already:
                fails.append({"task_id": tid, "error": str(res.get("summary") or raw)[:200]})
    summary = f"已归档 {ok_n}/{len(ids)} 个任务，待确认列表已同步更新"
    if fails:
        summary += "；失败: " + "; ".join(f"{x['task_id']}({x['error'][:60]})" for x in fails[:5])
    return _ok({"ok": not fails, "summary": summary, "items": items, "failed": fails})


_MUTATING_TOOLS = {"edit_file", "write_file", "create_file", "replace_text",
                   "append_file", "delete_file", "rename_file"}


def _diag(msg: str) -> None:
    try:
        os.makedirs(_TOOL_LOGS, exist_ok=True)
        with open(os.path.join(_TOOL_LOGS, "dispatch.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def dispatch(name: str, params: Dict[str, Any], work_root: Optional[str] = None) -> Optional[str]:
    """按工具名分发；非本模块工具返回 None（但写类工具会先存快照）。

    work_root（T-207）: 回合级项目快照根目录；传入则本线程内 base 工具的 _work_root()
    一律以它为准（不再读全局 CURRENT_PROJECT），调用结束恢复原值。
    """
    if work_root is None:
        return _dispatch_with_snapshot(name, params)
    _prev_ov = getattr(_WORK_ROOT_TLS, "override", None)
    _WORK_ROOT_TLS.override = work_root
    try:
        return _dispatch_with_snapshot(name, params)
    finally:
        _WORK_ROOT_TLS.override = _prev_ov


def _dispatch_with_snapshot(name: str, params: Dict[str, Any]) -> Optional[str]:
    p = params or {}
    if name in TOOL_NAMES:
        _diag(f"ENTER {name} params={json.dumps(p, ensure_ascii=False)[:300]}")
    # 写类工具：执行前保存基线，供 verify_edit 对比
    if name in _MUTATING_TOOLS:
        try:
            _pth = (p.get("file_name") or p.get("path") or p.get("file")
                    or p.get("old_path") or p.get("source") or "")
            if _pth and name != "rename_file":
                snapshot_before(str(_pth))
                try:
                    import backup_service as _bs
                    _abs = _pth if os.path.isabs(str(_pth)) else os.path.join(_work_root(), str(_pth))
                    _bs.snapshot(_abs, source=name)
                    _bs.schedule_git_commit(_work_root(), f"[AI-GZT] {name}")
                except Exception:
                    pass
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
                                 str(g("max_lines", default="150")),
                                 str(g("section", default="")),
                                 str(g("old", "old_text", "needle", default="")))
        if name == "task_open":
            return task_open(str(g("goal", default="")), str(g("done_when", "done", default="")),
                             str(g("scope", "boundary", default="")), str(g("owner", default="")),
                             str(g("task_id", "task", default="")))
        if name == "task_append":
            return task_append(str(g("task_id", "task", default="")), str(g("text", "content", default="")),
                               str(g("role", default="")))
        if name == "task_read":
            return task_read(str(g("task_id", "task", default="")), str(g("limit", default="5")))
        if name == "task_state":
            return task_state(str(g("task_id", "task", default="")), str(g("state", default="")))
        if name == "task_claim":
            return task_claim(str(g("task_id", "task", default="")), str(g("role", default="")))
        if name == "task_release":
            return task_release(str(g("task_id", "task", default="")), str(g("role", default="")))
        if name == "task_list":
            return task_list(str(g("state", default="")))
        if name == "task_close":
            return task_close(str(g("task_id", "task", default="")))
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
        if name == "task_archive":
            return task_archive(str(g("task_ids", "task_id", "task", default="")),
                                str(g("task_id", "task", default="")))
        if name == "backup_list":
            return backup_list(str(g("keyword", default="")), str(g("limit", default="20")))
        if name == "backup_restore":
            return backup_restore(str(g("entry_id", "id", default="")),
                                  str(g("dry_run", default="")))
        if name in ("log_tail", "task_state_list", "task_state_get", "scheduler_status", "system_health"):
            import debug_tools as _dbg
            return _dbg.dispatch(name, p)
        if name == "digest_append":
            return digest_append(str(g("path", "file")), str(g("text", "content")),
                                 str(g("dedupe", default="1")))
    except Exception as e:
        return f"❌ 工具 {name} 执行异常: {e}"
    return None
