# -*- coding: utf-8 -*-
"""
文件编辑工具配置项
所有可调参数统一在此配置，无需修改核心逻辑
"""
import sys
import os
import json
from typing import Dict, Any

# 自动将项目根目录加入Python路径，解决跨模块导入问题
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(PROJECT_ROOT)

# 自动加载仓库路径配置（和api_server逻辑保持一致，避免循环导入）
def _get_default_repository_path() -> str:
    """获取跨平台默认仓库路径:统一使用当前用户文档目录下的AI仓库文件夹（任何Windows/Mac/Linux均存在）"""
    default_path = os.path.join(os.path.expanduser("~"), "Documents", "AI仓库文件夹")
    return os.path.normpath(default_path).replace("\\", "/")

CONFIG_PATH = os.path.join(PROJECT_ROOT, "config.json")
REPOSITORY_PATH: str = _get_default_repository_path()
if os.path.exists(CONFIG_PATH):
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_config = json.load(f)
        if "repository_path" in user_config:
            REPOSITORY_PATH = os.path.normpath(user_config["repository_path"]).replace("\\", "/")
    except Exception:
        # 配置加载失败使用默认路径，不影响核心功能
        pass

# 全局开关
DEBUG: bool = False  # 是否输出匹配调试日志
ENABLE_AUTO_RETRY: bool = True  # 匹配失败是否自动重试
ENABLE_BACKUP: bool = False  # 已停用旧系统：备份改由 backup_service 统一处理

# 匹配引擎参数
MATCH_THRESHOLD: float = 0.85  # 全内容相似度阈值，建议0.85~0.95
BASE_LINE_THRESHOLD: float = 0.4  # 基准行相似度阈值
# 优化调整：从20下调至10，适配含<>的短锚点（如HTML短标签、泛型定义）
SHORT_BASE_SCORE_THRESHOLD: int = 15  # 短基准行触发归一化的得分阈值（中文2分/英文1分，10对应5中文/10英文）
MAX_RETRY_TIMES: int = 3  # 匹配失败最大重试次数
RETRY_ADD_CONTEXT_LINES: int = 1  # 重试时自动给锚点前后增加的行数

# 路径配置（自动基于项目根目录生成）
BACKUP_DIR: str = os.path.join(PROJECT_ROOT, "backup", "file_editor/")  # 备份文件存储目录
SUPPORTED_FILE_TYPES: tuple = (
    ".py", ".md", ".txt", ".json", ".yaml", ".yml", ".html", ".css", ".js", ".ts",  # 基础编程语言与文档
    ".java", ".cpp", ".c", ".h", ".hpp", ".go", ".rs", ".rb", ".php", ".swift", ".kt", ".scala",  # 后端编程语言
    ".ini", ".cfg", ".conf", ".toml", ".env", ".properties", ".xml",  # 配置文件
    ".sh", ".bat", ".ps1", ".spec", ".iss",  # 脚本与打包配置
    ".csv", ".sql",  # 数据文件
    ".rst", ".log",  # 文档与日志
    ".vue", ".jsx", ".tsx", ".scss", ".sass", ".less",  # 前端框架
    ".dockerfile", ".gitignore", ".gitattributes", ".editorconfig",  # 项目配置
)  # 支持编辑的文件类型

