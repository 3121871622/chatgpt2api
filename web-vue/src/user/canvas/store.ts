import { ref } from 'vue'
import { creativeStateApi, errorMessage, errorStatus } from '../api'
import { readCreativeItem, writeCreativeItem } from '../creativeStorage'
import { useUserAuthStore } from '../stores/auth'
import { normalizeCanvasDocumentsState, migrateLegacyCanvasData } from './document'
import type { CanvasDocument, CanvasDocumentsState } from './types'

/** Local mirror is only a read-through cache; the owner-scoped cloud state is authoritative. */
const CACHE_KEY = 'qm_canvas_documents_v1'
const CONFLICT_KEY = 'qm_canvas_documents_conflict_v1'
const LEGACY = {
  projects: 'qm_workshop_canvas_projects_v1',
  rounds: 'qm_workshop_canvas_rounds_v1',
  notes: 'qm_workshop_canvas_notes_v1',
  background: 'qm_workshop_canvas_bg_v1',
} as const

export const canvasDocuments = ref<CanvasDocument[]>([])
export const canvasDocumentsRevision = ref<number | null>(null)
export const canvasDocumentsLoading = ref(false)
export const canvasDocumentsSaving = ref(false)
export const canvasDocumentsError = ref('')
export const canvasDocumentsStatus = ref<'idle' | 'loading' | 'saving' | 'saved' | 'error' | 'conflict'>('idle')
export const canvasDocumentsMessage = ref('')

let loadedForUid = ''
let loadingPromise: Promise<void> | null = null

function parseJson(raw: string | null | undefined, fallback: unknown): unknown {
  if (!raw) return fallback
  try { return JSON.parse(raw) } catch { return fallback }
}

function readLocalDocs(uid: string): CanvasDocument[] {
  return normalizeCanvasDocumentsState(parseJson(readCreativeItem(CACHE_KEY, uid), {})).projects
}

function writeLocalDocs(uid: string, docs: CanvasDocument[]): void {
  try { writeCreativeItem(CACHE_KEY, JSON.stringify({ version: 1, projects: docs } satisfies CanvasDocumentsState), uid) } catch { /* cache is best-effort */ }
}

type CanvasDocumentsConflictDraft = {
  baseRevision: number | null
  projects: CanvasDocument[]
  at: number
}

function readConflictDraft(uid: string): CanvasDocumentsConflictDraft | null {
  const raw = readCreativeItem(CONFLICT_KEY, uid)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown> | null
    if (!parsed || typeof parsed !== 'object') return null
    const projects = normalizeCanvasDocumentsState(parsed).projects
    return {
      baseRevision: typeof parsed.baseRevision === 'number' ? parsed.baseRevision : null,
      projects,
      at: Number(parsed.at) || 0,
    }
  } catch {
    return null
  }
}

function writeConflictDraft(uid: string, draft: CanvasDocumentsConflictDraft): void {
  try {
    writeCreativeItem(CONFLICT_KEY, JSON.stringify({ version: 1, ...draft }), uid)
  } catch {
    /* the regular local cache below still has the latest draft */
  }
}

function clearConflictDraft(uid: string): void {
  try { writeCreativeItem(CONFLICT_KEY, '', uid) } catch { /* best-effort */ }
}

async function fetchLegacy(uid: string): Promise<CanvasDocument[]> {
  const local = {
    projects: parseJson(readCreativeItem(LEGACY.projects, uid), []),
    rounds: parseJson(readCreativeItem(LEGACY.rounds, uid), []),
    notes: parseJson(readCreativeItem(LEGACY.notes, uid), []),
    background: readCreativeItem(LEGACY.background, uid) || undefined,
  }
  let remote: Record<string, unknown> = {}
  try {
    const responses = await Promise.all([
      creativeStateApi.get('canvas_projects'),
      creativeStateApi.get('canvas_rounds'),
      creativeStateApi.get('canvas_notes'),
      creativeStateApi.get('canvas_bg'),
    ])
    if (responses[0]?.exists) remote.projects = responses[0].state
    if (responses[1]?.exists) remote.rounds = responses[1].state
    if (responses[2]?.exists) remote.notes = responses[2].state
    if (responses[3]?.exists) remote.background = responses[3].state
  } catch {
    /* local legacy data remains the fallback */
  }
  const projects = Array.isArray(remote.projects) && remote.projects.length ? remote.projects : local.projects
  const rounds = Array.isArray(remote.rounds) && remote.rounds.length ? remote.rounds : local.rounds
  const notes = Array.isArray(remote.notes) && remote.notes.length ? remote.notes : local.notes
  const background = remote.background || local.background || 'dots'
  return migrateLegacyCanvasData({ projects, rounds, notes, background })
}

