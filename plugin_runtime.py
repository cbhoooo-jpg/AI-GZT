# -*- coding: utf-8 -*-
"""插件运行时适配器：native-python 走子进程（stdin/stdout JSON）；cli/exe 同样子进程通信。

【FIX-PLUGIN-SUBPROC-001】native-python 从「同进程 import + run()」改为子进程：
- 插件崩溃/退出/死循环不再连累工作台主进程（有超时与 kill）
- 有依赖环境的插件用 plugin_envs 里那把 python，没有的用系统 python
"""
import json
import os
import shlex
import subprocess
import sys
from typing import Any, Dict

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# 子进程入口 bootstrap：从 stdin 读一份 JSON 请求，按 entry 加载插件、注入 config、调 run(params)，
# 最后把结果以一行 JSON 写到「原始 stdout」。插件自己的 print 会被重定向到 stderr，
# 保证 stdout 只有协议数据（主进程只解析它）。
_NATIVE_BOOTSTRAP = r'''
import json, sys, os, importlib.util
_out = sys.stdout
sys.stdout = sys.stderr
try:
    req = json.loads(sys.stdin.read() or "{}")
    plugin_path = req.get("entry_path") or ""
    config = req.get("config") or {}
    params = req.get("params") or {}
    name = req.get("module_name") or "plugin_module"
    d = os.path.dirname(plugin_path)
    if d and d not in sys.path:
        sys.path.insert(0, d)
    spec = importlib.util.spec_from_file_location(name, plugin_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    mod.plugin_config = config
    if not hasattr(mod, "run"):
        raise RuntimeError("插件未实现 run(params)")
    result = mod.run(params)
    _out.write(json.dumps({"ok": True, "result": str(result)}, ensure_ascii=False))
except Exception as e:
    try:
        _out.write(json.dumps({"ok": False,
                               "error": "%s: %s" % (type(e).__name__, str(e))},
                              ensure_ascii=False))
    except Exception:
        _out.write('{"ok": false, "error": "bootstrap output failed"}')
finally:
    try:
        _out.flush()
    except Exception:
        pass
'''


def _plugin_dir(plugin_id: str) -> str:
    from tool_template_manager import tool_template_manager as ttm
    return os.path.join(ttm.PLUGIN_DIR, plugin_id)


