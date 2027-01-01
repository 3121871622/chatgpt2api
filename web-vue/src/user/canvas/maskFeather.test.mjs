// Runnable assertions for web-vue/src/user/canvas/maskFeather.ts.
// Run from web-vue:  node src/user/canvas/maskFeather.test.mjs
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'maskFeather.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const feather = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

/** Build a binary alpha mask: 0 where `repaint(x, y)` is true, else 255. */
function makeAlpha(width, height, repaint) {
  const alpha = new Uint8ClampedArray(width * height)
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      alpha[y * width + x] = repaint(x, y) ? 0 : 255
    }
  }
  return alpha
}

function countPartial(alpha) {
  let count = 0
  for (const value of alpha) if (value > 0 && value < 255) count += 1
  return count
}

// --------------------------------------------------------------- clamp/contract
test('feather constants: 0..24 px, integer step', () => {
  assert.equal(feather.MASK_FEATHER_MIN, 0)
  assert.equal(feather.MASK_FEATHER_MAX, 24)
  assert.equal(feather.MASK_FEATHER_STEP, 1)
})

test('clampMaskFeather keeps integers in [0, 24] and rejects junk', () => {
  assert.equal(feather.clampMaskFeather(0), 0)
  assert.equal(feather.clampMaskFeather(24), 24)
  assert.equal(feather.clampMaskFeather(25), 24)
  assert.equal(feather.clampMaskFeather(-3), 0)
  assert.equal(feather.clampMaskFeather(12.6), 13)
  assert.equal(feather.clampMaskFeather('18'), 18)
  assert.equal(feather.clampMaskFeather('nope'), 0)
  assert.equal(feather.clampMaskFeather(Number.NaN), 0)
  assert.equal(feather.clampMaskFeather(Number.POSITIVE_INFINITY), 0)
  assert.equal(feather.clampMaskFeather(null), 0)
  assert.equal(feather.clampMaskFeather(undefined), 0)
})

test('feather=0 returns an exact, independent copy of the alpha', () => {
  const alpha = makeAlpha(13, 7, (x, y) => x > 2 && x < 9 && y >= 2 && y < 5)
  alpha[3] = 128
  alpha[0] = 17
  const before = Array.from(alpha)
  const result = feather.featherMaskAlpha(alpha, 13, 7, 0)
  assert.notEqual(result, alpha)
  assert.deepEqual(Array.from(result), before)
  assert.deepEqual(Array.from(alpha), before, 'the input is never mutated')
})

test('featherMaskAlpha validates the buffer shape', () => {
  assert.throws(() => feather.featherMaskAlpha(new Uint8ClampedArray(3), 2, 2, 4), RangeError)
  assert.throws(() => feather.featherMaskAlpha(new Uint8ClampedArray(8), -1, 8, 4), RangeError)
})

// --------------------------------------------------------------- uniform masks
test('fully transparent mask stays fully transparent (r=4 and r=24)', () => {
  for (const radius of [4, 24]) {
    const out = feather.featherMaskAlpha(new Uint8ClampedArray(41 * 17), 41, 17, radius)
    assert.equal(out.length, 41 * 17)
    assert.ok(out.every((value) => value === 0), `r=${radius} must stay 0`)
  }
})

test('fully opaque mask stays 255 everywhere, edges and corners included', () => {
  for (const radius of [4, 24]) {
    const out = feather.featherMaskAlpha(new Uint8ClampedArray(41 * 17).fill(255), 41, 17, radius)
    assert.ok(out.every((value) => value === 255), `r=${radius} must not fade canvas edges alpha`)
    // A transparent-outside blur would erase the border alpha.
    assert.equal(out[0], 255)
    assert.equal(out[40], 255)
    assert.equal(out[40 + 16 * 41], 255)
  }
})

// ------------------------------------------------------------ boundary behaviour
const HOLE = { width: 96, height: 96, x0: 32, x1: 64, y0: 32, y1: 64 }

