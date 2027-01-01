<template>
  <AppDialog
    :open="true"
    title="AI 文本"
    eyebrow="CANVAS · AI TEXT"
    width="680px"
    :closable="!busy"
    @close="requestClose"
  >
    <div class="up-canvastext">
      <div class="up-canvastext__source">
        <div class="up-canvastext__sourcehead">
          <strong class="up-canvastext__title">{{ title || '文本节点' }}</strong>
          <span class="up-canvastext__meta">{{ contentLength }} 字</span>
        </div>
        <p v-if="hasContent" class="up-canvastext__excerpt">{{ excerpt }}</p>
        <p v-else class="up-canvastext__excerpt is-empty">当前节点还没有正文，可直接用「生成」创作。</p>
      </div>

      <div class="up-canvastext__modes" role="group" aria-label="AI 文本模式">
        <button
          type="button"
          :class="{ 'is-active': mode === 'generate' }"
          :aria-pressed="mode === 'generate'"
          :disabled="busy"
          @click="setMode('generate')"
        >生成</button>
        <button
          type="button"
          :class="{ 'is-active': mode === 'rewrite' }"
          :aria-pressed="mode === 'rewrite'"
          :disabled="busy"
          @click="setMode('rewrite')"
        >改写</button>
      </div>
      <p class="up-canvastext__hint">
        {{ mode === 'rewrite'
          ? '「改写」会把当前节点正文发给文本模型，按你的要求润色、扩写或调整表达。'
          : '「生成」只按你的指令创作新正文，不会把当前正文发给模型。' }}
      </p>

      <label class="up-canvastext__field" for="canvas-text-model">
        <span>文本模型</span>
        <select
          id="canvas-text-model"
          v-model="model"
          :disabled="busy || modelsLoading || !models.length"
        >
          <option v-for="item in models" :key="item.model" :value="item.model">
            {{ item.display_name || item.model }}{{ priceText(item) ? ` · ${priceText(item)}` : '' }}
          </option>
        </select>
      </label>
      <p v-if="modelsLoading" class="up-canvastext__hint" role="status">正在读取文本模型…</p>
      <p v-else-if="modelsError" class="up-canvastext__error" role="alert">
        {{ modelsError }}
        <button type="button" class="up-btn up-btn--sm" @click="reloadModels">重新加载模型</button>
      </p>
      <p v-else-if="!models.length" class="up-canvastext__error" role="alert">{{ modelsEmptyMessage }}</p>

      <label class="up-canvastext__field" for="canvas-text-instruction">
        <span>{{ mode === 'rewrite' ? '改写要求' : '创作指令' }}</span>
        <textarea
          id="canvas-text-instruction"
          v-model="instruction"
          class="up-canvastext__textarea"
          rows="3"
          :maxlength="CANVAS_TEXT_INSTRUCTION_MAX"
          :disabled="busy"
          :placeholder="instructionPlaceholder"
          aria-describedby="canvas-text-instruction-hint"
        />
      </label>
      <p id="canvas-text-instruction-hint" class="up-canvastext__hint">
        指令可随时修改（最多 {{ CANVAS_TEXT_INSTRUCTION_MAX }} 字）。改写要求会与正文合并做内容审核。
        <span v-if="mode === 'rewrite' && !hasContent" class="up-canvastext__warn">当前节点没有正文，请先填写正文再改写。</span>
      </p>

      <p class="up-canvastext__price" role="note">
        <span>按所选文本模型的 token 用量计费；点「开始生成」前不会发起请求，失败不扣费。</span>
        <span v-if="priceHint">{{ priceHint }}</span>
      </p>

      <p v-if="error" class="up-canvastext__error" role="alert">
        {{ error }} 本次不会自动重试，也不会修改节点；可调整后再次点击「开始生成」。
      </p>

      <div v-if="result" class="up-canvastext__result">
        <label class="up-canvastext__field" for="canvas-text-result">
          <span>生成结果（可编辑）</span>
          <textarea
            id="canvas-text-result"
            v-model="result"
            class="up-canvastext__textarea"
            rows="8"
            :maxlength="CANVAS_TEXT_CONTENT_MAX"
            :disabled="busy"
          />
        </label>
        <p class="up-canvastext__hint">
          只有点击下方「替换节点正文」或「追加到结尾」才会修改当前节点；两种操作都只记一次撤销快照。
        </p>
      </div>
    </div>

    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">取消</button>
      <button type="button" class="up-btn" :disabled="!canApply" @click="apply('append')">追加到结尾</button>
      <button type="button" class="up-btn" :disabled="!canApply" @click="apply('replace')">替换节点正文</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="!canGenerate" :aria-busy="busy" @click="generate">
        {{ busy ? '生成中…' : '开始生成' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { errorMessage, workshopApi } from '../../api'
import { useCreativeCatalog } from '../../composables/useCreativeCatalog'
import { priceIsFree, priceText, priceUnitShort } from '../../format'
import AppDialog from '../AppDialog.vue'
import { captureDialogFocusReturn } from '../../canvas/dialogFocusReturn'
import {
  CANVAS_TEXT_CONTENT_MAX,
  CANVAS_TEXT_INSTRUCTION_MAX,
  canvasTextExcerpt,
  canvasTextInstructionDefault,
  normalizeCanvasText,
} from '../../canvas/textNode'
import type { CanvasTextApplyAction, CanvasTextMode, CanvasTextResult } from '../../canvas/textNode'

const props = defineProps<{
  title?: string
  content: string
}>()

const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: CanvasTextResult): void
}>()

