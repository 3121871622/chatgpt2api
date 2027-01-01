// Runnable assertions for web-vue/src/user/components/klong/klongPromptFavorites.ts,
// klongPromptFilters.ts and useKlongPromptFavorites.ts.
// Run from web-vue:  node src/user/components/klong/klongPromptFavorites.test.mjs
// esbuild is already installed (used by vite and the other *.test.mjs files).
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

const filters = await loadModule('klongPromptFilters.ts')
const favorites = await loadModule('klongPromptFavorites.ts')
// Bundle the composable and the `ref` used by the tests into ONE module so
// both share a single Vue reactivity instance (two bundled copies would not
// track each other's refs).
const { ref, useKlongPromptFavorites } = await loadVirtual(
  [
    "export { ref } from 'vue'",
    "export { useKlongPromptFavorites } from './useKlongPromptFavorites.ts'",
    '',
  ].join('\n'),
)

let passed = 0
async function test(name, fn) {
  await fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function item(overrides = {}) {
  return {
    id: 1,
    title: '晨雾灯塔',
    prompt: 'lighthouse in morning mist',
    description: '暖色晨光',
    author: 'alice',
    tags: ['海', '晨光'],
    ...overrides,
  }
}

function filterState(overrides = {}) {
  return {
    query: '',
    tag: '',
    favoritesOnly: false,
    favoriteIds: [],
    ...overrides,
  }
}

// ------------------------------------------------------------ filters (baseline)
await test('filters: no filter matches everything', () => {
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState()), true)
})

await test('filters: tag and query still AND together and cover the same searchable fields', () => {
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ tag: '海' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ tag: '山' })), false)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ query: 'LIGHTHOUSE' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ query: '晨光' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ query: '暖色' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ query: 'alice' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ query: '没有这个词' })), false)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ tag: '海', query: '灯塔' })), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ tag: '山', query: '灯塔' })), false)
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ tag: '海', query: '没有这个词' })), false)
  assert.equal(filters.klongPromptMatchesFilters(item({ tags: undefined }), filterState({ tag: '海' })), false)
})

// ---------------------------------------------------- favorites-only is an AND filter
await test('favorites: favoritesOnly=false ignores the favorite id list', () => {
  assert.equal(filters.klongPromptMatchesFilters(item(), filterState({ favoriteIds: [] })), true)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: 1 }), filterState({ favoriteIds: ['2'] })), true)
})

await test('favorites: favoritesOnly keeps only favorited ids (number/string equal)', () => {
  assert.equal(filters.klongPromptMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: ['1'] })), true)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: ['2'] })), false)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: 7 }), filterState({ favoritesOnly: true, favoriteIds: ['7'] })), true)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: '7' }), filterState({ favoritesOnly: true, favoriteIds: ['7'] })), true)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: [] })), false)
  assert.equal(filters.klongPromptMatchesFilters(item({ id: undefined }), filterState({ favoritesOnly: true, favoriteIds: ['1'] })), false)
})

await test('favorites: favoritesOnly ANDs with search and tag', () => {
  const favoriteModel = filterState({ favoritesOnly: true, favoriteIds: ['1'] })
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, query: '灯塔' }), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, query: '不存在' }), false)
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, tag: '海' }), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, tag: '山' }), false)
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, tag: '海', query: '晨光' }), true)
  assert.equal(filters.klongPromptMatchesFilters(item(), { ...favoriteModel, tag: '山', query: '晨光' }), false)
})

await test('favorites: the same predicate covers rows added by load-more', () => {
  const rows = [item({ id: 1 }), item({ id: 2 }), item({ id: 3 })]
  const favOnly = filterState({ favoritesOnly: true, favoriteIds: ['1', '3'] })
  assert.deepEqual(
    rows.slice(0, 2).filter((row) => filters.klongPromptMatchesFilters(row, favOnly)).map((row) => row.id),
    [1],
  )
  assert.deepEqual(
    rows.filter((row) => filters.klongPromptMatchesFilters(row, favOnly)).map((row) => row.id),
    [1, 3],
  )
  // Clearing the favorite filter leaves favoriteIds intact and shows every row.
  assert.equal(rows.filter((row) => filters.klongPromptMatchesFilters(row, { ...favOnly, favoritesOnly: false })).length, 3)
})

