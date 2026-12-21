# 全局异常捕获，防止打包后闪退无法看到错误
import sys
# 强制标准输出/错误为UTF-8:避免打包版在中文Windows（GBK控制台）打印emoji触发UnicodeEncodeError秒退
if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if sys.stderr is not None:
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
import faulthandler
# 启用C层崩溃栈捕获，彻底解决无提示静默闪退问题，C层abort/段错误时会打印完整调用栈
faulthandler.enable(all_threads=True)
import traceback
import os
import json
import timeit

import time as _boot_time

# 【T-194】启动分段计时:_boot_ts() 返回「相对进程创建时刻」的秒数,供 调试X/8 打印点读各段耗时
_BOOT_PC0 = _boot_time.perf_counter()


def _boot_ts():
    """进程启动至今的秒数(Windows 用 GetProcessTimes 取真实创建时刻;失败回退到模块加载时刻)。"""
    try:
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            _k32 = ctypes.windll.kernel32
            _k32.GetCurrentProcess.restype = wintypes.HANDLE
            _k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                             ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
            _k32.GetProcessTimes.restype = wintypes.BOOL
            _creation = wintypes.FILETIME()
            _exit = wintypes.FILETIME()
            _kernel = wintypes.FILETIME()
            _user = wintypes.FILETIME()
            if _k32.GetProcessTimes(_k32.GetCurrentProcess(), ctypes.byref(_creation),
                                    ctypes.byref(_exit), ctypes.byref(_kernel), ctypes.byref(_user)):
                _raw = (_creation.dwHighDateTime << 32) | _creation.dwLowDateTime
                _start_unix = (_raw - 116444736000000000) / 10000000.0
                _delta = _boot_time.time() - _start_unix
                if _delta >= 0:
                    return _delta
    except Exception:
        pass
    return _boot_time.perf_counter() - _BOOT_PC0

# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# ------------------------------
# 单实例互斥校验:防止重复启动多个程序
# ------------------------------
def _check_single_instance():
    # 开发调试时加--multi-instance参数可跳过单实例限制
    if "--multi-instance" in sys.argv:
        return True
    # 源码版（非打包运行）不做单实例互斥校验，避免被安装版/残留进程占锁导致静默秒退无法启动
    if not getattr(sys, "frozen", False):
        return True
    # 测试期临时取消安装版工作台互斥:直接放行（删掉下面这一行 return 即可恢复原互斥逻辑）
    return True
    if sys.platform != "win32":
        # 非Windows平台暂不处理，直接放行
        return True
    try:
        import ctypes
        from ctypes import wintypes
        # 全局唯一互斥体名称，Local前缀表示当前会话隔离，不同Windows用户互不影响
        mutex_name = "Local\\AI_GZT_SingleInstance_v1.0"
        kernel32 = ctypes.windll.kernel32
        # 创建互斥体（不初始拥有，仅用于存在性检测，进程退出后系统自动释放）
        mutex_handle = kernel32.CreateMutexW(None, False, mutex_name)
        # 检查互斥体是否已存在（表示已有程序实例运行）
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            # 已有实例运行，查找并激活主窗口
            user32 = ctypes.windll.user32
            # 窗口枚举回调函数类型定义
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            found_main_hwnd = None
            
            def _enum_windows_callback(hwnd, lparam):
                nonlocal found_main_hwnd
                # 检查窗口是否设置了程序唯一标识属性
                if user32.GetPropW(hwnd, "AI_GZT_Main_Window_v1"):
                    found_main_hwnd = hwnd
                    return False  # 找到目标窗口后停止枚举
                return True  # 继续枚举下一个窗口
            
            # 枚举所有顶层窗口
            user32.EnumWindows(WNDENUMPROC(_enum_windows_callback), 0)
            
            if found_main_hwnd:
                # 恢复窗口（从最小化/隐藏/托盘状态还原）
                SW_RESTORE = 9
                user32.ShowWindow(found_main_hwnd, SW_RESTORE)
                # 将窗口置顶并激活获得焦点
                user32.SetForegroundWindow(found_main_hwnd)
                user32.BringWindowToTop(found_main_hwnd)
            
            # 释放当前进程的互斥体句柄
            if mutex_handle:
                kernel32.CloseHandle(mutex_handle)
            # 退出当前重复启动的实例
            sys.exit(0)
        
        # 互斥体创建成功，当前为第一个运行实例，保存句柄防止被GC回收
        global _single_instance_mutex_handle
        _single_instance_mutex_handle = mutex_handle
        return True
    except Exception as e:
        # 校验过程异常不阻塞程序启动，仅打印提示，降级允许多开
        print(f"⚠️ 单实例校验失败，降级允许多开: {str(e)}")
        return True

# 全局保存互斥体句柄，保持生命周期和程序一致
_single_instance_mutex_handle = None
# 程序最早期执行单实例校验，最早拦截重复启动
_check_single_instance()

# ------------------------------
# 控制台窗口显示控制:根据配置自动隐藏/显示后端控制台，默认隐藏（普通用户模式）
# ------------------------------
def _init_console_visibility():
    """根据配置文件控制控制台窗口显示状态，在所有输出前执行避免黑框闪烁"""
    # 非Windows平台无需处理控制台逻辑
    if sys.platform != 'win32':
        return True
    try:
        # 读取配置文件，优先使用用户设置
        base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(base_dir, "config.json")
        show_console = False  # 默认隐藏控制台，普通用户无黑框体验
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
                show_console = config.get("show_debug_console", False)
        
        # 调用Windows API控制控制台窗口显示
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            # SW_HIDE = 0 隐藏窗口，SW_SHOW = 5 显示窗口
            ctypes.windll.user32.ShowWindow(hwnd, 5 if show_console else 0)
        return show_console
    except Exception as e:
        # 配置读取失败时默认隐藏，不影响主程序运行
        print(f"⚠️ 控制台显示配置读取失败，默认隐藏: {str(e)}")
        return False

# 提前执行控制台显示控制，在所有print前完成，避免黑框闪烁
_show_debug_console = _init_console_visibility()
# ------------------------------
# 通用标准库兼容工具函数（一劳永逸解决PyInstaller裁剪标准库导致的导入错误）
# ------------------------------
# 已注册的兼容包集合，自动处理所有子模块导入（覆盖import语句和属性访问两种场景）
_compat_packages = set()

def _create_compat_module(name, is_package=False, attrs=None):
    """
    创建兼容标准库模块，支持自动子模块懒加载
    :param name: 模块全路径名，如'unittest'/'xml.etree'
    :param is_package: 是否为包（支持子模块导入）
    :param attrs: 模块初始属性/方法字典
    """
    import types
    module = types.ModuleType(name)
    # 补全__file__属性为虚拟兼容模块路径，非空字符串符合Python模块规范，避免被PyInstaller/inspect判定为内置模块
    module.__file__ = f"<compatibility module '{name}'>"
    if is_package:
        module.__path__ = []
        # 注册到兼容包集合，支持import语句自动导入子模块
        _compat_packages.add(name)
        # 子模块自动懒加载:导入不存在的子模块时自动创建兼容模块，支持多级嵌套（属性访问场景）
        def __getattr__(attr_name):
            # 魔术属性（双下划线开头结尾）直接抛出AttributeError，不触发子模块创建，避免特殊属性访问错误
            if attr_name.startswith('__') and attr_name.endswith('__'):
                raise AttributeError(f"module '{name}' has no attribute '{attr_name}'")
            submodule_name = f"{name}.{attr_name}"
            if submodule_name not in sys.modules:
                # 自动创建子兼容模块，默认标记为包支持多级子模块
                submodule = _create_compat_module(submodule_name, is_package=True)
                setattr(module, attr_name, submodule)
            return sys.modules[submodule_name]
        module.__getattr__ = __getattr__
    # 补全通用空兼容类，支持任意继承、属性访问、调用、迭代、上下文管理，满足99%第三方库调用需求
    class _CompatObject:
        def __init__(self, *args, **kwargs):
            pass
        def __call__(self, *args, **kwargs):
            return _CompatObject()
        def __getattr__(self, attr_name):
            return _CompatObject()
        def __iter__(self):
            return iter([])
        def __bool__(self):
            return False
        def __enter__(self):
            return _CompatObject()
        def __exit__(self, *args):
            return False
    module._CompatObject = _CompatObject
    # 注入初始属性
    if attrs:
        for attr_name, attr_value in attrs.items():
            setattr(module, attr_name, attr_value)
    # 注册到全局模块表
    sys.modules[name] = module
    return module

# 全局导入钩子:拦截所有import语句，自动为已注册兼容包创建子模块，覆盖import xxx.yyy场景
class _CompatModuleFinder:
    @classmethod
    def find_spec(cls, fullname, path=None, target=None):
        # 检查是否是已注册兼容包的子模块
        for pkg_name in _compat_packages:
            if fullname.startswith(pkg_name + '.'):
                # 自动创建子兼容模块，默认标记为包支持多级嵌套
                submodule = _create_compat_module(fullname, is_package=True)
                # 返回合法的模块spec，让Python导入系统正常加载
                import importlib.util
                return importlib.util.spec_from_loader(fullname, loader=None, is_package=True)
        return None

# 注册导入钩子到sys.meta_path最前端，优先处理兼容包导入
import sys
sys.meta_path.insert(0, _CompatModuleFinder)
# 容错导入pdb模块，兼容PyInstaller打包后缺失pdb的情况
try:
    import pdb
except ImportError:
    class _CompatPdb:
        def __init__(self, *args, **kwargs):
            pass
        def set_trace(self, *args, **kwargs):
            pass
        def reset(self, *args, **kwargs):
            pass
        def set_continue(self, *args, **kwargs):
            pass
        def set_quit(self, *args, **kwargs):
            pass
    pdb = _create_compat_module('pdb', attrs={
        'set_trace': lambda *args, **kwargs: None,
        'Pdb': _CompatPdb
    })

# 容错导入pickletools模块，兼容PyInstaller打包后缺失pickletools的情况
try:
    import pickletools
except ImportError:
    pickletools = _create_compat_module('pickletools', attrs={
        'dis': lambda *args, **kwargs: None,
        'genops': lambda *args, **kwargs: iter([]),
        'optimize': lambda data: data
    })

# 容错导入unittest模块，兼容PyInstaller打包后缺失unittest的情况
try:
    import unittest
except ImportError:
    class _CompatTestCase:
        def __init__(self, *args, **kwargs):
            pass
        def setUp(self, *args, **kwargs):
            pass
        def tearDown(self, *args, **kwargs):
            pass
        def assertEqual(self, *args, **kwargs):
            pass
        def assertTrue(self, *args, **kwargs):
            pass
        def assertFalse(self, *args, **kwargs):
            pass
    # 创建unittest父包，开启自动子模块懒加载，无需手动补全mock/case/util/result等子模块
    unittest = _create_compat_module('unittest', is_package=True, attrs={
        'TestCase': _CompatTestCase,
        'main': lambda *args, **kwargs: None
    })
    # 预初始化mock子模块核心属性，确保Mock/MagicMock/patch等常用对象可直接访问
    _mock_module = _create_compat_module('unittest.mock', attrs={
        'Mock': unittest._CompatObject,
        'MagicMock': unittest._CompatObject,
        'patch': lambda *args, **kwargs: lambda func: func,
        'patch.object': lambda *args, **kwargs: lambda func: func
    })
    unittest.mock = _mock_module

# 容错导入doctest模块，兼容PyInstaller打包后缺失doctest的情况
try:
    import doctest
except ImportError:
    class _CompatDocTestFinder:
        def __init__(self, *args, **kwargs):
            pass
        def find(self, *args, **kwargs):
            return []
    class _CompatDocTestRunner:
        def __init__(self, *args, **kwargs):
            pass
        def run(self, *args, **kwargs):
            return None
    doctest = _create_compat_module('doctest', attrs={
        'DocTestFinder': _CompatDocTestFinder,
        'DocTestRunner': _CompatDocTestRunner,
        'testmod': lambda *args, **kwargs: None,
        'run_docstring_examples': lambda *args, **kwargs: None,
        'register_optionflag': lambda *args, **kwargs: 0
    })

# 容错导入xml包，兼容PyInstaller打包后缺失xml标准库的情况
try:
    import xml.etree.ElementTree
except ImportError:
    # 创建xml父包，开启自动子模块懒加载，自动兼容etree/dom/sax/parsers等所有子模块
    xml = _create_compat_module('xml', is_package=True)
    # 预初始化etree子模块核心属性，满足配置解析需求
    _etree_module = _create_compat_module('xml.etree', is_package=True, attrs={
        'Element': xml._CompatObject,
        'ElementTree': xml._CompatObject,
        'parse': lambda *args, **kwargs: xml._CompatObject(),
        'fromstring': lambda *args, **kwargs: xml._CompatObject(),
        'tostring': lambda *args, **kwargs: b''
    })
    xml.etree = _etree_module
    # 绑定ElementTree到etree模块，兼容from xml.etree import ElementTree导入方式
    sys.modules['xml.etree.ElementTree'] = _etree_module

# 容错导入profile/pstats性能分析模块，兼容PyTorch profiler导入依赖
try:
    import profile
except ImportError:
    class _CompatProfile:
        def __init__(self, *args, **kwargs):
            pass
    profile = _create_compat_module('profile', attrs={
        'Profile': _CompatProfile
    })
try:
    import pstats
except ImportError:
    class _CompatStats:
        def __init__(self, *args, **kwargs):
            pass
    pstats = _create_compat_module('pstats', attrs={
        'Stats': _CompatStats
    })

