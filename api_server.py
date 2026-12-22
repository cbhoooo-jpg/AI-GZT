# -*- coding: utf-8 -*- 
"""
API服务层 V1.0
功能特性：
1. 完全兼容OpenAI标准接口，支持第三方工作台零修改对接
2. 全量内部管理接口，覆盖文件、配置、功能操作
3. 子线程启动，不阻塞主程序运行
4. 端口自动顺延，本地访问限制，安全可靠
"""
import os
import sys
import mimetypes
import sys
# 【T-173】防止 GBK 控制台启动日志打印中文时抛 UnicodeEncodeError（只放松输出错误处理，不改业务逻辑）
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass
import json
import socket
import threading
import asyncio
import time
import random
import base64
import uuid
from typing import List, Optional, Dict, Any
from collections import deque
from fastapi import FastAPI, HTTPException, Request, File, UploadFile, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse, HTMLResponse
from sse_starlette import EventSourceResponse
from fastapi.middleware.cors import CORSMiddleware
# 【SEC-01】Host 头校验中间件:阻断 DNS rebinding 与跨机访问（2026-12 安全收口）
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, field_validator
import uvicorn
import re
import platform
import loop_guard as _loop_guard
# 【B1】任务单协议（顶层导入:PyInstaller 静态分析才能收集到；缺失时降级为 None）
try:
    import task_card
except Exception:  # 打包裁剪/单文件调试环境
    task_card = None
# 【FIX-SSE-KEEPALIVE-002】uvicorn 的 H11Protocol.timeout_keep_alive_handler 无「响应是否完成」判断:
# keep-alive 空闲定时器若在 SSE 长响应期间触发（此时 h11 处于 SEND_BODY），会向状态机发 ConnectionClosed，
# h11 直接抛 LocalProtocolError 刷屏；更严重的是随后的 transport.close() 会切断正在下发的 SSE。
# 实测 0.24.0 与 0.29.0 该 handler 代码逐字相同（均无判断），故不通过升级依赖解决，改为此处打补丁:
# 检测到「响应未完成 / h11 仍在发响应」时放弃本次空闲超时判断（不发关闭事件、也不关传输层），
# 其余情况保持 uvicorn 原逻辑（发 ConnectionClosed + 关传输层），行为不变。
try:
    import h11

    def _patched_timeout_keep_alive_handler(self):
        """替换 H11Protocol.timeout_keep_alive_handler，规避 SSE 长响应期间的空闲定时器抢跑。"""
        try:
            if self.transport.is_closing():
                return
            _conn = getattr(self, "conn", None)
            _our_state = getattr(_conn, "our_state", None)
            _cycle = getattr(self, "cycle", None)
            # 正在发送响应头/响应体，或该 cycle 明确未完成 → 属于 SSE 等长响应，跳过本次超时处理
            if _our_state in (h11.SEND_BODY, h11.SEND_RESPONSE) or (
                _cycle is not None and not getattr(_cycle, "response_complete", False)
            ):
                return
            _conn.send(h11.ConnectionClosed())
            self.transport.close()
        except Exception:
            # 兜底:任何异常都只做安全关闭，绝不让异常冒泡成 CMD 刷屏
            try:
                self.transport.close()
            except Exception:
                pass

    from uvicorn.protocols.http.h11_impl import H11Protocol
    H11Protocol.timeout_keep_alive_handler = _patched_timeout_keep_alive_handler
    print("[OK] [FIX-SSE-KEEPALIVE-002] uvicorn H11Protocol keep-alive 定时器补丁已生效")
except Exception as _kp_err:
    print(f"[WARN] [FIX-SSE-KEEPALIVE-002] keep-alive 补丁未生效（不影响主流程）: {type(_kp_err).__name__}: {_kp_err}")
from pypinyin import pinyin, Style
# 文件扫描噪音过滤统一配置（虚拟环境/打包产物/.git/缓存目录等），所有扫盘链路复用同一黑名单
import file_filter_config
# 项目信息隔离管理模块:用户在文件仓库右键"加入项目信息隔离"后，
# 被隔离路径及其全部子孙不再进入 AI 上下文/项目手册第二三章/RAG索引，根治运行期临时文件导致的信息膨胀
import isolation_manager
# 启动即把磁盘上的隔离清单注入统一过滤模块（内存态），
# 保证所有扫盘链路（AI上下文注入/项目手册同步/RAG索引）在首次调用前即已生效
try:
    isolation_manager.refresh_injection()
except Exception as _iso_err:
    print(f"[WARN] 项目信息隔离清单启动注入失败:{_iso_err}")
# 长命令后台任务机制 P0:进程树命令执行器（根治Windows下subprocess.run超时只杀cmd.exe、
# 孙进程持管道导致communicate永久阻塞，以及pause/set /p无控制台输入挂死）
import command_runner

# 全局配置，基于当前脚本路径生成绝对路径，避免工作目录错误导致找不到资源
# 长命令后台任务机制 P1:后台任务管理器（超时不杀转后台、完成跨轮回灌、query/cancel）
import background_task_manager
# 兼容PyInstaller打包环境:打包后静态资源从_internal读取，用户配置统一存在exe同级目录（升级不丢失、多模块读写一致）
import sys as _sys
if getattr(_sys, 'frozen', False):
    # PyInstaller打包环境:静态资源文件（HTML/插件/模板等）从_internal目录读取
    _exe_dir = os.path.dirname(_sys.executable)
    _internal_dir = os.path.join(_exe_dir, "_internal")
    BASE_DIR = _internal_dir if os.path.exists(_internal_dir) else _exe_dir
    # 文档类文件优先查找exe同级目录，找不到自动fallback到_internal目录（兼容PyInstaller默认打包位置）
    if os.path.exists(os.path.join(_exe_dir, "AI_GZT_User_Guide.md")) or os.path.exists(os.path.join(_exe_dir, "THIRD_PARTY_LICENSES.md")):
        DOCS_DIR = _exe_dir
    else:
        DOCS_DIR = _internal_dir
    # 用户配置文件统一存在exe同级目录，和main.py启动时读取路径完全一致，避免配置不同步
    CONFIG_PATH = os.path.join(_exe_dir, "config.json")
    # 首次启动自动复制默认配置到exe目录:如果exe目录没有config.json，从_internal复制默认配置
    if not os.path.exists(CONFIG_PATH):
        import shutil
        _internal_default_config = os.path.join(_internal_dir, "config.json")
        if os.path.exists(_internal_default_config):
            shutil.copy2(_internal_default_config, CONFIG_PATH)
else:
    # 开发环境:使用脚本所在目录
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DOCS_DIR = BASE_DIR
    CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# 9 槽位模型配置统一落位:与 config.json 同目录（开发环境=项目根，打包后=exe 同级），
# 复用 CONFIG_PATH 已解析好的目录，避免打包环境下两处路径口径分叉
MODELS_CONFIG_PATH = os.path.join(os.path.dirname(CONFIG_PATH), "models_config.json")


# CONFIG-WRITE-FAIL-001 B+: 按规范化路径分锁，串行化同一路径的并发 os.replace，
# 不同路径各自独立锁、互不阻塞（会话历史 debounce / 日志 compact 等 PERF-FIX-002 成果不受影响）。
# 约束:① 锁 key 用 normcase(abspath) 规范化，防相对/绝对混用导致锁失效；
#       ② 只缓存最终目标路径，不缓存 tmp 路径（防 dict 无限增长）；
#       ③ 本函数必须是叶子锁——持锁期间只做文件 IO，不调用任何会拿锁的函数。
#       ④ 锁顺序单向:外层锁（_CHAT_HISTORY_WRITE_LOCK 等）→ 本锁，禁止反向。
_ATOMIC_WRITE_LOCKS: Dict[str, threading.Lock] = {}
_ATOMIC_WRITE_LOCKS_GUARD = threading.Lock()


def _get_atomic_write_lock(path: str) -> threading.Lock:
    """获取指定目标路径的专属写锁（不存在则创建），调用方须在持锁期间只做文件 IO。"""
    _key = os.path.normcase(os.path.abspath(path))
    with _ATOMIC_WRITE_LOCKS_GUARD:
        _lk = _ATOMIC_WRITE_LOCKS.get(_key)
        if _lk is None:
            _lk = threading.Lock()
            _ATOMIC_WRITE_LOCKS[_key] = _lk
        return _lk


def _atomic_write_json(path: str, data, indent: int = 4, do_fsync: bool = True):
    """原子写入JSON文件:先写同目录临时文件再os.replace替换，避免写入过程中崩溃/断电导致原文件被截断为空

    PERF-FIX-002 P1-1:新增 do_fsync 开关，默认 True 保持原有掉电一致性（config/models 等关键文件零回归）；
    会话历史等非关键数据可传 False，跳过 50~300ms 的磁盘同步，单次写盘降到 <5ms。

    CONFIG-WRITE-FAIL-001 B+:整段写入按目标路径加锁，同一路径并发写串行、不同路径并行；
    锁 key 用 normcase(abspath) 规范化，相对/绝对路径混用也不会拿错锁。
    """
    # CONFIG-WRITE-FAIL-001 B+: 先取该路径专属锁，保证同一目标的 open→replace 全程串行，
    # 消除 Windows 下 os.replace 对同一目标路径并发替换的 WinError 5（拒绝访问）。
    _lk = _get_atomic_write_lock(path)
    with _lk:
        # CONFIG-WRITE-FAIL-001 B: tmp 名加 pid+uuid 唯一后缀，消除并发撞车；
        # finally 清理，异常退出不留孤儿 tmp。
        tmp_path = f"{path}.{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=indent)
                f.flush()
                if do_fsync:
                    os.fsync(f.fileno())
            os.replace(tmp_path, path)
        finally:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError as _e:
                _exc_trace("tmp_file_remove", _e)


DEFAULT_PORT = 8000
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

def get_default_repository_path() -> str:
    """获取默认仓库路径
    Windows版统一使用D盘根目录下的AI仓库文件夹（避免首次安装默认建到C盘用户文档目录、占用系统盘空间）；
    Mac/Linux无盘符概念，沿用当前用户文档目录下的AI仓库文件夹（该目录在任何系统下均存在）
    """
    if platform.system() == "Windows":
        # Windows安装版默认仓库固定到D盘根目录，路径统一使用/分隔符
        default_path = "D:/AI仓库文件夹"
    else:
        default_path = os.path.join(os.path.expanduser("~"), "Documents", "AI仓库文件夹")
    return os.path.normpath(default_path).replace("\\", "/")

# 全局仓库路径（动态从配置读取，支持自定义）
REPOSITORY_PATH = ""

# 全局最近N轮对话持久化文件，按项目隔离存储
# 该文件同时承担「次级 @主控 的内容落点」:由 append_main_context 追加，主控下轮 load_global_history 读取
def _history_file_for(project_name: str) -> str:
    """按项目名取对话记忆文件路径（不依赖 CURRENT_PROJECT）。"""
    safe = re.sub(r'[\\/*?:"<>|]', "_", str(project_name or "default"))
    safe = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", safe)
    return os.path.join(BASE_DIR, f"latest_chat_history_{safe}.json")


def _prune_memory_file(project_name: str, keep: int) -> int:
    """把项目记忆文件裁到最近 keep 条，返回裁剪后条数（失败返回 -1）。"""
    try:
        p = _history_file_for(project_name)
        if not os.path.exists(p):
            return -1
        hist = json.load(open(p, encoding="utf-8"))
        if not isinstance(hist, list):
            return -1
        if len(hist) > int(keep):
            hist = hist[-int(keep):]
            with open(p, "w", encoding="utf-8") as f:
                json.dump(hist, f, ensure_ascii=False, indent=2)
        return len(hist)
    except Exception as e:
        print(f"[Compactor] 记忆文件裁剪失败（不影响对话）: {e}")
        return -1


def get_project_history_file():
    """获取当前项目对应的历史存储文件路径（主控上下文 + 次级 @主控 通知共用）"""
    project_name = CURRENT_PROJECT.get("project_name", "default") if CURRENT_PROJECT else "default"
    # 处理项目名特殊字符，避免非法文件名
    safe_project_name = re.sub(r'[\\/*?:"<>|]', "_", project_name)
    safe_project_name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", project_name)
    return os.path.join(BASE_DIR, f"latest_chat_history_{safe_project_name}.json")

# 全局文件上传映射表路径
FILE_UPLOAD_MAP_PATH = os.path.join(BASE_DIR, "file_upload_map.json")
# 初始化上传映射表
if not os.path.exists(FILE_UPLOAD_MAP_PATH):
    with open(FILE_UPLOAD_MAP_PATH, "w", encoding="utf-8") as f:
        json.dump({}, f, ensure_ascii=False, indent=2)

# 【E-06】异常去静默第一批：清理类 except 的统一痕迹记录（不改原有处理逻辑与返回值）
def _exc_trace(tag: str, exc: BaseException) -> None:
    """清理类 except 的轻量 trace：输出到 stderr，自身绝不抛异常。"""
    try:
        sys.stderr.write(f"[E-06][{tag}] {type(exc).__name__}: {exc}\n")
    except Exception:
        return


# 【CFG-ALIGN-001】已废弃的顶层配置键（代码已移除；validate_config_diff 对齐时清理）
CONFIG_DEPRECATED_KEYS = (
    "max_chat_rounds",
    "model_repo_path", "default_local_model",
    "model_provider", "api_url", "model_name", "api_key",
    "timeout", "stream_output", "temperature", "lastCloudProvider",
)

# 【CFG-CTX-DEAD-001】context 下已废弃子键的清理前缀（只删废弃子键，保留在用键与 compaction 私有对象）
CONFIG_DEPRECATED_CONTEXT_PREFIXES = ("real_history_", "compact_")

def validate_config_diff(path: str = None) -> Dict:
    """【CFG-SINGLE-SOURCE-001 / CFG-ALIGN-001】config.json 与 default_config 的键对齐（可回写）。

    ① 缺失键补 _default_config 的默认值；② 废弃键（CONFIG_DEPRECATED_KEYS）清理；
    ③ 用户已有值一律原样保留、绝不覆盖；④ 未列入废弃的未知键保留并打印提示。
    返回 {"path", "missing", "extra", "removed", "changed", "ok"}。
    """
    _p = path or CONFIG_PATH
    out = {"path": _p, "missing": [], "extra": [], "removed": [], "changed": False, "ok": True}
    try:
        _default = _default_config()
        if not os.path.exists(_p):
            out["missing"] = sorted(_default.keys())
            out["ok"] = False
            print(f"[Config] 未找到配置文件 {_p}（首次启动将按默认配置生成）")
            return out
        with open(_p, "r", encoding="utf-8") as _f:
            _user = json.load(_f) or {}
        if not isinstance(_user, dict):
            out["ok"] = False
            print(f"[Config] {_p} 顶层不是对象，跳过差异校验")
            return out
        _dk, _uk = set(_default.keys()), set(_user.keys())
        out["missing"] = sorted(_dk - _uk)
        _changed = False
        for _k in out["missing"]:
            _user[_k] = _default[_k]
            _changed = True
        for _k in sorted(_uk - _dk):
            if _k in CONFIG_DEPRECATED_KEYS:
                _user.pop(_k, None)
                out["removed"].append(_k)
                _changed = True
            else:
                out["extra"].append(_k)
        # 【CFG-CTX-DEAD-001】清理 context 下的废弃子键（前缀匹配；保留在用键与 compaction 私有对象）
        _ctx_u = _user.get("context")
        if isinstance(_ctx_u, dict):
            for _ck in list(_ctx_u.keys()):
                if _ck.startswith(CONFIG_DEPRECATED_CONTEXT_PREFIXES):
                    _ctx_u.pop(_ck, None)
                    out["removed"].append("context." + _ck)
                    _changed = True
        if out["missing"]:
            print(f"[Config] config.json 补全缺失默认键({len(out['missing'])}):{', '.join(out['missing'])}")
        if out["removed"]:
            print(f"[Config] config.json 清理废弃键({len(out['removed'])}):{', '.join(out['removed'])}")
        if out["extra"]:
            print(f"[Config] config.json 存在未知键({len(out['extra'])}):{', '.join(out['extra'])}（保留，不影响运行）")
        if _changed:
            _atomic_write_json(_p, _user)
            out["changed"] = True
        out["ok"] = (set(_user.keys()) == _dk)
        if out["ok"]:
            print("[Config] config.json 与 default_config 顶层键一致")
        try:
            _ldir = os.path.join(BASE_DIR, "logs")
            os.makedirs(_ldir, exist_ok=True)
            with open(os.path.join(_ldir, "config_check.log"), "a", encoding="utf-8") as _lf:
                _lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} missing={out['missing']} "
                          f"extra={out['extra']} removed={out['removed']} changed={out['changed']}\n")
        except Exception as _e:
            _exc_trace("config_check_log", _e)
    except Exception as e:
        out["ok"] = False
        print(f"[Config] 配置对齐失败: {e}")
    return out


def _default_config() -> Dict:
    """【CFG-SINGLE-SOURCE-001】配置单一真源：默认配置只在此处定义一次。
    load_config() / validate_config_diff() / config.example.json 生成均以此为准。"""
    # 根据操作系统动态生成默认禁止路径，避免跨平台路径混用
    if platform.system() == "Windows":
        _default_forbidden_paths = [
            "C:/Windows", "C:/Program Files", "C:/Program Files (x86)", "C:/ProgramData"
        ]
    else:
        _default_forbidden_paths = [
            "/System", "/usr", "/bin", "/sbin", "/etc", "/var", "/root", "/private", "/Library"
        ]
    return {
        # 单模型时代的 model_provider/api_url/model_name/api_key/timeout/stream_output/temperature
        # 已全部迁入 models_config.json 的 9 槽位，此处不再保留（并由下方 deprecated 列表主动清理老配置回写）
        "download_path": os.path.join(os.path.expanduser("~"), "Downloads"),
        "max_parse_fail_count": 3, # 单个文件解析失败最多重试次数，超过后24小时内自动跳过
        "repository_path": get_default_repository_path(), # 默认仓库路径
        "rag_max_file_size_kb": 512,
        "rag_cpu_threads": 0,
        "forbidden_paths": _default_forbidden_paths, # 默认禁止路径列表，根据操作系统动态生成，用户可自由增删
        # 【SEC-01】服务监听与 Host 校验配置
        #   allow_lan=false（默认）:仅监听 127.0.0.1，局域网不可达；同时启用 Host 头白名单，阻断 DNS rebinding。
        #   allow_lan=true:改绑 0.0.0.0，供远程通道/跨机调试使用，属高风险操作，需用户自行开启。
        "server": {
            "allow_lan": False,
            "allowed_hosts": ["127.0.0.1", "localhost", "testserver"],
            # 【SEC-02】是否允许文件接口使用「仓库外绝对路径」。默认 False（只允许仓库内相对路径）。
            # 仅当确有"操作仓库外文件"的旧工作流时才改为 true，且建议同时收紧 forbidden_paths。
            "allow_outside_repo": False,
        },
        "show_debug_console": False, # 默认隐藏后端调试控制台，用户可在设置页手动开启
        "theme_primary_color": "#165DFF", # 界面主题主色（前端各页+Qt外壳统一生效，配置页可视化编辑）
        "theme_bg_page": "#F5F7FA", # 界面底色（页面框架底色，与主色独立设置，配置页可视化编辑）
        "theme_bg_card": "#FFFFFF", # 卡片底色（卡片/容器底色，与主色独立设置，配置页可视化编辑）
        # ===== AI思考模式开关（三个页面各自独立持久化，互不同步、互不覆盖）=====
        # show_think_mode       :主对话页（PageO0x2f.vue 的普通实例）
        # show_think_mode_float :悬浮窗（PageO0x2f.vue 的 ?mode=float 实例，与主对话页同文件、靠 isFloat 分流）
        # show_think_mode_dev   :次级开发页（1.vue）
        # 兜底策略:老用户 config.json 缺上述字段时，load_config 会自动补 True（等价改造前的"默认开启"行为，无感升级）
        "show_think_mode": True,
        "show_think_mode_float": True,
        "show_think_mode_dev": True,
        "system": {
            "project_root_absolute_path": BASE_DIR,
            "tos_endpoint": "https://tos-cn-beijing.volces.com",
            "tos_bucket": "",
            "tos_ak": "",
            "tos_sk": ""
        },
        # 工具输出截断/落盘/跨轮老化配置（P0-1/P0-5），用户config.json缺失时自动补全
        "tool_output": {
            "truncate_enabled": True,        # 总开关
            "head_chars": 54000,             # 头部保留字符数
            "tail_chars": 20000,              # 尾部保留字符数
            "trigger_chars": 100000,          # 超过此字符数才触发截断
            "save_to_disk": True,            # 完整结果是否落盘
            "output_dir_name": "tool_outputs", # 落盘目录名（打包时exe同级）
            "max_saved_files": 50,          # 落盘文件最多保留个数
            "exec_cmd_timeout": 60,          # exec_cmd秒数
            # 【CFG-LOG-TRUNC-001】日志类工具（exec_cmd/run_tests/get_project_tree/locate_symbol）截断阈值
"log_trigger_chars": 15000,       # 超过此字符数才触发截断
"log_head_chars": 8000,           # 头部保留字符数
"log_tail_chars": 3000,           # 尾部保留字符数
# 【CFG-MERGE-FILE-001】file_* 已并入通用 trigger_chars/head_chars/tail_chars，read_file 共用通用阈值
},
        # 【BG-WAKE-001】后台任务配置（超时转后台 / 结束唤醒主控）
        "bg_task": {
            "enabled": True,            # 超时命令是否自动提升为后台任务
            "wake_on_done": True,       # 后台任务结束时是否唤醒主控
            "wake_min_seconds": 0,      # 运行时长低于此秒数不唤醒（0=不限制）
        },
        # 【CFG-SINGLE-SOURCE-001】以下键程序实际读取、此前未进 default_config，现补为权威默认值
        "context": {
            "real_history": True,            # 最近N轮用真实消息（可缓存）
            "inject_project_files": False,   # 是否注入项目文件清单
            "ledger": True,                  # 是否启用消息账本（会话隔离）
            "ledger_max_chars": 400000,
            "context_window_tokens": 1000000,
            "show_timestamp_in_context": True,   # 旧历史注入时间戳（原向量记忆配置，已迁入 context）
            "recall_trigger_rounds": 2,          # 向量召回触发轮数（原向量记忆配置，已迁入 context）
        },
        "llm": {
            "stream_stall_sec": 180,         # 流式卡住检测阈值（秒）
        },
        "orchestrator": {
            "inject_order": "new",           # 提示词注入顺序 old/new（默认 new）
        },
        "rag_write_debounce_sec": 900,       # RAG 写入防抖秒数
        "plugin_market": {
            "enabled": True,
            # 该常量定义在本文件后段（~9130 行），此处用 globals 兜底，避免早期调用 NameError
            "manifest_url": (globals().get("DEFAULT_MARKET_MANIFEST_URL")
                             or "https://gitee.com/chen-bohan3000/ai-gzt-plugins/raw/main/market_manifest.json"),
        },
        "screenshot": {
            "dir": "",                        # 截图落盘目录（空=默认目录）
            "max_count": 50,                  # 最多保留张数
        },
        "web_search": {
            "provider": "",                   # 搜索提供方（空=默认）
            "api_key": "",
            "base_url": "",
        },
        "mcp_servers": [],                    # 旧版 MCP 服务存放地（已迁移至 mcp_servers.json）
    }


