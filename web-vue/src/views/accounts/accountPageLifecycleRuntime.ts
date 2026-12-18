import { nextTick, watch, type Ref } from 'vue'

import { usePageDebouncedAction, usePageVisibilityReload } from '@/composables/usePageQuery'
import type { PageRuntime } from '@/composables/usePageRuntime'
import { useToast } from '@/composables/useToast'
import {
  getNumberPreference,
  getStringPreference,
  preferenceKeys,
  setNumberPreference,
  setStringPreference,
} from '@/lib/preferences'
import type { AccountRouteApplyResult } from './accountRouteQueryRuntime'

type AccountsViewMode = 'list' | 'cards'

export type AccountPageLifecycleRuntimeOptions = {
  runtime: PageRuntime
  viewMode: Ref<AccountsViewMode>
  pageSize: Ref<number>
  currentPage: Ref<number>
  keyword: Ref<string>
  appliedKeyword: Ref<string>
  statusFilter: Ref<string>
  groupFilter: Ref<string>
  credentialFilter: Ref<string>
  searchToken: Ref<boolean>
  sortFilter: Ref<string>
  selectedCount: Readonly<Ref<number>>
  pageSizeDefault: number
  pageSizeMax: number
  pageSizeOptions: readonly number[]
  /** URL 已显式指定 page_size 时，不用本地偏好覆盖它。 */
  hasRoutePageSize: boolean
  reloadTimerKey: string
  loadData: (options?: { silentErrorToast?: boolean; includeSummary?: boolean }) => Promise<void> | void
  loadGroups: (options?: { silentErrorToast?: boolean }) => Promise<void> | void
  invalidateData: () => void
  invalidateGroups: () => void
  cancelPendingData: () => void
  setPageSilently: (page: number) => void
  clearSelection: () => void
  clearPageSelection: () => void
  shouldSkipRefresh: () => boolean
  applyExternalRouteQuery?: () => AccountRouteApplyResult
  hasManagedRouteQuery?: () => boolean
  routeQueryMatchesState?: () => boolean
  restoreRouteQuery?: () => void
  startRouteQuerySync?: () => void
}

function selectionClearedMessage(reason: 'filter' | 'page-size', count: number) {
  const prefix = reason === 'filter' ? '筛选条件已变化' : '每页数量已变化'
  return `${prefix}，已清空已选的 ${count} 个账号`
}

/**
 * 账号页生命周期：
 * - 关键词输入 300ms 防抖后才写入 appliedKeyword，避免慢查询并发；
 * - 筛选/页码/每页数量变化时清空选择并提示；
 * - 列表失败只静默 toast，持久错误条由页面读取 usePageQuery 的 error 状态；
 * - KeepAlive 返回页面时按 URL 恢复筛选（侧栏裸链接则把当前筛选写回 URL）。
 */
