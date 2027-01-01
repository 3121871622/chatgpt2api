// Runnable assertions for web-vue/src/user/canvas/imageTools.ts.
// Run from web-vue:  node src/user/canvas/imageTools.test.mjs
// esbuild is already a transitive dependency (used by vite and tests/*.mjs).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'imageTools.ts')],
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

function assertRectNear(actual, expected, eps = 1e-9) {
  for (const key of ['x', 'y', 'width', 'height']) {
    assert.ok(Math.abs(actual[key] - expected[key]) <= eps, `${key}: ${actual[key]} != ${expected[key]}`)
  }
}

function imageNode(overrides = {}) {
  return {
    id: 'node-1',
    type: 'image',
    title: '图片节点',
    position: { x: 0, y: 0 },
    width: 340,
    height: 240,
    metadata: {
      prompt: '一只猫',
      model: 'test-model',
      references: [{ kind: 'image', url: '/images/ref.png' }],
      referenceUrls: ['/images/uploaded-ref.png'],
      images: [
        { id: 'img-old-1', url: '/images/old-1.png' },
        { id: 'img-old-2', url: '/images/old-2.png' },
      ],
      primaryImageId: 'img-old-2',
      status: 'error',
      errorDetails: '上次生成失败',
      ...overrides.metadata,
    },
    ...Object.fromEntries(Object.entries(overrides).filter(([key]) => key !== 'metadata')),
  }
}

