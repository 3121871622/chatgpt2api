import apiClient from './client'
import { modelsApi } from './models'
import type { CallDetail, CallSummary, SystemLogsResponse } from './logs'

// Admin API for the user center (1.9.89). Shapes follow
// migration_20261220/user_center_contract.md; list responses are normalized so
// a plain array and `{ items: [...] }` are both accepted.
export type PriceUnit = 'token' | 'image' | 'video' | 'video_second'

export interface AdminPortalUser {
  id: string
  email: string
  display_name?: string
  group_id?: number | null
  group_name?: string
  status?: string
  balance_cents?: number
  created_at?: string
  last_login_at?: string
}

export interface AdminUserListResult {
  items: AdminPortalUser[]
  total: number
}

export interface AdminUserListParams {
  query?: string
  limit?: number
  offset?: number
}

export interface AdminUserUpdatePayload {
  display_name?: string
  group_id?: number | null
  status?: string
}

export interface AdminWalletAdjustPayload {
  amount_cents: number
  note: string
}

export interface AdminUserGroup {
  id: number
  code: string
  name: string
  description?: string
  multiplier_bp?: number
  allowed_models?: string[] | string | null
  enabled?: boolean
  is_default?: boolean
  created_at?: string
  updated_at?: string
  user_count?: number
}

export interface AdminUserGroupPayload {
  code: string
  name: string
  description?: string
  multiplier_bp?: number
  allowed_models?: string[]
}

export interface AdminModelPrice {
  model: string
  unit: PriceUnit
  price_cents: number
  enabled: boolean
  note?: string
  updated_at?: string
}

export interface AdminModelPricePayload {
  unit: PriceUnit
  price_cents: number
  enabled: boolean
  note?: string
}

export type ModelPriceSyncSource = 'litellm' | 'models.dev'

/** GET /api/admin/model-price-sync/settings (2.8.20). */
export interface AdminModelPriceSyncSourceSetting {
  url: string
  note?: string
}

export interface AdminModelPriceSyncSettings {
  fx_rate: number
  fx_rate_source?: string
  markup_bp: number
  markup_bp_source?: string
  sources: Record<string, AdminModelPriceSyncSourceSetting>
  timeout_seconds?: number
  max_bytes?: number
  cache_ttl_seconds?: number
  run_ttl_seconds?: number
  aliases?: Record<string, string>
}

export interface AdminModelPriceSyncPreviewPayload {
  source: ModelPriceSyncSource
  refresh?: boolean
  fx_rate?: number
  markup_bp?: number
}

export interface AdminModelPriceSyncFlags {
  free?: boolean
  tiered?: boolean
  deprecated?: boolean
}

export interface AdminModelPriceSyncCurrent {
  exists?: boolean
  has_profile?: boolean
  unit?: PriceUnit | string
  price_cents?: number
  enabled?: boolean
  updated_at?: string
  description?: string
  context_length?: string
  kind?: string
}

export interface AdminModelPriceSyncSuggested {
  unit?: PriceUnit | string
  price_cents?: number
  usd?: number
  usd_basis?: string
  description?: string
  input_usd_per_1m?: number | null
  output_usd_per_1m?: number | null
  context_length?: number | string | null
  kind?: string
  capabilities?: Record<string, unknown>
}

export interface AdminModelPriceSyncItem {
  model: string
  source: string
  source_model_id?: string
  source_provider?: string
  match_type?: string
  confidence?: string
  manual_locked?: boolean
  manual_price_conflict?: boolean
  manual_profile_conflict?: boolean
  conflict_fields?: string[]
  current?: AdminModelPriceSyncCurrent
  suggested?: AdminModelPriceSyncSuggested
  reason?: string
  warnings?: string[]
  flags?: AdminModelPriceSyncFlags
  source_url?: string
  deprecation_date?: string
  provider?: string
  mode?: string
  alternatives?: string[]
  source_updated_at?: string
}

export interface AdminModelPriceSyncSummary {
  local_models?: number
  matched?: number
  unmatched_local?: number
  manual_locked?: number
  manual_conflicts?: number
  tiered?: number
  free?: number
  deprecated?: number
  with_description?: number
  with_context_length?: number
  source?: string
}

export interface AdminModelPriceSyncPreview {
  run_id: string
  source: string
  source_url?: string
  source_sha256?: string
  source_updated_at?: string
  source_updated_at_estimated?: boolean
  fetched_at?: string
  fx_rate?: number
  markup_bp?: number
  fx_rate_source?: string
  markup_bp_source?: string
  summary?: AdminModelPriceSyncSummary
  items?: AdminModelPriceSyncItem[]
  unmatched_local?: string[]
}

export interface AdminModelPriceSyncApplyPayload {
  run_id: string
  models: string[]
  confirm: boolean
  override_manual: boolean
}

export interface AdminModelPriceSyncSkippedItem {
  model: string
  reason?: string
}

export interface AdminModelPriceSyncFailedItem {
  model: string
  error?: string
}

