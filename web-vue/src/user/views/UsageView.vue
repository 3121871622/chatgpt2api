<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import PageHead from '../components/PageHead.vue'
import { billingApi, errorMessage } from '../api'
import { usePortalStore } from '../stores/portal'
import type { LedgerItem, UsageItem } from '../types'
import {
  billingStatusMeta,
  formatDateTime,
  formatDurationMs,
  formatMoney,
  formatNumber,
  formatSignedMoney,
  ledgerKindMeta,
  quantityText,
} from '../format'

type Tab = 'calls' | 'ledger'

const route = useRoute()
const router = useRouter()
const portal = usePortalStore()

const tab = ref<Tab>(route.query.tab === 'ledger' ? 'ledger' : 'calls')

const usage = ref<UsageItem[]>([])
const usageLoading = ref(false)
const usageError = ref('')
const usageLoaded = ref(false)
const expandedUsage = ref<Record<string, boolean>>({})

const ledger = ref<LedgerItem[]>([])
const ledgerLoading = ref(false)
const ledgerError = ref('')
const ledgerLoaded = ref(false)

const activeLoading = computed(() => (tab.value === 'calls' ? usageLoading.value : ledgerLoading.value))

function usageOutcomeMeta(item: UsageItem): { label: string; tone: 'success' | 'warning' | 'danger' | 'info' | 'muted' } {
  switch (item.outcome) {
    case 'success':
      return { label: item.outcome_label || '成功', tone: 'success' }
    case 'partial_success':
      return { label: item.outcome_label || '部分成功', tone: 'warning' }
    case 'text_review':
      return { label: item.outcome_label || '文本提示', tone: 'info' }
    case 'failed':
      return { label: item.outcome_label || '失败', tone: 'danger' }
    case 'rate_limited':
      return { label: item.outcome_label || '限流', tone: 'warning' }
    default:
      return { label: item.outcome_label || '—', tone: 'muted' }
  }
}

function usageDetailKey(item: UsageItem, index: number): string {
  return item.call_id || `usage-row-${index}`
}

function toggleUsageDetail(key: string): void {
  expandedUsage.value = { ...expandedUsage.value, [key]: !expandedUsage.value[key] }
}

function hasUsageDetail(item: UsageItem): boolean {
  return item.duration_ms !== undefined || !!item.outcome || !!item.result_text
}

async function loadUsage(): Promise<void> {
  usageLoading.value = true
  usageError.value = ''
  try {
    const result = await billingApi.usage(50)
    usage.value = result.items ?? []
    expandedUsage.value = {}
    usageLoaded.value = true
  } catch (err) {
    usageError.value = errorMessage(err, '无法加载调用记录')
  } finally {
    usageLoading.value = false
  }
}

async function loadLedger(): Promise<void> {
  ledgerLoading.value = true
  ledgerError.value = ''
  try {
    const result = await billingApi.ledger(50)
    ledger.value = result.items ?? []
    ledgerLoaded.value = true
  } catch (err) {
    ledgerError.value = errorMessage(err, '无法加载账单流水')
  } finally {
    ledgerLoading.value = false
  }
}

function loadTab(which: Tab): Promise<void> {
  return which === 'calls' ? loadUsage() : loadLedger()
}

function selectTab(next: Tab): void {
  if (tab.value === next) return
  tab.value = next
  void router.replace({ path: '/usage', query: next === 'ledger' ? { tab: 'ledger' } : {} })
  void loadTab(next)
}

function refresh(): void {
  void portal.refresh()
  void loadTab(tab.value)
}

watch(
  () => route.query.tab,
  (value) => {
    const next: Tab = value === 'ledger' ? 'ledger' : 'calls'
    if (next === tab.value) return
    tab.value = next
    void loadTab(next)
  },
)

