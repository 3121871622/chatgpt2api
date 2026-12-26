<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import UiIcon from '../components/UiIcon.vue'
import ToneBadge from '../components/ToneBadge.vue'
import PageHead from '../components/PageHead.vue'
import AppDialog from '../components/AppDialog.vue'
import { errorMessage, profileApi, securityApi } from '../api'
import type { LoginSession, PasskeyItem, SecurityStatus, TwoFactorSetup, TwoFactorStatus } from '../types'
import { createPasskeyCredential, passkeySupported } from '../webauthn'
import { useUserAuthStore } from '../stores/auth'
import { usePortalStore } from '../stores/portal'
import {
  formatDateTime,
  groupMultiplierText,
  groupName,
  initials,
  userStatusMeta,
} from '../format'
import { toastSuccess } from '../toast'

const auth = useUserAuthStore()
const portal = usePortalStore()
const router = useRouter()

const displayName = ref(auth.user?.display_name || '')
const saving = ref(false)
const saveError = ref('')
const profileError = ref('')
const loading = ref(false)
const loggingOut = ref(false)
const security = ref<SecurityStatus | null>(null)
const securityDialog = ref<'' | 'set' | 'change' | 'disable'>('')
const secLogin = ref('')
const secCurrent = ref('')
const secNew = ref('')
const secConfirm = ref('')
const secBusy = ref(false)
const secError = ref('')
const passwordDialogOpen = ref(false)
const pwdCurrent = ref('')
const pwdNew = ref('')
const pwdConfirm = ref('')
const pwdBusy = ref(false)
const pwdError = ref('')
const sessions = ref<LoginSession[]>([])
const sessionsLoading = ref(false)
const sessionsError = ref('')
const revokingSessionId = ref('')
const revokingOthers = ref(false)
const twoFactor = ref<TwoFactorStatus | null>(null)
const twoFactorSetup = ref<TwoFactorSetup | null>(null)
const twoFactorCode = ref('')
const twoFactorBusy = ref(false)
const twoFactorError = ref('')
const passkeys = ref<PasskeyItem[]>([])
const passkeysLoading = ref(false)
const passkeysError = ref('')
const passkeyBusy = ref(false)
const passkeyLabel = ref('')
const emailVerifyCode = ref('')
const emailVerifyBusy = ref(false)
const emailCodeBusy = ref(false)
const emailVerifyError = ref('')
const emailVerifyMessage = ref('')

const savedName = computed(() => (auth.user?.display_name || '').trim())
const dirty = computed(() => displayName.value.trim() !== savedName.value)
const statusMeta = computed(() => userStatusMeta(auth.user?.status))
const emailVerified = computed(() => !!auth.user?.email_verified_at)
const verificationText = computed(() => {
  if (emailVerified.value) return auth.user?.email_verified_at ? `已验证 · ${formatDateTime(auth.user.email_verified_at)}` : '已验证'
  if (auth.emailVerificationRequired) return '待验证'
  return '当前站点不要求邮箱验证'
})
const groupText = computed(() => groupName(portal.group))
const groupRate = computed(() => groupMultiplierText(portal.group))
const avatarText = computed(() => initials(auth.user))

async function loadProfile(): Promise<void> {
  loading.value = true
  profileError.value = ''
  try {
    await auth.refreshProfile()
    displayName.value = auth.user?.display_name || ''
  } catch (err) {
    profileError.value = errorMessage(err, '无法加载个人资料')
  } finally {
    loading.value = false
  }
}

async function sendEmailVerifyCode(): Promise<void> {
  if (emailCodeBusy.value) return
  emailVerifyError.value = ''
  emailVerifyMessage.value = ''
  emailCodeBusy.value = true
  try {
    await profileApi.sendVerifyEmailCode()
    emailVerifyMessage.value = '验证码已发送到登录邮箱，10 分钟内有效。'
  } catch (err) {
    emailVerifyError.value = errorMessage(err, '验证码发送失败，请稍后重试')
  } finally {
    emailCodeBusy.value = false
  }
}

