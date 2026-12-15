import { onBeforeUnmount, ref } from 'vue'

export type AccountDeleteConfirmRequest = {
  title: string
  targetCount: number
  scopeLabel: string
  countText: string
  filterSummary: string
  matchingText: string
  pageText: string
  sampleLabels: string[]
  strongConfirm: boolean
  confirmText: string
}

/**
 * 批量删除的二次确认状态。`strongConfirm` 为真时弹窗要求输入“删除”，
 * 避免一次点击就删掉上百/上千个账号。
 */
export function useAccountDeleteConfirmRuntime() {
  const open = ref(false)
  const request = ref<AccountDeleteConfirmRequest | null>(null)
  let resolver: ((value: boolean) => void) | null = null

  function settle(value: boolean) {
    open.value = false
    const resolve = resolver
    resolver = null
    resolve?.(value)
  }

  function ask(next: AccountDeleteConfirmRequest) {
    return new Promise<boolean>((resolve) => {
      if (resolver) {
        const previous = resolver
        resolver = null
        previous(false)
      }
      request.value = next
      resolver = resolve
      open.value = true
    })
  }

  function confirm() {
    settle(true)
  }

  function cancel() {
    settle(false)
  }

  onBeforeUnmount(() => {
    if (resolver) settle(false)
  })

  return {
    open,
    request,
    ask,
    confirm,
    cancel,
  }
}
