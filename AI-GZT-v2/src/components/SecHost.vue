<template>
  <!-- [FLOAT-012] 派单悬浮卡片 UI 已停用 —— 已迁移至独立窗口 DispatchWindow.vue（卡片化改造）
       🔹 原 UI 由 v-if="popupOpen && activeHost && !isFloatMode" 驱动（卡片 400×320 深色风），
          现整段停用 —— 派单到达时由独立的 QWebEngineView 窗口（FramelessWindowHint + WindowStaysOnTopHint + 可拖动）显示，
          视觉与交互对齐本卡片，不再在主窗内渲染重复卡片；
       🔹 数据层（hosts / connectSignal / openChannel / flushHost / 镜像落盘 / SSE 订阅）完整保留，
          次级页历史消息（SEC-PERSIST-003 最近 4 轮）不受影响；
       🔹 UI 相关变量与函数（popupOpen / popupPos / activeHost / activeMsgs / onDrag* / onClose /
          scrollCardToBottom / cardBodyRef / autoHideTimer）保留待回滚，当前不参与渲染。 -->
</template>

<script setup lang="ts">
/**
 * SecHost.vue —— 次级会话全局常驻宿主（SEC-HOST-001-R4 修正版）
 *
 * 【FLOAT-012·2026-10-22】派单卡片 UI 迁移至独立窗口 DispatchWindow.vue ——
 *   · 模板内卡片渲染块（原 `v-if="popupOpen && activeHost && !isFloatMode"`）已删除；
 *   · script 内 UI 相关变量/函数保留待回滚、不参与渲染:
 *     popupOpen / popupPos / activeKey / activeHost / activeMsgs / onDragStart|Move|End /
 *     onClose / cardBodyRef / scrollCardToBottom / autoHideTimer（+ 两个 UI watch）；
 *   · 数据层（hosts / connectSignal / openChannel / closeChannel / scheduleFlush /
 *     flushPending / appendThink / appendAiOutput / trimRoundsToLimit / flushHost /
 *     onStorageChange / flushAllHosts / SSE 订阅 / 镜像落盘）一字未改 —— 次级页历史消息零影响。
 *
 * 目的:次级页未打开时，也持续订阅派单事件并写"镜像文件"，
 *      使次级页打开时读到连续正确的数据（对齐主对话 + 悬浮窗的常驻范式）。
 *
 * 三处 key 唯一约定:
 *   · 通道键    :sec_{slot}_{project}
 *   · 镜像文件  :chat_secondary_{slot}_{project}
 *   · 后端真源  :secondary_{slot}_{project}
 *
 * 参照蓝本:
 *   · 建连:1.vue connectSSE  EventSource('/api/chat/stream/sec_{SLOT}_{project}?fast=1')
 *   · 落盘:1.vue persistSecMessages（localStorage + POST /api/chat/history/save）
 *   · 归并:1.vue appendThink / appendAiOutput（增量归并到同一气泡，与次级页读取口径同构）
 *   · 切项目:1.vue onStorageChange（先断后连 + 清空）
 *
 * 运行前提（R3 已闭环）:
 *   后端 orchestrator.py 已在派单时同步推送 sec_dispatch_signal 通道
 *   （payload: {type:"dispatch_signal", slot, project}），本组件据此按需建连下游通道。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
// 【SCROLL-001】补 nextTick 用于"卡片弹出 / 内容变化 → DOM 更新完再滚底"
// 【R5 修正】读取 hash 路由 query（`?mode=float` 位于 URL 的 `#` 之后，必须走路由解析，location.search 取不到）
import { useRoute } from 'vue-router'

/** 单槽位订阅句柄 */
interface Host {
  key: string          // `${slot}_${project}`
  slot: number
  project: string
  state: string        // 只读状态:待信号 / 连接中 / 已连接 / 断开 / 已完成
  es: EventSource | null
  msgs: any[]
  timer: number        // 落盘节流定时器
  roundThinkMsg: any | null   // 【R4·归并】本轮 think 气泡指针
  roundAiMsg: any | null      // 【R4·归并】本轮 ai 气泡指针
  pendingThink: string        // 【R4·归并】think 缓冲
  pendingStream: string       // 【R4·归并】ai 正文缓冲
}

