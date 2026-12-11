import apiClient, { setConsoleRequestTimeoutSecs } from './client'
import type {
  Settings,
  SettingsMutationResult,
  SettingsView,
} from '@/types/api'

export interface BackupTestResult {
  ok: boolean
  status?: number
  error?: string | null
}

export interface ImageStorageTestResult {
  ok: boolean
  status?: number
  error?: string | null
}

export interface ImageStorageSyncResult {
  uploaded: number
  skipped: number
  failed: number
}

export interface ImageStorageTarget {
  id: string
  name: string
  enabled: boolean
  account_id: string
  bucket: string
  access_key_id: string
  prefix: string
  public_base_url: string
  signed_url_expiry_minutes: number
  upload_timeout_secs: number
  used_bytes: number
  object_count: number
  reserved_bytes: number
  capacity_checked_at: string | null
  capacity_error: string
  health_status: string
  has_secret_access_key: boolean
  asset_count: number
  legacy: boolean
  can_delete: boolean
}

export interface ImageStorageTargetInput {
  name?: string
  enabled?: boolean
  account_id?: string
  bucket?: string
  access_key_id?: string
  secret_access_key?: string
  prefix?: string
  public_base_url?: string
  upload_timeout_secs?: number
}

export interface ImageStorageTargetTestResult {
  ok: boolean
  status?: number
  target_id?: string
  error?: string | null
}

export interface ImagebedSettings {
  enabled: boolean
  base_url: string
  api_path: string
  token: string
  has_token?: boolean
  public_base: string
  max_mb: number
  retention_hours: number
  cleanup_interval_minutes: number
  timeout_seconds: number
}

export interface ImagebedSettingsInput {
  enabled?: boolean
  base_url: string
  api_path: string
  /** 留空（不传）表示保持后端已保存的令牌不变 */
  token?: string
  public_base: string
  max_mb: number
  retention_hours: number
  cleanup_interval_minutes: number
  timeout_seconds: number
}

export interface ImagebedTestResult {
  ok: boolean
  latency_ms?: number | null
  storage?: boolean | null
  php?: string
  formats?: string[]
  message?: string
}

export interface ImagebedUsageByDay {
  date: string
  count: number
  bytes: number
}

export interface ImagebedUsage {
  images: number
  thumbs: number
  total_files: number
  total_bytes: number
  total_mb: number
  oldest_at: string | null
  newest_at: string | null
  by_day: ImagebedUsageByDay[]
}

export interface ImagebedCleanupResult {
  removed: number
  freed_mb: number
  after: Partial<ImagebedUsage> | null
}

export interface RetentionCleanupRequest {
  log_retention_hours?: number
  image_retention_hours?: number
}

export interface RetentionCleanupSection {
  removed: number
  kept?: number
  removed_size_bytes: number
  retention_hours: number
  dry_run: boolean
}

export interface RetentionCleanupResult {
  dry_run: boolean
  logs: RetentionCleanupSection
  images: RetentionCleanupSection
  total_removed: number
  total_size_bytes: number
}

export interface AccountCleanupRequest {
  auto_remove_invalid_accounts?: boolean
  auto_remove_rate_limited_accounts?: boolean
}

export interface AccountCleanupResult {
  dry_run: boolean
  invalid: number
  rate_limited: number
  total_removed: number
  auto_remove_invalid_accounts: boolean
  auto_remove_rate_limited_accounts: boolean
}

export interface BackupState {
  running?: boolean
  last_status?: string
  last_started_at?: string
  last_finished_at?: string
  last_object_key?: string
  last_error?: string
}

export interface BackupItem {
  key: string
  name?: string
  size?: number
  size_bytes?: number
  last_modified?: string
  encrypted?: boolean
}

export interface BackupRunResult {
  key: string
  size: number
  encrypted: boolean
}

export type ThirdPartyAppsSettings = Settings['third_party_apps']
export const PUBLIC_SETTINGS_CHANGED_EVENT = 'qingmeng:public-settings-changed'

export interface PublicThirdPartyAppsSettings {
  infinite_canvas: {
    enabled: boolean
    url: string
  }
}

export interface PublicThirdPartyAppsView {
  api_base_url: string
  console_request_timeout_secs: number
  third_party_apps: PublicThirdPartyAppsSettings
}

type SettingsPatchValue<T> = T extends readonly unknown[]
  ? T
  : T extends object
    ? { [K in keyof T as K extends `has_${string}` | 'provider' ? never : K]?: SettingsPatchValue<T[K]> }
    : T

export type SettingsPatch = SettingsPatchValue<Settings>
type SettingsUpdateRequest = SettingsPatch & { revision: string }

function cloneJsonValue<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function valuesEqual(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) === JSON.stringify(right)
}

function buildLeafPatch(next: unknown, previous: unknown): unknown {
  if (valuesEqual(next, previous)) return undefined
  if (!isRecord(next)) return cloneJsonValue(next)

  const baseline = isRecord(previous) ? previous : {}
  const result: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(next)) {
    if (key.startsWith('has_') || key === 'provider') continue
    const child = buildLeafPatch(value, baseline[key])
    if (typeof child !== 'undefined') result[key] = child
  }
  return Object.keys(result).length ? result : undefined
}

