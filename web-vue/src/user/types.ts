export type Tone = 'muted' | 'success' | 'warning' | 'danger' | 'info'

export interface PortalUser {
  id: string
  email: string
  display_name?: string
  group_id?: number | null
  status?: string
  email_verified_at?: string
  created_at?: string
  last_login_at?: string
}

export interface AuthConfig {
  enabled?: boolean
  path?: string
  registration_enabled?: boolean
  password_min_length?: number
  email_verification_required?: boolean
  email_domain_restriction_enabled?: boolean
  email_domain_whitelist?: string[]
  email_alias_restriction_enabled?: boolean
  require_email_verification?: boolean
  site_title?: string
  invite_enabled?: boolean
  invite_reward_inviter_cents?: number
  invite_reward_invitee_cents?: number
  captcha?: CaptchaConfig
}

export interface CheckinStatus {
  enabled: boolean
  checked_in: boolean
  reward_cents: number
  reward_min_cents: number
  reward_max_cents: number
  date: string
  balance_cents?: number
  already_checked_in?: boolean
}

export interface AuditLogItem {
  id: number
  actor_id?: string
  actor_label?: string
  action?: string
  target_type?: string
  target_id?: string
  summary?: string
  detail?: Record<string, unknown>
  ip?: string
  created_at?: string
}

export interface CaptchaConfig {
  enabled?: boolean
  provider?: 'geetest4' | 'geetest3' | 'turnstile' | string
  mode?: string
  captcha_id?: string
  site_key?: string
  protect_register?: boolean
  protect_login?: boolean
  protect_email_code?: boolean
}

export type CaptchaPayload = Record<string, string>

export interface AuthSessionPayload {
  authenticated?: boolean
  user?: PortalUser | null
  csrf_token?: string | null
  pending?: boolean
  message?: string
  requires_2fa?: boolean
  challenge_token?: string
  expires_in?: number
}

export interface PortalGroup {
  id?: number
  code?: string
  name?: string
  description?: string
  multiplier_bp?: number
  enabled?: boolean
}

export interface WalletInfo {
  balance_cents?: number
  held_cents?: number
}

export interface UsageSummary {
  calls_30d?: number
  spent_cents_30d?: number
}

export interface PortalPlan {
  id: number
  code: string
  name: string
  description?: string
  price_cents: number
  duration_days: number
  discount_bp?: number
  included_cents?: number
  enabled?: boolean
}

export interface PortalSubscription {
  id?: number | string
  plan_id?: number | string
  plan_name?: string
  status?: string
  started_at?: string
  expires_at?: string
  created_at?: string
  updated_at?: string
}

export interface PortalSummary {
  wallet?: WalletInfo | null
  plan?: PortalPlan | null
  subscription?: PortalSubscription | null
  usage?: UsageSummary | null
  group?: PortalGroup | null
}

export interface LedgerItem {
  id: number | string
  kind: string
  amount_cents: number
  balance_after_cents?: number
  description?: string
  created_at?: string
}

export interface UsageItem {
  call_id?: string
  endpoint?: string
  model?: string
  unit?: string
  quantity?: number
  amount_cents?: number
  status?: string
  created_at?: string
  duration_ms?: number
  outcome?: string
  outcome_label?: string
  result_text?: string
  status_code?: number
  error_code?: string
  image_requested_count?: number
  image_succeeded_count?: number
  image_failed_count?: number
  attempt_count?: number
  switch_count?: number
  started_at?: string
  ended_at?: string
  preview_image_url?: string
  business?: string
}

export interface ReferralItem {
  id: number
  invitee_label: string
  invitee_display_name?: string
  status: string
  reward_inviter_cents: number
  created_at?: string
  rewarded_at?: string
}

export interface ReferralCenter {
  enabled: boolean
  code: string
  reward_inviter_cents: number
  reward_invitee_cents: number
  invited_count: number
  rewarded_count: number
  pending_count: number
  total_reward_cents: number
  items: ReferralItem[]
}

export interface WorkshopItem {
  id: number
  prompt_item_id?: string
  prompt_revision?: string
  source_id?: string
  source_name?: string
  title: string
  type: string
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
  image_mode?: string
  credit_url?: string
  status?: string
  sort_weight?: number
  created_at?: string
  updated_at?: string
  published_at?: string
  /** True for the lightweight shelf list (prompt is an excerpt). */
  compact?: boolean
}

