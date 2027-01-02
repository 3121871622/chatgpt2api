/**
 * Klong 历史会话的文件夹与搜索（KL-07）。
 *
 * 文件夹定义保存在 `qm_klong_session_folders_v1@<uid>`（creativeStorage 的
 * owner 作用域 key）。会话仍存在 `qm_klong_sessions_v1` 里并通过现有
 * `klong_sessions` 云频道同步；每条会话只额外带一个可选的 `folderId`。
 *
 * 文件夹目前是「本机 + 按账号」的数据：云端白名单（后端 services/
 * user_creative_state_service.py）与 CreativeStateNamespace 都没有
 * `klong_session_folders`，不在本任务写范围内，所以这里不新开云频道。
 * 因此其它设备同步来的 `folderId` 若在本机找不到对应文件夹，就按「未分组」
 * 展示（不删除、不改写该 id），等本机有同 id 文件夹时自然归位。
 *
 * 这里全部是纯函数或 localStorage 读写：不依赖 Vue，方便 Node 断言。
 */
import { KLONG_SESSION_FOLDERS_KEY, readCreativeItem, writeCreativeItem } from '../../creativeStorage'

// The key constant lives in creativeStorage so the logout purge registry owns
// it; re-exported here to keep this module's public surface unchanged.
export { KLONG_SESSION_FOLDERS_KEY }
export const KLONG_SESSION_FOLDERS_LIMIT = 50
export const KLONG_SESSION_FOLDER_NAME_MAX = 40
export const KLONG_SESSION_FOLDER_ID_MAX = 80

export const KLONG_SESSION_FILTER_ALL = 'all'
export const KLONG_SESSION_FILTER_UNGROUPED = 'ungrouped'
export const KLONG_SESSION_FOLDER_FILTER_PREFIX = 'folder:'

export type KlongSessionFolder = { id: string; name: string; createdAt: number }
export type KlongSessionFolderFilterState = { folder?: string; query?: string }
export type KlongSessionFolderOptionKind = 'all' | 'ungrouped' | 'folder'
export interface KlongSessionFolderOption {
  value: string
  label: string
  count: number
  kind: KlongSessionFolderOptionKind
}
export interface KlongSessionFolderCounts {
  all: number
  ungrouped: number
  byFolder: Record<string, number>
}
export type KlongFolderNameIssue = 'empty' | 'too_long' | 'duplicate'
export type KlongFolderNameCheck =
  | { ok: true; name: string }
  | { ok: false; issue: KlongFolderNameIssue; message: string }
export interface KlongSessionFolderEditResult {
  ok: boolean
  folders: KlongSessionFolder[]
  message: string
  folder?: KlongSessionFolder
}
export interface KlongSessionFolderMoveResult<T> {
  ok: boolean
  sessions: T[]
  message: string
}
export interface KlongSessionFolderDeletePlan<T> {
  sessions: T[]
  cleared: number
}

/** 文件夹名：去掉首尾空白并把内部连续空白压成一个空格。 */
export function normalizeKlongFolderName(raw: unknown): string {
  return typeof raw === 'string' ? raw.replace(/\s+/g, ' ').trim() : ''
}

/** 去重比较用的 key（大小写 / 全半角视为同名）。 */
function klongFolderNameKey(name: string): string {
  return name.normalize('NFKC').toLowerCase()
}

/** 文件夹 id：只接受字符串，trim 并限长；坏值当「未分组」。 */
export function normalizeKlongSessionFolderId(raw: unknown): string {
  return typeof raw === 'string' ? raw.trim().slice(0, KLONG_SESSION_FOLDER_ID_MAX) : ''
}

/**
 * 把存储 / 远端拿来的任意值整理成可信的文件夹列表：
 * 坏条目跳过、id 与名称（大小写不敏感）去重、名称限长、最多 50 个。
 */
export function normalizeKlongSessionFolders(raw: unknown): KlongSessionFolder[] {
  if (!Array.isArray(raw)) return []
  const folders: KlongSessionFolder[] = []
  const ids = new Set<string>()
  const names = new Set<string>()
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const value = entry as Record<string, unknown>
    const id = normalizeKlongSessionFolderId(value.id)
    if (!id || ids.has(id)) continue
    const name = normalizeKlongFolderName(value.name).slice(0, KLONG_SESSION_FOLDER_NAME_MAX).trim()
    if (!name) continue
    const nameKey = klongFolderNameKey(name)
    if (names.has(nameKey)) continue
    const createdAt = Number(value.createdAt)
    folders.push({
      id,
      name,
      createdAt: Number.isFinite(createdAt) && createdAt > 0 ? Math.trunc(createdAt) : 0,
    })
    ids.add(id)
    names.add(nameKey)
    if (folders.length >= KLONG_SESSION_FOLDERS_LIMIT) break
  }
  return folders
}

