<template>
  <div class="space-y-4">
    <PanelHeader title="模型供应商" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          管理用户端模型广场的供应商图标、名称与品牌色；图标全部来自本地内置 SVG，不加载任何外链。用户端只会显示已关联模型的供应商，未关联模型的供应商不会出现在模型广场。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="primary" @click="openCreate">新增供应商</Button>
        <Button size="sm" variant="outline" :disabled="loading" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <div class="grid gap-3 sm:grid-cols-3">
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">供应商总数</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ vendors.length }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">用户端可见（有模型）</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ visibleVendors }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">已关联模型</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ totalModelCount }}</p>
      </div>
    </div>

    <div class="overflow-x-auto rounded-xl border border-border">
      <table class="w-full min-w-[1000px] text-left text-sm">
        <thead class="border-b border-border bg-muted/30 text-xs text-muted-foreground">
          <tr>
            <th class="px-4 py-3 font-medium">图标</th>
            <th class="px-4 py-3 font-medium">供应商信息</th>
            <th class="px-4 py-3 font-medium">品牌色</th>
            <th class="px-4 py-3 font-medium">关联模型（模型管理）</th>
            <th class="px-4 py-3 font-medium">排序</th>
            <th class="px-4 py-3 font-medium">状态</th>
            <th class="px-4 py-3 text-right font-medium">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!loading && vendors.length === 0">
            <td colspan="7" class="px-4 py-10 text-center text-xs text-muted-foreground">暂无供应商，点击「新增供应商」开始配置。</td>
          </tr>
          <tr v-for="vendor in vendors" :key="vendor.id" class="border-t border-border align-top">
            <td class="px-4 py-3">
              <ProviderIcon :icon="vendor.icon" :name="vendor.name" :size="34" />
            </td>
            <td class="px-4 py-3">
              <p class="text-sm font-medium text-foreground">{{ vendor.name }}</p>
              <p class="mt-0.5 font-mono text-[11px] text-muted-foreground">{{ vendor.slug }}</p>
              <p v-if="vendor.description" class="mt-1 max-w-xs text-xs leading-5 text-muted-foreground">{{ vendor.description }}</p>
            </td>
            <td class="px-4 py-3">
              <span class="inline-flex items-center gap-2 text-xs text-muted-foreground">
                <span class="inline-block h-4 w-4 rounded border border-border" :style="{ background: vendor.color || 'transparent' }"></span>
                <span class="font-mono">{{ vendor.color || '—' }}</span>
              </span>
            </td>
            <td class="px-4 py-3">
              <p class="text-xs text-foreground">{{ vendor.model_count || 0 }} 个模型</p>
              <div v-if="vendor.models?.length" class="mt-1 flex max-w-sm flex-wrap gap-1">
                <span v-for="model in vendor.models" :key="model" class="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">{{ model }}</span>
              </div>
              <p v-else class="mt-1 text-[11px] text-muted-foreground">未关联模型 · 用户端不显示</p>
            </td>
            <td class="px-4 py-3 font-mono text-xs text-muted-foreground">{{ vendor.sort_order }}</td>
            <td class="px-4 py-3">
              <StateBadge :tone="vendor.enabled ? 'success' : 'muted'" size="xs" shape="rounded">{{ vendor.enabled ? '启用' : '停用' }}</StateBadge>
            </td>
            <td class="px-4 py-3 text-right">
              <div class="flex justify-end gap-1">
                <Button size="xs" variant="outline" @click="openEdit(vendor)">编辑</Button>
                <Button
                  size="xs"
                  variant="ghost"
                  root-class="text-rose-600"
                  :disabled="(vendor.model_count || 0) > 0"
                  :title="(vendor.model_count || 0) > 0 ? '请先将该供应商下的模型切换到其他供应商' : '删除供应商'"
                  @click="removeVendor(vendor)"
                >删除</Button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UserCenterFormModal
      :open="dialogOpen"
      :title="editingId ? `编辑供应商 · ${form.name || ''}` : '新增模型供应商'"
      subtitle="名称需与「模型资料 → 供应商」中的值一致；修改名称会同步更新已保存的模型资料。图标从本地内置图库选择。"
      :busy="saving"
      busy-text="保存中..."
      confirm-text="保存供应商"
      @close="closeDialog"
      @save="saveVendor"
    >
      <CalloutBox v-if="formError" tone="error" size="sm">{{ formError }}</CalloutBox>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="供应商名称" required hint="会作为用户端模型广场的供应商名称。">
          <Input v-model="form.name" block placeholder="例如 DeepSeek" />
        </FormField>
        <FormField label="本地图标" hint="全部图标来自本地内置资源；选无图标则使用首字母本地兜底。">
          <div class="flex items-center gap-2">
            <ProviderIcon :icon="form.icon" :name="form.name || '?'" :size="34" />
            <select v-model="form.icon" class="h-10 min-w-0 flex-1 rounded-lg border border-border bg-card px-2 text-sm text-foreground outline-none focus:border-primary">
              <option v-for="option in MODEL_VENDOR_ICON_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </div>
        </FormField>
      </div>
      <div class="grid gap-3 sm:grid-cols-3">
        <FormField label="品牌色" hint="十六进制颜色，如 #4d6bfe。">
          <div class="flex items-center gap-2">
            <input v-model="form.color" type="color" class="h-10 w-11 shrink-0 rounded-lg border border-border bg-card p-1" aria-label="品牌色" />
            <Input v-model="form.color" block placeholder="#4d6bfe" root-class="font-mono" />
          </div>
        </FormField>
        <FormField label="排序" hint="数值越小越靠前。">
          <Input v-model="form.sort_order" type="number" block root-class="font-mono" />
        </FormField>
        <FormField label="状态" hint="停用后仅保留管理记录。">
          <div class="flex h-10 items-center">
            <Checkbox :model-value="form.enabled" @update:model-value="form.enabled = $event === true">启用</Checkbox>
          </div>
        </FormField>
      </div>
      <FormField label="备注 / 说明">
        <textarea v-model="form.description" rows="3" class="ui-textarea-sm" maxlength="2000" placeholder="供应商简介或使用说明（可选）"></textarea>
      </FormField>
      <CalloutBox tone="info" size="sm">
        模型与供应商的绑定在「模型价格 → 模型资料」中设置；同一供应商只有在至少一个模型使用它时才会出现在用户端模型广场。图标与品牌色修改保存后立即对用户端生效。
      </CalloutBox>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type { AdminModelVendor } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import ProviderIcon from '@/user/components/ProviderIcon.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import { MODEL_VENDOR_ICON_OPTIONS } from '@/views/user-center/modelVendorIcons'

