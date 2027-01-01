<template>
  <div class="up-view up-genboxexpand">
    <ImageDropOverlay :visible="dropDragging" />
    <PageHead eyebrow="图像工坊 · 扩图" title="图像工坊 · 扩图">
      <template #actions>
        <RouterLink to="/genbox" class="up-btn"><UiIcon name="arrow-left" :size="15" />多模型对比</RouterLink>
        <RouterLink to="/genbox/edit" class="up-btn">精准改图</RouterLink>
        <RouterLink to="/genbox/library" class="up-btn">媒体库</RouterLink>
      </template>
      选择底图与扩展方向，先在本地生成「带扩展区域」的画布，再交给图片编辑模型把新区域自然补全；中心原图保持不变。
    </PageHead>

    <div v-if="modelsError" class="up-alert up-alert--warning up-mb16" role="alert"><UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadImageModels">重试</button></div></div>

    <div class="up-genboxexpand__grid">
      <section class="up-card up-genboxexpand__form">
        <div class="up-sectionhead"><div><p class="up-kicker">SOURCE + EXPAND</p><h2>底图与扩展范围</h2></div><span class="up-field__hint">单张 ≤50MB</span></div>
        <div class="up-genboxexpand__source">
          <img v-if="sourcePreview" :src="sourcePreview" alt="扩图底图" />
          <div v-else class="up-genboxexpand__placeholder"><UiIcon name="image" :size="28" /><span>还没有底图</span></div>
        </div>
        <div class="up-genboxexpand__pickrow">
          <label for="genbox-expand-file" class="up-btn up-btn--sm up-genboxexpand__pick"><UiIcon name="image" :size="14" />选择底图</label>
          <input id="genbox-expand-file" class="up-genboxexpand__file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" @change="pickFile" />
          <span class="up-field__hint">{{ sourceName || 'PNG / JPG / WebP / GIF' }}</span>
        </div>
        <div class="up-genboxexpand__mode" role="group" aria-label="扩图方式">
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': expandMode === 'preset' }" :aria-pressed="expandMode === 'preset'" @click="expandMode = 'preset'">9画幅 × 1K/2K/4K 严格预设</button>
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': expandMode === 'custom' }" :aria-pressed="expandMode === 'custom'" @click="expandMode = 'custom'">旧百分比（兼容）</button>
        </div>
        <template v-if="expandMode === 'preset'">
          <div class="up-genboxexpand__tiers" role="group" aria-label="扩图档位">
            <button v-for="tier in EXPAND_PRESET_TIERS" :key="tier" type="button" :class="{ 'is-selected': presetTier === tier }" :aria-pressed="presetTier === tier" @click="presetTier = tier">{{ tier }}</button>
          </div>
          <div class="up-genboxexpand__presets" role="group" aria-label="扩图画幅预设">
            <button v-for="preset in EXPAND_PRESETS" :key="preset.key" type="button" :class="{ 'is-selected': presetRatio === preset.key }" :aria-pressed="presetRatio === preset.key" @click="presetRatio = preset.key">
              <span>{{ preset.label }}</span>
              <strong>{{ preset.sizes[presetTier].width }} × {{ preset.sizes[presetTier].height }}</strong>
            </button>
          </div>
          <p class="up-field__hint">严格按原项目 README 预设像素；不会隐式裁切适配（尺寸不符会阻止入库）。当前目标：{{ targetSize.width }} × {{ targetSize.height }} px。</p>
          <p class="up-genboxexpand__sizecaps" :class="{ 'is-outside': imageModelsLoaded && imageModels.length > 0 && !presetDeclaredByCatalog }" role="note">
            <UiIcon name="info" :size="14" />
            <span v-if="!imageModelsLoaded">正在读取当前模型的目录尺寸能力…</span>
            <span v-else-if="!imageModels.length">当前分组没有可用的改图模型，无法确认目录尺寸能力。</span>
            <span v-else>当前模型目录声明的可选尺寸：{{ catalogSizeText }}。严格预设会把 1K/2K/4K 目标像素直接随请求发送，可能超出该列表；不同 Provider 的支持情况不同，并非所有模型都支持这些尺寸。失败不扣费，尺寸不符仍会被阻止入库。<template v-if="!presetDeclaredByCatalog"> 当前目标 {{ targetSize.width }} × {{ targetSize.height }} 不在目录声明尺寸内。</template></span>
          </p>
        </template>
        <template v-else>
          <div class="up-genboxexpand__options">
            <label>扩展方向
              <select v-model="direction" class="up-input"><option value="all">四周扩展</option><option value="horizontal">左右扩展</option><option value="vertical">上下扩展</option></select>
            </label>
            <label>扩展幅度
              <select v-model.number="percent" class="up-input"><option :value="10">10%</option><option :value="20">20%</option><option :value="30">30%</option><option :value="40">40%</option></select>
            </label>
          </div>
          <p class="up-field__hint">扩图后画布：{{ expandedWidth }} × {{ expandedHeight }} px（最多 2K 长边）</p>
        </template>
        <label for="genbox-expand-prompt" class="up-label">补全要求</label>
        <textarea id="genbox-expand-prompt" v-model="prompt" class="up-textarea" rows="3" maxlength="50000" placeholder="可补充希望新增区域出现的场景、风格"></textarea>
        <CreativeGroupSelect />
        <div class="up-genboxexpand__options">
          <label>模型 <select v-model="model" class="up-input"><option v-for="m in imageModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option></select></label>
          <label>质量 <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select></label>
        </div>
        <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取支持图片编辑的模型…</p>
        <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
        <div class="up-genboxexpand__foot">
          <span class="up-field__hint">使用当前账号余额计费，失败不扣费。</span>
          <button type="button" class="up-btn up-btn--primary" :disabled="running || fitCropBusy || !expandedFileReady || !modelAvailable" @click="generate"><UiIcon :name="running ? 'loader' : 'sparkles'" :size="16" />{{ running ? '正在扩图…' : '生成扩图' }}</button>
        </div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      </section>

      <section class="up-card up-genboxexpand__preview">
        <div class="up-sectionhead"><div><p class="up-kicker">OUTPAINT CANVAS</p><h2>扩展预览</h2></div></div>
        <div v-if="!previewReady" class="up-genboxexpand__empty"><UiIcon name="image" :size="28" /><span>选好底图、方向和幅度后，这里会出现带扩展区域的画布。</span></div>
        <template v-else>
          <div class="up-genboxexpand__canvas" :class="{ 'is-dragging': placementDragging }">
            <div
              ref="previewStageRef"
              class="up-genboxexpand__stage"
              :style="previewStageStyle"
              @pointerdown="startSourcePlacementDrag"
              @pointermove="onSourcePlacementMove"
              @pointerup="endSourcePlacementDrag"
              @pointercancel="endSourcePlacementDrag"
              @lostpointercapture="endSourcePlacementDrag"
              @dragstart.prevent
            >
              <canvas ref="backdropPreviewRef" class="up-genboxexpand__backdrop" aria-hidden="true"></canvas>
              <img
                class="up-genboxexpand__source"
                :src="sourcePreview"
                alt="扩图画布预览"
                :style="sourceOverlayStyle"
                draggable="false"
                @dragstart.prevent
              />
            </div>
          </div>
          <div class="up-genboxexpand__placement">
            <label>原图缩放
              <input type="range" min="50" max="300" step="1" :value="sourceZoomPercent" aria-label="原图缩放" @input="onSourceZoomInput" />
              <span>{{ sourceZoomPercent }}%</span>
            </label>
            <button type="button" class="up-btn up-btn--sm" @click="resetSourceTransform(); void refreshExpanded()">居中适配</button>
            <span v-if="sourceCropped" class="up-genboxexpand__cropflag">已裁切主体</span>
          </div>
          <p class="up-field__hint">拖动预览中的原图可移动；滑杆可放大/缩小（50%–300%）；拖出目标画布边界即为裁切。外圈模糊背景仅用于占位、提示模型补全。</p>
          <div v-if="resultUrl" class="up-genboxexpand__result">
            <p class="up-kicker">RESULT</p>
            <img :src="resultUrl" alt="扩图结果" />
            <div class="up-genboxexpand__check" :class="`is-${resultCheck.status}`">
              <div class="up-genboxexpand__checkhead">
                <span class="up-kicker">RESULT CHECK · 结果校验</span>
                <ToneBadge v-if="resultCheckBadge" :label="resultCheckBadge" :tone="resultCheckTone" />
              </div>
              <dl class="up-genboxexpand__sizes">
                <div><dt>目标</dt><dd>{{ targetSizeLabel }}</dd></div>
                <div><dt>实际</dt><dd>{{ actualSizeLabel }}</dd></div>
              </dl>
              <p id="genbox-expand-check-detail" class="up-genboxexpand__verdict" aria-live="polite">{{ resultCheckDetail }}</p>
              <p class="up-genboxexpand__threshold">抽检阈值：取原图中心 50% 区域，缩至 {{ CENTER_SAMPLE_EDGE }}×{{ CENTER_SAMPLE_EDGE }} 后比较 RGB 平均通道差；≤ {{ CENTER_MEAN_DIFF_THRESHOLD }}/255 视为保留，超过提示「中心画面可能被重绘」。尺寸不符一律阻止入库；跨域受限时只做尺寸校验并提示无法抽检。预设尺寸不符时可显式点「裁切适配目标尺寸（fit_crop）」，本地居中裁切/缩放后重新校验。</p>
              <p v-if="fitCropApplied" class="up-field__hint">已显式执行 fit_crop（本地裁切适配），当前校验对象为裁切后的图片。</p>
              <p v-if="fitCropError" class="up-genboxexpand__blockedhint" role="alert">{{ fitCropError }}</p>
              <div v-if="resultCheck.status === 'failed'" class="up-genboxexpand__checks">
                <button type="button" class="up-btn up-btn--sm" @click="startResultCheck">重新校验</button>
                <button type="button" class="up-btn up-btn--sm" :disabled="running || fitCropBusy" @click="generate">{{ running ? '正在重新生成…' : '重新生成' }}</button>
                <button v-if="expandMode === 'preset' && resultCheck.sizePass === false" type="button" class="up-btn up-btn--sm" :disabled="fitCropBusy || running" @click="applyFitCrop">{{ fitCropBusy ? '正在裁切适配…' : '裁切适配目标尺寸（fit_crop）' }}</button>
                <button type="button" class="up-btn up-btn--sm up-btn--danger" :disabled="running" @click="overrideOpen = true">仍要保存…</button>
              </div>
              <div v-if="overrideOpen" class="up-alert up-alert--danger up-genboxexpand__confirm" role="alertdialog" aria-labelledby="genbox-expand-override-title">
                <UiIcon name="alert" :size="15" />
                <div class="up-alert__body">
                  <strong id="genbox-expand-override-title">确认仍要保存？</strong>
                  <span>结果未通过校验，可能存在尺寸不符或中心画面被重绘。继续存入媒体库的风险由你确认。</span>
                  <div class="up-genboxexpand__checks">
                    <button type="button" class="up-btn up-btn--sm up-btn--danger" @click="saveResult(true)">确认仍要保存</button>
                    <button type="button" class="up-btn up-btn--sm" @click="overrideOpen = false">取消</button>
                  </div>
                </div>
              </div>
            </div>
            <div class="up-genboxexpand__results">
              <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="saveBlocked" :aria-describedby="saveBlocked ? 'genbox-expand-check-detail' : undefined" @click="saveResult()">存入媒体库</button>
              <a :href="resultUrl" target="_blank" rel="noopener noreferrer" class="up-btn up-btn--sm">打开结果原图</a>
              <span v-if="resultCheck.status === 'failed'" class="up-genboxexpand__blockedhint">校验未通过，已阻止存入媒体库</span>
              <span v-else-if="resultCheck.status === 'checking'" class="up-field__hint">校验完成前暂不能存入</span>
            </div>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import ImageDropOverlay from '../components/ImageDropOverlay.vue'
