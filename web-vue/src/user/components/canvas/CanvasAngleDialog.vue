<template>
  <AppDialog
    :open="true"
    title="AI 多角度"
    eyebrow="CANVAS · IMAGE ANGLE"
    width="860px"
    :closable="!submitting"
    @close="requestClose"
  >
    <div class="up-canvasangle">
      <p class="up-field__hint">
        左侧只预览方向，结果会基于当前主图重新生成。只有点「AI 生成」才会调用图像编辑模型并按当前账号余额计费；取消 / Esc 不会改动画布，也不会发起请求。
      </p>

      <div class="up-canvasangle__layout">
        <div class="up-canvasangle__view">
          <div class="up-canvasangle__stage" role="img" :aria-label="previewLabel">
            <img
              :src="source"
              alt="当前主图的多角度预览"
              draggable="false"
              :style="{ transform: previewTransform }"
              @load="imageFailed = false"
              @error="imageFailed = true"
            />
          </div>
          <p v-if="imageFailed" class="up-canvasangle__error" role="alert">
            预览加载失败，但仍会使用当前主图地址生成；请确认图片仍可访问，或关闭后重新打开。
          </p>
          <div class="up-canvasangle__viewfoot">
            <span v-if="title" class="up-canvasangle__sourcetitle">来源节点：{{ title }}</span>
            <button type="button" class="up-btn up-btn--sm" :disabled="submitting" @click="resetParams">
              <UiIcon name="refresh" :size="14" />重置
            </button>
          </div>
          <p class="up-canvasangle__hint">CSS 3D 只示意拍摄方向；最终结果会由模型基于原图重新生成，而不是对当前图片做透视变形。</p>
        </div>

        <aside class="up-canvasangle__side" aria-label="多角度参数">
          <div class="up-canvasangle__slider">
            <div class="up-canvasangle__sliderhead">
              <label for="canvas-angle-horizontal">左右角度</label>
              <output for="canvas-angle-horizontal">{{ horizontalDisplay }}</output>
            </div>
            <input
              id="canvas-angle-horizontal"
              type="range"
              min="-60"
              max="60"
              step="1"
              :value="params.horizontalAngle"
              aria-label="左右角度"
              :aria-valuetext="horizontalAria"
              :disabled="submitting"
              @input="setAngle('horizontalAngle', $event)"
            />
          </div>

          <div class="up-canvasangle__slider">
            <div class="up-canvasangle__sliderhead">
              <label for="canvas-angle-pitch">俯仰角度</label>
              <output for="canvas-angle-pitch">{{ pitchDisplay }}</output>
            </div>
            <input
              id="canvas-angle-pitch"
              type="range"
              min="-45"
              max="45"
              step="1"
              :value="params.pitchAngle"
              aria-label="俯仰角度"
              :aria-valuetext="pitchAria"
              :disabled="submitting"
              @input="setAngle('pitchAngle', $event)"
            />
          </div>

          <div class="up-canvasangle__slider">
            <div class="up-canvasangle__sliderhead">
              <label for="canvas-angle-distance">镜头距离</label>
              <output for="canvas-angle-distance">{{ distanceDisplay }}</output>
            </div>
            <input
              id="canvas-angle-distance"
              type="range"
              min="1"
              max="10"
              step="0.1"
              :value="params.cameraDistance"
              aria-label="镜头距离"
              :aria-valuetext="distanceAria"
              :disabled="submitting"
              @input="setAngle('cameraDistance', $event)"
            />
          </div>

          <div class="up-canvasangle__row">
            <span id="canvas-angle-lens-label" class="up-canvasangle__rowlabel">镜头</span>
            <div class="up-canvasangle__segments" role="group" aria-labelledby="canvas-angle-lens-label">
              <button
                type="button"
                :class="{ 'is-active': !params.wideAngle }"
                :aria-pressed="!params.wideAngle"
                :disabled="submitting"
                @click="setWideAngle(false)"
              >标准</button>
              <button
                type="button"
                :class="{ 'is-active': params.wideAngle }"
                :aria-pressed="params.wideAngle"
                :disabled="submitting"
                @click="setWideAngle(true)"
              >广角</button>
            </div>
            <span class="up-canvasangle__rowvalue">{{ params.wideAngle ? '广角镜头' : '标准镜头' }}</span>
          </div>
        </aside>
      </div>

      <div class="up-canvasangle__settings">
        <div class="up-canvasangle__setting">
          <label for="canvas-angle-model">生成模型</label>
          <select id="canvas-angle-model" v-model="model" :disabled="submitting || modelsLoading || !models.length">
            <option v-for="item in models" :key="item.model" :value="item.model">
              {{ item.display_name || item.model }} · {{ priceText(item) }}
            </option>
          </select>
        </div>
        <div class="up-canvasangle__setting">
          <label for="canvas-angle-size">输出尺寸</label>
          <select id="canvas-angle-size" v-model="size" :disabled="submitting || modelsLoading || !selectedModel">
            <option v-for="option in sizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </div>
        <div class="up-canvasangle__fixed">
          <span>输出 1 张</span>
          <span>质量 自动（auto）</span>
        </div>
      </div>

      <p v-if="modelsLoading" class="up-canvasangle__hint" role="status">正在读取图像编辑模型…</p>
      <p v-else-if="modelsError" class="up-canvasangle__error" role="alert">
        {{ modelsError }}
        <button type="button" class="up-btn up-btn--sm" @click="loadModels">重新加载模型</button>
      </p>
      <p v-if="priceHint" class="up-canvasangle__price">{{ priceHint }}</p>
      <p class="up-canvasangle__wallet">
        <span>使用当前账号余额，按次计费；失败不扣费。</span>
        <span v-if="balanceLoading">正在读取余额…</span>
        <span v-else-if="balanceCents !== null">当前可用余额 {{ formatMoney(balanceCents) }}</span>
        <span v-else>余额读取失败，以钱包页为准</span>
      </p>
      <p v-if="error" class="up-canvasangle__error" role="alert">
        {{ error }} 本次不会自动重试，也不会写入画布；可调整参数后再次点击「AI 生成」。
      </p>
      <details class="up-canvasangle__prompt">
        <summary>本次提示词（随参数变化，会自动带上）</summary>
        <p>{{ prompt }}</p>
      </details>
    </div>

    <template #footer>
      <button type="button" class="up-btn" :disabled="submitting" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="!canGenerate" :aria-busy="submitting" @click="generate">
        <UiIcon v-if="submitting" name="loader" :size="14" />{{ submitting ? '生成中…' : 'AI 生成' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { billingApi, errorMessage, workshopApi } from '../../api'
import { creativeCatalogEmptyMessage, ensureCreativeCatalog } from '../../composables/useCreativeCatalog'
import { normalizeModelCapabilities } from '../../composables/useModelCapabilities'
import { effectivePriceCents, formatMoney, priceIsFree, priceText, priceUnitShort } from '../../format'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import {
  CANVAS_ANGLE_DEFAULTS,
  anglePreviewTransform,
  angleSourceProblem,
  angleValueText,
  buildAngleLabel,
  buildAnglePrompt,
  normalizeImageAngleParams,
} from '../../canvas/angle'
import type { CanvasAngleResult, ImageAngleParams } from '../../canvas/angle'
import { captureDialogFocusReturn } from '../../canvas/dialogFocusReturn'
import type { CreativeCatalogItem } from '../../types'

const props = defineProps<{
  source: string
  title?: string
}>()

const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: CanvasAngleResult): void
}>()

