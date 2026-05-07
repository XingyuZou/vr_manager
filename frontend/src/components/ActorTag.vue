<template>
  <span class="actor-tag" @click="$emit('click')">{{ name }}</span>
</template>

<script setup>
defineProps({ name: String })
defineEmits(['click'])
</script>

<style scoped>
.actor-tag { display: inline-block; padding: 2px 10px; background: #37474f; color: #b0bec5; border-radius: 12px; font-size: 11px; cursor: pointer; transition: background 0.2s; }
.actor-tag:hover { background: #4fc3f7; color: #000; }
</style>
