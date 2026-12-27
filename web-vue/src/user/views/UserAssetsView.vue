<template>
  <div class="up-view up-userassets">
    <PageHead eyebrow="个人资产 · 服务端资产库" title="我的资产">
      <template #actions>
        <button type="button" class="up-btn" :disabled="loading || loadingMore || busy" @click="refresh">
          <UiIcon name="refresh" :size="15" />刷新
        </button>
      </template>
      当前账号保存在服务端的图片资产：搜索提示词或模型、按来源筛选；勾选后可批量导出 ZIP 或删除。
    </PageHead>

    <section class="up-card up-assets__quota" aria-label="资产配额">
      <div class="up-assets__quotahead">
        <div>
          <p class="up-kicker">STORAGE QUOTA</p>
          <h2>资产配额</h2>
        </div>
        <span v-if="quota" class="up-assets__quotacount">{{ formatNumber(quota.asset_count) }} 张资产</span>
      </div>
      <template v-if="quota">
        <div class="up-assets__quotanums">
          <span>已用 <strong>{{ formatBytes(quota.used_bytes) }}</strong> / 上限 <strong>{{ formatBytes(quota.limit_bytes) }}</strong></span>
          <span class="up-assets__percent">已用 {{ quotaPercentText }}%</span>
        </div>
        <div
          class="up-assets__bar"
          role="progressbar"
          aria-label="资产配额使用率"
          aria-valuemin="0"
          aria-valuemax="100"
          :aria-valuenow="quotaPercent"
          :aria-valuetext="`${quotaPercentText}%`"
        >
          <span :style="{ width: `${quotaPercent}%` }"></span>
        </div>
        <p class="up-field__hint">剩余 {{ formatBytes(quota.remaining_bytes) }} · 配额按账号独立计算，删除资产后立即释放。</p>
      </template>
      <p v-else-if="loading" class="up-field__hint" role="status">正在读取配额…</p>
      <p v-else class="up-field__hint">暂时无法读取配额，请刷新重试。</p>
    </section>

    <div class="up-assets__toolbar">
      <form class="up-assets__searchform" role="search" @submit.prevent="searchNow">
        <div class="up-search up-assets__search">
          <UiIcon name="search" :size="16" class="up-search__icon" />
          <input
            v-model="search"
            class="up-input up-search__input"
            type="search"
            placeholder="搜索提示词或模型"
            aria-label="搜索资产（提示词或模型）"
            autocomplete="off"
          />
        </div>
        <button type="submit" class="up-btn up-btn--sm" :disabled="loading">搜索</button>
      </form>
      <select v-model="sourceFilter" class="up-input up-assets__source" aria-label="按来源筛选资产">
        <option v-for="option in sourceOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
      </select>
      <span class="up-assets__count">共 {{ formatNumber(total) }} 张 · 已加载 {{ formatNumber(items.length) }} 张</span>
      <button v-if="hasActiveFilters" type="button" class="up-linkbtn" :disabled="loading" @click="clearFilters">清空筛选</button>
    </div>

    <div v-if="actionError" class="up-alert up-alert--warning up-assets__gap" role="alert">
      <UiIcon name="alert" :size="16" />
      <div class="up-alert__body">
        {{ actionError }}
        <button type="button" class="up-linkbtn" @click="actionError = ''">关闭</button>
      </div>
    </div>
    <div v-if="error" class="up-alert up-alert--warning up-assets__gap" role="alert">
      <UiIcon name="alert" :size="16" />
      <div class="up-alert__body">
        {{ error }}
        <button type="button" class="up-linkbtn" :disabled="loading" @click="refresh">重试</button>
      </div>
    </div>

    <section v-if="items.length" class="up-card up-assets__bulk" aria-label="多选与批量操作">
      <div class="up-assets__bulkrow">
        <label class="up-assets__all">
          <input
            type="checkbox"
            :checked="allLoadedSelected"
            :indeterminate.prop="someLoadedSelected && !allLoadedSelected"
            :disabled="loading || loadingMore || busy"
            aria-label="全选当前筛选"
            @change="toggleSelectAllLoaded"
          />
          <span>全选当前筛选</span>
        </label>
        <span class="up-assets__selected" role="status" aria-live="polite">已选 {{ selectedIds.length }} 张</span>
        <div class="up-assets__bulkactions">
          <button
            type="button"
            class="up-btn up-btn--sm"
            :disabled="!selectedIds.length || exporting || loading || loadingMore || removingSelected || removingId !== null"
            @click="exportSelected"
          >{{ exporting ? '正在打包…' : `下载选中 (${selectedIds.length})` }}</button>
          <button
            type="button"
            class="up-btn up-btn--sm"
            :disabled="!selectedIds.length || busy || loading || loadingMore"
            @click="clearSelection"
          >清空选择</button>
          <button
            type="button"
            class="up-btn up-btn--sm"
            :disabled="!selectedIds.length || busy || loading || loadingMore"
            @click="deleteSelectedAssets"
          >{{ removingSelected ? '正在删除…' : `删除选中 (${selectedIds.length})` }}</button>
        </div>
      </div>
      <p class="up-field__hint">全选仅覆盖当前已加载的 {{ items.length }} 张（共 {{ total }} 张）资产；加载更多后可继续全选。一次最多导出 {{ MAX_EXPORT_ASSETS }} 张，ZIP 上限 500 MB。</p>
    </section>

    <div v-if="loading" class="up-assets__state" role="status" aria-live="polite">
      <UiIcon name="loader" :size="20" />
      <span>正在加载我的资产…</span>
    </div>
    <div v-else-if="!items.length && !error" class="up-assets__empty">
      <UiIcon name="inbox" :size="34" />
      <template v-if="hasActiveFilters">
        <strong>没有匹配的资产</strong>
        <span>换个关键词或来源再试试。</span>
        <button type="button" class="up-linkbtn" @click="clearFilters">清空搜索与筛选</button>
      </template>
      <template v-else>
        <strong>还没有资产</strong>
        <span>从创意工具保存到「我的资产」的图片会显示在这里。</span>
      </template>
    </div>
    <template v-else-if="items.length">
      <div class="up-assets__grid" aria-label="资产列表">
        <article
          v-for="item in items"
          :key="item.id"
          class="up-card up-assetcard"
          :data-asset-id="item.id"
          :data-asset-source="item.source"
        >
          <label class="up-assetcard__check">
            <input
              type="checkbox"
              :checked="isSelected(item.id)"
              :aria-label="`选择资产 ${item.id}`"
              @change="toggleSelected(item.id)"
            />
          </label>
          <a
            class="up-assetcard__image"
            :href="item.url"
            target="_blank"
            rel="noopener noreferrer"
            :aria-label="`打开资产 ${item.id} 原图`"
          >
            <img :src="item.thumb_url || item.url" :alt="`资产图片：${item.prompt || item.model || item.id}`" loading="lazy" decoding="async" />
          </a>
          <div class="up-assetcard__body">
            <div class="up-assetcard__meta">
              <span class="up-pricetag">{{ sourceLabel(item.source) }}</span>
              <span class="up-mono up-assetcard__model">{{ item.model || '未知模型' }}</span>
            </div>
            <p class="up-assetcard__prompt" :title="item.prompt || undefined">{{ item.prompt || '（无提示词）' }}</p>
            <p class="up-assetcard__facts">
              <span>{{ formatDateTime(item.created_at) }}</span>
              <span>{{ formatBytes(item.bytes) }}<template v-if="item.width && item.height"> · {{ item.width }}×{{ item.height }}</template></span>
            </p>
            <footer class="up-assetcard__actions">
              <a
                class="up-btn up-btn--sm"
                :href="item.url"
                :download="downloadName(item)"
                :aria-label="`下载资产 ${item.id}`"
              >下载</a>
              <button
                type="button"
                class="up-btn up-btn--sm"
                :disabled="busy || loading || loadingMore"
                :aria-label="`删除资产 ${item.id}`"
                @click="deleteAsset(item)"
              >{{ removingId === item.id ? '删除中…' : '删除' }}</button>
            </footer>
          </div>
        </article>
      </div>
      <div class="up-assets__more">
        <p class="up-field__hint">已显示 {{ formatNumber(items.length) }} / {{ formatNumber(total) }} 张</p>
        <button v-if="hasMore" type="button" class="up-btn" :disabled="loadingMore || loading" @click="loadMore">
          <UiIcon :name="loadingMore ? 'loader' : 'chevron-down'" :size="15" />{{ loadingMore ? '正在加载…' : '加载更多' }}
        </button>
        <span v-else class="up-field__hint">已加载全部资产。</span>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { assetsApi, errorMessage } from '../api'
