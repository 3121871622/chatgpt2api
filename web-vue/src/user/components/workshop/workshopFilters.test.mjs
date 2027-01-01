// Runnable assertions for web-vue/src/user/components/workshop/workshopFilters.ts,
// workshopFavorites.ts and useWorkshopFavorites.ts.
// Run from web-vue:  node src/user/components/workshop/workshopFilters.test.mjs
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

const filters = await loadModule('workshopFilters.ts')
const favorites = await loadModule('workshopFavorites.ts')
// Bundle the composable and the `ref` used by the tests into ONE module so
// both share a single Vue reactivity instance (two bundled copies would not
// track each other's refs).
const { ref, useWorkshopFavorites } = await loadVirtual(
  [
    "export { ref } from 'vue'",
    "export { useWorkshopFavorites } from './useWorkshopFavorites.ts'",
    '',
  ].join('\n'),
)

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
    type: 'image',
    prompt: 'lighthouse in morning mist',
    description: '暖色晨光',
    author: 'alice',
    source_name: 'midjourney',
    tags: ['海', '晨光'],
    category: '风景',
    ...overrides,
  }
}

function filterState(overrides = {}) {
  return {
    query: '',
    type: 'all',
    tag: '',
    category: '',
    favoritesOnly: false,
    favoriteIds: [],
    ...overrides,
  }
}

// ------------------------------------------------------------ filters (baseline)
await test('filters: no filter matches everything', () => {
  assert.equal(filters.workshopMatchesFilters(item(), filterState()), true)
})

await test('filters: type, tag, category and query still AND together', () => {
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ type: 'video' })), false)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ type: 'image' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ tag: '海' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ tag: '山' })), false)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ category: '风景' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ category: '人像' })), false)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ query: 'LIGHTHOUSE' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ query: '晨光' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ query: '风景' })), true)
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ query: '没有这个词' })), false)
  assert.equal(
    filters.workshopMatchesFilters(item(), filterState({ type: 'image', tag: '海', category: '风景', query: '灯塔' })),
    true,
  )
  assert.equal(
    filters.workshopMatchesFilters(item(), filterState({ type: 'image', tag: '山', category: '风景' })),
    false,
  )
})

await test('filters: category falls back to 未分类 and option list is stable', () => {
  assert.equal(filters.workshopCategoryName({ category: ' 人像 ' }), '人像')
  assert.equal(filters.workshopCategoryKey({}), filters.WORKSHOP_UNCATEGORIZED)
  assert.deepEqual(filters.workshopCategoryOptions([{}, { category: '  ' }]), [])
  const options = filters.workshopCategoryOptions([
    { category: '风景' },
    { category: ' 人像 ' },
    { category: '风景' },
    {},
  ])
  assert.deepEqual(options, [
    { value: '风景', label: '风景' },
    { value: '人像', label: '人像' },
    { value: filters.WORKSHOP_UNCATEGORIZED, label: '未分类' },
  ])
  assert.equal(
    filters.workshopMatchesFilters(item({ category: undefined }), filterState({ category: filters.WORKSHOP_UNCATEGORIZED })),
    true,
  )
})

// ---------------------------------------------------- favorites-only is an AND filter
await test('favorites: favoritesOnly=false ignores the favorite id list', () => {
  assert.equal(filters.workshopMatchesFilters(item(), filterState({ favoriteIds: [] })), true)
  assert.equal(filters.workshopMatchesFilters(item({ id: 1 }), filterState({ favoriteIds: ['2'] })), true)
})

await test('favorites: favoritesOnly keeps only favorited ids (number/string equal)', () => {
  assert.equal(filters.workshopMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: ['1'] })), true)
  assert.equal(filters.workshopMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: ['2'] })), false)
  assert.equal(filters.workshopMatchesFilters(item({ id: 7 }), filterState({ favoritesOnly: true, favoriteIds: ['7'] })), true)
  assert.equal(filters.workshopMatchesFilters(item({ id: '7' }), filterState({ favoritesOnly: true, favoriteIds: ['7'] })), true)
  assert.equal(filters.workshopMatchesFilters(item({ id: 1 }), filterState({ favoritesOnly: true, favoriteIds: [] })), false)
  assert.equal(filters.workshopMatchesFilters(item({ id: undefined }), filterState({ favoritesOnly: true, favoriteIds: ['1'] })), false)
})

await test('favorites: favoritesOnly ANDs with search, type, category and tag', () => {
  const favoriteModel = filterState({ favoritesOnly: true, favoriteIds: ['1'] })
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, query: '灯塔' }), true)
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, query: '不存在' }), false)
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, type: 'video' }), false)
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, category: '人像' }), false)
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, tag: '山' }), false)
  assert.equal(filters.workshopMatchesFilters(item(), { ...favoriteModel, tag: '海', type: 'image' }), true)
})

