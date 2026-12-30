<template>
  <div class="up-view up-createview">
    <PageHead eyebrow="CREATIVE CREATE" :title="fromItem ? '从作品开始创作' : '开始创作'">
      <template #actions>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />返回创意工坊</RouterLink>
      </template>
      简单模式：提示词已为你填好；图片编辑作品需先上传参考图，选模型后点「生成」。想连续编辑请到「无限画布」，对话创作请到「对话画师 · 智能体工作台」。
    </PageHead>

    <div v-if="fromError" class="up-alert up-alert--warning up-mb16" role="status">
      <UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ fromError }}</div>
    </div>

    <div class="up-creategrid">
      <section class="up-card up-createform">
        <div v-if="fromItem" class="up-createfrom">
          <img v-if="fromItem.cover_url && !fromCoverBroken" :src="fromItem.cover_url" :alt="fromItem.title" @error="fromCoverBroken = true" />
          <div>
            <p class="up-kicker">FROM WORKSHOP</p>
            <strong>{{ fromItem.title }}</strong>
            <span>来自 {{ fromItem.source_name || '创意工坊' }}<template v-if="fromItem.author"> · {{ fromItem.author }}</template></span>
          </div>
        </div>

        <div class="up-field">
          <label for="workshop-prompt">提示词 <span class="up-required">*</span></label>
          <textarea id="workshop-prompt" v-model="prompt" class="up-textarea up-createform__prompt" rows="9" maxlength="50000" placeholder="描述你想生成的画面，例如：清晨海边的玻璃小屋，暖色阳光，电影感，超清细节"></textarea>
          <p class="up-field__hint">{{ prompt.trim().length }} 字符 · 生成前会检查内容合规</p>
        </div>

        <div
          v-if="isEdit"
          class="up-createupload"
          :class="{ 'is-dragging': referenceDragging }"
          @dragenter.prevent="onReferenceDragEnter"
          @dragover.prevent="onReferenceDragOver"
          @dragleave.prevent="onReferenceDragLeave"
          @drop.prevent="onReferenceDrop"
        >
          <div class="up-createupload__head">
            <div class="up-createupload__copy">
              <p class="up-createupload__label">参考图 <span class="up-required">*</span> <small>{{ referenceFiles.length }}/10</small></p>
              <p class="up-field__hint">拖拽图片到这里，或点右上角「选择图片」；最多 10 张，单张不超过 50MB。</p>
            </div>
            <label v-if="referenceFiles.length < MAX_REFERENCE_FILES" for="workshop-reference-input" class="up-btn up-btn--sm up-createupload__pick">
              <UiIcon name="image" :size="14" />选择图片
            </label>
            <input id="workshop-reference-input" class="up-createupload__file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple :disabled="referenceFiles.length >= MAX_REFERENCE_FILES" @change="addReferenceFiles" />
          </div>
          <div v-if="referencePreviews.length" class="up-createupload__previews">
            <figure v-for="(url, index) in referencePreviews" :key="url" class="up-createupload__preview">
              <img :src="url" :alt="`参考图 ${index + 1}`" />
              <figcaption>{{ referenceFiles[index]?.name || `参考图 ${index + 1}` }}</figcaption>
              <button type="button" class="up-linkbtn up-createupload__remove" @click="removeReference(index)">移除</button>
            </figure>
          </div>
          <p v-else class="up-createupload__empty">还没有参考图，拖拽图片到这里，或点右上角「选择图片」上传要编辑的图片。</p>
          <p v-if="referenceFiles.length && referenceFiles.length < MAX_REFERENCE_FILES" class="up-createupload__drop">拖拽图片到此处继续添加（最多 10 张）</p>
        </div>

        <CreativeGroupSelect />
        <div v-if="imageModels.length" class="up-field up-createform__modelfield">
          <label for="workshop-model" class="up-label">生成模型 <span class="up-required">*</span></label>
          <select id="workshop-model" v-model="model" class="up-input">
            <option v-for="m in imageModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option>
          </select>
        </div>
        <p v-else-if="modelsLoading" class="up-field__hint">正在读取当前操作可用的图像模型…</p>
        <p v-else-if="modelsError" class="up-field__hint">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></p>
        <p v-else-if="modelsLoaded" class="up-field__hint">{{ modelsEmptyMessage }}</p>

        <details class="up-createadvanced">
          <summary>更多设置</summary>
          <div class="up-createadvanced__grid">
            <div class="up-field">
              <label for="workshop-size">尺寸</label>
              <select id="workshop-size" v-model="size" class="up-input">
                <option v-for="option in sizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
              </select>
            </div>
            <div class="up-field">
              <label for="workshop-count">生成张数</label>
              <select id="workshop-count" v-model.number="count" class="up-input">
                <option v-for="n in countOptions" :key="n" :value="n">{{ n }} 张</option>
              </select>
            </div>
            <div class="up-field">
              <label for="workshop-quality">质量</label>
              <select id="workshop-quality" v-model="quality" class="up-input">
                <option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option>
              </select>
            </div>
          </div>
        </details>

        <div v-if="generateError" class="up-alert up-alert--warning up-createform__error" role="alert">
          <UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ generateError }}</div>
        </div>

        <div class="up-createform__footer">
          <span class="up-field__hint">使用当前账号余额计费，失败不扣费。</span>
          <button type="button" class="up-btn up-btn--primary up-createform__submit" :disabled="generating || !prompt.trim() || !modelAvailable || (isEdit && !referenceFiles.length)" :title="isEdit && !referenceFiles.length ? '请先上传参考图' : ''" @click="generate">
            <UiIcon :name="generating ? 'loader' : 'sparkles'" :size="16" />{{ generating ? '正在生成…' : '生成' }}
          </button>
        </div>
      </section>

      <section class="up-card up-createresults" aria-label="生成结果">
        <div class="up-sectionhead">
          <div><p class="up-kicker">YOUR RESULTS</p><h2>生成结果</h2></div>
          <button v-if="resultImages.length" type="button" class="up-btn up-btn--sm" @click="generate"><UiIcon name="refresh" :size="14" />再生成一次</button>
        </div>
        <div v-if="generating" class="up-createresult-loading" role="status">
          <UiIcon name="loader" :size="22" />
          <strong>正在为你创作</strong>
          <span>图像生成通常需要几十秒，请保持页面打开；离开页面不会影响生成结果。</span>
        </div>
        <div v-else-if="resultImages.length" class="up-createresult-grid">
          <figure v-for="(image, index) in resultImages" :key="index" class="up-createresult">
            <img :src="image.url" :alt="`生成结果 ${index + 1}`" />
            <figcaption>
              <span>结果 {{ index + 1 }}</span>
              <a :href="image.url" target="_blank" rel="noopener noreferrer" class="up-link">新窗口打开</a>
            </figcaption>
          </figure>
        </div>
        <StateBox v-else title="还没有生成结果" message="写好提示词、选好模型后点「生成」，结果会出现在这里。" tone="muted">
          <span class="up-createresult-emptyart"><UiIcon name="image" :size="36" /></span>
        </StateBox>
        <p v-if="resultMeta" class="up-field__hint" style="margin-top:12px">{{ resultMeta }}</p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { cancelWorkshopTaskPolls, errorMessage, isWorkshopTaskCancelled, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { useModelCapabilities } from '../composables/useModelCapabilities'
import { priceText } from '../format'
import { toastError, toastSuccess } from '../toast'
import type { CreativeOperation, WorkshopItem } from '../types'

const route = useRoute()
const fromId = computed(() => String(route.query.from || '').trim())
const fromItem = ref<WorkshopItem | null>(null)
const fromCoverBroken = ref(false)
const fromError = ref('')
const prompt = ref('')
const model = ref('')
const size = ref('')
const count = ref(1)
const quality = ref('auto')
const generating = ref(false)
const generateError = ref('')
const resultImages = ref<{ url: string }[]>([])
const resultMeta = ref('')
const referenceFiles = ref<File[]>([])
const referencePreviews = ref<string[]>([])
const referenceDragging = ref(false)
let referenceDragDepth = 0
const MAX_REFERENCE_FILES = 10
const isEdit = computed(() => fromItem.value?.image_mode === 'edit' || fromItem.value?.params?.image_mode === 'edit')
const modelsOperation = computed<CreativeOperation>(() => (isEdit.value ? 'image.edit' : 'image.generate'))
const {
  items: imageModels,
  loading: modelsLoading,
  error: modelsError,
  loaded: modelsLoaded,
  emptyMessage: modelsEmptyMessage,
  reload: reloadModels,
  ensureLoaded: ensureModelsLoaded,
} = useCreativeCatalog(modelsOperation, model, { autoLoad: false })
const modelAvailable = computed(
  () => !!model.value && imageModels.value.some((item) => item.model === model.value),
)
const { sizeOptions, countOptions } = useModelCapabilities(imageModels, model, size, count)

function revokeReferencePreviews(): void {
  for (const url of referencePreviews.value) URL.revokeObjectURL(url)
  referencePreviews.value = []
}

function syncReferencePreviews(): void {
  for (const url of referencePreviews.value) URL.revokeObjectURL(url)
  referencePreviews.value = referenceFiles.value.map((file) => URL.createObjectURL(file))
}

function addReferenceFileList(picked: File[]): void {
  const existing = new Set(referenceFiles.value.map((file) => `${file.name}:${file.size}:${file.lastModified}`))
  for (const file of picked) {
    if (!file.type.startsWith('image/')) { toastError(`${file.name} 不是图片文件`); continue }
    if (file.size > 50 * 1024 * 1024) { toastError(`${file.name} 超过 50MB`); continue }
    const key = `${file.name}:${file.size}:${file.lastModified}`
    if (existing.has(key)) continue
    if (referenceFiles.value.length >= MAX_REFERENCE_FILES) { toastError(`最多上传 ${MAX_REFERENCE_FILES} 张参考图`); break }
    referenceFiles.value.push(file)
    existing.add(key)
  }
  syncReferencePreviews()
}
function addReferenceFiles(event: Event): void {
  const input = event.target as HTMLInputElement
  const picked = Array.from(input.files || [])
  input.value = ''
  addReferenceFileList(picked)
}
function hasDraggedFiles(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types || []).includes('Files')
}
function onReferenceDragEnter(event: DragEvent): void {
  if (!hasDraggedFiles(event)) return
  referenceDragDepth += 1
  referenceDragging.value = true
}
function onReferenceDragOver(event: DragEvent): void {
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}
function onReferenceDragLeave(event: DragEvent): void {
  referenceDragDepth = Math.max(0, referenceDragDepth - 1)
  if (referenceDragDepth === 0) referenceDragging.value = false
}
function onReferenceDrop(event: DragEvent): void {
  referenceDragDepth = 0
  referenceDragging.value = false
  const files = Array.from(event.dataTransfer?.files || [])
  if (files.length) addReferenceFileList(files)
}

