<!--
  页面《首页》　路由:/page-o0x2f（pageO0x2f）
  项目:未命名项目　导出时间:2026-10-06T15:46:36.906Z
  [AI-FILL] 本文件为低代码平台生成的骨架，所有 [AI-FILL] 标记处需由 AI / 开发者补全真实逻辑。
  该页面为首页，router 草稿中作为默认重定向目标。
-->
<template>
  <div class="box-div-8ouzx" :class="{ 'float-mode': isFloat }">
    <div class="box-div-62xqx">
      <div class="box-div-yanfg">
        <img class="box-span-3ttij" src="/assets/icons/logo.png" />
        <span class="box-span-6kcox">AI-GZT</span>
        <button class="box-button-gvyw3" type="button" @click="goPagePageO0x2f()" :class="{ 'lc-nav-active': route.path === '/page-o0x2f' }">主对话</button>
        <button class="box-button-hyhye" type="button" @click="goPage1()" :class="{ 'lc-nav-active': route.path === '/1' }">次级对话</button>
        <button class="box-button-ebs5o" type="button" @click="goPage2()" :class="{ 'lc-nav-active': route.path === '/2' }">仓库</button>
        <button class="box-button-lnrux" type="button" @click="goPage3()" :class="{ 'lc-nav-active': route.path === '/3' }">模型配置</button>
        <button class="box-button-poots" type="button" @click="goPage4()" :class="{ 'lc-nav-active': route.path === '/4' }">系统配置</button>
        <button class="box-button-v4ho7" type="button" @click="goPage5()" :class="{ 'lc-nav-active': route.path === '/5' }">备份</button>
        <button class="box-button-wr90q" type="button" @click="goPage6()" :class="{ 'lc-nav-active': route.path === '/6' }">日志</button>
      <button class="box-button-wr90q" type="button" @click="goPage11()" :class="{ 'lc-nav-active': route.path === '/11' }">统计看板</button>
        <button class="box-button-0ihym" type="button" @click="goPage7()" :class="{ 'lc-nav-active': route.path === '/7' }">任务</button>
        <button class="box-button-zjopk" type="button" @click="goPage8()" :class="{ 'lc-nav-active': route.path === '/8' }">插件</button>
        <button class="box-button-71sid" type="button" @click="goPage10()" :class="{ 'lc-nav-active': route.path === '/10' }">关于</button>
        <div class="box-div-2uaow">
          <p class="box-p-4xtqa">版本V2.0</p>
        </div>
      </div>
      <div class="box-div-35526">
        <div class="box-div-bk778">
          <div class="box-div-9a58f">
            <div class="box-div-59iim">
              <h2 class="box-h2-l1ula">{{ personaName || '主控' }}</h2>
              <div class="box-div-j3t1o">
                <div class="box-div-7d3d1">
                  <!-- 选择项目下拉框:对齐 web 版 chat_ui.html 的 projectSelector，插在「开启新对话」之后 -->
                  <!-- 【T-198】@focus 改为内联调用：原 `@focus="loadProjects"` 会把 FocusEvent 当作
                       retryLeft 传入（签名 retryLeft = 2），导致 vue-tsc 报 TS2345。此处显式无参调用。 -->
                  <select class="box-select-644z5" v-model="curProject" @focus="loadProjects()" @change="switchProject">
                    <option value="">（全局）请选择项目</option>
                    <option v-for="p in projects" :key="p.project_id || p.project_name" :value="JSON.stringify(p)">{{ p.project_name }}</option>
                  </select>
                </div>
                <!-- 【阶段5-2·M2】点击改走 toggleThinkMode():
                     原 @click="thinkMode = !thinkMode" 只改本地 ref，刷新/重启必回默认 true（无持久化）。
                     新函数 = 本地取反（即时响应）+ 异步 POST /api/config/set 落盘。 -->
                <div class="box-div-mqz2q" @click="toggleThinkMode()" style="cursor:pointer;">
                  <span class="box-span-cbnsx">思考</span>
                  <div class="box-div-7pnux" :class="{ 'think-on': thinkMode }">
                    <div class="box-div-1w4rg"></div>
                  </div>
                </div>
              </div>
            </div>
            <div class="box-div-4w6en">
              <!-- 【显示优化】加 ref 供 scrollToBottom() 拿到滚动容器 DOM，实现新内容自动滚到底部 -->
              <div class="box-div-wvyv4" ref="msgListRef">
                <!-- 【RENDER-002】"加载更早"入口:默认只渲染最近 20 条，点击后一次性全展开（纯文字，无图标） -->
                <button v-if="hasEarlierHidden" class="box-button-loadmore" type="button" @click="handleExpandAll">加载更早</button>
                <!-- 阶段5-1（V1 主线口径）:消息流 v-for，任务卡作为 type='task' 条目融流；思考关闭时 think 气泡不渲染 -->
                <template v-for="(m, i) in visibleMessages" :key="i">
                  <div v-if="m.type === 'user'" class="box-div-d1c5j">
                    <span class="box-span-i5aio">我</span>
                    <div class="box-div-dlklc" :class="{ 'msg-folded': m.collapsed }">
                      <span class="box-span-vlxkl">{{ m.content }}</span>
                      <!-- 【批4·C4】待发小字:主窗已投递、悬浮窗尚未落盘回广播（纯展示，不落盘、不参与去重） -->
                      <span v-if="m.pending" style="margin-left:8px;font-size:12px;opacity:0.75;">发送中…</span>
                      <!-- 【附件方案②】用户气泡内直接渲染附件（完全对齐旧页 chat_ui.html L982-993）:
                           图片 → 缩略图，点击新窗打开原图（window.open，与你拍板口径一致，零新组件）；
                           其它 → 文件卡（📄 文件名 + 下载链接）。
                           渲染位置与旧页一致:挂在"消息内容区"内，不是独立消息。 -->
                      <div class="msg-attachments" v-if="m.attachments && m.attachments.length">
                        <template v-for="(a, ai) in m.attachments" :key="ai">
                          <img
                            v-if="a.file_type === 'image'"
                            class="msg-attach-img"
                            :src="a.url"
                            :title="a.original_name"
                            @click="openImage(a.url)"
                          />
                          <div v-else class="msg-attach-file">
                            <span>📄</span>
                            <span class="msg-attach-name">{{ a.original_name }}</span>
                            <a :href="a.url" target="_blank" class="msg-attach-dl">下载</a>
                          </div>
                        </template>
                      </div>
                    </div>
                    <div class="box-div-msgact">
                      <button class="box-button-msgact" type="button" @click="toggleFold(m)">{{ m.collapsed ? '▸' : '▾' }}</button>
                      <button class="box-button-msgact" type="button" @click="handleCopyText(String(m.content || ''))">⧉</button>
                    </div>
                  </div>
                  <div v-else-if="m.type === 'think'" class="box-div-0fxg5">
                    <div class="box-div-248pp">
                      <button class="box-button-7k8i5" type="button" @click="toggleFold(m)">{{ m.collapsed ? '▸' : '▾' }}</button>
                      <span class="box-span-9q2h1">AI思考过程</span>
                      <button class="box-button-2seb1" type="button" @click="handleCopyThink">⧉</button>
                    </div>
                    <div class="box-div-m1e8x" v-show="!m.collapsed">
                      <span class="box-span-mugyd">{{ m.content }}</span>
                    </div>
                  </div>
                                    <div v-else-if="m.type === 'secondaryMsg'" class="box-div-e9vp9">
                    <!-- 【头像接入】改传整条消息:m 内同时含 slot（首选）与 role（反查兜底），
                         由 senderIcon() 内部决定切图，模板侧不再只看 role。 -->
                    <img class="box-span-fq7xn" :src="senderIcon(m)" alt="AI" />
                    <!-- 【视觉分层·M1】系统派发 / 次级回报专属 class「msg-sys」:
                         灰底蓝字 + 浅蓝描边，与「用户蓝底白字」「AI 白底描边」三向区分。
                         只挂 secondaryMsg 分支，下方 else 的 AI 分支不挂 → 两类消息彻底分开。
                         类定义见文件末尾 .msg-sys / .msg-sys-text（全部走全局主题令牌）。 -->
                    <div class="box-div-tn7ye msg-sys" :class="{ 'msg-folded': m.collapsed }">
                      <div style="font-size:12px;color:#86909c;margin-bottom:4px;">来自 {{ m.role || '次级' }} 的消息</div>
                      <!-- 折叠态挂「内容容器 div」（与相邻 else AI 气泡口径完全一致，本页此前是全页唯一挂在内容 span 上的气泡）；
                           按钮容器与内容容器同级 → 展开/折叠时按钮位置恒定，与主控其余气泡统一 -->
                      <!-- 【视觉分层·M2】系统派发正文加「msg-sys-text」→ 蓝字（var(--primary)），
                           与灰底构成"灰底蓝字"；下方 AI 分支的 box-span-faprc 不挂，保持深色正文。 -->
                      <span class="box-span-faprc msg-sys-text">{{ m.content }}</span>
                    </div>
                    <div class="box-div-msgact">
                      <button class="box-button-msgact" type="button" @click="toggleFold(m)">{{ m.collapsed ? '▸' : '▾' }}</button>
                      <button class="box-button-msgact" type="button" @click="handleCopyText(String(m.content || ''))">⧉</button>
                    </div>
                  </div>
                  <!-- 【T-276】定时任务触发分隔条（居中）:点击可查看该次执行报告 -->
                  <div v-else-if="m.type === 'scheduled'" class="msg-sched-sep"
                       :class="{ 'msg-sched-fail': m.status === 'fail', 'msg-sched-clickable': !!m.report_file }"
                       @click="openScheduledReport(m)">
                    <span class="msg-sched-line"></span>
                    <span class="msg-sched-label">⏰ 定时任务「{{ m.task_name || '定时任务' }}」已触发{{ m.time ? ' · ' + m.time : '' }}<template v-if="m.status === 'fail'"> · 执行失败</template></span>
                    <span v-if="m.report_file" class="msg-sched-report">查看报告</span>
                    <span class="msg-sched-line"></span>
                  </div>
                  <div v-else class="box-div-e9vp9">
                    <img class="box-span-fq7xn" src="/assets/icons/logo.png" alt="AI" />
                    <div class="box-div-tn7ye" :class="{ 'msg-folded': m.collapsed, 'msg-sched-ai': m.source === 'scheduled', 'msg-sched-ai-fail': m.source === 'scheduled' && m.status === 'fail' }">
                      <!-- 【BLANK-001】展示层收敛:气泡开头与工具调用起始标记前的连续空行（不改数据、不落盘） -->
                      <span class="box-span-faprc">{{ normalizeBubbleText(m.content) }}</span>
                    </div>
                    <div class="box-div-msgact">
                      <button class="box-button-msgact" type="button" @click="toggleFold(m)">{{ m.collapsed ? '▸' : '▾' }}</button>
                      <button class="box-button-msgact" type="button" @click="handleCopyText(String(m.content || ''))">⧉</button>
                    </div>
                  </div>
                </template>
              </div>
              <div class="box-div-b2oll">
                <!-- 附件预览条:截图 / 上传文件后即时可见 + ✕ 可取消（对齐 chat_ui.html 的 renderAttachments） -->
                <div class="box-div-attach" v-if="attachments.length">
                  <div class="box-attach-item" v-for="(a, i) in attachments" :key="i">
                    <img v-if="a.file_type === 'image'" class="box-attach-thumb" :src="a.url" :alt="a.original_name || '截图'" />
                    <span v-else class="box-attach-name">📄 {{ a.original_name || '文件' }}</span>
                    <button class="box-attach-del" type="button" @click="attachments.splice(i, 1)">×</button>
                  </div>
                </div>
                <!-- 记忆压缩状态卡：非模态、固定在输入区上方，压缩期间持续显示 -->
                <div v-if="compactionBanner.visible"
                     class="context-compaction-card"
                     :class="'is-' + compactionBanner.phase">
                  <span v-if="compactionBanner.phase === 'running'" class="context-compaction-spinner"></span>
                  <span v-else class="context-compaction-mark">{{ compactionBanner.phase === 'done' ? '✓' : '⚠' }}</span>
                  <div class="context-compaction-body">
                    <div class="context-compaction-title">
                      {{ compactionBanner.title }}
                      <span v-if="compactionBanner.phase === 'running'">（已等待 {{ compactionBanner.elapsed }} 秒）</span>
                    </div>
                    <div class="context-compaction-detail">{{ compactionBanner.detail }}</div>
                  </div>
                  <button v-if="compactionBanner.phase !== 'running'"
                          class="context-compaction-close" type="button"
                          title="关闭提示" @click="hideCompactionBanner">×</button>
                </div>
                <div class="box-div-1qfcv">
                  <button class="box-button-3h58p" type="button" @click="handleScreenshot">截图</button>
                  <button class="box-button-qit6d" type="button" @click="handleSendFile">发送文件</button>
                  <!-- 悬浮窗专用:打开工作台（复用旧悬浮窗 local:// 协议拦截，后端零改动） -->
                  <button v-if="isFloat" class="box-button-qit6d" type="button" @click="handleOpenWorkbench">打开工作台</button>
                  <!-- 独立中断按钮：不占用发送按钮的中途信息追加语义，随时可中断当前模型连接 -->
                  <button class="box-button-qit6d box-button-stop" type="button"
                          :disabled="!taskActive || stopping"
                          :title="taskActive ? '中断当前模型连接' : '当前没有正在生成的模型输出'"
                          @click="handleStopChat">
                    {{ stopping ? '中断中…' : '中断' }}
                  </button>
                  <div class="box-div-nkke7" :class="{ 'energy-active': taskActive }">
                    <div class="box-div-z2jyo"></div>
                    <div class="box-div-scpjn"></div>
                    <div class="box-div-7dnug"></div>
                    <div class="box-div-y55zw"></div>
                    <div class="box-div-e930y"></div>
                    <div class="box-div-v0zkl"></div>
                    <div class="box-div-5bh4j"></div>
                    <div class="box-div-lynj2"></div>
                    <div class="box-div-6wvrj"></div>
                  </div>
                </div>
                <div class="box-div-sfe42">
                  <textarea class="box-textarea-6jw94" v-model="chatInput" placeholder="请输入内容……" rows="3"></textarea>
                  <button class="box-button-ery33" type="button" @click="handleChatSend">发送</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 右上角待确认入口：悬停展开列表，点击项打开右侧抽屉 -->
      <div class="task-hover" v-if="pendingCount > 0"
           @mouseenter="openTaskHover" @mouseleave="scheduleCloseTaskHover">
        <button class="task-hover-btn" type="button">待确认 {{ pendingCount }} ▾</button>
        <div class="task-hover-menu" :class="{ open: taskHoverOpen }">
          <div class="task-hover-item" v-for="t in pendingItems" :key="t.task_id"
               @click="openTaskDrawer(t.task_id)">
            <span class="th-id">{{ t.task_id }}</span>
            <span class="th-proj">{{ t.project_name || '' }}</span>
          </div>
          <div class="task-hover-empty" v-if="!pendingItems.length">暂无待确认</div>
        </div>
      </div>

      <!-- 右侧任务抽屉 -->
      <div class="task-drawer-mask" v-if="drawerOpen" @click.self="drawerOpen = false"></div>
      <aside class="task-drawer" v-if="drawerOpen">
        <div class="td-head">
          <strong>任务 {{ drawerTaskId }}</strong>
          <button class="td-close" type="button" @click="drawerOpen = false">×</button>
        </div>
        <div class="td-body" v-if="taskDetail">
          <div class="td-row"><span class="td-k">状态</span><span>{{ taskDetail.meta?.state_name }} · {{ taskDetail.meta?.doc_state }}</span></div>
          <div class="td-row"><span class="td-k">项目</span><span>{{ taskDetail.meta?.project_name || '（全局）' }}</span></div>
          <div class="td-row"><span class="td-k">目标</span><span>{{ taskDetail.doc?.goal }}</span></div>
          <div class="td-row"><span class="td-k">完成条件</span><span>{{ taskDetail.doc?.done_when }}</span></div>
          <div class="td-row"><span class="td-k">边界</span><span>{{ taskDetail.doc?.scope }}</span></div>
          <div class="td-section">最近进度</div>
          <ul class="td-progress">
            <li v-for="(x, i) in (taskDetail.doc?.recent || [])" :key="i">{{ x }}</li>
          </ul>
          <div class="td-row" v-if="taskDetail.meta?.archived_path">
            <span class="td-k">归档</span><span>{{ taskDetail.meta.archived_path }}</span>
          </div>
        </div>
        <div class="td-foot">
          <button class="td-confirm" type="button" @click="confirmInDrawer">确认完成</button>
          <span class="td-err" v-if="drawerError">{{ drawerError }}</span>
        </div>
      </aside>

      <!-- 【T-276】定时任务执行报告弹窗（对话页点分隔条查看） -->
      <div class="sched-report-mask" v-if="schedReportVisible" @click.self="closeSchedReport">
        <div class="sched-report-modal">
          <div class="sched-report-head">
            <strong>{{ schedReportTitle }}</strong>
            <button class="td-close" type="button" @click="closeSchedReport">×</button>
          </div>
          <div class="sched-report-body">
            <div v-if="schedReportLoading" class="sched-report-loading">加载中…</div>
            <pre v-else class="sched-report-pre">{{ schedReportContent }}</pre>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
