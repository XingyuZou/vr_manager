<template>
  <div class="lightbox-overlay" @click.self="$emit('close')">
    <button class="lightbox-close" @click="exitEditMode(); $emit('close')">✕</button>
    <button v-if="!editMode" class="lightbox-prev" @click="$emit('navigate', -1)">‹</button>

    <div class="lightbox-content">
      <!-- Normal mode: static image -->
      <img v-if="!editMode" :src="imageUrl" />

      <!-- Edit mode: Three.js canvas -->
      <div v-if="editMode" class="edit-canvas-wrapper">
        <div v-if="loadingHemi" class="edit-loading">
          <div class="spinner"></div>
          <span>加载半球图...</span>
        </div>
        <canvas ref="threeCanvas"
          @mousedown="onDragStart" @mousemove="onDragMove"
          @mouseup="onDragEnd" @mouseleave="onDragEnd"
          @wheel.prevent="onWheel"
          @keydown="onKeyDown" tabindex="0"></canvas>
      </div>

      <div class="lightbox-info">
        <template v-if="!editMode">
          <span class="lightbox-type">{{ preview.type }}</span>
          <span>{{ formatDuration(preview.timestamp) }}</span>
          <span>FOV: {{ preview.fov }}°</span>
          <button class="btn btn-cover" :class="{ done: coverDone }" :disabled="coverLoading" @click="setAsCover">
            {{ coverDone ? '已设置 ✓' : coverLoading ? '...' : '设为封面' }}
          </button>
          <button v-if="videoType !== '2d'" class="btn btn-edit" @click="enterEditMode">✎ 调整视角</button>
        </template>

        <template v-else>
          <div class="edit-params">
            <span>yaw: {{ currentYaw.toFixed(0) }}°</span>
            <span>pitch: {{ currentPitch.toFixed(0) }}°</span>
            <span>FOV: {{ currentFov.toFixed(0) }}°</span>
          </div>
          <div class="edit-controls">
            <button class="btn btn-fov" @click="adjustFov(-5)" :disabled="currentFov <= 30">−5°</button>
            <button class="btn btn-fov" @click="adjustFov(5)" :disabled="currentFov >= 150">+5°</button>
            <button class="btn btn-reset" @click="resetParams">↺ 重置</button>
            <button class="btn btn-save" @click="saveEdit">保存</button>
            <button class="btn btn-cancel" @click="cancelEdit">取消</button>
          </div>
        </template>
      </div>

      <div v-if="!editMode" class="lightbox-dots">
        <span v-for="(p, i) in allPreviews" :key="p.id"
              class="dot" :class="{ active: p.id === preview.id }"
              @click="$emit('navigate', i - currentIndex)"></span>
      </div>
    </div>

    <button v-if="!editMode" class="lightbox-next" @click="$emit('navigate', 1)">›</button>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, watch } from 'vue'
import * as THREE from 'three'
import { api } from '../api/index.js'
import { formatDuration } from '../utils/format.js'

const props = defineProps({
  video: Object,
  preview: Object,
  allPreviews: Array,
  folderId: Number,
  videoType: { type: String, default: 'lr180' },
})

const emit = defineEmits(['close', 'navigate', 'coverSet'])

const imageVersion = ref(0)
const imageUrl = computed(() => {
  const base = api.getPreviewUrl(props.preview.id)
  return imageVersion.value ? `${base}?v=${imageVersion.value}` : base
})
const currentIndex = computed(() => props.allPreviews.findIndex(p => p.id === props.preview.id))

// --- Cover ---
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

// --- Edit Mode ---
const editMode = ref(false)
const loadingHemi = ref(false)
const threeCanvas = ref(null)
const sensitivity = 0.15

// 预加载相邻预览图，切换时更快（只预加载非编辑态的原图）。
// 必须在 editMode 声明之后，因为 preloadNeighbors 依赖 editMode；watch immediate 会立即执行。
function preloadNeighbors() {
  if (editMode.value) return
  const idx = currentIndex.value
  if (idx < 0) return
  const neighbors = [idx - 1, idx + 1].filter(i => i >= 0 && i < props.allPreviews.length)
  for (const i of neighbors) {
    const url = api.getPreviewUrl(props.allPreviews[i].id)
    const im = new Image()
    im.src = url
  }
}
watch(imageUrl, preloadNeighbors, { immediate: true })

const currentYaw = ref(props.preview.yaw || 90)
const currentPitch = ref(props.preview.pitch || 90)
const currentFov = ref(props.preview.fov || 90)

