<template>
  <div class="space-y-4">
    <PanelHeader title="行为验证" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          为注册、登录和发送邮箱验证码增加行为验证。支持极验第四代、极验第三代与 Cloudflare Turnstile；服务端会按官方协议二次校验，前端不会拿到 captcha_key / secret。
        </p>
        <p class="mt-1 text-[11px] leading-4 text-muted-foreground">
          官方文档：
          <a class="underline underline-offset-2" href="https://docs.geetest.com/gt4/quick_integration_guide" target="_blank" rel="noopener noreferrer">极验4</a> ·
          <a class="underline underline-offset-2" href="https://docs.geetest.com/sensebot/apirefer/api/server" target="_blank" rel="noopener noreferrer">极验3</a> ·
          <a class="underline underline-offset-2" href="https://developers.cloudflare.com/turnstile/get-started/server-side-validation/" target="_blank" rel="noopener noreferrer">Turnstile</a>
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

    <PageLoadingState v-if="loading && !loaded" compact title="正在加载行为验证设置" description="读取验证服务商与场景开关。" />

    <template v-else-if="loaded && settings">
      <FormSection title="验证服务商" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.enabled" @update:model-value="form.enabled = $event">
              启用行为验证
            </Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">关闭后所有受保护场景都不要求验证；已保存的验证商与密钥会保留。</p>
          </div>

          <FormField label="验证服务商" hint="极验3/4 需要到极验控制台申请验证 ID 与密钥；Turnstile 需要站点密钥与密钥。">
            <select
              v-model="form.provider"
              class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
              :disabled="saving"
            >
              <option value="geetest4">极验 4（GeeTest v4）</option>
              <option value="geetest3">极验 3（GeeTest v3）</option>
              <option value="turnstile">Cloudflare Turnstile</option>
            </select>
          </FormField>

          <FormField v-if="form.provider !== 'turnstile'" label="验证方式（product）" hint="极验 product：float 悬浮、popup 弹窗、bind 点击业务按钮后绑定验证。">
            <select
              v-model="form.mode"
              class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
              :disabled="saving"
            >
              <option value="float">float（悬浮）</option>
              <option value="popup">popup（弹窗）</option>
              <option value="bind">bind（按钮触发）</option>
            </select>
          </FormField>
          <p v-else class="text-xs text-muted-foreground">Turnstile 的展示方式由 Cloudflare 托管，无需选择极验 product 参数。</p>
        </div>
      </FormSection>

      <FormSection v-if="form.provider === 'geetest4'" title="极验 4 凭证" density="normal">
        <div class="space-y-4">
          <FormField label="captcha_id" required hint="极验控制台中的验证 ID（公开给前端）。">
            <Input v-model="form.geetest4_captcha_id" block placeholder="geetest4 captcha_id" root-class="font-mono" />
          </FormField>
          <FormField label="captcha_key" required hint="只写字段：留空保留已保存的值；仅服务端用于计算 sign_token。">
            <Input v-model="form.geetest4_captcha_key" type="password" block :placeholder="settings.has_geetest4_key ? '已保存，留空不修改' : '填写 captcha_key'" root-class="font-mono" />
            <p v-if="settings.has_geetest4_key" class="mt-1 text-[11px] text-muted-foreground">当前已保存 captcha_key（不回显）</p>
          </FormField>
        </div>
      </FormSection>

      <FormSection v-else-if="form.provider === 'geetest3'" title="极验 3 凭证" density="normal">
        <div class="space-y-4">
          <FormField label="gt" required hint="极验控制台中的验证 ID（公开给前端）。">
            <Input v-model="form.geetest3_captcha_id" block placeholder="geetest3 gt" root-class="font-mono" />
          </FormField>
          <FormField label="private key" required hint="只写字段：留空保留已保存的值；仅服务端用于 /register 和 /validate。">
            <Input v-model="form.geetest3_captcha_key" type="password" block :placeholder="settings.has_geetest3_key ? '已保存，留空不修改' : '填写 private key'" root-class="font-mono" />
            <p v-if="settings.has_geetest3_key" class="mt-1 text-[11px] text-muted-foreground">当前已保存 private key（不回显）</p>
          </FormField>
        </div>
      </FormSection>

      <FormSection v-else title="Cloudflare Turnstile 凭证" density="normal">
        <div class="space-y-4">
          <FormField label="站点密钥（site key）" required hint="公开给前端的 Turnstile Site Key。">
            <Input v-model="form.turnstile_site_key" block placeholder="0x4AAAAAAA..." root-class="font-mono" />
          </FormField>
          <FormField label="密钥（secret key）" required hint="只写字段：留空保留已保存的值；仅服务端调用 siteverify。">
            <Input v-model="form.turnstile_secret_key" type="password" block :placeholder="settings.has_turnstile_secret ? '已保存，留空不修改' : '填写 Turnstile Secret Key'" root-class="font-mono" />
            <p v-if="settings.has_turnstile_secret" class="mt-1 text-[11px] text-muted-foreground">当前已保存 secret key（不回显）</p>
          </FormField>
        </div>
      </FormSection>

      <FormSection title="保护场景" density="normal">
        <div class="space-y-3">
          <div>
            <Checkbox :model-value="form.protect_register" @update:model-value="form.protect_register = $event">保护注册</Checkbox>
            <p class="mt-1 pl-6 text-xs text-muted-foreground">用户点击注册时校验（注册前会发送一次验证请求）。</p>
          </div>
          <div>
            <Checkbox :model-value="form.protect_login" @update:model-value="form.protect_login = $event">保护登录</Checkbox>
            <p class="mt-1 pl-6 text-xs text-muted-foreground">仅登录提交时校验，不影响已登录用户的会话。</p>
          </div>
          <div>
            <Checkbox :model-value="form.protect_email_code" @update:model-value="form.protect_email_code = $event">保护发送邮箱验证码</Checkbox>
            <p class="mt-1 pl-6 text-xs text-muted-foreground">用户点击「获取验证码」时校验。</p>
          </div>
        </div>
      </FormSection>

      <p class="text-[11px] leading-4 text-muted-foreground">
        保存时会校验已填写的验证凭证；验证失败/超时会拒绝当前受保护操作，不会静默放行。密钥只保存在服务端 data/verification_settings.json（0600）。
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import apiClient from '@/api/client'
import FormSection from '@/components/ai/FormSection.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