// ------------------------------------------------------------- crop geometry
test('crop: default selection is centered 80%', () => {
  assert.deepEqual(tools.createDefaultCropSelection(), { x: 0.1, y: 0.1, width: 0.8, height: 0.8 })
  assert.deepEqual(tools.cropSelectionToPixels(tools.createDefaultCropSelection(), 1000, 500), { x: 100, y: 50, width: 800, height: 400 })
})
test('crop: fractional selection maps to natural pixels', () => {
  assert.deepEqual(
    tools.cropSelectionToPixels({ x: 0.1, y: 0.2, width: 0.5, height: 0.5 }, 1000, 800),
    { x: 100, y: 160, width: 500, height: 400 },
  )
})
test('crop: out-of-bounds selection is clamped, never spills past the image', () => {
  assert.deepEqual(
    tools.cropSelectionToPixels({ x: 0.9, y: 0.9, width: 0.5, height: 0.5 }, 1000, 800),
    { x: 900, y: 720, width: 100, height: 80 },
  )
  assert.deepEqual(
    tools.normalizeCropSelection({ x: -2, y: 4, width: 9, height: 9 }),
    { x: 0, y: 1, width: 1, height: 0 },
  )
})
test('crop: zero / invalid source size gives a zero rect', () => {
  const zero = { x: 0, y: 0, width: 0, height: 0 }
  assert.deepEqual(tools.cropSelectionToPixels(tools.createDefaultCropSelection(), 0, 800), zero)
  assert.deepEqual(tools.cropSelectionToPixels(tools.createDefaultCropSelection(), 1000, 0), zero)
  assert.deepEqual(tools.cropSelectionToPixels({ x: 0, y: 0, width: 0, height: 0 }, 1000, 800), zero)
})
test('crop: pixel rect round-trips back to the same pixels', () => {
  const source = { x: 0.1, y: 0.2, width: 0.5, height: 0.5 }
  const rect = tools.cropSelectionToPixels(source, 1003, 799)
  assert.deepEqual(tools.cropSelectionToPixels(tools.pixelRectToCropSelection(rect, 1003, 799), 1003, 799), rect)
  const exact = { x: 100, y: 160, width: 500, height: 400 }
  assert.deepEqual(tools.pixelRectToCropSelection(exact, 1000, 800), source)
})
test('crop: minimum usable rect is 8 px on both sides', () => {
  assert.equal(tools.MIN_CROP_PIXELS, 8)
  assert.equal(tools.isUsableCropRect({ x: 0, y: 0, width: 8, height: 8 }), true)
  assert.equal(tools.isUsableCropRect({ x: 0, y: 0, width: 7, height: 8 }), false)
  assert.equal(tools.isUsableCropRect({ x: 0, y: 0, width: 8, height: 7 }), false)
  assert.equal(tools.isUsableCropRect({ x: -1, y: 0, width: 8, height: 8 }), false)
})
test('crop: drag from any corner normalizes to a positive selection', () => {
  assertRectNear(tools.cropSelectionFromDrag({ x: 0.8, y: 0.7 }, { x: 0.2, y: 0.1 }), { x: 0.2, y: 0.1, width: 0.6, height: 0.6 })
  assertRectNear(tools.cropSelectionFromDrag({ x: -1, y: 0.5 }, { x: 2, y: 0.4 }), { x: 0, y: 0.4, width: 1, height: 0.1 })
})
test('crop: moving keeps size and stops at the image edge', () => {
  const moved = tools.moveCropSelection({ x: 0.2, y: 0.25, width: 0.5, height: 0.5 }, 0.1, -0.1)
  assertRectNear(moved, { x: 0.3, y: 0.15, width: 0.5, height: 0.5 })
  assertRectNear(tools.moveCropSelection({ x: 0.2, y: 0.2, width: 0.5, height: 0.5 }, 5, 5), { x: 0.5, y: 0.5, width: 0.5, height: 0.5 })
  assertRectNear(tools.moveCropSelection({ x: 0.2, y: 0.2, width: 0.5, height: 0.5 }, -5, -5), { x: 0, y: 0, width: 0.5, height: 0.5 })
})
test('crop: corner resize anchors the opposite edge and respects the minimum size', () => {
  assertRectNear(
    tools.resizeCropSelection({ x: 0.2, y: 0.2, width: 0.5, height: 0.5 }, 'nw', 0.1, 0.1, 0.05, 0.05),
    { x: 0.3, y: 0.3, width: 0.4, height: 0.4 },
  )
  assertRectNear(
    tools.resizeCropSelection({ x: 0.2, y: 0.2, width: 0.5, height: 0.5 }, 'se', 0.9, 0.9, 0.05, 0.05),
    { x: 0.2, y: 0.2, width: 0.8, height: 0.8 },
  )
  const onlyMinimum = tools.resizeCropSelection({ x: 0.2, y: 0.2, width: 0.5, height: 0.5 }, 'se', -9, -9, 0.05, 0.05)
  assert.ok(Math.abs(onlyMinimum.width - 0.05) < 1e-9 && Math.abs(onlyMinimum.height - 0.05) < 1e-9)
  assert.ok(Math.abs(onlyMinimum.x - 0.2) < 1e-9)
  assert.ok(Math.abs(onlyMinimum.y - 0.2) < 1e-9)
})

