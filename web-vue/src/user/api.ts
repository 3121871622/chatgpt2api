import axios, { type AxiosRequestConfig } from 'axios'
import type {
  ApiKeyItem,
  AuditLogItem,
  AuthConfig,
  AuthSessionPayload,
  CaptchaPayload,
  CheckinStatus,
  CreativeCatalogResponse,
  CreativeOperation,
  CreativeStateConflictData,
  CreativeStateDeleteResult,
  CreativeStateListResult,
  CreativeStateNamespace,
  CreativeStatePayload,
  CreativeStateSaveResult,
  LedgerItem,
  ListResult,
  LoginSession,
  PasskeyAssertionOptions,
  PasskeyItem,
  PasskeyRegistrationOptions,
  PortalAnnouncement,
  PortalMonitorData,
  PortalPlan,
  PortalSummary,
  PortalUser,
  PriceItem,
  PricingGroup,
  RechargeOrder,
  ReferralCenter,
  SecurityStatus,
  SubscribeResult,
  TopupResult,
  TwoFactorSetup,
  TwoFactorStatus,
  UsageItem,
  UserAssetCreateInput,
  UserAssetCreateResponse,
  UserAssetDeleteResponse,
  UserAssetExportResult,
  UserAssetListResponse,
  WalletPaymentOptions,
  WalletInfo,
  WorkshopGenerateResult,
  WorkshopAssistantReply,
  WorkshopItem,
  WorkshopTask,
  WorkshopTaskCreateInput,
  WorkshopTaskListParams,
  WorkshopTaskListResponse,
  WorkshopTaskResponse,
} from './types'

/**
 * User-portal-only HTTP client. It never reads the admin token and never uses
 * the admin API client; authentication is the HttpOnly `qm_user_session`
 * cookie, plus `X-CSRF-Token` on mutating requests.
 */
export const http = axios.create({
  baseURL: '',
  timeout: 45000,
  withCredentials: true,
  headers: { Accept: 'application/json' },
})

let csrfToken = ''
export function setCsrfToken(token: string | null | undefined): void {
  csrfToken = (token || '').trim()
}

http.interceptors.request.use((config) => {
  const method = (config.method || 'get').toUpperCase()
  if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    config.headers.set('X-CSRF-Token', csrfToken)
  }
  return config
})

let unauthorizedHandler: (() => void) | null = null
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

