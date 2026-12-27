import { readCreativeItem, writeCreativeItem } from './creativeStorage'

/** Keep the history file bounded; newest items are stored first. */
export const MAX_STORED_COMPARE_RUNS = 12
export const MAX_STORED_EDIT_VERSIONS = 20

/**
 * Data URLs are inline images: keep modest ones (so tiny samples survive a
 * refresh) but do not let a pasted screenshot exhaust localStorage. A
 * `blob:` URL is only valid for the page that created it, so persistence
 * drops it and the view shows a placeholder instead.
 */
export const MAX_INLINE_IMAGE_CHARS = 120_000
/** Conservative bound (in UTF-16 code units) for one history JSON string. */
export const MAX_HISTORY_JSON_CHARS = 1_500_000

export function persistableImageUrl(value: unknown): string {
  if (typeof value !== 'string') return ''
  const url = value.trim()
  if (!url) return ''
  if (/^blob:/i.test(url)) return ''
  if (/^data:/i.test(url) && url.length > MAX_INLINE_IMAGE_CHARS) return ''
  return url
}

/** Parse a user-scoped localStorage array; malformed data degrades to []. */
export function readStoredHistoryArray(baseKey: string, userId: string | null | undefined): unknown[] {
  const raw = readCreativeItem(baseKey, userId)
  if (!raw) return []
  try {
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

/**
 * Write a user-scoped history array, shrinking it from the tail until it fits
 * both our soft budget and whatever localStorage will accept. Never throws:
 * quota / security errors simply return false and the live UI keeps working.
 */
export function writeStoredHistoryArray(
  baseKey: string,
  items: unknown[],
  userId: string | null | undefined,
  maxChars = MAX_HISTORY_JSON_CHARS,
): boolean {
  if (!userId) return false
  let kept = Array.isArray(items) ? items.slice() : []
  for (;;) {
    let text = ''
    try {
      text = JSON.stringify(kept) ?? '[]'
    } catch {
      return false
    }
    if (text.length <= maxChars && writeCreativeItem(baseKey, text, userId)) return true
    if (!kept.length) return false
    kept = kept.slice(0, -1)
  }
}
