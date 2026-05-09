<template>
  <div>
    <div class="toolbar">
      <h2>电影列表</h2>
      <div class="toolbar-actions">
        <input v-model="searchQuery" class="search-input" placeholder="搜索文件夹..." />
        <select v-model="sortKey" class="sort-select">
          <option value="name-asc">名称 ↑</option>
          <option value="name-desc">名称 ↓</option>
          <option value="date-desc">日期 ↓</option>
          <option value="date-asc">日期 ↑</option>
        </select>
        <router-link to="/tasks" class="btn btn-secondary" v-if="hasActiveTask">查看任务进度</router-link>
        <button class="btn" @click="scanAll">扫描全部新视频</button>
        <button class="btn btn-secondary" @click="fetchAllMeta">拉取元数据</button>
      </div>
    </div>
    <div class="movie-grid">
      <div v-for="folder in sortedFolders" :key="folder.name" class="movie-card-wrapper"
           :class="{ unscanned: !folder.scanned }">
        <div class="movie-card" @click="folder.scanned && $router.push(`/folder/${folder.id}`)">
          <div class="card-cover" :style="{ aspectRatio: coverAspectRatio }">
            <img v-if="folder.cover_image" :src="api.getCoverUrl(folder.cover_image)" />
            <div v-else class="placeholder-cover">
              <span v-if="folder.scanned">{{ folder.video_count }} 个视频</span>
              <span v-else>未扫描</span>
            </div>
          </div>
          <div class="card-info">
            <h3>{{ folder.name }}</h3>
            <p v-if="folder.video_code" class="card-code">{{ folder.video_code }}</p>
            <p v-if="folder.scanned">{{ folder.video_count }} 个视频</p>
            <p v-else class="unscanned-hint">点击"生成预览"开始</p>
            <div v-if="folder.actors?.length" class="card-performers">
              <span v-for="a in folder.actors" :key="a.id" class="performer-tag">{{ a.name }}</span>
            </div>
            <div v-else-if="folder.metadata?.performers?.length" class="card-performers">
              <span v-for="p in folder.metadata.performers" :key="p.name" class="performer-tag">{{ p.name }}</span>
            </div>
          </div>
        </div>
        <div class="card-actions">
          <button class="btn-scan" @click.stop="scanOne(folder)" :disabled="queuedNames.has(folder.name)">
            {{ queuedNames.has(folder.name) ? '已加入队列' : '生成预览' }}
          </button>
          <div v-if="folder.scanned" class="dropdown" @click.stop>
            <button class="btn-dropdown" @click="toggleMenu(folder.name)">▾</button>
            <div v-if="openMenu === folder.name" class="dropdown-menu">
              <button @click="clearPreviews(folder); openMenu = null">清理预览图</button>
              <button @click="fetchMeta(folder)" :disabled="fetchingMeta === folder.id">
                {{ fetchingMeta === folder.id ? '拉取中...' : '拉取元数据' }}
              </button>
            </div>
          </div>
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
import { ref, computed, onMounted, onBeforeUnmount, nextTick, inject } from 'vue'
import { api } from '../api/index.js'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const folders = ref([])
const searchQuery = ref('')
const sortKey = ref(sessionStorage.getItem('homeSortKey') || 'name-asc')
const queuedNames = ref(new Set())
const hasActiveTask = ref(false)
const deleteTarget = ref(null)
const refreshDisk = inject('refreshDisk', () => {})
const fetchingMeta = ref(null)
const openMenu = ref(null)
function toggleMenu(name) { openMenu.value = openMenu.value === name ? null : name }
const renderWidth = ref(1920)
const renderHeight = ref(1080)
const coverAspectRatio = computed(() => `${renderWidth.value} / ${renderHeight.value}`)

const sortedFolders = computed(() => {
  const q = searchQuery.value.toLowerCase().trim()
  let list = folders.value
  if (q) {
    list = list.filter(f => {
      if (f.name.toLowerCase().includes(q)) return true
      // 新表 actors
      if (f.actors?.length) {
        return f.actors.some(a =>
          a.name.toLowerCase().includes(q) ||
          (a.aliases || []).some(al => al.toLowerCase().includes(q))
        )
      }
      // 旧 metadata 兜底
      const meta = f.metadata
      if (!meta?.performers) return false
      return meta.performers.some(p =>
        p.name.toLowerCase().includes(q) ||
        (p.aliases || []).some(al => al.toLowerCase().includes(q))
      )
    })
  }
  list = [...list]
  const [field, order] = sortKey.value.split('-')
  if (field === 'name') {
    list.sort((a, b) => a.name.localeCompare(b.name) * (order === 'asc' ? 1 : -1))
  } else {
    list.sort((a, b) => {
      const da = a.mtime || 0
      const db = b.mtime || 0
      return (da - db) * (order === 'asc' ? 1 : -1)
    })
  }
  return list
})

onBeforeUnmount(() => {
  sessionStorage.setItem('homeScrollY', window.scrollY)
  sessionStorage.setItem('homeSortKey', sortKey.value)
})

onMounted(async () => {
  const savedY = sessionStorage.getItem('homeScrollY')
  api.getConfig().then(c => {
    if (c?.render?.width) renderWidth.value = c.render.width
    if (c?.render?.height) renderHeight.value = c.render.height
  }).catch(() => {})
  await loadFolders()
  refreshQueue()
  if (savedY) {
    await nextTick()
    window.scrollTo(0, parseInt(savedY))
    sessionStorage.removeItem('homeScrollY')
  }
})