def load_config() -> Dict:
    default_config = _default_config()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_config = json.load(f)
            # CONFIG-WRITE-FAIL-001 A: 记录补全前的原始快照，用于脏检查
            try:
                _raw_before = json.dumps(user_config, ensure_ascii=False, sort_keys=True)
            except Exception:
                _raw_before = ""
            # 清理历史遗留的废弃配置项（本地模型相关，已全面切换云端）
            # 补充:单模型时代的模型字段已迁入 models_config.json 9 槽位，此处主动清理防止老 config.json 回写复活
            for deprecated_key in [
                "model_repo_path", "default_local_model",
                "model_provider", "api_url", "model_name", "api_key",
                "timeout", "stream_output", "temperature", "lastCloudProvider",
                "max_chat_rounds",
            ]:
                if deprecated_key in user_config:
                    del user_config[deprecated_key]
            # 【CFG-CTX-DEAD-001】context 下废弃子键（前缀匹配；保留在用键与 compaction 私有对象）
            if isinstance(user_config.get("context"), dict):
                for _ck in list(user_config["context"].keys()):
                    if _ck.startswith(CONFIG_DEPRECATED_CONTEXT_PREFIXES):
                        user_config["context"].pop(_ck, None)
            # 合并用户配置，缺失字段自动补全默认值
            for key, value in default_config.items():
                if key not in user_config:
                    user_config[key] = value
            # 首次启动/版本升级时自动补全缺失的默认禁止路径，不覆盖用户已有配置
            if "forbidden_paths" not in user_config:
                user_config["forbidden_paths"] = default_config["forbidden_paths"]
            # 配置项缺失或为空串时均自动补全默认仓库路径（Windows为D:/AI仓库文件夹），空串不处理会被解析为当前工作目录
            if not user_config.get("repository_path"):
                user_config["repository_path"] = default_config["repository_path"]
            # 自动保存补全后的配置（原子写入，避免崩溃/断电把配置文件截断为空）
            # CONFIG-WRITE-FAIL-001 A: 脏检查——只有真正补全了缺失字段才回写，
            # 避免"每次读配置都写一遍盘"（切页高频触发 → 固定 tmp 名撞车）。
            try:
                _raw_after = json.dumps(user_config, ensure_ascii=False, sort_keys=True)
            except Exception:
                _raw_after = ""
            if _raw_before != _raw_after:
                _atomic_write_json(CONFIG_PATH, user_config)
            return user_config
        except Exception as e:
            print(f"⚠️ 配置文件加载失败，使用默认配置:{str(e)}")
            return default_config
    # 配置文件不存在，创建默认配置（原子写入）
    _atomic_write_json(CONFIG_PATH, default_config)
    return default_config

def save_config(config: Dict):
    # 1. 主写入:EXE同级目录config.json（用户配置主文件，升级不丢失，原子写入防截断）
    _atomic_write_json(CONFIG_PATH, config)
    
    # 2. 同步写入:打包环境下同步写入_internal目录下的config.json，兼容旧模块读取路径
    if getattr(_sys, 'frozen', False):
        try:
            internal_config_path = os.path.join(_internal_dir, "config.json")
            _atomic_write_json(internal_config_path, config)
            print(f"[Config] 配置已同步写入_internal目录: {internal_config_path}")
        except Exception as e:
            # 同步写入_internal失败不影响主流程，仅打印日志
            print(f"[Config] 同步写入_internal配置失败（不影响主配置生效）: {str(e)}")
    
    # 配置更新后自动重新初始化仓库路径和白名单，支持热更新
    init_repository_path()
    init_whitelist_paths()
    
    # 同步更新备份模块的全局仓库路径，支持备份功能热更新
    from tools import file_editor_config
    file_editor_config.REPOSITORY_PATH = REPOSITORY_PATH
    # 同步更新智能编辑模块顶层导入的路径变量，解决from导入复制值不更新的问题
    import tools.intelligent_file_editor as intelligent_file_editor_module
    intelligent_file_editor_module.REPOSITORY_PATH = REPOSITORY_PATH


# ==================== 9 槽位模型配置模块（阶段 2 新增） ====================
# 用途:9 个模型槽位（模型1~模型9）的读写与密钥脱敏，字段与前端 9 个模型配置页一一对应。
# 设计要点:
#   1. 单一数据源:所有读写均走 MODELS_CONFIG_PATH（与 CONFIG_PATH 同级同规则）；
#   2. 自动补全:文件缺失自动生成 9 槽默认结构；已有文件缺槽自动补齐（用户零操作）；
#   3. 密钥脱敏:对外 list 接口返回脱敏值（保留前 4 位 + ****），内部 get 接口返回明文；
#   4. 空值不回写:save 时若密钥为空或脱敏形态，保留原值不覆盖（防止"只改温度丢密钥"）。

# 单个槽位字段定义（键名与前端 9 个配置页控件一一对应）
_MODEL_SLOT_FIELDS = {
    "display_name": "",       # 槽位别名（前端展示用）
    "api_url": "",            # API地址
    "model_name": "",         # 模型ID
    "api_key": "",            # API-keys（落盘明文，接口返回时脱敏）
    "timeout": 200,           # 请求超时（秒）
    "temperature": 0.5,       # 温度参数
    "max_tokens": 0,          # 单次输出上限（0=自动，调用时不发送该参数，自动使用模型上限）
    "max_reply_rounds": 20,   # 每轮回复次数上限（承接旧界面「回复上限」的循环次数语义）
    "reasoning_mode": "fallback_text",  # deepseek_native=原生tools+完整reasoning / fallback_text=文本工具协议不回放reasoning
    "context_window_tokens": 1000000,  # 该模型的上下文窗口（0=回退全局 context_window_tokens）
    "compact_threshold_ratio": 0.35,  # 上下文压缩阈值（占窗口比例）
    "compact_retain_ratio": 0.10,     # 压缩后保留比例
    "enabled_plugins": [],    # 已启用插件ID列表（空数组=全量注入，向后兼容）
    "enabled_tools": [],      # 已启用工具名（空数组=全部启用）
    "stream_output": True,    # 输出模式（流式开关）
    "persona_name": "",       # 人设名称
    "persona_prompt": "",     # 人设提示词
    "fixed_prompt_1": "",     # 固定提示1
    "fixed_prompt_2": "",     # 固定提示2
    "fixed_prompt_3": "",     # 固定提示3
}


def _default_model_slot(slot: int) -> Dict:
    """生成单个槽位的默认配置（每次新建对象，避免多槽位共享同一引用）"""
    item = {"slot": int(slot)}
    item.update(_MODEL_SLOT_FIELDS)
    # 默认压缩：主控/开发 35/10，其余次级与预设 25/6
    if int(slot) in (1, 2):
        item["compact_threshold_ratio"] = 0.35
        item["compact_retain_ratio"] = 0.10
    else:
        item["compact_threshold_ratio"] = 0.25
        item["compact_retain_ratio"] = 0.06
    return item


def _load_models_config() -> Dict:
    """读取 9 槽位模型配置:文件缺失/损坏自动重建，缺槽自动补齐后回写，保证始终 9 槽齐全"""
    raw: Dict[str, Any] = {}
    # 首次启动:exe 同级无 models_config.json 时，从 _internal 的脱敏模板复制生成（预置 9 槽位人设/固定提示，用户只需填 API Key）
    if not os.path.exists(MODELS_CONFIG_PATH) and getattr(_sys, 'frozen', False):
        try:
            import shutil
            _tpl = os.path.join(os.path.dirname(MODELS_CONFIG_PATH), "_internal", "models_config.example.json")
            if os.path.exists(_tpl):
                shutil.copy2(_tpl, MODELS_CONFIG_PATH)
                print(f"[api_server] 首次启动自动从模板生成 models_config.json: {MODELS_CONFIG_PATH}")
        except Exception as e:
            print(f"[api_server] 复制 models_config 模板失败（不影响空壳兜底）: {e}")
    if os.path.exists(MODELS_CONFIG_PATH):
        try:
            with open(MODELS_CONFIG_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f) or {}
        except Exception as e:
            print(f"⚠️ models_config.json 解析失败，将重建默认结构: {e}")
            raw = {}
    models = raw.get("models", [])
    if not isinstance(models, list):
        models = []
    # 按 slot 号建索引，保留用户已填内容
    by_slot: Dict[int, Dict] = {}
    for item in models:
        if isinstance(item, dict):
            try:
                by_slot[int(item.get("slot"))] = item
            except (TypeError, ValueError):
                continue
    # 1~9 逐一补齐（缺槽用默认值；已有槽位缺字段也补齐）
    merged: List[Dict] = []
    for s in range(1, 10):
        base = by_slot.get(s) or _default_model_slot(s)
        for k, v in _MODEL_SLOT_FIELDS.items():
            base.setdefault(k, v)
        base["slot"] = s
        if not base.get("display_name"):
            base["display_name"] = f"模型{s}"
        merged.append(base)
    # 透传 runtime 节（读写全量往返不得丢失；缺失/损坏用出厂默认兜底，与 model_registry.get_runtime 一致）
    runtime = raw.get("runtime")
    if not isinstance(runtime, dict):
        runtime = {}
    runtime.setdefault("max_concurrency", 3)
    runtime.setdefault("retry", 1)
    result = {"version": raw.get("version", 1), "runtime": runtime, "models": merged}
    # 首次生成 / 槽位数不齐时回写，保持磁盘状态与内存一致
    if (not os.path.exists(MODELS_CONFIG_PATH)) or (len(models) != len(merged)):
        try:
            _atomic_write_json(MODELS_CONFIG_PATH, result)
        except Exception as e:
            print(f"⚠️ models_config.json 回写失败（不影响本次读取）: {e}")
    return result


def _save_models_config(data: Dict) -> None:
    """写盘 9 槽位模型配置（复用 _atomic_write_json，避免写入中断导致文件被截断）"""
    _atomic_write_json(MODELS_CONFIG_PATH, data)


def _mask_api_key(key: Any) -> str:
    """密钥脱敏:长度 <8 返回 ****；否则保留前 4 位 + ****（列表页展示用）"""
    if not key or not isinstance(key, str):
        return ""
    if len(key) < 8:
        return "****"
    return key[:4] + "****"


def _is_masked_or_empty(key: Any) -> bool:
    """判断密钥是否为「空值 / 脱敏形态」—— 是则保存时保留原值不覆盖（防误清空）"""
    if key is None or not isinstance(key, str):
        return True
    if key.strip() == "":
        return True
    if key.endswith("****"):
        return True
    return False


# ==================== 9 槽位模型配置模块结束 ====================

def apply_repository_path_change(new_path: str) -> None:
    """PERF-003:统一「仓库路径变更」广播入口（一处变更 → 广播所有依赖模块）

    修复背景:原实现只有 `global REPOSITORY_PATH` 声明、全函数无赋值，
    且 project_manual_manager / auto_sync_monitor 各自在模块加载时读一次配置，
    导致"前端改配置仍须重启" + "隔离模块读新、其他读旧"的基准分叉。

    广播对象（全部 try/except 独立保护，任一失败不影响其他与主流程）:
      · api_server 自身内存态 REPOSITORY_PATH
      · project_manual_manager（手册刷新/明细扫描基准路径）
      · auto_sync_monitor（扫盘/relpath 计算基准路径）
      · isolation_manager 隔离上下文重注入（前缀匹配基准，内部 load_config + set_isolation_context，幂等可重入）
    """
    global REPOSITORY_PATH
    REPOSITORY_PATH = os.path.normpath(new_path).replace("\\", "/")
    _norm = REPOSITORY_PATH
    # ① 手册模块
    try:
        import project_manual_manager as _pmm
        _pmm.update_repository_path(_norm)
    except Exception as _e:
        print(f"⚠️ PERF-003 广播 project_manual_manager 失败:{_e}")
    # ② 自动同步模块
    try:
        import auto_sync_monitor as _asm
        _asm.update_repository_path(_norm)
    except Exception as _e:
        print(f"⚠️ PERF-003 广播 auto_sync_monitor 失败:{_e}")
    # ③ 隔离上下文重注入（每次 load_config 读最新，set_isolation_context 幂等覆盖）
    try:
        isolation_manager.refresh_injection()
    except Exception as _e:
        print(f"⚠️ PERF-003 广播 isolation_manager 失败:{_e}")

# 初始化仓库路径:从配置读取，自动创建不存在的目录
def init_repository_path():
    global REPOSITORY_PATH
    config = load_config()
    # 配置缺失/为空串时兜底默认仓库路径（Windows为D:/AI仓库文件夹），避免空串被解析为当前工作目录
    repo_path = config.get("repository_path") or get_default_repository_path()
    # 标准化路径格式
    REPOSITORY_PATH = os.path.normpath(repo_path).replace("\\", "/")
    # 盘符存在性校验:路径盘符不存在（如虚拟机无D盘）时回退到用户文档目录，避免模块顶层初始化崩溃
    if os.name == "nt" and len(REPOSITORY_PATH) >= 2 and REPOSITORY_PATH[1] == ":":
        if not os.path.exists(REPOSITORY_PATH[:2] + "/"):
            _fallback_repo = os.path.join(os.path.expanduser("~"), "Documents", "AI仓库文件夹")
            print(f"⚠️ 仓库路径盘符 {REPOSITORY_PATH[:2]} 不存在，自动回退到:{_fallback_repo}")
            REPOSITORY_PATH = os.path.normpath(_fallback_repo).replace("\\", "/")
    # 自动创建仓库目录（创建失败时兜底回退，避免异常中断模块顶层初始化导致启动中止）
    if not os.path.exists(REPOSITORY_PATH):
        try:
            os.makedirs(REPOSITORY_PATH, exist_ok=True)
            print(f"✅ 自动创建仓库目录:{REPOSITORY_PATH}")
        except OSError as e:
            _fallback_repo = os.path.join(os.path.expanduser("~"), "Documents", "AI仓库文件夹")
            print(f"⚠️ 创建仓库目录失败({e})，已回退到:{_fallback_repo}")
            REPOSITORY_PATH = os.path.normpath(_fallback_repo).replace("\\", "/")
            os.makedirs(REPOSITORY_PATH, exist_ok=True)
            print(f"✅ 已创建回退仓库目录:{REPOSITORY_PATH}")
    # PERF-003:启动也走统一广播入口，口径一致（手册/自动同步/隔离上下文一次性对齐新基准）
    try:
        apply_repository_path_change(REPOSITORY_PATH)
    except Exception as _e:
        print(f"⚠️ PERF-003 启动期统一广播失败（不影响启动）:{_e}")

# 初始化仓库路径
init_repository_path()
# 读取当前项目最近N轮对话历史
def load_global_history(rounds: int) -> List[Dict]:
    history_file = get_project_history_file()
    if not os.path.exists(history_file):
        # 兼容原有历史，首次加载时如果default项目文件不存在，复制原有全局历史
        if "default" in history_file and os.path.exists(os.path.join(BASE_DIR, "latest_chat_history.json")):
            import shutil
            shutil.copy(os.path.join(BASE_DIR, "latest_chat_history.json"), history_file)
        else:
            return []
    try:
        with open(history_file, "r", encoding="utf-8") as f:
            history = json.load(f)
        # 最多返回指定轮数，自动截断旧的
        return history[-rounds:] if len(history) >= rounds else history
    except (json.JSONDecodeError, OSError, IOError):
        return []

# 保存当前项目最近N轮对话历史，自动轮动
def save_global_history(query: str, response: str, rounds: int):
    history_file = get_project_history_file()
    history = load_global_history(rounds)
    # 新增当前轮对话
    history.append({
        "content": f"用户问:{query}\n回答:{response}",
        "timestamp": int(time.time() * 1000)
    })
    # 【2026-12-08】启用压缩时不再逐条滑动，只保留 2 倍安全上限，由压缩专线裁剪到 keep
    _limit = rounds
    if len(history) > _limit:
        history = history[-_limit:]
    with open(history_file, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)

# 次级模型 @主控 → 投递主控上下文（真送达主模型，而非只到前端）
# 由 orchestrator 通过 set_main_injector 注入后回调调用（不反向 import，杜绝循环依赖）
def append_main_context(text: str, sender: str = "") -> None:
    """次级/系统消息写入主控账本（不再写 latest_chat_history 旧记忆文件）。"""
    body = str(text or "").strip()
    if not body:
        return
    try:
        import msg_ledger as _ml
        proj = str((CURRENT_PROJECT or {}).get("project_name") or "default")
        msgs = _ml.load(proj, "default")
        tag = f"来自{sender}|" if sender else ""
        msgs.append({"role": "system",
                     "content": f"【{tag}次级消息】{body}",
                     "timestamp": int(time.time() * 1000)})
        _ml.save(proj, "default", msgs, max_chars=10 ** 9)
    except Exception as _e:
        print(f"[AI] 追加主控账本上下文失败: {_e}")


# ========== 次级 @主控 唤醒主控模型（2026-10-13 新增；S1 走 /api/chat 主链路自调用）==========
# 模块级端口变量:由 start_api_server 在运行时确定 use_port 后写入，供 wake_main 读取（不硬编码端口）
_SERVER_PORT: int = 0
# 事件循环线程 id（由 chat_stream 首次运行时记录）。
# 用途:wake_main 内部是同步 httpx 自调用，若在事件循环线程里调用必然死锁
#      （循环被占住 → 自调用永远排不上），这里做一次硬防护。
_EVENT_LOOP_THREAD_ID: int = 0


