<template>
  <div class="space-y-4">
    <PanelHeader title="邮件通知" align="start">
      <template #copy>
        <p class="mt-1 max-w-5xl text-xs leading-5 text-muted-foreground">
          配置 SMTP 发信，用于注册欢迎、充值/套餐到账等通知。密码只写不回显；保存后可在下方发送测试邮件验证连通性。
        </p>
      </template>
      <template #actions>
        <StateBadge v-if="dirty" tone="warning" size="xs" shape="rounded">有未保存修改</StateBadge>
        <Button size="sm" variant="outline" :disabled="loading || saving" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
        <Button size="sm" variant="primary" :disabled="!dirty || loading || saving || !loaded" @click="save">
          {{ saving ? '保存中...' : '保存设置' }}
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
      title="正在加载邮件通知设置"
      description="读取 SMTP 配置与就绪状态。"
    />

    <template v-else-if="loaded && settings">
      <div class="flex flex-wrap items-center gap-2">
        <StateBadge :tone="settings.ready ? 'success' : (settings.enabled ? 'warning' : 'muted')" shape="rounded">
          {{ settings.ready ? '邮件通知已就绪' : (settings.enabled ? '已启用但配置不完整' : '邮件通知已关闭') }}
        </StateBadge>
        <StateBadge :tone="settings.configured ? 'success' : 'warning'" shape="rounded">
          SMTP 配置：{{ settings.configured ? '完整' : '不完整' }}
        </StateBadge>
        <StateBadge :tone="settings.has_password ? 'success' : 'muted'" shape="rounded">
          SMTP 密码：{{ settings.has_password ? '已配置' : '未配置' }}
        </StateBadge>
      </div>

      <CalloutBox v-if="settings.missing.length" tone="warning" size="sm">
        当前已保存配置缺少：{{ missingLabelList }}。启用邮件通知前需补全并保存。
      </CalloutBox>
      <CalloutBox v-if="settings.ready" tone="success" size="sm">
        邮件通知已启用：注册欢迎、充值到账等事件会按服务端模板发送邮件。
      </CalloutBox>

      <FormSection title="总开关" density="normal">
        <div>
          <Checkbox :model-value="form.enabled" @update:model-value="form.enabled = $event">启用邮件通知</Checkbox>
          <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
            启用后才会发送注册欢迎、充值到账等通知；关闭不影响登录注册。
          </p>
        </div>
      </FormSection>

      <FormSection title="SMTP 服务器" density="normal">
        <div class="space-y-4">
          <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_10rem]">
            <FormField label="SMTP 服务器（smtp_host）" required hint="只填主机名，例如 smtp.qq.com，不要带协议或路径。">
              <Input v-model="form.smtpHost" block placeholder="smtp.qq.com" root-class="font-mono" />
            </FormField>
            <FormField label="端口（smtp_port）" required hint="465 通常用 SSL；587 通常用 STARTTLS。">
              <Input v-model="form.smtpPort" type="number" min="1" max="65535" root-class="font-mono" />
            </FormField>
          </div>

          <div class="space-y-1.5">
            <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
              <Checkbox :model-value="form.useSsl" @update:model-value="setUseSsl($event)">
                使用 SSL（use_ssl）
              </Checkbox>
              <Checkbox :model-value="form.starttls" @update:model-value="setStarttls($event)">
                使用 STARTTLS（starttls）
              </Checkbox>
            </div>
            <p class="text-xs text-muted-foreground">SSL 与 STARTTLS 二选一；同时勾选时服务端会拒绝保存。</p>
          </div>

          <div class="grid gap-3 lg:grid-cols-2">
            <FormField label="用户名（username）" hint="本地中继可留空；用户名非空时必须配置密码。">
              <Input v-model="form.username" block placeholder="you@example.com" root-class="font-mono" />
            </FormField>
            <FormField label="密码 / 授权码（password）" hint="只写字段：已保存的密码不会回显，留空表示不修改。">
              <div class="flex flex-wrap items-center gap-2">
                <Input
                  v-model="form.password"
                  type="password"
                  block
                  :placeholder="settings.has_password ? '已保存，留空不修改' : '填写 SMTP 密码或授权码'"
                  root-class="min-w-[14rem] flex-1 font-mono"
                />
                <StateBadge :tone="settings.has_password ? 'success' : 'muted'" size="xs" shape="rounded">
                  {{ settings.has_password ? '已配置' : '未配置' }}
                </StateBadge>
              </div>
            </FormField>
          </div>
        </div>
      </FormSection>

      <FormSection title="发件人与站点地址" density="normal">
        <div class="space-y-4">
          <div class="grid gap-3 lg:grid-cols-2">
            <FormField label="发件人邮箱（from_email）" required hint="作为 From 地址，也是测试收件人留空时的默认收件地址。">
              <Input v-model="form.fromEmail" type="email" block placeholder="noreply@example.com" root-class="font-mono" />
            </FormField>
            <FormField label="发件人名称（from_name）" hint="可选，显示在收件人的发件人名称里。">
              <Input v-model="form.fromName" block placeholder="倾梦通知" />
            </FormField>
          </div>
          <FormField label="用户端地址（base_url）" hint="可选，用于邮件里的用户端链接；需以 http:// 或 https:// 开头。">
            <Input v-model="form.baseUrl" block placeholder="https://your-domain" root-class="font-mono" />
            <Button size="xs" variant="outline" type="button" root-class="mt-1.5" @click="fillBaseUrl">
              填入当前站点地址
            </Button>
          </FormField>
        </div>
      </FormSection>

      <FormSection title="配置状态（服务端按已保存配置检测）" density="normal">
        <dl class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div>
            <dt class="text-[11px] text-muted-foreground">连接已配置（configured）</dt>
            <dd class="mt-1">
              <StateBadge :tone="settings.configured ? 'success' : 'warning'" size="xs" shape="rounded">
                {{ settings.configured ? '是' : '否' }}
              </StateBadge>
            </dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">通知已就绪（ready）</dt>
            <dd class="mt-1">
              <StateBadge :tone="settings.ready ? 'success' : 'muted'" size="xs" shape="rounded">
                {{ settings.ready ? '是' : '否' }}
              </StateBadge>
            </dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">缺失字段（missing）</dt>
            <dd class="mt-1 break-words text-xs text-foreground">{{ settings.missing.length ? missingLabelList : '无' }}</dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">最近更新</dt>
            <dd class="mt-1 text-xs text-foreground">{{ formatDateTime(settings.updated_at) }}</dd>
          </div>
        </dl>
        <p class="mt-3 text-[11px] leading-4 text-muted-foreground">
          这些状态来自服务端已保存配置；修改表单后请保存再看最新结果。
        </p>
      </FormSection>

      <FormSection title="测试发送" density="normal">
        <div class="space-y-3">
          <FormField
            label="测试收件人（可选）"
            hint="留空时发送到已保存的发件人邮箱。测试使用已保存的 SMTP 配置，所以请先保存修改。"
          >
            <div class="flex flex-wrap items-center gap-2">
              <Input
                v-model="testTo"
                type="email"
                block
                placeholder="recipient@example.com"
                root-class="min-w-[16rem] flex-1"
              />
              <Button
                size="sm"
                variant="outline"
                :disabled="dirty || testing || saving || loading"
                @click="testSend"
              >
                {{ testing ? '发送中...' : '发送测试邮件' }}
              </Button>
            </div>
          </FormField>
          <p v-if="dirty" class="text-xs text-muted-foreground">当前有未保存修改，请先保存后再发送测试邮件。</p>
          <p class="text-[11px] leading-4 text-muted-foreground">
            测试发送会实际连接 SMTP 服务器并发出邮件；SMTP 配置不完整时会返回错误提示。
          </p>

          <CalloutBox v-if="testResult" :tone="testResult.ok ? 'success' : 'warning'" size="sm">
            <p>{{ testResult.message || '测试邮件已发送，请检查收件箱（含垃圾邮件）' }}</p>
            <p v-if="testResult.to" class="mt-1 text-xs">收件人：{{ testResult.to }}</p>
            <p v-if="testResult.message_id" class="mt-1 break-all font-mono text-[11px]">Message-ID：{{ testResult.message_id }}</p>
          </CalloutBox>
          <CalloutBox v-if="testError" tone="error" size="sm">{{ testError }}</CalloutBox>
        </div>
      </FormSection>

      <div class="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" :disabled="!dirty || loading || saving" @click="save">
          {{ saving ? '保存中...' : '保存设置' }}
        </Button>
        <Button size="sm" variant="outline" :disabled="!dirty || saving" @click="discardChanges">放弃修改</Button>
        <StateBadge v-if="dirty" tone="warning" size="xs" shape="rounded">有未保存修改</StateBadge>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, FormField, Input } from 'nanocat-ui'
