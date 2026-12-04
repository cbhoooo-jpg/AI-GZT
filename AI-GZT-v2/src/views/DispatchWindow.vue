<template>
  <!-- 【2026-12-04 B 方案·多卡】派单窗:按任务堆卡，全部收口后统一隐藏 -->
  <div class="dw-root">
    <div class="dw-hd">
      <span class="dw-title">🔹 派单 · {{ orderedTasks.length }} 个任务</span>
      <span class="dw-state" :class="'dw-state-' + overallState">{{ overallText }}</span>
    </div>
    <div ref="listRef" class="dw-body">
      <div
        v-for="t in orderedTasks"
        :key="t.gen"
        class="dw-card"
        :class="'dw-card-' + t.state"
      >
        <div class="dw-card-hd">
          <span class="dw-card-title">#{{ t.gen }} · {{ t.persona || ('槽' + t.slot) }} · {{ t.project }}</span>
          <span class="dw-card-state">{{ stateText(t) }}</span>
        </div>
        <div class="dw-card-body" :ref="(el) => setCardBody(t.gen, el)">
          <div
            v-for="(m, i) in t.messages"
            :key="m.uid || i"
            :class="['dw-msg', 'dw-msg-' + (m.type || 'ai')]"
          >{{ m.content }}</div>
          <div v-if="!t.messages.length" class="dw-empty">{{ t.state === 'queued' ? '排队中，等待该角色空闲…' : '等待输出…' }}</div>
        </div>
      </div>
      <div v-if="!orderedTasks.length" class="dw-empty">等待派单信号…</div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * DispatchWindow.vue —— 派单独立窗口（多卡 + 轮询驱动，2026-12-04）
 *
 * 为什么不只靠 SSE 信号:
 *   实测信号通道在某些启动时序下拿不到 dispatch_signal（窗口弹出但 0 个任务、且永远不关），
 *   因此卡片来源改为轮询 /api/orch/running（与后端真实运行集合一致，天然包含"排队中"），
 *   SSE 信号只作为"立刻刷新一次"的加速器，不再是唯一真相。
 *
 * 卡片生命周期:
 *   出现于 running 列表 → 建卡（排队中/执行中）→ 订阅 sec_{slot}_{project} 拿流式内容
 *   → 从 running 列表消失 → 标记完成、保留 8 秒 → 移除 → 无卡后发 local://dispatch-hide
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

interface DwMsg { type: string; content: string; uid: string }
type DwState = 'running' | 'queued' | 'done' | 'aborted'
interface DwTask {
  gen: string
  slot: number
  project: string
  persona: string
  messages: DwMsg[]
  state: DwState
  conn: 'connecting' | 'connected' | 'closed'
  es: EventSource | null
  closeTimer: number | null
  updatedAt: number
}

const MAX_CARDS = 5
const KEEP_DONE_MS = 8000
const POLL_MS = 2000

const tasks = ref<Record<string, DwTask>>({})
const order = ref<string[]>([])
const listRef = ref<HTMLElement | null>(null)
const activeBySlot: Record<number, string> = {}
let signalEs: EventSource | null = null
let pollTimer: number | null = null
let hideTimer: number | null = null
let _uidSeq = 0

const orderedTasks = computed<DwTask[]>(() =>
  order.value.map((g) => tasks.value[g]).filter(Boolean) as DwTask[]
)
const activeCount = computed(() =>
  orderedTasks.value.filter((t) => t.state === 'running' || t.state === 'queued').length
)
const overallState = computed(() => (activeCount.value > 0 ? 'connected' : 'idle'))
const overallText = computed(() => (activeCount.value > 0 ? `进行中 ${activeCount.value}` : '待信号'))

function genUid(): string {
  _uidSeq += 1
  return 'dw_' + Date.now().toString(36) + '_' + _uidSeq
}

