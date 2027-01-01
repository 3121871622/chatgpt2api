/**
 * Layout math for the fast GenBox Expand preview.
 *
 * The committed PNG is still drawn at target resolution by the view; these
 * helpers only map that same placement rectangle onto CSS so pointer moves can
 * update the preview without decoding the source or encoding a PNG.
 */

export interface ExpandPreviewSize {
  width: number
  height: number
}

export interface ExpandPreviewRect {
  x: number
  y: number
  width: number
  height: number
}

export const EXPAND_PREVIEW_MAX_HEIGHT = 600

function validSize(size: ExpandPreviewSize | null | undefined): size is ExpandPreviewSize {
  return !!size && Number.isFinite(size.width) && Number.isFinite(size.height) && size.width > 0 && size.height > 0
}

function percentOf(value: number, total: number): string {
  const percent = Math.min(100000, Math.max(-100000, (value / total) * 100))
  return `${Math.round(percent * 10000) / 10000}%`
}

/**
 * Absolute placement for the source overlay. Negative offsets and values over
 * 100% are intentional: the stage clips them exactly like the canvas does, so
 * dragging the source partly outside the target still previews as cropped.
 */
export function placementOverlayStyle(
  placement: ExpandPreviewRect | null | undefined,
  target: ExpandPreviewSize | null | undefined,
): Record<string, string> {
  if (!placement || !validSize(target)) {
    return { left: '0%', top: '0%', width: '0%', height: '0%' }
  }
  return {
    left: percentOf(placement.x, target.width),
    top: percentOf(placement.y, target.height),
    width: percentOf(placement.width, target.width),
    height: percentOf(placement.height, target.height),
  }
}

/** Stage box: keep the target aspect ratio, centred and at most maxHeight tall. */
export function previewStageStyle(
  target: ExpandPreviewSize | null | undefined,
  maxHeight = EXPAND_PREVIEW_MAX_HEIGHT,
): Record<string, string> {
  if (!validSize(target)) return {}
  const limit = Number.isFinite(maxHeight) && maxHeight > 0 ? maxHeight : EXPAND_PREVIEW_MAX_HEIGHT
  const width = Math.round(limit * (target.width / target.height) * 100) / 100
  return {
    aspectRatio: `${target.width} / ${target.height}`,
    width: `min(100%, ${width}px)`,
  }
}
