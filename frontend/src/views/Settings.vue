<template>
  <div class="settings-page">
    <h2>设置</h2>
    <form class="settings-form" @submit.prevent="save">
      <div class="form-group">
        <label for="video_root">视频根目录</label>
        <input id="video_root" v-model="form.video_root" type="text" placeholder="D:\assets" />
        <span class="hint">存放视频文件的目录，扫描时会枚举其下的子文件夹</span>
      </div>
      <div class="form-group">
        <label for="preview_dir">缩略图目录</label>
        <input id="preview_dir" v-model="form.preview_dir" type="text" placeholder="D:\vr_manager\previews" />
        <span class="hint">生成的缩略图存储位置</span>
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

const form = ref({ video_root: '', preview_dir: '' })
const saving = ref(false)
const msg = ref('')
const msgType = ref('')

onMounted(async () => {
  try {
    const config = await api.getConfig()
    form.value.video_root = config.paths?.video_root || ''
    form.value.preview_dir = config.paths?.preview_dir || ''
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
.settings-page { max-width: 600px; }
h2 { margin-bottom: 20px; font-size: 20px; }
.settings-form { display: flex; flex-direction: column; gap: 16px; }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 14px; color: #aaa; }
.form-group input {
  padding: 8px 12px; border: 1px solid #444; border-radius: 6px;
  background: #1a1a1a; color: #e0e0e0; font-size: 14px;
}
.form-group input:focus { border-color: #4fc3f7; outline: none; }
.hint { font-size: 12px; color: #666; }
.form-actions { display: flex; align-items: center; gap: 12px; margin-top: 8px; }
.form-actions button {
  padding: 8px 20px; border: none; border-radius: 6px;
  background: #4fc3f7; color: #000; font-size: 14px; font-weight: 600; cursor: pointer;
}
.form-actions button:disabled { opacity: 0.5; cursor: default; }
.success { color: #66bb6a; font-size: 13px; }
.error { color: #ef5350; font-size: 13px; }
</style>
