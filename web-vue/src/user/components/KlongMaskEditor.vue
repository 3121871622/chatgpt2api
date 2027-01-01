<template>
  <AppDialog
    :open="open"
    :title="title"
    :eyebrow="eyebrow"
    width="900px"
    :closable="!busy"
    @close="requestClose"
  >
    <div class="up-klongmask">
      <div>
        <p class="up-field__hint">
          在参考图上涂画需要重绘的区域（蓝色覆盖）。导出的 PNG 与参考图同尺寸：透明 = 让模型重绘，白色 = 保留。
        </p>
        <p v-if="referenceWidth && referenceHeight" class="up-field__hint">
          参考图 / 导出尺寸：{{ referenceWidth }} × {{ referenceHeight }} px
        </p>
      </div>

      <p v-if="loading" class="up-klongmask__state" role="status">正在加载参考图…</p>
      <p v-if="error" class="up-alert up-alert--danger" role="alert">{{ error }}</p>
      <p v-if="sizeMismatch" class="up-alert up-alert--danger" role="alert">{{ sizeMismatch }}</p>
      <p v-if="notice" class="up-alert up-alert--warning" role="status">{{ notice }}</p>

      <div v-if="referenceUrl" class="up-klongmask__editor">
        <div class="up-klongmask__tools" role="toolbar" aria-label="蒙版绘制工具">
          <div class="up-klongmask__group" role="group" aria-label="绘制工具">
            <button
              type="button"
              class="up-btn up-btn--sm"
              :class="{ 'up-btn--primary': tool === 'brush' }"
              :aria-pressed="tool === 'brush'"
              :disabled="!ready"
              @click="tool = 'brush'"
            >画笔</button>
            <button
              type="button"
              class="up-btn up-btn--sm"
              :class="{ 'up-btn--primary': tool === 'eraser' }"
              :aria-pressed="tool === 'eraser'"
              :disabled="!ready"
              @click="tool = 'eraser'"
            >橡皮</button>
          </div>

          <label class="up-klongmask__size">
            <span>笔刷大小</span>
            <input
              v-model.number="brushSize"
              type="range"
              min="4"
              max="120"
              step="2"
              aria-label="笔刷大小（屏幕像素）"
              :disabled="!ready"
            />
            <span class="up-klongmask__value">{{ brushSize }}px</span>
          </label>

          <label class="up-klongmask__size up-klongmask__feather">
            <span>羽化（导出时应用）</span>
            <input
              v-model.number="featherPx"
              type="range"
              min="0"
              max="24"
              step="1"
              aria-label="蒙版羽化（导出时应用）"
              aria-describedby="klongmask-feather-help"
              :aria-valuetext="`羽化 ${featherPx} 像素，导出时应用`"
              :disabled="!ready"
            />
            <span class="up-klongmask__value">{{ featherPx }}px</span>
          </label>

          <div class="up-klongmask__group" role="group" aria-label="编辑操作">
            <button type="button" class="up-btn up-btn--sm" :disabled="!canUndo" @click="undo">撤销</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="!canRedo" @click="redo">重做</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="!ready || busy || restoring" @click="clearCanvas">清空</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="!ready || busy || restoring" @click="invertCanvas">反选</button>
          </div>
        </div>

        <p id="klongmask-feather-help" class="up-field__hint">
          羽化只作用于导出 / 应用时的蒙版边界（导出时应用，预览不显示羽化）；修改羽化不会清空当前蒙版或撤销历史。
        </p>

        <p class="up-field__hint" aria-live="polite">
          当前工具：{{ tool === 'brush' ? '画笔' : '橡皮' }} · 蓝色覆盖 = 需要重绘（导出为透明）；未覆盖 = 保留。
        </p>

        <div v-show="ready" class="up-klongmask__stagewrap">
          <div class="up-klongmask__stage">
            <img :src="referenceUrl" alt="对话画师参考图（蒙版底图）" draggable="false" />
            <canvas
              ref="overlayCanvas"
              class="up-klongmask__canvas"
              role="img"
              aria-label="蒙版绘制画布：按住并拖动，用画笔或橡皮在参考图上绘制"
              aria-describedby="klongmask-help"
              @pointerdown="onPointerDown"
              @pointermove="onPointerMove"
              @pointerup="onPointerEnd"
              @pointercancel="onPointerEnd"
              @lostpointercapture="onPointerEnd"
            ></canvas>
          </div>
        </div>

        <p id="klongmask-help" class="up-field__hint">
          支持鼠标、触摸与触控笔；按 Esc 关闭，Tab 在控件间切换。应用后会替换当前蒙版，未应用就关闭则保持原蒙版不变。
        </p>
      </div>

      <p v-else-if="!loading" class="up-field__hint">请先在对话画师生成设置中选择参考图。</p>
    </div>

    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">关闭</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="applyDisabled" @click="apply">
        {{ busy ? '正在导出…' : '应用为蒙版' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppDialog from './AppDialog.vue'
import { toastError } from '../toast'
import { clampMaskFeather, featherMaskImageData } from '../canvas/maskFeather'

const props = withDefaults(defineProps<{
  open: boolean
  referenceFile: File | null
  existingMask?: File | null
  /** Optional dialog copy so other pages can reuse the editor (defaults keep Klong wording). */
  title?: string
  eyebrow?: string
}>(), {
  existingMask: null,
  title: '在线画蒙版',
  eyebrow: '对话画师 · 蒙版编辑',
})

const emit = defineEmits<{
  close: []
  apply: [file: File]
}>()

const HISTORY_LIMIT = 24
const OVERLAY_COLOR = 'rgba(37, 99, 235, 0.55)'

const overlayCanvas = ref<HTMLCanvasElement | null>(null)
const referenceUrl = ref('')
const referenceWidth = ref(0)
const referenceHeight = ref(0)
const loading = ref(false)
const ready = ref(false)
const busy = ref(false)
const restoring = ref(false)
const error = ref('')
const notice = ref('')
const sizeMismatch = ref('')
const brushSize = ref(36)
const featherPx = ref(0)
const tool = ref<'brush' | 'eraser'>('brush')
const history = ref<string[]>([])
const historyIndex = ref(-1)

let referenceObjectUrl = ''
let paintCanvas: HTMLCanvasElement | null = null
let paintCtx: CanvasRenderingContext2D | null = null
let overlayCtx: CanvasRenderingContext2D | null = null
let sizeObserver: MutationObserver | null = null
let initSeq = 0
let drawing = false
let activePointerId: number | null = null
let lastPoint: { x: number; y: number } | null = null
let strokeChanged = false

const canUndo = computed(() => ready.value && !loading.value && !restoring.value && !busy.value && historyIndex.value > 0)
const canRedo = computed(
  () => ready.value && !loading.value && !restoring.value && !busy.value && historyIndex.value >= 0 && historyIndex.value < history.value.length - 1,
)
const applyDisabled = computed(() => (
  !props.referenceFile
  || loading.value
  || !ready.value
  || busy.value
  || restoring.value
  || Boolean(sizeMismatch.value)
))

function loadImageElement(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('图片加载失败'))
    img.src = src
  })
}

