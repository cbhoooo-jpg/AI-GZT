# 更新日志（Changelog）

本项目所有显著变更均记录在本文件中。

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### 启动性能优化（2026-12-21）

- **分段计时**:`main.py` 8 处 `调试X/8` 打印点加相对进程创建的时间戳，启动分段耗时直接可读
- **启动扫描剪枝**:`auto_sync_monitor.py` 初始扫描补 `prune_walk_dirs` 过滤噪声目录（约省 18s）；手册批量更新延迟 3s→30s 且每本让出事件循环；前端 `loadProjects` 提前并失败退避重试
- **RAG 依赖延迟加载**:torch/scipy/sklearn/transformers 导入链与 `rag_manager` 模型加载改为首次使用时进行，`main.py` 新增幂等 `preload_rag_dependencies()`，`rag_manager._ensure_ready()` 首次使用才加载模型；模块级提前绑定 `rag_manager` 单例，避免值快照取到 None
- **LLM 依赖延迟加载**:`llm_client` 导入与 `init_llm()` 移出启动主路径，改为 `_LazyLLM` 惰性代理 + `init_llm()` 双检加锁；frozen 侧启动省约 3.76s
- **外部依赖注入精简**:4 个 subprocess 合并为 1 个，只注册真含 DLL 的目录，`.libs` 改后缀匹配
- **daemon 插件加载**:`tool_template_manager.py` 的 daemon 分支插件加载改用 `spec_from_file_location` 按文件路径 import，修掉 frozen 态 `No module named 'plugins'`
- **前端 @focus 修复**:`PageO0x2f.vue` 的 `@focus="loadProjects"` 改为 `loadProjects()`，修掉传参类型错
- **启动日志清理**:`_cleanup_logs_dir` 清理候选排除 `crash_fatal.log`，消除启动时 `PermissionError` 红字

### 工程化与稳定性

- **配置单一真源**:`_default_config` 为配置权威来源，`config.example.json` 由它生成，启动校验可回写；前端配置页仍有部分键无对应 UI
- **tool_output 前端**:`3-4.vue` 加回「工具输出配置」表单（10 个字段:截断开关/阈值/日志类阈值/超时/落盘数/落盘开关）
- **异常去静默**:新增 `_exc_trace` 将异常栈写入 stderr，不改变原有兜底返回
- **/api/health 与版本接口**:新增 `/api/health` 健康检查与版本查询接口，返回运行状态与当前版本号
- **CREATE_NO_WINDOW**:Windows 下子进程统一加 `CREATE_NO_WINDOW`，调用命令行工具时不再弹出黑窗
- **前端同构页面收敛**:多个结构重复的前端页面合并为同构模板，减少重复代码与维护成本
- **备份管理两层**:备份管理拆分为「项目卡片 + 标签版本」两层，标签走影子 git，可还原整个项目
- **logs/tool_outputs 上限**:`logs/` 与 `tool_outputs/` 目录增加容量上限与自动清理，防止无限增长
- **版本号 2.0**:版本号统一升级为 2.0，标签版本与安装包保持一致

### 模块拆解与稳定性修复（2026-12-20）

- **模块拆解**:`api_server.py` 按 10 个模块拆分（api_core / api_chat / api_orch / api_models / api_tools / api_plugins / api_files / api_memory / api_scheduling / api_backup），拆解时 161 条路由全量归位，基线见 `tests/route_baseline.json`（现基线 145 条）
- **memory_cache 下线**:删除 `memory_cache.py` 源文件，全仓无 `import memory_cache` 残留
- **派单窗拖动**:卡死根因是 `startSystemMove()` 在 Windows 上进入系统模态循环、阻塞 Qt 主线程，已删掉该路径；另在隐藏路径统一补 `_dw_drag_ungrab()`，防止窗口隐藏时鼠标抓取未释放
- **EOFError 保护**:`main.py` 的 `input()` 补 `try/except EOFError`，`verifier._run_cmd` 超时改为杀进程树，避免子进程挂死

### 插件体系第一阶段（2026-12-16）

