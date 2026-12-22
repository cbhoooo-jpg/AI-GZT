<!--
  【T-165】模型槽位配置面板（A 组 1-3 / 2-3 / 3-3 / 4-3 / 5-3 / 6-3 / 7-3 / 8-2 共用）
  - props.slot: 槽位号 2~9
  - 参数初始值留空，getModel(slot) 成功（loaded=true）后才允许保存，避免空值覆盖后端配置
  - 接口契约不变：/api/models/get、/api/models/save、/api/plugin/list、/api/tools/list
-->
<template>
  <LayoutPageO0x2f>
  <Layout3>
  <div class="box-div-lb5y8">
    <div class="box-div-8xx2v">
      <div class="box-div-91pnp">
        <div class="box-div-y1j2r">
          <h2 class="box-h2-srqhh">模型{{ slot }}配置</h2>
          <button class="box-button-voy4f" type="button" :disabled="saving || !loaded" @click="handleSave">保存配置</button>
        </div>
        <div class="box-div-kpcd5">
          <p class="box-p-ofkwu">API地址</p>
          <input class="box-input-xm0l2" type="text" placeholder="请输入内容" v-model="form.api_url" />
        </div>
        <div class="box-div-h1am7">
          <p class="box-p-39qqa">模型ID</p>
          <input class="box-input-brs3b" type="text" placeholder="请输入内容" v-model="form.model_name" />
        </div>
        <div class="box-div-rp70k">
          <p class="box-p-loamv">API-keys</p>
          <input class="box-input-czy7w" type="password" placeholder="请输入密码" v-model="form.api_key" />
        </div>
        <div class="box-div-0rr9h">
          <p class="box-p-hojs6">请求超时</p>
          <input class="box-input-uhvah" type="text" placeholder="请输入内容" v-model.number="form.timeout" />
          <p class="box-p-y2ytv">温度参数</p>
          <input class="box-input-8jai9" type="text" placeholder="请输入内容" v-model.number="form.temperature" />
        </div>
        <div class="box-div-ttc3f">
          <p class="box-p-4ou8q">回复上限</p>
          <input class="box-input-93ypa" type="text" placeholder="每轮回复次数上限" v-model.number="form.max_reply_rounds" />
          <p class="box-p-4ou8q">上下文窗口</p>
          <input class="box-input-93ypa" type="text" placeholder="如 1000000，0=使用全局" v-model.number="form.context_window_tokens" />
        </div>
        <div style="display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
          <p class="box-p-4ou8q">思考上下文</p>
          <select class="box-input-93ypa" v-model="form.reasoning_mode">
            <option value="fallback_text">文本回退（不传思考）</option>
            <option value="deepseek_native">DeepSeek 原生工具 + 完整思考</option>
          </select>
        </div>
        <div style="display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
          <p class="box-p-uos4m">压缩阈值（%）</p>
          <input class="box-input-weydu" type="text" placeholder="如 70" v-model.number="form.compact_threshold_pct" />
          <p class="box-p-uos4m">压缩后保留（%）</p>
          <input class="box-input-weydu" type="text" placeholder="如 20" v-model.number="form.compact_retain_pct" />
        </div>
        <div class="box-div-7f5v5">
          <p class="box-p-d8745">输出模式</p>
          <div class="box-div-jgpi7" @click="form.stream_output = !form.stream_output" :style="{ backgroundColor: form.stream_output ? 'var(--primary)' : '#c9cdd4', justifyContent: form.stream_output ? 'flex-end' : 'flex-start' }">
            <div class="box-div-luot8"></div>
          </div>
          <p class="box-p-bv2zh">流式输出开关</p>
        </div>
        <div class="box-div-0s3jw">
          <p class="box-p-qda6v">人设名称</p>
          <input class="box-input-n9agu" type="text" placeholder="请输入内容" v-model="form.persona_name" />
        </div>
        <div class="box-div-ac62c">
          <p class="box-p-edl2x">人设提示词</p>
          <textarea class="box-textarea-tlknp" placeholder="请输入多行内容" rows="4" v-model="form.persona_prompt"></textarea>
        </div>
        <div class="box-div-14q82">
          <p class="box-p-c6zud">固定提示1</p>
          <textarea class="box-textarea-vpbis" placeholder="请输入多行内容" rows="4" v-model="form.fixed_prompt_1"></textarea>
        </div>
        <div class="box-div-lef5d">
          <p class="box-p-9txn8">固定提示2</p>
          <textarea class="box-textarea-39atn" placeholder="请输入多行内容" rows="4" v-model="form.fixed_prompt_2"></textarea>
        </div>
        <div class="box-div-cl83t">
          <p class="box-p-s6swr">固定提示3</p>
          <textarea class="box-textarea-frin3" placeholder="请输入多行内容" rows="4" v-model="form.fixed_prompt_3"></textarea>
        </div>
        <!-- 已启用插件勾选区:不勾选或清空 = 全量注入（后端口径） -->
        <div style="margin-top: 12px;">
          <p style="font-size: 14px; color: #333; margin-bottom: 8px;">已启用插件</p>
          <div style="display: flex; gap: 8px; margin-bottom: 8px;">
            <button type="button" @click="handleSelectAllPlugins" style="padding: 4px 12px; font-size: 13px; cursor: pointer;">全选</button>
            <button type="button" @click="handleClearPlugins" style="padding: 4px 12px; font-size: 13px; cursor: pointer;">清空</button>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 12px;">
            <label v-for="plugin in pluginList" :key="plugin.plugin_id" style="display: flex; align-items: center; gap: 4px; font-size: 13px; cursor: pointer;">
              <input type="checkbox" :value="plugin.plugin_id" v-model="form.enabled_plugins" />
              <span>{{ plugin.name || plugin.plugin_id }}</span>
            </label>
            <p v-if="!pluginList.length" style="font-size: 13px; color: #999;">暂无已注册插件</p>
          </div>
          <p style="font-size: 12px; color: #999; margin-top: 6px;">不勾选或全部清空 = 全量注入所有插件（默认行为）</p>
        </div>
        <!-- 已启用工具：不勾选或清空 = 全部启用（后端口径） -->
        <div style="margin-top: 12px;">
          <p style="font-size: 14px; color: #333; margin-bottom: 8px;">已启用工具</p>
          <div style="display: flex; gap: 8px; margin-bottom: 8px;">
            <button type="button" @click="handleSelectAllTools" style="padding: 4px 12px; font-size: 13px; cursor: pointer;">全选</button>
            <button type="button" @click="handleClearTools" style="padding: 4px 12px; font-size: 13px; cursor: pointer;">清空</button>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 12px; max-height: 150px; overflow: auto;">
            <label v-for="t in toolList" :key="t.name" style="display: flex; align-items: center; gap: 4px; font-size: 13px; cursor: pointer;">
              <input type="checkbox" :value="t.name" v-model="form.enabled_tools" />
              <span>{{ t.name }}</span>
            </label>
            <p v-if="!toolList.length" style="font-size: 13px; color: #999;">加载中…</p>
          </div>
          <p style="font-size: 12px; color: #999; margin-top: 6px;">不勾选或全部清空 = 启用全部工具（推荐默认）</p>
        </div>
      </div>
    </div>
  </div>
  </Layout3>
  </LayoutPageO0x2f>
