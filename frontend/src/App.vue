<template>
  <div id="app-root">
    <header class="app-header">
      <router-link to="/" class="logo">VR Manager</router-link>
      <nav>
        <router-link to="/">主页</router-link>
        <router-link to="/tasks">任务</router-link>
        <router-link to="/actors">演员</router-link>
        <router-link to="/settings">设置</router-link>
      </nav>
      <div class="disk-usage" v-if="disk.percent > 0">
        <div class="disk-bar"><div class="disk-fill" :style="{ width: disk.percent + '%' }"></div></div>
        <span class="disk-text">{{ formatBytes(disk.used) }} / {{ formatBytes(disk.total) }}</span>
      </div>
    </header>
    <main class="app-main">
      <router-view />
    </main>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, provide } from 'vue'
import { api } from './api/index.js'

const disk = ref({ total: 0, used: 0, free: 0, percent: 0 })
let timer = null

async function loadDiskUsage() {
  try { disk.value = await api.getDiskUsage() } catch (e) {}
}

function formatBytes(bytes) {
  if (!bytes) return ''
  const tb = bytes / (1024 ** 4)
  if (tb >= 0.1) return tb.toFixed(1) + ' TB'
  const gb = bytes / (1024 ** 3)
  return gb.toFixed(1) + ' GB'
}

provide('refreshDisk', loadDiskUsage)

onMounted(() => { loadDiskUsage(); timer = setInterval(loadDiskUsage, 30000) })
onUnmounted(() => clearInterval(timer))
</script>

<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f0f0f; color: #e0e0e0; }
.app-header { display: flex; align-items: center; gap: 24px; padding: 12px 24px; background: #1a1a1a; border-bottom: 1px solid #333; position: sticky; top: 0; z-index: 100; }
.app-header .logo { font-size: 18px; font-weight: 700; color: #4fc3f7; text-decoration: none; }
.app-header nav { display: flex; gap: 16px; }
.app-header nav a { color: #aaa; text-decoration: none; font-size: 14px; }
.app-header nav a:hover, .app-header nav a.router-link-active { color: #fff; }
.app-main { padding: 24px; max-width: 1400px; margin: 0 auto; }
.disk-usage { display: flex; align-items: center; gap: 8px; margin-left: auto; flex-shrink: 0; }
.disk-bar { width: 80px; height: 6px; background: #333; border-radius: 3px; overflow: hidden; }
.disk-fill { height: 100%; background: #4fc3f7; border-radius: 3px; transition: width 0.5s; }
.disk-text { font-size: 11px; color: #888; white-space: nowrap; }
</style>
