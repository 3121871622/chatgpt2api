// Runnable assertions for web-vue/src/user/canvas/generationPreferences.ts.
// Run from web-vue:  node src/user/canvas/generationPreferences.test.mjs
// esbuild is already a transitive dependency (used by the other canvas tests).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

// Minimal in-memory localStorage: the helper only touches storage inside the
// read/write functions, so installing it before any call is enough.
const backing = new Map()
globalThis.localStorage = {
  getItem(key) { return backing.has(key) ? backing.get(key) : null },
  setItem(key, value) { backing.set(key, String(value)) },
  removeItem(key) { backing.delete(key) },
  clear() { backing.clear() },
}

const bundle = await build({
  entryPoints: [path.join(here, 'generationPreferences.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const prefs = await import(`data:text/javascript;base64,${code}`)

const {
  CANVAS_GENERATION_PREFS_KEY,
  normalizeCanvasGenerationPreferences,
  normalizeCanvasGenerationQuality,
  clampCanvasGenerationCount,
  canvasGenerationQualityLabel,
  readCanvasGenerationPreferences,
  writeCanvasGenerationPreferences,
  rememberCanvasGenerationSuccess,
  preferenceDefaultsForOpen,
} = prefs

let passed = 0
function test(name, fn) {
  backing.clear()
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

const KEY = CANVAS_GENERATION_PREFS_KEY
assert.equal(KEY, 'qm_canvas_generation_prefs_v1')
const storedKey = (uid) => `${KEY}@${encodeURIComponent(uid)}`

const ITEMS = [
  {
    model: 'gpt-image-1',
    capabilities: {
      size_options: [
        { value: '1024x1024', label: '1024x1024' },
        { value: '1024x1536', label: '1024x1536' },
        { value: '1536x1024', label: '1536x1024' },
      ],
      max_n: 4,
    },
  },
  {
    model: 'flux-pro',
    capabilities: {
      size_options: [
        { value: '1024x1024', label: '1024x1024' },
        { value: '768x768', label: '768x768' },
      ],
      max_n: 2,
    },
  },
]

function last(overrides = {}) {
  return { model: 'gpt-image-1', size: '1024x1536', count: 3, quality: 'high', ...overrides }
}
function enabled(overrides = {}) {
  return { useLast: true, last: last(overrides) }
}
function resolve(input) {
  return preferenceDefaultsForOpen({ items: ITEMS, nodeMeta: {}, ...input })
}
function putRaw(uid, raw) {
  backing.set(storedKey(uid), raw)
}

// ------------------------------------------------------------- normalization
test('unreadable / non-object roots normalize to the safe default', () => {
  for (const raw of [null, undefined, [], 'x', 42, true, ['useLast', 'last']]) {
    assert.deepEqual(normalizeCanvasGenerationPreferences(raw), { useLast: false })
  }
})

test('useLast must be literally true', () => {
  assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: 'true', last: last() }), {
    useLast: false,
    last: last(),
  })
  assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: 1, last: last() }).useLast, false)
  assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: true, last: last() }), {
    useLast: true,
    last: last(),
  })
})

test('bad last values are dropped to the safe default; an empty "last" key is invalid', () => {
  for (const bad of ['oops', 7, [], {}, { model: '' }, { model: '   ' }, { model: 42 }, { size: '1024x1024' }]) {
    assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: true, last: bad }), { useLast: false })
  }
})

test('a cleared preference { useLast: true } is a valid state and stays enabled', () => {
  assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: true }), { useLast: true })
  assert.deepEqual(normalizeCanvasGenerationPreferences({ useLast: true, last: null }), { useLast: true })
})

test('bad individual last fields are normalized instead of trusted', () => {
  assert.deepEqual(
    normalizeCanvasGenerationPreferences({
      useLast: true,
      last: { model: '  gpt-image-1  ', size: 123, count: 99, quality: 'ultra' },
    }),
    { useLast: true, last: { model: 'gpt-image-1', size: '', count: 4, quality: 'auto' } },
  )
  assert.deepEqual(
    normalizeCanvasGenerationPreferences({
      useLast: false,
      last: { model: 'flux-pro', size: '768x768', count: -3, quality: 'low' },
    }),
    { useLast: false, last: { model: 'flux-pro', size: '768x768', count: 1, quality: 'low' } },
  )
})

