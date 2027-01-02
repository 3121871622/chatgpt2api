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
async function testAsync(name, fn) {
  await fn()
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

// ------------------------------------------- runtime: version source read (P2-2)
const MAX = erase.GENBOX_ERASE_MAX_SOURCE_BYTES
const sourceMessage = () => erase.GENBOX_ERASE_SOURCE_MESSAGE

function imageResponse(bytes = [1, 2, 3, 4], type = 'image/png', status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async blob() { return new Blob([new Uint8Array(bytes)], { type }) },
  }
}

function recordingFetch(handler) {
  const calls = []
  const impl = async (input, init) => {
    calls.push({ input, init })
    return handler(input, init, calls.length)
  }
  impl.calls = calls
  return impl
}

// The fake form mirrors what the view's commit hook does: drop prompt / annotations / undo
// and switch the current source + editor File.  Failure must leave all of it untouched.
function makeEditingForm() {
  return {
    sourceId: 'src-old',
    sourcePreview: '/images/old.png',
    prompt: '把背景换成海边，保留人物',
    annotations: [{ id: 'a1', x: 12.5, y: 40, text: '保留人物' }],
    undo: ['snapshot-0', 'snapshot-1'],
    redo: ['snapshot-redo'],
    editor: null,
    loading: false,
    error: '',
    commits: 0,
  }
}

function formSnapshot(form) {
  return {
    sourceId: form.sourceId,
    sourcePreview: form.sourcePreview,
    prompt: form.prompt,
    annotations: structuredClone(form.annotations),
    undo: [...form.undo],
    redo: [...form.redo],
    editor: form.editor,
    commits: form.commits,
  }
}

function switchHooks(form, options = {}) {
  const loadingEvents = []
  return {
    loadingEvents,
    hooks: {
      isCurrent: options.isCurrent || (() => true),
      canCommit: options.canCommit,
      setLoading: (loading) => { loadingEvents.push(loading); form.loading = loading },
      setError: (message) => { form.error = message },
      commit: (file) => {
        form.commits += 1
        // The view calls useAsSource(...) + openEraseEditor(file) here; both only run on success.
        form.sourceId = 'src-new'
        form.sourcePreview = '/images/result.png'
        form.prompt = ''
        form.annotations = []
        form.undo = ['after-switch']
        form.redo = []
        form.editor = { sourceId: 'src-new', sourceFile: file }
      },
    },
  }
}

await testAsync('loader: fetches the gated same-origin URL with credentials and builds a File', async () => {
  const fetchMock = recordingFetch(() => imageResponse([1, 2, 3, 4], 'image/png'))
  const file = await erase.genboxEraseLoadSourceFile('/images/result.png?x=1', origin, fetchMock)
  assert.equal(fetchMock.calls.length, 1)
  assert.equal(fetchMock.calls[0].input, `${origin}/images/result.png?x=1`)
  assert.deepEqual(fetchMock.calls[0].init, { credentials: 'same-origin' })
  assert.equal(file instanceof File, true)
  assert.equal(file.name, 'genbox-erase-source.png')
  assert.equal(file.type, 'image/png')
  assert.equal(file.size, 4)
  assert.deepEqual([...new Uint8Array(await file.arrayBuffer())], [1, 2, 3, 4])

  for (const [type, name] of [['image/jpeg', 'genbox-erase-source.jpg'], ['image/webp', 'genbox-erase-source.webp'], ['image/gif', 'genbox-erase-source.gif'], ['image/avif', 'genbox-erase-source.png']]) {
    const typed = await erase.genboxEraseLoadSourceFile('/images/a', origin, async () => imageResponse([9], type))
    assert.equal(typed.name, name)
    assert.equal(typed.type, type)
  }
})

await testAsync('loader: URL gate rejects external links before any fetch', async () => {
  const fetchMock = recordingFetch(() => imageResponse())
  for (const bad of ['https://evil.test/a.png', '//evil.test/a.png', 'javascript:alert(1)', 'data:image/png;base64,AA==', 'blob:https://genbox.test/x', '']) {
    await assert.rejects(() => erase.genboxEraseLoadSourceFile(bad, origin, fetchMock), /同源图片/)
  }
  assert.equal(fetchMock.calls.length, 0, 'no network request for a rejected source')
})

