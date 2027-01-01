/**
 * Filtering helpers for the creative-workshop shelf (WS-02).
 *
 * The shelf loads rows lazily (48 at a time), so category options are built
 * from the rows currently on the client and grow as more rows arrive. Rows
 * whose category is blank or absent fall into the "未分类" bucket instead of
 * leaking an `undefined` label; when no loaded row carries a category at all
 * (older API payloads without the field) the category bar stays hidden.
 */
import { workshopFavoriteId } from './workshopFavorites'

export const WORKSHOP_UNCATEGORIZED = '\u0000uncategorized'
export const WORKSHOP_UNCATEGORIZED_LABEL = '未分类'

export type WorkshopTypeFilter = 'all' | 'image' | 'video'
export type WorkshopFilterKind = 'query' | 'type' | 'category' | 'tag' | 'favorite'

export interface WorkshopFilterState {
  query: string
  type: WorkshopTypeFilter
  tag: string
  /** '' = all categories; otherwise a value returned by workshopCategoryKey(). */
  category: string
  /** "Only favorites" is AND-ed with every other filter. */
  favoritesOnly: boolean
  /** Stored favorite ids (stringified); unknown/absent item ids never match. */
  favoriteIds: readonly string[]
}

export interface WorkshopCategoryOption {
  value: string
  label: string
}

export interface WorkshopActiveFilter {
  kind: WorkshopFilterKind
  label: string
}

export interface WorkshopFilterItem {
  id?: string | number
  title?: string
  type?: string
  prompt?: string
  description?: string
  author?: string
  source_name?: string
  tags?: string[]
  category?: unknown
}

export function workshopCategoryName(item: { category?: unknown }): string {
  return typeof item.category === 'string' ? item.category.trim() : ''
}

export function workshopCategoryKey(item: { category?: unknown }): string {
  return workshopCategoryName(item) || WORKSHOP_UNCATEGORIZED
}

export function workshopCategoryLabel(value: string): string {
  return value === WORKSHOP_UNCATEGORIZED ? WORKSHOP_UNCATEGORIZED_LABEL : value
}

/**
 * Category options in a stable order: first appearance in the backend order
 * (published items are sorted by sort_weight), de-duplicated; "未分类" last.
 * Returns [] when no loaded row has a category, so legacy payloads keep the
 * page exactly as before (no empty filter bar).
 */
export function workshopCategoryOptions(items: readonly { category?: unknown }[]): WorkshopCategoryOption[] {
  const names: string[] = []
  let hasUncategorized = false
  for (const item of items) {
    const name = workshopCategoryName(item)
    if (!name) {
      hasUncategorized = true
      continue
    }
    if (!names.includes(name)) names.push(name)
  }
  if (!names.length) return []
  const options = names.map((name) => ({ value: name, label: name }))
  if (hasUncategorized) options.push({ value: WORKSHOP_UNCATEGORIZED, label: WORKSHOP_UNCATEGORIZED_LABEL })
  return options
}

export function workshopMatchesFilters(item: WorkshopFilterItem, filters: WorkshopFilterState): boolean {
  // Favorite-only is one more AND condition: it never bypasses the
  // search / type / category / tag checks below.
  if (filters.favoritesOnly) {
    const id = workshopFavoriteId(item.id)
    if (!id || !filters.favoriteIds.includes(id)) return false
  }
  if (filters.type !== 'all' && item.type !== filters.type) return false
  if (filters.tag && !(item.tags || []).includes(filters.tag)) return false
  if (filters.category && workshopCategoryKey(item) !== filters.category) return false
  const query = filters.query.trim().toLowerCase()
  if (!query) return true
  return [
    item.title || '',
    item.description || '',
    item.prompt || '',
    item.author || '',
    item.source_name || '',
    workshopCategoryLabel(workshopCategoryKey(item)),
    ...(item.tags || []),
  ]
    .join('\n')
    .toLowerCase()
    .includes(query)
}

export function workshopActiveFilters(filters: WorkshopFilterState): WorkshopActiveFilter[] {
  const active: WorkshopActiveFilter[] = []
  const query = filters.query.trim()
  if (query) active.push({ kind: 'query', label: `搜索：${query}` })
  if (filters.type !== 'all') active.push({ kind: 'type', label: `类型：${filters.type === 'video' ? '视频' : '图片'}` })
  if (filters.category) active.push({ kind: 'category', label: `分类：${workshopCategoryLabel(filters.category)}` })
  if (filters.tag) active.push({ kind: 'tag', label: `标签：${filters.tag}` })
  if (filters.favoritesOnly) active.push({ kind: 'favorite', label: '只看收藏' })
  return active
}
