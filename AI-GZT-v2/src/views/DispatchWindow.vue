<template>
  <!-- 派单窗:只做"任务在跑/跑到哪"的状态显示；详细内容去次级对话页看（2026-12-04 精简版） -->
  <div class="dw-root">
    <div class="dw-hd">
      <span class="dw-title">🔹 派单 · {{ orderedTasks.length }} 个任务</span>
      <span class="dw-state">{{ overallText }}</span>
    </div>
    <div class="dw-body">
      <div v-for="t in orderedTasks" :key="t.gen" class="dw-card" :class="'dw-card-' + t.state">
        <div class="dw-card-hd">
          <span class="dw-card-title">#{{ t.gen }} · {{ t.persona || ('槽' + t.slot) }} · {{ t.project }}</span>
          <span class="dw-card-state">{{ stateText(t) }}</span>
        </div>
        <div class="dw-card-body">
          <div v-if="t.messages.length" class="dw-fold-hint">⋯ 更早内容已折叠，详情见次级对话页</div>
          <div v-for="(m, i) in t.messages" :key="m.uid || i" :class="['dw-msg', 'dw-msg-' + m.type]">{{ m.text }}</div>
          <div v-if="!t.messages.length" class="dw-empty">
            {{ t.state === 'queued' ? '排队中，等待该角色空闲…' : '等待输出…' }}
          </div>
        </div>
        <div class="dw-card-ft">详情见次级对话页 · 槽{{ t.slot }}</div>
      </div>
      <div v-if="!orderedTasks.length" class="dw-empty">暂无进行中的任务</div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * DispatchWindow.vue —— 派单窗（状态视图，2026-12-04 精简）
 *
 * 设计取舍（按用户口径）:
 *   · 窗口只回答"哪些任务在跑、跑到哪一步"，**不承担阅读详细内容**——详情去次级对话页；
 *   · 因此不再支持鼠标滚动查看历史：卡片固定高度、只保留最近几条、超出折叠；
 *   · 回放事件（一次可达数百条）先缓冲，回放结束只 ingest 最后几条 → 大幅减少 DOM 重排，
 *     解决"次级在跑但窗口卡住"的渲染开销问题。
 *
 * 数据来源:轮询 /api/orch/running（真相），SSE 仅用于卡片内滚动信息。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

interface DwMsg { type: string; text: string; uid: string }
type DwState = 'running' | 'queued' | 'done' | 'aborted'
interface DwTask {
  gen: string
  slot: number
  project: string
  persona: string
  messages: DwMsg[]
  state: DwState
  conn: string
  es: EventSource | null
  closeTimer: number | null
  replaying: boolean
  replayBuf: { type: string; text: string }[]
  replayTimer: number | null
}

const MAX_CARDS = 5
const MAX_MSGS = 4          // 每卡最多保留几条（超出从顶部折叠）
const MSG_CHARS = 400       // 单条最多保留字符（尾部）
const KEEP_DONE_MS = 8000
const POLL_MS = 2000
const REPLAY_FLUSH_MS = 2500

const tasks = ref<Record<string, DwTask>>({})
const order = ref<string[]>([])
const activeBySlot: Record<number, string> = {}
let signalEs: EventSource | null = null
let pollTimer: number | null = null
let _uid = 0

const orderedTasks = computed<DwTask[]>(() =>
  order.value.map((g) => tasks.value[g]).filter(Boolean) as DwTask[]
)
const activeCount = computed(() =>
  orderedTasks.value.filter((t) => t.state === 'running' || t.state === 'queued').length
)
const overallText = computed(() => (activeCount.value > 0 ? `进行中 ${activeCount.value}` : '待信号'))

function uid(): string { _uid += 1; return 'dw_' + _uid }
function stateText(t: DwTask): string {
  if (t.state === 'queued') return '排队中'
  if (t.state === 'done') return '已完成'
  if (t.state === 'aborted') return '已中止'
  return '执行中'
}

function fireProtocol(src: string): void {
  try {
    const ifr = document.createElement('iframe')
    ifr.style.display = 'none'
    ifr.src = src
    document.body.appendChild(ifr)
    window.setTimeout(() => { try { ifr.remove() } catch { /* 忽略 */ } }, 120)
  } catch { /* 静默 */ }
}
function notifyShow(): void {
  fireProtocol('local://dispatch-notify?slot=0&project=window')
  fireProtocol('ai-gzt-dispatch://notify?slot=0&project=window')
}
function notifyHide(): void {
  fireProtocol('local://dispatch-hide')
  fireProtocol('ai-gzt-dispatch://hide')
}

function stripDataPrefix(raw: string): string {
  let s = String(raw ?? '').trim()
  let guard = 0
  while (s.startsWith('data:') && guard < 6) {
    s = s.slice(s.startsWith('data: ') ? 6 : 5).trim()
    guard += 1
  }
  return s
}