async function loadFolders() {
  try { folders.value = await api.getFolders() } catch (e) { console.error(e) }
}

async function refreshQueue() {
  try {
    const s = await api.getScanStatus()
    hasActiveTask.value = s.active || (s.queue && s.queue.length > 0)
    queuedNames.value = new Set((s.queue || []).map(t => t.name).filter(Boolean))
  } catch (e) {}
}

async function scanOne(folder) {
  queuedNames.value.add(folder.name)
  try {
    if (folder.scanned) {
      await api.scanFolder(folder.id)
    } else {
      await api.scanFolderByName(folder.name)
    }
  } catch (e) { alert(`提交失败: ${e.message}`); queuedNames.value.delete(folder.name) }
}

async function scanAll() {
  try {
    await api.scanAll()
    queuedNames.value.add('__all__')
    hasActiveTask.value = true
  } catch (e) { alert(`提交失败: ${e.message}`) }
}

async function clearPreviews(folder) {
  try {
    await api.clearPreviews(folder.id)
    await loadFolders()
  } catch (e) { alert('清理预览失败: ' + e.message) }
}

async function fetchMeta(folder) {
  fetchingMeta.value = folder.id
  openMenu.value = null
  try {
    await api.fetchMetadata(folder.id)
    await loadFolders()
  } catch (e) { alert('拉取失败: ' + e.message) }
  finally { fetchingMeta.value = null }
}

async function fetchAllMeta() {
  try {
    await api.fetchAllMetadata()
    // 任务入队，去任务页查看进度
  } catch (e) { alert('拉取失败: ' + e.message) }
}

function confirmDelete(folder) {
  deleteTarget.value = folder
}

async function doDelete() {
  try {
    await api.deleteFolder(deleteTarget.value.id)
    deleteTarget.value = null
    await loadFolders()
    refreshDisk()
  } catch (e) { alert('删除失败: ' + e.message) }
}
</script>

<style scoped>
.toolbar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 24px; }
.toolbar h2 { font-size: 22px; font-weight: 600; }
.toolbar-actions { display: flex; gap: 10px; align-items: center; }
.search-input { padding: 6px 12px; background: #1a1a1a; color: #ccc; border: 1px solid #444; border-radius: 6px; font-size: 13px; width: 180px; outline: none; }
.search-input:focus { border-color: #4fc3f7; }
.search-input::placeholder { color: #666; }
.sort-select { padding: 6px 10px; background: #1a1a1a; color: #ccc; border: 1px solid #444; border-radius: 6px; font-size: 13px; cursor: pointer; }
.sort-select:focus { outline: none; border-color: #4fc3f7; }
.btn { padding: 8px 20px; background: #4fc3f7; color: #000; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn:hover:not(:disabled) { background: #81d4fa; }
.btn-secondary { background: #333; color: #4fc3f7; text-decoration: none; display: inline-block; line-height: 1.4; }
.btn-secondary:hover { background: #444; }
.movie-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 20px; }
.movie-card-wrapper { position: relative; }
.movie-card { cursor: pointer; border-radius: 10px; overflow: hidden; background: #1a1a1a; border: 1px solid #2a2a2a; transition: border-color 0.2s; }
.movie-card:hover { border-color: #4fc3f7; }
.card-cover { width: 100%; overflow: hidden; background: #222; }
.card-cover img { width: 100%; height: 100%; object-fit: cover; }
.placeholder-cover { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; color: #666; font-size: 14px; }
.card-info { padding: 12px; }
.card-info h3 { font-size: 15px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.card-info p { font-size: 12px; color: #888; margin-top: 4px; }
.card-code { color: #4fc3f7 !important; font-family: monospace; }
.card-performers { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 6px; }
.performer-tag { font-size: 10px; padding: 1px 6px; border-radius: 4px; background: rgba(79,195,247,0.15); color: #4fc3f7; white-space: nowrap; }
.card-actions { position: absolute; top: 6px; right: 6px; display: flex; gap: 6px; align-items: center; opacity: 0; transition: opacity 0.2s; }
.movie-card-wrapper:hover .card-actions { opacity: 1; }
.btn-scan { padding: 4px 10px; background: rgba(79, 195, 247, 0.85); color: #000; border: none; border-radius: 4px; cursor: pointer; font-size: 11px; white-space: nowrap; }
.btn-scan:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-scan:hover:not(:disabled) { background: #4fc3f7; }
.btn-delete { width: 24px; height: 24px; border: none; border-radius: 50%; background: rgba(0,0,0,0.7); color: #f44336; font-size: 16px; cursor: pointer; display: flex; align-items: center; justify-content: center; }
.unscanned-hint { color: #f9a825; }

.dropdown { position: relative; }
.btn-dropdown { padding: 4px 8px; background: rgba(255,255,255,0.05); color: #888; border: 1px solid #444; border-radius: 4px; cursor: pointer; font-size: 12px; line-height: 1; }
.btn-dropdown:hover { color: #ccc; border-color: #888; }
.dropdown-menu { position: absolute; top: 100%; right: 0; margin-top: 4px; background: #1a1a1a; border: 1px solid #444; border-radius: 6px; overflow: hidden; z-index: 10; min-width: 100px; }
.dropdown-menu button { display: block; width: 100%; padding: 6px 12px; background: none; border: none; color: #ccc; font-size: 11px; cursor: pointer; text-align: left; white-space: nowrap; }
.dropdown-menu button:hover { background: #333; }
.empty-state { grid-column: 1 / -1; text-align: center; padding: 60px 20px; color: #666; }
</style>
