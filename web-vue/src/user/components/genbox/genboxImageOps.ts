/**
 * Pure geometry / sizing helpers for GenBox's local (no-model, no-billing)
 * crop, rotate and flip tools. No DOM or Vue imports so the same functions
 * can be asserted directly under Node's TypeScript type stripping.
 */

export type Size = { width: number; height: number }
export type Point = { x: number; y: number }
export type PixelRect = { x: number; y: number; width: number; height: number }
export type CropField = 'x' | 'y' | 'width' | 'height'
export type CropHandle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
export type LocalTransform = 'rotate-cw' | 'rotate-180' | 'flip-h' | 'flip-v'

/** A rendered <img>/stage box measured in CSS pixels (getBoundingClientRect). */
export type ClientBox = { left: number; top: number; width: number; height: number }

export type RectPercent = { left: number; top: number; width: number; height: number }

export type TransformDrawPlan = {
  translateX: number
  translateY: number
  rotateDeg: number
  scaleX: number
  scaleY: number
  drawWidth: number
  drawHeight: number
}

/**
 * What a local-edit dialog hands back to the view after the user confirms.
 * `file` is the exact bytes that will be uploaded by the next edit request.
 */
export type LocalImageEditResult = {
  file: File
  width: number
  height: number
  action: string
}

export const CROP_HANDLES: CropHandle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
export const CROP_HANDLE_LABELS: Record<CropHandle, string> = {
  nw: '左上', n: '上', ne: '右上', e: '右', se: '右下', s: '下', sw: '左下', w: '左',
}
/** Smallest crop side we allow (the source dimensions may be smaller). */
export const MIN_CROP_PIXELS = 8

/**
 * Browsers cap canvas dimensions differently (mobile Safari is the tightest).
 * Above these limits local exports are proportionally downscaled instead of
 * silently failing or exhausting memory.
 */
export const LOCAL_IMAGE_MAX_SIDE = 8192
export const LOCAL_IMAGE_MAX_PIXELS = 33_554_432

export const LOCAL_TRANSFORMS: { id: LocalTransform; label: string }[] = [
  { id: 'rotate-cw', label: '顺时针 90°' },
  { id: 'rotate-180', label: '旋转 180°' },
  { id: 'flip-h', label: '水平翻转' },
  { id: 'flip-v', label: '垂直翻转' },
]
export const LOCAL_TRANSFORM_LABELS: Record<LocalTransform, string> = {
  'rotate-cw': '顺时针 90°',
  'rotate-180': '旋转 180°',
  'flip-h': '水平翻转',
  'flip-v': '垂直翻转',
}

export function clampNumber(value: number, min: number, max: number): number {
  const low = Math.min(min, max)
  const high = Math.max(min, max)
  if (!Number.isFinite(value)) return low
  return Math.min(high, Math.max(low, value))
}

function positiveInt(value: number, fallback = 1): number {
  return Math.max(1, Math.round(Number.isFinite(value) ? value : fallback))
}

/**
 * Fit an export canvas into the safe limits, preserving aspect ratio. Never
 * upscales: dimensions already within the limits are returned unchanged.
 */
export function fitImageSize(
  width: number,
  height: number,
  maxSide = LOCAL_IMAGE_MAX_SIDE,
  maxPixels = LOCAL_IMAGE_MAX_PIXELS,
): Size {
  const w = positiveInt(width)
  const h = positiveInt(height)
  const sideLimit = Math.max(1, maxSide)
  const pixelLimit = Math.max(1, maxPixels)
  const scale = Math.min(1, sideLimit / w, sideLimit / h, Math.sqrt(pixelLimit / (w * h)))
  if (scale >= 1) return { width: w, height: h }
  // Floor (not round) so rounding can never push the canvas back over a cap.
  return { width: Math.max(1, Math.floor(w * scale)), height: Math.max(1, Math.floor(h * scale)) }
}

/** Clockwise 90° swaps width and height; 180° and flips keep them. */
export function transformedSize(size: Size, transform: LocalTransform): Size {
  const width = positiveInt(size.width)
  const height = positiveInt(size.height)
  return transform === 'rotate-cw' ? { width: height, height: width } : { width, height }
}

