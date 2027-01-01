/**
 * "My favorites" for the creative-workshop shelf — local-only, per portal user.
 *
 * Favorites live in localStorage under `qm_workshop_favorites_v1@<uid>` via
 * creativeStorage's owner-scoped helpers, so one account never reads another
 * account's bucket. The payload is a plain JSON array of item ids, always
 * stored as strings (the API returns numeric ids). Reads are defensive:
 * corrupt JSON, wrong shapes, duplicates and non-string entries never break
 * the shelf. Writes fail soft (return false) so the UI can keep the in-memory
 * list working when the browser refuses localStorage.
 */
import { readCreativeItem, writeCreativeItem } from '../../creativeStorage'

export const WORKSHOP_FAVORITES_KEY = 'qm_workshop_favorites_v1'
export const WORKSHOP_FAVORITES_LIMIT = 1000

/** Normalize an item id (numeric API id or stored string) to its stored form. */
export function workshopFavoriteId(raw: unknown): string {
  if (typeof raw === 'number') return Number.isFinite(raw) ? String(raw) : ''
  if (typeof raw === 'string') return raw.trim()
  return ''
}

/** String ids, deduplicated in insertion order, capped at the limit. */
export function normalizeWorkshopFavorites(raw: readonly unknown[]): string[] {
  const ids: string[] = []
  const seen = new Set<string>()
  for (const value of raw) {
    const id = workshopFavoriteId(value)
    if (!id || seen.has(id)) continue
    seen.add(id)
    ids.push(id)
    if (ids.length >= WORKSHOP_FAVORITES_LIMIT) break
  }
  return ids
}

/** Parse a stored payload; bad JSON or a non-array value means "no favorites". */
export function parseWorkshopFavorites(raw: string | null | undefined): string[] {
  if (!raw) return []
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return []
  }
  if (!Array.isArray(parsed)) return []
  return normalizeWorkshopFavorites(parsed)
}

export function serializeWorkshopFavorites(raw: readonly unknown[]): string {
  return JSON.stringify(normalizeWorkshopFavorites(raw))
}

export function readWorkshopFavorites(userId: string | null | undefined): string[] {
  return parseWorkshopFavorites(readCreativeItem(WORKSHOP_FAVORITES_KEY, userId))
}

export function writeWorkshopFavorites(
  ids: readonly unknown[],
  userId: string | null | undefined,
): boolean {
  return writeCreativeItem(WORKSHOP_FAVORITES_KEY, serializeWorkshopFavorites(ids), userId)
}

export interface WorkshopFavoriteToggleResult {
  ids: string[]
  added: boolean
  changed: boolean
  /** True when an add was refused because the cap was reached. */
  full: boolean
}

/**
 * Pure toggle used by the shelf. At the cap, a new add is refused (`full`)
 * instead of silently evicting someone's oldest favorite; removing still works.
 */
export function toggleWorkshopFavorite(
  rawIds: readonly unknown[],
  rawId: unknown,
): WorkshopFavoriteToggleResult {
  const ids = normalizeWorkshopFavorites(rawIds)
  const id = workshopFavoriteId(rawId)
  if (!id) return { ids, added: false, changed: false, full: false }
  const index = ids.indexOf(id)
  if (index >= 0) {
    ids.splice(index, 1)
    return { ids, added: false, changed: true, full: false }
  }
  if (ids.length >= WORKSHOP_FAVORITES_LIMIT) {
    return { ids, added: false, changed: false, full: true }
  }
  ids.push(id)
  return { ids, added: true, changed: true, full: false }
}