/** 校验新名称（新建与重命名共用）。excludeId 用于「改成自己原来的名字」。 */
export function validateKlongSessionFolderName(
  rawName: unknown,
  folders: readonly KlongSessionFolder[],
  excludeId = '',
): KlongFolderNameCheck {
  const name = normalizeKlongFolderName(rawName)
  if (!name) return { ok: false, issue: 'empty', message: '文件夹名称不能为空' }
  if (name.length > KLONG_SESSION_FOLDER_NAME_MAX) {
    return { ok: false, issue: 'too_long', message: `文件夹名称最多 ${KLONG_SESSION_FOLDER_NAME_MAX} 个字` }
  }
  const key = klongFolderNameKey(name)
  const duplicate = folders.some(
    (folder) => folder.id !== excludeId && klongFolderNameKey(folder.name) === key,
  )
  if (duplicate) return { ok: false, issue: 'duplicate', message: '已有同名文件夹，请换一个名称' }
  return { ok: true, name }
}

/** 新建文件夹（不修改入参）。id 与 now 由调用方传入，方便测试取确定值。 */
export function createKlongSessionFolder(
  folders: readonly KlongSessionFolder[],
  rawName: unknown,
  id: string,
  now = Date.now(),
): KlongSessionFolderEditResult {
  const current = normalizeKlongSessionFolders(folders)
  if (current.length >= KLONG_SESSION_FOLDERS_LIMIT) {
    return { ok: false, folders: current, message: `最多只能创建 ${KLONG_SESSION_FOLDERS_LIMIT} 个文件夹` }
  }
  const check = validateKlongSessionFolderName(rawName, current)
  if (!check.ok) return { ok: false, folders: current, message: check.message }
  const folderId = normalizeKlongSessionFolderId(id)
  if (!folderId || current.some((folder) => folder.id === folderId)) {
    return { ok: false, folders: current, message: '新建文件夹失败，请重试' }
  }
  const createdAt = Number(now)
  const folder: KlongSessionFolder = {
    id: folderId,
    name: check.name,
    createdAt: Number.isFinite(createdAt) && createdAt > 0 ? Math.trunc(createdAt) : Date.now(),
  }
  return { ok: true, folders: [...current, folder], message: '', folder }
}

/** 重命名文件夹；空名 / 过长 / 与其他文件夹重名都拒绝并返回原列表。 */
export function renameKlongSessionFolder(
  folders: readonly KlongSessionFolder[],
  folderId: string,
  rawName: unknown,
): KlongSessionFolderEditResult {
  const current = normalizeKlongSessionFolders(folders)
  const id = normalizeKlongSessionFolderId(folderId)
  const index = current.findIndex((folder) => folder.id === id)
  if (index < 0) return { ok: false, folders: current, message: '文件夹不存在，可能已被删除' }
  const check = validateKlongSessionFolderName(rawName, current, id)
  if (!check.ok) return { ok: false, folders: current, message: check.message }
  const next = current.slice()
  next[index] = { ...current[index], name: check.name }
  return { ok: true, folders: next, message: '', folder: next[index] }
}

/** 只删除文件夹定义；会话的 folderId 由 deleteKlongSessionFolderPlan 清理。 */
export function deleteKlongSessionFolder(
  folders: readonly KlongSessionFolder[],
  folderId: string,
): KlongSessionFolderEditResult {
  const current = normalizeKlongSessionFolders(folders)
  const id = normalizeKlongSessionFolderId(folderId)
  if (!current.some((folder) => folder.id === id)) {
    return { ok: false, folders: current, message: '文件夹不存在，可能已被删除' }
  }
  return { ok: true, folders: current.filter((folder) => folder.id !== id), message: '' }
}

/**
 * 删除文件夹的会话侧计划：把属于它的会话移到「未分组」（删除 folderId），
 * 绝不删除会话本身；返回新数组，不修改入参。
 */