function releaseReferenceUrl(): void {
  if (referenceObjectUrl) {
    URL.revokeObjectURL(referenceObjectUrl)
    referenceObjectUrl = ''
  }
}

function resetEditor(): void {
  initSeq += 1
  loading.value = false
  ready.value = false
  busy.value = false
  restoring.value = false
  error.value = ''
  notice.value = ''
  sizeMismatch.value = ''
  featherPx.value = 0
  referenceWidth.value = 0
  referenceHeight.value = 0
  history.value = []
  historyIndex.value = -1
  drawing = false
  activePointerId = null
  lastPoint = null
  strokeChanged = false
  sizeObserver?.disconnect()
  sizeObserver = null
  releaseReferenceUrl()
  referenceUrl.value = ''
  paintCanvas = null
  paintCtx = null
  overlayCtx = null
}

function sizeIssueMessage(): string {
  if (!ready.value || !paintCanvas) return ''
  const width = referenceWidth.value
  const height = referenceHeight.value
  const canvas = overlayCanvas.value
  if (!width || !height || !canvas) return '参考图尺寸无效，无法应用蒙版'
  const paintWidth = paintCanvas.width
  const paintHeight = paintCanvas.height
  if (paintWidth !== width || paintHeight !== height || canvas.width !== width || canvas.height !== height) {
    return `蒙版画布（导出 ${paintWidth}×${paintHeight} / 显示 ${canvas.width}×${canvas.height}）与参考图（${width}×${height}）尺寸不一致，已禁用应用。请关闭后重新打开在线画蒙版。`
  }
  return ''
}

