// GenBox「AI 消除」pure helper assertions + SFC compile / static contract.
// Run from web-vue:
//   node src/user/components/genbox/genboxErase.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewPath = path.resolve(here, '../../views/GenBoxEditView.vue')
const editorPath = path.resolve(here, '../../components/KlongMaskEditor.vue')
const helperPath = path.join(here, 'genboxErase.ts')

const bundle = await build({
  entryPoints: [helperPath],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const erase = await import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].text).toString('base64')}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

const origin = 'https://genbox.test'

// ------------------------------------------------------------- pure helpers
test('erase source URL gate only accepts same-origin http(s) images', () => {
  assert.equal(erase.genboxEraseSourceUrl('/images/a.png', origin), `${origin}/images/a.png`)
  assert.equal(erase.genboxEraseSourceUrl(`${origin}/images/a.png?x=1`, origin), `${origin}/images/a.png?x=1`)
  assert.equal(erase.genboxEraseSourceUrl('images/a.png', origin), `${origin}/images/a.png`)
  assert.equal(erase.genboxEraseSourceUrl('https://evil.test/images/a.png', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('//evil.test/images/a.png', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('https://genbox.test@evil.test/images/a.png', origin), '')
  assert.equal(erase.genboxEraseSourceUrl(`https://user:pass@genbox.test/images/a.png`, origin), '')
  assert.equal(erase.genboxEraseSourceUrl('javascript:alert(1)', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('blob:https://genbox.test/abc', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('data:image/png;base64,AA==', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('   ', origin), '')
  assert.equal(erase.genboxEraseSourceUrl('/images/a.png', 'not-a-url'), '')
})

test('erase source problem explains why an external link cannot be painted', () => {
  assert.equal(erase.genboxEraseSourceProblem('/images/a.png', origin), '')
  assert.match(erase.genboxEraseSourceProblem('', origin), /底图/)
  assert.match(erase.genboxEraseSourceProblem('https://evil.test/a.png', origin), /同源/)
})

test('erase prompt default keeps the exact requested wording', () => {
  assert.equal(erase.GENBOX_ERASE_DEFAULT_PROMPT, '移除被涂抹区域内的对象，并自然补全背景；保持其它区域不变。')
  assert.equal(erase.GENBOX_ERASE_PROMPT_MAX, 2000)
  assert.equal(erase.GENBOX_ERASE_MAX_SOURCE_BYTES, 50 * 1024 * 1024)
})

test('submitted prompt appends the repaint-only instruction, the editable text stays clean', () => {
  const prompt = erase.genboxErasePrompt('  移除路人  ')
  assert.equal(prompt, '移除路人\n\n已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。')
  assert.equal(erase.genboxErasePrompt('   '), '')
})

test('erase guard blocks no draft, stale source, missing model, unsupported mask and empty prompt', () => {
  const base = {
    hasDraft: true,
    sourceId: 's1',
    currentSourceId: 's1',
    prompt: erase.GENBOX_ERASE_DEFAULT_PROMPT,
    model: 'edit-mask',
    modelAvailable: true,
    supportsMask: true,
  }
  assert.equal(erase.genboxEraseBlockReason(base), '')
  assert.match(erase.genboxEraseBlockReason({ ...base, hasDraft: false }), /AI 消除/)
  assert.match(erase.genboxEraseBlockReason({ ...base, currentSourceId: 's2' }), /底图已变化/)
  assert.match(erase.genboxEraseBlockReason({ ...base, model: '' }), /请选择/)
  assert.match(erase.genboxEraseBlockReason({ ...base, modelAvailable: false }), /没有可用/)
  assert.match(erase.genboxEraseBlockReason({ ...base, supportsMask: false }), /不支持蒙版/)
  assert.match(erase.genboxEraseBlockReason({ ...base, prompt: '   ' }), /请输入消除要求/)
  assert.match(erase.genboxEraseBlockReason({ ...base, prompt: 'x'.repeat(2001) }), /2000/)
})

test('erase multipart body carries images + mask, n=1 and no image_url', () => {
  const image = new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' })
  const mask = new Blob([new Uint8Array([4, 5])], { type: 'image/png' })
  const form = erase.genboxEraseForm({
    prompt: '移除路人',
    model: 'edit-mask',
    quality: 'high',
    size: '1024x1024',
    image,
    imageName: 'source.png',
    mask,
    maskName: 'mask.png',
  })
  assert.deepEqual(
    [...form.keys()].sort(),
    ['images', 'mask', 'model', 'n', 'prompt', 'quality', 'response_format', 'size'].sort(),
  )
  assert.equal(form.get('prompt'), '移除路人\n\n已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。')
  assert.equal(form.get('model'), 'edit-mask')
  assert.equal(form.get('n'), '1')
  assert.equal(form.get('quality'), 'high')
  assert.equal(form.get('size'), '1024x1024')
  assert.equal(form.get('response_format'), 'url')
  assert.equal(form.has('image_url'), false)
  const imageField = form.get('images')
  const maskField = form.get('mask')
  assert.equal(imageField.name, 'source.png')
  assert.equal(maskField.name, 'mask.png')
  assert.equal(imageField.type, 'image/png')
  assert.equal(imageField.size, 3)
  assert.equal(maskField.size, 2)

  const auto = erase.genboxEraseForm({ prompt: '移除路人', model: 'edit-mask', quality: '', image, imageName: 's.png', mask, maskName: 'm.png' })
  assert.equal(auto.get('quality'), 'auto')
  assert.equal(auto.has('size'), false)
  assert.equal(auto.get('n'), '1')

  assert.throws(() => erase.genboxEraseForm({ prompt: '  ', model: 'edit-mask', image, imageName: 's.png', mask, maskName: 'm.png' }), /请输入消除要求/)
  assert.throws(() => erase.genboxEraseForm({ prompt: '移除路人', model: '', image, imageName: 's.png', mask, maskName: 'm.png' }), /模型/)
  assert.throws(() => erase.genboxEraseForm({ prompt: '移除路人', model: 'edit-mask', image, imageName: 's.png', mask: null, maskName: 'm.png' }), /蒙版/)
})

// --------------------------------------------------- SFC compile + contracts
for (const file of [viewPath, editorPath]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  const id = 'genbox-erase-test'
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

const view = await readFile(viewPath, 'utf8')
const editor = await readFile(editorPath, 'utf8')
const helper = await readFile(helperPath, 'utf8')

// Entries: current source image + the latest result; both guarded by busy state.
assert.match(view, /<div v-if="sourcePreview" class="up-genboxedit__erasebar"/, 'source toolbar exposes AI 消除 only with a source image')
assert.match(view, /<button v-if="latest\.after"[^>]*data-erase-entry="version"/, 'version actions expose AI 消除 only with a result image')
assert.ok(view.includes('data-erase-entry="source"') && view.includes('@click="openEraseEditor"'), 'source entry opens the mask editor')
assert.ok(view.includes('@click="eraseFromVersion(latest.after)"'), 'version entry reuses the latest result as the erase source')
assert.ok(view.includes(':disabled="running || eraseLoading"'), 'entries are disabled while a paid call / source fetch is in flight')
assert.equal((view.match(/@click="startErase"/g) || []).length, 1, 'only the explicit 开始消除 button calls startErase')
assert.ok(view.includes('data-erase-confirm'), 'the confirmation control is marked in the DOM')

// Shared KlongMaskEditor with optional copy; its Klong defaults stay untouched.
assert.ok(view.includes(':open="eraseOpen"'))
assert.ok(view.includes(':reference-file="eraseEditor?.sourceFile || null"'))
assert.ok(view.includes(':existing-mask="eraseDraft?.mask || null"'), 're-opening the editor restores the applied mask')
assert.ok(view.includes('title="AI 消除 · 圈选要移除的区域"') && view.includes('eyebrow="GENBOX · AI 消除"'), 'GenBox supplies the optional title/eyebrow')
assert.ok(editor.includes("title: '在线画蒙版'") && editor.includes("eyebrow: '对话画师 · 蒙版编辑'"), 'KlongMaskEditor defaults are unchanged')
assert.ok(editor.includes('existingMask?: File | null'), 'the shared existingMask prop is preserved')

// Same-origin read: only local File or a same-origin URL, never a URL upload field.
const openStart = view.indexOf('async function openEraseEditor')
const openEnd = view.indexOf('\nfunction applyEraseMask', openStart)
const openBody = view.slice(openStart, openEnd)
assert.ok(openBody.includes('genboxEraseSourceUrl(sourceUrl.value, window.location.origin)'), 'source fetch uses the same-origin URL gate')
assert.ok(openBody.includes("fetch(url, { credentials: 'same-origin' })"), 'the source is fetched with same-origin credentials')
assert.ok(openBody.includes('blob.type.startsWith(\'image/\')'), 'the fetched blob must be an image')
assert.ok(openBody.includes('GENBOX_ERASE_MAX_SOURCE_BYTES'), 'the fetched source is size-capped')
assert.equal(openBody.includes('workshopApi'), false, 'opening the mask editor never calls the paid edit API')

// Applying a mask only readies the confirmation panel: still no paid request.
const applyStart = view.indexOf('function applyEraseMask')
const applyEnd = view.indexOf('\nasync function startErase', applyStart)
const applyBody = view.slice(applyStart, applyEnd)
assert.ok(applyBody.includes('eraseDraft.value = {'), 'applying stores the mask draft')
assert.ok(applyBody.includes('erasePrompt.value = GENBOX_ERASE_DEFAULT_PROMPT'), 'the prompt is prefilled only after applying a mask')
assert.ok(applyBody.includes('URL.createObjectURL(mask)'), 'the applied mask gets a preview object URL')
assert.ok(applyBody.includes('eraseOpen.value = false'), 'applying closes the mask dialog')
assert.equal(applyBody.includes('workshopApi'), false, 'applying a mask never calls the paid edit API')
assert.equal(applyBody.includes('fetch('), false, 'applying a mask never fetches')

// Confirmation panel: explicit prompt + supports_mask-only models + price/billing copy.
assert.match(view, /<section v-if="eraseDraft"[^>]*data-erase-panel/, 'the prompt/model panel appears only after a mask is applied')
assert.ok(view.includes('id="genbox-erase-prompt"') && view.includes('v-model="erasePrompt"'), 'the erase prompt is editable')
assert.ok(view.includes('v-model="eraseModel"') && view.includes('v-for="item in eraseModels"'), 'the erase model select uses the supports_mask list')
assert.ok(view.includes('normalizeModelCapabilities(item.capabilities).supports_mask'), 'supports_mask comes from the image.edit catalog capabilities')
assert.ok(view.includes('value="auto"') && view.includes('v-model="eraseQuality"'), 'quality is a dedicated select (auto default)')
assert.ok(view.includes('v-for="option in eraseSizeOptions"'), 'size comes from the selected model capabilities')
assert.ok(view.includes('{{ priceText(item) }}'), 'model options show the catalog price')
assert.ok(view.includes('{{ eraseBillingHint }}') && view.includes('使用当前账号余额计费；调用失败不扣费'), 'billing / failure wording is shown')
assert.ok(helper.includes('当前没有可用的支持蒙版模型'), 'the guard explains a missing mask model')

// Guard: same inputs the Canvas mask uses (selected capabilities + source id).
assert.ok(view.includes('hasDraft: !!eraseDraft.value'))
assert.ok(view.includes('sourceId: eraseDraft.value?.sourceId || \'\''))
assert.ok(view.includes('currentSourceId: currentSourceId.value'))
assert.ok(view.includes('supportsMask: eraseSupportsMask.value'))
assert.ok(view.includes('const eraseBlock = computed(() => genboxEraseBlockReason({'))
assert.ok(view.includes('const eraseSupportsMask = computed(() => !!eraseActiveModel.value && eraseCapabilities.value.supports_mask)'))
assert.ok(view.includes(':disabled="!!eraseBlock || running || eraseBusy"'), '开始消除 is disabled while the guard blocks')

// The paid request is built only inside startErase and only after the explicit click.
const startStart = view.indexOf('async function startErase')
const startEnd = view.indexOf('\nasync function eraseFromVersion', startStart)
assert.ok(startStart > 0 && startEnd > startStart, 'startErase body was found')
const startBody = view.slice(startStart, startEnd)
assert.ok(startBody.indexOf('if (block) { eraseError.value = block; return }') > 0, 'startErase re-checks the guard before building the request')
assert.ok(startBody.includes('const form = genboxEraseForm({'), 'the multipart body is the pure genboxEraseForm builder')
assert.ok(startBody.includes('const result = await workshopApi.edit(form)'), 'the paid call is workshopApi.edit(FormData)')
assert.equal((startBody.match(/workshopApi\.edit\(/g) || []).length, 1, 'exactly one paid edit call per confirmation')
assert.equal(startBody.includes('image_url'), false, 'no image_url upload path is used')
assert.equal(/setTimeout|setInterval/.test(startBody), false, 'no automatic retry timer inside startErase')
assert.equal((startBody.match(/startErase\(/g) || []).length, 1, 'startErase never re-invokes itself (only its declaration)')

// Success follows the existing generate() version flow; failure keeps the mask.
assert.ok(startBody.includes('const version: EditVersion = { id: uid(), before: draft.before, after: images[0], prompt: text, model: requestModel, at: Date.now() }'))
assert.ok(startBody.includes('versions.value = [version, ...versions.value].slice(0, MAX_STORED_EDIT_VERSIONS)'))
assert.ok(startBody.includes('activeId.value = version.id'))
assert.ok(startBody.includes('if (eraseDraft.value === draft) clearEraseDraft()'), 'success clears only the draft it sent')
assert.ok(view.includes('function saveLatest(): void {'), 'the existing 存入媒体库 path stays available for the new version')
const catchStart = startBody.indexOf('} catch (err) {')
assert.ok(catchStart > 0)
const catchBody = startBody.slice(catchStart)
assert.ok(catchBody.includes('保留蒙版再试'), 'failure copy explains the mask can be retried')
assert.equal(catchBody.includes('clearEraseDraft'), false, 'failure never clears the applied mask')
assert.equal(catchBody.includes('workshopApi'), false, 'failure never auto-retries the paid call')

// Lifecycle: source / version switch + unmount clear the draft and its object URL.
assert.ok(view.includes('watch(currentSourceId, () => {'))
assert.ok(view.includes('watch(activeId, () => { clearEraseState() })'), 'switching versions clears the pending mask')
const unmountStart = view.indexOf('onBeforeUnmount(() => {')
const unmountBody = view.slice(unmountStart, view.indexOf('</script>', unmountStart))
assert.ok(unmountBody.includes('clearEraseState()'), 'unmount clears erase state')
assert.ok(view.includes('URL.revokeObjectURL(draft.maskPreview)'), 'the mask preview object URL is revoked')
assert.ok(view.includes('if (cropOpen.value || transformOpen.value || eraseOpen.value) return'), 'global undo is paused while the mask dialog is open')
assert.ok(view.includes('function closeEraseEditor(): void {'), 'closing the dialog keeps an applied mask')
assert.ok(view.includes('v-else-if="imageModelsLoaded && !eraseModels.length"'), 'empty supports_mask catalog has an explanation')

// CSS: narrow-screen controls stack; no palette literals where tokens exist.
assert.ok(view.includes('.up-genboxedit__erasecontrols { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }'))
assert.ok(view.includes('.up-genboxedit__erasepreviews { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }'))
assert.ok(view.includes('  .up-genboxedit__erasecontrols { grid-template-columns: 1fr; }'), '390px: the three erase selects stack')
assert.ok(view.includes('aria-label="AI 消除确认"') && view.includes('aria-label="AI 消除"'), 'erase regions have accessible names')

console.log(`PASS ${passed} pure helper assertions + SFC view contract`)
console.log('\nGenBox AI 消除 SFC + static contract checks passed')