/** 当前活跃订阅（宿主数据源，UI 层仅只读消费） */
const hosts = ref<Host[]>([])

/** 【SEC-HOST-002·UI 层扩展】卡片展开态（派单到达时置 true；完成态 3 秒后置 false） */
const popupOpen = ref(false)
/** 【R5 修正·治"双弹窗"】悬浮窗模式判定（URL `?mode=float`）——
 *  ⚠️ 本项目用 createWebHashHistory（hash 路由），`?mode=float` 位于 URL 的 `#` 之后，
 *  用 location.search 恒取不到（恒空）→ 恒 false（R4 实现缺陷，审查已用 Node new URL() 实测钉死）。
 *  正确写法:照抄 App.vue:102 / PageO0x2f.vue:187 —— useRoute + route.query.mode === 'float'。 */
const route = useRoute()
const isFloatMode = computed<boolean>(() => route.query.mode === 'float')
/** 【SEC-HOST-002】当前聚焦的槽位 key（`${slot}_${project}`，弹窗显示它） */
const activeKey = ref<string>('')
/** 【SEC-HOST-002】卡片位置（可拖动，localStorage 记忆；默认右下角邻位） */
const popupPos = ref<{ x: number; y: number }>((() => {
  try {
    const raw = localStorage.getItem('sec_host_popup_pos')
    if (raw) {
      const o = JSON.parse(raw)
      if (o && typeof o.x === 'number' && typeof o.y === 'number') return o
    }
  } catch {}
  return { x: Math.max(8, window.innerWidth - 416), y: 80 }
})())
/** 【SEC-HOST-002】当前聚焦 host（派单到达时切换到新槽；无则取最后一个） */
const activeHost = computed(() => hosts.value.find(h => h.key === activeKey.value) || hosts.value[hosts.value.length - 1] || null)
/** 【SEC-HOST-002·只读滚动流】弹窗内容:聚焦 host 的"本轮"消息（剥离 dispatch 结构标记，避免刷屏）
 *  【SEC-PERSIST-003·方案C】数据层 h.msgs 保留最近 4 轮，渲染层只显示"本轮" ——
 *  从最后一条 dispatch 起切片，历史轮保留在数组但不显示（卡片定位=大体查看，只显示本轮）。
 *  切片后渲染量只减不增，不增加开销。 */
const activeMsgs = computed(() => {
  const h = activeHost.value
  if (!h) return [] as any[]
  let start = 0
  for (let i = h.msgs.length - 1; i >= 0; i--) {
    if (h.msgs[i] && h.msgs[i].type === 'dispatch') { start = i; break }
  }
  return h.msgs.slice(start).filter(m => m.type !== 'dispatch').slice(-30)
})
/** 【SEC-HOST-002】完成态自动收起定时器 */
let autoHideTimer = 0
/** 【SEC-HOST-002·拖动】仅标题栏可拖（内容区保持滚动；卡片外区域点击穿透到工作台） */
let dragStart: { x: number; y: number; px: number; py: number } | null = null
function onDragStart(e: MouseEvent): void {
  dragStart = { x: e.clientX, y: e.clientY, px: popupPos.value.x, py: popupPos.value.y }
  window.addEventListener('mousemove', onDragMove)
  window.addEventListener('mouseup', onDragEnd)
}
function onDragMove(e: MouseEvent): void {
  if (!dragStart) return
  popupPos.value = { x: dragStart.px + (e.clientX - dragStart.x), y: dragStart.py + (e.clientY - dragStart.y) }
}
function onDragEnd(): void {
  dragStart = null
  try { localStorage.setItem('sec_host_popup_pos', JSON.stringify(popupPos.value)) } catch {}
  window.removeEventListener('mousemove', onDragMove)
  window.removeEventListener('mouseup', onDragEnd)
}
/** 【SEC-HOST-002】手动收起卡片（不结束任务，仅隐藏 UI；任务完成仍由 report 事件驱动 closeChannel） */
function onClose(): void { popupOpen.value = false }

