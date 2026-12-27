<template>
  <div class="up-view up-genboxedit">
    <PageHead eyebrow="GENBOX · PRECISION EDIT" title="GenBox 精准改图">
      <template #actions>
        <RouterLink to="/genbox/library" class="up-btn">媒体库</RouterLink>
        <RouterLink to="/genbox/expand" class="up-btn">扩图</RouterLink>
        <RouterLink to="/genbox/cutout" class="up-btn">抠图</RouterLink>
        <RouterLink to="/genbox" class="up-btn"><UiIcon name="arrow-left" :size="15" />多模型对比</RouterLink>
        <RouterLink to="/workshop" class="up-btn">创意工坊</RouterLink>
      </template>
      上传一张底图，描述要怎么改；生成后保留「原图 / 结果」并排版本。可打开「编号批注」在图上点选修改位置。箭头/矩形等绘图批注、扩图、抠图继续迁入本菜单。
    </PageHead>

    <div v-if="modelsError" class="up-alert up-alert--warning up-mb16" role="alert"><UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></div></div>

    <div class="up-genboxedit__grid">
      <section class="up-card up-genboxedit__form">
        <div class="up-sectionhead"><div><p class="up-kicker">SOURCE IMAGE</p><h2>底图与修改要求</h2></div><span class="up-field__hint">单张图片 ≤50MB</span></div>
        <div class="up-genboxedit__drop" :class="{ 'is-annotating': annotationMode }" @click="addAnnotation">
          <div v-if="sourcePreview" class="up-genboxedit__stage" :class="{ 'is-drawing': annotationMode && drawTool !== 'pin' }" @pointerdown="startShape" @pointermove="moveShape" @pointerup="endShape" @pointercancel="endShape">
            <img :src="sourcePreview" alt="待修改的底图" />
            <svg v-if="allShapes.length" class="up-genboxedit__shapes" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <marker id="genbox-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 z" fill="#e11d48" /></marker>
              </defs>
              <template v-for="shape in allShapes" :key="shape.id">
                <rect v-if="shape.type === 'rect'" :x="Math.min(shape.x1, shape.x2)" :y="Math.min(shape.y1, shape.y2)" :width="Math.abs(shape.x2 - shape.x1)" :height="Math.abs(shape.y2 - shape.y1)" />
                <ellipse v-else-if="shape.type === 'ellipse'" :cx="(shape.x1 + shape.x2) / 2" :cy="(shape.y1 + shape.y2) / 2" :rx="Math.abs(shape.x2 - shape.x1) / 2" :ry="Math.abs(shape.y2 - shape.y1) / 2" />
                <line v-else-if="shape.type === 'arrow'" :x1="shape.x1" :y1="shape.y1" :x2="shape.x2" :y2="shape.y2" marker-end="url(#genbox-arrow)" />
                <polyline v-else :points="(shape.points || []).map((p) => `${p[0]},${p[1]}`).join(' ')" />
              </template>
            </svg>
            <div v-if="annotations.length" class="up-genboxedit__pins" aria-hidden="true">
              <span v-for="(annotation, index) in annotations" :key="annotation.id" :style="{ left: `${annotation.x}%`, top: `${annotation.y}%` }">{{ index + 1 }}</span>
            </div>
          </div>
          <div v-if="!sourcePreview" class="up-genboxedit__placeholder"><UiIcon name="image" :size="28" /><span>还没有底图</span></div>
        </div>
        <div class="up-genboxedit__pickrow">
          <label class="up-btn up-btn--sm up-genboxedit__pick" for="genbox-edit-file"><UiIcon name="image" :size="14" />选择底图</label>
          <input id="genbox-edit-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" class="up-genboxedit__file" @change="pickFile" />
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': annotationMode }" :disabled="!sourcePreview" @click.stop="toggleAnnotation"><UiIcon name="plus" :size="14" />{{ annotationMode ? '退出批注' : '开启批注' }}</button>
          <span class="up-field__hint">{{ sourceName || (sourceUrl ? '当前底图来自上一张结果' : '支持 PNG / JPG / WebP / GIF') }}</span>
        </div>
        <div v-if="annotationMode" class="up-genboxedit__tools">
          <button v-for="tool in drawTools" :key="tool.id" type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': drawTool === tool.id }" @click.stop="drawTool = tool.id">{{ tool.label }}</button>
          <span style="flex: 1 1 auto"></span>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canMarkUndo" @click="undoMarks">撤销</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canMarkRedo" @click="redoMarks">重做</button>
        </div>
        <div v-if="annotations.length || shapes.length" class="up-genboxedit__annotationlist">
          <div v-for="(annotation, index) in annotations" :key="annotation.id" class="up-genboxedit__annotationrow">
            <span class="up-genboxedit__pin">{{ index + 1 }}</span>
            <input v-model="annotation.text" class="up-input" maxlength="240" :placeholder="`第 ${index + 1} 处要怎么改？`" />
            <button type="button" class="up-linkbtn" @click="removeAnnotation(annotation.id)">移除</button>
          </div>
          <p v-if="shapes.length" class="up-field__hint">图形批注 {{ shapes.length }} 个（红框/椭圆/箭头/笔迹会一起发给模型）</p>
          <button type="button" class="up-linkbtn" @click="clearMarks">清除全部批注</button>
        </div>
        <div class="up-genboxedit__prompthead">
          <label for="genbox-edit-prompt" class="up-label">修改要求 <span class="up-required">*</span></label>
          <button type="button" class="up-btn up-btn--sm" :disabled="assistBusy || !prompt.trim() || !chatModelAvailable" @click="enhancePrompt">
            <UiIcon :name="assistBusy ? 'loader' : 'sparkles'" :size="14" />{{ assistBusy ? '优化中…' : '让助手优化修改要求' }}
          </button>
        </div>
        <p v-if="chatModelsLoading && !chatModels.length" class="up-field__hint">正在读取可用文本模型…</p>
        <p v-else-if="chatModelsLoaded && !chatModels.length && !chatModelsError" class="up-field__hint">{{ chatModelsEmptyMessage }}</p>
        <textarea id="genbox-edit-prompt" v-model="prompt" class="up-textarea" rows="4" maxlength="50000" placeholder="例如：把背景换成黄昏的海边，保留人物和构图不变"></textarea>
        <CreativeGroupSelect />
        <div class="up-genboxedit__controls">
          <label>模型
            <select v-model="model" class="up-input"><option v-for="m in imageModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option></select>
          </label>
          <label>质量
            <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select>
          </label>
        </div>
        <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取支持图片编辑的模型…</p>
        <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
        <div class="up-genboxedit__foot">
          <span class="up-field__hint">使用当前账号余额计费，失败不扣费；助手优化按文本模型 token 计费。</span>
          <button type="button" class="up-btn up-btn--primary" :disabled="running || !prompt.trim() || !modelAvailable || (!sourceFile && !sourceUrl)" @click="generate">
            <UiIcon :name="running ? 'loader' : 'sparkles'" :size="16" />{{ running ? '正在改图…' : '生成改图' }}
          </button>
        </div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      </section>

      <section class="up-card up-genboxedit__versions" aria-label="改图版本对比">
        <div class="up-sectionhead"><div><p class="up-kicker">VERSION COMPARE</p><h2>版本对比</h2></div><span v-if="versions.length" class="up-field__hint">共 {{ versions.length }} 个版本</span><button v-if="versions.length" type="button" class="up-btn up-btn--sm" :disabled="running" @click="clearVersions">清空历史</button></div>
        <div v-if="!versions.length" class="up-genboxedit__empty"><UiIcon name="sparkles" :size="28" /><strong>还没有改图结果</strong><span>选择底图、写清修改要求，点「生成改图」后这里会出现原图 / 结果并排版本。</span></div>
        <template v-else>
          <div class="up-genboxedit__compare">
            <figure>
              <img v-if="latest.before" :src="latest.before" alt="改图前原图" />
              <div v-else class="up-genboxedit__imgmissing"><UiIcon name="image" :size="24" /><span>原图未保留</span></div>
              <figcaption>改图前</figcaption>
            </figure>
            <figure>
              <img v-if="latest.after" :src="latest.after" alt="改图后结果" />
              <div v-else class="up-genboxedit__imgmissing"><UiIcon name="image" :size="24" /><span>结果图未保留</span></div>
              <figcaption>改图后 · {{ latest.model }}</figcaption>
            </figure>
          </div>
          <p class="up-genboxedit__lastprompt">{{ latest.prompt }}</p>
          <div class="up-genboxedit__versionactions">
            <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="!latest.after" @click="useAsSource(latest.after)">以此结果继续改图</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="!latest.after" @click="saveLatest">存入媒体库</button>
            <a v-if="latest.after" :href="latest.after" target="_blank" rel="noopener noreferrer" class="up-btn up-btn--sm">打开结果原图</a>
          </div>
          <details v-if="versions.length > 1" class="up-genboxedit__history">
            <summary>历史版本（{{ versions.length }}）</summary>
            <div class="up-genboxedit__historylist">
              <button v-for="(version, index) in versions" :key="version.id" type="button" class="up-genboxedit__historyitem" :class="{ 'is-active': version.id === latest.id }" @click="activeId = version.id">
                <img v-if="version.after" :src="version.after" :alt="`版本 ${versions.length - index}`" /><span v-else class="up-genboxedit__historymissing">无图</span><span>V{{ versions.length - index }}</span>
              </button>
            </div>
          </details>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { GENBOX_EDIT_ACTIVE_KEY, GENBOX_EDIT_VERSIONS_KEY, readCreativeItem, writeCreativeItem } from '../creativeStorage'