import type {
  AdminEmailSettings,
  AdminEmailSettingsPayload,
  AdminEmailTestResult,
} from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import FormSection from '@/components/ai/FormSection.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const FIELD_LABELS: Record<string, string> = {
  enabled: '总开关',
  smtp_host: 'SMTP 服务器',
  smtp_port: 'SMTP 端口',
  username: '用户名',
  password: 'SMTP 密码',
  from_email: '发件人邮箱',
}

const toast = useToast()

const settings = ref<AdminEmailSettings | null>(null)
const loading = ref(false)
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const snapshotKey = ref('')

const form = reactive({
  enabled: false,
  smtpHost: '',
  smtpPort: '465',
  useSsl: true,
  starttls: false,
  username: '',
  password: '',
  fromEmail: '',
  fromName: '',
  baseUrl: '',
})

const testTo = ref('')
const testing = ref(false)
const testResult = ref<AdminEmailTestResult | null>(null)
const testError = ref('')

const dirty = computed(() => serializeForm() !== snapshotKey.value)
const missingLabelList = computed(() => (settings.value?.missing || []).map(field => FIELD_LABELS[field] || field).join('、'))

function serializeForm(): string {
  return JSON.stringify({
    enabled: form.enabled,
    smtpHost: form.smtpHost.trim(),
    smtpPort: form.smtpPort.trim(),
    useSsl: form.useSsl,
    starttls: form.starttls,
    username: form.username.trim(),
    password: form.password.trim(),
    fromEmail: form.fromEmail.trim(),
    fromName: form.fromName.trim(),
    baseUrl: form.baseUrl.trim(),
  })
}