/**
 * Load the new document store. If it does not exist yet, convert the old
 * canvas namespaces once (keeping the old namespaces untouched), then save.
 */
export async function ensureCanvasDocumentsLoaded(force = false): Promise<void> {
  const auth = useUserAuthStore()
  const uid = auth.user?.id || ''
  if (!uid) return
  if (!force && loadedForUid === uid && canvasDocumentsStatus.value !== 'idle') return
  if (loadingPromise && loadedForUid === uid) return loadingPromise
  canvasDocumentsLoading.value = true
  canvasDocumentsError.value = ''
  canvasDocumentsStatus.value = 'loading'
  canvasDocumentsMessage.value = '正在读取画布…'
  const promise = (async () => {
    const localDocs = readLocalDocs(uid)
    try {
      const response = await creativeStateApi.get('canvas_documents')
      let loaded: CanvasDocument[] = []
      let revision = Number(response?.revision) || 0
      if (response?.exists) {
        loaded = normalizeCanvasDocumentsState(response.state).projects
      } else {
        const migrated = await fetchLegacy(uid)
        if (migrated.length) {
          loaded = migrated
          const saved = await creativeStateApi.put('canvas_documents', { version: 1, projects: loaded }, revision)
          revision = Number(saved.revision) || revision
          canvasDocumentsMessage.value = `已把旧画布转换 ${loaded.length} 个，原数据仍保留`
        } else {
          loaded = localDocs
        }
      }
      const conflictDraft = readConflictDraft(uid)
      if (conflictDraft) {
        // Never replace an unresolved 409 draft with the cloud copy on page
        // load: that was the "follow the refresh hint and lose edits" trap.
        // Keep the draft in view until the user explicitly picks a resolution.
        canvasDocuments.value = conflictDraft.projects
        canvasDocumentsRevision.value = conflictDraft.baseRevision
        canvasDocumentsStatus.value = 'conflict'
        canvasDocumentsError.value = '检测到未保存的画布冲突草稿：云端已有更新。请进入对应画布，点击顶部保存状态按钮选择载入云端或覆盖保存。'
        canvasDocumentsMessage.value = canvasDocumentsError.value
        return
      }
      canvasDocuments.value = loaded
      canvasDocumentsRevision.value = revision
      canvasDocumentsStatus.value = 'saved'
      if (!canvasDocumentsMessage.value) canvasDocumentsMessage.value = '画布已加载'
      writeLocalDocs(uid, loaded)
    } catch (err) {
      canvasDocuments.value = localDocs
      canvasDocumentsStatus.value = 'error'
      canvasDocumentsError.value = errorMessage(err, '画布同步失败，已使用本机缓存')
      canvasDocumentsMessage.value = '画布同步失败，已使用本机缓存'
    } finally {
      loadedForUid = uid
      canvasDocumentsLoading.value = false
      loadingPromise = null
    }
  })()
  loadingPromise = promise
  return promise
}

