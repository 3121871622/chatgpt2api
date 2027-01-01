// SFC compile + wiring contract for Canvas 「切图」 (dialog + workbench entry points).
// Run from web-vue:  node src/user/canvas/sliceViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasSliceDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')

for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-slice-test'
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

// ------------------------------------------------------------ workbench wiring
assert.equal((view.match(/import CanvasSliceDialog from '\.\.\/components\/canvas\/CanvasSliceDialog\.vue'/g) || []).length, 1, 'workbench imports the slice dialog')
assert.equal((view.match(/<CanvasSliceDialog/g) || []).length, 1, 'workbench mounts the slice dialog once')
assert.ok(view.includes('@close="sliceOpen = false"'), 'cancel closes the dialog without touching the document')
assert.ok(view.includes('@apply="applySliceResult"'), 'only the dialog apply event inserts slice nodes')
assert.ok(view.includes(':source="sliceSource"'), 'dialog previews the selected primary image')
assert.ok(view.includes(':title="sliceSourceTitle"'), 'dialog receives the source node title for provenance')

// Both entry points (selection toolbar + right-click menu) are gated by
// selectedImageUrl (single selected image node) and open the same dialog.
assert.equal((view.match(/openSelectedSlice/g) || []).length, 3, 'one definition + toolbar + context menu entry')
const toolbarSlice = view.match(/<button[^>]*@click="openSelectedSlice"[^>]*>切图<\/button>/)
assert.ok(toolbarSlice, 'selected image toolbar shows 切图')
assert.ok(toolbarSlice[0].includes('v-if="selectedImageUrl"'), 'toolbar 切图 is only rendered for an image selection')
const menuSlice = view.match(/<button[^>]*@click="closeContextMenu\(\); openSelectedSlice\(\)"[^>]*>切图<\/button>/)
assert.ok(menuSlice, 'right-click menu shows 切图')
assert.ok(menuSlice[0].includes('v-if="selectedImageUrl"'), 'context-menu 切图 is only rendered for an image selection')

// One undo snapshot for the whole batch, and the source node survives.
const applyStart = view.indexOf('function applySliceResult')
const applyEnd = view.indexOf('\n}\n', applyStart)
assert.ok(applyStart > 0 && applyEnd > applyStart, 'applySliceResult exists')
const applyBody = view.slice(applyStart, applyEnd)
assert.equal((applyBody.match(/rememberSnapshot\(before\)/g) || []).length, 1, 'exactly one undo snapshot for the whole batch')
assert.ok(applyBody.includes('current.nodes.push(...nodes)'), 'all slice nodes are pushed together')
assert.ok(!applyBody.includes('current.nodes ='), 'source nodes are never removed')
assert.ok(applyBody.includes('buildSliceNodes({'), 'node assembly comes from the tested pure helper')
assert.ok(applyBody.includes('activeImageId(node) !== sliceSourceImageId.value'), 'stale primary image is rejected at insert time')
assert.ok(applyBody.includes('toastError('), 'invalid/stale results surface a toast')

// Keyboard shortcuts must not fire while the (teleported) dialog is open.
const guard = view.match(/if \([^\n]*sliceOpen\.value[^\n]*\) return/)
assert.ok(guard, 'onKeyDown bails out while the slice dialog is open')
assert.ok(view.includes('sliceOpen.value = false'), 'loadDoc closes a stale slice dialog')

// --------------------------------------------------------------- dialog logic
assert.equal((dialog.match(/workshopApi\.uploadImage\(/g) || []).length, 1, 'one upload call per tile in the sequential loop')
assert.ok(dialog.includes("credentials: 'same-origin'"), 'the source is fetched with same-origin credentials')
assert.ok(dialog.includes("canvas.toBlob(resolve, 'image/png')"), 'tiles are exported as PNG')
assert.ok(dialog.includes('context.drawImage(image, tile.x, tile.y, tile.width, tile.height, 0, 0, tile.width, tile.height)'), 'tile pixels are copied 1:1 from the natural-pixel rect')
assert.ok(dialog.includes('sliceGridTiles(plannedGrid, naturalWidth.value, naturalHeight.value)'), 'tile rects come from the tested pure helper')
assert.ok(dialog.includes("emit('apply', { sourceUrl: props.source, grid: plannedGrid, tiles: resultTiles })"), 'apply emits only after the upload loop completes')
assert.ok(dialog.includes(':closable="!applying"'), 'Esc / backdrop / close are blocked while uploading')
assert.ok(dialog.includes('@click="apply"'), 'the explicit 切图并插入 button is the only apply trigger')
assert.ok(dialog.includes(':disabled="applying || !canApply"'), 'apply is disabled while busy / invalid')
assert.ok(dialog.includes('切图并插入'), 'apply button copy')
assert.ok(dialog.includes('type="number"') && dialog.includes('min="1"') && dialog.includes(':max="maxRows"'), 'row/col inputs are bounded numeric fields')
assert.equal((dialog.match(/aria-label="增加(行|列)数"/g) || []).length, 2, 'stepper buttons have accessible names')
assert.ok(dialog.includes('role="progressbar"'), 'upload progress is exposed to assistive tech')
assert.ok(dialog.includes('已成功上传 ${done} / ${planned.length} 片'), 'partial-failure message counts uploaded tiles')

// The dialog must never mutate the document itself: only emits.
assert.ok(!dialog.includes('canvasDocuments'), 'dialog does not touch the canvas store')
assert.ok(!dialog.includes('doc.value'), 'dialog does not mutate canvas nodes')
// Upload happens only inside apply(): the preview path just binds <img :src>.
const applyFn = dialog.indexOf('async function apply(): Promise<void>')
assert.ok(applyFn > 0)
const beforeApply = dialog.slice(0, applyFn)
assert.ok(!beforeApply.includes('workshopApi.uploadImage'), 'no upload is triggered before the user clicks apply')
assert.ok(!beforeApply.includes("credentials: 'same-origin'"), 'no source fetch happens before the user clicks apply')
assert.ok(dialog.includes('@media (max-width: 760px)'), 'dialog stacks into one column on narrow screens (390px)')

console.log('PASS slice dialog + workbench wiring contract (entry points, apply-only upload, single undo, progress, a11y)')
console.log('\nCanvas slice SFC compile checks passed')
