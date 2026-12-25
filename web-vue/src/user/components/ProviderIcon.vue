<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  icon?: string
  name?: string
  size?: number
}>(), {
  icon: '',
  name: '',
  size: 20,
})

const modules = import.meta.glob('../assets/provider-icons/*.svg', {
  eager: true,
  query: '?url',
  import: 'default',
}) as Record<string, string>
const localIcons = Object.fromEntries(
  Object.entries(modules).map(([path, url]) => [
    (path.split('/').pop() || '').replace(/\.svg$/i, '').toLowerCase(),
    url,
  ]),
)

const source = computed(() => localIcons[String(props.icon || '').trim().toLowerCase()] || '')
const initial = computed(() => Array.from((props.name || '?').trim())[0]?.toUpperCase() || '?')
</script>

<template>
  <span
    class="up-providericon"
    :class="source ? 'has-image' : 'is-fallback'"
    :style="{ width: `${size}px`, height: `${size}px`, fontSize: `${Math.max(9, Math.round(size * 0.5))}px` }"
    :title="name || undefined"
  >
    <img v-if="source" :src="source" :alt="name ? `${name} 图标` : '供应商图标'" loading="lazy" />
    <span v-else aria-hidden="true">{{ initial }}</span>
  </span>
</template>

<style scoped>
.up-providericon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border: 1px solid hsl(var(--border));
  border-radius: 7px;
  background: #ffffff;
  color: #111827;
  font-family: var(--font-body);
  font-weight: 700;
  line-height: 1;
}
.up-providericon img {
  display: block;
  width: 78%;
  height: 78%;
  object-fit: contain;
}
.up-providericon.is-fallback {
  border-color: hsl(var(--primary) / 0.25);
  background: hsl(var(--primary) / 0.1);
  color: hsl(var(--primary));
}
</style>
