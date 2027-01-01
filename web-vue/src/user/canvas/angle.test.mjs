// Runnable assertions for web-vue/src/user/canvas/angle.ts.
// Run from web-vue:  node src/user/canvas/angle.test.mjs
// esbuild is already a transitive dependency (used by vite and tests/*.mjs).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'angle.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const angle = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

const DEFAULTS = { horizontalAngle: 0, pitchAngle: 9, cameraDistance: 4.8, wideAngle: false }
const PROMPT_HEAD = '基于参考图重新生成同一主体的新视角，保持主体、颜色、材质和画面风格一致，不要只做透视变形。'
const ORIGIN = 'https://canvas.example'

function params(overrides = {}) {
  return { ...DEFAULTS, ...overrides }
}

function imageNode(metadata = {}) {
  return {
    id: 'node-1',
    type: 'image',
    title: '图片节点',
    position: { x: 0, y: 0 },
    width: 340,
    height: 240,
    metadata: {
      prompt: '旧提示词',
      model: 'old-model',
      size: '1024x1024',
      quality: 'high',
      count: 2,
      images: [
        { id: 'img-1', url: '/images/a.png', naturalWidth: 10 },
        { id: 'img-2', url: '/images/b.png', naturalWidth: 20 },
      ],
      primaryImageId: 'img-2',
      status: 'error',
      errorDetails: '旧错误',
      generationType: 'generation',
      imageEditMode: 'mask',
      generationStartedAt: 123,
      references: [{ kind: 'image', url: '/images/other.png' }],
      keepMe: 'yes',
      ...metadata,
    },
  }
}

function applyInput(overrides = {}) {
  return {
    expectedImageId: 'img-2',
    expectedImageUrl: '/images/b.png',
    prompt: angle.buildAnglePrompt(DEFAULTS),
    model: 'edit-model',
    size: '',
    quality: 'auto',
    params: DEFAULTS,
    sourceUrl: `${ORIGIN}/images/b.png`,
    images: [{ url: '/images/angle-1.png', width: 512, height: 512 }],
    imageIds: ['img-angle-1'],
    ...overrides,
  }
}

// ---------------------------------------------------------------- defaults
test('defaults match the original dialog (0 / 9 / 4.8 / standard)', () => {
  assert.deepEqual({ ...angle.CANVAS_ANGLE_DEFAULTS }, DEFAULTS)
  assert.deepEqual(angle.CANVAS_ANGLE_LIMITS, {
    horizontal: { min: -60, max: 60, step: 1 },
    pitch: { min: -45, max: 45, step: 1 },
    cameraDistance: { min: 1, max: 10, step: 0.1 },
  })
})

test('normalize clamps to the slider ranges and rounds precision', () => {
  assert.deepEqual(angle.normalizeImageAngleParams({ horizontalAngle: 999, pitchAngle: -999, cameraDistance: 99, wideAngle: true }), {
    horizontalAngle: 60,
    pitchAngle: -45,
    cameraDistance: 10,
    wideAngle: true,
  })
  assert.deepEqual(angle.normalizeImageAngleParams({ horizontalAngle: -999, pitchAngle: 999, cameraDistance: 0 }), {
    horizontalAngle: -60,
    pitchAngle: 45,
    cameraDistance: 1,
    wideAngle: false,
  })
  assert.deepEqual(angle.normalizeImageAngleParams({ horizontalAngle: NaN, pitchAngle: 'x', cameraDistance: undefined }), DEFAULTS)
  assert.equal(angle.normalizeImageAngleParams({ cameraDistance: 2.34 }).cameraDistance, 2.3)
  assert.equal(angle.normalizeImageAngleParams({ horizontalAngle: 12.6 }).horizontalAngle, 13)
})

// ----------------------------------------------------------------- prompt
test('default prompt is byte-for-byte the original buildAnglePrompt', () => {
  assert.equal(
    angle.buildAnglePrompt(DEFAULTS),
    `${PROMPT_HEAD}AI 多角度：正面视角，俯视 9 度，镜头距离 4.8，标准镜头。`,
  )
})

test('horizontal wording: 0 正面视角, positive 向右, negative 向左', () => {
  assert.equal(angle.horizontalAngleText(0), '正面视角')
  assert.equal(angle.horizontalAngleText(30), '向右旋转 30 度')
  assert.equal(angle.horizontalAngleText(-20), '向左旋转 20 度')
  assert.ok(angle.buildAnglePrompt(params({ horizontalAngle: 30, pitchAngle: 0 })).includes('AI 多角度：向右旋转 30 度，水平视角，'))
  assert.ok(angle.buildAnglePrompt(params({ horizontalAngle: -20, pitchAngle: 0 })).includes('AI 多角度：向左旋转 20 度，水平视角，'))
})

