<template>
  <article
    class="logs-mobile-card"
    :class="{ 'logs-mobile-card--selected': selected }"
    :aria-label="`日志 ${item.time || item.id}`"
  >
    <header class="logs-mobile-card__head">
      <Checkbox
        class="logs-mobile-card__select"
        :model-value="selected"
        :aria-label="`选择日志 ${item.time || item.id}`"
        @update:model-value="handleSelect"
      />
      <div class="logs-mobile-card__time">
        <span class="logs-mobile-card__clock">{{ timeDisplay.primary }}</span>
        <span v-if="timeDisplay.secondary" class="logs-mobile-card__date">{{ timeDisplay.secondary }}</span>
      </div>
      <div class="logs-mobile-card__status">
        <StateBadge :tone="statusTone(item)" shape="rounded">
          {{ statusLabel(item) }}
        </StateBadge>
      </div>
    </header>

    <div class="logs-mobile-card__request">
      <div class="logs-mobile-card__request-head">
        <span v-if="request.kind" class="logs-mobile-card__kind">{{ request.kind }}</span>
        <span class="logs-mobile-card__model">{{ request.primary || '-' }}</span>
      </div>
      <p v-if="request.secondary" class="logs-mobile-card__endpoint">{{ request.secondary }}</p>
      <p v-if="request.parameters" class="logs-mobile-card__endpoint">{{ request.parameters }}</p>
    </div>

    <p v-if="summary" class="logs-mobile-card__summary" :title="summary">{{ summary }}</p>

    <dl class="logs-mobile-card__facts">
      <div class="logs-mobile-card__fact">
        <dt>耗时</dt>
        <dd class="logs-mobile-card__mono">
          <span
            v-if="durationDisplay.total"
            class="logs-mobile-card__duration"
            :class="`logs-mobile-card__duration--${durationTone}`"
          >{{ durationDisplay.total }}</span>
          <span v-else>-</span>
        </dd>
      </div>
      <div class="logs-mobile-card__fact">
        <dt>执行</dt>
        <dd>{{ execution.primary || '-' }}</dd>
      </div>
      <div class="logs-mobile-card__fact">
        <dt>分辨率</dt>
        <dd class="logs-mobile-card__mono">{{ resolution || '-' }}</dd>
      </div>
      <div class="logs-mobile-card__fact">
        <dt>结果</dt>
        <dd :class="{ 'logs-mobile-card__danger': failed }">{{ outcome || '-' }}</dd>
      </div>
    </dl>

    <p v-if="durationDisplay.breakdown" class="logs-mobile-card__detail">{{ durationDisplay.breakdown }}</p>
    <p v-if="execution.secondary || item.accountSwitchCount" class="logs-mobile-card__detail">
      <span v-if="execution.secondary" class="logs-mobile-card__detail-text">{{ execution.secondary }}</span>
      <MetaChip v-if="item.accountSwitchCount" size="xs" tone="warning" chip-class="shrink-0">
        切换 {{ item.accountSwitchCount }} 次
      </MetaChip>
    </p>
    <p v-if="diagnostics" class="logs-mobile-card__diagnostics">{{ diagnostics }}</p>

    <div v-if="item.imageUrls.length" class="logs-mobile-card__media">
      <LogImagePreviewCell
        :image-urls="item.imageUrls"
        :first-image-broken="firstImageBroken"
        :alt="item.preview || '日志结果图片'"
        @preview-click="emit('open-detail', item)"
        @image-error="handleImageError"
      />
    </div>

    <footer class="logs-mobile-card__actions">
      <Button size="sm" variant="outline" @click="emit('open-detail', item)">
        查看详情
      </Button>
      <Button
        size="sm"
        variant="ghost"
        root-class="text-rose-600 hover:text-rose-700"
        @click="emit('request-delete-log', item)"
      >
        删除
      </Button>
    </footer>
  </article>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Checkbox } from 'nanocat-ui'

import LogImagePreviewCell from '@/components/ai/LogImagePreviewCell.vue'
import MetaChip from '@/components/ai/MetaChip.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import type { SystemLogRow } from '@/api/logs'
import {
  executionDisplay,
  logDurationDisplay,
  logDurationTone,
  outcomeText,
  requestDisplay,
  resultDiagnostics,
  statusLabel,
  statusTone,
  summaryText,
} from '@/views/logs/logsView'

const props = defineProps<{
  item: SystemLogRow
  selected: boolean
  firstImageBroken: boolean
}>()