/** 【SEC-HOST-002·完成态自动收起】全部槽位结束（hosts 清空）→ 3 秒后休眠收起 */
watch(() => hosts.value.length, (nv, ov) => {
  if (nv === 0 && ov > 0) {
    if (autoHideTimer) clearTimeout(autoHideTimer)
    autoHideTimer = window.setTimeout(() => { popupOpen.value = false; autoHideTimer = 0 }, 3000)
  }
})

/** 【SCROLL-001·派单卡片滚动】内容区滚动容器 ref + 智能跟随滚底（口径与 1.vue scrollToBottom 一致）
 *  · force = false（默认）:仅当用户"已在底部附近"时才跟随滚动——用户正在上翻时不打断阅读；
 *  · force = true:无条件滚到底部，用于"卡片弹出 / 首屏"等确定要看的时刻。 */
const cardBodyRef = ref<HTMLElement | null>(null)
/** 【PERF-001·方案B】滚动 rAF 合并状态:流式期间多处叠发 scrollCardToBottom，
 *  合并为同帧一次 reflow（口径与 PageO0x2f scrollToBottom 同构）。 */
let pendingScrollForce = false
let scrollRafId = 0
function scrollCardToBottom(force = false): void {
  nextTick(() => {
    // 【PERF-001·方案B】同帧多次调用合并为一次 rAF（force 取"或"语义:任一调用要求强制滚底即强制）
    pendingScrollForce = pendingScrollForce || force
    if (scrollRafId) return
    scrollRafId = requestAnimationFrame(() => {
      scrollRafId = 0
      const _force = pendingScrollForce
      pendingScrollForce = false
      const el = cardBodyRef.value
      if (!el) return
      if (!_force) {
        const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80
        if (!nearBottom) return
      }
      el.scrollTop = el.scrollHeight
    })
  })
}
/** 【SCROLL-001·弹出即滚底】卡片弹出（popupOpen 变 true）→ DOM 更新后强制滚底 */
watch(() => popupOpen.value, (nv) => { if (nv) scrollCardToBottom(true) })
/** 【SCROLL-002·强制贴底】【PERF-001·方案B·治本】
 *  原 `watch(activeMsgs, ..., { deep: true })` 每帧递归遍历整个渲染切片（O(n)）——cardBodyRef 内容长度可达 30 条，deep 开销偏高。
 *  改为只监听渲染切片"末条 content 值"（O(1)）:
 *  · 流式增量（appendAiOutput 改末条 content）→ 值变化 → 本 watch 精确触发 → 保持"直播一样贴底"；
 *  · 新气泡 push（appendThink / appendAiOutput 首次 push）→ 切片末条引用+值变化 → 同样触发；
 *  · 无关其他轮历史的 content 变化不再误触发，抠掉每帧 O(n) 遍历开销。
 *  SCROLL-002 行为零回退。 */
watch(
  () => {
    const list = activeMsgs.value
    const last = list[list.length - 1]
    return last ? String(last.content || '') : ''
  },
  () => scrollCardToBottom(true)
)

/** 生成消息稳定 uid（与 1.vue/1-2.vue genMsgUid 同款，保证镜像与页面 :key 口径一致） */
function genMsgUid(): string {
  return Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8)
}

/** 获取当前项目名（与 1.vue secProjectName 口径严格一致） */
function currentProject(): string {
  try {
    const sp = localStorage.getItem('current_selected_project')
    if (!sp) return 'default'
    try {
      const obj = JSON.parse(sp)
      return (obj && obj.project_name) || 'default'
    } catch { return sp || 'default' }
  } catch { return 'default' }
}

/** 剥离 SSE 数据帧可能残留的 `data: ` 前缀（照抄 1.vue onmessage 口径，只剥一层） */
function stripDataPrefix(raw: string): string {
  let s = String(raw ?? '')
  if (s.startsWith('data:')) s = s.slice(s.startsWith('data: ') ? 6 : 5)
  return s
}

/** 【SEC-PERSIST-003·方案C·同构 1.vue:L693】按 dispatch 边界裁轮:保留最近 maxRounds 轮（含当前轮），
 *  超出时从数组头部裁掉最早轮的全部事件。与 1.vue trimRoundsToLimit 逐字同构，
 *  保证卡片落盘口径与次级页一致（都写最近 4 轮 → 覆盖无害）；原地裁剪（splice）保持引用不变。 */
