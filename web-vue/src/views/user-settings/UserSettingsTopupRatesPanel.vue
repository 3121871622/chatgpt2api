<template>
  <div class="space-y-4">
    <PanelHeader title="充值倍率" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          设置用户充值到账的倍率。例如充值 100 元、倍率 0.95 时到账 95 元；倍率 1 为原价，未设置也按 1 倍。只影响设置后的新充值订单，已支付订单不会重算。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">分组充值倍率</p>
        <p class="text-xs text-muted-foreground">当前用户所属分组的倍率决定充到账金额</p>
      </div>
      <div v-if="loading && !groups.length" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载分组充值倍率…</div>
      <div v-else-if="!groups.length" class="px-4 py-8 text-center text-xs text-muted-foreground">还没有用户分组。</div>
      <div v-else class="divide-y divide-border">
        <div v-for="group in groups" :key="group.group_id" class="flex flex-wrap items-end justify-between gap-3 px-4 py-3">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <p class="break-words text-sm font-medium text-foreground">{{ group.group_name || group.group_code }}</p>
              <StateBadge v-if="group.is_custom" tone="info" size="xs" shape="rounded">自定义</StateBadge>
            </div>
            <p class="mt-1 text-[11px] text-muted-foreground">分组编码 {{ group.group_code }} · 默认 1 倍</p>
          </div>
          <div class="flex flex-wrap items-end gap-2">
            <Input
              v-model="drafts[group.group_id]"
              type="number"
              min="0.0001"
              max="10"
              step="0.01"
              root-class="w-28 font-mono"
              :aria-label="`${group.group_name || group.group_code} 充值倍率`"
            />
            <Button size="xs" variant="primary" :disabled="savingId === group.group_id" @click="save(group)">
              {{ savingId === group.group_id ? '保存中…' : '保存' }}
            </Button>
            <Button v-if="group.is_custom" size="xs" variant="outline" :disabled="savingId === group.group_id" @click="reset(group)">恢复 1 倍</Button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminGroupTopupRate } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

const toast = useToast()
const loading = ref(false)
const error = ref('')
const groups = ref<AdminGroupTopupRate[]>([])
const drafts = reactive<Record<number, string>>({})
const savingId = ref<number | null>(null)

function rateText(bp: number | null | undefined): string {
  const value = Number(bp ?? 10000) / 10000
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

function parseRate(value: string): number | null {
  const raw = value.trim()
  if (!/^\d+(?:\.\d{1,4})?$/.test(raw)) return null
  const number = Number(raw)
  return Number.isFinite(number) && number > 0 && number <= 10 ? number : null
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const rows = await userCenterAdminApi.listGroupTopupRates()
    groups.value = rows
    for (const row of rows) drafts[row.group_id] = rateText(row.multiplier_bp)
  } catch (err) {
    error.value = errorMessage(err, '分组充值倍率加载失败')
  } finally {
    loading.value = false
  }
}

async function save(group: AdminGroupTopupRate) {
  const value = parseRate(drafts[group.group_id] || '')
  if (value === null) {
    toast.error('充值倍率必须大于 0 且不超过 10，例如 0.95 或 1')
    return
  }
  savingId.value = group.group_id
  try {
    await userCenterAdminApi.setGroupTopupRate(group.group_id, value)
    toast.success('充值倍率已保存')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '保存充值倍率失败'))
  } finally {
    savingId.value = null
  }
}

async function reset(group: AdminGroupTopupRate) {
  savingId.value = group.group_id
  try {
    await userCenterAdminApi.deleteGroupTopupRate(group.group_id)
    toast.success('已恢复为 1 倍')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '恢复充值倍率失败'))
  } finally {
    savingId.value = null
  }
}

onMounted(() => { void load() })
</script>
