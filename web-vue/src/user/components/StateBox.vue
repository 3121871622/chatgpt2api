<script setup lang="ts">
import UiIcon from './UiIcon.vue'

withDefaults(
  defineProps<{
    tone?: 'empty' | 'error'
    title: string
    message?: string
    icon?: string
  }>(),
  { tone: 'empty' },
)
</script>

<template>
  <div class="up-state" :class="`up-state--${tone}`">
    <span class="up-state__icon">
      <UiIcon :name="icon || (tone === 'error' ? 'circle-alert' : 'inbox')" :size="20" />
    </span>
    <div class="up-state__content">
      <p class="up-state__title">{{ title }}</p>
      <p v-if="message" class="up-state__message">{{ message }}</p>
      <div v-if="$slots.default" class="up-state__actions"><slot /></div>
    </div>
  </div>
</template>
