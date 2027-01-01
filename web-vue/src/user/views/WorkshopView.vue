<template>
  <div class="up-view up-workshopview">
    <PageHead eyebrow="CREATIVE WORKSHOP" title="创意工坊">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="loading ? '正在刷新' : '刷新创意工坊'"
          :title="loading ? '正在刷新' : '刷新'"
          :disabled="loading"
          @click="load"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/workshop/create" class="up-btn up-btn--primary">
          <UiIcon name="sparkles" :size="15" />自由创作
        </RouterLink>
        <RouterLink to="/canvas" class="up-btn">
          <UiIcon name="dashboard" :size="15" />无限画布
        </RouterLink>
      </template>
      从喜欢的作品开始，一键复制提示词或带入模型参数开始创作；工坊作品由管理员策展。
    </PageHead>

    <StateBox v-if="loading && !items.length" title="正在加载创意作品" message="正在读取工坊作品列表。" tone="muted">
      <div class="up-skelrows" aria-hidden="true"><div class="up-skel up-skel--row"></div></div>
    </StateBox>
    <StateBox v-else-if="error && !items.length" tone="error" title="创意工坊加载失败" :message="error">
      <button type="button" class="up-btn up-btn--sm" @click="load">重试</button>
    </StateBox>
    <template v-else>
      <div v-if="error" class="up-alert up-alert--warning up-mb16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">作品可能不是最新：{{ error }} <button type="button" class="up-linkbtn" @click="load">重试</button></div>
      </div>

      <section class="up-wshophero">
        <div>
          <p class="up-kicker">PROMPT · RESULT · CREATE</p>
          <h2>看看别人怎么做，然后做一张你自己的</h2>
          <p>画廊里的每张作品都带有完整提示词与可复用的模型设置。喜欢就复制，或者直接「开始创作」——提示词会自动带入。</p>
        </div>
        <div class="up-wshophero__counts">
          <strong>{{ totalCount }}</strong>
          <span>件精选作品</span>
          <span class="up-wshophero__favcount" :title="`当前账号在本浏览器收藏了 ${favoriteIds.length} 件作品`">收藏 {{ favoriteIds.length }}</span>
        </div>
      </section>

      <div class="up-wshoptools">
        <div class="up-search up-wshoptools__search">
          <UiIcon name="search" :size="16" class="up-search__icon" />
          <input v-model="query" class="up-input up-search__input" type="search" placeholder="搜索作品、提示词、作者、分类或标签" aria-label="搜索创意作品" />
        </div>
        <div class="up-wshoptools__filters">
          <div class="up-viewtoggle" role="group" aria-label="作品类型">
            <button type="button" :class="{ 'is-active': typeFilter === 'all' }" :aria-pressed="typeFilter === 'all'" @click="typeFilter = 'all'">全部</button>
            <button type="button" :class="{ 'is-active': typeFilter === 'image' }" :aria-pressed="typeFilter === 'image'" @click="typeFilter = 'image'">图片</button>
            <button type="button" :class="{ 'is-active': typeFilter === 'video' }" :aria-pressed="typeFilter === 'video'" @click="typeFilter = 'video'">视频</button>
          </div>
          <button
            type="button"
            class="up-wshopfavfilter"
            :class="{ 'is-active': favoritesOnly }"
            :aria-pressed="favoritesOnly"
            :aria-label="`只看收藏（已收藏 ${favoriteIds.length} 件）`"
            :title="favoritesOnly ? '关闭只看收藏' : '只看我收藏的作品'"
            @click="favoritesOnly = !favoritesOnly"
          >
            <svg class="up-wshopfavfilter__icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M12 2.75l2.79 5.65 6.24.91-4.52 4.4 1.07 6.21L12 16.99l-5.58 2.93 1.07-6.21-4.52-4.4 6.24-.91L12 2.75z" />
            </svg>
            <span>只看收藏</span>
            <span class="up-wshopfavfilter__count">{{ favoriteIds.length }}</span>
          </button>
        </div>
      </div>
      <p v-if="favoriteWriteFailed" class="up-wshopstoragehint" role="status">
        <UiIcon name="info" :size="13" />
        本地存储不可用：收藏只在本次打开期间有效，刷新后会丢失。
      </p>
      <div v-if="categoryOptions.length" class="up-wshopcats" role="group" aria-label="按分类筛选">
        <span class="up-wshopfilterlabel" aria-hidden="true">分类</span>
        <button type="button" class="up-wshoptag up-wshopcat" :class="{ 'is-active': !categoryFilter }" :aria-pressed="!categoryFilter" @click="categoryFilter = ''">全部分类</button>
        <button
          v-for="option in categoryOptions"
          :key="option.value"
          type="button"
          class="up-wshoptag up-wshopcat"
          :class="{ 'is-active': categoryFilter === option.value }"
          :aria-pressed="categoryFilter === option.value"
          @click="categoryFilter = option.value"
        >{{ option.label }}</button>
      </div>
      <div v-if="allTags.length" class="up-wshoptags" role="group" aria-label="按标签筛选">
        <span class="up-wshopfilterlabel" aria-hidden="true">标签</span>
        <button type="button" class="up-wshoptag" :class="{ 'is-active': !tagFilter }" :aria-pressed="!tagFilter" @click="tagFilter = ''">全部标签</button>
        <button v-for="tag in allTags" :key="tag" type="button" class="up-wshoptag" :class="{ 'is-active': tagFilter === tag }" :aria-pressed="tagFilter === tag" @click="tagFilter = tag">{{ tag }}</button>
      </div>

      <div v-if="activeFilters.length" class="up-wshopactivefilters" role="group" aria-label="当前筛选条件">
        <span class="up-wshopfilterlabel">当前筛选</span>
        <button
          v-for="filter in activeFilters"
          :key="filter.kind"
          type="button"
          class="up-wshopfilterpill"
          :aria-label="`移除筛选条件：${filter.label}`"
          @click="removeFilter(filter.kind)"
        >
          <span class="up-wshopfilterpill__text">{{ filter.label }}</span>
          <UiIcon name="circle-x" :size="13" />
        </button>
        <button type="button" class="up-linkbtn up-wshopactivefilters__clear" @click="clearFilters">清空全部</button>
      </div>

      <p class="up-priceresult up-wshopresult">{{ resultSummary }}</p>

      <StateBox v-if="!items.length" title="创意工坊暂无作品" message="管理员还没有收录作品。你可以先点右上角「自由创作」直接开始。" tone="muted">
        <RouterLink to="/workshop/create" class="up-btn up-btn--sm up-btn--primary">去创作</RouterLink>
      </StateBox>
      <StateBox v-else-if="!filtered.length" :title="emptyTitle" :message="emptyMessage" tone="muted">
        <button v-if="favoriteEmpty" type="button" class="up-btn up-btn--sm up-btn--primary" @click="clearFilters">显示全部作品</button>
        <button v-else type="button" class="up-btn up-btn--sm" @click="clearFilters">清空筛选</button>
        <button v-if="items.length < totalCount" type="button" class="up-btn up-btn--sm" :disabled="loadingMore" @click="loadMore">
          {{ loadingMore ? '正在加载…' : '加载更多作品' }}
        </button>
      </StateBox>
      <div v-else class="up-wshopgrid">
        <article v-for="item in displayed" :key="item.id" class="up-wshopcard">
          <button type="button" class="up-wshopcard__cover" :aria-label="`查看作品：${item.title}`" @click="openDetail(item)">
            <img v-if="item.cover_url && !brokenCovers[item.id]" :src="item.cover_url" :alt="item.title" loading="lazy" @error="markCoverBroken(item)" />
            <span v-else class="up-wshopcard__placeholder"><UiIcon :name="item.type === 'video' ? 'video' : 'image'" :size="28" /></span>
            <span class="up-wshopcard__type">{{ modeLabel(item) }}</span>
          </button>
          <WorkshopFavoriteButton
            variant="overlay"
            :pressed="isFavorite(item.id)"
            :item-title="item.title"
            @toggle="toggleFavorite(item)"
          />
          <div class="up-wshopcard__body">
            <div class="up-wshopcard__titleline">
              <button type="button" class="up-wshopcard__title" @click="openDetail(item)">{{ item.title }}</button>
              <span v-if="item.author" class="up-wshopcard__author">@{{ item.author }}</span>
            </div>
            <p v-if="item.description" class="up-wshopcard__desc">{{ item.description }}</p>
            <p v-if="item.model" class="up-wshopcard__model">
              <ProviderIcon :icon="vendorFor(item).icon" :name="vendorFor(item).name" :size="16" />
              <span class="up-mono">{{ item.model }}</span>
            </p>
            <div v-if="(item.tags || []).length" class="up-pricecard__tags">
              <span v-for="tag in (item.tags || []).slice(0, 3)" :key="tag" class="up-pricetag">{{ tag }}</span>
            </div>
            <div class="up-wshopcard__actions">
              <button type="button" class="up-btn up-btn--sm" @click="copyPrompt(item)"><UiIcon name="copy" :size="14" />复制提示词</button>
              <RouterLink :to="{ path: '/workshop/create', query: { from: item.id } }" class="up-btn up-btn--sm up-btn--primary">
                开始创作 <UiIcon name="arrow-right" :size="14" />
              </RouterLink>
              <button type="button" class="up-btn up-btn--sm" @click="bringToCanvas(item)">带入画布</button>
              <button type="button" class="up-btn up-btn--sm" @click="bringToKlong(item)">带入对话画师</button>
            </div>
          </div>
        </article>
      </div>
      <div v-if="filtered.length > visibleLimit || items.length < totalCount" class="up-wshopmore">
        <button type="button" class="up-btn" :disabled="loadingMore" @click="loadMore">
          {{ loadingMore ? '正在加载…' : '加载更多' }} <span class="up-field__hint">{{ loadMoreHint }}</span>
        </button>
      </div>
    </template>

    <AppDialog :open="detailOpen" :title="detailItem?.title || '作品详情'" eyebrow="WORKSHOP DETAILS" width="760px" @close="detailOpen = false">
      <div v-if="detailItem" class="up-wshopdetail">
        <div class="up-wshopdetail__media">
          <img v-if="detailItem.cover_url && !brokenCovers[detailItem.id]" :src="detailItem.cover_url" :alt="detailItem.title" @error="markCoverBroken(detailItem)" />
          <span v-else class="up-wshopcard__placeholder"><UiIcon :name="detailItem.type === 'video' ? 'video' : 'image'" :size="36" /></span>
        </div>
        <div class="up-wshopdetail__meta">
          <ToneBadge :tone="detailItem.type === 'video' ? 'warning' : 'info'" :label="modeLabel(detailItem)" />
          <span v-if="detailItem.image_mode === 'edit'" class="up-wshopdetail__needsref">需要上传参考图</span>
          <span v-if="detailItem.author">作者：{{ detailItem.author }}</span>
          <span v-if="detailItem.source_name">来源：{{ detailItem.source_name }}</span>
        </div>
        <p v-if="detailItem.description" class="up-wshopdetail__desc">{{ detailItem.description }}</p>
        <div class="up-wshopdetail__prompthead">
          <p class="up-modeldetail__label">完整提示词</p>
          <button type="button" class="up-btn up-btn--sm" @click="copyPrompt(detailItem)"><UiIcon name="copy" :size="14" />复制内容</button>
        </div>
        <pre class="up-examplecode up-wshopdetail__prompt">{{ detailItem.prompt }}</pre>
        <div class="up-wshopdetail__meta">
          <span v-if="detailItem.model" class="up-wshopdetail__model">
            <ProviderIcon :icon="vendorFor(detailItem).icon" :name="vendorFor(detailItem).name" :size="16" />
            <span>推荐模型 <span class="up-mono">{{ detailItem.model }}</span></span>
          </span>
          <span v-if="detailItem.size">尺寸：{{ detailItem.size }}</span>
          <span v-if="detailItem.credit_url"><a class="up-link" :href="detailItem.credit_url" target="_blank" rel="noopener noreferrer">查看来源</a></span>
        </div>
        <div class="up-wshopdetail__actions">
          <WorkshopFavoriteButton
            :pressed="isFavorite(detailItem.id)"
            :item-title="detailItem.title"
            @toggle="toggleFavorite(detailItem)"
          />
          <button type="button" class="up-btn" @click="copyPrompt(detailItem)"><UiIcon name="copy" :size="15" />复制提示词</button>
          <RouterLink :to="{ path: '/workshop/create', query: { from: detailItem.id } }" class="up-btn up-btn--primary" @click="detailOpen = false">
            <UiIcon name="sparkles" :size="15" />开始创作 <UiIcon name="arrow-right" :size="14" />
          </RouterLink>
        </div>
      </div>
    </AppDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppDialog from '../components/AppDialog.vue'
