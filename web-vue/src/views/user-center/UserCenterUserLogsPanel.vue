<template>
  <div ref="layoutRoot" class="space-y-4" :class="{ 'uc-logs-compact': !wideLayout }">
    <PanelHeader title="用户调用日志" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          只查看 owner 属于用户端的调用（附用户邮箱与 user_id、计费金额）；可按日期范围、用户、模型、状态、端点与关键词筛选。总系统日志仍照旧。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="busy" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox tone="info" size="sm">
      <div class="space-y-1 text-xs leading-5">
        <p class="font-medium text-foreground">仅用户域调用 · 总日志仍统计全部</p>
        <p>
          本页只显示 owner 属于用户端的调用（同时展示用户邮箱与 user_id）；系统、管理员及未归属调用不在此页。
          总系统日志不受影响，仍显示全部调用；本页的筛选计数与统计也只覆盖用户域。
        </p>
      </div>
    </CalloutBox>

    <MetricStrip :items="metricItems" columns-class="grid-cols-2 md:grid-cols-3 xl:grid-cols-6" density="compact" />

    <CalloutBox tone="info" size="sm">
      <div class="space-y-1 text-xs leading-5">
        <p class="font-medium text-foreground">当日经营（Asia/Shanghai）· 金额来自持久化计费记录</p>
        <p>用户消费/退款/净收入/充值按 billing 与充值表统计；上游成本尚未采集，当日毛利先显示“—”，不会把无成本数据当成利润。</p>
        <p>{{ rangeBillingText }}</p>
      </div>
    </CalloutBox>
    <MetricStrip :items="todayMetricItems" columns-class="grid-cols-2 md:grid-cols-3 xl:grid-cols-6" density="compact" />

    <div class="space-y-2">
      <FilterToolbar :bordered="false" gap="tight" mobile-mode="stack">
        <Input
          v-model="filters.search"
          type="search"
          placeholder="关键词：call_id、端点、模型、错误、请求文本"
          root-class="min-w-[14rem] flex-1"
          aria-label="关键词搜索"
          @keyup.enter="applyFilters"
        />
        <DateRangeInputs v-model:start="filters.start_date" v-model:end="filters.end_date" />
        <Input
          v-model="filters.userQuery"
          type="text"
          placeholder="用户邮箱 / user_id"
          root-class="w-44"
          aria-label="用户邮箱或 user_id"
          @keyup.enter="applyFilters"
        />
        <select v-model="filters.status" class="uc-logs-select" aria-label="状态筛选">
          <option v-for="option in statusFilterOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <select v-model="filters.model" class="uc-logs-select" aria-label="模型筛选">
          <option v-for="option in modelOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <select v-model="filters.endpoint" class="uc-logs-select" aria-label="端点筛选">
          <option v-for="option in endpointOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <Button size="sm" variant="primary" :disabled="busy" @click="applyFilters">
          {{ applying ? '查询中...' : '查询' }}
        </Button>
        <Button size="sm" variant="outline" :disabled="busy" @click="resetFilters">重置</Button>
      </FilterToolbar>

      <p v-if="appliedUserLabel" class="text-xs text-muted-foreground" role="status">
        已按用户筛选：<span class="font-medium text-foreground">{{ appliedUserLabel }}</span>
        <span v-if="appliedUserLabel !== activeFilters.user_id" class="font-mono"> ({{ activeFilters.user_id }})</span>
      </p>
      <p v-if="filterError" class="text-xs text-[hsl(var(--destructive))]" role="alert">{{ filterError }}</p>
    </div>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="busy" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <TableShell
      v-if="!error || items.length"
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      :loading="loading && items.length === 0"
      loading-title="正在加载用户日志"
      loading-description="读取用户域调用、筛选计数与统计。"
      :show-empty="!loading && !error && items.length === 0"
      :empty-colspan="7"
      :empty-title="hasActiveFilters ? '没有匹配的用户调用' : '暂无用户日志'"
      :empty-description="hasActiveFilters ? '调整筛选条件，或点击「重置」后再试。' : '用户端调用后会出现在这里；系统 / 管理员调用请到总日志查看。'"
      :table-class="wideLayout ? 'w-full min-w-[1080px] table-fixed text-left text-sm' : 'w-full uc-logs-table--cards text-left text-sm'"
      head-class="normal-case tracking-normal"
    >
      <template #colgroup>
        <col class="w-[16%]" />
        <col class="w-[16%]" />
        <col class="w-[17%]" />
        <col class="w-[12%]" />
        <col class="w-[8%]" />
        <col class="w-[22%]" />
        <col class="w-[9%]" />
      </template>
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">时间 / 调用</th>
          <th class="py-3 pr-4">用户</th>
          <th class="py-3 pr-4">模型 / 端点</th>
          <th class="py-3 pr-4">状态 / 耗时</th>
          <th class="py-3 pr-4">图片</th>
          <th class="py-3 pr-4">错误</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <template v-for="row in items" :key="row.id">
        <tr
          class="uc-log-card border-t border-border align-top"
          :data-call-id="row.id"
          :data-user-id="row.user_id || ''"
          :data-model="row.model || ''"
          :data-endpoint="row.endpoint || ''"
          :data-outcome="row.outcome || ''"
          :data-time="row.time || ''"
        >
          <td class="py-3 pl-4 pr-4 align-top">
            <p class="text-xs text-foreground">{{ row.time || '—' }}</p>
            <p class="mt-0.5 break-all font-mono text-[10px] text-muted-foreground" :title="row.id">{{ row.id || '—' }}</p>
            <p v-if="summaryText(row)" class="mt-1 break-words text-[11px] text-muted-foreground" :title="summaryText(row)">
              {{ shortText(summaryText(row), 64) }}
            </p>
          </td>
          <td class="py-3 pr-4 align-top">
            <p class="break-all text-xs font-medium text-foreground">{{ row.user_email || '—' }}</p>
            <p class="mt-0.5 break-all font-mono text-[10px] text-muted-foreground">{{ row.user_id || '—' }}</p>
          </td>
          <td class="py-3 pr-4 align-top">
            <p class="break-all text-xs font-medium text-foreground">{{ row.model || '—' }}</p>
            <p class="mt-0.5 break-all font-mono text-[10px] text-muted-foreground">{{ row.endpoint || '—' }}</p>
          </td>
          <td class="py-3 pr-4 align-top">
            <StateBadge :tone="statusTone(row)" size="xs" shape="rounded">{{ statusLabel(row) }}</StateBadge>
            <p class="mt-1 text-[11px] text-muted-foreground">
              {{ durationText(row) }}
              <span v-if="row.status_code"> · HTTP {{ row.status_code }}</span>
            </p>
            <p
              v-if="row.billing"
              class="mt-1 text-[11px] font-medium text-foreground"
              :title="`${row.billing.quantity} ${row.billing.unit} × ${row.billing.unit_price_cents} 分 · ${row.billing.description}`"
            >{{ yuan(row.billing.amount_cents) }} · {{ billingStatusText(row.billing.billing_status) }}</p>
            <p v-else class="mt-1 text-[10px] text-muted-foreground">无计费记录</p>
          </td>
          <td class="py-3 pr-4 align-top">
            <template v-if="row.image_requested_count > 0">
              <p
                class="font-mono text-xs text-foreground"
                :title="`请求 ${row.image_requested_count} · 成功 ${row.image_succeeded_count} · 失败 ${row.image_failed_count}`"
              >{{ row.image_succeeded_count }}/{{ row.image_requested_count }}</p>
              <p class="mt-0.5 text-[10px] text-muted-foreground">成功/请求</p>
              <p v-if="row.image_failed_count > 0" class="text-[10px] text-rose-600">失败 {{ row.image_failed_count }}</p>
            </template>
            <span v-else class="text-xs text-muted-foreground">—</span>
          </td>
          <td class="py-3 pr-4 align-top">
            <p v-if="row.public_error" class="break-words text-xs text-rose-600" :title="row.public_error">
              {{ shortText(row.public_error, 120) }}
            </p>
            <p v-else-if="row.error_code" class="break-all font-mono text-[11px] text-muted-foreground">{{ row.error_code }}</p>
            <span v-else class="text-xs text-muted-foreground">—</span>
          </td>
          <td class="py-3 pl-4 pr-4 align-top text-right">
            <Button
              size="xs"
              variant="outline"
              :aria-expanded="expandedId === row.id"
              @click="toggleDetail(row)"
            >{{ expandedId === row.id ? '收起' : '详情' }}</Button>
          </td>
        </tr>

        <tr v-if="expandedId === row.id" class="uc-log-expand border-t border-border bg-muted/20">
          <td colspan="7" class="px-4 py-3 align-top">
            <p v-if="detailLoadingId === row.id" class="text-xs text-muted-foreground">正在加载调用详情…</p>
            <div
              v-else-if="expandedDetailError"
              class="flex flex-wrap items-center justify-between gap-2 text-xs text-[hsl(var(--destructive))]"
              role="alert"
            >
              <span class="min-w-0 break-words">{{ expandedDetailError }}</span>
              <Button size="xs" variant="outline" @click="loadDetail(expandedId)">重试</Button>
            </div>
            <div v-else-if="expandedDetail" class="space-y-2 text-xs">
              <div class="flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-muted-foreground">
                <span>状态码：{{ expandedDetail.status_code || '—' }}</span>
                <span>错误码：{{ expandedDetail.error_code || '—' }}</span>
                <span>尝试：{{ expandedDetail.attempt_count }}</span>
                <span>切换账号：{{ expandedDetail.switch_count }}</span>
                <span>Key：{{ expandedDetail.key_name || expandedDetail.key_id || '—' }}</span>
                <span>上游账号：{{ expandedDetail.account_email || '—' }}</span>
                <span v-if="expandedDetail.conversation_id">会话：{{ expandedDetail.conversation_id }}</span>
                <span>开始：{{ expandedDetail.started_at || '—' }}</span>
              </div>

              <div
                v-if="expandedDetail.public_error || expandedDetail.upstream_error || expandedDetail.upstream_text"
                class="space-y-1"
              >
                <p v-if="expandedDetail.public_error" class="break-words">
                  <span class="font-medium text-foreground">公开错误：</span>
                  <span class="text-rose-600">{{ expandedDetail.public_error }}</span>
                </p>
                <p v-if="expandedDetail.upstream_error" class="break-words">
                  <span class="font-medium text-foreground">上游错误：</span>
                  <span class="text-rose-600">{{ expandedDetail.upstream_error }}</span>
                </p>
                <p v-if="expandedDetail.upstream_text" class="break-words">
                  <span class="font-medium text-foreground">上游文本：</span>{{ expandedDetail.upstream_text }}
                </p>
              </div>

              <div v-if="expandedDetail.request_text_full || expandedDetail.request_text">
                <p class="font-medium text-foreground">请求文本</p>
                <pre class="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-card p-2 font-mono text-[11px]">{{ expandedDetail.request_text_full || expandedDetail.request_text }}</pre>
              </div>

              <div v-if="expandedDetail.attempts?.length">
                <p class="font-medium text-foreground">尝试记录（{{ expandedDetail.attempts.length }}）</p>
                <ul class="mt-1 space-y-1">
                  <li
                    v-for="attempt in expandedDetail.attempts"
                    :key="`${attempt.slot}-${attempt.attempt}`"
                    class="break-words rounded-md border border-border bg-card px-2 py-1 text-[11px]"
                  >
                    #{{ attempt.slot }} / 第 {{ attempt.attempt }} 次 · {{ attempt.status || attempt.outcome || '—' }} ·
                    {{ formatLogDuration(attempt.duration_ms) || '—' }}
                    <span v-if="attempt.account_email"> · {{ attempt.account_email }}</span>
                    <span v-if="attempt.public_error" class="text-rose-600"> · {{ attempt.public_error }}</span>
                  </li>
                </ul>
              </div>

              <p
                v-if="!expandedDetail.request_text_full && !expandedDetail.request_text && !expandedDetail.public_error && !expandedDetail.upstream_error && !expandedDetail.upstream_text && !expandedDetail.attempts?.length"
                class="text-muted-foreground"
              >这条调用没有更详细的请求 / 错误记录。</p>
            </div>
          </td>
        </tr>
      </template>

      <template #footer>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
          <span>共 {{ total }} 条 · 已加载 {{ items.length }} 条 · 每次加载 {{ PAGE_SIZE }} 条</span>
          <div class="flex flex-wrap items-center gap-2">
            <span v-if="moreError" class="text-[hsl(var(--destructive))]" role="alert">{{ moreError }}</span>
            <Button v-if="hasMore" size="xs" variant="outline" :disabled="busy" @click="loadMore">
              {{ loadingMore ? '加载中...' : '加载更多' }}
            </Button>
            <span v-else-if="items.length" class="text-[11px]">已显示全部</span>
          </div>
        </div>
      </template>
    </TableShell>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Input, TableShell } from 'nanocat-ui'