# 容错导入tomllib模块（Python3.11+内置TOML解析），兼容huggingface_hub/transformers配置解析依赖
try:
    import tomllib
except ImportError:
    tomllib = _create_compat_module('tomllib', attrs={
        'load': lambda *args, **kwargs: {},
        'loads': lambda *args, **kwargs: {}
    })
# 容错导入optparse模块，兼容PyInstaller打包后缺失optparse的情况（sentence_transformers核心依赖）
try:
    import optparse
except ImportError:
    class _CompatOptionParser:
        def __init__(self, *args, **kwargs):
            pass
        def add_option(self, *args, **kwargs):
            return self
        def parse_args(self, *args, **kwargs):
            return (_CompatObject(), [])
        def error(self, msg: str = ""):
            pass
    optparse = _create_compat_module('optparse', attrs={
        'OptionParser': _CompatOptionParser,
        'Option': _CompatObject,
        'Values': _CompatObject,
        'make_option': lambda *args, **kwargs: _CompatObject()
    })

def handle_exception(exc_type, exc_value, exc_traceback):
    error_msg = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    print("❌ 程序发生致命错误:")
    print(error_msg)
    try:
        base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        log_path = os.path.join(base_dir, "crash_error.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(error_msg)
        print(f"✅ 错误日志已保存到: {log_path}")
    except:
        pass
    try:
        input("按回车键退出...")
    except EOFError:
        pass

sys.excepthook = handle_exception

# 跳过transformers torch版本安全检查，本地自用无风险
"""
主程序启动文件
"""
import os
print(f"[{_boot_ts():6.2f}s] ✅ [调试1/8] 程序启动，开始配置环境变量")
os.environ['TRANSFORMERS_SKIP_TORCH_LOAD_SAFETY_CHECK'] = '1'
os.environ['PYNVML_SUPPRESS_DEPRECATION_WARNING'] = '1'
# 解决Windows平台下torch/numpy/faiss等数学库重复加载OpenMP运行时导致的C层静默abort闪退问题（官方推荐方案，无副作用）
os.environ['KMP_DUPLICATE_LIB_OK'] = 'TRUE'


def _resolve_rag_cpu_threads():
    """计算RAG向量编码线程数:读取config.json的rag_cpu_threads(0=自动默认上限8，>0=手动上限，1=单线程保命)
    实际线程=max(1,min(上限,逻辑核心数-1))，低配自动降、高配自动升，禁止写死线程数。
    """
    import json as _json
    _default_limit = 8
    _limit = 0
    try:
        _base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        _cfg_path = os.path.join(_base_dir, "config.json")
        if os.path.exists(_cfg_path):
            with open(_cfg_path, "r", encoding="utf-8") as _f:
                _cfg = _json.load(_f)
            _limit = int(_cfg.get("rag_cpu_threads", 0))
    except Exception:
        _limit = 0
    if _limit == 1:
        return 1
    if _limit <= 0:
        _limit = _default_limit
    _cores = os.cpu_count() or 1
    return max(1, min(_limit, max(1, _cores - 1)))


RAG_CPU_THREADS = _resolve_rag_cpu_threads()

# 按config.json配置设置所有数学计算库线程数，兼顾多核提速与多线程冲突防护
os.environ['OMP_NUM_THREADS'] = str(RAG_CPU_THREADS)
os.environ['MKL_NUM_THREADS'] = str(RAG_CPU_THREADS)
os.environ['OPENBLAS_NUM_THREADS'] = str(RAG_CPU_THREADS)
os.environ['NUMEXPR_NUM_THREADS'] = str(RAG_CPU_THREADS)
os.environ['VECLIB_MAXIMUM_THREADS'] = str(RAG_CPU_THREADS)
os.environ['NUMBA_NUM_THREADS'] = str(RAG_CPU_THREADS)
# 禁用所有C扩展多线程并行，彻底避免线程池冲突
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
os.environ['OMP_THREAD_LIMIT'] = str(RAG_CPU_THREADS)
# 强制protobuf使用纯Python实现，彻底解决C扩展版本ABI兼容问题导致的静默崩溃
os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION'] = 'python'
# 禁用huggingface遥测、版本检查和联网请求，适配无网络/网络受限环境，避免导入时联网卡住或触发C层崩溃
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['TRANSFORMERS_NO_ADVISORY_WARNINGS'] = '1'
os.environ['HF_HUB_DISABLE_SYMLINKS_WARNING'] = '1'
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'
# 端口自动检测工具函数
def get_available_port(start_port=8000, max_port=8100):
    import socket
    for port in range(start_port, max_port+1):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
                return port
        except OSError:
            continue
    raise RuntimeError(f"8000~8100区间所有端口都被占用，请关闭占用程序后重试")
# 获取可用端口，全局统一使用
SERVER_PORT = get_available_port()
print(f"✅ 自动适配可用端口：{SERVER_PORT}")
import os
import threading
import time
import sys
# PySide6和浏览器懒加载，避免主程序强依赖
QApplication = None
AIBrowserWindow = None
Qt = None
def load_qt_modules():
    global QApplication, AIBrowserWindow, Qt, QWidget, QVBoxLayout, QObject, Slot, QWebEngineView, QWebChannel, QMenu, QAction
    try:
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QMenu
        from PySide6.QtCore import Qt, QObject, Slot
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtGui import QAction
        from PySide6.QtWebChannel import QWebChannel
        from ai_browser import AIBrowserWindow
        return True
    except Exception as e:
        print(f"⚠️ 浏览器模块加载失败：{str(e)}，主程序仍可正常运行，请手动打开浏览器访问聊天地址")
        return False

# 初始化核心模块
# 兼容PyInstaller打包环境:打包后优先使用_internal目录，开发环境使用__file__所在目录
import sys as _sys
if getattr(_sys, 'frozen', False):
    _exe_dir = os.path.dirname(_sys.executable)
    _internal_dir = os.path.join(_exe_dir, "_internal")
    _BASE_DIR = _internal_dir if os.path.exists(_internal_dir) else _exe_dir
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))

try:
    import faulthandler as _fh
    _crash_log_dir = os.path.join(_BASE_DIR, "logs")
    os.makedirs(_crash_log_dir, exist_ok=True)
    _crash_fp = open(os.path.join(_crash_log_dir, "crash_fatal.log"), "a", encoding="utf-8")
    _fh.enable(file=_crash_fp, all_threads=True)
except Exception:
    pass
LORA_PATH = os.path.join(_BASE_DIR, "current_lora.bin")
# 训练样本配置
TRAIN_SAMPLE_FILE = os.path.join(_BASE_DIR, "train_data.txt")

# 提前声明全局导出变量，解决api_server导入失败问题
llm = None
# 【T-196】rag_manager 单例必须在模块级绑定：api_server 有「值快照」
#   `from main import TRAIN_SAMPLE_FILE, rag_manager`（导入期取值）与
#   `_rag_queue.configure(rag_manager.add_file, ...)`（绑定方法）。
#   向量依赖虽已延迟加载，但单例本身是轻量构造（不导入 torch、不加载模型），此处即可创建；
#   若留 None，上述两处会拿到 None，_init_rag_queue 直接 AttributeError。
try:
    from rag_manager import rag_manager as _rag_singleton
    rag_manager = _rag_singleton
except Exception as _rag_init_err:
    print(f"⚠️ rag_manager 单例初始化失败（向量检索将降级）: {_rag_init_err}")
    rag_manager = None
download_manager = None
browser_window = None
main_browser = None

def get_system_python_cmd():
    """
    检测系统可用的Python命令，优先返回3.11版本，兼容多版本共存场景
    返回:可用的Python命令字符串，检测失败返回None
    """
    import subprocess
    import sys
    
    # 目标版本:优先匹配程序内置的Python 3.11
    target_major = 3
    target_minor = 11
    
    # 按优先级排序检测命令:Windows专属py启动器 > python > python3
    # py -3.11是Windows多版本Python共存的标准调用方式，可精准指定版本
    candidate_cmds = []
    if sys.platform == "win32":
        candidate_cmds.append(["py", "-3.11"])
    candidate_cmds.extend([["python"], ["python3"]])
    
    # 第一轮:优先查找版本完全匹配3.11的Python
    for cmd_parts in candidate_cmds:
        try:
            check = subprocess.run(
                cmd_parts + ["--version"],
                capture_output=True, text=True, timeout=5, creationflags=CREATE_NO_WINDOW
            )
            if check.returncode != 0:
                continue
            # 解析版本号，兼容"Python 3.11.4"格式
            version_output = check.stdout.strip() or check.stderr.strip()
            parts = version_output.split()
            if len(parts) >= 2:
                version_str = parts[1]
                version_parts = version_str.split(".")
                if len(version_parts) >= 2:
                    major = int(version_parts[0])
                    minor = int(version_parts[1])
                    if major == target_major and minor == target_minor:
                        # 版本完全匹配，返回命令列表（统一格式，避免后续调用嵌套问题）
                        return cmd_parts
        except (subprocess.TimeoutExpired, FileNotFoundError, ValueError, IndexError):
            continue
    
    # 第二轮:找不到3.11版本，回退到任意可用版本，保持原有降级逻辑
    for cmd_parts in candidate_cmds:
        try:
            check = subprocess.run(
                cmd_parts + ["--version"],
                capture_output=True, text=True, timeout=5, creationflags=CREATE_NO_WINDOW
            )
            if check.returncode == 0:
                # 统一返回命令列表格式
                return cmd_parts
        except (subprocess.TimeoutExpired, FileNotFoundError):
            continue
    
    return None

# 全局持久化保存DLL目录句柄，必须和程序生命周期一致，防止被GC回收导致DLL搜索路径自动失效
dll_dir_handles = []

