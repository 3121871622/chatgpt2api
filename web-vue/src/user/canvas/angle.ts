/**
 * Pure helpers for Canvas 「AI 多角度」.
 *
 * Prompt wording, range limits and the CSS-3D preview formula mirror the
 * original infinite-canvas implementation:
 *   packages/workbench/src/components/canvas/canvas-node-angle-dialog.tsx
 *   packages/workbench/src/lib/canvas/canvas-generation-helpers.ts
 *
 * Keeping them here (instead of inline in the .vue) lets Node assert the exact
 * prompt and the node/undo-safe apply path without mounting Vue.
 */
import { makeCanvasId } from './document'
import type { CanvasImageResult, CanvasNodeData } from './types'

export interface ImageAngleParams {
  horizontalAngle: number
  pitchAngle: number
  cameraDistance: number
  wideAngle: boolean
}

export const CANVAS_ANGLE_DEFAULTS: Readonly<ImageAngleParams> = {
  horizontalAngle: 0,
  pitchAngle: 9,
  cameraDistance: 4.8,
  wideAngle: false,
}

/** Same bounds as the original sliders: 左右 -60..60, 俯仰 -45..45, 距离 1..10. */
export const CANVAS_ANGLE_LIMITS = {
  horizontal: { min: -60, max: 60, step: 1 },
  pitch: { min: -45, max: 45, step: 1 },
  cameraDistance: { min: 1, max: 10, step: 0.1 },
} as const

export type AngleSliderKind = 'horizontal' | 'pitch' | 'distance'

function numberInRange(value: unknown, min: number, max: number, fallback: number): number {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return fallback
  return Math.min(max, Math.max(min, numeric))
}

/** Clamp values into the slider ranges and keep their documented precision. */
export function normalizeImageAngleParams(input?: Partial<ImageAngleParams> | null): ImageAngleParams {
  return {
    horizontalAngle: Math.round(numberInRange(
      input?.horizontalAngle,
      CANVAS_ANGLE_LIMITS.horizontal.min,
      CANVAS_ANGLE_LIMITS.horizontal.max,
      CANVAS_ANGLE_DEFAULTS.horizontalAngle,
    )),
    pitchAngle: Math.round(numberInRange(
      input?.pitchAngle,
      CANVAS_ANGLE_LIMITS.pitch.min,
      CANVAS_ANGLE_LIMITS.pitch.max,
      CANVAS_ANGLE_DEFAULTS.pitchAngle,
    )),
    cameraDistance: Math.round(numberInRange(
      input?.cameraDistance,
      CANVAS_ANGLE_LIMITS.cameraDistance.min,
      CANVAS_ANGLE_LIMITS.cameraDistance.max,
      CANVAS_ANGLE_DEFAULTS.cameraDistance,
    ) * 10) / 10,
    wideAngle: Boolean(input?.wideAngle),
  }
}

/** 水平文案：0 正面视角，正向右，负向左（与原项目 buildAngleLabel 一致）。 */
export function horizontalAngleText(value: number): string {
  const angle = Math.round(numberInRange(value, CANVAS_ANGLE_LIMITS.horizontal.min, CANVAS_ANGLE_LIMITS.horizontal.max, 0))
  if (angle === 0) return '正面视角'
  return angle > 0 ? `向右旋转 ${angle} 度` : `向左旋转 ${Math.abs(angle)} 度`
}

/** 俯仰文案：0 水平视角，正俯视，负仰视（与原项目 buildAngleLabel 一致）。 */
export function pitchAngleText(value: number): string {
  const angle = Math.round(numberInRange(value, CANVAS_ANGLE_LIMITS.pitch.min, CANVAS_ANGLE_LIMITS.pitch.max, 0))
  if (angle === 0) return '水平视角'
  return angle > 0 ? `俯视 ${angle} 度` : `仰视 ${Math.abs(angle)} 度`
}

/** aria-valuetext / 数值显示：读屏能听到方向，而不仅是裸数字。 */
export function angleValueText(kind: AngleSliderKind, value: number): string {
  if (kind === 'horizontal') return horizontalAngleText(value)
  if (kind === 'pitch') return pitchAngleText(value)
  const distance = numberInRange(
    value,
    CANVAS_ANGLE_LIMITS.cameraDistance.min,
    CANVAS_ANGLE_LIMITS.cameraDistance.max,
    CANVAS_ANGLE_DEFAULTS.cameraDistance,
  )
  return `镜头距离 ${distance.toFixed(1)}`
}

/** Original buildAngleLabel — no trailing period (buildAnglePrompt adds it). */
export function buildAngleLabel(params: ImageAngleParams): string {
  const p = normalizeImageAngleParams(params)
  return `AI 多角度：${horizontalAngleText(p.horizontalAngle)}，${pitchAngleText(p.pitchAngle)}，镜头距离 ${p.cameraDistance.toFixed(1)}，${p.wideAngle ? '广角' : '标准'}镜头`
}

/** Original buildAnglePrompt — keep the wording byte-for-byte. */
export function buildAnglePrompt(params: ImageAngleParams): string {
  return `基于参考图重新生成同一主体的新视角，保持主体、颜色、材质和画面风格一致，不要只做透视变形。${buildAngleLabel(params)}。`
}

/** Original previewTransform formula (canvas-node-angle-dialog.tsx). */
export function anglePreviewTransform(params: ImageAngleParams): string {
  const p = normalizeImageAngleParams(params)
  const scale = 1.08 - p.cameraDistance * 0.035 + (p.wideAngle ? -0.08 : 0)
  return `perspective(520px) rotateY(${p.horizontalAngle * -0.45}deg) rotateX(${p.pitchAngle * 0.35}deg) scale(${Math.max(0.72, Math.min(1.08, scale))})`
}

