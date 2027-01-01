/**
 * Pure filter predicates for the Klong prompt gallery.
 *
 * "Only favorites" is one more AND condition: it never bypasses the search
 * or tag checks. Favorite ids are compared in their normalized string form,
 * so the numeric ids returned by the API match the ids stored in
 * localStorage. Rows that arrive later (load-more) go through the same
 * predicate, so favorites stay put across pages.
 */
import { klongPromptFavoriteId } from './klongPromptFavorites'

export type KlongPromptFilterKind = 'query' | 'tag' | 'favorite'

export interface KlongPromptFilterState {
  query: string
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
}

export function klongPromptMatchesFilters(item: KlongPromptFilterItem, filters: KlongPromptFilterState): boolean {
  // Favorite-only is one more AND condition: it never bypasses the
  // search / tag checks below.
  if (filters.favoritesOnly) {
    const id = klongPromptFavoriteId(item.id)
    if (!id || !filters.favoriteIds.includes(id)) return false
  }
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
  if (filters.tag) active.push({ kind: 'tag', label: `标签：${filters.tag}` })
  if (filters.favoritesOnly) active.push({ kind: 'favorite', label: '只看收藏' })
  return active
}