// 【人设名展示】读取 9 槽位模型配置:用于取主控（slot=1）的 persona_name 显示在标题区
import { listModels } from '@/api/model'
// 【BLANK-001】气泡文本展示层规范化（只影响渲染，不回写数据）
import { normalizeBubbleText } from '@/utils/bubbleText'

/** 路由实例:由导航按钮的点击跳转使用（第 18 批自动生成） */
const router = useRouter()
/** 当前路由:由导航按钮的「当前页」高亮判定使用（第 69 批自动生成） */
const route = useRoute()

/** 悬浮窗模式:URL 带 ?mode=float 时隐藏外层导航，仅保留对话区（复用同一组件，零代码重复，与主窗天然互通） */
const isFloat = computed<boolean>(() => route.query.mode === 'float')

/** 【思考开关·独立持久化】按实例类型选择持久化字段名:
 *  主对话页(普通实例) → 'show_think_mode'
 *  悬浮窗(?mode=float) → 'show_think_mode_float'
 *  两个实例其实是同一个 PageO0x2f.vue（main.py 用 ?mode=float 加载第二份），
 *  靠 isFloat 分流到各自字段 —— 从而做到"主对话页关 / 悬浮窗开"各自独立、互不覆盖，
 *  彻底消除旧实现"两窗共用 show_think_mode、来回点击互相覆盖"的现象。
 *  setup 顶层 route 已就绪，直接取 .value 得常量（避免把计算属性当对象键名导致取值失败）。 */
const thinkField = isFloat.value ? 'show_think_mode_float' : 'show_think_mode'

/** [AI-FILL] 数据声明:请补全初始值与精确类型 */
const chatInput = ref<string>('')

/** AI思考模式开关（默认开启:仅控制页面是否显示已有思考气泡，不改请求参数——thinking 恒为 true，思考内容照常生成）
 *  【思考开关·独立持久化】值按实例类型分别存储于后端 config.json 的独立字段（由 thinkField 决定）:
 *    · 主对话页（普通实例）  → show_think_mode
 *    · 悬浮窗（?mode=float） → show_think_mode_float
 *    · 次级开发页（1.vue）   → show_think_mode_dev
 *  三处互不同步、互不覆盖 —— 可"主对话页关 + 悬浮窗开 + 开发页开"三态并存，
 *  各自刷新 / 重启工作台均保持自己的状态（彻底消除旧实现共用一个字段导致的状态互相覆盖）。 */
const thinkMode = ref<boolean>(true)

/** 【RENDER-002】渲染窗口配置:默认只渲染最近 20 条，更早内容点击"加载更早"后全量展开 */
const RENDER_WINDOW = 20
/** 【RENDER-002】思考内容裁剪:仅保留最近 2 条 think 参与渲染（数据层 messages 零侵入，原数据不丢） */
const THINK_KEEP = 2
/** 【RENDER-002】"加载更早"展开状态:默认 false（只显示最近 RENDER_WINDOW 条）；切项目 / 重载历史时复位 */
const expandAll = ref<boolean>(false)
/** 【RENDER-002】消息过滤层（计算层，数据层 messages 只读不删）:
 *  · thinkMode 关闭 → 过滤掉所有 think（保持原语义）；
 *  · thinkMode 开启 → think 类消息仅保留最近 THINK_KEEP 条（其余不参与渲染，数据仍在 messages 中）。 */
const filteredMessages = computed<ChatMsg[]>(() => {
  const all = messages.value
  if (!thinkMode.value) return all.filter((m) => m.type !== 'think')
  // think 只保留最近 THINK_KEEP 条:从后往前数，超过 THINK_KEEP 的 think 全部剔除
  let thinkSeen = 0
  const keep = new Set<ChatMsg>()
  for (let i = all.length - 1; i >= 0; i--) {
    const m = all[i]
    if (m.type === 'think') {
      thinkSeen++
      if (thinkSeen > THINK_KEEP) continue
    }
    keep.add(m)
  }
  return all.filter((m) => keep.has(m))
})
/** 【RENDER-002】实际渲染的消息列表:默认只显示最近 RENDER_WINDOW 条；expandAll=true 时全量。
 *  原数据 messages 不丢，展开后与优化前展示一致（数据层零侵入）。 */
const visibleMessages = computed<ChatMsg[]>(() => {
  const list = filteredMessages.value
  if (expandAll.value || list.length <= RENDER_WINDOW) return list
  return list.slice(list.length - RENDER_WINDOW)
})
/** 【RENDER-002】是否还有更早内容被窗口隐藏（决定"加载更早"入口显隐） */
const hasEarlierHidden = computed<boolean>(() => {
  if (expandAll.value) return false
  return filteredMessages.value.length > RENDER_WINDOW
})

/** 【阶段5-2】读取后端持久化的思考开关状态（复用 GET /api/config/get，不新建接口）:
 *  兼容两种返回形态（{code,data:{config:{...}}} 与 {code,data:{...}}）；
 *  非 boolean 一律保持默认 true（老配置缺失无感，与 api_server.py load_config 默认值兜底一致）。 */
async function loadThinkMode() {
  try {
    const res = await fetch('/api/config/get')
    const data = await res.json()
    const cfg = data?.data?.config ?? data?.data ?? {}
    // 【思考开关·独立持久化】按 thinkField 读取"本实例对应"的字段:
    //  主对话页读 show_think_mode、悬浮窗读 show_think_mode_float（各读各的，互不干扰）
    if (typeof cfg[thinkField] === 'boolean') thinkMode.value = cfg[thinkField]
  } catch (e) {
    console.warn('[thinkMode] 读取持久化状态失败，保持默认开启:', e)
  }
}

/** 【阶段5-2】点击开关:先本地取反（即时响应，不等网络），再异步落盘。
 *  后端 /api/config/set 为深合并语义（load_config → old_config.update(request.config) → save_config），
 *  因此只传 show_think_mode 这 1 个字段，不会覆盖用户 config.json 其余 40+ 项配置。 */
async function toggleThinkMode() {
  thinkMode.value = !thinkMode.value
  try {
    await fetch('/api/config/set', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      // 【思考开关·独立持久化】按 thinkField 写入"本实例对应"的字段（只传 1 个字段:
      //  后端 /api/config/set 是深合并语义 old_config.update(request.config)，不会覆盖用户其余 40+ 项配置）
      body: JSON.stringify({ config: { [thinkField]: thinkMode.value } }),
    })
  } catch (e) {
    console.warn('[thinkMode] 保存状态失败（本地已生效，下次刷新可能回退）:', e)
  }
}

/** 【人设名展示】主控模型（slot=1）的 persona_name，用于标题区动态显示。
 *  读取失败或为空时保持空串，模板侧用 || 兜底显示"主控"（与项目"主控/次级"术语一致）。
 *  数据源:listModels()（脱敏，不含 api_key），比 getModel(1) 更安全。 */
const personaName = ref<string>('')

/** 【头像接入·反查缓存】全量模型列表缓存（含 slot / persona_name），供 senderIcon() 做
 *  role → slot 反查兜底（改造前已落盘的老消息无 slot 字段时用）；加载失败保持空数组，不影响主流程。 */
const modelListCache = ref<any[]>([])

/** 【人设名展示】异步读取主控（slot=1）人设名，挂载时调用一次；失败不影响主流程 */
async function loadPersonaName() {
  try {
    const list = await listModels()
    // 【头像接入】顺路缓存全量列表（零新增网络请求）—— senderIcon() 的 role → slot 反查数据源
    modelListCache.value = Array.isArray(list) ? list : []
    const main = list.find((m) => m.slot === 1)
    if (main && main.persona_name) personaName.value = String(main.persona_name).trim()
  } catch (e) {
    console.warn('[personaName] 读取主控人设名失败，保持兜底文案:', e)
  }
}

/** 能量条任务进行中标志（Q3甲:由 SSE 的 task_active 事件驱动蓝色流光） */
const taskActive = ref<boolean>(false)
/** 中断请求进行中，防止重复点击；与发送按钮无关 */
const stopping = ref<boolean>(false)
/** 记忆压缩提示卡（非模态，位于输入区上方） */
const compactionBanner = ref<{
  visible: boolean
  phase: 'running' | 'done' | 'failed'
  title: string
  detail: string
  elapsed: number
}>({ visible: false, phase: 'running', title: '', detail: '', elapsed: 0 })
let compactionTimer: any = null
let compactionHideTimer: any = null

function _fmtCompactTokens(v: any): string {
  const n = Number(v || 0)
  return n > 0 ? n.toLocaleString('en-US') : '?'
}

function hideCompactionBanner() {
  if (compactionTimer) { clearInterval(compactionTimer); compactionTimer = null }
  if (compactionHideTimer) { clearTimeout(compactionHideTimer); compactionHideTimer = null }
  compactionBanner.value.visible = false
}

function showCompactionRunning(msg: any) {
  if (compactionHideTimer) { clearTimeout(compactionHideTimer); compactionHideTimer = null }
  if (compactionTimer) clearInterval(compactionTimer)
  compactionBanner.value = {
    visible: true,
    phase: 'running',
    title: '正在压缩记忆',
    detail: `上下文已达到压缩阈值：${_fmtCompactTokens(msg.before_tokens)} / ${_fmtCompactTokens(msg.threshold || msg.window)} tokens；压缩期间新消息会排队，请稍候。`,
    elapsed: 0,
  }
  compactionTimer = setInterval(() => {
    if (compactionBanner.value.phase === 'running') {
      compactionBanner.value = { ...compactionBanner.value, elapsed: compactionBanner.value.elapsed + 1 }
    }
  }, 1000)
}

function showCompactionDone(msg: any) {
  if (compactionTimer) { clearInterval(compactionTimer); compactionTimer = null }
  if (compactionHideTimer) { clearTimeout(compactionHideTimer); compactionHideTimer = null }
  const ok = msg.ok !== false
  compactionBanner.value = {
    visible: true,
    phase: ok ? 'done' : 'failed',
    title: ok ? '记忆压缩完成' : '记忆压缩失败',
    detail: ok
      ? `${_fmtCompactTokens(msg.before_tokens)} → ${_fmtCompactTokens(msg.after_tokens)} tokens，摘要已进入当前上下文，继续生成回复…`
      : String(msg.content || '已保留原上下文，继续当前任务'),
    elapsed: compactionBanner.value.elapsed,
  }
  if (ok) {
    compactionHideTimer = setTimeout(() => { hideCompactionBanner() }, 5000)
  }
}

/** 当前会话ID（同时作为消息持久化键:chat_<session_id>） */
const sessionId = ref<string>('default')
/** 【修复·核心变量】messages.value 当前实际归属的项目名:落盘一律以它为准，不用动态求值的 currentProjectName()。
 *  原因:切项目时 v-model / storage 事件会先把 curProject 改成新项目，若落盘时动态求值，
 *  待落盘的那批消息（含刚发出的用户消息）会被写进「新项目 key」→ 旧项目下从未写入 → 切回来就消失。
 *  取值时机:loadProjectMessages() 加载前同步更新，与 messages.value 的实际归属严格一致。*/
let loadedProjectName = 'default'
/** ===== 项目维度缓存键:chat_<当前项目名>（切项目 → 对话区干净切换） ===== */
function currentProjectName(): string {
  if (!curProject.value) return 'default'
  try { return JSON.parse(curProject.value).project_name || 'default' } catch { return 'default' }
}
function chatCacheKey(): string {
  return 'chat_' + currentProjectName()
}
/** 落盘裁剪:按"完整 user→ai 对话对"从尾部整轮截断，防止 localStorage 无限膨胀；内存显示不受影响。
 *  A3修复:上限由 60 放宽到 200，避免长对话回溯时历史内容从持久化缓存被真删。
 *  R4 修复·根因级:旧实现是 `list.slice(list.length - N)` —— 按"总条数"从尾部一刀切，
 *  一旦刀口落在某轮中间，就会把该轮的 user 提问砍掉、只留下 think/ai，
 *  用户看到的就是"中间我发出的内容消失"（残缺轮次）。
 *  现改为:先定位到距尾部 N 条以内、且是"轮次起点（type==='user'）"的位置，
 *  整轮裁剪 —— 保证落盘的历史永远是完整的 user→ai 对，绝不出现孤儿气泡。 */
const PERSIST_MAX_MSGS = 200
function trimForPersist(): any[] {
  const list = messages.value
  if (list.length <= PERSIST_MAX_MSGS) return list
  // 目标切点:尾部保留满 PERSIST_MAX_MSGS 条的起点
  let cutIdx = list.length - PERSIST_MAX_MSGS
  // 从切点向前回溯到最近的 user 边界（保证起点是完整轮的开头，不砍轮中间）
  // 极端情况（前 PERSIST_MAX_MSGS 条内一条 user 都没有）→ cutIdx 回退到 0，返回全部，宁多不少
  while (cutIdx > 0 && list[cutIdx] && list[cutIdx].type !== 'user') cutIdx--
  return list.slice(cutIdx)
}

/** 选择项目下拉:项目列表 + 当前选中项（JSON 字符串，对齐 chat_ui.html 口径） */
interface ProjItem { project_id?: string; project_name: string; project_root?: string; manual_path?: string }
const projects = ref<ProjItem[]>([])
const curProject = ref<string>('')

/** 【修复·下拉框回显】判断 localStorage 中的项目串是否代表「（全局）」:
 *  · null / 空串 → 是（从未选过 / 选过全局）
 *  · switchProject 未选具体项目时兜底写入的 { project_name:'default' } 对象串 → 是
 *  · 解析异常 → 否（保守当作具体项目，不误伤）
 *  为什么需要:模板里「（全局）」option 的 value 是空串，而写入端存的是 default 对象串，
 *  单靠字符串比较读回时匹配不到任何 option → 下拉框显示空白（实测 bug:选全局后切页回来变空选）。*/
function isGlobalProjectStr(sp: string | null): boolean {
  if (!sp) return true
  try {
    const obj = JSON.parse(sp)
    return !obj || !obj.project_name || obj.project_name === 'default'
  } catch {
    return false
  }
}

/** 附件数组（截图 / 上传文件共用，随 handleChatSend 的 body 一起提交） */
const attachments = ref<any[]>([])

/** [AI-FILL] change 事件:切换历史会话后拉取对应记录 */
function handleChatGroupChange() {
  // TODO: 补全业务逻辑
}

/** [AI-FILL] click 事件:开启新对话（清空上下文 / 新建会话） */
function handleNewChat() {
  // TODO: 补全业务逻辑
}

/** click 事件:打开工作台（悬浮窗专用，复用旧悬浮窗 chat_float.html 的 local:// 协议拦截，后端零改动） */
function handleOpenWorkbench() {
  const iframe = document.createElement('iframe')
  iframe.style.display = 'none'
  iframe.src = 'local://open-ai-workbench'
  document.body.appendChild(iframe)
  setTimeout(() => document.body.removeChild(iframe), 100)
}

/** [AI-FILL] click 事件:复制思考内容 */
function handleCopyThink() {
  // 提示: 使用 navigator.clipboard.writeText(要复制的内容) 实现复制
  // TODO: 补全业务逻辑
}

/** click 事件:截图（照搬 chat_ui.html 的 /api/screenshot/trigger 口径，结果入附件数组） */
async function handleScreenshot() {
  try {
    const res = await fetch('/api/screenshot/trigger', { method: 'POST' })
    const data = await res.json()
    if (data.code === 200) {
      attachments.value.push(data.data)
      // 【附件方案②】已删除原提示消息「已添加截图附件（共 N 个），将随下一条消息提交。」:
      //  对齐旧页 chat_ui.html 口径 —— 附件只出现在"底部预览条 + 用户消息气泡内"，
      //  不再单独冒一条无意义的系统消息污染对话流（用户原话:"这个是没有意义的"）。
    } else if (data.code !== 400) {
      messages.value.push({ type: 'ai', content: `截图失败:${data.msg || ''}` })
    }
  } catch (e) {
    messages.value.push({ type: 'ai', content: `截图失败:${e}` })
  }
}

/** click 事件:上传文件（隐藏 input 触发 → 通用上传接口 → 入附件数组） */
function handleSendFile() {
  const el = document.createElement('input')
  el.type = 'file'
  el.multiple = true
  el.accept = 'image/*,.pdf,.docx,.xlsx,.txt,.md,.json,.zip'
  el.onchange = async () => {
    const files = el.files
    if (!files || !files.length) return
    for (const f of Array.from(files)) {
      try {
        const fd = new FormData()
        fd.append('file', f)
        const res = await fetch('/api/chat/upload_file', { method: 'POST', body: fd })
        const data = await res.json()
        if (data.code === 200) attachments.value.push(data.data)
        else messages.value.push({ type: 'ai', content: `上传失败:${data.msg || ''}` })
      } catch (e) {
        messages.value.push({ type: 'ai', content: `上传失败:${e}` })
      }
    }
    // 【附件方案②】已删除原提示消息「附件已就绪（共 N 个），将随下一条消息提交。」
    //  与截图路径同一口径:附件只在预览条与用户气泡内呈现，不再单独冒系统消息。
  }
  el.click()
}

