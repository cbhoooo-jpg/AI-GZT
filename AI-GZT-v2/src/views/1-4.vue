<!--
  页面《1》　路由:/1-4（14）
  项目:未命名项目　导出时间:2026-10-06T15:46:36.906Z
  [AI-FILL] 本文件为低代码平台生成的骨架，所有 [AI-FILL] 标记处需由 AI / 开发者补全真实逻辑。
-->
<template>
  <LayoutPageO0x2f>
  <Layout4>
  <div class="box-div-kv2jk">
    <div class="box-div-0e80i">
      <div class="box-div-x7aas">
        <div class="box-div-ik208">
          <h2 class="box-h2-826c9">记忆召回参数配置</h2>
          <button class="box-button-0p8ps" type="submit" @click="saveConfig">保存配置</button>
        </div>
        <div class="box-div-p6xx4">
          <p class="box-p-eowk9">记忆检索数</p>
          <input class="box-input-qqe6n" type="text" placeholder="请输入内容" v-model.number="config.recall_top_k" />
          <p class="box-p-6lh7v">相似度阈值</p>
          <input class="box-input-qxcsh" type="text" placeholder="请输入内容" v-model.number="config.similarity_threshold" />
        </div>
        <div class="box-div-8wim2">
          <p class="box-p-6xewv">检索触发阈值</p>
          <input class="box-input-01xzy" type="text" placeholder="请输入内容" v-model.number="config.recall_trigger_rounds" />
          <p class="box-p-wd191">超龄记忆上限(天)</p>
          <input class="box-input-3275e" type="text" placeholder="请输入内容" v-model.number="config.max_age_days" />
        </div>
        <div class="box-div-9l01r">
          <p class="box-p-y6es5">相对阈值余量</p>
          <input class="box-input-svweg" type="text" placeholder="请输入内容" v-model.number="config.relative_margin" />
          <p class="box-p-f9309">时间衰减档位(天)</p>
          <input class="box-input-7t6yv" type="text" placeholder="请输入内容" :value="numListToStr(config.time_decay_days)" @input="config.time_decay_days = strToNumList(($event.target as HTMLInputElement).value)" />
        </div>
        <div class="box-div-qlrr1">
          <p class="box-p-0hfq6">时间衰减惩罚</p>
          <input class="box-input-iz53z" type="text" placeholder="请输入内容" :value="numListToStr(config.time_decay_penalty)" @input="config.time_decay_penalty = strToNumList(($event.target as HTMLInputElement).value)" />
          <p class="box-p-142ph">多样性权重</p>
          <input class="box-input-u3ezi" type="text" placeholder="请输入内容" v-model.number="config.mmr_lambda" />
        </div>
        <div class="box-div-3mfbf">
          <h2 class="box-h2-8b3bv">向量环境检索检测</h2>
        </div>
        <div class="box-div-qkijc">
          <!-- 向量检索环境检测（对齐旧前端 web_settings.html L273-315；数据源 GET /api/memory/env_check） -->
          <div style="display: flex; align-items: center;">
            <span :style="{ padding: '4px 12px', borderRadius: '4px', fontSize: '13px', color: '#ffffff', backgroundColor: vectorEnv.current_mode === 'full' ? '#67C23A' : '#E6A23C' }">
              {{ vectorEnv.current_mode === 'full' ? '✅ 完整模式' : '⚠️ 降级模式' }}
            </span>
            <span style="margin-left: 12px; color: #606266; font-size: 14px;">Python版本: {{ vectorEnv.python_version }}</span>
          </div>
          <div style="display: flex; gap: 12px;">
            <span :style="{ padding: '2px 10px', borderRadius: '4px', fontSize: '12px', color: '#ffffff', backgroundColor: vectorEnv.torch_installed ? '#67C23A' : '#F56C6C' }">
              torch {{ vectorEnv.torch_installed ? '已安装' : '未安装' }}
            </span>
            <span :style="{ padding: '2px 10px', borderRadius: '4px', fontSize: '12px', color: '#ffffff', backgroundColor: vectorEnv.sentence_transformers_installed ? '#67C23A' : '#F56C6C' }">
              sentence_transformers {{ vectorEnv.sentence_transformers_installed ? '已安装' : '未安装' }}
            </span>
            <span :style="{ padding: '2px 10px', borderRadius: '4px', fontSize: '12px', color: '#ffffff', backgroundColor: vectorEnv.transformers_installed ? '#67C23A' : '#F56C6C' }">
              transformers {{ vectorEnv.transformers_installed ? '已安装' : '未安装' }}
            </span>
          </div>
          <div v-if="vectorEnv.current_mode === 'full'" style="color: #67C23A; font-size: 14px;">
            ✅ 向量检索功能已启用，记忆检索开启，RAG功能开启
          </div>
          <div v-else-if="!vectorEnv.torch_installed || !vectorEnv.sentence_transformers_installed || !vectorEnv.transformers_installed" style="color: #e6a23c; font-size: 14px;">
            ⚠️ 向量检索功能已禁用，当前仅保留元数据记忆。请安装以下依赖以启用完整模式:
            <div style="margin-top: 8px; padding: 8px; background-color: #fdf6ec; border-radius: 4px;">
              <div>1. 安装Python 3.11 (需与程序内置版本一致)</div>
              <div>2. 找到安装文件中的(Python和依赖安装.bat)文件双击运行会自动安装Python 3.11和相关依赖</div>
              <div>3. 安装完成后重启程序</div>
            </div>
          </div>
          <div v-else-if="!vectorEnv.model_installed" style="color: #e6a23c; font-size: 14px;">
            ⚠️ 向量检索功能已禁用，当前仅保留元数据记忆。依赖已安装，但未检测到本地中文语义向量模型文件。
            <div style="margin-top: 8px; padding: 8px; background-color: #fdf6ec; border-radius: 4px;">
              <div>1. 下载中文语义向量模型 gte-small-zh（含 pytorch_model.bin 等文件）</div>
              <div>2. 将模型文件放入程序目录下的 gte-small-zh 文件夹中</div>
              <div>3. 点击"重新检测"后关闭工作台重新启动后即可启用完整模式</div>
            </div>
          </div>
          <div v-else style="color: #e6a23c; font-size: 14px;">
            ⚠️ 向量检索功能已禁用，当前仅保留元数据记忆。依赖与模型文件均已就绪，但模型加载失败，请查看日志后重启程序。
          </div>
          <!-- 阶段 D-6（PACK-SLIM-001）:用户要求模型名并入按钮行，第二行取消，页面更紧凑。
               结构:第一行 [重新检测][下载] + 模型名灰色小字 + 右侧状态文字(margin-left:auto) / 第二行(仅下载中) 进度条。
               对齐机制:两按钮同级、共用 .box-button-0p8ps（height:32px; padding:6px 16px），天然同高同排，不手算 padding。
               窄窗兜底:容器 flex-wrap: wrap，各子项 white-space: nowrap，放不下时换行、绝不重叠溢出。 -->
          <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin-top: 4px; padding-top: 12px; border-top: 1px solid #e5e6eb;">
            <button class="box-button-0p8ps" type="button" @click="checkVectorEnv" :disabled="vectorEnvLoading" style="white-space: nowrap; flex-shrink: 0;">{{ vectorEnvLoading ? '检测中…' : '重新检测' }}</button>
            <button
              class="box-button-0p8ps"
              style="white-space: nowrap; flex-shrink: 0; min-width: 84px;"
              type="button"
              :disabled="gteBusy || gteInstalled || gteDownloading"
              @click="handleGteDownload"
            >{{ gteInstalled ? '已安装' : (gteDownloading ? '下载中' : '下载') }}</button>
            <!-- 阶段 D-6（PACK-SLIM-001）:模型名并入第一行，紧跟按钮右侧（gap 12px 自然间距）；nowrap + flex-shrink:0 保证不被压扁 -->
            <span style="font-size: 12px; color: #86909c; line-height: 1.6; white-space: nowrap; flex-shrink: 0;">记忆检索模型（gte-small-zh）</span>
            <!-- 三态状态文字由前端状态推导，不依赖后端 message 文案差异；margin-left:auto 贴到同一行最右侧 -->
            <span style="margin-left: auto; font-size: 13px; color: #86909c; line-height: 1.6; white-space: nowrap;">{{ gteInstalled ? '已就位（约 ' + gteSizeText + '）' : (gteDownloading ? '下载中（' + gteProgress + '%）' : '未下载（约 ' + gteSizeText + '）') }}</span>
          </div>
          <!-- 进度条独立成行、位于横排下方:行内右侧已被状态文字占用，塞进去会撑破一行；独立成行可给足宽度 -->
          <div v-if="gteDownloading" style="width: 100%; height: 6px; background: #e5e6eb; border-radius: 3px; overflow: hidden; margin-top: 8px;">
            <div :style="{ width: gteProgress + '%', height: '100%', background: 'var(--primary)', transition: 'width 0.3s' }"></div>
          </div>
          <p v-if="gteMsg" :style="{ margin: '8px 0 0', fontSize: '14px', color: gteErr ? '#f53f3f' : '#00b42a' }">{{ gteMsg }}</p>
        </div>
      </div>
    </div>
  </div>
  </Layout4>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { get, post } from '@/api/request'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import Layout4 from '@/layouts/Layout4.vue'