function syncSizeMismatch(): void {
  if (!ready.value) return
  sizeMismatch.value = sizeIssueMessage()
}

function resetHistory(): void {
  if (!paintCanvas) {
    history.value = []
    historyIndex.value = -1
    return
  }
  try {
    history.value = [paintCanvas.toDataURL('image/png')]
    historyIndex.value = 0
  } catch {
    history.value = []
    historyIndex.value = -1
  }
}

function pushHistory(): void {
  if (!paintCanvas) return
  try {
    const next = history.value.slice(0, historyIndex.value + 1)
    next.push(paintCanvas.toDataURL('image/png'))
    while (next.length > HISTORY_LIMIT) next.shift()
    history.value = next
    historyIndex.value = next.length - 1
  } catch {
    /* history is best-effort; the current canvas remains usable */
  }
}

function rebuildOverlay(): void {
  const canvas = overlayCanvas.value
  if (!canvas || !overlayCtx || !paintCanvas) return
  const width = canvas.width
  const height = canvas.height
  overlayCtx.globalCompositeOperation = 'source-over'
  overlayCtx.clearRect(0, 0, width, height)
  const tint = document.createElement('canvas')
  tint.width = width
  tint.height = height
  const tintCtx = tint.getContext('2d')
  if (!tintCtx) return
  tintCtx.fillStyle = OVERLAY_COLOR
  tintCtx.fillRect(0, 0, width, height)
  tintCtx.globalCompositeOperation = 'destination-in'
  tintCtx.drawImage(paintCanvas, 0, 0)
  overlayCtx.drawImage(tint, 0, 0)
}

async function loadExistingMask(seq: number): Promise<void> {
  const source = props.existingMask
  if (!source || !paintCtx || !paintCanvas) return
  let url = ''
  try {
    url = URL.createObjectURL(source)
    const mask = await loadImageElement(url)
    if (seq !== initSeq || !props.open || !paintCtx || !paintCanvas) return
    if (mask.naturalWidth !== referenceWidth.value || mask.naturalHeight !== referenceHeight.value) {
      notice.value = `已有蒙版为 ${mask.naturalWidth}×${mask.naturalHeight}，与参考图 ${referenceWidth.value}×${referenceHeight.value} 不一致；本次从空白蒙版开始。`
      return
    }
    // Incoming mask semantics: transparent = repaint. Our paint layer is the
    // opposite (opaque = repaint), so subtract the mask alpha from white.
    const temp = document.createElement('canvas')
    temp.width = referenceWidth.value
    temp.height = referenceHeight.value
    const tempCtx = temp.getContext('2d')
    if (!tempCtx) return
    tempCtx.fillStyle = '#ffffff'
    tempCtx.fillRect(0, 0, temp.width, temp.height)
    tempCtx.globalCompositeOperation = 'destination-out'
    tempCtx.drawImage(mask, 0, 0, temp.width, temp.height)
    paintCtx.globalCompositeOperation = 'source-over'
    paintCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height)
    paintCtx.drawImage(temp, 0, 0)
  } catch {
    notice.value = '已有蒙版读取失败，本次从空白蒙版开始。'
  } finally {
    if (url) URL.revokeObjectURL(url)
  }
}

