<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { authApi } from '../api'
import type { CaptchaConfig, CaptchaPayload } from '../types'

const props = defineProps<{
  config?: CaptchaConfig | null
  scene: 'register' | 'login' | 'email_code'
  hideTrigger?: boolean
}>()

const emit = defineEmits<{
  (e: 'solved', payload: CaptchaPayload): void
  (e: 'reset'): void
}>()

const host = ref<HTMLElement | null>(null)
const payload = ref<CaptchaPayload | null>(null)
const busy = ref(false)
const ready = ref(false)
const error = ref('')
let captchaObj: any = null
let turnstileWidgetId: string | number | null = null

const provider = computed(() => String(props.config?.provider || ''))
const sceneEnabled = computed(() => {
  if (!props.config?.enabled) return false
  if (props.scene === 'register') return props.config.protect_register !== false
  if (props.scene === 'login') return props.config.protect_login !== false
  return props.config.protect_email_code !== false
})
const required = computed(() => sceneEnabled.value && ['geetest4', 'geetest3', 'turnstile'].includes(provider.value))
const product = computed(() => {
  const mode = String(props.config?.mode || 'float')
  return ['float', 'popup', 'bind'].includes(mode) ? mode : 'float'
})
const showTrigger = computed(() => required.value && provider.value !== 'turnstile' && product.value === 'bind')
const valid = computed(() => !required.value || payload.value !== null)
const providerLabel = computed(() => {
  if (provider.value === 'geetest4') return '极验4 行为验证'
  if (provider.value === 'geetest3') return '极验3 行为验证'
  if (provider.value === 'turnstile') return 'Cloudflare Turnstile'
  return '安全验证'
})

const scriptPromises = new Map<string, Promise<void>>()
function loadScript(src: string): Promise<void> {
  const existing = scriptPromises.get(src)
  if (existing) return existing
  const promise = new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = src
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => reject(new Error('验证脚本加载失败'))
    document.head.appendChild(script)
  })
  scriptPromises.set(src, promise)
  return promise
}

function settle(next: CaptchaPayload | null) {
  payload.value = next
  if (next) {
    error.value = ''
    emit('solved', next)
  }
}

function start() {
  if (!required.value) return
  if (provider.value === 'turnstile') return
  if (!captchaObj) {
    error.value = '验证组件尚未就绪，请稍后重试'
    return
  }
  try {
    error.value = ''
    captchaObj.showCaptcha()
  } catch {
    error.value = '验证组件无法打开，请刷新页面后重试'
  }
}

function reset() {
  payload.value = null
  error.value = ''
  try {
    if (provider.value === 'turnstile' && turnstileWidgetId !== null) {
      ;(window as any).turnstile?.reset?.(turnstileWidgetId)
    } else if (captchaObj && typeof captchaObj.reset === 'function') {
      captchaObj.reset()
    }
  } catch {
    /* reset errors are harmless; the user can continue */
  }
  emit('reset')
}

