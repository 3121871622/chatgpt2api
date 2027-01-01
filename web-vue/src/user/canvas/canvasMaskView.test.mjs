// SFC compile + static contract for Canvas 局部重绘 (mask) in CanvasWorkbenchView.
// Run from web-vue:  node src/user/canvas/canvasMaskView.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')
const editorFile = path.resolve(here, '../components/KlongMaskEditor.vue')
const klongFile = path.resolve(here, '../views/KlongView.vue')

for (const file of [viewFile, editorFile, klongFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  const id = 'canvas-mask-test'
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, `${path.basename(file)} script compiles`)
  if (descriptor.template) {
    const template = compileTemplate({
      source: descriptor.template.content,
      filename: file,
      id,
      compilerOptions: { bindingMetadata: script.bindings },
    })
    assert.equal(template.errors.length, 0, `${path.basename(file)} template errors:\n${template.errors.map(String).join('\n')}`)
  }
  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: file, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `${path.basename(file)} style errors:\n${result.errors.map(String).join('\n')}`)
  }
  console.log(`PASS ${path.basename(file)} SFC compile (script + template + ${descriptor.styles.length} style block(s))`)
}

const view = await readFile(viewFile, 'utf8')
const editor = await readFile(editorFile, 'utf8')

// Entry points: selected-node toolbar + right-click menu, only when an image is primary.
assert.ok(view.includes('@click="openSelectedMaskEditor"'), 'selected-node toolbar exposes 局部重绘')
assert.ok(view.includes('@click="closeContextMenu(); openSelectedMaskEditor()">局部重绘</button>'), 'context menu exposes 局部重绘')
assert.ok(view.includes(':disabled="genBusy || maskOpening"'), 'entry is disabled while generating / loading the source image')
assert.ok(view.includes("{{ maskOpening ? '读取图片…' : '局部重绘' }}"), 'entry shows the fetch state')

// Applied-mask banner + clear button + blocked-generate guard.
assert.ok(view.includes('<strong>局部重绘蒙版已就绪</strong>'), 'generator panel shows the 局部重绘蒙版已就绪 hint')
assert.ok(view.includes('@click="clearCanvasMask">清除蒙版</button>'), 'generator panel exposes 清除蒙版')
assert.ok(view.includes(':disabled="genBusy || !!maskTargetIssue"'), 'generate is disabled while the mask is blocked')
assert.ok(view.includes('supportsMask: capabilities.supports_mask'), 'request guard uses the model capabilities supports_mask')
assert.ok(view.includes('supportsMask: genCapabilities.value.supports_mask'), 'panel guard uses the selected model supports_mask')

// Shares KlongMaskEditor while keeping Klong's default copy/behavior.
assert.ok(view.includes('title="画布局部重绘蒙版"') && view.includes('eyebrow="CANVAS · 局部重绘"'), 'Canvas supplies the optional title/eyebrow')
assert.ok(view.includes(':existing-mask="maskEditorExistingMask"'), 're-opening the editor restores the applied mask')
assert.ok(editor.includes("title: '在线画蒙版'") && editor.includes("eyebrow: '对话画师 · 蒙版编辑'"), 'Klong default copy is unchanged')

// The paid request is only built in generateForNode, as multipart edit.
assert.ok(view.includes("form.append('prompt', canvasMaskPrompt(prompt))"), 'mask prompt carries the repaint-only instruction')
assert.ok(view.includes("form.append('images', maskDraft.sourceFile, maskDraft.sourceFile.name)"), 'images field carries the primary image File')
assert.ok(view.includes("form.append('mask', maskDraft.mask, maskDraft.mask.name)"), 'mask field carries the exported PNG File')
assert.ok(view.includes("form.append('response_format', 'url')"), 'response_format=url')
assert.ok(view.includes('result = await workshopApi.edit(form)'), 'mask path calls workshopApi.edit(FormData)')
assert.ok(view.includes('if (maskDraft) node.metadata.imageEditMode = \'mask\''), 'edit provenance records imageEditMode=mask')
assert.ok(view.includes('const isEdit = !!maskDraft || referenceUrls.length > 0'), 'mask always takes the image-edit success branch')

