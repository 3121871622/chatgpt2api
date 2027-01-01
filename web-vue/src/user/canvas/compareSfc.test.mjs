// SFC compile + static wiring contract for Canvas 「前后对比」 (CanvasCompareDialog + workbench).
// Run from web-vue:  node src/user/canvas/compareSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const dialogFile = path.resolve(here, '../components/canvas/CanvasCompareDialog.vue')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')

for (const file of [dialogFile, viewFile]) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'canvas-compare-test'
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

// =================================================================== dialog
assert.equal(count(dialog, '<AppDialog'), 1, 'dialog wraps exactly one shared AppDialog')
assert.ok(
  dialog.includes('<AppDialog :open="open" title="前后对比" eyebrow="CANVAS · BEFORE / AFTER" width="760px" @close="emit(\'close\')">'),
  'AppDialog is always mounted and driven by :open (AppDialog restores focus); title/eyebrow/width are set',
)
assert.ok(dialog.includes("import AppDialog from '../AppDialog.vue'"), 'shared AppDialog is reused')
assert.equal(count(dialog, "emit('close')"), 2, 'only the AppDialog close handler and the footer button emit close')
assert.ok(dialog.includes("defineEmits<{ (event: 'close'): void }>()"), 'dialog only emits close (read-only: no apply/save event)')
assert.equal(count(dialog, "emit('"), 2, 'there is no other emit (no save / apply / update)')
assert.ok(!dialog.includes('图片信息'), '前后对比 is not mixed up with 图片信息')
assert.ok(dialog.includes("from '../../canvas/compareImages'") && dialog.includes('selectCanvasCompare('), 'before/after selection comes from the tested pure helper')
assert.equal(/metadata\.images|primaryImageId/.test(dialog), false, 'dialog never picks images itself; the helper owns selection')
assert.equal(/props\.node\.\w+\s*=|props\.node\.metadata\.\w+\s*=/.test(dialog), false, 'dialog never mutates node metadata')

