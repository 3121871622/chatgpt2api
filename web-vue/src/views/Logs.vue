<template>
  <div
    class="logs-page"
    :class="{ 'lg:flex lg:min-h-0 lg:flex-1 lg:flex-col': isWorkspaceLayout }"
  >
    <PagePanel
      class="log-main-panel flex flex-col gap-4"
      :class="{ 'min-h-0 flex-1': isWorkspaceLayout }"
    >
      <div class="log-control-panel">
        <PanelHeader title="日志管理" align="start">
          <template #actions>
            <StateBadge :tone="logsAutoRefresh ? 'success' : 'muted'" shape="rounded">
              {{ logsAutoRefresh ? '自动刷新' : '已暂停' }}
            </StateBadge>
            <label class="flex items-center gap-2 text-xs text-muted-foreground">
              <span class="whitespace-nowrap">间隔</span>
              <Input
                :model-value="String(logsRefreshIntervalSeconds)"
                type="number"
                min="5"
                max="300"
                step="1"
                root-class="w-16"
                aria-label="自动刷新间隔（秒）"
                @update:model-value="setLogsRefreshIntervalInput"
                @blur="applyLogsRefreshInterval()"
                @change="applyLogsRefreshInterval()"
                @keyup.enter="applyLogsRefreshInterval()"
              />
              <span class="whitespace-nowrap">秒</span>
            </label>
            <Button size="sm" variant="outline" @click="toggleLogsAutoRefresh">
              {{ logsAutoRefresh ? '暂停刷新' : '继续刷新' }}
            </Button>
            <Button size="sm" variant="outline" :disabled="isFetching" @click="fetchLogs">
              {{ isFetching ? '刷新中...' : '刷新' }}
            </Button>
            <Button size="sm" variant="outline" :disabled="exportDisabled" @click="exportSystemLogs">
              导出当前页摘要
            </Button>
            <Button
              size="sm"
              variant="outline"
              root-class="text-rose-600 hover:text-rose-700"
              :disabled="selectedLogCount === 0 || isFetching || isDeleting"
              @click="requestDeleteSelectedLogs"
            >
              删除所选{{ selectedLogCount ? ` (${selectedLogCount})` : '' }}
            </Button>
          </template>
        </PanelHeader>

        <MetricStrip
          :items="systemMetricItems"
          columns-class="grid-cols-2 md:grid-cols-3 xl:grid-cols-6"
          density="compact"
        />

        <FilterToolbar class="log-toolbar">
          <Input
            v-model.trim="filters.search"
            type="text"
            placeholder="搜索关键词、账号、错误码"
            block
            root-class="log-search-input"
          />
          <DateRangeInputs
            v-model:start="filters.startDate"
            v-model:end="filters.endDate"
            class="log-date-pair"
            input-root-class="log-date-input"
          />
          <div class="log-filter-select">
            <GroupedSelectMenu
              :model-value="systemQuickFilterSelection"
              :groups="systemQuickFilterGroups"
              multiple
              placeholder="筛选"
              selected-count-text="筛选"
              :max-visible-labels="1"
              aria-label="筛选"
              @update:model-value="updateSystemQuickFilters"
            />
          </div>
          <div class="log-filter-select">
            <GroupedSelectMenu
              :model-value="advancedConditionSelection"
              :groups="advancedConditionMenuGroups"
              multiple
              placeholder="更多条件"
              selected-count-text="条件"
              :max-visible-labels="1"
              aria-label="更多条件"
              @update:model-value="updateAdvancedConditions"
            />
          </div>
          <Button size="sm" variant="ghost" :disabled="activeSystemFilterCount === 0" @click="resetFilters">
            重置
          </Button>
        </FilterToolbar>
      </div>

      <LogsSystemTable
        v-model:page="currentPage"
        v-model:page-size="filters.limit"
        v-model:layout-mode="listLayoutMode"
        :visible-logs="logs"
        :is-fetching="isFetching"
        :logs-load-error="logsLoadError"
        :all-visible-logs-selected="allVisibleLogsSelected"
        :some-visible-logs-selected="someVisibleLogsSelected"
        :total-count="logMeta.total"
        :is-log-selected="isLogSelected"
        :is-preview-broken="isPreviewBroken"
        @toggle-select-all-visible="toggleSelectAllVisibleLogs"
        @toggle-log-selection="toggleLogSelection"
        @open-detail="openDetail"
        @request-delete-log="requestDeleteLog"
        @image-error="markPreviewBroken"
      />
    </PagePanel>

    <LogsDetailDrawer
      :open="detailOpen"
      :log="selectedLog"
      :loading="detailLoading"
      :error="detailError"
      :primary-fields="selectedPrimaryDetailFields"
      :diagnostic-fields="selectedDiagnosticDetailFields"
      :timeline-segments="selectedTimelineSegments"
      :timeline-legend-items="selectedTimelineLegendItems"
      :timeline-groups="selectedTimelineGroups"
      :timeline-step-count="selectedTimelineStepCount"
      :timeline-segment-total="selectedTimelineSegmentTotal"
      :timeline-details-visible="timelineDetailsVisible"
      :images="selectedDetailImages"
      @close="closeDetail"
      @copy="copyText"
      @image-error="markPreviewBroken"
      @preview-image="openDetailImagePreview"
      @toggle-timeline-details="toggleTimelineDetails"
    />

    <GalleryLightbox
      :file="selectedDetailPreviewFile"
      :image-url="selectedDetailPreview?.url || ''"
      size-label=""
      :copied="Boolean(selectedDetailPreviewFile && copiedLogPreviewKey === selectedDetailPreviewFile.path)"
      :show-actions="true"
      :show-tag-action="false"
      @download="downloadLogPreviewFile"
      @copy="copyLogPreviewFile"
      @close="closeDetailImagePreview"
    />

    <OperationProgressDrawer
      :open="operationProgress.open"
      :title="operationProgress.title"
      :subtitle="operationProgress.subtitle"
      :total="operationProgress.total"
      :current="operationProgress.current"
      :status-label="operationProgress.statusLabel"
      :error="operationProgress.error"
      :busy="operationProgress.busy"
      :tone="operationProgress.tone"
      :events="operationProgress.events"
      @close="closeOperationProgress"
    />

    <ConfirmDialog
      :open="deleteConfirmation.open"
      :title="deleteConfirmation.title"
      :message="deleteConfirmation.message"
      confirm-text="删除"
      cancel-text="取消"
      @confirm="logSelectionRuntime.confirmDeleteRequest"
      @cancel="closeDeleteConfirmation"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, reactive, ref, toRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Button, Input } from 'nanocat-ui'
