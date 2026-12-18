import { watch, type Ref } from 'vue'
import { useRoute, useRouter, type LocationQuery } from 'vue-router'

import type { AccountCredentialFilter, AccountSortKey } from '@/api/accounts'
import type { AccountStatusFilter } from './viewUtils'

/**
 * 账号页 URL query 同步。
 *
 * 只有非默认值才会写入 URL，默认筛选/第一页保持干净链接；挂载时从 URL 恢复，
 * KeepAlive 返回页面时若 URL 带筛选参数则应用，若被侧栏重置为裸 /accounts 则把
 * 当前筛选写回 URL，避免刷新丢失。
 */

export const ACCOUNT_ROUTE_MANAGED_KEYS = [
  'page',
  'page_size',
  'keyword',
  'status',
  'group_id',
  'credential',
  'search_token',
  'sort',
] as const

const STATUS_FILTERS: readonly AccountStatusFilter[] = ['all', 'normal', 'limited', 'abnormal', 'disabled']
const CREDENTIAL_FILTERS: readonly AccountCredentialFilter[] = [
  'all',
  'usable',
  'recoverable',
  'unavailable',
  'rt_missing',
  'rt_invalid',
  'at_expiring',
]
const SORT_FILTERS: readonly AccountSortKey[] = [
  'default',
  'quota_asc',
  'quota_desc',
  'last_used_desc',
  'last_used_asc',
  'failures_desc',
  'created_desc',
  'created_asc',
  'expires_asc',
]

export type AccountListRouteState = {
  page: number
  pageSize: number
  keyword: string
  status: AccountStatusFilter
  groupId: string
  credential: AccountCredentialFilter
  searchToken: boolean
  sort: AccountSortKey
}

export type AccountListRouteDefaults = {
  pageSize: number
  pageSizeMax: number
}

export type AccountListRouteQuery = {
  state: AccountListRouteState
  hasPageSize: boolean
  hasManagedQuery: boolean
}

export type AccountRouteApplyResult = {
  changed: boolean
  pageChanged: boolean
  pageSizeChanged: boolean
  filtersChanged: boolean
}

const EMPTY_APPLY_RESULT: AccountRouteApplyResult = {
  changed: false,
  pageChanged: false,
  pageSizeChanged: false,
  filtersChanged: false,
}

function queryText(value: unknown): string {
  if (Array.isArray(value)) return String(value[0] ?? '').trim()
  return String(value ?? '').trim()
}

function isStatusFilter(value: string): value is AccountStatusFilter {
  return (STATUS_FILTERS as readonly string[]).includes(value)
}

function isCredentialFilter(value: string): value is AccountCredentialFilter {
  return (CREDENTIAL_FILTERS as readonly string[]).includes(value)
}

function isSortFilter(value: string): value is AccountSortKey {
  return (SORT_FILTERS as readonly string[]).includes(value)
}

function parsePositiveInt(value: string, fallback: number): number {
  if (!/^\d+$/.test(value)) return fallback
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 1) return fallback
  return Math.trunc(parsed)
}

function parseBooleanFlag(value: string): boolean {
  return ['1', 'true', 'yes', 'on'].includes(value.toLowerCase())
}

export function readAccountListRouteQuery(
  query: LocationQuery,
  defaults: AccountListRouteDefaults,
): AccountListRouteQuery {
  const page = parsePositiveInt(queryText(query.page), 1)
  const rawPageSize = queryText(query.page_size)
  const parsedPageSize = parsePositiveInt(rawPageSize, 0)
  const hasPageSize = parsedPageSize > 0
  const pageSize = hasPageSize
    ? Math.min(parsedPageSize, Math.max(1, defaults.pageSizeMax))
    : defaults.pageSize
  const rawStatus = queryText(query.status)
  const rawCredential = queryText(query.credential)
  const rawSort = queryText(query.sort)
  const hasManagedQuery = ACCOUNT_ROUTE_MANAGED_KEYS.some((key) => queryText(query[key]) !== '')
  return {
    state: {
      page,
      pageSize: Math.max(1, pageSize),
      keyword: queryText(query.keyword),
      status: isStatusFilter(rawStatus) ? rawStatus : 'all',
      groupId: queryText(query.group_id) || 'all',
      credential: isCredentialFilter(rawCredential) ? rawCredential : 'all',
      searchToken: parseBooleanFlag(queryText(query.search_token)),
      sort: isSortFilter(rawSort) ? rawSort : 'default',
    },
    hasPageSize,
    hasManagedQuery,
  }
}

type AccountRouteQuerySyncOptions = {
  currentPage: Ref<number>
  pageSize: Ref<number>
  keyword: Ref<string>
  appliedKeyword: Ref<string>
  statusFilter: Ref<AccountStatusFilter>
  groupFilter: Ref<string>
  credentialFilter: Ref<AccountCredentialFilter>
  searchToken: Ref<boolean>
  sortFilter: Ref<AccountSortKey>
  defaults: AccountListRouteDefaults
  setPageSilently: (page: number) => void
}

