<script setup lang="ts">
import { computed } from 'vue'
import { iconPaths } from '../icons'

const props = withDefaults(
  defineProps<{
    name: string
    size?: number | string
    strokeWidth?: number
  }>(),
  { size: 18, strokeWidth: 1.75 },
)

const markup = computed(() => iconPaths[props.name] || iconPaths.info)
</script>

<template>
  <svg
    class="up-icon"
    :class="{ 'up-icon--spin': name === 'loader' }"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
    v-html="markup"
  />
</template>