/**
 * Canvas transform sequence for one local transform. The caller does, in
 * order: translate -> rotate(rotateDeg) -> scale -> drawImage(0, 0, drawWidth,
 * drawHeight). rotate-cw draws a (height × width) box that becomes the full
 * (width × height) target after the clockwise rotation.
 */
export function transformDrawPlan(transform: LocalTransform, target: Size): TransformDrawPlan {
  const width = positiveInt(target.width)
  const height = positiveInt(target.height)
  const base: TransformDrawPlan = {
    translateX: 0, translateY: 0, rotateDeg: 0, scaleX: 1, scaleY: 1, drawWidth: width, drawHeight: height,
  }
  switch (transform) {
    case 'rotate-cw':
      return { ...base, translateX: width, rotateDeg: 90, drawWidth: height, drawHeight: width }
    case 'rotate-180':
      return { ...base, translateX: width, translateY: height, rotateDeg: 180 }
    case 'flip-h':
      return { ...base, translateX: width, scaleX: -1 }
    case 'flip-v':
      return { ...base, translateY: height, scaleY: -1 }
  }
}

/** Clamp a pixel crop rectangle into the image and enforce a minimum size. */
export function clampPixelRect(
  rect: PixelRect,
  bounds: Size,
  minSize = MIN_CROP_PIXELS,
): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const minWidth = Math.min(positiveInt(minSize), width)
  const minHeight = Math.min(positiveInt(minSize), height)
  const croppedWidth = clampNumber(Number.isFinite(rect.width) ? Math.round(rect.width) : width, minWidth, width)
  const croppedHeight = clampNumber(Number.isFinite(rect.height) ? Math.round(rect.height) : height, minHeight, height)
  const x = clampNumber(Number.isFinite(rect.x) ? Math.round(rect.x) : 0, 0, width - croppedWidth)
  const y = clampNumber(Number.isFinite(rect.y) ? Math.round(rect.y) : 0, 0, height - croppedHeight)
  return { x: Math.round(x), y: Math.round(y), width: croppedWidth, height: croppedHeight }
}

/** Centered 80% starting selection, clamped for tiny images. */
export function defaultCropRect(bounds: Size): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const insetX = Math.round(width * 0.1)
  const insetY = Math.round(height * 0.1)
  return clampPixelRect(
    {
      x: insetX,
      y: insetY,
      width: Math.max(1, width - insetX * 2),
      height: Math.max(1, height - insetY * 2),
    },
    { width, height },
    1,
  )
}

/**
 * New selection created by dragging from `anchor` to `pointer`. The result is
 * clamped into the image and grows away from the anchor to at least minSize.
 */
export function dragCropRect(
  anchor: Point,
  pointer: Point,
  bounds: Size,
  minSize = MIN_CROP_PIXELS,
): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const minWidth = Math.min(positiveInt(minSize), width)
  const minHeight = Math.min(positiveInt(minSize), height)
  const ax = clampNumber(Math.round(anchor.x), 0, width)
  const ay = clampNumber(Math.round(anchor.y), 0, height)
  const px = clampNumber(Math.round(pointer.x), 0, width)
  const py = clampNumber(Math.round(pointer.y), 0, height)
  let left = Math.min(ax, px)
  let right = Math.max(ax, px)
  let top = Math.min(ay, py)
  let bottom = Math.max(ay, py)
  if (right - left < minWidth) {
    if (px >= ax) {
      right = Math.min(width, left + minWidth)
      left = right - minWidth
    } else {
      left = Math.max(0, right - minWidth)
      right = left + minWidth
    }
  }
  if (bottom - top < minHeight) {
    if (py >= ay) {
      bottom = Math.min(height, top + minHeight)
      top = bottom - minHeight
    } else {
      top = Math.max(0, bottom - minHeight)
      bottom = top + minHeight
    }
  }
  return { x: left, y: top, width: right - left, height: bottom - top }
}