test('count clamps to 1..4 and truncates fractions', () => {
  assert.equal(clampCanvasGenerationCount(-9), 1)
  assert.equal(clampCanvasGenerationCount(0), 1)
  assert.equal(clampCanvasGenerationCount(1), 1)
  assert.equal(clampCanvasGenerationCount(3), 3)
  assert.equal(clampCanvasGenerationCount(4), 4)
  assert.equal(clampCanvasGenerationCount(9), 4)
  assert.equal(clampCanvasGenerationCount(2.9), 2)
  assert.equal(clampCanvasGenerationCount('3'), 3)
  assert.equal(clampCanvasGenerationCount('abc'), 1)
  assert.equal(clampCanvasGenerationCount(undefined), 1)
  assert.equal(clampCanvasGenerationCount(null), 1)
  assert.equal(clampCanvasGenerationCount(4, 2), 2)
  assert.equal(clampCanvasGenerationCount(0, 2), 1)
})

test('quality accepts only the four known tokens and labels them', () => {
  assert.equal(normalizeCanvasGenerationQuality('auto'), 'auto')
  assert.equal(normalizeCanvasGenerationQuality('high'), 'high')
  assert.equal(normalizeCanvasGenerationQuality('medium'), 'medium')
  assert.equal(normalizeCanvasGenerationQuality('low'), 'low')
  assert.equal(normalizeCanvasGenerationQuality('ultra'), 'auto')
  assert.equal(normalizeCanvasGenerationQuality(undefined), 'auto')
  assert.equal(canvasGenerationQualityLabel('high'), '高')
  assert.equal(canvasGenerationQualityLabel('medium'), '标准')
  assert.equal(canvasGenerationQualityLabel('low'), '快速')
  assert.equal(canvasGenerationQualityLabel('auto'), '自动')
  assert.equal(canvasGenerationQualityLabel('weird'), '自动')
})

// ------------------------------------------------------------------- storage
test('no stored value / bad JSON reads as the safe default', () => {
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: false })
  putRaw('alice', '{not json')
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: false })
  putRaw('alice', '[]')
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: false })
  putRaw('alice', '{"useLast":"yes","last":{"model":""}}')
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: false })
})

test('round trip keeps the remembered params and the useLast toggle', () => {
  const value = { useLast: true, last: { model: 'gpt-image-1', size: '1024x1536', count: 3, quality: 'high' } }
  assert.equal(writeCanvasGenerationPreferences(value, 'alice'), true)
  assert.equal(backing.get(storedKey('alice')), JSON.stringify(value))
  assert.deepEqual(readCanvasGenerationPreferences('alice'), value)

  assert.equal(writeCanvasGenerationPreferences({ useLast: false, last: value.last }, 'alice'), true)
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: false, last: value.last })

  assert.equal(writeCanvasGenerationPreferences({ useLast: true }, 'alice'), true)
  assert.equal(backing.get(storedKey('alice')), '{"useLast":true}')
  assert.deepEqual(readCanvasGenerationPreferences('alice'), { useLast: true })
})

test('write normalizes bad input before persisting', () => {
  assert.equal(writeCanvasGenerationPreferences({ useLast: 'yes', last: { model: '' } }, 'alice'), true)
  assert.equal(backing.get(storedKey('alice')), '{"useLast":false}')
  assert.equal(writeCanvasGenerationPreferences(enabled({ count: 12, quality: 'bogus' }), 'alice'), true)
  assert.deepEqual(readCanvasGenerationPreferences('alice'), {
    useLast: true,
    last: { model: 'gpt-image-1', size: '1024x1536', count: 4, quality: 'auto' },
  })
})

test('each uid has its own bucket; switching accounts never reads another user\'s prefs', () => {
  const alice = enabled()
  const bob = { useLast: true, last: last({ model: 'flux-pro', size: '768x768', count: 2, quality: 'low' }) }
  assert.equal(writeCanvasGenerationPreferences(alice, 'alice'), true)
  assert.equal(writeCanvasGenerationPreferences(bob, 'bob'), true)
  assert.deepEqual(readCanvasGenerationPreferences('alice'), alice)
  assert.deepEqual(readCanvasGenerationPreferences('bob'), bob)
  assert.deepEqual(readCanvasGenerationPreferences('carol'), { useLast: false })
  assert.equal(backing.has(KEY), false, 'no unscoped shared bucket is ever written')
  assert.deepEqual(readCanvasGenerationPreferences('alice'), alice, 'reading bob did not touch alice')
})

test('an empty uid never reads or writes (no shared fallback bucket)', () => {
  backing.set(KEY, JSON.stringify(enabled()))
  for (const uid of [undefined, null, '', '   ']) {
    assert.deepEqual(readCanvasGenerationPreferences(uid), { useLast: false })
    assert.equal(writeCanvasGenerationPreferences(enabled(), uid), false)
  }
  assert.equal(backing.has(storedKey('')), false)
  assert.equal(backing.has(storedKey('   ')), false)
  assert.equal(backing.get(KEY), JSON.stringify(enabled()), 'unscoped legacy-shaped key untouched')
})

