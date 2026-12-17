# AI Workbench

[![License](https://img.shields.io/github/license/cbhoooo-jpg/AI-GZT)](LICENSE)
[![Gitee (primary)](https://img.shields.io/badge/Gitee-primary-c71d23)](https://gitee.com/chen-bohan3000/ai-gzt)
[![GitHub (mirror)](https://img.shields.io/badge/GitHub-mirror-181717)](https://github.com/cbhoooo-jpg/AI-GZT)
![Python](https://img.shields.io/badge/Python-3.11-3776AB)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4)

[简体中文](README.md) | **English**

> A **local-first, auditable** Windows desktop AI **multi-model collaboration workbench**: drive a "**1 main controller + 9 slots**" team of models with natural language to dispatch, orchestrate and close tasks. All data is stored locally by default and the source code is open and auditable.

---

## 1. Project Overview

AI Workbench is a **desktop-grade AI multi-model collaboration workbench** for Windows. It organizes multiple large language models into a "**1 main controller + 9 slots**" team: you describe a task in natural language, the main controller identifies which role should take it on, dispatches it to the matching slot, and decides whether to continue or submit until the task is closed.

It also ships with a private RAG knowledge base, a message ledger, a plugin system, a file repository, scheduled tasks, unified backups and audit logs. Chat context, knowledge base data and configuration are stored on your machine by default; requests go directly from your machine to the model providers, with no relay and no data collection.

> 🥅 **Background**: built by a 1970s-born "goalkeeper" with zero coding background, driving AI with natural language. 100% of the code was written by AI; the human supplied requirements and did acceptance. Beginners can start right away — drop the source into the workbench repository and keep iterating with AI.

## 2. Core Features

### ⭐ Main Controller + 9-Slot Multi-Model Collaboration (the biggest highlight)

- **9 independent slots**: each slot has its own model, prompt and chat-round settings, managed per-slot by a registry; config changes are hot-reloaded and take effect immediately without restarting.
- **Natural-language routing**: the main controller recognizes the target from the `@role` mention in a reply and routes the task to the matching slot automatically.
- **Task flow decided by the main controller**: the main controller dispatches tasks, judges execution state and decides whether to continue or submit; the code never judges business completion on the model's behalf, and task state is pushed to the frontend in real time.
- **Exception fallback**: the code only marks a task "aborted" on exceptions (interruption / truncation / timeout), preventing tasks from hanging forever.
- **Session isolation & ledger-based context**: the main controller and secondary models share a message ledger (`sessions/ledger/`) isolated by project and session; context is compacted under token pressure and persisted chat records are not truncated.

### Other Features

- **Local & private first**: chat message ledger, the RAG knowledge base, config files and keys are stored locally by default; the source code is open and auditable.
- **Private RAG knowledge base**: built-in Chinese vector retrieval for codebase indexing and document search; degrades gracefully when dependencies are missing.
- **Unified tool layer**: native file/exec/verification/web/desktop/schedule/backup/debug tools can be enabled per slot; MCP services (Playwright, etc.) use persistent sessions; tool recipes turn repeated operations into reusable tools.
- **Message ledger**: main and secondary contexts use the message ledger; the legacy vector memory store, memory recall and memory pages have been retired; RAG remains available.
- **Plugin architecture**: plugin manifest v2 (`runtime`/`capabilities`/`source`/`compatibility`) with persistent enable/disable state; supports native Python, CLI/EXE subprocess and MCP presets/custom MCP servers; models can discover capabilities via `plugin_search` and install plugins via `plugin_install` / `plugin_install_git` (source and permissions must be confirmed); sources include the marketplace, local packages, Git repositories and MCP services; plugins are downloaded on demand from the marketplace; static permission/risk audits and audit results are shown in the UI; the community can extend freely.
- **Desktop workbench**: PySide6 desktop app plus a web management UI with a built-in browser, file repository, scheduled tasks, unified backups, execution reports, usage dashboard and audit logs.
- **Speech recognition (ASR)**: built-in speech recognition with on-demand model download and local inference.
- **Download manager**: a general-purpose chunked download component with resume and hash verification.
- **Packaging**: one-click PyInstaller + Inno Setup packaging; bundled-dependencies and fully-external-dependencies editions are provided.
## 3. Screenshots

**Full-screen workbench and mini floating window** — switch freely between deep work and a quick chat.

![Workbench and floating window](screenshots/05-workspace-and-float.png)

**File repository** — project files in one place, with upload, categorization, online preview and a code editor.

![File repository](screenshots/06-repository.png)

**Settings · Model configuration** — configure cloud model APIs or local models for each slot; changes take effect immediately after saving.

![Settings - model configuration](screenshots/07-settings-model.png)

**Audit logs** — every file operation and command execution by the AI is recorded, auditable and traceable.

![Operation logs](screenshots/08-operation-logs.png)

**Scheduled tasks** — create one-time or daily/weekly/monthly/yearly tasks visually, or via the AI `schedule_task_*` tools; due tasks run in the main controller's session queue and write results to `定时任务报告/` (tasks do not run while the app is closed).

![Scheduled task](screenshots/09-scheduled-task.png)
## 4. Quick Start

> 📦 **First, check which distribution you have:**
>
> - **Installer users (`.exe`)**: the runtime (Python and all dependencies) is bundled, so it works out of the box — no commands to run and no environment scripts to download.
> - **Source users (`git clone` or Release page → Source code)**: you need Python 3.11 set up on your machine first.

**Option 1: One-click environment setup (recommended)**

Double-click **`Python和依赖安装.bat`** in the project root. It will: detect and install Python 3.11.9 (Huawei Cloud mirror, silent install into the current user directory, no admin rights needed) → install the VC++ runtime → upgrade pip and configure a domestic mirror → install all dependencies from `requirements.txt` → verify core dependencies. Once you see the "environment configuration complete" message, run `python main.py` to start.

**Option 2: Manual install (Python 3.11 already available)**

```bash
pip install -r requirements.txt
python main.py
```

**Option 3: Source frontend (`AI-GZT-v2`)**

```bash
cd AI-GZT-v2
npm install
npm run build    # generates dist/ for distribution
```

On first launch, open **Settings** to configure a model API (or choose a local model) and set the repository directory.

> 💡 On first run of an unsigned installer, Windows SmartScreen may appear — click **"More info" → "Run anyway"**. This is normal for unsigned software. Video editing and format conversion depend on `bin/ffmpeg.exe` / `ffprobe.exe`; source users must download the vector model files into `gte-small-zh/` — if missing, RAG degrades gracefully without affecting other features.

## 5. Project Structure

```
AI智能助手/
├── main.py                  # Application entry point
├── api_server.py            # Backend API hub (HTTP / SSE, OpenAI-compatible)
├── orchestrator.py          # Task state recording (main-controller-driven flow + exception fallback)
├── model_registry.py        # 9-slot model client registry
├── llm_client.py            # Unified model calling client
├── rag_manager.py           # Private RAG knowledge base
├── msg_ledger.py            # Message ledger for the main controller and secondary models
├── context_compactor_tokens.py # Token-pressure context compaction
├── tool_registry.py         # Tool registry (per-slot enablement)
├── mcp_client.py / mcp_manager.py # MCP persistent sessions and discovery
├── tool_recipes.py          # Tool recipes (recipe__<name>)
├── backup_service.py        # Unified .ai_backup + shadow Git
├── schedule_tools.py        # AI scheduling tools
├── desktop_tools.py         # Desktop / screenshot / WeChat tools
├── media_reader.py          # Media reading foundation
├── asr_engine.py            # Speech recognition inference
├── asr_manager.py           # ASR model file management
├── download_manager.py      # General-purpose download component
├── tools/                   # Editing utilities and more
├── plugins/                 # Plugins (installed on demand from the marketplace)
├── plugin_templates/        # Plugin templates (3 types)
└── AI-GZT-v2/               # Vue3 frontend workbench
```
## 6. Configuration

Configuration files live in the project root and can all be edited visually on the **Settings** page:

| File | Description |
|---|---|
| `config.json` | Server port, repository path, chat rounds, theme, RAG parameters, forbidden directories, etc. |
| `models_config.json` | Definitions and runtime parameters for the 9 model slots (generated by copying `models_config.example.json`) |
| `system_prompt_config.json` | System prompt switches and content |

> `*.example.json` are sample templates shipped with the package; user configs are copied from them.

## 7. FAQ

- **SmartScreen blue prompt on first run**: normal for unsigned software — click **"More info" → "Run anyway"**.
- **RAG not working**: usually a missing vector dependency or vector model file; the installer bundles them, and source editions degrade gracefully without affecting other features. Legacy memory pages and the vector memory store have been removed; chat context is managed by the message ledger.
- **Video editing / format conversion unavailable**: they depend on `bin/ffmpeg.exe` / `ffprobe.exe`; the installer bundles them, and source editions require you to download and place them.

## 8. Changelog Summary

See [CHANGELOG.md](CHANGELOG.md) for the full change history.

- **V2.0**: multi-model interaction architecture launched (main controller + 9-slot collaboration); the frontend was fully replaced with the Vue3 workbench; the model registry and media-reading capabilities were added.
- **Later updates**: added a fully-external-dependencies packaging edition; fixed the dispatch window occasionally not showing and not closing after abnormal termination.
## 9. License · Contributing · Disclaimer

This project is open-sourced under the **Apache License 2.0**; see [LICENSE](LICENSE) for the full text. Redistributions must retain the copyright notice and the LICENSE file.

- **Contributing**: see [CONTRIBUTING.md](CONTRIBUTING.md) — issues, documentation improvements and pull requests are welcome.
- **Repositories**: Gitee (primary) <https://gitee.com/chen-bohan3000/ai-gzt> ｜ GitHub (mirror) <https://github.com/cbhoooo-jpg/AI-GZT>.
- **Contact**: 602477958@qq.com.

## Plugin Development

Plugins are **installed on demand from the plugin marketplace** into the `plugins/` directory (not bundled with the installer); they can also be placed manually. Each plugin contains `main.py` + `plugin.json`. Three standard templates are provided under `plugin_templates/` (AIGC generation / information collection / local operation).

## Disclaimer

The software is provided "as is", and the author is not liable for any direct or indirect loss caused by its use. Please comply with local laws and regulations, and do not use this tool for any illegal purpose.