<template>
  <div class="up-view up-genbox">
    <PageHead eyebrow="图像工坊 · 多模型对比" title="图像工坊">
      <template #actions>
        <RouterLink to="/genbox/library" class="up-btn">媒体库</RouterLink>
        <RouterLink to="/genbox/expand" class="up-btn">扩图</RouterLink>
        <RouterLink to="/genbox/cutout" class="up-btn">抠图</RouterLink>
        <RouterLink to="/genbox/edit" class="up-btn"><UiIcon name="image" :size="15" />精准改图</RouterLink>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />创意工坊</RouterLink>
      </template>
      同一段提示词并排比较多个模型。图像工坊的独立菜单先迁移“多模型对比”；精准改图、扩图、版本对比、素材库等按功能矩阵继续迁入本菜单。
    </PageHead>

    <div v-if="modelsError" class="up-alert up-alert--warning up-mb16" role="alert">
      <UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></div>
    </div>

    <section class="up-card up-genbox__setup">
      <div class="up-sectionhead">
        <div><p class="up-kicker">ONE PROMPT · MANY MODELS</p><h2>提示词与对比模型</h2></div>
        <span class="up-field__hint">使用当前账号余额计费，失败不扣费；助手优化提示词按文本模型 token 计费</span>
      </div>
      <div class="up-genbox__prompthead">
        <label for="genbox-prompt" class="up-label">提示词 <span class="up-required">*</span></label>
        <button type="button" class="up-btn up-btn--sm" :disabled="assistBusy || !prompt.trim() || !chatModelAvailable" @click="enhancePrompt">
          <UiIcon :name="assistBusy ? 'loader' : 'sparkles'" :size="14" />{{ assistBusy ? '优化中…' : '让助手优化提示词' }}
        </button>
      </div>
      <p v-if="chatModelsLoading && !chatModels.length" class="up-field__hint">正在读取可用文本模型…</p>
      <p v-else-if="chatModelsLoaded && !chatModels.length && !chatModelsError" class="up-field__hint">{{ chatModelsEmptyMessage }}</p>
      <textarea id="genbox-prompt" v-model="prompt" class="up-textarea up-genbox__prompt" rows="4" maxlength="50000" placeholder="输入同一段提示词，例如：清晨海边的玻璃小屋，暖色阳光，电影感，超清细节"></textarea>
      <p class="up-field__hint">{{ prompt.trim().length }} 字符 · 最多同时对比 4 个模型</p>
      <CreativeGroupSelect />
      <div v-if="imageModels.length" class="up-genbox__pickerwrap">
        <div class="up-genbox__pickerhead">
          <span id="genbox-models-label" class="up-label">对比模型 <span class="up-required">*</span></span>
          <span class="up-field__hint">多选 · 最多 {{ MAX_COMPARE }} 个</span>
        </div>
        <details ref="modelPicker" class="up-genbox__picker" aria-labelledby="genbox-models-label" @keydown.esc="closeModelPicker">
          <summary class="up-genbox__pickersummary" aria-label="展开选择对比模型">
            <span class="up-genbox__pickersummarytext">{{ selectedSummary }}</span>
            <UiIcon name="chevron-down" :size="16" />
          </summary>
          <div class="up-genbox__pickerpanel">
            <div class="up-genbox__pickerpanelhead">
              <span>可选模型 {{ imageModels.length }} 个</span>
              <button type="button" class="up-linkbtn" :disabled="running || !selected.length" @click="clearSelectedModels">清空已选</button>
            </div>
            <label v-for="m in imageModels" :key="m.model" class="up-genbox__pickerrow" :class="{ 'is-selected': isSelected(m.model), 'is-disabled': running || (!isSelected(m.model) && selected.length >= MAX_COMPARE) }">
              <input type="checkbox" :checked="isSelected(m.model)" :disabled="running || (!isSelected(m.model) && selected.length >= MAX_COMPARE)" @change="toggleModel(m.model)" />
              <ProviderIcon :icon="m.vendor_icon" :name="m.vendor || m.display_name || m.model" :size="18" />
              <span class="up-genbox__pickername">{{ m.display_name || m.model }}<small v-if="m.display_name && m.display_name !== m.model">{{ m.model }}</small></span>
              <small class="up-genbox__pickerprice">{{ priceText(m) }}</small>
            </label>
            <p v-if="running" class="up-field__hint">对比运行中，完成后再调整模型。</p>
          </div>
        </details>
        <div class="up-genbox__chips" aria-label="已选对比模型">
          <span v-for="m in selectedChips" :key="m.model" class="up-genbox__chip">
            <span>{{ m.display_name || m.model }}</span>
            <button type="button" :disabled="running" :aria-label="`移除 ${m.display_name || m.model}`" @click="toggleModel(m.model)">×</button>
          </span>
          <span v-if="!selectedChips.length" class="up-field__hint">尚未选择模型，请展开上方下拉框至少勾选 1 个。</span>
        </div>
      </div>
      <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取可用图像模型…</p>
      <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
      <details class="up-genbox__advanced">
        <summary>更多设置</summary>
        <div class="up-genbox__advgrid">
          <label>尺寸
            <select v-model="size" class="up-input">
              <option v-for="option in sizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <label>每模型张数
            <select v-model.number="count" class="up-input">
              <option v-for="n in countOptions" :key="n" :value="n">{{ n }} 张</option>
            </select>
          </label>
          <label>质量
            <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select>
          </label>
        </div>
      </details>
      <div class="up-genbox__foot">
        <span class="up-field__hint">已选 {{ selected.length }} 个模型</span>
        <button type="button" class="up-btn up-btn--primary" :disabled="running || !prompt.trim() || !selected.length" @click="runCompare">
          <UiIcon :name="running ? 'loader' : 'sparkles'" :size="16" />{{ running ? '正在并排对比…' : '开始并排对比' }}
        </button>
      </div>
      <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
    </section>

    <section v-if="runs.length" class="up-genbox__results" aria-label="多模型对比结果">
      <div class="up-genbox__resulthead">
        <div><p class="up-kicker">COMPARE RESULTS</p><h2>并排对比</h2></div>
        <button type="button" class="up-btn up-btn--sm" :disabled="running" @click="clearRuns">清空历史</button>
      </div>
      <div class="up-genboxgrid">
        <article v-for="run in runs" :key="run.model" class="up-card up-genboxcard" :class="`is-${run.status}`">
          <header class="up-genboxcard__head">
            <ProviderIcon :icon="vendorFor(run.model).icon" :name="run.model" :size="22" />
            <div><strong>{{ vendorFor(run.model).name }}</strong><span class="up-mono">{{ run.model }}</span></div>
          </header>
          <div v-if="run.status === 'running'" class="up-genboxcard__wait"><UiIcon name="loader" :size="20" /><span>生成中…</span></div>
          <div v-else-if="run.status === 'error'" class="up-genboxcard__error">{{ run.error }}</div>
          <div v-else class="up-genboxcard__images">
            <figure v-for="(url, index) in run.images" :key="url"><img :src="url" :alt="`${run.model} 结果 ${index + 1}`" loading="lazy" /><figcaption><a :href="url" target="_blank" rel="noopener noreferrer" class="up-link">原图</a><RouterLink :to="{ path: '/genbox/edit', query: { from: url } }" class="up-link">去改图</RouterLink><button type="button" class="up-link" @click="openVariant(run, url)">变体</button><button type="button" class="up-link" @click="openUpscale(url)">超分</button></figcaption></figure>
          </div>
          <footer class="up-genboxcard__foot">
            <span class="up-field__hint">{{ run.status === 'done' ? `用时 ${(run.ms / 1000).toFixed(1)}s` : run.status === 'running' ? '等待结果' : '本次失败' }}</span>
            <span class="up-genboxcard__actions">
              <button type="button" class="up-btn up-btn--sm" :disabled="run.status !== 'done'" @click="saveRun(run)">存入媒体库</button>
              <button type="button" class="up-btn up-btn--sm" :disabled="running" @click="rerun(run)">重新生成</button>
            </span>
          </footer>
        </article>
      </div>
    </section>

    <AppDialog :open="upscaleOpen" title="图片超分" eyebrow="GENBOX · LOCAL UPSCALE" width="500px" :closable="!upscaleBusy" @close="closeUpscale">
      <div class="up-genbox__upscale">
        <p class="up-field__hint">本地超分，不调用模型，不扣额度、不写调用/计费记录。</p>
        <div v-if="upscaleSource" class="up-genbox__upscaleimg"><img :src="upscaleSource" alt="超分来源图" /></div>
        <fieldset class="up-genbox__upscalefield">
          <legend class="up-label">放大倍数</legend>
          <label><input v-model.number="upscaleFactor" type="radio" :value="2" :disabled="upscaleBusy" /> 2×（长边 ×2）</label>
          <label><input v-model.number="upscaleFactor" type="radio" :value="4" :disabled="upscaleBusy" /> 4×（长边 ×4，长边上限 8192px）</label>
        </fieldset>
        <div v-if="upscaleError" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ upscaleError }}</div></div>
        <div v-if="upscaleResult" class="up-genbox__upscaleresult">
          <img :src="upscaleResult.url" alt="超分结果" />
          <p class="up-field__hint">{{ upscaleResult.width }} × {{ upscaleResult.height }} px · 已存入媒体库</p>
          <a :href="upscaleResult.url" target="_blank" rel="noopener noreferrer" class="up-link">打开原图</a>
          <button type="button" class="up-link" @click="useUpscaleResultAsSource">继续超分这张</button>
        </div>
      </div>
      <template #footer>
        <button type="button" class="up-btn" :disabled="upscaleBusy" @click="closeUpscale">取消</button>
        <button type="button" class="up-btn up-btn--primary" :disabled="upscaleBusy || !upscaleSource" @click="runUpscale">
          <UiIcon :name="upscaleBusy ? 'loader' : 'sparkles'" :size="15" />{{ upscaleBusy ? '正在超分…' : '开始超分' }}
        </button>
      </template>
    </AppDialog>

    <AppDialog :open="variantOpen" title="生成变体" eyebrow="GENBOX · VARIANTS" width="720px" :closable="!variantBusy" @close="closeVariant">
      <div class="up-genbox__variant">
        <div v-if="variantSource" class="up-genbox__variantsource">
          <img :src="variantSource" alt="变体参考图" />
          <div>
            <strong>参考原图</strong>
            <small>{{ variantSourceModel || '原模型未知' }} · 变体使用当前账号余额计费，失败不扣费。</small>
          </div>
        </div>
        <p v-if="variantModelsLoading && !variantModels.length" class="up-field__hint">正在读取支持改图的模型…</p>
        <p v-else-if="!variantModels.length" class="up-field__hint">{{ variantModelsError || variantModelsEmptyMessage }}</p>
        <template v-else>
          <label for="genbox-variant-prompt" class="up-label">变体提示词</label>
          <textarea id="genbox-variant-prompt" v-model="variantPrompt" class="up-textarea" rows="3" maxlength="50000" placeholder="描述希望变化的方向；默认沿用原模型结果提示词"></textarea>
          <div class="up-genbox__variantgrid">
            <label>模型
              <select v-model="variantModel" class="up-input">
                <option v-for="m in variantModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option>
              </select>
            </label>
            <label>变体数量
              <select v-model.number="variantCount" class="up-input"><option v-for="n in 4" :key="n" :value="n">{{ n }} 张</option></select>
            </label>
            <label>质量
              <select v-model="variantQuality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select>
            </label>
          </div>
          <p class="up-field__hint">当前：{{ variantPriceText }}。基于参考原图生成新变体；可改提示词，失败不扣费。</p>
          <div v-if="variantError" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ variantError }}</div></div>
          <div v-if="variantResults.length" class="up-genbox__variantresults">
            <figure v-for="(item, index) in variantResults" :key="item.url">
              <img :src="item.url" :alt="`变体结果 ${index + 1}`" loading="lazy" />
              <figcaption><a :href="item.url" target="_blank" rel="noopener noreferrer" class="up-link">打开原图</a></figcaption>
            </figure>
          </div>
          <p v-if="variantResults.length" class="up-field__hint">已生成 {{ variantResults.length }} 张变体，已存入媒体库并加到本结果组。</p>
        </template>
      </div>
      <template #footer>
        <button type="button" class="up-btn" :disabled="variantBusy" @click="closeVariant">取消</button>
        <button type="button" class="up-btn up-btn--primary" :disabled="variantBusy || !variantModels.length || !variantModel || !variantPrompt.trim()" @click="runVariant">
          <UiIcon :name="variantBusy ? 'loader' : 'sparkles'" :size="15" />{{ variantBusy ? '正在生成变体…' : '生成变体' }}
        </button>
      </template>
    </AppDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppDialog from '../components/AppDialog.vue'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import PageHead from '../components/PageHead.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import UiIcon from '../components/UiIcon.vue'