test('uids with special characters are encoded into the storage key', () => {
  const uid = 'a@b c/用户'
  assert.equal(writeCanvasGenerationPreferences(enabled(), uid), true)
  assert.ok(backing.has(`${KEY}@${encodeURIComponent(uid)}`))
  assert.deepEqual(readCanvasGenerationPreferences(uid), enabled())
})

// ------------------------------------------------------------------ remember
test('a successful generation replaces last and preserves the toggle (on and off)', () => {
  const next = { model: 'flux-pro', size: '768x768', count: 2, quality: 'low' }
  assert.deepEqual(rememberCanvasGenerationSuccess(enabled(), next), { useLast: true, last: next })
  assert.deepEqual(rememberCanvasGenerationSuccess({ useLast: false, last: last() }, next), { useLast: false, last: next })
  assert.deepEqual(rememberCanvasGenerationSuccess({ useLast: true }, next), { useLast: true, last: next })
  assert.deepEqual(rememberCanvasGenerationSuccess(null, next), { useLast: false, last: next })
})

test('remember normalizes actual request params (clamp / unknown quality / non-string size)', () => {
  assert.deepEqual(
    rememberCanvasGenerationSuccess({ useLast: true }, { model: ' gpt-image-1 ', size: 5, count: 9, quality: 'ultra' }),
    { useLast: true, last: { model: 'gpt-image-1', size: '', count: 4, quality: 'auto' } },
  )
})

test('remember with unusable params keeps the current prefs untouched', () => {
  const current = enabled()
  assert.deepEqual(rememberCanvasGenerationSuccess(current, { model: '', size: '1024x1024', count: 1, quality: 'auto' }), current)
  assert.deepEqual(rememberCanvasGenerationSuccess(current, null), current)
  assert.deepEqual(rememberCanvasGenerationSuccess({ useLast: true }, undefined), { useLast: true })
})

// ------------------------------------------------------------------- resolve
test('new node + useLast=true adopts the remembered model/size/count/quality', () => {
  assert.deepEqual(resolve({ prefs: enabled() }), {
    model: 'gpt-image-1',
    size: '1024x1536',
    count: 3,
    quality: 'high',
  })
  assert.deepEqual(resolve({ prefs: enabled(), nodeMeta: { status: 'idle' } }), {
    model: 'gpt-image-1',
    size: '1024x1536',
    count: 3,
    quality: 'high',
  })
  assert.deepEqual(resolve({ prefs: enabled(), nodeMeta: { content: '', fontSize: 16, status: 'idle' } }), {
    model: 'gpt-image-1',
    size: '1024x1536',
    count: 3,
    quality: 'high',
  })
})

test('useLast=false / missing prefs fall back to catalog defaults', () => {
  const fallback = { model: 'gpt-image-1', size: '1024x1024', count: 1, quality: 'auto' }
  assert.deepEqual(resolve({ prefs: { useLast: false, last: last() } }), fallback)
  assert.deepEqual(resolve({ prefs: null }), fallback)
  assert.deepEqual(resolve({ prefs: enabled({ model: 'gpt-image-1' }) }), {
    model: 'gpt-image-1',
    size: '1024x1536',
    count: 3,
    quality: 'high',
  })
  assert.deepEqual(resolve({ prefs: { useLast: true } }), fallback, 'enabled but nothing remembered yet')
  assert.deepEqual(resolve({ prefs: { useLast: 'true', last: last() } }), fallback)
})

test('remembered model unavailable in this operation falls back to items[0] and revalidates fields', () => {
  const prefsValue = enabled({ model: 'retired-model', size: '768x768', count: 4, quality: 'medium' })
  // items[0] is gpt-image-1: 768x768 is not one of its sizes -> first size.
  assert.deepEqual(resolve({ prefs: prefsValue }), {
    model: 'gpt-image-1',
    size: '1024x1024',
    count: 4,
    quality: 'medium',
  })
})

test('remembered size unavailable for the chosen model falls back to its first size option', () => {
  const prefsValue = enabled({ model: 'flux-pro', size: '1024x1536', count: 4, quality: 'low' })
  assert.deepEqual(resolve({ prefs: prefsValue }), {
    model: 'flux-pro',
    size: '1024x1024',
    count: 2, // clamped to flux-pro.max_n
    quality: 'low',
  })
})

