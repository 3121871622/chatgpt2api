/**
 * Pure helpers shared by the Canvas image tools (local upscale / cutout handoff
 * / local rectangular crop). Keeping the geometry and node mutation here lets
 * the Vue components stay thin and makes the behaviour testable in Node.
 */
import { makeCanvasId } from './document'
import type { CanvasImageResult, CanvasNodeData } from './types'

export interface CropSelection {
  x: number
  y: number
  width: number
  height: number
}

export interface CropPixelRect {
  x: number
  y: number
  width: number
  height: number
}

export type CropHandle = 'nw' | 'ne' | 'sw' | 'se'

export const CANVAS_CUTOUT_HANDOFF_KEY = 'qm_canvas_cutout_handoff'
export const CANVAS_CUTOUT_HANDOFF_TTL_MS = 30 * 60 * 1000
export const CANVAS_IMAGE_TOOL_HISTORY_LIMIT = 24
/** Smaller selections cannot be cropped reliably (and are hard to hit on touch). */
export const MIN_CROP_PIXELS = 8

const ZERO_RECT: CropPixelRect = { x: 0, y: 0, width: 0, height: 0 }

function clampNumber(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min
  return Math.min(Math.max(value, min), Math.max(min, max))
}

// ------------------------------------------------------------------ crop math

/** Centered 80% selection, the safe starting point after an image loads. */
export function createDefaultCropSelection(): CropSelection {
  return { x: 0.1, y: 0.1, width: 0.8, height: 0.8 }
}

/** Clamp a fractional selection back inside the unit square. */
export function normalizeCropSelection(selection: CropSelection): CropSelection {
  const x = clampNumber(Number(selection?.x), 0, 1)
  const y = clampNumber(Number(selection?.y), 0, 1)
  const width = clampNumber(Number(selection?.width), 0, 1 - x)
  const height = clampNumber(Number(selection?.height), 0, 1 - y)
  return { x, y, width, height }
}

/** Selection between two drag points in fractional image coordinates. */
export function cropSelectionFromDrag(
  start: { x: number; y: number },
  end: { x: number; y: number },
): CropSelection {
  const x1 = clampNumber(Math.min(start.x, end.x), 0, 1)
  const y1 = clampNumber(Math.min(start.y, end.y), 0, 1)
  const x2 = clampNumber(Math.max(start.x, end.x), 0, 1)
  const y2 = clampNumber(Math.max(start.y, end.y), 0, 1)
  return { x: x1, y: y1, width: x2 - x1, height: y2 - y1 }
}

/**
 * Convert a fractional selection to natural-image pixels. Rounding happens at
 * the edges (not on width/height) so an edge-to-edge selection always spans the
 * whole image. Returns a zero rect when the source size or selection is empty.
 */
export function cropSelectionToPixels(
  selection: CropSelection,
  naturalWidth: number,
  naturalHeight: number,
): CropPixelRect {
  const width = Math.floor(Number(naturalWidth))
  const height = Math.floor(Number(naturalHeight))
  if (!(width > 0 && height > 0)) return { ...ZERO_RECT }
  const normalized = normalizeCropSelection(selection)
  const x1 = clampNumber(Math.round(normalized.x * width), 0, width)
  const y1 = clampNumber(Math.round(normalized.y * height), 0, height)
  const x2 = clampNumber(Math.round((normalized.x + normalized.width) * width), x1, width)
  const y2 = clampNumber(Math.round((normalized.y + normalized.height) * height), y1, height)
  if (x2 - x1 < 1 || y2 - y1 < 1) return { ...ZERO_RECT }
  return { x: x1, y: y1, width: x2 - x1, height: y2 - y1 }
}

export function isUsableCropRect(rect: CropPixelRect, minPixels = MIN_CROP_PIXELS): boolean {
  return Number.isFinite(rect.x) && Number.isFinite(rect.y) &&
    Number.isFinite(rect.width) && Number.isFinite(rect.height) &&
    rect.x >= 0 && rect.y >= 0 && rect.width >= minPixels && rect.height >= minPixels
}

