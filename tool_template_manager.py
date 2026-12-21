"""
AI助手指令固化模块
"""
import json
import re
import os
import sys
import shutil

class ToolTemplateManager:
    # 全局唯一模板版本标识，只有带这个标识的指令才会被执行
    TEMPLATE_VERSION = "1.0"
    # ⚠️ 工具清单同步提醒（注册工具必须同步，缺一处即故障）
    # 注册工具后，必须同步到:
    #   ① api_server.py 主控工具分发（主控实现）
    #   ② orchestrator.py 的 _execute_tool_sync（次级实现）
    # 否则模型调用会报「❌ 未识别的工具:xxx」
    # 另需同步:models_config.json 各槽位 fixed_prompt_1（模型声明，JSON 无法写注释需人工核对）
    # 内置固化模板（可支持外部配置文件兜底，优先读内部固化避免配置被篡改）
    FIXED_TEMPLATES = {
        "read_file": {
            "required_params": ["file_name"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "read_file", "parameters": {"file_name": ""}}
        },
        # 媒体读取工具:图片直通 / 视频抽帧统一入口（阶段A 图片、阶段B 视频）
        # path: 媒体文件路径；start: 视频起始时间（秒/分:秒/时:分:秒，可空）；duration: 读取时长秒（可空）
        "read_media": {
            "required_params": ["path"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "read_media", "parameters": {"path": "", "start": "", "duration": ""}}
        },
        "edit_file": {
            "required_params": ["file_name", "operation", "gzt_anchor", "gzt_newtext"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "edit_file", "parameters": {"file_name": "", "operation": "", "gzt_anchor": "", "gzt_newtext": ""}}
        },
        "create_file": {
            "required_params": ["path"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "create_file", "parameters": {"path": "", "is_dir": False, "gzt_newtext": ""}}
        },
        "exec_cmd": {
            "required_params": ["cmd"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "exec_cmd", "parameters": {"cmd": ""}}
        },
        "delete_file": {
            "required_params": ["file_name"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "delete_file", "parameters": {"file_name": ""}}
        },
        "get_project_tree": {
            "required_params": [],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "get_project_tree", "parameters": {}}
        },
        "rag_search": {
            "required_params": ["query"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "rag_search", "parameters": {"query": ""}}
        },
        "locate_symbol": {
            "required_params": ["symbol"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "locate_symbol", "parameters": {"symbol": "", "file": "", "with_content": True}}
        },
        "rename_file": {
            "required_params": ["old_path", "new_name"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "rename_file", "parameters": {"old_path": "", "new_name": ""}}
        },
        "write_file": {
            "required_params": ["file_name", "content"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "write_file", "parameters": {"file_name": "", "content": "", "append": False}}
        },
        # 安全审核修复:长命令后台任务机制的两个工具补标准注册（P1遗漏），
        # 与api_server.py工具分支、memory_config提示词白名单三处对齐
        "query_background_task": {
            "required_params": ["task_id"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "query_background_task", "parameters": {"task_id": ""}}
        },
        # 【2026-12-08】基础提效工具
        "verify_edit": {
            "required_params": ["path"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "verify_edit", "parameters": {"path": "", "grep": ""}}
        },
        "run_tests": {
            "required_params": [],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "run_tests", "parameters": {"root": ".", "args": "", "timeout": "300"}}
        },
        "repo_probe": {
            "required_params": [],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "repo_probe", "parameters": {"root": ".", "depth": "2", "pattern": ""}}
        },
        "grep_callers": {
            "required_params": ["symbol"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "grep_callers", "parameters": {"symbol": "", "root": ".", "ext": ""}}
        },
        "run_checks": {
            "required_params": ["expr"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "run_checks", "parameters": {"expr": "", "base": "."}}
        },
        "mainline_edit": {
            "required_params": ["path"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "mainline_edit", "parameters": {"path": "", "action": "add", "text": "", "task_id": "", "max_lines": "150", "section": ""}}
        },
        "doc_commit": {
            "required_params": [],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "doc_commit", "parameters": {"task_id": "", "digest": "", "mainline": "", "report": "", "conclusion": "", "manual": "", "manual_anchor": "", "manual_path": ""}}
        },
        "doc_batch": {
            "required_params": [],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "doc_batch", "parameters": {"count": "5", "archive": "1"}}
        },
        "digest_append": {
            "required_params": ["path", "text"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "digest_append", "parameters": {"path": "", "text": "", "dedupe": "1"}}
        },
        "cancel_background_task": {
            "required_params": ["task_id"],
            "structure": {"__template_version": TEMPLATE_VERSION, "name": "cancel_background_task", "parameters": {"task_id": ""}}
        }
    }
    # 插件配置
    # 兼容PyInstaller打包环境:打包后使用sys.executable所在目录，开发环境使用__file__所在目录
    if getattr(sys, 'frozen', False):
        _exe_dir = os.path.dirname(sys.executable)
        _internal_dir = os.path.join(_exe_dir, "_internal")
        _BASE_DIR = _internal_dir if os.path.exists(_internal_dir) else _exe_dir
        # 【FIX-PLUGIN-USERDIR-001】用户数据区 = exe 同级（重装/升级不丢失）
        USER_DATA_DIR = _exe_dir
    else:
        _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
        # 【FIX-PLUGIN-USERDIR-001】源码态:用户数据区 = 项目根，与旧行为一致
        USER_DATA_DIR = _BASE_DIR
        _internal_dir = _BASE_DIR
    # 【FIX-PLUGIN-USERDIR-001】用户插件目录与启用状态落用户数据区，
    # 不再放 _internal（_internal 随安装包被整体覆盖，用户插件会丢）。
    PLUGIN_DIR = os.path.join(USER_DATA_DIR, "plugins")
    _plugin_templates = {}
    _enabled_plugins = set()
    PLUGIN_STATE_FILE = os.path.join(USER_DATA_DIR, "plugin_state.json")
    # 预制插件模板配置:内置只读资源，仍留 _internal（不随用户数据走）
    PLUGIN_TEMPLATE_DIR = os.path.join(_BASE_DIR, "plugin_templates")
    _preset_templates = {}

    @classmethod
    def migrate_legacy_plugins(cls) -> str:
        """【FIX-PLUGIN-USERDIR-001】首次启动自动迁移：旧版用户插件(_internal/plugins)搬到用户数据区。

        约束：①源=目标(源码态)直接跳过；②目标同名插件已存在则不覆盖(用户区优先)；
        ③逐插件复制，复制成功后才清源，失败只记录并清理半成品——源始终不动，不丢数据；
        ④plugin_state.json 仅在用户区缺失时复制，已存在则合并缺失键(不覆盖当前状态)。
        """
        try:
            src_base = os.path.normpath(cls._BASE_DIR)
            dst_base = os.path.normpath(cls.USER_DATA_DIR)
        except Exception as e:
            return f"⚠️ 插件迁移跳过(路径不可解析): {e}"
        if os.path.normcase(src_base) == os.path.normcase(dst_base):
            return "插件迁移: 同目录(源码态)，无需迁移"
        moved, kept, failed = [], [], []
        src_plugins = os.path.join(src_base, "plugins")
        if os.path.isdir(src_plugins):
            try:
                os.makedirs(cls.PLUGIN_DIR, exist_ok=True)
            except Exception as e:
                return f"❌ 插件迁移失败(无法创建目标目录 {cls.PLUGIN_DIR}): {e}"
            for name in sorted(os.listdir(src_plugins)):
                s = os.path.join(src_plugins, name)
                if not os.path.isdir(s):
                    continue
                d = os.path.join(cls.PLUGIN_DIR, name)
                if os.path.exists(d):
                    kept.append(name)
                    continue
                try:
                    shutil.copytree(s, d)
                except Exception as e:
                    shutil.rmtree(d, ignore_errors=True)  # 清半成品，源不动
                    failed.append(f"{name}({e})")
                    continue
                try:
                    shutil.rmtree(s)  # 复制成功才清源；清源失败不影响用户区可用
                except Exception:
                    pass
                moved.append(name)
        state_note = ""
        src_state = os.path.join(src_base, "plugin_state.json")
        if os.path.isfile(src_state):
            try:
                if not os.path.isfile(cls.PLUGIN_STATE_FILE):
                    os.makedirs(os.path.dirname(cls.PLUGIN_STATE_FILE), exist_ok=True)
                    shutil.copy2(src_state, cls.PLUGIN_STATE_FILE)
                    state_note = "plugin_state.json 已迁移"
                else:
                    cur = cls._load_plugin_state()
                    try:
                        old = json.load(open(src_state, encoding="utf-8")) or {}
                    except Exception:
                        old = {}
                    added = 0
                    if isinstance(old, dict):
                        for k, v in old.items():
                            if k not in cur:
                                cur[k] = v
                                added += 1
                    if added:
                        cls._save_plugin_state(cur)
                    state_note = f"plugin_state.json 已存在，合并缺失 {added} 项"
            except Exception as e:
                state_note = f"plugin_state.json 迁移失败: {e}"
        # 【FIX-PLUGIN-USERDIR-001】其它运行态数据一并搬(仅用户区缺失时复制，不覆盖现有)
        for _extra in ("plugin_audit.json", "plugin_manager.json"):
            _s = os.path.join(src_base, _extra)
            _d = os.path.join(dst_base, _extra)
            if os.path.isfile(_s) and not os.path.exists(_d):
                try:
                    shutil.copy2(_s, _d)
                    state_note = (state_note + "; " if state_note else "") + f"{_extra} 已迁移"
                except Exception as e:
                    state_note = (state_note + "; " if state_note else "") + f"{_extra} 迁移失败: {e}"
        return (f"插件迁移: 搬移 {len(moved)}{moved or ''}，保留(目标已存在) {len(kept)}"
                f"，失败 {len(failed)}{failed or ''}；{state_note or '无 state 需迁移'}")

    @classmethod
    def _load_plugin_state(cls):
        try:
            if os.path.isfile(cls.PLUGIN_STATE_FILE):
                data = json.load(open(cls.PLUGIN_STATE_FILE, encoding="utf-8"))
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
        return {}

    @classmethod
    def _save_plugin_state(cls, state):
        try:
            os.makedirs(os.path.dirname(cls.PLUGIN_STATE_FILE), exist_ok=True)
            tmp = cls.PLUGIN_STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state or {}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, cls.PLUGIN_STATE_FILE)
        except Exception as e:
            try:
                print(f"[Plugin] 保存启用状态失败: {e}")
            except Exception:
                pass

    @classmethod
    def is_enabled(cls, plugin_id):
        return str(plugin_id) in cls._enabled_plugins

    @classmethod
    def set_plugin_enabled(cls, plugin_id, enabled):
        pid = str(plugin_id or "")
        if not pid or pid not in cls._plugin_templates:
            return False
        if bool(enabled):
            cls._enabled_plugins.add(pid)
        else:
            cls._enabled_plugins.discard(pid)
        state = cls._load_plugin_state()
        state[pid] = bool(enabled)
        cls._save_plugin_state(state)
        return True

    @classmethod
    def load_plugins(cls):
        """扫描plugins目录加载所有已启用的插件"""
        cls._plugin_templates = {}
        cls._enabled_plugins = set() # 每次加载清空已启用插件缓存
        # 【FIX-PLUGIN-USERDIR-001】首次启动把旧版 _internal/plugins 搬进用户数据区
        try:
            cls._last_migrate_msg = cls.migrate_legacy_plugins()
        except Exception as e:
            cls._last_migrate_msg = f"⚠️ 插件迁移异常(已跳过): {e}"
        _state = cls._load_plugin_state()
        if not os.path.exists(cls.PLUGIN_DIR):
            os.makedirs(cls.PLUGIN_DIR, exist_ok=True)
            return
        # 遍历每个插件文件夹
        for plugin_dir in os.listdir(cls.PLUGIN_DIR):
            plugin_path = os.path.join(cls.PLUGIN_DIR, plugin_dir)
            if not os.path.isdir(plugin_path):
                continue
            config_path = os.path.join(plugin_path, "plugin.json")
            if not os.path.exists(config_path):
                continue
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    config = json.load(f)
                # 校验必填字段
                required_fields = ["plugin_id", "name", "description", "parameters", "entry"]
                if not all(field in config for field in required_fields):
                    continue
                # 读取用户自定义配置，合并到plugin配置中
                user_config_path = os.path.join(plugin_path, "user_config.json")
                if os.path.exists(user_config_path):
                    try:
                        with open(user_config_path, "r", encoding="utf-8") as f:
                            user_config = json.load(f)
                        # 合并配置:优先级 用户配置 > config数组默认值 > default_config系统默认值
                        config["merged_config"] = {}
                        # 第一步:加载插件顶层default_config系统级默认值
                        if "default_config" in config and isinstance(config["default_config"], dict):
                            config["merged_config"].update(config["default_config"])
                        # 第二步:加载config数组中显式定义的配置项默认值（优先级高于default_config）
                        if "config" in config:
                            for item in config["config"]:
                                config["merged_config"][item["key"]] = item["default"]
                            # 第三步:覆盖用户自定义配置（优先级最高）
                            for k, v in user_config.items():
                                if k in config["merged_config"]:
                                    config["merged_config"][k] = v
                    except:
                        # 用户配置读取失败，用默认配置
                        config["merged_config"] = {}
                        if "config" in config:
                            for item in config["config"]:
                                config["merged_config"][item["key"]] = item["default"]
                else:
                    # 没有用户配置，按优先级加载默认配置
                    config["merged_config"] = {}
                    # 第一步:加载插件顶层default_config系统级默认值
                    if "default_config" in config and isinstance(config["default_config"], dict):
                        config["merged_config"].update(config["default_config"])
                    # 第二步:加载config数组中显式定义的配置项默认值（优先级高于default_config）
                    if "config" in config:
                        for item in config["config"]:
                            config["merged_config"][item["key"]] = item["default"]
                # 清单 v2 默认值（兼容旧插件）
                config.setdefault("api_version", "1")
                config.setdefault("runtime", "python")
                config.setdefault("capabilities", [])
                # 从parameters中提取必填参数列表
                required_params = [p["name"] for p in config["parameters"] if p.get("required", False)]
                # 所有参数列表（必填+可选，全部加入结构支持传递）
                all_params = [p["name"] for p in config["parameters"]]
                # 转换为内置工具相同格式
                cls._plugin_templates[config["plugin_id"]] = {
                    "required_params": required_params,
                    "structure": {"__template_version": cls.TEMPLATE_VERSION, "name": config["plugin_id"], "parameters": {p: "" for p in all_params}},
                    "plugin_config": config
                }
                # 启用状态：plugin_state.json 优先，其次 manifest.enabled（默认 true）
                _pid = config["plugin_id"]
                _enabled = _state.get(_pid, config.get("enabled", True))
                if bool(_enabled):
                    cls._enabled_plugins.add(_pid)
                print(f"✅ 加载插件成功:{config['name']}({_pid}) enabled={bool(_enabled)}")
                # 处理后台常驻模式插件
                run_mode = config.get("run_mode", "lazy")
                if run_mode == "daemon" and bool(_enabled) and str(config.get("runtime") or "python").lower() == "python":
                    try:
                        # 【T-199】按文件路径导入插件模块，不再用包名 `plugins.<id>.main`:
                        #   frozen 态 USER_DATA_DIR(=exe 安装目录) 不在 sys.path，且 plugins 下无 __init__.py，
                        #   包名导入必然 ModuleNotFoundError: No module named 'plugins'（源码态根目录在 sys.path，所以测不出来）。
                        #   改用 spec_from_file_location 直读入口文件，不依赖也不修改 sys.path。
                        import importlib.util
                        _entry_rel = str(config.get("entry") or "main.py")
                        _entry_path = os.path.join(plugin_path, _entry_rel)
                        if not os.path.isfile(_entry_path):
                            raise FileNotFoundError(f"插件入口文件不存在:{_entry_path}")
                        module_name = f"aigzt_plugin_{plugin_dir}"
                        # 已加载过且入口文件未变则复用缓存模块（等价于原 importlib.import_module 命中 sys.modules
                        # 的语义）:否则每次 load_plugins() 都会重新 exec 入口文件、重建 plugin 实例、重复 on_load。
                        _cached_mod = sys.modules.get(module_name)
                        if _cached_mod is not None and getattr(_cached_mod, "__file__", None) == _entry_path:
                            plugin_module = _cached_mod
                        else:
                            _spec = importlib.util.spec_from_file_location(module_name, _entry_path)
                            if _spec is None or _spec.loader is None:
                                raise ImportError(f"无法为插件模块创建加载器:{_entry_path}")
                            plugin_module = importlib.util.module_from_spec(_spec)
                            # 先注册再执行:dataclass/pickle/相对导入等要求模块已在 sys.modules 中
                            _prev_mod = sys.modules.get(module_name)
                            sys.modules[module_name] = plugin_module
                            try:
                                _spec.loader.exec_module(plugin_module)
                            except Exception:
                                # 执行失败回滚 sys.modules，避免留下半初始化模块
                                if _prev_mod is None:
                                    sys.modules.pop(module_name, None)
                                else:
                                    sys.modules[module_name] = _prev_mod
                                raise
                        # 获取插件实例（所有插件默认导出plugin全局实例）
                        if hasattr(plugin_module, "plugin"):
                            plugin_instance = getattr(plugin_module, "plugin")
                            # 调用on_load生命周期方法（如果存在）
                            if hasattr(plugin_instance, "on_load") and callable(getattr(plugin_instance, "on_load")):
                                plugin_instance.on_load()
                            print(f"✅ 后台常驻插件[{config['name']}]加载完成，已随主程序启动")
                    except Exception as e:
                        print(f"⚠️ 后台常驻插件[{config['name']}]加载失败，不影响其他功能: {str(e)}")
                        continue
            except Exception as e:
                print(f"❌ 加载插件失败:{plugin_dir}, 错误:{str(e)}")
                continue
    @classmethod
    def load_preset_templates(cls):
        """加载plugin_templates目录下所有预制MD模板，仅解析头部元数据，适配新[FILE]块模板体系，错误模板自动跳过不影响整体"""
        cls._preset_templates = {}
        try:
            if not os.path.exists(cls.PLUGIN_TEMPLATE_DIR):
                os.makedirs(cls.PLUGIN_TEMPLATE_DIR, exist_ok=True)
                return
            # 遍历所有MD模板文件
            for filename in os.listdir(cls.PLUGIN_TEMPLATE_DIR):
                if not filename.endswith(".md") or not filename.startswith("template_"):
                    continue
                file_path = os.path.join(cls.PLUGIN_TEMPLATE_DIR, filename)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    # 仅解析头部元数据，不做任何多余格式校验
                    metadata = {}
                    if content.startswith("---"):
                        meta_end = content.find("---", 3)
                        if meta_end > 0:
                            meta_content = content[3:meta_end].strip()
                            for line in meta_content.split("\n"):
                                line = line.strip()
                                if not line or line.startswith("#"):
                                    continue
                                if ":" in line:
                                    k, v = line.split(":", 1)
                                    metadata[k.strip()] = v.strip()
                    # 只要有template_id就加载成功
                    template_id = metadata.get("template_id")
                    if not template_id:
                        print(f"⚠️ 跳过模板{filename}:缺少template_id元数据")
                        continue
                    # 存储元数据和原始模板内容，生成时直接使用
                    cls._preset_templates[template_id] = {
                        "template_id": template_id,
                        "name": metadata.get("name", template_id),
                        "scene": metadata.get("scene", ""),
                        "default_permission": metadata.get("default_permission", "none"),
                        "raw_content": content
                    }
                    print(f"✅ 加载预制插件模板成功:{metadata.get('name', template_id)}")
                except Exception as e:
                    print(f"❌ 加载预制模板失败:{filename}, 错误:{str(e)}")
                    continue
        except Exception as e:
            print(f"❌ 模板目录遍历失败，所有模板无法加载:{str(e)}")
            cls._preset_templates = {}
            return
    @classmethod
    def get_preset_template_list(cls):
        """获取所有预制模板列表，前端插件开发页面直接调用展示"""
        if not cls._preset_templates:
            cls.load_preset_templates()
        return list(cls._preset_templates.values())

    @classmethod
    def get_merged_tool_list(cls):
        """获取合并后的内置工具+已启用插件列表"""
        merged = cls.FIXED_TEMPLATES.copy()
        for plugin_id in cls._enabled_plugins:
            if plugin_id in cls._plugin_templates:
                merged[plugin_id] = cls._plugin_templates[plugin_id]
        return merged

    @classmethod
    def get_plugin_config(cls, plugin_id):
        """获取插件配置信息"""
        return cls._plugin_templates.get(plugin_id, {}).get("plugin_config", None)

    @classmethod
    def generate_command(cls, tool_name, params): 
        """生成工具指令，已取消所有白名单和参数校验，只要能解析就直接生成"""
        # 优先兼容插件名称映射
        for plugin_id, template in cls._plugin_templates.items():
            if template.get("plugin_config", {}).get("name") == tool_name:
                tool_name = plugin_id
                break
        # 已知工具优先用已有结构，未知工具直接生成默认结构，无任何校验
        merged_tools = cls.get_merged_tool_list()
        if tool_name in merged_tools:
            template = merged_tools[tool_name]
            result = template["structure"].copy()
            # 修复:dict.copy()为浅拷贝，parameters与模板常量FIXED_TEMPLATES共享同一对象，
            # 传入的file/with_content等参数会永久写回模板常量，导致后续调用继承上一次取值
            result["parameters"] = dict(result["parameters"])
            # 填充所有传入的参数，不限制参数范围
            # 保留原始类型，由json.dumps统一序列化，避免str()导致字典/列表格式错误
            for k, v in params.items():
                result["parameters"][k] = v
            return json.dumps(result, ensure_ascii=False)
        else:
            # 未知工具直接返回指令结构，完全取消校验
            command = {
                "__template_version": cls.TEMPLATE_VERSION,
                "name": tool_name,
                "parameters": params
            }
            return json.dumps(command, ensure_ascii=False)

    @classmethod
    def validate_command(cls, command_str):
        """校验指令是否为合法的模板生成指令，取消工具白名单校验，只要结构合法就通过"""
        try:
            command = json.loads(command_str)
            # 仅校验核心结构，不校验工具是否存在
            if command.get("__template_version") != cls.TEMPLATE_VERSION:
                return None
            if not isinstance(command.get("name"), str) or len(command["name"]) == 0:
                return None
            if not isinstance(command.get("parameters"), dict):
                return None
            return command
        except:
            return None
    @classmethod
    def generate_plugin_template(cls, plugin_info: dict, config_list: list = None, param_list: list = None, permission: str = "none", save_dir: str = "./plugins/", preset_template_id: str = None) -> dict:
        """
        一键生成符合规范的插件完整结构，适配新[FILE]块模板体系，无任何旧逻辑兼容
        :param plugin_info: 插件基础信息，必填字段:plugin_id、name、description、version、author、trigger_keyword
        :param save_dir: 插件保存的根目录，默认保存在./plugins/
        :param preset_template_id: 预制模板ID，必填
        :return: 生成结果，包含生成的文件路径和内容
        """
        # 1. 基础校验
        # 校验必填模板ID
        if not preset_template_id:
            return {"success": False, "msg": "缺少必填参数：预制模板ID"}
        # 校验插件必填基础信息
        required_plugin_fields = ["plugin_id", "name", "description", "version", "author", "trigger_keyword"]
        for field in required_plugin_fields:
            if field not in plugin_info or not str(plugin_info[field]).strip():
                return {"success": False, "msg": f"缺少插件必填基础信息:{field}"}
        # 校验模板是否存在
        if not cls._preset_templates:
            cls.load_preset_templates()
        if preset_template_id not in cls._preset_templates:
            return {"success": False, "msg": f"不存在的预制模板ID:{preset_template_id}"}
        template = cls._preset_templates[preset_template_id]
        
        # 2. 路径校验与创建
        plugin_id = plugin_info["plugin_id"].strip()
        save_dir = save_dir.strip()
        # 路径安全校验:调用系统统一路径校验规则（延迟导入避免循环依赖）
        from api_server import is_path_forbidden
        norm_save_dir = os.path.normpath(save_dir).replace("\\", "/")
        forbidden, reason = is_path_forbidden(norm_save_dir)
        if forbidden:
            return {"success": False, "msg": f"保存路径不合法:{reason}"}
        # 自动创建保存目录
        os.makedirs(save_dir, exist_ok=True)
        plugin_dir = os.path.join(save_dir, plugin_id)
        # 重名校验
        if os.path.exists(plugin_dir):
            return {"success": False, "msg": f"插件ID[{plugin_id}]在指定目录下已存在，请更换ID或保存路径后重试"}
        os.makedirs(plugin_dir, exist_ok=True)

        # 3. 构造占位符参数（自动扩展用户传入的所有参数）
        placeholders = {
            "plugin_id": plugin_id,
            "plugin_name": plugin_info["name"],
            "description": plugin_info["description"],
            "version": plugin_info["version"],
            "author": plugin_info["author"],
            "trigger_keyword": plugin_info["trigger_keyword"]
        }
        # 自动合并用户传入的所有额外参数到占位符
        for k, v in plugin_info.items():
            if k not in placeholders:
                placeholders[k] = str(v)

        # 4. 解析[FILE]块生成文件
        template_content = template["raw_content"]
        # 拆分所有[FILE]块
        file_blocks = re.split(r"### \[FILE\] ", template_content)
        generated_files = []

        for block in file_blocks[1:]:
            if not block.strip():
                continue
            # 提取文件名和内容
            lines = block.split("\n", 1)
            if len(lines) < 2:
                continue
            # 处理文件名，移除可能的代码块标记
            file_name = lines[0].strip().replace("```python", "").replace("```json", "").replace("```markdown", "").replace("```", "").strip()
            # 处理文件内容，移除可能的代码块标记
            file_content = lines[1].strip().replace("```python", "").replace("```json", "").replace("```markdown", "").replace("```", "").strip()
            if not file_name or not file_content:
                continue
            # 替换所有占位符
            for k, v in placeholders.items():
                file_content = file_content.replace(f"{{{{{k}}}}}", str(v))
            # 处理扩展参数占位符，没有值时连前面的逗号一起删除避免JSON格式错误
            extra_params = plugin_info.get("extra_parameters", "").strip()
            if not extra_params:
                file_content = file_content.replace(",\n    {{extra_parameters}}", "")
            else:
                file_content = file_content.replace("{{extra_parameters}}", extra_params)
            # 处理扩展依赖占位符
            file_content = file_content.replace("{{extra_dependencies}}", plugin_info.get("extra_dependencies", "").strip())
            # 写入文件
            file_path = os.path.join(plugin_dir, file_name)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(file_content)
            generated_files.append(file_path)

        # 5. 结果返回
        if not generated_files:
            # 没有生成任何文件，删除空目录
            import shutil
            shutil.rmtree(plugin_dir)
            return {"success": False, "msg": "模板解析失败：未找到任何[FILE]块定义，请检查模板格式"}
        
        return {
            "success": True,
            "msg": f"✅ 插件[{plugin_info['name']}]生成成功，路径:{plugin_dir}",
            "files": generated_files
        }

# 全局单例，直接导入使用
tool_template_manager = ToolTemplateManager()