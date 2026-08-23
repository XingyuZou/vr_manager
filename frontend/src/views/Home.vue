<template>
  <div>
    <nav class="breadcrumbs" v-if="breadcrumbs.length">
      <template v-for="(crumb, i) in breadcrumbs" :key="crumb.path">
        <a v-if="i < breadcrumbs.length - 1" class="crumb-link" @click="goBreadcrumb(crumb)">{{ crumb.name }}</a>
        <span v-else class="crumb-current">{{ crumb.name }}</span>
        <span v-if="i < breadcrumbs.length - 1" class="crumb-sep">/</span>
      </template>
    </nav>

    <div class="toolbar">
      <h2>{{ currentName || '电影列表' }}</h2>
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
        <button class="btn btn-secondary" @click="toggleMulti" :class="{ active: multiSelect }">
          {{ multiSelect ? '取消多选' : '多选' }}
        </button>
        <button v-if="multiSelect && selectedIds.length" class="btn" @click="openBatchMove">
          移动到(选中 {{ selectedIds.length }} 个)
        </button>
      </div>
    </div>
    <div class="movie-grid">
      <!-- 子目录卡片（不含视频的目录） -->
      <div v-for="entry in dirEntries" :key="entry.path" class="movie-card-wrapper">
        <div class="movie-card dir-card" @click="enterDir(entry)">
          <div class="card-cover dir-cover" :style="{ aspectRatio: coverAspectRatio }">
            <img v-if="entry.cover" :src="api.getDirCoverUrl(entry.cover)" loading="lazy" />
            <span v-else class="dir-icon">📁</span>
          </div>
          <div class="card-info">
            <h3>{{ entry.name }}</h3>
            <p>{{ entry.movie_count }} 部影片<span v-if="entry.dir_count"> · {{ entry.dir_count }} 个文件夹</span></p>
          </div>
        </div>
      </div>

      <!-- 电影海报卡（直接含视频的目录） -->
      <div v-for="folder in movieEntries" :key="folder.path" class="movie-card-wrapper"
           :class="{ unscanned: !folder.scanned, selected: isSelected(folder.id) }">
        <div class="movie-card" @click="onCardClick(folder)">
          <span v-if="multiSelect" class="select-check">{{ isSelected(folder.id) ? '✓' : '' }}</span>
          <div class="card-cover" :style="{ aspectRatio: coverAspectRatio }">
            <img v-if="folder.cover_image" :src="api.getCoverUrl(folder.cover_image)" />
            <div v-else class="placeholder-cover">
              <span v-if="folder.scanned">{{ folder.video_count }} 个视频</span>
              <span v-else>未扫描</span>
            </div>
            <span v-if="folder.video_type" class="type-badge clickable"
                  :class="folder.video_type === 'lr180' ? 'type-vr' : 'type-2d'"
                  @click.stop="toggleTypeMenu(folder.path)" :title="`视频类型: ${typeLabel(folder.video_type)}`">
              {{ folder.video_type === 'lr180' ? 'LR180' : '2D' }}{{ folder.video_type_manual ? '' : '·自动' }} ▾
            </span>
            <div v-if="openTypeMenu === folder.path" class="type-menu" @click.stop>
              <button class="type-opt" :class="{ checked: !folder.video_type_manual }"
                      @click="selectType(folder, null)">自动检测</button>
              <button class="type-opt" :class="{ checked: folder.video_type === 'lr180' && folder.video_type_manual }"
                      @click="selectType(folder, 'lr180')">LR180</button>
              <button class="type-opt" :class="{ checked: folder.video_type === '2d' && folder.video_type_manual }"
                      @click="selectType(folder, '2d')">2D</button>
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
          <button class="btn-scan" @click.stop="scanOne(folder)" :disabled="queuedPaths.has(folder.path)">
            {{ queuedPaths.has(folder.path) ? '已加入队列' : '生成预览' }}
          </button>
          <div class="dropdown" @click.stop>
            <button class="btn-dropdown" @click="toggleMenu(folder.path)">▾</button>
            <div v-if="openMenu === folder.path" class="dropdown-menu">
              <button class="menu-item" @click="openMove(folder); openMenu = null">
                <span class="mi-icon">📂</span>移动到...
              </button>
              <button class="menu-item" @click="fetchMeta(folder); openMenu = null"
                      :disabled="fetchingMeta === folder.id">
                <span class="mi-icon">📡</span>{{ fetchingMeta === folder.id ? '拉取中...' : '拉取元数据' }}
              </button>
              <template v-if="folder.scanned">
                <div class="menu-divider"></div>
                <button class="menu-item" @click="clearPreviews(folder); openMenu = null">
                  <span class="mi-icon">🧹</span>清理预览图
                </button>
              </template>
              <div class="menu-divider"></div>
              <button class="menu-item danger" @click="confirmDelete(folder); openMenu = null">
                <span class="mi-icon">🗑</span>删除
              </button>
            </div>
          </div>
        </div>
      </div>

      <div v-if="entries.length === 0" class="empty-state">
        当前目录为空。
      </div>
    </div>

    <ConfirmDialog v-if="deleteTarget" :title="`删除 ${deleteTarget.name}`"
      :message="`将永久删除 NAS 上的源文件及所有预览图，不可恢复。`"
      @confirm="doDelete" @cancel="deleteTarget = null" />

    <MoveDialog v-if="moveTarget" :folderIds="moveTarget.ids" :folderName="moveTarget.name"
      @close="closeMove" @moved="onMoved" />
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api/index.js'
import MoveDialog from '../components/MoveDialog.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const route = useRoute()
const router = useRouter()

