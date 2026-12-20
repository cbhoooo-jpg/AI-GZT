# -*- coding: utf-8 -*-
"""
AI智能助手 PyInstaller 打包脚本
功能:将整个工作台打包为可一键安装的程序
使用方法:直接运行 python build.py
"""

import os
import shutil
import sys
import re
import dis

# 尽早将控制台输出切到 UTF-8：必须在任何 print 之前，否则“一键打包.bat”的 GBK 控制台
# 会在打包前测试/emoji 输出处直接 UnicodeEncodeError。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# === Python dis.py Bug 兼容补丁 ===
# Python 3.10.0 的 dis._get_const_info 在解析某些复杂字节码时会抛出 IndexError，
# 导致 PyInstaller 依赖分析阶段崩溃。此补丁在发生越界时返回安全占位值，绕过该 Bug。
# 注意:不同 Python 版本的 _get_const_info 函数签名不同:
#   - Python 3.10: _get_const_info(const_index, const_list) - 2个参数
#   - Python 3.11+: _get_const_info(deop, arg, co_consts) - 3个参数
# 使用 *args 兼容不同版本，仅在发生 IndexError 时返回安全占位值。
_orig_get_const_info = dis._get_const_info
def _safe_get_const_info(*args):
    try:
        return _orig_get_const_info(*args)
    except IndexError:
        return None, ''
dis._get_const_info = _safe_get_const_info
# === 补丁结束 ===

import PyInstaller.__main__

# === 打包前置检查 / 占用重试（2026-12-05 CI） ===
# 目的:①测试不过就不打包，避免"改坏了照样发版"；②杀软会短暂占用 build 中间产物，
# 导致 update_exe_pe_checksum 权限失败 —— 统一清理+等待+重试一次。
_SKIP_TESTS = "--skip-tests" in sys.argv
# 【T-121 门禁收窄】--full-tests:把「可选回归」也一并跑（默认只跑核心门禁）
_FULL_TESTS = "--full-tests" in sys.argv

# 核心门禁（12 项）:导入自检 / 工具层 / 协议层 / 任务与派发链 / 写盘安全。
# 只留「坏了就一定影响线上会话」的链路，任一失败即中止打包。
_TEST_FILES = [
    # 导入自检:核心模块导入期不抛异常（语法/导入回归的第一道闸）
    "tests/test_imports.py",
    # 工具层:注册表 + 基础工具（verify_edit/repo_probe/grep_callers/run_checks/digest_append）
    "tests/test_tool_registry.py",
    "tests/test_base_tools.py",
    # 协议层:原生工具协议检测 + DSML 兜底解析（协议漏判会直接中断会话）
    "tests/test_protocol_guard.py",
    "tests/test_dsml_parse.py",
    # 任务与派发链:任务单协议 / 任务文档读写 / 派发门禁 / 消息账本
    "tests/test_task_card.py",
    "tests/test_task_tools.py",
    "tests/test_dispatch_gate.py",
    "tests/test_msg_ledger.py",
    # 写盘安全:统一备份 / verify_edit 基线 / write_file 追加
    "tests/test_backup_service.py",
    "tests/test_verify_backup.py",
    "tests/test_write_append.py",
]

# 可选回归（36 项）:场景/平台相关，默认不阻断打包。
# 全量验证:python build.py --checks-only --full-tests
_REGRESSION_TESTS = [
    "tests/test_verifier_b3.py",
    "tests/test_verifier_ext.py",
    "tests/test_slot_queue.py",
    "tests/test_context_builder.py",
    "tests/test_card_chain.py",
    "tests/test_interaction_stats.py",
    "tests/test_prompt_lint.py",
    "tests/test_rag_busy.py",
    "tests/test_rag_write_queue.py",
    "tests/test_context_compactor.py",
    "tests/test_compact_worker.py",
    "tests/test_secondary_order.py",
    "tests/test_interrupt_notify.py",
    "tests/test_system_notice.py",
    "tests/test_doc_tools.py",
    "tests/test_prompt_sync.py",
    "tests/test_manual_slim.py",
    "tests/test_stage1_tools.py",
    "tests/test_mcp_store.py",
    "tests/test_recipes.py",
    "tests/test_web_tools.py",
    "tests/test_mainline_ensure.py",
    "tests/test_mainline_dispatch.py",
    "tests/test_schedule_tools.py",
    "tests/test_task_reports.py",
    "tests/test_secondary_ledger.py",
    "tests/test_plugin_state_v2.py",
    "tests/test_plugin_runtime.py",
    "tests/test_plugin_git.py",
    "tests/test_plugin_audit.py",
    "tests/test_external_manager.py",
    "tests/test_no_echo_pollution.py",
    "tests/test_no_sync_rag.py",
    "tests/test_stats_reset.py",
    "tests/test_usage_stats.py",
    "tests/test_chat_with_usage.py",
]