def inject_external_dependencies():
    """
    打包环境下检测外部Python环境，版本匹配则注入外部site-packages到sys.path末尾
    开发环境直接跳过（开发环境已有完整依赖）
    注入到末尾确保不覆盖exe内部核心模块，插件可读取外部依赖
    """
    # 仅在打包环境下执行注入逻辑
    if not getattr(sys, 'frozen', False):
        return
    
    print(f"[{_boot_ts():6.2f}s] ✅ [调试4.5/8] 检测外部向量检索依赖环境...")
    
    try:
        import subprocess
        import site
        
        # 1. 获取系统可用的Python命令（兼容python3）
        print(f"[{_boot_ts():6.2f}s] ⏱ [调试4.51/8] 依赖注入·subprocess 阶段开始")
        python_cmd = get_system_python_cmd()
        if not python_cmd:
            print("⚠️ 未检测到系统Python环境（python/python3均不可用），向量检索功能将降级运行（仅元数据记忆）")
            return
        
        # 2. 【T-202】原 --version / sys.prefix / site-packages 三个 subprocess 合并为 1 个:
        #    一次 -c 依次输出 version / sys.prefix / site-packages（逐行），Python 启动开销只付一次
        _probe_code = (
            "import sys, site; "
            "print(sys.version.split()[0]); "
            "print(sys.prefix); "
            "print('\\n'.join(site.getsitepackages()))"
        )
        _probe = subprocess.run(
            python_cmd + ["-c", _probe_code],
            capture_output=True, text=True, timeout=5, creationflags=CREATE_NO_WINDOW
        )
        print(f"[{_boot_ts():6.2f}s] ⏱ [调试4.52/8] 依赖注入·subprocess 阶段结束（rc={_probe.returncode}）")
        if _probe.returncode != 0:
            print("⚠️ 未检测到系统Python环境，向量检索功能将降级运行（仅元数据记忆）")
            return
        _probe_lines = [ln.strip() for ln in (_probe.stdout or "").splitlines()]
        if not _probe_lines or not _probe_lines[0]:
            print("⚠️ 未获取到系统Python版本信息，向量检索功能将降级运行（仅元数据记忆）")
            return
        # 解析系统Python版本（合并探测输出第 1 行）
        system_py_version = _probe_lines[0]
        system_py_major_minor = ".".join(system_py_version.split(".")[:2])

        # exe内部Python版本
        exe_py_version = f"{sys.version_info.major}.{sys.version_info.minor}"
        
        # 3. 版本兼容性提示:不再因版本不匹配中断注入，避免"全外置依赖版"在非3.11环境完全无法启动
        #    仅提示推荐版本；C扩展模块（numpy/pydantic_core/jiter等）ABI与内置解释器不匹配时可能加载失败
        if system_py_major_minor != exe_py_version:
            print(f"⚠️ 检测到系统Python {system_py_version}，程序内置Python {exe_py_version}，部分C扩展依赖可能因版本差异加载失败，将继续尝试注入外部依赖")
            print("💡 推荐使用 Python 3.11（本项目「Python和依赖安装.bat」安装的即为 3.11），可确保全部依赖兼容")
        else:
            print(f"✅ Python版本匹配:{system_py_version}")
        
        # 4. 获取系统Python的标准库路径、C扩展DLL路径和第三方库路径
        # 4.1 安装根目录（合并探测输出第 2 行）
        lib_path = None
        dlls_path = None
        py_prefix = None
        if len(_probe_lines) > 1 and _probe_lines[1]:
            py_prefix = _probe_lines[1]
            # 纯Python标准库存放路径
            lib_path = os.path.join(py_prefix, "Lib")
            # C扩展二进制模块、内置DLL存放路径（Windows平台Python特有）
            dlls_path = os.path.join(py_prefix, "DLLs")
            
            # 兼容非Windows环境的标准库路径
            if not os.path.exists(lib_path):
                try:
                    import sysconfig
                    lib_path = sysconfig.get_path('stdlib')
                    # 非Windows环境下C扩展路径和stdlib同目录，无需单独DLLs目录
                    dlls_path = None
                except:
                    lib_path = None
                    dlls_path = None
        
        # 4.2 第三方库 site-packages 路径（合并探测输出第 3 行起）
        site_packages_paths = [p for p in _probe_lines[2:] if p]

        if not site_packages_paths and not lib_path:
            print("⚠️ 无法获取系统Python依赖路径，跳过依赖注入")
            return
        
        # 5. 注入外部依赖路径（追加到sys.path末尾，优先级低于内置核心模块，避免覆盖内置模块导致兼容问题）
        # 注入顺序:先C扩展DLLs目录 → 纯Python标准库Lib目录 → 第三方库site-packages目录
        # 内置已有的模块优先使用内置版本，仅补全PyInstaller裁剪掉的缺失模块，零冲突风险
        injected_count = 0
        injected_paths = set() # 路径去重集合，避免重复注入（Windows下不区分大小写，统一转小写比对）
        # 使用全局dll_dir_handles列表持久化保存句柄，函数执行完不会被GC回收
        global dll_dir_handles
        
        # 5.1 先注入C扩展DLLs目录（存放_sqlite3/_ssl/_hashlib等.pyd二进制模块、sqlite3.dll等依赖动态库）
        if dlls_path and os.path.exists(dlls_path) and dlls_path not in sys.path and dlls_path not in injected_paths:
            sys.path.append(dlls_path)
            injected_paths.add(dlls_path)
            injected_count += 1
            print(f"✅ 已注入外部C扩展模块路径:{dlls_path}")
            # Python3.8+适配:将DLLs目录加入系统DLL搜索路径，确保pyd文件依赖的动态库可正常加载
            if sys.platform == 'win32' and sys.version_info >= (3, 8):
                try:
                    handle = os.add_dll_directory(dlls_path)
                    dll_dir_handles.append(handle)
                except Exception as dll_err:
                    print(f"⚠️ 添加DLL搜索路径失败（不影响核心功能）:{str(dll_err)}")
        
        # 5.2 注入纯Python标准库路径，解决optparse/xml/unittest等边缘标准库缺失问题
        if lib_path and os.path.exists(lib_path) and lib_path not in sys.path and lib_path not in injected_paths:
            sys.path.append(lib_path)
            injected_paths.add(lib_path)
            injected_count += 1
            print(f"✅ 已注入外部标准库路径:{lib_path}")
        
        # 5.3 注入第三方库路径，复用本地torch/sentence_transformers等大依赖
        for pkg_path in site_packages_paths:
            if pkg_path and os.path.exists(pkg_path) and pkg_path not in sys.path and pkg_path not in injected_paths:
                sys.path.append(pkg_path)
                injected_paths.add(pkg_path)
                injected_count += 1
                print(f"✅ 已注入外部第三方库路径:{pkg_path}")
        
        # 5.4 第三方C扩展依赖DLL目录自动扫描（解决所有C++编写的第三方库DLL加载失败问题，覆盖faiss/torch/opencv等）
        # Python3.8+ Windows平台仅加入sys.path不会自动加入DLL搜索路径，需要显式add_dll_directory
        # 注意:os.add_dll_directory返回的句柄必须持久化保存到全局列表，否则被GC回收后目录会自动从搜索路径移除
        if sys.platform == 'win32' and sys.version_info >= (3, 8):
            c_ext_dll_dirs = []
            # 遍历所有已注入的site-packages路径和Python根目录，自动检测所有C扩展依赖目录
            scan_paths = site_packages_paths.copy()
            if py_prefix:
                scan_paths.append(py_prefix)
            # 常见C扩展依赖目录名（覆盖99%的第三方C扩展库DLL存放位置）
            dll_dir_names = {"lib", "bin", "dlls", ".libs", "Library/bin"}
            # 无关目录名，直接跳过不扫描
            skip_dirs = {"__pycache__", "contrib", "tests", "docs", "swig", "python", "include", "licenses", "examples"}
            
            for pkg_path in scan_paths:
                if not pkg_path or not os.path.exists(pkg_path):
                    continue
                # site-packages/Python根目录本身也加入DLL搜索路径，部分安装方式依赖DLL直接存放在根目录
                c_ext_dll_dirs.append(pkg_path)
                # 遍历所有一级子目录，自动识别所有包含DLL的依赖目录（覆盖faiss/torch/sentence_transformers/opencv等所有C扩展库）
                for sub_item in os.listdir(pkg_path):
                    if sub_item.lower() in skip_dirs:
                        continue
                    sub_path = os.path.join(pkg_path, sub_item)
                    if not os.path.isdir(sub_path):
                        continue
                    # 包名本身就是已知C扩展库（faiss/torch等），直接加入目录
                    if sub_item.lower() in {"faiss", "torch", "sentence_transformers", "opencv", "pyarrow", "numpy", "safetensors", "tokenizers", "scipy", "pil", "regex", "transformers", "huggingface_hub", "filelock", "fsspec", "sentencepiece"}:
                        c_ext_dll_dirs.append(sub_path)
                    # 子目录名匹配常见DLL目录名，自动加入
                    # 【T-202】.libs 改为后缀匹配，补上 faiss_cpu.libs / numpy.libs / scipy.libs / pandas.libs
                    if sub_item.lower() in dll_dir_names or sub_item.lower().endswith(".libs"):
                        c_ext_dll_dirs.append(sub_path)
                    # 【修复漏扫缺陷】对所有子目录（无论是否在已知C扩展列表），自动扫描其下一级子目录中的DLL目录（覆盖sentencepiece/.libs、torch/lib等所有二级DLL目录结构，无需手动维护包列表）
                    try:
                        for lib_sub_item in os.listdir(sub_path):
                            if lib_sub_item.lower() in dll_dir_names or lib_sub_item.lower().endswith(".libs"):
                                lib_sub_path = os.path.join(sub_path, lib_sub_item)
                                if os.path.isdir(lib_sub_path):
                                    c_ext_dll_dirs.append(lib_sub_path)
                    except Exception:
                        pass
                # 检测全局第三方依赖目录（覆盖所有可能的依赖存放位置）
                for sub_dir_name in dll_dir_names:
                    global_libs = os.path.join(pkg_path, sub_dir_name)
                    if os.path.exists(global_libs) and os.path.isdir(global_libs):
                        c_ext_dll_dirs.append(global_libs)
            
            # 手动添加Python根目录下的Library/bin核心系统依赖目录（通用扫描扫不到这个二级目录，存放vcruntime/libgcc/libstdc++等所有C扩展依赖的系统运行时）
            if py_prefix:
                library_bin = os.path.join(py_prefix, "Library", "bin")
                if os.path.exists(library_bin) and os.path.isdir(library_bin):
                    c_ext_dll_dirs.append(library_bin)
            
            print(f"[{_boot_ts():6.2f}s] ⏱ [调试4.53/8] 依赖注入·DLL目录扫描结束（候选 {len(c_ext_dll_dirs)} 个）")
            # 去重（Windows平台路径不区分大小写，统一转小写比对避免重复），逐个添加到DLL搜索路径
            # 【T-202】注册前用 os.scandir 预判目录内是否有 *.dll，无 DLL 的目录直接跳过（不注册、不打日志）
            added_dll_count = 0
            seen_paths = set()
            for dll_dir in c_ext_dll_dirs:
                # 路径规范化+大小写不敏感去重
                norm_path = os.path.normpath(dll_dir)
                path_key = norm_path.lower() if sys.platform == 'win32' else norm_path
                if path_key in seen_paths:
                    continue
                seen_paths.add(path_key)
                try:
                    dll_count = 0
                    with os.scandir(norm_path) as _scan_it:
                        for _ent in _scan_it:
                            if _ent.name.lower().endswith('.dll'):
                                dll_count += 1
                    if dll_count <= 0:
                        continue
                    handle = os.add_dll_directory(norm_path)
                    dll_dir_handles.append(handle)
                    added_dll_count += 1
                    print(f"✅ 已添加第三方C扩展DLL搜索路径:{norm_path}（包含{dll_count}个DLL文件）")
                except Exception as dll_err:
                    print(f"⚠️ 添加DLL搜索路径失败（不影响核心功能）:{norm_path}，原因:{str(dll_err)}")
            
            print(f"[{_boot_ts():6.2f}s] ⏱ [调试4.54/8] 依赖注入·add_dll_directory 注册结束（{added_dll_count} 个）")
            if added_dll_count > 0:
                print(f"✅ 共添加{added_dll_count}个第三方C扩展DLL搜索目录，DLL路径句柄已全局持久化保存，faiss/torch等所有C扩展库可正常加载")
        
        if injected_count > 0:
            print(f"✅ 外部依赖注入完成，共注入{injected_count}个路径，插件可读取外部依赖，向量检索功能已启用完整模式")
        else:
            print("⚠️ 未找到可注入的site-packages路径，向量检索功能将降级运行")
            
    except subprocess.TimeoutExpired:
        print("⚠️ 检测外部Python环境超时，向量检索功能将降级运行")
    except Exception as e:
        print(f"⚠️ 检测外部依赖环境异常:{str(e)}，向量检索功能将降级运行")

# 【T-196】向量检索重依赖(torch/scipy/sklearn/transformers/sentence_transformers)延迟加载
#   原先在启动期直接导入(约 19s)；现改为首次 RAG 操作/后台预热时调用，幂等。
_RAG_PRELOAD_DONE = False
_RAG_PRELOAD_LOCK = threading.Lock()


def preload_rag_dependencies():
    """首次 RAG 操作/后台预热时导入向量检索依赖并注入 rag_manager；返回是否完成。"""
    global _RAG_PRELOAD_DONE
    if _RAG_PRELOAD_DONE:
        return True
    with _RAG_PRELOAD_LOCK:
        if _RAG_PRELOAD_DONE:
            return True
        try:
            _preload_rag_impl()
        except Exception as _pe:
            print(f"[RAG] 依赖预加载异常（降级运行）: {_pe}")
        _RAG_PRELOAD_DONE = True
    return _RAG_PRELOAD_DONE


