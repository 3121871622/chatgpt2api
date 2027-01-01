// Runnable assertions for the GenBox media-library "对比所选" flow.
// Covers the pure selection helpers plus SFC compile / static contracts for
// GenBoxLibraryCompareDialog.vue and GenBoxLibraryView.vue.
// Run from web-vue:
//   node src/user/components/genbox/genboxCompare.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewPath = path.resolve(here, '../../views/GenBoxLibraryView.vue')
const dialogPath = path.join(here, 'GenBoxLibraryCompareDialog.vue')

const bundle = await build({
  entryPoints: [path.join(here, 'genboxCompare.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const compare = await import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].text).toString('base64')}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function item(id, overrides = {}) {
  return {
    id,
    url: `https://example.test/${id}.png`,
    prompt: `prompt ${id}`,
    model: `model-${id}`,
    source: 'compare',
    createdAt: 1_700_000_000_000,
    ...overrides,
  }
}

const items = [item('a'), item('b'), item('c'), item('d'), item('e')]

// ------------------------------------------------------------ pure helpers
test('compare limits are exactly 2–4 images', () => {
  assert.equal(compare.GENBOX_COMPARE_MIN, 2)
  assert.equal(compare.GENBOX_COMPARE_MAX, 4)
  assert.equal(compare.canCompareSelection([]), false)
  assert.equal(compare.canCompareSelection(['a']), false)
  assert.equal(compare.canCompareSelection(['a', 'b']), true)
  assert.equal(compare.canCompareSelection(['a', 'b', 'c']), true)
  assert.equal(compare.canCompareSelection(['a', 'b', 'c', 'd']), true)
  assert.equal(compare.canCompareSelection(['a', 'b', 'c', 'd', 'e']), false)
})

test('duplicate ids count once when deciding the 2–4 limit', () => {
  assert.equal(compare.compareSelectionCount(['a', 'a', 'b', 'b']), 2)
  assert.equal(compare.canCompareSelection(['a', 'a']), false)
  assert.equal(compare.canCompareSelection(['a', 'a', 'b']), true)
  assert.equal(compare.canCompareSelection(['a', 'b', 'b', 'c', 'd', 'd']), true)
  assert.equal(compare.canCompareSelection(['a', 'b', 'c', 'd', 'd', 'e']), false)
})

test('selected items follow the library array order, not click order', () => {
  assert.deepEqual(compare.selectedCompareItems(items, ['d', 'b']).map((row) => row.id), ['b', 'd'])
  assert.deepEqual(compare.selectedCompareItems(items, ['e', 'a', 'c']).map((row) => row.id), ['a', 'c', 'e'])
  assert.deepEqual(compare.selectedCompareItems(items, ['b', 'a']).map((row) => row.id), ['a', 'b'])
  assert.deepEqual(compare.selectedCompareItems(items, []), [])
})

test('all 5 selected items are resolved: the limit disables the action instead of truncating', () => {
  const picked = compare.selectedCompareItems(items, items.map((row) => row.id))
  assert.deepEqual(picked.map((row) => row.id), ['a', 'b', 'c', 'd', 'e'])
  const state = compare.genboxCompareSelection(items, items.map((row) => row.id))
  assert.equal(state.count, 5)
  assert.equal(state.items.length, 5)
  assert.equal(state.canCompare, false)
  assert.match(state.hint, /最多选择 4 张进行对比/)
  assert.match(state.hint, /已选 5 张/)
  assert.match(state.hint, /请取消 1 张/)
  assert.match(state.title, /2–4 张/)
})

test('unknown (deleted) and duplicate ids are ignored without mutating the inputs', () => {
  const selectedIds = ['d', 'gone', 'b', 'd']
  const before = selectedIds.slice()
  const picked = compare.selectedCompareItems(items, selectedIds)
  assert.deepEqual(picked.map((row) => row.id), ['b', 'd'])
  assert.deepEqual(selectedIds, before, 'selectedIds array is not mutated')
  assert.equal(items.length, 5)
  assert.notEqual(picked, items, 'a new array is returned')

  const duplicateItems = [item('x', { model: 'first' }), item('x', { model: 'second' }), item('y')]
  assert.deepEqual(
    compare.selectedCompareItems(duplicateItems, ['x', 'y']).map((row) => row.model),
    ['first', 'model-y'],
    'a duplicate library id is rendered once',
  )
})

test('resolving against the full list ignores a narrower filter', () => {
  const filtered = items.filter((row) => row.id === 'a')
  assert.deepEqual(filtered.map((row) => row.id), ['a'])
  // b is hidden by the filter but still selected and still resolved.
  assert.deepEqual(compare.selectedCompareItems(items, ['b', 'a']).map((row) => row.id), ['a', 'b'])
})

test('hint appears for 1 and >4 only, with readable over-limit guidance', () => {
  assert.equal(compare.compareSelectionHint(0), '')
  assert.match(compare.compareSelectionHint(1), /再选 1 张.*2–4 张/)
  assert.equal(compare.compareSelectionHint(2), '')
  assert.equal(compare.compareSelectionHint(3), '')
  assert.equal(compare.compareSelectionHint(4), '')
  assert.equal(compare.compareSelectionHint(5), '最多选择 4 张进行对比（已选 5 张，请取消 1 张）')
  assert.equal(compare.compareSelectionHint(6), '最多选择 4 张进行对比（已选 6 张，请取消 2 张）')
})

test('button title always states the 2–4 range and the local/no-billing promise', () => {
  for (const count of [0, 1, 2, 3, 4, 5]) {
    const title = compare.compareButtonTitle(count)
    assert.match(title, /2–4 张/, `title for count ${count}`)
    assert.match(title, /不扣费/, `title for count ${count}`)
  }
  assert.match(compare.compareButtonTitle(2), /2 张/)
  assert.match(compare.compareButtonTitle(5), /最多选择 4 张进行对比/)
  assert.match(compare.compareButtonTitle(5), /已选 5 张/)
})

test('composed selection keeps count, disabled flag, hint and title in sync', () => {
  const cases = [
    [[], 0, false],
    [['a'], 1, false],
    [['a', 'b'], 2, true],
    [['a', 'b', 'c'], 3, true],
    [['a', 'b', 'c', 'd'], 4, true],
    [['a', 'b', 'c', 'd', 'e'], 5, false],
  ]
  for (const [ids, count, canCompare] of cases) {
    const state = compare.genboxCompareSelection(items, ids)
    assert.equal(state.count, count)
    assert.equal(state.items.length, count)
    assert.equal(state.canCompare, canCompare)
    assert.equal(state.hint, compare.compareSelectionHint(count))
    assert.equal(state.title, compare.compareButtonTitle(count))
  }
})

test('source labels match the media-library card wording', () => {
  assert.equal(compare.genboxSourceLabel('compare'), '多模型对比')
  assert.equal(compare.genboxSourceLabel('edit'), '精准改图')
  assert.equal(compare.genboxSourceLabel('canvas'), '无限画布')
  assert.equal(compare.genboxSourceLabel('klong'), '对话画师')
  assert.equal(compare.genboxSourceLabel('unknown'), '多模型对比')
  assert.equal(compare.genboxSourceLabel(''), '多模型对比')
})

// ------------------------------------------------------------ SFC compile
for (const file of [dialogPath, viewPath]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'genbox-compare-test'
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

// ----------------------------------------------------- view static contract
const view = await readFile(viewPath, 'utf8')
const dialog = await readFile(dialogPath, 'utf8')

test('toolbar keeps export/import/select-all/delete in order and appends compare after them', () => {
  const order = [
    '@click="exportLibrary"',
    '@click="importInput?.click()"',
    '@click="toggleSelectFiltered"',
    '@click="removeSelected"',
    '@click="openCompare"',
  ]
  const positions = order.map((needle) => view.indexOf(needle))
  positions.forEach((position, index) => assert.ok(position >= 0, `missing ${order[index]}`))
  for (let index = 1; index < positions.length; index += 1) {
    assert.ok(positions[index] > positions[index - 1], `${order[index]} stays after ${order[index - 1]}`)
  }
})

test('compare button is disabled outside 2–4, shows its count, title and over-limit hint', () => {
  assert.ok(view.includes(':disabled="!compareSelection.canCompare"'), 'button disabled binding')
  assert.ok(view.includes(':title="compareSelection.title"'), 'button title explains 2–4')
  assert.ok(view.includes("对比所选{{ compareSelection.count ? ` (${compareSelection.count})` : '' }}"), 'button shows the count')
  assert.ok(view.includes('v-if="compareSelection.hint"'), 'hint is rendered when present')
  assert.ok(view.includes('role="status"'), 'hint is a live status region')
  assert.ok(view.includes("'is-over': compareSelection.count > GENBOX_COMPARE_MAX"), 'over-limit hint gets emphasis')
})

test('view resolves selection against the full list and opens a local snapshot', () => {
  assert.ok(
    view.includes('const compareSelection = computed(() => genboxCompareSelection(items.value, selectedIds.value))'),
    'selection comes from items, not the filtered subset',
  )
  const openBody = view.match(/function openCompare\(\): void \{([\s\S]*?)\n\}/)?.[1] ?? ''
  assert.ok(openBody.includes('if (!compareSelection.value.canCompare) return'), 'open is guarded by 2–4')
  assert.ok(openBody.includes('compareSnapshot.value = compareSelection.value.items.slice()'), 'resolved snapshot is copied on open')
  assert.ok(openBody.includes('compareOpen.value = true'))
  assert.ok(view.includes('<GenBoxLibraryCompareDialog :open="compareOpen" :items="compareSnapshot" @close="closeCompare" />'))
  assert.equal(view.includes('<GenBoxLibraryCompareDialog v-if="compareOpen"'), false, 'dialog stays mounted until AppDialog restores focus')
})

test('closing the compare dialog keeps the checkbox selection', () => {
  const closeBody = view.match(/function closeCompare\(\): void \{([\s\S]*?)\n\}/)?.[1] ?? ''
  assert.ok(closeBody.includes('compareOpen.value = false'))
  assert.equal(closeBody.includes('selectedIds.value'), false, 'closeCompare must not clear selectedIds')
  assert.equal(closeBody.includes('selectedIds.value ='), false)
  assert.ok(view.includes('function toggleSelected('), 'checkbox toggle still exists')
})

test('existing export/import/remove/select-all/reuse paths are unchanged', () => {
  for (const needle of [
    'function exportLibrary',
    'function importLibrary',
    'function removeSelected',
    'function remove(item: GenBoxLibraryItem)',
    'function toggleSelected',
    'function toggleSelectFiltered',
    'const allFilteredSelected = computed',
    '<GenBoxImageActions :url="item.url" :prompt="item.prompt" :model="item.model" />',
    "path: '/genbox/edit', query: { from: item.url }",
    'subscribeGenBoxLibrary(load)',
  ]) {
    assert.ok(view.includes(needle), `missing existing path: ${needle}`)
  }
})

// --------------------------------------------------- dialog static contract
test('compare dialog uses AppDialog, wide 2–4 column grid, single column under 640px', () => {
  assert.ok(dialog.includes("import AppDialog from '../AppDialog.vue'"))
  assert.ok(dialog.includes('<AppDialog'))
  assert.ok(dialog.includes(':open="open"'), 'AppDialog follows the open prop so close can restore previous focus')
  assert.ok(dialog.includes('width="1180px"'), 'wide enough for four columns')
  assert.ok(dialog.includes('@close="emit(\'close\')"'), 'AppDialog close (Esc/backdrop/X) is wired')
  assert.ok(dialog.includes('.up-genboxcompare__grid--2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }'))
  assert.ok(dialog.includes('.up-genboxcompare__grid--3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }'))
  assert.ok(dialog.includes('.up-genboxcompare__grid--4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }'))
  assert.ok(/@media \(max-width: 640px\) \{[\s\S]*?\.up-genboxcompare__grid--2, \.up-genboxcompare__grid--3, \.up-genboxcompare__grid--4 \{ grid-template-columns: minmax\(0, 1fr\); \}/.test(dialog), '390px: single column')
  assert.ok(dialog.includes('<template #footer>'))
  assert.ok(dialog.includes('>关闭</button>'), 'footer close button')
})

test('each column shows source, model, createdAt, the full prompt and original-image links', () => {
  assert.ok(dialog.includes('{{ genboxSourceLabel(item.source) }}'), 'source label')
  assert.ok(dialog.includes('{{ item.model }}'), 'model')
  assert.ok(dialog.includes('{{ createdAtLabel(item.createdAt) }}'), 'createdAt')
  assert.ok(dialog.includes('{{ item.prompt ||'), 'prompt text without a clamp')
  assert.ok(dialog.includes('white-space: pre-wrap'), 'prompt line breaks are preserved')
  assert.ok(dialog.includes('overflow: auto'), 'prompt is scrollable')
  assert.equal(dialog.includes('-webkit-line-clamp'), false, 'prompt is not clamped')
  assert.ok(dialog.includes('tabindex="0"'), 'scrollable prompt is keyboard focusable')
  assert.ok(dialog.includes('@click="copyPrompt(item)"'), 'copy prompt button')
  assert.ok(dialog.includes('copyText(text)'), 'copy uses the shared clipboard helper')
  assert.ok(dialog.includes('target="_blank"'), 'opens original image in a new window')
  assert.ok(dialog.includes('rel="noopener noreferrer"'))
  assert.ok(dialog.includes(':href="item.url"'))
  assert.ok(dialog.includes("path: '/genbox/edit'"), '去改图 reuse link')
})

test('compare dialog stays local: no API, no library write, no billing call', () => {
  assert.equal(/from ['"][^'"]*\/api['"]/.test(dialog), false, 'does not import the network API')
  for (const banned of ['workshopApi', 'fetch(', 'addGenBoxLibrary', 'writeCreativeItem', 'removeGenBoxLibrary', 'importGenBoxLibrary']) {
    assert.equal(dialog.includes(banned), false, `compare dialog must stay local: ${banned}`)
  }
  assert.equal(dialog.includes('selectedIds'), false, 'dialog renders the snapshot only, never the live selection')
  assert.ok(dialog.includes('不调用模型、不保存新记录、不扣费'))
})

console.log(`\n${passed} genbox compare tests passed (pure helpers + SFC compile + static contracts)`)
