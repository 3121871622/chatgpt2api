/**
 * Pure selection arrangement for the infinite Canvas: 6-way alignment and
 * equal-gap distribution.
 *
 * Arrangement units are the selected top-level nodes: nodes that are not
 * members of an existing group. A selected group is one unit; every descendant
 * follows the group by the exact same offset, so coordinates inside the group
 * stay relative (and `metadata.groupId` is only read, never rewritten).
 *
 * All functions are immutable and deterministic:
 * - input nodes / id lists are never mutated or reordered;
 * - distribution ties keep document order;
 * - resulting positions snap to whole canvas pixels (negative coordinates are
 *   valid on the infinite canvas and are never clamped);
 * - a plan with nothing to move reports `changed: false` and empty `moves`, so
 *   callers can skip the undo snapshot and the save path entirely.
 */
import type { CanvasNodeData } from './types'

export type CanvasAlignMode = 'left' | 'center-x' | 'right' | 'top' | 'center-y' | 'bottom'
export type CanvasDistributeAxis = 'horizontal' | 'vertical'
export type CanvasArrangeBlockedReason = 'insufficient-space'

export const CANVAS_ALIGN_MIN_NODES = 2
export const CANVAS_DISTRIBUTE_MIN_NODES = 3

export interface CanvasArrangeMove {
  id: string
  x: number
  y: number
}

export interface CanvasArrangePlan {
  /** Eligible top-level selected units, in document order. */
  unitIds: string[]
  /** Only nodes whose position actually changes, in document order. */
  moves: CanvasArrangeMove[]
  /** True when at least one node changes position. */
  changed: boolean
  /**
   * Present only when an otherwise valid distribution is refused because the
   * free space between the pinned first/last boxes is negative (overlapping
   * selection). Callers must leave the document, undo stack and save flow
   * untouched and explain the block. Absent for ordinary plans, below-minimum
   * selections, already-even selections and align plans.
   */
  blockedReason?: CanvasArrangeBlockedReason
}

interface Point {
  x: number
  y: number
}

function roundCoordinate(value: number): number {
  // `+ 0` normalises -0 to 0 so callers/tests can compare with Object.is.
  return Math.round(value) + 0
}

function isUsableNode(node: CanvasNodeData): boolean {
  return Number.isFinite(node.position?.x)
    && Number.isFinite(node.position?.y)
    && Number.isFinite(node.width)
    && Number.isFinite(node.height)
    && node.width > 0
    && node.height > 0
}

function groupContext(nodes: readonly CanvasNodeData[]): {
  groupIds: Set<string>
  memberIds: Set<string>
  children: Map<string, CanvasNodeData[]>
} {
  const groupIds = new Set<string>()
  for (const node of nodes) {
    if (node.type === 'group' && typeof node.id === 'string' && node.id) groupIds.add(node.id)
  }
  const memberIds = new Set<string>()
  const children = new Map<string, CanvasNodeData[]>()
  for (const node of nodes) {
    const groupId = node.metadata?.groupId
    if (typeof groupId !== 'string' || !groupId || groupId === node.id || !groupIds.has(groupId)) continue
    memberIds.add(node.id)
    const list = children.get(groupId)
    if (list) list.push(node)
    else children.set(groupId, [node])
  }
  return { groupIds, memberIds, children }
}

/**
 * Selected nodes that can be arranged as top-level units, in document order.
 * Duplicate / unknown ids and children of existing groups are ignored; the
 * group itself (when selected) is the unit and carries its children along.
 */
export function arrangeableNodeIds(
  nodes: readonly CanvasNodeData[],
  selectedIds: readonly string[],
): string[] {
  const selected = new Set(selectedIds)
  const { memberIds } = groupContext(nodes)
  const ids: string[] = []
  for (const node of nodes) {
    if (!selected.has(node.id) || memberIds.has(node.id) || !isUsableNode(node)) continue
    ids.push(node.id)
  }
  return ids
}

function arrangeableUnits(nodes: readonly CanvasNodeData[], selectedIds: readonly string[]): CanvasNodeData[] {
  const selected = new Set(selectedIds)
  const { memberIds } = groupContext(nodes)
  return nodes.filter((node) => selected.has(node.id) && !memberIds.has(node.id) && isUsableNode(node))
}

/**
 * Add every descendant of a moving group to `targets` by the same (dx, dy).
 * Descendants are visited in document order with a visited set, so malformed
 * cyclic `groupId` data cannot loop forever or move a node twice.
 */
function addGroupFollowers(
  unit: CanvasNodeData,
  next: Point,
  children: Map<string, CanvasNodeData[]>,
  targets: Map<string, Point>,
): void {
  if (unit.type !== 'group') return
  const dx = next.x - unit.position.x
  const dy = next.y - unit.position.y
  if (dx === 0 && dy === 0) return
  const seen = new Set<string>([unit.id])
  const queue = [...(children.get(unit.id) || [])]
  for (let index = 0; index < queue.length; index += 1) {
    const child = queue[index]
    if (seen.has(child.id)) continue
    seen.add(child.id)
    if (Number.isFinite(child.position?.x) && Number.isFinite(child.position?.y)) {
      targets.set(child.id, { x: child.position.x + dx, y: child.position.y + dy })
    }
    for (const nested of children.get(child.id) || []) queue.push(nested)
  }
}

/** Convert absolute targets into the minimal, document-ordered move list. */
function movesFromTargets(nodes: readonly CanvasNodeData[], targets: Map<string, Point>): CanvasArrangeMove[] {
  const moves: CanvasArrangeMove[] = []
  for (const node of nodes) {
    const target = targets.get(node.id)
    if (!target) continue
    if (!Number.isFinite(target.x) || !Number.isFinite(target.y)) continue
    if (node.position.x === target.x && node.position.y === target.y) continue
    moves.push({ id: node.id, x: target.x, y: target.y })
  }
  return moves
}

