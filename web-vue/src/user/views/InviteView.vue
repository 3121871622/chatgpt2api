<template>
  <div class="up-view up-inviteview">
    <PageHead eyebrow="REFERRAL REWARDS" title="邀请新人">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="loading ? '正在刷新' : '刷新邀请信息'"
          :title="loading ? '正在刷新' : '刷新'"
          :disabled="loading"
          @click="load"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
      </template>
      邀请好友加入，双方按规则获得余额奖励；可在管理端用户端设置中开启或调整奖励。
    </PageHead>

    <StateBox v-if="loading && !data" title="正在加载邀请信息" message="正在读取邀请码与邀请记录。" tone="muted">
      <div class="up-skelrows" aria-hidden="true"><div class="up-skel up-skel--row"></div></div>
    </StateBox>
    <StateBox v-else-if="error && !data" tone="error" title="邀请信息加载失败" :message="error">
      <button type="button" class="up-btn up-btn--sm" @click="load">重试</button>
    </StateBox>
    <template v-else-if="data">
      <div v-if="error" class="up-alert up-alert--warning up-mb16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">邀请信息可能不是最新：{{ error }} <button type="button" class="up-linkbtn" @click="load">重试</button></div>
      </div>
      <div v-if="!data.enabled" class="up-alert up-alert--warning up-mb16" role="status">
        <UiIcon name="info" :size="16" />
        <div class="up-alert__body">站点当前未开启邀请新人活动。管理员开启后，邀请链接就会生效并开始累计邀请与奖励。</div>
      </div>

      <section class="up-invitehero">
        <div class="up-invitehero__copy">
          <p class="up-kicker">INVITE FRIENDS</p>
          <h2>邀请好友，一起领取奖励</h2>
          <p>
            好友使用你的专属邀请码注册成功后，你将获得
            <strong>{{ formatMoney(data.reward_inviter_cents) }}</strong>，新用户可获得
            <strong>{{ formatMoney(data.reward_invitee_cents) }}</strong> 余额奖励。
          </p>
          <div class="up-invitehero__perks">
            <span><UiIcon name="sparkles" :size="14" />专属邀请码</span>
            <span><UiIcon name="users" :size="14" />注册即绑定</span>
            <span><UiIcon name="wallet" :size="14" />奖励自动入账</span>
          </div>
        </div>
        <div class="up-invitehero__code">
          <p class="up-invitehero__codelabel">我的邀请码</p>
          <strong class="up-invitecode">{{ data.code }}</strong>
          <button type="button" class="up-btn up-btn--sm" @click="copyCode">
            <UiIcon name="copy" :size="14" />复制邀请码
          </button>
          <div class="up-invitehero__linkrow">
            <label class="up-invitehero__codelabel" for="invite-link">邀请链接</label>
            <div class="up-invitelink">
              <input id="invite-link" class="up-input up-mono" :value="inviteLink" readonly aria-label="邀请注册链接" />
              <button type="button" class="up-btn up-btn--sm up-btn--primary" @click="copyLink">
                <UiIcon name="copy" :size="14" />复制链接
              </button>
            </div>
          </div>
        </div>
      </section>

      <div class="up-invitestats">
        <article class="up-card up-invitestat"><p class="up-kicker">INVITED</p><p class="up-invitestat__value">{{ formatNumber(data.invited_count) }}</p><p>已邀请人数</p></article>
        <article class="up-card up-invitestat"><p class="up-kicker">REWARDED</p><p class="up-invitestat__value">{{ formatNumber(data.rewarded_count) }}</p><p>已发放奖励人数</p></article>
        <article class="up-card up-invitestat"><p class="up-kicker">PENDING</p><p class="up-invitestat__value">{{ formatNumber(data.pending_count) }}</p><p>待发放人数</p></article>
        <article class="up-card up-invitestat"><p class="up-kicker">TOTAL REWARD</p><p class="up-invitestat__value">{{ formatMoney(data.total_reward_cents) }}</p><p>累计邀请奖励</p></article>
      </div>

      <section class="up-card up-card--flush">
        <div class="up-card__head up-invitehead">
          <div>
            <p class="up-kicker">MY INVITATIONS</p>
            <h2 class="up-card__title">我的邀请</h2>
          </div>
          <span class="up-card__meta">最多展示最近 100 条</span>
        </div>
        <StateBox v-if="!data.items.length" title="还没有邀请记录" message="复制上方邀请链接发给好友，好友通过链接注册后会显示在这里。" tone="muted" />
        <div v-else class="up-tablewrap up-tablewrap--plain">
          <table class="up-table">
            <thead>
              <tr><th scope="col">被邀请人</th><th scope="col">注册时间</th><th scope="col">状态</th><th scope="col" class="up-num">我的奖励</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in data.items" :key="item.id">
                <td data-label="被邀请人">
                  <div class="up-tdvalue">
                    <span class="up-mono">{{ item.invitee_label }}</span>
                    <span v-if="item.invitee_display_name" class="up-invitedisplay"> · {{ item.invitee_display_name }}</span>
                  </div>
                </td>
                <td data-label="注册时间"><div class="up-tdvalue up-nowrap">{{ formatDateTime(item.created_at) }}</div></td>
                <td data-label="状态">
                  <div class="up-tdvalue"><ToneBadge :tone="statusMeta(item.status).tone" :label="statusMeta(item.status).label" /></div>
                </td>
                <td data-label="我的奖励" class="up-num"><div class="up-tdvalue up-mono">{{ formatMoney(item.reward_inviter_cents) }}</div></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import StateBox from '../components/StateBox.vue'
