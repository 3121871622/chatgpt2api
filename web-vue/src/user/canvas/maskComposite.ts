/**
 * Strict local lock compositing for Canvas 局部重绘 (mask repaint).
 *
 * The exported mask PNG (see KlongMaskEditor / maskFeather.ts) uses ALPHA as
 * its only signal:
 *   alpha 0   = painted / repaint (take the generated result)
 *   alpha 255 = untouched / protected (keep the original image pixels)
 *   0 < alpha < 255 = feathered edge, linear blend
 *
 * Canvas never trusts the model to honour that contract. After a masked edit
 * succeeds, the original image File (the one the mask was painted on), the mask
 * File and every generated result are decoded to RGBA, resampled to the
 * generated result's size and merged here, pixel by pixel:
 *
 *   out.rgb = round((orig.rgb * a + gen.rgb * (255 - a)) / 255),  a = mask alpha
 *   out.a   = round((orig.a   * a + gen.a   * (255 - a)) / 255)
 *
 * For alpha 255 this is byte-for-byte the original pixel; for alpha 0 it is
 * byte-for-byte the generated pixel. Mask RGB is ignored on purpose: an opaque
 * BLACK mask pixel still means "keep", and a transparent WHITE pixel still
 * means "repaint" — the black/white RGB channels must never flip the meaning.
 *
 * This module is dependency-free (no Vue, no DOM) so the pixel rules run in
 * plain Node assertions.
 */

export interface RgbaImageLike {
  data: Uint8ClampedArray | Uint8Array
  width: number
  height: number
}

export interface RgbaImage {
  data: Uint8ClampedArray
  width: number
  height: number
}

export type MaskCompositeErrorCode =
  | 'invalid-source'
  | 'invalid-original'
  | 'invalid-mask'
  | 'invalid-generated'
  | 'invalid-target'

export class MaskCompositeError extends Error {
  readonly code: MaskCompositeErrorCode

  constructor(code: MaskCompositeErrorCode, message: string) {
    super(message)
    this.name = 'MaskCompositeError'
    this.code = code
  }
}

/** Browsers cannot allocate canvases much beyond this per side. */
export const MASK_COMPOSITE_MAX_SIDE = 32768

function isValidSide(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value > 0 && value <= MASK_COMPOSITE_MAX_SIDE
}

function assertImage(
  image: RgbaImageLike | null | undefined,
  code: MaskCompositeErrorCode,
  message: string,
): asserts image is RgbaImageLike {
  const width = image?.width
  const height = image?.height
  const data = image?.data
  if (
    !image
    || !isValidSide(width)
    || !isValidSide(height)
    || !data
    || typeof data.length !== 'number'
    || data.length !== width * height * 4
  ) {
    throw new MaskCompositeError(code, message)
  }
}

function assertTarget(width: unknown, height: unknown, message: string): asserts width is number {
  if (!isValidSide(width) || !isValidSide(height)) throw new MaskCompositeError('invalid-target', message)
}

interface SampleCoord {
  i0: number
  i1: number
  frac: number
}

/** Pixel-centre bilinear coordinates, clamped to the nearest source border. */
function sampleCoord(dstIndex: number, srcSize: number, dstSize: number): SampleCoord {
  const raw = (dstIndex + 0.5) * srcSize / dstSize - 0.5
  const pos = Math.min(Math.max(raw, 0), srcSize - 1)
  const i0 = Math.floor(pos)
  return { i0, i1: Math.min(i0 + 1, srcSize - 1), frac: pos - i0 }
}

/**
 * Bilinear RGBA resample to an exact target size (independent of aspect ratio,
 * as required by "把原图/蒙版/生成结果按结果尺寸缩放"). The input is never
 * mutated; an equal-size source is returned as an independent exact copy.
 */
export function resampleRgba(source: RgbaImageLike, targetWidth: number, targetHeight: number): RgbaImage {
  assertImage(source, 'invalid-source', '待缩放的像素数据不可用')
  assertTarget(targetWidth, targetHeight, `缩放目标尺寸无效：${String(targetWidth)}×${String(targetHeight)}`)
  if (source.width === targetWidth && source.height === targetHeight) {
    return { data: new Uint8ClampedArray(source.data), width: targetWidth, height: targetHeight }
  }
  const out = new Uint8ClampedArray(targetWidth * targetHeight * 4)
  const columns: SampleCoord[] = []
  for (let x = 0; x < targetWidth; x += 1) columns.push(sampleCoord(x, source.width, targetWidth))
  for (let y = 0; y < targetHeight; y += 1) {
    const cy = sampleCoord(y, source.height, targetHeight)
    const wTop = 1 - cy.frac
    for (let x = 0; x < targetWidth; x += 1) {
      const cx = columns[x]
      const wLeft = 1 - cx.frac
      const w00 = wLeft * wTop
      const w01 = cx.frac * wTop
      const w10 = wLeft * cy.frac
      const w11 = cx.frac * cy.frac
      const i00 = (cy.i0 * source.width + cx.i0) * 4
      const i01 = (cy.i0 * source.width + cx.i1) * 4
      const i10 = (cy.i1 * source.width + cx.i0) * 4
      const i11 = (cy.i1 * source.width + cx.i1) * 4
      const outIndex = (y * targetWidth + x) * 4
      for (let channel = 0; channel < 4; channel += 1) {
        out[outIndex + channel] = Math.round(
          source.data[i00 + channel] * w00
          + source.data[i01 + channel] * w01
          + source.data[i10 + channel] * w10
          + source.data[i11 + channel] * w11,
        )
      }
    }
  }
  return { data: out, width: targetWidth, height: targetHeight }
}

