<template>
  <AppDialog :open="open" title="前后对比" eyebrow="CANVAS · BEFORE / AFTER" width="760px" @close="emit('close')">
    <div class="up-cworkcompare">
      <template v-if="selection && selection.available">
        <div class="up-cworkcompare__headline">
          <p id="canvas-compare-hint" class="up-cworkcompare__hint">
            按住查看原图，松开看生成后：按住图片、按钮，或用键盘 <kbd>空格</kbd> / <kbd>回车</kbd> 按住。
          </p>
        </div>

        <div
          ref="stageRef"
          class="up-cworkcompare__stage"
          :class="{ 'is-split': splitMode, 'is-holding': holding }"
          role="group"
          tabindex="0"
          aria-label="前后对比画面：按住空格或回车查看原图，松开回到生成后"
          aria-describedby="canvas-compare-hint"
          @pointerdown="onStagePointerDown"
          @pointerup="onPointerRelease"
          @pointercancel="onPointerRelease"
          @pointerleave="onPointerRelease"
          @pointermove="onHoldPointerMove"
          @lostpointercapture="onPointerRelease"
          @keydown="onHoldKeyDown"
          @keyup="onHoldKeyUp"
          @blur="releaseKeyboardHold"
          @contextmenu.prevent
        >
          <img
            class="up-cworkcompare__img up-cworkcompare__img--after"
            data-compare-role="after"
            :src="selection.after.url"
            alt="生成后图片"
            draggable="false"
            @error="afterFailed = true"
            @load="afterFailed = false"
          />
          <img
            class="up-cworkcompare__img up-cworkcompare__img--before"
            data-compare-role="before"
            :src="selection.before.url"
            alt="原图"
            draggable="false"
            :style="beforeClipStyle"
            @error="beforeFailed = true"
            @load="beforeFailed = false"
          />
          <span class="up-cworkcompare__badge" aria-hidden="true">{{ stageBadge }}</span>
          <span
            v-if="splitMode && !holding"
            class="up-cworkcompare__divider"
            :style="{ left: `${splitPercent}%` }"
            aria-hidden="true"
          ><i /></span>
          <input
            v-if="splitMode"
            class="up-cworkcompare__split"
            type="range"
            min="0"
            max="100"
            step="1"
            :value="splitPercent"
            aria-label="分割线位置：左侧原图，右侧生成后"
            :aria-valuetext="splitAriaValueText"
            @input="onSplitInput"
            @pointerdown.stop
            @keydown.stop
            @keyup.stop
          />
        </div>

        <p v-if="beforeFailed || afterFailed" class="up-cworkcompare__error" role="alert">
          有对比图片加载失败，请确认图片仍可访问后再试。
        </p>

        <div class="up-cworkcompare__controls">
          <button
            ref="holdButtonRef"
            type="button"
            class="up-btn up-btn--primary up-cworkcompare__hold"
            draggable="false"
            data-autofocus
            :aria-label="holdButtonLabel"
            aria-describedby="canvas-compare-hint"
            @pointerdown.stop="onHoldPointerDown"
            @pointerup="onPointerRelease"
            @pointercancel="onPointerRelease"
            @pointerleave="onPointerRelease"
            @pointermove="onHoldPointerMove"
            @lostpointercapture="onPointerRelease"
            @keydown="onHoldKeyDown"
            @keyup="onHoldKeyUp"
            @blur="releaseKeyboardHold"
            @click.prevent
          >按住查看原图</button>
          <label class="up-cworkcompare__toggle">
            <input v-model="splitMode" type="checkbox" />
            <span>分割线对比</span>
          </label>
          <span class="up-cworkcompare__state" role="status" aria-live="polite">{{ holding ? '当前：原图（松开立即回到生成后）' : '当前：生成后' }}</span>
        </div>

        <div class="up-cworkcompare__meta">
          <div class="up-cworkcompare__role" data-compare-before-meta>
            <span class="up-cworkcompare__tag">原图</span>
            <strong>第 {{ selection.before.index + 1 }} / {{ selection.imageCount }} 张 · 最早一张</strong>
            <small class="up-cworkcompare__url" :title="selection.before.url">{{ selection.before.url }}</small>
          </div>
          <div class="up-cworkcompare__role" data-compare-after-meta>
            <span class="up-cworkcompare__tag is-after">生成后</span>
            <strong>第 {{ selection.after.index + 1 }} / {{ selection.imageCount }} 张 · {{ compareAfterSourceLabel(selection.afterSource) }}</strong>
            <small class="up-cworkcompare__url" :title="selection.after.url">{{ selection.after.url }}</small>
          </div>
        </div>

        <p v-if="splitMode" class="up-cworkcompare__splitrow">
          分割线 <strong>{{ splitPercent }}%</strong>：左侧原图，右侧生成后；拖动画面底部的滑块，或聚焦滑块后用方向键调整。
        </p>

        <p class="up-cworkcompare__foot">
          只读对比：只读取当前节点已有的图片记录，不修改节点或画布、不保存、不请求生成接口、不扣费。
        </p>
      </template>

      <template v-else>
        <div class="up-cworkcompare__empty" role="status">
          <strong>暂无可对比内容</strong>
          <p>{{ selection?.message || '当前节点没有可对比的图片' }}</p>
        </div>
        <p class="up-cworkcompare__foot">
          需要同一图片节点里至少有两张地址不同的图片（旧图 → 生成/编辑结果）。对比只读取已有记录，不修改节点、不保存、不请求生成接口、不扣费。
        </p>
      </template>
    </div>
    <template #footer>
      <button type="button" class="up-btn" @click="emit('close')">关闭</button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AppDialog from '../AppDialog.vue'
