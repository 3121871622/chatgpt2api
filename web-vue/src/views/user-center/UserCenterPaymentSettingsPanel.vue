<template>
  <div class="space-y-4">
    <PanelHeader title="支付设置" align="start">
      <template #copy>
        <p class="mt-1 max-w-5xl text-xs leading-5 text-muted-foreground">
          配置用户端充值使用的支付方式。选择「易支付（epay）」并启用后，用户在用户端充值时，后端会生成易支付支付链接；
          「手动确认（manual）」只创建待支付订单，需要到「充值订单」中手动标记已支付。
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
      title="正在加载支付设置"
      description="读取易支付配置与就绪状态。"
    />

    <template v-else-if="loaded && settings">
      <div class="flex flex-wrap items-center gap-2">
        <StateBadge :tone="settings.available ? 'success' : (settings.ready ? 'info' : 'warning')" shape="rounded">
          {{ settings.available ? '在线充值可用' : (settings.ready ? '配置完整，尚未启用' : '配置未完整') }}
        </StateBadge>
        <StateBadge :tone="settings.enabled ? 'success' : 'muted'" shape="rounded">
          总开关：{{ settings.enabled ? '已开启' : '已关闭' }}
        </StateBadge>
        <StateBadge tone="info" shape="rounded">模式：{{ modeLabel(settings.mode) }}</StateBadge>
        <StateBadge :tone="settings.has_key ? 'success' : 'muted'" shape="rounded">
          商户密钥：{{ settings.has_key ? '已配置' : '未配置' }}
        </StateBadge>
      </div>

      <CalloutBox v-if="settings.env_overrides.length" tone="warning" size="sm">
        以下字段正被环境变量覆盖，运行时以环境变量为准：{{ labelList(settings.env_overrides) }}。保存本页不会取消环境变量覆盖。
      </CalloutBox>
      <CalloutBox v-if="settings.missing.length" tone="warning" size="sm">
        当前已保存配置缺少：{{ labelList(settings.missing) }}。缺少项会在启用易支付时阻止保存。
      </CalloutBox>
      <CalloutBox v-if="settings.available" tone="success" size="sm">
        易支付已就绪：用户在用户端充值时，后端会生成易支付支付链接。
      </CalloutBox>
      <CalloutBox v-else-if="settings.enabled && settings.mode === 'manual'" tone="info" size="sm">
        当前为手动确认模式：用户下单后，请到「充值订单」查询并手动标记已支付。
      </CalloutBox>

      <FormSection title="总开关与模式" density="normal">
        <div class="space-y-4">
          <div>
            <Checkbox :model-value="form.enabled" @update:model-value="form.enabled = $event">启用支付</Checkbox>
            <p class="mt-1 pl-6 text-xs leading-5 text-muted-foreground">
              关闭后用户端在线充值不可用；已有订单仍可在「充值订单」中处理。
            </p>
          </div>
          <FormField
            label="支付模式"
            hint="disabled 关闭；manual 仅生成待支付订单、由管理员手动确认；epay 生成易支付支付链接。"
          >
            <select
              v-model="form.mode"
              class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary"
              aria-label="支付模式"
            >
              <option v-for="option in MODE_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </FormField>
          <p class="text-xs text-muted-foreground">
            签名类型 sign_type：<span class="font-mono text-foreground">{{ settings.sign_type || 'MD5' }}</span>（易支付 v1 仅支持 MD5）
          </p>
        </div>
      </FormSection>

      <FormSection title="易支付商户配置" density="normal">
        <div class="space-y-4">
          <div class="grid gap-3 lg:grid-cols-2">
            <FormField label="网关地址（gateway_url）" hint="易支付网关根地址，不含 query/fragment；例如 https://pay.example.com">
              <Input v-model="form.gatewayUrl" block placeholder="https://pay.example.com" root-class="font-mono" />
            </FormField>
            <FormField label="商户号（pid）" hint="易支付商户后台的商户 ID。">
              <Input v-model="form.pid" block placeholder="1001" root-class="font-mono" />
            </FormField>
          </div>

          <FormField label="商户密钥（merchant_key）" hint="只写字段：已保存的密钥不会回显，留空表示不修改。">
            <div class="flex flex-wrap items-center gap-2">
              <Input
                v-model="form.merchantKey"
                type="password"
                block
                :placeholder="settings.has_key ? '已保存，留空不修改' : '填写商户密钥'"
                root-class="min-w-[14rem] flex-1 font-mono"
              />
              <StateBadge :tone="settings.has_key ? 'success' : 'muted'" size="xs" shape="rounded">
                {{ settings.has_key ? '已配置' : '未配置' }}
              </StateBadge>
            </div>
            <p v-if="settings.has_key" class="mt-1 text-[11px] text-muted-foreground">
              当前已保存：<span class="font-mono">{{ settings.merchant_key_masked || '••••••' }}</span>
            </p>
          </FormField>

          <div class="grid gap-3 lg:grid-cols-2">
            <FormField label="异步通知地址（notify_url）" hint="支付平台服务端回调地址，需公网可达。">
              <Input v-model="form.notifyUrl" block placeholder="https://your-domain/api/payment/epay/notify" root-class="font-mono" />
              <Button size="xs" variant="outline" type="button" root-class="mt-1.5" @click="fillNotifyUrl">
                填入当前站点地址
              </Button>
            </FormField>
            <FormField label="同步跳转地址（return_url）" hint="支付完成后浏览器跳转回的用户端地址。">
              <Input v-model="form.returnUrl" block placeholder="https://your-domain/api/payment/epay/return" root-class="font-mono" />
              <Button size="xs" variant="outline" type="button" root-class="mt-1.5" @click="fillReturnUrl">
                填入当前站点地址
              </Button>
            </FormField>
          </div>

          <FormField label="快捷充值面额（元）" hint="用户端钱包的快捷金额按钮，多个面额用逗号分隔；留空表示只允许手动输入金额。">
            <Input
              v-model="form.amountOptionsText"
              block
              placeholder="10, 20, 50, 100, 200"
              root-class="font-mono"
            />
            <p class="mt-1 text-[11px] text-muted-foreground">
              示例：10, 20, 50, 100, 200；最多 24 个，每个面额不得低于最低充值金额。
            </p>
          </FormField>
        </div>
      </FormSection>

      <FormSection title="支付方式与最低金额" density="normal">
        <div class="space-y-4">
          <FormField label="启用的支付方式（channels）" hint="至少选择一个；默认提供支付宝与微信支付，已存在的其他渠道也会列出。">
            <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
              <Checkbox
                v-for="channel in channelOptions"
                :key="channel"
                :model-value="form.channels.includes(channel)"
                @update:model-value="toggleChannel(channel, $event)"
              >
                {{ channelLabel(channel) }} <span class="font-mono text-[11px]">({{ channel }})</span>
              </Checkbox>
            </div>
          </FormField>

          <div class="grid gap-3 lg:grid-cols-2">
            <FormField label="默认支付方式（default_channel）" hint="必须包含在上方已选支付方式中。">
              <select
                v-model="form.defaultChannel"
                class="h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary disabled:opacity-60"
                :disabled="!form.channels.length"
                aria-label="默认支付方式"
              >
                <option value="">{{ form.channels.length ? '未选择' : '请先选择支付方式' }}</option>
                <option v-for="channel in form.channels" :key="channel" :value="channel">
                  {{ channelLabel(channel) }}（{{ channel }}）
                </option>
              </select>
            </FormField>
            <FormField label="最低充值金额（元）" hint="用户单笔充值不得低于该金额；0 表示不限制。后台按分保存。">
              <div class="flex flex-wrap items-center gap-2">
                <Input v-model="form.minAmountYuan" type="number" min="0" step="0.01" root-class="w-36 font-mono" />
                <span class="text-xs text-muted-foreground">元</span>
                <span class="text-xs" :class="minAmountPreviewTone">{{ minAmountPreview }}</span>
              </div>
            </FormField>
          </div>
        </div>
      </FormSection>

      <FormSection title="配置状态（服务端按已保存配置检测）" density="normal">
        <dl class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div>
            <dt class="text-[11px] text-muted-foreground">配置完整（ready）</dt>
            <dd class="mt-1">
              <StateBadge :tone="settings.ready ? 'success' : 'warning'" size="xs" shape="rounded">
                {{ settings.ready ? '是' : '否' }}
              </StateBadge>
            </dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">可用于在线支付（available）</dt>
            <dd class="mt-1">
              <StateBadge :tone="settings.available ? 'success' : 'muted'" size="xs" shape="rounded">
                {{ settings.available ? '是' : '否' }}
              </StateBadge>
            </dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">缺失字段（missing）</dt>
            <dd class="mt-1 break-words text-xs text-foreground">{{ settings.missing.length ? labelList(settings.missing) : '无' }}</dd>
          </div>
          <div>
            <dt class="text-[11px] text-muted-foreground">环境变量覆盖（env_overrides）</dt>
            <dd class="mt-1 break-words text-xs text-foreground">{{ settings.env_overrides.length ? labelList(settings.env_overrides) : '无' }}</dd>
          </div>
        </dl>
        <p class="mt-3 text-[11px] leading-4 text-muted-foreground">
          最近更新：{{ formatDateTime(settings.updated_at) }}。这些状态来自服务端已保存配置；修改表单后请保存再看最新结果。
        </p>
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
import type { AdminPaymentSettings, AdminPaymentSettingsPayload } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import FormSection from '@/components/ai/FormSection.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import {
  centsToYuanInput,
  formatDateTime,
  parseYuanToCents,
} from '@/views/user-center/userCenterFormat'