export function deleteKlongSessionFolderPlan<T extends { folderId?: string }>(
  sessions: readonly T[],
  folderId: string,
): KlongSessionFolderDeletePlan<T> {
  const id = normalizeKlongSessionFolderId(folderId)
  if (!id) return { sessions: sessions.slice(), cleared: 0 }
  let cleared = 0
  const next = sessions.map((session) => {
    if (normalizeKlongSessionFolderId((session as { folderId?: unknown }).folderId) !== id) return session
    cleared += 1
    const copy = { ...session } as T & { folderId?: string }
    delete copy.folderId
    return copy
  })
  return { sessions: next, cleared }
}

/** 把一条会话移到目标文件夹；folderId 为空 = 未分组。 */
export function moveKlongSessionToFolder<T extends { id: string; folderId?: string }>(
  sessions: readonly T[],
  sessionId: string,
  folderId: string,
  folders: readonly KlongSessionFolder[],
): KlongSessionFolderMoveResult<T> {
  const target = normalizeKlongSessionFolderId(folderId)
  if (target && !folders.some((folder) => folder.id === target)) {
    return { ok: false, sessions: sessions.slice(), message: '目标文件夹不存在，可能已被删除' }
  }
  const index = sessions.findIndex((session) => session.id === sessionId)
  if (index < 0) return { ok: false, sessions: sessions.slice(), message: '会话不存在，可能已被删除' }
  const next = sessions.slice()
  const copy = { ...sessions[index] } as T & { folderId?: string }
  if (target) copy.folderId = target
  else delete copy.folderId
  next[index] = copy
  return { ok: true, sessions: next, message: '' }
}

/** 会话实际显示的文件夹 id：未知 / 已删除的 folderId 一律按未分组处理。 */
export function effectiveKlongSessionFolderId(
  session: { folderId?: unknown } | null | undefined,
  folders: readonly KlongSessionFolder[],
): string {
  const id = normalizeKlongSessionFolderId(session?.folderId)
  return id && folders.some((folder) => folder.id === id) ? id : ''
}

/** 全部 / 未分组 / 各文件夹的会话数量（未知 folderId 计入未分组）。 */
export function klongSessionFolderCounts(
  sessions: readonly { folderId?: unknown }[],
  folders: readonly KlongSessionFolder[],
): KlongSessionFolderCounts {
  const byFolder: Record<string, number> = Object.fromEntries(folders.map((folder) => [folder.id, 0]))
  let ungrouped = 0
  for (const session of sessions) {
    const id = effectiveKlongSessionFolderId(session, folders)
    if (id) byFolder[id] = (byFolder[id] ?? 0) + 1
    else ungrouped += 1
  }
  return { all: sessions.length, ungrouped, byFolder }
}

/** 文件夹筛选条的数据：全部、未分组，再接各文件夹（按 folders 顺序）。 */
export function klongSessionFolderFilterOptions(
  sessions: readonly { folderId?: unknown }[],
  folders: readonly KlongSessionFolder[],
): KlongSessionFolderOption[] {
  const counts = klongSessionFolderCounts(sessions, folders)
  return [
    { value: KLONG_SESSION_FILTER_ALL, label: '全部', count: counts.all, kind: 'all' },
    { value: KLONG_SESSION_FILTER_UNGROUPED, label: '未分组', count: counts.ungrouped, kind: 'ungrouped' },
    ...folders.map((folder): KlongSessionFolderOption => ({
      value: `${KLONG_SESSION_FOLDER_FILTER_PREFIX}${folder.id}`,
      label: folder.name,
      count: counts.byFolder[folder.id] ?? 0,
      kind: 'folder',
    })),
  ]
}

/** 某个文件夹对应的筛选值。 */
export function klongSessionFolderFilterValue(folderId: string): string {
  const id = normalizeKlongSessionFolderId(folderId)
  return id ? `${KLONG_SESSION_FOLDER_FILTER_PREFIX}${id}` : KLONG_SESSION_FILTER_ALL
}