</template>
<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'
import Layout3 from '@/layouts/Layout3.vue'
import { getModel, saveModel } from '@/api/model'
import { get } from '@/api/request'

/** T-165：A 组 8 个「模型N配置」页共用面板，仅 props.slot 不同。
 *  初始值留空；getModel(slot) 成功（loaded=true）之前禁止保存。 */
const props = defineProps<{ slot: number }>()

const form = reactive<Record<string, any>>({
  slot: props.slot,
  enabled_tools: [],
  api_url: '',
  model_name: '',
  api_key: '',
  timeout: '',
  temperature: '',
  max_tokens: 0,
  max_reply_rounds: '',
  compact_threshold_pct: '',
  compact_retain_pct: '',
  context_window_tokens: '',
  reasoning_mode: 'fallback_text',
  stream_output: false,
  persona_name: '',
  persona_prompt: '',
  fixed_prompt_1: '',
  fixed_prompt_2: '',
  fixed_prompt_3: '',
  enabled_plugins: [],
})

const pluginList = ref<Array<{ plugin_id: string; name?: string }>>([])
const toolList = ref<Array<{ name: string; group?: string; desc?: string }>>([])
function handleSelectAllTools() { form.enabled_tools = toolList.value.map((t) => t.name) }
function handleClearTools() { form.enabled_tools = [] }
function handleSelectAllPlugins() { form.enabled_plugins = pluginList.value.map((p) => p.plugin_id) }
function handleClearPlugins() { form.enabled_plugins = [] }

const saving = ref(false)
const loaded = ref(false)

onMounted(async () => {
  try {
    const cfg = await getModel(props.slot)
    Object.assign(form, cfg, {
      slot: props.slot,
      compact_threshold_pct: cfg.compact_threshold_ratio == null ? '' : Math.round(Number(cfg.compact_threshold_ratio) * 100),
      compact_retain_pct: cfg.compact_retain_ratio == null ? '' : Math.round(Number(cfg.compact_retain_ratio) * 100),
    })
    form.enabled_plugins = Array.isArray(cfg?.enabled_plugins) ? cfg.enabled_plugins : []
    loaded.value = true
  } catch (err) {
    console.error('加载模型配置失败:', err)
  }
  try {
    const res: any = await get('/api/plugin/list')
    pluginList.value = Array.isArray(res?.installed) ? res.installed : []
    try {
      const tr = await fetch('/api/tools/list')
      const tj = await tr.json()
      toolList.value = Array.isArray(tj?.data) ? tj.data : []
    } catch (e) { console.error('加载工具清单失败', e) }
  } catch (err) {
    console.error('加载插件列表失败:', err)
  }
})

