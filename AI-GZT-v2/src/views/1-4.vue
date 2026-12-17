<!--
  页面《2》　路由:/2-4（24）
  项目:未命名项目　导出时间:2026-10-06T15:46:36.906Z
  [AI-FILL] 本文件为低代码平台生成的骨架，所有 [AI-FILL] 标记处需由 AI / 开发者补全真实逻辑。
-->
<template>
  <LayoutPageO0x2f>
  <Layout4>
  <div class="box-div-zvafx">
    <div class="box-div-y2o29">
      <div class="box-div-8j9ko">
        <div class="tm-row tm-w66" style="align-items: center;">
          <h2 class="box-h2-3af74" style="margin: 0;">MCP 服务</h2>
          <button class="tm-btn" type="submit" @click="saveConfig" style="margin-left: auto;">保存配置</button>
        </div>
        <div class="tm-w66" style="display: flex; flex-direction: column; gap: 10px;">
          <div v-for="(srv, idx) in mcpServers" :key="idx" class="tm-card">
            <div class="tm-row">
              <input class="tm-input" v-model="srv.name" placeholder="名称（英文，如 playwright）" style="width: 220px;" />
              <input class="tm-input" v-model="srv.command" placeholder="命令（如 npx）" style="flex: 1;" />
              <label style="display: flex; align-items: center; gap: 4px; font-size: 14px; white-space: nowrap;">
                <input type="checkbox" v-model="srv.enabled" /> 启用
              </label>
            </div>
            <div class="tm-row">
              <input class="tm-input" v-model="srv.argsText" placeholder="参数（空格分隔）" style="flex: 1;" />
              <button class="tm-btn-plain" type="button" @click="testMcp(srv)">测试连接</button>
              <button class="tm-btn-plain" type="button" @click="removeMcp(idx)">删除</button>
            </div>
          </div>
          <div class="tm-row">
            <button class="tm-btn" type="button" @click="addMcp">新增服务</button>
            <button class="tm-btn" type="button" @click="saveMcp">保存 MCP</button>
            <button class="tm-btn" type="button" @click="addPlaywrightPreset">添加 Playwright 预设</button>
            <span style="font-size: 12px; color: #86909c;">{{ mcpTip }}</span>
          </div>
        </div>
        <div class="tm-row" style="margin-top: 8px;">
          <h2 class="box-h2-3af74" style="margin: 0;">网页搜索</h2>
        </div>
        <div style="display: flex; flex-direction: column; gap: 10px;">
          <div class="tm-row">
            <p style="width: 110px; font-size: 14px; color: #4e5969;">搜索源</p>
            <select class="tm-input" v-model="config.web_search.provider">
              <option value="auto">自动（DeepSeek 优先）</option>
              <option value="deepseek">DeepSeek 官方</option>
              <option value="bing">Bing</option>
              <option value="baidu">百度</option>
              <option value="ddg">DuckDuckGo</option>
            </select>
          </div>
          <div class="tm-row">
            <p style="width: 110px; font-size: 14px; color: #4e5969;">API Key</p>
            <input class="tm-input" type="password" v-model="config.web_search.api_key" placeholder="留空 = 自动复用 DeepSeek 模型槽位的 Key" />
          </div>
          <div class="tm-row">
            <p style="width: 110px; font-size: 14px; color: #4e5969;">API 地址</p>
            <input class="tm-input" v-model="config.web_search.base_url" placeholder="https://api.deepseek.com" />
          </div>
          <p style="font-size: 12px; color: #86909c;">保存后生效；修改配置会清空 MCP 工具缓存。</p>
        </div>
        <div class="tm-row" style="margin-top: 8px;">
          <h2 class="box-h2-3af74" style="margin: 0;">工具配方</h2>
        </div>
        <div class="tm-w66" style="display: flex; flex-direction: column; gap: 10px;">
          <div v-for="r in recipeList" :key="r.name" class="tm-card">
            <div class="tm-row" style="flex-wrap: wrap;">
              <b style="font-size: 14px;">{{ r.name }}</b>
              <span style="font-size: 12px; color: #86909c;">参数：{{ Object.keys(r.params || {}).join(', ') || '无' }}</span>
              <span style="margin-left: auto; display: flex; gap: 10px; align-items: center;">
                <label style="font-size: 14px; display: flex; gap: 4px; align-items: center;">
                  <input type="checkbox" :checked="r.enabled !== false" @change="toggleRecipe(r)" /> 启用
                </label>
                <button class="tm-btn-plain" type="button" @click="r._show = !r._show">{{ r._show ? '收起' : '查看步骤' }}</button>
                <button class="tm-btn-plain" type="button" @click="deleteRecipe(r)">删除</button>
              </span>
            </div>
            <div style="font-size: 14px; color: #4e5969;">{{ r.description }}</div>
            <pre v-if="r._show" style="font-size: 12px; background: #f7f8fa; padding: 8px; overflow: auto; max-height: 220px; border-radius: 4px;">{{ JSON.stringify(r.steps, null, 2) }}</pre>
          </div>
          <p v-if="!recipeList.length" style="font-size: 14px; color: #86909c;">暂无配方</p>
          <p style="font-size: 12px; color: #86909c;">配方由主控自建或内置提供；停用后模型不再看到该工具。</p>
        </div>
      </div>
    </div>
  </div>
  </Layout4>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { get, post } from '@/api/request'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import Layout4 from '@/layouts/Layout4.vue'

