<template>
  <AppDialog :open="true" title="旋转 / 翻转底图" eyebrow="GENBOX · LOCAL TRANSFORM" width="640px" :closable="!busy" @close="requestClose">
    <div class="up-genboxtransform">
      <p class="up-field__hint">顺时针 90° 后宽高互换。每点一次只在本地生成新预览，可连续变换；点「应用到底图」后才会替换当前底图，取消不改动。不调用模型、不扣费。</p>

      <div class="up-genboxtransform__viewport">
        <img
          v-if="!loadError"
          ref="imgEl"
          :src="preview"
          alt="旋转 / 翻转预览"
          draggable="false"
          @load="onPreviewLoad"
          @error="onPreviewError"
        />
        <div v-else class="up-genboxtransform__loading"><UiIcon name="image" :size="20" /><span>预览加载失败</span></div>
        <div v-if="!ready && !loadError" class="up-genboxtransform__loading"><UiIcon name="loader" :size="18" /><span>正在读取图片…</span></div>
      </div>

      <p class="up-genboxtransform__dims" aria-live="polite">
        原图 <strong>{{ originalSize.width }} × {{ originalSize.height }} px</strong>
        <span aria-hidden="true">→</span>
        当前 <strong>{{ currentSize.width }} × {{ currentSize.height }} px</strong>
        <span v-if="steps.length">· 已做 {{ stepsLabel }}</span>
      </p>

      <div class="up-genboxtransform__actions" role="group" aria-label="本地旋转与翻转">
        <button
          v-for="action in LOCAL_TRANSFORMS"
          :key="action.id"
          type="button"
          class="up-btn up-btn--sm"
          :disabled="busy || !ready"
          @click="applyTransform(action.id)"
        >{{ action.label }}</button>
        <button type="button" class="up-btn up-btn--sm" :disabled="busy || !steps.length" @click="resetPreview">重置</button>
      </div>

      <div v-if="loadError" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ loadError }}</div></div>
      <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      <p class="up-field__hint">结果以无损 PNG 导出。单边超过 {{ LOCAL_IMAGE_MAX_SIDE }} px 或约 3350 万像素的图片会按比例缩小；GIF 只处理当前帧。</p>
    </div>
    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="busy || !ready || !steps.length" @click="commit">
        <UiIcon :name="busy ? 'loader' : 'check'" :size="15" />{{ busy ? '正在处理…' : '应用到底图' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import {
  LOCAL_IMAGE_MAX_SIDE,
  LOCAL_TRANSFORMS,
  LOCAL_TRANSFORM_LABELS,
  fitImageSize,
  transformDrawPlan,
  transformedSize,
  type LocalImageEditResult,
  type LocalTransform,
  type Size,
} from './genboxImageOps'

const props = defineProps<{ source: string }>()
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: LocalImageEditResult): void
}>()

const imgEl = ref<HTMLImageElement | null>(null)
const preview = ref(props.source)
const tempUrls = new Set<string>()
const originalSize = ref<Size>({ width: 0, height: 0 })
const currentSize = ref<Size>({ width: 0, height: 0 })
const originalCaptured = ref(false)
const steps = ref<LocalTransform[]>([])
const currentBlob = ref<Blob | null>(null)
const busy = ref(false)
const ready = ref(false)
const loadError = ref('')
const error = ref('')

const stepsLabel = computed(() => steps.value.map((step) => LOCAL_TRANSFORM_LABELS[step]).join(' + '))

function requestClose(): void {
  if (!busy.value) emit('close')
}

function onPreviewLoad(event: Event): void {
  const img = event.target as HTMLImageElement
  if (!img.naturalWidth || !img.naturalHeight) return
  currentSize.value = { width: img.naturalWidth, height: img.naturalHeight }
  if (!originalCaptured.value) {
    originalSize.value = { ...currentSize.value }
    originalCaptured.value = true
  }
  ready.value = true
  loadError.value = ''
}

function onPreviewError(): void {
  ready.value = false
  loadError.value = '图片无法读取：地址可能已失效，或该图片不允许跨域读取（本工具需要读取像素）。'
}

