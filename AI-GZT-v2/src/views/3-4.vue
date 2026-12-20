<!--
  页面《3》　路由:/3-4（34）
  项目:未命名项目　导出时间:2026-10-06T15:46:36.906Z
  [AI-FILL] 本文件为低代码平台生成的骨架，所有 [AI-FILL] 标记处需由 AI / 开发者补全真实逻辑。
-->
<template>
  <LayoutPageO0x2f>
  <Layout4>
  <div class="box-div-zvafx">
    <div class="box-div-y2o29">
      <div class="box-div-8j9ko">
                <div class="box-div-3mfbf">
          <h2 class="box-h2-3af74">向量环境检索检测</h2>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">运行模式</p>
          <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 12px;">
            <span :style="{ padding: '4px 12px', borderRadius: '4px', fontSize: '13px', color: '#ffffff', backgroundColor: vectorEnv.current_mode === 'full' ? '#67C23A' : '#E6A23C' }">
              {{ vectorEnv.current_mode === 'full' ? '✅ 完整模式' : '⚠️ 降级模式' }}
            </span>
            <span style="color: #606266; font-size: 14px;">Python版本: {{ vectorEnv.python_version }}</span>
          </div>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">依赖状态</p>
          <div style="display: flex; gap: 12px; flex-wrap: wrap;">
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
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">状态说明</p>
          <div style="flex: 1; min-width: 0;">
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
          </div>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">检索模型（gte-small-zh）</p>
          <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px;">
            <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 12px;">
              <button class="box-button-pv1yq" type="button" @click="checkVectorEnv" :disabled="vectorEnvLoading" style="white-space: nowrap; flex-shrink: 0;">{{ vectorEnvLoading ? '检测中…' : '重新检测' }}</button>
              <button class="box-button-pv1yq" type="button" style="white-space: nowrap; flex-shrink: 0;" :disabled="gteBusy || gteInstalled || gteDownloading" @click="handleGteDownload">{{ gteInstalled ? '已安装' : (gteDownloading ? '下载中' : '下载') }}</button>
              <span style="margin-left: auto; font-size: 13px; color: #86909c; line-height: 1.6; white-space: nowrap;">{{ gteInstalled ? '已就位（约 ' + gteSizeText + '）' : (gteDownloading ? '下载中（' + gteProgress + '%）' : '未下载（约 ' + gteSizeText + '）') }}</span>
            </div>
            <div v-if="gteDownloading" style="width: 100%; height: 6px; background: #e5e6eb; border-radius: 3px; overflow: hidden;">
              <div :style="{ width: gteProgress + '%', height: '100%', background: 'var(--primary)', transition: 'width 0.3s' }"></div>
            </div>
            <p v-if="gteMsg" :style="{ margin: '0', fontSize: '14px', color: gteErr ? '#f53f3f' : '#00b42a' }">{{ gteMsg }}</p>
          </div>
        </div>
        <h2 class="box-h2-3af74">语音识别模型</h2>
        <!-- 状态行:与同页其他卡片同构（标签 134px + 内容），避免元素过多挤压按钮 -->
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">模型状态</p>
          <p class="box-p-hqhlb">{{ asrStatusText }}</p>
        </div>
        <!-- 模型目录行:显示后端 status() 返回的真实绝对路径，word-break 允许任意字符折行防溢出 -->
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">模型目录</p>
          <p class="box-p-hqhlb" style="word-break: break-all; font-size: 12px;">{{ asrStatus.model_dir || '加载中…' }}</p>
        </div>
        <!-- 操作行:标签 + 按钮组 + 说明，与同页其他卡片同构（共 3 个元素） -->
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">模型操作</p>
          <div style="display: flex; align-items: center; gap: 12px;">
            <button class="box-button-pv1yq" style="white-space: nowrap; flex-shrink: 0;" type="button" :disabled="asrBusy" @click="handleAsrDownload">下载</button>
            <button class="box-button-pv1yq" style="white-space: nowrap; flex-shrink: 0;" type="button" :disabled="asrBusy || !asrInstalled" @click="handleAsrRemove">删除</button>
          </div>
          <p class="box-p-hqhlb">首次使用语音识别前需下载模型（约 228 MB 主模型 + 0.3 MB 词表），下载耗时较长；下载过程中请勿关闭程序，进度每秒刷新</p>
        </div>
        <!-- 组件状态行（阶段 2B-5）:三支条件渲染——
             ① dep_installed === false:红色警告，按实施方案 §8.2 定稿文案直接告诉用户跑哪个 bat；
             ② dep_installed === true :绿色就绪提示（含版本号，便于排查）；
             ③ undefined（旧后端）:两块均不渲染，保证旧包零影响，不出现空区块。 -->
        <div class="box-div-9xxtb" v-if="asrStatus.dep_installed === false">
          <p class="box-p-x6fww">组件状态</p>
          <p class="box-p-hqhlb" style="color: #f53f3f; white-space: pre-line;">语音识别组件未就绪:缺少依赖 sherpa-onnx（约 18 MB）。
