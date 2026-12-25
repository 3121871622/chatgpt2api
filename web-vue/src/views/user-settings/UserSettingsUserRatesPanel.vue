<template>
  <div class="space-y-4">
    <PanelHeader title="用户专属倍率" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          为指定用户设置个人价格倍率。设置后该用户的调用价格按此倍率计算，覆盖其所属分组倍率；分组特殊倍率仍继续叠加。留空或未设置时使用分组倍率。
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

    <div class="rounded-2xl border border-border bg-card p-4 sm:p-5">
      <div class="grid gap-3 lg:grid-cols-[1fr_1.4fr_0.7fr_auto] lg:items-end">
        <label class="text-xs font-medium text-muted-foreground">
          搜索用户
          <Input v-model="userSearch" block root-class="mt-2" placeholder="邮箱 / 昵称" />
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          选择用户（{{ filteredUsers.length }} 位）
          <select
            v-model="selectedUserId"
            class="mt-2 h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
            :disabled="saving"
          >
            <option value="">请选择用户</option>
            <option v-for="user in filteredUsers" :key="user.id" :value="user.id">
              {{ user.email }}<template v-if="user.display_name"> · {{ user.display_name }}</template>
            </option>
          </select>
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          专属倍率（倍）
          <Input v-model="rateText" type="number" min="0" max="10" step="0.01" block root-class="mt-2 font-mono" placeholder="1" />
        </label>
        <Button size="sm" variant="primary" :disabled="saving || !selectedUserId || parsedRate === null" @click="saveRate">
          {{ saving ? '保存中…' : '设置专属倍率' }}
        </Button>
      </div>
      <p class="mt-2 text-[11px] text-muted-foreground">
        示例：原分组倍率为 0.5，给用户设置 0.2 后按 0.2 计算；再设置模型特殊倍率 0.5，则最终按 0.1 计费。倍率 0 表示免费。
      </p>
    </div>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">已设置专属倍率的用户</p>
        <p class="text-xs text-muted-foreground">共 {{ rates.length }} 位</p>
      </div>
      <div v-if="!rates.length" class="px-4 py-8 text-center text-xs text-muted-foreground">尚未设置任何用户专属倍率。</div>
      <div v-else class="divide-y divide-border">
        <div v-for="item in rates" :key="item.user_id" class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div class="min-w-0">
            <p class="break-words text-sm font-medium text-foreground">{{ item.email || item.user_id }}</p>
            <p class="mt-1 text-xs text-muted-foreground">
              {{ item.display_name || '—' }} · 专属 {{ formatRate(item.multiplier_bp) }} 倍 · 更新 {{ formatDateTime(item.updated_at) }}
            </p>
          </div>
          <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="busyUserId === item.user_id" @click="removeRate(item)">
            {{ busyUserId === item.user_id ? '删除中…' : '恢复分组倍率' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminPortalUser, AdminUserRateOverride } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const users = ref<AdminPortalUser[]>([])
const rates = ref<AdminUserRateOverride[]>([])
const userSearch = ref('')
const selectedUserId = ref('')
const rateText = ref('1')
const busyUserId = ref('')

const filteredUsers = computed(() => {
  const query = userSearch.value.trim().toLowerCase()
  if (!query) return users.value
  return users.value.filter(user =>
    String(user.email || '').toLowerCase().includes(query) ||
    String(user.display_name || '').toLowerCase().includes(query)
  )
})
const parsedRate = computed(() => {
  const raw = rateText.value.trim()
  if (!/^\d+(?:\.\d{1,4})?$/.test(raw)) return null
  const value = Number(raw)
  return Number.isFinite(value) && value >= 0 && value <= 10 ? value : null
})

watch(selectedUserId, (userId) => {
  const existing = rates.value.find(item => item.user_id === userId)
  if (existing) rateText.value = formatRate(existing.multiplier_bp)
})

function formatRate(bp: number): string {
  const value = Number(bp ?? 10000) / 10000
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [userResult, rateRows] = await Promise.all([
      userCenterAdminApi.listUsers({ limit: 200 }),
      userCenterAdminApi.listUserRateOverrides(),
    ])
    users.value = userResult.items
    rates.value = rateRows
  } catch (err) {
    error.value = errorMessage(err, '用户专属倍率加载失败')
  } finally {
    loading.value = false
  }
}

async function loadRates() {
  rates.value = await userCenterAdminApi.listUserRateOverrides()
}

async function saveRate() {
  if (!selectedUserId.value || parsedRate.value === null || saving.value) return
  saving.value = true
  try {
    await userCenterAdminApi.setUserRateOverride(selectedUserId.value, parsedRate.value)
    toast.success('用户专属倍率已保存')
    await loadRates()
  } catch (err) {
    toast.error(errorMessage(err, '保存用户专属倍率失败'))
  } finally {
    saving.value = false
  }
}

async function removeRate(item: AdminUserRateOverride) {
  busyUserId.value = item.user_id
  try {
    await userCenterAdminApi.deleteUserRateOverride(item.user_id)
    toast.success('已恢复使用分组倍率')
    await loadRates()
  } catch (err) {
    toast.error(errorMessage(err, '清除专属倍率失败'))
  } finally {
    busyUserId.value = ''
  }
}

onMounted(() => { void load() })
</script>
