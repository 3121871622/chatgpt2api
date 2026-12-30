<template>
  <div class="up-view up-klongprompts">
    <PageHead eyebrow="对话画师 · 提示词画廊" title="对话画师 · 提示词画廊">
      <template #actions>
        <RouterLink to="/klong" class="up-btn"><UiIcon name="arrow-left" :size="15" />对话绘画</RouterLink>
      </template>
      从创意工坊的提示词库里搜索、按标签筛选；喜欢就复制，或一键带入 对话画师 Agent、图片创作台 或 无限画布。
    </PageHead>
    <KlongTabs active="prompts" />

    <div v-if="loading" class="up-alert" role="status"><UiIcon name="loader" :size="16" /><div class="up-alert__body">正在读取提示词画廊…</div></div>
    <div v-else-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ error }} <button type="button" class="up-linkbtn" @click="load">重试</button></div></div>
    <template v-else>
      <div class="up-klongprompts__tools">
        <div class="up-search">
          <UiIcon name="search" :size="16" class="up-search__icon" />
          <input v-model="query" class="up-input up-search__input" type="search" placeholder="搜索标题、提示词、作者或标签" aria-label="搜索提示词" />
        </div>
        <button v-if="tagFilter" type="button" class="up-linkbtn" @click="tagFilter = ''">清除标签：{{ tagFilter }}</button>
        <span class="up-field__hint">共 {{ totalCount || items.length }} 条 · 匹配 {{ filtered.length }} 条 · 已显示 {{ displayed.length }}</span>
      </div>
      <div v-if="allTags.length" class="up-wshoptags" role="group" aria-label="按标签筛选">
        <button type="button" class="up-wshoptag" :class="{ 'is-active': !tagFilter }" @click="tagFilter = ''">全部标签</button>
        <button v-for="tag in allTags" :key="tag" type="button" class="up-wshoptag" :class="{ 'is-active': tagFilter === tag }" @click="tagFilter = tag">{{ tag }}</button>
      </div>
      <div v-if="!filtered.length" class="up-klongprompts__empty">没有匹配的提示词，换一个关键词试试。</div>
      <div v-else class="up-klongpromptgrid">
        <article v-for="item in displayed" :key="item.id" class="up-card up-klongprompt">
          <img v-if="item.cover_url && !broken[item.id]" :src="item.cover_url" :alt="item.title" loading="lazy" @error="broken[item.id] = true" />
          <div v-else class="up-klongprompt__nocover"><UiIcon name="image" :size="24" /></div>
          <div class="up-klongprompt__body">
            <h3>{{ item.title }}</h3>
            <p>{{ item.prompt }}</p>
            <div v-if="(item.tags || []).length" class="up-pricecard__tags">
              <span v-for="tag in (item.tags || []).slice(0, 3)" :key="tag" class="up-pricetag">{{ tag }}</span>
            </div>
            <footer>
              <button type="button" class="up-btn up-btn--sm" @click="copyPrompt(item)"><UiIcon name="copy" :size="14" />复制</button>
              <button type="button" class="up-btn up-btn--sm up-btn--primary" @click="bringToKlong(item)">带入对话</button>
              <button type="button" class="up-btn up-btn--sm" @click="bringToStudio(item)">带入图片台</button>
              <button type="button" class="up-btn up-btn--sm" @click="bringToCanvas(item)">带入画布</button>
            </footer>
          </div>
        </article>
      </div>
      <div v-if="filtered.length > limit" class="up-klongprompts__more">
        <button type="button" class="up-btn" @click="limit += 24">加载更多</button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import KlongTabs from '../components/KlongTabs.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { copyText } from '../clipboard'
import { toastError, toastSuccess } from '../toast'
import type { WorkshopItem } from '../types'