- 插件清单 v2：支持 `api_version` / `runtime` / `capabilities` / `compatibility` / `source`，旧清单兼容
- 启用状态持久化：`plugin_state.json`；禁用插件不注入提示词，执行层拒绝调用；重启保持状态
- 模型侧能力发现/安装：`plugin_search` / `plugin_install` / `plugin_set_enabled`；另新增 `plugin_install_git` 支持 Git 仓库插件
- MCP 优先：`plugin_search` 列出 MCP 预设与已配置 MCP 服务；新增 `mcp_add_server` / `mcp_remove_server` 登记自定义 MCP（为图像生成等能力预留）
- CLI 运行时：新增 `plugin_runtime.py`，支持 `runtime=cli/exe` 子进程 JSON 通信
- 现有 4 款插件补充 v2 元数据；插件页显示 runtime/source/capabilities
- 新增插件审查：`plugin_inspect` / `plugin_audit`（声明权限与代码风险静态检查，结果写入 `plugin_audit.json`）
- 插件页新增 Git 仓库安装入口、审查按钮和审查状态展示

### 工具层与上下文（2026-12-16）

- **统一消息账本**:主控与次级模型统一读写 `sessions/ledger/`；旧 `latest_chat_history_*` / `latest_secondary_history_*` 不再写入，旧文件首次读取时迁移为 `.migrated`；移除「记忆」导航、记忆管理/记忆文件/记忆召回页面
- **移除旧向量记忆**:停止 `memory_cache.add_memory` 与记忆召回链路；`memory_meta.json` / `memory_index.faiss` 不再更新；向量环境检测仅保留 RAG 用途
- **工具层**:工具注册表按槽位启用；MCP 持久会话（Playwright 等）；工具配方 `recipe__<name>`；`web_search` / `web_fetch`；桌面工具（窗口、键鼠、剪贴板、UIA、微信搜索、DPI 换算）；定时任务 AI 工具；只读调试工具（`log_tail` / `task_state_*` / `scheduler_status` / `system_health`）
- **工具结果老化移除**: 删除跨轮工具结果老化代码与配置项；该机制会改写历史前缀、破坏模型前缀缓存，当前优先保证缓存命中与调用效率。
- **内部唤醒参数统一**: 开发回报、系统通知、定时任务等内部 `/api/chat` 自调用统一携带 `thinking=true`、`model_slot=1`、空 attachments，与用户对话页保持一致，避免不同入口切换请求模式导致前缀缓存失效。
- **时间线标记说明**: 提示词明确历史消息的 `[YYYY-MM-DD HH:MM]` 是系统注入时间线，禁止模型在正文/工具调用/回报中自行输出时间戳；读取旧历史时剥离模型自写的时间戳前缀，再由系统统一加回准确时间。
- **MCP 工具缓存稳定化**: 刷新配置时先保留上一份完整工具快照，后台发现成功再原子替换；某个 MCP Server 临时失败时沿用其旧工具，工具按名称稳定排序，避免相同工具集导致系统提示词抖动和缓存命中归零。
- **思考循环保护与中断**: 输入框上方新增独立「中断」按钮；主控流式检测思考/正文的重复字符和短模式，发现退化循环时中止本轮、清理当前气泡、向模型反馈一次简短纠正后最多重试一轮；用户手动中断时不再执行半截工具调用。
- **中断时序修复**: 模型连接建立前和等待首块期间也轮询停止信号；前端中断后不再立刻清除任务状态，而是等待后端 memory_saved/error 终态，避免旧回合仍持有锁时把下一条消息误判成“补充信息排队”。
- **上下文账本对齐**: 次级账本统一转换为 user/assistant 消息，修复次级 token 压缩找不到 user 边界而不生成摘要的问题；次级摘要改存 `sessions/digest/`，与主控共用同一摘要机制；主控账本不再按字符预算裁剪，图片 base64 不再写入账本，避免截图撑爆账本并反复破坏前缀。
- **模型上下文窗口**: 9 个模型槽位新增 `context_window_tokens`，主控/次级/压缩器优先读取槽位窗口，缺省回退全局窗口；模型配置页增加上下文窗口输入。
- **前缀诊断**: `cache_prefix_diag` 增加第一条和第二条消息独立 hash；主控 token 压缩事件增加明确 event 标记。
- **记忆压缩进度提示**: 主控压缩前后推送 SSE 状态事件；输入区上方显示非模态卡片，包含阈值、压缩前后 token、等待秒数和排队提示，压缩完成后自动收起。
- **基础工具不再阻塞事件循环**: 主控基础工具分发改为 `asyncio.to_thread`，避免 `run_checks` / verifier 等同步命令长时间占用事件循环导致整个工作台卡死；子进程数量正常时优先检查工具同步执行路径。
- **次级历史对齐主控**: 开发任务历史改为保存真实 user/assistant/工具结果消息序列（`messages_out`），不再把多轮 AI 与工具调用骨架拼成一条 `用户问/回答`；开发账本按真实消息流参与压缩，降低模拟工具结果与超长单条历史问题。
- **DSML 单竖线协议识别**: `tool_protocol_guard` 与次级 DSML 兜底解析兼容 `<｜DSML｜ invoke ...>` 单竖线格式；主控/次级原生工具调用都会触发重发提醒，避免原始 DSML 直接留在聊天中。
- **修复次级历史新链路漏压缩**: 真实消息落盘后重新调用 `_run_sub_compaction`，恢复 `sub_check` / `sub_compacted` 日志；此前新链路绕过旧 `_append_secondary_msg` 导致 596k token 历史未触发压缩。
- **双模式思考/工具传输**: 模型配置增加 `reasoning_mode`（`deepseek_native` / `fallback_text`）；主控与次级共用 `message_context` 消息模型和 `native_tools` schema。原生模式使用 DeepSeek 原生工具调用并完整回传 reasoning；回退模式沿用文本工具协议且不发送 reasoning。
- **次级压缩复用主控实现**: 开发历史压缩改用主控同一套 `compact_sync`，不再在 `_IO_LOCK` 内调用摘要模型；次级历史读取端点改为线程池执行，避免压缩期间阻塞事件循环导致整个前端无响应。
- **主控用量采集修复**: 不再在 `finish_reason=stop` 时提前结束流读取，等待提供方在尾部补发的 usage chunk；修复主控槽位在统计看板中完全消失、缓存命中无法显示的问题。
- **统一备份**:`.ai_backup/` 内容寻址快照 + 操作记录 + 默认开启的影子 Git；备份页支持恢复、删除、清理 30 天前、立即 Git 快照；旧 `/api/backup/*` 接口与旧备份列表/恢复逻辑退役
- **定时任务**:到点任务进入主控当前会话队列，多个任务合并执行；结果写入 `定时任务报告/`，执行报告页支持今天/本周/本月/指定日期筛选、删除与清理 30 天前；程序关闭期间不执行
- **上下文压缩**:token 估算按内容块区分文本/图片，图片按视觉 token 估算，不再把 base64 当文本；压缩后仍超阈值会继续裁剪最旧消息；修复 MCP 工具清单过期时阻塞事件循环
- **稳定性**:主界面截图选区由 Tkinter 改为 Qt 原生实现（修复 Tcl 崩溃）；派单窗口拖动优先使用 Qt `startSystemMove`；文件选择框改用 Win32 原生对话框；增加 `crash_fatal.log` 崩溃栈记录
- **统计看板**:编排度量增加「待人工」计数；重构统计页为统一外框卡片，标题/按钮对齐任务页
- **打包**:修正 `requirements.txt` 依赖组合（MCP 1.30 等）；`build.py` 提前切换 UTF-8 输出并为测试子进程设置 UTF-8，修复一键打包 GBK 编码报错


