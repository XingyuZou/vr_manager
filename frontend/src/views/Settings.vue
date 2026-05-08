<template>
  <div class="settings-page">
    <h2>设置</h2>
    <form class="settings-form" @submit.prevent="save">
      <h3>路径</h3>
      <div class="form-group">
        <label for="video_root">视频根目录</label>
        <input id="video_root" v-model="form.video_root" type="text" />
        <span class="hint">存放视频文件的目录，扫描时会枚举其下的子文件夹</span>
      </div>
      <div class="form-group">
        <label for="preview_dir">缩略图目录</label>
        <input id="preview_dir" v-model="form.preview_dir" type="text" />
        <span class="hint">生成的缩略图存储位置</span>
      </div>

      <h3>渲染</h3>
      <div class="form-row">
        <div class="form-group">
          <label for="render_width">预览图宽度</label>
          <input id="render_width" v-model.number="form.render_width" type="number" />
        </div>
        <div class="form-group">
          <label for="render_height">预览图高度</label>
          <input id="render_height" v-model.number="form.render_height" type="number" />
        </div>
      </div>
      <div class="form-group">
        <label for="view_fov">视角 (FOV)</label>
        <input id="view_fov" v-model.number="form.view_fov" type="number" min="30" max="120" />
        <span class="hint">水平视野角度，90° 为标准视角，值越小畸变越少</span>
      </div>

      <h3>人脸识别</h3>
      <div class="form-group">
        <label class="checkbox-label">
          <input type="checkbox" v-model="form.face_scan_enabled" />
          启用人脸扫描（检测演员并自动聚类）
        </label>
        <span class="hint">关闭后不加载人脸模型，节省 GPU 内存</span>
      </div>

      <div class="form-actions">
        <button type="submit" :disabled="saving">{{ saving ? '保存中...' : '保存' }}</button>
        <span v-if="msg" :class="msgType">{{ msg }}</span>
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api/index.js'

const form = ref({
  video_root: '',
  preview_dir: '',
  render_width: 1920,
  render_height: 1080,
  view_fov: 90,
  face_scan_enabled: true,
})
const saving = ref(false)
const msg = ref('')
const msgType = ref('')

onMounted(async () => {
  try {
    const config = await api.getConfig()
    form.value.video_root = config.paths?.video_root || ''
    form.value.preview_dir = config.paths?.preview_dir || ''
    form.value.render_width = config.render?.width || 1920
    form.value.render_height = config.render?.height || 1080
    form.value.view_fov = config.view?.fov || 90
    form.value.face_scan_enabled = config.face_scan?.enabled !== false
  } catch (e) {
    msg.value = '加载配置失败: ' + e.message
    msgType.value = 'error'
  }
})

async function save() {
  saving.value = true
  msg.value = ''
  try {
    await api.updateConfig({
      paths: {
        video_root: form.value.video_root,
        preview_dir: form.value.preview_dir,
      },
      render: {
        width: form.value.render_width,
        height: form.value.render_height,
      },
      view: {
        fov: form.value.view_fov,
      },
      face_scan: {
        enabled: form.value.face_scan_enabled,
      },
    })
    msg.value = '保存成功'
    msgType.value = 'success'
  } catch (e) {
    msg.value = '保存失败: ' + e.message
    msgType.value = 'error'
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.settings-page { max-width: 640px; }
h2 { margin-bottom: 20px; font-size: 20px; }
h3 { margin: 16px 0 8px; font-size: 15px; color: #888; border-bottom: 1px solid #333; padding-bottom: 4px; }
.settings-form { display: flex; flex-direction: column; gap: 12px; }
.form-row { display: flex; gap: 12px; }
.form-row .form-group { flex: 1; }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 14px; color: #aaa; }
.form-group input {
  padding: 8px 12px; border: 1px solid #444; border-radius: 6px;
  background: #1a1a1a; color: #e0e0e0; font-size: 14px;
}
.form-group input:focus { border-color: #4fc3f7; outline: none; }
.hint { font-size: 12px; color: #666; }
.checkbox-label { display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 14px; color: #ccc; }
.checkbox-label input[type="checkbox"] { width: 16px; height: 16px; accent-color: #4fc3f7; }
.form-actions { display: flex; align-items: center; gap: 12px; margin-top: 8px; }
.form-actions button {
  padding: 8px 20px; border: none; border-radius: 6px;
  background: #4fc3f7; color: #000; font-size: 14px; font-weight: 600; cursor: pointer;
}
.form-actions button:disabled { opacity: 0.5; cursor: default; }
.success { color: #66bb6a; font-size: 13px; }
.error { color: #ef5350; font-size: 13px; }
</style>