// QA256 P2-1: Focus restoration for the v-if + open=true wrapper (see
// canvas/dialogFocusReturn.ts). Captured before AppDialog focuses its panel.
const focusReturn = captureDialogFocusReturn()

const mode = ref<CanvasTextMode>('generate')
const instruction = ref(canvasTextInstructionDefault('generate'))
const model = ref('')
const busy = ref(false)
const error = ref('')
const result = ref('')

const {
  items: models,
  loading: modelsLoading,
  error: modelsError,
  loaded: modelsLoaded,
  emptyMessage: modelsEmptyMessage,
  reload: reloadModels,
} = useCreativeCatalog('chat.complete', model)

let disposed = false
let submitRun = 0

const hasContent = computed(() => String(props.content ?? '').trim().length > 0)
const contentLength = computed(() => String(props.content ?? '').length)
const excerpt = computed(() => canvasTextExcerpt(props.content))
const selectedModel = computed(() => models.value.find((item) => item.model === model.value) || null)
const instructionPlaceholder = computed(() => mode.value === 'rewrite'
  ? '例如：改得更简洁，保留原意'
  : '例如：写一段关于海边日落的描写')

const priceHint = computed(() => {
  const item = selectedModel.value
  if (!item) return ''
  if (priceIsFree(item)) return '当前文本模型免费，本次不产生模型费用。'
  if (item.unit === 'token') {
    return `该模型按 token 用量计费（${priceText(item)}），生成前无法精确预估，实际以调用账单为准。`
  }
  return `按 ${priceUnitShort(item.unit)} 计费（${priceText(item)}），实际以调用账单为准。`
})

const canGenerate = computed(() => !busy.value
  && modelsLoaded.value
  && !modelsLoading.value
  && !modelsError.value
  && !!selectedModel.value
  && instruction.value.trim().length > 0
  && (mode.value !== 'rewrite' || hasContent.value))

const canApply = computed(() => !busy.value && normalizeCanvasText(result.value).length > 0)

function setMode(next: CanvasTextMode): void {
  if (busy.value || mode.value === next) return
  const previousDefault = canvasTextInstructionDefault(mode.value)
  mode.value = next
  if (!instruction.value.trim() || instruction.value.trim() === previousDefault) {
    instruction.value = canvasTextInstructionDefault(next)
  }
  error.value = ''
}

function requestClose(): void {
  if (!busy.value) emit('close')
}

