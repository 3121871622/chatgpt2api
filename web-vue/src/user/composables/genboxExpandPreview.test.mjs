// Pure layout helper assertions for the fast GenBox Expand preview.
// Run from web-vue:
//   node src/user/composables/genboxExpandPreview.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = path.dirname(fileURLToPath(import.meta.url))
const helperPath = path.join(here, 'genboxExpandPreview.ts')

const bundle = await build({
  entryPoints: [helperPath],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const preview = await import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].text).toString('base64')}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

test('placementOverlayStyle maps pixel placement to stage percentages', () => {
  const style = preview.placementOverlayStyle(
    { x: 100, y: 50, width: 800, height: 600 },
    { width: 1600, height: 1200 },
  )
  assert.deepEqual(style, { left: '6.25%', top: '4.1667%', width: '50%', height: '50%' })
})

test('placementOverlayStyle preserves cropped (negative / overflowing) placements', () => {
  const negative = preview.placementOverlayStyle(
    { x: -200, y: -100, width: 1600, height: 1200 },
    { width: 1600, height: 1200 },
  )
  assert.deepEqual(negative, { left: '-12.5%', top: '-8.3333%', width: '100%', height: '100%' })
  const overflowing = preview.placementOverlayStyle(
    { x: 1200, y: 900, width: 800, height: 600 },
    { width: 1600, height: 1200 },
  )
  assert.deepEqual(overflowing, { left: '75%', top: '75%', width: '50%', height: '50%' })
})

test('placementOverlayStyle returns zeroed values for missing or invalid sizes', () => {
  const zero = { left: '0%', top: '0%', width: '0%', height: '0%' }
  assert.deepEqual(preview.placementOverlayStyle(null, { width: 100, height: 100 }), zero)
  assert.deepEqual(preview.placementOverlayStyle({ x: 1, y: 1, width: 10, height: 10 }, { width: 0, height: 100 }), zero)
  assert.deepEqual(preview.placementOverlayStyle({ x: 1, y: 1, width: 10, height: 10 }, { width: Number.NaN, height: 100 }), zero)
})

test('overlay percentages reconstruct the canvas geometry for standard presets', () => {
  const target = { width: 2048, height: 2048 }
  const placement = { x: 320, y: 512, width: 1408, height: 1024 }
  const style = preview.placementOverlayStyle(placement, target)
  const toPx = (value, total) => (Number.parseFloat(value) / 100) * total
  assert.ok(Math.abs(toPx(style.left, target.width) - placement.x) < 0.001)
  assert.ok(Math.abs(toPx(style.top, target.height) - placement.y) < 0.001)
  assert.ok(Math.abs(toPx(style.width, target.width) - placement.width) < 0.001)
  assert.ok(Math.abs(toPx(style.height, target.height) - placement.height) < 0.001)
})

test('previewStageStyle keeps target aspect ratio and caps the display height', () => {
  assert.deepEqual(preview.previewStageStyle({ width: 1600, height: 1200 }), {
    aspectRatio: '1600 / 1200',
    width: 'min(100%, 800px)',
  })
  assert.deepEqual(preview.previewStageStyle({ width: 1024, height: 1536 }), {
    aspectRatio: '1024 / 1536',
    width: 'min(100%, 400px)',
  })
  assert.deepEqual(preview.previewStageStyle({ width: 3840, height: 2160 }), {
    aspectRatio: '3840 / 2160',
    width: 'min(100%, 1066.67px)',
  })
  assert.deepEqual(preview.previewStageStyle(null), {})
  assert.deepEqual(preview.previewStageStyle({ width: 0, height: 10 }), {})
  assert.equal(preview.EXPAND_PREVIEW_MAX_HEIGHT, 600)
})

test('previewStageStyle respects a custom max height and falls back on invalid values', () => {
  assert.deepEqual(preview.previewStageStyle({ width: 1000, height: 1000 }, 300), {
    aspectRatio: '1000 / 1000',
    width: 'min(100%, 300px)',
  })
  assert.deepEqual(preview.previewStageStyle({ width: 1000, height: 1000 }, 0), {
    aspectRatio: '1000 / 1000',
    width: 'min(100%, 600px)',
  })
})

console.log(`\nPASS ${passed} genboxExpandPreview tests`)
