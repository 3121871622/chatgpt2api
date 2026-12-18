import { computed, ref, toRef } from 'vue'
import { useRoute } from 'vue-router'

import {
  accountsApi,
  isAccountOperationAbortError,
  resumeAccountOperation,
  type Account,
  type AccountCredentialFilter,
  type AccountSelectionScope,
  type AccountSortKey,
} from '@/api/accounts'
import { usePageRuntime } from '@/composables/usePageRuntime'
import { usePagedQuery } from '@/composables/usePageQuery'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { getStringPreference, preferenceKeys } from '@/lib/preferences'
import { useAccountBulkActionsRuntime } from './accountBulkActionsRuntime'
import { useAccountBulkProgressRuntime } from './accountBulkProgressRuntime'
import { useAccountCredentialSummaryRuntime, type AccountSummaryCardKey } from './accountCredentialSummaryRuntime'
import { useAccountCrudRuntime } from './accountCrudRuntime'
import { useAccountDeleteConfirmRuntime } from './accountDeleteConfirmRuntime'
import { useAccountExportRuntime } from './accountExportRuntime'
import { useAccountGroupsRuntime } from './accountGroupsRuntime'
import { useAccountImportRuntime } from './accountImportRuntime'
import { useAccountPageLifecycleRuntime } from './accountPageLifecycleRuntime'
import { useAccountProxyRuntime } from './accountProxyRuntime'
import { useAccountRouteQuerySync, readAccountListRouteQuery } from './accountRouteQueryRuntime'
import { useAccountSelectionRuntime } from './accountSelectionRuntime'
import { useAccountTestRuntime } from './accountTestRuntime'
import {
  buildAccountFilterSummary,
  describeAccountSelection,
} from './accountSelectionPresentation'
import { reuseAccountRows, type AccountStatusFilter } from './viewUtils'

type AccountsViewMode = 'list' | 'cards'
export type { AccountImportMode } from './accountImportRuntime'

const ACCOUNT_PAGE_SIZE_OPTIONS = [20, 50, 100, 200]
const ACCOUNT_PAGE_SIZE_MAX = 200
const DEFAULT_PAGE_SIZE = 50
const ACCOUNT_LIST_REQUEST_KEY = 'accounts:list'
const ACCOUNT_GROUPS_REQUEST_KEY = 'accounts:groups'
const LIST_RELOAD_TIMER_KEY = 'accounts:list-reload'
const MOBILE_VIEW_QUERY = '(max-width: 767px)'
const SUMMARY_CARD_KEYS: readonly AccountSummaryCardKey[] = [
  'all',
  'usable',
  'recoverable',
  'at_expiring',
  'rt_invalid',
  'unavailable',
]

function normalizeErrorMessage(error: unknown): string {
  return errorMessage(error)
}

function accountLabelText(item: Account): string {
  return item.email.trim() || item.display_name.trim() || item.id
}

function resolveInitialViewMode(): AccountsViewMode {
  const stored = getStringPreference(preferenceKeys.accountsViewMode)
  if (stored === 'list' || stored === 'cards') return stored
  if (
    typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia(MOBILE_VIEW_QUERY).matches
  ) {
    return 'cards'
  }
  return 'list'
}

function isSummaryCardKey(value: string): value is AccountSummaryCardKey {
  return (SUMMARY_CARD_KEYS as readonly string[]).includes(value)
}

