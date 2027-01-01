/**
 * Canvas 「切图」 (grid slicing) geometry + node assembly.
 *
 * The grid is defined in natural image pixels: every boundary is
 * `round(i * size / count)`, so the last column / row absorbs the remainder and
 * the tiles always cover the whole image exactly once (no gaps, no lost edge
 * pixels, at most 1px difference between neighbouring tiles). Keeping this in
 * a pure module lets the Vue dialog stay thin and the maths be asserted in
 * Node without a DOM.
 */
import { makeCanvasId } from './document'
import type { CanvasNodeData } from './types'

export const SLICE_MIN_AXIS = 1
export const SLICE_MAX_AXIS = 6
export const SLICE_MIN_CELLS = 2
export const SLICE_DEFAULT_GRID: SliceGrid = { rows: 2, cols: 2 }
/** Gap (in canvas world pixels) between the source node and the slice block, and between slice nodes. */
export const SLICE_NODE_GAP = 24
export const SLICE_NODE_MIN_WIDTH = 160
export const SLICE_NODE_MIN_HEIGHT = 140
export const SLICE_NODE_MAX_WIDTH = 340
export const SLICE_NODE_MAX_HEIGHT = 320

export interface SliceGrid {
  rows: number
  cols: number
}

/** One slice rectangle in natural-image pixels. `row` / `col` are 1-based. */
export interface SliceTileRect {
  index: number
  row: number
  col: number
  x: number
  y: number
  width: number
  height: number
}

/** Where the new image node for one tile goes (canvas world pixels). */
export interface SliceNodePlacement {
  row: number
  col: number
  x: number
  y: number
  width: number
  height: number
}

/** A tile that already has a same-site URL from `workshopApi.uploadImage`. */
export interface SliceUploadedTile extends SliceTileRect {
  url: string
  naturalWidth: number
  naturalHeight: number
}

/** Emitted by CanvasSliceDialog only after every tile was uploaded. */
export interface CanvasSliceResult {
  sourceUrl: string
  grid: SliceGrid
  tiles: SliceUploadedTile[]
}

export interface SliceNodeSource {
  id: string
  title: string
  position: { x: number; y: number }
  width: number
  height: number
}

export interface BuildSliceNodesInput {
  source: SliceNodeSource
  grid: SliceGrid
  tiles: SliceUploadedTile[]
  gap?: number
  sourceImageId?: string
  sourceUrl?: string
  /** Override for tests; production uses makeCanvasId. */
  newId?: (prefix: string) => string
}

function toAxis(value: unknown): number {
  const parsed = Math.round(Number(value))
  if (!Number.isFinite(parsed)) return SLICE_DEFAULT_GRID.rows
  return Math.min(SLICE_MAX_AXIS, Math.max(SLICE_MIN_AXIS, parsed))
}

/** Coerce user input to an integer 1..6 (invalid input falls back to the 2×2 default). */
export function normalizeSliceGrid(rows: unknown, cols: unknown): SliceGrid {
  return { rows: toAxis(rows), cols: toAxis(cols) }
}

/**
 * Why this grid cannot be sliced, or '' when it is usable. The 2-cell minimum
 * and the `count <= pixel size` rule are what guarantee "every tile >= 1px".
 */
export function sliceGridProblem(grid: SliceGrid, naturalWidth: number, naturalHeight: number): string {
  const rows = Number(grid?.rows)
  const cols = Number(grid?.cols)
  if (!Number.isInteger(rows) || !Number.isInteger(cols)) return '行数和列数必须是整数。'
  if (rows < SLICE_MIN_AXIS || cols < SLICE_MIN_AXIS || rows > SLICE_MAX_AXIS || cols > SLICE_MAX_AXIS) {
    return `行数和列数范围是 ${SLICE_MIN_AXIS}–${SLICE_MAX_AXIS}。`
  }
  if (rows * cols < SLICE_MIN_CELLS) return '至少需要切成 2 格（例如 1×2 或 2×1）。'
  const width = Math.floor(Number(naturalWidth))
  const height = Math.floor(Number(naturalHeight))
  if (!(width > 0 && height > 0)) return '还没有读取到原图尺寸，请稍候。'
  if (cols > width) return `原图只有 ${width} 像素宽，最多切 ${width} 列（每格至少 1 像素）。`
  if (rows > height) return `原图只有 ${height} 像素高，最多切 ${height} 行（每格至少 1 像素）。`
  return ''
}

