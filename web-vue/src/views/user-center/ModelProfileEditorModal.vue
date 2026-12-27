<template>
  <UserCenterFormModal
    :open="open"
    :title="model ? `模型资料 · ${model}` : '模型资料'"
    subtitle="这些资料用于用户端模型广场展示与详情；修改不会改变模型价格或可调用权限。"
    :busy="saving || loading"
    busy-text="保存中…"
    confirm-text="保存模型资料"
    @close="close"
    @save="save"
  >
    <div v-if="loading" class="py-6 text-center text-xs text-muted-foreground">正在加载模型资料…</div>
    <div v-else class="flex flex-col gap-3">
      <CalloutBox v-if="error" tone="error" size="sm">{{ error }}</CalloutBox>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="显示名称" hint="用户端模型广场上显示的名称；留空使用模型 ID。">
          <Input v-model="form.display_name" block placeholder="例如 GPT Image 2" />
        </FormField>
        <FormField label="模型供应商" hint="在「模型供应商」中管理图标与资料；供应商下没有模型时不会出现在用户端模型广场。">
          <div class="flex items-center gap-2">
            <ProviderIcon :icon="selectedVendorIcon" :name="form.vendor || '站点模型'" :size="32" />
            <select v-model="form.vendor" class="h-10 min-w-0 flex-1 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
              <option value="">站点模型</option>
              <option v-for="vendor in vendors" :key="vendor.id" :value="vendor.name">{{ vendor.name }}</option>
              <option v-if="form.vendor && !vendors.some((vendor) => vendor.name === form.vendor)" :value="form.vendor">{{ form.vendor }}（未登记供应商）</option>
            </select>
          </div>
        </FormField>
      </div>
      <div class="grid gap-3 sm:grid-cols-3">
        <FormField label="模型类型">
          <select v-model="form.kind" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
            <option value="chat">对话 chat</option>
            <option value="image">图像 image</option>
            <option value="video">视频 video</option>
            <option value="embedding">嵌入 embedding</option>
            <option value="audio">音频 audio</option>
            <option value="other">其他 other</option>
          </select>
        </FormField>
        <FormField label="上下文 / 参考图">
          <Input v-model="form.context_length" block placeholder="例如 272K" />
        </FormField>
        <FormField label="排序值" hint="数值越小越靠前；0 为默认。">
          <Input v-model="form.sort_order" type="number" block root-class="font-mono" />
        </FormField>
      </div>
      <FormField label="简介">
        <textarea v-model="form.description" rows="3" class="ui-textarea-sm" placeholder="模型说明、适用场景等" maxlength="10000"></textarea>
      </FormField>
      <section class="rounded-xl border border-border bg-muted/20 p-3">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div class="min-w-0">
            <h3 class="text-sm font-semibold text-foreground">模型能力</h3>
            <p class="mt-1 text-[11px] leading-5 text-muted-foreground">
              未保存过能力配置的模型使用默认：尺寸「自动」+ 3 个预设、最多 4 张、支持蒙版、不支持流式、输出 png。
              能力用于约束用户端可选尺寸与张数等选项；不修改能力时保存资料不会覆盖已有能力。
            </p>
          </div>
          <div class="flex shrink-0 flex-wrap items-center gap-2">
            <span v-if="capabilitiesTouched" class="text-[11px] text-muted-foreground" role="status">能力待保存</span>
            <Button
              size="xs"
              variant="outline"
              :disabled="loading || saving"
              title="仅填充默认能力到表单；点击底部「保存模型资料」后才会写入"
              @click="restoreDefaultCapabilities"
            >
              恢复默认能力
            </Button>
          </div>
        </div>

        <div class="mt-3 grid gap-3 sm:grid-cols-2">
          <div class="min-w-0">
            <FormField
              label="尺寸选项"
              hint="每行一项：value|label 或 value=label；value 留空代表「自动」（例如 |自动），label 省略时取 value。最多 12 项。"
            >
              <textarea
                v-model="form.sizeOptionsText"
                rows="5"
                class="ui-textarea-sm font-mono text-[11px]"
                spellcheck="false"
                placeholder="|自动&#10;1024x1024|1024 × 1024&#10;1024x1536|1024 × 1536&#10;1536x1024|1536 × 1024"
                aria-label="尺寸选项，每行一项 value|label"
              ></textarea>
              <p v-if="sizeOptionsPreview.error" class="mt-1 text-[11px] text-[hsl(var(--destructive))]" role="alert">
                {{ sizeOptionsPreview.error }}
              </p>
              <div v-else class="mt-1 flex flex-wrap items-center gap-1">
                <span class="text-[11px] text-muted-foreground">解析为 {{ sizeOptionsPreview.options.length }} 项：</span>
                <span
                  v-for="(option, index) in sizeOptionsPreview.options"
                  :key="index"
                  class="rounded-md border border-border bg-card px-1.5 py-0.5 text-[10px] text-muted-foreground"
                  :title="`value：${option.value || '（空）'}`"
                >{{ option.label }}<template v-if="!option.value">（value 为空=自动）</template></span>
              </div>
            </FormField>
          </div>

          <div class="flex min-w-0 flex-col gap-2">
            <FormField label="最大张数" hint="1–8 的整数，默认 4。">
              <Input v-model="form.maxN" type="number" min="1" max="8" step="1" block root-class="font-mono" aria-label="最大张数" />
            </FormField>
            <FormField label="输出格式" hint="逗号分隔，例如 png, webp；最多 8 项，每项最多 32 个字符。">
              <Input v-model="form.outputFormatsText" block root-class="font-mono" placeholder="png, webp" aria-label="输出格式（逗号分隔）" />
            </FormField>
            <FormField label="其他能力" hint="控制用户端是否可上传/绘制蒙版，以及是否允许流式返回。">
              <div class="flex min-h-10 flex-wrap items-center gap-x-4 gap-y-2">
                <Checkbox :model-value="form.supportsMask" @update:model-value="form.supportsMask = $event">支持蒙版</Checkbox>
                <Checkbox :model-value="form.supportsStream" @update:model-value="form.supportsStream = $event">支持流式</Checkbox>
              </div>
            </FormField>
          </div>
        </div>
      </section>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="标签" hint="用逗号或换行分隔，例如：对话, 推理, 工具调用">
          <Input v-model="form.tagsText" block placeholder="对话, 推理" />
        </FormField>
        <FormField label="端点类型" hint="用逗号分隔，例如 openai-chat, openai-image">
          <Input v-model="form.endpointTypesText" block placeholder="openai-chat" root-class="font-mono" />
        </FormField>
      </div>
      <FormField label="请求示例端点" hint="例如 /v1/chat/completions 或 /v1/images/generations；仅用于详情展示。">
        <Input v-model="form.request_example_endpoint" block root-class="font-mono" placeholder="/v1/images/generations" />
      </FormField>
      <FormField label="请求参数" hint="用户端模型详情「请求参数」区域显示；每行一个参数，例如：- prompt：绘图提示词（必填）。">
        <textarea v-model="form.request_parameters" rows="5" class="ui-textarea-sm" placeholder="- model：模型名称（必填）&#10;- prompt：绘图提示词（必填）"></textarea>
      </FormField>
      <FormField label="模型请求示例" hint="可填写 cURL / Python 代码；将显示在用户端模型详情的「API 请求示例」中。">
        <textarea v-model="form.request_example" rows="8" class="ui-textarea-sm font-mono text-[11px]" placeholder="curl https://free.317ak.cc/v1/... &#10;  -H 'Authorization: Bearer sk-...' &#10;  -d '{...}'"></textarea>
      </FormField>
      <CalloutBox tone="info" size="sm">
        模型名称是调用时使用的 model 值，不能在这里修改。模型的上架/下架使用模型价格列表中的上架开关。
      </CalloutBox>
    </div>
  </UserCenterFormModal>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type {
  AdminModelProfile,
  AdminModelProfilePayload,
  AdminModelVendor,
  ModelCapabilities,
  ModelSizeOption,
} from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import ProviderIcon from '@/user/components/ProviderIcon.vue'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