import {
  clampCompareSplit,
  compareAfterSourceLabel,
  compareSplitClipPath,
  selectCanvasCompare,
} from '../../canvas/compareImages'
import type { CanvasCompareSelection } from '../../canvas/compareImages'
import type { CanvasNodeData } from '../../canvas/types'

const props = defineProps<{
  open: boolean
  node: CanvasNodeData | null
}>()

const emit = defineEmits<{ (event: 'close'): void }>()

const stageRef = ref<HTMLDivElement | null>(null)
const holdButtonRef = ref<HTMLButtonElement | null>(null)
/** Frozen when the dialog opens, so background canvas edits cannot move it. */
const selection = ref<CanvasCompareSelection | null>(null)
const splitMode = ref(false)
const splitPercent = ref(50)
const beforeFailed = ref(false)
const afterFailed = ref(false)
const pointerHolding = ref(false)
const keyHolding = ref(false)
const holding = computed(() => pointerHolding.value || keyHolding.value)

// Plain Map pointer id -> the element that started the hold. It only tracks
// active pointers (never renders) so captured moves can be bounds-checked.
const activePointers = new Map<number, HTMLElement | null>()
let globalListenersAttached = false

function compareUrl(url: string): string {
  try {
    return new URL(url, window.location.origin).href
  } catch {
    return url
  }
}

const beforeClipStyle = computed<Record<string, string> | undefined>(() => {
  if (!splitMode.value || holding.value) return undefined
  return { clipPath: compareSplitClipPath(splitPercent.value) }
})
const splitAriaValueText = computed(() => `分割线 ${splitPercent.value}%：左侧原图，右侧生成后`)
const stageBadge = computed(() => {
  if (holding.value) return '原图'
  if (splitMode.value) return '左：原图 · 右：生成后'
  return '生成后'
})
const holdButtonLabel = computed(() => (holding.value ? '当前查看原图，松开回到生成后' : '按住查看原图，松开看生成后'))

function releaseCapture(element: HTMLElement | null, pointerId: number): void {
  if (!element) return
  try {
    if (element.hasPointerCapture(pointerId)) element.releasePointerCapture(pointerId)
  } catch {
    // Capture may already have been released by the browser.
  }
}

function releasePointer(pointerId: number): void {
  if (!activePointers.has(pointerId)) return
  activePointers.delete(pointerId)
  releaseCapture(stageRef.value, pointerId)
  releaseCapture(holdButtonRef.value, pointerId)
  pointerHolding.value = activePointers.size > 0
}

function releaseKeyboardHold(): void {
  keyHolding.value = false
}

function releaseAllHolds(): void {
  for (const pointerId of Array.from(activePointers.keys())) {
    releaseCapture(stageRef.value, pointerId)
    releaseCapture(holdButtonRef.value, pointerId)
  }
  activePointers.clear()
  pointerHolding.value = false
  keyHolding.value = false
}

