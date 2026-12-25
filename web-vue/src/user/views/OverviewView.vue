<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import PageHead from '../components/PageHead.vue'
import { billingApi, errorMessage, growthApi } from '../api'
import { usePortalStore } from '../stores/portal'
import { useUserAuthStore } from '../stores/auth'
import type { CheckinStatus, PortalAnnouncement, Tone, UsageItem } from '../types'
import {
  billingStatusMeta,
  daysRemaining,
  discountText,
  formatDateTime,
  formatMoney,
  formatNumber,
  groupMultiplierText,
  groupName,
  planDisplayName,
  quantityText,
  subscriptionStatusMeta,
} from '../format'
import { toastSuccess } from '../toast'

const portal = usePortalStore()
const auth = useUserAuthStore()

const recent = ref<UsageItem[]>([])
const usageLoading = ref(true)
const usageError = ref('')
const refreshing = ref(false)
const announcements = ref<PortalAnnouncement[]>([])
const checkin = ref<CheckinStatus | null>(null)
const checkinBusy = ref(false)
const checkinError = ref('')

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return '夜深了'
  if (hour < 12) return '早上好'
  if (hour < 18) return '下午好'
  return '晚上好'
})
const displayName = computed(() => auth.user?.display_name?.trim() || auth.user?.email || '')
const firstLoading = computed(() => !portal.summary && portal.loading && !portal.error)
const planName = computed(() => planDisplayName(portal.plan, portal.subscription))
const planDiscount = computed(() => discountText(portal.plan?.discount_bp))
const remainingDays = computed(() => daysRemaining(portal.subscription?.expires_at))
const groupText = computed(() => groupName(portal.group))
const groupRate = computed(() => groupMultiplierText(portal.group))
const subscriptionMeta = computed(() => subscriptionStatusMeta(portal.subscription?.status))
const includedCents = computed(() => Number(portal.plan?.included_cents ?? 0))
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

function announcementTone(tone: string | undefined): Tone {
  if (tone === 'success') return 'success'
  if (tone === 'warning') return 'warning'
  return 'info'
}

async function loadAnnouncements(): Promise<void> {
  try {
    announcements.value = (await growthApi.announcements()).items ?? []
  } catch {
    announcements.value = []
  }
}

async function loadUsage(): Promise<void> {
  usageLoading.value = true
  usageError.value = ''
  try {
    const result = await billingApi.usage(5)
    recent.value = result.items ?? []
  } catch (err) {
    usageError.value = errorMessage(err, '无法加载最近调用')
  } finally {
    usageLoading.value = false
  }
}

async function loadCheckin(): Promise<void> {
  try {
    checkin.value = await growthApi.checkinStatus()
    checkinError.value = ''
  } catch {
    checkin.value = null
  }
}

