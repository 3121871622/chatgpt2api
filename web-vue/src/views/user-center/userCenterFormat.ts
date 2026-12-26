import type { PriceUnit } from '@/api/userCenterAdmin'

export type BadgeTone = 'success' | 'danger' | 'warning' | 'info' | 'muted'

export interface PriceUnitOption {
  value: PriceUnit
  label: string
  suffix: string
}

/** Price unit copy shared by the model-price editor and every read-only label. */
export const PRICE_UNIT_OPTIONS: PriceUnitOption[] = [
  { value: 'token', label: '每 1M tokens', suffix: '1M tokens' },
  { value: 'image', label: '每张图片', suffix: '张' },
  { value: 'video', label: '每个视频', suffix: '个视频' },
  { value: 'video_second', label: '每秒视频', suffix: '秒视频' },
]

export function priceUnitOption(unit: PriceUnit | string | null | undefined): PriceUnitOption {
  return PRICE_UNIT_OPTIONS.find(option => option.value === unit) ?? PRICE_UNIT_OPTIONS[0]
}

function trimYuanText(value: string): string {
  return value.replace(/\.00$/, '').replace(/(\.\d)0$/, '$1')
}

/** 10 -> "0.1"; 100 -> "1"; always trims trailing zeroes for price copy. */
export function formatPriceYuan(cents: number | null | undefined): string {
  const value = Number(cents)
  if (!Number.isFinite(value)) return '0'
  return trimYuanText((Math.round(value) / 100).toFixed(2))
}

/** 1230 -> "12.30"; used for wallet balances where fixed cents read better. */
export function formatBalanceYuan(cents: number | null | undefined): string {
  const value = Number(cents)
  if (!Number.isFinite(value)) return '0.00'
  return (Math.round(value) / 100).toFixed(2)
}

/** Convert a server cents value into the text shown in a yuan input. */
export function centsToYuanInput(cents: number | null | undefined): string {
  return formatPriceYuan(cents)
}

/**
 * Parse a yuan amount exactly into integer cents without float multiplication.
 * Accepts at most two decimal places (0.1 -> 10). Returns null on bad input.
 */
export function parseYuanToCents(value: string | number | null | undefined): number | null {
  const raw = String(value ?? '').trim()
  if (!/^-?\d+(?:\.\d{1,2})?$/.test(raw)) return null
  const negative = raw.startsWith('-')
  const unsigned = negative ? raw.slice(1) : raw
  const [whole, fraction = ''] = unsigned.split('.')
  const cents = Number(whole) * 100 + Number((fraction + '00').slice(0, 2))
  if (!Number.isSafeInteger(cents)) return null
  if (cents === 0) return 0
  return negative ? -cents : cents
}

/** "0.1 元 / 1M tokens", "0.1 元 / 张", "0.1 元 / 个视频", "0.1 元 / 秒视频". */
export function formatUnitPrice(priceCents: number | null | undefined, unit: PriceUnit | string | null | undefined): string {
  return `${formatPriceYuan(priceCents)} 元 / ${priceUnitOption(unit).suffix}`
}

/** multiplier_bp 12500 -> "1.25 倍"; 10000 -> "1 倍". */
export function formatMultiplier(bp: number | null | undefined): string {
  const value = Number(bp)
  if (!Number.isFinite(value)) return '—'
  return `${(value / 10000).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')} 倍`
}

/**
 * Mirrors the seeding rule from the contract: image catalog model -> image,
 * name containing video -> video_second, everything else -> token.
 */
export function autoPriceUnit(model: string, isImageModel = false): PriceUnit {
  const lower = String(model || '').toLowerCase()
  const imageHints = ['image', 'seedream', 'nano-banana', 'midjourney', 'ideogram', 'recraft', 'dall-e', 'dalle', 'flux']
  if (isImageModel || imageHints.some((hint) => lower.includes(hint))) return 'image'
  if (lower.includes('video') || lower.includes('seedance')) return 'video_second'
  return 'token'
}

/** Split a comma / newline separated model list into a unique string array. */
export function splitModelList(text: string): string[] {
  const seen = new Set<string>()
  for (const part of String(text || '').split(/[\s,，、;；]+/)) {
    const value = part.trim()
    if (value) seen.add(value)
  }
  return [...seen]
}

/** GET may return an array or a comma separated string; normalize both. */
export function normalizeAllowedModels(value: string[] | string | null | undefined): string[] {
  if (Array.isArray(value)) {
    return [...new Set(value.map(item => String(item || '').trim()).filter(Boolean))]
  }
  return splitModelList(String(value || ''))
}

const dateTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
})

export function formatDateTime(value: unknown): string {
  const raw = String(value ?? '').trim()
  if (!raw) return '—'
  const parsed = new Date(raw)
  if (Number.isNaN(parsed.getTime())) return raw
  return dateTimeFormatter.format(parsed)
}

export function userStatusMeta(status: string | null | undefined): { label: string; tone: BadgeTone } {
  const normalized = String(status || '').trim().toLowerCase()
  if (['active', 'enabled', 'normal', 'ok'].includes(normalized)) return { label: '正常', tone: 'success' }
  if (['disabled', 'inactive', 'banned', 'blocked'].includes(normalized)) return { label: '已禁用', tone: 'danger' }
  if (['pending', 'unverified'].includes(normalized)) return { label: '待验证', tone: 'warning' }
  return { label: String(status || '未知'), tone: 'muted' }
}

export function orderStatusMeta(status: string | null | undefined): { label: string; tone: BadgeTone } {
  const normalized = String(status || '').trim().toLowerCase()
  switch (normalized) {
    case 'pending':
      return { label: '待支付', tone: 'warning' }
    case 'paid':
      return { label: '已支付', tone: 'success' }
    case 'canceled':
    case 'cancelled':
      return { label: '已取消', tone: 'muted' }
    case 'expired':
      return { label: '已过期', tone: 'muted' }
    case 'refunded':
      return { label: '已退款', tone: 'info' }
    case 'failed':
      return { label: '支付失败', tone: 'danger' }
    default:
      return { label: String(status || '未知'), tone: 'muted' }
  }
}

export function orderKindLabel(kind: string | null | undefined): string {
  const normalized = String(kind || '').trim().toLowerCase()
  if (normalized === 'topup') return '余额充值'
  if (normalized === 'plan') return '套餐购买'
  return String(kind || '充值')
}

export function orderStatusOptions(): { value: string; label: string }[] {
  return [
    { value: '', label: '全部状态' },
    { value: 'pending', label: '待支付' },
    { value: 'paid', label: '已支付' },
    { value: 'canceled', label: '已取消' },
    { value: 'expired', label: '已过期' },
    { value: 'refunded', label: '已退款' },
  ]
}