// 记忆召回配置（与后端 memory_config.json 字段一一对应）
const config = ref<Record<string, any>>({
  recall_top_k: 4,
  similarity_threshold: 0.85,
  recall_trigger_rounds: 2,
  max_age_days: 0,
  relative_margin: 0.05,
  time_decay_days: [180, 30, 7],
  time_decay_penalty: [0.2, 0.1, 0.05],
  mmr_lambda: 0.7,
})

// 向量检索环境状态（对齐旧前端 web_settings.html 的 vectorEnv，字段与 /api/memory/env_check 返回一一对应）
const vectorEnv = ref<Record<string, any>>({
  python_version: '',
  python_matched: true,
  torch_installed: false,
  sentence_transformers_installed: false,
  transformers_installed: false,
  model_installed: false,
  current_mode: 'degraded',
})
const vectorEnvLoading = ref(false)

// 数组型参数编辑辅助:数字数组 <-> 逗号分隔字符串（前端可编辑，后端存数组）
function numListToStr(arr: any): string {
  return Array.isArray(arr) ? arr.join(',') : String(arr ?? '')
}
function strToNumList(str: any): number[] {
  return String(str == null ? '' : str)
    .split(',')
    .map((x) => Number(x.trim()))
    .filter((x) => !isNaN(x))
}

