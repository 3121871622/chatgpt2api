<template>
  <div class="space-y-4">
    <PanelHeader title="模型价格" align="start">
      <template #copy>
        <p class="mt-1 max-w-5xl text-xs leading-5 text-muted-foreground">
          单价按「元」填写，后台按「分」保存：0.1 元 = 10 分。token 按每 1M tokens 计费，图片按张、视频按个或按秒。
          修改后点击右上角「保存全部更改」统一保存（每行也可单独保存）；「一键初始化」只把缺失的目录模型补为 0.1 元，不覆盖已有价格。
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">
          模型目录 {{ rows.length }} 个（渠道模型 {{ channelModels.length }} 个） · 已定价 {{ prices.length }} 个 · 未定价 {{ unpricedCount }} 个
        </p>
        <p class="mt-1 text-[11px] text-muted-foreground">
          「上架」控制模型是否在用户端模型广场展示并允许调用：下架后隐藏且请求会被拒绝。每行操作列的「立即上架 / 立即下架」可一键切换；也可勾选「上架」后点保存。每行的「模型资料」可编辑显示名称、厂商、标签、说明、请求参数和 API 请求示例。
        </p>
      </template>
      <template #actions>
        <Button
          size="sm"
          variant="outline"
          :disabled="loading || seeding || savingAll || Boolean(savingModel)"
          @click="reload"
        >
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
        <Button
          size="sm"
          variant="outline"
          :disabled="loading || seeding || savingAll || Boolean(savingModel)"
          title="调用 seed-defaults：仅补缺失模型为默认 0.1 元（10 分），不覆盖已配置价格；完成后会重新加载列表"
          @click="seedDefaults"
        >
          {{ seeding ? '初始化中...' : '一键初始化全部模型 0.1 元' }}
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
      模型目录加载失败：{{ catalogError }}。当前仅展示已配置价格的模型，请刷新后重试。
    </CalloutBox>

    <div class="flex flex-wrap items-center gap-2">
      <Input v-model="modelQuery" block root-class="min-w-[15rem] flex-1 sm:max-w-xs" placeholder="搜索模型名或备注" aria-label="搜索模型" />
      <select v-model="unitFilter" class="h-10 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="计价单位筛选">
        <option value="all">全部计价单位</option>
        <option v-for="option in PRICE_UNIT_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
      </select>
      <select v-model="priceStateFilter" class="h-10 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="定价状态筛选">
        <option value="all">全部状态</option>
        <option value="priced">已定价</option>
        <option value="unpriced">未定价</option>
        <option value="enabled">已上架</option>
        <option value="disabled">已下架</option>
      </select>
      <span class="text-xs text-muted-foreground">显示 {{ visibleRows.length }} / {{ rows.length }} 个模型</span>
    </div>

    <TableShell
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      scroll-class="max-h-[min(36rem,62dvh)] overflow-y-auto"
      :loading="loading && rows.length === 0"
      loading-title="正在加载模型价格"
      loading-description="读取模型价格表与当前模型目录。"
      :show-empty="!loading && visibleRows.length === 0"
      :empty-colspan="5"
      :empty-title="error ? '模型价格加载失败' : (rows.length ? '没有匹配的模型' : '暂无模型价格')"
      :empty-description="error || (rows.length ? '调整搜索关键词或筛选条件后再试。' : '点击右上角「一键初始化全部模型 0.1 元」，或刷新模型目录后再试。')"
      table-class="w-full min-w-[980px] text-left text-sm"
      head-class="normal-case tracking-normal"
    >
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">模型</th>
          <th class="py-3 pr-4">计价单位</th>
          <th class="py-3 pr-4">单价（元）与售价</th>
          <th class="py-3 pr-4">上架</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="row in visibleRows" :key="row.model" class="border-t border-border">
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap items-center gap-2">
            <p class="break-all font-mono text-xs font-medium text-foreground">{{ row.model }}</p>
            <StateBadge v-if="channelModels.includes(row.model)" tone="info" size="xs" shape="rounded">渠道模型</StateBadge>
            <StateBadge v-if="!row.saved" tone="warning" size="xs" shape="rounded">未定价</StateBadge>
            <StateBadge v-else-if="rowDirty(row)" tone="info" size="xs" shape="rounded">未保存修改</StateBadge>
          </div>
          <p v-if="row.saved?.note" class="mt-1 break-words text-[11px] text-muted-foreground">{{ row.saved.note }}</p>
        </td>
        <td class="py-3 pr-4 align-top">
          <select
            v-model="row.draft.unit"
            class="h-10 min-w-[8.5rem] rounded-lg border border-border bg-card px-2 text-sm text-foreground outline-none focus:border-primary"
            :disabled="savingAll || savingModel === row.model"
            :aria-label="`${row.model} 计价单位`"
          >
            <option v-for="option in PRICE_UNIT_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </td>
        <td class="py-3 pr-4 align-top">
          <div class="flex flex-wrap items-center gap-2">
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
          <p class="mt-1 text-[11px] text-muted-foreground">{{ draftPriceLabel(row) }}</p>
        </td>
        <td class="py-3 pr-4 align-top">
          <Checkbox
            :model-value="row.draft.enabled"
            :disabled="savingAll || savingModel === row.model"
            :aria-label="`${row.model} 上架`"
            @update:model-value="row.draft.enabled = $event"
          >
            上架
          </Checkbox>
        </td>
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap justify-end gap-1.5">
            <Button size="xs" variant="outline" :disabled="savingAll || savingModel === row.model" @click="openProfile(row.model)">
              模型资料
            </Button>
            <Button
              v-if="row.saved"
              size="xs"
              variant="outline"
              :disabled="savingAll || savingModel === row.model || rowDirty(row)"
              :title="rowDirty(row) ? '请先保存当前价格修改，再切换上架状态' : '立即切换上架/下架'"
              @click="toggleListing(row)"
            >
              {{ row.saved.enabled === false ? '立即上架' : '立即下架' }}
            </Button>
            <Button
              size="xs"
              variant="primary"
              :disabled="savingAll || savingModel === row.model || seeding || (row.saved !== null && !rowDirty(row))"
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
          <span>列表可滚动 · 共 {{ rows.length }} 个模型</span>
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
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, Input, TableShell } from 'nanocat-ui'
import type { AdminModelPrice, PriceUnit } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import ModelProfileEditorModal from '@/views/user-center/ModelProfileEditorModal.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import {
  PRICE_UNIT_OPTIONS,
  autoPriceUnit,
  centsToYuanInput,
  formatPriceYuan,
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