function trimTask(t: DwTask): void {
  while (t.messages.length > MAX_MSGS) t.messages.shift()
}
function pushMsg(t: DwTask, type: string, text: string, stream = false): void {
  if (!text) return
  const last = t.messages[t.messages.length - 1]
  if (stream && last && last.type === type) {
    last.text = (last.text + text).slice(-MSG_CHARS)
  } else {
    t.messages.push({ type, text: text.slice(-MSG_CHARS), uid: uid() })
  }
  trimTask(t)
}

function removeTask(gen: string): void {
  const t = tasks.value[gen]
  if (t) {
    try { t.es?.close() } catch { /* 忽略 */ }
    if (t.closeTimer !== null) window.clearTimeout(t.closeTimer)
    if (t.replayTimer !== null) window.clearTimeout(t.replayTimer)
    delete tasks.value[gen]
  }
  order.value = order.value.filter((g) => g !== gen)
  for (const s of Object.keys(activeBySlot)) {
    if (activeBySlot[Number(s)] === gen) delete activeBySlot[Number(s)]
  }
  scheduleHideIfIdle()
}

function trimCards(): void {
  while (order.value.length > MAX_CARDS) {
    const doneIdx = order.value.findIndex((g) => {
      const t = tasks.value[g]
      return t && t.state !== 'running' && t.state !== 'queued'
    })
    removeTask(order.value[doneIdx >= 0 ? doneIdx : 0])
  }
}

function ensureTask(gen: string, slot: number, project: string, persona: string, state: DwState): DwTask {
  let t = tasks.value[gen]
  if (!t) {
    t = {
      gen, slot, project, persona, messages: [], state,
      conn: 'connecting', es: null, closeTimer: null,
      replaying: false, replayBuf: [], replayTimer: null,
    }
    tasks.value[gen] = t
    order.value.push(gen)
    trimCards()
    notifyShow()
  }
  return t
}

function flushReplay(t: DwTask): void {
  if (t.replayTimer !== null) { window.clearTimeout(t.replayTimer); t.replayTimer = null }
  if (!t.replaying) return
  t.replaying = false
  // 只取最后 MAX_MSGS 条，一次性入列表（避免数百条逐个渲染）
  const tail = t.replayBuf.slice(-MAX_MSGS * 2)
  t.replayBuf = []
  for (const it of tail) pushMsg(t, it.type, it.text, true)
}

function openChannel(t: DwTask): void {
  if (t.es) return
  activeBySlot[t.slot] = t.gen
  const url = `/api/chat/stream/sec_${t.slot}_${encodeURIComponent(t.project || 'default')}?fast=1`
  const es = new EventSource(url)
  t.es = es
  t.conn = 'connecting'
  es.onopen = () => { t.conn = 'connected' }
  es.onerror = () => { t.conn = 'closed'; flushReplay(t) }
  es.onmessage = (ev: MessageEvent) => {
    const raw = String(ev.data ?? '')
    if (!raw) return
    let pkt: any
    try { pkt = JSON.parse(stripDataPrefix(raw)) } catch { return }
    const type = String(pkt.type || '')
    const content = String(pkt.content || '')
    if (type === 'sec_replay_begin') {
      t.replaying = true
      t.replayBuf = []
      if (t.replayTimer !== null) window.clearTimeout(t.replayTimer)
      t.replayTimer = window.setTimeout(() => flushReplay(t), REPLAY_FLUSH_MS)
      return
    }
    if (type === 'sec_replay_end') { flushReplay(t); return }
    const target = (activeBySlot[t.slot] && tasks.value[activeBySlot[t.slot]]) || t
    if (type === 'ai_reasoning' || type === 'think') {
      if (t.replaying) t.replayBuf.push({ type: 'think', text: content })
      else pushMsg(target, 'think', content, true)
    } else if (type === 'ai_output_stream') {
      if (t.replaying) t.replayBuf.push({ type: 'ai', text: content })
      else pushMsg(target, 'ai', content, true)
    } else if (type === 'ai_output') {
      if (t.replaying) t.replayBuf.push({ type: 'ai', text: content })
      else pushMsg(target, 'ai', content, false)
    } else if (type === 'report' || type === 'secondary_summary') {
      flushReplay(t)
      pushMsg(target, 'report', content, false)
      if (target.state === 'running') {
        target.state = pkt.terminal === 'interrupted' ? 'aborted' : 'done'
        if (target.closeTimer !== null) window.clearTimeout(target.closeTimer)
        target.closeTimer = window.setTimeout(() => removeTask(target.gen), KEEP_DONE_MS)
      }
    }
  }
}

function scheduleHideIfIdle(): void {
  if (orderedTasks.value.length > 0) return
  window.setTimeout(() => { if (orderedTasks.value.length === 0) notifyHide() }, 2000)
}

