<template>
  <div class="space-y-4">
    <PanelHeader title="充值订单" align="start">
      <template #copy>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">
          查看余额充值 / 套餐购买订单。手动「标记已支付」用于易支付未回调或线下收款的兜底，标记后按业务规则为用户入账；重复标记由后端幂等处理。
        </p>
      </template>
      <template #actions>
        <select
          :value="statusFilter"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="订单状态筛选"
          @change="onStatusChange($event)"
        >
          <option v-for="option in statusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <select
          :value="limit"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="订单显示条数"
          @change="onLimitChange($event)"
        >
          <option v-for="size in [20, 50, 100, 200]" :key="size" :value="size">最近 {{ size }} 条</option>
        </select>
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
      :loading="loading && orders.length === 0"
      loading-title="正在加载充值订单"
      loading-description="读取充值订单与支付状态。"
      :show-empty="!loading && orders.length === 0"
      :empty-colspan="8"
      :empty-title="emptyTitle"
      :empty-description="emptyDescription"
      table-class="w-full min-w-[1180px] text-left text-sm"
      head-class="normal-case tracking-normal"
    >
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">订单</th>
          <th class="py-3 pr-4">用户</th>
          <th class="py-3 pr-4">类型</th>
          <th class="py-3 pr-4 text-right">金额</th>
          <th class="py-3 pr-4">状态</th>
          <th class="py-3 pr-4">创建时间</th>
          <th class="py-3 pr-4">支付时间</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="order in orders" :key="String(order.id)" class="border-t border-border">
        <td class="py-3 pl-4 pr-4 align-top">
          <p class="break-all font-mono text-[11px] font-medium text-foreground">{{ order.id }}</p>
          <p class="mt-1 text-[11px] text-muted-foreground">
            渠道：{{ order.provider || '—' }}
            <span v-if="order.provider_trade_no" class="block break-all">流水：{{ order.provider_trade_no }}</span>
          </p>
        </td>
        <td class="py-3 pr-4 align-top">
          <p class="break-words text-xs text-foreground">{{ order.user_email || '—' }}</p>
          <p v-if="order.user_id" class="mt-0.5 break-all font-mono text-[11px] text-muted-foreground">{{ order.user_id }}</p>
        </td>
        <td class="py-3 pr-4 align-top text-xs">
          <p class="text-foreground">{{ orderKindLabel(order.kind) }}</p>
          <p v-if="order.plan_id != null" class="mt-0.5 text-[11px] text-muted-foreground">套餐 #{{ order.plan_id }}</p>
        </td>
        <td class="whitespace-nowrap py-3 pr-4 text-right align-top">
          <span class="font-mono font-medium text-foreground">{{ formatBalanceYuan(order.amount_cents) }}</span>
          <span class="ml-1 text-xs text-muted-foreground">元</span>
        </td>
        <td class="py-3 pr-4 align-top">
          <StateBadge :tone="orderStatusMeta(order.status).tone" size="xs" shape="rounded">
            {{ orderStatusMeta(order.status).label }}
          </StateBadge>
        </td>
        <td class="py-3 pr-4 align-top text-xs text-muted-foreground">{{ formatDateTime(order.created_at) }}</td>
        <td class="py-3 pr-4 align-top text-xs text-muted-foreground">{{ formatDateTime(order.paid_at) }}</td>
        <td class="py-3 pl-4 pr-4 align-top text-right">
          <Button
            v-if="order.status === 'pending'"
            size="xs"
            variant="primary"
            :disabled="markBusy === String(order.id)"
            @click="markPaid(order)"
          >
            {{ markBusy === String(order.id) ? '提交中...' : '标记已支付' }}
          </Button>
          <span v-else class="text-xs text-muted-foreground">—</span>
        </td>
      </tr>

      <template #footer>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
          <span>{{ filterSummary }}</span>
          <span>最多显示最近 {{ limit }} 条</span>
        </div>
      </template>
    </TableShell>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox, TableShell } from 'nanocat-ui'
import type { AdminRechargeOrder } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import {
  formatBalanceYuan,
  formatDateTime,
  orderKindLabel,
  orderStatusMeta,
  orderStatusOptions,
} from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const statusOptions = orderStatusOptions()

const orders = ref<AdminRechargeOrder[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')
const statusFilter = ref('')
const limit = ref(50)
const markBusy = ref('')

const emptyTitle = computed(() => {
  if (error.value) return '订单加载失败'
  return statusFilter.value ? '该状态下没有订单' : '暂无充值订单'
})
const emptyDescription = computed(() => {
  if (error.value) return error.value
  return statusFilter.value ? '切换状态筛选或刷新后再试。' : '用户发起充值或套餐订单后，会出现在这里。'
})
const filterSummary = computed(() => {
  if (total.value === 0) return '共 0 笔订单'
  if (orders.value.length < total.value) return `筛选共 ${total.value} 笔 · 当前显示 ${orders.value.length} 笔`
  return `共 ${total.value} 笔订单`
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await userCenterAdminApi.listRechargeOrders({
      status: statusFilter.value,
      limit: limit.value,
    })
    orders.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = errorMessage(err, '充值订单加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() {
  return load()
}

function onStatusChange(event: Event) {
  statusFilter.value = (event.target as HTMLSelectElement).value
  void load()
}

function onLimitChange(event: Event) {
  const value = Number((event.target as HTMLSelectElement).value)
  if (!Number.isFinite(value) || value <= 0) return
  limit.value = value
  void load()
}

async function markPaid(order: AdminRechargeOrder) {
  if (order.status !== 'pending') return
  const amount = `${formatBalanceYuan(order.amount_cents)} 元`
  const who = order.user_email || order.user_id || '未知用户'
  const confirmed = await confirmDialog.ask({
    title: '手动标记订单已支付',
    message: `确认把订单 ${order.id}（${amount}，${who}）标记为已支付吗？该操作会按业务规则为用户入账，请先确认已收到款项。`,
    confirmText: '标记已支付',
    cancelText: '取消',
  })
  if (!confirmed) return
  const key = String(order.id)
  markBusy.value = key
  try {
    await userCenterAdminApi.markRechargeOrderPaid(order.id)
    toast.success('订单已标记为已支付')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '标记订单已支付失败'))
  } finally {
    markBusy.value = ''
  }
}

onMounted(() => {
  void load()
})
</script>