// Read-only guarantee: no network / API / storage / timers / document writes.
assert.equal(/\bfetch\s*\(|workshopApi|XMLHttpRequest|localStorage|sessionStorage|setTimeout|setInterval|document\.cookie/.test(dialog), false, 'dialog makes no API request, writes no storage and schedules no timers')
assert.equal(/takeSnapshot|rememberSnapshot|scheduleSave|doc\.value\s*=|type="file"|<form/.test(dialog), false, 'dialog never takes undo snapshots, saves or edits the document')
assert.ok(dialog.includes('不保存') && dialog.includes('不请求生成接口') && dialog.includes('不扣费'), 'copy states it does not save / request generation / charge')
assert.ok(dialog.includes('不修改节点或画布'), 'copy states the node and canvas stay untouched')

// Core interaction: press-and-hold shows before, release immediately returns to after.
assert.ok(dialog.includes("const holding = computed(() => pointerHolding.value || keyHolding.value)"), 'pointer and keyboard holds are independent and OR-combined')
assert.ok(dialog.includes('@pointerdown="onStagePointerDown"'), 'pointer down on the picture starts holding before')
assert.ok(dialog.includes('@pointerdown.stop="onHoldPointerDown"'), 'pointer down on the hold button starts holding before')
for (const eventName of ['pointerup', 'pointercancel', 'pointerleave', 'lostpointercapture']) {
  assert.equal(count(dialog, `@${eventName}="onPointerRelease"`), 2, `${eventName} is handled on both the stage and the hold button`)
}
const pointerRelease = functionBody(dialog, 'function onPointerRelease(event: PointerEvent): void')
assert.ok(pointerRelease.includes('releasePointer(event.pointerId)'), 'release returns to after via the pointer id')
const beginHold = functionBody(dialog, 'function beginPointerHold(event: PointerEvent, element: HTMLElement | null): void')
assert.ok(beginHold.includes("if (!props.open || !selection.value?.available) return"), 'hold is ignored while closed / unavailable')
assert.ok(beginHold.includes("if (event.pointerType === 'mouse' && event.button !== 0) return"), 'only primary mouse button holds (touch/pen keep button === 0)')
assert.ok(beginHold.includes('activePointers.set(event.pointerId, element)') && beginHold.includes('pointerHolding.value = true'), 'pointer hold state is tracked per pointer id and target')
assert.ok(beginHold.includes('element.setPointerCapture(event.pointerId)'), 'pointer capture keeps pointerup/pointercancel delivery')
const releasePointer = functionBody(dialog, 'function releasePointer(pointerId: number): void')
assert.ok(releasePointer.includes('activePointers.delete(pointerId)'), 'pointer id is removed on release')
assert.ok(releasePointer.includes('releaseCapture(stageRef.value, pointerId)') && releasePointer.includes('releaseCapture(holdButtonRef.value, pointerId)'), 'capture is released on both possible capturing elements')
assert.ok(releasePointer.includes('pointerHolding.value = activePointers.size > 0'), 'multi-touch releases only when the last pointer is up')
const releaseCapture = functionBody(dialog, 'function releaseCapture(element: HTMLElement | null, pointerId: number): void')
assert.ok(releaseCapture.includes('element.hasPointerCapture(pointerId)') && releaseCapture.includes('element.releasePointerCapture(pointerId)'), 'pointer capture is checked and released explicitly')
assert.ok(releaseCapture.includes('catch'), 'capture release tolerates an already-ended pointer')
assert.equal(count(dialog, '@pointermove="onHoldPointerMove"'), 2, 'captured pointer moves are bounds-checked on both the stage and the hold button')
const holdMove = functionBody(dialog, 'function onHoldPointerMove(event: PointerEvent): void')
assert.ok(holdMove.includes("activePointers.has(event.pointerId)") && holdMove.includes('element.getBoundingClientRect()'), 'captured moves use the hold target bounds')
assert.ok(holdMove.includes('event.clientX < rect.left') && holdMove.includes('event.clientX > rect.right') && holdMove.includes('event.clientY < rect.top') && holdMove.includes('event.clientY > rect.bottom'), 'leaving the hold target in any direction releases')
assert.ok(holdMove.includes('releasePointer(event.pointerId)'), 'leaving the bounds returns to after immediately even when capture suppresses pointerleave')
const releaseAll = functionBody(dialog, 'function releaseAllHolds(): void')
assert.ok(releaseAll.includes('activePointers.clear()') && releaseAll.includes('pointerHolding.value = false') && releaseAll.includes('keyHolding.value = false'), 'releaseAllHolds clears pointers, pointer hold and key hold')
assert.ok(releaseAll.includes('releaseCapture(stageRef.value, pointerId)') && releaseAll.includes('releaseCapture(holdButtonRef.value, pointerId)'), 'releaseAllHolds releases every captured pointer')

// Keyboard Space/Enter hold (stage + button) and complete cleanup.
assert.equal(count(dialog, '@keydown="onHoldKeyDown"'), 2, 'keydown hold handler is bound on the stage and the hold button')
assert.equal(count(dialog, '@keyup="onHoldKeyUp"'), 2, 'keyup release handler is bound on the stage and the hold button')
assert.equal(count(dialog, '@blur="releaseKeyboardHold"'), 2, 'blur releases a held key on both targets')
const isHoldKey = functionBody(dialog, 'function isHoldKey(event: KeyboardEvent): boolean')
assert.ok(isHoldKey.includes("event.key === ' '") && isHoldKey.includes("event.key === 'Enter'"), 'Space and Enter are the hold keys')
const dialogKeyDown = functionBody(dialog, 'function onHoldKeyDown(event: KeyboardEvent): void')
assert.ok(dialogKeyDown.includes('holdKeyTargetIsEditable(event)'), 'typing Space/Enter in an input never triggers hold')
assert.ok(dialogKeyDown.includes('event.preventDefault()'), 'Space does not scroll the modal / Enter does not synthesize a click')
assert.ok(dialogKeyDown.includes('if (event.repeat) return') && dialogKeyDown.includes('keyHolding.value = true'), 'repeated keydown never releases; the first keydown starts holding')
const keyUp = functionBody(dialog, 'function onHoldKeyUp(event: KeyboardEvent): void')
assert.ok(keyUp.includes('event.preventDefault()') && keyUp.includes('releaseKeyboardHold()'), 'keyup releases the hold immediately')
const releaseKey = functionBody(dialog, 'function releaseKeyboardHold(): void')
assert.ok(releaseKey.includes('keyHolding.value = false'), 'keyboard hold has a dedicated reset')

// Global safety nets + lifecycle cleanup.
const windowEnd = functionBody(dialog, 'function onWindowPointerEnd(event: PointerEvent): void')
assert.ok(windowEnd.includes('activePointers.has(event.pointerId)') && windowEnd.includes('releasePointer(event.pointerId)'), 'window pointerup/pointercancel releases known pointers even outside the stage')
const windowBlur = functionBody(dialog, 'function onWindowBlur(): void')
assert.ok(windowBlur.includes('releaseAllHolds()'), 'window blur releases every hold')
const attach = functionBody(dialog, 'function attachGlobalRelease(): void')
assert.ok(attach.includes("window.addEventListener('pointerup', onWindowPointerEnd)") && attach.includes("window.addEventListener('pointercancel', onWindowPointerEnd)") && attach.includes("window.addEventListener('blur', onWindowBlur)"), 'all three window release listeners are attached on open')
const detach = functionBody(dialog, 'function detachGlobalRelease(): void')
assert.ok(detach.includes("window.removeEventListener('pointerup', onWindowPointerEnd)") && detach.includes("window.removeEventListener('pointercancel', onWindowPointerEnd)") && detach.includes("window.removeEventListener('blur', onWindowBlur)"), 'all three window release listeners are removed on close')
const openWatch = dialog.slice(dialog.indexOf("watch(\n  () => props.open"), dialog.indexOf('onBeforeUnmount(() => {'))
assert.ok(openWatch.includes('releaseAllHolds()'), 'open state changes always release holds first')
assert.ok(openWatch.includes('selection.value = selectCanvasCompare(props.node, compareUrl)'), 'the before/after pair is snapshotted when the dialog opens')
assert.ok(openWatch.includes("splitMode.value = false") && openWatch.includes('splitPercent.value = 50'), 'split mode resets on every open')
assert.ok(openWatch.includes('selection.value = null'), 'closing drops the snapshot')
assert.ok(openWatch.includes('attachGlobalRelease()') && openWatch.includes('detachGlobalRelease()'), 'global listeners follow open/close')
assert.ok(openWatch.includes('{ immediate: true }'), 'watch runs immediately for the initial open state')
const unmount = functionBody(dialog, 'onBeforeUnmount(() => {')
assert.ok(unmount.includes('releaseAllHolds()') && unmount.includes('detachGlobalRelease()'), 'unmount releases holds and removes window listeners')
assert.ok(dialog.includes('@click.prevent'), 'the hold button click is a no-op (no toggle/save on release)')
assert.equal(/SplitMode\.value\s*=\s*!splitMode|@click="[^"]*holding/.test(dialog), false, 'clicking never toggles the hold state')

