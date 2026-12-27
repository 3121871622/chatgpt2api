import type { PortalGroup, PortalPlan, PortalSubscription, PortalUser, PriceItem, Tone } from './types'

const moneyFormatter = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

const numberFormatter = new Intl.NumberFormat('zh-CN')

export function formatNumber(value: number | null | undefined): string {
  const numeric = Number(value)
  return numberFormatter.format(Number.isFinite(numeric) ? numeric : 0)
}

export function formatBytes(value: number | null | undefined): string {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let size = numeric
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024
    unit += 1
  }
  const digits = unit === 0 ? 0 : size >= 100 ? 0 : size >= 10 ? 1 : 2
  return `${size.toFixed(digits).replace(/\.0+$/, '').replace(/(\.\d*[1-9])0+$/, '$1')} ${units[unit]}`
}

export function formatMoney(cents: number | null | undefined): string {
  const numeric = Number(cents)
  const value = Number.isFinite(numeric) ? numeric : 0
  return `${value < 0 ? '-' : ''}¥${moneyFormatter.format(Math.abs(value) / 100)}`
}

export function formatSignedMoney(cents: number | null | undefined): string {
  const numeric = Number(cents)
  const value = Number.isFinite(numeric) ? numeric : 0
  if (value === 0) return formatMoney(0)
  return `${value > 0 ? '+' : '-'}¥${moneyFormatter.format(Math.abs(value) / 100)}`
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function formatDurationMs(value: number | null | undefined): string {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric < 0) return '—'
  if (numeric < 1000) return `${Math.round(numeric)} ms`
  if (numeric < 60000) return `${(numeric / 1000).toFixed(1).replace(/\.0$/, '')} s`
  const minutes = Math.floor(numeric / 60000)
  const seconds = Math.floor((numeric % 60000) / 1000)
  return `${minutes}m ${seconds}s`
}

export function unitPriceLabel(unit: string | null | undefined): string {
  switch (unit) {
    case 'token':
      return '每 1M tokens'
    case 'image':
      return '每张图片'
    case 'video':
      return '每个视频'
    case 'video_second':
      return '每秒视频'
    default:
      return unit || '—'
  }
}

export function unitShortLabel(unit: string | null | undefined): string {
  switch (unit) {
    case 'token':
      return 'tokens'
    case 'image':
      return '张'
    case 'video':
      return '个'
    case 'video_second':
      return '秒'
    default:
      return unit || ''
  }
}

export function quantityText(unit: string | null | undefined, quantity: number | null | undefined): string {
  const numeric = Number(quantity)
  const value = Number.isFinite(numeric) ? numeric : 0
  return `${formatNumber(value)} ${unitShortLabel(unit)}`.trim()
}

/** Actual charge for one billing unit after promotions/group multipliers. */
export function effectivePriceCents(item: PriceItem | null | undefined): number {
  const numeric = Number(item?.effective_price_cents ?? item?.price_cents ?? 0)
  return Number.isFinite(numeric) && numeric > 0 ? numeric : 0
}

export function priceIsFree(item: PriceItem | null | undefined): boolean {
  return !!item && (item.free_active === true || effectivePriceCents(item) <= 0)
}

export function priceUnitShort(unit: string | null | undefined): string {
  switch (unit) {
    case 'token':
      return '1M tokens'
    case 'image':
      return '张'
    case 'video':
      return '个'
    case 'video_second':
      return '秒'
    default:
      return unit || '次'
  }
}

/** `¥0.10 / 1M tokens` or `免费`, using the server's effective price. */
export function priceText(item: PriceItem | null | undefined): string {
  if (!item) return ''
  if (priceIsFree(item)) return '免费'
  return `${formatMoney(effectivePriceCents(item))} / ${priceUnitShort(item.unit)}`
}

export function discountText(basisPoints: number | null | undefined): string {
  const bp = Number(basisPoints)
  if (!Number.isFinite(bp) || bp <= 0 || bp >= 10000) return ''
  const zhe = bp / 1000
  return `${Number.isInteger(zhe) ? zhe.toFixed(0) : zhe.toFixed(1)} 折`
}

export function groupName(group: PortalGroup | null | undefined): string {
  if (!group) return '未分组'
  return group.name || group.code || '未分组'
}

export function groupMultiplierText(group: PortalGroup | null | undefined): string {
  const bp = Number(group?.multiplier_bp)
  if (!Number.isFinite(bp) || bp <= 0) return ''
  const value = (bp / 10000).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
  return `分组倍率 ${value} 倍`
}

