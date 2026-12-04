<template>
  <!-- 【2026-12-04 B 方案·多卡】派单窗:同一窗口内按任务堆卡，全部收口后统一隐藏 -->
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
          <span class="dw-card-title">#{{ t.gen }} · 槽{{ t.slot }} · {{ t.project }}</span>
          <span class="dw-card-state">{{ stateText(t) }}</span>
        </div>
        <div class="dw-card-body">
          <div
            v-for="(m, i) in t.messages"
            :key="m.uid || i"
            :class="['dw-msg', 'dw-msg-' + (m.type || 'ai')]"
          >{{ m.content }}</div>
          <div v-if="!t.messages.length" class="dw-empty">等待输出…</div>
        </div>
      </div>
      <div v-if="!orderedTasks.length" class="dw-empty">等待派单信号…</div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * DispatchWindow.vue —— 派单独立窗口（多卡版，2026-12-04）
 *
 * 与旧单卡版的区别:
 *   ① 按 gen（=task_id）维护任务表，同一槽位/项目的流事件路由到当前活跃任务；
 *   ② 单个任务 report 只收掉它自己那张卡，不再直接关窗；
 *   ③ 全部任务收口（且卡片过期移除）后，由前端发 local://dispatch-hide 通知 Python 统一隐藏；
 *   ④ 最多同时显示 5 张卡，超出先清已完成的旧卡。
 *
 * 数据流:
 *   常驻订阅 sec_dispatch_signal → 收到 {slot, project, gen} 建卡 + 发 local://dispatch-notify 弹窗
 *   每张卡各自订阅 sec_{slot}_{project}?fast=1，事件按槽位路由到 activeBySlot[slot]
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

interface DwMsg {
  type: string
  content: string
  uid: string
}
interface DwTask {
  gen: string
  slot: number
  project: string
  messages: DwMsg[]
  state: 'running' | 'done' | 'aborted'
  conn: 'connecting' | 'connected' | 'closed'
  es: EventSource | null
  closeTimer: number | null
  updatedAt: number
}

const MAX_CARDS = 5
const KEEP_DONE_MS = 8000

const tasks = ref<Record<string, DwTask>>({})
const order = ref<string[]>([])
const listRef = ref<HTMLElement | null>(null)
const activeBySlot: Record<number, string> = {}
let signalEs: EventSource | null = null
let hideTimer: number | null = null
let _uidSeq = 0

const orderedTasks = computed<DwTask[]>(() => {
  return order.value.map((g) => tasks.value[g]).filter(Boolean) as DwTask[]
})
const runningCount = computed(() => orderedTasks.value.filter((t) => t.state === 'running').length)
const overallState = computed(() => (runningCount.value > 0 ? 'connected' : 'idle'))
const overallText = computed(() => (runningCount.value > 0 ? `执行中 ${runningCount.value}` : '待信号'))

function genUid(): string {
  _uidSeq += 1
  return 'dw_' + Date.now().toString(36) + '_' + _uidSeq
}
function stateText(t: DwTask): string {
  if (t.state === 'done') return '已完成'
  if (t.state === 'aborted') return '已中止'
  if (t.conn === 'connecting') return '连接中'
  if (t.conn === 'closed') return '已断开'
  return '执行中'
}

