<template>
  <div class="space-y-4">
    <PanelHeader title="审计日志" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          记录管理员对用户中心的写操作（用户、钱包、价格、分组、公告、兑换码等）以及用户兑换码入账。日志只读，包含操作者、动作、摘要、IP 与时间。
        </p>
      </template>
      <template #actions>
        <Input v-model="query" placeholder="搜索摘要 / 操作者 / 目标" root-class="w-56" @keyup.enter="load" />
        <select v-model="action" class="h-10 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="动作筛选" @change="load">
          <option value="">全部动作</option>
          <option v-for="option in actionOptions" :key="option" :value="option">{{ option }}</option>
        </select>
        <Button size="sm" variant="primary" :disabled="loading" @click="load">{{ loading ? '查询中…' : '查询' }}</Button>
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
        <p class="text-sm font-medium text-foreground">最近操作</p>
        <p class="text-xs text-muted-foreground">显示 {{ items.length }} 条 · 最新在前</p>
      </div>
      <div v-if="loading && !items.length" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载审计日志…</div>
      <div v-else-if="!items.length" class="px-4 py-8 text-center text-xs text-muted-foreground">没有匹配的审计日志。</div>
      <div v-else class="overflow-x-auto">
        <table class="min-w-[860px] w-full text-left text-xs">
          <thead class="border-b border-border text-[11px] text-muted-foreground">
            <tr><th class="px-4 py-3">时间</th><th class="px-4 py-3">操作者</th><th class="px-4 py-3">动作</th><th class="px-4 py-3">摘要</th><th class="px-4 py-3">目标</th><th class="px-4 py-3">IP</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id" class="border-b border-border last:border-0">
              <td class="whitespace-nowrap px-4 py-3 text-muted-foreground">{{ formatDateTime(item.created_at) }}</td>
              <td class="max-w-[10rem] break-words px-4 py-3">{{ item.actor_label || item.actor_id || '—' }}</td>
              <td class="whitespace-nowrap px-4 py-3 font-mono text-[11px]">{{ item.action || '—' }}</td>
              <td class="max-w-[26rem] break-words px-4 py-3">{{ item.summary || '—' }}</td>
              <td class="max-w-[10rem] break-all px-4 py-3 font-mono text-[11px] text-muted-foreground">{{ [item.target_type, item.target_id].filter(Boolean).join(' · ') || '—' }}</td>
              <td class="whitespace-nowrap px-4 py-3 font-mono text-[11px] text-muted-foreground">{{ item.ip || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Button, CalloutBox, Input } from 'nanocat-ui'
import type { AdminAuditLog } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const loading = ref(false)
const error = ref('')
const query = ref('')
const action = ref('')
const items = ref<AdminAuditLog[]>([])
const actionOptions = [
  'admin_api.post', 'admin_api.put', 'admin_api.patch', 'admin_api.delete',
  'redemption.create', 'redemption.enabled', 'redemption.delete', 'redemption.redeem',
  'user_rate.set', 'user_rate.delete', 'topup_rate.set', 'topup_rate.delete',
  'announcement.create', 'announcement.update', 'announcement.delete',
]

async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await userCenterAdminApi.listAuditLogs({ query: query.value.trim(), action: action.value, limit: 300 })
  } catch (err) {
    error.value = errorMessage(err, '审计日志加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => { void load() })
</script>