请运行程序目录下的「Python和依赖安装.bat」，该脚本会自动安装语音识别所需的全部依赖。
前置条件:本机需已安装 Python 3.11（安装时勾选 Add to PATH）。
安装完成后请重启本程序。</p>
        </div>
        <div class="box-div-9xxtb" v-if="asrStatus.dep_installed === true">
          <p class="box-p-x6fww">组件状态</p>
          <p class="box-p-hqhlb" style="color: #00b42a;">语音识别组件已就绪{{ asrStatus.dep_version ? '（v' + asrStatus.dep_version + '）' : '' }}</p>
        </div>
        <!-- 执行结果行:仅在 asrMsg 非空时显示 -->
        <div class="box-div-9xxtb" v-if="asrMsg">
          <p class="box-p-x6fww">执行结果</p>
          <p class="box-p-hqhlb" :style="{ color: asrErr ? '#f53f3f' : '#00b42a' }">{{ asrMsg }}</p>
        </div>
        <h2 class="box-h2-3af74">视频读取工具组件</h2>
        <!-- 阶段 D-4（PACK-SLIM-001）:按钮对齐修复。
             用户反馈:视频读取工具的下载按钮顶在最左，与上方「语音识别模型」的下载按钮错位。
             根因:上方用「.box-div-9xxtb 两列结构」——标签列 .box-p-x6fww 固定 width:134px 且右对齐，
             内容列紧随其后，故按钮左边缘天然落在 134px + gap12px 处。
             修法:照抄同一结构（标签 + 内容两列），不手算 padding，窗口变化也不会错位。
             注:.box-p-hqhlb 原为固定 width:463px，此处覆盖为 flex:1 / min-width:0，窄窗下自动压缩防溢出。
             保留:三态按钮（下载/下载中/已安装）、纯文字、双保护轮询、ffmpeg 次行文字（D-2 拍板保留）。
             进度条位置:独立成行、与按钮组左对齐（缩进=标签列），不挤占按钮行、窄窗不撑破。 -->
        <template v-for="t in toolCards" :key="t.name">
          <!-- 第 1 行:工具名称（ffmpeg 作为次要文字跟在主名称右侧，不换行） -->
          <div class="box-div-9xxtb">
            <p class="box-p-x6fww">工具名称</p>
            <p class="box-p-hqhlb" style="width: auto; flex: 1; min-width: 0;">
              <span style="font-size: 14px; color: #4e5969; white-space: nowrap;">{{ t.label }}</span>
              <span style="font-size: 12px; color: #9298a0; margin-left: 8px; white-space: nowrap;">{{ t.name }}</span>
            </p>
          </div>
          <!-- 阶段 G（PACK-SLIM-001）:常驻说明行。
               目的:源站 gyan.dev 在国外，下载确实慢，提前告知可减少「是不是卡死了」的误判。
               要求:常驻可见（非弹窗、非 4 秒消失），未下载/下载中/已就位三态都显示；
                    标签列留空以保持与上方各行左对齐，按钮仍是纯文字不改。 -->
          <div v-if="t.name === 'ffmpeg'" class="box-div-9xxtb" style="margin-bottom: 8px;">
            <p class="box-p-x6fww"></p>
            <p class="box-p-hqhlb" style="width: auto; flex: 1; min-width: 0; font-size: 12px; color: #9298a0; line-height: 1.6;">
              该组件国内无镜像，源站在国外，下载较慢（约 110 MB），请耐心等候；下载期间可正常使用其它功能。
            </p>
          </div>
          <!-- 第 2 行:工具状态 -->
          <div class="box-div-9xxtb">
            <p class="box-p-x6fww">工具状态</p>
            <p class="box-p-hqhlb" style="width: auto; flex: 1; min-width: 0;">{{ t.message }}（约 {{ t.sizeText }}）</p>
          </div>
          <!-- 第 3 行:工具操作 —— 标签列 134px 后即按钮，左边缘与上方「模型操作」的下载按钮垂直重合 -->
          <div class="box-div-9xxtb" style="margin-bottom: 8px;">
            <p class="box-p-x6fww">工具操作</p>
            <div style="display: flex; align-items: center; gap: 12px;">
              <button
                class="box-button-pv1yq"
                style="white-space: nowrap; flex-shrink: 0; padding: 6px 16px; min-width: 84px;"
                type="button"
                :disabled="toolBusy[t.name] || t.installed || t.downloading"
                @click="handleToolDownload(t.name)"
              >{{ t.installed ? '已安装' : (t.downloading ? '下载中' : '下载') }}</button>
              <span v-if="t.downloading" style="font-size: 14px; color: #9298a0;">{{ t.progress }}%</span>
            </div>
          </div>
          <!-- 第 4 行:进度条（仅下载中显示，与按钮组左对齐） -->
          <div v-if="t.downloading" class="box-div-9xxtb" style="margin-bottom: 8px;">
            <p class="box-p-x6fww"></p>
            <div style="flex: 1; min-width: 0; height: 6px; background: #e5e6eb; border-radius: 3px; overflow: hidden;">
              <div :style="{ width: t.progress + '%', height: '100%', background: 'var(--primary)', transition: 'width 0.3s' }"></div>
            </div>
          </div>
        </template>
        <!-- 组件操作结果:仅在 toolMsg 非空时显示，4 秒自动消失 -->
        <div class="box-div-9xxtb" v-if="toolMsg">
          <p class="box-p-x6fww">组件提示</p>
          <p class="box-p-hqhlb" :style="{ color: toolErr ? '#f53f3f' : '#00b42a' }">{{ toolMsg }}</p>
        </div>

        <!-- ==================== 工具输出配置（10 字段:截断阈值/超时/落盘） ==================== -->
        <div style="display: flex; align-items: center; gap: 12px; margin-top: 8px; flex-wrap: wrap;">
          <h2 class="box-h2-3af74" style="margin: 0;">工具输出配置</h2>
          <button class="box-button-pv1yq" type="button" :disabled="toolOutputSaving || !toolOutputLoaded" @click="saveToolOutputConfig">{{ toolOutputSaving ? '保存中…' : '保存配置' }}</button>
          <span v-if="!toolOutputLoaded && !toolOutputLoading" style="font-size: 12px; color: #f53f3f;">配置加载失败，禁止保存</span>
          <span v-if="toolOutputMsg" :style="{ fontSize: '13px', color: toolOutputErr ? '#f53f3f' : '#00b42a' }">{{ toolOutputMsg }}</span>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">输出截断</p>
          <label style="display: flex; align-items: center; gap: 6px; font-size: 14px; color: #4e5969;">
            <input type="checkbox" v-model="toolOutputCfg.truncate_enabled" /> 启用截断（关闭后输出全文进历史，历史会膨胀）
          </label>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">通用触发阈值</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.trigger_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">通用头保留</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.head_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">通用尾保留</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.tail_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">日志类触发阈值</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.log_trigger_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">日志类头保留</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.log_head_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">日志类尾保留</p>
          <input type="number" min="0" v-model.number="toolOutputCfg.log_tail_chars" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">命令超时(秒)</p>
          <input type="number" min="1" v-model.number="toolOutputCfg.exec_cmd_timeout" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">落盘保留个数</p>
          <input type="number" min="1" v-model.number="toolOutputCfg.max_saved_files" />
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">完整结果落盘</p>
          <label style="display: flex; align-items: center; gap: 6px; font-size: 14px; color: #4e5969;">
            <input type="checkbox" v-model="toolOutputCfg.save_to_disk" /> 开启（关闭后截断内容无法取回）
          </label>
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