async function generate(): Promise<void> {
  if (busy.value || disposed) return
  error.value = ''
  const requestMode = mode.value
  const text = instruction.value.trim()
  if (!text) {
    error.value = '请输入 AI 文本指令'
    return
  }
  if (requestMode === 'rewrite' && !hasContent.value) {
    error.value = '当前节点没有可改写的正文'
    return
  }
  const item = selectedModel.value
  if (!item || item.callable === false) {
    error.value = '请选择可用的文本模型'
    return
  }
  const run = ++submitRun
  busy.value = true
  result.value = ''
  try {
    // The only paid step: one explicit click = one non-streaming chat.complete call.
    const response = await workshopApi.text({
      model: item.model,
      mode: requestMode,
      instruction: text,
      ...(requestMode === 'rewrite' ? { content: String(props.content ?? '') } : {}),
    })
    if (disposed || run !== submitRun) return
    const next = normalizeCanvasText(response?.text || '')
    if (!next) {
      error.value = '模型没有返回可用的文本，请重试或换一个模型'
      return
    }
    result.value = next
  } catch (err) {
    if (disposed || run !== submitRun) return
    error.value = errorMessage(err, 'AI 文本生成失败，请稍后重试')
  } finally {
    if (run === submitRun) busy.value = false
  }
}

function apply(action: CanvasTextApplyAction): void {
  if (busy.value || disposed) return
  const text = normalizeCanvasText(result.value)
  if (!text) return
  emit('apply', { text, action })
}

onBeforeUnmount(() => {
  disposed = true
  submitRun += 1
  focusReturn.restore()
})
</script>

<style scoped>
.up-canvastext { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.up-canvastext__source { display: flex; flex-direction: column; gap: 4px; min-width: 0; padding: 10px 12px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .25); }
.up-canvastext__sourcehead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; min-width: 0; }
.up-canvastext__title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.up-canvastext__meta { flex: none; color: hsl(var(--muted-foreground)); font-size: 11px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.up-canvastext__excerpt { margin: 0; max-height: 78px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; }
.up-canvastext__excerpt.is-empty { font-style: italic; }
.up-canvastext__modes { display: inline-flex; align-self: flex-start; padding: 2px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--muted) / .35); }
.up-canvastext__modes button { min-height: 30px; padding: 0 16px; border: 0; border-radius: 5px; background: transparent; color: hsl(var(--muted-foreground)); font: inherit; font-size: 12px; cursor: pointer; }
.up-canvastext__modes button.is-active { background: hsl(var(--card)); color: hsl(var(--foreground)); box-shadow: 0 1px 4px hsl(var(--foreground) / .08); }
.up-canvastext__modes button:disabled { opacity: .55; cursor: default; }
.up-canvastext__modes button:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-canvastext__field { display: flex; flex-direction: column; gap: 4px; min-width: 0; margin: 0; }
.up-canvastext__field > span { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-canvastext__field select { width: 100%; min-width: 0; min-height: 34px; padding: 0 7px; box-sizing: border-box; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; }
.up-canvastext__field select:disabled { opacity: .55; }
.up-canvastext__textarea { width: 100%; min-width: 0; box-sizing: border-box; padding: 8px 9px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; line-height: 1.6; resize: vertical; }
.up-canvastext__textarea:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 1px; }
.up-canvastext__textarea:disabled { opacity: .6; }
.up-canvastext__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-canvastext__warn { color: hsl(var(--destructive)); }
.up-canvastext__price { display: flex; flex-direction: column; gap: 2px; margin: 0; color: hsl(var(--foreground)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-canvastext__error { margin: 0; padding: 7px 9px; border-radius: 6px; background: hsl(var(--destructive) / .08); color: hsl(var(--destructive)); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
.up-canvastext__error .up-btn { min-height: 26px; margin-left: 4px; }
.up-canvastext__result { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
@media (max-width: 760px) {
  .up-canvastext { gap: 8px; }
  .up-canvastext__modes button { min-height: 36px; padding: 0 20px; }
  .up-canvastext__field select { min-height: 38px; }
  .up-canvastext__excerpt { max-height: 64px; }
}
</style>
