<template>
  <AppDialog
    :open="true"
    title="切图（按网格切分）"
    eyebrow="CANVAS · SLICE GRID"
    width="860px"
    :closable="!applying"
    @close="requestClose"
  >
    <div class="up-canvasslice">
      <p class="up-field__hint">
        把当前主图按行列切成多张图片。只有点「切图并插入」后才会读取原图、逐片上传并新建图片节点；取消 / 关闭不会改动画布，也不会调用模型或扣费。
      </p>
      <div class="up-canvasslice__layout">
        <div class="up-canvasslice__view">
          <div v-if="!imageReady" class="up-canvasslice__state" role="status">
            <UiIcon :name="imageError ? 'alert' : 'loader'" :size="16" />
            <span>{{ imageError || '正在读取图片…' }}</span>
          </div>
          <div v-show="imageReady" class="up-canvasslice__stage">
            <img
              :src="source"
              :alt="`待切分图片，网格预览 ${rows} 行 ${cols} 列，共 ${totalCells} 格`"
              draggable="false"
              @load="onImageLoad"
              @error="onImageError"
            />
            <div v-if="imageReady && tiles.length" class="up-canvasslice__overlay" aria-hidden="true">
              <i
                v-for="line in columnLines"
                :key="line.key"
                class="up-canvasslice__line is-v"
                :style="{ left: line.position }"
              />
              <i
                v-for="line in rowLines"
                :key="line.key"
                class="up-canvasslice__line is-h"
                :style="{ top: line.position }"
              />
            </div>
          </div>
          <p class="up-canvasslice__previewhint">预览线按实际像素边界绘制；除不尽时，最后一行 / 列会包含余数像素。</p>
        </div>

        <aside class="up-canvasslice__side">
          <div class="up-canvasslice__summary">
            <strong>原图 {{ naturalWidth || '…' }} × {{ naturalHeight || '…' }} px</strong>
            <span>共 {{ totalCells }} 格</span>
            <small v-if="title">来源节点：{{ title }}</small>
          </div>

          <div class="up-canvasslice__axes">
            <div class="up-canvasslice__axis">
              <label for="canvas-slice-rows">行数</label>
              <div class="up-canvasslice__stepper">
                <button
                  type="button"
                  class="up-btn up-btn--sm"
                  aria-label="减少行数"
                  :disabled="applying || rows <= 1"
                  @click="stepAxis('rows', -1)"
                >−</button>
                <input
                  id="canvas-slice-rows"
                  :value="rows"
                  type="number"
                  inputmode="numeric"
                  min="1"
                  :max="maxRows"
                  step="1"
                  :disabled="applying"
                  @change="onAxisChange('rows', $event)"
                />
                <button
                  type="button"
                  class="up-btn up-btn--sm"
                  aria-label="增加行数"
                  :disabled="applying || rows >= maxRows"
                  @click="stepAxis('rows', 1)"
                >＋</button>
              </div>
            </div>
            <div class="up-canvasslice__axis">
              <label for="canvas-slice-cols">列数</label>
              <div class="up-canvasslice__stepper">
                <button
                  type="button"
                  class="up-btn up-btn--sm"
                  aria-label="减少列数"
                  :disabled="applying || cols <= 1"
                  @click="stepAxis('cols', -1)"
                >−</button>
                <input
                  id="canvas-slice-cols"
                  :value="cols"
                  type="number"
                  inputmode="numeric"
                  min="1"
                  :max="maxCols"
                  step="1"
                  :disabled="applying"
                  @change="onAxisChange('cols', $event)"
                />
                <button
                  type="button"
                  class="up-btn up-btn--sm"
                  aria-label="增加列数"
                  :disabled="applying || cols >= maxCols"
                  @click="stepAxis('cols', 1)"
                >＋</button>
              </div>
            </div>
          </div>
          <p class="up-canvasslice__hint">行数、列数范围 1–6，至少切成 2 格（如 1×2 或 2×1）。每格至少 1 像素。</p>

          <div v-if="tiles.length" class="up-canvasslice__dims">
            <span>每格 {{ sizeLabel }}</span>
            <details class="up-canvasslice__cells">
              <summary>逐格像素尺寸（{{ tiles.length }} 格）</summary>
              <ul>
                <li v-for="tile in tiles" :key="tile.index">
                  <span>{{ tile.row }} 行 {{ tile.col }} 列</span>
                  <strong>{{ tile.width }} × {{ tile.height }} px</strong>
                </li>
              </ul>
            </details>
          </div>

          <p v-if="problem" class="up-canvasslice__problem" role="alert">{{ problem }}</p>

          <div v-if="applying || progressTotal > 0" class="up-canvasslice__progress" role="status" aria-live="polite">
            <div class="up-canvasslice__progresshead">
              <span>{{ progressLabel }}</span>
              <span>{{ progressDone }} / {{ progressTotal }}</span>
            </div>
            <div
              class="up-canvasslice__progressbar"
              role="progressbar"
              aria-valuemin="0"
              :aria-valuemax="progressTotal"
              :aria-valuenow="progressDone"
              :aria-label="progressLabel"
            >
              <i :style="{ width: `${progressPercent}%` }" />
            </div>
            <small>全部 {{ progressTotal }} 片上传成功后才一次性插入画布；中途失败不会插入任何节点。</small>
          </div>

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
        {{ applyButtonLabel }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { errorMessage, workshopApi } from '../../api'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import {
  SLICE_DEFAULT_GRID,
  SLICE_MAX_AXIS,
  SLICE_MIN_AXIS,
  SLICE_MIN_CELLS,
  sliceAxisBoundaries,
  sliceGridProblem,
  sliceGridTiles,
  sliceTileSizeLabel,
} from '../../canvas/slice'
import type { CanvasSliceResult, SliceGrid, SliceTileRect } from '../../canvas/slice'

const props = defineProps<{ source: string; title?: string }>()
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: CanvasSliceResult): void
}>()

