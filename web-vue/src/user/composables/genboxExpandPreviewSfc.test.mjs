// SFC compile + static performance/correctness contract for the GenBox Expand
// fast preview. Run from web-vue:
//   node src/user/composables/genboxExpandPreviewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewPath = path.resolve(here, '../views/GenBoxExpandView.vue')

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function between(source, startMarker, endMarker) {
  const start = source.indexOf(startMarker)
  assert.ok(start >= 0, `missing marker: ${startMarker}`)
  const end = source.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `missing end marker: ${endMarker}`)
  return source.slice(start, end)
}

const source = await readFile(viewPath, 'utf8')
const { descriptor, errors } = parse(source, { filename: viewPath })
assert.equal(errors.length, 0, `GenBoxExpandView.vue parse errors:\n${errors.map(String).join('\n')}`)
assert.ok(descriptor.template, 'GenBoxExpandView.vue has a template')
const id = 'genbox-expand-preview-test'
const script = compileScript(descriptor, { id })
assert.ok(script.content.length > 0, 'GenBoxExpandView.vue script compiles')
const template = compileTemplate({
  source: descriptor.template.content,
  filename: viewPath,
  id,
  compilerOptions: { bindingMetadata: script.bindings },
})
assert.equal(template.errors.length, 0, `GenBoxExpandView.vue template errors:\n${template.errors.map(String).join('\n')}`)
for (const style of descriptor.styles) {
  const result = compileStyle({ source: style.content, filename: viewPath, id, scoped: style.scoped })
  assert.equal(result.errors.length, 0, `GenBoxExpandView.vue style errors:\n${result.errors.map(String).join('\n')}`)
}
console.log('PASS GenBoxExpandView.vue SFC compile (script + template + style)')

// ------------------------------------------------------- drag fast path
test('pointermove only updates reactive centre coordinates', () => {
  const move = between(source, 'function onSourcePlacementMove', 'function endSourcePlacementDrag')
  assert.ok(move.includes('sourceCenter.value = {'))
  assert.ok(move.includes('drag.originX + (event.clientX - drag.startX) * drag.scaleX'))
  assert.ok(move.includes('drag.originY + (event.clientY - drag.startY) * drag.scaleY'))
  for (const forbidden of ['refreshExpanded', 'scheduleExpandedCommit', 'toBlob', 'decode', 'drawExpanded', 'new Image', 'document.createElement', 'requestAnimationFrame']) {
    assert.ok(!move.includes(forbidden), `pointermove must not contain ${forbidden}`)
  }
})

test('pointerdown cancels debounced work and maps through the stage box', () => {
  const start = between(source, 'function startSourcePlacementDrag', 'function onSourcePlacementMove')
  assert.ok(start.includes('cancelScheduledCommit()'), 'pending debounce cancelled when a drag starts')
  assert.ok(start.includes('previewStageRef.value'), 'stage ref used for mapping')
  assert.ok(start.includes('stage.getBoundingClientRect()'))
  assert.ok(start.includes('scaleX: target.width / rect.width'))
  assert.ok(start.includes('scaleY: target.height / rect.height'))
  assert.ok(start.includes('setPointerCapture(event.pointerId)'))
  for (const forbidden of ['refreshExpanded', 'toBlob', 'new Image', 'requestAnimationFrame']) {
    assert.ok(!start.includes(forbidden), `pointerdown must not contain ${forbidden}`)
  }
})

test('pointerup commits the final PNG exactly once', () => {
  const end = between(source, 'function endSourcePlacementDrag', 'async function applySourceFile')
  assert.ok(end.includes('placementDragging.value = false'))
  assert.ok(end.includes('void refreshExpanded()'))
  assert.equal((end.match(/refreshExpanded\(\)/g) || []).length, 1)
  assert.ok(!end.includes('toBlob'))
  assert.ok(!end.includes('requestAnimationFrame'))
})