async function doCheckin(): Promise<void> {
  if (checkinBusy.value) return
  checkinBusy.value = true
  checkinError.value = ''
  try {
    const result = await growthApi.checkin()
    checkin.value = result
    toastSuccess(result.already_checked_in ? '今天已经签到过了' : `签到成功，获得 ${formatMoney(result.reward_cents)}`)
    await portal.refresh()
  } catch (err) {
    checkinError.value = errorMessage(err, '签到失败，请稍后重试')
  } finally {
    checkinBusy.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await Promise.allSettled([portal.refresh(), loadUsage(), loadAnnouncements(), loadCheckin()])
  refreshing.value = false
}

onMounted(() => {
  void refreshAll()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="OVERVIEW" title="概览">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="refreshing ? '正在刷新' : '刷新概览'"
          :title="refreshing ? '正在刷新' : '刷新'"
          :disabled="refreshing"
          :aria-busy="refreshing"
          @click="refreshAll"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/keys" class="up-btn"><UiIcon name="key" :size="15" />创建 API 密钥</RouterLink>
        <RouterLink to="/wallet" class="up-btn up-btn--primary"><UiIcon name="wallet" :size="15" />充值</RouterLink>
      </template>
      {{ greeting }}<template v-if="displayName">，{{ displayName }}</template>。这里是你的账户概览，余额、套餐与最近调用一目了然。
    </PageHead>

    <section v-if="announcements.length" class="up-announcements" aria-label="站点公告">
      <article v-for="item in announcements" :key="item.id" class="up-announce" :class="`up-announce--${announcementTone(item.tone)}`">
        <div class="up-announce__head">
          <ToneBadge :tone="announcementTone(item.tone)" :label="item.pinned ? '置顶公告' : '公告'" />
          <h2 class="up-announce__title">{{ item.title }}</h2>
        </div>
        <p class="up-announce__body">{{ item.body }}</p>
      </article>
    </section>

    <section v-if="checkin?.enabled" class="up-card up-mt16" aria-labelledby="up-checkin-title">
      <div class="up-card__head">
        <div>
          <p class="up-kicker">DAILY CHECK-IN</p>
          <h2 id="up-checkin-title" class="up-card__title">每日签到</h2>
        </div>
        <ToneBadge :tone="checkin.checked_in ? 'success' : 'muted'" :label="checkin.checked_in ? '今日已签到' : '今日未签到'" />
      </div>
      <p class="up-infoblock__text">
        <template v-if="checkin.checked_in">今日已领取 {{ formatMoney(checkin.reward_cents) }}，明天 00:00（北京时间）可再次签到。</template>
        <template v-else>今日签到可随机获得 {{ formatMoney(checkin.reward_min_cents) }}–{{ formatMoney(checkin.reward_max_cents) }} 余额奖励，直接计入可用余额。</template>
      </p>
      <div class="up-profileactions">
        <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="checkinBusy || checkin.checked_in" @click="doCheckin">
          {{ checkinBusy ? '签到中…' : checkin.checked_in ? '今日已签到' : '立即签到' }}
        </button>
      </div>
      <p v-if="checkinError" class="up-alert up-alert--danger" role="alert">{{ checkinError }}</p>
    </section>

    <div v-if="firstLoading" class="up-overview-grid" aria-hidden="true">
      <div class="up-skel up-skel--hero"></div>
      <div class="up-skel up-skel--plan"></div>
    </div>

    <StateBox
      v-else-if="!portal.summary && portal.error"
      tone="error"
      title="无法加载账户概览"
      :message="portal.error"
    >
      <button type="button" class="up-btn up-btn--sm" @click="portal.refresh()">重试</button>
    </StateBox>

    <template v-else-if="portal.summary">
      <div v-if="portal.error" class="up-alert up-alert--warning up-mb16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">
          余额信息可能不是最新：{{ portal.error }}
          <button type="button" class="up-linkbtn" @click="portal.refresh()">重试</button>
        </div>
      </div>

      <div class="up-overview-grid">
        <section class="up-card up-balancecard" aria-labelledby="up-balance-title">
          <div class="up-balancecard__top">
            <div>
              <p class="up-kicker up-kicker--side">WALLET BALANCE</p>
              <h2 id="up-balance-title" class="up-balancecard__amount">{{ formatMoney(portal.balanceCents) }}</h2>
              <p class="up-balancecard__sub">可用余额 · 冻结 {{ formatMoney(portal.heldCents) }}</p>
            </div>
            <span class="up-balancecard__glyph" aria-hidden="true"><UiIcon name="wallet" :size="22" /></span>
          </div>

          <dl class="up-balancecard__stats">
            <div>
              <dt>近 30 天消费</dt>
              <dd>{{ formatMoney(portal.usage.spent_cents_30d) }}</dd>
            </div>
            <div>
              <dt>近 30 天调用</dt>
              <dd>{{ formatNumber(portal.usage.calls_30d) }} 次</dd>
            </div>
            <div>
              <dt>所属分组</dt>
              <dd>{{ groupText }}</dd>
            </div>
          </dl>

          <div class="up-balancecard__foot">
            <span class="up-balancecard__note">{{ groupRate || '按模型价格计费' }}</span>
            <div class="up-balancecard__links">
              <RouterLink to="/usage?tab=ledger" class="up-balancecard__link">
                查看流水 <UiIcon name="arrow-right" :size="14" />
              </RouterLink>
              <RouterLink to="/wallet" class="up-balancecard__cta">
                充值 <UiIcon name="arrow-right" :size="14" />
              </RouterLink>
            </div>
          </div>
        </section>

        <section class="up-card up-plancard" aria-labelledby="up-plan-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">CURRENT PLAN</p>
              <h2 id="up-plan-title" class="up-plancard__name">{{ planName }}</h2>
            </div>
            <ToneBadge
              v-if="portal.subscription"
              :tone="subscriptionMeta.tone"
              :label="subscriptionMeta.label"
            />
          </div>

          <template v-if="portal.subscription || portal.plan">
            <div class="up-plancard__expiry">
              <UiIcon name="clock" :size="14" />
              <span v-if="portal.subscription?.expires_at && remainingDays !== null">
                到期 {{ formatDateTime(portal.subscription.expires_at) }}
                <span aria-hidden="true"> · </span>
                剩余 {{ remainingDays }} 天
              </span>
              <span v-else>有效期以服务端账单为准</span>
            </div>

            <div v-if="planDiscount || includedCents > 0" class="up-plancard__perks">
              <span v-if="planDiscount" class="up-perk">
                <UiIcon name="tag" :size="14" />
                <span>套餐折扣</span>
                <strong>{{ planDiscount }}</strong>
              </span>
              <span v-if="includedCents > 0" class="up-perk">
                <UiIcon name="wallet" :size="14" />
                <span>赠送余额</span>
                <strong>{{ formatMoney(includedCents) }}</strong>
              </span>
            </div>

            <div
              v-if="usedDays !== null && totalDays !== null"
              class="up-progress"
              role="progressbar"
              :aria-valuemin="0"
              :aria-valuemax="totalDays"
              :aria-valuenow="usedDays"
              :aria-label="`套餐周期已用 ${usedDays} 天，共 ${totalDays} 天`"
            >
              <div class="up-progress__track">
                <div class="up-progress__fill" :style="{ width: `${progressPercent}%` }"></div>
              </div>
              <div class="up-progress__meta">
                <span>周期已用 {{ usedDays }} 天</span>
                <span>共 {{ totalDays }} 天</span>
              </div>
            </div>

            <p class="up-plancard__hint">订阅有效期与折扣以服务端账单为准。</p>
          </template>
          <div v-else class="up-plancard__empty">
            <p class="up-plancard__emptytitle">尚未订阅套餐</p>
            <p class="up-plancard__emptytext">当前按模型价格计费。订阅套餐可享折扣与赠送余额。</p>
          </div>

          <div class="up-plancard__foot">
            <RouterLink to="/plans" class="up-btn up-btn--sm up-btn--primary">查看套餐</RouterLink>
            <RouterLink to="/pricing" class="up-link up-link--small">
              价格表 <UiIcon name="arrow-right" :size="13" />
            </RouterLink>
          </div>
        </section>
      </div>

      <section class="up-card up-mt16" aria-labelledby="up-recent-title">
        <div class="up-card__head">
          <div>
            <p class="up-kicker">RECENT USAGE</p>
            <h2 id="up-recent-title" class="up-card__title">近期调用</h2>
          </div>
          <RouterLink to="/usage" class="up-link up-link--small">
            全部调用记录 <UiIcon name="arrow-right" :size="13" />
          </RouterLink>
        </div>

        <div v-if="usageLoading && !recent.length" class="up-skelrows" aria-hidden="true">
          <div v-for="i in 3" :key="i" class="up-skel up-skel--row"></div>
        </div>
        <StateBox v-else-if="usageError" tone="error" title="无法加载调用记录" :message="usageError">
          <button type="button" class="up-btn up-btn--sm" @click="loadUsage">重试</button>
        </StateBox>
        <StateBox
          v-else-if="!recent.length"
          title="还没有调用记录"
          message="创建 API 密钥并开始调用模型后，最近的用量与费用会出现在这里。"
        >
          <RouterLink to="/keys" class="up-btn up-btn--sm up-btn--primary">创建 API 密钥</RouterLink>
        </StateBox>
        <div v-else class="up-tablewrap">
          <table class="up-table">
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">模型</th>
                <th scope="col">用量</th>
                <th scope="col" class="up-num">金额</th>
                <th scope="col">状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(item, index) in recent" :key="item.call_id || index">
                <td data-label="时间" class="up-nowrap">
                  <div class="up-tdvalue">{{ formatDateTime(item.created_at) }}</div>
                </td>
                <td data-label="模型">
                  <div class="up-tdvalue up-cellstack">
                    <span class="up-mono">{{ item.model || '—' }}</span>
                    <span v-if="item.endpoint" class="up-subline">{{ item.endpoint }}</span>
                  </div>
                </td>
                <td data-label="用量" class="up-nowrap">
                  <div class="up-tdvalue">{{ quantityText(item.unit, item.quantity) }}</div>
                </td>
                <td data-label="金额" class="up-num">
                  <div class="up-tdvalue up-mono">{{ formatMoney(item.amount_cents) }}</div>
                </td>
                <td data-label="状态">
                  <div class="up-tdvalue">
                    <ToneBadge
                      :tone="billingStatusMeta(item.status).tone"
                      :label="billingStatusMeta(item.status).label"
                    />
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.up-announcements {
  display: grid;
  gap: 8px;
  margin-bottom: 16px;
}
.up-announce {
  padding: 12px 14px;
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--card));
}
.up-announce--success {
  border-color: hsl(var(--tone-success-border) / 0.5);
}
.up-announce--warning {
  border-color: hsl(var(--tone-warning-border) / 0.6);
}
.up-announce__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.up-announce__title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}
.up-announce__body {
  margin: 8px 0 0;
  white-space: pre-wrap;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  line-height: 1.65;
}
</style>
