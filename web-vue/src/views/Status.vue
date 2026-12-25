<template>
  <div class="status-page">
    <div class="status-frame">
      <header class="status-hero">
        <div class="status-brand-row">
          <div class="status-brand">
            <img src="/logo.svg" alt="" width="28" height="28" />
            <span>倾梦 GPT</span>
          </div>
          <span class="status-public-tag">公开状态页 · 无需登录</span>
        </div>

        <div class="status-hero-body">
          <div class="status-hero-copy">
            <p class="status-eyebrow">SYSTEM STATUS / API HEALTH</p>
            <h1>API 服务状态</h1>
            <p class="status-subtitle">
              基于近期调用结果汇总模型健康度与错误情况。仅展示聚合数据，不包含账号、密钥、提示词和请求内容。
            </p>
          </div>

          <div
            class="status-overall"
            :data-state="overall?.state || 'no_data'"
            role="status"
            aria-live="polite"
          >
            <span class="status-dot" aria-hidden="true"></span>
            <div class="status-overall-copy">
              <p class="status-overall-label">{{ overall?.status_label || '读取中' }}</p>
              <p class="status-overall-meta">
                {{ data?.window_label || '近期调用' }} · 健康度 {{ formatHealth(overall?.health_pct) }}
              </p>
            </div>
          </div>
        </div>
      </header>

      <div class="status-controls">
        <div class="status-window-tabs" role="group" aria-label="统计时间范围">
          <button
            v-for="option in windowOptions"
            :key="option.value"
            type="button"
            class="status-window-btn"
            :class="{ 'is-active': activeWindow === option.value }"
            :aria-pressed="activeWindow === option.value"
            @click="selectWindow(option.value)"
          >
            {{ option.label }}
          </button>
        </div>
        <div class="status-updated">
          <span v-if="data">更新于 {{ data.generated_at_label }}</span>
          <span v-else-if="isFetching">正在获取…</span>
          <button type="button" class="status-refresh" :disabled="isFetching" @click="loadStatus(true)">
            {{ isFetching ? '刷新中' : '立即刷新' }}
          </button>
        </div>
      </div>

      <div v-if="errorMessage && !data" class="status-state-card" role="alert">
        <div>
          <p class="status-state-title">状态数据暂时无法加载</p>
          <p class="status-state-copy">{{ errorMessage }}</p>
        </div>
        <button type="button" class="status-retry" @click="loadStatus(true)">重试</button>
      </div>

      <div v-else-if="!data" class="status-state-card" aria-live="polite">
        <div>
          <p class="status-state-title">正在获取服务状态</p>
          <p class="status-state-copy">读取近期调用的聚合结果，请稍候。</p>
        </div>
      </div>

      <template v-else>
        <p v-if="errorMessage" class="status-inline-error" role="alert">
          刷新失败，当前显示上一次结果：{{ errorMessage }}
        </p>

        <section class="status-summary-grid" aria-label="调用概览">
          <div class="status-stat">
            <p class="status-stat-label">调用次数</p>
            <p class="status-stat-value">{{ formatCount(overall?.calls) }}</p>
            <p class="status-stat-meta">{{ data.window_label }}</p>
          </div>
          <div class="status-stat">
            <p class="status-stat-label">健康度</p>
            <p class="status-stat-value">{{ formatHealth(overall?.health_pct) }}</p>
            <p class="status-stat-meta">成功 / (成功 + 失败 + 限流)</p>
          </div>
          <div class="status-stat" data-tone="danger">
            <p class="status-stat-label">失败</p>
            <p class="status-stat-value">{{ formatCount(overall?.failed) }}</p>
            <p class="status-stat-meta">上游或处理失败</p>
          </div>
          <div class="status-stat" data-tone="warning">
            <p class="status-stat-label">限流</p>
            <p class="status-stat-value">{{ formatCount(overall?.limited) }}</p>
            <p class="status-stat-meta">请求被限流</p>
          </div>
          <div class="status-stat" data-tone="neutral">
            <p class="status-stat-label">文本审核</p>
            <p class="status-stat-value">{{ formatCount(overall?.text_review) }}</p>
            <p class="status-stat-meta">上游内容策略结果，不计入失败</p>
          </div>
        </section>

        <section class="status-section" aria-labelledby="model-health-heading">
          <div class="status-section-head">
            <div>
              <p class="status-section-kicker">MODEL HEALTH</p>
              <h2 id="model-health-heading">模型健康</h2>
            </div>
            <p class="status-section-meta">
              {{ models.length }} 个模型 · 健康条为近 24 小时逐小时状态
            </p>
          </div>

          <div v-if="models.length === 0" class="status-empty">
            <p class="status-empty-title">近期暂无模型调用</p>
            <p class="status-empty-copy">发起请求后，这里会按模型展示健康度与错误。</p>
          </div>

          <div v-else class="model-list">
            <article
              v-for="model in models"
              :key="model.model"
              class="model-card"
              :data-state="model.state"
            >
              <div class="model-head">
                <div class="model-identity">
                  <h3 class="model-name">{{ model.model }}</h3>
                  <span class="model-state-pill" :data-state="model.state">
                    <span class="status-dot" aria-hidden="true"></span>
                    {{ model.status_label }}
                  </span>
                </div>
                <div class="model-health">
                  <span class="model-health-label">{{ data.window_label }}健康度</span>
                  <strong class="model-health-value">{{ formatHealth(model.health_pct) }}</strong>
                </div>
              </div>

              <div
                class="health-strip"
                role="img"
                :aria-label="healthStripLabel(model)"
              >
                <span
                  v-for="block in model.history"
                  :key="block.hour"
                  class="health-cell"
                  :data-state="block.state"
                  :title="healthBlockTitle(block)"
                ></span>
              </div>
              <div class="health-legend">
                <span>24 小时前</span>
                <span class="health-legend-items">
                  <span><i class="legend-dot" data-state="operational"></i>正常</span>
                  <span><i class="legend-dot" data-state="degraded"></i>波动</span>
                  <span><i class="legend-dot" data-state="outage"></i>异常</span>
                  <span><i class="legend-dot" data-state="no_data"></i>无数据</span>
                </span>
                <span>现在</span>
              </div>

              <dl class="model-stats">
                <div>
                  <dt>调用</dt>
                  <dd>{{ formatCount(model.calls) }}</dd>
                </div>
                <div>
                  <dt>成功</dt>
                  <dd>{{ formatCount(model.success) }}</dd>
                </div>
                <div>
                  <dt>失败</dt>
                  <dd>{{ formatCount(model.failed) }}</dd>
                </div>
                <div>
                  <dt>限流</dt>
                  <dd>{{ formatCount(model.limited) }}</dd>
                </div>
                <div>
                  <dt>文本审核</dt>
                  <dd>{{ formatCount(model.text_review) }}</dd>
                </div>
              </dl>

              <div v-if="model.recent_errors.length" class="model-errors">
                <div class="model-errors-head">
                  <p>近 24 小时异常 <span class="model-errors-count">{{ model.recent_errors.length }}</span></p>
                  <button
                    v-if="model.recent_errors.length > 3"
                    type="button"
                    class="model-errors-toggle"
                    :aria-expanded="isModelExpanded(model.model)"
                    @click="toggleModel(model.model)"
                  >
                    {{ isModelExpanded(model.model) ? '收起' : `查看全部 ${model.recent_errors.length} 条` }}
                  </button>
                </div>
                <ol class="incident-list">
                  <li
                    v-for="incident in visibleErrors(model)"
                    :key="`${incident.time}-${incident.status_code}-${incident.error_code}`"
                    class="incident-row"
                    :data-outcome="incident.outcome"
                  >
                    <span class="incident-time">{{ formatIncidentTime(incident.time) }}</span>
                    <span class="incident-label">
                      {{ incident.error_label }}
                      <span class="incident-code">{{ incident.status_code || '—' }} · {{ incident.error_code }}</span>
                    </span>
                    <span class="incident-duration">{{ formatDuration(incident.duration_ms) }}</span>
                  </li>
                </ol>
              </div>
              <p v-else class="model-clean">近 24 小时没有失败或限流记录。</p>
            </article>
          </div>
        </section>

        <section class="status-section status-recent" aria-labelledby="recent-calls-heading">
          <div class="status-section-head">
            <div>
              <p class="status-section-kicker">RECENT CALLS</p>
              <h2 id="recent-calls-heading">最近调用</h2>
            </div>
            <p class="status-section-meta">最新 {{ data.recent_calls.length }} 条 · 不展示请求内容</p>
          </div>

          <div v-if="data.recent_calls.length === 0" class="status-empty">
            <p class="status-empty-copy">近 24 小时暂无调用记录。</p>
          </div>
          <div v-else class="recent-table-wrap">
            <table class="recent-table">
              <thead>
                <tr>
                  <th scope="col">时间</th>
                  <th scope="col">模型</th>
                  <th scope="col">类型</th>
                  <th scope="col">结果</th>
                  <th scope="col">耗时</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="call in data.recent_calls" :key="`${call.time}-${call.model}-${call.outcome}-${call.duration_ms}`">
                  <td class="recent-time">{{ formatIncidentTime(call.time) }}</td>
                  <td class="recent-model">{{ call.model }}</td>
                  <td>{{ call.kind_label }}</td>
                  <td>
                    <span class="outcome-chip" :data-outcome="call.outcome">{{ call.outcome_label }}</span>
                    <span v-if="call.error_label" class="recent-error-label">{{ call.error_label }}</span>
                  </td>
                  <td class="recent-duration">{{ formatDuration(call.duration_ms) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <footer class="status-footer">
          <p>状态依据调用记录自动汇总，每 30 秒刷新；统计时区为 Asia/Shanghai。</p>
          <p>匿名聚合视图 · 无登录、无密钥 · 若需查看单笔请求详情，请登录管理控制台。</p>
        </footer>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  fetchPublicStatus,
  type PublicStatusModel,
  type PublicStatusResponse,
  type PublicStatusWindow,
  type PublicStatusHour,
  type PublicStatusIncident,
} from '@/api/publicStatus'

defineOptions({ name: 'PublicStatus' })

const windowOptions: { value: PublicStatusWindow; label: string }[] = [
  { value: '15m', label: '15 分钟' },
  { value: '1h', label: '1 小时' },
  { value: '24h', label: '24 小时' },
]

const activeWindow = ref<PublicStatusWindow>('1h')
const data = shallowRef<PublicStatusResponse | null>(null)
const isFetching = ref(false)
const errorMessage = ref('')
const expandedModels = ref<Set<string>>(new Set())
let requestSequence = 0
let abortController: AbortController | null = null
let timer: ReturnType<typeof setInterval> | null = null

const overall = computed(() => data.value?.overall || null)
const models = computed(() => data.value?.models || [])

function formatCount(value: number | null | undefined) {
  return new Intl.NumberFormat('zh-CN').format(Math.max(0, Number(value || 0)))
}

function formatHealth(value: number | null | undefined) {
  return value === null || value === undefined ? '—' : `${Number(value).toFixed(1)}%`
}

function formatDuration(value: number | null | undefined) {
  const ms = Math.max(0, Number(value || 0))
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${ms}ms`
}

function formatIncidentTime(value: string) {
  const text = String(value || '')
  if (text.length >= 19) return text.slice(5, 19)
  if (text.length >= 16) return text.slice(5, 16)
  return text
}

function healthBlockTitle(block: PublicStatusHour) {
  const label = block.label || block.hour
  if (block.calls <= 0) return `${label} · 无调用`
  return `${label} · 成功 ${formatCount(block.success)} · 失败 ${formatCount(block.failed)} · 限流 ${formatCount(block.limited)}`
}

function healthStripLabel(model: PublicStatusModel) {
  const unhealthyHours = model.history.filter(block => block.state === 'degraded' || block.state === 'outage').length
  return `${model.model} 近 24 小时健康条，${unhealthyHours} 个小时出现波动或异常`
}

function isModelExpanded(model: string) {
  return expandedModels.value.has(model)
}

function toggleModel(model: string) {
  const next = new Set(expandedModels.value)
  if (next.has(model)) next.delete(model)
  else next.add(model)
  expandedModels.value = next
}

function visibleErrors(model: PublicStatusModel): PublicStatusIncident[] {
  return isModelExpanded(model.model) ? model.recent_errors : model.recent_errors.slice(0, 3)
}

async function loadStatus(force = false) {
  if (isFetching.value && !force) return
  const requestedWindow = activeWindow.value
  const sequence = ++requestSequence
  abortController?.abort()
  abortController = new AbortController()
  isFetching.value = true
  try {
    const result = await fetchPublicStatus(requestedWindow, abortController.signal)
    if (sequence !== requestSequence) return
    data.value = result
    errorMessage.value = ''
  } catch (error) {
    if (sequence !== requestSequence) return
    const aborted = error instanceof DOMException && error.name === 'AbortError'
    if (!aborted) {
      errorMessage.value = error instanceof Error ? error.message : '状态数据暂时不可用'
    }
  } finally {
    if (sequence === requestSequence) isFetching.value = false
  }
}

function selectWindow(next: PublicStatusWindow) {
  if (activeWindow.value === next) return
  activeWindow.value = next
  expandedModels.value = new Set()
  void loadStatus()
}

function startTimer() {
  stopTimer()
  timer = setInterval(() => {
    if (!document.hidden) void loadStatus()
  }, 30_000)
}

function stopTimer() {
  if (timer !== null) clearInterval(timer)
  timer = null
}

function handleVisibilityChange() {
  if (!document.hidden) void loadStatus()
}

onMounted(() => {
  document.title = 'API 服务状态 · 倾梦 GPT'
  void loadStatus()
  startTimer()
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  stopTimer()
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  abortController?.abort()
})
</script>

<style scoped>
.status-page {
  min-height: 100dvh;
  background:
    radial-gradient(circle at 88% -10%, hsl(var(--primary) / 0.1), transparent 32rem),
    hsl(var(--background));
  color: hsl(var(--foreground));
  padding: 28px 20px 44px;
}

.status-frame {
  width: min(1120px, 100%);
  margin: 0 auto;
}

.status-hero {
  border: 1px solid hsl(var(--border));
  border-radius: 22px;
  background: hsl(var(--card));
  box-shadow: 0 18px 55px hsl(222 40% 11% / 0.06);
  padding: 24px 28px 26px;
}

.status-brand-row,
.status-hero-body,
.status-controls,
.status-section-head,
.model-head,
.model-errors-head,
.health-legend {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.status-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  color: hsl(var(--foreground));
  font-size: 15px;
  font-weight: 650;
  letter-spacing: 0.01em;
}

.status-brand img {
  width: 28px;
  height: 28px;
  border-radius: 8px;
}

.status-public-tag {
  border: 1px solid hsl(var(--border));
  border-radius: 999px;
  background: hsl(var(--muted) / 0.35);
  padding: 5px 10px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1;
}

.status-hero-body {
  align-items: flex-end;
  margin-top: 30px;
}

.status-eyebrow,
.status-section-kicker {
  margin: 0;
  color: hsl(var(--primary));
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.16em;
}

.status-hero-copy h1 {
  margin: 7px 0 0;
  font-family: var(--font-heading);
  font-size: 34px;
  line-height: 1.2;
  letter-spacing: -0.02em;
}

.status-subtitle {
  max-width: 640px;
  margin: 10px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 13px;
  line-height: 1.7;
}

.status-overall {
  display: flex;
  min-width: 205px;
  align-items: center;
  gap: 11px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--muted) / 0.35);
  padding: 13px 16px;
}

.status-overall[data-state='operational'],
.model-state-pill[data-state='operational'] {
  border-color: hsl(var(--tone-success-border));
  background: hsl(var(--tone-success-bg) / 0.7);
  color: hsl(var(--tone-success-foreground));
}

.status-overall[data-state='degraded'],
.model-state-pill[data-state='degraded'] {
  border-color: hsl(var(--tone-warning-border));
  background: hsl(var(--tone-warning-bg) / 0.8);
  color: hsl(var(--tone-warning-foreground));
}

.status-overall[data-state='outage'],
.model-state-pill[data-state='outage'] {
  border-color: hsl(var(--tone-error-border));
  background: hsl(var(--tone-error-bg) / 0.8);
  color: hsl(var(--tone-error-foreground));
}

.status-overall[data-state='no_data'],
.model-state-pill[data-state='no_data'] {
  color: hsl(var(--muted-foreground));
}

.status-dot {
  width: 9px;
  height: 9px;
  flex: none;
  border-radius: 999px;
  background: hsl(var(--muted-foreground) / 0.55);
}

.status-overall[data-state='operational'] .status-dot,
.model-state-pill[data-state='operational'] .status-dot {
  background: hsl(var(--tone-success-strong));
}

.status-overall[data-state='degraded'] .status-dot,
.model-state-pill[data-state='degraded'] .status-dot {
  background: hsl(var(--tone-warning-strong));
}

.status-overall[data-state='outage'] .status-dot,
.model-state-pill[data-state='outage'] .status-dot {
  background: hsl(var(--tone-error-strong));
}

.status-overall-copy p {
  margin: 0;
}

.status-overall-label {
  font-size: 15px;
  font-weight: 650;
  line-height: 1.25;
}

.status-overall-meta {
  margin-top: 3px !important;
  opacity: 0.84;
  font-size: 11px;
  line-height: 1.35;
}

.status-controls {
  margin: 18px 0 14px;
  flex-wrap: wrap;
}

.status-window-tabs {
  display: inline-flex;
  gap: 3px;
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--card));
  padding: 3px;
}

.status-window-btn,
.status-refresh,
.status-retry {
  cursor: pointer;
  border: 0;
  font: inherit;
}

.status-window-btn {
  min-height: 34px;
  border-radius: 9px;
  background: transparent;
  padding: 0 14px;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  font-weight: 600;
  transition: background 0.14s ease, color 0.14s ease;
}

.status-window-btn:hover {
  background: hsl(var(--muted) / 0.5);
  color: hsl(var(--foreground));
}

.status-window-btn.is-active {
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
}

.status-updated {
  display: flex;
  align-items: center;
  gap: 10px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.status-refresh {
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--card));
  padding: 6px 10px;
  color: hsl(var(--foreground));
  font-size: 11px;
}

.status-refresh:disabled {
  cursor: default;
  opacity: 0.55;
}

.status-inline-error {
  margin: 0 0 12px;
  border: 1px solid hsl(var(--tone-warning-border));
  border-radius: 10px;
  background: hsl(var(--tone-warning-bg) / 0.55);
  padding: 9px 12px;
  color: hsl(var(--tone-warning-foreground));
  font-size: 12px;
}

.status-state-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 120px;
  border: 1px solid hsl(var(--border));
  border-radius: 18px;
  background: hsl(var(--card));
  padding: 24px;
}

.status-state-title {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
}

.status-state-copy {
  margin: 4px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}

.status-retry {
  border-radius: 8px;
  background: hsl(var(--primary));
  padding: 8px 14px;
  color: hsl(var(--primary-foreground));
  font-size: 12px;
  font-weight: 600;
}

.status-summary-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}

.status-stat {
  min-width: 0;
  border: 1px solid hsl(var(--border));
  border-radius: 15px;
  background: hsl(var(--card));
  padding: 15px 16px;
}

.status-stat-label {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.status-stat-value {
  margin: 7px 0 0;
  font-family: var(--font-mono);
  font-size: 25px;
  font-weight: 600;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.status-stat[data-tone='danger'] .status-stat-value {
  color: hsl(var(--tone-error-foreground));
}

.status-stat[data-tone='warning'] .status-stat-value {
  color: hsl(var(--tone-warning-foreground));
}

.status-stat-meta {
  margin: 6px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.45;
}

.status-section {
  margin-top: 32px;
}

.status-section-head {
  align-items: flex-end;
  margin-bottom: 12px;
}

.status-section-head h2 {
  margin: 5px 0 0;
  font-family: var(--font-heading);
  font-size: 22px;
  line-height: 1.2;
}

.status-section-meta {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  text-align: right;
}

.model-list {
  display: grid;
  gap: 14px;
}

.model-card {
  border: 1px solid hsl(var(--border));
  border-left: 3px solid hsl(var(--tone-success-strong) / 0.7);
  border-radius: 18px;
  background: hsl(var(--card));
  padding: 18px 20px 17px;
}

.model-card[data-state='degraded'] {
  border-left-color: hsl(var(--tone-warning-strong));
}

.model-card[data-state='outage'] {
  border-left-color: hsl(var(--tone-error-strong));
}

.model-card[data-state='no_data'] {
  border-left-color: hsl(var(--border));
}

.model-head {
  align-items: flex-start;
  gap: 12px;
}

.model-identity {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 9px;
}

.model-name {
  margin: 0;
  overflow-wrap: anywhere;
  font-family: var(--font-mono);
  font-size: 19px;
  font-weight: 600;
  line-height: 1.25;
}

.model-state-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid hsl(var(--border));
  border-radius: 999px;
  padding: 4px 8px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
}

.model-health {
  text-align: right;
}

.model-health-label {
  display: block;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  line-height: 1;
}

.model-health-value {
  display: block;
  margin-top: 4px;
  font-family: var(--font-mono);
  font-size: 18px;
  font-weight: 600;
  line-height: 1;
}

.health-strip {
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
  gap: 3px;
  margin-top: 17px;
}

.health-cell {
  height: 22px;
  border-radius: 4px;
  background: hsl(var(--border));
  transition: transform 0.14s ease, filter 0.14s ease;
}

.health-cell:hover {
  transform: scaleY(1.14);
  filter: saturate(1.2);
}

.health-cell[data-state='operational'] {
  background: hsl(var(--tone-success-strong));
}

.health-cell[data-state='degraded'] {
  background: hsl(var(--tone-warning-strong));
}

.health-cell[data-state='outage'] {
  background: hsl(var(--tone-error-strong));
}

.health-cell[data-state='no_data'] {
  background: hsl(var(--border));
}

.health-legend {
  margin-top: 8px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}

.health-legend-items {
  display: inline-flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}

.health-legend-items > span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.legend-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: hsl(var(--border));
}

.legend-dot[data-state='operational'] {
  background: hsl(var(--tone-success-strong));
}

.legend-dot[data-state='degraded'] {
  background: hsl(var(--tone-warning-strong));
}

.legend-dot[data-state='outage'] {
  background: hsl(var(--tone-error-strong));
}

.model-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  margin: 14px 0 0;
}

.model-stats > div {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-right: 22px;
}

.model-stats dt {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.model-stats dd {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.model-errors {
  margin-top: 16px;
  border-top: 1px solid hsl(var(--border));
  padding-top: 12px;
}

.model-errors-head {
  align-items: baseline;
}

.model-errors-head p {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 12px;
  font-weight: 600;
}

.model-errors-count {
  margin-left: 4px;
  border-radius: 999px;
  background: hsl(var(--tone-error-bg));
  padding: 2px 6px;
  color: hsl(var(--tone-error-foreground));
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
}

.model-errors-toggle {
  cursor: pointer;
  border: 0;
  background: transparent;
  padding: 4px 0;
  color: hsl(var(--primary));
  font: inherit;
  font-size: 11px;
}

.incident-list {
  display: grid;
  gap: 6px;
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
}

.incident-row {
  display: grid;
  grid-template-columns: 108px minmax(0, 1fr) auto;
  gap: 10px;
  align-items: baseline;
  border-radius: 8px;
  background: hsl(var(--muted) / 0.33);
  padding: 7px 9px;
  font-size: 12px;
}

.incident-time,
.incident-duration,
.incident-code {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.incident-time {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.incident-label {
  min-width: 0;
  color: hsl(var(--foreground));
  overflow-wrap: anywhere;
}

.incident-row[data-outcome='rate_limited'] .incident-label {
  color: hsl(var(--tone-warning-foreground));
}

.incident-row[data-outcome='failed'] .incident-label {
  color: hsl(var(--tone-error-foreground));
}

.incident-code {
  display: inline-block;
  margin-left: 6px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 400;
}

.incident-duration {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.model-clean {
  margin: 14px 0 0;
  border-top: 1px solid hsl(var(--border));
  padding-top: 11px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}

.status-recent {
  border: 1px solid hsl(var(--border));
  border-radius: 18px;
  background: hsl(var(--card));
  padding: 18px 20px;
}

.status-recent .status-section-head {
  margin-bottom: 10px;
}

.recent-table-wrap {
  overflow-x: auto;
  scrollbar-width: thin;
}

.recent-table {
  width: 100%;
  min-width: 680px;
  border-collapse: collapse;
  font-size: 12px;
}

.recent-table th {
  border-bottom: 1px solid hsl(var(--border));
  padding: 8px 10px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 600;
  text-align: left;
  white-space: nowrap;
}

.recent-table td {
  border-bottom: 1px solid hsl(var(--border) / 0.72);
  padding: 9px 10px;
  color: hsl(var(--foreground));
  white-space: nowrap;
}

.recent-table tbody tr:last-child td {
  border-bottom: 0;
}

.recent-time,
.recent-duration {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.recent-model {
  font-family: var(--font-mono);
  font-size: 11px;
}

.outcome-chip {
  display: inline-block;
  border-radius: 999px;
  background: hsl(var(--tone-success-bg));
  padding: 3px 7px;
  color: hsl(var(--tone-success-foreground));
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
}

.outcome-chip[data-outcome='failed'] {
  background: hsl(var(--tone-error-bg));
  color: hsl(var(--tone-error-foreground));
}

.outcome-chip[data-outcome='rate_limited'] {
  background: hsl(var(--tone-warning-bg));
  color: hsl(var(--tone-warning-foreground));
}

.outcome-chip[data-outcome='text_review'] {
  background: hsl(var(--tone-info-bg));
  color: hsl(var(--tone-info-foreground));
}

.recent-error-label {
  margin-left: 6px;
  color: hsl(var(--tone-error-foreground));
  font-size: 11px;
}

.status-empty {
  border: 1px dashed hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
  padding: 22px;
}

.status-empty-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}

.status-empty-copy {
  margin: 5px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}

.status-footer {
  display: flex;
  justify-content: space-between;
  gap: 18px;
  margin-top: 22px;
  padding: 0 2px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.6;
}

.status-footer p {
  margin: 0;
}

.status-page button:focus-visible {
  outline: 2px solid hsl(var(--primary));
  outline-offset: 2px;
}

@media (max-width: 880px) {
  .status-summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .status-summary-grid .status-stat:last-child {
    grid-column: span 2;
  }
}

@media (max-width: 640px) {
  .status-page {
    padding: 14px 12px 30px;
  }

  .status-hero {
    border-radius: 18px;
    padding: 18px 16px 20px;
  }

  .status-public-tag {
    font-size: 10px;
  }

  .status-hero-body {
    align-items: stretch;
    flex-direction: column;
    gap: 18px;
    margin-top: 24px;
  }

  .status-hero-copy h1 {
    font-size: 28px;
  }

  .status-overall {
    width: 100%;
    min-width: 0;
  }

  .status-controls {
    align-items: flex-start;
    flex-direction: column;
    gap: 10px;
  }

  .status-window-tabs {
    width: 100%;
  }

  .status-window-btn {
    flex: 1;
    min-height: 40px;
    padding: 0 8px;
  }

  .status-updated {
    width: 100%;
    justify-content: space-between;
  }

  .status-summary-grid {
    gap: 9px;
  }

  .status-stat {
    border-radius: 12px;
    padding: 12px;
  }

  .status-stat-value {
    font-size: 22px;
  }

  .status-section {
    margin-top: 26px;
  }

  .status-section-head {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }

  .status-section-meta {
    text-align: left;
  }

  .model-card {
    border-radius: 15px;
    padding: 15px 14px;
  }

  .model-head {
    gap: 8px;
  }

  .model-name {
    font-size: 16px;
  }

  .model-health-value {
    font-size: 16px;
  }

  .health-legend {
    font-size: 9px;
  }

  .health-legend-items {
    gap: 6px;
  }

  .incident-row {
    grid-template-columns: 1fr auto;
  }

  .incident-time {
    grid-column: 1 / -1;
  }

  .incident-code {
    display: block;
    margin: 4px 0 0;
  }

  .status-recent {
    padding: 15px 14px;
  }

  .status-footer {
    flex-direction: column;
    gap: 4px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .health-cell,
  .status-window-btn {
    transition: none;
  }
}
</style>