export interface AdminModelPriceSyncApplyResult {
  run_id?: string
  source?: string
  fx_rate?: number
  markup_bp?: number
  applied?: Array<{ model: string; before?: unknown; after?: unknown }>
  applied_count?: number
  skipped?: AdminModelPriceSyncSkippedItem[]
  skipped_count?: number
  already_applied?: string[]
  already_applied_count?: number
  failed?: AdminModelPriceSyncFailedItem[]
  failed_count?: number
  actor?: string
  message?: string
}

export interface AdminPlan {
  id: number
  code: string
  name: string
  description?: string
  price_cents: number
  duration_days: number
  discount_bp?: number
  included_cents?: number
  enabled?: boolean
  created_at?: string
  updated_at?: string
}

export interface AdminPlanPayload {
  code: string
  name: string
  description?: string
  price_cents: number
  duration_days: number
  discount_bp?: number
  included_cents?: number
}

export interface AdminRechargeOrder {
  id: string | number
  user_id?: string
  user_email?: string
  kind?: string
  plan_id?: number | null
  amount_cents?: number
  status?: string
  provider?: string
  provider_order?: string
  provider_trade_no?: string
  pay_url?: string
  created_at?: string
  paid_at?: string
  expires_at?: string
}

export interface AdminRechargeOrderListResult {
  items: AdminRechargeOrder[]
  total: number
}

export interface AdminPortalSettings {
  enabled: boolean
  path: string
  registration_enabled: boolean
  email_verification_required?: boolean
  email_domain_restriction_enabled?: boolean
  email_domain_whitelist?: string[]
  email_alias_restriction_enabled?: boolean
  password_min_length?: number
  session_ttl_hours?: number
  checkin_enabled?: boolean
  checkin_reward_min_cents?: number
  checkin_reward_max_cents?: number
  invite_enabled?: boolean
  invite_reward_inviter_cents?: number
  invite_reward_invitee_cents?: number
  updated_at?: string
  conflict_with_admin_path?: boolean
}

export interface AdminPortalSettingsPayload {
  enabled: boolean
  path: string
  registration_enabled: boolean
  email_verification_required?: boolean
  email_domain_restriction_enabled?: boolean
  email_domain_whitelist?: string[]
  email_alias_restriction_enabled?: boolean
  password_min_length?: number
  session_ttl_hours?: number
  checkin_enabled?: boolean
  checkin_reward_min_cents?: number
  checkin_reward_max_cents?: number
  invite_enabled?: boolean
  invite_reward_inviter_cents?: number
  invite_reward_invitee_cents?: number
}

// --- payment (epay) settings ------------------------------------------------
export type AdminPaymentMode = 'disabled' | 'manual' | 'epay'

export interface AdminPaymentSettings {
  enabled: boolean
  mode: AdminPaymentMode | string
  gateway_url: string
  pid: string
  merchant_key?: string
  merchant_key_masked?: string
  has_key: boolean
  notify_url: string
  return_url: string
  channels: string[]
  default_channel: string
  min_amount_cents: number
  min_amount?: string
  amount_options_cents: number[]
  sign_type: string
  ready: boolean
  available: boolean
  missing: string[]
  env_overrides: string[]
  updated_at?: string
}

export interface AdminPaymentSettingsPayload {
  enabled: boolean
  mode: string
  gateway_url: string
  pid: string
  merchant_key?: string
  notify_url: string
  return_url: string
  channels: string[]
  default_channel: string
  min_amount_cents: number
  amount_options_cents: number[]
  sign_type: string
}

// --- email (SMTP) notification settings ------------------------------------
export interface AdminEmailSettings {
  enabled: boolean
  smtp_host: string
  smtp_port: number
  use_ssl: boolean
  starttls: boolean
  username: string
  from_email: string
  from_name: string
  base_url: string
  has_password: boolean
  configured: boolean
  ready: boolean
  missing: string[]
  updated_at?: string
}

export interface AdminEmailSettingsPayload {
  enabled: boolean
  smtp_host: string
  smtp_port: number
  use_ssl: boolean
  starttls: boolean
  username: string
  password?: string
  from_email: string
  from_name: string
  base_url: string
}

export interface AdminEmailTestResult {
  ok: boolean
  to: string
  subject: string
  message_id: string
  message: string
}

// --- admin user detail (read-only drawer) ----------------------------------
export interface AdminUserSubscription {
  id: number
  plan_id?: number
  plan_name?: string
  status?: string
  started_at?: string
  expires_at?: string
}

export interface AdminUserGroupRef {
  id: number
  code?: string
  name?: string
  multiplier_bp?: number
}

export interface AdminUserDetailKey {
  id: string
  name?: string
  enabled?: boolean
  created_at?: string
  last_used_at?: string
  expires_at?: string
  key_prefix?: string
  key_available?: boolean
}

export interface AdminUserLedgerEntry {
  id: number
  user_id?: string
  kind: string
  amount_cents?: number
  balance_after_cents?: number
  description?: string
  ref_type?: string
  ref_id?: string
  created_at?: string
}