import DateRangeInputs from '@/components/ai/DateRangeInputs.vue'
import FilterToolbar from '@/components/ai/FilterToolbar.vue'
import MetricStrip from '@/components/ai/MetricStrip.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { formatLogDuration } from '@/api/logs'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import type {
  AdminPortalUser,
  AdminUserBillingStats,
  AdminUserLogDetail,
  AdminUserLogItem,
  AdminUserLogsResponse,
} from '@/api/userCenterAdmin'
import { errorMessage } from '@/lib/errorMessage'
import { useUserCenterWideLayout } from './userCenterResponsive'

const PAGE_SIZE = 50
type BadgeTone = 'success' | 'danger' | 'warning' | 'info' | 'muted'
type FacetState = AdminUserLogsResponse['facets']
type StatsState = AdminUserLogsResponse['stats']
const { layoutRoot, wideLayout } = useUserCenterWideLayout(1080)

const filters = reactive({
  search: '',
  start_date: '',
  end_date: '',
  userQuery: '',
  status: '',
  model: '',
  endpoint: '',
})
const activeFilters = reactive({
  search: '',
  start_date: '',
  end_date: '',
  user_id: '',
  status: '',
  model: '',
  endpoint: '',
})

const items = ref<AdminUserLogItem[]>([])
const total = ref(0)
const hasMore = ref(false)
const nextOffset = ref(0)
const facets = ref<FacetState>(emptyFacets())
const stats = ref<StatsState>(emptyStats())
const billingStats = ref<AdminUserBillingStats>(emptyBillingStats())
const todayBillingStats = ref<AdminUserBillingStats>(emptyBillingStats())
const loading = ref(false)
const loadingMore = ref(false)
const applying = ref(false)
const error = ref('')
const moreError = ref('')
const filterError = ref('')
const appliedUserLabel = ref('')
const userResolutionCache = new Map<string, { userId: string; label: string }>()
const expandedId = ref('')
const detailCache = reactive<Record<string, AdminUserLogDetail>>({})
const detailErrors = reactive<Record<string, string>>({})
const detailLoadingId = ref('')
let loadSeq = 0