// QA256 P2-1: the parent unmounts this wrapper with v-if, so AppDialog never
// sees open go true -> false; capture the trigger now and hand focus back on
// unmount. No lifecycle / request behaviour changes.
const focusReturn = captureDialogFocusReturn()

const params = ref<ImageAngleParams>({ ...CANVAS_ANGLE_DEFAULTS })
const model = ref('')
const size = ref('')
const models = ref<CreativeCatalogItem[]>([])
const modelsLoading = ref(true)
const modelsError = ref('')
const balanceCents = ref<number | null>(null)
const balanceLoading = ref(true)
const submitting = ref(false)
const error = ref('')
const imageFailed = ref(false)

let disposed = false
let submitRun = 0

const horizontalAria = computed(() => angleValueText('horizontal', params.value.horizontalAngle))
const pitchAria = computed(() => angleValueText('pitch', params.value.pitchAngle))
const distanceAria = computed(() => angleValueText('distance', params.value.cameraDistance))
const horizontalDisplay = computed(() => `${params.value.horizontalAngle}°`)
const pitchDisplay = computed(() => `${params.value.pitchAngle}°`)
const distanceDisplay = computed(() => params.value.cameraDistance.toFixed(1))
const previewTransform = computed(() => anglePreviewTransform(params.value))
const previewLabel = computed(() => `多角度预览：${buildAngleLabel(params.value)}`)
const prompt = computed(() => buildAnglePrompt(params.value))