export interface AdminUserBillingRecord {
  id: number
  call_id?: string
  user_id?: string
  endpoint?: string
  model?: string
  unit?: string
  quantity?: number
  unit_price_cents?: number
  amount_cents?: number
  status?: string
  description?: string
  created_at?: string
}

export interface AdminUserDetailUser extends AdminPortalUser {
  email_verified_at?: string
}

export interface AdminUserDetail {
  user: AdminUserDetailUser
  wallet: { balance_cents: number; held_cents: number }
  plan: AdminPlan | null
  subscription: AdminUserSubscription | null
  group: AdminUserGroupRef | null
  keys: AdminUserDetailKey[]
  ledger: AdminUserLedgerEntry[]
  usage: AdminUserBillingRecord[]
  usage_summary: { calls_30d: number; spent_cents_30d: number }
  orders: AdminRechargeOrder[]
}

export interface AdminGroupSpecialRate {
  id?: number
  group_id: number
  model: string
  multiplier_bp: number
  multiplier?: number
  created_at?: string
  updated_at?: string
}

export interface AdminRedemptionCode {
  id: number
  code: string
  name: string
  amount_cents: number
  enabled: boolean
  used: boolean
  used_by_user_id?: string
  used_by_email?: string
  used_at?: string
  expires_at?: string
  created_at?: string
  updated_at?: string
}

export interface AdminUserRateOverride {
  user_id: string
  email?: string
  display_name?: string
  multiplier_bp: number
  multiplier?: number
  updated_at?: string
}

export interface AdminGroupTopupRate {
  group_id: number
  group_code?: string
  group_name?: string
  multiplier_bp: number
  multiplier?: number
  is_custom?: boolean
}

export interface AdminAnnouncement {
  id: number
  title: string
  body: string
  tone: string
  enabled: boolean
  pinned: boolean
  starts_at?: string
  expires_at?: string
  created_at?: string
  updated_at?: string
}

export interface AdminAuditLog {
  id: number
  actor_id?: string
  actor_label?: string
  action?: string
  target_type?: string
  target_id?: string
  summary?: string
  detail?: unknown
  ip?: string
  created_at?: string
}

export type AdminUserLogItem = CallSummary & {
  user_id?: string
  user_email?: string
  billing?: AdminUserBilling | null
}

export type AdminUserBilling = {
  amount_cents: number
  net_amount_cents: number
  unit: string
  quantity: number
  unit_price_cents: number
  billing_status: string
  description: string
  created_at: string
}

export type AdminUserBillingStats = {
  billing_rows: number
  billing_users: number
  billed_calls: number
  free_calls: number
  refund_events: number
  gross_consumption_cents: number
  refund_cents: number
  net_revenue_cents: number
  recharge_paid_cents: number
  cost_cents: number | null
  gross_profit_cents: number | null
}

export type AdminUserLogDetail = CallDetail & {
  user_id?: string
  user_email?: string
}

export type AdminUserLogsResponse = Omit<SystemLogsResponse, 'items'> & {
  items: AdminUserLogItem[]
  billing_stats?: AdminUserBillingStats
  today_billing_stats?: AdminUserBillingStats
}

export type AdminUserLogParams = {
  type?: string
  start_date?: string
  end_date?: string
  status?: string
  endpoint?: string
  model?: string
  account?: string
  conversation_id?: string
  search?: string
  user_id?: string
  limit?: number
  offset?: number
  include_facets?: boolean
  facet_limit?: number
}

export interface ModelSizeOption {
  value: string
  label: string
}

export interface ModelCapabilities {
  size_options: ModelSizeOption[]
  max_n: number
  supports_mask: boolean
  supports_stream: boolean
  output_formats: string[]
}

export interface AdminModelProfile {
  model: string
  display_name?: string
  vendor?: string
  description?: string
  tags?: string[]
  endpoint_types?: string[]
  context_length?: string
  kind?: string
  request_example?: string
  request_example_endpoint?: string
  request_parameters?: string
  sort_order?: number
  capabilities?: ModelCapabilities
  has_profile?: boolean
  updated_at?: string
}

export type AdminModelProfilePayload = Omit<AdminModelProfile, 'model' | 'has_profile' | 'updated_at'>

export interface AdminModelVendor {
  id: number
  name: string
  slug: string
  icon: string
  color: string
  description: string
  enabled: boolean
  sort_order: number
  model_count?: number
  models?: string[]
  created_at?: string
  updated_at?: string
}

export interface AdminReferralItem {
  id: number
  inviter: { id: string; email: string; display_name: string }
  invitee: { id: string; email: string; display_name: string }
  invite_code: string
  status: string
  reward_inviter_cents: number
  reward_invitee_cents: number
  created_at?: string
  rewarded_at?: string
}

export interface AdminReferralOverview {
  items: AdminReferralItem[]
  total: number
  limit: number
  offset: number
  stats: {
    invite_enabled: boolean
    reward_inviter_cents: number
    reward_invitee_cents: number
    total: number
    rewarded: number
    total_reward_inviter_cents: number
  }
}