/** 消息流条目:user（用户）/ ai（主模型回复，含工具调用原文）/ think（思考过程）/ task（任务卡，融流）/ secondaryMsg（次级模型 @主控 时主对话页展示"来自 XX 的消息"） */
interface ChatMsg {
  /** 【T-276】新增 'scheduled'：定时任务触发分隔条（居中展示，点击可看执行报告） */
  type: 'user' | 'ai' | 'think' | 'task' | 'secondaryMsg' | 'scheduled'
  content: any
  /** 【T-276】来源标记（定时任务写入的触发条/回复条 source === 'scheduled'） */
  source?: string
  task_id?: string
  task_name?: string
  /** 【T-276】触发时刻 HH:MM（分隔条展示用） */
  time?: string
  scheduled_at?: string
  status?: string
  report_file?: string
  sched_key?: string
  error?: string
  /** 次级消息来源（type=secondaryMsg 时用于渲染"来自 XX 的消息"标签） */
  role?: string
  /** 气泡折叠态（每个气泡可独立展开/收起，对齐原版 msg-toggle-btn） */
  collapsed?: boolean
  /** 【显示优化】用户是否手动开合过该气泡:
   *  一旦为 true，updateFoldStates() 的自动折叠规则永久跳过它，
   *  保证「用户手动展开的优先级 > 自动折叠」，避免用户正在查看时被自动折叠。（仅前端内存字段，不落盘）*/
  userTouched?: boolean
  /** 【附件方案②】用户消息随带的本轮附件快照（发送时的浅拷贝数组）:
   *  用于在用户气泡内直接渲染图片缩略图 / 文件卡，
   *  与旧页 chat_ui.html 的 addMessage(role, content, memoryCount, attachments) 语义完全一致。 */
  attachments?: any[]
  /** 【T-1391·B】用户消息唯一键（仅 type==='user' 有值）:
   *  发送时由前端生成、随消息一起落盘；跨窗广播时作为幂等去重键 —— 同 id 命中即跳过，防重复气泡。 */
  client_msg_id?: string
  /** 【批4·C4】待发标识（仅主窗投递后、收到同 id 广播前的过渡态）:
   *  纯内存展示位 —— 只供气泡渲染「发送中…」，同 id 广播回来时清除；
   *  不参与任何幂等判据（去重仍只认 client_msg_id / 内容+附件指纹）。 */
  pending?: boolean
}


/**
 * 次级消息气泡图标 —— 按来源模型槽位切图（slot 2~9 各自头像）
 *
 * 【2026-10-13 头像接入】三级优先级:
 *   ① 首选 slot:消息自带 slot（后端 secondary_to_main payload 透传）→ /assets/avatars/model_{slot}.png;
 *   ② 兜底反查:老消息无 slot → 用 role（人设名）在 modelListCache 反查 slot，命中同 ① ;
 *   ③ 最终兜底:主控气泡 / role 为空 / 反查失败 → 保持原 logo.png（渲染不退化）。
 * 资源目录:AI-GZT-v2/public/assets/avatars/（构建自动拷入 dist，打包无需改动）。
 */
function senderIcon(m: any): string {
  // ① 首选:消息自带 slot（本次改造后所有新消息都有）
  const slot = Number((m && m.slot) || 0)
  if (slot >= 2 && slot <= 9) return `/assets/avatars/model_${slot}.png`
  // ② 兜底:历史老消息无 slot → 用 role 反查全量模型列表（仅 slot 2~9 范围有效）
  const role = String((m && m.role) || '').trim()
  if (role && role !== '次级') {
    const hit = modelListCache.value.find(
      (x: any) => String(x.persona_name || '').trim() === role
    )
    const s = Number((hit && hit.slot) || 0)
    if (s >= 2 && s <= 9) return `/assets/avatars/model_${s}.png`
  }
  // ③ 最终兜底:主控气泡 / role 为空 / 反查失败 → 保持原样 logo.png
  return '/assets/icons/logo.png'
}

/** 消息流数组 —— 5 类条目按发生顺序排列，任务卡随对话滚动、状态原地刷新 */
const messages = ref<ChatMsg[]>([])

/** 待用户确认收口的任务（文档状态=待确认） */
const pendingTasks = computed(() =>
  messages.value.filter((m) => m.type === 'task' && m.content && m.content.doc_state === '待确认')
)

/** 待确认数量（与消息流解耦：即使任务卡没进流，徽标也能显示） */
const pendingCount = ref(0)
/** 悬停展开状态：延迟 400ms 关闭，方便鼠标移入列表 */
const taskHoverOpen = ref(false)
let taskHoverTimer: any = null
function openTaskHover() {
  if (taskHoverTimer) { clearTimeout(taskHoverTimer); taskHoverTimer = null }
  taskHoverOpen.value = true
}
function scheduleCloseTaskHover() {
  if (taskHoverTimer) clearTimeout(taskHoverTimer)
  taskHoverTimer = setTimeout(() => { taskHoverOpen.value = false }, 400)
}
/** 待确认任务原始列表（与消息流解耦，供悬停列表使用） */
const pendingItems = ref<any[]>([])

/** 拉取待确认任务并补成卡片，同时刷新徽标数量 */
async function refreshPendingTasks() {
  try {
    const pn = currentProjectName()
    const res = await fetch('/api/orch/list?session_id=' + encodeURIComponent(sessionId.value || 'default')
      + '&project_name=' + encodeURIComponent(pn))
    const j = await res.json()
    const raw = j && j.data
    const list = Array.isArray(raw) ? raw : (raw && Array.isArray(raw.data) ? raw.data : [])
    const pend = list.filter((t: any) => t && t.doc_state === '待确认')
    pendingCount.value = pend.length
    pendingItems.value = pend
  } catch (e) {
    // 拉取失败不阻塞主流程
  }
}

/** 右侧任务抽屉 */
const drawerOpen = ref(false)
const drawerTaskId = ref('')
const taskDetail = ref<any>(null)
const drawerError = ref('')

async function openTaskDrawer(taskId: string) {
  drawerTaskId.value = taskId
  drawerOpen.value = true
  drawerError.value = ''
  taskDetail.value = null
  try {
    const res = await fetch('/api/task/detail?task_id=' + encodeURIComponent(taskId))
    taskDetail.value = await res.json()
  } catch (e) {
    drawerError.value = '读取任务详情失败'
  }
}

async function confirmInDrawer() {
  const id = drawerTaskId.value
  if (!id) return
  try {
    const res = await fetch('/api/task/close', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: id }),
    })
    const j = await res.json()
    if (j && j.ok) {
      drawerOpen.value = false
      pendingItems.value = pendingItems.value.filter((x) => x.task_id !== id)
      pendingCount.value = Math.max(0, pendingCount.value - 1)
      await refreshPendingTasks()
    } else {
      const fail = (j && j.failed) || []
      drawerError.value = fail.length
        ? '未通过：' + fail.map((x: any) => (x.raw || '') + ' ' + (x.detail || '')).join('；')
        : ((j && j.summary) || '收口失败')
    }
  } catch (e) {
    drawerError.value = '确认失败：' + e
  }
}

/** 滚动到最近一个待确认任务卡 */
async function focusPendingTask(taskId: string) {
  if (!pendingTasks.value.length) await refreshPendingTasks()
  const el = document.getElementById('task-' + taskId)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

async function scrollToPendingTask() {
  if (!pendingItems.value.length) await refreshPendingTasks()
  const list = pendingItems.value
  if (!list.length) return
  const last = list[list.length - 1]
  const el = document.getElementById('task-' + last.task_id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

/** 用户显式确认完成：调后端归档，成功后原地刷新卡片 */
async function handleConfirmTask(taskId: string) {
  try {
    const res = await fetch('/api/task/close', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: taskId }),
    })
    const j = await res.json()
    if (j && j.ok) {
      // 收口成功后卡片直接消失，减少页面占用
      messages.value = messages.value.filter((m) => !(m.type === 'task' && m.content.task_id === taskId))
      await refreshPendingTasks()
    } else {
      const fail = (j && j.failed) || []
      const lines = fail.map((x: any) => '- ' + (x.raw || '') + '：' + (x.detail || '')).join('\n')
      window.alert('未通过完成条件：\n' + (lines || (j && j.summary) || '未知原因'))
    }
  } catch (e) {
    window.alert('确认失败：' + e)
  }
}

/** 任务卡 upsert:同 task_id 只原地刷新状态，不重复插卡（对齐 V1「随对话滚动、状态原地刷新」） */
function upsertTaskCard(t: any) {
  const idx = messages.value.findIndex((m) => m.type === 'task' && m.content.task_id === t.task_id)
  if (idx >= 0) {
    // 合并：SSE 只带 status 字段时，保留本地已拿到的 doc_state / archived_path
    messages.value[idx].content = { ...messages.value[idx].content, ...t }
  } else {
    messages.value.push({ type: 'task', content: t })
  }
}

/** [AI-FILL] click 事件:发送对话内容（普通对话发送 —— 无任何提交语义，派发由主模型输出触发） */
async function handleChatSend() {
  const text = String(chatInput.value || '').trim()
  if (!text) return
  stopping.value = false
  hideCompactionBanner()
  // 【T-1391·B】生成用户消息唯一键:随消息一起落盘，跨窗广播时作为幂等去重键。
  //  仅前端生成（后端不造 id）:自己发出的广播回来必命中同 id → 接收端直接跳过，不产生重复气泡。
  // 【批4·C1】全文件唯一生成点（静态核验 S8）:doSend 与中继事件分支一律只接收不生成。
  const clientMsgId = 'u_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10)
  if (isFloat.value) {
    // 【批4·C1】悬浮窗是唯一执行者 → 走改动前的原路径（push user → 落盘 → POST /api/chat），逐行等价
    await doSend(text, [...attachments.value], clientMsgId)
    return
  }
  // 【批4·C1】主窗薄壳:本地先插 pending 气泡把这条显示出来 → 投递给悬浮窗执行 → 立即 return。
  //  硬约束:主窗路径绝不调 /api/chat（否则双执行，模型答两遍、sessions 出现两轮）。
  const attach = [...attachments.value]
  messages.value.push({ type: 'user', content: text, attachments: attach, client_msg_id: clientMsgId, pending: true })
  roundThinkMsg = null
  roundAiMsg = null
  ensureRoundLandmarks()
  chatInput.value = ''
  attachments.value = []
  // 投递即进入「任务进行中」观感，结束时由 SSE 的 memory_saved / error 熄灭（与改前一致）
  taskActive.value = true
  streamedThisTurn.value = false
  try {
    const resp = await fetch('/api/chat/relay_input', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project: currentProjectName(),
        session_id: sessionId.value,
        client_msg_id: clientMsgId,
        content: text,
        attachments: attach,
      }),
    })
    if (!resp.ok) {
      // 【R3 兜底】投递失败可见化:回滚 pending 气泡 + 提示，禁静默吞掉
      let detail = ''
      try { detail = JSON.stringify(await resp.json()) } catch { detail = '' }
      rollbackPending(clientMsgId, `投递失败:HTTP ${resp.status} ${detail}（悬浮窗可能未运行）`)
    }
  } catch (e) {
    rollbackPending(clientMsgId, `投递失败:${e}（悬浮窗可能未运行）`)
  }
}

/** 独立中断按钮：只发送停止信号，不修改输入框、不替代发送按钮。 */
async function handleStopChat() {
  if (!taskActive.value || stopping.value) return
  stopping.value = true
  try {
    const resp = await fetch('/api/chat/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId.value }),
    })
    let data: any = {}
    try { data = await resp.json() } catch {}
    if (!resp.ok) throw new Error(data.msg || data.detail || `HTTP ${resp.status}`)
    // 这里不能立刻把 taskActive 置 false：后端可能还在等模型首块/做收尾，
    // 立刻允许重发会让 /api/chat 把新消息当成“补充信息排队”。等 memory_saved/error 确认。
    messages.value.push({ type: 'ai', content: '⏹ 正在中断当前模型连接…' })
  } catch (e) {
    messages.value.push({ type: 'ai', content: `中断失败:${e}` })
    stopping.value = false
  }
}

/** 【批4·C1·R3 兜底】投递失败:移除本地待发 pending 气泡 + 插一条可见错误气泡（不静默） */
function rollbackPending(clientMsgId: string, reason: string) {
  const idx = messages.value.findIndex((m) => m.type === 'user' && m.client_msg_id === clientMsgId)
  if (idx >= 0) messages.value.splice(idx, 1)
  messages.value.push({ type: 'ai', content: `❌ ${reason}` })
  taskActive.value = false
}

/** 共用执行体（批4·C1 抽出）:悬浮窗直发与「悬浮窗接中继事件」两条路径共用同一套逻辑。
 *  红线:clientMsgId 由调用方传入，本函数只接收不生成 —— 否则 C4 的同 id 替换会断链。 */
async function doSend(text: string, attach: any[], clientMsgId: string, clearInput = true) {
  // 新回合开始时清掉上一回合残留的压缩提示，避免旧提示盖住新状态。
  hideCompactionBanner()
  // 【批4·C3】clearInput 区分两条调用路径:
  //  ① 悬浮窗用户自己发消息 → true（默认）:清空输入框与待发附件，与改前逐行等价；
  //  ② 悬浮窗收到主窗中继 → false:主窗投递的内容不得清掉本窗用户正在输入的草稿与已备附件。
  // 【附件方案②】用户消息随带附件快照（必须浅拷贝）:
  //  否则本轮末尾 `attachments.value = []` 会把消息内持有的同一数组引用一并清空 → 气泡里渲染不出附件。
  messages.value.push({ type: 'user', content: text, attachments: [...attach], client_msg_id: clientMsgId })
  // 【修复①·用户消息立即落盘】:用户消息此前只在 AI 终态（SSE ai_output / error）才落盘，
  //  AI 未回复就切页 / 切项目 / 关窗 → 用户消息内存一丢就没了（实测"我的输出消失"）。
  //  这里 push 后立即落盘（localStorage chat_{当前项目} + 后端 sessions/chat_{当前项目}.json），
  //  与 AI 消息享有同等持久化待遇，不再等 AI 回复。
  persistMessages()
  // 【R3 修复·根因级，对齐旧前端 chat_ui.html 的 addMessage('user',...) 语义】
  // 用户发消息 = 显式进入新一轮:立即置空本轮 think/ai 指针，
  // 保证新一轮的 ai_reasoning / ai_output_stream 一定落到新气泡上，而不是被追加到上一轮。
  // 这是"思考合并 / 输出合并"的正面分轮机制（R1 的终态置空是反面分轮，两者互补成闭环）。
  // 同时调用一次兜底函数 ensureRoundLandmarks():该函数已降级为兜底（不再是唯一判据），
  // 但保留调用可覆盖"后端未推终态事件"等异常路径。
  roundThinkMsg = null
  roundAiMsg = null
  ensureRoundLandmarks()
  if (clearInput) chatInput.value = ''
  // Q3甲:发送即进入「任务进行中」→ 能量条流光（结束时由 SSE 的 memory_saved / error 熄灭）
  taskActive.value = true
  stopping.value = false
  streamedThisTurn.value = false // C 修复:重置本轮流式标记，供 SSE / fetch 兜底互斥
  try {
    // 请求体字段名必须与后端 ChatRequest 对齐:query / session_id / thinking / attachments
    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: text,
        session_id: sessionId.value,
        thinking: true, // 思考模式开关仅控制显示:请求恒带思考，关闭开关也不截断思考输出的生成
        // 【批4·C1】必须用入参 attach（而非本地 attachments.value）:
        //  悬浮窗接中继事件时，附件在事件里、不在本地预览数组 → 用本地值会把附件丢掉。
        //  自发路径 attach = [...attachments.value] 浅拷贝，与改前 attachments.value 语义等价。
        attachments: attach,
        model_slot: 1, // 主对话固定用「模型1」（系统自动，用户无感）:后端按该槽位读 models_config.json 的人设/3固定提示/温度/回复上限/api_url/model_name/api_key
      }),
    })
    if (!resp.ok) {
      // 错误可见化:HTTP 非 2xx（422 字段不符 / 500 等）→ 把状态与 detail 打进消息流，杜绝"静默无响应"
      let detail = ''
      try { detail = JSON.stringify(await resp.json()) } catch { detail = '' }
      messages.value.push({ type: 'ai', content: `请求失败:HTTP ${resp.status} ${detail}` })
      // 请求级异常兜底熄灭（正常轮由 SSE 的 memory_saved 熄灭）
      taskActive.value = false
      return
    }
    const data = await resp.json()
    // C 修复:SSE 已流式直显过内容 → 不再 push 最终轮（避免顶掉/重复）；仅当 SSE 无内容时兜底
    if (!streamedThisTurn.value) {
      messages.value.push({ type: 'ai', content: data?.response ?? '（无响应）' })
    }
    // 附件随本次请求一并提交完成，清空（中继路径不清:悬浮窗用户可能正为下一条备附件）
    if (clearInput) attachments.value = []
  } catch (e) {
    messages.value.push({ type: 'ai', content: `请求失败:${e}` })
    // 请求级异常兜底熄灭（正常轮由 SSE 的 memory_saved 熄灭，对齐原文件 chat_ui.html）
    taskActive.value = false
  }
}