function removeReference(index: number): void {
  referenceFiles.value.splice(index, 1)
  syncReferencePreviews()
}

async function loadFrom(): Promise<void> {
  if (!fromId.value) return
  try {
    const result = await workshopApi.item(fromId.value)
    fromItem.value = result.item
    fromCoverBroken.value = false
    prompt.value = result.item.prompt || ''
    if (result.item.model) model.value = result.item.model
    const n = Number(result.item.params?.n || 1)
    if (n >= 1 && n <= 4) count.value = n
    size.value = ''
    referenceFiles.value = []
    syncReferencePreviews()
  } catch (err) {
    fromError.value = errorMessage(err, '原作品不存在或已下架，你可以在下方直接输入提示词创作')
  }
}

async function generate(): Promise<void> {
  if (generating.value) return
  const text = prompt.value.trim()
  if (!text) { toastError('请先输入提示词'); return }
  if (!modelAvailable.value) { toastError(modelsEmptyMessage.value || '当前没有可用图像模型'); return }
  if (isEdit.value && !referenceFiles.value.length) { toastError('这是图片编辑作品，请先上传参考图'); return }
  if (!sizeOptions.value.some((option) => option.value === size.value)) { toastError('当前尺寸不被所选模型支持，请重新选择尺寸'); return }
  if (!countOptions.value.includes(count.value)) { toastError('当前张数超过所选模型的支持上限，请重新选择张数'); return }
  generating.value = true
  generateError.value = ''
  try {
    let result
    if (isEdit.value) {
      const form = new FormData()
      form.append('prompt', text)
      form.append('model', model.value)
      form.append('n', String(count.value))
      form.append('quality', quality.value)
      form.append('response_format', 'url')
      if (size.value) form.append('size', size.value)
      for (const file of referenceFiles.value) form.append('images', file, file.name)
      result = await workshopApi.edit(form)
    } else {
      result = await workshopApi.generate({ prompt: text, model: model.value, n: count.value, size: size.value || null, quality: quality.value })
    }
    const images = (result.data || []).filter((item) => !!item.url).map((item) => ({ url: String(item.url) }))
    resultImages.value = images
    resultMeta.value = images.length ? `已生成 ${images.length} 张 · 使用模型 ${model.value}` : (result.message || '生成完成，但没有返回图片')
    if (!images.length) toastError(result.message || '生成完成，但没有返回图片')
    else toastSuccess(`已生成 ${images.length} 张图片`)
  } catch (err) {
    generateError.value = errorMessage(err, '生成失败，请稍后重试')
    if (!isWorkshopTaskCancelled(err)) toastError(generateError.value)
  } finally {
    generating.value = false
  }
}

