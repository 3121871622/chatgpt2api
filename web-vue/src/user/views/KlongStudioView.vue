<template>
  <div class="up-view up-klongstudio">
    <ImageDropOverlay :visible="dropDragging" />
    <PageHead eyebrow="对话画师 · 图片创作台" title="对话画师 · 图片创作台">
      <template #actions>
        <RouterLink to="/klong" class="up-btn"><UiIcon name="arrow-left" :size="15" />对话 Agent</RouterLink>
        <RouterLink to="/klong/prompts" class="up-btn"><UiIcon name="image" :size="15" />提示词画廊</RouterLink>
      </template>
      独立图片创作台：写好提示词，选图片模型、尺寸、张数与质量，点「生成」后才会提交任务。按次或按 token 计费，失败不扣费。结果可以继续编辑、用作参考图、存媒体库或下载。
    </PageHead>

    <KlongTabs active="studio" />

    <div class="up-klongstudio__grid">
      <section class="up-card up-klongstudio__form" aria-label="图片创作设置">
        <div class="up-sectionhead">
          <div><p class="up-kicker">IMAGE STUDIO</p><h2>写提示词，开始创作</h2></div>
        </div>

        <div class="up-field">
          <div class="up-klongstudio__prompthead">
            <label for="klong-studio-prompt" class="up-label">提示词 <span class="up-klongstudio__required">*</span></label>
            <span class="up-field__hint">{{ prompt.trim().length }} / 50000 字符</span>
          </div>
          <textarea
            id="klong-studio-prompt"
            v-model="prompt"
            class="up-textarea up-klongstudio__prompt"
            rows="8"
            maxlength="50000"
            placeholder="例如：清晨海边的玻璃小屋，暖色阳光，电影感，超清细节"
            :disabled="generating"
          ></textarea>
          <p class="up-field__hint">生成前会检查内容合规；描述越具体，结果越可控。</p>
        </div>

        <CreativeGroupSelect />

        <div v-if="models.length" class="up-field">
          <label for="klong-studio-model" class="up-label">{{ referenceFile ? '图片编辑模型' : '图片模型' }} <span class="up-klongstudio__required">*</span></label>
          <select id="klong-studio-model" v-model="model" class="up-input" :disabled="generating">
            <option v-for="m in models" :key="m.model" :value="m.model">{{ modelOptionText(m) }}</option>
          </select>
          <p v-if="referenceFile" class="up-field__hint">已选择参考图：仅列出支持图片编辑的模型，生成会调用图片编辑接口。</p>
        </div>
        <p v-else-if="modelsLoading" class="up-field__hint">正在读取当前操作可用的图片模型…</p>
        <p v-else-if="modelsError" class="up-field__hint">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></p>
        <p v-else-if="modelsLoaded" class="up-field__hint">{{ modelsEmptyMessage }}</p>

        <div class="up-klongstudio__options">
          <label>尺寸
            <select v-model="size" class="up-input" :disabled="generating">
              <option v-for="option in sizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <label>张数
            <select v-model.number="count" class="up-input" :disabled="generating">
              <option v-for="n in countOptions" :key="n" :value="n">{{ n }} 张</option>
            </select>
          </label>
          <label>质量
            <select v-model="quality" class="up-input" :disabled="generating">
              <option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option>
            </select>
          </label>
        </div>

        <div class="up-klongstudio__refbox">
          <div class="up-klongstudio__refhead">
            <strong>参考图（可选）</strong>
            <span class="up-field__hint">PNG / JPG / WebP / GIF，单张 ≤ 50MB</span>
          </div>
          <div v-if="referenceFile" class="up-klongstudio__refpreview">
            <img :src="referencePreview" alt="图片创作台参考图" />
            <div>
              <strong>{{ referenceName }}</strong>
              <span>已切换为参考图编辑模式；清除参考图后回到文生图。</span>
            </div>
            <button type="button" class="up-linkbtn" :disabled="generating" @click="clearReference">移除参考图</button>
          </div>
          <template v-else>
            <label
              for="klong-studio-reference"
              class="up-btn up-btn--sm up-klongstudio__pick"
              :class="{ 'is-disabled': generating }"
              :aria-disabled="generating || undefined"
            ><UiIcon name="image" :size="14" />选择参考图</label>
            <input
              id="klong-studio-reference"
              class="up-klongstudio__file"
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              :disabled="generating"
              @change="pickReference"
            />
            <p class="up-field__hint">不选就是文生图。也可以在下方结果卡片上点「用作参考」或「继续编辑」。</p>
          </template>
        </div>

        <div class="up-klongstudio__billing" role="note">
          <p><strong>{{ referenceFile ? '参考图编辑计费' : '生成计费' }}</strong>：{{ billingHint || '选择模型后显示本次计费口径。' }}</p>
          <p class="up-field__hint">使用当前账号余额计费，失败不扣费。只有点击「生成」才会提交任务并计费；本页不会自动提交或自动重试。</p>
        </div>

        <div class="up-klongstudio__submitrow">
          <span class="up-field__hint">文生图会创建云端任务，离开页面不会取消；参考图编辑是同步请求，提交后请保持页面打开。</span>
          <button type="button" class="up-btn up-btn--primary up-klongstudio__submit" :disabled="generating || !prompt.trim() || !modelAvailable" @click="generate">
            <UiIcon :name="generating ? 'loader' : 'sparkles'" :size="16" />{{ submitLabel }}
          </button>
        </div>
      </section>

      <section id="klong-studio-results" class="up-card up-klongstudio__results" aria-label="图片生成结果">
        <div class="up-sectionhead">
          <div><p class="up-kicker">STUDIO STAGE</p><h2>创作结果</h2></div>
          <button v-if="rounds.length && !generating" type="button" class="up-btn up-btn--sm" @click="clearRounds">清空结果</button>
        </div>

        <div v-if="generating" class="up-klongstudio__busy" role="status" aria-live="polite">
          <UiIcon name="loader" :size="22" />
          <strong>{{ busyTitle }}</strong>
          <span>{{ busyDetail }}</span>
          <span v-if="activeTaskId" class="up-mono up-klongstudio__taskid">任务 {{ activeTaskId }}</span>
        </div>

        <div v-if="failure && !generating" class="up-alert up-alert--warning up-klongstudio__failure" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">
            <strong>最近一次生成失败：</strong>{{ failure }}
            <div class="up-klongstudio__failactions">
              <button type="button" class="up-btn up-btn--sm" :disabled="!prompt.trim() || !modelAvailable" @click="generate">重新生成</button>
              <RouterLink to="/tasks" class="up-link">任务历史</RouterLink>
              <span v-if="activeTaskId" class="up-mono up-klongstudio__taskid">任务 {{ activeTaskId }}</span>
              <span class="up-field__hint">重新生成是新的操作，按当前设置计费。</span>
            </div>
          </div>
        </div>

        <div v-if="rounds.length" class="up-klongstudio__rounds">
          <article v-for="round in rounds" :key="round.id" class="up-klongstudio__round">
            <header class="up-klongstudio__roundhead">
              <div class="up-klongstudio__roundmeta">
                <span class="up-klongstudio__mode">{{ round.mode === 'edit' ? '参考图编辑' : '文生图' }}</span>
                <span class="up-mono">{{ round.model }}</span>
                <span class="up-field__hint">{{ round.count }} 张 · {{ round.quality }} · {{ roundTime(round.createdAt) }}</span>
              </div>
              <p class="up-klongstudio__roundprompt">{{ round.prompt }}</p>
              <div class="up-klongstudio__roundlinks">
                <button type="button" class="up-linkbtn" @click="copyPrompt(round.prompt)">复制提示词</button>
              </div>
            </header>
            <div class="up-klongstudio__imggrid">
              <figure v-for="(image, index) in round.images" :key="`${round.id}-${index}`" class="up-klongstudio__img">
                <img :src="image.url" :alt="`图片创作台结果 ${index + 1}`" loading="lazy" />
                <figcaption>
                  <div class="up-klongstudio__imgtools">
                    <button type="button" class="up-btn up-btn--sm" :disabled="generating" @click="useAsReference(image.url)">用作参考</button>
                    <button type="button" class="up-btn up-btn--sm" :disabled="generating" @click="continueEdit(round, image.url)">继续编辑</button>
                    <button type="button" class="up-btn up-btn--sm" @click="saveToLibrary(round, image.url)">存媒体库</button>
                    <button type="button" class="up-btn up-btn--sm" @click="downloadImage(image.url, index)">下载</button>
                    <a :href="image.url" target="_blank" rel="noopener noreferrer" class="up-btn up-btn--sm">打开原图</a>
                  </div>
                  <span v-if="image.width && image.height" class="up-field__hint">{{ image.width }} × {{ image.height }}</span>
                </figcaption>
              </figure>
            </div>
          </article>
        </div>

        <StateBox v-else-if="!generating && !failure" title="还没有创作结果" message="写好提示词、选好模型后点「生成」，结果会出现在这里；生成后可继续编辑、用作参考或下载。" />
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import ImageDropOverlay from '../components/ImageDropOverlay.vue'
import KlongTabs from '../components/KlongTabs.vue'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { cancelWorkshopTaskPolls, errorMessage, isWorkshopTaskCancelled, workshopApi } from '../api'
import { copyText } from '../clipboard'
import { describeImageDropResult } from '../composables/imageDrop'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { useImageFileDrop } from '../composables/useImageFileDrop'
import { useModelCapabilities } from '../composables/useModelCapabilities'
import { effectivePriceCents, formatMoney, priceIsFree, priceText, priceUnitShort } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { toastError, toastInfo, toastSuccess } from '../toast'
import type { CreativeOperation, PriceItem, WorkshopTask } from '../types'