await testAsync('loader: 404 / non-image / oversized / network failures reject with user-facing reasons', async () => {
  await assert.rejects(
    () => erase.genboxEraseLoadSourceFile('/images/gone.png', origin, async () => imageResponse([], 'text/html', 404)),
    /底图读取失败（404）/,
  )
  await assert.rejects(
    () => erase.genboxEraseLoadSourceFile('/images/page.png', origin, async () => ({ ok: true, status: 200, async blob() { return new Blob(['<html>not an image</html>'], { type: 'text/html' }) } })),
    /底图内容不是图片/,
  )
  await assert.rejects(
    () => erase.genboxEraseLoadSourceFile('/images/huge.png', origin, async () => ({ ok: true, status: 200, async blob() { return { type: 'image/png', size: MAX + 1 } } })),
    /底图不能超过 50MB/,
  )
  await assert.rejects(
    () => erase.genboxEraseLoadSourceFile('/images/down.png', origin, async () => { throw new TypeError('Failed to fetch') }),
    /Failed to fetch/,
  )
  // Exactly at the cap is not rejected by the size check (only > MAX is).
  const atCap = await erase.genboxEraseLoadSourceFile('/images/cap.png', origin, async () => ({ ok: true, status: 200, async blob() { return { type: 'image/png', size: MAX } } }))
  assert.equal(atCap instanceof File, true)
})

await testAsync('version switch: 404 / non-image / oversized / network failures keep prompt, annotations, undo and source unchanged', async () => {
  const cases = [
    { name: '404', fetch: async () => imageResponse([], 'text/html', 404), error: /底图读取失败（404）/ },
    { name: '500', fetch: async () => imageResponse([], 'image/png', 500), error: /底图读取失败（500）/ },
    { name: 'non-image', fetch: async () => ({ ok: true, status: 200, async blob() { return new Blob(['<html>'], { type: 'text/html' }) } }), error: /底图内容不是图片/ },
    { name: 'oversized', fetch: async () => ({ ok: true, status: 200, async blob() { return { type: 'image/png', size: MAX + 1 } } }), error: /底图不能超过 50MB/ },
    { name: 'network', fetch: async () => { throw new TypeError('Failed to fetch') }, error: /AI 消除底图读取失败，请重试/ },
  ]
  for (const item of cases) {
    const form = makeEditingForm()
    const initial = formSnapshot(form)
    const fetchMock = recordingFetch(item.fetch)
    const { hooks, loadingEvents } = switchHooks(form)
    const outcome = await erase.genboxEraseSwitchVersionSource('/images/result.png', origin, hooks, fetchMock)
    assert.equal(outcome, 'failed', `${item.name}: outcome`)
    assert.equal(fetchMock.calls.length, 1, `${item.name}: one fetch attempt, no retry`)
    assert.equal(form.commits, 0, `${item.name}: the success commit never runs`)
    assert.equal(form.loading, false, `${item.name}: loading is cleared`)
    assert.deepEqual(loadingEvents, [true, false], `${item.name}: loading toggles once`)
    assert.match(form.error, item.error, `${item.name}: the failure is reported, not swallowed`)
    assert.deepEqual(formSnapshot(form), initial, `${item.name}: source / prompt / annotations / undo stack are unchanged`)
  }
})

await testAsync('version switch: external URL fails before fetching and touches nothing', async () => {
  const form = makeEditingForm()
  const initial = formSnapshot(form)
  const fetchMock = recordingFetch(() => imageResponse())
  const { hooks, loadingEvents } = switchHooks(form)
  const outcome = await erase.genboxEraseSwitchVersionSource('https://evil.test/images/a.png', origin, hooks, fetchMock)
  assert.equal(outcome, 'failed')
  assert.equal(fetchMock.calls.length, 0, 'external links are never fetched')
  assert.deepEqual(loadingEvents, [], 'the gate fails before the loading state starts')
  assert.equal(form.error, sourceMessage())
  assert.deepEqual(formSnapshot(form), initial)
})

await testAsync('version switch: success commits exactly once with the fetched File, then switches the form', async () => {
  const form = makeEditingForm()
  const fetchMock = recordingFetch(() => imageResponse([1, 2, 3, 4, 5, 6, 7], 'image/webp'))
  const { hooks, loadingEvents } = switchHooks(form)
  const outcome = await erase.genboxEraseSwitchVersionSource('/images/result.png', origin, hooks, fetchMock)
  assert.equal(outcome, 'switched')
  assert.equal(fetchMock.calls.length, 1, 'the source is fetched exactly once')
  assert.deepEqual(loadingEvents, [true, false])
  assert.equal(form.commits, 1, 'commit runs exactly once')
  assert.equal(form.error, '', 'a successful switch shows no error')
  assert.equal(form.loading, false)
  assert.equal(form.sourceId, 'src-new')
  assert.equal(form.sourcePreview, '/images/result.png')
  assert.equal(form.prompt, '')
  assert.deepEqual(form.annotations, [])
  assert.deepEqual(form.undo, ['after-switch'])
  assert.equal(form.editor.sourceId, 'src-new')
  assert.equal(form.editor.sourceFile instanceof File, true)
  assert.equal(form.editor.sourceFile.name, 'genbox-erase-source.webp')
  assert.equal(form.editor.sourceFile.type, 'image/webp')
  assert.equal(form.editor.sourceFile.size, 7)
  assert.equal(fetchMock.calls.length, 1, 'the committed File is reused, never refetched')
})

