<template>
  <div class="space-y-4">
    <PanelHeader title="通知配置" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          控制用户端哪些事件会发送邮件通知。邮件的 SMTP 连接、发件人与总开关请在「邮箱配置」中设置。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading || saving" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
        <Button size="sm" variant="primary" :disabled="loading || saving || !dirty" @click="save">
          {{ saving ? '保存中…' : '保存通知配置' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div
        v-for="item in items"
        :key="item.key"
        class="flex items-start justify-between gap-4 border-b border-border px-4 py-4 last:border-b-0 sm:px-5"
      >
        <div class="min-w-0">
          <p class="text-sm font-medium text-foreground">{{ item.label }}</p>
          <p class="mt-1 text-xs leading-5 text-muted-foreground">{{ item.description }}</p>
        </div>
        <Checkbox
          :model-value="Boolean(form[item.key])"
          :aria-label="item.label"
          :disabled="loading || saving"
          @update:model-value="form[item.key] = Boolean($event)"
        >
          发送
        </Checkbox>
      </div>
    </div>

    <p class="text-[11px] leading-4 text-muted-foreground">
      关闭某个事件只会停止后续邮件；已发送的邮件不会撤回。总开关在「邮箱配置」中，未配置 SMTP 时即使打开这里也不会发信。
    </p>
    <p v-if="updatedAt" class="text-[11px] text-muted-foreground">最后保存：{{ updatedAt }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox } from 'nanocat-ui'
import apiClient from '@/api/client'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

type NotificationKey = 'welcome_enabled' | 'order_paid_enabled' | 'subscription_started_enabled' | 'verification_code_enabled'
type NotificationForm = Record<NotificationKey, boolean>

const items: { key: NotificationKey; label: string; description: string }[] = [
  { key: 'welcome_enabled', label: '注册欢迎', description: '用户成功注册并登录用户端后发送欢迎邮件。' },
  { key: 'order_paid_enabled', label: '充值到账', description: '充值订单确认已支付并完成钱包入账后发送收据邮件。' },
  { key: 'subscription_started_enabled', label: '订阅开始', description: '用户购买套餐或订阅开始生效后发送确认邮件。' },
  { key: 'verification_code_enabled', label: '邮箱验证码', description: '发送邮箱验证/找回密码等验证码邮件的开关（验证码流程后续开放）。' },
]

const toast = useToast()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const updatedAt = ref('')
const saved = reactive<NotificationForm>({
  welcome_enabled: true,
  order_paid_enabled: true,
  subscription_started_enabled: true,
  verification_code_enabled: true,
})
const form = reactive<NotificationForm>({ ...saved })

const dirty = computed(() => items.some(item => form[item.key] !== saved[item.key]))

function normalize(payload: unknown): NotificationForm {
  const record = payload && typeof payload === 'object' ? payload as Record<string, unknown> : {}
  const out = {} as NotificationForm
  for (const item of items) {
    out[item.key] = typeof record[item.key] === 'boolean' ? record[item.key] as boolean : true
  }
  return out
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const payload = await apiClient.get<never, unknown>('/api/admin/notification-settings')
    const next = normalize(payload)
    Object.assign(saved, next)
    Object.assign(form, next)
    const record = payload && typeof payload === 'object' ? payload as Record<string, unknown> : {}
    updatedAt.value = typeof record.updated_at === 'string' ? record.updated_at : ''
  } catch (err) {
    error.value = errorMessage(err, '通知配置加载失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    const payload = await apiClient.put<never, unknown>('/api/admin/notification-settings', { ...form })
    const next = normalize(payload)
    Object.assign(saved, next)
    Object.assign(form, next)
    const record = payload && typeof payload === 'object' ? payload as Record<string, unknown> : {}
    updatedAt.value = typeof record.updated_at === 'string' ? record.updated_at : updatedAt.value
    toast.success('通知配置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存通知配置失败'))
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>
