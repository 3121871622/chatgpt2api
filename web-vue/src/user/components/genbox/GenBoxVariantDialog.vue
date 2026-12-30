<template>
  <AppDialog :open="true" title="生成变体" eyebrow="GENBOX · VARIANTS" width="720px" :closable="!busy" @close="requestClose">
    <div class="up-genboxvariant">
      <div v-if="source" class="up-genboxvariant__source">
        <img :src="source" alt="变体参考图" />
        <div>
          <strong>参考原图</strong>
          <small>{{ sourceModel || '原模型未知' }} · 变体使用当前账号余额计费，失败不扣费。</small>
        </div>
      </div>
      <p v-if="modelsLoading && !models.length" class="up-field__hint">正在读取支持改图的模型…</p>
      <p v-else-if="!models.length" class="up-field__hint">{{ modelsError || modelsEmptyMessage }}</p>
      <template v-else>
        <label for="genbox-variant-prompt" class="up-label">变体提示词</label>
        <textarea id="genbox-variant-prompt" v-model="message" class="up-textarea" rows="3" maxlength="50000" placeholder="描述希望变化的方向；默认沿用原结果提示词"></textarea>
        <div class="up-genboxvariant__grid">
          <label>模型
            <select v-model="model" class="up-input">
              <option v-for="m in models" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option>
            </select>
          </label>
          <label>变体数量
            <select v-model.number="count" class="up-input"><option v-for="n in 4" :key="n" :value="n">{{ n }} 张</option></select>
          </label>
          <label>质量
            <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select>
          </label>
        </div>
        <p class="up-field__hint">当前：{{ priceSummary }}。基于参考原图生成新变体；可改提示词，失败不扣费。</p>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
        <div v-if="results.length" class="up-genboxvariant__results">
          <figure v-for="(item, index) in results" :key="item.url">
            <img :src="item.url" :alt="`变体结果 ${index + 1}`" loading="lazy" />
            <figcaption><a :href="item.url" target="_blank" rel="noopener noreferrer" class="up-link">打开原图</a></figcaption>
          </figure>
        </div>
        <p v-if="results.length" class="up-field__hint">已生成 {{ results.length }} 张变体，已存入媒体库，可在「媒体库」中查看。</p>
      </template>
    </div>
    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="busy || !models.length || !model || !message.trim()" @click="run">
        <UiIcon :name="busy ? 'loader' : 'sparkles'" :size="15" />{{ busy ? '正在生成变体…' : '生成变体' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { errorMessage, workshopApi } from '../../api'
import { useCreativeCatalog } from '../../composables/useCreativeCatalog'
import { priceText } from '../../format'
import { addGenBoxLibrary } from '../../genboxLibrary'
import { toastSuccess } from '../../toast'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'

const props = withDefaults(defineProps<{
  source: string
  defaultPrompt?: string
  sourceModel?: string
}>(), { defaultPrompt: '', sourceModel: '' })

const emit = defineEmits<{ (event: 'close'): void }>()

const message = ref((props.defaultPrompt || '').slice(0, 50000))
const model = ref(props.sourceModel || '')
const count = ref(1)
const quality = ref('auto')
const busy = ref(false)
const error = ref('')
const results = ref<Array<{ url: string }>>([])

const {
  items: models,
  loading: modelsLoading,
  error: modelsError,
  emptyMessage: modelsEmptyMessage,
} = useCreativeCatalog('image.edit', model)

const priceSummary = computed(() => {
  const selected = models.value.find((item) => item.model === model.value)
  return selected ? priceText(selected) : '按所选模型价格计费'
})

const sourceUrl = computed(() => {
  try { return new URL(props.source, window.location.origin).href } catch { return props.source }
})

function requestClose(): void {
  if (!busy.value) emit('close')
}

async function run(): Promise<void> {
  if (busy.value) return
  const text = message.value.trim()
  if (!text) { error.value = '请输入变体提示词'; return }
  if (!model.value) { error.value = '当前没有可用改图模型'; return }
  if (!props.source) { error.value = '缺少参考原图'; return }
  busy.value = true
  error.value = ''
  results.value = []
  try {
    const result = await workshopApi.editByUrl({
      prompt: text,
      model: model.value,
      n: count.value,
      size: null,
      quality: quality.value,
      image_url: sourceUrl.value,
    })
    const urls = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!urls.length) throw new Error(result.message || '生成完成，但没有返回变体图片')
    results.value = urls.map((url) => ({ url }))
    let added = 0
    for (const url of urls) {
      if (addGenBoxLibrary({ url, prompt: text, model: model.value, source: 'edit' }) === 'added') added += 1
    }
    toastSuccess(`已生成 ${urls.length} 张变体${added ? `，已存入媒体库 ${added} 张` : ''}`)
  } catch (err) {
    error.value = errorMessage(err, '变体生成失败，请稍后重试')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.up-genboxvariant { display: flex; flex-direction: column; gap: 10px; }
.up-genboxvariant__source { display: flex; align-items: center; gap: 10px; padding: 7px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); }
.up-genboxvariant__source img { display: block; flex: none; width: 82px; height: 64px; object-fit: contain; border-radius: 5px; background: hsl(var(--muted) / .5); }
.up-genboxvariant__source div { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.up-genboxvariant__source strong { font-size: 12px; }
.up-genboxvariant__source small { color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.45; }
.up-genboxvariant__grid { display: grid; grid-template-columns: 1.5fr 0.7fr 0.8fr; gap: 8px; }
.up-genboxvariant__grid label { display: flex; flex-direction: column; gap: 4px; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genboxvariant__results { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.up-genboxvariant__results figure { margin: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card)); }
.up-genboxvariant__results img { display: block; width: 100%; aspect-ratio: 1 / 1; object-fit: contain; background: hsl(var(--muted) / .35); }
.up-genboxvariant__results figcaption { padding: 5px 7px; font-size: 11px; text-align: right; }
@media (max-width: 640px) {
  .up-genboxvariant__grid { grid-template-columns: 1fr; }
  .up-genboxvariant__source small { overflow-wrap: anywhere; }
}
</style>
