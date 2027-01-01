<template>
  <div class="up-view up-klongprompts">
    <PageHead eyebrow="对话画师 · 提示词画廊" title="对话画师 · 提示词画廊">
      <template #actions>
        <RouterLink to="/klong" class="up-btn"><UiIcon name="arrow-left" :size="15" />对话绘画</RouterLink>
      </template>
      从创意工坊的提示词库里搜索、按分类、来源或标签筛选；喜欢就复制，或一键带入 对话画师 Agent、图片创作台 或 无限画布。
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
        <label v-if="categoryOptions.length" class="up-klongselect">
          <span class="up-klongselect__label">分类</span>
          <select
            v-model="categoryFilter"
            class="up-input up-klongselect__control"
            aria-label="按分类筛选提示词"
            :title="categoryFilter ? `分类：${categoryFilter}` : '按分类筛选提示词'"
          >
            <option value="">全部分类</option>
            <option v-for="option in categoryOptions" :key="option" :value="option">{{ option }}</option>
          </select>
        </label>
        <label v-if="sourceOptions.length" class="up-klongselect">
          <span class="up-klongselect__label">来源</span>
          <select
            v-model="sourceFilter"
            class="up-input up-klongselect__control"
            aria-label="按来源筛选提示词"
            :title="sourceFilter ? `来源：${sourceFilter}` : '按来源筛选提示词'"
          >
            <option value="">全部来源</option>
            <option v-for="option in sourceOptions" :key="option" :value="option">{{ option }}</option>
          </select>
        </label>
        <button
          type="button"
          class="up-klongfavfilter"
          :class="{ 'is-active': favoritesOnly }"
          :aria-pressed="favoritesOnly"
          :aria-label="`只看收藏（已收藏 ${favoriteIds.length} 条提示词）`"
          :title="favoritesOnly ? '关闭只看收藏' : '只看我收藏的提示词'"
          @click="favoritesOnly = !favoritesOnly"
        >
          <svg class="up-klongfavfilter__icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M12 2.75l2.79 5.65 6.24.91-4.52 4.4 1.07 6.21L12 16.99l-5.58 2.93 1.07-6.21-4.52-4.4 6.24-.91L12 2.75z" />
          </svg>
          <span>只看收藏</span>
          <span class="up-klongfavfilter__count" aria-hidden="true">{{ favoriteIds.length }}</span>
        </button>
        <span class="up-field__hint">共 {{ totalCount || items.length }} 条 · 匹配 {{ filtered.length }} 条 · 已显示 {{ displayed.length }}</span>
      </div>
      <p v-if="favoriteWriteFailed" class="up-klongstoragehint" role="status">
        <UiIcon name="info" :size="13" />
        本地存储不可用：收藏只在本次打开期间有效，刷新后会丢失。
      </p>
      <div v-if="allTags.length" class="up-wshoptags" role="group" aria-label="按标签筛选">
        <button type="button" class="up-wshoptag" :class="{ 'is-active': !tagFilter }" :aria-pressed="!tagFilter" @click="tagFilter = ''">全部标签</button>
        <button v-for="tag in allTags" :key="tag" type="button" class="up-wshoptag" :class="{ 'is-active': tagFilter === tag }" :aria-pressed="tagFilter === tag" @click="tagFilter = tag">{{ tag }}</button>
      </div>
      <div v-if="activeFilters.length" class="up-klongactivefilters" role="group" aria-label="当前筛选条件">
        <span class="up-klongfilterlabel">当前筛选</span>
        <button
          v-for="filter in activeFilters"
          :key="filter.kind"
          type="button"
          class="up-klongfilterpill"
          :aria-label="`移除筛选条件：${filter.label}`"
          @click="removeFilter(filter.kind)"
        >
          <span class="up-klongfilterpill__text">{{ filter.label }}</span>
          <UiIcon name="circle-x" :size="13" />
        </button>
        <button type="button" class="up-linkbtn up-klongactivefilters__clear" @click="clearFilters">清空全部</button>
      </div>
      <div v-if="!filtered.length" class="up-klongprompts__empty" role="status">
        <p class="up-klongprompts__emptytitle">{{ emptyTitle }}</p>
        <p class="up-klongprompts__emptyhint">{{ emptyMessage }}</p>
        <div v-if="favoriteEmpty || hasActiveFilters" class="up-klongprompts__emptyactions">
          <button v-if="favoriteEmpty" type="button" class="up-btn up-btn--sm up-btn--primary" @click="clearFilters">显示全部提示词</button>
          <template v-else>
            <button v-if="hasActiveFilters" type="button" class="up-btn up-btn--sm" @click="clearFilters">清空筛选</button>
            <button v-if="favoritesOnly" type="button" class="up-btn up-btn--sm" @click="favoritesOnly = false">关闭只看收藏</button>
          </template>
        </div>
      </div>
      <div v-else class="up-klongpromptgrid">
        <article v-for="item in displayed" :key="item.id" class="up-card up-klongprompt">
          <img v-if="item.cover_url && !broken[item.id]" :src="item.cover_url" :alt="item.title" loading="lazy" @error="broken[item.id] = true" />
          <div v-else class="up-klongprompt__nocover"><UiIcon name="image" :size="24" /></div>
          <KlongPromptFavoriteButton
            variant="overlay"
            :pressed="isFavorite(item.id)"
            :item-title="item.title"
            @toggle="toggleFavorite(item)"
          />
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
import KlongPromptFavoriteButton from '../components/klong/KlongPromptFavoriteButton.vue'
import KlongTabs from '../components/KlongTabs.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { copyText } from '../clipboard'
import { useUserAuthStore } from '../stores/auth'
import { toastError, toastInfo, toastSuccess } from '../toast'
import type { WorkshopItem } from '../types'
import {
  klongPromptActiveFilters,
  klongPromptCategoryOptions,
  klongPromptMatchesFilters,
  klongPromptSourceOptions,
} from '../components/klong/klongPromptFilters'
import type { KlongPromptFilterKind, KlongPromptFilterState } from '../components/klong/klongPromptFilters'
import { KLONG_PROMPT_FAVORITES_LIMIT } from '../components/klong/klongPromptFavorites'
import { useKlongPromptFavorites } from '../components/klong/useKlongPromptFavorites'