def _prebuild_checks() -> None:
    """打包前跑单测；核心门禁任一失败立即中止。"""
    if _SKIP_TESTS:
        print("⚠️ 已跳过打包前测试（--skip-tests）")
        return
    import subprocess
    base = os.path.dirname(os.path.abspath(__file__))
    # 【T-121 门禁收窄】默认只跑核心门禁；--full-tests 连可选回归一起跑
    files = list(_TEST_FILES) + (list(_REGRESSION_TESTS) if _FULL_TESTS else [])
    _scope = (f"核心门禁 {len(_TEST_FILES)} 项"
              + (f" + 可选回归 {len(_REGRESSION_TESTS)} 项" if _FULL_TESTS else ""))
    print(f"🧪 打包前测试开始（{_scope}；失败即中止）...")
    failed = []
    for rel in files:
        p = os.path.join(base, rel)
        if not os.path.exists(p):
            failed.append((rel, "文件不存在"))
            print(f"  ❌ {rel}: 文件不存在")
            continue
        # 【T-121 输出编码】原实现 errors="ignore" 会直接吞掉非 UTF-8 字节，
        # 失败时只剩一行乱码/警告。改为先按 UTF-8 解码，失败再回退 GBK。
        r = subprocess.run([sys.executable, p], cwd=base, capture_output=True,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
        _raw = (r.stdout or b"") + (r.stderr or b"")
        try:
            _txt = _raw.decode("utf-8")
        except UnicodeDecodeError:
            _txt = _raw.decode("gbk", errors="replace")
        lines = _txt.strip().splitlines()
        summary = lines[-1] if lines else ""
        if r.returncode != 0:
            # 【T-121】失败时把所有 FAIL 行抓出来（末尾那行常是 warning/空行，看不出失败点）
            _fails = [ln.strip() for ln in lines if "FAIL" in ln][:8]
            why = " ; ".join(_fails) if _fails else (summary or f"退出码 {r.returncode}")
            failed.append((rel, why))
            print(f"  ❌ {rel}: {why}")
        else:
            print(f"  ✅ {rel}: {summary}")
    if failed:
        print("\n❌ 打包前测试未通过，已中止打包：")
        for rel, why in failed:
            print(f"   - {rel}: {why}")
        sys.exit(2)
    if _FULL_TESTS:
        print("✅ 打包前测试全部通过（含可选回归）\n")
    else:
        print(f"✅ 核心门禁 {len(_TEST_FILES)} 项全部通过"
              f"（可选回归 {len(_REGRESSION_TESTS)} 项未跑；需要时: "
              f"python build.py --checks-only --full-tests）\n")

    # 提示词冲突扫描（警告级，不阻断打包）
    try:
        _lint = os.path.join(base, "prompt_lint.py")
        if os.path.exists(_lint):
            _r = subprocess.run([sys.executable, _lint], cwd=base, capture_output=True,
                                text=True, encoding="utf-8", errors="ignore",
                                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
            for _ln in ((_r.stdout or "").strip().splitlines() or [])[:12]:
                print("  " + _ln)
    except Exception as _le:
        print(f"  ⚠️ 提示词冲突检查跳过: {_le}")


def _clean_dir_with_retry(path: str, tries: int = 5) -> None:
    """删除目录并重试（杀软/搜索索引会短暂占用 exe/pyd）。"""
    import shutil
    import time as _t
    for i in range(tries):
        if not os.path.exists(path):
            return
        try:
            shutil.rmtree(path)
            return
        except PermissionError as e:
            print(f"⚠️ 清理被占用（第{i + 1}/{tries}次）: {path} -> {e}")
            _t.sleep(2)
        except Exception as e:
            print(f"⚠️ 清理失败（忽略）: {path} -> {e}")
            return
    print(f"⚠️ 清理仍未成功，继续打包: {path}")


def _run_pyinstaller_with_retry(cmd_list) -> None:
    """执行 PyInstaller；被占用时清理 build/dist 后重试一次。"""
    import time as _t
    try:
        PyInstaller.__main__.run(cmd_list)
    except Exception as e:
        if "Permission" not in str(e) and "PermissionError" not in type(e).__name__:
            raise
        print(f"⚠️ 打包被占用（多为杀软扫描），清理后重试一次: {e}")
        base = os.path.dirname(os.path.abspath(__file__))
        _clean_dir_with_retry(os.path.join(base, "build", "AI_GZT"))
        _clean_dir_with_retry(os.path.join(base, "dist", "AI_GZT"))
        _t.sleep(3)
        PyInstaller.__main__.run(cmd_list)


def _refresh_example_prompts() -> None:
    """打包前把源配置里的提示词字段同步进 models_config.example.json。

    示例文件会随安装包分发，启动时供 prompt_sync 询问是否覆盖提示词；
    API Key 等字段一律不动（示例本身不含 Key）。
    """
    import json
    base = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(base, "models_config.json")
    dst = os.path.join(base, "models_config.example.json")
    try:
        u = json.load(open(src, encoding="utf-8-sig"))
        t = json.load(open(dst, encoding="utf-8-sig"))
        by = {int(m.get("slot") or 0): m for m in (u.get("models") or [])}
        for m in (t.get("models") or []):
            sm = by.get(int(m.get("slot") or 0))
            if not sm:
                continue
            for k in ("persona_name", "persona_prompt", "fixed_prompt_1",
                      "fixed_prompt_2", "fixed_prompt_3"):
                if k in sm:
                    m[k] = sm[k]
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(t, f, ensure_ascii=False, indent=2)
        print("✅ 示例配置提示词已同步（不含 API Key）")
    except Exception as e:
        print(f"⚠️ 示例配置同步失败（继续打包）: {e}")


# 仅跑测试不打包（CI / 本地快速校验）
if "--checks-only" in sys.argv:
    _prebuild_checks()
    sys.exit(0)

_refresh_example_prompts()

# 修复 Windows GBK 控制台下的 UnicodeEncodeError（emoji/中文 print 会崩）
# 用户双击「一键打包.bat」时控制台默认 GBK，不加这段会在第一个 emoji print 处中断打包
# 位置必须在第一个 print 之前（此处 import 区结束、BASE_DIR 之前，天然满足）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 获取项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 定义要打包的单文件数据
data_files = [
    # 注:12 个旧本地 html（chat_float / chat_ui / file_editor / sample / web_* 等）已随前端
    # 整体迁移至 Vue 构建产物（AI-GZT-v2/dist，见下方 data_dirs），源文件已物理删除，
    # 此处同步清理，防止 PyInstaller 因"找不到数据文件"直接中断打包。
    'config.example.json', 'models_config.example.json', 'memory_config.json', 'prompt_templates.json', 'requirements.txt',
    'logo.png', 'app_icon.ico', 'editor_empty_bg.png',
    'AI_GZT_User_Guide.md', 'THIRD_PARTY_LICENSES.md',
    # 【FIX-PLUGIN-HOSTDATAS-001】插件子进程需要的宿主模块（frozen 下只剩 exe 里的 PYZ，
    # 外部 Python 子进程看不见）。以 datas 形式落 _internal/ 根，子进程 PYTHONPATH=_internal 时可 import。
    # 闭包依据: tools/intelligent_file_editor.py 顶层 import backup_service（safe_file_editor 用）；
    #   plugins/video_editor 延迟 import media_reader；media_reader 函数内 import asr_manager/asr_engine；
    #   asr_manager 顶层 import download_manager。tools/ 目录已由 data_dirs 覆盖。
    'media_reader.py', 'backup_service.py', 'asr_manager.py', 'asr_engine.py', 'download_manager.py',
    # 【FIX-PLUGIN-HOSTDATAS-002】base_tools 是被「函数内延迟 import」引用的宿主模块:
    #   backup_service.repo_root() 内 `import base_tools as _bt`、restore() 内同款延迟 import，
    #   静态看顶层 import 看不到，漏掉会让 repo_root() 静默回退到 _internal（备份写进安装目录、
    #   restore 越界判定错误）。必须一并进 datas。
    'base_tools.py'
]

# 定义要打包的目录数据
data_dirs = [
    # 阶段 E（PACK-SLIM-001）:'bin'（ffmpeg 314MB）不再打包，改由前端按需下载到 EXE 同级 bin/；
    # 'gte-small-zh' 目录保留（config.json / tokenizer.json / vocab.txt 约 2MB 必须进包），
    # 仅权重 pytorch_model.bin 由下方「阶段 E 权重清理」段从 dist 中删除（--add-data 无法按文件名排除）。
    # 【FIX-PLUGIN-SINGLE-001】'plugins' 不再打进 _internal（否则安装后 _internal\plugins 与 {app}\plugins 各一份）；
    # 内置插件只由 setup.iss / setup_external.iss 从项目根 plugins 铺到 {app}\plugins。
    'static', 'plugin_templates', 'tools', 'gte-small-zh',
    'AI-GZT-v2/dist'  # 新前端构建产物（打包后落点: _internal/AI-GZT-v2/dist，与 api_server.py 的 _WEBAPP_DIST_DIR 一致，否则安装版 /webapp 挂载失败导致白屏）
]

# 定义隐藏导入（项目本地模块 + 被exclude的第三方库依赖的标准库模块，不依赖PyInstaller自动扫描）
hidden_imports = [
    # 项目本地模块，确保所有本地代码被正确打包
    'memory_cache', 'rag_manager', 'api_server', 'llm_client',
    'tool_template_manager', 'auto_sync_monitor', 'ai_browser',
    'screenshot_tool', 'qt_screenshot', 'project_manual_manager', 'scheduler_manager',
    'file_filter_config',   # 文件扫描噪音过滤统一配置模块（任务12新增，6处扫盘链路复用，显式声明确保打包收集）
    'command_runner',       # 长命令后台任务机制P0:进程树命令执行器（api_server顶层import，显式登记不依赖自动扫描）
    'background_task_manager',  # 长命令后台任务机制P1:后台任务管理器（api_server顶层import，显式登记不依赖自动扫描）
    'ast_symbol_index',     # 符号定位器（api_server顶层import，AST静态解析符号名->文件+行号+签名+源码，显式登记不依赖自动扫描）
    'isolation_manager',    # 项目信息隔离核心模块（api_server顶层import并调用refresh_injection，显式登记不依赖自动扫描）
    'model_registry',       # 多模型客户端注册表（阶段3新增:api_server/llm_client函数内延迟import，显式登记不依赖自动扫描，漏登记打包版必崩）
    'orchestrator',         # 任务编排器（阶段4新增:api_server函数内延迟import，显式登记不依赖自动扫描，漏登记打包版必崩）
    'media_reader',         # 媒体读取核心模块（阶段B新增:api_server/orchestrator函数内延迟import，显式登记不依赖自动扫描，漏登记则打包版读图/读视频必崩）
    'task_card',            # 【B1】任务单协议（api_server 顶层 import，显式登记不依赖自动扫描）
    'orch_metrics',         # 【B0】编排度量（orchestrator 顶层 import，显式登记不依赖自动扫描）
    'tool_registry',        # 工具注册表（P0）
    'mcp_client',           # MCP 客户端（P1）
    'mcp_manager',          # MCP 持久会话
    'mcp_store', 'mcp_tools', 'tool_recipes', 'desktop_tools', 'mainline_ensure', 'schedule_tools', 'task_reports', 'backup_service', 'plugin_tools', 'plugin_runtime', 'plugin_audit', 'external_manager', 'debug_tools', 'uiautomation', 'comtypes',
    'mcp', 'mcp.client.stdio', 'mcp.server.mcpserver',
    'cache_diag',
    'usage_stats',
    'context_builder',
    'msg_ledger',
    'card_chain',
    'dispatch_gate',
    'interaction_stats',
    'stats_reset',
    'rag_write_queue',
    'context_compactor',
    'compact_worker',
    'system_notice',
    'base_tools',
    'prompt_sync',        # 提示词同步（启动时询问）          # 【基础工具】动态 import，显式登记       # 【系统通知队列】动态 import，显式登记      # 【压缩专线】动态 import，显式登记   # 【上下文压缩】动态 import，显式登记     # 【RAG 写队列】动态 import，显式登记         # 【统计清空】动态 import，显式登记   # 【交互打点】动态 import，显式登记       # 【派发门禁】动态 import，显式登记          # 【卡片链】动态 import，显式登记          # 【上下文账本】动态 import，显式登记     # 【上下文】动态 import，显式登记          # 【用量看板】动态 import，显式登记           # 【缓存诊断】动态 import，显式登记
    'digest_box',           # 【B2】沉淀箱（orchestrator/api_server 函数内延迟 import）
    'verifier',             # 【B3】验收器（orchestrator 顶层 import）
    # === FastAPI/Starlette/Web服务依赖的标准库模块（因第三方库被exclude，静态分析无法识别，强制收集） ===
    'http', 'http.cookies', 'http.client', 'http.server',
    'email', 'email.mime', 'email.mime.multipart', 'email.mime.text',
    'mimetypes', 'html', 'html.parser',
    'urllib', 'urllib.parse', 'urllib.request',
    'colorsys',
    'logging.config',
    'pypinyin'
]

# 构建命令参数
cmd = [
    'main.py',
    '--name=AI_GZT',
    '--noconfirm',          # 覆盖输出目录
    '--clean',              # 清理临时文件
    '--console',            # 显示控制台窗口（方便查看日志）
    '--icon=app_icon.ico',  # 自定义程序图标
]

# 添加单文件数据（存在性过滤:清单里条目已失效时跳过并告警，不再让 PyInstaller 中断打包）
missing_data = []
for f in data_files:
    if not os.path.exists(os.path.join(BASE_DIR, f)):
        missing_data.append(f)
        print(f"⚠️ 跳过缺失的数据文件: {f}")
        continue
    # Windows 使用 ; 作为分隔符，Linux/Mac 使用 :
    sep = ';' if sys.platform == 'win32' else ':'
    cmd.append(f'--add-data={f}{sep}.')

# 添加目录数据（同样存在性过滤，防止目录改名/未构建导致中断）
for d in data_dirs:
    if not os.path.exists(os.path.join(BASE_DIR, d)):
        missing_data.append(d)
        print(f"⚠️ 跳过缺失的数据目录: {d}")
        continue
    sep = ';' if sys.platform == 'win32' else ':'
    cmd.append(f'--add-data={d}{sep}{d}')

if missing_data:
    print(f"⚠️ 共跳过 {len(missing_data)} 项缺失数据（打包继续，建议同步清理打包清单）: {missing_data}")

# 添加隐藏导入
for mod in hidden_imports:
    cmd.append(f'--hidden-import={mod}')

# 添加排除模块（排除非核心可选依赖，核心启动依赖由后续手动复制逻辑处理，完全绕过PyInstaller自动扫描）
# 1. RAG/AI重依赖、调试类标准库排除，不打包，用户需要使用可选功能时自行安装对应依赖
# 2. 核心启动依赖（FastAPI/OpenAI/pydantic等）后续手动从虚拟环境完整复制，版本100%与requirements.txt对齐，避免PyInstaller扫描漏项/拉取错误版本
# 3. 核心功能100%使用内置依赖，无内外版本冲突，可选功能依赖走外部系统Python路径加载
excludes = [
    # 非核心调试类标准库（不需要打包，运行时自动加载系统版本）
    'unittest', 'doctest', 'pdb', 'profile', 'pstats',
    # === 非核心可选第三方依赖排除，不内置（核心包后续手动复制，此处仅屏蔽PyInstaller自动扫描） ===
    # Web服务相关子模块
    'uvicorn', 'uvicorn.logging', 'uvicorn.protocols', 'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto', 'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan', 'uvicorn.lifespan.on', 'uvicorn.lifespan.off',
    'fastapi', 'fastapi.middleware', 'fastapi.middleware.cors',
    'fastapi.staticfiles', 'fastapi.responses',
    'sse_starlette', 'sse_starlette.sse',
    'pydantic', 'pydantic_core', 'pydantic._internal', 'pydantic.deprecated', 'pydantic.networks', 'pydantic.types', 'pydantic.fields',
    'multipart', 'multipart.multipart',
    # 向量检索/AI相关
    'torch', 'torchvision', 'torchaudio', 'tensorboard', 'torch.distributed',
    'sentence_transformers', 'transformers', 'tensorflow', 'keras',
    'scipy', 'sklearn', 'scikit-learn', 'sentencepiece', 'safetensors',
    'faiss', 'faiss._swigfaiss', 'tokenizers', 'huggingface_hub', 'nltk', 'datasets',
    # chardet:frozen 环境下其 fallback 相对路径模块 __file__ 为空会抛 SystemError，排除后改从本机 site-packages 加载
    'chardet',
    ]

for mod in excludes:
    cmd.append(f'--exclude-module={mod}')

_prebuild_checks()
print("🚀 开始执行打包，可能需要几分钟时间，请耐心等待...")
print(f"📦 执行命令: PyInstaller {' '.join(cmd)}")

# === 显式收集 Tcl/Tk 数据目录 ===
# PyInstaller 6.x 运行时钩子 pyi_rth__tkinter.py 强制要求 _internal/_tcl_data 与 _tk_data 存在，否则启动即崩。
# 自动 hook 会受 TCL_LIBRARY 环境变量影响（指向错误路径则静默丢弃数据），此处显式收集根治。
_tcl_root = os.path.join(sys.base_prefix, 'tcl')
_tcl_src = _tk_src = None
_tcl_candidates = []
if os.path.isdir(_tcl_root):
    for _n in sorted(os.listdir(_tcl_root)):
        _p = os.path.join(_tcl_root, _n)
        if not os.path.isdir(_p):
            continue
        _tcl_candidates.append(_n)

# PACK-TCL-FIX-001 A + tix 消歧:三重判定锁定核心运行时目录
#   ① 目录名必须匹配 `tcl<版本>` / `tk<版本>` 正则——排除 tix8.4.3 等扩展库
#      （tix8.4.3 同样含 init.tcl，靠 sorted 字典序偶然规避并不可靠）；
#   ② 目录内必须含标志文件:Tcl 核心 ⇔ init.tcl，Tk 核心 ⇔ tk.tcl；
#   ③ 按版本号降序取首个命中（tcl8.6 优先于 tcl8.5），不再依赖字典序。
_TCL_DIR_RE = re.compile(r'^tcl\d+(?:\.\d+)*$')
_TK_DIR_RE = re.compile(r'^tk\d+(?:\.\d+)*$')

def _runtime_ver_key(_n):
    """把目录名中的版本号转成元组用于降序排序（'tcl8.6' -> (8, 6)）。"""
    try:
        return tuple(int(_x) for _x in re.sub(r'^[a-zA-Z]+', '', _n).split('.') if _x != '')
    except ValueError:
        return (-1,)

for _n in sorted(_tcl_candidates, key=_runtime_ver_key, reverse=True):
    if _TCL_DIR_RE.match(_n) and os.path.exists(os.path.join(_tcl_root, _n, 'init.tcl')):
        _tcl_src = os.path.join(_tcl_root, _n)
        break
for _n in sorted(_tcl_candidates, key=_runtime_ver_key, reverse=True):
    if _TK_DIR_RE.match(_n) and os.path.exists(os.path.join(_tcl_root, _n, 'tk.tcl')):
        _tk_src = os.path.join(_tcl_root, _n)
        break
_tk_sep = ';' if sys.platform == 'win32' else ':'
if _tcl_src:
    cmd.append(f'--add-data={_tcl_src}{_tk_sep}_tcl_data')
    print(f"✅ 收集 Tcl 数据目录: {_tcl_src} -> _tcl_data")
else:
    # PACK-TCL-FIX-001 B:收集失败即中断打包，绝不静默产出必崩安装包（让 bat 收到非 0 返回码）
    print(f"❌ 未找到 Tcl 核心运行时目录（需含 init.tcl），中止打包。扫描候选: {_tcl_candidates}")
    sys.exit(1)
if _tk_src:
    cmd.append(f'--add-data={_tk_src}{_tk_sep}_tk_data')
    print(f"✅ 收集 Tk 数据目录: {_tk_src} -> _tk_data")
else:
    # PACK-TCL-FIX-001 B:同上
    print(f"❌ 未找到 Tk 核心运行时目录（需含 tk.tcl），中止打包。扫描候选: {_tcl_candidates}")
    sys.exit(1)
# 执行打包（被占用时自动清理重试一次）
def _build_frontend() -> None:
    """打包前重建 Vite 前端，避免 dist 陈旧（源码改了但页面还是旧版）。"""
    import subprocess
    fe = os.path.join(BASE_DIR, "AI-GZT-v2")
    if not os.path.isdir(os.path.join(fe, "node_modules")):
        print("[Frontend] 未找到 node_modules，跳过前端构建（使用现有 dist）")
        return
    npm = shutil.which("npm") or r"C:\Program Files\nodejs\npm.cmd"
    print("[Frontend] 重建 Vite 前端 ...")
    r = subprocess.run([npm, "run", "build"], cwd=fe, shell=False,
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        print((r.stdout or "")[-1500:])
        print((r.stderr or "")[-1500:])
        raise SystemExit("前端构建失败，已中止打包")
    print("[Frontend] 前端构建完成")


_build_frontend()
_run_pyinstaller_with_retry(cmd)

# === PACK-TCL-FIX-001 C:产物后置校验（兜底闸门） ===
# 任何上游原因（hook 覆盖、磁盘异常、PyInstaller 布局变更）导致的 Tcl/Tk 数据缺失，
# 都在编译安装包之前拦住，绝不产出必崩安装包。
_expected_runtime = [
    os.path.join(BASE_DIR, 'dist', 'AI_GZT', '_internal', '_tcl_data', 'init.tcl'),
    os.path.join(BASE_DIR, 'dist', 'AI_GZT', '_internal', '_tk_data', 'tk.tcl'),
]
_missing_runtime = [_p for _p in _expected_runtime if not os.path.exists(_p)]
if _missing_runtime:
    print("❌ 产物校验失败，Tcl/Tk 运行时数据缺失，中止打包:")
    for _mp in _missing_runtime:
        print(f"   缺失: {_mp}")
    sys.exit(1)
print("✅ 产物校验通过:_tcl_data/init.tcl 与 _tk_data/tk.tcl 均存在")

# === 手动复制需要内置的第三方库（完全绕过PyInstaller扫描逻辑，100%和本地开发环境文件一致） ===
import shutil
import site

# 获取当前Python环境的site-packages目录路径（兼容虚拟环境，优先定位存在目标库的路径，解决虚拟环境下路径识别错误问题）
site_packages_path = None
# 第一步:遍历site.getsitepackages()返回的所有路径，优先找存在openai目录的有效路径
for path in site.getsitepackages():
    if os.path.exists(os.path.join(path, 'openai')):
        site_packages_path = path
        break
# 第二步:如果没找到，尝试用sys.prefix拼接虚拟环境默认site-packages路径（适配部分特殊虚拟环境配置）
if not site_packages_path:
    if sys.platform == 'win32':
        candidate = os.path.join(sys.prefix, 'Lib', 'site-packages')
    else:
        candidate = os.path.join(sys.prefix, 'lib', f'python{sys.version_info.major}.{sys.version_info.minor}', 'site-packages')
    if os.path.exists(os.path.join(candidate, 'openai')):
        site_packages_path = candidate
# 第三步:兜底使用第一个路径，兼容极端环境
if not site_packages_path:
    site_packages_path = site.getsitepackages()[0]

# === 打包前环境强制校验:必须在安装了完整requirements.txt依赖的虚拟环境中执行 ===
# 包含所有核心启动+云模型对话必选依赖，缺任何一个都会导致纯净环境下启动崩溃
def _lib_exists(lib_name, site_path):
    """检查第三方库是否存在，兼容目录包、单文件.py/.pyd/.so模块形式"""
    # 检查目录形式的包
    if os.path.isdir(os.path.join(site_path, lib_name)):
        return True
    # 检查单文件形式的模块（兼容所有平台、Python版本的模块后缀）
    for ext in ['.py', '.pyd', '.so']:
        if os.path.isfile(os.path.join(site_path, f"{lib_name}{ext}")):
            return True
    return False

required_core_libs = ['numpy', 'fastapi', 'pydantic', 'pydantic_core', 'jiter', 'typing_extensions', 'uvicorn', 'openai']
missing_libs = [lib for lib in required_core_libs if not _lib_exists(lib, site_packages_path)]
if missing_libs:
    print(f"❌ 打包环境错误:当前Python环境缺失核心依赖 {missing_libs}")
    print("💡 请先激活安装了requirements.txt所有依赖的项目虚拟环境，再执行build.py打包脚本！")
    sys.exit(1)
print(f"✅ 打包环境校验通过，将从以下路径复制依赖:{site_packages_path}")

# 需要内置的第三方库列表（核心启动全链路依赖，严格对齐requirements.txt锁定版本，100%从当前虚拟环境复制）
# 包含:API服务启动、云模型对话核心功能所有依赖，纯净环境开箱可用，无内外版本冲突
# 后续新增内置库直接在此处添加库文件夹名即可，自动递归复制完整目录和版本元数据
# 说明:RAG向量检索、GUI截图、定时任务等非核心重依赖不内置，保留外部注入逻辑，由用户自行安装
builtin_third_party_libs = [
    # === 全局核心基础依赖（启动时强制加载，无降级逻辑，必须内置） ===
    'numpy',
    # === API服务核心启动依赖（FastAPI+Uvicorn全链路，版本完全兼容无冲突） ===
    'fastapi',
    'uvicorn',
    'starlette',
    'sse_starlette',
    'click',
    'multipart',
    # === OpenAI 云模型请求链路完整递归依赖 ===
    'openai',
    'annotated_types',
    'anyio',
    'certifi',
    'distro',
    'h11',
    'httpcore',
    'httpx',
    'idna',
    'jiter',
    'pydantic',
    'pydantic_core',
    'sniffio',
    'tqdm',
    'typing_extensions',
    'apscheduler',
    'mss','PIL','pytz','screeninfo','tzlocal',
    'pypinyin',
    # === 语音识别（AUDIO-READ-001 阶段2·内置轨） ===
    # sherpa-onnx 自带 ONNX Runtime 静态库，无需额外安装 onnxruntime；体积约 18MB
    # 与 AI_GZT.spec 的 collect_all('sherpa_onnx') 互补:spec 在分析阶段登记 .pyd/.dll，
    # 此处再整目录复制覆盖 _internal/sherpa_onnx，100% 与本地开发环境一致
    'sherpa_onnx'
]
# PyInstaller单目录模式下的内置库存放路径
target_lib_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT', '_internal')

# === 补建 data_dirs 中的空目录（PyInstaller 的 --add-data 按目录内文件递归收集，空目录不会生成目标目录，此处统一兜底补建，确保产物结构完整） ===
for d in data_dirs:
    empty_dir_dst = os.path.join(target_lib_dir, d)
    if not os.path.exists(empty_dir_dst):
        os.makedirs(empty_dir_dst, exist_ok=True)
        print(f"✅ 补建空目录 [{d}] -> {empty_dir_dst}（PyInstaller 按文件收集，空目录不会自动生成）")

# === 阶段 2B-5:把 VAD 模型复制进免安装版（dist/AI_GZT/models/asr/sensevoice-small/） ===
# 背景（2B-5 核实结论，原因必须写清否则后人会误以为多余）:
#   - build.py 的 data_dirs 里**没有 models 项**，所以 228MB 主模型 + tokens.txt 不是打包产物，
#     而是用户点「下载」时由 asr_manager._resolve_model_dir() 在 frozen 环境解析到
#     <EXE目录>/models/asr/sensevoice-small 后**运行时**下载进去的；
#   - 免安装版（直接跑 dist/AI_GZT/AI_GZT.exe）不经过 setup.iss，因此拿不到 VAD，
#     用户每次读视频都会看到「缺少 silero_vad.int8.onnx，可降级为整段识别」的提示；
#   - 本段只补 VAD 这一个小文件（212,860 字节），落点刻意与 setup.iss 的
#     DestDir: "{app}\models\asr\sensevoice-small" 保持一致，保证安装版与免安装版行为统一；
#   - 源缺失时仅告警不中断（VAD 非必需，缺了可降级整段识别，不影响程序可用性）。
#   - 绝不在此处追加 model.int8.onnx / tokens.txt:前者 228MB 会撑爆安装包，后者已可下载，
#     保持「免安装版缺主模型时用户按卡片引导点下载」的既定交互。
_vad_src = os.path.join(BASE_DIR, 'models', 'asr', 'sensevoice-small', 'silero_vad.int8.onnx')
_vad_dst_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT', 'models', 'asr', 'sensevoice-small')
_vad_dst = os.path.join(_vad_dst_dir, 'silero_vad.int8.onnx')
if os.path.isfile(_vad_src):
    try:
        os.makedirs(_vad_dst_dir, exist_ok=True)
        shutil.copy2(_vad_src, _vad_dst)
        print(f"✅ VAD 模型已复制进免安装版: {_vad_dst}（{os.path.getsize(_vad_dst)} 字节）")
    except Exception as _vad_err:
        print(f"⚠️  VAD 复制失败（不影响核心功能，可降级整段识别）: {_vad_err}")
else:
    print(f"⚠️  源 VAD 不存在，跳过复制（不影响核心功能）: {_vad_src}")

for lib_name in builtin_third_party_libs:
    # 同时复制对应的版本元数据目录（*.dist-info），解决版本校验、元数据读取问题
    import glob
    dist_info_dirs = glob.glob(os.path.join(site_packages_path, f"{lib_name}-*.dist-info"))
    
    # 兼容目录包、单文件.py/.pyd/.so模块两种形式，自动识别源路径
    src_lib_path = None
    is_dir = False
    # 优先检查目录形式的包
    src_dir_path = os.path.join(site_packages_path, lib_name)
    if os.path.isdir(src_dir_path):
        src_lib_path = src_dir_path
        is_dir = True
    else:
        # 检查单文件形式的模块
        for ext in ['.py', '.pyd', '.so']:
            src_file_path = os.path.join(site_packages_path, f"{lib_name}{ext}")
            if os.path.isfile(src_file_path):
                src_lib_path = src_file_path
                is_dir = False
                break
    
    if src_lib_path:
        dst_lib_path = os.path.join(target_lib_dir, lib_name)
        # 先清理目标路径旧残留（兼容目录/文件两种形式）
        if os.path.exists(dst_lib_path):
            if os.path.isdir(dst_lib_path):
                shutil.rmtree(dst_lib_path)
            else:
                os.remove(dst_lib_path)
        # 根据源类型选择复制方式:目录递归复制，单文件直接复制
        if is_dir:
            shutil.copytree(src_lib_path, dst_lib_path)
        else:
            shutil.copy2(src_lib_path, dst_lib_path)
        # 复制dist-info元数据目录（所有包的元数据都是目录形式，逻辑不变）
        for dist_info_src in dist_info_dirs:
            dist_info_name = os.path.basename(dist_info_src)
            dist_info_dst = os.path.join(target_lib_dir, dist_info_name)
            if os.path.exists(dist_info_dst):
                shutil.rmtree(dist_info_dst)
            shutil.copytree(dist_info_src, dist_info_dst)
        print(f"✅ 内置第三方库 [{lib_name}] 复制完成（含版本元数据），和本地环境100%一致，无扫描漏项")
    else:
        print(f"⚠️  当前Python环境未检测到 [{lib_name}] 库，跳过内置复制，将走外部系统路径加载")

# === 手动将说明文档复制到exe同级目录，兼容DOCS_DIR优先查找逻辑，避免文档在_internal目录找不到 ===
docs_output_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT')
for doc_file in ['AI_GZT_User_Guide.md', 'THIRD_PARTY_LICENSES.md']:
    src_doc = os.path.join(target_lib_dir, doc_file)
    dst_doc = os.path.join(docs_output_dir, doc_file)
    if os.path.exists(src_doc):
        shutil.copy2(src_doc, dst_doc)
        print(f"✅ 说明文档 [{doc_file}] 已复制到exe同级目录")
    else:
        print(f"⚠️  未找到源文档 [{doc_file}]，跳过复制")

# === 阶段 E（PACK-SLIM-001）:打包后清理嵌入权重 ===
# 依据实施方案 §阶段 A 用户拍板:gte-small-zh 目录结构保留（config/tokenizer/vocab 约 2MB 继续打包），
# 只排除权重 pytorch_model.bin（59MB）。因 PyInstaller --add-data 按目录整体投递、
# 无法在 add-data 层按文件名排除，故在此处（PyInstaller 完成之后、Inno Setup 编译之前）
# 从 dist 产物中删除权重文件，确保安装包内不含 59MB 权重。
# 删除失败不中断打包（仅告警），避免因权限/占用导致整个打包流程报废。
_weight_rel_candidates = [
    os.path.join('_internal', 'gte-small-zh', 'pytorch_model.bin'),  # 标准落点（目录 add-data 进 _internal）
    os.path.join('gte-small-zh', 'pytorch_model.bin'),               # 兜底:万一布局变化落在 exe 同级
]
_removed_weight = False
for _rel in _weight_rel_candidates:
    _p = os.path.join(BASE_DIR, 'dist', 'AI_GZT', _rel)
    if os.path.isfile(_p):
        try:
            _sz_mb = round(os.path.getsize(_p) / (1024 * 1024), 1)
            os.remove(_p)
            print(f"✅ 阶段E清理:已删除嵌入权重 {_rel}（{_sz_mb} MB）")
            _removed_weight = True
        except Exception as _e:
            print(f"⚠️  阶段E清理:删除权重失败 {_p}，原因: {_e}")
if not _removed_weight:
    print("ℹ️  阶段E清理:dist 中未发现 pytorch_model.bin（源目录可能本就未放权重），无需删除")

# 校验 gte-small-zh 目录仍有配置文件（防止误删导致记忆检索彻底不可用）
_gte_check_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT', '_internal', 'gte-small-zh')
if os.path.isdir(_gte_check_dir):
    _cfg_ok = os.path.isfile(os.path.join(_gte_check_dir, 'config.json'))
    print(f"✅ 阶段E校验:gte-small-zh 目录保留，config.json {'存在' if _cfg_ok else '缺失(需检查!)'}")
else:
    print("⚠️  阶段E校验:dist 中未找到 gte-small-zh 目录（源目录可能不存在）")

# === 自动编译Inno Setup安装包（可选，未安装Inno Setup时自动跳过，不影响绿色包输出） ===
import subprocess

def find_inno_setup_compiler():
    """自动识别Inno Setup编译器路径，兼容32/64位系统默认安装位置"""
    possible_paths = [
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for path in possible_paths:
        if os.path.exists(path):
            return path
    return None

iscc_path = find_inno_setup_compiler()
installer_ok = None  # None=跳过, True=成功, False=失败
if iscc_path:
    print("\n🔨 检测到Inno Setup，开始编译安装向导...")
    setup_script = os.path.join(BASE_DIR, "setup.iss")
    installer_path = os.path.join(BASE_DIR, "dist", "AI_GZT_Setup_V2.0.exe")

    def _clean_stale_installer():
        """编译前先清掉残留输出。

        【PACK-ISCC-RETRY-001】根因:旧 Setup.exe 被杀毒软件/资源管理器/同步软件持有句柄时，
        ISCC 会在「Updating icons (Setup.exe)」阶段抛 EndUpdateResource failed (110) 并中止，
        随后 bat 仍打印「打包全部完成」——形成假成功。清理 + 重试可消掉绝大多数偶发占用。
        """
        try:
            if os.path.exists(installer_path):
                os.remove(installer_path)
                print(f"🧹 已清理旧安装包残留: {installer_path}")
        except Exception as _e:
            print(f"⚠️  旧安装包无法删除（可能被杀毒软件占用）: {_e}")

    def _run_iscc():
        return subprocess.run([iscc_path, setup_script], cwd=BASE_DIR).returncode

    _clean_stale_installer()
    _rc = _run_iscc()
    if _rc != 0:
        import time as _time
        print("⚠️  首次编译失败，5 秒后清理残留并重试一次（多为杀毒软件瞬时占用输出文件）...")
        _time.sleep(5)
        _clean_stale_installer()
        _rc = _run_iscc()
    installer_ok = (_rc == 0)
    if installer_ok:
        _mb = os.path.getsize(installer_path) / 1024 / 1024 if os.path.exists(installer_path) else 0
        print(f"✅ 安装包编译成功: {installer_path}（{_mb:.1f} MB）")
    else:
        print("⚠️  安装包编译失败。常见原因与处理:")
        print("   1) 杀毒软件占用输出文件（Inno 原始报错即此提示）→ 把 dist 目录加入白名单后重跑")
        print("   2) 上一次安装包仍在运行 / 被资源管理器预览 → 关闭后重跑")
        print("   3) dist 被网盘或同步软件锁定 → 暂停同步后重跑")
else:
    print("\nℹ️  未检测到Inno Setup 6，跳过安装包编译，绿色版已生成")
    print("💡 如需生成标准安装向导，请安装Inno Setup 6后重新运行打包脚本: https://jrsoftware.org/isdl.php")

print("\n" + "=" * 60)
if installer_ok is False:
    print("⚠️  打包结束：绿色版已完成，但安装包未生成（原因见上方 ISCC 输出）")
else:
    print("✅ 打包全部完成！" + ("（绿色版 + 安装包）" if installer_ok else "（仅绿色版）"))

# 【2026-12-09】写入"首次安装"标记：仅安装/解压后第一次启动时提示词同步会询问
try:
    for _d in (os.path.join("dist", "AI_GZT"), os.path.join("dist", "AI_GZT", "_internal")):
        _fp = os.path.join(_d, "install_fresh.flag")
        if os.path.isdir(_d):
            with open(_fp, "w", encoding="utf-8") as _f:
                _f.write("fresh")
            print(f"✅ 首次安装标记已写入: {_fp}")
except Exception as _fe:
    print(f"⚠️ 首次安装标记写入失败（不影响运行）: {_fe}")
print(f"📁 可执行文件位于: {os.path.join(BASE_DIR, 'dist', 'AI_GZT', 'AI_GZT.exe')}")
if installer_ok:
    print(f"📦 安装包位于: {installer_path}")

# 安装包失败要让 bat 收到非 0 返回码，避免终端继续打印「打包完成」
if installer_ok is False:
    sys.exit(1)