import PageHead from '../components/PageHead.vue'
import ToneBadge from '../components/ToneBadge.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { describeImageDropResult } from '../composables/imageDrop'
import { useImageFileDrop } from '../composables/useImageFileDrop'
import { placementOverlayStyle, previewStageStyle as expandPreviewStageBox } from '../composables/genboxExpandPreview'
import { useModelCapabilities } from '../composables/useModelCapabilities'
import { priceText } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { EXPAND_PRESETS, EXPAND_PRESET_TIERS, expandPresetSize } from '../genboxExpandPresets'
import type { ExpandPresetKey, ExpandPresetTier } from '../genboxExpandPresets'
import {
  CENTER_MEAN_DIFF_THRESHOLD,
  CENTER_SAMPLE_EDGE,
  centerSampleRects,
  computeExpandedTarget,
  meanChannelDifference,
  sourcePlacement,
} from '../genboxExpandCheck'
import type { PixelRect, PixelSize } from '../genboxExpandCheck'
import type { Tone } from '../types'
import { toastSuccess } from '../toast'

const model = ref('')
const route = useRoute()
const quality = ref('auto')
const expandMode = ref<'preset' | 'custom'>('preset')
const presetRatio = ref<ExpandPresetKey>('1:1')
const presetTier = ref<ExpandPresetTier>('2K')
const direction = ref<'all' | 'horizontal' | 'vertical'>('all')
const percent = ref(20)
const prompt = ref('')
const sourceFile = ref<File | null>(null)
const sourcePreview = ref('')
const sourceName = ref('')
const sourceWidth = ref(0)
const sourceHeight = ref(0)
const sourceCenter = ref({ x: 0, y: 0 })
const sourceZoom = ref(1)
const placementDragging = ref(false)
const previewStageRef = ref<HTMLDivElement | null>(null)
const backdropPreviewRef = ref<HTMLCanvasElement | null>(null)
const sourceReady = ref(false)
const committedKey = ref('')
const expandedFile = ref<File | null>(null)
const expandedWidth = ref(0)
const expandedHeight = ref(0)
const resultUrl = ref('')
const running = ref(false)
const error = ref('')
let sourceObjectUrl = ''
let placementDrag: { pointerId: number; startX: number; startY: number; originX: number; originY: number; scaleX: number; scaleY: number } | null = null
interface BackdropBase {
  url: string
  width: number
  height: number
  canvas: HTMLCanvasElement
}
let commitRun = 0
let commitTimer: number | null = null
let sourceApplyRun = 0
let sourceImage: HTMLImageElement | null = null
let sourceImageUrl = ''
let backdropBase: BackdropBase | null = null
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
} = useCreativeCatalog('image.edit', model)
const modelsError = computed(() => imageModelsError.value || '')
const modelAvailable = computed(
  () => !!model.value && imageModels.value.some((item) => item.model === model.value),
)
const { sizeOptions: modelSizeOptions } = useModelCapabilities(imageModels, model)