/** 任务卡「中止」按钮:通知后端中止该任务 */
async function handleAbortTask(taskId: string) {
  try {
    await fetch('/api/orch/abort', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: taskId }),
    })
  } catch (e) {
    console.error('[abort] 中止请求失败（已忽略）:', e)
  }
}

/** 第 18 批:导航按钮自动生成的页面跳转（导出即用，改交互时改此处） */
function goPagePageO0x2f() {
  router.push('/page-o0x2f')
}

function goPage1() {
  router.push('/1')
}

function goPage2() {
  router.push('/2')
}

function goPage3() {
  router.push('/3')
}

function goPage4() {
  router.push('/4')
}

function goPage5() {
  router.push('/5')
}

function goPage6() {
  router.push('/6')
}

function goPage7() {
  router.push('/7')
}

function goPage8() {
  router.push('/8')
}

function goPage10() {
  router.push('/10')
}

function goPage11() {
  router.push('/11')
}

/** ===== 选择项目:加载列表（照搬 chat_ui.html 的 loadProjectList） ===== */
async function loadProjects(retryLeft = 2) {
  try {
    const res = await fetch('/api/project/list')
    if (!res.ok) throw new Error('HTTP ' + res.status)
    const data = await res.json()
    if (data.code === 200) {
      const selected = curProject.value
      projects.value = data.data || []
      if (selected) curProject.value = selected
      return
    }
    throw new Error('code=' + (data && data.code))
  } catch (e) {
    console.error('[project] 列表加载失败:', e)
    // 【T-195】启动期后端可能正忙（手册批量重扫/全仓扫描），退避重试 2 次
    if (retryLeft > 0) {
      await new Promise<void>((resolve) => setTimeout(resolve, retryLeft === 2 ? 600 : 1500))
      await loadProjects(retryLeft - 1)
    }
  }
}

/** ===== 选择项目:切换项目（照搬 chat_ui.html 的 switchProject，含 localStorage 跨页同步） ===== */
async function switchProject() {
  pendingCount.value = 0
  pendingItems.value = []
  setTimeout(() => { refreshPendingTasks() }, 300)
  const sel = curProject.value
  // 【修复②·切项目前先落盘】:此刻 loadedProjectName 仍是「旧项目」，
  //  persistMessages() 会把当前 messages（含刚发出的用户消息）完整写入旧项目缓存，并清掉待执行的防抖定时器。
  //  不先落盘的话，紧接着 loadProjectMessages() 会整体替换 messages.value，
  //  旧项目那条用户消息从未被写过 → 切回来就消失（实测现象）。
  persistMessages()
  try {
    const proj = sel ? JSON.parse(sel) : { project_name: 'default', project_root: '', manual_path: '' }
    const res = await fetch('/api/project/switch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(proj),
    })
    const data = await res.json()
    if (data.code === 200) {
      localStorage.setItem('current_selected_project', JSON.stringify(proj))
      curProject.value = sel
      // 切项目 → 载入新项目消息缓存（旧项目已由 watch 自动落盘，无需手动保存）
      loadProjectMessages()
      // 【T-271】SSE 订阅键按项目复合 → 切项目后重建连接到新项目通道
      resubscribeSSEForProject()
    }
  } catch (e) {
    console.error('[project] 切换失败:', e)
  }
}

/** ===== Q2甲:消息持久化（按 session_id 落 localStorage，切页 / 刷新不丢） ===== */
let persistTimer: any = null
/** 【显示优化】消息流滚动容器 DOM 引用（模板 .box-div-wvyv4）——用于自动滚动到底部 */
const msgListRef = ref<HTMLElement | null>(null)
/** 【PERF-001·方案B】滚动 rAF 合并状态:
 *  流式期间 scrollToBottom 会被 watch / appendThink / appendAiOutput 多处叠发触发，
 *  原先每次 nextTick 后同步读 scrollHeight（强制 reflow）→ 同帧多次 reflow 阻塞主线程。
 *  现改为 rAF 合并:同一帧内多次调用只跑一次 reflow，最终以"最后一次的 force 值"为准。 */
let pendingScrollForce = false
let scrollRafId = 0
/** 【显示优化】自动滚动到底部:
 *  · force = false（默认）:仅当用户"已在底部附近"时才跟随滚动——用户正在向上翻阅历史时不打断阅读；
 *  · force = true:无条件滚到底部，用于"首屏历史加载完 / 用户主动发送消息 / 跨窗补插消息"等确定要看的时刻。*/
function scrollToBottom(force = false) {
  nextTick(() => {
    // 【PERF-001·方案B】同帧多次调用合并为一次 rAF（force 取"或"语义:任一调用要求强制滚底即强制）
    pendingScrollForce = pendingScrollForce || force
    if (scrollRafId) return
    scrollRafId = requestAnimationFrame(() => {
      scrollRafId = 0
      const _force = pendingScrollForce
      pendingScrollForce = false
      const el = msgListRef.value
      if (!el) return
      if (!_force) {
        // 距底部 80px 以内视为"正在跟读"，此时才自动跟随；已上翻则不动
        const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80
        if (!nearBottom) return
      }
      el.scrollTop = el.scrollHeight
    })
  })
}
/** 【RENDER-002】展开全部历史消息（"加载更早"按钮点击）:
 *  通过"展开前 scrollHeight 差"补偿 scrollTop，避免视图跳动。
 *  数据层 messages 未变，仅把渲染窗口从 RENDER_WINDOW 放开为全量。 */
function handleExpandAll() {
  const el = msgListRef.value
  const prevHeight = el ? el.scrollHeight : 0
  expandAll.value = true
  nextTick(() => {
    const target = msgListRef.value
    if (!target) return
    // 展开后高度增长量 = 新增内容高度；把 scrollTop 向后推同样的距离 → 原可见内容位置不变
    const delta = target.scrollHeight - prevHeight
    if (delta > 0) target.scrollTop += delta
  })
}
/** 智能折叠:记录上一条消息条数，仅在「新气泡出现」时同步折叠态，避免每帧重排 */
let lastMsgCount = 0
/** 【T-1414·批1 前置③】切项目分支 in-flight 标志（T-1398 遗留低危同源）:
 *  并发两路各落一次盘、各拉一次历史 → 「A 路拉回旧快照覆盖 B 路新快照」丢消息窗口。
 *  范式照抄次级页 `2-2.vue:554`（声明）/`:557-558`（置真）/`:589`（复位）:
 *  全文件唯一声明，置真/复位各 1 处。连点语义:只生效第一次（用户 11-09 已拍板接受）。 */
let syncing = false
/** 立即落盘（流结束 / 卸载时调用，保证不丢）；同时清掉待执行的防抖定时器
 *  落盘 key 用 loadedProjectName（当前已加载项目），不用动态的 chatCacheKey():
 *  切项目瞬间 curProject 已变新项目，动态求值会把旧项目消息误写进新项目 key。*/
function persistMessages() {
  // 【T-1416·批2】主窗实例（非 float）跳过镜像写:主对话镜像写权归悬浮窗单一实例。
  //  主窗转只读跟随（SSE 实时 + history/load 回读 + user_message_saved 跨窗补齐）。
  //  收窄点只此一处:schedulePersist 回调 / ai_output 终态 / 切项目分支均经本函数，自动生效，勿重复加守卫。
  if (!isFloat.value) return
  if (persistTimer) { clearTimeout(persistTimer); persistTimer = null }
  try { localStorage.setItem('chat_' + loadedProjectName, JSON.stringify(trimForPersist())) } catch {}
  persistMessagesToBackend()
}
/** 方案A:同时落盘到后端（与 origin/端口解耦，重启后可回读）；fire-and-forget，失败静默不影响 UI */
function persistMessagesToBackend() {
  try {
    const _msgs = trimForPersist()
    // 【T-1391·B】取本次落盘中「最后一条 user 消息」的 client_msg_id，供后端只广播这一条。
    //  历史老消息无该字段 → 传空串，后端跳过广播（绝不把旧消息当成新消息播出去）。
    let _lastUserId = ''
    for (let i = _msgs.length - 1; i >= 0; i--) {
      const _m: any = _msgs[i]
      if (_m && _m.type === 'user') { _lastUserId = String(_m.client_msg_id || ''); break }
    }
    fetch('/api/chat/history/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project: loadedProjectName,
        messages: _msgs,
        session_id: sessionId.value,
        last_user_msg_id: _lastUserId,
      }),
    }).catch(() => {})
  } catch {}
}
/** 载入当前项目的消息缓存（切项目 / 挂载时调用）:localStorage 优先，为空则从后端回读（治本:端口变化/换浏览器 origin 隔离） */
async function loadProjectMessages() {
  // 【RENDER-002】切项目 / 重载历史时复位"加载更早"窗口（回到默认只显示最近 20 条）
  expandAll.value = false
  // 【配套】加载前先锁定本次归属项目名:此后落盘（persistMessages）一律以它为准，
  //  与即将替换进 messages.value 的内容严格同源，杜绝"写进别的项目 key"。
  loadedProjectName = currentProjectName()
  try {
    const raw = localStorage.getItem(chatCacheKey())
    const saved = raw ? JSON.parse(raw) : []
    // 清掉旧版本残留：被当作 AI 消息存下来的任务状态 JSON
    const clean = (Array.isArray(saved) ? saved : []).filter((m: any) => {
      const c = m && m.type === 'ai' && typeof m.content === 'string' ? m.content.trim() : ''
      return !(c.startsWith('{"task_id"') && c.includes('"doc_state"'))
    })
    messages.value = clean
  } catch { messages.value = [] }
  // 【R5 修复·根因级】本地缓存恢复会"整体替换" messages.value:
  // roundThinkMsg / roundAiMsg 指向的是旧数组里的对象，替换后这两个引用就成了
  // "已不在渲染数组里的幽灵对象" → 后续 SSE 增量 append 到幽灵对象 → UI 冻住不动 →
  // 切页/刷新才从新数组读到内容（用户实测:停在次级页不刷新、切页才蹦出来）。
  // 这里在替换后立即复位，是防幽灵引用的最后一道保险。
  roundThinkMsg = null
  roundAiMsg = null
  // 【T-1414·批1 前置①】切页重拉改「先回读后端再合并」:
  //  旧实现 `if (messages.length === 0)` 才回读，本地有旧值就跳过 → 主窗实例转只读后本地不再更新，
  //  切页回来停留在过期缓存。现改为:无条件回读后端拿权威快照 → 把本地独有的 user 消息补插尾部。
  //  合并判据复用 user_message_saved 分支（:1201-1219）同一套「client_msg_id 优先、无 id 退化指纹」，
  //  不新造第二套判据、不新增任何写点:同 id 跳过，后端有本地无的追加。
  try {
    const res = await fetch(`/api/chat/history/load?project=${encodeURIComponent(currentProjectName())}`)
    const j = await res.json()
    if (j && j.code === 200 && Array.isArray(j.data)) {
      const merged = j.data.slice()
      const localList = messages.value
      for (let i = 0; i < localList.length; i++) {
        const lm: any = localList[i]
        if (!lm || lm.type !== 'user') continue
        const lId = String(lm.client_msg_id || '').trim()
        const lSig = String(lm.content ?? '') + '\u0000' + JSON.stringify(lm.attachments || [])
        let exists = false
        for (let k = 0; k < merged.length; k++) {
          const sm: any = merged[k]
          if (!sm || sm.type !== 'user') continue
          if (lId && sm.client_msg_id && String(sm.client_msg_id) === lId) { exists = true; break }
          if (!lId && (String(sm.content ?? '') + '\u0000' + JSON.stringify(sm.attachments || [])) === lSig) { exists = true; break }
        }
        if (!exists) merged.push(lm)
      }
      messages.value = merged
    }
  } catch {}
  // 【R5 修复·根因级】后端回读同样"整体替换" messages.value → 同样复位本轮指针（防幽灵引用）。
  roundThinkMsg = null
  roundAiMsg = null
  lastMsgCount = messages.value.length
  updateFoldStates()
  // 【显示优化】历史/缓存加载完毕 → 强制滚到底部（首屏打开、切项目重载后都能立刻看到最新内容）
  scrollToBottom(true)
}
/** 智能折叠状态同步:最新一条展开，其余历史消息折叠（思考内容同样参与折叠，对齐旧版 chat_ui.html updateMessageFoldStates） */
function updateFoldStates() {
  const list = messages.value
  if (list.length === 0) return
  list.forEach((m, i) => {
    if (m.type === 'task') return // 任务卡不参与折叠
    if (m.type === 'scheduled') return // 【T-276】定时任务分隔条不参与折叠
    // 【显示优化】用户手动开合过的气泡永久跳过自动规则（手动优先级 > 自动折叠）:
    //  原实现是无条件覆盖，只能靠"少调用本函数"来规避"用户点击被重置"，
    //  有了本行保护后可放心把触发条件放宽到"任意新增气泡"。
    if (m.userTouched) return
    m.collapsed = i !== list.length - 1
  })
}
/** 【PERF-001·方案B】防抖落盘（400ms 合并）:
 *  浅 watch 后"流式只改最末一条 content、不改数组长度"不再触发 watch，
 *  故抽为独立函数，由 appendThink / appendAiOutput 末尾显式调用兜底落盘。 */
function schedulePersist() {
  if (persistTimer) clearTimeout(persistTimer)
  persistTimer = setTimeout(() => {
    // 【T-1416·批2】回调整体委托 persistMessages():落盘唯一入口，isFloat 守卫在函数首行统一生效。
    //  删掉此处内联本地镜像写与直调 backend，消除第二套写点（防将来两处不同步）；loadedProjectName 语义随委托保留。
    persistTimer = null
    persistMessages()
  }, 400)
}
/** 【PERF-001·方案B·治本】由 deep watch 改浅 watch（仅监听数组长度）:
 *  原 `watch(messages, ..., { deep: true })` 每帧递归遍历整棵 messages（长对话 O(n) 主线程损耗，卡顿主源）；
 *  流式增量只改"最末一条气泡 content"、不改数组长度 → 浅 watch 天然不触发 → 无 O(n) 递归；
 *  落盘/滚底/折叠仍由"显式 schedulePersist + 长度变化回调"完整覆盖，功能零回退。
 *  （新增气泡 push 时长度变化 → 回调照常触发，语义与改前一致） */
watch(() => messages.value.length, () => {
  schedulePersist()
  // 【显示优化】任意"新增气泡"都同步折叠态 + 自动滚底（think / ai / 次级消息的流式新增同样触发）:
  //  原 A2 修复刻意收窄到"仅用户消息"是为规避"用户手动展开被自动折叠重置"；
  //  现 updateFoldStates() 已跳过 userTouched 气泡，该顾虑从根上消除，故放开触发条件。
  if (messages.value.length !== lastMsgCount) {
    const lastType = messages.value[messages.value.length - 1]?.type
    lastMsgCount = messages.value.length
    updateFoldStates()
    // 用户主动发消息 → 强制滚底；AI 流式新增 → 智能跟随（用户正在上翻时不打断）
    scrollToBottom(lastType === 'user')
  }
})

/** ===== Q3甲:能量条状态机（SSE task_active → 蓝色流光；memory_saved / error → 熄灭） ===== */
let es: EventSource | null = null

/** 修复:SSE 健壮性（对齐 chat_ui.html）——看门狗 / 重连 / 帧节流 状态 */
let reconnectCount = 0
const MAX_RECONNECT = 5
let lastEventAt = Date.now()
let reconnectTimer: any = null
let watchdogTimer: any = null
const WATCHDOG_TIMEOUT = 45000
const WATCHDOG_CHECK = 10000
/** 帧节流缓冲:每帧最多提交一次，避免高频分片引发大量渲染 */
let pendingThink = ''
let pendingStream = ''
let domUpdateScheduled = false
/** 帧节流句柄:requestAnimationFrame 返回的 number（供 cancelAnimationFrame 正确取消） */
let rafId = 0

/** C 修复:本轮是否已收到 SSE 流式内容（决定 fetch 返回后是否还需兜底 push 最终轮） */
const streamedThisTurn = ref(false)

/** A1修复:本轮 think/ai 气泡引用（各仅一条），避免"思考/正文交替到达"被切成多气泡；新一轮由用户消息触发重置 */
let roundThinkMsg: any = null
let roundAiMsg: any = null
/** 【R2 已降级为兜底】最后一条为用户消息则视为进入新一轮，重置本轮气泡引用。
 *  为什么降级:R1/R3 已用"终态事件(ai_output / error)显式置空 + user push 立即置空"
 *  作为分轮的权威机制（对齐旧前端 chat_ui.html 的 currentReasoningMsg / currentStreamMsg 置 null），
 *  本函数只在如下场景作为兜底保险:
 *    · 后端某路径未推送终态事件（异常降级路径）
 *    · 用户消息 push 后未走到 R3 的显式置空（异常路径兜底）
 *  注意:本函数不再作为分轮的唯一判据 —— "末条类型"判据一旦被数组整体替换 / 裁剪打断就会失效，
 *  这正是批次 A 引入"思考合并 / 输出合并"的直接原因，切勿回退为唯一判据。 */
function ensureRoundLandmarks() {
  const last = messages.value[messages.value.length - 1]
  if (!last || last.type === 'user') { roundThinkMsg = null; roundAiMsg = null }
}