const naturalWidth = ref(0)
const naturalHeight = ref(0)
const imageReady = ref(false)
const imageError = ref('')
const rows = ref(SLICE_DEFAULT_GRID.rows)
const cols = ref(SLICE_DEFAULT_GRID.cols)
const applying = ref(false)
const completed = ref(false)
const error = ref('')
const uploaded = ref<Array<{ url: string; naturalWidth: number; naturalHeight: number } | null>>([])
const progressTotal = ref(0)
const progressDone = ref(0)
let uploadRun = 0
let disposed = false

const grid = computed<SliceGrid>(() => ({ rows: rows.value, cols: cols.value }))
const totalCells = computed(() => rows.value * cols.value)
const maxRows = computed(() => Math.min(SLICE_MAX_AXIS, Math.max(SLICE_MIN_AXIS, naturalHeight.value || SLICE_MAX_AXIS)))
const maxCols = computed(() => Math.min(SLICE_MAX_AXIS, Math.max(SLICE_MIN_AXIS, naturalWidth.value || SLICE_MAX_AXIS)))
const tiles = computed(() => imageReady.value
  ? sliceGridTiles(grid.value, naturalWidth.value, naturalHeight.value)
  : [])
const problem = computed(() => imageReady.value
  ? sliceGridProblem(grid.value, naturalWidth.value, naturalHeight.value)
  : '')
const sizeLabel = computed(() => sliceTileSizeLabel(tiles.value))
const uploadedCount = computed(() => uploaded.value.filter(Boolean).length)
const canApply = computed(() => imageReady.value && !applying.value && !completed.value && !problem.value && tiles.value.length > 0)
const progressPercent = computed(() => (progressTotal.value > 0 ? Math.round((progressDone.value / progressTotal.value) * 100) : 0))
const progressLabel = computed(() => {
  if (applying.value) return progressTotal.value > 0 ? '正在切图并上传' : '正在读取原图…'
  if (progressTotal.value > 0) return `已上传 ${progressDone.value} / ${progressTotal.value} 片（未插入画布）`
  return ''
})
const applyButtonLabel = computed(() => {
  if (applying.value) return progressTotal.value > 0 ? `切图并上传 ${progressDone.value}/${progressTotal.value}` : '正在准备…'
  if (completed.value) return '已插入画布'
  if (uploadedCount.value > 0) return '重试切图并插入'
  return '切图并插入'
})