/** Move a selection by a pixel delta without leaving the image. */
export function moveCropRect(rect: PixelRect, dx: number, dy: number, bounds: Size): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const start = clampPixelRect(rect, { width, height }, 1)
  const x = clampNumber(Math.round(start.x + (Number.isFinite(dx) ? dx : 0)), 0, width - start.width)
  const y = clampNumber(Math.round(start.y + (Number.isFinite(dy) ? dy : 0)), 0, height - start.height)
  return { ...start, x, y }
}

/** Drag one of the 8 handles to `pointer`, clamped to the image and minimum size. */
export function resizeCropRect(
  rect: PixelRect,
  handle: CropHandle,
  pointer: Point,
  bounds: Size,
  minSize = MIN_CROP_PIXELS,
): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const minWidth = Math.min(positiveInt(minSize), width)
  const minHeight = Math.min(positiveInt(minSize), height)
  const start = clampPixelRect(rect, { width, height }, minSize)
  let left = start.x
  let right = start.x + start.width
  let top = start.y
  let bottom = start.y + start.height
  const px = clampNumber(Math.round(pointer.x), 0, width)
  const py = clampNumber(Math.round(pointer.y), 0, height)
  if (handle.includes('w')) left = clampNumber(px, 0, right - minWidth)
  if (handle.includes('e')) right = clampNumber(px, left + minWidth, width)
  if (handle.includes('n')) top = clampNumber(py, 0, bottom - minHeight)
  if (handle.includes('s')) bottom = clampNumber(py, top + minHeight, height)
  return { x: left, y: top, width: right - left, height: bottom - top }
}

/** Arrow-key equivalent of dragging a handle: nudge it by a pixel delta. */
export function nudgeCropHandle(
  rect: PixelRect,
  handle: CropHandle,
  dx: number,
  dy: number,
  bounds: Size,
  minSize = MIN_CROP_PIXELS,
): PixelRect {
  const x = handle.includes('w') ? rect.x + dx : handle.includes('e') ? rect.x + rect.width + dx : rect.x
  const y = handle.includes('n') ? rect.y + dy : handle.includes('s') ? rect.y + rect.height + dy : rect.y
  return resizeCropRect(rect, handle, { x, y }, bounds, minSize)
}

/** Update one numeric field, keeping the other edges anchored and in bounds. */
export function updateCropRectField(
  rect: PixelRect,
  field: CropField,
  value: number,
  bounds: Size,
  minSize = MIN_CROP_PIXELS,
): PixelRect {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  const minWidth = Math.min(positiveInt(minSize), width)
  const minHeight = Math.min(positiveInt(minSize), height)
  const start = clampPixelRect(rect, { width, height }, minSize)
  if (!Number.isFinite(value)) return start
  const next = Math.round(value)
  switch (field) {
    case 'x':
      return { ...start, x: clampNumber(next, 0, width - start.width) }
    case 'y':
      return { ...start, y: clampNumber(next, 0, height - start.height) }
    case 'width':
      return { ...start, width: clampNumber(next, minWidth, width - start.x) }
    case 'height':
      return { ...start, height: clampNumber(next, minHeight, height - start.y) }
  }
}

/** Selection rectangle as percentages of the image (for CSS positioning). */
export function rectPercent(rect: PixelRect, bounds: Size): RectPercent {
  const width = positiveInt(bounds.width)
  const height = positiveInt(bounds.height)
  return {
    left: clampNumber((rect.x / width) * 100, 0, 100),
    top: clampNumber((rect.y / height) * 100, 0, 100),
    width: clampNumber((rect.width / width) * 100, 0, 100),
    height: clampNumber((rect.height / height) * 100, 0, 100),
  }
}

/**
 * Convert a pointer's client coordinates into natural-image pixels. This is
 * the "裁剪坐标换算": CSS scales the preview, the export uses natural pixels.
 */
export function imagePointFromClient(
  clientX: number,
  clientY: number,
  box: ClientBox,
  natural: Size,
): Point {
  const width = positiveInt(natural.width)
  const height = positiveInt(natural.height)
  const x = box.width > 0 ? ((clientX - box.left) / box.width) * width : 0
  const y = box.height > 0 ? ((clientY - box.top) / box.height) * height : 0
  return { x: clampNumber(x, 0, width), y: clampNumber(y, 0, height) }
}