import PageHead from '../components/PageHead.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import StateBox from '../components/StateBox.vue'
import ToneBadge from '../components/ToneBadge.vue'
import UiIcon from '../components/UiIcon.vue'
import WorkshopFavoriteButton from '../components/workshop/WorkshopFavoriteButton.vue'
import { billingApi, errorMessage, workshopApi } from '../api'
import { copyText } from '../clipboard'
import { useUserAuthStore } from '../stores/auth'
import { toastError, toastInfo, toastSuccess } from '../toast'
import type { WorkshopItem } from '../types'
import {
  workshopActiveFilters,
  workshopCategoryOptions,
  workshopMatchesFilters,
} from '../components/workshop/workshopFilters'
import type { WorkshopFilterKind, WorkshopFilterState } from '../components/workshop/workshopFilters'
import { WORKSHOP_FAVORITES_LIMIT } from '../components/workshop/workshopFavorites'
import { useWorkshopFavorites } from '../components/workshop/useWorkshopFavorites'

const router = useRouter()
const auth = useUserAuthStore()
const {
  favoriteIds,
  writeFailed: favoriteWriteFailed,
  isFavorite,
  toggleFavorite: toggleFavoriteById,
} = useWorkshopFavorites(() => auth.user?.id)

const items = ref<WorkshopItem[]>([])
const totalCount = ref(0)
const loading = ref(true)
const error = ref('')
const query = ref('')
const typeFilter = ref<'all' | 'image' | 'video'>('all')
const tagFilter = ref('')
const categoryFilter = ref('')
const favoritesOnly = ref(false)
const detailOpen = ref(false)
const detailItem = ref<WorkshopItem | null>(null)
const brokenCovers = ref<Record<number, boolean>>({})
const vendorByModel = ref<Record<string, { icon: string; name: string }>>({})
const visibleLimit = ref(24)
const loadingMore = ref(false)

