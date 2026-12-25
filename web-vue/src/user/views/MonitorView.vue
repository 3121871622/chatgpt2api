<template>
  <div class="up-view up-monitorview">
    <PageHead eyebrow="SYSTEM STATUS" title="监控">
      <template #actions>
        <select v-model="windowKey" class="up-monitor-select" aria-label="监控时间范围" @change="load">
          <option value="15m">最近 15 分钟</option>
          <option value="1h">最近 1 小时</option>
          <option value="24h">最近 24 小时</option>
        </select>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="loading ? '正在刷新' : '刷新监控'"
          :title="loading ? '正在刷新' : '刷新'"
          :disabled="loading"
          @click="load"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
      </template>
      查看全平台调用健康与成功率；页面每 30 秒自动刷新。
    </PageHead>

    <StateBox
      v-if="!data && loading"
      title="正在加载监控数据"
      message="正在读取全平台健康状态。"
      tone="muted"
    >
      <div class="up-skelrows" aria-hidden="true"><div class="up-skel up-skel--row"></div></div>
    </StateBox>
    <StateBox v-else-if="!data && error" tone="error" title="监控加载失败" :message="error">
      <button type="button" class="up-btn up-btn--sm" @click="load">重试</button>
    </StateBox>

    <template v-else-if="data">
      <div v-if="error" class="up-alert up-alert--warning up-mb16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">监控数据可能不是最新：{{ error }} <button type="button" class="up-linkbtn" @click="load">重试</button></div>
      </div>

      <section class="up-statushero" aria-labelledby="up-monitor-health-title">
        <div class="up-statushero__top">
          <div class="up-statushero__main">
            <p class="up-kicker">SYSTEM STATUS · {{ data.window_label || data.window }}</p>
            <div class="up-statushero__state">
              <span class="up-monitorstate" :class="`up-monitorstate--${stateTone(data.public.overall.state)}`" aria-hidden="true"></span>
              <h2 id="up-monitor-health-title">{{ data.public.overall.status_label || '状态读取中' }}</h2>
            </div>
            <p class="up-statushero__hint">
              全平台调用成功率（含文本提示）；仅展示比率，不显示调用次数。
            </p>
          </div>
          <div class="up-statushero__score">
            <strong class="up-statushero__value">{{ formatPercent(data.public.overall.success_rate) }}</strong>
            <span class="up-statushero__label">全平台调用成功率</span>
            <span class="up-statushero__sub">文本提示 {{ formatPercent(data.public.overall.text_review_pct) }}</span>
          </div>
        </div>

        <div class="up-statusbars" role="img" aria-label="近 24 小时全平台调用成功率条形统计">
          <span
            v-for="point in data.public.history"
            :key="point.hour || point.label"
            class="up-statusbar"
            :class="`is-${stateTone(point.state)}`"
            :title="`${point.label || '时段'} · 成功率 ${formatPercent(point.success_rate)}`"
          ></span>
        </div>
        <div class="up-statusbarlabels">
          <span>24 小时前</span>
          <span>现在{{ data.generated_at_label ? ` · 更新于 ${data.generated_at_label}` : '' }}</span>
        </div>
        <div class="up-statuslegend" aria-label="状态颜色说明">
          <span><i class="is-success"></i>正常 ≥99%</span>
          <span><i class="is-warning"></i>波动 95–99%</span>
          <span><i class="is-danger"></i>异常 &lt;95%</span>
          <span><i class="is-muted"></i>暂无数据</span>
        </div>
      </section>

      <section class="up-card up-monitormodelscard" aria-labelledby="up-monitor-models-title">
        <div class="up-card__head">
          <div>
            <p class="up-kicker">PLATFORM MODELS · {{ data.window_label || data.window }}</p>
            <h2 id="up-monitor-models-title" class="up-card__title">模型健康</h2>
          </div>
        </div>
        <p v-if="!data.public.models.length" class="up-hint">这个时间范围内暂无模型调用数据。</p>
        <div v-else class="up-monitormodels">
          <div v-for="model in data.public.models" :key="model.model" class="up-monitormodel">
            <div class="min-w-0">
              <p class="up-monitormodel__name up-mono">{{ model.model }}</p>
              <p class="up-hint">{{ model.status_label }} · 文本提示 {{ formatPercent(model.text_review_pct) }}</p>
            </div>
            <div class="up-monitormodel__score">
              <span :class="`up-monitorstate up-monitorstate--${stateTone(model.state)}`" aria-hidden="true"></span>
              <strong>{{ formatPercent(model.success_rate) }}</strong>
            </div>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, monitorApi } from '../api'
