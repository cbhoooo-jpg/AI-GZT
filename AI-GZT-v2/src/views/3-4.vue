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
        <div class="box-div-lfnhv">
          <h2 class="box-h2-3af74">工具输出与任务防中断</h2>
          <!-- 保存结果页内提示（非阻塞，替代 alert；成功绿/失败红，2 秒自动消失） -->
          <div style="display: flex; align-items: center; gap: 12px;">
            <p v-if="saveMsg" class="box-p-savemsg" :style="{ color: saveErr ? '#f53f3f' : '#00b42a' }">{{ saveMsg }}</p>
            <button class="box-button-pv1yq" type="submit" @click="saveConfig">保存配置</button>
          </div>
        </div>
        <div class="box-div-n3xpg">
          <p class="box-p-ylqpr">入口超长截断</p>
          <div
            class="box-div-q2dx2"
            @click="config.tool_output.truncate_enabled = !config.tool_output.truncate_enabled"
            :style="{ justifyContent: config.tool_output.truncate_enabled ? 'flex-end' : 'flex-start', backgroundColor: config.tool_output.truncate_enabled ? 'var(--primary)' : '#c9cdd4' }"
          >
            <div class="box-div-7rfq7"></div>
          </div>
          <p class="box-p-11gcg">单条工具输出超过触发阈值时，按整行保留头部+尾部、中间部分落盘并替换为指针</p>
        </div>
        <div class="box-div-013ky">
          <p class="box-p-1lu9i">截断触发阈值</p>
          <input class="box-input-eygjy" type="text" placeholder="请输入内容" v-model.number="config.tool_output.trigger_chars" />
          <p class="box-p-b3dih">单条输出字符数超过该值才触发头尾截断，默认120000</p>
        </div>
        <div class="box-div-ix909">
          <p class="box-p-hqfrg">头部保留字符</p>
          <input class="box-input-w9964" type="text" placeholder="请输入内容" v-model.number="config.tool_output.head_chars" />
          <p class="box-p-jcv0m">尾部保留字符</p>
          <input class="box-input-c2bcj" type="text" placeholder="请输入内容" v-model.number="config.tool_output.tail_chars" />
        </div>
        <div class="box-div-kei8g">
          <p class="box-p-s0kyv">超长内容落盘</p>
          <div
            class="box-div-bri10"
            @click="config.tool_output.save_to_disk = !config.tool_output.save_to_disk"
            :style="{ justifyContent: config.tool_output.save_to_disk ? 'flex-end' : 'flex-start', backgroundColor: config.tool_output.save_to_disk ? 'var(--primary)' : '#c9cdd4' }"
          >
            <div class="box-div-j1t3q"></div>
          </div>
          <p class="box-p-21e60">截断的中段与完整输出写入本地目录，对话中仅保留指针，需要时可按路径取回</p>
        </div>
        <div class="box-div-f1zer">
          <p class="box-p-1zhpo">落盘目录名称</p>
          <input class="box-input-fnym2" type="text" placeholder="请输入内容" v-model="config.tool_output.output_dir_name" />
          <p class="box-p-yl27h">落盘目录名（相对项目根目录），默认tool_outputs</p>
        </div>
        <div class="box-div-b9jeb">
          <p class="box-p-n6tdd">落盘文件上限</p>
          <input class="box-input-2jcdw" type="text" placeholder="请输入内容" v-model.number="config.tool_output.max_saved_files" />
          <p class="box-p-1022p">命令超时(秒)</p>
          <input class="box-input-g5upg" type="text" placeholder="请输入内容" v-model.number="config.tool_output.exec_cmd_timeout" />
        </div>
        <div class="box-div-3ruz2">
          <p class="box-p-qz871">跨轮老化归档</p>
          <div
            class="box-div-93amg"
            @click="config.tool_output.aging_enabled = !config.tool_output.aging_enabled"
            :style="{ justifyContent: config.tool_output.aging_enabled ? 'flex-end' : 'flex-start', backgroundColor: config.tool_output.aging_enabled ? 'var(--primary)' : '#c9cdd4' }"
          >
            <div class="box-div-x4bug"></div>
          </div>
          <p class="box-p-hqhlb">最近若干代对话的工具结果完整保留，更早的超长结果在总量超阈值时归档为"一行结论+落盘指针"，支撑长任务不中断</p>
        </div>
        <div class="box-div-8q9i7">
          <p class="box-p-957mn">完整保留轮数</p>
          <input class="box-input-bc5fl" type="text" placeholder="请输入内容" v-model.number="config.tool_output.aging_keep_rounds" />
          <p class="box-p-lxai1">最近多少代对话的工具消息始终完整保留、不老化，默认2轮</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">老化触发阈值</p>
          <input class="box-input-kth0x" type="text" placeholder="请输入内容" v-model.number="config.tool_output.aging_trigger_chars" />
          <p class="box-p-4nldz">每轮文档归档上限</p>
          <input class="box-input-qqtss" type="text" placeholder="请输入内容" v-model.number="config.tool_output.aging_max_per_round" />
        </div>
        <h2 class="box-h2-3af74">音频读取</h2>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">读取音轨</p>
          <div
            class="box-div-93amg"
            @click="config.tool_output.audio_enabled = !config.tool_output.audio_enabled"
            :style="{ justifyContent: config.tool_output.audio_enabled ? 'flex-end' : 'flex-start', backgroundColor: config.tool_output.audio_enabled ? 'var(--primary)' : '#c9cdd4' }"
          >
            <div class="box-div-x4bug"></div>
          </div>
          <p class="box-p-hqhlb">关闭后不读取音轨，视频按纯画面处理</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">采样率</p>
          <input class="box-input-qqtss" type="text" placeholder="请输入内容" v-model.number="config.tool_output.audio_sample_rate" />
          <p class="box-p-hqhlb">语音识别标准采样率，一般不用改</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">声道</p>
          <select class="box-input-qqtss" v-model.number="config.tool_output.audio_channels">
            <option :value="1">单声道</option>
            <option :value="2">立体声</option>
          </select>
          <p class="box-p-hqhlb">单声道即可，立体声无额外收益</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">静音阈值(dB)</p>
          <input class="box-input-qqtss" type="text" placeholder="请输入内容" v-model.number="config.tool_output.audio_silence_threshold" />
          <p class="box-p-hqhlb">低于此音量判为静音，环境噪音大时调高（如 -25）</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">最短静音(秒)</p>
          <input class="box-input-qqtss" type="text" placeholder="请输入内容" v-model.number="config.tool_output.audio_silence_min_duration" />
          <p class="box-p-hqhlb">连续静音超过此时长才算一段静音</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">保留临时音频</p>
          <div
            class="box-div-93amg"
            @click="config.tool_output.audio_keep_temp = !config.tool_output.audio_keep_temp"
            :style="{ justifyContent: config.tool_output.audio_keep_temp ? 'flex-end' : 'flex-start', backgroundColor: config.tool_output.audio_keep_temp ? 'var(--primary)' : '#c9cdd4' }"
          >
            <div class="box-div-x4bug"></div>
          </div>
          <p class="box-p-hqhlb">开启后保留提取的音频文件，仅排查问题时用</p>
        </div>
        <div class="box-div-9xxtb">
          <p class="box-p-x6fww">静止段抽帧间隔(秒)</p>
          <input class="box-input-qqtss" type="text" placeholder="请输入内容" v-model.number="config.tool_output.audio_static_frame_interval" />
          <p class="box-p-hqhlb">画面静止但有人讲解时的抽帧间隔；0=跟随帧率，1.0=每秒1帧</p>
        </div>
      </div>
    </div>
  </div>
  </Layout4>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { get, post } from '@/api/request'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import Layout4 from '@/layouts/Layout4.vue'