async function verifyProfileEmail(): Promise<void> {
  if (emailVerifyBusy.value) return
  emailVerifyError.value = ''
  emailVerifyMessage.value = ''
  if (!emailVerifyCode.value.trim()) {
    emailVerifyError.value = '请输入邮箱验证码'
    return
  }
  emailVerifyBusy.value = true
  try {
    await profileApi.verifyEmail(emailVerifyCode.value.trim())
    await auth.refreshProfile()
    emailVerifyCode.value = ''
    toastSuccess('邮箱验证成功')
  } catch (err) {
    emailVerifyError.value = errorMessage(err, '邮箱验证失败，请检查验证码')
  } finally {
    emailVerifyBusy.value = false
  }
}

async function loadSecurity(): Promise<void> {
  try {
    security.value = await securityApi.status()
  } catch {
    /* the profile page remains usable even if the optional security call fails */
  }
}

async function loadSessions(): Promise<void> {
  sessionsLoading.value = true
  sessionsError.value = ''
  try {
    const result = await securityApi.sessions()
    sessions.value = result.items ?? []
  } catch (err) {
    sessionsError.value = errorMessage(err, '登录会话加载失败')
  } finally {
    sessionsLoading.value = false
  }
}

async function loadTwoFactor(): Promise<void> {
  try {
    twoFactor.value = await securityApi.twoFactorStatus()
  } catch {
    /* optional security block; the rest of profile still works */
  }
}

async function loadPasskeys(): Promise<void> {
  passkeysLoading.value = true
  passkeysError.value = ''
  try {
    passkeys.value = (await securityApi.passkeys()).items ?? []
  } catch (err) {
    passkeysError.value = errorMessage(err, '通行密钥加载失败')
  } finally {
    passkeysLoading.value = false
  }
}

async function addPasskey(): Promise<void> {
  if (passkeyBusy.value) return
  if (!passkeySupported()) {
    passkeysError.value = '当前浏览器不支持通行密钥（WebAuthn）或当前不是安全上下文（HTTPS）。'
    return
  }
  passkeyBusy.value = true
  passkeysError.value = ''
  try {
    const options = await securityApi.passkeyRegistrationOptions()
    const credential = await createPasskeyCredential(options)
    await securityApi.registerPasskey(
      options.challenge_token,
      credential as unknown as Record<string, unknown>,
      passkeyLabel.value.trim() || '通行密钥',
    )
    passkeyLabel.value = ''
    toastSuccess('通行密钥已添加')
    await loadPasskeys()
  } catch (err) {
    const name = (err as { name?: string })?.name
    if (name === 'NotAllowedError') passkeysError.value = '已取消添加通行密钥，或超时未确认。'
    else passkeysError.value = errorMessage(err, '添加通行密钥失败')
  } finally {
    passkeyBusy.value = false
  }
}

async function removePasskey(item: PasskeyItem): Promise<void> {
  if (passkeyBusy.value) return
  if (!window.confirm(`确定删除通行密钥「${item.label}」吗？删除后无法再用它登录。`)) return
  passkeyBusy.value = true
  passkeysError.value = ''
  try {
    await securityApi.deletePasskey(item.id)
    toastSuccess('通行密钥已删除')
    await loadPasskeys()
  } catch (err) {
    passkeysError.value = errorMessage(err, '删除通行密钥失败')
  } finally {
    passkeyBusy.value = false
  }
}

async function beginTwoFactor(): Promise<void> {
  twoFactorError.value = ''
  twoFactorBusy.value = true
  try {
    twoFactorSetup.value = await securityApi.beginTwoFactorSetup()
    twoFactorCode.value = ''
  } catch (err) {
    twoFactorError.value = errorMessage(err, '两步验证设置失败')
  } finally {
    twoFactorBusy.value = false
  }
}

function closeTwoFactorSetup(): void {
  if (twoFactorBusy.value) return
  twoFactorSetup.value = null
  twoFactorCode.value = ''
  twoFactorError.value = ''
}

async function enableTwoFactor(): Promise<void> {
  if (twoFactorBusy.value) return
  if (!/^\d{6}$/.test(twoFactorCode.value.trim())) {
    twoFactorError.value = '请输入 6 位动态验证码'
    return
  }
  twoFactorBusy.value = true
  twoFactorError.value = ''
  try {
    twoFactor.value = await securityApi.enableTwoFactor(twoFactorCode.value.trim())
    twoFactorSetup.value = null
    twoFactorReset()
    toastSuccess('两步验证已开启')
  } catch (err) {
    twoFactorError.value = errorMessage(err, '开启两步验证失败')
  } finally {
    twoFactorBusy.value = false
  }
}

