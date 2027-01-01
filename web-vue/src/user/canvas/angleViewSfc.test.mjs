// SFC compile + wiring contract for Canvas 「AI 多角度」 (dialog + workbench entry points).
// Run from web-vue:  node src/user/canvas/angleViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasAngleDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')

for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-angle-test'
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, `${path.basename(file)} script compiles`)

  const template = compileTemplate({
    source: descriptor.template.content,
    filename: file,
    id,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.equal(template.errors.length, 0, `${path.basename(file)} template errors:\n${template.errors.map(String).join('\n')}`)

  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: file, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `${path.basename(file)} style errors:\n${result.errors.map(String).join('\n')}`)
  }
  console.log(`PASS ${path.basename(file)} SFC compile (script + template + ${descriptor.styles.length} style block(s))`)
}

const dialog = await readFile(dialogFile, 'utf8')
const view = await readFile(viewFile, 'utf8')
const dialogTemplate = dialog.slice(0, dialog.lastIndexOf('</template>'))

/** Extract a top-level function by signature, counting braces (template ${...} pairs stay balanced). */
function functionBody(source, signature) {
  const start = source.indexOf(signature)
  assert.ok(start >= 0, `missing function: ${signature}`)
  const open = source.indexOf('{', start)
  assert.ok(open > start, `no body for: ${signature}`)
  let depth = 0
  for (let index = open; index < source.length; index += 1) {
    if (source[index] === '{') depth += 1
    else if (source[index] === '}') {
      depth -= 1
      if (depth === 0) return source.slice(start, index + 1)
    }
  }
  throw new Error(`unterminated function: ${signature}`)
}

// =================================================================== dialog
// Same-origin absolute URL guard + tested prompt helper (no inline prompt copy).
assert.ok(dialog.includes('angleSourceProblem(props.source, window.location.origin)'), 'dialog re-checks the absolute same-origin source before paying')
assert.ok(dialog.includes('buildAnglePrompt(next)'), 'the prompt comes from the tested helper')
assert.ok(dialog.includes('CANVAS_ANGLE_DEFAULTS'), 'defaults come from the tested helper')
assert.ok(dialog.includes('anglePreviewTransform(params.value)'), 'CSS-3D transform comes from the tested helper')
assert.ok(dialog.includes('angleValueText('), 'aria-valuetext uses the tested helper')

