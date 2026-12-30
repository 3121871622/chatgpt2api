<template>
  <nav class="up-tabs up-klongtabs" aria-label="对话画师页签">
    <RouterLink
      to="/klong"
      class="up-tab"
      :class="{ 'is-active': active === 'agent' }"
      :aria-current="active === 'agent' ? 'page' : undefined"
    >
      <UiIcon name="sparkles" :size="14" />Agent
    </RouterLink>
    <RouterLink
      to="/klong/studio"
      class="up-tab"
      :class="{ 'is-active': active === 'studio' }"
      :aria-current="active === 'studio' ? 'page' : undefined"
    >
      <UiIcon name="image" :size="14" />图片
    </RouterLink>
    <RouterLink
      to="/klong/video"
      class="up-tab"
      :class="{ 'is-active': active === 'video' }"
      :aria-current="active === 'video' ? 'page' : undefined"
    >
      <UiIcon name="video" :size="14" />视频
    </RouterLink>
    <RouterLink
      to="/klong/prompts"
      class="up-tab"
      :class="{ 'is-active': active === 'prompts' }"
      :aria-current="active === 'prompts' ? 'page' : undefined"
    >
      <UiIcon name="image" :size="14" />提示词集
    </RouterLink>
  </nav>
</template>

<script setup lang="ts">
import UiIcon from './UiIcon.vue'

defineProps<{ active: 'agent' | 'studio' | 'video' | 'prompts' }>()
</script>

<style scoped>
.up-klongtabs { display: flex; flex-wrap: wrap; width: fit-content; max-width: 100%; margin: 0 0 14px; }
.up-klongtabs :deep(.up-tab) { text-decoration: none; }
</style>