/** Inverse of cropSelectionToPixels, used by the pixel-size inputs. */
export function pixelRectToCropSelection(
  rect: CropPixelRect,
  naturalWidth: number,
  naturalHeight: number,
): CropSelection {
  const width = Math.floor(Number(naturalWidth))
  const height = Math.floor(Number(naturalHeight))
  if (!(width > 0 && height > 0)) return createDefaultCropSelection()
  const x1 = clampNumber(Math.round(Number(rect.x)), 0, width)
  const y1 = clampNumber(Math.round(Number(rect.y)), 0, height)
  const x2 = clampNumber(Math.round(Number(rect.x) + Number(rect.width)), x1, width)
  const y2 = clampNumber(Math.round(Number(rect.y) + Number(rect.height)), y1, height)
  return {
    x: x1 / width,
    y: y1 / height,
    width: Math.max(0, x2 - x1) / width,
    height: Math.max(0, y2 - y1) / height,
  }
}

export function moveCropSelection(selection: CropSelection, dx: number, dy: number): CropSelection {
  const normalized = normalizeCropSelection(selection)
  return {
    x: clampNumber(normalized.x + dx, 0, 1 - normalized.width),
    y: clampNumber(normalized.y + dy, 0, 1 - normalized.height),
    width: normalized.width,
    height: normalized.height,
  }
}

/**
 * Resize a selection by dragging one corner. `minWidth` / `minHeight` are in
 * fractional units (the component converts MIN_CROP_PIXELS to fractions using
 * the natural image size). The opposite edge stays anchored.
 */
export function resizeCropSelection(
  selection: CropSelection,
  handle: CropHandle,
  dx: number,
  dy: number,
  minWidth = 0,
  minHeight = 0,
): CropSelection {
  const normalized = normalizeCropSelection(selection)
  const minW = clampNumber(minWidth, 0, 1)
  const minH = clampNumber(minHeight, 0, 1)
  let left = normalized.x
  let top = normalized.y
  let right = normalized.x + normalized.width
  let bottom = normalized.y + normalized.height

  if (handle === 'nw' || handle === 'sw') {
    left = clampNumber(left + dx, 0, Math.max(0, right - minW))
  } else {
    right = clampNumber(right + dx, Math.min(1, left + minW), 1)
  }
  if (handle === 'nw' || handle === 'ne') {
    top = clampNumber(top + dy, 0, Math.max(0, bottom - minH))
  } else {
    bottom = clampNumber(bottom + dy, Math.min(1, top + minH), 1)
  }
  return { x: left, y: top, width: right - left, height: bottom - top }
}

// ---------------------------------------------------------- node image tools

export interface CanvasImageToolRecord {
  tool: 'upscale' | 'crop'
  at: string
  dedupeKey: string
  sourceUrl: string
  sourceImageId?: string
  resultImageId: string
  resultUrl: string
  width?: number
  height?: number
  prompt?: string
  factor?: 2 | 4
  rect?: CropPixelRect
}

export interface ImageToolApplyInput {
  tool: 'upscale' | 'crop'
  resultUrl: string
  sourceUrl?: string
  sourceImageId?: string
  naturalWidth?: number
  naturalHeight?: number
  prompt?: string
  factor?: 2 | 4
  rect?: CropPixelRect
  /** Override for tests; production uses makeCanvasId('img'). */
  imageId?: string
}

export interface ImageToolApplyOutcome {
  applied: boolean
  duplicate: boolean
  imageId: string
  record?: CanvasImageToolRecord
}

/**
 * A retried tool run from the same source should not append the same logical
 * result again. Upscale is keyed by source + factor (2x and 4x are distinct
 * results); crop is keyed by source + the exact pixel rectangle.
 */
export function imageToolDedupeKey(input: {
  tool: 'upscale' | 'crop'
  sourceUrl?: string
  factor?: 2 | 4
  rect?: CropPixelRect
}): string {
  if (input.tool === 'upscale') return `upscale|${input.sourceUrl || ''}|${input.factor ?? ''}`
  const rect = input.rect
  return `crop|${input.sourceUrl || ''}|${rect ? `${rect.x},${rect.y},${rect.width},${rect.height}` : ''}`
}

function imageToolHistory(node: CanvasNodeData): CanvasImageToolRecord[] {
  const raw = node.metadata.imageTools
  if (!Array.isArray(raw)) return []
  return raw.filter((entry): entry is CanvasImageToolRecord =>
    !!entry && typeof entry === 'object' && typeof (entry as CanvasImageToolRecord).resultImageId === 'string')
}