# ---- 【T-271】会话键复合:(project, session_id) → "project::session_id" ----
def session_key(session_id: str, project: str = "") -> str:
    """会话键复合:(project, session_id) → "project::session_id"。

    - project 为空 → 取当前项目 CURRENT_PROJECT['project_name']，仍空 → 'default'
    - 已含 "::" 的键原样返回（幂等，内部可反复归一化）
    - sec_ 前缀通道（sec_{slot}_{project} / sec_dispatch_signal）本身已是项目维度命名，原样返回
    """
    sid = str(session_id or "default")
    if "::" in sid or sid.startswith("sec_"):
        return sid
    p = str(project or "").strip()
    if not p:
        p = str((CURRENT_PROJECT or {}).get("project_name") or "").strip()
    return f"{p or 'default'}::{sid}"


class _SessionKeyDict(dict):
    """【T-271】按键自动归一化为复合会话键的 dict。

    旧调用点（如 _dispatch_from_response 里直接 `pop(req.session_id)`）无需改动，
    读写同一复合键，保证空转计数不会因 key 形态不同而丢失。
    """

    @staticmethod
    def _k(key):
        return session_key(key) if isinstance(key, str) else key

    def __getitem__(self, k):
        return super().__getitem__(self._k(k))

    def __setitem__(self, k, v):
        super().__setitem__(self._k(k), v)

    def __contains__(self, k):
        return super().__contains__(self._k(k))

    def get(self, k, default=None):
        return super().get(self._k(k), default)

    def pop(self, k, *a):
        return super().pop(self._k(k), *a)

    def setdefault(self, k, default=None):
        return super().setdefault(self._k(k), default)


# ---- B:回报合并队列（主控回合串行 + 5 秒合并窗口，2026-12-04） ----
_WAKE_QUEUE: Dict[str, list] = {}
_WAKE_LOCK = threading.Lock()
# 主控回合执行中收到的用户补充消息（等下一次工具回执注入）
_PENDING_USER: Dict[str, list] = {}
_PENDING_USER_LOCK = threading.Lock()


def _pending_user_push(session_id: str, query: str, project: str = "") -> str:
    import uuid as _uuid
    mid = _uuid.uuid4().hex[:10]
    _k = session_key(session_id, project)   # 【T-271】复合键
    with _PENDING_USER_LOCK:
        _PENDING_USER.setdefault(_k, []).append(
            {"id": mid, "query": str(query or ""), "ts": time.time()})
    return mid


def _pending_user_pop(session_id: str, project: str = "") -> list:
    _k = session_key(session_id, project)   # 【T-271】复合键
    with _PENDING_USER_LOCK:
        rows = _PENDING_USER.get(_k) or []
        _PENDING_USER[_k] = []
    return rows


def _pending_user_has(session_id: str, mid: str, project: str = "") -> bool:
    _k = session_key(session_id, project)   # 【T-271】复合键
    with _PENDING_USER_LOCK:
        return any(x.get("id") == mid for x in (_PENDING_USER.get(_k) or []))


def _pending_user_take(session_id: str, mid: str, project: str = ""):
    _k = session_key(session_id, project)   # 【T-271】复合键
    with _PENDING_USER_LOCK:
        rows = _PENDING_USER.get(_k) or []
        hit = next((x for x in rows if x.get("id") == mid), None)
        if hit:
            _PENDING_USER[_k] = [x for x in rows if x.get("id") != mid]
        return hit


def _user_queue_fallback(session_id: str, mid: str, query: str) -> None:
    """若本回合没有工具调用可注入，等回合锁释放后把消息作为下一轮用户补充唤醒。"""
    try:
        lk = _get_main_turn_lock(session_id)
        for _ in range(600):
            time.sleep(0.5)
            if not lk.locked():
                break
        if _pending_user_has(session_id, mid):
            hit = _pending_user_take(session_id, mid)
            if hit:
                _enqueue_main_wake(str(hit.get("query") or query), "用户补充", "", session_id)
    except Exception as _e:
        _exc_trace("wake_pending_user_enqueue", _e)
_WAKE_WORKERS: Dict[str, threading.Thread] = {}

# 主控回合锁:同一会话同时只允许一轮 /api/chat 在跑（用户消息与回报唤醒共用）
_MAIN_TURN_LOCKS: Dict[str, Any] = {}
_MAIN_TURN_LOCKS_GUARD = threading.Lock()


def _get_main_turn_lock(session_id: str, project: str = ""):
    # 【T-271】复合键:不同项目的同名会话各自一把锁，互不排队
    key = session_key(session_id, project)
    with _MAIN_TURN_LOCKS_GUARD:
        lk = _MAIN_TURN_LOCKS.get(key)
        if lk is None:
            lk = asyncio.Lock()
            _MAIN_TURN_LOCKS[key] = lk
        return lk


def _wake_merge_seconds() -> int:
    """合并窗口秒数（默认 5，可由 config.dispatch.wake_merge_seconds 覆盖）。"""
    try:
        v = (load_config().get("dispatch") or {}).get("wake_merge_seconds", 5)
        return max(1, min(60, int(v)))
    except Exception:
        return 5


def _external_checkpoint(label: str) -> None:
    """未知写入目标（MCP/插件）调用前的项目级影子 Git 检查点。"""
    try:
        import os as _os
        import backup_service as _bs_cp
        root = (CURRENT_PROJECT or {}).get("project_root") or REPOSITORY_PATH
        if root and _os.path.isdir(root):
            _bs_cp.git_commit(root, "[AI-GZT] " + str(label)[:120])
    except Exception as _e:
        if not isinstance(_e, ModuleNotFoundError):
            _exc_trace("opt_import", _e)


def _enqueue_scheduled_task(task: dict) -> None:
    """定时任务到点：按任务记录的所属项目/会话投递主控队列（静默在目标项目跑，不切全局 CURRENT_PROJECT）。

    【T-275】老任务没有 project_name/session_id 字段 → 传空 project、session 用 default
    → 由 /api/chat 回退当前项目（现状行为），不报错、不迁移旧数据。
    """
    body = f"【定时任务触发】{task.get('prompt', '')}"
    _proj = str(task.get("project_name") or "").strip()
    _sid = str(task.get("session_id") or "").strip() or "default"
    _enqueue_main_wake(body, "定时任务", task_id=str(task.get("id") or ""),
                       session_id=_sid, project=_proj)


def _format_wake_batch(batch: list) -> str:
    """把一批回报合成一条提交:单条保持原格式，多条用汇总格式。"""
    if not batch:
        return ""
    if len(batch) == 1:
        it = batch[0]
        head = f"[来自{it['sender']}|任务 #{it['task_id']}]" if (it['sender'] or it['task_id']) else ""
        return (head + "\n\n" + it["text"]) if head else it["text"]
    lines = [f"【任务回报汇总·{len(batch)} 条】"]
    for i, it in enumerate(batch, 1):
        lines.append(f"（{i}）来自{it['sender']}｜任务 #{it['task_id']}")
        lines.append(str(it["text"])[:2000])
    return "\n".join(lines)[:8000]


def _build_main_chat_payload(query: str, session_id: str, project: str = "") -> Dict:
    """内部唤醒主控时的请求体：与用户对话页请求参数保持一致。

    用户对话页固定发送 thinking=true、model_slot=1；开发回报、
    系统通知、定时任务等所有内部唤醒都必须走同一口径，避免
    同一会话在两条入口之间切换请求模式而破坏前缀缓存。
    【T-275】project 非空才带（定时任务静默在所属项目跑）；普通唤醒不带 → 行为不变。
    """
    _p = {
        "query": str(query or ""),
        "session_id": str(session_id or "default"),
        "thinking": True,
        "attachments": [],
        "model_slot": 1,
    }
    _proj = str(project or "").strip()
    if _proj:
        _p["project"] = _proj
    return _p


def _enqueue_main_wake(text: str, sender: str = "", task_id: str = "",
                       session_id: str = "default", project: str = "") -> None:
    """回报进队列（不直接唤醒）:由 worker 在合并窗口后统一提交。

    【T-275】project 非空 → 队列键用复合会话键（project::session，不同项目互不合并），
    条目里带 session_id/project；worker 把 project 放进 /api/chat 请求体（静默在目标项目跑）。
    """
    body = str(text or "").strip()
    if not body:
        return
    _proj = str(project or "").strip()
    key = session_key(session_id, _proj) if _proj else str(session_id or "default")
    with _WAKE_LOCK:
        q = _WAKE_QUEUE.setdefault(key, [])
        if task_id:
            # 同一任务只留最新一条，避免多次 report 堆成噪音
            q[:] = [it for it in q if it.get("task_id") != str(task_id)]
        q.append({"text": body, "sender": str(sender or ""),
                  "task_id": str(task_id or ""), "ts": time.time(),
                  "session_id": str(session_id or "default"), "project": _proj})
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "wake_worker.log"), "a", encoding="utf-8") as _wf:
                _wf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} enqueue task={task_id} len={len(body)}\n")
        except Exception as _e:
            _exc_trace("wake_worker_log_enqueue", _e)
        t = _WAKE_WORKERS.get(key)
        if t is None or not t.is_alive():
            t = threading.Thread(target=_wake_worker, args=(key,), daemon=True, name=f"wake-{key}")
            _WAKE_WORKERS[key] = t
            t.start()


def _wake_worker(session_id: str) -> None:
    """等待合并窗口 → 取一批 → 自调用 /api/chat（由回合锁保证不与用户消息并发）。"""
    time.sleep(_wake_merge_seconds())
    while True:
        with _WAKE_LOCK:
            batch = _WAKE_QUEUE.get(session_id) or []
            _WAKE_QUEUE[session_id] = []
        if not batch:
            with _WAKE_LOCK:
                if not (_WAKE_QUEUE.get(session_id) or []):
                    _WAKE_WORKERS.pop(session_id, None)
                    return
            continue
        port = int(_SERVER_PORT or 0)
        if port <= 0:
            print("[Wake] 端口未注入，丢弃本批回报")
            return
        query = _format_wake_batch(batch)
        # 【T-275】本批的目标会话/项目（定时任务等带 project 的条目；普通回报为空 → 现状不变）
        _sid_w = str(session_id or "default")
        _proj_w = ""
        for _it_b in batch:
            if isinstance(_it_b, dict):
                if _it_b.get("session_id"):
                    _sid_w = str(_it_b.get("session_id") or _sid_w)
                if _it_b.get("project"):
                    _proj_w = str(_it_b.get("project") or "")
        if "::" in _sid_w:
            _sid_w = _sid_w.split("::", 1)[1]
        _resp_text = ""
        _status = "success"
        _err = ""
        try:
            _trace_sched(f"wake_post_start session={_sid_w} project={_proj_w} batch={len(batch)}")
            import httpx
            _resp = None
            _last_err = ""
            for _attempt in range(2):
                try:
                    _resp = httpx.post(
                        f"http://127.0.0.1:{port}/api/chat",
                        json=_build_main_chat_payload(query, _sid_w, _proj_w),
                        timeout=600,
                    )
                    if _resp.status_code == 200:
                        break
                    _last_err = f"HTTP {_resp.status_code}: {str(_resp.text)[:300]}"
                except Exception as _post_err:
                    _last_err = str(_post_err)
                if _attempt == 0:
                    _trace_sched(f"wake_post_retry session={session_id}")
                    time.sleep(5)
            if _resp is None:
                raise RuntimeError(_last_err or "request failed")
            _resp_text = str(_resp.text or "")
            _trace_sched(f"wake_post_done session={session_id} status={_resp.status_code}")
            if _resp.status_code != 200:
                _status = "fail"
                _err = f"HTTP {_resp.status_code}: {_resp_text[:300]}"
            else:
                try:
                    _j = _resp.json()
                    _resp_text = str(_j.get("response") or _resp_text)
                except Exception as _e:
                    _exc_trace("wake_resp_json_parse", _e)
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "wake_worker.log"), "a", encoding="utf-8") as _wf:
                    _wf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} post status={_resp.status_code} "
                              f"batch={len(batch)} resp={_resp_text[:200]}\n")
            except Exception as _e:
                _exc_trace("wake_worker_log_post", _e)
            print(f"[Wake] 已提交回报汇总 {len(batch)} 条（合并窗口 {_wake_merge_seconds()}s）", flush=True)
        except Exception as e:
            _status = "fail"
            _err = str(e)
            print(f"[Wake] 回报汇总唤醒失败: {e}")
        # 定时任务：自动落盘报告 + 回填调度记录
        _scheduled = [it for it in batch if str(it.get("sender") or "") == "定时任务"]
        if _scheduled:
            try:
                import task_reports as _tr
                import scheduler_manager as _sm
                _ids = [str(it.get("task_id") or "") for it in _scheduled]
                _summary = re.sub(r"\s+", " ", _resp_text)[:300]
                for it in _scheduled:
                    _tid = str(it.get("task_id") or "")
                    _task = _sm.scheduler_manager.get_task(_tid) or {}
                    _name = str(_task.get("name") or "定时任务")
                    _path = _tr.write_report(
                        _tid, _name,
                        _status, summary=_summary, detail=_resp_text, error=_err,
                        triggered_at=str(it.get("ts_text") or ""), batch_ids=_ids,
                        project_name=str(it.get("project") or _task.get("project_name") or ""))
                    _sm.scheduler_manager.record_result(_tid, _status, _err, _summary)
                    # 【T-276】定时任务回合写入目标项目对话历史（触发条 + 主控回复，source=scheduled）
                    try:
                        import api_chat as _ac_h
                        _hproj = str(it.get("project") or _task.get("project_name")
                                     or (CURRENT_PROJECT or {}).get("project_name") or "default")
                        _ts_h = it.get("ts")
                        _exec_at_h = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(_ts_h)))
                                      if _ts_h else time.strftime("%Y-%m-%d %H:%M:%S"))
                        _ac_h.append_scheduled_history(
                            _hproj, _tid, _name,
                            prompt=str(_task.get("prompt") or ""),
                            reply=_resp_text, status=_status, error=_err,
                            report_file=os.path.basename(str(_path or "")),
                            executed_at=_exec_at_h)
                    except Exception as _e:
                        _exc_trace("scheduled_history_append", _e)
                    try:
                        broadcast_scheduler_notice(
                            f"⏰ 定时任务【{_name}】执行{'成功' if _status == 'success' else '失败'}，报告已保存")
                    except Exception as _e:
                        _exc_trace("scheduler_notice_broadcast", _e)
            except Exception as e:
                print(f"[Wake] 写定时任务报告失败: {e}")


def wake_main(text: str, sender: str = "", task_id: str = "") -> None:
    """次级 @主控 → 唤醒主控模型跑一轮

    【2026-12-04 B 方案改动】不再直接 httpx 自调用，而是进「回报合并队列」:
      1. 同一会话的主控回合由 asyncio 锁串行，回报不会和用户消息并发跑两轮;
      2. 5 秒窗口内到达的多条回报合并成一条，主控只多跑一轮;
      3. 用户消息不抢占，等当前回合结束后自然轮到。
    """
    body = str(text or "").strip()
    if not body:
        return
    # 【防自唤醒死锁】只能在后台线程里调用；事件循环线程内直接拒绝。
    if _EVENT_LOOP_THREAD_ID and threading.get_ident() == _EVENT_LOOP_THREAD_ID:
        print("[Wake] 拒绝在事件循环线程内唤醒主控（会死锁）")
        return
    # 端口未注入时仍入队，worker 会等到端口可用或丢弃并打日志
    _enqueue_main_wake(body, sender, task_id, "default")

# 检测端口是否被占用
def is_port_used(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        result = sock.connect_ex(("127.0.0.1", port))
        return result == 0
    finally:
        sock.close()

# 获取可用端口
def get_available_port() -> int:
    port = DEFAULT_PORT
    while is_port_used(port):
        port += 1
        if port > 8010:
            raise RuntimeError("8000~8010端口全部被占用，请手动释放端口后重试")
    return port


# FastAPI实例初始化
app = FastAPI(
    title="智能助手API服务",
    description="兼容OpenAI标准接口的智能助手API服务",
    version="2.0",
    docs_url="/docs",
    redoc_url=None
)

# ===== PERF-FIX-002 P0-A-1:会话历史请求体前置拦截 =====
# 必须在 JSON 解析之前拒绝超大 payload。原因:FastAPI 对 async 路由的请求体解析 + Pydantic 逐条校验
# 均在事件循环线程同步执行，2MB+ 的包解析要 300~800ms，期间所有 async 接口排队 → 15s 超时。
# Pydantic 校验发生在解析之后，救不了；唯一有效拦截点是读 Content-Length 请求头。
MAX_HISTORY_PAYLOAD_BYTES = 2 * 1024 * 1024  # 2MB


@app.middleware("http")
async def _limit_history_payload(request: Request, call_next):
    """仅拦截会话历史保存接口的超大请求体，其它接口零影响（直接放行不做任何额外开销）。"""
    if request.url.path == "/api/chat/history/save":
        _cl = request.headers.get("content-length")
        try:
            if _cl and int(_cl) > MAX_HISTORY_PAYLOAD_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"code": 413, "msg": f"payload too large (>{MAX_HISTORY_PAYLOAD_BYTES} bytes)"}
                )
        except (TypeError, ValueError):
            # Content-Length 非法时交后续逻辑处理，此处不阻断
            pass
    return await call_next(request)


# 挂载Web页面路由
# 确保static目录存在，避免打包后目录缺失导致启动崩溃
static_dir = os.path.join(BASE_DIR, "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")
# ========== 全局上传配置（可按需调整） ==========
# 上传文件根目录（根目录下的“上传文件夹”）
UPLOAD_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "上传文件夹")
# 直传白名单配置:格式/大小限制
DIRECT_UPLOAD_CONFIG = {
    "image": {"exts": {"jpg", "jpeg", "png", "webp", "gif", "bmp", "svg", "ico"}, "max_size": 5 * 1024 * 1024}, # 图片≤5MB直传
    "text": {"exts": {
        "txt", "md", "json", "py", "js", "html", "css", "sql", "yml", "yaml", "go", "java", "cpp", "c", "h", "hpp", "sh", "bat", "ps1",
        "ts", "tsx", "jsx", "vue", "rs", "rb", "php", "swift", "kt", "scala",
        "ini", "cfg", "conf", "toml", "env", "properties", "xml", "csv", "rst", "log",
        "scss", "sass", "less", "dockerfile", "gitignore", "gitattributes", "editorconfig",
        "spec", "iss"
    }, "max_size": 2 * 1024 * 1024} # 开发文本文件≤2MB直传
}
# 启动自动创建上传目录
os.makedirs(UPLOAD_ROOT, exist_ok=True)
# 全局可访问白名单目录（最高优先级，永远放行，不受禁止列表限制，自动维护用户不可修改）
GLOBAL_WHITELIST_PATHS = []

def init_whitelist_paths():
    """初始化全局白名单路径，配置更新时自动调用重新加载"""
    global GLOBAL_WHITELIST_PATHS
    whitelist = [
        os.path.normpath(REPOSITORY_PATH), # 仓库路径永远放行，核心功能不受禁止规则影响
        os.path.normpath(UPLOAD_ROOT), # 上传文件夹永远放行
        os.path.normpath(os.path.join(BASE_DIR, "logs")), # 日志目录永远放行
        os.path.normpath(FILE_UPLOAD_MAP_PATH), # 上传映射文件永远放行
        os.path.normpath(CONFIG_PATH), # 配置文件永远放行
    ]
    # 工具完整输出落盘目录永远放行（frozen时在exe同级、开发时在BASE_DIR，与save_full_tool_output路径一致）
    try:
        _to_dir_name = (load_config().get("tool_output") or {}).get("output_dir_name") or "tool_outputs"
    except Exception:
        _to_dir_name = "tool_outputs"
    _to_base = os.path.dirname(_sys.executable) if getattr(_sys, "frozen", False) else BASE_DIR
    whitelist.append(os.path.normpath(os.path.join(_to_base, _to_dir_name)))
    # 标准化所有白名单路径，统一/分隔符
    GLOBAL_WHITELIST_PATHS = [os.path.normpath(p).replace("\\", "/") for p in whitelist if p]
    # 自动创建白名单中不存在的目录
    for path in GLOBAL_WHITELIST_PATHS:
        if not os.path.exists(path):
            # 仅对目录类型创建，文件类型跳过（无后缀判定为目录）
            if not os.path.splitext(path)[1]:
                os.makedirs(path, exist_ok=True)

# 初始化白名单
init_whitelist_paths()
# ========== 路径安全校验配置 ==========
# 默认系统级禁止操作目录（首次启动自动填充到配置，用户可在设置页自由增删）
DEFAULT_FORBIDDEN_PATHS = []
# Windows系统默认禁止目录
if platform.system() == "Windows":
    DEFAULT_FORBIDDEN_PATHS.extend([
        os.path.normpath("C:/Windows"),
        os.path.normpath("C:/Program Files"),
        os.path.normpath("C:/Program Files (x86)"),
        os.path.normpath("C:/ProgramData")
    ])