const router = useRouter()
const auth = useUserAuthStore()
const {
  favoriteIds,
  writeFailed: favoriteWriteFailed,
  isFavorite,
  toggleFavorite: toggleFavoriteById,
} = useKlongPromptFavorites(() => auth.user?.id)

const items = ref<WorkshopItem[]>([])
const totalCount = ref(0)
const loading = ref(true)
const error = ref('')
const query = ref('')
const categoryFilter = ref('')
const sourceFilter = ref('')
const tagFilter = ref('')
const favoritesOnly = ref(false)
const limit = ref(24)
const broken = ref<Record<number, boolean>>({})
const allTags = computed(() => {
  const counts = new Map<string, number>()
  for (const item of items.value) for (const tag of item.tags || []) counts.set(tag, (counts.get(tag) || 0) + 1)
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([tag]) => tag)
})
const categoryOptions = computed(() => klongPromptCategoryOptions(items.value))
const sourceOptions = computed(() => klongPromptSourceOptions(items.value))
const filterState = computed<KlongPromptFilterState>(() => ({
  query: query.value,
  category: categoryFilter.value,
  source: sourceFilter.value,
  tag: tagFilter.value,
  favoritesOnly: favoritesOnly.value,
  favoriteIds: favoriteIds.value,
}))
const activeFilters = computed(() => klongPromptActiveFilters(filterState.value))
const hasActiveFilters = computed(() => activeFilters.value.length > 0)
const filtered = computed(() => items.value.filter((item) => klongPromptMatchesFilters(item, filterState.value)))
const displayed = computed(() => filtered.value.slice(0, limit.value))
const favoriteEmpty = computed(() => favoritesOnly.value && favoriteIds.value.length === 0)
const emptyTitle = computed(() => {
  if (favoriteEmpty.value) return '还没有收藏'
  if (favoritesOnly.value) return '没有符合当前筛选的收藏'
  return '没有匹配的提示词'
})
const emptyMessage = computed(() => {
  if (favoriteEmpty.value) return '点亮提示词卡片右上角的 ☆ 就能把它收藏起来；收藏按登录账号保存在本机浏览器里。'
  if (!activeFilters.value.length) return '提示词库里暂时没有可显示的内容。'
  const labels = activeFilters.value.map((filter) => filter.label).join('、')
  if (favoritesOnly.value) {
    return `已收藏 ${favoriteIds.value.length} 条，但已加载的提示词里没有符合 ${labels} 的。可以换个关键词，或清空筛选后再试。`
  }
  return `没有找到符合 ${labels} 的提示词，换个关键词或清空筛选再试。`
})
watch([query, categoryFilter, sourceFilter, tagFilter, favoritesOnly], () => { limit.value = 24 })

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
function toggleFavorite(item: WorkshopItem): void {
  const result = toggleFavoriteById(item.id)
  if (result.outcome === 'full') {
    toastError(`最多收藏 ${KLONG_PROMPT_FAVORITES_LIMIT} 条提示词，请先取消部分收藏`)
    return
  }
  if (result.outcome === 'added') toastSuccess('已收藏，打开「只看收藏」即可集中查看')
  else if (result.outcome === 'removed') toastInfo('已取消收藏')
}
function clearFilters(): void {
  query.value = ''
  categoryFilter.value = ''
  sourceFilter.value = ''
  tagFilter.value = ''
  favoritesOnly.value = false
}
function removeFilter(kind: KlongPromptFilterKind): void {
  if (kind === 'query') query.value = ''
  else if (kind === 'category') categoryFilter.value = ''
  else if (kind === 'source') sourceFilter.value = ''
  else if (kind === 'tag') tagFilter.value = ''
  else if (kind === 'favorite') favoritesOnly.value = false
}
onMounted(load)
</script>

