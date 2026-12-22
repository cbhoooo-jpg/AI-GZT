# -*- coding: utf-8 -*-
"""
AI智能助手 PyInstaller 打包脚本（全外置依赖版 / NoDeps）
功能:将整个工作台打包为可一键安装的程序；所有第三方依赖全部外置，用户需先自行安装依赖
使用方法:直接运行 python build_nodeps.py

【孪生文件声明】
本脚本由 build.py 复制而来，公共逻辑需与 build.py 保持同步。
后续若升级 Python 版本 / 修改依赖清单 / 调整 Inno 探测路径，请同步修改 build.py 与本文件。
"""

import os
import sys
import re
import dis

# 尽早将控制台输出切到 UTF-8，避免 GBK 控制台 emoji 输出崩溃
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

# 获取项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 定义要打包的单文件数据
data_files = [
    # 注:12 个旧本地 html（chat_float / chat_ui / file_editor / sample / web_* 等）已随前端
    # 整体迁移至 Vue 构建产物（AI-GZT-v2/dist，见下方 data_dirs），源文件已物理删除，
    # 此处同步清理，防止 PyInstaller 因"找不到数据文件"直接中断打包。
    'config.example.json', 'models_config.example.json', 'prompt_templates.json', 'requirements.txt',
    'logo.png', 'app_icon.ico', 'editor_empty_bg.png',
    'AI_GZT_User_Guide.md', 'THIRD_PARTY_LICENSES.md',
    # 【FIX-PLUGIN-HOSTDATAS-001】插件子进程需要的宿主模块（与 build.py 同一清单，保持两脚本一致）
    # 闭包依据: tools/intelligent_file_editor.py 顶层 import backup_service（safe_file_editor 用）；
    #   plugins/video_editor 延迟 import media_reader；media_reader 函数内 import asr_manager/asr_engine；
    #   asr_manager 顶层 import download_manager。tools/ 目录已由 data_dirs 覆盖。
    'media_reader.py', 'backup_service.py', 'asr_manager.py', 'asr_engine.py', 'download_manager.py',
    # 【FIX-PLUGIN-HOSTDATAS-002】与 build.py 同一清单:base_tools 被 backup_service 函数内延迟 import
    #   （repo_root() / restore()），漏掉会让 repo_root() 静默回退到 _internal。
    'base_tools.py'
]

# 定义要打包的目录数据
data_dirs = [
    # 阶段 E（PACK-SLIM-001）:'bin'（ffmpeg 314MB）不再打包，改由前端按需下载到 EXE 同级 bin/；
    # 'gte-small-zh' 目录保留（config.json / tokenizer.json / vocab.txt 约 2MB 必须进包），
    # 仅权重 pytorch_model.bin 由下方「阶段 E 权重清理」段从 dist 中删除（--add-data 无法按文件名排除）。
    # 【FIX-PLUGIN-SINGLE-001】'plugins' 不再打进 _internal（与 build.py 同一改动）；
    # 内置插件只由 setup.iss / setup_external.iss 从项目根 plugins 铺到 {app}\plugins。
    'static', 'plugin_templates', 'tools', 'gte-small-zh',
    'AI-GZT-v2/dist'  # 新前端构建产物（打包后落点: _internal/AI-GZT-v2/dist，与 api_server.py 的 _WEBAPP_DIST_DIR 一致，避免每次手动同步）
]

