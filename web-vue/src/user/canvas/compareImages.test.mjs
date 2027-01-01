// Node assertions for web-vue/src/user/canvas/compareImages.ts (Canvas 前后对比).
// Run from web-vue:  node src/user/canvas/compareImages.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const source = await readFile(path.join(here, 'compareImages.ts'), 'utf8')
const codeOnly = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')

// Pure helper contract: deterministic, no Vue / DOM / storage / network access.
assert.equal(/from ['"]vue['"]/.test(codeOnly), false, 'compare helper is pure: no Vue import')
assert.equal(/\b(document|window|localStorage|sessionStorage|fetch|XMLHttpRequest)\b/.test(codeOnly), false, 'compare helper touches no DOM / storage / network')
assert.equal(/Math\.random|Date\.now|new Date\(/.test(codeOnly), false, 'compare helper is deterministic (no clock / randomness)')

const bundle = await build({
  entryPoints: [path.join(here, 'compareImages.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const tools = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function image(id, url) {
  return { id, url }
}
function imageNode(images, primaryImageId) {
  return {
    id: 'node-1',
    type: 'image',
    title: '图片节点',
    position: { x: 0, y: 0 },
    width: 320,
    height: 240,
    metadata: { images, primaryImageId },
  }
}
const resolveWithOrigin = (url) => new URL(url, 'https://canvas.example').href

test('no node / non-image node / empty images -> unavailable, no before/after', () => {
  for (const node of [null, undefined, { type: 'text', metadata: { images: [image('a', '/a.png')] } }, { type: 'image', metadata: {} }, imageNode([], '')]) {
    const result = tools.selectCanvasCompare(node)
    assert.equal(result.available, false)
    assert.equal(result.reason, 'none')
    assert.equal(result.before, null)
    assert.equal(result.after, null)
    assert.equal(result.imageCount, 0)
    assert.equal(result.message, tools.CANVAS_COMPARE_MESSAGES.none)
  }
})

test('single image -> disabled with single hint, before is still the oldest image', () => {
  const result = tools.selectCanvasCompare(imageNode([image('a', '/images/a.png')], 'a'))
  assert.equal(result.available, false)
  assert.equal(result.reason, 'single')
  assert.deepEqual(result.before, { id: 'a', url: '/images/a.png', index: 0 })
  assert.equal(result.after, null)
  assert.equal(result.imageCount, 1)
  assert.equal(result.beforeSource, 'oldest')
  assert.equal(result.afterSource, 'none')
  assert.equal(result.message, tools.CANVAS_COMPARE_MESSAGES.single)
})

test('two images with a new primary -> before=oldest, after=primary', () => {
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
  ], 'b'))
  assert.equal(result.available, true)
  assert.equal(result.reason, 'available')
  assert.deepEqual(result.before, { id: 'a', url: '/images/a.png', index: 0 })
  assert.deepEqual(result.after, { id: 'b', url: '/images/b.png', index: 1 })
  assert.equal(result.beforeSource, 'oldest')
  assert.equal(result.afterSource, 'primary')
  assert.equal(result.imageCount, 2)
  assert.equal(result.message, tools.CANVAS_COMPARE_MESSAGES.available)
})

test('primary is the first image -> after is the newest distinct image', () => {
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
    image('c', '/images/c.png'),
  ], 'a'))
  assert.equal(result.available, true)
  assert.equal(result.before.id, 'a')
  assert.equal(result.before.index, 0)
  assert.equal(result.after.id, 'c')
  assert.equal(result.after.index, 2)
  assert.equal(result.afterSource, 'latest-distinct')
})

test('primary in the middle wins over newer images (after=current generated primary)', () => {
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
    image('c', '/images/c.png'),
  ], 'b'))
  assert.equal(result.before.id, 'a')
  assert.equal(result.after.id, 'b')
  assert.equal(result.after.index, 1)
  assert.equal(result.afterSource, 'primary')
})

test('missing / unknown primaryImageId is treated as the first image, then latest distinct', () => {
  for (const primary of ['', 'missing-id']) {
    const result = tools.selectCanvasCompare(imageNode([
      image('a', '/images/a.png'),
      image('b', '/images/b.png'),
      image('c', '/images/c.png'),
    ], primary))
    assert.equal(result.available, true)
    assert.equal(result.after.id, 'c')
    assert.equal(result.afterSource, 'latest-distinct')
  }
})

test('all image URLs identical -> disabled with same-url hint, even with several entries', () => {
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/same.png'),
    image('b', '/images/same.png'),
    image('c', '/images/same.png'),
  ], 'b'))
  assert.equal(result.available, false)
  assert.equal(result.reason, 'same-url')
  assert.equal(result.before.id, 'a')
  assert.equal(result.after, null)
  assert.equal(result.imageCount, 3)
  assert.equal(result.message, tools.CANVAS_COMPARE_MESSAGES.sameUrl)
})

test('primary is a duplicate of the original URL, but a distinct image exists -> fall back to it', () => {
  // [orig, new, orig-duplicate-as-primary]: the duplicate must not select itself.
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/orig.png'),
    image('b', '/images/new.png'),
    image('c', '/images/orig.png'),
  ], 'c'))
  assert.equal(result.available, true)
  assert.equal(result.before.id, 'a')
  assert.equal(result.after.id, 'b')
  assert.equal(result.after.index, 1)
  assert.equal(result.afterSource, 'latest-distinct')
})

