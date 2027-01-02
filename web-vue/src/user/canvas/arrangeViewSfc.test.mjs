// SFC compile + wiring contract for Canvas selection align / equal-gap distribute.
// Run from web-vue:  node src/user/canvas/arrangeViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')
const helperFile = path.join(here, 'arrange.ts')
const helperTestFile = path.join(here, 'arrange.test.mjs')
const studioFile = path.resolve(here, '../views/WorkshopStudioView.vue')

const source = await readFile(viewFile, 'utf8')
const helper = await readFile(helperFile, 'utf8')
const helperTest = await readFile(helperTestFile, 'utf8')
const studio = await readFile(studioFile, 'utf8')

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function stripComments(code) {
  return code.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}
function extractBetween(text, startMarker, endMarker, label) {
  const start = text.indexOf(startMarker)
  assert.ok(start >= 0, `missing ${label} start: ${startMarker}`)
  const end = text.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `missing ${label} end: ${endMarker}`)
  return text.slice(start, end)
}
function countOf(text, needle) {
  return text.split(needle).length - 1
}

// ---------------------------------------------------------------- SFC compile
const { descriptor, errors } = parse(source, { filename: viewFile })
assert.equal(errors.length, 0, `CanvasWorkbenchView.vue parse errors:\n${errors.map(String).join('\n')}`)
assert.ok(descriptor.template, 'CanvasWorkbenchView.vue has a template')
const id = 'canvas-arrange-test'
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

const css = source.slice(source.indexOf('<style scoped>'))