function modeLabel(item: WorkshopItem): string {
  if (item.type === 'video') return '视频作品'
  return item.image_mode === 'edit' ? '图片编辑' : '图片生成'
}

const allTags = computed(() => {
  const map = new Map<string, number>()
  for (const item of items.value) for (const tag of item.tags || []) map.set(tag, (map.get(tag) || 0) + 1)
  return [...map.entries()].sort((a, b) => b[1] - a[1]).slice(0, 18).map(([tag]) => tag)
})

function vendorFor(item: WorkshopItem): { icon: string; name: string } {
  return vendorByModel.value[item.model || ''] || { icon: '', name: item.model || 'AI' }
}

function markCoverBroken(item: WorkshopItem): void {
  brokenCovers.value = { ...brokenCovers.value, [item.id]: true }
}

const categoryOptions = computed(() => workshopCategoryOptions(items.value))
const filterState = computed<WorkshopFilterState>(() => ({
  query: query.value,
  type: typeFilter.value,
  tag: tagFilter.value,
  category: categoryFilter.value,
  favoritesOnly: favoritesOnly.value,
  favoriteIds: favoriteIds.value,
}))
const activeFilters = computed(() => workshopActiveFilters(filterState.value))
const hasFilter = computed(() => activeFilters.value.length > 0)
const filtered = computed(() => items.value.filter((item) => workshopMatchesFilters(item, filterState.value)))
const displayed = computed(() => filtered.value.slice(0, visibleLimit.value))
const resultSummary = computed(() => {
  if (!hasFilter.value) return `共 ${totalCount.value} 件作品`
  const favoritesNote = favoritesOnly.value ? `（收藏 ${favoriteIds.value.length} 件）` : ''
  // Lazy shelf: the filtered count only covers rows already loaded.
  if (items.value.length < totalCount.value) return `已加载 ${items.value.length} / ${totalCount.value} 件，其中 ${filtered.value.length} 件符合筛选${favoritesNote}`
  return `共 ${filtered.value.length} 件作品${favoritesNote}`
})
const favoriteEmpty = computed(() => favoritesOnly.value && favoriteIds.value.length === 0)
const emptyTitle = computed(() => {
  if (favoriteEmpty.value) return '还没有收藏'
  return favoritesOnly.value ? '没有符合的收藏' : '没有匹配的作品'
})
const emptyMessage = computed(() => {
  if (favoriteEmpty.value) return '点亮☆即可把喜欢的作品收进来；收藏按登录账号保存在本机浏览器里。'
  if (!activeFilters.value.length) return '暂时没有可显示的作品。'
  const labels = activeFilters.value.map((filter) => filter.label).join('、')
  const pending = Math.max(totalCount.value - items.value.length, 0)
  const hint = pending > 0 ? `还有 ${pending} 件作品未加载，可继续「加载更多」后再找。` : '可以清空筛选或更换关键词再试。'
  if (favoritesOnly.value) return `已收藏 ${favoriteIds.value.length} 件，但已加载的作品里没有符合 ${labels} 的。${hint}`
  return `没有找到符合 ${labels} 的作品。${hint}`
})
const loadMoreHint = computed(() => {
  if (!filtered.value.length) return `还有 ${Math.max(totalCount.value - items.value.length, 0)} 件未加载`
  return `已显示 ${displayed.value.length} / ${hasFilter.value ? filtered.value.length : totalCount.value}`
})