const toast = useToast()
const confirmDialog = useConfirmDialog()

const vendors = ref<AdminModelVendor[]>([])
const loading = ref(false)
const error = ref('')
const dialogOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const formError = ref('')
const form = reactive({
  name: '', icon: '', color: '#4d6bfe', description: '', sort_order: '0', enabled: true,
})

const visibleVendors = computed(() => vendors.value.filter((vendor) => (vendor.model_count || 0) > 0).length)
const totalModelCount = computed(() => vendors.value.reduce((sum, vendor) => sum + (vendor.model_count || 0), 0))

async function load() {
  loading.value = true
  error.value = ''
  try {
    vendors.value = await userCenterAdminApi.listModelVendors()
  } catch (err) {
    error.value = errorMessage(err, '供应商加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() { return load() }

function resetForm() {
  form.name = ''
  form.icon = ''
  form.color = '#4d6bfe'
  form.description = ''
  form.sort_order = '0'
  form.enabled = true
  formError.value = ''
}

function openCreate() {
  editingId.value = null
  resetForm()
  dialogOpen.value = true
}

function openEdit(vendor: AdminModelVendor) {
  editingId.value = vendor.id
  form.name = vendor.name
  form.icon = vendor.icon || ''
  form.color = vendor.color || '#4d6bfe'
  form.description = vendor.description || ''
  form.sort_order = String(vendor.sort_order ?? 0)
  form.enabled = vendor.enabled !== false
  formError.value = ''
  dialogOpen.value = true
}

function closeDialog() {
  if (saving.value) return
  dialogOpen.value = false
}

async function saveVendor() {
  if (saving.value) return
  formError.value = ''
  const name = form.name.trim()
  if (!name) {
    formError.value = '请填写供应商名称'
    return
  }
  const sortOrder = Number(form.sort_order)
  if (!Number.isInteger(sortOrder)) {
    formError.value = '排序必须是整数'
    return
  }
  const color = form.color.trim()
  if (color && !/^#[0-9a-fA-F]{3,8}$/.test(color)) {
    formError.value = '品牌色必须是 #RRGGBB 格式'
    return
  }
  saving.value = true
  try {
    const payload: Partial<AdminModelVendor> = {
      name,
      icon: form.icon,
      color,
      description: form.description.trim(),
      sort_order: sortOrder,
      enabled: form.enabled,
    }
    if (editingId.value) await userCenterAdminApi.updateModelVendor(editingId.value, payload)
    else await userCenterAdminApi.createModelVendor(payload)
    toast.success('供应商已保存')
    dialogOpen.value = false
    await load()
  } catch (err) {
    formError.value = errorMessage(err, '供应商保存失败')
  } finally {
    saving.value = false
  }
}

async function removeVendor(vendor: AdminModelVendor) {
  if ((vendor.model_count || 0) > 0) return
  const confirmed = await confirmDialog.ask({
    title: '删除供应商',
    message: `确认删除供应商「${vendor.name}」吗？删除后无法恢复。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  try {
    await userCenterAdminApi.deleteModelVendor(vendor.id)
    toast.success('供应商已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '供应商删除失败'))
  }
}

onMounted(() => { void load() })
</script>
