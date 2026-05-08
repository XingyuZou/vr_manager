<template>
  <div class="lightbox-overlay" @click.self="$emit('close')">
    <button class="lightbox-close" @click="$emit('close')">✕</button>
    <button class="lightbox-prev" @click="$emit('navigate', -1)">‹</button>
    <div class="lightbox-content">
      <img :src="imageUrl" />
      <div class="lightbox-info">
        <span class="lightbox-type">{{ preview.type }}</span>
        <span>{{ formatDuration(preview.timestamp) }}</span>
        <span>FOV: {{ preview.fov }}°</span>
        <button class="btn-cover" :class="{ done: coverDone }" :disabled="coverLoading" @click="setAsCover">
          {{ coverDone ? '已设置 ✓' : coverLoading ? '...' : '设为封面' }}
        </button>
      </div>
      <div class="lightbox-dots">
        <span v-for="(p, i) in allPreviews" :key="p.id"
              class="dot" :class="{ active: p.id === preview.id }"
              @click="$emit('navigate', i - currentIndex)"></span>
      </div>
    </div>
    <button class="lightbox-next" @click="$emit('navigate', 1)">›</button>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { api } from '../api/index.js'
import { formatDuration } from '../utils/format.js'

const props = defineProps({
  video: Object,
  preview: Object,
  allPreviews: Array,
  folderId: Number,
})

const emit = defineEmits(['close', 'navigate', 'coverSet'])

const imageUrl = computed(() => api.getPreviewUrl(props.preview.id))
const currentIndex = computed(() => props.allPreviews.findIndex(p => p.id === props.preview.id))

const coverLoading = ref(false)
const coverDone = ref(false)

async function setAsCover() {
  if (!props.folderId) return
  coverLoading.value = true
  try {
    await api.setCover(props.folderId, String(props.preview.id))
    coverDone.value = true
    setTimeout(() => { coverDone.value = false }, 1500)
    emit('coverSet')
  } catch (e) { alert('设置封面失败') }
  finally { coverLoading.value = false }
}

</script>

<style scoped>
.lightbox-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.92); z-index: 999; display: flex; align-items: center; justify-content: center; }
.lightbox-close { position: absolute; top: 16px; right: 16px; background: none; border: none; color: #fff; font-size: 28px; cursor: pointer; z-index: 10; }
.lightbox-prev, .lightbox-next { position: absolute; top: 50%; transform: translateY(-50%); background: rgba(255,255,255,0.1); border: none; color: #fff; font-size: 48px; cursor: pointer; width: 60px; height: 80px; display: flex; align-items: center; justify-content: center; border-radius: 8px; }
.lightbox-prev:hover, .lightbox-next:hover { background: rgba(255,255,255,0.2); }
.lightbox-prev { left: 16px; }
.lightbox-next { right: 16px; }
.lightbox-content { display: flex; flex-direction: column; align-items: center; gap: 12px; max-width: 90vw; max-height: 90vh; }
.lightbox-content img { max-width: 85vw; max-height: 80vh; object-fit: contain; border-radius: 4px; }
.lightbox-info { display: flex; gap: 16px; font-size: 12px; color: #aaa; }
.lightbox-type { color: #4fc3f7; font-weight: 500; }
.lightbox-dots { display: flex; gap: 6px; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #555; cursor: pointer; }
.dot.active { background: #4fc3f7; }
.btn-cover { padding: 2px 10px; background: rgba(79,195,247,0.2); color: #4fc3f7; border: 1px solid #4fc3f7; border-radius: 4px; cursor: pointer; font-size: 11px; transition: all 0.2s; }
.btn-cover:hover:not(:disabled) { background: #4fc3f7; color: #000; }
.btn-cover:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-cover.done { background: rgba(46,125,50,0.6); color: #a5d6a7; border-color: #2e7d32; }
</style>