onMounted(async () => {
  await loadFrom()
  await ensureModelsLoaded()
})
onBeforeUnmount(() => { cancelWorkshopTaskPolls(); revokeReferencePreviews() })
</script>

<style scoped>
.up-createview { padding-bottom: 24px; }
.up-createview .up-field > label { color: hsl(var(--foreground)); font-size: 13px; font-weight: 600; line-height: 1.4; }
.up-createview .up-field__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
.up-createview .up-required { color: hsl(var(--danger)); }
.up-createview .up-textarea {
  width: 100%;
  padding: 9px 12px;
  border: 1px solid hsl(var(--input));
  border-radius: 8px;
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-family: var(--font-body);
  font-size: 13px;
  line-height: 1.5;
  outline: none;
  transition: border-color 0.14s ease, box-shadow 0.14s ease;
}
.up-createview .up-textarea:focus { border-color: hsl(var(--primary)); box-shadow: 0 0 0 3px hsl(var(--primary) / 0.16); }
.up-createupload { padding: 12px; border: 1px dashed hsl(var(--primary) / 0.4); border-radius: 10px; background: hsl(var(--primary) / 0.04); }
.up-createupload__head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.up-createupload__copy { min-width: 0; }
.up-createupload__label { margin: 0 0 3px; color: hsl(var(--foreground)); font-size: 13px; font-weight: 600; }
.up-createupload__pick { flex: none; cursor: pointer; }
.up-createupload__file { display: none; }
.up-createupload__previews { display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: 8px; margin-top: 10px; }
.up-createupload__preview { position: relative; margin: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card)); }
.up-createupload__preview img { display: block; width: 100%; aspect-ratio: 1; object-fit: cover; }
.up-createupload__preview figcaption { padding: 5px 7px; overflow: hidden; color: hsl(var(--muted-foreground)); font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.up-createupload__remove { position: absolute; top: 4px; right: 4px; padding: 2px 6px; border: 0; border-radius: 999px; background: hsl(0 0% 0% / 0.62); color: #fff; font-size: 10px; cursor: pointer; }
.up-createupload__empty { margin: 0; padding: 14px 0 4px; color: hsl(var(--muted-foreground)); font-size: 11px; text-align: center; }
.up-createupload__label small { margin-left: 4px; color: hsl(var(--muted-foreground)); font-size: 10px; font-weight: 500; }
.up-createupload__drop { margin: 8px 0 0; color: hsl(var(--muted-foreground)); font-size: 10px; text-align: center; }
.up-createupload.is-dragging { border-color: hsl(var(--primary)); background: hsl(var(--primary) / 0.12); box-shadow: 0 0 0 3px hsl(var(--primary) / 0.12); }
.up-createupload.is-dragging .up-createupload__empty { color: hsl(var(--primary)); font-weight: 600; }
.up-creategrid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(320px, 0.95fr); align-items: start; gap: 14px; }
.up-createform { display: flex; flex-direction: column; gap: 14px; padding: 20px; }
.up-createfrom { display: flex; gap: 12px; align-items: center; padding: 10px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / 0.3); }
.up-createfrom img { width: 86px; height: 68px; flex: none; border-radius: 7px; object-fit: cover; }
.up-createfrom div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.up-createfrom strong { overflow: hidden; font-size: 14px; text-overflow: ellipsis; white-space: nowrap; }
.up-createfrom span { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-createform__prompt { width: 100%; min-height: 170px; resize: vertical; line-height: 1.65; }
.up-createform__modelfield { gap: 5px; }
.up-createadvanced { border-top: 1px solid hsl(var(--border)); padding-top: 11px; }
.up-createadvanced summary { cursor: pointer; color: hsl(var(--muted-foreground)); font-size: 12px; user-select: none; }
.up-createadvanced__grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; padding-top: 12px; }
.up-createadvanced__grid .up-field { gap: 5px; margin: 0; }
.up-createform__footer { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding-top: 4px; }
.up-createform__submit { min-width: 150px; justify-content: center; }
.up-createform__error { margin-bottom: 0; }
.up-createresults { padding: 18px 20px; min-height: 320px; }
.up-createresults h2 { margin: 3px 0 0; font-size: 20px; }
.up-createresult-loading { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; min-height: 280px; color: hsl(var(--muted-foreground)); text-align: center; font-size: 12px; }
.up-createresult-loading strong { color: hsl(var(--foreground)); font-size: 15px; }
.up-createresult-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-top: 14px; }
.up-createresult { margin: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / 0.25); }
.up-createresult img { display: block; width: 100%; aspect-ratio: 1; object-fit: cover; background: hsl(var(--muted)); }
.up-createresult figcaption { display: flex; justify-content: space-between; gap: 8px; padding: 7px 9px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-createresult-emptyart { display: flex; align-items: center; justify-content: center; width: 70px; height: 70px; margin: 8px auto 0; border: 1px dashed hsl(var(--border)); border-radius: 14px; color: hsl(var(--muted-foreground)); }
@media (max-width: 900px) {
  .up-creategrid { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .up-createadvanced__grid { grid-template-columns: 1fr; }
  .up-createform, .up-createresults { padding: 14px; }
}
</style>
