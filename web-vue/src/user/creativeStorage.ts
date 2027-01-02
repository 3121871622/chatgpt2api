/**
 * User-scoped localStorage for the creative tools (GenBox media library,
 * Klong conversations and the infinite canvas).
 *
 * Creative data used to live under shared, unscoped `qm_*_v1` keys, so a
 * second account logging in on the same browser could read the previous
 * user's images, prompts and canvas. Every key is now suffixed with the
 * signed-in portal user id; when no user is known the helpers behave as
 * storage-disabled instead of falling back to a shared bucket.
 */
export const GENBOX_COMPARE_RUNS_KEY = 'qm_genbox_compare_runs_v1'
export const GENBOX_EDIT_VERSIONS_KEY = 'qm_genbox_edit_versions_v1'
export const GENBOX_EDIT_ACTIVE_KEY = 'qm_genbox_edit_versions_active_v1'
/** Klong history-session folders; owned here so the purge registry covers every creative base key. */
export const KLONG_SESSION_FOLDERS_KEY = 'qm_klong_session_folders_v1'

/**
 * Every per-user creative base key. `readCreativeItem` / `writeCreativeItem`
 * append `@<uid>`; this registry drives both the one-time legacy shared-key
 * purge and the per-user logout purge. Add every new `qm_*_vN` creative key
 * here — `creativeStorage.test.mjs` scans the source and fails on a missing one.
 */
export const LEGACY_CREATIVE_STORAGE_KEYS = [
  'qm_genbox_library_v1',
  'qm_klong_agent_chat_v1',
  'qm_klong_sessions_v1',
  KLONG_SESSION_FOLDERS_KEY,
  'qm_klong_prompts_favorites_v1',
  'qm_workshop_favorites_v1',
  'qm_workshop_canvas_rounds_v1',
  'qm_workshop_canvas_chat_v1',
  'qm_workshop_canvas_bg_v1',
  'qm_workshop_canvas_notes_v1',
  'qm_workshop_canvas_projects_v1',
  'qm_workshop_canvas_active_project_v1',
  'qm_canvas_documents_v1',
  'qm_canvas_documents_conflict_v1',
  'qm_canvas_generation_prefs_v1',
  GENBOX_COMPARE_RUNS_KEY,
  GENBOX_EDIT_VERSIONS_KEY,
  GENBOX_EDIT_ACTIVE_KEY,
] as const

function normalizeUserId(userId: string | null | undefined): string {
  return String(userId ?? '').trim()
}

/** Scoped key for one user; an empty string means "do not read or write". */
export function scopedCreativeKey(baseKey: string, userId: string | null | undefined): string {
  const id = normalizeUserId(userId)
  if (!id) return ''
  return `${baseKey}@${encodeURIComponent(id)}`
}

export function readCreativeItem(
  baseKey: string,
  userId: string | null | undefined,
): string | null {
  const key = scopedCreativeKey(baseKey, userId)
  if (!key) return null
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export function writeCreativeItem(
  baseKey: string,
  value: string,
  userId: string | null | undefined,
): boolean {
  const key = scopedCreativeKey(baseKey, userId)
  if (!key) return false
  try {
    localStorage.setItem(key, value)
    return true
  } catch {
    return false
  }
}

/** Remove the old shared keys once; never migrate them to a user bucket. */
export function purgeLegacyCreativeStorage(): void {
  try {
    for (const key of LEGACY_CREATIVE_STORAGE_KEYS) localStorage.removeItem(key)
  } catch {
    /* storage can be unavailable in private windows */
  }
}

/** Drop one user's local creative data (used on logout / session clear). */
export function purgeCreativeStorageForUser(userId: string | null | undefined): void {
  const id = normalizeUserId(userId)
  if (!id) return
  try {
    for (const baseKey of LEGACY_CREATIVE_STORAGE_KEYS) {
      const key = scopedCreativeKey(baseKey, id)
      if (key) localStorage.removeItem(key)
    }
  } catch {
    /* storage can be unavailable in private windows */
  }
}