# Mac/Linux系统默认禁止目录
else:
    DEFAULT_FORBIDDEN_PATHS.extend([
        "/System",
        "/usr",
        "/bin",
        "/sbin",
        "/etc",
        "/var",
        "/root",
        "/private",
        "/Library"
    ])
# 程序自身根目录默认加入禁止列表，防止AI误删自身程序文件（白名单内子目录不受影响）
DEFAULT_FORBIDDEN_PATHS.append(os.path.normpath(BASE_DIR))

def is_path_forbidden(target_path: str, operation_type: str = "write") -> tuple[bool, str]:
    """
    校验路径是否在禁止操作列表中
    优先级规则:全局白名单（最高） > 禁止路径列表（默认+用户自定义）
    operation_type: 操作类型，write=写入/删除/修改类高风险操作（全拦截），read=读取/外部打开类低风险操作（仅拦截可执行文件）
    返回:(是否禁止, 禁止原因/匹配到的禁止路径)
    """
    if not target_path:
        return False, ""
    norm_target = os.path.normpath(os.path.abspath(target_path)).replace("\\", "/")
    
    # 第一步:最高优先级校验白名单，白名单内路径直接放行，无视任何禁止规则
    for allowed in GLOBAL_WHITELIST_PATHS:
        norm_allowed = os.path.normpath(allowed).replace("\\", "/")
        # 匹配规则:目标路径是白名单路径本身，或者在白名单路径的子目录下，直接放行
        if norm_target == norm_allowed or norm_target.startswith(norm_allowed + "/"):
            return False, ""
    
    # 第二步:校验合并后的禁止路径列表（系统默认+用户自定义，去重）
    config = load_config()
    user_forbidden = config.get("forbidden_paths", [])
    all_forbidden = list(set([os.path.normpath(p).replace("\\", "/") for p in DEFAULT_FORBIDDEN_PATHS + user_forbidden if p]))
    
    # 只读操作高危后缀黑名单:禁止在保护目录下打开这些可执行/脚本文件，防止恶意程序运行
    HIGH_RISK_EXEC_EXTS = {".exe", ".bat", ".cmd", ".ps1", ".dll", ".com", ".msi", ".vbs", ".js", ".jar", ".sh", ".bin", ".sys", ".scr"}
    
    for forbidden in all_forbidden:
        norm_forbidden = os.path.normpath(forbidden).replace("\\", "/")
        # 匹配规则:目标路径是禁止路径本身，或者在禁止路径的子目录下
        if norm_target == norm_forbidden or norm_target.startswith(norm_forbidden + "/"):
            # 只读操作特殊处理:非可执行文件直接放行，仅拦截高危可执行文件
            if operation_type == "read":
                file_ext = os.path.splitext(norm_target)[1].lower()
                if file_ext not in HIGH_RISK_EXEC_EXTS:
                    return False, ""
                # 只读操作拦截可执行文件时返回更精准的提示
                if os.path.normpath(forbidden) in [os.path.normpath(p) for p in DEFAULT_FORBIDDEN_PATHS]:
                    reason = f"系统保护目录【{norm_forbidden}】下的可执行文件禁止打开，防止恶意程序运行"
                else:
                    reason = f"用户自定义禁止目录【{norm_forbidden}】下的可执行文件禁止打开"
                return True, reason
            
            # 写入/删除/修改类高风险操作:完全保持原有全拦截规则
            if os.path.normpath(forbidden) in [os.path.normpath(p) for p in DEFAULT_FORBIDDEN_PATHS]:
                reason = f"系统保护目录【{norm_forbidden}】，禁止操作（可在设置-安全设置中移除该规则）"
            else:
                reason = f"用户自定义禁止目录【{norm_forbidden}】，禁止操作"
            return True, reason
    return False, ""

# ========== SEC-01：监听面与 Host 校验（2026-12 安全收口） ==========
def get_server_security_config() -> Dict:
    """读取 server 安全配置；任何异常都回退到「仅本机」的保守默认值。

    - allow_lan=false（默认）:uvicorn 只绑 127.0.0.1，局域网不可达；
    - allow_lan=true          :改绑 0.0.0.0，同时放开 Host 白名单（高风险，需用户显式开启）。
    """
    default = {"allow_lan": False, "allowed_hosts": ["127.0.0.1", "localhost", "testserver"]}
    try:
        cfg = load_config() or {}
        section = cfg.get("server") or {}
        allow_lan = bool(section.get("allow_lan", False))
        hosts = section.get("allowed_hosts")
        if not isinstance(hosts, list) or not hosts:
            hosts = list(default["allowed_hosts"])
        hosts = [str(h).strip() for h in hosts if str(h).strip()]
        return {"allow_lan": allow_lan,
                "allowed_hosts": hosts or list(default["allowed_hosts"])}
    except Exception as e:
        print(f"⚠️ 读取 server 安全配置失败，回退默认（仅本机）: {e}")
        return default


def get_bind_host() -> str:
    """返回 uvicorn 绑定地址:默认 127.0.0.1，仅当 allow_lan=true 时绑 0.0.0.0。"""
    return "0.0.0.0" if get_server_security_config().get("allow_lan") else "127.0.0.1"


# ========== SEC-02：文件操作路径包含性校验（2026-12 安全收口） ==========
# 【根因】原实现统一 os.path.join(REPOSITORY_PATH, path):
#   ① path 为绝对路径时，os.path.join 会直接丢弃仓库前缀 → 可读写删任意位置；
#   ② path 含 .. 时可逃出仓库根；
#   ③ 文件端点从未调用 is_path_forbidden，禁止目录对前端接口不生效。
# 本模块把三件事一次做全，所有文件端点必须经由 safe_repo_path()。
class UnsafePathError(ValueError):
    """路径越出仓库根 / 使用绝对路径 / 命中禁止目录。"""

_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|//|/)")

# 【SEC-03】程序根目录下允许被 /api/file/preview 直接读取的资源白名单（其余一律走仓库校验）
_PREVIEW_PROGRAM_ASSETS = {"logo.png", "app_icon.ico", "editor_empty_bg.png"}


def _looks_absolute(raw: str) -> bool:
    return bool(_ABS_PATH_RE.match(str(raw or "").strip()))


def resolve_repo_path(rel_path: str, *, operation: str = "write",
                      must_exist: bool = False,
                      allow_outside: Optional[bool] = None) -> str:
    """把传入路径解析为仓库内绝对路径，并强制包含性 + 禁止目录校验。

    operation: "write"（写/删/改）或 "read"（读/预览）。
    allow_outside: None 时读 server.allow_outside_repo（默认 False）。
    成功返回 realpath；失败抛 UnsafePathError / FileNotFoundError。
    """
    raw = str(rel_path or "").strip()
    if not REPOSITORY_PATH:
        raise UnsafePathError("仓库路径未初始化，已拒绝文件操作")
    root = os.path.realpath(REPOSITORY_PATH)
    root_key = os.path.normcase(root)

    if allow_outside is None:
        try:
            allow_outside = bool((load_config().get("server") or {}).get("allow_outside_repo", False))
        except Exception:
            allow_outside = False

    if _looks_absolute(raw):
        if not allow_outside:
            raise UnsafePathError("禁止使用绝对路径操作文件（仅允许仓库内相对路径）")
        cand = os.path.realpath(os.path.abspath(raw))
    else:
        cand = os.path.realpath(os.path.join(root, raw))
        try:
            inside = os.path.commonpath([root_key, os.path.normcase(cand)]) == root_key
        except ValueError:
            # 不同盘符时 commonpath 抛 ValueError
            inside = False
        if not inside:
            raise UnsafePathError("路径越出仓库根，已拒绝")

    if operation == "write" and os.path.normcase(cand) == root_key:
        # 防止 path="" / "." 直接把仓库根作为删除/覆盖目标
        raise UnsafePathError("禁止对仓库根目录执行写入或删除操作")

    if must_exist and not os.path.exists(cand):
        raise FileNotFoundError(f"路径不存在:{rel_path}")

    forbidden, reason = is_path_forbidden(cand, "write" if operation == "write" else "read")
    if forbidden:
        raise UnsafePathError(reason or "命中禁止操作目录")
    return cand


def safe_repo_path(rel_path: str, *, operation: str = "write",
                   must_exist: bool = False,
                   allow_outside: Optional[bool] = None) -> str:
    """HTTP 端点用包装:失败直接转 403/404，成功返回仓库内绝对路径。"""
    try:
        return resolve_repo_path(rel_path, operation=operation,
                                 must_exist=must_exist, allow_outside=allow_outside)
    except UnsafePathError as e:
        add_operation_log("安全拦截", f"拒绝路径操作:{rel_path}（{e}）", "error")
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# 挂载为静态路由，前端可直接访问预览
@app.middleware("http")
async def _webapp_no_cache(request, call_next):
    response = await call_next(request)
    try:
        p = request.url.path
        if p.endswith("/webapp/") or p.endswith("/webapp/index.html"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
    except Exception as _e:
        _exc_trace("webapp_no_cache", _e)
    return response


app.mount("/upload", StaticFiles(directory=UPLOAD_ROOT), name="upload")

# 阶段1（前端重构 · 决策C① · 步骤1.6）:新前端 AI-GZT-v2 静态产物挂载为 /webapp
#  —— 与上方 /upload 及下方全部旧页面路由【并存】，旧功能一行不动、零影响；
#  —— html=True:访问 /webapp 或子目录时自动返回 index.html（SPA 入口）；
#  —— 前端路由已改 Hash 模式（createWebHashHistory），# 之后不发给服务端，无需额外 catch-all 回退；
#  —— os.path.isdir 保护:前端尚未执行 npm run build（dist 不存在）时不挂载，
#     避免 StaticFiles 指向不存在的目录导致启动报错，旧页面照常可用。
_WEBAPP_DIST_DIR = os.path.join(BASE_DIR, "AI-GZT-v2", "dist")
if os.path.isdir(_WEBAPP_DIST_DIR):
    app.mount("/webapp", StaticFiles(directory=_WEBAPP_DIST_DIR, html=True), name="webapp")
    print(f"[OK] 新前端已挂载:http://127.0.0.1:<端口>/webapp  ->  {_WEBAPP_DIST_DIR}")
else:
    print(f"[INFO] 新前端产物不存在（{_WEBAPP_DIST_DIR}），/webapp 暂未挂载；"
          f"请先在 AI-GZT-v2 目录执行 npm install && npm run build")

# 修复方案A（头像接入 · 2026-10-13）:补挂 /assets 静态路由，解决「头像/图标 404 → 显示 alt 文字」
#  —— 根因:前端 8 个次级对话页（1.vue ~ 7-2.vue）与主对话页 PageO0x2f.vue 的
#     头像/图标均使用【绝对路径】/assets/xxx（如 /assets/avatars/model_2.png、
#     /assets/icons/logo.png），而 vite base:'./' 只重写相对路径引用、【不重写绝对路径】
#     → 构建产物里仍是 /assets/...；但整个新前端挂在 /webapp 子路径下
#     → 浏览器请求漏掉 /webapp 前缀 → 404 → <img> 加载失败 → 渲染 alt="AI" 文字
#     （即"看起来还是原来的 AI 文字徽标"现象的成因）。
#  —— 方案:将 /assets 直接映射到 dist/assets，1 处改动同时覆盖
#     8 个次级页头像 + 主对话页 + 悬浮窗 + 主控图标兜底。
#  —— 保护:os.path.isdir 判断，dist 不存在时不挂载，避免 StaticFiles 指向不存在目录导致启动报错。
#  —— 兼容:与 /webapp、/static、/upload 挂载并存，互不冲突（/webapp/assets/... 仍可访问）。
_WEBAPP_ASSETS_DIR = os.path.join(_WEBAPP_DIST_DIR, "assets")
if os.path.isdir(_WEBAPP_ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=_WEBAPP_ASSETS_DIR), name="webapp_assets")
    print(f"[OK] 前端 absolute 资源已挂载:/assets  ->  {_WEBAPP_ASSETS_DIR}")


# 统一入口重定向，所有访问默认跳转到新前端（AI-GZT-v2 构建产物）


# 跨域配置（【SEC-01】收口）
#  —— 原 allow_origins 含 "http://*.local":Starlette 的 allow_origins 为精确字符串匹配，
#     通配写法不生效，属死配置；现改为 allow_origin_regex 精确放行本机任意端口。
#  —— 前端与后端同源（/webapp 由本服务挂载），跨域只在本地调试场景使用，故默认不放行任何 origin。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_origin_regex=r"^http://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 【SEC-01】Host 头白名单:阻断 DNS rebinding（恶意网页把自有域名解析到 127.0.0.1 后直连本服务）。
#  —— 最后添加 → 位于中间件最外层，非法 Host 在进入任何业务逻辑前即被拒（400）。
#  —— allow_lan=true 时放开为 "*":局域网访问本身已被用户显式开启，Host 校验只防 rebinding，
#     该场景下由用户自行保证网络边界。
_server_cfg = get_server_security_config()
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"] if _server_cfg.get("allow_lan") else list(_server_cfg["allowed_hosts"]),
    www_redirect=False,
)


# 导入主服务核心模块
from llm_client import llm
from main import TRAIN_SAMPLE_FILE, rag_manager
from project_manual_manager import project_manual_manager
# 导入全局截图工具
from qt_screenshot import capture_selection as qt_capture_selection
from pydantic import BaseModel
# 导入智能文件编辑工具
from tools.intelligent_file_editor import intelligent_file_editor
# 导入文件编辑器配置
from tools.file_editor_config import SUPPORTED_FILE_TYPES
# 导入工具模板管理器
from tool_template_manager import tool_template_manager
# 导入符号定位器（AST 静态解析:符号名 -> 文件+行号+签名+源码）
import ast_symbol_index
# 导入定时任务调度器
from scheduler_manager import scheduler_manager
# 纯文本参数解析场景专用转义逻辑：完全保留代码内部转义，仅清理首尾空行
def safe_escape_restore(raw_str: str) -> str:
    # 完全不修改内容内部任何字符（包括正则/字符串里的转义符），仅清理首尾多余空行
    return raw_str.strip('\n')
SYSTEM_PROMPT_CONFIG = os.path.join(BASE_DIR, "system_prompt_config.json")
PENDING_SAMPLES_FILE = os.path.join(BASE_DIR, "pending_samples.json")
# 初始化默认配置
if not os.path.exists(SYSTEM_PROMPT_CONFIG):
    with open(SYSTEM_PROMPT_CONFIG, "w", encoding="utf-8") as f:
        json.dump({"default_prompt": "你是一个简洁友好的AI助手，回答准确精炼。"}, f, ensure_ascii=False, indent=2)
# 初始化待审核样本文件，不存在则自动创建空列表
if not os.path.exists(PENDING_SAMPLES_FILE):
    with open(PENDING_SAMPLES_FILE, "w", encoding="utf-8") as f:
        json.dump([], f, ensure_ascii=False, indent=2)
# ========== 上下文配置开关 ==========
ENABLE_SHORT_CONTEXT = True  # 是否开启最近轮次上下文关联
SHORT_CONTEXT_ROUNDS = 6     # 保留最近多少轮对话
# 全局会话存储:第一层key=项目名，第二层key=session_id，value=最近N轮对话列表
session_context: Dict[str, Dict[str, Any]] = {
    "default": {} # 默认项目，未选中项目时使用
}

# 全局SSE流式推送连接存储:key=session_id，value=该会话所有窗口的队列集合（订阅池），实现显示与推理解耦 + 多窗实时同达
SSE_CONNECTIONS = {}

# T-1572 加固:已知标记前缀白名单（工具执行结果 / 🔹 指令N执行结果），全/半角冒号由后续判据处理
_TAG_PFX_RE = re.compile(r'^\s*(?:🔹\s*)?(?:工具执行结果|指令\d+执行结果)')

# 【T-205】任务单整块（含闭合标记）:净化时先摘出保护，避免块内引用字样被工具块正则跨段吃掉
_CARD_SPAN_RE = re.compile(r'【派发】[\s\S]*?【/派发】')

def _clean_dispatch_text(text: str) -> str:
    """派发文本统一净化:轮次标记 / 编辑可视化块 / 工具调用块 / 裸工具调用 JSON。

    与 /api/chat 派发处的净化口径一致，供「按轮挑选」时复用（2026-12-04）。
    """
    t = str(text or "")
    # 【T-205】任务单块内不净化:上面第三条工具块正则（工具调用…工具调用）会跨段匹配，
    #   若任务单的参考里引用了同类标记字样，会把卡片的闭合标记一并吃掉 → 解析失败、派发静默丢失。
    #   故先把【派发】…【/派发】整块摘出，只净化块外文本，最后原样放回。
    _cards: list = []

    def _stash(_m):
        _cards.append(_m.group(0))
        return f"\x00CARD{len(_cards) - 1}\x00"

    t = _CARD_SPAN_RE.sub(_stash, t)
    t = re.sub(r'【第\d+轮交互】\s*\n?AI输出[:\uFF1A]\s*', '', t)
    t = re.sub(r'🔧 \*\*修改操作[\uFF1A:][^\n]*\*\*[\s\S]*?(?=\{\s*\n?\s*"(?:__template_version|name)"\s*:|🔧 \*\*修改操作[\uFF1A:]|【第\d+轮交互】|【工具调用|\Z)', '', t)
    t = re.sub(r'【工具调用[^\n]*】[\s\S]*?【工具调用[^\n]*】\s*', '', t)
    t = re.sub(r'\n{3,}', '\n\n', t).strip()
    t = _strip_naked_tool_json(t).strip()
    for _i, _c in enumerate(_cards):
        t = t.replace(f"\x00CARD{_i}\x00", _c)
    return t


def _select_dispatch_payload(round_texts, full_clean: str, pool, mode: str = "round"):
    """从本轮各轮文本中挑选派发载荷:优先「含任务单或行首@角色」的最近一轮。

    返回 (payload, source)。source 形如 round#N 或 full，便于日志与度量排障。
    - 只看净化后的轮文本，避免工具块里的 @ 被误判；
    - 单轮少于 200 字符视为收尾话跳过（信息量不足）；
    - 找不到或 mode=full 时回退整段净化文本。
    """
    if str(mode).lower() == "full" or not round_texts:
        return full_clean, "full"
    try:
        for idx in range(len(round_texts) - 1, -1, -1):
            cand = _clean_dispatch_text(round_texts[idx])
            if not cand:
                continue
            # 有任务单的轮直接采用（任务单本身结构完整，短也有效）；
            # 只靠行首 @角色 的轮要求 ≥120 字符，避免"好的 @开发"这类空指令。
            if "【派发】" in cand:
                return cand, f"round#{idx + 1}"
            if len(cand) >= 120 and _orch.extract_dispatch_mentions(cand, pool) is not None:
                return cand, f"round#{idx + 1}"
    except Exception as e:
        print(f"[Dispatch] 按轮挑选失败，回退整段: {e}")
    return full_clean, "full"


def _build_running_tasks_block() -> str:
    """主控上下文里的「进行中任务」段:让主控知道哪些角色正在忙。

    数据来自 orchestrator.running_tasks()（进程内在跑的任务集合）。
    空列表也显式写一句，避免主控误以为"没在跑"而重复派发。
    """
    try:
        items = _orch.running_tasks()
    except Exception:
        items = []
    lines = ["", "========== 进行中任务 =========="]
    if not items:
        lines.append("当前没有正在执行的任务")
    else:
        for t in items:
            if t.get("queued"):
                lines.append(
                    f"#{t.get('task_id')} {t.get('persona') or '未知角色'} · "
                    f"{t.get('project') or 'default'} · 排队中（第 {t.get('position') or '?'} 位）"
                )
                continue
            _m, _s = divmod(int(t.get("elapsed_sec") or 0), 60)
            lines.append(
                f"#{t.get('task_id')} {t.get('persona') or '未知角色'} · "
                f"{t.get('project') or 'default'} · 已运行 {_m}m{_s:02d}s"
            )
        lines.append("（以上角色正在执行任务:不要重复派同一任务;派发前先判断是否需要等其完成）")
    # 【2026-12-12】未归档任务（可复用）：给主控明确的任务号，派发时写「任务:T-xxx」
    try:
        _proj = (CURRENT_PROJECT or {}).get("project_name") or "default"
        _tasks = (_orch.list_tasks("default", _proj).get("data") or [])
    except Exception:
        _tasks = []
    _open = [t for t in _tasks if str(t.get("doc_state") or "") != "已完成"]
    if _open:
        lines.append("")
        lines.append("========== 未归档任务（可复用） ==========")
        for t in _open[-8:]:
            lines.append(f"{t.get('task_id')} | {t.get('state_name')} | 文档:{t.get('doc_state') or '-'} | 轮次:{t.get('round') or 1}")
        lines.append("同一未确认任务的反馈才复用（写「任务:T-xxx」并写本次增量）；不相关问题新建卡。")
        lines.append("========================================")
    lines.append("==================================")
    return "\n".join(lines) + "\n"


