<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import PageHead from '../components/PageHead.vue'
import { billingApi, errorMessage, growthApi } from '../api'
import { usePortalStore } from '../stores/portal'
import type { LedgerItem, RechargeOrder, WalletPaymentOptions } from '../types'
import {
  formatDateTime,
  formatMoney,
  formatSignedMoney,
  ledgerKindMeta,
  orderStatusMeta,
  parseYuanToCents,
  safePayUrl,
} from '../format'
import { toastInfo, toastSuccess } from '../toast'

const portal = usePortalStore()

const amountInput = ref('50')
const creating = ref(false)
const topupError = ref('')
const topupNotice = ref('')
const createdOrder = ref<RechargeOrder | null>(null)

const orders = ref<RechargeOrder[]>([])
const ordersLoading = ref(true)
const ordersError = ref('')

const ledger = ref<LedgerItem[]>([])
const ledgerLoading = ref(true)
const ledgerError = ref('')

const refreshing = ref(false)
const paymentOptions = ref<WalletPaymentOptions | null>(null)
const selectedChannel = ref('')
const paymentOptionsError = ref('')
const redemptionCode = ref('')
const redeeming = ref(false)
const redemptionError = ref('')
const redemptionNotice = ref('')

const amountCents = computed(() => parseYuanToCents(amountInput.value))
const createdPayUrl = computed(() => safePayUrl(createdOrder.value?.pay_url))
const quickAmounts = computed(() => {
  if (paymentOptions.value) return (paymentOptions.value.amount_options_cents || []).map((cents) => cents / 100)
  return [10, 20, 50, 100, 200, 500]
})
const paymentAvailable = computed(
  () => paymentOptions.value?.available === true && (paymentOptions.value?.channels?.length ?? 0) > 0,
)
const selectedChannelLabel = computed(() => channelLabel(selectedChannel.value) || selectedChannel.value)

function channelLabel(channel: string): string {
  if (channel === 'alipay') return '支付宝'
  if (channel === 'wxpay') return '微信支付'
  return channel
}

function selectQuick(yuan: number): void {
  amountInput.value = String(yuan)
  topupError.value = ''
}

function hasPayUrl(order: RechargeOrder): boolean {
  return safePayUrl(order.pay_url) !== null
}

function openPay(order: RechargeOrder): void {
  const url = safePayUrl(order.pay_url)
  if (!url) {
    toastInfo('该订单暂未生成在线支付链接，请等待管理员确认或联系站点管理员。')
    return
  }
  window.location.assign(url)
}

async function loadOrders(): Promise<void> {
  ordersLoading.value = true
  ordersError.value = ''
  try {
    const result = await billingApi.orders(20)
    orders.value = result.items ?? []
  } catch (err) {
    ordersError.value = errorMessage(err, '无法加载充值订单')
  } finally {
    ordersLoading.value = false
  }
}