const PREFILL_KEY = 'qm_klong_studio_prefill'
const REFERENCE_PREFILL_KEY = 'qm_klong_studio_reference_prefill'
type StudioMode = 'generate' | 'edit'
type StudioPhase = 'idle' | 'submitting' | 'queued' | 'running'
type StudioImage = { url: string; width?: number; height?: number }
type StudioRound = {
  id: string
  mode: StudioMode
  prompt: string
  model: string
  count: number
  size: string | null
  quality: string
  images: StudioImage[]
  taskId: string
  createdAt: number
}

const prompt = ref('')
const model = ref('')
const size = ref('')
const count = ref(1)
const quality = ref('auto')
const referenceFile = ref<File | null>(null)
const referencePreview = ref('')
const referenceName = ref('')
let referenceObjectUrl = ''
const phase = ref<StudioPhase>('idle')
const phaseMode = ref<StudioMode>('generate')
const activeTaskId = ref('')
const rounds = ref<StudioRound[]>([])
const failure = ref('')
const generating = computed(() => phase.value !== 'idle')

const operation = computed<CreativeOperation>(() => (referenceFile.value ? 'image.edit' : 'image.generate'))
const {
  items: models,
  loading: modelsLoading,
  error: modelsError,
  loaded: modelsLoaded,
  emptyMessage: modelsEmptyMessage,
  reload: reloadModels,
  ensureLoaded: ensureModelsLoaded,
} = useCreativeCatalog(operation, model)
const { sizeOptions, countOptions } = useModelCapabilities(models, model, size, count)
const modelAvailable = computed(() => !!model.value && models.value.some((item) => item.model === model.value))
const activeModel = computed(() => models.value.find((item) => item.model === model.value) || null)

