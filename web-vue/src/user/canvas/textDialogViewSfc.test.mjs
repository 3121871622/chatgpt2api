// SFC compile + wiring contract for Canvas 「AI 文本」 (dialog + workbench entry points).
// Run from web-vue:  node src/user/canvas/textDialogViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasTextDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')

for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-text-test'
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
assert.ok(dialog.includes('title="AI 文本"'), 'dialog title is AI 文本')
assert.ok(dialog.includes('eyebrow="CANVAS · AI TEXT"'), 'dialog eyebrow')
assert.ok(dialog.includes('defineProps<{'), 'dialog receives the node title/content')
assert.ok(dialog.includes('title?: string') && dialog.includes('content: string'), 'props: title + content')
assert.ok(dialog.includes("(event: 'apply', payload: CanvasTextResult): void"), 'dialog emits a typed apply payload')

// Only the explicit 开始生成 click may call the token-billed text endpoint.
assert.equal((dialog.match(/workshopApi\.text\(/g) || []).length, 1, 'exactly one text API call site')
assert.ok(dialog.includes("useCreativeCatalog('chat.complete', model)"), 'models come from the chat.complete catalog')
assert.ok(dialog.includes('modelsEmptyMessage'), 'empty catalog message is shown')
assert.ok(dialog.includes('reloadModels'), 'catalog error can be retried')
assert.ok(dialog.includes('workshopApi.'), 'uses the shared user API client')
assert.ok(!dialog.includes('ensureCreativeCatalog'), 'the dialog uses the shared catalog composable')
assert.ok(!dialog.includes('workshopApi.assistant') && !dialog.includes('workshopApi.describeImage'), 'does not reuse the image-prompt assistant')
assert.ok(!dialog.includes('response_format') && !dialog.includes('image'), 'no image-prompt JSON logic in the text dialog')

const generateStart = dialog.indexOf('async function generate(): Promise<void>')
assert.ok(generateStart > 0, 'generate() exists')
const beforeGenerate = dialog.slice(0, generateStart)
assert.ok(!beforeGenerate.includes('workshopApi.text'), 'opening / previewing / switching modes never sends the request')
assert.ok(!beforeGenerate.includes('await workshopApi.'), 'no API is awaited before the explicit generate button')

const generateBody = functionBody(dialog, 'async function generate(): Promise<void>')
assert.ok(generateBody.includes('if (busy.value || disposed) return'), 'double-click / disposed guard')
assert.ok(generateBody.includes('busy.value = true'), 'busy flag flips before the request is awaited')
assert.ok(generateBody.indexOf('busy.value = true') < generateBody.indexOf('await workshopApi.text'), 'busy before await')
assert.equal((generateBody.match(/workshopApi\.text\(/g) || []).length, 1, 'one request per click')
assert.ok(!generateBody.includes('setTimeout') && !generateBody.includes('setInterval'), 'no automatic retry timer')
assert.ok(!generateBody.includes('retry'), 'no retry loop')
assert.ok(generateBody.includes('if (disposed || run !== submitRun) return'), 'stale run cannot write a result')
assert.ok(generateBody.includes('const next = normalizeCanvasText(response?.text || \'\')'), 'response text is normalised')
assert.ok(generateBody.includes('if (!next)'), 'empty reply is rejected')
assert.ok(generateBody.includes('result.value = next'), 'only a successful reply fills the preview')
assert.ok(generateBody.includes("error.value = errorMessage(err"), 'failure keeps the dialog open with a retryable message')
assert.ok(generateBody.includes('if (run === submitRun) busy.value = false'), 'busy flag is released for retry')
assert.ok(generateBody.includes('requestMode === \'rewrite\' && !hasContent.value'), 'rewrite requires existing content')
assert.ok(generateBody.includes("...(requestMode === 'rewrite' ? { content: String(props.content ?? '') } : {})"), 'only rewrite sends the node content')
assert.ok(generateBody.includes('mode: requestMode') && generateBody.includes('instruction: text'), 'mode + instruction are sent')
assert.ok(generateBody.includes('model: item.model'), 'the selected catalog model is sent')
assert.ok(generateBody.indexOf('result.value = \'\'') < generateBody.indexOf('await workshopApi.text'), 'a new attempt clears the old preview first')

// Apply buttons: preview -> explicit apply only, never an automatic node write.
const applyStart = dialog.indexOf('function apply(action: CanvasTextApplyAction): void')
assert.ok(applyStart > 0, 'apply() exists')
const applyBody = functionBody(dialog, 'function apply(action: CanvasTextApplyAction): void')
assert.equal((applyBody.match(/emit\('apply'/g) || []).length, 1, 'apply emits exactly one result')
assert.ok(applyBody.includes('if (busy.value || disposed) return'), 'apply is blocked while busy / disposed')
assert.ok(applyBody.includes('normalizeCanvasText(result.value)'), 'apply uses the editable preview text')
assert.ok(applyBody.indexOf('emit(\'apply\'') > applyBody.indexOf('if (!text) return'), 'empty edited result cannot be applied')
assert.equal((dialog.match(/emit\('apply'/g) || []).length, 1, 'emit apply exists only in the explicit apply function')
const generateWithResultEmit = functionBody(dialog, 'async function generate(): Promise<void>')
assert.ok(!generateWithResultEmit.includes('emit('), 'generate never emits an apply')
assert.ok(!dialog.includes('doc.value') && !dialog.includes('.metadata.content'), 'dialog never mutates the canvas document itself')

// The two apply actions and their labels.
assert.ok(/<button[^>]*@click="apply\('replace'\)"[^>]*>替换节点正文<\/button>/.test(dialog), '替换节点正文 button')
assert.ok(/<button[^>]*@click="apply\('append'\)"[^>]*>追加到结尾<\/button>/.test(dialog), '追加到结尾 button')
assert.ok(dialog.includes(':disabled="!canApply"'), 'apply buttons disabled without a result')
assert.ok(dialog.includes('v-if="result"'), 'result preview only shows after success')
assert.ok(dialog.includes('v-model="result"'), 'result preview is editable')
assert.ok(dialog.includes('id="canvas-text-result"'), 'result textarea is labelled')

// Modes + instructions + billing / failure copy.
assert.ok(dialog.includes('aria-label="AI 文本模式"'), 'mode group has an accessible name')
assert.equal((dialog.match(/:aria-pressed="mode ===/g) || []).length, 2, 'both modes expose aria-pressed')
assert.ok(dialog.includes('@click="setMode(\'generate\')"') && dialog.includes('@click="setMode(\'rewrite\')"'), '生成 / 改写 buttons')
assert.ok(dialog.includes('>生成</button>') && dialog.includes('>改写</button>'), 'mode labels')
assert.ok(dialog.includes('v-model="instruction"'), 'instruction textarea is editable')
assert.ok(dialog.includes('canvasTextInstructionDefault('), 'editable default instruction comes from the tested helper')
assert.ok(dialog.includes("mode.value === next"), 'setMode is idempotent')
assert.ok(dialog.includes('const previousDefault = canvasTextInstructionDefault(mode.value)'), 'mode switch remembers the untouched default')
assert.ok(dialog.includes(':maxlength="CANVAS_TEXT_INSTRUCTION_MAX"'), 'instruction length limit in the UI')
assert.ok(dialog.includes(':maxlength="CANVAS_TEXT_CONTENT_MAX"'), 'result length limit in the UI')
assert.ok(dialog.includes('按所选文本模型的 token 用量计费'), 'token billing hint')
assert.ok(dialog.includes('失败不扣费'), 'failure-no-charge hint')
assert.ok(dialog.includes('点「开始生成」前不会发起请求'), 'no request before the explicit click')
assert.ok(dialog.includes('本次不会自动重试，也不会修改节点'), 'error copy: no auto retry / no node write')
assert.ok(dialog.includes('开始生成'), '开始生成 button copy')
assert.ok(dialog.includes('生成中…'), 'busy label')
assert.ok(dialog.includes(':disabled="!canGenerate"'), '开始生成 disabled while loading / busy')
assert.ok(dialog.includes(':aria-busy="busy"'), 'aria-busy on the generate button')
assert.ok(dialog.includes('setMode(next: CanvasTextMode)'), 'typed mode')
assert.ok(dialog.includes('priceIsFree(item)') && dialog.includes('priceText(item)'), 'model price hint')

// Closing / Esc / busy / unmount.
assert.ok(dialog.includes(':closable="!busy"'), 'Esc / backdrop / × are blocked while the request runs')
assert.ok(dialog.includes("if (!busy.value) emit('close')"), 'cancel never closes during submit')
assert.ok(dialog.includes('@click="requestClose"'), 'cancel button uses the guarded close')
assert.ok(dialog.includes('@click="generate"'), '开始生成 button is the only generate trigger')
const unmountBody = functionBody(dialog, 'onBeforeUnmount(() => {')
assert.ok(unmountBody.includes('disposed = true'), 'unmount marks the dialog disposed')
assert.ok(unmountBody.includes('submitRun += 1'), 'unmount invalidates an in-flight run')

// 390 behaviour + aria/no HTML injection.
assert.ok(dialog.includes('@media (max-width: 760px)'), 'dialog narrows for 390px')
assert.ok(!dialog.includes('v-html') && !dialog.includes('innerHTML'), 'dialog never injects rendered HTML')
assert.ok(dialog.includes('role="alert"'), 'errors are announced')
assert.ok(dialog.includes('role="note"'), 'billing hint is a note')
assert.ok(dialog.includes('aria-describedby="canvas-text-instruction-hint"'), 'instruction hint is associated')
assert.ok(dialogTemplate.includes('for="canvas-text-model"') && dialogTemplate.includes('id="canvas-text-model"'), 'model select is labelled')
assert.ok(dialogTemplate.includes('for="canvas-text-instruction"') && dialogTemplate.includes('id="canvas-text-instruction"'), 'instruction textarea is labelled')
assert.ok(dialog.includes('canvasTextExcerpt(props.content)'), 'original content summary uses the tested helper')
assert.ok(dialog.includes('{{ excerpt }}'), 'original content summary is rendered')

// ===================================================================== view
assert.equal((view.match(/import CanvasTextDialog from '\.\.\/components\/canvas\/CanvasTextDialog\.vue'/g) || []).length, 1, 'workbench imports the text dialog')
assert.equal((view.match(/<CanvasTextDialog/g) || []).length, 1, 'workbench mounts the text dialog once')
assert.ok(view.includes('v-if="textDialogOpen"'), 'dialog is mounted only while open (unmount clears its result)')
assert.ok(view.includes(':title="textTargetTitle"'), 'dialog receives the captured node title')
assert.ok(view.includes(':content="textTargetContent"'), 'dialog receives the captured original content')
assert.ok(view.includes('@close="closeCanvasTextDialog"'), 'cancel/reset closes and clears the text dialog state')
assert.ok(view.includes('@apply="applyCanvasTextResult"'), 'only a successful dialog apply reaches the apply handler')
assert.equal((view.match(/applyCanvasTextToNode\(/g) || []).length, 1, 'the tested pure helper is the only node mutator')

// Both entry points (selection toolbar + right-click menu) appear for a single text selection.
assert.equal((view.match(/openSelectedTextAI/g) || []).length, 3, 'one definition + toolbar + context menu entry')
const toolbarText = view.match(/<button[^>]*@click="openSelectedTextAI"[^>]*>AI 文本<\/button>/)
assert.ok(toolbarText, 'selected text toolbar shows AI 文本')
assert.ok(toolbarText[0].includes('v-if="selectedActionNode?.type === \'text\'"'), 'toolbar AI 文本 only renders for a text selection')
const menuText = view.match(/<button[^>]*@click="closeContextMenu\(\); openSelectedTextAI\(\)"[^>]*>AI 文本<\/button>/)
assert.ok(menuText, 'right-click menu shows AI 文本')
assert.ok(menuText[0].includes('v-if="contextNode.type === \'text\'"'), 'context-menu AI 文本 only renders for a text node')

const openTextBody = functionBody(view, 'function openSelectedTextAI(): void')
assert.ok(openTextBody.includes("if (!node || node.type !== 'text'"), 'opening is restricted to a single selected text node')
assert.ok(openTextBody.includes('textTargetNodeId.value = node.id'), 'opening snapshots the target node id')
assert.ok(openTextBody.includes("textTargetContent.value = String(node.metadata.content || '')"), 'opening snapshots the original content')
assert.ok(openTextBody.includes('textDialogOpen.value = true'), 'opening only opens the dialog')
assert.ok(!openTextBody.includes('workshopApi') && !openTextBody.includes('fetch('), 'opening the dialog never calls an API or fetches')
assert.ok(openTextBody.includes('textDialogOpen.value || genBusy.value'), 'opening is guarded against double open / busy generation')

const closeTextBody = functionBody(view, 'function closeCanvasTextDialog(): void')
assert.ok(closeTextBody.includes('textDialogOpen.value = false'), 'close hides the dialog')
assert.ok(closeTextBody.includes("textTargetNodeId.value = ''"), 'close clears the target id')
assert.ok(closeTextBody.includes("textTargetTitle.value = ''"), 'close clears the title')
assert.ok(closeTextBody.includes("textTargetContent.value = ''"), 'close clears the captured content')

const applyTextBody = functionBody(view, 'function applyCanvasTextResult(result: CanvasTextResult): void')
assert.equal((applyTextBody.match(/takeSnapshot\(\)/g) || []).length, 1, 'one undo snapshot is taken per apply')
assert.equal((applyTextBody.match(/rememberSnapshot\(before\)/g) || []).length, 1, 'exactly one undo snapshot is recorded for the write')
assert.ok(applyTextBody.indexOf('rememberSnapshot(before)') > applyTextBody.indexOf('if (!outcome.applied)'), 'failed / unchanged results never record an undo snapshot')
assert.ok(applyTextBody.includes('applyCanvasTextToNode(node, result.text, result.action)'), 'node mutation comes from the tested pure helper')
assert.ok(applyTextBody.includes("const targetNodeId = textTargetNodeId.value"), 'apply keeps the target id before clearing the dialog state')
assert.ok(applyTextBody.includes('closeCanvasTextDialog()'), 'apply closes and clears the dialog')
assert.ok(applyTextBody.includes('toastError('), 'rejected / unchanged results surface a toast')
assert.ok(applyTextBody.includes('可撤销') && applyTextBody.includes('已用 AI 文本替换节点正文') && applyTextBody.includes('已把 AI 文本追加到节点结尾'), 'replace / append success toasts')
assert.ok(applyTextBody.includes("node.type !== 'text'"), 'apply re-checks that the target is still a text node')

// Background shortcuts: all big keyboard handlers must bail while the dialog is open.
const keyDownBody = functionBody(view, 'function onKeyDown(event: KeyboardEvent): void')
assert.ok(keyDownBody.includes('textDialogOpen.value'), 'onKeyDown bails out while the text dialog is open')
assert.ok(keyDownBody.indexOf('textDialogOpen.value') < keyDownBody.indexOf("event.key === 'Escape'"), 'text guard is before the Escape shortcut')

// Lifecycle: reload / close panel / selection change / unmount all close the text dialog.
const loadDocBody = functionBody(view, 'async function loadDoc(): Promise<void>')
assert.ok(loadDocBody.includes('closeCanvasTextDialog()'), 'loadDoc closes and clears a stale text dialog')
const closeGeneratorBody = functionBody(view, 'function closeGenerator(): void')
assert.ok(closeGeneratorBody.includes('closeCanvasTextDialog()'), 'closing the generator panel closes the text dialog')
const viewUnmountBody = functionBody(view, 'function onBeforeUnmount(): void')
assert.ok(viewUnmountBody.includes('closeCanvasTextDialog()'), 'unmount closes and clears the text dialog')
assert.ok(view.includes('if (textDialogOpen.value && id !== textTargetNodeId.value) closeCanvasTextDialog()'), 'selection change / multi-select closes the text dialog')
assert.ok(view.includes('textTargetNodeId.value = node.id'), 'text dialog is bound to its target node')

// Existing image tool entries must stay in place (no regression by this change).
assert.ok(view.includes("import CanvasAngleDialog from '../components/canvas/CanvasAngleDialog.vue'"), 'angle dialog import preserved')
assert.ok(view.includes('@apply="applyAngleResult"'), 'angle apply wiring preserved')
assert.ok(view.includes('<CanvasImageInfoDialog'), 'image info dialog preserved')

console.log('PASS text dialog + workbench wiring contract (entry points, explicit-only request, editable preview, stale guards, single undo, a11y)')
console.log('\nCanvas text SFC compile checks passed')