test('pitch wording: 0 水平视角, positive 俯视, negative 仰视', () => {
  assert.equal(angle.pitchAngleText(0), '水平视角')
  assert.equal(angle.pitchAngleText(12), '俯视 12 度')
  assert.equal(angle.pitchAngleText(-30), '仰视 30 度')
  assert.ok(angle.buildAnglePrompt(params({ pitchAngle: 12 })).includes('正面视角，俯视 12 度，'))
  assert.ok(angle.buildAnglePrompt(params({ pitchAngle: -30 })).includes('正面视角，仰视 30 度，'))
})

test('camera distance always uses one decimal (toFixed(1))', () => {
  assert.ok(angle.buildAnglePrompt(params({ cameraDistance: 3 })).includes('镜头距离 3.0，'))
  assert.ok(angle.buildAnglePrompt(params({ cameraDistance: 4.8 })).includes('镜头距离 4.8，'))
  assert.ok(angle.buildAnglePrompt(params({ cameraDistance: 9.94 })).includes('镜头距离 9.9，'))
  assert.equal(angle.buildAngleLabel(params({ cameraDistance: 2 })).split('镜头距离 ')[1].startsWith('2.0，'), true)
})

test('wide angle wording switches 标准/广角 while only the lens suffix changes', () => {
  const standard = angle.buildAnglePrompt(params({ wideAngle: false }))
  const wide = angle.buildAnglePrompt(params({ wideAngle: true }))
  assert.ok(standard.endsWith('标准镜头。'))
  assert.ok(wide.endsWith('广角镜头。'))
  assert.equal(wide.replace('广角镜头', '标准镜头'), standard)
  assert.equal(angle.buildAngleLabel(params({ horizontalAngle: 15, pitchAngle: -10, cameraDistance: 6.2, wideAngle: true })), 'AI 多角度：向右旋转 15 度，仰视 10 度，镜头距离 6.2，广角镜头')
  assert.equal(angle.buildAnglePrompt(params({ horizontalAngle: 15, pitchAngle: -10, cameraDistance: 6.2, wideAngle: true })), `${PROMPT_HEAD}AI 多角度：向右旋转 15 度，仰视 10 度，镜头距离 6.2，广角镜头。`)
})

test('aria-valuetext helper spells out the direction', () => {
  assert.equal(angle.angleValueText('horizontal', 15), '向右旋转 15 度')
  assert.equal(angle.angleValueText('horizontal', -15), '向左旋转 15 度')
  assert.equal(angle.angleValueText('pitch', -5), '仰视 5 度')
  assert.equal(angle.angleValueText('pitch', 9), '俯视 9 度')
  assert.equal(angle.angleValueText('distance', 4.8), '镜头距离 4.8')
})

// ---------------------------------------------------------------- preview
test('3D preview mirrors the original transform formula', () => {
  assert.equal(
    angle.anglePreviewTransform(DEFAULTS),
    'perspective(520px) rotateY(0deg) rotateX(3.15deg) scale(0.912)',
  )
  const rotated = angle.anglePreviewTransform(params({ horizontalAngle: 20, pitchAngle: -10, cameraDistance: 4 }))
  assert.ok(rotated.startsWith('perspective(520px) rotateY(-9deg) rotateX(-3.5deg) scale('))
  const scaleOf = (value) => Number(value.slice(value.lastIndexOf('scale(') + 6, -1))
  assert.ok(Math.abs(scaleOf(rotated) - 0.94) < 1e-9)
  assert.ok(Math.abs(scaleOf(angle.anglePreviewTransform(params({ wideAngle: true }))) - 0.832) < 1e-9)
  assert.equal(scaleOf(angle.anglePreviewTransform(params({ cameraDistance: 10, wideAngle: true }))), 0.72)
})