/** 隐藏 iframe 触发自定义协议（Qt 拦截后执行，页面不跳转） */
function fireProtocol(src: string): void {
  try {
    const ifr = document.createElement('iframe')
    ifr.style.display = 'none'
    ifr.src = src
    document.body.appendChild(ifr)
    window.setTimeout(() => { try { ifr.remove() } catch { /* 忽略 */ } }, 120)
  } catch { /* 静默 */ }
}
function notifyShow(slot: number, project: string): void {
  const q = '?slot=' + encodeURIComponent(String(slot)) + '&project=' + encodeURIComponent(String(project || 'default'))
  fireProtocol('local://dispatch-notify' + q)
  fireProtocol('ai-gzt-dispatch://notify' + q)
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

/** 收口检查:没有执行中的任务 → 等 2 秒隐藏窗口 */
function scheduleHideIfIdle(): void {
  if (runningCount.value > 0) return
  if (hideTimer !== null) window.clearTimeout(hideTimer)
  hideTimer = window.setTimeout(() => {
    hideTimer = null
    if (runningCount.value === 0) notifyHide()
  }, 2000)
}

/** 卡片数量上限:超出时先移除最早完成的卡 */
function trimCards(): void {
  while (order.value.length > MAX_CARDS) {
    const doneIdx = order.value.findIndex((g) => tasks.value[g] && tasks.value[g].state !== 'running')
    const idx = doneIdx >= 0 ? doneIdx : 0
    const g = order.value[idx]
    removeTask(g)
  }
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
}

function ensureTask(gen: string, slot: number, project: string): DwTask {
  let t = tasks.value[gen]
  if (!t) {
    t = {
      gen, slot, project, messages: [], state: 'running',
      conn: 'connecting', es: null, closeTimer: null, updatedAt: Date.now(),
    }
    tasks.value[gen] = t
    order.value.push(gen)
    trimCards()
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
  scrollBottom()
}

function openChannel(t: DwTask): void {
  try { t.es?.close() } catch { /* 忽略 */ }
  activeBySlot[t.slot] = t.gen
  const url = `/api/chat/stream/sec_${t.slot}_${encodeURIComponent(t.project || 'default')}?fast=1`
  const es = new EventSource(url)
  t.es = es
  t.conn = 'connecting'
  es.onopen = () => { t.conn = 'connected' }
  es.onerror = () => { t.conn = 'closed' }
  es.onmessage = (ev: MessageEvent) => {
    const raw = String(ev.data ?? '')
    if (!raw) return
    let pkt: any
    try { pkt = JSON.parse(raw) } catch { return }
    const type = String(pkt.type || '')
    const content = String(pkt.content || '')
    // 只有该槽位当前活跃任务的卡接收业务流
    const activeGen = activeBySlot[t.slot]
    const target = activeGen && tasks.value[activeGen] ? tasks.value[activeGen] : t
    if (!target) return
    if (type === 'ai_reasoning' || type === 'think') {
      appendMsg(target, 'think', content, true)
    } else if (type === 'ai_output_stream') {
      appendMsg(target, 'ai', content, true)
    } else if (type === 'ai_output') {
      appendMsg(target, 'ai', content, false)
    } else if (type === 'dispatch') {
      if (!target.messages.length) appendMsg(target, 'dispatch', content || '已派发')
    } else if (type === 'report' || type === 'secondary_summary') {
      appendMsg(target, 'report', content)
      target.state = pkt.terminal === 'interrupted' ? 'aborted' : 'done'
      if (target.closeTimer !== null) window.clearTimeout(target.closeTimer)
      target.closeTimer = window.setTimeout(() => {
        removeTask(target.gen)
        scheduleHideIfIdle()
      }, KEEP_DONE_MS)
      scheduleHideIfIdle()
    }
  }
}

function onSignal(ev: MessageEvent): void {
  const raw = String(ev.data ?? '')
  if (!raw) return
  let pkt: any
  try { pkt = JSON.parse(raw) } catch { return }
  if (String(pkt.type || '') !== 'dispatch_signal') return
  const gen = String(pkt.gen || '')
  const slot = Number(pkt.slot || 0)
  const project = String(pkt.project || 'default')
  if (!gen || !slot) return
  if (tasks.value[gen]) return
  const t = ensureTask(gen, slot, project)
  notifyShow(slot, project)
  openChannel(t)
  scheduleHideIfIdle()
}

onMounted(() => {
  signalEs = new EventSource('/api/chat/stream/sec_dispatch_signal?fast=1')
  signalEs.onmessage = onSignal
})
onBeforeUnmount(() => {
  try { signalEs?.close() } catch { /* 忽略 */ }
  for (const g of order.value) removeTask(g)
})
</script>

<style scoped>
.dw-root {
  width: 100%;
  height: 100%;
  background: #0b1220;
  color: #e6edf7;
  display: flex;
  flex-direction: column;
  border-radius: 10px;
  overflow: hidden;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
.dw-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: #121b2d;
  border-bottom: 1px solid #1f2b42;
  flex: 0 0 auto;
}
.dw-title { font-size: 12px; color: #9fb3d1; }
.dw-state { font-size: 12px; color: #6ea8fe; }
.dw-state-closed { color: #ff7b72; }
.dw-body {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.dw-card {
  border: 1px solid #24324d;
  border-radius: 8px;
  background: #0f1728;
  overflow: hidden;
}
.dw-card-done { border-color: #2a4a35; opacity: 0.85; }
.dw-card-aborted { border-color: #5a2a2a; opacity: 0.85; }
.dw-card-hd {
  display: flex;
  justify-content: space-between;
  padding: 6px 10px;
  background: #131e33;
  border-bottom: 1px solid #1f2b42;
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
/* 窗口透明:清掉 App.vue 外壳的白底/内边距/圆角/阴影，让深色卡片贴满窗口 */
html, body, #app { background: transparent !important; margin: 0 !important; padding: 0 !important; height: 100% !important; }
.lc-scale { background: transparent !important; }
.lc-frame {
  background: transparent !important;
  padding: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
}
</style>
