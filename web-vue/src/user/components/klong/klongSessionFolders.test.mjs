// Node assertions for Klong session folders + search (KL-07).
// Run from web-vue:
//   node src/user/components/klong/klongSessionFolders.test.mjs
// esbuild is already a dev dependency (used by the other *.test.mjs files).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

async function loadModule(file) {
  const bundle = await build({
    entryPoints: [path.join(here, file)],
    bundle: true,
    format: 'esm',
    platform: 'node',
    target: 'es2022',
    write: false,
    logLevel: 'silent',
  })
  const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
  return import(`data:text/javascript;base64,${code}`)
}

async function loadVirtual(source) {
  const bundle = await build({
    stdin: { contents: source, resolveDir: here, sourcefile: 'virtual.ts', loader: 'ts' },
    bundle: true,
    format: 'esm',
    platform: 'node',
    target: 'es2022',
    write: false,
    logLevel: 'silent',
  })
  const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
  return import(`data:text/javascript;base64,${code}`)
}

const foldersApi = await loadModule('klongSessionFolders.ts')
// Composable + the same Vue reactivity instance in one bundle: two bundled
// copies of Vue would not track each other's refs.
const { ref, useKlongSessionFolders } = await loadVirtual(
  [
    "export { ref } from 'vue'",
    "export { useKlongSessionFolders } from './useKlongSessionFolders.ts'",
    '',
  ].join('\n'),
)

