<template>
  <div class="up-canvaslib">
    <header class="up-canvaslib__hero">
      <div>
        <p class="up-kicker">INFINITE CANVAS · CANVAS LIBRARY</p>
        <h1>画布库</h1>
        <p>每一张画布都是一个独立的世界：节点、连线、视口与外观都会随文档保存。</p>
      </div>
      <div class="up-canvaslib__hero-actions">
        <input ref="importInput" type="file" accept="application/json,.json" hidden @change="importFile" />
        <button type="button" class="up-btn" @click="importInput?.click()">导入画布</button>
        <RouterLink :to="{ name: 'canvas-legacy' }" class="up-btn">旧版画布</RouterLink>
        <button type="button" class="up-btn up-btn--primary" @click="createNew">＋ 新建画布</button>
      </div>
    </header>

    <div v-if="canvasDocumentsError" class="up-canvaslib__notice">
      {{ canvasDocumentsError }}
      <button type="button" class="up-linkbtn" @click="reload">重试同步</button>
    </div>

    <div v-if="canvasDocumentsLoading && !canvasDocuments.length" class="up-canvaslib__state">正在读取画布…</div>
    <div v-else-if="!canvasDocuments.length" class="up-canvaslib__empty">
      <div class="up-canvaslib__empty-mark">◇</div>
      <h2>还没有画布</h2>
      <p>新建一张画布，添加文本或图片节点，开始你的第一张无限画布。</p>
      <button type="button" class="up-btn up-btn--primary" @click="createNew">新建画布</button>
    </div>
    <template v-else>
      <div class="up-canvaslib__bar">
        <span>共 {{ canvasDocuments.length }} 张画布</span>
        <span v-if="selectedIds.length" class="up-canvaslib__selected">
          已选 {{ selectedIds.length }} 张
          <button type="button" class="up-linkbtn" @click="exportSelected">导出选中</button>
          <button type="button" class="up-linkbtn up-canvaslib__danger" @click="deleteSelected">删除选中</button>
        </span>
        <button type="button" class="up-linkbtn" @click="reload">刷新</button>
      </div>

      <div class="up-canvaslib__grid">
        <article
          v-for="doc in canvasDocuments"
          :key="doc.id"
          class="up-canvascard"
          :class="{ 'is-selected': selectedIds.includes(doc.id) }"
          tabindex="0"
          @click="openDoc(doc)"
          @keydown.enter="openDoc(doc)"
        >
          <div class="up-canvascard__preview">
            <span class="up-canvascard__line" />
            <template v-for="node in doc.nodes.slice(0, 5)" :key="node.id">
              <i
                class="up-canvascard__node"
                :style="{ left: previewX(node, doc), top: previewY(node, doc), width: previewW(node, doc), height: previewH(node, doc) }"
              />
            </template>
            <span class="up-canvascard__count">{{ doc.nodes.length }} 节点 · {{ doc.connections.length }} 连线</span>
          </div>
          <div class="up-canvascard__body">
            <div class="up-canvascard__titleline">
              <input
                type="checkbox"
                :checked="selectedIds.includes(doc.id)"
                :aria-label="`选择画布 ${doc.title}`"
                @click.stop
                @change="toggleSelected(doc.id)"
              />
              <h3>{{ doc.title }}</h3>
              <button type="button" class="up-iconbtn up-canvascard__more" aria-label="更多操作" @click.stop="toggleMenu(doc.id)">⋯</button>
            </div>
            <p class="up-canvascard__meta">{{ doc.nodes.length }} 个节点 · {{ doc.connections.length }} 条连线 · {{ formatDate(doc.updatedAt) }}</p>
            <div v-if="menuId === doc.id" class="up-canvascard__menu" @click.stop>
              <button type="button" @click="renameDoc(doc)">重命名</button>
              <button type="button" @click="duplicateDoc(doc)">复制一份</button>
              <button type="button" @click="exportDoc(doc)">导出 JSON</button>
              <button type="button" class="up-canvascard__danger" @click="deleteDoc(doc)">删除</button>
            </div>
          </div>
        </article>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { toastError, toastSuccess } from '../toast'
import { cloneCanvasDocument, createCanvasDocument, createCanvasNode, makeCanvasId, normalizeCanvasDocument, normalizeCanvasDocumentsState } from '../canvas/document'
import { canvasDocuments, canvasDocumentsError, canvasDocumentsLoading, ensureCanvasDocumentsLoaded, saveCanvasDocuments } from '../canvas/store'
import type { CanvasDocument } from '../canvas/types'

const router = useRouter()
const importInput = ref<HTMLInputElement | null>(null)
const selectedIds = ref<string[]>([])
const menuId = ref('')

const selectedDocs = computed(() => canvasDocuments.value.filter((doc) => selectedIds.value.includes(doc.id)))