type ExpandCheckStatus = 'idle' | 'checking' | 'passed' | 'warning' | 'failed' | 'skipped'
type CenterCheckStatus = 'pass' | 'fail' | 'unavailable' | 'skipped'

interface ExpandExpectation extends PixelSize {
  sourceWidth: number
  sourceHeight: number
  sourceUrl: string
  placement: PixelRect
}

interface ExpandResultCheck {
  status: ExpandCheckStatus
  targetWidth: number
  targetHeight: number
  actualWidth: number
  actualHeight: number
  sizePass: boolean | null
  center: CenterCheckStatus
  meanDiff: number | null
  detail: string
}

function emptyResultCheck(): ExpandResultCheck {
  return {
    status: 'idle',
    targetWidth: 0,
    targetHeight: 0,
    actualWidth: 0,
    actualHeight: 0,
    sizePass: null,
    center: 'skipped',
    meanDiff: null,
    detail: '',
  }
}

const resultCheck = ref<ExpandResultCheck>(emptyResultCheck())
const resultExpectation = ref<ExpandExpectation | null>(null)
const overrideOpen = ref(false)
const fitCropBusy = ref(false)
const fitCropApplied = ref(false)
const fitCropError = ref('')
let validationRun = 0

const targetSize = computed(() => {
  if (expandMode.value === 'preset') return expandPresetSize(presetRatio.value, presetTier.value)
  return computeExpandedTarget({ width: sourceWidth.value, height: sourceHeight.value }, direction.value, percent.value)
})
const catalogSizeText = computed(() => {
  const labels = modelSizeOptions.value.filter((option) => option.value).map((option) => option.label || option.value)
  return labels.length ? labels.join(' / ') : '目录未声明具体尺寸'
})
const presetDeclaredByCatalog = computed(() =>
  modelSizeOptions.value.some((option) => option.value === `${targetSize.value.width}x${targetSize.value.height}`),
)
const fitSourceScale = computed(() => {
  if (!sourceWidth.value || !sourceHeight.value) return 1
  return Math.min(1, targetSize.value.width / sourceWidth.value, targetSize.value.height / sourceHeight.value)
})
const sourcePlacementRect = computed<PixelRect>(() => {
  const width = Math.max(1, Math.round(sourceWidth.value * fitSourceScale.value * sourceZoom.value))
  const height = Math.max(1, Math.round(sourceHeight.value * fitSourceScale.value * sourceZoom.value))
  return {
    x: Math.round(sourceCenter.value.x - width / 2),
    y: Math.round(sourceCenter.value.y - height / 2),
    width,
    height,
  }
})
const sourceZoomPercent = computed(() => Math.round(sourceZoom.value * 100))
const sourceCropped = computed(() => {
  const placement = sourcePlacementRect.value
  return placement.x < 0 || placement.y < 0 || placement.x + placement.width > targetSize.value.width || placement.y + placement.height > targetSize.value.height
})
function placementKey(): string {
  const target = targetSize.value
  const rect = sourcePlacementRect.value
  return `${sourcePreview.value}|${target.width}x${target.height}|${rect.x},${rect.y},${rect.width},${rect.height}`
}
const previewReady = computed(() => sourceReady.value && !!sourcePreview.value)
const sourceOverlayStyle = computed(() => placementOverlayStyle(sourcePlacementRect.value, targetSize.value))
const previewStageStyle = computed(() => expandPreviewStageBox(targetSize.value))
const expandedFileReady = computed(() => !!expandedFile.value && committedKey.value === placementKey())

