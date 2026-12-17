# -*- coding: utf-8 -*-
"""工具注册表（P0）：统一工具元数据、按槽位启用/禁用、生成注入文本。

- 默认全量启用；
- 槽位配置 enabled_tools 为空 = 全部；
- 只负责"有哪些工具、怎么描述"，不负责执行（执行仍在 base_tools / orchestrator）。
"""
import re
from typing import Dict, List, Optional

# name: (分组, 签名, 一句话说明)
TOOLS: Dict[str, Dict[str, str]] = {
    # 读与探
    "read_file": {"group": "读与探", "sig": "file_name, start_line?, end_line?",
                  "desc": "读文件，可指定行范围"},
    "read_media": {"group": "读与探", "sig": "path, start?, duration?",
                   "desc": "读图片/视频；图片直接进入模型视野"},
    "get_project_tree": {"group": "读与探", "sig": "",
                         "desc": "项目树与全量路径"},
    "locate_symbol": {"group": "读与探", "sig": "symbol, file?, with_content?",
                      "desc": "按符号名定位"},
    "repo_probe": {"group": "读与探", "sig": "root?, depth?, pattern?",
                   "desc": "目录结构/文件统计/关键词检索"},
    "grep_callers": {"group": "读与探", "sig": "symbol, root?, ext?",
                     "desc": "查符号被谁引用"},
    # 写与改
    "edit_file": {"group": "写与改", "sig": "file_name, operation, gzt_anchor, gzt_newtext?, target_block?, content?",
                  "desc": "锚点替换/插入/删除"},
    "create_file": {"group": "写与改", "sig": "path, is_dir?, gzt_newtext?",
                    "desc": "新建文件或目录"},
    "write_file": {"group": "写与改", "sig": "file_name, content, append?",
                   "desc": "整文件写入，append=true 追加"},
    "delete_file": {"group": "写与改", "sig": "file_name",
                    "desc": "删除文件"},
    "rename_file": {"group": "写与改", "sig": "old_path, new_name",
                    "desc": "重命名"},
    # 执行
    "exec_cmd": {"group": "执行", "sig": "cmd",
                 "desc": "执行命令；行首 ps: 用 PowerShell。回读 UTF-8 文件请加 -Encoding UTF8（PowerShell 默认编码会中文乱码）"},
    "query_background_task": {"group": "执行", "sig": "task_id",
                              "desc": "查询后台任务（task_id 只能是 exec_cmd 超时被提升为后台时返回的任务ID，不是进程 PID）"},
    "cancel_background_task": {"group": "执行", "sig": "task_id",
                               "desc": "终止后台任务（task_id 同上，仅限本会话 exec_cmd 提升产生的后台任务）"},
    # 验证
    "run_checks": {"group": "验证与质量", "sig": "expr, base?",
                   "desc": "执行验收断言"},
    "verify_edit": {"group": "验证与质量", "sig": "path, grep?",
                    "desc": "对比改动前后"},
    "run_tests": {"group": "验证与质量", "sig": "root?, args?, timeout?",
                  "desc": "执行 pytest"},
    # 文档
    "mainline_edit": {"group": "文档维护", "sig": "path, action, text?, task_id?, max_lines?, section?",
                      "desc": "主线增删行"},
    "digest_append": {"group": "文档维护", "sig": "path, text, dedupe?",
                      "desc": "要点入库"},
    "doc_commit": {"group": "文档维护", "sig": "task_id?, digest?, report?, manual?, manual_anchor?, manual_path?",
                   "desc": "归档+要点+手册"},
    "doc_batch": {"group": "文档维护", "sig": "count?, archive?",
                  "desc": "批量消费沉淀箱"},
    "task_archive": {"group": "文档维护", "sig": "task_ids, task_id?",
                     "desc": "主控手动归档任务：关闭并归档任务文档，同时清掉待确认列表（支持多个任务号）"},
    "backup_list": {"group": "写与改", "sig": "keyword?, limit?",
                    "desc": "查看文件修改前快照（统一备份）"},
    "backup_restore": {"group": "写与改", "sig": "entry_id, dry_run?",
                       "desc": "按快照 ID 恢复文件到修改前版本（dry_run 为真时只列出将被覆盖的文件，不写入任何文件）"},
    "log_tail": {"group": "读与探", "sig": "kind?, lines?",
                 "desc": "读取运行日志尾部（trace/wake/compaction/mcp/tool）"},
    "task_state_list": {"group": "读与探", "sig": "state?, limit?",
                        "desc": "列出任务状态与文档状态（只读）"},
    "task_state_get": {"group": "读与探", "sig": "task_id",
                       "desc": "查询单个任务 meta/状态/归档路径（只读）"},
    "scheduler_status": {"group": "读与探", "sig": "",
                         "desc": "查看调度器运行状态、活跃任务与最近历史（只读）"},
    "system_health": {"group": "读与探", "sig": "",
                      "desc": "查看调度器/MCP/备份/报告等系统健康摘要（只读）"},
    # MCP 管理
    "mcp_runtime_check": {"group": "MCP", "sig": "",
                          "desc": "检查 node/npx/python 等运行环境"},
    "mcp_install_preset": {"group": "MCP", "sig": "name",
                           "desc": "安装预设 MCP 服务（playwright/fetch/filesystem）"},
    "mcp_test_server": {"group": "MCP", "sig": "name",
                        "desc": "启动并列出 MCP 服务工具"},
    "mcp_enable": {"group": "MCP", "sig": "name, enabled",
                   "desc": "启用/停用 MCP 服务"},
    "mcp_config_get": {"group": "MCP", "sig": "",
                       "desc": "读取 MCP 配置"},
    "mcp_config_save": {"group": "MCP", "sig": "config",
                        "desc": "保存 MCP 配置（JSON 文本）"},
    "mcp_add_server": {"group": "MCP", "sig": "name, command, args?, env?, enabled?, timeout?",
                       "desc": "登记自定义 MCP 服务（可用于图像生成等尚未内置预设的服务）"},
    "mcp_remove_server": {"group": "MCP", "sig": "name",
                          "desc": "移除自定义 MCP 服务"},
    "tool_recipe_create": {"group": "MCP", "sig": "config",
                           "desc": "创建/更新工具配方（JSON：name/description/params/steps/enabled）"},
    "tool_recipe_list": {"group": "MCP", "sig": "",
                         "desc": "列出工具配方"},
    "tool_recipe_test": {"group": "MCP", "sig": "name, params?",
                         "desc": "执行一次配方验证"},
    "tool_recipe_enable": {"group": "MCP", "sig": "name, enabled",
                           "desc": "启用/停用配方"},
    "tool_recipe_get": {"group": "MCP", "sig": "name",
                        "desc": "读取配方定义"},
    "plugin_search": {"group": "MCP", "sig": "query?",
                      "desc": "搜索能力/插件：已安装插件、插件市场与 MCP 预设（缺工具时先查）"},
    "plugin_install": {"group": "MCP", "sig": "plugin_id, kind?",
                       "desc": "安装/启用插件市场插件或 MCP 预设（kind=plugin 或 mcp_preset）"},
    "plugin_set_enabled": {"group": "MCP", "sig": "plugin_id, enabled",
                           "desc": "启用/停用插件或 MCP 服务（状态持久化）"},
    "plugin_install_git": {"group": "MCP", "sig": "url, ref?, subdir?",
                            "desc": "从 Git 仓库安装插件（可选分支/标签与子目录），安装后热重载"},
    "plugin_inspect": {"group": "MCP", "sig": "plugin_id",
                        "desc": "查看插件清单、来源、权限、能力、文件与审查状态"},
    "plugin_audit": {"group": "MCP", "sig": "plugin_id",
                     "desc": "静态审查插件权限声明与代码风险，并保存审查结果"},
    # 网络
    "web_fetch": {"group": "网络", "sig": "url, max_chars?",
                  "desc": "抓取网页正文（公网 http/https）"},
    "web_search": {"group": "网络", "sig": "query, count?",
                   "desc": "网页搜索（DeepSeek/Bing 等，可配 API Key）"},
    # 桌面
    "screenshot_full": {"group": "桌面", "sig": "",
                        "desc": "全屏截图（保存到 logs，可再用 read_media 查看）"},
    "screenshot_window": {"group": "桌面", "sig": "title",
                          "desc": "按窗口标题截图"},
    "list_windows": {"group": "桌面", "sig": "",
                     "desc": "列出可见窗口标题"},
    "focus_window": {"group": "桌面", "sig": "title",
                     "desc": "聚焦指定窗口"},
    "mouse_click": {"group": "桌面", "sig": "x, y, button?, double?",
                    "desc": "鼠标点击（坐标）"},
    "key_type": {"group": "桌面", "sig": "text",
                 "desc": "输入文本（剪贴板粘贴，支持中文）"},
    "hotkey": {"group": "桌面", "sig": "keys",
               "desc": "组合键，如 ctrl+s"},
    "clipboard_write": {"group": "桌面", "sig": "text",
                        "desc": "写剪贴板"},
    "clipboard_read": {"group": "桌面", "sig": "",
                       "desc": "读剪贴板"},
    "ui_tree": {"group": "桌面", "sig": "title, max_items?",
                "desc": "列出窗口子控件（Win32）"},
    "clipboard_write_image": {"group": "桌面", "sig": "path",
                               "desc": "把图片写入剪贴板（可直接粘贴到微信）"},
    "clipboard_read_image": {"group": "桌面", "sig": "path?",
                             "desc": "读取剪贴板图片并保存为 PNG"},
    "uia_tree": {"group": "桌面", "sig": "title, max_items?",
                 "desc": "UIAutomation 读取窗口控件树（名称/类型/ID/位置）"},
    "uia_action": {"group": "桌面", "sig": "title, action?, name?, automation_id?, text?",
                   "desc": "UIA 操作控件（click / set_text）"},
    "screen_info": {"group": "桌面", "sig": "",
                    "desc": "查看物理/逻辑屏幕分辨率与点击坐标缩放"},
    "wechat_search_contact": {"group": "桌面", "sig": "name",
                              "desc": "微信：Ctrl+F 搜索联系人并返回截图（不自动进入会话）"},
    # 定时任务
    "schedule_task_create": {"group": "定时", "sig": "name, prompt, delay_minutes?, run_date?, hour?, minute?, day_of_week?",
                             "desc": "创建定时任务（一次性/每天循环）"},
    "schedule_task_list": {"group": "定时", "sig": "",
                           "desc": "列出定时任务"},
    "schedule_task_cancel": {"group": "定时", "sig": "task_id",
                             "desc": "取消定时任务（保留记录）"},
    "schedule_task_delete": {"group": "定时", "sig": "task_id",
                             "desc": "删除定时任务"},
}