const selectedModel = computed(() => models.value.find((item) => item.model === model.value) || null)
const sizeOptions = computed(() => normalizeModelCapabilities(selectedModel.value?.capabilities).size_options)

const priceHint = computed(() => {
  const item = selectedModel.value
  if (!item) return ''
  if (priceIsFree(item)) return '当前模型免费，本次不产生模型费用。'
  const cents = effectivePriceCents(item)
  if (item.unit === 'image') {
    return `本次约 ${formatMoney(cents)}（1 张 × ${formatMoney(cents)} / 张，按当前单价，实际以调用账单为准）。`
  }
  if (item.unit === 'token') {
    return `该模型按 token 用量计费（${priceText(item)}），生成前无法精确预估，实际以调用账单为准。`
  }
  return `按 ${priceUnitShort(item.unit)} 计费（${priceText(item)}），实际以调用账单为准。`
})

const canGenerate = computed(() => !submitting.value
  && !modelsLoading.value
  && !modelsError.value
  && !!props.source
  && !!selectedModel.value)

watch([model, models], () => {
  const options = sizeOptions.value
  if (!options.some((option) => option.value === size.value)) size.value = options[0]?.value ?? ''
})

function setAngle(kind: 'horizontalAngle' | 'pitchAngle' | 'cameraDistance', event: Event): void {
  if (submitting.value) return
  const next = { ...params.value }
  next[kind] = Number((event.target as HTMLInputElement).value)
  params.value = normalizeImageAngleParams(next)
  error.value = ''
}

function setWideAngle(wide: boolean): void {
  if (submitting.value) return
  params.value = normalizeImageAngleParams({ ...params.value, wideAngle: wide })
  error.value = ''
}

function resetParams(): void {
  if (submitting.value) return
  params.value = { ...CANVAS_ANGLE_DEFAULTS }
  error.value = ''
}

async function loadBalance(): Promise<void> {
  balanceLoading.value = true
  try {
    const summary = await billingApi.summary()
    if (disposed) return
    const cents = Number(summary.wallet?.balance_cents)
    balanceCents.value = Number.isFinite(cents) ? cents : null
  } catch {
    if (disposed) return
    balanceCents.value = null
  } finally {
    if (!disposed) balanceLoading.value = false
  }
}

async function loadModels(): Promise<void> {
  if (submitting.value) return
  modelsLoading.value = true
  modelsError.value = ''
  const previous = model.value
  try {
    const items = (await ensureCreativeCatalog('image.edit')).filter((item) => item.callable !== false)
    if (disposed) return
    models.value = items
    if (!items.length) {
      modelsError.value = creativeCatalogEmptyMessage('image.edit')
      return
    }
    model.value = previous && items.some((item) => item.model === previous) ? previous : items[0].model
  } catch (err) {
    if (disposed) return
    modelsError.value = errorMessage(err, '图像编辑模型目录加载失败，请稍后重试')
  } finally {
    if (!disposed) modelsLoading.value = false
  }
}

function requestClose(): void {
  if (!submitting.value) emit('close')
}

async function generate(): Promise<void> {
  if (submitting.value || disposed) return
  error.value = ''
  const next = normalizeImageAngleParams(params.value)
  params.value = next
  const item = models.value.find((entry) => entry.model === model.value)
  if (!item || item.callable === false) {
    error.value = '请选择可用的图像编辑模型'
    return
  }
  const options = normalizeModelCapabilities(item.capabilities).size_options
  if (size.value && !options.some((option) => option.value === size.value)) {
    error.value = '当前尺寸不被所选模型支持，请重新选择'
    return
  }
  const sourceIssue = angleSourceProblem(props.source, window.location.origin)
  if (sourceIssue) {
    error.value = sourceIssue
    return
  }
  const snapshot = {
    params: next,
    prompt: buildAnglePrompt(next),
    model: model.value,
    size: size.value,
  }
  const run = ++submitRun
  submitting.value = true
  try {
    // The ONLY paid step. One explicit click = one request; nothing is retried here.
    const result = await workshopApi.editByUrl({
      prompt: snapshot.prompt,
      model: snapshot.model,
      n: 1,
      size: snapshot.size || null,
      quality: 'auto',
      image_url: props.source,
    })
    if (disposed || run !== submitRun) return
    const images = (result.data || [])
      .map((entry) => ({
        url: String(entry?.url || ''),
        width: Number(entry?.width) > 0 ? Number(entry?.width) : undefined,
        height: Number(entry?.height) > 0 ? Number(entry?.height) : undefined,
      }))
      .filter((entry) => entry.url)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    emit('apply', {
      params: snapshot.params,
      prompt: snapshot.prompt,
      model: snapshot.model,
      size: snapshot.size,
      quality: 'auto',
      sourceUrl: props.source,
      // n=1: use only the first reply image even if the upstream returned more.
      images: [images[0]],
    })
  } catch (err) {
    if (disposed || run !== submitRun) return
    error.value = errorMessage(err, '多角度生成失败，请稍后重试')
  } finally {
    if (run === submitRun) submitting.value = false
  }
}