interface VerificationSettings {
  enabled: boolean
  provider: string
  mode: string
  geetest4_captcha_id: string
  geetest3_captcha_id: string
  turnstile_site_key: string
  protect_register: boolean
  protect_login: boolean
  protect_email_code: boolean
  has_geetest4_key?: boolean
  has_geetest3_key?: boolean
  has_turnstile_secret?: boolean
  updated_at?: string
}

const toast = useToast()
const loading = ref(false)
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const settings = ref<VerificationSettings | null>(null)
const snapshot = ref('')

const form = reactive({
  enabled: false,
  provider: 'geetest4',
  mode: 'float',
  geetest4_captcha_id: '',
  geetest4_captcha_key: '',
  geetest3_captcha_id: '',
  geetest3_captcha_key: '',
  turnstile_site_key: '',
  turnstile_secret_key: '',
  protect_register: true,
  protect_login: true,
  protect_email_code: true,
})

function snapshotOf(): string { return JSON.stringify(form) }
const dirty = computed(() => loaded.value && snapshotOf() !== snapshot.value)

function normalize(payload: unknown): VerificationSettings {
  const src = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>
  return {
    enabled: src.enabled === true,
    provider: typeof src.provider === 'string' ? src.provider : 'geetest4',
    mode: typeof src.mode === 'string' ? src.mode : 'float',
    geetest4_captcha_id: typeof src.geetest4_captcha_id === 'string' ? src.geetest4_captcha_id : '',
    geetest3_captcha_id: typeof src.geetest3_captcha_id === 'string' ? src.geetest3_captcha_id : '',
    turnstile_site_key: typeof src.turnstile_site_key === 'string' ? src.turnstile_site_key : '',
    protect_register: src.protect_register !== false,
    protect_login: src.protect_login !== false,
    protect_email_code: src.protect_email_code !== false,
    has_geetest4_key: src.has_geetest4_key === true,
    has_geetest3_key: src.has_geetest3_key === true,
    has_turnstile_secret: src.has_turnstile_secret === true,
    updated_at: typeof src.updated_at === 'string' ? src.updated_at : '',
  }
}

function apply(payload: unknown): void {
  const value = normalize(payload)
  settings.value = value
  form.enabled = value.enabled
  form.provider = value.provider
  form.mode = value.mode
  form.geetest4_captcha_id = value.geetest4_captcha_id
  form.geetest3_captcha_id = value.geetest3_captcha_id
  form.turnstile_site_key = value.turnstile_site_key
  form.geetest4_captcha_key = ''
  form.geetest3_captcha_key = ''
  form.turnstile_secret_key = ''
  form.protect_register = value.protect_register
  form.protect_login = value.protect_login
  form.protect_email_code = value.protect_email_code
  loaded.value = true
  snapshot.value = snapshotOf()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    apply(await apiClient.get<never, unknown>('/api/admin/verification-settings'))
  } catch (err) {
    error.value = errorMessage(err, '行为验证设置加载失败')
  } finally {
    loading.value = false
  }
}
function reload() { return load() }

async function save() {
  saving.value = true
  try {
    apply(await apiClient.put<never, unknown>('/api/admin/verification-settings', {
      ...form,
      geetest4_captcha_key: form.geetest4_captcha_key.trim() || undefined,
      geetest3_captcha_key: form.geetest3_captcha_key.trim() || undefined,
      turnstile_secret_key: form.turnstile_secret_key.trim() || undefined,
    }))
    toast.success('行为验证设置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存行为验证设置失败'))
  } finally {
    saving.value = false
  }
}

onMounted(() => { void load() })
</script>