/** 思考内容增量追加:同一轮内续写最后一条思考气泡（无则新开），默认展开。
 *  【R2b】不再调用 ensureRoundLandmarks() 分轮:分轮已由 R1（终态事件置空）+ R3（user push 置空）权威保证，
 *  本函数无条件按 roundThinkMsg 指针落点，指针失效时自然新开一条气泡（异常路径也有兜底）。 */
function appendThink(text: string) {
  if (!text) return
  if (roundThinkMsg && messages.value.includes(roundThinkMsg)) {
    roundThinkMsg.content = String(roundThinkMsg.content || '') + text
  } else {
    messages.value.push({ type: 'think', content: text })
    roundThinkMsg = messages.value[messages.value.length - 1]
  }
  // 【PERF-001·方案B】浅 watch 兜底:内容增量不改变数组长度、不触发 watch → 显式触发防抖落盘
  schedulePersist()
}

/** AI 正式回复流式直显（对齐原版 ai_output_stream 口径）:
 *  完全照搬后端原文 —— 不再做任何摘要/截断，工具调用文本随正文一起呈现。
 *  兼容两种后端口径:增量 delta（追加）/ 累积 full（以旧串为前缀时覆盖），杜绝重复。 */
function appendAiOutput(text: string) {
  if (!text) return
  // C 修复:标记本轮已有流式内容 → fetch 返回后不再 push 最终轮，避免重复/顶替
  streamedThisTurn.value = true
  // 【R2c】不再调用 ensureRoundLandmarks() 分轮:分轮已由 R1（终态事件置空）+ R3（user push 置空）权威保证。
  const last = (roundAiMsg && messages.value.includes(roundAiMsg)) ? roundAiMsg : null
  if (last) {
    const cur = String(last.content || '')
    if (text.length >= cur.length && text.startsWith(cur)) last.content = text
    else last.content = cur + text
  } else {
    messages.value.push({ type: 'ai', content: text })
    roundAiMsg = messages.value[messages.value.length - 1]
  }
  // 【PERF-001·方案B】浅 watch 兜底:内容增量不改变数组长度、不触发 watch → 显式触发防抖落盘
  schedulePersist()
}

/** 方案A:切页/重连后从后端拉取本轮输出快照，按 query 找回对应问答对，实时补齐断线期间丢弃的流式增量。
 *  仅当现有气泡内容比快照短时才以快照覆盖（保护正常流式已渲染的更多内容）；快照为空或未done也可用（实时累积）。 */
async function syncLastOutput() {
  try {
    // 【T-271】快照同样按 (project, session_id) 复合键取，带当前项目
    const resp = await fetch('/api/chat/last_output/' + sessionId.value + '?project=' + encodeURIComponent(currentProjectName()))
    if (!resp.ok) return
    const payload = await resp.json()
    const snap = payload && payload.data
    if (!snap || !snap.query) return
    const q = String(snap.query)
    // 从后往前找最后一条匹配 query 的 user 消息
    let userIdx = -1
    for (let i = messages.value.length - 1; i >= 0; i--) {
      const m = messages.value[i]
      if (m.type === 'user' && String(m.content) === q) { userIdx = i; break }
    }
    if (userIdx < 0) return
    const reasoning = String(snap.reasoning || '')
    const output = String(snap.output || '')
    // 补齐思考气泡:现有内容更短则以快照覆盖（补齐缺口），不存在则新建在 user 之后
    if (reasoning) {
      let thinkMsg: ChatMsg | null = null
      // 【2c】对齐 ai 分支口径:从 user 之后倒序找最后一条 think，避免多气泡时补到旧气泡
      for (let i = messages.value.length - 1; i > userIdx; i--) {
        if (messages.value[i].type === 'think') { thinkMsg = messages.value[i]; break }
      }
      if (thinkMsg) {
        // 【2c·前缀守卫】对齐 ai 分支 M5 口径:快照需"更长 且 现气泡内容是快照前缀"才整段补齐，
        //   避免跨轮累积 reasoning 把本条 think 顶替成"上一轮+本轮"（视觉气泡被切开又拼回）。
        const cur = String(thinkMsg.content || '')
        if (reasoning.length > cur.length && reasoning.startsWith(cur)) thinkMsg.content = reasoning
      } else {
        // 【2c·补齐守卫】新建前判断末尾气泡是否已含快照内容（相等或已包含），命中则不重复插入，
        //   避免 SSE 流已把 reasoning 归并到其它气泡后，快照再插一条重复 think。
        const tail = messages.value.length ? messages.value[messages.value.length - 1] : null
        const tailText = tail ? String(tail.content || '') : ''
        if (!(tailText === reasoning || tailText.includes(reasoning))) {
          messages.value.splice(userIdx + 1, 0, { type: 'think', content: reasoning })
        }
      }
    }
    // 补齐正文气泡:同口径，从 user 之后倒序找最后一条 ai
    if (output) {
      let aiMsg: ChatMsg | null = null
      for (let i = messages.value.length - 1; i > userIdx; i--) {
        if (messages.value[i].type === 'ai') { aiMsg = messages.value[i]; break }
      }
      if (aiMsg) {
        // 【M5·二级守卫】覆盖条件收紧:快照需"更长 且 现气泡内容是快照前缀"才整段补齐。
        //   背景:后端快照若仍带跨轮累积，会出现 output = "气泡1+气泡2" 而 cur = "气泡2"，
        //   旧逻辑仅比长度就会把气泡2整段顶替成"气泡1+气泡2"（视觉累积）。
        //   cur 为空时 startsWith('') 恒为真 → 不影响"断线期间前端无内容、需按快照补齐"的正常场景。
        const cur = String(aiMsg.content || '')
        if (output.length > cur.length && output.startsWith(cur)) aiMsg.content = output
      } else {
        // 【2c·补齐守卫】新建前判断末尾气泡是否已含快照内容（相等或已包含），命中则不重复插入，
        //   避免快照 output 与已有流式内容跨类型判重失败，多出一条 ai 重复气泡。
        const tail = messages.value.length ? messages.value[messages.value.length - 1] : null
        const tailText = tail ? String(tail.content || '') : ''
        if (!(tailText === output || tailText.includes(output))) {
          messages.value.push({ type: 'ai', content: output })
        }
      }
    }
    // 对齐旧版 chat_ui.html:快照已完成(done) 且能量柱仍在流动 → 复位熄灭（重连/切页补齐后同步关灯，避免能量柱卡死）
    if (snap.done === true && taskActive.value) taskActive.value = false
    // 补齐后立即落盘一次，保证切页往返不回放
    persistMessages()
    // 【SCROLL-001·补齐后滚底】syncLastOutput 异步补插 think/ai 消息后会"顶掉"loadProjectMessages 末尾的滚底，
    //   故此处 DOM 更新后强制滚底一次（主对话页 + 悬浮窗同组件，一处双端生效）
    nextTick(() => scrollToBottom(true))
  } catch (e) {
    console.error('[sync] 补齐本轮输出失败（已忽略）:', e)
  }
}

/** ===== SSE 健壮性（对齐 chat_ui.html）:帧节流 / 看门狗 / 重连 ===== */
/** 帧节流刷新:把缓冲的思考/正文增量每帧提交一次，避免高频分片导致大量重排 */
function flushDomUpdates() {
  domUpdateScheduled = false
  rafId = 0
  if (pendingThink) { appendThink(pendingThink); pendingThink = '' }
  if (pendingStream) { appendAiOutput(pendingStream); pendingStream = '' }
}

/** 心跳看门狗:45秒无任何消息判连接僵死（浏览器不触发 onerror），主动关闭并重连 */
function startWatchdog() {
  stopWatchdog()
  watchdogTimer = setInterval(() => {
    if (es && es.readyState === EventSource.OPEN && Date.now() - lastEventAt > WATCHDOG_TIMEOUT) {
      console.warn('[SSE] 心跳看门狗:45秒无消息，判定连接僵死，主动重连')
      lastEventAt = Date.now()
      reconnectSSE()
    }
  }, WATCHDOG_CHECK)
}
function stopWatchdog() {
  if (watchdogTimer) { clearInterval(watchdogTimer); watchdogTimer = null }
}

/** 统一重连:指数退避1/2/3/4/5秒，连续5次失败停止（网络恢复自动重试，不刷新页面、不丢对话） */
function reconnectSSE() {
  try { if (es) es.close() } catch {}
  if (reconnectCount >= MAX_RECONNECT) {
    console.error('[SSE] 连续5次重连失败，停止重连；网络恢复后将自动重试')
    // 对齐旧版 chat_ui.html:重连彻底失败 → 强制熄灭能量柱，避免永久流动卡死
    taskActive.value = false
    return
  }
  reconnectCount++
  if (reconnectTimer) clearTimeout(reconnectTimer)
  reconnectTimer = setTimeout(connectStatusSSE, 1000 * reconnectCount)
}

/** 页面重新可见 / 网络恢复时，若连接已关闭则主动重连 */
function onVisibilityChange() {
  if (document.visibilityState === 'visible' && (!es || es.readyState === EventSource.CLOSED)) reconnectSSE()
}
function onNetworkOnline() {
  reconnectCount = 0
  reconnectSSE()
}

/** 【T-1389·A·激活重拉】向服务端对账当前项目（只读，绝不触发切换请求）。
 *  存在理由:
 *   ① F2a 原实现是 `if (!curProject.value)` 判空 —— 本地一旦有旧值就永不再核对，
 *      后端已切、本地未切时补不回来（跨窗同步缺口①的真因）；
 *   ② 页面已挂载但 `project_switched` 广播丢失（订阅池无队列时后端直接丢包）时，
 *      没有任何重拉触发点，只能靠「窗口重新聚焦」补课。
 *  硬约束:本函数只做「读 + 落地」，全段禁调 switchProject() / POST /api/project/switch，
 *    否则形成「对账 → 切项目 → 再广播」的跨窗互踢死循环。
 *  判空口径:HTTP 非 200 / code 非 200 / project_name 为空串或 'default' 一律直接 return，
 *    不写状态、不抛错（服务刚启动时后端 project_name 就是空串，属正常态）。 */
async function syncCurrentProjectFromServer() {
  // 【T-1429·低危2-1】复用 :778 现成 syncing 作 in-flight 标志（不新增全局变量、不自造第二套）:
  //   focus 防抖 与 project_switched 广播交错时可能重入 → 两路各落一次盘、各拉一次历史，
  //   形成「A 路拉回旧快照覆盖 B 路新快照」窗口。复用同一互斥语义即可，最坏情形为跳过本次对账，
  //   而非写错项目归属（跳过由下一次 focus/visibility 对账补齐）。
  if (syncing) return
  syncing = true
  try {
    const curRes = await fetch('/api/project/current')
    if (!curRes.ok) return
    const curJson = await curRes.json()
    if (!curJson || curJson.code !== 200) return
    const curName = String(curJson.project_name || '').trim()
    // 空串 / 'default' → 视为「全局」或服务未就绪:按约定不写任何状态，直接返回
    if (!curName || curName === 'default') return
    // 与本地选中项比对:相同则什么都不做（最常见路径，避免无谓的 localStorage 写入 + 历史重载）
    if (curName === currentProjectName()) return
    // 【T-1394·缺口①同源口径】下拉框 option 的 value 来自 /api/project/list 的列表项；
    //  列表未加载时反查不到同源项 → 先补载。onMounted / window focus 共用本函数，补载放这儿即覆盖全部入口。
    if (!projects.value.length) await loadProjects()
    // 反查失败（后端已切、list 未含该项目）→ 不硬写、不猜 project_root，保留本地原值，等下次对账再补
    const hit = projects.value.find((p) => p.project_name === curName)
    if (!hit) {
      console.warn('[project] 对账未命中项目列表项，保留本地选中值:', curName)
      return
    }
    // 切前先按「旧项目」落盘（persistMessages 内部用 loadedProjectName），否则旧项目消息永久丢失
    persistMessages()
    // 【T-1394·缺口①同源口径】直接序列化列表项本身，与 <option :value="JSON.stringify(p)"> 完全同源；
    //  原实现优先取 curJson.project_root（绝对路径），与 list 的相对路径永不相等 → v-model 匹配不到 → 空白。
    const projStr = JSON.stringify(hit)
    curProject.value = projStr
    try { localStorage.setItem('current_selected_project', projStr) } catch {}
    // 项目已变 → 载入新项目消息缓存（loadedProjectName 在该函数内同步锁定，保证后续落盘同源）
    loadProjectMessages()
  } catch (e) {
    // 对账失败不阻塞任何主流程:按本地已恢复的项目继续（失败可见化，不静默吞）
    console.warn('[project] 对账当前项目失败，按本地状态继续:', e)
  } finally {
    // 【T-1429·低危2-1】成功/失败/任一早退均复位，避免 in-flight 标志永久挡住后续对账
    syncing = false
  }
}

/** 【T-1389·A】窗口重新聚焦 → 对账一次当前项目:
 *  覆盖「页面已挂载但广播丢失」场景（悬浮窗切项目时订阅池无队列 → 后端丢包，页面收不到）。
 *  防抖:托盘 / 悬浮窗频繁切焦点时限制最小间隔，避免短时间连发多轮 fetch + 历史重载。 */
const SYNC_MIN_INTERVAL = 800
let lastFocusSyncAt = 0
function onWindowFocus() {
  const now = Date.now()
  if (now - lastFocusSyncAt < SYNC_MIN_INTERVAL) return
  lastFocusSyncAt = now
  syncCurrentProjectFromServer()
}

/** 气泡折叠切换（对齐原版 msg-toggle-btn） */
function toggleFold(m: any) {
  m.collapsed = !m.collapsed
  // 【显示优化】打"用户手动开合过"标记 → updateFoldStates() 此后永久跳过它，
  //  即使用户正在展开阅读时又有新内容进来，也不会被自动折叠重置。（think 气泡同样走本函数）
  m.userTouched = true
}

/** 复制文本到剪贴板（对齐原版 handleCopy:clipboard 优先，execCommand 兜底，全环境兼容） */
function handleCopyText(text: string) {
  if (!text) return
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text)
      return
    }
  } catch {}
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
  } catch {}
}

/** 【附件方案②·F1】点击缩略图 → 新标签页打开原图（对齐旧页 chat_ui.html 的 window.open 口径，零新组件）。
 *  为什么必须抽成方法、而不是在模板里直接写 window.open:
 *  Vue 3 模板表达式的作用域是"组件渲染上下文"（即 setup 暴露的绑定），而 window 属于浏览器全局对象、
 *  不在该上下文内 → vue-tsc 类型检查会直接报 TS2339
 *  （Property 'window' does not exist on type 'CreateComponentPublicInstanceWithMixins<...>'），
 *  导致 npm run build 卡在 `vue-tsc --noEmit` 这一步（vite build 根本跑不到）。
 *  抽到 <script setup> 作用域后，函数体内访问全局 window 完全合法，模板只调用实例方法（类型可知）。 */
function openImage(url: string) {
  if (!url) return
  window.open(url, '_blank')
}

/** 【T-276】定时任务执行报告弹窗:点对话页的定时任务分隔条 → 读报告 markdown 展示 */
const schedReportVisible = ref(false)
const schedReportTitle = ref('')
const schedReportContent = ref('')
const schedReportLoading = ref(false)
async function openScheduledReport(m: any) {
  const file = String((m && m.report_file) || '').trim()
  if (!file) return
  schedReportTitle.value = `⏰ 定时任务「${String((m && m.task_name) || '定时任务')}」执行报告`
  schedReportContent.value = ''
  schedReportVisible.value = true
  schedReportLoading.value = true
  try {
    const resp = await fetch('/api/scheduler/reports/' + encodeURIComponent(file))
    const data = await resp.json()
    schedReportContent.value = String((data && data.data) || '（报告为空）')
  } catch (e) {
    schedReportContent.value = '❌ 读取报告失败'
  } finally {
    schedReportLoading.value = false
  }
}
function closeSchedReport() {
  schedReportVisible.value = false
}

