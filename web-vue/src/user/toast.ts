import { ref } from 'vue'

export interface ToastItem {
  id: number
  tone: 'success' | 'error' | 'info'
  message: string
  title?: string
}

export const toastItems = ref<ToastItem[]>([])

const timers = new Map<number, number>()
let sequence = 0

export function dismissToast(id: number): void {
  const timer = timers.get(id)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    timers.delete(id)
  }
  toastItems.value = toastItems.value.filter((item) => item.id !== id)
}

function pushToast(tone: ToastItem['tone'], message: string, title?: string): void {
  const id = ++sequence
  toastItems.value = [...toastItems.value.slice(-3), { id, tone, message, title }]
  timers.set(
    id,
    window.setTimeout(() => dismissToast(id), 4800),
  )
}

export function toastSuccess(message: string, title?: string): void {
  pushToast('success', message, title)
}

export function toastError(message: string, title?: string): void {
  pushToast('error', message, title)
}

export function toastInfo(message: string, title?: string): void {
  pushToast('info', message, title)
}

export function useToast() {
  return { success: toastSuccess, error: toastError, info: toastInfo }
}