http.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    if (axios.isAxiosError(error)) {
      const status = error.response?.status
      const url = String(error.config?.url || '')
      // Login / register / status failures are part of the auth flow itself:
      // the page shows the inline error and must not trigger a redirect loop.
      if (status === 401 && !url.startsWith('/api/user/auth/')) unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

async function request<T>(config: AxiosRequestConfig): Promise<T> {
  const response = await http.request<T>(config)
  return response.data
}

export const authApi = {
  config: () => request<AuthConfig>({ url: '/api/user/auth/config', method: 'GET' }),
  status: () => request<AuthSessionPayload>({ url: '/api/user/auth/status', method: 'GET' }),
  login: (email: string, password: string, captcha?: CaptchaPayload) =>
    request<AuthSessionPayload>({
      url: '/api/user/auth/login',
      method: 'POST',
      data: { email, password, ...(captcha ? { captcha } : {}) },
    }),
  register: (data: {
    email: string
    password: string
    display_name?: string
    email_code?: string
    invite_code?: string
    captcha?: CaptchaPayload
  }) =>
    request<AuthSessionPayload>({ url: '/api/user/auth/register', method: 'POST', data }),
  sendEmailCode: (email: string, captcha?: CaptchaPayload) =>
    request<{ sent?: boolean; expires_in?: number; retry_after?: number }>({
      url: '/api/user/auth/email-code',
      method: 'POST',
      data: { email, purpose: 'register', ...(captcha ? { captcha } : {}) },
    }),
  geetest3Challenge: () =>
    request<{ success: number; gt: string; challenge: string; new_captcha: boolean }>({
      url: '/api/user/auth/captcha/geetest3/challenge',
      method: 'POST',
    }),
  verifyLogin2fa: (challengeToken: string, code: string) =>
    request<AuthSessionPayload>({
      url: '/api/user/auth/login/2fa',
      method: 'POST',
      data: { challenge_token: challengeToken, code },
    }),
  passkeyOptions: (email: string) =>
    request<PasskeyAssertionOptions>({
      url: '/api/user/auth/passkey/options',
      method: 'POST',
      data: { email },
    }),
  passkeyVerify: (challengeToken: string, credential: Record<string, unknown>) =>
    request<AuthSessionPayload>({
      url: '/api/user/auth/passkey/verify',
      method: 'POST',
      data: { challenge_token: challengeToken, credential },
    }),
  logout: () => request<unknown>({ url: '/api/user/auth/logout', method: 'POST' }),
  requestPasswordReset: (email: string) =>
    request<{ message?: string; sent?: boolean; expires_in?: number; retry_after?: number }>({
      url: '/api/user/auth/reset-password',
      method: 'POST',
      data: { email },
    }),
  confirmPasswordReset: (email: string, code: string, password: string) =>
    request<{ success?: boolean; message?: string }>({
      url: '/api/user/auth/reset-password/confirm',
      method: 'POST',
      data: { email, code, password },
    }),
}

export const profileApi = {
  get: () => request<PortalUser | { user?: PortalUser }>({ url: '/api/user/profile', method: 'GET' }),
  update: (data: { display_name?: string }) =>
    request<PortalUser | { user?: PortalUser }>({
      url: '/api/user/profile',
      method: 'PATCH',
      data,
    }),
  sendVerifyEmailCode: () =>
    request<{ sent?: boolean; expires_in?: number; retry_after?: number }>({
      url: '/api/user/profile/email-code',
      method: 'POST',
    }),
  verifyEmail: (code: string) =>
    request<{ user: PortalUser }>({
      url: '/api/user/profile/verify-email',
      method: 'POST',
      data: { code },
    }),
}

export const referralApi = {
  center: () => request<ReferralCenter>({ url: '/api/user/referral', method: 'GET' }),
}

export const creativeApi = {
  catalog: (operation: CreativeOperation) =>
    request<CreativeCatalogResponse>({
      url: '/api/user/creative/catalog',
      method: 'GET',
      params: { operation },
  }),
}

export const WORKSHOP_TASK_POLL_MS = 1200
const WORKSHOP_POLL_MAX_TRANSIENT_FAILURES = 5
let workshopPollEpoch = 0
const workshopPollWaiters = new Set<() => void>()
const workshopTaskPollers = new Map<string, Promise<WorkshopGenerateResult>>()
type WorkshopTaskSubscriber = (task: WorkshopTask) => void
const workshopTaskSubscribers = new Map<string, Set<WorkshopTaskSubscriber>>()

function subscribeWorkshopTask(taskId: string, subscriber: WorkshopTaskSubscriber): () => void {
  let subscribers = workshopTaskSubscribers.get(taskId)
  if (!subscribers) {
    subscribers = new Set()
    workshopTaskSubscribers.set(taskId, subscribers)
  }
  subscribers.add(subscriber)
  return () => {
    subscribers.delete(subscriber)
    if (!subscribers.size) workshopTaskSubscribers.delete(taskId)
  }
}

function notifyWorkshopTask(task: WorkshopTask): void {
  for (const subscriber of workshopTaskSubscribers.get(task.id) ?? []) {
    try {
      subscriber(task)
    } catch {
      /* a listener error must never break the shared poll loop */
    }
  }
}

export class WorkshopTaskError extends Error {
  code: string
  task: WorkshopTask | null
  retryable: boolean

  constructor(message: string, code: string, task: WorkshopTask | null = null) {
    super(message)
    this.name = 'WorkshopTaskError'
    this.code = code || 'task_failed'
    this.task = task
    this.retryable = !!task?.retryable
  }
}

export class WorkshopTaskCancelledError extends Error {
  code = 'task_cancelled'

  constructor() {
    super('已停止等待，任务仍在后台运行，可在任务历史查看')
    this.name = 'WorkshopTaskCancelledError'
  }
}

export function isWorkshopTaskCancelled(error: unknown): boolean {
  return error instanceof WorkshopTaskCancelledError
    || (!!error && typeof error === 'object' && (error as { code?: unknown }).code === 'task_cancelled')
}

/**
 * Stop all pending task polls. Called when a generation view unmounts or the
 * page is hidden/unloaded. The task itself keeps running on the server and can
 * be resumed from the task history page.
 */
export function cancelWorkshopTaskPolls(): void {
  workshopPollEpoch += 1
  workshopTaskPollers.clear()
  workshopTaskSubscribers.clear()
  const waiters = [...workshopPollWaiters]
  workshopPollWaiters.clear()
  for (const wake of waiters) wake()
}

function waitForWorkshopPoll(ms: number): Promise<void> {
  return new Promise((resolve) => {
    let settled = false
    let timer = 0
    const finish = () => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      workshopPollWaiters.delete(finish)
      resolve()
    }
    timer = window.setTimeout(finish, ms)
    workshopPollWaiters.add(finish)
  })
}

function taskTerminalResult(task: WorkshopTask): WorkshopGenerateResult {
  if (task.status === 'failed') {
    throw new WorkshopTaskError(task.error || '生成任务失败，请稍后重试', task.error_code || 'task_failed', task)
  }
  if (task.status === 'succeeded') {
    if (!task.result || typeof task.result !== 'object') {
      throw new WorkshopTaskError(task.error || '任务返回结果格式异常，请稍后重试', task.error_code || 'task_invalid_result', task)
    }
    return task.result
  }
  throw new WorkshopTaskError('任务尚未完成', 'task_pending', task)
}

