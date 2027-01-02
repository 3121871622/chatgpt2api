// SFC compile + static wiring contract for the Klong session folders/search UI.
// Run from web-vue:
//   node src/user/components/klong/klongSessionFoldersSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewPath = path.resolve(here, '../../views/KlongView.vue')
const modulePath = path.join(here, 'klongSessionFolders.ts')
const composablePath = path.join(here, 'useKlongSessionFolders.ts')

// ---------------------------------------------------------- SFC compilation
const source = await readFile(viewPath, 'utf8')
const { descriptor, errors } = parse(source, { filename: viewPath })
assert.equal(errors.length, 0, `KlongView.vue parse errors:\n${errors.map(String).join('\n')}`)
assert.ok(descriptor.template, 'KlongView.vue has a template')

const id = 'klong-session-folders-test'
const script = compileScript(descriptor, { id })
assert.ok(script.content.length > 0, 'KlongView.vue script compiles')
assert.ok(script.bindings, 'compileScript returns template bindings')

const template = compileTemplate({
  source: descriptor.template.content,
  filename: viewPath,
  id,
  compilerOptions: { bindingMetadata: script.bindings },
})
assert.equal(template.errors.length, 0, `KlongView.vue template errors:\n${template.errors.map(String).join('\n')}`)

for (const style of descriptor.styles) {
  const result = compileStyle({ source: style.content, filename: viewPath, id, scoped: style.scoped })
  assert.equal(result.errors.length, 0, `KlongView.vue style errors:\n${result.errors.map(String).join('\n')}`)
}
console.log(`PASS KlongView.vue SFC compile (script + template + ${descriptor.styles.length} style block(s))`)

const view = source
const module = await readFile(modulePath, 'utf8')
const composable = await readFile(composablePath, 'utf8')
const storageModule = await readFile(path.resolve(here, '../../creativeStorage.ts'), 'utf8')

// ------------------------------------------------- pure module stays pure/scoped
assert.ok(module.includes("import { KLONG_SESSION_FOLDERS_KEY, readCreativeItem, writeCreativeItem } from '../../creativeStorage'"), 'folders take the Klong-session-folder storage key from creativeStorage')
assert.ok(module.includes('export { KLONG_SESSION_FOLDERS_KEY }'), 'the folder module keeps exporting the key constant')
assert.ok(storageModule.includes("export const KLONG_SESSION_FOLDERS_KEY = 'qm_klong_session_folders_v1'"), 'creativeStorage owns the Klong-session-folder key literal')
assert.ok(storageModule.includes('  KLONG_SESSION_FOLDERS_KEY,'), 'the folder key is registered for the logout purge')
assert.ok(module.includes('readCreativeItem') && module.includes('writeCreativeItem'), 'folders reuse the owner-scoped creativeStorage helpers')
assert.ok(module.includes('KLONG_SESSION_FOLDERS_LIMIT = 50'), 'folder list cap is 50')
assert.ok(module.includes('KLONG_SESSION_FOLDER_NAME_MAX = 40'), 'folder name cap is documented')
assert.ok(composable.includes("flush: 'sync'"), 'an account switch reloads the folder bucket synchronously')
assert.ok(composable.includes('watch(() => String(userId() ?? \'\')'), 'folders reload when the signed-in uid changes')
assert.ok(composable.includes('writeKlongSessionFolders(folders.value, userId())'), 'persistence writes against the current uid')
assert.ok(composable.includes('writeFailed.value = !persisted'), 'a localStorage write failure is surfaced to the view')

