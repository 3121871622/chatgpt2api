<template>
  <div class="space-y-4">
    <PanelHeader title="用户管理" align="start">
      <template #copy>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">
          搜索用户并维护分组、状态与钱包余额。余额按「元」展示，调整金额支持正负，0.1 元 = 10 分。
        </p>
      </template>
      <template #actions>
        <Input
          :model-value="keyword"
          type="search"
          placeholder="搜索邮箱 / 昵称"
          root-class="min-w-[12rem] md:w-64"
          @update:model-value="keyword = $event"
          @keyup.enter="applySearch"
        />
        <Button size="sm" variant="primary" :disabled="loading" @click="applySearch">搜索</Button>
        <Button v-if="appliedQuery" size="sm" variant="outline" :disabled="loading" @click="clearSearch">清除</Button>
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

    <TableShell
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      :loading="loading && users.length === 0"
      loading-title="正在加载用户"
      loading-description="读取用户账号、分组与钱包余额。"
      :show-empty="!loading && users.length === 0"
      :empty-colspan="7"
      :empty-title="emptyTitle"
      :empty-description="emptyDescription"
      table-class="w-full min-w-[1080px] text-left text-sm"
      head-class="normal-case tracking-normal"
    >
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">用户</th>
          <th class="py-3 pr-4">分组</th>
          <th class="py-3 pr-4">状态</th>
          <th class="py-3 pr-4 text-right">余额</th>
          <th class="py-3 pr-4">注册时间</th>
          <th class="py-3 pr-4">最近登录</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="user in users" :key="user.id" class="border-t border-border">
        <td class="py-3 pl-4 pr-4 align-top">
          <button
            type="button"
            class="cursor-pointer break-words text-left font-medium text-foreground hover:text-primary hover:underline"
            title="查看用户详情"
            @click="openDetail(user)"
          >{{ user.email || '—' }}</button>
          <p v-if="user.display_name" class="mt-0.5 break-words text-xs text-muted-foreground">{{ user.display_name }}</p>
          <p class="mt-0.5 break-all font-mono text-[11px] text-muted-foreground" :title="user.id">{{ user.id }}</p>
        </td>
        <td class="py-3 pr-4 align-top">
          <StateBadge :tone="user.group_id == null ? 'muted' : 'info'" size="xs" shape="rounded">
            {{ groupLabel(user) }}
          </StateBadge>
        </td>
        <td class="py-3 pr-4 align-top">
          <StateBadge :tone="userStatusMeta(user.status).tone" size="xs" shape="rounded">
            {{ userStatusMeta(user.status).label }}
          </StateBadge>
        </td>
        <td class="whitespace-nowrap py-3 pr-4 text-right align-top">
          <span class="font-mono font-medium text-foreground">{{ formatBalanceYuan(user.balance_cents) }}</span>
          <span class="ml-1 text-xs text-muted-foreground">元</span>
        </td>
        <td class="py-3 pr-4 align-top text-xs text-muted-foreground">{{ formatDateTime(user.created_at) }}</td>
        <td class="py-3 pr-4 align-top text-xs text-muted-foreground">{{ formatDateTime(user.last_login_at) }}</td>
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap justify-end gap-1.5">
            <Button size="xs" variant="primary" @click="openDetail(user)">详情</Button>
            <Button size="xs" variant="outline" @click="openEdit(user)">编辑</Button>
            <Button size="xs" variant="outline" @click="openWallet(user)">调整余额</Button>
          </div>
        </td>
      </tr>

      <template #footer>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
          <span>{{ footerSummary }}</span>
          <div class="flex flex-wrap items-center gap-2">
            <select
              :value="limit"
              class="h-8 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
              aria-label="每页用户数"
              @change="onLimitChange($event)"
            >
              <option v-for="size in [10, 20, 50]" :key="size" :value="size">{{ size }} 条 / 页</option>
            </select>
            <Button size="xs" variant="outline" :disabled="loading || offset === 0" @click="goPrev">上一页</Button>
            <span>第 {{ page }} / {{ totalPages }} 页</span>
            <Button size="xs" variant="outline" :disabled="loading || !hasNext" @click="goNext">下一页</Button>
          </div>
        </div>
      </template>
    </TableShell>

    <UserCenterFormModal
      :open="editOpen"
      title="编辑用户"
      :subtitle="editingUser?.email || ''"
      :busy="savingUser"
      busy-text="保存中..."
      confirm-text="保存"
      @close="closeEdit"
      @save="saveUser"
    >
      <FormField label="显示名称" hint="留空时仅显示邮箱。">
        <Input v-model="userForm.displayName" block placeholder="用户显示名称" />
      </FormField>
      <FormField label="用户分组" hint="分组决定可见模型与价格倍率；没有合适分组时，请先到「用户分组」创建。">
        <select v-model="userForm.groupId" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="用户分组">
          <option value="">未分组</option>
          <option v-for="option in groupOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </FormField>
      <FormField label="账号状态" hint="禁用后用户无法登录用户端，其名下密钥也不能继续使用。">
        <select v-model="userForm.status" class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="账号状态">
          <option v-for="option in statusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </FormField>
      <p v-if="groupsError" class="text-xs text-rose-600">分组列表加载失败：{{ groupsError }}</p>
      <p class="break-all font-mono text-[11px] text-muted-foreground">用户 ID：{{ editingUser?.id || '—' }}</p>
    </UserCenterFormModal>

    <UserCenterFormModal
      :open="walletOpen"
      title="调整余额"
      :subtitle="walletUser?.email || ''"
      :busy="savingWallet"
      busy-text="提交中..."
      confirm-text="确认调整"
      @close="closeWallet"
      @save="saveWallet"
    >
      <div class="rounded-xl border border-border bg-muted/20 px-3 py-2.5 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-muted-foreground">当前余额</span>
          <span class="font-mono font-medium text-foreground">{{ formatBalanceYuan(walletUser?.balance_cents) }} 元</span>
        </div>
        <div class="mt-1.5 flex flex-wrap items-center justify-between gap-2">
          <span class="text-muted-foreground">调整后预计余额</span>
          <span
            class="font-mono font-medium"
            :class="walletPreviewText === '金额格式不正确' || walletPreviewDelta < 0 ? 'text-rose-600' : 'text-emerald-700'"
          >{{ walletPreviewText }}</span>
        </div>
      </div>
      <FormField label="调整金额（元）" required hint="正数增加余额，负数扣减余额；最多两位小数，0.1 元 = 10 分。">
        <Input v-model="walletForm.amountYuan" block placeholder="例如 0.1 或 -5" root-class="font-mono" />
      </FormField>
      <FormField label="备注" required hint="会写入钱包流水，便于后续核对。">
        <Input v-model="walletForm.note" block placeholder="例如：活动赠送 / 人工扣减" />
      </FormField>
      <p class="text-[11px] leading-4 text-muted-foreground">
        扣减超过当前余额时，后端会按可用余额扣到 0；实际结果以提交后返回的余额为准。
      </p>
    </UserCenterFormModal>

    <UserCenterUserDetailDrawer
      :open="detailOpen"
      :user="detailUser"
      @close="closeDetail"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, FormField, Input, TableShell } from 'nanocat-ui'