onMounted(() => {
  void loadModels()
  void loadBalance()
})

onBeforeUnmount(() => {
  disposed = true
  submitRun += 1
  focusReturn.restore()
})
</script>

<style scoped>
.up-canvasangle { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.up-canvasangle__layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; align-items: start; }
.up-canvasangle__view { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.up-canvasangle__stage { position: relative; display: flex; align-items: center; justify-content: center; min-height: 300px; padding: 26px 16px; box-sizing: border-box; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 12px; background: radial-gradient(circle at 50% 42%, hsl(var(--primary) / .12), transparent 62%), hsl(var(--muted) / .22); }
.up-canvasangle__stage img { display: block; width: auto; height: auto; max-width: min(260px, 82%); max-height: 260px; border-radius: 14px; box-shadow: hsl(var(--foreground) / .28) 0 22px 40px -18px; transform-origin: center center; transition: transform .16s ease; will-change: transform; user-select: none; -webkit-user-drag: none; }
.up-canvasangle__viewfoot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-canvasangle__sourcetitle { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvasangle__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-canvasangle__side { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.up-canvasangle__slider { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.up-canvasangle__sliderhead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.up-canvasangle__sliderhead label { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-canvasangle__sliderhead output { flex: none; color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
.up-canvasangle__slider input[type="range"] { width: 100%; min-width: 0; margin: 0; accent-color: hsl(var(--primary)); cursor: pointer; }
.up-canvasangle__row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.up-canvasangle__rowlabel { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-canvasangle__segments { display: inline-flex; padding: 2px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--muted) / .35); }
.up-canvasangle__segments button { min-height: 30px; padding: 0 12px; border: 0; border-radius: 5px; background: transparent; color: hsl(var(--muted-foreground)); font: inherit; font-size: 12px; cursor: pointer; }
.up-canvasangle__segments button.is-active { background: hsl(var(--card)); color: hsl(var(--foreground)); box-shadow: 0 1px 4px hsl(var(--foreground) / .08); }
.up-canvasangle__segments button:disabled { opacity: .55; cursor: default; }
.up-canvasangle__rowvalue { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvasangle__settings { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) auto; gap: 10px; align-items: end; }
.up-canvasangle__setting { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.up-canvasangle__setting label { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvasangle__setting select { width: 100%; min-width: 0; min-height: 34px; padding: 0 7px; box-sizing: border-box; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; }
.up-canvasangle__setting select:disabled { opacity: .55; }
.up-canvasangle__fixed { display: flex; flex-direction: column; gap: 3px; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; white-space: nowrap; }
.up-canvasangle__price { margin: 0; color: hsl(var(--foreground)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-canvasangle__wallet { display: flex; flex-wrap: wrap; gap: 2px 10px; margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-canvasangle__error { margin: 0; padding: 7px 9px; border-radius: 6px; background: hsl(var(--destructive) / .08); color: hsl(var(--destructive)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-canvasangle__error .up-btn { min-height: 26px; margin-left: 4px; }
.up-canvasangle__prompt { min-width: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-canvasangle__prompt summary { cursor: pointer; }
.up-canvasangle__prompt summary:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; border-radius: 3px; }
.up-canvasangle__prompt p { margin: 5px 0 0; padding: 7px 9px; border: 1px solid hsl(var(--border)); border-radius: 6px; background: hsl(var(--muted) / .25); color: hsl(var(--foreground)); overflow-wrap: anywhere; }
@media (max-width: 760px) {
  .up-canvasangle { gap: 10px; }
  .up-canvasangle__layout { grid-template-columns: 1fr; gap: 10px; }
  .up-canvasangle__stage { min-height: 200px; padding: 18px 12px; }
  .up-canvasangle__stage img { max-height: 200px; }
  .up-canvasangle__slider input[type="range"] { min-height: 28px; }
  .up-canvasangle__segments button { min-height: 36px; padding: 0 16px; }
  .up-canvasangle__settings { grid-template-columns: 1fr; }
  .up-canvasangle__fixed { flex-direction: row; gap: 10px; }
}
</style>
