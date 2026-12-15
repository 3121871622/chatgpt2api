<template>
  <section class="account-summary" aria-label="凭据健康汇总">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <p class="text-xs text-muted-foreground">全池凭据汇总 · 点击卡片按该项筛选（会清除其他筛选）</p>
      <div class="flex flex-wrap items-center gap-2">
        <span
          v-if="loading"
          class="inline-flex items-center gap-1 text-xs text-muted-foreground"
          role="status"
        >
          <Icon icon="lucide:loader-circle" class="h-3.5 w-3.5 animate-spin" />
          统计刷新中…
        </span>
        <span v-else-if="error && summary" class="text-xs text-amber-600 dark:text-amber-400">
          统计刷新失败，显示上次结果
        </span>
        <Button
          v-if="error && summary"
          size="xs"
          variant="outline"
          @click="emit('retry')"
        >
          重试统计
        </Button>
      </div>
    </div>

    <div
      v-if="error && !summary"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-700/70 dark:bg-amber-950/30 dark:text-amber-200"
      role="status"
    >
      <span class="inline-flex min-w-0 items-center gap-2">
        <Icon icon="lucide:triangle-alert" class="h-4 w-4 shrink-0" />
        <span class="min-w-0 break-words">凭据汇总加载失败（不影响账号列表）：{{ error }}</span>
      </span>
      <Button size="xs" variant="outline" @click="emit('retry')">
        重试统计
      </Button>
    </div>

    <div v-else class="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-6">
      <button
        v-for="card in cards"
        :key="card.key"
        type="button"
        class="account-summary-card"
        :class="[`is-tone-${card.tone}`, { 'is-active': activeKey === card.key }]"
        :aria-pressed="activeKey === card.key"
        :disabled="loading && !summary"
        :title="card.hint"
        @click="emit('select', card.key)"
      >
        <span class="account-summary-card__label">{{ card.label }}</span>
        <strong class="account-summary-card__value">{{ card.value }}</strong>
        <span class="account-summary-card__meta">{{ card.meta }}</span>
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { Button } from 'nanocat-ui'

import type {
  AccountCredentialSummaryView,
  AccountSummaryCardKey,
} from './accountCredentialSummaryRuntime'

type SummaryCardTone = 'neutral' | 'success' | 'info' | 'warning' | 'danger'

type SummaryCardItem = {
  key: AccountSummaryCardKey
  label: string
  value: string
  meta: string
  tone: SummaryCardTone
  hint: string
}

const props = withDefaults(defineProps<{
  summary: AccountCredentialSummaryView | null
  loading?: boolean
  error?: string
  activeKey?: AccountSummaryCardKey | ''
}>(), {
  loading: false,
  error: '',
  activeKey: '',
})

const emit = defineEmits<{
  (e: 'select', key: AccountSummaryCardKey): void
  (e: 'retry'): void
}>()

function formatCount(value: number | undefined): string {
  if (!props.summary) return props.loading ? '…' : '—'
  return (value || 0).toLocaleString('zh-CN')
}

function percentText(value: number | undefined, total: number | undefined): string {
  const safeTotal = Number(total || 0)
  if (safeTotal <= 0) return '—'
  return `${Math.round((Number(value || 0) / safeTotal) * 100)}%`
}

const cards = computed<SummaryCardItem[]>(() => {
  const summary = props.summary
  return [
    {
      key: 'all',
      label: '账号总数',
      value: formatCount(summary?.total),
      meta: '点击查看全部',
      tone: 'neutral',
      hint: '清除筛选，查看全部账号',
    },
    {
      key: 'usable',
      label: '可用（AT 有效）',
      value: formatCount(summary?.usable),
      meta: `占比 ${percentText(summary?.usable, summary?.total)}`,
      tone: 'success',
      hint: '筛选可用（AT 有效）的账号',
    },
    {
      key: 'recoverable',
      label: '可恢复（AT 失效·RT 可用）',
      value: formatCount(summary?.recoverable),
      meta: '刷新 AT 可恢复',
      tone: 'info',
      hint: '筛选可恢复账号',
    },
    {
      key: 'at_expiring',
      label: 'AT 临期',
      value: formatCount(summary?.accessExpiring),
      meta: '即将过期，建议批量刷新',
      tone: 'warning',
      hint: '筛选 AT 临期账号',
    },
    {
      key: 'rt_invalid',
      label: 'RT 失效',
      value: formatCount(summary?.refreshInvalid),
      meta: '无法自动续期 AT',
      tone: 'danger',
      hint: '筛选 RT 失效账号',
    },
    {
      key: 'unavailable',
      label: '死号（AT+RT 失效）',
      value: formatCount(summary?.unavailable),
      meta: '建议清理',
      tone: 'danger',
      hint: '筛选 AT+RT 都失效的账号',
    },
  ]
})
</script>

<style scoped>
.account-summary {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.account-summary-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  border: 1px solid hsl(var(--border) / 0.82);
  border-radius: 14px;
  background: hsl(var(--card));
  padding: 9px 12px;
  text-align: left;
  transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
  cursor: pointer;
}

.account-summary-card:hover:not(:disabled) {
  border-color: hsl(var(--primary) / 0.45);
  background: hsl(var(--primary) / 0.03);
}

.account-summary-card:focus-visible {
  outline: 2px solid hsl(var(--primary) / 0.55);
  outline-offset: 2px;
}

.account-summary-card:disabled {
  cursor: default;
  opacity: 0.72;
}

.account-summary-card.is-active {
  border-color: hsl(var(--primary) / 0.7);
  background: hsl(var(--primary) / 0.08);
  box-shadow: 0 0 0 1px hsl(var(--primary) / 0.25);
}

.account-summary-card__label {
  display: block;
  max-width: 100%;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-summary-card__value {
  display: block;
  color: hsl(var(--foreground));
  font-size: 19px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  line-height: 1.25;
}

.account-summary-card__meta {
  display: block;
  max-width: 100%;
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-summary-card.is-tone-success .account-summary-card__value {
  color: rgb(5 150 105);
}

.account-summary-card.is-tone-info .account-summary-card__value {
  color: rgb(2 132 199);
}

.account-summary-card.is-tone-warning .account-summary-card__value {
  color: rgb(217 119 6);
}

.account-summary-card.is-tone-danger .account-summary-card__value {
  color: rgb(225 29 72);
}

:global(.dark) .account-summary-card.is-tone-success .account-summary-card__value {
  color: rgb(52 211 153);
}

:global(.dark) .account-summary-card.is-tone-info .account-summary-card__value {
  color: rgb(56 189 248);
}

:global(.dark) .account-summary-card.is-tone-warning .account-summary-card__value {
  color: rgb(251 191 36);
}

:global(.dark) .account-summary-card.is-tone-danger .account-summary-card__value {
  color: rgb(251 113 133);
}

@media (max-width: 640px) {
  .account-summary-card {
    padding: 8px 10px;
  }

  .account-summary-card__value {
    font-size: 17px;
  }
}
</style>
