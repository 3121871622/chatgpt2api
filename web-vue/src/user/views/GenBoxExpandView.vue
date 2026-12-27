<template>
  <div class="up-view up-genboxexpand">
    <PageHead eyebrow="GENBOX · OUTPAINT" title="GenBox 扩图">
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
        <div class="up-genboxexpand__options">
          <label>扩展方向
            <select v-model="direction" class="up-input"><option value="all">四周扩展</option><option value="horizontal">左右扩展</option><option value="vertical">上下扩展</option></select>
          </label>
          <label>扩展幅度
            <select v-model.number="percent" class="up-input"><option :value="10">10%</option><option :value="20">20%</option><option :value="30">30%</option><option :value="40">40%</option></select>
          </label>
        </div>
        <p class="up-field__hint">扩图后画布：{{ expandedWidth }} × {{ expandedHeight }} px（最多 2K 长边）</p>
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
          <button type="button" class="up-btn up-btn--primary" :disabled="running || !expandedFile || !modelAvailable" @click="generate"><UiIcon :name="running ? 'loader' : 'sparkles'" :size="16" />{{ running ? '正在扩图…' : '生成扩图' }}</button>
        </div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      </section>

      <section class="up-card up-genboxexpand__preview">
        <div class="up-sectionhead"><div><p class="up-kicker">OUTPAINT CANVAS</p><h2>扩展预览</h2></div></div>
        <div v-if="!previewUrl" class="up-genboxexpand__empty"><UiIcon name="image" :size="28" /><span>选好底图、方向和幅度后，这里会出现带扩展区域的画布。</span></div>
        <template v-else>
          <div class="up-genboxexpand__canvas"><img :src="previewUrl" alt="扩图画布预览" /></div>
          <p class="up-field__hint">中间是原图，外圈是新扩展出的区域（模糊背景只用于占位、提示模型补全）。</p>
          <div v-if="resultUrl" class="up-genboxexpand__result">
            <p class="up-kicker">RESULT</p>
            <img :src="resultUrl" alt="扩图结果" />
            <div class="up-genboxexpand__results">
              <button type="button" class="up-btn up-btn--sm up-btn--primary" @click="saveResult">存入媒体库</button>
              <a :href="resultUrl" target="_blank" rel="noopener noreferrer" class="up-btn up-btn--sm">打开结果原图</a>
            </div>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { priceText } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { toastSuccess } from '../toast'

const model = ref('')
const quality = ref('auto')
const direction = ref<'all' | 'horizontal' | 'vertical'>('all')
const percent = ref(20)
const prompt = ref('')
const sourceFile = ref<File | null>(null)
const sourcePreview = ref('')
const sourceName = ref('')
const sourceWidth = ref(0)
const sourceHeight = ref(0)
const previewUrl = ref('')
const expandedFile = ref<File | null>(null)
const expandedWidth = ref(0)
const expandedHeight = ref(0)
const resultUrl = ref('')
const running = ref(false)
const error = ref('')
let sourceObjectUrl = ''
let previewObjectUrl = ''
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

const targetSize = computed(() => {
  if (!sourceWidth.value || !sourceHeight.value) return { width: 0, height: 0 }
  const factor = 1 + (percent.value / 100) * 2
  let width = direction.value === 'vertical' ? sourceWidth.value : Math.round(sourceWidth.value * factor)
  let height = direction.value === 'horizontal' ? sourceHeight.value : Math.round(sourceHeight.value * factor)
  const scale = Math.min(1, 2048 / Math.max(width, height))
  width = Math.max(1, Math.round(width * scale))
  height = Math.max(1, Math.round(height * scale))
  return { width, height }
})

function drawExpanded(source: HTMLImageElement): Promise<{ file: File; url: string } | null> {
  const { width, height } = targetSize.value
  if (!width || !height) return Promise.resolve(null)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return Promise.resolve(null)
  // A soft background fills the new area so the edit model sees context
  // instead of a stark white border.
  ctx.save()
  ctx.filter = 'blur(24px)'
  const cover = Math.max(width / source.naturalWidth, height / source.naturalHeight)
  ctx.drawImage(source, (width - source.naturalWidth * cover) / 2, (height - source.naturalHeight * cover) / 2, source.naturalWidth * cover, source.naturalHeight * cover)
  ctx.restore()
  ctx.fillStyle = 'rgba(250, 245, 235, 0.16)'
  ctx.fillRect(0, 0, width, height)
  const scale = Math.min(1, width / source.naturalWidth, height / source.naturalHeight)
  const dw = Math.round(source.naturalWidth * scale)
  const dh = Math.round(source.naturalHeight * scale)
  ctx.drawImage(source, Math.round((width - dw) / 2), Math.round((height - dh) / 2), dw, dh)
  return new Promise((resolve) => {
    canvas.toBlob((blob) => {
      if (!blob) { resolve(null); return }
      resolve({ file: new File([blob], 'genbox-expand-canvas.png', { type: 'image/png' }), url: URL.createObjectURL(blob) })
    }, 'image/png')
  })
}

