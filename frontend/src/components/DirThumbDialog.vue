<template>
  <div class="move-overlay" @click.self="$emit('close')">
    <div class="move-dialog">
      <h3>设置文件夹缩略图</h3>
      <p class="hint">选择要设置的文件夹：当前预览图将作为所选文件夹的缩略图</p>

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
        <button class="btn-confirm" @click="confirm" :disabled="saving">
          {{ saving ? '设置中...' : '设为当前目录缩略图' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api/index.js'

const props = defineProps({ previewId: [Number, String] })
const emit = defineEmits(['close', 'set'])

const currentDir = ref('')
const dirs = ref([])
const loading = ref(false)
const saving = ref(false)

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

function enterDir(d) { currentDir.value = d.path; loadDirs() }
function goUp() {
  if (!currentDir.value) return
  const parts = currentDir.value.split('/')
  parts.pop()
  currentDir.value = parts.join('/')
  loadDirs()
}

async function confirm() {
  saving.value = true
  try {
    await api.setDirCover(currentDir.value, String(props.previewId))
    emit('set')
    emit('close')
  } catch (e) {
    alert('设置失败: ' + e.message)
  } finally {
    saving.value = false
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
.btn-confirm { padding: 8px 20px; background: #4fc3f7; color: #000; border: none; border-radius: 6px; cursor: pointer; font-weight: 500; }
.btn-confirm:disabled { opacity: 0.5; cursor: default; }
</style>
