<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import StateBox from '../components/StateBox.vue'
import AppDialog from '../components/AppDialog.vue'
import PageHead from '../components/PageHead.vue'
import { errorMessage, keysApi, withSecondaryVerification } from '../api'
import type { ApiKeyItem } from '../types'
import { copyText } from '../clipboard'
import { formatDateTime, maskedKey } from '../format'
import { toastError, toastSuccess } from '../toast'

const keys = ref<ApiKeyItem[]>([])
const loading = ref(true)
const error = ref('')
const refreshing = ref(false)

const createOpen = ref(false)
const createName = ref('')
const createDailyLimit = ref('0')
const createMonthlyLimit = ref('0')
const createModelLimits = ref('')
const createExpiresAt = ref('')
const createQuota = ref('0')
const createAllowedIps = ref('')
const createError = ref('')
const creating = ref(false)

const revealed = ref<{ name: string; rawKey: string } | null>(null)
const revealedCopied = ref(false)

const deleteTarget = ref<ApiKeyItem | null>(null)
const deleteError = ref('')
const deleting = ref(false)

const togglingId = ref('')
const limitsTarget = ref<ApiKeyItem | null>(null)
const limitsDaily = ref('0')
const limitsMonthly = ref('0')
const limitsModels = ref('')
const limitsExpiresAt = ref('')
const limitsQuota = ref('0')
const limitsAllowedIps = ref('')
const limitsError = ref('')
const limitsSaving = ref(false)

const activeCount = computed(() => keys.value.filter((key) => key.enabled !== false).length)
const deleteOpen = computed(() => deleteTarget.value !== null)
const trimmedCreateName = computed(() => createName.value.trim())
const nameTaken = computed(() => {
  const name = trimmedCreateName.value
  if (!name) return false
  return keys.value.some((key) => (key.name || '').trim() === name)
})

function keyName(key: ApiKeyItem): string {
  return key.name?.trim() || '未命名密钥'
}

async function loadKeys(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await keysApi.list()
    keys.value = result.items ?? []
  } catch (err) {
    error.value = errorMessage(err, '无法加载 API 密钥')
  } finally {
    loading.value = false
  }
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  await loadKeys()
  refreshing.value = false
}

function openCreate(): void {
  createName.value = ''
  createDailyLimit.value = '0'
  createMonthlyLimit.value = '0'
  createModelLimits.value = ''
  createExpiresAt.value = ''
  createQuota.value = '0'
  createAllowedIps.value = ''
  createError.value = ''
  createOpen.value = true
}

function parseLimitInput(value: string): number | null {
  const raw = value.trim() || '0'
  if (!/^\d+$/.test(raw)) return null
  const numeric = Number(raw)
  return Number.isSafeInteger(numeric) && numeric >= 0 ? numeric : null
}

function parseModelLimits(value: string): string[] {
  return [...new Set(value.split(/[\s,，;；]+/).map((item) => item.trim()).filter(Boolean))]
}

function parseAllowedIps(value: string): string[] {
  return [...new Set(value.split(/[\s,，;；]+/).map((item) => item.trim()).filter(Boolean))]
}

function parseQuotaYuan(value: string): number | null {
  const raw = value.trim()
  if (!raw) return 0
  if (!/^\d+(\.\d{1,2})?$/.test(raw)) return null
  const numeric = Number(raw)
  if (!Number.isFinite(numeric) || numeric < 0) return null
  return Math.round(numeric * 100)
}

function quotaYuanText(value: number | undefined): string {
  const cents = Number(value || 0)
  return cents > 0 ? (cents / 100).toFixed(2) : '0'
}

function toDateTimeLocal(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 16)
}

function normaliseExpiryInput(value: string): { ok: boolean; value: string | null } {
  const raw = value.trim()
  if (!raw) return { ok: true, value: null }
  const date = new Date(raw)
  if (Number.isNaN(date.getTime())) return { ok: false, value: null }
  if (date.getTime() <= Date.now()) return { ok: false, value: null }
  return { ok: true, value: date.toISOString() }
}