import { cancelWorkshopTaskPolls, errorMessage, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { useModelCapabilities } from '../composables/useModelCapabilities'
import { GENBOX_COMPARE_RUNS_KEY } from '../creativeStorage'
import { priceText } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { MAX_STORED_COMPARE_RUNS, persistableImageUrl, readStoredHistoryArray, writeStoredHistoryArray } from '../genboxHistory'
import { useUserAuthStore } from '../stores/auth'
import { toastSuccess } from '../toast'

type CompareRun = { model: string; prompt: string; status: 'running' | 'done' | 'error'; images: string[]; error: string; ms: number }
const MAX_COMPARE = 4
const INTERRUPTED_RUN_ERROR = '页面刷新导致中断，可点重试'
const prompt = ref('')
const route = useRoute()
watch(
  () => route.query.prompt,
  (value) => {
    const incoming = String(Array.isArray(value) ? value[0] || '' : value || '').trim()
    if (incoming) prompt.value = incoming.slice(0, 10000)
  },
  { immediate: true },
)
const size = ref('')
const count = ref(1)
const quality = ref('auto')
const chatModel = ref('')
const assistBusy = ref(false)
const selected = ref<string[]>([])
const error = ref('')
const runs = ref<CompareRun[]>([])
const upscaleOpen = ref(false)
const upscaleSource = ref('')
const upscaleFactor = ref<2 | 4>(2)
const upscaleBusy = ref(false)
const upscaleError = ref('')
const upscaleResult = ref<{ url: string; width: number; height: number } | null>(null)
const variantOpen = ref(false)
const variantSource = ref('')
const variantSourceModel = ref('')
const variantPrompt = ref('')
const variantModel = ref('')
const variantCount = ref(1)
const variantQuality = ref('auto')
const variantBusy = ref(false)
const variantError = ref('')
const variantResults = ref<Array<{ url: string; prompt: string; model: string }>>([])
const variantRun = ref<CompareRun | null>(null)
const auth = useUserAuthStore()
const running = computed(() => runs.value.some((run) => run.status === 'running'))
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
} = useCreativeCatalog('image.generate')
const {
  items: chatModels,
  loading: chatModelsLoading,
  error: chatModelsError,
  loaded: chatModelsLoaded,
  emptyMessage: chatModelsEmptyMessage,
  reload: reloadChatModels,
} = useCreativeCatalog('chat.complete', chatModel)
const {
  items: variantModels,
  loading: variantModelsLoading,
  error: variantModelsError,
  emptyMessage: variantModelsEmptyMessage,
} = useCreativeCatalog('image.edit', variantModel)
const { sizeOptions, countOptions } = useModelCapabilities(imageModels, selected, size, count)
const modelsError = computed(() => imageModelsError.value || chatModelsError.value || '')
const variantPriceText = computed(() => {
  const selectedModel = variantModels.value.find((item) => item.model === variantModel.value)
  return selectedModel ? priceText(selectedModel) : '按所选模型价格计费'
})
const chatModelAvailable = computed(
  () => !!chatModel.value && chatModels.value.some((item) => item.model === chatModel.value),
)
function reloadModels(): void {
  void reloadImageModels()
  void reloadChatModels()
}
watch(
  imageModels,
  (list) => {
    const allowed = new Set(list.map((item) => item.model))
    selected.value = selected.value.filter((model) => allowed.has(model))
    if (!selected.value.length && list.length) {
      selected.value = list.slice(0, Math.min(2, list.length)).map((item) => item.model)
    }
  },
  { immediate: true },
)
watch(
  variantModels,
  (list) => {
    if (!variantOpen.value) return
    if (variantModel.value && list.some((item) => item.model === variantModel.value)) return
    variantModel.value = (list.find((item) => item.model === variantSourceModel.value) || list[0])?.model || ''
  },
  { immediate: true },
)
const byModel = computed(() => Object.fromEntries(imageModels.value.map((item) => [item.model, item])))
const modelPicker = ref<HTMLDetailsElement | null>(null)
const selectedChips = computed(() => imageModels.value.filter((item) => selected.value.includes(item.model)))
const selectedSummary = computed(() => {
  if (!selectedChips.value.length) return `选择要对比的模型（最多 ${MAX_COMPARE} 个）`
  return `已选 ${selectedChips.value.length} 个：${selectedChips.value.map((item) => item.display_name || item.model).join('、')}`
})