export function useAccountRouteQuerySync(options: AccountRouteQuerySyncOptions) {
  const route = useRoute()
  const router = useRouter()
  let started = false
  let pendingQueryKey: string | null = null

  function isAccountsRoute() {
    return route.name === 'accounts' || route.path === '/accounts'
  }

  function currentState(): AccountListRouteState {
    return {
      page: options.currentPage.value,
      pageSize: options.pageSize.value,
      keyword: options.appliedKeyword.value.trim(),
      status: options.statusFilter.value,
      groupId: options.groupFilter.value || 'all',
      credential: options.credentialFilter.value,
      searchToken: options.searchToken.value,
      sort: options.sortFilter.value,
    }
  }

  function sameState(left: AccountListRouteState, right: AccountListRouteState) {
    return left.page === right.page
      && left.pageSize === right.pageSize
      && left.keyword === right.keyword
      && left.status === right.status
      && left.groupId === right.groupId
      && left.credential === right.credential
      && left.searchToken === right.searchToken
      && left.sort === right.sort
  }

  function queryKey(query: Record<string, string>) {
    return ACCOUNT_ROUTE_MANAGED_KEYS
      .map((key) => `${key}=${query[key] || ''}`)
      .join('&')
  }

  function stateToQuery(state: AccountListRouteState): Record<string, string> {
    const query: Record<string, string> = {}
    if (state.page > 1) query.page = String(state.page)
    if (state.pageSize !== options.defaults.pageSize) query.page_size = String(state.pageSize)
    if (state.keyword) query.keyword = state.keyword
    if (state.status !== 'all') query.status = state.status
    if (state.groupId !== 'all') query.group_id = state.groupId
    if (state.credential !== 'all') query.credential = state.credential
    if (state.searchToken) query.search_token = '1'
    if (state.sort !== 'default') query.sort = state.sort
    return query
  }

  function managedQueryFromRoute(): Record<string, string> {
    const current: Record<string, string> = {}
    for (const key of ACCOUNT_ROUTE_MANAGED_KEYS) {
      const value = queryText(route.query[key])
      if (value) current[key] = value
    }
    return current
  }

  function writeNow(force = false) {
    if (!started && !force) return
    if (!isAccountsRoute()) return
    const desired = stateToQuery(currentState())
    const desiredKey = queryKey(desired)
    if (pendingQueryKey === desiredKey) return
    const current = managedQueryFromRoute()
    const keys = new Set([...Object.keys(desired), ...Object.keys(current)])
    let same = true
    for (const key of keys) {
      if (current[key] !== desired[key]) {
        same = false
        break
      }
    }
    if (same && pendingQueryKey === null) return
    const next: LocationQuery = { ...route.query }
    for (const key of ACCOUNT_ROUTE_MANAGED_KEYS) delete next[key]
    Object.assign(next, desired)
    pendingQueryKey = desiredKey
    void router.replace({ query: next }).catch(() => {}).finally(() => {
      if (pendingQueryKey === desiredKey) pendingQueryKey = null
    })
  }

  function hasManagedRouteQuery() {
    return readAccountListRouteQuery(route.query, options.defaults).hasManagedQuery
  }

  function routeQueryMatchesState() {
    const parsed = readAccountListRouteQuery(route.query, options.defaults)
    return parsed.hasManagedQuery && sameState(parsed.state, currentState())
  }

  function applyRouteQuery(): AccountRouteApplyResult {
    const parsed = readAccountListRouteQuery(route.query, options.defaults)
    if (!parsed.hasManagedQuery) return { ...EMPTY_APPLY_RESULT }
    const next = parsed.state
    const current = currentState()
    const pageChanged = next.page !== current.page
    const pageSizeChanged = next.pageSize !== current.pageSize
    const keywordChanged = next.keyword !== current.keyword || next.keyword !== options.keyword.value.trim()
    const statusChanged = next.status !== current.status
    const groupChanged = next.groupId !== current.groupId
    const credentialChanged = next.credential !== current.credential
    const searchTokenChanged = next.searchToken !== current.searchToken
    const sortChanged = next.sort !== current.sort
    const filtersChanged = keywordChanged || statusChanged || groupChanged || credentialChanged || searchTokenChanged || sortChanged
    if (!pageChanged && !pageSizeChanged && !filtersChanged) return { ...EMPTY_APPLY_RESULT }

    if (pageChanged) options.setPageSilently(next.page)
    if (pageSizeChanged) options.pageSize.value = next.pageSize
    if (keywordChanged) {
      options.keyword.value = next.keyword
      options.appliedKeyword.value = next.keyword
    }
    if (statusChanged) options.statusFilter.value = next.status
    if (groupChanged) options.groupFilter.value = next.groupId
    if (credentialChanged) options.credentialFilter.value = next.credential
    if (searchTokenChanged) options.searchToken.value = next.searchToken
    if (sortChanged) options.sortFilter.value = next.sort
    return {
      changed: true,
      pageChanged,
      pageSizeChanged,
      filtersChanged,
    }
  }

  function restoreRouteQuery() {
    writeNow(true)
  }

  function hasNonDefaultState() {
    const state = currentState()
    return state.page > 1
      || state.pageSize !== options.defaults.pageSize
      || state.keyword !== ''
      || state.status !== 'all'
      || state.groupId !== 'all'
      || state.credential !== 'all'
      || state.searchToken
      || state.sort !== 'default'
  }

  function start() {
    started = true
    writeNow()
  }

  watch(
    [
      options.currentPage,
      options.pageSize,
      options.appliedKeyword,
      options.statusFilter,
      options.groupFilter,
      options.credentialFilter,
      options.searchToken,
      options.sortFilter,
    ],
    () => {
      writeNow()
    },
    { flush: 'post' },
  )

  // 点击侧栏“账号管理”会跳到裸 /accounts：KeepAlive 下页面不会重新激活，
  // 这里把内存里的筛选写回 URL，避免用户以为筛选被重置或刷新后丢失。
  watch(
    () => route.query,
    () => {
      if (!started || !isAccountsRoute()) return
      if (hasManagedRouteQuery()) return
      if (!hasNonDefaultState()) return
      restoreRouteQuery()
    },
    { deep: true },
  )

  return {
    currentState,
    start,
    writeNow,
    applyRouteQuery,
    hasManagedRouteQuery,
    routeQueryMatchesState,
    restoreRouteQuery,
  }
}