// ------------------------------------------------------------ helper contract
test('helper: pure module imports only the Canvas node type and never touches network/DOM/randomness', () => {
  const helperCode = stripComments(helper)
  assert.equal(/^import\s/.test(helperCode.trim()) ? 1 : 0, 1, 'the single import statement is present')
  assert.ok(helper.includes("import type { CanvasNodeData } from './types'"), 'helper imports only the CanvasNodeData type')
  assert.equal((helper.match(/^import /gm) || []).length, 1, 'exactly one import in the pure helper')
  assert.equal(/\b(fetch|axios|XMLHttpRequest|WebSocket|sendBeacon|EventSource|window|document|localStorage|sessionStorage|navigator)\b/.test(helperCode), false, 'no network or browser APIs in arrange.ts')
  assert.equal(/\b(Date|Math\.random|setTimeout|setInterval)\b/.test(helperCode), false, 'no clock/random/asynchronous state in arrange.ts')
  assert.equal(/workshopApi|billingApi|assetsApi|creativeStateApi|saveCanvasDocuments|\/api\//.test(helperCode), false, 'no API/store imports or endpoints')
  assert.equal(/\.position\.(x|y)\s*=(?!=)/.test(helperCode), false, 'helper never writes node positions')
  assert.equal(/\.(groupId)\s*=(?!=)/.test(helperCode), false, 'helper never writes groupId / parent semantics')
  assert.ok(helperCode.includes('metadata?.groupId'), 'helper reads group membership from metadata.groupId')
  assert.ok(helperCode.includes('CANVAS_ALIGN_MIN_NODES = 2'), 'align threshold is 2')
  assert.ok(helperCode.includes('CANVAS_DISTRIBUTE_MIN_NODES = 3'), 'distribute threshold is 3')
  assert.ok(helperCode.includes("export type CanvasAlignMode = 'left' | 'center-x' | 'right' | 'top' | 'center-y' | 'bottom'"), 'helper exports the six align modes')
  assert.ok(helperCode.includes("export type CanvasDistributeAxis = 'horizontal' | 'vertical'"), 'helper exports the two distribute axes')
  assert.ok(helperCode.includes("export type CanvasArrangeBlockedReason = 'insufficient-space'"), 'helper exports the blocked-reason type')
  assert.ok(helperCode.includes('blockedReason?: CanvasArrangeBlockedReason'), 'blockedReason is optional: ordinary/aligned/below-minimum plans keep their old shape')
  for (const name of ['arrangeableNodeIds', 'alignNodes', 'distributeNodes']) {
    assert.ok(helperCode.includes(`export function ${name}(`), `helper exports ${name}`)
  }
  assert.ok(helperCode.includes('changed: moves.length > 0'), 'helper reports changed=false for empty move plans')
  const distributeBody = extractBetween(helperCode, 'export function distributeNodes(', 'return finishPlan(nodes, units, targets)', 'distributeNodes')
  const tooFewAt = distributeBody.indexOf('units.length < CANVAS_DISTRIBUTE_MIN_NODES')
  const gapAt = distributeBody.indexOf('const gap = (endEdge - startEdge - totalSize) / (ordered.length - 1)')
  const blockedAt = distributeBody.indexOf('if (gap < 0)')
  const cursorAt = distributeBody.indexOf('let cursor = startEdge + sizeOf(first) + gap')
  assert.ok(tooFewAt > 0 && gapAt > tooFewAt, 'below-minimum early return runs before free-space geometry and carries no blocked reason')
  assert.ok(blockedAt > gapAt && cursorAt > blockedAt, 'negative free space is refused before any cursor, target, move or group-follower work')
  const blockedBlock = distributeBody.slice(blockedAt, cursorAt)
  assert.ok(blockedBlock.includes("blockedReason: 'insufficient-space'"), 'negative gap returns an explicit blocked reason')
  assert.ok(blockedBlock.includes('moves: []') && blockedBlock.includes('changed: false'), 'negative gap returns an empty no-op plan')
  assert.ok(blockedBlock.includes('unitIds: units.map((node) => node.id)'), 'blocked plan still reports eligible units for the UI copy')
  assert.equal(blockedBlock.includes('targets.set(') || blockedBlock.includes('addGroupFollowers('), false, 'blocked branch neither moves nodes nor enqueues group children')
  assert.ok(helperTest.includes('arrange.alignNodes') && helperTest.includes('arrange.distributeNodes'), 'pure Node test exercises align and distribute')
  assert.ok(helperTest.includes('distribute QA258-1') && helperTest.includes('distribute QA258-2'), 'both QA258 overlap reproductions are pinned by pure tests')
  assert.ok(helperTest.includes("blockedReason: 'insufficient-space'"), 'pure test asserts the explicit blocked reason')
})

// --------------------------------------------------------- workbench wiring
test('entry: selected toolbar renders the compact 对齐 trigger inside the existing selectedbar', () => {
  const selectedbarStart = source.search(/<div[^>]*class="up-cwork__selectedbar"/)
  const topRightStart = source.search(/<div[^>]*class="up-cwork__top-right"/)
  assert.ok(selectedbarStart > 0 && topRightStart > selectedbarStart, 'selectedbar and top-right exist in order')
  const selectedbar = source.slice(selectedbarStart, topRightStart)
  const triggerMatch = selectedbar.match(/<button\s+ref="arrangeButtonRef"[\s\S]*?<\/button>/)
  assert.ok(triggerMatch, 'selected toolbar contains the ref-ed 对齐 trigger button')
  const trigger = triggerMatch[0]
  assert.ok(trigger.includes('type="button"'), 'trigger is a native button (keyboard reachable)')
  assert.ok(trigger.includes('class="up-btn up-btn--sm up-cwork__arrange-trigger"'), 'trigger is compact, reuses toolbar button style')
  assert.ok(trigger.includes(':disabled="!canAlignSelection"'), 'trigger is disabled when fewer than 2 top-level units are selected')
  assert.ok(trigger.includes(':title="arrangeTriggerTitle"'), 'trigger exposes an explanatory title')
  assert.ok(trigger.includes(':aria-label="arrangeTriggerAriaLabel"'), 'trigger has a dynamic aria-label')
  assert.equal(trigger.includes('aria-haspopup'), false, 'trigger no longer advertises a menu popup while the panel is a labelled role=group disclosure')
  assert.ok(trigger.includes(':aria-expanded="arrangeOpen"'), 'trigger exposes expanded state')
  assert.ok(trigger.includes('aria-controls="canvas-arrange-panel"'), 'trigger is wired to the panel id')
  assert.ok(trigger.includes('@click="toggleArrangePanel"'), 'trigger click toggles the align panel')
  assert.ok(trigger.includes('>对齐 '), 'trigger copy is the compact 对齐 entry')
  assert.ok(selectedbar.includes('<span class="up-cwork__arrangeentry" :title="arrangeTriggerTitle">'), 'the entry is wrapped so the disabled trigger still explains itself via title')
  assert.equal(countOf(source, 'ref="arrangeButtonRef"'), 1, 'exactly one trigger ref')
  assert.ok(trigger.indexOf('ref="arrangeButtonRef"') > 0)
  // The trigger sits after 分组/解组 and before 扩图: visible early in the scrolling toolbar.
  const groupIdx = selectedbar.indexOf('@click="groupSelected"')
  const ungroupIdx = selectedbar.indexOf('@click="ungroupSelected"')
  const expandIdx = selectedbar.indexOf('openSelectedExpand')
  assert.ok(groupIdx > 0 && ungroupIdx > groupIdx, 'existing 分组 / 解组 buttons are preserved')
  assert.ok(selectedbar.indexOf('ref="arrangeButtonRef"') > ungroupIdx, 'align trigger follows 分组/解组')
  assert.ok(expandIdx < 0 || selectedbar.indexOf('ref="arrangeButtonRef"') < expandIdx, 'align trigger comes before image-only tools')
})

test('disabled: availability is derived from top-level selected units (2 align / 3 distribute)', () => {
  assert.ok(source.includes('const arrangeableCount = computed(() => arrangeableNodeIds(doc.value?.nodes || [], selectedIds.value).length)'), 'count comes from the tested pure helper')
  assert.ok(source.includes('const canAlignSelection = computed(() => arrangeableCount.value >= CANVAS_ALIGN_MIN_NODES)'), 'align enables at 2 top-level units')
  assert.ok(source.includes('const canDistributeSelection = computed(() => arrangeableCount.value >= CANVAS_DISTRIBUTE_MIN_NODES)'), 'distribute enables at 3 top-level units')
  const titleBlock = extractBetween(source, 'const arrangeTriggerTitle = computed(() => {', 'const arrangeTriggerAriaLabel', 'trigger title computed')
  assert.ok(titleBlock.includes('至少选中 2 个顶层节点后可对齐'), 'disabled title explains the 2-node minimum')
  assert.ok(titleBlock.includes('再选 1 个顶层节点可等距分布'), '2-node title explains how to unlock distribution')
  assert.ok(titleBlock.includes('分组内的子节点随组移动，不单独参与对齐'), 'title explains group-child exclusion')
  assert.ok(titleBlock.includes('分组随组移动'), 'enabled title explains group following')
  assert.ok(source.includes('const arrangeTriggerAriaLabel = computed(() => `对齐与等距分布，可调整 ${arrangeableCount.value} 个顶层节点`)'), 'aria-label reports the eligible unit count')
  const alignTitle = extractBetween(source, 'function alignActionTitle', 'function distributeActionTitle', 'alignActionTitle')
  assert.ok(alignTitle.includes('至少选中 2 个顶层节点后可对齐'), 'align menu items carry a disabled reason')
  assert.ok(alignTitle.includes('可撤销') && alignTitle.includes('分组随组移动') && alignTitle.includes('组内相对位置不变'), 'enabled align item title explains undo/group semantics')
  const distributeTitle = extractBetween(source, 'function distributeActionTitle', '/** Anchor the popover', 'distributeActionTitle')
  assert.ok(distributeTitle.includes('至少选中 3 个顶层节点后可等距分布'), 'distribute menu items carry a disabled reason')
  assert.ok(distributeTitle.includes('首尾节点保持不动'), 'distribute item title explains pinned extremes')
  assert.ok(distributeTitle.includes('可撤销'), 'distribute item title mentions undo')
})

test('panel: Teleport popover is outside the scrolling toolbar/world and exposes 6 align + 2 distribute actions', () => {
  assert.equal(countOf(source, '<Teleport to="body">'), 1, 'exactly one Teleport wrapper')
  const teleportStart = source.indexOf('<Teleport to="body">')
  const teleportEnd = source.indexOf('</Teleport>', teleportStart)
  assert.ok(teleportEnd > teleportStart, 'Teleport closes')
  const teleportBlock = source.slice(teleportStart, teleportEnd)
  const dockIdx = source.indexOf('class="up-cwork__dock"')
  const dialogIdx = source.indexOf('<AppDialog :open="shortcutsOpen"')
  assert.ok(teleportStart > dockIdx, 'popover is teleported after the canvas stage/dock, not nested inside the world or selectedbar')
  assert.ok(teleportEnd < dialogIdx, 'popover Teleport sits before the dialogs')
  const selectedbarStart = source.search(/<div[^>]*class="up-cwork__selectedbar"/)
  const topRightStart = source.search(/<div[^>]*class="up-cwork__top-right"/)
  const selectedbar = source.slice(selectedbarStart, topRightStart)
  assert.equal(selectedbar.includes('id="canvas-arrange-panel"'), false, 'panel root is not inside the horizontally scrolling selectedbar')
  assert.equal(selectedbar.includes('class="up-cwork__arrange"'), false, 'panel styles are not applied inside the selectedbar')

  const panelRoot = teleportBlock.match(/<div\s+v-if="arrangeOpen"[\s\S]*?>/)
  assert.ok(panelRoot, 'panel root exists with v-if="arrangeOpen"')
  assert.equal(panelRoot[0].includes('aria-haspopup'), false, 'panel does not claim menu/dialog popup semantics')
  for (const attr of [
    'id="canvas-arrange-panel"',
    'ref="arrangePanelRef"',
    'class="up-cwork__arrange"',
    'role="group"',
    'aria-label="对齐与等距分布"',
    ':style="{ left: `${arrangePanelPosition.left}px`, top: `${arrangePanelPosition.top}px` }"',
    '@pointerdown.stop',
    '@keydown="onArrangePanelKeydown"',
    '@focusout="onArrangeFocusOut"',
  ]) {
    assert.ok(panelRoot[0].includes(attr), `panel root has ${attr}`)
  }
  assert.ok(teleportBlock.includes('v-for="option in ALIGN_OPTIONS"'), 'align buttons render from ALIGN_OPTIONS')
  assert.ok(teleportBlock.includes('v-for="option in DISTRIBUTE_OPTIONS"'), 'distribute buttons render from DISTRIBUTE_OPTIONS')
  assert.ok(teleportBlock.includes('class="up-cwork__arrangegrid is-align"') && teleportBlock.includes('role="group" aria-label="对齐方式"'), 'align grid is a labelled group')
  assert.ok(teleportBlock.includes('class="up-cwork__arrangegrid is-distribute"') && teleportBlock.includes('role="group" aria-label="等距分布方式"'), 'distribute grid is a labelled group')

  const alignButton = teleportBlock.match(/<button[^>]*@click="applySelectionAlign\(option\.mode\)"[^>]*>/)
  assert.ok(alignButton, 'align action button exists')
  for (const attr of ['type="button"', 'class="up-cwork__arrangeitem"', ':disabled="!canAlignSelection"', ':title="alignActionTitle(option)"']) {
    assert.ok(alignButton[0].includes(attr), `align button has ${attr}`)
  }
  const distributeButton = teleportBlock.match(/<button[^>]*@click="applySelectionDistribute\(option\.axis\)"[^>]*>/)
  assert.ok(distributeButton, 'distribute action button exists')
  for (const attr of ['type="button"', 'class="up-cwork__arrangeitem"', ':disabled="!canDistributeSelection"', ':title="distributeActionTitle(option)"']) {
    assert.ok(distributeButton[0].includes(attr), `distribute button has ${attr}`)
  }
  assert.ok(countOf(teleportBlock, ':title="alignActionTitle(option)"') === 2, 'align cells and buttons both expose the title (disabled buttons remain explainable)')
  assert.ok(countOf(teleportBlock, ':title="distributeActionTitle(option)"') === 2, 'distribute cells and buttons both expose the title')
  assert.ok(teleportBlock.includes('{{ option.label }}'), 'button labels come from the options constants')
  assert.ok(teleportBlock.includes('分组随组移动') && teleportBlock.includes('组内相对位置、连线与内容不变') && teleportBlock.includes('仅改选中节点坐标，可撤销'), 'panel hint states the group/selection/history contract')
  const alignOptions = extractBetween(source, 'const ALIGN_OPTIONS', 'const DISTRIBUTE_OPTIONS', 'ALIGN_OPTIONS')
  const alignModes = [...alignOptions.matchAll(/\{ mode: '([^']+)'/g)].map((match) => match[1])
  assert.deepEqual(alignModes, ['left', 'center-x', 'right', 'top', 'center-y', 'bottom'], 'six align modes in UI order')
  const alignLabels = [...alignOptions.matchAll(/label: '([^']+)'/g)].map((match) => match[1])
  assert.deepEqual(alignLabels, ['左对齐', '水平居中', '右对齐', '上对齐', '垂直居中', '下对齐'], 'six align labels match the spec')
  const distributeOptions = extractBetween(source, 'const DISTRIBUTE_OPTIONS', 'function alignActionTitle', 'DISTRIBUTE_OPTIONS')
  const distributeAxes = [...distributeOptions.matchAll(/\{ axis: '([^']+)'/g)].map((match) => match[1])
  assert.deepEqual(distributeAxes, ['horizontal', 'vertical'], 'two distribute axes in UI order')
  const distributeLabels = [...distributeOptions.matchAll(/label: '([^']+)'/g)].map((match) => match[1])
  assert.deepEqual(distributeLabels, ['水平等距', '垂直等距'], 'two distribute labels')
})

test('keyboard: native buttons, autofocus, arrow navigation, Escape close, focus return and outside close', () => {
  const toggle = extractBetween(source, 'async function toggleArrangePanel', 'function onArrangePanelKeydown', 'toggleArrangePanel')
  assert.ok(toggle.includes('if (!canAlignSelection.value) return'), 'panel cannot open without 2 top-level units')
  assert.ok(toggle.includes('updateArrangePanelPosition()'), 'panel position is measured before and after mount')
  assert.ok(toggle.includes('await nextTick()'), 'panel waits for render before focusing')
  assert.ok(toggle.includes("querySelector<HTMLButtonElement>('button:not(:disabled)')"), 'only enabled actions are focused')
  assert.ok(toggle.includes('first?.focus()'), 'opening via keyboard moves focus into the enabled actions')
  const panelKeys = extractBetween(source, 'function onArrangePanelKeydown', 'function onCanvasOutsidePointerDown', 'onArrangePanelKeydown')
  for (const key of ['Escape', "'ArrowRight'", "'ArrowDown'", "'ArrowLeft'", "'ArrowUp'", "'Home'", "'End'"]) {
    assert.ok(panelKeys.includes(key), `panel keyboard handler covers ${key}`)
  }
  assert.ok(panelKeys.includes('event.preventDefault()') && panelKeys.includes('event.stopPropagation()'), 'Escape is consumed by the panel')
  assert.ok(panelKeys.includes('closeArrangePanel(true)'), 'Escape closes the panel and requests focus return')
  assert.ok(panelKeys.includes("querySelectorAll<HTMLButtonElement>('button:not(:disabled)')"), 'arrow navigation skips disabled actions')
  assert.ok(panelKeys.includes('buttons[nextIndex]?.focus()'), 'arrow/Home/End move focus between actions')
  const close = extractBetween(source, 'function closeArrangePanel', 'async function toggleArrangePanel', 'closeArrangePanel')
  assert.ok(close.includes('restoreArrangeFocus()'), 'closing can return focus')
  const restore = extractBetween(source, 'function restoreArrangeFocus', 'function closeArrangePanel', 'restoreArrangeFocus')
  assert.ok(restore.includes('nextTick') && restore.includes('trigger.focus()'), 'focus returns to the trigger after the panel unmounts')
  assert.ok(restore.includes('!trigger.disabled'), 'a disabled trigger is never focused')
  const outside = extractBetween(source, 'function onCanvasOutsidePointerDown', 'function onArrangeFocusOut', 'outside pointerdown')
  assert.ok(outside.includes('arrangePanelRef.value?.contains(target)') && outside.includes('arrangeButtonRef.value?.contains(target)'), 'clicks inside panel/trigger keep it open')
  assert.ok(outside.includes('arrangeOpen.value = false'), 'clicks elsewhere close the panel')
  const focusOut = extractBetween(source, 'function onArrangeFocusOut', 'function onCanvasWindowResize', 'focusout handler')
  assert.ok(focusOut.includes('event.relatedTarget') && focusOut.includes('arrangeOpen.value = false'), 'tabbing out closes the panel')
  assert.ok(source.includes('@focusout="onArrangeFocusOut"'), 'panel listens for focusout')
  assert.ok(source.includes('document.addEventListener(\'pointerdown\', onCanvasOutsidePointerDown)'), 'outside pointerdown listener is registered on mount')
  assert.ok(source.includes('document.removeEventListener(\'pointerdown\', onCanvasOutsidePointerDown)'), 'outside pointerdown listener is removed on unmount')
  assert.ok(source.includes('window.addEventListener(\'resize\', onCanvasWindowResize)'), 'resize listener is registered on mount')
  assert.ok(source.includes('window.removeEventListener(\'resize\', onCanvasWindowResize)'), 'resize listener is removed on unmount')
  const onKeyDown = extractBetween(source, 'function onKeyDown', 'const STALE_MATCH_BEFORE_MS', 'onKeyDown')
  const modalGuard = onKeyDown.indexOf("if (shortcutsOpen.value")
  const arrangeEscape = onKeyDown.indexOf('if (arrangeOpen.value && event.key === \'Escape\')')
  assert.ok(arrangeEscape > 0 && arrangeEscape > modalGuard, 'modal guards keep precedence over the panel Escape (existing dialogs stay protected)')
  assert.ok(onKeyDown.slice(arrangeEscape, onKeyDown.indexOf('target?.closest', arrangeEscape)).includes('closeArrangePanel(true)'), 'panel Escape returns without clearing selection')
  assert.ok(onKeyDown.includes("target?.closest('#canvas-arrange-panel')"), 'canvas shortcuts are ignored while focus is inside the panel')
  assert.ok(onKeyDown.indexOf("target?.closest('#canvas-arrange-panel')") > arrangeEscape, 'panel focus guard runs after the panel Escape branch')
  // Existing keyboard shortcuts remain intact.
  for (const key of ["'a'", "'g'", "'z'", "'y'", "'c'", "'v'"]) {
    assert.ok(onKeyDown.includes(`event.key.toLowerCase() === ${key}`), `existing Ctrl shortcut ${key} is preserved`)
  }
  assert.ok(onKeyDown.includes("event.key === 'Delete' || event.key === 'Backspace'"), 'Delete/Backspace handling is preserved')
  assert.ok(onKeyDown.includes('groupSelected()') && onKeyDown.includes('ungroupSelected()'), 'group shortcuts are preserved')
  assert.ok(onKeyDown.includes('if (event.shiftKey) redo(); else undo()'), 'undo shortcut is preserved')
  const loadDoc = extractBetween(source, 'async function loadDoc', 'function onVisibility', 'loadDoc')
  assert.ok(loadDoc.includes('arrangeOpen.value = false'), 'loadDoc closes a stale align panel')
  const unmount = extractBetween(source, 'function onBeforeUnmount', 'onBeforeRouteLeave', 'onBeforeUnmount')
  assert.ok(unmount.includes('arrangeOpen.value = false'), 'unmount closes the panel')
})

test('layout: 390px-safe fixed popover, clamped positioning, mobile touch targets; existing toolbar scroll rules intact', () => {
  const arrangeRule = css.match(/\.up-cwork__arrange \{[^}]*\}/)
  assert.ok(arrangeRule, 'arrange popover style exists')
  for (const decl of ['position: fixed', 'z-index: 40', 'width: min(232px, calc(100vw - 16px))', 'max-width: calc(100vw - 16px)', 'max-height: calc(100vh - 16px)', 'overflow-y: auto', 'box-sizing: border-box']) {
    assert.ok(arrangeRule[0].includes(decl), `popover CSS includes ${decl}`)
  }
  assert.ok(/#canvas-arrange-panel/.test(source) || source.includes('id="canvas-arrange-panel"'), 'panel id is present')
  const selectedbarRule = css.match(/\.up-cwork__selectedbar \{[^}]*\}/)
  assert.ok(selectedbarRule && selectedbarRule[0].includes('overflow-x: auto'), 'selectedbar remains horizontally scrollable instead of widening the page')
  assert.ok(source.includes('.up-cwork__selectedbar { order: 3; flex-basis: 100%; max-width: 100%; }'), 'existing narrow-screen selectedbar wrap rule is preserved')
  const mobile = css.slice(css.indexOf('@media (max-width: 900px)'))
  assert.ok(mobile.includes('.up-cwork__arrange { gap: 8px; padding: 10px; }'), 'mobile popover spacing')
  assert.ok(mobile.includes('.up-cwork__arrangeitem { min-height: 40px; font-size: 12px; }'), 'mobile touch targets are 40px high')
  assert.ok(css.includes('.up-cwork__arrangeitem { width: 100%; min-width: 0;'), 'items shrink to their grid cells (no fixed-width overflow)')
  assert.ok(css.includes('.up-cwork__arrangegrid.is-align { grid-template-columns: repeat(3, minmax(0, 1fr)); }'), 'align grid uses shrinkable columns')
  assert.ok(css.includes('.up-cwork__arrangegrid.is-distribute { grid-template-columns: repeat(2, minmax(0, 1fr)); }'), 'distribute grid uses shrinkable columns')
  assert.ok(css.includes('.up-cwork__arrangeitem:disabled { cursor: not-allowed; opacity: .45; }'), 'disabled style is explicit')
  assert.ok(css.includes('.up-cwork__arrangeitem:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 1px; }'), 'keyboard focus is visible')
  const arrangeCss = css.slice(css.indexOf('.up-cwork__arrange {'), css.indexOf('.up-cwork__zoom {'))
  assert.equal(arrangeCss.includes('font-size: 9px'), false, 'popover copy no longer uses the off-scale 9px size')
  assert.ok(arrangeCss.includes('.up-cwork__arrangehead small { color: hsl(var(--muted-foreground)); font-size: 10px; white-space: nowrap; }'), 'popover head hint uses the 10px type scale')
  assert.ok(arrangeCss.includes('.up-cwork__arrangehint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.45; }'), 'popover footer hint uses the 10px type scale')
  const position = extractBetween(source, 'function updateArrangePanelPosition', 'function restoreArrangeFocus', 'updateArrangePanelPosition')
  assert.ok(position.includes('trigger.getBoundingClientRect()'), 'popover anchors to the trigger rect')
  assert.ok(position.includes('window.innerWidth') && position.includes('window.innerHeight'), 'positioning uses the viewport (390px-safe)')
  assert.ok(position.includes('const panelWidth = Math.min(232, Math.max(120, viewportWidth - 16))'), 'panel width is clamped to the viewport')
  assert.ok(position.includes('const left = Math.min(Math.max(8, rect.right - panelWidth), Math.max(8, viewportWidth - panelWidth - 8))'), 'left is clamped inside the viewport')
  assert.ok(position.includes('if (top + panelHeight > viewportHeight - 8) top = Math.max(8, rect.top - panelHeight - 6)'), 'popover flips above the trigger when there is no room below')
  assert.ok(position.includes('arrangePanelPosition.value = { left: Math.round(left), top: Math.round(top) }'), 'computed position is applied')
  assert.ok(position.includes('arrangePanelRef.value?.offsetHeight || 236'), 'fallback height is used before first measurement')
})

test('history: exactly one existing-style undo snapshot before writes; no history/save for a no-op', () => {
  const commit = stripComments(extractBetween(source, 'function commitArrangePlan', 'function applySelectionAlign', 'commitArrangePlan'))
  assert.equal(countOf(commit, 'remember()'), 1, 'one undo snapshot for the whole batch')
  assert.equal(commit.includes('rememberSnapshot('), false, 'does not push a second snapshot')
  assert.equal(commit.includes('undoStack') || commit.includes('redoStack'), false, 'history internals are only reached through remember()')
  const noMoves = commit.indexOf('if (!moves.length)')
  const remember = commit.indexOf('remember()')
  const firstWrite = commit.indexOf('node.position.x = move.x')
  assert.ok(noMoves > 0 && remember > noMoves, 'no-op path returns before remember()')
  assert.ok(firstWrite > remember, 'snapshot is taken before any position write')
  const noMoveBlock = commit.slice(noMoves, remember)
  assert.ok(noMoveBlock.includes('restoreArrangeFocus()') && noMoveBlock.includes('return'), 'no-op closes/returns without writing')
  assert.ok(noMoveBlock.includes("toastInfo('所选节点已是该排列，未改动画布')"), 'already-arranged no-change reports an informational notice')
  assert.equal(noMoveBlock.includes('toastError('), false, 'already-arranged no-change is never reported as an error')
  const writes = [...commit.matchAll(/([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+)\s*=(?!=)/g)].map((match) => match[1])
  assert.deepEqual(writes, ['node.position.x', 'node.position.y'], 'the commit path writes only node positions')
  for (const forbidden of ['selectedIds.value =', 'selectedEdgeId.value =', 'current.nodes =', 'current.connections', 'metadata', 'parentId', 'groupId', '.type', 'viewport', 'scheduleSave(', 'persist(', 'saveCanvasDocuments', 'doc.value =', 'JSON.stringify', 'structuredClone']) {
    assert.equal(commit.includes(forbidden), false, `commit path leaves ${forbidden} untouched`)
  }
  const alignApply = stripComments(extractBetween(source, 'function applySelectionAlign', 'function applySelectionDistribute', 'applySelectionAlign'))
  assert.ok(alignApply.includes('if (!current || !canAlignSelection.value) return'), 'align action is guarded below the 2-unit minimum')
  assert.ok(alignApply.indexOf('canAlignSelection.value') < alignApply.indexOf('alignNodes('), 'guard runs before geometry')
  assert.ok(alignApply.includes('alignNodes(current.nodes, selectedIds.value, mode)'), 'align action delegates geometry to the pure helper')
  assert.ok(alignApply.includes('commitArrangePlan(plan,') && alignApply.includes('plan.unitIds.length'), 'align action commits through the shared path')
  assert.equal(/current\.nodes\s*=/.test(alignApply) || /\.position\.(x|y)\s*=/.test(alignApply), false, 'align action does not mutate nodes directly')
  const distributeApply = stripComments(extractBetween(source, 'function applySelectionDistribute', 'function groupSelected', 'applySelectionDistribute'))
  assert.ok(distributeApply.includes('if (!current || !canDistributeSelection.value) return'), 'distribute action is guarded below the 3-unit minimum')
  assert.ok(distributeApply.indexOf('canDistributeSelection.value') < distributeApply.indexOf('distributeNodes('), 'guard runs before geometry')
  assert.ok(distributeApply.includes('distributeNodes(current.nodes, selectedIds.value, axis)'), 'distribute action delegates geometry to the pure helper')
  assert.ok(distributeApply.includes('commitArrangePlan(plan,') && distributeApply.includes('首尾保持不动'), 'distribute action commits through the shared path and reports pinned extremes')
  assert.equal(/current\.nodes\s*=/.test(distributeApply) || /\.position\.(x|y)\s*=/.test(distributeApply), false, 'distribute action does not mutate nodes directly')
  // Existing undo/redo snapshot machinery and the deep-watch debounced save remain the single path.
  for (const marker of [
    'function takeSnapshot(): string',
    'undoStack.value.push(snapshot)',
    'if (undoStack.value.length > 50) undoStack.value.shift()',
    'redoStack.value = []',
    'function undo(): void',
    'function redo(): void',
    'applySnapshot(snapshot)',
    'scheduleSave()',
    'watch(doc, () => { if (ready) scheduleSave() }, { deep: true })',
    'saveCanvasDocuments(next)',
    "canvasDocumentsStatus.value === 'conflict'",
    'resolveCanvasConflict(mode)',
  ]) {
  assert.ok(source.includes(marker), `existing history/save/conflict flow retained: ${marker}`)
  }
})

test('blocked overlap: UI explains in Chinese, closes the panel and never writes/history/saves', () => {
  const distributeApply = stripComments(extractBetween(source, 'function applySelectionDistribute', 'function groupSelected', 'applySelectionDistribute'))
  const blockedAt = distributeApply.indexOf("if (plan.blockedReason === 'insufficient-space')")
  const commitAt = distributeApply.indexOf('commitArrangePlan(plan,')
  assert.ok(blockedAt > 0, 'distribute action handles the helper blocked reason')
  assert.ok(commitAt > blockedAt, 'blocked overlap returns before commitArrangePlan')
  const blockedBranch = distributeApply.slice(blockedAt, commitAt)
  assert.ok(blockedBranch.includes("toastError('所选节点在该方向重叠，无法等距分布；请先拉开首尾节点')"), 'blocked overlap gives the clear Chinese message')
  assert.ok(blockedBranch.includes('closeArrangePanel()'), 'blocked overlap closes the panel')
  assert.ok(blockedBranch.includes('restoreArrangeFocus()'), 'blocked overlap returns focus to the trigger')
  assert.ok(blockedBranch.includes('return'), 'blocked overlap returns from the action immediately')
  for (const forbidden of ['remember(', 'rememberSnapshot', 'scheduleSave(', 'persist(', 'saveCanvasDocuments', 'commitArrangePlan(', 'current.nodes =', '.position.', 'selectedIds.value =', 'selectedEdgeId.value =', 'undoStack', 'redoStack', 'JSON.stringify', 'doc.value =', 'toastSuccess(', 'toastInfo(']) {
    assert.equal(blockedBranch.includes(forbidden), false, `blocked overlap branch leaves ${forbidden} untouched`)
  }
  assert.equal(countOf(distributeApply, 'commitArrangePlan(plan,'), 1, 'only the non-blocked branch reaches commitArrangePlan')
  assert.ok(distributeApply.includes('toastError('), 'toastError import is already present for the blocked notice')
  // Existing no-change path (already evenly spaced) stays informational, not an error;
  // the deep watcher is the only save trigger for successful batches.
  assert.ok(source.includes("import { toastError, toastInfo, toastSuccess } from '../toast'"), 'toast helpers remain the local import')
  assert.ok(source.includes('watch(doc, () => { if (ready) scheduleSave() }, { deep: true })'), 'save still happens only through the existing deep watcher after a real change')
})

test('isolation: align path has no API/billing calls and leaves copy/connections/groups/minimap untouched', () => {
  const arrangeUi = stripComments(extractBetween(source, 'const ALIGN_OPTIONS', 'function groupSelected', 'arrange UI section'))
  for (const forbidden of ['fetch(', 'axios', 'XMLHttpRequest', 'WebSocket', 'sendBeacon', 'EventSource', 'workshopApi', 'billingApi', 'assetsApi', 'creativeStateApi', 'saveCanvasDocuments', 'persist(', '/api/', 'wallet', '扣费', '计费', '余额', 'generate', 'upload']) {
    assert.equal(arrangeUi.includes(forbidden), false, `align UI path contains no ${forbidden}`)
  }
  assert.ok(arrangeUi.includes('window.innerWidth') && arrangeUi.includes('document.activeElement'), 'only local viewport/focus DOM reads are used for the popover')
  assert.ok(arrangeUi.includes('closeArrangePanel()'), 'commit closes the popover without changing selection')
  // The existing group drag carries members; grouping semantics are unchanged.
  const dragHead = extractBetween(source, 'function onNodeHeadPointerDown', 'function startResize', 'onNodeHeadPointerDown')
  assert.ok(dragHead.includes('memberOrigins') && dragHead.includes('item.metadata.groupId === node.id'), 'group drag still collects and moves member nodes')
  const onMove = extractBetween(source, 'function onPointerMove', 'function onPointerEnd', 'onPointerMove')
  assert.ok(onMove.includes('dragState.memberOrigins') && onMove.includes('member.position.x = origin.x + dx') && onMove.includes('member.position.y = origin.y + dy'), 'group drag still offsets members by the same dx/dy')
  const groupFn = extractBetween(source, 'function groupSelected', 'function ungroupSelected', 'groupSelected')
  assert.ok(groupFn.includes('node.metadata.groupId = group.id') && groupFn.includes('current.nodes.unshift(group)'), 'group creation semantics unchanged')
  const ungroupFn = extractBetween(source, 'function ungroupSelected', 'function deleteSelection', 'ungroupSelected')
  assert.ok(ungroupFn.includes('delete node.metadata.groupId') && ungroupFn.includes('released'), 'ungroup semantics unchanged')
  for (const marker of [
    "import { fitNodesViewport, screenToWorld, wheelZoomScale, zoomViewportAt } from '../canvas/viewport'",
    "import { minimapBoxPixels, minimapNodeBox, minimapViewportBox, minimapWorldPoint } from '../canvas/minimap'",
    'function finishConnection(event: PointerEvent): void',
    'function selectNode(node: CanvasNodeData, event?: Event): void',
    'function copySelected(): void',
    'function copySingleNode(node: CanvasNodeData): void',
    'function pasteCopied(): void',
    'function startConnection(event: PointerEvent, node: CanvasNodeData): void',
    'class="up-cwork__minimap"',
    'class="up-cwork__edges"',
  ]) {
    assert.ok(source.includes(marker), `existing canvas feature retained: ${marker}`)
  }
  // The legacy one-click tidy action is a different view and is not touched or imported here.
  assert.ok(studio.includes('function arrangeLayout(): void'), 'legacy 整理布局 handler still exists in WorkshopStudioView')
  assert.ok(studio.includes('按当前顺序整理为 3 列网格（可撤销）'), 'legacy 整理布局 button/title still present')
  assert.ok(studio.includes('toastSuccess(`已整理 ${ordered.length} 个节点布局（可撤销）`)'), 'legacy 整理布局 feedback/behavior intact')
  assert.ok(studio.includes('(index % 3) * 386') && studio.includes('Math.floor(index / 3) * 384'), 'legacy 3-column grid math intact')
  assert.equal(source.includes('arrangeLayout'), false, 'Canvas align feature does not reuse or alter the legacy tidy action')
})

console.log(`\nCanvas align SFC contract: ${passed} checks passed`)
