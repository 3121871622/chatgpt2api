// Pure alpha-only feathering for the shared edit-mask export (KlongMaskEditor).
// Run assertions with:  node src/user/canvas/maskFeather.test.mjs
//
// The exported mask PNG uses alpha as its only signal:
//   alpha 0   = let the model repaint (transparent)
//   alpha 255 = keep the original pixels (opaque white)
// Feathering therefore only blurs the alpha channel; RGB must not leak into the
// decision. Out-of-bounds blur taps clamp to the nearest border pixel, so an
// opaque canvas keeps alpha 255 right up to its edges (a plain
// `ctx.filter = blur()` draw fades border alpha toward transparent instead).

export const MASK_FEATHER_MIN = 0
export const MASK_FEATHER_MAX = 24
export const MASK_FEATHER_STEP = 1
/** Three box passes approximate a Gaussian whose sigma is ~= the radius in px. */
export const MASK_FEATHER_BOX_PASSES = 3

/** Clamp any UI/export value to a whole number of pixels in [0, 24]. */
export function clampMaskFeather(value: unknown): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed)) return MASK_FEATHER_MIN
  return Math.min(MASK_FEATHER_MAX, Math.max(MASK_FEATHER_MIN, Math.round(parsed)))
}

function clampIndex(index: number, length: number): number {
  if (index < 0) return 0
  if (index >= length) return length - 1
  return index
}

function boxBlurHorizontal(
  source: Uint8ClampedArray,
  target: Uint8ClampedArray,
  width: number,
  height: number,
  radius: number,
): void {
  const span = radius * 2 + 1
  for (let y = 0; y < height; y += 1) {
    const row = y * width
    let sum = 0
    for (let offset = -radius; offset <= radius; offset += 1) {
      sum += source[row + clampIndex(offset, width)]
    }
    for (let x = 0; x < width; x += 1) {
      target[row + x] = Math.round(sum / span)
      sum -= source[row + clampIndex(x - radius, width)]
      sum += source[row + clampIndex(x + radius + 1, width)]
    }
  }
}

function boxBlurVertical(
  source: Uint8ClampedArray,
  target: Uint8ClampedArray,
  width: number,
  height: number,
  radius: number,
): void {
  const span = radius * 2 + 1
  for (let x = 0; x < width; x += 1) {
    let sum = 0
    for (let offset = -radius; offset <= radius; offset += 1) {
      sum += source[clampIndex(offset, height) * width + x]
    }
    for (let y = 0; y < height; y += 1) {
      target[y * width + x] = Math.round(sum / span)
      sum -= source[clampIndex(y - radius, height) * width + x]
      sum += source[clampIndex(y + radius + 1, height) * width + x]
    }
  }
}

/**
 * Feather an alpha-only mask (one byte per pixel, row-major; 0 = repaint,
 * 255 = keep). The input is never mutated. `radius <= 0` returns an exact copy,
 * which is the contract that keeps feather=0 byte-for-byte identical to the
 * legacy export path.
 */
export function featherMaskAlpha(
  alpha: Uint8ClampedArray | Uint8Array,
  width: number,
  height: number,
  radius: number,
): Uint8ClampedArray {
  const w = Math.max(0, Math.floor(width))
  const h = Math.max(0, Math.floor(height))
  const length = w * h
  if (alpha.length !== length) {
    throw new RangeError(`alpha length ${alpha.length} does not match ${w}x${h}`)
  }
  const result = new Uint8ClampedArray(length)
  for (let i = 0; i < length; i += 1) result[i] = alpha[i]
  const r = clampMaskFeather(radius)
  if (r <= 0 || length === 0) return result

  const scratch = new Uint8ClampedArray(length)
  for (let pass = 0; pass < MASK_FEATHER_BOX_PASSES; pass += 1) {
    boxBlurHorizontal(result, scratch, w, h, r)
    boxBlurVertical(scratch, result, w, h, r)
  }
  return result
}

/**
 * Apply alpha-only feathering to an RGBA buffer shaped like Canvas ImageData.
 * With radius <= 0 the buffer is left untouched (not even transparent RGB
 * bytes are rewritten). With radius > 0, pixels that end up partially or fully
 * opaque become white so the PNG stays a white "keep" mask with an alpha ramp;
 * fully transparent pixels stay transparent. The buffer is mutated in place.
 */
export function featherMaskImageData(
  image: { data: Uint8ClampedArray; width: number; height: number },
  radius: number,
): void {
  const r = clampMaskFeather(radius)
  if (r <= 0) return
  const { data, width, height } = image
  const length = width * height
  if (data.length !== length * 4) {
    throw new RangeError(`RGBA length ${data.length} does not match ${width}x${height}`)
  }
  const alpha = new Uint8ClampedArray(length)
  for (let i = 0; i < length; i += 1) alpha[i] = data[i * 4 + 3]
  const feathered = featherMaskAlpha(alpha, width, height, r)
  for (let i = 0; i < length; i += 1) {
    const offset = i * 4
    const value = feathered[i]
    if (value > 0) {
      data[offset] = 255
      data[offset + 1] = 255
      data[offset + 2] = 255
    }
    data[offset + 3] = value
  }
}