def _build_card_chains_block() -> str:
    """「未完成卡片链」注入:提醒主控补派缺号的卡（后端/前端/联调）。

    例:功能看板 共 3 张，已完成 1、2，缺第 3 张 → 提示补派。
    """
    try:
        import card_chain as _cc
        proj = (CURRENT_PROJECT or {}).get("project_name") or ""
        items = _cc.pending(proj)
    except Exception:
        return ""
    if not items:
        return ""
    lines = ["", "========== 未完成卡片链 =========="]
    for it in items:
        done = "、".join(str(x) for x in it.get("done") or []) or "无"
        miss = "、".join(str(x) for x in it.get("missing") or [])
        lines.append(f"「{it['chain']}」共 {it['total']} 张:已完成 {done}；**缺第 {miss} 张，请补派**")
    lines.append("（同链的卡用 依赖:前一张任务号 串联，不必等回报再派）")
    lines.append("==================================")
    return "\n".join(lines) + "\n"


def _strip_naked_tool_json(text: str) -> str:
    """【M1·根因修复】剥离"无标记包裹的裸工具调用对象"文本块。

    背景:工具/插件模板会以「双下划线模板版本字段 + name + parameters」这种
    无中文标记的裸对象形态出现在模型输出里；现有净化只认「工具调用开始…结束」
    中文标记块 → 裸对象两头都抓不到，会被原样落盘、原样派发给次级对话。
    实现（2026-10-12 加固:只删"确定是裸对象"的整块，绝不误伤后续轮次）:
      ① 定位模板版本字段 → 向前取最近左花括号作为候选对象起点；
      ② 候选起点必须与字段同行且距离 ≤200 字符，跨行/过远一律视为正文引用 → 跳过不删；
      ③ 向后逐字符做括号配对（感知引号与反斜杠转义）；
      ④ 配对失败 → 跳过不删（旧实现此处从起点截到末尾，是"首轮之后内容全丢"的根因）；
      ⑤ 待删区间若跨轮次/工具结果边界（含「第N轮交互」或「工具执行结果」）→ 跳过不删；
      ⑥ 用 search_from 游标单调推进，跳过时不回头，避免死循环。
    最后收敛多余空行，避免历史里出现大片空白。
    """
    if not text:
        return text
    key = '"__template_version"'
    out = str(text)
    search_from = 0   # 搜索游标:跳过时不回头，避免死循环
    guard = 0
    while guard < 500:
        guard += 1
        pos = out.find(key, search_from)
        if pos < 0:
            break
        start = out.rfind("{", 0, pos)
        # 约束1:候选起点必须存在、与字段同行、且距离 ≤200 字符，否则视为正文引用 → 跳过不删
        # 约束1b（T-1572）:候选起点同行之前若是「参数名:值」形态（冒号前不含中文），说明该对象是
        #   参数行内的 JSON 值而非裸工具调用对象 → 跳过不删（防 T-1569 补全后参数值含模板版本字段被误剥）；
        #   已知标记前缀（如「工具执行结果:」「🔹 指令N执行结果:」）不属参数行，仍照常剥离。
        # 【2026-12-04 修正】原实现要求「{」与字段同行，导致 L2698 写入的缩进版裸 JSON
        #   （{ 换行 两个空格 "__template_version": …）整块漏剥并原样派发给次级模型。
        #   现允许「{ 与字段之间只有空白（含换行）」，但必须同时满足工具调用签名
        #   （含 "name" 且含 "parameters"/"arguments"），避免误删正文里的普通 JSON。
        _pfx = out[out.rfind("\n", 0, start) + 1:start] if start >= 0 else ""
        _is_param_line = (":" in _pfx or "\uFF1A" in _pfx) and not _TAG_PFX_RE.match(_pfx)
        _between = out[start + 1:pos] if start >= 0 else ""
        _same_line = start >= 0 and "\n" not in _between
        _ws_only = start >= 0 and _between.strip() == ""
        if start < 0 or (pos - start) > 200 or _is_param_line or not (_same_line or _ws_only):
            search_from = pos + len(key)
            continue
        depth = 0
        in_str = False
        esc = False
        end = -1
        for i in range(start, len(out)):
            ch = out[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        # 约束2:配对失败 → 跳过不删（宁可留残留，绝不截断后续内容）
        if end < 0:
            search_from = pos + len(key)
            continue
        segment = out[start:end]
        # 约束3:待删区间跨轮次/工具结果边界 → 说明锚定到了正文，跳过不删
        if ("【第" in segment and "轮交互】" in segment) or "工具执行结果" in segment:
            search_from = pos + len(key)
            continue
        # 约束4（2026-12-04）:跨行候选必须带工具调用签名（name + parameters/arguments），
        #   否则可能只是正文里恰好提到模板版本字段的普通 JSON → 跳过不删。
        if not _same_line:
            _has_name = '"name"' in segment
            _has_params = ('"parameters"' in segment) or ('"arguments"' in segment)
            if not (_has_name and _has_params):
                search_from = pos + len(key)
                continue
        out = out[:start] + out[end:]
        search_from = start   # 删除成功后从删除点继续搜索后续残留
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    return out.strip()


# 方案A:会话级"本轮输出"实时快照，key=session_id，value={"query","reasoning","output","done"}
# 用途:切页/断线时SSE增量被丢弃，前端切回后按query据此补齐缺口（记忆库与生成完整，仅前端展示链路丢包）
SESSION_LAST_OUTPUT = {}

def _sse_frame(payload) -> str:
    """统一 SSE 帧格式:无论上游传 dict 还是已带 "data: " 的字符串，都只输出一层 data:。

    背景:次级通道实测出现 "data: data: {...}" 双层前缀，各客户端都得自己剥；
    在出口统一收敛，避免每个新客户端重复踩坑。
    """
    if isinstance(payload, str):
        s = payload
    else:
        s = json.dumps(payload, ensure_ascii=False)
    s = s.replace("\n", "\\n").replace("\r", "\\r")
    while s.startswith("data:"):
        s = s[6:] if s.startswith("data: ") else s[5:]
        s = s.lstrip()
    return f"data: {s}\n\n"


_DIAG_LOG = None


def _trace_sched(msg: str) -> None:
    """排查用计时日志：定时任务/主控回合各阶段时间点。"""
    try:
        import time as _t
        path = os.path.join(os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__)), "logs", "sched_trace.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{_t.strftime('%Y-%m-%d %H:%M:%S')}.{int((_t.time()%1)*1000):03d} {msg}\n")
    except Exception as _e:
        _exc_trace("sched_trace_log", _e)


_DIAG_LOOP = None
_DIAG_TASK = None
_DIAG_STACK = ""


def _diag_stack_sampler():
    global _DIAG_STACK
    import time as _t, traceback, sys as _sys
    while True:
        try:
            _t.sleep(0.5)
            frames = _sys._current_frames()
            tmap = {t.ident: t.name for t in threading.enumerate()}
            parts = []
            # 事件循环线程优先
            order = [(_EVENT_LOOP_THREAD_ID, "event-loop")]
            order += [(tid, tmap.get(tid, str(tid))) for tid in frames if tid != _EVENT_LOOP_THREAD_ID]
            for tid, name in order[:12]:
                fr = frames.get(tid)
                if fr is None:
                    continue
                st = "".join(traceback.format_stack(fr))[-500:]
                parts.append(f"[{name}] {st}")
            if parts:
                _DIAG_STACK = "\n".join(parts)[-3000:]
        except Exception as _e:
            _exc_trace("diag_stack_capture", _e)


async def _diag_lag_watch():
    import time as _t
    while True:
        _t0 = _t.time()
        await asyncio.sleep(0.25)
        _lag = _t.time() - _t0 - 0.25
        if _lag > 0.5:
            _trace_sched(f"EVENT_LOOP_LAG {_lag:.2f}s stack={_DIAG_STACK.replace(chr(10), ' | ')[:1800]}")


def _ensure_diag_watch():
    global _DIAG_LOOP, _DIAG_TASK, _DIAG_STACK, _EVENT_LOOP_THREAD_ID
    try:
        loop = asyncio.get_running_loop()
        if not any(t.name == "diag-stack" and t.is_alive() for t in threading.enumerate()):
            threading.Thread(target=_diag_stack_sampler, daemon=True, name="diag-stack").start()
        _EVENT_LOOP_THREAD_ID = threading.get_ident()
        if _DIAG_LOOP is not loop or _DIAG_TASK is None or _DIAG_TASK.done():
            _DIAG_LOOP = loop
            _DIAG_TASK = loop.create_task(_diag_lag_watch())
    except Exception as _e:
        _exc_trace("diag_watch_thread", _e)


def push_sse_message(session_id: str, data: dict):
    """线程安全的SSE消息推送，支持在子线程中调用，解决TestClient跨事件循环无法唤醒主循环Queue的问题

    【T-271】入口统一归一化为复合会话键 (project::session_id)；sec_ 前缀通道与已复合键原样保留。
    """
    global global_event_loop
    session_id = session_key(session_id)
    # 方案A:实时累积本轮输出快照（不依赖SSE队列存活，断线期间仍持续累积，供前端切回补齐）
    # 【修复·根因级】原实现是 `if _snap is not None` —— 快照不存在就完全不累积。
    # 而 SESSION_LAST_OUTPUT 全项目只有一处创建（主控 POST /api/chat 时建 "default"），
    # 次级通道 sec_{slot} 从未被创建过快照 → 次级事件在"无人订阅"时永久丢失，
    # 这就是"打开次级页看不到内容、必须切页回读"的根因。
    # 现改为:任何通道（含 sec_{slot}）首次出现事件即自动建快照，与主控 default 同一套机制。
    _stype = str(data.get("type") or "")
    _snap = SESSION_LAST_OUTPUT.get(session_id)
    if _snap is None:
        # events:无订阅期间发生的业务事件序列（供前端建连时按序回放"过程"，见 chat_stream 的 sec_ 分支）
        _snap = {"query": "", "reasoning": "", "output": "", "done": False, "events": []}
        SESSION_LAST_OUTPUT[session_id] = _snap
    # 兼容老结构快照（进程热更/历史对象缺字段时不炸）
    if not isinstance(_snap.get("events"), list):
        _snap["events"] = []
    if _stype == "dispatch":
        # 新一轮派发 → 清空快照（重放时只回放"本轮"内容，不与上一轮混淆）
        _snap["query"] = str(data.get("content") or "")
        _snap["reasoning"] = ""
        _snap["output"] = ""
        _snap["done"] = False
        # 【事件回放·新增】新一轮起手 → 事件序列同步清空（回放只保留"本轮"过程，不与上一轮混淆）
        _snap["events"] = []
        # 【M4a·根因修复】新一轮派发 → 同时复位"上一轮已闭轮"标记
        _snap["_stream_closed"] = False
    elif _stype == "ai_reasoning":
        _snap["reasoning"] += str(data.get("content") or "")
    elif _stype == "ai_output_stream":
        # 【M4b·根因修复】上一轮已闭轮（ai_output 已把快照固化为"单轮完整正文"）→ 本轮流式从空重累，
        #   避免快照把"第1轮 + 第2轮 + …"整轮拼接成一条，被前端 syncLastOutput 整段顶替当前气泡
        if _snap.get("_stream_closed"):
            _snap["output"] = ""
            _snap["_stream_closed"] = False
        _snap["output"] += str(data.get("content") or "")
    elif _stype == "ai_output":
        # 【M4b·根因修复】终态直接用"单轮完整正文"覆盖快照（原实现仅在为空时兜底，流式已累加过就永不纠偏），
        #   并打上闭轮标记，供下一轮流式分支识别"该从空重累"
        _snap["output"] = str(data.get("content") or "") or _snap["output"]
        _snap["done"] = True
        _snap["_stream_closed"] = True
    elif _stype in ("report", "secondary_summary"):
        _snap["done"] = True
    # 【事件回放·新增】无论当前是否有订阅者，先把本次事件按序记入回放队列；
    # 位置必须在下方 `if not queues: return` 之前 —— 这是"无订阅期间的过程留痕"的唯一落点。
    # 上限 2000 条（超出裁头），防长任务把内存堆爆；只记前端可渲染的业务事件，跳过 heartbeat。
    if _stype in ("dispatch", "ai_reasoning", "ai_output_stream", "ai_output", "report", "secondary_summary"):
        _rev = _snap.get("events")
        if isinstance(_rev, list):
            try:
                _rev.append(dict(data))
            except Exception:
                _rev.append({"type": _stype, "content": str(data.get("content") or "")})
            if len(_rev) > 2000:
                del _rev[:len(_rev) - 2000]
    # 订阅池取该会话队列:无队列=该通道当前无窗口订阅，静默丢弃（级别=debug，不打印以免刷屏）
    queues = SSE_CONNECTIONS.get(session_id)
    if not queues:
        return
    if not global_event_loop:
        return
    try:
        import asyncio
        # 订阅池模式:向该会话所有已连接窗口广播（主窗 + 悬浮窗实时同达）
        for queue in list(queues):
            asyncio.run_coroutine_threadsafe(queue.put(data), global_event_loop)
    except Exception as _e:
        _exc_trace("sse_broadcast", _e)

def broadcast_project_switched(project_name: str) -> int:
    """【T-271】项目切换广播:发给所有已连接的主会话通道（不分项目）。

    会话键复合后，单播 session_key("default") 只会落到「切换后」项目的那条通道，
    仍订阅旧项目通道的窗口收不到 → 切项目时跨窗同步会断。这里对全部主通道广播。
    """
    _n = 0
    for _k in list(SSE_CONNECTIONS.keys()):
        if str(_k).startswith("sec_"):
            continue
        push_sse_message(_k, {"type": "project_switched", "project_name": project_name})
        _n += 1
    return _n


def broadcast_scheduler_notice(text: str):
    """向所有活跃工作台会话广播一条定时任务系统通知（复用push_sse_message，非阻塞；不写历史、不污染推理流）"""
    for sid in list(SSE_CONNECTIONS.keys()):
        # 【T-271】键已复合为 project::session_id，scheduler_task 需按后缀判
        if sid == "scheduler_task" or str(sid).endswith("::scheduler_task"):
            continue
        push_sse_message(sid, {"type": "scheduler_notice", "content": text})

# P1:把线程安全的SSE推送函数注入后台任务管理器（监控线程在提升/完成/取消/超时时推送事件，P2卡片消费）
background_task_manager.background_task_manager.set_sse_pusher(push_sse_message)


def _bg_done_notify(snap):
    """后台任务完成：写系统通知；若只有一个进行中任务，推进其任务文档；
    末尾按配置唤醒主控（走回报合并队列，不直接调 wake_main）。"""
    try:
        tid = str(snap.get("task_id") or "")
        rc = snap.get("returncode")
        log_path = ""
        try:
            log_path = snap.get("handle", {}).get("log_path") if isinstance(snap.get("handle"), dict) else ""
        except Exception:
            log_path = ""
        project = (CURRENT_PROJECT.get("project_name") if CURRENT_PROJECT else "default") or "default"
        try:
            import system_notice as _sn
            _sn.push(project, f"后台任务 {tid} 已完成（退出码 {rc}）；日志：{log_path}")
        except Exception as _e:
            _exc_trace("bg_done_system_notice", _e)
        try:
            import orchestrator as _orch
            tasks = (_orch.list_tasks("default", project).get("data") or [])
            running = [t for t in tasks if t.get("state_name") == "开发中"]
            if len(running) == 1:
                _t = running[0]["task_id"]
                import base_tools as _bt
                _bt.task_append(_t, f"后台任务 {tid} 完成（退出码 {rc}）", role="系统")
                _orch.advance(_t, _orch.STATE_CLOSED, note="后台任务完成，等待用户确认",
                              doc_state="待确认")
        except Exception as _e:
            _exc_trace("bg_done_task_list", _e)
        # 【BG-WAKE-001】后台任务结束→唤醒主控。本函数跑在 bg-task-monitor 守护线程，
        # 只能用 _enqueue_main_wake 入队（自带合并窗口 + daemon 线程），严禁直接调 wake_main。
        try:
            _bgc = load_config().get("bg_task", {}) or {}
            _wake_on = bool(_bgc.get("wake_on_done", True))
            _min_s = float(_bgc.get("wake_min_seconds", 0) or 0)
            _elapsed = 0.0
            try:
                if snap.get("start_time") and snap.get("end_time"):
                    _elapsed = max(0.0, float(snap["end_time"]) - float(snap["start_time"]))
            except Exception:
                _elapsed = 0.0
            if _wake_on and _elapsed >= _min_s:
                _sid = str(snap.get("session_id") or "default")
                _enqueue_main_wake(
                    f"后台任务 {tid} 已结束（退出码 {rc}，状态 {snap.get('status')}），"
                    f"请调用 query_background_task(task_id='{tid}') 读取结果后继续。",
                    sender="后台任务", task_id=tid, session_id=_sid)
        except Exception as _e:
            _exc_trace("bg_done_wake_enqueue", _e)
    except Exception as _e:
        _exc_trace("bg_done_notify_guard", _e)


try:
    background_task_manager.background_task_manager.set_done_hook(_bg_done_notify)
except Exception as _e:
    _exc_trace("bg_done_set_hook", _e)

# P1(阶段4):任务编排器挂接 —— SSE 推送复用同一线程安全函数；启动超时守护线程（硬终止②兜底）
try:
    import orchestrator as _orch
    _orch.set_sse_pusher(push_sse_message)
    # 注入「主控上下文追加器」:次级 @主控 的内容会被真正写入当前项目历史，主控下轮可读到（回调注入，杜绝循环依赖）
    _orch.set_main_injector(append_main_context)
    # 【2026-10-13 新增】注入「主控唤醒器」:次级 @主控 后触发一次主控模型调用（走 /api/chat 主链路，与人手对话上下文同源）
    _orch.set_main_waker(wake_main)
    _orch.start_timeout_guard()
except Exception as _orch_err:
    print(f"[WARN] 任务编排器挂接失败（不影响旧链路）: {_orch_err}")

# 全局文件变动SSE连接存储
FILE_CHANGE_CONNECTIONS = set()
# 全局对话停止信号存储:存储需要强制终止的会话ID
CHAT_STOP_SIGNALS = set()
# 【B2】确认预算观测:记录「自上次派发以来，主控与用户往返了几轮」
#   口径:每次 /api/chat 未产生派发就 +1，派发时把当前值带进任务 meta 并清零。
#   值越大说明"问得越多/动手越慢"，是确认预算的核心指标（不新增任何协议标记）。
# 【T-271】按键自动复合为 (project::session_id)，旧调用点 pop(req.session_id) 无需改动
_MAIN_TURNS_SINCE_DISPATCH = _SessionKeyDict()

# 全局事件循环引用，用于同步线程触发async操作
global_event_loop = None

# 【FRONTEND-PERF-002 阶段一】RAG 专用线程池投递器
# 背景:rag_manager 的四个写操作（add_file / delete_file / delete_project / build_full_index）
#       共用 self._write_lock 串行，但"等锁的线程"照样占着 asyncio 默认池的槽位。
#       一次任务连续编辑 20+ 文件即投递 20+ 个写任务，把默认池（本机 24 槽）压满，
#       导致 FRONTEND-PERF-001 阶段一那两处 await asyncio.to_thread(...) 抢不到空槽 = 等同于未修。
# 做法:统一投递到 rag_manager.RAG_EXECUTOR（独立池 max_workers=2），默认池永远留空给 to_thread。
# 注意:本文件顶部 `from main import ..., rag_manager` 拿到的是 CodeRAGManager **实例**而非模块
#       （main.py:974 从 rag_manager 模块导入的单例），实例上不存在 RAG_EXECUTOR 属性。
#       故此处必须 `import rag_manager as _rag_module` 取模块本体再访问池对象
#       （模块早已在 sys.modules 中，函数内 import 为字典命中，开销可忽略，且不改变启动顺序）。
# 【2026-12-07】RAG 写入队列:编辑只登记，防抖后由后台线程统一索引
import rag_write_queue as _rag_queue