// Lifecycle: mask state + object URL never leak across nodes or after close/unmount.
assert.ok(view.includes('if (canvasMask.value && canvasMask.value.nodeId !== id) clearCanvasMask()'), 'generatorNodeId change clears the mask')
assert.ok(view.includes('if (maskDraft && canvasMask.value === maskDraft) clearCanvasMask()'), 'success clears only the mask that was sent')
assert.ok((view.match(/resetMaskState\(\)/g) || []).length >= 3, 'close / reload / unmount reset the mask state')
assert.ok(view.includes('URL.revokeObjectURL(canvasMask.value.previewUrl)'), 'mask preview object URL is revoked')
assert.ok(view.includes('watch(maskSourceValid'), 'source image changes invalidate the pending mask')

// 2.8.52 P0 fix: the template click event must not be treated as a node id.
assert.ok(view.includes("const expectedId = typeof expectedNodeId === 'string' ? expectedNodeId : ''"), 'generateForNode(expectedNodeId) P0 fix preserved')

// QA 2.8.53 P2-3: a mask request records only the one image it actually sent.
assert.ok(
  view.includes("node.metadata.references = [{ kind: 'image' as const, url: maskDraft.sourceUrl }]"),
  'mask request records only the uploaded primary image in metadata.references',
)
assert.equal(/if \(isEdit\) node\.metadata\.references = /.test(view), false, 'unconditional multi-reference metadata write is gone')
assert.ok(
  view.includes("} else if (isEdit) {\n    node.metadata.references = referenceUrls.map((url) => ({ kind: 'image' as const, url }))"),
  'non-mask edit branch keeps the existing multi-reference metadata',
)
const maskRequestStart = view.indexOf('    if (maskDraft) {\n      // multipart like Klong')
const maskRequestEnd = view.indexOf('    } else if (isEdit) {\n      result = await workshopApi.editByUrl', maskRequestStart)
assert.ok(maskRequestStart > 0 && maskRequestEnd > maskRequestStart, 'mask request branch was found')
const maskRequestBody = view.slice(maskRequestStart, maskRequestEnd)
assert.ok(
  maskRequestBody.includes("form.append('images', maskDraft.sourceFile, maskDraft.sourceFile.name)")
    && maskRequestBody.includes("form.append('mask', maskDraft.mask, maskDraft.mask.name)"),
  'mask payload only carries the source File + mask File',
)
assert.equal(maskRequestBody.includes('referenceUrls'), false, 'mask payload never iterates connected referenceUrls')

// QA 2.8.53 P2-3: retry after a cleared mask must not silently send a paid edit.
assert.ok(view.includes("const CANVAS_MASK_RETRY_BLOCKED = '蒙版已清除，请重新绘制蒙版后再生成；本次不会自动重试'"), 'retry guard has the explicit user-facing message')
assert.ok(view.includes('function hasPendingMaskForNode(node: CanvasNodeData): boolean {'), 'pending-mask usability helper exists')
const maskHelperBody = view.slice(view.indexOf('function hasPendingMaskForNode'), view.indexOf('function hasPendingMaskForNode') + 700)
assert.ok(
  maskHelperBody.includes('mask.nodeId !== node.id')
    && maskHelperBody.includes('canvasMaskSourceMatches(mask, {')
    && maskHelperBody.includes('imageId: activeImageId(node)')
    && maskHelperBody.includes('imageUrl: absoluteImageUrl(primaryImage(node))'),
  'pending-mask helper revalidates the node id and current primary image',
)
const retryStart = view.indexOf('async function retryGenerationForNode')
const retryEnd = view.indexOf('watch(\n  () => selectedActionNode.value?.id', retryStart)
assert.ok(retryStart > 0 && retryEnd > retryStart, 'retryGenerationForNode was found')
const retryBody = view.slice(retryStart, retryEnd)
assert.ok(retryBody.includes("node.metadata.imageEditMode === 'mask' && !hasPendingMaskForNode(node)"), 'retry blocks when a mask edit lost its pending mask')
assert.ok(retryBody.includes('genError.value = CANVAS_MASK_RETRY_BLOCKED'), 'retry shows the explanation in the generator panel')
assert.ok(
  retryBody.indexOf('CANVAS_MASK_RETRY_BLOCKED') < retryBody.indexOf('await generateForNode(node.id)'),
  'guard returns before the automatic paid generate',
)