### 安全

- **SEC-01 收回监听面 + Host 校验**:`uvicorn` 默认改绑 `127.0.0.1`（原 `0.0.0.0` 使同网段任意设备可访问全部接口）；新增 `TrustedHostMiddleware` 白名单阻断 DNS rebinding；CORS 移除无效通配 `http://*.local`，改 `allow_origin_regex` 精确放行本机端口；新增配置 `server.allow_lan`（默认 false）与 `server.allowed_hosts`
- **SEC-02 文件接口路径包含性校验**:新增 `safe_repo_path()`，拒绝绝对路径、`..` 逃逸、软链接逃逸与禁止目录；覆盖 `file/list|read|write|create|delete|rename|copy|edit|hex_read|preview|open_external`、`project/switch|delete`、`rag/build` 与 `/api/task/submit` 的读写删分支；`delete` 禁止作用于仓库根
- **SEC-03 预览接口泄密口修复**:`/api/file/preview` 原优先从程序根目录取文件，`?path=config.json` 可直接下载含 TOS AK/SK 与 api_key 的配置；现只放行 `logo.png`/`app_icon.ico`/`editor_empty_bg.png` 白名单，其余一律走仓库校验

### 新增

- **B0 编排度量**:新增 `orch_metrics.py`，每个任务落一行 `logs/orch_metrics.jsonl`（type/lane/status/rework/wall_ms 等），编排入口改为度量包装器 `_run_task` → `_run_task_impl`
- **B1 任务单协议与三档通道**:新增 `task_card.py`，主控可用 `【派发】…【/派发】` 输出结构化任务单（类型/目标/验收/范围/产出/依赖）；缺「验收」时回退旧逻辑；快车道（排查/小改）由代码禁止派审查与文档；新增 `pending_digest.jsonl` 沉淀箱承载三行沉淀
- **提示词通道分流**:`1玲珑.md` 新增 R13（类型分流 + 确认额度）；`2开发.md` 补三行沉淀与验收自跑；`3审查.md` 只核验收覆盖；`5文档.md` 改批量消费沉淀箱
- **B2 确认预算观测**:`/api/chat` 记录"自上次派发以来主控与用户往返的轮数"，随任务写入 `main_turns`（无需任何新协议标记），度量报表可据此判断"问得是否过多"
- **B2 文档批处理**:新增 `digest_box.py`，快车道沉淀除写应用侧真源外，另写一份到**所属项目根** `沉淀箱.jsonl`（全局/默认任务落仓库根；项目目录不存在时回落仓库根），文档岗可用 `read_file` 直接批量消费，入库后归档并删除该文件；单个项目攒够 5 条时向主控推一次批量提醒；新增 `migrate_legacy()` 把旧混装文件按 `project` 拆分（幂等，已对现网执行）；新增 `GET /api/digest/status?project=` 查看按项目条数
- 提示词：R13 确认额度细化为「快车道 0 次、其余 1 次」；`5文档.md` 改为按批消费仓库侧沉淀箱
- **B3 验收器**:新增 `verifier.py`，任务单 `验收:` 支持四种断言——`文件|路径`、`包含|路径::文本`、`命令|命令`（白名单+禁链式+120s 超时）、`人工|说明`；结果渲染成【验收】附注随报告推给主控并写入沉淀；散文式验收自动退化为「人工」不误判
- **验收器支持五种新断言**:`不包含|路径::文本`、`计数|路径::文本::N`、`行数|路径::N`、`一致|A::B`、`无文件|目录::通配`，
  把「编号无重复/归档与源一致/无 .bak 残留/沉淀箱清零」这类原先只能写「人工」的验收变成机器可判；
  主控人设同步收录语法（2997/3000），《岗位协作流程》附换算速查表；新增 tests/test_verifier_ext.py（15 项）