const busy = computed(() => loading.value || loadingMore.value || applying.value)
const activeFilterCount = computed(() => [
  activeFilters.search, activeFilters.start_date, activeFilters.end_date,
  activeFilters.user_id, activeFilters.status, activeFilters.model, activeFilters.endpoint,
].filter(Boolean).length)
const hasActiveFilters = computed(() => activeFilterCount.value > 0)
const scopeText = computed(() => hasActiveFilters.value ? `当前筛选（${activeFilterCount.value} 项）` : '全部用户域')

const expandedDetail = computed<AdminUserLogDetail | null>(() => (
  expandedId.value ? detailCache[expandedId.value] ?? null : null
))
const expandedDetailError = computed(() => (
  expandedId.value ? detailErrors[expandedId.value] ?? '' : ''
))

const averageDurationText = computed(() => {
  if (!items.value.length) return '—'
  let sum = 0
  let count = 0
  for (const row of items.value) {
    const value = Number(row.duration_ms)
    if (Number.isFinite(value) && value >= 0) {
      sum += value
      count += 1
    }
  }
  if (!count) return '—'
  return formatLogDuration(sum / count) || '—'
})

const metricItems = computed(() => {
  const stat = stats.value
  return [
    { key: 'total', label: '用户调用数', value: stat.total, meta: scopeText.value, valueClass: 'text-foreground' },
    { key: 'success', label: '成功', value: stat.success, meta: '', valueClass: 'text-emerald-600' },
    {
      key: 'failed', label: '失败', value: stat.failed,
      meta: stat.text_review > 0 ? `含文本审核 ${stat.text_review}` : '',
      valueClass: 'text-rose-600',
    },
    { key: 'limited', label: '限流', value: stat.limited, meta: '', valueClass: 'text-amber-600' },
    { key: 'image', label: '图片调用', value: stat.image, meta: '', valueClass: 'text-cyan-600' },
    {
      key: 'duration', label: '本页平均耗时', value: averageDurationText.value,
      meta: items.value.length ? `当前页 ${items.value.length} 条` : '当前页无数据',
      valueClass: 'text-foreground',
    },
  ]
})

