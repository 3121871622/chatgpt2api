<template>
  <AppDialog
    :open="true"
    title="裁剪图片"
    eyebrow="CANVAS · LOCAL CROP"
    width="940px"
    :closable="!applying"
    @close="requestClose"
  >
    <div class="up-canvascrop">
      <p class="up-field__hint">
        在图上拖拽框选区域，拖动选区可移动，拖四角可缩放。只有点「{{ applyLabel }}」后才会把裁剪结果上传为本站图片并写入当前节点，不调用模型、不扣费。
      </p>
      <div class="up-canvascrop__layout">
        <div class="up-canvascrop__view">
          <div v-if="!imageReady" class="up-canvascrop__state">
            <template v-if="error"><UiIcon name="alert" :size="16" /> 图片读取失败</template>
            <template v-else><UiIcon name="loader" :size="16" /> 正在读取图片…</template>
          </div>
          <div v-show="imageReady" class="up-canvascrop__stage">
            <img
              ref="imageRef"
              :src="source"
              alt="待裁剪图片"
              draggable="false"
              crossorigin="anonymous"
              @load="onImageLoad"
              @error="onImageError"
            />
            <div
              v-if="imageReady"
              ref="overlayRef"
              class="up-canvascrop__overlay"
              @pointerdown="onOverlayPointerDown"
              @pointermove="onOverlayPointerMove"
              @pointerup="onOverlayPointerUp"
              @pointercancel="onOverlayPointerUp"
            >
              <div
                class="up-canvascrop__selection"
                :style="selectionStyle"
                data-crop-selection
                tabindex="0"
                role="group"
                :aria-label="`裁剪选区 ${pixelRect.width} × ${pixelRect.height} 像素；方向键移动，Alt 加方向键缩放`"
                @keydown="onSelectionKeydown"
              >
                <span
                  v-for="handle in CROP_HANDLES"
                  :key="handle"
                  class="up-canvascrop__handle"
                  :class="`is-${handle}`"
                  :data-crop-handle="handle"
                  aria-hidden="true"
                />
              </div>
            </div>
          </div>
        </div>
        <aside class="up-canvascrop__side">
          <div class="up-canvascrop__dims">
            <strong>原图 {{ naturalWidth }} × {{ naturalHeight }} px</strong>
            <small>选区 {{ pixelRect.width }} × {{ pixelRect.height }} px</small>
          </div>
          <div class="up-canvascrop__fields">
            <label>
              起点 X
              <input
                :value="pixelRect.x"
                type="number"
                inputmode="numeric"
                min="0"
                :max="Math.max(0, naturalWidth - 1)"
                :disabled="applying || !imageReady"
                aria-label="裁剪起点 X（像素）"
                @change="onPixelFieldChange('x', $event)"
              />
            </label>
            <label>
              起点 Y
              <input
                :value="pixelRect.y"
                type="number"
                inputmode="numeric"
                min="0"
                :max="Math.max(0, naturalHeight - 1)"
                :disabled="applying || !imageReady"
                aria-label="裁剪起点 Y（像素）"
                @change="onPixelFieldChange('y', $event)"
              />
            </label>
            <label>
              宽度
              <input
                :value="pixelRect.width"
                type="number"
                inputmode="numeric"
                min="1"
                :max="naturalWidth || 1"
                :disabled="applying || !imageReady"
                aria-label="裁剪宽度（像素）"
                @change="onPixelFieldChange('width', $event)"
              />
            </label>
            <label>
              高度
              <input
                :value="pixelRect.height"
                type="number"
                inputmode="numeric"
                min="1"
                :max="naturalHeight || 1"
                :disabled="applying || !imageReady"
                aria-label="裁剪高度（像素）"
                @change="onPixelFieldChange('height', $event)"
              />
            </label>
          </div>
          <div class="up-canvascrop__buttons">
            <button type="button" class="up-btn up-btn--sm" :disabled="applying || !imageReady" @click="resetSelection">重置选区</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="applying || !imageReady" @click="selectAll">全选</button>
          </div>
          <p class="up-field__hint">也可以按 Tab 聚焦选区后用方向键移动（按住 Shift 加速），Alt + 方向键从右下角缩放。</p>
          <div v-if="error" class="up-alert up-alert--warning" role="alert">
            <UiIcon name="alert" :size="15" />
            <div class="up-alert__body">{{ error }}</div>
          </div>
        </aside>
      </div>
    </div>
    <template #footer>
      <button type="button" class="up-btn" :disabled="applying" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="applying || !canApply" @click="apply">
        {{ applying ? '正在上传…' : applyLabel }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { errorMessage, workshopApi } from '../../api'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import {
  MIN_CROP_PIXELS,
  cropSelectionFromDrag,
  cropSelectionToPixels,
  createDefaultCropSelection,
  isUsableCropRect,
  moveCropSelection,
  pixelRectToCropSelection,
  resizeCropSelection,
} from '../../canvas/imageTools'
import type { CropHandle, CropPixelRect, CropSelection } from '../../canvas/imageTools'

const props = withDefaults(defineProps<{ source: string; applyLabel?: string }>(), {
  applyLabel: '应用到当前节点',
})
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: { url: string; width: number; height: number; sourceUrl: string; rect: CropPixelRect }): void
}>()

