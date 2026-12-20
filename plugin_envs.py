# -*- coding: utf-8 -*-
"""插件依赖环境池（阶段 2）。

- 插件在 plugin.json 的 `requires` 字段声明 pip 依赖（字符串列表，如 ["requests>=2.31"]）
- `requires` 为空 → 纯标准库插件，不建环境
- 需要环境的插件按「依赖集合指纹」复用已有环境；无匹配才新建 `plugin_envs/env_NNN`
- 注册表 `plugin_envs/envs.json` 记录 env → 依赖 / 归属插件 / 基础解释器
- 卸载插件时释放归属；无人使用的环境连目录一并清理

打包态限制（已实测，2026-12-18）:
  PyInstaller 产物 `_internal` 内无 python.exe，`sys.executable` 是工作台 exe。
  在 frozen 进程里调 venv.EnvBuilder 会把 exe 当作基础解释器，建出来的
  `Scripts/python.exe` 只是工作台副本，跑不了 Python。因此 frozen 态必须
  借助外部系统 Python 建环境并安装依赖；找不到就明确报错，不静默建坏环境。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _ttm_cls():
    from tool_template_manager import ToolTemplateManager
    return ToolTemplateManager


def env_root() -> str:
    return os.path.join(_ttm_cls().USER_DATA_DIR, "plugin_envs")


def registry_path() -> str:
    return os.path.join(env_root(), "envs.json")


# ---------- 注册表 ----------

def _load_registry() -> dict:
    try:
        p = registry_path()
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("envs"), dict):
                return d
    except Exception:
        pass
    return {"version": 1, "envs": {}}


def _save_registry(d: dict) -> None:
    try:
        os.makedirs(env_root(), exist_ok=True)
        with open(registry_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------- 清单 ----------

def read_requires(cfg: dict) -> list:
    """读 plugin.json 的 requires。兼容 list / 逗号串 / dependencies 别名。"""
    if not isinstance(cfg, dict):
        return []
    raw = cfg.get("requires", cfg.get("dependencies"))
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.replace("\n", ",").split(",")]
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for x in raw:
        s = str(x or "").strip()
        if s:
            out.append(s)
    return out


def req_key(reqs) -> str:
    norm = sorted({str(x).strip().lower().replace(" ", "") for x in reqs if str(x).strip()})
    return hashlib.sha1("|".join(norm).encode("utf-8")).hexdigest()[:12]


# ---------- 解释器 ----------

def _is_same_as_exe(path: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(sys.executable))
    except Exception:
        return False


def find_base_python() -> str:
    """找可用于创建 venv 的真实 Python。frozen 态 sys.executable 是 exe，不可用。"""
    env_py = str(os.environ.get("AIGZT_PLUGIN_PYTHON") or "").strip()
    if env_py and os.path.isfile(env_py):
        return env_py
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen and os.path.isfile(sys.executable):
        return sys.executable
    # frozen: 先试 _base_executable（若确实不是 exe 本体）
    be = getattr(sys, "_base_executable", None)
    if be and os.path.isfile(be) and not _is_same_as_exe(be):
        return be
    for name in ("python", "python3", "py"):
        w = shutil.which(name)
        if w and os.path.isfile(w) and not _is_same_as_exe(w):
            return w
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "")
        pdir = os.path.join(base, "Programs", "Python")
        if os.path.isdir(pdir):
            for n in sorted(os.listdir(pdir), reverse=True):
                cand = os.path.join(pdir, n, "python.exe")
                if os.path.isfile(cand):
                    return cand
    return ""


def env_python(env_dir: str) -> str:
    if os.name == "nt":
        return os.path.join(env_dir, "Scripts", "python.exe")
    return os.path.join(env_dir, "bin", "python")


# ---------- 环境 ----------

def _next_env_name(reg: dict) -> str:
    n, names = 1, set(reg.get("envs", {}).keys())
    while True:
        cand = f"env_{n:03d}"
        if cand not in names and not os.path.isdir(os.path.join(env_root(), cand)):
            return cand
        n += 1


def _create_env(env_dir: str, reqs) -> tuple:
    """返回 (ok, msg)。建 venv 并安装依赖。"""
    base = find_base_python()
    if not base:
        return False, ("未找到可用的基础 Python:打包态无内嵌解释器，"
                       "请安装系统 Python 或设置环境变量 AIGZT_PLUGIN_PYTHON 指向 python.exe")
    r = subprocess.run([base, "-m", "venv", env_dir], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300,
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        return False, f"创建 venv 失败: {((r.stderr or r.stdout) or '')[-400:]}"
    py = env_python(env_dir)
    if not os.path.isfile(py):
        return False, f"创建 venv 失败: 未生成解释器 {py}"
    if reqs:
        r2 = subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", *reqs],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600,
                            creationflags=CREATE_NO_WINDOW)
        if r2.returncode != 0:
            return False, f"安装依赖失败: {((r2.stderr or r2.stdout) or '')[-400:]}"
    return True, ""


def _detach_from_other_envs(reg: dict, pid: str, keep_name: str) -> list:
    """【FIX-ENV-OWNER-001】把插件绑定到 keep_name 环境，并从其它环境解绑。
    解绑后无人使用的环境连目录一起清理；返回被清理的环境名列表。
    背景:依赖变更后新建环境时，旧环境里仍挂着该插件（一个插件挂多个环境），
    旧环境会一直残留，直到卸载才释放。
    """
    removed = []
    envs = reg.get("envs") or {}
    for name in list(envs.keys()):
        if name == keep_name:
            continue
        meta = envs[name]
        before = list(meta.get("plugins") or [])
        owners = [x for x in before if x != pid]
        if owners == before:
            continue
        meta["plugins"] = owners
        if not owners:
            shutil.rmtree(os.path.join(env_root(), name), ignore_errors=True)
            envs.pop(name, None)
            removed.append(name)
    tgt = envs.get(keep_name)
    if tgt is not None:
        owners = list(tgt.get("plugins") or [])
        if pid not in owners:
            owners.append(pid)
        tgt["plugins"] = owners
    return removed


def ensure_env(plugin_id: str, cfg: dict) -> dict:
    """确保插件有可用依赖环境。返回 {ok, env, reused, msg}。

    requires 为空 → 不建环境（纯标准库插件）。
    """
    pid = str(plugin_id or "").strip()
    reqs = read_requires(cfg)
    if not reqs:
        return {"ok": True, "env": "", "reused": False, "msg": "纯标准库插件，无需环境"}
    key = req_key(reqs)
    reg = _load_registry()
    # 1. 复用:同指纹且目录仍在
    for name, meta in (reg.get("envs") or {}).items():
        if meta.get("key") == key:
            ed = os.path.join(env_root(), name)
            if os.path.isdir(ed):
                # 【FIX-ENV-OWNER-001】同指纹命中即独占:把该插件从其它环境解绑（顺带清理空环境）
                _removed = _detach_from_other_envs(reg, pid, name)
                _save_registry(reg)
                _tail = (f"，已从旧环境解绑并清理:{','.join(_removed)}" if _removed else "")
                return {"ok": True, "env": ed, "reused": True,
                        "msg": f"复用已有环境 {name}{_tail}"}
    # 2. 新建
    os.makedirs(env_root(), exist_ok=True)
    name = _next_env_name(reg)
    ed = os.path.join(env_root(), name)
    ok, msg = _create_env(ed, reqs)
    if not ok:
        shutil.rmtree(ed, ignore_errors=True)
        return {"ok": False, "env": "", "reused": False, "msg": msg}
    reg.setdefault("envs", {})[name] = {
        "key": key,
        "requires": list(reqs),
        "plugins": [pid],
        "python": env_python(ed),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    # 【FIX-ENV-OWNER-001】依赖变更后新建环境:旧环境里该插件的归属必须解除，
    # 否则一个插件挂两个环境，旧环境永远残留（envs.json 里 env_001 与 env_002 都有它）。
    _removed = _detach_from_other_envs(reg, pid, name)
    _save_registry(reg)
    _tail = (f"，已清理旧环境:{','.join(_removed)}" if _removed else "")
    return {"ok": True, "env": ed, "reused": False, "msg": f"新建环境 {name}{_tail}"}


def release_env(plugin_id: str) -> str:
    """插件卸载时释放归属；环境无人使用则删除目录与注册项。"""
    pid = str(plugin_id or "").strip()
    if not pid:
        return ""
    reg = _load_registry()
    removed = []
    for name in list((reg.get("envs") or {}).keys()):
        meta = reg["envs"][name]
        owners = [x for x in (meta.get("plugins") or []) if x != pid]
        meta["plugins"] = owners
        if not owners:
            shutil.rmtree(os.path.join(env_root(), name), ignore_errors=True)
            reg["envs"].pop(name, None)
            removed.append(name)
    _save_registry(reg)
    return f"已释放插件 {pid} 的环境归属" + (f"，清理空环境: {','.join(removed)}" if removed else "")


def env_for_plugin(plugin_id: str) -> str:
    """查插件当前绑定的环境目录（没有则空串）。"""
    reg = _load_registry()
    for name, meta in (reg.get("envs") or {}).items():
        if plugin_id in (meta.get("plugins") or []):
            return os.path.join(env_root(), name)
    return ""


def env_info(plugin_id: str) -> dict:
    """【FIX-PLUGIN-ENVFIELD-001】只读：插件绑定的环境名与依赖数（供 /api/plugin/list 悬停提示）。
    无环境（纯标准库插件/尚未创建）返回 {"env_name": "", "env_req_count": 0, "requires": []}。"""
    pid = str(plugin_id or "").strip()
    if not pid:
        return {"env_name": "", "env_req_count": 0, "requires": []}
    reg = _load_registry()
    for name, meta in (reg.get("envs") or {}).items():
        if pid in (meta.get("plugins") or []):
            reqs = [str(x) for x in (meta.get("requires") or [])]
            return {"env_name": name, "env_req_count": len(reqs), "requires": reqs}
    return {"env_name": "", "env_req_count": 0, "requires": []}


def list_envs_detail() -> dict:
    """【FIX-PLUGIN-ENVFIELD-001】只读：环境池明细（供 /api/plugin/envs 与前端悬停提示）。"""
    reg = _load_registry()
    root = env_root()
    items = []
    for name, meta in (reg.get("envs") or {}).items():
        reqs = [str(x) for x in (meta.get("requires") or [])]
        ed = os.path.join(root, name)
        items.append({
            "env_name": name,
            "requires": reqs,
            "req_count": len(reqs),
            "plugins": [str(x) for x in (meta.get("plugins") or [])],
            "python": str(meta.get("python") or ""),
            "created_at": str(meta.get("created_at") or ""),
            "exists": os.path.isdir(ed),
        })
    return {"root": root, "envs": items}


def list_envs() -> str:
    reg = _load_registry()
    envs = reg.get("envs") or {}
    if not envs:
        return "插件环境池:空"
    lines = [f"插件环境池（根 {env_root()}）:"]
    for name, meta in envs.items():
        lines.append(f"- {name} | 插件:{','.join(meta.get('plugins') or []) or '-'} | "
                     f"依赖:{','.join(meta.get('requires') or [])}")
    return "\n".join(lines)