function linePosition(value: number, total: number): string {
  return `${(value / total) * 100}%`
}
const columnLines = computed(() => {
  if (!tiles.value.length || !(naturalWidth.value > 0)) return []
  return sliceAxisBoundaries(naturalWidth.value, cols.value)
    .slice(1, -1)
    .map((value, index) => ({ key: `c${index}`, position: linePosition(value, naturalWidth.value) }))
})
const rowLines = computed(() => {
  if (!tiles.value.length || !(naturalHeight.value > 0)) return []
  return sliceAxisBoundaries(naturalHeight.value, rows.value)
    .slice(1, -1)
    .map((value, index) => ({ key: `r${index}`, position: linePosition(value, naturalHeight.value) }))
})

function resetUploads(): void {
  uploaded.value = tiles.value.map(() => null)
  progressTotal.value = 0
  progressDone.value = 0
  error.value = ''
  completed.value = false
}

watch([rows, cols], () => {
  if (!applying.value) resetUploads()
})

function fitGridToImage(): void {
  const fitRows = Math.min(SLICE_MAX_AXIS, Math.max(1, naturalHeight.value))
  const fitCols = Math.min(SLICE_MAX_AXIS, Math.max(1, naturalWidth.value))
  let nextRows = Math.min(rows.value, fitRows)
  let nextCols = Math.min(cols.value, fitCols)
  if (nextRows * nextCols < SLICE_MIN_CELLS) {
    if (fitCols >= 2) nextCols = 2
    else if (fitRows >= 2) nextRows = 2
  }
  rows.value = nextRows
  cols.value = nextCols
}

function onImageLoad(event: Event): void {
  const image = event.target as HTMLImageElement
  const width = image.naturalWidth || 0
  const height = image.naturalHeight || 0
  if (!(width > 0 && height > 0)) {
    imageError.value = '无法读取图片尺寸，请换一张图片再试'
    imageReady.value = false
    return
  }
  naturalWidth.value = width
  naturalHeight.value = height
  imageError.value = ''
  fitGridToImage()
  imageReady.value = true
  resetUploads()
}

function onImageError(): void {
  imageReady.value = false
  imageError.value = '图片加载失败；如果图片来自其他网站，可能受跨域限制，请先把图片保存或上传到本站后再试'
}

function onAxisChange(axis: 'rows' | 'cols', event: Event): void {
  if (applying.value) return
  const input = event.target as HTMLInputElement
  const parsed = Number(input.value)
  const current = axis === 'rows' ? rows.value : cols.value
  if (!Number.isFinite(parsed)) {
    input.value = String(current)
    return
  }
  const next = Math.min(SLICE_MAX_AXIS, Math.max(SLICE_MIN_AXIS, Math.round(parsed)))
  if (axis === 'rows') rows.value = next
  else cols.value = next
  input.value = String(next)
}

function stepAxis(axis: 'rows' | 'cols', delta: number): void {
  if (applying.value) return
  if (axis === 'rows') {
    rows.value = Math.min(maxRows.value, Math.max(SLICE_MIN_AXIS, rows.value + delta))
  } else {
    cols.value = Math.min(maxCols.value, Math.max(SLICE_MIN_AXIS, cols.value + delta))
  }
}

function requestClose(): void {
  if (!applying.value) emit('close')
}

function loadImageElement(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('图片解码失败，请换一张图片再试'))
    image.src = url
  })
}

async function sliceTileBlob(image: HTMLImageElement, tile: SliceTileRect): Promise<Blob> {
  const canvas = document.createElement('canvas')
  canvas.width = tile.width
  canvas.height = tile.height
  const context = canvas.getContext('2d')
  if (!context) throw new Error('当前浏览器不支持 Canvas 2D')
  try {
    // Copy the exact natural-pixel rectangle at 1:1 — no scaling, so no pixel is resampled away.
    context.drawImage(image, tile.x, tile.y, tile.width, tile.height, 0, 0, tile.width, tile.height)
    // Reading one pixel forces the taint check before toBlob so the user gets a clear message.
    context.getImageData(0, 0, 1, 1)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'SecurityError') {
      throw new Error('图片受跨域限制，无法在本地切图；请先把图片保存或上传到本站后再试')
    }
    throw err
  }
  let blob: Blob | null = null
  try {
    blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  } catch (err) {
    if (err instanceof DOMException && err.name === 'SecurityError') {
      throw new Error('图片受跨域限制，无法在本地切图；请先把图片保存或上传到本站后再试')
    }
    throw err
  }
  if (!blob) throw new Error('PNG 导出失败，请重试')
  if (blob.size > 50 * 1024 * 1024) throw new Error('切出的 PNG 超过 50MB，请减少行列或缩小图片')
  return blob
}