function trimRoundsToLimit(list: any[], maxRounds = 4): any[] {
  // PERF-FIX-002 P0-B: 原逻辑在 dispatch 不足 maxRounds 时完全不裁，
  // 旧数据/回放数据/事件类型变化会导致 payload 无限增长 → 加条数与字符双硬上限兜底。
  const HARD_MAX_ITEMS = 400
  const HARD_MAX_CHARS = 200000

  const starts: number[] = []
  for (let i = 0; i < list.length; i++) {
    if (list[i] && list[i].type === 'dispatch') starts.push(i)
  }

  // ① 原逻辑:dispatch 足够时按轮裁（保持原有口径不变）
  if (starts.length > maxRounds) {
    const cut = starts[starts.length - maxRounds]
    if (cut > 0) list.splice(0, cut)
  }

  // ② 兜底:按总条数硬上限裁（保尾部最新）
  if (list.length > HARD_MAX_ITEMS) {
    list.splice(0, list.length - HARD_MAX_ITEMS)
  }

  // ③ 兜底:按总字符硬上限裁（从头部丢，保尾部最新；至少保留 1 条）
  const _charOf = (m: any): number => {
    const c = m && m.content
    return typeof c === 'string' ? c.length : 0
  }
  let total = 0
  for (let i = 0; i < list.length; i++) total += _charOf(list[i])
  let drop = 0
  while (total > HARD_MAX_CHARS && drop < list.length - 1) {
    total -= _charOf(list[drop])
    drop++
  }
  if (drop > 0) list.splice(0, drop)

  return list
}

/** 写镜像文件（照抄 1.vue persistSecMessages 范式:localStorage + POST /api/chat/history/save）。
 *  镜像 = 宿主归并后的 SecMsg[] 原样落盘，与次级页 messages 逐字同构（方案 §5.4）。
 *  【SEC-PERSIST-003·方案C】落盘前先裁到最近 4 轮 —— 与次级页口径一致，即便被次级页覆盖也无害。 */
function flushHost(h: Host): void {
  // 【T-1420·批3】镜像写权归常驻主窗实例:悬浮窗实例（?mode=float）跳过写盘。
  // 主窗常驻（关掉即退应用），次级页未打开时镜像仍不断更；悬浮窗关闭则 WebView 销毁、
  // SSE 断，由它写会在关闭瞬间断更 → 退回「轮粒度接口丢中间正文段」旧病。
  if (isFloatMode.value) return
  const data = trimRoundsToLimit(h.msgs, 4)
  try { localStorage.setItem('chat_secondary_' + h.slot + '_' + h.project, JSON.stringify(data)) } catch {}
  try {
    fetch('/api/chat/history/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project: 'secondary_' + h.slot + '_' + h.project, messages: data }),
    }).catch(() => {})
  } catch {}
}

/** 落盘节流（300ms 合并，避免每字都写盘；与 1.vue 的 secPersistTimer 同思路）
 *  【R4 修正①·治"卡片空"·根因a】回调内先 flushPending(h) 把缓冲的 think/正文增量归并进 msgs，
 *  再 flushHost(h) 落盘 —— 否则流式内容只会累积在 pendingThink/pendingStream 中，从不进 msgs，
 *  卡片列表一直空、无法实时滚动显示。 */
function scheduleFlush(h: Host, persist = false): void {
  // 【PERF-FIX-001】persist=true 为「轮次边界/兜底」落盘；默认 false 表示「仅归并 UI，不落盘」
  if (persist) {
    // 边界事件:先撤掉排队中的归并 timer，立即归并 + 落盘（避免 if(h.timer)return 吞掉落盘 → 末轮丢失）
    if (h.timer) { clearTimeout(h.timer); h.timer = 0 }
    flushPending(h)
    flushHost(h)
    return
  }
  if (h.timer) return
  // 流式事件:300ms 归并进 msgs 供卡片实时渲染，但不落盘（落盘统一交给边界事件/兜底 flush）
  h.timer = window.setTimeout(() => { h.timer = 0; flushPending(h) }, 300)
}