def _preload_rag_impl():
    # 依赖注入后重新尝试导入向量检索依赖，更新模块全局变量
    try:
        print("🔍 开始导入torch...")
        import torch
        # torch导入成功后按config.json的rag_cpu_threads(全局RAG_CPU_THREADS)设置线程数，与启动时环境变量保持一致
        if hasattr(torch, 'set_num_threads'):
            torch.set_num_threads(RAG_CPU_THREADS)
        if hasattr(torch, 'set_num_interop_threads'):
            torch.set_num_interop_threads(max(1, RAG_CPU_THREADS))
        print("🔍 torch导入成功，开始预加载numpy/scipy/PIL/sklearn等依赖C扩展...")
        # 提前预加载sentence_transformers依赖的C扩展，避免内部动态加载时顺序冲突
        import numpy
        # 兼容numpy 2.x与基于numpy 1.x编译的旧版C扩展库（如faiss）的ABI不兼容问题
        if numpy.__version__.startswith('2.'):
            # 注入numpy 1.x兼容的_ARRAY_API私有属性，解决旧版C扩展找不到API符号报错
            # 旧版C扩展会同时从numpy顶层和numpy.core.multiarray两个路径查找该符号，两处都要注入确保兼容
            _array_api = None
            try:
                from numpy._core import multiarray as _multiarray
                _array_api = _multiarray._ARRAY_API
            except Exception:
                # 兼容不同numpy 2.x子版本的路径差异
                try:
                    import numpy.core.multiarray as _multiarray
                    _array_api = _multiarray._ARRAY_API
                except Exception as np_compat_err:
                    print(f"⚠️ numpy 2.x兼容垫片注入失败，旧版C扩展可能加载失败: {str(np_compat_err)}")
            
            if _array_api is not None:
                # 1. 注入到numpy顶层模块
                if not hasattr(numpy, '_ARRAY_API'):
                    numpy._ARRAY_API = _array_api
                # 2. 注入到numpy.core.multiarray模块，兼容旧版C扩展直接从该路径导入符号
                try:
                    import numpy.core.multiarray
                    if not hasattr(numpy.core.multiarray, '_ARRAY_API'):
                        numpy.core.multiarray._ARRAY_API = _array_api
                except Exception:
                    pass
        import scipy
        # 显式预加载scipy最底层的深层核心子模块（从底向上加载，避免上层模块导入时触发懒加载失败）
        # 必须先加载array_api_compat系列最底层子模块，再加载sparse等上层模块，顺序不能反
        import scipy._lib.array_api_compat
        import scipy._lib.array_api_compat.numpy
        import scipy._lib.array_api_compat.numpy.fft
        import scipy.sparse
        import PIL
        # 【消除C扩展冲突隐患】sklearn导入时会自动检测并导入pandas/pyarrow，
        # pyarrow的C++扩展和已加载的torch/numpy存在DLL符号冲突，会触发非致命访问违例
        # 临时注册兼容模块，让sklearn使用空兼容对象，不触发真实C扩展加载
        _temp_compat_modules = []
        for _mod_name in ['pandas', 'pyarrow']:
            if _mod_name not in sys.modules:
                # 预注入__version__属性，满足sklearn版本检查要求（>=1.4即可），无需真实加载pandas/pyarrow
                _compat_mod = _create_compat_module(_mod_name, is_package=True, attrs={
                    '__version__': '2.0.0'
                })
                _temp_compat_modules.append(_mod_name)
        import sklearn
        # 导入完成后移除临时兼容注册，恢复真实模块导入能力（向量检索不需要pandas/pyarrow，不影响核心功能）
        for _mod_name in _temp_compat_modules:
            if _mod_name in sys.modules:
                del sys.modules[_mod_name]
        print("🔍 依赖C扩展预加载成功，开始导入tokenizers...")
        import tokenizers
        print("🔍 tokenizers导入成功，开始导入safetensors...")
        import safetensors
        print("🔍 safetensors导入成功，开始导入transformers...")
        import transformers
        print("🔍 transformers导入成功，开始导入sentencepiece...")
        import sentencepiece
        print("🔍 sentencepiece导入成功，开始导入sentence_transformers核心子模块...")
        from sentence_transformers import models
        print("🔍 sentence_transformers.models导入成功，开始导入util...")
        from sentence_transformers import util
        print("🔍 sentence_transformers.util导入成功，开始导入datasets...")
        from sentence_transformers import datasets
        print("🔍 sentence_transformers.datasets导入成功，开始导入evaluation...")
        from sentence_transformers import evaluation
        print("🔍 sentence_transformers.evaluation导入成功，开始导入主SentenceTransformer类...")
        import sentence_transformers
        
        print("🔍 开始导入rag_manager...")
        import faiss
        import rag_manager as _rag_mod
        _rag_mod.faiss = faiss
        _rag_mod.np = numpy
        _rag_mod.HAS_RAG_DEPENDENCIES = True
        _rag_mod.torch = torch
        _rag_mod.SentenceTransformer = sentence_transformers.SentenceTransformer
        print("✅ 向量检索依赖注入成功，已更新模块全局变量")
    except Exception as e:
        print(f"⚠️ 向量检索依赖注入失败，向量检索功能将降级运行，详细原因:{str(e)}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    # 【2026-12-09】安装程序调用：只做提示词同步（不启动工作台）
    if "--prompts-sync" in sys.argv:
        try:
            import prompt_sync
            print("[PromptSync] 安装后提示词检查:", prompt_sync.ask_and_apply(force=True))
        except Exception as _e:
            print(f"[PromptSync] 失败（忽略）: {_e}")
        sys.exit(0)
    # 【FLOAT-010】启动代码指纹（P0 排查锚点，每次启动必打）
    # 根因:真机 cmd 完全没有 FLOAT-006/008 的任何日志，实证用户运行的是旧版本代码
    #      （旧进程未重启 / 旧副本），而不是"日志被吞"。本行用于让代码自证版本。
    # 看不到本行 = 跑的不是最新代码，先重启再说，不必怀疑业务逻辑。
    try:
        import datetime as _fp_dt
        _fp_mtime = _fp_dt.datetime.fromtimestamp(os.path.getmtime(__file__)).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        _fp_mtime = 'unknown'
    print(f"[FLOAT-DISPATCH] 🔖 代码指纹 FLOAT-010 | main.py mtime={_fp_mtime} | file={os.path.abspath(__file__)}", flush=True)

    # 启动时检测外部依赖，版本匹配则注入路径
    inject_external_dependencies()
    
    # 【T-203】llm_client 导入与 init_llm() 移出启动主路径（frozen 实测该段 ~3.76s）：
    #   llm_client.llm 现在是惰性代理（永不为 None），首次真正调用（如 /v1/chat/completions）
    #   才导入 openai/httpx 并建客户端；api_server/api_models 的 `from llm_client import llm`
    #   值快照拿到的也是同一个代理，不会取到 None。
    
    # ==============================================
    # 【零风险终极方案】标准库导入路径优先级调整（完全不删除任何模块，零崩溃风险）
    # 原理:
    # 1. 已加载的模块（Python核心、PyInstaller启动钩子依赖）完全不碰，它们已经正常跑完启动流程，动了反而有风险
    # 2. 仅调整导入路径优先级，让后续新导入标准库/导入标准库子模块时，优先加载系统Python的完整版本
    # 3. 完全不需要维护白名单，不需要删除任何模块，100%不会出现删错核心模块的问题
    # 4. 一劳永逸，不管Python/PyInstaller/依赖版本怎么升级都自动兼容，零维护成本
    # ==============================================
    if getattr(sys, 'frozen', False):
        print(f"[{_boot_ts():6.2f}s] ✅ [调试4.6/8] 调整标准库导入路径优先级，强制使用系统完整版本...")
        system_lib_path = None
        try:
            import subprocess
            # 复用和依赖注入一致的逻辑获取系统Python标准库路径
            python_cmd = get_system_python_cmd()
            if python_cmd:
                # 获取系统Python安装根目录
                prefix_check = subprocess.run(
                    python_cmd + ["-c", "import sys; print(sys.prefix)"],
                    capture_output=True, text=True, timeout=5, creationflags=CREATE_NO_WINDOW
                )
                if prefix_check.returncode == 0:
                    py_prefix = prefix_check.stdout.strip()
                    system_lib_path = os.path.join(py_prefix, "Lib")
                    # 兼容非Windows环境
                    if not os.path.exists(system_lib_path):
                        try:
                            import sysconfig
                            system_lib_path = sysconfig.get_path('stdlib')
                        except:
                            system_lib_path = None
        except Exception as e:
            print(f"⚠️ 获取系统标准库路径失败，将使用已注入路径: {str(e)}")
        
        adjusted_count = 0
        if system_lib_path and os.path.exists(system_lib_path):
            # 1. 把系统标准库路径插到sys.path最前面，优先级高于PyInstaller临时解压目录
            # 后续新导入顶级标准库模块时，优先从系统路径找完整版本
            if system_lib_path in sys.path:
                sys.path.remove(system_lib_path)
            sys.path.insert(0, system_lib_path)
            adjusted_count += 1
            
            # 2. 遍历所有已加载的标准库包（有__path__属性的包，比如multiprocessing/concurrent/xml等）
            # 把系统Lib路径下对应的包目录加到该模块的__path__最前面，解决子模块导入找不到的问题
            # 后续导入子模块时，Python会优先从系统路径找完整子模块，不会因为主模块是PyInstaller打包的就找不到子模块
            for mod_name, mod in list(sys.modules.items()):
                # 只处理顶级标准库包（跳过子模块、非包模块、第三方模块、私有模块）
                if '.' in mod_name or not hasattr(mod, '__path__'):
                    continue
                if mod_name not in sys.stdlib_module_names:
                    continue
                # 拼接系统标准库下对应的包目录路径
                system_pkg_path = os.path.join(system_lib_path, mod_name)
                if os.path.exists(system_pkg_path) and system_pkg_path not in mod.__path__:
                    # 插到__path__最前面，优先级最高
                    mod.__path__.insert(0, system_pkg_path)
                    adjusted_count += 1
            
            # 【修复http包残缺问题】预先导入http标准库包，手动添加系统路径到__path__，解决PyInstaller打包的http缺少cookies等子模块问题
            import http
            system_http_path = os.path.join(system_lib_path, 'http')
            if os.path.exists(system_http_path) and system_http_path not in http.__path__:
                http.__path__.insert(0, system_http_path)
                adjusted_count += 1
            # 【修复logging包残缺问题】预先导入logging标准库包，手动添加系统路径到__path__，解决PyInstaller打包的logging缺少config等子模块问题
            import logging
            system_logging_path = os.path.join(system_lib_path, 'logging')
            if os.path.exists(system_logging_path) and system_logging_path not in logging.__path__:
                logging.__path__.insert(0, system_logging_path)
                adjusted_count += 1
        
        # 仅清理明确排除的调试类标准库残缺占位模块（这些是非核心调试工具，零风险删除，后续导入自动加载系统完整版本）
        debug_mods_to_clean = {'unittest', 'doctest', 'pdb', 'profile', 'pstats'}
        cleaned_debug_count = 0
        for mod_name in debug_mods_to_clean:
            if mod_name in sys.modules:
                del sys.modules[mod_name]
                cleaned_debug_count += 1
            # 从兼容包集合中移除，禁止导入钩子自动为这些模块创建空兼容子模块，确保后续导入加载系统完整版本
            _compat_packages.discard(mod_name)
        
        print(f"✅ 标准库导入路径调整完成，共调整{adjusted_count}个路径优先级，清理{cleaned_debug_count}个调试类残缺模块占位，后续导入将自动使用系统Python完整版本")
    
    print(f"[{_boot_ts():6.2f}s] ✅ [调试5/8] 向量记忆缓存已下线（上下文改用账本模式），跳过初始化")
    print(f"[{_boot_ts():6.2f}s] ✅ [调试6/8] 向量记忆缓存已下线")
    # 加载所有已安装插件
    from tool_template_manager import ToolTemplateManager
    ToolTemplateManager.load_plugins()
    print("✅ 插件加载完成")
    # 新增：初始化代码RAG知识库
    from rag_manager import rag_manager
    print(f"[{_boot_ts():6.2f}s] ✅ [调试6.5/8] 代码RAG知识库初始化完成")
    print(f"[{_boot_ts():6.2f}s] ✅ [调试7/8] 所有核心模块初始化完成，启动统一API服务")
    # 把当前主模块注册为main模块，解决api_server导入时找不到变量的问题
    import sys
    sys.modules['main'] = sys.modules['__main__']
    # 所有全局变量初始化完成后再导入api_server，彻底解决循环导入问题
    import api_server

    # 启动兼容OpenAI标准的API服务（子线程运行，不阻塞主程序），使用统一自动适配的端口
    # 接收实际启动端口，同步更新全局变量，避免端口检测时间差导致的不一致问题
    SERVER_PORT = api_server.start_api_server(port=SERVER_PORT)
    
    # 启动文件变动自动同步监听服务（后台守护线程，不阻塞主程序，主程序退出自动销毁）
    from auto_sync_monitor import start_monitor
    sync_thread = threading.Thread(target=start_monitor, daemon=True)
    sync_thread.start()
    print(f"[{_boot_ts():6.2f}s] ✅ [调试7.5/8] 文件变动自动同步监听服务已启动，文件变动实时同步")

    # 【T-197】后台延迟预热向量检索依赖：启动主路径已不导入（约 12s），避免拖慢首屏；
    #   延迟 45s 起守护线程，错开 30s 的「批量更新项目手册」（约 6s CPU），避免同时争抢 GIL/磁盘。
    #   预热前若有 RAG 操作，rag_manager._ensure_ready() 会走同一把锁同步等待，不会重复导入。
    def _warmup_rag_deps():
        try:
            time.sleep(45)
            preload_rag_dependencies()
            print(f"[{_boot_ts():6.2f}s] ✅ [预热] 向量检索依赖后台加载完成")
        except Exception as _we:
            print(f"⚠️ 向量检索依赖后台预热失败（不影响运行，首次 RAG 操作时会再次尝试）: {_we}")

    threading.Thread(target=_warmup_rag_deps, name="rag-warmup", daemon=True).start()
    
    # 等待2秒确保所有服务启动完成
    time.sleep(2)
    
    # 启动内置浏览器 + 悬浮窗（统一Qt框架，零线程冲突）
    qt_loaded = load_qt_modules()
    if qt_loaded:
        try:
            qt_app = QApplication(sys.argv)
            # 主线程 UI 调用桥：供 API 工作线程把 Tk 截图等 UI 操作调度回 Qt 主线程，避免 Tcl 跨线程崩溃
            try:
                from PySide6.QtCore import QObject as _QObject, Signal as _QSignal, Slot as _QSlot, Qt as _QtConn
                class _UiInvoker(_QObject):
                    _req = _QSignal(object)
                    def __init__(self):
                        super().__init__()
                        self._req.connect(self._handle, _QtConn.QueuedConnection)
                    @_QSlot(object)
                    def _handle(self, item):
                        fn, args, kwargs, box = item
                        try:
                            box["value"] = fn(*args, **kwargs)
                        except BaseException as _e:
                            box["error"] = _e
                        finally:
                            box["event"].set()
                    def call(self, fn, *args, **kwargs):
                        import threading as _th
                        ev = _th.Event()
                        box = {"event": ev}
                        self._req.emit((fn, args, kwargs, box))
                        if not ev.wait(180):
                            raise TimeoutError("主线程 UI 操作超时")
                        if "error" in box:
                            raise box["error"]
                        return box.get("value")
                ui_invoker = _UiInvoker()
                sys.modules['main'].ui_invoker = ui_invoker
            except Exception as _ui_err:
                print(f"⚠️ UI 调用桥初始化失败: {_ui_err}", flush=True)
            
            
            # 1. 后台仅预加载浏览器框架，不打开任何页面、不显示，完全静默
            main_browser = AIBrowserWindow(home_url=f"http://127.0.0.1:{SERVER_PORT}/webapp/", auto_open_home=False, show_immediately=False)
            browser_window = main_browser
            main_browser.setWindowFlag(Qt.WindowType.Tool)
            # 给主窗口设置全局唯一标识，供单实例校验时查找并激活已有窗口
            import ctypes
            _user32 = ctypes.windll.user32
            _user32.SetPropW(int(main_browser.winId()), "AI_GZT_Main_Window_v1", 1)
            from PySide6.QtCore import QTimer
            def _preload_workbench():
                # 原有open_page逻辑完全不变
                web_view = main_browser.open_page(f"http://127.0.0.1:{SERVER_PORT}/webapp/", page_id="workbench", title="AI工作台")
                # 【修复空指针问题】加web_view有效性校验，避免对象为空时报错
                if web_view and hasattr(web_view, 'loadFinished'):
                    # 【修复时序问题】页面加载完成后再隐藏，避免Web引擎资源被提前回收
                    def _hide_after_load(ok):
                        if ok:
                            main_browser.hide()
                    web_view.loadFinished.connect(_hide_after_load)
            # 调用预加载逻辑，初始化工作台
            _preload_workbench()

            # 全局信号总线定义
            from PySide6.QtCore import Signal
            import queue
            class GlobalSignalBus(QObject):
                # 浏览器打开URL信号:参数为要打开的URL字符串
                open_browser_url = Signal(str)
                # 浏览器操作请求信号:参数为请求字典，包含action、params、result_queue
                browser_operation_request = Signal(dict)
            
            # 初始化全局信号总线实例
            global_signal_bus = GlobalSignalBus()
            
            # 绑定信号到浏览器的槽函数，自动投递到UI主线程执行
            global_signal_bus.open_browser_url.connect(main_browser.open_new_tab)
            
            # 浏览器操作处理函数（在主线程执行，安全调用PySide6对象，彻底解决子线程崩溃问题）
            def handle_browser_operation(request: dict):
                action = request.get("action")
                params = request.get("params", {})
                result_queue = request.get("result_queue")
                try:
                    if action == "click":
                        selector = params.get("selector", "")
                        result = main_browser.execute_action("click", selector)
                        request["result"] = result
                    elif action == "input":
                        selector = params.get("selector", "")
                        value = params.get("value", "")
                        result = main_browser.execute_action("input", selector, value)
                        request["result"] = result
                    elif action == "extract":
                        keyword = params.get("query", "")
                        # get_page_text/get_page_html 已重构为同步方法（内部通过QEventLoop等待JS回调，自带5秒超时），直接同步调用即可
                        page_text = main_browser.get_page_text() or ""

                        # 降级方案:如果浏览器内核提取失败，改用get_page_html + BeautifulSoup解析
                        if not page_text.strip():
                            html = main_browser.get_page_html() or ""
                            if html.strip():
                                from bs4 import BeautifulSoup
                                soup = BeautifulSoup(html, "html.parser")
                                for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                                    tag.decompose()
                                page_text = soup.get_text(strip=True, separator="\n")

                        # 按关键词过滤提取相关段落
                        if keyword:
                            lines = page_text.split("\n")
                            relevant_lines = [line for line in lines if keyword in line]
                            extracted_content = "\n".join(relevant_lines) if relevant_lines else "未找到与关键词相关的内容"
                        else:
                            extracted_content = page_text

                        request["result"] = extracted_content
                    elif action == "get_html":
                        # 同步获取当前页面完整HTML源码，or ""兜底防止无活动标签时返回None
                        request["result"] = main_browser.get_page_html() or ""
                except Exception as e:
                    request["error"] = str(e)
                finally:
                    if result_queue:
                        result_queue.put(request)
            
            # 绑定浏览器操作请求信号到处理函数，自动投递到UI主线程执行
            global_signal_bus.browser_operation_request.connect(handle_browser_operation)
            
            # 注册信号总线到全局变量，所有插件都可以调用
            sys.modules['main'].__dict__['global_signal_bus'] = global_signal_bus
            
            # 2. 定义悬浮窗JS调用API（完全兼容原有前端代码，无需修改）
            class FloatAPI(QObject):
                @Slot()
                def show_workbench(self):
                    # 保留原有接口兼容旧逻辑
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(0, lambda: main_browser.open_ai_workbench())
                @Slot(str)
                def open_url(self, url: str):
                    # 新增开放给JS调用的打开URL接口
                    global_signal_bus.open_browser_url.emit(url)
                 
            # 3. 创建独立悬浮窗窗口（和pywebview体验100%一致）
            from PySide6.QtGui import QIcon
            float_window = QWidget()
            float_window.setWindowTitle("") # 隐藏标题文字，仅显示图标
            float_window.setWindowIcon(QIcon(os.path.join(_BASE_DIR, "app_icon.ico")))
            float_window.resize(420,720)
            float_window.setMinimumSize(380,500)
            float_window.setStyleSheet("background-color: #f5f5f5;")
            layout = QVBoxLayout(float_window)
            layout.setContentsMargins(0,0,0,0) # 无边距铺满窗口
            
            # 悬浮窗专用 WebView:覆盖 contextMenuEvent 提供中文右键菜单，显示上与主对话窗口保持一致
            class FloatWebView(QWebEngineView):
                """悬浮窗 WebView:内置中文右键菜单。
                菜单项与 ai_browser.CustomWebView 保持视觉一致，仅去除悬浮窗单页 SPA 无意义的"后退/前进"。"""

                def contextMenuEvent(self, event):
                    # 延迟导入:QWebEnginePage 在调用方为局部作用域，此处独立导入保证方法内可用
                    from PySide6.QtWebEngineCore import QWebEnginePage
                    menu = QMenu(self)

                    # ---------- 编辑类操作（原生功能） ----------
                    select_all_action = QAction("全选", self)
                    select_all_action.triggered.connect(lambda: self.page().triggerAction(QWebEnginePage.WebAction.SelectAll))
                    menu.addAction(select_all_action)

                    copy_action = QAction("复制", self)
                    copy_action.triggered.connect(lambda: self.page().triggerAction(QWebEnginePage.WebAction.Copy))
                    menu.addAction(copy_action)

                    cut_action = QAction("剪切", self)
                    cut_action.triggered.connect(lambda: self.page().triggerAction(QWebEnginePage.WebAction.Cut))
                    menu.addAction(cut_action)

                    paste_action = QAction("粘贴", self)
                    paste_action.triggered.connect(lambda: self.page().triggerAction(QWebEnginePage.WebAction.Paste))
                    menu.addAction(paste_action)

                    menu.addSeparator()

                    # ---------- 浏览器操作（悬浮窗为单页 SPA，省略"后退/前进"） ----------
                    reload_action = QAction("刷新页面", self)
                    reload_action.triggered.connect(lambda: self.reload())
                    menu.addAction(reload_action)

                    inspect_action = QAction("检查元素", self)
                    inspect_action.triggered.connect(lambda: self._open_devtools())
                    menu.addAction(inspect_action)

                    # 显示菜单
                    menu.exec(event.globalPos())

                def _open_devtools(self):
                    """打开独立"开发者工具"窗口。
                    悬浮窗的 CustomWebPage.createWindow 已被覆写（拦截新窗口并转发给主浏览器），
                    直接照搬主窗 setDevToolsPage(createWindow(...)) 会静默失效，
                    因此改为新建独立 QWebEngineView 承载 DevTools 页并 show()。"""
                    try:
                        if getattr(self, '_devtools_view', None) is not None:
                            # 已创建过则复用（同时保持强引用，避免窗口因局部变量被 GC 而闪退）
                            self.page().setDevToolsPage(self._devtools_view.page())
                            self._devtools_view.show()
                            self._devtools_view.raise_()
                            return
                        dev_view = QWebEngineView()
                        dev_view.setWindowTitle("开发者工具 - 检查元素")
                        dev_view.resize(1000, 640)
                        self._devtools_view = dev_view
                        self.page().setDevToolsPage(dev_view.page())
                        dev_view.show()
                    except Exception as e:
                        print(f"⚠️ 打开开发者工具失败: {e}")

            web_view = FloatWebView()
            # 允许JS弹出新窗口，解除弹窗拦截
            from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEnginePage, QWebEngineProfile
            # 【FLOAT-007 悬浮窗独立 profile】与派单窗 FLOAT-004 同范式:
            #   主窗 / 悬浮窗 / 派单窗此前共用 defaultProfile → 同 site instance → 同一 renderer 进程 → 同一 JS 主线程；
            #   悬浮窗 SPA（mode=float）持续运行时占用主线程，主窗路由点击排队被卡。
            #   独立 profile → 独立 renderer + 独立 JS 主线程 + 独立 localStorage，与主窗/派单窗完全隔离。
            #   采用与派单窗完全一致的 off-the-record 构造（不落盘、退出清理、不硬编码路径常量）。
            _float_profile = QWebEngineProfile(float_window)
            web_view.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows, True)
            web_view.settings().setAttribute(QWebEngineSettings.AllowWindowActivationFromJavaScript, True)
            
            # 处理JS的window.open请求，全部转发给内置浏览器打开
            class CustomWebPage(QWebEnginePage):
                def createWindow(self, window_type):
                    # 拦截所有新窗口请求，用内置浏览器打开
                    def _on_new_url(url):
                        # 统一使用全局预加载的浏览器实例，支持全链路标签页去重
                        global main_browser
                        url_str = url.toString()
                        # 工作台页面固定page_id实现去重，其他页面按需扩展
                        page_id = "workbench" if "/webapp" in url_str else None
                        main_browser.open_page(url_str, page_id=page_id)
                    # 监听新窗口的URL加载请求
                    dummy_page = QWebEnginePage(self)
                    dummy_page.urlChanged.connect(_on_new_url)
                    # 返回None禁止Qt自动创建新窗口，完全由我们自定义打开逻辑
                    return None
                
                def acceptNavigationRequest(self, url, type, is_main_frame):
                    # 拦截自定义协议打开工作台，不需要依赖任何JS注入
                    if url.toString() == 'local://open-ai-workbench':
                        from PySide6.QtCore import QTimer
                        QTimer.singleShot(0, lambda: main_browser.open_ai_workbench())
                        return False
                    return super().acceptNavigationRequest(url, type, is_main_frame)
            # 【FLOAT-007】:显式用独立 profile 的 page（QWebEnginePage(profile, parent) 二参重载），
            # 同派单窗 FLOAT-004:web_view 彻底走独立 renderer，主窗 JS 主线程不再被悬浮窗共享占用。
            web_view.setPage(CustomWebPage(_float_profile, web_view))
            
            # 用PySide6原生支持的QWebChannel暴露API，100%兼容无报错
            channel = QWebChannel()
            api = FloatAPI()
            channel.registerObject("api", api)
            web_view.page().setWebChannel(channel)
            # 注入pywebview兼容对象，加自动重试逻辑，等待后端服务启动
            retry_count = [0] # 用可变列表规避Python作用域问题，无需nonlocal
            def load_page():
                web_view.load(f"http://127.0.0.1:{SERVER_PORT}/webapp/#/page-o0x2f?mode=float")
            
            def on_load_finished(success):
                if not success and retry_count[0] < 10:
                    retry_count[0] += 1
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(1000, load_page) # 1秒后重试
                elif success:
                    # 加载成功后注入兼容代码，等待QWebChannel完全初始化再挂载对象
                    web_view.page().runJavaScript("""
                        document.addEventListener('DOMContentLoaded', () => {
                            new QWebChannel(qt.webChannelTransport, (channel) => {
                                // 完整兼容pywebview API，所有分支最终都唤醒预加载工作台
                                window.pywebview = {
                                    api: { show_workbench: () => channel.objects.api.show_workbench() },
                                    create_window: () => channel.objects.api.show_workbench()
                                };
                            });
                        });
                    """)
            
            web_view.loadFinished.connect(on_load_finished)
            # 悬浮窗复用新前端 SPA（page-o0x2f?mode=float），与主窗天然互通
            load_page()
            
            layout.addWidget(web_view)
            # 悬浮窗启动即显示，加载新前端 SPA 对话区
            float_window.show()
            print("✅ AI主窗口已启动（旧悬浮窗已停用）")

            # 3.5 派单独立窗口（FLOAT-002·P1）—— 与悬浮窗同范式，标准窗口（系统标题栏可拖至屏幕任意位置）
            #     触发链:前端 DispatchWindow.vue 收到 sec_dispatch_signal → 隐藏 iframe 导航自定义协议
            #             ai-gzt-dispatch://notify?slot=X&project=Y → DispatchWebPage.acceptNavigationRequest 拦截 → show+raise
            #     零依赖:不依赖 qwebchannel.js（项目前端未引入该库、PySide6 6.x 不再内置 qrc 资源），
            #             与 main.py 既有 local://open-ai-workbench 同款拦截范式。
            #     单例复用:窗口已在则 show+raise_+activateWindow，不重复创建多个窗口

            class DispatchWebView(QWebEngineView):
                """派单窗口专用 WebView:极简右键菜单（刷新 / 检查元素）。

                【FLOAT-012】无外框拖动:重写鼠标三段事件实现"按住任意位置拖窗"。
                原理:Qt 事件先到 Python 子类，未超过阈值才调 super() 转 renderer（网页交互不丢）；
                      超过 6px 阈值进入拖动模式，event.accept() 且不再转 renderer（避免触发网页文本选择）。
                """

                # 【FLOAT-012】拖动状态:起点屏幕坐标 + 窗口原始左上角（类级默认，实例初始化时置空）
                _dw_drag_start = None
                _dw_drag_origin = None
                _dw_drag_active = False
                _DW_DRAG_THRESHOLD = 6   # 起拖像素阈值（防点击误触）
                # 【T-189】拖动体验加固：grabMouse 防事件中断 + 16ms 节流防重绘过载
                _dw_mouse_grabbed = False
                _dw_last_move_ts = 0.0
                _dw_last_dx = 0
                _dw_last_dy = 0

                def _dw_drag_grab(self):
                    """【T-189】进入拖动后抓住鼠标：窗口 move 滞后时鼠标跑到窗外也不丢事件。"""
                    try:
                        if not self._dw_mouse_grabbed:
                            self.grabMouse()
                            self._dw_mouse_grabbed = True
                    except Exception:
                        pass

                def _dw_drag_ungrab(self):
                    """【T-189】松手释放鼠标抓取（未抓过则无动作）。"""
                    try:
                        if self._dw_mouse_grabbed:
                            self.releaseMouse()
                    except Exception:
                        pass
                    self._dw_mouse_grabbed = False

                def _dw_move_window(self, dx, dy, force=False):
                    """【T-189】节流移动窗口（16ms 一帧）；force=True 用于松手补最后一帧。"""
                    self._dw_last_dx = dx
                    self._dw_last_dy = dy
                    try:
                        import time as _t_dw
                        _now = _t_dw.monotonic()
                        if not force and (self._dw_last_move_ts > 0) and (_now - self._dw_last_move_ts) < 0.016:
                            return
                        self._dw_last_move_ts = _now
                        dispatch_window.move(self._dw_drag_origin.x() + dx,
                                             self._dw_drag_origin.y() + dy)
                    except Exception:
                        pass

                def mousePressEvent(self, event):
                    """【FLOAT-012】左键按下:记录起点，不拦截（仍转 renderer 保证网页可正常点击）。"""
                    try:
                        from PySide6.QtCore import Qt as _Qt
                        if event.button() == _Qt.LeftButton:
                            self._dw_drag_start = event.globalPosition().toPoint()
                            self._dw_drag_origin = dispatch_window.pos()
                            self._dw_drag_active = False
                    except Exception:
                        pass
                    super().mousePressEvent(event)

                def mouseMoveEvent(self, event):
                    """【FLOAT-012】左键按住移动:超过阈值 → 拖动窗口（accept 且不转 renderer，避免选中网页文本）。"""
                    try:
                        from PySide6.QtCore import Qt as _Qt
                        if (event.buttons() & _Qt.LeftButton) and self._dw_drag_start is not None and self._dw_drag_origin is not None:
                            _cur = event.globalPosition().toPoint()
                            _dx = _cur.x() - self._dw_drag_start.x()
                            _dy = _cur.y() - self._dw_drag_start.y()
                            if not self._dw_drag_active and (abs(_dx) > self._DW_DRAG_THRESHOLD or abs(_dy) > self._DW_DRAG_THRESHOLD):
                                self._dw_drag_active = True
                            if self._dw_drag_active:
                                # 【T-188】只走 dispatch_window.move()；【T-189】加 grabMouse + 16ms 节流
                                self._dw_drag_grab()
                                self._dw_move_window(_dx, _dy)
                                event.accept()
                                return   # 拖动中不转 renderer
                    except Exception:
                        pass
                    super().mouseMoveEvent(event)

                def mouseReleaseEvent(self, event):
                    """【FLOAT-012】左键释放:清拖动状态；拖动过则 accept 不转 renderer（否则网页会误判一次点击）。"""
                    try:
                        from PySide6.QtCore import Qt as _Qt
                        if event.button() == _Qt.LeftButton:
                            _was_drag = self._dw_drag_active
                            if _was_drag and self._dw_drag_origin is not None:
                                # 【T-189】松手补最后一帧，避免节流丢尾；再释放鼠标抓取
                                self._dw_move_window(self._dw_last_dx, self._dw_last_dy, force=True)
                            if _was_drag:
                                self._dw_drag_ungrab()
                            self._dw_drag_start = None
                            self._dw_drag_origin = None
                            self._dw_drag_active = False
                            self._dw_last_move_ts = 0.0
                            if _was_drag:
                                event.accept()
                                return
                    except Exception:
                        pass
                    super().mouseReleaseEvent(event)

                # 【FLOAT-014】拖动加固:QWebEngineView 内部 render widget（focusProxy）会先吃鼠标事件，
                #   父类 mouseXxxEvent 在网页区域内可能收不到 → 必须把 eventFilter 装到 focusProxy 上才能捕获拖动。
                _dw_filter_done = False

                def _install_drag_filter(self):
                    """【FLOAT-014】把鼠标 eventFilter 装到 QWebEngineView 内部 render widget（幂等）。"""
                    try:
                        if self._dw_filter_done:
                            return
                        _fp = self.focusProxy()
                        if _fp is None:
                            return
                        _fp.installEventFilter(self)
                        self._dw_filter_done = True
                        print("[FLOAT-DISPATCH] 🖱 拖动 eventFilter 已挂载（render widget）", flush=True)
                    except Exception as _e_f:
                        print(f"[FLOAT-DISPATCH] ⚠️ 拖动 eventFilter 挂载失败: {_e_f}", flush=True)

                def eventFilter(self, obj, event):
                    """【FLOAT-014】render widget 鼠标事件捕获:超 6px 阈值拖动窗口，未超阈值原样放行。"""
                    try:
                        from PySide6.QtCore import Qt as _Qt, QEvent as _QEv
                        _et = event.type()
                        if _et == _QEv.MouseButtonPress:
                            if event.button() == _Qt.LeftButton:
                                self._dw_drag_start = event.globalPosition().toPoint()
                                self._dw_drag_origin = dispatch_window.pos()
                                self._dw_drag_active = False
                        elif _et == _QEv.MouseMove:
                            if (event.buttons() & _Qt.LeftButton) and self._dw_drag_start is not None and self._dw_drag_origin is not None:
                                _cur = event.globalPosition().toPoint()
                                _dx = _cur.x() - self._dw_drag_start.x()
                                _dy = _cur.y() - self._dw_drag_start.y()
                                if not self._dw_drag_active and (abs(_dx) > self._DW_DRAG_THRESHOLD or abs(_dy) > self._DW_DRAG_THRESHOLD):
                                    self._dw_drag_active = True
                                if self._dw_drag_active:
                                    # 【T-189】grabMouse + 节流；只在首次进入拖动时抓鼠标
                                    self._dw_drag_grab()
                                    self._dw_move_window(_dx, _dy)
                                    return True   # 拖动中吞掉事件，render widget 不再处理（避免选中网页文本）
                        elif _et == _QEv.MouseButtonRelease:
                            if event.button() == _Qt.LeftButton:
                                _was_drag = self._dw_drag_active
                                if _was_drag and self._dw_drag_origin is not None:
                                    self._dw_move_window(self._dw_last_dx, self._dw_last_dy, force=True)
                                if _was_drag:
                                    self._dw_drag_ungrab()
                                self._dw_drag_start = None
                                self._dw_drag_origin = None
                                self._dw_drag_active = False
                                self._dw_last_move_ts = 0.0
                                if _was_drag:
                                    return True
                    except Exception:
                        pass
                    return super().eventFilter(obj, event)

                def contextMenuEvent(self, event):
                    from PySide6.QtWebEngineCore import QWebEnginePage as _DW_PAGE
                    menu = QMenu(self)
                    reload_action = QAction("刷新页面", self)
                    reload_action.triggered.connect(lambda: self.reload())
                    menu.addAction(reload_action)
                    inspect_action = QAction("检查元素", self)
                    inspect_action.triggered.connect(lambda: self._open_devtools())
                    menu.addAction(inspect_action)
                    menu.exec(event.globalPos())

                def _open_devtools(self):
                    try:
                        if getattr(self, '_devtools_view', None) is not None:
                            self.page().setDevToolsPage(self._devtools_view.page())
                            self._devtools_view.show()
                            self._devtools_view.raise_()
                            return
                        dev_view = QWebEngineView()
                        dev_view.setWindowTitle("开发者工具 - 派单窗口")
                        dev_view.resize(960, 600)
                        self._devtools_view = dev_view
                        self.page().setDevToolsPage(dev_view.page())
                        dev_view.show()
                    except Exception as e:
                        print(f"⚠️ 打开派单窗口开发者工具失败: {e}")

            dispatch_window = QWidget()
            dispatch_window.setWindowTitle("派单窗口")
            dispatch_window.setWindowIcon(QIcon(os.path.join(_BASE_DIR, "app_icon.ico")))
            # 【FLOAT-012】卡片化改造:尺寸对齐 SecHost 卡片（400×320）+ 去系统外框 + 置顶 + 初始位置
            #   尺寸依据:SecHost.vue .sec-host-card { width:400px; height:320px }
            #   初始位置:x=屏宽-416, y=80（与 SecHost 卡片默认位置同），动态取屏宽，禁硬编码分辨率
            dispatch_window.resize(400, 320)
            dispatch_window.setMinimumSize(320, 240)
            # 【FLOAT-016】白边去除 ①:删除原 setStyleSheet("background-color: #ffffff;") ——
            #   该白底是整个窗口的底层背景，会把 .dw-root 深色圆角之外的区域整片涂白（白边第一层来源）。
            #   改为下方 WA_TranslucentBackground 窗口透明，圆角外直接透出桌面。
            try:
                from PySide6.QtCore import Qt as _Qt
                dispatch_window.setWindowFlags(_Qt.FramelessWindowHint | _Qt.WindowStaysOnTopHint)
                # 【FLOAT-016】白边去除 ②:窗口整体透明化 —— 与 FramelessWindowHint 组合是 Qt 官方范式，
                #   使窗口圆角外的像素真正透明（不是涂白），桌面/其他窗口内容直接透出。
                #   注意:必须与「网页控件层透明」+「网页内容层透明」三层同改，少一层白边会换个形式仍存在。
                dispatch_window.setAttribute(_Qt.WA_TranslucentBackground)
                from PySide6.QtGui import QGuiApplication as _QGuiApp
                _dw_scr = _QGuiApp.primaryScreen()
                if _dw_scr is not None:
                    _dw_ag = _dw_scr.availableGeometry()
                    dispatch_window.move(max(0, _dw_ag.x() + _dw_ag.width() - 416), _dw_ag.y() + 80)
            except Exception as _e_flag:
                print(f"[FLOAT-DISPATCH] ⚠️ 窗口 flags/初始位置设置失败: {_e_flag}", flush=True)
            _dispatch_layout = QVBoxLayout(dispatch_window)
            _dispatch_layout.setContentsMargins(0, 0, 0, 0)

            dispatch_web_view = DispatchWebView()
            # 【FLOAT-004 回归修复】派单窗专用独立 QWebEngineProfile（off-the-record）:
            # 根因:三 view（主窗 ai_browser / 悬浮窗 float_window / 派单窗 dispatch_window）共用
            #      defaultProfile → 同源同 site instance → 同一 renderer 进程 → 同一 JS 主线程；
            #      dispatch_window 虽 hide()，但完整 SPA（含 App.vue 全局 SecHost 状态机 + DispatchWindow
            #      二次 SSE 订阅 + localStorage 镜像）已在跑，主窗路由点击排在这条繁忙主线程后 → 卡死。
            # 修复:独立 profile → 独立 renderer + 独立 JS 主线程 + 独立 localStorage → 主窗零感知。
            # off-the-record 语义:不落盘（Cookie/Cache 不进用户目录），进程退出自动清理，与 defaultProfile 完全隔离。
            from PySide6.QtWebEngineCore import QWebEngineSettings as _DW_SETTINGS, QWebEnginePage as _DW_PAGE_CLS, QWebEngineProfile as _DW_PROFILE
            _dispatch_profile = _DW_PROFILE(dispatch_window)
            dispatch_web_view.settings().setAttribute(_DW_SETTINGS.JavascriptCanOpenWindows, True)
            dispatch_web_view.settings().setAttribute(_DW_SETTINGS.AllowWindowActivationFromJavaScript, True)

            # 【FLOAT-006】双协议并发去重（前端 local:// + ai-gzt-dispatch:// 双发 → Python 可能收到两次）
            # 同槽同项目 1 秒内只处理一次，避免双 show / 双打印
            _dispatch_wake_ts = [0.0]
            _dispatch_wake_slot = [-1]
            _dispatch_wake_proj = ['']
            # 【2026-10-25 派单代次·容器】与上面去重变量同处定义（闭包内可变容器，跨分支共享）:
            #   · _dispatch_wake_gen  = 上一次唤起所对应的派单代次（供 1 秒去重按代次区分）
            #   · _dispatch_active_gen = 当前活跃窗口所属的派单代次（供 hide 判定"这条关闭指令是不是自己那一代"）
            #   代次来源 = orchestrator.py 的 task_id（_new_task_id 单调递增、永不复用），
            #   由 dispatch_signal / report 报文的 "gen" 字段携带；旧报文无 gen → 空串（零回归）。
            _dispatch_wake_gen = ['']
            _dispatch_active_gen = ['']
            # 【2026-10-26 方向2·无损加强（玲珑裁决①）】记录当前活跃窗口的 slot/project，
            #   仅用于 hide 判定的日志与真机排查；🔴 不参与判定结果 ——
            #   按方案字面实现（槽位不一致则原路 hide）会在「跨槽重派」时
            #   把旧任务 report（sec_2_x）与活跃窗口（sec_3_x）判为不同窗口 → 误关新窗口 → 破坏上轮 V3。
            #   故本轮为无损加强:记录 + 日志，判定结果与上轮完全一致（防吞窗能力零退化）。
            _dispatch_active_win = [0, '']
            # 【2026-12-04 B 方案·派单窗多卡】window_mode:
            #   multi（默认）:窗内按任务堆卡，由前端在"全部任务收口"后发 local://dispatch-hide 统一隐藏；
            #                  Python 不再按单条 report 隐藏（否则第一张卡完成就会关窗）。
            #   single         :回退到旧行为（收到 report 即隐藏）。
            try:
                import json as _json_dw
                with open(os.path.join(_BASE_DIR, "config.json"), "r", encoding="utf-8") as _f_dw:
                    _dw_cfg = (_json_dw.load(_f_dw) or {}).get("dispatch") or {}
                _dispatch_multi_mode = [str(_dw_cfg.get("window_mode") or "multi").lower() != "single"]
            except Exception:
                _dispatch_multi_mode = [True]
            print(f"[FLOAT-DISPATCH] 派单窗模式:{'multi(多卡)' if _dispatch_multi_mode[0] else 'single(单窗)'}", flush=True)

            class DispatchWebPage(_DW_PAGE_CLS):
                def createWindow(self, window_type):
                    def _on_new_url(url):
                        global main_browser
                        url_str = url.toString()
                        page_id = "workbench" if "/webapp" in url_str else None
                        main_browser.open_page(url_str, page_id=page_id)
                    dummy_page = _DW_PAGE_CLS(self)
                    dummy_page.urlChanged.connect(_on_new_url)
                    return None

                def acceptNavigationRequest(self, url, type, is_main_frame):
                    # 【FLOAT-002·P1·派单唤起桥】前端收到 sec_dispatch_signal 后，用隐藏 iframe 导航
                    # ai-gzt-dispatch://notify?slot=X&project=Y 反向通知 Python 弹窗。
                    # 零依赖（不需要 qwebchannel.js），与 main.py 既有 local://open-ai-workbench 同款拦截范式。
                    try:
                        _u = url.toString()
                        # 【2026-12-04 多卡模式】前端在"全部任务收口"后发 hide 协议统一隐藏
                        if _u.startswith('local://dispatch-hide') or _u.startswith('ai-gzt-dispatch://hide'):
                            try:
                                from PySide6.QtCore import QTimer as _QTimer_h
                                _QTimer_h.singleShot(0, _dispatch_bridge._on_hide)
                                print("[FLOAT-DISPATCH] 📪 前端请求隐藏窗口（全部任务已收口）", flush=True)
                            except Exception as _e_h:
                                print(f"[FLOAT-DISPATCH] ⚠️ 隐藏窗口失败: {_e_h}", flush=True)
                            return False
                        # 【FLOAT-006】双协议命中:local://dispatch-notify（主，项目已验证可行）
                        #                    + ai-gzt-dispatch://notify（兜底，P1 原路径，兼容保留）
                        if _u.startswith('local://dispatch-notify') or _u.startswith('ai-gzt-dispatch://'):
                            from urllib.parse import parse_qs
                            import time as _time_mod
                            # local:// 不是标准 URL scheme，urlparse 处理 query 不可靠 → 手工 split('?', 1) 取 query
                            _query = _u.split('?', 1)[1] if '?' in _u else ''
                            _qs = parse_qs(_query)
                            _slot = int((_qs.get('slot') or ['0'])[0] or 0)
                            _proj = (_qs.get('project') or ['default'])[0] or 'default'
                            # 【FLOAT-006】双协议并发去重:同槽同项目 1 秒内只处理一次（避免双 show / 双打印）
                            _now = _time_mod.time()
                            # 【2026-10-25 去重改按代次】原判据只看「同槽 + 同项目 + 1 秒内」，
                            #   若主控在同一轮内重派（中断报警 → 立即重派），新派单的唤起会被这条
                            #   去重误吞（1 秒内同槽同项目第二次 show 直接被 return False 掉）。
                            #   现把「派单代次」纳入去重键:同槽 + 同项目 + **同代次** + 1 秒内才去重；
                            #   新代次（新 task_id）→ 代次不同 → 穿透不被吞，窗口正常重新唤起。
                            #   代次读自 _dispatch_active_gen（由进程内 pusher 收到 dispatch_signal 时写入），
                            #   旧链路无代次 → 空串，空串 == 空串 仍按原逻辑去重（零回归）。
                            _gen = str(_dispatch_active_gen[0] or '')
                            if ((_now - _dispatch_wake_ts[0]) < 1.0
                                    and _dispatch_wake_slot[0] == _slot
                                    and _dispatch_wake_proj[0] == _proj
                                    and _dispatch_wake_gen[0] == _gen):
                                return False   # 双发中的第二条（同代次），直接吞掉（仍取消导航）
                            _dispatch_wake_ts[0] = _now
                            _dispatch_wake_slot[0] = _slot
                            _dispatch_wake_proj[0] = _proj
                            _dispatch_wake_gen[0] = _gen
                            from PySide6.QtCore import QTimer
                            def _show():
                                try:
                                    dispatch_window.show()
                                    dispatch_window.raise_()
                                    dispatch_window.activateWindow()
                                    print(f"[FLOAT-DISPATCH] 📨 唤起触发:slot={_slot} project={_proj}", flush=True)
                                except Exception as _e2:
                                    print(f"⚠️ 派单窗口展示失败: {_e2}")
                            QTimer.singleShot(0, _show)
                            return False   # 取消导航，页面不跳转
                    except Exception as _e:
                        print(f"⚠️ 派单唤起解析失败: {_e}")
                    return super().acceptNavigationRequest(url, type, is_main_frame)
            # 【FLOAT-004】:显式用独立 profile 的 page（QWebEnginePage(profile, parent) 二参重载），
            # 这样 dispatch_web_view 彻底走独立 renderer，主窗点击切换的 JS 主线程不再被共享占用。
            dispatch_web_view.setPage(DispatchWebPage(_dispatch_profile, dispatch_web_view))
            # 【FLOAT-016】白边去除 ③:网页控件层背景透明 —— QWebEngineView 默认白底，
            #   不设透明则窗口 WA_TranslucentBackground 也挡不住这一层白（白边会「换个位置」继续存在）。
            #   必须在 setPage 之后对当前 page() 设置（独立 profile 的新 page），否则设到旧 page 上无效。
            try:
                from PySide6.QtCore import Qt as _Qt_bg
                dispatch_web_view.page().setBackgroundColor(_Qt_bg.transparent)
            except Exception as _e_bg:
                print(f"[FLOAT-DISPATCH] ⚠️ 网页控件背景透明设置失败: {_e_bg}", flush=True)
            dispatch_web_view._install_drag_filter()   # 【FLOAT-014】setPage 后尝试挂鼠标 eventFilter（幂等；focusProxy 未就绪则加载完成后补挂）

            _dispatch_retry = [0]
            def _load_dispatch_page():
                dispatch_web_view.load(f"http://127.0.0.1:{SERVER_PORT}/webapp/#/dispatch-window")

            def _on_dispatch_load_finished(success):
                if not success and _dispatch_retry[0] < 10:
                    _dispatch_retry[0] += 1
                    print(f"[FLOAT-DISPATCH] ⚠️ 加载失败，第 {_dispatch_retry[0]} 次重试", flush=True)
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(1000, _load_dispatch_page)
                elif success:
                    print("[FLOAT-DISPATCH] ✅ 页面加载成功（等派单信号唤起）", flush=True)
                    dispatch_web_view._install_drag_filter()   # 【FLOAT-014】页面就绪后补挂（幂等，兜住 setPage 时 focusProxy 未建好的情况）

            dispatch_web_view.loadFinished.connect(_on_dispatch_load_finished)
            _load_dispatch_page()
            _dispatch_layout.addWidget(dispatch_web_view)
            # 【T-190】初始隐藏同样释放鼠标抓取（幂等兜底，此时未抓过则为无操作）
            try:
                dispatch_web_view._dw_drag_ungrab()
            except Exception:
                pass
            dispatch_window.hide()   # 初始隐藏:等前端派单信号唤起
            print("✅ 派单独立窗口已就绪（等派单信号唤起）")
            # 3.6 【FLOAT-008】Python 端派单信号直连订阅（兜底方案，绕开浏览器协议拦截链路）
            # 背景:前端「隐藏 iframe 导航自定义协议 → Python 拦截」的反向通知链路连续两轮真机未弹窗
            #      （FLOAT-002 ai-gzt-dispatch:// / FLOAT-006 local://dispatch-notify 双协议），
            #      受 Chromium 对自定义 scheme + iframe 子框架导航的行为差异影响，静态无法保证。
            # 兜底:Python 自身起后台守护线程订阅 sec_dispatch_signal（与前端同一频道），
            #      收到 {type:dispatch_signal, slot, project} 后直接唤起窗口 —— 彻底绕开浏览器协议拦截。
            # 兼容:前端反向通知链路一字未改（DispatchWindow.vue 保留双协议），两条路任一打通即可弹窗；
            #      窗口为单例，show() 幂等，双触发不会重复创建。
            # 线程安全:后台线程只 emit 信号，UI 操作全部由主线程 QObject 槽执行（Qt 跨线程自动 QueuedConnection）；
            #          严禁在无 Qt 事件循环的工作线程里用 QTimer.singleShot（定时器不会触发）。
            # 端口:SERVER_PORT 模块级动态端口，禁硬编码。
            # 隔离:整块自带 try/except，初始化失败只打印，不影响主窗与派单窗口本身。
            try:
                from PySide6.QtCore import QObject as _QObject, Signal as _Signal

                class _DispatchSignalBridge(_QObject):
                    """派单信号桥:后台订阅线程 → 主线程 UI（QObject 宿主保证跨线程排队）。"""

                    wake = _Signal(int, str)
                    # 【FLOAT-014】派单结束隐藏信号:后台工作线程只能 emit，真正 UI 操作由主线程槽 _on_hide 执行
                    #   （Qt 铁律:QWidget 的一切 UI 操作必须在主线程，后台线程直调 → 进程崩溃 0x80000003）
                    hide_requested = _Signal()

                    def __init__(self, window, parent=None):
                        super().__init__(parent)
                        self._window = window
                        self._hide_fn = None   # 【FLOAT-014】由外部挂载实际隐藏函数（定义顺序在后，故延迟挂载）
                        # 连接到自身方法（QObject 槽）:接收者线程 = 主线程 → 跨线程 emit 自动排队
                        self.wake.connect(self._on_wake)
                        self.hide_requested.connect(self._on_hide)

                    def _on_wake(self, slot: int, project: str):
                        """主线程执行:可见性校正 + 单例 show/raise/activate（不重复创建窗口）。"""
                        try:
                            from PySide6.QtGui import QGuiApplication
                            _win = self._window
                            _geo = _win.frameGeometry()
                            _on_screen = False
                            for _scr in QGuiApplication.screens():
                                if _scr.availableGeometry().intersects(_geo):
                                    _on_screen = True
                                    break
                            if not _on_screen:
                                _scr = QGuiApplication.primaryScreen()
                                if _scr is not None:
                                    _ag = _scr.availableGeometry()
                                    _w = min(_win.width(), _ag.width())
                                    _h = min(_win.height(), _ag.height())
                                    _win.move(
                                        _ag.x() + max(0, (_ag.width() - _w) // 2),
                                        _ag.y() + max(0, (_ag.height() - _h) // 2),
                                    )
                                    print("[FLOAT-DISPATCH] 🔧 [Python] 窗口越界，已归位到主屏可见区", flush=True)
                            _win.show()
                            _win.raise_()
                            _win.activateWindow()
                            try:
                                _lg = os.path.join(_BASE_DIR, "logs", "dispatch_window.log")
                                with open(_lg, "a", encoding="utf-8") as _lf:
                                    _lf.write(f"{__import__('time').strftime('%Y-%m-%d %H:%M:%S')} shown slot={slot} "
                                              f"visible={_win.isVisible()} geo={_win.geometry().x()},{_win.geometry().y()} "
                                              f"{_win.geometry().width()}x{_win.geometry().height()}\n")
                            except Exception:
                                pass
                            print(f"[FLOAT-DISPATCH] ✅ [Python] 已唤起 window（slot={slot}）", flush=True)
                        except Exception as _e2:
                            print(f"[FLOAT-DISPATCH] ⚠️ [Python] 唤起失败: {_e2}", flush=True)

                    def _on_hide(self):
                        """【FLOAT-014】主线程执行:派单结束隐藏窗口（hide 不销毁，保留实例下次秒弹）。

                        崩溃根因:原实现由 orchestrator 后台工作线程直接调 dispatch_window.hide()（Qt UI），
                                  违反「UI 必须主线程」铁律 → Windows fatal exception 0x80000003。
                        修法:改为 hide_requested 信号触发本槽 —— 跨线程 emit 时 Qt 自动 QueuedConnection 回主线程。
                        """
                        try:
                            # 【T-190】隐藏前先释放拖动期间的鼠标抓取，防止拖动中被隐藏导致 grabMouse 未释放
                            try:
                                dispatch_web_view._dw_drag_ungrab()
                            except Exception:
                                pass
                            if callable(self._hide_fn):
                                self._hide_fn()
                            else:
                                self._window.hide()
                                print("[FLOAT-DISPATCH] 🔻 [Python] 派单结束，窗口已隐藏（保留实例，下次秒弹）", flush=True)
                        except Exception as _e_h:
                            print(f"[FLOAT-DISPATCH] ⚠️ [Python] 隐藏窗口失败: {_e_h}", flush=True)

                _dispatch_bridge = _DispatchSignalBridge(dispatch_window)
                # 【兜底】派单时 Python 直连唤起，不再只依赖前端 SSE 信号
                try:
                    import orchestrator as _orch_dw
                    _orch_dw.set_dispatch_waker(
                        lambda slot, project, gen="": _dispatch_bridge.wake.emit(
                            int(slot or 0), str(project or "")))
                    print("[FLOAT-DISPATCH] ✅ 直连唤醒钩子已注册", flush=True)
                except Exception as _dw_reg_e:
                    print(f"[FLOAT-DISPATCH] ⚠️ 直连唤醒钩子注册失败: {_dw_reg_e}", flush=True)

                # 【FLOAT-012】派单结束隐藏:hide 不销毁（下次派单秒弹，避免重建 WebEngine 进程 300-800ms 开销）
                def _hide_dispatch_window():
                    """派单结束（次级模型给出总结）→ 隐藏独立窗口，保留窗口实例供下次复用。

                    【FLOAT-014】本函数只允许在主线程被调用；后台线程请走 _dispatch_bridge.hide_requested.emit()。
                    """
                    try:
                        # 【T-190】隐藏前释放鼠标抓取（拖动中被隐藏的兜底；幂等）
                        try:
                            dispatch_web_view._dw_drag_ungrab()
                        except Exception:
                            pass
                        dispatch_window.hide()
                        print("[FLOAT-DISPATCH] 🔻 [Python] 派单结束，窗口已隐藏（保留实例，下次秒弹）", flush=True)
                    except Exception as _e_h:
                        print(f"[FLOAT-DISPATCH] ⚠️ [Python] 隐藏窗口失败: {_e_h}", flush=True)

                # 【FLOAT-014】把隐藏函数挂到信号桥:后台线程只 emit 信号，真正 hide 在主线程槽 _on_hide 内执行
                _dispatch_bridge._hide_fn = _hide_dispatch_window

                # 【2026-12-05 兜底收口】前端定时器在窗口不聚焦/系统空闲时会被浏览器节流（1次/分钟甚至冻结），
                #   导致"任务已结束、主控也没再派发，但卡片不删、派单窗一直挂着"。
                #   这里用 Qt 主线程定时器兜底:连续 2 次(约4s)无运行/排队任务、且窗口已显示 >6s,就主动隐藏。
                try:
                    from PySide6.QtCore import QTimer as _QTimerIdle
                    import time as _time_idle
                    _dw_idle_state = {"visible": False, "shown_at": 0.0, "empty_ticks": 0}

                    def _dw_idle_tick():
                        try:
                            if not dispatch_window.isVisible():
                                _dw_idle_state["visible"] = False
                                return
                            if not _dw_idle_state["visible"]:
                                _dw_idle_state["visible"] = True
                                _dw_idle_state["shown_at"] = _time_idle.time()
                                _dw_idle_state["empty_ticks"] = 0
                                return
                            if not _dispatch_multi_mode[0]:
                                return
                            try:
                                import orchestrator as _orch_idle
                                busy = bool(_orch_idle.running_tasks())
                            except Exception:
                                return
                            if busy:
                                _dw_idle_state["empty_ticks"] = 0
                                return
                            _dw_idle_state["empty_ticks"] += 1
                            if (_dw_idle_state["empty_ticks"] >= 2
                                    and (_time_idle.time() - _dw_idle_state["shown_at"]) > 6):
                                print("[FLOAT-DISPATCH] ⏱️ [Python] 无进行中任务，主动收口派单窗", flush=True)
                                try:
                                    _dispatch_bridge._on_hide()
                                except Exception:
                                    try:
                                        dispatch_web_view._dw_drag_ungrab()
                                    except Exception:
                                        pass
                                    dispatch_window.hide()
                                _dw_idle_state["visible"] = False
                                _dw_idle_state["empty_ticks"] = 0
                        except Exception as _e_idle:
                            print(f"[FLOAT-DISPATCH] ⚠️ 空闲收口检查异常: {_e_idle}", flush=True)

                    _dw_idle_timer = _QTimerIdle(dispatch_window)
                    _dw_idle_timer.timeout.connect(_dw_idle_tick)
                    _dw_idle_timer.start(2000)
                    print("[FLOAT-DISPATCH] ⏱️ Python 侧空闲收口定时器已启动（2s 检查）", flush=True)
                except Exception as _e_timer:
                    print(f"[FLOAT-DISPATCH] ⚠️ 空闲收口定时器启动失败: {_e_timer}", flush=True)

                def _python_dispatch_subscriber():
                    """后台守护线程:常驻订阅 sec_dispatch_signal，异常自动重连（不静默）。"""
                    import json as _json
                    import time as _time2
                    try:
                        import requests as _requests
                    except Exception as _e3:
                        print(f"[FLOAT-DISPATCH] ⚠️ [Python] requests 不可用，直连订阅未启动: {_e3}", flush=True)
                        return
                    _url = f"http://127.0.0.1:{SERVER_PORT}/api/chat/stream/sec_dispatch_signal"
                    print(f"[FLOAT-DISPATCH] 🐍 Python 直连订阅已启动（端口 {SERVER_PORT}）", flush=True)
                    while True:
                        try:
                            with _requests.get(_url, stream=True, timeout=(5, None)) as _resp:
                                if _resp.status_code != 200:
                                    raise RuntimeError(f"HTTP {_resp.status_code}")
                                # 【FLOAT-011】连接建立锚点:把「线程启动(🐍)」与「连接建立(🔗)」拆成两条
                                # 若只看到 🐍 没有 🔗 = 连不上（端口/网络）；有 🔗 无 📨 = 连上了但读不到帧。
                                print(f"[FLOAT-DISPATCH] 🔗 [Python] SSE 连接已建立（HTTP {_resp.status_code}），等待派单信号", flush=True)
                                for _line in _resp.iter_lines():
                                    if not _line:
                                        continue
                                    _s = _line.decode("utf-8", "ignore") if isinstance(_line, bytes) else str(_line)
                                    _s = _s.strip()
                                    # SSE 帧:只处理 data: 行；注释帧(:) / event: / id: 一律跳过
                                    if not _s.startswith("data:"):
                                        continue
                                    _payload = _s[5:].strip()
                                    if not _payload:
                                        continue
                                    try:
                                        _msg = _json.loads(_payload)
                                    except Exception:
                                        continue
                                    if str(_msg.get("type") or "") != "dispatch_signal":
                                        continue
                                    _slot = int(_msg.get("slot") or 0)
                                    _proj = str(_msg.get("project") or "default")
                                    print(f"[FLOAT-DISPATCH] 📨 [Python] 收到派单信号:slot={_slot} project={_proj}", flush=True)
                                    _dispatch_bridge.wake.emit(_slot, _proj)
                        except Exception as _e:
                            print(f"[FLOAT-DISPATCH] ⚠️ [Python] 订阅异常，3 秒后重连: {_e}", flush=True)
                        _time2.sleep(3)

                import threading as _threading
                _threading.Thread(
                    target=_python_dispatch_subscriber,
                    name="DispatchSignalSubscriber",
                    daemon=True,
                ).start()

                # 3.7 【FLOAT-011】进程内直连拦截（兜底·绕开 HTTP 传输层）
                # 根因:FLOAT-008 的 HTTP SSE 订阅线程已启动（🐍 有）却收不到 dispatch_signal（📨 无），
                #      且全程无「订阅异常」→ 连接建立后 iter_lines 未读到帧（HTTP/SSE 传输层静默失败）。
                # 方案:main.py 与 api_server.py / orchestrator.py 同进程（main.py:981 import api_server），
                #      用公开接口 orchestrator.set_sse_pusher 重新注入 pusher 包装器 → 派单信号在本进程内
                #      直接命中信号桥，不经网络、不经 SSE 队列，彻底绕开传输层不确定性。
                # 零侵入:api_server.py / orchestrator.py 源文件一字不改；包装器内部仍调用原 push_sse_message，
                #        浏览器链路（SecHost 卡片）行为完全等价，零回归。
                # 幂等:窗口单例，两路（HTTP + 进程内）同时命中时 show() 不会重复创建。
                try:
                    import api_server as _api_mod
                    import orchestrator as _orch_mod

                    _orig_pusher = _api_mod.push_sse_message

                    def _dispatch_pusher(session_id, data):
                        """pusher 包装器:拦截派单信号 → 进程内直接唤醒；其余原样透传（浏览器链路零影响）。"""
                        try:
                            if (str(session_id) == "sec_dispatch_signal"
                                    and isinstance(data, dict)
                                    and str(data.get("type") or "") == "dispatch_signal"):
                                _s = int(data.get("slot") or 0)
                                _p = str(data.get("project") or "default")
                                # 【2026-10-25 派单代次·记录活跃代次】每次派单信号到达 → 记住"当前窗口属于哪一代"
                                #   代次 = orchestrator.push_secondary_event 广播里的 gen（= task_id，单调递增永不复用）。
                                #   之后旧任务的收尾 report 若代次与之不符 → 视为上一代残留 → 不得隐藏本代窗口。
                                #   零回归:旧链路无 gen → 空串，hide 侧判据要求两侧均非空才拦截，行为与改动前一致。
                                _g = str(data.get("gen") or "")
                                _dispatch_active_gen[0] = _g
                                # 【2026-10-26 无损加强】同步记录活跃窗口 slot/project
                                #   仅供 hide 侧日志排查用，🔴 不参与任何判定（判定仍只看代次）
                                _dispatch_active_win[0] = _s
                                _dispatch_active_win[1] = _p
                                print(f"[FLOAT-DISPATCH] 📨 [Python·进程内] 收到派单信号:slot={_s} project={_p} gen={_g or '-'}", flush=True)
                                _dispatch_bridge.wake.emit(_s, _p)
                            elif (isinstance(data, dict)
                                    and str(session_id).startswith("sec_")
                                    and str(session_id) != "sec_dispatch_signal"
                                    and str(data.get("type") or "") in ("report", "secondary_summary")):
                                # 【FLOAT-014】派单结束（次级模型给总结）→ 经信号桥回主线程隐藏窗口（hide 不销毁）
                                #   频道判定:sec_{slot}_{project}（orchestrator.py _chan 口径），排除 sec_dispatch_signal
                                #   崩溃根因:原实现在后台工作线程直接调 dispatch_window.hide()（Qt UI）→ 0x80000003；
                                #   现改为 hide_requested 信号 → Qt 自动 QueuedConnection → _on_hide 在主线程执行。
                                print(f"[FLOAT-DISPATCH] 🔻 [Python·进程内] 派单结束信号 type={data.get('type')} chan={session_id}", flush=True)
                                # 【2026-10-25 主修复①·代次校验】吞窗根治点（根因 A + B）:
                                #   原实现只要收到 report/secondary_summary 就无条件 hide → 旧任务收尾能把新窗口按下去:
                                #     根因 A:hide 判定不校验槽位/项目/代次，任何旧任务收尾都能隐藏当前新窗口；
                                #     根因 B:wake_main 同步阻塞 → 主控同轮重派时，新窗口 show 先、旧任务 hide 后 → 必现吞窗。
                                #   现按「派单代次」判定:仅当代次一致（或任一侧无代次，兼容旧链路）才允许 hide。
                                #   · 中断后已重派:活跃代次已是新 task_id → 本条旧代次不匹配 → 跳过 hide，新窗口保住（V1 达标）；
                                #   · 中断后未重派:活跃代次仍是本 task_id → 代次匹配 → 正常 hide，窗口不挂住（V3 达标）；
                                #   · 正常派单流程:代次天然一致 → 行为与改动前完全一致（V4 零回归）。
                                _rgen = str(data.get("gen") or "")
                                _agen = str(_dispatch_active_gen[0] or "")
                                if _dispatch_multi_mode[0]:
                                    # 多卡模式:单条 report 不关窗，等前端确认"全部任务收口"后
                                    # 发 local://dispatch-hide 统一隐藏。
                                    print(f"[FLOAT-DISPATCH] 多卡模式:收到 gen={_rgen or '-'} 的收尾，"
                                          f"保留窗口（等前端统一收口）", flush=True)
                                elif _rgen and _agen and _rgen != _agen:
                                    # 【2026-10-26 无损加强】日志带上活跃窗口 slot/project，便于真机定位
                                    #   （判定结果与上轮完全一致:仍只按代次跳过 hide，不因槽位差异多关一次）
                                    print(f"[FLOAT-DISPATCH] 🛡️ [Python·进程内] 旧代次收尾已跳过隐藏:"
                                          f"report_gen={_rgen} active_gen={_agen} "
                                          f"active_win=slot{_dispatch_active_win[0]}_{_dispatch_active_win[1]}", flush=True)
                                else:
                                    try:
                                        from PySide6.QtCore import QThread as _QThread
                                        if _QThread.currentThread() is dispatch_window.thread():
                                            _dispatch_bridge._on_hide()          # 防御性:已在主线程则直接执行
                                        else:
                                            _dispatch_bridge.hide_requested.emit()   # 跨线程:Qt 自动排队回主线程
                                    except Exception as _e_hide:
                                        print(f"[FLOAT-DISPATCH] ⚠️ [Python·进程内] 隐藏窗口投递失败: {_e_hide}", flush=True)
                        except Exception as _e_ip:
                            print(f"[FLOAT-DISPATCH] ⚠️ [Python·进程内] 拦截异常: {_e_ip}", flush=True)
                        # 无论是否命中，都必须原样透传给原 pusher（保证 SecHost 卡片等既有链路不受影响）
                        try:
                            _orig_pusher(session_id, data)
                        except Exception:
                            pass

                    _orch_mod.set_sse_pusher(_dispatch_pusher)
                    print("[FLOAT-DISPATCH] 🧷 [Python] 进程内直连已挂载（绕开 HTTP，派单必达）", flush=True)
                except Exception as _e_ipboot:
                    print(f"[FLOAT-DISPATCH] ⚠️ [Python] 进程内直连挂载失败: {_e_ipboot}", flush=True)
            except Exception as _e_boot:
                print(f"[FLOAT-DISPATCH] ⚠️ [Python] 直连订阅初始化失败（不影响窗口本身）: {_e_boot}", flush=True)

            # 4. 启动Qt主循环，两个窗口共用同一个线程，零冲突
            sys.exit(qt_app.exec())
        except Exception as e:
            print(f"⚠️ GUI启动失败：{str(e)}，请手动打开浏览器访问聊天地址")
    # 降级模式：保持后端服务运行
    while True:
        time.sleep(3600)
