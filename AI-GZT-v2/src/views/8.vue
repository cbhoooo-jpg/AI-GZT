<!--
  页面《8》　路由:/8（8）
  项目:未命名项目　导出时间:2026-10-06T15:46:36.906Z
  [AI-FILL] 本文件为低代码平台生成的骨架，所有 [AI-FILL] 标记处需由 AI / 开发者补全真实逻辑。
-->
<template>
  <LayoutPageO0x2f>
  <div class="box-div-6hjel">
    <div class="box-div-12cke">
      <div class="box-div-0gp97">
        <span class="box-span-6epxs"></span>
        <span class="box-span-8eijf">插件管理</span>
        <!-- 【FIX-PLUGINPAGE-TABS-001】取消「插件模版」tab；新增「MCP 工具」tab（本地切换，【FIX-NAV-REMOVE25-001】插件模版页与路由已删除） -->
        <button class="box-button-bioqf" type="button" @click="switchTab('plugins')" :class="{ 'lc-nav-active': activeTab === 'plugins' }">已装插件</button>
        <button class="box-button-ao38r" type="button" @click="switchTab('mcp')" :class="{ 'lc-nav-active': activeTab === 'mcp' }">MCP 工具</button>
        <button class="box-button-3e8l5" type="button" @click="goPage15()" :class="{ 'lc-nav-active': route.path === '/1-5' }">插件市场</button>
      </div>
      <div class="box-div-gvzko">
        <!-- 【FIX-PLUGINPAGE-TABS-001】已装插件区块随 tab 切换显隐 -->
        <div v-show="activeTab === 'plugins'" class="box-div-hylnf">
          <div class="box-div-ubhxi">
            <div class="box-div-kdr26">
              <h3 class="box-h3-s1cid">已装插件</h3>
              <div class="pl-head-btns">
                <button class="box-button-voq47" type="button" @click="triggerZipImport">上传ZIP安装</button>
                <button class="pl-btn pl-btn-plain" type="button" @click="triggerFolderImport">上传文件夹安装</button>
                <input ref="zipInputRef" type="file" accept=".zip" class="pl-hidden-input" @change="handleZipImport" />
                <input ref="folderInputRef" type="file" webkitdirectory directory multiple class="pl-hidden-input" @change="handleFolderImport" />
              </div>
            </div>
            <!-- 【FIX-PLUGINPAGE-TABS-001】Git 安装栏已从页面移除（后端 plugin_install_git 工具保留，AI 仍可调用） -->
            <p class="pl-sub pl-env-hint">提示：manifest（plugin.json）里声明了依赖 requires 的插件需要系统 Python —— 打包态没有内嵌解释器，会自动查找 PATH / %LOCALAPPDATA%\Programs\Python；找不到时请用环境变量 AIGZT_PLUGIN_PYTHON 指定 python.exe。纯标准库插件不建环境。</p>
            <div class="box-div-gro4u"></div>
            <div class="box-div-vd5lx">
              <div v-for="plugin in installedPlugins" :key="plugin.plugin_id" class="pl-card">
                <div class="pl-card-head">
                  <div class="pl-card-title">
                    <span class="pl-icon">🧩</span>
                    <div>
                      <h4 class="pl-name">{{ plugin.name }}</h4>
                      <p class="pl-sub">v{{ plugin.version }} · 作者:{{ plugin.author }} · {{ plugin.runtime || 'python' }} · 来源:{{ (plugin.source && plugin.source.type) || '未知' }}</p>
                    </div>
                  </div>
                  <span class="pl-badge" :class="plugin.enabled ? 'is-on' : 'is-off'">{{ plugin.enabled ? '启用' : '已禁用' }}</span>
                </div>
                <!-- 【FIX-PLUGIN-CARD-002】描述固定 2 行省略，悬停 title 看全文（不撑高卡片） -->
                <p class="pl-desc" :title="plugin.description">{{ plugin.description }}</p>
                <p class="pl-audit" :title="auditTitle(plugin)">
                  审查:<span :class="'pl-audit-status is-' + auditKey(plugin)">{{ auditLabel(plugin) }}</span>
                  <span v-if="auditFindings(plugin)" class="pl-audit-count">· {{ auditFindings(plugin) }} 条发现</span>
                </p>
                <!-- 【FIX-PLUGIN-CARD-002】环境行:有环境=env_NNN · N 项依赖；无环境=纯标准库（悬停看依赖明细） -->
                <p class="pl-env-line" :title="envTitle(plugin)">
                  <span class="pl-env-badge" :class="plugin.env_name ? 'is-env' : 'is-stdlib'">{{ plugin.env_name ? plugin.env_name + ' · ' + (plugin.env_req_count || 0) + ' 项依赖' : '纯标准库' }}</span>
                </p>
                <div class="pl-perms">
                  <span v-for="(p, pi) in visiblePerms(plugin)" :key="pi" class="pl-perm">{{ p }}</span>
                  <span v-if="permOverflow(plugin) > 0" class="pl-perm pl-perm-more" :title="allPerms(plugin).join('、')">+{{ permOverflow(plugin) }}</span>
                </div>
                <div class="pl-actions">
                  <button v-if="plugin.enabled" class="pl-btn" type="button" @click="operatePlugin(plugin.plugin_id, 'disable')">禁用</button>
                  <button v-else class="pl-btn" type="button" @click="operatePlugin(plugin.plugin_id, 'enable')">启用</button>
                  <button class="pl-btn pl-btn-danger" type="button" @click="operatePlugin(plugin.plugin_id, 'uninstall')">卸载</button>
                  <button class="pl-btn" type="button" @click="openPluginConfig(plugin.plugin_id)">配置</button>
                  <button class="pl-btn" type="button" @click="auditPlugin(plugin.plugin_id)">审查</button>
                  <button v-for="action in (plugin.actions || [])" :key="action.key" class="pl-btn" type="button" @click="executePluginAction(plugin.plugin_id, action.key)">
                    {{ action.label }}
                  </button>
                </div>
              </div>
              <div v-if="installedPlugins.length === 0" class="pl-empty">暂无已安装插件</div>
            </div>
          </div>
        </div>

        <!-- 【FIX-PLUGINPAGE-TABS-001】MCP 工具 tab（服务列表 + 工具数）
             【FIX-NAV-CONSIST-001】行结构/输入框宽度/按钮尺寸对齐原系统配置页 MCP 区块（tm-* 样式） -->
        <div v-show="activeTab === 'mcp'" class="box-div-hylnf">
          <div class="box-div-ubhxi">
            <div class="box-div-kdr26">
              <h3 class="box-h3-s1cid">MCP 工具</h3>
              <div class="pl-head-btns">
                <button class="pl-btn" type="button" @click="loadMcpServers">刷新工具数</button>
              </div>
            </div>
            <p class="pl-sub">MCP 服务由本地进程提供；保存后生效，修改配置会清空 MCP 工具缓存。</p>
            <div class="tm-mcp-wrap">
              <div v-for="(srv, idx) in mcpServers" :key="idx" class="tm-card">
                <div class="tm-row">
                  <input class="tm-input" v-model="srv.name" placeholder="名称（英文，如 playwright）" style="width: 220px;" />
                  <input class="tm-input" v-model="srv.command" placeholder="命令（如 npx）" style="flex: 1;" />
                  <label class="tm-check"><input type="checkbox" v-model="srv.enabled" /> 启用</label>
                  <span class="pl-badge" :class="srv.toolCount > 0 ? 'is-on' : 'is-off'">工具 {{ srv.toolCount }}</span>
                </div>
                <div class="tm-row">
                  <input class="tm-input" v-model="srv.argsText" placeholder="参数（空格分隔）" style="flex: 1;" />
                  <button class="tm-btn-plain" type="button" @click="testMcp(srv)">测试连接</button>
                  <button class="tm-btn-plain" type="button" @click="removeMcp(idx)">删除</button>
                </div>
              </div>
              <div v-if="mcpServers.length === 0" class="pl-empty">暂无 MCP 服务</div>
              <div class="tm-row">
                <button class="tm-btn" type="button" @click="addMcp">新增服务</button>
                <button class="tm-btn" type="button" @click="saveMcp">保存 MCP</button>
                <button class="tm-btn" type="button" @click="addPlaywrightPreset">添加 Playwright 预设</button>
                <span v-if="mcpTip" class="pl-mcp-tip">{{ mcpTip }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- 插件配置弹窗 -->
        <div v-if="configVisible" class="pl-modal-mask" @click.self="closePluginConfig">
          <div class="pl-modal">
            <div class="pl-modal-header">
              <span class="pl-modal-title">插件配置</span>
              <span class="pl-modal-close" @click="closePluginConfig">×</span>
            </div>
            <div class="pl-modal-body">
              <div v-if="configLoading" style="text-align: center; padding: 30px 0; color: #999;">加载配置中...</div>
              <template v-else>
                <div v-if="configDefinition.length === 0" style="text-align: center; padding: 30px 0; color: #999;">该插件无需配置参数</div>
                <div v-for="item in configDefinition" :key="item.key" class="pl-form-item">
                  <label class="pl-form-label">{{ item.label }}<span v-if="item.required" class="pl-required">*</span></label>
                  <input v-if="item.type === 'input'" class="pl-form-input" type="text" v-model="configForm[item.key]" :placeholder="item.placeholder || ''" />
                  <input v-else-if="item.type === 'password'" class="pl-form-input" type="password" v-model="configForm[item.key]" :placeholder="item.placeholder || ''" />
                  <input v-else-if="item.type === 'number'" class="pl-form-input" type="number" v-model.number="configForm[item.key]" />
                  <textarea v-else-if="item.type === 'textarea'" class="pl-form-input pl-form-textarea" v-model="configForm[item.key]" :placeholder="item.placeholder || ''"></textarea>
                  <label v-else-if="item.type === 'switch' || item.type === 'boolean'" class="pl-switch">
                    <input type="checkbox" v-model="configForm[item.key]" />
                    <span class="pl-switch-slider"></span>
                  </label>
                  <select v-else-if="item.type === 'select'" class="pl-form-input" v-model="configForm[item.key]">
                    <option v-for="opt in (item.options || [])" :key="typeof opt === 'string' ? opt : opt.value" :value="typeof opt === 'string' ? opt : opt.value">
                      {{ typeof opt === 'string' ? opt : opt.label }}
                    </option>
                  </select>
                  <input v-else class="pl-form-input" type="text" v-model="configForm[item.key]" :placeholder="item.placeholder || ''" />
                  <p v-if="item.description" class="pl-form-tip">{{ item.description }}</p>
                </div>
              </template>
            </div>
            <div class="pl-modal-footer">
              <button class="pl-btn pl-btn-plain" type="button" @click="closePluginConfig">取消</button>
              <button v-if="configSupportTest" class="pl-btn pl-btn-plain" type="button" @click="testPluginConnection">测试连接</button>
              <button class="pl-btn pl-btn-primary" type="button" @click="savePluginConfig(false)">保存配置</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import { get, post } from '@/api/request'

/** 路由实例:由导航按钮的点击跳转使用（第 18 批自动生成） */
const router = useRouter()
/** 当前路由:由导航按钮的「当前页」高亮判定使用（第 69 批自动生成） */
const route = useRoute()

/** 第 18 批:导航按钮自动生成的页面跳转（导出即用，改交互时改此处） */
function goPage8() {
  router.push('/8')
}

function goPage15() {
  router.push('/1-5')
}

/** 【FIX-PLUGINPAGE-TABS-001】页内 tab 状态（已装插件 / MCP 工具）；插件模板 tab 已取消
 *  【FIX-NAV-CONSIST-001】以 route.query.tab 为唯一 tab 源：外页（Layout8 顶部「MCP 工具」）
 *  跳 /8?tab=mcp 直接落到 MCP tab；切换 tab 时同步写回/清除 query。 */
type PluginTab = 'plugins' | 'mcp'
const activeTab = ref<PluginTab>(route.query.tab === 'mcp' ? 'mcp' : 'plugins')
function switchTab(tab: PluginTab) {
  activeTab.value = tab
  if (tab === 'mcp') {
    loadMcpServers()
    if (route.query.tab !== 'mcp') router.replace({ path: '/8', query: { ...route.query, tab: 'mcp' } })
  } else if (route.query.tab) {
    const q: Record<string, any> = { ...route.query }
    delete q.tab
    router.replace({ path: '/8', query: q })
  }
}
/** 外页带 query 进入 /8 时同步切换 tab（同一路由内 query 变更不重新挂载组件） */
watch(() => route.query.tab, (t) => {
  const next: PluginTab = t === 'mcp' ? 'mcp' : 'plugins'
  if (activeTab.value !== next) {
    activeTab.value = next
    if (next === 'mcp') loadMcpServers()
  }
})
onMounted(() => {
  if (activeTab.value === 'mcp') loadMcpServers()
})

/** MCP 服务条目（与后端 /api/mcp/servers_detail 对齐） */
interface McpServerItem {
  name: string
  command: string
  argsText: string
  enabled: boolean
  toolCount: number
  _raw?: any
}
const mcpServers = ref<McpServerItem[]>([])
const mcpTip = ref('')

/** 加载 MCP 服务列表（带工具数） */
async function loadMcpServers() {
  try {
    const data = await get<Array<any>>('/api/mcp/servers_detail')
    mcpServers.value = (Array.isArray(data) ? data : []).map((x) => ({
      name: x.name || '',
      command: x.command || '',
      argsText: Array.isArray(x.args) ? x.args.join(' ') : '',
      enabled: x.enabled !== false,
      toolCount: Number(x.tool_count || 0),
      _raw: x,
    }))
  } catch (e) {
    console.error('加载 MCP 配置失败', e)
  }
}

/** 新增一条空的 MCP 服务 */
function addMcp() {
  mcpServers.value.push({ name: '', command: '', argsText: '', enabled: true, toolCount: 0, _raw: {} })
}

/** 【FIX-NAV-CONSIST-001】添加 Playwright 预设（与原系统配置页同一行为：默认不启用，需手动勾选） */
function addPlaywrightPreset() {
  mcpServers.value.push({
    name: 'playwright', command: 'npx', argsText: '@playwright/mcp@latest',
    enabled: false, toolCount: 0, _raw: { preset: 'playwright' },
  })
}

/** 保存 MCP 服务（删除时也调它） */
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

/** 删除一条 MCP 服务（删完即保存） */
async function removeMcp(idx: number) {
  const s = mcpServers.value[idx]
  if (!s) return
  if (!window.confirm(`删除 MCP 服务「${s.name || '(未命名)'}」？`)) return
  mcpServers.value.splice(idx, 1)
  await saveMcp()
}

/** 测试单个 MCP 服务连接 */
async function testMcp(srv: McpServerItem) {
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


/** 插件自定义操作按钮结构 */
interface PluginAction {
  key: string
  label: string
  icon?: string
  type?: string
}

/** 已安装插件结构（与后端 /api/plugin/list 返回的 installed 项对齐） */
interface InstalledPlugin {
  plugin_id: string
  name: string
  version: string
  author: string
  description: string
  enabled: boolean
  permissions?: string[]
  runtime?: string
  capabilities?: string[]
  source?: { type?: string }
  audit?: { status?: string; ts?: string; version?: string; findings?: Array<{ level?: string; message?: string }> }
  actions?: PluginAction[]
  /** 【FIX-PLUGIN-CARD-002】环境字段（后端 /api/plugin/list 新增）:无环境时 env_name=""、env_req_count=0、requires=[] */
  env_name?: string
  env_req_count?: number
  requires?: string[]
}

/** 配置项定义（与后端 /api/plugin/config 返回的 config_definition 项对齐） */
interface ConfigItem {
  key: string
  label: string
  type: string
  default?: unknown
  placeholder?: string
  required?: boolean
  description?: string
  options?: Array<string | { value: string; label: string }>
}


/** 【FIX-PLUGIN-CARD-002】标签区最多显示的个数，其余折叠为 +N（悬停 +N 看完整列表） */
const MAX_PERM_TAGS = 3
/** 权限 + 能力合并成一列（能力带前缀区分） */
function allPerms(p: InstalledPlugin): string[] {
  const list: string[] = []
  for (const x of (p.permissions || [])) list.push(String(x))
  for (const c of (p.capabilities || [])) list.push('能力:' + String(c))
  return list
}
function visiblePerms(p: InstalledPlugin): string[] {
  return allPerms(p).slice(0, MAX_PERM_TAGS)
}
function permOverflow(p: InstalledPlugin): number {
  return Math.max(0, allPerms(p).length - MAX_PERM_TAGS)
}
/** 【FIX-PLUGIN-CARD-002】环境行悬停明细:有环境列 requires，无环境说明纯标准库 */
function envTitle(p: InstalledPlugin): string {
  if (!p.env_name) return '纯标准库插件:plugin.json 的 requires 为空，不建依赖环境'
  const reqs = p.requires || []
  return reqs.length
    ? p.env_name + '（' + reqs.length + ' 项依赖）:\n' + reqs.join('\n')
    : p.env_name + '（' + (p.env_req_count || 0) + ' 项依赖）'
}
const installedPlugins = ref<InstalledPlugin[]>([])
const zipInputRef = ref<HTMLInputElement | null>(null)
const folderInputRef = ref<HTMLInputElement | null>(null)

const configVisible = ref(false)
const configLoading = ref(false)
const configPluginId = ref('')
const configDefinition = ref<ConfigItem[]>([])
const configForm = ref<Record<string, any>>({})
const configSupportTest = ref(false)

/** 加载已安装插件列表 */
async function loadPlugins() {
  try {
    const data = await get<{ installed: InstalledPlugin[] }>('/api/plugin/list')
    installedPlugins.value = data.installed || []
  } catch (e) {
    console.error('加载插件列表失败', e)
  }
}

/** 触发 ZIP 文件选择 */
function triggerZipImport() {
  zipInputRef.value?.click()
}

/** 触发文件夹选择 */
function triggerFolderImport() {
  folderInputRef.value?.click()
}

/** 上传 ZIP 插件包安装 */
async function handleZipImport(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (!file.name.endsWith('.zip')) {
    window.alert('请选择zip格式的插件压缩包')
    input.value = ''
    return
  }
  const formData = new FormData()
  formData.append('plugin_file', file)
  try {
    const res = await fetch('/api/plugin/install/local', { method: 'POST', body: formData })
    const data = await res.json()
    if (data.code === 200) {
      window.alert('插件安装成功')
      loadPlugins()
    } else {
      window.alert(data.msg || '安装失败')
    }
  } catch (err) {
    console.error('ZIP 安装失败', err)
    window.alert('上传失败，请检查服务是否正常')
  }
  input.value = ''
}

/** 上传文件夹安装 */
async function handleFolderImport(e: Event) {
  const input = e.target as HTMLInputElement
  const files = input.files
  if (!files || files.length === 0) return
  const firstFile = files[0]
  const pluginName = firstFile.webkitRelativePath.split('/')[0]
  const formData = new FormData()
  formData.append('plugin_name', pluginName)
  for (let i = 0; i < files.length; i++) {
    const file = files[i]
    const relativePath = file.webkitRelativePath.replace(pluginName + '/', '')
    formData.append(`file_${i}`, file)
    formData.append(`path_${i}`, relativePath)
  }
  formData.append('file_count', String(files.length))
  try {
    const res = await fetch('/api/plugin/install/folder', { method: 'POST', body: formData })
    const data = await res.json()
    if (data.code === 200) {
      window.alert('插件安装成功')
      loadPlugins()
    } else {
      window.alert(data.msg || '安装失败')
    }
  } catch (err) {
    console.error('文件夹安装失败', err)
    window.alert('上传失败，请检查服务是否正常')
  }
  input.value = ''
}

/** 启用 / 禁用 / 卸载 */
async function operatePlugin(pluginId: string, action: string) {
  if (action === 'uninstall' && !window.confirm('确定要卸载该插件吗？卸载后数据将无法恢复！')) return
  try {
    await post(`/api/plugin/${action}`, { plugin_id: pluginId })
    window.alert('操作成功')
    loadPlugins()
  } catch (e) {
    console.error('插件操作失败', e)
    window.alert('操作失败，请重试')
  }
}

/** 执行插件自定义操作 */
async function executePluginAction(pluginId: string, actionKey: string) {
  try {
    await post('/api/plugin/action', { plugin_id: pluginId, action_key: actionKey })
    window.alert('操作成功')
    loadPlugins()
  } catch (e) {
    console.error('执行操作失败', e)
    window.alert('操作执行失败，请检查服务是否正常')
  }
}


/** 执行插件权限审查 */
async function auditPlugin(pluginId: string) {
  try {
    // 【FIX-PLUGIN-AUDIT-POST-001】post() 只返回后端 data；前端取 data.report 显示报告全文
    const res: any = await post('/api/plugin/audit', { plugin_id: pluginId })
    const report = res && (res.report || res.msg) ? (res.report || res.msg) : '审查完成'
    window.alert(report)
    loadPlugins()
  } catch (e: any) {
    // 【FIX-PLUGIN-AUDIT-POST-001】不再吞掉真实错误，把原因带给用户便于排查
    const _msg = (e && (e.message || e.msg)) ? String(e.message || e.msg) : String(e)
    console.error('插件审查失败', e)
    window.alert('插件审查失败:' + _msg)
  }
}

/**
 * 【FIX-AUDIT-STALE-001】审查结果版本与插件当前版本不一致 → 旧结果失效，标「待重审」。
 * 判在前端:后端 /api/plugin/list 原样回传 audit（含 run_audit 写入的 version），
 * 比对无需新增接口；点「审查」按钮重跑后 audit.version 更新即自动恢复。
 * 注:旧审查记录可能没有 version 字段，此时按未变更处理（不误报）。
 */
function auditStale(plugin: InstalledPlugin): boolean {
  const v = plugin.audit?.version
  if (!v) return false
  return String(v) !== String(plugin.version || '')
}

function auditKey(plugin: InstalledPlugin) {
  if (auditStale(plugin)) return 'stale'
  const s = plugin.audit?.status
  if (s === 'passed') return 'passed'
  if (s === 'failed') return 'failed'
  if (s === 'warning') return 'warning'
  return 'pending'
}

function auditLabel(plugin: InstalledPlugin) {
  if (auditStale(plugin)) return '待重审'
  const s = plugin.audit?.status
  if (s === 'passed') return '通过'
  if (s === 'failed') return '失败'
  if (s === 'warning') return '有警告'
  return '未审查'
}

function auditFindings(plugin: InstalledPlugin) {
  return plugin.audit?.findings?.length || 0
}

function auditTitle(plugin: InstalledPlugin) {
  const f = plugin.audit?.findings || []
  const _head = auditStale(plugin)
    ? `审查结果对应版本 ${plugin.audit?.version}，当前版本 ${plugin.version}，请重新审查\n`
    : ''
  if (!f.length) return _head + '尚无审查发现'
  return _head + f.map((x) => `[${x.level || 'info'}] ${x.message || ''}`).join('\n')
}

/** 打开插件配置弹窗（读取磁盘最新配置，强制禁用浏览器缓存） */
async function openPluginConfig(pluginId: string) {
  configPluginId.value = pluginId
  configVisible.value = true
  configLoading.value = true
  configDefinition.value = []
  configForm.value = {}
  configSupportTest.value = false
  try {
    const res = await fetch(`/api/plugin/config?plugin_id=${pluginId}`, { cache: 'no-store' })
    const data = await res.json()
    if (data.code === 200) {
      configDefinition.value = data.data.config_definition || []
      configSupportTest.value = data.data.support_test === true
      const current = data.data.current_config || {}
      const form: Record<string, unknown> = {}
      configDefinition.value.forEach((item) => {
        if (item.type === 'button') return
        form[item.key] = current[item.key] !== undefined ? current[item.key] : item.default
      })
      configForm.value = form
    } else {
      window.alert(data.msg || '加载配置失败')
      closePluginConfig()
    }
  } catch (e) {
    console.error('加载配置失败', e)
    window.alert('加载配置失败，请检查服务是否正常')
    closePluginConfig()
  } finally {
    configLoading.value = false
  }
}

/** 关闭配置弹窗 */
function closePluginConfig() {
  configVisible.value = false
  configPluginId.value = ''
  configDefinition.value = []
  configForm.value = {}
}

/** 收集配置表单数据（按字段类型归一） */
function collectConfig(): Record<string, unknown> {
  const config: Record<string, unknown> = {}
  configDefinition.value.forEach((item) => {
    if (item.type === 'button') return
    const val = configForm.value[item.key]
    if (item.type === 'number') config[item.key] = Number(val)
    else if (item.type === 'switch' || item.type === 'boolean') config[item.key] = Boolean(val)
    else config[item.key] = val
  })
  return config
}

/** 保存插件配置（silent=true 时不关闭弹窗，供测试连接调用） */
async function savePluginConfig(silent: boolean) {
  if (!configPluginId.value) return
  try {
    await post('/api/plugin/config/save', { plugin_id: configPluginId.value, config: collectConfig() })
    if (!silent) {
      window.alert('配置保存成功')
      closePluginConfig()
    }
  } catch (e) {
    console.error('保存配置失败', e)
    window.alert('保存失败，请检查服务是否正常')
  }
}

/** 测试插件连接（先保存当前配置，确保使用最新值） */
async function testPluginConnection() {
  if (!configPluginId.value) return
  try {
    await savePluginConfig(true)
    await post('/api/plugin/test', { plugin_id: configPluginId.value })
    window.alert('连接测试成功')
  } catch (e) {
    console.error('测试连接失败', e)
    window.alert('连接测试失败，请检查配置是否正确')
  }
}

onMounted(loadPlugins)
</script>

<style scoped>
.box-div-6hjel {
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

.box-div-12cke {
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

.box-div-0gp97 {
  display: flex;
  flex-direction: row;
  gap: 6px;
  min-height: 40px;
  background-color: #ffffff;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  padding-top: 5px;
  padding-right: 12px;
  padding-bottom: 12px;
  padding-left: 12px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  height: 40px;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-start;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-6epxs {
  font-size: 18px;
  color: #1d2129;
  display: none;
  align-self: center;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-span-8eijf {
  font-size: 20px;
  font-weight: 600;
  color: #1d2129;
  text-align: center;
  align-self: center;
  margin-right: 12px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-bioqf {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 12px;
  padding-bottom: 6px;
  padding-left: 12px;
  text-align: center;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  border-color: #e5e6eb;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-3e8l5 {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 12px;
  padding-bottom: 6px;
  padding-left: 12px;
  text-align: center;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  border-color: #e5e6eb;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-ao38r {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 12px;
  padding-bottom: 6px;
  padding-left: 12px;
  text-align: center;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  border-color: #e5e6eb;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-gvzko {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 40px;
  background-color: #ffffff;
  box-shadow: none;
  padding-top: 0px;
  padding-right: 0px;
  padding-bottom: 0px;
  padding-left: 0px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  flex-grow: 1;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-hylnf {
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

.box-div-ubhxi {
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

.box-div-kdr26 {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  justify-content: space-between;
  align-items: center;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-h3-s1cid {
  font-size: 18px;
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

.box-button-voq47 {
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

.box-div-gro4u {
  width: 100%;
  height: 1px;
  background-color: #e5e6eb;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

/* 【FIX-PLUGIN-CARD-001】卡片收紧:一行 4 列（原 3 列），间距与内边距同步缩小以显示更多卡片 */
.box-div-vd5lx {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  align-content: start;
  gap: 10px;
  width: 100%;
  height: 320px;
  min-height: 0px;
  flex-grow: 1;
  overflow: auto;
  background-color: #ffffff;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  padding-top: 12px;
  padding-right: 12px;
  padding-bottom: 12px;
  padding-left: 12px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 13px;
}

/* 【FIX-PLUGIN-CARD-001】已装插件卡片:宽屏 4 列，窄窗口自动降级 3 / 2 / 1 列 */
@media (max-width: 1279px) {
  .box-div-vd5lx {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 1023px) {
  .box-div-vd5lx {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 767px) {
  .box-div-vd5lx {
    grid-template-columns: 1fr;
  }
}

/* ===== 插件管理样式（对齐旧页 web_plugin_market.html） ===== */
.pl-head-btns {
  display: flex;
  gap: 8px;
  align-items: center;
}
.pl-hidden-input {
  display: none;
}
.pl-audit {
  font-size: 12px;
  color: #86909c;
  margin: 0 0 8px;
}
.pl-audit-status {
  font-weight: 600;
}
.pl-audit-status.is-passed { color: #00b42a; }
.pl-audit-status.is-warning { color: #d97706; }
.pl-audit-status.is-failed { color: #f53f3f; }
.pl-audit-status.is-pending { color: #86909c; }
/* 【FIX-AUDIT-STALE-001】版本变更后旧审查结果失效 → 橙色「待重审」 */
.pl-audit-status.is-stale { color: #d97706; }
.pl-audit-count { margin-left: 4px; }
/* 【FIX-PLUGIN-CARD-001】卡片内边距/头部间距收紧（原 padding:16px、margin-bottom:10px） */
.pl-card {
  border: 1px solid #e5e6eb;
  border-radius: 8px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.pl-card:hover {
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
}
.pl-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 6px;
}
/* 【FIX-PLUGIN-CARD-001】图标 40→30、标题字号 16→14、间距 10→8 */
.pl-card-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pl-icon {
  width: 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #e8f1ff;
  border-radius: 6px;
  font-size: 16px;
}
.pl-name {
  font-size: 14px;
  font-weight: 600;
  color: #1f2329;
  margin: 0;
}
.pl-sub {
  font-size: 12px;
  color: #86909c;
  margin: 2px 0 0;
}
/* 【FIX-PLUGIN-CARD-001】徽标收紧（padding 2/10→1/8，字号 12→11） */
.pl-badge {
  padding: 1px 8px;
  border-radius: 12px;
  font-size: 11px;
}
.pl-badge.is-on {
  background: #e8ffea;
  color: #00b42a;
}
.pl-badge.is-off {
  background: #f2f3f5;
  color: #86909c;
}
/* 【FIX-PLUGIN-CARD-001】描述字号 13→12、行高 1.6→1.5、下间距 10→8 */
.pl-desc {
  font-size: 12px;
  color: #4e5969;
  line-height: 1.5;
  margin: 0 0 8px;
  flex-grow: 1;
  /* 【FIX-PLUGIN-CARD-002】固定 2 行、超出省略（全文走 :title），长描述不再撑高卡片 */
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
/* 【FIX-PLUGIN-CARD-001】标签区收紧（gap 6→4、下间距 12→8、标签字号 12→11） */
.pl-perms {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 8px;
}
.pl-perm {
  padding: 1px 6px;
  background: #f2f3f5;
  color: #4e5969;
  border-radius: 4px;
  font-size: 11px;
}
/* 【FIX-PLUGIN-CARD-002】标签折叠后的 +N 徽标 */
.pl-perm-more {
  background: #e8f1ff;
  color: #1677ff;
  cursor: help;
}
/* 【FIX-PLUGIN-CARD-002】环境行:一行高，超出省略，不换行撑高卡片 */
.pl-env-line {
  margin: 0 0 6px;
  font-size: 11px;
  line-height: 1.4;
  overflow: hidden;
}
.pl-env-badge {
  display: inline-block;
  max-width: 100%;
  padding: 1px 6px;
  border-radius: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: help;
}
.pl-env-badge.is-env {
  background: #e8f1ff;
  color: #1677ff;
}
.pl-env-badge.is-stdlib {
  background: #f2f3f5;
  color: #86909c;
}
/* 【FIX-PLUGIN-CARD-001】按钮区收紧:gap 8→6，按钮高 30→26、字号 13→12、横向内边距 14→10 */
.pl-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pl-btn {
  height: 26px;
  font-size: 12px;
  color: #4e5969;
  background: #ffffff;
  border: 1px solid #e5e6eb;
  border-radius: 6px;
  padding: 0 10px;
  cursor: pointer;
  transition: all 0.2s;
}
.pl-btn:hover {
  border-color: var(--primary);
  color: var(--primary);
}
.pl-btn-primary {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}
.pl-btn-primary:hover {
  background: #0e42d2;
  color: #ffffff;
}
.pl-btn-danger {
  border-color: #f53f3f;
  color: #f53f3f;
}
.pl-btn-danger:hover {
  background: #f53f3f;
  color: #ffffff;
}
.pl-btn-plain {
  color: #4e5969;
}
.pl-modal-mask {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 1000;
}
.pl-modal {
  background: #ffffff;
  border-radius: 10px;
  width: 560px;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
}
.pl-modal-header {
  padding: 16px 20px;
  border-bottom: 1px solid #e5e6eb;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.pl-modal-title {
  font-size: 16px;
  font-weight: 600;
  color: #1f2329;
}
.pl-modal-close {
  cursor: pointer;
  font-size: 22px;
  color: #86909c;
  line-height: 1;
}
.pl-modal-body {
  padding: 20px;
  overflow-y: auto;
  flex-grow: 1;
}
.pl-modal-footer {
  padding: 14px 20px;
  border-top: 1px solid #e5e6eb;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.pl-form-item {
  margin-bottom: 16px;
}
.pl-form-label {
  display: block;
  font-size: 13px;
  color: #4e5969;
  margin-bottom: 6px;
}
.pl-required {
  color: #f53f3f;
  margin-left: 2px;
}
.pl-form-input {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid #e5e6eb;
  border-radius: 6px;
  font-size: 13px;
  box-sizing: border-box;
  outline: none;
}
.pl-form-input:focus {
  border-color: var(--primary);
}
.pl-form-textarea {
  min-height: 70px;
  resize: vertical;
}
.pl-form-tip {
  font-size: 12px;
  color: #86909c;
  margin: 4px 0 0;
}
.pl-switch {
  position: relative;
  display: inline-block;
  width: 44px;
  height: 24px;
}
.pl-switch input {
  opacity: 0;
  width: 0;
  height: 0;
}
.pl-switch-slider {
  position: absolute;
  cursor: pointer;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: #e5e6eb;
  transition: 0.3s;
  border-radius: 24px;
}
.pl-switch-slider:before {
  content: "";
  position: absolute;
  height: 20px;
  width: 20px;
  left: 2px;
  bottom: 2px;
  background: #ffffff;
  transition: 0.3s;
  border-radius: 50%;
}
.pl-switch input:checked + .pl-switch-slider {
  background: var(--primary);
}
.pl-switch input:checked + .pl-switch-slider:before {
  transform: translateX(20px);
}

/* 已装插件空态:网格布局下跨满整行居中（对齐插件市场页空态表现） */
.pl-empty {
  grid-column: 1 / -1;
  text-align: center;
  color: #999;
  padding: 40px 0;
}

/* 【FIX-NAV-CONSIST-001】MCP 表单样式，对齐原系统配置页（1-4.vue）的 tm-* 观感 */
.tm-mcp-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 66%;
  width: 100%;
}
.tm-row {
  display: flex;
  gap: 10px;
  align-items: center;
  width: 100%;
}
.tm-card {
  border: 1px solid #e5e6eb;
  border-radius: 6px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #ffffff;
}
.tm-input {
  height: 32px;
  box-sizing: border-box;
  font-size: 14px;
  color: #1f2329;
  background-color: #ffffff;
  border: 1px solid #c9cdd4;
  border-radius: 4px;
  padding: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-btn {
  height: 32px;
  padding: 0 16px;
  font-size: 14px;
  color: #ffffff;
  background-color: var(--primary);
  border: none;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-btn-plain {
  height: 32px;
  padding: 0 12px;
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border: 1px solid #c9cdd4;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.tm-check {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 14px;
  white-space: nowrap;
}
.pl-mcp-tip {
  font-size: 12px;
  color: #86909c;
  margin-left: 4px;
}
</style>