import ConfirmDialog from '@/components/ui/AppConfirmDialog.vue'
import { GroupedSelectMenu } from 'nanocat-ui'
import DateRangeInputs from '@/components/ai/DateRangeInputs.vue'
import FilterToolbar from '@/components/ai/FilterToolbar.vue'
import MetricStrip from '@/components/ai/MetricStrip.vue'
import OperationProgressDrawer from '@/components/ai/OperationProgressDrawer.vue'
import PagePanel from '@/components/ai/PagePanel.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { logsApi } from '@/api/logs'
import type { SystemLogRow, SystemLogsResponse } from '@/api/logs'
import {
  normalizeSystemLogDetail,
  normalizeSystemLogRow,
} from '@/api/logs'
import { useToast } from '@/composables/useToast'
import { usePageRuntime } from '@/composables/usePageRuntime'
import { useListLayoutPreference } from '@/composables/useListLayoutPreference'
import { usePageDebouncedAction, usePagedQuery, usePageVisibilityReload, useSerialVisibilityPolling } from '@/composables/usePageQuery'
import { useGalleryFileActions } from '@/composables/useGalleryFileActions'
import { errorMessage } from '@/lib/errorMessage'
import { getNumberPreference, preferenceKeys, setNumberPreference } from '@/lib/preferences'
import { useLogDetailRuntime } from '@/views/logs/logDetailRuntime'
import { useLogExportRuntime } from '@/views/logs/logExportRuntime'
import { useLogSelectionRuntime } from '@/views/logs/logSelectionRuntime'
import LogsDetailDrawer from '@/views/logs/LogsDetailDrawer.vue'
import LogsSystemTable from '@/views/logs/LogsSystemTable.vue'
import {
  activeSystemFilterCount as countActiveSystemFilters,
  advancedConditionCount as countAdvancedConditions,
  buildAdvancedConditionMenuGroups,
  buildAdvancedConditionSelection,
  buildSystemQuickFilterSelection,
  cleanLogString,
  filenameFromUrl,
  isQuickEndpointValue,
  latestAdvancedConditionValue,
  latestQuickEndpointValue,
  systemMetricItems as buildSystemMetricItems,
  statusLabel,
  statusTone,
  summaryText,
  systemQuickFilterGroups,
} from '@/views/logs/logsView'

