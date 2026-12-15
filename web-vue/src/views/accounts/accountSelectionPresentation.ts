import type { AccountCredentialFilter, AccountSelectionScope } from '@/api/accounts'
import type { AccountStatusFilter } from './viewUtils'

type AccountCredentialFilterValue = AccountCredentialFilter | 'all'

const ACCOUNT_STATUS_LABELS: Record<AccountStatusFilter, string> = {
  all: '全部状态',
  normal: '正常',
  limited: '限流',
  abnormal: '异常',
  disabled: '禁用',
}

const ACCOUNT_CREDENTIAL_LABELS: Record<AccountCredentialFilterValue, string> = {
  all: '全部凭据',
  usable: '可用（AT 有效）',
  recoverable: '可恢复（AT 失效·RT 可用）',
  unavailable: '死号（AT+RT 都失效）',
  rt_missing: 'RT 缺失',
  rt_invalid: 'RT 失效',
  at_expiring: 'AT 临期',
}

export type AccountFilterSummaryInput = {
  keyword: string
  status: AccountStatusFilter
  groupId: string
  groupName?: string
  credential: AccountCredentialFilterValue
  searchToken: boolean
}

export function accountCredentialFilterLabel(value: AccountCredentialFilterValue): string {
  return ACCOUNT_CREDENTIAL_LABELS[value] || value
}

export function buildAccountFilterSummary(input: AccountFilterSummaryInput): string {
  const parts: string[] = []
  const keyword = input.keyword.trim()
  if (keyword) {
    parts.push(input.searchToken ? `关键词“${keyword}”（包含 Token）` : `关键词“${keyword}”`)
  } else if (input.searchToken) {
    parts.push('搜索包含 Token（未填写关键词）')
  }
  if (input.status !== 'all') {
    parts.push(`状态：${ACCOUNT_STATUS_LABELS[input.status]}`)
  }
  if (input.groupId !== 'all') {
    const groupLabel = input.groupId === '__ungrouped__'
      ? '未分组'
      : (input.groupName || input.groupId)
    parts.push(`账号组：${groupLabel}`)
  }
  if (input.credential !== 'all') {
    parts.push(`凭据：${accountCredentialFilterLabel(input.credential)}`)
  }
  return parts.length ? parts.join(' · ') : '未设置筛选（全部账号）'
}

export type AccountSelectionDescriptionInput = {
  useSelectionScope: boolean
  scopeMode: AccountSelectionScope['mode']
  targetCount: number
  targetIds: readonly string[]
  pageIds: ReadonlySet<string>
  page: number
  pageSize: number
  matchingTotal: number
  allTotal: number
  filterSummary: string
  sampleLabels: readonly string[]
}

export type AccountSelectionDescription = {
  scopeLabel: string
  countText: string
  filterSummary: string
  matchingText: string
  pageText: string
  sampleLabels: string[]
  strongConfirm: boolean
}

export function describeAccountSelection(
  input: AccountSelectionDescriptionInput,
): AccountSelectionDescription {
  const targetCount = Math.max(0, Math.trunc(Number(input.targetCount || 0)))
  const allOnCurrentPage = targetCount > 0 && input.targetIds.every((id) => input.pageIds.has(id))
  let scopeLabel = '已选账号'
  if (input.useSelectionScope) {
    scopeLabel = input.scopeMode === 'all' ? '全部账号' : '当前筛选下全部账号'
  } else if (targetCount > 0) {
    scopeLabel = allOnCurrentPage ? '当前页已选账号' : '跨页已选账号'
  }

  let matchingText = `全部账号共 ${input.allTotal} 个`
  if (input.useSelectionScope && input.scopeMode === 'filter') {
    matchingText = `当前筛选共 ${input.matchingTotal} 个账号（全部账号共 ${input.allTotal} 个）`
  } else if (!input.useSelectionScope) {
    matchingText = `当前筛选共 ${input.matchingTotal} 个账号（全部账号共 ${input.allTotal} 个）`
  }

  return {
    scopeLabel,
    countText: `${targetCount} 个账号`,
    filterSummary: input.filterSummary,
    matchingText,
    pageText: `第 ${Math.max(1, input.page)} 页，每页 ${Math.max(1, input.pageSize)} 个`,
    sampleLabels: Array.from(new Set(input.sampleLabels.map((item) => item.trim()).filter(Boolean))).slice(0, 5),
    strongConfirm: input.useSelectionScope || targetCount >= 100,
  }
}