test('a repaint hole gets a smooth alpha ramp while its center stays transparent', () => {
  const { width, height, x0, x1, y0, y1 } = HOLE
  const alpha = makeAlpha(width, height, (x, y) => x >= x0 && x < x1 && y >= y0 && y < y1)
  const out = feather.featherMaskAlpha(alpha, width, height, 4)

  // Center of the 32x32 repaint area: 16 px from every boundary, > 3*4 px support.
  assert.equal(out[48 * width + 48], 0, 'middle of a large repaint area stays fully transparent')
  // The untouched far corner / all border pixels keep full alpha.
  assert.equal(out[0], 255)
  assert.equal(out[width - 1], 255)
  assert.equal(out[(height - 1) * width], 255)
  assert.equal(out[width * height - 1], 255)
  for (let x = 0; x < width; x += 1) {
    assert.equal(out[x], 255, `top border x=${x}`)
    assert.equal(out[(height - 1) * width + x], 255, `bottom border x=${x}`)
  }
  for (let y = 0; y < height; y += 1) {
    assert.equal(out[y * width], 255, `left border y=${y}`)
    assert.equal(out[y * width + width - 1], 255, `right border y=${y}`)
  }

  // Boundary pixels are neither 0 nor 255: alpha actually dropped there.
  const boundary = out[48 * width + x1]
  assert.ok(boundary > 0 && boundary < 255, `just outside the hole should be partial, got ${boundary}`)
  assert.ok(countPartial(out) > 0)
  assert.ok(out.some((value) => value === 0), 'the mask is not diluted into fully opaque')
  assert.ok(out.some((value) => value === 255))
})

test('the alpha ramp is monotonic across the hole and widens with radius', () => {
  const { width, height, x0, x1, y0, y1 } = HOLE
  const alpha = makeAlpha(width, height, (x, y) => x >= x0 && x < x1 && y >= y0 && y < y1)
  const small = feather.featherMaskAlpha(alpha, width, height, 2)
  const large = feather.featherMaskAlpha(alpha, width, height, 4)
  const row = 48
  for (let x = 1; x <= row; x += 1) {
    assert.ok(small[row * width + x] <= small[row * width + x - 1], `small ramp falls at x=${x}`)
    assert.ok(large[row * width + x] <= large[row * width + x - 1], `large ramp falls at x=${x}`)
  }
  for (let x = row + 1; x < width; x += 1) {
    assert.ok(small[row * width + x] >= small[row * width + x - 1], `small ramp rises at x=${x}`)
    assert.ok(large[row * width + x] >= large[row * width + x - 1], `large ramp rises at x=${x}`)
  }
  assert.ok(countPartial(large) > countPartial(small), 'larger feather spreads over more pixels')
  assert.ok(countPartial(small) > 0)
})

test('radii above 24 are clamped to the 24 px maximum', () => {
  const alpha = makeAlpha(40, 24, (x) => x >= 12 && x < 28)
  const at24 = feather.featherMaskAlpha(alpha, 40, 24, 24)
  const at99 = feather.featherMaskAlpha(alpha, 40, 24, 99)
  assert.deepEqual(Array.from(at99), Array.from(at24))
})

test('a repaint area touching the canvas edge does not erase the opposite opaque edge', () => {
  const width = 32
  const height = 20
  const alpha = makeAlpha(width, height, (x) => x < 12)
  const out = feather.featherMaskAlpha(alpha, width, height, 4)
  // Left border starts fully transparent; right border stays fully opaque.
  for (let y = 0; y < height; y += 1) {
    assert.equal(out[y * width], 0)
    assert.equal(out[y * width + width - 1], 255)
  }
  // Vertical clamping keeps every row identical (no top/bottom fade).
  for (let y = 1; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      assert.equal(out[y * width + x], out[x], `row ${y} matches row 0 at x=${x}`)
    }
  }
  assert.ok(out[12] > 0 && out[12] < 255, 'the edge-touching boundary is still softened')
})

