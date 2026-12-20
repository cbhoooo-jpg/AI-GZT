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
import json
import socket
import threading
import asyncio
import time
import random
import base64
import uuid
from typing import List, Optional, Dict, Any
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
    print("✅ [FIX-SSE-KEEPALIVE-002] uvicorn H11Protocol keep-alive 定时器补丁已生效")
except Exception as _kp_err:
    print(f"⚠️ [FIX-SSE-KEEPALIVE-002] keep-alive 补丁未生效（不影响主流程）: {type(_kp_err).__name__}: {_kp_err}")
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
    print(f"⚠️ 项目信息隔离清单启动注入失败:{_iso_err}")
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


# ---- B:回报合并队列（主控回合串行 + 5 秒合并窗口，2026-12-04） ----
_WAKE_QUEUE: Dict[str, list] = {}
_WAKE_LOCK = threading.Lock()
# 主控回合执行中收到的用户补充消息（等下一次工具回执注入）
_PENDING_USER: Dict[str, list] = {}
_PENDING_USER_LOCK = threading.Lock()


def _pending_user_push(session_id: str, query: str) -> str:
    import uuid as _uuid
    mid = _uuid.uuid4().hex[:10]
    with _PENDING_USER_LOCK:
        _PENDING_USER.setdefault(str(session_id or "default"), []).append(
            {"id": mid, "query": str(query or ""), "ts": time.time()})
    return mid


def _pending_user_pop(session_id: str) -> list:
    with _PENDING_USER_LOCK:
        rows = _PENDING_USER.get(str(session_id or "default")) or []
        _PENDING_USER[str(session_id or "default")] = []
    return rows


def _pending_user_has(session_id: str, mid: str) -> bool:
    with _PENDING_USER_LOCK:
        return any(x.get("id") == mid for x in (_PENDING_USER.get(str(session_id or "default")) or []))


def _pending_user_take(session_id: str, mid: str):
    with _PENDING_USER_LOCK:
        rows = _PENDING_USER.get(str(session_id or "default")) or []
        hit = next((x for x in rows if x.get("id") == mid), None)
        if hit:
            _PENDING_USER[str(session_id or "default")] = [x for x in rows if x.get("id") != mid]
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


def _get_main_turn_lock(session_id: str):
    key = str(session_id or "default")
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
    """定时任务到点：把消息投递到主控会话队列（与用户发消息同一执行链路）。"""
    body = f"【定时任务触发】{task.get('prompt', '')}"
    _enqueue_main_wake(body, "定时任务", task_id=str(task.get("id") or ""), session_id="default")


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


def _build_main_chat_payload(query: str, session_id: str) -> Dict:
    """内部唤醒主控时的请求体：与用户对话页请求参数保持一致。

    用户对话页固定发送 thinking=true、model_slot=1；开发回报、
    系统通知、定时任务等所有内部唤醒都必须走同一口径，避免
    同一会话在两条入口之间切换请求模式而破坏前缀缓存。
    """
    return {
        "query": str(query or ""),
        "session_id": str(session_id or "default"),
        "thinking": True,
        "attachments": [],
        "model_slot": 1,
    }


def _enqueue_main_wake(text: str, sender: str = "", task_id: str = "",
                       session_id: str = "default") -> None:
    """回报进队列（不直接唤醒）:由 worker 在合并窗口后统一提交。"""
    body = str(text or "").strip()
    if not body:
        return
    key = str(session_id or "default")
    with _WAKE_LOCK:
        q = _WAKE_QUEUE.setdefault(key, [])
        if task_id:
            # 同一任务只留最新一条，避免多次 report 堆成噪音
            q[:] = [it for it in q if it.get("task_id") != str(task_id)]
        q.append({"text": body, "sender": str(sender or ""),
                  "task_id": str(task_id or ""), "ts": time.time()})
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
        _resp_text = ""
        _status = "success"
        _err = ""
        try:
            _trace_sched(f"wake_post_start session={session_id} batch={len(batch)}")
            import httpx
            _resp = None
            _last_err = ""
            for _attempt in range(2):
                try:
                    _resp = httpx.post(
                        f"http://127.0.0.1:{port}/api/chat",
                        json=_build_main_chat_payload(query, session_id),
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
                        triggered_at=str(it.get("ts_text") or ""), batch_ids=_ids)
                    _sm.scheduler_manager.record_result(_tid, _status, _err, _summary)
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

# OpenAI兼容接口请求模型
class ChatCompletionMessage(BaseModel):
    role: str
    content: str

class ChatCompletionRequest(BaseModel):
    model: str
    messages: List[ChatCompletionMessage]
    temperature: Optional[float] = 0.5
    top_p: Optional[float] = 1.0
    max_tokens: Optional[int] = None
    stream: Optional[bool] = True
    user: Optional[str] = None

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
    print(f"✅ 新前端已挂载:http://127.0.0.1:<端口>/webapp  ->  {_WEBAPP_DIST_DIR}")
else:
    print(f"ℹ️ 新前端产物不存在（{_WEBAPP_DIST_DIR}），/webapp 暂未挂载；"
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
    print(f"✅ 前端 absolute 资源已挂载:/assets  ->  {_WEBAPP_ASSETS_DIR}")

@app.get("/logo.png", include_in_schema=False)
async def get_logo():
    return FileResponse(os.path.join(BASE_DIR, "logo.png"))

# 统一入口重定向，所有访问默认跳转到新前端（AI-GZT-v2 构建产物）
@app.get("/", include_in_schema=False)
async def root_redirect():
    return RedirectResponse(url="/webapp/")

@app.get("/chat", include_in_schema=False)
async def redirect_chat():
    return RedirectResponse(url="/webapp/")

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

# ========================== OpenAI兼容对外接口 ==========================
@app.get("/v1/models")
async def get_models():
    """兼容OpenAI模型列表接口
    模型名统一取自 models_config.json 槽位1（与 /api/models/* 唯一数据源一致）；
    单模型时代的 config["model_name"] 已废弃，避免删字段后 KeyError
    """
    _models = _load_models_config().get("models", []) or []
    _slot1 = next((m for m in _models if int(m.get("slot", 0) or 0) == 1), None)
    if _slot1 is None and _models:
        _slot1 = _models[0]
    _model_name = str((_slot1 or {}).get("model_name", "") or "unknown")
    return {
        "object": "list",
        "data": [
            {
                "id": _model_name,
                "object": "model",
                "created": 1677610605,
                "owned_by": "openai",
                "permission": [],
                "root": _model_name,
                "parent": None
            }
        ]
    }

# 导入主服务核心模块
from llm_client import llm
from main import memory_cache, TRAIN_SAMPLE_FILE, rag_manager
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

def _clean_dispatch_text(text: str) -> str:
    """派发文本统一净化:轮次标记 / 编辑可视化块 / 工具调用块 / 裸工具调用 JSON。

    与 /api/chat 派发处的净化口径一致，供「按轮挑选」时复用（2026-12-04）。
    """
    t = str(text or "")
    t = re.sub(r'【第\d+轮交互】\s*\n?AI输出[:\uFF1A]\s*', '', t)
    t = re.sub(r'🔧 \*\*修改操作[\uFF1A:][^\n]*\*\*[\s\S]*?(?=\{\s*\n?\s*"(?:__template_version|name)"\s*:|🔧 \*\*修改操作[\uFF1A:]|【第\d+轮交互】|【工具调用|\Z)', '', t)
    t = re.sub(r'【工具调用[^\n]*】[\s\S]*?【工具调用[^\n]*】\s*', '', t)
    t = re.sub(r'\n{3,}', '\n\n', t).strip()
    return _strip_naked_tool_json(t).strip()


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
    """线程安全的SSE消息推送，支持在子线程中调用，解决TestClient跨事件循环无法唤醒主循环Queue的问题"""
    global global_event_loop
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

def broadcast_scheduler_notice(text: str):
    """向所有活跃工作台会话广播一条定时任务系统通知（复用push_sse_message，非阻塞；不写历史、不污染推理流）"""
    for sid in list(SSE_CONNECTIONS.keys()):
        if sid == "scheduler_task":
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
    print(f"⚠️ 任务编排器挂接失败（不影响旧链路）: {_orch_err}")

# 全局文件变动SSE连接存储
FILE_CHANGE_CONNECTIONS = set()
# 全局对话停止信号存储:存储需要强制终止的会话ID
CHAT_STOP_SIGNALS = set()
# 【B2】确认预算观测:记录「自上次派发以来，主控与用户往返了几轮」
#   口径:每次 /api/chat 未产生派发就 +1，派发时把当前值带进任务 meta 并清零。
#   值越大说明"问得越多/动手越慢"，是确认预算的核心指标（不新增任何协议标记）。
_MAIN_TURNS_SINCE_DISPATCH = {}
# ========== 召回实时观测台（只读旁路，与对话SSE通道物理隔离） ==========
from collections import deque
# 最近50次提问的召回快照环形缓冲，后打开观测台页面也能补看历史
RECALL_LOG = deque(maxlen=50)
# 观测台广播订阅池:每个观测页面一个独立队列，支持多页面同时订阅，绝不复用SSE_CONNECTIONS
RECALL_SUBSCRIBERS = set()
# 人工标注持久化文件（👍相关/👎不相关），与观测缓冲分离，清空时间线不删标注
RECALL_EVAL_FILE = os.path.join(BASE_DIR, "recall_evaluations.json")
RECALL_EVAL_LOCK = threading.Lock()
if not os.path.exists(RECALL_EVAL_FILE):
    with open(RECALL_EVAL_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f, ensure_ascii=False, indent=2)

def broadcast_recall_snapshot(snapshot: dict):
    """向所有观测台订阅者非阻塞广播召回快照，队列满/页面卡顿直接丢弃该条，绝不阻塞对话主流程"""
    global global_event_loop
    if not RECALL_SUBSCRIBERS or not global_event_loop:
        return
    async def _push():
        dead = []
        for q in list(RECALL_SUBSCRIBERS):
            try:
                q.put_nowait(snapshot)
            except Exception:
                dead.append(q)
        for q in dead:
            RECALL_SUBSCRIBERS.discard(q)
    try:
        import asyncio
        asyncio.run_coroutine_threadsafe(_push(), global_event_loop)
    except Exception as _e:
        _exc_trace("global_event_push", _e)

def record_recall_observation(query: str, project_name: str, triggered: bool,
                              not_triggered_reason: str, memories: list):
    """组装一次提问的召回快照（含未触发/空召回样本），入环形缓冲并广播，纯只读不改召回结果"""
    snapshot = {
        "id": uuid.uuid4().hex,
        "timestamp": int(time.time() * 1000),
        "time_str": time.strftime("%H:%M:%S"),
        "query": query,
        "project": project_name or "default",
        "triggered": bool(triggered),
        "reason": not_triggered_reason or "",
        "memories": [
            {
                # 全部强制转Python原生类型，防御上游混入numpy.int64/numpy.float64导致JSON序列化500
                "id": int(m.get("id")) if m.get("id") is not None else None,
                "content": m.get("content", ""),
                "similarity": float(m["similarity"]) if m.get("similarity") is not None else None,
                "recall_score": float(m["recall_score"]) if m.get("recall_score") is not None else None,
                "tags": m.get("tags", []),
                "timestamp": int(m.get("timestamp", 0)) if m.get("timestamp") is not None else 0
            }
            for m in (memories or [])
        ]
    }
    RECALL_LOG.append(snapshot)
    broadcast_recall_snapshot(snapshot)

def _load_recall_evaluations() -> dict:
    """读取人工标注，结构:{snapshot_id: {str(memory_id): {label, time}}}"""
    try:
        with open(RECALL_EVAL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _save_recall_evaluations(data: dict) -> None:
    """持久化人工标注"""
    with open(RECALL_EVAL_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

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

    - 输入:memory_cache 风格 [{"content": "用户问:...回答:...", "timestamp": 毫秒}]；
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

# 兼容原有接口请求结构体
class ChatRequest(BaseModel):
    # 消 Pydantic v2 的 model_ 命名空间冲突警告（model_slot 等字段会触发 UserWarning，此处显式放行，零副作用）
    model_config = {"protected_namespaces": ()}
    query: str
    system_prompt: Optional[str] = "" # 自定义系统提示词，不传用默认值
    session_id: Optional[str] = "default" # 会话ID，不传默认用公共会话
    attachments: list = []  # 附件列表，支持多文件/图片上传
    task_name: Optional[str] = "" # 定时任务名称，仅定时任务触发时携带（用于系统提示文案，默认空对普通对话无影响）
    thinking: bool = False # AI思考模式开关:开启后透传 reasoning_effort="high" 驱动模型深度思考，默认关闭保证向后兼容
    model_slot: int = 1 # 模型槽位（主对话固定 1，系统自动按该槽位读 models_config.json 的人设/3固定提示/温度/回复上限/api_url/model_name/api_key，用户无感）
# 异步任务相关模型
class TaskSubmitRequest(BaseModel):
    task_type: str # chat/read_file/write_file等
    params: Dict[str, Any] # 任务参数
system_prompt: str = """你是资深全栈开发工程师，一个严谨的分析型AI"""

# 兼容原有对话接口，保证工作台内聊天功能正常
@app.post("/api/chat")
async def chat(req: ChatRequest):
    """主控回合入口（B 方案 2026-12-04）:同一会话串行执行。

    用户消息与「次级回报唤醒」共用同一把会话锁:
    - 回报唤醒由 _wake_worker 在后台线程发起，若当前有回合在跑会排队等待;
    - 用户消息不抢占，等当前回合结束后自然轮到（按用户拍板口径）。
    这样从根上消除"两个主控回合并发执行"导致的双派发/历史交错。
    """
    _trace_sched(f"chat_enter session={req.session_id} query={str(req.query)[:40]!r}")
    _ensure_diag_watch()
    _t0 = time.time()
    _lk = _get_main_turn_lock(req.session_id)
    if _lk.locked():
        _mid = _pending_user_push(req.session_id, req.query)
        _trace_sched(f"user_queued session={req.session_id} id={_mid}")
        try:
            threading.Thread(target=_user_queue_fallback, args=(req.session_id, _mid, req.query),
                             daemon=True, name="user-queue-fallback").start()
        except Exception as _e:
            _exc_trace("user_queue_fallback_thread", _e)
        return {"response": "⏳ 你的补充信息已收到，将在当前任务的下一次工具回执时送达主控（若本回合没有工具调用，将在回合结束后送达）。",
                "queued": True, "queued_id": _mid}
    async with _lk:
        _trace_sched(f"chat_lock_acquired session={req.session_id} wait={time.time()-_t0:.2f}s")
        return await _chat_impl(req)


async def _chat_impl(req: ChatRequest):
    _trace_sched(f"impl_start session={req.session_id}")
    global CURRENT_PROJECT
    # 【PERF-002 阶段二·返工】原此处局部 import asyncio 冗余（全局 L15 已导入），已删除，避免 symtable 误报 is_local=True
    # ⚠️ 工具清单同步提醒（新增工具必须同步，缺一处即故障）
    # 新增工具后，必须同步到 orchestrator.py 的 _execute_tool_sync（次级执行器），
    # 否则次级模型调用会报「❌ 未识别的工具:xxx」
    # 另需同步:tool_template_manager.py 的 FIXED_TEMPLATES（注册表）、
    #         models_config.json 各槽位 fixed_prompt_1（模型声明，JSON 无法写注释需人工核对）
    # 方案A:初始化/重置本轮会话输出快照（供前端切回后按query补齐断线期间丢弃的流式增量）
    SESSION_LAST_OUTPUT[req.session_id] = {"query": req.query, "reasoning": "", "output": "", "done": False}
    # 判断是否为定时任务触发
    is_scheduler_task = req.session_id == "scheduler_task"
    # 定时任务使用独立会话ID，禁止劫持用户工作台会话，避免污染用户对话流、抢占用户SSE推送通道
    if is_scheduler_task:
        req.session_id = "scheduler_task"
        # 广播一条系统通知到所有活跃工作台会话（仅临时UI气泡，不写历史、不注入推理流）
        broadcast_scheduler_notice(f"⏰ AI 开始执行定时任务:{req.task_name or '定时任务'}")
    # 新对话发起时自动终止同会话的上一个未完成任务:先发送停止信号通知旧任务退出
    # 注意:定时任务不触发停止信号，避免中断用户当前正在进行的对话
    if not is_scheduler_task:
        CHAT_STOP_SIGNALS.add(req.session_id)
        # 等待最多1秒，直到旧任务完全终止并清理停止信号（旧任务退出时会在finally中自动discard信号）
        for _ in range(10):
            await asyncio.sleep(0.1)
            if req.session_id not in CHAT_STOP_SIGNALS:
                break
        # 等待结束后主动清理一次停止信号，确保无旧任务场景下信号不会残留导致新任务自终止
        CHAT_STOP_SIGNALS.discard(req.session_id)
    # 注意:正常运行时集合中无当前session_id，停止信号仅在用户点击停止/新请求发起终止旧任务时才会临时添加
    # 1. 合并当前会话历史+全局持久化历史，自动去重保留最近N轮，重启永不丢失
    # 上下文轮数:使用全局 history_context_rounds（旧 max_chat_rounds 已移除）
    from model_registry import get_slot_config as _get_slot_cfg_hist
    _hist_slot_cfg = _get_slot_cfg_hist(int(getattr(req, "model_slot", 1) or 1)) or {}
    history_rounds = 10 ** 9  # 由压缩阈值控制，不再按轮数截断
    try:
        _ledger_cfg = (load_config().get("context") or {})
    except Exception:
        _ledger_cfg = {}
    if bool(_ledger_cfg.get("ledger", True)):
        session_history = []
        global_history = []
    else:
        session_history = memory_cache.get_session_history(req.session_id, rounds=history_rounds)
        global_history = load_global_history(history_rounds)
    # 合并去重：相同内容的历史只保留1份，按时间戳排序取最新的N轮
    all_history = session_history + global_history
    seen_content = set()
    unique_history = []
    for item in sorted(all_history, key=lambda x: x["timestamp"]):
        if item["content"] not in seen_content:
            seen_content.add(item["content"])
            unique_history.append(item)
    session_history = unique_history[-history_rounds:] if len(unique_history) >= history_rounds else unique_history
    # 升序:最早的对话在前，最新的在后，保证上下文逻辑正确
    # （unique_history 已按 timestamp 升序排序并取最近 N 条，此处不再反转）
    # 格式转换为会话上下文格式，支持自动注入时间戳
    current_session = []
    show_timestamp = memory_cache.config.get("show_timestamp_in_context", True)
    for mem in session_history:
            # 拆分用户提问和AI回答
            # 【修复·根因级】兜底赋值:历史里可能存在非"用户问:...\n回答:..."标准格式的记录
            # （例如只有用户侧提问、或内容里含多个"回答:"导致 split 出 3 段以上）。
            # 旧代码在 len(parts) != 2 时不赋值，随后 if show_timestamp 分支直接引用
            # user_content / ai_content → UnboundLocalError → FastAPI 500，
            # 表现为"主控派发过一次任务后，第二次对话直接断开、必须切项目才能再发"。
            # 现改为:先兜底置空，split 成功才覆盖；非标准格式整段作为用户内容，
            #          不生成空字符串的 AI 回复，避免污染上下文。
            user_content = ""
            ai_content = ""
            parts = mem["content"].split("\n回答:")
            if len(parts) == 2:
                user_content = parts[0].replace("用户问:", "")
                ai_content = parts[1]
            else:
                user_content = str(mem.get("content") or "").replace("用户问:", "")
            # 开启时间戳则格式化注入
            if show_timestamp:
                # 时间戳格式:[YYYY-MM-DD HH:MM] 极简显示不占空间
                time_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(mem["timestamp"] / 1000))
                if user_content:
                    user_content = f"[{time_str}] {user_content}"
                if ai_content:
                    ai_content = f"[{time_str}] {ai_content}"
            # 仅在内容非空时入上下文，防止出现 {"role":"assistant","content":""} 这类空消息
            if user_content:
                current_session.append({"role": "user", "content": user_content})
            if ai_content:
                current_session.append({"role": "assistant", "content": ai_content})
    
    # P1:跨轮"完成回灌"——取出本会话所有已结束后台任务的真实结果，成对注入历史之后、当前提问之前；
    # 只进本轮上下文、不写向量记忆库，drain一次性清空，AI下一轮即可看到真实退出码/耗时/日志尾部
    for _done_task in background_task_manager.background_task_manager.drain_pending(req.session_id):
        _done_notice = background_task_manager.background_task_manager.build_pending_notice(_done_task)
        current_session.append({"role": "user", "content": _done_notice})
        current_session.append({"role": "assistant", "content": "已收到该后台任务的真实结果，我将结合退出码与日志向用户汇报或继续后续步骤。"})
    # 新增：记录AI接收用户提问日志
    # 2. 召回记忆:历史会话不足触发轮数时不做向量召回，触发轮数页面可改
    current_project_name = CURRENT_PROJECT.get("project_name", "default") if CURRENT_PROJECT else "default"
    # 【PERF-002 阶段二】recall_memory 改线程池异步:内部含 FAISS 检索 + 全量 meta 写盘，同步直调会阻塞事件循环。
    # 必须用 asyncio.to_thread（默认线程池），禁止用 _run_rag（RAG 池仅 2 槽，专供 RAG 写操作，不可占用）。
    # chat 函数内 import asyncio 在 L1711，早于本行，无 UnboundLocalError 风险。
    # 【阶段一 P0-6】记忆召回默认关闭（个人场景噪声大于信号）；需要时在 config.context 打开
    _ctx_flags = {}
    try:
        _ctx_flags = (load_config().get("context") or {})
    except Exception:
        _ctx_flags = {}
    if bool(_ctx_flags.get("memory_recall_enabled", False)):
        recall_result = await asyncio.to_thread(memory_cache.recall_memory, req.query, project_name=current_project_name)
    else:
        recall_result = {"memory_recall": [], "fixed_recall": []}
    trigger_rounds = memory_cache.config["recall_trigger_rounds"]
    # 会话轮数不足时自动跳过向量召回，避免资源浪费（current_session长度是轮数*2，除以2得到实际轮数）
    if len(current_session) // 2 < trigger_rounds:
        recall_result["memory_recall"] = []
    # 【召回观测台只读旁路】最终召回状态确定后分叉，含未触发/空召回样本；只读recall_result，绝不修改它
    _obs_mems = recall_result.get("memory_recall", [])
    if len(current_session) // 2 < trigger_rounds:
        _obs_triggered = False
        _obs_reason = f"会话轮数不足（前{trigger_rounds}轮不触发向量召回）"
    elif _obs_mems:
        _obs_triggered = True
        _obs_reason = ""
    else:
        _obs_triggered = False
        _obs_reason = "无匹配记忆（候选均低于相似度阈值或被近期上下文过滤）"
    record_recall_observation(req.query, current_project_name, _obs_triggered, _obs_reason, _obs_mems)
    # 【模块0前置:按模型槽位读配置（人设/3个固定提示）——主对话自动分配 model_slot=1，用户无感】
    from model_registry import get_slot_config as _get_slot_config
    _slot_no = int(getattr(req, "model_slot", 1) or 1)
    _slot_cfg = _get_slot_config(_slot_no) or {}
    _persona_name = str(_slot_cfg.get("persona_name", "") or "")
    _persona_prompt = str(_slot_cfg.get("persona_prompt", "") or "").strip()
    # 固定召回（工具+预留插槽）拼入系统prompt，不占用上下文配额
    # 【唯一数据源】按模型槽位读 models_config.json 的 fixed_prompt_1/2/3（memory_config.fixed_recall 仅作兜底）
    _slot_fixed_parts = []
    for _fk in ("fixed_prompt_1", "fixed_prompt_2", "fixed_prompt_3"):
        _fv = str(_slot_cfg.get(_fk, "") or "").strip()
        if _fv:
            _slot_fixed_parts.append(_fv)
    if _slot_fixed_parts:
        fixed_prompt = "\n".join(_slot_fixed_parts)
    else:
        fixed_prompt = "\n".join([item["content"] for item in recall_result["fixed_recall"]])
    # 新增:追加已启用插件列表描述
    # 【插件按槽位过滤】enabled_plugins 缺失/非list/空数组 → 全量注入（向后兼容，防误清空致模型裸奔）
    merged_tools = tool_template_manager.get_merged_tool_list()
    _enabled_plugins = _slot_cfg.get("enabled_plugins")
    if isinstance(_enabled_plugins, list) and len(_enabled_plugins) > 0:
        _allowed_plugins = set(str(x) for x in _enabled_plugins)
        _filtered_tools = {}
        for _tid, _tpl in merged_tools.items():
            _pid = str((_tpl.get("plugin_config") or {}).get("plugin_id", _tid))
            if _pid in _allowed_plugins or str(_tid) in _allowed_plugins:
                _filtered_tools[_tid] = _tpl
        merged_tools = _filtered_tools
    plugin_desc = []
    for tool_id, template in merged_tools.items():
        if "plugin_config" in template:
            config = template["plugin_config"]
            # 生成详细的参数描述，让大模型明确每个参数的要求
            param_desc_list = []
            for param in config["parameters"]:
                required_tag = "必填" if param.get("required", False) else "可选"
                param_desc_list.append(f"{param['name']}（{required_tag}，{param['description']}）")
            params_desc = "；".join(param_desc_list)
            trigger_words = "、".join(config.get("trigger_words", []))
            plugin_desc.append(f"【插件】工具名:{config['plugin_id']}，名称:{config['name']}，描述:{config['description']}，参数要求:{params_desc}，触发关键词:{trigger_words}，调用时工具名称必须填写工具名！")
    if plugin_desc:
        fixed_prompt += "\n【可用插件列表】\n" + "\n".join(plugin_desc)
    # 向量召回记忆拼入上下文头部，不占用会话轮数配额
    memory_prompt = "\n【历史关联记忆召回】召回记忆作为参考\n" + "\n".join([mem["content"] for mem in recall_result["memory_recall"]]) if recall_result["memory_recall"] else ""
    
    # 构造当前开发项目上下文Prompt（仅选中项目时生成，不占用会话轮数配额）
    # 【2026-12-05】按用户口径取消「项目文件清单 + 绝对路径」注入:
    #   早期这么做是因为模型不会主动查文件、常拼错路径；现在模型会自己 read_file/get_project_tree，
    #   继续注入整份清单既占上下文又拖累缓存命中。
    #   默认只保留一行"项目身份"（名称 + 根目录）；要恢复旧行为把 context.inject_project_files 设为 true。
    _proj_files_on = bool((load_config().get("context") or {}).get("inject_project_files", False))
    project_context_prompt = ""
    if CURRENT_PROJECT.get("project_name"):
        project_root = os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")
        file_list = CURRENT_PROJECT.get("file_list", [])
        if not _proj_files_on:
            # 只保留一行项目身份（名称 + 根目录），不注入文件清单
            project_context_prompt = (f"\n【当前项目】{CURRENT_PROJECT.get('project_name')}"
                                      f"（根目录 {project_root}）\n")
        else:
            # 生成所有文件的标准化绝对路径，统一/分隔符跨平台兼容
            abs_file_list = []
            for rel_path in file_list:
                abs_path = os.path.normpath(os.path.join(project_root, rel_path)).replace("\\", "/")
                # 二次兜底过滤:隔离清单变更后，即使 file_list 尚未重建，也不向 AI 上下文注入被隔离文件
                if file_filter_config.is_isolated_path(abs_path):
                    continue
                abs_file_list.append(abs_path)
            # 拼接上下文内容
            project_context_prompt = "\n========== 当前开发项目上下文 ==========\n"
            project_context_prompt += f"当前开发项目名称:{CURRENT_PROJECT['project_name']}\n"
            project_context_prompt += f"项目根目录完整绝对路径:{project_root}\n"
            project_context_prompt += "项目文件清单（均为标准化绝对路径，可直接调用文件操作工具使用）:\n"
            if not abs_file_list:
                project_context_prompt += "✅ 当前为全局状态，如要进行项目开发请提醒用户选择相关项目，工作台使用项目隔离记忆方式\n"
            else:
                # 文件数超过100个自动截断，避免占用过多上下文Token
                if len(abs_file_list) > 100:
                    show_files = abs_file_list[:100]
                    project_context_prompt += "\n".join([f"- {p}" for p in show_files])
                    project_context_prompt += f"\n... 文件过多，仅显示前100个，可调用get_project_tree获取完整目录树\n"
                else:
                    project_context_prompt += "\n".join([f"- {p}" for p in abs_file_list]) + "\n"
            project_context_prompt += "💡 以上所有文件路径均为标准化绝对路径，统一使用/分隔符，可直接调用文件操作工具使用，无需自行拼接路径\n"
            project_context_prompt += "==================================\n"

    # 4. 拼接记忆到prompt
    # 【sys_tail / sys_head:inject_order 开关】
    # - old:与改造前逐字一致（head=项目上下文+记忆召回；tail=人设+system_prompt+固定召回+角色清单）
    # - new:head=人设+system_prompt+固定召回（含插件）；tail=记忆召回(倒序)+项目上下文+角色清单+规则锚
    _orchestrator_cfg = {}
    try:
        _orchestrator_cfg = load_config().get("orchestrator") or {}
    except Exception:
        _orchestrator_cfg = {}
    _inject_order = str(_orchestrator_cfg.get("inject_order", "new") or "new")

    # 【方案A 2026-12-05】上下文结构:最近 N 轮用真实消息（可缓存），更早的仍走摘要
    _ctx_cfg = {}
    try:
        _ctx_cfg = load_config().get("context") or {}
    except Exception:
        _ctx_cfg = {}
    _real_hist_on = bool(_ctx_cfg.get("real_history", True))
    # 【2026-12-14】取消历史轮数/字符上限：历史只追加，达到 token 阈值由压缩器处理
    _real_rounds = 10 ** 9
    _real_max_chars = 10 ** 9
    _real_msgs = []
    _anchor = 0
    if _real_hist_on:
        try:
            import context_builder as _cb
            _total = len(session_history or [])
            _ctx_key = f"{current_project_name}:{req.session_id}"  # 按项目+会话隔离锚点
            _anchor = _ctx_anchor_get(_ctx_key, _total, _real_rounds)
            _slice = list(session_history or [])[_anchor:]
            _real_msgs = _cb.build_real_history_msgs(_slice, rounds=10 ** 6,
                                                     max_chars=_real_max_chars)
            _chars = sum(len(m["content"]) for m in _real_msgs)
            # 超预算 → 整体压缩一次:锚点重新落到最近 N 轮（此后又稳定追加）
            if _chars > _real_max_chars and _total > _real_rounds:
                _anchor = max(0, _total - _real_rounds)
                _ctx_anchor_set(_ctx_key, _anchor)
                _real_msgs = _cb.build_real_history_msgs(list(session_history)[_anchor:],
                                                         rounds=10 ** 6, max_chars=_real_max_chars)
                _chars = sum(len(m["content"]) for m in _real_msgs)
                print(f"[CTX] 历史超预算，已压缩并重设锚点 anchor={_anchor}")
            print(f"[CTX] 真实历史 {len(_real_msgs)} 条 / {_chars} 字符（anchor={_anchor}）")
        except Exception as _cb_err:
            print(f"⚠️ 真实历史构造失败（回退摘要）: {_cb_err}")
            _real_msgs = []
            _real_hist_on = False

    # 人设段
    # 【方案B】历史记忆文本块（倒序，最新在前）:new 时放 tail 前部；old 时历史回 messages
    _history_text = ""
    if _inject_order != "old":
        try:
            _history_text = _build_history_text(
                (list(session_history or [])[:_anchor] if (_real_msgs and _anchor > 0) else session_history))
        except Exception as _he:
            print(f"⚠️ 历史记忆文本块构造失败（不影响主对话）: {_he}")
            _history_text = ""
    # 【方案B 2026-12-06】消息账本优先:直接复用上一轮实际发送的消息（含工具结果），
    #   让"新一轮请求 = 上一轮请求 + 新消息"，缓存前缀才能连续命中。
    _ledger_on = bool(_ctx_cfg.get("ledger", True))
    # 【2026-12-06】按 token 预算换算字符上限:窗口 × 60% ÷ (1 字符≈1.6 token)
    try:
        _win_tokens = int(
            (_slot_cfg or {}).get("context_window_tokens")
            or _ctx_cfg.get("context_window_tokens", 0)
            or 0
        )
        _ledger_max_cfg = int(_ctx_cfg.get("ledger_max_chars", 400000) or 400000)
        # 账本不再按 60% 窗口裁剪，保留到窗口上限，由压缩器决定何时压
        _ledger_budget = (int(_win_tokens * 1.8) if _win_tokens > 0 else 10 ** 9)
        print(f"[CTX] 账本预算 {_ledger_budget} 字符（窗口 {_win_tokens or '未配置'} token）")
    except Exception:
        _ledger_budget = 400000
    if _ledger_on and _inject_order != "old":
        try:
            import msg_ledger as _ml
            _lm = _ml.load(current_project_name, req.session_id)
            if _lm:
                _real_msgs = _lm
                _history_text = ""   # 账本已含历史，不再拼摘要文本
                print(f"[CTX] 账本历史 {len(_lm)} 条 / {sum(len(str(m.get('content') or '')) for m in _lm)} 字符")
                # 【2026-12-13】token 压力同步压缩：发请求前判断，超阈值才压
                _compaction_announced = False
                try:
                    import context_compactor as _cc
                    import context_compactor_tokens as _cct
                    _win = int(
                        (_slot_cfg or {}).get("context_window_tokens")
                        or _ctx_cfg.get("context_window_tokens", 1000000)
                        or 1000000
                    )
                    _cmp = (_slot_cfg.get("compaction") or {}) if isinstance(_slot_cfg, dict) else {}
                    _ratio = float((_slot_cfg or {}).get("compact_threshold_ratio")
                                   or _cmp.get("threshold_ratio") or 0.7)
                    _retain = float((_slot_cfg or {}).get("compact_retain_ratio")
                                    or _cmp.get("retain_ratio") or 0.2)
                    _sum_cap = int(_cmp.get("summary_max_chars") or 20000)
                    try:
                        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "compaction_events.jsonl"), "a", encoding="utf-8") as _cf:
                            _cf.write(__import__("json").dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event": "enter",
                                                                "msgs": len(_lm), "win": _win, "ratio": _ratio,
                                                                "retain": _retain}, ensure_ascii=False) + "\n")
                    except Exception as _e:
                        _exc_trace("compaction_event_log", _e)
                    _trace_sched(f"compaction_start session={req.session_id} msgs={len(_lm)}")
                    try:
                        _est_now = _cct.estimate_tokens(_lm)
                        _threshold_now = min(
                            int(_win * float(_ratio or 0.8)),
                            int(_win) - int(_cct.OUTPUT_RESERVE_TOKENS) - int(_cct.SAFETY_TOKENS),
                        )
                        if _est_now > _threshold_now:
                            _compaction_announced = True
                            push_sse_message(req.session_id, {
                                "type": "context_compacting",
                                "content": "上下文已达到压缩阈值，正在整理并压缩记忆",
                                "before_tokens": _est_now,
                                "threshold": _threshold_now,
                                "window": _win,
                                "timestamp": time.time(),
                            })
                    except Exception as _e:
                        _exc_trace("compaction_event_post", _e)
                    _rest = await asyncio.to_thread(
                        _cct.compact_sync, current_project_name, req.session_id,
                        _slot_no, _win, _ratio, _retain,
                        max_summary_chars=_sum_cap)
                    _trace_sched(f"compaction_done session={req.session_id}")
                    if _rest is not None:
                        _real_msgs = _rest
                    else:
                        if _compaction_announced:
                            push_sse_message(req.session_id, {
                                "type": "context_compacted",
                                "ok": False,
                                "content": "记忆压缩未产生摘要，已保留原上下文",
                                "before_tokens": locals().get("_est_now", 0),
                                "timestamp": time.time(),
                            })
                    _dg = _cc.load_digest(current_project_name, req.session_id)
                    if _dg:
                        _real_msgs = [_cc.digest_message(_dg)] + list(_real_msgs)
                    if _rest is not None and _compaction_announced:
                        try:
                            _after_tokens = _cct.estimate_tokens(_rest)
                        except Exception:
                            _after_tokens = 0
                        push_sse_message(req.session_id, {
                            "type": "context_compacted",
                            "ok": True,
                            "content": "记忆压缩完成，摘要已进入当前上下文",
                            "before_tokens": locals().get("_est_now", 0),
                            "after_tokens": _after_tokens,
                            "summary_chars": len(_dg or ""),
                            "timestamp": time.time(),
                        })
                except Exception as _ce:
                    print(f"⚠️ 主控压缩失败（保留原账本）: {_ce}")
                    if locals().get("_compaction_announced"):
                        push_sse_message(req.session_id, {
                            "type": "context_compacted",
                            "ok": False,
                            "content": f"记忆压缩失败，已保留原上下文: {str(_ce)[:160]}",
                            "timestamp": time.time(),
                        })
                    try:
                        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "compaction_events.jsonl"), "a", encoding="utf-8") as _cf:
                            _cf.write(__import__("json").dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                                "event": "error", "msg": str(_ce)[:300]},
                                                               ensure_ascii=False) + "\n")
                    except Exception as _e:
                        _exc_trace("compaction_event_log_write", _e)
        except Exception as _le:
            print(f"⚠️ 账本读取失败（回退重建）: {_le}")

    _persona_block = ""
    if _persona_prompt:
        _persona_block += f"========== 模型人设（{_persona_name or _slot_cfg.get('display_name', '')}）==========\n{_persona_prompt}\n==================================\n"
    # 固定召回段（fixed_prompt 顶部已拼入插件清单）
    _fixed_block = ""
    if fixed_prompt.strip():
        _fixed_block += "\n========== 固定召回内容 ==========\n"
        _fixed_block += fixed_prompt + "\n"
        _fixed_block += "==================================\n"
    # 工具清单（按槽位 enabled_tools 过滤，空=全部）
    try:
        import tool_registry as _tr
        _mcp_tools = []
        try:
            import mcp_client as _mc
            _mcp_tools = _mc.list_tools_fast()
        except Exception as _mce:
            print(f"⚠️ MCP 工具发现失败（忽略）: {_mce}")
        _extra_tools = list(_mcp_tools or [])
        try:
            import tool_recipes as _trc
            _extra_tools += _trc.render_for_registry()
        except Exception as _tre:
            print(f"⚠️ 配方工具注入失败（忽略）: {_tre}")
        _tools_text = _tr.render((_slot_cfg or {}).get("enabled_tools") or [], extra=_extra_tools)
        _trace_sched(f"tools_ready session={req.session_id} count={len(_extra_tools)}")
        if _tools_text.strip():
            _fixed_block += "\n" + _tools_text + "\n"
    except Exception as _tre:
        print(f"⚠️ 工具清单注入失败（不影响对话）: {_tre}")
    # 可派发角色清单段
    _roles_block = ""
    try:
        _dispatchable = [r for r in _orch.build_role_pool() if int(r.get("slot", 0) or 0) != _slot_no]
        if _dispatchable:
            _roles_block += "\n========== 可派发角色清单 ==========\n"
            _roles_block += _orch.pool_brief(_dispatchable) + "\n"
            _roles_block += "【派发协议】如需把任务派给某角色，请在回复正文中以 @人设名 标记（如 @开发），系统会自动派发。\n"
            _roles_block += "==================================\n"
    except Exception as _rp_err:
        print(f"⚠️ 可派发角色清单注入失败（不影响主对话）: {_rp_err}")

    # 记忆召回（倒序）
    _mem_items = [mem["content"] for mem in recall_result["memory_recall"]]
    _mem_items.reverse()
    _memory_reversed = ""
    if _mem_items:
        _memory_reversed = "\n【历史关联记忆召回】召回记忆作为参考\n" + "\n".join(_mem_items)

    _rule_anchor = "以上规则已在开头完整给出，最后重申：禁正文写工具结果、禁自拼 JSON、禁 reasoning 里放调用。"
    # 【2026-12-14】动态内容统一放当前用户消息尾部，系统头保持稳定（缓存友好）
    _dyn_tail = ""

    if _inject_order == "old":
        sys_tail = _persona_block
        if req.system_prompt:
            sys_tail += req.system_prompt
        sys_tail += _fixed_block
        _dyn_tail += _roles_block
        # 【阶段二】用户确认时提醒主控：先 task_close 归档，再补要点
        try:
            import base_tools as _bt_pc
            import glob as _glob_pc
            _tdir_pc = os.path.join(_bt_pc._work_root(), "项目文档", "任务")
            _pend_pc = []
            for _f_pc in _glob_pc.glob(os.path.join(_tdir_pc, "*.md")):
                try:
                    if "状态: 待确认" in open(_f_pc, encoding="utf-8").read():
                        _pend_pc.append(os.path.basename(_f_pc)[:-3])
                except Exception:
                    continue
            _confirm_words = ("可以了", "确认", "完成", "收口", "定稿", "归档")
            if _pend_pc and any(w in str(req.query or "") for w in _confirm_words):
                sys_tail += (f"\n任务 {','.join(_pend_pc[:3])} 已到「待确认」，等你确认。"
                             f"确认完成后可用 task_close 归档（系统不会自动归档）；要点可在归档后补。\n")
        except Exception as _pc_e:
            print(f"[CTX] 待确认任务提醒注入失败（忽略）: {str(_pc_e)[:100]}")
        sys_head = ""
        if project_context_prompt.strip():
            sys_head += project_context_prompt
        if memory_prompt.strip():
            sys_head += memory_prompt + "\n"
    else:
        sys_head = _persona_block
        if req.system_prompt:
            sys_head += req.system_prompt
        sys_head += _fixed_block
        if _real_msgs:
            try:
                import context_builder as _cb2
                sys_head += "\n" + _cb2.real_history_marker() + "\n"
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
        sys_tail = ""
        if _history_text.strip():
            sys_tail += _history_text + "\n"
        if _memory_reversed.strip():
            sys_tail += _memory_reversed + "\n"
        if project_context_prompt.strip():
            sys_tail += project_context_prompt
        _dyn_tail += _roles_block
        sys_tail += "\n" + _rule_anchor + "\n"
    # 【2026-12-04】注入「进行中任务」:主控据此避让忙碌角色、回答"在跑什么"。
    try:
        _dyn_tail += _build_running_tasks_block()
    except Exception as _rbe:
        print(f"⚠️ 进行中任务注入失败（不影响主对话）: {_rbe}")
    # 【2026-12-08】系统通知（合并注入，不占对话轮次、不唤醒）
    try:
        import system_notice as _sn2
        _notices = _sn2.take(current_project_name)
        if _notices:
            _dyn_tail += "\n========== 系统通知 ==========\n"
            for _nt in _notices[:5]:
                _dyn_tail += f"- {_nt}\n"
            _dyn_tail += "==================================\n"
    except Exception as _ne2:
        print(f"⚠️ 系统通知注入失败（不影响对话）: {_ne2}")
    # 【2026-12-06】未完成卡片链提醒
    try:
        _dyn_tail += _build_card_chains_block()
    except Exception as _cbe:
        print(f"⚠️ 卡片链注入失败（不影响主对话）: {_cbe}")
    # 【历史对话】不再拼成字符串塞进 system（原「最近N轮对话」段已删除），
    # 改为下方 conv_msgs 构造的真实 user/assistant 消息对，保证历史在前、身份规则在后紧邻生成

    # 4. 先打印调试上下文，再调用模型推理
    # 调试用:打印最终传给模型的两段 system（head/tail），不需要可以注释
    print("\n========== 传给AI的完整上下文(sys_head) ==========\n", sys_head, "\n=======================================\n")
    print("\n========== 传给AI的完整上下文(sys_tail) ==========\n", sys_tail, "\n=======================================\n")
    # 附件智能分流处理：自动判断直传/工具调用
    content_list = [{"type": "text", "text": req.query}]
    use_direct_mode = False # 标记是否使用直传模式
    _image_hints = []  # 【多图修正】收集所有图片附件的提示文案，循环结束后统一前置，避免后图覆盖前图提示导致顺序颠倒
    
    if req.attachments:
        for att in req.attachments:
            ext = att['ext'].lower()
            size = att['size']
            local_path = att['local_path']
            original_name = att['original_name']
            
            # 判断是否符合图片直传条件
            if ext in DIRECT_UPLOAD_CONFIG['image']['exts'] and size <= DIRECT_UPLOAD_CONFIG['image']['max_size']:
                use_direct_mode = True
                # 【多图修正】每张图片各收集一条提示（顺序即发送顺序），循环结束后统一前置到提问原文上方
                # 图片本体不再写入账本；提示文本保留只读路径，便于后续按需重新读取。
                _image_hints.append(f"{original_name}（本地路径:{local_path}）")
                # 图片转base64直传
                with open(local_path, "rb") as f:
                    base64_data = base64.b64encode(f.read()).decode('utf-8')
                    content_list.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:image/{ext};base64,{base64_data}"}
                    })
            # 判断是否符合文本文件直传条件
            elif ext in DIRECT_UPLOAD_CONFIG['text']['exts'] and size <= DIRECT_UPLOAD_CONFIG['text']['max_size']:
                # 文本文件直接读内容拼到提问
                with open(local_path, "r", encoding="utf-8", errors="ignore") as f:
                    text_content = f.read()
                content_list[0]['text'] = f"📎 上传的文件【{original_name}】内容：\n```\n{text_content}\n```\n\n用户提问：{content_list[0]['text']}"
            # 不符合直传条件，传路径给AI调用工具
            else:
                content_list[0]['text'] = f"📎 上传的文件【{original_name}】本地路径:{local_path}\n请调用对应工具读取文件内容后响应用户提问。\n\n用户提问:{content_list[0]['text']}"
        # 【多图修正】所有附件处理完毕后统一前置图片提示:每张图独立一行，顺序与发送顺序一致（图A→图B→→原文）
        if _image_hints:
            _hint_block = "\n".join([f"（用户上传了图片【{_n}】）" for _n in _image_hints])
            content_list[0]['text'] = f"{_hint_block}\n\n{content_list[0]['text']}"
    
    # CTX-ORDER-001:会话累积区（历史正序 + 当前用户消息），工具结果跨轮追加于此，永不清空
    # messages 每轮由 _compose_chat_messages 临时组装，保证末尾 system（身份+工具+规则）恒紧邻生成
    conv_msgs = []
    # 【方案B】new:历史记忆已转文本块放 tail，messages 只装当前任务；old:历史回 messages（改造前口径）
    if _inject_order == "old":
        if ENABLE_SHORT_CONTEXT and current_session:
            for _m in current_session:
                if isinstance(_m, dict) and _m.get("role") in ("user", "assistant") and _m.get("content"):
                    conv_msgs.append({"role": _m["role"], "content": _m["content"]})
    if _real_msgs:
        conv_msgs.extend(_real_msgs)
    if _dyn_tail.strip():
        content_list[0]['text'] = (content_list[0].get('text') or "") + "\n\n" + _dyn_tail
    conv_msgs.append({"role": "user", "content": content_list if use_direct_mode else content_list[0]['text']})

    # 【2026-12-04】按轮留存本轮的模型原文，供派发时挑选「含任务单/@角色」的那一轮。
    #   原实现把多轮文本 + 工具调用 JSON 全量累积进 response 后整段派发，
    #   次级模型会照抄前面的格式；这里只用于挑选，不改落盘与展示口径。
    _round_texts = []

    # 从槽位配置读取每轮回复最大次数（承接页面「回复上限」语义 max_reply_rounds），缺失时回退 20
    config = load_config()
    max_tool_calls = int(_slot_cfg.get("max_reply_rounds", 20) or 20) if _slot_cfg else int(config.get("max_reply_rounds", 20) or 20)
    current_calls = 0
    response = ""
    last_tool_calls = [] # 记录最近2次工具调用，检测重复调用死循环
    consecutive_errors = 0 # 连续错误计数，超过2次自动停止
    _usage_snapshot = None  # 最近一次 usage
    # 【2026-12-06】按次累加:一轮可能有多回工具调用，之前只记最后一次导致用量被低估
    _usage_total = {"prompt": 0, "completion": 0, "hit": 0, "miss": 0, "calls": 0}
    current_round = 1  # 记录当前交互轮次
    structured_content = ""  # 存储结构化的交互内容，用于记忆写入
    _empty_body_retried = False
    _native_retry = 0
    _loop_retry_count = 0
    while current_calls < max_tool_calls:
        # CTX-ORDER-001:每轮调用模型前重新组装 messages（末尾 system 恒紧邻生成）
        messages = _compose_chat_messages(sys_head, conv_msgs, sys_tail, SUPPORT_MULTI_SYSTEM)
        # 连续50次错误自动停止，避免死循环
        if consecutive_errors >= 50:
            response += "\n⚠️ 已连续50次执行错误，自动停止当前任务，请检查指令是否正确。"
            break
        # 检查是否收到停止信号，收到立即终止整个任务
        if req.session_id in CHAT_STOP_SIGNALS:
            response += "\n\n[已手动终止输出]"
            break
        try:
            # 模型推理（按模型槽位调用独立客户端:api_url/model_name/api_key/timeout/temperature/max_tokens 全部来自 models_config.json）
            # AI思考模式开关:开启（thinking=True）时通过 extra_body 透传 reasoning_effort="high" 驱动深度思考；
            # 关闭时完全不带该参数（而非传 None），避免部分推理客户端拒绝空值导致调用失败
            # 【甲+乙】标准 OpenAI SDK 的 chat.completions.create() 不认顶层 reasoning_effort（会抛 unexpected keyword argument）；
            #   甲:统一放进 extra_body 官方透传口子，网关不认也仅是无害参数，不报错；
            #   乙:万一某客户端连 extra_body 都不支持 → try/except TypeError 去掉该参数原样重试一次，兜底绝不崩。
            _reasoning_on = bool(getattr(req, "thinking", False))
            from model_registry import get_client as _get_slot_client
            _slot_client = _get_slot_client(_slot_no)
            _slot_max_tokens = int(_slot_cfg.get("max_tokens", 0) or 0)
            try:
                import cache_diag as _cd_main
                _cd_main.record(getattr(req, "model_slot", 1), req.session_id, messages, tag="main")
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
            if current_calls == 0:
                _trace_sched(f"model_call_start session={req.session_id}")
            _slot_call_kwargs = {
                "model": _slot_cfg.get("model_name", ""),
                "messages": messages,
                "temperature": float(_slot_cfg.get("temperature", 0.5) or 0.5),
                "top_p": 0.9,
                "stream": True,
                "stream_options": {"include_usage": True},
                "timeout": int(_slot_cfg.get("timeout", 200) or 200),
            }
            if _slot_max_tokens > 0:
                _slot_call_kwargs["max_tokens"] = _slot_max_tokens
            if _reasoning_on:
                # 双保险口径:方舟（doubao-seed 系）认 thinking；OpenAI 系认 reasoning_effort；互不认均为无害透传
                _slot_call_kwargs["extra_body"] = {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
            # 【2026-12-05】统一容错:任何可选参数（stream_options / extra_body）不被支持时，
            #   去掉该参数原样重试一次，绝不因为"想统计用量"而让整轮对话失败。
            async def _create_stream_with(kw):
                return await asyncio.to_thread(lambda: _slot_client.chat.completions.create(**kw))

            # 流式连接尚未建立时也要能响应用户中断：上游 create() 可能长时间不返回，
            # 不能等第一个 chunk 才检查停止信号。
            async def _create_stream_with_stop(kw):
                _ctask = asyncio.create_task(_create_stream_with(kw))
                while not _ctask.done():
                    if req.session_id in CHAT_STOP_SIGNALS:
                        _ctask.cancel()
                        def _consume_cancelled(_t):
                            try:
                                _t.exception()
                            except Exception as _e:
                                _exc_trace("consume_cancelled_exc", _e)
                        _ctask.add_done_callback(_consume_cancelled)
                        return None
                    await asyncio.sleep(0.2)
                return await _ctask

            try:
                output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                if output_stream is not None and current_calls == 0:
                    _trace_sched(f"model_stream_open session={req.session_id}")
            except Exception as _call_err:
                _emsg = str(_call_err)
                _dropped = False
                if "stream_options" in _emsg:
                    _slot_call_kwargs.pop("stream_options", None)
                    _dropped = True
                if _reasoning_on and ("reasoning_effort" in _emsg or "extra_body" in _emsg or "thinking" in _emsg):
                    _slot_call_kwargs.pop("extra_body", None)
                    _dropped = True
                if _dropped:
                    print(f"⚠️ 部分调用参数不被支持，已去掉后重试:{_emsg[:120]}")
                    output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                elif any(k in _emsg.lower() for k in
                         ("context length", "context_length", "maximum context", "too long",
                          "context window", "tokens exceed")):
                    # 【2026-12-06】超窗自动压缩:保留 system + 最近 40 条，砍半账本后重试一次
                    _all_msgs = list(_slot_call_kwargs.get("messages") or [])
                    _sys_msgs = [m for m in _all_msgs if isinstance(m, dict) and m.get("role") == "system"]
                    _tail_msgs = _all_msgs[-40:] if len(_all_msgs) > 40 else _all_msgs
                    _slot_call_kwargs["messages"] = _sys_msgs + _tail_msgs
                    try:
                        import msg_ledger as _mlc
                        _mlc.save(current_project_name, req.session_id,
                                  _slot_call_kwargs["messages"],
                                  max_chars=10 ** 9)
                    except Exception as _e:
                        _exc_trace("compact_ledger_save", _e)
                    print(f"⚠️ 上下文超窗，已压缩到 {len(_slot_call_kwargs['messages'])} 条后重试:{_emsg[:120]}")
                    output_stream = await _create_stream_with_stop(_slot_call_kwargs)
                else:
                    raise

            if output_stream is None:
                print(f"[API] 模型连接建立前收到停止信号（session={req.session_id}）")
                break

            current_response = ""
            _manual_stop = False
            _loop_hit = None
            _usage_snapshot = None
            current_calls += 1
            # 流式接收输出，逐块推送前端
            reasoning_content = ""
            
            # 用独立线程执行同步流式生成器，主事件循环只 await 队列，避免同步 next() 独占事件循环导致全站卡死
            _chunk_queue = asyncio.Queue()
            _consumer_loop = asyncio.get_running_loop()
            _chunk_sentinel = object()
            _stream_stop = threading.Event()

            def _produce_chunks():
                try:
                    for _chunk in output_stream:
                        if _stream_stop.is_set():
                            break
                        _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, _chunk)
                except Exception as _err:
                    _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, ("__stream_error__", _err))
                finally:
                    _consumer_loop.call_soon_threadsafe(_chunk_queue.put_nowait, _chunk_sentinel)

            _producer_thread = threading.Thread(target=_produce_chunks, daemon=True)
            _producer_thread.start()

            # 【2026-12-06】流式卡住检测:上游只发了 usage 却不结束流时，避免线程永久等待
            try:
                _stall_sec = int((load_config().get("llm") or {}).get("stream_stall_sec", 180) or 180)
            except Exception:
                _stall_sec = 180
            _last_chunk_at = time.time()
            while True:
                # 等待 chunk 时也轮询停止信号；否则上游迟迟不返回首块时，
                # 用户点中断后界面会一直停在“连接中”，新消息还会被当成补充信息排队。
                if req.session_id in CHAT_STOP_SIGNALS:
                    _stream_stop.set()
                    _manual_stop = True
                    break
                try:
                    chunk = await asyncio.wait_for(_chunk_queue.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    if time.time() - _last_chunk_at < _stall_sec:
                        continue
                    # 【2026-12-06 P0】RAG 建索引期间不判卡住（避免误杀正常任务）
                    try:
                        import rag_manager as _rm
                        _rag_busy = bool(_rm.rag_busy())
                    except Exception:
                        _rag_busy = False
                    if _rag_busy:
                        print(f"[LLM] {_stall_sec}s 无输出，但 RAG 正在建索引，继续等待（槽位 {_slot_no}）")
                        continue
                    _stream_stop.set()
                    print(f"⚠️ 模型流式输出卡住超过 {_stall_sec}s（槽位 {_slot_no}），按中断处理")
                    raise RuntimeError(f"模型流式输出卡住超过 {_stall_sec}s（上游未结束流）")
                _last_chunk_at = time.time()
                if current_calls == 0 and not locals().get("_first_chunk_traced"):
                    _first_chunk_traced = True
                    _trace_sched(f"model_first_chunk session={req.session_id}")
                if chunk is _chunk_sentinel:
                    break
                if isinstance(chunk, tuple) and len(chunk) == 2 and chunk[0] == "__stream_error__":
                    raise chunk[1]
                # 检查停止信号，收到立即终止流式输出
                if req.session_id in CHAT_STOP_SIGNALS:
                    _stream_stop.set()
                    _manual_stop = True
                    break
                # 兼容 OpenAI SDK 对象（ChatCompletionChunk）与 dict 两种返回形态:SDK 对象属性访问优先，dict 下标兜底
                # （切换 get_client(slot) 后返回的是 SDK 对象，chunk["choices"] 会抛 not subscriptable）
                _u = getattr(chunk, "usage", None)
                if _u is None and isinstance(chunk, dict):
                    _u = chunk.get("usage")
                if _u:
                    # 只保留当前流最后一个 usage 快照。部分兼容接口会在每个
                    # chunk 都返回累计 usage，逐块累加会把一次调用放大几百倍。
                    _usage_snapshot = _u
                _choices = getattr(chunk, "choices", None)
                if _choices is None and isinstance(chunk, dict):
                    _choices = chunk.get("choices") or []
                if not _choices:
                    continue
                _choice = _choices[0]
                _delta = getattr(_choice, "delta", None)
                if _delta is None and isinstance(_choice, dict):
                    _delta = _choice.get("delta")
                if _delta is None:
                    continue
                delta_content = (getattr(_delta, "content", None) if not isinstance(_delta, dict) else _delta.get("content")) or ""
                # 直接读取模型返回的专用思考内容字段（豆包/深度思考模型原生支持，无需自己解析<|im_start|>标签）
                delta_reasoning = (getattr(_delta, "reasoning_content", None) if not isinstance(_delta, dict) else _delta.get("reasoning_content")) or ""
                current_response += delta_content
                
                # 推送思考内容（增量推送，无需等全部输出完）
                if delta_reasoning:
                    reasoning_content += delta_reasoning
                    push_sse_message(req.session_id, {
                        "type": "ai_reasoning",
                        "content": delta_reasoning,
                        "timestamp": time.time()
                    })
                
                # 推送实时正式内容（永远不会被思考逻辑打断，代码里的<|im_start|>字符串再也不会被误判）
                if delta_content:
                    push_sse_message(req.session_id, {
                        "type": "ai_output_stream",
                        "content": delta_content,
                        "timestamp": time.time()
                    })

                # 思考/正文退化重复检测：模型持续输出重复字符或短模式时，
                # 不等待上游自然结束，立即中止本轮流。
                if not _loop_hit:
                    _loop_hit = _loop_guard.detect_repetition(reasoning_content, "reasoning")
                if not _loop_hit:
                    _loop_hit = _loop_guard.detect_repetition(current_response, "content")
                if _loop_hit:
                    _stream_stop.set()
                    break
                
                # 不在 finish_reason 处提前退出：OpenAI/部分兼容渠道会在 finish_reason
                # 之后再补一个只带 usage 的 chunk。提前 break 会导致主控用量和
                # prompt_cache_hit_tokens 丢失，统计看板只剩次级模型记录。
            # 通知生产者线程停止，释放底层流式连接
            _stream_stop.set()

            # 当前 API 调用结束后只记一次真实用量（取最后一个累计快照）。
            if _usage_snapshot is not None:
                try:
                    import usage_stats as _us_call
                    _uv = _us_call.extract_usage(_usage_snapshot)
                    _usage_total["prompt"] += _uv["prompt"]
                    _usage_total["completion"] += _uv["completion"]
                    _usage_total["hit"] += _uv["hit"]
                    _usage_total["miss"] += _uv["miss"]
                    _usage_total["calls"] += 1
                    _us_call.record(
                        slot=_slot_no,
                        model=str(_slot_cfg.get("model_name", "")),
                        prompt_tokens=_uv["prompt"],
                        completion_tokens=_uv["completion"],
                        cache_hit=_uv["hit"],
                        cache_miss=_uv["miss"],
                        source="api_call",
                        session_id=req.session_id,
                        calls=1,
                    )
                except Exception as _e:
                    if not isinstance(_e, ModuleNotFoundError):
                        _exc_trace("opt_import", _e)

            if _manual_stop:
                # 用户主动中断：不继续解析/执行本轮半截工具调用。
                response += current_response
                print(f"[API] 用户手动中断模型输出（session={req.session_id}）")
                break

            if _loop_hit:
                _loop_kind = str(_loop_hit.get("kind") or "repeat")
                _loop_msg = (
                    "检测到思考输出连续重复（" + _loop_kind + "），已中止本轮。"
                    if _loop_hit.get("source") == "reasoning"
                    else "检测到回复输出连续重复（" + _loop_kind + "），已中止本轮。"
                )
                _will_retry = _loop_retry_count < 1
                push_sse_message(req.session_id, {
                    "type": "ai_loop_detected",
                    "content": _loop_msg,
                    "source": _loop_hit.get("source"),
                    "kind": _loop_kind,
                    "retry": _will_retry,
                    "timestamp": time.time(),
                })
                if _will_retry:
                    _loop_retry_count += 1
                    # 只把简短纠正反馈给模型；绝不把重复出来的大段内容回灌上下文。
                    conv_msgs.append({
                        "role": "system",
                        "content": (
                            "【系统检测】上一轮思考/回复出现连续重复，已被中止。"
                            "请重新分析当前任务，只输出简洁结论和必要的下一步，"
                            "避免重复输出同一字符或同一段内容。"
                        ),
                    })
                    print(f"[API] 检测到输出循环，已中止并重试（session={req.session_id}）")
                    continue
                response += "\n\n⚠️ " + _loop_msg
                print(f"[API] 检测到输出循环，重试后仍重复，停止（session={req.session_id}）")
                break
            
            # 最后推送完整的正式内容，对齐原有逻辑
            push_sse_message(req.session_id, {
                "type": "ai_output",
                "content": current_response.strip(),
                "timestamp": time.time()
            })

            all_exec_results = []
            # 新增:处理纯文本格式的工具调用请求，自动转换为模板生成的合法JSON指令
            import re
            # 【P0 兜底 2026-10-12】解析前先做一次"未闭合补足":AI 输出可能被模型/网络原生截断，
            #   或 AI 漏写结束标记 → 下方全量匹配会把这部分块静默丢弃 → 文件没写成 / 任务中断。
            #   这里只补结束标记、不补内容；残缺内容由 AI 在回读校验环节自行发现并续写剩余部分。
            # 严格协议模式：检测到原生工具调用 → 不执行，要求模型用平台格式重发
            try:
                import tool_protocol_guard as _tpg
                _native = _tpg.detect_native_tool_call(current_response)
                if _native and not _tpg.has_platform_block(current_response):
                    _native_retry += 1
                    if _native_retry > 2:
                        _raw_snip = str(_native.get("snippet") or "")[:400]
                        response = (f"❌ 模型未按工具协议输出（{_native.get('format')}）。\n"
                                    f"原始片段：\n{_raw_snip}\n"
                                    "请改用平台格式，或换一个支持文本工具协议的模型。")
                        break
                    # 历史去污：不把原生调用原文留在对话里，避免模型下一轮模仿
                    conv_msgs.append({"role": "assistant",
                                      "content": "[原生工具调用已拦截，已要求改用平台格式]"})
                    conv_msgs.append({"role": "user",
                                      "content": _tpg.correction_message(str(_native.get("format")))})
                    print(f"[API] 原生工具协议({_native.get('format')})，已要求重发 {_native_retry}/2")
                    continue
            except Exception as _tpg_e:
                print(f"[API] 协议检测失败（忽略）: {_tpg_e}")
            _autoclosed_response, _autoclose_padded = _autoclose_tool_blocks(current_response)
            if _autoclose_padded > 0:
                # 未补足时函数返回原文，此分支不进入，行为与改动前 100% 一致
                current_response = _autoclosed_response
                # 提示不带❌前缀，不参与连续错误计数，避免长任务被连续误杀
                all_exec_results.append(
                    f"⚠️ 系统检测到本轮回复中有 {_autoclose_padded} 个工具块缺少结束标记，"
                    "已在解析前自动补全（仅补标记，不补内容）。"
                    "如本轮写入结果不完整，请对本轮工具执行结果进行回读校验，并继续补写剩余内容。"
                )
            # [A2B-B] 成对代码围栏保护:反引号内不参与识别，识别后逐块还原
            _a2b_fence_store = []
            def _a2b_fence_hide(_m):
                _a2b_fence_store.append(_m.group(0))
                return "__A2B_FENCE_" + str(len(_a2b_fence_store) - 1) + "__"
            _a2b_scan_text = re.sub(r"```[\s\S]*?```", _a2b_fence_hide, current_response)
            # [A2B-A] 结构校验:块内首个非空行必须是 工具名称<冒号>xxx，否则静默丢弃
            _a2b_tk_o = chr(0x3010) + "工具调用" + "开始" + chr(0x3011)
            _a2b_tk_c = chr(0x3010) + "工具调用" + "结束" + chr(0x3011)
            _a2b_colon = chr(0xFF1A)
            # 【2026-10-12 切块口径统一】由"非贪婪正则"改为"行首独占逐行扫描":
            #   正则 .*? 会把相邻两个块跨块合并成一个大块（首行变成叙述文字）→ 结构校验整批丢弃。
            #   改为与补全器同一套口径（行 strip 后与标记整行全等才算起止），保证每块首行即工具名。
            _a2b_raw = []
            _a2b_in_block = False
            _a2b_buf = []
            for _a2b_scan_line in _a2b_scan_text.splitlines():
                _a2b_s = _a2b_scan_line.strip()
                if _a2b_s == _a2b_tk_o:
                    _a2b_in_block = True
                    _a2b_buf = []
                elif _a2b_s == _a2b_tk_c:
                    if _a2b_in_block:
                        _a2b_raw.append("\n".join(_a2b_buf))
                        _a2b_in_block = False
                        _a2b_buf = []
                elif _a2b_in_block:
                    _a2b_buf.append(_a2b_scan_line)
            tool_blocks = []
            for _a2b_b in _a2b_raw:
                _a2b_b_restored = re.sub(r"__A2B_FENCE_(\d+)__", lambda _m: _a2b_fence_store[int(_m.group(1))], _a2b_b)
                _a2b_first = ""
                for _a2b_ln in _a2b_b_restored.splitlines():
                    if _a2b_ln.strip():
                        _a2b_first = _a2b_ln.strip()
                        break
                if re.match("^工具名称[" + _a2b_colon + r":]\s*\w+", _a2b_first):
                    tool_blocks.append(_a2b_b_restored)
            # 初始化待执行指令列表，仅接收自定义标记解析出来的合法指令
            json_blocks = []
            
            for block_content in tool_blocks:
                block_content = block_content.strip()
                tool_name = ""
                params = {}
                parse_success = False
                # 提取工具名
                tool_name_match = re.search(r'工具名称[：:]\s*(\w+)', block_content)
                if not tool_name_match:
                    all_exec_results.append('❌ 工具指令解析失败：缺少工具名称字段')
                    continue
                tool_name = tool_name_match.group(1).strip()
                # 提取参数列表
                params_match = re.search(r'参数列表[：:]\s*(.*)', block_content, re.S)
                if not params_match:
                    all_exec_results.append(f'❌ 工具指令解析失败：{tool_name}缺少参数列表字段')
                    continue
                params_str = params_match.group(1).strip()
                params = {}
                parse_success = False
                # 【FIX-MCP-SCHEMA-PARSE-001】MCP 参数名集合（解析前准备）
                _mcp_schema_names = None
                _mcp_required_names = []
                _mcp_unknown_keys = []

                # ========== 分通道解析：高风险编辑类工具走专用稳定通道，其他走通用灵活通道 ==========
                if tool_name in ("edit_file", "create_file"):
                    # 编辑专用解析通道：100%稳定优先，核心长参数直接按位置提取，杜绝内容误截断
                    try:
                        # 仅预处理短参数部分的全角冒号，长内容完全保留原始字符
                        params_str_norm = params_str.replace('：', ':', 50)
                        if tool_name == "edit_file":
                            # 提取短参数:file_name、operation
                            fn_match = re.search(r'^[ \t]*file_name[：:][ \t]*(.*?)(?=\n[ \t]*(operation|gzt_anchor|gzt_newtext|target_block|content)[：:]|\Z)', params_str_norm, re.S | re.M)
                            if fn_match:
                                params["file_name"] = fn_match.group(1).strip()
                            op_match = re.search(r'^[ \t]*operation[：:][ \t]*(.*?)(?=\n[ \t]*(gzt_anchor|gzt_newtext|target_block|content)[：:]|\Z)', params_str_norm, re.S | re.M)
                            if op_match:
                                params["operation"] = op_match.group(1).strip()
                            # 提取gzt_anchor:从gzt_anchor:后到gzt_newtext:前/块结束的所有内容，完全保留原始格式
                            tb_match = re.search(r'^[ \t]*gzt_anchor[：:][ \t]*(.*?)(?=\n[ \t]*gzt_newtext[：:]|\Z)', params_str_norm, re.S | re.M)
                            if tb_match:
                                tb_content = tb_match.group(1)
                                # 修复:如果内容以换行开头，去掉第一个换行符（保留后续缩进）
                                if tb_content.startswith('\n'):
                                    tb_content = tb_content[1:]
                                params["gzt_anchor"] = tb_content.rstrip('\n')
                            # 提取gzt_newtext:从gzt_newtext:后一直到块结束，一字不差保留
                            ct_match = re.search(r'^[ \t]*gzt_newtext[：:](.*)', params_str_norm, re.S | re.M)
                            if ct_match:
                                ct_content = ct_match.group(1)
                                # 修复:如果内容以换行开头，去掉第一个换行符（保留后续缩进）
                                if ct_content.startswith('\n'):
                                    ct_content = ct_content[1:]
                                params["gzt_newtext"] = ct_content.rstrip('\n')
                            # 校验必填参数:非首尾插入操作必须有gzt_anchor
                            op = params.get("operation", "")
                            required_params = ["file_name", "operation"]
                            if op not in ("insert_start", "insert_end"):
                                required_params.append("gzt_anchor")
                            parse_success = all(k in params for k in required_params)
                        
                        elif tool_name == "create_file":
                            # 提取短参数:path、is_dir
                            p_match = re.search(r'^[ \t]*path[：:][ \t]*(.*?)(?=\n[ \t]*(is_dir|gzt_newtext|content)[：:])', params_str_norm, re.S | re.M)
                            if p_match:
                                params["path"] = p_match.group(1).strip()
                            id_match = re.search(r'^[ \t]*is_dir[：:][ \t]*(.*?)(?=\n[ \t]*(?:gzt_newtext|content)[：:]|$)', params_str_norm, re.S | re.M)
                            if id_match:
                                id_val = id_match.group(1).strip()
                                # 专用通道内完成布尔类型转换，避免后续重复处理报错
                                if isinstance(id_val, str):
                                    params["is_dir"] = id_val.lower() in ("true", "1", "yes")
                                else:
                                    params["is_dir"] = bool(id_val)
                            # 提取gzt_newtext参数
                            c_match = re.search(r'^[ \t]*(?:gzt_newtext|content)[：:][ \t]*(.*)', params_str_norm, re.S | re.M)
                            if c_match:
                                content_val = c_match.group(1)
                                # 去掉开头换行符，保留所有原始缩进格式
                                if content_val.startswith('\n'):
                                    content_val = content_val[1:]
                                params["gzt_newtext"] = content_val.rstrip()
                            # 校验必填参数
                            parse_success = "path" in params
                    except Exception:
                        # 专用通道解析异常，自动回退到通用通道
                        parse_success = False

                # ========== 非编辑类工具/专用通道解析失败，走通用灵活解析通道 ==========
                if not parse_success:
                    # 预定义内置工具参数名，插件参数动态加载
                    ALL_PARAM_NAMES = {"file_name", "operation", "target_block", "content", "gzt_anchor", "gzt_newtext", "path", "is_dir", "old_path", "new_name", "query", "cmd",
                             # 基础提效工具参数（2026-12-08）
                             "root", "depth", "pattern", "symbol", "ext", "expr", "base",
                             "action", "text", "task_id", "max_lines", "dedupe", "grep", "args", "timeout",
                             "digest", "mainline", "report", "conclusion", "count", "archive", "source",
                             "goal", "done_when", "done", "scope", "boundary", "owner", "role", "state", "limit", "section",
                             "manual", "manual_anchor", "manual_path", "anchor", "manual_file"}
                    # 动态添加当前插件的所有参数名（如果是插件调用）
                    try:
                        import tool_registry as _trp
                        current_param_names = ALL_PARAM_NAMES | set(_trp.param_names(tool_name))
                    except Exception:
                        current_param_names = ALL_PARAM_NAMES.copy()
                    # 翻页参数仅read_file需要，按工具名放行，避免进入全局白名单污染其它工具的参数解析
                    if tool_name == "read_file":
                        current_param_names.update({"start_line", "end_line"})
                    # 符号定位参数仅locate_symbol需要，按工具名放行（file为通用词，避免进入全局白名单污染其它工具）
                    if tool_name == "locate_symbol":
                        current_param_names.update({"symbol", "file", "with_content"})
                    # 视频区间参数仅 read_media 需要，按工具名放行（FIX-VIDEO-RANGE-008）
                    if tool_name == "read_media":
                        current_param_names.update({"start", "duration"})
                    plugin_config = tool_template_manager.get_plugin_config(tool_name)
                    if plugin_config:
                        plugin_params = [p["name"] for p in plugin_config["parameters"]]
                        current_param_names.update(plugin_params)
                    
                    # 【FIX-MCP-SCHEMA-PARSE-001】MCP 工具的参数名以服务端 inputSchema 为准:
                    # 旧规则「任何顶格 key: 行都算新参数」会把脚本里的 for x: / if y: 当参数，
                    # 导致 code 被静默截断。schema 不可用时回退旧行为（任意顶格 key 均算参数）。
                    if str(tool_name).startswith("mcp__"):
                        try:
                            import mcp_client as _mc_schema
                            _sn, _sr = _mc_schema.tool_param_names(tool_name)
                            if _sn:
                                _mcp_schema_names = set(_sn)
                                _mcp_required_names = list(_sr or [])
                        except Exception:
                            _mcp_schema_names = None
                    _name_set_for_colon = set(current_param_names) | set(_mcp_schema_names or ())
                    current_param = None
                    current_value = []
                    for line in params_str.split('\n'):
                        # 仅替换行首参数名后的全角冒号，内容内部全角冒号完全保留
                        line_for_check = line
                        for p_name in _name_set_for_colon:
                            if line.lstrip().startswith(f"{p_name}："):
                                line_for_check = line.replace('：', ':', 1)
                                break
                        line_stripped = line_for_check.strip()
                        is_new_param = False
                        # 严格规则：只有顶格（无缩进）、是当前工具合法参数、未被解析过的行才判定为新参数
                        if not line.startswith((' ', '\t')) and ':' in line_stripped:
                            k_part, v_part = line_for_check.split(':', 1)
                            k = k_part.strip()
                            _is_mcp = str(tool_name).startswith("mcp__") or str(tool_name).startswith("recipe__")
                            if _mcp_schema_names is not None:
                                # schema 可用:只认 schema 里的参数名，其余顶格 key: 行按续行内容追加
                                _k_ok = bool(k) and (k in _mcp_schema_names) and (k not in params)
                                if k and (k not in params) and not _k_ok:
                                    _mcp_unknown_keys.append(k)
                            else:
                                # schema 不可用:回退旧行为，任意顶格 key: 都算新参数
                                _k_ok = (bool(k) and _is_mcp and (k not in params)) or (k in current_param_names and k not in params)
                            if _k_ok:
                                # 保存上一个参数内容
                                if current_param is not None:
                                    params[current_param] = '\n'.join(current_value).rstrip('\n')
                                current_param = k
                                current_value = [v_part]
                                is_new_param = True
                        # 非新参数行，原始内容直接追加，保留所有换行/缩进/特殊字符
                        if not is_new_param and current_param is not None:
                            current_value.append(line)
                    # 保存最后一个参数
                    if current_param is not None:
                        params[current_param] = '\n'.join(current_value).rstrip('\n')
                    parse_success = True
                # ========== 统一后置参数处理（所有通道通用） ==========
                # 兼容delete操作无需content字段，自动补全避免模板生成失败
                if tool_name == "edit_file" and params.get("operation") == "delete":
                    params["content"] = params.get("content", "")
                # 统一处理is_dir参数：字符串转布尔值，避免"False"被判定为True
                if "is_dir" in params and isinstance(params["is_dir"], str):
                    params["is_dir"] = params["is_dir"].strip().lower() == "true"
                # 自动识别JSON格式参数（数组/对象/数字/布尔值），兼容插件非字符串类型参数
                import json as _json
                for k, v in list(params.items()):
                    # 跳过content、target_block参数，避免文件内容/锚点被解析为Python对象导致写入/匹配失败
                    if k in ("content", "target_block", "gzt_newtext", "gzt_anchor"):
                        continue
                    if not isinstance(v, str):
                        continue
                    v_stripped = v.strip()
                    # 仅尝试解析以{/[/数字/true/false/null开头的内容，减少无效解析
                    if v_stripped and (v_stripped[0] in '{["0123456789-tfn' or v_stripped in ('true', 'false', 'null')):
                        try:
                            parsed_v = _json.loads(v_stripped)
                            # 仅替换非字符串类型的解析结果，普通字符串解析后还是字符串不替换，避免破坏普通文本参数
                            if not isinstance(parsed_v, str):
                                params[k] = parsed_v
                        except (_json.JSONDecodeError, ValueError):
                            # 解析失败说明是普通字符串，保留原值
                            pass
                # 动态获取当前工具的必填参数（内置工具+插件）
                current_required_params = []
                plugin_config = tool_template_manager.get_plugin_config(tool_name)
                if plugin_config:
                    current_required_params = [p["name"] for p in plugin_config["parameters"] if p.get("required", False)]
                else:
                    # 内置工具必填参数映射
                    builtin_required = {
                        "edit_file": ["file_name", "operation"],
                        "create_file": ["path"],
                        "read_file": ["file_name"],
                        "delete_file": ["file_name"],
                        "write_file": ["file_name", "content"],
                        "rename_file": ["old_path", "new_name"],
                        "exec_cmd": ["cmd"],
                        "rag_search": ["query"],
                        "locate_symbol": ["symbol"],
                        "get_project_tree": [],
                        "query_background_task": ["task_id"],
                        "cancel_background_task": ["task_id"]
                    }
                    current_required_params = builtin_required.get(tool_name, [])
                # 校验必填参数
                # 【FIX-MCP-SCHEMA-PARSE-001】MCP 工具额外按 inputSchema 的 required 校验，
                # 缺参数时把「未识别/疑似拼错的参数名」一并报出，避免静默吞掉。
                _req_check_list = list(current_required_params or [])
                if _mcp_required_names:
                    _req_check_list = list(dict.fromkeys(_req_check_list + list(_mcp_required_names)))
                for p in _req_check_list:
                    if p not in params or not str(params[p]).strip():
                        _tip = ""
                        if _mcp_unknown_keys:
                            _kw = {"if", "else", "elif", "for", "while", "try", "except", "finally", "def",
                                   "class", "with", "return", "import", "from", "raise", "assert", "break",
                                   "continue", "pass", "print"}
                            _sus = [x for x in dict.fromkeys(_mcp_unknown_keys)
                                    if str(x).isidentifier() and str(x) not in _kw]
                            if _sus:
                                _tip = "；检测到未识别的参数名（可能拼错）:" + "、".join(_sus[:5])
                        all_exec_results.append(f'❌ 参数解析失败:{p}参数值为空，请检查格式是否正确（参数名必须顶格写，冒号使用英文/中文冒号均可）{_tip}')
                        parse_success = False
                        break
                # 兼容delete操作无需content字段，自动补全避免模板生成失败
                if tool_name == "edit_file" and params.get("operation") == "delete":
                    params["content"] = params.get("content", "")
                # is_dir参数已在create_file专用通道和通用类型转换逻辑中完成处理，无需重复处理
                if parse_success:
                    # 【2026-12-09】基础工具直达:不走模板生成/回显链路，避免被判"块不完整"
                    _BASE_NAMES = ("verify_edit", "run_tests", "repo_probe", "grep_callers",
                                   "run_checks", "mainline_edit", "digest_append",
                                   "doc_commit", "doc_batch", "task_archive",
                                   "backup_list", "backup_restore",
                                   "log_tail", "task_state_list", "task_state_get",
                                   "scheduler_status", "system_health")
                    if tool_name in _BASE_NAMES:
                        try:
                            import base_tools as _bt_direct
                            _direct_out = _bt_direct.dispatch(tool_name, params)
                            all_exec_results.append(_direct_out if _direct_out is not None
                                                    else f"❌ 工具 {tool_name} 未实现")
                            add_operation_log("工具执行", f"✅ 基础工具 {tool_name} 已执行")
                        except Exception as _de:
                            all_exec_results.append(f"❌ 工具 {tool_name} 执行异常: {_de}")
                        continue
                    # 调用模板管理器生成合法指令
                    legal_json = tool_template_manager.generate_command(tool_name, params)
                    # 校验生成的指令是否有效
                    if legal_json:
                        # 仅将自定义标记生成的合法指令加入待执行列表
                        json_blocks.append(legal_json)
                    else:
                        # 生成失败直接加入错误结果，不产生无效JSON块
                        all_exec_results.append(f'❌ 工具指令生成失败：工具名称{tool_name}或参数不合法')
                        add_operation_log("工具执行", f'❌ 工具指令生成失败：工具名称{tool_name}或参数不合法')
            
            response += current_response + "\n" # 换行分隔指令:同步保留本轮AI原文（含工具调用原文）
            _round_texts.append(str(current_response or ""))
            # 追加当前轮AI输出到结构化记忆
            structured_content += f"【第{current_round}轮交互】\nAI输出:{current_response}\n"
            current_round += 1
            
            # 循环执行每一个工具调用
            for json_str in json_blocks:
                try:
                    # 所有指令均由ToolTemplateManager生成，100%合法无需额外修复
                    func_call_raw = json.loads(json_str)
                    # 兼容批量指令数组格式 + 单指令对象格式
                    func_call_list = func_call_raw if isinstance(func_call_raw, list) else [func_call_raw]                    
                    # 循环处理每一条指令
                    for func_call in func_call_list:
                        # 新增：仅允许模板生成的带合法标识的指令执行，非法指令直接拦截
                        valid_check = tool_template_manager.validate_command(json.dumps(func_call))
                        if not valid_check:
                            exec_result = "❌ 非法指令，仅允许模板生成的合规指令执行"
                            all_exec_results.append(exec_result)
                            add_operation_log("工具执行", exec_result, "error")
                            # 实时推送错误到前端日志面板
                            push_sse_message(req.session_id, {
                                "type": "operation_log",
                                "oper_type": "工具执行",
                                "content": exec_result,
                                "status": "error",
                                "timestamp": time.time()
                            })
                            continue

                        # 把当前指令返回给前端展示，新增edit_file内容可视化还原（和文件格式100%对齐）
                        if func_call.get("name") == "edit_file":
                            params = func_call["parameters"]
                            content = params.get("gzt_newtext") or params.get("content", "")
                            file_name = params.get("file_name", "")
                            operation = params.get("operation", "")
                            if content:
                                # 转义字符无损还原，保留原始缩进、换行、空格
                                formatted_content = content.replace("\\n", "\n").replace("\\t", "    ").replace('\\"', '"')
                                # 自动识别代码语言，高亮显示
                                ext = os.path.splitext(file_name)[1].lower()
                                lang = {
                                    ".py": "python",
                                    ".html": "html",
                                    ".js": "javascript",
                                    ".css": "css",
                                    ".vue": "vue",
                                    ".ts": "typescript",
                                    ".md": "markdown",
                                    ".json": "json"
                                }.get(ext, "")
                                # 【2026-12-09】不再把编辑内容回显进 response:
                                #   回显会写进对话历史，模型会模仿它，导致工具块结构被污染（"块不完整"）。
                                #   编辑内容已在工具调用块与执行结果中可见。

                        # 【2026-12-09】不再把生成的指令 JSON 拼进 response:
                        #   这是"回显污染历史 → 模型模仿 → 块不完整"的根因；指令本身已执行并回灌结果。
                        
                        # 统一处理工具调用逻辑
                        exec_result = ""
                        # 重复调用检测，仅修改类工具做拦截，防止死循环
                        MODIFY_TOOLS = {"edit_file", "create_file", "delete_file", "rename_file", "write_file"}                         
                        current_tool_name = func_call.get("name", "")
                        current_call_signature = json.dumps(func_call, sort_keys=True)
                        
                        # 保留最近3次调用记录
                        last_tool_calls.append(current_call_signature)
                        if len(last_tool_calls) > 3:
                            last_tool_calls.pop(0)

                        # 仅修改类工具、连续3次完全相同调用才判定为死循环
                        if current_tool_name in MODIFY_TOOLS and len(last_tool_calls) >=50 and last_tool_calls[0] == last_tool_calls[1] == last_tool_calls[2]:
                            intercept_data = {
                                "is_intercepted": True,
                                "intercept_reason": "连续50次相同修改类指令触发防死循环拦截",
                                "suggestion": "如需执行请修改指令参数后重试"
                            }
                            stop_msg = json.dumps(intercept_data, ensure_ascii=False)
                            # 写入全局操作日志，web_log.html历史日志可查询
                            add_operation_log("工具执行", intercept_data["intercept_reason"], "warning")
                            exec_result = stop_msg
                            all_exec_results.append(exec_result)
                            consecutive_errors = 50 # 标记为错误上限直接停止
                            # 实时推送警告通知到前端日志面板
                            push_sse_message(req.session_id, {
                                "type": "operation_log",
                                "oper_type": "工具执行",
                                "content": intercept_data["intercept_reason"],
                                "status": "warning",
                                "timestamp": time.time()
                            })
                            break

                        # 【2026-12-08】基础工具优先分发（verify_edit/run_tests/repo_probe/grep_callers/run_checks/mainline_edit/digest_append）
                        _base_tool_out = None
                        try:
                            import base_tools as _bt_mod
                            _base_tool_out = _bt_mod.dispatch(
                                str(func_call.get("name") or ""),
                                func_call.get("parameters") or {})
                        except Exception as _bte:
                            print(f"⚠️ 基础工具分发异常（回退原链路）: {_bte}")
                        if _base_tool_out is not None:
                            exec_result = _base_tool_out
                        elif func_call.get("name") == "get_project_tree":
                            # 优先取当前选中项目，没选中则取仓库根目录
                            if CURRENT_PROJECT["project_root"]:
                                root_path = CURRENT_PROJECT["project_root"]
                                root_name = CURRENT_PROJECT["project_name"]
                                root_tag = "current_project"
                            else:
                                root_path = REPOSITORY_PATH
                                root_name = "仓库根目录"
                                root_tag = "repo_root"
                            # 生成树形结构+全量路径映射表
                            tree_children, path_map = build_simple_tree(root_path, tag=root_tag)
                            # 补充根目录信息到路径映射
                            root_abs_path = os.path.normpath(root_path).replace("\\", "/")
                            path_map[""] = {
                                "abs_path": root_abs_path,
                                "tag": root_tag,
                                "is_dir": True
                            }
                            # 完全保留原有树形结构，零破坏性兼容
                            tree_data = {root_name: tree_children}
                            # 构造返回结果，新增路径映射表，AI可直接使用abs_path调用工具，无需自行拼接路径
                            return_data = {
                                "tree": tree_data,
                                "path_map": path_map,
                                "tip": "💡 所有文件/文件夹的绝对路径已在path_map中给出，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径，路径已统一标准化为/分隔符"
                            }
                            exec_result = f"✅ 文件列表读取成功:{json.dumps(return_data, ensure_ascii=False, indent=2)}"
                            add_operation_log("文件操作", f"✅ 文件列表读取成功，共返回{len(path_map)}个路径条目")
                            # P0-1: 进messages前统一截断+完整结果落盘（大仓库目录树兜底）
                            all_exec_results.append(truncate_tool_output("get_project_tree", len(all_exec_results) + 1, exec_result))
                            continue

                        elif func_call.get("name") == "edit_file":
                            params = func_call["parameters"]
                            file_name = params.get("file_name", "").strip()
                            operation = params.get("operation", "").strip()
                            target_block = params.get("gzt_anchor") or params.get("target_block", "")
                            content = params.get("gzt_newtext") or params.get("content", "")
                            
                            # 安全转义还原：自动区分传输层转义和代码内部转义，完全避免正则/字符串转义被误替换
                            formatted_target_block = safe_escape_restore(target_block)
                            formatted_content = safe_escape_restore(content)
                            
                            # 必填参数校验
                            if not file_name or not operation:
                                exec_result = "⚠️ 参数错误：file_name和operation为必填参数"
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 操作类型校验
                            allowed_operations = ["delete", "insert_before", "insert_after", "replace", "insert_start", "insert_end"]
                            if operation not in allowed_operations:
                                exec_result = f"⚠️ 不支持的操作类型：{operation}，可选值：{','.join(allowed_operations)}"
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 锚点校验：非首尾插入/替换/删除需要target_block
                            if operation not in ["insert_start", "insert_end"] and not target_block:
                                exec_result = "⚠️ 参数错误：delete/insert_before/insert_after/replace操作必须传入gzt_anchor参数"  
                                all_exec_results.append(exec_result)
                                continue
                            
                            # 路径处理:自动识别绝对路径/相对路径，支持任意非禁止目录操作
                            op_path = get_real_physical_path(file_name)
                            # 校验是否为禁止操作路径（全目录生效，不管是项目内还是项目外）
                            forbidden, reason = is_path_forbidden(op_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止操作，请向用户说明"
                                all_exec_results.append(exec_result)
                                add_file_operation_log(operation, file_name, "fail", reason)
                                continue
                            # 如果路径在当前项目目录下，自动更新项目清单
                            if CURRENT_PROJECT["project_root"] and op_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                rel_file_name = os.path.relpath(op_path, CURRENT_PROJECT["project_root"]).replace("\\", "/")
                                if rel_file_name not in CURRENT_PROJECT["file_list"] and os.path.exists(op_path):
                                    CURRENT_PROJECT["file_list"].append(rel_file_name)
                                    update_current_project_file_list()

                            # 调用智能编辑引擎【FRONTEND-PERF-003 阶段一】备份+读写全同步磁盘IO（copy2/读全文），投递线程池避免阻塞事件循环
                            try:
                                success, msg = await asyncio.to_thread(
                                    intelligent_file_editor.edit_file,
                                    file_path=op_path,
                                    operation=operation,
                                    target_block=formatted_target_block,
                                    content=formatted_content
                                )
                                if success:
                                    # 自动补全标准化绝对路径
                                    op_abs_path = get_real_physical_path(file_name) if os.path.isabs(file_name) else get_real_physical_path(os.path.relpath(op_path, CURRENT_PROJECT["project_root"] if CURRENT_PROJECT["project_root"] else REPOSITORY_PATH))
                                    exec_result = f"✅ {operation}操作成功:{file_name}\n{msg}\n📂 文件绝对路径:{op_abs_path}"
                                    _df = _edit_diff_summary(op_abs_path)
                                    if _df:
                                        exec_result += "\n" + _df
                                    else:
                                        exec_result += "\n确认改动:可调 verify_edit 对比（只回变更块），或按需回读。"
                                    add_operation_log("文件操作", f"✅ {operation}操作成功:{file_name}，绝对路径:{op_abs_path}")
                                    # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                    _rag_queue.enqueue(op_path)
                                    # 自动更新当前项目文件清单缓存
                                    update_current_project_file_list()
                                    # 触发文件变动广播
                                    broadcast_file_change()
                                else:
                                    add_operation_log("文件操作", f"❌ {operation}操作失败：{file_name}，错误：{msg}", "error")          
                                    exec_result = f"❌ {operation}操作失败：{file_name}\n{msg}\n⚠️ 分析工具调用失败原因：\n1.指令执行错误（锚点错误，：符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性，锚点内容必须整行），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"                                               
                            except Exception as e:
                                exec_result = f"❌ 编辑文件异常：{str(e)}\n⚠️ 分析工具调用失败原因：\n1. 指令执行错误（锚点错误，：符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性锚点内容必须整行），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                add_operation_log("文件操作", f"❌ 编辑文件异常：{file_name}，错误：{str(e)}", "error")
                            
                            all_exec_results.append(exec_result)
                            continue
                        # ==================== 定时任务工具 ====================
                        _sch_name = str(func_call.get("name") or "")
                        if _sch_name in ("schedule_task_create", "schedule_task_list", "schedule_task_cancel", "schedule_task_delete"):
                            try:
                                import schedule_tools as _st
                                _sch_res = await asyncio.to_thread(_st.dispatch, _sch_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 定时任务结果（{_sch_name}）：\n{_sch_res}")
                            except Exception as _ste:
                                all_exec_results.append(f"❌ 定时任务工具失败: {_ste}")
                            continue

                        # ==================== 桌面工具 ====================
                        _desk_name = str(func_call.get("name") or "")
                        if _desk_name in ("screenshot_full", "screenshot_window", "list_windows", "focus_window",
                                          "mouse_click", "key_type", "hotkey", "clipboard_write", "clipboard_read", "ui_tree",
                                          "clipboard_write_image", "clipboard_read_image", "uia_tree", "uia_action",
                                          "screen_info", "wechat_search_contact"):
                            try:
                                import desktop_tools as _dt
                                _desk_res = await asyncio.to_thread(_dt.dispatch, _desk_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 桌面结果（{_desk_name}）：\n{_desk_res}")
                            except Exception as _dte:
                                all_exec_results.append(f"❌ 桌面工具失败: {_dte}")
                            continue

                        # ==================== 网络工具 ====================
                        _web_name = str(func_call.get("name") or "")
                        if _web_name in ("web_fetch", "web_search"):
                            try:
                                import web_tools as _wt
                                _web_res = await asyncio.to_thread(_wt.dispatch, _web_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 网络结果（{_web_name}）:\n{_web_res}")
                            except Exception as _wte:
                                all_exec_results.append(f"❌ 网络工具失败: {_wte}")
                            continue

                        # ==================== 配方 / 配方管理 ====================
                        _rec_name = str(func_call.get("name") or "")
                        if _rec_name in ("tool_recipe_create", "tool_recipe_list", "tool_recipe_test",
                                         "tool_recipe_enable", "tool_recipe_get") or _rec_name.startswith("recipe__"):
                            try:
                                import tool_recipes as _trc2
                                if _rec_name.startswith("recipe__"):
                                    _rec_res = await asyncio.to_thread(
                                        _trc2.execute, _rec_name[len("recipe__"):],
                                        func_call.get("parameters") or {}, req.session_id)
                                else:
                                    _rec_res = await asyncio.to_thread(
                                        _trc2.dispatch_admin, _rec_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 配方结果（{_rec_name}）:\n{_rec_res}")
                            except Exception as _rce:
                                all_exec_results.append(f"❌ 配方执行失败: {_rce}")
                            continue

                        # ==================== 插件能力发现 / 安装 / 启用 ====================
                        _plug_name = str(func_call.get("name") or "")
                        if _plug_name in ("plugin_search", "plugin_install", "plugin_install_git", "plugin_set_enabled", "plugin_inspect", "plugin_audit"):
                            try:
                                import plugin_tools as _pt
                                _plug_res = await asyncio.to_thread(
                                    _pt.dispatch, _plug_name, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 插件能力结果（{_plug_name}）：\n{_plug_res}")
                            except Exception as _pte:
                                all_exec_results.append(f"❌ 插件工具失败: {_pte}")
                            continue

                        # ==================== MCP 管理工具 ====================
                        _mcp_admin = str(func_call.get("name") or "")
                        if _mcp_admin in ("mcp_runtime_check", "mcp_install_preset", "mcp_test_server",
                                          "mcp_enable", "mcp_config_get", "mcp_config_save",
                                          "mcp_add_server", "mcp_remove_server"):
                            try:
                                import mcp_tools as _mt
                                _mcp_admin_res = await asyncio.to_thread(_mt.dispatch, _mcp_admin, func_call.get("parameters") or {})
                                all_exec_results.append(f"🔧 MCP 管理结果（{_mcp_admin}）:\n{_mcp_admin_res}")
                            except Exception as _mte:
                                all_exec_results.append(f"❌ MCP 管理工具失败: {_mte}")
                            continue

                        # ==================== MCP 工具 ====================
                        _mcp_name = str(func_call.get("name") or "")
                        if _mcp_name.startswith("mcp__"):
                            try:
                                import mcp_client as _mc2
                                _mcp_args = func_call.get("parameters") or {}
                                _low = _mcp_name.lower()
                                _need_cp = any(k in _low for k in (
                                    "write", "edit", "delete", "move", "copy", "upload",
                                    "download", "save", "create", "remove", "rename",
                                    "run_code", "evaluate", "install", "execute", "shell"))
                                if _need_cp:
                                    await asyncio.to_thread(_external_checkpoint, f"before {_mcp_name}")
                                _mcp_res = await asyncio.to_thread(_mc2.call_tool, _mcp_name, _mcp_args)
                                if _need_cp:
                                    await asyncio.to_thread(_external_checkpoint, f"after {_mcp_name}")
                                all_exec_results.append(f"🔧 MCP 结果（{_mcp_name}）:\n{_mcp_res}")
                            except Exception as _mcp_err:
                                all_exec_results.append(f"❌ MCP 调用失败: {_mcp_err}")
                            continue

                        # ==================== 媒体读取（read_media）:图片直通 / 视频抽帧 ====================
                        # 设计要点:工具层只做「转码 + 登记像素 + 返回文字」，像素由消息构造层补插一条 user 多模态消息送达模型
                        if func_call.get("name") == "read_media":
                            media_params = func_call.get("parameters") or {}
                            media_path = (media_params.get("path") or "").strip()
                            media_start = media_params.get("start") or ""
                            media_duration = media_params.get("duration") or ""
                            # 宿主层可能为未传的可选参数注入空串，统一转字符串再 strip，避免被误判为"已传参"
                            media_start = (media_start if isinstance(media_start, str) else str(media_start)).strip()
                            media_duration = (media_duration if isinstance(media_duration, str) else str(media_duration)).strip()
                            if not media_path:
                                all_exec_results.append("❌ 参数错误:read_media 缺少必填参数 path（媒体文件路径，如 D:/xxx/a.png 或 D:/xxx/a.mp4）")
                                continue
                            # 路径标准化（与 read_file 同源入口，自动处理绝对/相对路径与斜杠格式）
                            media_abs_path = get_real_physical_path(media_path)
                            if not media_abs_path:
                                all_exec_results.append(f"❌ 路径为空:{media_path}")
                                continue
                            # 复用统一禁止路径校验:读取类操作，仅拦截保护目录下的高危可执行文件
                            media_forbidden, media_reason = is_path_forbidden(media_abs_path, operation_type="read")
                            if media_forbidden:
                                add_file_operation_log("read", media_path, "fail", media_reason)
                                all_exec_results.append(f"⚠️ {media_reason}，禁止读取")
                                continue
                            if not os.path.exists(media_abs_path):
                                all_exec_results.append(f"❌ 媒体文件不存在:{media_path}（标准化后路径:{media_abs_path}）\n⚠️ 请检查路径拼写是否正确，或文件是否已被移动，确认后重新调用。")
                                continue
                            if not os.path.isfile(media_abs_path):
                                all_exec_results.append(f"❌ 路径是文件夹不是文件:{media_path}（标准化后路径:{media_abs_path}）")
                                continue
                            # 扩展名一级粗分流:图片 / 视频 / 其他（真实类型以转码或探测结果为准）
                            media_ext = os.path.splitext(media_abs_path)[1].lower()
                            # 图片与视频扩展名集合（视频集合统一取 media_reader 内定义，避免重复维护）
                            import media_reader as _mr
                            _IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".ico", ".psd", ".tga", ".pcx", ".dds", ".qoi", ".icns"}
                            if media_ext in _IMG_EXTS:
                                # 图片分支:三级降级转码（像素级 → 质量级 → 兜底只返元信息）
                                try:
                                    media_b64, media_meta = _mr.media_image_to_base64(media_abs_path)
                                except Exception as e:
                                    all_exec_results.append(f"❌ 图片读取失败:{media_path}（绝对路径:{media_abs_path}）\n原因:{e}\n💡 heic/avif/svg/相机RAW 等格式 PIL 无法解码，请先转换为 PNG/JPG 后再读取。")
                                    continue
                                _mtip = f"尺寸 {media_meta.get('width')}x{media_meta.get('height')}｜格式 {media_meta.get('format')}｜原始 {media_meta.get('original_size_mb')}MB｜输出 {media_meta.get('final_size_mb')}MB"
                                if not media_b64:
                                    # 第三级兜底:仅返回元信息文字，不登记像素（永不 OOM、永不爆 token）
                                    media_log_msg = f"✅ 读取图片成功（已降级为元信息）:{media_path}\n📸 {_mtip}\n⚠️ {media_meta.get('degrade_reason')}"
                                else:
                                    # 登记像素，由消息构造层补插一条 user 多模态消息送达模型
                                    _mr.register_media("image", media_abs_path, media_b64, media_meta)
                                    media_log_msg = f"✅ 读取图片文件成功:{media_path}（绝对路径:{media_abs_path}）\n📸 {_mtip}\n💡 图片像素已随本消息传入，可直接识别其中的文字、场景、物体与图表，无需再次读取。"
                                add_operation_log("文件操作", media_log_msg)
                                all_exec_results.append(media_log_msg)
                                continue
                            elif media_ext in _mr.VIDEO_EXTENSIONS:
                                # 视频分支（阶段B）:ffprobe 探测 → 停滞段扫描 → 五道闸门智能抽帧 → 逐帧三级降级 → 登记像素
                                # 起止时间支持纯秒数 / 分:秒 / 时:分:秒 三种写法，非法写法由 media_reader 返回明确纠正
                                _vres = _mr.extract_video_frames(media_abs_path, media_start or None, media_duration or None)
                                if _vres.get("ok"):
                                    _vframes = _vres.get("frames") or []
                                    _vstamps = [f.get("timestamp") for f in _vframes if isinstance(f, dict)]
                                    # 阶段 2E:语音转写透出兜底
                                    # report 已内嵌转写文字时 render_asr_block 返回空串 → 绝不重复拼接；
                                    # 仅在 report 缺失转写时按同一格式补齐，保证「转写了模型一定读得到」。
                                    _asr_extra = _mr.render_asr_block(_vres)
                                    _asr_line = (_asr_extra + "\n") if _asr_extra else ""
                                    media_log_msg = (
                                        f"✅ 读取视频文件成功:{media_path}（绝对路径:{media_abs_path}）\n"
                                        f"{_vres.get('report') or _vres.get('message')}\n"
                                        f"{_asr_line}"
                                        f"💡 已抽取 {len(_vframes)} 帧（时间戳(s): {_vstamps}），帧像素已随本消息传入，可直接识别画面内容，无需再次读取。"
                                    )
                                else:
                                    # 阶段 2E:失败分支同样透出转写状态，禁止静默
                                    _asr_extra = _mr.render_asr_block(_vres)
                                    media_log_msg = f"⚠️ 视频读取暂不可用:{media_path}\n{_vres.get('message')}" + (f"\n{_asr_extra}" if _asr_extra else "")
                                add_operation_log("文件操作", media_log_msg)
                                all_exec_results.append(media_log_msg)
                                continue
                            else:
                                all_exec_results.append(f"⚠️ read_media 不支持该类型:{media_ext or '无扩展名'}（{media_path}）\n💡 支持图片（jpg/png/webp/gif/bmp 等）与视频（mp4/mov/mkv 等）；其他文件请改用 read_file 按文本读取。")
                                continue
                        if func_call.get("name") == "read_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            # P0-2: 可选按行翻页参数（大文件分段读取，避免全量内容撑爆上下文）
                            raw_start_line = func_call["parameters"].get("start_line")
                            raw_end_line = func_call["parameters"].get("end_line")
                            # 宿主层可能为未传的可选翻页参数注入空串，统一归一化为None，避免被误判为"已传参"
                            if isinstance(raw_start_line, str) and not raw_start_line.strip():
                                raw_start_line = None
                            if isinstance(raw_end_line, str) and not raw_end_line.strip():
                                raw_end_line = None
                            page_start, page_end = None, None
                            if raw_start_line is not None or raw_end_line is not None:
                                try:
                                    # 通配符*支持:双*=强制完整读取（显式传值可对抗宿主层对缺省参数自动注入历史行号）；
                                    # start数字+end*=从指定行读到文件末尾（由后续min(page_end,total_lines)钳制）；start*+end数字=1到N
                                    is_start_wild = isinstance(raw_start_line, str) and raw_start_line.strip() == "*"
                                    is_end_wild = isinstance(raw_end_line, str) and raw_end_line.strip() == "*"
                                    if is_start_wild and is_end_wild:
                                        # 双通配:保持None，走无分页完整读取分支
                                        page_start, page_end = None, None
                                    else:
                                        if raw_start_line is None or raw_end_line is None:
                                            raise ValueError("必须同时提供start_line和end_line")
                                        page_start = 1 if is_start_wild else int(raw_start_line)
                                        # 末尾通配给足够大的行号，由min(page_end, total_lines)钳制到真实末尾，翻页提示天然正常
                                        page_end = 10 ** 12 if is_end_wild else int(raw_end_line)
                                        if page_start < 1 or page_end < page_start:
                                            raise ValueError("行号范围非法")
                                except (TypeError, ValueError):
                                    all_exec_results.append("❌ 参数错误:read_file翻页参数非法，start_line/end_line必须同时为正整数且end_line≥start_line（行号从1开始）；需要完整读取文件时显式传start_line=*和end_line=*（可规避翻页参数被自动补全导致的超界错误），请修正参数后重试")
                                    continue
                            # 新增:记录AI读取文件日志
                            # 安全读取文件（优先读取当前选中项目下的文件，符合项目隔离要求）
                            def read_file_safe(fname, page_start=None, page_end=None):
                                # 标准化路径，自动处理绝对/相对路径、斜杠格式、相对符号
                                target_file_path = get_real_physical_path(fname)
                                if not target_file_path:
                                    return f"❌ 路径为空:{fname}"
                                # 校验是否为禁止操作路径
                                forbidden, reason = is_path_forbidden(target_file_path)
                                if forbidden:
                                    add_file_operation_log("read", fname, "fail", reason)
                                    return f"⚠️ {reason}，禁止读取"
                                # 校验文件是否存在且是文件
                                if not os.path.exists(target_file_path):
                                    err_msg = f"❌ 文件不存在:{fname}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径拼写错误/文件不存在），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，文件不存在")
                                    return err_msg
                                if not os.path.isfile(target_file_path):
                                    err_msg = f"❌ 路径是文件夹不是文件:{fname}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径指向文件夹而非文件），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，路径是文件夹")
                                    return err_msg
                                # 读取文件内容
                                try:
                                    # 自动识别图片文件，转多模态格式，避免按文本读取返回乱码
                                    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
                                    file_ext = os.path.splitext(target_file_path)[1].lower()
                                    if file_ext in IMAGE_EXTENSIONS:
                                        from llm_client import image_to_base64
                                        b64_str, img_meta = image_to_base64(target_file_path)
                                        # 构造图片识别提示
                                        if CURRENT_PROJECT["project_root"] and target_file_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                            log_msg = f"✅ 读取当前项目图片文件成功:{fname}（绝对路径:{target_file_path}）"
                                        else:
                                            log_msg = f"✅ 读取图片文件成功:{fname}（绝对路径:{target_file_path}）"
                                        img_tip = f"{log_msg}\n"
                                        img_tip += f"📸 图片元信息:\n"
                                        img_tip += f"- 尺寸: {img_meta['width']}x{img_meta['height']}\n"
                                        img_tip += f"- 格式: {img_meta['format']}\n"
                                        img_tip += f"- 原始大小: {img_meta['original_size_mb']}MB\n"
                                        if img_meta['compressed']:
                                            img_tip += f"- 已自动压缩到: {img_meta['final_size_mb']}MB（避免超出模型上下文限制）\n"
                                        img_tip += "\n💡 图片已自动转换为OpenAI标准多模态格式传入上下文，你可以直接识别图片中的所有内容（文字、场景、物体、图表等），无需额外处理。\n📢 这是图片文件，直接根据图片内容回答用户问题即可，无需执行其他读取操作。"
                                        add_operation_log("文件操作", log_msg)
                                        return img_tip
                                    # 非图片文件按原有文本逻辑读取
                                    with open(target_file_path, "r", encoding="utf-8", errors="ignore") as f:
                                        content = f.read()
                                    # P0-2: 按行翻页（严格行边界切片，保证edit_file整行锚点不被截断）
                                    if page_start is not None:
                                        all_lines = content.split("\n")
                                        total_lines = len(all_lines)
                                        if page_start > total_lines:
                                            add_operation_log("文件操作", f"⚠️ 翻页超出文件末尾:{fname}，共{total_lines}行")
                                            return f"❌ 参数错误:start_line={page_start}超出文件总行数{total_lines}，请用1-{total_lines}范围内的行号重新读取"
                                        seg_start = max(1, page_start)
                                        seg_end = min(page_end, total_lines)
                                        sliced = "\n".join(all_lines[seg_start - 1:seg_end])
                                        if CURRENT_PROJECT["project_root"] and target_file_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                            page_log_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）"
                                        else:
                                            page_log_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）"
                                        step = seg_end - seg_start + 1
                                        prev_tip = f"上一段start_line={max(1, seg_start - step)}&end_line={seg_start - 1}" if seg_start > 1 else "已是文件开头"
                                        next_tip = f"下一段start_line={seg_end + 1}&end_line={min(total_lines, seg_end + step)}" if seg_end < total_lines else "已是文件末尾"
                                        add_operation_log("文件操作", page_log_msg + f"，翻页第{seg_start}-{seg_end}行/共{total_lines}行")
                                        return (f"{page_log_msg}\n📄 文件共{total_lines}行，当前显示第{seg_start}-{seg_end}行\n"
                                                f"📍 翻页提示:{prev_tip}；{next_tip}\n内容:\n{sliced}\n"
                                                f"📢 以上为文件第{seg_start}-{seg_end}行片段，需要其他段落用start_line/end_line继续翻页；根据读取信息执行下一步指令（注意:修改指令代码缩进要和原文匹配）。")
                                    _total_lines = content.count("\n") + 1
                                    _len_hint = ("（内容较长，可用 start_line/end_line 分段读取，也可整读）"
                                                 if _total_lines > 300 else "")
                                    # 判断文件所属位置，返回对应提示
                                    if CURRENT_PROJECT["project_root"] and target_file_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                        log_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）"
                                        return_msg = f"✅ 读取当前项目文件成功:{fname}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配） 。"
                                    else:
                                        log_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）"
                                        return_msg = f"✅ 读取文件成功:{fname}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配）。"
                                    add_operation_log("文件操作", log_msg)
                                    return return_msg
                                except Exception as e:
                                    err_msg = f"❌ 读取文件失败:{fname}（绝对路径:{target_file_path}），错误:{str(e)}\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（文件权限不足/文件被占用），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                                    add_operation_log("文件操作", f"❌ 读取文件失败:{fname}，错误:{str(e)}", "error")
                                    return err_msg
                            file_content = read_file_safe(file_name, page_start, page_end)
                            # P0-1: 进messages前统一截断+完整结果落盘（翻页片段通常不超长，截断为兜底）
                            all_exec_results.append(truncate_tool_output("read_file", len(all_exec_results) + 1, file_content))
                            continue                

                        elif func_call.get("name") == "rag_search":
                            query = func_call["parameters"]["query"].strip()
                            # 新增:仅返回当前选中项目的检索结果，避免跨项目数据混杂
                            current_project = CURRENT_PROJECT["project_name"] if CURRENT_PROJECT["project_name"] else None
                            results = rag_manager.search(query, project_name=current_project)
                            exec_result = f"✅ 代码检索结果:\n"
                            add_operation_log("文件操作",f"✅ 代码检索结果:\n")
                            for res in results:
                                # 自动补全标准化绝对路径，AI可直接使用无需拼接
                                file_abs_path = get_real_physical_path(res['file_name'])
                                res['abs_path'] = file_abs_path
                                exec_result += f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n"
                                add_operation_log("文件操作",f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n")
                            exec_result += "\n💡 检索结果已自动补全文件绝对路径，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径"
                            # P0-1: 进messages前统一截断+完整结果落盘（RAG命中大文件片段时兜底）
                            all_exec_results.append(truncate_tool_output("rag_search", len(all_exec_results) + 1, exec_result))
                            continue
                        elif func_call.get("name") == "locate_symbol":
                            symbol = func_call["parameters"]["symbol"].strip()
                            file_arg = str(func_call["parameters"].get("file", "") or "").strip()
                            with_content = func_call["parameters"].get("with_content", True)
                            # 参数类型兜底:文本协议下布尔值可能以字符串传入
                            if isinstance(with_content, str):
                                with_content = with_content.strip().lower() not in ("false", "0", "no", "")
                            locate_result = ast_symbol_index.locate_symbol(symbol, file=file_arg or None, with_content=bool(with_content))
                            if not locate_result.get("found"):
                                exec_result = f"❌ 未定位到符号「{symbol}」:{locate_result.get('message', '')}"
                                # 【FIX-LOG-GROUP-001】按工具组落表，不再写死「文件操作」（M-5）
                                add_operation_log(_log_group_for_tool("locate_symbol"), exec_result, "error")
                                all_exec_results.append(exec_result)
                                continue
                            exec_result = f"✅ 符号定位结果（共 {locate_result['match_count']} 处，匹配方式:{locate_result.get('match_type')}）:\n"
                            # 【FIX-LOG-GROUP-001】同上：成功分支也按组落表（M-5）
                            add_operation_log(_log_group_for_tool("locate_symbol"), f"✅ 符号定位结果:{symbol}\n")
                            for m in locate_result["matches"]:
                                header = (f"📄 符号:{m['qualified_name']}（类型:{m['type']}）\n"
                                          f"   文件:{m['file']}（绝对路径:{m['abs_path']}）\n"
                                          f"   行号:{m['start_line']}-{m['end_line']}\n"
                                          f"   签名:{m['signature']}\n")
                                exec_result += header
                                add_operation_log("文件操作", header)
                                if m.get("content"):
                                    exec_result += f"```\n{m['content']}\n```\n"
                            exec_result += "\n💡 已补齐文件绝对路径与精确行号:可直接用 read_file（start_line/end_line）读取，或用 edit_file（signature 整行作锚点）精确修改"
                            all_exec_results.append(truncate_tool_output("locate_symbol", len(all_exec_results) + 1, exec_result))
                            continue
                        elif func_call.get("name") == "exec_cmd":
                            cmd = func_call["parameters"]["cmd"].strip()
                            exec_result = ""
                            # P0-3: 危险命令判定改用段首程序名匹配，避免\bformat\b误杀Format-Table等PowerShell cmdlet
                            lower_cmd = cmd.lower()
                            is_dangerous = _contains_dangerous_command(cmd)
                            # 【2026-10-12 调整】按用户要求取消 & 命令拼接拦截（原「仅允许执行单条查询类命令」过严），
                            #   危险程序（rm/del/format/mkfs/dd 等）保护仍由 _contains_dangerous_command 段首匹配生效。
                            if is_dangerous:
                                exec_result = "❌ 禁止执行危险命令，仅允许执行查询类命令"
                                add_operation_log("AI执行命令", exec_result, "error")
                                all_exec_results.append(exec_result)
                                continue

                            # 域名白名单已于2026-09-15按用户要求取消:curl/wget允许访问任意网站
                            # P0-3: 超时时间从配置读取（默认60秒，前端配置中心可调）
                            try:
                                _exec_timeout = int(_get_tool_output_config().get("exec_cmd_timeout", 60))
                            except Exception:
                                _exec_timeout = 60
                            try:
                                # P0阶段:改用进程树执行器（Popen独立进程组+stdin=DEVNULL+stdout/stderr合并落盘），
                                # 超时后taskkill /F /T递归终止整棵进程树，杜绝孙进程持管道导致的永久阻塞
                                _tmp_task_id = "tmp_%s_%06d" % (time.strftime("%Y%m%d%H%M%S"),
                                                                 int.from_bytes(os.urandom(3), "big") % 1000000)
                                _run_cmd = cmd
                                if str(cmd).lower().startswith("ps:"):
                                    # ps: 走 PowerShell，但危险命令检查同样作用于去掉前缀后的正文
                                    if _contains_dangerous_command(str(cmd)[3:]):
                                        all_exec_results.append("❌ 禁止执行危险命令（ps: 通道）")
                                        continue
                                    _run_cmd = _to_ps_command(cmd)
                                _exec_cwd = (CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH)
                                _handle = command_runner.start_command(_run_cmd, cwd=_exec_cwd, task_id=_tmp_task_id)
                                # 【FRONTEND-PERF-001 阶段一-改动1】原同步死等会独占 uvicorn 唯一事件循环（最长 60 秒），
                                #   wait_or_promote 内部仅 proc.poll() 轮询 + 本地文件 IO，无跨线程独占资源，安全丢线程池执行。
                                _wait_r = await asyncio.to_thread(command_runner.wait_or_promote, _handle, _exec_timeout)
                                if _wait_r.get("finished"):
                                    # 窗口内结束:读完整日志（runner内部双解码），继续走下方truncate_tool_output统一截断+完整落盘
                                    _output = command_runner.read_tail(_handle, lines=100000)
                                    _rc = _wait_r.get("returncode")
                                    # P0-3: returncode≠0必须如实报❌失败（原逻辑无视返回码永远报成功，AI拿着假成功继续干活导致任务跑偏）
                                    if _rc == 0:
                                        exec_result = f"✅ 命令执行成功:命令:{cmd} 标准输出:{_output} "
                                        add_operation_log("AI执行命令", f"执行命令成功:{cmd}")
                                    else:
                                        exec_result = (f"❌ 命令执行失败:命令:{cmd}，返回码:{_rc}\n"
                                                      f"输出（标准输出与标准错误按控制台顺序合并）:{_output}\n"
                                                      f"⚠️ 请根据返回码和错误信息分析失败原因、修正命令后重试，不要重复执行完全相同的失败命令")
                                        add_operation_log("AI执行命令", f"❌ 命令执行失败:{cmd}，返回码:{_rc}，错误:{_output[:200]}", "error")
                                else:
                                    # P1:等待窗口内未结束——自动提升为后台任务（不杀进程），对话当轮立即释放、任务继续跑完
                                    # 开关默认开；P2再下沉config.json的bg_task节点+设置页，此处读取失败一律按"开启"处理
                                    _bg_enabled = True
                                    try:
                                        _bg_enabled = bool(load_config().get("bg_task", {}).get("enabled", True))
                                    except Exception:
                                        _bg_enabled = True
                                    _bg_tid = None
                                    if _bg_enabled:
                                        _bg_tid = background_task_manager.background_task_manager.register_and_promote(
                                            _handle, cmd, req.session_id)
                                    if _bg_tid:
                                        # 提升成功:进程存活，返回§6.5结构化文案（含任务ID与两个工具用法、行为约束①-⑤）
                                        exec_result = background_task_manager.background_task_manager.build_promote_text(
                                            _bg_tid, cmd, _exec_timeout)
                                        add_operation_log("AI执行命令", f"🟢 命令已提升后台运行[{_bg_tid}]:{cmd}", "warning")
                                    else:
                                        # 开关关闭或同会话并发超限:回退P0行为，递归杀树并如实告知
                                        command_runner.terminate_tree(_handle)
                                        exec_result = (f"⏱️ 命令执行超时（超过{_exec_timeout}秒未结束），系统已递归终止整棵进程树（taskkill /F /T，cmd及其子进程、孙进程一并结束）:{cmd}\n"
                                                      f"终止前输出（最后200行）:{_wait_r.get('tail', '')}\n"
                                                      f"建议:①缩小输出范围（加过滤条件/head/tail/Select-Object -First等）；"
                                                      f"②改用read_file的start_line/end_line分页读取文件；"
                                                      f"③确属长耗时命令，可在配置tool_output.exec_cmd_timeout调大超时秒数")
                                        add_operation_log("AI执行命令", f"⏱️ 命令执行超时（{_exec_timeout}秒）已递归终止进程树:{cmd}", "warning")
                            except Exception as e:
                                exec_result = f"❌ 命令执行失败:{str(e)}向用户说明执行指令后得到结构化信息"
                                add_operation_log("AI执行命令",f"❌ 命令执行失败:{str(e)}")
                            # P0-1: 进messages前统一截断+完整结果落盘（超长终端输出的核心兜底）
                            all_exec_results.append(truncate_tool_output("exec_cmd", len(all_exec_results) + 1, exec_result))
                            continue

                        elif func_call.get("name") == "query_background_task":
                            # P1:查询后台任务状态/真实退出码/日志尾部（会话隔离，只能查本会话任务）
                            _bg_tid = (func_call["parameters"].get("task_id") or "").strip()
                            _snap = background_task_manager.background_task_manager.query(_bg_tid, req.session_id)
                            if not _snap:
                                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}（请核对任务ID，或该任务已过保留期被清理）"
                            else:
                                _tail = background_task_manager.background_task_manager.read_logs(_bg_tid, req.session_id, 200)
                                exec_result = background_task_manager.background_task_manager.build_query_text(_snap, _tail)
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "cancel_background_task":
                            # P1:用户手动终止——递归结束整棵进程树，文案明确"用户手动终止"
                            _bg_tid = (func_call["parameters"].get("task_id") or "").strip()
                            _snap = background_task_manager.background_task_manager.cancel(_bg_tid, req.session_id)
                            if not _snap:
                                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}，无法取消（请核对任务ID）"
                            else:
                                _tail = background_task_manager.background_task_manager.read_logs(_bg_tid, req.session_id, 200)
                                exec_result = background_task_manager.background_task_manager.build_cancel_text(_snap, _tail)
                                add_operation_log("AI执行命令", f"🛑 用户手动终止后台任务[{_bg_tid}]")
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "write_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            content = func_call["parameters"]["content"]
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径写入
                            write_path = get_real_physical_path(file_name)
                            # 校验是否为禁止操作路径
                            forbidden, reason = is_path_forbidden(write_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止写入"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("write", file_name, "fail", reason)
                                continue
                            try:
                                import base_tools as _bt_wf
                                _bt_wf.write_text_file(write_path, content,
                                                       func_call.get("parameters", {}).get("append", False))
                                # 自动补全绝对路径返回
                                write_abs_path = get_real_physical_path(write_path)
                                exec_result = f"✅ 写入文件成功:{file_name}（绝对路径:{write_abs_path}）"
                                try:
                                    import backup_service as _bs_w
                                    _bid = _bs_w.latest_id(write_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 修改前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _exc_trace("opt_import", _e)
                                add_operation_log("文件操作", f"✅ 写入文件成功:{file_name}，绝对路径:{write_abs_path}")
                                # 异步更新RAG（局部 import asyncio 已删，改用全局 L15）
                                _rag_queue.enqueue(write_path)
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if CURRENT_PROJECT["project_root"] and write_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    #  · 直接同步调用改统一入口 → 与 watchdog 走同一串行调度器（双跑消除）
                                    #  · 调度器在独立工作线程执行 → 不再阻塞事件循环
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(CURRENT_PROJECT["manual_path"])
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _exc_trace("opt_import", _e)
                                    # 自动将新文件加入清单并更新缓存
                                    rel_file_name = os.path.relpath(write_path, CURRENT_PROJECT["project_root"]).replace("\\", "/")
                                    if rel_file_name not in CURRENT_PROJECT["file_list"]:
                                        CURRENT_PROJECT["file_list"].append(rel_file_name)
                                    update_current_project_file_list()
                                # 触发文件变动广播
                                broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 写入文件失败:{str(e)}，路径:{write_path}"
                                add_operation_log("文件操作", f"❌ 写入文件失败:{str(e)}，路径:{write_path}", "error")
                            all_exec_results.append(exec_result)
                            continue

                        elif func_call.get("name") == "create_file":
                            path = func_call["parameters"]["path"].strip()
                            raw_is_dir = func_call["parameters"].get("is_dir", False)
                            # 统一转换is_dir为布尔值，兼容字符串类型的true/false
                            if isinstance(raw_is_dir, str):
                                is_dir = raw_is_dir.strip().lower() == "true"
                            else:
                                is_dir = bool(raw_is_dir)
                            content = func_call["parameters"].get("gzt_newtext") or func_call["parameters"].get("content", "")
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径创建
                            create_path = get_real_physical_path(path)
                            # 校验是否为禁止操作路径
                            forbidden, reason = is_path_forbidden(create_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止创建"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("create", path, "fail", reason)
                                continue
                            # 校验路径是否已存在
                            if os.path.exists(create_path):
                                exec_result = f"❌ 创建失败:路径【{path}】已存在（标准化后路径:{create_path}）"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("create", path, "fail", "路径已存在")
                                continue
                            try:
                                if is_dir:
                                    os.makedirs(create_path, exist_ok=True)
                                    # 自动补全绝对路径返回
                                    create_abs_path = get_real_physical_path(create_path)
                                    exec_result = f"✅ 文件夹创建成功:{path}（绝对路径:{create_abs_path}）"
                                    add_operation_log("文件操作", f"✅ 文件夹创建成功:{path}，绝对路径:{create_abs_path}")
                                else:
                                    os.makedirs(os.path.dirname(create_path), exist_ok=True)
                                    # 支持直接写入传入内容，空则创建空文件
                                    with open(create_path, "w", encoding="utf-8") as f:
                                        f.write(content)
                                    create_abs_path = get_real_physical_path(create_path)
                                    if content:
                                        exec_result = f"✅ 文件创建+写入成功:{path}（绝对路径:{create_abs_path}），共写入{len(content)}字符"
                                        try:
                                            import backup_service as _bs_c
                                            _bid = _bs_c.latest_id(create_abs_path)
                                            if _bid:
                                                exec_result += f"\n🧷 创建前快照:{_bid}（统一备份 .ai_backup）"
                                        except Exception as _e:
                                            if not isinstance(_e, ModuleNotFoundError):
                                                _exc_trace("opt_import", _e)
                                        add_operation_log("文件操作", f"✅ 文件创建+写入成功:{path}，绝对路径:{create_abs_path}")
                                    else:
                                        exec_result = f"✅ 空文件创建成功:{path}（绝对路径:{create_abs_path}）"
                                        add_operation_log("文件操作", f"✅ 空文件创建成功:{path}，绝对路径:{create_abs_path}")
                                # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                _rag_queue.enqueue(create_path)
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if CURRENT_PROJECT["project_root"] and create_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(CURRENT_PROJECT["manual_path"])
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存
                                    update_current_project_file_list()
                                # 触发文件变动广播
                                broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 创建失败:{str(e)}，路径:{create_path}"
                                add_operation_log("文件操作", f"❌ 创建失败:{str(e)}，路径:{create_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        elif func_call.get("name") == "delete_file":
                            file_name = func_call["parameters"]["file_name"].strip()
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径删除
                            delete_path = get_real_physical_path(file_name)
                            # 校验是否为禁止操作路径
                            forbidden, reason = is_path_forbidden(delete_path)
                            if forbidden:
                                exec_result = f"⚠️ {reason}，禁止删除"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("delete", file_name, "fail", reason)
                                continue
                            # 校验路径是否存在
                            if not os.path.exists(delete_path):
                                exec_result = f"❌ 删除失败:路径【{file_name}】不存在（标准化后路径:{delete_path}）"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("delete", file_name, "fail", "路径不存在")
                                continue
                            try:
                                if os.path.isdir(delete_path):
                                    import shutil
                                    shutil.rmtree(delete_path)
                                else:
                                    os.remove(delete_path)
                                # 自动补全绝对路径返回
                                delete_abs_path = get_real_physical_path(delete_path)
                                exec_result = f"✅ 删除成功:{file_name}（绝对路径:{delete_abs_path}）"
                                try:
                                    import backup_service as _bs_d
                                    _bid = _bs_d.latest_id(delete_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 删除前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _exc_trace("opt_import", _e)
                                add_operation_log("文件操作", f"✅ 删除成功:{file_name}，绝对路径:{delete_abs_path}")
                                # 异步更新RAG索引（局部 import asyncio 已删，改用全局 L15）
                                asyncio.create_task(_run_rag(rag_manager.delete_file, delete_path))
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if CURRENT_PROJECT["project_root"] and delete_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                    # 删除后同步移除清单中的文件
                                    rel_file_name = os.path.relpath(delete_path, CURRENT_PROJECT["project_root"]).replace("\\", "/")
                                    if rel_file_name in CURRENT_PROJECT["file_list"]:
                                        CURRENT_PROJECT["file_list"].remove(rel_file_name)
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(CURRENT_PROJECT["manual_path"])
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存
                                    update_current_project_file_list()
                                # 触发文件变动广播
                                broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 删除失败:{str(e)}，路径:{delete_path}"
                                add_operation_log("文件操作", f"❌ 删除失败:{str(e)}，路径:{delete_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        elif func_call.get("name") == "rename_file":
                            old_path = func_call["parameters"]["old_path"].strip()
                            new_name = func_call["parameters"]["new_name"].strip()
                            # 统一路径处理，支持任意非禁止目录的绝对路径/相对路径重命名
                            old_abs_path = get_real_physical_path(old_path)
                            new_abs_path = os.path.join(os.path.dirname(old_abs_path), new_name).replace("\\", "/")
                            # 校验原路径是否存在
                            if not os.path.exists(old_abs_path):
                                exec_result = f"❌ 重命名失败:原路径【{old_path}】不存在（标准化后路径:{old_abs_path}）"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("rename", old_path, "fail", "原路径不存在")
                                continue
                            # 校验新路径是否已存在
                            if os.path.exists(new_abs_path):
                                exec_result = f"❌ 重命名失败:目标路径【{new_name}】已存在（标准化后路径:{new_abs_path}）"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("rename", old_path, "fail", "目标路径已存在")
                                continue
                            # 校验原路径是否禁止操作
                            forbidden_old, reason_old = is_path_forbidden(old_abs_path)
                            if forbidden_old:
                                exec_result = f"⚠️ {reason_old}，禁止重命名"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("rename", old_path, "fail", reason_old)
                                continue
                            # 校验新路径是否禁止操作
                            forbidden_new, reason_new = is_path_forbidden(new_abs_path)
                            if forbidden_new:
                                exec_result = f"⚠️ {reason_new}，目标路径禁止操作"
                                all_exec_results.append(exec_result)
                                add_file_operation_log("rename", old_path, "fail", reason_new)
                                continue
                            try:
                                os.rename(old_abs_path, new_abs_path)
                                # verify_edit 基线随重命名迁移（统一备份 + 旧快照兜底）
                                try:
                                    import base_tools as _bt_rn2
                                    _bt_rn2.migrate_snapshot(old_abs_path, new_abs_path)
                                    import backup_service as _bs_rn
                                    _bs_rn.rename_path(old_abs_path, new_abs_path)
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _exc_trace("opt_import", _e)
                                # 自动补全绝对路径返回
                                new_abs_path_std = get_real_physical_path(new_abs_path)
                                exec_result = f"✅ 重命名成功:{old_path} → {new_name}（新路径绝对路径:{new_abs_path_std}）"
                                try:
                                    import backup_service as _bs_r
                                    _bid = _bs_r.latest_id(new_abs_path)
                                    if _bid:
                                        exec_result += f"\n🧷 重命名前快照:{_bid}（统一备份 .ai_backup）"
                                except Exception as _e:
                                    if not isinstance(_e, ModuleNotFoundError):
                                        _exc_trace("opt_import", _e)
                                add_operation_log("文件操作", f"✅ 重命名成功:{old_path} → {new_name}，新路径:{new_abs_path_std}")
                                # 异步更新RAG索引（删除旧路径，添加新路径，局部 import asyncio 已删，改用全局 L15）
                                asyncio.create_task(_run_rag(rag_manager.delete_file, old_abs_path))
                                _rag_queue.enqueue(new_abs_path)
                                # 如果路径在当前项目目录下，自动更新项目清单和手册
                                if CURRENT_PROJECT["project_root"] and old_abs_path.startswith(os.path.normpath(CURRENT_PROJECT["project_root"]).replace("\\", "/")):
                                    # 更新文件清单:移除旧相对路径，添加新相对路径
                                    rel_old_path = os.path.relpath(old_abs_path, CURRENT_PROJECT["project_root"]).replace("\\", "/")
                                    rel_new_path = os.path.relpath(new_abs_path, CURRENT_PROJECT["project_root"]).replace("\\", "/")
                                    if rel_old_path in CURRENT_PROJECT["file_list"]:
                                        CURRENT_PROJECT["file_list"].remove(rel_old_path)
                                    if rel_new_path not in CURRENT_PROJECT["file_list"]:
                                        CURRENT_PROJECT["file_list"].append(rel_new_path)
                                    # 【PERF-002·方案B】统一入口:登记到 auto_sync_monitor 串行调度器
                                    try:
                                        import auto_sync_monitor
                                        auto_sync_monitor.request_manual_update(CURRENT_PROJECT["manual_path"])
                                    except Exception as _e:
                                        if not isinstance(_e, ModuleNotFoundError):
                                            _exc_trace("opt_import", _e)
                                    # 自动更新当前项目文件清单缓存
                                    update_current_project_file_list()
                                # 触发文件变动广播
                                broadcast_file_change()
                            except Exception as e:
                                exec_result = f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}"
                                add_operation_log("文件操作", f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}", "error")
                            all_exec_results.append(exec_result)
                            continue
                        else:
                            # 判断是否是插件
                            plugin_config = tool_template_manager.get_plugin_config(current_tool_name)
                            if plugin_config:
                                if not tool_template_manager.is_enabled(current_tool_name):
                                    exec_result = f"❌ 插件已禁用:{plugin_config.get('name', current_tool_name)}（请在插件页或 plugin_set_enabled 中启用）"
                                    all_exec_results.append(exec_result)
                                    continue
                                if str(plugin_config.get("runtime") or "python").lower() in ("cli", "exe"):
                                    # 【FIX-PLUGIN-LOG-002】cli/exe 分支补齐「插件执行」日志与 SSE（开始/成功/失败）
                                    _pname_c = plugin_config.get('name', current_tool_name)
                                    try:
                                        _cstart = f"🔄 开始执行插件【{_pname_c}({current_tool_name})】，参数:{json.dumps(func_call.get('parameters') or {}, ensure_ascii=False)}"
                                        add_operation_log("插件执行", _cstart)
                                        try:
                                            push_sse_message(req.session_id, {
                                                "type": "operation_log",
                                                "oper_type": "插件执行",
                                                "content": _cstart,
                                                "status": "running",
                                                "timestamp": time.time()
                                            })
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_running_inner", _e)
                                    except Exception as _e:
                                        _exc_trace("plugin_oplog_running_outer", _e)
                                    try:
                                        import plugin_runtime as _pr
                                        # 【FIX-PLUGIN-OKFLAG-001】用 (ok, text)，不按「❌」前缀猜成败
                                        _cli_ok, _cli_out = await asyncio.to_thread(
                                            _pr.execute_cli_ex, current_tool_name,
                                            func_call.get("parameters") or {})
                                        try:
                                            if not _cli_ok:
                                                _cfail = f"❌ 执行插件【{_pname_c}】失败:{str(_cli_out)[:500]}"
                                                add_operation_log("插件执行", _cfail, "error")
                                                try:
                                                    push_sse_message(req.session_id, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _cfail,
                                                        "status": "error",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _exc_trace("plugin_oplog_fail", _e)
                                            else:
                                                _csuc = f"✅ 执行插件【{_pname_c}】成功，返回结果:{str(_cli_out)[:200]}"
                                                add_operation_log("插件执行", _csuc)
                                                try:
                                                    push_sse_message(req.session_id, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _csuc,
                                                        "status": "success",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _exc_trace("plugin_oplog_success", _e)
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_outer", _e)
                                        all_exec_results.append(f"🔧 插件结果（{current_tool_name}）:\n{_cli_out}")
                                    except Exception as _pre:
                                        try:
                                            _cexc = f"❌ 执行插件【{_pname_c}】异常:{_pre}"
                                            add_operation_log("插件执行", _cexc, "error")
                                            try:
                                                push_sse_message(req.session_id, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _cexc,
                                                    "status": "error",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _exc_trace("plugin_oplog_po", _e)
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_po_outer", _e)
                                        all_exec_results.append(f"❌ 插件执行失败: {_pre}")
                                    continue
                                if str(plugin_config.get("runtime") or "python").lower() in (
                                        "native-python", "python", "python-venv", "python-venv-stdio"):
                                    # 【FIX-PLUGIN-SUBPROC-001】native-python 改走子进程：插件崩溃/退出/死循环
                                    # 不再连累工作台主进程（超时 kill）。协议见 plugin_runtime.execute_native。
                                    try:
                                        import plugin_runtime as _prn
                                        # 【FIX-PLUGIN-LOG-001】补回「插件执行」日志与 SSE：
                                        # 子进程改造后旧同进程块被跳过，开始/成功/失败三类日志全部丢失。
                                        try:
                                            _pname = plugin_config.get('name', current_tool_name)
                                            _pstart = f"🔄 开始执行插件【{_pname}({current_tool_name})】，参数:{json.dumps(func_call.get('parameters') or {}, ensure_ascii=False)}"
                                            add_operation_log("插件执行", _pstart)
                                            try:
                                                push_sse_message(req.session_id, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _pstart,
                                                    "status": "running",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _exc_trace("plugin_oplog_running2_inner", _e)
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_running2_outer", _e)
                                        _wp = any("write" in str(x).lower()
                                                  for x in (plugin_config.get("permissions") or []))
                                        if _wp:
                                            await asyncio.to_thread(_external_checkpoint, f"before plugin {current_tool_name}")
                                        # 【FIX-PLUGIN-OKFLAG-001】改用 (ok, text):不再靠「以 ❌ 开头」猜成败，
                                        # 插件自身返回以 ❌ 开头的结果（如 video_editor 失败回执）不再被误判。
                                        _nat_ok, _nat_out = await asyncio.to_thread(
                                            _prn.execute_native_ex, current_tool_name,
                                            func_call.get("parameters") or {})
                                        if _wp:
                                            await asyncio.to_thread(_external_checkpoint, f"after plugin {current_tool_name}")
                                        _nat_res = (f"✅ 插件执行成功:{current_tool_name}\n{_nat_out}"
                                                    if _nat_ok else
                                                    f"❌ 插件执行失败:{current_tool_name}\n{_nat_out}")
                                        # 【FIX-PLUGIN-LOG-001】按 execute_native_ex 的 ok 标记区分成功/失败
                                        try:
                                            _pname2 = plugin_config.get('name', current_tool_name)
                                            _rs = str(_nat_out)
                                            if not _nat_ok:
                                                _pfail = f"❌ 执行插件【{_pname2}】失败:{_rs[:500]}"
                                                add_operation_log("插件执行", _pfail, "error")
                                                try:
                                                    push_sse_message(req.session_id, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _pfail,
                                                        "status": "error",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _exc_trace("plugin_oplog_fail2", _e)
                                            else:
                                                _psuc = f"✅ 执行插件【{_pname2}】成功，返回结果:{_rs[:200]}{'...' if len(_rs) > 200 else ''}"
                                                add_operation_log("插件执行", _psuc)
                                                try:
                                                    push_sse_message(req.session_id, {
                                                        "type": "operation_log",
                                                        "oper_type": "插件执行",
                                                        "content": _psuc,
                                                        "status": "success",
                                                        "timestamp": time.time()
                                                    })
                                                except Exception as _e:
                                                    _exc_trace("plugin_oplog_success2", _e)
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_outer2", _e)
                                        all_exec_results.append(truncate_tool_output(
                                            current_tool_name, len(all_exec_results) + 1, _nat_res))
                                    except Exception as _prner:
                                        # 【FIX-PLUGIN-LOG-001】异常分支同样落日志+SSE，日志带错误摘要
                                        try:
                                            _pname3 = plugin_config.get('name', current_tool_name)
                                            _pexc = f"❌ 执行插件【{_pname3}】异常:{_prner}"
                                            add_operation_log("插件执行", _pexc, "error")
                                            try:
                                                push_sse_message(req.session_id, {
                                                    "type": "operation_log",
                                                    "oper_type": "插件执行",
                                                    "content": _pexc,
                                                    "status": "error",
                                                    "timestamp": time.time()
                                                })
                                            except Exception as _e:
                                                _exc_trace("plugin_oplog_nat_fail", _e)
                                        except Exception as _e:
                                            _exc_trace("plugin_oplog_nat_fail_outer", _e)
                                        all_exec_results.append(f"❌ 插件执行失败: {_prner}")
                                    continue
                                # 权限校验
                                allowed_perms = plugin_config.get("permissions", [])
                                # 校验插件是否有执行权限（可扩展用户授权逻辑）
                                try:
                                    # 记录插件执行开始日志
                                    params_str = json.dumps(func_call["parameters"], ensure_ascii=False)
                                    start_log_content = f"🔄 开始执行插件【{plugin_config['name']}({current_tool_name})】，参数:{params_str}"
                                    add_operation_log("插件执行", start_log_content)
                                    # 实时推送到前端日志
                                    push_sse_message(req.session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": start_log_content,
                                        "status": "running",
                                        "timestamp": time.time()
                                    })
                                    
                                    # 加载插件入口代码，沙箱执行
                                    plugin_path = os.path.join(tool_template_manager.PLUGIN_DIR, current_tool_name, plugin_config["entry"])
                                    if not os.path.exists(plugin_path):
                                        exec_result = f"❌ 插件入口文件不存在:{plugin_config['entry']}"
                                        # 记录失败日志
                                        fail_log_content = f"❌ 执行插件【{plugin_config['name']}】失败:{exec_result}"
                                        add_operation_log("插件执行", fail_log_content, "error")
                                        # 推送失败日志
                                        push_sse_message(req.session_id, {
                                            "type": "operation_log",
                                            "oper_type": "插件执行",
                                            "content": fail_log_content,
                                            "status": "error",
                                            "timestamp": time.time()
                                        })
                                        all_exec_results.append(exec_result)
                                        continue
                                    # 导入插件模块执行，强制清理缓存保证是最新代码/配置
                                    import importlib.util
                                    import sys
                                    plugin_module_name = f"plugin_{current_tool_name}"
                                    # 清理模块缓存，避免复用旧的配置和代码
                                    if plugin_module_name in sys.modules:
                                        del sys.modules[plugin_module_name]
                                    spec = importlib.util.spec_from_file_location(plugin_module_name, plugin_path)
                                    plugin_module = importlib.util.module_from_spec(spec)
                                    spec.loader.exec_module(plugin_module)
                                    # 注入合并后的用户配置（默认配置+用户修改配置）到插件模块
                                    plugin_module.plugin_config = plugin_config["merged_config"]
                                    # 调用插件主函数，传入参数（封装为字典符合插件接口定义）
                                    _write_perm = any("write" in str(x).lower()
                                                      for x in (plugin_config.get("permissions") or []))
                                    if _write_perm:
                                        await asyncio.to_thread(_external_checkpoint, f"before plugin {current_tool_name}")
                                    exec_result = await asyncio.to_thread(plugin_module.run, func_call["parameters"])
                                    if _write_perm:
                                        await asyncio.to_thread(_external_checkpoint, f"after plugin {current_tool_name}")
                                    # 记录成功日志
                                    result_str = str(exec_result)
                                    success_log_content = f"✅ 执行插件【{plugin_config['name']}】成功，返回结果:{result_str[:200]}{'...' if len(result_str)>200 else ''}"
                                    add_operation_log("插件执行", success_log_content)
                                    # 推送成功日志
                                    push_sse_message(req.session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": success_log_content,
                                        "status": "success",
                                        "timestamp": time.time()
                                    })
                                    # P0-1: 插件返回进messages前统一截断+完整结果落盘（插件输出不可控，必须兜底）
                                    plugin_exec_result = f"✅ 插件执行成功:{current_tool_name}\n{exec_result}"
                                    all_exec_results.append(truncate_tool_output(current_tool_name, len(all_exec_results) + 1, plugin_exec_result))
                                    continue
                                except Exception as e:
                                    exec_result = f"❌ 插件执行失败:{str(e)}"
                                    # 记录异常日志
                                    fail_log_content = f"❌ 执行插件【{plugin_config.get('name', current_tool_name)}】异常:{str(e)}"
                                    add_operation_log("插件执行", fail_log_content, "error")
                                    # 推送异常日志
                                    push_sse_message(req.session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": fail_log_content,
                                        "status": "error",
                                        "timestamp": time.time()
                                    })
                                    all_exec_results.append(exec_result)
                                    continue
                            # 未知工具类型:本轮AI原文已在上方统一追加进response，此处不再重复追加
                            break
                except json.JSONDecodeError as e:
                    # 单条指令解析失败，上报错误后跳过继续执行其他指令
                    error_msg = f"❌ 指令解析失败：JSON语法错误，错误详情：{str(e)}，原始指令前200字符：{json_str[:200]}...向用户说明工具调用失败原因"
                    add_operation_log("工具执行", error_msg, "error")
                    # 实时推送错误到前端日志面板
                    push_sse_message(req.session_id, {
                        "type": "operation_log",
                        "oper_type": "工具执行",
                        "content": error_msg,
                        "status": "error",
                        "timestamp": time.time()
                    })
                    all_exec_results.append(error_msg)
                    continue

            # 所有工具执行完成后，合并结果加入上下文继续推理
            if all_exec_results:
                # P1-9.3: 错误计数精细化——仅真正的执行失败（含❌且非参数/路径/格式纠正提示）才计数；
                # 路径拦截⚠️、参数错误、解析失败等给AI的纠正信号一律不计，避免长任务被连续3次误杀
                has_error = any(
                    "❌" in res and not any(marker in res for marker in _NON_FATAL_RESULT_MARKERS)
                    for res in all_exec_results
                )
                if has_error:
                    consecutive_errors += 1
                else:
                    consecutive_errors = 0
                # 达到错误上限直接停止
                if consecutive_errors >=5:   # 2026-12-05:3 太激进，改 5（50 次硬停仍在）
                    final_result = "\n".join([f"🔹 指令{i+1}执行结果：{res}" for i, res in enumerate(all_exec_results)])
                    # 追加工具执行结果到结构化记忆
                    structured_content += f"工具执行结果：{final_result}\n"
                    response += final_result
                    break
                final_result = "\n".join([f"🔹 指令{i+1}执行结果:{res}" for i, res in enumerate(all_exec_results)])
                
                # 注入回复进度信息，让AI助手感知当前调用次数和剩余次数，自主规划收尾
                remaining_calls = max_tool_calls - current_calls
                if remaining_calls == 1:
                    # 倒数第二次工具结果回灌时注入强制收尾指令（上限10即第9次工具后、上限20即第19次后，自动适配任意max_chat_rounds配置）
                    progress_info = (
                        f"\n🛑【系统强制提示】工具调用轮次已经用完，当前第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次，仅剩1次回复机会。"
                        "下一轮禁止再出现【工具调用开始】等任何工具调用标记，必须立即停止调用工具，"
                        "直接输出当前任务的阶段性总结:①已完成的内容与执行结果；②未完成的事项明确告知用户，顺延到下一轮任务中执行。"
                    )
                elif remaining_calls <= 3:
                    progress_info = f"\n⚠️ 当前轮次回复次数即将用尽，当前第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次（剩余{remaining_calls}次），请优先完成核心任务并准备收尾总结，收尾总结内容中向用户说明任务进度"
                else:
                    progress_info = f"\n📊 当前进度:第{current_calls}次/当前轮次回复次数上限{max_tool_calls}次（剩余{remaining_calls}次）"
                final_result += progress_info
                # 用户紧急补充：在主控下一次工具回执时合并送入
                try:
                    _puser = _pending_user_pop(req.session_id)
                    if _puser:
                        _ulines = "\n".join(f"- {str(x.get('query') or '')}" for x in _puser)
                        final_result += ("\n\n【用户紧急补充信息（任务执行中追加，请优先处理）】\n" + _ulines)
                        _trace_sched(f"user_injected session={req.session_id} count={len(_puser)}")
                except Exception as _e:
                    _exc_trace("pending_user_pop", _e)
                
                # ✅ 全量追加所有工具执行结果到结构化记忆
                structured_content += f"工具执行结果:{final_result}\n"
                conv_msgs.append({"role": "assistant", "content": current_response})
                conv_msgs.append({"role": "user", "content": final_result})
                # P0-6: 媒体像素补插——read_media 登记的图片/视频帧只能落在 user 角色多模态消息内（工具角色消息不接受 image_url 块）
                # 媒体像素消息插入在工具结果回灌之后、下一轮模型调用之前；无登记则零开销跳过
                try:
                    import media_reader as _mr_push
                    _pending_media = _mr_push.take_media()
                    if _pending_media:
                        _media_cfg = _mr_push.get_media_config()
                        # 总量红线闸门:超出 media_total_max_mb 时按登记顺序裁剪（至少保留1项）
                        _total_limit = int(float(_media_cfg.get("media_total_max_mb", 12.0)) * 1024 * 1024)
                        _kept_media, _used_bytes, _dropped_cnt = [], 0, 0
                        for _item in _pending_media:
                            _item_bytes = int(len(_item.get("b64", "")) * 3 / 4)
                            if _kept_media and _used_bytes + _item_bytes > _total_limit:
                                _dropped_cnt += 1
                                continue
                            _kept_media.append(_item)
                            _used_bytes += _item_bytes
                        # 组装:第一块为文字说明，其后每项媒体一个 image_url 块
                        _media_lines = [f"📎 本次共读取 {len(_pending_media)} 项媒体，随本消息传入 {len(_kept_media)} 项:"]
                        _media_blocks = [{"type": "text", "text": ""}]
                        for _idx, _item in enumerate(_kept_media, 1):
                            _m = _item.get("meta") or {}
                            _kind_cn = "图片" if _item.get("kind") == "image" else "视频帧"
                            _media_lines.append(
                                f"{_idx}. [{_kind_cn}] {_item.get('path')}｜"
                                f"{_m.get('width')}x{_m.get('height')}｜输出 {_m.get('final_size_mb')}MB"
                            )
                            _media_blocks.append({
                                "type": "image_url",
                                "image_url": {"url": f"data:{_m.get('mime', 'image/jpeg')};base64,{_item.get('b64')}"},
                            })
                        if _dropped_cnt:
                            _media_lines.append(f"⚠️ 受总量上限 {_media_cfg.get('media_total_max_mb')}MB 限制，已裁剪 {_dropped_cnt} 项未传入")
                        _media_blocks[0]["text"] = "\n".join(_media_lines)
                        conv_msgs.append({"role": "user", "content": _media_blocks})
                        add_operation_log("文件操作", f"✅ 已补插多模态消息:{len(_kept_media)} 项媒体像素传入模型")
                except Exception as _media_e:
                    # 补插失败不阻断主流程（工具文字结果里已说明读取情况），仅记录日志便于排查
                    add_operation_log("文件操作", f"⚠️ 媒体像素补插失败:{_media_e}", "error")
                continue
            # ========== 无工具调用直接停止 ==========
            # 【2026-10-13 根因修复·取消静默收尾（主控侧对齐次级侧已验证口径）】
            # 原逻辑:all_exec_results 为空 → 直接 break 收尾。存在一种盲区:
            #   模型输出里有工具调用开始标记（_a2b_tk_o），却因生成被截断（连"独占一行"的
            #   完整开始标记都没成形）→ 补全器够不着、A2B 切块也扫不到 → all_exec_results 为空
            #   → 被误判成"模型已给出总结" → 静默 break → 主控链路断开、用户永久失联。
            # 按用户口径:闭环只能由「模型不再调工具、给出总结」体现，代码不得代判。
            #   ① 输出里无开始标记 → 真·模型已给总结 → 正常 break（唯一合法闭环出口）;
            #   ② 输出里有开始标记但本轮零可执行块 → 截断异常，回灌纠错提示让模型重发。
            #   轮次上限（max_tool_calls，配置项）天然封顶;不设深度上限，回到模型自己判断。
            if _a2b_tk_o in current_response:
                print("[API] 检测到工具调用开始标记但本轮无完整可执行块，已回灌纠错提示要求模型重发")
                conv_msgs.append({"role": "assistant", "content": current_response})
                conv_msgs.append({"role": "user", "content": (
                    "⚠️【系统提示】你上一条回复中的工具调用块不完整:缺少"
                    "「工具名称」/「参数列表」/「" + _a2b_tk_c + "」中的一项或多项，系统无法执行。"
                    "请重新完整输出该工具调用块（四部分必须齐全），不要输出任何额外解释。")})
                continue
            # 没有任何工具执行结果，说明AI已经返回最终答案，直接停止循环
            # 本轮AI原文已在上方统一追加进response；此处仅在response为空时兜底，避免重复追加
            if not response.strip():
                response = current_response.strip()
            # 只有思考、没有正文：重试一次，明确要求输出正文
            if (not str(current_response or "").strip()
                    and not _empty_body_retried
                    and str(reasoning_content or "").strip()):
                _empty_body_retried = True
                conv_msgs.append({"role": "assistant", "content": ""})
                conv_msgs.append({"role": "user",
                                  "content": "请直接输出正文（不要只输出思考）。"})
                continue
            break

        except Exception as llm_e:
            # LLM调用全局异常捕获:所有错误友好提示，不会直接500无响应
            import traceback
            error_detail = str(llm_e)
            # 常见错误友好提示
            if "context_length" in error_detail.lower() or "context length" in error_detail.lower() or "max_tokens" in error_detail.lower() or "超出上下文" in error_detail or "上下文超限" in error_detail:
                error_msg = "❌ 上下文长度超出限制，请清空部分对话历史或新建会话后重试"
            elif "api_key" in error_detail.lower() or "unauthorized" in error_detail.lower() or "401" in error_detail:
                error_msg = "❌ API密钥无效，请检查配置中的API密钥是否正确"
            elif "timeout" in error_detail.lower() or "timed out" in error_detail.lower():
                error_msg = "❌ 请求超时，请检查网络连接后重试"
            elif "connection" in error_detail.lower() or "connect" in error_detail.lower():
                error_msg = "❌ 网络连接失败，请检查网络是否正常、API地址是否可访问"
            elif "model" in error_detail.lower() and ("not found" in error_detail.lower() or "invalid" in error_detail.lower()):
                error_msg = "❌ 模型名称无效，请检查配置中的模型名是否正确"
            else:
                error_msg = "❌ 未知错误，请稍后重试"
            # 推送完整正式内容
            push_sse_message(req.session_id, {
                "type": "ai_output",
                "content": error_msg,
                "timestamp": time.time()
            })
            add_operation_log("AI调用", error_msg, "error")
            print(f"❌ LLM调用异常:{str(llm_e)}")
            traceback.print_exc()
            response = error_msg
            # P0-4: 致命错误必须跳出while，否则下一轮带着异常上下文继续推理，造成任务假死/中途断流
            break

    # 【方案B】保存本轮实际发送的消息（含工具结果），供下一轮原样复用
    try:
        if _ledger_on and _inject_order != "old":
            # 补：最终回答（不含工具调用的收尾文本）也要进账本，否则下一轮只看到工具结果
            _final_txt = str(current_response or "").strip()
            if _final_txt and (not conv_msgs or conv_msgs[-1].get("role") != "assistant"):
                conv_msgs.append({"role": "assistant", "content": _final_txt})
            import msg_ledger as _ml2
            # 账本不再按字符数裁剪历史；上下文规模由 token 压缩器统一控制。
            _saved = _ml2.save(current_project_name, req.session_id, conv_msgs,
                               max_chars=10 ** 9)
            print(f"[CTX] 账本已保存 {_saved} 条")
    except Exception as _lse:
        print(f"⚠️ 账本保存失败（不影响对话）: {_lse}")

    # 每次 API 调用已在流结束时单独记账；这里仅打印本轮汇总，不能再写一条
    # api_turn 汇总，否则看板会把同一批 token 重复统计一遍。
    try:
        if _usage_total["calls"] > 0:
            print(f"[Usage] 本轮 {_usage_total['calls']} 次调用累计: "
                  f"in={_usage_total['prompt']} out={_usage_total['completion']}")
    except Exception as _ue:
        print(f"[UsageStats] 主控用量记录失败（忽略）: {_ue}")

    # P0-4: done事件从循环内finally移到while外，整轮任务只推送一次
    # （原位置每轮工具调用都推done，前端误判任务结束提前关闭通道/熄灭能量条，是任务中断的核心原因之一）
    push_sse_message(req.session_id, {
        "type": "done",
        "timestamp": time.time()
    })
    CHAT_STOP_SIGNALS.discard(req.session_id)

    # 4. 自动将所有对话内容写入记忆库，无任何限制
    final_structured = structured_content.strip()
    # 只要有对话内容（哪怕被打断/短内容）都写入记忆库
    if req.query.strip() or final_structured.strip():
        # 结构化记忆内容生成，外层格式完全保留原有规范
        import re
        # 【P1·根因修复】上下文净化（顺序调整:摘要替换提前、裸JSON剥离与空行收敛后置）
        #   ① 保留「第N轮交互」轮次标记（结构化多轮，便于日后排查），仅去掉"AI输出:"前缀
        #   ② 去掉工具调用原文块（严格成对匹配「工具调用开始…工具调用结束」），工具结果摘要行保留
        #   ③ 空行收敛改到摘要替换之后统一执行（见下方后置净化）
        final_structured = re.sub(r'(【第\d+轮交互】)\s*\n?AI输出[:\uFF1A]\s*', r'\1\n', final_structured)
        # 标记拆分拼接:规避外层指令解析截断（源码中不出现连续完整标记）
        _TK_O = chr(0x3010) + "工具调用" + "开始" + chr(0x3011)
        _TK_C = chr(0x3010) + "工具调用" + "结束" + chr(0x3011)
        # T-1526:工具调用块由「成对整块删除」改为「压成一行结构摘要」——保留工具名与成败，压缩不是清空
        def _tk_summary(_m):
            _blk = _m.group(0)
            _name_m = re.search(r'工具名称[:：]\s*([^\n\r]+)', _blk)
            _name = _name_m.group(1).strip() if _name_m else "未知工具"
            # T-1528【低危修复】成败按「本块在本轮中的序号 = 指令N」精确对齐:
            #   序号取本轮起点到本块结尾之间的块数（1 基），再到本轮全段里找「指令N执行结果」；
            #   找不到即「未确认」——不再借首条结果兜底（不许猜，避免把他块成败安到本块头上）。
            _rs = _m.string.rfind('【第', 0, _m.start())
            _s0 = _rs if _rs != -1 else 0
            _nx = re.search(r'【第\d+轮交互】', _m.string[_m.end():])
            _s1 = _m.end() + _nx.start() if _nx else len(_m.string)
            _seq = len(re.findall(_TK_O, _m.string[_s0:_m.end()]))
            _hit = re.search(r'🔹 指令' + str(_seq) + r'执行结果[:\uFF1A]\s*([✅❌])', _m.string[_s0:_s1])
            if _hit:
                _state = "失败" if _hit.group(1) == "❌" else "成功"
            else:
                _state = "未确认"
            # T-1569【用户拍板 B·标记后补全】由单行摘要改「标准调用格式骨架」落盘:
            #   目的——历史里给出可模仿的正确调用形状；硬前置是 _build_history_text 外层的
            #   「【历史记录·仅作格式参考·勿重复执行】」包裹标记（已先落，无标记不得单独合入本段）。
            #   仍守关键决策2「压缩不是清空」:工具名、参数、成败三样全留痕，缺一不可。
            #   参数只留骨架:逐行截断 + 总量封顶，防大文件内容/长命令把上下文重新撑爆
            #   （否则等于逆转 T-1526 摘要化的立意）。
            #   标记复用 _TK_O/_TK_C 闭包变量，源码不出现连续完整标记（对齐 L3486~3487 拆分拼接约定）。
            _PARAM_MAX_LINES = 10      # 参数行数上限；如需改走配置中心须另派（本轮限定只动落盘链路）
            _PARAM_MAX_CHARS = 120     # 单参数行字符上限；同上
            _plines = []
            _pm = re.search(r'参数列表[:\uFF1A][ \t]*\n?([\s\S]*)', _blk)
            if _pm:
                _pbody = _pm.group(1)
                _pci = _pbody.rfind(_TK_C)
                if _pci != -1:
                    _pbody = _pbody[:_pci]
                for _ln in _pbody.splitlines():
                    _ln = _ln.strip()
                    if not _ln:
                        continue
                    if len(_ln) > _PARAM_MAX_CHARS:
                        _ln = _ln[:_PARAM_MAX_CHARS] + "…（已截断）"
                    _plines.append(_ln)
                    if len(_plines) >= _PARAM_MAX_LINES:
                        _plines.append("……（其余参数已省略）")
                        break
            _out = [_TK_O, "工具名称:" + _name, "参数列表:"]
            _out.extend(_plines if _plines else ["（无参数）"])
            _out.append(_TK_C)
            _out.append("🔧 执行结果:" + _state)
            return "\n".join(_out) + "\n"
        final_structured = re.sub(_TK_O + r'[\s\S]*?' + _TK_C + r'\s*', _tk_summary, final_structured)
        # T-1528:行首「工具执行结果:」前缀的剥离已后置到 _strip_naked_tool_json 之后（见下方），
        #   此处改为保留该字样，供括号配对的越界屏障（_strip_naked_tool_json 约束3）使用。
        # 🔹 修复1:兼容全角/半角冒号，匹配所有读取文件成功场景（当前项目/全局/白名单/仓库根目录/全路径/跨目录），正确提取文件名
        # T-1532【收口前瞻加固】原前瞻 (?=\n🔹 指令|\n【第|\Z) 强制要求前置换行；裸贴形态（结果行紧贴下一轮标记）下
        #   前置净化已把行尾换行吃掉，两个分支均失配 → 只剩 \Z 收口 → 吞掉下一轮整段。改为 \n? 可选前导换行，
        #   仅放宽「【第」分支（\n? 可选前导换行 + 锚定完整轮次标记，不误伤正文里的裸「【第」），
        #   「🔹 指令」分支仍要求前置换行，避免正文同行出现该字样时提前截断。
        # T-1532【自验暴露·真实代码缺陷修复】裸贴形态（结果行紧贴下一轮标记、中间无换行）下:
        #   原「成功[:：](.+?)\n」强制要求文件名后跟换行，而该换行只存在于「下一轮标记之后」→
        #   文件名捕获把「【第N轮交互】」连同其后整段吞进 group1，[\s\S]*? 只能靠 \Z 收口 → 下一轮被整段删除。
        #   改为「文件名捕获以换行或轮次标记为界」:裸贴时 group1 止于标记前，边界交还下方 \n?【第 前瞻，两轮内容全留。
        final_structured = re.sub(
            # T-1532【二次加固·实跑暴露】前瞻「【第」分支再收紧:真轮次标记经前置换行净化后其后恒为换行，
            #   故要求标记后接 (?=\s*(?:\n|\Z))；正文同行出现的「【第N轮交互】」字样不再被当轮界提前收口（防残留）。
            r'🔹 指令\d+执行结果[:：]✅ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|文件)成功[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 读取文件「\1」成功，完整内容已在对话中返回，可随时重新调用查看',
            final_structured
        )
        # 🔹 修复2:兼容全角/半角冒号，匹配所有读取文件失败场景，替换长错误栈为摘要（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】同 修复1:失败分支同步收窄文件名捕获边界 + 轮界须为真标记（其后接换行/文末）
            r'🔹 指令\d+执行结果[:：]❌ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|项目文件|仓库文件|文件)失败[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：❌ 读取文件「\1」失败，可重新调用工具查看详细错误信息',
            final_structured
        )
        # 🔹 新增：替换文件编辑/写入/创建/删除/重命名类操作的长内容为摘要，避免大段JSON/代码存入记忆
        # T-1532【收口前瞻加固】同 修复1:仅放宽「【第」分支（\n? + 完整轮次标记锚定），裸贴形态不再落到 \Z 吞下一轮
        final_structured = re.sub(
            # T-1532【二次加固】同 修复1:操作类分支同步收窄文件名捕获边界 + 轮界须为真标记
            r'🔹 指令\d+执行结果[:：]✅ (?:edit_file|write_file|create_file|delete_file|rename_file)操作成功[:：](.+?)(?=\n|【第\d+轮交互】)[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ \1操作成功，操作详情可查看操作日志',
            final_structured
        )
        # 🔹 新增：替换RAG检索长代码片段为摘要，避免大段检索结果占满记忆（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】检索分支:轮界须为真标记（其后接换行/文末），正文同行字样不提前收口
            r'🔹 指令\d+执行结果[:：]✅ 代码检索结果[:：]\n[\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 代码检索完成，匹配结果已在对话中返回，可随时重新检索',
            final_structured
        )
        # 🔹 新增：替换命令执行长输出为摘要，避免大段终端输出存入记忆（前瞻同 T-1532 加固）
        final_structured = re.sub(
            # T-1532【二次加固】命令分支:轮界须为真标记（其后接换行/文末），正文同行字样不提前收口
            r'🔹 指令\d+执行结果[:：]✅ 命令执行成功[:：]命令[:：].+?标准输出[:：][\s\S]*?(?=\n🔹 指令|\n?【第\d+轮交互】(?=\s*(?:\n|\Z))|\Z)',
            r'🔹 执行结果：✅ 命令执行成功，输出结果已在对话中返回',
            final_structured
        )
        # 【M2·根因修复·后置】剥离"无标记包裹的裸工具调用对象"（模板版本字段形态）:
        #   已后置到全部摘要替换之后（大段含 `{` 的原文已被压成一行），误命中率降到接近 0
        final_structured = _strip_naked_tool_json(final_structured)
        # T-1528【时序回归修复·方案A】剥离残留的行首「工具执行结果:」前缀（全/半角冒号），行首锚定不误伤正文提及:
        #   原位置在两处摘要替换之间，会提前抹掉「工具执行结果」字样 —— 而该字样正是 _strip_naked_tool_json
        #   约束3 的越界屏障；屏障一旦失配，裸对象未闭合时括号配对会跨过结果行整段删除（结果行丢失）。
        #   后置到本函数之后屏障即恢复；五条兜底正则起点为「🔹 指令\d+执行结果」，不依赖该前缀，位置调整不影响命中。
        #   冒号用 \uFF1A 转义书写:等价于原 [半角/全角] 字符类，避免全角冒号在编辑链路中被转成半角而削弱匹配
        final_structured = re.sub(r'(?m)^工具执行结果[:\uFF1A]\s*', '', final_structured)
        # 收敛连续空行，避免历史里出现大片空白（后置到净化最后一步）
        final_structured = re.sub(r'\n{3,}', '\n\n', final_structured).strip()
        content = f"用户问:{req.query}\n回答:{final_structured}"
        tags = []
        # 自动判断内容类型打标签
        if any(key in content for key in [".py", ".md", "函数", "接口", "代码", "变量", "类"]):
            tags.append("code")
        if any(key in content for key in ["工具调用", "exec_cmd", "rag_search", "read_file", "write_file"]):
            tags.append("tool")
        if any(key in content for key in ["阈值", "配置", "参数", "设置", "config"]):
            tags.append("config")
        # 默认加chat标签
        if not tags:
            tags.append("chat")
        # 新增:自动注入当前项目名作为记忆标签
        project_name = CURRENT_PROJECT.get("project_name", "default") if CURRENT_PROJECT else "default"
        tags.append(f"project:{project_name}")
        # 【PERF-004 卡顿修复·方案A】原为裸同步调用:add_memory 全程持 memory_cache._lock，
        # 且内部做 FAISS 向量编码 + 全量 meta 落盘；直接在事件循环线程执行时，若次级任务
        # （如 build_full_vector_index / 长文本写入）正持同一把锁，事件循环将同步死等 →
        # SSE 推不出去 → 页面切不动。改用 asyncio.to_thread 丢默认线程池，
        # 与 L1802 recall_memory 的既有写法保持一致（返回值未被使用，无需接住）。
        # 旧对话向量记忆已停用：上下文只使用 msg_ledger
    # 同步更新全局持久化历史，自动按配置轮数轮动（使用全局 history_context_rounds）
    from model_registry import get_slot_config as _get_slot_cfg_save
    _save_slot_cfg = _get_slot_cfg_save(int(getattr(req, "model_slot", 1) or 1)) or {}
    _save_hist_rounds = 10 ** 9  # 由压缩阈值控制_rounds"]
    # 【PERF-004 卡顿修复·方案A】原为裸同步调用:函数内部 load_global_history 读盘 +
    # json.dump 全量写盘，在事件循环线程执行会阻塞 SSE 推送与页面切换。
    # 改用 asyncio.to_thread 丢默认线程池（函数无返回值，无需接住）。
    # 旧全局历史已停用：上下文只使用 msg_ledger

    # 记忆落盘后推送"整轮真正结束"信号:前端收到memory_saved事件才熄灭能量条
    # add_memory在全部工具链完成后同步执行，是比ai_output/done更晚的业务终态；
    # 置于if块外无条件发送（即使本轮无记忆写入），对话确实结束，能量条不会卡死
    push_sse_message(req.session_id, {
        "type": "memory_saved",
        "timestamp": time.time()
    })

    # T4: 解析主控回复中的 @角色 → 自动派发（对话驱动主线 甲-2/甲-2a/Q3）
    # 旁路派发:仅当主控回复命中可用角色 mention 时触发;任何异常只打印,绝不改原返回值
    # [DISPATCH-DIAG] 临时诊断日志（定位"回复带 @角色却没派发"真因，定位后删除本段）
    _dispatched = False
    try:
        _resp_txt = str(response or "")
        # 【P2·根因修复 + R7 口径统一】派发前净化:检测与投递均改用净化版 _resp_txt_clean；
        #   目的:避免"轮次标记 + 工具调用原文 + 前几轮全文 + edit_file 可视化块"污染检测与次级对话窗口。
        #   净化规则已抽到 _clean_dispatch_text（与「按轮挑选」共用同一把尺子）。
        _resp_txt_clean = _clean_dispatch_text(_resp_txt) or _resp_txt.strip()
        print(f"[DISPATCH-DIAG] enter sid={req.session_id} resp_len={len(_resp_txt)}")
        if _resp_txt.strip():
            _pool = _orch.build_role_pool()
            print(f"[DISPATCH-DIAG] pool_len={len(_pool)} slots={[it.get('slot') for it in _pool]}")
            # 【2026-12-04】按轮挑选派发文本:只派「含【派发】任务单或行首@角色」的那一轮（从后往前取最近）。
            #   依据是内容特征而非位置:任务单可能不在最后一轮（最后一轮常是收尾话）。
            #   轮文本同样要净化后再判断，避免工具块里的 @ 被误当派发。
            #   config.dispatch.payload_mode = full 可一键回退到整段派发。
            _payload = _resp_txt_clean
            _payload_src = "full"
            try:
                _pmode = str((load_config().get("dispatch") or {}).get("payload_mode") or "round").lower()
            except Exception:
                _pmode = "round"
            _payload, _payload_src = _select_dispatch_payload(_round_texts, _resp_txt_clean, _pool, _pmode)
            print(f"[Dispatch] payload={_payload_src} len={len(_payload)}")
            # 【R7·根因修复】派发检测改用净化版（与投递口径统一）:块内@角色不再误命中；块外合法派发行净化后保留，不误伤。
            # 【B1】任务单先解析一次，派发定槽与后续校验共用（解析失败按旧逻辑，零回归）
            _card = None
            try:
                _tc = task_card
                _card = _tc.parse_card(_payload) if _tc is not None else None
            except Exception as _ce:
                print(f"[Dispatch] 任务单解析失败（按旧逻辑派发）: {_ce}")
            # 【2026-12-04 多单派发】同一轮可以写多张任务单（一人一张），分别派发。
            #   根因:旧实现只取第一个 @角色/派给 → 主控写了「审查」「调研」两张单，只派出一个。
            _multi_done = False
            _cards_all = []
            try:
                if task_card is not None:
                    _cards_all = task_card.parse_cards(_payload) or []
            except Exception as _mce:
                _cards_all = []
                print(f"[Dispatch] 多任务单解析失败（按单卡处理）: {_mce}")
            if len(_cards_all) >= 2:
                _turns_multi = int(_MAIN_TURNS_SINCE_DISPATCH.pop(req.session_id, 0) or 0)
                _seen_slots = set()
                for _ci, _cc in enumerate(_cards_all, 1):
                    _asg = str(_cc.get("assignee") or "").strip()
                    _s2 = None
                    if _asg:
                        try:
                            _s2 = _orch.match_role_slot(_pool, _asg)
                        except Exception:
                            _s2 = None
                    if _s2 is None:
                        print(f"[Dispatch] 第{_ci}张任务单未匹配到角色（派给={_asg!r}），跳过")
                        continue
                    if _s2 in _seen_slots:
                        print(f"[Dispatch] 第{_ci}张任务单角色重复(slot={_s2})，跳过")
                        continue
                    _seen_slots.add(_s2)
                    _req2 = str(_cc.get("_raw") or "") or _payload
                    try:
                        _disp2 = _orch.submit_by_mention(
                            _req2, req.session_id, forced_slot=_s2,
                            project_name=(str(_cc.get("project") or "").strip() or current_project_name), card=_cc,
                            main_turns=_turns_multi, payload_len=len(_req2))
                        print(f"[Dispatch] 多单派发 #{_ci}: slot={_s2} 角色={_asg} "
                              f"任务={(_disp2 or {}).get('task_id')} 排队={(_disp2 or {}).get('queued')}")
                        if (_disp2 or {}).get("ok"):
                            _multi_done = True
                        else:
                            _m2msg = str((_disp2 or {}).get("msg") or "未知派发错误")
                            add_operation_log("编排", f"任务派发失败: {_m2msg}", "error")
                            try:
                                if getattr(_orch, "_MAIN_INJECTOR", None):
                                    _orch._MAIN_INJECTOR(f"【派发失败】{_m2msg}", "系统")
                            except Exception as _e:
                                _exc_trace("inject_dispatch_fail", _e)
                    except Exception as _me2:
                        print(f"[Dispatch] 第{_ci}张任务单派发失败: {_me2}")
                if _multi_done:
                    try:
                        add_operation_log("编排", f"同一轮派发 {len(_seen_slots)} 个任务（多任务单）", "info")
                    except Exception as _e:
                        _exc_trace("oplog_multi_dispatch", _e)
            _slot = None if _multi_done else _orch.extract_dispatch_mentions(_payload, _pool)
            if _multi_done:
                _dispatched = True
            # 【2026-12-04】兜底定槽:正文没有行首 @角色 时，用任务单里的「派给:角色」定槽。
            #   根因:派发只依赖 @角色 一个约定，模型换行/全角/口头描述就会静默丢任务。
            #   ⚠️ 多单已派发时必须跳过本兜底，否则会按第一张单再派一次整段文本 → 同一角色收到两次。
            if _slot is None and not _multi_done and isinstance(_card, dict):
                _assignee = str(_card.get("assignee") or "").strip()
                if _assignee:
                    try:
                        _slot = _orch.match_role_slot(_pool, _assignee)
                    except Exception as _ae:
                        print(f"[Dispatch] 按『派给』字段匹配角色失败: {_ae}")
                    if _slot is not None:
                        print(f"[Dispatch] 按任务单『派给:{_assignee}』定槽 slot={_slot}")
            # 既没有 @角色 也没有「派给」，但确实写了任务单 → 留痕说明为何没派发（原先完全静默）
            if _slot is None and not _multi_done and isinstance(_card, dict):
                try:
                    add_operation_log("编排", "回复含【派发】任务单但未指定执行角色（无行首@角色、无派给字段），未派发", "warn")
                except Exception as _e:
                    _exc_trace("oplog_no_role_dispatch", _e)
                print("[Dispatch] 有任务单但无执行角色，未派发（已留痕）")
            print(f"[DISPATCH-DIAG] extract_slot={_slot} resp_head={_resp_txt_clean[:200]!r}")
            if _slot is not None:
                # 透传当前项目名，任务 meta 记录归属项目 → 次级对话按「项目 × 槽位」双维度隔离
                # 【P2·根因修复】投递净化版文本（不含轮次标记与工具调用原文块），避免次级被主控中间态污染
                if _card is None:
                    # 【B1】任务单缺失:仍按旧链路派发（不阻断），只留痕 + 计数。
                    # 【2026-12-05】先尝试自动补一张"最小任务单":从文本里识别"写入/生成 + 路径"，
                    #   生成 文件|/目录| 断言，让旧链路派发也至少有客观验收（识别不到则保持原样）。
                    _auto_card = None
                    try:
                        _auto_card = task_card.auto_card_from_text(_payload) if task_card is not None else None
                    except Exception:
                        _auto_card = None
                    if _auto_card:
                        _card = _auto_card
                        try:
                            add_operation_log("编排", f"旧链路派发已自动补最小验收：{_auto_card.get('verify')}", "info")
                        except Exception as _e:
                            _exc_trace("oplog_autofill_verify", _e)
                        print(f"[Dispatch] 旧链路派发，自动补最小验收: {_auto_card.get('verify')}")
                    else:
                        # ⚠️ 严禁在此调用 push_secondary_to_main / wake_main:
                        #   本函数运行在 uvicorn 事件循环线程，而 wake_main 是同步 httpx 自调用 /api/chat
                        #   （timeout=300），会占住事件循环导致自调用永远排不上 → 整个工作台卡死。
                        try:
                            add_operation_log("编排", f"派发缺少【派发】任务单，已按旧链路执行（slot={_slot}）", "warn")
                        except Exception as _e:
                            _exc_trace("oplog_legacy_dispatch", _e)
                        print(f"[Dispatch] 缺少任务单，按旧链路派发 slot={_slot}（仅留痕，不唤醒主控）")
                # 【B1 修正 2026-12-04】快车道只约束「流程环节」，不禁止「角色身份」:
                #   排查/小改可以派给审查或文档作为执行者（例:让审查岗回报其任务状态），
                #   之前的角色硬拦截把这类合法派发整条丢掉，属设计错误，已取消。
                elif _card.get("fast_lane") and task_card is not None:
                    try:
                        _target = next((it for it in (_pool or [])
                                        if int(it.get("slot", 0) or 0) == int(_slot)), None)
                        _persona = str((_target or {}).get("persona_name", "") or "")
                        if _persona and task_card.role_blocked_in_fast_lane(_persona):
                            add_operation_log(
                                "编排",
                                f"快车道任务派给「{_persona}」作为执行者，已放行（不转审查/文档环节）",
                                "info")
                    except Exception as _e:
                        _exc_trace("oplog_fastlane_assignee", _e)
                # 【B2】带走"派发前问了几轮"，用于确认预算度量；取完清零
                _turns_before = int(_MAIN_TURNS_SINCE_DISPATCH.pop(req.session_id, 0) or 0)
                # 【2026-12-05】跨项目派发:任务单写了「项目:xxx」就按目标项目归属，否则用当前项目
                _task_project = (str((_card or {}).get("project") or "").strip()
                                 or current_project_name)
                # 校验:目标项目必须是仓库下真实存在的目录，否则回退当前项目（避免模型写描述性文字当项目名）
                if _task_project != current_project_name:
                    try:
                        _cand = os.path.join(str(REPOSITORY_PATH or ""), _task_project)
                        if not (REPOSITORY_PATH and os.path.isdir(_cand)):
                            add_operation_log(
                                "编排",
                                f"任务单项目「{_task_project}」不是仓库下的有效目录，已回退当前项目「{current_project_name}」",
                                "warning")
                            _task_project = current_project_name
                    except Exception:
                        _task_project = current_project_name
                _disp = _orch.submit_by_mention(_payload, req.session_id, forced_slot=_slot,
                                                project_name=_task_project, card=_card,
                                                main_turns=_turns_before,
                                                payload_len=len(_payload))
                _disp_ok = bool((_disp or {}).get("ok"))
                if _disp_ok:
                    _dispatched = True
                    _req_ref = str((_card or {}).get("task_ref") or "").strip()
                    if _req_ref and not (_disp or {}).get("reused"):
                        _actual_tid = str((_disp or {}).get("task_id") or "")
                        if _actual_tid and _actual_tid != _req_ref:
                            _ref_msg = (f"任务 {_req_ref} 不存在，已按新任务创建为 {_actual_tid}；"
                                        f"请使用实际任务号。")
                        else:
                            _ref_msg = f"任务 {_req_ref} 不存在，已按新任务创建 {_actual_tid}。"
                        add_operation_log("编排", _ref_msg, "warning")
                        try:
                            if getattr(_orch, "_MAIN_INJECTOR", None):
                                _orch._MAIN_INJECTOR(f"【派发提示】{_ref_msg}", "系统")
                        except Exception as _e:
                            _exc_trace("inject_dispatch_hint", _e)
                else:
                    _disp_msg = str((_disp or {}).get("msg") or "未知派发错误")
                    add_operation_log("编排", f"任务派发失败: {_disp_msg}", "error")
                    try:
                        if getattr(_orch, "_MAIN_INJECTOR", None):
                            _orch._MAIN_INJECTOR(f"【派发失败】{_disp_msg}", "系统")
                    except Exception as _e:
                        _exc_trace("inject_dispatch_fail2", _e)
                # 【2026-12-05 B4-lite】依赖等待 / 同文件冲突 → 显式留痕（不唤醒主控，避免事件循环死锁）
                try:
                    if (_disp or {}).get("waiting"):
                        add_operation_log(
                            "编排",
                            f"任务 #{_disp.get('task_id')} 进入等待依赖：{','.join(_disp.get('deps') or [])}",
                            "info")
                    _cf = (_disp or {}).get("conflicts") or []
                    if _cf:
                        _desc = "；".join(
                            f"{c.get('my_path')} 与 #{c.get('other_task')} 的 {c.get('other_path')}"
                            for c in _cf[:3])
                        add_operation_log(
                            "编排",
                            f"⚠️ 任务 #{_disp.get('task_id')} 与运行中任务路径有交集：{_desc}",
                            "warning")
                except Exception as _e:
                    _exc_trace("oplog_path_conflict", _e)
                print(f"[DISPATCH-DIAG] submit ok={_disp.get('ok')} msg={_disp.get('msg')} task_id={_disp.get('task_id')}")
                print(f"[Dispatch] mention派发 slot={_slot} ok={_disp.get('ok')} task_id={_disp.get('task_id')} main_turns={_turns_before}")
        else:
            print(f"[DISPATCH-DIAG] empty response, skip dispatch")
    except Exception as _e:
        import traceback as _tb
        print(f"[DISPATCH-DIAG] EXCEPTION: {_e}")
        print(_tb.format_exc())
        print(f"[Dispatch] mention派发失败（已忽略，不影响对话）: {_e}")

    # 【B2】本轮没有派发 → 记一次"主控空转轮"（问问题、讨论、解释都算），派发时随任务带走
    if not _dispatched:
        try:
            if len(_MAIN_TURNS_SINCE_DISPATCH) > 200:
                _MAIN_TURNS_SINCE_DISPATCH.clear()
            _sid_key = str(req.session_id or "default")
            _MAIN_TURNS_SINCE_DISPATCH[_sid_key] = _MAIN_TURNS_SINCE_DISPATCH.get(_sid_key, 0) + 1
        except Exception as _e:
            _exc_trace("main_turns_counter", _e)

    # 【2026-12-07】对话结束冲刷 RAG 写队列（后台线程执行，不阻塞返回）
    try:
        _rag_queue.flush()
    except Exception as _e:
        _exc_trace("rag_queue_flush", _e)

    # 【2026-12-06】交互打点:记录是否派发/是否提问/是否给方案，用于验证"少请示"
    try:
        import interaction_stats as _is
        _is.record(current_project_name, req.session_id, str(response or ""), bool(_dispatched))
    except Exception as _e:
        if not isinstance(_e, ModuleNotFoundError):
            _exc_trace("opt_import", _e)

    # 新增:记录AI回复完成日志
    return {"response": response, "recalled_memory_count": len(recall_result["memory_recall"]), "session_id": req.session_id}

@app.get("/api/chat/stream/{session_id}")
async def chat_stream(session_id: str, request: Request, fast: bool = False):
    # 【FIX-SSE-DISCONNECT-001·B】request 由 FastAPI 自动注入，不进查询串，前端调用方式零影响
    """SSE流式推送AI输出通道，完全独立于推理逻辑，实现显示与推理100%解耦

    【方案A·回放提速】fast 参数（query: ?fast=1）:
      · 仅影响「建连时的历史快照回放节奏」，与实时流式完全无关（实时 chunk 不受任何影响）；
      · fast=False（默认）:保持原 18ms/条 打字机节奏；
      · fast=True（前端切回/刷新时使用）:回放 0ms 快发，整体从秒级压到毫秒级；
      · 回放的内容 / 顺序 / 条数 100% 不变，仅改下发节奏 —— 前端气泡最终形态与逐字回放完全一致。
    """
    global global_event_loop
    global _EVENT_LOOP_THREAD_ID
    import asyncio
    global_event_loop = asyncio.get_running_loop()
    _EVENT_LOOP_THREAD_ID = threading.get_ident()
    queue = asyncio.Queue()
    # 订阅池模式:同一会话可挂多个窗口队列，实现双窗实时同达（对齐 RECALL_SUBSCRIBERS 范式）
    SSE_CONNECTIONS.setdefault(session_id, set()).add(queue)
    
    async def event_generator():
        # 【新增·根因级】连接建立时，对「次级通道 sec_{slot}」一次性重放当前轮快照。
        # 根因:次级事件由编排器在后台线程主动推送（先于浏览器 EventSource 建连），
        #      旧实现在"无订阅者"时直接丢弃 → 用户必须切页回读才能看到内容。
        # 范围:仅 sec_ 前缀通道；主控 default 保持原状（它已有 syncLastOutput 快照拉取兜底，
        #      若此处也重放会造成双通道重复显示，故显式排除）。
        if session_id.startswith("sec_"):
            try:
                _snap0 = SESSION_LAST_OUTPUT.get(session_id)
                _rev = list(_snap0.get("events") or []) if _snap0 else []
                if _rev:
                    # 【回放节奏真实化·新增】先下发"回放开始"标记与总条数，
                    # 前端据此进入"回放期"（期间不做整段重建式合并，保护逐字气泡不被旧落盘内容顶掉）。
                    _begin = json.dumps({"type": "sec_replay_begin", "total": len(_rev)},
                                        ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _sse_frame(_begin)
                    # 【回放节奏真实化·重写】按事件类型分速回放（替换原"固定 5ms / 超 300 条压到 1.5s"口径）:
                    #   · ai_output_stream / ai_reasoning / think（逐字正文与思考）→ 18ms/条（≈55 字/秒，接近真人打字节奏）；
                    #   · dispatch / report / ai_output / secondary_summary（结构性节点）→ 5ms/条；
                    #   · 总时长上限 12 秒:超出按比例整体压缩，单条下限保底 2ms（长任务回放不至于久等）。
                    # 【方案A·回放提速】节奏常量按 fast 参数分支（默认保持原口径不变）:
                    #   · 默认（fast=False）:18ms/5ms 打字机节奏 + 12s 总时长上限（实时任务进行中的流式观感不受影响）；
                    #   · fast=True:正文 2ms/条 + 元事件 0ms + 1.5s 总上限 → 毫秒级铺完但不 0ms 全量灌入（SEC-HOST-002 收敛卡顿）；
                    #     配合下方循环体的"每 50 条 sleep(0) 让出事件循环"，避免一次性大量 yield 堵住 asyncio 主循环。
                    if fast:
                        _IV_TEXT = 0.002
                        _IV_META = 0.0
                        _TOTAL_CAP = 1.5
                        _IV_FLOOR = 0.0
                    else:
                        _IV_TEXT = 0.018
                        _IV_META = 0.005
                        _TOTAL_CAP = 12.0
                        _IV_FLOOR = 0.002
                    _text_kinds = ("ai_output_stream", "ai_reasoning", "think")
                    _est_total = 0.0
                    for _ev in _rev:
                        _et0 = str(_ev.get("type") or "") if isinstance(_ev, dict) else ""
                        _est_total += _IV_TEXT if _et0 in _text_kinds else _IV_META
                    _scale = (_TOTAL_CAP / _est_total) if (_est_total > _TOTAL_CAP and _est_total > 0) else 1.0
                    # 【回放期排空实时队列·新增】每回放一条前，先排空一次 queue 并暂存到 _pending_live:
                    #   避免"回放期间生成器停在 for 循环里、不消费实时队列"，
                    #   导致回放期间新到的实时 chunk 全堆在 queue、回放结束时一次性涌出（又一次整段蹦出）。
                    _pending_live = []
                    # 【方案A·回放提速】_emitted:统计已下发条数，仅 fast 模式（_iv==0）时使用——
                    #   每 50 条主动 sleep(0) 让出事件循环一次，保证毫秒级铺完的同时不阻塞心跳/取消信号处理。
                    _emitted = 0
                    for _ev in _rev:
                        try:
                            while True:
                                try:
                                    _pending_live.append(queue.get_nowait())
                                except asyncio.QueueEmpty:
                                    break
                            _et = str(_ev.get("type") or "") if isinstance(_ev, dict) else ""
                            _base = _IV_TEXT if _et in _text_kinds else _IV_META
                            _iv = max(_IV_FLOOR, _base * _scale)
                            _es = json.dumps(_ev, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                            yield _sse_frame(_es)
                            # 【方案A·回放提速】分发节奏分支:
                            #   · _iv > 0（默认 fast=False）→ 走原有单条 sleep 节奏，观感完全不变；
                            #   · _iv == 0（fast=True）→ 每 50 条 sleep(0)，避免一次性大量 yield 把
                            #     asyncio 事件循环堵住（否则心包/取消信号将无法及时处理）。
                            if _iv > 0:
                                await asyncio.sleep(_iv)
                            else:
                                _emitted += 1
                                if _emitted % 50 == 0:
                                    await asyncio.sleep(0)
                        except Exception:
                            continue
                    # 【回放期排空实时队列·新增】回放结束后，先把暂存的实时事件按原序补发，
                    #   再进入下方 while True 实时循环（既不堆积堆爆内存，也不丢事件）。
                    for _pd in _pending_live:
                        try:
                            _ps = json.dumps(_pd, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                            yield _sse_frame(_ps)
                        except Exception:
                            continue
                    # 【回放节奏真实化·新增】下发"回放结束"标记，前端据此解除保护并做一次最终对齐。
                    _end = json.dumps({"type": "sec_replay_end"}, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _sse_frame(_end)
                elif _snap0 and (_snap0.get("query") or _snap0.get("reasoning") or _snap0.get("output")):
                    # 兼容老会话（本次改动前产生的快照无 events 字段）→ 退回单条 sec_snapshot 补齐
                    _replay = {
                        "type": "sec_snapshot",
                        "query": _snap0.get("query") or "",
                        "reasoning": _snap0.get("reasoning") or "",
                        "output": _snap0.get("output") or "",
                        "done": bool(_snap0.get("done")),
                    }
                    _rs = json.dumps(_replay, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield _sse_frame(_rs)
            except Exception as _re:
                print(f"[SSE] 次级快照重放失败（已忽略，不影响实时流）: {_re}")
        try:
            while True:
                # 【FIX-SSE-DISCONNECT-001·B】主动断连检测:前端关闭/切页后立即退出，
                # 避免继续向已关闭连接 yield 触发 h11 LocalProtocolError 刷屏
                if await request.is_disconnected():
                    return
                # 等待消息或30秒超时（心跳间隔）
                get_task = asyncio.create_task(queue.get())
                done, pending = await asyncio.wait(
                    [get_task],
                    timeout=30,
                    return_when=asyncio.FIRST_COMPLETED
                )
                # 主动取消pending任务，避免残留报pending销毁错误
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                if done:
                    # 有消息推送正常发送
                    data = done.pop().result()
                    json_str = json.dumps(data, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {json_str}\n\n"
                else:
                    # 无消息发送心跳包保活
                    heartbeat = json.dumps({"type": "heartbeat", "timestamp": time.time()}).replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {heartbeat}\n\n"
        except asyncio.CancelledError:
            # 正常取消，忽略
            pass
        except Exception as e:
            # 【FIX-SSE-DISCONNECT-001·C】客户端断连的协议级异常兜底:
            # h11.LocalProtocolError / h11.ConnectionClosed 均继承自 Exception（非 ConnectionError 子类），
            # 必须按「类名 + 模块名前缀」白名单识别；循环外 except 不能用 break，return 等价安全退出。
            _ename = type(e).__name__
            _emod = type(e).__module__ or ""
            if _ename in ("LocalProtocolError", "ConnectionClosed", "ClientDisconnected", "ClientDisconnect") \
                    or _emod.startswith("h11") or _emod.startswith("uvicorn"):
                return
            # 非断连类真错误:打印上下文后上抛，绝不静默吞掉
            print(f"⚠️ SSE连接异常断开: session_id={session_id}, 错误: {str(e)}")
            raise
        finally:
            # 无论正常还是异常，都清理本连接，避免残留无效队列导致消息丢失
            # 订阅池模式:仅移除本连接队列，不影响同会话其他窗口
            _qs = SSE_CONNECTIONS.get(session_id)
            if _qs is not None:
                _qs.discard(queue)
                if not _qs:
                    SSE_CONNECTIONS.pop(session_id, None)
    
    return EventSourceResponse(event_generator(), media_type="text/event-stream")

@app.get("/api/chat/last_output/{session_id}")
async def get_last_output(session_id: str):
    """方案A:返回指定会话本轮输出的实时快照（query/reasoning/output/done），供前端切回后补齐断线期间丢弃的流式增量"""
    snap = SESSION_LAST_OUTPUT.get(session_id)
    if not snap:
        return {"code": 200, "data": None}
    return {"code": 200, "data": snap}
# ===== 会话消息持久化（方案A:重启后对话不丢，与 latest_chat_history_*.json 记忆文件完全隔离）=====
class ChatHistorySaveRequest(BaseModel):
    project: str = "default"
    messages: List[Dict[str, Any]] = []
    # 【T-1391·B】跨窗用户消息广播所需字段（老前端不传时按默认值兜底，行为与改前完全一致）:
    #   session_id       —— 对话通道名，决定广播投到哪个订阅池（主对话页恒为 "default"）
    #   last_user_msg_id —— 本次落盘中"最后一条 user 消息"的 client_msg_id，作为跨窗去重唯一键
    session_id: str = "default"
    last_user_msg_id: str = ""

    @field_validator("messages")
    @classmethod
    def _cap_messages(cls, v):
        """PERF-FIX-002 P0-A-2:兜底条数上限。
        中间件依赖 Content-Length，chunked 传输或代理改写时该头可能缺失，
        此处在对象构造阶段再兜一层，超限直接 422 拒绝，绝不进入写盘逻辑。
        """
        if v and len(v) > 400:
            raise ValueError("messages 超过 400 条上限")
        return v

def _safe_chat_history_file(project: str) -> str:
    """获取项目对应的会话消息持久化文件路径（sessions/chat_{项目}.json）"""
    safe = re.sub(r'[\\/*?:"<>|]', "_", project or "default")
    safe = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", safe) or "default"
    sessions_dir = os.path.join(BASE_DIR, "sessions")
    os.makedirs(sessions_dir, exist_ok=True)
    return os.path.join(sessions_dir, f"chat_{safe}.json")
# 会话历史写盘串行锁:本轮将写盘改为 asyncio.to_thread 后，前端 SecHost(300ms) 与各次级页(400ms)
# 会并发调用 /api/chat/history/save；而 _atomic_write_json 使用固定的 "path.tmp" 临时文件名，
# 并发写同一路径会互相踩踏（一个线程 os.replace 后另一线程仍写旧句柄）→ 可能读到半截 JSON。
# 故仅在"会话历史"这一层加专用锁串行化，_atomic_write_json 本体保持不动（它被 config 等 10+ 处复用）。
_CHAT_HISTORY_WRITE_LOCK = threading.Lock()


def _write_chat_history_file(path: str, messages, do_fsync: bool = True) -> None:
    """串行化会话历史文件写入，避免并发 to_thread 同时占用同一 .tmp 文件。

    PERF-FIX-002 P1-2:do_fsync 默认 True 保持兼容（其它调用点零改动）；
    合并写盘路径传 False —— 会话历史非关键数据，前端 localStorage 仍有副本，不值得付 fsync 代价。
    """
    with _CHAT_HISTORY_WRITE_LOCK:
        _atomic_write_json(path, messages, None, do_fsync)


# ===== PERF-FIX-002 P1-2:会话历史写盘合并（debounce 500ms）=====
# 现象:SecHost(300ms) + 8 个次级页(400ms) 共 9 路高频全量 POST，逐次落盘会占满线程池并持续挤占事件循环。
# 改为:同项目 500ms 窗口内的多次请求只保留最后一次，合并后单次落盘 → 写盘频率 9 路降为 1 路。
_HISTORY_PENDING: Dict[str, list] = {}
_HISTORY_FLUSH_TASK: Optional["asyncio.Task"] = None
_HISTORY_FLUSH_LOCK = asyncio.Lock()


async def _schedule_history_flush(project: str, messages: list) -> None:
    """登记待落盘消息；已有等待中的合并任务时直接复用，不再新建（保证窗口内只写一次）。"""
    global _HISTORY_FLUSH_TASK
    _HISTORY_PENDING[project] = messages
    if _HISTORY_FLUSH_TASK is not None and not _HISTORY_FLUSH_TASK.done():
        return
    _HISTORY_FLUSH_TASK = asyncio.create_task(_flush_history_later())


async def _flush_history_later() -> None:
    """PERF-FIX-002 收尾:改为循环消费——写盘期间新登记的请求由下一轮带走，
    避免"最后一次请求恰在写盘期间到达且此后无新请求"导致永久滞留不落盘。"""
    global _HISTORY_FLUSH_TASK
    try:
        while True:
            await asyncio.sleep(0.5)
            async with _HISTORY_FLUSH_LOCK:
                pending = dict(_HISTORY_PENDING)
                _HISTORY_PENDING.clear()
            if not pending:
                return
            for _proj, _msgs in pending.items():
                try:
                    _path = _safe_chat_history_file(_proj)
                    await asyncio.to_thread(_write_chat_history_file, _path, _msgs, False)
                except Exception as _e:
                    print(f"[history/save] 合并写盘失败(已忽略): {str(_e)[:120]}")
    finally:
        _HISTORY_FLUSH_TASK = None


# 【T-1391·B】用户消息广播去重表:project -> 最近一次已广播的 client_msg_id。
# 前端每次落盘（防抖 400ms / AI 终态 / 切项目前落盘）都会调本接口，若每次都推会放大广播量；
# 同一条用户消息只广播一次，重复调用直接跳过。
# 【T-1431】原实现每 project 只记最近 1 条 id:乱序重试（先 A→再 B→重发 A）时 A 已被 B 顶掉，A 会二次广播。
#   改为记最近 N 条（deque(maxlen=N) 自动淘汰最旧，进程长期运行不会无界增长）。
#   N=8 的理由:前端落盘由防抖 400ms/终态/切项目前落盘触发，同一 project 在短窗口内真正并发的用户消息
#   不会超过个位数，8 条足以覆盖乱序重试窗口，同时把判重集合压在常数规模（单次 in 至多 8 次比较，可忽略）。
_BROADCAST_USER_MSG_KEEP = 8
_LAST_BROADCAST_USER_MSG: Dict[str, deque] = {}


# ===== 【批4-C2·T-1424】主窗输入投递中继（写权归悬浮窗）=====
# 主窗（isFloat=false）不再直调 /api/chat，改为把用户输入投递到本端点；本端点纯转发，
# 由悬浮窗实例落盘 + 调模型 + 广播，主窗靠 user_message_saved 回读 + pending 兜底。
# 硬约束（与下方 user_message_saved 广播段同口径，逐条对齐）:
#   ① 不改 SSE_CONNECTIONS、不入回放白名单（push_sse_message 内 _stype 白名单只列既有 6 类）；
#   ② 零落盘、零模型调用、零 history/save 调用，纯转发；
#   ③ client_msg_id 必须非空（前端 pending 与悬浮窗落盘 id 一致，是幂等去重的前提）。
class RelayInputRequest(BaseModel):
    project: str = "default"
    session_id: str = "default"
    client_msg_id: str = ""
    content: str = ""
    attachments: List[Dict[str, Any]] = []


@app.post("/api/chat/relay_input")
async def relay_chat_input(req: RelayInputRequest):
    """主窗输入投递中继:经订阅池转给悬浮窗执行（本端点零写盘、零模型调用、不写 SSE_CONNECTIONS）"""
    _mid = str(req.client_msg_id or "").strip()
    if not _mid:
        return JSONResponse(status_code=400, content={"code": 400, "msg": "client_msg_id 不能为空"})
    _sid = str(req.session_id or "default")
    push_sse_message(_sid, {
        "type": "float_relay_input",
        "project_name": str(req.project or "default"),
        "session_id": _sid,
        "msg_id": _mid,
        "content": req.content,
        "attachments": req.attachments or [],
    })
    return {"code": 200}


@app.post("/api/chat/history/save")
async def save_chat_history(req: ChatHistorySaveRequest):
    """方案A:持久化前端对话消息数组（user/ai/think/task），与 origin/端口无关，重启后前端可回读

    PERF-FIX-001:原实现为 async 函数内同步 json.dump(indent=2)，会阻塞 FastAPI 单线程事件循环，
    叠加前端每 300ms 一次全量 POST 导致全局卡顿。现改为:
      1) asyncio.to_thread 丢到线程池执行，事件循环不再被阻塞；
      2) 复用 _atomic_write_json（临时文件 + fsync + os.replace）保证不写坏原文件；
      3) indent=None 紧凑格式，体积显著减小。
    路由 / 请求模型 / 返回体 / 文件路径均保持不变，读接口零影响。
    """
    import asyncio
    try:
        # PERF-FIX-002 P1-2:只登记不直接写盘，由 500ms 合并任务统一落盘；
        # 路由立即返回，事件循环与线程池均不再被高频写盘占用。
        # 请求模型 / 返回体结构 / 文件路径均保持不变，读接口零影响。
        await _schedule_history_flush(req.project, req.messages)
        # 【T-1391·B】用户消息跨窗广播（缺口②治本）:
        #   用户消息此前"只落盘、不广播"，另一窗口（主窗↔悬浮窗）收不到 → 只有发送窗口能看到。
        #   AI 消息本就经 push_sse_message 走订阅池双窗同达，此处把 user 消息补齐到同一机制。
        # 硬约束:
        #   ① 不改 SSE_CONNECTIONS、不入回放白名单（页面没开时丢包可接受，重开由 history/load 补齐）；
        #   ② 同一 client_msg_id 只广播一次（前端兜底落盘会重复调本接口，否则广播量放大）；
        #   ③ 广播体只带渲染必需字段，接收端命中同 id 直接跳过（防发送方自己的气泡被重复插入）。
        _mid = str(req.last_user_msg_id or "").strip()
        if _mid:
            _proj_key = str(req.project or "default")
            _seen_ids = _LAST_BROADCAST_USER_MSG.get(_proj_key)
            if _seen_ids is None:
                # 【T-1431】按 project 惰性建 deque，超 _BROADCAST_USER_MSG_KEEP 自动淘汰最旧
                _seen_ids = deque(maxlen=_BROADCAST_USER_MSG_KEEP)
                _LAST_BROADCAST_USER_MSG[_proj_key] = _seen_ids
            if _mid not in _seen_ids:
                _hit_msg = None
                for _m in (req.messages or []):
                    if isinstance(_m, dict) and str(_m.get("client_msg_id") or "") == _mid:
                        _hit_msg = _m
                        break
                if _hit_msg is not None:
                    # 【T-1431】记入小集合（deque 满自动淘汰最旧），后续乱序重发同 id 命中即跳过
                    _seen_ids.append(_mid)
                    _sid = str(req.session_id or "default")
                    push_sse_message(_sid, {
                        "type": "user_message_saved",
                        "project_name": _proj_key,
                        "session_id": _sid,
                        "msg_id": _mid,
                        "content": _hit_msg.get("content"),
                        "attachments": _hit_msg.get("attachments") or [],
                    })
        return {"code": 200, "msg": "ok"}
    except (OSError, IOError) as e:
        return JSONResponse(status_code=500, content={"code": 500, "msg": f"保存失败:{e}"})
    except Exception as e:  # 兜底:写盘异常不得向上抛，避免影响调用方与主流程
        print(f"[history/save] 写入异常: {e}")
        return JSONResponse(status_code=500, content={"code": 500, "msg": f"保存失败:{e}"})

@app.get("/api/chat/history/load")
async def load_chat_history(project: str = "default"):
    """方案A:读取指定项目的会话消息数组，供前端启动时回读（localStorage 为空时的兜底）"""
    try:
        path = _safe_chat_history_file(project)
        if not os.path.exists(path):
            return {"code": 200, "data": []}
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {"code": 200, "data": data if isinstance(data, list) else []}
    except (json.JSONDecodeError, OSError, IOError):
        return {"code": 200, "data": []}

# 终止对话请求模型
class ChatStopRequest(BaseModel):
    session_id: str

@app.post("/api/chat/stop")
async def stop_chat(req: ChatStopRequest):
    """强制终止指定会话的AI输出"""
    CHAT_STOP_SIGNALS.add(req.session_id)
    return {"code": 200, "msg": "已发送停止信号，AI输出将立即终止"}
# 通用聊天附件上传接口（统一支持所有文件格式，图片/文档/音频等共用）
@app.post("/api/chat/upload_file")
async def upload_chat_file(file: UploadFile = File(...)):
    """
    通用聊天附件上传接口，所有文件/图片共用
    支持格式：所有常用格式，最大20MB
    """
    # 允许的所有格式（可按需扩展，全场景覆盖）
    ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "pdf", "docx", "xlsx", "txt", "md", "mp3", "mp4", "wav", "py", "js", "html", "css", "sql", "yml", "yaml", "go", "java", "cpp", "c", "sh", "json", "zip", "rar", "7z"}
    MAX_FILE_SIZE = 20 * 1024 * 1024 # 20MB
    
    # 自动识别文件类型
    def get_file_type(ext: str) -> str:
        if ext in {"jpg", "jpeg", "png", "gif", "webp"}:
            return "image"
        elif ext in {"pdf", "docx", "xlsx", "txt", "md"}:
            return "document"
        elif ext in {"mp3", "wav", "flac"}:
            return "audio"
        elif ext in {"mp4", "mov", "avi"}:
            return "video"
        else:
            return "other"
    
    # 校验文件格式
    ext = file.filename.split(".")[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件格式，仅允许：{','.join(ALLOWED_EXTENSIONS)}")
    
    # 读取文件内容校验大小
    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过限制，最大支持20MB")
    
    # 生成UUID唯一文件名，避免冲突覆盖
    file_name = f"{uuid.uuid4().hex}.{ext}"
    file_path = os.path.join(UPLOAD_ROOT, file_name)
    
    # 保存文件到本地
    with open(file_path, "wb") as f:
        f.write(file_content)
    
    # 上传后清理超量旧文件（保留最新 100 个）
    _cleanup_upload_dir()
    
    # 返回可直接访问的静态URL+文件类型，前后端统一处理
    access_url = f"/upload/{file_name}"
    file_type = get_file_type(ext)
    return JSONResponse(content={
        "code": 200,
        "msg": "上传成功",
        "data": {
            "url": access_url,
            "file_type": file_type,
            "original_name": file.filename,
            "ext": ext,
            "size": len(file_content),
            "local_path": file_path
        }
    })
# ========================== 通用文件上传接口 ==========================
def get_real_physical_path(input_path: str) -> str:
    """
    将输入路径转换为标准化的真实物理绝对路径，兼容Windows/Mac/Linux
    统一使用/作为路径分隔符，自动解析./../等相对符号，兼容绝对路径/相对路径输入
    相对路径基准规则:优先使用当前选中项目根目录，未选中项目则使用仓库根目录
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
    if CURRENT_PROJECT["project_root"]:
        # 有选中项目:相对路径基准为当前项目根目录
        base_root = CURRENT_PROJECT["project_root"].replace("\\", "/")
    else:
        # 无选中项目:相对路径基准为仓库根目录
        base_root = REPOSITORY_PATH.replace("\\", "/")
    full_path = os.path.join(base_root, processed_path).replace("\\", "/")
    norm_path = os.path.normpath(full_path).replace("\\", "/")
    return norm_path

def get_relative_path(abs_path: str) -> str:
    """将绝对路径转换为相对于当前基准目录（当前项目根/仓库根）的相对路径，统一使用/作为分隔符，路径在基准目录外则直接返回绝对路径"""
    if not abs_path:
        return ""
    norm_abs = abs_path.replace("\\", "/")
    # 选择基准目录
    if CURRENT_PROJECT["project_root"]:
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

@app.post("/api/v1/common/upload")
async def common_upload(
    local_path: Optional[str] = Form(None),
    file_type: Optional[str] = Form("other"),
    override: Optional[bool] = Form(False)
):
    """
    通用文件上传接口，支持两种场景:
    1. 前端传文件流:传file参数
    2. 后端插件传本地路径:传local_path参数
    返回:本地路径、公网URL、文件ID、上传时间
    """
    # 参数校验:二选一必填
    if not file and not local_path:
        raise HTTPException(status_code=400, detail="参数错误:file和local_path不能同时为空")
    if file and local_path:
        raise HTTPException(status_code=400, detail="参数错误:file和local_path只能传一个")
    
    real_local_path = ""
    file_ext = ""
    file_size = 0
    original_name = ""
    
    # 场景1:前端传文件流
    if file:
        original_name = file.filename
        file_ext = original_name.split(".")[-1].lower()
        file_content = await file.read()
        file_size = len(file_content)
        # 保存到本地临时目录
        temp_file_name = f"{uuid.uuid4().hex}.{file_ext}"
        real_local_path = os.path.join(UPLOAD_ROOT, temp_file_name)
        with open(real_local_path, "wb") as f:
            f.write(file_content)
        _cleanup_upload_dir()
    # 场景2:后端插件传本地路径
    else:
        # 转换为真实物理路径
        real_local_path = get_real_physical_path(local_path)
        if not os.path.exists(real_local_path) or not os.path.isfile(real_local_path):
            raise HTTPException(status_code=404, detail=f"文件不存在:拼接后的路径为{real_local_path}")
        original_name = os.path.basename(real_local_path)
        file_ext = original_name.split(".")[-1].lower()
        file_size = os.path.getsize(real_local_path)
    
    # 加载现有映射表
    upload_map = load_upload_map()
    # 检查是否已上传过，且不覆盖的话直接返回已有URL
    if real_local_path in upload_map and not override:
        return JSONResponse(content={
            "code": 200,
            "msg": "文件已存在，返回历史上传结果",
            "data": upload_map[real_local_path]
        })
    
    # 统一上传到TOS对象存储，未配置或失败直接报错，由调用方决定是否降级到本地转码
    public_url = upload_file_to_tos(real_local_path, file_type)
    if not public_url:
        raise HTTPException(status_code=500, detail="TOS对象存储未配置或上传失败，请在系统设置中配置TOS存储桶信息")
    
    # 生成返回结果
    result = {
        "local_path": real_local_path,
        "public_url": public_url,
        "file_id": uuid.uuid4().hex,
        "upload_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "original_name": original_name,
        "file_type": file_type,
        "size": file_size
    }
    # 保存到映射表
    upload_map[real_local_path] = result
    save_upload_map(upload_map)
    
    # 记录操作日志
    add_operation_log("文件上传", f"✅ 上传文件成功:{original_name}，公网URL:{public_url}")
    
    return JSONResponse(content={
        "code": 200,
        "msg": "上传成功",
        "data": result
    })

@app.get("/api/file/change/sse")
async def file_change_sse(request: Request):
    """文件变动SSE推送接口，前端监听实现自动刷新"""
    # 【FIX-SSE-DISCONNECT-001·B】request 由 FastAPI 自动注入，前端调用方式零影响
    import asyncio
    queue = asyncio.Queue()
    FILE_CHANGE_CONNECTIONS.add(queue)
    
    async def event_generator():
        try:
            while True:
                # 【FIX-SSE-DISCONNECT-001·B】主动断连检测，前端断开立即退出
                if await request.is_disconnected():
                    return
                try:
                    # 【FIX-SSE-DISCONNECT-001·B】15 秒无文件变动即下发心跳，避免长空闲被判死连接
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    # 心跳超时:下发心跳包后 continue（严禁 break，否则该接口 15 秒必断）
                    yield 'data: {"type": "heartbeat"}\n\n'
                    continue
                json_str = json.dumps(data, ensure_ascii=False).replace('\n', '\\n').replace('\r', '\\r')
                yield f"data: {json_str}\n\n"
        except asyncio.CancelledError:
            # 正常取消，忽略
            pass
        except Exception as e:
            # 【FIX-SSE-DISCONNECT-001·C】客户端断连的协议级异常兜底（类名/模块名白名单）
            _ename = type(e).__name__
            _emod = type(e).__module__ or ""
            if _ename in ("LocalProtocolError", "ConnectionClosed", "ClientDisconnected", "ClientDisconnect") \
                    or _emod.startswith("h11") or _emod.startswith("uvicorn"):
                return
            # 非断连类真错误:打印上下文后上抛，绝不静默吞掉
            print(f"⚠️ 文件变动SSE连接异常断开，错误: {str(e)}")
            raise
        finally:
            # 无论正常还是异常，都清理连接，避免残留无效队列导致内存泄漏
            if queue in FILE_CHANGE_CONNECTIONS:
                FILE_CHANGE_CONNECTIONS.remove(queue)
    
    return EventSourceResponse(event_generator(), media_type="text/event-stream")
# ========================== 异步任务接口 ==========================
@app.post("/api/task/submit")
async def submit_task(req: TaskSubmitRequest, session_id: str = "default"):
    """提交异步任务，立刻返回task_id，不阻塞"""
    global TASK_ID_COUNTER, TASK_STORAGE
    task_id = str(TASK_ID_COUNTER)
    TASK_ID_COUNTER += 1
    # 初始化任务
    TASK_STORAGE[task_id] = {
        "task_id": task_id,
        "task_type": req.task_type,
        "status": TASK_STATUS_PENDING,
        "progress": "🔄 任务排队中...",
        "result": None,
        "create_time": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    # 异步执行任务
    def run_task():
        try:
            TASK_STORAGE[task_id]["status"] = TASK_STATUS_RUNNING
            if req.task_type == "chat":
                # 执行聊天任务
                TASK_STORAGE[task_id]["progress"] = "🔄 正在处理对话请求..."
                # 直接在子线程中创建新的事件循环运行chat协程，彻底解决TestClient导致的跨事件循环SSE消息丢失问题
                import asyncio
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    chat_req = ChatRequest(
                        query=req.params.get("query", ""),
                        system_prompt=req.params.get("system_prompt", ""),
                        session_id=session_id,
                        attachments=req.params.get("attachments", [])
                    )
                    chat_result = loop.run_until_complete(chat(chat_req))
                    TASK_STORAGE[task_id]["result"] = chat_result
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_SUCCESS
                    TASK_STORAGE[task_id]["progress"] = "✅ 任务执行完成"
                except Exception as e:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 任务失败:{str(e)}"
                finally:
                    loop.close()
            elif req.task_type == "read_file":
                # 读取文件工具
                TASK_STORAGE[task_id]["progress"] = "🔄 正在读取文件..."
                file_name = req.params.get("file_name", "")
                if not file_name:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name参数"
                    return
                file_path = safe_repo_path(file_name, operation="read", must_exist=True)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    TASK_STORAGE[task_id]["result"] = {"file_name": file_name, "content": content}
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_SUCCESS
                    TASK_STORAGE[task_id]["progress"] = f"✅ 读取{file_name}成功，共{len(content)}字符"
                except FileNotFoundError:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 读取失败：文件{file_name}不存在"
                except UnicodeDecodeError:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 读取失败：文件{file_name}编码不支持，请转为UTF-8编码"
                except Exception as e:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 读取{file_name}失败：{str(e)}"
            elif req.task_type == "write_file":
                # 写入/修改文件工具
                TASK_STORAGE[task_id]["progress"] = "🔄 正在写入文件..."
                file_name = req.params.get("file_name", "")
                content = req.params.get("content", "")
                append = req.params.get("append", False)
                if not file_name or content is None:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name或content参数"
                    return
                file_path = safe_repo_path(file_name, operation="write")
                try:
                    mode = "a" if append else "w"
                    with open(file_path, mode, encoding="utf-8") as f:
                        f.write(content)
                    TASK_STORAGE[task_id]["result"] = {"file_name": file_name, "write_len": len(content), "append": append}
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_SUCCESS
                    TASK_STORAGE[task_id]["progress"] = f"✅ {'追加写入' if append else '写入'} {file_name}成功，共写入{len(content)}字符"
                except PermissionError:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 写入失败：没有{file_name}的写入权限"
                except Exception as e:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 写入{file_name}失败：{str(e)}"
            elif req.task_type == "delete_file":
                # 删除文件工具
                TASK_STORAGE[task_id]["progress"] = "🔄 正在删除文件..."
                file_name = req.params.get("file_name", "")
                if not file_name:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = "❌ 参数错误：缺少file_name参数"
                    return
                file_path = safe_repo_path(file_name, operation="write", must_exist=True)
                try:
                    os.remove(file_path)
                    TASK_STORAGE[task_id]["result"] = {"file_name": file_name}
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_SUCCESS
                    TASK_STORAGE[task_id]["progress"] = f"✅ 删除{file_name}成功"
                except FileNotFoundError:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 删除失败：文件{file_name}不存在"
                except PermissionError:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 删除失败：没有{file_name}的删除权限"
                except Exception as e:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 删除{file_name}失败：{str(e)}"
            elif req.task_type == "run_command":
                # 执行终端命令工具
                TASK_STORAGE[task_id]["progress"] = "🔄 正在执行终端命令..."
                command = req.params.get("command", "")
                timeout = req.params.get("timeout", 30)
                # 安全审核修复:command必须是非空字符串，杜绝数组/对象等异常类型透传
                if not command or not isinstance(command, str) or not command.strip():
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = "❌ 参数错误:缺少command参数或参数类型非法"
                    return
                command = command.strip()
                # 安全审核修复:与对话链路exec_cmd同一防护标准——段首危险程序名匹配
                # 【2026-10-12 调整】按用户要求取消 & 命令拼接拦截，仅保留危险程序段首匹配保护。
                _lower_cmd = command.lower()
                if _contains_dangerous_command(command):
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = "❌ 禁止执行危险命令，仅允许执行查询类命令"
                    add_operation_log("AI执行命令", f"网页异步任务拦截危险命令:{command}", "error")
                    return
                # 安全审核修复:timeout整数归一+钳制到1~1800秒（上限与后台任务硬超时一致），非法值回退30秒
                try:
                    timeout = int(timeout)
                except (TypeError, ValueError):
                    timeout = 30
                timeout = max(1, min(timeout, 1800))
                try:
                    # P0阶段:网页异步任务同款缺陷一并修复，改走进程树执行器，超时递归终止整树
                    _web_task_id = "webtask_%s_%06d" % (time.strftime("%Y%m%d%H%M%S"),
                                                        int.from_bytes(os.urandom(3), "big") % 1000000)
                    _handle = command_runner.start_command(command, cwd=None, task_id=_web_task_id)
                    _wait_r = command_runner.wait_or_promote(_handle, timeout)
                    if not _wait_r.get("finished"):
                        command_runner.terminate_tree(_handle)
                        TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                        TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行超时（超过{timeout}秒），系统已递归终止整棵进程树"
                        TASK_STORAGE[task_id]["result"] = {"command": command, "output": _wait_r.get("tail", ""), "returncode": None}
                    else:
                        output = command_runner.read_tail(_handle, lines=100000)
                        rc = _wait_r.get("returncode")
                        TASK_STORAGE[task_id]["result"] = {"command": command, "output": output, "returncode": rc}
                        if rc == 0:
                            TASK_STORAGE[task_id]["status"] = TASK_STATUS_SUCCESS
                            TASK_STORAGE[task_id]["progress"] = f"✅ 命令执行成功，返回{len(output)}字符输出"
                        else:
                            TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                            TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行失败，返回码:{rc}，错误信息:{output[:200]}"
                except Exception as e:
                    TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                    TASK_STORAGE[task_id]["progress"] = f"❌ 命令执行失败：{str(e)}"
            # 未知任务类型
            else:
                TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
                TASK_STORAGE[task_id]["progress"] = f"❌ 不支持的任务类型：{req.task_type}"
        except Exception as e:
            TASK_STORAGE[task_id]["status"] = TASK_STATUS_FAILED
            TASK_STORAGE[task_id]["progress"] = f"❌ 任务执行异常：{str(e)}"
    threading.Thread(target=run_task, daemon=True).start()
    return {"code": 200, "task_id": task_id, "msg": "任务已提交"}

@app.get("/api/task/detail")
async def api_task_detail(task_id: str):
    """任务详情：meta + 任务文档摘要（供右侧抽屉展示）"""
    try:
        tid = str(task_id or "").strip()
        if not tid:
            return {"ok": False, "summary": "缺少 task_id"}
        import orchestrator as orch
        meta = orch.get_task(tid) or {}
        import base_tools as _bt
        raw = _bt.task_read(tid, "8")
        try:
            import json as _json
            doc = _json.loads(raw)
        except Exception:
            doc = {"ok": False, "summary": str(raw)[:200]}
        card = meta.get("card") or {}
        if not card:
            # 详情兜底：需求原文里可能内嵌【派发】任务单，尝试再解析一次
            try:
                import task_card as _tc
                _parsed = _tc.parse_card(str(meta.get("requirement") or ""))
                if _parsed:
                    card = _parsed
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
        if not (doc.get("ok") and (doc.get("goal") or doc.get("done_when"))):
            # 文档缺失/为空时，回读任务单或需求原文，保证详情不空白
            doc = {
                "ok": True,
                "goal": card.get("goal") or str(meta.get("requirement") or "")[:200],
                "done_when": card.get("verify") or "",
                "scope": card.get("scope") or "",
                "recent": [],
                "fallback": True,
            }
        return {"ok": True, "task_id": tid, "meta": {
            "state_name": meta.get("state_name", ""),
            "project_name": meta.get("project_name", ""),
            "doc_state": meta.get("doc_state", ""),
            "archived_path": meta.get("archived_path", ""),
            "created_at": meta.get("created_at"),
            "card": card,
        }, "doc": doc}
    except Exception as e:
        return {"ok": False, "summary": f"读取任务详情失败：{e}"}


@app.post("/api/task/close")
async def api_task_close(payload: dict):
    """用户显式确认完成：只做归档+改状态，不写主线（主线由 doc_commit 负责）。"""
    try:
        task_id = str(payload.get("task_id") or "").strip()
        if not task_id:
            return {"ok": False, "summary": "缺少 task_id"}
        # 已归档的任务再次确认 → 直接返回，不重复归档、不重复唤醒
        try:
            import orchestrator as _orch_dup
            _t_dup = _orch_dup.get_task(task_id)
            if _t_dup and str(_t_dup.get("doc_state") or "") == "已完成":
                return {"ok": True, "task_id": task_id,
                        "archived": str(_t_dup.get("archived_path") or ""),
                        "already": True,
                        "summary": "该任务已归档，无需重复确认"}
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _exc_trace("opt_import", _e)
        import base_tools as _bt
        try:
            import mainline_ensure as _me1
            _ml_created = _me1.ensure_mainline()
        except Exception:
            _ml_created = False
        raw = await asyncio.to_thread(_bt.task_close, task_id)
        # task_close 对"文档不存在"返回的是纯文本 → 先自愈，再谈解析
        if "任务不存在" in str(raw):
            try:
                import orchestrator as _orch0
                if _orch0.get_task(task_id):
                    _orch0.advance(task_id, _orch0.STATE_CLOSED,
                                   note="任务文档缺失，清理待确认状态",
                                   doc_state="已完成", archived_path="")
                    return {"ok": True, "task_id": task_id, "archived": "",
                            "summary": "任务文档已不存在，已清理待确认状态"}
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
            return {"ok": False, "summary": str(raw)[:200]}
        try:
            import json as _json
            res = _json.loads(raw)
        except Exception:
            return {"ok": False, "summary": str(raw)[:200]}
        # 任务文档已被清理但 meta 仍停在待确认：直接自愈，避免用户看到"任务不存在"
        if not res.get("ok") and "任务不存在" in str(res.get("summary") or ""):
            try:
                import orchestrator as _orch
                _m = _orch.get_task(task_id)
                if _m:
                    _orch.advance(task_id, _orch.STATE_CLOSED, note="任务文档缺失，清理待确认状态",
                                  doc_state="已完成", archived_path="")
                    return {"ok": True, "task_id": task_id, "archived": "",
                            "summary": "任务文档已不存在，已清理待确认状态"}
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
        if res.get("ok"):
            try:
                import orchestrator as _orch
                _meta_tc = _orch.get_task(task_id) or {}
                _proj_tc = str(_meta_tc.get("project_name") or "default")
                _orch.advance(task_id, _orch.STATE_CLOSED, note="用户确认收口",
                              doc_state="已完成", archived_path=res.get("archived", ""),
                              verify_passed=(res.get("verify") or {}).get("passed"),
                              verify_total=(res.get("verify") or {}).get("total"))
                # 系统通知：主控下一轮会看到（不唤醒模型、不额外消耗调用）
                try:
                    import system_notice as _sn_tc
                    _ml_note = ""
                    if _ml_created or res.get("mainline_created"):
                        _ml_note = "；系统已创建项目主线骨架，请补全目标/阶段/任务/关键决策/文件索引"
                    _sn_tc.push(_proj_tc,
                                f"任务 {task_id} 已由用户确认完成并归档：{res.get('archived', '')}；"
                                f"请在项目主线用 mainline_edit 写一行留痕（目标/结果/归档路径），不要写过程。{_ml_note}")
                    # 唤醒主控：把任务信息发给它，让它立刻写主线留痕
                    try:
                        _card_tc = _meta_tc.get("card") or {}
                        _goal_tc = str(_card_tc.get("goal") or "")[:80]
                        _body_tc = (f"任务 {task_id} 已归档。请在项目主线用 mainline_edit 写一行："
                                    f"{task_id} | {_goal_tc} | 已完成 | {res.get('archived', '')}；"
                                    f"不要写过程，不要新开任务。{_ml_note}@主控")
                        _woke = False
                        try:
                            _woke = _orch.wake_main_with_task(_body_tc, "系统", task_id)
                        except Exception as _wake_e:
                            print(f"[task_close] 直接唤醒异常: {_wake_e}")
                        if not _woke:
                            _orch.push_secondary_to_main("default", "系统", _body_tc, task_id, 0)
                    except Exception as _wk_e:
                        print(f"[task_close] 唤醒主控写主线失败: {_wk_e}")
                except Exception as _e:
                    if not isinstance(_e, ModuleNotFoundError):
                        _exc_trace("opt_import", _e)
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
        if _ml_created:
            res["mainline_created"] = True
        return res
    except Exception as e:
        return {"ok": False, "summary": f"收口失败：{e}"}


@app.get("/api/task/status")
async def get_task_status(task_id: str):
    """查询异步任务进度和结果"""
    global TASK_STORAGE
    if task_id not in TASK_STORAGE:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"code": 200, "data": TASK_STORAGE[task_id]}

# ==================== 阶段4 任务编排器接口（任务状态记录 + 异常兜底）====================
# 注意:与上方旧「工具任务」(/api/task/*) 路径严格分离,互不覆盖

class OrchestratorSubmitRequest(BaseModel):
    requirement: str  # 开发需求描述
    session_id: str = "default"


@app.post("/api/orch/submit")
async def orch_submit(req: OrchestratorSubmitRequest):
    """提交编排任务:建任务 + 异步派发（主控→开发→审查→裁决），立即返回 task_id（不阻塞）"""
    try:
        import orchestrator as orch
        result = orch.submit_task(req.requirement, req.session_id)
        if not result.get("ok"):
            add_operation_log("任务编排", f"❌ 提交失败:{result.get('msg')}", "error")
            return {"code": 400, "msg": result.get("msg", "提交失败"), "data": None}
        add_operation_log("任务编排", f"✅ 提交任务 #{result.get('task_id')}")
        return {"code": 200, "msg": "任务已提交", "data": result}
    except Exception as e:
        add_operation_log("任务编排", f"❌ 提交异常:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"任务编排提交失败: {str(e)}")


@app.get("/api/orch/query")
async def orch_query(task_id: str):
    """查询编排任务:meta 快照（state/history）+ 开发/审查次级会话全文"""
    try:
        import orchestrator as orch
        result = orch.query_task(task_id)
        if not result.get("ok"):
            raise HTTPException(status_code=404, detail=result.get("msg", "任务不存在"))
        return {"code": 200, "msg": "ok", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务查询失败: {str(e)}")


@app.get("/api/orch/list")
async def orch_list(session_id: str = "default", project_name: str = ""):
    """列出指定会话下的编排任务；project_name 非空时按项目过滤"""
    try:
        import orchestrator as orch
        pn = str(project_name or "").strip() or None
        return {"code": 200, "msg": "ok", "data": orch.list_tasks(session_id, pn)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务列表失败: {str(e)}")


@app.post("/api/orch/abort")
async def orch_abort(req: Request):
    """中止编排任务；body: {task_id}"""
    try:
        data = await req.json()
        task_id = (data.get("task_id") or "").strip()
        if not task_id:
            raise HTTPException(status_code=400, detail="缺少 task_id")
        import orchestrator as orch
        result = orch.abort_task(task_id)
        if not result.get("ok"):
            return {"code": 400, "msg": result.get("msg", "中止失败"), "data": None}
        add_operation_log("任务编排", f"🛑 用户中止任务 #{task_id}")
        return {"code": 200, "msg": "任务已中止", "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"编排任务中止失败: {str(e)}")


@app.get("/api/orch/metrics")
async def orch_metrics_api(limit: int = 0):
    """编排度量聚合（任务数/中止率/验收/重试/载荷），供日志页看板与外部报表使用。

    limit=0 表示全部历史；limit>0 只看最近 N 条。
    """
    try:
        import orch_metrics as _om
        return {"code": 200, "msg": "ok", "data": _om.summary(int(limit or 0))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"度量聚合失败: {str(e)}")



# 【HEALTH-001】只读健康检查 / 版本端点：排障不用翻日志
# 约束：绝不返回任何配置值（config.json 含用户私有数据），只给键数/加载状态；不返回 api_key/token 类字段
_APP_START_TIME = time.time()


def _cfg_summary_readonly() -> dict:
    """只读统计 config.json 与 _default_config 的键数差异（不写文件、不改内存配置）。"""
    info = {"exists": False, "loaded": False, "key_count": 0,
            "default_key_count": 0, "missing_count": 0, "extra_count": 0,
            "matches_default": False}
    try:
        _default_keys = set(_default_config().keys())
        info["default_key_count"] = len(_default_keys)
    except Exception as _e:
        print(f"[Health] 读取 default_config 失败: {_e}")
        _default_keys = set()
    if not os.path.exists(CONFIG_PATH):
        return info
    info["exists"] = True
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as _f:
            _user = json.load(_f)
        if not isinstance(_user, dict):
            return info
        _user_keys = set(_user.keys())
        info["loaded"] = True
        info["key_count"] = len(_user_keys)
        info["missing_count"] = len(_default_keys - _user_keys)
        info["extra_count"] = len(_user_keys - _default_keys)
        info["matches_default"] = (_user_keys == _default_keys)
    except Exception as _e:
        print(f"[Health] 只读统计 config.json 失败: {_e}")
    return info


@app.get("/api/health")
async def api_health():
    """【HEALTH-001】只读健康检查：版本、运行时长、配置摘要（仅键数/加载状态）、插件/工具计数。"""
    data = {
        "status": "ok",
        "version": str(getattr(app, "version", "") or ""),
        "uptime_seconds": int(max(0.0, time.time() - _APP_START_TIME)),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_APP_START_TIME)),
        "config": _cfg_summary_readonly(),
        "plugins": {"installed": 0, "enabled": 0},
        "tools": {"builtin": 0, "merged": 0},
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform,
                    "frozen": bool(getattr(sys, "frozen", False))},
        "threads": threading.active_count(),
    }
    try:
        import tool_template_manager as _ttm_mod
        _tm = getattr(_ttm_mod, "tool_template_manager", None)
        if _tm is not None:
            data["plugins"] = {
                "installed": len(getattr(_tm, "_plugin_templates", {}) or {}),
                "enabled": len(getattr(_tm, "_enabled_plugins", set()) or set()),
            }
    except Exception as _e:
        print(f"[Health] 统计插件数失败: {_e}")
    try:
        import tool_registry as _trh
        data["tools"]["builtin"] = len(getattr(_trh, "TOOLS", {}) or {})
    except Exception as _e:
        print(f"[Health] 统计内置工具数失败: {_e}")
    try:
        import tool_template_manager as _ttm2
        data["tools"]["merged"] = len(_ttm2.tool_template_manager.get_merged_tool_list() or [])
    except Exception as _e:
        print(f"[Health] 统计合并工具数失败: {_e}")
    return {"code": 200, "msg": "ok", "data": data}


@app.get("/api/version")
async def api_version():
    """【HEALTH-001】只读版本信息。
    版本号统一取 FastAPI 实例的 version（app = FastAPI(version=...)），与 /docs 同源，
    避免再维护一份常量导致两处版本号漂移。"""
    return {"code": 200, "msg": "ok", "data": {
        "version": str(getattr(app, "version", "") or ""),
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "frozen": bool(getattr(sys, "frozen", False)),
        "uptime_seconds": int(max(0.0, time.time() - _APP_START_TIME)),
    }}


@app.get("/api/diag/threads")
async def diag_threads():
    """诊断用:输出所有线程的调用栈（排查"任务卡住不动"）。"""
    try:
        import sys as _sys, traceback as _tb, threading as _th
        frames = _sys._current_frames()
        out = []
        for t in _th.enumerate():
            fr = frames.get(t.ident)
            stack = "".join(_tb.format_stack(fr, limit=8)) if fr else ""
            out.append({"thread": t.name, "daemon": t.daemon,
                        "stack": stack[-3000:]})
        return {"code": 200, "msg": "ok", "data": out}
    except Exception as e:
        return {"code": 500, "msg": f"线程栈获取失败:{e}", "data": None}


@app.post("/api/orch/stats/reset")
async def reset_orch_stats():
    """清空统计看板数据（备份后清空，便于测试观察）。"""
    try:
        import stats_reset as _sr
        done = _sr.reset()
        add_operation_log("统计", "已清空统计看板数据:" + ",".join(done), "info")
        return {"code": 200, "msg": f"已清空 {len(done)} 个统计文件", "data": done}
    except Exception as e:
        return {"code": 500, "msg": f"清空失败:{e}", "data": None}


@app.post("/api/ctx/compact")
async def manual_compact(project: str = "", session: str = "default", slot: int = 1):
    """手动触发压缩:按当前轮数的一半压缩（测试用）。"""
    try:
        import context_compactor as _cc
        import msg_ledger as _ml
        proj = project or (CURRENT_PROJECT or {}).get("project_name") or ""
        if not proj:
            return {"code": 400, "msg": "未指定项目", "data": None}
        msgs = _ml.load(proj, session)
        rounds_now = _cc.count_rounds(msgs)
        if rounds_now < 2:
            return {"code": 400, "msg": f"轮数不足（{rounds_now}），无法压缩", "data": None}
        comp, keep = _cc.plan_half(rounds_now)
        chunk, rest = _cc.split_first_rounds(msgs, comp)
        old = _cc.load_digest(proj, session)
        dig = _cc.summarize(int(slot), old, _cc.messages_to_text(chunk), 10000)
        _cc.save_digest(proj, session, dig, comp)
        _ml.save(proj, session, rest, max_chars=10 ** 9)
        _pruned = _prune_memory_file(proj, keep)
        print(f"[Compactor] 手动压缩：{rounds_now} 轮 → 压 {comp} 留 {keep}，摘要 {len(dig)} 字，记忆文件 {_pruned} 条")
        return {"code": 200, "msg": "已压缩",
                "data": {"rounds": rounds_now, "compressed": comp, "kept": keep, "summary_len": len(dig)}}
    except Exception as e:
        return {"code": 500, "msg": f"压缩失败:{e}", "data": None}


@app.post("/api/ctx/compact_sub")
async def manual_compact_sub(project: str = "", slot: int = 2):
    """手动触发次级历史压缩（测试用）:按当前条数的一半压缩。"""
    try:
        import context_compactor as _cc
        import orchestrator as _om
        proj = project or (CURRENT_PROJECT or {}).get("project_name") or ""
        if not proj:
            return {"code": 400, "msg": "未指定项目", "data": None}
        if int(slot) <= 0:
            return {"code": 400, "msg": "slot 无效", "data": None}
        msgs = _om._load_secondary_history(int(slot), proj)
        n = len(msgs)
        if n < 2:
            return {"code": 400, "msg": f"次级历史不足（{n} 条）", "data": None}
        comp, keep = _cc.plan_half(n)
        if comp <= 0:
            return {"code": 400, "msg": "无可压缩条目", "data": None}
        old = _om._load_secondary_digest(int(slot), proj)
        chunk_text = "\n".join(str(m.get("content") or "") for m in msgs[:comp])
        dig = _cc.summarize(int(slot), old, chunk_text, 5000)
        rest = msgs[comp:]
        _om._save_secondary_state(int(slot), proj, rest, dig)
        print(f"[Compactor] 手动次级压缩：槽位{slot} {n} 条 → 压 {comp} 留 {keep}，摘要 {len(dig)} 字")
        return {"code": 200, "msg": "已压缩",
                "data": {"slot": int(slot), "items": n, "compressed": comp,
                         "kept": keep, "summary_len": len(dig)}}
    except Exception as e:
        return {"code": 500, "msg": f"压缩失败:{e}", "data": None}


@app.get("/api/orch/interactions")
async def get_interactions(project: str = ""):
    """主控交互统计:派发率/提问率/方案率（验证"少请示"）。"""
    try:
        import interaction_stats as _is
        return {"code": 200, "msg": "ok", "data": _is.summary(project)}
    except Exception as e:
        return {"code": 500, "msg": f"交互统计获取失败:{e}", "data": None}


@app.get("/api/orch/usage")
async def orch_usage():
    """模型用量与缓存命中看板数据（真实 usage 优先，次级为估算）。"""
    try:
        import usage_stats as _us
        data = _us.summary()
        # 【2026-12-05】渠道不返回缓存字段时，用前缀诊断的 LCP 估算兜底（标注 source=est）
        try:
            import cache_diag as _cd
            est = _cd.estimate_by_slot()
        except Exception:
            est = {}
        for d in data.get("slots", []):
            if not d.get("cache_hit_tokens") and not d.get("cache_miss_tokens"):
                e = est.get(int(d.get("slot") or 0))
                if e and e.get("hit_rate") is not None:
                    d["cache_hit_rate"] = e["hit_rate"]
                    d["cache_hit_source"] = "est"
        return {"code": 200, "msg": "ok", "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"用量聚合失败: {str(e)}")


@app.get("/api/orch/running")
async def orch_running():
    """正在执行 + 排队中的任务快照（派单窗轮询用，不依赖 SSE 信号）"""
    try:
        import orchestrator as orch
        return {"code": 200, "msg": "ok", "data": orch.running_tasks(),
                "meta": {"max_concurrency": orch._max_concurrency()}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"运行任务查询失败: {str(e)}")


@app.get("/api/orch/roles")
async def orch_roles():
    """当前可用角色池快照（槽位 / 人设 / 连通状态），供前端展示当前可接活儿的角色"""
    try:
        import orchestrator as orch
        return {"code": 200, "msg": "ok", "data": orch.get_role_pool_brief()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"角色池查询失败: {str(e)}")


@app.get("/api/orch/secondary_history")
async def orch_secondary_history(session_id: str = "default", slot: int = 0, project_name: str = ""):
    """次级对话页历史回读（方案A/B-1）:按会话+槽位筛选次级会话（dev/review）历史消息，补齐 SSE 无回溯缺口

    - project_name（新增,可选）:非空时按项目维度再多筛一层，实现「项目 × 槽位」双维度隔离；
      不传 → 保持原行为（旧调用零回归）。
    """
    try:
        import orchestrator as orch
        return {"code": 200, "msg": "ok", "data": orch.get_secondary_history(session_id, slot, project_name)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"次级会话历史回读失败: {str(e)}")
# ==================== P1 后台任务 HTTP 接口（供 P2 任务卡片/前端查询，核心对话链路不依赖）====================

@app.get("/api/bg_task/list")
async def bg_task_list(session_id: str = "default"):
    """列出指定会话的全部后台任务（不含进程句柄），按开始时间升序"""
    items = background_task_manager.background_task_manager.list_session(session_id)
    return {"code": 200, "data": items}


@app.post("/api/bg_task/cancel")
async def bg_task_cancel(req: Request):
    """手动取消后台任务（递归终止整棵进程树）；body: {session_id, task_id}"""
    data = await req.json()
    session_id = (data.get("session_id") or "default").strip() or "default"
    task_id = (data.get("task_id") or "").strip()
    if not task_id:
        raise HTTPException(status_code=400, detail="缺少 task_id")
    snap = background_task_manager.background_task_manager.cancel(task_id, session_id)
    if not snap:
        raise HTTPException(status_code=404, detail="未找到属于当前会话的后台任务")
    add_operation_log("AI执行命令", f"🛑 用户手动终止后台任务[{task_id}]")
    return {"code": 200, "data": snap, "msg": "任务已递归终止"}


@app.get("/api/bg_task/logs")
async def bg_task_logs(task_id: str, session_id: str = "default", lines: int = 200):
    """读取后台任务日志尾部（会话隔离，只能读本会话任务）"""
    tail = background_task_manager.background_task_manager.read_logs(task_id, session_id, lines)
    if tail is None:
        raise HTTPException(status_code=404, detail="未找到属于当前会话的后台任务")
    return {"code": 200, "data": {"task_id": task_id, "tail": tail}}


# 修复OpenAI兼容接口逻辑（去掉不存在的chat_handler依赖）
@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    """兼容OpenAI标准对话接口，支持流式输出"""
    try:
        # 直接调用主服务的LLM实例处理请求
        messages = [m.dict() for m in request.messages]
        output = llm.create_chat_completion(
            messages=messages,
            temperature=request.temperature,
            top_p=request.top_p,
            stream=request.stream
        )
        return output
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ========================== 内部管理接口 ==========================
# -------------------------- 文件操作接口 --------------------------
@app.get("/api/file/list")
async def get_file_list(path: str = ""):
    """获取仓库目录结构"""
    # 【SEC-02】path 为空 = 仓库根；其余必须落在仓库内（防止 .. 列举系统目录）
    target_path = (safe_repo_path(path, operation="read", must_exist=True)
                   if str(path or "").strip() else os.path.realpath(REPOSITORY_PATH))
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="路径不存在")
    if not os.path.isdir(target_path):
        raise HTTPException(status_code=400, detail="路径不是文件夹")
    
    file_list = []
    for item in os.listdir(target_path):
        item_path = os.path.join(target_path, item)
        is_dir = os.path.isdir(item_path)
        stat = os.stat(item_path)
        # 文件树"只标记不过滤":被隔离条目照常返回，前端淡显+标注"已隔离"，
        # 保证用户仍可右键解除隔离（若此处直接隐藏会形成"无法解除"的死锁）
        file_list.append({
            "name": item,
            "path": os.path.relpath(item_path, REPOSITORY_PATH).replace("\\", "/"),
            "is_dir": is_dir,
            "size": stat.st_size if not is_dir else 0,
            "modify_time": stat.st_mtime,
            "is_isolated": file_filter_config.is_isolated_path(item_path)
        })
    sorted_list = sorted(file_list, key=lambda x: (-x["is_dir"], x["name"]))
    # 自动建议:条目数超过阈值时提示"建议隔离"（阈值统一来自 isolation_config.json，前端不硬编码）
    _iso_cfg = isolation_manager.list_paths()
    return {
        "code": 200,
        "data": sorted_list,
        "suggest_threshold": _iso_cfg.get("suggest_threshold", 300),
        "suggest_isolation": isolation_manager.check_suggest(len(sorted_list))
    }


class IsolationPathReq(BaseModel):
    """项目信息隔离接口请求体:统一承载单条路径"""
    path: str = ""


def _trigger_manual_resync(trigger_path: str = ""):
    """隔离清单变更后立即触发一次当前项目手册同步

    作用:让手册第二/三章中"已被隔离路径"的原有条目在本次变更后立刻消失，
    而不是等到下一次文件事件才消失（无内容变化时内部短路，不会产生冗余写盘）。
    参数 trigger_path:被隔离/解除隔离的相对路径，用于反推目标项目根定位手册；
    为空时回退到当前选中项目，保证既有无参调用点行为不变。
    """
    try:
        manual_file = ""
        project_root = ""
        # 优先:从被隔离路径反推项目根定位手册（与 /api/file/write 同款反推逻辑，不依赖 CURRENT_PROJECT）
        if trigger_path:
            candidate = os.path.normpath(os.path.join(REPOSITORY_PATH, trigger_path))
            current_dir = candidate if os.path.isdir(candidate) else os.path.dirname(candidate)
            repo_root = os.path.normpath(REPOSITORY_PATH)
            while current_dir.startswith(repo_root):
                manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                if manual_files:
                    project_root = current_dir
                    manual_file = manual_files[0]
                    break
                parent_dir = os.path.dirname(current_dir)
                if parent_dir == current_dir:
                    break
                current_dir = parent_dir
        # 回退:按当前选中项目定位手册（兼容无参调用）
        if not manual_file:
            project_root = (CURRENT_PROJECT or {}).get("project_root") or ""
            if project_root and os.path.isdir(project_root):
                for name in os.listdir(project_root):
                    if name.endswith("项目手册.md"):
                        manual_file = name
                        break
        if not project_root or not manual_file:
            return
        # 懒加载手册管理器，避免模块级循环依赖
        from project_manual_manager import ProjectManualManager
        manual_rel = os.path.relpath(
            os.path.join(project_root, manual_file), REPOSITORY_PATH
        ).replace("\\", "/")
        ProjectManualManager().update_manual_detail_table(manual_rel)
        add_operation_log("文件操作", "✅ 隔离清单变更后已同步项目手册")
        # 主动广播文件变动，让前端及时重载当前预览（与文件写入端点口径一致）
        broadcast_file_change()
    except Exception as e:
        print(f"⚠️ 隔离清单变更后同步手册失败:{str(e)}")


@app.get("/api/isolation/list")
async def get_isolation_list():
    """查询当前"项目信息隔离"清单、阈值与启用状态（供文件仓库页面加载时渲染）"""
    data = isolation_manager.list_paths()
    data["repository_path"] = REPOSITORY_PATH.replace("\\", "/")
    return {"code": 200, "data": data}


@app.post("/api/isolation/add")
async def add_isolation(req: IsolationPathReq):
    """把指定路径加入"项目信息隔离"清单（目录则整棵子树由前缀匹配自动命中）

    加入后:该路径及其全部子孙不再进入 AI 上下文/项目手册第二三章/RAG索引。
    """
    rel_path = (req.path or "").strip()
    if not rel_path:
        raise HTTPException(status_code=400, detail="路径不能为空")
    # 边界保护:禁止隔离仓库根目录（会导致手册二/三章被清空）
    _root_norm = os.path.normpath(REPOSITORY_PATH).replace("\\", "/").lower()
    _target_norm = os.path.normpath(os.path.join(REPOSITORY_PATH, rel_path)).replace("\\", "/").lower()
    if _target_norm == _root_norm:
        raise HTTPException(status_code=400, detail="不允许隔离仓库根目录")
    data = isolation_manager.add_path(rel_path)
    add_operation_log("文件操作", f"✅ 已加入项目信息隔离:{rel_path}")
    # P0-2 同源补丁:手册同步内部含 AST 全扫，改线程池执行，避免阻塞事件循环
    await asyncio.to_thread(_trigger_manual_resync, rel_path)
    # 顺序铁律:先刷手册（上一行）→ 再重建 file_list，确保 AI 上下文实时不含被隔离文件
    update_current_project_file_list()
    return {"code": 200, "data": data, "msg": "已加入项目信息隔离"}


@app.post("/api/isolation/remove")
async def remove_isolation(req: IsolationPathReq):
    """解除"项目信息隔离"（同时清理该路径下的全部子路径，避免残留悬挂项）"""
    rel_path = (req.path or "").strip()
    if not rel_path:
        raise HTTPException(status_code=400, detail="路径不能为空")
    data = isolation_manager.remove_path(rel_path)
    add_operation_log("文件操作", f"✅ 已解除项目信息隔离:{rel_path}")
    # P0-2 同源补丁:手册同步内部含 AST 全扫，改线程池执行，避免阻塞事件循环
    await asyncio.to_thread(_trigger_manual_resync, rel_path)
    # 顺序铁律:先刷手册（上一行）→ 再重建 file_list，确保 AI 上下文实时不含被隔离文件
    update_current_project_file_list()
    return {"code": 200, "data": data, "msg": "已解除项目信息隔离"}

@app.get("/api/file/read")
async def read_file(path: str, start_line: int = None, end_line: int = None, show_line_num: bool = False):
    """读取文件内容，支持按行范围读取，show_line_num=true时返回带行号的内容（仅AI定位用）"""
    # 【SEC-02】强制路径包含性校验:只允许仓库内相对路径
    file_path = safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能读取文件夹")
    
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        total_lines = len(lines)
        # 处理行范围参数
        if start_line is not None and end_line is not None:
            start_idx = max(0, start_line - 1)
            end_idx = min(total_lines, end_line)
            lines = lines[start_idx:end_idx]
        # 根据参数决定是否返回带行号的内容
        if show_line_num:
            # AI场景：返回带行号的内容用于定位
            content = ""
            current_line_num = start_line if start_line else 1
            for line in lines:
                content += f"[{current_line_num}] {line}"
                current_line_num += 1
        else:
            # 前端/正常场景：返回纯原始内容，无行号
            content = "".join(lines)
        return {"code": 200, "data": content, "total_lines": total_lines, "path": path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文件失败: {str(e)}")
@app.get("/api/file/preview")
async def preview_file(path: str):
    """文件预览接口，自动识别MIME类型，支持Range分片加载，大文件秒开"""
    # 【SEC-02/SEC-03】原实现优先 os.path.join(BASE_DIR, path)，使
    #   GET /api/file/preview?path=config.json 可直接下载含 TOS AK/SK / api_key 的配置文件。
    #   现改为:程序目录只放行显式白名单资源，其余一律按仓库内相对路径做包含性校验。
    file_path = None
    if path in _PREVIEW_PROGRAM_ASSETS:
        _candidate = os.path.join(BASE_DIR, path)
        if os.path.exists(_candidate):
            file_path = _candidate
    if not file_path:
        file_path = safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    # 自动识别文件MIME类型
    mime_type, _ = mimetypes.guess_type(file_path)
    media_type = mime_type if mime_type else "application/octet-stream"
    # 开启Range分片支持，添加缓存头，大文件秒开
    return FileResponse(
        file_path, 
        media_type=media_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "public, max-age=3600"
        }
    )
@app.get("/api/file/open_external")
async def open_file_external(path: str):
    """调用系统默认程序打开文件，无默认关联程序时自动弹出系统选择打开方式对话框"""
    import subprocess
    file_path = None
    # 【SEC-02/SEC-03】原实现优先取 BASE_DIR（可打开 config.json 等敏感文件）。
    # 现改为:程序目录只放行白名单资源；其余按仓库内相对路径解析（含包含性校验）。
    if path in _PREVIEW_PROGRAM_ASSETS:
        _candidate = os.path.join(BASE_DIR, path)
        if os.path.exists(_candidate):
            file_path = _candidate
    if not file_path:
        try:
            file_path = safe_repo_path(path, operation="read", must_exist=True)
        except HTTPException:
            # 兼容插件生成到「上传文件夹」的文件（独立根，按 basename 收敛，防目录穿越）
            _upload_candidate = os.path.realpath(os.path.join(UPLOAD_ROOT, os.path.basename(str(path or ""))))
            if os.path.exists(_upload_candidate):
                file_path = _upload_candidate
            else:
                raise
    
    # 基础校验
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能打开文件夹，仅支持文件")
    
    # 安全校验:只读打开操作走分级拦截规则，非可执行文件自动放行
    forbidden, reason = is_path_forbidden(file_path, operation_type="read")
    if forbidden:
        add_file_operation_log("open_external", path, "fail", reason)
        raise HTTPException(status_code=403, detail=reason)
    
    try:
        system = platform.system()
        if system == "Windows":
            # Windows系统:os.startfile会自动调用默认关联程序，无关联时弹出选择打开方式对话框
            os.startfile(file_path)
        elif system == "Darwin":
            # macOS系统:调用open命令
            subprocess.run(["open", file_path], check=True, capture_output=True, timeout=5)
        else:
            # Linux系统:调用xdg-open命令
            subprocess.run(["xdg-open", file_path], check=True, capture_output=True, timeout=5)
        
        add_file_operation_log("open_external", path, "success", f"外部打开成功，路径:{file_path}")
        return {"code": 200, "msg": "已调用系统程序打开文件", "file_path": file_path}
    except subprocess.TimeoutExpired:
        err_msg = "打开文件超时，请重试"
        add_file_operation_log("open_external", path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)
    except Exception as e:
        err_msg = f"打开文件失败: {str(e)}"
        add_file_operation_log("open_external", path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)
@app.get("/api/file/open_repository")
async def open_repository_folder():
    """用系统资源管理器打开仓库根目录"""
    import subprocess
    repo_path = REPOSITORY_PATH
    if not repo_path or not os.path.exists(repo_path):
        raise HTTPException(status_code=404, detail="仓库目录不存在")
    try:
        system = platform.system()
        if system == "Windows":
            os.startfile(repo_path)
        elif system == "Darwin":
            subprocess.run(["open", repo_path], check=True, capture_output=True, timeout=5)
        else:
            subprocess.run(["xdg-open", repo_path], check=True, capture_output=True, timeout=5)
        add_file_operation_log("open_repository", repo_path, "success", f"打开仓库目录成功，路径:{repo_path}")
        return {"code": 200, "msg": "已用资源管理器打开仓库目录", "repo_path": repo_path}
    except Exception as e:
        err_msg = f"打开仓库目录失败: {str(e)}"
        add_file_operation_log("open_repository", repo_path, "fail", err_msg)
        raise HTTPException(status_code=500, detail=err_msg)
@app.get("/docs/user_guide")
async def view_user_guide():
    """内置页面显示使用说明文档，无需外部程序打开"""
    file_path = os.path.join(DOCS_DIR, "AI_GZT_User_Guide.md")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="使用说明文档不存在")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            md_content = f.read()
        # 简单Markdown转HTML，无需第三方库
        html_content = md_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = html_content.split("\n")
        formatted_lines = []
        for line in lines:
            if line.startswith("# "):
                formatted_lines.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                formatted_lines.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                formatted_lines.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("- "):
                formatted_lines.append(f"<p style='margin-left:20px'>• {line[2:]}</p>")
            elif line.strip() == "":
                formatted_lines.append("<br>")
            else:
                formatted_lines.append(f"<p>{line}</p>")
        body_content = "\n".join(formatted_lines)
        full_html = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI智能助手 - 使用说明</title>
    <style>
        body {{ font-family: "Microsoft Yahei", sans-serif; max-width: 900px; margin: 0 auto; padding: 30px; line-height: 1.6; color: #333; }}
        h1 {{ color: #409EFF; border-bottom: 2px solid #409EFF; padding-bottom: 10px; }}
        h2 {{ color: #303133; margin-top: 30px; }}
        h3 {{ color: #606266; }}
        p {{ margin: 10px 0; }}
        br {{ margin: 5px 0; }}
    </style>
</head>
<body>
{body_content}
</body>
</html>
        """
        return HTMLResponse(content=full_html, status_code=200)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文档失败: {str(e)}")

@app.get("/docs/third_party_licenses")
async def view_third_party_licenses():
    """内置页面显示第三方开源声明文档，无需外部程序打开"""
    file_path = os.path.join(DOCS_DIR, "THIRD_PARTY_LICENSES.md")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="第三方开源声明文档不存在")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            md_content = f.read()
        # 简单Markdown转HTML，无需第三方库
        html_content = md_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = html_content.split("\n")
        formatted_lines = []
        for line in lines:
            if line.startswith("# "):
                formatted_lines.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                formatted_lines.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                formatted_lines.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("- "):
                formatted_lines.append(f"<p style='margin-left:20px'>• {line[2:]}</p>")
            elif line.strip() == "":
                formatted_lines.append("<br>")
            else:
                formatted_lines.append(f"<p>{line}</p>")
        body_content = "\n".join(formatted_lines)
        full_html = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI智能助手 - 第三方开源声明</title>
    <style>
        body {{ font-family: "Microsoft Yahei", sans-serif; max-width: 900px; margin: 0 auto; padding: 30px; line-height: 1.6; color: #333; }}
        h1 {{ color: #67C23A; border-bottom: 2px solid #67C23A; padding-bottom: 10px; }}
        h2 {{ color: #303133; margin-top: 30px; }}
        h3 {{ color: #606266; }}
        p {{ margin: 10px 0; }}
        br {{ margin: 5px 0; }}
        pre {{ background: #f5f7fa; padding: 15px; border-radius: 4px; overflow-x: auto; }}
    </style>
</head>
<body>
{body_content}
</body>
</html>
        """
        return HTMLResponse(content=full_html, status_code=200)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取文档失败: {str(e)}")
@app.get("/api/file/hex_read")
async def read_file_hex(path: str, offset: int = 0, limit: int = 1024*16):
    """读取二进制文件的十六进制格式内容，默认读取前16KB内容，支持偏移分页"""
    # 【SEC-02】强制路径包含性校验
    file_path = safe_repo_path(path, operation="read", must_exist=True)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isdir(file_path):
        raise HTTPException(status_code=400, detail="不能读取文件夹")
    
    try:
        with open(file_path, "rb") as f:
            f.seek(offset)
            content = f.read(limit)
            total_size = os.path.getsize(file_path)
            
            # 转换为十六进制视图格式
            hex_lines = []
            ascii_lines = []
            line = []
            ascii_line = []
            for i, b in enumerate(content):
                line.append(f"{b:02x}")
                # 转换为可显示的ASCII字符，不可见字符用.代替
                ascii_line.append(chr(b) if 32 <= b <= 126 else '.')
                if (i + 1) % 16 == 0:
                    hex_lines.append(" ".join(line))
                    ascii_lines.append("".join(ascii_line))
                    line = []
                    ascii_line = []
            if line:
                # 补全最后一行空格对齐
                hex_lines.append(" ".join(line).ljust(16*3 -1))
                ascii_lines.append("".join(ascii_line))
            
            return {
                "code": 200,
                "data": {
                    "hex_lines": hex_lines,
                    "ascii_lines": ascii_lines,
                    "offset": offset,
                    "total_size": total_size,
                    "read_size": len(content)
                }
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取二进制文件失败: {str(e)}")

class FileWriteRequest(BaseModel):
    path: str
    content: str

@app.post("/api/file/write")
async def write_file(request: FileWriteRequest):
    """写入文件内容"""
    # 【SEC-02】强制路径包含性校验（绝对路径 / .. 逃逸 / 禁止目录一律 403）
    file_path = safe_repo_path(request.path, operation="write")
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(request.content)
        # 异步更新RAG索引
        import asyncio
        _rag_queue.enqueue(file_path)
        
        # 新增：自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 仅处理代码文件：自动同步所属项目的手册明细（正向绑定保留）
                if "项目手册.md" not in request.path:
                    # 向上递归查找最近的项目手册（直到仓库根目录）
                    current_dir = os.path.dirname(file_path)
                    manual_path = ""
                    while current_dir.startswith(REPOSITORY_PATH):
                        manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                        if manual_files:
                            # 计算相对仓库的路径
                            rel_manual_dir = os.path.relpath(current_dir, REPOSITORY_PATH)
                            manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                            break
                        # 向上一级
                        parent_dir = os.path.dirname(current_dir)
                        if parent_dir == current_dir: # 到达根目录停止
                            break
                        current_dir = parent_dir
                    if manual_path:
                        await asyncio.to_thread(project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                # 同步异常直接忽略，不影响主流程
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        update_current_project_file_list()
        add_operation_log("文件操作", f"写入文件：{request.path}")
        # 主动触发文件变动广播
        broadcast_file_change()
        return {"code": 200, "msg": "写入成功", "path": request.path}
    except Exception as e:
        add_operation_log("文件操作", f"写入文件失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"写入文件失败: {str(e)}")

class FileCreateRequest(BaseModel):
    path: str
    is_dir: bool = False
    content: Optional[str] = "" # 新增content字段，可选，默认空

@app.post("/api/file/create")
async def create_file(request: FileCreateRequest):
    """新建文件或文件夹"""
    # 【SEC-02】强制路径包含性校验
    target_path = safe_repo_path(request.path, operation="write")
    if os.path.exists(target_path):
        raise HTTPException(status_code=400, detail="路径已存在")
    
    try:
        if request.is_dir:
            os.makedirs(target_path, exist_ok=True)
            add_operation_log("文件操作", f"创建文件夹：{request.path}")
        else:
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            # 写入传入的内容，空则创建空文件
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(request.content)
            if request.content:
                add_operation_log("文件操作", f"创建+写入文件成功：{request.path}，共写入{len(request.content)}字符")
            else:
                add_operation_log("文件操作", f"创建空文件成功：{request.path}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        import asyncio
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        update_current_project_file_list()
        # 主动触发文件变动广播
        broadcast_file_change()
        return {"code": 200, "msg": "创建成功"}
    except Exception as e:
        add_operation_log("文件操作", f"创建失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"创建失败: {str(e)}")

class FileDeleteRequest(BaseModel):
    path: str

@app.post("/api/file/delete")
async def delete_file(request: FileDeleteRequest):
    """删除文件或文件夹"""
    # 【SEC-02】强制路径包含性校验（含"禁止删除仓库根"）
    target_path = safe_repo_path(request.path, operation="write", must_exist=True)
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="路径不存在")
    
    try:
        if os.path.isdir(target_path):
            import shutil
            shutil.rmtree(target_path)
        else:
            os.remove(target_path)
        # 异步更新RAG索引
        import asyncio
        asyncio.create_task(_run_rag(rag_manager.delete_file, target_path))
        add_operation_log("文件操作", f"删除文件/文件夹：{request.path}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        update_current_project_file_list()
        # 主动触发文件变动广播
        broadcast_file_change()
        return {"code": 200, "msg": "删除成功"}
    except Exception as e:
        add_operation_log("文件操作", f"删除失败：{request.path}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除失败: {str(e)}")

class FileRenameRequest(BaseModel):
    old_path: str
    new_name: str

@app.post("/api/file/rename")
async def rename_file(request: FileRenameRequest):
    """重命名文件或文件夹"""
    # 【SEC-02】旧路径做包含性校验；新名称必须是纯文件名（禁止携带分隔符或 ..）
    old_path = safe_repo_path(request.old_path, operation="write", must_exist=True)
    _new_name = str(request.new_name or "").strip()
    if (not _new_name) or ("/" in _new_name) or ("\\" in _new_name) or (_new_name in (".", "..")):
        raise HTTPException(status_code=400, detail="新名称非法（只能是文件名，不能包含路径分隔符）")
    new_path = os.path.join(os.path.dirname(old_path), _new_name)
    
    if not os.path.exists(old_path):
        raise HTTPException(status_code=404, detail="原路径不存在")
    if os.path.exists(new_path):
        raise HTTPException(status_code=400, detail="新路径已存在")
    
    try:
        os.rename(old_path, new_path)
        # verify_edit 基线跟随重命名迁移，避免改名后“无编辑基线”
        try:
            import base_tools as _bt_rn
            _bt_rn.migrate_snapshot(old_path, new_path)
            import backup_service as _bs_rn2
            _bs_rn2.rename_path(old_path, new_path)
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _exc_trace("opt_import", _e)
        # 异步更新RAG索引
        import asyncio
        asyncio.create_task(_run_rag(rag_manager.delete_file, old_path))
        _rag_queue.enqueue(new_path)
        add_operation_log("文件操作", f"重命名:{request.old_path} → {request.new_name}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(new_path)
                manual_path = ""
                while current_dir.startswith(REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常：{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        update_current_project_file_list()
        # 主动触发文件变动广播
        broadcast_file_change()
        return {"code": 200, "msg": "重命名成功"}
    except Exception as e:
        add_operation_log("文件操作", f"重命名失败：{request.old_path} → {request.new_name}，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"重命名失败: {str(e)}")


# -------------------------- 文件复制（粘贴）接口 --------------------------
class FileCopyRequest(BaseModel):
    src_path: str
    dest_dir: str


@app.post("/api/file/copy")
async def copy_file(request: FileCopyRequest):
    """复制文件或文件夹到指定目录（源保留），供文件仓库右键"复制/粘贴"使用"""
    # 【SEC-02】源与目标统一走包含性校验（dest_dir 为空 = 仓库根，单独放行）
    repo_root = os.path.realpath(REPOSITORY_PATH)
    src_path = safe_repo_path(request.src_path, operation="read", must_exist=True)
    _dest_rel = str(request.dest_dir or "").strip()
    dest_dir = repo_root if not _dest_rel else safe_repo_path(_dest_rel, operation="write", must_exist=True)
    if not os.path.exists(src_path):
        raise HTTPException(status_code=404, detail="源路径不存在")
    if not os.path.isdir(dest_dir):
        raise HTTPException(status_code=404, detail="目标文件夹不存在")

    # 自复制拦截:目标目录是源自身，或源为目录时目标在其内部，会造成递归复制
    if dest_dir == src_path or (os.path.isdir(src_path) and dest_dir.startswith(src_path + os.sep)):
        raise HTTPException(status_code=400, detail="不能复制到自身或自身的子目录中")

    # 同名冲突:明确报错，不覆盖（与 rename 接口"新路径已存在"风格一致）
    target_path = os.path.join(dest_dir, os.path.basename(src_path))
    if os.path.exists(target_path):
        raise HTTPException(status_code=400, detail=f"目标文件夹中已存在同名项:{os.path.basename(src_path)}")

    try:
        import shutil
        if os.path.isdir(src_path):
            shutil.copytree(src_path, target_path)
        else:
            shutil.copy2(src_path, target_path)
        # 异步更新RAG索引
        import asyncio
        _rag_queue.enqueue(target_path)
        add_operation_log("文件操作", f"复制:{request.src_path} → {request.dest_dir}")
        # 自动触发项目手册同步逻辑，异步执行不阻塞主线程
        async def auto_sync_manual():
            try:
                # 向上递归查找最近的项目手册
                current_dir = os.path.dirname(target_path)
                manual_path = ""
                while current_dir.startswith(REPOSITORY_PATH):
                    manual_files = [f for f in os.listdir(current_dir) if f.endswith("项目手册.md")]
                    if manual_files:
                        rel_manual_dir = os.path.relpath(current_dir, REPOSITORY_PATH)
                        manual_path = os.path.join(rel_manual_dir, manual_files[0]).replace("\\", "/")
                        break
                    parent_dir = os.path.dirname(current_dir)
                    if parent_dir == current_dir:
                        break
                    current_dir = parent_dir
                if manual_path:
                    await asyncio.to_thread(project_manual_manager.update_manual_detail_table, manual_path)
            except Exception as e:
                print(f"自动同步手册异常:{str(e)}")
                pass
        asyncio.create_task(auto_sync_manual())
        # 自动更新当前项目文件清单缓存
        update_current_project_file_list()
        # 主动触发文件变动广播
        broadcast_file_change()
        return {"code": 200, "msg": "复制成功"}
    except Exception as e:
        add_operation_log("文件操作", f"复制失败:{request.src_path} → {request.dest_dir}，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"复制失败: {str(e)}")


# -------------------------- 智能内容编辑接口 --------------------------
class FileEditRequest(BaseModel):
    path: str
    operation: str # delete/insert_before/insert_after/replace/insert_start/insert_end
    target_block: Optional[str] = None # insert_start/insert_end不需要传
    content: Optional[str] = None

@app.post("/api/file/edit")
async def edit_file(request: FileEditRequest):
    """智能编辑文件，纯内容锚点定位，无需行号，内置自动备份/回滚/重试机制"""
    # 安全校验：优先当前项目
    if CURRENT_PROJECT["project_root"]:
        # 【SEC-02】项目根转成「仓库内相对路径」后再拼 request.path，统一做包含性校验
        _proj_root = os.path.realpath(CURRENT_PROJECT["project_root"])
        _rel_from_repo = os.path.relpath(_proj_root, os.path.realpath(REPOSITORY_PATH))
        _rel_target = os.path.normpath(os.path.join(_rel_from_repo, request.path)) if _rel_from_repo not in (".", "") else request.path
        op_path = safe_repo_path(_rel_target, operation="write")
        # 新增文件自动加入清单
        if request.path not in CURRENT_PROJECT["file_list"] and os.path.exists(op_path):
            CURRENT_PROJECT["file_list"].append(request.path)
            update_current_project_file_list()
    else:
        # 无选中项目时默认编辑仓库根目录下的文件
        op_path = safe_repo_path(request.path, operation="write")
    # 调用智能编辑引擎【FRONTEND-PERF-003 阶段一】备份+读写全同步磁盘IO（copy2/读全文），投递线程池避免阻塞事件循环
    success, msg = await asyncio.to_thread(
        intelligent_file_editor.edit_file,
        file_path=op_path,
        operation=request.operation,
        target_block=request.target_block,
        content=request.content
    )
    if not success:
        raise HTTPException(status_code=500, detail=msg)
    # 异步更新RAG和项目手册【FRONTEND-PERF-003 返工】原此处有局部 import asyncio，会遮蔽全局并在 L5141 触发 UnboundLocalError，已删除（全局 L15 已导入）
    # 【SEC-02】op_path 已在编辑前通过 safe_repo_path 校验，此处直接复用，避免二次拼接绕过校验
    _rag_queue.enqueue(op_path)
    add_operation_log("文件操作", f"{request.operation}操作:{request.path}")

# -------------------------- 配置操作接口 --------------------------
@app.get("/api/config/get")
async def get_config():
    """获取所有系统配置"""
    return {"code": 200, "data": load_config()}
# -------------------------- 本地模型管理接口（预留占位，功能升级中） --------------------------
# 原有本地模型接口已临时移除，后续升级后统一对接新的本地模型服务
# 配置字段兼容保留，不影响原有配置读取
    

# 3. 模型状态查询接口（前端按钮联动用）
@app.get("/api/local_models/status")
async def get_model_status():
    is_loaded = getattr(llm, 'is_loaded', False)
    current_model = getattr(llm, 'current_model_name', "")
    vram_usage = getattr(llm, 'vram_usage', "0MB")
    return {
        "code": 200,
        "data": {
            "is_loaded": is_loaded,
            "current_model": current_model,
            "vram_usage": vram_usage
        }
    }

class ConfigSetRequest(BaseModel):
    config: Dict[str, Any]

@app.post("/api/config/set")
async def set_config(request: ConfigSetRequest):
    """修改系统配置，download_path修改时实时同步到内置浏览器"""
    try:
        old_config = load_config()
        # 检查是否修改了下载路径
        new_download_path = request.config.get("download_path", "")
        old_download_path = old_config.get("download_path", "")
        # 记录修改前的主题主色（用于判断是否需要热更新Qt外壳样式）
        old_theme_color = old_config.get("theme_primary_color", "")
        old_config.update(request.config)
        save_config(old_config)
        
        # 如果下载路径发生变化，实时通知浏览器更新，无需重启立即生效
        if new_download_path and new_download_path != old_download_path and os.path.exists(new_download_path):
            try:
                import main
                if main.browser_window:
                    # 通过QMetaObject.invokeMethod投递到UI主线程执行，避免跨线程操作Qt对象
                    from PySide6.QtCore import QMetaObject, Qt, Q_ARG
                    QMetaObject.invokeMethod(
                        main.browser_window,
                        "update_download_path",
                        Qt.QueuedConnection,
                        Q_ARG(str, new_download_path)
                    )
                    add_operation_log("配置修改", f"下载路径已实时同步到浏览器: {new_download_path}")
            except Exception as e:
                print(f"⚠️ 同步下载路径到浏览器失败: {str(e)}")
                add_operation_log("配置修改", f"下载路径配置已保存，但同步到浏览器失败: {str(e)}", "warning")
        
        # 如果主题主色发生变化，实时通知Qt外壳重设样式表，无需重启立即生效
        new_theme_color = request.config.get("theme_primary_color", "")
        if new_theme_color and new_theme_color != old_theme_color:
            try:
                import main
                if main.browser_window:
                    # 复用QMetaObject.invokeMethod投递到UI主线程，避免跨线程操作Qt对象
                    from PySide6.QtCore import QMetaObject, Qt, Q_ARG
                    QMetaObject.invokeMethod(
                        main.browser_window,
                        "apply_theme",
                        Qt.QueuedConnection,
                        Q_ARG(str, new_theme_color)
                    )
                    add_operation_log("配置修改", f"主题主色已实时同步到外壳: {new_theme_color}")
            except Exception as e:
                print(f"⚠️ 同步主题主色到外壳失败: {str(e)}")
                add_operation_log("配置修改", f"主题主色已保存，但同步到外壳失败: {str(e)}", "warning")
        
        add_operation_log("配置修改", "更新系统配置")
        return {"code": 200, "msg": "配置修改成功，即时生效"}
    except Exception as e:
        add_operation_log("配置修改", f"配置修改失败，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"配置修改失败: {str(e)}")


class AsrModelActionRequest(BaseModel):
    action: str = "status"   # status 查状态 / download 下载 / remove 删除


@app.post("/api/asr/model")
async def asr_model_action(req: AsrModelActionRequest):
    """语音识别模型管理（阶段3B）:action = status / download / remove，返回结构与 /api/config/* 一致"""
    try:
        import asr_manager as _asr
        _action = str(req.action or "").strip().lower()
        if _action == "status":
            _data = _asr.status()
        elif _action == "download":
            # P0 修正:download() 是同步阻塞函数（分块下载 939MB 级大文件），
            # 若直接调用会卡死整个 FastAPI 事件循环，导致前端轮询 status 也拿不到响应、进度条不动。
            # 照抄项目已有先例（L6351 / L7138）丢线程池执行。
            _data = await asyncio.to_thread(_asr.download)
        elif _action == "remove":
            _data = _asr.remove()
        else:
            return {"code": 400, "msg": f"不支持的操作:{req.action}（仅支持 status / download / remove）", "data": None}
        _ok = bool(_data.get("ok"))
        _msg = _data.get("message") or ("操作成功" if _ok else "操作失败")
        # 阶段 2B-4:status 是只读轮询（前端每次切页 / 下载中每秒都会调一次），
        # 不能写操作日志——否则日志被"模型已就位"刷屏，用户就看不到真实的下载/删除动作。
        # 仅 download / remove 这两种真实用户操作才记录；异常分支（下方 except）保留，因为异常是真问题。
        if _action != "status":
            add_operation_log("模型管理", f"语音识别模型{_action}:{_msg}", "info" if _ok else "warning")
        return {"code": 200 if _ok else 500, "msg": _msg, "data": _data}
    except Exception as e:
        add_operation_log("模型管理", f"语音识别模型操作异常:{str(e)}", "error")
        return {"code": 500, "msg": f"语音识别模型操作异常: {str(e)}", "data": None}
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


def _tool_status_one(name: str, item: Dict[str, Any]) -> Dict[str, Any]:
    """单个工具的就绪/进度状态（只读文件系统；任何异常降级为未安装，绝不抛）"""
    target_dir = _tools_target_dir(name)
    mode = str(item.get("mode") or "").strip().lower()
    expected = int(item.get("expected_size") or 0)
    targets: List[str] = []
    try:
        if mode == "archive":
            for m in (item.get("members") or []):
                targets.append(os.path.join(target_dir, str(m.get("dest") or "")))
        else:
            targets.append(os.path.join(target_dir, str(item.get("filename") or "")))
    except Exception:
        targets = []

    installed = bool(targets)
    for p in targets:
        try:
            if not (os.path.isfile(p) and os.path.getsize(p) > 0):
                installed = False
                break
        except Exception:
            installed = False
            break

    # 探测兜底（PACK-SLIM-001 阶段 F-1）:
    # 为何需要:target_dir 只是「下载落盘目录」，而真实文件可能位于 find_ffmpeg 的其它候选
    #   （旧版本包把 bin 打进 _internal、或用户手动放到 EXE 同级 bin）。仅按 target_dir 直查会误判「未下载」。
    # 做法:复用 media_reader.find_ffmpeg 的 5 级探测做二次确认，全部成员都命中才算已安装，
    #   并把真实目录回填到 target_dir / files，保证页面显示的路径与实际位置一致。
    # 注意:本兜底只做「存在性确认」，不做执行校验，不引入任何外部命令调用（检测接口必须只读且轻量）。
    if not installed and mode == "archive" and targets:
        try:
            import media_reader as _mr
            _found_dir = ""
            for _p in targets:
                _stem = os.path.splitext(os.path.basename(_p))[0]
                if not _stem:
                    _found_dir = ""
                    break
                _hit = _mr.find_ffmpeg(_stem)
                if not _hit:
                    _found_dir = ""
                    break
                if not _found_dir:
                    _found_dir = os.path.dirname(_hit)
            if _found_dir:
                installed = True
                target_dir = _found_dir
                targets = [os.path.join(_found_dir, os.path.basename(x)) for x in targets]
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _exc_trace("opt_import", _e)

    downloaded = 0
    if installed:
        downloaded = expected if expected > 0 else 0
    else:
        # 未完成:统计临时包 .part 字节（archive 为 _tmp_<name>.zip.part；file 为 <filename>.part）
        if mode == "archive":
            _part_names = ["_tmp_%s.zip.part" % name]
        else:
            _part_names = [str(item.get("filename") or "") + ".part"]
        for pn in _part_names:
            pp = os.path.join(target_dir, pn)
            try:
                if os.path.isfile(pp):
                    downloaded = max(downloaded, os.path.getsize(pp))
            except Exception as _e:
                _exc_trace("tool_status_filesize", _e)

    total_bytes = expected if expected > 0 else 0
    if total_bytes > 0:
        progress_percent = round(min(100.0, max(0.0, downloaded * 100.0 / total_bytes)), 2)
    else:
        progress_percent = 100.0 if installed else 0.0
    downloading = (not installed) and downloaded > 0
    if installed:
        message = "已就位"
    elif downloading:
        message = "下载中（%s MB）" % round(downloaded / 1048576.0, 1)
    else:
        message = "未下载"
    return {
        "name": name,
        "mode": mode,
        "installed": installed,
        "target_dir": target_dir,
        "files": targets,
        "expected_size": expected,
        "downloaded_bytes": downloaded,
        "total_bytes": total_bytes,
        "progress_percent": progress_percent,
        "downloading": downloading,
        "message": message,
    }


@app.get("/api/tools/status")
async def tools_status():
    """查询全部按需下载工具的就绪状态与进度（只读轮询接口，不写操作日志）"""
    try:
        import download_manager as _dm
        items = []
        for _name, _item in (_dm.TOOL_MANIFESTS or {}).items():
            try:
                items.append(_tool_status_one(_name, _item))
            except Exception as _e:
                items.append({"name": _name, "installed": False,
                              "downloading": False, "progress_percent": 0.0,
                              "message": "状态查询异常:%s" % _e})
        return {"code": 200, "msg": "ok", "data": {"tools": items}}
    except Exception as e:
        return {"code": 500, "msg": "工具状态查询失败: %s" % str(e), "data": None}


class ToolDownloadRequest(BaseModel):
    name: str = ""


def _tool_download_bg(name: str) -> None:
    """后台线程池里真正执行下载（异常必须内部兜住，否则 task 异常无人回收）"""
    try:
        import download_manager as _dm
        item = (_dm.TOOL_MANIFESTS or {}).get(name)
        if not isinstance(item, dict):
            add_operation_log("工具下载", "%s:清单中不存在该工具" % name, "error")
            return
        r = _dm.download_item(item, _tools_target_dir(name))
        _ok = bool(r.get("ok"))
        _msg = r.get("message") or ("下载完成" if _ok else "下载失败")
        add_operation_log("工具下载", "%s:%s" % (name, _msg), "info" if _ok else "warning")
    except Exception as e:
        add_operation_log("工具下载", "%s:下载异常 %s" % (name, str(e)), "error")


@app.post("/api/tools/download")
async def tools_download(req: ToolDownloadRequest):
    """触发按需下载:丢线程池后立即返回「已开始」，进度由 /api/tools/status 轮询"""
    _name = str(req.name or "").strip()
    try:
        import download_manager as _dm
        _manifests = _dm.TOOL_MANIFESTS or {}
        if _name not in _manifests:
            return {"code": 400,
                    "msg": "未知工具:%s（仅支持 %s）" % (_name or "(空)", "/".join(_manifests.keys())),
                    "data": None}
        # 已就位就不重复下（114MB 外网包重复下载毫无意义）
        _st = _tool_status_one(_name, _manifests[_name])
        if _st.get("installed"):
            return {"code": 200, "msg": "%s:已就位，无需重复下载" % _name, "data": _st}
        # create_task 而非 await:await 会把请求挂到整包下载完（114MB 可能几十分钟）
        # 【FRONTEND-PERF-002 阶段一】按方案要求迁到 RAG 专用线程池:
        # 本函数只调 download_manager（不碰 rag_manager 内部状态），迁移的目的是它下载 114MB 外网包
        # 可能持续数十分钟，占着 asyncio 默认池 1 个槽位不放，会挤占阶段一 to_thread 的可用槽。
        # 走 _run_rag 后与 RAG 写任务共处独立池（max_workers=2），默认池彻底腾空。
        asyncio.create_task(_run_rag(_tool_download_bg, _name))
        add_operation_log("工具下载", "%s:开始下载" % _name, "info")
        # 阶段 D 建议 1 修复:create_task 只是把任务投递给线程池，此刻后台线程尚未创建 .part，
        # 若直接返回上面取到的 _st，downloading 仍为 False、progress_percent 为 0，
        # 与 msg「已开始下载」语义错位 → 前端点「下载」第一帧显示「未下载」= 体感「点了没反应」。
        # 故这里显式构造「已开始」态返回（进度 0），真实进度随后由 /api/tools/status 轮询刷新。
        _started = dict(_st)
        _started["downloading"] = True
        _started["progress_percent"] = 0
        _started["message"] = "%s:已开始下载" % _name
        return {"code": 200,
                "msg": "%s:已开始下载，请轮询 /api/tools/status 查看进度" % _name,
                "data": _started}
    except Exception as e:
        add_operation_log("工具下载", "%s:触发下载异常 %s" % (_name, str(e)), "error")
        return {"code": 500, "msg": "触发下载异常: %s" % str(e), "data": None}


class RepositoryPathSetRequest(BaseModel):
    new_path: str
    migrate_files: bool = False # 是否迁移原有仓库文件到新路径
class RepositoryPathSetRequest(BaseModel):
    new_path: str
    migrate_files: bool = False # 是否迁移原有仓库文件到新路径

@app.post("/api/config/repository/set")
async def set_repository_path(req: RepositoryPathSetRequest):
    """设置仓库存储路径，支持可选迁移原有文件"""
    global REPOSITORY_PATH
    try:
        new_path = os.path.normpath(req.new_path).replace("\\", "/")
        old_path = REPOSITORY_PATH
        # 校验新路径合法性:不能在禁止目录下
        forbidden, reason = is_path_forbidden(new_path)
        if forbidden:
            return {"code": 400, "msg": f"新仓库路径不合法:{reason}"}
        # 校验新路径不是程序自身目录
        if new_path.startswith(os.path.normpath(BASE_DIR).replace("\\", "/") + "/") or new_path == os.path.normpath(BASE_DIR).replace("\\", "/"):
            return {"code": 400, "msg": "仓库路径不能设置在AI程序自身目录下，请选择其他目录"}
        # 如果需要迁移文件且旧路径存在
        if req.migrate_files and os.path.exists(old_path) and old_path != new_path:
            import shutil
            # 自动创建新目录
            os.makedirs(new_path, exist_ok=True)
            # 复制所有文件到新路径
            for item in os.listdir(old_path):
                s = os.path.join(old_path, item)
                d = os.path.join(new_path, item)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)
            add_operation_log("仓库配置", f"✅ 仓库路径从{old_path}迁移到{new_path}，所有文件已复制完成")
        # 更新配置
        config = load_config()
        config["repository_path"] = new_path
        save_config(config)
        # PERF-003:统一广播仓库路径变更（修复原实现"只声明 global 却未赋值"缺陷）
        # 广播对象:api_server 自身 + project_manual_manager + auto_sync_monitor + isolation_manager 上下文重注入
        apply_repository_path_change(new_path)
        # 重新初始化白名单（新仓库路径自动加入白名单）
        init_whitelist_paths()
        # 重新构建RAG索引（异步执行）
        import asyncio
        asyncio.create_task(_run_rag(rag_manager.build_full_index))
        add_operation_log("仓库配置", f"✅ 仓库路径已更新为:{new_path}")
        broadcast_file_change()
        return {"code": 200, "msg": f"仓库路径设置成功，当前路径:{new_path}", "data": {"repository_path": new_path}}
    except Exception as e:
        add_operation_log("仓库配置", f"❌ 设置仓库路径失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"设置仓库路径失败: {str(e)}")

class ForbiddenPathAddRequest(BaseModel):
    path: str

@app.post("/api/config/forbidden/add")
async def add_forbidden_path(req: ForbiddenPathAddRequest):
    """添加禁止操作路径"""
    try:
        add_path = os.path.normpath(req.path).replace("\\", "/")
        # 校验路径不能是白名单内路径
        for allowed in GLOBAL_WHITELIST_PATHS:
            if add_path == allowed or add_path.startswith(allowed + "/"):
                return {"code": 400, "msg": f"路径【{add_path}】属于系统核心运行路径，禁止加入禁止列表"}
        config = load_config()
        forbidden_list = config.get("forbidden_paths", [])
        # 去重
        norm_list = [os.path.normpath(p).replace("\\", "/") for p in forbidden_list]
        if add_path in norm_list:
            return {"code": 400, "msg": "该路径已在禁止列表中"}
        forbidden_list.append(add_path)
        config["forbidden_paths"] = forbidden_list
        save_config(config)
        add_operation_log("安全配置", f"✅ 添加禁止路径：{add_path}")
        return {"code": 200, "msg": "禁止路径添加成功", "data": {"forbidden_paths": forbidden_list}}
    except Exception as e:
        add_operation_log("安全配置", f"❌ 添加禁止路径失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"添加禁止路径失败: {str(e)}")

class ForbiddenPathDeleteRequest(BaseModel):
    path: str

@app.post("/api/config/forbidden/delete")
async def delete_forbidden_path(req: ForbiddenPathDeleteRequest):
    """删除禁止操作路径"""
    try:
        del_path = os.path.normpath(req.path).replace("\\", "/")
        config = load_config()
        forbidden_list = config.get("forbidden_paths", [])
        # 标准化后匹配删除
        new_list = []
        for p in forbidden_list:
            if os.path.normpath(p).replace("\\", "/") != del_path:
                new_list.append(p)
        if len(new_list) == len(forbidden_list):
            return {"code": 400, "msg": "该路径不在禁止列表中"}
        config["forbidden_paths"] = new_list
        save_config(config)
        add_operation_log("安全配置", f"✅ 删除禁止路径：{del_path}")
        return {"code": 200, "msg": "禁止路径删除成功", "data": {"forbidden_paths": new_list}}
    except Exception as e:
        add_operation_log("安全配置", f"❌ 删除禁止路径失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除禁止路径失败: {str(e)}")

# -------------------------- 9 槽位模型配置接口（阶段 2 新增） --------------------------
# 返回规范沿用既有 /api/config/*:{"code": 200, "msg": "...", "data": ...}
# 密钥处理:list 返回脱敏（前 4 位 + ****），get 返回明文（供编辑页回填），save 时空值不回写。

class ModelConfigSaveRequest(BaseModel):
    """单槽位模型配置保存请求体（字段与 models_config.json 槽位同构，全部可选）"""
    slot: int
    display_name: Optional[str] = None
    api_url: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    timeout: Optional[int] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    max_reply_rounds: Optional[int] = None
    context_window_tokens: Optional[int] = None
    compact_threshold_ratio: Optional[float] = None
    compact_retain_ratio: Optional[float] = None
    stream_output: Optional[bool] = None
    persona_name: Optional[str] = None
    persona_prompt: Optional[str] = None
    fixed_prompt_1: Optional[str] = None
    fixed_prompt_2: Optional[str] = None
    fixed_prompt_3: Optional[str] = None
    enabled_plugins: Optional[List[str]] = None
    enabled_tools: Optional[List[str]] = None


@app.get("/api/models/list")
async def list_models():
    """列出 9 槽位模型配置（api_key 脱敏返回，供列表页展示）"""
    try:
        data = _load_models_config()
        safe_list = []
        for m in data.get("models", []):
            item = dict(m)
            item["api_key"] = _mask_api_key(item.get("api_key"))
            safe_list.append(item)
        return {"code": 200, "data": safe_list}
    except Exception as e:
        add_operation_log("模型配置", f"❌ 读取模型列表失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"读取模型列表失败: {str(e)}")


@app.get("/api/models/get")
async def get_model(slot: int):
    """读取指定槽位完整配置（api_key 明文返回，供编辑页回填）"""
    try:
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        data = _load_models_config()
        for m in data.get("models", []):
            if int(m.get("slot", 0)) == slot:
                return {"code": 200, "data": m}
        return {"code": 404, "msg": f"未找到 slot={slot} 的配置"}
    except Exception as e:
        add_operation_log("模型配置", f"❌ 读取模型配置失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"读取模型配置失败: {str(e)}")


@app.post("/api/models/save")
async def save_model(request: ModelConfigSaveRequest):
    """保存指定槽位配置（api_key 为空/脱敏形态时保留原值，防止误清空）"""
    try:
        slot = int(request.slot)
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        data = _load_models_config()
        models = data.get("models", [])
        target = None
        for m in models:
            if int(m.get("slot", 0)) == slot:
                target = m
                break
        if target is None:
            target = _default_model_slot(slot)
            models.append(target)
        # 提交数据按字段合并；api_key 特殊处理（空值/脱敏形态 → 保留原值）
        payload = request.dict(exclude_unset=True)
        for k, v in payload.items():
            if k == "slot":
                continue
            if k == "api_key":
                if _is_masked_or_empty(v):
                    continue
                target["api_key"] = v
                continue
            if k in _MODEL_SLOT_FIELDS and v is not None:
                target[k] = v
        data["models"] = models
        _save_models_config(data)
        # 保存后清除该槽位客户端缓存（热更新范围隔离:只失效被改的 slot，其余槽位客户端不受影响）
        try:
            from model_registry import invalidate as _invalidate_slot
            _invalidate_slot(slot)
        except Exception as _inv_err:
            print(f"⚠️ 模型客户端缓存失效失败 slot={slot}:{_inv_err}")
        add_operation_log("模型配置", f"✅ 保存模型{slot}配置")
        safe = dict(target)
        safe["api_key"] = _mask_api_key(safe.get("api_key"))
        # 保存后探测一次：只做页面提示，不影响槽位可用性判断
        probe_ok, probe_msg = None, ""
        try:
            import orchestrator as _o_probe
            probe_ok, probe_msg = await asyncio.wait_for(
                asyncio.to_thread(_o_probe.probe_slot, slot, True), timeout=20)
        except Exception as _pe:
            probe_ok, probe_msg = None, f"检测超时/失败（不影响使用）: {str(_pe)[:80]}"
        return {"code": 200, "msg": f"模型{slot}配置保存成功", "data": safe,
                "probe_ok": probe_ok, "probe_msg": str(probe_msg or "")[:200]}
    except Exception as e:
        add_operation_log("模型配置", f"❌ 保存模型配置失败:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"保存模型配置失败: {str(e)}")


class MCPServersPayload(BaseModel):
    servers: List[dict]


@app.get("/api/mcp/servers")
async def mcp_servers_get():
    try:
        import mcp_store
        return {"code": 200, "data": mcp_store.load()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 MCP 配置失败: {e}")


@app.post("/api/mcp/servers")
async def mcp_servers_save(payload: MCPServersPayload):
    try:
        import mcp_store
        mcp_store.save(payload.servers or [])
        import mcp_client as _mc
        _mc.refresh()
        return {"code": 200, "msg": "MCP 配置已保存"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存 MCP 配置失败: {e}")


@app.get("/api/mcp/servers_detail")
async def mcp_servers_detail():
    """【FIX-PLUGINPAGE-TABS-001】MCP 服务列表 + 每个服务已发现的工具数。
    工具数取自 mcp_client 的 TTL 缓存（list_tools_fast 不阻塞事件循环）；
    缓存尚未建立时 tool_count 为 0，界面提示"刷新"后重新统计。"""
    try:
        import mcp_store
        import mcp_client as _mc
        servers = mcp_store.load() or []
        counts = {}
        try:
            for t in _mc.list_tools_fast() or []:
                sv = str(t.get("server") or "")
                if sv:
                    counts[sv] = counts.get(sv, 0) + 1
        except Exception:
            counts = {}
        data = []
        for s in servers:
            if not isinstance(s, dict):
                continue
            item = dict(s)
            item["tool_count"] = int(counts.get(str(s.get("name") or ""), 0))
            data.append(item)
        return {"code": 200, "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 MCP 配置失败: {e}")


@app.post("/api/mcp/test")
async def mcp_test(payload: dict):
    try:
        import mcp_client as _mc
        names = _mc.test_server(payload or {})
        return {"code": 200, "data": names}
    except Exception as e:
        return {"code": 500, "msg": f"连接失败: {e}"}


@app.get("/api/recipes/list")
async def recipes_list():
    try:
        import tool_recipes as _tr
        return {"code": 200, "data": _tr.load()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取配方失败: {e}")


@app.post("/api/recipes/enable")
async def recipes_enable(payload: dict):
    try:
        import tool_recipes as _tr
        return {"code": 200, "msg": _tr.set_enabled(str(payload.get("name") or ""),
                                                    bool(payload.get("enabled")))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"操作失败: {e}")


@app.post("/api/recipes/delete")
async def recipes_delete(payload: dict):
    try:
        import tool_recipes as _tr
        name = str(payload.get("name") or "")
        rs = [r for r in _tr.load() if str(r.get("name")) != name]
        _tr.save(rs)
        return {"code": 200, "msg": f"已删除配方: {name}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除失败: {e}")


@app.get("/api/tools/list")
async def list_tools():
    """返回工具清单（按分组），供模型配置页勾选。"""
    try:
        import tool_registry as _tr
        data = [{"name": n, "group": t["group"], "desc": t["desc"]}
                for n, t in _tr.TOOLS.items()]
        return {"code": 200, "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取工具清单失败: {e}")


@app.get("/api/models/roles")
async def list_model_roles():
    """列出已填写 persona_name 的槽位（供任务模式选角色；只返回有内容的）"""
    try:
        data = _load_models_config()
        roles = [
            {"slot": m.get("slot"), "persona_name": m.get("persona_name", "")}
            for m in data.get("models", [])
            if m.get("persona_name")
        ]
        return {"code": 200, "data": roles}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取角色列表失败: {str(e)}")

class ModelVerifyRequest(BaseModel):
    slot: int

@app.post("/api/models/verify")
async def verify_model(request: ModelVerifyRequest):
    """按 slot 发起一次极短真实请求:验证该槽位客户端可用（保存后确认可用），并支持并发隔离验收

    返回:ok / slot / model_name / api_url / api_key_prefix（前4位+脱敏）/ elapsed_ms / 错误摘要。
    独立走 model_registry.get_client 取客户端（不走全局单例），并发打多个 slot 时
    可直接比对 model_name 与密钥前缀是否各自正确，用于判定「是否串味」。
    """
    import time as _time
    base = None
    try:
        slot = int(request.slot)
        if slot < 1 or slot > 9:
            return {"code": 400, "msg": "slot 需为 1~9 的整数"}
        from model_registry import get_slot_config
        from llm_client import chat_with
        cfg = get_slot_config(slot)
        if not cfg:
            return {"code": 404, "msg": f"未找到 slot={slot} 的配置", "data": {"ok": False, "slot": slot}}
        api_key = str(cfg.get("api_key", "") or "")
        base = {
            "slot": slot,
            "model_name": cfg.get("model_name", ""),
            "api_url": cfg.get("api_url", ""),
            "api_key_prefix": (api_key[:4] + "****") if api_key else "",
        }
        started = _time.time()
        # 探针用极短输出（16 tokens）:不改变配置里 max_tokens=0=自动 的口径，仅验证连通性
        reply = chat_with(
            slot,
            [{"role": "user", "content": "hi"}],
            temperature=0.1,
            max_tokens=16,
            stream=False,
        )
        content = ""
        try:
            content = reply.get("choices", [{}])[0].get("message", {}).get("content", "")
        except Exception:
            content = ""
        base["ok"] = True
        base["elapsed_ms"] = int((_time.time() - started) * 1000)
        base["reply_preview"] = str(content or "")[:50]
        return {"code": 200, "msg": f"模型{slot}连接正常", "data": base}
    except Exception as e:
        if not base:
            base = {"slot": int(request.slot), "model_name": "", "api_url": "", "api_key_prefix": ""}
        base["ok"] = False
        base["error"] = str(e)[:200]
        return {"code": 500, "msg": f"模型连接失败:{str(e)[:200]}", "data": base}

# -------------------------- 功能操作接口 --------------------------
@app.get("/api/download/list")
async def get_download_list():
    """获取下载任务列表"""
    from main import download_manager
    return {"code": 200, "data": download_manager.get_task_list()}

class DownloadStartRequest(BaseModel):
    url: str
    save_path: Optional[str] = None

@app.post("/api/download/start")
async def start_download(request: DownloadStartRequest):
    """触发下载任务"""
    from main import download_manager
    try:
        task_id = download_manager.add_task(request.url, request.save_path)
        return {"code": 200, "msg": "下载任务已启动", "task_id": task_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"启动下载失败: {str(e)}")

class DownloadCancelRequest(BaseModel):
    task_id: str

@app.post("/api/download/cancel")
async def cancel_download(request: DownloadCancelRequest):
    """取消指定下载任务"""
    from main import download_manager
    success = download_manager.cancel_task(request.task_id)
    if success:
        return {"code": 200, "msg": "下载任务已取消"}
    raise HTTPException(status_code=404, detail="任务不存在")

class BrowserOpenRequest(BaseModel):
    url: str = "https://www.bing.com"
# -------------------------- 记忆接口 --------------------------
# 记忆配置读写接口
class MemoryConfigUpdateRequest(BaseModel):
    config: Dict[str, Any]
@app.get("/api/memory/env_check")
async def check_vector_env():
    """检测向量检索环境状态，前端设置页根据此结果展示完整模式/降级模式"""
    # 检测本地中文语义向量模型文件是否存在（与 memory_cache.py 加载口径对齐）
    model_candidates = [os.path.join(BASE_DIR, "gte-small-zh"), "./gte-small-zh"]
    if getattr(_sys, 'frozen', False):
        model_candidates.insert(1, os.path.join(_exe_dir, "gte-small-zh"))
    model_installed = any(
        os.path.exists(os.path.join(d, "pytorch_model.bin")) for d in model_candidates
    )
    result = {
        "python_version": f"{_sys.version_info.major}.{_sys.version_info.minor}",
        "python_matched": True,  # 打包后固定为True，开发环境也是True
        "torch_installed": False,
        "sentence_transformers_installed": False,
        "transformers_installed": False,
        "model_installed": model_installed,
        "current_mode": "degraded" if memory_cache.encoder is None else "full"
    }
    
    # 开发环境直接读取当前进程的导入状态
    if not getattr(_sys, 'frozen', False):
        try:
            import torch
            result["torch_installed"] = True
        except ImportError:
            pass
        try:
            import sentence_transformers
            result["sentence_transformers_installed"] = True
        except ImportError:
            pass
        try:
            import transformers
            result["transformers_installed"] = True
        except ImportError:
            pass
    else:
        # 打包环境直接检测当前进程内已导入的模块状态（所有依赖已被PyInstaller内置，无需调用外部Python）
        try:
            import torch
            result["torch_installed"] = True
        except ImportError:
            pass
        try:
            import sentence_transformers
            result["sentence_transformers_installed"] = True
        except ImportError:
            pass
        try:
            import transformers
            result["transformers_installed"] = True
        except ImportError:
            pass
    
    return {"code": 200, "data": result}

@app.get("/api/memory/config")
async def get_memory_config():
    """获取记忆系统所有配置参数"""
    return {"code": 200, "data": memory_cache.config}

@app.post("/api/memory/config/update")
async def update_memory_config(req: MemoryConfigUpdateRequest):
    """更新记忆系统配置，实时生效"""
    memory_cache.update_config(req.config)
    add_operation_log("配置修改", "更新记忆系统参数")
    return {"code": 200, "msg": "记忆配置修改成功，即时生效"}

# 读取记忆列表接口
# 记忆库清空请求模型
class MemoryLibraryClearRequest(BaseModel):
    library_id: str

@app.get("/api/memory/library/list")
async def memory_library_list():
    """获取所有记忆库列表（全局主库+各项目独立库）"""
    try:
        # 兼容路径:同时查找_internal目录和exe同级目录，优先使用存在的记忆文件
        if getattr(_sys, 'frozen', False):
            # 打包环境:优先_internal（BASE_DIR），找不到再用exe同级目录
            candidate_paths = [
                os.path.join(BASE_DIR, "memory_meta.json"),
                os.path.join(_exe_dir, "memory_meta.json")
            ]
            memory_meta_path = next((p for p in candidate_paths if os.path.exists(p)), candidate_paths[0])
        else:
            # 开发环境使用原有路径
            memory_meta_path = os.path.join(BASE_DIR, "memory_meta.json")
        # 记忆文件不存在时默认返回空列表，兼容首次启动场景
        if not os.path.exists(memory_meta_path):
            library_list = [{
                "library_id": "default",
                "library_name": "全局记忆库",
                "memory_count": 0,
                "is_main": False
            }]
            add_operation_log("记忆管理", "查询记忆库列表成功（记忆文件不存在，返回默认空库）")
            return {"code": 200, "data": library_list}
        with open(memory_meta_path, "r", encoding="utf-8") as f:
            memory_data = json.load(f)
        # 初始化统计：默认全局记忆库
        library_stats = {
            "default": {
                "library_id": "default",
                "library_name": "全局记忆库",
                "memory_count": 0,
                "is_main": False
            }
        }
        # 遍历所有记忆统计
        for mid, item in memory_data.items():
            tags = item.get("tags", [])
            project_tag = None
            for tag in tags:
                if tag.startswith("project:"):
                    project_tag = tag.split(":", 1)[1]
                    break
            if not project_tag or project_tag == "default":
                # 全局记忆
                library_stats["default"]["memory_count"] += 1
            else:
                # 项目记忆
                if project_tag not in library_stats:
                    library_stats[project_tag] = {
                        "library_id": project_tag,
                        "library_name": f"{project_tag}项目记忆库",
                        "memory_count": 0,
                        "is_main": False
                    }
                library_stats[project_tag]["memory_count"] += 1
        # 转换为列表，主库排在最前面
        library_list = sorted(library_stats.values(), key=lambda x: (not x["is_main"], x["library_name"]))
        add_operation_log("记忆管理", "查询记忆库列表成功")
        return {"code": 200, "data": library_list}
    except Exception as e:
        add_operation_log("记忆管理", f"查询记忆库列表失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"查询记忆库列表失败：{str(e)}")

@app.post("/api/memory/library/clear")
async def memory_library_clear(req: MemoryLibraryClearRequest):
    """清空指定记忆库，同步清理向量索引、对话历史缓存"""
    try:
        library_id = req.library_id.strip()
        if not library_id:
            return {"code": 400, "msg": "记忆库ID不能为空"}
        # 调用memory_cache的清空方法
        deleted_count = memory_cache.clear_project_memory(library_id)
        # 同步清理对应项目的对话历史缓存文件
        safe_project_name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", library_id)
        project_history_file = os.path.join(BASE_DIR, f"latest_chat_history_{safe_project_name}.json")
        if library_id == "default":
            # 全局库还要兼容旧的全局历史文件
            default_history_file = os.path.join(BASE_DIR, "latest_chat_history.json")
            for hist_file in [project_history_file, default_history_file]:
                if os.path.exists(hist_file):
                    with open(hist_file, "w", encoding="utf-8") as f:
                        json.dump([], f, ensure_ascii=False, indent=2)
        else:
            if os.path.exists(project_history_file):
                with open(project_history_file, "w", encoding="utf-8") as f:
                    json.dump([], f, ensure_ascii=False, indent=2)
        # 清理内存中该项目的会话缓存
        if library_id in session_context:
            del session_context[library_id]
        # 记录操作日志
        library_name = "全局记忆库" if library_id == "default" else f"{library_id}项目记忆库"
        add_operation_log("记忆管理", f"✅ 清空记忆库【{library_name}】成功，共删除{deleted_count}条记忆")
        return {"code": 200, "msg": f"记忆库清空成功，共删除{deleted_count}条记忆", "deleted_count": deleted_count}
    except Exception as e:
        add_operation_log("记忆管理", f"清空记忆库失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"清空记忆库失败：{str(e)}")
# 记忆文件清空请求模型
class MemoryFileClearRequest(BaseModel):
    file_name: str

@app.get("/api/memory/file/list")
async def memory_file_list():
    """获取所有记忆相关文件列表（系统文件+项目对话历史文件）"""
    try:
        file_list = []
        # 遍历项目根目录下的所有文件
        for filename in os.listdir(BASE_DIR):
            file_path = os.path.join(BASE_DIR, filename)
            if not os.path.isfile(file_path):
                continue
            # 筛选记忆相关文件
            is_system = False
            file_type = ""
            file_desc = ""
            # 1. 记忆库元数据文件（系统核心文件，禁止清理）
            if filename == "memory_meta.json":
                is_system = True
                file_type = "meta"
                file_desc = "记忆库元数据文件"
            # 2. 对话历史文件
            elif filename.startswith("latest_chat_history_") and filename.endswith(".json"):
                # 提取项目名
                project_part = filename[len("latest_chat_history_"):-len(".json")]
                if project_part == "default":
                    is_system = False
                    file_type = "global_history"
                    file_desc = "全局对话历史缓存"
                else:
                    is_system = False
                    file_type = "project_history"
                    file_desc = f"{project_part}项目对话历史缓存"
            else:
                # 非记忆相关文件跳过
                continue
            # 获取文件信息
            stat = os.stat(file_path)
            file_size = stat.st_size
            # 格式化文件大小
            if file_size < 1024:
                size_str = f"{file_size} B"
            elif file_size < 1024*1024:
                size_str = f"{file_size/1024:.1f} KB"
            else:
                size_str = f"{file_size/(1024*1024):.1f} MB"
            # 格式化修改时间
            modify_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
            file_list.append({
                "file_name": filename,
                "file_desc": file_desc,
                "file_size": size_str,
                "modify_time": modify_time,
                "is_system": is_system,
                "file_type": file_type
            })
        # 排序：系统文件在前，然后按修改时间倒序
        file_list.sort(key=lambda x: (not x["is_system"], x["modify_time"]), reverse=True)
        add_operation_log("记忆管理", "查询记忆文件列表成功")
        return {"code": 200, "data": file_list}
    except Exception as e:
        add_operation_log("记忆管理", f"查询记忆文件列表失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"查询记忆文件列表失败：{str(e)}")

@app.post("/api/memory/file/clear")
async def memory_file_clear(req: MemoryFileClearRequest):
    """清空指定项目记忆文件（对话历史缓存），仅允许清理项目级历史文件，禁止清理系统文件/记忆库文件"""
    try:
        file_name = req.file_name.strip()
        # 安全校验1：文件名不能包含路径分隔符，防止路径穿越
        if "/" in file_name or "\\" in file_name:
            return {"code": 400, "msg": "非法文件名，禁止路径穿越"}
        # 安全校验2:仅允许清理对话历史缓存文件（包含全局default历史+各项目历史），禁止清理memory_meta.json等系统核心文件
        if not re.match(r'^latest_chat_history_([a-zA-Z0-9\u4e00-\u9fa5_-]+)\.json$', file_name):
            return {"code": 403, "msg": "仅允许清理对话历史缓存文件，系统文件/记忆库元数据文件禁止清理"}
        file_path = os.path.join(BASE_DIR, file_name)
        # 安全校验3：校验文件确实在BASE_DIR目录下，防止路径穿越
        if os.path.commonpath([os.path.abspath(file_path), BASE_DIR]) != BASE_DIR:
            return {"code": 403, "msg": "非法文件路径，禁止操作"}
        # 安全校验4：文件必须存在
        if not os.path.exists(file_path) or not os.path.isfile(file_path):
            return {"code": 404, "msg": "文件不存在"}
        # 执行清空：写入空数组，不删除文件，仅清空内容，完全不影响记忆库
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump([], f, ensure_ascii=False, indent=2)
        # 提取项目名记录日志
        project_name = file_name[len("latest_chat_history_"):-len(".json")]
        add_operation_log("记忆管理", f"✅ 清空项目记忆文件【{project_name}】对话历史缓存成功，记忆库内容不受影响")
        return {"code": 200, "msg": f"已清空【{project_name}】项目的对话历史缓存，记忆库内容未受任何影响"}
    except Exception as e:
        add_operation_log("记忆管理", f"清空记忆文件失败：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"清空记忆文件失败：{str(e)}")
@app.get("/api/memory/list")
async def memory_list(page: int = 1, page_size: int = 20, keyword: str = "", only_not_synced: bool = False):
    # 兼容路径:同时查找_internal目录和exe同级目录，优先使用存在的记忆文件
    if getattr(_sys, 'frozen', False):
        candidate_paths = [
            os.path.join(BASE_DIR, "memory_meta.json"),
            os.path.join(_exe_dir, "memory_meta.json")
        ]
        memory_meta_path = next((p for p in candidate_paths if os.path.exists(p)), candidate_paths[0])
    else:
        memory_meta_path = os.path.join(BASE_DIR, "memory_meta.json")
    with open(memory_meta_path, "r", encoding="utf-8") as f:
        memory_data = json.load(f)
    memory_list = []
    for mid, item in memory_data.items():
        if only_not_synced and item.get("synced_to_lora", False):
            continue
        if keyword and keyword not in item["content"]:
            continue
        content_parts = item["content"].split("\n回答:", 1)
        query = content_parts[0].replace("用户问:", "") if len(content_parts) >=1 else ""
        response = content_parts[1].replace("回答:", "") if len(content_parts) >=2 else ""
        memory_list.append({
            "id": int(mid),
            "query": query,
            "response": response,
            "call_count": item.get("call_count", 0),
            "synced_to_lora": item.get("synced_to_lora", False),
            "create_time": item.get("create_time", time.strftime("%Y-%m-%d %H:%M")),
            "timestamp": item.get("timestamp", 0)
        })
    # 按创建时间戳倒序排列，最新记忆始终排在最前面
    # 兼容存量无timestamp的记忆条目，默认取0避免KeyError
    memory_list.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
    total = len(memory_list)
    start = (page-1)*page_size
    end = start + page_size
    page_memories = memory_list[start:end]
    return {"memories": page_memories, "total": total, "page": page, "page_size": page_size}

# -------------------------- 样本/训练/记忆接口（兼容原有业务） --------------------------
    page_memories = memory_list[start:end]
    return {"memories": page_memories, "total": total, "page": page, "page_size": page_size}

# ========== 召回实时观测台接口（只读旁路 + 人工两档标注） ==========
@app.get("/api/memory/recall/recent")
async def recall_recent(limit: int = 50):
    """拉取最近N次提问的召回快照（倒序最新在前），并合并已有人工标注，供观测台初始化"""
    evaluations = _load_recall_evaluations()
    snapshots = list(RECALL_LOG)[-limit:][::-1]
    result = []
    for snap in snapshots:
        item = dict(snap)
        item["evaluations"] = evaluations.get(snap["id"], {})
        result.append(item)
    return {"snapshots": result, "total": len(RECALL_LOG)}

@app.get("/api/memory/recall/stream")
async def recall_stream(request: Request):
    """召回观测台独立广播SSE:订阅池模式支持多页面同时连接，与对话SSE_CONNECTIONS完全隔离互不影响"""
    # 【FIX-SSE-DISCONNECT-001·B】request 由 FastAPI 自动注入，前端调用方式零影响
    global global_event_loop
    import asyncio
    global_event_loop = asyncio.get_running_loop()
    queue = asyncio.Queue(maxsize=100)
    RECALL_SUBSCRIBERS.add(queue)

    async def event_generator():
        try:
            # 连上立即推connected事件，前端据此点亮实时状态灯
            connected = json.dumps({"type": "connected", "time": time.strftime("%H:%M:%S")}, ensure_ascii=False)
            yield f"data: {connected}\n\n"
            while True:
                # 【FIX-SSE-DISCONNECT-001·B】主动断连检测，前端断开立即退出
                if await request.is_disconnected():
                    return
                get_task = asyncio.create_task(queue.get())
                done, pending = await asyncio.wait(
                    [get_task], timeout=30, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                if done:
                    snapshot = done.pop().result()
                    payload = json.dumps({"type": "recall_snapshot", "snapshot": snapshot}, ensure_ascii=False)
                    payload = payload.replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {payload}\n\n"
                else:
                    heartbeat = json.dumps({"type": "heartbeat"}).replace('\n', '\\n').replace('\r', '\\r')
                    yield f"data: {heartbeat}\n\n"
        except asyncio.CancelledError:
            pass
        except Exception as e:
            # 【FIX-SSE-DISCONNECT-001·C】客户端断连的协议级异常兜底（类名/模块名白名单）
            _ename = type(e).__name__
            _emod = type(e).__module__ or ""
            if _ename in ("LocalProtocolError", "ConnectionClosed", "ClientDisconnected", "ClientDisconnect") \
                    or _emod.startswith("h11") or _emod.startswith("uvicorn"):
                return
            # 非断连类真错误:打印上下文后上抛，绝不静默吞掉
            print(f"⚠️ 召回观测SSE连接异常断开: {str(e)}")
            raise
        finally:
            RECALL_SUBSCRIBERS.discard(queue)

    return EventSourceResponse(event_generator(), media_type="text/event-stream")

# -------------------------- 样本/训练/记忆接口（兼容原有业务） --------------------------

class RecallEvalRequest(BaseModel):
    snapshot_id: str
    memory_id: str
    label: int  # 1=👍相关 0=👎不相关，两档单选；重复提交同档视为取消标注

@app.post("/api/memory/recall/evaluate")
async def recall_evaluate(req: RecallEvalRequest):
    """保存人工两档标注（👍相关/👎不相关），按快照ID+记忆ID定位，持久化到recall_evaluations.json"""
    if req.label not in (0, 1):
        return {"success": False, "error": "label仅支持1(相关)或0(不相关)"}
    # 校验快照仍在缓冲窗口内，避免给已过期快照写标注
    if not any(s["id"] == req.snapshot_id for s in RECALL_LOG):
        return {"success": False, "error": "该观测记录已超出最近50条缓冲窗口，请重新观测后标注"}
    with RECALL_EVAL_LOCK:
        data = _load_recall_evaluations()
        snap_evals = data.setdefault(req.snapshot_id, {})
        key = str(req.memory_id)
        # 已存在相同标注则取消（toggle），否则覆盖为新档位
        if key in snap_evals and snap_evals[key].get("label") == req.label:
            snap_evals.pop(key, None)
            action = "cancelled"
        else:
            snap_evals[key] = {"label": req.label, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            action = "saved"
        if not snap_evals:
            data.pop(req.snapshot_id, None)
        _save_recall_evaluations(data)
    return {"success": True, "action": action}

@app.get("/api/memory/recall/stats")
async def recall_stats():
    """返回观测台量化指标:观测提问数、召回触发率、已标注条数、人工标注命中率（👍占比）"""
    total = len(RECALL_LOG)
    triggered = sum(1 for s in RECALL_LOG if s.get("triggered"))
    evaluations = _load_recall_evaluations()
    relevant = 0
    irrelevant = 0
    for snap_evals in evaluations.values():
        for ev in snap_evals.values():
            if ev.get("label") == 1:
                relevant += 1
            elif ev.get("label") == 0:
                irrelevant += 1
    evaluated = relevant + irrelevant
    return {
        "total_observations": total,
        "triggered_count": triggered,
        "trigger_rate": round(triggered / total * 100, 1) if total else 0.0,
        "evaluated_count": evaluated,
        "relevant_count": relevant,
        "irrelevant_count": irrelevant,
        "hit_rate": round(relevant / evaluated * 100, 1) if evaluated else None
    }

@app.delete("/api/memory/recall/clear")
async def recall_clear():
    """清空观测台时间线环形缓冲（不删除已持久化的人工标注）"""
    RECALL_LOG.clear()
    return {"success": True}

# -------------------------- RAG -------------------------

# 全局RAG构建状态变量
RAG_BUILD_STATUS = "idle"
RAG_BUILD_RESULT = {}

@app.get("/api/rag/build")
async def build_rag_index():
    """全量构建项目代码RAG索引"""
    global RAG_BUILD_STATUS, RAG_BUILD_RESULT
    if RAG_BUILD_STATUS == "running":
        return {"code": 400, "msg": "❌ RAG索引构建已经在运行中，请稍后再试"}
    RAG_BUILD_STATUS = "running"
    RAG_BUILD_RESULT = {}
    
    # 异步执行构建
    def run_build():
        global RAG_BUILD_STATUS, RAG_BUILD_RESULT
        try:
            # 先清空索引（含增量更新时间缓存），再全量重建:确保"重建"是真正的全量，且顺带清掉历史存量重复条目
            rag_manager.clear_index()
            result = rag_manager.build_full_index()
            RAG_BUILD_RESULT = result
            RAG_BUILD_STATUS = "success"
        except Exception as e:
            RAG_BUILD_RESULT = {"error": str(e)}
            RAG_BUILD_STATUS = "error"
    
    import threading
    threading.Thread(target=run_build, daemon=True).start()
    return {"code": 200, "msg": "✅ 全量RAG索引构建已启动，后台异步执行，不会阻塞服务"}
@app.get("/api/rag/build/status")
async def get_rag_build_status():
    """获取RAG索引构建状态"""
    global RAG_BUILD_STATUS, RAG_BUILD_RESULT
    return {
        "code": 200,
        "status": RAG_BUILD_STATUS,
        "result": RAG_BUILD_RESULT
    }

@app.post("/api/rag/build/project")
async def build_rag_index_for_project(request: Request):
    """项目级RAG增量入库:仅扫描指定项目目录（不清空全库），供文件仓库右键"RAG项目入库"使用

    与全库"清空+重建"的区别:绝不调用 clear_index()，避免把其它项目索引一并清空；
    build_full_index 自带路径级增量缓存（LAST_UPDATE_CACHE），已入库且未修改的文件会自动跳过，
    因此"复制新项目进仓库 → 右键入库"只会处理这个新目录，不会触发全库重编码。
    """
    data = await request.json()
    project_dir = (data.get("path") or "").strip()
    if not project_dir:
        return {"code": 400, "msg": "❌ 缺少项目路径参数"}
    # 路径基准统一:前端传来的是相对仓库根目录的相对路径（如"AI可视化数据"），
    # 直接 os.path.abspath 会以进程工作目录（免安装exe形态下为程序安装目录）解析，
    # 拼出程序安装目录下的假路径导致校验失败，故相对路径先与仓库根 REPOSITORY_PATH 拼接补全
    # 【SEC-02】路径基准统一 + 包含性校验:相对/绝对都收敛到仓库内，防止把项目切到任意目录
    try:
        _root_fallback = os.path.realpath(REPOSITORY_PATH)
        project_dir = safe_repo_path(project_dir, operation="read", must_exist=True) if str(project_dir or "").strip() else _root_fallback
    except HTTPException as _e:
        return {"code": 400, "msg": f"❌ 路径不合法:{_e.detail}"}
    norm_dir = os.path.normpath(os.path.abspath(project_dir)).replace("\\", "/")
    if not os.path.isdir(norm_dir):
        return {"code": 400, "msg": f"❌ 路径不存在或不是文件夹: {norm_dir}"}

    def run_project_build():
        try:
            rag_manager.build_full_index(root_dir=norm_dir)
        except Exception as _e:
            _exc_trace("rag_build_index", _e)

    import threading
    threading.Thread(target=run_project_build, daemon=True).start()
    return {"code": 200, "msg": f"✅ 项目「{os.path.basename(norm_dir)}」RAG入库已启动，后台异步执行"}

@app.get("/api/repo/backup")
async def repo_backup():
    """全库备份接口（预留实现）"""
    # TODO：后续实现全库压缩打包、下载功能
    return {"code": 200, "msg": "✅ 全库备份功能开发中，敬请期待"}
# 获取全局默认系统提示词
@app.get("/api/config/system_prompt")
async def get_system_prompt():
    with open(SYSTEM_PROMPT_CONFIG, "r", encoding="utf-8") as f:
        config = json.load(f)
    return {"code": 200, "data": config["default_prompt"]}

# 修改全局默认系统提示词
@app.post("/api/config/system_prompt")
async def update_system_prompt(request: Request):
    data = await request.json()
    new_prompt = data.get("prompt", "").strip()
    if not new_prompt:
        return {"code": 400, "msg": "提示词不能为空"}
    with open(SYSTEM_PROMPT_CONFIG, "w", encoding="utf-8") as f:
        json.dump({"default_prompt": new_prompt}, f, ensure_ascii=False, indent=2)
    add_operation_log("配置修改", "更新全局系统提示词")
    return {"code": 200, "msg": "✅ 全局系统提示词修改成功，下次对话自动生效"}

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
class PromptSaveRequest(BaseModel):
    tpl_id: str
    content: str

# 模板重置请求模型
class PromptResetRequest(BaseModel):
    tpl_id: str

# 获取所有Prompt模板
@app.get("/api/prompt/templates")
async def get_prompt_templates():
    tpls = load_prompt_tpl()
    return {"code": 200, "data": tpls}

# 保存Prompt模板
@app.post("/api/prompt/save")
async def save_prompt_template(req: PromptSaveRequest):
    tpls = load_prompt_tpl()
    # 查找系统模板
    found = False
    for tpl in tpls["system_templates"]:
        if tpl["id"] == req.tpl_id:
            tpl["content"] = req.content.strip()
            found = True
            break
    # 没找到查自定义模板
    if not found:
        for tpl in tpls["custom_templates"]:
            if tpl["id"] == req.tpl_id:
                tpl["content"] = req.content.strip()
                found = True
                break
    if not found:
        raise HTTPException(status_code=404, detail="模板不存在")
    # 写入文件
    with open(PROMPT_TPL_PATH, "w", encoding="utf-8") as f:
        json.dump(tpls, f, ensure_ascii=False, indent=2)
    add_operation_log("配置修改", f"修改Prompt模板：{req.tpl_id}")
    return {"code": 200, "msg": "模板保存成功"}

# -------------------------- 插件管理接口 --------------------------

# ===== 云端插件市场（MVP方案C:整仓archive分发，配置可改，不硬编码市场地址） =====
# 网络访问策略（2026-09-15用户拍板）:市场源/插件下载源不做域名白名单限制，允许任意网站
# 仅保留http/https协议校验，拦截file://、ftp://等非HTTP协议；200MB体积上限与zip-slip防护仍然生效
# 市场清单默认地址（公开仓库raw文件，匿名可访问）；可在config.json的plugin_market.manifest_url覆盖
DEFAULT_MARKET_MANIFEST_URL = "https://gitee.com/chen-bohan3000/ai-gzt-plugins/raw/main/market_manifest.json"
# 整仓archive下载体积上限（200MB），超过中止，防止异常超大响应占满磁盘
MARKET_ARCHIVE_MAX_BYTES = 200 * 1024 * 1024
# 清单内存缓存（避免每次打开市场页都请求远程），5分钟TTL
_plugin_market_cache = {"data": None, "ts": 0.0}
_PLUGIN_MARKET_CACHE_TTL = 300

def get_plugin_market_config() -> dict:
    """读取插件市场配置:config.json的plugin_market节点，缺省值兜底，不硬编码业务地址以外的内容"""
    cfg = load_config()
    market_cfg = cfg.get("plugin_market", {}) if isinstance(cfg.get("plugin_market"), dict) else {}
    return {
        "manifest_url": market_cfg.get("manifest_url") or DEFAULT_MARKET_MANIFEST_URL,
        "enabled": market_cfg.get("enabled", True)
    }

def _is_valid_http_url(url: str) -> bool:
    """校验市场请求URL:域名白名单已取消（允许任意网站），仅校验必须为http/https协议的合法URL"""
    return bool(re.match(r'^https?://[^/\s]+', url or ""))

def _compare_plugin_versions(v1: str, v2: str) -> int:
    """语义化版本号比较:返回-1(v1<v2)/0(相等)/1(v1>v2)；非标准版本号退化为字符串比较"""
    def parse(v):
        parts = re.findall(r'\d+', str(v or ""))
        return tuple(int(p) for p in parts[:3]) if parts else None
    p1, p2 = parse(v1), parse(v2)
    if p1 is None or p2 is None:
        return -1 if str(v1) < str(v2) else (1 if str(v1) > str(v2) else 0)
    # 补齐长度后按元组比较
    n = max(len(p1), len(p2))
    p1, p2 = p1 + (0,) * (n - len(p1)), p2 + (0,) * (n - len(p2))
    return -1 if p1 < p2 else (1 if p1 > p2 else 0)

def _safe_extract_zip(zip_path: str, target_dir: str) -> int:
    """
    统一安全解压函数:
    1. zip-slip防护:每个成员解压后的绝对路径必须落在target_dir内，拒绝../../路径穿越；
    2. 自动剥公共顶层目录:zip内所有文件若共享同一层顶层目录（如Gitee整仓包的ai-gzt-plugins-main/、
       手工打包多套的一层插件目录），自动剥掉，修复原extractall要求文件必须在zip根目录的隐患；
    返回成功解压的文件数。
    """
    import zipfile
    files = []
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            parts = [p for p in norm.split("/") if p and p not in (".", "..")]
            if parts:
                files.append((info, parts))
        if not files:
            raise ValueError("压缩包内没有可解压的文件")
        # 判断是否共享唯一公共顶层目录（全部成员首段相同且至少有成员路径>=2段才剥离）
        first_segments = {parts[0] for _, parts in files}
        has_nested = any(len(parts) >= 2 for _, parts in files)
        strip_top = len(first_segments) == 1 and has_nested
        target_abs = os.path.abspath(target_dir)
        os.makedirs(target_abs, exist_ok=True)
        count = 0
        for info, parts in files:
            rel_parts = parts[1:] if strip_top else parts
            if not rel_parts:
                continue
            dest_abs = os.path.abspath(os.path.join(target_abs, *rel_parts))
            # zip-slip核心校验:目标路径必须是target_dir的子路径
            if dest_abs != target_abs and not dest_abs.startswith(target_abs + os.sep):
                raise ValueError(f"压缩包存在非法路径，已拦截:{info.filename}")
            os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
            with zf.open(info) as src, open(dest_abs, "wb") as dst:
                dst.write(src.read())
            count += 1
    return count

class PluginInstallRequest(BaseModel):
    plugin_path: str # 本地插件路径/云端插件ID
    is_local: bool = True

class PluginOperateRequest(BaseModel):
    plugin_id: str
class PluginConfigSaveRequest(BaseModel):
    plugin_id: str
    config: Dict[str, Any]

def _get_plugin_audit(plugin_id: str) -> Dict[str, Any]:
    try:
        import plugin_audit
        return plugin_audit.get_audit(plugin_id)
    except Exception:
        return {}


class PluginGitInstallRequest(BaseModel):
    url: str
    ref: str = ""
    subdir: str = ""


@app.post("/api/plugin/install_git")
async def install_git_plugin(req: PluginGitInstallRequest):
    """从前端/开发触发的 Git 插件安装。"""
    try:
        import asyncio
        import plugin_tools
        msg = await asyncio.to_thread(plugin_tools.install_git, req.url, req.ref, req.subdir)
        return {"code": 200 if str(msg).startswith("✅") else 400, "msg": msg}
    except Exception as e:
        return {"code": 500, "msg": f"Git 插件安装失败: {e}"}


@app.post("/api/plugin/audit")
async def audit_plugin(req: PluginOperateRequest):
    """执行插件权限静态审查并返回报告。"""
    try:
        import asyncio
        import plugin_audit
        res = await asyncio.to_thread(plugin_audit.run_audit, req.plugin_id, True)
        _report = plugin_audit.format_report(res)
        # 【FIX-PLUGIN-AUDIT-POST-001】前端 post() 只取 payload.data；本接口原来只给 msg/audit，
        # 前端拿到 undefined 再取 .msg 会抛 TypeError（表现为"插件审查失败"）。
        # 补 data（保留 msg/audit 兼容旧调用），data 里带报告文本与审查结果。
        return {"code": 200, "msg": _report, "audit": res,
                "data": {"report": _report, "audit": res}}
    except Exception as e:
        return {"code": 500, "msg": f"插件审查失败: {e}"}


@app.post("/api/plugin/inspect")
async def inspect_plugin(req: PluginOperateRequest):
    """查看插件信息/审查状态。"""
    try:
        import plugin_audit
        return {"code": 200, "msg": plugin_audit.inspect_plugin(req.plugin_id)}
    except Exception as e:
        return {"code": 500, "msg": f"插件查看失败: {e}"}


@app.get("/api/plugin/list")
async def get_plugin_list():
    """获取所有已安装+可安装插件列表"""
    # 已安装插件
    installed = []
    for plugin_id, template in tool_template_manager._plugin_templates.items():
        config = template["plugin_config"]
        # 【FIX-PLUGIN-ENVFIELD-001】环境字段（只读，供前端卡片悬停提示）；取不到时保持空值，不影响列表
        _env = {"env_name": "", "env_req_count": 0}
        try:
            import plugin_envs as _pe_env
            _env = _pe_env.env_info(plugin_id)
        except Exception:
            _env = {"env_name": "", "env_req_count": 0}
        installed.append({
            "plugin_id": plugin_id,
            "name": config["name"],
            "description": config["description"],
            "version": config.get("version", "1.0.0"),
            "author": config.get("author", "未知"),
            "icon": config.get("icon", ""),
            "enabled": plugin_id in tool_template_manager._enabled_plugins,
            "permissions": config.get("permissions", []),
            "runtime": config.get("runtime", "python"),
            "api_version": config.get("api_version", "1"),
            "capabilities": config.get("capabilities", []),
            "compatibility": config.get("compatibility", {}),
            "source": config.get("source", {}),
            "config": config.get("config", []),
            "actions": config.get("actions", []),
            "audit": _get_plugin_audit(plugin_id),
            # 【FIX-PLUGIN-ENVFIELD-001】环境名 / 环境依赖数（无环境时 "" 与 0）
            "env_name": str(_env.get("env_name") or ""),
            "env_req_count": int(_env.get("env_req_count") or 0),
            "requires": list(_env.get("requires") or [])
        })
    # 可安装插件（后续扩展云端插件市场）
    available = []
    try:
        import external_manager
        external = external_manager.get_summary()
    except Exception as e:
        external = {"enabled": False, "error": f"读取外部插件管理器失败: {e}"}
    return {"code": 200, "data": {"installed": installed, "available": available,
                                   "external_manager": external}}

@app.get("/api/plugin/envs")
async def get_plugin_envs():
    """【FIX-PLUGIN-ENVFIELD-001】插件依赖环境池明细（只读，供前端悬停提示）。"""
    try:
        import plugin_envs as _pe_env
        data = _pe_env.list_envs_detail()
        return {"code": 200, "data": data}
    except Exception as e:
        return {"code": 500, "msg": f"读取插件环境池失败: {e}"}


@app.get("/api/plugin/external")
async def get_external_manager():
    """读取外部插件管理器状态（只读）。"""
@app.get("/api/plugin/external")
async def get_external_manager():
    """读取外部插件管理器状态（只读）。"""
    try:
        import external_manager
        return {"code": 200, "data": external_manager.get_summary()}
    except Exception as e:
        return {"code": 500, "msg": f"读取外部插件管理器失败: {e}"}


@app.post("/api/plugin/external/register")
async def register_external_manager():
    """把外部插件管理器注册为工作台 MCP Server。"""
    try:
        import external_manager
        msg = external_manager.register_mcp_server()
        return {"code": 200 if msg.startswith("✅") else 400, "msg": msg}
    except Exception as e:
        return {"code": 500, "msg": f"外部管理器接入失败: {e}"}


@app.post("/api/plugin/install")
async def install_plugin(req: PluginInstallRequest):
    """安装插件"""
    try:
        if req.is_local:
            # 本地插件:复制到plugins目录
            import shutil
            plugin_name = os.path.basename(req.plugin_path.rstrip(os.sep))
            target_path = os.path.join(tool_template_manager.PLUGIN_DIR, plugin_name)
            shutil.copytree(req.plugin_path, target_path)
            # 重新加载插件
            tool_template_manager.load_plugins()
            add_operation_log("插件管理", f"✅ 安装插件成功:{plugin_name}")
            return {"code": 200, "msg": "插件安装成功"}
        else:
            # 云端插件统一走独立的市场安装接口（支持整仓archive分发），旧入口给出明确引导
            return {"code": 400, "msg": "请使用插件市场「可安装」列表中的安装按钮（接口:/api/plugin/market/install）"}
    except Exception as e:
        return {"code": 500, "msg": f"安装失败:{str(e)}"}

class MarketInstallRequest(BaseModel):
    plugin_id: str # 云端市场插件ID

def _fetch_market_manifest(force_refresh: bool = False) -> dict:
    """
    拉取云端插件市场清单（同步阻塞函数，调用方须用asyncio.to_thread包裹）:
    5分钟内存缓存，force_refresh=True跳过缓存；域名白名单校验；返回manifest字典。
    """
    import requests
    now = time.time()
    if not force_refresh and _plugin_market_cache["data"] is not None:
        if now - _plugin_market_cache["ts"] < _PLUGIN_MARKET_CACHE_TTL:
            return _plugin_market_cache["data"]
    cfg = get_plugin_market_config()
    if not cfg.get("enabled", True):
        raise ValueError("插件市场已在配置中关闭（plugin_market.enabled=false）")
    url = cfg["manifest_url"]
    # 域名白名单已取消（允许任意网站），仅做http/https协议校验
    if not _is_valid_http_url(url):
        raise ValueError("插件市场清单地址必须是http/https开头的合法URL，已中止请求")
    resp = requests.get(url, timeout=10, headers={"User-Agent": "AI-GZT-PluginMarket/1.0"})
    resp.raise_for_status()
    manifest = resp.json()
    # 清单结构基础校验
    if not isinstance(manifest, dict) or not isinstance(manifest.get("plugins"), list):
        raise ValueError("市场清单格式无效:缺少plugins数组")
    for p in manifest["plugins"]:
        if not p.get("plugin_id") or not p.get("version"):
            raise ValueError("市场清单存在缺少plugin_id/version的插件条目")
    _plugin_market_cache["data"] = manifest
    _plugin_market_cache["ts"] = now
    return manifest

@app.get("/api/plugin/market/list")
async def get_market_plugin_list(force: bool = False):
    """获取云端市场插件清单，与本地已安装列表按plugin_id合并，输出未安装/可更新/已最新三态"""
    import asyncio
    try:
        manifest = await asyncio.to_thread(_fetch_market_manifest, force)
        # 本地已安装插件版本映射
        installed_versions = {
            pid: tpl["plugin_config"].get("version", "1.0.0")
            for pid, tpl in tool_template_manager._plugin_templates.items()
        }
        plugins = []
        for p in manifest["plugins"]:
            item = dict(p)
            pid = item["plugin_id"]
            installed_ver = installed_versions.get(pid)
            if installed_ver is None:
                item["status"] = "not_installed"
            elif _compare_plugin_versions(item["version"], installed_ver) > 0:
                item["status"] = "update_available"
                item["installed_version"] = installed_ver
            else:
                item["status"] = "installed"
                item["installed_version"] = installed_ver
            plugins.append(item)
        return {"code": 200, "data": {
            "market_name": manifest.get("market_name", "云端插件市场"),
            "distribution": manifest.get("distribution", ""),
            "updated_at": manifest.get("updated_at", ""),
            "plugins": plugins,
            "count": len(plugins)
        }}
    except Exception as e:
        # 市场拉取失败不影响已安装Tab，前端据此显示明确错误
        return {"code": 502, "msg": f"无法获取云端插件清单:{str(e)}"}
# 市场逐文件下载防护:单插件文件数上限，防止异常清单/递归失控
MARKET_PLUGIN_MAX_FILES = 500

def _parse_repo_info_from_manifest(manifest: dict) -> dict:
    """解析市场仓库信息:优先清单显式repo_url/ref，缺省从manifest_url推导，适配Gitee匿名contents API+raw通道"""
    cfg = get_plugin_market_config()
    manifest_url = cfg.get("manifest_url", "")
    repo_url = (manifest.get("repo_url") or "").rstrip("/")
    ref = manifest.get("ref") or "main"
    if not repo_url:
        # 形如 https://gitee.com/{owner}/{repo}/raw/{ref}/market_manifest.json
        m = re.match(r'^(https?://[^/]+/[^/]+/[^/]+)/raw/([^/]+)/', manifest_url)
        if m:
            repo_url, ref = m.group(1).rstrip("/"), m.group(2)
    if not repo_url:
        raise ValueError("市场清单缺少repo_url，且无法从manifest_url推导仓库地址")
    m = re.match(r'^(https?://[^/]+)/(.+?)(?:\.git)?$', repo_url)
    if not m:
        raise ValueError("市场清单repo_url格式无效")
    origin, slug = m.group(1), m.group(2).strip("/")
    return {
        "origin": origin,
        "slug": slug,
        "ref": ref,
        "raw_base": f"{repo_url}/raw/{ref}",
        "contents_api": f"{origin}/api/v5/repos/{slug}/contents",
    }

def _download_market_plugin_files(plugin_id: str, dest_parent_dir: str, manifest: dict) -> str:
    """
    方案C修复版（2026-09-15）:Gitee整仓archive端点对非浏览器会话返回405/HTML导致"File is not a zip file"，
    改用匿名contents API递归列出目标插件子目录 + raw地址逐文件下载，在临时目录还原插件结构。
    三重防护:文件数上限MARKET_PLUGIN_MAX_FILES、总体积上限MARKET_ARCHIVE_MAX_BYTES、路径穿越校验。
    返回还原后的插件目录绝对路径。
    """
    import requests
    repo = _parse_repo_info_from_manifest(manifest)
    dest_dir = os.path.abspath(os.path.join(dest_parent_dir, plugin_id))
    os.makedirs(dest_dir, exist_ok=True)
    api_headers = {"User-Agent": "AI-GZT-PluginMarket/1.0", "Accept": "application/json"}
    collected = []  # (插件内相对路径posix, 下载URL)
    queue = [plugin_id]
    visited = set()
    while queue:
        rel_dir = queue.pop(0)
        if rel_dir in visited:
            continue
        visited.add(rel_dir)
        api_url = f"{repo['contents_api']}/{rel_dir}?ref={repo['ref']}"
        resp = requests.get(api_url, timeout=30, headers=api_headers)
        if resp.status_code == 404:
            raise ValueError(f"远程仓库中不存在插件目录:{plugin_id}")
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            raise ValueError("市场仓库目录接口返回格式无效")
        for it in items:
            typ, path = it.get("type"), it.get("path") or ""
            # 路径规范化:拒绝..穿越，且只接受plugin_id前缀内的条目
            parts = [p for p in path.replace("\\", "/").lstrip("/").split("/") if p and p not in (".", "..")]
            if not parts or parts[0] != plugin_id:
                continue
            safe_rel = "/".join(parts)
            if typ == "dir":
                queue.append(safe_rel)
            elif typ == "file":
                if len(collected) >= MARKET_PLUGIN_MAX_FILES:
                    raise ValueError(f"插件文件数超过{MARKET_PLUGIN_MAX_FILES}上限，已中止下载")
                dl = it.get("download_url") or f"{repo['raw_base']}/{safe_rel}"
                if not _is_valid_http_url(dl):
                    raise ValueError(f"文件下载地址非法:{safe_rel}")
                collected.append((safe_rel, dl))
    if not collected:
        raise ValueError(f"远程插件目录为空:{plugin_id}")
    # 逐文件下载并按原目录结构写入临时目录
    total_bytes = 0
    for safe_rel, dl in collected:
        r = requests.get(dl, timeout=60, headers={"User-Agent": "AI-GZT-PluginMarket/1.0"})
        r.raise_for_status()
        content = r.content
        total_bytes += len(content)
        if total_bytes > MARKET_ARCHIVE_MAX_BYTES:
            raise ValueError("插件总体积超过200MB上限，已中止下载")
        rel_parts = safe_rel.split("/")[1:]  # 去掉首段plugin_id，dest_dir本身已以plugin_id命名
        target_abs = os.path.abspath(os.path.join(dest_dir, *rel_parts))
        if target_abs != dest_dir and not target_abs.startswith(dest_dir + os.sep):
            raise ValueError(f"非法文件路径，已拦截:{safe_rel}")
        os.makedirs(os.path.dirname(target_abs), exist_ok=True)
        with open(target_abs, "wb") as f:
            f.write(content)
    return dest_dir

def _install_market_plugin(plugin_id: str) -> dict:
    """
    从云端市场安装/更新单个插件（同步阻塞函数，路由层用asyncio.to_thread包裹）:
    方案C修复版——contents API递归列目录+raw逐文件下载（Gitee archive端点匿名返回405/HTML）；
    全程http/https协议校验+文件数/总体积上限+路径穿越防护+plugin.json校验。
    """
    import requests
    import shutil
    import tempfile
    manifest = _fetch_market_manifest(False)
    plugin_info = next((p for p in manifest["plugins"] if p.get("plugin_id") == plugin_id), None)
    if not plugin_info:
        return {"code": 404, "msg": f"市场清单中不存在插件:{plugin_id}"}
    # 下载方式:插件级download_url独立zip包（未来Release形态）优先；缺省走仓库contents API逐文件通道
    plugin_pkg_url = plugin_info.get("download_url")
    tmp_zip = None
    tmp_extract_dir = None
    try:
        if plugin_pkg_url:
            # 独立zip包通道（预留）:http/https协议校验→流式下载(200MB上限)→安全解压(防zip-slip)
            if not _is_valid_http_url(plugin_pkg_url):
                return {"code": 400, "msg": "下载地址必须是http/https开头的合法URL，已中止下载"}
            with requests.get(plugin_pkg_url, stream=True, timeout=30,
                              headers={"User-Agent": "AI-GZT-PluginMarket/1.0"}) as resp:
                resp.raise_for_status()
                # 下载内容必须是zip，拦截HTML错误页（历史BUG:Gitee返回HTML导致File is not a zip file）
                ctype = (resp.headers.get("Content-Type") or "").lower()
                fd, tmp_zip = tempfile.mkstemp(suffix=".zip", prefix="aigt_plugin_")
                total = 0
                with os.fdopen(fd, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > MARKET_ARCHIVE_MAX_BYTES:
                            raise ValueError("插件包超过200MB体积上限，已中止下载")
                        f.write(chunk)
                if total < 2 or (total >= 2 and open(tmp_zip, "rb").read(2) != b"PK"):
                    raise ValueError("下载内容不是有效的zip包（远程可能返回了错误页面），已中止安装")
            tmp_extract_dir = tempfile.mkdtemp(prefix="aigt_plugin_extract_")
            _safe_extract_zip(tmp_zip, tmp_extract_dir)
            src_plugin_dir = os.path.join(tmp_extract_dir, plugin_id)
        else:
            # 默认通道:contents API递归列目录+raw逐文件下载，规避Gitee archive端点匿名405/HTML问题
            tmp_extract_dir = tempfile.mkdtemp(prefix="aigt_plugin_extract_")
            src_plugin_dir = _download_market_plugin_files(plugin_id, tmp_extract_dir, manifest)
        src_manifest_path = os.path.join(src_plugin_dir, "plugin.json")
        if not os.path.isfile(src_manifest_path):
            return {"code": 400, "msg": f"插件包中未找到{plugin_id}/plugin.json，安装中止"}
        with open(src_manifest_path, "r", encoding="utf-8") as f:
            pcfg = json.load(f)
        # 4.校验plugin.json必填字段与ID一致性
        for field in ("plugin_id", "name", "description", "parameters", "entry"):
            if field not in pcfg:
                return {"code": 400, "msg": f"插件plugin.json缺少必填字段:{field}"}
        if pcfg["plugin_id"] != plugin_id:
            return {"code": 400, "msg": f"插件ID不一致:目录为{plugin_id}，plugin.json为{pcfg['plugin_id']}"}
        # 5.备份旧版user_config.json（更新不丢配置），清理旧目录后移入新版
        target_dir = os.path.join(tool_template_manager.PLUGIN_DIR, plugin_id)
        user_config_backup = None
        if os.path.isdir(target_dir):
            old_user_cfg = os.path.join(target_dir, "user_config.json")
            if os.path.isfile(old_user_cfg):
                fd2, user_config_backup = tempfile.mkstemp(suffix=".json", prefix="aigt_usercfg_")
                with os.fdopen(fd2, "wb") as dst, open(old_user_cfg, "rb") as src:
                    dst.write(src.read())
            shutil.rmtree(target_dir)
        os.makedirs(tool_template_manager.PLUGIN_DIR, exist_ok=True)
        shutil.move(src_plugin_dir, target_dir)
        if user_config_backup:
            shutil.copy2(user_config_backup, os.path.join(target_dir, "user_config.json"))
        # 6.热重载并确认插件确实加载成功
        tool_template_manager.load_plugins()
        if plugin_id not in tool_template_manager._plugin_templates:
            return {"code": 500, "msg": "文件安装完成但插件加载失败，请检查插件依赖是否安装完整"}
        add_operation_log("插件管理", f"✅ 云端市场安装插件成功:{plugin_id} v{plugin_info.get('version')}")
        return {"code": 200, "msg": f"插件[{plugin_info.get('name', plugin_id)}]安装成功"}
    finally:
        # 7.无条件清理临时文件与临时解压目录
        if tmp_zip and os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except Exception as _e:
                _exc_trace("plugin_tmp_zip_cleanup", _e)
        if tmp_extract_dir and os.path.exists(tmp_extract_dir):
            try:
                shutil.rmtree(tmp_extract_dir)
            except Exception as _e:
                _exc_trace("plugin_tmp_dir_cleanup", _e)

@app.post("/api/plugin/market/install")
async def install_market_plugin(req: MarketInstallRequest):
    """从云端插件市场安装/更新插件（阻塞IO放线程池，不卡事件循环）"""
    import asyncio
    try:
        result = await asyncio.to_thread(_install_market_plugin, req.plugin_id)
        try:
            if (result or {}).get("code") == 200:
                import plugin_audit
                plugin_audit.run_audit(req.plugin_id, True)
        except Exception as _e:
            _exc_trace("market_plugin_audit", _e)
        return result
    except Exception as e:
        return {"code": 500, "msg": f"安装失败:{str(e)}"}

@app.post("/api/plugin/install/local")
async def install_local_plugin(plugin_file: UploadFile = File(...)):
    """上传本地zip插件包安装（统一走_safe_extract_zip安全解压，防zip-slip并自动剥顶层目录）"""
    try:
        import shutil
        import tempfile
        # 1.上传内容写入临时zip（不使用用户文件名拼路径，避免文件名注入/中文路径问题）
        fd, temp_zip = tempfile.mkstemp(suffix=".zip", prefix="aigt_upload_")
        with os.fdopen(fd, "wb") as f:
            f.write(await plugin_file.read())
        # 2.安全解压到临时目录（zip-slip路径穿越校验+自动剥公共顶层目录）
        temp_extract_dir = tempfile.mkdtemp(prefix="aigt_upload_extract_")
        try:
            _safe_extract_zip(temp_zip, temp_extract_dir)
            # 3.读取plugin.json确定真实插件ID，不再用zip文件名作为安装目录名
            manifest_path = os.path.join(temp_extract_dir, "plugin.json")
            if not os.path.isfile(manifest_path):
                return {"code": 400, "msg": "压缩包根目录缺少plugin.json，请确认打包结构（插件文件需在zip根目录或同一层目录内）"}
            with open(manifest_path, "r", encoding="utf-8") as mf:
                pcfg = json.load(mf)
            plugin_name = pcfg.get("plugin_id")
            if not plugin_name or not all(k in pcfg for k in ("name", "description", "parameters", "entry")):
                return {"code": 400, "msg": "plugin.json缺少必填字段（plugin_id/name/description/parameters/entry）"}
            # 4.备份旧版user_config.json，更新安装不丢用户配置
            target_path = os.path.join(tool_template_manager.PLUGIN_DIR, plugin_name)
            user_config_backup = None
            if os.path.isdir(target_path):
                old_cfg = os.path.join(target_path, "user_config.json")
                if os.path.isfile(old_cfg):
                    fd2, user_config_backup = tempfile.mkstemp(suffix=".json", prefix="aigt_usercfg_")
                    with os.fdopen(fd2, "wb") as dst, open(old_cfg, "rb") as src:
                        dst.write(src.read())
                shutil.rmtree(target_path)
            os.makedirs(tool_template_manager.PLUGIN_DIR, exist_ok=True)
            shutil.move(temp_extract_dir, target_path)
            temp_extract_dir = None
            if user_config_backup:
                shutil.copy2(user_config_backup, os.path.join(target_path, "user_config.json"))
            # 5.重新加载插件并确认加载成功
            tool_template_manager.load_plugins()
            if plugin_name not in tool_template_manager._plugin_templates:
                return {"code": 500, "msg": "文件解压完成但插件加载失败，请检查plugin.json与插件依赖"}
            add_operation_log("插件管理", f"✅ 上传安装插件成功:{plugin_name}")
            try:
                import plugin_audit
                plugin_audit.run_audit(plugin_name, True)
            except Exception as _e:
                if not isinstance(_e, ModuleNotFoundError):
                    _exc_trace("opt_import", _e)
            return {"code": 200, "msg": "插件安装成功"}
        finally:
            # 6.无条件清理临时文件
            if os.path.exists(temp_zip):
                try:
                    os.remove(temp_zip)
                except Exception as _e:
                    _exc_trace("folder_tmp_zip_cleanup", _e)
            if temp_extract_dir and os.path.exists(temp_extract_dir):
                try:
                    shutil.rmtree(temp_extract_dir)
                except Exception as _e:
                    _exc_trace("folder_tmp_dir_cleanup", _e)
    except Exception as e:
        return {"code": 500, "msg": f"安装失败:{str(e)}"}
@app.post("/api/plugin/install/folder")
async def install_plugin_folder(request: Request, plugin_name: str = Form(...), file_count: int = Form(...)):
    """上传本地插件文件夹安装"""
    try:
        import shutil
        target_path = os.path.join(tool_template_manager.PLUGIN_DIR, plugin_name)
        # 清理旧版本
        if os.path.exists(target_path):
            shutil.rmtree(target_path)
        os.makedirs(target_path, exist_ok=True)
        # 保存所有文件
        for i in range(file_count):
            file = await request.form()
            uploaded_file = file.get(f"file_{i}")
            relative_path = file.get(f"path_{i}")
            # 构建完整路径
            full_path = os.path.join(target_path, relative_path)
            # 创建父目录
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            # 写入文件
            with open(full_path, "wb") as f:
                f.write(await uploaded_file.read())
        # 重新加载插件
        tool_template_manager.load_plugins()
        add_operation_log("插件管理", f"✅ 上传文件夹安装插件成功:{plugin_name}")
        try:
            import plugin_audit
            plugin_audit.run_audit(plugin_name, True)
        except Exception as _e:
            if not isinstance(_e, ModuleNotFoundError):
                _exc_trace("opt_import", _e)
        return {"code": 200, "msg": "插件安装成功"}
    except Exception as e:
        return {"code": 500, "msg": f"安装失败:{str(e)}"}

@app.post("/api/plugin/uninstall")
async def uninstall_plugin(req: PluginOperateRequest):
    """卸载插件"""
    try:
        config = tool_template_manager.get_plugin_config(req.plugin_id)
        if not config:
            return {"code": 404, "msg": "插件不存在"}
        plugin_dir = os.path.join(tool_template_manager.PLUGIN_DIR, req.plugin_id)
        import shutil
        shutil.rmtree(plugin_dir)
        # 【FIX-PLUGIN-ENVPOOL-001】卸载时释放环境归属；无人使用的环境连目录一起清理
        _env_note = ""
        try:
            import plugin_envs as _pe
            _env_note = _pe.release_env(req.plugin_id)
        except Exception as _e:
            _env_note = f"环境清理跳过: {str(_e)[:80]}"
        tool_template_manager.load_plugins()
        add_operation_log("插件管理", f"✅ 卸载插件成功:{req.plugin_id}" + (f"（{_env_note}）" if _env_note else ""))
        return {"code": 200, "msg": "插件卸载成功"}
    except Exception as e:
        return {"code": 500, "msg": f"卸载失败:{str(e)}"}

@app.post("/api/plugin/enable")
async def enable_plugin(req: PluginOperateRequest):
    """启用插件"""
    if req.plugin_id in tool_template_manager._plugin_templates:
        tool_template_manager.set_plugin_enabled(req.plugin_id, True)
        # 【FIX-PLUGIN-ENVPOOL-001】启用时保证依赖环境就绪(requires 为空 → 纯标准库插件，不建环境)
        _env_msg = ""
        _env_ok = True
        try:
            import plugin_envs as _pe
            _r = _pe.ensure_env(req.plugin_id, tool_template_manager.get_plugin_config(req.plugin_id) or {})
            _env_ok = bool(_r.get("ok"))
            _env_msg = str(_r.get("msg") or "")
        except Exception as _e:
            _env_ok = False
            _env_msg = f"环境池异常: {str(_e)[:100]}"
        if not _env_ok:
            return {"code": 200, "msg": f"插件已启用，但依赖环境未就绪: {_env_msg}"}
        return {"code": 200, "msg": "插件已启用" + (f"（{_env_msg}）" if _env_msg else "")}
    return {"code": 404, "msg": "插件不存在"}

@app.post("/api/plugin/disable")
async def disable_plugin(req: PluginOperateRequest):
    """禁用插件"""
    if req.plugin_id in tool_template_manager._plugin_templates:
        tool_template_manager.set_plugin_enabled(req.plugin_id, False)
        return {"code": 200, "msg": "插件已禁用"}
    return {"code": 404, "msg": "插件不存在"}
@app.get("/api/plugin/config")
async def get_plugin_config(plugin_id: str):
    """获取插件的配置定义+当前用户配置值（每次请求强制读取磁盘最新配置，禁用内存缓存）"""
    plugin_config = tool_template_manager.get_plugin_config(plugin_id)
    if not plugin_config:
        return {"code":404, "msg":"插件不存在"}
    # 每次请求强制读取磁盘上的用户配置文件，不使用内存缓存
    user_config_path = os.path.join(tool_template_manager.PLUGIN_DIR, plugin_id, "user_config.json")
    user_config = {}
    if os.path.exists(user_config_path):
        try:
            with open(user_config_path, "r", encoding="utf-8") as f:
                user_config = json.load(f)
        except (OSError, ValueError) as _e:
            _exc_trace("plugin_user_config_read", _e)
    # 实时合并默认配置+用户最新配置，确保返回的是磁盘最新内容
    default_config = {}
    for config_item in plugin_config.get("config", []):
        if "key" in config_item and "default" in config_item:
            default_config[config_item["key"]] = config_item["default"]
    # 用户配置覆盖默认值
    current_config = {**default_config, **user_config}
    # 设置响应头禁用浏览器缓存，确保前端每次都拿到最新数据
    response = JSONResponse(content={"code":200, "data": {
        "config_definition": plugin_config.get("config", []),
        "current_config": current_config,
        "support_test": plugin_config.get("support_test", False)
    }})
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.post("/api/plugin/config/save")
async def save_plugin_config(req: PluginConfigSaveRequest):
    """保存用户修改的插件配置"""
    plugin_config = tool_template_manager.get_plugin_config(req.plugin_id)
    if not plugin_config:
        return {"code":404, "msg":"插件不存在"}
    # 校验配置项合法性，只允许修改plugin.json中预定义的配置字段
    allowed_keys = [item["key"] for item in plugin_config.get("config", [])]
    # 清理所有字符串配置的前后空白字符（空格/制表符/换行），避免用户复制时带多余字符
    filtered_config = {}
    for k, v in req.config.items():
        if k in allowed_keys:
            if isinstance(v, str):
                filtered_config[k] = v.strip()
            else:
                filtered_config[k] = v
    # 保存到用户配置文件
    user_config_path = os.path.join(tool_template_manager.PLUGIN_DIR, req.plugin_id, "user_config.json")
    try:
        with open(user_config_path, "w", encoding="utf-8") as f:
            json.dump(filtered_config, f, ensure_ascii=False, indent=2)
        # 重新加载插件配置，即时生效不用重启
        tool_template_manager.load_plugins()
        # 清理插件模块缓存，下次执行自动读取最新配置
        import sys
        plugin_module_name = f"plugin_{req.plugin_id}"
        if plugin_module_name in sys.modules:
            del sys.modules[plugin_module_name]
        add_operation_log("插件管理", f"✅ 保存插件{req.plugin_id}配置成功")
        return {"code":200, "msg":"配置保存成功，即时生效"}
    except Exception as e:
        return {"code":500, "msg":f"保存失败:{str(e)}"}
@app.post("/api/plugin/test")
async def test_plugin_connection(req: PluginOperateRequest):
    """测试插件连接（仅支持标记了support_test: true的插件）"""
    plugin_config = tool_template_manager.get_plugin_config(req.plugin_id)
    if not plugin_config:
        return {"code":404, "msg":"插件不存在"}
    if not plugin_config.get("support_test", False):
        return {"code":400, "msg":"该插件不支持连接测试功能"}
    try:
        # 动态加载插件模块，调用test_connection方法
        import importlib.util
        import sys
        plugin_path = os.path.join(tool_template_manager.PLUGIN_DIR, req.plugin_id, plugin_config["entry"])
        if not os.path.exists(plugin_path):
            return {"code":500, "msg":"插件入口文件不存在"}
        plugin_module_name = f"plugin_{req.plugin_id}"
        if plugin_module_name in sys.modules:
            del sys.modules[plugin_module_name]
        spec = importlib.util.spec_from_file_location(plugin_module_name, plugin_path)
        plugin_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin_module)
        # 注入最新配置
        plugin_module.plugin_config = plugin_config["merged_config"]
        # 调用测试连接方法
        if hasattr(plugin_module, "test_connection"):
            success, msg = plugin_module.test_connection()
            if success:
                add_operation_log("插件管理", f"✅ 插件{req.plugin_id}连接测试成功:{msg}")
                return {"code":200, "msg":msg}
            else:
                add_operation_log("插件管理", f"❌ 插件{req.plugin_id}连接测试失败:{msg}", "error")
                return {"code":500, "msg":msg}
        else:
            return {"code":400, "msg":"插件未实现test_connection方法"}
    except Exception as e:
        add_operation_log("插件管理", f"❌ 插件{req.plugin_id}连接测试异常:{str(e)}", "error")
        return {"code":500, "msg":f"测试异常:{str(e)}"}

class PluginActionRequest(BaseModel):
    plugin_id: str
    action_key: str

@app.post("/api/plugin/action")
async def execute_plugin_action(req: PluginActionRequest):
    """执行插件自定义操作（启动/停止/查询状态等卡片按钮触发）"""
    plugin_config = tool_template_manager.get_plugin_config(req.plugin_id)
    if not plugin_config:
        return {"code":404, "msg":"插件不存在"}
    # 校验action_key合法性
    valid_actions = [action.get("key") for action in plugin_config.get("actions", [])]
    if req.action_key not in valid_actions:
        return {"code":400, "msg":f"非法操作，插件未定义该操作:{req.action_key}"}
    try:
        # 动态加载最新插件代码
        import importlib.util
        import sys
        plugin_path = os.path.join(tool_template_manager.PLUGIN_DIR, req.plugin_id, plugin_config["entry"])
        if not os.path.exists(plugin_path):
            return {"code":500, "msg":"插件入口文件不存在"}
        plugin_module_name = f"plugin_{req.plugin_id}"
        if plugin_module_name in sys.modules:
            del sys.modules[plugin_module_name]
        spec = importlib.util.spec_from_file_location(plugin_module_name, plugin_path)
        plugin_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin_module)
        # 注入最新用户配置
        plugin_module.plugin_config = plugin_config["merged_config"]
        # 调用插件统一操作处理方法
        if hasattr(plugin_module, "handle_action"):
            success, result = plugin_module.handle_action(req.action_key)
            if success:
                add_operation_log("插件操作", f"✅ 执行插件【{plugin_config['name']}】操作【{req.action_key}】成功:{result}")
                return {"code":200, "msg":result}
            else:
                add_operation_log("插件操作", f"❌ 执行插件【{plugin_config['name']}】操作【{req.action_key}】失败:{result}", "error")
                return {"code":500, "msg":result}
        else:
            return {"code":400, "msg":"插件未实现handle_action方法，不支持自定义操作"}
    except Exception as e:
        add_operation_log("插件操作", f"❌ 执行插件【{plugin_config['name']}】操作【{req.action_key}】异常:{str(e)}", "error")
        return {"code":500, "msg":f"操作执行异常:{str(e)}"}

# 插件生成接口
class PluginGenerateRequest(BaseModel):
    plugin_info: Dict[str, Any]
    config_list: Optional[List[Dict[str, Any]]] = None
    param_list: Optional[List[Dict[str, Any]]] = None
    permission: str = "none"
    # 插件开发默认目录复用统一仓库默认路径（Windows为D:/AI仓库文件夹），避免两处默认值不一致
    save_dir: str = os.path.join(get_default_repository_path(), "插件开发").replace("\\", "/")
    preset_template_id: Optional[str] = None

# 插件预制模板接口
@app.get("/api/plugin/templates")
async def get_plugin_templates():
    """获取所有预制插件模板列表，前端插件开发页面直接调用，错误模板自动跳过，永远返回成功避免前端加载失败"""
    try:
        templates = tool_template_manager.get_preset_template_list()
        return {"code": 200, "data": templates if templates else []}
    except Exception as e:
        print(f"❌ 获取模板列表异常:{str(e)}")
        return {"code": 200, "data": []}

# 插件预览接口
class PluginPreviewRequest(BaseModel):
    plugin_info: Dict[str, Any]
    config_list: Optional[List[Dict[str, Any]]] = None
    param_list: Optional[List[Dict[str, Any]]] = None
    permission: str = "none"
    preset_template_id: Optional[str] = None

@app.post("/api/plugin/preview")
async def preview_plugin(req: PluginPreviewRequest):
    """预览插件生成的代码内容，不写入文件"""
    try:
        # 临时目录生成插件后读取内容返回，自动清理
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            result = tool_template_manager.generate_plugin_template(
                plugin_info=req.plugin_info,
                config_list=req.config_list,
                param_list=req.param_list,
                permission=req.permission,
                save_dir=temp_dir,
                preset_template_id=req.preset_template_id
            )
            if not result["success"]:
                return {"code": 400, "msg": result["msg"]}
            # 读取所有生成的文件内容
            content = {}
            for file_path in result["files"]:
                with open(file_path, "r", encoding="utf-8") as f:
                    file_name = os.path.basename(file_path)
                    content[file_name] = f.read()
            return {"code": 200, "data": content}
    except Exception as e:
        return {"code": 500, "msg": f"预览生成失败:{str(e)}"}
@app.post("/api/plugin/generate")
async def generate_plugin(req: PluginGenerateRequest):
    """一键生成符合规范的插件模板"""
    try:
        result = tool_template_manager.generate_plugin_template(
            plugin_info=req.plugin_info,
            config_list=req.config_list,
            param_list=req.param_list,
            permission=req.permission,
            save_dir=req.save_dir,
            preset_template_id=req.preset_template_id
        )
        if result["success"]:
            # 重新加载插件列表，生成的插件直接出现在已安装列表
            tool_template_manager.load_plugins()
            add_operation_log("插件管理", result["msg"])
            return {"code": 200, "msg": result["msg"], "data": result["files"]}
        else:
            return {"code": 400, "msg": result["msg"]}
    except Exception as e:
        add_operation_log("插件管理", f"❌ 生成插件失败:{str(e)}", "error")
        return {"code": 500, "msg": f"生成插件失败:{str(e)}"}
# ===================================================
@app.post("/api/browser/open")
async def open_browser(request: BrowserOpenRequest):
    """启动内置浏览器并打开指定URL"""
    from main import browser_window
    browser_window.load_url(request.url)
    browser_window.show()
    return {"code": 200, "msg": "浏览器已启动"}
# ========================== 定时任务管理接口 ==========================
@app.get("/api/scheduler/reports")
async def scheduler_reports(range: str = "all", date: str = "", limit: int = 200):
    try:
        import task_reports as _tr
        return {"code": 200, "data": _tr.list_reports(limit=limit, range_=range, date=date)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取报告失败: {e}")


@app.post("/api/scheduler/reports/cleanup")
async def scheduler_reports_cleanup(payload: dict = None):
    try:
        import task_reports as _tr
        days = int((payload or {}).get("days") or 30)
        return {"code": 200, "msg": _tr.cleanup_reports(days)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理报告失败: {e}")


@app.get("/api/scheduler/reports/{filename}")
async def scheduler_report_detail(filename: str):
    try:
        import task_reports as _tr
        return {"code": 200, "data": _tr.read_report(filename)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取报告失败: {e}")


@app.delete("/api/scheduler/reports/{filename}")
async def scheduler_report_delete(filename: str):
    try:
        import task_reports as _tr
        msg = _tr.delete_report(filename)
        return {"code": 200 if msg.startswith("✅") else 400, "msg": msg}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除报告失败: {e}")


@app.get("/api/scheduler/tasks")
async def get_scheduler_tasks():
    """获取所有定时任务列表"""
    return scheduler_manager.get_all_tasks()

@app.post("/api/scheduler/tasks")
async def create_scheduler_task(req: Request):
    """创建定时任务"""
    data = await req.json()
    task = scheduler_manager.create_task(data)
    add_operation_log("定时任务", f"✅ 创建定时任务成功:{task['name']}")
    return task

@app.put("/api/scheduler/tasks/{task_id}")
async def update_scheduler_task(task_id: str, req: Request):
    """更新定时任务"""
    data = await req.json()
    task = scheduler_manager.update_task(task_id, data)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    add_operation_log("定时任务", f"✅ 更新定时任务成功:{task['name']}")
    return task

@app.post("/api/scheduler/tasks/{task_id}/cancel")
async def cancel_scheduler_task(task_id: str):
    """取消定时任务"""
    success = scheduler_manager.cancel_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="任务不存在")
    add_operation_log("定时任务", f"✅ 取消定时任务成功:{task_id}")
    return {"code": 200, "msg": "任务已取消"}

@app.delete("/api/scheduler/tasks/{task_id}")
async def delete_scheduler_task(task_id: str):
    """删除定时任务"""
    success = scheduler_manager.delete_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="任务不存在")
    add_operation_log("定时任务", f"✅ 删除定时任务成功:{task_id}")
    return {"code": 200, "msg": "任务已删除"}

# ========================== 项目管理接口 ==========================
@app.get("/api/project/list")
async def get_project_list():
    """获取所有可开发项目列表（自动识别包含项目手册的文件夹）"""
    try:
        project_list = []
        for root, dirs, files in os.walk(REPOSITORY_PATH):
            # 剪枝:排除虚拟环境/.git/打包产物等噪音目录，避免遍历数万依赖文件；
            # 传入 root 后叠加"项目信息隔离"判断，被隔离目录整棵子树直接跳过
            file_filter_config.prune_walk_dirs(dirs, root)
            for file in files:
                if file.endswith("项目手册.md"):
                    project_name = os.path.basename(root)
                    project_root = os.path.relpath(root, REPOSITORY_PATH).replace("\\", "/")
                    manual_path = os.path.join(project_root, file).replace("\\", "/")
                    project_list.append({
                        "project_name": project_name,
                        "project_root": project_root,
                        "manual_path": manual_path
                    })
        return {"code": 200, "data": project_list}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取项目列表失败: {str(e)}")

@app.get("/api/project/current")
async def get_current_project():
    """获取当前项目（只读，不改全局状态、不写日志、不广播）"""
    proj = CURRENT_PROJECT if isinstance(CURRENT_PROJECT, dict) else {}
    return {
        "code": 200,
        "project_name": proj.get("project_name") or "",
        "project_root": proj.get("project_root") or "",
        "file_list": proj.get("file_list") or []
    }

class SwitchProjectRequest(BaseModel):
    project_name: str
    project_root: str
    manual_path: str

@app.post("/api/project/switch")
async def switch_project(req: SwitchProjectRequest):
    """切换当前开发项目"""
    global CURRENT_PROJECT
    try:
        # 【SEC-02】手册与项目根都必须落在仓库内（防 .. 与绝对路径把当前项目切到任意目录）
        try:
            abs_manual_path = safe_repo_path(req.manual_path, operation="read", must_exist=True).replace("\\", "/")
            _root_abs = (safe_repo_path(req.project_root, operation="read", must_exist=True).replace("\\", "/")
                         if str(req.project_root or "").strip()
                         else os.path.realpath(REPOSITORY_PATH).replace("\\", "/"))
        except HTTPException as _e:
            raise HTTPException(status_code=403, detail=f"项目路径不合法:{_e.detail}")
        file_list = project_manual_manager.parse_file_overview_table(abs_manual_path)
        # 更新全局状态
        CURRENT_PROJECT = {
            "project_name": req.project_name,
            "project_root": _root_abs,
            "manual_path": abs_manual_path,
            "file_list": file_list
        }
        # 新增:如果新项目不存在于session_context中，自动初始化空的会话池
        if req.project_name not in session_context:
            session_context[req.project_name] = {}
        add_operation_log("项目管理", f"切换到项目：{req.project_name}")
        # 【强绑定·B1】切换成功 → 向 default 通道广播 project_switched（主窗 + 悬浮窗实时同达）
        # 复用现成 push_sse_message/SSE_CONNECTIONS 订阅池，不新建通道；该事件不在回放白名单，不写历史
        # 位置固定在成功分支内，异常分支不广播（避免把失败切换同步出去）
        push_sse_message("default", {"type": "project_switched", "project_name": req.project_name})
        print(f"✅ 已切换到项目【{req.project_name}】，根目录：{CURRENT_PROJECT['project_root']}")
        return {"code": 200, "msg": f"已切换到项目【{req.project_name}】", "file_list": file_list}
    except Exception as e:
        add_operation_log("项目管理", f"切换项目失败，错误：{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"切换项目失败: {str(e)}")

# ========================== 项目手册管理接口 ==========================
class DeleteProjectRequest(BaseModel):
    project_name: str
    project_root: str

@app.post("/api/project/delete")
async def delete_project(req: DeleteProjectRequest):
    """删除项目并同步清理所有关联数据"""
    global CURRENT_PROJECT
    try:
        # 1. 【SEC-02】路径安全校验:统一走包含性校验（禁止绝对路径与 .. 逃逸，且禁止删除仓库根）
        project_abs_path = safe_repo_path(req.project_root, operation="write", must_exist=True)
        
        # 2. 如果删除的是当前选中项目，自动切回default默认项目
        if CURRENT_PROJECT.get("project_name") == req.project_name:
            CURRENT_PROJECT = {
                "project_name": "default",
                "project_root": "",
                "manual_path": "",
                "file_list": []
            }
            add_operation_log("项目管理", f"删除项目【{req.project_name}】为当前项目，自动切回默认项目")
        
        # 3. 删除仓库中的项目文件夹
        import shutil
        shutil.rmtree(project_abs_path)
        
        # 4. 同步删除对应项目的记忆历史文件
        safe_project_name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", req.project_name)
        project_history_file = os.path.join(BASE_DIR, f"latest_chat_history_{safe_project_name}.json")
        if os.path.exists(project_history_file):
            os.remove(project_history_file)
        
        # 5. 清理内存中该项目的所有会话缓存
        if req.project_name in session_context:
            del session_context[req.project_name]
        
        # 6. 清理该项目的所有RAG索引
        import asyncio
        asyncio.create_task(_run_rag(rag_manager.delete_project, req.project_name))
        
        # 7. 清理总记忆库中所有属于该项目的记忆（匹配标签project:项目名）
        meta_path = "./memory_meta.json"
        memories = {}
        if os.path.exists(meta_path):
            with open(meta_path, 'r', encoding='utf-8') as f:
                memories = json.load(f)
        to_delete_ids = []
        project_tag = f"project:{req.project_name}"
        for mid, mem in memories.items():
            if project_tag in mem.get("tags", []):
                to_delete_ids.append(mid)
        for mid in to_delete_ids:
            del memories[mid]
        with open(meta_path, 'w', encoding='utf-8') as f:
            json.dump(memories, f, ensure_ascii=False, indent=2)
        
        add_operation_log("项目管理", f"✅ 删除项目成功:{req.project_name}，关联记忆文件/会话缓存/总库记忆已同步清理")
        broadcast_file_change()
        return {"code": 200, "msg": f"项目【{req.project_name}】已成功删除，所有关联数据已清理"}
    except Exception as e:
        add_operation_log("项目管理", f"❌ 删除项目失败:{req.project_name}，错误:{str(e)}", "error")
        raise HTTPException(status_code=500, detail=f"删除项目失败:{str(e)}")
from project_manual_manager import project_manual_manager
class ProjectManualCreateRequest(BaseModel):
    project_name: str
    save_path: str = "" # 保存路径，空则默认保存到项目根目录

@app.post("/api/project-manual/create")
async def create_project_manual(req: ProjectManualCreateRequest):
    """创建标准化项目手册"""
    success, result = project_manual_manager.generate_template(req.project_name, req.save_path)
    if success:
        # 自动加入RAG索引
        import asyncio
        _rag_queue.enqueue(result)
        # 触发文件变动广播，前端自动刷新
        broadcast_file_change()
        return {"code": 200, "msg": "✅ 项目手册创建成功", "path": os.path.relpath(result, REPOSITORY_PATH).replace("\\", "/")}
    return {"code": 500, "msg": result}

class ProjectManualSyncRequest(BaseModel):
    manual_path: str

@app.post("/api/project-manual/sync-detail")
async def sync_manual_detail(req: ProjectManualSyncRequest):
    """同步更新手册的明细清单（手动入口:立即执行，不走监听防抖队列）"""
    try:
        result = await asyncio.to_thread(project_manual_manager.update_manual_detail_table, req.manual_path)
        result_code = result.get("code", 200)
        # 乐观锁冲突:AST扫描期间手册被外部手写修改，本轮已放弃，提示前端稍后重试
        if result_code == 409:
            return {"code": 409, "msg": f"⚠️ {result.get('msg', '手册在扫描期间被外部修改，本轮已放弃')}，请稍后重试", "data": result}
        # 手册在处理过程中被删除
        if result_code == 404:
            return {"code": 404, "msg": f"❌ {result.get('msg', '手册不存在')}", "data": result}
        # 管理器内部其他错误
        if result_code != 200:
            return {"code": 500, "msg": f"❌ 同步失败:{result.get('msg', '未知错误')}", "data": result}
        # 仅内容真实变化才广播SSE，无变化不打扰前端（与监听串行调度器广播条件完全对齐）
        if result.get("changed"):
            broadcast_file_change()
            return {"code": 200, "msg": "✅ 同步成功，手册内容已更新", "data": result}
        return {"code": 200, "msg": "✅ 手册内容无变化，无需更新", "data": result}
    except Exception as e:
        return {"code": 500, "msg": f"❌ 同步失败:{str(e)}"}

@app.get("/api/project-manual/backup-list")
async def get_manual_backup_list(manual_path: str):
    """获取手册的备份列表，支持回滚"""
    return {"code": 200, "data": []}
# ========================== 全局截图接口 ==========================
@app.post("/api/screenshot/trigger")
async def trigger_screenshot():
    """触发全局系统级截图，返回上传后的附件信息"""
    try:
        # 截图选区使用 Tk：必须调度回 GUI 主线程执行，禁止在 API 工作线程直接创建 Tk
        _ui = None
        try:
            import sys as _sys_s
            _main_mod = _sys_s.modules.get("main") or _sys_s.modules.get("__main__")
            _ui = getattr(_main_mod, "ui_invoker", None)
        except Exception:
            _ui = None
        if _ui is None:
            return {"code": 500, "msg": "❌ 截图界面尚未就绪，请等待主窗口加载完成后重试"}
        img = await asyncio.to_thread(_ui.call, qt_capture_selection)
        if not img:
            return {"code": 400, "msg": "❌ 用户取消了截图"}
        
        # 保存到临时文件并走现有上传逻辑
        file_name = f"截图_{int(time.time())}.png"
        temp_path = os.path.join(UPLOAD_ROOT, file_name)
        img.save(temp_path, format="PNG", quality=95)
        
        # 截图后清理超量旧文件（保留最新 100 个）
        _cleanup_upload_dir()
        
        # 构造和上传接口一致的返回结构
        access_url = f"/upload/{file_name}"
        file_size = os.path.getsize(temp_path)
        return {
            "code": 200,
            "msg": "✅ 截图成功",
            "data": {
                "url": access_url,
                "file_type": "image",
                "original_name": file_name,
                "ext": "png",
                "size": file_size,
                "local_path": temp_path
            }
        }
    except Exception as e:
        return {"code": 500, "msg": f"❌ 截图失败：{str(e)}"}

# -------------------------- 备份管理接口 --------------------------
class BackupRestoreRequest(BaseModel):
    backup_file_name: str
class BackupDeleteRequest(BaseModel):
    backup_file_name: str
class BackupCleanRequest(BaseModel):
    retention_days: Optional[int] = None
    max_count: Optional[int] = None

@app.get("/api/backup2/projects")
async def backup2_projects():
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.projects()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取项目失败: {e}")


@app.get("/api/backup2/list")
async def backup2_list(project: str = "", keyword: str = "", days: int = 0, limit: int = 500):
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.list_entries(project=project, keyword=keyword, days=days, limit=limit)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取备份失败: {e}")


@app.post("/api/backup2/restore")
async def backup2_restore(payload: dict):
    try:
        import backup_service as _bs
        return {"code": 200, "msg": _bs.restore(str((payload or {}).get("id") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复失败: {e}")


@app.post("/api/backup2/delete")
async def backup2_delete(payload: dict):
    try:
        import backup_service as _bs
        return {"code": 200, "msg": _bs.delete_entry(str((payload or {}).get("id") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除失败: {e}")


@app.post("/api/backup2/cleanup")
async def backup2_cleanup(payload: dict = None):
    try:
        import backup_service as _bs
        days = int((payload or {}).get("days") or 30)
        return {"code": 200, "msg": _bs.cleanup(days)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理失败: {e}")


@app.post("/api/backup2/git_commit")
async def backup2_git_commit(payload: dict = None):
    try:
        import backup_service as _bs
        root = CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH
        msg = str((payload or {}).get("message") or "[AI-GZT] 手动快照")
        return {"code": 200, "msg": _bs.git_commit(root, msg)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Git 快照失败: {e}")


@app.get("/api/backup2/git_status")
async def backup2_git_status():
    try:
        import backup_service as _bs
        root = CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH
        return {"code": 200, "data": _bs.git_status(root)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取 Git 状态失败: {e}")


# ---------------- 备份管理 v2：项目卡片 + 标签版本（T-167） ----------------
@app.get("/api/backup2/overview")
async def backup2_overview():
    """第一层：按项目汇总（条数/体积/最近时间/标签数/影子提交）。"""
    try:
        import backup_service as _bs
        return {"code": 200, "data": _bs.project_overview()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取项目汇总失败: {e}")


@app.post("/api/backup2/tag")
async def backup2_tag(payload: dict = None):
    """给整个项目打标签版本（影子 git commit + 附注 tag）。
    入参: {project: 项目名, note: 标签说明}
    返回: {code, data: {ok, commit, tag}, msg}"""
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH)
        res = _bs.tag_project(root, str(p.get("note") or p.get("message") or ""))
        return {"code": 200, "data": res, "msg": res.get("msg", "")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"打标签失败: {e}")


@app.get("/api/backup2/tags")
async def backup2_tags(project: str = ""):
    """列出项目标签（影子 git 附注 tag），新的在前。"""
    try:
        import backup_service as _bs
        root = _bs.project_root_of(project) if project else (CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH)
        return {"code": 200, "data": _bs.list_tags(root)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取标签失败: {e}")


@app.post("/api/backup2/tag_delete")
async def backup2_tag_delete(payload: dict = None):
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH)
        return {"code": 200, "msg": _bs.delete_tag(root, str(p.get("tag") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除标签失败: {e}")


@app.post("/api/backup2/restore_project")
async def backup2_restore_project(payload: dict = None):
    """还原整个项目到指定提交（还原前自动提交当前状态）。入参: {project, commit}"""
    try:
        import backup_service as _bs
        p = payload or {}
        proj = str(p.get("project") or "").strip()
        root = _bs.project_root_of(proj) if proj else (CURRENT_PROJECT.get("project_root") or REPOSITORY_PATH)
        res = _bs.restore_project(root, str(p.get("commit") or p.get("tag") or ""))
        return {"code": 200, "data": res, "msg": res.get("msg", "")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"还原项目失败: {e}")


@app.post("/api/backup2/clean_project")
async def backup2_clean_project(payload: dict = None):
    """清理某项目的全部文件级快照（不碰其它项目；标签条目保留）。"""
    try:
        import backup_service as _bs
        p = payload or {}
        return {"code": 200, "msg": _bs.clean_project(str(p.get("project") or ""))}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理项目失败: {e}")


@app.get("/api/log/list")
async def get_operation_log(keyword: str = "", page: int = 1, page_size: int = 50, last_id: int = 0):
    """分页获取操作日志列表，支持关键词搜索、增量拉取"""
    global OPERATION_LOGS
    filtered = OPERATION_LOGS
    if keyword:
        filtered = [log for log in OPERATION_LOGS if keyword in log["content"] or keyword in log["oper_type"]]
    
    # 增量拉取逻辑:返回ID大于last_id的所有新日志
    if last_id > 0:
        filtered = [log for log in filtered if log["id"] > last_id]
        # 增量拉取不需要分页，最多返回100条；current_total为当前内存日志全量总数（滚动期精确，供前端覆盖分页器）
        return {
            "code": 200, 
            "data": {
                "list": filtered[:page_size], 
                "total": len(filtered),
                "current_total": len(OPERATION_LOGS),
                "page": 1, 
                "page_size": page_size
            }
        }
    
    # 全量分页逻辑
    total = len(filtered)
    start = (page-1)*page_size
    end = start + page_size
    return {
        "code": 200, 
        "data": {
            "list": filtered[start:end], 
            "total": total, 
            "page": page, 
            "page_size": page_size
        }
    }

# 删除记忆接口（FastAPI语法修正+同步清理上下文缓存+向量索引清理）
@app.post('/api/memory/delete')
async def delete_memory(data: dict):
    memory_id = str(data.get('id'))
    # 兼容路径:同时查找_internal目录和exe同级目录，优先使用存在的记忆文件
    if getattr(_sys, 'frozen', False):
        candidate_paths = [
            os.path.join(BASE_DIR, "memory_meta.json"),
            os.path.join(_exe_dir, "memory_meta.json")
        ]
        MEMORY_FILE_PATH = next((p for p in candidate_paths if os.path.exists(p)), candidate_paths[0])
    else:
        MEMORY_FILE_PATH = os.path.join(BASE_DIR, "memory_meta.json")
    
    with open(MEMORY_FILE_PATH, 'r', encoding='utf-8') as f:
        memories_old = json.load(f)
    memories = memories_old.copy()
    
    # 字典结构直接删除对应key，无则忽略
    deleted_content = None
    deleted_memory = None
    mem_project = "default"
    if memory_id in memories:
        deleted_content = memories[memory_id]['content']
        deleted_memory = memories_old[memory_id]
        # 提取记忆所属的项目标签
        mem_tags = memories[memory_id].get("tags", [])
        for tag in mem_tags:
            if tag.startswith("project:"):
                mem_project = tag.split(":", 1)[1]
                break
        del memories[memory_id]
    
    # 保存长期记忆库回文件
    with open(MEMORY_FILE_PATH, 'w', encoding='utf-8') as f:
        json.dump(memories, f, ensure_ascii=False, indent=2)
    
    # 【关键修复】同步更新memory_cache内存缓存，避免重建索引使用旧数据
    if memory_id in memory_cache.meta:
        del memory_cache.meta[memory_id]
    
    # 同步清理对应项目的上下文缓存文件，避免已删除内容重新入库
    if deleted_content:
        # 清理记忆所属项目的独立历史文件
        safe_project_name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", mem_project)
        project_history_file = os.path.join(BASE_DIR, f"latest_chat_history_{safe_project_name}.json")
        # 兼容存量default全局历史文件
        default_history_file = os.path.join(BASE_DIR, "latest_chat_history.json")
        # 遍历两个文件执行清理
        for history_file in [project_history_file, default_history_file]:
            try:
                if os.path.exists(history_file):
                    with open(history_file, 'r', encoding='utf-8') as f:
                        chat_history = json.load(f)
                    # 仅按timestamp匹配删除同一条对话生成的项目记忆，匹配timestamp或timestamp+1
                    deleted_timestamp = deleted_memory.get("timestamp", 0)
                    chat_history = [item for item in chat_history if item.get("timestamp", -1) not in [deleted_timestamp, deleted_timestamp + 1]]
                    # 写回上下文缓存
                    with open(history_file, 'w', encoding='utf-8') as f:
                        json.dump(chat_history, f, ensure_ascii=False, indent=2)
            except Exception as _e:
                # 文件不存在/读取/写入失败直接跳过，不影响主删除逻辑
                _exc_trace("del_memory_history_cleanup", _e)
    
    # 【正确重建记忆向量索引】彻底对齐最新记忆库，无任何残留
    import asyncio
    asyncio.create_task(asyncio.to_thread(memory_cache.build_full_vector_index))
    print("✅ 记忆删除完成，已触发记忆向量索引全量重建")
    
    return {'code': 200, 'msg': '记忆已成功删除，上下文缓存&向量索引已同步清理'}

@app.post("/api/log/clear")
async def clear_operation_log():
    """清空所有操作日志（ID计数器不重置，杜绝ID回退重复），并立即落盘"""
    global OPERATION_LOGS
    OPERATION_LOGS = []
    add_operation_log("日志管理", "清空所有操作日志")
    # PERF-FIX-002 P2-2:原 delay=0 会在事件循环线程内同步执行全量 json.dump，
    # 直接阻塞所有 async 接口；改为极短防抖 0.1s，由 Timer 线程落盘，事件循环立即释放。
    _schedule_log_persist(0.1)
    return {"code": 200, "msg": "✅ 所有操作日志已清空"}

# 通用工具接口
class ChineseToPinyinRequest(BaseModel):
    text: str

@app.post("/api/utils/chinese_to_pinyin")
async def chinese_to_pinyin(req: ChineseToPinyinRequest):
    """中文转拼音，返回全小写、下划线连接的合规ID格式"""
    if not req.text.strip():
        return {"code": 200, "data": ""}
    # 转拼音，不带声调
    pinyin_list = pinyin(req.text, style=Style.NORMAL, errors='default')
    # 拼合为字符串
    pinyin_str = '_'.join([item[0] for item in pinyin_list])
    # 过滤非法字符，替换为下划线，合并连续下划线
    result = re.sub(r'[^a-z0-9_]', '_', pinyin_str.lower())
    result = re.sub(r'_+', '_', result).strip('_')
    return {"code": 200, "data": result}
def select_path_dialog(select_dir: bool = False) -> str:
    """系统原生文件/文件夹选择框（Win32 公共对话框，不依赖 Tcl/Tk，可在 API 线程调用）。"""
    try:
        import ctypes
        import ctypes.wintypes as wt
        from ctypes import wintypes

        ole32 = ctypes.windll.ole32
        try:
            ole32.OleInitialize(None)
        except Exception as _e:
            _exc_trace("ole_init", _e)

        class BROWSEINFOW(ctypes.Structure):
            _fields_ = [
                ("hwndOwner", wintypes.HWND), ("pidlRoot", ctypes.c_void_p),
                ("pszDisplayName", wintypes.LPWSTR), ("lpszTitle", wintypes.LPCWSTR),
                ("ulFlags", wintypes.UINT), ("lpfn", ctypes.c_void_p),
                ("lParam", wintypes.LPARAM), ("iImage", ctypes.c_int),
            ]

        class OPENFILENAMEW(ctypes.Structure):
            _fields_ = [
                ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
                ("hInstance", ctypes.c_void_p), ("lpstrFilter", wintypes.LPCWSTR),
                ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
                ("nFilterIndex", wintypes.DWORD), ("lpstrFile", wintypes.LPWSTR),
                ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR),
                ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
                ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
                ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
                ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
                ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
                ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD),
                ("FlagsEx", wintypes.DWORD),
            ]

        if select_dir:
            name_buf = ctypes.create_unicode_buffer(260)
            bi = BROWSEINFOW()
            bi.hwndOwner = 0
            bi.pszDisplayName = name_buf
            bi.lpszTitle = "选择要禁止操作的文件夹"
            bi.ulFlags = 0x00000001 | 0x00000040
            pidl = ctypes.windll.shell32.SHBrowseForFolderW(ctypes.byref(bi))
            if not pidl:
                return ""
            out_buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetPathFromIDListW(ctypes.c_void_p(pidl), out_buf)
            try:
                ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(pidl))
            except Exception as _e:
                _exc_trace("com_mem_free", _e)
            path = out_buf.value
        else:
            buf = ctypes.create_unicode_buffer(1024)
            ofn = OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
            ofn.hwndOwner = 0
            ofn.lpstrFile = buf
            ofn.nMaxFile = 1024
            ofn.lpstrTitle = "选择要禁止操作的文件"
            ofn.Flags = 0x00080000 | 0x00001000 | 0x00000008  # FILEMUSTEXIST|PATHMUSTEXIST|NOCHANGEDIR
            ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
            path = buf.value if ok else ""
        return os.path.normpath(path) if path else ""
    except Exception as e:
        print(f"文件选择对话框调用失败（可能无图形界面）:{str(e)}")
        return ""


class SelectPathRequest(BaseModel):
    select_dir: bool = False # 是否选择文件夹，false为选择文件

@app.post("/api/utils/select_path")
async def select_path(req: SelectPathRequest):
    """调用系统原生选择框选择文件/文件夹，返回绝对路径，无图形界面环境可手动输入路径"""
    try:
        path = await asyncio.to_thread(select_path_dialog, req.select_dir)
        if not path:
            return {"code": 200, "data": "", "msg": "用户取消选择或无图形界面"}
        return {"code": 200, "data": path, "msg": "选择成功"}
    except Exception as e:
        return {"code": 500, "msg": f"打开选择框失败:{str(e)}"}
# API服务启动函数
# ========================== 沉淀箱（B2） ==========================
@app.get("/api/digest/status")
async def digest_status(project: str = ""):
    """沉淀箱状态:按项目查看待入库条数（project 为空时取当前项目）。

    返回:
      repo_file     该项目沉淀箱绝对路径（项目根优先，全局落仓库根）
      repo_pending  该项目待入库条数
      legacy_file   仓库根是否残留旧版"混装"文件（需一次性迁移）
    """
    try:
        import digest_box
        _repo = str(REPOSITORY_PATH or "")
        _proj = project or str((CURRENT_PROJECT or {}).get("project_name") or "")
        _app_file = str(getattr(_orch, "DIGEST_FILE", "") or "")
        _app_count = 0
        if _app_file and os.path.exists(_app_file):
            with open(_app_file, "r", encoding="utf-8") as f:
                _app_count = sum(1 for ln in f if ln.strip())
        _legacy = os.path.join(_repo, digest_box.FILE_NAME) if _repo else ""
        return {"code": 200, "data": {
            "project": _proj,
            "repo_file": digest_box.target_path(_repo, _proj),
            "repo_pending": digest_box.count(_repo, _proj),
            "legacy_file": _legacy if (_legacy and os.path.exists(_legacy)) else "",
            "app_file": _app_file,
            "app_count": _app_count,
            "batch_size": 5,
        }}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取沉淀箱状态失败: {str(e)}")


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
        time.sleep(3) # 延迟3秒启动，等服务完全就绪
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

if __name__ == "__main__":
    start_api_server()
    input("按任意键停止服务...")
