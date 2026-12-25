<template>
  <ModalShell
    :open="open"
    aria-label="用户详情"
    :z-index="130"
    :max-width="'min(96vw, 74rem)'"
    close-on-backdrop
    scrollable
    @close="requestClose"
  >
    <ModalHeader
      title="用户详情"
      :subtitle="user?.email || '只读查看用户资产与使用记录'"
      :bordered="false"
      compact
      @close="requestClose"
    />
    <ModalBody class="space-y-4">
      <CalloutBox v-if="error" tone="error" size="sm">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="min-w-0 break-words">{{ error }}</span>
          <Button size="xs" variant="outline" :disabled="loading" @click="load">重试</Button>
        </div>
      </CalloutBox>

      <PageLoadingState
        v-if="loading && !detail"
        compact
        title="正在加载用户详情"
        description="读取用户资产、套餐、密钥、钱包流水、调用账单与充值订单。"
      />

      <template v-if="detail">
        <!-- identity -->
        <div class="rounded-xl border border-border bg-muted/20 px-4 py-3">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <p class="break-words text-base font-semibold text-foreground">{{ detail.user.email || '—' }}</p>
                <StateBadge :tone="userStatusMeta(detail.user.status).tone" size="xs" shape="rounded">
                  {{ userStatusMeta(detail.user.status).label }}
                </StateBadge>
                <StateBadge :tone="detail.user.email_verified_at ? 'success' : 'muted'" size="xs" shape="rounded">
                  {{ detail.user.email_verified_at ? '邮箱已验证' : '邮箱未验证' }}
                </StateBadge>
              </div>
              <p v-if="detail.user.display_name" class="mt-1 text-sm text-foreground">{{ detail.user.display_name }}</p>
              <p class="mt-1 break-all font-mono text-[11px] text-muted-foreground">用户 ID：{{ detail.user.id || '—' }}</p>
            </div>
            <div class="text-right text-[11px] leading-5 text-muted-foreground">
              <p>注册：{{ formatDateTime(detail.user.created_at) }}</p>
              <p>最近登录：{{ formatDateTime(detail.user.last_login_at) }}</p>
              <p v-if="detail.user.email_verified_at">邮箱验证：{{ formatDateTime(detail.user.email_verified_at) }}</p>
            </div>
          </div>
          <div class="mt-3 flex flex-wrap items-center gap-2 text-xs">
            <span class="text-muted-foreground">分组</span>
            <StateBadge tone="info" size="xs" shape="rounded">{{ groupDisplay }}</StateBadge>
            <span v-if="detail.group" class="text-muted-foreground">
              编码 <span class="font-mono">{{ detail.group.code || '—' }}</span>
              · 倍率 {{ formatMultiplier(detail.group.multiplier_bp) }}
            </span>
          </div>
        </div>

        <!-- assets -->
        <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div class="rounded-xl border border-border bg-card px-4 py-3">
            <p class="text-[11px] text-muted-foreground">钱包余额</p>
            <p class="mt-1 font-mono text-lg font-semibold text-foreground">
              {{ formatBalanceYuan(detail.wallet.balance_cents) }}
              <span class="text-xs font-normal text-muted-foreground">元</span>
            </p>
            <p class="mt-1 text-[11px] text-muted-foreground">冻结 {{ formatBalanceYuan(detail.wallet.held_cents) }} 元</p>
          </div>

          <div class="rounded-xl border border-border bg-card px-4 py-3">
            <p class="text-[11px] text-muted-foreground">当前套餐</p>
            <p class="mt-1 break-words text-sm font-semibold text-foreground">{{ planTitle }}</p>
            <template v-if="detail.plan">
              <p class="mt-1 text-[11px] text-muted-foreground">
                折扣 {{ formatMultiplier(detail.plan.discount_bp ?? 10000) }} · 赠送 {{ formatPriceYuan(detail.plan.included_cents ?? 0) }} 元
              </p>
              <p class="mt-0.5 text-[11px] text-muted-foreground">到期：{{ formatDateTime(detail.subscription?.expires_at) }}</p>
            </template>
            <p v-else class="mt-1 text-[11px] text-muted-foreground">当前没有生效套餐或订阅。</p>
          </div>

          <div class="rounded-xl border border-border bg-card px-4 py-3">
            <p class="text-[11px] text-muted-foreground">近 30 天调用</p>
            <p class="mt-1 font-mono text-lg font-semibold text-foreground">
              {{ usage30.calls }}
              <span class="text-xs font-normal text-muted-foreground">次</span>
            </p>
            <p class="mt-1 text-[11px] text-muted-foreground">来自服务端近 30 天汇总统计</p>
          </div>

          <div class="rounded-xl border border-border bg-card px-4 py-3">
            <p class="text-[11px] text-muted-foreground">近 30 天消费</p>
            <p class="mt-1 font-mono text-lg font-semibold text-foreground">
              {{ formatBalanceYuan(usage30.spent) }}
              <span class="text-xs font-normal text-muted-foreground">元</span>
            </p>
            <p class="mt-1 text-[11px] text-muted-foreground">近 30 天调用账单合计</p>
          </div>
        </div>

        <ConsoleSegmentedTabs v-model="activeTab" :options="sectionTabs" aria-label="用户详情分区" />

        <!-- keys -->
        <div v-if="activeTab === 'keys'" class="space-y-2">
          <div v-if="detail.keys.length === 0" class="rounded-xl border border-dashed border-border px-4 py-8 text-center text-xs text-muted-foreground">
            该用户还没有用户端 API 密钥。
          </div>
          <div v-for="key in detail.keys" :key="key.id" class="rounded-xl border border-border bg-card px-4 py-3">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <p class="break-words text-sm font-medium text-foreground">{{ key.name || '未命名密钥' }}</p>
                  <StateBadge :tone="key.enabled !== false ? 'success' : 'muted'" size="xs" shape="rounded">
                    {{ key.enabled !== false ? '已启用' : '已禁用' }}
                  </StateBadge>
                  <StateBadge v-if="key.expires_at && isExpired(key.expires_at)" tone="warning" size="xs" shape="rounded">
                    已过期
                  </StateBadge>
                </div>
                <p class="mt-1 text-[11px] text-muted-foreground">
                  密钥前缀：<span class="font-mono text-foreground">{{ key.key_prefix || '—' }}</span>
                </p>
              </div>
              <div class="flex flex-wrap items-center gap-1.5">
                <Button
                  v-if="key.key_available !== false"
                  size="xs"
                  variant="outline"
                  :disabled="keyBusy === key.id"
                  @click="toggleReveal(key)"
                >
                  {{ keyBusy === key.id ? '读取中...' : (revealedKeys[key.id] ? '隐藏原文' : '查看原文') }}
                </Button>
                <Button v-if="revealedKeys[key.id]" size="xs" variant="outline" @click="copyKey(key)">复制</Button>
              </div>
            </div>
            <p class="mt-1 text-[11px] text-muted-foreground">
              创建 {{ formatDateTime(key.created_at) }} · 最近使用 {{ formatDateTime(key.last_used_at) }}
              · 到期 {{ key.expires_at ? formatDateTime(key.expires_at) : '不过期' }}
            </p>
            <div v-if="revealedKeys[key.id]" class="mt-2 rounded-lg border border-border bg-muted/30 px-3 py-2">
              <p class="text-[11px] text-muted-foreground">密钥原文（按需读取，刷新/关闭后不再保留）：</p>
              <code class="mt-1 block break-all font-mono text-xs text-foreground">{{ revealedKeys[key.id] }}</code>
            </div>
            <p v-else-if="key.key_available === false" class="mt-2 text-[11px] text-muted-foreground">
              该密钥只保存了指纹，无法查看原文；如需查看请重置密钥。
            </p>
            <p v-if="keyErrors[key.id]" class="mt-2 break-words text-xs text-rose-600">{{ keyErrors[key.id] }}</p>
          </div>
        </div>

        <!-- wallet ledger -->
        <div v-else-if="activeTab === 'ledger'" class="space-y-2">
          <div v-if="detail.ledger.length === 0" class="rounded-xl border border-dashed border-border px-4 py-8 text-center text-xs text-muted-foreground">
            暂无钱包流水。
          </div>
          <div v-for="entry in detail.ledger" :key="entry.id" class="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <StateBadge :tone="ledgerKindMeta(entry.kind).tone" size="xs" shape="rounded">{{ ledgerKindMeta(entry.kind).label }}</StateBadge>
                <span class="text-[11px] text-muted-foreground">{{ formatDateTime(entry.created_at) }}</span>
              </div>
              <p v-if="entry.description" class="mt-1 break-words text-xs text-foreground">{{ entry.description }}</p>
              <p class="mt-1 break-all font-mono text-[10px] text-muted-foreground">#{{ entry.id }}{{ ledgerRefSummary(entry) }}</p>
            </div>
            <div class="text-right">
              <p class="whitespace-nowrap font-mono text-sm font-medium" :class="(entry.amount_cents || 0) < 0 ? 'text-rose-600' : 'text-foreground'">
                {{ signedYuan(entry.amount_cents) }}
              </p>
              <p class="mt-0.5 whitespace-nowrap text-[11px] text-muted-foreground">余额 {{ formatBalanceYuan(entry.balance_after_cents) }} 元</p>
            </div>
          </div>
        </div>

        <!-- usage billing records -->
        <div v-else-if="activeTab === 'usage'" class="space-y-2">
          <div v-if="detail.usage.length === 0" class="rounded-xl border border-dashed border-border px-4 py-8 text-center text-xs text-muted-foreground">
            暂无调用账单。
          </div>
          <div v-for="record in detail.usage" :key="record.id" class="rounded-xl border border-border bg-card px-4 py-3">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <p class="break-all font-mono text-xs font-medium text-foreground">{{ record.model || '未知模型' }}</p>
                  <StateBadge :tone="billingStatusMeta(record.status).tone" size="xs" shape="rounded">
                    {{ billingStatusMeta(record.status).label }}
                  </StateBadge>
                </div>
                <p class="mt-1 text-[11px] text-muted-foreground">
                  {{ formatDateTime(record.created_at) }} · 单位 {{ unitLabel(record.unit) }} · 数量 {{ record.quantity ?? 0 }}
                  <span v-if="record.endpoint"> · {{ record.endpoint }}</span>
                </p>
              </div>
              <p class="whitespace-nowrap font-mono text-sm font-medium text-foreground">{{ formatBalanceYuan(record.amount_cents) }} 元</p>
            </div>
            <p v-if="record.description" class="mt-1 break-words text-[11px] text-muted-foreground">{{ record.description }}</p>
            <p v-if="record.call_id" class="mt-0.5 break-all font-mono text-[10px] text-muted-foreground">call_id: {{ record.call_id }}</p>
          </div>
        </div>

        <!-- recharge orders -->
        <div v-else-if="activeTab === 'orders'" class="space-y-2">
          <div v-if="detail.orders.length === 0" class="rounded-xl border border-dashed border-border px-4 py-8 text-center text-xs text-muted-foreground">
            暂无充值订单。
          </div>
          <div v-for="order in detail.orders" :key="String(order.id)" class="rounded-xl border border-border bg-card px-4 py-3">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div class="min-w-0">
                <p class="break-all font-mono text-[11px] font-medium text-foreground">{{ order.id }}</p>
                <p class="mt-1 text-[11px] text-muted-foreground">
                  {{ orderKindLabel(order.kind) }} · 创建 {{ formatDateTime(order.created_at) }}
                  · 支付 {{ order.paid_at ? formatDateTime(order.paid_at) : '—' }}
                </p>
                <p v-if="order.provider" class="mt-0.5 break-all text-[11px] text-muted-foreground">
                  渠道 {{ order.provider }}<template v-if="order.provider_trade_no"> · 流水 {{ order.provider_trade_no }}</template>
                </p>
              </div>
              <div class="flex flex-col items-end gap-1">
                <p class="whitespace-nowrap font-mono text-sm font-medium text-foreground">{{ formatBalanceYuan(order.amount_cents) }} 元</p>
                <StateBadge :tone="orderStatusMeta(order.status).tone" size="xs" shape="rounded">
                  {{ orderStatusMeta(order.status).label }}
                </StateBadge>
              </div>
            </div>
          </div>
        </div>
      </template>
    </ModalBody>
    <ModalFooter :bordered="false">
      <Button size="sm" variant="outline" :disabled="loading" @click="load">
        {{ loading ? '加载中...' : '刷新详情' }}
      </Button>
      <Button size="sm" variant="primary" @click="requestClose">关闭</Button>
    </ModalFooter>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Button, CalloutBox } from 'nanocat-ui'