/**
 * Append a tool result to an image node without discarding any existing
 * metadata: older images stay, the newest result becomes primary, and a compact
 * provenance record (source URL, prompt, factor/rect) is kept for later tools.
 *
 * `status` is only promoted to success when nothing else is loading. If a
 * generation is still running, the existing loading bookkeeping (and its
 * `generationStartedAt`) is intentionally left untouched.
 */
export function applyImageToolToNode(node: CanvasNodeData, input: ImageToolApplyInput): ImageToolApplyOutcome {
  if (!node || node.type !== 'image') return { applied: false, duplicate: false, imageId: '' }
  const resultUrl = String(input.resultUrl || '').trim()
  if (!resultUrl) return { applied: false, duplicate: false, imageId: '' }
  const dedupeKey = imageToolDedupeKey(input)
  const history = imageToolHistory(node)
  const previous = history.find((entry) => entry.dedupeKey === dedupeKey)
  if (previous) {
    return { applied: false, duplicate: true, imageId: previous.resultImageId, record: previous }
  }

  const images: CanvasImageResult[] = Array.isArray(node.metadata.images) ? [...node.metadata.images] : []
  let target = images.find((image) => image && image.url === resultUrl)
  if (!target) {
    target = {
      id: input.imageId || makeCanvasId('img'),
      url: resultUrl,
      ...(Number(input.naturalWidth) > 0 ? { naturalWidth: Number(input.naturalWidth) } : {}),
      ...(Number(input.naturalHeight) > 0 ? { naturalHeight: Number(input.naturalHeight) } : {}),
    }
    images.push(target)
  }
  node.metadata.images = images
  node.metadata.primaryImageId = target.id
  if (node.metadata.status !== 'loading') {
    node.metadata.status = 'success'
    node.metadata.errorDetails = ''
  }
  const record: CanvasImageToolRecord = {
    tool: input.tool,
    at: new Date().toISOString(),
    dedupeKey,
    sourceUrl: String(input.sourceUrl || ''),
    ...(input.sourceImageId ? { sourceImageId: input.sourceImageId } : {}),
    resultImageId: target.id,
    resultUrl: target.url,
    ...(Number(input.naturalWidth) > 0 ? { width: Number(input.naturalWidth) } : {}),
    ...(Number(input.naturalHeight) > 0 ? { height: Number(input.naturalHeight) } : {}),
    prompt: String(input.prompt ?? ''),
    ...(input.factor ? { factor: input.factor } : {}),
    ...(input.rect ? { rect: { ...input.rect } } : {}),
  }
  node.metadata.imageTools = [...history, record].slice(-CANVAS_IMAGE_TOOL_HISTORY_LIMIT)
  return { applied: true, duplicate: false, imageId: target.id, record }
}

// ------------------------------------------------------------- cutout handoff

export interface CanvasCutoutHandoff {
  canvasId: string
  url: string
  width: number
  height: number
  sourceUrl: string
  at: number
}

/** Query for the Canvas → Cutout deep link. `canvas` is what lets Cutout offer 插回画布. */
export function canvasCutoutQuery(canvasId: string, imageUrl: string): Record<string, string> {
  return { from: imageUrl, return: 'canvas', ...(canvasId ? { canvas: canvasId } : {}) }
}

export function parseCanvasCutoutHandoff(
  raw: string | null | undefined,
  now = Date.now(),
): CanvasCutoutHandoff | null {
  if (!raw) return null
  let value: unknown
  try { value = JSON.parse(raw) } catch { return null }
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const entry = value as Record<string, unknown>
  const canvasId = typeof entry.canvasId === 'string' ? entry.canvasId.trim() : ''
  const url = typeof entry.url === 'string' ? entry.url.trim() : ''
  if (!canvasId || !url) return null
  const at = Number(entry.at)
  if (!Number.isFinite(at) || at <= 0) return null
  if (at > now + 60_000 || now - at > CANVAS_CUTOUT_HANDOFF_TTL_MS) return null
  return {
    canvasId,
    url,
    width: Math.max(0, Math.round(Number(entry.width) || 0)),
    height: Math.max(0, Math.round(Number(entry.height) || 0)),
    sourceUrl: typeof entry.sourceUrl === 'string' ? entry.sourceUrl : '',
    at,
  }
}

