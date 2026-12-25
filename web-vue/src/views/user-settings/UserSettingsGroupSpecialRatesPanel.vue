<template>
  <div class="space-y-4">
    <PanelHeader title="分组特殊倍率" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          为「用户分组 × 模型」设置叠加倍率：最终倍率 = 分组倍率 × 分组特殊倍率。例如分组倍率 1、特殊倍率 0.5，则调用该模型时按 5 折计费；未设置时特殊倍率为 1 倍。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="loadAll">{{ loading ? '刷新中…' : '刷新' }}</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="loadAll">重试</Button>
      </div>
    </CalloutBox>

    <div v-if="groups.length" class="rounded-2xl border border-border bg-card p-4 sm:p-5">
      <div class="grid gap-3 lg:grid-cols-[1.1fr_1.4fr_0.7fr_auto] lg:items-end">
        <label class="text-xs font-medium text-muted-foreground">
          用户分组
          <select
            v-model="selectedGroupId"
            class="mt-2 h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
            :disabled="saving"
          >
            <option v-for="group in groups" :key="group.id" :value="group.id">
              {{ group.name || group.code }}（{{ group.code }}）· 倍率 {{ bpToText(group.multiplier_bp) }}
            </option>
          </select>
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          模型
          <select
            v-model="model"
            class="mt-2 h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
            :disabled="saving"
          >
            <option v-for="item in modelOptions" :key="item.model" :value="item.model">{{ item.model }}</option>
          </select>
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          特殊倍率（倍）
          <Input v-model="multiplierText" type="number" min="0" max="10" step="0.01" block placeholder="1" root-class="mt-2 font-mono" />
        </label>
        <Button size="sm" variant="primary" :disabled="saving || !selectedGroupId || !model || parsedMultiplier === null" @click="saveRate">
          {{ saving ? '保存中…' : '设置 / 更新' }}
        </Button>
      </div>
      <p class="mt-2 text-[11px] text-muted-foreground">
        例如：分组倍率 0.2、特殊倍率 0.5，则此模型倍率为 0.1，即 0.1 倍基础价。保存后只影响该分组用户的这个模型。
      </p>
    </div>

    <div v-if="currentGroup" class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">{{ currentGroup.name || currentGroup.code }} 的特殊倍率规则</p>
        <p class="text-xs text-muted-foreground">分组倍率 {{ bpToText(currentGroup.multiplier_bp) }} 倍</p>
      </div>
      <div v-if="loading" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载特殊倍率…</div>
      <div v-else-if="!currentRules.length" class="px-4 py-8 text-center text-xs text-muted-foreground">
        该分组还没有特殊倍率规则；未设置时所有模型都按分组倍率计算。
      </div>
      <div v-else class="divide-y divide-border">
        <div v-for="rule in currentRules" :key="rule.model" class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div class="min-w-0">
            <p class="break-all font-mono text-xs font-medium text-foreground">{{ rule.model }}</p>
            <p class="mt-1 text-[11px] text-muted-foreground">
              特殊倍率 {{ bpToText(rule.multiplier_bp) }} 倍 · 叠加分组倍率后 {{ effectiveText(rule.multiplier_bp) }} 倍
            </p>
          </div>
          <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="deletingModel === rule.model" @click="removeRule(rule)">
            {{ deletingModel === rule.model ? '删除中…' : '删除' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminGroupSpecialRate, AdminModelPrice, AdminUserGroup } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const groups = ref<AdminUserGroup[]>([])
const prices = ref<AdminModelPrice[]>([])
const rules = ref<AdminGroupSpecialRate[]>([])
const selectedGroupId = ref<number | null>(null)
const model = ref('')
const multiplierText = ref('1')
const loading = ref(false)
const saving = ref(false)
const deletingModel = ref('')
const error = ref('')

const modelOptions = computed(() => {
  const names = new Set<string>(prices.value.map(item => item.model))
  for (const rule of rules.value) names.add(rule.model)
  for (const name of names) {
    if (!prices.value.some(item => item.model === name)) names.delete(name)
  }
  return [...names].sort().map(name => ({ model: name }))
})
const parsedMultiplier = computed(() => {
  const raw = multiplierText.value.trim()
  if (!/^\d+(?:\.\d{1,4})?$/.test(raw)) return null
  const value = Number(raw)
  return Number.isFinite(value) && value >= 0 && value <= 10 ? value : null
})
const currentGroup = computed(() => groups.value.find(group => group.id === selectedGroupId.value) || null)
const currentRules = computed(() => rules.value.filter(rule => rule.group_id === selectedGroupId.value))

function bpToText(bp: number | null | undefined): string {
  const value = Number(bp ?? 10000)
  return (Number.isFinite(value) ? value / 10000 : 1).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

function effectiveText(bp: number): string {
  const groupBp = Number(currentGroup.value?.multiplier_bp ?? 10000)
  const combined = groupBp * Number(bp) / 100000000
  return `${combined.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const [groupRows, priceRows, rateRows] = await Promise.all([
      userCenterAdminApi.listUserGroups(),
      userCenterAdminApi.listModelPrices(),
      userCenterAdminApi.listGroupSpecialRates(),
    ])
    groups.value = groupRows
    prices.value = priceRows
    rules.value = rateRows
    if (!groups.value.some(group => group.id === selectedGroupId.value)) {
      selectedGroupId.value = groups.value.find(group => group.is_default)?.id ?? groups.value[0]?.id ?? null
    }
    if (!model.value || !modelOptions.value.some(item => item.model === model.value)) {
      model.value = modelOptions.value[0]?.model || ''
    }
  } catch (err) {
    error.value = errorMessage(err, '分组特殊倍率加载失败')
  } finally {
    loading.value = false
  }
}

async function saveRate() {
  if (!selectedGroupId.value || !model.value || parsedMultiplier.value === null || saving.value) return
  saving.value = true
  try {
    await userCenterAdminApi.setGroupSpecialRate(selectedGroupId.value, model.value, parsedMultiplier.value)
    toast.success('分组特殊倍率已保存')
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err, '保存分组特殊倍率失败'))
  } finally {
    saving.value = false
  }
}

async function removeRule(rule: AdminGroupSpecialRate) {
  const confirmed = await confirmDialog.ask({
    title: '删除分组特殊倍率',
    message: `确定删除「${rule.model}」在这个分组的特殊倍率吗？删除后将恢复为分组倍率。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  deletingModel.value = rule.model
  try {
    await userCenterAdminApi.deleteGroupSpecialRate(rule.group_id, rule.model)
    toast.success('特殊倍率已删除')
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err, '删除分组特殊倍率失败'))
  } finally {
    deletingModel.value = ''
  }
}

onMounted(() => {
  void loadAll()
})
</script>