import type { AdminPortalUser, AdminUserGroup, AdminUserUpdatePayload } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import UserCenterUserDetailDrawer from '@/views/user-center/UserCenterUserDetailDrawer.vue'
import {
  formatBalanceYuan,
  formatDateTime,
  parseYuanToCents,
  userStatusMeta,
} from '@/views/user-center/userCenterFormat'

const toast = useToast()

const users = ref<AdminPortalUser[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')

const keyword = ref('')
const appliedQuery = ref('')
const limit = ref(20)
const offset = ref(0)

const groups = ref<AdminUserGroup[]>([])
const groupsError = ref('')

const editOpen = ref(false)
const editingUser = ref<AdminPortalUser | null>(null)
const savingUser = ref(false)
const userForm = reactive({ displayName: '', groupId: '', status: 'active' })

const walletOpen = ref(false)
const walletUser = ref<AdminPortalUser | null>(null)
const savingWallet = ref(false)
const walletForm = reactive({ amountYuan: '', note: '' })

const detailOpen = ref(false)
const detailUser = ref<AdminPortalUser | null>(null)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / Math.max(1, limit.value))))
const page = computed(() => Math.floor(offset.value / Math.max(1, limit.value)) + 1)
const hasNext = computed(() => offset.value + limit.value < total.value)
const footerSummary = computed(() => {
  if (total.value === 0) return '共 0 位用户'
  if (users.value.length === 0) return `共 ${total.value} 位用户`
  const start = offset.value + 1
  const end = Math.min(offset.value + users.value.length, total.value)
  return `共 ${total.value} 位用户 · 当前显示 ${start}–${end}`
})

const emptyTitle = computed(() => {
  if (error.value) return '用户加载失败'
  return appliedQuery.value ? '没有匹配的用户' : '暂无用户'
})
const emptyDescription = computed(() => {
  if (error.value) return error.value
  return appliedQuery.value ? '换一个关键词，或清除搜索后再试。' : '用户通过用户端注册后，会出现在这里。'
})

const groupOptions = computed(() => {
  const options: { value: string; label: string }[] = [{ value: '', label: '未分组' }]
  for (const group of groups.value) {
    options.push({ value: String(group.id), label: `${group.name}（${group.code}）` })
  }
  const editing = editingUser.value
  if (editing?.group_id != null && !groups.value.some(group => group.id === editing.group_id)) {
    options.push({ value: String(editing.group_id), label: editing.group_name || `分组 #${editing.group_id}` })
  }
  return options
})