function resetSourceTransform(): void {
  const target = targetSize.value
  const source = { width: sourceWidth.value, height: sourceHeight.value }
  if (source.width > 0 && source.height > 0) {
    const placement = sourcePlacement(target, source)
    sourceCenter.value = { x: placement.x + placement.width / 2, y: placement.y + placement.height / 2 }
  } else {
    sourceCenter.value = { x: target.width / 2, y: target.height / 2 }
  }
  sourceZoom.value = 1
}

const CHECK_LOAD_TIMEOUT_MS = 10000

function loadCheckImage(url: string, useCors: boolean): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    if (useCors) image.crossOrigin = 'anonymous'
    let settled = false
    const timer = window.setTimeout(() => {
      if (settled) return
      settled = true
      image.onload = null
      image.onerror = null
      reject(new Error('图片加载超时'))
    }, CHECK_LOAD_TIMEOUT_MS)
    image.onload = () => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      image.onload = null
      image.onerror = null
      if (image.naturalWidth > 0 && image.naturalHeight > 0) resolve(image)
      else reject(new Error('图片尺寸为空'))
    }
    image.onerror = () => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      image.onload = null
      image.onerror = null
      reject(new Error('图片加载失败'))
    }
    image.src = url
  })
}

/**
 * Prefer a CORS-enabled load so the canvas stays readable. If the server does
 * not allow CORS, fall back to a plain <img> load which still exposes
 * naturalWidth/naturalHeight — the centre sample is then simply skipped.
 */
async function loadCheckImageForPixels(
  url: string,
): Promise<{ image: HTMLImageElement; readable: boolean } | null> {
  try {
    return { image: await loadCheckImage(url, true), readable: true }
  } catch {
    /* cross-origin images may not opt into CORS; try dimensions-only next */
  }
  try {
    return { image: await loadCheckImage(url, false), readable: false }
  } catch {
    return null
  }
}

function sampleCheckImage(image: HTMLImageElement, rect: PixelRect, edge: number): ImageData | null {
  if (!(rect.width > 0) || !(rect.height > 0)) return null
  const canvas = document.createElement('canvas')
  canvas.width = edge
  canvas.height = edge
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx) return null
  // Compare opaque samples so transparent PNG source pixels are not counted as
  // a redraw just because the background behind them differs.
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, edge, edge)
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(image, rect.x, rect.y, rect.width, rect.height, 0, 0, edge, edge)
  return ctx.getImageData(0, 0, edge, edge)
}

function invalidateResultCheck(): void {
  validationRun += 1
  overrideOpen.value = false
  fitCropApplied.value = false
  fitCropError.value = ''
  resultCheck.value = emptyResultCheck()
}

function startResultCheck(): void {
  if (!resultUrl.value) return
  const token = ++validationRun
  overrideOpen.value = false
  const expectation = resultExpectation.value
  if (!expectation || !expectation.width || !expectation.height) {
    resultCheck.value = {
      ...emptyResultCheck(),
      status: 'skipped',
      detail: '原图或画布数据缺失，无法确定预期目标尺寸，已跳过校验。',
    }
    return
  }
  resultCheck.value = {
    ...emptyResultCheck(),
    status: 'checking',
    targetWidth: expectation.width,
    targetHeight: expectation.height,
    detail: '正在加载结果图并校验尺寸与中心区…',
  }
  void runResultCheck(resultUrl.value, expectation, token)
}

async function runResultCheck(url: string, expectation: ExpandExpectation, token: number): Promise<void> {
  const loaded = await loadCheckImageForPixels(url)
  if (token !== validationRun) return
  if (!loaded) {
    resultCheck.value = {
      ...resultCheck.value,
      status: 'failed',
      detail: '无法加载结果图片，未能完成尺寸与中心区校验。',
    }
    return
  }
  const actual = { width: loaded.image.naturalWidth, height: loaded.image.naturalHeight }
  const sizePass = actual.width === expectation.width && actual.height === expectation.height
  let center: CenterCheckStatus = 'skipped'
  let meanDiff: number | null = null
  let centerNote = ''
  if (!loaded.readable) {
    center = 'unavailable'
    centerNote = '图片跨域受限，无法读取像素，无法抽检中心区'
  } else if (!expectation.sourceUrl || !expectation.sourceWidth || !expectation.sourceHeight) {
    center = 'unavailable'
    centerNote = '原图数据缺失，无法抽检中心区'
  } else {
    let sourceImage: HTMLImageElement | null = null
    try {
      sourceImage = await loadCheckImage(expectation.sourceUrl, false)
    } catch {
      sourceImage = null
    }
    if (token !== validationRun) return
    if (!sourceImage) {
      center = 'unavailable'
      centerNote = '原图未能加载，无法抽检中心区'
    } else {
      try {
        const rects = centerSampleRects(
          { width: expectation.width, height: expectation.height },
          actual,
          { width: expectation.sourceWidth, height: expectation.sourceHeight },
          expectation.placement,
        )
        const sourceSample = rects ? sampleCheckImage(sourceImage, rects.source, CENTER_SAMPLE_EDGE) : null
        const resultSample = rects ? sampleCheckImage(loaded.image, rects.output, CENTER_SAMPLE_EDGE) : null
        if (!sourceSample || !resultSample) {
          center = 'unavailable'
          centerNote = '中心区几何数据不足，无法抽检'
        } else {
          meanDiff = meanChannelDifference(sourceSample.data, resultSample.data)
          center = meanDiff > CENTER_MEAN_DIFF_THRESHOLD ? 'fail' : 'pass'
        }
      } catch {
        center = 'unavailable'
        centerNote = '结果图无法读取像素，无法抽检中心区'
      }
    }
  }
  if (token !== validationRun) return
  const failed = !sizePass || center === 'fail'
  resultCheck.value = {
    ...resultCheck.value,
    status: failed ? 'failed' : center === 'pass' ? 'passed' : 'warning',
    actualWidth: actual.width,
    actualHeight: actual.height,
    sizePass,
    center,
    meanDiff,
    detail: centerNote,
  }
}

