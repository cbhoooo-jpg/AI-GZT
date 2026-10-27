<template>
  <!-- 【FLOAT-002·P1】派单独立窗口专用页:只读展示，无输入框、无历史回溯、不落盘 -->
  <div class="dw-root">
    <div class="dw-hd">
      <span class="dw-title">🔹 派单 · 槽{{ currentSlot || '-' }} · {{ currentProject || '等待信号' }}</span>
      <span class="dw-state" :class="'dw-state-' + connState">{{ connStateText }}</span>
    </div>
    <div ref="listRef" class="dw-body">
      <div
        v-for="(m, i) in messages"
        :key="m.uid || i"
        :class="['dw-msg', 'dw-msg-' + (m.type || 'ai')]"
      >{{ m.content }}</div>
      <div v-if="!messages.length" class="dw-empty">等待派单信号…</div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * DispatchWindow.vue —— 派单独立窗口专用页（FLOAT-002·P1）
 *
 * 形态:由 main.py 新增的 dispatch_window（QWebEngineView）加载
 *      http://127.0.0.1:{port}/webapp/#/dispatch-window
 *      标准窗口（系统标题栏可拖），可拖到屏幕任意位置（含移出主通道）。
 *
 * 数据流（零 QWebChannel 依赖，与 main.py 既有 local://open-ai-workbench 同款拦截范式）:
 *   ① 常驻订阅 /api/chat/stream/sec_dispatch_signal（与 SecHost.vue 同一频道）
 *   ② 收到 {slot, project} → 隐藏 iframe 导航自定义协议
 *      ai-gzt-dispatch://notify?slot=X&project=Y
 *      → main.py 的 DispatchWebPage.acceptNavigationRequest 拦截 → dispatch_window.show()+raise()
 *   ③ 同步建连 /api/chat/stream/sec_{slot}_{project}?fast=1 拿业务流并渲染
 *
 * 定位:只读展示窗口 —— 历史镜像落盘由常驻宿主 SecHost.vue 负责，本页不写盘。
 * TODO(P2): 与 SecHost.vue 的 SSE 归并逻辑存在重复，P2 抽成 useSecSSE composable。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

/** 单条消息（与 SecHost 同构，仅 UI 消费） */
interface DwMsg {
  type: string
  content: string
  uid: string
}

/** 当前会话消息流 */
const messages = ref<DwMsg[]>([])
/** 消息容器（滚底用） */
const listRef = ref<HTMLElement | null>(null)
/** 当前订阅槽位号 / 项目名（标题栏展示） */
const currentSlot = ref(0)
const currentProject = ref('')
/** 连接状态（待信号 / 连接中 / 已连接 / 已断开） */
const connState = ref<'idle' | 'connecting' | 'connected' | 'closed'>('idle')

const connStateText = computed<string>(() => {
  switch (connState.value) {
    case 'connecting': return '连接中'
    case 'connected': return '已连接'
    case 'closed': return '已断开'
    default: return '待信号'
  }
})

/** 消息唯一 uid（避免 :key 抖动） */
let _uidSeq = 0
function genMsgUid(): string {
  _uidSeq += 1
  return 'dw_' + Date.now().toString(36) + '_' + _uidSeq
}

/** 剥离 SSE 数据帧可能残留的 `data: ` 前缀（照抄 SecHost.vue 口径，只剥一层） */
function stripDataPrefix(raw: string): string {
  let s = String(raw ?? '')
  if (s.startsWith('data:')) s = s.slice(s.startsWith('data: ') ? 6 : 5)
  return s
}
/**
 * 【FLOAT-006·预案A·派单唤起桥】反向通知 Python 展示独立窗口。
 * 原理:创建隐藏 iframe 导航自定义协议，main.py 的 DispatchWebPage.acceptNavigationRequest
 *      拦截该协议前缀后 show()+raise_() 并 return False 取消导航 —— 页面零跳转、零闪烁。
 * 双协议并发（FLOAT-006 修复）:
 *   · 主:local://dispatch-notify?slot=X&project=Y      （与 PageO0x2f 的 local://open-ai-workbench 同款，项目已验证可用）
 *   · 兜底:ai-gzt-dispatch://notify?slot=X&project=Y    （P1 原协议保留，兼容旧路径）
 *   Python 侧有 1 秒去重（同槽同项目只处理一次），双发不会双弹窗。
 * 兜底:iframe 用完即销毁，避免残留 DOM 节点。
 */
