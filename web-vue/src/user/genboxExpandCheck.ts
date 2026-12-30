/**
 * G11 helpers for the GenBox outpainting result check.
 *
 * The expanded canvas is built locally: the source image is centred inside
 * the target canvas at its natural (never upscaled) size. These helpers reuse
 * that geometry so the centre sample from the source lines up with the same
 * spot in the model's result. They stay framework-free so the geometry and
 * threshold math can be checked outside the browser.
 */

export interface PixelSize {
  width: number
  height: number
}

export interface PixelRect {
  x: number
  y: number
  width: number
  height: number
}

/** Only the middle 50% (on both axes) of the source image is sampled. */
export const CENTER_CROP_FRACTION = 0.5
/** Both centre crops are resampled to this square before comparing pixels. */
export const CENTER_SAMPLE_EDGE = 64
/**
 * Mean absolute RGB channel difference (0..255) above which the centre is
 * reported as likely redrawn. 24 leaves room for re-encoding and resampling
 * noise while still catching a genuinely different scene.
 */
export const CENTER_MEAN_DIFF_THRESHOLD = 24
export const MAX_EXPANDED_EDGE = 2048

export function validPixelSize(size: PixelSize | null | undefined): size is PixelSize {
  return (
    !!size &&
    Number.isFinite(size.width) &&
    Number.isFinite(size.height) &&
    size.width > 0 &&
    size.height > 0
  )
}

/** Mirrors the target size calculation used by the expand form. */
export function computeExpandedTarget(
  source: PixelSize,
  direction: 'all' | 'horizontal' | 'vertical',
  percent: number,
): PixelSize {
  if (!validPixelSize(source)) return { width: 0, height: 0 }
  const factor = 1 + (percent / 100) * 2
  let width = direction === 'vertical' ? source.width : Math.round(source.width * factor)
  let height = direction === 'horizontal' ? source.height : Math.round(source.height * factor)
  const scale = Math.min(1, MAX_EXPANDED_EDGE / Math.max(width, height))
  width = Math.max(1, Math.round(width * scale))
  height = Math.max(1, Math.round(height * scale))
  return { width, height }
}

/** Where drawExpanded() paints the unmodified source inside the target canvas. */
export function sourcePlacement(target: PixelSize, source: PixelSize): PixelRect {
  if (!validPixelSize(target) || !validPixelSize(source)) return { x: 0, y: 0, width: 0, height: 0 }
  const scale = Math.min(1, target.width / source.width, target.height / source.height)
  const width = Math.round(source.width * scale)
  const height = Math.round(source.height * scale)
  return {
    x: Math.round((target.width - width) / 2),
    y: Math.round((target.height - height) / 2),
    width,
    height,
  }
}

/** Central crop of a rectangle; fractional coordinates are fine for drawImage. */
export function centerCrop(rect: PixelRect, fraction = CENTER_CROP_FRACTION): PixelRect {
  const width = Math.max(1, Math.round(rect.width * fraction))
  const height = Math.max(1, Math.round(rect.height * fraction))
  return {
    x: rect.x + (rect.width - width) / 2,
    y: rect.y + (rect.height - height) / 2,
    width,
    height,
  }
}

/** Remap a rectangle from the expected target size to the actual result size. */
export function scaleRect(rect: PixelRect, from: PixelSize, to: PixelSize): PixelRect {
  if (!validPixelSize(from) || !validPixelSize(to)) return { x: 0, y: 0, width: 0, height: 0 }
  const scaleX = to.width / from.width
  const scaleY = to.height / from.height
  return {
    x: rect.x * scaleX,
    y: rect.y * scaleY,
    width: rect.width * scaleX,
    height: rect.height * scaleY,
  }
}

/**
 * Source crop (in source-image pixels) and result crop (in result pixels) that
 * describe the same central area. The source crop is mapped through the
 * placement rectangle in the expected canvas and then into actual result
 * pixels, so a uniformly resized result is still compared fairly.
 *
 * Returns null when the data is incomplete so callers can degrade to "not
 * sampled" rather than raise a false positive.
 */
export function centerSampleRects(
  expectedTarget: PixelSize,
  actualResult: PixelSize,
  source: PixelSize,
  placementOverride?: PixelRect | null,
): { source: PixelRect; output: PixelRect } | null {
  if (!validPixelSize(expectedTarget) || !validPixelSize(actualResult) || !validPixelSize(source)) return null
  // When the user dragged/scaled the source inside the target, verify against
  // that same placement instead of assuming the default centred fit.
  const placement = validPixelSize(placementOverride) ? placementOverride : sourcePlacement(expectedTarget, source)
  if (!validPixelSize(placement)) return null
  const sourceCrop = centerCrop({ x: 0, y: 0, width: source.width, height: source.height })
  const scaleX = placement.width / source.width
  const scaleY = placement.height / source.height
  const expectedRect = {
    x: placement.x + sourceCrop.x * scaleX,
    y: placement.y + sourceCrop.y * scaleY,
    width: sourceCrop.width * scaleX,
    height: sourceCrop.height * scaleY,
  }
  const output = scaleRect(expectedRect, expectedTarget, actualResult)
  const inside = (rect: PixelRect, size: PixelSize) =>
    rect.x >= -0.001 &&
    rect.y >= -0.001 &&
    rect.width > 0 &&
    rect.height > 0 &&
    rect.x + rect.width <= size.width + 0.001 &&
    rect.y + rect.height <= size.height + 0.001
  if (!inside(sourceCrop, source) || !inside(output, actualResult)) return null
  return { source: sourceCrop, output }
}

/**
 * Mean absolute difference over the R, G and B channels of two RGBA buffers
 * already resampled to the same dimensions. Alpha is ignored because samples
 * are compared on a white background. The result is in 0..255; empty buffers
 * return 0 so callers never divide by zero.
 */
export function meanChannelDifference(first: ArrayLike<number>, second: ArrayLike<number>): number {
  const length = Math.min(first.length, second.length)
  let total = 0
  let channels = 0
  for (let i = 0; i + 3 < length; i += 4) {
    total += Math.abs(first[i] - second[i])
    total += Math.abs(first[i + 1] - second[i + 1])
    total += Math.abs(first[i + 2] - second[i + 2])
    channels += 3
  }
  return channels ? total / channels : 0
}