async function setupCanvas(seq: number): Promise<void> {
  const canvas = overlayCanvas.value
  if (!canvas) throw new Error('画布尚未准备完成，请重试')
  const width = referenceWidth.value
  const height = referenceHeight.value
  canvas.width = width
  canvas.height = height
  overlayCtx = canvas.getContext('2d')
  paintCanvas = document.createElement('canvas')
  paintCanvas.width = width
  paintCanvas.height = height
  paintCtx = paintCanvas.getContext('2d')
  if (!overlayCtx || !paintCtx) throw new Error('当前浏览器不支持 Canvas 2D，无法在线绘制蒙版')

  sizeObserver?.disconnect()
  sizeObserver = new MutationObserver(() => syncSizeMismatch())
  sizeObserver.observe(canvas, { attributes: true, attributeFilter: ['width', 'height'] })

  await loadExistingMask(seq)
  if (seq !== initSeq || !props.open) return

  rebuildOverlay()
  resetHistory()
  ready.value = true
  syncSizeMismatch()
}

async function initialize(): Promise<void> {
  const seq = ++initSeq
  loading.value = true
  ready.value = false
  busy.value = false
  restoring.value = false
  error.value = ''
  notice.value = ''
  sizeMismatch.value = ''
  history.value = []
  historyIndex.value = -1
  featherPx.value = 0
  drawing = false
  activePointerId = null
  lastPoint = null
  strokeChanged = false
  tool.value = 'brush'
  releaseReferenceUrl()
  referenceUrl.value = ''
  if (!props.referenceFile) {
    loading.value = false
    error.value = '请先选择参考图，再打开在线蒙版'
    return
  }
  try {
    referenceObjectUrl = URL.createObjectURL(props.referenceFile)
    referenceUrl.value = referenceObjectUrl
    const img = await loadImageElement(referenceObjectUrl)
    if (seq !== initSeq || !props.open) return
    if (!img.naturalWidth || !img.naturalHeight) throw new Error('参考图尺寸无效，无法创建蒙版')
    referenceWidth.value = img.naturalWidth
    referenceHeight.value = img.naturalHeight
    await nextTick()
    if (seq !== initSeq || !props.open) return
    await setupCanvas(seq)
  } catch (err) {
    if (seq !== initSeq) return
    error.value = err instanceof Error ? err.message : '参考图加载失败，请重新选择参考图'
    ready.value = false
    releaseReferenceUrl()
    referenceUrl.value = ''
  } finally {
    if (seq === initSeq) loading.value = false
  }
}

function pointFromEvent(event: PointerEvent): { x: number; y: number } | null {
  const canvas = overlayCanvas.value
  if (!canvas) return null
  const rect = canvas.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return null
  // Map CSS/viewport coordinates (which include browser zoom and DPR scaling)
  // into the canvas's native pixel space. Do not multiply by devicePixelRatio:
  // the backing store is already the reference image's natural resolution.
  return {
    x: (event.clientX - rect.left) * (canvas.width / rect.width),
    y: (event.clientY - rect.top) * (canvas.height / rect.height),
  }
}

function strokeWidth(): number {
  const canvas = overlayCanvas.value
  if (!canvas) return brushSize.value
  const rect = canvas.getBoundingClientRect()
  const scale = rect.width > 0 ? canvas.width / rect.width : 1
  return Math.max(1, Number(brushSize.value || 1) * scale)
}

function prepareStroke(eraser: boolean): number {
  const width = strokeWidth()
  const mode: GlobalCompositeOperation = eraser ? 'destination-out' : 'source-over'
  if (paintCtx) {
    paintCtx.globalCompositeOperation = mode
    paintCtx.lineCap = 'round'
    paintCtx.lineJoin = 'round'
    paintCtx.lineWidth = width
    paintCtx.strokeStyle = '#ffffff'
    paintCtx.fillStyle = '#ffffff'
  }
  if (overlayCtx) {
    overlayCtx.globalCompositeOperation = mode
    overlayCtx.lineCap = 'round'
    overlayCtx.lineJoin = 'round'
    overlayCtx.lineWidth = width
    // destination-out uses source alpha: eraser strokes must be fully opaque
    // to remove the tint, while brush strokes keep the translucent tint.
    overlayCtx.strokeStyle = eraser ? '#000000' : OVERLAY_COLOR
    overlayCtx.fillStyle = eraser ? '#000000' : OVERLAY_COLOR
  }
  return width
}

