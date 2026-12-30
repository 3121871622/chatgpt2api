import type { CanvasNodeData, CanvasViewport } from './types'

export interface MinimapBounds {
  minX: number
  minY: number
  maxX: number
  maxY: number
  w: number
  h: number
}

/** Percentages relative to the minimap box. */
export interface MinimapBox {
  left: number
  top: number
  width: number
  height: number
}

export interface MinimapRect {
  left: number
  top: number
  width: number
  height: number
}

export interface MinimapPxBox extends MinimapRect {
  right: number
  bottom: number
  centerX: number
  centerY: number
}

const MIN_NODE_PERCENT = 2.5
const MIN_VIEWPORT_PERCENT = 4

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/**
 * Give tiny boxes a usable size, then clamp them inside the minimap. The
 * viewport rectangle and node rectangles used to keep their minimum CSS size
 * even at the right/bottom edge, so they visually leaked past the map border.
 */
function fitBox(left: number, top: number, width: number, height: number, minWidth: number, minHeight: number): MinimapBox {
  const w = clamp(width, minWidth, 100)
  const h = clamp(height, minHeight, 100)
  return {
    left: clamp(left + width / 2 - w / 2, 0, 100 - w),
    top: clamp(top + height / 2 - h / 2, 0, 100 - h),
    width: w,
    height: h,
  }
}

export function minimapNodeBox(node: CanvasNodeData, bounds: MinimapBounds): MinimapBox {
  return fitBox(
    ((node.position.x - bounds.minX) / bounds.w) * 100,
    ((node.position.y - bounds.minY) / bounds.h) * 100,
    (node.width / bounds.w) * 100,
    (node.height / bounds.h) * 100,
    MIN_NODE_PERCENT,
    MIN_NODE_PERCENT,
  )
}

export function minimapViewportBox(viewport: CanvasViewport, surface: { width: number; height: number }, bounds: MinimapBounds): MinimapBox {
  const k = viewport.k || 1
  const width = surface.width / k
  const height = surface.height / k
  return fitBox(
    ((-viewport.x / k - bounds.minX) / bounds.w) * 100,
    ((-viewport.y / k - bounds.minY) / bounds.h) * 100,
    (width / bounds.w) * 100,
    (height / bounds.h) * 100,
    MIN_VIEWPORT_PERCENT,
    MIN_VIEWPORT_PERCENT,
  )
}

/** Convert a percentage box into pixels inside the rendered minimap. */
export function minimapBoxPixels(box: MinimapBox, rect: MinimapRect): MinimapPxBox {
  const width = (box.width / 100) * rect.width
  const height = (box.height / 100) * rect.height
  const left = rect.left + (box.left / 100) * rect.width
  const top = rect.top + (box.top / 100) * rect.height
  return { left, top, width, height, right: left + width, bottom: top + height, centerX: left + width / 2, centerY: top + height / 2 }
}

/** Pointer -> world point, clamped to the minimap so dragging past an edge stays usable. */
export function minimapWorldPoint(clientX: number, clientY: number, rect: MinimapRect, bounds: MinimapBounds): { x: number; y: number } {
  const fx = clamp((clientX - rect.left) / Math.max(1, rect.width), 0, 1)
  const fy = clamp((clientY - rect.top) / Math.max(1, rect.height), 0, 1)
  return {
    x: bounds.minX + fx * bounds.w,
    y: bounds.minY + fy * bounds.h,
  }
}
