import { computed, nextTick, ref } from 'vue'

import type {
  AccountOperationEvent,
  AccountOperationProgress,
} from '@/api/accounts'

export type AccountBulkProgressKind = 'sync' | 'credentials' | 'mutation' | 'import'

export interface AccountOperationTimelineEvent extends AccountOperationEvent {
  key: string
}

type AccountBulkProgressPatch = Partial<AccountOperationProgress> & {
  total: number
  processed?: number
}

const ACCOUNT_OPERATION_EVENT_LIMIT = 500
export const ACCOUNT_OPERATION_STORAGE_KEY = 'qingmeng.accounts.active-operation'
const ACCOUNT_OPERATION_RECORD_MAX_AGE_MS = 24 * 60 * 60 * 1000

function cleanText(value: unknown) {
  return String(value || '').trim()
}

export type AccountOperationRecord = {
  progressId: string
  title: string
  kind: AccountBulkProgressKind
  total: number
  stoppable: boolean
  startedAt: number
}

function operationStorage(): Storage | null {
  if (typeof window === 'undefined') return null
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function readStoredOperationRecord(): AccountOperationRecord | null {
  const storage = operationStorage()
  if (!storage) return null
  try {
    const raw = storage.getItem(ACCOUNT_OPERATION_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<AccountOperationRecord>
    const progressId = cleanText(parsed.progressId)
    if (!progressId) {
      storage.removeItem(ACCOUNT_OPERATION_STORAGE_KEY)
      return null
    }
    const startedAt = Number(parsed.startedAt || 0)
    if (startedAt > 0 && Date.now() - startedAt > ACCOUNT_OPERATION_RECORD_MAX_AGE_MS) {
      storage.removeItem(ACCOUNT_OPERATION_STORAGE_KEY)
      return null
    }
    const kind = ['sync', 'credentials', 'mutation', 'import'].includes(String(parsed.kind || ''))
      ? parsed.kind as AccountBulkProgressKind
      : 'mutation'
    return {
      progressId,
      title: cleanText(parsed.title) || '账号批量任务',
      kind,
      total: Math.max(0, Number(parsed.total || 0)),
      stoppable: Boolean(parsed.stoppable),
      startedAt,
    }
  } catch {
    storage.removeItem(ACCOUNT_OPERATION_STORAGE_KEY)
    return null
  }
}

function writeStoredOperationRecord(record: AccountOperationRecord) {
  const storage = operationStorage()
  if (!storage) return
  try {
    storage.setItem(ACCOUNT_OPERATION_STORAGE_KEY, JSON.stringify(record))
  } catch {
    // 隐私模式/配额耗尽时只是失去刷新恢复能力，不影响正在进行的任务。
  }
}

function removeStoredOperationRecord() {
  const storage = operationStorage()
  if (!storage) return
  try {
    storage.removeItem(ACCOUNT_OPERATION_STORAGE_KEY)
  } catch {
    // ignore
  }
}

export function useAccountBulkProgressRuntime() {
  const batchBusy = ref(false)
  const showRefreshProgress = ref(false)
  const refreshProgressTitle = ref('')
  const refreshProgress = ref<AccountOperationProgress | null>(null)
  const refreshProgressKind = ref<AccountBulkProgressKind>('sync')
  const bulkStopRequested = ref(false)
  const bulkStopEnabled = ref(false)
  const operationEvents = ref<AccountOperationTimelineEvent[]>([])
  const restoredOperationNotice = ref('')
  const backendEventKeys = new Set<string>()
  let activePollController: AbortController | null = null
  let currentOperationRecord: AccountOperationRecord | null = null

  function trimEvents() {
    if (operationEvents.value.length <= ACCOUNT_OPERATION_EVENT_LIMIT) return
    operationEvents.value = operationEvents.value.slice(-ACCOUNT_OPERATION_EVENT_LIMIT)
  }

  function mergeBackendEvents(events: AccountOperationEvent[] | undefined) {
    if (!Array.isArray(events) || events.length === 0) return
    const additions: AccountOperationTimelineEvent[] = []
    for (const [index, raw] of events.entries()) {
      if (!raw || typeof raw !== 'object') continue
      const message = cleanText(raw.message)
      if (!message) continue
      const sequence = Number.isFinite(Number(raw.sequence))
        ? Math.max(0, Number(raw.sequence))
        : index + 1
      const timestamp = cleanText(raw.timestamp)
      const key = [
        'backend',
        sequence,
        timestamp,
        cleanText(raw.action),
        cleanText(raw.account_id),
        message,
      ].join(':')
      if (backendEventKeys.has(key)) continue
      backendEventKeys.add(key)
      additions.push({
        key,
        sequence,
        timestamp,
        account_id: cleanText(raw.account_id),
        account_label: cleanText(raw.account_label),
        action: cleanText(raw.action),
        status: raw.status,
        tone: raw.tone,
        message,
      })
    }
    if (!additions.length) return
    operationEvents.value = [...operationEvents.value, ...additions]
    trimEvents()
  }

  const refreshProgressPercent = computed(() => {
    const progress = refreshProgress.value
    const total = Math.max(0, Number(progress?.total || 0))
    if (total <= 0) return 0
    return Math.min(100, Math.round((Math.max(0, Number(progress?.processed || 0)) / total) * 100))
  })

  const refreshProgressStatusText = computed(() => {
    const progress = refreshProgress.value
    if (bulkStopRequested.value) return '停止中'
    if (progress?.status_label) return progress.status_label
    if (progress?.error) return '失败'
    if (progress?.done) return '已完成'
    return progress?.stage_label || '处理中'
  })

  const canStopRefreshProgress = computed(() => (
    bulkStopEnabled.value
    && showRefreshProgress.value
    && batchBusy.value
    && !refreshProgress.value?.done
    // 后端只有在 attach 了 job 之后才能取消；避免进度首包前点击“停止”卡在停止中。
    && Boolean(refreshProgress.value?.job_id)
  ))

  const canCloseRefreshProgress = computed(() => (
    Boolean(refreshProgress.value?.done) || !batchBusy.value
  ))

  async function start(
    title: string,
    total: number,
    kind: AccountBulkProgressKind,
    options: { stoppable?: boolean } = {},
  ) {
    currentOperationRecord = null
    restoredOperationNotice.value = ''
    removeStoredOperationRecord()
    backendEventKeys.clear()
    operationEvents.value = []
    bulkStopRequested.value = false
    bulkStopEnabled.value = Boolean(options.stoppable)
    batchBusy.value = true
    showRefreshProgress.value = true
    refreshProgressTitle.value = title
    refreshProgressKind.value = kind
    refreshProgress.value = {
      total,
      processed: 0,
      done: false,
      error: null,
      total_quota: kind === 'sync' ? 0 : undefined,
      result: null,
    }
    await nextTick()
    if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') return
    await new Promise<void>((resolve) => {
      let settled = false
      const finish = () => {
        if (settled) return
        settled = true
        window.clearTimeout(fallbackTimer)
        resolve()
      }
      const fallbackTimer = window.setTimeout(finish, 80)
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(finish)
      })
    })
  }

  function end() {
    batchBusy.value = false
  }

  function update(patch: AccountBulkProgressPatch) {
    mergeBackendEvents(patch.events)
    const current = refreshProgress.value || { total: patch.total, processed: 0, done: false }
    refreshProgress.value = {
      ...current,
      ...patch,
      done: patch.done === undefined ? current.done : Boolean(patch.done),
    }
  }

  function finish(patch: AccountBulkProgressPatch) {
    mergeBackendEvents(patch.events)
    const progress: AccountOperationProgress = {
      ...(refreshProgress.value || { total: patch.total, processed: patch.processed || 0, done: false }),
      ...patch,
      done: true,
    }
    refreshProgress.value = progress
    restoredOperationNotice.value = ''
  }

  function fail(total: number, processed: number, error: string) {
    const progress: AccountOperationProgress = {
      ...(refreshProgress.value || { total, processed, done: false }),
      total,
      processed,
      done: true,
      error,
    }
    refreshProgress.value = progress
    restoredOperationNotice.value = ''
  }

  function requestStop() {
    if (!canStopRefreshProgress.value || !refreshProgress.value?.job_id) return false
    bulkStopRequested.value = true
    return true
  }

  function close() {
    if (!refreshProgress.value?.done && batchBusy.value) return false
    showRefreshProgress.value = false
    return true
  }

  function open() {
    showRefreshProgress.value = true
  }

  function beginPolling() {
    activePollController?.abort()
    const controller = new AbortController()
    activePollController = controller
    return controller
  }

  function endPolling(controller?: AbortController | null) {
    if (controller && activePollController !== controller) return
    activePollController = null
  }

  function cancelPolling() {
    const controller = activePollController
    activePollController = null
    controller?.abort()
  }

  function rememberOperation(progressId: string) {
    const record: AccountOperationRecord = {
      progressId: cleanText(progressId),
      title: refreshProgressTitle.value || '账号批量任务',
      kind: refreshProgressKind.value,
      total: Math.max(0, Number(refreshProgress.value?.total || 0)),
      stoppable: bulkStopEnabled.value,
      startedAt: Date.now(),
    }
    if (!record.progressId) return
    currentOperationRecord = record
    writeStoredOperationRecord(record)
  }

  function clearOperation() {
    currentOperationRecord = null
    restoredOperationNotice.value = ''
    removeStoredOperationRecord()
  }

  function readStoredOperation() {
    return currentOperationRecord || readStoredOperationRecord()
  }

  function beginResume(record: AccountOperationRecord) {
    backendEventKeys.clear()
    operationEvents.value = []
    bulkStopRequested.value = false
    bulkStopEnabled.value = Boolean(record.stoppable)
    batchBusy.value = true
    showRefreshProgress.value = true
    refreshProgressTitle.value = record.title
    refreshProgressKind.value = record.kind
    refreshProgress.value = {
      total: Math.max(0, Number(record.total || 0)),
      processed: 0,
      done: false,
      error: null,
      stage_label: '恢复进度',
    }
    restoredOperationNotice.value = '后台任务仍在进行'
    currentOperationRecord = record
  }

  return {
    batchBusy,
    showRefreshProgress,
    refreshProgressTitle,
    refreshProgress,
    refreshProgressKind,
    refreshProgressPercent,
    refreshProgressStatusText,
    canStopRefreshProgress,
    canCloseRefreshProgress,
    bulkStopRequested,
    bulkStopEnabled,
    operationEvents,
    restoredOperationNotice,
    appendEvents: mergeBackendEvents,
    start,
    end,
    update,
    finish,
    fail,
    requestStop,
    close,
    open,
    beginPolling,
    endPolling,
    cancelPolling,
    rememberOperation,
    clearOperation,
    readStoredOperation,
    beginResume,
  }
}