await test('filters: active filters include 只看收藏 and keep query, tag order', () => {
  assert.deepEqual(filters.klongPromptActiveFilters(filterState()), [])
  assert.deepEqual(filters.klongPromptActiveFilters(filterState({ favoritesOnly: true })), [
    { kind: 'favorite', label: '只看收藏' },
  ])
  assert.deepEqual(
    filters.klongPromptActiveFilters(filterState({ query: ' 晨雾 ', tag: '海', favoritesOnly: true })),
    [
      { kind: 'query', label: '搜索：晨雾' },
      { kind: 'tag', label: '标签：海' },
      { kind: 'favorite', label: '只看收藏' },
    ],
  )
  assert.deepEqual(filters.klongPromptActiveFilters(filterState({ favoritesOnly: false, favoriteIds: ['1'] })), [])
})

// ------------------------------------------------------------ favorite helpers
await test('favorites: stored key and limit are stable', () => {
  assert.equal(favorites.KLONG_PROMPT_FAVORITES_KEY, 'qm_klong_prompts_favorites_v1')
  assert.equal(favorites.KLONG_PROMPT_FAVORITES_LIMIT, 1000)
  assert.notEqual(favorites.KLONG_PROMPT_FAVORITES_KEY, 'qm_workshop_favorites_v1')
})

await test('favorites: prompt ids normalize numbers, strings and junk', () => {
  assert.equal(favorites.klongPromptFavoriteId(12), '12')
  assert.equal(favorites.klongPromptFavoriteId(' 13 '), '13')
  assert.equal(favorites.klongPromptFavoriteId(0), '0')
  assert.equal(favorites.klongPromptFavoriteId(NaN), '')
  assert.equal(favorites.klongPromptFavoriteId(Infinity), '')
  assert.equal(favorites.klongPromptFavoriteId(''), '')
  assert.equal(favorites.klongPromptFavoriteId('   '), '')
  assert.equal(favorites.klongPromptFavoriteId(null), '')
  assert.equal(favorites.klongPromptFavoriteId(undefined), '')
  assert.equal(favorites.klongPromptFavoriteId({}), '')
  assert.equal(favorites.klongPromptFavoriteId(true), '')
})

await test('favorites: parse tolerates null, corrupt JSON and wrong shapes', () => {
  assert.deepEqual(favorites.parseKlongPromptFavorites(null), [])
  assert.deepEqual(favorites.parseKlongPromptFavorites(''), [])
  assert.deepEqual(favorites.parseKlongPromptFavorites('{oops'), [])
  assert.deepEqual(favorites.parseKlongPromptFavorites('{"ids":["1"]}'), [])
  assert.deepEqual(favorites.parseKlongPromptFavorites('"1"'), [])
  assert.deepEqual(favorites.parseKlongPromptFavorites('null'), [])
})

await test('favorites: parse dedupes mixed ids, keeps order and caps at 1000', () => {
  assert.deepEqual(
    favorites.parseKlongPromptFavorites(JSON.stringify([12, ' 13 ', '12', '', null, true, {}, 14, 13, '14'])),
    ['12', '13', '14'],
  )
  assert.deepEqual(favorites.parseKlongPromptFavorites('["   "]'), [])
  const many = Array.from({ length: 1200 }, (_, index) => String(index))
  const parsed = favorites.parseKlongPromptFavorites(JSON.stringify(many))
  assert.equal(parsed.length, 1000)
  assert.equal(parsed[0], '0')
  assert.equal(parsed[999], '999')
})

await test('favorites: serialize normalizes before writing', () => {
  assert.equal(favorites.serializeKlongPromptFavorites(['1', 2, '1', 2]), '["1","2"]')
  assert.equal(favorites.serializeKlongPromptFavorites([]), '[]')
})

