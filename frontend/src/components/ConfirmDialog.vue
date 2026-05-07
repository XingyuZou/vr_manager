<template>
  <div class="dialog-overlay" @click.self="$emit('cancel')">
    <div class="dialog">
      <h3>{{ title }}</h3>
      <p>{{ message }}</p>
      <div class="dialog-actions">
        <button class="btn-cancel" @click="$emit('cancel')">取消</button>
        <button class="btn-confirm" @click="$emit('confirm')">确认删除</button>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: String,
  message: String,
})
defineEmits(['confirm', 'cancel'])
</script>

<style scoped>
.dialog-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.7); z-index: 1000; display: flex; align-items: center; justify-content: center; }
.dialog { background: #1e1e1e; border: 1px solid #444; border-radius: 12px; padding: 28px; max-width: 420px; width: 90%; }
.dialog h3 { font-size: 18px; margin-bottom: 12px; }
.dialog p { font-size: 14px; color: #aaa; margin-bottom: 20px; line-height: 1.5; }
.dialog-actions { display: flex; gap: 12px; justify-content: flex-end; }
.btn-cancel { padding: 8px 20px; background: #333; color: #ccc; border: 1px solid #555; border-radius: 6px; cursor: pointer; }
.btn-confirm { padding: 8px 20px; background: #f44336; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-weight: 500; }
.btn-confirm:hover { background: #d32f2f; }
</style>
