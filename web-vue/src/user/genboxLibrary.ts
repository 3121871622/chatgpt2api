export interface GenBoxLibraryItem {
  id: string
  url: string
  prompt: string
  model: string
  source: 'compare' | 'edit' | 'canvas' | 'klong'
  createdAt: number
}

const STORAGE_KEY = 'qm_genbox_library_v1'

export function listGenBoxLibrary(): GenBoxLibraryItem[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(parsed)
      ? parsed.filter((item) => item && typeof item.url === 'string' && typeof item.prompt === 'string')
      : []
  } catch {
    return []
  }
}

function write(items: GenBoxLibraryItem[]): void {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, 200))) } catch { /* storage unavailable */ }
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