function beginPointerHold(event: PointerEvent, element: HTMLElement | null): void {
  if (!props.open || !selection.value?.available) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  activePointers.set(event.pointerId, element)
  pointerHolding.value = true
  if (!element) return
  try {
    element.setPointerCapture(event.pointerId)
  } catch {
    // The pointer may already be gone; the window pointerup/cancel guard and
    // pointerleave still release the hold state.
  }
}

function onStagePointerDown(event: PointerEvent): void {
  const target = event.target as HTMLElement | null
  // The split slider handles its own drag; everything else on the picture
  // (pointer, pen or touch) is press-and-hold.
  if (target?.closest?.('input, button, label')) return
  beginPointerHold(event, stageRef.value)
}

function onHoldPointerDown(event: PointerEvent): void {
  beginPointerHold(event, holdButtonRef.value)
}

function onPointerRelease(event: PointerEvent): void {
  releasePointer(event.pointerId)
}

/**
 * Pointer capture (and touch's implicit capture) keeps delivering events to
 * the hold target, which can suppress pointerleave while leaving its bounds.
 * Releasing as soon as a captured pointer is outside the target keeps the
 * "pointerleave returns to after immediately" promise for mouse, pen and touch.
 */
function onHoldPointerMove(event: PointerEvent): void {
  if (!activePointers.has(event.pointerId)) return
  const element = activePointers.get(event.pointerId)
  if (!element) return
  const rect = element.getBoundingClientRect()
  if (
    event.clientX < rect.left
    || event.clientX > rect.right
    || event.clientY < rect.top
    || event.clientY > rect.bottom
  ) {
    releasePointer(event.pointerId)
  }
}

function isHoldKey(event: KeyboardEvent): boolean {
  return event.key === ' ' || event.key === 'Spacebar' || event.key === 'Enter'
}

function holdKeyTargetIsEditable(event: KeyboardEvent): boolean {
  const target = event.target as HTMLElement | null
  return !!target?.closest?.('input, textarea, select, [contenteditable="true"]')
}

function onHoldKeyDown(event: KeyboardEvent): void {
  if (!props.open || !selection.value?.available) return
  if (event.ctrlKey || event.metaKey || event.altKey) return
  if (!isHoldKey(event) || holdKeyTargetIsEditable(event)) return
  // Stop Space from scrolling the modal and Enter from firing a synthetic click.
  event.preventDefault()
  if (event.repeat) return
  keyHolding.value = true
}

function onHoldKeyUp(event: KeyboardEvent): void {
  if (!isHoldKey(event) || holdKeyTargetIsEditable(event)) return
  event.preventDefault()
  releaseKeyboardHold()
}

function onSplitInput(event: Event): void {
  const target = event.target as HTMLInputElement | null
  splitPercent.value = clampCompareSplit(target?.value)
}

function onWindowPointerEnd(event: PointerEvent): void {
  if (activePointers.has(event.pointerId)) releasePointer(event.pointerId)
}

function onWindowBlur(): void {
  releaseAllHolds()
}

function attachGlobalRelease(): void {
  if (globalListenersAttached || typeof window === 'undefined') return
  globalListenersAttached = true
  window.addEventListener('pointerup', onWindowPointerEnd)
  window.addEventListener('pointercancel', onWindowPointerEnd)
  window.addEventListener('blur', onWindowBlur)
}

function detachGlobalRelease(): void {
  if (!globalListenersAttached || typeof window === 'undefined') return
  globalListenersAttached = false
  window.removeEventListener('pointerup', onWindowPointerEnd)
  window.removeEventListener('pointercancel', onWindowPointerEnd)
  window.removeEventListener('blur', onWindowBlur)
}

