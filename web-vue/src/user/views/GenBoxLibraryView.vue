<template>
  <div class="up-view up-genboxlibrary">
    <PageHead eyebrow="图像工坊 · 本地媒体库" title="图像工坊 · 媒体库">
      <template #actions>
        <RouterLink to="/genbox" class="up-btn"><UiIcon name="arrow-left" :size="15" />多模型对比</RouterLink>
        <RouterLink to="/genbox/edit" class="up-btn">精准改图</RouterLink>
      </template>
      图像工坊的结果在这里统一沉淀：图片、提示词、模型、来源与时间。媒体库同步到当前账号云端，本机保留缓存以支持离线使用，不会额外扣费或写入用户画廊。
    </PageHead>
    <CreativeCloudStatus :status="genboxLibraryCloudStatus" :message="genboxLibraryCloudMessage" />

    <div class="up-genboxlibrary__tools">
      <div class="up-search">
        <UiIcon name="search" :size="16" class="up-search__icon" />
        <input v-model="query" class="up-input up-search__input" type="search" placeholder="搜索提示词或模型" aria-label="搜索媒体库" />
      </div>
      <select v-model="sourceFilter" class="up-input up-genboxlibrary__filter" aria-label="按来源筛选">
        <option value="">全部来源</option><option value="compare">多模型对比</option><option value="edit">精准改图</option><option value="canvas">无限画布</option><option value="klong">对话画师</option>
      </select>
      <span class="up-field__hint">{{ filtered.length }} / {{ items.length }} 张</span>
      <button type="button" class="up-btn up-btn--sm" :disabled="!items.length" @click="exportLibrary">导出媒体库</button>
      <button type="button" class="up-btn up-btn--sm" @click="importInput?.click()">导入媒体库</button>
      <button type="button" class="up-btn up-btn--sm" :disabled="!filtered.length" @click="toggleSelectFiltered">{{ allFilteredSelected ? '取消全选' : '全选当前' }}</button>
      <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length" @click="removeSelected">删除选中{{ selectedIds.length ? ` (${selectedIds.length})` : '' }}</button>
      <button
        type="button"
        class="up-btn up-btn--sm"
        :disabled="!compareSelection.canCompare"
        :title="compareSelection.title"
        @click="openCompare"
      >对比所选{{ compareSelection.count ? ` (${compareSelection.count})` : '' }}</button>
      <span
        v-if="compareSelection.hint"
        class="up-genboxlibrary__comparehint"
        :class="{ 'is-over': compareSelection.count > GENBOX_COMPARE_MAX }"
        role="status"
      >{{ compareSelection.hint }}</span>
      <input ref="importInput" type="file" accept="application/json,.json" hidden @change="importLibrary" />
    </div>

    <div v-if="!items.length" class="up-genboxlibrary__empty">
      <UiIcon name="image" :size="34" />
      <strong>媒体库还是空的</strong>
      <span>去「多模型对比」或「精准改图」生成结果后，点「存入媒体库」就会出现在这里。</span>
      <RouterLink to="/genbox" class="up-btn up-btn--primary up-btn--sm">去多模型对比</RouterLink>
    </div>
    <div v-else-if="!filtered.length" class="up-genboxlibrary__empty"><span>没有匹配的媒体，换个关键词试试。</span></div>
    <div v-else class="up-genboxlibrarygrid">
      <article v-for="item in filtered" :key="item.id" class="up-card up-genboxmedia">
        <label class="up-genboxmedia__select"><input type="checkbox" :checked="selectedIds.includes(item.id)" @change="toggleSelected(item.id)" />选择</label>
        <a :href="item.url" target="_blank" rel="noopener noreferrer" class="up-genboxmedia__image"><img :src="item.url" :alt="item.prompt.slice(0, 60)" loading="lazy" /></a>
        <div class="up-genboxmedia__body">
          <div class="up-genboxmedia__meta"><span class="up-pricetag">{{ item.source === 'edit' ? '精准改图' : (item.source === 'canvas' ? '无限画布' : (item.source === 'klong' ? '对话画师' : '多模型对比')) }}</span><span class="up-mono">{{ item.model }}</span></div>
          <p class="up-genboxmedia__prompt">{{ item.prompt }}</p>
          <p class="up-field__hint">{{ new Date(item.createdAt).toLocaleString('zh-CN') }}</p>
          <div class="up-genboxmedia__reuse">
            <span class="up-genboxmedia__reuselabel">二次创作</span>
            <GenBoxImageActions :url="item.url" :prompt="item.prompt" :model="item.model" />
          </div>
          <footer>
            <button type="button" class="up-btn up-btn--sm" @click="copyPrompt(item)"><UiIcon name="copy" :size="14" />复制提示词</button>
            <RouterLink :to="{ path: '/genbox/edit', query: { from: item.url } }" class="up-btn up-btn--sm">去改图</RouterLink>
            <button type="button" class="up-btn up-btn--sm" @click="remove(item)"><UiIcon name="trash" :size="14" />删除</button>
          </footer>
        </div>
      </article>
    </div>
    <GenBoxLibraryCompareDialog :open="compareOpen" :items="compareSnapshot" @close="closeCompare" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import CreativeCloudStatus from '../components/CreativeCloudStatus.vue'