/**
 * Explicit fit_crop permission: crop/scale the model result (cover, centred)
 * to the exact preset pixels, then revalidate. This never runs unless the
 * user clicks the button exposed on a size-mismatch failure.
 */
async function applyFitCrop(): Promise<void> {
  if (fitCropBusy.value || !resultUrl.value || !resultExpectation.value) return
  if (resultCheck.value.sizePass !== false) return
  fitCropBusy.value = true
  fitCropError.value = ''
  try {
    const target = resultExpectation.value
    const loaded = await loadCheckImageForPixels(resultUrl.value)
    if (!loaded || !loaded.readable) throw new Error('当前结果图跨域受限，无法本地裁切适配')
    const image = loaded.image
    const canvas = document.createElement('canvas')
    canvas.width = target.width
    canvas.height = target.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('无法创建裁切画布')
    const cover = Math.max(target.width / image.naturalWidth, target.height / image.naturalHeight)
    const sw = target.width / cover
    const sh = target.height / cover
    const sx = (image.naturalWidth - sw) / 2
    const sy = (image.naturalHeight - sh) / 2
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(image, sx, sy, sw, sh, 0, 0, target.width, target.height)
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (!blob) throw new Error('裁切适配没有生成图片')
    const form = new FormData()
    form.append('image', new File([blob], 'genbox-expand-fit-crop.png', { type: 'image/png' }))
    const uploaded = await workshopApi.uploadImage(form)
    if (!uploaded?.url) throw new Error('裁切适配已生成，但上传保存失败')
    resultUrl.value = uploaded.url
    fitCropApplied.value = true
    overrideOpen.value = false
    toastSuccess(`已按 fit_crop 裁切适配为 ${target.width} × ${target.height}`)
    startResultCheck()
  } catch (err) {
    fitCropError.value = errorMessage(err, '裁切适配失败，请稍后重试')
  } finally {
    fitCropBusy.value = false
  }
}

const resultCheckBadge = computed(() => {
  switch (resultCheck.value.status) {
    case 'checking':
      return '校验中…'
    case 'passed':
      return '校验通过'
    case 'warning':
      return '警告 · 仅尺寸通过'
    case 'failed':
      return '未通过 · 已阻止入库'
    case 'skipped':
      return '已跳过校验'
    default:
      return ''
  }
})

const resultCheckTone = computed<Tone>(() => {
  switch (resultCheck.value.status) {
    case 'passed':
      return 'success'
    case 'warning':
      return 'warning'
    case 'failed':
      return 'danger'
    case 'checking':
      return 'info'
    default:
      return 'muted'
  }
})

const targetSizeLabel = computed(() => {
  const { targetWidth, targetHeight } = resultCheck.value
  return targetWidth && targetHeight ? `${targetWidth} × ${targetHeight} px` : '—'
})

const actualSizeLabel = computed(() => {
  const { actualWidth, actualHeight, status } = resultCheck.value
  if (actualWidth && actualHeight) return `${actualWidth} × ${actualHeight} px`
  return status === 'checking' ? '测量中…' : '—'
})

const resultCheckDetail = computed(() => {
  const check = resultCheck.value
  if (check.status === 'idle') return ''
  if (check.status === 'checking') return check.detail || '正在加载结果图并校验尺寸与中心区…'
  if (check.status === 'skipped') return check.detail || '原图或画布数据缺失，已跳过校验。'
  if (check.status === 'failed' && !check.actualWidth) {
    return `${check.detail || '无法加载结果图片，未能完成校验。'} 已阻止存入媒体库；可重新校验、重新生成，或选择「仍要保存」并确认风险。`
  }
  const parts: string[] = []
  if (check.sizePass === false) {
    parts.push(`尺寸不符：目标 ${check.targetWidth} × ${check.targetHeight} px，实际 ${check.actualWidth} × ${check.actualHeight} px。`)
  } else if (check.sizePass === true) {
    parts.push('尺寸与目标一致。')
  }
  if (check.center === 'pass' && check.meanDiff !== null) {
    parts.push(`中心区抽检通过：RGB 平均通道差 ${check.meanDiff.toFixed(1)} / 255（阈值 ≤ ${CENTER_MEAN_DIFF_THRESHOLD}）。`)
  } else if (check.center === 'fail' && check.meanDiff !== null) {
    parts.push(`中心画面可能被重绘：中心区 RGB 平均通道差 ${check.meanDiff.toFixed(1)} / 255，超过阈值 ${CENTER_MEAN_DIFF_THRESHOLD}。`)
  } else if (check.center === 'unavailable') {
    parts.push(`${check.detail || '无法读取像素，无法抽检中心区'}。`)
  } else if (check.center === 'skipped') {
    parts.push('中心区未抽检。')
  }
  if (check.status === 'warning') parts.push('仅完成尺寸校验，可继续存入媒体库。')
  if (check.status === 'failed') {
    parts.push('已阻止存入媒体库；可重新校验、重新生成，或选择「仍要保存」并确认风险。')
  }
  return parts.join(' ')
})

const saveBlocked = computed(() => {
  const status = resultCheck.value.status
  return status === 'checking' || status === 'failed'
})