let passed = 0
async function test(name, fn) {
  await fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function makeFolder(id, name, createdAt = 1000) {
  return { id, name, createdAt }
}

function makeSession(id, title, content = '', extra = {}) {
  return {
    id,
    title,
    messages: [{ role: 'user', content, prompt: '' }],
    updatedAt: 1,
    ...extra,
  }
}

const F1 = makeFolder('f1', '设计稿')
const F2 = makeFolder('f2', '海报')
const FOLDERS = [F1, F2]

// ------------------------------------------------------------------ constants
await test('constants: storage key is Klong-session-folder owned and bounded', () => {
  assert.equal(foldersApi.KLONG_SESSION_FOLDERS_KEY, 'qm_klong_session_folders_v1')
  assert.equal(foldersApi.KLONG_SESSION_FOLDERS_LIMIT, 50)
  assert.equal(foldersApi.KLONG_SESSION_FOLDER_NAME_MAX, 40)
  assert.equal(foldersApi.KLONG_SESSION_FILTER_ALL, 'all')
  assert.equal(foldersApi.KLONG_SESSION_FILTER_UNGROUPED, 'ungrouped')
  assert.equal(foldersApi.KLONG_SESSION_FOLDER_FILTER_PREFIX, 'folder:')
  assert.notEqual(foldersApi.KLONG_SESSION_FOLDERS_KEY, 'qm_klong_sessions_v1')
  assert.notEqual(foldersApi.KLONG_SESSION_FOLDERS_KEY, 'qm_klong_prompts_favorites_v1')
})

// -------------------------------------------------------------- normalize folders
await test('normalize folders: non-array shapes become an empty list', () => {
  for (const raw of [undefined, null, 'x', 1, {}, { folders: [] }]) {
    assert.deepEqual(foldersApi.normalizeKlongSessionFolders(raw), [])
  }
})

await test('normalize folders: junk entries, blank names and bad ids are dropped', () => {
  const raw = [null, 1, 'f', {}, { id: '', name: 'x' }, { id: 'a', name: '   ' }, { id: 'b' }, { id: '  ', name: '有名字' }]
  assert.deepEqual(foldersApi.normalizeKlongSessionFolders(raw), [])
})

await test('normalize folders: trims ids and collapses names; bad createdAt becomes 0', () => {
  const result = foldersApi.normalizeKlongSessionFolders([
    { id: '  a  ', name: '  设计   稿  ', createdAt: '123.9' },
    { id: 'b', name: '海报', createdAt: 'nope' },
    { id: 'c', name: '插画', createdAt: -5 },
  ])
  assert.deepEqual(result, [
    { id: 'a', name: '设计 稿', createdAt: 123 },
    { id: 'b', name: '海报', createdAt: 0 },
    { id: 'c', name: '插画', createdAt: 0 },
  ])
})

await test('normalize folders: dedupes by id and by case/full-width-insensitive name', () => {
  const result = foldersApi.normalizeKlongSessionFolders([
    { id: 'a', name: 'Alpha' },
    { id: 'a', name: 'Beta' },
    { id: 'b', name: ' alpha ' },
    { id: 'c', name: 'ＡＬＰＨＡ' },
    { id: 'd', name: 'Gamma' },
    { id: 'e', name: 'gamma' },
  ])
  assert.deepEqual(result.map((folder) => folder.id), ['a', 'd'])
  assert.deepEqual(result.map((folder) => folder.name), ['Alpha', 'Gamma'])
})

await test('normalize folders: names are capped at 40 chars and ids at 80', () => {
  const result = foldersApi.normalizeKlongSessionFolders([
    { id: 'x'.repeat(100), name: '长'.repeat(60), createdAt: 5 },
  ])
  assert.equal(result.length, 1)
  assert.equal(result[0].id.length, 80)
  assert.equal(result[0].name.length, 40)
})

await test('normalize folders: the list is capped at 50 in insertion order', () => {
  const raw = Array.from({ length: 60 }, (_, i) => ({ id: `f${i}`, name: `文件夹 ${i}`, createdAt: i + 1 }))
  const result = foldersApi.normalizeKlongSessionFolders(raw)
  assert.equal(result.length, 50)
  assert.equal(result[0].id, 'f0')
  assert.equal(result[49].id, 'f49')
})

// ------------------------------------------------------------- name validation
await test('name validation: blank / non-string names are rejected as empty', () => {
  for (const raw of ['', '   ', '\n\t', undefined, null, 123, {}]) {
    const check = foldersApi.validateKlongSessionFolderName(raw, FOLDERS)
    assert.equal(check.ok, false)
    assert.equal(check.issue, 'empty')
    assert.equal(check.message, '文件夹名称不能为空')
  }
})

await test('name validation: names over 40 collapsed chars are rejected', () => {
  const check = foldersApi.validateKlongSessionFolderName('长'.repeat(41), FOLDERS)
  assert.deepEqual(check, { ok: false, issue: 'too_long', message: '文件夹名称最多 40 个字' })
  assert.equal(foldersApi.validateKlongSessionFolderName('长'.repeat(40), FOLDERS).ok, true)
})

await test('name validation: trimmed / case-insensitive duplicates are rejected', () => {
  const dup = foldersApi.validateKlongSessionFolderName('  设计稿 ', FOLDERS)
  assert.equal(dup.ok, false)
  assert.equal(dup.issue, 'duplicate')
  assert.equal(dup.message, '已有同名文件夹，请换一个名称')
  const dupCase = foldersApi.validateKlongSessionFolderName('海报', FOLDERS)
  assert.equal(dupCase.ok, false)
  assert.equal(foldersApi.validateKlongSessionFolderName('design', [makeFolder('d', 'Design')]).issue, 'duplicate')
  assert.equal(foldersApi.validateKlongSessionFolderName('Ｄｅｓｉｇｎ', [makeFolder('d', 'Design')]).issue, 'duplicate')
})

await test('name validation: rename can keep its own name but not take another folder name', () => {
  assert.deepEqual(foldersApi.validateKlongSessionFolderName(' 设计稿 ', FOLDERS, 'f1'), { ok: true, name: '设计稿' })
  assert.equal(foldersApi.validateKlongSessionFolderName('海报', FOLDERS, 'f1').issue, 'duplicate')
  assert.deepEqual(foldersApi.validateKlongSessionFolderName(' 新   名字 ', FOLDERS), { ok: true, name: '新 名字' })
})

// ------------------------------------------------------------------- create
await test('create folder: appends a trimmed folder and never mutates the input', () => {
  const input = [...FOLDERS]
  const result = foldersApi.createKlongSessionFolder(input, '  新  文件夹 ', 'f3', 9000)
  assert.equal(result.ok, true)
  assert.deepEqual(result.folder, { id: 'f3', name: '新 文件夹', createdAt: 9000 })
  assert.deepEqual(result.folders.map((folder) => folder.id), ['f1', 'f2', 'f3'])
  assert.equal(result.message, '')
  assert.equal(input.length, 2)
  assert.equal('folder' in input[0], false)
})

await test('create folder: blank, duplicate and too-long names are rejected with a message', () => {
  const before = JSON.stringify(FOLDERS)
  const blank = foldersApi.createKlongSessionFolder(FOLDERS, '  ', 'f3', 1)
  assert.equal(blank.ok, false)
  assert.equal(blank.message, '文件夹名称不能为空')
  assert.deepEqual(blank.folders, FOLDERS)
  const dup = foldersApi.createKlongSessionFolder(FOLDERS, '设计稿', 'f3', 1)
  assert.equal(dup.ok, false)
  assert.equal(dup.message, '已有同名文件夹，请换一个名称')
  const long = foldersApi.createKlongSessionFolder(FOLDERS, '长'.repeat(41), 'f3', 1)
  assert.equal(long.ok, false)
  assert.equal(long.message, '文件夹名称最多 40 个字')
  assert.equal(JSON.stringify(FOLDERS), before)
})

await test('create folder: missing / colliding id and the 50-folder cap are refused', () => {
  assert.equal(foldersApi.createKlongSessionFolder(FOLDERS, '新', '', 1).ok, false)
  assert.equal(foldersApi.createKlongSessionFolder(FOLDERS, '新', 'f1', 1).ok, false)
  const full = Array.from({ length: 50 }, (_, i) => makeFolder(`f${i}`, `文件夹${i}`))
  const result = foldersApi.createKlongSessionFolder(full, '第 51 个', 'f-new', 1)
  assert.equal(result.ok, false)
  assert.equal(result.message, '最多只能创建 50 个文件夹')
  assert.equal(result.folders.length, 50)
})

// ------------------------------------------------------------------- rename
await test('rename folder: changes only the target and keeps order', () => {
  const input = FOLDERS.map((folder) => ({ ...folder }))
  const result = foldersApi.renameKlongSessionFolder(input, 'f2', '  节日  海报 ')
  assert.equal(result.ok, true)
  assert.deepEqual(result.folder, { id: 'f2', name: '节日 海报', createdAt: 1000 })
  assert.deepEqual(result.folders.map((folder) => `${folder.id}:${folder.name}`), ['f1:设计稿', 'f2:节日 海报'])
  assert.equal(input[1].name, '海报')
})

await test('rename folder: unknown folder, blank name and duplicate name are rejected', () => {
  const unknown = foldersApi.renameKlongSessionFolder(FOLDERS, 'missing', '新名字')
  assert.equal(unknown.ok, false)
  assert.equal(unknown.message, '文件夹不存在，可能已被删除')
  const blank = foldersApi.renameKlongSessionFolder(FOLDERS, 'f1', '   ')
  assert.equal(blank.ok, false)
  assert.equal(blank.message, '文件夹名称不能为空')
  const dup = foldersApi.renameKlongSessionFolder(FOLDERS, 'f1', '海报')
  assert.equal(dup.ok, false)
  assert.equal(dup.message, '已有同名文件夹，请换一个名称')
  assert.deepEqual(dup.folders, FOLDERS)
  assert.equal(foldersApi.renameKlongSessionFolder(FOLDERS, 'f1', '设计稿').ok, true)
})

// ------------------------------------------------------------- delete folder
await test('delete folder: removes only the definition; missing folder is refused', () => {
  const result = foldersApi.deleteKlongSessionFolder(FOLDERS, 'f1')
  assert.equal(result.ok, true)
  assert.deepEqual(result.folders, [F2])
  assert.deepEqual(FOLDERS.map((folder) => folder.id), ['f1', 'f2'])
  assert.equal(foldersApi.deleteKlongSessionFolder(FOLDERS, 'missing').ok, false)
})

await test('delete folder plan: clears folderId of its sessions, never drops a session', () => {
  const sessions = [
    makeSession('s1', '一', '内容', { folderId: 'f1' }),
    makeSession('s2', '二', '', { folderId: 'f2' }),
    makeSession('s3', '三', '', { folderId: 'f1' }),
    makeSession('s4', '四', ''),
    makeSession('s5', '五', '', { folderId: 'deleted-long-ago' }),
  ]
  const snapshot = JSON.parse(JSON.stringify(sessions))
  const plan = foldersApi.deleteKlongSessionFolderPlan(sessions, 'f1')
  assert.equal(plan.cleared, 2)
  assert.deepEqual(plan.sessions.map((session) => session.id), ['s1', 's2', 's3', 's4', 's5'])
  assert.equal('folderId' in plan.sessions[0], false)
  assert.equal('folderId' in plan.sessions[2], false)
  assert.equal(plan.sessions[1].folderId, 'f2')
  assert.equal('folderId' in plan.sessions[3], false)
  assert.equal(plan.sessions[4].folderId, 'deleted-long-ago')
  assert.deepEqual(sessions, snapshot)
  assert.equal(foldersApi.deleteKlongSessionFolderPlan(sessions, 'f1').cleared, 2)
  assert.equal(foldersApi.deleteKlongSessionFolderPlan(sessions, 'nope').cleared, 0)
  assert.equal(foldersApi.deleteKlongSessionFolderPlan(sessions, '').cleared, 0)
  assert.equal(foldersApi.deleteKlongSessionFolderPlan(sessions, '').sessions.length, 5)
})

// -------------------------------------------------------------------- move
await test('move session: assigns an existing folder without mutating the input', () => {
  const sessions = [makeSession('s1', '一'), makeSession('s2', '二')]
  const result = foldersApi.moveKlongSessionToFolder(sessions, 's1', 'f2', FOLDERS)
  assert.equal(result.ok, true)
  assert.equal(result.sessions[0].folderId, 'f2')
  assert.equal('folderId' in result.sessions[1], false)
  assert.equal('folderId' in sessions[0], false)
  assert.notEqual(result.sessions, sessions)
})

await test('move session: empty target removes folderId (moves to 未分组)', () => {
  const sessions = [makeSession('s1', '一', '', { folderId: 'f1' })]
  const result = foldersApi.moveKlongSessionToFolder(sessions, 's1', '', FOLDERS)
  assert.equal(result.ok, true)
  assert.equal('folderId' in result.sessions[0], false)
  assert.equal(sessions[0].folderId, 'f1')
  assert.equal(result.message, '')
})

await test('move session: unknown folder or unknown session is refused', () => {
  const sessions = [makeSession('s1', '一', '', { folderId: 'f1' })]
  const badFolder = foldersApi.moveKlongSessionToFolder(sessions, 's1', 'missing', FOLDERS)
  assert.equal(badFolder.ok, false)
  assert.equal(badFolder.message, '目标文件夹不存在，可能已被删除')
  assert.equal(badFolder.sessions[0].folderId, 'f1')
  const badSession = foldersApi.moveKlongSessionToFolder(sessions, 'nope', 'f2', FOLDERS)
  assert.equal(badSession.ok, false)
  assert.equal(badSession.message, '会话不存在，可能已被删除')
})

await test('move session: folder ids named all/ungrouped never collide with filter sentinels', () => {
  const weird = [makeFolder('all', '同名 all'), makeFolder('ungrouped', '同名 ungrouped')]
  const sessions = [makeSession('s1', '一')]
  const result = foldersApi.moveKlongSessionToFolder(sessions, 's1', 'all', weird)
  assert.equal(result.ok, true)
  assert.equal(foldersApi.klongSessionFolderFilterValue('all'), 'folder:all')
  assert.equal(foldersApi.klongSessionFolderFilterValue('ungrouped'), 'folder:ungrouped')
  assert.deepEqual(
    foldersApi.filterKlongSessions(result.sessions, { folder: 'folder:all', query: '' }, weird).map((s) => s.id),
    ['s1'],
  )
  assert.deepEqual(foldersApi.filterKlongSessions(result.sessions, { folder: 'all', query: '' }, weird).length, 1)
})

await test('effective folder: only a currently existing folder id counts', () => {
  assert.equal(foldersApi.effectiveKlongSessionFolderId({ folderId: 'f1' }, FOLDERS), 'f1')
  assert.equal(foldersApi.effectiveKlongSessionFolderId({ folderId: '  f2 ' }, FOLDERS), 'f2')
  assert.equal(foldersApi.effectiveKlongSessionFolderId({ folderId: 'gone' }, FOLDERS), '')
  assert.equal(foldersApi.effectiveKlongSessionFolderId({}, FOLDERS), '')
  assert.equal(foldersApi.effectiveKlongSessionFolderId(null, FOLDERS), '')
  assert.equal(foldersApi.effectiveKlongSessionFolderId({ folderId: 42 }, FOLDERS), '')
})

// ------------------------------------------------------------------- counts
await test('counts: all / ungrouped / per-folder, unknown folder counted as ungrouped', () => {
  const sessions = [
    makeSession('s1', '一', '', { folderId: 'f1' }),
    makeSession('s2', '二', '', { folderId: 'f1' }),
    makeSession('s3', '三', '', { folderId: 'f2' }),
    makeSession('s4', '四', ''),
    makeSession('s5', '五', '', { folderId: 'ghost' }),
  ]
  const counts = foldersApi.klongSessionFolderCounts(sessions, FOLDERS)
  assert.equal(counts.all, 5)
  assert.equal(counts.ungrouped, 2)
  assert.deepEqual(counts.byFolder, { f1: 2, f2: 1 })
  assert.equal(counts.ungrouped + Object.values(counts.byFolder).reduce((a, b) => a + b, 0), counts.all)
})

await test('counts: empty inputs and a folder with zero sessions still produce numbers', () => {
  assert.deepEqual(foldersApi.klongSessionFolderCounts([], []), { all: 0, ungrouped: 0, byFolder: {} })
  const counts = foldersApi.klongSessionFolderCounts([], FOLDERS)
  assert.deepEqual(counts, { all: 0, ungrouped: 0, byFolder: { f1: 0, f2: 0 } })
})

await test('filter options: 全部 / 未分组 / folders in order with counts and namespaced values', () => {
  const sessions = [
    makeSession('s1', '一', '', { folderId: 'f1' }),
    makeSession('s2', '二', ''),
  ]
  assert.deepEqual(foldersApi.klongSessionFolderFilterOptions(sessions, FOLDERS), [
    { value: 'all', label: '全部', count: 2, kind: 'all' },
    { value: 'ungrouped', label: '未分组', count: 1, kind: 'ungrouped' },
    { value: 'folder:f1', label: '设计稿', count: 1, kind: 'folder' },
    { value: 'folder:f2', label: '海报', count: 0, kind: 'folder' },
  ])
  assert.deepEqual(
    foldersApi.klongSessionFolderFilterOptions([], []).map((option) => option.value),
    ['all', 'ungrouped'],
  )
})

await test('filter normalization: unknown folders fall back to 全部, valid values survive', () => {
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('all', FOLDERS), 'all')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('ungrouped', FOLDERS), 'ungrouped')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('folder:f1', FOLDERS), 'folder:f1')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('folder:missing', FOLDERS), 'all')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('folder:', FOLDERS), 'all')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter(undefined, FOLDERS), 'all')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter(7, FOLDERS), 'all')
  assert.equal(foldersApi.normalizeKlongSessionFolderFilter('f1', FOLDERS), 'all')
})

