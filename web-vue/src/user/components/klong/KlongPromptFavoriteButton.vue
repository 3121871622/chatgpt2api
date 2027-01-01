<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    pressed: boolean
    itemTitle: string
    /** 'overlay' floats on a card cover; 'inline' sits in a detail action row. */
    variant?: 'inline' | 'overlay'
  }>(),
  { variant: 'inline' },
)

const emit = defineEmits<{ toggle: [] }>()

const ariaLabel = computed(() => {
  const title = props.itemTitle?.trim() || '未命名提示词'
  if (props.variant === 'inline') {
    return props.pressed ? `已收藏：${title}（点击取消收藏）` : `收藏：${title}`
  }
  return props.pressed ? `取消收藏：${title}` : `收藏：${title}`
})
</script>

<template>
  <button
    type="button"
    class="up-klongfavbtn"
    :class="[`up-klongfavbtn--${variant}`, { 'is-active': pressed }]"
    :aria-pressed="pressed ? 'true' : 'false'"
    :aria-label="ariaLabel"
    :title="pressed ? '取消收藏' : '收藏'"
    @click.stop="emit('toggle')"
  >
    <svg class="up-klongfavbtn__icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M12 2.75l2.79 5.65 6.24.91-4.52 4.4 1.07 6.21L12 16.99l-5.58 2.93 1.07-6.21-4.52-4.4 6.24-.91L12 2.75z" />
    </svg>
    <span v-if="variant === 'inline'" class="up-klongfavbtn__text">{{ pressed ? '已收藏' : '收藏' }}</span>
  </button>
</template>

<style scoped>
.up-klongfavbtn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  border: 1px solid transparent;
  font: inherit;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease, color 0.15s ease;
}
.up-klongfavbtn:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-klongfavbtn__icon {
  flex: none;
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linejoin: round;
}
.up-klongfavbtn.is-active .up-klongfavbtn__icon { fill: currentColor; }

.up-klongfavbtn--overlay {
  position: absolute;
  top: 9px;
  right: 9px;
  z-index: 1;
  width: 32px;
  height: 32px;
  padding: 0;
  border-color: hsl(0 0% 100% / 0.35);
  border-radius: 999px;
  background: hsl(0 0% 0% / 0.5);
  color: #fff;
  backdrop-filter: blur(6px);
}
.up-klongfavbtn--overlay:hover { background: hsl(0 0% 0% / 0.68); }
.up-klongfavbtn--overlay.is-active {
  border-color: hsl(45 93% 58% / 0.7);
  color: hsl(45 93% 62%);
  background: hsl(0 0% 0% / 0.62);
}

.up-klongfavbtn--inline {
  min-height: 32px;
  padding: 0 11px;
  border-color: hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--background));
  color: hsl(var(--foreground));
  font-size: 12px;
  line-height: 1;
}
.up-klongfavbtn--inline:hover { border-color: hsl(var(--primary) / 0.4); color: hsl(var(--primary)); }
.up-klongfavbtn--inline.is-active {
  border-color: hsl(var(--primary) / 0.4);
  background: hsl(var(--primary) / 0.1);
  color: hsl(var(--primary));
}

@media (max-width: 640px) {
  .up-klongfavbtn--overlay { width: 36px; height: 36px; }
}
</style>