function twoFactorReset(): void {
  twoFactorCode.value = ''
}

async function disableTwoFactor(): Promise<void> {
  if (twoFactorBusy.value) return
  const password = window.prompt('关闭两步验证需要验证登录密码，请输入登录密码：')
  if (!password) return
  twoFactorBusy.value = true
  twoFactorError.value = ''
  try {
    twoFactor.value = await securityApi.disableTwoFactor(password)
    toastSuccess('两步验证已关闭')
  } catch (err) {
    twoFactorError.value = errorMessage(err, '关闭两步验证失败')
  } finally {
    twoFactorBusy.value = false
  }
}

async function revokeSession(session: LoginSession): Promise<void> {
  if (session.current || revokingSessionId.value) return
  revokingSessionId.value = session.id
  try {
    await securityApi.revokeSession(session.id)
    toastSuccess('已退出该会话')
    await loadSessions()
  } catch (err) {
    sessionsError.value = errorMessage(err, '撤销会话失败')
  } finally {
    revokingSessionId.value = ''
  }
}

async function revokeOtherSessions(): Promise<void> {
  if (revokingOthers.value) return
  revokingOthers.value = true
  sessionsError.value = ''
  try {
    const result = await securityApi.revokeOtherSessions()
    toastSuccess(result.revoked ? `已退出 ${result.revoked} 个其他会话` : '没有其他需要退出的会话')
    await loadSessions()
  } catch (err) {
    sessionsError.value = errorMessage(err, '退出其他会话失败')
  } finally {
    revokingOthers.value = false
  }
}

function openSecurityDialog(mode: 'set' | 'change' | 'disable'): void {
  securityDialog.value = mode
  secLogin.value = ''
  secCurrent.value = ''
  secNew.value = ''
  secConfirm.value = ''
  secError.value = ''
}

function closeSecurityDialog(): void {
  if (secBusy.value) return
  securityDialog.value = ''
  secError.value = ''
}

async function submitSecurityDialog(): Promise<void> {
  if (!securityDialog.value || secBusy.value) return
  secError.value = ''
  if (!secLogin.value) {
    secError.value = '请输入登录密码'
    return
  }
  if (securityDialog.value !== 'disable') {
    if (secNew.value.length < (security.value?.min_length || 6)) {
      secError.value = `二级密码至少需要 ${security.value?.min_length || 6} 位`
      return
    }
    if (secNew.value !== secConfirm.value) {
      secError.value = '两次输入的二级密码不一致'
      return
    }
  }
  if (securityDialog.value !== 'set' && !secCurrent.value) {
    secError.value = '请输入当前二级密码'
    return
  }
  secBusy.value = true
  try {
    if (securityDialog.value === 'disable') {
      security.value = await securityApi.disableSecondaryPassword({
        login_password: secLogin.value,
        current_password: secCurrent.value,
      })
      toastSuccess('二级密码已关闭')
    } else {
      security.value = await securityApi.setSecondaryPassword({
        login_password: secLogin.value,
        new_password: secNew.value,
        ...(securityDialog.value === 'change' ? { current_password: secCurrent.value } : {}),
      })
      toastSuccess(securityDialog.value === 'set' ? '二级密码已设置' : '二级密码已修改')
    }
    securityDialog.value = ''
  } catch (err) {
    secError.value = errorMessage(err, '二级密码操作失败，请稍后重试')
  } finally {
    secBusy.value = false
  }
}

function openPasswordDialog(): void {
  pwdCurrent.value = ''
  pwdNew.value = ''
  pwdConfirm.value = ''
  pwdError.value = ''
  passwordDialogOpen.value = true
}

function closePasswordDialog(): void {
  if (pwdBusy.value) return
  passwordDialogOpen.value = false
  pwdError.value = ''
}