const MODE_OPTIONS = [
  { value: 'disabled', label: '关闭支付（disabled）' },
  { value: 'manual', label: '手动确认（manual）' },
  { value: 'epay', label: '易支付（epay）' },
]

const MODE_LABELS: Record<string, string> = {
  disabled: '关闭支付',
  manual: '手动确认',
  epay: '易支付',
}

const CHANNEL_LABELS: Record<string, string> = {
  alipay: '支付宝',
  wxpay: '微信支付',
}

const FIELD_LABELS: Record<string, string> = {
  enabled: '总开关',
  mode: '支付模式',
  gateway_url: '网关地址',
  pid: '商户号',
  merchant_key: '商户密钥',
  notify_url: '异步通知地址',
  return_url: '同步跳转地址',
  channels: '支付方式',
  default_channel: '默认支付方式',
  min_amount_cents: '最低充值金额',
  amount_options_cents: '快捷充值面额',
  sign_type: '签名类型',
}

const toast = useToast()

const settings = ref<AdminPaymentSettings | null>(null)
const loading = ref(false)
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const snapshotKey = ref('')

const form = reactive({
  enabled: false,
  mode: 'disabled',
  gatewayUrl: '',
  pid: '',
  merchantKey: '',
  notifyUrl: '',
  returnUrl: '',
  channels: [] as string[],
  defaultChannel: '',
  minAmountYuan: '0',
  amountOptionsText: '',
})