// 加载记忆配置（复用统一请求封装，接口口径与 web_settings.html 一致）
async function loadConfig() {
  try {
    const data = await get<Record<string, any>>('/api/memory/config')
    if (data) {
      config.value = { ...config.value, ...data }
    }
  } catch (e) {
    console.error('加载记忆配置失败:', e)
  }
}

// 保存记忆配置（后端 update_config 即时生效）
async function saveConfig() {
  try {
    await post('/api/memory/config/update', { config: config.value })
    console.log('记忆配置保存成功')
  } catch (e) {
    console.error('保存记忆配置失败:', e)
  }
}

// 检测向量检索环境（对齐旧前端 web_settings.html 的 checkVectorEnv；该接口返回含 data 字段，统一封装 get() 正常解包）
async function checkVectorEnv() {
  vectorEnvLoading.value = true
  try {
    const data = await get<Record<string, any>>('/api/memory/env_check')
    if (data) {
      vectorEnv.value = { ...vectorEnv.value, ...data }
    }
  } catch (e) {
    console.error('检测向量检索环境失败:', e)
  } finally {
    vectorEnvLoading.value = false
  }
}

// ==================== 记忆检索模型按需下载（PACK-SLIM-001 阶段 D-2） ====================
// 由配置页 3-4.vue 迁移至此:与「向量环境检索检测」合并展示，用户看完检测状态可直接下载。
// 接口:GET /api/tools/status（后端返回全部工具，本页按 name==='gte-small-zh' 过滤，
// 避免为 ffmpeg 白耗请求；配置页 3-4.vue 反向只查 ffmpeg） / POST /api/tools/download。
// 字段与 asr_manager.status() 一致，统一走 @/api/request 的 get/post，不写裸 fetch。
interface ToolStatus {
  name?: string
  installed?: boolean
  expected_size?: number
  downloaded_bytes?: number
  progress_percent?: number
  downloading?: boolean
  message?: string
}