await test('favorites: the same predicate covers rows added by load-more', () => {
  const rows = [item({ id: 1 }), item({ id: 2 }), item({ id: 3 })]
  const favOnly = filterState({ favoritesOnly: true, favoriteIds: ['1', '3'] })
  assert.deepEqual(
    rows.slice(0, 2).filter((row) => filters.workshopMatchesFilters(row, favOnly)).map((row) => row.id),
    [1],
  )
  assert.deepEqual(
    rows.filter((row) => filters.workshopMatchesFilters(row, favOnly)).map((row) => row.id),
    [1, 3],
  )
  // Clearing the favorite filter leaves favoriteIds intact and shows every row.
  assert.equal(rows.filter((row) => filters.workshopMatchesFilters(row, { ...favOnly, favoritesOnly: false })).length, 3)
})

await test('filters: active filters include 只看收藏 and keep the existing order', () => {
  assert.deepEqual(filters.workshopActiveFilters(filterState()), [])
  assert.deepEqual(filters.workshopActiveFilters(filterState({ favoritesOnly: true })), [
    { kind: 'favorite', label: '只看收藏' },
  ])
  assert.deepEqual(
    filters.workshopActiveFilters(
      filterState({ query: ' 晨雾 ', type: 'video', category: '风景', tag: '海', favoritesOnly: true }),
    ),
    [
      { kind: 'query', label: '搜索：晨雾' },
      { kind: 'type', label: '类型：视频' },
      { kind: 'category', label: '分类：风景' },
      { kind: 'tag', label: '标签：海' },
      { kind: 'favorite', label: '只看收藏' },
    ],
  )
  assert.deepEqual(
    filters.workshopActiveFilters(filterState({ favoritesOnly: false, favoriteIds: ['1'] })),
    [],
  )
})

// ------------------------------------------------------------ favorite helpers
await test('favorites: stored key and limit are stable', () => {
  assert.equal(favorites.WORKSHOP_FAVORITES_KEY, 'qm_workshop_favorites_v1')
  assert.equal(favorites.WORKSHOP_FAVORITES_LIMIT, 1000)
})

await test('favorites: item ids normalize numbers, strings and junk', () => {
  assert.equal(favorites.workshopFavoriteId(12), '12')
  assert.equal(favorites.workshopFavoriteId(' 13 '), '13')
  assert.equal(favorites.workshopFavoriteId(NaN), '')
  assert.equal(favorites.workshopFavoriteId(''), '')
  assert.equal(favorites.workshopFavoriteId(null), '')
  assert.equal(favorites.workshopFavoriteId({}), '')
})

await test('favorites: parse tolerates null, corrupt JSON and wrong shapes', () => {
  assert.deepEqual(favorites.parseWorkshopFavorites(null), [])
  assert.deepEqual(favorites.parseWorkshopFavorites(''), [])
  assert.deepEqual(favorites.parseWorkshopFavorites('{oops'), [])
  assert.deepEqual(favorites.parseWorkshopFavorites('{"ids":["1"]}'), [])
  assert.deepEqual(favorites.parseWorkshopFavorites('"1"'), [])
  assert.deepEqual(favorites.parseWorkshopFavorites('null'), [])
})

await test('favorites: parse dedupes mixed ids, keeps order and caps at 1000', () => {
  assert.deepEqual(
    favorites.parseWorkshopFavorites(JSON.stringify([12, ' 13 ', '12', '', null, true, {}, 14, 13, '14'])),
    ['12', '13', '14'],
  )
  assert.deepEqual(favorites.parseWorkshopFavorites('["   "]'), [])
  const many = Array.from({ length: 1200 }, (_, index) => String(index))
  const parsed = favorites.parseWorkshopFavorites(JSON.stringify(many))
  assert.equal(parsed.length, 1000)
  assert.equal(parsed[0], '0')
  assert.equal(parsed[999], '999')
})

await test('favorites: serialize normalizes before writing', () => {
  assert.equal(favorites.serializeWorkshopFavorites(['1', 2, '1', 2]), '["1","2"]')
  assert.equal(favorites.serializeWorkshopFavorites([]), '[]')
})

