<template>
  <div class="space-y-4">
    <PanelHeader title="注册设置" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          配置用户端注册、邮箱验证码与邮箱规则。开启邮箱验证码注册前，请先在「邮箱配置」中配置 SMTP。
        </p>
      </template>
      <template #actions>
        <StateBadge v-if="dirty" tone="warning" size="xs" shape="rounded">有未保存修改</StateBadge>
        <Button size="sm" variant="outline" :disabled="loading || saving" @click="reload">{{ loading ? '刷新中…' : '刷新' }}</Button>
        <Button size="sm" variant="primary" :disabled="!dirty || loading || saving" @click="save">{{ saving ? '保存中…' : '保存设置' }}</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <PageLoadingState v-if="loading && !loaded" compact title="正在加载注册设置" description="读取注册开关与邮箱验证策略。" />

    <template v-else-if="loaded && settings">
      <FormSection title="注册开关" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.registration_enabled" @update:model-value="form.registration_enabled = $event">
              允许新用户注册
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">关闭后注册接口会拒绝新账号，已有用户仍可登录。</p>
          </div>
          <div>
            <Checkbox :model-value="form.email_verification_required" @update:model-value="form.email_verification_required = $event">
              注册时必须验证邮箱（邮箱验证码）
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              用户注册前先发送 6 位邮箱验证码，验证码 10 分钟内有效、60 秒后可重发；<strong>需要先在「邮箱配置」配好 SMTP 并启用邮件通知</strong>。
            </p>
          </div>
        </div>
      </FormSection>

      <FormSection title="邮箱规则" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.email_domain_restriction_enabled" @update:model-value="form.email_domain_restriction_enabled = $event">
              启用邮箱域名限制
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">仅允许下方白名单中的域名注册；关闭时所有合法邮箱均可注册。</p>
          </div>
          <FormField label="邮箱域名白名单" hint="每行一个精确域名，不带 @ 或通配符，例如 qq.com、163.com、gmail.com。">
            <textarea
              v-model="form.email_domain_whitelist_text"
              rows="4"
              class="ui-textarea-sm"
              placeholder="qq.com&#10;163.com&#10;gmail.com"
              :disabled="loading || saving"
            ></textarea>
          </FormField>
          <div>
            <Checkbox :model-value="form.email_alias_restriction_enabled" @update:model-value="form.email_alias_restriction_enabled = $event">
              禁止邮箱别名
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">开启后拒绝邮箱 @ 前包含 + 或 . 的地址（例如 user+tag@qq.com、first.last@qq.com）。</p>
          </div>
        </div>
      </FormSection>

      <FormSection title="账号参数" density="normal">
        <div class="grid gap-3 sm:grid-cols-2">
          <FormField label="密码最短长度" hint="新注册用户与修改密码时适用；建议不少于 8 位。">
            <Input v-model="form.password_min_length" type="number" min="6" max="128" block root-class="w-32 font-mono" />
          </FormField>
          <FormField label="登录会话有效期（小时）" hint="超过有效期后需要重新登录；1–720 小时。">
            <Input v-model="form.session_ttl_hours" type="number" min="1" max="720" block root-class="w-32 font-mono" />
          </FormField>
        </div>
      </FormSection>

      <CalloutBox tone="info" size="sm">
        行为验证（极验3/极验4/Turnstile）在「行为验证」设置中管理；本页的邮箱验证码注册单独受「启用邮箱验证码」与 SMTP 可用性约束。
      </CalloutBox>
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

const toast = useToast()
const loading = ref(false)
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const settings = ref<AdminPortalSettings | null>(null)
const snapshot = ref('')

const form = reactive({
  registration_enabled: true,
  email_verification_required: false,
  email_domain_restriction_enabled: false,
  email_domain_whitelist_text: '',
  email_alias_restriction_enabled: false,
  password_min_length: '8',
  session_ttl_hours: '72',
})

function snapshotOf(): string {
  return JSON.stringify(form)
}
const dirty = computed(() => loaded.value && snapshotOf() !== snapshot.value)

function normalizeWhitelist(text: string): string[] {
  return [...new Set(text.split(/[\s,，;；]+/).map(item => item.trim().toLowerCase()).filter(Boolean))]
}

function applySettings(value: AdminPortalSettings): void {
  settings.value = value
  form.registration_enabled = value.registration_enabled
  form.email_verification_required = !!value.email_verification_required
  form.email_domain_restriction_enabled = !!value.email_domain_restriction_enabled
  form.email_domain_whitelist_text = (value.email_domain_whitelist || []).join('\n')
  form.email_alias_restriction_enabled = !!value.email_alias_restriction_enabled
  form.password_min_length = String(value.password_min_length ?? 8)
  form.session_ttl_hours = String(value.session_ttl_hours ?? 72)
  loaded.value = true
  snapshot.value = snapshotOf()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    applySettings(await userCenterAdminApi.getPortalSettings())
  } catch (err) {
    error.value = errorMessage(err, '注册设置加载失败')
  } finally {
    loading.value = false
  }
}

function reload() { return load() }

async function save() {
  if (!settings.value) return
  const whitelist = normalizeWhitelist(form.email_domain_whitelist_text)
  if (form.email_domain_restriction_enabled && whitelist.length === 0) {
    toast.error('开启邮箱域名限制前请至少填写一个允许的邮箱域名')
    return
  }
  const passwordMinLength = Number(form.password_min_length)
  const sessionTtlHours = Number(form.session_ttl_hours)
  if (!Number.isInteger(passwordMinLength) || passwordMinLength < 6 || passwordMinLength > 128) {
    toast.error('密码最短长度必须在 6 到 128 位之间')
    return
  }
  if (!Number.isInteger(sessionTtlHours) || sessionTtlHours < 1 || sessionTtlHours > 720) {
    toast.error('会话有效期必须在 1 到 720 小时之间')
    return
  }
  saving.value = true
  try {
    applySettings(await userCenterAdminApi.savePortalSettings({
      enabled: settings.value.enabled,
      path: settings.value.path,
      registration_enabled: form.registration_enabled,
      email_verification_required: form.email_verification_required,
      email_domain_restriction_enabled: form.email_domain_restriction_enabled,
      email_domain_whitelist: whitelist,
      email_alias_restriction_enabled: form.email_alias_restriction_enabled,
      password_min_length: passwordMinLength,
      session_ttl_hours: sessionTtlHours,
    }))
    toast.success('注册设置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存注册设置失败'))
  } finally {
    saving.value = false
  }
}

onMounted(() => { void load() })
</script>