/** 【R4 修正④】出帧:把缓冲的 think / 正文增量一次性归并提交（与 1.vue flushDomUpdates 口径一致） */
function flushPending(h: Host): void {
  if (h.pendingThink) { appendThink(h, h.pendingThink); h.pendingThink = '' }
  if (h.pendingStream) { appendAiOutput(h, h.pendingStream); h.pendingStream = '' }
}

/** 【R4 修正④·照抄 1.vue appendThink】思考增量归并到同一 think 气泡（无则新开） */
function appendThink(h: Host, text: string): void {
  if (!text) return
  if (h.roundThinkMsg && h.msgs.includes(h.roundThinkMsg)) {
    h.roundThinkMsg.content = String(h.roundThinkMsg.content || '') + text
  } else {
    h.msgs.push({ type: 'think', content: text, collapsed: false, uid: genMsgUid() })
    h.roundThinkMsg = h.msgs[h.msgs.length - 1]
  }
}

/** 【R4 修正④·照抄 1.vue appendAiOutput】AI 正文增量归并（兼容"增量 delta"与"累积 full"两种后端口径） */
function appendAiOutput(h: Host, text: string): void {
  if (!text) return
  const last = (h.roundAiMsg && h.msgs.includes(h.roundAiMsg)) ? h.roundAiMsg : null
  if (last) {
    const cur = String(last.content || '')
    if (text.length >= cur.length && text.startsWith(cur)) last.content = text
    else last.content = cur + text
  } else {
    h.msgs.push({ type: 'ai', content: text, uid: genMsgUid() })
    h.roundAiMsg = h.msgs[h.msgs.length - 1]
  }
}

/** 收尾断连:先刷缓冲、落一次盘，再关连接（保证"最后一帧"也写进镜像）。
 *  【R4 修正②】订阅生命周期结束 → 从 hosts 回收，保证同槽位第二轮派单可重新建连。 */
function closeChannel(key: string): void {
  const h = hosts.value.find(x => x.key === key)
  if (!h) return
  if (h.timer) { clearTimeout(h.timer); h.timer = 0 }
  flushPending(h)
  flushHost(h)
  try { if (h.es) h.es.close() } catch {}
  h.es = null
  h.state = '已完成'
  hosts.value = hosts.value.filter(x => x.key !== key)
}

/** 按需建连:收到派单信号后，才订阅 sec_{slot}_{project}（避免硬订 8 条撞浏览器 6 连接上限）。
 *  【SEC-PERSIST-003·方案C·治本】建 host 后、建 SSE 前，先读镜像铺入历史轮 ——
 *  让卡片 h.msgs 与次级页同口径（最近 4 轮），落盘写出去的就是 4 轮 → 覆盖无害。 */
