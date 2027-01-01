<template>
  <Teleport to="body">
    <div v-if="visible" class="up-imagedropoverlay" role="status" aria-live="polite">
      <div class="up-imagedropoverlay__panel">
        <span class="up-imagedropoverlay__icon"><UiIcon name="image" :size="26" /></span>
        <strong>{{ title }}</strong>
        <span>{{ hint }}</span>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import UiIcon from './UiIcon.vue'

withDefaults(defineProps<{
  visible?: boolean
  title?: string
  hint?: string
}>(), {
  visible: false,
  title: '松开以载入图片',
  hint: 'PNG / JPG / WebP / GIF，单张不超过 50MB',
})
</script>

<style scoped>
.up-imagedropoverlay {
  position: fixed;
  inset: 0;
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  padding: 16px;
  border: 2px dashed hsl(var(--primary));
  background: hsl(var(--primary) / 0.1);
  pointer-events: none;
}
.up-imagedropoverlay__panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  box-sizing: border-box;
  max-width: min(92vw, 380px);
  padding: 20px 24px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card) / 0.96);
  color: hsl(var(--foreground));
  text-align: center;
  box-shadow: 0 18px 48px hsl(var(--foreground) / 0.18);
}
.up-imagedropoverlay__icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 12px;
  background: hsl(var(--primary) / 0.12);
  color: hsl(var(--primary));
}
.up-imagedropoverlay__panel strong {
  font-size: 16px;
  line-height: 1.4;
}
.up-imagedropoverlay__panel > span:last-child {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  line-height: 1.5;
}
</style>