export function prepareSettingsForEdit(value: Settings): Settings {
  return cloneJsonValue(value)
}

export function prepareSettingsPatch(settings: Settings, baseline: Settings): SettingsPatch {
  const patch = buildLeafPatch(settings, baseline)
  return (isRecord(patch) ? patch : {}) as SettingsPatch
}

export const settingsApi = {
  async get(): Promise<SettingsView> {
    const response = await apiClient.get<never, SettingsView>('/api/settings')
    setConsoleRequestTimeoutSecs(response.settings.console_request_timeout_secs)
    return response
  },

  async getThirdPartyApps(): Promise<PublicThirdPartyAppsView> {
    const response = await apiClient.get<never, PublicThirdPartyAppsView>('/api/third-party-apps')
    setConsoleRequestTimeoutSecs(response.console_request_timeout_secs)
    return cloneJsonValue(response)
  },

  async updatePartial(payload: SettingsUpdateRequest): Promise<SettingsMutationResult> {
    const response = await apiClient.patch<SettingsUpdateRequest, SettingsMutationResult>(
      '/api/settings',
      cloneJsonValue(payload),
    )
    setConsoleRequestTimeoutSecs(response.settings.console_request_timeout_secs)
    return response
  },

  testBackup: () =>
    apiClient.post<Record<string, never>, { result: BackupTestResult }>('/api/backup/test', {}),

  listBackups: () =>
    apiClient.get<never, { items: BackupItem[]; state: BackupState }>('/api/backups'),

  runBackup: () =>
    apiClient.post<Record<string, never>, { result: BackupRunResult }>('/api/backups/run', {}),

  deleteBackup: (key: string) =>
    apiClient.post<{ key: string }, { ok: boolean }>('/api/backups/delete', { key }),

  testImageStorage: () =>
    apiClient.post<Record<string, never>, { result: ImageStorageTestResult }>('/api/image-storage/test', {}),

  syncImageStorage: () =>
    apiClient.post<Record<string, never>, { result: ImageStorageSyncResult }>('/api/image-storage/sync', {}),

  listImageStorageTargets: () =>
    apiClient.get<never, { targets: ImageStorageTarget[] }>('/api/image-storage/r2/targets'),

  createImageStorageTarget: (payload: ImageStorageTargetInput & {
    name: string
    account_id: string
    bucket: string
    access_key_id: string
    secret_access_key: string
  }) =>
    apiClient.post<ImageStorageTargetInput, { target: ImageStorageTarget }>('/api/image-storage/r2/targets', payload),

  updateImageStorageTarget: (targetId: string, payload: ImageStorageTargetInput) =>
    apiClient.patch<ImageStorageTargetInput, { target: ImageStorageTarget }>(
      `/api/image-storage/r2/targets/${encodeURIComponent(targetId)}`,
      payload,
    ),

  deleteImageStorageTarget: (targetId: string) =>
    apiClient.delete<never, { deleted: boolean; id: string }>(
      `/api/image-storage/r2/targets/${encodeURIComponent(targetId)}`,
    ),

  testImageStorageTarget: (targetId: string) =>
    apiClient.post<Record<string, never>, { result: ImageStorageTargetTestResult }>(
      `/api/image-storage/r2/targets/${encodeURIComponent(targetId)}/test`,
      {},
    ),

  getImagebedSettings: () =>
    apiClient.get<never, ImagebedSettings>('/api/image-storage/imagebed/settings'),

  saveImagebedSettings: (payload: ImagebedSettingsInput) =>
    apiClient.put<ImagebedSettingsInput, ImagebedSettings>(
      '/api/image-storage/imagebed/settings',
      payload,
    ),

  testImagebed: () =>
    apiClient.post<Record<string, never>, ImagebedTestResult>(
      '/api/image-storage/imagebed/test',
      {},
    ),

  getImagebedUsage: () =>
    apiClient.get<never, ImagebedUsage>('/api/image-storage/imagebed/usage'),

  runImagebedCleanup: () =>
    apiClient.post<Record<string, never>, ImagebedCleanupResult>(
      '/api/image-storage/imagebed/cleanup',
      {},
    ),

  previewRetentionCleanup: (payload: RetentionCleanupRequest = {}) =>
    apiClient.post<RetentionCleanupRequest, RetentionCleanupResult>('/api/settings/retention-cleanup/preview', payload),

  runRetentionCleanup: (payload: RetentionCleanupRequest = {}) =>
    apiClient.post<RetentionCleanupRequest, RetentionCleanupResult>('/api/settings/retention-cleanup/run', payload),

  previewAccountCleanup: (payload: AccountCleanupRequest = {}) =>
    apiClient.post<AccountCleanupRequest, AccountCleanupResult>('/api/settings/account-cleanup/preview', payload),

  runAccountCleanup: (payload: AccountCleanupRequest = {}) =>
    apiClient.post<AccountCleanupRequest, AccountCleanupResult>('/api/settings/account-cleanup/run', payload),
}
