<template>
  <div class="move-overlay" @click.self="$emit('close')">
    <div class="move-dialog">
      <h3>移动到...</h3>
      <p class="hint">选择目标目录：{{ ids.length > 1 ? `${ids.length} 部影片` : `「${folderName}」` }}将被移动到所选目录下</p>

      <!-- 当前路径 + 返回上级 -->
      <div class="path-bar">
        <button class="btn-up" @click="goUp" :disabled="!currentDir">↑ 上级</button>
        <span class="path-text">{{ currentDir || '根目录' }}</span>
      </div>

      <!-- 目录列表 -->
      <div class="dir-list">
        <div v-if="loading" class="loading">加载中...</div>
        <template v-else>
          <div v-if="dirs.length === 0" class="empty">此目录下没有子文件夹</div>
          <div v-for="d in dirs" :key="d.path" class="dir-item" @click="enterDir(d)">
            <span class="dir-icon">📁</span>
            <span class="dir-name">{{ d.name }}</span>
            <span class="dir-count" v-if="d.movie_count">({{ d.movie_count }}部)</span>
          </div>
        </template>
      </div>

      <div class="dialog-actions">
        <button class="btn-cancel" @click="$emit('close')">取消</button>
        <button class="btn-move" @click="doMove" :disabled="moving">
          {{ moving ? '移动中...' : `移动到当前目录` }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api/index.js'

const props = defineProps({
  folderId: [Number, String],
  folderName: String,
  folderIds: Array,   // 批量移动时传入 film Folder id 列表
})
const emit = defineEmits(['close', 'moved'])

const ids = computed(() => {
  if (props.folderIds && props.folderIds.length) return props.folderIds
  if (props.folderId != null) return [props.folderId]
  return []
})

const currentDir = ref('')
const dirs = ref([])
const loading = ref(false)
const moving = ref(false)

async function loadDirs() {
  loading.value = true
  try {
    const res = await api.getFolders(currentDir.value)
    dirs.value = (res.entries || []).filter(e => e.kind === 'dir')
  } catch (e) {
    dirs.value = []
    console.error(e)
  } finally {
    loading.value = false
  }
}

function enterDir(d) {
  currentDir.value = d.path
  loadDirs()
}

function goUp() {
  if (!currentDir.value) return
  const parts = currentDir.value.split('/')
  parts.pop()
  currentDir.value = parts.join('/')
  loadDirs()
}

async function doMove() {
  if (!ids.value.length) { alert('没有可移动的项目'); return }
  moving.value = true
  try {
    let result
    if (ids.value.length === 1) {
      result = await api.moveFolder(ids.value[0], currentDir.value)
    } else {
      result = await api.moveFoldersBatch(ids.value, currentDir.value)
    }
    const failed = result?.failed?.length || 0
    if (failed > 0) {
      alert(`有 ${failed} 个移动失败，请查看日志`)
    }
    emit('moved')
    emit('close')
  } catch (e) {
    alert('移动失败: ' + e.message)
  } finally {
    moving.value = false
  }
}

onMounted(loadDirs)
</script>

<style scoped>
.move-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.7); z-index: 1000; display: flex; align-items: center; justify-content: center; }
.move-dialog { background: #1e1e1e; border: 1px solid #444; border-radius: 12px; padding: 24px; max-width: 520px; width: 90%; }
.move-dialog h3 { font-size: 18px; margin-bottom: 6px; }
.hint { font-size: 13px; color: #aaa; margin-bottom: 16px; }
.path-bar { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.btn-up { padding: 4px 12px; background: #333; color: #ccc; border: 1px solid #555; border-radius: 6px; cursor: pointer; font-size: 13px; }
.btn-up:disabled { opacity: 0.4; cursor: default; }
.path-text { flex: 1; font-size: 13px; color: #4fc3f7; font-family: monospace; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dir-list { max-height: 320px; overflow-y: auto; border: 1px solid #333; border-radius: 8px; background: #1a1a1a; margin-bottom: 18px; }
.dir-item { display: flex; align-items: center; gap: 8px; padding: 10px 14px; cursor: pointer; border-bottom: 1px solid #2a2a2a; }
.dir-item:hover { background: #2a2a2a; }
.dir-icon { font-size: 16px; }
.dir-name { flex: 1; font-size: 14px; }
.dir-count { font-size: 12px; color: #666; }
.loading, .empty { padding: 20px; text-align: center; color: #888; font-size: 14px; }
.dialog-actions { display: flex; gap: 12px; justify-content: flex-end; }
.btn-cancel { padding: 8px 20px; background: #333; color: #ccc; border: 1px solid #555; border-radius: 6px; cursor: pointer; }
.btn-move { padding: 8px 20px; background: #4fc3f7; color: #000; border: none; border-radius: 6px; cursor: pointer; font-weight: 500; }
.btn-move:disabled { opacity: 0.5; cursor: default; }
.btn-move:hover:not(:disabled) { background: #81d4fa; }
</style>