watch(
  () => props.open,
  (open) => {
    releaseAllHolds()
    if (open) {
      // Snapshot once per open: a background generation/undo that mutates the
      // node while the dialog is open cannot swap the before/after mid-hold.
      selection.value = selectCanvasCompare(props.node, compareUrl)
      splitMode.value = false
      splitPercent.value = 50
      beforeFailed.value = false
      afterFailed.value = false
      attachGlobalRelease()
    } else {
      selection.value = null
      detachGlobalRelease()
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  releaseAllHolds()
  detachGlobalRelease()
})
</script>

<style scoped>
.up-cworkcompare { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.up-cworkcompare__headline { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; min-width: 0; }
.up-cworkcompare__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.up-cworkcompare__hint kbd { display: inline-block; min-width: 18px; padding: 0 4px; border: 1px solid hsl(var(--border)); border-radius: 4px; background: hsl(var(--muted) / .5); color: hsl(var(--foreground)); font: inherit; font-size: 11px; line-height: 1.5; text-align: center; }
.up-cworkcompare__stage { position: relative; display: block; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .35); line-height: 0; cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.up-cworkcompare__stage:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-cworkcompare__stage.is-holding { cursor: grabbing; }
.up-cworkcompare__img { display: block; width: 100%; height: auto; max-height: min(64vh, 620px); object-fit: contain; pointer-events: none; }
.up-cworkcompare__img--after { position: relative; }
.up-cworkcompare__stage.is-holding .up-cworkcompare__img--after { visibility: hidden; }
.up-cworkcompare__img--before { position: absolute; inset: 0; width: 100%; height: 100%; visibility: hidden; opacity: 0; }
.up-cworkcompare__stage.is-split .up-cworkcompare__img--before,
.up-cworkcompare__stage.is-holding .up-cworkcompare__img--before { visibility: visible; opacity: 1; }
.up-cworkcompare__badge { position: absolute; top: 10px; left: 10px; padding: 2px 8px; border-radius: 99px; background: hsl(0 0% 0% / .62); color: hsl(0 0% 100%); font-size: 11px; line-height: 1.6; letter-spacing: .02em; pointer-events: none; }
.up-cworkcompare__divider { position: absolute; top: 0; bottom: 0; width: 2px; margin-left: -1px; background: hsl(0 0% 100%); box-shadow: 0 0 0 1px hsl(0 0% 0% / .35); pointer-events: none; }
.up-cworkcompare__divider i { position: absolute; top: 50%; left: 50%; width: 28px; height: 28px; margin: -14px 0 0 -14px; border: 2px solid hsl(0 0% 100%); border-radius: 99px; background: hsl(0 0% 0% / .5); box-shadow: 0 0 0 1px hsl(0 0% 0% / .35); }
.up-cworkcompare__split { position: absolute; left: 12px; bottom: 10px; width: calc(100% - 24px); height: 28px; margin: 0; cursor: ew-resize; accent-color: hsl(var(--primary)); }
.up-cworkcompare__error { margin: 0; padding: 8px 10px; border: 1px solid hsl(var(--destructive) / .35); border-radius: 8px; color: hsl(var(--destructive)); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.up-cworkcompare__controls { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; min-width: 0; }
.up-cworkcompare__hold { touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.up-cworkcompare__toggle { display: inline-flex; align-items: center; gap: 6px; color: hsl(var(--foreground)); font-size: 12px; line-height: 1.6; cursor: pointer; }
.up-cworkcompare__toggle input { width: 15px; height: 15px; margin: 0; accent-color: hsl(var(--primary)); cursor: pointer; }
.up-cworkcompare__state { margin-left: auto; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; font-variant-numeric: tabular-nums; }
.up-cworkcompare__meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.up-cworkcompare__role { display: flex; flex-direction: column; gap: 3px; min-width: 0; padding: 9px 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .22); }
.up-cworkcompare__role strong { font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.up-cworkcompare__tag { align-self: flex-start; padding: 1px 6px; border-radius: 99px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.6; }
.up-cworkcompare__tag.is-after { background: hsl(var(--primary) / .12); color: hsl(var(--primary)); }
.up-cworkcompare__url { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: hsl(var(--muted-foreground)); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10px; line-height: 1.6; }
.up-cworkcompare__splitrow { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; overflow-wrap: anywhere; }
.up-cworkcompare__splitrow strong { color: hsl(var(--foreground)); font-variant-numeric: tabular-nums; }
.up-cworkcompare__foot { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.65; overflow-wrap: anywhere; }
.up-cworkcompare__empty { display: flex; flex-direction: column; gap: 4px; padding: 16px; border: 1px dashed hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .22); }
.up-cworkcompare__empty strong { font-size: 13px; line-height: 1.5; }
.up-cworkcompare__empty p { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .up-cworkcompare__meta { grid-template-columns: 1fr; }
  .up-cworkcompare__img { max-height: 48vh; }
  .up-cworkcompare__state { width: 100%; margin-left: 0; }
  .up-cworkcompare__hold { flex: 1 1 auto; }
  .up-cworkcompare__controls { gap: 8px; }
}
</style>