const CROP_HANDLES: CropHandle[] = ['nw', 'ne', 'sw', 'se']

const imageRef = ref<HTMLImageElement | null>(null)
const overlayRef = ref<HTMLDivElement | null>(null)
const naturalWidth = ref(0)
const naturalHeight = ref(0)
const imageReady = ref(false)
const selection = ref<CropSelection>(createDefaultCropSelection())
const applying = ref(false)
const error = ref('')

interface DragState {
  pointerId: number
  mode: 'create' | 'move' | 'resize'
  handle: CropHandle
  startX: number
  startY: number
  origin: CropSelection
  previous: CropSelection
}
const dragState = ref<DragState | null>(null)

const pixelRect = computed<CropPixelRect>(() => cropSelectionToPixels(selection.value, naturalWidth.value, naturalHeight.value))
const minWidthRatio = computed(() => naturalWidth.value > 0 ? Math.min(1, MIN_CROP_PIXELS / naturalWidth.value) : 0)
const minHeightRatio = computed(() => naturalHeight.value > 0 ? Math.min(1, MIN_CROP_PIXELS / naturalHeight.value) : 0)
const canApply = computed(() => imageReady.value && !applying.value && isUsableCropRect(pixelRect.value))
const selectionStyle = computed(() => ({
  left: `${selection.value.x * 100}%`,
  top: `${selection.value.y * 100}%`,
  width: `${selection.value.width * 100}%`,
  height: `${selection.value.height * 100}%`,
}))

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value))
}

function pointFraction(event: PointerEvent): { x: number; y: number } {
  const rect = overlayRef.value?.getBoundingClientRect()
  if (!rect || rect.width <= 0 || rect.height <= 0) return { x: 0, y: 0 }
  return {
    x: clamp01((event.clientX - rect.left) / rect.width),
    y: clamp01((event.clientY - rect.top) / rect.height),
  }
}

function onImageLoad(event: Event): void {
  const image = event.target as HTMLImageElement
  naturalWidth.value = image.naturalWidth || 0
  naturalHeight.value = image.naturalHeight || 0
  if (!(naturalWidth.value > 0 && naturalHeight.value > 0)) {
    error.value = '无法读取图片尺寸，请换一张图片再试'
    imageReady.value = false
    return
  }
  selection.value = createDefaultCropSelection()
  imageReady.value = true
  error.value = ''
}

function onImageError(): void {
  imageReady.value = false
  error.value = '图片加载失败；如果图片来自其他网站，可能受跨域限制，请先保存到本站后再裁剪'
}