export interface AdminWorkshopItem {
  id: number
  title: string
  type: 'image' | 'video' | string
  prompt: string
  description?: string
  cover_url?: string
  reference_image_urls?: string[]
  author?: string
  tags?: string[]
  category?: string
  model?: string
  size?: string
  params?: Record<string, unknown>
  image_mode?: 'generate' | 'edit' | string
  credit_url?: string
  status?: 'draft' | 'published' | 'hidden' | string
  sort_weight?: number
  source_id?: string
  source_name?: string
  prompt_item_id?: string
  created_at?: string
  updated_at?: string
  published_at?: string
}

export type AdminWorkshopItemPayload = Partial<Omit<AdminWorkshopItem, 'id' | 'created_at' | 'updated_at' | 'published_at' | 'source_id' | 'source_name' | 'prompt_item_id'>>

export interface AdminWorkshopImportResult {
  imported: number
  skipped: number
  total_prompts: number
}

export interface AdminModelPromotion {
  id: number
  name: string
  description?: string
  scope_type: 'model' | 'group' | string
  model?: string
  group_id?: number | null
  group_name?: string
  group_code?: string
  enabled: boolean
  starts_at?: string
  ends_at?: string
  active?: boolean
  created_at?: string
  updated_at?: string
}

export type AdminModelPromotionPayload = Omit<AdminModelPromotion, 'id' | 'group_name' | 'group_code' | 'active' | 'created_at' | 'updated_at'>

export interface AdminModelChannel {
  id: number
  name: string
  protocol: string
  protocol_label?: string
  capabilities: string[]
  groups: string[]
  base_url?: string
  api_key_configured?: boolean
  api_key_preview?: string
  models: string[]
  priority: number
  weight: number
  concurrency_limit: number
  timeout_seconds: number
  enabled: boolean
  remark?: string
  created_at?: string
  updated_at?: string
}

export type AdminModelChannelPayload = {
  name: string
  protocol: string
  capabilities: string[]
  groups: string[]
  base_url: string
  api_key?: string
  models: string[]
  priority: number
  weight: number
  concurrency_limit: number
  timeout_seconds: number
  enabled: boolean
  remark: string
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' ? value as Record<string, unknown> : null
}

/**
 * The contract wraps lists in `{ items }`; older endpoints in this repo return
 * a bare array. Read both (plus a couple of harmless aliases) so the UI still
 * works if the server uses a different envelope name.
 */
export function extractItems<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[]
  const record = asRecord(payload)
  if (!record) return []
  for (const key of ['items', 'data', 'list', 'rows', 'groups', 'plans', 'prices', 'orders', 'users']) {
    if (Array.isArray(record[key])) return record[key] as T[]
  }
  return []
}

function extractTotal(payload: unknown, fallback: number): number {
  const record = asRecord(payload)
  if (!record) return fallback
  const total = Number(record.total)
  return Number.isFinite(total) ? total : fallback
}

function asBoolean(value: unknown, fallback: boolean): boolean {
  if (typeof value === 'boolean') return value
  if (typeof value === 'number') return value !== 0
  if (typeof value === 'string') {
    const normalized = value.trim().toLowerCase()
    if (['true', '1', 'yes', 'on'].includes(normalized)) return true
    if (['false', '0', 'no', 'off', ''].includes(normalized)) return false
  }
  return fallback
}

