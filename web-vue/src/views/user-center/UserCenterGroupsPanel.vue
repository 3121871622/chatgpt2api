<template>
  <div class="space-y-4">
    <PanelHeader title="用户分组" align="start">
      <template #copy>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">
          分组决定用户的可见模型与价格倍率。倍率直接填写数字（例如 0.1、0.5、1、1.5）；可见模型留空表示全部模型。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
        <Button size="sm" variant="primary" @click="openCreate">新建分组</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <div class="flex flex-wrap items-center gap-2">
      <Input v-model="groupQuery" block root-class="min-w-[15rem] flex-1 sm:max-w-xs" placeholder="搜索分组名、编码或可见模型" aria-label="搜索分组" />
      <select v-model="groupStatusFilter" class="h-10 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="分组状态筛选">
        <option value="all">全部状态</option>
        <option value="enabled">已启用</option>
        <option value="disabled">已停用</option>
      </select>
      <span class="text-xs text-muted-foreground">显示 {{ visibleGroups.length }} / {{ groups.length }} 个分组</span>
    </div>

    <TableShell
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      :loading="loading && groups.length === 0"
      loading-title="正在加载用户分组"
      loading-description="读取分组、倍率与可见模型。"
      :show-empty="!loading && visibleGroups.length === 0"
      :empty-colspan="6"
      :empty-title="error ? '分组加载失败' : (groups.length ? '没有匹配的分组' : '暂无用户分组')"
      :empty-description="error || (groups.length ? '调整搜索关键词或状态筛选后再试。' : '新建分组后，可在用户管理中为用户分配。')"
      table-class="w-full min-w-[1040px] text-left text-sm"
      head-class="normal-case tracking-normal"
    >
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">分组</th>
          <th class="py-3 pr-4">价格倍率</th>
          <th class="py-3 pr-4">可见模型</th>
          <th class="py-3 pr-4">用户数</th>
          <th class="py-3 pr-4">状态</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="group in visibleGroups" :key="group.id" class="border-t border-border">
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap items-center gap-2">
            <p class="font-medium text-foreground">{{ group.name || group.code }}</p>
            <StateBadge v-if="group.is_default" tone="info" size="xs" shape="rounded">默认</StateBadge>
          </div>
          <p class="mt-0.5 font-mono text-[11px] text-muted-foreground">{{ group.code }}</p>
          <p v-if="group.description" class="mt-1 max-w-[28rem] break-words text-xs text-muted-foreground">{{ group.description }}</p>
        </td>
        <td class="py-3 pr-4 align-top">
          <p class="whitespace-nowrap font-medium text-foreground">{{ multiplierToText(group.multiplier_bp) }} 倍</p>
          <p class="mt-0.5 text-[11px] text-muted-foreground">按此倍率乘以模型基础价</p>
        </td>
        <td class="py-3 pr-4 align-top">
          <span v-if="modelList(group).length === 0" class="text-xs text-muted-foreground">全部模型</span>
          <div v-else class="flex max-w-[22rem] flex-wrap items-center gap-1" :title="modelList(group).join(', ')">
            <StateBadge v-for="model in modelList(group).slice(0, 3)" :key="model" tone="info" size="xs" shape="rounded">
              {{ model }}
            </StateBadge>
            <span v-if="modelList(group).length > 3" class="text-[11px] text-muted-foreground">+{{ modelList(group).length - 3 }}</span>
          </div>
        </td>
        <td class="py-3 pr-4 align-top text-xs">
          <span class="font-mono text-foreground">{{ group.user_count ?? 0 }}</span>
          <span class="ml-1 text-muted-foreground">位</span>
        </td>
        <td class="py-3 pr-4 align-top">
          <StateBadge :tone="group.enabled === false ? 'muted' : 'success'" size="xs" shape="rounded">
            {{ group.enabled === false ? '已停用' : '启用中' }}
          </StateBadge>
        </td>
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap justify-end gap-1.5">
            <Button size="xs" variant="outline" @click="openEdit(group)">编辑</Button>
            <Button
              size="xs"
              variant="outline"
              root-class="text-rose-600"
              :disabled="deletingId === group.id"
              @click="removeGroup(group)"
            >
              {{ deletingId === group.id ? '删除中...' : '删除' }}
            </Button>
          </div>
        </td>
      </tr>

      <template #footer>
        <div class="pt-1 text-xs text-muted-foreground">当前显示 {{ visibleGroups.length }} / {{ groups.length }} 个分组</div>
      </template>
    </TableShell>

    <UserCenterFormModal
      :open="modalOpen"
      :title="editingGroup ? '编辑用户分组' : '新建用户分组'"
      subtitle="倍率直接填写数字，例如 0.1、1、1.5；可见模型留空表示全部模型，多个模型用逗号或换行分隔。"
      :busy="saving"
      busy-text="保存中..."
      confirm-text="保存"
      @close="closeModal"
      @save="saveGroup"
    >
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="分组编码" required hint="唯一标识，字母或数字开头，可含点、下划线和连字符，最多 64 位。">
          <Input v-model="form.code" block placeholder="vip" root-class="font-mono" />
        </FormField>
        <FormField label="分组名称" required>
          <Input v-model="form.name" block placeholder="VIP 用户" />
        </FormField>
      </div>
      <FormField label="描述" hint="可选，用于后台备注。">
        <Input v-model="form.description" block placeholder="例如：高倍率用户分组" />
      </FormField>
      <FormField label="价格倍率（倍）" required hint="直接填写倍率数字；例如 0.1 表示一折，1 表示原价，1.5 表示加价 50%。">
        <Input v-model="form.multiplier" block type="number" min="0" max="10" step="0.01" placeholder="1" root-class="font-mono" />
      </FormField>
      <p class="text-xs text-muted-foreground">当前倍率：{{ multiplierPreview }}</p>
      <FormField label="可见模型" hint="留空 = 全部模型；多个模型用逗号或换行分隔，例如 gpt-6, gpt-image-2。">
        <textarea
          v-model="form.allowedModelsText"
          rows="4"
          class="ui-textarea-sm"
          placeholder="留空 = 全部模型&#10;例如：gpt-6, gpt-image-2"
        ></textarea>
      </FormField>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, FormField, Input, TableShell } from 'nanocat-ui'