function fireProtocolIframe(proto: string): void {
  try {
    const ifr = document.createElement('iframe')
    ifr.style.display = 'none'
    ifr.src = proto
    document.body.appendChild(ifr)
    // 120ms 后回收（足够 Qt 拦截该导航请求）
    window.setTimeout(() => { try { ifr.remove() } catch { /* 忽略 */ } }, 120)
  } catch { /* 静默兜底:单条失败不影响另一条 */ }
}

function notifyPython(slot: number, project: string): void {
  const q = '?slot=' + encodeURIComponent(String(slot))
    + '&project=' + encodeURIComponent(String(project || 'default'))
  // 双协议并发:local:// 为主（项目已验证可行），ai-gzt-dispatch:// 为兜底（P1 原路径）
  fireProtocolIframe('local://dispatch-notify' + q)
  fireProtocolIframe('ai-gzt-dispatch://notify' + q)
}

/** 本轮 think 气泡指针（增量归并到同一气泡） */
let roundThinkMsg: DwMsg | null = null
/** 本轮 ai 气泡指针 */
let roundAiMsg: DwMsg | null = null

/** 思考增量归并到同一 think 气泡（无则新开；照抄 SecHost.vue appendThink 口径） */
function appendThink(text: string): void {
  if (!text) return
  if (roundThinkMsg && messages.value.includes(roundThinkMsg)) {
    roundThinkMsg.content = String(roundThinkMsg.content || '') + text
  } else {
    messages.value.push({ type: 'think', content: text, uid: genMsgUid() })
    roundThinkMsg = messages.value[messages.value.length - 1]
  }
}

/** AI 正文增量归并（兼容"增量 delta"与"累积 full"两种后端口径；照抄 SecHost.vue appendAiOutput） */
function appendAiOutput(text: string): void {
  if (!text) return
  const last = (roundAiMsg && messages.value.includes(roundAiMsg)) ? roundAiMsg : null
  if (last) {
    const cur = String(last.content || '')
    if (text.length >= cur.length && text.startsWith(cur)) last.content = text
    else last.content = cur + text
  } else {
    messages.value.push({ type: 'ai', content: text, uid: genMsgUid() })
    roundAiMsg = messages.value[messages.value.length - 1]
  }
}

/** 滚动到底部（派单窗口内容只增不减，恒贴底；DOM 未就绪时静默跳过） */
function scrollToBottom(): void {
  const el = listRef.value
  if (!el) return
  el.scrollTop = el.scrollHeight
}

/** 业务通道句柄（sec_{slot}_{project}） */
let secEs: EventSource | null = null
/** 派单信号常驻通道句柄（sec_dispatch_signal） */
let signalEs: EventSource | null = null
/** 当前业务通道 key（切槽时先断旧连新） */
let currentKey = ''

/** 关闭业务通道（切槽 / 卸载时调用） */
function closeChannel(): void {
  try { if (secEs) secEs.close() } catch { /* 忽略 */ }
  secEs = null
  currentKey = ''
  connState.value = 'closed'
}
/** 【SCROLL】rAF 合并滚动:流式高频写入时每帧最多滚一次，避免抖动 */
let scrollRafId = 0
function scheduleScroll(): void {
  if (scrollRafId) return
  scrollRafId = window.requestAnimationFrame(() => {
    scrollRafId = 0
    scrollToBottom()
  })
}