onMounted(() => {
  void portal.refresh()
  void loadTab(tab.value)
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="USAGE & BILLING" title="调用与账单">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          aria-label="刷新当前列表"
          :title="activeLoading ? '正在刷新' : '刷新'"
          :disabled="activeLoading"
          :aria-busy="activeLoading"
          @click="refresh"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/keys" class="up-btn"><UiIcon name="key" :size="15" />API 密钥</RouterLink>
      </template>
      查看自己的 API 调用明细与钱包账单流水。仅展示最近 50 条记录；金额均为人民币元，以服务端计费为准。
    </PageHead>

    <div class="up-minirow">
      <div class="up-mini">
        <p class="up-kicker">CALLS · 30D</p>
        <p class="up-mini__value">{{ formatNumber(portal.usage.calls_30d) }}</p>
        <p class="up-mini__meta">近 30 天调用次数</p>
      </div>
      <div class="up-mini">
        <p class="up-kicker">SPENT · 30D</p>
        <p class="up-mini__value">{{ formatMoney(portal.usage.spent_cents_30d) }}</p>
        <p class="up-mini__meta">近 30 天扣费金额</p>
      </div>
      <div class="up-mini">
        <p class="up-kicker">BALANCE</p>
        <p class="up-mini__value">{{ formatMoney(portal.balanceCents) }}</p>
        <p class="up-mini__meta">当前可用余额</p>
      </div>
    </div>

    <div class="up-tabsrow">
      <div class="up-tabs" role="tablist" aria-label="调用与账单">
        <button
          type="button"
          role="tab"
          class="up-tab"
          :class="{ 'is-active': tab === 'calls' }"
          :aria-selected="tab === 'calls'"
          @click="selectTab('calls')"
        >
          <UiIcon name="chart" :size="15" />调用明细
        </button>
        <button
          type="button"
          role="tab"
          class="up-tab"
          :class="{ 'is-active': tab === 'ledger' }"
          :aria-selected="tab === 'ledger'"
          @click="selectTab('ledger')"
        >
          <UiIcon name="receipt" :size="15" />账单流水
        </button>
      </div>
      <span class="up-toolbar__count">
        {{ tab === 'calls' ? `最近 ${usage.length} 条` : `最近 ${ledger.length} 条` }}
      </span>
    </div>

    <section v-if="tab === 'calls'" class="up-card up-card--flush" role="tabpanel" aria-label="调用明细">
      <div v-if="usageLoading && !usage.length" class="up-skelrows up-pad16" aria-hidden="true">
        <div v-for="i in 5" :key="i" class="up-skel up-skel--row"></div>
      </div>
      <StateBox
        v-else-if="usageError && !usage.length"
        tone="error"
        title="无法加载调用记录"
        :message="usageError"
        class="up-margin16"
      >
        <button type="button" class="up-btn up-btn--sm" @click="loadUsage">重试</button>
      </StateBox>
      <StateBox
        v-else-if="usageLoaded && !usage.length"
        title="暂无调用记录"
        message="使用 API 密钥调用 /v1 接口后，每次成功调用产生的用量与费用会显示在这里。"
        class="up-margin16"
      >
        <RouterLink to="/keys" class="up-btn up-btn--sm up-btn--primary">查看 API 密钥</RouterLink>
      </StateBox>
      <template v-else-if="usage.length">
        <div v-if="usageError" class="up-alert up-alert--warning up-margin16" role="status">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">调用记录可能不是最新：{{ usageError }}</div>
        </div>
        <div class="up-tablewrap up-tablewrap--plain">
          <table class="up-table">
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">模型</th>
                <th scope="col">接口</th>
                <th scope="col">用量</th>
                <th scope="col" class="up-num">金额</th>
                <th scope="col">耗时</th>
                <th scope="col">计费</th>
                <th scope="col">详细结果</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="(item, index) in usage" :key="item.call_id || index">
              <tr>
                <td data-label="时间" class="up-nowrap">
                  <div class="up-tdvalue">{{ formatDateTime(item.created_at) }}</div>
                </td>
                <td data-label="模型">
                  <div class="up-tdvalue"><span class="up-mono up-break">{{ item.model || '—' }}</span></div>
                </td>
                <td data-label="接口">
                  <div class="up-tdvalue"><span class="up-mono up-break">{{ item.endpoint || '—' }}</span></div>
                </td>
                <td data-label="用量" class="up-nowrap">
                  <div class="up-tdvalue">{{ quantityText(item.unit, item.quantity) }}</div>
                </td>
                <td data-label="金额" class="up-num">
                  <div class="up-tdvalue up-mono">{{ formatMoney(item.amount_cents) }}</div>
                </td>
                <td data-label="耗时" class="up-nowrap">
                  <div class="up-tdvalue up-mono">{{ formatDurationMs(item.duration_ms) }}</div>
                </td>
                <td data-label="计费">
                  <div class="up-tdvalue">
                    <ToneBadge
                      :tone="billingStatusMeta(item.status).tone"
                      :label="billingStatusMeta(item.status).label"
                    />
                  </div>
                </td>
                <td data-label="详细结果">
                  <div class="up-usage-result">
                    <div class="up-usage-result__main">
                      <ToneBadge :tone="usageOutcomeMeta(item).tone" :label="usageOutcomeMeta(item).label" />
                      <span>{{ item.result_text || '—' }}</span>
                    </div>
                    <button
                      v-if="hasUsageDetail(item)"
                      type="button"
                      class="up-linkbtn up-usage-expand"
                      :aria-expanded="!!expandedUsage[usageDetailKey(item, index)]"
                      @click="toggleUsageDetail(usageDetailKey(item, index))"
                    >
                      {{ expandedUsage[usageDetailKey(item, index)] ? '收起' : '详情' }}
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="hasUsageDetail(item) && expandedUsage[usageDetailKey(item, index)]" class="up-usage-detailrow">
                <td colspan="8">
                  <div class="up-usage-detail">
                    <span>HTTP <strong>{{ item.status_code || '—' }}</strong></span>
                    <span>耗时 <strong>{{ formatDurationMs(item.duration_ms) }}</strong></span>
                    <span v-if="item.attempt_count">尝试 <strong>{{ item.attempt_count }}</strong> 次</span>
                    <span v-if="item.switch_count">切换账号 <strong>{{ item.switch_count }}</strong> 次</span>
                    <span v-if="item.image_requested_count">图片 <strong>{{ item.image_succeeded_count || 0 }}/{{ item.image_requested_count }}</strong></span>
                    <span v-if="item.error_code">错误码 <strong class="up-mono">{{ item.error_code }}</strong></span>
                    <span v-if="item.started_at">开始 {{ formatDateTime(item.started_at) }}</span>
                    <span v-if="item.ended_at">结束 {{ formatDateTime(item.ended_at) }}</span>
                    <span v-if="item.call_id">调用 ID <strong class="up-mono">{{ item.call_id }}</strong></span>
                    <a v-if="item.preview_image_url" :href="item.preview_image_url" target="_blank" rel="noopener noreferrer" class="up-link">查看结果图</a>
                  </div>
                </td>
              </tr>
              </template>
            </tbody>
          </table>
        </div>
      </template>
    </section>

    <section v-else class="up-card up-card--flush" role="tabpanel" aria-label="账单流水">
      <div v-if="ledgerLoading && !ledger.length" class="up-skelrows up-pad16" aria-hidden="true">
        <div v-for="i in 5" :key="i" class="up-skel up-skel--row"></div>
      </div>
      <StateBox
        v-else-if="ledgerError && !ledger.length"
        tone="error"
        title="无法加载账单流水"
        :message="ledgerError"
        class="up-margin16"
      >
        <button type="button" class="up-btn up-btn--sm" @click="loadLedger">重试</button>
      </StateBox>
      <StateBox
        v-else-if="ledgerLoaded && !ledger.length"
        title="暂无账单流水"
        message="充值到账、调用扣费、退款、赠送与套餐扣费都会以不可变流水记录在这里。"
        class="up-margin16"
      >
        <RouterLink to="/wallet" class="up-btn up-btn--sm up-btn--primary">前往充值</RouterLink>
      </StateBox>
      <template v-else-if="ledger.length">
        <div v-if="ledgerError" class="up-alert up-alert--warning up-margin16" role="status">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">账单流水可能不是最新：{{ ledgerError }}</div>
        </div>
        <div class="up-tablewrap up-tablewrap--plain">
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
      </template>
    </section>
  </div>
</template>

<style scoped>
.up-usage-result {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  min-width: 190px;
}
.up-usage-result__main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  color: hsl(var(--foreground));
  font-size: 12px;
  line-height: 1.5;
}
.up-usage-expand {
  min-width: 24px;
  min-height: 24px;
  padding: 0;
  font-size: 11px;
}
.up-usage-detailrow > td {
  padding: 0 !important;
  background: hsl(var(--muted) / 0.3);
}
.up-usage-detail {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  padding: 10px 16px 12px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.7;
  text-align: left;
}
.up-usage-detail strong {
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-weight: 500;
  overflow-wrap: anywhere;
}
@media (max-width: 720px) {
  .up-usage-detailrow,
  .up-usage-detailrow > td {
    display: block !important;
    width: 100%;
  }
  .up-usage-detailrow > td::before {
    content: none !important;
  }
  .up-usage-detailrow {
    margin-top: -4px;
    margin-bottom: 8px;
    border: 1px solid hsl(var(--border));
    border-radius: 10px;
    background: hsl(var(--card));
  }
}
</style>