function ensureBackdropBase(image: HTMLImageElement, target: PixelSize): HTMLCanvasElement | null {
  if (!target.width || !target.height) return null
  if (backdropBase && backdropBase.url === sourcePreview.value && backdropBase.width === target.width && backdropBase.height === target.height) {
    return backdropBase.canvas
  }
  const canvas = document.createElement('canvas')
  canvas.width = target.width
  canvas.height = target.height
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  // A soft background fills the new area so the edit model sees context
  // instead of a stark white border. It depends only on source + target size,
  // so pointer moves never repeat this blur.
  ctx.save()
  ctx.filter = 'blur(24px)'
  const cover = Math.max(target.width / image.naturalWidth, target.height / image.naturalHeight)
  ctx.drawImage(image, (target.width - image.naturalWidth * cover) / 2, (target.height - image.naturalHeight * cover) / 2, image.naturalWidth * cover, image.naturalHeight * cover)
  ctx.restore()
  ctx.fillStyle = 'rgba(250, 245, 235, 0.16)'
  ctx.fillRect(0, 0, target.width, target.height)
  if (backdropBase) {
    backdropBase.canvas.width = 0
    backdropBase.canvas.height = 0
  }
  backdropBase = { url: sourcePreview.value, width: target.width, height: target.height, canvas }
  return canvas
}

function renderPreviewBackdrop(): void {
  const canvas = backdropPreviewRef.value
  const image = sourceImage
  if (!canvas || !image || sourceImageUrl !== sourcePreview.value) return
  const base = ensureBackdropBase(image, targetSize.value)
  if (!base) return
  if (canvas.width !== base.width) canvas.width = base.width
  if (canvas.height !== base.height) canvas.height = base.height
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(base, 0, 0)
}

function drawExpanded(source: HTMLImageElement, target: PixelSize, placement: PixelRect): Promise<File | null> {
  if (!target.width || !target.height) return Promise.resolve(null)
  const base = ensureBackdropBase(source, target)
  if (!base) return Promise.resolve(null)
  const canvas = document.createElement('canvas')
  canvas.width = target.width
  canvas.height = target.height
  const ctx = canvas.getContext('2d')
  if (!ctx) return Promise.resolve(null)
  ctx.drawImage(base, 0, 0)
  ctx.drawImage(source, placement.x, placement.y, placement.width, placement.height)
  return new Promise((resolve) => {
    canvas.toBlob((blob) => {
      resolve(blob ? new File([blob], 'genbox-expand-canvas.png', { type: 'image/png' }) : null)
    }, 'image/png')
  })
}

function cancelScheduledCommit(): void {
  if (commitTimer !== null) {
    window.clearTimeout(commitTimer)
    commitTimer = null
  }
}

function scheduleExpandedCommit(delay = 140): void {
  cancelScheduledCommit()
  commitTimer = window.setTimeout(() => {
    commitTimer = null
    void refreshExpanded()
  }, Math.max(0, delay))
}

/**
 * Builds the final PNG (blurred base + source at its placement) and keeps it
 * as the upload file. This is the only place that decodes/toBlob's during a
 * drag gesture, and it runs on pointerup / debounced parameter changes rather
 * than on every pointermove.
 */
async function refreshExpanded(): Promise<boolean> {
  cancelScheduledCommit()
  if (!sourcePreview.value) return false
  const token = ++commitRun
  let image = sourceImage
  if (!image || sourceImageUrl !== sourcePreview.value) {
    const loaded = new Image()
    loaded.src = sourcePreview.value
    try { await loaded.decode() } catch { return false }
    if (token !== commitRun) return false
    image = loaded
    sourceImage = loaded
    sourceImageUrl = sourcePreview.value
  }
  await nextTick()
  if (token !== commitRun) return false
  renderPreviewBackdrop()
  const key = placementKey()
  if (expandedFile.value && committedKey.value === key) return true
  const target = { width: targetSize.value.width, height: targetSize.value.height }
  const placement = { ...sourcePlacementRect.value }
  const file = await drawExpanded(image, target, placement)
  if (!file || token !== commitRun || placementKey() !== key) return false
  expandedFile.value = file
  expandedWidth.value = target.width
  expandedHeight.value = target.height
  if (committedKey.value !== key) {
    resultUrl.value = ''
    resultExpectation.value = null
    invalidateResultCheck()
  }
  committedKey.value = key
  return true
}

function onSourceZoomInput(event: Event): void {
  const value = Number((event.target as HTMLInputElement).value) / 100
  sourceZoom.value = Math.min(3, Math.max(.5, Number.isFinite(value) ? value : 1))
  scheduleExpandedCommit()
}

function startSourcePlacementDrag(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const stage = previewStageRef.value
  const target = targetSize.value
  if (!stage || !sourceWidth.value || !sourceHeight.value || !target.width || !target.height) return
  const rect = stage.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  cancelScheduledCommit()
  placementDrag = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    originX: sourceCenter.value.x,
    originY: sourceCenter.value.y,
    scaleX: target.width / rect.width,
    scaleY: target.height / rect.height,
  }
  placementDragging.value = true
  event.preventDefault()
  try { (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
}

function onSourcePlacementMove(event: PointerEvent): void {
  const drag = placementDrag
  const target = targetSize.value
  if (!drag || drag.pointerId !== event.pointerId) return
  // Fast path: the source is a CSS-positioned overlay, so a pointer move only
  // updates reactive centre coordinates; all heavy work stays on commit.
  sourceCenter.value = {
    x: Math.min(target.width, Math.max(0, drag.originX + (event.clientX - drag.startX) * drag.scaleX)),
    y: Math.min(target.height, Math.max(0, drag.originY + (event.clientY - drag.startY) * drag.scaleY)),
  }
}

function endSourcePlacementDrag(event: PointerEvent): void {
  if (!placementDrag || placementDrag.pointerId !== event.pointerId) return
  placementDrag = null
  placementDragging.value = false
  // Commit the final PNG once, after the drag has finished.
  void refreshExpanded()
}

async function applySourceFile(file: File): Promise<void> {
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }
  const token = ++sourceApplyRun
  const nextUrl = URL.createObjectURL(file)
  const image = new Image()
  image.src = nextUrl
  try { await image.decode() } catch {
    URL.revokeObjectURL(nextUrl)
    if (token === sourceApplyRun) error.value = '无法解析这张图片，请换一张图片'
    return
  }
  if (token !== sourceApplyRun) { URL.revokeObjectURL(nextUrl); return }
  if (!image.naturalWidth || !image.naturalHeight) {
    URL.revokeObjectURL(nextUrl)
    error.value = '无法解析这张图片，请换一张图片'
    return
  }
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
  sourceObjectUrl = nextUrl
  sourceImage = image
  sourceImageUrl = nextUrl
  sourceFile.value = file
  sourcePreview.value = nextUrl
  sourceName.value = file.name
  sourceWidth.value = image.naturalWidth
  sourceHeight.value = image.naturalHeight
  sourceReady.value = true
  error.value = ''
  resetSourceTransform()
  await refreshExpanded()
}
async function pickFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  await applySourceFile(file)
}