import type { SegmentedOption } from 'nanocat-ui'
import type {
  AdminPortalUser,
  AdminUserDetail,
  AdminUserDetailKey,
} from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import ConsoleSegmentedTabs from '@/components/ai/ConsoleSegmentedTabs.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import type { BadgeTone } from '@/views/user-center/userCenterFormat'
import {
  PRICE_UNIT_OPTIONS,
  formatBalanceYuan,
  formatDateTime,
  formatMultiplier,
  formatPriceYuan,
  orderKindLabel,
  orderStatusMeta,
  userStatusMeta,
} from '@/views/user-center/userCenterFormat'

const props = defineProps<{
  open: boolean
  user: AdminPortalUser | null
}>()

const emit = defineEmits<{
  close: []
}>()

const LEDGER_KIND_META: Record<string, { label: string; tone: BadgeTone }> = {
  topup: { label: '充值', tone: 'success' },
  adjust: { label: '人工调整', tone: 'info' },
  consume: { label: '消费', tone: 'warning' },
  refund: { label: '退款', tone: 'info' },
  grant: { label: '赠送', tone: 'success' },
  plan: { label: '套餐', tone: 'info' },
  subscription: { label: '订阅', tone: 'info' },
}

const BILLING_STATUS_META: Record<string, { label: string; tone: BadgeTone }> = {
  charged: { label: '已扣费', tone: 'success' },
  pending: { label: '待扣费', tone: 'warning' },
  refunded: { label: '已退款', tone: 'info' },
  released: { label: '已释放', tone: 'muted' },
  failed: { label: '扣费失败', tone: 'danger' },
  skipped: { label: '未扣费', tone: 'muted' },
}