function formatDate(value: string): string {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}
function previewX(node: { position: { x: number }; width: number }, doc: CanvasDocument): string {
  const maxX = Math.max(1, ...doc.nodes.map((n) => n.position.x + n.width))
  return `${Math.min(95, Math.max(2, (node.position.x / maxX) * 90 + 3))}%`
}
function previewY(node: { position: { y: number }; height: number }, doc: CanvasDocument): string {
  const maxY = Math.max(1, ...doc.nodes.map((n) => n.position.y + n.height))
  return `${Math.min(85, Math.max(5, (node.position.y / maxY) * 80 + 8))}%`
}
function previewW(node: { width: number }, doc: CanvasDocument): string {
  const maxX = Math.max(1, ...doc.nodes.map((n) => n.position.x + n.width))
  return `${Math.min(38, Math.max(8, (node.width / maxX) * 90))}%`
}
function previewH(node: { height: number }, doc: CanvasDocument): string {
  const maxY = Math.max(1, ...doc.nodes.map((n) => n.position.y + n.height))
  return `${Math.min(34, Math.max(8, (node.height / maxY) * 80))}%`
}

function toggleSelected(id: string): void {
  selectedIds.value = selectedIds.value.includes(id) ? selectedIds.value.filter((x) => x !== id) : [...selectedIds.value, id]
}
function toggleMenu(id: string): void { menuId.value = menuId.value === id ? '' : id }
function openDoc(doc: CanvasDocument): void { void router.push({ name: 'canvas-project', params: { id: doc.id } }) }
function reload(): void { void ensureCanvasDocumentsLoaded(true) }