// --------------------------------------------------------- applying to a node
test('apply: appends result, keeps originals + metadata, promotes the new image', () => {
  const node = imageNode()
  const outcome = tools.applyImageToolToNode(node, {
    tool: 'upscale',
    resultUrl: '/images/up-2x.png',
    sourceUrl: '/images/old-2.png',
    sourceImageId: 'img-old-2',
    naturalWidth: 2048,
    naturalHeight: 1536,
    prompt: '一只猫',
    factor: 2,
    imageId: 'img-new',
  })
  assert.equal(outcome.applied, true)
  assert.equal(outcome.duplicate, false)
  assert.equal(outcome.imageId, 'img-new')
  assert.equal(node.metadata.images.length, 3)
  assert.deepEqual(node.metadata.images[0], { id: 'img-old-1', url: '/images/old-1.png' })
  assert.deepEqual(node.metadata.images[1], { id: 'img-old-2', url: '/images/old-2.png' })
  assert.deepEqual(node.metadata.images[2], { id: 'img-new', url: '/images/up-2x.png', naturalWidth: 2048, naturalHeight: 1536 })
  assert.equal(node.metadata.primaryImageId, 'img-new')
  assert.equal(node.metadata.status, 'success')
  assert.equal(node.metadata.errorDetails, '')
  assert.equal(node.metadata.prompt, '一只猫')
  assert.equal(node.metadata.model, 'test-model')
  assert.deepEqual(node.metadata.references, [{ kind: 'image', url: '/images/ref.png' }])
  assert.deepEqual(node.metadata.referenceUrls, ['/images/uploaded-ref.png'])
  const record = node.metadata.imageTools[0]
  assert.equal(record.tool, 'upscale')
  assert.equal(record.factor, 2)
  assert.equal(record.sourceUrl, '/images/old-2.png')
  assert.equal(record.sourceImageId, 'img-old-2')
  assert.equal(record.resultImageId, 'img-new')
  assert.equal(record.resultUrl, '/images/up-2x.png')
  assert.equal(record.prompt, '一只猫')
  assert.equal(record.width, 2048)
  assert.equal(record.height, 1536)
})
test('apply: the same upscale source + factor is not appended twice', () => {
  const node = imageNode()
  const input = { tool: 'upscale', resultUrl: '/images/up-2x.png', sourceUrl: '/images/old-2.png', factor: 2, imageId: 'img-new' }
  tools.applyImageToolToNode(node, input)
  const second = tools.applyImageToolToNode(node, { ...input, imageId: 'img-should-not-exist' })
  assert.equal(second.applied, false)
  assert.equal(second.duplicate, true)
  assert.equal(node.metadata.images.length, 3)
  assert.equal(node.metadata.imageTools.length, 1)
  assert.equal(node.metadata.primaryImageId, 'img-new')
  assert.equal(node.metadata.images.some((image) => image.id === 'img-should-not-exist'), false)
})
test('apply: 2x and 4x from the same source are distinct results', () => {
  const node = imageNode()
  tools.applyImageToolToNode(node, { tool: 'upscale', resultUrl: '/images/up-2x.png', sourceUrl: '/images/old-2.png', factor: 2, imageId: 'img-2x' })
  const four = tools.applyImageToolToNode(node, { tool: 'upscale', resultUrl: '/images/up-4x.png', sourceUrl: '/images/old-2.png', factor: 4, imageId: 'img-4x' })
  assert.equal(four.applied, true)
  assert.equal(node.metadata.images.length, 4)
  assert.equal(node.metadata.primaryImageId, 'img-4x')
  assert.equal(node.metadata.imageTools.length, 2)
})
test('apply: an existing result URL is reused (no duplicate image entry) and becomes primary', () => {
  const node = imageNode()
  const outcome = tools.applyImageToolToNode(node, {
    tool: 'upscale', resultUrl: '/images/old-1.png', sourceUrl: '/images/other.png', factor: 2,
  })
  assert.equal(outcome.applied, true)
  assert.equal(outcome.imageId, 'img-old-1')
  assert.equal(node.metadata.images.length, 2)
  assert.equal(node.metadata.primaryImageId, 'img-old-1')
})
test('apply: a running generation keeps loading status + generationStartedAt', () => {
  const node = imageNode({ metadata: { status: 'loading', generationStartedAt: 12345, errorDetails: '' } })
  tools.applyImageToolToNode(node, { tool: 'crop', resultUrl: '/images/crop.png', sourceUrl: '/images/old-2.png', rect: { x: 1, y: 2, width: 30, height: 40 } })
  assert.equal(node.metadata.status, 'loading')
  assert.equal(node.metadata.generationStartedAt, 12345)
  assert.equal(node.metadata.primaryImageId, node.metadata.images[2].id)
})
test('apply: crop dedupe key uses the source + exact pixel rect', () => {
  const node = imageNode()
  const rect = { x: 10, y: 20, width: 300, height: 200 }
  assert.equal(tools.imageToolDedupeKey({ tool: 'crop', sourceUrl: '/images/old-2.png', rect }), 'crop|/images/old-2.png|10,20,300,200')
  const first = tools.applyImageToolToNode(node, { tool: 'crop', resultUrl: '/images/crop.png', sourceUrl: '/images/old-2.png', rect, naturalWidth: 300, naturalHeight: 200, imageId: 'img-crop' })
  assert.equal(first.applied, true)
  assert.deepEqual(node.metadata.imageTools[0].rect, rect)
  const again = tools.applyImageToolToNode(node, { tool: 'crop', resultUrl: '/images/crop.png', sourceUrl: '/images/old-2.png', rect })
  assert.equal(again.applied, false)
  assert.equal(again.duplicate, true)
  const otherRect = { x: 10, y: 20, width: 301, height: 200 }
  const other = tools.applyImageToolToNode(node, { tool: 'crop', resultUrl: '/images/crop-2.png', sourceUrl: '/images/old-2.png', rect: otherRect, imageId: 'img-crop-2' })
  assert.equal(other.applied, true)
  assert.equal(node.metadata.images.length, 4)
  assert.equal(node.metadata.primaryImageId, 'img-crop-2')
})
test('apply: non-image nodes and empty urls are rejected without touching the node', () => {
  const text = { id: 't', type: 'text', title: 't', position: { x: 0, y: 0 }, width: 1, height: 1, metadata: { content: 'x' } }
  assert.equal(tools.applyImageToolToNode(text, { tool: 'upscale', resultUrl: '/images/a.png' }).applied, false)
  const node = imageNode()
  assert.equal(tools.applyImageToolToNode(node, { tool: 'upscale', resultUrl: '   ' }).applied, false)
  assert.equal(node.metadata.imageTools, undefined)
})

