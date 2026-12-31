<template>
  <AppDialog :open="true" title="裁剪底图" eyebrow="GENBOX · LOCAL CROP" width="760px" :closable="!busy" @close="requestClose">
    <div class="up-genboxcrop">
      <p class="up-field__hint">在图上拖出裁剪区域；拖选框内部可移动，拖 8 个控制点可缩放，也可直接输入像素。仅本地处理，不调用模型、不扣费，点「应用裁剪」前不会改动底图。</p>

      <div v-if="loadError" class="up-alert up-alert--warning" role="alert">
        <UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ loadError }}</div>
      </div>
      <div v-else class="up-genboxcrop__viewport">
        <div
          ref="stageEl"
          class="up-genboxcrop__stage"
          :class="{ 'is-dragging': !!interaction }"
          @pointerdown="onStagePointerDown"
          @pointermove="onStagePointerMove"
          @pointerup="onStagePointerEnd"
          @pointercancel="onStagePointerEnd"
        >
          <img ref="imgEl" :src="source" alt="裁剪原图" draggable="false" @load="onImageLoad" @error="onImageError" />
          <template v-if="ready">
            <div class="up-genboxcrop__shade" aria-hidden="true">
              <span :style="shadeStyle.top" /><span :style="shadeStyle.bottom" /><span :style="shadeStyle.left" /><span :style="shadeStyle.right" />
            </div>
            <div
              class="up-genboxcrop__box"
              :style="boxStyle"
              role="group"
              :aria-label="`裁剪选区：${selection.width} × ${selection.height} 像素`"
              @pointerdown.stop="onMovePointerDown"
            />
            <button
              v-for="handle in CROP_HANDLES"
              :key="handle"
              type="button"
              class="up-genboxcrop__handle"
              :class="`is-${handle}`"
              :style="handleStyle(handle)"
              :aria-label="`裁剪选区控制柄：${CROP_HANDLE_LABELS[handle]}`"
              @pointerdown.stop.prevent="onHandlePointerDown(handle, $event)"
              @keydown="onHandleKeydown(handle, $event)"
            />
          </template>
        </div>
      </div>
      <p v-if="!ready && !loadError" class="up-field__hint">正在读取图片尺寸…</p>

      <div v-if="ready" class="up-genboxcrop__summary" aria-live="polite">
        <span>原图 <strong>{{ natural.width }} × {{ natural.height }} px</strong></span>
        <span aria-hidden="true">→</span>
        <span>裁剪后 <strong>{{ output.width }} × {{ output.height }} px</strong></span>
        <span v-if="isScaled" class="up-genboxcrop__note">选区 {{ selection.width }} × {{ selection.height }} px 超过浏览器画布上限，已按比例缩小</span>
      </div>

      <div v-if="ready" class="up-genboxcrop__controls">
        <div class="up-genboxcrop__fields" role="group" aria-label="裁剪选区像素">
          <label>左 x
            <input class="up-input" type="number" inputmode="numeric" :min="0" :max="Math.max(0, natural.width - selection.width)" :value="selection.x" :disabled="busy" aria-label="裁剪选区左边界（像素）" @change="onFieldChange('x', $event)" />
          </label>
          <label>上 y
            <input class="up-input" type="number" inputmode="numeric" :min="0" :max="Math.max(0, natural.height - selection.height)" :value="selection.y" :disabled="busy" aria-label="裁剪选区上边界（像素）" @change="onFieldChange('y', $event)" />
          </label>
          <label>宽
            <input class="up-input" type="number" inputmode="numeric" :min="MIN_CROP_PIXELS" :max="Math.max(MIN_CROP_PIXELS, natural.width - selection.x)" :value="selection.width" :disabled="busy" aria-label="裁剪选区宽度（像素）" @change="onFieldChange('width', $event)" />
          </label>
          <label>高
            <input class="up-input" type="number" inputmode="numeric" :min="MIN_CROP_PIXELS" :max="Math.max(MIN_CROP_PIXELS, natural.height - selection.y)" :value="selection.height" :disabled="busy" aria-label="裁剪选区高度（像素）" @change="onFieldChange('height', $event)" />
          </label>
        </div>
        <div class="up-genboxcrop__side">
          <button type="button" class="up-btn up-btn--sm" :disabled="busy" @click="selectAll">全选</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="busy" @click="resetSelection">重置选区</button>
          <label>输出格式
            <select v-model="format" class="up-input" :disabled="busy">
              <option v-for="option in OUTPUT_FORMATS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
        </div>
      </div>

      <p v-if="ready" class="up-field__hint">{{ formatHint }}</p>
      <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
    </div>
    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="!canApply" @click="applyCrop">
        <UiIcon :name="busy ? 'loader' : 'check'" :size="15" />{{ busy ? '正在裁剪…' : '应用裁剪' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import {
  CROP_HANDLE_LABELS,
  CROP_HANDLES,
  MIN_CROP_PIXELS,
  defaultCropRect,
  dragCropRect,
  fitImageSize,
  imagePointFromClient,
  moveCropRect,
  nudgeCropHandle,
  rectPercent,
  resizeCropRect,
  updateCropRectField,
  type CropField,
  type CropHandle,
  type LocalImageEditResult,
  type PixelRect,
  type Point,
  type Size,
} from './genboxImageOps'

const props = defineProps<{ source: string; sourceName?: string }>()
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: LocalImageEditResult): void
}>()