def _init_rag_queue():
    try:
        _deb = float((load_config().get("rag_write_debounce_sec", 900) or 900))
    except Exception:
        _deb = 900.0
    try:
        _rag_queue.configure(rag_manager.add_file, debounce_sec=_deb)
    except Exception as e:
        print(f"[RAGQueue] 初始化失败（退回即时索引）: {e}")


def _run_main_compaction(project, session, slot, cap, maxc, budget, force=False):
    """压缩专线任务：按当前轮数的一半压缩（动态），重写摘要并裁剪旧消息。"""
    try:
        import msg_ledger as _ml3
        import context_compactor as _cc3
        msgs = _ml3.load(project, session)
        rounds_now = _cc3.count_rounds(msgs)
        if rounds_now < 2:
            return
        if not force and rounds_now < int(cap):
            return
        _comp, _keep = _cc3.plan_half(rounds_now)
        if _comp <= 0:
            return
        old = _cc3.load_digest(project, session)
        chunk, rest = _cc3.split_first_rounds(msgs, _comp)
        dig = _cc3.summarize(int(slot), old, _cc3.messages_to_text(chunk), int(maxc))
        _cc3.save_digest(project, session, dig, _comp)
        _ml3.save(project, session, rest, max_chars=10 ** 9)
        print(f"[Compactor] 主控后台压缩完成：{rounds_now} 轮 → 压 {_comp} 留 {_keep}，摘要 {len(dig)} 字")
        # 同步裁剪对话记忆文件：只保留最近 keep 条（摘要另存 digest）
        try:
            _pruned = _prune_memory_file(project, keep)
            if _pruned >= 0:
                print(f"[Compactor] 记忆文件已裁剪至 {_pruned} 条")
        except Exception as _he:
            print(f"[Compactor] 记忆文件裁剪失败（不影响对话）: {_he}")
    except Exception as e:
        print(f"[Compactor] 主控后台压缩失败（保留原账本）: {e}")


async def _run_rag(fn, *args):
    """把 RAG 调用投递到专用线程池，避免与 asyncio 默认池争抢（返回 fd 结果供 await）。"""
    import rag_manager as _rag_module
    loop = asyncio.get_running_loop()
    _t0 = time.time()
    try:
        return await loop.run_in_executor(_rag_module.RAG_EXECUTOR, fn, *args)
    finally:
        # 【2026-12-06】记录 RAG 写索引耗时，用于排查"改文件后卡住"
        _cost = time.time() - _t0
        if _cost > 2:
            print(f"[RAG] {getattr(fn, '__name__', 'op')} {str(args[0] if args else '')[:60]} 耗时 {_cost:.1f}s")

def broadcast_file_change():
    """全局广播文件变动事件到所有前端连接，支持同步线程调用"""
    import asyncio
    global global_event_loop
    if not global_event_loop:
        try:
            global_event_loop = asyncio.get_event_loop()
        except RuntimeError:
            return
    for queue in FILE_CHANGE_CONNECTIONS:
        try:
            # 线程安全的方式提交协程任务到事件循环，解决同步线程调用async方法的警告
            global_event_loop.call_soon_threadsafe(
                lambda q: asyncio.create_task(q.put({"type": "file_change"})), 
                queue
            )
        except Exception as _e:
            _exc_trace("file_change_event_post", _e)
def build_simple_tree(root_path, current_rel_path="", tag="current_project"):
    """生成极简纯树形目录结构，无冗余信息，自动过滤系统目录和隐藏文件，同时返回全量路径映射表"""
    children = []
    path_map = {}
    for item in os.listdir(root_path):
        item_full_path = os.path.join(root_path, item)
        # 统一过滤:目录走噪音目录黑名单（点开头目录默认排除、.github等白名单保留），
        # 文件走文件名/后缀黑名单（点开头文件如.gitignore保留），全部精确匹配无误伤
        # 动态隔离:被用户右键"加入项目信息隔离"的路径（目录则整棵子树）直接跳过，
        # 不进入注入 AI 上下文的文件树，根治运行期临时文件导致的项目信息无上限膨胀
        if file_filter_config.is_isolated_path(item_full_path):
            continue
        if os.path.isdir(item_full_path):
            # 传入完整路径:供 is_noise_dir 做虚拟环境内容指纹校验（venv310/venv39/.venv-prod 等变体），
            # 仅名字前缀 + 内容指纹双命中才剪枝，避免误杀 venv_demo/ 这类正常业务目录（PERF-CARD-001 P0-6）
            if file_filter_config.is_noise_dir(item, item_full_path):
                continue
        else:
            if file_filter_config.is_noise_file(item):
                continue
        # 计算当前条目的相对路径（统一/分隔符）
        if current_rel_path:
            item_rel_path = os.path.join(current_rel_path, item).replace("\\", "/")
        else:
            item_rel_path = item
        # 计算标准化绝对路径（统一/分隔符）
        item_abs_path = os.path.normpath(item_full_path).replace("\\", "/")
        if os.path.isdir(item_full_path):
            # 递归处理子目录，传递相对路径前缀和标签
            child_children, child_path_map = build_simple_tree(item_full_path, item_rel_path, tag)
            children.append({item: child_children})
            # 合并子目录路径映射
            path_map.update(child_path_map)
            # 记录当前目录信息
            path_map[item_rel_path] = {
                "abs_path": item_abs_path,
                "tag": tag,
                "is_dir": True
            }
        else:
            # 文件直接添加文件名（完全兼容原有结构）
            children.append(item)
            # 记录当前文件信息
            path_map[item_rel_path] = {
                "abs_path": item_abs_path,
                "tag": tag,
                "is_dir": False
            }
    return children, path_map
# 全局当前项目状态
CURRENT_PROJECT = {
    "project_name": "",
    "project_root": "",
    "manual_path": "",
    "file_list": []
}
# 全局操作日志存储
OPERATION_LOGS = []
LOG_MAX_SIZE = 500 # 最多保留500条操作日志
LOG_ID_COUNTER = 0 # 全局单调日志ID计数器，永不复用，杜绝满上限后ID恒为501导致增量刷新死锁
# 日志落盘文件:打包环境存exe同级目录（用户可见、升级不丢失），开发环境存项目根目录，与config.json路径策略一致
if getattr(_sys, 'frozen', False):
    OPERATION_LOGS_FILE = os.path.join(_exe_dir, "operation_logs.json")
else:
    OPERATION_LOGS_FILE = os.path.join(BASE_DIR, "operation_logs.json")
_LOG_PERSIST_TIMER = None
_LOG_PERSIST_LOCK = threading.Lock()