const statusOptions = computed(() => {
  const options = [
    { value: 'active', label: '正常 (active)' },
    { value: 'disabled', label: '已禁用 (disabled)' },
    { value: 'pending', label: '待验证 (pending)' },
  ]
  const current = userForm.status || 'active'
  if (!options.some(option => option.value === current)) {
    options.push({ value: current, label: current })
  }
  return options
})

const walletPreviewCents = computed(() => parseYuanToCents(walletForm.amountYuan))
const walletPreviewDelta = computed(() => walletPreviewCents.value ?? 0)
const walletPreviewText = computed(() => {
  const raw = walletForm.amountYuan.trim()
  if (!raw) return '—'
  if (walletPreviewCents.value === null) return '金额格式不正确'
  const next = Math.max(0, (walletUser.value?.balance_cents || 0) + walletPreviewCents.value)
  return `${formatBalanceYuan(next)} 元`
})

function groupLabel(user: AdminPortalUser) {
  if (user.group_name) return user.group_name
  if (user.group_id == null) return '未分组'
  const group = groups.value.find(item => item.id === user.group_id)
  return group?.name || `分组 #${user.group_id}`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await userCenterAdminApi.listUsers({
      query: appliedQuery.value,
      limit: limit.value,
      offset: offset.value,
    })
    users.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = errorMessage(err, '用户列表加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

async function loadGroups(showError = false) {
  try {
    groups.value = await userCenterAdminApi.listUserGroups()
    groupsError.value = ''
  } catch (err) {
    groupsError.value = errorMessage(err, '分组列表加载失败')
    if (showError) toast.error(groupsError.value)
  }
}

function reload() {
  return load()
}

function applySearch() {
  appliedQuery.value = keyword.value.trim()
  offset.value = 0
  void load()
}

function clearSearch() {
  keyword.value = ''
  appliedQuery.value = ''
  offset.value = 0
  void load()
}

function onLimitChange(event: Event) {
  const value = Number((event.target as HTMLSelectElement).value)
  if (!Number.isFinite(value) || value <= 0) return
  limit.value = value
  offset.value = 0
  void load()
}

function goPrev() {
  offset.value = Math.max(0, offset.value - limit.value)
  void load()
}

function goNext() {
  if (!hasNext.value) return
  offset.value += limit.value
  void load()
}

function openDetail(user: AdminPortalUser) {
  detailUser.value = user
  detailOpen.value = true
}

function closeDetail() {
  detailOpen.value = false
  detailUser.value = null
}

function openEdit(user: AdminPortalUser) {
  editingUser.value = user
  userForm.displayName = user.display_name || ''
  userForm.groupId = user.group_id == null ? '' : String(user.group_id)
  userForm.status = user.status || 'active'
  editOpen.value = true
  if (groups.value.length === 0) void loadGroups(true)
}

function closeEdit() {
  if (savingUser.value) return
  editOpen.value = false
  editingUser.value = null
}

async function saveUser() {
  const editing = editingUser.value
  if (!editing) return
  const payload: AdminUserUpdatePayload = {}
  const displayName = userForm.displayName.trim()
  if (displayName !== (editing.display_name || '')) payload.display_name = displayName
  const originalGroup = editing.group_id == null ? '' : String(editing.group_id)
  if (userForm.groupId !== originalGroup) {
    payload.group_id = userForm.groupId === '' ? null : Number(userForm.groupId)
  }
  if (userForm.status !== (editing.status || 'active')) payload.status = userForm.status
  if (Object.keys(payload).length === 0) {
    closeEdit()
    return
  }
  savingUser.value = true
  try {
    await userCenterAdminApi.updateUser(editing.id, payload)
    toast.success('用户信息已更新')
    editOpen.value = false
    editingUser.value = null
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '更新用户失败'))
  } finally {
    savingUser.value = false
  }
}

function openWallet(user: AdminPortalUser) {
  walletUser.value = user
  walletForm.amountYuan = ''
  walletForm.note = ''
  walletOpen.value = true
}

function closeWallet() {
  if (savingWallet.value) return
  walletOpen.value = false
  walletUser.value = null
}

async function saveWallet() {
  const user = walletUser.value
  if (!user) return
  const cents = parseYuanToCents(walletForm.amountYuan)
  if (cents === null) {
    toast.error('金额格式不正确：请输入元金额，最多两位小数（例如 0.1 或 -5）')
    return
  }
  if (cents === 0) {
    toast.error('调整金额不能为 0')
    return
  }
  const note = walletForm.note.trim()
  if (!note) {
    toast.error('请填写余额调整备注')
    return
  }
  savingWallet.value = true
  try {
    await userCenterAdminApi.adjustUserWallet(user.id, { amount_cents: cents, note })
    const signed = `${cents > 0 ? '+' : '-'}${formatBalanceYuan(Math.abs(cents))} 元`
    toast.success(`余额已调整（${signed}）`)
    walletOpen.value = false
    walletUser.value = null
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '调整余额失败'))
  } finally {
    savingWallet.value = false
  }
}

onMounted(() => {
  void load()
  void loadGroups()
})
</script>