await test('favorites: toggle adds, removes, and refuses adds at the cap', () => {
  const added = favorites.toggleWorkshopFavorite([], 5)
  assert.deepEqual(added, { ids: ['5'], added: true, changed: true, full: false })
  const removed = favorites.toggleWorkshopFavorite(['5', '6'], '5')
  assert.deepEqual(removed, { ids: ['6'], added: false, changed: true, full: false })
  const unchanged = favorites.toggleWorkshopFavorite(['6'], '6')
  assert.equal(unchanged.changed, true)
  assert.equal(unchanged.added, false)
  assert.deepEqual(unchanged.ids, [])
  const invalid = favorites.toggleWorkshopFavorite(['6'], undefined)
  assert.equal(invalid.changed, false)
  assert.equal(invalid.full, false)
  assert.deepEqual(invalid.ids, ['6'])
  const fullIds = Array.from({ length: 1000 }, (_, index) => String(index))
  const full = favorites.toggleWorkshopFavorite(fullIds, '1000')
  assert.equal(full.full, true)
  assert.equal(full.changed, false)
  assert.equal(full.ids.length, 1000)
  assert.equal(full.ids.includes('1000'), false)
  const freed = favorites.toggleWorkshopFavorite(fullIds, '0')
  assert.equal(freed.added, false)
  assert.equal(freed.ids.length, 999)
  const roundtrip = favorites.toggleWorkshopFavorite(favorites.parseWorkshopFavorites(favorites.serializeWorkshopFavorites(['a', 'b'])), 'c')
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
  assert.equal(favorites.writeWorkshopFavorites(['11', '12'], 'u1'), true)
  assert.equal(map.get('qm_workshop_favorites_v1@u1'), '["11","12"]')
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['11', '12'])
  assert.deepEqual(favorites.readWorkshopFavorites('u2'), [])
  assert.equal(favorites.writeWorkshopFavorites(['21'], 'u2'), true)
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['11', '12'])
  assert.deepEqual(favorites.readWorkshopFavorites('u2'), ['21'])
  assert.equal(favorites.writeWorkshopFavorites(['1'], 'a@b'), true)
  assert.equal(map.has('qm_workshop_favorites_v1@a%40b'), true)
  assert.deepEqual(favorites.readWorkshopFavorites('a@b'), ['1'])
  assert.equal(map.has('qm_workshop_favorites_v1'), false)
})

await test('storage: empty uid never reads or writes a shared bucket', () => {
  const map = installStorage()
  assert.equal(favorites.writeWorkshopFavorites(['1'], ''), false)
  assert.equal(favorites.writeWorkshopFavorites(['1'], null), false)
  assert.equal(favorites.writeWorkshopFavorites(['1'], undefined), false)
  assert.deepEqual(favorites.readWorkshopFavorites(''), [])
  assert.deepEqual(favorites.readWorkshopFavorites(null), [])
  assert.equal(map.size, 0)
})

await test('storage: bad JSON on disk reads as no favorites, next write repairs it', () => {
  const map = installStorage()
  map.set('qm_workshop_favorites_v1@u1', '{not json')
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), [])
  map.set('qm_workshop_favorites_v1@u1', '{"ids":["x"]}')
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), [])
  assert.equal(favorites.writeWorkshopFavorites(['7'], 'u1'), true)
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['7'])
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
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), [])
  assert.equal(favorites.writeWorkshopFavorites(['1'], 'u1'), false)
  assert.equal(favorites.writeWorkshopFavorites(['1'], 'u1'), false)
})

// --------------------------------------------------- composable: account switching
await test('composable: loads the uid bucket and reloads on account switch', () => {
  installStorage()
  favorites.writeWorkshopFavorites(['1', '2'], 'u1')
  favorites.writeWorkshopFavorites(['9'], 'u2')
  const uid = ref('u1')
  const fav = useWorkshopFavorites(() => uid.value)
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
})

await test('composable: toggle updates memory and the uid bucket only', () => {
  installStorage()
  favorites.writeWorkshopFavorites(['1'], 'u1')
  favorites.writeWorkshopFavorites(['9'], 'u2')
  const uid = ref('u1')
  const fav = useWorkshopFavorites(() => uid.value)
  assert.deepEqual(fav.toggleFavorite(2), { outcome: 'added', persisted: true, ids: ['1', '2'] })
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2'])
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['1', '2'])
  assert.deepEqual(favorites.readWorkshopFavorites('u2'), ['9'])
  assert.equal(fav.toggleFavorite(1).outcome, 'removed')
  assert.deepEqual([...fav.favoriteIds.value], ['2'])
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['2'])

  uid.value = 'u2'
  assert.deepEqual([...fav.favoriteIds.value], ['9'])
  assert.deepEqual(fav.toggleFavorite(1).ids, ['9', '1'])
  assert.deepEqual(favorites.readWorkshopFavorites('u1'), ['2'])
  assert.deepEqual(favorites.readWorkshopFavorites('u2'), ['9', '1'])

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
  const fav = useWorkshopFavorites(() => 'u1')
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
  favorites.writeWorkshopFavorites(['1'], 'u1')
  const fav = useWorkshopFavorites(() => 'u1')
  assert.deepEqual([...fav.favoriteIds.value], ['1'])
  favorites.writeWorkshopFavorites(['1', '2', '3'], 'u1')
  fav.reload()
  assert.deepEqual([...fav.favoriteIds.value], ['1', '2', '3'])
  assert.equal(fav.writeFailed.value, false)
})

await test('composable: favorites survive later pages because state is id-based', () => {
  installStorage()
  favorites.writeWorkshopFavorites(['1', '500'], 'u1')
  const fav = useWorkshopFavorites(() => 'u1')
  assert.equal(fav.isFavorite(500), true)
  assert.equal(fav.isFavorite(501), false)
  assert.deepEqual([...fav.favoriteIds.value], ['1', '500'])
})

console.log(`\n${passed} workshop filter/favorites tests passed`)