const toast = useToast()

const detail = ref<AdminUserDetail | null>(null)
const loading = ref(false)
const error = ref('')
const activeTab = ref('keys')
const revealedKeys = reactive<Record<string, string>>({})
const keyErrors = reactive<Record<string, string>>({})
const keyBusy = ref('')

const sectionTabs = computed<SegmentedOption[]>(() => {
  const current = detail.value
  return [
    { value: 'keys', label: '密钥', count: current?.keys.length ?? 0 },
    { value: 'ledger', label: '钱包流水', count: current?.ledger.length ?? 0 },
    { value: 'usage', label: '调用账单', count: current?.usage.length ?? 0 },
    { value: 'orders', label: '充值订单', count: current?.orders.length ?? 0 },
  ]
})

const planTitle = computed(() => {
  const current = detail.value
  return current?.plan?.name || current?.subscription?.plan_name || '未订阅套餐'
})

const groupDisplay = computed(() => {
  const current = detail.value
  if (!current) return '—'
  if (current.group) return current.group.name || current.group.code || '分组'
  if (current.user.group_id != null) return `分组 #${current.user.group_id}`
  return '未分组'
})

const usage30 = computed(() => {
  const summary = detail.value?.usage_summary
  if (summary) {
    return { calls: summary.calls_30d, spent: summary.spent_cents_30d }
  }
  return { calls: 0, spent: 0 }
})