// Optional split-slider comparison (left original / right generated).
assert.ok(dialog.includes('v-model="splitMode"') && dialog.includes('分割线对比'), 'split comparison is opt-in via a checkbox')
assert.ok(dialog.includes('type="range"') && dialog.includes('min="0"') && dialog.includes('max="100"') && dialog.includes('step="1"'), 'the split slider is a 0..100 range input')
assert.ok(dialog.includes('aria-label="分割线位置：左侧原图，右侧生成后"') && dialog.includes(':aria-valuetext="splitAriaValueText"'), 'split slider has an accessible name and value text')
assert.ok(dialog.includes('左侧原图，右侧生成后'), 'copy explains left=before / right=after')
assert.ok(dialog.includes('@pointerdown.stop') && dialog.includes('@keydown.stop') && dialog.includes('@keyup.stop'), 'the slider does not start picture hold or steal stage key handling')
assert.ok(/\.up-cworkcompare__split\s*\{[^}]*position:\s*absolute/.test(dialog), 'the slider overlays the picture instead of resizing it')
const splitInput = functionBody(dialog, 'function onSplitInput(event: Event): void')
assert.ok(splitInput.includes('splitPercent.value = clampCompareSplit(target?.value)'), 'slider input is clamped through the tested pure helper')
const clip = dialog.slice(dialog.indexOf('const beforeClipStyle = computed'), dialog.indexOf('const splitAriaValueText'))
assert.ok(clip.includes('compareSplitClipPath(splitPercent.value)'), 'before image clip comes from the tested pure helper')
assert.ok(dialog.includes(":style=\"{ left: `${splitPercent}%` }\""), 'the divider follows the split percent')
assert.ok(dialog.includes("'is-split': splitMode, 'is-holding': holding"), 'stage classes reflect split and hold state')

