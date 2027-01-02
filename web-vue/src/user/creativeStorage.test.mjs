// Node runtime assertions for creativeStorage scoping, the logout purge and
// the "every creative key is registered" guard (QA257 P2-3).
// Run from web-vue:
//   node src/user/creativeStorage.test.mjs
// esbuild is already a dev dependency (used by the other *.test.mjs files).
import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = path.dirname(fileURLToPath(import.meta.url))
const srcRoot = path.resolve(here, '..')

async function loadModule(file) {
  const bundle = await build({
    entryPoints: [file],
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

const storageApi = await loadModule(path.join(here, 'creativeStorage.ts'))
const foldersApi = await loadModule(path.join(here, 'components/klong/klongSessionFolders.ts'))

let passed = 0
async function test(name, fn) {
  await fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function installStorage() {
  const map = new Map()
  const removed = []
  globalThis.localStorage = {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)) },
    removeItem: (key) => { removed.push(key); map.delete(key) },
    clear: () => map.clear(),
    key: (index) => [...map.keys()][index] ?? null,
    get length() { return map.size },
  }
  return { map, removed }
}

const KEYS = [...storageApi.LEGACY_CREATIVE_STORAGE_KEYS]

// ------------------------------------------------------------- registration
await test('registry: Klong session folders are registered and re-exported without a cycle', async () => {
  assert.equal(storageApi.KLONG_SESSION_FOLDERS_KEY, 'qm_klong_session_folders_v1')
  assert.equal(foldersApi.KLONG_SESSION_FOLDERS_KEY, 'qm_klong_session_folders_v1')
  assert.ok(KEYS.includes('qm_klong_session_folders_v1'), 'folder key is in the purge registry')
  assert.equal(new Set(KEYS).size, KEYS.length, 'registry has no duplicate keys')
  for (const key of KEYS) assert.match(key, /^qm_[a-z0-9_]+_v\d+$/, `${key} is a creative base key`)

  const creativeSource = await readFile(path.join(here, 'creativeStorage.ts'), 'utf8')
  assert.equal(/^\s*import\s/m.test(creativeSource), false, 'creativeStorage stays dependency-free (no import cycle)')
  assert.equal(creativeSource.includes('klongSessionFolders'), false, 'creativeStorage never imports the Klong folder module')
  const foldersSource = await readFile(path.join(here, 'components/klong/klongSessionFolders.ts'), 'utf8')
  assert.ok(
    foldersSource.includes("import { KLONG_SESSION_FOLDERS_KEY, readCreativeItem, writeCreativeItem } from '../../creativeStorage'"),
    'Klong folders take the base key from creativeStorage (one owner, no cycle)',
  )
})

// ---------------------------------------------------------- logout purge
await test('purge(user): removes every registered bucket of the current uid only (folders included)', async () => {
  const { map, removed } = installStorage()
  for (const key of KEYS) {
    storageApi.writeCreativeItem(key, JSON.stringify({ uid: 'u1', key }), 'u1')
    storageApi.writeCreativeItem(key, JSON.stringify({ uid: 'u2', key }), 'u2')
    storageApi.writeCreativeItem(key, JSON.stringify({ uid: 'a@b', key }), 'a@b')
  }
  // Real folder payloads for three accounts (written through the Klong API).
  foldersApi.writeKlongSessionFolders([{ id: 'f1', name: '旅行', createdAt: 1 }], 'u1')
  foldersApi.writeKlongSessionFolders([{ id: 'f2', name: '海报', createdAt: 2 }], 'u2')
  foldersApi.writeKlongSessionFolders([{ id: 'f3', name: '带@的账号', createdAt: 3 }], 'a@b')
  // Unrelated storage that the purge must never touch.
  map.set('qm_user_theme', 'dark')
  map.set('qm_some_other_tool@u1', 'keep-me')
  map.set('qm_genbox_library_v1', 'legacy-shared-copy')
  map.set('qm_klong_session_folders_v1', 'legacy-shared-folders')

  const before = [...map.keys()]
  storageApi.purgeCreativeStorageForUser('u1')

  for (const key of KEYS) {
    assert.equal(map.has(`${key}@u1`), false, `${key}@u1 is purged`)
    assert.equal(map.has(`${key}@u2`), true, `${key}@u2 is kept`)
    assert.equal(map.has(`${key}@a%40b`), true, `${key}@a%40b is kept`)
  }
  assert.equal(map.has('qm_klong_session_folders_v1@u1'), false, 'the Klong folder bucket of the signing-out uid is gone')
  assert.deepEqual(foldersApi.readKlongSessionFolders('u1'), [])
  assert.deepEqual(foldersApi.readKlongSessionFolders('u2'), [{ id: 'f2', name: '海报', createdAt: 2 }])
  assert.deepEqual(foldersApi.readKlongSessionFolders('a@b'), [{ id: 'f3', name: '带@的账号', createdAt: 3 }])

  assert.equal(map.get('qm_user_theme'), 'dark')
  assert.equal(map.get('qm_some_other_tool@u1'), 'keep-me')
  assert.equal(map.get('qm_genbox_library_v1'), 'legacy-shared-copy', 'per-user purge never removes shared/legacy keys')
  assert.equal(map.get('qm_klong_session_folders_v1'), 'legacy-shared-folders', 'per-user purge never removes the unscoped folder key')

  const expectedRemoved = KEYS.map((key) => `${key}@u1`).sort()
  assert.deepEqual([...removed].sort(), expectedRemoved, 'only the registered @u1 buckets were removed')
  const actuallyGone = before.filter((key) => !map.has(key)).sort()
  assert.deepEqual(actuallyGone, expectedRemoved, 'no other key disappeared from the map')
})

await test('purge(uid with @): removes only the encoded uid bucket', async () => {
  const { map } = installStorage()
  foldersApi.writeKlongSessionFolders([{ id: 'fa', name: 'A' }], 'a@b')
  foldersApi.writeKlongSessionFolders([{ id: 'fc', name: 'C' }], 'a%40b')
  storageApi.writeCreativeItem('qm_klong_sessions_v1', '[]', 'a@b')
  storageApi.writeCreativeItem('qm_klong_sessions_v1', '[]', 'a%40b')
  storageApi.purgeCreativeStorageForUser('a@b')
  assert.equal(map.has('qm_klong_session_folders_v1@a%40b'), false, 'the encoded a@b folder bucket is purged')
  assert.deepEqual(foldersApi.readKlongSessionFolders('a@b'), [])
  // The literal "a%40b" uid encodes to a%2540b, so it is a different account.
  assert.equal(map.has('qm_klong_session_folders_v1@a%2540b'), true)
  assert.deepEqual(foldersApi.readKlongSessionFolders('a%40b').map((f) => f.id), ['fc'])
})

await test('purge(empty uid): never touches a shared bucket', async () => {
  const { map, removed } = installStorage()
  foldersApi.writeKlongSessionFolders([{ id: 'f1', name: '旅行' }], 'u1')
  storageApi.purgeCreativeStorageForUser('')
  storageApi.purgeCreativeStorageForUser('   ')
  storageApi.purgeCreativeStorageForUser(null)
  storageApi.purgeCreativeStorageForUser(undefined)
  assert.equal(map.has('qm_klong_session_folders_v1@u1'), true)
  assert.equal(map.has('qm_klong_session_folders_v1'), false)
  assert.deepEqual(removed, [])
})

await test('purge: storage failures never throw out of logout', async () => {
  globalThis.localStorage = {
    getItem() { throw new Error('denied') },
    setItem() { throw new Error('denied') },
    removeItem() { throw new Error('denied') },
    clear() { throw new Error('denied') },
    key() { return null },
    length: 0,
  }
  assert.doesNotThrow(() => storageApi.purgeCreativeStorageForUser('u1'))
  assert.doesNotThrow(() => storageApi.purgeLegacyCreativeStorage())
})

await test('legacy boot purge: removes shared base keys but keeps per-user buckets', async () => {
  const { map } = installStorage()
  for (const key of KEYS) {
    map.set(key, 'legacy-shared')
    map.set(`${key}@u1`, 'scoped')
  }
  map.set('qm_user_theme', 'dark')
  storageApi.purgeLegacyCreativeStorage()
  for (const key of KEYS) {
    assert.equal(map.has(key), false, `${key} shared key is removed`)
    assert.equal(map.has(`${key}@u1`), true, `${key}@u1 stays for its owner`)
  }
  assert.equal(map.get('qm_user_theme'), 'dark')
})

// ------------------------------------------------------------- auth wiring
await test('logout: auth.clearSession purges the signing-out uid through creativeStorage', async () => {
  const authSource = await readFile(path.join(here, 'stores/auth.ts'), 'utf8')
  assert.ok(
    authSource.includes("import { purgeCreativeStorageForUser } from '../creativeStorage'"),
    'auth store imports the purge entry point',
  )
  const start = authSource.indexOf('function clearSession(): void {')
  assert.ok(start > 0, 'clearSession exists')
  const body = authSource.slice(start, authSource.indexOf('\n  }', start))
  assert.ok(
    body.includes('if (user.value?.id) purgeCreativeStorageForUser(user.value.id)'),
    'clearSession purges the current uid before dropping the user',
  )
})

// ------------------------------------------------ coverage guard (new keys)
await test('coverage guard: every qm_*_vN key literal in src is registered for purge', async () => {
  async function walk(dir, out = []) {
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) await walk(full, out)
      else if (/\.(ts|vue|js|mjs)$/.test(entry.name)) out.push(full)
    }
    return out
  }
  const found = new Map()
  for (const file of await walk(srcRoot)) {
    // .mjs files are tests and may use synthetic keys; only product code counts.
    if (file.endsWith('.mjs')) continue
    const text = await readFile(file, 'utf8')
    for (const match of text.matchAll(/\bqm_[a-z0-9_]+_v\d+\b/g)) {
      const key = match[0]
      if (!found.has(key)) found.set(key, new Set())
      found.get(key).add(path.relative(srcRoot, file))
    }
  }
  assert.ok(found.size >= 18, `expected to discover the creative keys, found ${found.size}`)
  const unregistered = [...found.keys()].filter((key) => !KEYS.includes(key))
  assert.deepEqual(
    unregistered.map((key) => `${key} (${[...found.get(key)].join(', ')})`),
    [],
    'register every new creative base key in LEGACY_CREATIVE_STORAGE_KEYS (creativeStorage.ts)',
  )
  // Spot-check the keys QA257 called out and the other creative keys that use creativeStorage.
  for (const key of [
    'qm_klong_session_folders_v1',
    'qm_klong_prompts_favorites_v1',
    'qm_workshop_favorites_v1',
    'qm_canvas_generation_prefs_v1',
    'qm_canvas_documents_v1',
    'qm_canvas_documents_conflict_v1',
  ]) {
    assert.ok(KEYS.includes(key), `${key} is registered`)
  }
})

console.log(`\n${passed} creativeStorage purge/registry assertions passed`)