/** 本页唯一关心的工具（另一个 ffmpeg 卡留在配置页 3-4.vue，两页各查各的） */
const GTE_TOOL_NAME = 'gte-small-zh'

const gteInstalled = ref(false)
const gteDownloading = ref(false)
const gteProgress = ref(0)
const gteDownloadedBytes = ref(0)
const gteSizeText = ref('未知大小')
const gteMessage = ref('')
/** 本次点击是否已发出（按钮防连点，与后端 downloading 是两个维度） */
const gteBusy = ref(false)
const gteMsg = ref('')
const gteErr = ref(false)
let gteMsgTimer: ReturnType<typeof setTimeout> | null = null
let gtePollTimer: ReturnType<typeof setInterval> | null = null

// 轮询双保护（与配置页 3-4.vue 完全一致）:
// 后端下载失败会保留 .part 供续传 → downloading 恒为 true → 前端无限轮询、UI 永远「下载中」。
/** 最大轮询次数（2 秒/次，300 次 ≈ 10 分钟） */
const GTE_POLL_MAX_TIMES = 300
/** 连续停滞阈值（已下载字节连续 5 次无增长，2 秒/次 = 10 秒） */
const GTE_STALL_MAX_TIMES = 5
let gtePollCount = 0
/** 上一次已下载字节快照（-1 表示未建立基线，首轮不计入停滞） */
let gteLastBytes = -1
let gteStallCount = 0

