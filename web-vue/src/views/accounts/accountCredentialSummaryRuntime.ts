import { ref } from 'vue'

import { accountsApi, type AccountCredentialSummary } from '@/api/accounts'
import { usePageQuery } from '@/composables/usePageQuery'
import type { PageRuntime } from '@/composables/usePageRuntime'

export const ACCOUNT_CREDENTIAL_SUMMARY_REQUEST_KEY = 'accounts:credential-summary'

export type AccountSummaryCardKey =
  | 'all'
  | 'usable'
  | 'recoverable'
  | 'at_expiring'
  | 'rt_invalid'
  | 'unavailable'

export type AccountCredentialSummaryView = {
  total: number
  usable: number
  recoverable: number
  unavailable: number
  accessValid: number
  accessExpiring: number
  accessInvalid: number
  refreshValid: number
  refreshMissing: number
  refreshInvalid: number
}

function count(value: unknown) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? Math.max(0, Math.trunc(parsed)) : 0
}

/**
 * credential-summary 返回结构可能扩展新字段，这里只按既有字段兼容读取，
 * 缺失的桶按 0 处理，避免后端演进时拖垮摘要卡。
 */
export function normalizeAccountCredentialSummary(
  raw: AccountCredentialSummary | null | undefined,
): AccountCredentialSummaryView {
  const availability = (raw?.availability || {}) as Partial<AccountCredentialSummary['availability']>
  const access = (raw?.access || {}) as Partial<AccountCredentialSummary['access']>
  const refresh = (raw?.refresh || {}) as Partial<AccountCredentialSummary['refresh']>
  return {
    total: count(raw?.total),
    usable: count(availability.usable),
    recoverable: count(availability.recoverable),
    unavailable: count(availability.unavailable),
    accessValid: count(access.valid),
    accessExpiring: count(access.expiring),
    accessInvalid: count(access.invalid),
    refreshValid: count(refresh.valid),
    refreshMissing: count(refresh.missing),
    refreshInvalid: count(refresh.invalid),
  }
}

type AccountCredentialSummaryRuntimeOptions = {
  runtime: PageRuntime
}

export function useAccountCredentialSummaryRuntime(options: AccountCredentialSummaryRuntimeOptions) {
  const summary = ref<AccountCredentialSummaryView | null>(null)
  const loading = ref(false)
  const error = ref('')
  const query = usePageQuery({
    runtime: options.runtime,
    key: ACCOUNT_CREDENTIAL_SUMMARY_REQUEST_KEY,
    loading,
    error,
    errorMessage: '凭据汇总加载失败',
  })

  async function load() {
    if (!options.runtime.isActive.value) return
    await query.run(
      () => accountsApi.credentialSummary(),
      {
        apply: (data) => {
          summary.value = normalizeAccountCredentialSummary(data)
        },
      },
    )
  }

  function invalidate() {
    query.invalidate()
  }

  return {
    summary,
    loading,
    error,
    load,
    invalidate,
  }
}