const entries = ref([])          // 当前目录条目（kind: dir / movie）
const breadcrumbs = ref([])
const currentName = ref('')
const currentPath = ref('')      // 当前目录相对路径（'' = 根）
const searchQuery = ref('')
const sortKey = ref(sessionStorage.getItem('homeSortKey') || 'name-asc')
const queuedPaths = ref(new Set())
const hasActiveTask = ref(false)
const deleteTarget = ref(null)
const refreshDisk = inject('refreshDisk', () => {})
const fetchingMeta = ref(null)
const openMenu = ref(null)
const openTypeMenu = ref(null)
const moveTarget = ref(null)
const multiSelect = ref(false)
const selectedIds = ref([])
function toggleMenu(path) { openMenu.value = openMenu.value === path ? null : path; openTypeMenu.value = null }
function toggleTypeMenu(path) { openTypeMenu.value = openTypeMenu.value === path ? null : path; openMenu.value = null }
async function selectType(folder, type) {
  openTypeMenu.value = null
  await setVideoType(folder, type)
}
function toggleMulti() { multiSelect.value = !multiSelect.value; selectedIds.value = [] }
function isSelected(id) { return selectedIds.value.includes(id) }
function toggleSelect(folder) {
  const i = selectedIds.value.indexOf(folder.id)
  if (i >= 0) selectedIds.value.splice(i, 1)
  else selectedIds.value.push(folder.id)
}
function onCardClick(folder) {
  if (multiSelect.value) { toggleSelect(folder); return }
  if (folder.scanned) router.push(`/folder/${folder.id}`)
}
const renderWidth = ref(1920)
const renderHeight = ref(1080)
const coverAspectRatio = computed(() => `${renderWidth.value} / ${renderHeight.value}`)

const dirEntries = computed(() => sortedEntries.value.filter(e => e.kind === 'dir'))
const movieEntries = computed(() => sortedEntries.value.filter(e => e.kind === 'movie'))