// ==================== 语音识别模型管理（AUDIO-READ-001 阶段 3B） ====================
// 后端接口 POST /api/asr/model，action = status（查状态）/ download（下载）/ remove（删除）
// 注意:download 是 228MB 级重活（主模型 228MB + 词表 0.3MB；VAD 已随包内置不下载），
// 后端虽已 asyncio.to_thread 丢线程池，但 HTTP 请求仍会一直挂到下载结束才返回
// → 前端「点了就发、不等待」，进度靠每秒轮询 status 的 downloading / part_mb / progress_percent 取得（不引 SSE）。
interface AsrStatus {
  ok?: boolean
  installed?: boolean
  /** 模型目录真实绝对路径（后端 asr_manager.status() 返回，安装版=<EXE目录>\models\asr\sensevoice-small，源码版=<项目根>\models\asr\sensevoice-small） */
  model_dir?: string
  size_mb?: number
  expected_mb?: number
  part_mb?: number
  /** 阶段 2B-2 补丁:后端汇总「全部 .part」后的下载态与进度（旧后端无这些字段时按 part_mb 兜底） */
  downloading?: boolean
  downloaded_bytes?: number
  total_bytes?: number
  progress_percent?: number
  /** 阶段 2B-5:语音识别依赖（sherpa-onnx）是否可用；旧后端无此字段（undefined）时整块不渲染，跨版本零影响 */
  dep_installed?: boolean
  /** 阶段 2B-5:依赖版本号（如 2.0.1），仅 dep_installed 为 true 时有值 */
  dep_version?: string
  vad_installed?: boolean
  version?: string
  sha256_ok?: boolean | null
  message?: string
}

const asrStatus = ref<AsrStatus>({})
const asrStatusText = ref('未下载')
const asrInstalled = ref(false)
const asrBusy = ref(false)
const asrMsg = ref('')
const asrErr = ref(false)
let asrMsgTimer: ReturnType<typeof setTimeout> | null = null
let asrPollTimer: ReturnType<typeof setInterval> | null = null

// ==================== 轮询保护（阶段 2B-3 补丁） ====================
// 背景（审查确认的真实因果链）:下载失败时后端保留 .part 供续传 → status().downloading 一直为 true
// → 前端每秒轮询永不停止 → UI 永远显示「下载中」，用户无法感知失败，重开页面仍然如此。
// 以下两道保护专门拦截该场景，任意一道触发即停止轮询并给用户明确可操作提示。
/** 轮询次数上限（1 秒/次，36000 次 ≈ 10 小时）
 *  阶段 G 修正:该值**仅用于防止僵尸轮询**，不是业务超时；
 *  一旦超限只做「降频」（1 秒 → 5 秒）绝不停表——停表会让长时间下载冻结在旧进度（阶段 G 实测根因）。 */
const ASR_POLL_MAX_TIMES = 36000
/** 连续停滞次数阈值（downloaded_bytes 连续 N 次无增长视为进度停滞，1 秒/次 = 30 秒）
 *  阶段 G 修正:阈值由 5 放大到 30，且触发后只提示不停表。 */
