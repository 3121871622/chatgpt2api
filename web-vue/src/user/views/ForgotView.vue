<script setup lang="ts">
import { computed, ref } from 'vue'
import AuthShell from '../components/AuthShell.vue'
import UiIcon from '../components/UiIcon.vue'
import { authApi, errorMessage } from '../api'
import { useUserAuthStore } from '../stores/auth'

const auth = useUserAuthStore()
const email = ref('')
const code = ref('')
const password = ref('')
const confirmPassword = ref('')
const step = ref<'email' | 'reset' | 'done'>('email')
const busy = ref(false)
const error = ref('')
const message = ref('')

const validEmail = computed(() => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()))

function validateEmail(): boolean {
  if (!validEmail.value) {
    error.value = '请输入有效的邮箱地址'
    return false
  }
  return true
}

async function sendCode(): Promise<void> {
  if (busy.value || !validateEmail()) return
  error.value = ''
  busy.value = true
  try {
    const result = await authApi.requestPasswordReset(email.value.trim())
    message.value = result?.message || '如果该邮箱已注册，重置密码验证码已发送，请查收邮件。'
    step.value = 'reset'
  } catch (err) {
    error.value = errorMessage(err, '发送失败，请稍后重试')
  } finally {
    busy.value = false
  }
}

async function confirmReset(): Promise<void> {
  if (busy.value) return
  error.value = ''
  if (!code.value.trim()) {
    error.value = '请输入邮箱验证码'
    return
  }
  if (password.value.length < auth.passwordMinLength) {
    error.value = `密码至少需要 ${auth.passwordMinLength} 位`
    return
  }
  if (password.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  busy.value = true
  try {
    const result = await authApi.confirmPasswordReset(email.value.trim(), code.value.trim(), password.value)
    message.value = result?.message || '密码已重置，请使用新密码登录。'
    code.value = ''
    password.value = ''
    confirmPassword.value = ''
    step.value = 'done'
  } catch (err) {
    error.value = errorMessage(err, '重置失败，请检查验证码或稍后重试')
  } finally {
    busy.value = false
  }
}

function changeEmail(): void {
  step.value = 'email'
  code.value = ''
  password.value = ''
  confirmPassword.value = ''
  error.value = ''
  message.value = ''
}
</script>

<template>
  <AuthShell>
    <div class="up-auth__head">
      <p class="up-eyebrow">ACCOUNT RECOVERY</p>
      <h1 class="up-auth__title">找回密码</h1>
      <p class="up-auth__sub">通过注册邮箱验证码重置登录密码。</p>
    </div>

    <div v-if="step === 'done'" class="up-auth__done" role="status">
      <span class="up-done__icon"><UiIcon name="check" :size="22" /></span>
      <p class="up-done__title">密码已重置</p>
      <p class="up-done__msg">{{ message }}</p>
      <RouterLink class="up-btn up-btn--primary up-btn--block" :to="{ name: 'user-login' }">去登录</RouterLink>
    </div>

    <template v-else>
      <div v-if="step === 'reset'" class="up-alert up-alert--info up-mt16" role="status">
        <UiIcon name="mail" :size="16" />
        <div class="up-alert__body">
          {{ message }}
          <button type="button" class="up-linkbtn" :disabled="busy" @click="sendCode">重新发送验证码</button>
          <button type="button" class="up-linkbtn" :disabled="busy" @click="changeEmail">换个邮箱</button>
        </div>
      </div>

      <form v-if="step === 'email'" class="up-auth__form" novalidate @submit.prevent="sendCode">
        <div class="up-field">
          <label class="up-label" for="forgot-email">注册邮箱</label>
          <input
            id="forgot-email"
            v-model="email"
            class="up-input"
            type="email"
            inputmode="email"
            autocomplete="email"
            placeholder="you@example.com"
            :disabled="busy"
            required
          />
        </div>

        <div v-if="error" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ error }}</div>
        </div>

        <button type="submit" class="up-btn up-btn--primary up-btn--lg up-btn--block" :disabled="busy || !validEmail">
          {{ busy ? '正在发送…' : '发送验证码' }}
        </button>
      </form>

      <form v-else class="up-auth__form" novalidate @submit.prevent="confirmReset">
        <p class="up-auth__sub">验证码已发送至 <strong>{{ email.trim() }}</strong>，10 分钟内有效。</p>
        <div class="up-field">
          <label class="up-label" for="forgot-code">邮箱验证码</label>
          <input
            id="forgot-code"
            v-model="code"
            class="up-input"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="6"
            placeholder="输入 6 位验证码"
            :disabled="busy"
            data-autofocus
          />
        </div>
        <div class="up-field">
          <label class="up-label" for="forgot-password">新登录密码</label>
          <input
            id="forgot-password"
            v-model="password"
            class="up-input"
            type="password"
            autocomplete="new-password"
            :placeholder="`至少 ${auth.passwordMinLength} 位`"
            :disabled="busy"
          />
        </div>
        <div class="up-field">
          <label class="up-label" for="forgot-confirm-password">确认新密码</label>
          <input
            id="forgot-confirm-password"
            v-model="confirmPassword"
            class="up-input"
            type="password"
            autocomplete="new-password"
            placeholder="再次输入新密码"
            :disabled="busy"
          />
        </div>

        <div v-if="error" class="up-alert up-alert--danger" role="alert">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">{{ error }}</div>
        </div>

        <button type="submit" class="up-btn up-btn--primary up-btn--lg up-btn--block" :disabled="busy">
          {{ busy ? '正在重置…' : '重置密码' }}
        </button>
      </form>
    </template>

    <div class="up-auth__links">
      <span>想起密码了？<RouterLink class="up-link" to="/login">返回登录</RouterLink></span>
    </div>
  </AuthShell>
</template>