import type { PortalMonitorData } from '../types'

const data = ref<PortalMonitorData | null>(null)
const loading = ref(true)
const error = ref('')
const windowKey = ref<'15m' | '1h' | '24h'>('1h')
let refreshTimer: number | undefined
let disposed = false
let loadSeq = 0

function formatPercent(value: number | undefined | null): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return `${Number(value).toFixed(1).replace(/\.0$/, '')}%`
}

function stateTone(state: string | undefined): 'success' | 'warning' | 'danger' | 'muted' {
  if (state === 'operational') return 'success'
  if (state === 'degraded') return 'warning'
  if (state === 'outage') return 'danger'
  return 'muted'
}

async function load(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  if (!data.value) error.value = ''
  try {
    const result = await monitorApi.load(windowKey.value)
    if (disposed || seq !== loadSeq) return
    data.value = result
    error.value = ''
  } catch (err) {
    if (disposed || seq !== loadSeq) return
    error.value = errorMessage(err, '监控数据加载失败')
  } finally {
    if (!disposed && seq === loadSeq) loading.value = false
  }
}

onMounted(() => {
  void load()
  refreshTimer = window.setInterval(() => { void load() }, 30_000)
})

onUnmounted(() => {
  disposed = true
  if (refreshTimer !== undefined) window.clearInterval(refreshTimer)
})
</script>

<style scoped>
.up-monitor-select {
  height: 32px;
  padding: 0 8px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: 12px;
}
.up-statushero {
  margin-bottom: 12px;
  padding: 20px 24px;
  border: 1px solid hsl(var(--border));
  border-radius: 16px;
  background: hsl(var(--card));
}
.up-statushero__top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-start;
  gap: 18px;
  margin-bottom: 22px;
}
.up-statushero__main { min-width: 0; }
.up-statushero__state {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 4px;
}
.up-statushero__state h2 {
  margin: 0;
  font-size: 26px;
  font-weight: 600;
  letter-spacing: -0.02em;
}
.up-statushero__hint {
  margin: 8px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  line-height: 1.65;
}
.up-statushero__score {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  text-align: right;
}
.up-statushero__value {
  color: #10a37f;
  font-family: var(--font-mono);
  font-size: 40px;
  font-weight: 600;
  line-height: 1.05;
  letter-spacing: -0.03em;
}
.up-statushero__label {
  color: hsl(var(--foreground));
  font-size: 12px;
  font-weight: 500;
}
.up-statushero__sub {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-statusbars {
  display: grid;
  grid-template-columns: repeat(24, minmax(3px, 1fr));
  align-items: stretch;
  gap: 3px;
  height: 38px;
}
.up-statusbar {
  display: block;
  min-width: 2px;
  border-radius: 3px;
  background: hsl(var(--border));
}
.up-statusbar.is-success { background: #10a37f; }
.up-statusbar.is-warning { background: #d97706; }
.up-statusbar.is-danger { background: #dc4c3e; }
.up-statusbar.is-muted { background: hsl(var(--border)); }
.up-statusbarlabels {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-top: 6px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}
.up-statuslegend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 14px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}
.up-statuslegend i {
  display: inline-block;
  width: 9px;
  height: 9px;
  margin-right: 4px;
  border-radius: 2px;
  background: hsl(var(--border));
  vertical-align: -1px;
}
.up-statuslegend i.is-success { background: #10a37f; }
.up-statuslegend i.is-warning { background: #d97706; }
.up-statuslegend i.is-danger { background: #dc4c3e; }
.up-monitorstate {
  display: inline-block;
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 999px;
  background: hsl(var(--muted-foreground));
}
.up-monitorstate--success { background: #10b981; }
.up-monitorstate--warning { background: #f59e0b; }
.up-monitorstate--danger { background: #ef4444; }
.up-monitorstate--muted { background: hsl(var(--muted-foreground)); }
.up-monitormodelscard { margin-bottom: 12px; }
.up-monitormodels {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.up-monitormodel {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid hsl(var(--border));
}
.up-monitormodel:first-child { border-top: 0; }
.up-monitormodel__name {
  margin: 0;
  overflow-wrap: anywhere;
  color: hsl(var(--foreground));
  font-size: 12px;
  font-weight: 500;
}
.up-monitormodel__score {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 12px;
}
@media (max-width: 520px) {
  .up-statushero { padding: 14px; }
  .up-statushero__value { font-size: 32px; }
  .up-statusbar { border-radius: 2px; }
  .up-statusbars { gap: 2px; height: 30px; }
}
</style>
