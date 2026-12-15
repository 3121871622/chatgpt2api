<template>
  <section
    class="account-selection-bar"
    :class="{ 'account-selection-bar--active': selectedCount > 0 }"
    aria-label="账号选择与批量操作"
  >
    <div class="account-selection-bar__summary">
      <span class="account-selection-bar__count">
        已选 <strong class="tabular-nums">{{ selectedCount }}</strong> 个
      </span>
      <span class="account-selection-bar__totals">
        当前筛选 {{ matchingTotal }} 个 · 全部账号 {{ allTotal }} 个
      </span>
      <StateBadge
        v-if="scopedSelectionActive"
        :tone="selectionScopeMode === 'all' ? 'info' : 'warning'"
        size="xs"
      >
        {{ selectionScopeMode === 'all' ? '范围：全部账号' : '范围：当前筛选全部' }}
      </StateBadge>
      <span
        v-if="filterSummary"
        class="account-selection-bar__filter"
        :title="filterSummary"
      >
        筛选：{{ filterSummary }}
      </span>
    </div>

    <div class="account-selection-bar__actions">
      <span v-if="selectedCount === 0" class="text-[11px] text-muted-foreground">
        勾选账号或“全选当前筛选”后执行批量操作
      </span>
      <Button
        v-if="!allMatchingSelected && matchingTotal > 0"
        size="xs"
        variant="outline"
        :disabled="disabled"
        @click="emit('select-matching')"
      >
        全选当前筛选 ({{ matchingTotal }})
      </Button>
      <Button
        size="xs"
        variant="outline"
        :disabled="disabled || selectedCount === 0"
        @click="emit('clear')"
      >
        清空选择
      </Button>
      <FloatingActionMenu
        label="批量操作"
        :items="batchMenuItems"
        :disabled="disabled || selectedCount === 0"
        align="left"
        trigger-class="shrink-0 whitespace-nowrap"
        @select="emit('batch-action', $event)"
      />
    </div>
  </section>
</template>

<script setup lang="ts">
import type { ActionMenuItem } from 'nanocat-ui'
import { Button } from 'nanocat-ui'

import FloatingActionMenu from '@/components/ai/FloatingActionMenu.vue'
import StateBadge from '@/components/ai/StateBadge.vue'

withDefaults(defineProps<{
  selectedCount: number
  matchingTotal: number
  allTotal: number
  scopedSelectionActive: boolean
  selectionScopeMode: 'explicit' | 'filter' | 'all'
  allMatchingSelected: boolean
  filterSummary: string
  batchMenuItems: ActionMenuItem[]
  disabled?: boolean
}>(), {
  disabled: false,
})

const emit = defineEmits<{
  (e: 'clear'): void
  (e: 'select-matching'): void
  (e: 'batch-action', key: string): void
}>()
</script>

<style scoped>
.account-selection-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  border: 1px solid hsl(var(--border) / 0.82);
  border-radius: 12px;
  background: hsl(var(--muted) / 0.16);
  padding: 8px 12px;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.account-selection-bar--active {
  border-color: hsl(var(--primary) / 0.38);
  background: hsl(var(--primary) / 0.05);
}

.account-selection-bar__summary {
  display: flex;
  min-width: 0;
  flex: 1 1 22rem;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  font-size: 12px;
}

.account-selection-bar__count {
  color: hsl(var(--foreground));
  font-weight: 600;
}

.account-selection-bar__totals {
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.account-selection-bar__filter {
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-selection-bar__actions {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

@media (max-width: 640px) {
  .account-selection-bar__actions {
    width: 100%;
  }
}
</style>