function openLimits(key: ApiKeyItem): void {
  limitsTarget.value = key
  limitsDaily.value = String(key.image_daily_limit ?? 0)
  limitsMonthly.value = String(key.image_monthly_limit ?? 0)
  limitsModels.value = (key.model_limits || []).join(', ')
  limitsExpiresAt.value = toDateTimeLocal(key.expires_at)
  limitsQuota.value = quotaYuanText(key.quota_cents)
  limitsAllowedIps.value = (key.allowed_ips || []).join(', ')
  limitsError.value = ''
}

function closeLimits(): void {
  if (limitsSaving.value) return
  limitsTarget.value = null
  limitsError.value = ''
}

async function saveLimits(): Promise<void> {
  const target = limitsTarget.value
  if (!target || limitsSaving.value) return
  const daily = parseLimitInput(limitsDaily.value)
  const monthly = parseLimitInput(limitsMonthly.value)
  if (daily === null || monthly === null) {
    limitsError.value = '限额必须是大于等于 0 的整数；0 表示不限制。'
    return
  }
  if (daily > monthly && monthly !== 0) {
    limitsError.value = '每日图片限额不能大于每月图片限额。'
    return
  }
  const expiry = normaliseExpiryInput(limitsExpiresAt.value)
  if (!expiry.ok) {
    limitsError.value = '有效期必须是晚于当前时间的日期时间，留空表示永不过期。'
    return
  }
  const quota = parseQuotaYuan(limitsQuota.value)
  if (quota === null) {
    limitsError.value = '总额度必须是非负数字，最多两位小数；留空或 0 表示不限。'
    return
  }
  limitsSaving.value = true
  limitsError.value = ''
  try {
    await keysApi.update(target.id, {
      image_daily_limit: daily,
      image_monthly_limit: monthly,
      model_limits: parseModelLimits(limitsModels.value),
      expires_at: expiry.value,
      quota_cents: quota,
      allowed_ips: parseAllowedIps(limitsAllowedIps.value),
    })
    limitsTarget.value = null
    toastSuccess('密钥限制已保存')
    await loadKeys()
  } catch (err) {
    limitsError.value = errorMessage(err, '保存密钥限制失败')
  } finally {
    limitsSaving.value = false
  }
}

function closeCreate(): void {
  if (creating.value) return
  createOpen.value = false
}

async function submitCreate(): Promise<void> {
  if (creating.value) return
  const name = trimmedCreateName.value
  if (!name) {
    createError.value = '请填写密钥名称，方便之后识别用途。'
    return
  }
  if (name.length > 64) {
    createError.value = '密钥名称不能超过 64 个字符。'
    return
  }
  if (nameTaken.value) {
    createError.value = '同一账号内已存在同名密钥，请换一个名称。'
    return
  }
  const daily = parseLimitInput(createDailyLimit.value)
  const monthly = parseLimitInput(createMonthlyLimit.value)
  if (daily === null || monthly === null) {
    createError.value = '限额必须是大于等于 0 的整数；0 表示不限制。'
    return
  }
  if (daily > monthly && monthly !== 0) {
    createError.value = '每日图片限额不能大于每月图片限额。'
    return
  }
  const expiry = normaliseExpiryInput(createExpiresAt.value)
  if (!expiry.ok) {
    createError.value = '有效期必须是晚于当前时间的日期时间，留空表示永不过期。'
    return
  }
  const quota = parseQuotaYuan(createQuota.value)
  if (quota === null) {
    createError.value = '总额度必须是非负数字，最多两位小数；留空或 0 表示不限。'
    return
  }
  creating.value = true
  createError.value = ''
  try {
    const result = await withSecondaryVerification((token) => keysApi.create({
      name,
      image_daily_limit: daily,
      image_monthly_limit: monthly,
      model_limits: parseModelLimits(createModelLimits.value),
      expires_at: expiry.value,
      quota_cents: quota,
      allowed_ips: parseAllowedIps(createAllowedIps.value),
    }, token))
    await loadKeys()
    if (!result.raw_key) {
      createError.value = '密钥已创建，但服务端没有返回完整密钥。请关闭后重试或删除该密钥。'
      return
    }
    createOpen.value = false
    revealedCopied.value = false
    revealed.value = { name: result.item?.name || name, rawKey: result.raw_key }
  } catch (err) {
    createError.value = errorMessage(err, '创建密钥失败，请稍后重试')
  } finally {
    creating.value = false
  }
}