export interface WorkshopGenerateResult {
  created?: number
  data?: { url?: string; revised_prompt?: string; mime_type?: string; width?: number; height?: number }[]
  usage?: Record<string, unknown>
  message?: string
}

export type WorkshopTaskStatus = 'queued' | 'running' | 'succeeded' | 'failed'

export interface WorkshopTaskRequest {
  model: string
  prompt: string
  n: number
  size?: string | null
  quality: string
}

export interface WorkshopTaskCreateInput {
  prompt: string
  model: string
  n: number
  size?: string | null
  quality: string
}

export interface WorkshopTask {
  id: string
  kind: string
  status: WorkshopTaskStatus
  model: string
  prompt: string
  created_at: string
  updated_at: string
  started_at: string
  finished_at: string
  result: WorkshopGenerateResult | null
  error: string
  error_code: string
  call_id: string
  retryable: boolean
  retry_of: string
  request: WorkshopTaskRequest
}

export interface WorkshopTaskResponse {
  task: WorkshopTask
}

export interface WorkshopTaskListResponse {
  items: WorkshopTask[]
  total: number
  limit: number
  offset: number
}

export interface WorkshopTaskListParams {
  limit?: number
  offset?: number
  status?: WorkshopTaskStatus | ''
}

export interface WorkshopAssistantReply {
  reply: string
  prompt: string
  model: string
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

export interface PriceItem {
  model: string
  unit: string
  price_cents: number
  enabled?: boolean
  note?: string
  display_name?: string
  vendor?: string
  vendor_icon?: string
  vendor_color?: string
  description?: string
  tags?: string[]
  endpoint_types?: string[]
  context_length?: string
  kind?: string
  group_id?: number | null
  group_multiplier_bp?: number
  user_multiplier_bp?: number
  effective_multiplier_bp?: number
  special_multiplier_bp?: number
  effective_price_cents?: number
  original_effective_price_cents?: number
  free_active?: boolean
  promotion_id?: number | null
  promotion_name?: string
  promotion_ends_at?: string
  channel_count?: number
  sort_order?: number
  request_example?: string
  request_example_endpoint?: string
  request_parameters?: string
  has_profile?: boolean
  health?: ModelHealthStats
  capabilities?: ModelCapabilities
}

export type CreativeOperation = 'chat.complete' | 'image.generate' | 'image.edit'

/** One callable item returned by `GET /api/user/creative/catalog`. */
export interface CreativeCatalogItem extends PriceItem {
  operations: CreativeOperation[]
  callable: boolean
  unavailable_reason: string | null
  channel_count?: number
  sort_order?: number
}

export interface CreativeCatalogResponse {
  operation: CreativeOperation
  group_id?: number | null
  group_code?: string
  revision?: string
  items: CreativeCatalogItem[]
  empty_reason?: string | null
}

export interface PricingGroup {
  id: number
  code: string
  name: string
  description?: string
  multiplier_bp?: number
  is_default?: boolean
  current?: boolean
}

export interface WalletPaymentOptions {
  available: boolean
  enabled: boolean
  mode: string
  channels: string[]
  default_channel: string
  min_amount_cents: number
  amount_options_cents: number[]
}

export interface SecurityStatus {
  has_secondary_password: boolean
  locked: boolean
  locked_until?: string
  failed_attempts?: number
  min_length?: number
}

export interface LoginSession {
  id: string
  current?: boolean
  created_at?: string
  last_seen_at?: string
  expires_at?: string
  active?: boolean
}

export interface TwoFactorStatus {
  enabled: boolean
  confirmed_at?: string
}

export interface TwoFactorSetup {
  secret: string
  otpauth_uri: string
  step?: number
}

export interface PasskeyItem {
  id: number
  label: string
  transports?: string[]
  created_at?: string
  last_used_at?: string
  sign_count?: number
}

export interface PasskeyRegistrationOptions {
  challenge_token: string
  challenge: string
  rp_id: string
  rp_name: string
  user_id: string
  user_name: string
  user_display_name: string
  exclude_credentials?: { id: string; transports?: string[] }[]
  timeout?: number
}

export interface PasskeyAssertionOptions {
  challenge_token: string
  challenge: string
  rp_id: string
  allow_credentials?: { id: string; transports?: string[] }[]
  timeout?: number
}

export interface ApiKeyItem {
  id: string
  name?: string
  created_at?: string
  last_used_at?: string
  enabled?: boolean
  expires_at?: string
  key_prefix?: string
  image_daily_limit?: number
  image_monthly_limit?: number
  image_daily_used?: number
  image_monthly_used?: number
  model_limits?: string[]
  quota_cents?: number
  quota_used_cents?: number
  allowed_ips?: string[]
}

export interface PortalAnnouncement {
  id: number
  title: string
  body: string
  tone: 'info' | 'success' | 'warning' | string
  enabled?: boolean
  pinned?: boolean
  starts_at?: string
  expires_at?: string
  created_at?: string
}

export interface MonitorHealth {
  success_rate?: number | null
  text_review_pct?: number | null
  state?: string
  status_label?: string
  hour?: string
  label?: string
}

export interface ModelHealthStats extends MonitorHealth {
  history?: MonitorHealth[]
}

export interface MonitorModelHealth extends MonitorHealth {
  model: string
  history?: MonitorHealth[]
}

export interface MonitorDailyPoint {
  date: string
  calls: number
  amount_cents: number
}

export interface MonitorModelUsage {
  model: string
  calls: number
  amount_cents: number
}

export interface PortalMonitorData {
  generated_at?: string
  generated_at_label?: string
  window: string
  window_label?: string
  public: {
    overall: MonitorHealth
    history: MonitorHealth[]
    models: MonitorModelHealth[]
  }
}

export interface RechargeOrder {
  id: string
  kind?: string
  plan_id?: number | null
  amount_cents?: number
  status?: string
  provider?: string
  pay_url?: string
  created_at?: string
  paid_at?: string
  expires_at?: string
}

export interface TopupResult {
  order?: RechargeOrder
  payment_enabled?: boolean
}

export interface SubscribeResult {
  subscription?: PortalSubscription
  wallet?: WalletInfo
}

export interface ListResult<T> {
  items?: T[]
}

export interface UserAsset {
  id: number
  call_id: string
  url: string
  thumb_url: string
  kind: string
  model: string
  prompt: string
  source: string
  path: string
  bytes: number
  sha256: string
  width: number
  height: number
  created_at: string
}

export interface UserAssetQuota {
  used_bytes: number
  limit_bytes: number
  remaining_bytes: number
  asset_count: number
}

export interface UserAssetListResponse {
  items: UserAsset[]
  total: number
  limit: number
  offset: number
  has_more?: boolean
  quota: UserAssetQuota
}

export interface UserAssetCreateInput {
  url: string
  thumb_url?: string
  call_id?: string
  kind?: string
  model?: string
  prompt?: string
  source?: string
}

export interface UserAssetCreateResponse extends UserAsset {
  duplicate: boolean
  quota: UserAssetQuota
}

export interface UserAssetDeleteResponse {
  ok: boolean
  id: number
  quota: UserAssetQuota
}

export interface UserAssetExportResult {
  blob: Blob
  filename: string
  count: number
}

export type CreativeStateNamespace =
  | 'genbox_library'
  | 'genbox_compare_runs'
  | 'genbox_edit_versions'
  | 'genbox_edit_versions_active'
  | 'genbox_edit_active'
  | 'klong_chat'
  | 'klong_sessions'
  | 'canvas_projects'
  | 'canvas_active_project'
  | 'canvas_rounds'
  | 'canvas_chat'
  | 'canvas_notes'
  | 'canvas_bg'
  | 'canvas_documents'

export interface CreativeStatePayload {
  namespace: CreativeStateNamespace
  state: unknown
  revision: number
  updated_at: string
  exists: boolean
}

export interface CreativeStateSaveResult extends CreativeStatePayload {
  unchanged?: boolean
}

export interface CreativeStateDeleteResult {
  ok: boolean
  namespace: CreativeStateNamespace
  deleted: boolean
}

export interface CreativeStateListEntry {
  namespace: CreativeStateNamespace
  revision: number
  updated_at: string
  bytes: number
}

export interface CreativeStateListResult {
  namespaces: CreativeStateListEntry[]
}

export interface CreativeStateConflictData {
  revision: number
  state: unknown
  updated_at: string
}
