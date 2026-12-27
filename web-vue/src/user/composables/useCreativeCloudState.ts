import { getCurrentInstance, nextTick, onBeforeUnmount, ref, type Ref } from 'vue'
import { creativeStateApi, creativeStateConflictData, errorMessage, errorStatus } from '../api'
import type { CreativeStateNamespace } from '../types'

export type CreativeCloudStatus = 'idle' | 'loading' | 'saving' | 'synced' | 'conflict' | 'offline' | 'error'

export interface CreativeCloudChannel<T = unknown> {
  namespace: CreativeStateNamespace
  /** Read the live view state (used for PUT and seeding). */
  readState: () => T
  /** Replace the live view state with a remote value. */
  applyState: (value: T) => void
  /** Write the same value to the user-scoped localStorage cache. */
  writeLocal: (value: T) => void
  /** Turn an untrusted remote payload into the shape this view can safely render. */
  normalize: (raw: unknown) => T
  /** Skip seeding when the local value is effectively empty (fresh account). */
  shouldSeed?: (value: T) => boolean
}

export interface CreativeCloudStateOptions {
  channels: CreativeCloudChannel<any>[]
  getUserId: () => string | undefined | null
  debounceMs?: number
  status?: Ref<CreativeCloudStatus>
  message?: Ref<string>
  afterLoad?: (info: { appliedRemote: boolean; loadedNamespaces: CreativeStateNamespace[] }) => void | Promise<void>
}

export interface CreativeCloudStateController {
  status: Ref<CreativeCloudStatus>
  message: Ref<string>
  appliedRemote: Ref<boolean>
  start: () => Promise<void>
  schedule: () => void
  flush: () => Promise<void>
  dispose: () => void
}

export const CLOUD_CONFLICT_MESSAGE = '另一设备已更新，请刷新/合并；本机修改已保留，尚未覆盖云端。'
export const CLOUD_OFFLINE_MESSAGE = '云端同步暂不可用，已使用本地缓存。'
const CLOUD_SYNC_MESSAGE = '云端已同步'

function stateText(value: unknown): string {
  try {
    return JSON.stringify(value) ?? 'null'
  } catch {
    return ''
  }
}