// ------------------------------------------------------------- mask repaint

/** Same wording Klong sends when an edit request carries a mask. */
export const CANVAS_MASK_INSTRUCTION = '已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。'

/**
 * Added after the legacy instruction (which is kept verbatim so existing
 * prompts / Klong behaviour stay recognisable). The local alpha-lock composite
 * in maskComposite.ts is the hard guarantee; this stronger wording is the
 * first line of defence that makes the model itself respect the painted area.
 */
export const CANVAS_MASK_STRICT_INSTRUCTION = [
  '严格锁区要求（必须遵守）：',
  '1. 只有蒙版中完全透明（alpha=0）的区域是唯一允许重绘的区域；白色不透明（alpha=255）的区域必须严格原样保留，不得改动任何像素。',
  '2. 半透明羽化区域只做自然过渡融合，不得把修改扩散到透明区域之外。',
  '3. 不要改变未涂抹区域的主体、构图、文字、光影、颜色、材质、透视或细节；不要重绘、重排、裁剪或扩展整张图。',
  '4. 透明区域之外一律沿用原图像素；只按上面的修改要求改动透明区域内部。',
].join('\n')

/**
 * The prompt shown in the panel stays untouched; only the submitted copy gets
 * the "repaint the transparent mask area only" instruction (plus the strict
 * anchor above) appended. An empty prompt returns '' so callers keep their
 * existing "请先输入提示词" validation. The user's own prompt is never rewritten.
 */
export function canvasMaskPrompt(prompt: string): string {
  const text = String(prompt ?? '').trim()
  if (!text) return ''
  return `${text}\n\n${CANVAS_MASK_INSTRUCTION}\n${CANVAS_MASK_STRICT_INSTRUCTION}`
}

export interface CanvasMaskSource {
  nodeId: string
  /** Image id inside `metadata.images` that was the primary image when painted. */
  sourceImageId: string
  /** Normalized absolute URL of that primary image. */
  sourceUrl: string
}

export interface CanvasMaskTarget {
  nodeId: string
  imageId: string
  imageUrl: string
}

/**
 * A Canvas mask is bound to the exact node AND primary image it was painted
 * on. Switching thumbnails / upscaling / cropping changes the primary image,
 * so an old mask must never be uploaded against the new picture.
 */
export function canvasMaskSourceMatches(
  mask: CanvasMaskSource | null | undefined,
  target: CanvasMaskTarget | null | undefined,
): boolean {
  if (!mask || !target) return false
  return Boolean(mask.nodeId) && mask.nodeId === target.nodeId
    && Boolean(mask.sourceImageId) && mask.sourceImageId === target.imageId
    && Boolean(mask.sourceUrl) && mask.sourceUrl === target.imageUrl
}

export interface CanvasMaskGuardInput {
  nodeType: string
  nodeId: string
  imageId: string
  imageUrl: string
  mask: CanvasMaskSource | null | undefined
  supportsMask: boolean
}

/**
 * User-facing reason the pending mask cannot be submitted; '' means the
 * request may proceed. The generator panel renders this message AND
 * generateForNode re-checks it before building a request, so an unsupported
 * model or a stale source image can never produce a paid edit call.
 */
export function canvasMaskBlockReason(input: CanvasMaskGuardInput): string {
  const mask = input.mask
  if (!mask) return ''
  if (input.nodeType !== 'image') return '局部重绘蒙版只能用于图片节点，请清除蒙版后重试。'
  if (mask.nodeId !== input.nodeId) return '局部重绘蒙版属于其他节点，请清除蒙版后重试。'
  if (!input.imageId || !input.imageUrl) return '当前节点没有可用图片，请清除局部重绘蒙版后重试。'
  if (!canvasMaskSourceMatches(mask, { nodeId: input.nodeId, imageId: input.imageId, imageUrl: input.imageUrl })) {
    return '当前主图已变化，请重新绘制或清除局部重绘蒙版。'
  }
  if (!input.supportsMask) return '当前模型不支持蒙版局部重绘，请更换支持蒙版的模型或清除蒙版。'
  return ''
}