// Only the explicit AI 生成 click may call the paid edit endpoint.
assert.equal((dialog.match(/workshopApi\.editByUrl\(/g) || []).length, 1, 'exactly one paid edit call site')
assert.ok(dialog.includes('ensureCreativeCatalog(\'image.edit\')'), 'models come from the image.edit catalog')
assert.ok(dialog.includes('n: 1,'), 'n is always 1')
assert.ok(dialog.includes("quality: 'auto',"), 'quality is auto')
assert.ok(dialog.includes('image_url: props.source,'), 'only the current primary image URL is sent')
assert.ok(!dialog.includes('image_url: ['), 'image_url is a single URL, never an array of other refs')
assert.ok(!dialog.includes('generatorReferenceUrls'), 'no connected reference images are mixed in')
assert.ok(dialog.includes('images: [images[0]]'), 'only the first reply image is emitted (n=1)')
assert.ok(dialog.includes('height: Number(entry?.height) > 0'), 'result natural dimensions are kept when returned')

const generateStart = dialog.indexOf('async function generate(): Promise<void>')
assert.ok(generateStart > 0, 'generate() exists')
const beforeGenerate = dialog.slice(0, generateStart)
assert.ok(!beforeGenerate.includes('workshopApi.editByUrl'), 'opening / previewing / changing sliders never sends the paid request')
assert.ok(!beforeGenerate.includes('await workshopApi.'), 'no other paid API is called before the explicit generate button')

const generateBody = functionBody(dialog, 'async function generate(): Promise<void>')
assert.ok(generateBody.includes('if (submitting.value || disposed) return'), 'double-click / disposed guard')
assert.ok(generateBody.indexOf('submitting.value = true') < generateBody.indexOf('await workshopApi.editByUrl'), 'busy flag flips before the request is awaited')
assert.equal((generateBody.match(/workshopApi\.editByUrl\(/g) || []).length, 1, 'one request per click')
assert.ok(!generateBody.includes('setTimeout') && !generateBody.includes('setInterval'), 'no automatic retry timer')
assert.ok(generateBody.includes('if (disposed || run !== submitRun) return'), 'stale run cannot emit a result')
assert.ok(generateBody.includes("emit('apply', {"), 'apply is emitted only after a successful request')
assert.ok(generateBody.indexOf("emit('apply', {") > generateBody.indexOf('await workshopApi.editByUrl'), 'emits after awaiting the result')
assert.ok(generateBody.includes('images: [images[0]]'), 'emits only the first image')
assert.ok(generateBody.includes("if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')"), 'empty reply is treated as failure')
assert.ok(generateBody.includes('error.value = errorMessage(err'), 'failure keeps the dialog open with a retryable message')
assert.ok(generateBody.includes('if (run === submitRun) submitting.value = false'), 'busy flag is released for retry')

assert.ok(dialog.includes(':closable="!submitting"'), 'Esc / backdrop / × are blocked while the paid request runs')
assert.ok(dialog.includes('if (!submitting.value) emit(\'close\')'), 'cancel never closes during submit')
assert.ok(dialog.includes('@click="requestClose"'), 'cancel button uses the guarded close')
assert.ok(dialog.includes('@click="generate"'), 'the AI 生成 button is the only generate trigger')
assert.ok(dialog.includes(':disabled="!canGenerate"'), 'AI 生成 is disabled while loading / busy')
assert.ok(dialog.includes('AI 生成'), 'AI 生成 button copy')
assert.ok(dialog.includes('>重置</button>') || /重置\s*<\/button>/.test(dialog), 'reset button copy')
assert.ok(dialog.includes('resetParams'), 'reset restores defaults')

// Sliders: exact ranges/steps + numeric display + aria-valuetext.
assert.equal((dialogTemplate.match(/type="range"/g) || []).length, 3, 'three range sliders')
assert.ok(/min="-60"\s+max="60"\s+step="1"/.test(dialog), 'horizontal slider is -60..60 step 1')
assert.ok(/min="-45"\s+max="45"\s+step="1"/.test(dialog), 'pitch slider is -45..45 step 1')
assert.ok(/min="1"\s+max="10"\s+step="0.1"/.test(dialog), 'camera distance slider is 1..10 step 0.1')
assert.equal((dialog.match(/:aria-valuetext=/g) || []).length, 3, 'every slider exposes aria-valuetext')
assert.ok(dialog.includes(':aria-valuetext="horizontalAria"') && dialog.includes(':aria-valuetext="pitchAria"') && dialog.includes(':aria-valuetext="distanceAria"'))
assert.ok(dialog.includes('aria-label="左右角度"') && dialog.includes('aria-label="俯仰角度"') && dialog.includes('aria-label="镜头距离"'))
assert.equal((dialog.match(/:aria-pressed=/g) || []).length, 2, '标准 / 广角 are pressed-state toggle buttons')
assert.ok(dialog.includes('>标准</button>') && dialog.includes('>广角</button>'), 'standard is the default (wideAngle defaults false in helper)')
assert.ok(dialog.includes('horizontalDisplay') && dialog.includes('pitchDisplay') && dialog.includes('distanceDisplay'), 'numeric values are displayed')
assert.ok(dialog.includes('toFixed(1)'), 'camera distance shows one decimal')

// Price / wallet / balance.
assert.ok(dialog.includes('billingApi.summary()'), 'wallet balance is read from the existing billing summary')
assert.ok(dialog.includes("formatMoney(balanceCents)") && dialog.includes('当前可用余额'), 'balance is displayed')
assert.ok(dialog.includes('使用当前账号余额，按次计费；失败不扣费。'), 'wallet hint copy')
assert.ok(dialog.includes('priceHint') && dialog.includes('priceText(item)') && dialog.includes('effectivePriceCents(item)'), 'model price is shown from the catalog price fields')
assert.ok(dialog.includes('正在读取图像编辑模型') && dialog.includes('重新加载模型'), 'catalog loading / retry states')
assert.ok(dialog.includes('本次不会自动重试') && dialog.includes('也不会写入画布'), 'failure copy explains no auto retry and no canvas write')

// 390 behaviour + no HTML injection.
assert.ok(dialog.includes('@media (max-width: 760px)'), 'dialog stacks its grid for narrow screens (390px)')
assert.ok(!dialog.includes('v-html') && !dialog.includes('innerHTML'), 'dialog never injects rendered HTML')
assert.ok(!dialog.includes('canvasDocuments') && !dialog.includes('doc.value'), 'dialog never mutates the canvas document itself')
assert.ok(dialog.includes("emit('apply', {") && dialog.includes('CanvasAngleResult'), 'dialog emits a typed apply payload')

// ===================================================================== view
assert.equal((view.match(/import CanvasAngleDialog from '\.\.\/components\/canvas\/CanvasAngleDialog\.vue'/g) || []).length, 1, 'workbench imports the angle dialog')
assert.equal((view.match(/<CanvasAngleDialog/g) || []).length, 1, 'workbench mounts the angle dialog once')
assert.ok(view.includes(':source="angleSource"'), 'dialog previews the captured primary image')
assert.ok(view.includes(':title="angleSourceTitle"'), 'dialog receives the source node title')
assert.ok(view.includes('@close="angleOpen = false"'), 'cancel closes without touching the document')
assert.ok(view.includes('@apply="applyAngleResult"'), 'only a successful dialog result reaches the apply handler')
assert.equal((view.match(/applyAngleResultToNode\(/g) || []).length, 1, 'the tested pure helper is the only node mutator')

// Both entry points (selection toolbar + right-click menu) appear for a single-image selection.
assert.equal((view.match(/openSelectedAngle/g) || []).length, 3, 'one definition + toolbar + context menu entry')
const toolbarAngle = view.match(/<button[^>]*@click="openSelectedAngle"[^>]*>多角度<\/button>/)
assert.ok(toolbarAngle, 'selected image toolbar shows 多角度')
assert.ok(toolbarAngle[0].includes('v-if="selectedImageUrl"'), 'toolbar 多角度 only renders for an image selection')
const menuAngle = view.match(/<button[^>]*@click="closeContextMenu\(\); openSelectedAngle\(\)"[^>]*>多角度<\/button>/)
assert.ok(menuAngle, 'right-click menu shows 多角度')
assert.ok(menuAngle[0].includes('v-if="selectedImageUrl"'), 'context-menu 多角度 only renders for an image selection')

const openAngleBody = functionBody(view, 'function openSelectedAngle(): void')
assert.ok(openAngleBody.includes('const sourceUrl = absoluteImageUrl(url)'), 'opening resolves the current primary URL to an absolute URL')
assert.ok(openAngleBody.includes('angleSourceProblem(sourceUrl, window.location.origin)'), 'opening rejects non-same-origin / non-/images/ sources')
assert.ok(openAngleBody.includes('angleSourceImageId.value = activeImageId(node)'), 'opening snapshots the primary image id')
assert.ok(openAngleBody.includes('angleSourceRaw.value = url'), 'opening snapshots the stored primary URL for staleness')
assert.ok(openAngleBody.includes('angleOpen.value = true'), 'opening only opens the dialog')
assert.ok(!openAngleBody.includes('workshopApi') && !openAngleBody.includes('fetch('), 'opening the dialog never calls the paid API or fetches')

const applyAngleBody = functionBody(view, 'function applyAngleResult(result: CanvasAngleResult): void')
assert.equal((applyAngleBody.match(/takeSnapshot\(\)/g) || []).length, 1, 'one undo snapshot is taken per apply')
assert.equal((applyAngleBody.match(/rememberSnapshot\(before\)/g) || []).length, 1, 'exactly one undo snapshot is recorded for the append')
assert.ok(applyAngleBody.indexOf('rememberSnapshot(before)') > applyAngleBody.indexOf('if (!outcome.applied)'), 'failed / stale results never record an undo snapshot')
assert.ok(applyAngleBody.includes('applyAngleResultToNode(node, {'), 'node mutation comes from the tested pure helper')
assert.ok(applyAngleBody.includes('expectedImageId: angleSourceImageId.value'), 'apply re-checks the primary image id')
assert.ok(applyAngleBody.includes('expectedImageUrl: angleSourceRaw.value'), 'apply re-checks the primary image URL')
assert.ok(applyAngleBody.includes('sourceUrl: angleSource.value'), 'provenance records the absolute same-origin source actually sent')
assert.ok(applyAngleBody.includes('images: result.images'), 'apply passes the reply images from the successful edit')
assert.ok(applyAngleBody.includes('toastError('), 'rejected / stale results surface a toast')
assert.ok(applyAngleBody.includes('已把多角度结果加入当前节点'), 'success toast')
assert.ok(applyAngleBody.includes('angleOpen.value = false'), 'apply closes the dialog')

// Background shortcuts: all big keyboard handlers must bail while the dialog is open.
const keyDownBody = functionBody(view, 'function onKeyDown(event: KeyboardEvent): void')
assert.ok(keyDownBody.includes('angleOpen.value'), 'onKeyDown bails out while the angle dialog is open')
assert.ok(keyDownBody.indexOf('angleOpen.value') < keyDownBody.indexOf("event.key === 'Escape'"), 'angle guard is before the Escape shortcut')

// Lifecycle: reload / close panel / switch node all close the angle dialog.
const loadDocBody = functionBody(view, 'async function loadDoc(): Promise<void>')
assert.ok(loadDocBody.includes('angleOpen.value = false'), 'loadDoc closes a stale angle dialog')
const closeGeneratorBody = functionBody(view, 'function closeGenerator(): void')
assert.ok(closeGeneratorBody.includes('angleOpen.value = false'), 'closing the generator panel closes the angle dialog')
const unmountBody = functionBody(view, 'function onBeforeUnmount(): void')
assert.ok(unmountBody.includes('angleOpen.value = false'), 'unmount closes the angle dialog')
assert.ok(view.includes('if (angleOpen.value && id !== angleTargetNodeId.value) angleOpen.value = false'), 'selection change / multi-select closes the angle dialog')
assert.ok(view.includes('angleTargetNodeId.value = node.id') && view.includes('angleTargetNodeId.value'), 'angle dialog is bound to its target node')

console.log('PASS angle dialog + workbench wiring contract (entry points, paid-only generate, stale guards, single undo, a11y)')
console.log('\nCanvas angle SFC compile checks passed')