function closeReveal(): void {
  revealed.value = null
  revealedCopied.value = false
}

async function copyRevealed(): Promise<void> {
  const current = revealed.value
  if (!current) return
  const ok = await copyText(current.rawKey)
  if (ok) {
    revealedCopied.value = true
    toastSuccess('已复制完整密钥')
  } else {
    toastError('复制失败，请手动选择密钥文本并复制')
  }
}

async function toggleKey(key: ApiKeyItem): Promise<void> {
  if (togglingId.value) return
  togglingId.value = key.id
  const nextEnabled = key.enabled === false
  try {
    const result = await keysApi.update(key.id, { enabled: nextEnabled })
    const updated = result && typeof result === 'object' && 'item' in result ? result.item : result
    if (updated && typeof updated === 'object' && 'id' in updated) {
      keys.value = keys.value.map((item) => (item.id === updated.id ? updated : item))
    } else {
      await loadKeys()
    }
    toastSuccess(nextEnabled ? '密钥已启用' : '密钥已停用')
  } catch (err) {
    toastError(errorMessage(err, '更新密钥状态失败，请稍后重试'))
  } finally {
    togglingId.value = ''
  }
}

function askDelete(key: ApiKeyItem): void {
  deleteError.value = ''
  deleteTarget.value = key
}