type OutputFormat = 'image/png' | 'image/jpeg' | 'image/webp'
type CropInteraction =
  | { kind: 'drag'; pointerId: number; anchor: Point; previous: PixelRect; moved: boolean; downX: number; downY: number }
  | { kind: 'move'; pointerId: number; start: Point; startRect: PixelRect }
  | { kind: 'resize'; pointerId: number; handle: CropHandle; startRect: PixelRect }

const OUTPUT_FORMATS: { value: OutputFormat; label: string }[] = [
  { value: 'image/png', label: 'PNG · 无损' },
  { value: 'image/jpeg', label: 'JPEG · 质量 0.92' },
  { value: 'image/webp', label: 'WebP · 质量 0.92' },
]
const FORMAT_LABELS: Record<OutputFormat, string> = { 'image/png': 'PNG', 'image/jpeg': 'JPEG', 'image/webp': 'WebP' }
const FORMAT_EXTENSIONS: Record<OutputFormat, string> = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' }

const stageEl = ref<HTMLElement | null>(null)
const imgEl = ref<HTMLImageElement | null>(null)
const natural = ref<Size>({ width: 0, height: 0 })
const selection = ref<PixelRect>({ x: 0, y: 0, width: 0, height: 0 })
const interaction = ref<CropInteraction | null>(null)
const ready = ref(false)
const loadError = ref('')
const error = ref('')
const busy = ref(false)
const format = ref<OutputFormat>('image/png')

const isGif = computed(() => /\.gif(\?|$)/i.test(props.sourceName || '') || /\.gif(\?|$)/i.test(props.source))
const output = computed(() => fitImageSize(selection.value.width, selection.value.height))
const isScaled = computed(() => output.value.width !== selection.value.width || output.value.height !== selection.value.height)
const canApply = computed(() => ready.value && !busy.value && !loadError.value && selection.value.width >= MIN_CROP_PIXELS && selection.value.height >= MIN_CROP_PIXELS)

const boxPercent = computed(() => rectPercent(selection.value, natural.value))
const boxStyle = computed(() => {
  const p = boxPercent.value
  return { left: `${p.left}%`, top: `${p.top}%`, width: `${p.width}%`, height: `${p.height}%` }
})
const shadeStyle = computed(() => {
  const p = boxPercent.value
  return {
    top: { left: '0%', top: '0%', width: '100%', height: `${p.top}%` },
    bottom: { left: '0%', top: `${p.top + p.height}%`, width: '100%', height: `${Math.max(0, 100 - p.top - p.height)}%` },
    left: { left: '0%', top: `${p.top}%`, width: `${p.left}%`, height: `${p.height}%` },
    right: { left: `${p.left + p.width}%`, top: `${p.top}%`, width: `${Math.max(0, 100 - p.left - p.width)}%`, height: `${p.height}%` },
  }
})
const formatHint = computed(() => {
  const base = format.value === 'image/jpeg'
    ? 'JPEG 不支持透明，透明区域会填充白色；质量 0.92。'
    : format.value === 'image/webp'
      ? 'WebP 导出质量 0.92；浏览器不支持时请换 PNG / JPEG。'
      : 'PNG 无损导出，保留透明度。'
  return isGif.value ? `${base} GIF 只处理当前帧，导出为静态图。` : base
})

function requestClose(): void {
  if (!busy.value) emit('close')
}

function onImageLoad(event: Event): void {
  const img = event.target as HTMLImageElement
  if (!img.naturalWidth || !img.naturalHeight) return
  natural.value = { width: img.naturalWidth, height: img.naturalHeight }
  if (!ready.value) selection.value = defaultCropRect(natural.value)
  interaction.value = null
  ready.value = true
  loadError.value = ''
  error.value = ''
}