// Saved params for reset
let initialYaw = 90, initialPitch = 90, initialFov = 90

// Three.js
let renderer = null
let scene = null
let camera = null
let sphere = null
let hemiTexture = null

// Drag state
let dragging = false
let lastX = 0, lastY = 0

function clampParams() {
  currentYaw.value = Math.max(1, Math.min(179, currentYaw.value))
  currentPitch.value = Math.max(1, Math.min(179, currentPitch.value))
  currentFov.value = Math.max(30, Math.min(150, currentFov.value))
}

function hFovToVFov(hFov, aspect) {
  return 2 * Math.atan(Math.tan(hFov * Math.PI / 360) / aspect) * 180 / Math.PI
}

function updateCamera() {
  if (!camera) return
  camera.rotation.set(
    -(currentPitch.value - 90) * Math.PI / 180,
    -(currentYaw.value - 90) * Math.PI / 180,
    0
  )
  camera.fov = hFovToVFov(currentFov.value, camera.aspect)
  camera.updateProjectionMatrix()
  renderer.render(scene, camera)
}

async function enterEditMode() {
  editMode.value = true
  loadingHemi.value = true

  // Record initial values for reset
  initialYaw = currentYaw.value = props.preview.yaw || 90
  initialPitch = currentPitch.value = props.preview.pitch || 90
  initialFov = currentFov.value = props.preview.fov || 90

  await nextTick()

  const canvas = threeCanvas.value
  if (!canvas) return

  // Three.js setup
  renderer = new THREE.WebGLRenderer({ canvas, preserveDrawingBuffer: false })
  renderer.setPixelRatio(window.devicePixelRatio)

  scene = new THREE.Scene()

  // Load hemisphere texture
  hemiTexture = new THREE.TextureLoader().load(
    api.getHemisphereUrl(props.preview.id),
    (tex) => {
      // Size canvas to match output aspect ratio (16:9 default)
      const maxW = Math.min(window.innerWidth * 0.85, 1920)
      const maxH = Math.min(window.innerHeight * 0.55, 1080)
      const aspect = 16 / 9
      let w = maxW, h = maxW / aspect
      if (h > maxH) { h = maxH; w = h * aspect }
      renderer.setSize(w, h, false)

      // Build scene
      const geo = new THREE.SphereGeometry(1, 64, 32, 0, Math.PI, 0, Math.PI)
      tex.colorSpace = THREE.SRGBColorSpace
      const mat = new THREE.MeshBasicMaterial({ map: tex, side: THREE.BackSide })
      sphere = new THREE.Mesh(geo, mat)
      sphere.rotation.y = Math.PI
      sphere.scale.x = -1
      scene.add(sphere)

      camera = new THREE.PerspectiveCamera(hFovToVFov(currentFov.value, aspect), aspect, 0.1, 10)
      camera.position.set(0, 0, 0)
      updateCamera()

      loadingHemi.value = false
      renderer.render(scene, camera)
      canvas.focus()
    },
    undefined,
    () => {
      loadingHemi.value = false
      alert('加载半球图失败')
      editMode.value = false
    }
  )
}

function exitEditMode() {
  if (renderer) {
    renderer.dispose()
    renderer = null
  }
  if (hemiTexture) {
    hemiTexture.dispose()
    hemiTexture = null
  }
  if (sphere) {
    sphere.geometry.dispose()
    sphere.material.dispose()
    sphere = null
  }
  scene = null
  camera = null
  editMode.value = false
  loadingHemi.value = false
  dragging = false
}

function cancelEdit() {
  currentYaw.value = initialYaw
  currentPitch.value = initialPitch
  currentFov.value = initialFov
  exitEditMode()
}

async function saveEdit() {
  try {
    await api.reRenderPreview(props.preview.id, {
      yaw: currentYaw.value,
      pitch: currentPitch.value,
      fov: currentFov.value,
    })
    imageVersion.value++
    exitEditMode()
    emit('coverSet')
  } catch (e) { alert('保存失败: ' + e.message) }
}

function adjustFov(delta) {
  currentFov.value += delta
  clampParams()
  updateCamera()
}

function resetParams() {
  currentYaw.value = initialYaw
  currentPitch.value = initialPitch
  currentFov.value = initialFov
  updateCamera()
}