const dirty = computed(() => serializeForm() !== snapshotKey.value)

const channelOptions = computed(() => {
  const seen = new Set<string>(['alipay', 'wxpay', ...form.channels])
  return [...seen]
})

const minAmountCents = computed(() => parseYuanToCents(form.minAmountYuan))

const minAmountPreview = computed(() => {
  const raw = form.minAmountYuan.trim()
  if (!raw) return '请填写最低金额'
  if (minAmountCents.value === null) return '格式不正确：最多两位小数'
  if (minAmountCents.value < 0) return '不能为负数'
  return `= ${minAmountCents.value} 分`
})

const minAmountPreviewTone = computed(() => {
  const raw = form.minAmountYuan.trim()
  if (!raw) return 'text-rose-600'
  return minAmountCents.value === null || minAmountCents.value < 0 ? 'text-rose-600' : 'text-muted-foreground'
})

function modeLabel(mode: string | null | undefined): string {
  return MODE_LABELS[String(mode || '')] || String(mode || '—')
}

function channelLabel(channel: string): string {
  return CHANNEL_LABELS[channel] || channel
}

function labelList(fields: string[]): string {
  return fields.map(field => FIELD_LABELS[field] || field).join('、')
}

function serializeForm(): string {
  return JSON.stringify({
    enabled: form.enabled,
    mode: form.mode,
    gatewayUrl: form.gatewayUrl.trim(),
    pid: form.pid.trim(),
    merchantKey: form.merchantKey.trim(),
    notifyUrl: form.notifyUrl.trim(),
    returnUrl: form.returnUrl.trim(),
    channels: [...form.channels].sort(),
    defaultChannel: form.defaultChannel,
    minAmountYuan: form.minAmountYuan.trim(),
    amountOptionsText: form.amountOptionsText.trim(),
  })
}