const props = defineProps<{
  open: boolean
  model: string
}>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'saved', detail: AdminModelProfile): void
}>()
const toast = useToast()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const loaded = ref(false)
const vendors = ref<AdminModelVendor[]>([])
const form = reactive({
  display_name: '', vendor: '', description: '', kind: 'chat', context_length: '',
  tagsText: '', endpointTypesText: '', request_example_endpoint: '', request_example: '',
  request_parameters: '',
  sort_order: '0',
  sizeOptionsText: '', maxN: '4', supportsMask: true, supportsStream: false, outputFormatsText: 'png',
})
const selectedVendorIcon = computed(() => vendors.value.find((vendor) => vendor.name === form.vendor)?.icon || '')

const DEFAULT_CAPABILITIES: ModelCapabilities = {
  size_options: [
    { value: '', label: '自动' },
    { value: '1024x1024', label: '1024 × 1024' },
    { value: '1024x1536', label: '1024 × 1536' },
    { value: '1536x1024', label: '1536 × 1024' },
  ],
  max_n: 4,
  supports_mask: true,
  supports_stream: false,
  output_formats: ['png'],
}

function defaultCapabilities(): ModelCapabilities {
  return {
    size_options: DEFAULT_CAPABILITIES.size_options.map((option) => ({ ...option })),
    max_n: DEFAULT_CAPABILITIES.max_n,
    supports_mask: DEFAULT_CAPABILITIES.supports_mask,
    supports_stream: DEFAULT_CAPABILITIES.supports_stream,
    output_formats: [...DEFAULT_CAPABILITIES.output_formats],
  }
}