await test('active folder: resolves only folder filters', () => {
  assert.equal(foldersApi.activeKlongSessionFolder('folder:f2', FOLDERS).name, '海报')
  assert.equal(foldersApi.activeKlongSessionFolder('all', FOLDERS), null)
  assert.equal(foldersApi.activeKlongSessionFolder('ungrouped', FOLDERS), null)
  assert.equal(foldersApi.activeKlongSessionFolder('folder:missing', FOLDERS), null)
})

// -------------------------------------------------------------------- search
await test('search: empty / whitespace query matches every session', () => {
  const sessions = [makeSession('s1', '一'), makeSession('s2', '二')]
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '' }, []).map((s) => s.id), ['s1', 's2'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '   \n' }, []).map((s) => s.id), ['s1', 's2'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, {}, []).map((s) => s.id), ['s1', 's2'])
})

await test('search: matches title and message content, case- and width-insensitively', () => {
  const sessions = [
    makeSession('s1', 'Neon Cat', '雨夜霓虹'),
    makeSession('s2', '海报', 'ＡＢＣ 配色'),
    makeSession('s3', '无关', '没有目标词'),
  ]
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: 'neon' }).map((s) => s.id), ['s1'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '  CAT ' }).map((s) => s.id), ['s1'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '霓虹' }).map((s) => s.id), ['s1'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: 'abc' }).map((s) => s.id), ['s2'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '不存在' }), [])
})