// 工具输出与任务防中断配置（与后端 config.json 的 tool_output 子对象一一对应）
const config = ref<{ tool_output: Record<string, any> }>({
  tool_output: {
    truncate_enabled: true,
    trigger_chars: 40000,
    head_chars: 24000,
    tail_chars: 8000,
    save_to_disk: true,
    output_dir_name: 'tool_outputs',
    max_saved_files: 200,
    exec_cmd_timeout: 60,
    aging_enabled: true,
    aging_keep_rounds: 2,
    aging_trigger_chars: 60000,
    aging_max_per_round: 3,
    // 音频读取（AUDIO-READ-001 阶段 3A）:默认值与 media_reader.MEDIA_DEFAULTS 保持一致，
    // 保存时随完整 tool_output 子对象一并落盘，后端 get_media_config() 直接读取。
    audio_enabled: true,
    audio_sample_rate: 16000,
    audio_channels: 1,
    audio_silence_threshold: -30,
    audio_silence_min_duration: 0.5,
    audio_keep_temp: false,
    audio_static_frame_interval: 2.0,
  },
})

// 配置是否已从后端成功加载（AUDIO-READ-001 阶段3A 加固）:
// 加载失败时本地仅有初始默认键，若此时保存会把后端已有的 media/video 等键整体覆盖丢失，
// 因此加载未成功前禁止保存（saveConfig 内拦截）。
const configLoaded = ref(false)