async function handleSave() {
  if (!loaded.value) return
  if (saving.value) return
  saving.value = true
  try {
    const payload: any = { ...form, slot: props.slot }
    if (form.compact_threshold_pct !== '') payload.compact_threshold_ratio = Number(form.compact_threshold_pct) / 100
    else delete payload.compact_threshold_ratio
    if (form.compact_retain_pct !== '') payload.compact_retain_ratio = Number(form.compact_retain_pct) / 100
    else delete payload.compact_retain_ratio
    const latest = await saveModel(payload)
    Object.assign(form, latest, {
      slot: props.slot,
      compact_threshold_pct: latest.compact_threshold_ratio == null ? '' : Math.round(Number(latest.compact_threshold_ratio) * 100),
      compact_retain_pct: latest.compact_retain_ratio == null ? '' : Math.round(Number(latest.compact_retain_ratio) * 100),
    })
    const probeTip = latest.probe_ok === true ? '连接正常' : (latest.probe_ok === false ? `连接失败：${latest.probe_msg || '请检查配置'}` : '未检测（不影响使用）')
    alert(`模型${props.slot}配置保存成功；${probeTip}`)
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    alert(`保存失败:${message}`)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.box-div-lb5y8 { display:flex; flex-direction:column; min-height:100vh; font-size:14px; gap:8px; }
.box-div-8xx2v { display:flex; flex-direction:column; gap:12px; width:100%; flex-grow:1; min-height:0; }
.box-div-91pnp { display:flex; flex-direction:column; gap:12px; width:100%; height:320px; flex-grow:1; min-height:0; overflow:auto; background:#fff; box-shadow:0 4px 12px rgba(0,0,0,0.1); padding:16px; border-radius:8px; }
.box-div-y1j2r { display:flex; flex-direction:row; gap:12px; width:100%; min-height:40px; justify-content:space-between; align-items:center; }
.box-h2-srqhh { font-size:20px; font-weight:600; color:#1f2329; line-height:1.4; margin:0; }
.box-button-voy4f { height:32px; font-size:14px; color:#fff; background-color:var(--primary); border:none; padding:6px 16px; border-radius:4px; cursor:pointer; }
.box-button-voy4f:disabled { opacity:0.5; cursor:not-allowed; }
.box-div-kpcd5, .box-div-h1am7, .box-div-rp70k, .box-div-0rr9h, .box-div-ttc3f, .box-div-7f5v5, .box-div-0s3jw, .box-div-ac62c, .box-div-14q82, .box-div-lef5d, .box-div-cl83t { display:flex; flex-direction:row; gap:12px; width:100%; min-height:40px; align-items:center; justify-content:flex-start; }
.box-p-ofkwu, .box-p-39qqa, .box-p-loamv, .box-p-hojs6, .box-p-y2ytv, .box-p-4ou8q, .box-p-uos4m, .box-p-d8745, .box-p-qda6v, .box-p-edl2x, .box-p-c6zud, .box-p-9txn8, .box-p-s6swr { font-size:14px; color:#4e5969; line-height:1.6; margin:0; width:134px; display:flex; justify-content:flex-end; gap:8px; }
.box-input-xm0l2, .box-input-brs3b, .box-input-czy7w, .box-input-n9agu { width:450px; height:32px; font-size:14px; color:#1f2329; background:#fff; border:1px solid #c9cdd4; padding:6px; border-radius:4px; }
.box-input-uhvah, .box-input-8jai9, .box-input-93ypa, .box-input-weydu { width:146px; height:32px; font-size:14px; color:#1f2329; background:#fff; border:1px solid #c9cdd4; padding:6px; border-radius:4px; }
.box-textarea-tlknp, .box-textarea-vpbis, .box-textarea-39atn, .box-textarea-frin3 { width:450px; height:41px; font-size:14px; color:#1f2329; background:#fff; border:1px solid #c9cdd4; padding:8px; border-radius:4px; line-height:1.6; }
.box-div-jgpi7 { display:flex; flex-direction:row; justify-content:flex-end; align-items:center; width:44px; height:24px; min-width:44px; padding:0 4px; background:var(--primary); border-radius:12px; cursor:pointer; }
.box-div-luot8 { width:16px; height:16px; min-width:16px; max-width:16px; background:#fff; border-radius:50%; }
.box-p-bv2zh { font-size:12px; color:#9298a0; line-height:1.6; margin:0; width:86px; display:flex; justify-content:flex-start; }
</style>