/** 建连业务通道 sec_{slot}_{project}?fast=1（每次派单信号到 → 展示最新一轮） */
function openChannel(slot: number, project: string, gen: string): void {
  // 【2026-10-26 方向4·重派必刷新（玲珑裁决③）】key 纳入派单代次（gen = orchestrator 的 task_id，
  //   _new_task_id 单调递增、永不复用）:
  //   · 同槽同项目 **不同代次**（主控重派）→ key 不同 → 不复用 → closeChannel + 清屏 + 重建，
  //     内容刷新为新任务 → 修复「窗口还在、但重派没反应」；
  //   · 同槽同项目 **同代次** + 连接仍 OPEN → 复用（不打断正在进行的流，行为与改动前一致）；
  //   · 旧链路无 gen → 空串，同槽同项目仍按原逻辑复用/重连（零回归）。
  const key = slot + '_' + project + '_' + gen
  // 【2026-10-25 残留根因D·防御性最小修复】同槽同项目复用判据加「连接仍处于 OPEN」校验。
  //   原判据只判 `secEs` 对象是否存在 → 若通道已断开/半死（readyState=CLOSED/CONNECTING，
  //   例如断网、服务重启、浏览器掐流），再次派单会直接 return 而复用一条死连接
  //   → 新一轮派单内容永远进不来（表现为"窗口在、但内容不刷新"）。
  //   现改为:连接仍 OPEN → 复用（行为不变，避免重复派单信号打断正在进行的流）；
  //          已断开/未就绪 → 先 close 旧连接再强制重连（自愈，且零协议改动、零后端改动）。
  if (currentKey === key && secEs && secEs.readyState === EventSource.OPEN) return
  closeChannel()
  // 新一轮:清空旧内容 + 重置气泡指针（本页只展示最新派单）
  messages.value = []
  roundThinkMsg = null
  roundAiMsg = null
  currentSlot.value = slot
  currentProject.value = project
  currentKey = key
  connState.value = 'connecting'
  try {
    const es = new EventSource('/api/chat/stream/sec_' + slot + '_' + project + '?fast=1')
    secEs = es
    es.onopen = () => { connState.value = 'connected' }
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(stripDataPrefix(String(ev.data ?? '')))
        // 只接收本槽位事件（与 SecHost.vue onmessage 同口径）
        if (msg.slot != null && Number(msg.slot) !== slot) return
        // 回放起止标记不入列表（纯控制帧）
        if (msg.type === 'sec_replay_begin' || msg.type === 'sec_replay_end') return
        if (msg.type === 'think' || msg.type === 'ai_reasoning') {
          const t = String(msg.content ?? msg.text ?? '')
          if (t) { appendThink(t); scheduleScroll() }
        } else if (msg.type === 'ai_output_stream') {
          const t = String(msg.content ?? msg.text ?? '')
          if (t) { appendAiOutput(t); scheduleScroll() }
        } else if (msg.type === 'ai_output') {
          const t = String(msg.content ?? msg.text ?? '')
          if (t && !roundAiMsg) appendAiOutput(t)
          roundThinkMsg = null
          roundAiMsg = null
          scheduleScroll()
        } else if (msg.type === 'dispatch') {
          // 新一轮派发 → 重置本轮指针 + 新气泡
          roundThinkMsg = null
          roundAiMsg = null
          messages.value.push({ type: 'dispatch', content: String(msg.content ?? msg.text ?? ''), uid: genMsgUid() })
          scheduleScroll()
        } else if (msg.type === 'report' || msg.type === 'secondary_summary') {
          const r = String(msg.content ?? msg.summary ?? '')
          const dup = messages.value.some(m => m.type === 'ai' && String(m.content || '') === r)
          if (r && !dup) messages.value.push({ type: 'report', content: r, uid: genMsgUid() })
          scheduleScroll()
        }
      } catch { /* 忽略单帧解析异常，不影响后续帧 */ }
    }
    es.onerror = () => { connState.value = 'closed' }
  } catch {
    connState.value = 'closed'
  }
}

/** 常驻派单信号订阅:收到 {slot, project} → 反向唤起 Python 窗口 + 建连业务通道 */
function connectSignal(): void {
  try {
    signalEs = new EventSource('/api/chat/stream/sec_dispatch_signal')
    signalEs.onmessage = (ev) => {
      try {
        const m = JSON.parse(stripDataPrefix(String(ev.data ?? '')))
        if (m.slot == null) return
        const slot = Number(m.slot)
        const project = String(m.project || 'default')
        // 【2026-10-26 方向4】消费派单代次:orchestrator 广播的 gen（= task_id）
        //   代次变化 → openChannel 内部 key 不同 → 清屏 + 重建通道（内容刷新为新任务）。
        //   notifyPython 不加 gen:Python 侧 acceptNavigationRequest 只解析 slot/project，
        //   加 gen 属无谓协议扩张，故不动。
        const gen = String(m.gen || '')
        // ① 反向通知 Python 展示独立窗口（自定义协议，零依赖）
        notifyPython(slot, project)
        // ② 建连业务通道拿内容
        openChannel(slot, project, gen)
      } catch { /* 忽略单帧解析异常 */ }
    }
    signalEs.onerror = () => { /* EventSource 自带重连，无需额外逻辑 */ }
  } catch { /* 静默兜底 */ }
}

/** 消息条数变化 → DOM 更新后滚底（新增气泡场景） */
watch(() => messages.value.length, () => { nextTick(() => scheduleScroll()) })

onMounted(() => {
  // 常驻订阅派单信号（窗口初始隐藏，收到信号才由 Python 侧 show）
  connectSignal()
})