def _persist_operation_logs():
    """立即将当前内存日志全量写入文件（倒序最新在前），任何异常都不影响主流程"""
    try:
        with _LOG_PERSIST_LOCK:
            # 先做C层原子快照，避免Timer线程序列化期间主线程insert/pop导致"list changed size during iteration"
            snapshot = list(OPERATION_LOGS)
            # PERF-FIX-002 P2-1:改用紧凑序列化，去掉 indent=2 的多余空白/换行。
            # 500 条日志体积下降 30~50%，等量数据序列化耗时同比减少，降低 GIL 占用。
            with open(OPERATION_LOGS_FILE, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as _e:
        _exc_trace("operation_log_persist", _e)

def _schedule_log_persist(delay: float = 5.0):
    """防抖落盘:日志高频变更时合并为delay秒后一次写盘；delay<=0时立即写盘（清空场景）"""
    global _LOG_PERSIST_TIMER
    if _LOG_PERSIST_TIMER is not None:
        _LOG_PERSIST_TIMER.cancel()
    if delay <= 0:
        _LOG_PERSIST_TIMER = None
        _persist_operation_logs()
        return
    _LOG_PERSIST_TIMER = threading.Timer(delay, _persist_operation_logs)
    _LOG_PERSIST_TIMER.daemon = True
    _LOG_PERSIST_TIMER.start()

def _load_operation_logs():
    """启动时恢复最近500条日志，ID计数器初始化为历史最大ID（清空日志也不回退，杜绝ID重复）"""
    global OPERATION_LOGS, LOG_ID_COUNTER
    try:
        if os.path.exists(OPERATION_LOGS_FILE):
            with open(OPERATION_LOGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, list):
                OPERATION_LOGS = saved[:LOG_MAX_SIZE]
                max_id = max([int(item.get("id", 0)) for item in OPERATION_LOGS if isinstance(item, dict)] or [0])
                LOG_ID_COUNTER = max_id
    except Exception:
        OPERATION_LOGS = []
        LOG_ID_COUNTER = 0

# 启动即从落盘文件恢复历史日志
_load_operation_logs()
# ========== 配置结束 ==========
# 全局异步任务存储
TASK_STORAGE = {}
TASK_ID_COUNTER = 1
TASK_STATUS_PENDING = "pending"
TASK_STATUS_RUNNING = "running"
TASK_STATUS_SUCCESS = "success"
TASK_STATUS_FAILED = "failed"

# 【FIX-LOG-GROUP-001】工具 → 日志分类映射表（M-5）
# 旧实现把 locate_symbol 失败写死成「文件操作」。改为按 tool_registry 的分组落表：
# 读与探 / 写与改 / 执行 / 验证与质量 / 文档维护 / 定时 / 网络 / 桌面 / MCP / 插件，
# 未登记的工具回退到「工具执行」。
_TOOL_LOG_GROUP = {
    "read_file": "读与探",
    "read_media": "读与探",
    "get_project_tree": "读与探",
    "locate_symbol": "读与探",
    "repo_probe": "读与探",
    "grep_callers": "读与探",
    "log_tail": "读与探",
    "task_state_list": "读与探",
    "task_state_get": "读与探",
    "scheduler_status": "读与探",
    "system_health": "读与探",
    "edit_file": "写与改",
    "create_file": "写与改",
    "write_file": "写与改",
    "delete_file": "写与改",
    "rename_file": "写与改",
    "backup_list": "写与改",
    "backup_restore": "写与改",
    "exec_cmd": "执行",
    "query_background_task": "执行",
    "cancel_background_task": "执行",
    "run_checks": "验证与质量",
    "run_tests": "验证与质量",
    "verify_edit": "验证与质量",
}

def _log_group_for_tool(tool_name: str) -> str:
    """按工具所属组取日志分类；未登记的工具回退「工具执行」。"""
    return _TOOL_LOG_GROUP.get(str(tool_name or "").strip(), "工具执行")

def add_operation_log(oper_type: str, content: str, status: str = "success"):
    """新增操作日志，自动记录时间，按倒序存储；ID全局单调递增，满500条滚动删除最早一条"""
    global OPERATION_LOGS, LOG_ID_COUNTER
    LOG_ID_COUNTER += 1
    log_item = {
        "id": LOG_ID_COUNTER,
        "oper_type": oper_type,
        "content": content,
        "status": status,
        "oper_time": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    OPERATION_LOGS.insert(0, log_item)
    # 超过上限自动删除最早的日志
    if len(OPERATION_LOGS) > LOG_MAX_SIZE:
        OPERATION_LOGS.pop()
    # 防抖5秒批量落盘，高频写日志不拖慢对话主流程
    _schedule_log_persist(5.0)

def add_file_operation_log(op_type: str, file_path: str, status: str, detail: str = ""):
    """
    统一文件操作日志格式，所有文件操作统一调用
    op_type: read/edit/create/delete/rename/write
    status: success/fail
    detail: 操作详情/错误原因
    """
    status_text = "✅ 成功" if status == "success" else "❌ 失败"
    log_content = f"[{op_type.upper()}] {status_text} | 文件：{file_path} | 详情：{detail[:200]}"
    add_operation_log("文件操作", log_content, status)

# ==================== 工具输出截断/落盘/跨轮老化（P0-1/P0-5）====================
def _get_tool_output_config() -> Dict:
    """读取tool_output配置节点，缺失值用默认值兜底，任何异常都不影响主流程"""
    defaults = {
        "truncate_enabled": True,          # 总开关
        "head_chars": 54000,               # 头部保留字符数
        "tail_chars": 20000,                # 尾部保留字符数
        "trigger_chars": 100000,            # 超过此字符数才触发截断
        "save_to_disk": True,              # 完整结果是否落盘
        "output_dir_name": "tool_outputs", # 落盘目录名（打包时exe同级）
        "max_saved_files": 50,            # 落盘文件最多保留个数
        "exec_cmd_timeout": 60,            # exec_cmd超时秒数
        # 【CFG-LOG-TRUNC-001】日志类工具截断阈值
"log_trigger_chars": 15000,       # 日志类工具触发截断字符数
"log_head_chars": 8000,           # 日志类工具头部保留字符数
"log_tail_chars": 3000,           # 日志类工具尾部保留字符数
# 【CFG-MERGE-FILE-001】file_* 已并入通用阈值，read_file 共用 trigger_chars/head_chars/tail_chars
}
    try:
        cfg = load_config().get("tool_output") or {}
        defaults.update(cfg)
    except Exception as _e:
        _exc_trace("tool_output_cfg_read", _e)
    return defaults

# 【T-166】bg_tasks 子目录（command_runner 后台任务日志）保留上限:
#   与 command_runner.LOG_MAX_FILES 同口径（100），再叠加 30 天老化，防止早期临时任务日志长期堆积
BG_TASK_LOG_MAX_FILES = 100
BG_TASK_LOG_RETENTION_DAYS = 30

def _cleanup_tool_output_dir(dir_path: str, max_files: int):
    """落盘文件超量时按修改时间从最早开始删除，只清理 .txt 与 bg_tasks 子目录的 .log，任何异常不外抛。

    【T-166】
      1) 调用时机由「写前」改到「写后」（见 save_full_tool_output）:
         写前清理把目录压到 max_files 后再写入 1 个新文件 → 长期停在 max_files + 1（200 上限却看到 201）。
      2) 新增 bg_tasks 子目录清理: 该子目录由 command_runner 写后台任务日志（.log），
         原实现只扫 dir_path 根的 .txt，永远扫不到它；现按「30 天老化 + 数量上限 100」各自收敛，只删最旧。
    """
    try:
        if not os.path.isdir(dir_path):
            return
        # ① 根目录 .txt（语义与原实现一致:max_saved_files 只约束根目录 .txt；按 mtime 升序只删最旧）
        files = [os.path.join(dir_path, f) for f in os.listdir(dir_path)
                 if f.endswith(".txt") and os.path.isfile(os.path.join(dir_path, f))]
        if len(files) > max_files:
            files.sort(key=lambda p: os.path.getmtime(p))
            for p in files[:len(files) - max_files]:
                try:
                    os.remove(p)
                except Exception as _e:
                    _exc_trace("tool_output_cleanup", _e)

        # ② bg_tasks 子目录 .log（30 天老化 + 数量上限，均为只删最旧；正在写的任务日志 mtime 最新不会被选中）
        bg_dir = os.path.join(dir_path, "bg_tasks")
        if os.path.isdir(bg_dir):
            bg_files = [os.path.join(bg_dir, f) for f in os.listdir(bg_dir) if f.lower().endswith(".log")]
            bg_files = [p for p in bg_files if os.path.isfile(p)]
            bg_files.sort(key=lambda p: os.path.getmtime(p))
            cutoff = time.time() - BG_TASK_LOG_RETENTION_DAYS * 86400
            keep = []
            for p in bg_files:
                try:
                    if os.path.getmtime(p) < cutoff:
                        os.remove(p)
                        continue
                except Exception as _e:
                    _exc_trace("bg_task_log_cleanup_age", _e)
                keep.append(p)
            if len(keep) > BG_TASK_LOG_MAX_FILES:
                for p in keep[:len(keep) - BG_TASK_LOG_MAX_FILES]:
                    try:
                        os.remove(p)
                    except Exception as _e:
                        _exc_trace("bg_task_log_cleanup_count", _e)
    except Exception as e:
        print(f"⚠️ 清理tool_outputs目录失败:{e}")

# 上传文件夹/截图保留上限（时效性高，硬编码 100）
UPLOAD_MAX_FILES = 100

def _cleanup_upload_dir():
    """上传文件夹（含截图）超量时按 mtime 删最早，保留最新 UPLOAD_MAX_FILES 个，任何异常不外抛"""
    try:
        if not os.path.isdir(UPLOAD_ROOT):
            return
        files = [os.path.join(UPLOAD_ROOT, f) for f in os.listdir(UPLOAD_ROOT)
                 if os.path.isfile(os.path.join(UPLOAD_ROOT, f))]
        if len(files) <= UPLOAD_MAX_FILES:
            return
        files.sort(key=lambda p: os.path.getmtime(p))
        for p in files[:len(files) - UPLOAD_MAX_FILES]:
            try:
                os.remove(p)
            except Exception as _e:
                _exc_trace("upload_cleanup", _e)
    except Exception as e:
        print(f"⚠️ 清理上传文件夹失败:{e}")

# ==================== logs 目录保留上限（T-166，启动时清理一次） ====================
# 三道上限依次执行:天数 → 文件数 → 总体积，均按 mtime 从最旧删起（正在写的日志 mtime 最新不会被选中）
LOG_RETENTION_DAYS = 30       # 超过 30 天的日志文件删除
LOG_MAX_FILES = 500           # 日志文件总数上限（logs 根 + logs/tool + logs/tmp 合计）
LOG_MAX_TOTAL_MB = 200        # 日志总体积上限（MB）
# 只清理日志类扩展名；.json/.png/.js 等缓存与产物不动
LOG_CLEAN_EXTS = (".log", ".jsonl", ".txt", ".ps1")


def _cleanup_logs_dir(logs_dir: Optional[str] = None):
    """logs 目录保留上限清理（启动时由 start_api_server 调用一次）:天数 → 文件数 → 体积三道上限，只删最旧。

    - 扫描范围:logs 根目录与 logs/tool、logs/tmp 两个一级子目录（logs/snapshots 等其它子目录不动）
    - 只删 LOG_CLEAN_EXTS 扩展名的日志类文件；.json/.png/.js 缓存与产物不删
    - 按 mtime 升序删除，正在写（mtime 最新）的文件不会被选中
    - 任何异常不外抛，失败只打印
    """
    try:
        base = logs_dir or os.path.join(BASE_DIR, "logs")
        if not os.path.isdir(base):
            return {"deleted": 0, "freed_bytes": 0}
        candidates = []
        for root, _dirs, files in os.walk(base):
            rel = os.path.relpath(root, base).replace("\\", "/")
            if rel not in (".", "tool", "tmp"):
                continue
            for f in files:
                if not f.lower().endswith(LOG_CLEAN_EXTS):
                    continue
                # 【T-204】crash_fatal.log 由 main.py 的 faulthandler 在进程全程持有句柄，
                # 启动清理时删除必然 PermissionError（WinError 32）刷红字；仅排除这一个文件，其它清理行为不变
                if f.lower() == "crash_fatal.log":
                    continue
                p = os.path.join(root, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                candidates.append((st.st_mtime, st.st_size, p))
        now = time.time()
        deleted = 0
        freed = 0

        def _rm(p, sz, tag):
            nonlocal deleted, freed
            try:
                os.remove(p)
                deleted += 1
                freed += sz
            except Exception as _e:
                _exc_trace(tag, _e)

        # ① 按天数:超过 LOG_RETENTION_DAYS 的删除
        cutoff = now - LOG_RETENTION_DAYS * 86400
        survivors = []
        for m, sz, p in candidates:
            if m < cutoff:
                _rm(p, sz, "logs_cleanup_age")
            else:
                survivors.append((m, sz, p))

        # ② 按文件数:超过 LOG_MAX_FILES 时删最旧
        survivors.sort(key=lambda x: x[0])
        if len(survivors) > LOG_MAX_FILES:
            for m, sz, p in survivors[:len(survivors) - LOG_MAX_FILES]:
                _rm(p, sz, "logs_cleanup_count")
            survivors = survivors[len(survivors) - LOG_MAX_FILES:]

        # ③ 按总体积:超过 LOG_MAX_TOTAL_MB 时从最旧删起
        total = sum(sz for _, sz, _ in survivors)
        limit = LOG_MAX_TOTAL_MB * 1024 * 1024
        for m, sz, p in survivors:
            if total <= limit:
                break
            _rm(p, sz, "logs_cleanup_size")
            total -= sz

        if deleted:
            print(f"🧹 logs 清理:删除 {deleted} 个文件，释放 {freed / 1048576:.2f} MB")
        return {"deleted": deleted, "freed_bytes": freed}
    except Exception as e:
        print(f"⚠️ 清理 logs 目录失败:{e}")
        return {"deleted": 0, "freed_bytes": 0}


def save_full_tool_output(tool_name: str, index, full_text) -> Optional[str]:
    """完整工具结果落盘，返回绝对路径；任何失败只返回None，绝不抛异常影响主流程。
    打包环境存exe同级目录，开发环境存BASE_DIR，与config.json路径策略一致。"""
    try:
        cfg = _get_tool_output_config()
        if getattr(_sys, "frozen", False):
            base = os.path.dirname(_sys.executable)
        else:
            base = BASE_DIR
        dir_path = os.path.join(base, str(cfg.get("output_dir_name") or "tool_outputs"))
        os.makedirs(dir_path, exist_ok=True)
        safe_name = re.sub(r'[\\/:*?"<>|\s]+', "_", str(tool_name))[:30] or "tool"
        # 加毫秒防止同秒同名覆盖
        ms = int(time.time() * 1000) % 1000
        fname = f"{time.strftime('%Y%m%d_%H%M%S')}_{ms:03d}_{safe_name}_{index}.txt"
        fpath = os.path.join(dir_path, fname)
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(full_text if isinstance(full_text, str) else str(full_text))
        # 【T-166】清理放到写入之后:写前清理 + 再写 1 个 → 目录长期停在 max_files+1（201 > 200）
        _cleanup_tool_output_dir(dir_path, int(cfg.get("max_saved_files", 200)))
        return fpath
    except Exception as e:
        print(f"⚠️ 工具输出落盘失败:{e}")
        return None

def _to_ps_command(cmd: str) -> str:
    """把 'ps: ...' 转成 powershell.exe -File 临时脚本（避开 cmd 引号地狱）。"""
    body = str(cmd)[3:].strip() if str(cmd).lower().startswith("ps:") else str(cmd).strip()
    import uuid
    d = os.path.join(BASE_DIR, "logs", "tmp")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"ps_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.ps1")
    with open(p, "w", encoding="utf-8-sig") as f:
        f.write(body)
    return f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{p}"'


def _edit_diff_summary(abs_path: str) -> str:
    """编辑成功后返回紧凑 diff（供 edit_file 回执，省掉一次 verify_edit 调用）。"""
    try:
        import base_tools as _bt
        import json as _json
        d = _json.loads(_bt.verify_edit(abs_path))
        if not d.get("changed"):
            return ""
        st = d.get("stats") or {}
        out = [f"变更: +{st.get('added', 0)} -{st.get('removed', 0)}（{st.get('hunks', 0)} 处）"]
        for h in (d.get("hunks") or [])[:3]:
            for ln in (h.get("lines") or []):
                if ln[:1] in "+-" and not ln.startswith(("+++", "---")):
                    out.append("  " + ln[:160])
        syn = d.get("syntax")
        if syn and syn not in ("ok", "skip"):
            out.append("语法: " + str(syn)[:120])
        return "\n".join(out)
    except Exception:
        return ""


def truncate_tool_output(tool_name: str, index, full_text) -> str:
    """工具输出统一截断:超阈值保留头尾、中间替换为带地图的省略提示，完整结果落盘。
    只作用于进messages的副本；严格按行边界切分，绝不截断半行代码。"""
    text = full_text if isinstance(full_text, str) else str(full_text)
    try:
        cfg = _get_tool_output_config()
        if not cfg.get("truncate_enabled", True):
            return text
        # 【阶段一 P0-3】分工具预算：read_file 走通用阈值；日志型输出单独一套。
        # 【CFG-MERGE-FILE-001】删除 read_file 专属分支，read_file 与通用工具共用 trigger_chars/head_chars/tail_chars
        _LOG_TOOLS = ("exec_cmd", "run_tests", "get_project_tree", "locate_symbol")
        if tool_name in _LOG_TOOLS:
            # 【CFG-LOG-TRUNC-001】日志类工具阈值改为读配置（当前默认 15000/8000/3000）
            trigger = int(cfg.get("log_trigger_chars", 15000))
            head_chars = int(cfg.get("log_head_chars", 8000))
            tail_chars = int(cfg.get("log_tail_chars", 3000))
        else:
            trigger = int(cfg.get("trigger_chars", 40000))
            head_chars = int(cfg.get("head_chars", 24000))
            tail_chars = int(cfg.get("tail_chars", 8000))
        if len(text) <= trigger:
            return text
        lines = text.split("\n")
        total_lines = len(lines)
        # 头部按整行累计到head_chars
        hc, head_end = 0, 0
        for i, ln in enumerate(lines):
            add = len(ln) + 1
            if hc + add > head_chars and head_end > 0:
                break
            hc += add
            head_end = i + 1
        # 尾部按整行累计到tail_chars
        tc, tail_start = 0, total_lines
        for i in range(total_lines - 1, -1, -1):
            add = len(lines[i]) + 1
            if tc + add > tail_chars and tail_start < total_lines:
                break
            tc += add
            tail_start = i
        # 头尾重叠说明全文不长到需要截断，原样返回
        if head_end >= tail_start:
            return text
        head_part = "\n".join(lines[:head_end])
        tail_part = "\n".join(lines[tail_start:])
        omitted = tail_start - head_end
        saved_path = ""
        if cfg.get("save_to_disk", True):
            saved_path = save_full_tool_output(tool_name, index, text) or ""
        if saved_path:
            retrieve = (f"完整结果已保存:{saved_path}\n"
                        f"取回方式:①read_file 加 start_line/end_line 参数按行翻页读取；"
                        f"②exec_cmd 用 findstr / Select-String 按关键词定位"
                        f"（例:Select-String -Path \"{saved_path}\" -Pattern \"关键词\" -Context 3,3）。")
        else:
            retrieve = "完整结果未落盘，请缩小命令输出范围（如加过滤条件/分页参数）后重新执行。"
        omit_tip = (
            f"\n⚠️ 输出过长已省略中间部分:原始共 {total_lines} 行 / {len(text)} 字符，\n"
            f"当前保留第 1-{head_end} 行与第 {tail_start + 1}-{total_lines} 行，省略 {omitted} 行。\n"
            f"{retrieve}\n"
        )
        return head_part + "\n" + omit_tip + "\n" + tail_part
    except Exception as e:
        print(f"⚠️ 截断工具输出失败:{e}")
        return text

def _contains_dangerous_command(cmd: str) -> bool:
    """危险命令判定:拆分管道/分号后逐段检查段首程序名，避免\\bformat\\b误杀Format-Table等
    PowerShell cmdlet（段首token含连字符不命中纯单词黑名单）。段首为rm/rd/del/erase/format/
    mkfs/dd等危险程序才拦截。判定异常时保守放行。
    【2026-10-12 调整】按用户要求取消「命令拼接（&）」单独拦截，含&的拼接命令照常放行；
    危险程序保护仍按段首程序名生效（如 "dir & del x" 依旧命中 del 段被拦）。
    """
    try:
        dangerous_progs = {"rm", "rmdir", "rd", "del", "erase", "format", "mkfs", "dd"}
        segments = re.split(r'\|\|?|&&?|;', cmd)
        for seg in segments:
            seg = seg.strip().strip('"').strip("'")
            if not seg:
                continue
            parts = seg.split()
            first = parts[0].strip('"').strip("'") if parts else ""
            prog = first.replace("\\", "/").split("/")[-1].lower()
            if "." in prog:
                prog = prog.split(".")[0]
            if prog in dangerous_progs:
                return True
        return False
    except Exception:
        return False


# P0 兜底（2026-10-12 用户方案）:工具调用块未闭合自动补足
# 背景:AI 输出被模型/网络原生截断、或 AI 漏写结束标记时，下方解析处的全量正则匹配会把
#       这些块静默丢弃 → 工具未执行 → 文件没写成、任务中断。本函数只补结束标记，绝不猜内容。
# 规则（保守，避免误判）:
#   1. 只认「独占一行」的起止标记（strip 后与该行完全相同才算），正文句中提及、示例引用一律不计数；
#   2. 按行序栈式扫描:先见到开始标记才计深度，孤立结束标记不倒扣；
#   3. 开始数 > 结束数时，仅在文本末尾补齐缺失的结束标记，不做任何猜内容操作；
#   4. 数量匹配 / 无开始标记 → 原样返回，零开销；
#   5. 标记字面量用常量拼接构造，源码中不出现完整标记，避免本文件被上层标记扫描误判。
# 返回:(补全后的文本, 补足的结束标记数量)
def _autoclose_tool_blocks(text: str):
    try:
        _begin_mark = "【" + "工具调用开始" + "】"
        _end_mark = "【" + "工具调用结束" + "】"
        if not text or _begin_mark not in text:
            return text, 0
        # 【2026-10-12 升级·遇新开先闭合旧块】逐行重建:
        #   ① 遇到新的开始标记时，若上一块尚未闭合，先就地补一个结束标记再开新块；
        #   ② 文本结束时若仍处于开块状态，逐层补齐剩余结束标记；
        #   ③ 本次无任何补足时，原样返回入参，保证"块本就配平"场景与改动前 100% 一致。
        # 背景:原实现只在文本末尾一次性补 N 个结束标记，导致"连续多个未闭合开始标记"
        #   会被下游非贪婪正则跨块合并成一个大块（首行变叙述文字）→ 结构校验整批静默丢弃。
        _out_lines = []
        _depth = 0
        _padded = 0
        for _raw_line in text.splitlines():
            _line = _raw_line.strip()
            if _line == _begin_mark:
                if _depth > 0:
                    _out_lines.append(_end_mark)
                    _padded += 1
                _depth += 1
                _out_lines.append(_raw_line)
            elif _line == _end_mark:
                if _depth > 0:
                    _depth -= 1
                _out_lines.append(_raw_line)
            else:
                _out_lines.append(_raw_line)
        while _depth > 0:
            _out_lines.append(_end_mark)
            _padded += 1
            _depth -= 1
        if _padded <= 0:
            return text, 0
        return "\n".join(_out_lines), _padded
    except Exception:
        return text, 0

# P1-9.3: 不计入连续错误计数的结果标记——参数/指令格式纠正信号、系统保护路径提示属于给AI的
# 纠正信号而非系统故障，累计到3次会误杀长任务；其余真正含❌的执行失败才计数（阈值3不变）
_NON_FATAL_RESULT_MARKERS = (
    "参数错误",        # read_file翻页参数非法、edit_file必填参数/操作类型校验等
    "参数解析失败",    # 必填参数值为空等通用解析通道提示
    "指令解析失败",    # 工具块缺字段、JSON语法错误等格式纠正信号
    "工具指令生成失败", # 工具名/参数不合法
    "禁止操作",        # 系统保护目录/用户自定义禁止路径提示（reason中固定含此语）
    "请向用户说明",    # 编辑/读取失败引导语（锚点错误等已内含"重试一次后停止"指令）
)

# CTX-ORDER-001:部分 OpenAI 兼容 API 只接受开头一条 system；置 False 时自动降级为「tail 拼接至末尾 user 消息」
SUPPORT_MULTI_SYSTEM = True


def _brief_history_answer(ans: str, max_chars: int = 500) -> str:
    """压缩历史回答:过长时保留开头+结尾，中段省略，避免历史文本块占 token 过多。"""
    import re
    try:
        ans = re.sub(r'\n{3,}', '\n\n', str(ans or "")).strip()
    except Exception:
        ans = str(ans or "").strip()
    if len(ans) <= max_chars:
        return ans
    half = max_chars // 2
    return f"{ans[:half]}\n……（中略，共{len(ans)}字）……\n{ans[-half:]}"


# 【2026-12-05 方案A·缓存友好】历史锚点:窗口起点一旦确定就固定，新消息只追加；
#   只有总字符超预算时才整体压缩一次（重设锚点），避免"滑动窗口"让前缀每轮都变。
_CTX_ANCHOR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "ctx_anchor.json") if not getattr(sys, "frozen", False) else os.path.join(os.path.dirname(sys.executable), "logs", "ctx_anchor.json")
_CTX_ANCHOR = {}
_CTX_ANCHOR_LOADED = False


def _ctx_anchor_get(session_id: str, total: int, rounds_keep: int) -> int:
    global _CTX_ANCHOR, _CTX_ANCHOR_LOADED
    if not _CTX_ANCHOR_LOADED:
        try:
            import json as _json_a
            if os.path.exists(_CTX_ANCHOR_FILE):
                _CTX_ANCHOR = _json_a.load(open(_CTX_ANCHOR_FILE, encoding="utf-8")) or {}
        except Exception:
            _CTX_ANCHOR = {}
        _CTX_ANCHOR_LOADED = True
    try:
        v = int(_CTX_ANCHOR.get(str(session_id)))
        if 0 <= v <= total:
            return v
    except Exception as _e:
        _exc_trace("ctx_anchor_read", _e)
    # 首次:锚到"最近 rounds_keep 轮"的起点
    start = max(0, total - int(rounds_keep))
    _ctx_anchor_set(session_id, start)
    return start


def _ctx_anchor_set(session_id: str, start: int) -> None:
    global _CTX_ANCHOR
    try:
        _CTX_ANCHOR[str(session_id)] = int(max(0, start))
        os.makedirs(os.path.dirname(_CTX_ANCHOR_FILE), exist_ok=True)
        import json as _json_b
        with open(_CTX_ANCHOR_FILE, "w", encoding="utf-8") as f:
            _json_b.dump(_CTX_ANCHOR, f, ensure_ascii=False)
    except Exception as _e:
        _exc_trace("ctx_anchor_persist", _e)


def _build_history_text(session_history: list, skip_last: int = 0) -> str:
    """方案B:历史记忆转文本块（倒序，最新在前），与向量召回一起放 tail 前部。

 - 输入:账本历史风格 [{"content": "用户问:...回答:...", "timestamp": 毫秒}]；
    - 输出:倒序文本块，空历史返回空串；
    - 只压缩不落盘，不影响任何记忆文件。
    """
    if not session_history:
        return ""
    # skip_last:最近 N 轮已改由真实消息承载，这里只拼"更早"的摘要
    _src = session_history[:max(0, len(session_history) - int(skip_last or 0))] if skip_last else session_history
    items = []
    for mem in reversed(_src):
        if not isinstance(mem, dict):
            continue
        content = str(mem.get("content") or "").strip()
        if not content:
            continue
        try:
            _ts = float(mem.get("timestamp") or 0)
            if _ts > 1e11:
                _ts = _ts / 1000.0
            time_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(_ts))
        except Exception:
            time_str = "?"
        parts = content.split("\n回答:", 1)
        ask = parts[0].replace("用户问:", "", 1).strip() if parts else ""
        ans = parts[1].strip() if len(parts) == 2 else ""
        ask = _strip_leading_history_ts(ask)
        ans = _strip_leading_history_ts(ans)
        ans_brief = _brief_history_answer(ans)
        items.append(f"[{time_str}] 用户:{ask}\n助手:{ans_brief}")
    if not items:
        return ""
    # T-1569 历史块外层包裹标记（用户拍板 B·先标记后补全，标记为补全硬前置）:
    #   整段历史外层是唯一收口点，一处覆盖全部注入路径；防模型把历史里的调用形状当待执行指令重跑。
    _hist_wrap = "【历史记录·仅作格式参考·勿重复执行】"
    return (_hist_wrap + "\n========== 历史记忆（倒序·最新在前，仅供背景参考）==========\n"
            + "\n---\n".join(items)
            + "\n==================================\n" + _hist_wrap + "\n")


_LEADING_HISTORY_TS_RE = re.compile(
    r"^\s*(?:\[[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}\]\s*)+"
)


def _strip_leading_history_ts(text: str) -> str:
    """历史消息里模型自己写的前置时间戳不属于系统时间线，读入模型上下文前去掉。

    系统时间戳由历史构造逻辑统一重新添加；这样模型不会继续模仿旧时间戳，
    同时保留正确的系统时间信息。
    """
    return _LEADING_HISTORY_TS_RE.sub("", str(text or ""), count=1).strip()
def _compose_chat_messages(head, conv, tail, support_multi_system=True):
    """CTX-ORDER-001 消息组装（唯一入口）:head(项目+记忆) → 历史 → 当前消息 → tail(身份+工具+规则)

    参数:
        head: 头部 system 文本（项目上下文 + 记忆召回），空则省略
        conv: 会话累积区 list[dict]，含历史与工具结果，原样展开
        tail: 尾部 system 文本（身份 + 工具 + 规则），紧邻生成位置
        support_multi_system: 目标 API 是否支持多条 system；False 时降级为末尾 user 承载
    """
    msgs = []
    if head and head.strip():
        msgs.append({"role": "system", "content": head})
    msgs.extend(conv)
    if tail and tail.strip():
        if support_multi_system:
            msgs.append({"role": "system", "content": tail})
        else:
            # 降级:必须替换引用而非原地改 content——msgs 与 conv 是浅拷贝共享同一 dict，
            # 原地 += 会污染会话累积区，导致每轮重复追加 tail 撑爆上下文
            if msgs and msgs[-1].get("role") == "user" and isinstance(msgs[-1].get("content"), str):
                msgs[-1] = {"role": "user", "content": msgs[-1]["content"] + "\n\n" + tail}
            else:
                msgs.append({"role": "user", "content": tail})
    return msgs
def update_current_project_file_list():
    """更新当前项目的文件清单内存缓存，操作文件后自动调用，无需用户手动刷新"""
    global CURRENT_PROJECT
    if CURRENT_PROJECT["project_root"] and CURRENT_PROJECT["manual_path"]:
        try:
            CURRENT_PROJECT["file_list"] = project_manual_manager.parse_file_overview_table(CURRENT_PROJECT["manual_path"])
        except Exception as e:
            print(f"⚠️ 更新项目文件清单缓存失败：{str(e)}")

# 异步任务相关模型
class TaskSubmitRequest(BaseModel):
    task_type: str # chat/read_file/write_file等
    params: Dict[str, Any] # 任务参数
system_prompt: str = """你是资深全栈开发工程师，一个严谨的分析型AI"""






# 会话历史写盘串行锁:本轮将写盘改为 asyncio.to_thread 后，前端 SecHost(300ms) 与各次级页(400ms)
# 会并发调用 /api/chat/history/save；而 _atomic_write_json 使用固定的 "path.tmp" 临时文件名，
# 并发写同一路径会互相踩踏（一个线程 os.replace 后另一线程仍写旧句柄）→ 可能读到半截 JSON。
# 故仅在"会话历史"这一层加专用锁串行化，_atomic_write_json 本体保持不动（它被 config 等 10+ 处复用）。
_CHAT_HISTORY_WRITE_LOCK = threading.Lock()




# ===== PERF-FIX-002 P1-2:会话历史写盘合并（debounce 500ms）=====
# 现象:SecHost(300ms) + 8 个次级页(400ms) 共 9 路高频全量 POST，逐次落盘会占满线程池并持续挤占事件循环。
# 改为:同项目 500ms 窗口内的多次请求只保留最后一次，合并后单次落盘 → 写盘频率 9 路降为 1 路。
_HISTORY_PENDING: Dict[str, list] = {}
_HISTORY_FLUSH_TASK: Optional["asyncio.Task"] = None
_HISTORY_FLUSH_LOCK = asyncio.Lock()






# 【T-1391·B】用户消息广播去重表:project -> 最近一次已广播的 client_msg_id。
# 前端每次落盘（防抖 400ms / AI 终态 / 切项目前落盘）都会调本接口，若每次都推会放大广播量；
# 同一条用户消息只广播一次，重复调用直接跳过。
# 【T-1431】原实现每 project 只记最近 1 条 id:乱序重试（先 A→再 B→重发 A）时 A 已被 B 顶掉，A 会二次广播。
#   改为记最近 N 条（deque(maxlen=N) 自动淘汰最旧，进程长期运行不会无界增长）。
#   N=8 的理由:前端落盘由防抖 400ms/终态/切项目前落盘触发，同一 project 在短窗口内真正并发的用户消息
#   不会超过个位数，8 条足以覆盖乱序重试窗口，同时把判重集合压在常数规模（单次 in 至多 8 次比较，可忽略）。
_BROADCAST_USER_MSG_KEEP = 8
_LAST_BROADCAST_USER_MSG: Dict[str, deque] = {}