// 2.8.55 KL-09: shared KlongMaskEditor feather control (export-only, default 0).
const maskFeather = await readFile(path.resolve(here, 'maskFeather.ts'), 'utf8')
assert.ok(
  editor.includes("import { clampMaskFeather, featherMaskImageData } from '../canvas/maskFeather'"),
  'KlongMaskEditor uses the pure alpha feather helper',
)
assert.ok(editor.includes('const featherPx = ref(0)'), 'feather defaults to 0 px')
assert.ok(editor.includes('v-model.number="featherPx"'), 'feather is a numeric two-way bound range control')
assert.match(editor, /v-model\.number="featherPx"\s+type="range"\s+min="0"\s+max="24"\s+step="1"/, 'feather slider spans 0-24 px in 1 px steps')
assert.ok(editor.includes('aria-label="蒙版羽化（导出时应用）"'), 'feather slider has an accessible label')
assert.ok(editor.includes(':aria-valuetext="`羽化 ${featherPx} 像素，导出时应用`"'), 'feather slider exposes aria-valuetext')
assert.ok(editor.includes('aria-describedby="klongmask-feather-help"'), 'feather slider is described by its hint')
assert.ok(editor.includes('id="klongmask-feather-help"'), 'feather hint target exists')
assert.ok(editor.includes('羽化（导出时应用）') && editor.includes('导出时应用，预览不显示羽化'), 'UI copy says the preview is not feathered and feather is applied at export')
assert.ok(editor.includes('修改羽化不会清空当前蒙版或撤销历史'), 'UI states changing feather keeps the current mask/history')
assert.equal((editor.match(/featherPx\.value = 0/g) || []).length, 2, 'opening and closing the editor reset feather to the 0 px default')

const applyStart = editor.indexOf('async function apply(): Promise<void> {')
const applyEnd = editor.indexOf('\n}\n\nwatch(', applyStart)
assert.ok(applyStart > 0 && applyEnd > applyStart, 'apply() body was found')
const applyBody = editor.slice(applyStart, applyEnd)
assert.ok(applyBody.includes('const feather = clampMaskFeather(featherPx.value)'), 'export reads the clamped feather px')
assert.ok(
  applyBody.indexOf('const feather = clampMaskFeather(featherPx.value)') < applyBody.indexOf('await new Promise'),
  'feather amount is snapshotted before the async PNG export',
)
assert.ok(applyBody.includes('if (feather > 0) {'), '0 px skips feather entirely (legacy export path stays intact)')
assert.ok(applyBody.includes('ctx.getImageData(0, 0, width, height)'), 'export reads the composed white/alpha mask pixels')
assert.ok(applyBody.includes('featherMaskImageData(pixels, feather)'), 'export feathers the exported mask pixels')
assert.ok(applyBody.includes('ctx.putImageData(pixels, 0, 0)'), 'feathered alpha is written back before toBlob')
assert.ok(maskFeather.includes('MASK_FEATHER_MAX = 24') && maskFeather.includes('MASK_FEATHER_MIN = 0'), 'helper clamps to the 0-24 px range')
assert.ok(maskFeather.includes('clampIndex'), 'helper clamps blur taps to the border instead of fading edge alpha')
assert.ok(editor.includes('.up-klongmask__feather'), 'feather control has a scoped layout hook for narrow viewports')

console.log('PASS Canvas mask entry / request / lifecycle static contract')
console.log('PASS KlongMaskEditor feather control / export wiring static contract')
console.log('\nCanvas mask SFC + static contract checks passed')