onBeforeUnmount(() => {
  try { if (signalEs) signalEs.close() } catch { /* 忽略 */ }
  closeChannel()
  if (scrollRafId) { window.cancelAnimationFrame(scrollRafId); scrollRafId = 0 }
})
</script>

<style scoped>
/* 【FLOAT-002·P1】派单独立窗口样式:浅色、贴主题令牌（var(--primary)），交互元素零图标 */
/* 【FLOAT-012】深色卡片风:配色对齐 SecHost.vue 的 .sec-host-card（rgba(28,28,32,0.94) / 圆角 10px / 边框 / 阴影） */
.dw-root {
  display: flex;
  flex-direction: column;
  height: 100vh;
  font-size: 12px;
  line-height: 1.55;
  color: #f5f5f5;
  background: rgba(28, 28, 32, 0.94);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
  overflow: hidden;
}
/* 【FLOAT-012】标题栏 = 拖动柄视觉提示（cursor:move 让用户知道可按住拖窗） */
.dw-hd {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.10);
  background: rgba(255, 255, 255, 0.06);
  cursor: move;
  user-select: none;
}
.dw-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}
.dw-state {
  flex: 0 0 auto;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 12px;
  background: rgba(255, 255, 255, 0.12);
  color: #c9d1d9;
}
.dw-state-connected { background: rgba(125, 216, 125, 0.18); color: #7dd87d; }
.dw-state-connecting { background: rgba(255, 125, 0, 0.18); color: #ffb066; }
.dw-state-closed { background: rgba(245, 63, 63, 0.18); color: #ff8080; }
.dw-body {
  flex: 1 1 auto;
  padding: 10px 12px;
  overflow-y: auto;
  overflow-x: hidden;
  word-break: break-word;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  line-height: 1.6;
}
.dw-msg { margin: 4px 0; }
.dw-msg-think { color: #9aa4b2; font-style: italic; }
.dw-msg-dispatch {
  margin: 10px 0 6px;
  padding: 6px 10px;
  border-left: 3px solid rgba(255, 255, 255, 0.35);
  background: rgba(255, 255, 255, 0.08);
  color: #c9d1d9;
  border-radius: 4px;
}
.dw-msg-report { color: #7dd87d; }
.dw-empty {
  padding: 40px 0;
  text-align: center;
  color: #888;
  font-style: italic;
}

/* 【FLOAT-016】白边去除 ④:网页内容层透明化（派单窗口作用域内，主窗零影响）
   作用域判定依据:main.py 用独立 QWebEngineProfile（off-the-record）加载
   http://127.0.0.1:{port}/webapp/#/dispatch-window —— 该 profile 是独立的 renderer 进程 + 独立 localStorage，
   与主窗 SPA 完全隔离；#/dispatch-window 路由唯一渲染本组件，
   故本段 :global() 只在这个独立 SPA 实例内生效，主窗 / 其他 30+ 页面完全不受影响。

   4 层白边根因链（必须同时全部改掉，缺一层白边会换个形式继续存在）:
     ① dispatch_window.setStyleSheet("background-color:#ffffff") —— main.py 已删
     ② QWebEngineView 默认白底 —— main.py 已 page().setBackgroundColor(transparent)
     ③ html / body 默认白底 —— 本段清理
     ④ .lc-frame 白底 + 16px padding —— 本段清理（这是用户截图里那圈白边的真元凶，
        因为派单窗口 URL 不带 ?mode=float，App.vue 的 .lc-frame.lc-frame-float { padding:0 } 未命中，
        .lc-frame 的 padding:16px + background:#ffffff + border-radius:6px + box-shadow 全部生效，
        深色 .dw-root 四周被 16px 白框包裹） */
:global(html),
:global(body),
:global(#app) {
  background: transparent !important;
  margin: 0 !important;
  padding: 0 !important;
  height: 100% !important;
}
/* .lc-scale 是 App.vue 的视口缩放容器（#app 的直接子元素）—— 透明化后其子级 .lc-frame 才能
   透出窗口透明背景，否则 #f2f3f5 灰底会从这一层渗出 */
:global(.lc-scale) {
  background: transparent !important;
}
/* 🔴 白边真元凶:清掉 .lc-frame 的外层白底 / 16px 内边距 / 圆角 / 阴影，
   使深色卡片能贴满整个窗口、圆角外直接透出桌面。
   宽高行为保留（.lc-frame 原有 width:100%;height:100% 不动），仅清视觉层，最小改动。 */
:global(.lc-frame) {
  background: transparent !important;
  padding: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
}
</style>