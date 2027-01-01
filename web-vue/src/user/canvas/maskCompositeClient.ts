/**
 * Browser pixel I/O for the Canvas strict mask lock (see maskComposite.ts).
 *
 * Decoding/encoding needs DOM/Canvas APIs, so it lives in its own module; the
 * pixel decision itself stays in the pure, Node-tested maskComposite.ts.
 *
 * Strict policy: every generated result is decoded, composited and exported as
 * PNG locally. If the original image, the mask or any generated result cannot
 * be read (network error, CORS, decode failure, empty bytes), the whole step
 * rejects with a user-facing error. Callers must then show the error and must
 * NOT append the raw generated URL or send the paid request again.
 */
import { compositeMaskedImage } from './maskComposite'
import type { MaskCompositeStats, RgbaImageLike } from './maskComposite'

export interface CompositeMaskedResultsInput {
  /** Primary image bytes the mask was painted on (maskDraft.sourceFile). */
  originalFile: Blob
  /** Exported mask PNG; alpha 0 = repaint, alpha 255 = keep (maskDraft.mask). */
  maskFile: Blob
  /** Raw generated result URLs returned by the paid edit request. */
  generatedUrls: string[]
  /** Dependency-injection seam for tests; defaults to the browser fetch. */
  fetchImpl?: typeof fetch
}

export interface CompositeMaskedResultArtifact {
  file: File
  width: number
  height: number
  stats: MaskCompositeStats
}

export interface CompositeMaskedResults {
  artifacts: CompositeMaskedResultArtifact[]
  originalWidth: number
  originalHeight: number
  maskWidth: number
  maskHeight: number
}

function errorText(error: unknown, fallback = '未知错误'): string {
  if (error instanceof Error && error.message) return error.message
  const text = String(error ?? '').trim()
  return text || fallback
}

function create2dCanvas(width: number, height: number): { canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D } {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx) throw new Error('浏览器无法创建 2D 画布，本地锁区合成失败')
  return { canvas, ctx }
}

function readPixels(source: CanvasImageSource, width: number, height: number): RgbaImageLike {
  const { ctx } = create2dCanvas(width, height)
  ctx.drawImage(source, 0, 0, width, height)
  const pixels = ctx.getImageData(0, 0, width, height)
  return { data: pixels.data, width, height }
}

function loadImageElement(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.decoding = 'async'
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('图片解码失败'))
    image.src = url
  })
}

/** Decode a Blob/File into RGBA pixels via ImageBitmap, falling back to <img>. */
export async function decodeImageBlob(blob: Blob, label: string): Promise<RgbaImageLike> {
  if (!(blob instanceof Blob) || blob.size === 0) throw new Error(`${label}为空或不可读，已取消本地锁区合成`)
  if (typeof createImageBitmap === 'function') {
    let bitmap: ImageBitmap | null = null
    try {
      bitmap = await createImageBitmap(blob)
      if (bitmap.width > 0 && bitmap.height > 0) return readPixels(bitmap, bitmap.width, bitmap.height)
    } catch {
      // Fall through to the <img> decoder: some engines reject formats or
      // Blob types that the plain image element can still render.
    } finally {
      bitmap?.close()
    }
  }
  const url = URL.createObjectURL(blob)
  try {
    const image = await loadImageElement(url)
    if (!(image.naturalWidth > 0 && image.naturalHeight > 0)) throw new Error(`${label}宽高为 0`)
    return readPixels(image, image.naturalWidth, image.naturalHeight)
  } catch (error) {
    throw new Error(`${label}无法解码（${errorText(error)}），已取消本地锁区合成`)
  } finally {
    URL.revokeObjectURL(url)
  }
}

async function fetchGeneratedBlob(url: string, fetchImpl: typeof fetch): Promise<Blob> {
  let response: Response
  try {
    response = await fetchImpl(url, { credentials: 'same-origin' })
  } catch (error) {
    throw new Error(`生成结果读取失败（网络或跨域限制：${errorText(error)}），已取消本地锁区合成`)
  }
  if (!response.ok) throw new Error(`生成结果读取失败（HTTP ${response.status}），已取消本地锁区合成`)
  const blob = await response.blob()
  if (!blob || blob.size === 0) throw new Error('生成结果为空，已取消本地锁区合成')
  return blob
}

/** Encode composited RGBA pixels as a lossless PNG Blob. */
export async function encodeRgbaPng(data: Uint8ClampedArray, width: number, height: number): Promise<Blob> {
  const { canvas, ctx } = create2dCanvas(width, height)
  const image = ctx.createImageData(width, height)
  if (data.length !== image.data.length) {
    throw new Error('合成图像素长度与尺寸不一致，PNG 导出失败')
  }
  image.data.set(data)
  ctx.putImageData(image, 0, 0)
  const blob = await new Promise<Blob | null>((resolve) => {
    try {
      canvas.toBlob(resolve, 'image/png')
    } catch {
      resolve(null)
    }
  })
  if (!blob) throw new Error('合成图 PNG 导出失败，请重试')
  return blob
}

/**
 * Composite EVERY generated result against the original image + mask and
 * return PNG files ready to upload. The original and mask are decoded once;
 * each generated result is fetched, decoded and locked to its own size.
 */
export async function compositeMaskedResults(input: CompositeMaskedResultsInput): Promise<CompositeMaskedResults> {
  const urls = (Array.isArray(input.generatedUrls) ? input.generatedUrls : [])
    .map((url) => String(url ?? '').trim())
    .filter((url) => url.length > 0)
  if (!urls.length) throw new Error('没有可合成的生成结果')
  const fetchImpl: typeof fetch | null = input.fetchImpl || (typeof fetch === 'function' ? fetch : null)
  if (!fetchImpl) throw new Error('当前环境无法读取生成结果（缺少 fetch）')

  const original = await decodeImageBlob(input.originalFile, '原图')
  const mask = await decodeImageBlob(input.maskFile, '蒙版')
  const artifacts: CompositeMaskedResultArtifact[] = []
  for (let index = 0; index < urls.length; index += 1) {
    const generatedBlob = await fetchGeneratedBlob(urls[index], fetchImpl)
    const generated = await decodeImageBlob(generatedBlob, `第 ${index + 1} 张生成结果`)
    let composed
    try {
      // Target defaults to this generated result's natural size; original,
      // mask and generated are all resampled to it inside compositeMaskedImage.
      composed = compositeMaskedImage({ original, mask, generated })
    } catch (error) {
      throw new Error(`本地锁区合成失败（${errorText(error)}），已取消写入画布`)
    }
    const png = await encodeRgbaPng(composed.data, composed.width, composed.height)
    const file = new File([png], `canvas-mask-composite-${index + 1}.png`, { type: 'image/png' })
    artifacts.push({ file, width: composed.width, height: composed.height, stats: composed.stats })
  }
  if (!artifacts.length) throw new Error('本地锁区合成没有产出可用图片')
  return {
    artifacts,
    originalWidth: original.width,
    originalHeight: original.height,
    maskWidth: mask.width,
    maskHeight: mask.height,
  }
}