// 界面主题配置（与后端 config.json 字段对应）
const config = ref<Record<string, any>>({
  theme_primary_color: '#165DFF',
  show_debug_console: true,
  web_search: { provider: 'auto', api_key: '', base_url: 'https://api.deepseek.com' },
})

// 配色预设（色值口径与 web_settings.html 保持一致）
const presets: Record<string, string> = {
  classic: '#165DFF',
  pinkpurple: '#7C4DFF',
  cyan: '#0D8F8F',
  softpink: '#EE2AF1',
}

// 一键套用预设主色（仅改本地值，保存后由后端热更新外壳样式）
function applyPreset(name: string) {
  const color = presets[name]
  if (color) config.value.theme_primary_color = color
  // 【主题统一·L1-③ 断点2 修复】点预设按钮 → 立即调用 ThemeKit 实时预览:
  // 原实现只改本地 config.value，页面颜色不变，必须"保存配置"才生效（体验割裂）。
  // setPrimary(color) 会派生 hover/active/light/bg 等色阶并写入 :root 内联 style，
  // 由于内联 style 优先级高于 CSS 内 var() 引用，所有接令牌的地方（按钮/用户气泡/系统派发蓝字等）立刻跟随。
  // 用 (window as any) 绕过 vue-tsc 类型检查（ThemeKit 由 /static/theme.js 运行时挂载，TS 无声明）；
  // 用 ?. 可选调用，保证 theme.js 未加载时也不抛错（静默降级）。
  if (color) (window as any).ThemeKit?.setPrimary(color)
}

// 加载系统配置
async function loadConfig() {
  try {
    const data = await get<Record<string, any>>('/api/config/get')
    if (data) {
      config.value = { ...config.value, ...data }
    }
  } catch (e) {
    console.error('加载系统配置失败:', e)
  }
}

// 保存系统配置（提交完整 config，避免嵌套子对象被浅合并覆盖；后端对主题主色做热更新）
async function saveConfig() {
  try {
    await post('/api/config/set', { config: config.value })
    // 【主题统一·L1-④ 断点3 修复】保存成功后当前页立即生效:
    // 原实现只 POST 到后端，当前页颜色不变，要等 theme.js 的 4 秒跨窗轮询或手动刷新才生效。
    // setTheme({primary,bgPage,bgCard}) 一次性应用主色+界面底色+卡片底色，且会把主题写回
    // localStorage（theme.js init 内的缓存回写逻辑），下次刷新首屏也不闪。
    // 同 L1-③:用 (window as any) + ?. 兼容 vue-tsc 类型检查与 theme.js 未加载场景。
    ;(window as any).ThemeKit?.setTheme({ primary: config.value.theme_primary_color })
    console.log('界面主题配置保存成功')
  } catch (e) {
    console.error('保存界面主题配置失败:', e)
  }
}