function connectStatusSSE() {
  try {
    // 【T-271】会话键复合:(project, session_id) —— 订阅通道按项目隔离，建连时带当前项目
    es = new EventSource('/api/chat/stream/' + sessionId.value + '?project=' + encodeURIComponent(currentProjectName()))
    // 连接建立（含重连成功）:重置退避计数、刷新时间戳并启动心跳看门狗
    es.onopen = () => {
      reconnectCount = 0
      lastEventAt = Date.now()
      startWatchdog()
      console.log('[SSE] connected')
      // 对齐旧版 chat_ui.html:重连成功后兜底查询断线期间任务是否已结束，补齐流式缺口并复位能量柱
      syncLastOutput()
    }
    es.onerror = (e) => {
      console.error('[SSE] error，触发重连', e)
      reconnectSSE()
    }
    // 【T-1394·缺口①】回调改 async:project_switched 分支需先 await 补载 projects，再反查同源列表项
    es.onmessage = async (ev) => {
      try {
        let raw = String(ev.data || '').trim()
        // data: 前缀防御:某些网关会给已解析数据再加 data: 前缀（对齐 chat_ui.html）
        if (raw.startsWith('data: ')) raw = raw.slice(6).trim()
        if (!raw) return
        const msg = JSON.parse(raw)
        lastEventAt = Date.now() // 收到任意消息都刷新看门狗时间戳（含心跳）
        if (msg.type === 'heartbeat') {
          reconnectCount = 0
          return
        }
        if (msg.type === 'task_active') {
          taskActive.value = !!msg.active
        } else if (msg.type === 'task_state_changed') {
          // 任务状态变化：只刷新待确认入口，不再向消息流插卡
          refreshPendingTasks()
        } else if (msg.type === 'context_compacting') {
          showCompactionRunning(msg)
          return
        } else if (msg.type === 'context_compacted') {
          showCompactionDone(msg)
          return
        } else if (msg.type === 'ai_loop_detected') {
          // 后端检测到思考/回复退化重复：清掉本轮已流出的异常内容，避免把成千上万个重复字符留在气泡里。
          pendingThink = ''
          pendingStream = ''
          if (roundThinkMsg) {
            roundThinkMsg.content = '【检测到思考输出循环，已中止本轮】'
            roundThinkMsg = null
          }
          if (roundAiMsg) {
            roundAiMsg.content = ''
            roundAiMsg = null
          }
          if (!msg.retry) {
            messages.value.push({
              type: 'ai',
              content: `⚠️ ${String(msg.content || '检测到思考/回复输出重复，已中止。')}`,
            })
            taskActive.value = false
          }
          return
        } else if (msg.type === 'ai_reasoning') {
          // 思考流:入帧节流缓冲，同一帧内合并提交，避免高频重排
          pendingThink += String(msg.content || '')
          if (!domUpdateScheduled) { domUpdateScheduled = true; rafId = requestAnimationFrame(flushDomUpdates) }
        } else if (msg.type === 'ai_output_stream') {
          // AI 正式回复流式:入帧节流缓冲，原文直显
          pendingStream += String(msg.content ?? msg.text ?? '')
          if (!domUpdateScheduled) { domUpdateScheduled = true; rafId = requestAnimationFrame(flushDomUpdates) }
        } else if (msg.type === 'ai_output' || msg.type === 'error') {
          // 流结束:先渲染残留分片，避免最后分片丢失
          if (rafId) { cancelAnimationFrame(rafId); rafId = 0 }
          if (domUpdateScheduled || pendingThink || pendingStream) {
            flushDomUpdates()
          }
          if (msg.type === 'ai_output') {
            // 兜底:若本轮未收到任何流式正文，用完整内容写入消息流，避免丢弃
            if (!streamedThisTurn.value) {
              const fullOut = String(msg.content ?? msg.text ?? '')
              if (fullOut) {
                messages.value.push({ type: 'ai', content: fullOut })
                streamedThisTurn.value = true
              }
            }
          } else {
            messages.value.push({ type: 'ai', content: `❌ ${String(msg.content ?? '')}` })
            // error 为异常终态，直接熄灭能量条
            taskActive.value = false
            stopping.value = false
          }
          // 【R1 修复·根因级，对齐旧前端 chat_ui.html L1451-1518】终态事件显式置空本轮气泡指针:
          // 旧前端靠 ai_output / error 让 currentReasoningMsg / currentStreamMsg 置 null 来分轮，
          // 不是靠"看末条是不是 user"。我批次 A 引入的 ensureRoundLandmarks() 用末尾类型判定，
          // 一旦 messages.value 被整体替换（loadProjectMessages / syncLastOutput）或被裁剪，
          // 判据就会失效 → 指针永不重置 → 多轮 thinking 全部追加到同一条 think 气泡（用户报的"思考合并"）、
          // 多轮正文全部追加到同一条 ai 气泡（用户报的"输出合并"）。
          // 这里显式置空，与数组整体替换、与末条类型彻底解耦，是分轮的权威机制（与 R3 互补成闭环）。
          roundThinkMsg = null
          roundAiMsg = null
          // Q3甲:ai_output（正文输出）不熄灭能量条，等后端 memory_saved（工具链全部完成）再熄灭（对齐原文件 chat_ui.html）
          // 流结束立即落盘一次，避免防抖延迟导致最后一轮内容未持久化
          persistMessages()
        } else if (msg.type === 'secondary_to_main') {
          // 次级模型 @主控 → 主对话页只显示一条"来自XX的消息"（不自动唤醒、不自动回复，避免无限续接）
          const sender = String(msg.sender || '次级')
          const body = String(msg.content ?? '')
          // 【头像接入】透传后端 payload 的 slot（2~9 → 各自头像）；
          // 旧后端无该键时落 0 → senderIcon() 走 role 反查兜底，不报错、不退化。
          const senderSlot = Number(msg.slot) || 0
          if (body) messages.value.push({ type: 'secondaryMsg', role: sender, content: body,
                                          slot: senderSlot } as any)
        } else if (msg.type === 'float_relay_input') {
          // 【批4·C3】主窗投递过来的输入:只有悬浮窗是执行者，主窗收到直接忽略（防双执行）。
          if (!isFloat.value) return
          const relayId = String(msg.msg_id || '').trim()
          const relayContent = String(msg.content ?? '')
          const relayAttach = Array.isArray(msg.attachments) ? msg.attachments : []
          if (relayContent) {
            // 单次执行:沿用投递来的 client_msg_id，禁止在这里重新生成 ——
            //  一旦重生 id，主窗 pending 与后端 user_message_saved 的 msg_id 就对不上，C4 同 id 替换断链。
            // 末参 false:不清悬浮窗用户正在输入的草稿与已备附件（见 doSend 注释）。
            await doSend(relayContent, relayAttach, relayId, false)
          }
        } else if (msg.type === 'memory_saved') {
          // 记忆落盘=整轮对话真正结束，此时才熄灭蓝色能量条
          taskActive.value = false
          stopping.value = false
        } else if (msg.type === 'user_message_saved') {
          // 【T-1391·B】跨窗用户消息广播（缺口②治本）:另一窗口发出的用户消息，本窗补齐渲染。
          // 硬约束:本分支只做「本地渲染补充」，不重设项目归属、不调 switchProject()；
          //  后端按 client_msg_id 幂等去重，收到方再回写也不会把同一条重复广播。
          const savedProj = String(msg.project_name || '').trim()
          // ① 项目同值才插:别的项目的用户消息不得混进当前会话（空值视为全局，允许）
          if (!savedProj || savedProj === currentProjectName()) {
            const savedId = String(msg.msg_id || '').trim()
            const savedContent = msg.content
            const savedAttach = Array.isArray(msg.attachments) ? msg.attachments : []
            // ② 去重判据（唯一）:本地已有同 client_msg_id 的 user 消息 → 自己发的广播回来了，跳过。
            //    兜底:历史老消息无 client_msg_id → 退化按「内容 + 附件」指纹比对，命中同样跳过。
            const savedSig = String(savedContent ?? '') + '\u0000' + JSON.stringify(savedAttach)
            let isDup = false
            // 【批4·C4】记录命中下标:同 id 命中不一定是「别的窗发来的」，也可能是
            //  主窗投递后本地那条 pending 还没替换 —— 这种情况要替换，不能只跳过。
            let dupIdx = -1
            for (let i = 0; i < messages.value.length; i++) {
              const old: any = messages.value[i]
              if (!old || old.type !== 'user') continue
              if (savedId && old.client_msg_id && String(old.client_msg_id) === savedId) { isDup = true; dupIdx = i; break }
              if (!savedId && (String(old.content ?? '') + '\u0000' + JSON.stringify(old.attachments || [])) === savedSig) { isDup = true; dupIdx = i; break }
            }
            if (isDup && dupIdx >= 0) {
              // 【批4·C4】命中且本地该条仍是待发 pending → 原地替换为正式消息（以广播内容为准、清 pending）。
              //  判据沿用上面同一套（client_msg_id 优先 / 无 id 退化指纹），不新造第二套去重逻辑。
              const hit: any = messages.value[dupIdx]
              if (hit && hit.type === 'user' && hit.pending) {
                messages.value[dupIdx] = {
                  type: 'user',
                  content: savedContent,
                  attachments: savedAttach,
                  client_msg_id: savedId || undefined,
                }
                updateFoldStates()
                scrollToBottom(true)
              }
            } else if (!isDup) {
              messages.value.push({
                type: 'user',
                content: savedContent,
                attachments: savedAttach,
                client_msg_id: savedId || undefined,
              })
              // 跨窗补插用户消息 → 同步折叠态并强制滚到底部（与 onStorageChange 修复③ 同口径）
              updateFoldStates()
              scrollToBottom(true)
            }
          }
        } else if (msg.type === 'project_switched') {
          // 【强绑定·F1】后端切换成功广播（payload 仅 project_name）→ 本窗只做「接收并落地」。
          // 硬约束:此分支内禁调 switchProject() / POST /api/project/switch，
          //  否则形成「广播 → 切项目 → 再广播」回环（方案 R1 高优风险）。
          const nextName = String(msg.project_name || '').trim()
          const isGlobal = !nextName || nextName === 'default'
          // 同值比对直接跳过（方案 R2:发起方自己也订阅同一 default 通道，会收到自己触发的广播）
          const sameProject = isGlobal ? currentProjectName() === 'default' : nextName === currentProjectName()
          if (!sameProject) {
            // 【T-1414·批1 前置③】切项目分支 in-flight 守卫（T-1398 遗留低危同源）:
            //  并发两路各落一次盘、各拉一次历史 → 「A 路拉回旧快照覆盖 B 路新快照」丢消息窗口。
            //  连点语义:只生效第一次（用户 11-09 已拍板接受）。
            if (syncing) return
            syncing = true
            try {
              // 【T-1394·缺口①同源口径】广播只带 project_name；列表未加载时反查不到同源项 → 先补载
              if (!isGlobal && !projects.value.length) await loadProjects()
              const hit = isGlobal ? undefined : projects.value.find((p) => p.project_name === nextName)
              // 切项目前先按「旧项目」落盘（persistMessages 用 loadedProjectName），否则旧项目消息永久丢失
              persistMessages()
              // 【T-1394·缺口①同源口径】命中 → 直接序列化列表项，与 option 的 value 完全同源；
              //  未命中（启动早期 / list 尚未含该项目）→ 兜底最小串，保证 currentProjectName() 解析正确；
              //  下拉框短暂空白由下一次 focus/启动对账补齐，此处不硬猜 project_root。
              let projStr = ''
              if (hit) {
                projStr = JSON.stringify(hit)
              } else {
                projStr = JSON.stringify({
                  project_name: isGlobal ? 'default' : nextName,
                  project_root: '',
                  manual_path: '',
                })
              }
              // 与 onMounted / onStorageChange 同口径归一化:「全局/default」一律置空串，防下拉框回显空白
              curProject.value = isGlobal ? '' : projStr
              try { localStorage.setItem('current_selected_project', projStr) } catch {}
              // 项目已变 → 载入新项目消息缓存（loadedProjectName 在该函数内同步锁定，保证后续落盘同源）
              // 【T-1414·批1 前置③】必须 await:标志要覆盖到回读结束，否则防重入形同虚设。
              await loadProjectMessages()
              // 【T-271】跨窗收到切项目广播 → 订阅通道也要跟着切到新项目
              resubscribeSSEForProject()
            } finally {
              // 成功/失败/早退均复位，避免标志卡死挡住后续切换
              syncing = false
            }
          }
        }
      } catch (err) {
        // 解析失败可见化:不再静默吞掉，便于 F12 定位
        console.error('[SSE] 消息解析失败:', err, ev.data)
      }
    }
  } catch (e) {
    console.error('[sse] 连接失败:', e)
  }
}

/** 【T-271】切项目后重建 SSE 连接:后端订阅池键已复合为 (project::session_id)，
 *  旧连接仍挂在「旧项目」通道上，不重建就收不到新项目的推送。
 *  立即重连（不走退避），并复位退避计数。 */
function resubscribeSSEForProject() {
  try { if (es) es.close() } catch {}
  es = null
  reconnectCount = 0
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null }
  connectStatusSSE()
}

/** ===== 跨窗口项目同步:主窗 ↔ 悬浮窗 共用本组件，凭原生 storage 事件双向同步项目 =====
 *  原理:窗口A切项目 → 写 localStorage['current_selected_project'] → 同源窗口B自动收到 storage 事件
 *  防死循环:e.newValue === curProject.value 时直接返回（同值不重复触发） */
function onStorageChange(e: StorageEvent) {
  // 【修复③·跨窗口用户消息同步】:助手输出走后端 SSE 广播（两窗同达），用户消息此前只本地 push，
  //  另一窗口收不到 → 实测"我的输出只在发送窗口出现"。这里监听本项目 chat_ 缓存变化，
  //  把本端缺失的 user 消息补齐。硬约束:原地 push（不整体替换数组）→ 不打断本端流式输出、不产生幽灵引用。
  if (e.key && e.key === 'chat_' + currentProjectName()) {
    if (!e.newValue) return
    try {
      const incoming = JSON.parse(e.newValue)
      if (!Array.isArray(incoming)) return
      // 指纹去重:type + content + attachments 相同视为同一条，避免两窗互写后重复补插
      const seen = new Set(
        messages.value
          .filter((m) => m.type === 'user')
          .map((m) => String(m.content) + '\u0000' + JSON.stringify(m.attachments || []))
      )
      let added = 0
      incoming.forEach((m: any) => {
        if (!m || m.type !== 'user') return
        const sig = String(m.content) + '\u0000' + JSON.stringify(m.attachments || [])
        if (seen.has(sig)) return
        seen.add(sig)
        messages.value.push(m)
        added++
      })
      // 【显示优化】跨窗口补插了用户消息 → 同步折叠态并强制滚到底部（另一窗口发的消息，本端也应看到）
      if (added > 0) { updateFoldStates(); scrollToBottom(true) }
    } catch {}
    return
  }
  if (e.key !== 'current_selected_project') return
  if (!e.newValue || e.newValue === curProject.value) return
  // 【修复·同上】另一窗口切到「（全局）」时，newValue 是 default 对象串，
  //  直接赋值同样会显示空白；此处与 onMounted 用同一归一化口径。
  curProject.value = isGlobalProjectStr(e.newValue) ? '' : e.newValue
  switchProject()
}
/** 刷新/重开窗口后补载「待确认」任务卡，保证徽标与按钮不丢 */
async function loadPendingTaskCards() {
  await refreshPendingTasks()
}

onMounted(async () => {
  loadPendingTaskCards()
  setInterval(() => { refreshPendingTasks() }, 30000)
  // 恢复上次选择的项目（跨页同步）——必须先恢复项目，消息缓存键才正确
  try {
    const sp = localStorage.getItem('current_selected_project')
    // 【修复·下拉框回显】「全局/default」统一归一化为空串，与 <option value=""> 对齐；
    //  原实现直接把 default 对象串塞给 v-model → 匹配不到任何 option → 切页回来显示空白。
    curProject.value = isGlobalProjectStr(sp) ? '' : (sp as string)
  } catch {}
  // 【强绑定·F2】【T-1389·A】启动对账:向只读端点拉一次后端当前项目并与本地比对回填。
  // 为什么必须放在 loadProjectMessages() 之前:消息缓存键 chat_<项目名> 与 loadedProjectName
  //  都由项目名决定，若先按 default 载入一轮再切项目，loadedProjectName 与 messages 会不同源
  //  （见上方 loadedProjectName 注释），落盘会写错 key。
  // 【T-1389·A 根因修复】原实现是 `if (!curProject.value)` 判空 —— 本地一旦有旧值就永不核对，
  //  后端已切、本地未切时补不回来（跨窗同步缺口①的真因）。
  //  现改为无条件对账；「空串 / 'default' 一律跳过不写状态」与「同值跳过」两条判据
  //  统一收进 syncCurrentProjectFromServer() 内部，本处只负责触发。
  // 【T-195】项目列表提到 await 链最前（下拉框启动即可用），失败退避重试 2 次；
  //   仍排在 syncCurrentProjectFromServer() / loadProjectMessages() 之前，项目归属对账顺序不变。
  await loadProjects()
  await syncCurrentProjectFromServer()
  // 恢复当前项目的持久化消息（切页 / 刷新不丢）
  loadProjectMessages()
  // 【阶段5-2·M4】恢复思考模式开关的持久化状态（不 await:异步读取，不阻塞后续 SSE 建连）
  loadThinkMode()
  // 【人设名展示·M5】异步读取主控（slot=1）人设名，供标题区动态显示（失败保持兜底显示"主控"，不阻塞建连）
  loadPersonaName()
  // A 修复:SSE 先建连（同步调用，不阻塞），避免 loadProjects 异常/耗时导致 SSE 从未连接
  connectStatusSSE()
  // 方案A:从后端拉取本轮输出快照，补齐切页/断线期间丢弃的流式增量（异步不阻塞建连）
  syncLastOutput()
  // 页面重新可见 / 网络恢复时自动重连（对齐 chat_ui.html）
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('online', onNetworkOnline)
  // 【T-1389·A】窗口重新聚焦 → 对账当前项目:
  //  覆盖「页面已挂载但 project_switched 广播丢失」场景（无订阅队列时后端直接丢包，页面收不到）
  window.addEventListener('focus', onWindowFocus)
  // 跨窗口项目同步:监听其他窗口切换项目（本窗口不触发，天然无死循环）
  window.addEventListener('storage', onStorageChange)
  // 【T-195】loadProjects() 已提到 await 链最前（syncCurrentProjectFromServer 之前），此处不再重复拉取
  // 【强绑定·F2b】项目字段回填:启动兜底（F2a）只拿到 project_name / project_root，
  //  只读端点 /api/project/current 不返回 manual_path → 下拉框回显会缺该字段。
  //  这里按当前项目名从已加载 projects 列表反查，补全缺失字段。
  //  硬约束:只补字段，不改项目归属、不重设 curProject 的 project_name；反查不到直接跳过，不写状态、不抛错。
  //  另:此处只改内存、不写 localStorage —— 写入会触发其它窗口 storage 事件 → 它们判定为新值并调 switchProject()，
  //  虽非死循环但会多发一次切换请求；而每次启动都会重跑本段，内存补全已足够。
  try {
    const curRaw = String(curProject.value || '')
    if (curRaw) {
      const curObj = JSON.parse(curRaw)
      const curName = String(curObj?.project_name || '').trim()
      if (curName && curName !== 'default') {
        const full = projects.value.find((p) => p.project_name === curName)
        if (full) {
          const nextRoot = curObj.project_root || full.project_root || ''
          const nextManual = curObj.manual_path || full.manual_path || ''
          // 仅在确有字段可补时写回，避免无意义替换触发多余重渲染
          if (nextRoot !== (curObj.project_root || '') || nextManual !== (curObj.manual_path || '')) {
            curProject.value = JSON.stringify({
              project_name: curName, // 归属不变:仍以当前选中名为准
              project_root: nextRoot,
              manual_path: nextManual,
            })
          }
        }
      }
    }
  } catch (e) {
    // 回填失败不阻塞后续渲染（失败可见化，不静默吞）
    console.warn('[project] 启动项目字段回填失败，按现有字段继续:', e)
  }
  // 【SCROLL-002·打开/切回多帧兜底滚底】onMounted 内 loadProjectMessages / syncLastOutput 均异步、
  //  且 SSE 回放 + 历史帧补插会持续追加富内容（代码块/工具块）撑高容器；单次滚底会被"顶掉"。
  //  这里在 nextTick + 短延时（300ms）各强制兜底一次，覆盖异步补插 + SSE 回放两个窗口。
  nextTick(() => scrollToBottom(true))
  setTimeout(() => scrollToBottom(true), 300)
})