# ========================== 通用文件上传接口 ==========================
def get_real_physical_path(input_path: str, base_root: str = None) -> str:
    """
    将输入路径转换为标准化的真实物理绝对路径，兼容Windows/Mac/Linux
    统一使用/作为路径分隔符，自动解析./../等相对符号，兼容绝对路径/相对路径输入
    相对路径基准规则:优先使用当前选中项目根目录，未选中项目则使用仓库根目录
    base_root（T-207）:回合级项目快照根目录；传入则用它做相对路径基准，不再读全局 CURRENT_PROJECT
    """
    if not input_path:
        return ""
    # 第一步:预处理，统一斜杠格式，去除首尾空格
    processed_path = input_path.strip().replace("\\", "/")
    # 第二步:判断是否为绝对路径
    if os.path.isabs(processed_path):
        # 绝对路径:标准化后统一斜杠返回
        norm_path = os.path.normpath(processed_path).replace("\\", "/")
        return norm_path
    # 第三步:相对路径:根据当前项目状态选择基准目录
    if base_root is not None:
        # 【T-207】调用方传了回合快照根目录:以它为准（空串=未选中项目，回退仓库根）
        base_root = base_root.replace("\\", "/") if base_root else REPOSITORY_PATH.replace("\\", "/")
    elif CURRENT_PROJECT["project_root"]:
        # 有选中项目:相对路径基准为当前项目根目录
        base_root = CURRENT_PROJECT["project_root"].replace("\\", "/")
    else:
        # 无选中项目:相对路径基准为仓库根目录
        base_root = REPOSITORY_PATH.replace("\\", "/")
    full_path = os.path.join(base_root, processed_path).replace("\\", "/")
    norm_path = os.path.normpath(full_path).replace("\\", "/")
    return norm_path

def get_relative_path(abs_path: str, base_root: str = None) -> str:
    """将绝对路径转换为相对于当前基准目录（当前项目根/仓库根）的相对路径，统一使用/作为分隔符，路径在基准目录外则直接返回绝对路径
    base_root（T-207）:回合级项目快照根目录；传入则用它做基准，不再读全局 CURRENT_PROJECT"""
    if not abs_path:
        return ""
    norm_abs = abs_path.replace("\\", "/")
    # 选择基准目录
    if base_root is not None:
        # 【T-207】调用方传了回合快照根目录:以它为准（空串=未选中项目，回退仓库根）
        base_root = base_root.replace("\\", "/") if base_root else REPOSITORY_PATH.replace("\\", "/")
    elif CURRENT_PROJECT["project_root"]:
        base_root = CURRENT_PROJECT["project_root"].replace("\\", "/")
    else:
        base_root = REPOSITORY_PATH.replace("\\", "/")
    try:
        rel_path = os.path.relpath(norm_abs, base_root).replace("\\", "/")
        # 处理路径穿越到基准目录外的情况，直接返回绝对路径
        if rel_path.startswith("../"):
            return norm_abs
        return rel_path
    except (ValueError, OSError) as _e:
        _exc_trace("rel_path_fallback", _e)
        return norm_abs

def load_upload_map() -> Dict:
    """加载本地路径与公网URL映射表"""
    with open(FILE_UPLOAD_MAP_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_upload_map(map_data: Dict):
    """保存本地路径与公网URL映射表"""
    with open(FILE_UPLOAD_MAP_PATH, "w", encoding="utf-8") as f:
        json.dump(map_data, f, ensure_ascii=False, indent=2)

def upload_file_to_tos(local_file_path: str, file_type: str = "image") -> Optional[str]:
    """上传本地文件到火山TOS对象存储，返回永久公网URL"""
    config = load_config()
    tos_config = config.get("system", {})
    # 校验TOS配置是否完整
    required_fields = ["tos_endpoint", "tos_bucket", "tos_ak", "tos_sk"]
    if not all(tos_config.get(field) for field in required_fields):
        return None
    try:
        from tos import TosClientV2
        # 初始化TOS客户端
        client = TosClientV2(
            endpoint=tos_config["tos_endpoint"],
            access_key_id=tos_config["tos_ak"],
            access_key_secret=tos_config["tos_sk"],
            region="cn-beijing"
        )
        # 生成唯一文件名，避免重复
        file_ext = os.path.splitext(local_file_path)[1].lower()
        file_name = f"{uuid.uuid4().hex}{file_ext}"
        # 按文件类型分类存储
        key = f"{file_type}/{file_name}"
        # 上传文件
        with open(local_file_path, "rb") as f:
            client.put_object(tos_config["tos_bucket"], key, content=f)
        # 生成公网URL（永久有效，桶配置公共读权限即可）
        public_url = f"{tos_config['tos_endpoint'].replace('https://', 'https://' + tos_config['tos_bucket'] + '.')}/{key}"
        return public_url
    except Exception as e:
        print(f"TOS上传失败:{str(e)}")
        return None

# 【已废弃】公共匿名托管API（0x0.st/catbox.moe）已移除，统一使用TOS对象存储，TOS失败时由插件层处理本地转码











# 【HEALTH-001】只读健康检查 / 版本端点：排障不用翻日志
# 约束：绝不返回任何配置值（config.json 含用户私有数据），只给键数/加载状态；不返回 api_key/token 类字段



























# ========================== 内部管理接口 ==========================
# -------------------------- 配置操作接口 --------------------------
# -------------------------- 本地模型管理接口（预留占位，功能升级中） --------------------------
# 原有本地模型接口已临时移除，后续升级后统一对接新的本地模型服务
# 配置字段兼容保留，不影响原有配置读取
    

# 3. 模型状态查询接口（前端按钮联动用）






# ==================== 工具按需下载接口（PACK-SLIM-001 阶段 C-2） ====================
# 设计原则:
#   1. 本层只做「触发 + 查询」，不做任何下载进度状态管理——进度全部实时读盘推算，
#      避免「接口自维护状态」与真实文件出现双份真相；
#   2. 字段完全复刻 asr_manager.status()（installed / expected_size / downloaded_bytes /
#      total_bytes / progress_percent / downloading / message），前端两张卡片可复用同一套渲染；
#   3. 落盘目录复用既有探测口径（media_reader.find_ffmpeg / rag_manager.EMB_MODEL_NAME），
#      保证「下载完必定被探测到」，不另造路径规则。
def _tools_target_dir(name: str) -> str:
    """解析工具落盘目录（与 media_reader.find_ffmpeg 探测口径严格同源，禁止硬编码盘符）

    ffmpeg:
        打包环境（PyInstaller onedir）→ sys._MEIPASS/bin，即 <EXE目录>/_internal/bin
            —— 与 find_ffmpeg 候选 1 完全一致，保证「下载完必被探测到」。
               旧实现只返回 EXE 同级 bin，而 onedir 实际把 bin 打进 _internal，
               导致下载能成功、状态检测却永远查不到真实文件（PACK-SLIM-001 阶段 F-1 根因）。
        打包环境（onefile，无 _MEIPASS）→ EXE 同级 bin（find_ffmpeg 候选 2/3 可命中）
        源码环境 → media_reader.BASE_DIR/bin（find_ffmpeg 候选 4 必然命中，零改动）
    gte-small-zh:直接复用 rag_manager.EMB_MODEL_NAME（已实现 frozen/源码双分支口径）
    """
    if name == "gte-small-zh":
        import rag_manager as _rag
        return _rag.EMB_MODEL_NAME
    import media_reader as _mr
    if getattr(_sys, "frozen", False):
        # 候选 1 优先:onedir 下 _MEIPASS 指向 _internal，与 find_ffmpeg 首个候选同源
        _meipass = getattr(_sys, "_MEIPASS", None)
        if _meipass:
            return os.path.join(_meipass, "bin")
        return os.path.join(os.path.dirname(os.path.abspath(_sys.executable)), "bin")
    return os.path.join(_mr.BASE_DIR, "bin")


















# -------------------------- 9 槽位模型配置接口（阶段 2 新增） --------------------------
# 返回规范沿用既有 /api/config/*:{"code": 200, "msg": "...", "data": ...}
# 密钥处理:list 返回脱敏（前 4 位 + ****），get 返回明文（供编辑页回填），save 时空值不回写。
































# -------------------------- RAG -------------------------

# 全局RAG构建状态变量
RAG_BUILD_STATUS = "idle"
RAG_BUILD_RESULT = {}


# 获取全局默认系统提示词

# 修改全局默认系统提示词

# ========================== Prompt模板管理接口 ==========================
# Prompt模板配置路径
PROMPT_TPL_PATH = os.path.join(BASE_DIR, "prompt_templates.json")

# 初始化默认配置
if not os.path.exists(PROMPT_TPL_PATH):
    with open(PROMPT_TPL_PATH, "w", encoding="utf-8") as f:
        json.dump({"system_templates": [
                {
                "id": "customA",
                "name": "日常对话助手",
                "content": "你是一个简洁友好的AI助手，回答准确精炼。",
                "editable": True
                }
            ],
            "custom_templates": []        
            }, f, ensure_ascii=False, indent=2)

# 初始化默认模板
def init_default_prompt_tpl():
    default_tpl = {
        "system_templates": [
                {
                "id": "customA",
                "name": "日常对话助手",
                "content": "你是一个简洁友好的AI助手，回答准确精炼。",
                "editable": True
                }
            ],
        "custom_templates": []
    }
    with open(PROMPT_TPL_PATH, "w", encoding="utf-8") as f:
        json.dump(default_tpl, f, ensure_ascii=False, indent=2)
    return default_tpl

# 读取模板列表
def load_prompt_tpl():
    if not os.path.exists(PROMPT_TPL_PATH):
        return init_default_prompt_tpl()
    try:
        with open(PROMPT_TPL_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, IOError):
        # 文件损坏返回默认
        return init_default_prompt_tpl()

# 模板保存请求模型

# 模板重置请求模型
class PromptResetRequest(BaseModel):
    tpl_id: str

# 获取所有Prompt模板

# 保存Prompt模板

# ===================================================
# ========================== 定时任务管理接口 ==========================













# ========================== 项目管理接口 ==========================




# ========================== 项目手册管理接口 ==========================

from project_manual_manager import project_manual_manager




# ========================== 全局截图接口 ==========================

# -------------------------- 备份管理接口 --------------------------
class BackupRestoreRequest(BaseModel):
    backup_file_name: str
class BackupDeleteRequest(BaseModel):
    backup_file_name: str
class BackupCleanRequest(BaseModel):
    retention_days: Optional[int] = None
    max_count: Optional[int] = None















# ---------------- 备份管理 v2：项目卡片 + 标签版本（T-167） ----------------















# 通用工具接口




# API服务启动函数


def start_api_server(port=8000):
    """子线程启动API服务，支持外部指定端口，未指定则默认8000"""
    _init_rag_queue()
    # 【T-166】启动时清理:logs 按「天数/文件数/体积」三道上限收敛；tool_outputs 补齐历史溢出（201）与 bg_tasks 子目录
    try:
        _cleanup_logs_dir()
    except Exception as _lc_e:
        print(f"⚠️ 启动清理 logs 目录失败: {_lc_e}")
    try:
        _to_cfg = _get_tool_output_config()
        _to_base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
        _cleanup_tool_output_dir(os.path.join(_to_base, str(_to_cfg.get("output_dir_name") or "tool_outputs")), int(_to_cfg.get("max_saved_files", 200)))
    except Exception as _lt_e:
        print(f"⚠️ 启动清理 tool_outputs 目录失败: {_lt_e}")
    # 【CFG-SINGLE-SOURCE-001】启动时只读校验配置差异（只提示/写日志，绝不回写 config.json）
    try:
        validate_config_diff()
    except Exception as _cfg_e:
        print(f"[Config] 启动校验异常（忽略）: {_cfg_e}")
    # 提前校验端口可用性，被占用则自动顺延，避免子线程内nonlocal变量兼容问题
    if is_port_used(port):
        port = get_available_port()
    use_port = port
    # 【2026-10-13 新增】把运行时真实端口写入模块级变量，供 wake_main（次级 @主控 唤醒主控）读取，避免硬编码
    global _SERVER_PORT
    _SERVER_PORT = use_port
    
    def run_server():
        # global变量声明必须放在函数最顶部，符合Python语法规范
        global global_event_loop
        # 移除子线程中提前设置global_event_loop的逻辑，完全由chat_stream在uvicorn实际运行的事件循环中设置
        # 确保push_sse_message中的asyncio.run_coroutine_threadsafe将消息提交到运行中的事件循环，前端100%能收到消息
        try:
            # 端口已提前校验可用
            # 【SEC-01】监听地址由 server.allow_lan 决定，默认仅本机（127.0.0.1）
            _bind_host = get_bind_host()
            print(f"✅ API服务启动成功，访问地址:http://127.0.0.1:{use_port}")
            if _bind_host == "0.0.0.0":
                print("⚠️ 已开启局域网监听（server.allow_lan=true）:同网段设备可访问本服务，请自行保证网络边界")
            print(f"📖 接口调试文档：http://127.0.0.1:{use_port}/docs")
            # 【FIX-SSE-DISCONNECT-001·A】timeout_keep_alive 仅影响「请求之间的空闲连接复用」，
            # SSE 响应开始后（headers 已发、正在流式下发）此参数不生效，仅作辅助防线；
            # 取 75 秒 > SSE 心跳 30 秒的 2.5 倍，避免空闲期被误判为死连接而清理。
            # 【FIX-SSE-KEEPALIVE-002】显式锁定 h11 协议实现:
            # 上面已给 uvicorn H11Protocol.timeout_keep_alive_handler 打过补丁，
            # 若 uvicorn 走 httptools 实现（http="auto" 且装了 httptools），补丁将不生效。
            # 报错栈实证本机原本就走 h11_impl，锁定它不改变现有行为，同时保证补丁 100% 命中。
            uvicorn.run(
                app,
                host=_bind_host,  # 【SEC-01】默认 127.0.0.1；allow_lan=true 才绑 0.0.0.0
                port=use_port,
                log_level="error",
                timeout_keep_alive=75,
                http="h11"
            )
        except Exception as e:
            print(f"❌ API服务启动失败: {str(e)}")
            # 打印详细错误栈，方便定位问题
            import traceback
            traceback.print_exc()
    
    # 子线程启动，不阻塞主程序
    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    # 启动定时清理任务，每小时清理过期会话和无效SSE连接
    def clean_expired_data():
        while True:
            try:
                current_time = time.time()
                # 清理超过24小时未活动的会话
                expired_sessions = [sid for sid in list(session_context.keys()) 
                                   if current_time - session_context[sid].get("last_active", current_time) > 24*3600]
                for sid in expired_sessions:
                    del session_context[sid]
                    if sid in SSE_CONNECTIONS:
                        del SSE_CONNECTIONS[sid]
                # 清理FILE_CHANGE_CONNECTIONS里的无效队列
                invalid_queues = []
                for q in FILE_CHANGE_CONNECTIONS:
                    if getattr(q, '_closed', False):
                        invalid_queues.append(q)
                for q in invalid_queues:
                    FILE_CHANGE_CONNECTIONS.remove(q)
                print(f"✅ 定时清理完成：删除{len(expired_sessions)}个过期会话，{len(invalid_queues)}个无效SSE连接")
            except Exception as e:
                print(f"⚠️ 定时清理任务异常：{str(e)}")
            # 每小时执行一次
            time.sleep(3600)
    threading.Thread(target=clean_expired_data, daemon=True).start()
    
    # 新增：启动后后台异步更新所有项目手册，不阻塞启动
    def update_all_manuals_async():
        # 【T-195】延迟 3s → 30s:启动初期前端要拉 /api/project/list 等接口，
        #   此前 27 本手册全量重扫（约 6s CPU）与启动态抢事件循环/GIL，导致下拉框只有「（全局）」。
        time.sleep(30) # 延迟30秒启动，等服务与首屏完全就绪
        try:
            print("🔄 后台开始更新所有项目手册...")
            # 遍历所有项目手册
            for root, dirs, files in os.walk(REPOSITORY_PATH):
                # 剪枝:排除虚拟环境/.git/打包产物等噪音目录，避免遍历数万依赖文件；
                # 传入 root 后叠加"项目信息隔离"判断，被隔离目录整棵子树直接跳过
                file_filter_config.prune_walk_dirs(dirs, root)
                for file in files:
                    if file.endswith("项目手册.md"):
                        try:
                            # 计算相对路径
                            rel_manual_dir = os.path.relpath(root, REPOSITORY_PATH)
                            manual_path = os.path.join(rel_manual_dir, file).replace("\\", "/")
                            # 更新手册明细
                            project_manual_manager.update_manual_detail_table(manual_path)
                            print(f"✅ 已更新手册：{manual_path}")
                        except Exception as e:
                            print(f"⚠️ 更新手册{file}失败：{str(e)}")
                            continue
                        # 【T-195】每本手册之间让出时间片，避免连续重扫饿死事件循环
                        time.sleep(0)
            print("✅ 所有项目手册更新完成")
        except Exception as e:
            print(f"❌ 批量更新手册异常：{str(e)}")
    # 启动后台线程
    threading.Thread(target=update_all_manuals_async, daemon=True).start()
    # 启动定时任务调度器
    def start_scheduler():
        time.sleep(5)  # 延迟5秒启动，等服务完全就绪
        try:
            # 动态注入当前服务端口到调度器，避免硬编码导致跨工作台误触发
            scheduler_manager.set_server_port(use_port)
            scheduler_manager.start()
            print(f"✅ 定时任务调度器已启动，监听端口:{use_port}")
        except Exception as e:
            print(f"❌ 启动定时任务调度器失败:{str(e)}")
    threading.Thread(target=start_scheduler, daemon=True).start()
    
    # 启动进程监控插件
    def start_process_monitor():
        time.sleep(6)  # 延迟6秒启动，确保调度器已启动
        try:
            # 动态注入当前服务端口到进程监控插件，避免硬编码
            import importlib.util
            import sys
            # 【FIX-PLUGIN-USERDIR-001】插件目录已迁到用户数据区，不再拼 BASE_DIR/plugins
            plugin_path = os.path.join(tool_template_manager.PLUGIN_DIR, "process_monitor", "main.py")
            if os.path.exists(plugin_path):
                spec = importlib.util.spec_from_file_location("plugin_process_monitor", plugin_path)
                plugin_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(plugin_module)
                # 直接实例化并注入端口，避免run()函数提前启动监控线程导致端口未注入
                monitor = plugin_module.ProcessMonitor()
                monitor.set_server_port(use_port)
                monitor.start()
                print(f"✅ 进程监控插件已启动，监听端口:{use_port}")
        except Exception as e:
            print(f"❌ 启动进程监控插件失败:{str(e)}")
    threading.Thread(target=start_process_monitor, daemon=True).start()
    
    return use_port


# 【T-171】api_core 域路由（从本文件拆出：config 7 / docs 2 / health / version / diag / 根路由 3）
from api_core import router as _api_core_router  # noqa: E402
app.include_router(_api_core_router)

# 【T-173】api_backup 域路由（从本文件拆出：backup2 13 / log 2）
from api_backup import router as _api_backup_router  # noqa: E402
app.include_router(_api_backup_router)

# T-174 api_scheduling routes
from api_scheduling import router as _api_scheduling_router  # noqa: E402
app.include_router(_api_scheduling_router)

# T-175 api_models routes
from api_models import router as _api_models_router  # noqa: E402
app.include_router(_api_models_router)

# [T-179] api_tools
from api_tools import router as _api_tools_router  # noqa: E402
app.include_router(_api_tools_router)

# [T-180] api_files 域路由（从本文件拆出：file 13 / isolation 3 / download 3 / repo 1）
from api_files import router as _api_files_router  # noqa: E402
app.include_router(_api_files_router)

# [T-181] api_memory 域路由（从本文件拆出：memory 14 / rag 3 / digest 1）
from api_memory import router as _api_memory_router  # noqa: E402
app.include_router(_api_memory_router)

# [T-182] api_plugins 域路由（从本文件拆出：plugin 23 条）
from api_plugins import router as _api_plugins_router  # noqa: E402
app.include_router(_api_plugins_router)

# 服务层（plugin_tools.py）按 api_server 模块属性读取，_default_config 按 globals() 读取，保持取用路径不变
from api_plugins import (  # noqa: E402,F401
    DEFAULT_MARKET_MANIFEST_URL, _fetch_market_manifest, _install_market_plugin,
)

# [T-183] api_orch 域路由（从本文件拆出：orch 11 / task 4 / bg_task 3）
from api_orch import router as _api_orch_router  # noqa: E402
app.include_router(_api_orch_router)

# [T-184] api_chat 域路由（从本文件拆出：chat 8 / ctx 2 / v1 2 / api/v1 1）
from api_chat import router as _api_chat_router  # noqa: E402
app.include_router(_api_chat_router)

# api_orch.py 通过 _api.chat / _api.ChatRequest 取用；搬走后须保持 api_server 属性可读
from api_chat import chat, ChatRequest  # noqa: E402,F401

if __name__ == "__main__":
    start_api_server()
    input("按任意键停止服务...")



