# AI智能助手功能清单
---
> 技术栈:后端 Python 3.11 / FastAPI / PySide6；前端 Vue3 + TypeScript + Vite（AI-GZT-v2）
---
## 一、核心功能模块总览
| 模块分类 | 功能点名称 | 功能描述 | 实现状态 | 对应核心文件 |
|---------|-----------|----------|----------|-------------|
| 核心交互层 | 统一大模型调用 | 支持本地/云端模型自动切换，流式/非流式调用，配置热更新、自动重试 | ✅ 已实现 | llm_client.py |
| 核心交互层 | 多模型交互编排 | 多模型协同调度与任务编排（主控/子模型任务流转） | ✅ 已实现 | orchestrator.py |
| 核心交互层 | 模型注册表 | 统一模型清单与槽位配置管理 | ✅ 已实现 | model_registry.py |
| 核心交互层 | AI对话界面 | Vue3 工作台对话页:多轮对话、消息账本上下文、工具自动调用、流式输出 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 工作台） |
| 核心交互层 | API服务层 | 提供全量HTTP接口，支持文件操作、对话、插件调用、系统配置 | ✅ 已实现 | api_server.py |
| 核心交互层 | 消息账本与上下文压缩 | 主控与次级模型统一使用 `sessions/ledger/`；超 token 阈值自动压缩；旧记忆页面与向量短记忆已移除 | ✅ 已实现 | msg_ledger.py、context_compactor_tokens.py |
| 工具层 | 工具注册与槽位注入 | 工具按用途分组，可按模型槽位启用；主控/次级共用注册表 | ✅ 已实现 | tool_registry.py |
| 工具层 | MCP 持久会话 | MCP 服务管理、工具发现缓存、Playwright 等持久会话 | ✅ 已实现 | mcp_client.py、mcp_manager.py、mcp_store.py |
| 工具层 | 工具配方 | 通过 `tool_recipe_*` 创建/测试/启用配方，固化为 `recipe__<name>` | ✅ 已实现 | tool_recipes.py |
| 工具层 | 网络工具 | `web_search` / `web_fetch`，可配置搜索服务与 API Key | ✅ 已实现 | web_tools.py |
| 工具层 | 桌面工具 | 窗口枚举/聚焦、鼠标键盘、剪贴板、UIA、微信搜索、DPI 坐标换算 | ✅ 已实现 | desktop_tools.py |
| 工具层 | 定时任务 AI 工具 | 主控创建/查询/取消/删除定时任务；到点进入主控会话队列 | ✅ 已实现 | schedule_tools.py、scheduler_manager.py |
| 工具层 | 定时任务报告 | 报告落盘到仓库根目录 `定时任务报告/`，支持时间筛选/删除/清理 | ✅ 已实现 | task_reports.py |
| 工具层 | 调试与诊断 | `log_tail`、`task_state_list/get`、`scheduler_status`、`system_health` 只读查询 | ✅ 已实现 | debug_tools.py |
| 内置工具 | 截图工具 | 主界面截图按钮使用 Qt 原生选区（不再依赖 Tkinter）；`screenshot_full/window` 使用 mss，返回文件并可回读 | ✅ 已实现 | qt_screenshot.py、desktop_tools.py |
| 内置工具 | 智能文件编辑器 | 支持替换/插入/删除、相似度匹配；改动前写入统一备份 `.ai_backup` | ✅ 已实现 | tools/intelligent_file_editor.py |
| 内置工具 | 内置浏览器 | 多标签浏览器，支持下载管理、收藏夹、JS执行、页面内容提取 | ✅ 已实现 | ai_browser.py |
| 内置工具 | 符号定位器 locate_symbol | 符号名→精确文件+起止行号+签名+完整源码，AST静态解析，零编码 | ✅ 已实现 | ast_symbol_index.py |
| 内置工具 | 后台任务查询·终止 | 长命令后台执行、进度查询、递归终止，进程树管理 | ✅ 已实现 | background_task_manager.py |
| 内置工具 | 多媒体读取工具 read_media | 读取图片/视频文件，图片直接入模型视野，可识别文字/场景/图表 | ✅ 已实现 | media_reader.py |
| 内置工具 | 代码库语义检索 rag_search | 全项目代码库语义检索，中文语义匹配，零编码定位代码 | ✅ 已实现 | rag_manager.py |
| 语音能力 | 语音识别推理 | 本地语音识别推理:懒加载模型、VAD 可选、失败返回中文原因不抛异常 | ✅ 已实现 | asr_engine.py |
| 语音能力 | ASR 模型管理 | 语音识别模型状态查询、分块下载断点续传、删除 | ✅ 已实现 | asr_manager.py |
| 插件体系 | 插件管理器 | 支持插件加载、配置读取、一键生成插件模板、全量插件列表合并 | ✅ 已实现 | tool_template_manager.py |
| 插件体系 | 插件清单 v2 与启用状态 | `api_version/runtime/capabilities/compatibility/source`；`plugin_state.json` 持久化，禁用插件不注入/不可执行 | ✅ 已实现 | tool_template_manager.py |
| 插件体系 | 能力发现/安装 | `plugin_search` / `plugin_install` / `plugin_set_enabled`；MCP 预设与自定义 MCP 服务可登记 | ✅ 已实现 | plugin_tools.py、mcp_tools.py |
| 插件体系 | CLI/EXE 运行时 | `runtime=cli/exe` 通过 stdin JSON/stdout 子进程运行，支持超时/环境/工作目录 | ✅ 已实现 | plugin_runtime.py |
| 插件体系 | Git/前端安装与权限审查 | 插件页支持从 Git 仓库安装；`plugin_inspect`/`plugin_audit` 做声明与风险审查；`plugin_audit.json` 持久化并在插件页展示审查状态 | ✅ 已实现 | plugin_audit.py、api_server.py、8.vue |
| 插件体系 | 文件格式转换插件 | 支持图片格式互转、MD转Word、MD转Excel，批量转换、容错校验 | ✅ 已实现 | plugins/file_converter/（市场安装） |
| 插件体系 | 进程监控插件 | 高危进程实时监控、弹窗确认、白名单管理、顽固进程强制终止 | ✅ 已实现 | plugins/process_monitor/（市场安装） |
| 插件体系 | 安全文件编辑插件 | 独立参数通道，避免编辑内容包含关键词导致的截断问题 | ✅ 已实现 | plugins/safe_file_editor/（市场安装） |
| 插件体系 | 视频剪辑插件 | 基于 ffmpeg 的本地视频剪辑:裁剪、拼接、字幕烧录、配音、音量与时长调整 | ✅ 已实现 | plugins/video_editor/（市场安装） |
| RAG与上下文 | 消息账本 | 主控/次级统一存储与回读，按项目与会话隔离 | ✅ 已实现 | msg_ledger.py |
| RAG与上下文 | 上下文压缩 | token 压力估算（图片按视觉 token，不把 base64 当文本）；保留尾部并压缩旧消息 | ✅ 已实现 | context_compactor_tokens.py |
| RAG与上下文 | 代码RAG管理 | 自动提取项目标签，增量索引构建，多线程预处理，按项目检索 | ✅ 已实现 | rag_manager.py |
| RAG与上下文 | RAG文档切片优化 | .md按标题切片、文件类型三层分档、.py符号摘要片，入库瘦身 | ✅ 已实现 | rag_manager.py |
| 系统管理 | 项目手册管理 | 自动生成模板、代码元数据提取、文件清单自动同步更新 | ✅ 已实现 | project_manual_manager.py |
| 系统管理 | 文件变动自动同步 | 监听文件变动自动更新项目手册（仅正向，手册直接改动不再反向同步） | ✅ 已实现 | auto_sync_monitor.py |
| 系统管理 | 统一备份 | `.ai_backup/` 内容寻址快照 + 操作记录 + 影子 Git（默认开启）；现有项目/操作列表与 Git 状态查询 | ✅ 已实现 | backup_service.py |
| 系统管理 | 项目主线保障 | 任务创建时确保 `项目文档/项目主线.md` 存在，旧路径自动迁移 | ✅ 已实现 | mainline_ensure.py |
| 系统管理 | 定时任务管理 | 支持任务创建/更新/取消/删除；到点进入主控会话队列，执行结果写入报告；程序关闭期间不执行 | ✅ 已实现 | scheduler_manager.py、task_reports.py |
| 系统管理 | 配置管理 | 全局配置统一读写，支持热更新；旧 memory_config 仅兼容保留，不再提供记忆召回配置 | ✅ 已实现 | config.json、models_config.json |
| 前端界面 | AI工作台（Vue3） | 统一操作入口，集成对话、文件管理、插件市场、设置等全部功能模块 | ✅ 已实现 | AI-GZT-v2/src/views、src/layouts（Vue3 组件） |
| 前端界面 | 文件仓库 | 项目文件浏览、预览、管理 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 插件市场 | 插件浏览、安装、配置、开发模板生成 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 定时任务管理页 | 定时任务可视化配置、状态查看 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 统一备份页 | 操作记录列表、快照恢复/删除、清理 30 天前、影子 Git 状态/立即快照 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 统计看板 | 编排度量（任务数/中止率/平均耗时/验收通过·总数/失败/待人工/重试/载荷）与模型消耗缓存 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 任务执行报告 | 定时任务报告按今天/本周/本月/指定日期筛选、查看、删除、清理 30 天前 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 操作日志 | 全量操作记录查看、筛选 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 前端界面 | 系统设置 | 模型配置、工具管理、工具与运行环境、界面主题、仓库路径、禁止目录等 | ✅ 已实现 | AI-GZT-v2/src/views（Vue3 组件） |
| 开源合规 | 免费开源 | 源码完全开源（Apache 2.0），无功能限制，开箱即用 | ✅ 已实现 | - |
| 打包部署 | 打包脚本 | PyInstaller一键打包，自动识别Inno Setup编译器生成安装包 | ✅ 已实现 | build.py、setup.iss |
| 辅助工具 | 图标转换 | PNG转ICO超清圆形图标 | ✅ 已实现 | convert_icon.py |
---
## 二、插件能力明细
> 插件统一由插件市场按需安装，不随安装包内置；当前仓库实装 file_converter / process_monitor / safe_file_editor / video_editor 共 4 款。旧信息采集插件已移除，联网搜索由内置 `web_search` / `web_fetch` 提供。

| 插件名称 | 版本 | 支持能力 |
|---------|------|---------|
| 文件格式转换插件 | 1.1.0 | 图片格式互转（png/jpg/jpeg/webp/bmp/ico/gif）、MD转Word、MD转Excel | 
| 进程监控插件 | 1.0.0 | 进程扫描、实时监控、白名单管理、恶意进程终止 |
| 安全文件编辑插件 | 1.0.0 | 含参数关键词内容的防截断安全编辑 |
| 视频剪辑插件 | 1.0.0 | 基于 ffmpeg 裁剪、拼接、字幕烧录、配音、音量与时长调整 |