// --------------------------------------------------------------- view imports
assert.ok(view.includes("from '../components/klong/klongSessionFolders'"), 'KlongView imports the pure folder/search module')
assert.ok(view.includes("from '../components/klong/useKlongSessionFolders'"), 'KlongView imports the reactive folder state')
for (const symbol of [
  'KLONG_SESSION_FILTER_ALL',
  'activeKlongSessionFolder',
  'createKlongSessionFolder',
  'deleteKlongSessionFolder',
  'deleteKlongSessionFolderPlan',
  'effectiveKlongSessionFolderId',
  'filterKlongSessions',
  'klongSessionFolderFilterOptions',
  'klongSessionFolderFilterValue',
  'moveKlongSessionToFolder',
  'normalizeKlongSessionFolderFilter',
  'normalizeKlongSessionFolderId',
  'renameKlongSessionFolder',
]) {
  assert.ok(view.includes(`  ${symbol},`), `${symbol} is imported and used`)
}
assert.ok(view.includes('useKlongSessionFolders(() => auth.user?.id)'), 'folders are owned by the signed-in auth uid')
assert.ok(view.includes('folderId?: string'), 'KlongSession carries an optional folderId')
assert.ok(view.includes('normalizeKlongSessionFolderId(item.folderId)'), 'stored/remote sessions normalize folderId')
assert.ok(view.includes('...(folderId ? { folderId } : {})'), 'normalization keeps a valid folderId')
assert.ok(view.includes('...(folder ? { folderId: folder.id } : {})'), 'saving inside a folder files the new session there')
assert.ok(view.includes('filterKlongSessions(sessions.value, {'), 'filtering goes through the pure AND predicate')
assert.ok(view.includes('klongSessionFolderFilterOptions(sessions.value, sessionFolders.value)'), 'folder counts come from the pure helper')
assert.ok(view.includes('activeKlongSessionFolder(sessionFolderFilterResolved.value, sessionFolders.value)'), 'active folder comes from the pure helper')
assert.ok(view.includes('normalizeKlongSessionFolderFilter(sessionFolderFilter.value, sessionFolders.value)'), 'a stale folder filter falls back safely')
assert.ok(view.includes('sessionFolderFilter.value = KLONG_SESSION_FILTER_ALL'), 'account switch resets the folder filter')

// ----------------------------------------------------------- template wiring
assert.ok(view.includes('v-model="sessionQuery"'), 'the session search box is wired')
assert.ok(view.includes('type="search"'), 'search uses a native search input')
assert.ok(view.includes('aria-label="搜索历史会话"'), 'the search input has an accessible name')
assert.ok(view.includes('placeholder="搜索标题或对话内容"'), 'the search placeholder states the searched fields')
assert.ok(view.includes('role="group" aria-label="按文件夹筛选历史会话"'), 'folder chips are a labelled group')
assert.ok(view.includes(':aria-pressed="sessionFolderFilterResolved === option.value"'), 'folder chips expose aria-pressed')
assert.ok(view.includes('v-for="option in sessionFolderOptions"'), 'filter chips render 全部 / 未分组 / each folder')
assert.ok(view.includes('{{ option.label }}') && view.includes('{{ option.count }}'), 'chips show the folder name and count')
assert.ok(view.includes('@click="createFolder"'), '新建文件夹 is wired')
assert.ok(view.includes('@click="renameFolder(activeSessionFolder.id)"'), '重命名 is wired to the active folder')
assert.ok(view.includes('@click="deleteFolder(activeSessionFolder.id)"'), '删除文件夹 is wired to the active folder')
assert.ok(view.includes('v-else-if="activeSessionFolder"'), 'rename/delete only show for an active folder')
assert.ok(view.includes('v-if="!sessionFolders.length"'), 'no-folder empty state exists')
assert.ok(view.includes('还没有文件夹'), 'no-folder empty state explains how to create one')
assert.ok(view.includes(':value="sessionFolderValue(item)"'), 'each session select reflects its current folder')
assert.ok(view.includes('@change="moveSessionFolder(item.id, $event)"'), 'each session select moves the session')
assert.ok(view.includes('v-for="folder in sessionFolders" :key="folder.id" :value="folder.id"'), 'the select lists every folder')
assert.ok(view.includes('<option value="">未分组</option>'), 'the select can move a session back to 未分组')
assert.ok(view.includes('v-for="item in filteredSessions" :key="item.id"'), 'the list renders only filtered sessions')
assert.ok(view.includes('@click="loadSession(item)"'), 'loadSession is still wired')
assert.ok(view.includes('@click="deleteSession(item.id)"'), 'deleteSession is still wired')
assert.ok(view.includes('命中 {{ filteredSessions.length }} / {{ sessions.length }} 条'), 'the hit count is shown')
assert.ok(view.includes('role="status" aria-live="polite"'), 'the hit count is announced politely')
assert.ok(view.includes('@click="clearSessionFilters"'), 'filters can be cleared')
assert.ok(view.includes("sessionQuery.trim() || sessionFolderFilterResolved !== 'all'"), 'clear only shows while a filter is active')
assert.ok(view.includes('v-if="!filteredSessions.length"'), 'a no-match empty state exists')
assert.ok(view.includes('没有匹配的历史会话'), 'no-match empty state explains the search')
assert.ok(view.includes('这个筛选下还没有会话'), 'empty folder filter state exists')
assert.ok(view.includes('v-if="sessionFolderMessage" class="up-klong__err" role="alert"'), 'folder name errors are shown as an alert')
assert.ok(view.includes('v-if="sessionFoldersWriteFailed"'), 'a localStorage failure hint is shown')
assert.ok(view.includes('本地存储不可用：文件夹只在本次打开期间有效'), 'the degraded-storage hint is honest about persistence')