function asFiniteNumber(value: unknown): number | undefined {
  if (value === null || value === undefined || value === '') return undefined
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function asText(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value
  if (value === null || value === undefined) return fallback
  return String(value)
}

function asStringArray(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(item => asText(item)).filter(Boolean)
  if (typeof value === 'string') {
    return value.split(/[\s,]+/).map(item => item.trim()).filter(Boolean)
  }
  return []
}

export function normalizePortalSettings(payload: unknown): AdminPortalSettings {
  const record = asRecord(payload) ?? {}
  const nested = asRecord(record.settings) ?? record
  return {
    enabled: asBoolean(nested.enabled, false),
    path: typeof nested.path === 'string' ? nested.path : '/user',
    registration_enabled: asBoolean(nested.registration_enabled, false),
    email_verification_required: typeof nested.email_verification_required === 'boolean'
      ? nested.email_verification_required
      : undefined,
    email_domain_restriction_enabled: asBoolean(nested.email_domain_restriction_enabled, false),
    email_domain_whitelist: asStringArray(nested.email_domain_whitelist),
    email_alias_restriction_enabled: asBoolean(nested.email_alias_restriction_enabled, false),
    password_min_length: asFiniteNumber(nested.password_min_length),
    session_ttl_hours: asFiniteNumber(nested.session_ttl_hours),
    checkin_enabled: asBoolean(nested.checkin_enabled, false),
    checkin_reward_min_cents: asFiniteNumber(nested.checkin_reward_min_cents),
    checkin_reward_max_cents: asFiniteNumber(nested.checkin_reward_max_cents),
    invite_enabled: asBoolean(nested.invite_enabled, false),
    invite_reward_inviter_cents: asFiniteNumber(nested.invite_reward_inviter_cents),
    invite_reward_invitee_cents: asFiniteNumber(nested.invite_reward_invitee_cents),
    updated_at: typeof nested.updated_at === 'string' ? nested.updated_at : undefined,
    conflict_with_admin_path: typeof nested.conflict_with_admin_path === 'boolean'
      ? nested.conflict_with_admin_path
      : undefined,
  }
}

export function normalizePaymentSettings(payload: unknown): AdminPaymentSettings {
  const record = asRecord(payload) ?? {}
  const hasKey = typeof record.has_key === 'boolean'
    ? record.has_key
    : Boolean(asText(record.merchant_key))
  const masked = asText(record.merchant_key_masked) || (hasKey ? asText(record.merchant_key) : '')
  const amountOptionsCents = (Array.isArray(record.amount_options_cents) ? record.amount_options_cents : [])
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0)
  return {
    enabled: asBoolean(record.enabled, false),
    mode: asText(record.mode, 'epay') || 'epay',
    gateway_url: asText(record.gateway_url),
    pid: asText(record.pid),
    merchant_key: hasKey ? asText(record.merchant_key) : '',
    merchant_key_masked: masked,
    has_key: hasKey,
    notify_url: asText(record.notify_url),
    return_url: asText(record.return_url),
    channels: asStringArray(record.channels),
    default_channel: asText(record.default_channel),
    min_amount_cents: asFiniteNumber(record.min_amount_cents) ?? 0,
    min_amount: record.min_amount === undefined ? undefined : asText(record.min_amount),
    amount_options_cents: amountOptionsCents,
    sign_type: asText(record.sign_type, 'MD5') || 'MD5',
    ready: asBoolean(record.ready, false),
    available: asBoolean(record.available, false),
    missing: asStringArray(record.missing),
    env_overrides: asStringArray(record.env_overrides),
    updated_at: asText(record.updated_at) || undefined,
  }
}

export function normalizeEmailSettings(payload: unknown): AdminEmailSettings {
  const record = asRecord(payload) ?? {}
  return {
    enabled: asBoolean(record.enabled, false),
    smtp_host: asText(record.smtp_host),
    smtp_port: asFiniteNumber(record.smtp_port) ?? 465,
    use_ssl: asBoolean(record.use_ssl, true),
    // The backend field is `starttls`; accept the older `use_starttls` alias too.
    starttls: asBoolean(record.starttls, asBoolean(record.use_starttls, false)),
    username: asText(record.username),
    from_email: asText(record.from_email),
    from_name: asText(record.from_name),
    base_url: asText(record.base_url),
    has_password: asBoolean(record.has_password, false),
    configured: asBoolean(record.configured, false),
    ready: asBoolean(record.ready, false),
    missing: asStringArray(record.missing),
    updated_at: asText(record.updated_at) || undefined,
  }
}

export function normalizeEmailTestResult(payload: unknown): AdminEmailTestResult {
  const record = asRecord(payload) ?? {}
  return {
    ok: asBoolean(record.ok, true),
    to: asText(record.to),
    subject: asText(record.subject),
    message_id: asText(record.message_id),
    message: asText(record.message, '测试邮件已发送，请检查收件箱（含垃圾邮件）'),
  }
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? value as T[] : []
}

export function normalizeUserDetail(payload: unknown): AdminUserDetail {
  const record = asRecord(payload) ?? {}
  const wallet = asRecord(record.wallet) ?? {}
  const usageSummary = asRecord(record.usage_summary) ?? {}
  return {
    user: (asRecord(record.user) ?? {}) as unknown as AdminUserDetailUser,
    wallet: {
      balance_cents: asFiniteNumber(wallet.balance_cents) ?? 0,
      held_cents: asFiniteNumber(wallet.held_cents) ?? 0,
    },
    plan: (asRecord(record.plan) as unknown as AdminPlan | null) ?? null,
    subscription: (asRecord(record.subscription) as unknown as AdminUserSubscription | null) ?? null,
    group: (asRecord(record.group) as unknown as AdminUserGroupRef | null) ?? null,
    keys: asArray<AdminUserDetailKey>(record.keys),
    ledger: asArray<AdminUserLedgerEntry>(record.ledger),
    usage: asArray<AdminUserBillingRecord>(record.usage),
    usage_summary: {
      calls_30d: asFiniteNumber(usageSummary.calls_30d) ?? 0,
      spent_cents_30d: asFiniteNumber(usageSummary.spent_cents_30d) ?? 0,
    },
    orders: asArray<AdminRechargeOrder>(record.orders),
  }
}

