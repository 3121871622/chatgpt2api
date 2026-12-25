<script setup lang="ts">
import type { Tone } from '../types'

withDefaults(defineProps<{ label: string; tone?: Tone }>(), { tone: 'muted' })
</script>

<template>
  <span class="up-badge" :class="`up-badge--${tone}`">
    <span class="up-badge__dot" aria-hidden="true"></span>{{ label }}
  </span>
</template>