const sortedEntries = computed(() => {
  const q = searchQuery.value.toLowerCase().trim()
  let list = entries.value
  if (q) {
    list = list.filter(e => {
      if (e.name.toLowerCase().includes(q)) return true
      if (e.kind !== 'movie') return false
      if (e.video_code && e.video_code.toLowerCase().includes(q)) return true
      // 新表 actors
      if (e.actors?.length) {
        return e.actors.some(a =>
          a.name.toLowerCase().includes(q) ||
          (a.aliases || []).some(al => al.toLowerCase().includes(q))
        )
      }
      // 旧 metadata 兜底
      const meta = e.metadata
      if (!meta?.performers) return false
      return meta.performers.some(p =>
        p.name.toLowerCase().includes(q) ||
        (p.aliases || []).some(al => al.toLowerCase().includes(q))
      )
    })
  }
  list = [...list]
  const [field, order] = sortKey.value.split('-')
  const dirFirst = (a, b) => (a.kind === b.kind ? 0 : a.kind === 'dir' ? -1 : 1)
  if (field === 'name') {
    list.sort((a, b) => dirFirst(a, b) || a.name.localeCompare(b.name) * (order === 'asc' ? 1 : -1))
  } else {
    list.sort((a, b) => {
      const da = a.mtime || 0
      const db = b.mtime || 0
      return dirFirst(a, b) || (da - db) * (order === 'asc' ? 1 : -1)
    })
  }
  return list
})

function enterDir(entry) {
  window.scrollTo(0, 0)
  router.push({ query: { ...route.query, dir: entry.path } })
}

function goBreadcrumb(crumb) {
  window.scrollTo(0, 0)
  router.push({ query: { ...route.query, dir: crumb.path } })
}

watch(() => route.query.dir, async (dir) => {
  currentPath.value = dir || ''
  await loadFolders()
}, { immediate: true })

function scrollKey() { return currentPath.value || 'root' }

function restoreScroll() {
  const key = 'homeScrollY_' + scrollKey()
  const saved = sessionStorage.getItem(key)
  if (saved) {
    // 等数据渲染完再滚，否则高度不足滚不到
    requestAnimationFrame(() => {
      window.scrollTo(0, parseInt(saved))
      sessionStorage.removeItem(key)
    })
  }
}

onBeforeUnmount(() => {
  sessionStorage.setItem('homeScrollY_' + scrollKey(), window.scrollY)
  sessionStorage.setItem('homeSortKey', sortKey.value)
})

onMounted(async () => {
  api.getConfig().then(c => {
    if (c?.render?.width) renderWidth.value = c.render.width
    if (c?.render?.height) renderHeight.value = c.render.height
  }).catch(() => {})
  refreshQueue()
})

async function loadFolders() {
  try {
    const res = await api.getFolders(currentPath.value)
    breadcrumbs.value = res.breadcrumbs || []
    currentName.value = res.name || ''
    entries.value = res.entries || []
    // 数据渲染完后恢复到该目录保存的滚动位置
    await nextTick()
    restoreScroll()
  } catch (e) {
    console.error(e)
    // 目录不存在/非法 → 回根目录
    if (currentPath.value) {
      const q = { ...route.query }
      delete q.dir
      router.replace({ query: q })
    } else {
      breadcrumbs.value = []
      currentName.value = ''
      entries.value = []
    }
  }
}

async function refreshQueue() {
  try {
    const s = await api.getScanStatus()
    hasActiveTask.value = s.active || (s.queue && s.queue.length > 0)
    queuedPaths.value = new Set((s.queue || []).map(t => t.path).filter(Boolean))
  } catch (e) {}
}

async function scanOne(folder) {
  queuedPaths.value.add(folder.path)
  try {
    if (folder.scanned) {
      await api.scanFolder(folder.id)
    } else {
      await api.scanFolderByPath(folder.path)
    }
  } catch (e) { alert(`提交失败: ${e.message}`); queuedPaths.value.delete(folder.path) }
}

async function scanAll() {
  try {
    await api.scanAll()
    queuedPaths.value.add('__all__')
    hasActiveTask.value = true
  } catch (e) { alert(`提交失败: ${e.message}`) }
}

async function clearPreviews(folder) {
  try {
    await api.clearPreviews(folder.id)
    await loadFolders()
  } catch (e) { alert('清理预览失败: ' + e.message) }
}

