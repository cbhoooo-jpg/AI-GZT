<!-- 文件备份管理（T-167 两层：项目卡片 + 标签版本） -->
<template>
  <LayoutPageO0x2f>
    <div class="bk-page">
      <div class="bk-body">
        <div class="bk-card">
          <div class="bk-head">
            <h2 class="bk-title">{{ currentProject ? '文件备份 · ' + currentProject : '备份管理（按项目）' }}</h2>
            <div class="bk-actions">
              <button v-if="currentProject" class="bk-btn bk-btn-plain" type="button" @click="backToProjects">返回项目列表</button>
              <button class="bk-btn bk-btn-plain" type="button" @click="loadAll">刷新</button>
              <button v-if="currentProject" class="bk-btn" type="button" @click="doTag()">打标签</button>
            </div>
          </div>
          <div v-if="msg" class="bk-msg">{{ msg }}</div>

          <!-- 第一层：项目卡片 -->
          <div v-if="!currentProject" class="bk-list">
            <div v-for="p in overview" :key="p.project" class="bk-item">
              <div class="bk-item-main">
                <div class="bk-path">{{ p.project }}</div>
                <div class="bk-meta">快照 {{ p.count }} 条 · {{ humanSize(p.size) }} · 最近 {{ p.last_time || '—' }} · 标签 {{ p.tags }} 个</div>
                <div class="bk-meta">影子 Git：{{ p.git_last || '（暂无）' }}</div>
              </div>
              <div class="bk-item-actions">
                <button class="bk-btn bk-btn-plain" type="button" @click="openProject(p.project)">查看</button>
                <button class="bk-btn bk-btn-plain" type="button" @click="doTag(p.project)">打标签</button>
                <button class="bk-btn bk-btn-danger" type="button" @click="cleanProject(p.project)">清理此项目</button>
              </div>
            </div>
            <div v-if="!overview.length" class="bk-empty">暂无备份记录</div>
          </div>

          <!-- 第二层：项目内（标签版本 + 文件快照流水） -->
          <template v-else>
            <div class="bk-bar">
              <span class="bk-label">关键词</span>
              <input class="bk-input" v-model="keyword" placeholder="路径 / 工具" @keyup.enter="loadList" />
              <button class="bk-btn bk-btn-plain" type="button" @click="loadList">筛选</button>
              <button class="bk-btn bk-btn-plain" type="button" @click="doCleanup">清理30天前</button>
            </div>

            <!-- 标签版本区 -->
            <div class="bk-tagzone">
              <div class="bk-label">标签版本（{{ tags.length }}）</div>
              <div v-for="t in tags" :key="t.name" class="bk-item">
                <div class="bk-item-main">
                  <div class="bk-path">{{ t.note || '（无说明）' }}</div>
                  <div class="bk-meta">{{ t.time }} · {{ t.name }} · {{ (t.commit || '').slice(0, 7) }}</div>
                </div>
                <div class="bk-item-actions">
                  <button class="bk-btn bk-btn-plain" type="button" @click="restoreProject(t)">还原整个项目</button>
                  <button class="bk-btn bk-btn-danger" type="button" @click="removeTag(t)">删除</button>
                </div>
              </div>
              <div v-if="!tags.length" class="bk-empty bk-empty-sm">暂无标签版本（点右上角「打标签」给整个项目存一份）</div>
            </div>

            <!-- 文件快照流水 -->
            <div class="bk-meta">文件快照流水：共 {{ entries.length }} 条，默认显示最近 {{ VISIBLE_LIMIT }} 条</div>
            <div class="bk-list">
              <div v-for="e in visibleEntries" :key="e.id" class="bk-item">
                <div class="bk-item-main">
                  <div class="bk-path">{{ e.path }}</div>
                  <div class="bk-meta">{{ e.time }} · {{ e.source || '修改' }} · {{ humanSize(e.size) }}<span v-if="e.tag" class="bk-badge">标签</span></div>
                </div>
                <div class="bk-item-actions">
                  <button class="bk-btn bk-btn-plain" type="button" @click="restore(e)">恢复</button>
                  <button class="bk-btn bk-btn-danger" type="button" @click="remove(e)">删除</button>
                </div>
              </div>
              <button v-if="entries.length > VISIBLE_LIMIT" class="bk-btn bk-btn-plain" type="button" @click="showAll = !showAll">{{ showAll ? '收起' : '展开全部 ' + entries.length + ' 条' }}</button>
              <div v-if="!entries.length" class="bk-empty">暂无备份记录</div>
            </div>
          </template>
        </div>
      </div>
    </div>
  </LayoutPageO0x2f>