defineOptions({ name: 'Logs' })

const GalleryLightbox = defineAsyncComponent(() => import('@/components/ai/GalleryLightbox.vue'))

type LogRow = SystemLogRow

const toast = useToast()
const route = useRoute()
const { listLayoutMode, isWorkspaceLayout } = useListLayoutPreference()
const pageRuntime = usePageRuntime('logs')
const apiBaseUrl = import.meta.env.VITE_API_URL || window.location.origin
const SYSTEM_LOGS_REQUEST_KEY = 'logs:system'
const SYSTEM_FILTER_FETCH_TIMER_KEY = 'logs:system-filter-fetch'
const logs = ref<LogRow[]>([])
const isFetching = ref(false)
const logsLoadError = ref('')
const DEFAULT_SYSTEM_LOG_LIMIT = 20

const logMeta = reactive<SystemLogsResponse>({
  items: [],
  total: 0,
  limit: DEFAULT_SYSTEM_LOG_LIMIT,
  offset: 0,
  has_more: false,
  facets_scope: '',
  stats_scope: '',
  total_scope: '',
  facets: {
    statuses: {},
    endpoints: {},
    models: {},
    accounts: {},
  },
  stats: {
    total: 0,
    success: 0,
    text_review: 0,
    failed: 0,
    limited: 0,
    image: 0,
  },
})

const filters = reactive({
  type: 'call',
  status: '',
  endpoint: '',
  model: '',
  account: '',
  conversationId: '',
  search: '',
  startDate: '',
  endDate: '',
  limit: DEFAULT_SYSTEM_LOG_LIMIT,
})
const systemLogPageSize = toRef(filters, 'limit')