function typeLabel(type) {
  return type === 'lr180' ? 'LR180' : type === '2d' ? '2D' : type
}

async function setVideoType(folder, type) {
  try {
    await api.setVideoType(folder.id, type)
    await loadFolders()
  } catch (e) { alert('设置视频类型失败: ' + e.message) }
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

function openMove(folder) {
  moveTarget.value = { ids: [folder.id], name: folder.name }
}

function openBatchMove() {
  if (!selectedIds.value.length) return
  moveTarget.value = { ids: [...selectedIds.value], name: null }
}

function closeMove() {
  moveTarget.value = null
  multiSelect.value = false
  selectedIds.value = []
}

async function onMoved() {
  await loadFolders()
  closeMove()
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
.breadcrumbs { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin-bottom: 12px; font-size: 13px; }
.crumb-link { color: #4fc3f7; cursor: pointer; text-decoration: none; }
.crumb-link:hover { text-decoration: underline; }
.crumb-current { color: #ccc; }
.crumb-sep { color: #555; margin: 0 2px; }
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
.movie-card-wrapper.selected { outline: 2px solid #4fc3f7; border-radius: 10px; }
.select-check { position: absolute; top: 8px; right: 8px; z-index: 3; width: 24px; height: 24px; border-radius: 50%; background: #4fc3f7; color: #000; display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 15px; }
.movie-card { cursor: pointer; border-radius: 10px; overflow: hidden; background: #1a1a1a; border: 1px solid #2a2a2a; transition: border-color 0.2s; }
.movie-card:hover { border-color: #4fc3f7; }
.card-cover { position: relative; width: 100%; overflow: hidden; background: #222; }
.card-cover img { width: 100%; height: 100%; object-fit: cover; }
.placeholder-cover { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; color: #666; font-size: 14px; }
/* 子目录卡片 */
.dir-card:hover { border-color: #888; }
.dir-cover { display: flex; align-items: center; justify-content: center; background: linear-gradient(160deg, #1c1c1c, #262626); border-bottom: 1px solid #2a2a2a; }
.dir-icon { font-size: 56px; opacity: 0.8; }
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
.dropdown-menu { position: absolute; top: 100%; right: 0; margin-top: 4px; background: #1a1a1a; border: 1px solid #444; border-radius: 6px; overflow: hidden; z-index: 10; min-width: 150px; }
.dropdown-menu .menu-item { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 12px; background: none; border: none; color: #ddd; font-size: 13px; cursor: pointer; text-align: left; white-space: nowrap; }
.dropdown-menu .menu-item:hover { background: #333; }
.dropdown-menu .menu-item:disabled { opacity: 0.45; cursor: default; }
.dropdown-menu .menu-item.danger { color: #ef5350; }
.dropdown-menu .mi-icon { font-size: 14px; }
.menu-divider { height: 1px; background: #333; margin: 4px 0; }
.type-badge { position: absolute; top: 6px; left: 6px; font-size: 10px; padding: 2px 8px; border-radius: 4px; font-weight: 600; z-index: 2; }
.type-badge.clickable { cursor: pointer; }
.type-badge.clickable:hover { filter: brightness(1.15); }
.type-menu { position: absolute; top: 26px; left: 6px; z-index: 11; background: #1a1a1a; border: 1px solid #444; border-radius: 6px; overflow: hidden; min-width: 96px; box-shadow: 0 4px 12px rgba(0,0,0,0.4); }
.type-opt { display: block; width: 100%; padding: 7px 12px; background: none; border: none; color: #ddd; font-size: 12px; cursor: pointer; text-align: left; white-space: nowrap; }
.type-opt:hover { background: #333; }
.type-opt.checked { color: #4fc3f7; }
.type-vr { background: rgba(79, 195, 247, 0.85); color: #000; }
.type-2d { background: rgba(255, 152, 0, 0.85); color: #000; }
.empty-state { grid-column: 1 / -1; text-align: center; padding: 60px 20px; color: #666; }
</style>