async function apply(): Promise<void> {
  if (applying.value || completed.value) return
  const plannedGrid = grid.value
  const planned = sliceGridTiles(plannedGrid, naturalWidth.value, naturalHeight.value)
  if (!planned.length) {
    error.value = sliceGridProblem(plannedGrid, naturalWidth.value, naturalHeight.value) || '当前参数无法切图'
    return
  }
  if (uploaded.value.length !== planned.length) uploaded.value = planned.map(() => null)
  const run = ++uploadRun
  applying.value = true
  error.value = ''
  progressTotal.value = planned.length
  progressDone.value = uploaded.value.filter(Boolean).length
  let objectUrl = ''
  try {
    // `fetch` with same-origin credentials: the same bytes the canvas node shows.
    const response = await fetch(props.source, { credentials: 'same-origin' })
    if (!response.ok) throw new Error(`原图读取失败（${response.status}），请重新上传后再试`)
    const sourceBlob = await response.blob()
    if (!sourceBlob.type.startsWith('image/')) throw new Error('当前内容不是可读取的图片文件')
    if (sourceBlob.size > 50 * 1024 * 1024) throw new Error('原图超过 50MB，无法在浏览器中切图')
    objectUrl = URL.createObjectURL(sourceBlob)
    const decoded = await loadImageElement(objectUrl)
    if (run !== uploadRun || disposed) return
    if (decoded.naturalWidth !== naturalWidth.value || decoded.naturalHeight !== naturalHeight.value) {
      throw new Error('读取到的原图尺寸与预览不一致，请关闭后重新打开切图')
    }
    for (let index = 0; index < planned.length; index += 1) {
      if (run !== uploadRun || disposed) return
      if (uploaded.value[index]) continue
      const tile = planned[index]
      try {
        const png = await sliceTileBlob(decoded, tile)
        const form = new FormData()
        form.append('image', new File([png], `canvas-slice-${tile.row}-${tile.col}.png`, { type: 'image/png' }))
        const result = await workshopApi.uploadImage(form)
        if (run !== uploadRun || disposed) return
        if (!result?.url) throw new Error('上传后没有返回图片地址')
        const next = [...uploaded.value]
        next[index] = {
          url: result.url,
          naturalWidth: Math.max(1, Math.round(Number(result.width) || tile.width)),
          naturalHeight: Math.max(1, Math.round(Number(result.height) || tile.height)),
        }
        uploaded.value = next
        progressDone.value = next.filter(Boolean).length
      } catch (err) {
        throw new Error(`第 ${tile.row} 行第 ${tile.col} 列上传失败：${errorMessage(err, '上传失败')}`)
      }
    }
    const resultTiles = planned.map((tile, index) => {
      const done = uploaded.value[index]
      if (!done) throw new Error(`第 ${tile.row} 行第 ${tile.col} 列没有上传结果`)
      return { ...tile, ...done }
    })
    completed.value = true
    emit('apply', { sourceUrl: props.source, grid: plannedGrid, tiles: resultTiles })
  } catch (err) {
    if (run !== uploadRun || disposed) return
    const done = uploaded.value.filter(Boolean).length
    const fallback = done > 0 ? '切图未完成，请稍后重试' : '切图失败，请稍后重试'
    const message = errorMessage(err, fallback)
    error.value = done > 0
      ? `${message}。已成功上传 ${done} / ${planned.length} 片，但本次没有向画布插入任何节点；已上传的分片图片会留在账号素材中且无节点引用，可忽略或之后删除。修正后可点「重试切图并插入」，只会补传剩余片。`
      : `${message}。本次没有向画布插入任何节点，可修正后重试。`
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl)
    if (run === uploadRun) applying.value = false
  }
}

onBeforeUnmount(() => {
  disposed = true
  uploadRun += 1
})
</script>