test('remembered count is clamped to the chosen model max_n (and to 4 in storage)', () => {
  assert.equal(resolve({ prefs: enabled({ count: 4 }) }).count, 4)
  assert.equal(resolve({ prefs: enabled({ model: 'flux-pro', size: '1024x1024', count: 4 }) }).count, 2)
  const oneAtATime = [{ model: 'one', capabilities: { size_options: [{ value: 's', label: 's' }], max_n: 1 } }]
  assert.equal(
    preferenceDefaultsForOpen({ prefs: enabled({ model: 'one', size: 's', count: 4 }), items: oneAtATime, nodeMeta: {} }).count,
    1,
  )
  // A raw (not pre-normalized) count above 4 is clamped to 4 first.
  assert.equal(
    resolve({ prefs: { useLast: true, last: { model: 'gpt-image-1', size: '1024x1024', count: 99, quality: 'high' } } }).count,
    4,
  )
})

test('remembered quality unknown -> auto; valid quality kept', () => {
  assert.equal(resolve({ prefs: { useLast: true, last: { model: 'gpt-image-1', size: '1024x1024', count: 1, quality: 'ultra' } } }).quality, 'auto')
  assert.equal(resolve({ prefs: enabled({ quality: 'low' }) }).quality, 'low')
  assert.equal(resolve({ prefs: enabled({ quality: 'medium' }) }).quality, 'medium')
})

test('existing metadata fields are never overwritten by preferences', () => {
  const nodeMeta = { model: 'flux-pro', size: '768x768', count: 2, quality: 'low' }
  assert.deepEqual(resolve({ prefs: enabled(), nodeMeta }), {
    model: 'flux-pro',
    size: '768x768',
    count: 2,
    quality: 'low',
  })
})

test('an existing metadata field (even an invalid value) blocks preference fill for that field', () => {
  // last.size=768x768 is valid for flux-pro, but the node already carries a
  // (stale) metadata.size, so the legacy first-option fallback applies.
  assert.deepEqual(
    resolve({ prefs: enabled({ model: 'flux-pro', size: '768x768', count: 1, quality: 'low' }), nodeMeta: { model: 'flux-pro', size: '1024x1536' } }),
    { model: 'flux-pro', size: '1024x1024', count: 1, quality: 'low' },
  )
  assert.deepEqual(
    resolve({ prefs: enabled(), nodeMeta: { model: 'flux-pro', size: '768x768', count: 5, quality: 'high' } }),
    { model: 'flux-pro', size: '768x768', count: 2, quality: 'high' },
  )
  assert.deepEqual(
    resolve({ prefs: enabled(), nodeMeta: { model: 'old-model', size: '1024x1024', count: 2, quality: 'high' } }),
    { model: 'gpt-image-1', size: '1024x1024', count: 2, quality: 'high' },
  )
})

test('only missing metadata fields are filled from preferences (partial metadata)', () => {
  // Model exists on the node, the other three fields are absent -> filled.
  assert.deepEqual(
    resolve({ prefs: enabled({ model: 'flux-pro', size: '768x768', count: 4, quality: 'low' }), nodeMeta: { model: 'flux-pro' } }),
    { model: 'flux-pro', size: '768x768', count: 2, quality: 'low' },
  )
  // Size exists on the node, model missing -> model from prefs, size kept if
  // valid for that model, otherwise the model's first option (never last.size).
  assert.deepEqual(
    resolve({ prefs: enabled({ model: 'gpt-image-1', size: '1024x1536' }), nodeMeta: { size: '1536x1024' } }),
    { model: 'gpt-image-1', size: '1536x1024', count: 3, quality: 'high' },
  )
  assert.deepEqual(
    resolve({ prefs: enabled({ model: 'gpt-image-1' }), nodeMeta: { size: '768x768' } }),
    { model: 'gpt-image-1', size: '1024x1024', count: 3, quality: 'high' },
  )
})

test('metadata count / quality missing fill from prefs; present values win', () => {
  assert.deepEqual(
    resolve({ prefs: enabled({ count: 2, quality: 'low' }), nodeMeta: { count: 4, quality: 'auto' } }),
    { model: 'gpt-image-1', size: '1024x1536', count: 4, quality: 'auto' },
  )
  assert.deepEqual(
    resolve({ prefs: enabled({ count: 2, quality: 'low' }), nodeMeta: { count: '3' } }),
    { model: 'gpt-image-1', size: '1024x1536', count: 3, quality: 'low' },
  )
  assert.equal(resolve({ prefs: enabled(), nodeMeta: { count: 0 } }).count, 1)
  assert.equal(resolve({ prefs: enabled(), nodeMeta: { count: 'not-a-number' } }).count, 3)
  assert.equal(resolve({ prefs: enabled(), nodeMeta: { quality: 'ultra' } }).quality, 'ultra')
})