import GenBoxLibraryCompareDialog from '../components/genbox/GenBoxLibraryCompareDialog.vue'
import GenBoxImageActions from '../components/genbox/GenBoxImageActions.vue'
import { GENBOX_COMPARE_MAX, genboxCompareSelection } from '../components/genbox/genboxCompare'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { copyText } from '../clipboard'
import { genboxLibraryCloudMessage, genboxLibraryCloudStatus, importGenBoxLibrary, listGenBoxLibrary, removeGenBoxLibrary, subscribeGenBoxLibrary, type GenBoxLibraryItem } from '../genboxLibrary'
import { toastError, toastSuccess } from '../toast'

const items = ref<GenBoxLibraryItem[]>([])
const query = ref('')
const sourceFilter = ref('')
const selectedIds = ref<string[]>([])
const importInput = ref<HTMLInputElement | null>(null)
const compareOpen = ref(false)
const compareSnapshot = ref<GenBoxLibraryItem[]>([])
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  return items.value.filter((item) => {
    if (sourceFilter.value && item.source !== sourceFilter.value) return false
    return !q || [item.prompt, item.model].join(' ').toLowerCase().includes(q)
  })
})
const allFilteredSelected = computed(() => filtered.value.length > 0 && filtered.value.every((item) => selectedIds.value.includes(item.id)))
// The selection is resolved against the full library list (not `filtered`) in
// the library's own order, so a search filter can never hide or reorder a
// selected item. Over-limit selections stay intact: the button disables and
// the hint tells the user what to uncheck instead of silently dropping one.
const compareSelection = computed(() => genboxCompareSelection(items.value, selectedIds.value))
function toggleSelected(idValue: string): void {
  selectedIds.value = selectedIds.value.includes(idValue) ? selectedIds.value.filter((id) => id !== idValue) : [...selectedIds.value, idValue]
}
function toggleSelectFiltered(): void {
  const ids = filtered.value.map((item) => item.id)
  selectedIds.value = allFilteredSelected.value
    ? selectedIds.value.filter((id) => !ids.includes(id))
    : Array.from(new Set([...selectedIds.value, ...ids]))
}
function load(): void {
  items.value = listGenBoxLibrary()
  const alive = new Set(items.value.map((item) => item.id))
  selectedIds.value = selectedIds.value.filter((id) => alive.has(id))
}
function remove(item: GenBoxLibraryItem): void {
  if (!window.confirm('从 图像工坊 · 媒体库删除这张图片？')) return
  removeGenBoxLibrary(item.id)
  load()
}
function removeSelected(): void {
  if (!selectedIds.value.length) return
  if (!window.confirm(`从 图像工坊 · 媒体库删除选中的 ${selectedIds.value.length} 张图片？`)) return
  for (const idValue of selectedIds.value) removeGenBoxLibrary(idValue)
  selectedIds.value = []
  load()
  toastSuccess('已删除选中的媒体记录')
}
function openCompare(): void {
  if (!compareSelection.value.canCompare) return
  // Snapshot the resolved items so deleting a record or changing the filter
  // while the dialog is open cannot empty or reorder the columns. The
  // snapshot is local only: no API call, no new library record, no billing.
  compareSnapshot.value = compareSelection.value.items.slice()
  compareOpen.value = true
}
function closeCompare(): void {
  compareOpen.value = false
  compareSnapshot.value = []
  // selectedIds is intentionally left untouched: closing keeps the selection.
}
async function copyPrompt(item: GenBoxLibraryItem): Promise<void> {
  if (await copyText(item.prompt)) toastSuccess('提示词已复制')
  else toastError('复制失败，请手动选择提示词')
}
function exportLibrary(): void {
  if (!items.value.length) { toastError('媒体库为空，无可导出内容'); return }
  const payload = { format: 'qingmeng-genbox-library', version: 1, exportedAt: new Date().toISOString(), items: items.value }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `qingmeng-genbox-library-${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}.json`
  link.click()
  URL.revokeObjectURL(url)
}
async function importLibrary(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const parsed = JSON.parse(await file.text())
    const raw = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.items) ? parsed.items : null)
    if (!raw) throw new Error('缺少 items 数组')
    if (!window.confirm(`将导入 ${raw.length} 条媒体记录，按 URL 去重合并到当前媒体库，继续吗？`)) return
    const result = importGenBoxLibrary(raw)
    load()
    toastSuccess(`媒体库已合并：新增 ${result.added} 张，跳过 ${result.skipped} 条`)
  } catch (err) {
    toastError(err instanceof Error ? err.message : '媒体库 JSON 无法解析')
  }
}
let stopLibrarySubscription: (() => void) | null = null
onMounted(() => {
  stopLibrarySubscription = subscribeGenBoxLibrary(load)
  load()
})
onBeforeUnmount(() => {
  stopLibrarySubscription?.()
  stopLibrarySubscription = null
})
</script>