export const userCenterAdminApi = {
  async listUsers(params: AdminUserListParams = {}): Promise<AdminUserListResult> {
    const query = params.query?.trim() || undefined
    const payload = await apiClient.get<never, unknown>('/api/admin/users', {
      params: { query, limit: params.limit, offset: params.offset },
    })
    const items = extractItems<AdminPortalUser>(payload)
    return { items, total: extractTotal(payload, items.length) }
  },

  updateUser(userId: string, payload: AdminUserUpdatePayload) {
    return apiClient.patch<never, unknown>(`/api/admin/users/${encodeURIComponent(userId)}`, payload)
  },

  adjustUserWallet(userId: string, payload: AdminWalletAdjustPayload) {
    return apiClient.post<never, unknown>(`/api/admin/users/${encodeURIComponent(userId)}/wallet-adjust`, payload)
  },

  async listUserGroups(): Promise<AdminUserGroup[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/user-groups')
    return extractItems<AdminUserGroup>(payload)
  },

  createUserGroup(payload: AdminUserGroupPayload) {
    return apiClient.post<never, unknown>('/api/admin/user-groups', payload)
  },

  updateUserGroup(groupId: number, payload: Partial<AdminUserGroupPayload>) {
    return apiClient.patch<never, unknown>(`/api/admin/user-groups/${groupId}`, payload)
  },

  deleteUserGroup(groupId: number) {
    return apiClient.delete<never, unknown>(`/api/admin/user-groups/${groupId}`)
  },

  async listGroupSpecialRates(groupId?: number): Promise<AdminGroupSpecialRate[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/group-special-rates', {
      params: groupId == null ? undefined : { group_id: groupId },
    })
    return extractItems<AdminGroupSpecialRate>(payload).map(item => ({
      ...item,
      group_id: Number(item.group_id),
      multiplier_bp: Number(item.multiplier_bp ?? 10000),
    }))
  },

  setGroupSpecialRate(groupId: number, model: string, multiplier: number) {
    return apiClient.put<never, unknown>(
      `/api/admin/group-special-rates/${groupId}/${encodeURIComponent(model)}`,
      { multiplier },
    )
  },

  deleteGroupSpecialRate(groupId: number, model: string) {
    return apiClient.delete<never, unknown>(
      `/api/admin/group-special-rates/${groupId}/${encodeURIComponent(model)}`,
    )
  },

  async listModelPrices(): Promise<AdminModelPrice[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/model-prices')
    return extractItems<AdminModelPrice>(payload)
  },

  async saveModelPrice(model: string, payload: AdminModelPricePayload): Promise<AdminModelPrice> {
    const response = await apiClient.put<never, unknown>(
      `/api/admin/model-prices/${encodeURIComponent(model)}`, payload,
    )
    const record = asRecord(response) ?? {}
    return (asRecord(record.item) ?? record) as unknown as AdminModelPrice
  },

  seedDefaultModelPrices() {
    return apiClient.post<never, unknown>('/api/admin/model-prices/seed-defaults')
  },

  getModelPriceSyncSettings(): Promise<AdminModelPriceSyncSettings> {
    return apiClient.get<never, AdminModelPriceSyncSettings>('/api/admin/model-price-sync/settings')
  },

  previewModelPriceSync(payload: AdminModelPriceSyncPreviewPayload): Promise<AdminModelPriceSyncPreview> {
    return apiClient.post<never, AdminModelPriceSyncPreview>('/api/admin/model-price-sync/preview', payload)
  },

  applyModelPriceSync(payload: AdminModelPriceSyncApplyPayload): Promise<AdminModelPriceSyncApplyResult> {
    return apiClient.post<never, AdminModelPriceSyncApplyResult>('/api/admin/model-price-sync/apply', payload)
  },

  async listPlans(): Promise<AdminPlan[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/plans')
    return extractItems<AdminPlan>(payload)
  },

  createPlan(payload: AdminPlanPayload) {
    return apiClient.post<never, unknown>('/api/admin/plans', payload)
  },

  updatePlan(planId: number, payload: Partial<AdminPlanPayload>) {
    return apiClient.patch<never, unknown>(`/api/admin/plans/${planId}`, payload)
  },

  deletePlan(planId: number) {
    return apiClient.delete<never, unknown>(`/api/admin/plans/${planId}`)
  },

  async listRechargeOrders(params: { status?: string; limit?: number } = {}): Promise<AdminRechargeOrderListResult> {
    const payload = await apiClient.get<never, unknown>('/api/admin/recharge-orders', {
      params: { status: params.status?.trim() || undefined, limit: params.limit },
    })
    const items = extractItems<AdminRechargeOrder>(payload)
    return { items, total: extractTotal(payload, items.length) }
  },

  markRechargeOrderPaid(orderId: string | number) {
    return apiClient.post<never, unknown>(
      `/api/admin/recharge-orders/${encodeURIComponent(String(orderId))}/mark-paid`,
    )
  },

  async getPortalSettings(): Promise<AdminPortalSettings> {
    return normalizePortalSettings(await apiClient.get<never, unknown>('/api/admin/user-portal-settings'))
  },

  async savePortalSettings(payload: AdminPortalSettingsPayload): Promise<AdminPortalSettings> {
    return normalizePortalSettings(
      await apiClient.put<never, unknown>('/api/admin/user-portal-settings', payload),
    )
  },

  async getPaymentSettings(): Promise<AdminPaymentSettings> {
    return normalizePaymentSettings(await apiClient.get<never, unknown>('/api/admin/payment-settings'))
  },

  async savePaymentSettings(payload: AdminPaymentSettingsPayload): Promise<AdminPaymentSettings> {
    return normalizePaymentSettings(
      await apiClient.put<never, unknown>('/api/admin/payment-settings', payload),
    )
  },

  async getEmailSettings(): Promise<AdminEmailSettings> {
    return normalizeEmailSettings(await apiClient.get<never, unknown>('/api/admin/email-settings'))
  },

  async saveEmailSettings(payload: AdminEmailSettingsPayload): Promise<AdminEmailSettings> {
    return normalizeEmailSettings(
      await apiClient.put<never, unknown>('/api/admin/email-settings', payload),
    )
  },

  async testEmailSettings(to: string): Promise<AdminEmailTestResult> {
    const response = await apiClient.post<never, unknown>('/api/admin/email-settings/test', { to })
    return normalizeEmailTestResult(response)
  },

  async getUserDetail(userId: string): Promise<AdminUserDetail> {
    return normalizeUserDetail(
      await apiClient.get<never, unknown>(`/api/admin/users/${encodeURIComponent(userId)}/detail`),
    )
  },

  async getUserKeySecret(keyId: string): Promise<string> {
    const payload = await apiClient.get<never, unknown>(
      `/api/auth/users/${encodeURIComponent(keyId)}/secret`,
      { headers: { 'Cache-Control': 'no-store', Pragma: 'no-cache' } },
    )
    return asText((asRecord(payload) ?? {}).raw_key)
  },

  async listRedemptions(): Promise<AdminRedemptionCode[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/redemptions')
    return extractItems<AdminRedemptionCode>(payload)
  },

  async createRedemptions(payload: {
    amount_cents: number
    count: number
    name?: string
    expires_at?: string
    code?: string
  }): Promise<AdminRedemptionCode[]> {
    const response = await apiClient.post<never, unknown>('/api/admin/redemptions', payload)
    return extractItems<AdminRedemptionCode>(response)
  },

  setRedemptionEnabled(codeId: number, enabled: boolean) {
    return apiClient.post<never, unknown>(`/api/admin/redemptions/${codeId}/enabled`, { enabled })
  },

  deleteRedemption(codeId: number) {
    return apiClient.delete<never, unknown>(`/api/admin/redemptions/${codeId}`)
  },

  async listUserRateOverrides(): Promise<AdminUserRateOverride[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/user-rate-overrides')
    return extractItems<AdminUserRateOverride>(payload)
  },

  setUserRateOverride(userId: string, multiplier: number) {
    return apiClient.put<never, unknown>(
      `/api/admin/user-rate-overrides/${encodeURIComponent(userId)}`,
      { multiplier },
    )
  },

  deleteUserRateOverride(userId: string) {
    return apiClient.delete<never, unknown>(
      `/api/admin/user-rate-overrides/${encodeURIComponent(userId)}`,
    )
  },

  async listGroupTopupRates(): Promise<AdminGroupTopupRate[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/group-topup-rates')
    return extractItems<AdminGroupTopupRate>(payload)
  },

  setGroupTopupRate(groupId: number, multiplier: number) {
    return apiClient.put<never, unknown>(`/api/admin/group-topup-rates/${groupId}`, { multiplier })
  },

  deleteGroupTopupRate(groupId: number) {
    return apiClient.delete<never, unknown>(`/api/admin/group-topup-rates/${groupId}`)
  },

  async listAnnouncements(): Promise<AdminAnnouncement[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/announcements')
    return extractItems<AdminAnnouncement>(payload)
  },

  createAnnouncement(payload: Omit<AdminAnnouncement, 'id'>) {
    return apiClient.post<never, unknown>('/api/admin/announcements', payload)
  },

  updateAnnouncement(id: number, payload: Omit<AdminAnnouncement, 'id'>) {
    return apiClient.put<never, unknown>(`/api/admin/announcements/${id}`, payload)
  },

  deleteAnnouncement(id: number) {
    return apiClient.delete<never, unknown>(`/api/admin/announcements/${id}`)
  },

  async listAuditLogs(params: { query?: string; action?: string; limit?: number } = {}): Promise<AdminAuditLog[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/audit-logs', { params })
    return extractItems<AdminAuditLog>(payload)
  },

  async listUserLogs(params: AdminUserLogParams = {}): Promise<AdminUserLogsResponse> {
    const clean: Record<string, unknown> = {}
    const textKeys = [
      'type', 'start_date', 'end_date', 'status', 'endpoint', 'model',
      'account', 'conversation_id', 'search', 'user_id',
    ] as const
    for (const key of textKeys) {
      const value = params[key]?.trim()
      if (value) clean[key] = value
    }
    if (params.limit !== undefined) clean.limit = params.limit
    if (params.offset !== undefined) clean.offset = params.offset
    if (params.include_facets !== undefined) clean.include_facets = params.include_facets
    if (params.facet_limit !== undefined) clean.facet_limit = params.facet_limit
    return apiClient.get<never, AdminUserLogsResponse>('/api/admin/user-call-logs', { params: clean })
  },

  getUserLogDetail(id: string): Promise<AdminUserLogDetail> {
    return apiClient.get<never, AdminUserLogDetail>(`/api/logs/${encodeURIComponent(id)}`)
  },

  async getModelProfile(model: string): Promise<AdminModelProfile> {
    return apiClient.get<never, AdminModelProfile>(`/api/admin/model-profiles/${encodeURIComponent(model)}`)
  },

  async listModelProfiles(): Promise<AdminModelProfile[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/model-profiles')
    return extractItems<AdminModelProfile>(payload)
  },

  saveModelProfile(model: string, payload: Partial<AdminModelProfilePayload>): Promise<AdminModelProfile> {
    return apiClient.put<never, AdminModelProfile>(
      `/api/admin/model-profiles/${encodeURIComponent(model)}`, payload,
    )
  },

  resetModelProfile(model: string) {
    return apiClient.delete<never, unknown>(`/api/admin/model-profiles/${encodeURIComponent(model)}`)
  },

  async listModelVendors(): Promise<AdminModelVendor[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/model-vendors')
    return extractItems<AdminModelVendor>(payload)
  },

  createModelVendor(payload: Partial<AdminModelVendor>) {
    return apiClient.post<never, { item: AdminModelVendor }>('/api/admin/model-vendors', payload)
  },

  updateModelVendor(id: number, payload: Partial<AdminModelVendor>) {
    return apiClient.put<never, { item: AdminModelVendor }>(`/api/admin/model-vendors/${id}`, payload)
  },

  deleteModelVendor(id: number) {
    return apiClient.delete<never, unknown>(`/api/admin/model-vendors/${id}`)
  },

  listReferrals(params: { limit?: number; offset?: number; search?: string } = {}): Promise<AdminReferralOverview> {
    return apiClient.get<never, AdminReferralOverview>('/api/admin/referrals', { params })
  },

  async listWorkshopItems(): Promise<AdminWorkshopItem[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/workshop/items')
    return extractItems<AdminWorkshopItem>(payload)
  },

  createWorkshopItem(payload: AdminWorkshopItemPayload) {
    return apiClient.post<never, { item: AdminWorkshopItem }>('/api/admin/workshop/items', payload)
  },

  updateWorkshopItem(id: number, payload: AdminWorkshopItemPayload) {
    return apiClient.put<never, { item: AdminWorkshopItem }>(`/api/admin/workshop/items/${id}`, payload)
  },

  deleteWorkshopItem(id: number) {
    return apiClient.delete<never, unknown>(`/api/admin/workshop/items/${id}`)
  },

  importWorkshopPrompts(limit = 12): Promise<AdminWorkshopImportResult> {
    return apiClient.post<never, AdminWorkshopImportResult>('/api/admin/workshop/import-prompts', { limit })
  },

  async listPromotions(): Promise<AdminModelPromotion[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/promotions')
    return extractItems<AdminModelPromotion>(payload)
  },

  createPromotion(payload: AdminModelPromotionPayload) {
    return apiClient.post<never, AdminModelPromotion>('/api/admin/promotions', payload)
  },

  updatePromotion(id: number, payload: Partial<AdminModelPromotionPayload>) {
    return apiClient.put<never, AdminModelPromotion>(`/api/admin/promotions/${id}`, payload)
  },

  deletePromotion(id: number) {
    return apiClient.delete<never, unknown>(`/api/admin/promotions/${id}`)
  },

  async listModelChannels(): Promise<AdminModelChannel[]> {
    const payload = await apiClient.get<never, unknown>('/api/admin/channels')
    return extractItems<AdminModelChannel>(payload)
  },

  fetchChannelModels(payload: {
    protocol?: string
    mode?: 'auto' | 'openai' | 'gemini' | 'newapi'
    base_url?: string
    api_key?: string
    channel_id?: number
  }): Promise<{ models: string[]; count: number; source?: string; warning?: string; model_details?: Array<{ name: string; vendor: string; vendor_id?: string | number | null }> }> {
    return apiClient.post<never, { models: string[]; count: number; source?: string; warning?: string; model_details?: Array<{ name: string; vendor: string; vendor_id?: string | number | null }> }>(
      '/api/admin/channels/fetch-models', payload,
    )
  },

  createModelChannel(payload: AdminModelChannelPayload) {
    return apiClient.post<never, AdminModelChannel>('/api/admin/channels', payload)
  },

  updateModelChannel(id: number, payload: Partial<AdminModelChannelPayload>) {
    return apiClient.put<never, AdminModelChannel>(`/api/admin/channels/${id}`, payload)
  },

  deleteModelChannel(id: number) {
    return apiClient.delete<never, unknown>(`/api/admin/channels/${id}`)
  },

  modelCatalog() {
    return modelsApi.catalog()
  },
}

export default userCenterAdminApi
