# AI智能助手工作台前端（AI-GZT-v2）

> AI智能助手桌面工作台的 Web 前端，基于 Vue3 + TypeScript + Vite 构建，共 33 个页面组件。

## 一、项目说明

本目录是 AI智能助手工作台的**前端工程**，提供对话主界面、9 槽位模型配置、工具管理、文件仓库、插件市场、定时任务与执行报告、统一备份、统计看板、操作日志、系统设置等全部人机交互界面；旧记忆页面已移除。构建产物打入桌面端安装包，由主程序内置的本地服务提供数据支持。

## 二、技术栈

| 层 | 技术 | 说明 |
|---|---|---|
| 框架 | Vue 3 | 组合式 API（`<script setup>`） |
| 路由 | Vue Router 4 | 懒加载 + 404 通配兜底 |
| 构建 | Vite 5 | 含 `@vitejs/plugin-vue` |
| 语言 | TypeScript 5 | 类型检查（`vue-tsc --noEmit`） |

## 三、快速开始

```bash
npm install      # 安装依赖（首次运行前执行一次）
npm run dev      # 启动开发服务器（默认 http://localhost:5173）
npm run build    # 类型检查 + 生产打包（输出 dist/）
npm run preview  # 本地预览打包结果
```

## 四、目录结构

| 路径 | 说明 |
|---|---|
| `src/views/` | 页面组件（33 个 .vue，路由懒加载按需拉取） |
| `src/layouts/` | 布局组件（5 个） |
| `src/components/` | 可跨页面复用的片段组件 |
| `src/api/` | 接口封装（`request.ts` / `orch.ts` / `model.ts` / `draft.ts`） |
| `src/router/draft.ts` | 路由表（34 条路由，含懒加载与 404 兜底） |
| `public/assets/` | 图片 / 图标等静态资源 |
| `src/App.vue` | 根组件（挂 router-view + 全局盒模型复位） |

## 五、接口对接

- 后端接口由主程序内置的本地服务提供（兼容 OpenAI 标准接口）；
- 统一请求封装见 `src/api/request.ts`，编排 / 模型接口分别见 `orch.ts` / `model.ts`；
- 开发环境下请在 `vite.config.ts` 中配置后端代理地址。

## 六、常见问题

| 问题 | 处理方式 |
|---|---|
| 改开发端口 | `vite.config.ts` 的 `server.port`（或 `npm run dev -- --port 3000`） |
| 换后端地址 | 在 `src/api/request.ts` 统一调整接口基地址 |
| 页面不加载 | 检查 `src/router/draft.ts` 中 `path` 与 URL 是否一致 |