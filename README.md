# AI智能助手

[![License](https://img.shields.io/github/license/cbhoooo-jpg/AI-GZT)](LICENSE)
[![Gitee 主仓库](https://img.shields.io/badge/Gitee-主仓库-c71d23)](https://gitee.com/chen-bohan3000/ai-gzt)
[![GitHub 镜像](https://img.shields.io/badge/GitHub-镜像-181717)](https://github.com/cbhoooo-jpg/AI-GZT)
![Python](https://img.shields.io/badge/Python-3.11-3776AB)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4)

**简体中文** ｜ [English](README.en.md)

> 本地优先、可审计的 Windows 桌面 AI 多模型协作工作台:以自然语言驱动「1 主控 + 9 槽位」多模型协作，完成任务派发、编排与闭环；所有数据默认本地存储，代码开源可审计。

---

## 一、项目简介

AI智能助手是一款运行在 Windows 上的**桌面级 AI 多模型协作工作台**。它把多个大语言模型组织成一个「**1 主控 + 9 槽位**」的协作团队:你用自然语言描述任务，主控自动识别应由哪个角色承接、把任务派发给对应槽位，并由主控判断任务流转、决定是否继续或提交，直到任务闭环。

工作台同时内置 RAG 私有知识库、消息账本、插件体系、文件仓库、定时任务、统一备份与操作日志等能力。所有对话上下文、知识库与配置默认保存在本机，请求直接从本机发往模型服务商，不经过任何中转、不收集任何数据。

> 🥅 **项目背景**:本项目由一个毫无代码基础的 70 后「守门员」以自然语言驱动 AI 完成开发，代码 100% 由 AI 编写，人类负责提需求与验收。零基础也能上手——把源码放进工作台仓库，即可继续让 AI 按需迭代。

## 二、核心特性

### ⭐ 主控 + 9 槽位多模型协作（本项目最大特色）

- **9 个独立槽位**:每个槽位可单独配置模型、提示词与对话轮次，由注册表按槽位管理客户端；槽位配置变更后自动热更新，改完即时生效、无需重启。
- **自然语言自动路由**:主控按回复中的 `@角色` 识别派发对象，自动匹配到对应槽位并派单。
- **任务流转由主控判断**:任务由主控负责派发、判断执行状态、决定是否继续或提交；代码不替模型判业务完成，任务状态实时推送前端。
- **异常兜底**:代码只在异常（中断 / 截断 / 超时）时兜底标「已中止」，防止任务无限挂起。
- **会话隔离与账本式上下文**:主控与次级模型统一使用消息账本（`sessions/ledger/`），按项目与会话隔离；上下文按 token 压力自动压缩，聊天记录落盘不截断。

### 其余特性

- **本地隐私优先**:对话消息账本、RAG 知识库、配置文件与密钥默认全部存储在本地，代码开源可审计。
- **RAG 私有知识库**:内置中文向量检索，支持代码库索引与文档检索，依赖缺失时自动优雅降级。
- **统一工具层**:原生文件/执行/验证/网络/桌面/定时/备份/调试工具按槽位启用；MCP 服务（Playwright 等）使用持久会话；工具配方可把重复操作固化为可复用工具。
- **消息账本**:主控与次级模型的上下文统一走消息账本，旧对话向量记忆、记忆召回与记忆页面已停用移除；RAG 知识库保留。
- **插件化架构**: 插件清单 v2（runtime/capabilities/source/compatibility）与启用状态持久化；支持原生 Python、CLI/EXE 子进程与 MCP 预设/自定义 MCP 服务；模型可通过 `plugin_search` / `plugin_install` / `plugin_install_git` 查找能力并安装插件（需用户确认来源与权限）；支持市场、本地包、Git 仓库与 MCP 服务作为能力来源；插件市场按需下载安装，支持插件权限静态审查与审查结果展示，社区可自由扩展。
- **桌面工作台**:PySide6 桌面端 + Web 管理界面，内置浏览器、文件仓库、定时任务、统一备份、执行报告、统计看板、操作日志。
- **语音识别（ASR）**:内置语音识别能力，支持模型按需下载与本地推理。
- **下载管理器**:通用分块下载组件，支持断点续传与哈希校验。
- **工程化打包**:PyInstaller + Inno Setup 一键打包，提供内置依赖版与全外置依赖版，安装后开箱即用。

## 三、界面预览

**工作台 + 悬浮窗双模式自由切换**:全屏工作台深度操作，迷你悬浮窗随时唤起对话。

![工作台与悬浮窗双模式](screenshots/05-workspace-and-float.png)

**文件仓库**:项目文件集中管理，支持上传、分类、在线预览与代码编辑。

![文件仓库](screenshots/06-repository.png)

**系统设置 · 模型配置**:可视化配置各槽位模型 API 或本地模型，参数保存后即刻生效。

![系统设置-模型配置](screenshots/07-settings-model.png)

**操作日志**:AI 的每一步文件操作、命令执行都完整留痕，可审计、可回溯。

![操作日志](screenshots/08-operation-logs.png)

**定时任务**:可视化新建一次性/每日/每周/每月/每年任务，或由 AI 通过 `schedule_task_*` 创建；到点进入主控会话队列执行并写入 `定时任务报告/`（程序关闭期间不执行）。

![新建定时任务](screenshots/09-scheduled-task.png)
---

## 四、快速开始

> 📦 **请先确认你拿到的是哪种分发形式:**
>
> - **安装包用户（`.exe` 安装包）**:运行环境（Python 与全部依赖）已内置打包，**安装后开箱即用，无需运行任何命令、无需下载环境脚本**。
> - **源码包用户（`git clone` 或下载 Release 页 Source code）**:本机需先配置 Python 3.11 运行环境。

**方式一:一键环境安装（推荐）**

双击项目根目录下的 **`Python和依赖安装.bat`**，脚本会自动完成:检测安装 Python 3.11.9（华为云镜像、静默安装到当前用户目录、无需管理员权限）→ 安装 VC++ 运行库 → 升级 pip 并配置国内镜像 → 安装 `requirements.txt` 全部依赖 → 校验核心依赖。看到「环境配置全部完成」后，运行 `python main.py` 启动即可。

**方式二:手动安装（本机已有 Python 3.11）**

```bash
pip install -r requirements.txt
python main.py
```

**方式三:源码版前端（`AI-GZT-v2`）**

```bash
cd AI-GZT-v2
npm install
npm run build    # 生成 dist/，随包分发
```

首次启动后在「系统设置」中配置模型 API（或选择本地模型）、设置仓库目录即可使用。

> 💡 未签名安装包首次运行如遇 Windows SmartScreen 提示，点「更多信息」→「仍要运行」即可，属未签名软件的正常现象。视频剪辑 / 格式转换依赖 `bin/` 下的 `ffmpeg.exe` / `ffprobe.exe`;源码版需自行下载向量模型文件放入 `gte-small-zh/`，缺失时 RAG 自动降级、不影响其他功能。

## 五、项目结构

```
AI智能助手/
├── main.py                  # 应用主入口
├── api_server.py            # 后端 API 总入口（HTTP / SSE，兼容 OpenAI 接口）
├── orchestrator.py          # 任务状态记录（主控判断流转 + 异常兜底）
├── model_registry.py        # 9 槽位模型客户端注册表
├── llm_client.py            # 统一模型调用客户端
├── rag_manager.py           # RAG 私有知识库
├── msg_ledger.py            # 主控/次级消息账本
├── context_compactor_tokens.py # token 压力压缩
├── tool_registry.py         # 工具注册表（槽位启用）
├── mcp_client.py / mcp_manager.py # MCP 持久会话与工具发现
├── tool_recipes.py          # 工具配方（recipe__<name>）
├── backup_service.py        # 统一备份 .ai_backup + 影子 Git
├── schedule_tools.py        # 定时任务 AI 工具
├── desktop_tools.py         # 桌面/截图/微信工具
├── media_reader.py          # 媒体读取底座
├── asr_engine.py            # 语音识别推理
├── asr_manager.py           # ASR 模型文件管理
├── download_manager.py      # 通用下载组件
├── tools/                   # 编辑工具等
├── plugins/                 # 插件（市场按需安装）
├── plugin_templates/        # 插件模板（3 类）
└── AI-GZT-v2/               # Vue3 前端工作台
```

## 六、配置说明

配置集中在项目根目录，均可在「系统设置」页面可视化编辑:

| 配置文件 | 说明 |
|---|---|
| `config.json` | 服务端口、仓库路径、对话轮次、主题、RAG 参数、安全禁止目录等 |
| `models_config.json` | 9 个模型槽位定义与运行参数（由 `models_config.example.json` 复制生成） |
| `system_prompt_config.json` | 系统提示词开关与内容 |

> `*.example.json` 为随包分发的样例模板，用户配置由其复制生成。

### 工具、备份与数据管理

- **工具层**:内置原生文件/执行/验证/网络/桌面/定时/备份/调试工具，支持按模型槽位启用；MCP 服务（Playwright 等）采用持久会话；工具配方（`tool_recipe_*`）可把重复操作固化为 `recipe__<name>` 复用。
- **上下文与消息账本**:主控与次级模型统一使用 `sessions/ledger/` 消息账本；旧向量记忆库、记忆召回、记忆管理页面与旧历史文件已停用，不再参与上下文；RAG 知识库继续保留。
- **文件备份**:修改前自动写入仓库根目录 `.ai_backup/`（内容寻址快照 + 操作记录）；支持 `backup_list` / `backup_restore` 与备份页恢复。默认启用影子 Git（独立于项目 `.git`，不修改用户提交历史），视频/模型/二进制及大文件默认排除。
- **定时任务**:主控可用 `schedule_task_create/list/cancel/delete` 创建任务；到点后进入主控会话队列执行，结果自动写入仓库根目录 `定时任务报告/`，可在定时任务页的「执行报告」中按时间筛选、查看、删除或清理 30 天前报告。程序关闭期间任务不会执行。
- **调试与诊断**:主控可用 `log_tail`、`task_state_list/get`、`scheduler_status`、`system_health` 只读查询运行日志、任务状态与调度器状态。

## 七、常见问题

- **首次运行遇到 SmartScreen 蓝色提示**:属未签名软件的正常现象，点「更多信息」→「仍要运行」即可。
- **RAG 不生效**:多为未安装向量依赖或缺少向量模型文件;安装版已内置，源码版缺失时会自动降级，不影响其他功能。旧记忆页面/向量短记忆已移除，对话上下文由消息账本管理。
- **视频剪辑 / 格式转换不可用**:依赖 `bin/` 目录下的 `ffmpeg.exe` / `ffprobe.exe`，安装版已内置，源码版需自行下载放置。

## 八、更新日志摘要

完整变更记录见 [CHANGELOG.md](CHANGELOG.md)。

- **V2.0**:多模型交互架构上线（主控 + 9 槽位协作）;前端整体更换为 Vue3 工作台;新增模型注册表与媒体读取能力。
- **后续更新**:新增全外置依赖版打包;修复派单窗口偶发不显示、异常终止后不关闭等问题。
- **2026-12**:统一消息账本（主控/次级）、工具层（MCP/Playwright、配方、网络、桌面、定时、备份、调试）、`.ai_backup` 统一备份与影子 Git、定时任务报告；移除旧记忆页面与向量记忆召回。

## 九、开源许可 · 贡献 · 免责

本项目基于 **Apache License 2.0** 开源，完整文本见 [LICENSE](LICENSE)。二次分发须保留版权声明与 LICENSE 文件。

- **贡献指南**:见 [CONTRIBUTING.md](CONTRIBUTING.md)，欢迎提交 Issue、文档改进与合并请求。
- **仓库地址**:Gitee 主仓库 <https://gitee.com/chen-bohan3000/ai-gzt> ｜ GitHub 镜像 <https://github.com/cbhoooo-jpg/AI-GZT>。
- **联系方式**:邮箱 602477958@qq.com。

## 插件开发

插件由**插件市场按需安装**到 `plugins/` 目录（不随安装包内置），也可手动放置;每个插件包含 `main.py` + `plugin.json`，模板参考 `plugin_templates/` 目录下的三类标准模板（AIGC 生成类 / 信息采集查询类 / 本地操作类）。

## 免责声明

本软件按「现状」提供，作者不对使用本工具造成的任何直接或间接损失承担责任。请遵守当地法律法规，勿将本工具用于任何违法用途。