function emptyBillingStats(): AdminUserBillingStats {
  return {
    billing_rows: 0, billing_users: 0, billed_calls: 0, free_calls: 0, refund_events: 0,
    gross_consumption_cents: 0, refund_cents: 0, net_revenue_cents: 0, recharge_paid_cents: 0,
    cost_cents: null, gross_profit_cents: null,
  }
}
function normalizeBillingStats(raw?: Partial<AdminUserBillingStats> | null): AdminUserBillingStats {
  const source = raw ?? {}
  return {
    billing_rows: Number(source.billing_rows) || 0,
    billing_users: Number(source.billing_users) || 0,
    billed_calls: Number(source.billed_calls) || 0,
    free_calls: Number(source.free_calls) || 0,
    refund_events: Number(source.refund_events) || 0,
    gross_consumption_cents: Number(source.gross_consumption_cents) || 0,
    refund_cents: Number(source.refund_cents) || 0,
    net_revenue_cents: Number(source.net_revenue_cents) || 0,
    recharge_paid_cents: Number(source.recharge_paid_cents) || 0,
    cost_cents: source.cost_cents === null || source.cost_cents === undefined ? null : Number(source.cost_cents) || 0,
    gross_profit_cents: source.gross_profit_cents === null || source.gross_profit_cents === undefined ? null : Number(source.gross_profit_cents) || 0,
  }
}
function yuan(cents: number): string {
  return `¥${(Number(cents || 0) / 100).toFixed(2)}`
}
function billingStatusText(status: string): string {
  if (status === 'charged') return '已扣费'
  if (status === 'free') return '免费'
  if (status === 'refunded') return '已退款'
  return status || '未知'
}
const todayMetricItems = computed(() => {
  const s = todayBillingStats.value
  return [
    { key: 'today-spend', label: '当日用户消费', value: yuan(s.gross_consumption_cents), meta: `${s.billed_calls} 笔计费调用`, valueClass: 'text-foreground' },
    { key: 'today-refund', label: '当日退款', value: yuan(s.refund_cents), meta: `${s.refund_events} 笔`, valueClass: 'text-amber-600' },
    { key: 'today-net', label: '当日净收入', value: yuan(s.net_revenue_cents), meta: '消费 − 退款', valueClass: 'text-emerald-600' },
    { key: 'today-recharge', label: '当日已支付充值', value: yuan(s.recharge_paid_cents), meta: 'paid 订单', valueClass: 'text-cyan-600' },
    { key: 'today-users', label: '当日计费用户', value: s.billing_users, meta: `${s.billing_rows} 行计费`, valueClass: 'text-foreground' },
    { key: 'today-profit', label: '当日毛利', value: '—', meta: s.cost_cents === null ? '上游成本未采集' : `成本 ${yuan(s.cost_cents)}`, valueClass: 'text-muted-foreground' },
  ]
})
const rangeBillingText = computed(() => {
  const s = billingStats.value
  return `当前筛选范围：消费 ${yuan(s.gross_consumption_cents)} · 退款 ${yuan(s.refund_cents)} · 净收入 ${yuan(s.net_revenue_cents)} · 已支付充值 ${yuan(s.recharge_paid_cents)}`
})