function timestampMs(value: unknown): number {
  const raw = String(value ?? '').trim()
  if (!raw) return NaN
  const parsed = new Date(raw).getTime()
  return Number.isNaN(parsed) ? NaN : parsed
}

function isExpired(value: unknown): boolean {
  const stamp = timestampMs(value)
  return Number.isFinite(stamp) && stamp < Date.now()
}

function ledgerKindMeta(kind: string | null | undefined): { label: string; tone: BadgeTone } {
  const normalized = String(kind || '').trim().toLowerCase()
  return LEDGER_KIND_META[normalized] || { label: String(kind || '其他'), tone: 'muted' }
}

function billingStatusMeta(status: string | null | undefined): { label: string; tone: BadgeTone } {
  const normalized = String(status || '').trim().toLowerCase()
  return BILLING_STATUS_META[normalized] || { label: String(status || '未知'), tone: 'muted' }
}

function unitLabel(unit: string | null | undefined): string {
  if (!unit) return '—'
  return PRICE_UNIT_OPTIONS.find(option => option.value === unit)?.suffix || String(unit)
}

function signedYuan(cents: number | null | undefined): string {
  const value = Number(cents) || 0
  const sign = value > 0 ? '+' : (value < 0 ? '-' : '')
  return `${sign}${formatBalanceYuan(Math.abs(value))} 元`
}

function ledgerRefSummary(entry: { ref_type?: string; ref_id?: string }): string {
  const parts = [entry.ref_type, entry.ref_id]
    .map(part => String(part || '').trim())
    .filter(Boolean)
  return parts.length ? ` · ${parts.join(' ')}` : ''
}

function clearReveals() {
  for (const key of Object.keys(revealedKeys)) delete revealedKeys[key]
  for (const key of Object.keys(keyErrors)) delete keyErrors[key]
}

async function load() {
  const userId = props.user?.id
  if (!userId) {
    error.value = '缺少用户 ID，无法加载详情'
    return
  }
  loading.value = true
  error.value = ''
  clearReveals()
  try {
    detail.value = await userCenterAdminApi.getUserDetail(userId)
  } catch (err) {
    error.value = errorMessage(err, '用户详情加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

async function toggleReveal(key: AdminUserDetailKey) {
  if (revealedKeys[key.id]) {
    delete revealedKeys[key.id]
    return
  }
  keyBusy.value = key.id
  keyErrors[key.id] = ''
  try {
    const raw = await userCenterAdminApi.getUserKeySecret(key.id)
    if (!raw) throw new Error('接口未返回密钥原文')
    revealedKeys[key.id] = raw
  } catch (err) {
    const message = errorMessage(err, '读取密钥原文失败')
    keyErrors[key.id] = message
    toast.error(message)
  } finally {
    keyBusy.value = ''
  }
}

async function copyKey(key: AdminUserDetailKey) {
  const raw = revealedKeys[key.id]
  if (!raw) return
  try {
    await navigator.clipboard.writeText(raw)
    toast.success('已复制密钥原文')
  } catch {
    toast.error('复制失败，请手动选择原文复制')
  }
}

function requestClose() {
  clearReveals()
  emit('close')
}

watch(() => props.open, (open) => {
  if (open) {
    activeTab.value = 'keys'
    detail.value = null
    error.value = ''
    void load()
  } else {
    clearReveals()
  }
})
</script>
