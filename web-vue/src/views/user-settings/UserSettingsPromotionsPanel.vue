<template>
  <div class="space-y-4">
    <PanelHeader title="免费活动" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          设置限时免费活动：可以选择「单个模型」（所有用户免费）或「整分组」（该分组用户可用的全部模型免费）。活动在开始/结束时间内自动生效，过期后恢复原价；未设置开始/结束时间则立即生效并长期有效。长期免费也可直接把模型单价设为 0。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
        <Button size="sm" variant="primary" @click="openCreate">新建活动</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">活动列表</p>
        <p class="text-xs text-muted-foreground">共 {{ promotions.length }} 个 · 生效中的活动会在模型广场显示免费标识</p>
      </div>
      <div v-if="loading && !promotions.length" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载活动…</div>
      <div v-else-if="!promotions.length" class="px-4 py-8 text-center text-xs text-muted-foreground">还没有免费活动，点击右上角新建。</div>
      <div v-else class="divide-y divide-border">
        <div v-for="item in promotions" :key="item.id" class="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <p class="break-words text-sm font-medium text-foreground">{{ item.name }}</p>
              <StateBadge :tone="statusOf(item).tone" size="xs" shape="rounded">{{ statusOf(item).label }}</StateBadge>
              <StateBadge v-if="item.scope_type === 'model'" tone="info" size="xs" shape="rounded">单模型</StateBadge>
              <StateBadge v-else tone="info" size="xs" shape="rounded">整分组</StateBadge>
            </div>
            <p class="mt-1 break-words text-xs text-muted-foreground">
              范围：{{ item.scope_type === 'model' ? item.model : (item.group_name || item.group_code || `分组 #${item.group_id}`) }}
              · {{ item.starts_at ? formatDateTime(item.starts_at) : '立即开始' }} → {{ item.ends_at ? formatDateTime(item.ends_at) : '长期有效' }}
            </p>
            <p v-if="item.description" class="mt-1 whitespace-pre-wrap break-words text-xs text-muted-foreground">{{ item.description }}</p>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <Button size="xs" variant="outline" @click="openEdit(item)">编辑</Button>
            <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="deletingId === item.id" @click="remove(item)">{{ deletingId === item.id ? '删除中…' : '删除' }}</Button>
          </div>
        </div>
      </div>
    </div>

    <UserCenterFormModal
      :open="modalOpen"
      :title="editingId ? '编辑免费活动' : '新建免费活动'"
      subtitle="免费活动只影响计费，不改变模型的基础价格与倍率设置；活动期间实际扣费为 0。"
      :busy="saving"
      busy-text="保存中…"
      confirm-text="保存活动"
      @close="closeModal"
      @save="save"
    >
      <div class="flex flex-col gap-3">
        <FormField label="活动名称" required>
          <Input v-model="form.name" block placeholder="例如：元旦限时免费" maxlength="120" />
        </FormField>
        <FormField label="活动说明">
          <textarea v-model="form.description" rows="3" class="ui-textarea-sm" placeholder="给用户看的活动说明（可选）"></textarea>
        </FormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <FormField label="活动范围" required>
            <select v-model="form.scope_type" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
              <option value="model">单个模型免费（所有用户）</option>
              <option value="group">整分组模型免费（该分组用户）</option>
            </select>
          </FormField>
          <FormField v-if="form.scope_type === 'model'" label="模型" required>
            <select v-model="form.model" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
              <option value="">请选择模型</option>
              <option v-for="model in models" :key="model" :value="model">{{ model }}</option>
            </select>
          </FormField>
          <FormField v-else label="用户分组" required>
            <select v-model="form.group_id" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
              <option value="">请选择分组</option>
              <option v-for="group in groups" :key="group.id" :value="String(group.id)">{{ group.name || group.code }}（{{ group.code }}）</option>
            </select>
          </FormField>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <FormField label="开始时间" hint="留空 = 立即开始">
            <Input v-model="form.starts_at" type="datetime-local" block />
          </FormField>
          <FormField label="结束时间" hint="留空 = 长期有效">
            <Input v-model="form.ends_at" type="datetime-local" block />
          </FormField>
        </div>
        <div class="flex flex-wrap gap-5">
          <Checkbox v-model="form.enabled">启用活动</Checkbox>
        </div>
        <p class="text-[11px] leading-4 text-muted-foreground">活动到期后自动恢复原价，无需手动关闭；可随时停用或删除活动。时间为北京时间。</p>
      </div>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type { AdminModelPromotion, AdminUserGroup } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const reading = ref(false)
