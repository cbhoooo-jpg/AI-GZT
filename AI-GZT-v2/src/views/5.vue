<!-- 文件备份管理（统一备份 / 影子 Git） -->
<template>
  <LayoutPageO0x2f>
    <div class="bk-page">
      <div class="bk-body">
        <div class="bk-card">
        <div class="bk-head">
          <h2 class="bk-title">文件备份管理</h2>
          <div class="bk-actions">
            <button class="bk-btn" type="button" @click="loadAll">刷新</button>
            <button class="bk-btn" type="button" @click="gitCommit">立即 Git 快照</button>
            <button class="bk-btn" type="button" @click="cleanup">清理30天前</button>
          </div>
        </div>
        <div class="bk-bar">
          <span class="bk-label">项目</span>
          <select class="bk-input" v-model="project" @change="loadList">
            <option value="">全部项目</option>
            <option v-for="p in projects" :key="p" :value="p">{{ p }}</option>
          </select>
          <span class="bk-label">关键词</span>
          <input class="bk-input" v-model="keyword" placeholder="路径 / 工具" @keyup.enter="loadList" />
          <button class="bk-btn bk-btn-plain" type="button" @click="loadList">筛选</button>
          <span class="bk-git">影子 Git：{{ gitInfo }}</span>
        </div>
        <div v-if="msg" class="bk-msg">{{ msg }}</div>
        <div class="bk-list">
          <div v-for="e in entries" :key="e.id" class="bk-item">
            <div class="bk-item-main">
              <div class="bk-path">{{ e.path }}</div>
              <div class="bk-meta">{{ e.time }} · {{ e.project }} · {{ e.source || '修改' }} · {{ humanSize(e.size) }}</div>
            </div>
            <div class="bk-item-actions">
              <button class="bk-btn bk-btn-plain" type="button" @click="restore(e)">恢复</button>
              <button class="bk-btn bk-btn-danger" type="button" @click="remove(e)">删除</button>
            </div>
          </div>
          <div v-if="!entries.length" class="bk-empty">暂无备份记录</div>
        </div>
      </div>
      </div>
    </div>
  </LayoutPageO0x2f>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import LayoutPageO0x2f from '@/layouts/LayoutPageO0x2f.vue'

const projects = ref<string[]>([])
const project = ref('')
const keyword = ref('')
const entries = ref<any[]>([])
const gitInfo = ref('')
const msg = ref('')

function humanSize(n: any) {
  const v = Number(n || 0)
  if (v < 1024) return v + ' B'
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB'
  return (v / 1024 / 1024).toFixed(1) + ' MB'
}
async function loadProjects() {
  try {
    const r = await fetch('/api/backup2/projects'); const d = await r.json()
    projects.value = d.data || []
  } catch (e) { console.error(e) }
}
async function loadList() {
  try {
    const q = new URLSearchParams({ project: project.value, keyword: keyword.value })
    const r = await fetch('/api/backup2/list?' + q.toString()); const d = await r.json()
    entries.value = d.data || []
  } catch (e) { console.error(e) }
}
async function loadAll() {
  await loadProjects(); await loadList()
  try {
    const r = await fetch('/api/backup2/git_status'); const d = await r.json()
    gitInfo.value = typeof d.data === 'string' && d.data ? d.data : '（暂无）'
  } catch (e) { gitInfo.value = '（不可用）' }
}
async function restore(e: any) {
  if (!confirm(`恢复到备份前的版本：\n${e.path}\n${e.time}`)) return
  const r = await fetch('/api/backup2/restore', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: e.id }) })
  const d = await r.json(); msg.value = d.msg || ''; await loadList()
}
async function remove(e: any) {
  if (!confirm(`删除这条备份记录？\n${e.path}\n${e.time}`)) return
  const r = await fetch('/api/backup2/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: e.id }) })
  const d = await r.json(); msg.value = d.msg || ''; await loadList()
}
async function cleanup() {
  if (!confirm('清理 30 天前的备份记录？')) return
  const r = await fetch('/api/backup2/cleanup', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ days: 30 }) })
  const d = await r.json(); msg.value = d.msg || ''; await loadAll()
}
async function gitCommit() {
  const r = await fetch('/api/backup2/git_commit', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) })
  const d = await r.json(); msg.value = d.msg || ''; await loadAll()
}

onMounted(loadAll)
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
</style>