function isSelected(model: string): boolean { return selected.value.includes(model) }
function toggleModel(model: string): void {
  if (running.value) return
  if (isSelected(model)) {
    selected.value = selected.value.filter((item) => item !== model)
    error.value = ''
  } else if (selected.value.length < MAX_COMPARE) {
    selected.value = [...selected.value, model]
    error.value = ''
  } else {
    error.value = `最多同时对比 ${MAX_COMPARE} 个模型，请先取消一个`
  }
}
function clearSelectedModels(): void {
  if (running.value) return
  selected.value = []
  error.value = ''
}
function closeModelPicker(): void {
  const picker = modelPicker.value
  if (!picker?.open) return
  picker.open = false
  picker.querySelector('summary')?.focus()
}
function vendorFor(model: string): { icon: string; name: string } {
  const item = byModel.value[model]
  return { icon: item?.vendor_icon || '', name: item?.vendor || item?.display_name || model }
}
async function runOne(run: CompareRun, text: string): Promise<void> {
  run.status = 'running'
  run.error = ''
  run.images = []
  run.prompt = text
  const started = performance.now()
  try {
    const result = await workshopApi.generate({ prompt: text, model: run.model, n: count.value, size: size.value || null, quality: quality.value })
    run.images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!run.images.length) {
      run.status = 'error'
      run.error = result.message || '生成完成，但没有返回图片'
    } else run.status = 'done'
  } catch (err) {
    run.status = 'error'
    run.error = errorMessage(err, '生成失败，请稍后重试')
  } finally {
    run.ms = Math.round(performance.now() - started)
  }
}