async function pollWorkshopTaskLoop(initial: WorkshopTask, epoch: number): Promise<WorkshopGenerateResult> {
  let current = initial
  let transientFailures = 0
  for (;;) {
    if (epoch !== workshopPollEpoch) throw new WorkshopTaskCancelledError()
    await waitForWorkshopPoll(WORKSHOP_TASK_POLL_MS)
    if (epoch !== workshopPollEpoch) throw new WorkshopTaskCancelledError()
    try {
      const response = await workshopTasksApi.get(current.id)
      if (epoch !== workshopPollEpoch) throw new WorkshopTaskCancelledError()
      current = response.task
      transientFailures = 0
    } catch (error) {
      if (epoch !== workshopPollEpoch) throw new WorkshopTaskCancelledError()
      const status = errorStatus(error)
      if (status === 404) {
        throw new WorkshopTaskError(errorMessage(error, '任务不存在或已被删除'), errorCode(error) || 'task_not_found', current)
      }
      if (status === 0 || status === 429 || status >= 500) {
        transientFailures += 1
        if (transientFailures >= WORKSHOP_POLL_MAX_TRANSIENT_FAILURES) throw error
        continue
      }
      throw error
    }
    notifyWorkshopTask(current)
    if (current.status === 'succeeded' || current.status === 'failed') return taskTerminalResult(current)
  }
}

function pollWorkshopTask(task: WorkshopTask, onTask?: WorkshopTaskSubscriber): Promise<WorkshopGenerateResult> {
  let unsubscribe: () => void = () => {}
  if (onTask) {
    try { onTask(task) } catch { /* observer errors must not break generation */ }
    if (task.status === 'queued' || task.status === 'running') {
      unsubscribe = subscribeWorkshopTask(task.id, onTask)
    }
  }
  if (task.status === 'succeeded' || task.status === 'failed') {
    try { return Promise.resolve(taskTerminalResult(task)) } catch (error) { return Promise.reject(error) }
  }
  const existing = workshopTaskPollers.get(task.id)
  if (existing) {
    void existing.then(unsubscribe, unsubscribe)
    return existing
  }
  const epoch = workshopPollEpoch
  const tracked = Promise.resolve().then(() => pollWorkshopTaskLoop(task, epoch))
  workshopTaskPollers.set(task.id, tracked)
  const cleanup = () => {
    unsubscribe()
    if (workshopTaskPollers.get(task.id) === tracked) workshopTaskPollers.delete(task.id)
  }
  void tracked.then(cleanup, cleanup)
  return tracked
}

export const workshopTasksApi = {
  submit: (data: WorkshopTaskCreateInput) =>
    request<WorkshopTaskResponse>({
      url: '/api/user/workshop/tasks',
      method: 'POST',
      data,
      timeout: 60_000,
    }),
  get: (id: string) =>
    request<WorkshopTaskResponse>({
      url: `/api/user/workshop/tasks/${encodeURIComponent(String(id))}`,
      method: 'GET',
    }),
  list: (params: WorkshopTaskListParams = {}) =>
    request<WorkshopTaskListResponse>({
      url: '/api/user/workshop/tasks',
      method: 'GET',
      params,
    }),
  retry: (id: string) =>
    request<WorkshopTaskResponse>({
      url: `/api/user/workshop/tasks/${encodeURIComponent(String(id))}/retry`,
      method: 'POST',
      timeout: 60_000,
    }),
}

export const workshopApi = {
  items: () => request<{ items: WorkshopItem[] }>({ url: '/api/user/workshop/items', method: 'GET' }),
  /** Light shelf: prompt is an excerpt; use item(id) before showing/copying the full prompt. */
  itemsCompact: (params: { limit?: number; offset?: number } = {}) =>
    request<{ items: WorkshopItem[]; total?: number }>({
      url: '/api/user/workshop/items',
      method: 'GET',
      params: { compact: true, ...(params.limit ? { limit: params.limit } : {}), ...(params.offset ? { offset: params.offset } : {}) },
      timeout: 60_000,
    }),
  item: (id: number | string) =>
    request<{ item: WorkshopItem }>({ url: `/api/user/workshop/items/${encodeURIComponent(String(id))}`, method: 'GET' }),
  /**
   * Transparent async wrapper: submit a durable task, poll until terminal, return the old generate result shape.
   * The optional listener receives initial/queued/running/final task snapshots for inline progress;
   * it is a pure observation hook and never changes the billing flow.
   */
  generate: async (data: WorkshopTaskCreateInput, onTask?: (task: WorkshopTask) => void): Promise<WorkshopGenerateResult> => {
    const submitted = await workshopTasksApi.submit(data)
    if (!submitted?.task?.id) throw new WorkshopTaskError('任务提交失败，请稍后重试', 'task_submit_invalid')
    return pollWorkshopTask(submitted.task, onTask)
  },
  edit: (data: FormData) =>
    request<WorkshopGenerateResult>({
      url: '/api/user/workshop/edit',
      method: 'POST',
      data,
      timeout: 240_000,
    }),
  editByUrl: (data: { prompt: string; model: string; n: number; size?: string | null; quality: string; image_url: string | string[] }) =>
    request<WorkshopGenerateResult>({
      url: '/api/user/workshop/edit',
      method: 'POST',
      data,
      timeout: 240_000,
    }),
  upscale: (data: FormData, factor: 2 | 4) =>
    request<WorkshopGenerateResult>({
      url: '/api/user/workshop/upscale',
      method: 'POST',
      params: { factor },
      data,
      timeout: 240_000,
    }),
  uploadImage: (data: FormData) =>
    request<{ url: string; width: number; height: number; mime_type: string }>({
      url: '/api/user/workshop/upload',
      method: 'POST',
      data,
      timeout: 120_000,
    }),
  assistant: (data: { message: string; model: string; history: { role: 'user' | 'assistant'; content: string }[] }) =>
    request<WorkshopAssistantReply>({
      url: '/api/user/workshop/assistant',
      method: 'POST',
      data,
      timeout: 120_000,
    }),
  /** Canvas text node AI helper: plain-text generate / rewrite via the chat.complete catalog. */
  text: (data: {
    model: string
    mode: 'generate' | 'rewrite'
    instruction: string
    content?: string
    history?: { role: 'user' | 'assistant'; content: string }[]
  }) =>
    request<{ text: string; model: string }>({
      url: '/api/user/workshop/text',
      method: 'POST',
      data,
      timeout: 120_000,
    }),
  describeImage: (data: { model: string; image_url: string }) =>
    request<{ reply?: string; prompt?: string; model?: string; image_url?: string }>({
      url: '/api/user/workshop/describe',
      method: 'POST',
      data,
      timeout: 180_000,
    }),
}

