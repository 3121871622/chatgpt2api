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
import { CalloutBox, FormField, Input } from 'nanocat-ui'
import type { AdminModelProfile, AdminModelVendor } from '@/api/userCenterAdmin'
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
})
const selectedVendorIcon = computed(() => vendors.value.find((vendor) => vendor.name === form.vendor)?.icon || '')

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
    const detail = await userCenterAdminApi.saveModelProfile(props.model, {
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
    })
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