function emptyFacets(): FacetState {
  return { statuses: {}, endpoints: {}, models: {}, accounts: {} }
}
function emptyStats(): StatsState {
  return { total: 0, success: 0, text_review: 0, failed: 0, limited: 0, image: 0 }
}
function normalizeFacets(raw?: Partial<FacetState> | null): FacetState {
  return {
    statuses: raw?.statuses ?? {},
    endpoints: raw?.endpoints ?? {},
    models: raw?.models ?? {},
    accounts: raw?.accounts ?? {},
  }
}
function normalizeStats(raw?: Partial<StatsState> | null): StatsState {
  const source = raw ?? {}
  return {
    total: Number(source.total) || 0,
    success: Number(source.success) || 0,
    text_review: Number(source.text_review) || 0,
    failed: Number(source.failed) || 0,
    limited: Number(source.limited) || 0,
    image: Number(source.image) || 0,
  }
}

function facetOptions(facet: Record<string, number>, selected: string, allLabel: string) {
  const entries = Object.entries(facet || {})
  if (selected && !entries.some(([value]) => value === selected)) entries.push([selected, 0])
  return [
    { value: '', label: allLabel },
    ...entries.map(([value, count]) => ({
      value,
      label: count > 0 ? `${value}（${count}）` : value,
    })),
  ]
}
const modelOptions = computed(() => facetOptions(facets.value.models, filters.model, '全部模型'))
const endpointOptions = computed(() => facetOptions(facets.value.endpoints, filters.endpoint, '全部端点'))
const statusFilterOptions = computed(() => {
  const status = facets.value.statuses || {}
  const options = [
    { value: '', label: '全部状态' },
    { value: 'success', label: `成功（${(status.success || 0) + (status.partial_success || 0)}）` },
    { value: 'failed', label: `失败（${status.failed || 0}）` },
    { value: 'limited', label: `限流（${status.rate_limited || 0}）` },
  ]
  if (filters.status && !options.some((option) => option.value === filters.status)) {
    options.push({ value: filters.status, label: filters.status })
  }
  return options
})