export const billingApi = {
  summary: () => request<PortalSummary>({ url: '/api/user/billing/summary', method: 'GET' }),
  ledger: (limit = 50) =>
    request<ListResult<LedgerItem>>({ url: '/api/user/billing/ledger', method: 'GET', params: { limit } }),
  usage: (limit = 50) =>
    request<ListResult<UsageItem>>({ url: '/api/user/billing/usage', method: 'GET', params: { limit } }),
  pricing: (groupId?: number | string | null) =>
    request<ListResult<PriceItem>>({
      url: '/api/user/pricing',
      method: 'GET',
      ...(groupId ? { params: { group_id: groupId } } : {}),
    }),
  pricingGroups: () =>
    request<{ items?: PricingGroup[]; current_group_id?: number | null }>({
      url: '/api/user/pricing/groups',
      method: 'GET',
    }),
  selectPricingGroup: (groupId: number | string) =>
    request<{ group?: PricingGroup }>({
      url: '/api/user/pricing/group',
      method: 'POST',
      data: { group_id: Number(groupId) },
    }),
  plans: () => request<ListResult<PortalPlan>>({ url: '/api/user/plans', method: 'GET' }),
  subscribe: (planId: number | string) =>
    request<SubscribeResult>({
      url: `/api/user/plans/${encodeURIComponent(String(planId))}/subscribe`,
      method: 'POST',
    }),
  subscribeWithSecurity: (planId: number | string, secondaryToken?: string) =>
    request<SubscribeResult>({
      url: `/api/user/plans/${encodeURIComponent(String(planId))}/subscribe`,
      method: 'POST',
      ...(secondaryToken ? { headers: { 'X-Secondary-Token': secondaryToken } } : {}),
    }),
  topup: (amountCents: number, channel = '') =>
    request<TopupResult>({
      url: '/api/user/wallet/topup',
      method: 'POST',
      data: { amount_cents: amountCents, ...(channel ? { channel } : {}) },
    }),
  paymentOptions: () =>
    request<WalletPaymentOptions>({ url: '/api/user/wallet/payment-options', method: 'GET' }),
  orders: (limit = 20) =>
    request<ListResult<RechargeOrder>>({
      url: '/api/user/wallet/orders',
      method: 'GET',
      params: { limit },
    }),
}

export const keysApi = {
  list: () => request<ListResult<ApiKeyItem>>({ url: '/api/user/keys', method: 'GET' }),
  create: (
    input: string | {
      name: string
      image_daily_limit?: number
      image_monthly_limit?: number
      model_limits?: string[]
      expires_at?: string | null
      quota_cents?: number
      allowed_ips?: string[] | string
    },
    secondaryToken?: string,
  ) =>
    request<{ item?: ApiKeyItem; raw_key?: string }>({
      url: '/api/user/keys',
      method: 'POST',
      data: typeof input === 'string' ? { name: input } : input,
      ...(secondaryToken ? { headers: { 'X-Secondary-Token': secondaryToken } } : {}),
    }),
  update: (id: string, data: {
    name?: string
    enabled?: boolean
    image_daily_limit?: number
    image_monthly_limit?: number
    model_limits?: string[]
    expires_at?: string | null
    quota_cents?: number
    allowed_ips?: string[] | string
  }) =>
    request<{ item?: ApiKeyItem } | ApiKeyItem>({
      url: `/api/user/keys/${encodeURIComponent(id)}`,
      method: 'PATCH',
      data,
    }),
  remove: (id: string, secondaryToken?: string) =>
    request<{ deleted_id?: string }>({
      url: `/api/user/keys/${encodeURIComponent(id)}`,
      method: 'DELETE',
      ...(secondaryToken ? { headers: { 'X-Secondary-Token': secondaryToken } } : {}),
    }),
}