function resolveCapabilities(raw?: AdminModelProfile['capabilities']): ModelCapabilities {
  const fallback = defaultCapabilities()
  if (!raw) return fallback
  return {
    size_options: Array.isArray(raw.size_options)
      ? raw.size_options.map((option) => ({ value: String(option?.value ?? ''), label: String(option?.label ?? '') }))
      : fallback.size_options,
    max_n: Number.isFinite(Number(raw.max_n)) ? Number(raw.max_n) : fallback.max_n,
    supports_mask: typeof raw.supports_mask === 'boolean' ? raw.supports_mask : fallback.supports_mask,
    supports_stream: typeof raw.supports_stream === 'boolean' ? raw.supports_stream : fallback.supports_stream,
    output_formats: Array.isArray(raw.output_formats) ? raw.output_formats.map((format) => String(format)) : fallback.output_formats,
  }
}

interface SizeOptionsParseResult {
  options: ModelSizeOption[]
  error: string
}

function parseSizeOptions(text: string): SizeOptionsParseResult {
  const lines = String(text ?? '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  if (lines.length > 12) return { options: [], error: '尺寸选项最多 12 项' }
  const options: ModelSizeOption[] = []
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index]
    const separator = /[|｜=＝]/.exec(line)
    let value = ''
    let label = ''
    if (separator) {
      value = line.slice(0, separator.index).trim()
      label = line.slice(separator.index + 1).trim()
    } else if (line === '自动' || line.toLowerCase() === 'auto') {
      label = line
    } else {
      return { options: [], error: `尺寸选项第 ${index + 1} 行缺少分隔符，请用 value|label 或 value=label` }
    }
    if (!label) label = value || '自动'
    if (value.length > 60) return { options: [], error: `尺寸选项第 ${index + 1} 行的 value 超过 60 个字符` }
    if (label.length > 60) return { options: [], error: `尺寸选项第 ${index + 1} 行的 label 超过 60 个字符` }
    options.push({ value, label })
  }
  return { options, error: '' }
}

function parseMaxN(text: string): { value: number; error: string } {
  const raw = String(text ?? '').trim()
  if (!/^\d+$/.test(raw)) return { value: 0, error: '最大张数必须是 1–8 的整数' }
  const value = Number(raw)
  if (value < 1 || value > 8) return { value: 0, error: '最大张数必须在 1 到 8 之间' }
  return { value, error: '' }
}

function parseOutputFormats(text: string): { formats: string[]; error: string } {
  const formats = [...new Set(String(text ?? '').split(/[,，;；\n]+/).map((item) => item.trim()).filter(Boolean))]
  if (formats.length > 8) return { formats: [], error: '输出格式最多 8 项' }
  for (const format of formats) {
    if (format.length > 32) return { formats: [], error: '输出格式每项最多 32 个字符' }
  }
  return { formats, error: '' }
}