async function runCompare(): Promise<void> {
  if (running.value) return
  const text = prompt.value.trim()
  if (!text) { error.value = '请输入提示词'; return }
  if (!imageModels.value.length) { error.value = imageModelsEmptyMessage.value || '当前没有可用图像模型'; return }
  if (!selected.value.length) { error.value = '请至少选择一个模型'; return }
  if (!selected.value.every((model) => imageModels.value.some((item) => item.model === model))) {
    error.value = '所选模型当前不可用，请重新选择模型'; return
  }
  const capabilityError = invalidCapabilityMessage()
  if (capabilityError) { error.value = capabilityError; return }
  error.value = ''
  runs.value = selected.value.map((model) => ({ model, prompt: text, status: 'running', images: [], error: '', ms: 0 }))
  await Promise.all(runs.value.map((run) => runOne(run, text)))
}

async function rerun(run: CompareRun): Promise<void> {
  if (running.value) return
  const text = prompt.value.trim() || run.prompt.trim()
  if (!text) return
  const capabilityError = invalidCapabilityMessage()
  if (capabilityError) {
    run.status = 'error'
    run.error = capabilityError
    return
  }
  if (!imageModels.value.some((item) => item.model === run.model)) {
    run.status = 'error'
    run.error = '该模型当前不可用于图像生成，请重新选择模型后再对比'
    return
  }
  await runOne(run, text)
}

