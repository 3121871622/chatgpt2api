/**
 * Canvas generation preferences (GN-11).
 *
 * Remember the parameters of the last SUCCESSFUL image generation per portal
 * user and reuse them as defaults when opening the generator for a brand-new
 * node. Everything here is pure except the two storage helpers, so the
 * normalization / fallback rules can be asserted with plain Node tests.
 *
 * Safety rules:
 * - Stored per uid via creativeStorage (`qm_canvas_generation_prefs_v1@<uid>`);
 *   without a signed-in uid nothing is read or written (never a shared bucket).
 * - Malformed JSON / records normalize to the safe default `{ useLast: false }`.
 * - Preferences only fill fields that are MISSING from node metadata. Existing
 *   node metadata always wins, so retries and previously generated nodes keep
 *   their original parameters.
 * - A remembered model must exist in the current operation catalog, otherwise
 *   fall back to items[0]; size falls back to that model's first size option;
 *   count is clamped to 1..min(4, max_n); unknown quality becomes 'auto'.
 */
import { readCreativeItem, writeCreativeItem } from '../creativeStorage'

export const CANVAS_GENERATION_PREFS_KEY = 'qm_canvas_generation_prefs_v1'
export const CANVAS_GENERATION_PREFS_MAX_COUNT = 4
export const CANVAS_GENERATION_QUALITY_VALUES = ['auto', 'high', 'medium', 'low'] as const
export type CanvasGenerationQuality = (typeof CANVAS_GENERATION_QUALITY_VALUES)[number]

export interface CanvasGenerationParams {
  model: string
  size: string
  count: number
  quality: string
}

export interface CanvasGenerationPreferences {
  useLast: boolean
  last?: CanvasGenerationParams
}

export interface CanvasGenerationPreferenceItem {
  model: string
  /** Raw or already-normalized capabilities (`size_options`, `max_n`). */
  capabilities?: unknown
}

export interface CanvasGenerationParamsInput {
  model?: unknown
  size?: unknown
  count?: unknown
  quality?: unknown
}

export type CanvasGenerationNodeMeta = CanvasGenerationParamsInput

export interface CanvasGenerationDefaults {
  model: string
  size: string
  count: number
  quality: string
}

export interface CanvasGenerationPreferenceOpenInput {
  prefs?: CanvasGenerationPreferences | null
  items?: readonly CanvasGenerationPreferenceItem[] | null
  nodeMeta?: CanvasGenerationNodeMeta | null
}

const QUALITY_LABELS: Readonly<Record<CanvasGenerationQuality, string>> = {
  auto: '自动',
  high: '高',
  medium: '标准',
  low: '快速',
}

/**
 * Mirrors the fallback shape of `normalizeModelCapabilities` in
 * composables/useModelCapabilities.ts. That module imports Vue, so this pure
 * helper keeps a tiny dependency-free copy of the same rules to stay directly
 * runnable from Node tests.
 */
const FALLBACK_SIZE_VALUES: readonly string[] = ['', '1024x1024', '1024x1536', '1536x1024']
const FALLBACK_MAX_N = 4

function capabilityOptions(raw: unknown): { sizeValues: string[]; maxN: number } {
  const record = raw && typeof raw === 'object' && !Array.isArray(raw)
    ? raw as Record<string, unknown>
    : null
  if (!record) return { sizeValues: [...FALLBACK_SIZE_VALUES], maxN: FALLBACK_MAX_N }
  const sizeValues: string[] = []
  if (Array.isArray(record.size_options)) {
    for (const entry of record.size_options) {
      if (!entry || typeof entry !== 'object') continue
      const option = entry as Record<string, unknown>
      if (typeof option.value !== 'string' || typeof option.label !== 'string') continue
      if (option.value.length > 60 || option.label.length > 60) continue
      if (sizeValues.includes(option.value)) continue
      sizeValues.push(option.value)
    }
  }
  const rawMax = Number(record.max_n)
  const maxN = Number.isFinite(rawMax) ? Math.min(8, Math.max(1, Math.trunc(rawMax))) : FALLBACK_MAX_N
  return {
    sizeValues: sizeValues.length ? sizeValues : [...FALLBACK_SIZE_VALUES],
    maxN,
  }
}

export function normalizeCanvasGenerationQuality(value: unknown): string {
  return typeof value === 'string' && (CANVAS_GENERATION_QUALITY_VALUES as readonly string[]).includes(value)
    ? value
    : 'auto'
}

export function canvasGenerationQualityLabel(value: unknown): string {
  return QUALITY_LABELS[normalizeCanvasGenerationQuality(value) as CanvasGenerationQuality]
}

/** Clamp to an integer in 1..max (preference storage caps at 1..4). */
export function clampCanvasGenerationCount(
  value: unknown,
  max: number = CANVAS_GENERATION_PREFS_MAX_COUNT,
): number {
  const rawMax = Number(max)
  const maxN = Number.isFinite(rawMax) && rawMax >= 1
    ? Math.trunc(rawMax)
    : CANVAS_GENERATION_PREFS_MAX_COUNT
  const raw = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(raw)) return 1
  return Math.min(maxN, Math.max(1, Math.trunc(raw)))
}

