// SFC compile + static wiring contract for the six non-canvas image entries.
// Run from web-vue:
//   node src/user/composables/imageDropSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const userRoot = path.resolve(here, '..')
const viewPath = (name) => path.join(userRoot, 'views', name)
const overlayPath = path.join(userRoot, 'components', 'ImageDropOverlay.vue')
const composablePath = path.join(here, 'useImageFileDrop.ts')
const composableSource = await readFile(composablePath, 'utf8')

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

async function compileSfc(filePath, id) {
  const source = await readFile(filePath, 'utf8')
  const { descriptor, errors } = parse(source, { filename: filePath })
  assert.equal(errors.length, 0, `${filePath} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${filePath} has a template`)
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, `${filePath} script compiles`)
  const template = compileTemplate({
    source: descriptor.template.content,
    filename: filePath,
    id,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.equal(template.errors.length, 0, `${filePath} template errors:\n${template.errors.map(String).join('\n')}`)
  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: filePath, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `${filePath} style errors:\n${result.errors.map(String).join('\n')}`)
  }
  return source
}

const contracts = [
  {
    file: 'GenBoxEditView.vue',
    loaderCall: 'if (file) applySourceFile(file)',
    guardTokens: ['!running.value', '!eraseBusy.value', '!eraseLoading.value', '!eraseOpen.value', '!cropOpen.value', '!transformOpen.value'],
    changeBinding: '@change="pickFile"',
    validators: [
      "if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }",
      "if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }",
    ],
  },
  {
    file: 'GenBoxExpandView.vue',
    loaderCall: 'if (file) await applySourceFile(file)',
    guardTokens: ['!running.value', '!fitCropBusy.value'],
    changeBinding: '@change="pickFile"',
    validators: [
      "if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }",
      "if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }",
    ],
  },
  {
    file: 'GenBoxCutoutView.vue',
    loaderCall: 'if (file) applySourceFile(file)',
    guardTokens: ['!processing.value', '!inserting.value'],
    changeBinding: '@change="pickFile"',
    validators: [
      "if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }",
      "if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }",
    ],
  },
  {
    file: 'KlongView.vue',
    loaderCall: 'if (file) applyReferenceFile(file)',
    guardTokens: ['!generatingAny.value', '!maskEditorOpen.value', '!busy.value'],
    changeBinding: '@change="pickReference"',
    validators: [
      "if (!file.type.startsWith('image/')) { error.value = '请选择图片文件作为参考图'; return }",
      "if (file.size > 50 * 1024 * 1024) { error.value = '参考图不能超过 50MB'; return }",
    ],
  },
  {
    file: 'KlongStudioView.vue',
    loaderCall: 'if (file) applyReferenceFile(file)',
    guardTokens: ['!generating.value'],
    changeBinding: '@change="pickReference"',
    validators: [
      "if (!file.type.startsWith('image/')) { toastError('请选择图片文件作为参考图'); return }",
      "if (file.size > 50 * 1024 * 1024) { toastError('参考图不能超过 50MB'); return }",
    ],
  },
  {
    file: 'WorkshopCreateView.vue',
    loaderCall: 'addReferenceFileList(files)',
    guardTokens: ['isEdit.value', '!generating.value'],
    changeBinding: '@change="addReferenceFiles"',
    validators: [
      "if (!file.type.startsWith('image/')) { toastError(`${file.name} 不是图片文件`); continue }",
      "if (file.size > 50 * 1024 * 1024) { toastError(`${file.name} 超过 50MB`); continue }",
    ],
    describe: false,
  },
]

const sources = new Map()
for (const contract of contracts) {
  const pathForView = viewPath(contract.file)
  const source = await compileSfc(pathForView, `drop-${contract.file.replace('.vue', '')}`)
  sources.set(contract.file, source)
  console.log(`PASS ${contract.file} SFC compile (script + template + style)`)
}
const overlaySource = await compileSfc(overlayPath, 'drop-overlay')
console.log('PASS ImageDropOverlay.vue SFC compile (script + template + style)')

for (const contract of contracts) {
  const source = sources.get(contract.file)
  test(`${contract.file}: imports the shared overlay + composable and keeps click-to-pick`, () => {
    assert.ok(source.includes("import ImageDropOverlay from '../components/ImageDropOverlay.vue'"), 'shared overlay imported')
    assert.ok(source.includes('<ImageDropOverlay :visible="dropDragging" />'), 'overlay bound to composable dragging state')
    assert.ok(source.includes("import { useImageFileDrop } from '../composables/useImageFileDrop'"), 'composable imported')
    if (contract.describe !== false) {
      assert.ok(source.includes("import { describeImageDropResult } from '../composables/imageDrop'"), 'notice helper imported')
      assert.ok(source.includes('describeImageDropResult(result)'), 'rejections rendered through the notice helper')
    }
    assert.ok(source.includes(contract.changeBinding), 'existing file input handler retained')
    assert.ok(source.includes('accept="image/png,image/jpeg,image/webp,image/gif"'), 'existing accept list retained')
    for (const validator of contract.validators) {
      assert.ok(source.includes(validator), `existing validator retained: ${validator}`)
    }
  })

  test(`${contract.file}: drop path reuses the existing loader and its guards`, () => {
    const start = source.indexOf('const { dragging: dropDragging } = useImageFileDrop({')
    assert.ok(start >= 0, 'composable call exists')
    const end = source.indexOf('\n})', start)
    assert.ok(end > start, 'composable call has an end')
    const options = source.slice(start, end)
    assert.ok(options.includes('enabled: () =>'), 'enabled guard present')
    for (const token of contract.guardTokens) assert.ok(options.includes(token), `guard token present: ${token}`)
    assert.ok(options.includes('onFiles:'), 'onFiles handler present')
    assert.ok(options.includes(contract.loaderCall), 'drop feeds the same loader used by click selection')
    assert.ok(options.includes('onRejected:'), 'rejection handler present')
    assert.ok(options.includes('onBusy:'), 'busy handler present')
    assert.ok(options.includes('onError:'), 'error handler present')
    assert.ok(!options.includes('workshopApi'), 'drop handler does not call the model API directly')
    assert.ok(!options.includes('fetch('), 'drop handler does not fetch by itself')
  })
}

