<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AuthShell from '../components/AuthShell.vue'
import CaptchaBox from '../components/CaptchaBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { authApi, errorMessage } from '../api'
import { useUserAuthStore } from '../stores/auth'
import { toastSuccess } from '../toast'

const auth = useUserAuthStore()
const route = useRoute()
const router = useRouter()

const email = ref('')
const displayName = ref('')
const password = ref('')
const confirmPassword = ref('')
const showPassword = ref(false)
const submitting = ref(false)
const error = ref('')
const pendingMessage = ref('')
const emailCode = ref('')
const sendingCode = ref(false)
const codeCooldown = ref(0)
const inviteParam = route.query.ref ?? route.query.invite
const inviteCode = ref(typeof inviteParam === 'string' ? inviteParam : '')
let codeTimer: ReturnType<typeof setInterval> | null = null
const captchaRef = ref<InstanceType<typeof CaptchaBox> | null>(null)
const captchaPendingAction = ref<'' | 'register' | 'email'>('')

const minLength = computed(() => auth.passwordMinLength)
const unavailable = computed(() => auth.config !== null && !auth.registrationEnabled)
const emailVerificationRequired = computed(() => auth.emailVerificationRequired)
const inviteEnabled = computed(() => auth.inviteEnabled === true)
const inviteeRewardCents = computed(() => Math.max(0, Number(auth.config?.invite_reward_invitee_cents || 0)))
const emailLooksValid = computed(() => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()))
const canSubmit = computed(
  () => !!email.value.trim() && !!password.value && !!confirmPassword.value && !submitting.value && !unavailable.value,
)

onMounted(() => {
  void auth.loadConfig()
})
onUnmounted(() => {
  if (codeTimer) clearInterval(codeTimer)
})

function startCodeCooldown(seconds: number): void {
  codeCooldown.value = Math.max(0, Math.floor(seconds))
  if (codeTimer) clearInterval(codeTimer)
  if (codeCooldown.value <= 0) return
  codeTimer = setInterval(() => {
    codeCooldown.value = Math.max(0, codeCooldown.value - 1)
    if (codeCooldown.value <= 0 && codeTimer) {
      clearInterval(codeTimer)
      codeTimer = null
    }
  }, 1000)
}

async function sendEmailCode(): Promise<void> {
  if (sendingCode.value || codeCooldown.value > 0) return
  error.value = ''
  if (!emailLooksValid.value) {
    error.value = '请先输入有效的邮箱地址'
    return
  }
  if (captchaRef.value?.required && !captchaRef.value.valid) {
    startCaptchaFor('email')
    return
  }
  captchaPendingAction.value = ''
  sendingCode.value = true
  try {
    const result = await authApi.sendEmailCode(email.value.trim(), captchaRef.value?.payload)
    startCodeCooldown(result.retry_after || 60)
    captchaRef.value?.reset()
    toastSuccess('邮箱验证码已发送，请查收邮件')
  } catch (err) {
    captchaPendingAction.value = ''
    error.value = errorMessage(err, '邮箱验证码发送失败，请稍后重试')
    captchaRef.value?.reset()
  } finally {
    sendingCode.value = false
  }
}

function validate(): string {
  const mail = email.value.trim()
  if (!mail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(mail)) return '请输入有效的邮箱地址'
  if (password.value.length < minLength.value) return `密码至少需要 ${minLength.value} 位字符`
  if (password.value !== confirmPassword.value) return '两次输入的密码不一致'
  if (displayName.value.trim().length > 64) return '显示名称不能超过 64 个字符'
  if (inviteCode.value.trim().length > 64) return '邀请码格式不正确'
  if (emailVerificationRequired.value && !emailCode.value.trim()) return '请输入邮箱验证码'
  return ''
}