function logErrorMessage(err: unknown, fallback: string): string {
  const status = Number((err as { status?: number } | null)?.status)
  if (status === 401) return '登录状态已失效（401），请重新登录后再查看用户日志。'
  if (status === 403) return '无权限访问用户日志（403），当前账号没有管理员权限。'
  return errorMessage(err, fallback)
}

function shortText(value: string, max: number): string {
  const text = (value || '').replace(/\s+/g, ' ').trim()
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}
function summaryText(row: AdminUserLogItem): string {
  return row.presentation?.summary_text || row.summary || ''
}
function statusLabel(row: AdminUserLogItem): string {
  return row.presentation?.status?.label || row.display_status || row.outcome || '未知'
}
const OUTCOME_TONES: Record<string, BadgeTone> = {
  success: 'success', partial_success: 'success', failed: 'danger',
  rate_limited: 'warning', text_review: 'warning', unknown: 'muted',
}
function statusTone(row: AdminUserLogItem): BadgeTone {
  return row.presentation?.status?.tone || OUTCOME_TONES[row.outcome] || 'muted'
}
function durationText(row: AdminUserLogItem): string {
  return row.presentation?.duration?.text || formatLogDuration(row.duration_ms) || '—'
}

async function resolveUserFilter(raw: string): Promise<{ userId: string; label: string }> {
  const value = raw.trim()
  if (!value) return { userId: '', label: '' }
  const cacheKey = value.toLowerCase()
  const cached = userResolutionCache.get(cacheKey)
  if (cached) return cached

  let resolved: { userId: string; label: string }
  if (!value.includes('@')) {
    resolved = { userId: value, label: value }
  } else {
    const result = await userCenterAdminApi.listUsers({ query: value, limit: 20 })
    const lower = value.toLowerCase()
    const exact = result.items.find((user: AdminPortalUser) => (user.email || '').trim().toLowerCase() === lower)
    const matched = exact || (result.items.length === 1 ? result.items[0] : null)
    if (!matched) {
      if (result.items.length > 1) {
        throw new Error(`匹配到 ${result.items.length} 个用户，请输入完整邮箱后再筛选`)
      }
      throw new Error(`未找到邮箱 ${value} 对应的用户，请确认邮箱或直接输入 user_id`)
    }
    resolved = { userId: matched.id, label: (matched.email || matched.id).trim() }
  }
  userResolutionCache.set(cacheKey, resolved)
  return resolved
}