test('non-square / one-pixel dimensions are handled without index bleed', () => {
  const wide = feather.featherMaskAlpha(makeAlpha(61, 7, (x) => x >= 20 && x < 41), 61, 7, 2)
  assert.equal(wide.length, 61 * 7)
  assert.equal(wide[0], 255)
  assert.equal(wide[61 * 7 - 1], 255)
  assert.equal(wide[30 + 3 * 61], 0, 'wide mask keeps a transparent hole centre')
  assert.ok(countPartial(wide) > 0)

  const tall = feather.featherMaskAlpha(makeAlpha(7, 61, (_x, y) => y >= 20 && y < 41), 7, 61, 2)
  assert.equal(tall.length, 7 * 61)
  assert.equal(tall[0], 255)
  assert.equal(tall[7 * 61 - 1], 255)
  assert.equal(tall[30 * 7 + 3], 0, 'tall mask keeps a transparent hole centre')
  assert.ok(countPartial(tall) > 0)

  const column = feather.featherMaskAlpha(new Uint8ClampedArray(9).fill(255), 1, 9, 4)
  assert.ok(column.every((value) => value === 255), '1 px wide opaque mask keeps its alpha')
  const row = feather.featherMaskAlpha(new Uint8ClampedArray(9).fill(0), 9, 1, 4)
  assert.ok(row.every((value) => value === 0), '1 px tall transparent mask stays transparent')
})

// -------------------------------------------------------------- RGBA integration
test('featherMaskImageData leaves RGBA bytes untouched at radius 0', () => {
  const width = 12
  const height = 8
  const data = new Uint8ClampedArray(width * height * 4)
  for (let i = 0; i < width * height; i += 1) {
    data[i * 4] = 255
    data[i * 4 + 1] = 255
    data[i * 4 + 2] = 255
    data[i * 4 + 3] = i % 5 === 0 ? 70 : 255
  }
  const before = Array.from(data)
  feather.featherMaskImageData({ data, width, height }, 0)
  assert.deepEqual(Array.from(data), before)
})

test('featherMaskImageData feathers alpha, whitens new edge pixels, keeps transparent pixels', () => {
  const width = 32
  const height = 32
  const alpha = makeAlpha(width, height, (x, y) => x >= 8 && x < 24 && y >= 8 && y < 24)
  const data = new Uint8ClampedArray(width * height * 4)
  for (let i = 0; i < width * height; i += 1) {
    data[i * 4] = alpha[i] === 0 ? 0 : 255
    data[i * 4 + 1] = alpha[i] === 0 ? 0 : 255
    data[i * 4 + 2] = alpha[i] === 0 ? 0 : 255
    data[i * 4 + 3] = alpha[i]
  }
  feather.featherMaskImageData({ data, width, height }, 2)
  const expected = feather.featherMaskAlpha(alpha, width, height, 2)
  for (let i = 0; i < width * height; i += 1) {
    assert.equal(data[i * 4 + 3], expected[i], `alpha at ${i}`)
    if (expected[i] > 0) {
      assert.equal(data[i * 4], 255, `feathered edge becomes white at ${i}`)
      assert.equal(data[i * 4 + 1], 255)
      assert.equal(data[i * 4 + 2], 255)
    } else {
      assert.equal(data[i * 4], 0, `fully transparent pixels keep their colour at ${i}`)
    }
  }
  assert.equal(data[(16 * width + 16) * 4 + 3], 0, 'the hole centre is still fully transparent')
  assert.ok(countPartial(expected) > 0)
})

test('featherMaskImageData rejects a mis-sized RGBA buffer', () => {
  assert.throws(
    () => feather.featherMaskImageData({ data: new Uint8ClampedArray(12), width: 4, height: 4 }, 2),
    RangeError,
  )
})

console.log(`\n${passed} assertions passed`)