function onOverlayPointerDown(event: PointerEvent): void {
  if (applying.value || !imageReady.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const target = event.target as HTMLElement | null
  const handleEl = target?.closest<HTMLElement>('[data-crop-handle]')
  const inSelection = !!target?.closest('[data-crop-selection]')
  const point = pointFraction(event)
  dragState.value = {
    pointerId: event.pointerId,
    mode: handleEl ? 'resize' : inSelection ? 'move' : 'create',
    handle: (handleEl?.dataset.cropHandle as CropHandle) || 'se',
    startX: point.x,
    startY: point.y,
    origin: { ...selection.value },
    previous: { ...selection.value },
  }
  try { overlayRef.value?.setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
  event.preventDefault()
}

function onOverlayPointerMove(event: PointerEvent): void {
  const drag = dragState.value
  if (!drag || drag.pointerId !== event.pointerId) return
  const point = pointFraction(event)
  const dx = point.x - drag.startX
  const dy = point.y - drag.startY
  if (drag.mode === 'create') {
    selection.value = cropSelectionFromDrag({ x: drag.startX, y: drag.startY }, point)
  } else if (drag.mode === 'move') {
    selection.value = moveCropSelection(drag.origin, dx, dy)
  } else {
    selection.value = resizeCropSelection(drag.origin, drag.handle, dx, dy, minWidthRatio.value, minHeightRatio.value)
  }
  event.preventDefault()
}

function onOverlayPointerUp(event: PointerEvent): void {
  const drag = dragState.value
  if (!drag || drag.pointerId !== event.pointerId) return
  dragState.value = null
  try { overlayRef.value?.releasePointerCapture(event.pointerId) } catch { /* already released */ }
  // A click/tiny drag must not leave an unusable selection behind.
  if (drag.mode === 'create' && !isUsableCropRect(pixelRect.value)) selection.value = drag.previous
}

function onSelectionKeydown(event: KeyboardEvent): void {
  if (applying.value) return
  const step = event.shiftKey ? 0.05 : 0.01
  let dx = 0
  let dy = 0
  if (event.key === 'ArrowLeft') dx = -step
  else if (event.key === 'ArrowRight') dx = step
  else if (event.key === 'ArrowUp') dy = -step
  else if (event.key === 'ArrowDown') dy = step
  else return
  event.preventDefault()
  if (event.altKey) {
    selection.value = resizeCropSelection(selection.value, 'se', dx, dy, minWidthRatio.value, minHeightRatio.value)
  } else {
    selection.value = moveCropSelection(selection.value, dx, dy)
  }
}

function resetSelection(): void {
  selection.value = createDefaultCropSelection()
}

function selectAll(): void {
  selection.value = { x: 0, y: 0, width: 1, height: 1 }
}

function onPixelFieldChange(field: 'x' | 'y' | 'width' | 'height', event: Event): void {
  const input = event.target as HTMLInputElement
  const width = naturalWidth.value
  const height = naturalHeight.value
  if (!(width > 0 && height > 0)) return
  const value = Math.round(Number(input.value))
  if (!Number.isFinite(value)) {
    void nextTick(() => { input.value = String(pixelRect.value[field]) })
    return
  }
  const rect: CropPixelRect = { ...pixelRect.value }
  rect[field] = value
  rect.x = Math.min(Math.max(rect.x, 0), width - 1)
  rect.y = Math.min(Math.max(rect.y, 0), height - 1)
  rect.width = Math.min(Math.max(rect.width, 1), width - rect.x)
  rect.height = Math.min(Math.max(rect.height, 1), height - rect.y)
  selection.value = pixelRectToCropSelection(rect, width, height)
  void nextTick(() => { input.value = String(pixelRect.value[field]) })
}

function requestClose(): void {
  if (!applying.value) emit('close')
}

async function apply(): Promise<void> {
  if (applying.value) return
  const image = imageRef.value
  const rect = { ...pixelRect.value }
  if (!image || !imageReady.value || !isUsableCropRect(rect)) {
    error.value = '请先框选有效的裁剪区域（宽高至少 8 像素）'
    return
  }
  applying.value = true
  error.value = ''
  try {
    const canvas = document.createElement('canvas')
    canvas.width = rect.width
    canvas.height = rect.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('当前浏览器不支持 Canvas 2D')
    try {
      ctx.drawImage(image, rect.x, rect.y, rect.width, rect.height, 0, 0, rect.width, rect.height)
      // Reading a pixel forces the taint check before toBlob so the user gets a clear message.
      ctx.getImageData(0, 0, 1, 1)
    } catch (err) {
      if (err instanceof DOMException && err.name === 'SecurityError') {
        throw new Error('图片受跨域限制，无法在本地裁剪；请先把图片保存或上传到本站后再试')
      }
      throw err
    }
    let blob: Blob | null = null
    try {
      blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    } catch (err) {
      if (err instanceof DOMException && err.name === 'SecurityError') {
        throw new Error('图片受跨域限制，无法在本地裁剪；请先把图片保存或上传到本站后再试')
      }
      throw err
    }
    if (!blob) throw new Error('裁剪结果导出失败，请重试')
    if (blob.size > 50 * 1024 * 1024) throw new Error('裁剪结果超过 50MB，请缩小选区后再试')
    const form = new FormData()
    form.append('image', new File([blob], 'canvas-crop.png', { type: 'image/png' }))
    const uploaded = await workshopApi.uploadImage(form)
    if (!uploaded?.url) throw new Error('裁剪结果上传后没有返回图片地址')
    emit('apply', {
      url: uploaded.url,
      width: Number(uploaded.width) || rect.width,
      height: Number(uploaded.height) || rect.height,
      sourceUrl: props.source,
      rect,
    })
  } catch (err) {
    error.value = errorMessage(err, '裁剪失败，请稍后重试')
  } finally {
    applying.value = false
  }
}
</script>

<style scoped>
.up-canvascrop { display: flex; flex-direction: column; gap: 10px; }
.up-canvascrop__layout { display: grid; grid-template-columns: minmax(0, 1fr) 190px; gap: 12px; align-items: start; }
.up-canvascrop__view { min-width: 0; }
.up-canvascrop__state { display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 220px; border: 1px dashed hsl(var(--border)); border-radius: 10px; color: hsl(var(--muted-foreground)); font-size: 12px; text-align: center; }
.up-canvascrop__stage { position: relative; display: inline-block; max-width: 100%; overflow: hidden; border-radius: 8px; background: hsl(var(--muted) / .35); line-height: 0; }
.up-canvascrop__stage img { display: block; width: auto; height: auto; max-width: 100%; max-height: 52vh; user-select: none; -webkit-user-drag: none; }
.up-canvascrop__overlay { position: absolute; inset: 0; touch-action: none; cursor: crosshair; user-select: none; }
.up-canvascrop__selection { position: absolute; box-sizing: border-box; border: 1px solid hsl(0 0% 100% / .95); border-radius: 1px; box-shadow: 0 0 0 1px hsl(var(--primary) / .85), 0 0 0 9999px hsl(0 0% 0% / .5); cursor: move; touch-action: none; }
.up-canvascrop__selection:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-canvascrop__handle { position: absolute; width: 14px; height: 14px; box-sizing: border-box; border: 2px solid hsl(var(--primary)); border-radius: 3px; background: hsl(var(--card)); }
.up-canvascrop__handle.is-nw { left: -7px; top: -7px; cursor: nwse-resize; }
.up-canvascrop__handle.is-ne { right: -7px; top: -7px; cursor: nesw-resize; }
.up-canvascrop__handle.is-sw { left: -7px; bottom: -7px; cursor: nesw-resize; }
.up-canvascrop__handle.is-se { right: -7px; bottom: -7px; cursor: nwse-resize; }
.up-canvascrop__side { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.up-canvascrop__dims strong { display: block; color: hsl(var(--foreground)); font-size: 12px; }
.up-canvascrop__dims small { display: block; margin-top: 2px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvascrop__fields { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 8px; }
.up-canvascrop__fields label { display: flex; flex-direction: column; gap: 3px; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-canvascrop__fields input { width: 100%; box-sizing: border-box; height: 30px; padding: 0 6px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; }
.up-canvascrop__fields input:disabled { opacity: .55; }
.up-canvascrop__buttons { display: flex; flex-wrap: wrap; gap: 5px; }
@media (max-width: 760px) {
  .up-canvascrop__layout { grid-template-columns: 1fr; gap: 10px; }
  .up-canvascrop__stage img { max-height: 40vh; }
  .up-canvascrop__side { gap: 6px; }
  .up-canvascrop__handle { width: 20px; height: 20px; }
  .up-canvascrop__handle.is-nw { left: -10px; top: -10px; }
  .up-canvascrop__handle.is-ne { right: -10px; top: -10px; }
  .up-canvascrop__handle.is-sw { left: -10px; bottom: -10px; }
  .up-canvascrop__handle.is-se { right: -10px; bottom: -10px; }
}
</style>