const logPreviewActions = useGalleryFileActions({
  showDownloadSuccess: false,
  copyErrorMessage: '复制图片链接失败。',
  downloadErrorMessage: (error) => `下载失败：${errorMessage(error, '图片源不可读取')}`,
})
const logDetailRuntime = useLogDetailRuntime({
  loadDetail: async (id) => normalizeSystemLogDetail(await logsApi.get(id), { apiBaseUrl }),
})
const copiedLogPreviewKey = logPreviewActions.copiedFileKey
const selectedLog = logDetailRuntime.selectedLog
const detailOpen = logDetailRuntime.detailOpen
const detailLoading = logDetailRuntime.detailLoading
const detailError = logDetailRuntime.detailError
const selectedDetailPreview = logDetailRuntime.selectedDetailPreview
const selectedDetailPreviewFile = logDetailRuntime.selectedDetailPreviewFile
const selectedDetailImages = logDetailRuntime.selectedDetailImages
const selectedPrimaryDetailFields = logDetailRuntime.selectedPrimaryDetailFields
const selectedDiagnosticDetailFields = logDetailRuntime.selectedDiagnosticDetailFields
const selectedTimelineSegments = logDetailRuntime.selectedTimelineSegments
const selectedTimelineLegendItems = logDetailRuntime.selectedTimelineLegendItems
const selectedTimelineGroups = logDetailRuntime.selectedTimelineGroups
const selectedTimelineStepCount = logDetailRuntime.selectedTimelineStepCount
const selectedTimelineSegmentTotal = logDetailRuntime.selectedTimelineSegmentTotal
const timelineDetailsVisible = logDetailRuntime.timelineDetailsVisible
const isPreviewBroken = logDetailRuntime.isPreviewBroken
const markPreviewBroken = logDetailRuntime.markPreviewBroken
const openDetail = logDetailRuntime.openDetail
const openDetailById = logDetailRuntime.openDetailById
const closeDetail = logDetailRuntime.closeDetail
const openDetailImagePreview = logDetailRuntime.openDetailImagePreview
const closeDetailImagePreview = logDetailRuntime.closeDetailImagePreview
const toggleTimelineDetails = logDetailRuntime.toggleTimelineDetails
const logSelectionRuntime = useLogSelectionRuntime({
  visibleLogs: logs,
  selectedLog,
  closeDetail,
  deleteLogs: (ids) => logsApi.delete(ids),
  refreshLogs: () => fetchLogs(),
})
const deleteTarget = logSelectionRuntime.deleteTarget
const deleteSelectedOpen = logSelectionRuntime.deleteSelectedOpen
const isDeleting = logSelectionRuntime.isDeleting
const operationProgress = logSelectionRuntime.operationProgress
const closeOperationProgress = logSelectionRuntime.closeOperationProgress
const selectedLogCount = logSelectionRuntime.selectedLogCount
const allVisibleLogsSelected = logSelectionRuntime.allVisibleLogsSelected
const someVisibleLogsSelected = logSelectionRuntime.someVisibleLogsSelected
const pruneLogSelectionToVisible = logSelectionRuntime.pruneSelectionToVisible
const isLogSelected = logSelectionRuntime.isLogSelected
const toggleLogSelection = logSelectionRuntime.toggleLogSelection
const toggleSelectAllVisibleLogs = logSelectionRuntime.toggleSelectAllVisibleLogs
const clearLogSelection = logSelectionRuntime.clearLogSelection
const requestDeleteLog = logSelectionRuntime.requestDeleteLog
const requestDeleteSelectedLogs = logSelectionRuntime.requestDeleteSelectedLogs
const deleteConfirmation = computed(() => {
  if (deleteTarget.value) {
    return {
      open: true,
      title: '删除日志',
      message: '确认删除这条日志？',
    }
  }
  if (deleteSelectedOpen.value) {
    return {
      open: true,
      title: '删除日志',
      message: `确认删除 ${selectedLogCount.value} 条日志？`,
    }
  }
  return {
    open: false,
    title: '删除日志',
    message: '',
  }
})

function closeDeleteConfirmation() {
  deleteTarget.value = null
  deleteSelectedOpen.value = false
}

let silentSystemFilterUpdates = 0
let pendingSilentSystemFilterCallbacks: Array<() => void> = []
const routeTargetLogId = ref('')

// Facets can carry thousands of accounts and cost the backend extra
// aggregation queries on every list request. Only request them when the
// filter set changed or the stamp is stale; background polling reuses the
// previously applied facet maps (the response shape stays identical).
const LOG_FACETS_MAX_AGE_MS = 60_000
let logFacetSignature = ''
let logFacetLoadedAt = 0
let lastSystemLogsRequestIncludedFacets = true

function currentLogFacetSignature() {
  return JSON.stringify([
    filters.type,
    filters.status,
    filters.endpoint,
    filters.model,
    filters.account,
    filters.conversationId,
    filters.search,
    filters.startDate,
    filters.endDate,
  ])
}

function shouldIncludeLogFacets() {
  if (currentLogFacetSignature() !== logFacetSignature) return true
  return Date.now() - logFacetLoadedAt >= LOG_FACETS_MAX_AGE_MS
}

