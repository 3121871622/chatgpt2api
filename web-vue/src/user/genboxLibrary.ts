import { readCreativeItem, writeCreativeItem } from './creativeStorage'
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

function storageUserId(): string | undefined {
  try {
    return useUserAuthStore().user?.id || undefined
  } catch {
    return undefined
  }
}

export function listGenBoxLibrary(): GenBoxLibraryItem[] {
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