await test('search: matches the assistant prompt too, but not other fields', () => {
  const sessions = [
    {
      id: 's1',
      title: '标题',
      messages: [{ content: '普通回答', prompt: 'cinematic rim light' }],
      folderId: 'f1',
    },
  ]
  assert.equal(foldersApi.klongSessionMatchesSearch(sessions[0], 'CINEMATIC'), true)
  assert.equal(foldersApi.klongSessionMatchesSearch({ title: 'x', messages: [{ content: 'y' }] }, 'rim light'), false)
})

await test('search: every space-separated token must match (across title and content)', () => {
  const sessions = [
    makeSession('s1', '霓虹 雨夜', '街道上的橘猫'),
    makeSession('s2', '霓虹', '只有标题词'),
    makeSession('s3', '海边', '雨夜灯塔'),
  ]
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '霓虹 街道' }).map((s) => s.id), ['s1'])
  assert.deepEqual(foldersApi.filterKlongSessions(sessions, { query: '霓虹 灯塔' }), [])
})

await test('search: folder filter and query are ANDed', () => {
  const sessions = [
    makeSession('s1', '猫 设计', '雨夜', { folderId: 'f1' }),
    makeSession('s2', '猫 海报', '晴空', { folderId: 'f2' }),
    makeSession('s3', '猫 未分组', '', {}),
    makeSession('s4', '狗', '雨夜', { folderId: 'f1' }),
    makeSession('s5', '猫 幽灵', '雨夜', { folderId: 'ghost' }),
  ]
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'folder:f1', query: '雨夜' }, FOLDERS).map((s) => s.id),
    ['s1', 's4'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'folder:f1', query: '猫' }, FOLDERS).map((s) => s.id),
    ['s1'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'ungrouped', query: '雨夜' }, FOLDERS).map((s) => s.id),
    ['s5'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'ungrouped', query: '猫' }, FOLDERS).map((s) => s.id),
    ['s3', 's5'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'all', query: '猫' }, FOLDERS).map((s) => s.id),
    ['s1', 's2', 's3', 's5'],
  )
})

