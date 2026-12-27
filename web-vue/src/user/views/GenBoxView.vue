<template>
  <div class="up-view up-genbox">
    <PageHead eyebrow="GENBOX · MULTI-MODEL COMPARE" title="GenBox 创作台">
      <template #actions>
        <RouterLink to="/genbox/library" class="up-btn">媒体库</RouterLink>
        <RouterLink to="/genbox/expand" class="up-btn">扩图</RouterLink>
        <RouterLink to="/genbox/cutout" class="up-btn">抠图</RouterLink>
        <RouterLink to="/genbox/edit" class="up-btn"><UiIcon name="image" :size="15" />精准改图</RouterLink>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />创意工坊</RouterLink>
      </template>
      同一段提示词并排比较多个模型。GenBox 的独立菜单先迁移“多模型对比”；精准改图、扩图、版本对比、素材库等按功能矩阵继续迁入本菜单。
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
      <div class="up-genbox__models" role="group" aria-label="选择对比模型">
        <button v-for="m in imageModels" :key="m.model" type="button" class="up-genbox__model" :class="{ 'is-active': isSelected(m.model) }" :aria-pressed="isSelected(m.model)" :disabled="running" @click="toggleModel(m.model)">
          <ProviderIcon :icon="m.vendor_icon" :name="m.vendor || m.display_name || m.model" :size="20" />
          <span>{{ m.display_name || m.model }}</span>
          <small>{{ priceText(m) }}</small>
          <UiIcon v-if="isSelected(m.model)" name="check" :size="15" />
        </button>
      </div>
      <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取可用图像模型…</p>
      <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
      <details class="up-genbox__advanced">
        <summary>更多设置</summary>
        <div class="up-genbox__advgrid">
          <label>尺寸
            <select v-model="size" class="up-input"><option value="">自动</option><option value="1024x1024">1024 × 1024</option><option value="1024x1536">1024 × 1536</option><option value="1536x1024">1536 × 1024</option></select>
          </label>
          <label>每模型张数
            <select v-model.number="count" class="up-input"><option :value="1">1 张</option><option :value="2">2 张</option></select>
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
      <div class="up-genbox__resulthead"><p class="up-kicker">COMPARE RESULTS</p><h2>并排对比</h2></div>
      <div class="up-genboxgrid">
        <article v-for="run in runs" :key="run.model" class="up-card up-genboxcard" :class="`is-${run.status}`">
          <header class="up-genboxcard__head">
            <ProviderIcon :icon="vendorFor(run.model).icon" :name="run.model" :size="22" />
            <div><strong>{{ vendorFor(run.model).name }}</strong><span class="up-mono">{{ run.model }}</span></div>
          </header>
          <div v-if="run.status === 'running'" class="up-genboxcard__wait"><UiIcon name="loader" :size="20" /><span>生成中…</span></div>
          <div v-else-if="run.status === 'error'" class="up-genboxcard__error">{{ run.error }}</div>
          <div v-else class="up-genboxcard__images">
            <figure v-for="(url, index) in run.images" :key="url"><img :src="url" :alt="`${run.model} 结果 ${index + 1}`" loading="lazy" /><figcaption><a :href="url" target="_blank" rel="noopener noreferrer" class="up-link">原图</a><RouterLink :to="{ path: '/genbox/edit', query: { from: url } }" class="up-link">去改图</RouterLink></figcaption></figure>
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
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import PageHead from '../components/PageHead.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { priceText } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { toastSuccess } from '../toast'

type CompareRun = { model: string; prompt: string; status: 'running' | 'done' | 'error'; images: string[]; error: string; ms: number }
const MAX_COMPARE = 4
const prompt = ref('')
const size = ref('')
const count = ref(1)
const quality = ref('auto')
const chatModel = ref('')
const assistBusy = ref(false)
const selected = ref<string[]>([])
const error = ref('')
const runs = ref<CompareRun[]>([])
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
const modelsError = computed(() => imageModelsError.value || chatModelsError.value || '')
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
const byModel = computed(() => Object.fromEntries(imageModels.value.map((item) => [item.model, item])))

function isSelected(model: string): boolean { return selected.value.includes(model) }
function toggleModel(model: string): void {
  if (isSelected(model)) selected.value = selected.value.filter((item) => item !== model)
  else if (selected.value.length < MAX_COMPARE) selected.value = [...selected.value, model]
  else error.value = `最多同时对比 ${MAX_COMPARE} 个模型，请先取消一个`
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
  error.value = ''
  runs.value = selected.value.map((model) => ({ model, prompt: text, status: 'running', images: [], error: '', ms: 0 }))
  await Promise.all(runs.value.map((run) => runOne(run, text)))
}

async function rerun(run: CompareRun): Promise<void> {
  if (running.value || !prompt.value.trim()) return
  if (!imageModels.value.some((item) => item.model === run.model)) {
    run.status = 'error'
    run.error = '该模型当前不可用于图像生成，请重新选择模型后再对比'
    return
  }
  await runOne(run, prompt.value.trim())
}

function saveRun(run: CompareRun): void {
  let added = 0
  for (const url of run.images) {
    if (addGenBoxLibrary({ url, prompt: run.prompt, model: run.model, source: 'compare' }) === 'added') added += 1
  }
  if (added) toastSuccess(`已存入媒体库 ${added} 张`)
  else if (run.images.length) toastSuccess('这些图片已在媒体库中')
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

</script>

<style scoped>
.up-genbox__setup { padding: 18px; display: flex; flex-direction: column; gap: 9px; }
.up-genbox__prompt { resize: vertical; }
.up-genbox__prompthead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genbox__models { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 6px; }
.up-genbox__model { display: flex; align-items: center; gap: 7px; text-align: left; border: 1px solid hsl(var(--border)); border-radius: 9px; background: transparent; color: hsl(var(--foreground)); padding: 8px 9px; cursor: pointer; font-size: 12px; }
.up-genbox__model small { color: hsl(var(--muted-foreground)); margin-left: auto; white-space: nowrap; }
.up-genbox__model.is-active { border-color: hsl(var(--primary)); background: hsl(var(--primary) / 0.08); }
.up-genbox__model:disabled { cursor: not-allowed; opacity: .65; }
.up-genbox__advanced summary { cursor: pointer; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genbox__advgrid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 8px; }
.up-genbox__advgrid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genbox__foot { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.up-genbox__results { margin-top: 16px; }
.up-genbox__resulthead { margin-bottom: 8px; }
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
@media (max-width: 640px) { .up-genbox__advgrid { grid-template-columns: 1fr; } .up-genbox__foot { align-items: flex-start; flex-direction: column; } }
</style>