import ToneBadge from '../components/ToneBadge.vue'
import { errorMessage, referralApi } from '../api'
import { copyText } from '../clipboard'
import { formatDateTime, formatMoney, formatNumber } from '../format'
import { toastError, toastSuccess } from '../toast'
import type { ReferralCenter } from '../types'

const data = ref<ReferralCenter | null>(null)
const loading = ref(true)
const error = ref('')

const inviteLink = computed(() => {
  const code = data.value?.code
  if (!code) return ''
  const path = window.location.pathname.replace(/\/+$/, '') || ''
  return `${window.location.origin}${path}/#/register?ref=${encodeURIComponent(code)}`
})

function statusMeta(status: string): { label: string; tone: 'success' | 'warning' | 'info' | 'muted' } {
  if (status === 'rewarded') return { label: '已发放', tone: 'success' }
  if (status === 'pending') return { label: '待发放', tone: 'warning' }
  if (status === 'registered') return { label: '已注册', tone: 'info' }
  return { label: status || '—', tone: 'muted' }
}

async function load(): Promise<void> {
  loading.value = true
  try {
    data.value = await referralApi.center()
    error.value = ''
  } catch (err) {
    error.value = errorMessage(err, '邀请信息加载失败')
  } finally {
    loading.value = false
  }
}

async function copyCode(): Promise<void> {
  if (!data.value?.code) return
  if (await copyText(data.value.code)) toastSuccess('邀请码已复制')
  else toastError('复制失败，请手动选择邀请码')
}

async function copyLink(): Promise<void> {
  if (!inviteLink.value) return
  if (await copyText(inviteLink.value)) toastSuccess('邀请链接已复制')
  else toastError('复制失败，请手动选择邀请链接')
}

onMounted(() => { void load() })
</script>

<style scoped>
.up-invitehero {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
  gap: 20px;
  margin-bottom: 12px;
  padding: 24px;
  border: 1px solid hsl(var(--border));
  border-radius: 16px;
  background:
    radial-gradient(circle at 5% 15%, hsl(var(--primary) / 0.14), transparent 45%),
    linear-gradient(135deg, hsl(var(--card)), hsl(var(--background)));
}
.up-invitehero__copy h2 { margin: 4px 0 8px; font-size: 24px; line-height: 1.25; letter-spacing: -0.02em; }
.up-invitehero__copy > p:last-child { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.75; }
.up-invitehero__copy strong { color: hsl(var(--foreground)); font-family: var(--font-mono); }
.up-invitehero__perks { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 16px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-invitehero__perks span { display: inline-flex; align-items: center; gap: 5px; }
.up-invitehero__code { min-width: 0; padding: 16px; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card) / 0.8); }
.up-invitehero__codelabel { margin: 0 0 5px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-invitecode { display: block; margin-bottom: 10px; color: hsl(var(--foreground)); font-family: var(--font-mono); font-size: 30px; font-weight: 600; letter-spacing: 0.12em; }
.up-invitehero__linkrow { margin-top: 14px; }
.up-invitelink { display: flex; gap: 6px; align-items: stretch; }
.up-invitelink .up-input { min-width: 0; flex: 1 1 auto; font-size: 11px; }
.up-invitelink .up-btn { flex: none; white-space: nowrap; }
.up-invitestats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
.up-invitestat { padding: 14px 16px; }
.up-invitestat__value { margin: 3px 0 2px; color: hsl(var(--foreground)); font-family: var(--font-mono); font-size: 22px; font-weight: 600; }
.up-invitestat > p:last-child { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-invitehead { padding: 16px 16px 8px; }
.up-invitedisplay { color: hsl(var(--muted-foreground)); }
@media (max-width: 900px) {
  .up-invitehero { grid-template-columns: 1fr; }
  .up-invitestats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 540px) {
  .up-invitehero { padding: 16px; }
  .up-invitecode { font-size: 24px; }
  .up-invitehero__copy h2 { font-size: 21px; }
  .up-invitelink { flex-direction: column; }
  .up-invitestats { grid-template-columns: 1fr 1fr; }
}
</style>