async function loadLogs(reset: boolean): Promise<void> {
  if (!reset && (loading.value || loadingMore.value || !hasMore.value)) return
  if (reset) {
    loadSeq += 1
    loading.value = true
    error.value = ''
    moreError.value = ''
    items.value = []
    total.value = 0
    hasMore.value = false
    nextOffset.value = 0
    facets.value = emptyFacets()
    stats.value = emptyStats()
    billingStats.value = emptyBillingStats()
    todayBillingStats.value = emptyBillingStats()
    expandedId.value = ''
    detailLoadingId.value = ''
    for (const key of Object.keys(detailErrors)) delete detailErrors[key]
  } else {
    loadingMore.value = true
    moreError.value = ''
  }
  const seq = loadSeq
  try {
    const response = await userCenterAdminApi.listUserLogs({
      search: activeFilters.search,
      start_date: activeFilters.start_date,
      end_date: activeFilters.end_date,
      user_id: activeFilters.user_id,
      status: activeFilters.status,
      model: activeFilters.model,
      endpoint: activeFilters.endpoint,
      limit: PAGE_SIZE,
      offset: reset ? 0 : nextOffset.value,
      include_facets: true,
      facet_limit: 200,
    })
    if (seq !== loadSeq) return
    const incoming = Array.isArray(response.items) ? response.items : []
    if (reset) {
      items.value = incoming
    } else {
      const seen = new Set(items.value.map((row) => row.id))
      items.value = [...items.value, ...incoming.filter((row) => !seen.has(row.id))]
    }
    total.value = Math.max(0, Number(response.total) || 0)
    nextOffset.value = (Number(response.offset) || 0) + incoming.length
    hasMore.value = typeof response.has_more === 'boolean'
      ? response.has_more
      : nextOffset.value < total.value
    if (response.facets) facets.value = normalizeFacets(response.facets)
    if (response.stats) stats.value = normalizeStats(response.stats)
    if (response.billing_stats) billingStats.value = normalizeBillingStats(response.billing_stats)
    if (response.today_billing_stats) todayBillingStats.value = normalizeBillingStats(response.today_billing_stats)
  } catch (err) {
    if (seq !== loadSeq) return
    const message = logErrorMessage(err, reset ? '用户日志加载失败' : '加载更多失败')
    if (reset) error.value = message
    else moreError.value = message
  } finally {
    if (seq === loadSeq) {
      if (reset) loading.value = false
      else loadingMore.value = false
    }
  }
}

async function applyFilters(): Promise<void> {
  if (busy.value) return
  applying.value = true
  filterError.value = ''
  try {
    const resolved = await resolveUserFilter(filters.userQuery)
    activeFilters.search = filters.search.trim()
    activeFilters.start_date = filters.start_date.trim()
    activeFilters.end_date = filters.end_date.trim()
    activeFilters.user_id = resolved.userId
    activeFilters.status = filters.status
    activeFilters.model = filters.model
    activeFilters.endpoint = filters.endpoint
    appliedUserLabel.value = resolved.label
    await loadLogs(true)
  } catch (err) {
    filterError.value = logErrorMessage(err, '用户筛选失败，请检查邮箱 / user_id')
  } finally {
    applying.value = false
  }
}