const templateSection = descriptor.template.content
assert.ok(templateSection.includes('class="up-input up-klong__sessionmove"'), 'the move select has its own style hook')
assert.ok(templateSection.includes('class="up-klong__folderchip"'), 'folder chips have a style hook')
assert.ok(templateSection.includes('class="up-klong__folderchipcount"'), 'folder chip counts have a style hook')
assert.ok(view.includes('.up-klong__folderchip.is-active'), 'the active folder chip is visually distinct')
assert.ok(view.includes('.up-klong__sessionrow { display: flex; align-items: center; flex-wrap: wrap;'), 'session rows wrap for narrow screens')
assert.ok(view.includes('.up-klong__sessiontools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }'), 'the search/new-folder toolbar wraps')
assert.ok(view.includes('.up-klong__folderchips { display: flex; flex-wrap: wrap; gap: 5px; }'), 'folder chips wrap on mobile')

// ----------------------------------------------------- view logic functions
for (const fn of [
  'function sessionFolderValue(item: { folderId?: unknown } | null | undefined): string',
  'function clearSessionFilters(): void',
  'function createFolder(): void',
  'function renameFolder(folderId: string): void',
  'function deleteFolder(folderId: string): void',
  'function moveSessionFolder(sessionId: string, event: Event): void',
]) {
  assert.ok(view.includes(fn), `${fn} exists`)
}
assert.ok(view.includes("window.prompt('新建文件夹名称')"), 'new folder asks for a name via prompt')
assert.ok(view.includes("window.prompt('重命名文件夹', folder.name)"), 'rename prompts with the current name')
assert.ok(view.includes('不会被删除'), 'delete-folder confirm promises sessions are kept')
assert.ok(view.includes('deleteKlongSessionFolderPlan(sessions.value, folderId)'), 'delete folder clears session folderIds via the pure plan')
assert.ok(view.includes('sessions.value = plan.sessions'), 'the plan is applied to sessions')
assert.ok(view.includes('if (plan.cleared) {'), 'sessions are only persisted when a folder was cleared')
assert.ok(view.includes('persistSessionFolders()'), 'folder changes are persisted to the uid bucket')
assert.ok(view.includes('const result = moveKlongSessionToFolder(sessions.value, sessionId, select.value, sessionFolders.value)'), 'session move goes through the pure helper')
assert.ok(view.includes('sessions.value = result.sessions'), 'the moved session list is applied')
assert.ok(view.includes('persistSessions()'), 'session moves/deletes still persist the session list and schedule cloud sync')
assert.ok(view.includes('sessionFolderFilter.value = KLONG_SESSION_FILTER_ALL'), 'deleting the active folder clears the filter')
assert.ok(view.includes('sessionFolderMessage.value = result.message'), 'rejected names surface their message')

