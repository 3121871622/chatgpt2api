// SFC compile + wiring contract for Canvas 生成偏好 (GN-11).
// Run from web-vue:  node src/user/canvas/generationPrefsSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasGenerationPrefsDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')
const helperFile = path.resolve(here, 'generationPreferences.ts')

// --------------------------------------------------------------- SFC compile
for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-prefs-test'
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
const helper = await readFile(helperFile, 'utf8')

function sliceBetween(source, startToken, endToken, label = `${startToken} .. ${endToken}`) {
  const start = source.indexOf(startToken)
  const end = source.indexOf(endToken, start + startToken.length)
  assert.ok(start >= 0 && end > start, `could not locate ${label}`)
  return source.slice(start, end)
}
function blockAt(source, openBraceIndex) {
  let depth = 0
  for (let index = openBraceIndex; index < source.length; index += 1) {
    const char = source[index]
    if (char === '{') depth += 1
    else if (char === '}') {
      depth -= 1
      if (depth === 0) return source.slice(openBraceIndex, index + 1)
    }
  }
  throw new Error('unbalanced braces')
}

// ------------------------------------------------------ pure helper contract
assert.ok(helper.includes("import { readCreativeItem, writeCreativeItem } from '../creativeStorage'"), 'helper goes through uid-scoped creativeStorage')
assert.equal(/^import .* from 'vue'$/m.test(helper), false, 'helper is pure: no Vue import')
assert.equal(/from '\.\.\/composables/.test(helper), false, 'helper does not pull the Vue-based capabilities composable into Node tests')
assert.equal(/localStorage/.test(helper), false, 'helper never touches localStorage directly (creativeStorage owns the uid bucket)')
assert.ok(helper.includes("export const CANVAS_GENERATION_PREFS_KEY = 'qm_canvas_generation_prefs_v1'"), 'storage key is qm_canvas_generation_prefs_v1')
assert.ok(helper.includes('export interface CanvasGenerationPreferences') && helper.includes('useLast: boolean') && helper.includes('last?: CanvasGenerationParams'), 'CanvasGenerationPreferences = { useLast; last? }')
assert.ok(helper.includes('record.useLast === true'), 'useLast only honors literal true')
assert.ok(helper.includes('if (!model) return undefined'), 'a last without a model is unusable')
assert.ok(helper.includes('if (!String(uid ?? \'\').trim()) return { useLast: false }'), 'read with no uid returns the default without reading')
assert.ok(helper.includes('if (!String(uid ?? \'\').trim()) return false'), 'write with no uid refuses to write')
assert.ok(helper.includes('clampCanvasGenerationCount(record.count)') && helper.includes('CANVAS_GENERATION_PREFS_MAX_COUNT = 4'), 'stored count is clamped 1..4')
assert.ok(helper.includes("normalizeCanvasGenerationQuality(record.quality)"), 'stored quality only keeps valid tokens (unknown -> auto)')
assert.ok(helper.includes('rememberCanvasGenerationSuccess') && helper.includes('return { useLast: current.useLast, last }'), 'remember keeps the toggle and replaces last')
assert.ok(helper.includes('export function preferenceDefaultsForOpen'), 'preferenceDefaultsForOpen exists')
assert.ok(helper.includes('const last = prefs.useLast ? prefs.last : undefined'), 'preferences only apply when useLast is true')
assert.ok(helper.includes('const wantedModel = metaModel || last?.model || \'\''), 'metadata model wins over the remembered model')
assert.ok(helper.includes('const selected = items.find((item) => item.model === wantedModel) || items[0]'), 'unavailable model falls back to items[0]')
assert.ok(helper.includes('else if (!metaSize && last && capabilities.sizeValues.includes(last.size))'), 'size preference only fills a missing metadata.size and must be supported by the chosen model')
assert.ok(helper.includes('count = clampCanvasGenerationCount(last.count, capabilities.maxN)'), 'remembered count is clamped to the chosen model max_n')
assert.ok(helper.includes('const quality = metaQuality || (last ? normalizeCanvasGenerationQuality(last.quality) : \'auto\')'), 'quality uses only valid remembered values, unknown -> auto')
assert.equal(/writeCreativeItem\([^)]*JSON\.stringify\(normalizeCanvasGenerationPreferences/.test(helper), true, 'write normalizes before persisting')

// ------------------------------------------------------------ dialog contract
assert.equal((dialog.match(/<AppDialog/g) || []).length, 1, 'dialog wraps a single AppDialog')
assert.ok(dialog.includes('import AppDialog from \'../AppDialog.vue\''), 'dialog reuses the shared AppDialog')
assert.ok(dialog.includes('<AppDialog :open="open"') && !dialog.includes(':open="true"'), 'dialog is always mounted and driven by :open, so AppDialog restores focus')
assert.ok(dialog.includes('title="生成偏好"') && dialog.includes('eyebrow="CANVAS PREFERENCES"'), 'dialog title / eyebrow')
assert.ok(dialog.includes('@close="emit(\'close\')"'), 'Esc / close icon / backdrop only emit close')
assert.ok(dialog.includes('type="checkbox"') && dialog.includes(':checked="normalized.useLast"') && dialog.includes('@change="onToggle"'), 'checkbox reflects and toggles useLast')
assert.ok(dialog.includes('新节点沿用上次成功生成参数'), 'checkbox copy matches the spec')
assert.ok(dialog.includes('emit(\'update:prefs\', current.last ? { useLast: checked, last: current.last } : { useLast: checked })'), 'toggle emits immediately (instant save) while preserving last')
assert.ok(dialog.includes('emit(\'update:prefs\', { useLast: normalized.value.useLast })'), 'clear removes only last and keeps the toggle')
assert.ok(dialog.includes('清除已记住的参数') && dialog.includes(':disabled="!remembered"'), 'clear button is disabled in the empty state')
assert.ok(dialog.includes('class="up-cworkprefs__grid"') && dialog.includes('{{ remembered.model }}') && dialog.includes('{{ remembered.size || \'自动\' }}') && dialog.includes('{{ remembered.count }} 张') && dialog.includes('{{ qualityLabel }}'), 'summary shows model / size / count / quality')
assert.ok(dialog.includes('canvasGenerationQualityLabel') && dialog.includes('已记住的参数'), 'quality summary comes from the tested label helper')
assert.ok(dialog.includes('还没有记住任何参数'), 'empty state is explained')
assert.ok(dialog.includes('只影响新节点') && dialog.includes('重试') && dialog.includes('已有节点'), 'copy explains new-node-only scope and retry behavior')
assert.ok(dialog.includes('不会调用模型、发起生成请求或计费'), 'copy says the dialog never triggers a model call or billing')
assert.ok(dialog.includes('修改即时保存') && dialog.includes('没有单独的「保存」按钮'), 'copy explains instant save without an explicit save button')
assert.equal(/<button[^>]*>\s*保存\s*<\/button>/.test(dialog), false, 'there is no explicit 保存 button')
assert.ok(dialog.includes('><button type="button" class="up-btn" @click="emit(\'close\')">关闭</button>') || dialog.includes('@click="emit(\'close\')">关闭</button>'), 'footer only closes')
assert.equal(/workshopApi|fetch\(|creativeCatalog|localStorage|readCanvasGenerationPreferences|writeCanvasGenerationPreferences/.test(dialog), false, 'dialog never calls an API or storage itself')
assert.ok(dialog.includes('emit(\'update:prefs\'') && dialog.includes('emit(\'close\')'), 'dialog only emits (view owns persistence)')
assert.ok(dialog.includes('width="560px"'), 'dialog width is bounded by AppDialog min(width, 100vw - 24px)')
assert.ok(dialog.includes('@media (max-width: 560px)') && dialog.includes('overflow-wrap: anywhere') && dialog.includes('word-break: break-all'), 'dialog stacks/breaks long model names at narrow widths (390px)')
assert.equal(/min-width:\s*[3-9]\d\dpx/.test(dialog), false, 'no fixed min-width that would overflow 390px')

// ------------------------------------------------------------- view contract
assert.equal((view.match(/import CanvasGenerationPrefsDialog from '\.\.\/components\/canvas\/CanvasGenerationPrefsDialog\.vue'/g) || []).length, 1, 'workbench imports the prefs dialog')
assert.equal((view.match(/<CanvasGenerationPrefsDialog/g) || []).length, 1, 'workbench mounts the prefs dialog once')
assert.ok(/<CanvasGenerationPrefsDialog\s+:open="prefsDialogOpen"\s+:prefs="generationPrefs"\s+@close="prefsDialogOpen = false"\s+@update:prefs="saveGenerationPrefs"\s*\/>/.test(view), 'prefs dialog is always mounted, bound to state, and closes without saving')
assert.ok(view.includes('import { useUserAuthStore } from \'../stores/auth\''), 'workbench reads the signed-in user')
assert.ok(view.includes('const auth = useUserAuthStore()'), 'auth store is instantiated')
assert.ok(view.includes('const generationPrefsUid = computed(() => String(auth.user?.id || \'\').trim())'), 'preferences uid tracks the auth user (empty when signed out)')
assert.ok(view.includes('const prefsDialogOpen = ref(false)') && view.includes('const generationPrefs = ref<CanvasGenerationPreferences>({ useLast: false })'), 'prefs state starts closed / default')
assert.ok(view.includes('watch(generationPrefsUid, () => { refreshGenerationPrefs() }, { immediate: true })'), 'prefs reload on account switch / initial mount')

// Topbar: the 偏好 button sits immediately after 快捷键.
const toolbarButton = view.match(/快捷键<\/button>\s*<button[^>]*@click="openGenerationPrefsDialog"[^>]*>偏好<\/button>/)
assert.ok(toolbarButton, '偏好 button is placed right next to 快捷键 in the toolbar')
assert.ok(toolbarButton[0].includes('title="生成偏好：记住上次成功参数并用于新节点"'), '偏好 button has an explanatory title')
assert.equal((view.match(/openGenerationPrefsDialog/g) || []).length, 2, 'one definition + one toolbar entry')
assert.ok(view.includes('prefsDialogOpen.value = true') && view.includes('refreshGenerationPrefs()'), 'opening re-reads the stored preference')
assert.ok(view.includes('shortcutsOpen.value || prefsDialogOpen.value || mcpGuideOpen.value'), 'keyboard guard includes prefsDialogOpen')
assert.ok(/if \([^\n]*prefsDialogOpen\.value[^\n]*\) return/.test(view), 'onKeyDown bails out while the prefs dialog is open')

// Persistence lives in the view, scoped to the uid.
const refreshBody = sliceBetween(view, 'function refreshGenerationPrefs(): void {', '\n}\n')
assert.ok(refreshBody.includes('generationPrefs.value = readCanvasGenerationPreferences(generationPrefsUid.value)'), 'refresh reads with the current auth uid')
const saveBody = sliceBetween(view, 'function saveGenerationPrefs(next: CanvasGenerationPreferences): void {', '\n}\n')
assert.ok(saveBody.includes('const uid = generationPrefsUid.value') && saveBody.includes('if (!uid) return'), 'save refuses to write without a uid')
assert.ok(saveBody.includes('normalizeCanvasGenerationPreferences(next)') && saveBody.includes('writeCanvasGenerationPreferences(normalized, uid)'), 'save normalizes and writes under the uid bucket')
assert.ok(saveBody.includes('toastError(') && !saveBody.includes('close'), 'storage failure surfaces a toast; saving never closes the dialog')

// Remembering: global last on success only, uid snapshotted at request start.
const rememberFnBody = sliceBetween(view, 'function rememberSuccessfulGeneration(uid: string, params:', '\nasync function openGenerator')
assert.ok(rememberFnBody.includes('if (!uid) return'), 'remember is a no-op without a uid')
assert.ok(rememberFnBody.includes('const current = readCanvasGenerationPreferences(uid)') && rememberFnBody.includes('rememberCanvasGenerationSuccess(current, params)'), 'remember re-reads the bucket and keeps its useLast toggle')
assert.ok(rememberFnBody.includes('if (!writeCanvasGenerationPreferences(next, uid)) return'), 'write failure leaves in-memory state unchanged')
assert.ok(rememberFnBody.includes('if (uid === generationPrefsUid.value) generationPrefs.value = next'), 'in-memory state only follows the still-signed-in account')
assert.equal(/generatorOpenRun|node\.id|nodeId/.test(rememberFnBody), false, 'last is global (not per-node) and not gated by the open-run stale guard')

// openGenerator: retry branch untouched, non-retry applies the tested helper.
const openBody = sliceBetween(view, 'async function openGenerator(node: CanvasNodeData', '\nasync function generateForNode')
assert.equal((openBody.match(/preferenceDefaultsForOpen\(/g) || []).length, 1, 'preferences resolved exactly once when opening the generator')
const retryStart = openBody.indexOf('if (retry) {')
assert.ok(retryStart > 0, 'retry branch exists')
const retryBlock = blockAt(openBody, retryStart + 'if (retry) '.length)
assert.equal(retryBlock.includes('preferenceDefaultsForOpen') || retryBlock.includes('readCanvasGenerationPreferences'), false, 'retry never consults preferences')
assert.ok(retryBlock.includes('const storedModel = String(node.metadata.model || \'\')'), 'retry still restores the failed attempt\'s stored model')
assert.ok(retryBlock.includes('原模型「${storedModel}」当前不可用，已保留原提示词与参数；请更换模型后重试'), 'retry keeps the unavailable-model error')
assert.ok(retryBlock.includes('原尺寸不再被当前模型支持，已保留原参数；请重新选择尺寸后重试'), 'retry keeps the unsupported-size error')
assert.ok(retryBlock.includes('原张数超过当前模型上限，已保留原参数；请重新选择张数后重试'), 'retry keeps the over-limit-count error')
const prefsCallIndex = openBody.indexOf('preferenceDefaultsForOpen({')
assert.ok(openBody.indexOf(retryBlock) + retryBlock.length < prefsCallIndex, 'preferences only run after the retry branch returns')
const nonRetryBlock = openBody.slice(prefsCallIndex)
assert.ok(nonRetryBlock.includes('prefs: readCanvasGenerationPreferences(generationPrefsUid.value)'), 'non-retry reads the current uid\'s preference')
assert.ok(nonRetryBlock.includes('items,') && nonRetryBlock.includes('nodeMeta: node.metadata'), 'helper receives the operation catalog and node metadata')
assert.ok(nonRetryBlock.includes('applyingGeneratorDefaults = true') && nonRetryBlock.includes('genModel.value = defaults.model') && nonRetryBlock.includes('genSize.value = defaults.size') && nonRetryBlock.includes('genCount.value = defaults.count') && nonRetryBlock.includes('genQuality.value = defaults.quality'), 'all four defaults come from the tested helper')
assert.ok(nonRetryBlock.includes('await nextTick()') && nonRetryBlock.includes('applyingGeneratorDefaults = false'), 'genModel watcher is muted while defaults are applied')
assert.ok(nonRetryBlock.includes('if (!defaults)') && nonRetryBlock.includes('creativeCatalogEmptyMessage(genOperation.value)'), 'missing catalog surfaces the existing empty message')

// generateForNode: one unified write after images were returned, never in catch.
const genBody = sliceBetween(view, 'async function generateForNode(expectedNodeId?: string)', '\nfunction retryButtonLabel')
assert.equal((genBody.match(/const requestUid = generationPrefsUid\.value/g) || []).length, 1, 'uid is snapshotted once per request')
assert.ok(genBody.indexOf('const requestUid = generationPrefsUid.value') < genBody.indexOf('  try {'), 'uid snapshot happens before the request is sent')
assert.equal((genBody.match(/rememberSuccessfulGeneration\(/g) || []).length, 1, 'exactly one success write per request')
const tryIndex = genBody.indexOf('  try {')
const catchIndex = genBody.indexOf('  } catch (err) {')
const finallyIndex = genBody.indexOf('  } finally {')
const rememberIndex = genBody.indexOf('rememberSuccessfulGeneration(requestUid, {')
assert.ok(tryIndex >= 0 && tryIndex < rememberIndex && rememberIndex < catchIndex && catchIndex < finallyIndex, 'success write sits at the end of the try block')
assert.ok(rememberIndex > genBody.indexOf('const images = urls.map'), 'success write only happens after images were returned')
assert.ok(genBody.indexOf('workshopApi.generate({') > 0 && genBody.indexOf('workshopApi.generate({') < rememberIndex, 'plain generate path reaches the success write')
assert.ok(genBody.indexOf('workshopApi.editByUrl({') > 0 && genBody.indexOf('workshopApi.editByUrl({') < rememberIndex, 'editByUrl path reaches the success write')
assert.ok(genBody.indexOf('workshopApi.edit(form)') > 0 && genBody.indexOf('workshopApi.edit(form)') < rememberIndex, 'mask edit path reaches the success write')
assert.ok(genBody.slice(rememberIndex, catchIndex).includes('model: requestModel') && genBody.slice(rememberIndex, catchIndex).includes('size: requestSize') && genBody.slice(rememberIndex, catchIndex).includes('count: requestCount') && genBody.slice(rememberIndex, catchIndex).includes('quality: requestQuality'), 'the actual request values are remembered (never re-read from mutable live fields)')
const catchBlock = genBody.slice(catchIndex, finallyIndex)
assert.equal(catchBlock.includes('rememberSuccessfulGeneration') || catchBlock.includes('writeCanvasGenerationPreferences'), false, 'failed / rejected requests never write preferences')
assert.ok(catchBlock.includes("node.metadata.status = 'error'"), 'existing failure handling is unchanged')
assert.ok(genBody.includes('if (expectedId && node.id !== expectedId) return'), 'existing expectedNodeId stale guard is unchanged')
assert.ok(view.includes("if (!urls.length) throw new Error(result.message || '生成完成，但没有返回图片')"), 'empty result still throws before the success write')

// Counts: only the dialog save + the success path write preferences.
assert.equal((view.match(/writeCanvasGenerationPreferences/g) || []).length, 3, 'one import + saveGenerationPrefs + rememberSuccessfulGeneration only')
assert.equal((view.match(/saveGenerationPrefs/g) || []).length, 2, 'saveGenerationPrefs is only wired to the dialog update event')
assert.equal((view.match(/readCanvasGenerationPreferences/g) || []).length, 4, 'one import + refresh + save-path read + remember re-read')

console.log('PASS generation prefs dialog + workbench wiring contract (uid buckets, instant save, retry untouched, success-only remember, keyboard guard, 390px)')
console.log('\nCanvas generation prefs SFC compile checks passed')