await test('favorites: toggle adds, removes, and refuses adds at the cap', () => {
  const original = ['9']
  favorites.toggleKlongPromptFavorite(original, '10')
  assert.deepEqual(original, ['9'], 'the input array is never mutated')
  const added = favorites.toggleKlongPromptFavorite([], 5)
  assert.deepEqual(added, { ids: ['5'], added: true, changed: true, full: false })
  const removed = favorites.toggleKlongPromptFavorite(['5', '6'], '5')
  assert.deepEqual(removed, { ids: ['6'], added: false, changed: true, full: false })
  const unchanged = favorites.toggleKlongPromptFavorite(['6'], '6')
  assert.equal(unchanged.changed, true)
  assert.equal(unchanged.added, false)
  assert.deepEqual(unchanged.ids, [])
  const invalid = favorites.toggleKlongPromptFavorite(['6'], undefined)
  assert.equal(invalid.changed, false)
  assert.equal(invalid.full, false)
  assert.deepEqual(invalid.ids, ['6'])
  const fullIds = Array.from({ length: 1000 }, (_, index) => String(index))
  const full = favorites.toggleKlongPromptFavorite(fullIds, '1000')
  assert.equal(full.full, true)
  assert.equal(full.changed, false)
  assert.equal(full.ids.length, 1000)
  assert.equal(full.ids.includes('1000'), false)
  const freed = favorites.toggleKlongPromptFavorite(fullIds, '0')
  assert.equal(freed.added, false)
  assert.equal(freed.ids.length, 999)
  const roundtrip = favorites.toggleKlongPromptFavorite(
    favorites.parseKlongPromptFavorites(favorites.serializeKlongPromptFavorites(['a', 'b'])),
    'c',
  )
  assert.deepEqual(roundtrip.ids, ['a', 'b', 'c'])
})

// ------------------------------------------------------------ localStorage buckets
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

await test('storage: favorites are scoped to the signed-in uid', () => {
  const map = installStorage()
  assert.equal(favorites.writeKlongPromptFavorites(['11', '12'], 'u1'), true)
  assert.equal(map.get('qm_klong_prompts_favorites_v1@u1'), '["11","12"]')
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['11', '12'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u2'), [])
  assert.equal(favorites.writeKlongPromptFavorites(['21'], 'u2'), true)
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['11', '12'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u2'), ['21'])
  assert.equal(favorites.writeKlongPromptFavorites(['1'], 'a@b'), true)
  assert.equal(map.has('qm_klong_prompts_favorites_v1@a%40b'), true)
  assert.deepEqual(favorites.readKlongPromptFavorites('a@b'), ['1'])
  assert.equal(map.has('qm_klong_prompts_favorites_v1'), false)
  assert.equal(map.has('qm_workshop_favorites_v1@u1'), false)
})

await test('storage: empty uid never reads or writes a shared bucket', () => {
  const map = installStorage()
  assert.equal(favorites.writeKlongPromptFavorites(['1'], ''), false)
  assert.equal(favorites.writeKlongPromptFavorites(['1'], null), false)
  assert.equal(favorites.writeKlongPromptFavorites(['1'], undefined), false)
  assert.deepEqual(favorites.readKlongPromptFavorites(''), [])
  assert.deepEqual(favorites.readKlongPromptFavorites(null), [])
  assert.equal(map.size, 0)
})

await test('storage: bad JSON on disk reads as no favorites, next write repairs it', () => {
  const map = installStorage()
  map.set('qm_klong_prompts_favorites_v1@u1', '{not json')
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), [])
  map.set('qm_klong_prompts_favorites_v1@u1', '{"ids":["x"]}')
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), [])
  assert.equal(favorites.writeKlongPromptFavorites(['7'], 'u1'), true)
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['7'])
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
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), [])
  assert.equal(favorites.writeKlongPromptFavorites(['1'], 'u1'), false)
  assert.equal(favorites.writeKlongPromptFavorites(['1'], 'u1'), false)
})

