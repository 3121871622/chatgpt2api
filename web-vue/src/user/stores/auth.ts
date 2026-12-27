import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi, errorMessage, isUnauthorizedError, profileApi, setCsrfToken } from '../api'
import { resetCreativeCatalog } from '../composables/useCreativeCatalog'
import { purgeCreativeStorageForUser } from '../creativeStorage'
import type { AuthConfig, AuthSessionPayload, CaptchaPayload, PortalUser } from '../types'
import { getPasskeyAssertion } from '../webauthn'

export interface RegisterPayload {
  email: string
  password: string
  display_name?: string
  email_code?: string
  invite_code?: string
  captcha?: CaptchaPayload
}

/**
 * Portal session store. Completely independent from the admin auth store:
 * it never touches localStorage tokens, admin /auth endpoints or the admin
 * API client. The session itself lives in an HttpOnly cookie.
 */
export const useUserAuthStore = defineStore('userAuth', () => {
  const user = ref<PortalUser | null>(null)
  const csrfToken = ref('')
  const config = ref<AuthConfig | null>(null)
  const configLoading = ref(false)
  const configError = ref('')
  const checked = ref(false)
  const checking = ref(false)

  let checkPromise: Promise<boolean> | null = null
  let configPromise: Promise<AuthConfig | null> | null = null

  const isLoggedIn = computed(() => user.value !== null)
  const siteTitle = computed(() => (config.value?.site_title || '倾梦GPT').trim() || '倾梦GPT')
  const userLabel = computed(() => user.value?.display_name?.trim() || user.value?.email || '')
  const registrationEnabled = computed(() => config.value?.registration_enabled === true)
  const passwordMinLength = computed(() => {
    const value = Number(config.value?.password_min_length)
    return Number.isFinite(value) && value >= 6 ? value : 8
  })
  const emailVerificationRequired = computed(
    () => !!(config.value?.email_verification_required ?? config.value?.require_email_verification),
  )
  const portalEnabled = computed(() => config.value?.enabled !== false)
  const inviteEnabled = computed(() => config.value?.invite_enabled === true)

  function applyUser(next: PortalUser | null | undefined): void {
    user.value = next ? { ...next } : null
  }

  function setCsrf(token: string | null | undefined): void {
    csrfToken.value = (token || '').trim()
    setCsrfToken(csrfToken.value)
  }

  function applySession(payload: AuthSessionPayload | null | undefined): void {
    if (payload?.user) applyUser(payload.user)
    setCsrf(payload?.csrf_token)
  }

  function clearSession(): void {
    // Creative caches are scoped per user; drop the signing-out user's copy so
    // an explicit logout leaves no previous-account data behind.
    if (user.value?.id) purgeCreativeStorageForUser(user.value.id)
    // Logout / 401: drop cached rows but do not kick off another catalog
    // request while the session is being cleared (it would 401-loop).
    resetCreativeCatalog({ reload: false })
    user.value = null
    setCsrf('')
    checked.value = true
  }

  async function loadConfig(force = false): Promise<AuthConfig | null> {
    if (config.value && !force) return config.value
    if (configPromise && !force) return configPromise
    configLoading.value = true
    configError.value = ''
    configPromise = authApi
      .config()
      .then((result) => {
        config.value = result
        return result
      })
      .catch((error: unknown) => {
        configError.value = errorMessage(error, '无法读取站点配置')
        return null
      })
      .finally(() => {
        configLoading.value = false
        configPromise = null
      })
    return configPromise
  }

  /** Ask the server whether the cookie session is still valid. */
  async function check(force = false): Promise<boolean> {
    if (checked.value && !force) return user.value !== null
    if (checkPromise) return checkPromise
    checking.value = true
    checkPromise = authApi
      .status()
      .then((result) => {
        const authenticated = result.authenticated === true || !!result.user
        applyUser(authenticated ? (result.user ?? null) : null)
        setCsrf(authenticated ? result.csrf_token : '')
        checked.value = true
        return authenticated && user.value !== null
      })
      .catch((error: unknown) => {
        if (isUnauthorizedError(error)) {
          clearSession()
          return false
        }
        throw error
      })
      .finally(() => {
        checking.value = false
        checkPromise = null
      })
    return checkPromise
  }

  async function login(email: string, password: string, captcha?: CaptchaPayload): Promise<AuthSessionPayload> {
    const result = await authApi.login(email, password, captcha)
    if (result.requires_2fa && result.challenge_token) {
      return result
    }
    applySession(result)
    checked.value = true
    if (!user.value) throw new Error('登录响应缺少用户信息，请刷新后重试')
    return result
  }

  async function verifyLogin2fa(challengeToken: string, code: string): Promise<AuthSessionPayload> {
    const result = await authApi.verifyLogin2fa(challengeToken, code)
    applySession(result)
    checked.value = true
    if (!user.value) throw new Error('登录响应缺少用户信息，请刷新后重试')
    return result
  }

  async function loginWithPasskey(email: string): Promise<AuthSessionPayload> {
    const options = await authApi.passkeyOptions(email)
    const credential = await getPasskeyAssertion(options)
    const result = await authApi.passkeyVerify(
      options.challenge_token,
      credential as unknown as Record<string, unknown>,
    )
    applySession(result)
    checked.value = true
    if (!user.value) throw new Error('登录响应缺少用户信息，请刷新后重试')
    return result
  }

  async function register(payload: RegisterPayload): Promise<AuthSessionPayload> {
    const result = await authApi.register(payload)
    if (result.pending) {
      // Email verification is required: no session cookie was issued.
      user.value = null
      setCsrf('')
      checked.value = false
      return result
    }
    applySession(result)
    checked.value = true
    return result
  }

  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } catch {
      /* The local session is cleared even if the server could not be reached. */
    } finally {
      clearSession()
    }
  }

  function userFromResponse(result: PortalUser | { user?: PortalUser } | null | undefined): PortalUser | null {
    if (!result) return null
    const wrapped = (result as { user?: PortalUser }).user
    const candidate: PortalUser | undefined = wrapped ?? (result as PortalUser)
    if (candidate && typeof candidate.email === 'string') return candidate
    return null
  }

  async function refreshProfile(): Promise<PortalUser | null> {
    try {
      const result = await profileApi.get()
      const next = userFromResponse(result)
      if (next) applyUser(next)
      return user.value
    } catch (error) {
      if (isUnauthorizedError(error)) clearSession()
      throw error
    }
  }

  async function updateProfile(displayName: string): Promise<PortalUser | null> {
    const result = await profileApi.update({ display_name: displayName })
    const next = userFromResponse(result)
    if (next) applyUser(next)
    else await refreshProfile()
    return user.value
  }

  return {
    user,
    csrfToken,
    config,
    configLoading,
    configError,
    checked,
    checking,
    isLoggedIn,
    siteTitle,
    userLabel,
    registrationEnabled,
    passwordMinLength,
    emailVerificationRequired,
    portalEnabled,
    inviteEnabled,
    applyUser,
    setCsrf,
    applySession,
    clearSession,
    loadConfig,
    check,
    login,
    register,
    logout,
    verifyLogin2fa,
    loginWithPasskey,
    refreshProfile,
    updateProfile,
  }
})