const ASR_STALL_MAX_TIMES = 30
/** 是否已进入降频模式（超限后置 true；新一轮下载开始时复位） */
let asrPollingSlowed = false
/** 是否已就本轮停滞提示过（避免每 30 秒重复刷同一条提示；进度恢复或新一轮下载时复位） */
let asrStallNotified = false
/** 当前轮询累计次数（每次点下载/页面重新挂载时清零） */
let asrPollCount = 0
/** 上一次 downloaded_bytes 快照（-1 表示尚未建立基线，首次轮询不计入停滞） */
let asrLastDownloadedBytes = -1
/** 连续无增长次数计数 */
let asrStallCount = 0

/** 显示模型管理结果提示；同一时刻只保留最新一条，4 秒自动消失 */
function showAsrMsg(text: string, isErr: boolean) {
  asrMsg.value = text
  asrErr.value = isErr
  if (asrMsgTimer) clearTimeout(asrMsgTimer)
  asrMsgTimer = setTimeout(() => { asrMsg.value = '' }, 4000)
}

/** 依据后端 status 结果刷新状态文字:未下载 / 已下载（X MB）/ 下载中（已下 X MB） */
function applyAsrStatus(s: AsrStatus) {
  asrStatus.value = s || {}
  asrInstalled.value = !!s.installed
  if (s.installed) {
    asrStatusText.value = `已下载（${Number(s.size_mb || 0)} MB）`
  } else if (Number(s.part_mb || 0) > 0) {
    asrStatusText.value = `下载中（已下 ${Number(s.part_mb || 0)} MB）`
  } else {
    asrStatusText.value = '未下载'
  }
}

/** 查询一次模型状态；下载中则维持轮询，否则停表 */
async function loadAsrStatus() {
  try {
    const data = await post<AsrStatus>('/api/asr/model', { action: 'status' })
    applyAsrStatus(data || {})
    // 阶段 2B-2 补丁:优先用后端 downloading 字段（任一 .part 存在即 true，含 tokens 阶段），
    // 旧后端无该字段时回退到 part_mb>0，保证跨版本兼容，避免「主模型刚落盘、tokens 还在下」被误判为没在下载而停轮询。
    const downloading = !asrInstalled.value
      && (asrStatus.value.downloading === true || Number(asrStatus.value.part_mb || 0) > 0)
    if (downloading) {
      if (!asrPollTimer) startAsrPolling()
    } else {
      stopAsrPolling()
    }
  } catch (e) {
    console.error('查询语音识别模型状态失败:', e)
    stopAsrPolling()
  }
}

/** 启动轮询（不用 SSE，避免长连接复杂度）
 *  阶段 G 修正:基础间隔 1 秒；超限后降频为 5 秒，但**绝不停表**。 */
function startAsrPolling() {
  if (asrPollTimer) clearInterval(asrPollTimer)
  const intervalMs = asrPollingSlowed ? 5000 : 1000
  asrPollTimer = setInterval(runAsrPollTick, intervalMs)
}

/** 单次 ASR 轮询任务（阶段 G:超限降频、停滞只提示不停表） */
async function runAsrPollTick() {
    // 保护 1:轮询次数上限——仅防僵尸轮询，超限只降频不停表
    asrPollCount += 1
    if (asrPollCount > ASR_POLL_MAX_TIMES && !asrPollingSlowed) {
      asrPollingSlowed = true
      startAsrPolling() // 重建定时器:1 秒 → 5 秒
      showAsrMsg('下载仍在进行，页面已降低刷新频率（不会中断下载）', false)
    }
    await loadAsrStatus()
    // 保护 2:进度停滞检测（仅在仍处下载态时生效）
    const stillDownloading = !asrInstalled.value
      && (asrStatus.value.downloading === true || Number(asrStatus.value.part_mb || 0) > 0)
    if (!stillDownloading) {
      // 已不在下载态（完成/失败/删除）:重置停滞计数，避免下次误判
      asrStallCount = 0
      asrLastDownloadedBytes = -1
      return
    }
    const curBytes = Number(asrStatus.value.downloaded_bytes || 0)
    if (asrLastDownloadedBytes >= 0 && curBytes <= asrLastDownloadedBytes) {
      asrStallCount += 1
    } else {
      // 进度恢复:重置停滞计数与「已提示」标记，下次真停滞时能再次提醒
      asrStallCount = 0
      asrStallNotified = false
    }
    asrLastDownloadedBytes = curBytes
    // 阶段 G 修正:停滞只提示不停表（轮询继续跑，后台下载完成时仍能自动翻成「已下载」）
    if (asrStallCount >= ASR_STALL_MAX_TIMES && !asrStallNotified) {
      asrStallNotified = true
      showAsrMsg('下载较慢或已中断（进度 30 秒未变化）；文件会继续保留，可稍后刷新查看', true)
    }
}

/** 停止轮询（下载完成 / 页面卸载 / 查询异常时调用） */
function stopAsrPolling() {
  if (asrPollTimer) {
    clearInterval(asrPollTimer)
    asrPollTimer = null
  }
}

