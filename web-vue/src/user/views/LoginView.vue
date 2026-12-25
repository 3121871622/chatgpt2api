<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AuthShell from '../components/AuthShell.vue'
import CaptchaBox from '../components/CaptchaBox.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage } from '../api'
import { safeUserRedirect } from '../router'
import { useUserAuthStore } from '../stores/auth'
import { toastSuccess } from '../toast'

const auth = useUserAuthStore()
const route = useRoute()
const router = useRouter()

const email = ref(typeof route.query.email === 'string' ? route.query.email : '')
const password = ref('')
const showPassword = ref(false)
const submitting = ref(false)
const error = ref('')
const captchaRef = ref<InstanceType<typeof CaptchaBox> | null>(null)
const twoFactorChallenge = ref('')
const twoFactorCode = ref('')
const passkeyBusy = ref(false)
const captchaPending = ref(false)

const blocked = computed(() => auth.config !== null && auth.config.enabled === false)
const canSubmit = computed(() =>
  twoFactorChallenge.value
    ? /^\d{6}$/.test(twoFactorCode.value.trim()) && !submitting.value && !blocked.value
    : !!email.value.trim() && !!password.value && !submitting.value && !blocked.value,
)

onMounted(() => {
  void auth.loadConfig()
})

async function submit(): Promise<void> {
  if (submitting.value || blocked.value) return
  if (twoFactorChallenge.value) {
    if (!/^\d{6}$/.test(twoFactorCode.value.trim())) {
      error.value = '请输入 6 位动态验证码'
      return
    }
    error.value = ''
    submitting.value = true
    try {
      await auth.verifyLogin2fa(twoFactorChallenge.value, twoFactorCode.value.trim())
      toastSuccess('登录成功')
      await router.replace(safeUserRedirect(route.query.redirect))
    } catch (err) {
      error.value = errorMessage(err, '两步验证失败，请重新输入验证码')
    } finally {
      submitting.value = false
    }
    return
  }
  if (!email.value.trim() || !password.value) {
    error.value = '请输入邮箱和密码'
    return
  }
  if (captchaRef.value?.required && !captchaRef.value.valid) {
    if (auth.config?.captcha?.mode === 'bind') {
      // GeeTest v4 official "bind" flow: validate the form first, then call
      // showCaptcha(), and continue the same business action in onSuccess.
      error.value = ''
      captchaPending.value = true
      captchaRef.value.start()
    } else {
      error.value = '请先完成安全验证'
    }
    return
  }
  captchaPending.value = false
  error.value = ''
  submitting.value = true
  try {
    const result = await auth.login(email.value.trim(), password.value, captchaRef.value?.payload)
    if (result.requires_2fa && result.challenge_token) {
      twoFactorChallenge.value = result.challenge_token
      twoFactorCode.value = ''
      error.value = ''
      return
    }
    toastSuccess('登录成功')
    await router.replace(safeUserRedirect(route.query.redirect))
  } catch (err) {
    captchaPending.value = false
    error.value = errorMessage(err, '登录失败，请检查邮箱和密码')
    captchaRef.value?.reset()
  } finally {
    submitting.value = false
  }
}

function onCaptchaSolved(): void {
  if (!captchaPending.value) return
  captchaPending.value = false
  void submit()
}

function resetTwoFactor(): void {
  twoFactorChallenge.value = ''
  twoFactorCode.value = ''
  error.value = ''
}

async function loginByPasskey(): Promise<void> {
  if (passkeyBusy.value || submitting.value) return
  const mail = email.value.trim()
  if (!mail) {
    error.value = '请先输入登录邮箱，再使用通行密钥登录'
    return
  }
  error.value = ''
  passkeyBusy.value = true
  try {
    await auth.loginWithPasskey(mail)
    toastSuccess('登录成功')
    await router.replace(safeUserRedirect(route.query.redirect))
  } catch (err) {
    error.value = errorMessage(err, '通行密钥登录失败，请确认浏览器支持并已添加通行密钥')
  } finally {
    passkeyBusy.value = false
  }
}
</script>