async function submit(): Promise<void> {
  if (submitting.value) return
  error.value = validate()
  if (error.value) return
  if (captchaRef.value?.required && !captchaRef.value.valid) {
    startCaptchaFor('register')
    return
  }
  captchaPendingAction.value = ''
  submitting.value = true
  try {
    const payload: { email: string; password: string; display_name?: string; email_code?: string; invite_code?: string; captcha?: Record<string, string> } = {
      email: email.value.trim(),
      password: password.value,
    }
    if (displayName.value.trim()) payload.display_name = displayName.value.trim()
    if (inviteEnabled.value && inviteCode.value.trim()) payload.invite_code = inviteCode.value.trim()
    if (emailVerificationRequired.value && emailCode.value.trim()) payload.email_code = emailCode.value.trim()
    if (captchaRef.value?.payload) payload.captcha = captchaRef.value.payload
    const result = await auth.register(payload)
    if (result.pending) {
      pendingMessage.value =
        result.message || '注册成功，请查收邮箱并按提示完成验证后再登录。'
      return
    }
    toastSuccess('注册成功，已为你登录')
    await router.replace('/overview')
  } catch (err) {
    captchaPendingAction.value = ''
    error.value = errorMessage(err, '注册失败，请稍后重试')
    captchaRef.value?.reset()
  } finally {
    submitting.value = false
  }
}

function startCaptchaFor(action: 'register' | 'email'): void {
  if (auth.config?.captcha?.mode === 'bind') {
    // GeeTest v4 official bind flow: showCaptcha() from the business button,
    // then continue that same action from onSuccess -> solved.
    error.value = ''
    captchaPendingAction.value = action
    captchaRef.value?.start()
  } else {
    error.value = '请先完成安全验证'
  }
}

function onCaptchaSolved(): void {
  const action = captchaPendingAction.value
  captchaPendingAction.value = ''
  if (action === 'email') void sendEmailCode()
  else if (action === 'register') void submit()
}
</script>