/** 下载模型:必须先二次确认（防误触真下 228MB），点击后立即开始轮询进度 */
async function handleAsrDownload() {
  if (asrInstalled.value) {
    showAsrMsg('模型已下载，无需重复下载', true)
    return
  }
  if (asrBusy.value) return
  const okConfirm = window.confirm('即将下载语音识别模型（约 228 MB 主模型 + 0.3 MB 词表），下载耗时较长并占用带宽，确认继续？')
  if (!okConfirm) return
  asrBusy.value = true
  showAsrMsg('已开始下载，请等待…', false)
  // 阶段 2B-3 补丁:用户重新点下载 = 重新开始计时，重置两道轮询保护计数器
  // 阶段 G:同时复位「降频模式」与「已提示」标记，保证新一轮下载从 1 秒间隔全速刷新
  asrPollCount = 0
  asrStallCount = 0
  asrLastDownloadedBytes = -1
  asrPollingSlowed = false
  asrStallNotified = false
  startAsrPolling()
  try {
    // 不 await 下载完成:该请求会一直挂到下载结束（可能几十分钟），只要求它跑起来即可。
    // 超时给到 24 小时，避免前端 AbortController 提前中断请求（后端下载仍会继续，仅是前端断开）。
    post('/api/asr/model', { action: 'download' }, 86400000)
      .then(() => {
        // 下载请求正常返回 = 后端下载流程已结束（无论成功还是失败都会返回）:
        // 必须在这里复位 asrBusy，否则 asrBusy 永远为 true → 下载/删除按钮永久禁用，只能刷新页面才能恢复。
        asrBusy.value = false
        loadAsrStatus()
      })
      .catch((e) => {
        const msg = e instanceof Error ? e.message : String(e)
        showAsrMsg(`下载失败:${msg}`, true)
        asrBusy.value = false
        loadAsrStatus()
      })
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e)
    showAsrMsg(`下载请求失败:${msg}`, true)
    asrBusy.value = false
    stopAsrPolling()
  }
}

/** 删除模型:同样二次确认，删除后刷新状态 */
async function handleAsrRemove() {
  if (asrBusy.value) return
  const okConfirm = window.confirm('确认删除已下载的语音识别模型？删除后需重新下载才能使用语音识别。')
  if (!okConfirm) return
  asrBusy.value = true
  try {
    const data = await post<Record<string, any>>('/api/asr/model', { action: 'remove' })
    showAsrMsg(String(data?.message || '已删除'), false)
    await loadAsrStatus()
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e)
    showAsrMsg(`删除失败:${msg}`, true)
    await loadAsrStatus()
  } finally {
    asrBusy.value = false
  }
}

// ==================== 按需下载组件（PACK-SLIM-001 阶段 D） ====================
// 后端接口:GET /api/tools/status（批量查询） / POST /api/tools/download（触发下载）
// 字段完全复刻 asr_manager.status()（installed / expected_size / downloaded_bytes /
// total_bytes / progress_percent / downloading / message），故直接复用本页已有的
// 「页内状态文字 + 定时轮询 + 卸载清定时器」模式，不引入新组件、不写裸 fetch。
interface ToolStatus {
  name?: string
  mode?: string
  installed?: boolean
  target_dir?: string
  files?: string[]
  expected_size?: number
  downloaded_bytes?: number
  total_bytes?: number
  progress_percent?: number
  downloading?: boolean
  message?: string
}

/** 工具 key → 中文展示名（后端 key 为英文；未登记的 key 原样显示，后端加工具时前端零改动） */
const TOOL_LABELS: Record<string, string> = {
  // 阶段 D-3:名称缩短为「视频读取工具」，ffmpeg 降为卡片内次要文字
  // （原「视频读取工具（ffmpeg）」在卡片宽度下会被挤成两行参差）
  'ffmpeg': '视频读取工具',
  'gte-small-zh': '记忆检索模型（gte-small-zh）',
}

/**
 * 阶段 D-2:本页只渲染/轮询这些工具。
 * gte-small-zh 下载卡已迁移到记忆召回页（1-4.vue），此处只留 ffmpeg；
 * 按工具名过滤可避免本页为无关工具白耗请求（两页各自只查自己关心的工具）。
 */
const TOOLS_ON_THIS_PAGE: readonly string[] = ['ffmpeg']

interface ToolCard {
  name: string
  label: string
  installed: boolean
  downloading: boolean
  progress: number
  /** 已下载字节（后端 downloaded_bytes 原值，供停滞检测精确比较，百分比精度不够） */
  downloadedBytes: number
  sizeText: string
  message: string
}

const toolCards = ref<ToolCard[]>([])
/** 各工具「本次点击是否已发出」（按钮防连点，与后端 downloading 是两个维度） */
const toolBusy = ref<Record<string, boolean>>({})
const toolMsg = ref('')
const toolErr = ref(false)
let toolMsgTimer: ReturnType<typeof setTimeout> | null = null
let toolPollTimer: ReturnType<typeof setInterval> | null = null

// ==================== 工具轮询双保护（与同页 ASR 轮询对称） ====================
// 背景:后端下载失败时会保留 .part 供续传 → status().downloading 一直为 true
// → 前端每 2 秒轮询永不停止 → UI 永远显示「下载中」，用户无法感知失败，重开页面仍然如此。
// 以下两道保护专门拦截该场景，任意一道触发即停止轮询并给用户明确可操作提示。
/** 轮询次数上限（2 秒/次，7200 次 ≈ 4 小时）
 *  阶段 G 修正:该值**仅用于防止僵尸轮询**，不是业务超时；
 *  超限只做「降频」（2 秒 → 10 秒）绝不停表——停表会让长时间下载冻结在旧进度（阶段 G 实测根因）。 */
