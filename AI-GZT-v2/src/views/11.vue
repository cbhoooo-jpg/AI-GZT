<template>
  <LayoutPageO0x2f>
    <div class="stats-wrap">
      <div class="stats-hd">
        <h2 class="stats-title">统计看板</h2>
        <div class="stats-actions">
          <button class="stats-btn" type="button" @click="loadAll">刷新</button>
          <button class="stats-btn stats-btn-danger" type="button" :disabled="resetting" @click="resetStats">
            {{ resetting ? '清空中…' : '清空统计' }}
          </button>
        </div>
      </div>

      <div class="stats-card">
        <div class="stats-card-hd">
          <span>编排度量</span>
          <span class="stats-note">任务数 / 中止率 / 平均耗时 / 验收（通过/总数）/ 失败 / 待人工 / 重试 / 载荷</span>
        </div>
        <div class="stats-chips">
          <template v-if="metrics && metrics.total">
            <span class="chip">任务 {{ metrics.total }}</span>
            <span class="chip" :class="{ warn: metrics.abort_rate > 10 }">中止率 {{ metrics.abort_rate }}%</span>
            <span class="chip">平均 {{ metrics.avg_wall_min }}min</span>
            <span class="chip">验收 {{ metrics.verify_passed }}/{{ metrics.verify_total }}</span>
            <span class="chip" :class="{ warn: metrics.verify_failed > 0 }">失败 {{ metrics.verify_failed }}</span>
            <span class="chip" :class="{ warn: metrics.verify_skipped > 0 }">待人工 {{ metrics.verify_skipped }}</span>
            <span class="chip">重试 {{ metrics.rework_rate }}%</span>
            <span class="chip">载荷 {{ metrics.payload_avg }}字</span>
          </template>
          <span v-else class="chip">暂无数据</span>
        </div>
      </div>

      <div class="stats-card">
        <div class="stats-card-hd">
          <span>模型消耗与缓存</span>
          <span class="stats-note">输入/输出为 token；命中率为 API 真实值，标注「估算」表示渠道未返回缓存字段</span>
        </div>
        <div class="usage-row usage-row-head">
          <span>模型</span><span>调用</span><span>输入</span><span>输出</span><span>缓存命中</span>
        </div>
        <div v-for="u in usage.slots" :key="u.slot" class="usage-row">
          <span>{{ u.slot }} · {{ u.model || '（次级）' }}</span>
          <span>{{ u.calls }}</span>
          <span>{{ u.prompt_tokens }}</span>
          <span>{{ u.completion_tokens }}</span>
          <span :class="{ 'usage-warn': u.cache_hit_rate !== null && u.cache_hit_rate < 50 }">
            {{ u.cache_hit_rate === null ? '—' : u.cache_hit_rate + '%' }}
            <em v-if="u.cache_hit_source === 'est'" class="est">估算</em>
          </span>
        </div>
        <div v-if="!usage.slots.length" class="usage-empty">暂无用量（跑几轮对话或任务后出现）</div>
      </div>

      <div class="stats-card">
        <div class="stats-card-hd">
          <span>当前项目账本占用</span>
          <span class="stats-note">
            {{ ledger.project_name || '当前项目' }} · 主控 default / 次级 sec_slotN · token 为估算值（包含 reasoning 与工具结果）
          </span>
        </div>
        <div class="ledger-row ledger-row-head">
          <span>模型 / 角色</span><span>账本</span><span>条数</span><span>上下文 token</span>
          <span>窗口占用</span><span>压缩阈值占用</span><span>reasoning</span>
        </div>
        <div v-for="l in ledger.slots" :key="l.slot" class="ledger-row" :title="l.updated_at ? '最后更新：' + l.updated_at : '尚无账本'">
          <span class="ledger-model">
            {{ l.slot }} · {{ l.role_name }}
            <em class="est">{{ l.model_name || '空模型' }}</em>
          </span>
          <span>{{ l.kind === 'main' ? '主控' : '次级' }}</span>
          <span>{{ l.messages }}</span>
          <span>{{ formatTokens(l.tokens) }} / {{ formatTokens(l.threshold_tokens) }}</span>
          <span>{{ l.window_usage_percent === null ? '—' : l.window_usage_percent + '%' }}</span>
          <span :class="{ 'usage-warn': l.threshold_usage_percent !== null && l.threshold_usage_percent >= 85 }">
            {{ l.threshold_usage_percent === null ? '—' : l.threshold_usage_percent + '%' }}
          </span>
          <span>{{ l.reasoning_messages }} 条 · {{ formatTokens(l.reasoning_chars) }} 字<template v-if="l.digest_chars"> · 摘要 {{ l.digest_chars }} 字</template></span>
        </div>
        <div v-if="!ledger.slots.length" class="usage-empty">暂无账本数据</div>
      </div>
    </div>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import { get, post } from '@/api/request'

