<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import AppDialog from '../components/AppDialog.vue'
import PageHead from '../components/PageHead.vue'
import { billingApi, errorCode, errorMessage, errorStatus, withSecondaryVerification } from '../api'
import { usePortalStore } from '../stores/portal'
import type { PortalPlan } from '../types'
import {
  daysRemaining,
  discountText,
  formatDateTime,
  formatMoney,
  planDisplayName,
  subscriptionStatusMeta,
} from '../format'
import { toastSuccess } from '../toast'

const portal = usePortalStore()

const plans = ref<PortalPlan[]>([])
const plansLoading = ref(true)
const plansError = ref('')
const refreshing = ref(false)

const target = ref<PortalPlan | null>(null)
const subscribing = ref(false)
const subscribeError = ref('')
const needsTopup = ref(false)

const sortedPlans = computed(() =>
  [...plans.value].sort((a, b) => {
    const aDisabled = a.enabled === false ? 1 : 0
    const bDisabled = b.enabled === false ? 1 : 0
    if (aDisabled !== bDisabled) return aDisabled - bDisabled
    if (a.price_cents !== b.price_cents) return a.price_cents - b.price_cents
    return a.id - b.id
  }),
)
const planName = computed(() => planDisplayName(portal.plan, portal.subscription))
const subscriptionMeta = computed(() => subscriptionStatusMeta(portal.subscription?.status))
const remainingDays = computed(() => daysRemaining(portal.subscription?.expires_at))
const currentPlanId = computed(() => portal.subscription?.plan_id ?? null)
const dialogOpen = computed(() => target.value !== null)
const totalDays = computed(() => {
  const value = Number(portal.plan?.duration_days)
  return Number.isFinite(value) && value > 0 ? value : null
})
const usedDays = computed(() => {
  if (totalDays.value === null || remainingDays.value === null) return null
  return Math.max(0, Math.min(totalDays.value, totalDays.value - remainingDays.value))
})
const progressPercent = computed(() => {
  if (totalDays.value === null || usedDays.value === null) return 0
  return Math.min(100, Math.max(0, Math.round((usedDays.value / totalDays.value) * 100)))
})

function isCurrent(plan: PortalPlan): boolean {
  if (currentPlanId.value === null || currentPlanId.value === undefined) return false
  return String(plan.id) === String(currentPlanId.value)
}