// ---------------- MCP 服务管理 ----------------
const mcpServers = ref<Array<{ name: string; command: string; argsText: string; enabled: boolean; _raw?: any }>>([])
const recipeList = ref<Array<any>>([])
async function loadRecipes() {
  try {
    const data = await get<any[]>('/api/recipes/list')
    recipeList.value = (Array.isArray(data) ? data : []).map((r) => ({ ...r, _show: false }))
  } catch (e) { console.error('加载配方失败', e) }
}
async function toggleRecipe(r: any) {
  try { await post('/api/recipes/enable', { name: r.name, enabled: r.enabled === false }) ; await loadRecipes() } catch (e) { console.error(e) }
}
async function deleteRecipe(r: any) {
  if (!confirm(`删除配方 ${r.name}？`)) return
  try { await post('/api/recipes/delete', { name: r.name }); await loadRecipes() } catch (e) { console.error(e) }
}
const mcpTip = ref('')

async function loadMcpServers() {
  try {
    const data = await get<Array<any>>('/api/mcp/servers')
    mcpServers.value = (Array.isArray(data) ? data : []).map((x) => ({
      name: x.name || '',
      command: x.command || '',
      argsText: Array.isArray(x.args) ? x.args.join(' ') : '',
      enabled: x.enabled !== false,
      _raw: x,
    }))
  } catch (e) {
    console.error('加载 MCP 配置失败', e)
  }
}

function addMcp() {
  mcpServers.value.push({ name: '', command: '', argsText: '', enabled: true, _raw: {} })
}

async function removeMcp(idx: number) {
  const s = mcpServers.value[idx]
  if (!s) return
  if (!confirm(`删除 MCP 服务「${s.name || '(未命名)'}」？`)) return
  mcpServers.value.splice(idx, 1)
  await saveMcp()
}

function addPlaywrightPreset() {
  mcpServers.value.push({ name: 'playwright', command: 'npx', argsText: '@playwright/mcp@latest', enabled: false, _raw: { preset: 'playwright' } })
}

async function testMcp(srv: { name: string; command: string; argsText: string; enabled: boolean; _raw?: any }) {
  mcpTip.value = '测试中…'
  try {
    const data: any = await post('/api/mcp/test', {
      name: srv.name,
      command: srv.command,
      args: srv.argsText.split(/\s+/).filter(Boolean),
      env: srv._raw?.env || {},
      enabled: true,
    }, 60000)
    mcpTip.value = `连接成功：${(Array.isArray(data) ? data : []).join(', ')}`
  } catch (e: any) {
    mcpTip.value = `失败：${e?.message || e}`
  }
}

async function saveMcp() {
  try {
    const payload = mcpServers.value.map((s) => ({
      ...(s._raw || {}),
      name: s.name.trim(),
      command: s.command.trim(),
      args: s.argsText.split(/\s+/).filter(Boolean),
      enabled: !!s.enabled,
    }))
    await post('/api/mcp/servers', { servers: payload })
    mcpTip.value = '已保存'
    await loadMcpServers()
  } catch (e: any) {
    mcpTip.value = `保存失败：${e?.message || e}`
  }
}

onMounted(async () => { await loadConfig(); await loadMcpServers(); await loadRecipes() })
</script>

