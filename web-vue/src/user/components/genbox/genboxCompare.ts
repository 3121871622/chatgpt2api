/**
 * Pure selection/order/label helpers for the GenBox media library's
 * "对比所选" flow (2–4 images, local side-by-side, no billing).
 *
 * No Vue, DOM, storage or API imports: the comparison dialog only renders the
 * snapshot handed to it, so opening it can never call a model or write a new
 * library record. Kept dependency-free so Node assertions can bundle it.
 */

import type { GenBoxLibraryItem } from '../../genboxLibrary'

export type GenBoxCompareItem = GenBoxLibraryItem

export const GENBOX_COMPARE_MIN = 2
export const GENBOX_COMPARE_MAX = 4

/** Number of distinct selected ids. */
export function compareSelectionCount(selectedIds: readonly string[]): number {
  return new Set(selectedIds).size
}

/** 2–4 distinct ids: the only state in which 「对比所选」 is enabled. */
export function canCompareSelection(selectedIds: readonly string[]): boolean {
  const count = compareSelectionCount(selectedIds)
  return count >= GENBOX_COMPARE_MIN && count <= GENBOX_COMPARE_MAX
}

/**
 * Resolve the selected ids against the full library list.
 *
 * The result intentionally follows the library's own array order (the order
 * the cards are rendered in) rather than click order or `selectedIds` order,
 * so the same selection always compares left-to-right the same way. The full
 * selection is returned — never silently truncated to four — because the
 * caller disables the action and explains the limit when there are too many.
 * Unknown ids (deleted records) and duplicate ids are ignored.
 */
export function selectedCompareItems<T extends { id: string }>(
  items: readonly T[],
  selectedIds: readonly string[],
): T[] {
  const wanted = new Set(selectedIds)
  const seen = new Set<string>()
  const picked: T[] = []
  for (const item of items) {
    if (!wanted.has(item.id) || seen.has(item.id)) continue
    seen.add(item.id)
    picked.push(item)
  }
  return picked
}

/**
 * Readable reason shown next to the toolbar button. Empty for the valid 2–4
 * range (the button already shows its count) and when nothing is selected;
 * over-limit selections explain how many to uncheck instead of being dropped.
 */
export function compareSelectionHint(count: number): string {
  if (count > GENBOX_COMPARE_MAX) {
    return `最多选择 ${GENBOX_COMPARE_MAX} 张进行对比（已选 ${count} 张，请取消 ${count - GENBOX_COMPARE_MAX} 张）`
  }
  if (count === 1) return '再选 1 张即可并排对比（2–4 张）'
  return ''
}

/** Tooltip for the toolbar button; always states the 2–4 range. */
export function compareButtonTitle(count: number): string {
  if (count > GENBOX_COMPARE_MAX) {
    return `最多选择 ${GENBOX_COMPARE_MAX} 张进行对比（2–4 张可对比；已选 ${count} 张，请取消 ${count - GENBOX_COMPARE_MAX} 张；仅本地查看，不扣费）`
  }
  if (count < GENBOX_COMPARE_MIN) return '选择 2–4 张图片并排对比（仅本地查看，不调用模型、不扣费）'
  return `并排对比所选的 ${count} 张图片（可选 2–4 张；仅本地查看，不调用模型、不扣费）`
}

/** One computed object keeps count, disabled state, hint and tooltip in sync. */
export interface GenBoxCompareSelection<T extends { id: string }> {
  items: T[]
  count: number
  canCompare: boolean
  hint: string
  title: string
}

export function genboxCompareSelection<T extends { id: string }>(
  items: readonly T[],
  selectedIds: readonly string[],
): GenBoxCompareSelection<T> {
  const picked = selectedCompareItems(items, selectedIds)
  const count = picked.length
  return {
    items: picked,
    count,
    canCompare: canCompareSelection(picked.map((item) => item.id)),
    hint: compareSelectionHint(count),
    title: compareButtonTitle(count),
  }
}

/** Source label shared by the compare dialog (matches the library cards). */
export const GENBOX_SOURCE_LABELS: Record<string, string> = {
  compare: '多模型对比',
  edit: '精准改图',
  canvas: '无限画布',
  klong: '对话画师',
}

export function genboxSourceLabel(source: string): string {
  return GENBOX_SOURCE_LABELS[source] || GENBOX_SOURCE_LABELS.compare
}