// -------------------------------------------------------------- source URL
test('angle source must be an absolute same-origin /images/ URL', () => {
  assert.equal(angle.angleSourceProblem(`${ORIGIN}/images/a.png`, ORIGIN), '')
  assert.equal(angle.angleSourceProblem(`${ORIGIN}/images/2026/a.webp`, `${ORIGIN}/some/page`), '')
  assert.notEqual(angle.angleSourceProblem('/images/a.png', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem('https://other.example/images/a.png', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem('http://canvas.example/images/a.png', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem(`${ORIGIN}/images/a.png?token=1`, ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem(`${ORIGIN}/images/a.png#x`, ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem(`${ORIGIN}/api/file.png`, ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem('data:image/png;base64,AAAA', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem('blob:https://canvas.example/abc', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem('javascript:alert(1)', ORIGIN), '')
  assert.notEqual(angle.angleSourceProblem(`${ORIGIN}/images/a.png`, ''), '')
  assert.notEqual(angle.angleSourceProblem('', ORIGIN), '')
})

// ------------------------------------------------------------ node apply
test('apply appends one image, makes it primary and records only the angle provenance', () => {
  const node = imageNode()
  const outcome = angle.applyAngleResultToNode(node, applyInput())
  assert.deepEqual(outcome, { applied: true, imageIds: ['img-angle-1'] })
  assert.deepEqual(node.metadata.images.map((image) => image.id), ['img-1', 'img-2', 'img-angle-1'])
  assert.deepEqual(node.metadata.images[2], { id: 'img-angle-1', url: '/images/angle-1.png', naturalWidth: 512, naturalHeight: 512 })
  assert.equal(node.metadata.primaryImageId, 'img-angle-1')
  assert.equal(node.metadata.status, 'success')
  assert.equal(node.metadata.prompt, angle.buildAnglePrompt(DEFAULTS))
  assert.equal(node.metadata.model, 'edit-model')
  assert.equal(node.metadata.size, '')
  assert.equal(node.metadata.quality, 'auto')
  assert.equal(node.metadata.count, 1)
  assert.equal(node.metadata.generationType, 'edit')
  assert.equal(node.metadata.imageEditMode, 'angle')
  assert.deepEqual(node.metadata.angleParams, DEFAULTS)
  assert.deepEqual(node.metadata.references, [{ kind: 'image', url: `${ORIGIN}/images/b.png` }])
  assert.equal(node.metadata.errorDetails, '')
  assert.equal('generationStartedAt' in node.metadata, false)
  assert.equal(node.metadata.keepMe, 'yes')
  assert.equal(node.type, 'image')
  assert.equal(node.title, '图片节点')
})

test('apply keeps at most the last 12 old images before appending (existing edit convention)', () => {
  const many = Array.from({ length: 15 }, (_, index) => ({ id: `old-${index}`, url: `/images/old-${index}.png` }))
  const node = imageNode({ images: many, primaryImageId: 'old-14' })
  const outcome = angle.applyAngleResultToNode(node, applyInput({ expectedImageId: 'old-14', expectedImageUrl: '/images/old-14.png' }))
  assert.equal(outcome.applied, true)
  assert.equal(node.metadata.images.length, 13)
  assert.deepEqual(node.metadata.images.slice(0, 12).map((image) => image.id), many.slice(3).map((image) => image.id))
  assert.equal(node.metadata.images[12].id, 'img-angle-1')
  assert.equal(node.metadata.primaryImageId, 'img-angle-1')
})

test('apply rejects a stale primary image id or URL without touching the node', () => {
  const node = imageNode()
  const before = JSON.stringify(node)
  const wrongId = angle.applyAngleResultToNode(node, applyInput({ expectedImageId: 'img-1' }))
  assert.deepEqual(wrongId, { applied: false, reason: 'stale', imageIds: [] })
  assert.equal(JSON.stringify(node), before)
  const wrongUrl = angle.applyAngleResultToNode(node, applyInput({ expectedImageUrl: '/images/other.png' }))
  assert.deepEqual(wrongUrl, { applied: false, reason: 'stale', imageIds: [] })
  assert.equal(JSON.stringify(node), before)
})

test('apply rejects empty results / non-image nodes without touching them', () => {
  const node = imageNode()
  const before = JSON.stringify(node)
  assert.deepEqual(angle.applyAngleResultToNode(node, applyInput({ images: [] })), { applied: false, reason: 'no-images', imageIds: [] })
  assert.deepEqual(angle.applyAngleResultToNode(node, applyInput({ images: [{ url: '  ' }] })), { applied: false, reason: 'no-images', imageIds: [] })
  assert.equal(JSON.stringify(node), before)
  const textNode = { ...imageNode(), type: 'text' }
  assert.deepEqual(angle.applyAngleResultToNode(textNode, applyInput()), { applied: false, reason: 'not-image', imageIds: [] })
})

test('apply generates new ids and normalizes stored angle params', () => {
  const node = imageNode()
  const outcome = angle.applyAngleResultToNode(node, applyInput({
    imageIds: undefined,
    params: { horizontalAngle: 999, pitchAngle: -999, cameraDistance: 0, wideAngle: true },
  }))
  assert.equal(outcome.applied, true)
  assert.match(outcome.imageIds[0], /^img-/)
  assert.deepEqual(node.metadata.angleParams, { horizontalAngle: 60, pitchAngle: -45, cameraDistance: 1, wideAngle: true })
})

test('apply with several reply images makes the FIRST the primary and appends all in order', () => {
  const node = imageNode()
  const outcome = angle.applyAngleResultToNode(node, applyInput({
    images: [{ url: '/images/angle-1.png' }, { url: '/images/angle-2.png' }],
    imageIds: ['a-1', 'a-2'],
  }))
  assert.deepEqual(outcome.imageIds, ['a-1', 'a-2'])
  assert.deepEqual(node.metadata.images.slice(-2).map((image) => image.id), ['a-1', 'a-2'])
  assert.equal(node.metadata.primaryImageId, 'a-1')
})

console.log(`\nCanvas angle assertions passed (${passed} tests)`)