// ----------------------------------------------------------- cutout handoff
test('cutout: query carries from/return/canvas', () => {
  assert.deepEqual(
    tools.canvasCutoutQuery('doc-1', 'http://localhost/images/a.png'),
    { from: 'http://localhost/images/a.png', return: 'canvas', canvas: 'doc-1' },
  )
  assert.deepEqual(tools.canvasCutoutQuery('', '/images/a.png'), { from: '/images/a.png', return: 'canvas' })
})
test('cutout: a valid handoff parses and keeps its dimensions', () => {
  const raw = JSON.stringify({ canvasId: 'doc-1', url: '/images/cutout.png', width: 640, height: 480, sourceUrl: '/images/a.png', at: 1000 })
  const parsed = tools.parseCanvasCutoutHandoff(raw, 1000 + 5 * 60_000)
  assert.deepEqual(parsed, { canvasId: 'doc-1', url: '/images/cutout.png', width: 640, height: 480, sourceUrl: '/images/a.png', at: 1000 })
})
test('cutout: handoff expires after 30 minutes', () => {
  const at = 1_000_000
  const raw = JSON.stringify({ canvasId: 'doc-1', url: '/images/cutout.png', width: 1, height: 1, sourceUrl: '', at })
  assert.notEqual(tools.parseCanvasCutoutHandoff(raw, at + tools.CANVAS_CUTOUT_HANDOFF_TTL_MS), null)
  assert.equal(tools.parseCanvasCutoutHandoff(raw, at + tools.CANVAS_CUTOUT_HANDOFF_TTL_MS + 1), null)
  assert.equal(tools.parseCanvasCutoutHandoff(raw, at - 120_000), null)
})
test('cutout: malformed or incomplete handoffs are rejected', () => {
  assert.equal(tools.parseCanvasCutoutHandoff(null), null)
  assert.equal(tools.parseCanvasCutoutHandoff('not json'), null)
  assert.equal(tools.parseCanvasCutoutHandoff('[]'), null)
  assert.equal(tools.parseCanvasCutoutHandoff(JSON.stringify({ canvasId: 'doc-1', url: '', at: Date.now() })), null)
  assert.equal(tools.parseCanvasCutoutHandoff(JSON.stringify({ canvasId: '', url: '/x.png', at: Date.now() })), null)
  assert.equal(tools.parseCanvasCutoutHandoff(JSON.stringify({ canvasId: 'doc-1', url: '/x.png' })), null)
})