_GROUP_ORDER = ["读与探", "写与改", "执行", "验证与质量", "文档维护", "定时", "网络", "桌面", "MCP"]
MAX_TOKENS = 6000


def all_names() -> List[str]:
    return list(TOOLS.keys())


def enabled_for(enabled_tools: Optional[List[str]]) -> List[str]:
    """空列表/None = 全部启用；未知名字忽略。"""
    if not enabled_tools:
        return all_names()
    return [n for n in TOOLS if n in set(enabled_tools)]


def render(enabled_tools: Optional[List[str]] = None,
           extra: Optional[List[Dict[str, str]]] = None) -> str:
    """生成注入文本；extra 为 MCP 等外部工具。"""
    names = enabled_for(enabled_tools)
    budget_chars = MAX_TOKENS * 4
    lines = ["【工具清单】按用途分组；只列当前已启用的工具。"]
    used = len(lines[0])
    for group in _GROUP_ORDER:
        items = [n for n in names if TOOLS[n]["group"] == group]
        if not items:
            continue
        block = [f"[{group}]"]
        for n in items:
            t = TOOLS[n]
            sig = f"({t['sig']})" if t["sig"] else "()"
            block.append(f"- {n}{sig}：{t['desc']}")
        text = "\n".join(block)
        if used + len(text) > budget_chars:
            break
        lines.append(text)
        used += len(text)
    if "plugin_search" in names:
        tip = ("【缺少工具时】先调用 plugin_search(query) 检查已安装插件、插件市场与 MCP 预设；"
               "向用户说明候选来源、权限与依赖，确认后调用 plugin_install(plugin_id, kind)（kind=plugin 或 mcp_preset），"
               "或 plugin_install_git(url, ref?, subdir?) 从 Git 仓库安装；安装后调用 plugin_inspect 查看来源/权限并调用 plugin_audit 审查，再决定是否启用；也可用 mcp_add_server/mcp_config_save 配置自定义 MCP 服务（图像生成等）；不要假设不存在的工具。")
        tip += ("【Python 依赖约束】Python 系 MCP/插件必须安装到独立 venv（优先通过外部插件管理器的隔离环境），"
                "禁止对全局 Python 执行 pip install；遇到 mcp/starlette 等版本冲突必须停止并说明，"
                "不要擅自升级或降级全局包。")
        if used + len(tip) <= budget_chars:
            lines.append(tip)
            used += len(tip)
    if "tool_recipe_create" in names:
        tip = ("【配方/自建工具】把重复操作固化为工具配方："
               "tool_recipe_create(config={\"name\":\"xxx\",\"description\":\"\",\"params\":{\"参数\":\"说明\"},"
               "\"steps\":[{\"tool\":\"mcp__...\",\"args\":{...}}],\"enabled\":false}) → "
               "tool_recipe_test(name,params) 验证 → tool_recipe_enable(name,true) 启用 → "
               "之后直接调用 recipe__xxx。步骤可含 assert；多步浏览器操作需写入单个 browser_run_code_unsafe 步骤。")
        if used + len(tip) <= budget_chars:
            lines.append(tip)
            used += len(tip)
    # MCP 工具
    for t in (extra or []):
        sig = f"({t.get('sig')})" if t.get('sig') else "()"
        line = f"- {t['name']}{sig}：{t.get('desc','')}"
        if used + len(line) > budget_chars:
            break
        if "[MCP]" not in lines:
            lines.append("[MCP]")
        lines.append(line)
        used += len(line)
    return "\n".join(lines)


def is_known(name: str, extra: Optional[List[Dict[str, str]]] = None) -> bool:
    """执行层判断：只要工具存在就放行；不检查是否被勾选。"""
    n = str(name or "")
    if n in TOOLS:
        return True
    return any(t.get("name") == n for t in (extra or []))


def param_names(tool_name: str) -> set:
    """从签名字符串解析参数名；用于主控/次级统一参数解析。"""
    sig = str((TOOLS.get(tool_name) or {}).get("sig") or "")
    return set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\??", sig))
