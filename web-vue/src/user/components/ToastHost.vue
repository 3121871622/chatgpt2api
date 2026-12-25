<script setup lang="ts">
import UiIcon from './UiIcon.vue'
import { dismissToast, toastItems, type ToastItem } from '../toast'

function iconFor(tone: ToastItem['tone']): string {
  if (tone === 'success') return 'circle-check'
  if (tone === 'error') return 'circle-alert'
  return 'info'
}
</script>

<template>
  <Teleport to="body">
    <div class="up-toasts" aria-live="polite">
      <TransitionGroup name="up-toast">
        <div
          v-for="item in toastItems"
          :key="item.id"
          class="up-toast"
          :class="`up-toast--${item.tone}`"
          :role="item.tone === 'error' ? 'alert' : 'status'"
        >
          <UiIcon :name="iconFor(item.tone)" :size="16" class="up-toast__icon" />
          <div class="up-toast__body">
            <p v-if="item.title" class="up-toast__title">{{ item.title }}</p>
            <p class="up-toast__msg">{{ item.message }}</p>
          </div>
          <button type="button" class="up-toast__close" aria-label="关闭提示" @click="dismissToast(item.id)">
            <UiIcon name="x" :size="14" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>