// -------------------------------------------------------------- mask repaint
test('mask: prompt keeps the user prompt + original instruction, then appends the strict lock anchor', () => {
  assert.equal(tools.CANVAS_MASK_INSTRUCTION, '已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。')
  assert.equal(
    tools.canvasMaskPrompt('  把猫换成狗  '),
    `把猫换成狗\n\n${tools.CANVAS_MASK_INSTRUCTION}\n${tools.CANVAS_MASK_STRICT_INSTRUCTION}`,
  )
  // The user's own prompt is never rewritten and the legacy instruction is
  // still sent first, byte-for-byte.
  const masked = tools.canvasMaskPrompt('  把猫换成狗  ')
  assert.ok(masked.startsWith('把猫换成狗\n\n已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。'), 'original prompt + legacy mask instruction preserved')
  // Strengthened anchoring: transparent = only repaint area, opaque white =
  // strictly keep; untouched subject/composition/text/light/colour must not change.
  for (const phrase of [
    '完全透明（alpha=0）的区域是唯一允许重绘的区域',
    '白色不透明（alpha=255）的区域必须严格原样保留',
    '半透明羽化区域只做自然过渡融合',
    '不要改变未涂抹区域的主体、构图、文字、光影、颜色',
    '不要重绘、重排、裁剪或扩展整张图',
  ]) {
    assert.ok(tools.CANVAS_MASK_STRICT_INSTRUCTION.includes(phrase), `strict anchor mentions: ${phrase}`)
  }
  assert.equal(tools.canvasMaskPrompt('   '), '')
  assert.equal(tools.canvasMaskPrompt(null), '')
  assert.equal(tools.canvasMaskPrompt(''), '')
})
test('mask: source match requires the same node, image id and url', () => {
  const mask = { nodeId: 'n1', sourceImageId: 'img-1', sourceUrl: '/images/a.png' }
  const target = { nodeId: 'n1', imageId: 'img-1', imageUrl: '/images/a.png' }
  assert.equal(tools.canvasMaskSourceMatches(mask, target), true)
  assert.equal(tools.canvasMaskSourceMatches(mask, { ...target, nodeId: 'n2' }), false)
  assert.equal(tools.canvasMaskSourceMatches(mask, { ...target, imageId: 'img-2' }), false)
  assert.equal(tools.canvasMaskSourceMatches(mask, { ...target, imageUrl: '/images/b.png' }), false)
  assert.equal(tools.canvasMaskSourceMatches(null, target), false)
  assert.equal(tools.canvasMaskSourceMatches(mask, null), false)
  assert.equal(tools.canvasMaskSourceMatches({ ...mask, sourceUrl: '' }, target), false)
})
test('mask: guard blocks other nodes, stale sources and models without supports_mask', () => {
  const mask = { nodeId: 'n1', sourceImageId: 'img-1', sourceUrl: '/images/a.png' }
  const base = { nodeType: 'image', nodeId: 'n1', imageId: 'img-1', imageUrl: '/images/a.png', mask, supportsMask: true }
  assert.equal(tools.canvasMaskBlockReason(base), '')
  assert.equal(tools.canvasMaskBlockReason({ ...base, mask: null }), '')
  assert.match(tools.canvasMaskBlockReason({ ...base, nodeType: 'text' }), /图片节点/)
  assert.match(tools.canvasMaskBlockReason({ ...base, nodeId: 'n2' }), /其他节点/)
  assert.match(tools.canvasMaskBlockReason({ ...base, imageId: '' }), /没有可用图片/)
  assert.match(tools.canvasMaskBlockReason({ ...base, imageId: 'img-2' }), /主图已变化/)
  assert.match(tools.canvasMaskBlockReason({ ...base, imageUrl: '/images/b.png' }), /主图已变化/)
  assert.match(tools.canvasMaskBlockReason({ ...base, supportsMask: false }), /不支持蒙版局部重绘/)
  assert.match(tools.canvasMaskBlockReason({ ...base, supportsMask: false }), /清除蒙版/)
})

console.log(`\n${passed} assertions passed`)