await testAsync('version switch: a stale attempt (source/version switched meanwhile) never commits or shows an error', async () => {
  const form = makeEditingForm()
  let current = true
  const initial = formSnapshot(form)
  const fetchMock = recordingFetch(async () => { current = false; return imageResponse() })
  const { hooks, loadingEvents } = switchHooks(form, { isCurrent: () => current })
  const outcome = await erase.genboxEraseSwitchVersionSource('/images/result.png', origin, hooks, fetchMock)
  assert.equal(outcome, 'stale')
  assert.equal(form.commits, 0, 'stale success never switches the form')
  assert.equal(form.error, '', 'a stale attempt does not overwrite the newer state with an error')
  assert.deepEqual(loadingEvents, [true, false])
  assert.equal(form.loading, false)
  assert.deepEqual(formSnapshot(form), initial)

  // A stale failure likewise reports nothing and leaves the newer form alone.
  const form2 = makeEditingForm()
  let current2 = true
  const initial2 = formSnapshot(form2)
  const fetchMock2 = recordingFetch(async () => { current2 = false; return imageResponse([], 'text/html', 404) })
  const staleHooks = switchHooks(form2, { isCurrent: () => current2 })
  const outcome2 = await erase.genboxEraseSwitchVersionSource('/images/gone.png', origin, staleHooks.hooks, fetchMock2)
  assert.equal(outcome2, 'stale')
  assert.equal(form2.commits, 0)
  assert.equal(form2.error, '')
  assert.deepEqual(formSnapshot(form2), initial2)
})