const toast = useToast()

const prices = ref<AdminModelPrice[]>([])
const catalogModels = ref<string[]>([])
const catalogImageModels = ref<string[]>([])
const channelModels = ref<string[]>([])
const drafts = reactive<Record<string, PriceDraft>>({})
const loading = ref(false)
const error = ref('')
const catalogError = ref('')
const savingModel = ref('')
const savingAll = ref(false)
const seeding = ref(false)
const profileEditorOpen = ref(false)
const profileEditorModel = ref('')
const modelQuery = ref('')
const unitFilter = ref('all')
const priceStateFilter = ref('all')

const rows = computed<PriceRow[]>(() => {
  const byModel = new Map(prices.value.map(item => [item.model, item]))
  const names: string[] = []
  for (const model of catalogModels.value) {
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

const visibleRows = computed<PriceRow[]>(() => {
  const query = modelQuery.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (query && !row.model.toLowerCase().includes(query) && !(row.saved?.note || '').toLowerCase().includes(query)) {
      return false
    }
    if (unitFilter.value !== 'all' && row.draft.unit !== unitFilter.value) return false
    if (priceStateFilter.value === 'priced' && row.saved === null) return false
    if (priceStateFilter.value === 'unpriced' && row.saved !== null) return false
    if (priceStateFilter.value === 'enabled' && row.draft.enabled === false) return false
    if (priceStateFilter.value === 'disabled' && row.draft.enabled !== false) return false
    return true
  })
})

const unpricedCount = computed(() => rows.value.filter(row => row.saved === null).length)
const dirtyCount = computed(() => rows.value.filter(row => rowDirty(row)).length)
const saveAllDisabled = computed(() => (
  dirtyCount.value === 0
  || loading.value
  || seeding.value
  || savingAll.value
  || Boolean(savingModel.value)
))

function openProfile(model: string): void {
  profileEditorModel.value = model
  profileEditorOpen.value = true
}

function onProfileSaved(): void {
  profileEditorOpen.value = false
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
    unit: autoPriceUnit(model, catalogImageModels.value.includes(model)),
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

function applySavedPrice(model: string, draft: PriceDraft, cents: number): AdminModelPrice {
  const existing = prices.value.find(item => item.model === model)
  const saved: AdminModelPrice = {
    model,
    unit: draft.unit,
    price_cents: cents,
    enabled: draft.enabled,
    note: draft.note,
    updated_at: existing?.updated_at,
  }
  const index = prices.value.findIndex(item => item.model === model)
  if (index >= 0) prices.value.splice(index, 1, saved)
  else prices.value.push(saved)
  drafts[model] = draftFromServer(model, saved)
  return saved
}

async function persistPrice(model: string, draft: PriceDraft, cents: number): Promise<AdminModelPrice> {
  await userCenterAdminApi.saveModelPrice(model, {
    unit: draft.unit,
    price_cents: cents,
    enabled: draft.enabled,
    note: draft.note,
  })
  return applySavedPrice(model, draft, cents)
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [priceResult, catalogResult, channelResult] = await Promise.allSettled([
      userCenterAdminApi.listModelPrices(),
      userCenterAdminApi.modelCatalog(),
      userCenterAdminApi.listModelChannels(),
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
      toast.warning('模型目录加载失败，仅显示已配置价格的模型')
    }
    if (channelResult.status === 'fulfilled') {
      const channels = channelResult.value
      const names = Array.from(new Set(channels.flatMap((channel) => channel.models || [])))
      channelModels.value = names
      const imageNames = channels
        .filter((channel) => {
          const capabilities = channel.capabilities || []
          return capabilities.includes('image') && !capabilities.includes('text') && !capabilities.includes('video')
        })
        .flatMap((channel) => channel.models || [])
      catalogModels.value = Array.from(new Set([...catalogModels.value, ...names]))
      catalogImageModels.value = Array.from(new Set([...catalogImageModels.value, ...imageNames]))
    } else {
      channelModels.value = []
      const message = errorMessage(channelResult.reason, '渠道模型加载失败')
      catalogError.value = catalogError.value ? `${catalogError.value}；${message}` : message
      toast.warning('渠道模型加载失败，暂只显示模型目录与已配置价格的模型')
    }
  } finally {
    rebuildDrafts()
    loading.value = false
  }
}

function reload() {
  return load()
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
    }, saved.price_cents)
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

async function seedDefaults() {
  seeding.value = true
  try {
    const response = await userCenterAdminApi.seedDefaultModelPrices()
    let created = 0
    if (response && typeof response === 'object') {
      const value = Number((response as Record<string, unknown>).created)
      if (Number.isFinite(value)) created = value
    }
    if (created > 0) toast.success(`已补全 ${created} 个模型为默认 0.1 元`)
    else toast.info('模型价格已是最新，没有缺失的模型')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '初始化默认模型价格失败'))
  } finally {
    seeding.value = false
  }
}

onMounted(() => {
  void load()
})
</script>
