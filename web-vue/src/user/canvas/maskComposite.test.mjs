// Node assertions for web-vue/src/user/canvas/maskComposite.ts
// (Canvas 局部重绘 local strict alpha-lock composite).
// Run from web-vue:  node src/user/canvas/maskComposite.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const source = await readFile(path.join(here, 'maskComposite.ts'), 'utf8')
const codeOnly = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
assert.equal(/from ['"]vue['"]/.test(codeOnly), false, 'mask composite helper is pure: no Vue import')
assert.equal(/\b(document|window|localStorage|sessionStorage|fetch|XMLHttpRequest|Image|HTMLCanvasElement)\b/.test(codeOnly), false, 'mask composite helper touches no DOM / storage / network')
assert.equal(/Math\.random|Date\.now|new Date\(/.test(codeOnly), false, 'mask composite helper is deterministic (no clock / randomness)')

const bundle = await build({
  entryPoints: [path.join(here, 'maskComposite.ts')],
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

function px(r, g, b, a = 255) {
  return [r, g, b, a]
}
function makeImage(width, height, pixels) {
  assert.equal(pixels.length, width * height, 'test fixture pixel count')
  const data = new Uint8ClampedArray(width * height * 4)
  for (let i = 0; i < pixels.length; i += 1) data.set(pixels[i], i * 4)
  return { data, width, height }
}
function solid(width, height, [r, g, b, a = 255]) {
  return makeImage(width, height, Array.from({ length: width * height }, () => [r, g, b, a]))
}
function pixelsOf(image) {
  const out = []
  for (let i = 0; i < image.width * image.height; i += 1) {
    out.push(Array.from(image.data.slice(i * 4, i * 4 + 4)))
  }
  return out
}
function expectCode(fn, code, label) {
  assert.throws(fn, (error) => {
    assert.equal(error.name, 'MaskCompositeError', `${label}: error is MaskCompositeError`)
    assert.equal(error.code, code, `${label}: error code`)
    return true
  }, label)
}

// ---------------------------------------------------------- alpha lock rules

test('alpha=255 keeps the original pixels byte-for-byte (RGB and alpha)', () => {
  const original = makeImage(2, 1, [px(200, 10, 30, 255), px(10, 220, 40, 180)])
  const generated = makeImage(2, 1, [px(0, 0, 255, 255), px(255, 255, 0, 128)])
  const mask = solid(2, 1, [255, 255, 255, 255])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.equal(result.width, 2)
  assert.equal(result.height, 1)
  assert.deepEqual(pixelsOf(result), pixelsOf(original))
  assert.deepEqual(result.stats, {
    width: 2,
    height: 1,
    totalPixels: 2,
    repaintPixels: 0,
    protectedPixels: 2,
    featherPixels: 0,
    maskAreaPixels: 0,
    maskAreaRatio: 0,
  })
})

test('alpha=0 takes the generated pixels byte-for-byte (RGB and alpha)', () => {
  const original = makeImage(2, 1, [px(200, 10, 30, 255), px(10, 220, 40, 180)])
  const generated = makeImage(2, 1, [px(0, 0, 255, 255), px(255, 255, 0, 128)])
  const mask = solid(2, 1, [255, 255, 255, 0])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.deepEqual(pixelsOf(result), pixelsOf(generated))
  assert.equal(result.stats.repaintPixels, 2)
  assert.equal(result.stats.protectedPixels, 0)
  assert.equal(result.stats.featherPixels, 0)
  assert.equal(result.stats.maskAreaPixels, 2)
  assert.equal(result.stats.maskAreaRatio, 1)
})

test('semi-transparent alpha linearly blends RGB (out = round((orig*a + gen*(255-a))/255))', () => {
  const original = makeImage(1, 1, [px(200, 100, 50, 255)])
  const generated = makeImage(1, 1, [px(0, 200, 250, 255)])
  const mask = makeImage(1, 1, [px(255, 255, 255, 128)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  // R: (200*128 + 0*127)/255 = 100.392 -> 100
  // G: (100*128 + 200*127)/255 = 149.804 -> 150
  // B: (50*128 + 250*127)/255 = 149.608 -> 150
  assert.deepEqual(pixelsOf(result), [px(100, 150, 150, 255)])
  assert.equal(result.stats.featherPixels, 1)
  assert.equal(result.stats.repaintPixels, 0)
  assert.equal(result.stats.protectedPixels, 0)
  assert.equal(result.stats.maskAreaPixels, 1)
})

test('alpha also blends linearly for transparent originals/results (alpha=255/0 still exact)', () => {
  const original = makeImage(3, 1, [px(255, 0, 0, 100), px(255, 0, 0, 100), px(255, 0, 0, 100)])
  const generated = makeImage(3, 1, [px(0, 0, 255, 200), px(0, 0, 255, 200), px(0, 0, 255, 200)])
  const mask = makeImage(3, 1, [px(255, 255, 255, 255), px(255, 255, 255, 128), px(255, 255, 255, 0)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.deepEqual(pixelsOf(result), [
    px(255, 0, 0, 100),
    px(128, 0, 127, 150), // R=(255*128)/255=128; B=(255*127)/255=127; A=(100*128+200*127)/255=149.80 -> 150
    px(0, 0, 255, 200),
  ])
  assert.equal(result.stats.repaintPixels, 1)
  assert.equal(result.stats.featherPixels, 1)
  assert.equal(result.stats.protectedPixels, 1)
})

test('alpha=1 and alpha=254 stay on the correct side of the linear ramp (no hard-threshold shortcut)', () => {
  const original = makeImage(2, 1, [px(0, 0, 0, 255), px(0, 0, 0, 255)])
  const generated = makeImage(2, 1, [px(255, 255, 255, 255), px(255, 255, 255, 255)])
  const mask = makeImage(2, 1, [px(0, 0, 0, 1), px(0, 0, 0, 254)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.deepEqual(pixelsOf(result), [
    px(254, 254, 254, 255), // a=1 keeps 1/255 of the original -> generated dominates (254)
    px(1, 1, 1, 255), // a=254 keeps 254/255 of the original -> original dominates (1)
  ])
  assert.equal(result.stats.featherPixels, 2)
  assert.equal(result.stats.repaintPixels, 0)
  assert.equal(result.stats.protectedPixels, 0)
})

// --------------------------------------------------- black / white mask rules

test('mask RGB never decides the lock: opaque black still keeps, transparent white still repaints', () => {
  const original = makeImage(2, 1, [px(200, 100, 50, 255), px(20, 40, 60, 255)])
  const generated = makeImage(2, 1, [px(1, 2, 3, 255), px(250, 251, 252, 255)])
  // Pixel 0: opaque BLACK mask -> protected. Pixel 1: transparent WHITE -> repaint.
  const mask = makeImage(2, 1, [px(0, 0, 0, 255), px(255, 255, 255, 0)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.deepEqual(pixelsOf(result), [px(200, 100, 50, 255), px(250, 251, 252, 255)])
  assert.equal(result.stats.protectedPixels, 1)
  assert.equal(result.stats.repaintPixels, 1)
})

test('swapping mask RGB (black <-> white) with alpha unchanged never changes the output', () => {
  const original = makeImage(2, 1, [px(200, 100, 50, 255), px(20, 40, 60, 255)])
  const generated = makeImage(2, 1, [px(1, 2, 3, 255), px(250, 251, 252, 255)])
  const whiteOpaqueBlackTransparent = makeImage(2, 1, [px(255, 255, 255, 255), px(0, 0, 0, 0)])
  const blackOpaqueWhiteTransparent = makeImage(2, 1, [px(0, 0, 0, 255), px(255, 255, 255, 0)])
  const resultWhite = tools.compositeMaskedImage({ original, mask: whiteOpaqueBlackTransparent, generated })
  const resultBlack = tools.compositeMaskedImage({ original, mask: blackOpaqueWhiteTransparent, generated })
  assert.deepEqual(pixelsOf(resultWhite), pixelsOf(resultBlack))
  assert.deepEqual(pixelsOf(resultWhite), [px(200, 100, 50, 255), px(250, 251, 252, 255)])
})

test('flipping alpha (black/white mask swapped) flips protection, never the alpha semantics', () => {
  const original = makeImage(2, 1, [px(200, 100, 50, 255), px(20, 40, 60, 255)])
  const generated = makeImage(2, 1, [px(1, 2, 3, 255), px(250, 251, 252, 255)])
  // Opened mask: [transparent white, opaque black] -> [repaint, keep]
  const openMask = makeImage(2, 1, [px(255, 255, 255, 0), px(0, 0, 0, 255)])
  const openResult = tools.compositeMaskedImage({ original, mask: openMask, generated })
  assert.deepEqual(pixelsOf(openResult), [px(1, 2, 3, 255), px(20, 40, 60, 255)])
  // Swapped black/white: [opaque white, transparent black] -> [keep, repaint]
  const swappedMask = makeImage(2, 1, [px(255, 255, 255, 255), px(0, 0, 0, 0)])
  const swappedResult = tools.compositeMaskedImage({ original, mask: swappedMask, generated })
  assert.deepEqual(pixelsOf(swappedResult), [px(200, 100, 50, 255), px(250, 251, 252, 255)])
})

// ------------------------------------------------------------- per-pixel lock

test('per-pixel pattern: only transparent mask pixels change, neighbours are untouched', () => {
  const original = makeImage(2, 2, [px(10, 10, 10), px(20, 20, 20), px(30, 30, 30), px(40, 40, 40)])
  const generated = makeImage(2, 2, [px(200, 200, 200), px(210, 210, 210), px(220, 220, 220), px(230, 230, 230)])
  // Only bottom-right is transparent (repaint); other three are opaque (keep).
  const mask = makeImage(2, 2, [px(255, 255, 255, 255), px(0, 0, 0, 255), px(0, 0, 0, 255), px(255, 255, 255, 0)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.equal(result.data.length, 16)
  assert.deepEqual(pixelsOf(result), [
    px(10, 10, 10, 255),
    px(20, 20, 20, 255),
    px(30, 30, 30, 255),
    px(230, 230, 230, 255),
  ])
  assert.equal(result.stats.totalPixels, 4)
  assert.equal(result.stats.protectedPixels, 3)
  assert.equal(result.stats.repaintPixels, 1)
  assert.equal(result.stats.maskAreaPixels, 1)
  assert.equal(result.stats.maskAreaRatio, 0.25)
})

// ------------------------------------------------------------------ resizing

test('original is resampled to the generated result size (bilinear) when dimensions differ', () => {
  // Original 2x1 [red, blue], mask 2x1 fully opaque, generated 4x1 green.
  const original = makeImage(2, 1, [px(255, 0, 0, 255), px(0, 0, 255, 255)])
  const mask = makeImage(2, 1, [px(255, 255, 255, 255), px(255, 255, 255, 255)])
  const generated = solid(4, 1, [0, 255, 0, 255])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.equal(result.width, 4)
  assert.equal(result.height, 1)
  // source x positions for 2 -> 4: -0.25(clamp 0), 0.25, 0.75, 1.25(clamp 1)
  assert.deepEqual(pixelsOf(result), [
    px(255, 0, 0, 255),
    px(191, 0, 64, 255), // 0.75*red + 0.25*blue
    px(64, 0, 191, 255), // 0.25*red + 0.75*blue
    px(0, 0, 255, 255),
  ])
  assert.equal(result.stats.protectedPixels, 4)
})

test('mask alpha is resampled to the result size, keeping the feathered ramp and lock semantics', () => {
  // Original/generated 4x1, mask 2x1 alpha [0, 255] -> alpha [0, 64, 191, 255].
  const original = solid(4, 1, [100, 0, 0, 255])
  const generated = solid(4, 1, [0, 0, 100, 255])
  const mask = makeImage(2, 1, [px(255, 255, 255, 0), px(255, 255, 255, 255)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.equal(result.width, 4)
  assert.equal(result.height, 1)
  assert.deepEqual(pixelsOf(result), [
    px(0, 0, 100, 255), // a=0 -> generated
    px(25, 0, 75, 255), // a=64: R=round(100*64/255)=25, B=round(100*191/255)=75
    px(75, 0, 25, 255), // a=191
    px(100, 0, 0, 255), // a=255 -> original
  ])
  assert.equal(result.stats.repaintPixels, 1)
  assert.equal(result.stats.featherPixels, 2)
  assert.equal(result.stats.protectedPixels, 1)
  assert.equal(result.stats.maskAreaPixels, 3)
  assert.equal(result.stats.maskAreaRatio, 0.75)
})

test('generated result at a different size defines the output size when repaint area is fully transparent', () => {
  // Original/mask 1x1; generated 3x2 with distinct pixels.
  const original = makeImage(1, 1, [px(10, 20, 30, 255)])
  const mask = makeImage(1, 1, [px(255, 255, 255, 0)])
  const generatedPixels = [
    px(1, 2, 3), px(4, 5, 6), px(7, 8, 9),
    px(10, 11, 12), px(13, 14, 15), px(16, 17, 18),
  ]
  const generated = makeImage(3, 2, generatedPixels)
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.equal(result.width, 3)
  assert.equal(result.height, 2)
  assert.deepEqual(pixelsOf(result), generatedPixels)
  assert.equal(result.stats.totalPixels, 6)
  assert.equal(result.stats.repaintPixels, 6)
})

test('an explicit width/height target resamples generated pixels too (all inputs fit the target)', () => {
  const original = makeImage(1, 1, [px(255, 0, 0, 255)])
  const mask = makeImage(1, 1, [px(255, 255, 255, 0)]) // repaint
  const generated = makeImage(2, 1, [px(0, 0, 0, 255), px(255, 255, 255, 255)])
  const result = tools.compositeMaskedImage({ original, mask, generated, width: 1, height: 1 })
  assert.equal(result.width, 1)
  assert.equal(result.height, 1)
  // Bilinear centre of [black, white] = 127.5 -> 128.
  assert.deepEqual(pixelsOf(result), [px(128, 128, 128, 255)])
})

test('1px / non-square / edge pixels do not bleed into neighbours or fade at the border', () => {
  const original = makeImage(3, 1, [px(255, 0, 0), px(0, 255, 0), px(0, 0, 255)])
  const generated = makeImage(3, 1, [px(1, 1, 1), px(2, 2, 2), px(3, 3, 3)])
  // Opaque mask reaches both borders; only the centre is transparent.
  const mask = makeImage(3, 1, [px(255, 255, 255, 255), px(255, 255, 255, 0), px(255, 255, 255, 255)])
  const result = tools.compositeMaskedImage({ original, mask, generated })
  assert.deepEqual(pixelsOf(result), [
    px(255, 0, 0, 255),
    px(2, 2, 2, 255),
    px(0, 0, 255, 255),
  ])
  // A 1x1 composite works without index bleed.
  const tiny = tools.compositeMaskedImage({
    original: makeImage(1, 1, [px(7, 8, 9, 255)]),
    mask: makeImage(1, 1, [px(0, 0, 0, 255)]),
    generated: makeImage(1, 1, [px(99, 98, 97, 255)]),
  })
  assert.deepEqual(pixelsOf(tiny), [px(7, 8, 9, 255)])
  assert.equal(tiny.data.length, 4)
})

// ------------------------------------------------------------ validation/copy

test('invalid pixels fail loudly with specific MaskCompositeError codes', () => {
  const ok = solid(1, 1, [1, 2, 3, 255])
  expectCode(() => tools.compositeMaskedImage({ original: { ...ok, data: new Uint8ClampedArray(3) }, mask: ok, generated: ok }), 'invalid-original', 'short original data')
  expectCode(() => tools.compositeMaskedImage({ original: { ...ok, width: 0 }, mask: ok, generated: ok }), 'invalid-original', 'zero-width original')
  expectCode(() => tools.compositeMaskedImage({ original: null, mask: ok, generated: ok }), 'invalid-original', 'missing original')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: { ...ok, width: 2 }, generated: ok }), 'invalid-mask', 'mask dims/data mismatch')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: ok, generated: { ...ok, height: 1.5 } }), 'invalid-generated', 'fractional generated height')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: ok, generated: ok, width: 0 }), 'invalid-target', 'zero target width')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: ok, generated: ok, height: -2 }), 'invalid-target', 'negative target height')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: ok, generated: ok, width: 1.2 }), 'invalid-target', 'fractional target')
  expectCode(() => tools.compositeMaskedImage({ original: ok, mask: ok, generated: ok, width: tools.MASK_COMPOSITE_MAX_SIDE + 1 }), 'invalid-target', 'oversized target')
})

test('resampleRgba / resampleMaskAlpha validate inputs, return independent buffers and never mutate the source', () => {
  const sourceImage = makeImage(1, 1, [px(10, 20, 30, 40)])
  const copy = tools.resampleRgba(sourceImage, 1, 1)
  assert.deepEqual(pixelsOf(copy), [px(10, 20, 30, 40)])
  assert.notEqual(copy.data, sourceImage.data)
  copy.data[0] = 99
  assert.equal(sourceImage.data[0], 10, 'returned buffer is independent from the source')

  const alpha = tools.resampleMaskAlpha(sourceImage, 1, 1)
  assert.deepEqual(Array.from(alpha), [40])
  assert.throws(() => tools.resampleRgba({ ...sourceImage, data: new Uint8ClampedArray(2) }, 1, 1), (error) => error.code === 'invalid-source')

  const before = Array.from(sourceImage.data)
  tools.resampleRgba(sourceImage, 2, 2)
  tools.resampleMaskAlpha(sourceImage, 3, 2)
  assert.deepEqual(Array.from(sourceImage.data), before, 'inputs are never mutated')
})

test('compositeMaskedImage never mutates original / mask / generated buffers', () => {
  const original = makeImage(2, 1, [px(200, 10, 30, 255), px(10, 220, 40, 255)])
  const generated = makeImage(2, 1, [px(0, 0, 255, 255), px(255, 255, 0, 255)])
  const mask = makeImage(2, 1, [px(255, 255, 255, 255), px(255, 255, 255, 0)])
  const snapshot = [original, mask, generated].map((image) => Array.from(image.data))
  const result = tools.compositeMaskedImage({ original, mask, generated })
  ;[original, mask, generated].forEach((image, index) => {
    assert.deepEqual(Array.from(image.data), snapshot[index])
  })
  assert.notEqual(result.data, original.data)
  assert.notEqual(result.data, generated.data)
  assert.notEqual(result.data, mask.data)
})

// ---------------------------------------------------------------- audit trail

test('buildMaskCompositeAudit records strictness, source, mask area and uploaded result URLs', () => {
  const original = makeImage(2, 1, [px(1, 2, 3), px(4, 5, 6)])
  const generated = makeImage(2, 1, [px(7, 8, 9), px(10, 11, 12)])
  const mask = makeImage(2, 1, [px(255, 255, 255, 0), px(255, 255, 255, 255)])
  const composed = tools.compositeMaskedImage({ original, mask, generated })
  const audit = tools.buildMaskCompositeAudit({
    at: '2027-01-02T00:00:00.000Z',
    sourceImageId: 'img-src',
    sourceUrl: 'https://canvas.example/images/src.png',
    originalWidth: 2,
    originalHeight: 1,
    maskWidth: 2,
    maskHeight: 1,
    stats: composed.stats,
    outputUrls: [' /images/locked-1.png ', '', null, '/images/locked-2.png'],
  })
  assert.equal(audit.strictComposite, true)
  assert.equal(audit.source, 'canvas-mask')
  assert.equal(audit.algorithm, 'mask-alpha-lock-bilinear')
  assert.equal(audit.at, '2027-01-02T00:00:00.000Z')
  assert.equal(audit.sourceImageId, 'img-src')
  assert.equal(audit.sourceUrl, 'https://canvas.example/images/src.png')
  assert.equal(audit.originalWidth, 2)
  assert.equal(audit.originalHeight, 1)
  assert.equal(audit.maskWidth, 2)
  assert.equal(audit.maskHeight, 1)
  assert.equal(audit.resultWidth, 2)
  assert.equal(audit.resultHeight, 1)
  assert.equal(audit.resultCount, 2)
  assert.deepEqual(audit.outputUrls, ['/images/locked-1.png', '/images/locked-2.png'])
  assert.equal(audit.totalPixels, 2)
  assert.equal(audit.repaintPixels, 1)
  assert.equal(audit.protectedPixels, 1)
  assert.equal(audit.featherPixels, 0)
  assert.equal(audit.maskAreaPixels, 1)
  assert.equal(audit.maskAreaRatio, 0.5)
  // Pure JSON so it can be persisted in canvas metadata.
  assert.deepEqual(JSON.parse(JSON.stringify(audit)), audit)
})

test('audit builder clamps invalid numbers and rounds the mask-area ratio', () => {
  const audit = tools.buildMaskCompositeAudit({
    at: 'now',
    sourceImageId: 'id',
    sourceUrl: '/images/a.png',
    originalWidth: 3,
    originalHeight: 2,
    maskWidth: 3,
    maskHeight: 2,
    stats: {
      width: 3,
      height: 2,
      totalPixels: 6,
      repaintPixels: 1,
      protectedPixels: 3,
      featherPixels: 1,
      maskAreaPixels: 2,
      maskAreaRatio: 2 / 6,
    },
    outputUrls: ['/images/one.png'],
  })
  assert.equal(audit.maskAreaPixels, 2)
  assert.equal(audit.maskAreaRatio, 0.333333)
  assert.equal(audit.resultCount, 1)
  const empty = tools.buildMaskCompositeAudit({
    at: '',
    sourceImageId: '',
    sourceUrl: '',
    originalWidth: 0,
    originalHeight: Number.NaN,
    maskWidth: -1,
    maskHeight: 1,
    stats: { width: 0, height: 0, totalPixels: 0, repaintPixels: 0, protectedPixels: 0, featherPixels: 0, maskAreaPixels: 0, maskAreaRatio: 0 },
    outputUrls: [],
  })
  assert.equal(empty.maskAreaRatio, 0)
  assert.equal(empty.resultCount, 0)
  assert.equal(empty.originalWidth, 0)
  assert.equal(empty.originalHeight, 0)
})

console.log(`\nCanvas mask composite assertions passed (${passed} tests)`)