await testAsync('version switch: a paid call that started meanwhile blocks the switch (skipped)', async () => {
  const form = makeEditingForm()
  const initial = formSnapshot(form)
  const fetchMock = recordingFetch(() => imageResponse())
  const { hooks } = switchHooks(form, { canCommit: () => false })
  const outcome = await erase.genboxEraseSwitchVersionSource('/images/result.png', origin, hooks, fetchMock)
  assert.equal(outcome, 'skipped')
  assert.equal(fetchMock.calls.length, 1)
  assert.equal(form.commits, 0, 'the source is not switched under an in-flight paid call')
  assert.equal(form.error, '')
  assert.equal(form.loading, false)
  assert.deepEqual(formSnapshot(form), initial)
  // An empty URL is skipped before any hook or fetch runs.
  assert.equal(await erase.genboxEraseSwitchVersionSource('  ', origin, hooks, recordingFetch(() => imageResponse())), 'skipped')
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
assert.ok(view.includes('data-erase-entry="source"') && view.includes('@click="openEraseEditor()"'), 'source entry opens the mask editor')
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
// URL gate + fetch + blob type/size checks live in the shared helper so the
// source toolbar and the version entry enforce exactly the same rules.
const openStart = view.indexOf('async function openEraseEditor')
const openEnd = view.indexOf('\nfunction applyEraseMask', openStart)
const openBody = view.slice(openStart, openEnd)
assert.ok(openBody.includes('genboxEraseLoadSourceFile(sourceUrl.value, window.location.origin)'), 'source URL reads go through the shared same-origin loader')
assert.ok(openBody.includes('let file = prefetched || sourceFile.value'), 'a File handed over by the version entry is reused (never fetched twice)')
assert.equal(openBody.includes('fetch('), false, 'the view never fetches directly: the helper owns the network read')
assert.equal(openBody.includes('workshopApi'), false, 'opening the mask editor never calls the paid edit API')
assert.ok(helper.includes('const url = genboxEraseSourceUrl(rawUrl, origin)'), 'the shared loader applies the same-origin URL gate before fetching')
assert.ok(helper.includes('read(url, { credentials: \'same-origin\' })'), 'the shared loader fetches with same-origin credentials')
assert.ok(helper.includes('blob.type.startsWith(\'image/\')'), 'the fetched blob must be an image')
assert.ok(helper.includes('GENBOX_ERASE_MAX_SOURCE_BYTES'), 'the fetched source is size-capped at 50MB')
assert.equal(helper.slice(helper.indexOf('export async function genboxEraseLoadSourceFile'), helper.indexOf('export interface GenBoxEraseVersionSourceHooks')).includes('workshopApi'), false, 'reading the source never calls the paid edit API')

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
assert.ok(view.includes(':disabled="!!eraseBlock || running || eraseBusy || eraseLoading"'), '开始消除 is disabled while the guard blocks or a source read is in flight')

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

// P2-2: the version entry reads + validates the image BEFORE switching source.
const versionStart = view.indexOf('async function eraseFromVersion')
const versionEnd = view.indexOf('\nfunction saveLatest', versionStart)
assert.ok(versionStart > 0 && versionEnd > versionStart, 'eraseFromVersion body was found')
const versionBody = view.slice(versionStart, versionEnd)
assert.ok(versionBody.includes('await genboxEraseSwitchVersionSource(url, window.location.origin, {'), 'version entry delegates to the fetch-before-switch helper')
assert.equal((versionBody.match(/useAsSource\(/g) || []).length, 1, 'exactly one source switch: the success commit')
const commitIndex = versionBody.indexOf('commit: async (file) => {')
const useIndex = versionBody.indexOf("useAsSource(url, '来自上一个改图结果', false)")
const editorIndex = versionBody.indexOf('await openEraseEditor(file)')
assert.ok(commitIndex > 0 && useIndex > commitIndex, 'useAsSource only runs inside commit (after the fetch + validation succeeded)')
assert.ok(editorIndex > useIndex, 'the fetched File is handed to the editor (no second fetch)')
assert.equal(versionBody.includes('fetch('), false, 'the view entry itself never fetches; the helper owns the read')
assert.equal(versionBody.includes('nextTick()') && versionBody.indexOf('await nextTick()') > useIndex, true, 'the watcher clears the old source state before the editor opens')
assert.equal(/prompt\.value\s*=|annotations\.value\s*=|resetAnnotationState\(|initHistory\(|sourceStates\.clear/.test(versionBody), false, 'the version entry never clears prompt / annotations / undo directly')
assert.ok(versionBody.includes('isCurrent: () => seq === eraseLoadSeq'), 'a source / version switch or unmount makes the attempt stale')
assert.ok(versionBody.includes('canCommit: () => !running.value'), 'a paid call started meanwhile blocks the switch')
assert.ok(versionBody.includes('setLoading: (loading) => { if (seq === eraseLoadSeq) eraseLoading.value = loading }'), 'loading is mirrored only for the current attempt')
assert.ok(versionBody.includes('setError: (message) => { if (seq === eraseLoadSeq) eraseError.value = message }'), 'failure only sets the error for the current attempt')
assert.equal(versionBody.includes('eraseError.value = \'\''), true, 'starting a new read clears the previous error')
assert.equal((versionBody.match(/eraseError\.value = /g) || []).length, 2, 'only clear + setError touch the erase error in the version entry')
assert.ok(helper.includes('export async function genboxEraseSwitchVersionSource('), 'the helper owns the read-before-commit ordering')
assert.ok(helper.includes('await genboxEraseLoadSourceFile(url, origin, fetchImpl)'), 'the helper reads the version image first')
assert.ok(helper.includes('if (!hooks.isCurrent()) return \'stale\''), 'stale attempts never commit or report errors')
assert.ok(helper.includes('await hooks.commit(file)'), 'commit runs once, after the bytes were validated')
assert.ok(helper.includes('return \'switched\''), 'success is only reported after commit')
const switchHelper = helper.slice(helper.indexOf('export async function genboxEraseSwitchVersionSource('), helper.indexOf('/** Only the submitted copy gets the repaint instruction'))
assert.equal(switchHelper.indexOf('hooks.commit(file)') > switchHelper.indexOf('await genboxEraseLoadSourceFile(url, origin, fetchImpl)'), true, 'commit is strictly after the read')
assert.equal(switchHelper.split('hooks.commit(').length - 1, 1, 'commit is invoked exactly once')
assert.equal(switchHelper.split('genboxEraseLoadSourceFile(').length - 1, 1, 'the version image is fetched exactly once')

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

console.log(`PASS ${passed} pure helper + runtime assertions + SFC view contract`)
console.log('\nGenBox AI 消除 SFC + static contract checks passed')
