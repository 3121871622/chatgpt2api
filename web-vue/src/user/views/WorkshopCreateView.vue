<template>
  <div class="up-view up-createview">
    <PageHead eyebrow="CREATIVE CREATE" :title="fromItem ? '从作品开始创作' : '开始创作'">
      <template #actions>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />返回创意工坊</RouterLink>
      </template>
      简单模式：提示词已为你填好，选模型后点「生成」。高级画布、图片编辑和创意助手将在后续按路线开放。
    </PageHead>

    <div v-if="fromError" class="up-alert up-alert--warning up-mb16" role="status">
      <UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ fromError }}</div>
    </div>

    <div class="up-creategrid">
      <section class="up-card up-createform">
        <div v-if="fromItem" class="up-createfrom">
          <img v-if="fromItem.cover_url" :src="fromItem.cover_url" :alt="fromItem.title" />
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

        <div v-if="imageModels.length" class="up-createform__models">
          <button v-for="m in imageModels" :key="m.model" type="button" class="up-createmodel" :class="{ 'is-active': model === m.model }" :aria-pressed="model === m.model" @click="model = m.model">
            <span class="up-createmodel__name">{{ m.display_name || m.model }}</span>
            <span class="up-createmodel__price">{{ m.effective_price_cents === 0 ? '免费' : `${formatMoney(m.effective_price_cents ?? m.price_cents)} / ${m.unit === 'image' ? '张' : m.unit}` }}</span>
          </button>
        </div>
        <p v-else-if="modelsLoaded" class="up-field__hint">当前分组暂无可用图像模型，请联系管理员在模型价格中启用图像模型。</p>

        <details class="up-createadvanced">
          <summary>更多设置</summary>
          <div class="up-createadvanced__grid">
            <div class="up-field">
              <label for="workshop-size">尺寸</label>
              <select id="workshop-size" v-model="size" class="up-input">
                <option value="">自动</option>
                <option value="1024x1024">1024 × 1024</option>
                <option value="1024x1536">1024 × 1536</option>
                <option value="1536x1024">1536 × 1024</option>
              </select>
            </div>
            <div class="up-field">
              <label for="workshop-count">生成张数</label>
              <select id="workshop-count" v-model.number="count" class="up-input">
                <option :value="1">1 张</option><option :value="2">2 张</option><option :value="3">3 张</option><option :value="4">4 张</option>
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
          <button type="button" class="up-btn up-btn--primary up-createform__submit" :disabled="generating || !prompt.trim() || !model" @click="generate">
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
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { billingApi, errorMessage, workshopApi } from '../api'
import { formatMoney } from '../format'
import { toastError, toastSuccess } from '../toast'
import type { PriceItem, WorkshopItem } from '../types'

const route = useRoute()
const fromId = computed(() => String(route.query.from || '').trim())
const fromItem = ref<WorkshopItem | null>(null)
const fromError = ref('')
const prompt = ref('')
const model = ref('')
const size = ref('')
const count = ref(1)
const quality = ref('auto')
const imageModels = ref<PriceItem[]>([])
const modelsLoaded = ref(false)
const generating = ref(false)
const generateError = ref('')
const resultImages = ref<{ url: string }[]>([])
const resultMeta = ref('')

async function loadModels(): Promise<void> {
  try {
    const result = await billingApi.pricing()
    imageModels.value = (result.items || []).filter((item) => item.kind === 'image')
    if (!model.value && imageModels.value.length) model.value = imageModels.value[0].model
  } catch (err) {
    generateError.value = errorMessage(err, '模型列表加载失败')
  } finally {
    modelsLoaded.value = true
  }
}

async function loadFrom(): Promise<void> {
  if (!fromId.value) return
  try {
    const result = await workshopApi.item(fromId.value)
    fromItem.value = result.item
    prompt.value = result.item.prompt || ''
    if (result.item.model) model.value = result.item.model
    const n = Number(result.item.params?.n || 1)
    if (n >= 1 && n <= 4) count.value = n
    size.value = ''
  } catch (err) {
    fromError.value = errorMessage(err, '原作品不存在或已下架，你可以在下方直接输入提示词创作')
  }
}

async function generate(): Promise<void> {
  if (generating.value) return
  const text = prompt.value.trim()
  if (!text) { toastError('请先输入提示词'); return }
  if (!model.value) { toastError('当前没有可用图像模型'); return }
  generating.value = true
  generateError.value = ''
  try {
    const result = await workshopApi.generate({ prompt: text, model: model.value, n: count.value, size: size.value || null, quality: quality.value })
    const images = (result.data || []).filter((item) => !!item.url).map((item) => ({ url: String(item.url) }))
    resultImages.value = images
    resultMeta.value = images.length ? `已生成 ${images.length} 张 · 使用模型 ${model.value}` : (result.message || '生成完成，但没有返回图片')
    if (!images.length) toastError(result.message || '生成完成，但没有返回图片')
    else toastSuccess(`已生成 ${images.length} 张图片`)
  } catch (err) {
    generateError.value = errorMessage(err, '生成失败，请稍后重试')
    toastError(generateError.value)
  } finally {
    generating.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadModels(), loadFrom()])
  if (!model.value && imageModels.value.length) model.value = imageModels.value[0].model
})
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
.up-creategrid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(320px, 0.95fr); align-items: start; gap: 14px; }
.up-createform { display: flex; flex-direction: column; gap: 14px; padding: 20px; }
.up-createfrom { display: flex; gap: 12px; align-items: center; padding: 10px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / 0.3); }
.up-createfrom img { width: 86px; height: 68px; flex: none; border-radius: 7px; object-fit: cover; }
.up-createfrom div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.up-createfrom strong { overflow: hidden; font-size: 14px; text-overflow: ellipsis; white-space: nowrap; }
.up-createfrom span { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-createform__prompt { width: 100%; min-height: 170px; resize: vertical; line-height: 1.65; }
.up-createform__models { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 7px; }
.up-createmodel { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; padding: 9px 10px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--card)); color: hsl(var(--foreground)); text-align: left; cursor: pointer; }
.up-createmodel:hover { border-color: hsl(var(--primary) / 0.4); }
.up-createmodel.is-active { border-color: hsl(var(--primary) / 0.55); background: hsl(var(--primary) / 0.08); }
.up-createmodel__name { max-width: 100%; overflow: hidden; font-size: 12px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.up-createmodel__price { color: hsl(var(--muted-foreground)); font-size: 10px; }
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
.up-createresult-loading .up-iconglyph { animation: up-spin 1.2s linear infinite; }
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