/**
 * The paid angle edit only accepts the CURRENT primary image, referenced by an
 * absolute URL on this site (`/images/...`). Relative URLs must be resolved by
 * the caller first. External/data/blob URLs are rejected here so the server
 * never fetches a third-party URL for this flow.
 */
export function angleSourceProblem(absoluteUrl: string, origin: string): string {
  const raw = String(absoluteUrl || '').trim()
  let parsed: URL
  try {
    parsed = new URL(raw)
  } catch {
    return '当前图片地址不是绝对地址，无法用于 AI 多角度'
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return 'AI 多角度仅支持 http(s) 图片地址，请重新上传当前图片'
  }
  let siteOrigin = String(origin || '').trim()
  try { siteOrigin = new URL(siteOrigin).origin } catch { /* keep the raw origin for a safe comparison */ }
  if (!siteOrigin || parsed.origin !== siteOrigin || parsed.username || parsed.password) {
    return 'AI 多角度只使用当前主图，且必须是本站同源图片；外链图片请先上传到本站'
  }
  if (parsed.search || parsed.hash) {
    return '当前图片地址带有查询参数或锚点，无法用于 AI 多角度；请重新上传当前图片'
  }
  if (!parsed.pathname.startsWith('/images/')) {
    return 'AI 多角度仅支持本站 /images/ 图片地址，请重新上传当前图片'
  }
  return ''
}

export interface CanvasAngleResultImage {
  url: string
  width?: number
  height?: number
}

/** What the dialog emits after ONE successful paid edit request. */
export interface CanvasAngleResult {
  params: ImageAngleParams
  prompt: string
  model: string
  size: string
  quality: string
  sourceUrl: string
  images: CanvasAngleResultImage[]
}

export type CanvasAngleApplyReason = 'not-image' | 'no-images' | 'stale'

export interface CanvasAngleApplyOutcome {
  applied: boolean
  reason?: CanvasAngleApplyReason
  imageIds: string[]
}

export interface CanvasAngleApplyInput {
  /** Primary image id when the dialog opened; any change rejects the result. */
  expectedImageId: string
  /** Primary image URL exactly as stored on the node when the dialog opened. */
  expectedImageUrl: string
  prompt: string
  model: string
  size: string
  quality: string
  params: ImageAngleParams
  /** Absolute same-origin URL that was the only image sent to the edit model. */
  sourceUrl: string
  images: CanvasAngleResultImage[]
  /** Test-only image id override, parallel to `images`. */
  imageIds?: string[]
}

const CANVAS_ANGLE_KEPT_OLD_IMAGES = 12

function validNodeImages(node: CanvasNodeData): CanvasImageResult[] {
  return (node.metadata.images || []).filter((image): image is CanvasImageResult =>
    !!image && typeof image.url === 'string' && image.url.length > 0)
}

function primaryNodeImage(node: CanvasNodeData): CanvasImageResult | null {
  const images = validNodeImages(node)
  return images.find((image) => image.id === node.metadata.primaryImageId) || images[0] || null
}

/**
 * Apply the signed-in user's confirm click result to its original image node.
 *
 * - stale guard: the node's primary image id + absolute URL must still be the
 *   ones the dialog previewed; otherwise the paid result is NOT written.
 * - append convention mirrors generateForNode's edit path: keep the last 12
 *   old images, append the new ones, then make the first reply the primary.
 * - one caller-side `takeSnapshot()` / `rememberSnapshot()` wraps this call, so
 *   this helper never touches the undo stacks itself.
 */
export function applyAngleResultToNode(node: CanvasNodeData, input: CanvasAngleApplyInput): CanvasAngleApplyOutcome {
  if (!node || node.type !== 'image') return { applied: false, reason: 'not-image', imageIds: [] }
  const results = (input.images || []).filter((image) =>
    !!image && typeof image.url === 'string' && image.url.trim().length > 0)
  if (!results.length) return { applied: false, reason: 'no-images', imageIds: [] }

  const primary = primaryNodeImage(node)
  if (!primary || primary.id !== input.expectedImageId || primary.url !== input.expectedImageUrl) {
    return { applied: false, reason: 'stale', imageIds: [] }
  }

  const previous = validNodeImages(node).slice(-CANVAS_ANGLE_KEPT_OLD_IMAGES)
  const images: CanvasImageResult[] = results.map((image, index) => ({
    id: input.imageIds?.[index] || makeCanvasId('img'),
    url: image.url,
    ...(Number(image.width) > 0 ? { naturalWidth: Number(image.width) } : {}),
    ...(Number(image.height) > 0 ? { naturalHeight: Number(image.height) } : {}),
  }))

  node.metadata.images = [...previous, ...images]
  node.metadata.primaryImageId = images[0].id
  node.metadata.status = 'success'
  node.metadata.prompt = input.prompt
  node.metadata.model = input.model
  node.metadata.size = input.size
  node.metadata.quality = input.quality
  node.metadata.count = 1
  node.metadata.generationType = 'edit'
  node.metadata.imageEditMode = 'angle'
  node.metadata.angleParams = normalizeImageAngleParams(input.params)
  // Record only the one image that was actually sent (the current primary).
  node.metadata.references = [{ kind: 'image', url: input.sourceUrl }]
  node.metadata.errorDetails = ''
  delete node.metadata.generationStartedAt

  return { applied: true, imageIds: images.map((image) => image.id) }
}