test('WorkshopCreateView keeps multi-reference limit and no longer has its own drag depth logic', () => {
  const source = sources.get('WorkshopCreateView.vue')
  assert.ok(source.includes('multiple'), 'multi-reference input remains multi-select')
  assert.ok(source.includes('maxFiles: () => Math.max(0, MAX_REFERENCE_FILES - referenceFiles.value.length)'), 'drop fills only remaining slots')
  assert.ok(source.includes('最多上传 ${MAX_REFERENCE_FILES} 张参考图，已忽略超出的 ${result.overflow} 张'), 'overflow notice names the 10-image cap')
  assert.ok(source.includes(':class="{ \'is-dragging\': dropDragging }"'), 'upload region highlights from shared dragging state')
  assert.ok(!source.includes('referenceDragging'), 'old local dragging ref removed')
  assert.ok(!source.includes('onReferenceDragEnter'), 'old region-only dragenter handler removed')
  assert.ok(!source.includes('@dragenter.prevent'), 'old drag listeners removed to avoid double handling')
})

test('KlongStudioView reports overflow as info and failures as errors', () => {
  const source = sources.get('KlongStudioView.vue')
  assert.ok(source.includes("if (result.rejected.length) toastError(notice)"), 'rejections use the existing toastError channel')
  assert.ok(source.includes('else toastInfo(notice)'), 'overflow uses toastInfo')
})

test('GenBoxCutoutView stays local-only (no upload/model call in drop wiring)', () => {
  const source = sources.get('GenBoxCutoutView.vue')
  const start = source.indexOf('const { dragging: dropDragging } = useImageFileDrop({')
  const options = source.slice(start, source.indexOf('\n})', start))
  assert.ok(options.includes('applySourceFile(file)'))
  assert.ok(!options.includes('insertToCanvas'), 'drop never inserts into canvas')
  assert.ok(!options.includes('runCutout'), 'drop relies on applySourceFile to trigger the local cutout')
})

test('ImageDropOverlay is a non-blocking fixed page overlay with the required copy', () => {
  assert.ok(overlaySource.includes('<Teleport to="body">'), 'overlay teleports above the page shell')
  assert.ok(overlaySource.includes('松开以载入图片'), 'required release copy present')
  assert.ok(overlaySource.includes('role="status"') && overlaySource.includes('aria-live="polite"'), 'overlay is announced')
  assert.ok(overlaySource.includes('position: fixed') && overlaySource.includes('inset: 0'), 'overlay covers the page')
  assert.ok(overlaySource.includes('pointer-events: none'), 'overlay never blocks clicks or drag events')
  assert.ok(overlaySource.includes('max-width: min(92vw, 380px)'), 'panel fits a 390px viewport')
  assert.ok(overlaySource.includes('visible?: boolean'), 'visibility is controlled by the composable')
  assert.ok(overlaySource.includes("hint: 'PNG / JPG / WebP / GIF，单张不超过 50MB'"), 'default hint documents the accept rules')
})

test('useImageFileDrop listens on window for the whole page and detaches on unmount', () => {
  const source = composableSource
  for (const eventName of ['dragenter', 'dragover', 'dragleave', 'drop', 'blur', 'dragend']) {
    assert.ok(source.includes(`window.addEventListener('${eventName}', on`), `added: ${eventName}`)
    assert.ok(source.includes(`window.removeEventListener('${eventName}', on`), `removed: ${eventName}`)
  }
  assert.ok(source.includes('onMounted(attach)') && source.includes('onBeforeUnmount(detach)'), 'listeners are lifecycle bound')
  assert.ok(source.includes('if (attached) return'), 'attach is idempotent')
  assert.ok(source.includes('isImageDragEvent(event)'), 'only Files drags are intercepted')
  assert.ok(source.includes('event.preventDefault()'), 'file drops do not navigate the tab')
  assert.ok(source.includes("event.dataTransfer.dropEffect = active ? 'copy' : 'none'"), 'dropEffect is copy only while enabled')
  assert.ok(source.includes('resetDrag()'), 'overlay clears on drop/blur/dragend')
  assert.ok(source.includes('await options.onFiles(result.accepted)'), 'accepted files await the view loader')
  assert.ok(source.indexOf('await options.onFiles(result.accepted)') < source.indexOf('options.onRejected?.(result)'), 'rejections are reported after the loader settles')
  assert.ok(source.includes('directoryNamesFromTransfer(transfer)'), 'folder drops are detected')
  assert.ok(source.includes('maxFiles: limit'), 'limits are forwarded to the pure helper')
  assert.ok(source.includes('options.onBusy?.()'), 'busy drops explain themselves')
  assert.ok(source.includes('watch(canAccept'), 'busy state change clears the overlay')
})

console.log(`\nPASS ${passed} imageDrop SFC/static tests`)