async function refreshExpanded(): Promise<void> {
  if (!sourcePreview.value) return
  const image = new Image()
  image.src = sourcePreview.value
  try { await image.decode() } catch { return }
  const built = await drawExpanded(image)
  if (!built) return
  if (previewObjectUrl) URL.revokeObjectURL(previewObjectUrl)
  previewObjectUrl = built.url
  previewUrl.value = built.url
  expandedFile.value = built.file
  expandedWidth.value = targetSize.value.width
  expandedHeight.value = targetSize.value.height
  resultUrl.value = ''
}

async function pickFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
  sourceObjectUrl = URL.createObjectURL(file)
  sourceFile.value = file
  sourcePreview.value = sourceObjectUrl
  sourceName.value = file.name
  error.value = ''
  const image = new Image()
  image.src = sourceObjectUrl
  try { await image.decode() } catch { return }
  sourceWidth.value = image.naturalWidth
  sourceHeight.value = image.naturalHeight
  await refreshExpanded()
}

watch([direction, percent], () => { void refreshExpanded() })

async function generate(): Promise<void> {
  if (running.value || !expandedFile.value) return
  if (!modelAvailable.value) { error.value = imageModelsEmptyMessage.value || '当前没有可用图像模型'; return }
  running.value = true
  error.value = ''
  resultUrl.value = ''
  try {
    const form = new FormData()
    form.append('prompt', `${prompt.value.trim() || '自然补全扩展区域'}\n\n请只把新增的扩展区域自然补全，保持原始图像区域的主体、构图和细节不变；不得出现边框、白边或重复画面。`)
    form.append('model', model.value)
    form.append('n', '1')
    form.append('quality', quality.value)
    form.append('response_format', 'url')
    form.append('images', expandedFile.value, expandedFile.value.name)
    const result = await workshopApi.edit(form)
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    resultUrl.value = images[0]
    toastSuccess('扩图完成')
  } catch (err) { error.value = errorMessage(err, '扩图失败，请稍后重试') }
  finally { running.value = false }
}

function saveResult(): void {
  if (!resultUrl.value) return
  const result = addGenBoxLibrary({ url: resultUrl.value, prompt: prompt.value.trim() || '扩图', model: model.value, source: 'edit' })
  toastSuccess(result === 'added' ? '已存入 GenBox 媒体库' : '这张图已在媒体库中')
}

onBeforeUnmount(() => {
  if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl)
  if (previewObjectUrl) URL.revokeObjectURL(previewObjectUrl)
})
</script>

<style scoped>
.up-genboxexpand__grid { display: grid; grid-template-columns: minmax(0, .9fr) minmax(0, 1.1fr); gap: 14px; align-items: start; }
.up-genboxexpand__form, .up-genboxexpand__preview { padding: 17px; display: flex; flex-direction: column; gap: 9px; }
.up-genboxexpand__source { min-height: 170px; border: 1px dashed hsl(var(--border)); border-radius: 10px; display: flex; align-items: center; justify-content: center; background: hsl(var(--muted) / .35); overflow: hidden; }
.up-genboxexpand__source img { max-width: 100%; max-height: 270px; object-fit: contain; display: block; }
.up-genboxexpand__placeholder { color: hsl(var(--muted-foreground)); display: flex; flex-direction: column; align-items: center; gap: 5px; font-size: 12px; }
.up-genboxexpand__pickrow { display: flex; align-items: center; gap: 8px; }
.up-genboxexpand__file { display: none; }
.up-genboxexpand__pick { cursor: pointer; }
.up-genboxexpand__options { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxexpand__options label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxexpand__foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.up-genboxexpand__canvas { border: 1px solid hsl(var(--border)); border-radius: 8px; overflow: hidden; background: hsl(var(--muted)); }
.up-genboxexpand__canvas img { width: 100%; max-height: 600px; object-fit: contain; display: block; }
.up-genboxexpand__result { display: flex; flex-direction: column; gap: 5px; margin-top: 4px; }
.up-genboxexpand__result img { width: 100%; max-height: 600px; object-fit: contain; border-radius: 8px; display: block; }
.up-genboxexpand__results { display: flex; gap: 6px; flex-wrap: wrap; }
.up-genboxexpand__empty { display: flex; flex-direction: column; align-items: center; gap: 7px; text-align: center; color: hsl(var(--muted-foreground)); font-size: 12px; padding: 50px 14px; }
@media (max-width: 1000px) { .up-genboxexpand__grid { grid-template-columns: 1fr; } }
</style>