test('newest entry duplicating the original is skipped in favour of a real earlier result', () => {
  // [orig, new, orig]: primary is the first image, the newest one is a copy of
  // the original -> the latest *distinct* image (index 1) is the useful after.
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/orig.png'),
    image('b', '/images/new.png'),
    image('c', '/images/orig.png'),
  ], 'a'))
  assert.equal(result.available, true)
  assert.equal(result.before.id, 'a')
  assert.equal(result.after.id, 'b')
  assert.equal(result.after.index, 1)
  assert.equal(result.afterSource, 'latest-distinct')
})

test('invalid / blank image entries are ignored and indices refer to valid images only', () => {
  const result = tools.selectCanvasCompare(imageNode([
    { id: 'blank', url: '   ' },
    null,
    { id: 'missing-url' },
    image('a', ' /images/a.png '),
    image('b', '/images/b.png'),
  ], 'b'))
  assert.equal(result.available, true)
  assert.equal(result.imageCount, 2)
  assert.deepEqual(result.before, { id: 'a', url: '/images/a.png', index: 0 })
  assert.deepEqual(result.after, { id: 'b', url: '/images/b.png', index: 1 })
})

test('resolveUrl canonicalises relative vs absolute URLs for equality and display', () => {
  const same = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', 'https://canvas.example/images/a.png'),
  ], 'b'), resolveWithOrigin)
  assert.equal(same.available, false)
  assert.equal(same.reason, 'same-url')
  assert.equal(same.before.url, 'https://canvas.example/images/a.png')

  const different = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
    image('c', 'https://canvas.example/images/c.png'),
  ], 'a'), resolveWithOrigin)
  assert.equal(different.available, true)
  assert.equal(different.after.url, 'https://canvas.example/images/c.png')
  assert.equal(different.afterSource, 'latest-distinct')
})

test('a throwing / empty resolver falls back to the raw URL instead of breaking comparison', () => {
  const thrower = () => { throw new Error('bad url') }
  const result = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
  ], 'b'), thrower)
  assert.equal(result.available, true)
  assert.equal(result.before.url, '/images/a.png')
  assert.equal(result.after.url, '/images/b.png')

  const empty = () => '   '
  const fallback = tools.selectCanvasCompare(imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
  ], 'b'), empty)
  assert.equal(fallback.available, true)
  assert.equal(fallback.after.url, '/images/b.png')
})

test('selection is stable and never mutates the node (same input -> deep-equal output)', () => {
  const node = imageNode([
    image('a', '/images/a.png'),
    image('b', '/images/b.png'),
    image('c', '/images/c.png'),
  ], 'b')
  const before = JSON.stringify(node)
  const first = tools.selectCanvasCompare(node)
  const second = tools.selectCanvasCompare(node)
  assert.deepEqual(first, second)
  assert.equal(JSON.stringify(node), before, 'node metadata is untouched')
  assert.notEqual(first.before, node.metadata.images[0], 'returned entries are copies, not aliases')
  assert.notEqual(first.after, node.metadata.images[1])
})

test('after-source labels explain how the generated-after image was chosen', () => {
  assert.equal(tools.compareAfterSourceLabel('primary'), '当前主图')
  assert.match(tools.compareAfterSourceLabel('latest-distinct'), /最新一张/)
  assert.equal(tools.compareAfterSourceLabel('none'), '—')
})

test('clampCompareSplit keeps whole percents in [0, 100] and defaults invalid input to 50', () => {
  assert.equal(tools.clampCompareSplit(0), 0)
  assert.equal(tools.clampCompareSplit(100), 100)
  assert.equal(tools.clampCompareSplit(33.6), 34)
  assert.equal(tools.clampCompareSplit(-5), 0)
  assert.equal(tools.clampCompareSplit(150), 100)
  assert.equal(tools.clampCompareSplit('42'), 42)
  assert.equal(tools.clampCompareSplit(''), 50)
  assert.equal(tools.clampCompareSplit(null), 50)
  assert.equal(tools.clampCompareSplit(undefined), 50)
  assert.equal(tools.clampCompareSplit(Number.NaN), 50)
  assert.equal(tools.clampCompareSplit(Number.POSITIVE_INFINITY), 50)
  assert.equal(tools.clampCompareSplit('abc'), 50)
})

test('compareSplitClipPath exposes before on the left and after on the right', () => {
  assert.equal(tools.compareSplitClipPath(0), 'inset(0 100% 0 0)')
  assert.equal(tools.compareSplitClipPath(25), 'inset(0 75% 0 0)')
  assert.equal(tools.compareSplitClipPath(50), 'inset(0 50% 0 0)')
  assert.equal(tools.compareSplitClipPath(100), 'inset(0 0% 0 0)')
  assert.equal(tools.compareSplitClipPath(150), 'inset(0 0% 0 0)')
  assert.equal(tools.compareSplitClipPath(-10), 'inset(0 100% 0 0)')
  assert.equal(tools.compareSplitClipPath('bad'), 'inset(0 50% 0 0)')
})

console.log(`\nCanvas compare assertions passed (${passed} tests)`)