const systemLogsQuery = usePagedQuery({
  runtime: pageRuntime,
  key: SYSTEM_LOGS_REQUEST_KEY,
  pageSize: systemLogPageSize,
  loading: isFetching,
  error: logsLoadError,
  errorMessage: '日志加载失败',
  fetch: ({ page, pageSize, signal }) => {
    const includeFacets = shouldIncludeLogFacets()
    lastSystemLogsRequestIncludedFacets = includeFacets
    return logsApi.listSystem({
      type: filters.type || undefined,
      start_date: filters.startDate || undefined,
      end_date: filters.endDate || undefined,
      status: filters.status || undefined,
      endpoint: filters.endpoint || undefined,
      model: filters.model || undefined,
      account: filters.account || undefined,
      conversation_id: filters.conversationId || undefined,
      search: filters.search || undefined,
      limit: pageSize,
      offset: (page - 1) * pageSize,
      include_facets: includeFacets ? undefined : false,
    }, { signal })
  },
  resolvePage: (response) => Math.floor(response.offset / Math.max(1, response.limit || filters.limit)) + 1,
  resolvePageCount: (response) => Math.ceil(response.total / Math.max(1, response.limit || filters.limit)),
  resolveTotal: (response) => response.total,
  apply: (response) => {
    logs.value = response.items.map((item, index) => normalizeSystemLogRow(item, index, { apiBaseUrl }))
    pruneLogSelectionToVisible()
    logMeta.total = response.total
    logMeta.limit = response.limit
    logMeta.offset = response.offset
    logMeta.has_more = response.has_more
    logMeta.facets_scope = response.facets_scope
    logMeta.stats_scope = response.stats_scope
    logMeta.total_scope = response.total_scope
    if (lastSystemLogsRequestIncludedFacets) {
      logMeta.facets = response.facets
      logFacetSignature = currentLogFacetSignature()
      logFacetLoadedAt = Date.now()
    }
    logMeta.stats = response.stats
  },
  onError: (message) => {
    toast.error(message)
  },
})
const currentPage = systemLogsQuery.currentPage
const systemFilterFetch = usePageDebouncedAction({
  runtime: pageRuntime,
  key: SYSTEM_FILTER_FETCH_TIMER_KEY,
  delayMs: 250,
  shouldRun: () => silentSystemFilterUpdates === 0,
  action: () => {
    systemLogsQuery.resetAndLoad()
  },
})
function cleanString(value: unknown): string {
  return cleanLogString(value)
}

const logExportRuntime = useLogExportRuntime({
  logs,
  logMeta,
  currentPage,
})
const exportDisabled = logExportRuntime.exportDisabled
const exportSystemLogs = logExportRuntime.exportSystemLogs

const systemMetricItems = computed(() => buildSystemMetricItems(logMeta))

const activeSystemFilterCount = computed(() => countActiveSystemFilters(filters))

const systemQuickFilterSelection = computed(() => buildSystemQuickFilterSelection(filters))

const advancedConditionCount = computed(() => countAdvancedConditions(filters))
const advancedConditionMenuGroups = computed(() => buildAdvancedConditionMenuGroups(logMeta.facets.models, logMeta.facets.accounts))
const advancedConditionSelection = computed(() => buildAdvancedConditionSelection(filters))

function loadStoredLogLimits() {
  runWithSilentSystemFilters(() => {
    filters.limit = getNumberPreference(preferenceKeys.systemLogLimit, DEFAULT_SYSTEM_LOG_LIMIT, { min: 1, max: 20000 })
  })
}

function queryValue(value: unknown): string {
  if (Array.isArray(value)) return cleanString(value[0])
  return cleanString(value)
}

function runWithSilentSystemFilters(action: () => void, after?: () => void) {
  silentSystemFilterUpdates += 1
  if (after) pendingSilentSystemFilterCallbacks.push(after)
  try {
    action()
  } finally {
    void nextTick(() => {
      silentSystemFilterUpdates = Math.max(0, silentSystemFilterUpdates - 1)
      if (silentSystemFilterUpdates > 0) return
      const callbacks = pendingSilentSystemFilterCallbacks
      pendingSilentSystemFilterCallbacks = []
      callbacks.forEach((callback) => callback())
    })
  }
}

function applyRouteQuery() {
  const previousTargetLogId = routeTargetLogId.value
  runWithSilentSystemFilters(() => {
    const query = route.query
    const limit = Number(queryValue(query.limit))
    routeTargetLogId.value = queryValue(query.log_id)
    filters.type = queryValue(query.type) || 'call'
    filters.status = queryValue(query.status)
    filters.endpoint = queryValue(query.endpoint)
    filters.model = queryValue(query.model)
    filters.account = queryValue(query.account)
    filters.conversationId = queryValue(query.conversation_id || query.conversationId)
    filters.search = queryValue(query.search)
    filters.startDate = queryValue(query.start_date || query.startDate)
    filters.endDate = queryValue(query.end_date || query.endDate)
    if (Number.isFinite(limit) && limit > 0) {
      filters.limit = Math.min(Math.max(Math.trunc(limit), 1), 20000)
    }
    clearLogSelection()
  })
  if (routeTargetLogId.value) {
    if (routeTargetLogId.value !== previousTargetLogId || !detailOpen.value) {
      openDetailById(routeTargetLogId.value)
    }
  } else if (previousTargetLogId) {
    closeDetail()
  }
}

