<template>
  <UserCenterFormModal
    :open="open"
    :title="channel ? `编辑渠道 · ${channel.name}` : '添加渠道'"
    subtitle="添加文本 / 绘画 / 视频模型的上游渠道，配置协议、地址、认证、模型绑定与调度参数。"
    :busy="saving || loading"
    busy-text="保存中…"
    confirm-text="保存渠道"
    @close="close"
    @save="save"
  >
    <div v-if="loading" class="py-6 text-center text-xs text-muted-foreground">正在加载渠道…</div>
    <div v-else class="flex flex-col gap-3">
      <CalloutBox v-if="error" tone="error" size="sm">{{ error }}</CalloutBox>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="渠道名称" required>
          <Input v-model="form.name" block placeholder="例如：OpenAI-主渠道" maxlength="120" />
        </FormField>
        <FormField label="渠道协议" required hint="OpenAI 兼容 / Gemini / FLUX / Seedream 等；不同协议使用对应上游格式。">
          <select v-model="form.protocol" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
            <option v-for="option in PROTOCOLS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </FormField>
      </div>
      <FormField label="支持的模型能力" hint="文本 / 绘画 / 图片编辑 / 视频按需勾选；这里标识渠道能力，具体模型仍在下方绑定。">
        <div class="flex flex-wrap gap-5">
          <Checkbox v-model="form.text">文本</Checkbox>
          <Checkbox v-model="form.image">绘画</Checkbox>
          <Checkbox v-model="form.image_edit">图片编辑</Checkbox>
          <Checkbox v-model="form.video">视频</Checkbox>
        </div>
      </FormField>
      <FormField label="渠道分组" required hint="可以使用该渠道的用户分组（至少一个）；来自用户管理里已有的分组，用于控制哪些分组的用户能调用此渠道的模型。">
        <div class="flex flex-wrap gap-x-4 gap-y-2">
          <label v-for="group in groupChoices" :key="group.code" class="inline-flex cursor-pointer items-center gap-1.5 text-xs">
            <input type="checkbox" :checked="form.groups.includes(group.code)" @change="toggleGroup(group.code)" />
            <span>{{ group.name || group.code }}</span>
            <span class="font-mono text-[10px] text-muted-foreground">{{ group.code }}</span>
          </label>
          <span v-if="!groupChoices.length" class="text-xs text-muted-foreground">暂无用户分组，保存前请先在用户中心创建分组。</span>
        </div>
      </FormField>
      <FormField label="上游地址" hint="填写 API 基础地址，不要包含具体的 /chat/completions 或 /images/generations 路径。">
        <Input v-model="form.base_url" block root-class="font-mono" :placeholder="protocolBase" />
      </FormField>
      <FormField label="API Key" :hint="channel?.api_key_configured ? `当前已配置：${channel.api_key_preview || '已配置'}。留空表示不修改。` : '可留空，稍后再配置；保存后不会回显完整密钥。'">
        <Input v-model="form.api_key" block type="password" autocomplete="new-password" :placeholder="channel?.api_key_configured ? '留空保持当前密钥' : '输入上游 API Key'" />
      </FormField>
      <FormField label="模型绑定" hint="上游模型名列表，用逗号或换行分隔；同一模型可绑定多个渠道，按优先级和权重调度。">
        <div class="mb-2 flex flex-wrap items-center justify-between gap-2">
          <span class="text-[11px] text-muted-foreground">先获取上游模型列表，再勾选要填入的模型（不会自动全填）；已手填的保留。</span>
          <Button size="xs" variant="outline" type="button" :disabled="saving || fetchingModels" @click="fetchUpstreamModels">
            {{ fetchingModels ? '获取中…' : '从上游获取模型' }}
          </Button>
          <select v-model="fetchMode" class="h-8 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary" aria-label="获取模型方式" title="默认 NewAPI /api/pricing；可切换自动探测、OpenAI、Gemini">
            <option value="newapi">NewAPI /api/pricing</option>
            <option value="auto">自动探测</option>
            <option value="openai">OpenAI /v1/models</option>
            <option value="gemini">Gemini /v1beta/models</option>
          </select>
        </div>
        <textarea v-model="form.modelsText" rows="3" class="ui-textarea-sm font-mono text-[11px]" placeholder="gpt-6, gpt-image-2, sora-2"></textarea>
        <p v-if="modelsFetchNotice" class="mt-1 text-xs text-emerald-600">{{ modelsFetchNotice }}</p>
        <CalloutBox v-if="modelsFetchError" tone="error" size="sm" class="mt-2">{{ modelsFetchError }}</CalloutBox>
        <div v-if="fetchedModels.length" class="mt-2 rounded-lg border border-border bg-muted/30 p-2.5">
          <div class="flex flex-wrap items-center gap-2">
            <strong class="text-xs">上游模型 {{ fetchedModels.length }} 个</strong>
            <span class="text-[11px] text-muted-foreground">已选 {{ pickedModels.length }}，请勾选要填入的模型</span>
            <span class="flex-1"></span>
            <Button size="xs" variant="outline" type="button" :disabled="!visibleFetchedModels.length" @click="toggleVisiblePicked">{{ allVisiblePicked ? '取消全选筛选' : '全选当前筛选' }}</Button>
            <Button size="xs" variant="outline" type="button" :disabled="!pickedModels.length" @click="appendPickedModels">填入所选{{ pickedModels.length ? ` (${pickedModels.length})` : '' }}</Button>
            <Button size="xs" variant="outline" type="button" :disabled="!pickedModels.length" @click="replaceWithPickedModels">仅保留所选</Button>
            <Button size="xs" variant="outline" type="button" @click="closeModelPicker">关闭</Button>
          </div>
          <div class="mt-2 flex flex-wrap items-center gap-2">
            <input v-model="pickerQuery" class="ui-textarea-sm h-8 min-w-[12rem] flex-1 font-mono text-[11px]" placeholder="搜索要填入的模型名…" aria-label="搜索上游模型" />
            <select v-model="vendorFilter" class="h-8 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary" aria-label="按供应商筛选">
              <option value="">全部供应商 ({{ fetchedModels.length }})</option>
              <option v-for="vendor in vendorOptions" :key="vendor.name" :value="vendor.name">{{ vendor.name }} ({{ vendor.count }})</option>
            </select>
          </div>
          <div class="mt-1.5 max-h-64 overflow-auto">
            <p v-if="!visibleModelGroups.length" class="py-3 text-center text-[11px] text-muted-foreground">没有匹配的模型。</p>
            <section v-for="group in visibleModelGroups" :key="group.vendor" class="mb-2 last:mb-0">
              <div class="mb-1 flex items-center gap-2 text-[10px] font-semibold text-muted-foreground">
                <span>{{ group.vendor }}</span><span>{{ group.models.length }} 个模型</span>
              </div>
              <div class="grid grid-cols-1 gap-1 sm:grid-cols-2">
                <label v-for="model in group.models" :key="model" class="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-[11px] hover:bg-background">
                  <input type="checkbox" :checked="pickedModels.includes(model)" @change="togglePickedModel(model)" />
                  <span class="min-w-0 flex-1 break-all font-mono">{{ model }}</span>
                  <span v-if="existingModels.includes(model)" class="text-[10px] text-emerald-600">已绑定</span>
                </label>
              </div>
            </section>
          </div>
        </div>
      </FormField>
      <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <FormField label="默认优先级" hint="数字越小越优先">
          <Input v-model="form.priority" type="number" min="0" block root-class="font-mono" />
        </FormField>
        <FormField label="默认权重" hint="同优先级时按权重分配">
          <Input v-model="form.weight" type="number" min="1" block root-class="font-mono" />
        </FormField>
        <FormField label="并发上限" hint="0 = 不限制">
          <Input v-model="form.concurrency_limit" type="number" min="0" block root-class="font-mono" />
        </FormField>
        <FormField label="超时（秒）">
          <Input v-model="form.timeout_seconds" type="number" min="1" max="3600" block root-class="font-mono" />
        </FormField>
      </div>
      <FormField label="备注">
        <textarea v-model="form.remark" rows="2" class="ui-textarea-sm" placeholder="可选：渠道用途、套餐限制等"></textarea>
      </FormField>
      <Checkbox v-model="form.enabled">启用渠道</Checkbox>
      <CalloutBox tone="info" size="sm">
        渠道记录用于上游配置管理；模型要出现在用户端模型广场，仍需在「用户系统 → 计费与定价 → 模型价格」中设置上架与定价。
      </CalloutBox>
    </div>
  </UserCenterFormModal>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type { AdminModelChannel, AdminUserGroup } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

