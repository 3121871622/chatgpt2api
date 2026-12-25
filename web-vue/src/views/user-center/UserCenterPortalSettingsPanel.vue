<template>
  <div class="space-y-4">
    <PanelHeader title="用户端设置" align="start">
      <template #copy>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">
          配置独立用户端的启用状态、登录路径与注册开关。用户端入口不显示管理后台导航，修改后保存到
          <span class="font-mono">/api/admin/user-portal-settings</span> 并立即生效。
        </p>
      </template>
      <template #actions>
        <a
          v-if="portalHref"
          class="ui-btn ui-btn-sm ui-btn-outline"
          :href="portalHref"
          target="_blank"
          rel="noopener noreferrer"
        >
          打开用户端
        </a>
        <Button size="sm" variant="outline" :disabled="loading || saving" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <PageLoadingState
      v-if="loading && !loaded"
      compact
      title="正在加载用户端设置"
      description="读取用户端入口与注册开关。"
    />

    <template v-else-if="loaded && settings">
      <CalloutBox v-if="settings.conflict_with_admin_path" tone="warning" size="sm">
        当前保存的用户端路径与管理员后台路径冲突。请修改为与管理员路径不重叠的路径（也不能是其前缀）后再保存，否则服务端会拒绝。
      </CalloutBox>

      <FormSection title="用户端入口" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.enabled" @update:model-value="form.enabled = $event">
              启用用户端
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              关闭后，用户端页面入口不对外开放；重新启用并保存后恢复访问。
            </p>
          </div>

          <FormField
            label="登录路径"
            required
            hint="必须以 / 开头，不能是根路径，也不能与管理员后台路径或系统保留路径冲突（也不能是管理员路径的前缀）。保存后立即生效。"
          >
            <Input v-model="form.path" block placeholder="/user" root-class="font-mono" />
          </FormField>
          <p v-if="formPathPreview" class="break-all text-[11px] text-muted-foreground">
            访问地址预览：<span class="font-mono">{{ formPathPreview }}</span>
          </p>

          <div>
            <Checkbox :model-value="form.registration_enabled" @update:model-value="form.registration_enabled = $event">
              允许新用户注册
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              关闭后，用户端注册入口会拒绝新注册；已有账号仍可登录。
            </p>
          </div>
        </div>
      </FormSection>

      <FormSection title="每日签到" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.checkin_enabled" @update:model-value="form.checkin_enabled = $event">
              启用每日签到
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              用户每天（北京时间）可签到一次，随机获得余额奖励；奖励直接计入余额，并写入「每日签到」资金流水。默认关闭。
            </p>
          </div>
          <div class="grid gap-3 sm:grid-cols-2">
            <FormField label="奖励下限（元）" hint="开启签到时必须大于 0；单位元，可精确到分。">
              <Input v-model="form.checkinMin" block type="number" min="0" step="0.01" root-class="font-mono" />
            </FormField>
            <FormField label="奖励上限（元）" hint="每次签到在此区间内随机；下限不能大于上限。">
              <Input v-model="form.checkinMax" block type="number" min="0" step="0.01" root-class="font-mono" />
            </FormField>
          </div>
        </div>
      </FormSection>

      <FormSection title="邀请新人" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.invite_enabled" @update:model-value="form.invite_enabled = $event">
              启用邀请新人
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              开启后，注册页提供邀请码输入；用户可从「邀请新人」页面复制个人邀请链接。被邀请人注册成功后，邀请人和被邀请人按下方金额获得余额奖励，并写入资金流水。
            </p>
          </div>
          <div class="grid gap-3 sm:grid-cols-2">
            <FormField label="邀请人奖励（元）" hint="每成功邀请一位新用户，邀请人获得的余额奖励；0 表示不发奖励。">
              <Input v-model="form.inviteInviter" block type="number" min="0" step="0.01" root-class="font-mono" />
            </FormField>
            <FormField label="被邀请人奖励（元）" hint="新用户使用邀请码注册成功后获得的余额奖励；0 表示不发奖励。">
              <Input v-model="form.inviteInvitee" block type="number" min="0" step="0.01" root-class="font-mono" />
            </FormField>
          </div>
          <p class="text-[11px] leading-4 text-muted-foreground">
            邀请记录与奖励状态请在「用户中心 → 邀请管理」查看。奖励金额在注册成功时快照，后续修改设置不会重算历史记录。
          </p>
        </div>
      </FormSection>

      <FormSection title="其他用户端参数（只读）" density="normal">
        <dl class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div v-for="item in readonlyInfo" :key="item.label">
            <dt class="text-[11px] text-muted-foreground">{{ item.label }}</dt>
            <dd class="mt-0.5 break-words text-sm text-foreground">{{ item.value }}</dd>
          </div>
        </dl>
        <p class="mt-3 text-[11px] leading-4 text-muted-foreground">
          邮箱验证、域名限制、密码最短长度与注册开关请在左侧「用户系统 → 用户与安全 → 注册设置」中修改；本页仅展示当前值。
        </p>
      </FormSection>

      <div class="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" :disabled="!dirty || saving || loading" @click="save">
          {{ saving ? '保存中...' : '保存设置' }}
        </Button>
        <Button size="sm" variant="outline" :disabled="!dirty || saving" @click="discardChanges">放弃修改</Button>
        <StateBadge v-if="dirty" tone="warning" size="xs" shape="rounded">有未保存修改</StateBadge>
        <StateBadge v-else-if="loaded" tone="muted" size="xs" shape="rounded">与已保存配置一致</StateBadge>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type { AdminPortalSettings } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import FormSection from '@/components/ai/FormSection.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const toast = useToast()

