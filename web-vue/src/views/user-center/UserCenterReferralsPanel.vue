<template>
  <div class="space-y-4">
    <PanelHeader title="邀请管理" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          查看用户通过邀请码注册的关系、奖励状态与累计奖励。邀请开关、邀请人奖励和被邀请人奖励在「用户端设置」中配置，修改后立即生效；已登记的历史奖励金额按登记时设置保存。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
      </template>
    </PanelHeader>

    <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">邀请活动</p>
        <p class="mt-1 text-lg font-semibold text-foreground">{{ overview?.stats.invite_enabled ? '已开启' : '未开启' }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">邀请记录</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ overview?.stats.total ?? 0 }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">已发奖励</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ overview?.stats.rewarded ?? 0 }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">邀请人奖励累计</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ formatBalanceYuan(overview?.stats.total_reward_inviter_cents ?? 0) }} 元</p>
      </div>
    </div>

    <CalloutBox v-if="overview && !overview.stats.invite_enabled" tone="warning" size="sm">
      邀请活动当前未开启。开启开关并设置奖励金额后，新用户可在注册时填写邀请码；邀请注册成功后按设置发放余额奖励。
    </CalloutBox>
    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <div class="flex flex-wrap items-center gap-2">
      <Input v-model="search" block placeholder="搜索邀请人 / 被邀请人邮箱、名称或邀请码" root-class="w-full sm:w-96" />
      <Button size="sm" variant="outline" :disabled="loading" @click="searchNow">搜索</Button>
      <Button v-if="search" size="sm" variant="ghost" @click="clearSearch">清空</Button>
      <span class="ml-auto text-xs text-muted-foreground">共 {{ overview?.total ?? 0 }} 条记录</span>
    </div>

    <div class="overflow-x-auto rounded-xl border border-border">
      <table class="w-full min-w-[980px] text-left text-sm">
        <thead class="border-b border-border bg-muted/30 text-xs text-muted-foreground">
          <tr>
            <th class="px-4 py-3 font-medium">邀请人</th>
            <th class="px-4 py-3 font-medium">被邀请人</th>
            <th class="px-4 py-3 font-medium">邀请码</th>
            <th class="px-4 py-3 font-medium">状态</th>
            <th class="px-4 py-3 font-medium">奖励（邀请人 / 新人）</th>
            <th class="px-4 py-3 font-medium">注册时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!loading && items.length === 0">
            <td colspan="6" class="px-4 py-10 text-center text-xs text-muted-foreground">暂无邀请记录。</td>
          </tr>
          <tr v-for="item in items" :key="item.id" class="border-t border-border align-top">
            <td class="px-4 py-3">
              <p class="break-words text-xs text-foreground">{{ item.inviter.email || '—' }}</p>
              <p class="mt-0.5 text-[11px] text-muted-foreground">{{ item.inviter.display_name || '—' }}</p>
            </td>
            <td class="px-4 py-3">
              <p class="break-words text-xs text-foreground">{{ item.invitee.email || '—' }}</p>
              <p class="mt-0.5 text-[11px] text-muted-foreground">{{ item.invitee.display_name || '—' }}</p>
            </td>
            <td class="px-4 py-3 font-mono text-xs text-foreground">{{ item.invite_code || '—' }}</td>
            <td class="px-4 py-3">
              <StateBadge :tone="statusMeta(item.status).tone" size="xs" shape="rounded">{{ statusMeta(item.status).label }}</StateBadge>
            </td>
            <td class="px-4 py-3 font-mono text-xs text-foreground">
              {{ formatBalanceYuan(item.reward_inviter_cents) }} 元
              <span class="text-muted-foreground"> / </span>
              {{ formatBalanceYuan(item.reward_invitee_cents) }} 元
            </td>
            <td class="px-4 py-3 text-xs text-muted-foreground">{{ formatDateTime(item.created_at) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminReferralOverview } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatBalanceYuan, formatDateTime } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const loading = ref(false)
const error = ref('')
const search = ref('')
const overview = ref<AdminReferralOverview | null>(null)
const items = computed(() => overview.value?.items || [])

function statusMeta(status: string) {
  if (status === 'rewarded') return { label: '已发放', tone: 'success' as const }
  if (status === 'pending') return { label: '待发放', tone: 'warning' as const }
  return { label: '已注册', tone: 'info' as const }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    overview.value = await userCenterAdminApi.listReferrals({ limit: 100, search: search.value.trim() || undefined })
  } catch (err) {
    error.value = errorMessage(err, '邀请记录加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() { return load() }
function searchNow() { void load() }
function clearSearch() {
  search.value = ''
  void load()
}

onMounted(() => { void load() })
</script>