export function useAccountPageLifecycleRuntime(options: AccountPageLifecycleRuntimeOptions) {
  const toast = useToast()
  let applyingInitial = false
  let applyingExternalRoute = false

  const keywordApplyTimer = usePageDebouncedAction({
    runtime: options.runtime,
    key: `${options.reloadTimerKey}:keyword`,
    delayMs: 300,
    shouldRun: () => !applyingInitial && !applyingExternalRoute,
    action: () => {
      applyKeywordNow()
    },
  })

  const listReloadDebounce = usePageDebouncedAction({
    runtime: options.runtime,
    key: options.reloadTimerKey,
    delayMs: 0,
    shouldRun: () => !applyingInitial && !applyingExternalRoute,
    action: () => {
      void options.loadData({ silentErrorToast: true, includeSummary: false })
    },
  })

  function scheduleListReload(delay = 0) {
    listReloadDebounce.schedule(delay)
  }

  function clearListReloadTimer() {
    listReloadDebounce.clear()
  }

  function applyKeywordNow() {
    const next = options.keyword.value.trim()
    if (options.appliedKeyword.value === next) return false
    options.appliedKeyword.value = next
    return true
  }

  function flushPendingKeyword() {
    keywordApplyTimer.clear()
    applyKeywordNow()
  }

  function applyPreferences() {
    const storedViewMode = getStringPreference(preferenceKeys.accountsViewMode)
    if (storedViewMode === 'list' || storedViewMode === 'cards') {
      options.viewMode.value = storedViewMode
    }
    if (!options.hasRoutePageSize) {
      options.pageSize.value = getNumberPreference(preferenceKeys.accountsPageSize, options.pageSizeDefault, {
        min: 1,
        max: options.pageSizeMax,
      })
    }
  }

  function setViewMode(mode: AccountsViewMode) {
    options.viewMode.value = mode
    setStringPreference(preferenceKeys.accountsViewMode, mode)
  }

  function invalidate() {
    flushPendingKeyword()
    options.cancelPendingData()
    options.invalidateData()
    options.invalidateGroups()
    clearListReloadTimer()
  }

  async function refresh(silentErrorToast = true) {
    await Promise.all([
      options.loadData({ silentErrorToast }),
      options.loadGroups({ silentErrorToast }),
    ])
  }

  async function applyExternalRoute() {
    if (options.hasManagedRouteQuery && !options.hasManagedRouteQuery()) {
      options.restoreRouteQuery?.()
      return false
    }
    if (options.routeQueryMatchesState?.()) return false
    if (!options.applyExternalRouteQuery) return false
    applyingExternalRoute = true
    try {
      const result = options.applyExternalRouteQuery()
      await nextTick()
      if (result.filtersChanged || result.pageSizeChanged) {
        const selectedBefore = options.selectedCount.value
        options.clearSelection()
        if (selectedBefore > 0 && options.runtime.isVisible.value) {
          toast.info(selectionClearedMessage(
            result.filtersChanged ? 'filter' : 'page-size',
            selectedBefore,
          ))
        }
      }
      return result.changed
    } finally {
      applyingExternalRoute = false
    }
  }

  watch(options.keyword, () => {
    if (applyingInitial || applyingExternalRoute) return
    keywordApplyTimer.schedule()
  })

  watch(
    [
      options.appliedKeyword,
      options.statusFilter,
      options.groupFilter,
      options.credentialFilter,
      options.searchToken,
      options.sortFilter,
    ],
    () => {
      if (applyingInitial || applyingExternalRoute) return
      const selectedBefore = options.selectedCount.value
      options.clearSelection()
      if (
        selectedBefore > 0
        && options.runtime.isActive.value
        && options.runtime.isVisible.value
      ) {
        toast.info(selectionClearedMessage('filter', selectedBefore))
      }
      options.cancelPendingData()
      if (options.currentPage.value !== 1) options.setPageSilently(1)
      scheduleListReload(0)
    },
  )

  watch(options.pageSize, () => {
    if (applyingInitial || applyingExternalRoute) return
    setNumberPreference(preferenceKeys.accountsPageSize, options.pageSize.value)
    const selectedBefore = options.selectedCount.value
    options.clearSelection()
    if (
      selectedBefore > 0
      && options.runtime.isActive.value
      && options.runtime.isVisible.value
    ) {
      toast.info(selectionClearedMessage('page-size', selectedBefore))
    }
    options.cancelPendingData()
    if (options.currentPage.value !== 1) options.setPageSilently(1)
    scheduleListReload()
  })

  watch(options.currentPage, () => {
    if (applyingInitial) return
    options.clearPageSelection()
  })

  options.runtime.onActivate(({ initial }) => {
    if (initial) {
      applyingInitial = true
      applyPreferences()
      void nextTick(() => {
        applyingInitial = false
      })
      void (async () => {
        await refresh(true)
        options.startRouteQuerySync?.()
      })()
      return
    }
    void (async () => {
      const routeApplied = await applyExternalRoute()
      if (routeApplied) {
        if (!options.shouldSkipRefresh()) await refresh(true)
        return
      }
      if (options.shouldSkipRefresh()) return
      await refresh(true)
    })()
  })

  options.runtime.onDeactivate(() => {
    invalidate()
  })

  usePageVisibilityReload({
    runtime: options.runtime,
    invalidate,
    reload: () => refresh(true),
    shouldReload: () => !options.shouldSkipRefresh(),
  })

  return {
    setViewMode,
    scheduleListReload,
    clearListReloadTimer,
    invalidate,
    refresh,
  }
}
