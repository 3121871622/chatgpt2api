<template>
  <div class="space-y-4">
    <PanelHeader title="兑换码" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          生成一次性钱包兑换码。用户在用户端钱包输入兑换码后，金额立即进入钱包余额并写入流水；已使用/已停用的兑换码不能再兑换。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="rounded-2xl border border-border bg-card p-4 sm:p-5">
      <p class="text-sm font-medium text-foreground">生成兑换码</p>
      <div class="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5 xl:items-end">
        <label class="text-xs font-medium text-muted-foreground">
          面额（元）
          <Input v-model="form.amountYuan" type="number" min="0.01" step="0.01" block root-class="mt-2 font-mono" placeholder="10" />
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          生成数量（1–100）
          <Input v-model="form.count" type="number" min="1" max="100" block root-class="mt-2 font-mono" />
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          备注名称
          <Input v-model="form.name" block root-class="mt-2" placeholder="例如：双 12 活动" />
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          过期时间（可留空）
          <Input v-model="form.expiresAt" type="datetime-local" block root-class="mt-2" />
        </label>
        <Button size="sm" variant="primary" :disabled="creating" @click="createCodes">
          {{ creating ? '生成中…' : '生成兑换码' }}
        </Button>
      </div>
      <p class="mt-2 text-[11px] leading-4 text-muted-foreground">过期时间只影响尚未使用的兑换码；已兑换金额立即到账。</p>
    </div>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">全部兑换码</p>
        <p class="text-xs text-muted-foreground">共 {{ codes.length }} 个</p>
      </div>
      <div v-if="loading && !codes.length" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载兑换码…</div>
      <div v-else-if="!codes.length" class="px-4 py-8 text-center text-xs text-muted-foreground">还没有兑换码。</div>
      <div v-else class="divide-y divide-border">
        <div v-for="item in codes" :key="item.id" class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <code class="break-all font-mono text-sm font-semibold text-foreground">{{ item.code }}</code>
              <StateBadge v-if="item.used" tone="muted" size="xs" shape="rounded">已使用</StateBadge>
              <StateBadge v-else-if="!item.enabled" tone="warning" size="xs" shape="rounded">已停用</StateBadge>
              <StateBadge v-else-if="isExpired(item.expires_at)" tone="warning" size="xs" shape="rounded">已过期</StateBadge>
              <StateBadge v-else tone="success" size="xs" shape="rounded">可使用</StateBadge>
            </div>
            <p class="mt-1 text-xs text-muted-foreground">
              {{ formatPriceYuan(item.amount_cents) }} 元
              <template v-if="item.name"> · {{ item.name }}</template>
              <template v-if="item.used_by_email"> · 使用者 {{ item.used_by_email }}</template>
              <template v-if="item.expires_at"> · 过期 {{ formatDateTime(item.expires_at) }}</template>
            </p>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <Button
              v-if="!item.used"
              size="xs"
              variant="outline"
              :disabled="busyId === item.id"
              @click="toggleEnabled(item)"
            >{{ item.enabled ? '停用' : '启用' }}</Button>
            <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="busyId === item.id" @click="removeCode(item)">删除</Button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminRedemptionCode } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime, formatPriceYuan, parseYuanToCents } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const loading = ref(false)
const creating = ref(false)
const error = ref('')
const busyId = ref<number | null>(null)
const codes = ref<AdminRedemptionCode[]>([])
const form = reactive({ amountYuan: '10', count: '1', name: '', expiresAt: '' })

function isExpired(value: string | undefined): boolean {
  if (!value) return false
  const parsed = new Date(value.replace(' ', 'T')).getTime()
  return Number.isFinite(parsed) && parsed <= Date.now()
}

function toApiTime(value: string): string {
  return value.trim() ? value.trim().replace('T', ' ') : ''
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    codes.value = await userCenterAdminApi.listRedemptions()
  } catch (err) {
    error.value = errorMessage(err, '兑换码加载失败')
  } finally {
    loading.value = false
  }
}

async function createCodes() {
  if (creating.value) return
  const cents = parseYuanToCents(form.amountYuan)
  const count = Number(form.count)
  if (cents === null || cents <= 0) {
    toast.error('请输入正确的面额（元）')
    return
  }
  if (!Number.isInteger(count) || count < 1 || count > 100) {
    toast.error('生成数量必须在 1 到 100 之间')
    return
  }
  creating.value = true
  try {
    const created = await userCenterAdminApi.createRedemptions({
      amount_cents: cents,
      count,
      name: form.name.trim(),
      expires_at: toApiTime(form.expiresAt),
    })
    toast.success(`已生成 ${created.length} 个兑换码`)
    form.name = ''
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '兑换码生成失败'))
  } finally {
    creating.value = false
  }
}

async function toggleEnabled(item: AdminRedemptionCode) {
  busyId.value = item.id
  try {
    await userCenterAdminApi.setRedemptionEnabled(item.id, !item.enabled)
    toast.success(item.enabled ? '兑换码已停用' : '兑换码已启用')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '兑换码状态更新失败'))
  } finally {
    busyId.value = null
  }
}

async function removeCode(item: AdminRedemptionCode) {
  const confirmed = await confirmDialog.ask({
    title: '删除兑换码',
    message: `确定删除兑换码 ${item.code} 吗？已使用的记录也会被删除（钱包流水保留）。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  busyId.value = item.id
  try {
    await userCenterAdminApi.deleteRedemption(item.id)
    toast.success('兑换码已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除兑换码失败'))
  } finally {
    busyId.value = null
  }
}

onMounted(() => { void load() })
</script>