function resetFilters(): void {
  if (busy.value) return
  filters.search = ''
  filters.start_date = ''
  filters.end_date = ''
  filters.userQuery = ''
  filters.status = ''
  filters.model = ''
  filters.endpoint = ''
  activeFilters.search = ''
  activeFilters.start_date = ''
  activeFilters.end_date = ''
  activeFilters.user_id = ''
  activeFilters.status = ''
  activeFilters.model = ''
  activeFilters.endpoint = ''
  appliedUserLabel.value = ''
  filterError.value = ''
  void loadLogs(true)
}

function reload(): void {
  if (busy.value) return
  filterError.value = ''
  void loadLogs(true)
}

function loadMore(): void {
  if (busy.value || !hasMore.value) return
  void loadLogs(false)
}

async function loadDetail(id: string): Promise<void> {
  detailLoadingId.value = id
  delete detailErrors[id]
  try {
    const detail = await userCenterAdminApi.getUserLogDetail(id)
    detailCache[id] = detail
  } catch (err) {
    detailErrors[id] = logErrorMessage(err, '调用详情加载失败')
  } finally {
    if (detailLoadingId.value === id) detailLoadingId.value = ''
  }
}

function toggleDetail(row: AdminUserLogItem): void {
  if (expandedId.value === row.id) {
    expandedId.value = ''
    return
  }
  expandedId.value = row.id
  if (!detailCache[row.id] && detailLoadingId.value !== row.id) void loadDetail(row.id)
}

onMounted(() => {
  void loadLogs(true)
})
</script>

<style scoped>
.uc-logs-select {
  height: 2.25rem;
  max-width: 100%;
  min-width: 0;
  border: 1px solid hsl(var(--border));
  border-radius: 0.5rem;
  background: hsl(var(--card));
  padding: 0 0.5rem;
  color: hsl(var(--foreground));
  font-size: 12px;
  outline: none;
}
.uc-logs-select:focus {
  border-color: hsl(var(--primary));
}

/*
 * When the content column is too narrow for the 7-column table, turn the same
 * tbody rows into readable cards. Keeping one DOM (table -> CSS grid) avoids
 * duplicating 50 rows on phones and keeps the existing row/detail logic.
 */
.uc-logs-compact :deep(.table-shell__scroll) {
  overflow-x: visible;
}

.uc-logs-compact :deep(.uc-logs-table--cards) {
  display: block;
  width: 100%;
  min-width: 0;
}

.uc-logs-compact :deep(.uc-logs-table--cards > colgroup),
.uc-logs-compact :deep(.uc-logs-table--cards > thead) {
  display: none;
}

.uc-logs-compact :deep(.uc-logs-table--cards > tbody) {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.uc-logs-compact :deep(.uc-logs-table--cards > tbody > tr) {
  display: block;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--card));
}

.uc-logs-compact :deep(.uc-logs-table--cards > tbody > tr > td) {
  display: block;
  min-width: 0;
  padding: 0 !important;
  border: 0 !important;
}

.uc-logs-compact :deep(.uc-logs-table--cards > tbody > tr.uc-log-card) {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  grid-template-areas:
    'time action'
    'user status'
    'model model'
    'image image'
    'error error';
  align-items: start;
  gap: 6px 12px;
}

.uc-logs-compact :deep(.uc-log-card > td:nth-child(1)) { grid-area: time; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(2)) { grid-area: user; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(3)) { grid-area: model; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(4)) { grid-area: status; text-align: right; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(5)) { grid-area: image; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(6)) { grid-area: error; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(7)) { grid-area: action; text-align: right; }

.uc-logs-compact :deep(.uc-log-card > td:nth-child(2)::before),
.uc-logs-compact :deep(.uc-log-card > td:nth-child(3)::before),
.uc-logs-compact :deep(.uc-log-card > td:nth-child(5)::before),
.uc-logs-compact :deep(.uc-log-card > td:nth-child(6)::before) {
  display: block;
  margin-bottom: 2px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 600;
  line-height: 1.4;
  text-align: left;
}

.uc-logs-compact :deep(.uc-log-card > td:nth-child(2)::before) { content: '用户'; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(3)::before) { content: '模型 / 端点'; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(5)::before) { content: '图片'; }
.uc-logs-compact :deep(.uc-log-card > td:nth-child(6)::before) { content: '错误'; }
</style>