await test('filter: unknown folder filter behaves like 全部; folder alone filters correctly', () => {
  const sessions = [
    makeSession('s1', '一', '', { folderId: 'f1' }),
    makeSession('s2', '二', ''),
  ]
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'folder:missing' }, FOLDERS).map((s) => s.id),
    ['s1', 's2'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'folder:f1' }, FOLDERS).map((s) => s.id),
    ['s1'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'ungrouped' }, FOLDERS).map((s) => s.id),
    ['s2'],
  )
  assert.deepEqual(
    foldersApi.filterKlongSessions(sessions, { folder: 'folder:f2' }, FOLDERS),
    [],
  )
})

await test('search: defensive against missing message arrays / malformed messages', () => {
  assert.equal(foldersApi.klongSessionMatchesSearch({ title: '有标题' }, '标题'), true)
  assert.equal(foldersApi.klongSessionMatchesSearch({ title: '有标题', messages: null }, '标题'), true)
  assert.equal(foldersApi.klongSessionMatchesSearch({ title: 'x', messages: [null, 1, { content: null }] }, 'x'), true)
  assert.equal(foldersApi.klongSessionMatchesSearch(null, 'x'), false)
})

// ------------------------------------------------------------- localStorage
function installStorage() {
  const map = new Map()
  const storage = {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)) },
    removeItem: (key) => { map.delete(key) },
    clear: () => map.clear(),
    key: (index) => [...map.keys()][index] ?? null,
    get length() { return map.size },
  }
  globalThis.localStorage = storage
  return map
}