const deletingId = ref<number | null>(null)
const promotions = ref<AdminModelPromotion[]>([])
const groups = ref<AdminUserGroup[]>([])
const models = ref<string[]>([])
const modalOpen = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({
  name: '', description: '', scope_type: 'model', model: '', group_id: '',
  starts_at: '', ends_at: '', enabled: true,
})

function statusOf(item: AdminModelPromotion): { label: string; tone: 'success' | 'warning' | 'muted' | 'info' } {
  if (!item.enabled) return { label: '已停用', tone: 'muted' }
  if (item.active) return { label: '进行中', tone: 'success' }
  const now = Date.now()
  const starts = item.starts_at ? new Date(item.starts_at.replace(' ', 'T')).getTime() : NaN
  const ends = item.ends_at ? new Date(item.ends_at.replace(' ', 'T')).getTime() : NaN
  if (Number.isFinite(starts) && starts > now) return { label: '未开始', tone: 'warning' }
  if (Number.isFinite(ends) && ends <= now) return { label: '已结束', tone: 'muted' }
  return { label: '未生效', tone: 'warning' }
}

function toApiTime(value: string): string {
  return value.trim() ? value.trim().replace('T', ' ') : ''
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [rows, groupRows, priceRows] = await Promise.all([
      userCenterAdminApi.listPromotions(),
      userCenterAdminApi.listUserGroups(),
      userCenterAdminApi.listModelPrices(),
    ])
    promotions.value = rows
    groups.value = groupRows
    models.value = [...new Set(priceRows.map((row) => row.model).filter(Boolean))].sort()
  } catch (err) {
    error.value = errorMessage(err, '免费活动加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.name = ''
  form.description = ''
  form.scope_type = 'model'
  form.model = ''
  form.group_id = ''
  form.starts_at = ''
  form.ends_at = ''
  form.enabled = true
  modalOpen.value = true
}

function openEdit(item: AdminModelPromotion) {
  editingId.value = item.id
  form.name = item.name || ''
  form.description = item.description || ''
  form.scope_type = item.scope_type === 'group' ? 'group' : 'model'
  form.model = item.model || ''
  form.group_id = item.group_id != null ? String(item.group_id) : ''
  form.starts_at = String(item.starts_at || '').replace(' ', 'T')
  form.ends_at = String(item.ends_at || '').replace(' ', 'T')
  form.enabled = item.enabled !== false
  modalOpen.value = true
}

function closeModal() {
  if (saving.value) return
  modalOpen.value = false
}

async function save() {
  if (saving.value) return
  if (!form.name.trim()) {
    toast.error('请填写活动名称')
    return
  }
  if (form.scope_type === 'model' && !form.model) {
    toast.error('请选择免费模型')
    return
  }
  if (form.scope_type === 'group' && !form.group_id) {
    toast.error('请选择用户分组')
    return
  }
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      description: form.description.trim(),
      scope_type: form.scope_type,
      model: form.scope_type === 'model' ? form.model : '',
      group_id: form.scope_type === 'group' ? Number(form.group_id) : null,
      starts_at: toApiTime(form.starts_at),
      ends_at: toApiTime(form.ends_at),
      enabled: form.enabled,
    }
    if (editingId.value) await userCenterAdminApi.updatePromotion(editingId.value, payload)
    else await userCenterAdminApi.createPromotion(payload)
    toast.success(editingId.value ? '活动已更新' : '活动已创建')
    modalOpen.value = false
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '保存免费活动失败'))
  } finally {
    saving.value = false
  }
}

async function remove(item: AdminModelPromotion) {
  const confirmed = await confirmDialog.ask({
    title: '删除免费活动',
    message: `确定删除活动「${item.name}」吗？删除后该活动立即停止生效。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  deletingId.value = item.id
  try {
    await userCenterAdminApi.deletePromotion(item.id)
    toast.success('活动已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除免费活动失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => { void load() })
</script>