<template>
  <AuthShell>
    <div class="up-auth__head">
      <p class="up-eyebrow">SIGN IN</p>
      <h1 class="up-auth__title">登录用户中心</h1>
      <p class="up-auth__sub">使用邮箱和密码登录，管理余额、套餐与 API 密钥。</p>
    </div>

    <div v-if="auth.configError" class="up-alert up-alert--warning up-mt16" role="status">
      <UiIcon name="alert" :size="16" />
      <div class="up-alert__body">
        <span>无法读取站点登录配置：{{ auth.configError }}</span>
        <button class="up-linkbtn" type="button" :disabled="auth.configLoading" @click="auth.loadConfig(true)">
          {{ auth.configLoading ? '重试中…' : '重试' }}
        </button>
      </div>
    </div>
    <div v-if="blocked" class="up-alert up-alert--warning up-mt16" role="status">
      <UiIcon name="info" :size="16" />
      <div class="up-alert__body">用户端当前未开放，请联系站点管理员。</div>
    </div>

    <form class="up-auth__form" novalidate @submit.prevent="submit">
      <template v-if="twoFactorChallenge">
        <div class="up-alert up-alert--info" role="status">
          <UiIcon name="shield" :size="16" />
          <div class="up-alert__body">密码验证已通过，请输入身份验证器中的 6 位动态验证码。</div>
        </div>
        <div class="up-field">
          <label class="up-label" for="login-2fa-code">动态验证码</label>
          <input
            id="login-2fa-code"
            v-model="twoFactorCode"
            class="up-input"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="6"
            placeholder="6 位动态验证码"
            :disabled="submitting"
            data-autofocus
            required
          />
        </div>
        <button type="button" class="up-linkbtn" style="align-self: flex-start" :disabled="submitting" @click="resetTwoFactor">
          返回密码登录
        </button>
      </template>
      <template v-else>
      <div class="up-field">
        <label class="up-label" for="login-email">邮箱</label>
        <input
          id="login-email"
          v-model="email"
          class="up-input"
          type="email"
          inputmode="email"
          autocomplete="username"
          placeholder="you@example.com"
          :disabled="submitting"
          required
        />
      </div>
      <div class="up-field">
        <div class="up-field__between">
          <label class="up-label" for="login-password">密码</label>
          <RouterLink class="up-link up-link--small" to="/forgot">忘记密码？</RouterLink>
        </div>
        <div class="up-inputwrap">
          <input
            id="login-password"
            v-model="password"
            class="up-input up-input--padright"
            :type="showPassword ? 'text' : 'password'"
            autocomplete="current-password"
            placeholder="请输入登录密码"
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
      </div>

      <CaptchaBox ref="captchaRef" :config="auth.config?.captcha" scene="login" hide-trigger @solved="onCaptchaSolved" />
      </template>

      <div v-if="error" class="up-alert up-alert--danger" role="alert">
        <UiIcon name="alert" :size="16" />
        <div class="up-alert__body">{{ error }}</div>
      </div>

      <button type="submit" class="up-btn up-btn--primary up-btn--lg up-btn--block" :disabled="!canSubmit">
        {{ submitting ? '正在验证…' : (twoFactorChallenge ? '验证并登录' : '登录') }}
      </button>
      <template v-if="!twoFactorChallenge">
        <div class="up-auth__divider" aria-hidden="true"><span>或</span></div>
        <button
          type="button"
          class="up-btn up-btn--lg up-btn--block"
          :disabled="passkeyBusy || submitting || !email.trim()"
          @click="loginByPasskey"
        >
          <UiIcon name="key" :size="16" />
          {{ passkeyBusy ? '正在验证通行密钥…' : '使用通行密钥登录' }}
        </button>
        <p class="up-hint up-auth__passkeyhint">通行密钥需先在登录后的「个人资料 → 通行密钥」中添加；需在支持 WebAuthn 的浏览器中使用。</p>
      </template>
    </form>

    <div class="up-auth__links">
      <span v-if="auth.registrationEnabled">
        还没有账号？<RouterLink class="up-link" to="/register">创建账号</RouterLink>
      </span>
      <span v-else-if="auth.config" class="up-auth__hint">注册暂未开放，如需账号请联系站点管理员。</span>
      <span v-else class="up-auth__hint">{{ auth.configLoading ? '正在读取注册状态…' : '注册状态暂时不可用。' }}</span>
    </div>
  </AuthShell>
</template>

<style scoped>
.up-auth__divider {
  display: flex;
  align-items: center;
  gap: 10px;
  color: hsl(var(--muted-foreground));
  font-size: 11px;
}
.up-auth__divider::before,
.up-auth__divider::after {
  height: 1px;
  flex: 1;
  content: '';
  background: hsl(var(--border));
}
.up-auth__passkeyhint {
  margin-top: -4px;
  text-align: center;
}
</style>