function resetFilters() {
  runWithSilentSystemFilters(() => {
    filters.type = 'call'
    filters.status = ''
    filters.endpoint = ''
    filters.model = ''
    filters.account = ''
    filters.conversationId = ''
    filters.search = ''
    filters.startDate = ''
    filters.endDate = ''
    clearLogSelection()
  }, scheduleFilterFetch)
}

function touchSystemFilters() {
  clearLogSelection()
  scheduleFilterFetch()
}

function updateAdvancedConditions(value: string | string[]) {
  const values = Array.isArray(value) ? value : value ? [value] : []
  runWithSilentSystemFilters(() => {
    filters.type = latestAdvancedConditionValue(values, 'type') ?? 'call'
    filters.status = latestAdvancedConditionValue(values, 'status') ?? ''
    filters.model = latestAdvancedConditionValue(values, 'model') ?? ''
    filters.account = latestAdvancedConditionValue(values, 'account') ?? ''
  }, touchSystemFilters)
}

function updateSystemQuickFilters(value: string | string[]) {
  const values = Array.isArray(value) ? value : value ? [value] : []
  const hasFailedFilter = values.includes('quick:status:failed')
  const endpoint = latestQuickEndpointValue(values)

  runWithSilentSystemFilters(() => {
    if (hasFailedFilter) {
      filters.status = 'failed'
    } else if (filters.status === 'failed') {
      filters.status = ''
    }

    if (endpoint) {
      filters.endpoint = endpoint
    } else if (isQuickEndpointValue(filters.endpoint)) {
      filters.endpoint = ''
    }
  }, touchSystemFilters)
}

const downloadLogPreviewFile = logPreviewActions.downloadFile
const copyLogPreviewFile = logPreviewActions.copyFileLink

async function copyText(value: string) {
  const text = cleanString(value)
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    toast.success('已复制')
  } catch {
    toast.error('复制失败')
  }
}

async function fetchLogs() {
  await systemLogsQuery.load()
}

function clearLogsTimers() {
  systemFilterFetch.clear()
  logPreviewActions.clearCopyState()
}

function deactivateLogsView() {
  systemLogsQuery.invalidate()
  closeDetail()
  clearLogsTimers()
}

function scheduleFilterFetch() {
  systemFilterFetch.schedule()
}

watch(
  () => [
    filters.type,
    filters.status,
    filters.endpoint,
    filters.model,
    filters.account,
    filters.conversationId,
    filters.search,
    filters.startDate,
    filters.endDate,
    filters.limit,
  ],
  scheduleFilterFetch,
)

watch(
  () => filters.limit,
  (limit) => {
    setNumberPreference(preferenceKeys.systemLogLimit, limit)
  },
)

watch(
  () => route.query,
  () => {
    if (!pageRuntime.canRun.value) return
    applyRouteQuery()
    systemLogsQuery.resetAndLoad()
  },
  { deep: true },
)

pageRuntime.onActivate(({ initial }) => {
  loadStoredLogLimits()
  applyRouteQuery()
  if (initial) {
    systemLogsQuery.resetAndLoad()
    return
  }
  void fetchLogs()
})

pageRuntime.onDeactivate(() => {
  deactivateLogsView()
})

usePageVisibilityReload({
  runtime: pageRuntime,
  invalidate: deactivateLogsView,
  reload: fetchLogs,
})

const LOGS_POLL_TIMER_KEY = 'logs:poll'
const LOGS_REFRESH_INTERVAL_STORAGE_KEY = 'qingmeng_logs_refresh_interval_secs'
const LOGS_DEFAULT_REFRESH_INTERVAL_SECONDS = 15
const LOGS_MIN_REFRESH_INTERVAL_SECONDS = 5
const LOGS_MAX_REFRESH_INTERVAL_SECONDS = 300