# 定义隐藏导入（项目本地模块 + 被exclude的第三方库依赖的标准库模块，不依赖PyInstaller自动扫描）
hidden_imports = [
    # 项目本地模块，确保所有本地代码被正确打包
    'rag_manager', 'api_server', 'llm_client',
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
    'stats_reset',
    'rag_write_queue',
    'context_compactor',
    'context_compactor_tokens',
    'message_context',
    'native_tools',
    'ledger_stats',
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
    '--name=AI_GZT_NoDeps',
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

# 添加排除模块
# 【全外置版核心策略】除 Python 标准库外，所有第三方库一律排除，不打包进产物。
# 用户运行前必须先执行「Python和依赖安装.bat」安装全部依赖；缺失依赖时
# main.py 会打印明确指引（版本软提示 + 缺依赖兜底），不会静默闪退。
excludes = [
    # 非核心调试类标准库（不需要打包，运行时自动加载系统版本）
    'unittest', 'doctest', 'pdb', 'profile', 'pstats',
    # === 非核心可选第三方依赖排除，不内置 ===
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
    # === 【全外置版专属】真外置清单:以下库一律不打包，全部由用户机 site-packages 提供 ===
    # GUI 框架（内置浏览器/悬浮窗）
    'PySide6', 'shiboken6',
    # 数值/图像/文本处理
    'numpy', 'PIL', 'lxml', 'psutil', 'yaml',
    # 网络请求链路
    'certifi', 'charset_normalizer', 'idna', 'urllib3', 'requests',
    # OpenAI 及各传输层依赖
    'openai', 'httpx', 'httpcore', 'h11', 'anyio', 'sniffio',
    'distro', 'tqdm', 'annotated_types', 'typing_extensions', 'typing_inspection',
    'typing_inspection.typing_objects', 'typing_inspection.introspection', 'jiter',
    # Web 服务剩余件
    'starlette', 'click',
    # 资讯采集/定时任务/截图/拼音等可选功能依赖
    'newspaper3k', 'bs4', 'tldextract',
    'watchdog', 'apscheduler', 'pytz', 'tzlocal',
    'mss', 'screeninfo', 'pypinyin',
    'volcengine', 'tos',
    # chardet:frozen 环境下其 fallback 相对路径模块 __file__ 为空会抛 SystemError，排除后改从本机 site-packages 加载
    'chardet',
]

for mod in excludes:
    cmd.append(f'--exclude-module={mod}')

print("🚀 开始执行打包（全外置依赖版），可能需要几分钟时间，请耐心等待...")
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

# 执行打包
PyInstaller.__main__.run(cmd)

# === PACK-TCL-FIX-001 C:产物后置校验（兜底闸门） ===
# 任何上游原因（hook 覆盖、磁盘异常、PyInstaller 布局变更）导致的 Tcl/Tk 数据缺失，
# 都在编译安装包之前拦住，绝不产出必崩安装包。
_expected_runtime = [
    os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', '_internal', '_tcl_data', 'init.tcl'),
    os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', '_internal', '_tk_data', 'tk.tcl'),
]
_missing_runtime = [_p for _p in _expected_runtime if not os.path.exists(_p)]
if _missing_runtime:
    print("❌ 产物校验失败，Tcl/Tk 运行时数据缺失，中止打包:")
    for _mp in _missing_runtime:
        print(f"   缺失: {_mp}")
    sys.exit(1)
print("✅ 产物校验通过:_tcl_data/init.tcl 与 _tk_data/tk.tcl 均存在")

# === 全外置版说明 ===
# builtin_third_party_libs 置空，跳过"手动复制第三方库"环节。与 build.py 的差异点就在此:
# build.py 会把核心启动库复制进 _internal，本脚本一律不复制，所有依赖全部由用户机 site-packages
# 提供（通过 main.py 的外部依赖注入加载）。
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
def _lib_exists(lib_name, site_path):
    """检查第三方库是否存在，兼容目录包、单文件.py/.pyd/.so模块形式"""
    if os.path.isdir(os.path.join(site_path, lib_name)):
        return True
    for ext in ['.py', '.pyd', '.so']:
        if os.path.isfile(os.path.join(site_path, f"{lib_name}{ext}")):
            return True
    return False

required_core_libs = ['numpy', 'fastapi', 'pydantic', 'pydantic_core', 'jiter', 'typing_extensions', 'uvicorn', 'openai']
missing_libs = [lib for lib in required_core_libs if not _lib_exists(lib, site_packages_path)]
if missing_libs:
    print(f"❌ 打包环境错误:当前Python环境缺失核心依赖 {missing_libs}")
    print("💡 请先激活安装了requirements.txt所有依赖的项目虚拟环境，再执行build_nodeps.py打包脚本！")
    sys.exit(1)
print(f"✅ 打包环境校验通过:{site_packages_path}")

# 需要内置的第三方库列表（全外置版:置空，不复制任何库）
builtin_third_party_libs = []
# PyInstaller单目录模式下的内置库存放路径
target_lib_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', '_internal')

# === 补建 data_dirs 中的空目录（PyInstaller 的 --add-data 按目录内文件递归收集，空目录不会生成目标目录，此处统一兜底补建，确保产物结构完整） ===
for d in data_dirs:
    empty_dir_dst = os.path.join(target_lib_dir, d)
    if not os.path.exists(empty_dir_dst):
        os.makedirs(empty_dir_dst, exist_ok=True)
        print(f"✅ 补建空目录 [{d}] -> {empty_dir_dst}（PyInstaller 按文件收集，空目录不会自动生成）")

# 全外置版:builtin_third_party_libs 为空，下方循环不会复制任何库，保留结构以便与 build.py 对照
for lib_name in builtin_third_party_libs:
    import glob
    dist_info_dirs = glob.glob(os.path.join(site_packages_path, f"{lib_name}-*.dist-info"))
    src_lib_path = None
    is_dir = False
    src_dir_path = os.path.join(site_packages_path, lib_name)
    if os.path.isdir(src_dir_path):
        src_lib_path = src_dir_path
        is_dir = True
    else:
        for ext in ['.py', '.pyd', '.so']:
            src_file_path = os.path.join(site_packages_path, f"{lib_name}{ext}")
            if os.path.isfile(src_file_path):
                src_lib_path = src_file_path
                is_dir = False
                break
    if src_lib_path:
        dst_lib_path = os.path.join(target_lib_dir, lib_name)
        if os.path.exists(dst_lib_path):
            if os.path.isdir(dst_lib_path):
                shutil.rmtree(dst_lib_path)
            else:
                os.remove(dst_lib_path)
        if is_dir:
            shutil.copytree(src_lib_path, dst_lib_path)
        else:
            shutil.copy2(src_lib_path, dst_lib_path)
        for dist_info_src in dist_info_dirs:
            dist_info_name = os.path.basename(dist_info_src)
            dist_info_dst = os.path.join(target_lib_dir, dist_info_name)
            if os.path.exists(dist_info_dst):
                shutil.rmtree(dist_info_dst)
            shutil.copytree(dist_info_src, dist_info_dst)
        print(f"✅ 内置第三方库 [{lib_name}] 复制完成（含版本元数据）")
    else:
        print(f"⚠️  当前Python环境未检测到 [{lib_name}] 库，跳过内置复制，将走外部系统路径加载")

# === 手动将说明文档复制到exe同级目录，兼容DOCS_DIR优先查找逻辑，避免文档在_internal目录找不到 ===
docs_output_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps')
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
    _p = os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', _rel)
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
_gte_check_dir = os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', '_internal', 'gte-small-zh')
if os.path.isdir(_gte_check_dir):
    _cfg_ok = os.path.isfile(os.path.join(_gte_check_dir, 'config.json'))
    print(f"✅ 阶段E校验:gte-small-zh 目录保留，config.json {'存在' if _cfg_ok else '缺失(需检查!)'}")
else:
    print("⚠️  阶段E校验:dist 中未找到 gte-small-zh 目录（源目录可能不存在）")

# === 自动编译Inno Setup安装包（使用独立的外置版脚本 setup_external.iss） ===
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
if iscc_path:
    print("\n🔨 检测到Inno Setup，开始编译安装向导...")
    setup_script = os.path.join(BASE_DIR, "setup_external.iss")
    result = subprocess.run([iscc_path, setup_script], cwd=BASE_DIR)
    if result.returncode == 0:
        installer_path = os.path.join(BASE_DIR, "dist", "AI_GZT_NoDeps_Setup_V2.0.exe")
        print(f"✅ 安装包编译成功: {installer_path}")
    else:
        print("⚠️  安装包编译失败，请检查setup_external.iss脚本或Inno Setup安装是否正常")
else:
    print("\nℹ️  未检测到 Inno Setup 6，跳过安装包编译，绿色版已生成")
    print("💡 如需生成标准安装向导，请安装 Inno Setup 6 后重新运行打包脚本: https://jrsoftware.org/isdl.php")
print("\n✅ 打包全部完成（全外置依赖版）！")

try:
    _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "AI_GZT_NoDeps")
    if os.path.isdir(_d):
        with open(os.path.join(_d, "install_fresh.flag"), "w", encoding="utf-8") as _f:
            _f.write("fresh")
        print("✅ 首次安装标记已写入（外置版）")
except Exception as _fe:
    print(f"⚠️ 首次安装标记写入失败: {_fe}")
print(f"📁 可执行文件位于: {os.path.join(BASE_DIR, 'dist', 'AI_GZT_NoDeps', 'AI_GZT_NoDeps.exe')}")
