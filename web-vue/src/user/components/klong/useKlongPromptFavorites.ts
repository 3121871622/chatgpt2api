/**
 * Reactive glue between KlongPromptsView and the local favorites helpers.
 *
 * The owner is a getter so the view can pass the signed-in portal uid. A uid
 * change immediately reloads that user's own bucket (logout clears the list),
 * which keeps favorites from bleeding across accounts. A failed localStorage
 * write only flips `writeFailed`; the in-memory list still updates.
 */
import { ref, watch } from 'vue'
import {
  readKlongPromptFavorites,
  toggleKlongPromptFavorite,
  klongPromptFavoriteId,
  writeKlongPromptFavorites,
} from './klongPromptFavorites'

export type KlongPromptFavoriteToggleOutcome = 'added' | 'removed' | 'full' | 'invalid'

export interface KlongPromptFavoriteToggleRun {
  outcome: KlongPromptFavoriteToggleOutcome
  persisted: boolean
  ids: string[]
}

export function useKlongPromptFavorites(userId: () => string | null | undefined) {
  const favoriteIds = ref<string[]>([])
  const writeFailed = ref(false)

  function reload(): void {
    favoriteIds.value = readKlongPromptFavorites(userId())
    writeFailed.value = false
  }

  // `sync` so an account switch swaps the buckets before Vue renders the
  // next frame; the previous user's list never paints against the new uid.
  watch(() => String(userId() ?? ''), () => reload(), { immediate: true, flush: 'sync' })

  function isFavorite(id: unknown): boolean {
    const key = klongPromptFavoriteId(id)
    // Read the array itself (not a Set in a cached computed): the template
    // calls this helper inside v-for, and this direct dependency is the same
    // one that drives the filtered list when a favorite is toggled.
    return !!key && favoriteIds.value.includes(key)
  }

  function toggleFavorite(id: unknown): KlongPromptFavoriteToggleRun {
    const result = toggleKlongPromptFavorite(favoriteIds.value, id)
    if (result.full) return { outcome: 'full', persisted: false, ids: favoriteIds.value }
    if (!result.changed) return { outcome: 'invalid', persisted: false, ids: favoriteIds.value }
    favoriteIds.value = result.ids
    const persisted = writeKlongPromptFavorites(result.ids, userId())
    writeFailed.value = !persisted
    return { outcome: result.added ? 'added' : 'removed', persisted, ids: result.ids }
  }

  return { favoriteIds, writeFailed, isFavorite, toggleFavorite, reload }
}