// --------------------------------------------------- composable: account switching
await test('composable: loads the uid bucket and reloads on account switch', () => {
  installStorage()
  favorites.writeKlongPromptFavorites(['1', '2'], 'u1')
  favorites.writeKlongPromptFavorites(['9'], 'u2')
  const uid = ref('u1')
  const fav = useKlongPromptFavorites(() => uid.value)
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2'])
  assert.equal(fav.isFavorite(1), true)
  assert.equal(fav.isFavorite('2'), true)
  assert.equal(fav.isFavorite(9), false)

  uid.value = 'u2'
  assert.deepEqual([...fav.favoriteIds.value], ['9'])
  assert.equal(fav.isFavorite(1), false)
  assert.equal(fav.isFavorite(9), true)

  uid.value = 'u1'
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2'])
  assert.equal(fav.isFavorite(9), false)

  uid.value = null
  assert.deepEqual([...fav.favoriteIds.value], [])
})

await test('composable: toggle updates memory and the uid bucket only', () => {
  installStorage()
  favorites.writeKlongPromptFavorites(['1'], 'u1')
  favorites.writeKlongPromptFavorites(['9'], 'u2')
  const uid = ref('u1')
  const fav = useKlongPromptFavorites(() => uid.value)
  assert.deepEqual(fav.toggleFavorite(2), { outcome: 'added', persisted: true, ids: ['1', '2'] })
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['1', '2'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u2'), ['9'])
  assert.equal(fav.toggleFavorite(1).outcome, 'removed')
  assert.deepEqual([...fav.favoriteIds.value], ['2'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['2'])

  uid.value = 'u2'
  assert.deepEqual([...fav.favoriteIds.value], ['9'])
  assert.deepEqual(fav.toggleFavorite(1).ids, ['9', '1'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u1'), ['2'])
  assert.deepEqual(favorites.readKlongPromptFavorites('u2'), ['9', '1'])

  uid.value = ''
  assert.deepEqual([...fav.favoriteIds.value], [])
  assert.equal(fav.toggleFavorite(3).persisted, false)
  assert.equal(fav.writeFailed.value, true)
  assert.equal(fav.isFavorite(3), true)
})

await test('composable: storage failure keeps the UI list working in memory', () => {
  globalThis.localStorage = {
    getItem() { throw new Error('denied') },
    setItem() { throw new Error('denied') },
    removeItem() { throw new Error('denied') },
    clear() { throw new Error('denied') },
    key() { return null },
    length: 0,
  }
  const fav = useKlongPromptFavorites(() => 'u1')
  assert.deepEqual([...fav.favoriteIds.value], [])
  assert.equal(fav.writeFailed.value, false)
  const added = fav.toggleFavorite(4)
  assert.equal(added.outcome, 'added')
  assert.equal(added.persisted, false)
  assert.equal(fav.writeFailed.value, true)
  assert.deepEqual([...fav.favoriteIds.value], ['4'])
  assert.equal(fav.isFavorite(4), true)
  const removed = fav.toggleFavorite('4')
  assert.equal(removed.outcome, 'removed')
  assert.equal(removed.persisted, false)
  assert.deepEqual([...fav.favoriteIds.value], [])
  assert.equal(fav.writeFailed.value, true)
  assert.equal(fav.toggleFavorite(undefined).outcome, 'invalid')
})

await test('composable: explicit reload picks up another tab write', () => {
  installStorage()
  favorites.writeKlongPromptFavorites(['1'], 'u1')
  const fav = useKlongPromptFavorites(() => 'u1')
  assert.deepEqual([...fav.favoriteIds.value], ['1'])
  favorites.writeKlongPromptFavorites(['1', '2', '3'], 'u1')
  fav.reload()
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2', '3'])
  assert.equal(fav.writeFailed.value, false)
})

await test('composable: favorites survive later pages because state is id-based', () => {
  installStorage()
  favorites.writeKlongPromptFavorites(['1', '500'], 'u1')
  const fav = useKlongPromptFavorites(() => 'u1')
  assert.equal(fav.isFavorite(500), true)
  assert.equal(fav.isFavorite(501), false)
  assert.deepEqual([...fav.favoriteIds.value], ['1', '500'])
})

console.log(`\n${passed} Klong prompt favorite/filter tests passed`)