function releaseTempUrls(): void {
  for (const url of tempUrls) URL.revokeObjectURL(url)
  tempUrls.clear()
}

function resetPreview(): void {
  if (busy.value) return
  releaseTempUrls()
  preview.value = props.source
  steps.value = []
  currentBlob.value = null
  currentSize.value = { ...originalSize.value }
  ready.value = false
  loadError.value = ''
  error.value = ''
}

function localEditError(err: unknown, fallback: string): string {
  if (err instanceof DOMException && err.name === 'SecurityError') {
    return '图片受跨域限制，浏览器不允许读取像素；请改用本站上传或生成的图片。'
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}

function canvasToBlob(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'))
}

async function applyTransform(kind: LocalTransform): Promise<void> {
  if (busy.value || !ready.value) return
  const image = imgEl.value
  if (!image || !image.naturalWidth || !image.naturalHeight) { error.value = '图片尚未加载完成'; return }
  busy.value = true
  error.value = ''
  try {
    const source = { width: image.naturalWidth, height: image.naturalHeight }
    const target = transformedSize(source, kind)
    const out = fitImageSize(target.width, target.height)
    const canvas = document.createElement('canvas')
    canvas.width = out.width
    canvas.height = out.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('当前浏览器无法创建画布，旋转 / 翻转失败')
    const plan = transformDrawPlan(kind, out)
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.save()
    ctx.translate(plan.translateX, plan.translateY)
    ctx.rotate((plan.rotateDeg * Math.PI) / 180)
    ctx.scale(plan.scaleX, plan.scaleY)
    ctx.drawImage(image, 0, 0, plan.drawWidth, plan.drawHeight)
    ctx.restore()
    const blob = await canvasToBlob(canvas)
    if (!blob) throw new Error('当前浏览器无法导出变换结果，请重试或更换浏览器')
    const url = URL.createObjectURL(blob)
    tempUrls.add(url)
    const previous = preview.value
    preview.value = url
    if (previous !== props.source && tempUrls.has(previous)) {
      URL.revokeObjectURL(previous)
      tempUrls.delete(previous)
    }
    currentBlob.value = blob
    currentSize.value = out
    steps.value = [...steps.value, kind]
    ready.value = false
  } catch (err) {
    error.value = localEditError(err, '本地旋转 / 翻转失败，请重试')
  } finally {
    busy.value = false
  }
}

function commit(): void {
  if (busy.value || !ready.value || !currentBlob.value || !steps.value.length) return
  const file = new File([currentBlob.value], `genbox-${steps.value.join('-')}.png`, { type: 'image/png' })
  emit('apply', {
    file,
    width: currentSize.value.width,
    height: currentSize.value.height,
    action: `旋转 / 翻转（${stepsLabel.value}）`,
  })
}

onBeforeUnmount(releaseTempUrls)
</script>

<style scoped>
.up-genboxtransform { display: flex; flex-direction: column; gap: 10px; }
.up-genboxtransform__viewport { position: relative; display: flex; justify-content: center; align-items: center; min-height: 160px; padding: 8px; border-radius: 8px; background: hsl(var(--muted) / .35); }
.up-genboxtransform__viewport img { display: block; width: auto; height: auto; max-width: 100%; max-height: min(46vh, 360px); object-fit: contain; border-radius: 5px; -webkit-user-drag: none; }
.up-genboxtransform__loading { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; gap: 6px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genboxtransform__dims { margin: 0; display: flex; flex-wrap: wrap; gap: 3px 6px; align-items: baseline; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxtransform__dims strong { color: hsl(var(--foreground)); font-variant-numeric: tabular-nums; }
.up-genboxtransform__actions { display: flex; flex-wrap: wrap; gap: 6px; }
@media (max-width: 640px) {
  .up-genboxtransform__viewport img { max-height: 34vh; }
  .up-genboxtransform__actions .up-btn { flex: 1 1 calc(50% - 6px); justify-content: center; }
}
</style>
