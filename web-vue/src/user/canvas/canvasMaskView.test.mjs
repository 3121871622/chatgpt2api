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

console.log('PASS Canvas mask entry / request / lifecycle static contract')
console.log('\nCanvas mask SFC + static contract checks passed')