export function useAccountsPage() {
  const route = useRoute()
  const initialRoute = readAccountListRouteQuery(route.query, {
    pageSize: DEFAULT_PAGE_SIZE,
    pageSizeMax: ACCOUNT_PAGE_SIZE_MAX,
  })

  const loading = ref(false)
  const keyword = ref(initialRoute.state.keyword)
  const appliedKeyword = ref(initialRoute.state.keyword)
  const statusFilter = ref<AccountStatusFilter>(initialRoute.state.status)
  const groupFilter = ref(initialRoute.state.groupId)
  const credentialFilter = ref<AccountCredentialFilter>(initialRoute.state.credential)
  const searchToken = ref(initialRoute.state.searchToken)
  const sortFilter = ref<AccountSortKey>(initialRoute.state.sort)
  const pageSize = ref(initialRoute.state.pageSize)

  function setCustomPageSize(value: unknown) {
    const parsed = Math.trunc(Number(value))
    if (!Number.isFinite(parsed) || parsed < 1) return
    pageSize.value = Math.min(parsed, ACCOUNT_PAGE_SIZE_MAX)
  }

  const accounts = ref<Account[]>([])
  const accountAllTotal = ref(0)
  const viewMode = ref<AccountsViewMode>(resolveInitialViewMode())
  const bulkProgress = useAccountBulkProgressRuntime()
  const toast = useToast()
  const pageRuntime = usePageRuntime('accounts')
  const summaryRuntime = useAccountCredentialSummaryRuntime({ runtime: pageRuntime })
  const accountListQuery = usePagedQuery({
    runtime: pageRuntime,
    key: ACCOUNT_LIST_REQUEST_KEY,
    pageSize,
    initialPage: initialRoute.state.page,
    loading,
    errorMessage: '账号列表加载失败，请稍后重试',
    fetch: ({ page, pageSize: size, signal }) => accountsApi.list({
      page,
      page_size: size,
      keyword: appliedKeyword.value.trim(),
      status: statusFilter.value,
      group_id: groupFilter.value,
      credential: credentialFilter.value,
      search_token: searchToken.value ? 1 : undefined,
      sort: sortFilter.value,
    }, { signal }),
    resolvePage: (res) => res.page,
    resolvePageCount: (res) => {
      const total = Number(res.total ?? res.accounts?.length ?? 0)
      const size = Number(res.page_size ?? pageSize.value)
      if (!Number.isFinite(total) || !Number.isFinite(size) || size <= 0) return 1
      return Math.max(1, Math.ceil(total / size))
    },
    resolveTotal: (res) => res.total ?? res.accounts?.length ?? 0,
    apply: (res) => {
      accountAllTotal.value = Number(res.all_total ?? 0)
      const snapshot = reuseAccountRows(accounts.value, res.accounts || [])
      if (snapshot.changed) accounts.value = snapshot.rows
      accountSelection.pruneToCurrentAccounts()
    },
    onError: (message) => {
      toast.error(message)
    },
  })
  const visibleAccounts = computed(() => accounts.value)
  const loadError = accountListQuery.error

  const currentPage = accountListQuery.currentPage
  const accountListTotal = accountListQuery.total
  const statusFilterOptions = [
    { label: '全部状态', value: 'all' },
    { label: '正常', value: 'normal' },
    { label: '限流', value: 'limited' },
    { label: '异常', value: 'abnormal' },
    { label: '禁用', value: 'disabled' },
  ] as const

  const groupFilterOptions = computed(() => [
    { label: '全部账号组', value: 'all' },
    { label: '未分组', value: '__ungrouped__' },
    ...accountGroups.value.map((group) => ({
      label: `${group.enabled === false ? '停用 · ' : ''}${group.name || group.id}`,
      value: group.id,
    })),
  ])

  const credentialFilterOptions = [
    { label: '全部凭据', value: 'all' },
    { label: '可用（AT 有效）', value: 'usable' },
    { label: '可恢复（AT 失效·RT 可用）', value: 'recoverable' },
    { label: 'AT 临期 (at_expiring)', value: 'at_expiring' },
    { label: '死号（AT+RT 都失效）', value: 'unavailable' },
    { label: 'RT 缺失', value: 'rt_missing' },
    { label: 'RT 失效', value: 'rt_invalid' },
  ] as const

  const sortFilterOptions = [
    { label: '默认顺序', value: 'default' },
    { label: '额度从低到高', value: 'quota_asc' },
    { label: '额度从高到低', value: 'quota_desc' },
    { label: '最近使用优先', value: 'last_used_desc' },
    { label: '最久未用优先', value: 'last_used_asc' },
    { label: '失败次数优先', value: 'failures_desc' },
    { label: '最近添加优先', value: 'created_desc' },
    { label: '最早添加优先', value: 'created_asc' },
    { label: 'AT 即将到期优先', value: 'expires_asc' },
  ] as const

  const accountSelection = useAccountSelectionRuntime({
    accounts,
    pagedAccounts: visibleAccounts,
    total: accountListTotal,
    allTotal: accountAllTotal,
    keyword: appliedKeyword,
    status: statusFilter,
    groupId: groupFilter,
    credential: credentialFilter,
    searchToken,
  })
  const selectedCount = accountSelection.selectedCount
  const scopedSelectionActive = accountSelection.scopedSelectionActive
  const selectionScope = accountSelection.selectionScope
  const selectionScopeMode = computed<AccountSelectionScope['mode']>(() => selectionScope.value.mode)
  const allVisibleSelected = accountSelection.allVisibleSelected
  const someVisibleSelected = accountSelection.someVisibleSelected
  const allMatchingSelected = accountSelection.allMatchingSelected
  const batchInteractionBusy = ref(false)
  const batchBusy = computed(() => bulkProgress.batchBusy.value || batchInteractionBusy.value)
  const showRefreshProgress = bulkProgress.showRefreshProgress
  const refreshProgressTitle = bulkProgress.refreshProgressTitle
  const refreshProgress = bulkProgress.refreshProgress
  const refreshProgressKind = bulkProgress.refreshProgressKind
  const refreshProgressPercent = bulkProgress.refreshProgressPercent
  const refreshProgressStatusText = bulkProgress.refreshProgressStatusText
  const canStopRefreshProgress = bulkProgress.canStopRefreshProgress
  const canCloseRefreshProgress = bulkProgress.canCloseRefreshProgress
  const bulkStopRequested = bulkProgress.bulkStopRequested
  const accountOperationEvents = bulkProgress.operationEvents
  const restoredOperationNotice = bulkProgress.restoredOperationNotice

  function setError(prefix: string, error: unknown, notify = true) {
    const message = normalizeErrorMessage(error)
    if (notify) toast.error(`${prefix}: ${message}`)
  }

  const accountGroupsRuntime = useAccountGroupsRuntime({
    runtime: pageRuntime,
    requestKey: ACCOUNT_GROUPS_REQUEST_KEY,
    groupFilter,
    loadData,
    setError,
  })
  const accountGroups = accountGroupsRuntime.accountGroups
  const proxyGroups = accountGroupsRuntime.proxyGroups
  const accountGroupsLoading = accountGroupsRuntime.accountGroupsLoading
  const accountGroupsError = accountGroupsRuntime.accountGroupsError
  const showAccountGroupsModal = accountGroupsRuntime.showAccountGroupsModal
  const accountGroupSaving = accountGroupsRuntime.accountGroupSaving
  const editingAccountGroupId = accountGroupsRuntime.editingAccountGroupId
  const selectedBindGroupId = accountGroupsRuntime.selectedBindGroupId
  const accountGroupForm = accountGroupsRuntime.accountGroupForm
  const accountGroupOptions = accountGroupsRuntime.accountGroupOptions
  const accountGroupProxyOptions = accountGroupsRuntime.accountGroupProxyOptions
  const bindAccountGroupOptions = accountGroupsRuntime.bindAccountGroupOptions
  const accountGroupProxyMode = accountGroupsRuntime.accountGroupProxyMode
  const selectedAccountGroupProxyGroupId = accountGroupsRuntime.selectedAccountGroupProxyGroupId
  const accountGroupCustomProxyInput = accountGroupsRuntime.accountGroupCustomProxyInput
  const accountGroupProxyPreview = accountGroupsRuntime.accountGroupProxyPreview
  const applyAccountGroupsPayload = accountGroupsRuntime.applyAccountGroupsPayload
  const loadAccountGroups = accountGroupsRuntime.loadAccountGroups
  const resetAccountGroupForm = accountGroupsRuntime.resetAccountGroupForm
  const openAccountGroupsModal = accountGroupsRuntime.openAccountGroupsModal
  const closeAccountGroupsModal = accountGroupsRuntime.closeAccountGroupsModal
  const editAccountGroup = accountGroupsRuntime.editAccountGroup
  const saveAccountGroup = accountGroupsRuntime.saveAccountGroup
  const deleteAccountGroup = accountGroupsRuntime.deleteAccountGroup
  const setAccountGroupProxyMode = accountGroupsRuntime.setAccountGroupProxyMode
  const selectAccountGroupProxyGroup = accountGroupsRuntime.selectAccountGroupProxyGroup
  const setAccountGroupCustomProxyInput = accountGroupsRuntime.setAccountGroupCustomProxyInput

  const routeQuerySync = useAccountRouteQuerySync({
    currentPage,
    pageSize,
    keyword,
    appliedKeyword,
    statusFilter,
    groupFilter,
    credentialFilter,
    searchToken,
    sortFilter,
    defaults: {
      pageSize: DEFAULT_PAGE_SIZE,
      pageSizeMax: ACCOUNT_PAGE_SIZE_MAX,
    },
    setPageSilently: accountListQuery.setPageSilently,
  })

  const summary = summaryRuntime.summary
  const summaryLoading = summaryRuntime.loading
  const summaryError = summaryRuntime.error
  const loadSummary = summaryRuntime.load

  const activeFilterSummary = computed(() => buildAccountFilterSummary({
    keyword: appliedKeyword.value,
    status: statusFilter.value,
    groupId: groupFilter.value,
    groupName: accountGroups.value.find((group) => group.id === groupFilter.value)?.name
      || accountGroups.value.find((group) => group.id === groupFilter.value)?.id
      || '',
    credential: credentialFilter.value,
    searchToken: searchToken.value,
  }))

  const hasActiveFilters = computed(() => (
    appliedKeyword.value.trim() !== ''
    || statusFilter.value !== 'all'
    || groupFilter.value !== 'all'
    || credentialFilter.value !== 'all'
    || searchToken.value
  ))

  const summaryActiveFilter = computed<AccountSummaryCardKey | ''>(() => {
    const hasOtherFilters = appliedKeyword.value.trim() !== ''
      || statusFilter.value !== 'all'
      || groupFilter.value !== 'all'
      || searchToken.value
    if (hasOtherFilters) return ''
    return isSummaryCardKey(credentialFilter.value) ? credentialFilter.value : ''
  })

  function applySummaryCardFilter(key: AccountSummaryCardKey) {
    const nextCredential: AccountCredentialFilter = (
      key === 'all' || summaryActiveFilter.value === key ? 'all' : key
    )
    keyword.value = ''
    appliedKeyword.value = ''
    statusFilter.value = 'all'
    groupFilter.value = 'all'
    searchToken.value = false
    credentialFilter.value = nextCredential
  }

  const accountCrud = useAccountCrudRuntime({
    bulkProgress,
    loadData,
    loadAccountGroups,
    normalizeErrorMessage,
    setError,
    isBatchBusy: () => batchBusy.value,
  })
  const saving = accountCrud.saving
  const showModal = accountCrud.showModal
  const editingId = accountCrud.editingId
  const syncingAccountIds = accountCrud.syncingAccountIds
  const refreshingAccessTokenAccountIds = accountCrud.refreshingAccessTokenAccountIds
  const accountOperationBusy = accountCrud.accountOperationBusy
  const form = accountCrud.form

  const accountProxyRuntime = useAccountProxyRuntime({
    proxyGroups,
    proxyValue: toRef(form, 'proxy'),
    setError,
  })
  const proxyTesting = accountProxyRuntime.proxyTesting
  const proxyMode = accountProxyRuntime.proxyMode
  const accountProxyModeOptions = accountProxyRuntime.accountProxyModeOptions
  const proxyGroupOptions = accountProxyRuntime.proxyGroupOptions
  const selectedProxyGroupId = accountProxyRuntime.selectedProxyGroupId
  const customProxyInput = accountProxyRuntime.customProxyInput
  const accountProxyPreview = accountProxyRuntime.accountProxyPreview
  const setProxyMode = accountProxyRuntime.setProxyMode
  const selectProxyGroup = accountProxyRuntime.selectProxyGroup
  const setCustomProxyInput = accountProxyRuntime.setCustomProxyInput
  const testAccountProxy = accountProxyRuntime.testAccountProxy
  accountCrud.setProxyControlsSync(accountProxyRuntime.syncProxyControlsFromProjection)

  const accountExport = useAccountExportRuntime({
    accounts,
    selectedCount,
    selectionScope,
    scopedSelectionActive,
    accountAllTotal,
    accountListTotal,
    reconcileSelection: () => reconcileScopedSelection(true),
    setError,
  })
  const exportBusy = accountExport.exportBusy
  const exportStatusText = accountExport.exportStatusText
  const exportAccounts = accountExport.exportAccounts

  const accountImport = useAccountImportRuntime({
    bulkProgress,
    normalizeErrorMessage,
    setError,
    loadData,
    loadGroups: loadAccountGroups,
  })
  const importBusy = accountImport.importBusy
  const showImportModal = accountImport.showImportModal
  const importMode = accountImport.importMode
  const importModeOptions = accountImport.importModeOptions
  const importTargetGroupValue = accountImport.importTargetGroupValue
  const oauthEmailHint = accountImport.oauthEmailHint
  const oauthCallbackText = accountImport.oauthCallbackText
  const oauthSessionId = accountImport.oauthSessionId
  const oauthAuthorizeUrl = accountImport.oauthAuthorizeUrl
  const oauthRedirectUriPrefix = accountImport.oauthRedirectUriPrefix
  const manualTokenText = accountImport.manualTokenText
  const sessionJsonText = accountImport.sessionJsonText

  const accountDeleteConfirm = useAccountDeleteConfirmRuntime()

  function describeSelectionForDelete(context: {
    useSelectionScope: boolean
    scopeMode: AccountSelectionScope['mode']
    targetCount: number
    targetIds: readonly string[]
    labels?: Readonly<Record<string, string>>
  }) {
    const pageIds = new Set(accounts.value.map((item) => item.id))
    const pageById = new Map(accounts.value.map((item) => [item.id, item]))
    const sampleLabels: string[] = []
    if (context.useSelectionScope) {
      for (const item of accounts.value) {
        if (!accountSelection.isSelected(item.id)) continue
        sampleLabels.push(accountLabelText(item))
        if (sampleLabels.length >= 5) break
      }
    } else {
      for (const accountId of context.targetIds) {
        const item = pageById.get(accountId)
        const label = String(context.labels?.[accountId] || '').trim() || (item ? accountLabelText(item) : '')
        if (label) sampleLabels.push(label)
        if (sampleLabels.length >= 5) break
      }
    }
    return describeAccountSelection({
      useSelectionScope: context.useSelectionScope,
      scopeMode: context.scopeMode,
      targetCount: context.targetCount,
      targetIds: context.targetIds,
      pageIds,
      page: currentPage.value,
      pageSize: pageSize.value,
      matchingTotal: accountListTotal.value,
      allTotal: accountAllTotal.value,
      filterSummary: activeFilterSummary.value,
      sampleLabels,
    })
  }

  const accountBulkActions = useAccountBulkActionsRuntime({
    bulkProgress,
    accountSelection,
    accountGroups,
    proxyGroups,
    selectedBindGroupId,
    normalizeErrorMessage,
    setError,
    loadData,
    reconcileSelection: () => reconcileScopedSelection(true),
    applyAccountGroupsPayload,
    describeSelection: describeSelectionForDelete,
    requestDeleteConfirmation: accountDeleteConfirm.ask,
  })
  async function runBatchInteraction<T>(operation: () => Promise<T>) {
    if (batchBusy.value || accountOperationBusy.value) return undefined
    batchInteractionBusy.value = true
    try {
      return await operation()
    } finally {
      batchInteractionBusy.value = false
    }
  }

  const requestStopRefreshProgress = accountBulkActions.requestStopRefreshProgress
  const runBulkAction = (...args: Parameters<typeof accountBulkActions.runBulkAction>) => (
    runBatchInteraction(() => accountBulkActions.runBulkAction(...args))
  )
  const bindSelectedAccountsToGroup = () => runBatchInteraction(accountBulkActions.bindSelectedAccountsToGroup)

  async function copyAccountCredential(item: Account, kind: 'access' | 'refresh') {
    const label = kind === 'access' ? 'AT' : 'RT'
    try {
      const token = kind === 'access'
        ? await accountsApi.getAccessToken(item.id)
        : await accountsApi.getRefreshToken(item.id)
      if (!token) {
        toast.warning(`当前账号没有可复制的 ${label}`)
        return
      }
      await navigator.clipboard.writeText(token)
      toast.success(`${label} 已复制`)
    } catch (error) {
      setError(`复制 ${label} 失败`, error)
    }
  }

  async function loadData(options?: { silentErrorToast?: boolean; includeSummary?: boolean }) {
    const tasks: Promise<unknown>[] = [
      accountListQuery.load({ silentErrorToast: options?.silentErrorToast }),
    ]
    if (options?.includeSummary !== false) tasks.push(summaryRuntime.load())
    await Promise.all(tasks)
    await reconcileScopedSelection(false)
  }

  async function retryLoad() {
    await loadData()
  }

  const accountTest = useAccountTestRuntime({
    loadData,
    setError,
  })

  async function reconcileScopedSelection(notify: boolean) {
    if (!accountSelection.scopedSelectionActive.value) return true
    const expectedRevision = accountSelection.selectionRevision.value
    const currentScope = accountSelection.selectionScope.value
    const selection = {
      ...currentScope,
      account_ids: [...(currentScope.account_ids || [])],
      excluded_account_ids: [...(currentScope.excluded_account_ids || [])],
    }
    try {
      const preview = await accountsApi.previewSelection(selection)
      return accountSelection.reconcileScopedSelection(preview, expectedRevision)
    } catch (error) {
      if (notify) setError('核对已选账号数量失败', error)
      return false
    }
  }

  const selection = accountSelection.selection
  const toggleSelect = accountSelection.toggleSelect
  const clearSelection = accountSelection.clearSelection
  const toggleSelectAllVisible = accountSelection.toggleSelectAllVisible
  const selectAllMatching = accountSelection.selectAllMatching

  const setImportMode = accountImport.setImportMode
  const openImportModal = accountImport.openImportModal
  const closeImportModal = accountImport.closeImportModal
  const importManualTokenText = accountImport.importManualTokenText
  const importTokenTextFile = accountImport.importTokenTextFile
  const importSessionJson = accountImport.importSessionJson
  const startOAuthLogin = accountImport.startOAuthLogin
  const openOAuthAuthorizeUrl = accountImport.openOAuthAuthorizeUrl
  const copyOAuthAuthorizeUrl = accountImport.copyOAuthAuthorizeUrl
  const finishOAuthLogin = accountImport.finishOAuthLogin
  const importLocalAccountFiles = accountImport.importLocalAccountFiles
  const updateRemoteImportProgress = accountImport.updateRemoteImportProgress
  const startRemoteImportTracking = accountImport.startRemoteImportTracking
  const stopRemoteImportTracking = accountImport.stopRemoteImportTracking
  const resumeRemoteImportTracking = accountImport.resumeRemoteImportTracking

  function closeRefreshProgress() {
    bulkProgress.close()
  }

  function openRefreshProgress() {
    bulkProgress.open()
  }

  const openCreateModal = accountCrud.openCreateModal
  const openEditModal = accountCrud.openEditModal
  const closeModal = accountCrud.closeModal
  const saveAccount = accountCrud.saveAccount
  const toggleEnabled = accountCrud.toggleEnabled
  const syncAccount = accountCrud.syncAccount
  const refreshAccessToken = accountCrud.refreshAccessToken
  const removeAccount = (item: Account) => runBulkAction(
    'delete',
    [item.id],
    { [item.id]: item.email || item.display_name || item.id },
  )

  let resumingBulkOperation = false

  async function resumeStoredBulkOperation() {
    if (resumingBulkOperation || bulkProgress.batchBusy.value) return
    const record = bulkProgress.readStoredOperation()
    if (!record) return
    resumingBulkOperation = true
    const controller = bulkProgress.beginPolling()
    bulkProgress.beginResume(record)
    toast.info(`后台任务仍在进行：${record.title}，已恢复进度`, undefined, 4000)
    try {
      const result = await resumeAccountOperation(record.progressId, (progress) => {
        const reportedTotal = Number(progress.total || record.total)
        bulkProgress.update({
          ...progress,
          total: reportedTotal,
          processed: Math.min(reportedTotal, Number(progress.processed || 0)),
          done: false,
        })
      }, {
        targetCount: record.total,
        signal: controller.signal,
      })
      const progress = result.progress
      if (!progress) throw new Error('恢复的后台任务缺少进度投影')
      bulkProgress.finish({
        ...progress,
        total: Number(progress.total || record.total),
        processed: Number(progress.processed || progress.total || record.total),
      })
      bulkProgress.clearOperation()
      await loadData({ silentErrorToast: true })
    } catch (error) {
      if (isAccountOperationAbortError(error)) return
      const status = Number((error as { status?: unknown })?.status || 0)
      if (status === 404) {
        bulkProgress.fail(record.total, 0, '后台任务已结束或进度记录已过期')
        bulkProgress.clearOperation()
        toast.info('后台任务已结束或进度记录已过期')
        await loadData({ silentErrorToast: true })
        return
      }
      bulkProgress.fail(
        record.total,
        Number(bulkProgress.refreshProgress.value?.processed || 0),
        normalizeErrorMessage(error),
      )
      bulkProgress.clearOperation()
      setError('恢复后台任务进度失败', error, false)
    } finally {
      resumingBulkOperation = false
      bulkProgress.endPolling(controller)
      bulkProgress.end()
    }
  }

  const pageLifecycle = useAccountPageLifecycleRuntime({
    runtime: pageRuntime,
    viewMode,
    pageSize,
    currentPage,
    keyword,
    appliedKeyword,
    statusFilter,
    groupFilter,
    credentialFilter,
    searchToken,
    sortFilter,
    selectedCount,
    pageSizeDefault: DEFAULT_PAGE_SIZE,
    pageSizeMax: ACCOUNT_PAGE_SIZE_MAX,
    pageSizeOptions: ACCOUNT_PAGE_SIZE_OPTIONS,
    hasRoutePageSize: initialRoute.hasPageSize,
    reloadTimerKey: LIST_RELOAD_TIMER_KEY,
    loadData,
    loadGroups: loadAccountGroups,
    invalidateData: () => {
      accountListQuery.invalidate()
      summaryRuntime.invalidate()
    },
    invalidateGroups: accountGroupsRuntime.invalidate,
    cancelPendingData: accountListQuery.invalidate,
    setPageSilently: accountListQuery.setPageSilently,
    clearSelection,
    clearPageSelection: accountSelection.clearExplicitSelection,
    shouldSkipRefresh: () => Boolean(
      showModal.value ||
      showImportModal.value ||
      showAccountGroupsModal.value ||
      accountTest.opened.value ||
      saving.value ||
      batchBusy.value ||
      accountOperationBusy.value ||
      importBusy.value ||
      accountGroupsLoading.value ||
      accountGroupSaving.value,
    ),
    applyExternalRouteQuery: routeQuerySync.applyRouteQuery,
    hasManagedRouteQuery: routeQuerySync.hasManagedRouteQuery,
    routeQueryMatchesState: routeQuerySync.routeQueryMatchesState,
    restoreRouteQuery: routeQuerySync.restoreRouteQuery,
    startRouteQuerySync: routeQuerySync.start,
  })
  pageRuntime.onActivate(() => {
    void resumeRemoteImportTracking()
  })
  pageRuntime.onShow(() => {
    void resumeRemoteImportTracking()
  })
  pageRuntime.onActivate(() => {
    void resumeStoredBulkOperation()
  })
  pageRuntime.onShow(() => {
    void resumeStoredBulkOperation()
  })
  pageRuntime.onDeactivate(() => {
    accountDeleteConfirm.cancel()
    bulkProgress.cancelPolling()
    stopRemoteImportTracking()
  })
  pageRuntime.onHide(stopRemoteImportTracking)
  const setViewMode = pageLifecycle.setViewMode

  return {
    loading,
    saving,
    showModal,
    showAccountTestModal: accountTest.opened,
    accountTestAccount: accountTest.account,
    accountTestMode: accountTest.mode,
    accountTestModel: accountTest.model,
    accountTestPrompt: accountTest.prompt,
    accountTestRunning: accountTest.running,
    accountTestResult: accountTest.result,
    accountTestModelOptions: accountTest.modelOptions,
    accountTestModelCatalogLoading: accountTest.modelCatalogLoading,
    keyword,
    statusFilter,
    groupFilter,
    credentialFilter,
    searchToken,
    sortFilter,
    statusFilterOptions,
    groupFilterOptions,
    credentialFilterOptions,
    sortFilterOptions,
    editingId,
    accounts,
    accountListTotal,
    accountAllTotal,
    selectedCount,
    scopedSelectionActive,
    selectionScopeMode,
    allVisibleSelected,
    someVisibleSelected,
    allMatchingSelected,
    currentPage,
    pageSize,
    pageSizeOptions: ACCOUNT_PAGE_SIZE_OPTIONS,
    pageSizeMax: ACCOUNT_PAGE_SIZE_MAX,
    setCustomPageSize,
    batchBusy,
    viewMode,
    syncingAccountIds,
    refreshingAccessTokenAccountIds,
    accountOperationBusy,
    importBusy,
    exportBusy,
    exportStatusText,
    showImportModal,
    importMode,
    importModeOptions,
    importTargetGroupValue,
    oauthEmailHint,
    oauthCallbackText,
    oauthSessionId,
    oauthAuthorizeUrl,
    oauthRedirectUriPrefix,
    manualTokenText,
    sessionJsonText,
    accountGroups,
    proxyGroups,
    accountGroupsLoading,
    accountGroupsError,
    showAccountGroupsModal,
    accountGroupSaving,
    editingAccountGroupId,
    accountGroupForm,
    accountGroupOptions,
    accountGroupProxyOptions,
    bindAccountGroupOptions,
    selectedBindGroupId,
    proxyTesting,
    proxyMode,
    accountGroupProxyMode,
    accountProxyModeOptions,
    proxyGroupOptions,
    selectedProxyGroupId,
    customProxyInput,
    selectedAccountGroupProxyGroupId,
    accountGroupCustomProxyInput,
    accountGroupProxyPreview,
    accountProxyPreview,
    summary,
    summaryLoading,
    summaryError,
    summaryActiveFilter,
    loadSummary,
    applySummaryCardFilter,
    activeFilterSummary,
    hasActiveFilters,
    loadError,
    retryLoad,
    showRefreshProgress,
    refreshProgressTitle,
    refreshProgress,
    refreshProgressKind,
    refreshProgressPercent,
    refreshProgressStatusText,
    canStopRefreshProgress,
    canCloseRefreshProgress,
    bulkStopRequested,
    accountOperationEvents,
    restoredOperationNotice,
    form,
    visibleAccounts,
    setViewMode,
    selection,
    toggleSelect,
    clearSelection,
    toggleSelectAllVisible,
    selectAllMatching,
    selectAllAccounts: accountSelection.selectAllAccounts,
    setImportMode,
    openImportModal,
    closeImportModal,
    loadAccountGroups,
    openAccountGroupsModal,
    closeAccountGroupsModal,
    resetAccountGroupForm,
    editAccountGroup,
    saveAccountGroup,
    deleteAccountGroup,
    testAccountProxy,
    setProxyMode,
    selectProxyGroup,
    setCustomProxyInput,
    setAccountGroupProxyMode,
    selectAccountGroupProxyGroup,
    setAccountGroupCustomProxyInput,
    importManualTokenText,
    importTokenTextFile,
    importSessionJson,
    startOAuthLogin,
    openOAuthAuthorizeUrl,
    copyOAuthAuthorizeUrl,
    finishOAuthLogin,
    importLocalAccountFiles,
    updateRemoteImportProgress,
    startRemoteImportTracking,
    requestStopRefreshProgress,
    closeRefreshProgress,
    openRefreshProgress,
    loadData,
    copyAccountCredential,
    openCreateModal,
    openEditModal,
    openAccountTest: accountTest.open,
    closeAccountTest: accountTest.close,
    setAccountTestMode: accountTest.setMode,
    runAccountTest: accountTest.run,
    closeModal,
    saveAccount,
    toggleEnabled,
    syncAccount,
    refreshAccessToken,
    removeAccount,
    runBulkAction,
    bindSelectedAccountsToGroup,
    exportAccounts,
    deleteConfirmOpen: accountDeleteConfirm.open,
    deleteConfirmRequest: accountDeleteConfirm.request,
    confirmDeleteAction: accountDeleteConfirm.confirm,
    cancelDeleteAction: accountDeleteConfirm.cancel,
  }
}