test('missing capabilities use the same defaults as normalizeModelCapabilities', () => {
  const bare = [{ model: 'bare' }]
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: enabled({ model: 'bare', size: 'bogus', count: 4, quality: 'high' }), items: bare, nodeMeta: {} }),
    { model: 'bare', size: '', count: 4, quality: 'high' },
  )
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: enabled({ model: 'bare', size: '1024x1536', count: 4, quality: 'high' }), items: bare, nodeMeta: {} }),
    { model: 'bare', size: '1024x1536', count: 4, quality: 'high' },
  )
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: null, items: bare, nodeMeta: {} }),
    { model: 'bare', size: '', count: 1, quality: 'auto' },
  )
})

test('malformed capabilities fall back field-by-field', () => {
  const odd = [{ model: 'odd', capabilities: { size_options: [{ value: 'x' }, { value: 'ok', label: 'ok' }, { value: 'bad', label: 7 }], max_n: 99 } }]
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: enabled({ model: 'odd', size: 'ok', count: 4, quality: 'high' }), items: odd, nodeMeta: {} }),
    { model: 'odd', size: 'ok', count: 4, quality: 'high' },
  )
  const noSizes = [{ model: 'nosize', capabilities: { size_options: [], max_n: 2 } }]
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: enabled({ model: 'nosize', size: 'bogus', count: 4 }), items: noSizes, nodeMeta: {} }),
    { model: 'nosize', size: '', count: 2, quality: 'high' },
  )
  // max_n is capped at 8 like the composable.
  const big = [{ model: 'big', capabilities: { size_options: [{ value: 's', label: 's' }], max_n: 99 } }]
  assert.equal(preferenceDefaultsForOpen({ prefs: enabled({ model: 'big', size: 's', count: 4 }), items: big, nodeMeta: {} }).count, 4)
})

test('empty / unusable catalogs return null instead of inventing defaults', () => {
  assert.equal(preferenceDefaultsForOpen({ prefs: enabled(), items: [], nodeMeta: {} }), null)
  assert.equal(preferenceDefaultsForOpen({ prefs: enabled(), items: null, nodeMeta: {} }), null)
  assert.equal(preferenceDefaultsForOpen({ prefs: enabled(), items: [{ model: '' }, {}], nodeMeta: {} }), null)
  assert.deepEqual(
    preferenceDefaultsForOpen({ prefs: enabled(), items: [{ model: '' }, ITEMS[1]], nodeMeta: {} }),
    { model: 'flux-pro', size: '1024x1024', count: 2, quality: 'high' },
  )
})

test('resolve is pure: it does not mutate prefs, items or node metadata', () => {
  const prefsValue = enabled({ quality: 'ultra', count: 9 })
  const items = JSON.parse(JSON.stringify(ITEMS))
  const nodeMeta = { model: 'flux-pro', size: '768x768' }
  const before = JSON.stringify({ prefsValue, items, nodeMeta })
  resolve({ prefs: prefsValue, items, nodeMeta })
  assert.equal(JSON.stringify({ prefsValue, items, nodeMeta }), before)
})

test('a stored preference flows end-to-end: success -> remember -> store -> resolve for a new node', () => {
  const uid = 'alice'
  writeCanvasGenerationPreferences({ useLast: true }, uid)
  const current = readCanvasGenerationPreferences(uid)
  const next = rememberCanvasGenerationSuccess(current, { model: 'flux-pro', size: '768x768', count: 2, quality: 'medium' })
  assert.equal(writeCanvasGenerationPreferences(next, uid), true)
  const reread = readCanvasGenerationPreferences(uid)
  assert.deepEqual(reread, { useLast: true, last: { model: 'flux-pro', size: '768x768', count: 2, quality: 'medium' } })
  assert.deepEqual(resolve({ prefs: reread }), { model: 'flux-pro', size: '768x768', count: 2, quality: 'medium' })
  // Toggle off: remembered params stay visible but are not applied.
  writeCanvasGenerationPreferences({ useLast: false, last: reread.last }, uid)
  const off = readCanvasGenerationPreferences(uid)
  assert.deepEqual(resolve({ prefs: off }), { model: 'gpt-image-1', size: '1024x1024', count: 1, quality: 'auto' })
  // Another account never sees alice's preference.
  assert.deepEqual(readCanvasGenerationPreferences('bob'), { useLast: false })
  assert.deepEqual(resolve({ prefs: readCanvasGenerationPreferences('bob') }), { model: 'gpt-image-1', size: '1024x1024', count: 1, quality: 'auto' })
})

console.log(`\nCanvas generation preferences: ${passed} tests passed`)