function invalidCapabilityMessage(): string {
  if (!sizeOptions.value.some((option) => option.value === size.value)) {
    return '当前尺寸不被所选模型支持，请重新选择尺寸'
  }
  if (!countOptions.value.includes(count.value)) {
    return '当前张数超过所选模型的支持上限，请重新选择张数'
  }
  return ''
}

function saveRun(run: CompareRun): void {
  let added = 0
  for (const url of run.images) {
    if (addGenBoxLibrary({ url, prompt: run.prompt, model: run.model, source: 'compare' }) === 'added') added += 1
  }
  if (added) toastSuccess(`已存入媒体库 ${added} 张`)
  else if (run.images.length) toastSuccess('这些图片已在媒体库中')
}

function restoreRuns(): void {
  const stored = readStoredHistoryArray(GENBOX_COMPARE_RUNS_KEY, auth.user?.id)
  const restored: CompareRun[] = []
  for (const entry of stored) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const row = entry as Record<string, unknown>
    if (typeof row.model !== 'string' || !row.model.trim()) continue
    const wasRunning = row.status === 'running'
    let status: CompareRun['status'] = row.status === 'done' ? 'done' : 'error'
    const images = Array.isArray(row.images)
      ? row.images.map((url) => persistableImageUrl(url)).filter(Boolean).slice(0, 8)
      : []
    const rawError = typeof row.error === 'string' ? row.error.slice(0, 1000) : ''
    let runError = wasRunning ? INTERRUPTED_RUN_ERROR : rawError
    if (status === 'done' && !images.length) {
      status = 'error'
      runError = '图片链接未保留，可重新生成'
    }
    const ms = Number(row.ms)
    restored.push({
      model: row.model,
      prompt: typeof row.prompt === 'string' ? row.prompt : '',
      status,
      images,
      error: status === 'done' ? '' : runError,
      ms: Number.isFinite(ms) ? Math.max(0, Math.round(ms)) : 0,
    })
    if (restored.length >= MAX_STORED_COMPARE_RUNS) break
  }
  runs.value = restored
  // Restoring the prompt lets an interrupted/previous comparison be retried
  // immediately after a reload without retyping it.
  if (!prompt.value.trim() && restored.length && restored[0].prompt) prompt.value = restored[0].prompt
}