watch([query, typeFilter, tagFilter, categoryFilter, favoritesOnly], () => { visibleLimit.value = 24 })

let loadSeq = 0

async function loadMore(): Promise<void> {
  if (loadingMore.value) return
  if (items.value.length < totalCount.value) {
    loadingMore.value = true
    try {
      const page = await workshopApi.itemsCompact({ limit: 200, offset: items.value.length })
      items.value = items.value.concat(page.items || [])
      totalCount.value = Number(page.total ?? totalCount.value) || totalCount.value
      visibleLimit.value = Math.max(visibleLimit.value + 24, items.value.length)
    } catch (err) {
      error.value = errorMessage(err, '更多作品加载失败，请稍后重试')
    } finally {
      loadingMore.value = false
    }
    return
  }
  visibleLimit.value += 24
}

async function load(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    // Fetch model→vendor metadata alongside the items so provider icons are
    // already known when the first card renders (no temporary initial badge).
    const pricingPromise = billingApi.pricing().catch(() => null)
    // Paint the first screen from 48 light rows immediately. Remaining rows
    // load on demand via "加载更多": on this high-latency link a background
    // all-at-once request contends with cover images and can hang 60s+.
    const result = await workshopApi.itemsCompact({ limit: 48, offset: 0 })
    if (seq !== loadSeq) return
    const firstItems = result.items || []
    items.value = firstItems
    totalCount.value = Number(result.total ?? firstItems.length) || firstItems.length
    loading.value = false
    void pricingPromise.then((pricing) => {
      if (seq !== loadSeq || !pricing) return
      const map: Record<string, { icon: string; name: string }> = {}
      for (const price of pricing.items || []) {
        map[price.model] = { icon: price.vendor_icon || '', name: price.vendor || price.display_name || price.model }
      }
      vendorByModel.value = map
    })
  } catch (err) {
    if (seq === loadSeq) error.value = errorMessage(err, '创意工坊加载失败')
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function fullItem(item: WorkshopItem): Promise<WorkshopItem> {
  if (!item.compact) return item
  const result = await workshopApi.item(item.id)
  return result.item || item
}

async function openDetail(item: WorkshopItem): Promise<void> {
  try {
    detailItem.value = await fullItem(item)
  } catch (err) {
    toastError(errorMessage(err, '作品详情加载失败'))
    detailItem.value = item
  }
  detailOpen.value = true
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

function toggleFavorite(item: WorkshopItem): void {
  const result = toggleFavoriteById(item.id)
  if (result.outcome === 'full') {
    toastError(`最多收藏 ${WORKSHOP_FAVORITES_LIMIT} 件作品，请先取消部分收藏`)
    return
  }
  if (result.outcome === 'added') toastSuccess('已收藏，打开「只看收藏」即可集中查看')
  else if (result.outcome === 'removed') toastInfo('已取消收藏')
}

function clearFilters(): void {
  query.value = ''
  typeFilter.value = 'all'
  tagFilter.value = ''
  categoryFilter.value = ''
  favoritesOnly.value = false
}

function removeFilter(kind: WorkshopFilterKind): void {
  if (kind === 'query') query.value = ''
  else if (kind === 'type') typeFilter.value = 'all'
  else if (kind === 'category') categoryFilter.value = ''
  else if (kind === 'tag') tagFilter.value = ''
  else if (kind === 'favorite') favoritesOnly.value = false
}

onMounted(() => { void load() })
</script>

<style scoped>
.up-workshopview { padding-bottom: 24px; }
.up-wshophero {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
  padding: 24px 26px;
  border: 1px solid hsl(var(--border));
  border-radius: 16px;
  background:
    radial-gradient(circle at 90% 10%, hsl(var(--primary) / 0.12), transparent 40%),
    linear-gradient(135deg, hsl(var(--card)), hsl(var(--background)));
}
.up-wshophero h2 { margin: 5px 0 8px; font-size: 24px; letter-spacing: -0.02em; }
.up-wshophero p:last-child { margin: 0; max-width: 660px; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.7; }
.up-wshophero__counts { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-wshophero__counts strong { color: hsl(var(--foreground)); font-family: var(--font-mono); font-size: 36px; line-height: 1; }
.up-wshophero__favcount { margin-top: 4px; padding: 2px 8px; border: 1px solid hsl(var(--primary) / 0.28); border-radius: 999px; background: hsl(var(--primary) / 0.08); color: hsl(var(--primary)); font-size: 10px; line-height: 1.5; white-space: nowrap; }
.up-wshoptools { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
.up-wshoptools__search { flex: 1 1 300px; max-width: 480px; }
.up-wshoptools__filters { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; margin-left: auto; }
.up-wshopfavfilter { display: inline-flex; align-items: center; gap: 5px; min-height: 30px; padding: 0 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / 0.3); color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1; cursor: pointer; }
.up-wshopfavfilter:hover { color: hsl(var(--foreground)); border-color: hsl(var(--primary) / 0.35); }
.up-wshopfavfilter.is-active { border-color: hsl(var(--primary) / 0.4); background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); }
.up-wshopfavfilter:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-wshopfavfilter__icon { flex: none; width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linejoin: round; }
.up-wshopfavfilter.is-active .up-wshopfavfilter__icon { fill: currentColor; }
.up-wshopfavfilter__count { display: inline-flex; align-items: center; justify-content: center; min-width: 17px; height: 17px; padding: 0 4px; border-radius: 999px; background: hsl(var(--card)); color: inherit; font-family: var(--font-mono); font-size: 10px; line-height: 1; }
.up-wshopstoragehint { display: flex; align-items: center; gap: 5px; margin: -2px 0 10px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-wshoptools .up-viewtoggle { display: inline-flex; gap: 2px; padding: 2px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / 0.3); }
.up-wshoptools .up-viewtoggle button { min-height: 26px; padding: 0 9px; border: 0; border-radius: 6px; background: transparent; color: hsl(var(--muted-foreground)); font-size: 11px; cursor: pointer; }
.up-wshoptools .up-viewtoggle button.is-active { background: hsl(var(--card)); color: hsl(var(--foreground)); box-shadow: 0 1px 2px hsl(var(--foreground) / 0.08); }
.up-wshoptags,
.up-wshopcats { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; margin-bottom: 10px; }
.up-wshopfilterlabel { flex: none; margin-right: 1px; color: hsl(var(--muted-foreground)); font-size: 10px; font-weight: 600; letter-spacing: 0.04em; }
.up-wshoptag { max-width: 100%; padding: 4px 9px; border: 1px solid hsl(var(--border)); border-radius: 999px; background: transparent; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.4; overflow-wrap: anywhere; cursor: pointer; }
.up-wshoptag:hover { color: hsl(var(--foreground)); border-color: hsl(var(--primary) / 0.35); }
.up-wshoptag.is-active { border-color: hsl(var(--primary) / 0.4); background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); }
.up-wshopcat { border-radius: 8px; }
.up-wshopactivefilters { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; margin-bottom: 8px; }
.up-wshopfilterpill { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: 100%; min-height: 24px; padding: 3px 8px; border: 1px solid hsl(var(--primary) / 0.4); border-radius: 999px; background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); font-size: 11px; line-height: 1.4; cursor: pointer; }
.up-wshopfilterpill:hover { border-color: hsl(var(--primary) / 0.7); }
.up-wshopfilterpill__text { min-width: 0; overflow-wrap: anywhere; text-align: left; }
.up-wshopactivefilters__clear { flex: none; }
.up-wshopresult { margin: 0 0 10px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-wshopgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 260px), 1fr)); gap: 12px; }
.up-wshopmore { display: flex; justify-content: center; padding: 18px 0 4px; }
.up-wshopcard { position: relative; display: flex; flex-direction: column; min-width: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 14px; background: hsl(var(--card)); transition: border-color 0.15s ease, transform 0.15s ease; }
.up-wshopcard:hover { border-color: hsl(var(--primary) / 0.35); transform: translateY(-1px); }
.up-wshopcard__cover { position: relative; display: block; width: 100%; aspect-ratio: 4 / 3; padding: 0; overflow: hidden; border: 0; background: hsl(var(--muted)); cursor: pointer; }
.up-wshopcard__cover img { width: 100%; height: 100%; object-fit: cover; transition: transform 0.25s ease; }
.up-wshopcard__cover:hover img { transform: scale(1.025); }
.up-wshopcard__placeholder { display: flex; align-items: center; justify-content: center; width: 100%; height: 100%; color: hsl(var(--muted-foreground)); }
.up-wshopcard__type { position: absolute; top: 9px; left: 9px; padding: 3px 8px; border-radius: 999px; background: hsl(0 0% 0% / 0.58); color: #fff; font-size: 10px; backdrop-filter: blur(6px); }
.up-wshopcard__body { display: flex; flex-direction: column; gap: 7px; padding: 12px 13px 13px; }
.up-wshopcard__titleline { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.up-wshopcard__title { min-width: 0; min-height: 24px; padding: 0; overflow: hidden; border: 0; background: transparent; color: hsl(var(--foreground)); font-size: 14px; font-weight: 650; text-align: left; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
.up-wshopcard__author { flex: none; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-wshopcard__desc { display: -webkit-box; margin: 0; overflow: hidden; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.up-wshopcard__model { display: flex; align-items: center; gap: 5px; margin: 0; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-wshopcard__actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 3px; }
.up-wshopcard__actions .up-btn { flex: 1 1 auto; justify-content: center; }
.up-wshopdetail { display: flex; flex-direction: column; gap: 10px; }
.up-wshopdetail__media { overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 11px; background: hsl(var(--muted)); aspect-ratio: 16 / 9; max-height: 360px; }
.up-wshopdetail__media img { display: block; width: 100%; height: 100%; object-fit: contain; background: hsl(var(--background)); }
.up-wshopdetail__meta { display: flex; flex-wrap: wrap; gap: 6px 14px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-wshopdetail__needsref { color: hsl(var(--primary)); font-weight: 600; }
.up-wshopdetail__model { display: inline-flex; align-items: center; gap: 5px; }
.up-wshopdetail__desc { margin: 0; color: hsl(var(--foreground)); font-size: 12px; line-height: 1.7; }
.up-wshopdetail__prompthead { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.up-wshopdetail__prompthead .up-modeldetail__label { margin: 0; }
.up-wshopdetail__prompt { max-height: 240px; overflow: auto; white-space: pre-wrap; word-break: break-word; }
.up-wshopdetail__actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; padding-top: 4px; }
.up-workshopview .up-pricecard__tags { display: flex; flex-wrap: wrap; gap: 5px; }
.up-workshopview .up-pricetag { display: inline-flex; align-items: center; min-height: 22px; padding: 2px 7px; border-radius: 999px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; }
.up-workshopview .up-modeldetail__label { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 600; }
.up-workshopview .up-examplecode { padding: 10px 12px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / 0.35); color: hsl(var(--foreground)); font-family: var(--font-mono); font-size: 11px; line-height: 1.6; }
@media (max-width: 640px) {
  .up-wshophero { padding: 16px; }
  .up-wshophero h2 { font-size: 20px; }
  .up-wshophero__counts { align-items: flex-start; }
  .up-wshoptools__filters { width: 100%; justify-content: flex-start; margin-left: 0; }
  .up-wshopfavfilter { min-height: 32px; }
  .up-wshopfilterlabel { width: 100%; }
  .up-wshoptag { min-height: 32px; padding: 5px 11px; }
  .up-wshopfilterpill { min-height: 30px; }
}
</style>