function closeDelete(): void {
  if (deleting.value) return
  deleteTarget.value = null
  deleteError.value = ''
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    await withSecondaryVerification((token) => keysApi.remove(target.id, token))
    keys.value = keys.value.filter((item) => item.id !== target.id)
    deleteTarget.value = null
    toastSuccess('API 密钥已删除')
  } catch (err) {
    deleteError.value = errorMessage(err, '删除密钥失败，请稍后重试')
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  void refreshAll()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="API KEYS" title="API 密钥">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="refreshing ? '正在刷新' : '刷新密钥列表'"
          :title="refreshing ? '正在刷新' : '刷新'"
          :disabled="refreshing"
          :aria-busy="refreshing"
          @click="refreshAll"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
        <button type="button" class="up-btn up-btn--primary" @click="openCreate">
          <UiIcon name="plus" :size="15" />创建 API 密钥
        </button>
      </template>
      API 密钥用于以 <code class="up-code">Authorization: Bearer sk-…</code> 调用本站
      <code class="up-code">/v1</code> 接口。完整密钥只在创建成功后显示一次，列表中只展示前缀掩码；
      同一账号内密钥名称不能重复，不同账号可以使用相同名称。
    </PageHead>

    <section class="up-card up-card--flush" aria-labelledby="up-keys-title">
      <div class="up-card__head up-card__head--pad">
        <div>
          <p class="up-kicker">API KEYS</p>
          <h2 id="up-keys-title" class="up-card__title">我的密钥</h2>
        </div>
        <span class="up-card__meta">共 {{ keys.length }} 个 · 启用 {{ activeCount }} 个</span>
      </div>

      <div v-if="loading && !keys.length" class="up-skelrows up-pad16" aria-hidden="true">
        <div v-for="i in 3" :key="i" class="up-skel up-skel--row"></div>
      </div>
      <StateBox
        v-else-if="error && !keys.length"
        tone="error"
        title="无法加载 API 密钥"
        :message="error"
        class="up-margin16"
      >
        <button type="button" class="up-btn up-btn--sm" @click="loadKeys">重试</button>
      </StateBox>
      <StateBox
        v-else-if="!keys.length"
        title="还没有 API 密钥"
        message="创建一把密钥，在应用或脚本里调用模型。密钥只会在创建后展示一次，请提前准备好保存位置。"
        class="up-margin16"
      >
        <button type="button" class="up-btn up-btn--sm up-btn--primary" @click="openCreate">
          <UiIcon name="plus" :size="14" />创建 API 密钥
        </button>
      </StateBox>
      <template v-else>
        <div v-if="error" class="up-alert up-alert--warning up-margin16" role="status">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">密钥列表可能不是最新：{{ error }}</div>
        </div>
        <div class="up-tablewrap up-tablewrap--plain">
          <table class="up-table">
            <thead>
              <tr>
                <th scope="col">名称</th>
                <th scope="col">密钥</th>
                <th scope="col">状态</th>
                <th scope="col">创建时间</th>
                <th scope="col">最近使用</th>
                <th scope="col" class="up-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="key in keys" :key="key.id">
                <td data-label="名称">
                  <div class="up-tdvalue">
                    <span class="up-keyname">{{ keyName(key) }}</span>
                    <span class="up-subline up-mono">ID {{ key.id }}</span>
                    <span v-if="key.model_limits?.length" class="up-subline">模型限制：{{ key.model_limits.join(', ') }}</span>
                    <span v-if="key.quota_cents" class="up-subline">
                      总额度：{{ formatMoney(key.quota_used_cents ?? 0) }} / {{ formatMoney(key.quota_cents) }}
                    </span>
                    <span v-if="key.allowed_ips?.length" class="up-subline">IP 白名单：{{ key.allowed_ips.join(', ') }}</span>
                    <span v-if="key.image_daily_limit || key.image_monthly_limit" class="up-subline">
                      图片限额：今日 {{ key.image_daily_used ?? 0 }}/{{ key.image_daily_limit || '不限' }} · 本月 {{ key.image_monthly_used ?? 0 }}/{{ key.image_monthly_limit || '不限' }}
                    </span>
                  </div>
                </td>
                <td data-label="密钥">
                  <div class="up-tdvalue"><code class="up-keychip">{{ maskedKey(key.key_prefix) }}</code></div>
                </td>
                <td data-label="状态">
                  <div class="up-tdvalue">
                    <ToneBadge
                      :tone="key.enabled === false ? 'muted' : 'success'"
                      :label="key.enabled === false ? '已停用' : '已启用'"
                    />
                  </div>
                </td>
                <td data-label="创建时间" class="up-nowrap">
                  <div class="up-tdvalue">{{ formatDateTime(key.created_at) }}</div>
                </td>
                <td data-label="最近使用">
                  <div class="up-tdvalue up-cellstack">
                    <span>{{ key.last_used_at ? formatDateTime(key.last_used_at) : '从未使用' }}</span>
                    <span v-if="key.expires_at" class="up-subline">到期 {{ formatDateTime(key.expires_at) }}</span>
                  </div>
                </td>
                <td data-label="操作">
                  <div class="up-tdvalue up-rowactions">
                    <button
                      type="button"
                      class="up-btn up-btn--sm"
                      @click="openLimits(key)"
                    >限制</button>
                    <button
                      type="button"
                      class="up-btn up-btn--sm"
                      :disabled="togglingId === key.id"
                      @click="toggleKey(key)"
                    >
                      {{ key.enabled === false ? '启用' : '停用' }}
                    </button>
                    <button type="button" class="up-btn up-btn--sm up-btn--danger" @click="askDelete(key)">
                      <UiIcon name="trash" :size="13" />删除
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </section>

    <AppDialog
      :open="createOpen"
      title="创建 API 密钥"
      eyebrow="NEW API KEY"
      width="440px"
      :closable="!creating"
      @close="closeCreate"
    >
      <form class="up-dialogform" @submit.prevent="submitCreate">
        <div class="up-field">
          <label class="up-label" for="key-name">密钥名称</label>
          <input
            id="key-name"
            v-model="createName"
            class="up-input"
            type="text"
            maxlength="64"
            autocomplete="off"
            placeholder="例如：个人脚本 / 应用名称"
            :disabled="creating"
            :aria-invalid="nameTaken ? 'true' : undefined"
            aria-describedby="key-name-hint"
            data-autofocus
            @input="createError = ''"
          />
          <p id="key-name-hint" class="up-hint" :class="{ 'up-hint--danger': nameTaken }">
            <template v-if="nameTaken">当前账号已存在同名密钥，请换一个名称。</template>
            <template v-else>同一账号内密钥名称不能重复；不同账号可以使用相同名称。名称仅用于识别用途，不影响密钥权限。</template>
          </p>
        </div>
        <div v-if="createError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ createError }}</div>
        </div>
        <div class="up-keylimits">
          <div class="up-field">
            <label class="up-label" for="key-daily-limit">每日图片限额（0 = 不限）</label>
            <input id="key-daily-limit" v-model="createDailyLimit" class="up-input up-mono" type="number" min="0" step="1" :disabled="creating" />
          </div>
          <div class="up-field">
            <label class="up-label" for="key-monthly-limit">每月图片限额（0 = 不限）</label>
            <input id="key-monthly-limit" v-model="createMonthlyLimit" class="up-input up-mono" type="number" min="0" step="1" :disabled="creating" />
          </div>
        </div>
        <div class="up-field">
          <label class="up-label" for="key-model-limits">模型限制（逗号分隔，留空 = 所有模型）</label>
          <input
            id="key-model-limits"
            v-model="createModelLimits"
            class="up-input up-mono"
            type="text"
            autocomplete="off"
            placeholder="例如 gpt-image-2, gpt-6"
            :disabled="creating"
          />
          <p class="up-hint">限制后只有列出的模型可以调用；分组可见模型与这里的白名单同时生效。</p>
        </div>
        <div class="up-field">
          <label class="up-label" for="key-expires-at">有效期至（可选，留空 = 永不过期）</label>
          <input
            id="key-expires-at"
            v-model="createExpiresAt"
            class="up-input"
            type="datetime-local"
            :disabled="creating"
          />
          <p class="up-hint">到期后密钥将自动失效；后续可在密钥限制中续期或清空有效期。</p>
        </div>
        <div class="up-keylimits">
          <div class="up-field">
            <label class="up-label" for="key-quota">总额度（元，0 = 不限）</label>
            <input id="key-quota" v-model="createQuota" class="up-input up-mono" type="text" inputmode="decimal" autocomplete="off" placeholder="例如 100" :disabled="creating" />
            <p class="up-hint">累计已扣费达到总额度后，该密钥的后续调用会被拒绝。</p>
          </div>
          <div class="up-field">
            <label class="up-label" for="key-allowed-ips">IP 白名单（可选，留空 = 不限）</label>
            <input id="key-allowed-ips" v-model="createAllowedIps" class="up-input up-mono" type="text" autocomplete="off" placeholder="1.2.3.4, 10.0.0.0/24" :disabled="creating" />
            <p class="up-hint">支持单个 IP 或 CIDR；多个用逗号分隔。</p>
          </div>
        </div>
        <p class="up-hint">
          创建成功后，完整密钥只会显示一次。请立即复制并妥善保存，关闭窗口后将无法再次查看。
        </p>
        <div class="up-dialogform__actions">
          <button type="button" class="up-btn" :disabled="creating" @click="closeCreate">取消</button>
          <button type="submit" class="up-btn up-btn--primary" :disabled="creating || nameTaken">
            {{ creating ? '正在创建…' : '创建密钥' }}
          </button>
        </div>
      </form>
    </AppDialog>

    <AppDialog
      :open="limitsTarget !== null"
      title="API 密钥限制"
      eyebrow="KEY LIMITS"
      width="440px"
      :closable="!limitsSaving"
      @close="closeLimits"
    >
      <form v-if="limitsTarget" class="up-dialogform" @submit.prevent="saveLimits">
        <p class="up-dialogtext">为密钥「{{ keyName(limitsTarget) }}」设置图片次数限额、模型白名单和有效期。</p>
        <div class="up-keylimits">
          <div class="up-field">
            <label class="up-label" for="limit-daily">每日图片限额（0 = 不限）</label>
            <input id="limit-daily" v-model="limitsDaily" class="up-input up-mono" type="number" min="0" step="1" :disabled="limitsSaving" />
          </div>
          <div class="up-field">
            <label class="up-label" for="limit-monthly">每月图片限额（0 = 不限）</label>
            <input id="limit-monthly" v-model="limitsMonthly" class="up-input up-mono" type="number" min="0" step="1" :disabled="limitsSaving" />
          </div>
        </div>
        <div class="up-field">
          <label class="up-label" for="limit-models">模型限制（逗号分隔，留空 = 所有模型）</label>
          <input id="limit-models" v-model="limitsModels" class="up-input up-mono" type="text" autocomplete="off" placeholder="例如 gpt-image-2, gpt-6" :disabled="limitsSaving" />
          <p class="up-hint">图片日/月限额只限制图片调用次数；模型限制同时约束对话与图片模型。</p>
        </div>
        <div class="up-field">
          <label class="up-label" for="limit-expires-at">有效期至（留空 = 永不过期）</label>
          <input
            id="limit-expires-at"
            v-model="limitsExpiresAt"
            class="up-input"
            type="datetime-local"
            :disabled="limitsSaving"
          />
          <p class="up-hint">到期后密钥自动失效；清空并保存即可恢复为永不过期。</p>
        </div>
        <div class="up-keylimits">
          <div class="up-field">
            <label class="up-label" for="limit-quota">总额度（元，0 = 不限）</label>
            <input id="limit-quota" v-model="limitsQuota" class="up-input up-mono" type="text" inputmode="decimal" autocomplete="off" placeholder="例如 100" :disabled="limitsSaving" />
            <p class="up-hint">按累计已扣费计算；调低为已用金额以下时，后续调用会被拒绝。</p>
          </div>
          <div class="up-field">
            <label class="up-label" for="limit-allowed-ips">IP 白名单（可选，留空 = 不限）</label>
            <input id="limit-allowed-ips" v-model="limitsAllowedIps" class="up-input up-mono" type="text" autocomplete="off" placeholder="1.2.3.4, 10.0.0.0/24" :disabled="limitsSaving" />
            <p class="up-hint">留空并保存表示取消 IP 限制；支持单个 IP 或 CIDR。</p>
          </div>
        </div>
        <div v-if="limitsError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ limitsError }}</div>
        </div>
        <div class="up-dialogform__actions">
          <button type="button" class="up-btn" :disabled="limitsSaving" @click="closeLimits">取消</button>
          <button type="submit" class="up-btn up-btn--primary" :disabled="limitsSaving">
            {{ limitsSaving ? '保存中…' : '保存限制' }}
          </button>
        </div>
      </form>
    </AppDialog>

    <AppDialog
      :open="revealed !== null"
      title="保存你的 API 密钥"
      eyebrow="ONE-TIME SECRET"
      width="500px"
      @close="closeReveal"
    >
      <template v-if="revealed">
        <div class="up-alert up-alert--warning" role="note">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">
            完整密钥只会在这里显示一次。关闭后无法再次查看，请立即复制并妥善保存在安全的地方。
          </div>
        </div>
        <p class="up-secret__label">{{ revealed.name }}</p>
        <div class="up-secret">
          <code class="up-secret__code">{{ revealed.rawKey }}</code>
          <button type="button" class="up-btn up-btn--sm" @click="copyRevealed">
            <UiIcon :name="revealedCopied ? 'check' : 'copy'" :size="14" />
            {{ revealedCopied ? '已复制' : '复制' }}
          </button>
        </div>
        <p class="up-hint">
          请不要把密钥提交到 Git 仓库、聊天记录或客户端代码中。泄露后请立即删除并重新创建。
        </p>
      </template>
      <template #footer>
        <button type="button" class="up-btn up-btn--primary" @click="closeReveal">我已保存，关闭</button>
      </template>
    </AppDialog>

    <AppDialog
      :open="deleteOpen"
      title="删除 API 密钥"
      eyebrow="DELETE KEY"
      width="440px"
      :closable="!deleting"
      @close="closeDelete"
    >
      <template v-if="deleteTarget">
        <p class="up-dialogtext">
          确认删除密钥「<strong>{{ keyName(deleteTarget) }}</strong>」吗？删除后，使用该密钥的调用会立即失败，此操作不可撤销。
        </p>
        <div v-if="deleteError" class="up-alert up-alert--danger up-mt12" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ deleteError }}</div>
        </div>
      </template>
      <template #footer>
        <button type="button" class="up-btn" :disabled="deleting" @click="closeDelete">取消</button>
        <button type="button" class="up-btn up-btn--danger" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '正在删除…' : '删除密钥' }}
        </button>
      </template>
    </AppDialog>
  </div>
</template>

<style scoped>
.up-keylimits {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 479px) {
  .up-keylimits {
    grid-template-columns: 1fr;
  }
}
</style>