// 加载工具输出配置（后端返回完整 config，取 tool_output 子对象并按默认值兜底）
async function loadConfig() {
  try {
    const data = await get<Record<string, any>>('/api/config/get')
    const raw = data && data.tool_output ? data.tool_output : {}
    // 合并而非替换:保留后端已存在但本地初始结构未声明的键（media/video/static 等），
    // 确保下次保存提交的是完整子对象，不会被后端顶层浅合并整体覆盖。
    config.value.tool_output = { ...config.value.tool_output, ...raw }
    configLoaded.value = true
  } catch (e) {
    console.error('加载工具输出配置失败:', e)
  }
}

// 保存结果页内提示状态（AUDIO-READ-001 阶段3A 收尾）:
// 项目无 ElMessage/toast 组件（全库 MSG_HITS 0），按派单要求改用页内状态文字，非阻塞、2 秒自动消失。
//   saveMsg:提示文案；saveErr:true=失败（红），false=成功（绿）
const saveMsg = ref('')
const saveErr = ref(false)
let saveMsgTimer: ReturnType<typeof setTimeout> | null = null

/** 显示保存结果提示；同一时刻只保留最新一条，避免连续点击造成提示叠加 */
function showSaveMsg(text: string, isErr: boolean) {
  saveMsg.value = text
  saveErr.value = isErr
  if (saveMsgTimer) clearTimeout(saveMsgTimer)
  saveMsgTimer = setTimeout(() => { saveMsg.value = '' }, 2000)
}

// 保存工具输出配置:提交完整 tool_output 子对象，避免后端浅合并丢失未提交的子键
async function saveConfig() {
  // 加载未成功时禁止保存，防止用初始默认键覆盖后端已有配置（丢键）
  if (!configLoaded.value) {
    showSaveMsg('配置尚未加载成功，已取消本次保存，请刷新后重试', true)
    return
  }
  try {
    await post('/api/config/set', { config: { tool_output: config.value.tool_output } })
    console.log('工具输出配置保存成功')
    showSaveMsg('已保存', false)
  } catch (e) {
    console.error('保存工具输出配置失败:', e)
    const msg = e instanceof Error ? e.message : String(e)
    showSaveMsg(`保存失败:${msg}`, true)
  }
}

onMounted(loadConfig)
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
  /* 滚动布局:照抄参考页 3.vue 滚动区 .box-div-09npd 的四项真实声明
     （height:320px / min-height:0px / flex-grow:1 / overflow:auto），
     使内容区独立滚动、不再把整页拉长。卡片白底+阴影+内边距保持不变。*/
  height: 320px;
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
  /* 标题栏吸顶:参考页 3.vue 的标题栏位于滚动区内部且无 sticky（实测会随内容滚走），
     玲珑明确要求「标题与保存按钮固定可见」，故在此补 sticky。
     显式声明背景色，否则滚动内容会从标题下方透出。*/
  position: sticky;
  top: 0;
  z-index: 2;
  background-color: #ffffff;
  border-top-left-radius: 6px;
  border-top-right-radius: 6px;
  border-bottom-right-radius: 6px;
  border-bottom-left-radius: 6px;
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 14px;
}

/* 保存结果提示文字（页内状态，非阻塞；颜色由模板 :style 动态控制） */
.box-p-savemsg {
  font-size: 13px;
  margin-top: 0;
  margin-bottom: 0;
  white-space: nowrap;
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
</style>