function persistRuns(): void {
  const payload = runs.value.slice(0, MAX_STORED_COMPARE_RUNS).map((run) => {
    const images = run.images.map((url) => persistableImageUrl(url)).filter(Boolean).slice(0, 8)
    const missingImages = run.status === 'done' && !images.length
    return {
      model: run.model,
      prompt: run.prompt,
      status: missingImages ? 'error' : run.status,
      images,
      error: missingImages ? '图片链接未保留，可重新生成' : run.error,
      ms: Number.isFinite(run.ms) ? run.ms : 0,
    }
  })
  writeStoredHistoryArray(GENBOX_COMPARE_RUNS_KEY, payload, auth.user?.id)
}

function clearRuns(): void {
  if (running.value || !runs.value.length) return
  if (!window.confirm('清空全部对比历史吗？仅清除本机当前账号的对比结果，不影响媒体库。')) return
  runs.value = []
  error.value = ''
  persistRuns()
  toastSuccess('已清空对比历史')
}

async function enhancePrompt(): Promise<void> {
  const text = prompt.value.trim()
  if (!text || assistBusy.value) return
  if (!chatModelAvailable.value) {
    error.value = chatModelsEmptyMessage.value || '当前没有可用文本模型'
    return
  }
  if (text.length > 4000) { error.value = '提示词超过 4000 字符，请缩短后再让助手优化'; return }
  assistBusy.value = true
  error.value = ''
  try {
    const result = await workshopApi.assistant({ message: `请把这段绘画提示词改写得更完整、更适合图像模型，保留原意与所有关键细节：\n${text}`, model: chatModel.value, history: [] })
    if (result.prompt) { prompt.value = result.prompt.slice(0, 50000); toastSuccess('已优化提示词，确认后开始对比') }
    else error.value = result.reply || '助手这次没有返回可用提示词'
  } catch (err) { error.value = errorMessage(err, '提示词优化失败，请稍后重试') }
  finally { assistBusy.value = false }
}

function openVariant(run: CompareRun, url: string): void {
  if (!url) return
  upscaleOpen.value = false
  variantRun.value = run
  variantSource.value = url
  variantSourceModel.value = run.model || ''
  variantPrompt.value = run.prompt || ''
  variantCount.value = Math.min(4, Math.max(1, run.images.length || 1))
  variantQuality.value = 'auto'
  variantError.value = ''
  variantResults.value = []
  variantModel.value = variantModels.value.find((m) => m.model === run.model)?.model || variantModels.value[0]?.model || ''
  variantOpen.value = true
}
function closeVariant(): void {
  if (!variantBusy.value) variantOpen.value = false
}
function variantSourceUrl(): string {
  try { return new URL(variantSource.value, window.location.origin).href } catch { return variantSource.value }
}
async function runVariant(): Promise<void> {
  if (variantBusy.value) return
  const message = variantPrompt.value.trim()
  if (!message) { variantError.value = '请输入变体提示词'; return }
  if (!variantModel.value) { variantError.value = '当前没有可用改图模型'; return }
  if (!variantSource.value) { variantError.value = '缺少参考原图'; return }
  variantBusy.value = true
  variantError.value = ''
  variantResults.value = []
  try {
    const result = await workshopApi.editByUrl({
      prompt: message,
      model: variantModel.value,
      n: variantCount.value,
      size: null,
      quality: variantQuality.value,
      image_url: variantSourceUrl(),
    })
    const urls = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!urls.length) throw new Error(result.message || '生成完成，但没有返回变体图片')
    variantResults.value = urls.map((url) => ({ url, prompt: message, model: variantModel.value }))
    let added = 0
    for (const url of urls) {
      if (addGenBoxLibrary({ url, prompt: message, model: variantModel.value, source: 'edit' }) === 'added') added += 1
    }
    if (variantRun.value) {
      variantRun.value.images = [...new Set([...variantRun.value.images, ...urls])]
    }
    toastSuccess(`已生成 ${urls.length} 张变体${added ? `，已存入媒体库 ${added} 张` : ''}`)
  } catch (err) {
    variantError.value = errorMessage(err, '变体生成失败，请稍后重试')
  } finally {
    variantBusy.value = false
  }
}