function finishStroke(): void {
  if (paintCtx) paintCtx.globalCompositeOperation = 'source-over'
  if (overlayCtx) overlayCtx.globalCompositeOperation = 'source-over'
}

function paintDot(point: { x: number; y: number }): void {
  const width = prepareStroke(tool.value === 'eraser')
  const radius = Math.max(0.5, width / 2)
  for (const ctx of [paintCtx, overlayCtx]) {
    if (!ctx) continue
    ctx.beginPath()
    ctx.arc(point.x, point.y, radius, 0, Math.PI * 2)
    ctx.fill()
  }
  finishStroke()
}

function paintSegment(from: { x: number; y: number }, to: { x: number; y: number }): void {
  prepareStroke(tool.value === 'eraser')
  for (const ctx of [paintCtx, overlayCtx]) {
    if (!ctx) continue
    ctx.beginPath()
    ctx.moveTo(from.x, from.y)
    ctx.lineTo(to.x, to.y)
    ctx.stroke()
  }
  finishStroke()
}

function onPointerDown(event: PointerEvent): void {
  if (!ready.value || loading.value || busy.value || restoring.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return
  if (!overlayCanvas.value || !overlayCtx || !paintCtx) return
  const point = pointFromEvent(event)
  if (!point) return
  event.preventDefault()
  activePointerId = event.pointerId
  drawing = true
  strokeChanged = false
  lastPoint = point
  try {
    overlayCanvas.value.setPointerCapture(event.pointerId)
  } catch {
    /* synthetic pointer events may not have an active pointer to capture */
  }
  paintDot(point)
  strokeChanged = true
}

function onPointerMove(event: PointerEvent): void {
  if (!drawing || event.pointerId !== activePointerId || !lastPoint || !overlayCtx || !paintCtx) return
  const point = pointFromEvent(event)
  if (!point) return
  event.preventDefault()
  paintSegment(lastPoint, point)
  lastPoint = point
  strokeChanged = true
}

function onPointerEnd(event?: PointerEvent): void {
  if (!drawing) return
  if (event && activePointerId !== null && event.pointerId !== activePointerId) return
  drawing = false
  const canvas = overlayCanvas.value
  if (canvas && activePointerId !== null) {
    try {
      canvas.releasePointerCapture(activePointerId)
    } catch {
      /* ignore */
    }
  }
  activePointerId = null
  lastPoint = null
  if (strokeChanged) {
    strokeChanged = false
    pushHistory()
  }
}

async function restoreHistory(): Promise<void> {
  if (!paintCtx || !paintCanvas) return
  const url = history.value[historyIndex.value]
  if (!url) return
  const seq = initSeq
  restoring.value = true
  try {
    const img = await loadImageElement(url)
    if (seq !== initSeq || !paintCtx || !paintCanvas) return
    paintCtx.globalCompositeOperation = 'source-over'
    paintCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height)
    paintCtx.drawImage(img, 0, 0, paintCanvas.width, paintCanvas.height)
    rebuildOverlay()
  } catch {
    error.value = '撤销/重做失败，请重试'
  } finally {
    if (seq === initSeq) restoring.value = false
  }
}

async function undo(): Promise<void> {
  if (!canUndo.value) return
  historyIndex.value -= 1
  await restoreHistory()
}

async function redo(): Promise<void> {
  if (!canRedo.value) return
  historyIndex.value += 1
  await restoreHistory()
}

function clearCanvas(): void {
  if (!ready.value || busy.value || restoring.value || !paintCanvas || !overlayCtx) return
  if (paintCtx) {
    paintCtx.globalCompositeOperation = 'source-over'
    paintCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height)
  }
  overlayCtx.globalCompositeOperation = 'source-over'
  overlayCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height)
  pushHistory()
}