export function initials(user: PortalUser | null | undefined): string {
  const source = (user?.display_name || user?.email || 'U').trim()
  if (!source) return 'U'
  return Array.from(source).slice(0, 2).join('').toUpperCase()
}

export function daysRemaining(expiresAt: string | null | undefined): number | null {
  if (!expiresAt) return null
  const timestamp = Date.parse(expiresAt)
  if (Number.isNaN(timestamp)) return null
  return Math.max(0, Math.ceil((timestamp - Date.now()) / 86_400_000))
}

export interface Meta {
  label: string
  tone: Tone
}

export function ledgerKindMeta(kind: string | null | undefined): Meta {
  switch (kind) {
    case 'topup':
      return { label: '充值', tone: 'success' }
    case 'adjust':
      return { label: '余额调整', tone: 'info' }
    case 'consume':
      return { label: '调用扣费', tone: 'muted' }
    case 'refund':
      return { label: '退款', tone: 'info' }
    case 'grant':
      return { label: '赠送', tone: 'success' }
    case 'redemption':
      return { label: '兑换码', tone: 'success' }
    case 'subscription':
      return { label: '套餐扣费', tone: 'warning' }
    case 'checkin':
      return { label: '每日签到', tone: 'success' }
    case 'referral':
      return { label: '邀请奖励', tone: 'success' }
    default:
      return { label: kind || '其他', tone: 'muted' }
  }
}

export function orderStatusMeta(status: string | null | undefined): Meta {
  switch (status) {
    case 'pending':
      return { label: '待支付', tone: 'warning' }
    case 'paid':
      return { label: '已支付', tone: 'success' }
    case 'canceled':
    case 'cancelled':
      return { label: '已取消', tone: 'muted' }
    case 'expired':
      return { label: '已过期', tone: 'muted' }
    case 'failed':
      return { label: '支付失败', tone: 'danger' }
    case 'refunded':
      return { label: '已退款', tone: 'info' }
    default:
      return { label: status || '未知状态', tone: 'muted' }
  }
}

export function billingStatusMeta(status: string | null | undefined): Meta {
  switch (status) {
    case 'charged':
      return { label: '已扣费', tone: 'success' }
    case 'refunded':
      return { label: '已退款', tone: 'info' }
    case 'pending':
      return { label: '处理中', tone: 'warning' }
    case 'failed':
      return { label: '扣费失败', tone: 'danger' }
    case 'skipped':
      return { label: '未计费', tone: 'muted' }
    case 'free':
      return { label: '免费', tone: 'info' }
    default:
      return { label: status || '—', tone: 'muted' }
  }
}

export function userStatusMeta(status: string | null | undefined): Meta {
  switch (status) {
    case 'active':
      return { label: '正常', tone: 'success' }
    case 'pending':
      return { label: '待验证', tone: 'warning' }
    case 'disabled':
    case 'suspended':
    case 'banned':
      return { label: '已停用', tone: 'danger' }
    default:
      return { label: status || '正常', tone: 'muted' }
  }
}

export function subscriptionStatusMeta(status: string | null | undefined): Meta {
  switch (status) {
    case 'active':
      return { label: '生效中', tone: 'success' }
    case 'pending':
      return { label: '待生效', tone: 'warning' }
    case 'expired':
      return { label: '已过期', tone: 'muted' }
    case 'canceled':
    case 'cancelled':
      return { label: '已取消', tone: 'muted' }
    default:
      return { label: status || '生效中', tone: 'muted' }
  }
}

export function planDisplayName(
  plan: PortalPlan | null | undefined,
  subscription: PortalSubscription | null | undefined,
): string {
  return plan?.name || subscription?.plan_name || '未订阅套餐'
}

export function maskedKey(keyPrefix: string | null | undefined): string {
  const prefix = (keyPrefix || '').trim()
  return prefix || 'sk-••••••••'
}

export const MAX_TOPUP_CENTS = 100_000_000

export function parseYuanToCents(input: string): number | null {
  const text = input.trim()
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return null
  const numeric = Number(text)
  if (!Number.isFinite(numeric) || numeric <= 0) return null
  const cents = Math.round(numeric * 100)
  if (!Number.isFinite(cents) || cents <= 0 || cents > MAX_TOPUP_CENTS) return null
  return cents
}

export function safePayUrl(raw: string | null | undefined): string | null {
  const url = (raw || '').trim()
  if (!url) return null
  try {
    const parsed = new URL(url, window.location.origin)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
    return parsed.href
  } catch {
    return null
  }
}
