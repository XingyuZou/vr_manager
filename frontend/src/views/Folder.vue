<template>
  <div>
    <div class="toolbar">
      <button class="back-btn" @click="goBack">← 返回</button>
      <h2>{{ folder.name }}</h2>
      <span v-if="folder.rel_path" class="folder-rel-path" :title="folder.path">{{ folder.rel_path }}</span>
      <span v-if="folder.video_code" class="video-code">{{ folder.video_code }}</span>

      <div class="type-selector">
        <select v-model="videoTypeSelect" class="type-select" @change="setVideoType">
          <option :value="null">自动检测</option>
          <option value="lr180">LR180</option>
          <option value="2d">2D</option>
        </select>
        <span v-if="folder.video_type && !folder.video_type_manual" class="type-auto-hint">
          自动（{{ folder.video_type === 'lr180' ? 'LR180' : '2D' }}）
        </span>
      </div>

      <button class="btn" @click="scan" :disabled="scanning">
        {{ scanning ? '处理中...' : '重新扫描' }}
      </button>
      <button class="btn btn-secondary" @click="openMove">移动到</button>
    </div>

    <div v-if="folder.subdirs?.length" class="subdirs-bar">
      <span class="subdirs-label">子文件夹</span>
      <a v-for="s in folder.subdirs" :key="s" class="subdir-chip" @click="openSubdir(s)">{{ s }}</a>
    </div>

    <div v-if="folder.metadata || folder.actors?.length" class="meta-section">
      <img v-if="folder.metadata?.cover" :src="api.getMetadataUrl(folder.metadata.cover)" class="meta-cover" />
      <div class="meta-info">
        <h3 v-if="folder.metadata?.title">{{ folder.metadata.title }}</h3>
        <p v-if="folder.metadata?.studio || folder.metadata?.date" class="meta-sub">
          {{ folder.metadata.studio }} {{ folder.metadata.date }}
        </p>
        <div v-if="folder.actors?.length" class="meta-performers">
          <div v-for="a in folder.actors" :key="a.id" class="meta-performer">
            <img v-if="a.avatar" :src="api.getMetadataUrl(a.avatar)" class="meta-avatar" />
            <div>
              <div class="meta-perf-name">{{ a.name }}</div>
              <div v-if="a.aliases?.length" class="meta-perf-aliases">
                {{ a.aliases.slice(0, 5).join(' / ') }}
              </div>
            </div>
          </div>
        </div>
        <div v-else-if="folder.metadata?.performers?.length" class="meta-performers">
          <div v-for="p in folder.metadata.performers" :key="p.name" class="meta-performer">
            <img v-if="folder.metadata.avatars?.[p.name]"
                 :src="api.getMetadataUrl(folder.metadata.avatars[p.name])" class="meta-avatar" />
            <div>
              <div class="meta-perf-name">{{ p.name }}</div>
              <div v-if="p.aliases?.length" class="meta-perf-aliases">
                {{ p.aliases.slice(0, 5).join(' / ') }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="video-list">
      <div v-for="video in folder.videos" :key="video.id" class="video-item">
        <div class="video-header" @click="toggleVideo(video)">
          <span class="expand-icon">{{ expandedVideos.has(video.id) ? '▼' : '▶' }}</span>
          <div class="video-meta">
            <span class="video-name">{{ video.filename }}</span>
            <span class="video-duration">{{ formatDuration(video.duration) }}</span>
            <span class="video-size">{{ formatSize(video.file_size) }}</span>
            <span class="preview-badge" v-if="video.preview_count">{{ video.preview_count }} 张预览</span>
            <span class="preview-badge empty" v-else>未处理</span>
          </div>
        </div>

        <div v-if="expandedVideos.has(video.id)" class="preview-grid">
          <div v-for="preview in video.previews" :key="preview.id" class="preview-thumb"
               @click="openLightbox(video, preview)">
            <img :src="getPreviewUrl(preview.id)" loading="lazy" />
            <div class="thumb-actions">
              <button class="btn-thumb-cover" :class="{ done: coverDoneId === preview.id }"
                      :disabled="coverLoadingId === preview.id"
                      :title="coverDoneId === preview.id ? '已设为封面 ✓' : '设为封面'"
                      @click.stop="setCoverFromThumb(preview)">
                {{ coverDoneId === preview.id ? '✓' : coverLoadingId === preview.id ? '…' : '★' }}
              </button>
              <button class="btn-thumb-folder" :class="{ done: folderThumbDoneId === preview.id }"
                      :disabled="folderThumbLoadingId === preview.id"
                      :title="folderThumbDoneId === preview.id ? '已设文件夹缩略图 ✓' : '设为文件夹缩略图'"
                      @click.stop="openDirThumbDialog(preview)">
                {{ folderThumbDoneId === preview.id ? '✓' : folderThumbLoadingId === preview.id ? '…' : '📥' }}
              </button>
            </div>
            <span class="preview-label">{{ preview.type }}</span>
          </div>
          <div v-if="!video.previews || video.previews.length === 0" class="no-previews">
            暂无预览图
          </div>
          <button class="btn-delete-video" @click="confirmDeleteVideo(video)">删除此视频</button>
        </div>
      </div>
    </div>

    <Lightbox v-if="lightboxVideo" :video="lightboxVideo" :preview="lightboxPreview"
      :allPreviews="lightboxVideo.previews" :folderId="folder.id"
      :videoType="folder.video_type || 'lr180'"
      @close="lightboxVideo = null; lightboxPreview = null"
      @navigate="navigateLightbox" @coverSet="onCoverSet" />

    <ConfirmDialog v-if="deleteTarget" :title="`删除 ${deleteTarget.filename}`"
      message="将永久删除 NAS 上的源文件及预览图，不可恢复。"
      @confirm="doDeleteVideo" @cancel="deleteTarget = null" />

    <MoveDialog v-if="moveTarget" :folderId="folder.id" :folderName="folder.name"
      @close="moveTarget = false" @moved="onMoved" />

    <DirThumbDialog v-if="dirThumbPreviewId" :previewId="dirThumbPreviewId"
      @close="dirThumbPreviewId = null" @set="onFolderThumbSet" />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/index.js'
import Lightbox from '../components/Lightbox.vue'
import DirThumbDialog from '../components/DirThumbDialog.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import MoveDialog from '../components/MoveDialog.vue'
import { formatDuration } from '../utils/format.js'

const props = defineProps({ id: String })
const router = useRouter()
const folder = ref({ name: '', videos: [] })
const previewVersion = ref(0)

function onCoverSet() {
  previewVersion.value++
  loadFolder()
}
const scanning = ref(false)
const moveTarget = ref(false)
const expandedVideos = ref(new Set())
const lightboxVideo = ref(null)
const lightboxPreview = ref(null)
const deleteTarget = ref(null)
const coverLoadingId = ref(null)
const coverDoneId = ref(null)
const folderThumbLoadingId = ref(null)
const folderThumbDoneId = ref(null)
const dirThumbPreviewId = ref(null)
const videoTypeSelect = ref(null)

onMounted(async () => {
  await loadFolder()
  // 只默认展开第一个有预览的视频，避免一次性并发加载全部预览缩略图（多视频时量大，看图会卡）
  const first = folder.value.videos?.find(v => v.preview_count)
  if (first) expandedVideos.value.add(first.id)
})

async function loadFolder() {
  try {
    folder.value = await api.getFolder(props.id)
    // 自动检测模式下下拉显示"自动"，手动模式显示用户指定值
    videoTypeSelect.value = folder.value.video_type_manual ? folder.value.video_type : null
  } catch (e) { console.error(e) }
}

async function setVideoType() {
  try {
    const res = await api.setVideoType(folder.value.id, videoTypeSelect.value)
    folder.value.video_type = res.video_type
    folder.value.video_type_manual = res.video_type_manual
    videoTypeSelect.value = res.video_type_manual ? res.video_type : null
  } catch (e) {
    alert('设置视频类型失败: ' + e.message)
    videoTypeSelect.value = folder.value.video_type_manual ? folder.value.video_type : null
  }
}

async function scan() {
  scanning.value = true
  try {
    await api.scanFolder(props.id)
    await loadFolder()
  } catch (e) { alert('扫描失败: ' + e.message) }
  finally { scanning.value = false }
}

function openMove() {
  moveTarget.value = true
}

function onMoved() {
  // 移动成功后返回首页/刷新，让新位置生效
  router.push('/')
}

function goBack() {
  const rel = folder.value.rel_path || ''
  if (rel) {
    const parts = rel.split('/')
    parts.pop()               // 去掉自身，得到它所在目录
    const parent = parts.join('/')
    router.push({ path: '/', query: { dir: parent } })
  } else {
    router.push({ path: '/' })
  }
}

function openSubdir(name) {
  const base = folder.value.rel_path || ''
  router.push({ path: '/', query: { dir: base ? `${base}/${name}` : name } })
}

function toggleVideo(video) {
  if (expandedVideos.value.has(video.id)) {
    expandedVideos.value.delete(video.id)
  } else {
    expandedVideos.value.add(video.id)
  }
}

function getPreviewUrl(id) {
  const base = api.getThumbnailUrl(id)   // 预览网格用缩略图（省流量），详情大图走 Lightbox 原图
  return previewVersion.value ? `${base}?v=${previewVersion.value}` : base
}

function openLightbox(video, preview) {
  lightboxVideo.value = video
  lightboxPreview.value = preview
}

function navigateLightbox(direction) {
  const previews = lightboxVideo.value.previews
  const idx = previews.indexOf(lightboxPreview.value)
  const newIdx = (idx + direction + previews.length) % previews.length
  lightboxPreview.value = previews[newIdx]
}

function formatSize(bytes) {
  if (!bytes) return ''
  const gb = bytes / (1024 * 1024 * 1024)
  return gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${(bytes / (1024 * 1024)).toFixed(0)} MB`
}

// 打开文件夹选择器，为所选文件夹设置缩略图（用当前这张预览图）
function openDirThumbDialog(preview) {
  dirThumbPreviewId.value = preview.id
}

function onFolderThumbSet() {
  // 对话框已设置成功，重置按钮状态
  if (dirThumbPreviewId.value) {
    folderThumbDoneId.value = dirThumbPreviewId.value
    setTimeout(() => {
      folderThumbDoneId.value = null
    }, 1500)
  }
  dirThumbPreviewId.value = null
  loadFolder()
}

async function setCoverFromThumb(preview) {
  coverLoadingId.value = preview.id
  try {
    await api.setCover(folder.value.id, String(preview.id))
    coverDoneId.value = preview.id
    setTimeout(() => { coverDoneId.value = null }, 1500)
    await loadFolder()
  } catch (e) { alert('设置封面失败') }
  finally { coverLoadingId.value = null }
}

function confirmDeleteVideo(video) {
  deleteTarget.value = video
}

async function doDeleteVideo() {
  try {
    await api.deleteVideo(deleteTarget.value.id)
    deleteTarget.value = null
    await loadFolder()
  } catch (e) { alert('删除失败: ' + e.message) }
}
</script>

<style scoped>
.meta-section { display: flex; gap: 20px; padding: 16px; border: 1px solid #2a2a2a; border-radius: 10px; background: #1a1a1a; margin-bottom: 20px; }
.meta-cover { width: 200px; aspect-ratio: 2/3; object-fit: cover; border-radius: 6px; flex-shrink: 0; }
.meta-info h3 { font-size: 16px; margin: 0 0 4px; }
.meta-sub { font-size: 13px; color: #888; margin: 0 0 10px; }
.meta-performers { display: flex; flex-wrap: wrap; gap: 12px; }
.meta-performer { display: flex; align-items: center; gap: 6px; }
.meta-avatar { width: 56px; height: 56px; border-radius: 50%; object-fit: cover; }
.meta-perf-name { font-size: 14px; }
.meta-perf-aliases { font-size: 11px; color: #666; margin-top: 2px; }
.toolbar { display: flex; align-items: center; gap: 16px; position: sticky; top: 48px; z-index: 50; background: #0f0f0f; padding-bottom: 12px; margin-bottom: 16px; }
.toolbar h2 { font-size: 20px; flex: 1; }
.folder-rel-path { font-size: 12px; color: #666; font-family: monospace; white-space: nowrap; }
.subdirs-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
.subdirs-label { font-size: 12px; color: #888; }
.subdir-chip { padding: 4px 12px; background: #1a1a1a; border: 1px solid #444; border-radius: 6px; color: #4fc3f7; font-size: 12px; cursor: pointer; text-decoration: none; }
.subdir-chip:hover { border-color: #4fc3f7; }
.back-btn { background: none; border: 1px solid #444; color: #ccc; padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: 14px; }
.back-btn:hover { border-color: #888; color: #fff; }
.btn { padding: 8px 20px; background: #4fc3f7; color: #000; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.type-selector { display: flex; align-items: center; gap: 6px; }
.type-select { padding: 6px 10px; background: #1a1a1a; color: #ccc; border: 1px solid #444; border-radius: 6px; font-size: 13px; cursor: pointer; }
.type-select:focus { outline: none; border-color: #4fc3f7; }
.type-auto-hint { font-size: 11px; color: #888; white-space: nowrap; }
.video-list { display: flex; flex-direction: column; gap: 8px; }
.video-item { border: 1px solid #2a2a2a; border-radius: 8px; overflow: hidden; background: #1a1a1a; }
.video-header { display: flex; align-items: center; gap: 12px; padding: 14px 16px; cursor: pointer; user-select: none; }
.video-header:hover { background: #222; }
.expand-icon { color: #888; font-size: 12px; width: 16px; }
.video-meta { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; flex: 1; }
.video-name { font-size: 14px; font-weight: 500; }
.video-duration, .video-size { font-size: 12px; color: #888; }
.preview-badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #2e7d32; color: #a5d6a7; }
.preview-badge.empty { background: #555; color: #999; }
.preview-grid { display: flex; flex-wrap: wrap; gap: 10px; padding: 12px 16px 16px; border-top: 1px solid #2a2a2a; }
.preview-thumb { width: 160px; cursor: pointer; position: relative; border-radius: 6px; overflow: hidden; border: 1px solid #333; transition: border-color 0.2s; }
.preview-thumb:hover { border-color: #4fc3f7; }
.preview-thumb img { width: 100%; aspect-ratio: 16/10; object-fit: cover; display: block; }
.preview-label { position: absolute; bottom: 4px; left: 4px; font-size: 10px; padding: 1px 6px; border-radius: 4px; background: rgba(0,0,0,0.7); color: #ccc; }
.video-code { font-size: 13px; color: #888; background: #222; padding: 2px 10px; border-radius: 4px; font-family: monospace; }

.no-previews { width: 100%; color: #666; font-size: 13px; padding: 20px 0; text-align: center; }
.preview-thumb { position: relative; }
.thumb-actions { position: absolute; top: 4px; right: 4px; display: flex; gap: 4px; opacity: 0; transition: opacity 0.2s; z-index: 2; }
.preview-thumb:hover .thumb-actions { opacity: 1; }
.btn-thumb-cover, .btn-thumb-folder { width: 24px; height: 22px; display: flex; align-items: center; justify-content: center; padding: 0; background: rgba(0,0,0,0.75); color: #4fc3f7; border: 1px solid rgba(79,195,247,0.4); border-radius: 4px; cursor: pointer; font-size: 12px; line-height: 1; }
.btn-thumb-cover:hover, .btn-thumb-folder:hover { background: #4fc3f7; color: #000; }
.btn-thumb-cover:disabled, .btn-thumb-folder:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-thumb-cover.done, .btn-thumb-folder.done { background: rgba(46,125,50,0.8); color: #a5d6a7; border-color: #2e7d32; }
.btn-delete-video { margin-top: 8px; padding: 6px 16px; background: none; border: 1px solid #f44336; color: #f44336; border-radius: 6px; cursor: pointer; font-size: 12px; }
.btn-delete-video:hover { background: #f44336; color: #fff; }
</style>