interface MetricsSummary {
  total: number
  abort_rate: number
  avg_wall_min: number
  verify_total: number
  verify_passed: number
  verify_failed: number
  verify_skipped: number
  rework_rate: number
  payload_avg: number
}
interface UsageRow {
  slot: number
  model: string
  calls: number
  prompt_tokens: number
  completion_tokens: number
  cache_hit_rate: number | null
  cache_hit_source?: string
}
interface LedgerRow {
  slot: number
  session: string
  kind: 'main' | 'secondary'
  role_name: string
  model_name: string
  reasoning_mode: string
  messages: number
  tokens: number
  context_window_tokens: number
  threshold_tokens: number
  threshold_ratio: number
  window_usage_percent: number | null
  threshold_usage_percent: number | null
  reasoning_messages: number
  reasoning_chars: number
  tool_messages: number
  digest_chars: number
  updated_at: string
}
interface LedgerData {
  project_name: string
  generated_at: string
  slots: LedgerRow[]
}

const resetting = ref(false)
const metrics = ref<MetricsSummary | null>(null)
const usage = ref<{ slots: UsageRow[] }>({ slots: [] })
const ledger = ref<LedgerData>({ project_name: '', generated_at: '', slots: [] })

function formatTokens(v: number) {
  return Number(v || 0).toLocaleString('en-US')
}

async function loadMetrics() {
  try {
    metrics.value = await get<MetricsSummary>('/api/orch/metrics')
  } catch { /* 忽略 */ }
}
async function loadUsage() {
  try {
    const d = await get<{ slots: UsageRow[] }>('/api/orch/usage')
    usage.value = d || { slots: [] }
  } catch { /* 忽略 */ }
}
async function loadLedger() {
  try {
    const d = await get<LedgerData>('/api/orch/ledger_sizes')
    ledger.value = d || { project_name: '', generated_at: '', slots: [] }
  } catch { /* 忽略 */ }
}
function loadAll() {
  loadMetrics()
  loadUsage()
  loadLedger()
}

async function resetStats() {
  if (!window.confirm('确定清空统计？将备份后清空：编排度量、模型消耗、缓存诊断。任务与配置不受影响。')) return
  resetting.value = true
  try {
    const r = await post<{ msg?: string }>('/api/orch/stats/reset', {})
    window.alert(r?.msg || '已清空统计')
    await Promise.all([loadMetrics(), loadUsage(), loadLedger()])
  } catch (e) {
    window.alert('清空失败：' + String(e))
  } finally {
    resetting.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.stats-wrap { padding: 16px; display: flex; flex-direction: column; gap: 12px; min-height: 0; flex: 1 1 0; overflow-y: auto; overscroll-behavior: contain; background: #fff; border-radius: 8px; box-shadow: 0 4px 12px rgba(0,0,0,.1); box-sizing: border-box; }
.stats-hd { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 40px; }
.stats-actions { display: flex; align-items: center; justify-content: flex-end; gap: 12px; }
.stats-title { margin: 0; font-size: 20px; font-weight: 600; line-height: 1.4; color: #1f2329; }
.stats-btn { height: 32px; font-size: 14px; padding: 0 16px; border: none; background: var(--primary); color: #fff; border-radius: 4px; cursor: pointer; }
.stats-btn-danger { color: #f53f3f; background: #fff; border: 1px solid #f53f3f; }
.stats-btn-danger[disabled] { opacity: 0.6; cursor: not-allowed; }
.stats-card { flex: 0 0 auto; border: 1px solid #e5eaf2; border-radius: 8px; overflow: hidden; background: #fff; }
.stats-card-hd { display: flex; align-items: center; gap: 10px; padding: 10px 12px; background: #f7f9fc; }
.stats-card-hd > span:first-child { font-size: 13px; font-weight: 600; color: #334155; }
.stats-note { font-size: 11px; color: #8a94a6; }
.stats-chips { display: flex; flex-wrap: wrap; gap: 8px; padding: 12px; }
.chip { font-size: 12px; color: #334155; border: 1px solid #e2e8f2; border-radius: 12px; padding: 2px 10px; }
.chip.warn { color: #b23b3b; border-color: #f0c9c9; background: #fff5f5; }
.usage-row { display: grid; grid-template-columns: 1.8fr 0.6fr 1fr 1fr 1.1fr; padding: 7px 12px; font-size: 12px; color: #334155; border-top: 1px solid #eef2f8; }
.usage-row-head { background: #fbfcfe; color: #8a94a6; font-size: 11px; }
.usage-warn { color: #b23b3b; font-weight: 600; }
.est { font-size: 10px; color: #8a94a6; margin-left: 4px; font-style: normal; }
.usage-empty { padding: 14px; font-size: 12px; color: #8a94a6; text-align: center; }
.ledger-row { display: grid; grid-template-columns: 1.6fr .55fr .5fr 1.25fr .8fr 1fr 1.2fr; gap: 6px; padding: 7px 12px; font-size: 12px; color: #334155; border-top: 1px solid #eef2f8; }
.ledger-row-head { background: #fbfcfe; color: #8a94a6; font-size: 11px; }
.ledger-model { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ledger-model .est { margin-left: 6px; }
</style>