function openUpscale(url: string): void {
  if (!url) return
  variantOpen.value = false
  upscaleSource.value = url
  upscaleFactor.value = 2
  upscaleError.value = ''
  upscaleResult.value = null
  upscaleOpen.value = true
}
function closeUpscale(): void {
  if (!upscaleBusy.value) upscaleOpen.value = false
}
function useUpscaleResultAsSource(): void {
  if (!upscaleResult.value || upscaleBusy.value) return
  upscaleSource.value = upscaleResult.value.url
  upscaleResult.value = null
  upscaleError.value = ''
}
async function runUpscale(): Promise<void> {
  if (upscaleBusy.value || !upscaleSource.value) return
  upscaleBusy.value = true
  upscaleError.value = ''
  upscaleResult.value = null
  try {
    const response = await fetch(upscaleSource.value, { credentials: 'include' })
    if (!response.ok) throw new Error('无法读取当前图片，请先在媒体库中确认该图片仍可访问')
    const blob = await response.blob()
    if (!blob.type.startsWith('image/')) throw new Error('当前地址不是可读取的图片文件')
    const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : 'png'
    const form = new FormData()
    form.append('image', new File([blob], `genbox-upscale.${extension}`, { type: blob.type }))
    const result = await workshopApi.upscale(form, upscaleFactor.value)
    const item = result.data?.[0]
    if (!item?.url) throw new Error('超分结果缺少图片地址')
    upscaleResult.value = {
      url: item.url,
      width: Number(item.width) || 0,
      height: Number(item.height) || 0,
    }
    toastSuccess('超分完成，已存入媒体库')
  } catch (err) {
    upscaleError.value = errorMessage(err, '超分失败，请稍后重试')
  } finally {
    upscaleBusy.value = false
  }
}

restoreRuns()
watch(runs, persistRuns, { deep: true, immediate: true })
onBeforeUnmount(() => { cancelWorkshopTaskPolls() })

</script>

