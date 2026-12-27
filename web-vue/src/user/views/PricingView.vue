<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import AppDialog from '../components/AppDialog.vue'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import PageHead from '../components/PageHead.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import { billingApi, errorMessage } from '../api'
import { usePortalStore } from '../stores/portal'
import type { PriceItem, PricingGroup } from '../types'
import { copyText } from '../clipboard'
import { toastError, toastSuccess } from '../toast'
import { formatDateTime, formatMoney, groupName, unitPriceLabel } from '../format'

type KindFilter = 'all' | 'chat' | 'image' | 'video'

const portal = usePortalStore()

const items = ref<PriceItem[]>([])
const loading = ref(true)
const error = ref('')
const query = ref('')
const kindFilter = ref<KindFilter>('all')
const vendorFilter = ref('')
const tagFilter = ref('')
const endpointFilter = ref('')
const billingFilter = ref('')
const sortBy = ref<'name' | 'price-asc' | 'price-desc' | 'success-desc'>('name')
const viewMode = ref<'card' | 'table'>('card')
const groups = ref<PricingGroup[]>([])
const currentGroupId = ref<number | null>(null)
const selectedGroupId = ref('')
const switchingGroup = ref(false)
const refreshing = ref(false)
const detailOpen = ref(false)
const detailItem = ref<PriceItem | null>(null)
const detailTab = ref<'overview' | 'performance' | 'api'>('overview')
const filtersOpen = ref(false)

function kindOf(item: PriceItem): 'chat' | 'image' | 'video' {
  if (item.kind === 'image' || item.kind === 'chat' || item.kind === 'video') return item.kind
  if (item.unit === 'video' || item.unit === 'video_second') return 'video'
  return item.unit === 'token' ? 'chat' : 'image'
}

const filtered = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  const list = items.value.filter((item) => {
    if (kindFilter.value !== 'all' && kindOf(item) !== kindFilter.value) return false
    if (vendorFilter.value && (item.vendor || '站点模型') !== vendorFilter.value) return false
    if (billingFilter.value && billingTypeOf(item) !== billingFilter.value) return false
    if (tagFilter.value && !(item.tags || []).includes(tagFilter.value)) return false
    if (endpointFilter.value && !(item.endpoint_types || []).includes(endpointFilter.value)) return false
    if (!keyword) return true
    const haystack = [
      item.model,
      item.display_name,
      item.vendor,
      item.description,
      item.unit,
      unitPriceLabel(item.unit),
      ...(item.tags || []),
    ].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(keyword)
  })
  return [...list].sort((a, b) => {
    if (sortBy.value === 'price-asc') return effectiveCents(a) - effectiveCents(b)
    if (sortBy.value === 'price-desc') return effectiveCents(b) - effectiveCents(a)
    if (sortBy.value === 'success-desc') return Number(b.health?.success_rate ?? -1) - Number(a.health?.success_rate ?? -1)
    const aDisabled = a.enabled === false ? 1 : 0
    const bDisabled = b.enabled === false ? 1 : 0
    if (aDisabled !== bDisabled) return aDisabled - bDisabled
    return a.model.localeCompare(b.model)
  })
})

const selectedGroup = computed(() => groups.value.find((group) => String(group.id) === selectedGroupId.value) || null)
const enabledCount = computed(() => items.value.filter((item) => item.enabled !== false).length)
const groupText = computed(() => selectedGroup.value?.name || groupName(portal.group))
const groupRate = computed(() => {
  const bp = Number(selectedGroup.value?.multiplier_bp ?? portal.group?.multiplier_bp ?? 10000)
  if (!Number.isFinite(bp) || bp === 10000) return ''
  return `${(bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 倍`
})
const activePromotionNames = computed(() => [...new Set(items.value.map((item) => item.promotion_name).filter(Boolean))])
function optionCounts(values: string[]): { value: string; count: number }[] {
  const counts = new Map<string, number>()
  for (const value of values) counts.set(value, (counts.get(value) || 0) + 1)
  return [...counts.entries()]
    .map(([value, count]) => ({ value, count }))
    .sort((a, b) => b.count - a.count || a.value.localeCompare(b.value))
}
const vendorOptions = computed(() => optionCounts(items.value.map((item) => item.vendor || '站点模型')).map((option) => {
  const first = items.value.find((item) => (item.vendor || '站点模型') === option.value)
  return { ...option, icon: first?.vendor_icon || '', color: first?.vendor_color || '' }
}))
const tagOptions = computed(() => optionCounts(items.value.flatMap((item) => item.tags || [])))
const endpointOptions = computed(() => optionCounts(items.value.flatMap((item) => item.endpoint_types || [])))
const billingOptions = computed(() => optionCounts(items.value.map((item) => billingTypeOf(item))))
const hasActiveFilters = computed(() => !!(
  query.value.trim() || kindFilter.value !== 'all' || vendorFilter.value || tagFilter.value
  || endpointFilter.value || billingFilter.value || selectedGroupId.value || sortBy.value !== 'name'
))
const activeAsideFilterCount = computed(() => [
  selectedGroupId.value !== '',
  kindFilter.value !== 'all',
  vendorFilter.value !== '',
  billingFilter.value !== '',
  tagFilter.value !== '',
  endpointFilter.value !== '',
].filter(Boolean).length)
const kindCounts = computed(() => ({
  all: items.value.length,
  chat: items.value.filter((item) => kindOf(item) === 'chat').length,
  image: items.value.filter((item) => kindOf(item) === 'image').length,
  video: items.value.filter((item) => kindOf(item) === 'video').length,
}))

function unitBillingLabel(unit: string): string {
  if (unit === 'token') return '1M tokens'
  if (unit === 'image') return '张'
  if (unit === 'video') return '个视频'
  if (unit === 'video_second') return '秒视频'
  return unitPriceLabel(unit)
}