async function createNew(): Promise<void> {
  const doc = createCanvasDocument(`画布 ${canvasDocuments.value.length + 1}`)
  canvasDocuments.value = [doc, ...canvasDocuments.value]
  if (!await saveCanvasDocuments(canvasDocuments.value)) {
    toastError(canvasDocumentsError.value || '新建画布保存失败，请稍后重试')
    return
  }
  toastSuccess('已新建画布')
  void router.push({ name: 'canvas-project', params: { id: doc.id } })
}
async function renameDoc(doc: CanvasDocument): Promise<void> {
  menuId.value = ''
  const title = window.prompt('画布名称', doc.title)?.trim()
  if (!title || title === doc.title) return
  doc.title = title
  doc.updatedAt = new Date().toISOString()
  canvasDocuments.value = [...canvasDocuments.value]
  if (await saveCanvasDocuments()) toastSuccess('已重命名')
}
async function duplicateDoc(doc: CanvasDocument): Promise<void> {
  menuId.value = ''
  const copy = cloneCanvasDocument(doc)
  copy.id = makeCanvasId('doc')
  copy.title = `${doc.title} 副本`
  const now = new Date().toISOString()
  copy.createdAt = now
  copy.updatedAt = now
  canvasDocuments.value = [copy, ...canvasDocuments.value]
  if (await saveCanvasDocuments()) toastSuccess('已复制画布')
}
async function deleteDoc(doc: CanvasDocument): Promise<void> {
  menuId.value = ''
  if (!window.confirm(`删除画布「${doc.title}」？此操作会保存到云端。`)) return
  canvasDocuments.value = canvasDocuments.value.filter((item) => item.id !== doc.id)
  selectedIds.value = selectedIds.value.filter((id) => id !== doc.id)
  if (await saveCanvasDocuments()) toastSuccess('已删除画布')
}
function exportDoc(doc: CanvasDocument): void {
  menuId.value = ''
  downloadJson(doc.title, { version: 1, projects: [doc] })
}
function exportSelected(): void {
  if (!selectedDocs.value.length) return
  downloadJson('画布合集', { version: 1, projects: selectedDocs.value })
}
function downloadJson(name: string, payload: unknown): void {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${name.replace(/[\\/:*?"<>|]/g, '_')}.canvas.json`
  a.click()
  URL.revokeObjectURL(url)
}
async function deleteSelected(): Promise<void> {
  if (!selectedIds.value.length || !window.confirm(`删除选中的 ${selectedIds.value.length} 张画布？`)) return
  const set = new Set(selectedIds.value)
  canvasDocuments.value = canvasDocuments.value.filter((doc) => !set.has(doc.id))
  selectedIds.value = []
  if (await saveCanvasDocuments()) toastSuccess('已删除选中画布')
}
function importFile(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = async () => {
    try {
      const raw = JSON.parse(String(reader.result || ''))
      const state = normalizeCanvasDocumentsState(raw)
      const single = !state.projects.length ? normalizeCanvasDocument(raw) : null
      const imported = single ? [single] : state.projects
      if (!imported.length) throw new Error('没有可导入的画布')
      const existing = new Set(canvasDocuments.value.map((doc) => doc.id))
      const next = imported.map((doc) => {
        if (!existing.has(doc.id)) return doc
        const copy = cloneCanvasDocument(doc)
        copy.id = makeCanvasId('doc')
        copy.title = `${doc.title} 导入`
        return copy
      })
      canvasDocuments.value = [...next, ...canvasDocuments.value]
      if (await saveCanvasDocuments()) toastSuccess(`已导入 ${next.length} 张画布`)
    } catch (err) {
      toastError(err instanceof Error ? err.message : '导入失败')
    } finally {
      input.value = ''
    }
  }
  reader.readAsText(file)
}

onMounted(async () => {
  await ensureCanvasDocumentsLoaded()
  const prefill = sessionStorage.getItem('qm_canvas_prefill')
  if (!prefill || !prefill.trim()) return
  sessionStorage.removeItem('qm_canvas_prefill')
  const doc = createCanvasDocument('带入的画布提示词')
  const node = createCanvasNode('text', 80, 80)
  node.title = '带入的提示词'
  node.metadata.content = prefill
  doc.nodes.push(node)
  canvasDocuments.value = [doc, ...canvasDocuments.value]
  if (!await saveCanvasDocuments()) {
    toastError(canvasDocumentsError.value || '提示词已带入，但新画布保存失败，请稍后重试')
    return
  }
  toastSuccess('提示词已带入新画布')
  void router.push({ name: 'canvas-project', params: { id: doc.id } })
})
</script>

<style scoped>
.up-canvaslib { min-height: calc(100dvh - 64px); box-sizing: border-box; padding: 30px 34px 44px; overflow-y: auto; background: hsl(var(--background)); }
.up-canvaslib__hero { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 20px; margin-bottom: 22px; }
.up-canvaslib__hero h1 { margin: 4px 0 8px; font-size: 32px; letter-spacing: -0.02em; }
.up-canvaslib__hero p:not(.up-kicker) { margin: 0; max-width: 640px; color: hsl(var(--muted-foreground)); font-size: 13px; line-height: 1.6; }
.up-canvaslib__hero-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.up-canvaslib__notice { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; padding: 9px 12px; border: 1px solid hsl(var(--warning) / 0.45); border-radius: 8px; background: hsl(var(--warning) / 0.08); font-size: 12px; }
.up-canvaslib__state, .up-canvaslib__empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; min-height: 360px; border: 1px dashed hsl(var(--border)); border-radius: 16px; color: hsl(var(--muted-foreground)); text-align: center; }
.up-canvaslib__empty-mark { font-size: 40px; color: hsl(var(--primary)); }
.up-canvaslib__empty h2 { margin: 0; color: hsl(var(--foreground)); font-size: 20px; }
.up-canvaslib__empty p { margin: 0 0 8px; max-width: 420px; font-size: 13px; }
.up-canvaslib__bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin-bottom: 12px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-canvaslib__selected { display: inline-flex; gap: 10px; align-items: center; color: hsl(var(--foreground)); }
.up-canvaslib__danger, .up-canvascard__danger { color: hsl(var(--destructive)); }
.up-canvaslib__bar > .up-linkbtn:last-child { margin-left: auto; }
.up-canvaslib__grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr)); gap: 16px; }
.up-canvascard { position: relative; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 14px; background: hsl(var(--card)); cursor: pointer; transition: border-color .18s ease, transform .18s ease, box-shadow .18s ease; }
.up-canvascard:hover, .up-canvascard:focus-visible, .up-canvascard.is-selected { border-color: hsl(var(--primary) / .65); box-shadow: 0 10px 28px hsl(var(--primary) / .08); outline: none; }
.up-canvascard__preview { position: relative; height: 142px; overflow: hidden; background-color: hsl(var(--muted) / .55); background-image: radial-gradient(hsl(var(--muted-foreground) / .35) 1px, transparent 1px); background-size: 12px 12px; }
.up-canvascard__line { position: absolute; left: 12%; right: 12%; top: 52%; height: 1px; background: hsl(var(--primary) / .24); transform: rotate(-8deg); }
.up-canvascard__node { position: absolute; display: block; border: 1px solid hsl(var(--primary) / .36); border-radius: 5px; background: hsl(var(--card) / .8); box-shadow: 0 2px 8px hsl(var(--foreground) / .06); }
.up-canvascard__count { position: absolute; right: 9px; bottom: 8px; padding: 3px 7px; border-radius: 999px; background: hsl(var(--background) / .88); color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-canvascard__body { position: relative; padding: 11px 12px 13px; }
.up-canvascard__titleline { display: flex; align-items: center; gap: 7px; }
.up-canvascard__titleline input { accent-color: hsl(var(--primary)); width: 15px; height: 15px; flex: none; }
.up-canvascard__titleline h3 { flex: 1; margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; }
.up-canvascard__more { width: 26px; height: 26px; flex: none; }
.up-canvascard__meta { margin: 7px 0 0 22px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvascard__menu { position: absolute; z-index: 2; right: 10px; top: 40px; display: flex; flex-direction: column; min-width: 124px; padding: 5px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--popover)); box-shadow: 0 12px 32px hsl(var(--shadow-color, 0 0 0) / .2); }
.up-canvascard__menu button { padding: 7px 9px; border: 0; border-radius: 6px; background: transparent; color: hsl(var(--foreground)); text-align: left; font-size: 12px; cursor: pointer; }
.up-canvascard__menu button:hover { background: hsl(var(--muted)); }
@media (max-width: 640px) {
  .up-canvaslib { padding: 20px 14px 30px; }
  .up-canvaslib__hero h1 { font-size: 26px; }
  .up-canvaslib__hero-actions { width: 100%; }
  .up-canvaslib__hero-actions .up-btn { flex: 1 1 120px; min-height: 44px; }
  .up-canvascard__preview { height: 132px; }
}
</style>