function modelOptionText(item: PriceItem): string {
  return `${item.display_name || item.model} · ${priceText(item)}`
}

const billingHint = computed(() => {
  const item = activeModel.value
  if (!item) return ''
  if (priceIsFree(item)) return '当前模型免费，不产生模型费用。'
  if (item.unit === 'image') {
    const cents = effectivePriceCents(item)
    const total = cents * Math.max(1, Number(count.value) || 1)
    return `按次计费：${count.value} 张 × ${formatMoney(cents)} / 张 ≈ ${formatMoney(total)}，实际以调用账单为准。`
  }
  if (item.unit === 'token') return `按 token 用量计费（${priceText(item)}），生成前无法精确预估，实际以调用账单为准。`
  return `按 ${priceUnitShort(item.unit)} 计费（${priceText(item)}），实际以调用账单为准。`
})

const submitLabel = computed(() => {
  if (generating.value) {
    if (phase.value === 'submitting') return '正在提交…'
    if (phase.value === 'queued') return '排队中…'
    return phaseMode.value === 'edit' ? '正在编辑…' : '正在生成…'
  }
  return referenceFile.value ? '生成（参考图编辑）' : '生成'
})

const busyTitle = computed(() => {
  if (phase.value === 'submitting') return '正在提交生成任务…'
  if (phase.value === 'queued') return '任务已排队，等待空闲槽位'
  if (phase.value === 'running') return phaseMode.value === 'edit' ? '正在编辑图片…' : '正在生成图片…'
  return ''
})
const busyDetail = computed(() => {
  if (phase.value === 'submitting') return '正在创建云端任务，请稍候。'
  if (phase.value === 'queued') return '前面还有任务在跑，轮到后会自动开始；离开页面不会取消任务。'
  if (phase.value === 'running') {
    return phaseMode.value === 'edit'
      ? '正在基于参考图修改，通常需要几十秒，请保持页面打开。'
      : '图像生成通常需要几十秒；离开页面不会取消任务，可在任务历史查看结果。'
  }
  return ''
})