export async function saveCanvasDocuments(next: CanvasDocument[] = canvasDocuments.value): Promise<boolean> {
  const auth = useUserAuthStore()
  const uid = auth.user?.id || ''
  if (!uid) return false
  canvasDocumentsSaving.value = true
  canvasDocumentsStatus.value = 'saving'
  canvasDocumentsMessage.value = '正在保存…'
  let lastError: unknown = null
  try {
    // Retry transient failures only. A 409 means another tab or MCP client
    // wrote the canvas after our revision was read; never silently overwrite
    // that newer state (previously this branch retried without base_revision).
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        const response = await creativeStateApi.put(
          'canvas_documents',
          { version: 1, projects: next },
          canvasDocumentsRevision.value ?? undefined,
        )
        canvasDocumentsRevision.value = Number(response.revision) || canvasDocumentsRevision.value
        clearConflictDraft(uid)
        canvasDocumentsStatus.value = 'saved'
        canvasDocumentsMessage.value = '已保存'
        canvasDocumentsError.value = ''
        writeLocalDocs(uid, next)
        return true
      } catch (err) {
        lastError = err
        const status = errorStatus(err)
        if (status === 409) {
          writeConflictDraft(uid, {
            baseRevision: canvasDocumentsRevision.value,
            projects: next,
            at: Date.now(),
          })
          canvasDocumentsStatus.value = 'conflict'
          canvasDocumentsError.value = '云端画布已在另一标签页或 MCP 更新；本次修改未覆盖云端，已保存为冲突草稿。请进入对应画布，点击顶部保存状态按钮处理。'
          canvasDocumentsMessage.value = canvasDocumentsError.value
          writeLocalDocs(uid, next)
          return false
        }
        const retryable = status === 0 || status === 408 || status === 429 || status >= 500
        if (!retryable || attempt >= 2) break
        await new Promise((resolve) => window.setTimeout(resolve, 200 * (attempt + 1)))
      }
    }
    canvasDocumentsStatus.value = 'error'
    canvasDocumentsError.value = errorMessage(lastError, '保存失败，本机修改已保留')
    canvasDocumentsMessage.value = canvasDocumentsError.value
    writeLocalDocs(uid, next)
    return false
  } finally {
    canvasDocumentsSaving.value = false
  }
}

/**
 * Explicit user choice for a 409 conflict. `cloud` discards the local draft
 * and adopts the latest server state; `local` first fetches the latest
 * revision and then saves the local draft over it. This is the only path
 * allowed to overwrite newer cloud state, and it requires a click/confirm.
 */
export async function resolveCanvasConflict(mode: 'cloud' | 'local'): Promise<boolean> {
  const auth = useUserAuthStore()
  const uid = auth.user?.id || ''
  if (!uid) return false
  try {
    const response = await creativeStateApi.get('canvas_documents')
    const cloudRevision = Number(response?.revision) || 0
    const cloud = response?.exists ? normalizeCanvasDocumentsState(response.state).projects : []
    if (mode === 'cloud') {
      canvasDocuments.value = cloud
      canvasDocumentsRevision.value = cloudRevision
      canvasDocumentsStatus.value = 'saved'
      canvasDocumentsError.value = ''
      canvasDocumentsMessage.value = '已载入云端最新版本，本地冲突草稿已丢弃'
      writeLocalDocs(uid, cloud)
      clearConflictDraft(uid)
      return true
    }
    // Use the in-memory document state, not the last persisted conflict draft:
    // the user may have edited again during the 600ms debounce after 409.
    const local = canvasDocuments.value
    canvasDocuments.value = local
    // Use the fresh revision only for this explicit overwrite request.
    canvasDocumentsRevision.value = cloudRevision
    const ok = await saveCanvasDocuments(local)
    if (ok) canvasDocumentsMessage.value = '已用本机版本覆盖云端'
    return ok
  } catch (err) {
    canvasDocumentsError.value = errorMessage(err, '处理画布冲突失败，请稍后重试')
    canvasDocumentsMessage.value = canvasDocumentsError.value
    return false
  }
}

export function resetCanvasDocumentsStoreForTests(): void {
  loadedForUid = ''
  loadingPromise = null
  canvasDocuments.value = []
  canvasDocumentsRevision.value = null
  canvasDocumentsLoading.value = false
  canvasDocumentsSaving.value = false
  canvasDocumentsError.value = ''
  canvasDocumentsStatus.value = 'idle'
  canvasDocumentsMessage.value = ''
}