/** Shared boundary positions along one axis; always starts at 0 and ends at `size`. */
export function sliceAxisBoundaries(size: number, count: number): number[] {
  const pixels = Math.floor(Number(size))
  const parts = Math.max(1, Math.floor(Number(count) || 1))
  if (!(pixels > 0)) return [0]
  const boundaries = [0]
  for (let i = 1; i < parts; i += 1) boundaries.push(Math.round((i * pixels) / parts))
  boundaries.push(pixels)
  return boundaries
}

/**
 * Exact per-tile rectangles in natural pixels, ordered by row then column.
 * Returns [] when the grid is invalid / does not fit the image (never a
 * partial tiling that would silently drop pixels).
 */
export function sliceGridTiles(grid: SliceGrid, naturalWidth: number, naturalHeight: number): SliceTileRect[] {
  if (sliceGridProblem(grid, naturalWidth, naturalHeight)) return []
  const normalized = normalizeSliceGrid(grid.rows, grid.cols)
  const width = Math.floor(Number(naturalWidth))
  const height = Math.floor(Number(naturalHeight))
  const xs = sliceAxisBoundaries(width, normalized.cols)
  const ys = sliceAxisBoundaries(height, normalized.rows)
  const tiles: SliceTileRect[] = []
  let index = 0
  for (let row = 1; row <= normalized.rows; row += 1) {
    for (let col = 1; col <= normalized.cols; col += 1) {
      const x = xs[col - 1]
      const y = ys[row - 1]
      const tileWidth = xs[col] - x
      const tileHeight = ys[row] - y
      if (tileWidth < 1 || tileHeight < 1) return []
      tiles.push({ index, row, col, x, y, width: tileWidth, height: tileHeight })
      index += 1
    }
  }
  return tiles
}

/** `原图标题·r行c列`; the title is trimmed and falls back to 图片节点. */
export function sliceTileLabel(title: string, row: number, col: number): string {
  const base = String(title ?? '').trim() || '图片节点'
  return `${base}·${row}行${col}列`
}

/** Human hint for the per-tile pixel size, e.g. `333–334 × 250 px`. */
export function sliceTileSizeLabel(tiles: SliceTileRect[]): string {
  if (!tiles.length) return ''
  const widths = tiles.map((tile) => tile.width)
  const heights = tiles.map((tile) => tile.height)
  const range = (min: number, max: number): string => (min === max ? String(min) : `${min}–${max}`)
  const minWidth = Math.min(...widths)
  const maxWidth = Math.max(...widths)
  const minHeight = Math.min(...heights)
  const maxHeight = Math.max(...heights)
  return `${range(minWidth, maxWidth)} × ${range(minHeight, maxHeight)} px`
}

/** Card size for each slice node; derived from the source node's on-screen size. */
export function sliceNodeCellSize(
  sourceWidth: number,
  sourceHeight: number,
  grid: SliceGrid,
): { width: number; height: number } {
  const normalized = normalizeSliceGrid(grid?.rows, grid?.cols)
  const width = Math.max(1, Number(sourceWidth) || 0)
  const height = Math.max(1, Number(sourceHeight) || 0)
  return {
    width: Math.min(SLICE_NODE_MAX_WIDTH, Math.max(SLICE_NODE_MIN_WIDTH, Math.round(width / normalized.cols))),
    height: Math.min(SLICE_NODE_MAX_HEIGHT, Math.max(SLICE_NODE_MIN_HEIGHT, Math.round(height / normalized.rows))),
  }
}

