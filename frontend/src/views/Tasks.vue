<template>
  <div class="tasks-page">
    <h2>任务</h2>

    <!-- 当前任务 -->
    <div class="section" v-if="state.active && state.current">
      <h3>正在进行</h3>
      <div class="task-item active">
        <span class="task-name">{{ state.current.name }}</span>
        <span class="task-progress">{{ phaseLabel(state.current.phase) }} {{ state.current.progress || '' }}</span>
        <button class="btn-cancel" @click="cancel">取消</button>
      </div>
    </div>

    <!-- 排队中 -->
    <div class="section" v-if="state.queue && state.queue.length > 0">
      <h3>排队中 ({{ state.queue.length }})</h3>
      <div class="task-item queued" v-for="t in state.queue" :key="t._id">
        <span class="task-name">{{ t.name }}</span>
        <span class="task-type">{{ t.type === 'all' ? '全部扫描' : '单个扫描' }}</span>
      </div>
    </div>

    <!-- 历史 -->
    <div class="section" v-if="state.history && state.history.length > 0">
      <h3>最近完成</h3>
      <div class="task-item" v-for="(h, i) in state.history" :key="i"
           :class="h.status">
        <span class="task-name">{{ h.name }}</span>
        <span class="task-status">{{ statusLabel(h.status) }}</span>
        <span class="task-time">{{ h.time }}</span>
        <span v-if="h.status === 'error' && h.error" class="task-error" :title="h.error">{{ h.error }}</span>
      </div>
    </div>

    <div class="empty" v-if="!state.active && (!state.queue || state.queue.length === 0) && (!state.history || state.history.length === 0)">
      暂无任务
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { api } from '../api/index.js'

const state = ref({ active: false, current: null, queue: [], history: [] })
let timer = null

onMounted(async () => {
  await fetchStatus()
  timer = setInterval(fetchStatus, 2000)
})

onUnmounted(() => clearInterval(timer))

async function fetchStatus() {
  try {
    state.value = await api.getScanStatus()
  } catch (e) { console.error(e) }
}

async function cancel() {
  try { await api.cancelScan() } catch (e) { console.error(e) }
}

function statusLabel(s) {
  return { done: '完成', error: '失败', cancelled: '已取消' }[s] || s
}
function phaseLabel(p) {
  return { uniform: '🎬 生成预览', metadata: '📡 拉取元数据' }[p] || ''
}
</script>

<style scoped>
.tasks-page { max-width: 700px; }
h2 { margin-bottom: 20px; font-size: 20px; }
h3 { font-size: 14px; color: #888; margin-bottom: 8px; }
.section { margin-bottom: 24px; }
.task-item { display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-radius: 6px; background: #1a1a1a; border: 1px solid #2a2a2a; margin-bottom: 6px; font-size: 14px; }
.task-item.active { border-color: #4fc3f7; background: #1a2a30; }
.task-name { flex: 1; }
.task-progress { color: #4fc3f7; font-size: 13px; }
.btn-cancel { padding: 4px 12px; background: #f44336; color: #fff; border: none; border-radius: 4px; cursor: pointer; font-size: 12px; }
.btn-cancel:hover { background: #d32f2f; }
.task-type, .task-time { color: #666; font-size: 12px; }
.task-status { font-size: 13px; }
.task-error { color: #ef5350; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 420px; }
.task-item.done .task-status { color: #66bb6a; }
.task-item.error .task-status { color: #ef5350; }
.task-item.cancelled .task-status { color: #ff9800; }
.empty { color: #666; text-align: center; padding: 40px; }
</style>