async function submitPasswordDialog(): Promise<void> {
  if (pwdBusy.value) return
  pwdError.value = ''
  if (!pwdCurrent.value) {
    pwdError.value = '请输入当前登录密码'
    return
  }
  if (pwdNew.value.length < auth.passwordMinLength) {
    pwdError.value = `登录密码至少需要 ${auth.passwordMinLength} 位`
    return
  }
  if (pwdNew.value !== pwdConfirm.value) {
    pwdError.value = '两次输入的新密码不一致'
    return
  }
  pwdBusy.value = true
  try {
    const result = await securityApi.changePassword(pwdCurrent.value, pwdNew.value)
    passwordDialogOpen.value = false
    toastSuccess(
      result.revoked_sessions
        ? `登录密码已修改，并已注销 ${result.revoked_sessions} 个其他会话`
        : '登录密码已修改',
    )
    void loadSessions()
  } catch (err) {
    pwdError.value = errorMessage(err, '修改登录密码失败，请稍后重试')
  } finally {
    pwdBusy.value = false
  }
}

async function saveProfile(): Promise<void> {
  if (saving.value) return
  const name = displayName.value.trim()
  if (Array.from(name).length > 64) {
    saveError.value = '显示名称不能超过 64 个字符'
    return
  }
  saving.value = true
  saveError.value = ''
  try {
    await auth.updateProfile(name)
    displayName.value = auth.user?.display_name || ''
    toastSuccess('个人资料已更新')
  } catch (err) {
    saveError.value = errorMessage(err, '保存失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function resetName(): void {
  displayName.value = auth.user?.display_name || ''
  saveError.value = ''
}

async function handleLogout(): Promise<void> {
  if (loggingOut.value) return
  loggingOut.value = true
  await auth.logout()
  portal.clear()
  loggingOut.value = false
  toastSuccess('已退出登录')
  await router.replace({ name: 'user-login' }).catch(() => {})
}

onMounted(() => {
  void portal.refresh()
  void loadProfile()
  void loadSecurity()
  void loadSessions()
  void loadTwoFactor()
  void loadPasskeys()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="PROFILE" title="个人资料">
      管理显示名称、账号信息与二级密码。登录邮箱、分组由站点管理员维护。
    </PageHead>

    <div v-if="profileError" class="up-alert up-alert--warning up-mb16" role="status">
      <UiIcon name="alert" :size="16" />
      <div class="up-alert__body">
        个人资料可能不是最新：{{ profileError }}
        <button type="button" class="up-linkbtn" :disabled="loading" @click="loadProfile">
          {{ loading ? '重试中…' : '重试' }}
        </button>
      </div>
    </div>

    <div class="up-profilegrid">
      <section class="up-card" aria-labelledby="up-profile-title">
        <div class="up-profileid">
          <span class="up-profileid__avatar" aria-hidden="true">{{ avatarText }}</span>
          <div class="up-profileid__text">
            <p class="up-kicker">ACCOUNT</p>
            <h2 id="up-profile-title" class="up-profileid__name">{{ savedName || '未设置显示名称' }}</h2>
            <p class="up-profileid__mail">{{ auth.user?.email || '—' }}</p>
          </div>
          <ToneBadge :tone="statusMeta.tone" :label="statusMeta.label" />
        </div>

        <form class="up-profileform" novalidate @submit.prevent="saveProfile">
          <div class="up-field">
            <label class="up-label" for="profile-name">显示名称</label>
            <input
              id="profile-name"
              v-model="displayName"
              class="up-input"
              type="text"
              maxlength="64"
              autocomplete="nickname"
              placeholder="用于页面问候与账单显示"
              :disabled="saving"
              @input="saveError = ''"
            />
            <p class="up-hint">显示名称可留空，最长 64 个字符。登录邮箱如需变更，请联系站点管理员。</p>
          </div>

          <div class="up-field">
            <span class="up-label">登录邮箱</span>
            <div class="up-readonly">
              <span class="up-readonly__value">{{ auth.user?.email || '—' }}</span>
              <ToneBadge
                :tone="emailVerified ? 'success' : auth.emailVerificationRequired ? 'warning' : 'muted'"
                :label="verificationText"
              />
            </div>
            <div v-if="!emailVerified" class="up-field">
              <p class="up-hint">邮箱还未验证。点击「发送验证码」，到登录邮箱查收 6 位验证码后即可完成验证。</p>
              <div class="up-profileform__actions">
                <button type="button" class="up-btn" :disabled="emailCodeBusy" @click="sendEmailVerifyCode">
                  {{ emailCodeBusy ? '发送中…' : '发送验证码' }}
                </button>
                <input
                  v-model="emailVerifyCode"
                  class="up-input"
                  type="text"
                  inputmode="numeric"
                  maxlength="6"
                  autocomplete="one-time-code"
                  aria-label="邮箱验证码"
                  placeholder="6 位邮箱验证码"
                  @input="emailVerifyError = ''"
                />
                <button type="button" class="up-btn up-btn--primary" :disabled="emailVerifyBusy" @click="verifyProfileEmail">
                  {{ emailVerifyBusy ? '验证中…' : '验证邮箱' }}
                </button>
              </div>
              <p v-if="emailVerifyMessage" class="up-hint" role="status">{{ emailVerifyMessage }}</p>
              <div v-if="emailVerifyError" class="up-alert up-alert--danger" role="alert">
                <UiIcon name="alert" :size="16" />
                <div class="up-alert__body">{{ emailVerifyError }}</div>
              </div>
            </div>
          </div>

          <div v-if="saveError" class="up-alert up-alert--danger" role="alert">
            <UiIcon name="alert" :size="16" />
            <div class="up-alert__body">{{ saveError }}</div>
          </div>

          <div class="up-profileform__actions">
            <button type="submit" class="up-btn up-btn--primary" :disabled="saving || !dirty">
              {{ saving ? '保存中…' : '保存修改' }}
            </button>
            <button type="button" class="up-btn" :disabled="saving || !dirty" @click="resetName">还原</button>
            <span v-if="!dirty" class="up-hint">当前没有未保存的修改</span>
          </div>
        </form>
      </section>

      <div class="up-stack">
        <section class="up-card" aria-labelledby="up-account-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">ACCOUNT DETAILS</p>
              <h2 id="up-account-title" class="up-card__title">账户信息</h2>
            </div>
          </div>
          <dl class="up-dl">
            <div>
              <dt>所属分组</dt>
              <dd>
                {{ groupText }}
                <span v-if="groupRate" class="up-subline up-subline--inline">· {{ groupRate }}</span>
              </dd>
            </div>
            <div>
              <dt>用户 ID</dt>
              <dd><span class="up-mono up-break">{{ auth.user?.id || '—' }}</span></dd>
            </div>
            <div>
              <dt>注册时间</dt>
              <dd>{{ formatDateTime(auth.user?.created_at) }}</dd>
            </div>
            <div>
              <dt>最近登录</dt>
              <dd>{{ formatDateTime(auth.user?.last_login_at) }}</dd>
            </div>
          </dl>
        </section>

        <section class="up-card" aria-labelledby="up-security-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">SECURITY</p>
              <h2 id="up-security-title" class="up-card__title">密码与安全</h2>
            </div>
            <ToneBadge
              :tone="security?.has_secondary_password ? 'success' : 'muted'"
              :label="security?.has_secondary_password ? '二级密码已开启' : '二级密码未开启'"
            />
          </div>
          <div class="up-infoblock">
            <span class="up-infoblock__icon" aria-hidden="true"><UiIcon name="shield" :size="18" /></span>
            <div>
              <p class="up-infoblock__title">二级密码</p>
              <p class="up-infoblock__text">
                二级密码用于敏感操作的安全验证：开启后，创建/删除 API 密钥、订阅套餐前需要再次输入二级密码；它独立于登录密码，连续输错 5 次将锁定 5 分钟。
              </p>
            </div>
          </div>
          <div class="up-profileactions">
            <button
              v-if="!security?.has_secondary_password"
              type="button"
              class="up-btn up-btn--sm up-btn--primary"
              @click="openSecurityDialog('set')"
            >
              设置二级密码
            </button>
            <template v-else>
              <button type="button" class="up-btn up-btn--sm" @click="openSecurityDialog('change')">修改二级密码</button>
              <button type="button" class="up-btn up-btn--sm up-btn--danger" @click="openSecurityDialog('disable')">关闭二级密码</button>
            </template>
            <button type="button" class="up-btn up-btn--sm" @click="openPasswordDialog">修改登录密码</button>
            <RouterLink to="/forgot" class="up-btn up-btn--sm">忘记密码</RouterLink>
            <button type="button" class="up-btn up-btn--sm up-btn--danger" :disabled="loggingOut" @click="handleLogout">
              <UiIcon name="logout" :size="13" />{{ loggingOut ? '正在退出…' : '退出登录' }}
            </button>
          </div>
        </section>

        <section class="up-card" aria-labelledby="up-2fa-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">TWO-FACTOR</p>
              <h2 id="up-2fa-title" class="up-card__title">两步验证</h2>
            </div>
            <ToneBadge
              :tone="twoFactor?.enabled ? 'success' : 'muted'"
              :label="twoFactor?.enabled ? '已开启' : '未开启'"
            />
          </div>
          <p class="up-infoblock__text">
            使用身份验证器 App（Google Authenticator、Microsoft Authenticator 等）生成 6 位动态验证码。开启后，登录时除邮箱密码外还需输入动态验证码。
          </p>
          <div class="up-profileactions">
            <button v-if="!twoFactor?.enabled" type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="twoFactorBusy" @click="beginTwoFactor">
              设置两步验证
            </button>
            <button v-else type="button" class="up-btn up-btn--sm up-btn--danger" :disabled="twoFactorBusy" @click="disableTwoFactor">
              {{ twoFactorBusy ? '处理中…' : '关闭两步验证' }}
            </button>
          </div>
          <p v-if="twoFactorError && !twoFactorSetup" class="up-alert up-alert--danger" role="alert">{{ twoFactorError }}</p>
        </section>

        <section class="up-card" aria-labelledby="up-passkeys-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">PASSKEYS</p>
              <h2 id="up-passkeys-title" class="up-card__title">通行密钥</h2>
            </div>
            <ToneBadge :tone="passkeys.length ? 'success' : 'muted'" :label="passkeys.length ? `${passkeys.length} 个` : '未添加'" />
          </div>
          <p class="up-infoblock__text">
            使用指纹、面容或设备 PIN 快速登录，无需输入密码。添加后登录页输入邮箱即可选择通行密钥。请至少保留一种其他登录方式。
          </p>
          <div class="up-passkeyadd">
            <input
              v-model="passkeyLabel"
              class="up-input"
              type="text"
              maxlength="120"
              autocomplete="off"
              placeholder="设备名称（可选，例如：我的笔记本）"
              :disabled="passkeyBusy"
              aria-label="通行密钥设备名称"
            />
            <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="passkeyBusy || passkeysLoading" @click="addPasskey">
              {{ passkeyBusy ? '正在添加…' : '添加通行密钥' }}
            </button>
          </div>
          <p v-if="passkeysError" class="up-alert up-alert--warning" role="status">{{ passkeysError }}</p>
          <div v-if="passkeysLoading && !passkeys.length" class="up-hint">正在加载通行密钥…</div>
          <div v-else-if="!passkeys.length" class="up-hint">还没有添加通行密钥。</div>
          <div v-for="item in passkeys" :key="item.id" class="up-sessionrow">
            <div class="min-w-0">
              <p class="up-sessionrow__title">{{ item.label || '通行密钥' }}</p>
              <p class="up-hint">
                添加 {{ formatDateTime(item.created_at) }}
                <template v-if="item.last_used_at"> · 最近使用 {{ formatDateTime(item.last_used_at) }}</template>
              </p>
            </div>
            <button type="button" class="up-btn up-btn--sm" :disabled="passkeyBusy" @click="removePasskey(item)">删除</button>
          </div>
        </section>

        <section class="up-card" aria-labelledby="up-sessions-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">SESSIONS</p>
              <h2 id="up-sessions-title" class="up-card__title">登录会话</h2>
            </div>
            <button type="button" class="up-btn up-btn--sm" :disabled="sessionsLoading || revokingOthers" @click="revokeOtherSessions">
              {{ revokingOthers ? '处理中…' : '退出其他会话' }}
            </button>
          </div>
          <p v-if="sessionsError" class="up-alert up-alert--warning" role="status">{{ sessionsError }}</p>
          <div v-if="sessionsLoading && !sessions.length" class="up-hint">正在加载登录会话…</div>
          <div v-else-if="!sessions.length" class="up-hint">暂无有效登录会话。</div>
          <div v-for="session in sessions" :key="session.id" class="up-sessionrow">
            <div>
              <p class="up-sessionrow__title">
                {{ session.current ? '当前设备' : '其他登录设备' }}
                <ToneBadge v-if="session.current" tone="success" label="当前" />
              </p>
              <p class="up-hint">
                最近活跃 {{ formatDateTime(session.last_seen_at) }} · 到期 {{ formatDateTime(session.expires_at) }}
              </p>
            </div>
            <button
              v-if="!session.current"
              type="button"
              class="up-btn up-btn--sm"
              :disabled="revokingSessionId === session.id"
              @click="revokeSession(session)"
            >
              {{ revokingSessionId === session.id ? '退出中…' : '退出' }}
            </button>
          </div>
        </section>

        <section class="up-card" aria-labelledby="up-notify-title">
          <div class="up-card__head">
            <div>
              <p class="up-kicker">NOTIFICATIONS</p>
              <h2 id="up-notify-title" class="up-card__title">通知偏好</h2>
            </div>
            <span class="up-card__meta">暂未开放自定义</span>
          </div>
          <p class="up-infoblock__text">
            当前版本暂未开放通知偏好的个性化设置。充值到账、订单确认与账号安全相关通知，将由站点服务端按管理员配置的邮件通道发送。
          </p>
          <ul class="up-plainlist">
            <li><UiIcon name="check" :size="14" />充值到账 / 订单确认通知</li>
            <li><UiIcon name="check" :size="14" />账号安全相关通知</li>
            <li><UiIcon name="check" :size="14" />余额不足、套餐到期、密钥异常提醒（后续开放）</li>
          </ul>
        </section>
      </div>
    </div>

    <AppDialog
      :open="securityDialog !== ''"
      :title="securityDialog === 'set' ? '设置二级密码' : securityDialog === 'change' ? '修改二级密码' : '关闭二级密码'"
      eyebrow="SECONDARY PASSWORD"
      width="440px"
      :closable="!secBusy"
      @close="closeSecurityDialog"
    >
      <form class="up-dialogform" @submit.prevent="submitSecurityDialog">
        <p class="up-dialogtext">
          {{ securityDialog === 'disable' ? '关闭后，创建/删除密钥与订阅套餐将不再需要二级密码验证。' : '二级密码用于敏感操作的安全验证，建议与登录密码不同。' }}
        </p>
        <div class="up-field">
          <label class="up-label" for="sec-login-password">登录密码</label>
          <input
            id="sec-login-password"
            v-model="secLogin"
            class="up-input"
            type="password"
            autocomplete="current-password"
            placeholder="请输入当前登录密码"
            :disabled="secBusy"
            data-autofocus
          />
        </div>
        <div v-if="securityDialog !== 'set'" class="up-field">
          <label class="up-label" for="sec-current-password">当前二级密码</label>
          <input
            id="sec-current-password"
            v-model="secCurrent"
            class="up-input"
            type="password"
            autocomplete="off"
            placeholder="请输入当前二级密码"
            :disabled="secBusy"
          />
        </div>
        <template v-if="securityDialog !== 'disable'">
          <div class="up-field">
            <label class="up-label" for="sec-new-password">新二级密码</label>
            <input
              id="sec-new-password"
              v-model="secNew"
              class="up-input"
              type="password"
              autocomplete="new-password"
              :placeholder="`至少 ${security?.min_length || 6} 位`"
              :disabled="secBusy"
            />
          </div>
          <div class="up-field">
            <label class="up-label" for="sec-confirm-password">确认新二级密码</label>
            <input
              id="sec-confirm-password"
              v-model="secConfirm"
              class="up-input"
              type="password"
              autocomplete="new-password"
              placeholder="再次输入新二级密码"
              :disabled="secBusy"
            />
          </div>
        </template>
        <div v-if="secError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ secError }}</div>
        </div>
        <div class="up-dialogform__actions">
          <button type="button" class="up-btn" :disabled="secBusy" @click="closeSecurityDialog">取消</button>
          <button
            type="submit"
            class="up-btn"
            :class="securityDialog === 'disable' ? 'up-btn--danger' : 'up-btn--primary'"
            :disabled="secBusy"
          >
            {{ secBusy ? '提交中…' : securityDialog === 'set' ? '设置二级密码' : securityDialog === 'change' ? '修改二级密码' : '关闭二级密码' }}
          </button>
        </div>
      </form>
    </AppDialog>

    <AppDialog
      :open="passwordDialogOpen"
      title="修改登录密码"
      eyebrow="LOGIN PASSWORD"
      width="440px"
      :closable="!pwdBusy"
      @close="closePasswordDialog"
    >
      <form class="up-dialogform" @submit.prevent="submitPasswordDialog">
        <p class="up-dialogtext">修改后，其他已登录会话会被注销，当前会话保留。</p>
        <div class="up-field">
          <label class="up-label" for="profile-current-login-password">当前登录密码</label>
          <input
            id="profile-current-login-password"
            v-model="pwdCurrent"
            class="up-input"
            type="password"
            autocomplete="current-password"
            placeholder="请输入当前登录密码"
            :disabled="pwdBusy"
            data-autofocus
          />
        </div>
        <div class="up-field">
          <label class="up-label" for="profile-new-login-password">新登录密码</label>
          <input
            id="profile-new-login-password"
            v-model="pwdNew"
            class="up-input"
            type="password"
            autocomplete="new-password"
            :placeholder="`至少 ${auth.passwordMinLength} 位`"
            :disabled="pwdBusy"
          />
        </div>
        <div class="up-field">
          <label class="up-label" for="profile-confirm-login-password">确认新登录密码</label>
          <input
            id="profile-confirm-login-password"
            v-model="pwdConfirm"
            class="up-input"
            type="password"
            autocomplete="new-password"
            placeholder="再次输入新登录密码"
            :disabled="pwdBusy"
          />
        </div>
        <div v-if="pwdError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ pwdError }}</div>
        </div>
        <div class="up-dialogform__actions">
          <button type="button" class="up-btn" :disabled="pwdBusy" @click="closePasswordDialog">取消</button>
          <button type="submit" class="up-btn up-btn--primary" :disabled="pwdBusy">
            {{ pwdBusy ? '提交中…' : '修改登录密码' }}
          </button>
        </div>
      </form>
    </AppDialog>

    <AppDialog
      :open="twoFactorSetup !== null"
      title="设置两步验证"
      eyebrow="TWO-FACTOR SETUP"
      width="480px"
      :closable="!twoFactorBusy"
      @close="closeTwoFactorSetup"
    >
      <template v-if="twoFactorSetup">
        <p class="up-dialogtext">
          在身份验证器 App 中选择「手动输入密钥」，添加以下密钥；然后输入 App 显示的 6 位动态验证码完成开启。
        </p>
        <p class="up-secret__label">身份验证器密钥</p>
        <div class="up-secret">
          <code class="up-secret__code">{{ twoFactorSetup.secret }}</code>
        </div>
        <p class="up-hint">请妥善保存该密钥；不要发给他人。若密钥丢失，需要先关闭再重新设置。</p>
        <div class="up-field">
          <label class="up-label" for="profile-2fa-code">6 位动态验证码</label>
          <input
            id="profile-2fa-code"
            v-model="twoFactorCode"
            class="up-input"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="6"
            placeholder="输入身份验证器中的 6 位数字"
            :disabled="twoFactorBusy"
            data-autofocus
          />
        </div>
        <div v-if="twoFactorError" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ twoFactorError }}</div>
        </div>
        <div class="up-dialogform__actions">
          <button type="button" class="up-btn" :disabled="twoFactorBusy" @click="closeTwoFactorSetup">取消</button>
          <button type="button" class="up-btn up-btn--primary" :disabled="twoFactorBusy" @click="enableTwoFactor">
            {{ twoFactorBusy ? '验证中…' : '验证并开启' }}
          </button>
        </div>
      </template>
    </AppDialog>
  </div>
</template>

<style scoped>
.up-passkeyadd {
  display: flex;
  align-items: stretch;
  gap: 8px;
}
.up-passkeyadd .up-input {
  min-width: 0;
  flex: 1;
}
.up-passkeyadd .up-btn {
  flex: 0 0 auto;
  white-space: nowrap;
}
.up-sessionrow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-top: 1px solid hsl(var(--border));
}
.up-sessionrow:first-of-type {
  border-top: 0;
}
.up-sessionrow__title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  font-size: 13px;
  font-weight: 500;
}
</style>
