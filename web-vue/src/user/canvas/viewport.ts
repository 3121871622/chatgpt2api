import type { CanvasNodeData, CanvasViewport } from './types'

export const MIN_SCALE = 0.05
export const MAX_SCALE = 5

export function clampScale(scale: number): number {
  if (!Number.isFinite(scale)) return 1
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale))
}

export function screenToWorld(clientX: number, clientY: number, rect: { left: number; top: number }, viewport: CanvasViewport): { x: number; y: number } {
  return {
    x: (clientX - rect.left - viewport.x) / viewport.k,
    y: (clientY - rect.top - viewport.y) / viewport.k,
  }
}

/** Zoom around a screen point (coordinates relative to the canvas surface). */
export function zoomViewportAt(viewport: CanvasViewport, cx: number, cy: number, nextScale: number): CanvasViewport {
  const k = clampScale(nextScale)
  const worldX = (cx - viewport.x) / viewport.k
  const worldY = (cy - viewport.y) / viewport.k
  return { x: cx - worldX * k, y: cy - worldY * k, k }
}

export function wheelZoomScale(current: number, deltaY: number): number {
  return clampScale(current * Math.exp(-Math.max(-500, Math.min(500, deltaY)) * 0.0015))
}

export function fitNodesViewport(nodes: CanvasNodeData[], width: number, height: number, padding = 80): CanvasViewport {
  if (!nodes.length || width <= 0 || height <= 0) return { x: 0, y: 0, k: 1 }
  const minX = Math.min(...nodes.map((node) => node.position.x))
  const minY = Math.min(...nodes.map((node) => node.position.y))
  const maxX = Math.max(...nodes.map((node) => node.position.x + node.width))
  const maxY = Math.max(...nodes.map((node) => node.position.y + node.height))
  const bw = Math.max(1, maxX - minX)
  const bh = Math.max(1, maxY - minY)
  const k = clampScale(Math.min(1, Math.max(MIN_SCALE, Math.min((width - padding * 2) / bw, (height - padding * 2) / bh))))
  return {
    x: (width - bw * k) / 2 - minX * k,
    y: (height - bh * k) / 2 - minY * k,
    k,
  }
}
