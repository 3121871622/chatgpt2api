<template>
  <div class="up-view up-genboxcutout">
    <PageHead eyebrow="图像工坊 · 抠图" title="图像工坊 · 抠图">
      <template #actions>
        <RouterLink to="/genbox" class="up-btn"><UiIcon name="arrow-left" :size="15" />多模型对比</RouterLink>
        <RouterLink to="/genbox/edit" class="up-btn">精准改图</RouterLink>
        <RouterLink to="/genbox/expand" class="up-btn">扩图</RouterLink>
      </template>
      浏览器本地纯色背景抠图：从图片四边向内泛洪，把与角落背景色相近的连续区域变透明；适合纯色/近似纯色背景，不消耗模型额度。
    </PageHead>

    <div class="up-genboxcutout__grid">
      <section class="up-card up-genboxcutout__panel">
        <div class="up-sectionhead"><div><p class="up-kicker">LOCAL CUTOUT</p><h2>选择图片与容差</h2></div><span class="up-field__hint">单张 ≤50MB</span></div>
        <div class="up-genboxcutout__source">
          <img v-if="sourcePreview" :src="sourcePreview" alt="待抠图原图" />
          <div v-else class="up-genboxcutout__placeholder"><UiIcon name="image" :size="28" /><span>还没有图片</span></div>
        </div>
        <div class="up-genboxcutout__pickrow">
          <label for="genbox-cutout-file" class="up-btn up-btn--sm up-genboxcutout__pick"><UiIcon name="image" :size="14" />选择图片</label>
          <input id="genbox-cutout-file" class="up-genboxcutout__file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" @change="pickFile" />
          <span class="up-field__hint">{{ sourceName || 'PNG / JPG / WebP / GIF' }}</span>
        </div>
        <div class="up-genboxcutout__controls">
          <label for="genbox-cutout-tolerance">背景容差：{{ tolerance }}</label>
          <input id="genbox-cutout-tolerance" v-model.number="tolerance" type="range" min="1" max="100" step="1" :disabled="!sourcePreview || processing" @change="runCutout" />
          <div class="up-genboxcutout__bgrow">
            <span class="up-field__hint">角落取样背景色</span>
            <span class="up-genboxcutout__swatch" :style="{ background: bgColor }"></span>
            <code>{{ bgColor || '—' }}</code>
          </div>
        </div>
        <p class="up-field__hint">从四周边缘向内做颜色相近的连续泛洪，并输出透明 PNG（长边最多 1024）。只适合纯色/渐变不强的背景；复杂背景需要 ONNX 抠图（尚未迁移）。</p>
        <div v-if="processing" class="up-field__hint"><UiIcon name="loader" :size="13" /> 正在本地抠图…</div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      </section>

      <section class="up-card up-genboxcutout__panel">
        <div class="up-sectionhead"><div><p class="up-kicker">RESULT · TRANSPARENT PNG</p><h2>透明结果</h2></div></div>
        <div class="up-genboxcutout__checker">
          <img v-if="resultUrl" :src="resultUrl" alt="抠图结果" />
          <div v-else class="up-genboxcutout__placeholder"><UiIcon name="sparkles" :size="28" /><span>选图后自动生成透明结果</span></div>
        </div>
        <div class="up-genboxcutout__resultrow">
          <span class="up-field__hint">{{ resultInfo }}</span>
          <a v-if="resultUrl" class="up-btn up-btn--sm up-btn--primary" :href="resultUrl" :download="downloadName">下载透明 PNG</a>
        </div>
        <div v-if="resultUrl" class="up-genboxcutout__reuse">
          <span class="up-genboxcutout__reuselabel">对透明结果继续</span>
          <GenBoxImageActions :url="resultUrl" />
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import GenBoxImageActions from '../components/genbox/GenBoxImageActions.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'

const MAX_SIDE = 1024
const tolerance = ref(30)
const sourcePreview = ref('')
const sourceName = ref('')
const resultUrl = ref('')
const resultInfo = ref('')
const bgColor = ref('')
const error = ref('')
const processing = ref(false)
let sourceObjectUrl = ''
let resultObjectUrl = ''
let runToken = 0
const downloadName = computed(() => `${(sourceName.value || 'image').replace(/\.[^.]+$/, '')}-cutout.png`)

function pickFile(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
  sourceObjectUrl = URL.createObjectURL(file)
  sourcePreview.value = sourceObjectUrl
  sourceName.value = file.name
  error.value = ''
  void runCutout()
}