// --- Drag / Wheel / Keyboard ---
function onDragStart(e) { dragging = true; lastX = e.clientX; lastY = e.clientY }
function onDragEnd() { dragging = false }
function onDragMove(e) {
  if (!dragging) return
  const dx = e.clientX - lastX
  const dy = e.clientY - lastY
  currentYaw.value -= dx * sensitivity
  currentPitch.value -= dy * sensitivity
  clampParams()
  updateCamera()
  lastX = e.clientX
  lastY = e.clientY
}

function onWheel(e) {
  currentFov.value += e.deltaY > 0 ? 2 : -2
  clampParams()
  updateCamera()
}

function onKeyDown(e) {
  const step = e.shiftKey ? 5 : 1
  switch (e.key) {
    case 'ArrowLeft':  currentYaw.value -= step; break
    case 'ArrowRight': currentYaw.value += step; break
    case 'ArrowUp':    currentPitch.value += step; break
    case 'ArrowDown':  currentPitch.value -= step; break
    default: return
  }
  e.preventDefault()
  clampParams()
  updateCamera()
}

// Watch preview changes (when navigating between previews in lightbox)
watch(() => props.preview?.id, () => {
  if (editMode.value) {
    cancelEdit()
  }
})
</script>

<style scoped>
.lightbox-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.92); z-index: 999; display: flex; align-items: center; justify-content: center; }
.lightbox-close { position: absolute; top: 16px; right: 16px; background: none; border: none; color: #fff; font-size: 28px; cursor: pointer; z-index: 10; }
.lightbox-prev, .lightbox-next { position: absolute; top: 50%; transform: translateY(-50%); background: rgba(255,255,255,0.1); border: none; color: #fff; font-size: 48px; cursor: pointer; width: 60px; height: 80px; display: flex; align-items: center; justify-content: center; border-radius: 8px; }
.lightbox-prev:hover, .lightbox-next:hover { background: rgba(255,255,255,0.2); }
.lightbox-prev { left: 16px; }
.lightbox-next { right: 16px; }
.lightbox-content { display: flex; flex-direction: column; align-items: center; gap: 12px; max-width: 90vw; max-height: 90vh; }
.lightbox-content img { max-width: 85vw; max-height: 75vh; object-fit: contain; border-radius: 4px; }

.edit-canvas-wrapper { position: relative; }
.edit-canvas-wrapper canvas { display: block; border-radius: 4px; cursor: grab; outline: none; }
.edit-canvas-wrapper canvas:active { cursor: grabbing; }

.edit-loading { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; background: rgba(0,0,0,0.7); border-radius: 4px; z-index: 10; color: #ccc; font-size: 14px; }
.spinner { width: 32px; height: 32px; border: 3px solid #333; border-top-color: #4fc3f7; border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.lightbox-info { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; justify-content: center; font-size: 12px; color: #aaa; }
.lightbox-type { color: #4fc3f7; font-weight: 500; }
.edit-params { display: flex; gap: 14px; }
.edit-params span { color: #4fc3f7; font-weight: 500; }
.edit-controls { display: flex; gap: 8px; align-items: center; }

.btn { padding: 4px 12px; border-radius: 4px; cursor: pointer; font-size: 12px; border: none; }
.btn-cover { background: rgba(79,195,247,0.2); color: #4fc3f7; border: 1px solid #4fc3f7; transition: all 0.2s; }
.btn-cover:hover:not(:disabled) { background: #4fc3f7; color: #000; }
.btn-cover:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-cover.done { background: rgba(46,125,50,0.6); color: #a5d6a7; border-color: #2e7d32; }
.btn-edit { background: rgba(255,255,255,0.1); color: #ccc; border: 1px solid #555; }
.btn-edit:hover { background: rgba(255,255,255,0.2); }
.btn-fov { background: #333; color: #ccc; border: 1px solid #555; }
.btn-fov:hover:not(:disabled) { background: #444; }
.btn-fov:disabled { opacity: 0.3; cursor: not-allowed; }
.btn-reset { background: rgba(255,152,0,0.15); color: #ff9800; border: 1px solid #ff9800; }
.btn-reset:hover { background: rgba(255,152,0,0.3); }
.btn-save { background: #4fc3f7; color: #000; font-weight: 500; }
.btn-save:hover { background: #81d4fa; }
.btn-cancel { background: transparent; color: #888; border: 1px solid #555; }
.btn-cancel:hover { color: #fff; border-color: #888; }

.lightbox-dots { display: flex; gap: 6px; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #555; cursor: pointer; }
.dot.active { background: #4fc3f7; }
</style>