<style scoped>
.up-genbox__setup { padding: 18px; display: flex; flex-direction: column; gap: 9px; }
.up-genbox__prompt { resize: vertical; }
.up-genbox__prompthead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genbox__pickerwrap { display: flex; flex-direction: column; gap: 6px; }
.up-genbox__pickerhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genbox__picker { min-width: 0; }
.up-genbox__pickersummary { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; min-height: 38px; padding: 0 12px; border: 1px solid hsl(var(--input)); border-radius: 8px; background: hsl(var(--card)); color: hsl(var(--foreground)); font-size: 13px; line-height: 1.4; cursor: pointer; list-style: none; transition: border-color .14s ease, box-shadow .14s ease; }
.up-genbox__pickersummary::-webkit-details-marker { display: none; }
.up-genbox__pickersummary:hover { border-color: hsl(var(--foreground) / 0.32); }
.up-genbox__pickersummary:focus-visible { border-color: hsl(var(--primary)); outline: none; box-shadow: 0 0 0 3px hsl(var(--primary) / 0.16); }
.up-genbox__picker[open] .up-genbox__pickersummary { border-color: hsl(var(--primary)); }
.up-genbox__pickersummarytext { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.up-genbox__pickersummary .up-icon { flex: none; color: hsl(var(--muted-foreground)); transition: transform .14s ease; }
.up-genbox__picker[open] .up-genbox__pickersummary .up-icon { transform: rotate(180deg); }
.up-genbox__pickerpanel { display: flex; flex-direction: column; gap: 1px; max-height: 300px; margin-top: 6px; padding: 7px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--card)); box-shadow: 0 12px 26px rgb(0 0 0 / .12); overflow: auto; }
.up-genbox__pickerpanelhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 1px 4px 5px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-genbox__pickerrow { display: flex; align-items: center; gap: 8px; padding: 7px 5px; border-radius: 7px; cursor: pointer; font-size: 12px; }
.up-genbox__pickerrow:hover { background: hsl(var(--muted) / 0.55); }
.up-genbox__pickerrow.is-selected { background: hsl(var(--primary) / 0.08); }
.up-genbox__pickerrow.is-disabled { cursor: not-allowed; opacity: .62; }
.up-genbox__pickerrow input { flex: none; width: 14px; height: 14px; margin: 0; accent-color: hsl(var(--primary)); }
.up-genbox__pickername { display: flex; flex: 1 1 auto; flex-direction: column; gap: 1px; min-width: 0; overflow-wrap: anywhere; }
.up-genbox__pickername small { color: hsl(var(--muted-foreground)); font-size: 10px; font-weight: 400; }
.up-genbox__pickerprice { flex: none; margin-left: auto; color: hsl(var(--muted-foreground)); font-size: 11px; white-space: nowrap; }
.up-genbox__chips { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
.up-genbox__chip { display: inline-flex; align-items: center; gap: 3px; padding: 3px 4px 3px 8px; border: 1px solid hsl(var(--primary) / .28); border-radius: 999px; background: hsl(var(--primary) / .07); color: hsl(var(--foreground)); font-size: 11px; }
.up-genbox__chip button { display: inline-flex; align-items: center; justify-content: center; min-width: 24px; min-height: 24px; width: 24px; height: 24px; border: 0; border-radius: 50%; background: transparent; color: hsl(var(--muted-foreground)); cursor: pointer; font-size: 14px; line-height: 1; }
.up-genbox__chip button:hover:not(:disabled) { background: hsl(var(--primary) / .15); color: hsl(var(--foreground)); }
.up-genbox__chip button:disabled { cursor: not-allowed; opacity: .5; }
.up-genbox__advanced summary { cursor: pointer; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genbox__advgrid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 8px; }
.up-genbox__advgrid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genbox__foot { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.up-genbox__results { margin-top: 16px; }
.up-genbox__resulthead { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; }
.up-genbox__resulthead h2 { margin: 2px 0 0; }
.up-genboxgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 10px; align-items: start; }
.up-genboxcard { padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.up-genboxcard__head { display: flex; align-items: center; gap: 8px; }
.up-genboxcard__head div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.up-genboxcard__head strong { font-size: 13px; }
.up-genboxcard__head span { font-size: 11px; color: hsl(var(--muted-foreground)); overflow-wrap: anywhere; }
.up-genboxcard__wait { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 190px; color: hsl(var(--primary)); }
.up-genboxcard__error { padding: 20px 0; color: hsl(var(--tone-error-strong, 0 70% 45%)); font-size: 12px; overflow-wrap: anywhere; }
.up-genboxcard__images { display: grid; gap: 6px; }
.up-genboxcard__images img { display: block; width: 100%; aspect-ratio: 1 / 1; object-fit: cover; border-radius: 7px; background: hsl(var(--muted)); }
.up-genboxcard__images figcaption { margin-top: 2px; font-size: 11px; text-align: right; }
.up-genboxcard__foot { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.up-genboxcard__actions { display: flex; gap: 5px; flex-wrap: wrap; justify-content: flex-end; }
.up-genbox__upscale { display: flex; flex-direction: column; gap: 10px; }
.up-genbox__upscaleimg { display: flex; justify-content: center; padding: 8px; border-radius: 8px; background: hsl(var(--muted) / .4); }
.up-genbox__upscaleimg img { display: block; width: auto; max-width: 100%; max-height: 290px; object-fit: contain; border-radius: 5px; }
.up-genbox__upscalefield { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 0; padding: 9px 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; }
.up-genbox__upscalefield legend { padding: 0 4px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genbox__upscalefield label { display: flex; align-items: center; gap: 5px; font-size: 12px; }
.up-genbox__upscaleresult { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; padding: 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); }
.up-genbox__upscaleresult img { display: block; max-width: 100%; max-height: 260px; object-fit: contain; border-radius: 5px; }
.up-genbox__variant { display: flex; flex-direction: column; gap: 10px; }
.up-genbox__variantsource { display: flex; align-items: center; gap: 10px; padding: 7px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); }
.up-genbox__variantsource img { display: block; flex: none; width: 82px; height: 64px; object-fit: contain; border-radius: 5px; background: hsl(var(--muted) / .5); }
.up-genbox__variantsource div { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.up-genbox__variantsource strong { font-size: 12px; }
.up-genbox__variantsource small { color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.45; }
.up-genbox__variantgrid { display: grid; grid-template-columns: 1.5fr 0.7fr 0.8fr; gap: 8px; }
.up-genbox__variantgrid label { display: flex; flex-direction: column; gap: 4px; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genbox__variantresults { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.up-genbox__variantresults figure { margin: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card)); }
.up-genbox__variantresults img { display: block; width: 100%; aspect-ratio: 1 / 1; object-fit: contain; background: hsl(var(--muted) / .35); }
.up-genbox__variantresults figcaption { padding: 5px 7px; font-size: 11px; text-align: right; }
.up-genboxcard__images figcaption .up-link { margin-left: 6px; }
.up-genboxcard__images figcaption button.up-link { border: 0; background: transparent; padding: 0; font: inherit; cursor: pointer; }
@media (max-width: 640px) { .up-genbox__advgrid { grid-template-columns: 1fr; } .up-genbox__variantgrid { grid-template-columns: 1fr; } .up-genbox__foot { align-items: flex-start; flex-direction: column; } }
</style>
