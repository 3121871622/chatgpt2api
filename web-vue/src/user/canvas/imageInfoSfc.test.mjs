// SFC compile + wiring contract for Canvas 「图片信息」 (read-only dialog).
// Run from web-vue:  node src/user/canvas/imageInfoSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasImageInfoDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')

for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-image-info-test'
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

function functionBody(source, signature) {
  const start = source.indexOf(signature)
  assert.ok(start >= 0, `missing function: ${signature}`)
  const open = source.indexOf('{', start)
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

// -------------------------------------------- dialog fields / read-only contract
assert.ok(dialog.includes('node.title'), 'title is shown')
assert.ok(dialog.includes('primary?.id') && dialog.includes('primary?.url'), 'primary image id and URL are shown')
assert.ok(dialog.includes("target=\"_blank\"") && dialog.includes('rel="noopener noreferrer"'), 'the URL can be opened safely in a new tab')
assert.ok(dialog.includes('navigator.clipboard.writeText(value)'), 'the URL / prompt can be copied')
assert.ok(dialog.includes('await image.decode()') && dialog.includes('image.naturalWidth') && dialog.includes('image.naturalHeight'), 'natural dimensions come from Image.decode, not a load event or metadata')
assert.ok(dialog.includes('node.metadata.model'), 'model is shown')
assert.ok(dialog.includes('promptText') && dialog.includes('node.metadata.prompt'), 'prompt is shown')
assert.ok(dialog.includes('images.length') && dialog.includes('primaryPositionLabel'), 'images count and primary position are shown')
assert.ok(dialog.includes('generationType') && dialog.includes('node.metadata.source'), 'source / generationType are shown')
assert.ok(dialog.includes('formatDateTime') && dialog.includes('canvasUpdatedAt') && dialog.includes('generatedAtLabel'), 'time fields are shown')
assert.ok(!dialog.includes('workshopApi') && !dialog.includes('fetch('), 'read-only: no API call is made')
assert.ok(!dialog.includes('canvasDocuments') && !dialog.includes('doc.value'), 'read-only: dialog never mutates the document')
assert.ok(!dialog.includes('v-html') && !dialog.includes('innerHTML'), 'no raw HTML injection')
assert.ok(dialog.includes("emit('close')"), 'dialog only emits close')
assert.ok(dialog.includes('@media (max-width: 560px)'), 'grid collapses on narrow screens')

// ---------------------------------------------------------- workbench wiring
assert.equal((view.match(/import CanvasImageInfoDialog from '\.\.\/components\/canvas\/CanvasImageInfoDialog\.vue'/g) || []).length, 1, 'workbench imports the info dialog')
assert.equal((view.match(/<CanvasImageInfoDialog/g) || []).length, 1, 'workbench mounts the info dialog once')
assert.ok(view.includes(':node="imageInfoNode"'), 'dialog reads the selected node')
assert.ok(view.includes('@close="imageInfoOpen = false"'), 'close only hides the dialog')
assert.equal((view.match(/openSelectedImageInfo/g) || []).length, 3, 'one definition + toolbar + context menu entry')
const toolbarButton = view.match(/<button[^>]*@click="openSelectedImageInfo"[^>]*>图片信息<\/button>/)
assert.ok(toolbarButton && toolbarButton[0].includes('v-if="selectedImageUrl"'), 'toolbar 图片信息 only renders for an image selection')
const menuButton = view.match(/<button[^>]*@click="closeContextMenu\(\); openSelectedImageInfo\(\)"[^>]*>图片信息<\/button>/)
assert.ok(menuButton && menuButton[0].includes('v-if="selectedImageUrl"'), 'context-menu 图片信息 only renders for an image selection')

const openBody = functionBody(view, 'function openSelectedImageInfo(): void')
assert.ok(openBody.includes('selectedActionNode.value') && openBody.includes('node.type !== \'image\''), 'open checks the selected image node')
assert.ok(!openBody.includes('workshopApi') && !openBody.includes('fetch('), 'opening the info dialog never calls an API')

const keyDownBody = functionBody(view, 'function onKeyDown(event: KeyboardEvent): void')
assert.ok(keyDownBody.includes('imageInfoOpen.value'), 'onKeyDown bails out while the info dialog is open')
const loadDocBody = functionBody(view, 'async function loadDoc(): Promise<void>')
assert.ok(loadDocBody.includes('imageInfoOpen.value = false'), 'loadDoc closes the info dialog')
const unmountBody = functionBody(view, 'function onBeforeUnmount(): void')
assert.ok(unmountBody.includes('imageInfoOpen.value = false'), 'unmount closes the info dialog')
assert.ok(view.includes('if (imageInfoOpen.value && id !== imageInfoTargetNodeId.value) imageInfoOpen.value = false'), 'selection change closes the info dialog')

console.log('PASS image info dialog + workbench wiring contract (read-only fields, Image.decode size, toolbar/menu entry)')
console.log('\nCanvas image-info SFC compile checks passed')