</template>
<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'

/** 第二层文件流水默认显示条数（其余可点「展开全部」） */
const VISIBLE_LIMIT = 50

const overview = ref<any[]>([])
const currentProject = ref('')
const tags = ref<any[]>([])
const entries = ref<any[]>([])
const keyword = ref('')
const msg = ref('')
const showAll = ref(false)

const visibleEntries = computed(() => (showAll.value ? entries.value : entries.value.slice(0, VISIBLE_LIMIT)))

function humanSize(n: any) {
  const v = Number(n || 0)
  if (v < 1024) return v + ' B'
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB'
  return (v / 1024 / 1024).toFixed(1) + ' MB'
}
async function postJson(url: string, body: any) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
  return r.json()
}
async function loadOverview() {
  try {
    const r = await fetch('/api/backup2/overview'); const d = await r.json()
    overview.value = d.data || []
  } catch (e) { console.error(e); msg.value = '读取项目汇总失败' }
}
async function loadTags() {
  if (!currentProject.value) { tags.value = []; return }
  try {
    const q = new URLSearchParams({ project: currentProject.value })
    const r = await fetch('/api/backup2/tags?' + q.toString()); const d = await r.json()
    tags.value = d.data || []
  } catch (e) { console.error(e); tags.value = [] }
}
async function loadList() {
  if (!currentProject.value) { entries.value = []; return }
  try {
    const q = new URLSearchParams({ project: currentProject.value, keyword: keyword.value })
    const r = await fetch('/api/backup2/list?' + q.toString()); const d = await r.json()
    entries.value = d.data || []
  } catch (e) { console.error(e) }
}
async function loadAll() {
  if (currentProject.value) { await loadTags(); await loadList() }
  await loadOverview()
}
async function openProject(p: string) {
  currentProject.value = p; keyword.value = ''; showAll.value = false; msg.value = ''
  await loadTags(); await loadList()
}
async function backToProjects() {
  currentProject.value = ''; tags.value = []; entries.value = []; keyword.value = ''; msg.value = ''
  await loadOverview()
}
async function doTag(p?: string) {
  const proj = p || currentProject.value
  if (!proj) return
  const note = prompt('标签说明（如 v2.0 发布前）', '') || ''
  try {
    const d = await postJson('/api/backup2/tag', { project: proj, note })
    msg.value = d.msg || ''
    if (proj === currentProject.value) await loadTags()
    await loadOverview()
  } catch (e) { msg.value = '打标签失败: ' + e }
}
async function restoreProject(t: any) {
  if (!confirm(`还原整个项目到标签：\n${t.note || '(无说明)'}\n${t.time}\n提交 ${String(t.commit || '').slice(0, 7)}\n\n还原前会自动快照当前状态，可用其还原回来。`)) return
  try {
    const d = await postJson('/api/backup2/restore_project', { project: currentProject.value, commit: t.commit })
    msg.value = d.msg || ''
    await loadTags(); await loadList()
  } catch (e) { msg.value = '还原项目失败: ' + e }
}
async function removeTag(t: any) {
  if (!confirm(`删除标签「${t.note || t.name}」？`)) return
  try {
    const d = await postJson('/api/backup2/tag_delete', { project: currentProject.value, tag: t.name })
    msg.value = d.msg || ''
    await loadTags()
  } catch (e) { msg.value = '删除标签失败: ' + e }
}
async function restore(e: any) {
  if (!confirm(`恢复到备份前的版本：\n${e.path}\n${e.time}`)) return
  try {
    const d = await postJson('/api/backup2/restore', { id: e.id })
    msg.value = d.msg || ''; await loadList()
  } catch (e) { msg.value = '恢复失败: ' + e }
}
async function remove(e: any) {
  if (!confirm(`删除这条备份记录？\n${e.path}\n${e.time}`)) return
  try {
    const d = await postJson('/api/backup2/delete', { id: e.id })
    msg.value = d.msg || ''; await loadList()
  } catch (e) { msg.value = '删除失败: ' + e }
}
async function doCleanup() {
  if (!confirm('清理 30 天前的备份记录？（标签版本不受影响）')) return
  try {
    const d = await postJson('/api/backup2/cleanup', { days: 30 })
    msg.value = d.msg || ''; await loadAll()
  } catch (e) { msg.value = '清理失败: ' + e }
}
async function cleanProject(p: string) {
  if (!confirm(`清理项目「${p}」的全部文件级快照？\n（标签版本保留，其它项目不受影响）`)) return
  try {
    const d = await postJson('/api/backup2/clean_project', { project: p })
    msg.value = d.msg || ''
    await loadOverview()
  } catch (e) { msg.value = '清理项目失败: ' + e }
}