test('zoom input uses a debounce instead of a rAF/heavy pipeline', () => {
  const zoom = between(source, 'function onSourceZoomInput', 'function startSourcePlacementDrag')
  assert.ok(zoom.includes('scheduleExpandedCommit()'))
  assert.ok(!zoom.includes('refreshExpanded'))
  assert.ok(!zoom.includes('requestAnimationFrame'))
  const schedule = between(source, 'function cancelScheduledCommit', 'async function refreshExpanded')
  assert.ok(schedule.includes('window.setTimeout'))
  assert.ok(schedule.includes('void refreshExpanded()'))
  assert.ok(schedule.includes('delay = 140'), 'slider input is debounced')
})

test('no old per-move rAF/decode/toBlob pipeline remains', () => {
  for (const removed of ['scheduleRefreshExpanded', 'previewImageRef', 'previewObjectUrl', 'previewRaf', 'previewRun', 'requestAnimationFrame', 'previewUrl']) {
    assert.ok(!source.includes(removed), `removed identifier still present: ${removed}`)
  }
  assert.equal((source.match(/toBlob\(/g) || []).length, 2, 'only drawExpanded + applyFitCrop encode PNGs')
  assert.equal((source.match(/\.decode\(\)/g) || []).length, 2, 'applySourceFile + refresh cache-miss decode only')
})

// ------------------------------------------------- commit path + semantics
test('refreshExpanded snapshots geometry and ignores stale toBlob results', () => {
  const refresh = between(source, 'async function refreshExpanded', 'function onSourceZoomInput')
  for (const token of [
    'cancelScheduledCommit()',
    'const token = ++commitRun',
    'await nextTick()',
    'renderPreviewBackdrop()',
    'const key = placementKey()',
    'const target = { width: targetSize.value.width, height: targetSize.value.height }',
    'const placement = { ...sourcePlacementRect.value }',
    'const file = await drawExpanded(image, target, placement)',
    'if (!file || token !== commitRun || placementKey() !== key) return false',
    'expandedFile.value = file',
    'expandedWidth.value = target.width',
    'expandedHeight.value = target.height',
    'committedKey.value = key',
  ]) {
    assert.ok(refresh.includes(token), `refresh contract missing: ${token}`)
  }
  assert.ok(refresh.includes('if (expandedFile.value && committedKey.value === key) return true'), 'unchanged placement reuses the committed file')
})

test('a new placement invalidates the previous result/check, preserving final semantics', () => {
  const refresh = between(source, 'async function refreshExpanded', 'function onSourceZoomInput')
  assert.ok(refresh.includes('if (committedKey.value !== key) {'))
  assert.ok(refresh.includes("resultUrl.value = ''"))
  assert.ok(refresh.includes('resultExpectation.value = null'))
  assert.ok(refresh.includes('invalidateResultCheck()'))
})

test('drawExpanded keeps the exact old output recipe at target resolution', () => {
  const draw = between(source, 'function drawExpanded', 'function cancelScheduledCommit')
  assert.ok(draw.includes('canvas.width = target.width'))
  assert.ok(draw.includes('canvas.height = target.height'))
  assert.ok(draw.includes('ctx.drawImage(base, 0, 0)'), 'cached static base (blur + tint) is reused')
  assert.ok(draw.includes('ctx.drawImage(source, placement.x, placement.y, placement.width, placement.height)'), 'source is drawn at the placement rectangle')
  assert.ok(draw.includes("canvas.toBlob((blob) => {"))
  assert.ok(draw.includes("'image/png'"))
  assert.ok(draw.includes("new File([blob], 'genbox-expand-canvas.png', { type: 'image/png' })"), 'same upload filename and MIME')
  assert.equal((draw.match(/toBlob\(/g) || []).length, 1, 'one encode per commit')
  assert.ok(!draw.includes('URL.createObjectURL'), 'no composite object URL needed anymore')
})

test('the static blurred base is built once and mirrors the old drawing prefix', () => {
  const base = between(source, 'function ensureBackdropBase', 'function renderPreviewBackdrop')
  assert.ok(base.includes("if (backdropBase && backdropBase.url === sourcePreview.value && backdropBase.width === target.width && backdropBase.height === target.height)"), 'cache hit is keyed by source + target size')
  assert.ok(base.includes("ctx.filter = 'blur(24px)'"))
  assert.ok(base.includes('const cover = Math.max(target.width / image.naturalWidth, target.height / image.naturalHeight)'))
  assert.ok(base.includes('ctx.drawImage(image, (target.width - image.naturalWidth * cover) / 2, (target.height - image.naturalHeight * cover) / 2, image.naturalWidth * cover, image.naturalHeight * cover)'))
  assert.ok(base.includes("ctx.fillStyle = 'rgba(250, 245, 235, 0.16)'"))
  assert.ok(base.includes('ctx.fillRect(0, 0, target.width, target.height)'))
  assert.ok(!base.includes('toBlob'))
})

test('applySourceFile validates/decodes before swapping the visible source and cache', () => {
  const apply = between(source, 'async function applySourceFile', 'async function pickFile')
  for (const token of [
    "if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }",
    "if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }",
    'const token = ++sourceApplyRun',
    'await image.decode()',
    'if (token !== sourceApplyRun) { URL.revokeObjectURL(nextUrl); return }',
    'sourceImage = image',
    'sourceImageUrl = nextUrl',
    'sourcePreview.value = nextUrl',
    'sourceWidth.value = image.naturalWidth',
    'sourceHeight.value = image.naturalHeight',
    'sourceReady.value = true',
    'resetSourceTransform()',
    'await refreshExpanded()',
  ]) {
    assert.ok(apply.includes(token), `applySourceFile contract missing: ${token}`)
  }
  assert.ok(apply.indexOf('await image.decode()') < apply.indexOf('sourcePreview.value = nextUrl'), 'decode completes before visible swap')
})

// ------------------------------------------------------------ template/CSS
test('preview stage renders the static backdrop canvas + CSS-positioned source overlay', () => {
  const tpl = descriptor.template.content
  assert.ok(tpl.includes('v-if="!previewReady"'), 'empty state follows source readiness')
  assert.ok(tpl.includes('ref="previewStageRef"'))
  assert.ok(tpl.includes('class="up-genboxexpand__stage"'))
  assert.ok(tpl.includes(':style="previewStageStyle"'))
  assert.ok(tpl.includes('@pointerdown="startSourcePlacementDrag"'))
  assert.ok(tpl.includes('@pointermove="onSourcePlacementMove"'))
  assert.ok(tpl.includes('@pointerup="endSourcePlacementDrag"'))
  assert.ok(tpl.includes('@pointercancel="endSourcePlacementDrag"'))
  assert.ok(tpl.includes('@lostpointercapture="endSourcePlacementDrag"'), 'lost capture still commits/releases the drag')
  assert.ok(tpl.includes('<canvas ref="backdropPreviewRef" class="up-genboxexpand__backdrop" aria-hidden="true"></canvas>'))
  assert.ok(tpl.includes('class="up-genboxexpand__source"'))
  assert.ok(tpl.includes(':style="sourceOverlayStyle"'))
  assert.ok(tpl.includes(':src="sourcePreview"'))
  assert.ok(!tpl.includes('previewImageRef'), 'old flat preview img removed')
  assert.ok(!tpl.includes('ref="previewImageRef"'))
})

test('generate button/state only enables for the committed placement', () => {
  assert.ok(source.includes("const expandedFileReady = computed(() => !!expandedFile.value && committedKey.value === placementKey())"))
  assert.ok(source.includes(':disabled="running || fitCropBusy || !expandedFileReady || !modelAvailable"'))
  assert.ok(!source.includes('!expandedFile ||'), 'old raw expandedFile disabled check replaced')
  assert.ok(source.includes("const sourceOverlayStyle = computed(() => placementOverlayStyle(sourcePlacementRect.value, targetSize.value))"))
  assert.ok(source.includes('const previewStageStyle = computed(() => expandPreviewStageBox(targetSize.value))'))
  assert.ok(source.includes("import { placementOverlayStyle, previewStageStyle as expandPreviewStageBox } from '../composables/genboxExpandPreview'"))
})

test('generate() flushes the current placement before building the request', () => {
  const generate = between(source, 'async function generate', 'function saveResult')
  assert.ok(generate.includes('cancelScheduledCommit()'))
  assert.ok(generate.includes('const flushed = await refreshExpanded()'))
  assert.ok(generate.includes('const file = expandedFile.value'))
  assert.ok(generate.includes('if (!flushed || !file || committedKey.value !== placementKey()) throw new Error(\'扩图画布还没准备好，请稍后重试\')'))
  assert.ok(generate.includes('placement: { ...sourcePlacementRect.value }'))
  assert.ok(generate.includes("form.append('images', file, file.name)"))
  assert.ok(generate.includes('form.append(\'size\', `${targetSize.value.width}x${targetSize.value.height}`)'))
  assert.ok(!generate.includes('for (let attempt = 0; attempt < 3'))
  assert.ok(!generate.includes('previewRaf'))
})

test('Expand still watches the target-shape inputs and resets the source transform', () => {
  assert.ok(source.includes('watch([expandMode, presetRatio, presetTier, direction, percent], () => { resetSourceTransform(); void refreshExpanded() })'))
  assert.ok(source.includes('const targetSize = computed(() => {'))
  assert.ok(source.includes('fitSourceScale'))
  assert.ok(source.includes('sourceCropped'))
})

test('lifecycle cancels timers/encoders and releases the cached base canvas', () => {
  const unmount = between(source, 'onBeforeUnmount(() => {', '})')
  for (const token of ['validationRun += 1', 'commitRun += 1', 'sourceApplyRun += 1', 'cancelScheduledCommit()', 'backdropBase.canvas.width = 0', 'backdropBase.canvas.height = 0', 'backdropBase = null', 'sourceImage = null', 'URL.revokeObjectURL(sourceObjectUrl)']) {
    assert.ok(unmount.includes(token), `unmount contract missing: ${token}`)
  }
  assert.ok(!unmount.includes('previewObjectUrl'))
})

test('drop wiring uses the shared composable with busy guards', () => {
  assert.ok(source.includes('<ImageDropOverlay :visible="dropDragging" />'))
  assert.ok(source.includes("const { dragging: dropDragging } = useImageFileDrop({"))
  const start = source.indexOf('const { dragging: dropDragging } = useImageFileDrop({')
  const options = source.slice(start, source.indexOf('\n})', start))
  assert.ok(options.includes('enabled: () => !running.value && !fitCropBusy.value'))
  assert.ok(options.includes('if (file) await applySourceFile(file)'))
  assert.ok(options.includes('error.value = describeImageDropResult(result)'))
  assert.ok(options.includes("error.value = '正在处理当前图片，请稍后再拖入新的底图'"))
  assert.ok(!options.includes('workshopApi'))
})

test('new preview layer styles keep pointer events on the stage and clip like the canvas', () => {
  const style = descriptor.styles.map((item) => item.content).join('\n')
  assert.ok(style.includes('.up-genboxexpand__stage { position: relative; flex: none; overflow: hidden;'))
  assert.ok(style.includes('touch-action: none;'))
  assert.ok(style.includes('.up-genboxexpand__canvas { display: flex; justify-content: center;'))
  assert.ok(style.includes('.up-genboxexpand__backdrop { position: absolute; inset: 0; display: block; width: 100%; height: 100%; pointer-events: none; }'))
  assert.ok(style.includes('.up-genboxexpand__source { position: absolute; display: block; max-width: none; pointer-events: none; user-select: none; -webkit-user-drag: none; }'))
  assert.ok(style.includes('.up-genboxexpand__stage > .up-genboxexpand__source { min-height: 0; border: 0; border-radius: 0; background: transparent; overflow: visible; align-items: normal; justify-content: normal; }'), 'overlay img resets the old form-thumbnail box styles')
  assert.ok(!style.includes('.up-genboxexpand__canvas img'), 'old flat-preview img rule removed')
})

console.log(`\nPASS ${passed} genboxExpandPreviewSfc tests`)