def execute_cli_ex(plugin_id: str, params: Dict[str, Any]) -> tuple:
    """执行 runtime=cli/exe 插件:stdin JSON 参数，stdout 作为结果。

    【FIX-PLUGIN-OKFLAG-001】返回 (ok, text)，调用方不用猜「❌」前缀。
    """
    from tool_template_manager import tool_template_manager as ttm
    cfg = ttm.get_plugin_config(plugin_id)
    if not cfg:
        return False, f"❌ 插件不存在:{plugin_id}"
    if not ttm.is_enabled(plugin_id):
        return False, f"❌ 插件已禁用:{cfg.get('name', plugin_id)}"
    runtime = str(cfg.get("runtime") or "python").lower()
    if runtime not in ("cli", "exe", "python-venv"):
        return False, f"❌ 插件运行时不是 CLI:{runtime}"
    command = cfg.get("command") or cfg.get("entry") or ""
    if not command:
        return False, "❌ CLI 插件缺少 command/entry"
    if isinstance(command, str):
        command = shlex.split(command, posix=False)
    args = cfg.get("args") or cfg.get("arguments") or []
    if isinstance(args, str):
        args = shlex.split(args, posix=False)
    argv = list(command) + [str(x) for x in args]
    cwd = cfg.get("cwd") or _plugin_dir(plugin_id)
    if not os.path.isabs(cwd):
        cwd = os.path.join(_plugin_dir(plugin_id), cwd)
    env = os.environ.copy()
    for k, v in (cfg.get("env") or {}).items():
        env[str(k)] = str(v)
    try:
        timeout = int(cfg.get("timeout") or 120)
    except Exception:
        timeout = 120
    try:
        r = subprocess.run(
            argv, input=json.dumps(params or {}, ensure_ascii=False),
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, cwd=cwd if os.path.isdir(cwd) else None,
            env=env, timeout=timeout, shell=False,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        return False, f"❌ CLI 插件执行失败:{e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return False, f"❌ CLI 插件退出码 {r.returncode}: {(err or out)[:2000]}"
    return True, (out or err or "(CLI 插件无输出)")


def execute_cli(plugin_id: str, params: Dict[str, Any]) -> str:
    """兼容包装:老调用方只要字符串。"""
    _ok, _txt = execute_cli_ex(plugin_id, params)
    return _txt


def resolve_python(plugin_id: str) -> tuple:
    """【FIX-PLUGIN-SUBPROC-001】插件解释器选择：插件环境 → 系统 python → 报错。
    返回 (python_path, note)。python_path 为空表示找不到可用解释器。
    """
    try:
        import plugin_envs as _pe
        ed = _pe.env_for_plugin(plugin_id)
        if ed:
            py = _pe.env_python(ed)
            if os.path.isfile(py):
                return py, f"插件环境 {os.path.basename(ed)}"
            note = f"插件环境 {ed} 内缺解释器，回退系统 python"
        else:
            note = "无依赖环境，用系统 python"
        py2 = _pe.find_base_python()
        if py2 and os.path.isfile(py2):
            return py2, note
        return "", ("未找到可用 Python：插件无依赖环境且系统 Python 未找到；"
                    "请安装系统 Python 或设置环境变量 AIGZT_PLUGIN_PYTHON 指向 python.exe")
    except Exception as e:
        return "", f"解释器解析失败: {e}"


def execute_native_ex(plugin_id: str, params: Dict[str, Any]) -> tuple:
    """【FIX-PLUGIN-SUBPROC-001】执行 runtime=native-python 插件（子进程）。
    协议：stdin 传 {entry_path, config, params, module_name} 的 JSON；
    子进程 stdout 返回一行 JSON：{ok:true, result} 或 {ok:false, error}。
    插件自身 print 被 bootstrap 重定向到 stderr，不污染协议输出。

    【FIX-PLUGIN-OKFLAG-001】返回 (ok: bool, text: str)。
    旧实现只返回字符串，调用方只能靠「以 ❌ 开头」判失败 —— 插件自身返回
    以 ❌ 开头的结果（如 video_editor 的失败回执）会被误判成「插件执行失败」。
    现在由本函数显式给出 ok，调用方不要再按文本前缀猜。
    """
    from tool_template_manager import tool_template_manager as ttm
    cfg = ttm.get_plugin_config(plugin_id)
    if not cfg:
        return False, f"❌ 插件不存在:{plugin_id}"
    if not ttm.is_enabled(plugin_id):
        return False, f"❌ 插件已禁用:{cfg.get('name', plugin_id)}"
    entry = str(cfg.get("entry") or "")
    if not entry:
        return False, "❌ 插件缺少 entry"
    entry_path = os.path.join(_plugin_dir(plugin_id), entry)
    if not os.path.isfile(entry_path):
        return False, f"❌ 插件入口文件不存在:{entry}"
    py, _note = resolve_python(plugin_id)
    if not py:
        return False, f"❌ {_note}"
    try:
        timeout = int(cfg.get("timeout") or 120)
    except Exception:
        timeout = 120
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    for k, v in (cfg.get("env") or {}).items():
        env[str(k)] = str(v)
    # 【FIX-PLUGIN-HOSTPATH-001】宿主模块路径加入子进程 PYTHONPATH:
    # 插件原先靠主进程 sys.path 才能 import tools.* / media_reader 等宿主模块，
    # 子进程化后 cwd 是插件目录，宿主模块不在搜索路径 -> ModuleNotFoundError。
    # 源码态:项目根；frozen 态:exe 同级 _internal（ttm._BASE_DIR 两态统一定义）。
    _host_dir = str(getattr(ttm, "_BASE_DIR", "") or "")
    if _host_dir and os.path.isdir(_host_dir):
        _prev_pp = env.get("PYTHONPATH") or ""
        env["PYTHONPATH"] = _host_dir + (os.pathsep + _prev_pp if _prev_pp else "")
    req = {
        "entry_path": entry_path,
        "config": cfg.get("merged_config") or {},
        "params": params or {},
        "module_name": f"plugin_{plugin_id}",
    }
    try:
        r = subprocess.run(
            [py, "-c", _NATIVE_BOOTSTRAP],
            input=json.dumps(req, ensure_ascii=False),
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, cwd=_plugin_dir(plugin_id),
            env=env, timeout=timeout, shell=False,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return False, f"❌ 插件执行超时（{timeout}s，子进程已终止）:{plugin_id}"
    except Exception as e:
        return False, f"❌ 插件子进程启动失败:{e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    payload = None
    if out:
        for line in reversed(out.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                payload = json.loads(line)
                break
            except Exception:
                continue
    if payload is None:
        return (False, f"❌ 插件子进程异常退出（退出码 {r.returncode}，未返回协议结果）:"
                f"{(err or out)[:1500] or '无输出'}")
    if not payload.get("ok"):
        return False, f"❌ 插件执行异常:{payload.get('error') or '未知错误'}"
    return True, str(payload.get("result", ""))


def execute_native(plugin_id: str, params: Dict[str, Any]) -> str:
    """兼容包装:老调用方只要字符串。
    【FIX-PLUGIN-OKFLAG-001】新代码请用 execute_native_ex 拿 (ok, text)，
    不要再按文本是否以 ❌ 开头判断成败。"""
    _ok, _txt = execute_native_ex(plugin_id, params)
    return _txt