# 备份保留策略
BACKUP_RETENTION_DAYS: int = 30  # 备份文件默认保留天数，超过自动清理
BACKUP_MAX_COUNT: int = 1000  # 最大备份文件数量，超过自动清理最早的备份
# 【PERF-004 第5批】备份粒度去重窗口:同一文件在该时间窗口内只备份第一次
# 背景:AI 一轮对话连续改 N 处通常几秒内完成，窗口可合并为 1 份（改之前的原始版本）
# 特殊值:配置为 0 表示禁用去重，退回「每次修改都备份」的旧行为
BACKUP_DEDUP_WINDOW_SECONDS: int = 300  # 默认 300 秒（5 分钟），建议可调区间 60~3600
# 【PERF-004 第3批】两层淘汰改造配置
# 第一层:每文件最多保留份数，备份成功后立即对本文件执行淘汰
# 特殊值:0 表示禁用每文件淘汰（退回无限增长）
BACKUP_MAX_PER_FILE: int = 10
# 第二层:全库最多保留份数，仅在启动时后台跑一次 / 手动「清理过期」时触发
# 安全底线:即使超上限，每文件也强制保留至少 1 份（宁可超上限，不可让某文件历史归零）
# 特殊值:0 表示禁用全局兜底
BACKUP_GLOBAL_MAX: int = 5000
# 【PERF-004 第6批】备份配置段默认值:与 config.json 的 backup_config 段字段一一对应
# 前端「文件备份管理」页保存时写入 config.json，后端运行时通过 read_backup_config() 读取
# 字段说明:
#   enable_backup  : 备份总开关（False 时 AI 改文件不生成任何备份，恢复/清旧仍可用）
#   retention_days : 备份保留天数，超过后由「清理过期」删除
#   max_per_file   : 每文件最多保留份数，每次备份后立即淘汰（0 表示禁用）
#   global_max     : 全库最多保留份数，仅启动兜底与手动清理时生效（0 表示禁用）
DEFAULT_BACKUP_CONFIG: Dict[str, Any] = {
    "enable_backup": False,
    "retention_days": 30,
    "max_per_file": 10,
    "global_max": 5000,
}


def read_backup_config() -> Dict[str, Any]:
    """【PERF-004 第6批】读取 config.json 中的 backup_config 段，缺失字段用默认值补全

    设计要点:
        1. 每次调用都重新读盘，由调用方（intelligent_file_editor._sync_backup_config）
           用 mtime 做缓存，避免高频 IO；
        2. 任何异常（文件不存在/JSON 损坏/字段类型错误）都退回默认值，绝不阻断备份主流程；
        3. 兼容旧字段 max_count:老配置只有 max_count 没有 global_max 时，自动映射过去。

    :return: 含 enable_backup / retention_days / max_per_file / global_max 四个键的字典
    """
    cfg = dict(DEFAULT_BACKUP_CONFIG)
    try:
        if not os.path.exists(CONFIG_PATH):
            return cfg
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_config = json.load(f) or {}
        section = user_config.get("backup_config")
        if not isinstance(section, dict):
            return cfg
        # 兼容旧字段:max_count → global_max（前端第6批已改用 global_max，老配置需平滑迁移）
        if "global_max" not in section and "max_count" in section:
            section = dict(section)
            section["global_max"] = section.get("max_count")
        for key in cfg.keys():
            if key in section:
                cfg[key] = section[key]
        # 【PERF-004 第6批返工 M2】类型规整:布尔与整型统一，避免前端传 "false" 字符串等异常值污染逻辑
        # 坑点:Python 的 bool("false") == True，直接用 bool() 会把字符串 "false" 误判为开启。
        # 约定:字符串只认 true/1/yes/on（忽略大小写与空白）为 True，其余字符串（含 "false"/"0"/"no"）为 False；
        #       数字/布尔等非字符串类型仍走 bool() 原生语义（0 → False，非 0 → True）。
        raw_enable = cfg["enable_backup"]
        if isinstance(raw_enable, str):
            cfg["enable_backup"] = raw_enable.strip().lower() in ("true", "1", "yes", "on")
        else:
            cfg["enable_backup"] = bool(raw_enable)
        for key in ("retention_days", "max_per_file", "global_max"):
            try:
                cfg[key] = int(cfg[key])
            except (TypeError, ValueError):
                cfg[key] = DEFAULT_BACKUP_CONFIG[key]
    except Exception:
        # 读配置失败一律退回默认值，保证备份功能可用
        return dict(DEFAULT_BACKUP_CONFIG)
    return cfg