import { priceText } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { MAX_STORED_EDIT_VERSIONS, persistableImageUrl, readStoredHistoryArray, writeStoredHistoryArray } from '../genboxHistory'
import { useUserAuthStore } from '../stores/auth'
import { toastSuccess } from '../toast'

const route = useRoute()

type EditVersion = { id: string; before: string; after: string; prompt: string; model: string; at: number }
type Annotation = { id: string; x: number; y: number; text: string }
type ShapeType = 'rect' | 'ellipse' | 'arrow' | 'brush'
type DrawTool = 'pin' | ShapeType
type DrawShape = { id: string; type: ShapeType; x1: number; y1: number; x2: number; y2: number; points?: number[][] }
const drawTools: { id: DrawTool; label: string }[] = [
  { id: 'pin', label: '编号' }, { id: 'rect', label: '矩形' }, { id: 'ellipse', label: '椭圆' },
  { id: 'arrow', label: '箭头' }, { id: 'brush', label: '画笔' },
]
const model = ref('')
const prompt = ref('')
const quality = ref('auto')
const chatModel = ref('')
const assistBusy = ref(false)
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
} = useCreativeCatalog('image.edit', model)
const {
  items: chatModels,
  loading: chatModelsLoading,
  error: chatModelsError,
  loaded: chatModelsLoaded,
  emptyMessage: chatModelsEmptyMessage,
  reload: reloadChatModels,
} = useCreativeCatalog('chat.complete', chatModel)
const modelsError = computed(() => imageModelsError.value || chatModelsError.value || '')
const modelAvailable = computed(
  () => !!model.value && imageModels.value.some((item) => item.model === model.value),
)
const chatModelAvailable = computed(
  () => !!chatModel.value && chatModels.value.some((item) => item.model === chatModel.value),
)
function reloadModels(): void {
  void reloadImageModels()
  void reloadChatModels()
}
const sourceFile = ref<File | null>(null)
const sourceUrl = ref('')
const sourcePreview = ref('')
const sourceName = ref('')
const sourceObjectUrl = ref('')
const createdObjectUrls = new Set<string>()
const versions = ref<EditVersion[]>([])
const activeId = ref('')
const auth = useUserAuthStore()
const running = ref(false)
const error = ref('')
const annotations = ref<Annotation[]>([])
const annotationMode = ref(false)
const drawTool = ref<DrawTool>('pin')
const shapes = ref<DrawShape[]>([])
const draftShape = ref<DrawShape | null>(null)
const allShapes = computed(() => draftShape.value ? [...shapes.value, draftShape.value] : shapes.value)
const markUndo = ref<string[]>([])
const markRedo = ref<string[]>([])
const canMarkUndo = computed(() => markUndo.value.length > 1)
const canMarkRedo = computed(() => markRedo.value.length > 0)
let markTimer: number | null = null
let markGuard = false
const latest = computed(() => versions.value.find((v) => v.id === activeId.value) || versions.value[0])
const uid = (): string => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`

function markSnapshot(): string {
  return JSON.stringify({ annotations: annotations.value, shapes: shapes.value })
}
function initMarkHistory(): void {
  if (markTimer !== null) { window.clearTimeout(markTimer); markTimer = null }
  markUndo.value = [markSnapshot()]
  markRedo.value = []
}
function scheduleMarkHistory(): void {
  if (markGuard) return
  if (markTimer !== null) window.clearTimeout(markTimer)
  markTimer = window.setTimeout(() => {
    markTimer = null
    const snapshot = markSnapshot()
    if (snapshot === markUndo.value[markUndo.value.length - 1]) return
    markUndo.value = [...markUndo.value, snapshot].slice(-50)
    markRedo.value = []
  }, 350)
}
async function undoMarks(): Promise<void> {
  if (!canMarkUndo.value) return
  if (markTimer !== null) { window.clearTimeout(markTimer); markTimer = null }
  const current = markSnapshot()
  if (current !== markUndo.value[markUndo.value.length - 1]) markUndo.value = [...markUndo.value, current]
  const previous = markUndo.value[markUndo.value.length - 2]
  markUndo.value = markUndo.value.slice(0, -1)
  markRedo.value = [...markRedo.value, current]
  markGuard = true
  const data = JSON.parse(previous) as { annotations?: Annotation[]; shapes?: DrawShape[] }
  annotations.value = data.annotations || []
  shapes.value = data.shapes || []
  draftShape.value = null
  await nextTick()
  markGuard = false
}
async function redoMarks(): Promise<void> {
  if (!canMarkRedo.value) return
  if (markTimer !== null) { window.clearTimeout(markTimer); markTimer = null }
  const next = markRedo.value[markRedo.value.length - 1]
  markRedo.value = markRedo.value.slice(0, -1)
  markUndo.value = [...markUndo.value, next]
  markGuard = true
  const data = JSON.parse(next) as { annotations?: Annotation[]; shapes?: DrawShape[] }
  annotations.value = data.annotations || []
  shapes.value = data.shapes || []
  draftShape.value = null
  await nextTick()
  markGuard = false
}

function pickFile(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }
  sourceFile.value = file
  sourceUrl.value = ''
  sourceName.value = file.name
  sourceObjectUrl.value = URL.createObjectURL(file)
  createdObjectUrls.add(sourceObjectUrl.value)
  sourcePreview.value = sourceObjectUrl.value
  annotations.value = []
  shapes.value = []
  draftShape.value = null
  annotationMode.value = false
  initMarkHistory()
  error.value = ''
}
function useAsSource(url: string): void {
  sourceFile.value = null
  sourceObjectUrl.value = ''
  sourceUrl.value = url
  sourcePreview.value = url
  sourceName.value = '来自上一个改图结果'
  prompt.value = ''
  annotations.value = []
  shapes.value = []
  draftShape.value = null
  annotationMode.value = false
  initMarkHistory()
  document.getElementById('genbox-edit-prompt')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  document.getElementById('genbox-edit-prompt')?.focus()
}
function addAnnotation(event: MouseEvent): void {
  if (!annotationMode.value || drawTool.value !== 'pin') return
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  annotations.value.push({
    id: uid(),
    x: Math.round(Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100)) * 10) / 10,
    y: Math.round(Math.min(100, Math.max(0, ((event.clientY - rect.top) / rect.height) * 100)) * 10) / 10,
    text: '',
  })
  event.stopPropagation()
}
function removeAnnotation(annotationId: string): void {
  annotations.value = annotations.value.filter((item) => item.id !== annotationId)
}
function toggleAnnotation(): void {
  annotationMode.value = !annotationMode.value
  if (annotationMode.value) drawTool.value = 'pin'
  draftShape.value = null
}
function clearMarks(): void {
  annotations.value = []
  shapes.value = []
  draftShape.value = null
}
function normalizedPoint(event: PointerEvent | MouseEvent): { x: number; y: number } | null {
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return null
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  return {
    x: Math.round(Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100)) * 10) / 10,
    y: Math.round(Math.min(100, Math.max(0, ((event.clientY - rect.top) / rect.height) * 100)) * 10) / 10,
  }
}
function startShape(event: PointerEvent): void {
  if (!annotationMode.value || drawTool.value === 'pin' || event.button !== 0) return
  const point = normalizedPoint(event)
  if (!point) return
  event.preventDefault()
  const tool = drawTool.value
  draftShape.value = {
    id: uid(), type: tool, x1: point.x, y1: point.y, x2: point.x, y2: point.y,
    ...(tool === 'brush' ? { points: [[point.x, point.y]] } : {}),
  }
  try { (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId) } catch { /* synthetic pointer or unsupported */ }
}
function moveShape(event: PointerEvent): void {
  const shape = draftShape.value
  if (!shape) return
  const point = normalizedPoint(event)
  if (!point) return
  if (shape.type === 'brush') {
    const points = shape.points || (shape.points = [])
    const last = points[points.length - 1]
    if (!last || Math.hypot(point.x - last[0], point.y - last[1]) > 0.45) points.push([point.x, point.y])
  } else {
    shape.x2 = point.x
    shape.y2 = point.y
  }
}
function endShape(event: PointerEvent): void {
  const shape = draftShape.value
  if (!shape) return
  if (shape.type === 'brush') {
    if ((shape.points || []).length > 1) shapes.value.push(shape)
  } else if (Math.hypot(shape.x2 - shape.x1, shape.y2 - shape.y1) > 1.2) {
    shapes.value.push(shape)
  }
  draftShape.value = null
  try { (event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId) } catch { /* noop */ }
}
async function annotatedFile(): Promise<File | null> {
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return null
  const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(img.naturalWidth * scale))
  canvas.height = Math.max(1, Math.round(img.naturalHeight * scale))
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
  const r = Math.max(11, Math.floor(Math.min(canvas.width, canvas.height) * 0.022))
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  annotations.value.forEach((annotation, index) => {
    const x = (annotation.x / 100) * canvas.width
    const y = (annotation.y / 100) * canvas.height
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fillStyle = '#e11d48'
    ctx.fill()
    ctx.strokeStyle = '#ffffff'
    ctx.lineWidth = Math.max(2, r * 0.16)
    ctx.stroke()
    ctx.fillStyle = '#ffffff'
    ctx.font = `bold ${Math.round(r * 1.2)}px sans-serif`
    ctx.fillText(String(index + 1), x, y + 1)
  })
  const line = Math.max(4, Math.round(Math.min(canvas.width, canvas.height) * 0.007))
  ctx.save()
  ctx.strokeStyle = '#e11d48'
  ctx.fillStyle = '#e11d48'
  ctx.lineWidth = line
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  for (const shape of shapes.value) {
    const x1 = (shape.x1 / 100) * canvas.width
    const y1 = (shape.y1 / 100) * canvas.height
    const x2 = (shape.x2 / 100) * canvas.width
    const y2 = (shape.y2 / 100) * canvas.height
    if (shape.type === 'rect') {
      if (Math.abs(x2 - x1) < 2 || Math.abs(y2 - y1) < 2) continue
      ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
    } else if (shape.type === 'ellipse') {
      ctx.beginPath()
      ctx.ellipse((x1 + x2) / 2, (y1 + y2) / 2, Math.abs(x2 - x1) / 2, Math.abs(y2 - y1) / 2, 0, 0, Math.PI * 2)
      ctx.stroke()
    } else if (shape.type === 'arrow') {
      const angle = Math.atan2(y2 - y1, x2 - x1)
      const head = Math.max(line * 3, 14)
      ctx.beginPath()
      ctx.moveTo(x1, y1)
      ctx.lineTo(x2, y2)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(x2, y2)
      ctx.lineTo(x2 - head * Math.cos(angle - 0.45), y2 - head * Math.sin(angle - 0.45))
      ctx.lineTo(x2 - head * Math.cos(angle + 0.45), y2 - head * Math.sin(angle + 0.45))
      ctx.closePath()
      ctx.fill()
    } else if ((shape.points || []).length > 1) {
      ctx.beginPath()
      ;(shape.points || []).forEach((point, index) => {
        const px = (point[0] / 100) * canvas.width
        const py = (point[1] / 100) * canvas.height
        if (index === 0) ctx.moveTo(px, py)
        else ctx.lineTo(px, py)
      })
      ctx.stroke()
    }
  }
  ctx.restore()
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  return blob ? new File([blob], 'genbox-annotated.png', { type: 'image/png' }) : null
}
function normalizedSource(): string {
  const url = sourcePreview.value || sourceUrl.value
  try { return new URL(url, window.location.origin).href } catch { return url }
}
async function generate(): Promise<void> {
  if (running.value) return
  const text = prompt.value.trim()
  if (!text) { error.value = '请输入修改要求'; return }
  if (!modelAvailable.value) { error.value = imageModelsEmptyMessage.value || '当前没有可用图像模型'; return }
  if (!sourceFile.value && !sourceUrl.value) { error.value = '请先选择底图'; return }
  const before = sourceFile.value ? (sourceObjectUrl.value || normalizedSource()) : normalizedSource()
  running.value = true
  error.value = ''
  try {
    const numberedNotes = annotations.value.map((item, index) => `${index + 1}. ${item.text.trim() || '按该位置调整画面'}`).join('\n')
    const shapeNote = shapes.value.length ? `图中还有 ${shapes.value.length} 个红色图形标出的修改区域，请一并遵循。` : ''
    const annotationNotes = annotations.value.length || shapes.value.length
      ? '\n\n请优先按图片中红色标注修改：\n' + [numberedNotes, shapeNote].filter(Boolean).join('\n')
      : ''
    const finalPrompt = text + annotationNotes
    let result
    let sendFile = sourceFile.value
    if (annotations.value.length || shapes.value.length) sendFile = await annotatedFile()
    if (sendFile) {
      const form = new FormData()
      form.append('prompt', finalPrompt)
      form.append('model', model.value)
      form.append('n', '1')
      form.append('quality', quality.value)
      form.append('response_format', 'url')
      form.append('images', sendFile, sendFile.name)
      result = await workshopApi.edit(form)
    } else {
      result = await workshopApi.editByUrl({ prompt: finalPrompt, model: model.value, n: 1, size: null, quality: quality.value, image_url: normalizedSource() })
    }
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    const version: EditVersion = { id: uid(), before, after: images[0], prompt: text, model: model.value, at: Date.now() }
    versions.value = [version, ...versions.value].slice(0, MAX_STORED_EDIT_VERSIONS)
    activeId.value = version.id
    annotations.value = []
    shapes.value = []
    draftShape.value = null
    annotationMode.value = false
    initMarkHistory()
    toastSuccess('已生成新版本')
  } catch (err) {
    error.value = errorMessage(err, '改图失败，请稍后重试')
  } finally {
    running.value = false
  }
}

function saveLatest(): void {
  const version = latest.value
  if (!version || !version.after) return
  const result = addGenBoxLibrary({ url: version.after, prompt: version.prompt, model: version.model, source: 'edit' })
  toastSuccess(result === 'added' ? '已存入 GenBox 媒体库' : '这张图已在媒体库中')
}

function restoreVersions(): void {
  const stored = readStoredHistoryArray(GENBOX_EDIT_VERSIONS_KEY, auth.user?.id)
  const restored: EditVersion[] = []
  const seen = new Set<string>()
  for (const entry of stored) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const row = entry as Record<string, unknown>
    if (typeof row.id !== 'string' || !row.id || seen.has(row.id)) continue
    const before = persistableImageUrl(row.before)
    const after = persistableImageUrl(row.after)
    if (!before && !after) continue
    seen.add(row.id)
    const at = Number(row.at)
    restored.push({
      id: row.id,
      before,
      after,
      prompt: typeof row.prompt === 'string' ? row.prompt : '',
      model: typeof row.model === 'string' ? row.model : '',
      at: Number.isFinite(at) ? at : 0,
    })
    if (restored.length >= MAX_STORED_EDIT_VERSIONS) break
  }
  versions.value = restored
  const storedActive = readCreativeItem(GENBOX_EDIT_ACTIVE_KEY, auth.user?.id) || ''
  activeId.value = restored.some((version) => version.id === storedActive) ? storedActive : (restored[0]?.id || '')
}

function persistVersions(): void {
  const payload = versions.value.slice(0, MAX_STORED_EDIT_VERSIONS).map((version) => ({
    id: version.id,
    before: persistableImageUrl(version.before),
    after: persistableImageUrl(version.after),
    prompt: version.prompt,
    model: version.model,
    at: version.at,
  }))
  writeStoredHistoryArray(GENBOX_EDIT_VERSIONS_KEY, payload, auth.user?.id)
  writeCreativeItem(GENBOX_EDIT_ACTIVE_KEY, activeId.value || '', auth.user?.id)
}

function clearVersions(): void {
  if (running.value || !versions.value.length) return
  if (!window.confirm('清空全部改图历史吗？仅清除本机当前账号的改图记录，不影响媒体库。')) return
  versions.value = []
  activeId.value = ''
  persistVersions()
  toastSuccess('已清空改图历史')
}

async function enhancePrompt(): Promise<void> {
  const text = prompt.value.trim()
  if (!text || assistBusy.value) return
  if (!chatModelAvailable.value) {
    error.value = chatModelsEmptyMessage.value || '当前没有可用文本模型'
    return
  }
  if (text.length > 4000) { error.value = '修改要求超过 4000 字符，请缩短后再让助手优化'; return }
  assistBusy.value = true
  error.value = ''
  try {
    const result = await workshopApi.assistant({ message: `请把这段图片修改要求改写得更清楚、更适合图像编辑模型；保留原意和要保留/要修改的部分：\n${text}`, model: chatModel.value, history: [] })
    if (result.prompt) { prompt.value = result.prompt.slice(0, 50000); toastSuccess('已优化修改要求') }
    else error.value = result.reply || '助手这次没有返回可用修改要求'
  } catch (err) { error.value = errorMessage(err, '修改要求优化失败，请稍后重试') }
  finally { assistBusy.value = false }
}

restoreVersions()
watch([versions, activeId], persistVersions, { deep: true, immediate: true })
watch([annotations, shapes], scheduleMarkHistory, { deep: true })
onMounted(() => {
  initMarkHistory()
  const from = String(route.query.from || '').trim()
  if (from) {
    useAsSource(from)
    sourceName.value = '来自 GenBox 媒体库'
  }
})
onBeforeUnmount(() => {
  if (markTimer !== null) { window.clearTimeout(markTimer); markTimer = null }
  for (const url of createdObjectUrls) URL.revokeObjectURL(url)
  createdObjectUrls.clear()
})
</script>

<style scoped>
.up-genboxedit__grid { display: grid; grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: 14px; align-items: start; }
.up-genboxedit__form, .up-genboxedit__versions { padding: 17px; display: flex; flex-direction: column; gap: 9px; }
.up-genboxedit__drop { min-height: 200px; border-radius: 10px; border: 1px dashed hsl(var(--border)); background: hsl(var(--muted) / .35); display: flex; align-items: center; justify-content: center; overflow: hidden; }
.up-genboxedit__stage { position: relative; display: inline-block; max-width: 100%; line-height: 0; }
.up-genboxedit__drop.is-annotating .up-genboxedit__stage { cursor: crosshair; }
.up-genboxedit__stage.is-drawing { touch-action: none; }
.up-genboxedit__shapes { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; }
.up-genboxedit__shapes :where(rect, ellipse, line, polyline) { fill: none; stroke: #e11d48; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
.up-genboxedit__tools { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.up-genboxedit__pins { position: absolute; inset: 0; pointer-events: none; }
.up-genboxedit__pins span { position: absolute; transform: translate(-50%, -50%); display: inline-flex; align-items: center; justify-content: center; width: 25px; height: 25px; border-radius: 50%; background: #e11d48; color: white; border: 2px solid white; font-size: 12px; font-weight: 700; line-height: 1; box-shadow: 0 1px 5px rgb(0 0 0 / .35); }
.up-genboxedit__drop img { max-width: 100%; max-height: 330px; display: block; object-fit: contain; }
.up-genboxedit__placeholder { display: flex; flex-direction: column; align-items: center; gap: 6px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genboxedit__pickrow { display: flex; align-items: center; gap: 8px; }
.up-genboxedit__file { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
.up-genboxedit__pick { cursor: pointer; }
.up-genboxedit__annotationlist { display: flex; flex-direction: column; gap: 5px; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 8px; }
.up-genboxedit__annotationrow { display: flex; align-items: center; gap: 6px; }
.up-genboxedit__annotationrow .up-input { min-width: 0; flex: 1; }
.up-genboxedit__pin { flex: none; width: 21px; height: 21px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; background: #e11d48; color: #fff; font-size: 11px; font-weight: 700; }
.up-genboxedit__controls { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxedit__prompthead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxedit__controls label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.up-genboxedit__empty { display: flex; flex-direction: column; gap: 6px; align-items: center; text-align: center; color: hsl(var(--muted-foreground)); padding: 32px 12px; font-size: 12px; }
.up-genboxedit__empty strong { color: hsl(var(--foreground)); }
.up-genboxedit__compare { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxedit__compare figure { margin: 0; display: flex; flex-direction: column; gap: 4px; }
.up-genboxedit__compare img { width: 100%; max-height: 390px; object-fit: contain; border-radius: 8px; background: hsl(var(--muted)); }
.up-genboxedit__imgmissing { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 220px; padding: 14px; border-radius: 8px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 12px; text-align: center; }
.up-genboxedit__compare figcaption { text-align: center; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__lastprompt { margin: 0; font-size: 12px; line-height: 1.55; color: hsl(var(--muted-foreground)); white-space: pre-wrap; overflow-wrap: anywhere; }
.up-genboxedit__versionactions { display: flex; gap: 6px; flex-wrap: wrap; }
.up-genboxedit__history summary { cursor: pointer; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__historylist { display: flex; gap: 5px; overflow: auto; padding-top: 6px; }
.up-genboxedit__historyitem { flex: none; border: 2px solid transparent; border-radius: 7px; background: transparent; padding: 0; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 2px; }
.up-genboxedit__historyitem.is-active { border-color: hsl(var(--primary)); }
.up-genboxedit__historyitem img { width: 55px; height: 55px; object-fit: cover; border-radius: 5px; }
.up-genboxedit__historymissing { display: inline-flex; align-items: center; justify-content: center; width: 55px; height: 55px; border-radius: 5px; background: hsl(var(--muted)); font-size: 10px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__historyitem span { font-size: 10px; color: hsl(var(--muted-foreground)); }
@media (max-width: 1000px) { .up-genboxedit__grid { grid-template-columns: 1fr; } }
</style>