function nextId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

function revokeReference(): void {
  if (referenceObjectUrl) URL.revokeObjectURL(referenceObjectUrl)
  referenceObjectUrl = ''
}
function setReference(file: File, name: string): void {
  revokeReference()
  referenceObjectUrl = URL.createObjectURL(file)
  referenceFile.value = file
  referencePreview.value = referenceObjectUrl
  referenceName.value = name
}
function clearReference(): void {
  revokeReference()
  referenceFile.value = null
  referencePreview.value = ''
  referenceName.value = ''
}
function applyReferenceFile(file: File): void {
  if (!file.type.startsWith('image/')) { toastError('请选择图片文件作为参考图'); return }
  if (file.size > 50 * 1024 * 1024) { toastError('参考图不能超过 50MB'); return }
  setReference(file, file.name)
  toastSuccess('已切换为参考图编辑模式，选好图片编辑模型后点「生成」')
}
function pickReference(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  applyReferenceFile(file)
}

const { dragging: dropDragging } = useImageFileDrop({
  enabled: () => !generating.value,
  onFiles: (files) => {
    const file = files[0]
    if (file) applyReferenceFile(file)
  },
  onRejected: (result) => {
    const notice = describeImageDropResult(result)
    if (result.rejected.length) toastError(notice)
    else toastInfo(notice)
  },
  onBusy: () => {
    toastError('图片正在生成中，请稍后再拖入参考图')
  },
  onError: () => {
    toastError('载入参考图失败，请重试')
  },
})

function focusPrompt(scroll = false): void {
  const element = document.getElementById('klong-studio-prompt') as HTMLTextAreaElement | null
  if (!element) return
  element.focus()
  if (scroll) element.scrollIntoView({ block: 'center', behavior: 'smooth' })
}

async function resultToReference(url: string): Promise<File> {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`图片读取失败 (${response.status})`)
  const blob = await response.blob()
  if (!blob.type.startsWith('image/')) throw new Error('返回内容不是图片')
  return new File([blob], 'klong-studio-result.png', { type: blob.type || 'image/png' })
}

async function useAsReference(url: string): Promise<void> {
  if (generating.value) return
  try {
    setReference(await resultToReference(url), '上一张生成结果')
    toastSuccess('已设为参考图；补充或修改提示词后，点「生成（参考图编辑）」继续')
  } catch (err) {
    toastError(errorMessage(err, '结果图设为参考图失败，请手动下载后上传'))
  }
}

async function continueEdit(round: StudioRound, url: string): Promise<void> {
  if (generating.value) return
  try {
    setReference(await resultToReference(url), '上一张生成结果')
    prompt.value = round.prompt
    toastSuccess('已把这张结果设为参考图，并带回原提示词；改完点「生成（参考图编辑）」')
    window.setTimeout(() => focusPrompt(true), 0)
  } catch (err) {
    toastError(errorMessage(err, '结果图设为参考图失败，请手动下载后上传'))
  }
}

function roundTime(value: number): string {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}
async function copyPrompt(text: string): Promise<void> {
  if (await copyText(text)) toastSuccess('已复制提示词')
  else toastError('复制失败，请手动选择提示词')
}
function saveToLibrary(round: StudioRound, url: string): void {
  const result = addGenBoxLibrary({ url, prompt: round.prompt, model: round.model, source: 'klong' })
  toastSuccess(result === 'added' ? '已存入 图像工坊 · 媒体库（来源：对话画师）' : '这张图已在媒体库中')
}
async function downloadImage(url: string, index: number): Promise<void> {
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error(`下载失败 (${response.status})`)
    const blob = await response.blob()
    const extension = (blob.type.split('/')[1] || 'png').replace(/[^a-z0-9]/gi, '') || 'png'
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = `klong-studio-${index + 1}.${extension}`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500)
  } catch {
    toastInfo('浏览器未能直接下载，已在新窗口打开原图')
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}
function clearRounds(): void {
  if (!rounds.value.length) return
  if (!window.confirm('清空本页的创作结果吗？已存入媒体库的图片不受影响。')) return
  rounds.value = []
  failure.value = ''
}