function finishPlan(
  nodes: readonly CanvasNodeData[],
  units: readonly CanvasNodeData[],
  targets: Map<string, Point>,
): CanvasArrangePlan {
  const moves = movesFromTargets(nodes, targets)
  return {
    unitIds: units.map((node) => node.id),
    moves,
    changed: moves.length > 0,
  }
}

/**
 * Align the selected top-level units against the selection's bounding box.
 * - `left` / `center-x` / `right`: align left edges / horizontal centres / right edges;
 * - `top` / `center-y` / `bottom`: align top edges / vertical centres / bottom edges.
 * The orthogonal coordinate and all non-unit nodes are left untouched.
 */
export function alignNodes(
  nodes: readonly CanvasNodeData[],
  selectedIds: readonly string[],
  mode: CanvasAlignMode,
): CanvasArrangePlan {
  const units = arrangeableUnits(nodes, selectedIds)
  if (units.length < CANVAS_ALIGN_MIN_NODES) {
    return { unitIds: units.map((node) => node.id), moves: [], changed: false }
  }
  let minX = Infinity
  let minY = Infinity
  let maxRight = -Infinity
  let maxBottom = -Infinity
  for (const unit of units) {
    minX = Math.min(minX, unit.position.x)
    minY = Math.min(minY, unit.position.y)
    maxRight = Math.max(maxRight, unit.position.x + unit.width)
    maxBottom = Math.max(maxBottom, unit.position.y + unit.height)
  }
  const centerX = (minX + maxRight) / 2
  const centerY = (minY + maxBottom) / 2
  const { children } = groupContext(nodes)
  const targets = new Map<string, Point>()
  for (const unit of units) {
    let x = unit.position.x
    let y = unit.position.y
    if (mode === 'left') x = roundCoordinate(minX)
    else if (mode === 'center-x') x = roundCoordinate(centerX - unit.width / 2)
    else if (mode === 'right') x = roundCoordinate(maxRight - unit.width)
    else if (mode === 'top') y = roundCoordinate(minY)
    else if (mode === 'center-y') y = roundCoordinate(centerY - unit.height / 2)
    else if (mode === 'bottom') y = roundCoordinate(maxBottom - unit.height)
    const next = { x, y }
    targets.set(unit.id, next)
    addGroupFollowers(unit, next, children, targets)
  }
  return finishPlan(nodes, units, targets)
}

/**
 * Equally space the selected top-level units along one axis.
 *
 * Units are sorted by their start edge on that axis (ties keep document order).
 * The first and last units stay exactly where they are; the free space between
 * the first start edge and the last end edge is split into `n - 1` equal gaps
 * between neighbouring boxes (mixed widths/heights are measured by each box's
 * actual size). The orthogonal coordinate is never changed.
 *
 * Middle positions are rounded to whole pixels; when the ideal gap is not an
 * integer that pixel snapping can leave neighbouring gaps 1px apart, while the
 * first/last boxes remain pinned and no drift accumulates.
 *
 * When the free space is negative (the selected boxes overlap even before any
 * spacing), no middle position can keep the sorted order and equal gaps, so
 * the whole batch is refused: the plan is empty and carries
 * `blockedReason: 'insufficient-space'`. First/last boxes, group descendants
 * and the input are never touched in that case.
 */
export function distributeNodes(
  nodes: readonly CanvasNodeData[],
  selectedIds: readonly string[],
  axis: CanvasDistributeAxis,
): CanvasArrangePlan {
  const units = arrangeableUnits(nodes, selectedIds)
  if (units.length < CANVAS_DISTRIBUTE_MIN_NODES) {
    return { unitIds: units.map((node) => node.id), moves: [], changed: false }
  }
  const horizontal = axis === 'horizontal'
  const startOf = (node: CanvasNodeData): number => (horizontal ? node.position.x : node.position.y)
  const sizeOf = (node: CanvasNodeData): number => (horizontal ? node.width : node.height)
  // Explicit index tie-break: Array#sort is stable in modern engines, but the
  // order is part of this helper's contract, so make it independent of that.
  const ordered = units
    .map((node, index) => ({ node, index }))
    .sort((a, b) => (startOf(a.node) - startOf(b.node)) || (a.index - b.index))
    .map((entry) => entry.node)
  const first = ordered[0]
  const last = ordered[ordered.length - 1]
  const startEdge = startOf(first)
  const endEdge = startOf(last) + sizeOf(last)
  let totalSize = 0
  for (const node of ordered) totalSize += sizeOf(node)
  const gap = (endEdge - startEdge - totalSize) / (ordered.length - 1)
  if (gap < 0) {
    // Overlapping boxes leave no room between the pinned extremes. Refuse the
    // whole batch instead of pushing middle units past the last unit.
    return {
      unitIds: units.map((node) => node.id),
      moves: [],
      changed: false,
      blockedReason: 'insufficient-space',
    }
  }
  let cursor = startEdge + sizeOf(first) + gap
  const { children } = groupContext(nodes)
  const targets = new Map<string, Point>()
  // First and last are intentionally absent from `targets`: they do not move,
  // and neither do their group descendants.
  for (let index = 1; index < ordered.length - 1; index += 1) {
    const node = ordered[index]
    const position = roundCoordinate(cursor)
    const next = horizontal
      ? { x: position, y: node.position.y }
      : { x: node.position.x, y: position }
    targets.set(node.id, next)
    addGroupFollowers(node, next, children, targets)
    cursor += sizeOf(node) + gap
  }
  return finishPlan(nodes, units, targets)
}