import { formatBytes, formatDateTime, formatNumber } from '../format'
import { toastError, toastSuccess } from '../toast'
import type { UserAsset, UserAssetQuota } from '../types'

const PAGE_SIZE = 24
const MAX_EXPORT_ASSETS = 100

const SOURCE_LABELS: Record<string, string> = {
  compare: '多模型对比',
  edit: '精准改图',
  canvas: '无限画布',
  klong: '对话画师',
  manual: '手动添加',
  generated: '生成结果',
}
const BASE_SOURCE_OPTIONS = [
  { value: '', label: '全部来源' },
  { value: 'compare', label: '多模型对比' },
  { value: 'edit', label: '精准改图' },
  { value: 'canvas', label: '无限画布' },
  { value: 'klong', label: '对话画师' },
  { value: 'manual', label: '手动添加' },
  { value: 'generated', label: '生成结果' },
]

const items = ref<UserAsset[]>([])
const quota = ref<UserAssetQuota | null>(null)
const total = ref(0)
const search = ref('')
const sourceFilter = ref('')
const discoveredSources = ref<string[]>([])
const selectedIds = ref<number[]>([])
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const actionError = ref('')
const exporting = ref(false)
const removingId = ref<number | null>(null)
const removingSelected = ref(false)

let requestSerial = 0
let searchTimer: ReturnType<typeof setTimeout> | null = null