export function createCreativeCloudState(options: CreativeCloudStateOptions): CreativeCloudStateController {
  const status = options.status ?? ref<CreativeCloudStatus>('idle')
  const message = options.message ?? ref('')
  const appliedRemote = ref(false)
  const debounceMs = options.debounceMs ?? 500
  const channels = options.channels
  const revisions = new Map<string, number>()
  const lastSynced = new Map<string, string>()
  let userId = ''
  let disposed = false
  let initializing = false
  let ready = false
  let timer: number | null = null
  let flushing: Promise<void> | null = null

  function currentUserId(): string {
    try { return String(options.getUserId() || '') } catch { return '' }
  }

  function isCurrent(uid: string): boolean {
    return !disposed && currentUserId() === uid
  }

  function setStatus(next: CreativeCloudStatus, text = ''): void {
    status.value = next
    message.value = text
  }

  function hasPending(): boolean {
    return channels.some((channel) => stateText(channel.readState()) !== lastSynced.get(channel.namespace))
  }

  async function start(): Promise<void> {
    if (disposed || initializing || ready) return
    const uid = currentUserId()
    if (!uid) return
    userId = uid
    initializing = true
    appliedRemote.value = false
    ready = false
    setStatus('loading', '正在从云端同步…')
    try {
      const responses = await Promise.all(channels.map((channel) => creativeStateApi.get(channel.namespace)))
      if (!isCurrent(uid)) return
      const missing: CreativeCloudChannel<any>[] = []
      const loadedNamespaces: CreativeStateNamespace[] = []
      let remoteApplied = false
      channels.forEach((channel, index) => {
        const response = responses[index]
        const revision = Number(response?.revision)
        revisions.set(channel.namespace, Number.isFinite(revision) && revision >= 0 ? Math.trunc(revision) : 0)
        if (response?.exists) {
          loadedNamespaces.push(channel.namespace)
          const value = channel.normalize(response.state)
          channel.applyState(value)
          channel.writeLocal(value)
          remoteApplied = true
        } else {
          missing.push(channel)
        }
      })
      appliedRemote.value = remoteApplied
      if (remoteApplied) await nextTick()
      if (!isCurrent(uid)) return
      if (options.afterLoad) await options.afterLoad({ appliedRemote: remoteApplied, loadedNamespaces })
      if (!isCurrent(uid)) return
      await nextTick()
      for (const channel of missing) {
        const local = channel.readState()
        if (channel.shouldSeed && !channel.shouldSeed(local)) continue
        const saved = await creativeStateApi.put(channel.namespace, local, 0)
        if (!isCurrent(uid)) return
        const revision = Number(saved?.revision)
        revisions.set(channel.namespace, Number.isFinite(revision) && revision >= 0 ? Math.trunc(revision) : 1)
      }
      if (!isCurrent(uid)) return
      for (const channel of channels) lastSynced.set(channel.namespace, stateText(channel.readState()))
      await nextTick()
      if (!isCurrent(uid)) return
      ready = true
      setStatus('synced', CLOUD_SYNC_MESSAGE)
    } catch (error) {
      if (!isCurrent(uid)) return
      ready = false
      if (creativeStateConflictData(error) || errorStatus(error) === 409) {
        setStatus('conflict', CLOUD_CONFLICT_MESSAGE)
      } else if (errorStatus(error) === 0 || errorStatus(error) === 404 || errorStatus(error) === 405) {
        setStatus('offline', CLOUD_OFFLINE_MESSAGE)
      } else {
        setStatus('error', errorMessage(error, '云端同步失败，已使用本地缓存'))
      }
    } finally {
      initializing = false
    }
  }

  async function runFlush(): Promise<void> {
    if (!ready || !userId || currentUserId() !== userId) return
    if (status.value === 'conflict') return
    const pending = channels.filter((channel) => stateText(channel.readState()) !== lastSynced.get(channel.namespace))
    if (!pending.length) return
    setStatus('saving', '正在同步到云端…')
    for (const channel of pending) {
      if (!ready || currentUserId() !== userId) return
      const value = channel.readState()
      const text = stateText(value)
      if (text === lastSynced.get(channel.namespace)) continue
      try {
        const saved = await creativeStateApi.put(channel.namespace, value, revisions.get(channel.namespace) ?? 0)
        if (currentUserId() !== userId) return
        const revision = Number(saved?.revision)
        if (Number.isFinite(revision) && revision >= 0) revisions.set(channel.namespace, Math.trunc(revision))
        lastSynced.set(channel.namespace, text)
      } catch (error) {
        if (currentUserId() !== userId) return
        if (creativeStateConflictData(error) || errorStatus(error) === 409) {
          if (timer !== null) {
            window.clearTimeout(timer)
            timer = null
          }
          setStatus('conflict', CLOUD_CONFLICT_MESSAGE)
        } else {
          setStatus('offline', `云端同步失败，已保存本地缓存：${errorMessage(error, '网络暂不可用')}`)
        }
        return
      }
    }
    if (currentUserId() === userId) setStatus('synced', CLOUD_SYNC_MESSAGE)
  }

  function flush(): Promise<void> {
    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
    }
    if (!ready || !userId || currentUserId() !== userId || status.value === 'conflict') return Promise.resolve()
    if (flushing) return flushing
    flushing = runFlush().finally(() => {
      flushing = null
      if (!disposed && ready && currentUserId() === userId && status.value === 'synced' && hasPending()) schedule()
    })
    return flushing
  }

  function schedule(): void {
    if (disposed || !ready || currentUserId() !== userId) return
    if (status.value === 'conflict') return
    if (timer !== null) window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      timer = null
      void flush()
    }, debounceMs)
  }

  function dispose(): void {
    if (disposed) return
    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
      if (ready && currentUserId() === userId && status.value !== 'conflict') void flush()
    }
    disposed = true
  }

  return { status, message, appliedRemote, start, schedule, flush, dispose }
}

/** Component-side wrapper: registers automatic cleanup; callers call start() after restoring local state. */
export function useCreativeCloudState(options: CreativeCloudStateOptions): CreativeCloudStateController {
  const controller = createCreativeCloudState(options)
  if (getCurrentInstance()) onBeforeUnmount(() => controller.dispose())
  return controller
}
