/**
 * Pure before/after selection for the Canvas 「前后对比」 dialog.
 *
 * The dialog only reads image metadata: it never mutates the node, the document
 * or storage, and it never calls a generation API. Everything here is therefore
 * deterministic for one snapshot of `metadata.images` (no Date / random / DOM):
 *
 *   before = the oldest valid image (metadata.images[0])
 *   after  = the current primary image when it differs from `before`;
 *            when the primary IS the first image (or shares its URL), the
 *            latest image whose URL differs from `before` is used instead.
 *            If every image resolves to the same URL there is nothing visible
 *            to compare and the dialog stays disabled with an explanation.
 *
 * Klong / Canvas use transparent = repaint and opaque white = keep for masks;
 * this helper is unrelated to masks and only compares image URLs.
 */
import type { CanvasNodeData } from './types'

export interface CanvasCompareImage {
  id: string
  /** Canonical URL (passed through the optional resolver, e.g. absolute). */
  url: string
  /** Zero-based position in the node's valid (non-empty URL) image list. */
  index: number
}

export type CanvasCompareReason = 'available' | 'none' | 'single' | 'same-url'

export interface CanvasCompareSelection {
  available: boolean
  before: CanvasCompareImage | null
  after: CanvasCompareImage | null
  /** before is always the node's oldest valid image. */
  beforeSource: 'oldest'
  /** How `after` was picked; 'none' when comparison is unavailable. */
  afterSource: 'primary' | 'latest-distinct' | 'none'
  /** Number of valid images that carry a non-empty URL. */
  imageCount: number
  reason: CanvasCompareReason
  /** User-facing hint for tooltips / the disabled / empty dialog state. */
  message: string
}

export const CANVAS_COMPARE_MESSAGES = {
  available: '按住查看原图，松开看生成后（仅本地对比，不保存、不扣费）',
  none: '当前节点没有可对比的图片',
  single: '只有一张图片，生成或编辑出第二张后才能对比',
  sameUrl: '原图与生成后图片相同，暂无可对比内容',
} as const

export type CompareUrlResolver = (url: string) => string

function canonicalUrl(url: string, resolveUrl?: CompareUrlResolver): string {
  const raw = url.trim()
  if (!resolveUrl) return raw
  try {
    const resolved = String(resolveUrl(raw) ?? '').trim()
    return resolved || raw
  } catch {
    return raw
  }
}

/**
 * Pick a stable before/after pair from one image node. The input is never
 * mutated and calling twice with the same arguments returns deep-equal results.
 * `resolveUrl` lets the view compare relative and absolute URLs pointing at the
 * same resource (the pure default compares the stored strings as-is).
 */
export function selectCanvasCompare(
  node: Pick<CanvasNodeData, 'type' | 'metadata'> | null | undefined,
  resolveUrl?: CompareUrlResolver,
): CanvasCompareSelection {
  const base = {
    beforeSource: 'oldest' as const,
    afterSource: 'none' as const,
  }
  const rawImages = node && node.type === 'image' && node.metadata && Array.isArray(node.metadata.images)
    ? node.metadata.images
    : []
  const images: CanvasCompareImage[] = []
  for (const image of rawImages) {
    if (!image || typeof image.url !== 'string') continue
    const raw = image.url.trim()
    if (!raw) continue
    images.push({
      id: typeof image.id === 'string' ? image.id : '',
      url: canonicalUrl(raw, resolveUrl),
      index: images.length,
    })
  }
  if (!images.length) {
    return {
      available: false,
      before: null,
      after: null,
      ...base,
      imageCount: 0,
      reason: 'none',
      message: CANVAS_COMPARE_MESSAGES.none,
    }
  }

  const before = images[0]
  if (images.length < 2) {
    return {
      available: false,
      before,
      after: null,
      ...base,
      imageCount: 1,
      reason: 'single',
      message: CANVAS_COMPARE_MESSAGES.single,
    }
  }

  const primaryId = node && typeof node.metadata.primaryImageId === 'string' ? node.metadata.primaryImageId : ''
  const primaryIndex = primaryId ? images.findIndex((entry) => entry.id === primaryId) : -1
  let after: CanvasCompareImage | null = null
  let afterSource: 'primary' | 'latest-distinct' | 'none' = 'none'

  // 1) The primary image wins whenever it is not the oldest image AND its URL
  //    is not the same rendered resource as `before`.
  if (primaryIndex > 0 && images[primaryIndex].url !== before.url) {
    after = images[primaryIndex]
    afterSource = 'primary'
  }
  // 2) Primary is the first image, unresolved, or visually identical to
  //    `before`: fall back to the newest image with a different URL. Scanning
  //    from the end keeps the newest result even when a duplicate of the
  //    original was appended last.
  if (!after) {
    for (let index = images.length - 1; index >= 1; index -= 1) {
      if (images[index].url !== before.url) {
        after = images[index]
        afterSource = 'latest-distinct'
        break
      }
    }
  }

  if (!after) {
    return {
      available: false,
      before,
      after: null,
      ...base,
      imageCount: images.length,
      reason: 'same-url',
      message: CANVAS_COMPARE_MESSAGES.sameUrl,
    }
  }

  return {
    available: true,
    before,
    after,
    beforeSource: 'oldest',
    afterSource,
    imageCount: images.length,
    reason: 'available',
    message: CANVAS_COMPARE_MESSAGES.available,
  }
}

/** Human-readable origin of the `after` image, shown next to the preview. */
export function compareAfterSourceLabel(source: CanvasCompareSelection['afterSource']): string {
  if (source === 'primary') return '当前主图'
  if (source === 'latest-distinct') return '最新一张（主图为第一张时）'
  return '—'
}

/**
 * Clamp the optional split-slider position to a whole percent in [0, 100].
 * Invalid values fall back to the centred 50% position.
 */
export function clampCompareSplit(value: unknown): number {
  if (value === null || value === undefined || value === '') return 50
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed)) return 50
  return Math.min(100, Math.max(0, Math.round(parsed)))
}

/**
 * Clip-path showing BEFORE on the left `percent`% and AFTER on the right.
 * 0% = only after, 100% = only before. The dialog uses this for the optional
 * split-slider view; press-and-hold always shows the full original.
 */
export function compareSplitClipPath(percent: unknown): string {
  const split = clampCompareSplit(percent)
  return `inset(0 ${100 - split}% 0 0)`
}
