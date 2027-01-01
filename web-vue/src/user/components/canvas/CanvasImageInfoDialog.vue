<template>
  <AppDialog :open="true" title="图片信息" eyebrow="CANVAS · IMAGE INFO" width="660px" @close="emit('close')">
    <div class="up-canvasinfo">
      <div class="up-canvasinfo__hero">
        <div class="up-canvasinfo__thumb">
          <img v-if="primaryUrl" :src="primaryUrl" alt="当前主图预览" />
          <span v-else>当前节点没有主图</span>
        </div>
        <div class="up-canvasinfo__headline">
          <strong>{{ node.title || '图片节点' }}</strong>
          <small>节点 ID：{{ node.id }}</small>
          <span class="up-canvasinfo__tag">{{ generationTypeLabel }}</span>
        </div>
      </div>

      <dl class="up-canvasinfo__grid">
        <dt>节点标题</dt>
        <dd>{{ node.title || '未命名' }}</dd>

        <dt>图片数量 / 主图</dt>
        <dd>{{ images.length }} 张 · 主图 {{ primaryPositionLabel }} · ID {{ primary?.id || '—' }}</dd>

        <dt>主图 URL</dt>
        <dd class="up-canvasinfo__urlcell">
          <code>{{ primary?.url || '—' }}</code>
          <span class="up-canvasinfo__actions">
            <a
              v-if="primaryUrl"
              class="up-btn up-btn--sm"
              :href="primaryUrl"
              target="_blank"
              rel="noopener noreferrer"
            >打开原图</a>
            <button
              type="button"
              class="up-btn up-btn--sm"
              :disabled="!primary?.url"
              @click="copyText(primary?.url || '', 'url')"
            >{{ copied === 'url' ? '已复制' : '复制 URL' }}</button>
          </span>
        </dd>

        <dt>自然尺寸</dt>
        <dd>
          <span v-if="sizeState === 'loading'" role="status">正在解码图片…</span>
          <span v-else-if="sizeState === 'ready'">{{ naturalWidth }} × {{ naturalHeight }} px</span>
          <span v-else-if="sizeState === 'error'">读取失败（图片可能无法解码）</span>
          <span v-else>—</span>
        </dd>

        <dt>模型</dt>
        <dd>{{ node.metadata.model || '—' }}</dd>

        <dt>生成参数</dt>
        <dd>尺寸 {{ node.metadata.size || '自动' }} · 质量 {{ node.metadata.quality || '—' }} · 张数 {{ node.metadata.count ?? images.length }}</dd>

        <dt>来源 / 类型</dt>
        <dd>{{ sourceLabel }} · generationType={{ generationTypeLabel }}<template v-if="editModeLabel"> · imageEditMode={{ editModeLabel }}</template></dd>

        <dt>提示词</dt>
        <dd>
          <div v-if="promptText" class="up-canvasinfo__prompt">
            <pre>{{ promptText }}</pre>
            <button type="button" class="up-btn up-btn--sm" @click="copyText(promptText, 'prompt')">{{ copied === 'prompt' ? '已复制' : '复制提示词' }}</button>
          </div>
          <span v-else>—</span>
        </dd>

        <dt>时间</dt>
        <dd>画布最后更新 {{ formatDateTime(canvasUpdatedAt || '') }}<template v-if="generatedAtLabel"> · 最近生成 {{ generatedAtLabel }}</template></dd>
      </dl>

      <p class="up-field__hint">只读信息：不会修改节点或画布，也不会调用模型、发起请求或扣费。</p>
    </div>
    <template #footer>
      <button type="button" class="up-btn" @click="emit('close')">关闭</button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppDialog from '../AppDialog.vue'
import { formatDateTime } from '../../format'
import { toastError } from '../../toast'
import { captureDialogFocusReturn } from '../../canvas/dialogFocusReturn'
import type { CanvasImageResult, CanvasNodeData } from '../../canvas/types'

const props = defineProps<{
  node: CanvasNodeData
  canvasUpdatedAt?: string
}>()

const emit = defineEmits<{ (event: 'close'): void }>()

// QA256 P2-1: Focus restoration for the v-if + open=true wrapper (see
// canvas/dialogFocusReturn.ts). Captured before AppDialog focuses its panel.
const focusReturn = captureDialogFocusReturn()

const images = computed<CanvasImageResult[]>(() => (props.node.metadata.images || []).filter(
  (image): image is CanvasImageResult => !!image && typeof image.url === 'string' && image.url.length > 0,
))
const primaryIndex = computed(() => {
  const explicit = images.value.findIndex((image) => image.id === props.node.metadata.primaryImageId)
  if (explicit >= 0) return explicit
  return images.value.length ? 0 : -1
})
const primary = computed(() => (primaryIndex.value >= 0 ? images.value[primaryIndex.value] : null))
const primaryPositionLabel = computed(() => primaryIndex.value >= 0
  ? `第 ${primaryIndex.value + 1} / ${images.value.length} 张`
  : '—')

