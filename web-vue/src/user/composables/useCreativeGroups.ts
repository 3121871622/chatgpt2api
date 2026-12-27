import { computed, ref } from 'vue'
import { billingApi, errorMessage } from '../api'
import { usePortalStore } from '../stores/portal'
import { toastError, toastSuccess } from '../toast'
import { resetCreativeCatalog, waitForCreativeCatalogReloads } from './useCreativeCatalog'
import type { PricingGroup } from '../types'

export function groupMultiplierValue(bp?: number | null): string {
  const value = Number(bp ?? 10000)
  if (!Number.isFinite(value) || value <= 0) return '1'
  return (value / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

export function pricingGroupOptionLabel(group: PricingGroup): string {
  const name = group.name || group.code || `分组 ${group.id}`
  return `${name} · x${groupMultiplierValue(group.multiplier_bp)}`
}

/**
 * Shared "current usage group" state for the creative views.
 *
 * Selecting another group:
 *   POST /api/user/pricing/group -> portal.refresh() -> invalidate catalogs
 *   -> wait for every active useCreativeCatalog() to reload -> re-enable.
 *
 * The catalog revision/watch mechanism lives in useCreativeCatalog so active
 * image.generate / image.edit / chat.complete composables all refresh without
 * reloading the page, and their selected models fall back to the new group's
 * first callable item (or empty state).
 */
export function useCreativeGroups() {
  const portal = usePortalStore()
  const groups = ref<PricingGroup[]>([])
  const currentGroupId = ref<number | null>(null)
  const loading = ref(false)
  const loaded = ref(false)
  const switching = ref(false)
  const error = ref('')
  let loadPromise: Promise<void> | null = null

  const currentGroup = computed<PricingGroup | null>(
    () => groups.value.find((group) => group.id === currentGroupId.value) || null,
  )
  const currentGroupText = computed(() => {
    if (currentGroup.value) return pricingGroupOptionLabel(currentGroup.value)
    const fallback = portal.group
    if (fallback) return `${fallback.name || fallback.code || '未分组'} · x${groupMultiplierValue(fallback.multiplier_bp)}`
    return '未选择'
  })

  async function loadGroups(force = false): Promise<void> {
    if (loadPromise) return loadPromise
    if (loaded.value && !force) return
    loading.value = true
    error.value = ''
    loadPromise = billingApi
      .pricingGroups()
      .then((result) => {
        const items = result.items ?? []
        groups.value = items
        const marked = items.find((group) => group.current)?.id
        currentGroupId.value = result.current_group_id ?? marked ?? null
        loaded.value = true
      })
      .catch((err: unknown) => {
        error.value = errorMessage(err, '分组列表加载失败，请稍后重试')
      })
      .finally(() => {
        loading.value = false
        loadPromise = null
      })
    return loadPromise
  }

  async function selectGroup(groupId: number | string): Promise<boolean> {
    const id = Number(groupId)
    if (!id) {
      error.value = '请选择要使用的分组'
      return false
    }
    if (id === currentGroupId.value) return true
    if (switching.value) return false
    const target = groups.value.find((group) => group.id === id)
    if (!target) {
      error.value = '所选分组不存在或已停用，请重新加载分组'
      return false
    }
    switching.value = true
    error.value = ''
    try {
      const result = await billingApi.selectPricingGroup(id)
      const nextId = Number(result.group?.id ?? id)
      currentGroupId.value = nextId
      groups.value = groups.value.map((group) => ({ ...group, current: group.id === nextId }))
      await portal.refresh()
      if (portal.error) error.value = portal.error
      // The selected group is already persisted; catalogs must be cleared and
      // reloaded even if the summary projection failed to refresh.
      resetCreativeCatalog()
      await waitForCreativeCatalogReloads()
      if (!error.value) toastSuccess(`已切换到「${target.name || target.code || target.id}」分组，模型目录已刷新`)
      return true
    } catch (err) {
      error.value = errorMessage(err, '切换分组失败，请稍后重试')
      toastError(error.value)
      return false
    } finally {
      switching.value = false
    }
  }

  return {
    groups,
    currentGroupId,
    currentGroup,
    currentGroupText,
    loading,
    loaded,
    switching,
    error,
    loadGroups,
    selectGroup,
  }
}