// Before/after are labelled and distinguishable; hold shows full before.
assert.ok(dialog.includes('data-compare-role="before"') && dialog.includes('data-compare-role="after"'), 'both images have stable role hooks')
assert.ok(dialog.includes(':src="selection.before.url"') && dialog.includes(':src="selection.after.url"'), 'both images render the helper-selected URLs')
assert.ok(dialog.includes('alt="原图"') && dialog.includes('alt="生成后图片"'), 'both images have descriptive alt text')
assert.ok(dialog.includes('第 {{ selection.before.index + 1 }} / {{ selection.imageCount }} 张 · 最早一张'), 'before is labelled as the oldest image')
assert.ok(dialog.includes('{{ compareAfterSourceLabel(selection.afterSource) }}'), 'after is labelled with how it was selected')
assert.ok(dialog.includes('第 {{ selection.after.index + 1 }} / {{ selection.imageCount }} 张 ·'), 'after shows its position in the image list')
assert.ok(dialog.includes('data-compare-before-meta') && dialog.includes('data-compare-after-meta'), 'meta rows identify both roles')
assert.ok(dialog.includes('up-cworkcompare__stage.is-holding .up-cworkcompare__img--after { visibility: hidden; }'), 'holding hides after so only the full original shows')
assert.ok(dialog.includes('up-cworkcompare__stage.is-split .up-cworkcompare__img--before') && dialog.includes('up-cworkcompare__stage.is-holding .up-cworkcompare__img--before'), 'before is shown in split mode and while holding')

// Hints / status / a11y / empty + error states / mobile.
assert.ok(dialog.includes('按住查看原图，松开看生成后'), 'the required press hint is shown')
assert.ok(dialog.includes('按住查看原图') && dialog.includes('松开看生成后'), 'hold button + hint explain the interaction')
assert.ok(dialog.includes('role="status" aria-live="polite"') && dialog.includes('当前：原图（松开立即回到生成后）') && dialog.includes('当前：生成后'), 'current before/after state is announced')
assert.ok(dialog.includes('role="group"') && dialog.includes('tabindex="0"'), 'the stage is keyboard focusable')
assert.ok(dialog.includes('aria-label="前后对比画面：按住空格或回车查看原图，松开回到生成后"') && dialog.includes('aria-describedby="canvas-compare-hint"'), 'the stage has an accessible name/description')
assert.ok(dialog.includes('id="canvas-compare-hint"'), 'the hint target exists')
assert.ok(dialog.includes(':aria-label="holdButtonLabel"') && dialog.includes('aria-describedby="canvas-compare-hint"'), 'the hold button is described for assistive tech')
assert.ok(dialog.includes('data-autofocus'), 'AppDialog focuses the hold button on open so Space/Enter work immediately')
assert.ok(dialog.includes('v-if="beforeFailed || afterFailed"') && dialog.includes('role="alert"') && dialog.includes('@error="beforeFailed = true"') && dialog.includes('@error="afterFailed = true"'), 'image load failures are surfaced')
assert.ok(dialog.includes('暂无可对比内容') && dialog.includes("selection?.message || '当前节点没有可对比的图片'"), 'unavailable state explains why (single / same URL / none)')
assert.ok(dialog.includes('<template #footer>') && dialog.includes('>关闭</button>'), 'footer only closes')
assert.ok(dialog.includes('@media (max-width: 560px)') && dialog.includes('touch-action: none') && dialog.includes('user-select: none'), '390px layout + touch hold behaviour are covered')
assert.equal(/min-width:\s*[3-9]\d\dpx/.test(dialog), false, 'no fixed min-width that would overflow 390px')
assert.ok(dialog.includes('max-height: 48vh') && dialog.includes('grid-template-columns: 1fr'), 'narrow screens constrain the stage and stack metadata')

// ===================================================================== view
assert.equal(count(view, "import CanvasCompareDialog from '../components/canvas/CanvasCompareDialog.vue'"), 1, 'workbench imports the compare dialog once')
assert.equal(count(view, '<CanvasCompareDialog'), 1, 'workbench mounts the compare dialog once')
assert.ok(
  /<CanvasCompareDialog\s+:open="compareOpen"\s+:node="compareTargetNode"\s+@close="closeCompareDialog"\s*\/>/.test(view),
  'compare dialog is always mounted, bound to frozen target state and closes through the helper',
)
assert.ok(view.includes("import { selectCanvasCompare } from '../canvas/compareImages'"), 'workbench uses the tested pure helper')
assert.ok(view.includes('const compareOpen = ref(false)') && view.includes("const compareTargetNodeId = ref('')"), 'compare state starts closed / without target')