async function init() {
  if (!required.value) return
  busy.value = true
  error.value = ''
  payload.value = null
  await nextTick()
  if (!host.value) {
    busy.value = false
    return
  }
  try {
    if (provider.value === 'turnstile') {
      await loadScript('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit')
      turnstileWidgetId = (window as any).turnstile.render(host.value, {
        sitekey: String(props.config?.site_key || ''),
        theme: 'auto',
        callback: (token: string) => settle({ token: String(token || '') }),
        'expired-callback': () => {
          payload.value = null
        },
        'error-callback': () => {
          payload.value = null
          error.value = '安全验证加载失败，请刷新后重试'
        },
      })
      ready.value = true
      return
    }

    if (provider.value === 'geetest4') {
      await loadScript('https://static.geetest.com/v4/gt4.js')
      await new Promise<void>((resolve) => {
        ;(window as any).initGeetest4(
          {
            captchaId: String(props.config?.captcha_id || ''),
            product: product.value,
            language: 'zho',
            timeout: 10000,
            protocol: 'https://',
          },
          (captcha: any) => {
            captchaObj = captcha
            if (product.value !== 'bind') {
              try {
                captcha.appendTo(host.value)
              } catch {
                /* bind remains available through the manual trigger */
              }
            }
            captcha
              .onReady(() => {
                ready.value = true
              })
              .onSuccess(() => {
                const result = captcha.getValidate?.()
                if (!result) {
                  payload.value = null
                  return
                }
                settle({
                  lot_number: String(result.lot_number || ''),
                  captcha_output: String(result.captcha_output || ''),
                  pass_token: String(result.pass_token || ''),
                  gen_time: String(result.gen_time || ''),
                })
              })
              .onFail(() => {
                payload.value = null
                error.value = '验证未通过，请重新验证'
              })
              .onError((err: any) => {
                payload.value = null
                error.value = `验证加载异常，请刷新后重试${err?.code ? `（${err.code}）` : ''}`
              })
            resolve()
          },
        )
      })
    } else if (provider.value === 'geetest3') {
      await loadScript('https://static.geetest.com/static/js/gt.0.5.0.js')
      const challenge = await authApi.geetest3Challenge()
      await new Promise<void>((resolve) => {
        ;(window as any).initGeetest(
          {
            gt: challenge.gt,
            challenge: challenge.challenge,
            offline: challenge.success !== 1,
            new_captcha: challenge.new_captcha !== false,
            product: product.value,
            lang: 'zh-cn',
          },
          (captcha: any) => {
            captchaObj = captcha
            if (product.value !== 'bind') {
              try {
                captcha.appendTo(host.value)
              } catch {
                /* fall back to the manual trigger */
              }
            }
            captcha
              .onReady(() => {
                ready.value = true
              })
              .onSuccess(() => {
                const result = captcha.getValidate?.()
                if (!result) {
                  payload.value = null
                  return
                }
                settle({
                  geetest_challenge: String(result.geetest_challenge || ''),
                  geetest_validate: String(result.geetest_validate || ''),
                  geetest_seccode: String(result.geetest_seccode || ''),
                })
              })
              .onError(() => {
                payload.value = null
                error.value = '验证加载异常，请刷新后重试'
              })
            resolve()
          },
        )
      })
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '安全验证加载失败，请稍后重试'
  } finally {
    busy.value = false
  }
}

function cleanup() {
  try {
    if (provider.value === 'turnstile' && turnstileWidgetId !== null) {
      ;(window as any).turnstile?.remove?.(turnstileWidgetId)
    } else {
      captchaObj?.destroy?.()
    }
  } catch {
    /* ignore teardown failures */
  }
  captchaObj = null
  turnstileWidgetId = null
}

watch(
  () => [props.config?.enabled, props.config?.provider, props.config?.mode, props.config?.captcha_id, props.config?.site_key],
  async () => {
    cleanup()
    ready.value = false
    if (required.value) await init()
  },
)

onMounted(() => {
  if (required.value) void init()
})
onBeforeUnmount(cleanup)

defineExpose({ payload, required, valid, reset, start })
</script>

<template>
  <div v-if="required" class="up-field up-captcha">
    <div class="up-captcha__head">
      <span class="up-label">安全验证</span>
      <span v-if="valid" class="up-captcha__ok">已通过</span>
      <span v-else-if="busy" class="up-captcha__status">加载中…</span>
    </div>
    <p class="up-hint">{{ providerLabel }}：{{ hideTrigger ? '点击登录 / 注册等业务按钮时会自动拉起验证，通过后自动继续。' : '完成后才能继续本次操作。' }}</p>
    <div ref="host" class="up-captcha__host"></div>
    <button
      v-if="showTrigger && !hideTrigger"
      type="button"
      class="up-btn up-captcha__trigger"
      :disabled="busy || !ready"
      @click="start"
    >
      {{ valid ? '重新验证' : (busy ? '验证组件加载中…' : '点击完成安全验证') }}
    </button>
    <p v-if="error" class="up-captcha__error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.up-captcha {
  gap: 8px;
}
.up-captcha__head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.up-captcha__ok {
  color: hsl(var(--tone-success-strong));
  font-size: 12px;
  font-weight: 600;
}
.up-captcha__status {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}
.up-captcha__host {
  min-height: 0;
}
.up-captcha__trigger {
  align-self: flex-start;
}
.up-captcha__error {
  margin: 0;
  color: hsl(var(--tone-error-strong));
  font-size: 12px;
  line-height: 1.5;
}
</style>