const emit = defineEmits<{
  (e: 'toggle-selection', id: string, checked: boolean): void
  (e: 'open-detail', item: SystemLogRow): void
  (e: 'request-delete-log', item: SystemLogRow): void
  (e: 'image-error', url: string): void
}>()

const request = computed(() => requestDisplay(props.item))
const execution = computed(() => executionDisplay(props.item))
const outcome = computed(() => outcomeText(props.item))
const diagnostics = computed(() => resultDiagnostics(props.item))
const summary = computed(() => summaryText(props.item) || props.item.preview)
const resolution = computed(() => props.item.presentation.result.resolution || '')
const failed = computed(() => props.item.presentation.is_failure)
const durationDisplay = computed(() => logDurationDisplay(props.item))
const durationTone = computed(() => logDurationTone(props.item))
const timeDisplay = computed(() => {
  const value = props.item.time.trim()
  const match = value.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})/)
  if (!match) return { primary: value || '-', secondary: '' }
  return { primary: match[2], secondary: match[1] }
})

function handleSelect(checked: boolean) {
  emit('toggle-selection', props.item.id, checked)
}

function handleImageError(_event: Event, url: string) {
  emit('image-error', url)
}
</script>

<style scoped>
.logs-mobile-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid hsl(var(--border) / 0.88);
  border-radius: 12px;
  background-color: hsl(var(--card));
  box-shadow: 0 1px 2px rgb(15 23 42 / 0.03);
  overflow-wrap: anywhere;
}

.logs-mobile-card--selected {
  border-color: hsl(var(--primary) / 0.65);
  background-color: hsl(var(--primary) / 0.05);
  box-shadow: inset 2px 0 0 hsl(var(--primary));
}

.logs-mobile-card__head {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}

.logs-mobile-card__select {
  flex: 0 0 auto;
  min-width: 32px;
  min-height: 32px;
  justify-content: center;
}

.logs-mobile-card__time {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 6px;
}

.logs-mobile-card__clock {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.01em;
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
}

.logs-mobile-card__date {
  font-size: 10px;
  line-height: 1.4;
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
}

.logs-mobile-card__status {
  margin-left: auto;
  flex: 0 0 auto;
}

.logs-mobile-card__request {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.logs-mobile-card__request-head {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.logs-mobile-card__kind {
  flex: 0 0 auto;
  padding: 1px 5px;
  border: 1px solid hsl(var(--border) / 0.9);
  border-radius: 6px;
  background-color: hsl(var(--muted) / 0.62);
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.5;
  white-space: nowrap;
}

.logs-mobile-card__model {
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  color: hsl(var(--foreground));
}

.logs-mobile-card__endpoint {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.5;
  color: hsl(var(--muted-foreground));
}

.logs-mobile-card__summary {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  font-size: 12px;
  line-height: 1.55;
  color: hsl(var(--foreground) / 0.86);
}

.logs-mobile-card__facts {
  display: grid;
  min-width: 0;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 12px;
  margin: 0;
  padding: 8px 10px;
  border: 1px solid hsl(var(--border) / 0.55);
  border-radius: 8px;
  background-color: hsl(var(--background) / 0.6);
}

.logs-mobile-card__fact {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 1px;
}

.logs-mobile-card__fact dt {
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.4;
  letter-spacing: 0.04em;
  color: hsl(var(--muted-foreground));
}

.logs-mobile-card__fact dd {
  margin: 0;
  font-size: 12px;
  line-height: 1.45;
  color: hsl(var(--foreground));
}

.logs-mobile-card__mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.logs-mobile-card__duration--success {
  color: hsl(var(--tone-success-strong));
}

.logs-mobile-card__duration--warning {
  color: hsl(var(--tone-warning-strong));
}

.logs-mobile-card__duration--danger {
  color: hsl(var(--tone-error-strong));
}

.logs-mobile-card__duration--info {
  color: hsl(var(--tone-info-strong));
}

.logs-mobile-card__duration--muted {
  color: hsl(var(--muted-foreground));
}

.logs-mobile-card__danger {
  color: hsl(var(--tone-error-strong));
}

.logs-mobile-card__detail {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 6px;
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: hsl(var(--muted-foreground));
}

.logs-mobile-card__detail-text {
  min-width: 0;
}

.logs-mobile-card__diagnostics {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: hsl(var(--muted-foreground));
}

.logs-mobile-card__media {
  display: flex;
  min-width: 0;
}

.logs-mobile-card__actions {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
  padding-top: 2px;
}

.logs-mobile-card__actions > * {
  min-width: 0;
  flex: 1 1 0;
}
</style>
