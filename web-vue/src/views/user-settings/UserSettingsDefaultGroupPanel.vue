<template>
  <div class="space-y-4">
    <PanelHeader title="用户默认分组" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          新注册用户会自动加入默认分组，从而继承该分组的倍率与可用模型。已有用户不会因切换默认分组而被移动。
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
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p class="text-xs font-medium text-muted-foreground">当前默认分组</p>
          <div class="mt-1.5 flex flex-wrap items-center gap-2">
            <span class="font-mono text-sm font-medium text-foreground">{{ defaultGroup?.name || '尚未设置' }}</span>
            <StateBadge v-if="defaultGroup" tone="info" size="xs" shape="rounded">{{ defaultGroup.code }}</StateBadge>
            <StateBadge v-if="defaultGroup" tone="muted" size="xs" shape="rounded">倍率 {{ formatMultiplier(defaultGroup.multiplier_bp) }}</StateBadge>
          </div>
        </div>
        <p v-if="defaultGroup" class="text-xs text-muted-foreground">{{ defaultGroup.user_count ?? 0 }} 位用户在该组</p>
      </div>

      <div class="mt-5 flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-end">
        <label for="user-default-group" class="min-w-0 flex-1 text-xs font-medium text-muted-foreground">
          把新用户默认分组设为
          <select
            id="user-default-group"
            v-model="selectedId"
            class="mt-2 h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
            :disabled="loading || saving || groups.length === 0"
          >
            <option v-if="groups.length === 0" :value="null">暂无可用分组，请先在「分组设置」创建</option>
            <option v-for="group in groups" :key="group.id" :value="group.id">
              {{ group.name }}（{{ group.code }} · {{ formatMultiplier(group.multiplier_bp) }}）
            </option>
          </select>
        </label>
        <Button
          size="sm"
          variant="primary"
          :disabled="loading || saving || selectedId == null || selectedId === defaultGroup?.id"
          @click="save"
        >
          {{ saving ? '保存中…' : '设为默认分组' }}
        </Button>
      </div>
      <p class="mt-3 text-[11px] leading-4 text-muted-foreground">
        已禁用的分组不建议设为默认；保存前请确认该分组倍率与模型权限符合当前政策。
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox } from 'nanocat-ui'
import apiClient from '@/api/client'
import type { AdminUserGroup } from '@/api/userCenterAdmin'
import { extractItems } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatMultiplier } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const groups = ref<AdminUserGroup[]>([])
const selectedId = ref<number | null>(null)
const loading = ref(false)
const saving = ref(false)
const error = ref('')

const defaultGroup = computed(() => groups.value.find(group => group.is_default) ?? null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const payload = await apiClient.get<never, unknown>('/api/admin/user-groups')
    groups.value = extractItems<AdminUserGroup>(payload)
    const current = defaultGroup.value ?? groups.value[0] ?? null
    selectedId.value = current ? current.id : null
  } catch (err) {
    error.value = errorMessage(err, '用户分组加载失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  if (selectedId.value == null || saving.value) return
  saving.value = true
  try {
    await apiClient.patch<never, unknown>(`/api/admin/user-groups/${selectedId.value}`, { is_default: true })
    toast.success('已更新默认分组')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '保存默认分组失败'))
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>
