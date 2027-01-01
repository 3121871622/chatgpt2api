/**
 * "My favorites" for the Klong prompt gallery — local-only, per portal user.
 *
 * Favorites live in localStorage under `qm_klong_prompts_favorites_v1@<uid>`
 * via creativeStorage's owner-scoped helpers, so one account never reads
 * another account's bucket. The payload is a plain JSON array of prompt ids,
 * always stored as strings (the API returns numeric ids). Reads are
 * defensive: corrupt JSON, wrong shapes, duplicates and non-string entries
 * never break the gallery. Writes fail soft (return false) so the UI keeps the
 * in-memory list working when the browser refuses localStorage.
 *
 * The workshop has its own independent favorite helpers; the two lists never
 * share a key or state.
 */
import { readCreativeItem, writeCreativeItem } from '../../creativeStorage'

export const KLONG_PROMPT_FAVORITES_KEY = 'qm_klong_prompts_favorites_v1'
export const KLONG_PROMPT_FAVORITES_LIMIT = 1000

/** Normalize a prompt id (numeric API id or stored string) to its stored form. */
export function klongPromptFavoriteId(raw: unknown): string {
  if (typeof raw === 'number') return Number.isFinite(raw) ? String(raw) : ''
  if (typeof raw === 'string') return raw.trim()
  return ''
}

/** String ids, deduplicated in insertion order, capped at the limit. */
export function normalizeKlongPromptFavorites(raw: readonly unknown[]): string[] {
  const ids: string[] = []
  const seen = new Set<string>()
  for (const value of raw) {
    const id = klongPromptFavoriteId(value)
    if (!id || seen.has(id)) continue
    seen.add(id)
    ids.push(id)
    if (ids.length >= KLONG_PROMPT_FAVORITES_LIMIT) break
  }
  return ids
}

/** Parse a stored payload; bad JSON or a non-array value means "no favorites". */
export function parseKlongPromptFavorites(raw: string | null | undefined): string[] {
  if (!raw) return []
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return []
  }
  if (!Array.isArray(parsed)) return []
  return normalizeKlongPromptFavorites(parsed)
}

export function serializeKlongPromptFavorites(raw: readonly unknown[]): string {
  return JSON.stringify(normalizeKlongPromptFavorites(raw))
}

export function readKlongPromptFavorites(userId: string | null | undefined): string[] {
  return parseKlongPromptFavorites(readCreativeItem(KLONG_PROMPT_FAVORITES_KEY, userId))
}

export function writeKlongPromptFavorites(
  ids: readonly unknown[],
  userId: string | null | undefined,
): boolean {
  return writeCreativeItem(KLONG_PROMPT_FAVORITES_KEY, serializeKlongPromptFavorites(ids), userId)
}

export interface KlongPromptFavoriteToggleResult {
  ids: string[]
  added: boolean
  changed: boolean
  /** True when an add was refused because the cap was reached. */
  full: boolean
}

/**
 * Pure toggle used by the gallery. At the cap, a new add is refused (`full`)
 * instead of silently evicting someone's oldest favorite; removing still works.
 */
export function toggleKlongPromptFavorite(
  rawIds: readonly unknown[],
  rawId: unknown,
): KlongPromptFavoriteToggleResult {
  const ids = normalizeKlongPromptFavorites(rawIds)
  const id = klongPromptFavoriteId(rawId)
  if (!id) return { ids, added: false, changed: false, full: false }
  const index = ids.indexOf(id)
  if (index >= 0) {
    ids.splice(index, 1)
    return { ids, added: false, changed: true, full: false }
  }
  if (ids.length >= KLONG_PROMPT_FAVORITES_LIMIT) {
    return { ids, added: false, changed: false, full: true }
  }
  ids.push(id)
  return { ids, added: true, changed: true, full: false }
}