<style scoped>
.up-genboxlibrary__tools { display: flex; gap: 9px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }
.up-genboxlibrary__tools .up-search { flex: 1 1 280px; }
.up-genboxlibrary__filter { width: auto; min-width: 150px; }
.up-genboxlibrary__comparehint { flex: 1 1 220px; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-genboxlibrary__comparehint.is-over { color: hsl(var(--tone-warning-foreground)); font-weight: 600; }
.up-genboxlibrary__empty { display: flex; flex-direction: column; gap: 7px; align-items: center; text-align: center; padding: 45px 14px; color: hsl(var(--muted-foreground)); font-size: 12px; border: 1px dashed hsl(var(--border)); border-radius: 12px; }
.up-genboxlibrary__empty strong { color: hsl(var(--foreground)); font-size: 15px; }
.up-genboxlibrarygrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr)); gap: 11px; }
.up-genboxmedia { position: relative; overflow: hidden; display: flex; flex-direction: column; }
.up-genboxmedia__select { position: absolute; z-index: 1; left: 7px; top: 7px; display: flex; align-items: center; gap: 3px; min-width: 24px; min-height: 24px; border: 1px solid hsl(var(--border)); border-radius: 99px; padding: 2px 7px; background: hsl(var(--background) / .92); font-size: 10px; }
.up-genboxmedia__image { display: block; background: hsl(var(--muted)); aspect-ratio: 4 / 3; overflow: hidden; }
.up-genboxmedia__image img { width: 100%; height: 100%; display: block; object-fit: cover; }
.up-genboxmedia__body { display: flex; flex-direction: column; gap: 5px; padding: 10px; flex: 1; min-width: 0; }
.up-genboxmedia__meta { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 11px; color: hsl(var(--muted-foreground)); overflow-wrap: anywhere; }
.up-genboxmedia__prompt { margin: 0; font-size: 12px; line-height: 1.55; display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
.up-genboxmedia__reuse { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding-top: 6px; border-top: 1px dashed hsl(var(--border)); }
.up-genboxmedia__reuselabel { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-genboxmedia__body footer { display: flex; flex-wrap: wrap; gap: 5px; margin-top: auto; padding-top: 4px; }
</style>