/** 剥掉 SSE 帧可能残留的 `data:` 前缀（后端部分通道路径会双重包装 → 循环剥到底） */
function stripDataPrefix(raw: string): string {
  let s = String(raw ?? '').trim()
  let guard = 0
  while (s.startsWith('data:') && guard < 6) {
    s = s.slice(s.startsWith('data: ') ? 6 : 5).trim()
    guard += 1
  }
  return s
}
function stateText(t: DwTask): string {
  if (t.state === 'queued') return '排队中'
  if (t.state === 'done') return '已完成'
  if (t.state === 'aborted') return '已中止'
  if (t.conn === 'connecting') return '连接中'
  if (t.conn === 'closed') return '已断开'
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

function scrollBottom(): void {
  nextTick(() => {
    const el = listRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

/** 每张卡的内容容器（按 gen 存），用于卡片内自动贴底 */
const cardBodies: Record<string, HTMLElement | null> = {}
/** 贴底开关（按 gen）:默认跟随；只有用户手动上翻才置 false，滚回底部自动恢复 */
const stickFlags: Record<string, boolean> = {}
let outerStick = true

function setCardBody(gen: string, el: unknown): void {
  const e = (el as HTMLElement) || null
  cardBodies[gen] = e
  if (stickFlags[gen] === undefined) stickFlags[gen] = true
  if (e && !e.onscroll) {
    // 用户手动滚动时更新"是否跟随"；程序滚动到底部时也会命中 nearBottom → 自动恢复跟随
    e.onscroll = () => { stickFlags[gen] = nearBottom(e) }
  }
}

/** 是否已经停在底部附近 */
function nearBottom(el: HTMLElement): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 48
}

/** 卡片内贴底 + 外层列表贴底（跟随开关独立，尊重手动上翻） */
function stickToBottom(gen?: string): void {
  nextTick(() => {
    const outer = listRef.value
    if (outer && outerStick) outer.scrollTop = outer.scrollHeight
    if (gen) {
      const inner = cardBodies[gen]
      if (inner && stickFlags[gen] !== false) inner.scrollTop = inner.scrollHeight
    } else {
      for (const g of order.value) {
        const inner = cardBodies[g]
        if (inner && stickFlags[g] !== false) inner.scrollTop = inner.scrollHeight
      }
    }
  })
}

function scheduleHideIfIdle(): void {
  if (orderedTasks.value.length > 0) return
  if (hideTimer !== null) window.clearTimeout(hideTimer)
  hideTimer = window.setTimeout(() => {
    hideTimer = null
    if (orderedTasks.value.length === 0) notifyHide()
  }, 2000)
}

function removeTask(gen: string): void {
  const t = tasks.value[gen]
  if (t) {
    try { t.es?.close() } catch { /* 忽略 */ }
    if (t.closeTimer !== null) window.clearTimeout(t.closeTimer)
    delete tasks.value[gen]
  }
  order.value = order.value.filter((g) => g !== gen)
  for (const s of Object.keys(activeBySlot)) {
    if (activeBySlot[Number(s)] === gen) delete activeBySlot[Number(s)]
  }
  delete cardBodies[gen]
  delete stickFlags[gen]
  stickToBottom()
}

function trimCards(): void {
  while (order.value.length > MAX_CARDS) {
    const doneIdx = order.value.findIndex((g) => tasks.value[g] && tasks.value[g].state !== 'running' && tasks.value[g].state !== 'queued')
    const idx = doneIdx >= 0 ? doneIdx : 0
    removeTask(order.value[idx])
  }
}

function ensureTask(gen: string, slot: number, project: string, persona: string, state: DwState): DwTask {
  let t = tasks.value[gen]
  if (!t) {
    t = {
      gen, slot, project, persona, messages: [], state,
      conn: 'connecting', es: null, closeTimer: null, updatedAt: Date.now(),
    }
    tasks.value[gen] = t
    order.value.push(gen)
    trimCards()
    stickToBottom(gen)
    notifyShow()
  }
  return t
}

function appendMsg(t: DwTask, type: string, content: string, stream = false): void {
  if (!content) return
  const last = t.messages[t.messages.length - 1]
  if (stream && last && last.type === type) {
    last.content += content
  } else {
    t.messages.push({ type, content, uid: genUid() })
  }
  t.updatedAt = Date.now()
  stickToBottom(t.gen)
}

function openChannel(t: DwTask): void {
  if (t.es) return
  activeBySlot[t.slot] = t.gen
  const url = `/api/chat/stream/sec_${t.slot}_${encodeURIComponent(t.project || 'default')}?fast=1`
  const es = new EventSource(url)
  t.es = es
  es.onopen = () => { t.conn = 'connected' }
  es.onerror = () => { t.conn = 'closed' }
  es.onmessage = (ev: MessageEvent) => {
    const raw = String(ev.data ?? '')
    if (!raw) return
    let pkt: any
    try { pkt = JSON.parse(stripDataPrefix(raw)) } catch { return }
    const type = String(pkt.type || '')
    const content = String(pkt.content || '')
    if (type === 'sec_replay_begin' || type === 'sec_replay_end') return
    const activeGen = activeBySlot[t.slot]
    const target = activeGen && tasks.value[activeGen] ? tasks.value[activeGen] : t
    if (!target) return
    if (type === 'ai_reasoning' || type === 'think') appendMsg(target, 'think', content, true)
    else if (type === 'ai_output_stream') appendMsg(target, 'ai', content, true)
    else if (type === 'ai_output') appendMsg(target, 'ai', content, false)
    else if (type === 'dispatch') { if (!target.messages.length) appendMsg(target, 'dispatch', content || '已派发') }
    else if (type === 'report' || type === 'secondary_summary') {
      appendMsg(target, 'report', content)
      if (target.state === 'running') {
        target.state = pkt.terminal === 'interrupted' ? 'aborted' : 'done'
        if (target.closeTimer !== null) window.clearTimeout(target.closeTimer)
        target.closeTimer = window.setTimeout(() => {
          removeTask(target.gen)
          scheduleHideIfIdle()
        }, KEEP_DONE_MS)
      }
    }
  }
}

/** 轮询后端"正在执行 + 排队中"列表:卡片增删的唯一真相 */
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
        if (t.state !== 'queued') t.state = 'queued'
      } else {
        if (t.state === 'queued' || t.state === 'done' || t.state === 'aborted') t.state = 'running'
        openChannel(t)
      }
    }
    // 已从运行集合消失的卡 → 标记完成并进入移除倒计时
    for (const g of order.value.slice()) {
      const t = tasks.value[g]
      if (!t) continue
      if (!live.has(g) && (t.state === 'running' || t.state === 'queued')) {
        t.state = 'done'
        if (t.closeTimer !== null) window.clearTimeout(t.closeTimer)
        t.closeTimer = window.setTimeout(() => {
          removeTask(g)
          scheduleHideIfIdle()
        }, KEEP_DONE_MS)
      }
    }
    scheduleHideIfIdle()
  } catch { /* 后端未就绪时静默，下一轮重试 */ }
}

function onSignal(ev: MessageEvent): void {
  // 信号只做"立刻刷新"的加速器，卡片内容仍以轮询结果为准
  const raw = String(ev.data ?? '')
  if (!raw) return
  pollActive()
}

onMounted(() => {
  const outer = listRef.value
  if (outer) outer.onscroll = () => { outerStick = nearBottom(outer) }
  try {
    signalEs = new EventSource('/api/chat/stream/sec_dispatch_signal?fast=1')
    signalEs.onmessage = onSignal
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
.dw-state-closed { color: #ff7b72; }
.dw-body {
  flex: 1 1 auto; overflow-y: auto; padding: 8px;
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
.dw-card-body { padding: 6px 10px; max-height: 180px; overflow-y: auto; }
.dw-msg { font-size: 12px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; margin-bottom: 6px; }
.dw-msg-think { color: #8b9bb4; font-style: italic; }
.dw-msg-dispatch { color: #ffd479; }
.dw-msg-report { color: #8ce99a; }
.dw-empty { font-size: 12px; color: #5b6b85; padding: 8px; text-align: center; }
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