const TOOLS_POLL_MAX_TIMES = 7200
/** 连续停滞次数阈值（已下载字节连续 N 次无增长视为进度停滞，2 秒/次 = 60 秒）
 *  阶段 G 修正:阈值由 5 放大到 30，且触发后只提示不停表。 */
const TOOLS_STALL_MAX_TIMES = 30
/** 是否已进入降频模式（超限后置 true；新一轮下载开始时复位） */
let toolsPollingSlowed = false
/** 是否已就本轮停滞提示过（避免每 60 秒重复刷同一条提示；进度恢复或新一轮下载时复位） */
let toolsStallNotified = false
/** 当前轮询累计次数（每次点下载/页面重新挂载时清零） */
let toolsPollCount = 0
/** 上一次已下载字节总和快照（-1 表示尚未建立基线，首次轮询不计入停滞） */
let toolsLastDownloadedBytes = -1
/** 连续无增长次数计数 */
let toolsStallCount = 0

/** 字节转人类可读（GB / MB，1 位小数）；0 或空返回「未知大小」 */
function humanSize(bytes?: number): string {
  const n = Number(bytes || 0)
  if (n <= 0) return '未知大小'
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** 显示组件操作提示；同一时刻只保留最新一条，4 秒自动消失 */
function showToolMsg(text: string, isErr: boolean) {
  toolMsg.value = text
  toolErr.value = isErr
  if (toolMsgTimer) clearTimeout(toolMsgTimer)
  toolMsgTimer = setTimeout(() => { toolMsg.value = '' }, 4000)
}

/** 用后端返回的工具数组重建卡片（未知 key 也照常渲染，不静默丢弃） */
function applyToolsStatus(list: ToolStatus[]) {
  // 阶段 D-2:先按本页白名单过滤（只留 ffmpeg），再映射为卡片；
  // 后端即使返回全部工具，本页也不会渲染/轮询 gte-small-zh。
  const mine = (list || []).filter((s) => TOOLS_ON_THIS_PAGE.includes(String(s.name || '')))
  toolCards.value = mine.map((s) => {
    const name = String(s.name || '')
    return {
      name,
      label: TOOL_LABELS[name] || name,
      installed: !!s.installed,
      downloading: !!s.downloading,
      progress: Number(s.progress_percent || 0),
      downloadedBytes: Number(s.downloaded_bytes || 0),
      sizeText: humanSize(s.expected_size),
      message: String(s.message || ''),
    }
  })
}

/** 查询一次全部工具状态；任一项仍在下载则维持轮询，否则停表 */
async function loadToolsStatus() {
  try {
    const data = await get<{ tools?: ToolStatus[] }>('/api/tools/status')
    applyToolsStatus((data && data.tools) || [])
    const stillDownloading = toolCards.value.some((c) => !c.installed && c.downloading)
    if (stillDownloading) {
      if (!toolPollTimer) startToolsPolling()
    } else {
      // 已不在下载态（完成/失败）:重置停滞基线，避免下次误判
      stopToolsPolling()
      toolsStallCount = 0
      toolsLastDownloadedBytes = -1
    }
  } catch (e) {
    console.error('查询组件状态失败:', e)
    stopToolsPolling()
  }
}

/** 启动工具轮询（下载耗时较长，基础间隔 2 秒，避免无谓请求）
 *  阶段 G 修正:超限后降频为 10 秒，但**绝不停表**（停表会让长时间下载冻结在旧进度）。 */
function startToolsPolling() {
  if (toolPollTimer) clearInterval(toolPollTimer)
  const intervalMs = toolsPollingSlowed ? 10000 : 2000
  toolPollTimer = setInterval(runToolsPollTick, intervalMs)
}

/** 单次工具轮询任务（阶段 G:超限降频、停滞只提示不停表） */
async function runToolsPollTick() {
    // 保护 1:轮询次数上限——仅防僵尸轮询，超限只降频不停表
    toolsPollCount += 1
    if (toolsPollCount > TOOLS_POLL_MAX_TIMES && !toolsPollingSlowed) {
      toolsPollingSlowed = true
      startToolsPolling() // 重建定时器:2 秒 → 10 秒
      showToolMsg('下载仍在进行，页面已降低刷新频率（不会中断下载）', false)
    }
    await loadToolsStatus()
    // 保护 2:进度停滞检测（仅在仍处下载态时生效）
    const stillDownloading = toolCards.value.some((c) => !c.installed && c.downloading)
    if (!stillDownloading) {
      // 已不在下载态（完成/失败）:重置停滞计数，避免下次误判
      toolsStallCount = 0
      toolsLastDownloadedBytes = -1
      return
    }
    const curBytes = toolCards.value.reduce((sum, c) => sum + Number(c.downloadedBytes || 0), 0)
    if (toolsLastDownloadedBytes >= 0 && curBytes <= toolsLastDownloadedBytes) {
      toolsStallCount += 1
    } else {
      // 进度恢复:重置停滞计数与「已提示」标记，下次真停滞时能再次提醒
      toolsStallCount = 0
      toolsStallNotified = false
    }
    toolsLastDownloadedBytes = curBytes
    // 阶段 G 修正:停滞只提示不停表（轮询继续跑，后台下载完成时仍能自动翻成「已安装」）
    if (toolsStallCount >= TOOLS_STALL_MAX_TIMES && !toolsStallNotified) {
      toolsStallNotified = true
      showToolMsg('下载较慢或已中断（进度 60 秒未变化）；文件会继续保留，可稍后刷新查看', true)
    }
}

/** 停止轮询（全部就位 / 页面卸载 / 查询异常时调用） */
function stopToolsPolling() {
  if (toolPollTimer) {
    clearInterval(toolPollTimer)
    toolPollTimer = null
  }
}

/** 触发某个工具下载:后端立即返回「已开始」态，真实进度靠轮询刷新 */
async function handleToolDownload(name: string) {
  const card = toolCards.value.find((c) => c.name === name)
  if (!card) return
  if (card.installed) {
    showToolMsg(`${card.label}已安装，无需重复下载`, true)
    return
  }
  if (toolBusy.value[name] || card.downloading) return
  toolBusy.value[name] = true
  try {
    const started = await post<ToolStatus>('/api/tools/download', { name })
    showToolMsg(`${card.label}:已开始下载，请等待…`, false)
    // 用首帧返回的「已开始」态立刻刷新卡片，避免用户看到「未下载」以为点了没反应
    if (started) {
      toolCards.value = toolCards.value.map((c) =>
        c.name === name
          ? {
              ...c,
              downloading: !!started.downloading,
              progress: Number(started.progress_percent || 0),
              message: String(started.message || c.message),
            }
          : c,
      )
    }
    // 新一轮下载:清零轮询计数与停滞基线，避免上一轮残留计数立即触发保护
    // 阶段 G:同时复位「降频模式」与「已提示」标记，保证新一轮下载从 2 秒间隔全速刷新
    toolsPollCount = 0
    toolsStallCount = 0
    toolsLastDownloadedBytes = -1
    toolsPollingSlowed = false
    toolsStallNotified = false
    startToolsPolling()
  } catch (e) {
    // 非 2xx（如 400 未知工具 / locked）由 request.ts 抛错，必须明确提示，不许静默
    const msg = e instanceof Error ? e.message : String(e)
    showToolMsg(`下载失败:${msg}`, true)
  } finally {
    toolBusy.value[name] = false
  }
}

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
interface GteToolStatus {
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
    const data = await get<{ tools?: GteToolStatus[] }>('/api/tools/status')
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



// ==================== 工具输出配置（10 字段，对应后端 config.json 的 tool_output） ====================
// 加载:GET /api/config/get 取整份 config（保留 media_* 等界面不展示的键）；
// 保存:POST /api/config/set 提交整份 config（仅覆盖 tool_output 的这 10 个键，其余原样带回，
//       因为后端 set 是浅合并 old_config.update(request.config)，只发 tool_output 会冲掉其它子键）。
interface ToolOutputCfg {
  truncate_enabled: boolean
  trigger_chars: number
  head_chars: number
  tail_chars: number
  log_trigger_chars: number
  log_head_chars: number
  log_tail_chars: number
  exec_cmd_timeout: number
  max_saved_files: number
  save_to_disk: boolean
}

// 默认值与后端 _default_config() 的 tool_output 对齐（前端不再另写一套 24000/200）
const TOOL_OUTPUT_DEFAULTS: ToolOutputCfg = {
  truncate_enabled: true,
  trigger_chars: 100000,
  head_chars: 54000,
  tail_chars: 20000,
  log_trigger_chars: 15000,
  log_head_chars: 8000,
  log_tail_chars: 3000,
  exec_cmd_timeout: 60,
  max_saved_files: 50,
  save_to_disk: true,
}

const toolOutputCfg = ref<ToolOutputCfg>({ ...TOOL_OUTPUT_DEFAULTS })
/** 整份 config（GET 原样保存，提交时合并回去） */
const fullConfig = ref<Record<string, any> | null>(null)
/** 是否成功加载过配置；为 false 时禁止保存，避免用默认值覆盖用户真实配置 */
const toolOutputLoaded = ref(false)
const toolOutputLoading = ref(false)
const toolOutputSaving = ref(false)
const toolOutputMsg = ref('')
const toolOutputErr = ref(false)

function showToolOutputMsg(text: string, isErr: boolean) {
  toolOutputMsg.value = text
  toolOutputErr.value = isErr
}

async function loadToolOutputConfig() {
  toolOutputLoading.value = true
  try {
    const data = await get<Record<string, any>>('/api/config/get')
    if (!data || typeof data !== 'object') throw new Error('配置返回为空')
    fullConfig.value = data
    const to = (data.tool_output || {}) as Record<string, any>
    const merged: Record<string, any> = { ...TOOL_OUTPUT_DEFAULTS }
    Object.keys(TOOL_OUTPUT_DEFAULTS).forEach((k) => {
      if (to[k] !== undefined && to[k] !== null) merged[k] = to[k]
    })
    toolOutputCfg.value = merged as ToolOutputCfg
    toolOutputLoaded.value = true
  } catch (e) {
    toolOutputLoaded.value = false
    const msg = e instanceof Error ? e.message : String(e)
    showToolOutputMsg(`加载工具输出配置失败:${msg}`, true)
  } finally {
    toolOutputLoading.value = false
  }
}

async function saveToolOutputConfig() {
  if (!toolOutputLoaded.value || !fullConfig.value) {
    showToolOutputMsg('配置未加载成功，禁止保存（请刷新重试）', true)
    return
  }
  toolOutputSaving.value = true
  try {
    const nextCfg = {
      ...(fullConfig.value.tool_output || {}),
      ...toolOutputCfg.value,
    }
    const payload = { ...fullConfig.value, tool_output: nextCfg }
    await post('/api/config/set', { config: payload })
    fullConfig.value = payload
    showToolOutputMsg('工具输出配置已保存，即时生效', false)
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e)
    showToolOutputMsg(`保存失败:${msg}`, true)
  } finally {
    toolOutputSaving.value = false
  }
}
onMounted(() => {
  // 页面加载时先查一次模型状态，把卡片初始化成真实状态（未下载 / 已下载 / 下载中）
  loadAsrStatus()
  // 阶段 D:按需下载组件同样在挂载时拉一次，避免首屏出现空卡片
  loadToolsStatus()
  checkVectorEnv()
  loadGteStatus()
// 工具输出配置（10 字段）
loadToolOutputConfig()
})

onUnmounted(() => {
  // 离开页面必须清掉定时器，避免后台继续轮询造成无谓请求
  stopAsrPolling()
  stopToolsPolling()
  stopGtePolling()
  if (gteMsgTimer) clearTimeout(gteMsgTimer)
  if (asrMsgTimer) clearTimeout(asrMsgTimer)
  if (toolMsgTimer) clearTimeout(toolMsgTimer)
})
</script>

<style scoped>
.box-div-zvafx {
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

.box-div-y2o29 {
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

.box-div-8j9ko {
  display: flex;
  flex-direction: column;
  gap: 12px;
  /* 阶段 D-3（PACK-SLIM-001）:修复页面底部内容被切。
     原照抄参考页的 height:320px 是死高，会把内容锁进 320px 内滚区（视觉上「底部被切」）；
     现改为随视口填满的自适应滚动区:flex-grow:1 撑满剩余高度 + min-height:0 允许压缩 + overflow:auto 内部滚动。
     卡片白底+阴影+内边距保持不变。 */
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

.box-div-lfnhv {
  display: flex;
  flex-direction: row;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  justify-content: space-between;
  /* 标题栏跟随滚动，严格对齐参考页 3.vue:
     参考页 .box-div-clw05（L565）无 position:sticky，标题与「保存配置」按钮
     均位于滚动区 .box-div-09npd 内部，随内容一起滚动。
     本轮撤销先前的吸顶（sticky）加固，避免标题压住下方内容造成穿模。
     背景色保留（无害），供标题行遮挡滚动内容时使用。*/
  background-color: #ffffff;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

.box-h2-3af74 {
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

.box-button-pv1yq {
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

.box-div-n3xpg {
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

.box-p-ylqpr {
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

.box-div-q2dx2 {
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

.box-div-7rfq7 {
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

.box-p-11gcg {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 463px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-013ky {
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

.box-p-1lu9i {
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

.box-input-eygjy {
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

.box-p-b3dih {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 362px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-ix909 {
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

.box-p-hqfrg {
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

.box-input-w9964 {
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

.box-p-jcv0m {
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

.box-input-c2bcj {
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

.box-div-kei8g {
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

.box-p-s0kyv {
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

.box-div-bri10 {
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

.box-div-j1t3q {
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

.box-p-21e60 {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 463px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-f1zer {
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

.box-p-1zhpo {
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

.box-input-fnym2 {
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

.box-p-yl27h {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 362px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-b9jeb {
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

.box-p-n6tdd {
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

.box-input-2jcdw {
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

.box-p-1022p {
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

.box-input-g5upg {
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

.box-div-3ruz2 {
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

.box-p-qz871 {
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

.box-div-93amg {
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

.box-div-x4bug {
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

.box-p-hqhlb {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 463px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-8q9i7 {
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

.box-p-957mn {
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

.box-input-bc5fl {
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

.box-p-lxai1 {
  font-size: 12px;
  color: #9298a0;
  line-height: 1.6;
  margin-top: 0;
  margin-bottom: 0;
  width: 463px;
  display: flex;
  justify-content: flex-start;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  gap: 8px;
}

.box-div-9xxtb {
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

.box-p-x6fww {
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

.box-input-kth0x {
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

.box-p-4nldz {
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

.box-input-qqtss {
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

/* 工具输出配置区块输入框：规格对齐本页既有输入控件 .box-input-kth0x（宽146/高32/圆角4/边框#c9cdd4/内边距6） */
.box-div-9xxtb input[type="number"] {
  width: 146px;
  height: 32px;
  padding: 6px;
  font-size: 14px;
  color: #1f2329;
  background-color: #ffffff;
  border: 1px solid #c9cdd4;
  border-radius: 4px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
}
</style>