<style scoped>
.box-div-gtt7h {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-gp5nv {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  flex-grow: 1;
  min-height: 0px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-rq2dh {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 40px;
  background-color: #ffffff;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  padding-top: 16px;
  padding-right: 16px;
  padding-bottom: 16px;
  padding-left: 16px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  flex-grow: 1;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-p9k4y {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  justify-content: space-between;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-h2-v4d5o {
  font-size: 20px;
  font-weight: 600;
  color: #1f2329;
  line-height: 1.4;
  margin-top: 0;
  margin-bottom: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-21a1q {
  height: 32px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border-style: none;
  padding-top: 6px;
  padding-right: 16px;
  padding-bottom: 6px;
  padding-left: 16px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-zfhzw {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  align-items: center;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-p-ozebc {
  font-size: 14px;
  color: #4e5969;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 134px;
  display: flex;
  justify-content: flex-end;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-input-7wsri {
  width: 146px;
  height: 32px;
  font-size: 14px;
  color: #1f2329;
  background-color: #ffffff;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  border-style: solid;
  border-color: #c9cdd4;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-138pe {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  align-items: center;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-p-nt5ps {
  font-size: 14px;
  color: #4e5969;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 134px;
  display: flex;
  justify-content: flex-end;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-0xsmx {
  height: 32px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border-style: none;
  padding-top: 6px;
  padding-right: 16px;
  padding-bottom: 6px;
  padding-left: 16px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-uolzp {
  height: 32px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border-style: none;
  padding-top: 6px;
  padding-right: 16px;
  padding-bottom: 6px;
  padding-left: 16px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-k67w3 {
  height: 32px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border-style: none;
  padding-top: 6px;
  padding-right: 16px;
  padding-bottom: 6px;
  padding-left: 16px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-eo2cy {
  height: 32px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border-style: none;
  padding-top: 6px;
  padding-right: 16px;
  padding-bottom: 6px;
  padding-left: 16px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-crong {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  justify-content: space-between;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-h2-lm5xz {
  font-size: 20px;
  font-weight: 600;
  color: #1f2329;
  line-height: 1.4;
  margin-top: 0;
  margin-bottom: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-i8ws9 {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  align-items: center;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-p-rybw1 {
  font-size: 14px;
  color: #4e5969;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 134px;
  display: flex;
  justify-content: flex-end;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-wjcx6 {
  display: flex;
  flex-direction: row;
  justify-content: flex-end;
  align-items: center;
  width: 44px;
  height: 24px;
  min-width: 44px;
  padding-left: 4px;
  padding-right: 4px;
  background-color: var(--primary);
  border-top-left-radius: 12px;
  border-top-right-radius: 12px;
  border-bottom-right-radius: 12px;
  border-bottom-left-radius: 12px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-jgb0g {
  width: 16px;
  height: 16px;
  min-width: 16px;
  max-width: 16px;
  background-color: #ffffff;
  border-top-left-radius: 50%;
  border-top-right-radius: 50%;
  border-bottom-right-radius: 50%;
  border-bottom-left-radius: 50%;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-p-eq6e0 {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 360px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-zvafx {
  display: flex; flex-direction: column; min-height: 100vh; border-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 14px; gap: 8px;
}
.box-div-y2o29 {
  display: flex; flex-direction: column; gap: 12px; width: 100%; flex-grow: 1; min-height: 0px; border-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 14px;
}
.box-div-8j9ko {
  display: flex; flex-direction: column; gap: 12px; min-height: 0px; overflow: auto;
  background-color: #ffffff; box-shadow: 0 4px 12px rgba(0,0,0,0.1);
  padding: 16px; border-radius: 8px; flex-grow: 1;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 14px;
}


.tm-input {
  width: 350px; height: 32px; box-sizing: border-box; font-size: 14px; color: #1f2329;
  background-color: #ffffff; border: 1px solid #c9cdd4; border-radius: 4px; padding: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-btn {
  height: 32px; padding: 0 16px; font-size: 14px; color: #ffffff; background-color: var(--primary);
  border: none; border-radius: 4px; cursor: pointer; white-space: nowrap;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-btn-plain {
  height: 32px; padding: 0 12px; font-size: 14px; color: #4e5969; background-color: #ffffff;
  border: 1px solid #c9cdd4; border-radius: 4px; cursor: pointer; white-space: nowrap;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-row { display: flex; gap: 10px; align-items: center; width: 100%; }
.tm-card { border: 1px solid #e5e6eb; border-radius: 6px; padding: 10px; display: flex; flex-direction: column; gap: 8px; background: #ffffff; }

.tm-w66 { width: 66%; max-width: 66%; }

</style>