function applySettings(value: AdminEmailSettings) {
  settings.value = value
  form.enabled = value.enabled
  form.smtpHost = value.smtp_host || ''
  form.smtpPort = String(value.smtp_port || 465)
  form.useSsl = value.use_ssl
  form.starttls = value.starttls
  form.username = value.username || ''
  form.password = ''
  form.fromEmail = value.from_email || ''
  form.fromName = value.from_name || ''
  form.baseUrl = value.base_url || ''
  snapshotKey.value = serializeForm()
  testResult.value = null
  testError.value = ''
  loaded.value = true
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    applySettings(await userCenterAdminApi.getEmailSettings())
  } catch (err) {
    error.value = errorMessage(err, '邮件通知设置加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() {
  return load()
}

function discardChanges() {
  if (settings.value) applySettings(settings.value)
}

function setUseSsl(value: boolean) {
  form.useSsl = value
  if (value) form.starttls = false
}

function setStarttls(value: boolean) {
  form.starttls = value
  if (value) form.useSsl = false
}

function fillBaseUrl() {
  form.baseUrl = window.location.origin
}

async function save() {
  const portRaw = form.smtpPort.trim()
  const port = Number(portRaw)
  if (!/^\d+$/.test(portRaw) || !Number.isInteger(port) || port < 1 || port > 65535) {
    toast.error('SMTP 端口必须是 1 到 65535 的整数')
    return
  }
  if (form.useSsl && form.starttls) {
    toast.error('SSL 与 STARTTLS 只能二选一')
    return
  }
  const payload: AdminEmailSettingsPayload = {
    enabled: form.enabled,
    smtp_host: form.smtpHost.trim(),
    smtp_port: port,
    use_ssl: form.useSsl,
    starttls: form.starttls,
    username: form.username.trim(),
    from_email: form.fromEmail.trim(),
    from_name: form.fromName.trim(),
    base_url: form.baseUrl.trim(),
  }
  const password = form.password.trim()
  if (password) payload.password = password
  saving.value = true
  try {
    const updated = await userCenterAdminApi.saveEmailSettings(payload)
    applySettings(updated)
    toast.success('邮件通知设置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存邮件通知设置失败'))
  } finally {
    saving.value = false
  }
}

async function testSend() {
  if (dirty.value) {
    toast.warning('请先保存修改，再发送测试邮件')
    return
  }
  testing.value = true
  testResult.value = null
  testError.value = ''
  try {
    const result = await userCenterAdminApi.testEmailSettings(testTo.value.trim())
    testResult.value = result
    toast.success(result.message || '测试邮件已发送')
  } catch (err) {
    testError.value = errorMessage(err, '测试邮件发送失败')
    toast.error(testError.value)
  } finally {
    testing.value = false
  }
}

onMounted(() => {
  void load()
})
</script>