onMounted(loadOverview)
</script>
<style scoped>
.bk-page { display: flex; flex-direction: column; min-height: 0; flex: 1 1 0%; gap: 8px; }
.bk-body { display: flex; flex-direction: column; min-height: 0; flex-grow: 1; }
.bk-card { background: #fff; border-radius: 8px; box-shadow: 0 4px 12px rgba(0,0,0,.1); padding: 16px; display: flex; flex-direction: column; gap: 12px; min-height: 40px; flex-grow: 1; box-sizing: border-box; overflow: hidden; }
.bk-head { display: flex; justify-content: space-between; align-items: center; min-height: 40px; }
.bk-title { margin: 0; font-size: 20px; font-weight: 600; line-height: 1.4; color: #1f2329; }
.bk-actions { display: flex; gap: 8px; }
.bk-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bk-label { font-size: 14px; color: #4e5969; }
.bk-input { height: 32px; border: 1px solid #c9cdd4; border-radius: 4px; padding: 0 8px; font-size: 14px; color: #1f2329; background: #fff; box-sizing: border-box; }
.bk-btn { height: 32px; padding: 0 16px; border-radius: 4px; border: none; background: var(--primary); color: #fff; font-size: 14px; cursor: pointer; }
.bk-btn-plain { background: #fff; color: #4e5969; border: 1px solid #c9cdd4; }
.bk-btn-danger { background: #fff; color: #f53f3f; border: 1px solid #f53f3f; }
.bk-git { margin-left: auto; font-size: 12px; color: #86909c; }
.bk-msg { font-size: 13px; color: #4e5969; }
.bk-list { display: flex; flex-direction: column; gap: 8px; flex: 1; min-height: 0; overflow: auto; }
.bk-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; border: 1px solid #e5e6eb; border-radius: 6px; padding: 10px; }
.bk-item-main { min-width: 0; flex: 1; }
.bk-path { font-size: 14px; color: #1f2329; word-break: break-all; }
.bk-meta { font-size: 12px; color: #86909c; margin-top: 4px; }
.bk-item-actions { display: flex; gap: 8px; flex-shrink: 0; }
.bk-empty { padding: 30px; text-align: center; color: #86909c; }
/* 第二层：标签版本区 */
.bk-tagzone { display: flex; flex-direction: column; gap: 8px; padding: 10px; border: 1px solid #e5e6eb; border-radius: 6px; background: #fafbfc; max-height: 220px; overflow: auto; }
.bk-empty-sm { padding: 12px; font-size: 13px; }
.bk-badge { display: inline-block; margin-left: 6px; padding: 0 6px; border: 1px solid #ff7d00; border-radius: 3px; color: #ff7d00; font-size: 12px; line-height: 18px; }
</style>