const hasMore = computed(() => items.value.length < total.value)
const hasActiveFilters = computed(() => !!search.value.trim() || !!sourceFilter.value)
const busy = computed(() => exporting.value || removingId.value !== null || removingSelected.value)
const allLoadedSelected = computed(
  () => items.value.length > 0 && items.value.every((item) => selectedIds.value.includes(item.id)),
)
const someLoadedSelected = computed(() => items.value.some((item) => selectedIds.value.includes(item.id)))

const sourceOptions = computed(() => {
  const options = BASE_SOURCE_OPTIONS.map((option) => ({ ...option }))
  const known = new Set(options.map((option) => option.value))
  for (const item of items.value) {
    const value = String(item.source || '')
    if (value && !known.has(value)) {
      known.add(value)
      options.push({ value, label: value })
    }
  }
  for (const value of discoveredSources.value) {
    if (value && !known.has(value)) {
      known.add(value)
      options.push({ value, label: value })
    }
  }
  if (sourceFilter.value && !known.has(sourceFilter.value)) {
    options.push({ value: sourceFilter.value, label: sourceFilter.value })
  }
  return options
})

const quotaPercent = computed(() => {
  const value = quota.value
  if (!value || !Number.isFinite(value.limit_bytes) || value.limit_bytes <= 0) return 0
  const percent = (Number(value.used_bytes) / Number(value.limit_bytes)) * 100
  if (!Number.isFinite(percent)) return 0
  return Math.max(0, Math.min(100, Math.round(percent * 10) / 10))
})
const quotaPercentText = computed(() => String(quotaPercent.value))

function sourceLabel(source: string | null | undefined): string {
  const value = String(source || '')
  return SOURCE_LABELS[value] || value || '未知来源'
}

function rememberSources(nextItems: UserAsset[]): void {
  for (const item of nextItems) {
    const value = String(item.source || '')
    if (!value || value in SOURCE_LABELS || discoveredSources.value.includes(value)) continue
    discoveredSources.value = [...discoveredSources.value, value]
  }
}

function listQuery(offset: number): { limit: number; offset: number; source?: string; search?: string } {
  return {
    limit: PAGE_SIZE,
    offset,
    ...(sourceFilter.value ? { source: sourceFilter.value } : {}),
    ...(search.value.trim() ? { search: search.value.trim() } : {}),
  }
}

function isSelected(assetId: number): boolean {
  return selectedIds.value.includes(assetId)
}

function toggleSelected(assetId: number): void {
  selectedIds.value = isSelected(assetId)
    ? selectedIds.value.filter((id) => id !== assetId)
    : [...selectedIds.value, assetId]
}

function toggleSelectAllLoaded(): void {
  if (allLoadedSelected.value) {
    const loaded = new Set(items.value.map((item) => item.id))
    selectedIds.value = selectedIds.value.filter((id) => !loaded.has(id))
    return
  }
  const next = new Set(selectedIds.value)
  for (const item of items.value) next.add(item.id)
  selectedIds.value = [...next]
}

function clearSelection(): void {
  selectedIds.value = []
}