// Entry points: selected-node toolbar + right-click menu, only for image nodes with images.
const toolbarButton = view.match(/<button[^>]*@click="openSelectedCompare"[^>]*>前后对比<\/button>/)
assert.ok(toolbarButton, 'selected toolbar adds 前后对比')
assert.ok(toolbarButton[0].includes('v-if="compareCandidateNode"'), 'toolbar entry only renders for image nodes with images')
assert.ok(toolbarButton[0].includes(':disabled="!selectedCompare.available"'), 'toolbar entry is disabled when there is only one image or URLs are identical')
assert.ok(toolbarButton[0].includes(':title="selectedCompare.message"'), 'toolbar entry explains why it is disabled')
const menuButton = view.match(/<button[^>]*@click="closeContextMenu\(\); openSelectedCompare\(\)"[^>]*>前后对比<\/button>/)
assert.ok(menuButton, 'right-click menu adds 前后对比')
assert.ok(menuButton[0].includes('v-if="contextCompareNode"') && menuButton[0].includes(':disabled="!contextCompare.available"') && menuButton[0].includes(':title="contextCompare.message"'), 'context-menu entry has the same availability + explanation')
assert.equal(count(view, 'openSelectedCompare'), 3, 'one definition + toolbar + context menu entry')
assert.ok(view.includes("if (!node || node.type !== 'image' || !nodeImages(node).length) return null"), 'candidate computation requires an image node with images')
assert.ok(view.includes('const selectedCompare = computed(() => selectCanvasCompare(compareCandidateNode.value, absoluteImageUrl))'), 'toolbar availability uses the tested helper with canonical URLs')
assert.ok(view.includes('const contextCompare = computed(() => selectCanvasCompare(contextCompareNode.value, absoluteImageUrl))'), 'context-menu availability uses the tested helper')
assert.ok(view.includes('const compareTargetNode = computed(() => doc.value?.nodes.find((node) => node.id === compareTargetNodeId.value) || null)'), 'target resolves live from the document')

const openBody = functionBody(view, 'function openSelectedCompare(): void')
assert.ok(openBody.includes('selectedActionNode.value') && openBody.includes("node.type !== 'image'"), 'open requires a single selected image node')
assert.ok(openBody.includes('selectCanvasCompare(node, absoluteImageUrl)'), 'open re-checks availability with the tested helper')
assert.ok(openBody.includes('if (!comparison.available)') && openBody.includes('toastError(comparison.message)'), 'unavailable comparison is refused with the helper message')
assert.ok(openBody.includes('compareTargetNodeId.value = node.id') && openBody.includes('compareOpen.value = true'), 'open only records the target and opens the dialog')
assert.equal(/remember\(|takeSnapshot|rememberSnapshot|scheduleSave|workshopApi|fetch\(|node\.metadata\.\w+\s*=|doc\.value\s*=/.test(openBody), false, 'opening compare mutates nothing, schedules no save and calls no API')
const closeBody = functionBody(view, 'function closeCompareDialog(): void')
assert.ok(closeBody.includes('compareOpen.value = false') && closeBody.includes("compareTargetNodeId.value = ''"), 'closing clears both open state and target')

const selectionWatch = view.slice(view.indexOf("watch(\n  () => selectedActionNode.value?.id || ''"), view.indexOf('watch(imageInfoNode'))
assert.ok(selectionWatch.includes('if (compareOpen.value && id !== compareTargetNodeId.value) closeCompareDialog()'), 'switching / clearing selection closes compare')
const targetWatch = view.slice(view.indexOf('watch(compareTargetNode'), view.indexOf('watch(angleStillMatches'))
assert.ok(targetWatch.includes('if (!node && compareOpen.value) closeCompareDialog()'), 'deleting the target node closes compare')
const viewKeyDown = functionBody(view, 'function onKeyDown(event: KeyboardEvent): void')
assert.ok(viewKeyDown.includes('compareOpen.value'), 'canvas keyboard shortcuts bail out while compare is open')
assert.ok(viewKeyDown.indexOf('compareOpen.value') < viewKeyDown.indexOf("event.key === 'Escape'"), 'compare guard precedes the Escape shortcut')
const closeGenerator = functionBody(view, 'function closeGenerator(): void')
assert.ok(closeGenerator.includes('closeCompareDialog()'), 'closing the generator panel closes compare')
const loadDoc = functionBody(view, 'async function loadDoc(): Promise<void>')
assert.ok(loadDoc.includes('closeCompareDialog()'), 'loadDoc closes a stale compare dialog')
const viewUnmount = functionBody(view, 'function onBeforeUnmount(): void')
assert.ok(viewUnmount.includes('closeCompareDialog()'), 'unmount closes compare state')

// Existing image info entry stays intact / distinct.
assert.ok(view.includes('openSelectedImageInfo') && view.includes('<CanvasImageInfoDialog'), '图片信息 remains separate and untouched')
assert.ok(view.includes('compareCandidateNode') && view.includes('contextCompareNode'), 'compare has its own candidate state, not 图片信息 state')

console.log('PASS compare dialog + workbench wiring contract (hold pointer/keyboard, pointer capture cleanup, split slider, a11y, read-only, 390px)')
console.log('\nCanvas compare SFC compile checks passed')