function billingTypeOf(item: PriceItem): string {
  return item.unit === 'token' || item.unit === 'video_second' ? 'usage' : 'unit'
}

function billingTypeLabel(value: string): string {
  return value === 'usage' ? '按量计费' : '按次计费'
}

function kindLabel(item: PriceItem): string {
  return { chat: '对话', image: '图像', video: '视频', embedding: '向量', audio: '音频', other: '其他' }[item.kind || ''] || '对话'
}

function formatSuccessRate(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return `${Number(value).toFixed(1).replace(/\.0$/, '')}%`
}

function healthTone(state: string | undefined): 'success' | 'warning' | 'danger' | 'muted' {
  if (state === 'operational') return 'success'
  if (state === 'degraded') return 'warning'
  if (state === 'outage') return 'danger'
  return 'muted'
}

function healthPointTitle(point: { label?: string; success_rate?: number | null }): string {
  return `${point.label || '时段'} · 成功率 ${formatSuccessRate(point.success_rate)}`
}

function effectiveCents(item: PriceItem): number {
  return Number(item.effective_price_cents ?? item.price_cents ?? 0)
}

function specialRate(item: PriceItem): string {
  const bp = Number(item.special_multiplier_bp ?? 10000)
  if (!Number.isFinite(bp) || bp === 10000) return ''
  return `${(bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

function groupRateOf(item: PriceItem): string {
  const bp = Number(item.group_multiplier_bp ?? portal.group?.multiplier_bp ?? 10000)
  if (!Number.isFinite(bp) || bp === 10000) return ''
  return `${(bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

function userRateOf(item: PriceItem): string {
  const bp = Number(item.user_multiplier_bp ?? 0)
  if (!Number.isFinite(bp) || bp <= 0) return ''
  return `${(bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

function effectiveRateOf(item: PriceItem): string {
  const bp = Number(item.effective_multiplier_bp ?? item.group_multiplier_bp ?? portal.group?.multiplier_bp ?? 10000)
  if (!Number.isFinite(bp) || bp === 10000) return ''
  return `${(bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

function openDetail(item: PriceItem): void {
  detailItem.value = item
  detailTab.value = 'overview'
  detailOpen.value = true
}

function closeDetail(): void {
  detailOpen.value = false
}

async function loadPricing(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const selectedId = selectedGroupId.value ? Number(selectedGroupId.value) : null
    const targetId = selectedId && selectedId !== currentGroupId.value ? selectedId : null
    const result = await billingApi.pricing(targetId)
    items.value = result.items ?? []
  } catch (err) {
    error.value = errorMessage(err, '无法加载模型广场')
  } finally {
    loading.value = false
  }
}

async function loadGroups(): Promise<void> {
  try {
    const result = await billingApi.pricingGroups()
    groups.value = result.items ?? []
    currentGroupId.value = result.current_group_id ?? null
    if (selectedGroupId.value && !groups.value.some((g) => String(g.id) === selectedGroupId.value)) {
      selectedGroupId.value = ''
    }
  } catch {
    groups.value = []
  }
}

async function useSelectedGroup(): Promise<void> {
  const id = Number(selectedGroupId.value)
  if (!id || id === currentGroupId.value || switchingGroup.value) return
  const target = groups.value.find((group) => group.id === id)
  switchingGroup.value = true
  try {
    await billingApi.selectPricingGroup(id)
    await portal.refresh()
    selectedGroupId.value = ''
    await loadGroups()
    await loadPricing()
    toastSuccess(`已将当前使用分组切换为「${target?.name || target?.code || id}」`)
  } catch (err) {
    toastError(errorMessage(err, '切换分组失败'))
  } finally {
    switchingGroup.value = false
  }
}

async function copyExample(): Promise<void> {
  const text = detailItem.value?.request_example || ''
  if (!text) return
  if (await copyText(text)) toastSuccess('请求示例已复制')
  else toastError('复制失败，请手动选择文本')
}

async function copyModelName(model: string): Promise<void> {
  if (!model) return
  if (await copyText(model)) toastSuccess(`已复制模型名称：${model}`)
  else toastError('复制失败，请手动选择模型名称')
}

function clearFilters(): void {
  query.value = ''
  kindFilter.value = 'all'
  vendorFilter.value = ''
  tagFilter.value = ''
  endpointFilter.value = ''
  billingFilter.value = ''
  sortBy.value = 'name'
  selectedGroupId.value = ''
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await Promise.allSettled([portal.refresh(), loadGroups()])
  await loadPricing()
  refreshing.value = false
}

onMounted(() => {
  void refreshAll()
})

watch(selectedGroupId, () => { void loadPricing() })
</script>

<template>
  <div class="up-view up-pricingview">
    <PageHead eyebrow="MODEL PLAZA" title="模型广场">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="refreshing ? '正在刷新' : '刷新价格'"
          :title="refreshing ? '正在刷新' : '刷新'"
          :disabled="refreshing"
          :aria-busy="refreshing"
          @click="refreshAll"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <RouterLink to="/usage" class="up-btn"><UiIcon name="chart" :size="15" />查看调用账单</RouterLink>
      </template>
      查看全部在售模型的能力、分组定价、计费单位、请求示例与按账户计算的实际价格。
    </PageHead>

    <div class="up-plazalayout">
      <aside class="up-plazaside" :class="{ 'is-open': filtersOpen }" aria-label="模型筛选">
        <div class="up-plazaside__head">
          <h2 class="up-plazaside__title">筛选</h2>
          <span v-if="activeAsideFilterCount" class="up-plazaside__count">已选 {{ activeAsideFilterCount }} 项</span>
          <button v-if="hasActiveFilters" type="button" class="up-linkbtn" @click="clearFilters">重置</button>
        </div>
        <button
          type="button"
          class="up-plazafiltertoggle"
          :aria-expanded="filtersOpen ? 'true' : 'false'"
          aria-controls="plaza-filters-body"
          @click="filtersOpen = !filtersOpen"
        >
          <UiIcon name="chevron-down" :size="16" class="up-plazafiltertoggle__icon" />
          <span>筛选 · {{ filtersOpen ? '收起' : '展开' }}</span>
          <span v-if="activeAsideFilterCount" class="up-plazafiltertoggle__meta">已选 {{ activeAsideFilterCount }} 项</span>
        </button>
        <div id="plaza-filters-body" class="up-plazaside__body">
        <div class="up-filtergroup">
          <p class="up-filtergroup__label">分组</p>
          <select v-model="selectedGroupId" class="up-priceselect up-plazaside__select" aria-label="按分组查看价格或切换使用分组">
            <option value="">我的分组 · {{ groupName(portal.group) }}</option>
            <option v-for="group in groups" :key="group.id" :value="String(group.id)">
              {{ group.name || group.code }} · x{{ (Number(group.multiplier_bp || 10000) / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '') }}
            </option>
          </select>
          <p class="up-filtergroup__note">{{ groupRate || '1 倍' }} · 下列价格已按所选分组折算</p>
          <button
            v-if="selectedGroupId && Number(selectedGroupId) !== currentGroupId"
            type="button"
            class="up-linkbtn"
            :disabled="switchingGroup"
            @click="useSelectedGroup"
          >
            {{ switchingGroup ? '正在切换…' : '切换为当前使用分组' }}
          </button>
        </div>
        <div class="up-filtergroup">
          <p class="up-filtergroup__label">模型类型</p>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': kindFilter === 'all' }" :aria-pressed="kindFilter === 'all'" @click="kindFilter = 'all'">全部 <span>{{ kindCounts.all }}</span></button>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': kindFilter === 'chat' }" :aria-pressed="kindFilter === 'chat'" @click="kindFilter = 'chat'">对话模型 <span>{{ kindCounts.chat }}</span></button>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': kindFilter === 'image' }" :aria-pressed="kindFilter === 'image'" @click="kindFilter = 'image'">图像模型 <span>{{ kindCounts.image }}</span></button>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': kindFilter === 'video' }" :aria-pressed="kindFilter === 'video'" @click="kindFilter = 'video'">视频模型 <span>{{ kindCounts.video }}</span></button>
        </div>
        <div class="up-filtergroup">
          <p class="up-filtergroup__label">模型供应商</p>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': !vendorFilter }" :aria-pressed="!vendorFilter" @click="vendorFilter = ''">全部 <span>{{ items.length }}</span></button>
          <button v-for="option in vendorOptions" :key="option.value" type="button" class="up-filterchoice up-filterchoice--vendor" :class="{ 'is-active': vendorFilter === option.value }" :aria-pressed="vendorFilter === option.value" @click="vendorFilter = option.value">
            <span class="up-filterchoice__vendor"><ProviderIcon :icon="option.icon" :name="option.value" :size="17" />{{ option.value }}</span>
            <span>{{ option.count }}</span>
          </button>
        </div>
        <div class="up-filtergroup">
          <p class="up-filtergroup__label">计费方式</p>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': !billingFilter }" :aria-pressed="!billingFilter" @click="billingFilter = ''">全部 <span>{{ items.length }}</span></button>
          <button v-for="option in billingOptions" :key="option.value" type="button" class="up-filterchoice" :class="{ 'is-active': billingFilter === option.value }" :aria-pressed="billingFilter === option.value" @click="billingFilter = option.value">{{ billingTypeLabel(option.value) }} <span>{{ option.count }}</span></button>
        </div>
        <div v-if="tagOptions.length" class="up-filtergroup">
          <p class="up-filtergroup__label">模型标签</p>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': !tagFilter }" :aria-pressed="!tagFilter" @click="tagFilter = ''">全部 <span>{{ items.length }}</span></button>
          <button v-for="option in tagOptions" :key="option.value" type="button" class="up-filterchoice" :class="{ 'is-active': tagFilter === option.value }" :aria-pressed="tagFilter === option.value" @click="tagFilter = option.value">{{ option.value }} <span>{{ option.count }}</span></button>
        </div>
        <div v-if="endpointOptions.length" class="up-filtergroup">
          <p class="up-filtergroup__label">端点类型</p>
          <button type="button" class="up-filterchoice" :class="{ 'is-active': !endpointFilter }" :aria-pressed="!endpointFilter" @click="endpointFilter = ''">全部 <span>{{ items.length }}</span></button>
          <button v-for="option in endpointOptions" :key="option.value" type="button" class="up-filterchoice" :class="{ 'is-active': endpointFilter === option.value }" :aria-pressed="endpointFilter === option.value" @click="endpointFilter = option.value">{{ option.value }} <span>{{ option.count }}</span></button>
        </div>
        </div>
      </aside>
      <div class="up-plazamain">
    <div class="up-pricehero">
      <div class="up-pricehero__main">
        <p class="up-kicker">MODEL PLAZA</p>
        <p class="up-pricehero__group">本站当前已启用模型，共 {{ enabledCount }} 个</p>
        <p class="up-pricehero__note">
          当前分组：{{ groupText }}<template v-if="groupRate"> · {{ groupRate }}</template>。下列价格已按所选分组倍率折算；实际扣费以调用账单为准。
        </p>
        <p v-if="activePromotionNames.length" class="up-pricehero__promo">
          <UiIcon name="sparkles" :size="13" />
          限时免费进行中：{{ activePromotionNames.join('、') }}
        </p>
      </div>
      <div class="up-pricehero__stats">
        <div><span>已启用模型</span><strong>{{ enabledCount }}</strong></div>
        <div><span>分组</span><strong>{{ groups.length }}</strong></div>
        <div><span>价格更新</span><strong>实时</strong></div>
      </div>
    </div>

    <div class="up-pricecontrols">
      <div class="up-search up-pricesearch">
        <UiIcon name="search" :size="16" class="up-search__icon" />
        <input
          v-model="query"
          class="up-input up-search__input"
          type="search"
          placeholder="搜索模型名、供应商、标签或端点"
          aria-label="搜索模型"
        />
      </div>
      <select v-model="sortBy" class="up-priceselect" aria-label="模型排序">
        <option value="name">按名称</option>
        <option value="price-asc">价格从低到高</option>
        <option value="price-desc">价格从高到低</option>
        <option value="success-desc">成功率从高到低</option>
      </select>
      <div class="up-viewtoggle" role="group" aria-label="视图模式">
        <button type="button" :class="{ 'is-active': viewMode === 'card' }" :aria-pressed="viewMode === 'card'" @click="viewMode = 'card'">卡片</button>
        <button type="button" :class="{ 'is-active': viewMode === 'table' }" :aria-pressed="viewMode === 'table'" @click="viewMode = 'table'">表格</button>
      </div>
    </div>

    <p class="up-priceresult">
      本站当前已启用模型，共 {{ enabledCount }} 个<template v-if="hasActiveFilters"> · 当前筛选 {{ filtered.length }} 个</template>
      <button v-if="hasActiveFilters" type="button" class="up-linkbtn" style="margin-left: 8px" @click="clearFilters">重置筛选</button>
      <span class="up-priceresult__hint">成功率按近 24 小时全平台调用统计（含文本提示）；token 按 1M tokens 计价</span>
    </p>

    <div v-if="loading && !items.length" class="up-pricegrid" aria-hidden="true">
      <div v-for="i in 6" :key="i" class="up-skel up-pricecard-skel"></div>
    </div>
    <StateBox
      v-else-if="error && !items.length"
      tone="error"
      title="无法加载模型价格"
      :message="error"
      class="up-margin16"
    >
      <button type="button" class="up-btn up-btn--sm" @click="loadPricing">重试</button>
    </StateBox>
    <StateBox
      v-else-if="!items.length"
      title="暂无模型价格"
      message="站点管理员尚未配置模型价格；没有定价的模型不会对用户密钥计费。"
      class="up-margin16"
    >
      <button type="button" class="up-btn up-btn--sm" @click="loadPricing">重新加载</button>
    </StateBox>
    <StateBox
      v-else-if="!filtered.length"
      title="没有匹配的模型"
      :message="`没有找到与「${query.trim() || '当前筛选'}」相关的模型。`"
      class="up-margin16"
    >
      <button type="button" class="up-btn up-btn--sm" @click="clearFilters">清空筛选</button>
    </StateBox>

    <template v-else>
      <div v-if="error" class="up-alert up-alert--warning up-margin16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">价格可能不是最新：{{ error }}</div>
      </div>
      <div v-if="viewMode === 'card'" class="up-pricegrid">
        <article
          v-for="item in filtered"
          :key="item.model"
          class="up-pricecard"
          :class="{ 'is-muted': item.enabled === false }"
        >
          <header class="up-pricecard__head">
            <span class="up-pricecard__glyph" aria-hidden="true">
              <ProviderIcon :icon="item.vendor_icon" :name="item.vendor || item.model" :size="32" />
            </span>
            <div class="up-pricecard__heading">
              <div class="up-modelname">
                <h2 class="up-pricecard__name up-mono">{{ item.model }}</h2>
                <button type="button" class="up-modelcopy" :aria-label="`复制模型名称 ${item.model}`" :title="`复制模型名称 ${item.model}`" @click.stop="copyModelName(item.model)">
                  <UiIcon name="copy" :size="14" />
                </button>
              </div>
              <p class="up-pricecard__vendor"><ProviderIcon :icon="item.vendor_icon" :name="item.vendor || '站点模型'" :size="16" /><span>{{ item.vendor || '站点模型' }}</span></p>
            </div>
            <ToneBadge
              v-if="item.free_active"
              :tone="item.promotion_name ? 'warning' : 'success'"
              :label="item.promotion_name ? '限时免费' : '免费'"
            />
            <ToneBadge v-else tone="success" label="上架中" />
          </header>

          <p class="up-pricecard__desc">{{ item.description || '模型说明待管理员补充。' }}</p>

          <div v-if="(item.tags || []).length" class="up-pricecard__tags">
            <span v-for="tag in (item.tags || []).slice(0, 4)" :key="tag" class="up-pricetag">{{ tag }}</span>
          </div>

          <div class="up-pricecard__health">
            <div class="up-pricecard__healthline">
              <span class="up-pricehealthdot" :class="`is-${healthTone(item.health?.state)}`" aria-hidden="true"></span>
              <span>调用成功率</span>
              <strong>{{ formatSuccessRate(item.health?.success_rate) }}</strong>
              <span class="up-pricecard__healthmeta">近 24 小时<template v-if="item.health?.text_review_pct !== null && item.health?.text_review_pct !== undefined"> · 文本提示 {{ formatSuccessRate(item.health.text_review_pct) }}</template></span>
            </div>
            <div v-if="item.health?.history?.length" class="up-pricecard__spark" role="img" aria-label="近 24 小时调用成功率">
              <span
                v-for="point in item.health.history"
                :key="point.hour || point.label"
                :class="`is-${healthTone(point.state)}`"
                :title="healthPointTitle(point)"
              ></span>
            </div>
            <p v-else class="up-hint">暂无成功调用数据</p>
          </div>

          <div class="up-pricecard__price">
            <div>
              <p class="up-pricecard__price-main">
                <strong>{{ formatMoney(effectiveCents(item)) }}</strong>
                <span>/ {{ unitBillingLabel(item.unit) }}</span>
              </p>
              <p class="up-pricecard__price-note">
                基础价 {{ formatMoney(item.price_cents) }}
                <template v-if="userRateOf(item)"> · 用户专属 {{ userRateOf(item) }}</template>
                <template v-else-if="groupRateOf(item)"> · 分组 {{ groupRateOf(item) }}</template>
                <template v-if="specialRate(item)"> · 特殊 {{ specialRate(item) }}</template>
              </p>
              <p v-if="item.promotion_name" class="up-pricecard__promo">
                {{ item.promotion_name }}<template v-if="item.promotion_ends_at"> · 至 {{ formatDateTime(item.promotion_ends_at) }}</template>
              </p>
              <p v-else-if="item.free_active && (item.original_effective_price_cents || 0) > 0" class="up-pricecard__promo">
                原价 {{ formatMoney(item.original_effective_price_cents || 0) }}，当前免费
              </p>
            </div>
            <button type="button" class="up-btn up-btn--sm up-pricecard__detailbtn" @click="openDetail(item)">
              查看详情 <UiIcon name="arrow-right" :size="14" />
            </button>
          </div>
        </article>
      </div>
      <div v-else class="up-pricetablewrap">
        <table class="up-pricetable">
          <thead>
            <tr>
              <th scope="col">模型</th>
              <th scope="col">类型</th>
              <th scope="col">模型供应商</th>
              <th scope="col">基础价</th>
              <th scope="col">当前实付价</th>
              <th scope="col">成功率</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in filtered" :key="item.model" @click="openDetail(item)">
              <td>
                <div class="up-pricetable__model">
                  <span class="up-pricetable__glyph"><ProviderIcon :icon="item.vendor_icon" :name="item.vendor || item.model" :size="26" /></span>
                  <div class="min-w-0">
                    <div class="up-modelname">
                      <p class="up-pricetable__name up-mono">{{ item.model }}</p>
                      <button type="button" class="up-modelcopy" :aria-label="`复制模型名称 ${item.model}`" :title="`复制模型名称 ${item.model}`" @click.stop="copyModelName(item.model)">
                        <UiIcon name="copy" :size="13" />
                      </button>
                    </div>
                  </div>
                </div>
              </td>
              <td>{{ kindLabel(item) }}<div class="up-hint">{{ billingTypeLabel(billingTypeOf(item)) }}</div></td>
              <td><span class="up-vendorcell"><ProviderIcon :icon="item.vendor_icon" :name="item.vendor || '站点模型'" :size="18" /><span>{{ item.vendor || '站点模型' }}</span></span></td>
              <td>{{ formatMoney(item.price_cents) }} <span class="up-pricetable__unit">/ {{ unitBillingLabel(item.unit) }}</span></td>
              <td>
                <span class="up-pricetable__price">{{ formatMoney(effectiveCents(item)) }} <span class="up-pricetable__unit">/ {{ unitBillingLabel(item.unit) }}</span></span>
                <ToneBadge v-if="item.free_active" :tone="item.promotion_name ? 'warning' : 'success'" :label="item.promotion_name ? '限时免费' : '免费'" />
              </td>
              <td>
                <span class="up-pricehealthinline">
                  <span class="up-pricehealthdot" :class="`is-${healthTone(item.health?.state)}`" aria-hidden="true"></span>
                  <strong>{{ formatSuccessRate(item.health?.success_rate) }}</strong>
                </span>
              </td>
              <td><button type="button" class="up-btn up-btn--sm" @click.stop="openDetail(item)">详情</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
      </div>
    </div>

    <AppDialog
      :open="detailOpen"
      :title="detailItem?.model || '模型详情'"
      eyebrow="MODEL DETAILS"
      width="620px"
      @close="closeDetail"
    >
      <div v-if="detailItem" class="up-modeldetail">
        <div class="up-modeldetail__top">
          <span class="up-pricecard__glyph" aria-hidden="true">
            <ProviderIcon :icon="detailItem.vendor_icon" :name="detailItem.vendor || detailItem.model" :size="32" />
          </span>
          <div>
            <p class="up-modeldetail__vendor"><ProviderIcon :icon="detailItem.vendor_icon" :name="detailItem.vendor || '站点模型'" :size="18" /><span>{{ detailItem.vendor || '站点模型' }}</span></p>
            <div class="up-modelname">
              <p class="up-modeldetail__id up-mono">{{ detailItem.model }}</p>
              <button type="button" class="up-modelcopy" :aria-label="`复制模型名称 ${detailItem.model}`" :title="`复制模型名称 ${detailItem.model}`" @click="copyModelName(detailItem.model)">
                <UiIcon name="copy" :size="14" />
              </button>
            </div>
          </div>
          <ToneBadge
            v-if="detailItem.free_active"
            :tone="detailItem.promotion_name ? 'warning' : 'success'"
            :label="detailItem.promotion_name ? '限时免费' : '免费'"
          />
          <ToneBadge v-else tone="success" label="上架中" />
        </div>

        <div class="up-modeltabs" role="tablist" aria-label="模型详情标签页">
          <button type="button" role="tab" :aria-selected="detailTab === 'overview'" :class="{ 'is-active': detailTab === 'overview' }" @click="detailTab = 'overview'">概览</button>
          <button type="button" role="tab" :aria-selected="detailTab === 'performance'" :class="{ 'is-active': detailTab === 'performance' }" @click="detailTab = 'performance'">性能</button>
          <button type="button" role="tab" :aria-selected="detailTab === 'api'" :class="{ 'is-active': detailTab === 'api' }" @click="detailTab = 'api'">API</button>
        </div>

        <template v-if="detailTab === 'overview'">
        <p class="up-modeldetail__desc">{{ detailItem.description || '模型说明待管理员补充。' }}</p>

        <dl class="up-modeldetail__facts">
          <div>
            <dt>计费单位</dt>
            <dd>{{ unitPriceLabel(detailItem.unit) }}</dd>
          </div>
          <div>
            <dt>基础单价</dt>
            <dd>{{ formatMoney(detailItem.price_cents) }}</dd>
          </div>
          <div>
            <dt>当前分组倍率</dt>
            <dd>{{ groupRateOf(detailItem) || '1 倍（无加价）' }}</dd>
          </div>
          <div v-if="userRateOf(detailItem)">
            <dt>用户专属倍率</dt>
            <dd>{{ userRateOf(detailItem) }}</dd>
          </div>
          <div>
            <dt>当前生效倍率</dt>
            <dd>{{ effectiveRateOf(detailItem) || '1 倍（原价）' }}</dd>
          </div>
          <div>
            <dt>分组特殊倍率</dt>
            <dd>{{ specialRate(detailItem) || '未设置（1 倍）' }}</dd>
          </div>
          <div>
            <dt>当前实际单价</dt>
            <dd class="up-modeldetail__strong">{{ formatMoney(effectiveCents(detailItem)) }} / {{ unitBillingLabel(detailItem.unit) }}</dd>
          </div>
          <div v-if="detailItem.free_active && (detailItem.original_effective_price_cents || 0) > 0">
            <dt>原价</dt>
            <dd>{{ formatMoney(detailItem.original_effective_price_cents || 0) }} / {{ unitBillingLabel(detailItem.unit) }}</dd>
          </div>
          <div v-if="detailItem.promotion_name">
            <dt>免费活动</dt>
            <dd>{{ detailItem.promotion_name }}<template v-if="detailItem.promotion_ends_at"> · 至 {{ formatDateTime(detailItem.promotion_ends_at) }}</template></dd>
          </div>
          <div v-if="(detailItem.channel_count || 0) > 0">
            <dt>接入渠道</dt>
            <dd>{{ detailItem.channel_count }} 个已启用渠道</dd>
          </div>
          <div v-if="detailItem.context_length">
            <dt>上下文 / 参考图</dt>
            <dd>{{ detailItem.context_length }}</dd>
          </div>
        </dl>

        <div v-if="(detailItem.tags || []).length" class="up-modeldetail__block">
          <p class="up-modeldetail__label">能力标签</p>
          <div class="up-pricecard__tags">
            <span v-for="tag in detailItem.tags || []" :key="tag" class="up-pricetag">{{ tag }}</span>
          </div>
        </div>

        <div v-if="(detailItem.endpoint_types || []).length" class="up-modeldetail__block">
          <p class="up-modeldetail__label">兼容接口</p>
          <div class="up-modeldetail__endpoints">
            <span v-for="endpoint in detailItem.endpoint_types || []" :key="endpoint">{{ endpoint }}</span>
          </div>
        </div>
        </template>

        <template v-else-if="detailTab === 'performance'">
          <div class="up-modelperf">
            <div>
              <p class="up-kicker">SUCCESS RATE · 24H</p>
              <p class="up-modelperf__value">{{ formatSuccessRate(detailItem.health?.success_rate) }}</p>
              <p class="up-hint">全平台调用成功率 · {{ detailItem.health?.status_label || '暂无数据' }} · 文本提示 {{ formatSuccessRate(detailItem.health?.text_review_pct) }}</p>
            </div>
            <div class="up-modelperf__bars" role="img" aria-label="近 24 小时调用成功率条形统计">
              <span
                v-for="point in detailItem.health?.history || []"
                :key="point.hour || point.label"
                :class="`is-${healthTone(point.state)}`"
                :title="healthPointTitle(point)"
              ></span>
            </div>
            <p class="up-hint">成功率 =（成功 + 文本提示）÷ 全部调用；仅展示比率，不显示调用次数。</p>
          </div>
        </template>

        <template v-else>

        <div v-if="detailItem.request_parameters" class="up-modeldetail__block">
          <p class="up-modeldetail__label">请求参数</p>
          <pre class="up-examplecode">{{ detailItem.request_parameters }}</pre>
        </div>

        <div v-if="detailItem.request_example" class="up-modeldetail__block">
          <div class="up-examplehead">
            <p class="up-modeldetail__label">API 请求示例</p>
            <span v-if="detailItem.request_example_endpoint" class="up-examplehead__endpoint up-mono">{{ detailItem.request_example_endpoint }}</span>
            <button type="button" class="up-btn up-btn--sm" @click="copyExample">复制示例</button>
          </div>
          <pre class="up-examplecode">{{ detailItem.request_example }}</pre>
        </div>
        </template>

        <p class="up-modeldetail__note">
          实际扣费 = 基础单价 × 计费数量 × 生效倍率（用户专属或分组倍率）× 分组特殊倍率 × 套餐折扣；token 单价为每 1M tokens，金额以调用账单为准。
        </p>
      </div>
    </AppDialog>
  </div>
</template>

<style scoped>
.up-pricingview {
  gap: 0;
}
.up-plazalayout {
  display: grid;
  grid-template-columns: 215px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.up-plazamain { min-width: 0; }
.up-plazaside {
  position: sticky;
  top: 80px;
  padding: 14px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
}
.up-plazaside__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.up-plazaside__title {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 14px;
  font-weight: 600;
}
.up-plazaside__count {
  margin-left: auto;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  white-space: nowrap;
}
.up-plazafiltertoggle {
  display: none;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 36px;
  margin-top: 8px;
  padding: 6px 9px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--muted) / 0.35);
  color: hsl(var(--foreground));
  font-size: 12px;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
}
.up-plazafiltertoggle:hover {
  border-color: hsl(var(--primary) / 0.4);
  background: hsl(var(--primary) / 0.06);
}
.up-plazafiltertoggle__icon {
  flex: none;
  transition: transform 0.15s ease;
}
.up-plazafiltertoggle[aria-expanded="true"] .up-plazafiltertoggle__icon {
  transform: rotate(180deg);
}
.up-plazafiltertoggle__meta {
  margin-left: auto;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
}
.up-filtergroup {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid hsl(var(--border));
}
.up-filtergroup__label {
  margin: 0 0 3px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.up-filtergroup__note {
  margin: 4px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  line-height: 1.5;
}
.up-filterchoice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 5px 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.up-filterchoice:hover {
  background: hsl(var(--secondary) / 0.55);
  color: hsl(var(--foreground));
}
.up-filterchoice.is-active {
  background: hsl(var(--primary) / 0.1);
  color: hsl(var(--foreground));
  font-weight: 600;
}
.up-filterchoice > span {
  flex: none;
  font-family: var(--font-mono);
  font-size: 10px;
  opacity: 0.75;
}
.up-filterchoice--vendor > .up-filterchoice__vendor {
  display: inline-flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  color: inherit;
  font-family: var(--font-body);
  font-size: 12px;
  opacity: 1;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.up-filterchoice--vendor > .up-filterchoice__vendor > span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
}
.up-vendorcell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.up-plazaside__select { width: 100%; }
.up-pricecard__health {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 5px;
  border-top: 1px solid hsl(var(--border));
}
.up-pricecard__healthline {
  display: flex;
  align-items: center;
  gap: 5px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-pricecard__healthline strong {
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-size: 12px;
}
.up-pricecard__healthmeta {
  margin-left: auto;
  font-size: 10px;
  text-align: right;
}
.up-pricecard__spark,
.up-modelperf__bars {
  display: grid;
  grid-template-columns: repeat(24, minmax(2px, 1fr));
  align-items: stretch;
  gap: 2px;
  height: 17px;
}
.up-pricecard__spark > span,
.up-modelperf__bars > span {
  display: block;
  min-width: 2px;
  border-radius: 2px;
  background: hsl(var(--border));
}
.up-pricecard__spark > span.is-success,
.up-modelperf__bars > span.is-success { background: #10a37f; }
.up-pricecard__spark > span.is-warning,
.up-modelperf__bars > span.is-warning { background: #d97706; }
.up-pricecard__spark > span.is-danger,
.up-modelperf__bars > span.is-danger { background: #dc4c3e; }
.up-pricehealthdot {
  display: inline-block;
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: hsl(var(--muted-foreground));
}
.up-pricehealthdot.is-success { background: #10b981; }
.up-pricehealthdot.is-warning { background: #f59e0b; }
.up-pricehealthdot.is-danger { background: #ef4444; }
.up-pricehealthdot.is-muted { background: hsl(var(--muted-foreground)); }
.up-pricehealthinline {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 12px;
}
.up-modeltabs {
  display: flex;
  gap: 3px;
  margin: 10px 0 14px;
  padding: 3px;
  border: 1px solid hsl(var(--border));
  border-radius: 9px;
  background: hsl(var(--muted) / 0.3);
}
.up-modeltabs button {
  flex: 1;
  min-height: 29px;
  padding: 3px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  cursor: pointer;
}
.up-modeltabs button.is-active {
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-weight: 600;
  box-shadow: 0 1px 2px hsl(var(--foreground) / 0.08);
}
.up-modelperf { display: flex; flex-direction: column; gap: 10px; }
.up-modelperf__value {
  margin: 3px 0 4px;
  color: #10a37f;
  font-family: var(--font-mono);
  font-size: 36px;
  font-weight: 600;
  line-height: 1.1;
}
.up-modelperf__bars { height: 38px; }
.up-modelperf__bars > span { border-radius: 3px; }
@media (max-width: 900px) {
  .up-plazalayout { grid-template-columns: 1fr; }
  .up-plazaside { position: static; padding: 12px; }
  .up-plazafiltertoggle { display: flex; }
  .up-plazaside__body { display: none; }
  .up-plazaside.is-open .up-plazaside__body { display: block; }
  .up-plazaside__body .up-filtergroup:first-child { margin-top: 8px; }
}
.up-pricehero {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
  padding: 18px 20px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
}
.up-pricehero__main {
  min-width: 0;
}
.up-pricehero__group {
  margin: 4px 0 0;
  color: hsl(var(--foreground));
  font-size: 20px;
  font-weight: 600;
}
.up-pricehero__note {
  margin: 6px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  line-height: 1.6;
}
.up-pricehero__stats {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  align-items: flex-end;
}
.up-pricehero__stats div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.up-pricehero__stats span {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-pricehero__stats strong {
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 600;
}
.up-pricecontrols {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.up-pricefilters {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 3px;
  border: 1px solid hsl(var(--border));
  border-radius: 10px;
  background: hsl(var(--muted) / 0.3);
}
.up-pricefilter {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 32px;
  padding: 4px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.up-pricefilter:hover {
  color: hsl(var(--foreground));
}
.up-pricefilter.is-active {
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  box-shadow: 0 1px 2px hsl(var(--foreground) / 0.08);
}
.up-pricefilter__count {
  font-family: var(--font-mono);
  font-size: 10px;
  opacity: 0.75;
}
.up-pricesearch {
  flex: 1 1 220px;
  max-width: 320px;
}
.up-priceresult {
  margin: 0 0 12px;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}
.up-priceresult__hint {
  margin-left: 8px;
  opacity: 0.8;
}
.up-pricegrid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr));
  gap: 12px;
}
.up-pricecard {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 16px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
}
.up-pricecard.is-muted {
  opacity: 0.65;
}
.up-pricecard__head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.up-pricecard__glyph {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: hsl(var(--primary) / 0.08);
  color: hsl(var(--primary));
}
.up-pricecard__heading {
  flex: 1 1 auto;
  min-width: 0;
}
.up-modelname {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}
.up-modelcopy {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  min-height: 24px;
  padding: 3px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease;
}
.up-modelcopy:hover,
.up-modelcopy:focus-visible {
  background: hsl(var(--secondary));
  color: hsl(var(--foreground));
  outline: none;
}
.up-modelcopy:focus-visible {
  box-shadow: 0 0 0 2px hsl(var(--primary) / 0.3);
}
.up-pricecard__name {
  margin: 0;
  overflow-wrap: anywhere;
  color: hsl(var(--foreground));
  font-size: 15px;
  font-weight: 600;
}
.up-pricecard__vendor {
  display: flex;
  align-items: center;
  gap: 5px;
  margin: 2px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-pricecard__id {
  margin: 0;
  overflow-wrap: anywhere;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-pricecard__desc {
  display: -webkit-box;
  min-height: 3em;
  margin: 0;
  overflow: hidden;
  color: hsl(var(--foreground));
  font-size: 12px;
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.up-pricecard__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.up-pricetag {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  padding: 2px 7px;
  border-radius: 999px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  line-height: 1.4;
}
.up-pricecard__price {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px solid hsl(var(--border));
}
.up-pricecard__price-main {
  margin: 0;
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
}
.up-pricecard__price-main strong {
  font-size: 18px;
  font-weight: 700;
}
.up-pricecard__price-main span {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-pricecard__price-note {
  margin: 3px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  line-height: 1.5;
}
.up-pricecard__detailbtn {
  flex: none;
}
.up-pricecard-skel {
  min-height: 230px;
  border-radius: 14px;
}
.up-modeldetail {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.up-modeldetail__top {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.up-modeldetail__top > div {
  flex: 1 1 auto;
  min-width: 0;
}
.up-modeldetail__vendor {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-modeldetail__id {
  margin: 3px 0 0;
  overflow-wrap: anywhere;
  font-size: 12px;
}
.up-modeldetail__desc {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 13px;
  line-height: 1.7;
}
.up-modeldetail__facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin: 0;
  padding: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--muted) / 0.25);
}
.up-modeldetail__facts div {
  min-width: 0;
}
.up-modeldetail__facts dt {
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-modeldetail__facts dd {
  margin: 3px 0 0;
  overflow-wrap: anywhere;
  color: hsl(var(--foreground));
  font-size: 12px;
}
.up-modeldetail__strong {
  font-family: var(--font-mono);
  font-weight: 600;
}
.up-modeldetail__block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.up-modeldetail__label {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  font-weight: 600;
}
.up-modeldetail__endpoints {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.up-modeldetail__endpoints span {
  padding: 3px 8px;
  border: 1px solid hsl(var(--border));
  border-radius: 7px;
  font-family: var(--font-mono);
  font-size: 11px;
}
.up-modeldetail__note {
  margin: 0;
  padding-top: 10px;
  border-top: 1px solid hsl(var(--border));
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  line-height: 1.65;
}
.up-pricehero__promo {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin: 8px 0 0;
  color: hsl(var(--primary));
  font-size: 12px;
  font-weight: 500;
}
.up-priceselect {
  height: 32px;
  max-width: 220px;
  padding: 0 8px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: 12px;
}
.up-viewtoggle {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--muted) / 0.3);
}
.up-viewtoggle button {
  min-height: 26px;
  padding: 0 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  cursor: pointer;
}
.up-viewtoggle button.is-active {
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  box-shadow: 0 1px 2px hsl(var(--foreground) / 0.08);
}
.up-pricecard__promo {
  margin: 4px 0 0;
  color: hsl(var(--primary));
  font-size: 11px;
  line-height: 1.5;
}
.up-pricetablewrap {
  overflow-x: auto;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
}
.up-pricetable {
  width: 100%;
  min-width: 820px;
  border-collapse: collapse;
  font-size: 12px;
}
.up-pricetable th {
  padding: 10px 12px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}
.up-pricetable td {
  padding: 10px 12px;
  border-top: 1px solid hsl(var(--border));
  vertical-align: middle;
}
.up-pricetable tbody tr {
  cursor: pointer;
}
.up-pricetable tbody tr:hover {
  background: hsl(var(--secondary) / 0.4);
}
.up-pricetable__model {
  display: flex;
  align-items: center;
  gap: 8px;
}
.up-pricetable__glyph {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: hsl(var(--primary) / 0.08);
  color: hsl(var(--primary));
}
.up-pricetable__name {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 12px;
  font-weight: 600;
}
.up-pricetable__id {
  margin: 2px 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}
.up-pricetable__unit {
  color: hsl(var(--muted-foreground));
  font-size: 10px;
}
.up-pricetable__price {
  margin-right: 5px;
  color: hsl(var(--foreground));
  font-weight: 600;
}
.up-examplehead {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.up-examplehead .up-modeldetail__label {
  margin: 0;
}
.up-examplehead__endpoint {
  flex: 1 1 auto;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  overflow-wrap: anywhere;
}
.up-examplecode {
  max-height: 280px;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--muted) / 0.35);
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.6;
  white-space: pre;
}
@media (max-width: 640px) {
  .up-pricehero {
    padding: 14px;
  }
  .up-pricehero__stats {
    gap: 18px;
  }
  .up-pricecontrols {
    align-items: stretch;
  }
  .up-pricesearch {
    max-width: none;
  }
  .up-priceresult__hint {
    display: block;
    margin: 4px 0 0;
  }
  .up-modeldetail__facts {
    grid-template-columns: 1fr;
  }
}
</style>