/**
 * Lay every new node out to the RIGHT of the source node: rows top-to-bottom
 * (same top as the source), columns left-to-right on the same row, with `gap`
 * between cards. Layout order matches `sliceGridTiles` (row-major).
 */
export function sliceNodeLayout(
  source: { x: number; y: number; width: number; height: number },
  grid: SliceGrid,
  options: { gap?: number } = {},
): SliceNodePlacement[] {
  const normalized = normalizeSliceGrid(grid?.rows, grid?.cols)
  if (normalized.rows * normalized.cols < SLICE_MIN_CELLS) return []
  if (![source.x, source.y, source.width, source.height].every((value) => Number.isFinite(Number(value)))) return []
  const requestedGap = Number(options.gap)
  const gap = Number.isFinite(requestedGap) && requestedGap >= 0 ? requestedGap : SLICE_NODE_GAP
  const cell = sliceNodeCellSize(source.width, source.height, normalized)
  const startX = Number(source.x) + Number(source.width) + gap
  const startY = Number(source.y)
  const placements: SliceNodePlacement[] = []
  for (let row = 1; row <= normalized.rows; row += 1) {
    for (let col = 1; col <= normalized.cols; col += 1) {
      placements.push({
        row,
        col,
        x: startX + (col - 1) * (cell.width + gap),
        y: startY + (row - 1) * (cell.height + gap),
        width: cell.width,
        height: cell.height,
      })
    }
  }
  return placements
}

/**
 * Build the whole batch of new image nodes for one accepted slice result.
 * Returns [] when the batch is inconsistent (wrong tile count / row / url) so
 * the caller can never insert a half-built grid.
 */
export function buildSliceNodes(input: BuildSliceNodesInput): CanvasNodeData[] {
  const grid = normalizeSliceGrid(input.grid?.rows, input.grid?.cols)
  if (grid.rows * grid.cols < SLICE_MIN_CELLS) return []
  const tiles = Array.isArray(input.tiles) ? input.tiles : []
  if (tiles.length !== grid.rows * grid.cols) return []
  const placements = sliceNodeLayout({
    x: input.source.position.x,
    y: input.source.position.y,
    width: input.source.width,
    height: input.source.height,
  }, grid, { gap: input.gap })
  if (placements.length !== tiles.length) return []
  const newId = input.newId || makeCanvasId
  const nodes: CanvasNodeData[] = []
  for (let i = 0; i < tiles.length; i += 1) {
    const tile = tiles[i]
    const placement = placements[i]
    if (!tile || typeof tile.url !== 'string' || !tile.url.trim()) return []
    if (tile.row !== placement.row || tile.col !== placement.col) return []
    const imageId = newId('img')
    const naturalWidth = Math.max(1, Math.round(Number(tile.naturalWidth) || tile.width))
    const naturalHeight = Math.max(1, Math.round(Number(tile.naturalHeight) || tile.height))
    nodes.push({
      id: newId('node'),
      type: 'image',
      title: sliceTileLabel(input.source.title, tile.row, tile.col),
      position: { x: placement.x, y: placement.y },
      width: placement.width,
      height: placement.height,
      metadata: {
        status: 'success',
        images: [{ id: imageId, url: tile.url, naturalWidth, naturalHeight }],
        primaryImageId: imageId,
        source: 'slice',
        slice: {
          sourceNodeId: input.source.id,
          ...(input.sourceImageId ? { sourceImageId: input.sourceImageId } : {}),
          ...(input.sourceUrl ? { sourceUrl: input.sourceUrl } : {}),
          rows: grid.rows,
          cols: grid.cols,
          row: tile.row,
          col: tile.col,
          x: tile.x,
          y: tile.y,
          width: tile.width,
          height: tile.height,
          naturalWidth,
          naturalHeight,
          total: tiles.length,
        },
      },
    })
  }
  return nodes
}
