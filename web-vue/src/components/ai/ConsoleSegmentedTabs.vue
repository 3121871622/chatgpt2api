<template>
  <div
    class="console-segmented-tabs"
    :class="[`console-segmented-tabs--${fit}`, { 'console-segmented-tabs--wrap': wrap }]"
  >
    <SegmentedTabs
      :model-value="modelValue"
      :options="options"
      :aria-label="ariaLabel"
      :fit="fit"
      @update:model-value="(value) => emit('update:modelValue', value)"
    />
  </div>
</template>

<script setup lang="ts">
import { SegmentedTabs } from 'nanocat-ui'
import type { SegmentedOption, SegmentedValue } from 'nanocat-ui'

withDefaults(defineProps<{
  modelValue: SegmentedValue
  options: SegmentedOption[]
  ariaLabel?: string
  fit?: 'stretch' | 'content'
  /** On narrow viewports, let every tab wrap into a grid instead of hiding some behind a horizontal scrollbar. */
  wrap?: boolean
}>(), {
  fit: 'stretch',
  wrap: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: SegmentedValue]
}>()
</script>

<style scoped>
.console-segmented-tabs {
  display: flex;
  min-width: 0;
  width: 100%;
}

.console-segmented-tabs--content {
  width: max-content;
  max-width: 100%;
}

@media (max-width: 1200px) {
  .console-segmented-tabs--wrap :deep(.ui-segmented) {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(5.5rem, 1fr));
    align-items: stretch;
    overflow-x: visible;
  }

  .console-segmented-tabs--wrap :deep(.ui-segmented-btn) {
    justify-content: center;
  }
}
</style>