export const securityApi = {
  status: () => request<SecurityStatus>({ url: '/api/user/security/status', method: 'GET' }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<{ changed?: boolean; revoked_sessions?: number }>({
      url: '/api/user/security/password',
      method: 'POST',
      data: { current_password: currentPassword, new_password: newPassword },
    }),
  setSecondaryPassword: (data: {
    login_password: string
    new_password: string
    current_password?: string
  }) =>
    request<SecurityStatus>({
      url: '/api/user/security/secondary-password',
      method: 'POST',
      data,
    }),
  disableSecondaryPassword: (data: { login_password: string; current_password: string }) =>
    request<SecurityStatus>({
      url: '/api/user/security/secondary-password/disable',
      method: 'POST',
      data,
    }),
  verifySecondaryPassword: (password: string) =>
    request<{ token: string; expires_in: number }>({
      url: '/api/user/security/verify',
      method: 'POST',
      data: { password },
    }),
  sessions: () =>
    request<{ items?: LoginSession[] }>({ url: '/api/user/security/sessions', method: 'GET' }),
  revokeOtherSessions: () =>
    request<{ revoked?: number }>({
      url: '/api/user/security/sessions/revoke-others',
      method: 'POST',
    }),
  revokeSession: (sessionId: string) =>
    request<{ revoked?: boolean }>({
      url: `/api/user/security/sessions/${encodeURIComponent(sessionId)}/revoke`,
      method: 'POST',
    }),
  twoFactorStatus: () =>
    request<TwoFactorStatus>({ url: '/api/user/security/two-factor', method: 'GET' }),
  beginTwoFactorSetup: () =>
    request<TwoFactorSetup>({ url: '/api/user/security/two-factor/setup', method: 'POST' }),
  enableTwoFactor: (code: string) =>
    request<TwoFactorStatus>({
      url: '/api/user/security/two-factor/enable',
      method: 'POST',
      data: { code },
    }),
  disableTwoFactor: (loginPassword: string) =>
    request<TwoFactorStatus>({
      url: '/api/user/security/two-factor/disable',
      method: 'POST',
      data: { login_password: loginPassword },
    }),
  passkeys: () =>
    request<{ items?: PasskeyItem[] }>({ url: '/api/user/security/passkeys', method: 'GET' }),
  passkeyRegistrationOptions: () =>
    request<PasskeyRegistrationOptions>({
      url: '/api/user/security/passkeys/options',
      method: 'POST',
    }),
  registerPasskey: (challengeToken: string, credential: Record<string, unknown>, label: string) =>
    request<{ item?: PasskeyItem }>({
      url: '/api/user/security/passkeys/verify',
      method: 'POST',
      data: { challenge_token: challengeToken, credential, label },
    }),
  deletePasskey: (passkeyId: number) =>
    request<{ deleted?: boolean }>({
      url: `/api/user/security/passkeys/${passkeyId}`,
      method: 'DELETE',
    }),
}

export const growthApi = {
  announcements: () =>
    request<ListResult<PortalAnnouncement>>({ url: '/api/user/announcements', method: 'GET' }),
  redeem: (code: string) =>
    request<{ amount_cents: number; balance_cents: number }>({
      url: '/api/user/redemptions/redeem',
      method: 'POST',
      data: { code },
    }),
  checkinStatus: () => request<CheckinStatus>({ url: '/api/user/checkin', method: 'GET' }),
  checkin: () => request<CheckinStatus>({ url: '/api/user/checkin', method: 'POST' }),
}

export const auditApi = {
  list: (limit = 100) =>
    request<{ items?: AuditLogItem[] }>({
      url: '/api/user/audit-logs',
      method: 'GET',
      params: { limit },
    }),
}

export const monitorApi = {
  load: (window: '15m' | '1h' | '24h' = '1h') =>
    request<PortalMonitorData>({ url: '/api/user/monitor', method: 'GET', params: { window } }),
}

function responseHeader(headers: unknown, name: string): string {
  const source = headers as { get?: (key: string) => unknown; [key: string]: unknown } | null | undefined
  if (!source) return ''
  let value: unknown
  if (typeof source.get === 'function') {
    try { value = source.get(name) } catch { value = undefined }
  }
  if (value === undefined || value === null) value = source[name] ?? source[name.toLowerCase()]
  if (Array.isArray(value)) return String(value[0] ?? '')
  return value === undefined || value === null ? '' : String(value)
}

/** Read a download filename from either `filename=` or RFC 5987 `filename*=`. */
export function filenameFromContentDisposition(value: unknown): string {
  if (typeof value !== 'string' || !value) return ''
  const star = value.match(/filename\*\s*=\s*([^;]+)/i)
  if (star) {
    const raw = star[1].trim().replace(/^["']|["']$/g, '')
    const encoded = raw.includes("''") ? raw.slice(raw.indexOf("''") + 2) : raw
    let decoded = encoded
    try { decoded = decodeURIComponent(encoded) } catch { /* keep the raw header text */ }
    const cleaned = decoded.replace(/[\r\n"]/g, '').replace(/[\\/]/g, '_').trim()
    if (cleaned) return cleaned
  }
  const quoted = value.match(/filename\s*=\s*"((?:\\.|[^"\\])*)"/i)
  if (quoted) {
    const cleaned = quoted[1].replace(/\\(.)/g, '$1').replace(/[\r\n]/g, '').replace(/[\\/]/g, '_').trim()
    if (cleaned) return cleaned
  }
  const bare = value.match(/filename\s*=\s*([^;]+)/i)
  if (bare) {
    const cleaned = bare[1].trim().replace(/^["']|["']$/g, '').replace(/[\r\n]/g, '').replace(/[\\/]/g, '_').trim()
    if (cleaned) return cleaned
  }
  return ''
}

async function exportUserAssetsZip(ids: number[]): Promise<UserAssetExportResult> {
  try {
    const response = await http.post<Blob>('/api/user/assets/export', { ids }, {
      responseType: 'blob',
      timeout: 120000,
      headers: { Accept: 'application/zip, application/json' },
    })
    if (!(response.data instanceof Blob)) throw new Error('导出响应格式异常')
    const filename = filenameFromContentDisposition(responseHeader(response.headers, 'content-disposition')) || 'user-assets.zip'
    const parsedCount = Number(responseHeader(response.headers, 'x-asset-count'))
    return {
      blob: response.data,
      filename,
      count: Number.isFinite(parsedCount) && parsedCount > 0 ? parsedCount : ids.length,
    }
  } catch (error) {
    // With responseType=blob an error body is also a Blob; decode its JSON so
    // errorMessage() can still show the backend's Chinese detail.
    if (axios.isAxiosError(error) && error.response && error.response.data instanceof Blob) {
      try {
        const text = await error.response.data.text()
        if (text) error.response.data = JSON.parse(text)
      } catch { /* keep the original blob for non-JSON error pages */ }
    }
    throw error
  }
}

export const assetsApi = {
  list: (params: { limit?: number; offset?: number; source?: string; search?: string } = {}) =>
    request<UserAssetListResponse>({ url: '/api/user/assets', method: 'GET', params }),
  create: (payload: UserAssetCreateInput) =>
    request<UserAssetCreateResponse>({ url: '/api/user/assets', method: 'POST', data: payload }),
  remove: (assetId: number) =>
    request<UserAssetDeleteResponse>({ url: `/api/user/assets/${assetId}`, method: 'DELETE' }),
  exportZip: (ids: number[]) => exportUserAssetsZip(ids),
}

export const creativeStateApi = {
  get: (namespace: CreativeStateNamespace) =>
    request<CreativeStatePayload>({
      url: `/api/user/creative/state/${namespace}`,
      method: 'GET',
      timeout: 120_000,
    }),
  put: (namespace: CreativeStateNamespace, state: unknown, baseRevision?: number | null) =>
    request<CreativeStateSaveResult>({
      url: `/api/user/creative/state/${namespace}`,
      method: 'PUT',
      data: baseRevision === undefined ? { state } : { state, base_revision: baseRevision },
      timeout: 120_000,
    }),
  delete: (namespace: CreativeStateNamespace) =>
    request<CreativeStateDeleteResult>({
      url: `/api/user/creative/state/${namespace}`,
      method: 'DELETE',
    }),
  list: () => request<CreativeStateListResult>({ url: '/api/user/creative/state', method: 'GET' }),
}

export function creativeStateConflictData(error: unknown): CreativeStateConflictData | null {
  if (errorStatus(error) !== 409 || errorCode(error) !== 'state_conflict') return null
  if (!axios.isAxiosError(error)) return null
  const detail = asRecord(asRecord(error.response?.data)?.detail)
  const current = asRecord(detail?.current)
  if (!current) return null
  const revision = Number(current.revision)
  return {
    revision: Number.isFinite(revision) ? revision : 0,
    state: current.state,
    updated_at: typeof current.updated_at === 'string' ? current.updated_at : '',
  }
}

export type WalletSnapshot = WalletInfo

const CODE_TEXT: Record<string, string> = {
  invalid_credentials: '邮箱或密码不正确',
  invalid_password: '邮箱或密码不正确',
  invalid_email: '请输入有效的邮箱地址',
  email_exists: '该邮箱已注册，请直接登录或找回密码',
  email_taken: '该邮箱已注册，请直接登录或找回密码',
  registration_disabled: '注册暂未开放',
  registration_closed: '注册暂未开放',
  password_too_short: '密码长度不符合要求',
  password_too_long: '密码长度超出限制',
  weak_password: '密码强度不足，请增加长度或复杂度',
  email_not_verified: '邮箱尚未验证，请先完成邮箱验证后再登录',
  account_disabled: '账号已停用，请联系站点管理员',
  user_disabled: '账号已停用，请联系站点管理员',
  csrf_invalid: '登录状态校验失败，请刷新页面后重试',
  invalid_csrf: '登录状态校验失败，请刷新页面后重试',
  unauthorized: '登录状态已失效，请重新登录',
  not_authenticated: '请先登录',
  payment_disabled: '在线支付暂未开通，请联系站点管理员处理充值',
  insufficient_balance: '钱包余额不足，请先充值',
  plan_not_found: '套餐不存在或已下架',
  not_found: '数据不存在或已被删除',
  too_many_requests: '操作过于频繁，请稍后再试',
  rate_limited: '操作过于频繁，请稍后再试',
  invalid_amount: '充值金额不合法，请检查后重试',
  amount_invalid: '充值金额不合法，请检查后重试',
  payment_failed: '支付订单创建失败，请稍后重试',
  key_not_found: '密钥不存在或已被删除',
  secondary_password_required: '请先完成二级密码验证',
  captcha_failed: '请先完成行为验证',
  unsupported_model: '当前模型不支持该操作，请更换模型后重试',
  model_endpoint_mismatch: '所选模型与当前接口不匹配，请更换模型后重试',
  insufficient_quota: '额度不足，请检查套餐或钱包余额后重试',
  server_busy: '服务繁忙，请稍后重试',
  upstream_error: '上游请求失败，请稍后重试',
  upstream_rate_limited: '上游服务限流，请稍后重试',
  upstream_unavailable: '上游服务暂不可用，请稍后重试',
  upstream_connection_timeout: '上游连接超时，请稍后重试',
  content_policy_violation: '内容安全策略拒绝，请调整输入后重试',
  image_quota_exhausted: '图片额度已用尽，请稍后重试',
  invalid_asset: '资产参数不正确，请检查后重试',
  asset_error: '资产操作失败，请稍后重试',
  asset_not_found: '资产不存在或已被删除',
  unsupported_asset_type: '不支持的资产类型',
  asset_too_large: '图片过大，超出资产库大小限制',
  asset_quota_exceeded: '资产存储空间不足，请先删除部分资产后重试',
  asset_export_limit_exceeded: '批量导出超出限制，请减少选择后重试',
  state_conflict: '另一设备已更新，请刷新/合并',
  state_too_large: '云端数据过大，无法保存',
  invalid_state: '云端数据格式无效',
  invalid_namespace: '不支持的云端数据类型',
  task_cancelled: '已停止等待，任务仍在后台运行，可在任务历史查看',
  task_not_found: '任务不存在或已被删除',
  task_not_retryable: '只有失败的任务可以重试',
  task_interrupted: '服务重启，任务中断，可重试',
  task_worker_failed: '任务执行异常，请稍后重试',
  task_invalid_result: '任务返回结果格式异常，请稍后重试',
  task_request_too_large: '任务请求过大，请精简提示词后重试',
  invalid_task_status: '任务状态筛选无效',
  invalid_pagination: '分页参数无效',
  no_available_account: '暂无可用账号，请稍后重试',
  invalid_api_key: 'API 密钥无效或已失效',
  permission_denied: '当前操作没有权限',
  rate_limit_exceeded: '请求过于频繁，请稍后重试',
  invalid_request_error: '请求参数不正确，请检查后重试',
  authentication_error: '认证失败，请重新登录或检查密钥',
  permission_error: '当前操作没有权限',
  rate_limit_error: '请求过于频繁，请稍后重试',
  server_error: '服务器暂时不可用，请稍后重试',
}

const ERROR_MESSAGE_LIMIT = 200
const OPENAI_GENERIC_MESSAGES = new Set(['request failed', 'bad request', 'error', 'internal server error'])

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function cleanErrorMessage(value: unknown): string {
  if (typeof value !== 'string') return ''
  const text = value
    .replace(/\s+/g, ' ')
    .replace(/\b(?:sk|pk|rk|ak)-[A-Za-z0-9_-]{12,}\b/g, '[已隐藏密钥]')
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]{12,}=*/gi, 'Bearer [已隐藏]')
    .replace(/\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b/g, '[已隐藏令牌]')
    .trim()
  if (!text) return ''
  if (text.length <= ERROR_MESSAGE_LIMIT) return text
  return `${text.slice(0, ERROR_MESSAGE_LIMIT - 1).trimEnd()}…`
}

/**
 * OpenAI-compatible error body: `{ error: { message, type, code } }`.
 * Only the short human message and the code/type identifier are kept — the
 * rest of the upstream body is never surfaced to the user.
 */
function readOpenAIError(value: unknown): { code: string; message: string } | null {
  const record = asRecord(value)
  if (!record) return null
  const code = typeof record.code === 'string' ? record.code.trim() : ''
  const type = typeof record.type === 'string' ? record.type.trim() : ''
  const message = cleanErrorMessage(record.message)
  if (!message && !code && !type) return null
  return { code: code || type, message }
}

function readError(error: unknown): { status: number; code: string; message: string; structured: boolean } {
  if (axios.isAxiosError(error)) {
    const status = error.response?.status ?? 0
    const data = asRecord(error.response?.data)
    const detail = data?.detail
    const detailRecord = asRecord(detail)
    let code = ''
    let message = ''
    let structured = false
    if (detailRecord) {
      if (typeof detailRecord.error === 'string') {
        const raw = detailRecord.error.trim()
        // The backend uses `detail.error` both for machine codes and for
        // short Chinese messages. Only the former belongs in CODE_TEXT.
        if (/^[a-z0-9_.-]+$/i.test(raw)) code = raw
        else if (raw) message = raw
      }
      if (typeof detailRecord.code === 'string' && !code) code = detailRecord.code
      if (typeof detailRecord.message === 'string' && detailRecord.message.trim()) message = detailRecord.message
    } else if (typeof detail === 'string') {
      if (/^[a-z0-9_.-]+$/i.test(detail) && detail.length < 64) code = detail
      else message = detail
    } else if (Array.isArray(detail)) {
      const first = asRecord(detail[0])
      if (first && typeof first.msg === 'string') message = first.msg
    }
    // OpenAI-style `{ error: { message, type, code } }` (also tolerates the
    // same object nested under `detail.error`). Existing `detail` handling
    // above keeps precedence when it already produced a code or message.
    if (!message || !code) {
      for (const source of [detailRecord?.error, data?.error]) {
        const structuredError = readOpenAIError(source)
        if (!structuredError) continue
        if (!message && structuredError.message) {
          message = structuredError.message
          structured = true
        }
        if (!code && structuredError.code) code = structuredError.code
        if (message && code) break
      }
    }
    if (!code && !message && typeof data?.error === 'string') {
      const raw = data.error.trim()
      if (/^[a-z0-9_.-]+$/i.test(raw)) code = raw
      else message = raw
    }
    if (!code && typeof data?.code === 'string') code = data.code
    if (!message && typeof data?.message === 'string' && data.message.trim()) message = data.message
    return { status, code, message, structured }
  }
  if (error instanceof Error) {
    const record = error as unknown as Record<string, unknown>
    const code = typeof record.code === 'string' ? record.code.trim() : ''
    return { status: 0, code, message: error.message || '', structured: false }
  }
  return { status: 0, code: '', message: '', structured: false }
}

export function errorStatus(error: unknown): number {
  return readError(error).status
}

export function errorCode(error: unknown): string {
  return readError(error).code
}

export function errorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof WorkshopTaskError && error.message) return error.message
  const { status, code, message, structured } = readError(error)
  if (
    structured &&
    message &&
    !OPENAI_GENERIC_MESSAGES.has(message.toLowerCase())
  ) {
    return message
  }
  if (code && CODE_TEXT[code]) return CODE_TEXT[code]
  if (message && /[\u3400-\u9fff]/.test(message)) return message.trim()
  if (status === 0) return '无法连接服务器，请检查网络后重试'
  if (status === 401) return '登录状态已失效，请重新登录'
  if (status === 402) return '钱包余额不足，请先充值'
  if (status === 403) return '当前操作没有权限'
  if (status === 404) return '请求的内容不存在或暂未开放'
  if (status === 405) return '当前操作暂未开放'
  if (status === 409) return '数据已发生变化，请刷新后重试'
  if (status === 413) return '请求内容过大或一次选择过多，请减少后重试'
  if (status === 422) return '提交的信息不符合要求，请检查后重试'
  if (status === 429) return '操作过于频繁，请稍后再试'
  if (status >= 500) return '服务器暂时不可用，请稍后重试'
  return fallback
}

export function isUnauthorizedError(error: unknown): boolean {
  return readError(error).status === 401
}

export function isMissingEndpointError(error: unknown): boolean {
  const status = readError(error).status
  return status === 404 || status === 405
}

export function isSecondaryPasswordRequired(error: unknown): boolean {
  return readError(error).code === 'secondary_password_required'
}

/**
 * Run a sensitive call; when the account has a secondary password, verify it
 * and retry once with the one-shot X-Secondary-Token header.  The prompt is
 * only shown for users who explicitly turned on the extra password.
 */
export async function withSecondaryVerification<T>(
  action: (token?: string) => Promise<T>,
): Promise<T> {
  try {
    return await action()
  } catch (err) {
    if (!isSecondaryPasswordRequired(err)) throw err
    const password = window.prompt('此操作需要二级密码，请输入二级密码：')
    if (!password) throw new Error('已取消二级密码验证')
    const verified = await securityApi.verifySecondaryPassword(password)
    return await action(verified.token)
  }
}