const { dragging: dropDragging } = useImageFileDrop({
  enabled: () => !running.value && !fitCropBusy.value,
  onFiles: async (files) => {
    const file = files[0]
    if (file) await applySourceFile(file)
  },
  onRejected: (result) => {
    error.value = describeImageDropResult(result)
  },
  onBusy: () => {
    error.value = '正在处理当前图片，请稍后再拖入新的底图'
  },
  onError: () => {
    error.value = '载入底图失败，请重试'
  },
})
async function loadSourceFromRoute(): Promise<void> {
  const raw = String(route.query.from || '').trim()
  if (!raw) return
  try {
    const resolved = new URL(raw, window.location.origin)
    if (resolved.origin !== window.location.origin) throw new Error('仅支持从本站画布带入图片')
    const response = await fetch(resolved.href, { credentials: 'include' })
    if (!response.ok) throw new Error('无法读取画布图片')
    const blob = await response.blob()
    if (!blob.type.startsWith('image/')) throw new Error('画布图片格式不是图片')
    if (blob.size > 50 * 1024 * 1024) throw new Error('图片不能超过 50MB')
    const ext = (blob.type.split('/')[1] || 'png').replace('jpeg', 'jpg')
    await applySourceFile(new File([blob], `canvas-image.${ext}`, { type: blob.type }))
  } catch (err) {
    error.value = errorMessage(err, '无法从画布读取图片')
  }
}
onMounted(() => { void loadSourceFromRoute() })

watch([expandMode, presetRatio, presetTier, direction, percent], () => { resetSourceTransform(); void refreshExpanded() })

async function generate(): Promise<void> {
  if (running.value || fitCropBusy.value) return
  if (!modelAvailable.value) { error.value = imageModelsEmptyMessage.value || '当前没有可用图像模型'; return }
  running.value = true
  error.value = ''
  try {
    // The preview follows pointer moves live; the upload file is committed on
    // pointerup / debounced zoom changes. Flush here as well so the file and
    // the expectation below always describe the placement currently on screen.
    cancelScheduledCommit()
    const flushed = await refreshExpanded()
    const file = expandedFile.value
    if (!flushed || !file || committedKey.value !== placementKey()) throw new Error('扩图画布还没准备好，请稍后重试')
    // The request can outlive a direction/percent change, so remember the exact
    // geometry the result must satisfy (and the source that was sent) up front.
    const expectation: ExpandExpectation = {
      width: targetSize.value.width,
      height: targetSize.value.height,
      sourceWidth: sourceWidth.value,
      sourceHeight: sourceHeight.value,
      sourceUrl: sourcePreview.value,
      placement: { ...sourcePlacementRect.value },
    }
    resultUrl.value = ''
    invalidateResultCheck()
    const form = new FormData()
    form.append('prompt', `${prompt.value.trim() || '自然补全扩展区域'}\n\n请只把新增的扩展区域自然补全，保持原始图像区域的主体、构图和细节不变；不得出现边框、白边或重复画面。`)
    form.append('model', model.value)
    form.append('n', '1')
    if (expandMode.value === 'preset') form.append('size', `${targetSize.value.width}x${targetSize.value.height}`)
    form.append('quality', quality.value)
    form.append('response_format', 'url')
    form.append('images', file, file.name)
    const result = await workshopApi.edit(form)
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    resultExpectation.value = expectation
    resultUrl.value = images[0]
    startResultCheck()
    toastSuccess('扩图完成')
  } catch (err) { error.value = errorMessage(err, '扩图失败，请稍后重试') }
  finally { running.value = false }
}

function saveResult(force = false): void {
  if (!resultUrl.value) return
  if (saveBlocked.value && !(force && resultCheck.value.status === 'failed')) return
  const result = addGenBoxLibrary({ url: resultUrl.value, prompt: prompt.value.trim() || '扩图', model: model.value, source: 'edit' })
  overrideOpen.value = false
  if (result === 'duplicate') toastSuccess('这张图已在媒体库中')
  else toastSuccess(force ? '已按风险确认存入 图像工坊 · 媒体库' : '已存入 图像工坊 · 媒体库')
}

onBeforeUnmount(() => {
  validationRun += 1
  commitRun += 1
  sourceApplyRun += 1
  cancelScheduledCommit()
  if (backdropBase) {
    backdropBase.canvas.width = 0
    backdropBase.canvas.height = 0
    backdropBase = null
  }
  sourceImage = null
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
})
</script>