async function generate(): Promise<void> {
  if (generating.value) return
  const text = prompt.value.trim()
  if (!text) { toastError('请先输入提示词'); return }
  if (!modelAvailable.value) { toastError(modelsEmptyMessage.value || '当前没有可用图片模型'); return }
  if (!sizeOptions.value.some((option) => option.value === size.value)) { toastError('当前尺寸不被所选模型支持，请重新选择尺寸'); return }
  if (!countOptions.value.includes(count.value)) { toastError('当前张数超过所选模型的支持上限，请重新选择张数'); return }
  const file = referenceFile.value
  if (file && !file.type.startsWith('image/')) { toastError('参考图必须是图片文件'); return }
  const mode: StudioMode = file ? 'edit' : 'generate'
  const request = { prompt: text, model: model.value, n: count.value, size: size.value || null, quality: quality.value }
  const roundModel = model.value
  const roundCount = count.value
  const roundQuality = quality.value
  failure.value = ''
  activeTaskId.value = ''
  phaseMode.value = mode
  phase.value = mode === 'edit' ? 'running' : 'submitting'
  // On stacked mobile layouts the result panel sits below the whole form;
  // bring the progress state into view now that the user explicitly submitted.
  if (window.matchMedia('(max-width: 1000px)').matches) {
    document.getElementById('klong-studio-results')?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }
  try {
    let result
    if (mode === 'edit' && file) {
      const form = new FormData()
      form.append('prompt', text)
      form.append('model', model.value)
      form.append('n', String(count.value))
      form.append('quality', quality.value)
      if (request.size) form.append('size', request.size)
      form.append('response_format', 'url')
      form.append('images', file, file.name || 'klong-studio-reference.png')
      result = await workshopApi.edit(form)
    } else {
      result = await workshopApi.generate(request, (task: WorkshopTask) => {
        activeTaskId.value = task.id
        if (task.status === 'queued') phase.value = 'queued'
        else if (task.status === 'running') phase.value = 'running'
      })
    }
    const images: StudioImage[] = (result.data || [])
      .filter((item) => !!item.url)
      .map((item) => ({ url: String(item.url), width: item.width, height: item.height }))
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    rounds.value = [{
      id: nextId(),
      mode,
      prompt: text,
      model: roundModel,
      count: roundCount,
      size: request.size,
      quality: roundQuality,
      images,
      taskId: activeTaskId.value,
      createdAt: Date.now(),
    }, ...rounds.value].slice(0, 8)
    toastSuccess(`已生成 ${images.length} 张图片`)
  } catch (err) {
    if (!isWorkshopTaskCancelled(err)) {
      const detail = err as { task?: { id?: string } | null }
      if (detail?.task?.id) activeTaskId.value = detail.task.id
      failure.value = errorMessage(err, '生成失败，请稍后重试')
    }
  } finally {
    phase.value = 'idle'
  }
}

onMounted(async () => {
  let prefilledReference = ''
  try {
    const prefill = sessionStorage.getItem(PREFILL_KEY)
    if (prefill) {
      prompt.value = prefill.slice(0, 50000)
      sessionStorage.removeItem(PREFILL_KEY)
    }
    prefilledReference = sessionStorage.getItem(REFERENCE_PREFILL_KEY) || ''
    sessionStorage.removeItem(REFERENCE_PREFILL_KEY)
  } catch { /* noop */ }
  await ensureModelsLoaded()
  if (prefilledReference) {
    try {
      setReference(await resultToReference(prefilledReference), '上一张生成结果')
      await ensureModelsLoaded()
      toastSuccess('已带入上一张结果作为参考图；补充或修改提示词后，点「生成（参考图编辑）」继续')
    } catch (err) {
      toastError(errorMessage(err, '带入参考图失败，请手动上传参考图'))
    }
  }
})
onBeforeUnmount(() => {
  cancelWorkshopTaskPolls()
  revokeReference()
})
</script>