// ------------------------------------------------ existing session features kept
assert.ok(view.includes("namespace: 'klong_chat'"), 'klong_chat cloud channel is untouched')
assert.ok(view.includes("namespace: 'klong_sessions'"), 'klong_sessions cloud channel is untouched')
assert.equal((view.match(/namespace: 'klong_/g) || []).length, 2, 'no extra cloud namespace was added')
assert.equal((view.match(/shouldSeed: \(value\) => value\.length > 0/g) || []).length, 2, 'both cloud channels still seed like before')
assert.ok(view.includes('normalize: normalizeKlongSessions,'), 'the sessions cloud channel still uses the same normalizer')
assert.ok(view.includes('readState: () => sessions.value.slice(0, 20)'), 'the sessions cloud channel still reads the same bounded list')
assert.ok(view.includes('writeLocal: (value) => { writeCreativeItem(SESSIONS_KEY, JSON.stringify(value.slice(0, 20)), auth.user?.id) },'), 'the sessions cloud channel still writes the uid bucket')
assert.ok(view.includes('function persistSessions(): void'), 'persistSessions still exists')
assert.ok(view.includes('function restoreSessions(): void'), 'restoreSessions still exists')
assert.ok(view.includes('function saveSession(): void'), 'saveSession still exists')
assert.ok(view.includes('function loadSession(item: KlongSession): void'), 'loadSession still exists')
assert.ok(view.includes('function deleteSession(sessionId: string): void'), 'deleteSession still exists')
assert.ok(view.includes('function exportChat(): void'), 'exportChat still exists')
assert.ok(view.includes('async function importChat(event: Event): Promise<void>'), 'importChat still exists')
assert.ok(view.includes('klongCloud.schedule()'), 'session persistence still schedules cloud sync')
assert.ok(view.includes('void klongCloud.start()'), 'KlongView still starts the cloud sync')
assert.ok(view.includes('sessions.value = sessions.value.filter((item) => item.id !== sessionId)'), 'deleteSession still removes exactly one session')
assert.ok(/sessions\.value = \[\{\r?\n\s+id: id\(\), title,/.test(view), 'saveSession still prepends the saved session')
assert.ok(view.includes('.slice(0, 20)'), 'the 20-session cap is untouched')
assert.ok(view.includes('loadSession(item)'), 'load session action still present')

// ---------------------------- Klong prompt/mask/generation features are intact
assert.ok(view.includes('<KlongMaskEditor'), 'KlongMaskEditor is still rendered')
assert.ok(view.includes(':open="maskEditorOpen"'), 'KlongMaskEditor open state is intact')
assert.ok(view.includes('const maskEditorOpen = ref(false)'), 'mask editor state is intact')
assert.ok(view.includes('supportsMask'), 'mask model capability gating is intact')
assert.ok(view.includes('async function generate(message: KlongMessage): Promise<void>'), 'explicit message generation still exists')
assert.ok(view.includes('message.generation?.taskId'), 'generation task ids are still rendered')
assert.ok(view.includes('generation.status'), 'generation status rendering is intact')
assert.ok(view.includes('taskId: string'), 'the KlongGeneration task id type is intact')

console.log('PASS folder chips, search box, hit count, empty states and aria wiring are present')
console.log('PASS folder CRUD/move persist through pure helpers; delete clears folderId without dropping sessions')
console.log('PASS existing load/save/delete/export/import + cloud channels + mask/generation hooks are intact')
console.log('\nKlong session folder/search SFC contract checks passed')
