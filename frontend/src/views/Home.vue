<template>
  <div>
    <div class="toolbar">
      <h2>电影列表</h2>
      <div class="toolbar-actions">
        <button v-if="scanning" class="btn btn-cancel" @click="cancelScan">取消扫描</button>
        <button class="btn" @click="scanAll" :disabled="scanning">
          {{ scanning ? `扫描中... ${scanProgress}` : '扫描全部新视频' }}
        </button>
      </div>
    </div>
    <div class="movie-grid">
      <div v-for="folder in folders" :key="folder.name" class="movie-card-wrapper"
           :class="{ scanning: processingName === folder.name, unscanned: !folder.scanned }">
        <div class="movie-card" @click="folder.scanned && $router.push(`/folder/${folder.id}`)">
          <div class="card-cover">
            <img v-if="folder.cover_image" :src="api.getCoverUrl(folder.cover_image)" />
            <div v-else class="placeholder-cover">
              <span v-if="folder.scanned">{{ folder.video_count }} 个视频</span>
              <span v-else>未扫描</span>
            </div>
          </div>
          <div class="card-info">
            <h3>{{ folder.name }}</h3>
            <p v-if="folder.scanned">{{ folder.video_count }} 个视频</p>
            <p v-else class="unscanned-hint">点击"生成预览"开始</p>
          </div>
        </div>
        <div class="card-actions">
          <button class="btn-scan" @click.stop="scanOne(folder)" :disabled="processingName === folder.name">
            {{ processingName === folder.name ? '处理中...' : '生成预览' }}
          </button>
          <button v-if="folder.scanned" class="btn-delete" @click.stop="confirmDelete(folder)" title="删除文件夹">×</button>
        </div>
      </div>
      <div v-if="folders.length === 0" class="empty-state">
        暂无电影文件夹。
      </div>
    </div>

    <ConfirmDialog v-if="deleteTarget" :title="`删除 ${deleteTarget.name}`"
      :message="`将永久删除 NAS 上的源文件及所有预览图，不可恢复。`"
      @confirm="doDelete" @cancel="deleteTarget = null" />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api/index.js'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const folders = ref([])
const scanning = ref(false)
const scanProgress = ref('')
const processingName = ref(null)
const deleteTarget = ref(null)

onMounted(() => { loadFolders(); checkScanStatus() })

async function loadFolders() {
  try { folders.value = await api.getFolders() } catch (e) { console.error(e) }
}

async function checkScanStatus() {
  try {
    const s = await api.getScanStatus()
    if (s.active) {
      scanning.value = true
      scanProgress.value = `${s.progress} ${s.current} (刷新页面查看结果)`
    }
  } catch (e) {}
}

async function scanOne(folder) {
  processingName.value = folder.name
  try {
    if (folder.scanned) {
      await api.scanFolder(folder.id)
    } else {
      const res = await api.scanFolderByName(folder.name)
      if (res.id) {
        folder.id = res.id
        folder.scanned = true
      }
    }
    await loadFolders()
  } catch (e) { alert(`扫描失败: ${e.message}`) }
  finally { processingName.value = null }
}

async function scanAll() {
  scanning.value = true
  scanProgress.value = '启动后台扫描...'
  try {
    await api.scanAll()  // 立即返回，扫描在后台线程运行
    scanProgress.value = '扫描进行中，刷新页面查看结果'
    // 定时刷新状态
    const intv = setInterval(async () => {
      try {
        const s = await api.getScanStatus()
        if (!s.active) {
          clearInterval(intv)
          scanning.value = false
          scanProgress.value = ''
          await loadFolders()
        } else {
          scanProgress.value = `${s.progress} ${s.current} (后台运行中...)`
        }
      } catch { clearInterval(intv); scanning.value = false }
    }, 3000)
  } catch (e) {
    alert('启动扫描失败: ' + e.message)
    scanning.value = false
    scanProgress.value = ''
  }
}

async function cancelScan() {
  try { await api.cancelScan() } catch (e) {}
  scanning.value = false
  processingId.value = null
}

function confirmDelete(folder) {
  deleteTarget.value = folder
}

async function doDelete() {
  try {
    await api.deleteFolder(deleteTarget.value.id)
    deleteTarget.value = null
    await loadFolders()
  } catch (e) { alert('删除失败: ' + e.message) }
}
</script>

<style scoped>
.toolbar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 24px; }
.toolbar h2 { font-size: 22px; font-weight: 600; }
.toolbar-actions { display: flex; gap: 10px; align-items: center; }
.btn { padding: 8px 20px; background: #4fc3f7; color: #000; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn:hover:not(:disabled) { background: #81d4fa; }
.btn-cancel { background: #f44336; color: #fff; }
.btn-cancel:hover { background: #d32f2f; }
.movie-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 20px; }
.movie-card-wrapper { position: relative; }
.movie-card-wrapper.scanning { outline: 2px solid #4fc3f7; border-radius: 10px; }
.movie-card { cursor: pointer; border-radius: 10px; overflow: hidden; background: #1a1a1a; border: 1px solid #2a2a2a; transition: border-color 0.2s; }
.movie-card:hover { border-color: #4fc3f7; }
.card-cover { width: 100%; aspect-ratio: 3/4; overflow: hidden; background: #222; }
.card-cover img { width: 100%; height: 100%; object-fit: cover; }
.placeholder-cover { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; color: #666; font-size: 14px; }
.card-info { padding: 12px; }
.card-info h3 { font-size: 15px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.card-info p { font-size: 12px; color: #888; margin-top: 4px; }
.card-actions { position: absolute; top: 6px; right: 6px; display: flex; gap: 6px; align-items: center; opacity: 0; transition: opacity 0.2s; }
.movie-card-wrapper:hover .card-actions { opacity: 1; }
.btn-scan { padding: 4px 10px; background: rgba(79, 195, 247, 0.85); color: #000; border: none; border-radius: 4px; cursor: pointer; font-size: 11px; white-space: nowrap; }
.btn-scan:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-scan:hover:not(:disabled) { background: #4fc3f7; }
.btn-delete { width: 24px; height: 24px; border: none; border-radius: 50%; background: rgba(0,0,0,0.7); color: #f44336; font-size: 16px; cursor: pointer; display: flex; align-items: center; justify-content: center; }
.empty-state { grid-column: 1 / -1; text-align: center; padding: 60px 20px; color: #666; }
</style>