<style scoped>
.up-klongstudio__grid { display: grid; grid-template-columns: minmax(0, 400px) minmax(0, 1fr); gap: 14px; align-items: start; }
.up-klongstudio__form { display: flex; flex-direction: column; gap: 13px; padding: 18px 20px; }
.up-klongstudio__form h2, .up-klongstudio__results h2 { margin: 2px 0 0; font-size: 19px; }
.up-klongstudio__prompthead { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.up-klongstudio__required { color: hsl(var(--destructive)); }
.up-klongstudio__prompt { width: 100%; min-height: 160px; padding: 9px 12px; resize: vertical; border: 1px solid hsl(var(--input)); border-radius: 8px; background: hsl(var(--card)); color: hsl(var(--foreground)); font-family: var(--font-body); font-size: 13px; line-height: 1.65; outline: none; }
.up-klongstudio__prompt:focus { border-color: hsl(var(--primary)); box-shadow: 0 0 0 3px hsl(var(--primary) / 0.16); }
.up-klongstudio__options { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.up-klongstudio__options label { display: flex; flex-direction: column; gap: 4px; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-klongstudio__refbox { display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px dashed hsl(var(--border)); border-radius: 9px; }
.up-klongstudio__refhead { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; }
.up-klongstudio__refhead strong { font-size: 12px; }
.up-klongstudio__pick { align-self: flex-start; cursor: pointer; }
.up-klongstudio__pick.is-disabled { opacity: .55; cursor: not-allowed; pointer-events: none; }
.up-klongstudio__file { display: none; }
.up-klongstudio__refpreview { display: flex; align-items: center; gap: 9px; }
.up-klongstudio__refpreview img { flex: none; width: 64px; height: 64px; object-fit: cover; border-radius: 7px; background: hsl(var(--muted)); }
.up-klongstudio__refpreview div { display: flex; flex: 1; flex-direction: column; gap: 2px; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-klongstudio__refpreview strong { color: hsl(var(--foreground)); font-size: 12px; overflow-wrap: anywhere; }
.up-klongstudio__billing { display: flex; flex-direction: column; gap: 4px; padding: 9px 11px; border-radius: 8px; background: hsl(var(--muted) / 0.55); }
.up-klongstudio__billing p { margin: 0; font-size: 12px; line-height: 1.6; }
.up-klongstudio__submitrow { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 9px; }
.up-klongstudio__submit { min-width: 140px; }
.up-klongstudio__results { min-height: 340px; padding: 18px 20px; scroll-margin-top: 16px; }
.up-klongstudio__busy { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 7px; min-height: 240px; padding: 20px 8px; color: hsl(var(--muted-foreground)); font-size: 12px; text-align: center; }
.up-klongstudio__busy strong { color: hsl(var(--foreground)); font-size: 15px; }
.up-klongstudio__taskid { font-size: 10px; opacity: .8; overflow-wrap: anywhere; }
.up-klongstudio__failure { margin: 4px 0 10px; }
.up-klongstudio__failactions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 7px; }
.up-klongstudio__rounds { display: flex; flex-direction: column; gap: 14px; margin-top: 12px; }
.up-klongstudio__round { padding: 10px 12px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / 0.22); }
.up-klongstudio__roundhead { display: flex; flex-direction: column; gap: 4px; }
.up-klongstudio__roundmeta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
.up-klongstudio__mode { display: inline-flex; align-items: center; min-height: 22px; padding: 2px 7px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--muted) / 0.6); color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 600; }
.up-klongstudio__roundprompt { display: -webkit-box; margin: 0; overflow: hidden; color: hsl(var(--foreground)); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.up-klongstudio__roundlinks { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; }
.up-klongstudio__imggrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr)); gap: 9px; margin-top: 9px; }
.up-klongstudio__img { display: flex; flex-direction: column; gap: 6px; min-width: 0; margin: 0; }
.up-klongstudio__img > img { display: block; width: 100%; max-height: 380px; object-fit: contain; border-radius: 8px; background: hsl(var(--muted)); }
.up-klongstudio__img figcaption { display: flex; flex-direction: column; gap: 5px; }
.up-klongstudio__imgtools { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
@media (max-width: 1000px) {
  .up-klongstudio__grid { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .up-klongstudio__form, .up-klongstudio__results { padding: 14px; }
  .up-klongstudio__options { grid-template-columns: 1fr; }
  .up-klongstudio__imggrid { grid-template-columns: 1fr; }
  .up-klongstudio__submit { width: 100%; min-height: 44px; }
  .up-klongstudio__imgtools .up-btn { min-height: 40px; }
}
</style>