async function loadPlans(): Promise<void> {
  plansLoading.value = true
  plansError.value = ''
  try {
    const result = await billingApi.plans()
    plans.value = result.items ?? []
  } catch (err) {
    plansError.value = errorMessage(err, '无法加载套餐')
  } finally {
    plansLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await Promise.allSettled([portal.refresh(), loadPlans()])
  refreshing.value = false
}

function askSubscribe(plan: PortalPlan): void {
  if (plan.enabled === false || subscribing.value) return
  target.value = plan
  subscribeError.value = ''
  needsTopup.value = false
}

function closeSubscribe(): void {
  if (subscribing.value) return
  target.value = null
  subscribeError.value = ''
  needsTopup.value = false
}

async function confirmSubscribe(): Promise<void> {
  const plan = target.value
  if (!plan || subscribing.value) return
  subscribing.value = true
  subscribeError.value = ''
  needsTopup.value = false
  try {
    const result = await withSecondaryVerification((token) => billingApi.subscribeWithSecurity(plan.id, token))
    const expiry = result.subscription?.expires_at
    toastSuccess(expiry ? `订阅成功，有效期至 ${formatDateTime(expiry)}` : `已订阅「${plan.name}」`)
    target.value = null
    await portal.refresh()
  } catch (err) {
    subscribeError.value = errorMessage(err, '订阅失败，请稍后重试')
    needsTopup.value = errorStatus(err) === 402 || errorCode(err) === 'insufficient_balance'
  } finally {
    subscribing.value = false
  }
}

onMounted(() => {
  void refreshAll()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="PLANS" title="套餐订阅">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="refreshing ? '正在刷新' : '刷新套餐'"
          :title="refreshing ? '正在刷新' : '刷新'"
          :disabled="refreshing"
          :aria-busy="refreshing"
          @click="refreshAll"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/pricing" class="up-btn"><UiIcon name="tag" :size="15" />查看模型价格</RouterLink>
        <RouterLink to="/wallet" class="up-btn up-btn--primary"><UiIcon name="wallet" :size="15" />充值</RouterLink>
      </template>
      套餐按周期一次性支付，费用从钱包余额扣除；生效中的订阅可继续购买以顺延有效期，具体规则以服务端账单为准。
    </PageHead>

    <section class="up-card up-subcard" aria-labelledby="up-sub-title">
      <div class="up-card__head">
        <div>
          <p class="up-kicker">YOUR SUBSCRIPTION</p>
          <h2 id="up-sub-title" class="up-card__title">当前订阅</h2>
        </div>
        <ToneBadge
          v-if="portal.subscription"
          :tone="subscriptionMeta.tone"
          :label="subscriptionMeta.label"
        />
      </div>

      <div v-if="portal.subscription || portal.plan" class="up-subcard__body">
        <div class="up-subcard__main">
          <p class="up-subcard__name">{{ planName }}</p>
          <p class="up-subcard__meta">
            <template v-if="portal.subscription?.expires_at">
              到期时间 {{ formatDateTime(portal.subscription.expires_at) }}
            </template>
            <template v-if="remainingDays !== null"> · 剩余 {{ remainingDays }} 天</template>
          </p>
        </div>
        <dl class="up-subcard__facts">
          <div v-if="discountText(portal.plan?.discount_bp)">
            <dt>套餐折扣</dt>
            <dd>{{ discountText(portal.plan?.discount_bp) }}</dd>
          </div>
          <div v-if="(portal.plan?.included_cents ?? 0) > 0">
            <dt>赠送余额</dt>
            <dd>{{ formatMoney(portal.plan?.included_cents) }}</dd>
          </div>
          <div>
            <dt>钱包余额</dt>
            <dd>{{ formatMoney(portal.balanceCents) }}</dd>
          </div>
        </dl>
      </div>
      <p v-else class="up-subcard__empty">
        尚未订阅套餐。当前按模型价格计费，可在下方选择适合的套餐，订阅后按套餐折扣与权益计费。
      </p>

      <div
        v-if="usedDays !== null && totalDays !== null"
        class="up-progress up-subcard__progress"
        role="progressbar"
        :aria-valuemin="0"
        :aria-valuemax="totalDays"
        :aria-valuenow="usedDays"
        :aria-label="`当前套餐周期已用 ${usedDays} 天，共 ${totalDays} 天`"
      >
        <div class="up-progress__track">
          <div class="up-progress__fill" :style="{ width: `${progressPercent}%` }"></div>
        </div>
        <div class="up-progress__meta">
          <span>当前周期已用 {{ usedDays }} 天</span>
          <span>共 {{ totalDays }} 天 · 剩余 {{ remainingDays }} 天</span>
        </div>
      </div>
    </section>

    <div class="up-sectionhead">
      <div>
        <p class="up-kicker">PLANS</p>
        <h2 class="up-sectionhead__title">可选套餐</h2>
      </div>
      <span class="up-sectionhead__meta">共 {{ sortedPlans.length }} 个套餐</span>
    </div>

    <div v-if="plansLoading && !plans.length" class="up-plangrid" aria-hidden="true">
      <div v-for="i in 3" :key="i" class="up-skel up-skel--plan"></div>
    </div>
    <StateBox v-else-if="plansError" tone="error" title="无法加载套餐" :message="plansError">
      <button type="button" class="up-btn up-btn--sm" @click="loadPlans">重试</button>
    </StateBox>
    <StateBox
      v-else-if="!sortedPlans.length"
      title="暂无可用套餐"
      message="站点尚未配置套餐，当前仍会按模型价格计量计费。"
    >
      <RouterLink to="/pricing" class="up-btn up-btn--sm">查看模型价格</RouterLink>
    </StateBox>
    <div v-else class="up-plangrid">
      <article
        v-for="plan in sortedPlans"
        :key="plan.id"
        class="up-plan"
        :class="{ 'is-current': isCurrent(plan), 'is-disabled': plan.enabled === false }"
      >
        <div class="up-plan__top">
          <div class="up-plan__names">
            <p v-if="plan.code" class="up-plan__code">{{ plan.code }}</p>
            <h3 class="up-plan__name">{{ plan.name }}</h3>
          </div>
          <ToneBadge v-if="isCurrent(plan)" tone="success" label="当前套餐" />
          <ToneBadge v-else-if="plan.enabled === false" tone="muted" label="已下架" />
        </div>

        <p class="up-plan__desc">{{ plan.description || '按周期订阅，享受套餐折扣与赠送余额。' }}</p>

        <div class="up-plan__pricing">
          <span class="up-plan__price">{{ plan.price_cents > 0 ? formatMoney(plan.price_cents) : '免费' }}</span>
          <span class="up-plan__per">/ {{ plan.duration_days }} 天</span>
          <span v-if="discountText(plan.discount_bp)" class="up-plan__discount">
            {{ discountText(plan.discount_bp) }}
          </span>
        </div>

        <ul class="up-plan__features">
          <li><UiIcon name="clock" :size="14" />有效期 {{ plan.duration_days }} 天</li>
          <li v-if="discountText(plan.discount_bp)">
            <UiIcon name="tag" :size="14" />模型调用享 {{ discountText(plan.discount_bp) }} 折扣
          </li>
          <li v-else><UiIcon name="tag" :size="14" />模型调用按原价计费</li>
          <li v-if="(plan.included_cents ?? 0) > 0">
            <UiIcon name="wallet" :size="14" />赠送 {{ formatMoney(plan.included_cents) }} 钱包余额
          </li>
        </ul>

        <button
          type="button"
          class="up-btn up-plan__cta"
          :class="{ 'up-btn--primary': plan.enabled !== false }"
          :disabled="plan.enabled === false || subscribing"
          @click="askSubscribe(plan)"
        >
          {{ plan.enabled === false ? '已下架' : isCurrent(plan) ? '续费套餐' : '订阅套餐' }}
        </button>
      </article>
    </div>

    <AppDialog
      :open="dialogOpen"
      title="确认订阅套餐"
      eyebrow="SUBSCRIPTION"
      width="460px"
      :closable="!subscribing"
      @close="closeSubscribe"
    >
      <template v-if="target">
        <div class="up-confirm">
          <div class="up-confirm__row">
            <span>套餐</span>
            <strong>{{ target.name }}</strong>
          </div>
          <div class="up-confirm__row">
            <span>订阅时长</span>
            <strong>{{ target.duration_days }} 天</strong>
          </div>
          <div v-if="discountText(target.discount_bp)" class="up-confirm__row">
            <span>套餐折扣</span>
            <strong>{{ discountText(target.discount_bp) }}</strong>
          </div>
          <div v-if="(target.included_cents ?? 0) > 0" class="up-confirm__row">
            <span>赠送余额</span>
            <strong>{{ formatMoney(target.included_cents) }}</strong>
          </div>
          <div class="up-confirm__row up-confirm__row--total">
            <span>本次支付</span>
            <strong>{{ formatMoney(target.price_cents) }}</strong>
          </div>
        </div>

        <p class="up-confirm__note">
          费用将立即从钱包余额扣除（当前可用 {{ formatMoney(portal.balanceCents) }}）。如果当前已有生效订阅，到期时间按服务端规则顺延。
        </p>

        <div v-if="subscribeError" class="up-alert up-alert--danger up-mt12" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">
            <span>{{ subscribeError }}</span>
            <RouterLink v-if="needsTopup" to="/wallet" class="up-linkbtn" @click="closeSubscribe">
              去充值 <UiIcon name="arrow-right" :size="13" />
            </RouterLink>
          </div>
        </div>
      </template>

      <template #footer>
        <button type="button" class="up-btn" :disabled="subscribing" @click="closeSubscribe">取消</button>
        <button
          type="button"
          class="up-btn up-btn--primary"
          :disabled="subscribing || !target || target.enabled === false"
          @click="confirmSubscribe"
        >
          {{ subscribing ? '正在订阅…' : target ? `确认订阅 · ${formatMoney(target.price_cents)}` : '确认订阅' }}
        </button>
      </template>
    </AppDialog>
  </div>
</template>