<style scoped>
.up-klongprompts__tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 9px; }
.up-klongprompts__tools .up-search { flex: 1 1 260px; }
.up-klongfavfilter { display: inline-flex; align-items: center; gap: 5px; min-height: 30px; padding: 0 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / 0.3); color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1; cursor: pointer; }
.up-klongfavfilter:hover { color: hsl(var(--foreground)); border-color: hsl(var(--primary) / 0.35); }
.up-klongfavfilter.is-active { border-color: hsl(var(--primary) / 0.4); background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); }
.up-klongfavfilter:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-klongfavfilter__icon { flex: none; width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linejoin: round; }
.up-klongfavfilter.is-active .up-klongfavfilter__icon { fill: currentColor; }
.up-klongfavfilter__count { display: inline-flex; align-items: center; justify-content: center; min-width: 17px; height: 17px; padding: 0 4px; border-radius: 999px; background: hsl(var(--card)); color: inherit; font-family: var(--font-mono); font-size: 10px; line-height: 1; }
.up-klongselect { display: inline-flex; align-items: center; gap: 5px; min-width: 0; }
.up-klongselect__label { flex: none; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-klongselect__control { width: auto; max-width: 190px; height: 30px; min-height: 30px; padding: 0 24px 0 8px; font-size: 11px; }
.up-klongstoragehint { display: flex; align-items: center; gap: 5px; margin: -2px 0 10px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-wshoptags { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; margin-bottom: 10px; }
.up-wshoptag { max-width: 100%; padding: 4px 9px; border: 1px solid hsl(var(--border)); border-radius: 999px; background: transparent; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.4; overflow-wrap: anywhere; cursor: pointer; }
.up-wshoptag:hover { color: hsl(var(--foreground)); border-color: hsl(var(--primary) / 0.35); }
.up-wshoptag.is-active { border-color: hsl(var(--primary) / 0.4); background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); }
.up-klongactivefilters { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; margin-bottom: 8px; }
.up-klongfilterlabel { flex: none; margin-right: 1px; color: hsl(var(--muted-foreground)); font-size: 10px; font-weight: 600; letter-spacing: 0.04em; }
.up-klongfilterpill { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: 100%; min-height: 24px; padding: 3px 8px; border: 1px solid hsl(var(--primary) / 0.4); border-radius: 999px; background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); font-size: 11px; line-height: 1.4; cursor: pointer; }
.up-klongfilterpill:hover { border-color: hsl(var(--primary) / 0.7); }
.up-klongfilterpill:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-klongfilterpill__text { min-width: 0; overflow-wrap: anywhere; text-align: left; }
.up-klongactivefilters__clear { flex: none; }
.up-klongpromptgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 245px), 1fr)); gap: 10px; margin-top: 10px; }
.up-klongprompt { position: relative; overflow: hidden; display: flex; flex-direction: column; }
.up-klongprompt > img, .up-klongprompt__nocover { width: 100%; aspect-ratio: 4 / 3; object-fit: cover; display: block; background: hsl(var(--muted)); }
.up-klongprompt__nocover { display: flex; align-items: center; justify-content: center; color: hsl(var(--muted-foreground)); }
.up-klongprompt__body { padding: 10px; display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 0; }
.up-klongprompt__body h3 { margin: 0; font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.up-klongprompt__body > p { margin: 0; font-size: 11px; line-height: 1.55; color: hsl(var(--muted-foreground)); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.up-klongprompt__body footer { display: flex; flex-wrap: wrap; gap: 5px; margin-top: auto; padding-top: 5px; }
.up-klongprompts__more { display: flex; justify-content: center; padding-top: 15px; }
.up-klongprompts__empty { padding: 35px 10px; text-align: center; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-klongprompts__emptytitle { margin: 0 0 6px; color: hsl(var(--foreground)); font-size: 15px; font-weight: 650; }
.up-klongprompts__emptyhint { margin: 0 auto 12px; max-width: 520px; line-height: 1.7; }
.up-klongprompts__emptyactions { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
@media (max-width: 640px) {
  .up-klongprompts__tools .up-search { flex-basis: 100%; }
  .up-klongprompt__body footer .up-btn { min-height: 40px; }
  .up-klongfavfilter { min-height: 32px; }
  .up-klongselect { flex: 1 1 150px; }
  .up-klongselect__control { flex: 1 1 auto; width: 100%; max-width: none; min-width: 0; min-height: 36px; }
  .up-wshoptag { min-height: 32px; padding: 5px 11px; }
  .up-klongfilterpill { min-height: 30px; }
  .up-klongfilterlabel { width: 100%; }
}
</style>