/** 字节转人类可读（与 3-4.vue 同口径） */
function gteHumanSize(bytes?: number): string {
  const n = Number(bytes || 0)
  if (n <= 0) return '未知大小'
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** 页内提示，4 秒自动消失（沿用本页既有「页内文字」风格，不引 UI 库） */
function showGteMsg(text: string, isErr: boolean) {
  gteMsg.value = text
  gteErr.value = isErr
  if (gteMsgTimer) clearTimeout(gteMsgTimer)
  gteMsgTimer = setTimeout(() => { gteMsg.value = '' }, 4000)
}

/** 查询一次状态（按工具名过滤，只取 gte-small-zh） */
async function loadGteStatus() {
  try {
    const data = await get<{ tools?: ToolStatus[] }>('/api/tools/status')
    const list = (data && data.tools) || []
    const s = list.find((x) => String(x.name || '') === GTE_TOOL_NAME)
    if (s) {
      gteInstalled.value = !!s.installed
      gteDownloading.value = !!s.downloading
      gteProgress.value = Number(s.progress_percent || 0)
      gteDownloadedBytes.value = Number(s.downloaded_bytes || 0)
      gteSizeText.value = gteHumanSize(s.expected_size)
      gteMessage.value = String(s.message || '')
    }
    // 已就位或已不在下载态 → 停表并重置停滞基线，避免下次误判
    if (gteInstalled.value || !gteDownloading.value) {
      stopGtePolling()
      gteStallCount = 0
      gteLastBytes = -1
    }
  } catch (e) {
    console.error('查询记忆检索模型状态失败:', e)
    stopGtePolling()
  }
}

/** 启动 2 秒/次轮询（下载耗时较长，2 秒足够，避免无谓请求） */
function startGtePolling() {
  if (gtePollTimer) clearInterval(gtePollTimer)
  gtePollTimer = setInterval(async () => {
    // 保护 1:最大轮询次数
    gtePollCount += 1
    if (gtePollCount > GTE_POLL_MAX_TIMES) {
      stopGtePolling()
      showGteMsg('下载状态查询超时（约 10 分钟），请刷新页面查看当前状态；若仍显示下载中，可点击「下载」按钮续传', true)
      return
    }
    await loadGteStatus()
    // 保护 2:进度停滞检测（仅在仍处下载态时生效）
    if (gteInstalled.value || !gteDownloading.value) {
      gteStallCount = 0
      gteLastBytes = -1
      return
    }
    const cur = Number(gteDownloadedBytes.value || 0)
    if (gteLastBytes >= 0 && cur <= gteLastBytes) {
      gteStallCount += 1
    } else {
      gteStallCount = 0
    }
    gteLastBytes = cur
    if (gteStallCount >= GTE_STALL_MAX_TIMES) {
      stopGtePolling()
      showGteMsg('下载可能已中断（进度连续 10 秒无增长），可点击「下载」按钮续传，或刷新页面查看状态', true)
    }
  }, 2000)
}

/** 停止轮询（全部就位 / 页面卸载 / 查询异常时调用） */
function stopGtePolling() {
  if (gtePollTimer) {
    clearInterval(gtePollTimer)
    gtePollTimer = null
  }
}

/** 触发下载:后端立即返回「已开始」态，真实进度靠轮询刷新 */
async function handleGteDownload() {
  if (gteInstalled.value) {
    showGteMsg('记忆检索模型已安装，无需重复下载', true)
    return
  }
  if (gteBusy.value || gteDownloading.value) return
  gteBusy.value = true
  try {
    const started = await post<ToolStatus>('/api/tools/download', { name: GTE_TOOL_NAME })
    showGteMsg('已开始下载记忆检索模型，请等待…', false)
    // 首帧对齐:用返回值立刻把按钮切到「下载中」，避免用户以为点了没反应
    if (started) {
      gteDownloading.value = !!started.downloading
      gteProgress.value = Number(started.progress_percent || 0)
      gteMessage.value = String(started.message || gteMessage.value)
    }
    // 新一轮下载:清零计数与停滞基线，避免上一轮残留立即触发保护
    gtePollCount = 0
    gteStallCount = 0
    gteLastBytes = -1
    startGtePolling()
  } catch (e) {
    // 非 2xx（400 未知工具 / locked）由 request.ts 抛错，必须明确提示，不许静默
    const msg = e instanceof Error ? e.message : String(e)
    showGteMsg(`下载失败:${msg}`, true)
  } finally {
    gteBusy.value = false
  }
}

onMounted(() => {
  loadConfig()
  checkVectorEnv()
  // 页面挂载先拉一次模型下载状态，避免首屏显示「未下载」而后端其实已就位
  loadGteStatus()
})

onUnmounted(() => {
  // 离开页面必须清定时器，避免后台继续轮询造成无谓请求（内存泄漏防护）
  stopGtePolling()
  if (gteMsgTimer) clearTimeout(gteMsgTimer)
})
</script>

<style scoped>
.box-div-kv2jk {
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

.box-div-0e80i {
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

.box-div-x7aas {
  display: flex;
  flex-direction: column;
  gap: 12px;
  /* 阶段 D-3（PACK-SLIM-001）:修复内容溢出视口、底部不可达。
     - min-height: 0px —— flex 子项默认 min-height:auto 不可压缩，会被内容撑高、溢出上传；
     - overflow: auto —— 内容超出时在本容器内滚动，成为唯一内滚区（外层 .lc-frame 不再产生第二条滚动条）。
     背景/阴影/圆角/内边距等其余声明保持不变。 */
  min-height: 0px;
  overflow: auto;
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

.box-div-ik208 {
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

.box-h2-826c9 {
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

.box-button-0p8ps {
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

.box-div-p6xx4 {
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

.box-p-eowk9 {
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

.box-input-qqe6n {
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

.box-p-6lh7v {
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

.box-input-qxcsh {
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

.box-div-8wim2 {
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

.box-p-6xewv {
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

.box-input-01xzy {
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

.box-p-wd191 {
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

.box-input-3275e {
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

.box-div-9l01r {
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

.box-p-y6es5 {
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

.box-input-svweg {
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

.box-p-f9309 {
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

.box-input-7t6yv {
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

.box-div-qlrr1 {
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

.box-p-0hfq6 {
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

.box-input-iz53z {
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

.box-p-142ph {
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

.box-input-u3ezi {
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

.box-div-3mfbf {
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

.box-h2-8b3bv {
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

.box-div-qkijc {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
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
  min-height: 143px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}
</style>
