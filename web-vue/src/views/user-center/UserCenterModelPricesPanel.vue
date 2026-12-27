<template>
  <div ref="layoutRoot" class="space-y-4" :class="{ 'uc-prices-compact': !wideLayout }">
    <PanelHeader title="模型价格" align="start">
      <template #copy>
        <p class="mt-1 max-w-5xl text-xs leading-5 text-muted-foreground">
          以「元」填写、后台按「分」保存（0.1 元 = 10 分）：token 按每 1M tokens，图片按张，视频按个或按秒。
          用户端结算时叠加分组倍率与特殊倍率（本页只读）；「模型资料」用于展示信息，「上架」控制用户端可见与可调用。
          也可通过「同步官方价格」获取 LiteLLM / models.dev 的预览，显式勾选并二次确认后写入（默认不勾选）。
        </p>
      </template>
      <template #actions>
        <StateBadge v-if="dirtyCount > 0" tone="warning" size="xs" shape="rounded">待保存 {{ dirtyCount }}</StateBadge>
        <Button
          size="sm"
          variant="outline"
          title="从 LiteLLM / models.dev 获取预览，显式勾选并二次确认后写入"
          @click="syncDialogOpen = true"
        >
          同步官方价格
        </Button>
        <Button
          size="sm"
          variant="outline"
          :disabled="loading || savingAll || Boolean(savingModel)"
          @click="reload"
        >
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
        <Button
          size="sm"
          variant="primary"
          :disabled="saveAllDisabled"
          title="保存所有未保存的行内修改与未定价模型"
          @click="saveAll"
        >
          {{ savingAll ? '全部保存中...' : '保存全部更改（' + dirtyCount + '）' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button
          size="xs"
          variant="outline"
          :disabled="loading || savingAll || Boolean(savingModel)"
          @click="reload"
        >
          重试
        </Button>
      </div>
    </CalloutBox>

    <CalloutBox v-if="catalogError" tone="warning" size="sm">
      目录 / 渠道数据加载不完整：{{ catalogError }}。请刷新后重试。
    </CalloutBox>

    <CalloutBox v-if="metaError" tone="warning" size="sm">{{ metaError }}</CalloutBox>

    <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <div class="rounded-xl border border-border bg-card px-4 py-3">
        <p class="text-[11px] text-muted-foreground">模型目录</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">
          {{ rows.length }}<span class="ml-1 text-xs font-normal text-muted-foreground">个</span>
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">已定价 {{ pricedCount }} · 未定价 {{ unpricedCount }} · 渠道模型 {{ channelModels.length }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card px-4 py-3">
        <p class="text-[11px] text-muted-foreground">已上架</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">
          {{ listedCount }}<span class="ml-1 text-xs font-normal text-muted-foreground">个</span>
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">已下架 {{ unlistedCount }} 个 · 上架后才对用户端开放</p>
      </div>
      <div class="rounded-xl border border-border bg-card px-4 py-3">
        <p class="text-[11px] text-muted-foreground">模型供应商</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">
          {{ vendorOptions.length }}<span class="ml-1 text-xs font-normal text-muted-foreground">个</span>
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">含「站点模型」分组 · 可按供应商筛选</p>
      </div>
      <div class="rounded-xl border border-border bg-card px-4 py-3">
        <p class="text-[11px] text-muted-foreground">模型资料</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">
          {{ profiles.length }}<span class="ml-1 text-xs font-normal text-muted-foreground">份</span>
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">已保存的展示资料覆盖 · 每行可编辑</p>
      </div>
    </div>

    <div class="space-y-2">
      <div class="flex flex-wrap items-center gap-2">
        <Input
          v-model="modelQuery"
          block
          root-class="min-w-[15rem] flex-1 sm:max-w-[18rem]"
          placeholder="搜索模型 ID、显示名、厂商、标签或备注"
          aria-label="搜索模型"
        />
        <select
          v-model="vendorFilter"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="供应商筛选"
        >
          <option value="all">全部供应商</option>
          <option v-for="option in vendorOptions" :key="option.name" :value="option.name">
            {{ option.name }}（{{ option.count }}）
          </option>
        </select>
        <select
          v-model="groupFilter"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="用户分组筛选"
          title="按用户分组的可见模型（allowed_models）筛选；留空表示全部模型"
        >
          <option value="all">全部用户分组</option>
          <option v-for="group in groups" :key="group.id" :value="String(group.id)">
            {{ group.name || group.code }} · {{ formatMultiplier(group.multiplier_bp) }}
          </option>
        </select>
        <select
          v-model="unitFilter"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="计价单位筛选"
        >
          <option value="all">全部计价单位</option>
          <option v-for="option in PRICE_UNIT_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <select
          v-model="statusFilter"
          class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
          aria-label="状态筛选"
        >
          <option value="all">全部状态</option>
          <option value="listed">已上架</option>
          <option value="unlisted">已下架</option>
          <option value="priced">已定价</option>
          <option value="unpriced">未定价</option>
          <option value="dirty">待保存</option>
        </select>
        <Button v-if="filtersActive" size="xs" variant="outline" @click="clearFilters">清除筛选</Button>
      </div>
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
        <span>显示 {{ visibleRows.length }} / {{ rows.length }} 个模型</span>
        <span v-if="selectedGroup">· 分组「{{ selectedGroup.name || selectedGroup.code }}」可见的模型</span>
        <span>· 分组倍率只读（{{ groups.length }} 个分组 · {{ specialRates.length }} 条特殊倍率）</span>
      </div>
    </div>

    <TableShell
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      :scroll-class="wideLayout ? 'max-h-[min(42rem,66dvh)] overflow-y-auto' : ''"
      :loading="loading && rows.length === 0"
      loading-title="正在加载模型价格"
      loading-description="读取模型目录、价格表、供应商与分组倍率。"
      :show-empty="!loading && visibleRows.length === 0"
      :empty-colspan="5"
      :empty-title="error ? '模型价格加载失败' : (rows.length ? '没有匹配的模型' : '暂无模型价格')"
      :empty-description="error || (rows.length ? '调整搜索关键词或筛选条件后再试。' : '点击右上角「刷新」读取模型目录与渠道模型。')"
      :table-class="wideLayout ? 'w-full min-w-[1120px] table-fixed text-left text-sm' : 'w-full uc-prices-table--cards text-left text-sm'"
      head-class="normal-case tracking-normal"
    >
      <template #colgroup>
        <col class="w-[31%]" />
        <col class="w-[23%]" />
        <col class="w-[20%]" />
        <col class="w-[12%]" />
        <col class="w-[14%]" />
      </template>
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">模型 / 厂商能力</th>
          <th class="py-3 pr-4">基础价 / 计价单位</th>
          <th class="py-3 pr-4" title="分组基础倍率 × 该模型特殊倍率（只读）">分组倍率（只读）</th>
          <th class="py-3 pr-4">上架</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="row in visibleRows" :key="row.model" class="uc-price-card border-t border-border align-top" :data-model="row.model">
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex items-start gap-2.5">
            <ProviderIcon :icon="vendorIconFor(row.model)" :name="vendorNameFor(row.model)" :size="28" class="mt-0.5 shrink-0" />
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-1.5">
                <p class="break-words text-sm font-medium text-foreground">{{ displayNameFor(row.model) }}</p>
                <StateBadge v-if="channelModels.includes(row.model)" tone="info" size="xs" shape="rounded">渠道模型</StateBadge>
                <StateBadge v-if="!row.saved" tone="warning" size="xs" shape="rounded">未定价</StateBadge>
                <StateBadge v-else-if="rowDirty(row)" tone="info" size="xs" shape="rounded">未保存</StateBadge>
              </div>
              <p class="mt-0.5 break-all font-mono text-[11px] text-muted-foreground">{{ row.model }}</p>
              <p class="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] text-muted-foreground">
                <span class="font-medium text-foreground/75">{{ vendorNameFor(row.model) }}</span>
                <template v-if="kindLabelFor(row.model)"><span>·</span><span>{{ kindLabelFor(row.model) }}</span></template>
                <template v-for="capability in capabilitiesFor(row.model)" :key="capability">
                  <span>·</span><span>{{ capabilityLabel(capability) }}</span>
                </template>
              </p>
              <div v-if="profileTagsFor(row.model).length" class="mt-1 flex flex-wrap items-center gap-1">
                <span
                  v-for="tag in profileTagsFor(row.model).slice(0, 3)"
                  :key="tag"
                  class="rounded-md bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground"
                >{{ tag }}</span>
                <span v-if="profileTagsFor(row.model).length > 3" class="text-[10px] text-muted-foreground">
                  +{{ profileTagsFor(row.model).length - 3 }}
                </span>
              </div>
            </div>
          </div>
        </td>

        <td class="py-3 pr-4 align-top">
          <div class="flex items-center gap-1.5">
            <Input
              v-model="row.draft.priceYuan"
              type="number"
              min="0"
              step="0.01"
              root-class="w-28 font-mono"
              :disabled="savingAll || savingModel === row.model"
              :aria-label="`${row.model} 单价（元）`"
            />
            <span class="text-xs text-muted-foreground">元</span>
          </div>
          <select
            v-model="row.draft.unit"
            class="mt-1.5 h-8 w-full min-w-[8rem] rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
            :disabled="savingAll || savingModel === row.model"
            :aria-label="`${row.model} 计价单位`"
          >
            <option v-for="option in PRICE_UNIT_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
          <p class="mt-1 text-[11px] text-muted-foreground">{{ draftPriceLabel(row) }}</p>
          <Input
            v-model="row.draft.note"
            block
            size="sm"
            maxlength="240"
            placeholder="备注（可选）"
            root-class="mt-1.5 text-[11px]"
            :disabled="savingAll || savingModel === row.model"
            :aria-label="`${row.model} 备注`"
          />
        </td>

        <td class="py-3 pr-4 align-top">
          <div v-if="groupRateRows(row.model).length" class="flex flex-wrap gap-1">
            <StateBadge
              v-for="rate in groupRateRows(row.model).slice(0, 3)"
              :key="rate.groupId"
              :tone="rate.hasSpecial ? 'warning' : 'muted'"
              size="xs"
              shape="rounded"
              :title="rateTitle(rate)"
            >
              {{ rate.groupName }} {{ formatMultiplier(rate.effectiveBp) }}{{ rate.hasSpecial ? ' · 特' : '' }}
            </StateBadge>
            <span
              v-if="groupRateRows(row.model).length > 3"
              class="text-[10px] text-muted-foreground"
              :title="groupRatesTitle(row.model)"
            >+{{ groupRateRows(row.model).length - 3 }} 个分组</span>
          </div>
          <span v-else class="text-[11px] text-muted-foreground">暂无分组</span>
        </td>

        <td class="py-3 pr-4 align-top">
          <div class="flex flex-col items-start gap-1.5">
            <Checkbox
              :model-value="row.draft.enabled"
              :disabled="savingAll || savingModel === row.model"
              :aria-label="`${row.model} 上架`"
              @update:model-value="row.draft.enabled = $event"
            >
              上架
            </Checkbox>
            <Button
              v-if="row.saved"
              size="xs"
              variant="outline"
              :disabled="savingAll || savingModel === row.model || rowDirty(row)"
              :title="rowDirty(row) ? '请先保存当前修改，再切换上架状态' : '立即切换上架/下架'"
              @click="toggleListing(row)"
            >
              {{ row.saved.enabled === false ? '立即上架' : '立即下架' }}
            </Button>
            <span v-else class="text-[10px] text-muted-foreground">保存后生效</span>
          </div>
        </td>

        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap justify-end gap-1.5">
            <Button
              size="xs"
              variant="outline"
              :disabled="savingAll || savingModel === row.model"
              title="编辑显示名称、厂商、标签、简介、请求参数与请求示例"
              @click="openProfile(row.model)"
            >
              模型资料
            </Button>
            <Button
              size="xs"
              variant="primary"
              :disabled="savingAll || savingModel === row.model || (row.saved !== null && !rowDirty(row))"
              @click="savePrice(row)"
            >
              {{ savingModel === row.model ? '保存中...' : (row.saved ? '保存' : '保存定价') }}
            </Button>
            <Button
              v-if="rowDirty(row)"
              size="xs"
              variant="outline"
              :disabled="savingAll || savingModel === row.model"
              @click="resetPrice(row)"
            >
              撤销
            </Button>
          </div>
        </td>
      </tr>

      <template #footer>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
          <span>单位说明：1M tokens = 每 1M tokens 的单价；张 = 每张图片；个视频 = 每个视频；秒视频 = 每秒视频。</span>
          <span>列表可滚动 · 显示 {{ visibleRows.length }} / {{ rows.length }} 个模型 · 最近保存 {{ latestUpdatedLabel }}</span>
        </div>
        <div
          v-if="dirtyCount > 0"
          class="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-primary/40 bg-primary/5 px-3 py-2"
        >
          <span class="text-xs font-medium text-foreground">有 {{ dirtyCount }} 项未保存更改（含未定价模型）</span>
          <Button size="sm" variant="primary" :disabled="saveAllDisabled" @click="saveAll">
            {{ savingAll ? '全部保存中...' : '保存全部更改（' + dirtyCount + '）' }}
          </Button>
        </div>
      </template>
    </TableShell>

    <ModelProfileEditorModal
      :open="profileEditorOpen"
      :model="profileEditorModel"
      @close="profileEditorOpen = false"
      @saved="onProfileSaved"
    />
    <ModelPriceSyncDialog
      :open="syncDialogOpen"
      @close="syncDialogOpen = false"
      @applied="onPriceSyncApplied"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, Input, TableShell } from 'nanocat-ui'
import type {
  AdminModelPriceSyncApplyResult,
  AdminGroupSpecialRate,
  AdminModelChannel,
  AdminModelPrice,
  AdminModelProfile,
  AdminModelVendor,
  AdminUserGroup,
  PriceUnit,
} from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import ProviderIcon from '@/user/components/ProviderIcon.vue'
import ModelProfileEditorModal from '@/views/user-center/ModelProfileEditorModal.vue'
import ModelPriceSyncDialog from '@/views/user-center/ModelPriceSyncDialog.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { useUserCenterWideLayout } from './userCenterResponsive'
import {
  PRICE_UNIT_OPTIONS,
  autoPriceUnit,
  centsToYuanInput,
  formatDateTime,
  formatMultiplier,
  formatPriceYuan,
  normalizeAllowedModels,
  parseYuanToCents,
  priceUnitOption,
} from '@/views/user-center/userCenterFormat'

interface PriceDraft {
  unit: PriceUnit
  priceYuan: string
  enabled: boolean
  note: string
}

interface PriceRow {
  model: string
  saved: AdminModelPrice | null
  draft: PriceDraft
}

interface GroupRateRow {
  groupId: number
  groupName: string
  baseBp: number
  specialBp: number
  effectiveBp: number
  hasSpecial: boolean
}

const KIND_LABELS: Record<string, string> = {
  chat: '对话',
  image: '图像',
  video: '视频',
  embedding: '嵌入',
  audio: '音频',
  other: '其他',
}

const CAPABILITY_LABELS: Record<string, string> = {
  text: '文本',
  chat: '对话',
  image: '图像',
  video: '视频',
  audio: '音频',
  embedding: '嵌入',
}

const toast = useToast()
const { layoutRoot, wideLayout } = useUserCenterWideLayout(1120)

const prices = ref<AdminModelPrice[]>([])
const catalogModels = ref<string[]>([])
const catalogImageModels = ref<string[]>([])
const channels = ref<AdminModelChannel[]>([])
const vendors = ref<AdminModelVendor[]>([])
const profiles = ref<AdminModelProfile[]>([])
const groups = ref<AdminUserGroup[]>([])
const specialRates = ref<AdminGroupSpecialRate[]>([])
const drafts = reactive<Record<string, PriceDraft>>({})
const loading = ref(false)
const error = ref('')
const catalogError = ref('')
const metaError = ref('')
const savingModel = ref('')
const savingAll = ref(false)
const syncDialogOpen = ref(false)
const profileEditorOpen = ref(false)
const profileEditorModel = ref('')
const modelQuery = ref('')
const vendorFilter = ref('all')
const groupFilter = ref('all')
const unitFilter = ref('all')
const statusFilter = ref('all')

const channelModels = computed(() => Array.from(new Set(
  channels.value.flatMap(channel => channel.models || []),
)))

const capabilityByModel = computed(() => {
  const map = new Map<string, string[]>()
  for (const channel of channels.value) {
    for (const model of channel.models || []) {
      const existing = map.get(model) || []
      for (const capability of channel.capabilities || []) {
        if (!existing.includes(capability)) existing.push(capability)
      }
      map.set(model, existing)
    }
  }
  return map
})

const imageModelNames = computed(() => {
  const names = new Set<string>(catalogImageModels.value)
  for (const channel of channels.value) {
    const capabilities = channel.capabilities || []
    if (!capabilities.includes('image') || capabilities.includes('text') || capabilities.includes('video')) continue
    for (const model of channel.models || []) names.add(model)
  }
  return names
})

const profilesByModel = computed(() => new Map(profiles.value.map(profile => [profile.model, profile])))

const vendorByModel = computed(() => {
  const map = new Map<string, string>()
  for (const vendor of vendors.value) {
    for (const model of vendor.models || []) map.set(model, vendor.name)
  }
  return map
})

const vendorByName = computed(() => new Map(vendors.value.map(vendor => [vendor.name, vendor])))

const rows = computed<PriceRow[]>(() => {
  const byModel = new Map(prices.value.map(item => [item.model, item]))
  const names: string[] = []
  for (const model of catalogModels.value) {
    if (model && !names.includes(model)) names.push(model)
  }
  for (const model of channelModels.value) {
    if (model && !names.includes(model)) names.push(model)
  }
  for (const item of prices.value) {
    if (item.model && !names.includes(item.model)) names.push(item.model)
  }
  return names.map((model) => {
    const saved = byModel.get(model) ?? null
    const draft = drafts[model] ?? draftFromServer(model, saved)
    return { model, saved, draft }
  })
})

const pricedCount = computed(() => rows.value.filter(row => row.saved !== null).length)
const unpricedCount = computed(() => rows.value.filter(row => row.saved === null).length)
const listedCount = computed(() => rows.value.filter(row => row.saved && row.saved.enabled !== false).length)
const unlistedCount = computed(() => rows.value.filter(row => row.saved && row.saved.enabled === false).length)
const dirtyCount = computed(() => rows.value.filter(row => rowDirty(row)).length)
const saveAllDisabled = computed(() => (
  dirtyCount.value === 0
  || loading.value
  || savingAll.value
  || Boolean(savingModel.value)
))

const selectedGroup = computed(() => (
  groups.value.find(group => String(group.id) === groupFilter.value) ?? null
))

const vendorOptions = computed(() => {
  const counts = new Map<string, number>()
  for (const row of rows.value) {
    const name = vendorNameFor(row.model)
    counts.set(name, (counts.get(name) || 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => {
      if (a.name === '站点模型' && b.name !== '站点模型') return 1
      if (b.name === '站点模型' && a.name !== '站点模型') return -1
      return b.count - a.count || a.name.localeCompare(b.name)
    })
})

const filtersActive = computed(() => (
  modelQuery.value.trim() !== ''
  || vendorFilter.value !== 'all'
  || groupFilter.value !== 'all'
  || unitFilter.value !== 'all'
  || statusFilter.value !== 'all'
))

const groupRatesByModel = computed(() => {
  const special = new Map<string, number>()
  for (const rate of specialRates.value) {
    special.set(`${rate.group_id}::${rate.model}`, Number(rate.multiplier_bp ?? 10000))
  }
  const map = new Map<string, GroupRateRow[]>()
  for (const row of rows.value) {
    map.set(row.model, groups.value.map((group) => {
      const baseBp = Number(group.multiplier_bp ?? 10000)
      const specialBp = special.get(`${group.id}::${row.model}`) ?? 10000
      return {
        groupId: group.id,
        groupName: group.name || group.code || `分组 #${group.id}`,
        baseBp,
        specialBp,
        effectiveBp: Math.round(baseBp * specialBp / 10000),
        hasSpecial: specialBp !== 10000,
      }
    }))
  }
  return map
})

const visibleRows = computed<PriceRow[]>(() => {
  const query = modelQuery.value.trim().toLowerCase()
  const vendor = vendorFilter.value
  const group = selectedGroup.value
  const unit = unitFilter.value
  const status = statusFilter.value
  return rows.value.filter((row) => {
    if (vendor !== 'all' && vendorNameFor(row.model) !== vendor) return false
    if (group && !groupAllowsModel(group, row.model)) return false
    if (unit !== 'all' && row.draft.unit !== unit) return false
    if (status === 'listed' && !(row.saved && row.saved.enabled !== false)) return false
    if (status === 'unlisted' && !(row.saved && row.saved.enabled === false)) return false
    if (status === 'priced' && row.saved === null) return false
    if (status === 'unpriced' && row.saved !== null) return false
    if (status === 'dirty' && !rowDirty(row)) return false
    if (query) {
      const profile = profilesByModel.value.get(row.model)
      const haystack = [
        row.model,
        profile?.display_name || '',
        vendorNameFor(row.model),
        profile?.kind || '',
        (profile?.tags || []).join(' '),
        profile?.description || '',
        row.saved?.note || '',
      ].join(' ').toLowerCase()
      if (!haystack.includes(query)) return false
    }
    return true
  })
})

const latestUpdatedLabel = computed(() => {
  let latest = ''
  let latestTime = -1
  for (const price of prices.value) {
    const time = new Date(price.updated_at || '').getTime()
    if (Number.isFinite(time) && time > latestTime) {
      latest = price.updated_at || ''
      latestTime = time
    }
  }
  return latest ? formatDateTime(latest) : '—'
})

function displayNameFor(model: string): string {
  return profilesByModel.value.get(model)?.display_name || model
}

function vendorNameFor(model: string): string {
  return profilesByModel.value.get(model)?.vendor?.trim() || vendorByModel.value.get(model) || '站点模型'
}

function vendorIconFor(model: string): string {
  return vendorByName.value.get(vendorNameFor(model))?.icon || ''
}

function kindLabelFor(model: string): string {
  const kind = profilesByModel.value.get(model)?.kind || ''
  if (!kind) return ''
  return KIND_LABELS[kind] || kind
}

function capabilitiesFor(model: string): string[] {
  return capabilityByModel.value.get(model) || []
}

function capabilityLabel(capability: string): string {
  return CAPABILITY_LABELS[String(capability || '').toLowerCase()] || String(capability || '')
}

function profileTagsFor(model: string): string[] {
  return profilesByModel.value.get(model)?.tags || []
}

function groupRateRows(model: string): GroupRateRow[] {
  return groupRatesByModel.value.get(model) || []
}

function rateTitle(rate: GroupRateRow): string {
  const base = `基础倍率 ${formatMultiplier(rate.baseBp)}`
  if (!rate.hasSpecial) return base
  return `${base} × 特殊倍率 ${formatMultiplier(rate.specialBp)} = ${formatMultiplier(rate.effectiveBp)}`
}

function groupRatesTitle(model: string): string {
  return groupRateRows(model)
    .map(rate => `${rate.groupName} ${formatMultiplier(rate.effectiveBp)}${rate.hasSpecial ? `（特殊 ${formatMultiplier(rate.specialBp)}）` : ''}`)
    .join('；')
}

function groupAllowsModel(group: AdminUserGroup, model: string): boolean {
  const allowed = normalizeAllowedModels(group.allowed_models)
  if (allowed.length === 0) return true
  return allowed.some((pattern) => {
    if (pattern === '*' || pattern === model) return true
    return pattern.endsWith('*') && model.startsWith(pattern.slice(0, -1))
  })
}

function clearFilters(): void {
  modelQuery.value = ''
  vendorFilter.value = 'all'
  groupFilter.value = 'all'
  unitFilter.value = 'all'
  statusFilter.value = 'all'
}

function openProfile(model: string): void {
  profileEditorModel.value = model
  profileEditorOpen.value = true
}

function onProfileSaved(detail: AdminModelProfile): void {
  profileEditorOpen.value = false
  const index = profiles.value.findIndex(profile => profile.model === detail.model)
  if (index >= 0) profiles.value.splice(index, 1, detail)
  else profiles.value.push(detail)
}

function defaultDraft(model: string, saved: AdminModelPrice | null): PriceDraft {
  if (saved) {
    return {
      unit: saved.unit,
      priceYuan: centsToYuanInput(saved.price_cents),
      enabled: saved.enabled !== false,
      note: saved.note || '',
    }
  }
  return {
    unit: autoPriceUnit(model, imageModelNames.value.has(model)),
    priceYuan: '0.1',
    enabled: true,
    note: '',
  }
}

function draftFromServer(model: string, saved: AdminModelPrice | null): PriceDraft {
  return defaultDraft(model, saved)
}

function rebuildDrafts() {
  const names = new Set(rows.value.map(row => row.model))
  for (const key of Object.keys(drafts)) {
    if (!names.has(key)) delete drafts[key]
  }
  for (const row of rows.value) {
    drafts[row.model] = draftFromServer(row.model, row.saved)
  }
}

function rowDirty(row: PriceRow): boolean {
  const saved = row.saved
  if (!saved) return true
  const cents = parseYuanToCents(row.draft.priceYuan)
  return row.draft.unit !== saved.unit
    || cents === null
    || cents !== saved.price_cents
    || row.draft.enabled !== (saved.enabled !== false)
    || row.draft.note !== (saved.note || '')
}

function draftPriceLabelFromDraft(draft: PriceDraft): string {
  const cents = parseYuanToCents(draft.priceYuan)
  if (cents === null || cents < 0) return '金额格式不正确，请输入最多两位小数的元金额'
  return `${formatPriceYuan(cents)} 元 / ${priceUnitOption(draft.unit).suffix}`
}

function draftPriceLabel(row: PriceRow): string {
  return draftPriceLabelFromDraft(row.draft)
}

function validateDraft(draft: PriceDraft): { ok: boolean; cents: number | null; message: string } {
  const cents = parseYuanToCents(draft.priceYuan)
  if (cents === null) {
    return { ok: false, cents: null, message: '单价格式不正确：请输入元金额，最多两位小数（例如 0.1）' }
  }
  if (cents < 0) return { ok: false, cents: null, message: '单价不能为负数' }
  return { ok: true, cents, message: '' }
}

function resetPrice(row: PriceRow) {
  drafts[row.model] = draftFromServer(row.model, row.saved)
}

function applySavedPrice(
  model: string,
  draft: PriceDraft,
  cents: number,
  updatedAt?: string,
): AdminModelPrice {
  const existing = prices.value.find(item => item.model === model)
  const saved: AdminModelPrice = {
    model,
    unit: draft.unit,
    price_cents: cents,
    enabled: draft.enabled,
    note: draft.note,
    updated_at: updatedAt || existing?.updated_at,
  }
  const index = prices.value.findIndex(item => item.model === model)
  if (index >= 0) prices.value.splice(index, 1, saved)
  else prices.value.push(saved)
  drafts[model] = draftFromServer(model, saved)
  return saved
}

async function persistPrice(model: string, draft: PriceDraft, cents: number): Promise<AdminModelPrice> {
  const saved = await userCenterAdminApi.saveModelPrice(model, {
    unit: draft.unit,
    price_cents: cents,
    enabled: draft.enabled,
    note: draft.note,
  })
  return applySavedPrice(model, draft, cents, saved.updated_at)
}

async function load() {
  loading.value = true
  error.value = ''
  metaError.value = ''
  try {
    const [priceResult, catalogResult, channelResult, vendorResult, profileResult, groupResult, specialResult] =
      await Promise.allSettled([
        userCenterAdminApi.listModelPrices(),
        userCenterAdminApi.modelCatalog(),
        userCenterAdminApi.listModelChannels(),
        userCenterAdminApi.listModelVendors(),
        userCenterAdminApi.listModelProfiles(),
        userCenterAdminApi.listUserGroups(),
        userCenterAdminApi.listGroupSpecialRates(),
      ] as const)

    if (priceResult.status === 'fulfilled') {
      prices.value = priceResult.value
    } else {
      error.value = errorMessage(priceResult.reason, '模型价格加载失败')
      toast.error(error.value)
    }

    if (catalogResult.status === 'fulfilled') {
      catalogModels.value = [...(catalogResult.value.all_models || [])]
      catalogImageModels.value = [...(catalogResult.value.image_models || [])]
      catalogError.value = ''
    } else {
      catalogError.value = errorMessage(catalogResult.reason, '模型目录加载失败')
      toast.warning('模型目录加载失败，仅显示已配置价格的模型与渠道模型')
    }

    if (channelResult.status === 'fulfilled') {
      channels.value = channelResult.value
    } else {
      channels.value = []
      const message = errorMessage(channelResult.reason, '渠道模型加载失败')
      catalogError.value = catalogError.value ? `${catalogError.value}；${message}` : message
      toast.warning('渠道模型加载失败，渠道模型徽标与能力信息暂不可用')
    }

    const optionalErrors: string[] = []
    if (vendorResult.status === 'fulfilled') {
      vendors.value = vendorResult.value
    } else {
      vendors.value = []
      optionalErrors.push(`模型供应商（${errorMessage(vendorResult.reason, '加载失败')}）`)
    }
    if (profileResult.status === 'fulfilled') {
      profiles.value = profileResult.value
    } else {
      profiles.value = []
      optionalErrors.push(`模型资料（${errorMessage(profileResult.reason, '加载失败')}）`)
    }
    if (groupResult.status === 'fulfilled') {
      groups.value = groupResult.value
    } else {
      groups.value = []
      optionalErrors.push(`用户分组（${errorMessage(groupResult.reason, '加载失败')}）`)
    }
    if (specialResult.status === 'fulfilled') {
      specialRates.value = specialResult.value
    } else {
      specialRates.value = []
      optionalErrors.push(`特殊倍率（${errorMessage(specialResult.reason, '加载失败')}）`)
    }
    if (optionalErrors.length) {
      metaError.value = `辅助数据加载失败：${optionalErrors.join('；')}。对应筛选、厂商/资料或分组倍率信息可能不完整。`
      toast.warning('部分辅助数据加载失败，相关筛选与倍率信息可能不完整')
    }
  } finally {
    rebuildDrafts()
    loading.value = false
  }

  // If a filter points to data that no longer exists, reset it.
  if (vendorFilter.value !== 'all' && !vendorOptions.value.some(option => option.name === vendorFilter.value)) {
    vendorFilter.value = 'all'
  }
  if (groupFilter.value !== 'all' && !groups.value.some(group => String(group.id) === groupFilter.value)) {
    groupFilter.value = 'all'
  }
}

function reload() {
  return load()
}

async function onPriceSyncApplied(result: AdminModelPriceSyncApplyResult): Promise<void> {
  // A sync write changes server-side prices/profiles. Reload them, but keep
  // any unrelated unsaved row edits so the refresh cannot silently discard
  // work the admin had in progress before opening the sync dialog.
  const preserved: Record<string, PriceDraft> = {}
  const appliedModels = new Set((result.applied || []).map(row => row.model))
  let dropped = 0
  for (const row of rows.value) {
    if (!rowDirty(row)) continue
    // Unpriced rows are always "dirty" because they carry a default draft;
    // only preserve values the admin actually changed.
    const serverDefault = draftFromServer(row.model, row.saved)
    const isDefaultDraft = row.draft.unit === serverDefault.unit
      && row.draft.priceYuan === serverDefault.priceYuan
      && row.draft.enabled === serverDefault.enabled
      && row.draft.note === serverDefault.note
    if (isDefaultDraft) continue
    if (appliedModels.has(row.model)) {
      // The sync apply just replaced this model's saved price; the fresh
      // server value is the source of truth from now on.
      dropped += 1
      continue
    }
    preserved[row.model] = { ...row.draft }
  }
  await load()
  let kept = 0
  const names = new Set(rows.value.map(row => row.model))
  for (const [model, draft] of Object.entries(preserved)) {
    if (!names.has(model)) continue
    drafts[model] = draft
    kept += 1
  }
  if (kept > 0 || dropped > 0) {
    const applied = result.applied_count ?? 0
    const parts: string[] = []
    if (applied > 0) parts.push(`已刷新同步结果（应用 ${applied} 项）`)
    if (kept > 0) parts.push(`保留 ${kept} 项未保存的行内修改`)
    if (dropped > 0) parts.push(`${dropped} 项被同步覆盖的草稿已丢弃`)
    if (parts.length > 0) toast.warning(parts.join('，'))
  }
}

async function savePrice(row: PriceRow) {
  const draft: PriceDraft = { ...row.draft }
  const check = validateDraft(draft)
  if (!check.ok || check.cents === null) {
    toast.error(check.message)
    return
  }
  savingModel.value = row.model
  try {
    await persistPrice(row.model, draft, check.cents)
    toast.success(`已保存 ${row.model} 的价格：${draftPriceLabelFromDraft(draft)}`)
  } catch (err) {
    toast.error(errorMessage(err, '保存模型价格失败'))
  } finally {
    savingModel.value = ''
  }
}

async function toggleListing(row: PriceRow): Promise<void> {
  if (!row.saved || rowDirty(row) || savingAll.value || savingModel.value) return
  const nextEnabled = row.saved.enabled === false
  savingModel.value = row.model
  try {
    const saved = await userCenterAdminApi.saveModelPrice(row.model, {
      unit: row.saved.unit,
      price_cents: row.saved.price_cents,
      enabled: nextEnabled,
      note: row.saved.note || '',
    })
    applySavedPrice(row.model, {
      unit: saved.unit,
      priceYuan: centsToYuanInput(saved.price_cents),
      enabled: saved.enabled !== false,
      note: saved.note || '',
    }, saved.price_cents, saved.updated_at)
    toast.success(nextEnabled ? `已上架 ${row.model}` : `已下架 ${row.model}`)
  } catch (err) {
    toast.error(errorMessage(err, '切换上架状态失败'))
  } finally {
    savingModel.value = ''
  }
}

async function saveAll() {
  if (saveAllDisabled.value) return
  const targets = rows.value.filter(row => rowDirty(row))
  if (targets.length === 0) return

  // Validate everything first so a typo in one row does not cause a partial save.
  for (const row of targets) {
    const check = validateDraft(row.draft)
    if (!check.ok) {
      toast.error(`「${row.model}」${check.message}`)
      return
    }
  }

  savingAll.value = true
  const failures: { model: string; message: string; draft: PriceDraft }[] = []
  let succeeded = 0
  try {
    for (const row of targets) {
      const draft: PriceDraft = { ...row.draft }
      const check = validateDraft(draft)
      if (!check.ok || check.cents === null) {
        failures.push({ model: row.model, message: check.message, draft })
        continue
      }
      savingModel.value = row.model
      try {
        await persistPrice(row.model, draft, check.cents)
        succeeded += 1
      } catch (err) {
        failures.push({ model: row.model, message: errorMessage(err, '保存模型价格失败'), draft })
      } finally {
        savingModel.value = ''
      }
    }

    // Refresh server prices after a batch save. Failed drafts are restored
    // afterwards so the admin can fix and retry them without re-entering.
    if (succeeded > 0) await load()
    for (const failure of failures) {
      if (failure.model in drafts) drafts[failure.model] = { ...failure.draft }
    }

    if (failures.length === 0) {
      toast.success(`已保存全部 ${succeeded} 项模型价格`)
    } else if (succeeded === 0) {
      toast.error(`保存失败：${failures[0].model} · ${failures[0].message}`)
    } else {
      toast.warning(`已保存 ${succeeded} 项，${failures.length} 项失败：${failures.map(item => item.model).join('、')}`)
    }
  } finally {
    savingModel.value = ''
    savingAll.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
/*
 * Tables below 1120px of usable content width become cards. This is driven by
 * the measured content width (not a viewport breakpoint), because the admin
 * shell changes its sidebar/padding at different viewport sizes.
 */
.uc-prices-compact :deep(.table-shell__scroll) {
  overflow-x: visible;
}

.uc-prices-compact :deep(.uc-prices-table--cards) {
  display: block;
  width: 100%;
  min-width: 0;
}

.uc-prices-compact :deep(.uc-prices-table--cards > colgroup),
.uc-prices-compact :deep(.uc-prices-table--cards > thead) {
  display: none;
}

.uc-prices-compact :deep(.uc-prices-table--cards > tbody) {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.uc-prices-compact :deep(.uc-prices-table--cards > tbody > tr) {
  display: block;
  min-width: 0;
  padding: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--card));
}

.uc-prices-compact :deep(.uc-prices-table--cards > tbody > tr > td) {
  display: block;
  min-width: 0;
  padding: 0 !important;
  border: 0 !important;
}

.uc-prices-compact :deep(.uc-prices-table--cards > tbody > tr.uc-price-card) {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-areas:
    'model'
    'price'
    'group'
    'listing'
    'action';
  gap: 10px;
}

.uc-prices-compact :deep(.uc-price-card > td:nth-child(1)) { grid-area: model; }
.uc-prices-compact :deep(.uc-price-card > td:nth-child(2)) { grid-area: price; }
.uc-prices-compact :deep(.uc-price-card > td:nth-child(3)) { grid-area: group; }
.uc-prices-compact :deep(.uc-price-card > td:nth-child(4)) { grid-area: listing; }
.uc-prices-compact :deep(.uc-price-card > td:nth-child(5)) { grid-area: action; }

.uc-prices-compact :deep(.uc-price-card > td:nth-child(2)::before),
.uc-prices-compact :deep(.uc-price-card > td:nth-child(3)::before) {
  display: block;
  margin-bottom: 4px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 600;
  line-height: 1.4;
}

.uc-prices-compact :deep(.uc-price-card > td:nth-child(2)::before) { content: '基础价 / 计价单位'; }
.uc-prices-compact :deep(.uc-price-card > td:nth-child(3)::before) { content: '分组倍率（只读）'; }

.uc-prices-compact :deep(.uc-price-card > td:nth-child(4) > div) {
  flex-direction: row;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.uc-prices-compact :deep(.uc-price-card > td:nth-child(5) > div) {
  justify-content: flex-start;
}
</style>