function absoluteUrl(url: string): string {
  try { return new URL(url, window.location.origin).href } catch { return url }
}
const primaryUrl = computed(() => (primary.value?.url ? absoluteUrl(primary.value.url) : ''))
const promptText = computed(() => String(props.node.metadata.prompt || ''))
const sourceLabel = computed(() => String(props.node.metadata.source || '未标注'))
const generationTypeLabel = computed(() => String(props.node.metadata.generationType || '未标注'))
const editModeLabel = computed(() => String(props.node.metadata.imageEditMode || ''))
const generatedAtLabel = computed(() => {
  const raw = Number(props.node.metadata.generationStartedAt)
  if (!Number.isFinite(raw) || raw <= 0) return ''
  const date = new Date(raw)
  return Number.isNaN(date.getTime()) ? '' : formatDateTime(date.toISOString())
})

// Natural dimensions must come from decoding, not from the loading event or
// from metadata (which may be stale / missing). `decode()` also covers images
// that are already in the browser cache.
const naturalWidth = ref(0)
const naturalHeight = ref(0)
const sizeState = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
let decodeRun = 0

async function decodePrimary(): Promise<void> {
  const run = ++decodeRun
  naturalWidth.value = 0
  naturalHeight.value = 0
  const url = primaryUrl.value
  if (!url) {
    sizeState.value = 'idle'
    return
  }
  sizeState.value = 'loading'
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    if (run !== decodeRun) return
    if (!(image.naturalWidth > 0 && image.naturalHeight > 0)) throw new Error('empty natural size')
    naturalWidth.value = image.naturalWidth
    naturalHeight.value = image.naturalHeight
    sizeState.value = 'ready'
  } catch {
    if (run !== decodeRun) return
    sizeState.value = 'error'
  }
}

watch(primaryUrl, () => { void decodePrimary() })
onMounted(() => { void decodePrimary() })
onBeforeUnmount(() => { decodeRun += 1 })

const copied = ref('')
let copyTimer: number | null = null

async function copyText(value: string, key: string): Promise<void> {
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    copied.value = key
    if (copyTimer !== null) window.clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => {
      copied.value = ''
      copyTimer = null
    }, 1600)
  } catch {
    toastError('复制失败，请手动选择并复制')
  }
}

onBeforeUnmount(() => {
  if (copyTimer !== null) window.clearTimeout(copyTimer)
  focusReturn.restore()
})
</script>

<style scoped>
.up-canvasinfo { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.up-canvasinfo__hero { display: flex; align-items: center; gap: 12px; min-width: 0; }
.up-canvasinfo__thumb { display: flex; align-items: center; justify-content: center; flex: none; width: 92px; height: 92px; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .25); color: hsl(var(--muted-foreground)); font-size: 10px; text-align: center; }
.up-canvasinfo__thumb img { display: block; width: 100%; height: 100%; object-fit: contain; }
.up-canvasinfo__headline { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.up-canvasinfo__headline strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; }
.up-canvasinfo__headline small { overflow-wrap: anywhere; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-canvasinfo__tag { align-self: flex-start; padding: 1px 6px; border: 1px solid hsl(var(--border)); border-radius: 99px; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-canvasinfo__grid { display: grid; grid-template-columns: 112px minmax(0, 1fr); gap: 7px 12px; margin: 0; }
.up-canvasinfo__grid dt { color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
.up-canvasinfo__grid dd { min-width: 0; margin: 0; color: hsl(var(--foreground)); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.up-canvasinfo__urlcell { display: flex; flex-direction: column; gap: 5px; }
.up-canvasinfo__urlcell code { display: block; overflow-wrap: anywhere; font-size: 11px; line-height: 1.5; color: hsl(var(--foreground)); }
.up-canvasinfo__actions { display: flex; flex-wrap: wrap; gap: 6px; }
.up-canvasinfo__prompt { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; }
.up-canvasinfo__prompt pre { width: 100%; max-height: 150px; margin: 0; padding: 7px 9px; overflow: auto; box-sizing: border-box; border: 1px solid hsl(var(--border)); border-radius: 6px; background: hsl(var(--muted) / .25); color: hsl(var(--foreground)); font: inherit; font-size: 11px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .up-canvasinfo__grid { grid-template-columns: 1fr; gap: 2px; }
  .up-canvasinfo__grid dd { margin-bottom: 7px; }
}
</style>