<style scoped>
.up-genboxexpand__grid { display: grid; grid-template-columns: minmax(0, .9fr) minmax(0, 1.1fr); gap: 14px; align-items: start; }
.up-genboxexpand__form, .up-genboxexpand__preview { padding: 17px; display: flex; flex-direction: column; gap: 9px; }
.up-genboxexpand__source { min-height: 170px; border: 1px dashed hsl(var(--border)); border-radius: 10px; display: flex; align-items: center; justify-content: center; background: hsl(var(--muted) / .35); overflow: hidden; }
.up-genboxexpand__source img { max-width: 100%; max-height: 270px; object-fit: contain; display: block; }
.up-genboxexpand__placeholder { color: hsl(var(--muted-foreground)); display: flex; flex-direction: column; align-items: center; gap: 5px; font-size: 12px; }
.up-genboxexpand__pickrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.up-genboxexpand__pickrow .up-field__hint { min-width: 0; overflow-wrap: anywhere; }
.up-genboxexpand__file { display: none; }
.up-genboxexpand__pick { cursor: pointer; }
.up-genboxexpand__options { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxexpand__options label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxexpand__mode { display: flex; flex-wrap: wrap; gap: 6px; }
.up-genboxexpand__tiers { display: flex; gap: 6px; }
.up-genboxexpand__tiers button { flex: 1; padding: 5px 10px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: transparent; color: hsl(var(--muted-foreground)); font: inherit; font-size: 12px; cursor: pointer; }
.up-genboxexpand__tiers button.is-selected { border-color: hsl(var(--primary)); background: hsl(var(--primary) / .08); color: hsl(var(--foreground)); font-weight: 600; }
.up-genboxexpand__presets { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.up-genboxexpand__presets button { display: flex; flex-direction: column; gap: 2px; padding: 6px 8px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: transparent; color: hsl(var(--foreground)); font: inherit; font-size: 11px; text-align: left; cursor: pointer; }
.up-genboxexpand__presets button span { color: hsl(var(--muted-foreground)); }
.up-genboxexpand__presets button strong { font-family: var(--font-mono); font-size: 10px; font-weight: 500; }
.up-genboxexpand__presets button.is-selected { border-color: hsl(var(--primary)); background: hsl(var(--primary) / .07); }
.up-genboxexpand__presets button.is-selected span { color: hsl(var(--primary)); }
.up-genboxexpand__foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxexpand__sizecaps { display: flex; align-items: flex-start; gap: 6px; margin: 0; padding: 8px 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
.up-genboxexpand__sizecaps .up-icon { flex: none; margin-top: 2px; }
.up-genboxexpand__sizecaps.is-outside { border-color: hsl(var(--tone-warning-border) / .55); background: hsl(var(--tone-warning-bg)); color: hsl(var(--tone-warning-foreground)); }
.up-genboxexpand__canvas { display: flex; justify-content: center; border: 1px solid hsl(var(--border)); border-radius: 8px; overflow: hidden; background: hsl(var(--muted)); }
.up-genboxexpand__stage { position: relative; flex: none; overflow: hidden; background: hsl(var(--muted)); line-height: 0; cursor: grab; touch-action: none; user-select: none; }
.up-genboxexpand__canvas.is-dragging .up-genboxexpand__stage { cursor: grabbing; }
.up-genboxexpand__backdrop { position: absolute; inset: 0; display: block; width: 100%; height: 100%; pointer-events: none; }
.up-genboxexpand__source { position: absolute; display: block; max-width: none; pointer-events: none; user-select: none; -webkit-user-drag: none; }
.up-genboxexpand__stage > .up-genboxexpand__source { min-height: 0; border: 0; border-radius: 0; background: transparent; overflow: visible; align-items: normal; justify-content: normal; }
.up-genboxexpand__placement { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 8px; }
.up-genboxexpand__placement label { display: flex; align-items: center; gap: 6px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-genboxexpand__placement input[type="range"] { width: 120px; accent-color: hsl(var(--primary)); }
.up-genboxexpand__cropflag { padding: 2px 6px; border-radius: 999px; background: hsl(var(--tone-warning-foreground) / .12); color: hsl(var(--tone-warning-foreground)); font-size: 10px; font-weight: 600; }
.up-genboxexpand__result { display: flex; flex-direction: column; gap: 5px; margin-top: 4px; }
.up-genboxexpand__result img { width: 100%; max-height: 600px; object-fit: contain; border-radius: 8px; display: block; }
.up-genboxexpand__results { display: flex; gap: 6px; flex-wrap: wrap; }
.up-genboxexpand__check { display: flex; flex-direction: column; gap: 7px; padding: 10px 12px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); }
.up-genboxexpand__check.is-failed { border-color: hsl(var(--tone-error-border) / .55); background: hsl(var(--tone-error-bg)); }
.up-genboxexpand__check.is-warning { border-color: hsl(var(--tone-warning-border) / .55); background: hsl(var(--tone-warning-bg)); }
.up-genboxexpand__check.is-passed { border-color: hsl(var(--tone-success-border) / .55); background: hsl(var(--tone-success-bg)); }
.up-genboxexpand__checkhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxexpand__sizes { display: flex; flex-wrap: wrap; gap: 4px 18px; margin: 0; }
.up-genboxexpand__sizes > div { display: flex; align-items: baseline; gap: 6px; }
.up-genboxexpand__sizes dt { color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genboxexpand__sizes dd { margin: 0; font-family: var(--font-mono); font-size: 13px; font-weight: 600; }
.up-genboxexpand__verdict { margin: 0; font-size: 13px; line-height: 1.55; }
.up-genboxexpand__check.is-failed .up-genboxexpand__verdict { color: hsl(var(--tone-error-foreground)); }
.up-genboxexpand__check.is-warning .up-genboxexpand__verdict { color: hsl(var(--tone-warning-foreground)); }
.up-genboxexpand__threshold { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.55; }
.up-genboxexpand__check.is-failed .up-genboxexpand__threshold,
.up-genboxexpand__check.is-warning .up-genboxexpand__threshold { color: inherit; }
.up-genboxexpand__checks { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.up-genboxexpand__confirm { padding: 8px 10px; }
.up-genboxexpand__blockedhint { color: hsl(var(--tone-error-strong)); font-size: 12px; font-weight: 600; }
.up-genboxexpand__empty { display: flex; flex-direction: column; align-items: center; gap: 7px; text-align: center; color: hsl(var(--muted-foreground)); font-size: 12px; padding: 50px 14px; }
@media (max-width: 1000px) { .up-genboxexpand__grid { grid-template-columns: 1fr; } }
@media (max-width: 430px) { .up-genboxexpand__presets { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