<style scoped>
.up-canvasslice { display: flex; flex-direction: column; gap: 10px; }
.up-canvasslice__layout { display: grid; grid-template-columns: minmax(0, 1fr) 250px; gap: 14px; align-items: start; }
.up-canvasslice__view { min-width: 0; }
.up-canvasslice__state { display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 220px; padding: 12px; border: 1px dashed hsl(var(--border)); border-radius: 10px; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.5; text-align: center; }
.up-canvasslice__stage { position: relative; display: inline-block; max-width: 100%; overflow: hidden; border-radius: 8px; background: hsl(var(--muted) / .35); line-height: 0; }
.up-canvasslice__stage img { display: block; width: auto; height: auto; max-width: 100%; max-height: 48vh; user-select: none; -webkit-user-drag: none; }
.up-canvasslice__overlay { position: absolute; inset: 0; pointer-events: none; }
.up-canvasslice__line { position: absolute; display: block; background: hsl(0 0% 100% / .92); box-shadow: 0 0 0 1px hsl(0 0% 0% / .55); }
.up-canvasslice__line.is-v { top: 0; bottom: 0; width: 1px; transform: translateX(-.5px); }
.up-canvasslice__line.is-h { left: 0; right: 0; height: 1px; transform: translateY(-.5px); }
.up-canvasslice__previewhint { margin: 6px 0 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-canvasslice__side { display: flex; flex-direction: column; gap: 9px; min-width: 0; }
.up-canvasslice__summary { display: flex; flex-direction: column; gap: 2px; padding: 8px 9px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .3); }
.up-canvasslice__summary strong { color: hsl(var(--foreground)); font-size: 12px; }
.up-canvasslice__summary span { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-canvasslice__summary small { color: hsl(var(--muted-foreground)); font-size: 10px; overflow-wrap: anywhere; }
.up-canvasslice__axes { display: flex; flex-direction: column; gap: 7px; }
.up-canvasslice__axis { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.up-canvasslice__axis > label { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-canvasslice__stepper { display: flex; align-items: center; gap: 4px; }
.up-canvasslice__stepper .up-btn { min-width: 30px; min-height: 30px; padding: 0 6px; font-size: 14px; line-height: 1; }
.up-canvasslice__stepper input { width: 54px; height: 30px; box-sizing: border-box; padding: 0 4px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; text-align: center; }
.up-canvasslice__stepper input:disabled { opacity: .55; }
.up-canvasslice__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.5; }
.up-canvasslice__dims { display: flex; flex-direction: column; gap: 4px; color: hsl(var(--foreground)); font-size: 11px; }
.up-canvasslice__cells { max-width: 100%; }
.up-canvasslice__cells summary { cursor: pointer; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
.up-canvasslice__cells summary:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; border-radius: 3px; }
.up-canvasslice__cells ul { display: grid; grid-template-columns: 1fr 1fr; gap: 2px 8px; max-height: 130px; margin: 5px 0 0; padding: 6px 7px; overflow: auto; box-sizing: border-box; border: 1px solid hsl(var(--border)); border-radius: 6px; background: hsl(var(--muted) / .25); list-style: none; }
.up-canvasslice__cells li { display: flex; justify-content: space-between; gap: 6px; min-width: 0; font-size: 10px; line-height: 1.5; color: hsl(var(--muted-foreground)); }
.up-canvasslice__cells strong { color: hsl(var(--foreground)); font-weight: 600; white-space: nowrap; }
.up-canvasslice__problem { margin: 0; padding: 6px 8px; border-radius: 5px; background: hsl(var(--destructive) / .08); color: hsl(var(--destructive)); font-size: 11px; line-height: 1.5; }
.up-canvasslice__progress { display: flex; flex-direction: column; gap: 4px; }
.up-canvasslice__progresshead { display: flex; justify-content: space-between; gap: 8px; color: hsl(var(--foreground)); font-size: 11px; font-weight: 600; }
.up-canvasslice__progresshead span:last-child { flex: none; color: hsl(var(--muted-foreground)); font-weight: 500; }
.up-canvasslice__progressbar { height: 7px; overflow: hidden; border-radius: 99px; background: hsl(var(--muted)); }
.up-canvasslice__progressbar i { display: block; height: 100%; border-radius: inherit; background: hsl(var(--primary)); transition: width .16s ease; }
.up-canvasslice__progress small { color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.5; }
.up-canvasslice__side .up-alert { align-items: flex-start; font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
@media (max-width: 760px) {
  .up-canvasslice__layout { grid-template-columns: 1fr; gap: 10px; }
  .up-canvasslice__stage img { max-height: 36vh; }
  .up-canvasslice__stepper .up-btn { min-width: 38px; min-height: 36px; }
  .up-canvasslice__stepper input { width: 60px; height: 36px; }
  .up-canvasslice__cells ul { grid-template-columns: 1fr; }
}
</style>
