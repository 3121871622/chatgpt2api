<script setup lang="ts">
import { computed } from 'vue'
import UiIcon from './UiIcon.vue'
import type { CreativeCloudStatus } from '../composables/useCreativeCloudState'

const props = defineProps<{
  status: CreativeCloudStatus
  message: string
}>()

const iconName = computed(() => {
  if (props.status === 'loading' || props.status === 'saving') return 'loader'
  if (props.status === 'conflict' || props.status === 'offline' || props.status === 'error') return 'alert'
  if (props.status === 'synced') return 'circle-check'
  return 'info'
})
const isWarning = computed(() => props.status === 'conflict' || props.status === 'offline' || props.status === 'error')
</script>

<template>
  <p
    v-if="message"
    class="up-cloudstatus"
    :class="`is-${status}`"
    :role="isWarning ? 'alert' : 'status'"
    :aria-live="isWarning ? 'assertive' : 'polite'"
  >
    <UiIcon :name="iconName" :size="14" />
    <span>{{ message }}</span>
  </p>
</template>

<style scoped>
.up-cloudstatus {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin: 0 0 10px;
  padding: 5px 8px;
  border: 1px solid hsl(var(--border));
  border-radius: 7px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.up-cloudstatus :deep(.up-icon) {
  flex: none;
  margin-top: 1px;
}
.up-cloudstatus.is-conflict,
.up-cloudstatus.is-offline,
.up-cloudstatus.is-error {
  color: hsl(var(--destructive));
  border-color: hsl(var(--destructive) / .35);
  background: hsl(var(--destructive) / .05);
}
.up-cloudstatus.is-synced {
  color: hsl(var(--muted-foreground));
}
</style>
