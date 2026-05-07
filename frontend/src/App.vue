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
    </header>
    <main class="app-main">
      <router-view />
    </main>
  </div>
</template>

<script setup>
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
</style>