<template>
  <AuthShell>
    <div class="up-auth__head">
      <p class="up-eyebrow">CREATE ACCOUNT</p>
      <h1 class="up-auth__title">创建用户账号</h1>
      <p class="up-auth__sub">注册后即可管理钱包、套餐、密钥与调用账单。</p>
    </div>

    <div v-if="pendingMessage" class="up-auth__done" role="status">
      <span class="up-done__icon"><UiIcon name="mail" :size="22" /></span>
      <p class="up-done__title">请验证你的邮箱</p>
      <p class="up-done__msg">{{ pendingMessage }}</p>
      <RouterLink class="up-btn up-btn--primary up-btn--block" :to="{ name: 'user-login', query: { email } }">
        返回登录
      </RouterLink>
      <p class="up-auth__hint">完成验证前暂时无法登录；如未收到邮件，请联系站点管理员。</p>
    </div>

    <template v-else>
      <div v-if="!auth.config && auth.configLoading" class="up-auth__waiting" role="status">
        <span class="up-spinner" aria-hidden="true"></span>
        正在读取注册信息…
      </div>
      <div v-else-if="!auth.config" class="up-alert up-alert--warning up-mt16" role="status">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">
          <span>无法读取站点配置：{{ auth.configError || '请稍后重试' }}</span>
          <button class="up-linkbtn" type="button" :disabled="auth.configLoading" @click="auth.loadConfig(true)">
            {{ auth.configLoading ? '重试中…' : '重试' }}
          </button>
        </div>
      </div>
      <div v-else-if="unavailable" class="up-auth__done" role="status">
        <span class="up-done__icon"><UiIcon name="lock" :size="22" /></span>
        <p class="up-done__title">注册暂未开放</p>
        <p class="up-done__msg">当前站点未开放自助注册，请联系站点管理员开通账号。</p>
        <RouterLink class="up-btn up-btn--primary up-btn--block" :to="{ name: 'user-login' }">返回登录</RouterLink>
      </div>

      <form v-else class="up-auth__form" novalidate @submit.prevent="submit">
        <div class="up-field">
          <label class="up-label" for="register-email">邮箱</label>
          <input
            id="register-email"
            v-model="email"
            class="up-input"
            type="email"
            inputmode="email"
            autocomplete="email"
            placeholder="you@example.com"
            :disabled="submitting"
            required
          />
        </div>
        <div v-if="emailVerificationRequired" class="up-field">
          <label class="up-label" for="register-email-code">邮箱验证码</label>
          <div class="up-emailcode-row">
            <input
              id="register-email-code"
              v-model="emailCode"
              class="up-input"
              type="text"
              inputmode="numeric"
              autocomplete="one-time-code"
              maxlength="6"
              placeholder="6 位邮箱验证码"
              :disabled="submitting"
              required
            />
            <button
              type="button"
              class="up-btn"
              :disabled="sendingCode || codeCooldown > 0 || submitting || !emailLooksValid"
              @click="sendEmailCode"
            >
              {{ sendingCode ? '发送中…' : (codeCooldown > 0 ? `${codeCooldown}s 后重发` : '获取验证码') }}
            </button>
          </div>
          <p class="up-hint">验证码 10 分钟内有效；若开启行为验证，发送验证码后需重新完成一次安全验证。</p>
        </div>
        <div class="up-field">
          <label class="up-label" for="register-name">显示名称 <span class="up-label__opt">（选填）</span></label>
          <input
            id="register-name"
            v-model="displayName"
            class="up-input"
            type="text"
            autocomplete="nickname"
            maxlength="64"
            placeholder="用于页面问候与账单显示"
            :disabled="submitting"
          />
        </div>
        <div v-if="inviteEnabled" class="up-field">
          <label class="up-label" for="register-invite">邀请码 <span class="up-label__opt">（选填）</span></label>
          <input
            id="register-invite"
            v-model="inviteCode"
            class="up-input up-mono"
            type="text"
            autocomplete="off"
            maxlength="64"
            placeholder="填写好友的邀请码"
            :disabled="submitting"
          />
          <p class="up-hint">
            <template v-if="inviteeRewardCents > 0">使用邀请码注册成功可获得 ¥{{ (inviteeRewardCents / 100).toFixed(2) }} 余额奖励；</template>
            填写有效邀请码后，被邀请人注册成功即自动发放（同一账号只能获得一次）。
          </p>
        </div>
        <div class="up-field">
          <label class="up-label" for="register-password">密码</label>
          <div class="up-inputwrap">
            <input
              id="register-password"
              v-model="password"
              class="up-input up-input--padright"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="new-password"
              :placeholder="`至少 ${minLength} 位字符`"
              :disabled="submitting"
              required
            />
            <button
              type="button"
              class="up-inputbtn"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              :aria-pressed="showPassword"
              @click="showPassword = !showPassword"
            >
              <UiIcon :name="showPassword ? 'eye-off' : 'eye'" :size="17" />
            </button>
          </div>
          <p class="up-hint">密码至少 {{ minLength }} 位字符，建议使用不易猜测的组合。</p>
        </div>
        <div class="up-field">
          <label class="up-label" for="register-confirm">确认密码</label>
          <input
            id="register-confirm"
            v-model="confirmPassword"
            class="up-input"
            :type="showPassword ? 'text' : 'password'"
            autocomplete="new-password"
            placeholder="再次输入密码"
            :disabled="submitting"
            required
          />
        </div>

        <div v-if="error" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ error }}</div>
        </div>

        <CaptchaBox ref="captchaRef" :config="auth.config?.captcha" scene="register" hide-trigger @solved="onCaptchaSolved" />

        <button type="submit" class="up-btn up-btn--primary up-btn--lg up-btn--block" :disabled="!canSubmit">
          {{ submitting ? '正在创建账号…' : '创建账号' }}
        </button>
      </form>
    </template>

    <div v-if="!pendingMessage" class="up-auth__links">
      <span>已有账号？<RouterLink class="up-link" to="/login">返回登录</RouterLink></span>
    </div>
  </AuthShell>
</template>

<style scoped>
.up-emailcode-row {
  display: flex;
  gap: 8px;
  align-items: stretch;
}
.up-emailcode-row .up-input {
  min-width: 0;
  flex: 1;
}
.up-emailcode-row .up-btn {
  flex: 0 0 auto;
  white-space: nowrap;
}
</style>