function capabilitiesFromForm(): { value: ModelCapabilities | null; error: string } {
  const size = parseSizeOptions(form.sizeOptionsText)
  if (size.error) return { value: null, error: size.error }
  const max = parseMaxN(form.maxN)
  if (max.error) return { value: null, error: max.error }
  const formats = parseOutputFormats(form.outputFormatsText)
  if (formats.error) return { value: null, error: formats.error }
  return {
    value: {
      size_options: size.options,
      max_n: max.value,
      supports_mask: form.supportsMask,
      supports_stream: form.supportsStream,
      output_formats: formats.formats,
    },
    error: '',
  }
}

let fillingCapabilities = false
const capabilitiesTouched = ref(false)
const sizeOptionsPreview = computed(() => parseSizeOptions(form.sizeOptionsText))
watch(
  () => [form.sizeOptionsText, form.maxN, form.supportsMask, form.supportsStream, form.outputFormatsText],
  () => {
    if (!fillingCapabilities) capabilitiesTouched.value = true
  },
  { flush: 'sync' },
)

function fillCapabilities(raw?: AdminModelProfile['capabilities']): void {
  const capabilities = resolveCapabilities(raw)
  fillingCapabilities = true
  form.sizeOptionsText = capabilities.size_options.map((option) => `${option.value}|${option.label}`).join('\n')
  form.maxN = String(capabilities.max_n)
  form.supportsMask = capabilities.supports_mask
  form.supportsStream = capabilities.supports_stream
  form.outputFormatsText = capabilities.output_formats.join(', ')
  fillingCapabilities = false
  capabilitiesTouched.value = false
}

function restoreDefaultCapabilities(): void {
  if (loading.value || saving.value) return
  fillCapabilities(defaultCapabilities())
  capabilitiesTouched.value = true
  error.value = ''
}

function fill(detail: AdminModelProfile): void {
  form.display_name = detail.display_name || ''
  form.vendor = detail.vendor || ''
  form.description = detail.description || ''
  form.kind = detail.kind || 'chat'
  form.context_length = detail.context_length || ''
  form.tagsText = (detail.tags || []).join(', ')
  form.endpointTypesText = (detail.endpoint_types || []).join(', ')
  form.request_example_endpoint = detail.request_example_endpoint || ''
  form.request_example = detail.request_example || ''
  form.request_parameters = detail.request_parameters || ''
  form.sort_order = String(detail.sort_order ?? 0)
  fillCapabilities(detail.capabilities)
}

function list(value: string): string[] {
  return [...new Set(value.split(/[,\n，;；]+/).map((item) => item.trim()).filter(Boolean))]
}

async function load(): Promise<void> {
  if (!props.open || !props.model) return
  loading.value = true
  error.value = ''
  loaded.value = false
  try {
    const [detail, vendorList] = await Promise.all([
      userCenterAdminApi.getModelProfile(props.model),
      userCenterAdminApi.listModelVendors().catch(() => []),
    ])
    vendors.value = vendorList
    fill(detail)
    loaded.value = true
  } catch (err) {
    error.value = errorMessage(err, '模型资料加载失败')
  } finally {
    loading.value = false
  }
}

function close(): void {
  if (saving.value) return
  error.value = ''
  emit('close')
}

async function save(): Promise<void> {
  if (saving.value || loading.value) return
  saving.value = true
  error.value = ''
  try {
    const sort = Number(form.sort_order)
    if (!Number.isInteger(sort)) {
      error.value = '排序值必须是整数'
      return
    }
    const payload: Partial<AdminModelProfilePayload> = {
      display_name: form.display_name.trim(),
      vendor: form.vendor.trim(),
      description: form.description.trim(),
      tags: list(form.tagsText),
      endpoint_types: list(form.endpointTypesText),
      context_length: form.context_length.trim(),
      kind: form.kind,
      request_example: form.request_example,
      request_example_endpoint: form.request_example_endpoint.trim(),
      request_parameters: form.request_parameters,
      sort_order: sort,
    }
    if (capabilitiesTouched.value) {
      const capabilities = capabilitiesFromForm()
      if (!capabilities.value) {
        error.value = capabilities.error
        return
      }
      payload.capabilities = capabilities.value
    }
    const detail = await userCenterAdminApi.saveModelProfile(props.model, payload)
    fill(detail)
    toast.success('模型资料已保存')
    emit('saved', detail)
  } catch (err) {
    error.value = errorMessage(err, '模型资料保存失败')
  } finally {
    saving.value = false
  }
}

watch(() => [props.open, props.model], () => { void load() }, { immediate: true })
</script>