function colorDistance(r: number, g: number, b: number, cr: number, cg: number, cb: number): number {
  return Math.sqrt((r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2)
}

async function runCutout(): Promise<void> {
  if (!sourcePreview.value) return
  const token = ++runToken
  processing.value = true
  error.value = ''
  try {
    const image = new Image()
    image.src = sourcePreview.value
    await image.decode()
    const scale = Math.min(1, MAX_SIDE / Math.max(image.naturalWidth, image.naturalHeight))
    const width = Math.max(1, Math.round(image.naturalWidth * scale))
    const height = Math.max(1, Math.round(image.naturalHeight * scale))
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    if (!ctx) throw new Error('当前浏览器不支持 Canvas 2D')
    ctx.drawImage(image, 0, 0, width, height)
    const pixels = ctx.getImageData(0, 0, width, height)
    const data = pixels.data
    const cornerIndexes = [0, (width - 1) * 4, (height - 1) * width * 4, ((height - 1) * width + width - 1) * 4]
    let cr = 0; let cg = 0; let cb = 0
    for (const index of cornerIndexes) { cr += data[index]; cg += data[index + 1]; cb += data[index + 2] }
    cr /= 4; cg /= 4; cb /= 4
    bgColor.value = `rgb(${Math.round(cr)} ${Math.round(cg)} ${Math.round(cb)})`
    const threshold = tolerance.value * 2.1
    const total = width * height
    const queue = new Uint32Array(total)
    let head = 0; let tail = 0
    const consider = (index: number): void => {
      const p = index * 4
      if (data[p + 3] === 0) return
      if (colorDistance(data[p], data[p + 1], data[p + 2], cr, cg, cb) > threshold) return
      data[p + 3] = 0
      queue[tail++] = index
    }
    for (let x = 0; x < width; x += 1) { consider(x); consider((height - 1) * width + x) }
    for (let y = 0; y < height; y += 1) { consider(y * width); consider(y * width + width - 1) }
    while (head < tail) {
      const index = queue[head++]
      const x = index % width
      const y = Math.floor(index / width)
      if (x > 0) consider(index - 1)
      if (x < width - 1) consider(index + 1)
      if (y > 0) consider(index - width)
      if (y < height - 1) consider(index + width)
    }
    if (token !== runToken) return
    ctx.putImageData(pixels, 0, 0)
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (!blob || token !== runToken) return
    if (resultObjectUrl) URL.revokeObjectURL(resultObjectUrl)
    resultObjectUrl = URL.createObjectURL(blob)
    resultUrl.value = resultObjectUrl
    resultInfo.value = `${width}×${height} · 去除 ${Math.round((tail / total) * 100)}% 边缘背景`
  } catch (err) {
    error.value = err instanceof Error ? err.message : '本地抠图失败'
  } finally {
    if (token === runToken) processing.value = false
  }
}

onBeforeUnmount(() => {
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
  if (resultObjectUrl) URL.revokeObjectURL(resultObjectUrl)
})
</script>

<style scoped>
.up-genboxcutout__grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; align-items: start; }
.up-genboxcutout__panel { padding: 17px; display: flex; flex-direction: column; gap: 9px; }
.up-genboxcutout__source { min-height: 180px; border: 1px dashed hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .35); display: flex; align-items: center; justify-content: center; overflow: hidden; }
.up-genboxcutout__source img { max-width: 100%; max-height: 320px; object-fit: contain; display: block; }
.up-genboxcutout__placeholder { display: flex; flex-direction: column; align-items: center; gap: 6px; color: hsl(var(--muted-foreground)); font-size: 12px; padding: 40px 12px; text-align: center; }
.up-genboxcutout__pickrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.up-genboxcutout__pickrow .up-field__hint { min-width: 0; overflow-wrap: anywhere; }
.up-genboxcutout__file { display: none; }
.up-genboxcutout__pick { cursor: pointer; }
.up-genboxcutout__controls { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxcutout__bgrow { display: flex; align-items: center; gap: 6px; margin-top: 3px; }
.up-genboxcutout__swatch { width: 18px; height: 18px; border-radius: 4px; border: 1px solid hsl(var(--border)); }
.up-genboxcutout__checker { min-height: 320px; border: 1px solid hsl(var(--border)); border-radius: 10px; display: flex; align-items: center; justify-content: center; overflow: hidden; background-color: #e5e7eb; background-image: linear-gradient(45deg, #cbd5e1 25%, transparent 25%), linear-gradient(-45deg, #cbd5e1 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #cbd5e1 75%), linear-gradient(-45deg, transparent 75%, #cbd5e1 75%); background-size: 18px 18px; background-position: 0 0, 0 9px, 9px -9px, -9px 0px; }
.up-genboxcutout__checker img { max-width: 100%; max-height: 560px; object-fit: contain; display: block; }
.up-genboxcutout__resultrow { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxcutout__reuse { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding-top: 7px; border-top: 1px dashed hsl(var(--border)); }
.up-genboxcutout__reuselabel { color: hsl(var(--muted-foreground)); font-size: 11px; }
@media (max-width: 1000px) { .up-genboxcutout__grid { grid-template-columns: 1fr; } }
</style>