const router = useRouter()
const items = ref<WorkshopItem[]>([])
const totalCount = ref(0)
const loading = ref(true)
const error = ref('')
const query = ref('')
const tagFilter = ref('')
const limit = ref(24)
const broken = ref<Record<number, boolean>>({})
const allTags = computed(() => {
  const counts = new Map<string, number>()
  for (const item of items.value) for (const tag of item.tags || []) counts.set(tag, (counts.get(tag) || 0) + 1)
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([tag]) => tag)
})
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  return items.value.filter((item) => {
    if (tagFilter.value && !(item.tags || []).includes(tagFilter.value)) return false
    if (!q) return true
    return [item.title, item.prompt, item.description || '', item.author || '', ...(item.tags || [])].join('\n').toLowerCase().includes(q)
  })
})
const displayed = computed(() => filtered.value.slice(0, limit.value))
watch([query, tagFilter], () => { limit.value = 24 })

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await workshopApi.itemsCompact()
    items.value = result.items || []
    totalCount.value = Number(result.total) || items.value.length
  } catch (err) { error.value = errorMessage(err, '提示词画廊加载失败') }
  finally { loading.value = false }
}
async function fullItem(item: WorkshopItem): Promise<WorkshopItem> {
  if (!item.compact) return item
  const result = await workshopApi.item(item.id)
  return result.item || item
}
async function copyPrompt(item: WorkshopItem): Promise<void> {
  try {
    const full = await fullItem(item)
    if (await copyText(full.prompt)) toastSuccess('提示词已复制')
    else toastError('复制失败，请手动选择提示词')
  } catch (err) {
    toastError(errorMessage(err, '完整提示词加载失败，请稍后重试'))
  }
}
async function bringToKlong(item: WorkshopItem): Promise<void> {
  try {
    const full = await fullItem(item)
    try { sessionStorage.setItem('qm_klong_prefill', full.prompt) } catch { /* noop */ }
    toastSuccess('已带入对话画师输入框')
    void router.push('/klong')
  } catch (err) {
    toastError(errorMessage(err, '完整提示词加载失败，请稍后重试'))
  }
}
async function bringToStudio(item: WorkshopItem): Promise<void> {
  try {
    const full = await fullItem(item)
    try { sessionStorage.setItem('qm_klong_studio_prefill', full.prompt) } catch { /* noop */ }
    toastSuccess('已带入图片创作台提示词输入框')
    void router.push('/klong/studio')
  } catch (err) {
    toastError(errorMessage(err, '完整提示词加载失败，请稍后重试'))
  }
}
async function bringToCanvas(item: WorkshopItem): Promise<void> {
  try {
    const full = await fullItem(item)
    try { sessionStorage.setItem('qm_canvas_prefill', full.prompt) } catch { /* noop */ }
    toastSuccess('已带入无限画布提示词输入框')
    void router.push('/canvas')
  } catch (err) {
    toastError(errorMessage(err, '完整提示词加载失败，请稍后重试'))
  }
}
onMounted(load)
</script>

<style scoped>
.up-klongprompts__tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 9px; }
.up-klongprompts__tools .up-search { flex: 1 1 260px; }
.up-klongpromptgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 245px), 1fr)); gap: 10px; margin-top: 10px; }
.up-klongprompt { overflow: hidden; display: flex; flex-direction: column; }
.up-klongprompt > img, .up-klongprompt__nocover { width: 100%; aspect-ratio: 4 / 3; object-fit: cover; display: block; background: hsl(var(--muted)); }
.up-klongprompt__nocover { display: flex; align-items: center; justify-content: center; color: hsl(var(--muted-foreground)); }
.up-klongprompt__body { padding: 10px; display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 0; }
.up-klongprompt__body h3 { margin: 0; font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.up-klongprompt__body > p { margin: 0; font-size: 11px; line-height: 1.55; color: hsl(var(--muted-foreground)); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.up-klongprompt__body footer { display: flex; flex-wrap: wrap; gap: 5px; margin-top: auto; padding-top: 5px; }
.up-klongprompts__more { display: flex; justify-content: center; padding-top: 15px; }
.up-klongprompts__empty { padding: 35px 10px; text-align: center; color: hsl(var(--muted-foreground)); font-size: 12px; }
@media (max-width: 640px) {
  .up-klongprompts__tools .up-search { flex-basis: 100%; }
  .up-klongprompt__body footer .up-btn { min-height: 40px; }
}
</style>