/**
 * Bilinear resample of the mask's ALPHA channel only to the target size.
 * Feathering therefore survives scaling instead of collapsing to a hard edge.
 */
export function resampleMaskAlpha(mask: RgbaImageLike, targetWidth: number, targetHeight: number): Uint8ClampedArray {
  assertImage(mask, 'invalid-source', '待缩放的蒙版像素数据不可用')
  assertTarget(targetWidth, targetHeight, `蒙版缩放目标尺寸无效：${String(targetWidth)}×${String(targetHeight)}`)
  const out = new Uint8ClampedArray(targetWidth * targetHeight)
  if (mask.width === targetWidth && mask.height === targetHeight) {
    for (let i = 0; i < out.length; i += 1) out[i] = mask.data[i * 4 + 3]
    return out
  }
  const columns: SampleCoord[] = []
  for (let x = 0; x < targetWidth; x += 1) columns.push(sampleCoord(x, mask.width, targetWidth))
  for (let y = 0; y < targetHeight; y += 1) {
    const cy = sampleCoord(y, mask.height, targetHeight)
    const wTop = 1 - cy.frac
    for (let x = 0; x < targetWidth; x += 1) {
      const cx = columns[x]
      const wLeft = 1 - cx.frac
      const w00 = wLeft * wTop
      const w01 = cx.frac * wTop
      const w10 = wLeft * cy.frac
      const w11 = cx.frac * cy.frac
      out[y * targetWidth + x] = Math.round(
        mask.data[(cy.i0 * mask.width + cx.i0) * 4 + 3] * w00
        + mask.data[(cy.i0 * mask.width + cx.i1) * 4 + 3] * w01
        + mask.data[(cy.i1 * mask.width + cx.i0) * 4 + 3] * w10
        + mask.data[(cy.i1 * mask.width + cx.i1) * 4 + 3] * w11,
      )
    }
  }
  return out
}

export interface MaskCompositeStats {
  width: number
  height: number
  totalPixels: number
  /** alpha === 0: generated pixels fully replace the original. */
  repaintPixels: number
  /** alpha === 255: original pixels are kept byte-for-byte. */
  protectedPixels: number
  /** 0 < alpha < 255: linearly blended pixels. */
  featherPixels: number
  /** repaintPixels + featherPixels: every pixel the mask allows to change. */
  maskAreaPixels: number
  /** maskAreaPixels / totalPixels (0..1). */
  maskAreaRatio: number
}

export interface MaskCompositeInput {
  original: RgbaImageLike
  mask: RgbaImageLike
  generated: RgbaImageLike
  /** Output size; defaults to the generated result's own size. */
  width?: number
  height?: number
}

export interface MaskCompositeResult {
  data: Uint8ClampedArray
  width: number
  height: number
  stats: MaskCompositeStats
}

/**
 * Composite one generated result under the original mask. The target size is
 * the generated result's natural size unless `width` / `height` override it;
 * original, mask and generated are all resampled to that size first. Inputs are
 * never mutated. Throws MaskCompositeError with a specific code on unusable
 * pixels (the caller must then fail visibly instead of appending raw output).
 */