function normalizeLast(raw: unknown): CanvasGenerationParams | undefined {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return undefined
  const record = raw as Record<string, unknown>
  const model = typeof record.model === 'string' ? record.model.trim() : ''
  // A remembered parameter set without a model cannot be applied safely.
  if (!model) return undefined
  return {
    model,
    size: typeof record.size === 'string' ? record.size.trim() : '',
    count: clampCanvasGenerationCount(record.count),
    quality: normalizeCanvasGenerationQuality(record.quality),
  }
}

/**
 * Normalize an untrusted record. Bad root values (null / array / primitive)
 * and a present-but-unusable `last` fall back to `{ useLast: false }`.
 * A cleared preference `{ useLast: true }` (no last) is a valid state and is
 * preserved so the next success can be remembered with the toggle intact.
 */
export function normalizeCanvasGenerationPreferences(raw: unknown): CanvasGenerationPreferences {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return { useLast: false }
  const record = raw as Record<string, unknown>
  const useLast = record.useLast === true
  if (record.last === undefined || record.last === null) return { useLast }
  const last = normalizeLast(record.last)
  if (!last) return { useLast: false }
  return { useLast, last }
}

/** Read the signed-in user's preferences; no uid => storage disabled. */
export function readCanvasGenerationPreferences(uid: string | null | undefined): CanvasGenerationPreferences {
  if (!String(uid ?? '').trim()) return { useLast: false }
  const raw = readCreativeItem(CANVAS_GENERATION_PREFS_KEY, uid)
  if (!raw) return { useLast: false }
  try {
    return normalizeCanvasGenerationPreferences(JSON.parse(raw) as unknown)
  } catch {
    return { useLast: false }
  }
}

/** Persist normalized preferences under the signed-in user's bucket. */
export function writeCanvasGenerationPreferences(
  prefs: CanvasGenerationPreferences,
  uid: string | null | undefined,
): boolean {
  if (!String(uid ?? '').trim()) return false
  return writeCreativeItem(CANVAS_GENERATION_PREFS_KEY, JSON.stringify(normalizeCanvasGenerationPreferences(prefs)), uid)
}

/**
 * Record the parameters of a successful request as `last` while keeping the
 * user's `useLast` toggle. Invalid params (e.g. no model) leave prefs as-is.
 */
export function rememberCanvasGenerationSuccess(
  prefs: CanvasGenerationPreferences | null | undefined,
  params: CanvasGenerationParamsInput | null | undefined,
): CanvasGenerationPreferences {
  const current = normalizeCanvasGenerationPreferences(prefs)
  const last = normalizeLast(params)
  if (!last) return current
  return { useLast: current.useLast, last }
}

function metaCount(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

/**
 * Defaults for opening the generator panel (non-retry). Existing metadata
 * fields always win; preferences only fill missing fields when `useLast` is
 * true. Returns null when the catalog has no usable model.
 */
export function preferenceDefaultsForOpen(input: CanvasGenerationPreferenceOpenInput): CanvasGenerationDefaults | null {
  const items = (Array.isArray(input?.items) ? input.items : []).filter(
    (item): item is CanvasGenerationPreferenceItem => !!item && typeof item.model === 'string' && item.model.trim().length > 0,
  )
  if (!items.length) return null
  const prefs = normalizeCanvasGenerationPreferences(input.prefs)
  const last = prefs.useLast ? prefs.last : undefined
  const meta: CanvasGenerationNodeMeta = input.nodeMeta && typeof input.nodeMeta === 'object' ? input.nodeMeta : {}

  const metaModel = typeof meta.model === 'string' ? meta.model.trim() : ''
  const metaSize = typeof meta.size === 'string' ? meta.size.trim() : ''
  const metaCountValue = metaCount(meta.count)
  const metaQuality = typeof meta.quality === 'string' ? meta.quality.trim() : ''

  // Metadata wins; a missing model may come from the remembered parameters.
  // An unavailable model falls back to the first catalog item (same as before).
  const wantedModel = metaModel || last?.model || ''
  const selected = items.find((item) => item.model === wantedModel) || items[0]
  const capabilities = capabilityOptions(selected.capabilities)

  let size: string
  if (metaSize && capabilities.sizeValues.includes(metaSize)) {
    size = metaSize
  } else if (!metaSize && last && capabilities.sizeValues.includes(last.size)) {
    size = last.size
  } else {
    size = capabilities.sizeValues[0] ?? ''
  }

  let count: number
  if (metaCountValue !== null) {
    count = clampCanvasGenerationCount(metaCountValue, capabilities.maxN)
  } else if (last) {
    count = clampCanvasGenerationCount(last.count, capabilities.maxN)
  } else {
    count = 1
  }

  // Remembered quality is validated (unknown -> auto); an explicit metadata
  // quality stays untouched so existing nodes are never rewritten.
  const quality = metaQuality || (last ? normalizeCanvasGenerationQuality(last.quality) : 'auto')

  return { model: selected.model, size, count, quality }
}
