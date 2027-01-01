// SFC compile + static wiring contract for Canvas 局部重绘 strict local lock:
// strengthened prompt, local alpha-lock composite, upload-before-append and
// no automatic second paid request on composite/upload failure.
// Run from web-vue:  node src/user/canvas/maskCompositeSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')
const editorFile = path.resolve(here, '../components/KlongMaskEditor.vue')
const klongFile = path.resolve(here, '../views/KlongView.vue')
const clientFile = path.resolve(here, 'maskCompositeClient.ts')
const helperFile = path.resolve(here, 'maskComposite.ts')

// --------------------------------------------------------------- SFC compile
{
  const source = await readFile(viewFile, 'utf8')
  const { descriptor, errors } = parse(source, { filename: viewFile })
  assert.equal(errors.length, 0, `CanvasWorkbenchView.vue parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, 'CanvasWorkbenchView.vue has a template')
  const id = 'canvas-mask-composite-test'
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, 'CanvasWorkbenchView.vue script compiles')
  const template = compileTemplate({
    source: descriptor.template.content,
    filename: viewFile,
    id,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.equal(template.errors.length, 0, `CanvasWorkbenchView.vue template errors:\n${template.errors.map(String).join('\n')}`)
  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: viewFile, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `CanvasWorkbenchView.vue style errors:\n${result.errors.map(String).join('\n')}`)
  }
  console.log(`PASS CanvasWorkbenchView.vue SFC compile (script + template + ${descriptor.styles.length} style block(s))`)
}

// The browser pixel module must at least bundle for a browser target (syntax,
// imports and exports); tsc --noEmit covers its types.
{
  const result = await build({
    entryPoints: [clientFile],
    bundle: true,
    format: 'esm',
    platform: 'browser',
    target: 'es2022',
    write: false,
    logLevel: 'silent',
  })
  assert.ok(result.outputFiles[0].text.length > 0, 'maskCompositeClient.ts bundles for the browser')
  console.log('PASS maskCompositeClient.ts browser bundle (maskComposite helper only, no API import)')
}

const view = await readFile(viewFile, 'utf8')
const client = await readFile(clientFile, 'utf8')
const helper = await readFile(helperFile, 'utf8')
const editor = await readFile(editorFile, 'utf8')
const klong = await readFile(klongFile, 'utf8')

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
function count(source, token) {
  return source.split(token).length - 1
}

// ------------------------------------------------------- strengthened prompt
const toolsBundle = await build({
  entryPoints: [path.join(here, 'imageTools.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const tools = await import(`data:text/javascript;base64,${Buffer.from(toolsBundle.outputFiles[0].text).toString('base64')}`)
assert.equal(tools.CANVAS_MASK_INSTRUCTION, '已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。', 'legacy mask instruction is preserved verbatim')
const sentPrompt = tools.canvasMaskPrompt('把猫换成狗')
assert.ok(sentPrompt.startsWith('把猫换成狗\n\n已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。'), 'the user prompt and original instruction stay first/unchanged')
for (const phrase of [
  '完全透明（alpha=0）的区域是唯一允许重绘的区域',
  '白色不透明（alpha=255）的区域必须严格原样保留',
  '半透明羽化区域只做自然过渡融合',
  '不要改变未涂抹区域的主体、构图、文字、光影、颜色',
  '不要重绘、重排、裁剪或扩展整张图',
]) {
  assert.ok(sentPrompt.includes(phrase), `submitted mask prompt contains strict anchor: ${phrase}`)
}
assert.equal(tools.canvasMaskPrompt('   '), '', 'empty prompt still returns empty so the view validation stays')
assert.ok(view.includes("import { canvasMaskPrompt } from '../canvas/imageTools'") || view.includes('  canvasMaskPrompt,'), 'view imports the tested prompt helper')
assert.ok(view.includes("form.append('prompt', canvasMaskPrompt(prompt))"), 'mask request still sends the tested strengthened prompt')
assert.ok(view.includes('const visiblePrompt = genPrompt.value.trim()'), 'the panel prompt is still untouched for the user')
// Klong flow is intentionally unchanged: its editor/view never use the Canvas-only helpers.
assert.equal(/maskComposite|compositeMaskedResults|canvasMaskPrompt/.test(editor), false, 'KlongMaskEditor is not modified to use the Canvas composite')
assert.equal(/maskComposite|compositeMaskedResults/.test(klong), false, 'KlongView is not modified to use the Canvas composite')
assert.ok(editor.includes('featherMaskImageData') && helper.includes('resampleMaskAlpha'), 'feather export is still the KlongMaskEditor path; Canvas keeps alpha semantics')

// -------------------------------------------------- UI mask-ready copy + state
assert.ok(view.includes('本地会锁定未涂抹区域像素'), 'mask-ready banner says 本地会锁定未涂抹区域像素')
assert.ok(view.includes('<strong>局部重绘蒙版已就绪</strong>'), 'existing mask-ready heading kept')
assert.ok(view.includes('点击下方按钮前不会发起请求或扣费。'), 'banner still promises no request/charge before clicking generate')

// -------------------------------------------- request payload is still the mask form
const maskRequestStart = view.indexOf('    if (maskDraft) {\n      // multipart like Klong')
const maskRequestEnd = view.indexOf('    } else if (isEdit) {\n      result = await workshopApi.editByUrl', maskRequestStart)
assert.ok(maskRequestStart > 0 && maskRequestEnd > maskRequestStart, 'mask request branch was found')
const maskRequestBody = view.slice(maskRequestStart, maskRequestEnd)
assert.ok(maskRequestBody.includes("form.append('prompt', canvasMaskPrompt(prompt))"), 'prompt field uses the helper')
assert.ok(maskRequestBody.includes("form.append('images', maskDraft.sourceFile, maskDraft.sourceFile.name)"), 'images field is the original source File')
assert.ok(maskRequestBody.includes("form.append('mask', maskDraft.mask, maskDraft.mask.name)"), 'mask field is the exported mask File')
assert.equal(maskRequestBody.includes('referenceUrls'), false, 'mask request never sends connected referenceUrls')
assert.equal(maskRequestBody.includes('uploadImage'), false, 'request block only builds the paid edit form')

// ------------------------------------------- strict local composite wiring
assert.ok(view.includes("import { buildMaskCompositeAudit } from '../canvas/maskComposite'"), 'view imports the pure audit builder')
assert.ok(view.includes("import type { CanvasMaskCompositeAudit } from '../canvas/maskComposite'"), 'audit type is imported for the metadata record')
assert.ok(view.includes("import { compositeMaskedResults } from '../canvas/maskCompositeClient'"), 'view imports the browser local composite helper')
assert.equal(count(view, 'compositeMaskedResults('), 1, 'exactly one local composite call site')

const compositeStart = view.indexOf('    let urls = (result.data || []).map((item) => String(item.url || \'\')).filter(Boolean)')
const compositeEnd = view.indexOf("    const images = urls.map((url) => ({ id: makeCanvasId('img'), url }))", compositeStart)
assert.ok(compositeStart > 0 && compositeEnd > compositeStart, 'composite wiring region was found')
const compositeRegion = view.slice(compositeStart, compositeEnd)
assert.ok(view.indexOf('result = await workshopApi.edit(form)') < compositeStart, 'the paid edit request completes before the local composite starts')
assert.ok(compositeRegion.includes('if (!urls.length) throw new Error(result.message || \'生成完成，但没有返回图片\')'), 'empty-result guard is unchanged and still before the composite')
assert.ok(compositeRegion.indexOf('if (maskDraft) {') > compositeRegion.indexOf('if (!urls.length) throw'), 'local composite only runs when a mask draft was sent')
assert.ok(compositeRegion.includes('let maskCompositeAudit: CanvasMaskCompositeAudit | undefined'), 'audit variable is declared for the mask path')
assert.ok(compositeRegion.includes('const rawResultUrls = [...urls]'), 'raw generated URLs are snapshotted before local work')
assert.ok(compositeRegion.includes('originalFile: maskDraft.sourceFile'), 'original = the primary image File the mask was painted on')
assert.ok(compositeRegion.includes('maskFile: maskDraft.mask'), 'mask = the exported mask PNG File from the editor')
assert.ok(compositeRegion.includes('generatedUrls: rawResultUrls.map(absoluteImageUrl)'), 'every generated result is fetched for compositing')

const composeIndex = compositeRegion.indexOf('const composed = await compositeMaskedResults({')
const uploadIndex = compositeRegion.indexOf('for (const artifact of composed.artifacts) {')
const uploadCallIndex = compositeRegion.indexOf('const uploaded = await workshopApi.uploadImage(uploadForm)')
const urlsAssignIndex = compositeRegion.indexOf('urls = uploadedUrls')
const auditIndex = compositeRegion.indexOf('maskCompositeAudit = buildMaskCompositeAudit({')
const catchIndex = compositeRegion.indexOf('      } catch (compositeError) {')
assert.ok(composeIndex > 0 && uploadIndex > composeIndex && uploadCallIndex > uploadIndex, 'local composite runs before uploaded artifacts are appended')
assert.ok(urlsAssignIndex > uploadCallIndex, 'urls are replaced with uploaded composite URLs only after uploads')
assert.ok(auditIndex > urlsAssignIndex, 'audit is built after the composite URLs exist')
assert.ok(catchIndex > auditIndex, 'the composite/upload failure handler wraps the whole try block')

// Composite first, then upload each locked PNG as a local site URL.
assert.ok(compositeRegion.includes('const uploadForm = new FormData()'), 'uploads use a dedicated FormData (not the paid edit form)')
assert.ok(compositeRegion.includes("uploadForm.append('image', artifact.file, artifact.file.name)"), 'upload field is the locked PNG File')
assert.equal(count(compositeRegion, 'workshopApi.uploadImage('), 1, 'one upload site, called once per locked artifact')
assert.ok(compositeRegion.includes('const uploadedUrl = String(uploaded?.url || \'\').trim()'), 'upload result URL is read defensively')
assert.ok(compositeRegion.includes("if (!uploadedUrl) throw new Error('合成图上传后没有返回可用地址')"), 'missing upload URL is an explicit failure')
assert.ok(compositeRegion.includes('uploadedUrls.push(uploadedUrl)'), 'only a verified uploaded URL is collected')
assert.ok(compositeRegion.includes('if (!uploadedUrls.length || !composed.artifacts.length) throw new Error(\'本地锁区合成没有产出可用图片\')'), 'zero-artifact results fail instead of appending raw output')
assert.ok(compositeRegion.includes('// The node only ever receives URLs of the locally locked PNGs.'), 'comment documents the output-URL invariant')
assert.ok(compositeRegion.includes('urls = uploadedUrls'), 'final image list comes from the uploaded composite URLs')
assert.equal(/urls\s*=\s*rawResultUrls|urls\.push\(|node\.metadata\.images/.test(compositeRegion), false, 'raw generated URLs are never assigned as output or appended')
assert.ok(view.slice(compositeEnd, compositeEnd + 400).startsWith("    const images = urls.map((url) => ({ id: makeCanvasId('img'), url }))"), 'the existing images builder consumes the final (composited) URLs')
assert.ok(view.indexOf("node.metadata.images = [...previous, ...images]") > compositeEnd, 'the image node append uses the composited images (existing edit branch)')

// Audit: strictness / source / mask area / output URLs all recorded.
const auditBlock = compositeRegion.slice(auditIndex, catchIndex)
for (const field of [
  'at: new Date().toISOString()',
  'sourceImageId: maskDraft.sourceImageId',
  'sourceUrl: maskDraft.sourceUrl',
  'originalWidth: composed.originalWidth',
  'originalHeight: composed.originalHeight',
  'maskWidth: composed.maskWidth',
  'maskHeight: composed.maskHeight',
  'stats: composed.artifacts[0].stats',
  'outputUrls: uploadedUrls',
]) {
  assert.ok(auditBlock.includes(field), `audit receives ${field}`)
}
assert.ok(helper.includes('strictComposite: true') && helper.includes("source: 'canvas-mask'") && helper.includes('maskAreaPixels') && helper.includes('maskAreaRatio'), 'pure audit builder records strictComposite / source / mask area')
assert.ok(helper.includes('outputUrls') && helper.includes('resultCount'), 'audit records uploaded output URLs and result count')

// Failure path: explicit error, no raw append, no second paid send, mask cleared one-shot.
const catchBlock = compositeRegion.slice(catchIndex)
assert.ok(catchBlock.includes('if (canvasMask.value === maskDraft) clearCanvasMask()'), 'only the exact sent mask draft is cleared on post-success failure')
assert.ok(catchBlock.includes("const reason = errorMessage(compositeError, '本地锁区合成失败')"), 'composite failure has a user-facing reason')
assert.ok(catchBlock.includes('node.metadata.maskCompositeFailure = {'), 'failure audit is recorded for troubleshooting')
assert.ok(catchBlock.includes('strictComposite: false'), 'failure record marks strict composite as not completed')
assert.ok(catchBlock.includes('sourceImageId: maskDraft.sourceImageId') && catchBlock.includes('sourceUrl: maskDraft.sourceUrl'), 'failure record keeps the source identity')
assert.ok(catchBlock.includes('rawResultUrls,'), 'failure record keeps the paid raw result URLs for diagnosis')
assert.ok(catchBlock.includes('delete node.metadata.maskComposite'), 'stale success audit is removed on failure')
assert.ok(catchBlock.includes('throw new Error(`生成已完成，但本地锁区合成或上传失败（${reason}）；本次结果未写入画布，不会自动重新生成或再次扣费`)'), 'failure throws before the node append and states no automatic re-charge')
assert.ok(catchBlock.includes('不会自动重新生成或再次扣费'), 'user copy promises no automatic second paid request')
assert.ok(catchBlock.indexOf('throw new Error(') > catchBlock.indexOf('node.metadata.maskCompositeFailure'), 'failure audit is written before throwing')
assert.equal(/workshopApi\.(edit|editByUrl|generate|uploadImage)|generateForNode|retryGenerationForNode|compositeMaskedResults/.test(catchBlock), false, 'the failure handler never re-sends the paid edit or uploads raw output')

// Success path: mask bytes one-shot + audit attached only after images were accepted.
const imageBranchStart = view.indexOf("    } else {\n      if (isEdit) {\n        const previous = nodeImages(node).slice(-12)")
const imageBranchEnd = view.indexOf('    // Only a request that actually returned images reaches this point;', imageBranchStart)
assert.ok(imageBranchStart > compositeEnd && imageBranchEnd > imageBranchStart, 'image append branch was found')
const imageBranch = view.slice(imageBranchStart, imageBranchEnd)
assert.ok(imageBranch.includes('if (maskDraft && canvasMask.value === maskDraft) clearCanvasMask()'), 'success still clears only the mask draft that was sent')
assert.ok(imageBranch.includes('if (maskCompositeAudit) {'), 'success attaches the audit only when the strict composite completed')
assert.ok(imageBranch.includes('node.metadata.maskComposite = maskCompositeAudit'), 'audit is stored on node.metadata.maskComposite')
assert.ok(imageBranch.includes('delete node.metadata.maskCompositeFailure'), 'a later success clears the old failure record')
assert.ok(imageBranch.indexOf('node.metadata.maskComposite = maskCompositeAudit') > imageBranch.indexOf('node.metadata.images ='), 'audit is attached after composited images were appended')
assert.ok(imageBranch.includes('rememberSuccessfulGeneration') === false, 'preferences success write stays in the outer try block (unchanged)')
assert.ok(view.includes('rememberSuccessfulGeneration(requestUid, {'), 'existing generation prefs success write kept')
assert.equal(count(view, 'workshopApi.edit(form)'), 1, 'exactly one paid mask edit call remains')
assert.equal(count(view, 'workshopApi.uploadImage('), 4, 'upload call sites: existing image/reference/cutout uploads + the new composite upload')
assert.ok(view.includes("if (maskDraft) node.metadata.imageEditMode = 'mask'"), 'existing mask provenance flag kept')
assert.ok(view.includes("const isEdit = !!maskDraft || referenceUrls.length > 0"), 'mask still takes the image edit branch')
assert.ok(view.includes("node.metadata.references = [{ kind: 'image' as const, url: maskDraft.sourceUrl }]"), 'existing provenance for the one uploaded image kept')
assert.ok(view.includes('if (canvasMask.value && canvasMask.value.nodeId !== id) clearCanvasMask()'), 'existing node-switch mask watcher kept')
assert.ok(view.includes('if (maskEditorOpen.value && maskEditor.value?.nodeId !== id) closeMaskEditor()'), 'existing mask editor watcher kept')
assert.ok(view.includes('const CANVAS_MASK_RETRY_BLOCKED ='), 'existing retry guard kept; cleared mask blocks a silent paid retry')
const retryBody = functionBody(view, 'async function retryGenerationForNode(node: CanvasNodeData): Promise<void>')
assert.ok(retryBody.includes("node.metadata.imageEditMode === 'mask' && !hasPendingMaskForNode(node)"), 'retry after a post-success composite failure is blocked by the cleared mask')
assert.ok(retryBody.indexOf('CANVAS_MASK_RETRY_BLOCKED') < retryBody.indexOf('await generateForNode(node.id)'), 'retry guard returns before sending a paid request')

// ------------------------------------------- browser client strictness
assert.ok(client.includes('import { compositeMaskedImage } from \'./maskComposite\''), 'client uses the pure alpha-lock helper')
assert.ok(client.includes('compositeMaskedImage({ original, mask, generated })'), 'composite target defaults to the generated result size')
assert.ok(client.includes("decodeImageBlob(input.originalFile, '原图')") && client.includes("decodeImageBlob(input.maskFile, '蒙版')"), 'original image and mask are decoded once')
assert.ok(client.includes('for (let index = 0; index < urls.length; index += 1)'), 'every generated result is composited, not just the first')
assert.ok(client.includes("fetchImpl(url, { credentials: 'same-origin' })"), 'generated result is fetched as a same-origin image resource')
assert.ok(client.includes('encodeRgbaPng(composed.data, composed.width, composed.height)'), 'composited pixels are encoded to PNG')
assert.ok(client.includes('new File([png], `canvas-mask-composite-${index + 1}.png`, { type: \'image/png\' })'), 'each locked result becomes a PNG File')
assert.ok(client.includes('if (!artifacts.length) throw new Error(\'本地锁区合成没有产出可用图片\')'), 'client refuses to return zero artifacts')
assert.ok(client.includes('已取消本地锁区合成') && client.includes('已取消写入画布'), 'client errors state the strict cancellation')
assert.equal(/workshopApi\.|editByUrl|generateForNode|\/api\/user/.test(client), false, 'client performs no API upload/generation itself')
assert.equal(/catch\s*\([^)]*\)\s*\{\s*\}/.test(client), false, 'client never silently swallows a decode/fetch failure into a fallback')
assert.ok(client.includes('URL.revokeObjectURL(url)'), 'fallback <img> decoder revokes its object URL')
assert.ok(helper.includes('MASK_COMPOSITE_MAX_SIDE') && helper.includes('invalid-original') && helper.includes('invalid-mask') && helper.includes('invalid-generated'), 'pure helper exposes explicit invalid-pixel error codes')

console.log('PASS Canvas mask strict local composite contract (strong prompt, original+mask+result alpha lock, upload-before-append, failure error without second charge, metadata audit, Klong untouched)')
console.log('\nCanvas mask composite SFC compile checks passed')