export function compositeMaskedImage(input: MaskCompositeInput): MaskCompositeResult {
  assertImage(input?.original, 'invalid-original', '原图像素数据不可用，已取消本地锁区合成')
  assertImage(input?.mask, 'invalid-mask', '蒙版像素数据不可用，已取消本地锁区合成')
  assertImage(input?.generated, 'invalid-generated', '生成结果像素数据不可用，已取消本地锁区合成')
  const targetWidth = input.width === undefined ? input.generated.width : input.width
  const targetHeight = input.height === undefined ? input.generated.height : input.height
  assertTarget(targetWidth, targetHeight, `合成目标尺寸无效：${String(targetWidth)}×${String(targetHeight)}`)

  // Equal-size buffers are read in place (read-only) to avoid extra copies;
  // different sizes are bilinear-resampled to the result dimensions.
  let originalData: Uint8ClampedArray | Uint8Array = input.original.data
  if (input.original.width !== targetWidth || input.original.height !== targetHeight) {
    originalData = resampleRgba(input.original, targetWidth, targetHeight).data
  }
  let generatedData: Uint8ClampedArray | Uint8Array = input.generated.data
  if (input.generated.width !== targetWidth || input.generated.height !== targetHeight) {
    generatedData = resampleRgba(input.generated, targetWidth, targetHeight).data
  }
  let maskAlpha: Uint8ClampedArray | null = null
  if (input.mask.width !== targetWidth || input.mask.height !== targetHeight) {
    maskAlpha = resampleMaskAlpha(input.mask, targetWidth, targetHeight)
  }
  const maskData = input.mask.data

  const totalPixels = targetWidth * targetHeight
  const out = new Uint8ClampedArray(totalPixels * 4)
  let repaintPixels = 0
  let protectedPixels = 0
  let featherPixels = 0

  for (let i = 0; i < totalPixels; i += 1) {
    const alpha = maskAlpha ? maskAlpha[i] : maskData[i * 4 + 3]
    const offset = i * 4
    if (alpha === 255) {
      out[offset] = originalData[offset]
      out[offset + 1] = originalData[offset + 1]
      out[offset + 2] = originalData[offset + 2]
      out[offset + 3] = originalData[offset + 3]
      protectedPixels += 1
    } else if (alpha === 0) {
      out[offset] = generatedData[offset]
      out[offset + 1] = generatedData[offset + 1]
      out[offset + 2] = generatedData[offset + 2]
      out[offset + 3] = generatedData[offset + 3]
      repaintPixels += 1
    } else {
      const inverse = 255 - alpha
      for (let channel = 0; channel < 4; channel += 1) {
        out[offset + channel] = Math.round(
          (originalData[offset + channel] * alpha + generatedData[offset + channel] * inverse) / 255,
        )
      }
      featherPixels += 1
    }
  }

  const maskAreaPixels = repaintPixels + featherPixels
  return {
    data: out,
    width: targetWidth,
    height: targetHeight,
    stats: {
      width: targetWidth,
      height: targetHeight,
      totalPixels,
      repaintPixels,
      protectedPixels,
      featherPixels,
      maskAreaPixels,
      maskAreaRatio: totalPixels > 0 ? maskAreaPixels / totalPixels : 0,
    },
  }
}

/**
 * Persisted audit record kept on `node.metadata.maskComposite` after a strict
 * local composite succeeds. It is small JSON (never pixel bytes) and makes the
 * output traceable: which source image/mask painted the lock, the result size,
 * how much of the mask was repaint vs protected, and the uploaded result URLs.
 */
export interface CanvasMaskCompositeAudit {
  strictComposite: true
  source: 'canvas-mask'
  algorithm: 'mask-alpha-lock-bilinear'
  at: string
  sourceImageId: string
  sourceUrl: string
  originalWidth: number
  originalHeight: number
  maskWidth: number
  maskHeight: number
  resultWidth: number
  resultHeight: number
  resultCount: number
  outputUrls: string[]
  totalPixels: number
  repaintPixels: number
  protectedPixels: number
  featherPixels: number
  maskAreaPixels: number
  maskAreaRatio: number
}

export interface MaskCompositeAuditInput {
  at: string
  sourceImageId: string
  sourceUrl: string
  originalWidth: number
  originalHeight: number
  maskWidth: number
  maskHeight: number
  /** Stats of the first composited result (all results share the request size). */
  stats: MaskCompositeStats
  /** Uploaded local URLs of the composited PNGs (never the raw model URLs). */
  outputUrls: string[]
}

function safeCount(value: unknown): number {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) return 0
  return Math.round(number)
}

/** Build the JSON-serialisable audit stored in node.metadata.maskComposite. */
export function buildMaskCompositeAudit(input: MaskCompositeAuditInput): CanvasMaskCompositeAudit {
  const outputUrls = (Array.isArray(input.outputUrls) ? input.outputUrls : [])
    .map((url) => String(url ?? '').trim())
    .filter((url) => url.length > 0)
  const totalPixels = safeCount(input.stats?.totalPixels)
  const maskAreaPixels = Math.min(totalPixels, safeCount(input.stats?.maskAreaPixels))
  return {
    strictComposite: true,
    source: 'canvas-mask',
    algorithm: 'mask-alpha-lock-bilinear',
    at: String(input.at ?? ''),
    sourceImageId: String(input.sourceImageId ?? ''),
    sourceUrl: String(input.sourceUrl ?? ''),
    originalWidth: safeCount(input.originalWidth),
    originalHeight: safeCount(input.originalHeight),
    maskWidth: safeCount(input.maskWidth),
    maskHeight: safeCount(input.maskHeight),
    resultWidth: safeCount(input.stats?.width),
    resultHeight: safeCount(input.stats?.height),
    resultCount: outputUrls.length,
    outputUrls,
    totalPixels,
    repaintPixels: Math.min(totalPixels, safeCount(input.stats?.repaintPixels)),
    protectedPixels: Math.min(totalPixels, safeCount(input.stats?.protectedPixels)),
    featherPixels: Math.min(totalPixels, safeCount(input.stats?.featherPixels)),
    maskAreaPixels,
    maskAreaRatio: totalPixels > 0 ? Math.round((maskAreaPixels / totalPixels) * 1_000_000) / 1_000_000 : 0,
  }
}