/** 把过期 / 伪造的筛选值归一到合法的值（未知文件夹回落到「全部」）。 */
export function normalizeKlongSessionFolderFilter(
  filter: unknown,
  folders: readonly KlongSessionFolder[],
): string {
  const value = typeof filter === 'string' ? filter : ''
  if (value === KLONG_SESSION_FILTER_ALL || value === KLONG_SESSION_FILTER_UNGROUPED) return value
  if (value.startsWith(KLONG_SESSION_FOLDER_FILTER_PREFIX)) {
    const id = value.slice(KLONG_SESSION_FOLDER_FILTER_PREFIX.length)
    if (folders.some((folder) => folder.id === id)) return value
  }
  return KLONG_SESSION_FILTER_ALL
}

/** 当前筛选指向的文件夹（全部 / 未分组时为 null）。 */
export function activeKlongSessionFolder(
  filter: unknown,
  folders: readonly KlongSessionFolder[],
): KlongSessionFolder | null {
  const value = normalizeKlongSessionFolderFilter(filter, folders)
  if (!value.startsWith(KLONG_SESSION_FOLDER_FILTER_PREFIX)) return null
  const id = value.slice(KLONG_SESSION_FOLDER_FILTER_PREFIX.length)
  return folders.find((folder) => folder.id === id) ?? null
}

function normalizeKlongSessionSearchText(raw: unknown): string {
  return typeof raw === 'string' ? raw.normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim() : ''
}

/**
 * 搜索：标题 + 每条消息的 content（以及 assistant 的 prompt）里做
 * 大小写 / 全半角不敏感的子串匹配。多个以空格分开的词要求全部命中
 * （可以分别落在标题与不同消息里）。空查询 = 全部匹配。
 */
export function klongSessionMatchesSearch(
  session: {
    title?: unknown
    messages?: readonly { content?: unknown; prompt?: unknown }[] | null
  } | null | undefined,
  query: unknown,
): boolean {
  const text = normalizeKlongSessionSearchText(query)
  if (!text) return true
  const parts: string[] = [normalizeKlongSessionSearchText(session?.title)]
  const messages = session?.messages
  if (Array.isArray(messages)) {
    for (const message of messages) {
      if (!message || typeof message !== 'object') continue
      parts.push(normalizeKlongSessionSearchText(message.content))
      parts.push(normalizeKlongSessionSearchText(message.prompt))
    }
  }
  const haystack = parts.join('\n')
  return text.split(' ').every((token) => haystack.includes(token))
}

/**
 * 文件夹筛选与搜索 AND 的结果。文件夹筛选先归一（未知值 = 全部）；
 * 未分组的判定是「effective folder id 为空」，所以已删除 / 未知的
 * folderId 也落在未分组里。
 */
export function filterKlongSessions<T extends {
  title?: unknown
  folderId?: unknown
  messages?: readonly { content?: unknown; prompt?: unknown }[] | null
}>(
  sessions: readonly T[],
  state: KlongSessionFolderFilterState = {},
  folders: readonly KlongSessionFolder[] = [],
): T[] {
  const filter = normalizeKlongSessionFolderFilter(state.folder ?? KLONG_SESSION_FILTER_ALL, folders)
  const folderId = filter.startsWith(KLONG_SESSION_FOLDER_FILTER_PREFIX)
    ? filter.slice(KLONG_SESSION_FOLDER_FILTER_PREFIX.length)
    : ''
  return sessions.filter((session) => {
    if (filter === KLONG_SESSION_FILTER_UNGROUPED) {
      if (effectiveKlongSessionFolderId(session, folders)) return false
    } else if (folderId) {
      if (effectiveKlongSessionFolderId(session, folders) !== folderId) return false
    }
    return klongSessionMatchesSearch(session, state.query ?? '')
  })
}

export function parseKlongSessionFolders(raw: string | null | undefined): KlongSessionFolder[] {
  if (!raw) return []
  try {
    return normalizeKlongSessionFolders(JSON.parse(raw))
  } catch {
    return []
  }
}

export function serializeKlongSessionFolders(raw: readonly unknown[]): string {
  return JSON.stringify(normalizeKlongSessionFolders(raw))
}

export function readKlongSessionFolders(userId: string | null | undefined): KlongSessionFolder[] {
  return parseKlongSessionFolders(readCreativeItem(KLONG_SESSION_FOLDERS_KEY, userId))
}

export function writeKlongSessionFolders(
  folders: readonly KlongSessionFolder[],
  userId: string | null | undefined,
): boolean {
  return writeCreativeItem(KLONG_SESSION_FOLDERS_KEY, serializeKlongSessionFolders(folders), userId)
}
