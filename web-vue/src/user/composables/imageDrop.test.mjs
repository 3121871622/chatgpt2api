// Pure helper assertions for the page-wide image drop wiring.
// Run from web-vue:
//   node src/user/composables/imageDrop.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = path.dirname(fileURLToPath(import.meta.url))
const helperPath = path.join(here, 'imageDrop.ts')

const bundle = await build({
  entryPoints: [helperPath],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const drop = await import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].text).toString('base64')}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function file(name, type, content = 'x', lastModified = 1700000000123) {
  return new File([content], name, { type, lastModified })
}
function image(name, type = 'image/png', content = 'img') {
  return file(name, type, content)
}

// ------------------------------------------------------------------ drag gate
test('isImageDragEvent only accepts transfers carrying Files', () => {
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: ['Files'] } }), true)
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: ['text/plain', 'Files'] } }), true)
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: ['files'] } }), true)
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: ['text/plain'] } }), false)
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: ['text/html', 'text/uri-list'] } }), false)
  assert.equal(drop.isImageDragEvent({ dataTransfer: { types: [] } }), false)
  assert.equal(drop.isImageDragEvent({ dataTransfer: null }), false)
  assert.equal(drop.isImageDragEvent({}), false)
  assert.equal(drop.isImageDragEvent(null), false)
  assert.equal(drop.isImageDragEvent(undefined), false)
})

// ------------------------------------------------------------ accept + order
test('collectImageFiles keeps supported image/* files in drop order', () => {
  const files = [
    image('a.png', 'image/png'),
    image('b.jpg', 'image/jpeg'),
    image('c.webp', 'image/webp'),
    image('d.gif', 'image/gif'),
  ]
  const result = drop.collectImageFiles(files, { maxFiles: 10 })
  assert.deepEqual(result.accepted.map((item) => item.name), ['a.png', 'b.jpg', 'c.webp', 'd.gif'])
  assert.deepEqual(result.rejected, [])
  assert.equal(result.overflow, 0)
  assert.equal(result.limit, 10)
})

test('collectImageFiles handles null, undefined and empty inputs without throwing', () => {
  for (const input of [null, undefined, [], Object.assign([], { length: 0 })]) {
    const result = drop.collectImageFiles(input)
    assert.deepEqual(result.accepted, [])
    assert.deepEqual(result.rejected, [])
    assert.equal(result.overflow, 0)
  }
})

test('collectImageFiles rejects non-images and non-accepted image formats', () => {
  const result = drop.collectImageFiles([
    image('notes.txt', 'text/plain'),
    image('doc.pdf', 'application/pdf'),
    image('vector.svg', 'image/svg+xml'),
    image('photo.avif', 'image/avif'),
    image('ok.png', 'image/png'),
  ])
  assert.deepEqual(result.accepted.map((item) => item.name), ['ok.png'])
  assert.deepEqual(result.rejected.map((item) => item.name), ['notes.txt', 'doc.pdf', 'vector.svg', 'photo.avif'])
  assert.ok(result.rejected.every((item) => item.reason === 'type'))
  assert.ok(result.rejected[0].message.includes('不是支持的图片格式'))
  assert.ok(result.rejected[0].message.includes('PNG / JPG / WebP / GIF'))
})

test('collectImageFiles uses the extension as a MIME fallback and normalises the File', () => {
  const blank = file('Photo.PNG', '', 'png-bytes', 1700000000001)
  const octet = file('scan.JPEG', 'application/octet-stream', 'jpeg-bytes', 1700000000002)
  const result = drop.collectImageFiles([blank, octet], { maxFiles: 5 })
  assert.deepEqual(result.accepted.map((item) => item.name), ['Photo.PNG', 'scan.JPEG'])
  assert.equal(result.accepted[0].type, 'image/png')
  assert.equal(result.accepted[1].type, 'image/jpeg')
  assert.equal(result.accepted[0].lastModified, 1700000000001)
  assert.equal(result.accepted[0].size, blank.size)
  assert.equal(result.accepted[1].size, octet.size)
  assert.equal(result.accepted[0].size, 'png-bytes'.length)
  assert.equal(result.accepted[1].size, 'jpeg-bytes'.length)
})

test('collectImageFiles accepts the legacy image/jpg alias and rewrites it to image/jpeg', () => {
  const legacy = image('legacy.jpg', 'image/jpg')
  const result = drop.collectImageFiles([legacy])
  assert.equal(result.accepted.length, 1)
  assert.equal(result.accepted[0].type, 'image/jpeg')
})

test('collectImageFiles does not trust an image extension when the declared MIME is not an image', () => {
  const spoofed = image('fake.png', 'text/plain')
  const result = drop.collectImageFiles([spoofed])
  assert.equal(result.accepted.length, 0)
  assert.equal(result.rejected[0].reason, 'type')
})