async function openChannel(slot: number, project: string): Promise<void> {
  const key = slot + '_' + project
  if (hosts.value.some(x => x.key === key)) return
  let h: Host = {
    key, slot, project, state: '连接中', es: null, msgs: [], timer: 0,
    roundThinkMsg: null, roundAiMsg: null, pendingThink: '', pendingStream: '',
  }
  hosts.value.push(h)
  // 【R4 修正②·治"卡片空"·根因b】push 后取回响应式代理，保证 onmessage 内所有 h.xxx 操作走响应式，
  //   UI（activeMsgs computed）才能实时刷新 —— 之前闭包持有原始对象，即便有数据 UI 也不刷新。
  h = hosts.value[hosts.value.length - 1]
  // 【SEC-PERSIST-003·方案C】读镜像铺历史轮（镜像为空 → 保持 []；异常吞掉不影响建连）
  try {
    const _res = await fetch('/api/chat/history/load?project=' + encodeURIComponent('secondary_' + slot + '_' + project))
    const _j = await _res.json()
    const _md = _j && Array.isArray(_j.data) ? _j.data : []
    const _arr = _md.filter((m: any) => m && typeof m.type === 'string' && typeof m.content === 'string')
    if (_arr.length) {
      h.msgs = _arr.slice()
      trimRoundsToLimit(h.msgs, 4)
    }
  } catch {}
  // await 期间若被切项目回收（hosts 已清空）→ 不再建连、不写错项目
  if (!hosts.value.some(x => x.key === key)) return
  const es = new EventSource('/api/chat/stream/sec_' + slot + '_' + project + '?fast=1')
  h.es = es
  es.onopen = () => { h.state = '已连接' }
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(stripDataPrefix(String(ev.data ?? '')))
      // 只接收本槽位事件（与 1.vue onmessage 同口径）
      if (msg.slot != null && Number(msg.slot) !== slot) return
      // 回放起止标记不入镜像（纯控制帧，非业务内容）
      if (msg.type === 'sec_replay_begin' || msg.type === 'sec_replay_end') return
      // 【R4 修正④】按 1.vue 事件分支做增量归并，禁止逐字 chunk 直接 push（否则镜像被撑爆、与页面口径失配）
      if (msg.type === 'think' || msg.type === 'ai_reasoning') {
        const t = String(msg.content ?? msg.text ?? '')
        if (t) { h.pendingThink += t; scheduleFlush(h); }
      } else if (msg.type === 'ai_output_stream') {
        const t = String(msg.content ?? msg.text ?? '')
        if (t) { h.pendingStream += t; scheduleFlush(h); }
      } else if (msg.type === 'ai_output') {
        flushPending(h)   // 正文收尾兜底:先刷缓冲，避免尾包被吞
        const t = String(msg.content ?? msg.text ?? '')
        if (t && !h.roundAiMsg) appendAiOutput(h, t)
        h.roundThinkMsg = null
        h.roundAiMsg = null
        // 【PERF-FIX-001】正文终态 → 落盘一次（本轮的最终内容）
        flushHost(h)
      } else if (msg.type === 'dispatch') {
        // 新一轮开始 → 重置本轮气泡指针
        h.roundThinkMsg = null
        h.roundAiMsg = null
        h.msgs.push({ type: 'dispatch', content: msg.content ?? msg.text ?? '', uid: genMsgUid() })
        // 【PERF-FIX-001】轮次边界 → 立即归并 + 落盘一次
        scheduleFlush(h, true)
      } else if (msg.type === 'report' || msg.type === 'secondary_summary') {
        flushPending(h)
        const r = String(msg.content ?? msg.summary ?? '')
        // 与 1.vue 同款去重:本轮已有 ai 气泡内容同款 → 不重复 push
        const dup = h.msgs.some(m => m.type === 'ai' && String(m.content || '') === r)
        if (r && !dup) h.msgs.push({ type: 'report', content: r, uid: genMsgUid() })
        // 【PERF-FIX-001】轮次边界 → 立即归并 + 落盘一次
        scheduleFlush(h, true)
        closeChannel(key)
      }
    } catch {}
  }
  es.onerror = () => { h.state = '断开' }
}

/** 常驻派单信号订阅（1 条，常驻；收到 {slot, project} 才按需建连下游通道，规避 6 连接上限） */
let signalEs: EventSource | null = null
function connectSignal(): void {
  try {
    signalEs = new EventSource('/api/chat/stream/sec_dispatch_signal')
    signalEs.onmessage = (ev) => {
      try {
        const m = JSON.parse(stripDataPrefix(String(ev.data ?? '')))
        if (m.slot != null) {
          const pj = String(m.project || currentProject() || 'default')
          openChannel(Number(m.slot), pj)
          // 【SEC-HOST-002·弹窗唤起】派单信号到达 → 聚焦该槽 + 弹出卡片 + 重置自动收起（仅 UI 层，数据层不动）
          activeKey.value = Number(m.slot) + '_' + pj
          popupOpen.value = true
          if (autoHideTimer) { clearTimeout(autoHideTimer); autoHideTimer = 0 }
        }
      } catch {}
    }
    signalEs.onerror = () => {}   // EventSource 自带重连，无需额外逻辑
  } catch {}
}

/** 【R4 修正③·项目切换响应·照抄 1.vue onStorageChange 口径】切项目 = 整套通信通道切换:
 *  先断开全部旧槽位（清空 hosts）→ 新项目派单由常驻信号重新触发建连，杜绝"旧项目内容写进新项目镜像"的错位。 */