async function fetchFirstPage(): Promise<void> {
  const serial = ++requestSerial
  loading.value = true
  loadingMore.value = false
  error.value = ''
  items.value = []
  total.value = 0
  selectedIds.value = []
  try {
    const page = await assetsApi.list(listQuery(0))
    if (serial !== requestSerial) return
    const nextItems = Array.isArray(page.items) ? page.items : []
    items.value = nextItems
    rememberSources(nextItems)
    const pageTotal = Number(page.total)
    total.value = Number.isFinite(pageTotal) ? Math.max(nextItems.length, pageTotal) : nextItems.length
    if (page.quota) quota.value = page.quota
  } catch (err) {
    if (serial !== requestSerial) return
    error.value = errorMessage(err, '加载我的资产失败，请稍后重试')
  } finally {
    if (serial === requestSerial) loading.value = false
  }
}

async function loadMore(): Promise<void> {
  if (loading.value || loadingMore.value || !hasMore.value) return
  const serial = ++requestSerial
  loadingMore.value = true
  error.value = ''
  try {
    const page = await assetsApi.list(listQuery(items.value.length))
    if (serial !== requestSerial) return
    const existing = new Set(items.value.map((item) => item.id))
    const nextItems = Array.isArray(page.items) ? page.items : []
    rememberSources(nextItems)
    const fresh = nextItems.filter((item) => !existing.has(item.id))
    items.value = [...items.value, ...fresh]
    const pageTotal = Number(page.total)
    total.value = Number.isFinite(pageTotal)
      ? Math.max(items.value.length, pageTotal)
      : Math.max(items.value.length, total.value)
    if (page.quota) quota.value = page.quota
  } catch (err) {
    if (serial !== requestSerial) return
    error.value = errorMessage(err, '加载更多资产失败，请稍后重试')
  } finally {
    if (serial === requestSerial) loadingMore.value = false
  }
}

function refresh(): void {
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
  actionError.value = ''
  void fetchFirstPage()
}

function searchNow(): void {
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
  void fetchFirstPage()
}

function clearFilters(): void {
  search.value = ''
  sourceFilter.value = ''
}

watch(search, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    searchTimer = null
    void fetchFirstPage()
  }, 250)
})

watch(sourceFilter, () => {
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
  void fetchFirstPage()
})

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename || 'user-assets.zip'
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function exportSelected(): Promise<void> {
  if (exporting.value || !selectedIds.value.length) return
  const ids = [...selectedIds.value]
  if (ids.length > MAX_EXPORT_ASSETS) {
    actionError.value = `一次最多导出 ${MAX_EXPORT_ASSETS} 张资产，请减少选择后重试。`
    toastError(actionError.value)
    return
  }
  exporting.value = true
  actionError.value = ''
  try {
    const result = await assetsApi.exportZip(ids)
    triggerBlobDownload(result.blob, result.filename)
    toastSuccess(`已导出 ${result.count || ids.length} 张资产`)
  } catch (err) {
    actionError.value = errorMessage(err, '导出选中资产失败，请稍后重试')
    toastError(actionError.value)
  } finally {
    exporting.value = false
  }
}

async function deleteAsset(item: UserAsset): Promise<void> {
  if (busy.value || loading.value || loadingMore.value) return
  if (!window.confirm(`确定删除这张资产（#${item.id}）吗？删除后无法恢复。`)) return
  removingId.value = item.id
  actionError.value = ''
  try {
    await assetsApi.remove(item.id)
    toastSuccess('已删除资产')
    await fetchFirstPage()
  } catch (err) {
    actionError.value = errorMessage(err, '删除资产失败，请稍后重试')
    toastError(actionError.value)
  } finally {
    removingId.value = null
  }
}

async function deleteSelectedAssets(): Promise<void> {
  if (busy.value || loading.value || loadingMore.value || !selectedIds.value.length) return
  const ids = [...selectedIds.value]
  if (!window.confirm(`确定删除选中的 ${ids.length} 张资产吗？删除后无法恢复。`)) return
  removingSelected.value = true
  actionError.value = ''
  let removed = 0
  let failure = ''
  try {
    for (const assetId of ids) {
      try {
        await assetsApi.remove(assetId)
        removed += 1
      } catch (err) {
        failure = errorMessage(err, '删除资产失败，请稍后重试')
        break
      }
    }
    if (removed > 0 || failure) await fetchFirstPage()
    if (failure) {
      actionError.value = removed ? `已删除 ${removed} 张，其余未删除：${failure}` : failure
      toastError(actionError.value)
    } else if (removed > 0) {
      toastSuccess(`已删除 ${removed} 张资产`)
    }
  } finally {
    removingSelected.value = false
  }
}