test('empty files and dropped folders are rejected with readable notices', () => {
  const empty = image('empty.png', 'image/png', '')
  const folder = image('folder.png', 'image/png', 'not-a-folder')
  const result = drop.collectImageFiles([empty, folder], { directories: ['folder.png'] })
  assert.equal(result.accepted.length, 0)
  assert.deepEqual(result.rejected.map((item) => item.reason), ['empty', 'directory'])
  assert.ok(result.rejected[0].message.includes('空文件'))
  assert.ok(result.rejected[1].message.includes('文件夹'))
})

test('oversize files are rejected before they reach an upload path', () => {
  const limit = 1024 * 1024
  const big = image('big.png', 'image/png', 'x'.repeat(limit + 1))
  const ok = image('ok.png', 'image/png', 'ok')
  const result = drop.collectImageFiles([big, ok], { maxBytes: limit })
  assert.deepEqual(result.accepted.map((item) => item.name), ['ok.png'])
  assert.equal(result.rejected.length, 1)
  assert.equal(result.rejected[0].reason, 'size')
  assert.ok(result.rejected[0].message.includes('超过 1MB'))
  assert.equal(drop.IMAGE_DROP_MAX_BYTES, 50 * 1024 * 1024)
})

// ----------------------------------------------------------- limits + notices
test('single-image entries take the first valid image and report the overflow', () => {
  const result = drop.collectImageFiles([
    image('bad.txt', 'text/plain'),
    image('first.png', 'image/png'),
    image('second.png', 'image/png'),
    image('third.png', 'image/png'),
  ], { maxFiles: 1 })
  assert.deepEqual(result.accepted.map((item) => item.name), ['first.png'])
  assert.equal(result.overflow, 2)
  assert.equal(result.limit, 1)
  assert.deepEqual(result.rejected.map((item) => item.name), ['bad.txt'])
  const notice = drop.describeImageDropResult(result)
  assert.ok(notice.includes('notes.txt') === false)
  assert.ok(notice.includes('bad.txt 不是支持的图片格式'))
  assert.ok(notice.includes('一次只能载入 1 张图片，已使用第一张，忽略其余 2 张'))
})

test('multi-reference entries accept only the remaining slots', () => {
  const result = drop.collectImageFiles([
    image('1.png', 'image/png'),
    image('2.png', 'image/png'),
    image('3.png', 'image/png'),
    image('4.png', 'image/png'),
  ], { maxFiles: 2 })
  assert.deepEqual(result.accepted.map((item) => item.name), ['1.png', '2.png'])
  assert.equal(result.overflow, 2)
  assert.equal(result.limit, 2)
  assert.ok(drop.describeImageDropResult(result).includes('最多还能添加 2 张，已忽略 2 张'))
})

test('a full entry (zero remaining slots) accepts nothing and reports every valid image as overflow', () => {
  const result = drop.collectImageFiles([image('1.png'), image('2.png'), image('bad.txt', 'text/plain')], { maxFiles: 0 })
  assert.equal(result.accepted.length, 0)
  assert.equal(result.overflow, 2)
  assert.equal(result.rejected.length, 1)
  assert.equal(result.limit, 0)
})

test('directories from DataTransferItem entries are detected without relying on File type', () => {
  const fakeTransfer = {
    items: [
      { kind: 'file', webkitGetAsEntry: () => ({ isDirectory: true, name: 'assets' }) },
      { kind: 'file', webkitGetAsEntry: () => ({ isDirectory: false, name: 'a.png' }) },
      { kind: 'string', webkitGetAsEntry: () => ({ isDirectory: true, name: 'not-a-file' }) },
      { kind: 'file', webkitGetAsEntry: () => { throw new Error('locked') } },
    ],
  }
  assert.deepEqual(drop.directoryNamesFromTransfer(fakeTransfer), ['assets'])
  assert.deepEqual(drop.directoryNamesFromTransfer(null), [])
})

test('accept list, maxFiles and maxBytes are configurable per view', () => {
  const result = drop.collectImageFiles([image('a.png'), image('b.webp', 'image/webp')], {
    acceptedTypes: ['image/webp'],
    maxFiles: 3,
    maxBytes: 10,
  })
  assert.deepEqual(result.accepted.map((item) => item.name), ['b.webp'])
  assert.equal(result.rejected[0].name, 'a.png')
  assert.equal(result.rejected[0].reason, 'type')
  assert.equal(drop.collectImageFiles([], { maxFiles: undefined }).limit, 1)
  assert.equal(drop.collectImageFiles([], { maxFiles: -3 }).limit, 0)
})

console.log(`\nPASS ${passed} imageDrop tests`)
