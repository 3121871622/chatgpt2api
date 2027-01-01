/**
 * Pure helpers for Canvas 「AI 文本」 (text-node generate / rewrite).
 *
 * The dialog only previews and emits; these helpers own the default
 * instructions, response normalisation and the single node mutation path so
 * Node tests can assert the behaviour without mounting Vue.
 */
import type { CanvasNodeData } from './types'

export type CanvasTextMode = 'generate' | 'rewrite'
export type CanvasTextApplyAction = 'replace' | 'append'

/** Default instruction per mode; both stay editable in the dialog textarea. */
export const CANVAS_TEXT_INSTRUCTION_DEFAULTS: Readonly<Record<CanvasTextMode, string>> = {
  generate: '围绕当前画布的主题，写一段自然流畅的正文。',
  rewrite: '在保留原意的前提下，让这段文字更通顺、清晰、有感染力。',
}

export const CANVAS_TEXT_INSTRUCTION_MAX = 4000
export const CANVAS_TEXT_CONTENT_MAX = 50000

export interface CanvasTextResult {
  text: string
  action: CanvasTextApplyAction
}

export function canvasTextInstructionDefault(mode: CanvasTextMode): string {
  return CANVAS_TEXT_INSTRUCTION_DEFAULTS[mode] ?? CANVAS_TEXT_INSTRUCTION_DEFAULTS.generate
}

/** Collapse whitespace for the "original content" summary shown in the dialog. */
export function canvasTextExcerpt(text: unknown, limit = 180): string {
  const flat = String(text ?? '').replace(/\s+/g, ' ').trim()
  const max = Math.max(1, Math.floor(limit))
  if (flat.length <= max) return flat
  return `${flat.slice(0, max - 1)}…`
}

/** Model output is plain text: unify line endings and trim outer whitespace. */
export function normalizeCanvasText(value: unknown): string {
  return String(value ?? '').replace(/\r\n?/g, '\n').trim()
}

/**
 * Build the next node body.
 * - replace: the edited result becomes the whole body;
 * - append: the edited result is added as a new paragraph at the end.
 */
export function composeCanvasText(
  current: unknown,
  addition: unknown,
  action: CanvasTextApplyAction,
): string {
  const base = String(current ?? '')
  const next = normalizeCanvasText(addition)
  if (!next) return base
  if (action === 'replace') return next
  const trimmed = base.replace(/\s+$/, '')
  return trimmed ? `${trimmed}\n\n${next}` : next
}

export interface CanvasTextApplyOutcome {
  applied: boolean
  reason?: 'invalid' | 'empty' | 'unchanged'
  content?: string
}

/**
 * The only place that writes an AI text result into a text node's body.
 * It refuses non-text nodes, empty results and no-op writes (so no undo
 * snapshot is recorded for something that did not change).
 */
export function applyCanvasTextToNode(
  node: CanvasNodeData,
  rawText: unknown,
  action: CanvasTextApplyAction,
): CanvasTextApplyOutcome {
  if (!node || node.type !== 'text') return { applied: false, reason: 'invalid' }
  const text = normalizeCanvasText(rawText)
  if (!text) return { applied: false, reason: 'empty' }
  const current = String(node.metadata?.content ?? '')
  const next = composeCanvasText(current, text, action)
  if (next === current) return { applied: false, reason: 'unchanged' }
  node.metadata.content = next
  return { applied: true, content: next }
}