onUnmounted(() => {
  // 清理 SSE 连接 + 看门狗 / 重连定时器 + 事件监听，避免内存泄漏
  stopWatchdog()
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null }
  hideCompactionBanner()
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('online', onNetworkOnline)
  // 【T-1389·A】移除窗口聚焦监听（与 onMounted 注册严格配对，防内存泄漏）
  window.removeEventListener('focus', onWindowFocus)
  window.removeEventListener('storage', onStorageChange)
  if (es) { es.close(); es = null }
})
</script>

<style scoped>
/* 能量条:不额外加任何外框/底色，靠内部小能量柱依次点亮与熄灭体现"任务进行中" */
.box-div-nkke7 > div {
  background-color: #d8dce5;
}
.box-div-nkke7.energy-active > div {
  animation: dotPulse 1.05s ease-in-out infinite;
}
.box-div-nkke7.energy-active > div:nth-child(1) { animation-delay: 0s; }
.box-div-nkke7.energy-active > div:nth-child(2) { animation-delay: .1s; }
.box-div-nkke7.energy-active > div:nth-child(3) { animation-delay: .2s; }
.box-div-nkke7.energy-active > div:nth-child(4) { animation-delay: .3s; }
.box-div-nkke7.energy-active > div:nth-child(5) { animation-delay: .4s; }
.box-div-nkke7.energy-active > div:nth-child(6) { animation-delay: .5s; }
.box-div-nkke7.energy-active > div:nth-child(7) { animation-delay: .6s; }
.box-div-nkke7.energy-active > div:nth-child(8) { animation-delay: .7s; }
.box-div-nkke7.energy-active > div:nth-child(9) { animation-delay: .8s; }
@keyframes dotPulse {
  0%, 100% { background-color: #d8dce5; transform: scaleY(1); }
  50% { background-color: var(--primary); transform: scaleY(1.18); }
}
/* 气泡正文:保留换行、长词强制换行（原版 content.innerText 口径，不引入 markdown 依赖） */
.box-span-faprc,
.box-span-vlxkl,
.box-span-mugyd {
  white-space: pre-wrap;
  word-break: break-word;
}

/* 气泡操作栏:折叠 / 复制（对齐原版 message-actions + msg-toggle-btn / msg-copy-btn） */
.box-div-msgact {
  display: flex;
  flex-direction: row;
  gap: 6px;
  margin-top: 4px;
}
.box-button-msgact {
  border: none;
  background: transparent;
  color: #86909c;
  font-size: 12px;
  line-height: 1.4;
  padding: 2px 6px;
  border-radius: 4px;
  transition: color .15s ease, background-color .15s ease;
}
.box-button-msgact:hover {
  /* 【视觉分层·M8】气泡操作按钮（折叠▾/复制⧉）hover 色改走全局主色令牌:
     该按钮同时挂在「用户蓝底气泡 / 系统派发灰底气泡 / AI 白底气泡」三类气泡旁，
     属"消息视觉分层"的直接关联区 → 与 .msg-sys / 用户气泡共用同一令牌来源，
     切主色时按钮 hover 与气泡自动同步，不再出现"气泡变了、按钮没变"的割裂。
     原值 #165DFF 与 var(--primary) 当前同值 → 本次改动视觉零变化，仅统一令牌来源。
     【L0 兜底】加第二参数 #165DFF:theme.js 未加载 / 加载失败时按钮 hover 仍可见（保命）；
     theme.js 加载成功时其写入 :root 的内联 style 优先级更高，自动跟随主题色，两层互不干扰。 */
  color: var(--primary, #165DFF);
  background-color: #f2f3f5;
}

/* 【RENDER-002】"加载更早"入口按钮:纯文字、居中、无图标；风格对齐 .box-button-msgact
   hover 走全局主色令牌 var(--primary, #165DFF)，与主题统一切换蛛丝合缝 */
.box-button-loadmore {
  align-self: center;
  border: 1px solid var(--primary-light, #E8F0FF);
  background: transparent;
  color: #86909c;
  font-size: 12px;
  line-height: 1.4;
  padding: 4px 12px;
  margin-bottom: 4px;
  border-radius: 12px;
  cursor: pointer;
  transition: color .15s ease, border-color .15s ease;
}
.box-button-loadmore:hover {
  color: var(--primary, #165DFF);
  border-color: var(--primary, #165DFF);
}

/* 折叠态:限制高度（4.8em ≈ 3 行，对齐旧版 chat_ui.html 的 .content.fold）+ 隐藏溢出，点击「▸」恢复 */
.msg-folded {
  max-height: 4.8em;
  overflow: hidden;
  position: relative;
}

/* 工具调用提示条（已弃用，保留样式不影响；原版无此节点） */
.box-div-tooltip {
  display: none;
}
.box-div-tooltip.tt-error { background-color: #fff1f0; color: #d4380d; }
.box-div-tooltip.tt-warning { background-color: #fff7e8; color: #d25f00; }
.box-span-tooltip { word-break: break-all; }

/* 附件预览条:缩略图 + 文件名 + ✕ 可取消 */
.box-div-attach {
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 8px;
}
.box-attach-item {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 4px;
  padding: 4px 6px;
  background-color: #f2f3f5;
  border-radius: 6px;
  font-size: 12px;
  color: #4e5969;
}
.box-attach-thumb {
  width: 36px;
  height: 36px;
  object-fit: cover;
  border-radius: 4px;
  display: block;
}
.box-attach-name { max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.box-attach-del {
  border: none;
  background: transparent;
  color: #86909c;
  font-size: 14px;
  line-height: 1;
  padding: 0 2px;
}
.box-attach-del:hover { color: #d4380d; }

/* 思考模式开关:双态（开=主色轨道+滑块右，关=灰轨道+滑块左），过渡柔和 */
.box-div-7pnux {
  transition: background-color .2s ease, justify-content .2s ease;
}
.box-div-7pnux.think-on {
  /* 【主题统一·M1】开启态轨道改用全局主色令牌 var(--primary) + 兜底 #165DFF:
     病灶:原先硬编码 #165DFF → 用户把主题改成粉紫/红等主色时，开关仍是蓝色（未接主题）。
     兜底值保证 theme.js 加载失败时开关仍可见可辨（与本文件 L0 兜底口径一致）。
     !important 保留:轨道底色由本类覆盖 .box-div-7pnux 基础的灰轨 #d8dce5。 */
  background: var(--primary, #165DFF) !important;
  justify-content: flex-end !important;
}
.box-div-8ouzx {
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

.box-div-62xqx {
  display: flex;
  flex-direction: row;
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

.box-div-yanfg {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 145px;
  min-height: 40px;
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
  align-items: stretch;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

/* 悬浮窗模式:隐藏外层导航栏，仅保留对话区（URL 带 ?mode=float 时生效，主窗默认不受影响） */
.float-mode .box-div-yanfg {
  display: none;
}

/* 悬浮窗模式:标题行与两控件同排（仅悬浮窗生效，主窗样式零改动） */
.float-mode .box-div-59iim {
  justify-content: space-between;
  align-items: center;
}

.box-div-title-float {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
}

.box-span-3ttij {
  font-size: 18px;
  color: #1d2129;
  align-self: center;
  height: 68px;
  width: auto;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-span-6kcox {
  font-size: 20px;
  font-weight: 600;
  color: #1d2129;
  text-align: center;
  margin-bottom: 12px;
  align-self: center;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-gvyw3 {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-hyhye {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-ebs5o {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-lnrux {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-poots {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-v4ho7 {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-wr90q {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-0ihym {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-zjopk {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-e327z {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-button-71sid {
  font-size: 14px;
  color: #4e5969;
  background-color: #ffffff;
  border-style: solid;
  padding-top: 6px;
  padding-right: 6px;
  padding-bottom: 6px;
  padding-left: 6px;
  width: 100%;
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

.box-div-2uaow {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  align-items: flex-end;
  justify-content: flex-end;
  margin-top: auto;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-p-4xtqa {
  font-size: 14px;
  color: #4e5969;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-35526 {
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

.box-div-bk778 {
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

.box-div-9a58f {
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

.box-div-59iim {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-h2-l1ula {
  font-size: 22px;
  font-weight: 600;
  /* 【标题横排修复】不允许中文逐字换行（此前被同级控件块挤压 → 竖排），且不参与 flex 收缩 */
  white-space: nowrap;
  flex-shrink: 0;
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

.box-div-4w6en {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  flex-grow: 1;
  min-height: 400px;
  overflow: hidden;
  background-color: #ffffff;
  padding-top: 0px;
  padding-right: 0px;
  padding-bottom: 0px;
  padding-left: 0px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-j3t1o {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
  /* 【标题横排修复】原 width:100% 会独占整行、把同级 h2 挤成逐字竖排；改为弹性占位（只吃剩余空间，不挤压标题） */
  flex: 1 1 auto;
  min-width: 0;
  justify-content: space-between;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-7d3d1 {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
  width: auto;
  flex-grow: 1;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-select-644z5 {
  font-size: 13px;
  color: #1f2329;
  background-color: #ffffff;
  border-style: solid;
  border-color: #e5e6eb;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  padding-top: 4px;
  padding-right: 8px;
  padding-bottom: 4px;
  padding-left: 8px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-ywdge {
  font-size: 12px;
  color: #4e5969;
  background-color: #f7f8fa;
  border-style: none;
  padding-top: 4px;
  padding-right: 10px;
  padding-bottom: 4px;
  padding-left: 10px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-mqz2q {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 6px;
  width: auto;
  flex-grow: 0;
  justify-content: flex-end;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-cbnsx {
  font-size: 12px;
  color: #4e5969;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-7pnux {
  display: flex;
  flex-direction: row;
  justify-content: flex-start;
  align-items: center;
  width: 44px;
  height: 24px;
  min-width: 44px;
  padding-left: 4px;
  padding-right: 4px;
  background-color: #d8dce5;
  border-top-left-radius: 12px;
  border-top-right-radius: 12px;
  border-bottom-right-radius: 12px;
  border-bottom-left-radius: 12px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-1w4rg {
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

.box-div-wvyv4 {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  flex-grow: 1;
  min-height: 0px;
  overflow: auto;
  padding-top: 8px;
  padding-right: 8px;
  padding-bottom: 8px;
  padding-left: 8px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-e9vp9 {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  min-width: 0px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-fq7xn {
  display: flex;
  justify-content: center;
  align-items: center;
  width: 36px;
  height: 36px;
  min-width: 36px;
  max-width: 36px;
  background-color: transparent;
  color: #ffffff;
  font-size: 13px;
  font-weight: 600;
  border-top-left-radius: 50%;
  border-top-right-radius: 50%;
  border-bottom-right-radius: 50%;
  border-bottom-left-radius: 50%;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  object-fit: contain;
  gap: 8px;
}

.box-div-tn7ye {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex-grow: 1;
  min-width: 0px;
  /* 【视觉分层·M5】AI 回答气泡:白底 + 灰色描边（走全局令牌，随主题色联动）。
     原值 #f7f8fa 是硬编码浅灰 → 与用户气泡同色，导致"三类消息一个样"。
     现改为语义令牌 var(--bg-card)，并补四边描边把它"卡"出来。
     box-sizing: border-box 保证加边框后不额外撑宽（与原布局宽度一致，零视觉位移）。 */
  /* 【L0 兜底】AI 气泡底与四边描边加兜底色:
     背景 #FFFFFF / 描边 #E4E7ED（逐字对齐 static/theme.css 的 --bg-card / --border-color 默认值）。
     目的:theme.js 若加载失败，AI 气泡仍为白底+灰描边（不会隐身）；theme.js 加载成功后自动跟随主题。 */
  background-color: var(--bg-card, #FFFFFF);
  box-sizing: border-box;
  border-top: 1px solid var(--border-color, #E4E7ED);
  border-right: 1px solid var(--border-color, #E4E7ED);
  border-bottom: 1px solid var(--border-color, #E4E7ED);
  border-left: 1px solid var(--border-color, #E4E7ED);
  padding-top: 8px;
  padding-right: 8px;
  padding-bottom: 8px;
  padding-left: 8px;
  border-top-left-radius: 10px;
  border-top-right-radius: 10px;
  border-bottom-right-radius: 10px;
  border-bottom-left-radius: 10px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-faprc {
  font-size: 14px;
  color: #1f2329;
  line-height: 1.6;
  white-space: pre-wrap;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-d1c5j {
  display: flex;
  flex-direction: row-reverse;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  min-width: 0px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-i5aio {
  display: flex;
  justify-content: center;
  align-items: center;
  width: 36px;
  height: 36px;
  min-width: 36px;
  max-width: 36px;
  /* 【视觉分层·M6】用户消息左侧「我」头像:深蓝 var(--primary-active)（#0E42C9）。
     原值 #86909c 是中性灰 → 贴在蓝底气泡旁显得"脏"，且无主题语义。
     改为 primary 的 active 档，与蓝底同色系形成层次（浅蓝主色 → 深蓝头像），换主色自动跟随。
     【L0 兜底】加第二参数 #0E42C9（逐字对齐 theme.css 的 --primary-active 默认值）。 */
  background-color: var(--primary-active, #0E42C9);
  color: #ffffff;
  font-size: 13px;
  font-weight: 600;
  border-top-left-radius: 50%;
  border-top-right-radius: 50%;
  border-bottom-right-radius: 50%;
  border-bottom-left-radius: 50%;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-dlklc {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex-grow: 1;
  min-width: 0px;
  /* 【视觉分层·M3】用户消息气泡:蓝底（与「发送」按钮 .box-button-ery33 的 #165DFF 同源为 var(--primary)，
     后续在「系统配置 → 界面主题」改主色时，按钮与用户气泡自动同步变色）。
     原值 #f7f8fa 是硬编码浅灰 → 与 AI 气泡同色，用户消息"看不出来是谁说的"。
     【L0 兜底】加第二参数 #165DFF（逐字对齐 theme.css 的 --primary 默认值），
     保证 theme.js 加载失败时用户气泡仍为蓝底白字，不会因变量缺失而"隐身"。 */
  background-color: var(--primary, #165DFF);
  padding-top: 8px;
  padding-right: 8px;
  padding-bottom: 8px;
  padding-left: 8px;
  border-top-left-radius: 10px;
  border-top-right-radius: 10px;
  border-bottom-right-radius: 10px;
  border-bottom-left-radius: 10px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-vlxkl {
  font-size: 14px;
  /* 【视觉分层·M4】用户消息正文:白字（配合父容器 .box-div-dlklc 的蓝底，构成"蓝底白字"）。 */
  color: #ffffff;
  line-height: 1.6;
  white-space: pre-wrap;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-0fxg5 {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  background-color: #f7f8fa;
  padding-top: 10px;
  padding-right: 10px;
  padding-bottom: 10px;
  padding-left: 10px;
  border-top-left-radius: 8px;
  border-top-right-radius: 8px;
  border-bottom-right-radius: 8px;
  border-bottom-left-radius: 8px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-248pp {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 4px;
  width: 100%;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-button-7k8i5 {
  font-size: 12px;
  color: #4e5969;
  background-color: transparent;
  border-style: none;
  padding-top: 2px;
  padding-right: 6px;
  padding-bottom: 2px;
  padding-left: 6px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-span-9q2h1 {
  font-size: 12px;
  font-weight: 600;
  color: #4e5969;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-2seb1 {
  font-size: 12px;
  color: #4e5969;
  background-color: transparent;
  border-style: none;
  padding-top: 2px;
  padding-right: 6px;
  padding-bottom: 2px;
  padding-left: 6px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-m1e8x {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-mugyd {
  font-size: 12px;
  color: #86909c;
  line-height: 1.7;
  white-space: pre-wrap;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-0hvtq {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  min-width: 0px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-k0cef {
  display: flex;
  justify-content: center;
  align-items: center;
  width: 36px;
  height: 36px;
  min-width: 36px;
  max-width: 36px;
  background-color: var(--primary);
  color: #ffffff;
  font-size: 13px;
  font-weight: 600;
  border-top-left-radius: 50%;
  border-top-right-radius: 50%;
  border-bottom-right-radius: 50%;
  border-bottom-left-radius: 50%;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-fn3g5 {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex-grow: 1;
  min-width: 0px;
  background-color: #f7f8fa;
  padding-top: 8px;
  padding-right: 8px;
  padding-bottom: 8px;
  padding-left: 8px;
  border-top-left-radius: 10px;
  border-top-right-radius: 10px;
  border-bottom-right-radius: 10px;
  border-bottom-left-radius: 10px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-span-pxsik {
  font-size: 14px;
  color: #1f2329;
  line-height: 1.6;
  white-space: pre-wrap;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-b2oll {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  flex-grow: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-1qfcv {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
  width: auto;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.context-compaction-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: auto;
  margin: 0 0 8px;
  padding: 9px 12px;
  border: 1px solid #b9d3ff;
  border-radius: 6px;
  background-color: #f2f7ff;
  color: #1f3a68;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 13px;
  line-height: 1.5;
}

.context-compaction-card.is-done {
  border-color: #a7dfb4;
  background-color: #f0fbf3;
  color: #1d6b35;
}

.context-compaction-card.is-failed {
  border-color: #f0b5b5;
  background-color: #fff4f4;
  color: #8a1f1f;
}

.context-compaction-spinner {
  flex: 0 0 auto;
  width: 16px;
  height: 16px;
  margin-top: 2px;
  border: 2px solid #c5d8ff;
  border-top-color: #1668ff;
  border-radius: 50%;
  animation: context-compaction-spin 0.9s linear infinite;
}

.context-compaction-mark {
  flex: 0 0 auto;
  width: 16px;
  margin-top: 1px;
  text-align: center;
  font-weight: 700;
}

.context-compaction-body {
  flex: 1 1 auto;
  min-width: 0;
}

.context-compaction-title {
  font-weight: 600;
}

.context-compaction-detail {
  margin-top: 2px;
  color: inherit;
  opacity: 0.9;
  word-break: break-word;
}

.context-compaction-close {
  flex: 0 0 auto;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font-size: 18px;
  line-height: 1;
  padding: 0 2px;
  opacity: 0.65;
}

.context-compaction-close:hover {
  opacity: 1;
}

@keyframes context-compaction-spin {
  to { transform: rotate(360deg); }
}

.box-button-3h58p {
  font-size: 12px;
  color: #4e5969;
  background-color: #f7f8fa;
  border-style: none;
  padding-top: 4px;
  padding-right: 10px;
  padding-bottom: 4px;
  padding-left: 10px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-qit6d {
  font-size: 12px;
  color: #4e5969;
  background-color: #f7f8fa;
  border-style: none;
  padding-top: 4px;
  padding-right: 10px;
  padding-bottom: 4px;
  padding-left: 10px;
  border-top-left-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  border-bottom-left-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-stop {
  color: #c92a2a;
  background-color: #fff1f0;
}

.box-button-stop:disabled {
  color: #b8bcc4;
  background-color: #f7f8fa;
  cursor: not-allowed;
  opacity: 0.7;
}

.box-div-nkke7 {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: center;
  gap: 2px;
  width: auto;
  min-width: 0px;
  padding-top: 0px;
  padding-right: 0px;
  padding-bottom: 0px;
  padding-left: 0px;
  flex-grow: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-div-z2jyo {
  width: 3px;
  height: 6px;
  min-width: 3px;
  background-color: #d8dce5;
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-scpjn {
  width: 4px;
  height: 10px;
  min-width: 4px;
  background-color: #d8dce5;
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-7dnug {
  width: 4px;
  height: 14px;
  min-width: 4px;
  background-color: var(--primary);
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-y55zw {
  width: 5px;
  height: 18px;
  min-width: 5px;
  background-color: var(--primary);
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-e930y {
  width: 6px;
  height: 22px;
  min-width: 6px;
  background-color: var(--primary);
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-v0zkl {
  width: 5px;
  height: 18px;
  min-width: 5px;
  background-color: var(--primary);
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-5bh4j {
  width: 4px;
  height: 14px;
  min-width: 4px;
  background-color: var(--primary);
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-lynj2 {
  width: 4px;
  height: 10px;
  min-width: 4px;
  background-color: #d8dce5;
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-6wvrj {
  width: 3px;
  height: 6px;
  min-width: 3px;
  background-color: #d8dce5;
  border-top-left-radius: 2px;
  border-top-right-radius: 2px;
  border-bottom-right-radius: 2px;
  border-bottom-left-radius: 2px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
  gap: 8px;
}

.box-div-sfe42 {
  display: flex;
  flex-direction: row;
  align-items: flex-end;
  gap: 8px;
  width: auto;
  flex-grow: 0;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-textarea-6jw94 {
  flex-grow: 1;
  min-width: 0px;
  font-size: 13px;
  color: #1f2329;
  background-color: #ffffff;
  border-style: solid;
  border-color: #e5e6eb;
  border-top-width: 1px;
  border-right-width: 1px;
  border-bottom-width: 1px;
  border-left-width: 1px;
  padding-top: 8px;
  padding-right: 8px;
  padding-bottom: 8px;
  padding-left: 8px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-button-ery33 {
  font-size: 13px;
  color: #ffffff;
  /* 【视觉分层·M9】「发送」按钮底色改走全局主色令牌 var(--primary):
     原值 #165DFF 与 var(--primary) 当前同值 → 视觉零变化；
     改动意义在于让"用户气泡蓝底 .box-div-dlklc"与"发送按钮蓝底"在令牌层面真正同源
     （用户消息气泡本就是 var(--primary)），切主色时二者严格同步，主题统一一次到位。
     【L0 兜底】加第二参数 #165DFF:theme.js 未加载时按钮仍为蓝底白字（不会"消失"），
     加载成功后自动跟随主题色，两层互不干扰。 */
  background-color: var(--primary, #165DFF);
  border-style: none;
  padding-top: 8px;
  padding-right: 16px;
  padding-bottom: 8px;
  padding-left: 16px;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

/* ==================================================================
   【视觉分层·M7】三类消息一套令牌，切主色自动联动
   ------------------------------------------------------------------
   ① 用户消息  = 蓝底白字   → .box-div-dlklc (var(--primary)) + .box-span-vlxkl (#fff)
   ② AI 回答   = 白底深字+灰描边 → .box-div-tn7ye (var(--bg-card) + var(--border-color))
   ③ 系统派发  = 灰底蓝字+浅蓝描边 → 下方 .msg-sys / .msg-sys-text（仅挂 secondaryMsg 分支）

   为什么放文件末尾:同优先级(单类选择器)下"后定义胜出" ——
   ① .msg-sys 必须晚于 .box-div-tn7ye(L1646) 才能覆盖其白底/灰描边；
   ② .msg-sys-text 必须晚于 .box-span-faprc(L1665) 才能覆盖其深色正文。
   两条规则全部引用 static/theme.css 既有令牌，不新增任何硬编码色值。
   ================================================================== */
.msg-sys {
  /* 【L0 兜底】系统派发灰底 + 浅蓝描边加兜底色:
     背景 #F5F7FA / 描边 #E8F0FF（逐字对齐 theme.css 的 --bg-page / --primary-light 默认值）。
     目的:theme.js 加载失败时，系统派发仍是灰底+浅蓝描边（与用户蓝底 / AI 白底三向可辨）；
     theme.js 加载成功后自动跟随主题。 */
  background-color: var(--bg-page, #F5F7FA);
  border-top: 1px solid var(--primary-light, #E8F0FF);
  border-right: 1px solid var(--primary-light, #E8F0FF);
  border-bottom: 1px solid var(--primary-light, #E8F0FF);
  border-left: 1px solid var(--primary-light, #E8F0FF);
}
.msg-sys-text {
  /* 【L0 兜底】系统派发蓝字加兜底色 #165DFF（对齐 theme.css 的 --primary 默认值）:
     theme.js 加载失败时仍为蓝字（与灰底构成可辨的"灰底蓝字"），加载成功后自动跟随主题。 */
  color: var(--primary, #165DFF);
}

/* ===== 【附件方案②】用户消息气泡内的附件区（对齐旧页 chat_ui.html L982-993 的 DOM 与视觉口径）=====
   1) .msg-attachments —— 附件容器:块级 flex 换行，与消息正文之间留 8px 间距
   2) .msg-attach-img  —— 图片缩略图:80×80 圆角，鼠标手型（点击后 window.open 打开原图）
   3) .msg-attach-file —— 普通文件卡:半透明底圆角小卡片（📄 + 文件名 + 下载链接）
   配色说明:用户气泡本身是"主色底 + 白字"（.box-div-dlklc + .box-span-vlxkl），
   故附件卡片统一用白色半透明底 + 白字描边，与气泡融为一体（旧页为灰底深字，行为口径相同、配色按新版设计语言适配）。 */
.msg-attachments {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.msg-attach-img {
  display: block;
  width: 80px;
  height: 80px;
  object-fit: cover;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.35);
  cursor: pointer;
}
.msg-attach-img:hover {
  opacity: 0.88;
}
.msg-attach-file {
  display: flex;
  align-items: center;
  gap: 6px;
  max-width: 260px;
  padding: 6px 10px;
  border-radius: 6px;
  background-color: rgba(255, 255, 255, 0.18);
  border: 1px solid rgba(255, 255, 255, 0.35);
  font-size: 13px;
  line-height: 1.4;
}
.msg-attach-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.msg-attach-dl {
  flex-shrink: 0;
  margin-left: auto;
  color: #ffffff;
  text-decoration: underline;
}

/* 待确认徽标 + 悬停展开 + 确认完成按钮 + 归档路径（阶段二） */
.box-div-pending { padding: 0 0 6px 0; }
.pending-wrap { position: relative; display: inline-block; }
.box-button-pending { background: #fff7e6; color: #d46b08; border: 1px solid #ffd591; border-radius: 12px; padding: 4px 12px; font-size: 12px; cursor: pointer; }
.box-button-pending:hover { background: #ffe7ba; }
.pending-list { display: none; position: absolute; bottom: 100%; left: 0; min-width: 200px; margin-bottom: 4px; background: #fff; border: 1px solid #ffd591; border-radius: 8px; box-shadow: 0 4px 12px rgba(0,0,0,.12); padding: 4px; z-index: 50; }
.pending-wrap:hover .pending-list { display: block; }
.pending-item { padding: 6px 8px; font-size: 12px; color: #333; border-radius: 6px; cursor: pointer; white-space: nowrap; }
.pending-item:hover { background: #fff7e6; }
.pending-tip { padding: 4px 8px 2px; font-size: 11px; color: #999; border-top: 1px dashed #eee; margin-top: 2px; }
.box-div-taskcard { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.task-id, .task-state, .task-docstate, .task-rework, .btn-task-confirm, .btn-task-abort { white-space: nowrap; flex: 0 0 auto; }
.task-archive { flex: 1 0 100%; margin-top: 2px; font-size: 12px; color: #86909c; }
.task-docstate { margin-left: 6px; font-size: 12px; padding: 1px 6px; border-radius: 8px; }
.doc-待确认 { background: #fff7e6; color: #d46b08; }
.doc-已完成 { background: #f6ffed; color: #389e0d; }
.doc-已中止 { background: #fff1f0; color: #cf1322; }
.btn-task-confirm { margin-left: 8px; background: #52c41a; color: #fff; border: none; border-radius: 10px; padding: 2px 10px; font-size: 12px; cursor: pointer; }
.btn-task-confirm:hover { background: #389e0d; }
.task-archive { flex-basis: 100%; margin-top: 4px; font-size: 12px; color: #86909c; }

/* 待确认入口（右上角，悬停展开） */
.task-hover { position: fixed; top: 64px; right: 16px; z-index: 60; }
.task-hover-btn { background: #fff7e6; color: #d46b08; border: 1px solid #ffd591; border-radius: 14px; padding: 5px 12px; font-size: 12px; cursor: pointer; box-shadow: 0 2px 8px rgba(0,0,0,.08); }
.task-hover:hover .task-hover-btn { background: #ffe7ba; }
.task-hover-menu { display: none; position: absolute; top: 100%; right: 0; margin-top: 6px; min-width: 210px; background: #fff; border: 1px solid #ffd591; border-radius: 10px; box-shadow: 0 6px 18px rgba(0,0,0,.14); padding: 4px; }
.task-hover-menu.open { display: block; }
.task-hover-item { display: flex; justify-content: space-between; gap: 12px; padding: 7px 10px; border-radius: 6px; cursor: pointer; font-size: 12px; color: #333; }
.task-hover-item:hover { background: #fff7e6; }
.th-id { font-weight: 600; }
.th-proj { color: #999; }
.task-hover-empty { padding: 8px 10px; font-size: 12px; color: #999; }
/* 右侧抽屉 */
.task-drawer-mask { position: fixed; inset: 0; background: rgba(0,0,0,.18); z-index: 70; }
.task-drawer { position: fixed; top: 0; right: 0; width: 380px; max-width: 88vw; height: 100vh; background: #fff; z-index: 80; box-shadow: -4px 0 18px rgba(0,0,0,.12); display: flex; flex-direction: column; }
.td-head { display: flex; align-items: center; justify-content: space-between; padding: 12px 14px; border-bottom: 1px solid #eee; }
.td-close { border: none; background: transparent; font-size: 20px; line-height: 1; cursor: pointer; color: #666; }
.td-body { flex: 1; overflow-y: auto; padding: 12px 14px; }
.td-row { display: flex; gap: 10px; padding: 6px 0; font-size: 13px; color: #333; border-bottom: 1px dashed #f2f2f2; }
.td-k { flex: 0 0 64px; color: #999; }
.td-section { margin: 12px 0 4px; font-size: 13px; color: #666; font-weight: 600; }
.td-progress { margin: 0; padding-left: 18px; font-size: 12px; color: #555; line-height: 1.7; }
.td-foot { padding: 12px 14px; border-top: 1px solid #eee; display: flex; flex-direction: column; gap: 8px; }
.td-confirm { background: #52c41a; color: #fff; border: none; border-radius: 8px; padding: 8px 0; font-size: 13px; cursor: pointer; }
.td-confirm:hover { background: #389e0d; }
.td-err { color: #cf1322; font-size: 12px; word-break: break-all; }

/* 【T-276】定时任务分隔条（居中）+ 失败态 + 执行报告弹窗 */
.msg-sched-sep { display: flex; align-items: center; gap: 8px; margin: 10px 4px; font-size: 12px; color: #86909c; user-select: none; }
.msg-sched-line { flex: 1 1 auto; height: 1px; background: rgba(134, 144, 156, 0.28); }
.msg-sched-label { flex: 0 0 auto; white-space: nowrap; }
.msg-sched-clickable { cursor: pointer; }
.msg-sched-clickable:hover .msg-sched-label { color: #165dff; }
.msg-sched-fail .msg-sched-label { color: #cf1322; }
.msg-sched-fail .msg-sched-line { background: rgba(207, 19, 34, 0.3); }
.msg-sched-report { flex: 0 0 auto; color: #165dff; text-decoration: underline; white-space: nowrap; }
.msg-sched-ai { border-left: 3px solid #c9cdd4; }
.msg-sched-ai-fail { border-left-color: #cf1322; background: #fff7f6; }
.sched-report-mask { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.28); z-index: 90; display: flex; align-items: center; justify-content: center; }
.sched-report-modal { width: 760px; max-width: 92vw; max-height: 82vh; background: #fff; border-radius: 10px; box-shadow: 0 8px 28px rgba(0, 0, 0, 0.18); display: flex; flex-direction: column; overflow: hidden; }
.sched-report-head { display: flex; align-items: center; justify-content: space-between; padding: 12px 16px; border-bottom: 1px solid #eee; font-size: 14px; }
.sched-report-body { flex: 1 1 auto; overflow-y: auto; padding: 12px 16px; }
.sched-report-loading { font-size: 13px; color: #86909c; }
.sched-report-pre { margin: 0; white-space: pre-wrap; word-break: break-word; font-size: 13px; line-height: 1.6; color: #333; font-family: inherit; }
</style>
