import { ref } from 'vue'
import { readCreativeItem, writeCreativeItem } from './creativeStorage'
import { createCreativeCloudState, type CreativeCloudStateController, type CreativeCloudStatus } from './composables/useCreativeCloudState'
import { useUserAuthStore } from './stores/auth'

export interface GenBoxLibraryItem {
  id: string
  url: string
  prompt: string
  model: string
  source: 'compare' | 'edit' | 'canvas' | 'klong'
  createdAt: number
}

const STORAGE_KEY = 'qm_genbox_library_v1'
export const genboxLibraryCloudStatus = ref<CreativeCloudStatus>('idle')
export const genboxLibraryCloudMessage = ref('')
const libraryListeners = new Set<() => void>()
let libraryCloudController: CreativeCloudStateController | null = null
let libraryCloudUserId = ''

function storageUserId(): string | undefined {
  try {
    return useUserAuthStore().user?.id || undefined
  } catch {
    return undefined
  }
}

export function listGenBoxLibrary(): GenBoxLibraryItem[] {
  ensureGenBoxLibraryCloudSync()
  try {
    const parsed = JSON.parse(readCreativeItem(STORAGE_KEY, storageUserId()) || '[]')
    return Array.isArray(parsed)
      ? parsed.filter((item) => item && typeof item.url === 'string' && typeof item.prompt === 'string')
      : []
  } catch {
    return []
  }
}

function write(items: GenBoxLibraryItem[]): void {
  writeCreativeItem(STORAGE_KEY, JSON.stringify(items.slice(0, 200)), storageUserId())
  notifyGenBoxLibrary()
  ensureGenBoxLibraryCloudSync()
  libraryCloudController?.schedule()
}

function notifyGenBoxLibrary(): void {
  for (const listener of [...libraryListeners]) {
    try { listener() } catch { /* listeners are views; never let one break a save */ }
  }
}

export function subscribeGenBoxLibrary(listener: () => void): () => void {
  libraryListeners.add(listener)
  return () => { libraryListeners.delete(listener) }
}

function normalizeRemoteLibrary(raw: unknown): GenBoxLibraryItem[] {
  const incoming = Array.isArray(raw) ? raw : []
  const items: GenBoxLibraryItem[] = []
  const seen = new Set<string>()
  for (const value of incoming) {
    const item = value as Partial<GenBoxLibraryItem> | null
    if (!item || typeof item.url !== 'string' || !item.url || typeof item.prompt !== 'string') continue
    if (seen.has(item.url) || items.length >= 200) continue
    seen.add(item.url)
    const source: GenBoxLibraryItem['source'] = item.source === 'edit' || item.source === 'canvas' || item.source === 'klong' ? item.source : 'compare'
    items.push({
      id: typeof item.id === 'string' && item.id ? item.id : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
      url: item.url,
      prompt: item.prompt.slice(0, 20000),
      model: String(item.model || '未知模型'),
      source,
      createdAt: Number(item.createdAt) || Date.now(),
    })
  }
  return items
}

function replaceLibraryLocal(value: GenBoxLibraryItem[]): void {
  writeCreativeItem(STORAGE_KEY, JSON.stringify(value.slice(0, 200)), storageUserId())
  notifyGenBoxLibrary()
}

export function ensureGenBoxLibraryCloudSync(): void {
  const uid = storageUserId() || ''
  if (!uid) return
  if (libraryCloudController && libraryCloudUserId === uid) return
  libraryCloudController?.dispose()
  libraryCloudUserId = uid
  genboxLibraryCloudStatus.value = 'idle'
  genboxLibraryCloudMessage.value = ''
  libraryCloudController = createCreativeCloudState({
    channels: [{
      namespace: 'genbox_library',
      readState: () => listGenBoxLibrary(),
      applyState: (value) => { replaceLibraryLocal(value) },
      writeLocal: (value) => { replaceLibraryLocal(value) },
      normalize: normalizeRemoteLibrary,
      shouldSeed: (value) => value.length > 0,
    }],
    getUserId: () => storageUserId(),
    status: genboxLibraryCloudStatus,
    message: genboxLibraryCloudMessage,
  })
  void libraryCloudController.start()
}

export function disposeGenBoxLibraryCloudSync(): void {
  libraryCloudController?.dispose()
  libraryCloudController = null
  libraryCloudUserId = ''
}

export function addGenBoxLibrary(item: Omit<GenBoxLibraryItem, 'id' | 'createdAt'>): 'added' | 'duplicate' {
  const items = listGenBoxLibrary()
  if (items.some((existing) => existing.url === item.url)) return 'duplicate'
  items.unshift({ ...item, id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`, createdAt: Date.now() })
  write(items)
  return 'added'
}

export function removeGenBoxLibrary(id: string): void {
  write(listGenBoxLibrary().filter((item) => item.id !== id))
}

export function importGenBoxLibrary(raw: unknown): { added: number; skipped: number } {
  const incoming = Array.isArray(raw) ? raw : []
  const items = listGenBoxLibrary()
  const seen = new Set(items.map((item) => item.url))
  let added = 0
  let skipped = 0
  for (const value of incoming) {
    const item = value as Partial<GenBoxLibraryItem> | null
    if (!item || typeof item.url !== 'string' || !item.url || typeof item.prompt !== 'string') { skipped += 1; continue }
    if (seen.has(item.url) || items.length >= 200) { skipped += 1; continue }
    seen.add(item.url)
    const source: GenBoxLibraryItem['source'] = item.source === 'edit' || item.source === 'canvas' || item.source === 'klong' ? item.source : 'compare'
    items.push({
      id: typeof item.id === 'string' && item.id ? item.id : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
      url: item.url,
      prompt: item.prompt.slice(0, 20000),
      model: String(item.model || '未知模型'),
      source,
      createdAt: Number(item.createdAt) || Date.now(),
    })
    added += 1
  }
  write(items.slice(0, 200))
  return { added, skipped }
}