await test('storage: folders are scoped to the signed-in uid under their own key', () => {
  const map = installStorage()
  assert.equal(foldersApi.writeKlongSessionFolders([F1, F2], 'u1'), true)
  assert.equal(map.has('qm_klong_session_folders_v1@u1'), true)
  assert.equal(map.has('qm_klong_session_folders_v1'), false)
  assert.equal(map.has('qm_klong_sessions_v1@u1'), false)
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1'), [
    { id: 'f1', name: '设计稿', createdAt: 1000 },
    { id: 'f2', name: '海报', createdAt: 1000 },
  ])
  assert.deepEqual(foldersApi.readKlongSessionFolders('u2'), [])
  assert.equal(foldersApi.writeKlongSessionFolders([makeFolder('x', '另一个账号')], 'u2'), true)
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1').map((f) => f.id), ['f1', 'f2'])
  assert.deepEqual(foldersApi.readKlongSessionFolders('u2').map((f) => f.id), ['x'])
  assert.equal(foldersApi.writeKlongSessionFolders([makeFolder('y', '带@的账号')], 'a@b'), true)
  assert.equal(map.has('qm_klong_session_folders_v1@a%40b'), true)
  assert.deepEqual(foldersApi.readKlongSessionFolders('a@b').map((f) => f.id), ['y'])
})