async function pollActive(): Promise<void> {
  try {
    const r = await fetch('/api/orch/running', { cache: 'no-store' })
    const j = await r.json()
    const list = Array.isArray(j?.data) ? j.data : []
    const live = new Set<string>()
    for (const it of list) {
      const gen = String(it.task_id || '')
      if (!gen) continue
      live.add(gen)
      const slot = Number(it.slot || 0)
      const project = String(it.project || 'default')
      const persona = String(it.persona || '')
      const queued = !!it.queued
      const t = ensureTask(gen, slot, project, persona, queued ? 'queued' : 'running')
      t.persona = persona
      if (queued) {
        t.state = 'queued'
      } else {
        if (t.state !== 'running') t.state = 'running'
        openChannel(t)
      }
    }
    // 页面不可见时浏览器会节流 setTimeout → 直接从列表移除，不靠延时
    const hiddenNow = typeof document !== 'undefined' && document.visibilityState === 'hidden'
    for (const g of order.value.slice()) {
      const t = tasks.value[g]
      if (t && !live.has(g) && (t.state === 'running' || t.state === 'queued')) {
        t.state = 'done'
        if (t.closeTimer !== null) window.clearTimeout(t.closeTimer)
        if (hiddenNow) { removeTask(g); continue }
        t.closeTimer = window.setTimeout(() => removeTask(g), KEEP_DONE_MS)
      }
    }
    scheduleHideIfIdle()
  } catch { /* 后端未就绪，下一轮重试 */ }
}

onMounted(() => {
  try {
    signalEs = new EventSource('/api/chat/stream/sec_dispatch_signal?fast=1')
    signalEs.onmessage = () => { pollActive() }
  } catch { /* 静默 */ }
  pollActive()
  pollTimer = window.setInterval(pollActive, POLL_MS)
})

onBeforeUnmount(() => {
  try { signalEs?.close() } catch { /* 忽略 */ }
  if (pollTimer !== null) window.clearInterval(pollTimer)
  for (const g of order.value.slice()) removeTask(g)
})
</script>

<style scoped>
.dw-root {
  width: 100%; height: 100%;
  background: #0b1220; color: #e6edf7;
  display: flex; flex-direction: column;
  border-radius: 10px; overflow: hidden;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.dw-hd {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 12px; background: #121b2d; border-bottom: 1px solid #1f2b42;
  flex: 0 0 auto;
}
.dw-title { font-size: 12px; color: #9fb3d1; }
.dw-state { font-size: 12px; color: #6ea8fe; }
.dw-body {
  flex: 1 1 auto; overflow: hidden; padding: 8px;
  display: flex; flex-direction: column; gap: 8px;
}
.dw-card { border: 1px solid #24324d; border-radius: 8px; background: #0f1728; overflow: hidden; }
.dw-card-done { border-color: #2a4a35; opacity: 0.85; }
.dw-card-aborted { border-color: #5a2a2a; opacity: 0.85; }
.dw-card-queued { border-color: #4a4426; opacity: 0.9; }
.dw-card-hd {
  display: flex; justify-content: space-between;
  padding: 6px 10px; background: #131e33; border-bottom: 1px solid #1f2b42;
}
.dw-card-title { font-size: 12px; color: #9fb3d1; }
.dw-card-state { font-size: 12px; color: #6ea8fe; }
/* 固定高度、贴底显示最新一条；超出的老内容从顶部裁掉（不压缩、不重叠） */
.dw-card-body {
  height: 96px; overflow: hidden; padding: 6px 10px;
  display: flex; flex-direction: column; justify-content: flex-end;
}
.dw-fold-hint {
  flex: 0 0 auto; font-size: 11px; color: #3f4d63;
  margin-bottom: 2px; border-bottom: 1px dashed #1c2740; padding-bottom: 2px;
}
.dw-card-ft {
  padding: 3px 10px 5px; font-size: 11px; color: #4d5d77;
  border-top: 1px solid #16213a;
}
.dw-msg {
  flex: 0 0 auto;                      /* 关键:禁止 flex 压缩，否则多条会挤在一起 */
  font-size: 12px; line-height: 1.5; white-space: pre-wrap; word-break: break-word;
  margin-bottom: 4px;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4;
  overflow: hidden;                     /* 单条最多 4 行，超出由卡片容器裁掉 */
}
.dw-msg-think { color: #8b9bb4; font-style: italic; }
.dw-msg-report { color: #8ce99a; }
.dw-empty { font-size: 12px; color: #5b6b85; padding: 6px; text-align: center; }
</style>

<style>
html, body, #app { background: transparent !important; margin: 0 !important; padding: 0 !important; height: 100% !important; }
.lc-scale { background: transparent !important; }
.lc-frame {
  background: transparent !important;
  padding: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
}
</style>