function onStorageChange(e: StorageEvent): void {
  if (e.key !== 'current_selected_project') return
  // 先断后连:遍历全部 hosts 关闭 SSE 并从数组回收
  for (const h of hosts.value.slice()) {
    try { if (h.es) h.es.close() } catch {}
    h.es = null
  }
  hosts.value = []
}

/** 【PERF-FIX-001】兜底落盘:遍历全部宿主，先归并再落盘（页面隐藏/卸载前调用，防最后一段丢失） */
function flushAllHosts(): void {
  try {
    for (const h of hosts.value) {
      if (h.timer) { clearTimeout(h.timer); h.timer = 0 }
      flushPending(h)
      flushHost(h)
    }
  } catch {}
}
/** 【PERF-FIX-001】页面隐藏 → 强制 flush 一次 */
function onVisibilityChange(): void {
  if (document.hidden) flushAllHosts()
}
/** 【PERF-FIX-001】页面卸载/刷新前 → 强制 flush 一次 */
function onBeforeUnloadFlush(): void {
  flushAllHosts()
}

onMounted(() => {
  connectSignal()
  window.addEventListener('storage', onStorageChange)
  // 【PERF-FIX-001】注册兜底落盘监听（页面隐藏 / 卸载刷新）
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('beforeunload', onBeforeUnloadFlush)
})
onBeforeUnmount(() => {
  // 【T-1487】SPA 路由切走时 visibilitychange / beforeunload 均不触发 → 卸载前先强制归并+落盘，
  // 防 300ms 缓冲中的 pendingThink / pendingStream 随组件卸载丢失（必须放在关闭连接之前）
  flushAllHosts()
  try { if (signalEs) signalEs.close() } catch {}
  for (const h of hosts.value) { try { if (h.es) h.es.close() } catch {} }
  window.removeEventListener('storage', onStorageChange)
  // 【PERF-FIX-001】移除本批新增的兜底落盘监听，避免卸载后仍响应页面事件
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('beforeunload', onBeforeUnloadFlush)
  // 【SEC-HOST-002】清理 UI 定时器与拖动监听，避免悬挂
  if (autoHideTimer) { clearTimeout(autoHideTimer); autoHideTimer = 0 }
  window.removeEventListener('mousemove', onDragMove)
  window.removeEventListener('mouseup', onDragEnd)
})
</script>

<style scoped>
/* 【SEC-HOST-002·L1】派单悬浮卡片:
   · 固定定位、仅占自身尺寸（不铺满、不加半透明蒙层、不做 modal）—— 其余区域点击穿透到工作台；
   · z-index 高于工作台；卡片自身 pointer-events: auto 以支持拖动/收起/滚动，不影响页面其他区域。 */
.sec-host-card {
  position: fixed;
  width: 400px;
  max-width: calc(100vw - 16px);
  height: 320px;
  max-height: calc(100vh - 16px);
  z-index: 9999;
  display: flex;
  flex-direction: column;
  background: rgba(28, 28, 32, 0.94);
  color: #f5f5f5;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
  font-size: 12px;
  line-height: 1.55;
  overflow: hidden;
  pointer-events: auto;
}
/* 标题栏:拖动柄 + 收起按钮（仅这一行触发拖动） */
.sec-host-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 8px;
  background: rgba(255, 255, 255, 0.06);
  cursor: move;
  user-select: none;
}
.sec-host-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sec-host-x {
  margin-left: 8px;
  padding: 0 4px;
  cursor: pointer;
  color: #bbb;
}
.sec-host-x:hover { color: #fff; }
/* 内容区:只读滚动流（无输入、无按钮、不回溯） */
.sec-host-bd {
  flex: 1;
  padding: 6px 8px;
  overflow-y: auto;
  overflow-x: hidden;
  word-break: break-word;
  white-space: pre-wrap;
}
.sec-host-msg { margin: 2px 0; }
.sec-host-think { color: #9aa4b2; font-style: italic; }
.sec-host-ai { color: #eaeaea; }
.sec-host-report { color: #7dd87d; }
.sec-host-empty { color: #888; font-style: italic; }
</style>