const loading = ref(false)
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const settings = ref<AdminPortalSettings | null>(null)
const form = reactive({
  enabled: false, path: '/user', registration_enabled: false,
  checkin_enabled: false, checkinMin: '0.10', checkinMax: '0.50',
  invite_enabled: false, inviteInviter: '0.00', inviteInvitee: '0.00',
})
const snapshot = reactive({
  enabled: false, path: '/user', registration_enabled: false,
  checkin_enabled: false, checkinMin: '0.10', checkinMax: '0.50',
  invite_enabled: false, inviteInviter: '0.00', inviteInvitee: '0.00',
})

const dirty = computed(() => (
  form.enabled !== snapshot.enabled
  || form.registration_enabled !== snapshot.registration_enabled
  || form.path.trim() !== snapshot.path
  || form.checkin_enabled !== snapshot.checkin_enabled
  || form.checkinMin.trim() !== snapshot.checkinMin
  || form.checkinMax.trim() !== snapshot.checkinMax
  || form.invite_enabled !== snapshot.invite_enabled
  || form.inviteInviter.trim() !== snapshot.inviteInviter
  || form.inviteInvitee.trim() !== snapshot.inviteInvitee
))

const portalHref = computed(() => {
  const path = String(settings.value?.path || '').trim()
  if (!path || !path.startsWith('/') || path === '/' || /[\s?#]/.test(path)) return ''
  return `${window.location.origin}${path}`
})

const formPathPreview = computed(() => {
  const path = form.path.trim()
  if (!path || !path.startsWith('/') || path === '/' || /[\s?#]/.test(path)) return ''
  return `${window.location.origin}${path}`
})

const readonlyInfo = computed(() => {
  const current = settings.value
  if (!current) return []
  const rows: { label: string; value: string }[] = []
  if (current.email_verification_required !== undefined) {
    rows.push({ label: '邮箱验证', value: current.email_verification_required ? '必须验证' : '关闭' })
  }
  if (current.password_min_length !== undefined) {
    rows.push({ label: '密码最短长度', value: `${current.password_min_length} 位` })
  }
  if (current.session_ttl_hours !== undefined) {
    rows.push({ label: '会话有效期', value: `${current.session_ttl_hours} 小时` })
  }
  if (current.updated_at) {
    rows.push({ label: '最近更新', value: formatDateTime(current.updated_at) })
  }
  return rows
})

function applySettings(value: AdminPortalSettings) {
  settings.value = value
  form.enabled = value.enabled
  form.path = value.path || '/user'
  form.registration_enabled = value.registration_enabled
  form.checkin_enabled = value.checkin_enabled === true
  form.checkinMin = (Number(value.checkin_reward_min_cents ?? 10) / 100).toFixed(2)
  form.checkinMax = (Number(value.checkin_reward_max_cents ?? 50) / 100).toFixed(2)
  form.invite_enabled = value.invite_enabled === true
  form.inviteInviter = (Number(value.invite_reward_inviter_cents ?? 0) / 100).toFixed(2)
  form.inviteInvitee = (Number(value.invite_reward_invitee_cents ?? 0) / 100).toFixed(2)
  snapshot.enabled = form.enabled
  snapshot.path = form.path
  snapshot.registration_enabled = form.registration_enabled
  snapshot.checkin_enabled = form.checkin_enabled
  snapshot.checkinMin = form.checkinMin
  snapshot.checkinMax = form.checkinMax
  snapshot.invite_enabled = form.invite_enabled
  snapshot.inviteInviter = form.inviteInviter
  snapshot.inviteInvitee = form.inviteInvitee
  loaded.value = true
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    applySettings(await userCenterAdminApi.getPortalSettings())
  } catch (err) {
    error.value = errorMessage(err, '用户端设置加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() {
  return load()
}

function discardChanges() {
  if (!settings.value) return
  form.enabled = settings.value.enabled
  form.path = settings.value.path || '/user'
  form.registration_enabled = settings.value.registration_enabled
  form.checkin_enabled = settings.value.checkin_enabled === true
  form.checkinMin = (Number(settings.value.checkin_reward_min_cents ?? 10) / 100).toFixed(2)
  form.checkinMax = (Number(settings.value.checkin_reward_max_cents ?? 50) / 100).toFixed(2)
  form.invite_enabled = settings.value.invite_enabled === true
  form.inviteInviter = (Number(settings.value.invite_reward_inviter_cents ?? 0) / 100).toFixed(2)
  form.inviteInvitee = (Number(settings.value.invite_reward_invitee_cents ?? 0) / 100).toFixed(2)
}

async function save() {
  const path = form.path.trim()
  if (!path) {
    toast.error('请填写用户端登录路径')
    return
  }
  if (!path.startsWith('/') || path === '/' || /[\s?#]/.test(path)) {
    toast.error('登录路径必须以 / 开头，不能是根路径，且不能包含空格、? 或 #')
    return
  }
  const minCents = Math.round(Number(form.checkinMin) * 100)
  const maxCents = Math.round(Number(form.checkinMax) * 100)
  if (!Number.isFinite(minCents) || !Number.isFinite(maxCents) || minCents < 0 || maxCents < 0) {
    toast.error('签到奖励金额必须是大于等于 0 的数字')
    return
  }
  if (minCents > maxCents) {
    toast.error('签到奖励下限不能大于上限')
    return
  }
  if (form.checkin_enabled && minCents <= 0) {
    toast.error('开启每日签到时，奖励下限和上限都必须大于 0')
    return
  }
  const inviteInviterCents = Math.round(Number(form.inviteInviter) * 100)
  const inviteInviteeCents = Math.round(Number(form.inviteInvitee) * 100)
  if (
    !Number.isFinite(inviteInviterCents) || !Number.isFinite(inviteInviteeCents)
    || inviteInviterCents < 0 || inviteInviteeCents < 0
  ) {
    toast.error('邀请奖励金额必须是大于等于 0 的数字')
    return
  }
  saving.value = true
  try {
    const updated = await userCenterAdminApi.savePortalSettings({
      enabled: form.enabled,
      path,
      registration_enabled: form.registration_enabled,
      checkin_enabled: form.checkin_enabled,
      checkin_reward_min_cents: minCents,
      checkin_reward_max_cents: maxCents,
      invite_enabled: form.invite_enabled,
      invite_reward_inviter_cents: inviteInviterCents,
      invite_reward_invitee_cents: inviteInviteeCents,
    })
    applySettings(updated)
    toast.success('用户端设置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存用户端设置失败'))
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void load()
})
</script>