async function loadLedger(): Promise<void> {
  ledgerLoading.value = true
  ledgerError.value = ''
  try {
    const result = await billingApi.ledger(10)
    ledger.value = result.items ?? []
  } catch (err) {
    ledgerError.value = errorMessage(err, '无法加载资金流水')
  } finally {
    ledgerLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await Promise.allSettled([portal.refresh(), loadOrders(), loadLedger(), loadPaymentOptions()])
  refreshing.value = false
}

async function loadPaymentOptions(): Promise<void> {
  paymentOptionsError.value = ''
  try {
    const options = await billingApi.paymentOptions()
    paymentOptions.value = options
    const channels = options.channels || []
    selectedChannel.value = channels.includes(options.default_channel)
      ? options.default_channel
      : (channels[0] || '')
  } catch (err) {
    paymentOptionsError.value = errorMessage(err, '支付方式加载失败')
  }
}

async function redeemCode(): Promise<void> {
  if (redeeming.value) return
  const code = redemptionCode.value.trim()
  redemptionError.value = ''
  redemptionNotice.value = ''
  if (!code) {
    redemptionError.value = '请输入兑换码'
    return
  }
  redeeming.value = true
  try {
    const result = await growthApi.redeem(code)
    redemptionNotice.value = `兑换成功，已到账 ${formatMoney(result.amount_cents)}。`
    redemptionCode.value = ''
    toastSuccess('兑换成功')
    await Promise.allSettled([portal.refresh(), loadLedger()])
  } catch (err) {
    redemptionError.value = errorMessage(err, '兑换失败，请检查兑换码是否正确')
  } finally {
    redeeming.value = false
  }
}

async function createTopup(): Promise<void> {
  if (creating.value) return
  topupError.value = ''
  topupNotice.value = ''
  createdOrder.value = null
  const cents = amountCents.value
  if (cents === null) {
    topupError.value = '请输入正确的充值金额：大于 0，最多两位小数。'
    return
  }
  const minCents = paymentOptions.value?.min_amount_cents || 0
  if (paymentAvailable.value && cents < minCents) {
    topupError.value = `最低充值金额为 ${formatMoney(minCents)}，请重新选择。`
    return
  }
  if (paymentAvailable.value && !selectedChannel.value) {
    topupError.value = '请选择支付方式。'
    return
  }
  creating.value = true
  try {
    const result = await billingApi.topup(cents, paymentAvailable.value ? selectedChannel.value : '')
    const order = result.order
    if (!order) {
      topupError.value = '订单创建失败：服务端未返回订单信息，请稍后重试。'
      return
    }
    createdOrder.value = order
    if (safePayUrl(order.pay_url)) {
      topupNotice.value = `订单 ${order.id} 已创建，请点击「前往支付」完成支付。`
    } else if (result.payment_enabled === false) {
      topupNotice.value = `订单 ${order.id} 已创建为待支付。站点暂未接入在线支付，请联系站点管理员确认到账。`
    } else {
      topupNotice.value = `订单 ${order.id} 已创建，等待支付确认。到账后余额会自动刷新。`
    }
    toastSuccess('充值订单已创建')
    await loadOrders()
    void portal.refresh()
  } catch (err) {
    topupError.value = errorMessage(err, '创建充值订单失败，请稍后重试')
  } finally {
    creating.value = false
  }
}

onMounted(() => {
  void refreshAll()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="WALLET" title="钱包充值">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="refreshing ? '正在刷新' : '刷新钱包'"
          :title="refreshing ? '正在刷新' : '刷新'"
          :disabled="refreshing"
          :aria-busy="refreshing"
          @click="refreshAll"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/usage?tab=ledger" class="up-btn">
          <UiIcon name="receipt" :size="15" />查看流水
        </RouterLink>
      </template>
      查看可用余额与资金流水，创建充值订单。充值到账以服务端支付回调或管理员确认为准，请勿重复提交订单。
    </PageHead>

    <div class="up-wallet-grid">
      <section class="up-card up-balancecard" aria-labelledby="up-wallet-balance-title">
        <p class="up-kicker up-kicker--side">AVAILABLE BALANCE</p>
        <h2 id="up-wallet-balance-title" class="up-balancecard__amount">
          {{ formatMoney(portal.balanceCents) }}
        </h2>
        <p class="up-balancecard__sub">可用余额</p>
        <dl class="up-balancecard__stats">
          <div>
            <dt>冻结金额</dt>
            <dd>{{ formatMoney(portal.heldCents) }}</dd>
          </div>
          <div>
            <dt>近 30 天消费</dt>
            <dd>{{ formatMoney(portal.usage.spent_cents_30d) }}</dd>
          </div>
          <div>
            <dt>近 30 天调用</dt>
            <dd>{{ portal.usage.calls_30d ?? 0 }} 次</dd>
          </div>
        </dl>
        <div class="up-balancecard__foot">
          <span class="up-balancecard__note">余额与冻结金额来自服务端账户快照</span>
          <div class="up-balancecard__links">
            <RouterLink to="/usage?tab=ledger" class="up-balancecard__link">
              全部流水 <UiIcon name="arrow-right" :size="14" />
            </RouterLink>
          </div>
        </div>
      </section>

      <section class="up-card" aria-labelledby="up-topup-title">
        <div class="up-card__head">
          <div>
            <p class="up-kicker">ADD FUNDS</p>
            <h2 id="up-topup-title" class="up-card__title">在线充值</h2>
          </div>
          <span class="up-card__meta">人民币计价</span>
        </div>

        <div v-if="paymentOptionsError" class="up-alert up-alert--warning" role="status">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">支付方式加载失败：{{ paymentOptionsError }}</div>
        </div>
        <div v-else-if="paymentAvailable" class="up-field">
          <span class="up-label">支付方式</span>
          <div class="up-paymethods" role="radiogroup" aria-label="支付方式">
            <button
              v-for="channel in paymentOptions?.channels || []"
              :key="channel"
              type="button"
              role="radio"
              class="up-paymethod"
              :class="{ 'is-active': selectedChannel === channel }"
              :aria-checked="selectedChannel === channel"
              @click="selectedChannel = channel; topupError = ''"
            >
              <span class="up-paymethod__badge">{{ channelLabel(channel).slice(0, 1) }}</span>
              <span>{{ channelLabel(channel) }}</span>
              <UiIcon v-if="selectedChannel === channel" name="circle-check" :size="16" />
            </button>
          </div>
          <p class="up-hint">
            已选：{{ selectedChannelLabel || '未选择' }}；创建订单后将前往第三方支付页面完成付款。
          </p>
        </div>
        <div v-else-if="paymentOptions && !paymentOptions.available" class="up-alert up-alert--info" role="status">
          <UiIcon name="info" :size="16" />
          <div class="up-alert__body">站点暂未开启在线支付，订单会保持「待支付」，请联系站点管理员确认到账。</div>
        </div>
        <div class="up-quickamounts" role="group" aria-label="快捷充值金额">
          <button
            v-for="yuan in quickAmounts"
            :key="yuan"
            type="button"
            class="up-amountchip"
            :class="{ 'is-active': amountCents === yuan * 100 }"
            :aria-pressed="amountCents === yuan * 100"
            @click="selectQuick(yuan)"
          >
            ¥{{ yuan }}
          </button>
        </div>

        <form class="up-topupform" novalidate @submit.prevent="createTopup">
          <div class="up-field">
            <label class="up-label" for="topup-amount">充值金额（元）</label>
            <div class="up-moneyinput">
              <span class="up-moneyinput__prefix" aria-hidden="true">¥</span>
              <input
                id="topup-amount"
                v-model="amountInput"
                class="up-moneyinput__field"
                type="text"
                inputmode="decimal"
                autocomplete="off"
                placeholder="50.00"
                :disabled="creating"
              />
            </div>
            <p class="up-hint">输入大于 0 的金额，最多两位小数；最终入账金额以服务端订单与支付回调为准。</p>
          </div>

          <div v-if="topupError" class="up-alert up-alert--danger" role="alert">
            <UiIcon name="alert" :size="16" />
            <div class="up-alert__body">{{ topupError }}</div>
          </div>

          <div v-if="topupNotice" class="up-alert up-alert--success" role="status">
            <UiIcon name="circle-check" :size="16" />
            <div class="up-alert__body">
              <span>{{ topupNotice }}</span>
              <button v-if="createdOrder && createdPayUrl" type="button" class="up-linkbtn" @click="openPay(createdOrder)">
                前往支付 <UiIcon name="external-link" :size="13" />
              </button>
            </div>
          </div>

          <button
            type="submit"
            class="up-btn up-btn--primary up-btn--lg up-btn--block"
            :disabled="creating || amountCents === null"
          >
            {{ creating ? '正在创建订单…' : '创建充值订单' }}
          </button>
          <p class="up-hint up-topupform__note">
            若站点尚未接入在线支付，订单会保持「待支付」，请联系站点管理员确认到账。
          </p>
        </form>
      </section>
    </div>

    <section class="up-card up-mt16" aria-labelledby="up-redeem-title">
      <div class="up-card__head">
        <div>
          <p class="up-kicker">REDEEM CODE</p>
          <h2 id="up-redeem-title" class="up-card__title">兑换码充值</h2>
        </div>
        <span class="up-card__meta">一次性到账</span>
      </div>
      <form class="up-topupform" novalidate @submit.prevent="redeemCode">
        <div class="up-field">
          <label class="up-label" for="redeem-code">兑换码</label>
          <div class="up-emailcode-row">
            <input
              id="redeem-code"
              v-model="redemptionCode"
              class="up-input up-mono"
              type="text"
              autocomplete="off"
              placeholder="输入兑换码"
              :disabled="redeeming"
            />
            <button type="submit" class="up-btn up-btn--primary" :disabled="redeeming || !redemptionCode.trim()">
              {{ redeeming ? '兑换中…' : '立即兑换' }}
            </button>
          </div>
          <p class="up-hint">兑换金额直接进入钱包余额，可在资金流水中查看；每个兑换码只能使用一次。</p>
        </div>
        <div v-if="redemptionError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ redemptionError }}</div>
        </div>
        <div v-if="redemptionNotice" class="up-alert up-alert--success" role="status">
          <UiIcon name="circle-check" :size="16" />
          <div class="up-alert__body">{{ redemptionNotice }}</div>
        </div>
      </form>
    </section>

    <section class="up-card up-mt16" aria-labelledby="up-orders-title">
      <div class="up-card__head">
        <div>
          <p class="up-kicker">RECHARGE ORDERS</p>
          <h2 id="up-orders-title" class="up-card__title">充值订单</h2>
        </div>
        <span class="up-card__meta">最近 {{ orders.length }} 条</span>
      </div>

      <div v-if="ordersLoading && !orders.length" class="up-skelrows" aria-hidden="true">
        <div v-for="i in 3" :key="i" class="up-skel up-skel--row"></div>
      </div>
      <StateBox v-else-if="ordersError" tone="error" title="无法加载充值订单" :message="ordersError">
        <button type="button" class="up-btn up-btn--sm" @click="loadOrders">重试</button>
      </StateBox>
      <StateBox
        v-else-if="!orders.length"
        title="还没有充值订单"
        message="在上方选择或输入金额并创建充值订单，订单会显示在这里。"
      />
      <div v-else class="up-tablewrap">
        <table class="up-table">
          <thead>
            <tr>
              <th scope="col">订单号</th>
              <th scope="col" class="up-num">金额</th>
              <th scope="col">状态</th>
              <th scope="col">创建时间</th>
              <th scope="col" class="up-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="order in orders" :key="order.id">
              <td data-label="订单号">
                <div class="up-tdvalue">
                  <span class="up-mono up-break" :title="order.id">{{ order.id }}</span>
                </div>
              </td>
              <td data-label="金额" class="up-num">
                <div class="up-tdvalue up-mono">{{ formatMoney(order.amount_cents) }}</div>
              </td>
              <td data-label="状态">
                <div class="up-tdvalue">
                  <ToneBadge
                    :tone="orderStatusMeta(order.status).tone"
                    :label="orderStatusMeta(order.status).label"
                  />
                </div>
              </td>
              <td data-label="创建时间" class="up-nowrap">
                <div class="up-tdvalue">{{ formatDateTime(order.created_at) }}</div>
              </td>
              <td data-label="操作">
                <div class="up-tdvalue up-rowactions">
                  <button
                    v-if="order.status === 'pending' && hasPayUrl(order)"
                    type="button"
                    class="up-btn up-btn--sm up-btn--primary"
                    @click="openPay(order)"
                  >
                    前往支付
                  </button>
                  <span v-else-if="order.status === 'pending'" class="up-hint">等待管理员确认</span>
                  <span v-else class="up-hint">—</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="up-card up-mt16" aria-labelledby="up-ledger-title">
      <div class="up-card__head">
        <div>
          <p class="up-kicker">WALLET LEDGER</p>
          <h2 id="up-ledger-title" class="up-card__title">最近资金流水</h2>
        </div>
        <RouterLink to="/usage?tab=ledger" class="up-link up-link--small">
          全部流水 <UiIcon name="arrow-right" :size="13" />
        </RouterLink>
      </div>

      <div v-if="ledgerLoading && !ledger.length" class="up-skelrows" aria-hidden="true">
        <div v-for="i in 3" :key="i" class="up-skel up-skel--row"></div>
      </div>
      <StateBox v-else-if="ledgerError" tone="error" title="无法加载资金流水" :message="ledgerError">
        <button type="button" class="up-btn up-btn--sm" @click="loadLedger">重试</button>
      </StateBox>
      <StateBox
        v-else-if="!ledger.length"
        title="暂无资金流水"
        message="充值到账、调用扣费、退还与赠送都会以不可变流水记录在这里。"
      />
      <div v-else class="up-tablewrap">
        <table class="up-table">
          <thead>
            <tr>
              <th scope="col">时间</th>
              <th scope="col">类型</th>
              <th scope="col">说明</th>
              <th scope="col" class="up-num">金额</th>
              <th scope="col" class="up-num">余额</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in ledger" :key="item.id">
              <td data-label="时间" class="up-nowrap">
                <div class="up-tdvalue">{{ formatDateTime(item.created_at) }}</div>
              </td>
              <td data-label="类型">
                <div class="up-tdvalue">
                  <ToneBadge
                    :tone="ledgerKindMeta(item.kind).tone"
                    :label="ledgerKindMeta(item.kind).label"
                  />
                </div>
              </td>
              <td data-label="说明">
                <div class="up-tdvalue up-cellwrap">{{ item.description || '—' }}</div>
              </td>
              <td data-label="金额" class="up-num">
                <div
                  class="up-tdvalue up-mono"
                  :class="item.amount_cents < 0 ? 'up-tone-minus' : item.amount_cents > 0 ? 'up-tone-plus' : ''"
                >
                  {{ formatSignedMoney(item.amount_cents) }}
                </div>
              </td>
              <td data-label="余额" class="up-num">
                <div class="up-tdvalue up-mono">{{ formatMoney(item.balance_after_cents) }}</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.up-emailcode-row {
  display: flex;
  gap: 8px;
  align-items: stretch;
}
.up-emailcode-row .up-input {
  min-width: 0;
  flex: 1;
}
.up-emailcode-row .up-btn {
  flex: 0 0 auto;
  white-space: nowrap;
}
.up-paymethods {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.up-paymethod {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 6px 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 10px;
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
.up-paymethod:hover {
  border-color: hsl(var(--primary) / 0.45);
}
.up-paymethod.is-active {
  border-color: hsl(var(--primary));
  box-shadow: 0 0 0 1px hsl(var(--primary));
}
.up-paymethod__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: hsl(var(--primary) / 0.1);
  color: hsl(var(--primary));
  font-size: 11px;
  font-weight: 700;
}
</style>