function invertCanvas(): void {
  if (!ready.value || busy.value || restoring.value || !paintCanvas || !paintCtx) return
  const temp = document.createElement('canvas')
  temp.width = paintCanvas.width
  temp.height = paintCanvas.height
  const tempCtx = temp.getContext('2d')
  if (!tempCtx) return
  tempCtx.fillStyle = '#ffffff'
  tempCtx.fillRect(0, 0, temp.width, temp.height)
  tempCtx.globalCompositeOperation = 'destination-out'
  tempCtx.drawImage(paintCanvas, 0, 0)
  paintCtx.globalCompositeOperation = 'source-over'
  paintCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height)
  paintCtx.drawImage(temp, 0, 0)
  rebuildOverlay()
  pushHistory()
}

function requestClose(): void {
  if (busy.value) return
  emit('close')
}

async function apply(): Promise<void> {
  if (busy.value || loading.value || !ready.value) return
  syncSizeMismatch()
  if (sizeMismatch.value) {
    toastError(sizeMismatch.value)
    return
  }
  if (!paintCanvas) return
  busy.value = true
  error.value = ''
  try {
    const width = referenceWidth.value
    const height = referenceHeight.value
    const out = document.createElement('canvas')
    out.width = width
    out.height = height
    const ctx = out.getContext('2d')
    if (!ctx) throw new Error('无法创建导出画布')
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, width, height)
    ctx.globalCompositeOperation = 'destination-out'
    ctx.drawImage(paintCanvas, 0, 0)

    // Feather is export-only: changing it never touches paintCanvas, its
    // history or the live overlay. At 0 the legacy export path stays untouched.
    const feather = clampMaskFeather(featherPx.value)
    if (feather > 0) {
      const pixels = ctx.getImageData(0, 0, width, height)
      featherMaskImageData(pixels, feather)
      ctx.putImageData(pixels, 0, 0)
    }

    const blob = await new Promise<Blob | null>((resolve) => {
      try {
        out.toBlob(resolve, 'image/png')
      } catch {
        resolve(null)
      }
    })
    if (!blob) throw new Error('PNG 导出失败，请重试')
    if (typeof createImageBitmap === 'function') {
      let bitmap: ImageBitmap | null = null
      try {
        bitmap = await createImageBitmap(blob)
        if (bitmap.width !== width || bitmap.height !== height) {
          throw new Error(`导出的蒙版尺寸 ${bitmap.width}×${bitmap.height} 与参考图 ${width}×${height} 不一致，已取消应用`)
        }
      } finally {
        bitmap?.close()
      }
    }
    const file = new File([blob], 'klong-mask-online.png', { type: 'image/png' })
    emit('apply', file)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '蒙版导出失败，请重试'
    toastError(error.value)
  } finally {
    busy.value = false
  }
}

watch(
  () => props.open,
  (open) => {
    if (open) void initialize()
    else resetEditor()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  resetEditor()
})
</script>

<style scoped>
.up-klongmask {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.up-klongmask__state {
  margin: 0;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}

.up-klongmask__editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.up-klongmask__tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.up-klongmask__group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}

.up-klongmask__size {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}

.up-klongmask__size input[type='range'] {
  width: 112px;
  accent-color: hsl(var(--primary));
}

.up-klongmask__value {
  min-width: 38px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: hsl(var(--foreground));
}

.up-klongmask__feather {
  flex-wrap: wrap;
  min-width: 0;
  max-width: 100%;
}

.up-klongmask__feather input[type='range'] {
  min-width: 0;
  max-width: 100%;
}

.up-klongmask__stagewrap {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 120px;
  padding: 8px;
  border: 1px solid hsl(var(--border));
  border-radius: 10px;
  background: hsl(var(--muted) / 0.35);
}

.up-klongmask__stage {
  position: relative;
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  border-radius: 6px;
  line-height: 0;
  background: hsl(var(--card));
}

.up-klongmask__stage img {
  display: block;
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: min(40vh, 420px);
  user-select: none;
  pointer-events: none;
}

.up-klongmask__canvas {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  cursor: crosshair;
  touch-action: none;
}

@media (max-width: 640px) {
  .up-klongmask__size input[type='range'] {
    width: 84px;
  }
  .up-klongmask__stage img {
    max-height: 34vh;
  }
}
</style>
