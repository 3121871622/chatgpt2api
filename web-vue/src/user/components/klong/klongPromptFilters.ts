/**
 * Pure filter predicates for the Klong prompt gallery.
 *
 * "Only favorites" is one more AND condition: it never bypasses the search
 * or tag checks. Favorite ids are compared in their normalized string form,
 * so the numeric ids returned by the API match the ids stored in
 * localStorage. Rows that arrive later (load-more) go through the same
 * predicate, so favorites stay put across pages.
 *
 * Category and source are AND-ed facets too. Their options are derived from
 * the rows loaded so far (never a hardcoded taxonomy); blank/absent values are
 * ignored, and a facet with no values at all hides its control in the view.
 */
import { klongPromptFavoriteId } from './klongPromptFavorites'

export type KlongPromptFilterKind = 'query' | 'category' | 'source' | 'tag' | 'favorite'

export interface KlongPromptFilterState {
  query: string
  /** '' = all categories; otherwise the trimmed item.category value. */
  category?: string
  /** '' = all sources; otherwise the trimmed item.source_name value. */
  source?: string
  tag: string
  /** "Only favorites" is AND-ed with every other filter. */
  favoritesOnly: boolean
  /** Stored favorite ids (stringified); unknown/absent item ids never match. */
  favoriteIds: readonly string[]
}

export interface KlongPromptActiveFilter {
  kind: KlongPromptFilterKind
  label: string
}

export interface KlongPromptFilterItem {
  id?: string | number
  title?: string
  prompt?: string
  description?: string
  author?: string
  tags?: string[]
  category?: unknown
  source_name?: unknown
}

export function klongPromptCategoryName(item: { category?: unknown }): string {
  return typeof item.category === 'string' ? item.category.trim() : ''
}

export function klongPromptSourceName(item: { source_name?: unknown }): string {
  return typeof item.source_name === 'string' ? item.source_name.trim() : ''
}

function distinctNonEmpty(values: readonly string[]): string[] {
  const options: string[] = []
  const seen = new Set<string>()
  for (const value of values) {
    const name = value.trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    options.push(name)
  }
  return options
}

/** Category values in backend order; [] when no loaded row carries one. */
export function klongPromptCategoryOptions(items: readonly { category?: unknown }[]): string[] {
  return distinctNonEmpty(items.map((item) => klongPromptCategoryName(item)))
}

/** Source names in backend order; [] when no loaded row carries one. */
export function klongPromptSourceOptions(items: readonly { source_name?: unknown }[]): string[] {
  return distinctNonEmpty(items.map((item) => klongPromptSourceName(item)))
}

export function klongPromptMatchesFilters(item: KlongPromptFilterItem, filters: KlongPromptFilterState): boolean {
  // Favorite-only is one more AND condition: it never bypasses the
  // search / facet checks below.
  if (filters.favoritesOnly) {
    const id = klongPromptFavoriteId(item.id)
    if (!id || !filters.favoriteIds.includes(id)) return false
  }
  const category = (filters.category || '').trim()
  if (category && klongPromptCategoryName(item) !== category) return false
  const source = (filters.source || '').trim()
  if (source && klongPromptSourceName(item) !== source) return false
  if (filters.tag && !(item.tags || []).includes(filters.tag)) return false
  const query = filters.query.trim().toLowerCase()
  if (!query) return true
  return [
    item.title || '',
    item.prompt || '',
    item.description || '',
    item.author || '',
    ...(item.tags || []),
  ]
    .join('\n')
    .toLowerCase()
    .includes(query)
}

export function klongPromptActiveFilters(filters: KlongPromptFilterState): KlongPromptActiveFilter[] {
  const active: KlongPromptActiveFilter[] = []
  const query = filters.query.trim()
  if (query) active.push({ kind: 'query', label: `搜索：${query}` })
  const category = (filters.category || '').trim()
  if (category) active.push({ kind: 'category', label: `分类：${category}` })
  const source = (filters.source || '').trim()
  if (source) active.push({ kind: 'source', label: `来源：${source}` })
  if (filters.tag) active.push({ kind: 'tag', label: `标签：${filters.tag}` })
  if (filters.favoritesOnly) active.push({ kind: 'favorite', label: '只看收藏' })
  return active
}
