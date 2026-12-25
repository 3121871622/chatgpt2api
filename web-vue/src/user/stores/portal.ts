import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { billingApi, errorMessage } from '../api'
import type { PortalGroup, PortalPlan, PortalSubscription, PortalSummary, UsageSummary, WalletInfo } from '../types'

/**
 * Shared accounting snapshot: balance chip, plan and group are needed by
 * several pages and by the shell. It is only a projection of the server
 * summary; every mutation re-reads it instead of doing local arithmetic.
 */
export const usePortalStore = defineStore('userPortal', () => {
  const summary = ref<PortalSummary | null>(null)
  const loading = ref(false)
  const error = ref('')
  const loadedAt = ref(0)

  let inflight: Promise<void> | null = null

  const wallet = computed<WalletInfo>(() => summary.value?.wallet ?? { balance_cents: 0, held_cents: 0 })
  const usage = computed<UsageSummary>(() => summary.value?.usage ?? { calls_30d: 0, spent_cents_30d: 0 })
  const plan = computed<PortalPlan | null>(() => summary.value?.plan ?? null)
  const subscription = computed<PortalSubscription | null>(() => summary.value?.subscription ?? null)
  const group = computed<PortalGroup | null>(() => summary.value?.group ?? null)
  const balanceCents = computed(() => Number(wallet.value.balance_cents ?? 0))
  const heldCents = computed(() => Number(wallet.value.held_cents ?? 0))

  async function refresh(): Promise<void> {
    if (inflight) return inflight
    loading.value = true
    error.value = ''
    inflight = billingApi
      .summary()
      .then((result) => {
        summary.value = result
        loadedAt.value = Date.now()
      })
      .catch((err: unknown) => {
        error.value = errorMessage(err, '无法加载账户概览')
      })
      .finally(() => {
        loading.value = false
        inflight = null
      })
    return inflight
  }

  function clear(): void {
    summary.value = null
    error.value = ''
    loadedAt.value = 0
  }

  return {
    summary,
    loading,
    error,
    loadedAt,
    wallet,
    usage,
    plan,
    subscription,
    group,
    balanceCents,
    heldCents,
    refresh,
    clear,
  }
})