import type { AdminUserGroup, AdminUserGroupPayload } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import {
  formatMultiplier,
  normalizeAllowedModels,
  splitModelList,
} from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()

const groups = ref<AdminUserGroup[]>([])
const groupQuery = ref('')
const groupStatusFilter = ref('all')
const visibleGroups = computed(() => {
  const query = groupQuery.value.trim().toLowerCase()
  return groups.value.filter((group) => {
    if (groupStatusFilter.value === 'enabled' && group.enabled === false) return false
    if (groupStatusFilter.value === 'disabled' && group.enabled !== false) return false
    if (!query) return true
    return [group.name, group.code, group.description || '', ...modelList(group)].some(
      (value) => String(value || '').toLowerCase().includes(query),
    )
  })
})
const loading = ref(false)
const error = ref('')

const modalOpen = ref(false)
const editingGroup = ref<AdminUserGroup | null>(null)
const saving = ref(false)
const deletingId = ref<number | null>(null)
const form = reactive({
  code: '',
  name: '',
  description: '',
  multiplier: '1',
  allowedModelsText: '',
})

const multiplierPreview = computed(() => {
  const bp = parseMultiplierToBp(form.multiplier)
  if (bp === null) return '倍率需为 0 到 10 之间的数字'
  return `${formatMultiplier(bp)}（${bp} bp）`
})

function multiplierToText(bp: number | null | undefined): string {
  const value = Number(bp ?? 10000)
  return (Number.isFinite(value) ? value / 10000 : 1).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

function parseMultiplierToBp(rawValue: string): number | null {
  const raw = rawValue.trim()
  if (!/^\d+(?:\.\d{1,4})?$/.test(raw)) return null
  const numeric = Number(raw)
  if (!Number.isFinite(numeric) || numeric < 0 || numeric > 10) return null
  const bp = Math.round(numeric * 10000)
  return bp >= 0 && bp <= 100000 ? bp : null
}

function modelList(group: AdminUserGroup) {
  return normalizeAllowedModels(group.allowed_models)
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    groups.value = await userCenterAdminApi.listUserGroups()
  } catch (err) {
    error.value = errorMessage(err, '用户分组加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() {
  return load()
}

function openCreate() {
  editingGroup.value = null
  form.code = ''
  form.name = ''
  form.description = ''
  form.multiplier = '1'
  form.allowedModelsText = ''
  modalOpen.value = true
}

function openEdit(group: AdminUserGroup) {
  editingGroup.value = group
  form.code = group.code || ''
  form.name = group.name || ''
  form.description = group.description || ''
  form.multiplier = multiplierToText(group.multiplier_bp)
  form.allowedModelsText = modelList(group).join('\n')
  modalOpen.value = true
}

function closeModal() {
  if (saving.value) return
  modalOpen.value = false
  editingGroup.value = null
}

async function saveGroup() {
  const code = form.code.trim()
  const name = form.name.trim()
  if (!code) {
    toast.error('请填写分组编码')
    return
  }
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(code)) {
    toast.error('分组编码只能包含字母、数字、点、下划线和连字符，且以字母或数字开头（最多 64 位）')
    return
  }
  if (!name) {
    toast.error('请填写分组名称')
    return
  }
  const multiplier = parseMultiplierToBp(form.multiplier)
  if (multiplier === null) {
    toast.error('价格倍率必须是 0 到 10 之间的数字，例如 0.1、1、1.5')
    return
  }
  const description = form.description.trim()
  const allowedModels = splitModelList(form.allowedModelsText)
  saving.value = true
  try {
    if (editingGroup.value) {
      // The group code is the stable identifier; only send it when the admin
      // actually changes it so immutable-code backends are not disturbed.
      const updatePayload: Partial<AdminUserGroupPayload> = {
        name,
        description,
        multiplier_bp: multiplier,
        allowed_models: allowedModels,
      }
      if (code !== editingGroup.value.code) updatePayload.code = code
      await userCenterAdminApi.updateUserGroup(editingGroup.value.id, updatePayload)
      toast.success('用户分组已更新')
    } else {
      await userCenterAdminApi.createUserGroup({
        code,
        name,
        description,
        multiplier_bp: multiplier,
        allowed_models: allowedModels,
      })
      toast.success('用户分组已创建')
    }
    modalOpen.value = false
    editingGroup.value = null
    await load()
  } catch (err) {
    toast.error(errorMessage(err, editingGroup.value ? '更新用户分组失败' : '创建用户分组失败'))
  } finally {
    saving.value = false
  }
}

async function removeGroup(group: AdminUserGroup) {
  if (deletingId.value !== null) return
  const confirmed = await confirmDialog.ask({
    title: '删除用户分组',
    message: `确定删除分组「${group.name || group.code}」吗？若分组下仍有用户，后端会拒绝删除；删除后不可恢复。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  deletingId.value = group.id
  try {
    await userCenterAdminApi.deleteUserGroup(group.id)
    toast.success('用户分组已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除用户分组失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => {
  void load()
})
</script>