const props = defineProps<{ open: boolean; channel: AdminModelChannel | null }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'saved'): void }>()
const toast = useToast()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const fetchingModels = ref(false)
const fetchMode = ref<'auto' | 'openai' | 'gemini' | 'newapi'>('newapi')
const groupOptions = ref<AdminUserGroup[]>([])
const modelsFetchNotice = ref('')
const modelsFetchError = ref('')
const fetchedModels = ref<string[]>([])
const pickedModels = ref<string[]>([])
const pickerQuery = ref('')
const modelVendors = ref<Record<string, string>>({})
const vendorFilter = ref('')
const form = reactive({
  name: '', protocol: 'openai', text: true, image: false, image_edit: false, video: false, base_url: '', api_key: '',
  modelsText: '', groups: ['default'] as string[], priority: '100', weight: '1', concurrency_limit: '0', timeout_seconds: '120',
  enabled: true, remark: '',
})

const PROTOCOLS = [
  { value: 'openai', label: 'OpenAI 兼容' },
  { value: 'gemini', label: 'Google Gemini' },
  { value: 'anthropic', label: 'Anthropic' },
  { value: 'flux', label: 'FLUX' },
  { value: 'seedream', label: 'Seedream / 火山方舟' },
  { value: 'jimeng', label: '即梦' },
  { value: 'qwen', label: '通义千问 / 万相' },
  { value: 'doubao', label: '豆包' },
  { value: 'grok', label: 'Grok / xAI' },
  { value: 'ideogram', label: 'Ideogram' },
  { value: 'recraft', label: 'Recraft' },
  { value: 'official', label: '官方号池（本地模型）' },
  { value: 'custom', label: '自定义协议' },
]
const protocolBase = computed(() => ({
  openai: 'https://api.openai.com/v1', gemini: 'https://generativelanguage.googleapis.com',
  anthropic: 'https://api.anthropic.com', flux: 'https://api.bfl.ai',
  seedream: 'https://ark.cn-beijing.volces.com/api/v3', qwen: 'https://dashscope.aliyuncs.com/api/v1',
  grok: 'https://api.x.ai/v1', ideogram: 'https://api.ideogram.ai',
  recraft: 'https://external.api.recraft.ai',
  official: '官方号池：本地模型，无需上游地址',
}[form.protocol] || 'https://api.example.com/v1'))
const groupChoices = computed(() => {
  const known = new Set(groupOptions.value.map((group) => group.code))
  return [
    ...groupOptions.value,
    ...form.groups.filter((code) => !known.has(code)).map((code) => ({ id: 0, code, name: code } as AdminUserGroup)),
  ]
})
const existingModels = computed(() => splitModels(form.modelsText))
const vendorOptions = computed(() => {
  const counts = new Map<string, number>()
  for (const model of fetchedModels.value) {
    const vendor = modelVendors.value[model] || '未标注'
    counts.set(vendor, (counts.get(vendor) || 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
})
const visibleFetchedModels = computed(() => {
  const q = pickerQuery.value.trim().toLowerCase()
  return fetchedModels.value.filter((model) => {
    if (vendorFilter.value && (modelVendors.value[model] || '未标注') !== vendorFilter.value) return false
    return !q || model.toLowerCase().includes(q)
  })
})
const visibleModelGroups = computed(() => {
  const groups = new Map<string, string[]>()
  for (const model of visibleFetchedModels.value) {
    const vendor = modelVendors.value[model] || '未标注'
    const list = groups.get(vendor) || []
    list.push(model)
    groups.set(vendor, list)
  }
  return [...groups.entries()]
    .sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))
    .map(([vendor, models]) => ({ vendor, models }))
})
const allVisiblePicked = computed(() => visibleFetchedModels.value.length > 0 && visibleFetchedModels.value.every((model) => pickedModels.value.includes(model)))

function fill(channel: AdminModelChannel | null): void {
  form.name = channel?.name || ''
  form.protocol = channel?.protocol || 'openai'
  const caps = channel?.capabilities || ['text']
  form.text = caps.includes('text')
  form.image = caps.includes('image')
  form.image_edit = caps.includes('image_edit')
  form.video = caps.includes('video')
  form.base_url = channel?.base_url || ''
  form.api_key = ''
  form.modelsText = (channel?.models || []).join(', ')
  form.groups = Array.isArray(channel?.groups) && channel.groups.length ? [...channel.groups] : ['default']
  form.priority = String(channel?.priority ?? 100)
  form.weight = String(channel?.weight ?? 1)
  form.concurrency_limit = String(channel?.concurrency_limit ?? 0)
  form.timeout_seconds = String(channel?.timeout_seconds ?? 120)
  form.enabled = channel?.enabled !== false
  form.remark = channel?.remark || ''
  fetchingModels.value = false
  modelsFetchNotice.value = ''
  modelsFetchError.value = ''
  fetchedModels.value = []
  pickedModels.value = []
  pickerQuery.value = ''
  modelVendors.value = {}
  vendorFilter.value = ''
}

async function fetchUpstreamModels(): Promise<void> {
  if (fetchingModels.value || saving.value) return
  modelsFetchError.value = ''
  modelsFetchNotice.value = ''
  fetchedModels.value = []
  pickedModels.value = []
  pickerQuery.value = ''
  modelVendors.value = {}
  vendorFilter.value = ''
  if (!form.base_url.trim()) {
    modelsFetchError.value = '请先填写上游地址，再获取模型。'
    return
  }
  fetchingModels.value = true
  try {
    const result = await userCenterAdminApi.fetchChannelModels({
      protocol: form.protocol,
      mode: fetchMode.value,
      base_url: form.base_url.trim(),
      api_key: form.api_key.trim(),
      ...(props.channel ? { channel_id: props.channel.id } : {}),
    })
    fetchedModels.value = result.models || []
    modelVendors.value = Object.fromEntries((result.model_details || []).filter((item) => item.name && item.vendor).map((item) => [item.name, item.vendor]))
    pickedModels.value = []
    pickerQuery.value = ''
    vendorFilter.value = ''
    const sourceLabels: Record<string, string> = { openai: 'OpenAI /v1/models', gemini: 'Gemini /v1beta/models', anthropic: 'Anthropic /v1/models', newapi: 'NewAPI /api/pricing' }
    const vendorCount = new Set(Object.values(modelVendors.value)).size
    modelsFetchNotice.value = `已从 ${sourceLabels[result.source || ''] || '上游模型列表'} 获取 ${result.count || (result.models || []).length} 个模型${vendorCount ? `、${vendorCount} 个供应商` : ''}，请勾选要填入的模型。${result.warning ? ` ${result.warning}` : ''}`
    toast.success(`已获取 ${result.count || (result.models || []).length} 个模型`)
  } catch (err) {
    modelsFetchError.value = errorMessage(err, '获取上游模型失败，请检查上游地址和 API Key')
  } finally {
    fetchingModels.value = false
  }
}

function togglePickedModel(model: string): void {
  pickedModels.value = pickedModels.value.includes(model) ? pickedModels.value.filter((item) => item !== model) : [...pickedModels.value, model]
}

function toggleVisiblePicked(): void {
  const visible = visibleFetchedModels.value
  pickedModels.value = allVisiblePicked.value
    ? pickedModels.value.filter((model) => !visible.includes(model))
    : Array.from(new Set([...pickedModels.value, ...visible]))
}

function appendPickedModels(): void {
  const count = pickedModels.value.length
  if (!count) return
  form.modelsText = Array.from(new Set([...splitModels(form.modelsText), ...pickedModels.value])).join(', ')
  closeModelPicker()
  modelsFetchNotice.value = `已填入所选的 ${count} 个模型（保留原有手填/已绑定项）。`
  toast.success(`已填入 ${count} 个模型`)
}

function replaceWithPickedModels(): void {
  const count = pickedModels.value.length
  if (!count) return
  form.modelsText = pickedModels.value.join(', ')
  closeModelPicker()
  modelsFetchNotice.value = `已用所选 ${count} 个模型替换模型绑定。`
  toast.success(`已填入 ${count} 个模型`)
}

function closeModelPicker(): void {
  fetchedModels.value = []
  pickedModels.value = []
  pickerQuery.value = ''
  modelVendors.value = {}
  vendorFilter.value = ''
}

function close(): void {
  if (saving.value) return
  error.value = ''
  emit('close')
}

function toggleGroup(code: string): void {
  form.groups = form.groups.includes(code) ? form.groups.filter((item) => item !== code) : [...form.groups, code]
}

function splitModels(value: string): string[] {
  return [...new Set(value.split(/[\s,，;；]+/).map((item) => item.trim()).filter(Boolean))]
}

async function save(): Promise<void> {
  if (saving.value) return
  if (!form.name.trim()) { error.value = '请填写渠道名称'; return }
  if (!form.groups.length) { error.value = '请至少选择一个渠道分组'; return }
  const capabilities = [...(form.text ? ['text'] : []), ...(form.image ? ['image'] : []), ...(form.image_edit ? ['image_edit'] : []), ...(form.video ? ['video'] : [])]
  if (capabilities.length === 0) { error.value = '至少选择文本 / 绘画 / 图片编辑 / 视频一种能力'; return }
  const numbers = [form.priority, form.weight, form.concurrency_limit, form.timeout_seconds].map(Number)
  if (numbers.some((n) => !Number.isInteger(n))) { error.value = '优先级、权重、并发和超时必须为整数'; return }
  saving.value = true
  error.value = ''
  try {
    const payload = {
      name: form.name.trim(), protocol: form.protocol, capabilities, base_url: form.base_url.trim(),
      groups: [...form.groups],
      models: splitModels(form.modelsText), priority: numbers[0], weight: numbers[1],
      concurrency_limit: numbers[2], timeout_seconds: numbers[3], enabled: form.enabled, remark: form.remark.trim(),
      ...(form.api_key.trim() ? { api_key: form.api_key.trim() } : {}),
    }
    if (props.channel) await userCenterAdminApi.updateModelChannel(props.channel.id, payload)
    else await userCenterAdminApi.createModelChannel(payload)
    toast.success(props.channel ? '渠道已更新' : '渠道已添加')
    emit('saved')
  } catch (err) {
    error.value = errorMessage(err, '保存渠道失败')
  } finally {
    saving.value = false
  }
}

watch(() => [props.open, props.channel?.id], () => {
  if (props.open) { error.value = ''; fill(props.channel) }
}, { immediate: true })
onMounted(async () => {
  try {
    groupOptions.value = await userCenterAdminApi.listUserGroups()
  } catch {
    groupOptions.value = []
  }
})
</script>