function downloadName(item: UserAsset): string {
  const pathPart = String(item.url || '').split(/[?#]/)[0]
  const match = pathPart.match(/\.([a-zA-Z0-9]{2,5})$/)
  const rawExt = match ? match[1].toLowerCase() : 'png'
  const ext = rawExt === 'jpeg' ? 'jpg' : rawExt
  return `asset-${item.id}.${ext}`
}

onMounted(() => {
  void fetchFirstPage()
})

onBeforeUnmount(() => {
  requestSerial += 1
  if (searchTimer) clearTimeout(searchTimer)
})
</script>

<style scoped>
.up-userassets {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.up-assets__quota {
  padding: 16px 20px;
  min-width: 0;
}
.up-assets__quotahead {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}
.up-assets__quotahead h2 {
  margin: 2px 0 0;
  font-size: 16px;
}
.up-assets__quotacount {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  white-space: nowrap;
}
.up-assets__quotanums {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
}
.up-assets__quotanums strong {
  color: hsl(var(--foreground));
  font-weight: 600;
}
.up-assets__percent {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono);
}
.up-assets__bar {
  height: 7px;
  margin: 7px 0 6px;
  overflow: hidden;
  border-radius: 99px;
  background: hsl(var(--muted));
}
.up-assets__bar > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: hsl(var(--primary));
  transition: width .2s ease;
}

.up-assets__toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.up-assets__searchform {
  display: flex;
  flex: 1 1 300px;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.up-assets__search {
  flex: 1 1 auto;
  min-width: 0;
  max-width: none;
}
.up-assets__source {
  flex: 0 1 auto;
  width: auto;
  min-width: 150px;
  max-width: 100%;
}
.up-assets__count {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  white-space: nowrap;
}

.up-assets__gap {
  margin: 0;
}

.up-assets__bulk {
  padding: 12px 16px;
  min-width: 0;
}
.up-assets__bulkrow {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  min-width: 0;
}
.up-assets__all {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 24px;
  font-size: 12px;
  cursor: pointer;
}
.up-assets__all input {
  width: 16px;
  height: 16px;
  accent-color: hsl(var(--primary));
}
.up-assets__selected {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  white-space: nowrap;
}
.up-assets__bulkactions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-left: auto;
  min-width: 0;
}

.up-assets__state,
.up-assets__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 46px 14px;
  text-align: center;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  border: 1px dashed hsl(var(--border));
  border-radius: 12px;
}
.up-assets__state {
  flex-direction: row;
}
.up-assets__empty strong {
  color: hsl(var(--foreground));
  font-size: 15px;
}

.up-assets__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 240px), 1fr));
  gap: 12px;
  align-items: start;
  min-width: 0;
}
.up-assetcard {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0;
  overflow: hidden;
}
.up-assetcard__check {
  position: absolute;
  z-index: 2;
  top: 8px;
  left: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 5px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--background) / .92);
}
.up-assetcard__check input {
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: hsl(var(--primary));
  cursor: pointer;
}
.up-assetcard__image {
  display: block;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  background: hsl(var(--muted));
}
.up-assetcard__image img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.up-assetcard__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 10px 12px 12px;
}
.up-assetcard__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}
.up-assetcard__model {
  min-width: 0;
  overflow-wrap: anywhere;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}
.up-assetcard__prompt {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  color: hsl(var(--foreground));
  font-size: 12px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.up-assetcard__facts {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 8px;
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  overflow-wrap: anywhere;
}
.up-assetcard__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
  padding-top: 4px;
}
.up-assetcard__actions .up-btn {
  flex: 1 1 auto;
  justify-content: center;
}

.up-assets__more {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
}

@media (max-width: 640px) {
  .up-assets__quota {
    padding: 14px;
  }
  .up-assets__searchform {
    flex-basis: 100%;
  }
  .up-assets__source {
    flex: 1 1 140px;
    min-width: 0;
  }
  .up-assets__count {
    flex: 1 1 100%;
    white-space: normal;
  }
  .up-assets__bulk {
    padding: 12px;
  }
  .up-assets__bulkactions {
    width: 100%;
    margin-left: 0;
  }
  .up-assets__bulkactions .up-btn {
    flex: 1 1 auto;
  }
  .up-assets__grid {
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 210px), 1fr));
  }
}
</style>