function applySettings(value: AdminPaymentSettings) {
  settings.value = value
  form.enabled = value.enabled
  form.mode = value.mode || 'disabled'
  form.gatewayUrl = value.gateway_url || ''
  form.pid = value.pid || ''
  form.merchantKey = ''
  form.notifyUrl = value.notify_url || ''
  form.returnUrl = value.return_url || ''
  form.channels = [...value.channels]
  form.defaultChannel = value.channels.includes(value.default_channel)
    ? value.default_channel
    : (value.channels[0] || '')
  form.minAmountYuan = centsToYuanInput(value.min_amount_cents ?? 0)
  form.amountOptionsText = (value.amount_options_cents ?? []).map(centsToYuanInput).join(', ')
  snapshotKey.value = serializeForm()
  loaded.value = true
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    applySettings(await userCenterAdminApi.getPaymentSettings())
  } catch (err) {
    error.value = errorMessage(err, '支付设置加载失败')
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

function toggleChannel(channel: string, checked: boolean) {
  const next = new Set(form.channels)
  if (checked) next.add(channel)
  else next.delete(channel)
  form.channels = [...next]
  if (!next.has(form.defaultChannel)) form.defaultChannel = form.channels[0] || ''
}

function currentOrigin(): string {
  return window.location.origin
}

function fillNotifyUrl() {
  form.notifyUrl = `${currentOrigin()}/api/payment/epay/notify`
}

function fillReturnUrl() {
  form.returnUrl = `${currentOrigin()}/api/payment/epay/return`
}

function parseAmountOptions(text: string): number[] | null {
  const parts = text.split(/[\s,，;；]+/).map((item) => item.trim()).filter(Boolean)
  if (parts.length > 24) return null
  const seen = new Set<number>()
  const cents: number[] = []
  for (const part of parts) {
    const parsed = parseYuanToCents(part)
    if (parsed === null || parsed <= 0 || parsed > 100000000) return null
    if (!seen.has(parsed)) {
      seen.add(parsed)
      cents.push(parsed)
    }
  }
  return cents.sort((a, b) => a - b)
}

async function save() {
  const cents = minAmountCents.value
  if (cents === null || cents < 0) {
    toast.error('最低充值金额格式不正确：请输入非负元金额，最多两位小数')
    return
  }
  if (cents > 100000000) {
    toast.error('最低充值金额不能超过 1000000 元')
    return
  }
  if (form.defaultChannel && !form.channels.includes(form.defaultChannel)) {
    toast.error('默认支付方式必须包含在已选支付方式中')
    return
  }
  const amountOptions = parseAmountOptions(form.amountOptionsText)
  if (amountOptions === null) {
    toast.error('快捷充值面额格式不正确：请输入不超过 24 个正数金额，最多两位小数')
    return
  }
  if (amountOptions.some((value) => value < cents)) {
    toast.error('快捷充值面额不能低于最低充值金额')
    return
  }
  const payload: AdminPaymentSettingsPayload = {
    enabled: form.enabled,
    mode: form.mode,
    gateway_url: form.gatewayUrl.trim(),
    pid: form.pid.trim(),
    notify_url: form.notifyUrl.trim(),
    return_url: form.returnUrl.trim(),
    channels: [...form.channels],
    default_channel: form.defaultChannel,
    min_amount_cents: cents,
    amount_options_cents: amountOptions,
    sign_type: settings.value?.sign_type || 'MD5',
  }
  const merchantKey = form.merchantKey.trim()
  if (merchantKey) payload.merchant_key = merchantKey
  saving.value = true
  try {
    const updated = await userCenterAdminApi.savePaymentSettings(payload)
    applySettings(updated)
    toast.success('支付设置已保存')
  } catch (err) {
    toast.error(errorMessage(err, '保存支付设置失败'))
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void load()
})
</script>