- **B3 任务内自愈**:验收未过时带失败证据重建提示并自动重试（≤2 次），只修失败项，不惊动主控；重试次数写入 `rework`，验收结果写入 meta 与度量（verify_total/passed/failed）
- **B 主控回合串行 + 回报合并**:`/api/chat` 增加按会话的回合锁，用户消息与次级回报不再并发跑两轮；`wake_main` 改为进「回报合并队列」，5 秒窗口内的多条回报合成一条提交（`dispatch.wake_merge_seconds` 可调），同一任务多次回报只留最新
- **派单窗多卡**:派单窗口改为按任务堆卡（最多 5 张，完成后保留 8 秒），单个任务收尾只移除自己的卡；全部收口后由前端发 `local://dispatch-hide` 统一隐藏（Python 不再按单条 report 关窗）；`dispatch.window_mode=single` 可回退旧单窗行为

### 修复

- **修复打包「假成功」**:`build.py` 在 Inno Setup 编译失败时仍打印「打包全部完成」并返回 0，导致 `一键打包.bat` 继续报告产物路径；现改为记录真实编译结果、失败时输出可操作原因并返回非 0
- **修复安装包编译受杀毒软件占用**:编译前清理残留 `AI_GZT_Setup_V2.0.exe`，失败后等待 5 秒清理并重试一次，消掉 `Updating icons (Setup.exe)` / `EndUpdateResource failed (110)` 的偶发中止；`一键打包.bat` 的安装包行改为按体积校验（<50MB 视为未生成），不再把半成品当成品展示
- **修复派发文本混入裸工具调用 JSON**:主控多轮工具循环会把 `func_call` 的缩进版 JSON 累积进 `response`，旧清洗要求「{ 与模板版本字段同行」导致整块漏剥，次级模型照抄非法格式而空转；现允许跨行缩进，但必须同时含 `name` 与 `parameters/arguments` 才剥（跨轮次边界仍不剥）
- **修复验收全过仍被判「已中止」**:中断判定为「末轮无工具且无 @主控」，实测 4 个文档任务（T-3151/3152/3156/3157）干完活漏写 @玲珑 被误判，其中 T-3156 验收 3/3 全过；现验收 `failed=0 且 passed>0` 时覆盖中断标记，并按 meta `interrupt_overridden` 记录
- **修复任务日报漏写 @ 导致中断**:派发与重试提示统一追加「回报结尾必须 @主控」的系统要求（不占提示词字数）
- **修复派发丢任务（三例）**:事件循环内自唤醒死锁、快车道按角色硬拦截、行首 @角色 单一识别；现改为只留痕、只约束流程、支持全角 ＠ 与任务单 `派给` 字段

### 新增

- 打包版本新增「全外置依赖版」:新增 `build_nodeps.py` 与「一键打包(全外置依赖版).bat」，安装包不内置 Python 依赖，体积更小，适用于目标机已具备依赖环境的场景
- 新增语音识别（ASR）能力:新增 `asr_engine.py`（本地推理层，懒加载模型、VAD 可选、失败一律返回中文原因不抛异常）与 `asr_manager.py`（模型状态查询、分块下载断点续传、删除），并通过 `/api/asr/model` 接口对外提供语音识别模型管理
- 新增通用下载组件 `download_manager.py`:单文件分块下载（断点续传 + Range 回退 + 原子替换 + 容差校验 + 进度回调）、远端大小探测与 sha256 分块计算
- 新增视频剪辑插件 `plugins/video_editor`:基于 ffmpeg 的本地视频处理，支持裁剪、拼接、字幕烧录、配音与混音、音量调整、时长调整

### 修复

- 修复主控告警后重派 · 派单窗口偶发不显示（吞窗）:派单窗口 show/hide 引入**派单代次校验**（复用任务号作代次，零新增配置项），旧任务的收尾隐藏不再吞掉新任务刚弹出的窗口；同一代次维度同时覆盖 1 秒去重与前端同槽复用判据
- 修复次级模型异常终止后 · 派单窗口不关闭 + 重派无反应（挂窗）:后端新增统一收尾函数，覆盖**五种终止路径**（无可用角色 / 无法确定槽位 / 用户手动中止 / 超时中止 / 开发调用异常）兜底推送带本任务代次的收尾事件，并以幂等标记防止重复推送；前端消费事件代次，**代次变化即清屏重建**，重派内容必然刷新

## [2.0] - 2026-10-14

### 新增

- **多模型交互架构上线**:主控 + 多角色槽位协作（9 槽位免配置），支持任务派发、次级唤醒通道、工具块识别加固与唤醒去重
- **前端整体更换为 Vue3 工作台**:基于 Vue3 + TypeScript + Vite 重构工作台界面，替换旧版静态 HTML 页面
- **模型注册与媒体读取**:新增模型注册表统一管理多槽位与能力探测，新增媒体读取能力（图片 / 视频统一读取）

### 变更

- **项目记忆隔离**:按项目隔离工作台记忆与上下文
- **文件同步口径**:文件变化监听仅保留正向同步（文件变动 → 更新手册），取消反向同步
## [1.0.2] - 2026-09-19

### 新增

- 全站主题系统:新增 `static/theme.css` + `static/theme.js`，统一主题令牌与实时换肤，内置 4 组配色预设（经典白蓝 / 微粉紫 / 微蓝青 / 微微粉）一键切换，工作台内 iframe 毫秒级实时同步
- 悬浮窗跨进程主题同步:配置值快照 + 4 秒轻轮询方案，补齐 Qt 悬浮窗（独立窗口收不到 postMessage 广播）的主题同步，仅配置值真变化才 setTheme，避免预览被轮询回滚
- 全站底色泛化:10 个页面共 38 处写死的纯底色（白底 / 浅灰底）统一改用 `var(--bg-page)` / `var(--bg-card)`，实现全站整体泛色；语义色 / 白字 / 边框色保留不动
- 操作日志持久化:新增 `operation_logs.json` 落盘，启动恢复最近 500 条、变更防抖 5 秒批量写、清空立即写，打包环境存 exe 同级、源码环境存项目根

### 修复

- 修复日志页面 ID 缺陷:原日志 ID 用 `len()+1` 生成，满 500 条滚动后 ID 恒为 501 导致前端增量拉取（last_id）永久失效；改为全局单调计数器 LOG_ID_COUNTER（清空也不回退），增量接口补 current_total
- 修复禁用按钮不跟随主题:补齐 `.el-button--primary` / `.el-button--default` 的 disabled / [disabled] 态覆盖规则，覆盖 Element 默认硬编码浅蓝
- 微蓝青预设主色调整:`#13C2C2` → `#0D8F8F`（更沉稳）

### 变更

- 项目手册代码元数据提取升级为多格式统一提取架构（`project_manual_manager.py`）:提取器注册表按扩展名分发，Python 沿用 AST 精确解析；新增 HTML 内嵌 JS（Vue methods/computed 一层直接子键 + 顶层 function）、独立 JS/TS、PowerShell、BAT/CMD、Inno Setup 五类提取器
- 修复 HTML 方法提取两处缺陷:① 方法键固定缩进上限（2~16 空格）误杀深缩进页面，`web_log.html` 的 10 个方法曾全部漏提，改为花括号配平取块体后只收相对 option 键最浅一层的直接子键；② 注释/字符串掩码状态机不识别正则字面量，含引号的正则（如 `inputPattern: /^[^\\/:*?"<>|]+$/`）会导致其后到文件尾全部被掩码，`web_file_repo.html` 曾漏提 3 个方法，状态机新增正则体与字符类 `[...]` 识别并按前置 token 区分正则与除号
- 统一防护:第三方压缩库三重排除（`*.min.js` / static 等目录 / 512KB 体积）、UTF-8→GBK 编码兜底、单文件条目上限 80 条、解析失败 24 小时缓存不阻塞手册同步
- 2026-09-15 真机全量同步复测通过:`web_log.html` 10 个方法、`web_file_repo.html` 20 个方法全部正确入库，其余页面与 PS1/BAT/ISS 提取结果零回归

## [1.0.1] - 2026-09-15

### 修复

- 修复 Windows 版首次安装后默认仓库被创建到 C 盘用户文档目录（C:/Users/用户/Documents/AI仓库文件夹）的问题:全新安装、配置缺失或配置项为空时，默认仓库统一创建到 D:/AI仓库文件夹；Mac/Linux 仍沿用用户文档目录
- 插件开发默认目录不再硬编码 C 盘文档路径，改为复用统一的默认仓库路径函数
- 修复 repository_path 配置为空串时被解析为当前工作目录的隐患，load_config 与 init_repository_path 双重兜底默认值

### 兼容性说明

- 已自定义过仓库路径的存量用户升级后路径保持不变，不会被覆盖；如需迁移到 D 盘，可在设置页修改路径并勾选迁移文件

## [1.0] - 2026 年

首个正式版本。

### 新增

- Windows 桌面工作台:PySide6 桌面端 + Web 管理界面，支持全屏工作台与迷你悬浮窗双模式自由切换
- 模型接入:支持云端多模态模型 API 可视化配置（保存后即刻生效、无需重启），同时支持本地离线模型
- RAG 私有知识库:基于 faiss + gte-small-zh 中文向量模型（512 维），支持代码库索引与对话记忆召回；向量依赖缺失时自动优雅降级，不影响其他功能
- 9 个官方插件:
  - AI 图片生成（文生图 / 图生图 / 多图融合）
  - AI 视频生成（支持图生视频）
  - 网页信息采集
  - 文件格式转换（图片 / 文档 / 表格）
  - 本地进程监控与风险分级处置
  - 屏幕录制（H.264 MP4，支持暂停续录与变速压缩）
  - 企业微信远程通道
  - RAG 增强与本地知识库
  - 安全文件编辑
- 插件开发体系:标准化工具调用协议，提供三类插件模板（AIGC 生成类 / 信息采集查询类 / 本地操作类）
- 文件仓库:项目文件集中管理，支持上传、分类、在线预览与代码编辑
- 定时任务:可视化新建任务，支持 Cron 表达式
- 备份管理与完整操作日志审计:AI 的文件操作与命令执行全程留痕、可回溯
- 工程化打包:PyInstaller + Inno Setup 一键打包，安装包内置 Python 运行环境与全部依赖，开箱即用

### 安全

- 本地隐私优先:对话记忆、知识库、配置与 API 密钥默认仅保存在用户本机，不中转、不收集
- 文件操作内置系统关键目录禁止列表
- 进程监控内置系统关键进程保护名单
- 插件按需授权，远程通道令牌仅存储于本地配置

[1.0]: https://gitee.com/chen-bohan3000/ai-gzt
