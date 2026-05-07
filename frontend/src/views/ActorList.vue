<template>
  <div>
    <h2 style="margin-bottom: 20px;">演员列表</h2>
    <div class="actor-grid">
      <div v-for="actor in actors" :key="actor.id" class="actor-card-wrapper">
        <div class="actor-card" @click="toggleActor(actor)">
          <div class="actor-avatar">
            <img v-if="actor.avatar_path" :src="api.getActorAvatarUrl(actor.id)" />
            <span v-else>{{ actor.name[0] }}</span>
          </div>
          <div class="actor-info">
            <div class="actor-name" v-if="editingId !== actor.id" @dblclick.stop="startEdit(actor)">
              {{ actor.name }}
            </div>
            <input v-else v-model="editName" @blur="saveName(actor)" @keyup.enter="saveName(actor)"
                   @click.stop ref="nameInput" class="edit-input" />
            <p>{{ actor.video_count }} 个视频</p>
          </div>
          <button class="btn-small" @click.stop="startEdit(actor)">重命名</button>
        </div>

        <div v-if="expandedActor === actor.id" class="actor-videos">
          <div v-if="loadingVideos === actor.id" class="loading">加载中...</div>
          <div v-else-if="actorVideos.length === 0" class="empty">暂无视频</div>
          <div v-for="v in actorVideos" :key="v.id" class="actor-video-item"
               @click="$router.push(`/folder/${folderMap[v.folder_name]}`)">
            <div class="video-thumb">
              <img v-if="v.previews[0]" :src="api.getPreviewUrl(v.previews[0].id)" />
            </div>
            <div class="video-info">
              <div class="video-name">{{ v.filename }}</div>
              <div class="video-meta">{{ v.folder_name }} · {{ formatDuration(v.duration) }}</div>
            </div>
          </div>
        </div>
      </div>
      <div v-if="actors.length === 0" class="empty-state">
        尚未检测到演员。请先安装 face 插件并扫描视频。
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, nextTick } from 'vue'
import { api } from '../api/index.js'

const actors = ref([])
const editingId = ref(null)
const editName = ref('')
const nameInput = ref(null)
const expandedActor = ref(null)
const actorVideos = ref([])
const loadingVideos = ref(null)
const folderMap = ref({})

onMounted(async () => {
  await loadActors()
  // 构建 folder name → id 映射，用于视频点击导航
  try {
    const folders = await api.getFolders()
    for (const f of folders) {
      folderMap.value[f.name] = f.id
    }
  } catch (e) {}
})

async function loadActors() {
  try { actors.value = await api.getActors() } catch (e) { console.error(e) }
}

async function toggleActor(actor) {
  if (expandedActor.value === actor.id) {
    expandedActor.value = null
    actorVideos.value = []
    return
  }
  expandedActor.value = actor.id
  loadingVideos.value = actor.id
  try {
    const data = await api.getActorVideos(actor.id)
    actorVideos.value = data.videos || []
  } catch (e) { actorVideos.value = [] }
  loadingVideos.value = null
}

async function startEdit(actor) {
  editingId.value = actor.id
  editName.value = actor.name
  await nextTick()
  nameInput.value?.focus()
}

async function saveName(actor) {
  if (editName.value && editName.value !== actor.name) {
    await api.updateActor(actor.id, { name: editName.value })
    await loadActors()
  }
  editingId.value = null
}

function formatDuration(s) {
  const m = Math.floor(s / 60)
  const sec = Math.floor(s % 60)
  return `${m}:${String(sec).padStart(2, '0')}`
}
</script>

<style scoped>
.actor-grid { display: flex; flex-direction: column; gap: 12px; }
.actor-card-wrapper { border: 1px solid #2a2a2a; border-radius: 10px; background: #1a1a1a; overflow: hidden; }
.actor-card { display: flex; gap: 14px; padding: 16px; align-items: center; cursor: pointer; user-select: none; }
.actor-card:hover { background: #222; }
.actor-avatar { width: 48px; height: 48px; border-radius: 50%; overflow: hidden; flex-shrink: 0; display: flex; align-items: center; justify-content: center; background: #4fc3f7; color: #000; font-size: 20px; font-weight: 700; }
.actor-avatar img { width: 100%; height: 100%; object-fit: cover; }
.actor-info { flex: 1; }
.actor-info .actor-name { font-size: 15px; font-weight: 500; }
.actor-info p { font-size: 12px; color: #888; margin-top: 2px; }
.edit-input { font-size: 15px; padding: 4px 8px; background: #333; color: #fff; border: 1px solid #4fc3f7; border-radius: 4px; width: 140px; }
.btn-small { padding: 4px 12px; background: none; border: 1px solid #555; color: #aaa; border-radius: 4px; cursor: pointer; font-size: 11px; flex-shrink: 0; margin-left: auto; }
.btn-small:hover { border-color: #aaa; color: #fff; }

.actor-videos { border-top: 1px solid #2a2a2a; padding: 12px 16px; display: flex; flex-direction: column; gap: 8px; }
.loading, .empty { padding: 10px 0; color: #666; font-size: 13px; }
.actor-video-item { display: flex; gap: 12px; padding: 8px; border-radius: 6px; cursor: pointer; align-items: center; }
.actor-video-item:hover { background: #222; }
.video-thumb { width: 80px; aspect-ratio: 16/10; border-radius: 4px; overflow: hidden; background: #111; flex-shrink: 0; }
.video-thumb img { width: 100%; height: 100%; object-fit: cover; }
.video-info .video-name { font-size: 13px; }
.video-info .video-meta { font-size: 11px; color: #888; margin-top: 2px; }

.empty-state { text-align: center; padding: 60px 20px; color: #666; }
</style>