function clampLogsRefreshInterval(value: unknown) {
  const seconds = Math.round(Number(value || LOGS_DEFAULT_REFRESH_INTERVAL_SECONDS))
  if (!Number.isFinite(seconds)) return LOGS_DEFAULT_REFRESH_INTERVAL_SECONDS
  return Math.min(LOGS_MAX_REFRESH_INTERVAL_SECONDS, Math.max(LOGS_MIN_REFRESH_INTERVAL_SECONDS, seconds))
}

function readStoredLogsRefreshInterval() {
  try {
    const raw = window.localStorage.getItem(LOGS_REFRESH_INTERVAL_STORAGE_KEY)
    if (raw === null || raw === '') return LOGS_DEFAULT_REFRESH_INTERVAL_SECONDS
    return clampLogsRefreshInterval(raw)
  } catch {
    return LOGS_DEFAULT_REFRESH_INTERVAL_SECONDS
  }
}

const logsAutoRefresh = ref(true)
const logsRefreshIntervalSeconds = ref(readStoredLogsRefreshInterval())
const logsPolling = useSerialVisibilityPolling({
  runtime: pageRuntime,
  key: LOGS_POLL_TIMER_KEY,
  intervalMs: () => clampLogsRefreshInterval(logsRefreshIntervalSeconds.value) * 1000,
  enabled: () => logsAutoRefresh.value,
  action: () => {
    if (isFetching.value) return
    return fetchLogs()
  },
})

function setLogsRefreshIntervalInput(value: unknown) {
  logsRefreshIntervalSeconds.value = clampLogsRefreshInterval(value)
}

function applyLogsRefreshInterval(restart = true) {
  const nextValue = clampLogsRefreshInterval(logsRefreshIntervalSeconds.value)
  logsRefreshIntervalSeconds.value = nextValue
  try {
    window.localStorage.setItem(LOGS_REFRESH_INTERVAL_STORAGE_KEY, String(nextValue))
  } catch {
    // ignore storage errors
  }
  if (restart && logsAutoRefresh.value) logsPolling.start()
}

function toggleLogsAutoRefresh() {
  logsAutoRefresh.value = !logsAutoRefresh.value
  if (logsAutoRefresh.value) {
    applyLogsRefreshInterval()
    logsPolling.start()
    if (!isFetching.value) void fetchLogs()
  } else {
    logsPolling.stop()
  }
}

pageRuntime.onActivate(() => {
  if (logsAutoRefresh.value) logsPolling.start()
})
pageRuntime.onDeactivate(() => {
  logsPolling.stop()
})
pageRuntime.onShow(() => {
  if (logsAutoRefresh.value) logsPolling.start()
})
pageRuntime.onHide(() => {
  logsPolling.stop()
})

</script>

<style scoped>
.logs-page {
  min-width: 0;
}

.log-control-panel {
  display: flex;
  min-width: 0;
  flex: 0 0 auto;
  flex-direction: column;
  gap: 16px;
}

:deep(.log-search-input) {
  min-width: min(100%, 18rem);
  flex: 1 1 22rem;
}

.log-date-pair {
  --date-range-flex: 0 0 auto;
  --date-range-min-width: 0;
  --date-range-input-min-width: 9.25rem;
}

.log-filter-select {
  flex: 0 0 auto;
}

@media (max-width: 639px) {
  .log-control-panel :deep(.panel-header-actions) {
    min-width: 0;
  }

  .log-control-panel :deep(.panel-header-actions > *) {
    min-width: 0;
  }

  /* Phone: all toolbar inputs / selects get a 40px touch target and share a
     row; the two select menus stretch so their labels are not clipped. */
  .log-control-panel :deep(.ui-input-sm) {
    min-height: 40px;
  }

  .log-toolbar {
    gap: 8px;
  }

  .log-filter-select {
    flex: 1 1 7rem;
  }

  .log-filter-select :deep(.relative.inline-block) {
    display: block;
    width: 100%;
  }

  .log-filter-select :deep(.grouped-select-trigger) {
    width: 100%;
  }

  .log-toolbar :deep(.ui-btn) {
    flex: 1 1 auto;
  }
}
</style>
