import { computed, ref } from 'vue'

import {
  settingsApi,
  type ImagebedCleanupResult,
  type ImagebedSettings,
  type ImagebedSettingsInput,
  type ImagebedTestResult,
  type ImagebedUsage,
} from '@/api/settings'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { downloadApiFile } from '@/lib/downloads'
import { errorMessage } from '@/lib/errorMessage'

export type ImagebedSettingsForm = {
  enabled: boolean
  base_url: string
  api_path: string
  token: string
  public_base: string
  max_mb: number
  retention_hours: number
  cleanup_interval_minutes: number
  timeout_seconds: number
}

export type ImagebedSettingsSnapshot = {
  base_url: string
  api_path: string
  public_base: string
  max_mb: number
  retention_hours: number
  cleanup_interval_minutes: number
  timeout_seconds: number
}

const DEFAULT_API_PATH = '/GPT/api.php'
const DEFAULT_CLEANUP_INTERVAL_MINUTES = 60
const DEFAULT_TIMEOUT_SECONDS = 60

function toFiniteNumber(value: unknown, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function normalizeApiPath(value: string): string {
  const clean = value.trim()
  if (!clean) return ''
  return clean.startsWith('/') ? clean : `/${clean}`
}

function trimTrailingSlashes(value: string): string {
  return value.trim().replace(/\/+$/, '')
}

function createImagebedForm(settings?: Partial<ImagebedSettings> | null): ImagebedSettingsForm {
  return {
    enabled: Boolean(settings?.enabled),
    base_url: trimTrailingSlashes(settings?.base_url || ''),
    api_path: settings?.api_path || DEFAULT_API_PATH,
    token: '',
    public_base: trimTrailingSlashes(settings?.public_base || ''),
    max_mb: Math.max(0, toFiniteNumber(settings?.max_mb, 0)),
    retention_hours: Math.max(0, toFiniteNumber(settings?.retention_hours, 0)),
    cleanup_interval_minutes: Math.max(
      5,
      toFiniteNumber(settings?.cleanup_interval_minutes, DEFAULT_CLEANUP_INTERVAL_MINUTES),
    ),
    timeout_seconds: Math.max(5, toFiniteNumber(settings?.timeout_seconds, DEFAULT_TIMEOUT_SECONDS)),
  }
}

function formSnapshot(form: ImagebedSettingsForm): ImagebedSettingsSnapshot {
  return {
    base_url: trimTrailingSlashes(form.base_url),
    api_path: normalizeApiPath(form.api_path),
    public_base: trimTrailingSlashes(form.public_base),
    max_mb: Math.round(toFiniteNumber(form.max_mb, 0)),
    retention_hours: Math.round(toFiniteNumber(form.retention_hours, 0)),
    cleanup_interval_minutes: Math.round(toFiniteNumber(form.cleanup_interval_minutes, DEFAULT_CLEANUP_INTERVAL_MINUTES)),
    timeout_seconds: Math.round(toFiniteNumber(form.timeout_seconds, DEFAULT_TIMEOUT_SECONDS)),
  }
}

function snapshotsEqual(left: ImagebedSettingsSnapshot | null, right: ImagebedSettingsSnapshot | null): boolean {
  if (!left || !right) return false
  return left.base_url === right.base_url
    && left.api_path === right.api_path
    && left.public_base === right.public_base
    && left.max_mb === right.max_mb
    && left.retention_hours === right.retention_hours
    && left.cleanup_interval_minutes === right.cleanup_interval_minutes
    && left.timeout_seconds === right.timeout_seconds
}

export function useSettingsImagebedRuntime() {
  const imagebedLoaded = ref(false)
  const imagebedLoading = ref(false)
  const imagebedLoadError = ref('')
  const imagebedBusy = ref('')
  const imagebedForm = ref<ImagebedSettingsForm>(createImagebedForm())
  const imagebedSaved = ref<ImagebedSettings | null>(null)
  const imagebedHasToken = ref(false)
  const imagebedTestResult = ref<ImagebedTestResult | null>(null)
  const imagebedUsage = ref<ImagebedUsage | null>(null)
  const imagebedUsageLoaded = ref(false)
  const imagebedCleanupResult = ref<ImagebedCleanupResult | null>(null)
  const toast = useToast()
  const confirmDialog = useConfirmDialog()

  const imagebedSavedSnapshot = computed<ImagebedSettingsSnapshot | null>(() => {
    const saved = imagebedSaved.value
    if (!saved) return null
    return formSnapshot(createImagebedForm(saved))
  })

  const imagebedDirty = computed(() => {
    if (!imagebedSaved.value) return true
    const current = formSnapshot(imagebedForm.value)
    if (!snapshotsEqual(current, imagebedSavedSnapshot.value)) return true
    return imagebedForm.value.token.trim().length > 0
  })

  function applyImagebedSettings(settings: ImagebedSettings) {
    imagebedSaved.value = settings
    imagebedHasToken.value = Boolean(
      (typeof settings.has_token === 'boolean' ? settings.has_token : false)
      || (settings.token || '').trim(),
    )
    imagebedForm.value = createImagebedForm(settings)
  }

  async function loadImagebedSettings() {
    if (imagebedLoading.value) return
    imagebedLoading.value = true
    imagebedLoadError.value = ''
    try {
      const settings = await settingsApi.getImagebedSettings()
      applyImagebedSettings(settings)
      imagebedLoaded.value = true
    } catch (error) {
      const message = errorMessage(error, '加载自建 PHP 图床配置失败')
      imagebedLoadError.value = message
      toast.error(message)
    } finally {
      imagebedLoading.value = false
    }
  }

  function validateImagebedForm(): string | null {
    const form = imagebedForm.value
    const baseUrl = form.base_url.trim()
    if (!baseUrl) return '请填写图床域名，例如 https://image.example.com'
    if (!/^https?:\/\//i.test(baseUrl)) return '图床域名必须以 http:// 或 https:// 开头'
    if (!form.api_path.trim()) return '请填写接口路径，例如 /GPT/api.php'
    if (!normalizeApiPath(form.api_path).startsWith('/')) return '接口路径需以 / 开头，例如 /GPT/api.php'

    const maxMb = Number(form.max_mb)
    if (!Number.isInteger(maxMb) || maxMb < 0) return '容量上限必须是 0 或正整数（0 = 不限）'
    if (maxMb > 10_485_760) return '容量上限过大（最大 10485760 MB）'
    const retentionHours = Number(form.retention_hours)
    if (!Number.isInteger(retentionHours) || retentionHours < 0) {
      return '保留时长必须是 0 或正整数（0 = 不清理）'
    }
    if (retentionHours > 87_600) return '保留时长过大（最大 87600 小时）'
    const interval = Number(form.cleanup_interval_minutes)
    if (!Number.isInteger(interval) || interval < 5 || interval > 10080) {
      return '定时清理间隔必须是 5-10080 之间的整数（分钟）'
    }
    const timeout = Number(form.timeout_seconds)
    if (!Number.isInteger(timeout) || timeout < 5 || timeout > 300) {
      return '超时时间必须是 5-300 之间的整数（秒）'
    }
    return null
  }

  function buildImagebedPayload(): ImagebedSettingsInput {
    const form = imagebedForm.value
    const token = form.token.trim()
    // 不传 enabled：存储模式由页面级「保存设置」统一维护，避免面板保存时意外切换模式。
    return {
      base_url: trimTrailingSlashes(form.base_url),
      api_path: normalizeApiPath(form.api_path),
      ...(token ? { token } : {}),
      public_base: trimTrailingSlashes(form.public_base),
      max_mb: Math.max(0, Math.round(toFiniteNumber(form.max_mb, 0))),
      retention_hours: Math.max(0, Math.round(toFiniteNumber(form.retention_hours, 0))),
      cleanup_interval_minutes: Math.round(
        toFiniteNumber(form.cleanup_interval_minutes, DEFAULT_CLEANUP_INTERVAL_MINUTES),
      ),
      timeout_seconds: Math.round(toFiniteNumber(form.timeout_seconds, DEFAULT_TIMEOUT_SECONDS)),
    }
  }

  function warnIfDirty(actionLabel: string): boolean {
    if (!imagebedLoaded.value) {
      toast.warning('图床配置尚未加载完成，请稍后重试')
      return false
    }
    if (imagebedDirty.value) {
      toast.warning(`请先保存图床参数，再${actionLabel}`)
      return false
    }
    return true
  }

  async function saveImagebedSettings() {
    if (imagebedBusy.value) return
    const invalid = validateImagebedForm()
    if (invalid) {
      toast.warning(invalid)
      return
    }
    imagebedBusy.value = 'save'
    try {
      const settings = await settingsApi.saveImagebedSettings(buildImagebedPayload())
      applyImagebedSettings(settings)
      imagebedLoaded.value = true
      toast.success('自建 PHP 图床设置已保存')
    } catch (error) {
      toast.error(errorMessage(error, '保存自建 PHP 图床设置失败'))
    } finally {
      imagebedBusy.value = ''
    }
  }

  async function testImagebedConnection() {
    if (imagebedBusy.value) return
    if (!warnIfDirty('测试连接')) return
    imagebedBusy.value = 'test'
    imagebedTestResult.value = null
    try {
      const result = await settingsApi.testImagebed()
      imagebedTestResult.value = result
      if (result.ok) {
        const latency = Number.isFinite(Number(result.latency_ms)) ? `${Number(result.latency_ms)} ms` : '未知延迟'
        toast.success(result.message || `自建图床连接成功，延迟 ${latency}`)
      } else {
        toast.warning(result.message || '自建图床连接测试失败')
      }
    } catch (error) {
      const message = errorMessage(error, '自建图床连接测试失败')
      imagebedTestResult.value = { ok: false, message }
      toast.error(message)
    } finally {
      imagebedBusy.value = ''
    }
  }

  async function loadImagebedUsage() {
    if (imagebedBusy.value) return
    if (!warnIfDirty('查看用量')) return
    imagebedBusy.value = 'usage'
    try {
      imagebedUsage.value = await settingsApi.getImagebedUsage()
      imagebedUsageLoaded.value = true
      toast.success('已刷新图床用量')
    } catch (error) {
      toast.error(errorMessage(error, '读取图床用量失败'))
    } finally {
      imagebedBusy.value = ''
    }
  }

  async function downloadImagebedSource() {
    if (imagebedBusy.value) return
    imagebedBusy.value = 'source'
    try {
      await downloadApiFile(
        '/api/image-storage/imagebed/source',
        'qingmeng-imagebed-php-source.zip',
      )
      toast.success('已开始下载自建 PHP 图床源码包')
    } catch (error) {
      toast.error(errorMessage(error, '下载图床源码失败'))
    } finally {
      imagebedBusy.value = ''
    }
  }

  async function runImagebedCleanup() {
    if (imagebedBusy.value) return
    if (!warnIfDirty('执行清理')) return
    if (!imagebedSaved.value?.enabled) {
      toast.warning('当前存储模式不是自建图床：请先在页面顶部保存设置，再执行清理')
      return
    }
    const snapshot = formSnapshot(imagebedForm.value)
    const confirmed = await confirmDialog.ask({
      title: '确认立即清理图床',
      message: [
        `将按当前配置清理图床文件：容量上限 ${snapshot.max_mb} MB（0 = 不限），保留时长 ${snapshot.retention_hours} 小时（0 = 不清理）。`,
        '被清理的文件不可恢复，是否继续？',
      ].join('\n'),
      confirmText: '立即清理',
      cancelText: '取消',
    })
    if (!confirmed) return

    imagebedBusy.value = 'cleanup'
    imagebedCleanupResult.value = null
    try {
      const result = await settingsApi.runImagebedCleanup()
      imagebedCleanupResult.value = result
      const removed = Number(result.removed) || 0
      const freedMb = Number(result.freed_mb) || 0
      toast.success(`清理完成：删除 ${removed} 个文件，释放 ${freedMb} MB`)
      try {
        imagebedUsage.value = await settingsApi.getImagebedUsage()
        imagebedUsageLoaded.value = true
      } catch {
        // 清理已成功，用量刷新失败不打断主流程（用户可点“查看用量”重试）
      }
    } catch (error) {
      toast.error(errorMessage(error, '立即清理图床失败'))
    } finally {
      imagebedBusy.value = ''
    }
  }

  function invalidate() {
    imagebedLoaded.value = false
    imagebedLoadError.value = ''
    imagebedSaved.value = null
    imagebedHasToken.value = false
    imagebedForm.value = createImagebedForm()
    imagebedTestResult.value = null
    imagebedUsage.value = null
    imagebedUsageLoaded.value = false
    imagebedCleanupResult.value = null
  }

  return {
    imagebedLoaded,
    imagebedLoading,
    imagebedLoadError,
    imagebedBusy,
    imagebedForm,
    imagebedHasToken,
    imagebedTestResult,
    imagebedUsage,
    imagebedUsageLoaded,
    imagebedCleanupResult,
    imagebedDirty,
    loadImagebedSettings,
    saveImagebedSettings,
    testImagebedConnection,
    loadImagebedUsage,
    downloadImagebedSource,
    runImagebedCleanup,
    invalidate,
  }
}