await test('storage: empty uid never reads or writes a shared bucket', () => {
  const map = installStorage()
  assert.equal(foldersApi.writeKlongSessionFolders([F1], ''), false)
  assert.equal(foldersApi.writeKlongSessionFolders([F1], null), false)
  assert.equal(foldersApi.writeKlongSessionFolders([F1], undefined), false)
  assert.deepEqual(foldersApi.readKlongSessionFolders(''), [])
  assert.deepEqual(foldersApi.readKlongSessionFolders(null), [])
  assert.equal(map.size, 0)
})

await test('storage: bad JSON / wrong shapes read as empty; writes are normalized', () => {
  const map = installStorage()
  map.set('qm_klong_session_folders_v1@u1', '{not json')
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1'), [])
  map.set('qm_klong_session_folders_v1@u1', '{"folders":[]}')
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1'), [])
  assert.equal(foldersApi.writeKlongSessionFolders([
    { id: ' a ', name: '  Alpha  ', createdAt: 1 },
    null,
    { id: 'a', name: '重复 id' },
    { id: 'b', name: 'alpha' },
  ], 'u1'), true)
  assert.deepEqual(JSON.parse(map.get('qm_klong_session_folders_v1@u1')), [
    { id: 'a', name: 'Alpha', createdAt: 1 },
  ])
  assert.equal(foldersApi.serializeKlongSessionFolders([{ id: 'c', name: '  海报 ' }]), '[{"id":"c","name":"海报","createdAt":0}]')
})

await test('storage: unavailable localStorage reads empty and writes return false', () => {
  globalThis.localStorage = {
    getItem() { throw new Error('denied') },
    setItem() { throw new Error('denied') },
    removeItem() { throw new Error('denied') },
    clear() { throw new Error('denied') },
    key() { return null },
    length: 0,
  }
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1'), [])
  assert.equal(foldersApi.writeKlongSessionFolders([F1], 'u1'), false)
})

// --------------------------------------------- composable: account switching
await test('composable: loads the uid bucket and reloads on account switch', () => {
  installStorage()
  foldersApi.writeKlongSessionFolders([F1], 'u1')
  foldersApi.writeKlongSessionFolders([F2], 'u2')
  const uid = ref('u1')
  const state = useKlongSessionFolders(() => uid.value)
  assert.deepEqual(state.folders.value.map((folder) => folder.id), ['f1'])
  assert.equal(state.writeFailed.value, false)

  uid.value = 'u2'
  assert.deepEqual(state.folders.value.map((folder) => folder.id), ['f2'])
  uid.value = 'u1'
  assert.deepEqual(state.folders.value.map((folder) => folder.id), ['f1'])
  uid.value = null
  assert.deepEqual(state.folders.value, [])
})

await test('composable: persist writes only the current uid bucket and reports failure', () => {
  installStorage()
  foldersApi.writeKlongSessionFolders([F1], 'u1')
  foldersApi.writeKlongSessionFolders([F2], 'u2')
  const uid = ref('u1')
  const state = useKlongSessionFolders(() => uid.value)
  state.folders.value = [...state.folders.value, makeFolder('f3', '新的')]
  assert.equal(state.persist(), true)
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1').map((f) => f.id), ['f1', 'f3'])
  assert.deepEqual(foldersApi.readKlongSessionFolders('u2').map((f) => f.id), ['f2'])

  globalThis.localStorage = {
    getItem() { throw new Error('denied') },
    setItem() { throw new Error('denied') },
    removeItem() { throw new Error('denied') },
    clear() { throw new Error('denied') },
    key() { return null },
    length: 0,
  }
  state.folders.value = [...state.folders.value, makeFolder('f4', '只存在内存')]
  assert.equal(state.persist(), false)
  assert.equal(state.writeFailed.value, true)
  assert.deepEqual(state.folders.value.map((f) => f.id), ['f1', 'f3', 'f4'])
})

console.log(`\n${passed} Klong session folder/search assertions passed`)