function onImageError(): void {
  ready.value = false
  loadError.value = '图片无法读取：地址可能已失效，或该图片不允许跨域读取（本工具需要读取像素）。'
}

function eventPoint(event: PointerEvent): Point | null {
  const el = stageEl.value
  const size = natural.value
  if (!el || !size.width || !size.height) return null
  const box = el.getBoundingClientRect()
  return imagePointFromClient(event.clientX, event.clientY, box, size)
}

function capturePointer(pointerId: number): void {
  try { stageEl.value?.setPointerCapture(pointerId) } catch { /* synthetic pointer */ }
}

function onStagePointerDown(event: PointerEvent): void {
  if (!ready.value || busy.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const point = eventPoint(event)
  if (!point) return
  event.preventDefault()
  interaction.value = {
    kind: 'drag',
    pointerId: event.pointerId,
    anchor: point,
    previous: { ...selection.value },
    moved: false,
    downX: event.clientX,
    downY: event.clientY,
  }
  capturePointer(event.pointerId)
}

function onMovePointerDown(event: PointerEvent): void {
  if (!ready.value || busy.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const point = eventPoint(event)
  if (!point) return
  event.preventDefault()
  interaction.value = { kind: 'move', pointerId: event.pointerId, start: point, startRect: { ...selection.value } }
  capturePointer(event.pointerId)
}

function onHandlePointerDown(handle: CropHandle, event: PointerEvent): void {
  if (!ready.value || busy.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  event.preventDefault()
  interaction.value = { kind: 'resize', pointerId: event.pointerId, handle, startRect: { ...selection.value } }
  capturePointer(event.pointerId)
}

function onStagePointerMove(event: PointerEvent): void {
  const current = interaction.value
  if (!current || current.pointerId !== event.pointerId) return
  const point = eventPoint(event)
  if (!point) return
  event.preventDefault()
  if (current.kind === 'drag') {
    if (!current.moved && Math.hypot(event.clientX - current.downX, event.clientY - current.downY) < 4) return
    current.moved = true
    selection.value = dragCropRect(current.anchor, point, natural.value, MIN_CROP_PIXELS)
    return
  }
  if (current.kind === 'move') {
    selection.value = moveCropRect(current.startRect, point.x - current.start.x, point.y - current.start.y, natural.value)
    return
  }
  selection.value = resizeCropRect(current.startRect, current.handle, point, natural.value, MIN_CROP_PIXELS)
}

function onStagePointerEnd(event: PointerEvent): void {
  const current = interaction.value
  if (!current || current.pointerId !== event.pointerId) return
  if (current.kind === 'drag' && !current.moved) selection.value = current.previous
  interaction.value = null
  try { stageEl.value?.releasePointerCapture(event.pointerId) } catch { /* synthetic pointer */ }
}

function onHandleKeydown(handle: CropHandle, event: KeyboardEvent): void {
  if (!ready.value || busy.value) return
  const step = event.shiftKey ? 10 : 1
  let dx = 0
  let dy = 0
  if (event.key === 'ArrowLeft') dx = -step
  else if (event.key === 'ArrowRight') dx = step
  else if (event.key === 'ArrowUp') dy = -step
  else if (event.key === 'ArrowDown') dy = step
  else return
  event.preventDefault()
  selection.value = nudgeCropHandle(selection.value, handle, dx, dy, natural.value, MIN_CROP_PIXELS)
}

function onFieldChange(field: CropField, event: Event): void {
  const input = event.target as HTMLInputElement
  const raw = input.value.trim()
  const value = Number(raw)
  if (!raw || !Number.isFinite(value)) {
    input.value = String(selection.value[field])
    return
  }
  selection.value = updateCropRectField(selection.value, field, value, natural.value, MIN_CROP_PIXELS)
  input.value = String(selection.value[field])
}

function selectAll(): void {
  if (busy.value || !ready.value) return
  selection.value = { x: 0, y: 0, width: natural.value.width, height: natural.value.height }
}

function resetSelection(): void {
  if (busy.value || !ready.value) return
  selection.value = defaultCropRect(natural.value)
}

function localEditError(err: unknown, fallback: string): string {
  if (err instanceof DOMException && err.name === 'SecurityError') {
    return '图片受跨域限制，浏览器不允许读取像素；请改用本站上传或生成的图片。'
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}

function canvasToBlob(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, type, quality))
}

function handleStyle(handle: CropHandle): Record<string, string> {
  const p = boxPercent.value
  const x = handle.includes('w') ? p.left : handle.includes('e') ? p.left + p.width : p.left + p.width / 2
  const y = handle.includes('n') ? p.top : handle.includes('s') ? p.top + p.height : p.top + p.height / 2
  return { left: `${x}%`, top: `${y}%` }
}

async function applyCrop(): Promise<void> {
  if (!canApply.value || busy.value) return
  const image = imgEl.value
  if (!image || !image.naturalWidth) { error.value = '图片尚未加载完成'; return }
  busy.value = true
  error.value = ''
  try {
    const rect = selection.value
    const out = fitImageSize(rect.width, rect.height)
    const canvas = document.createElement('canvas')
    canvas.width = out.width
    canvas.height = out.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('当前浏览器无法创建画布，裁剪失败')
    if (format.value === 'image/jpeg') {
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, out.width, out.height)
    }
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(image, rect.x, rect.y, rect.width, rect.height, 0, 0, out.width, out.height)
    const blob = await canvasToBlob(canvas, format.value, 0.92)
    if (!blob) throw new Error(`当前浏览器无法导出 ${FORMAT_LABELS[format.value]}，请换一种输出格式`)
    const file = new File([blob], `genbox-crop-${Date.now()}.${FORMAT_EXTENSIONS[format.value]}`, { type: format.value })
    emit('apply', { file, width: out.width, height: out.height, action: '裁剪' })
  } catch (err) {
    error.value = localEditError(err, '裁剪失败，请重试')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.up-genboxcrop { display: flex; flex-direction: column; gap: 10px; }
.up-genboxcrop__viewport { display: flex; justify-content: center; align-items: center; min-height: 150px; padding: 8px 12px; border-radius: 8px; background: hsl(var(--muted) / .35); }
.up-genboxcrop__stage { position: relative; display: inline-block; max-width: 100%; line-height: 0; touch-action: none; user-select: none; -webkit-user-select: none; }
.up-genboxcrop__stage.is-dragging { cursor: crosshair; }
.up-genboxcrop__stage img { display: block; width: auto; height: auto; max-width: 100%; max-height: min(52vh, 440px); pointer-events: none; -webkit-user-drag: none; }
.up-genboxcrop__shade { position: absolute; inset: 0; pointer-events: none; }
.up-genboxcrop__shade span { position: absolute; display: block; background: rgb(0 0 0 / .48); }
.up-genboxcrop__box { position: absolute; box-sizing: border-box; border: 2px solid #fff; box-shadow: 0 0 0 1px #e11d48, inset 0 0 0 1px #e11d48; cursor: move; touch-action: none; }
.up-genboxcrop__box:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-genboxcrop__handle { position: absolute; z-index: 1; box-sizing: border-box; width: 18px; height: 18px; margin: -9px 0 0 -9px; padding: 0; border: 2px solid #e11d48; border-radius: 4px; background: #fff; touch-action: none; }
.up-genboxcrop__handle::before { content: ''; position: absolute; inset: -5px; }
.up-genboxcrop__handle:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-genboxcrop__handle.is-nw, .up-genboxcrop__handle.is-se { cursor: nwse-resize; }
.up-genboxcrop__handle.is-ne, .up-genboxcrop__handle.is-sw { cursor: nesw-resize; }
.up-genboxcrop__handle.is-n, .up-genboxcrop__handle.is-s { cursor: ns-resize; }
.up-genboxcrop__handle.is-e, .up-genboxcrop__handle.is-w { cursor: ew-resize; }
.up-genboxcrop__summary { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxcrop__summary strong { color: hsl(var(--foreground)); font-variant-numeric: tabular-nums; }
.up-genboxcrop__note { flex-basis: 100%; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-genboxcrop__controls { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 10px; }
.up-genboxcrop__fields { display: grid; grid-template-columns: repeat(4, minmax(64px, 1fr)); gap: 6px; flex: 1 1 300px; min-width: 0; }
.up-genboxcrop__fields label, .up-genboxcrop__side label { display: flex; flex-direction: column; gap: 3px; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-genboxcrop__fields input { width: 100%; min-width: 0; box-sizing: border-box; }
.up-genboxcrop__side { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 6px; }
@media (max-width: 640px) {
  .up-genboxcrop__fields { grid-template-columns: repeat(2, minmax(0, 1fr)); flex-basis: 100%; }
  .up-genboxcrop__side { width: 100%; }
  .up-genboxcrop__side label { flex: 1 1 130px; }
  .up-genboxcrop__stage img { max-height: 40vh; }
}
</style>
