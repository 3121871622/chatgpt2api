/**
 * Pure helpers for the canvas generator's "@ node" mentions.
 *
 * The prompt keeps the short `@标题` tokens while the user is editing; a text
 * node is expanded to its content only when the request is sent. Image-node
 * tokens stay in the prompt because their primary image is attached to the
 * generator's reference list instead. Nothing in this module touches the DOM,
 * so the behaviour is exercised by `mentions.test.mjs` under plain Node.
 */
import type { CanvasNodeData } from './types'

export const CANVAS_MENTION_MAX_IMAGES = 10
export const CANVAS_MENTION_QUERY_MAX_LENGTH = 64
export const CANVAS_MENTION_PER_REFERENCE_LIMIT = 2000
export const CANVAS_MENTION_TOTAL_LIMIT = 6000
/** Kept in sync with the workshop prompt field's backend max_length. */
export const CANVAS_MENTION_MAX_PROMPT_LENGTH = 50_000

export interface CanvasMentionToken {
  /** Text typed after the `@`, before the caret. */
  query: string
  /** Index of the `@` in the textarea value. */
  start: number
  /** Caret offset (exclusive) when the token was derived. */
  end: number
}

export interface CanvasMentionCandidate {
  id: string
  type: 'text' | 'image'
  title: string
  /** Primary image URL for image nodes; empty for text nodes. */
  previewUrl: string
  /** Short single-line preview shown beneath the title. */
  excerpt: string
}

export interface CanvasMentionCandidateOptions {
  /** The generator's own node; it is never offered as a reference. */
  excludeId?: string
  /** Text after `@`; only titles are matched (case-insensitive). */
  query?: string
  /** Default list cap; the visible list is scrollable. */
  limit?: number
}

export interface CanvasMentionInsertion {
  value: string
  caret: number
}

export interface CanvasMentionResolveOptions {
  /** The generator's own node; self references are not expanded. */
  excludeId?: string
  perReferenceLimit?: number
  totalLimit?: number
  /** Hard cap for the resolved request text; matches the backend max_length. */
  maxPromptLength?: number
}

export interface CanvasMentionResolution {
  text: string
  resolved: number
  truncated: boolean
  resolvedTitles: string[]
}

const MENTION_WORD_CHAR = /[A-Za-z0-9_]/

function textValue(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function excerptOf(value: string, limit = 90): string {
  const compact = value.replace(/\s+/g, ' ').trim()
  return compact.length > limit ? `${compact.slice(0, limit)}…` : compact
}

/**
 * Return the `@` token that ends at `caret`, or null when the caret is not in
 * a mention. An `@` immediately after an ASCII word character is ignored so
 * e-mail addresses do not pop the node picker. Whitespace or a second `@`
 * terminates the query, and very long runs are ignored to keep filtering O(1).
 */
export function mentionTokenAt(value: string, caret: number): CanvasMentionToken | null {
  const end = Math.max(0, Math.min(value.length, Math.trunc(Number.isFinite(caret) ? caret : value.length)))
  if (end <= 0) return null
  let at = end - 1
  while (at >= 0) {
    const ch = value[at]
    if (ch === '@') break
    if (/\s/.test(ch)) return null
    at -= 1
  }
  if (at < 0) return null
  const query = value.slice(at + 1, end)
  if (query.length > CANVAS_MENTION_QUERY_MAX_LENGTH) return null
  if (at > 0 && MENTION_WORD_CHAR.test(value[at - 1])) return null
  return { query, start: at, end }
}

function primaryImageUrl(node: CanvasNodeData): string {
  const images = Array.isArray(node.metadata?.images) ? node.metadata.images : []
  const usable = images.filter((image) => image && typeof image.url === 'string' && image.url.trim())
  const primary = usable.find((image) => image.id === node.metadata?.primaryImageId) || usable[0]
  return primary?.url?.trim() || ''
}

/**
 * Current canvas text/image nodes, excluding the node being generated.
 * Prefix matches sort before other substring matches; otherwise canvas order
 * is kept. Image nodes without an image are listed (with a hint) because the
 * node still exists on the canvas; selecting one does not add a reference.
 */
export function canvasMentionCandidates(
  nodes: readonly CanvasNodeData[],
  options: CanvasMentionCandidateOptions = {},
): CanvasMentionCandidate[] {
  const query = textValue(options.query).trim().toLowerCase()
  const limit = options.limit === undefined
    ? Number.POSITIVE_INFINITY
    : Math.max(0, Math.trunc(Number.isFinite(options.limit) ? options.limit : Number.POSITIVE_INFINITY))
  const candidates: CanvasMentionCandidate[] = []
  for (const node of nodes) {
    if (!node || (node.type !== 'text' && node.type !== 'image')) continue
    if (options.excludeId && node.id === options.excludeId) continue
    const title = textValue(node.title).trim()
    if (!title) continue
    if (query && !title.toLowerCase().includes(query)) continue
    if (node.type === 'image') {
      const url = primaryImageUrl(node)
      candidates.push({
        id: node.id,
        type: 'image',
        title,
        previewUrl: url,
        excerpt: url ? '图片 · 将加入参考图' : '图片 · 暂无可用图片',
      })
    } else {
      const content = textValue(node.metadata?.content).trim()
      candidates.push({
        id: node.id,
        type: 'text',
        title,
        previewUrl: '',
        excerpt: content ? `文本 · ${excerptOf(content)}` : '文本 · 暂无内容',
      })
    }
  }
  if (query) {
    const prefix: CanvasMentionCandidate[] = []
    const rest: CanvasMentionCandidate[] = []
    for (const item of candidates) {
      if (item.title.toLowerCase().startsWith(query)) prefix.push(item)
      else rest.push(item)
    }
    candidates.splice(0, candidates.length, ...prefix, ...rest)
  }
  return Number.isFinite(limit) ? candidates.slice(0, limit) : candidates
}

/**
 * Append reference URLs without reordering or dropping existing entries.
 * Existing URLs win over additions, duplicates are removed, empty values are
 * ignored and the result never exceeds `limit` (10 for the generator panel).
 */
export function appendMentionReferenceUrls(
  existing: readonly string[],
  additions: readonly (string | null | undefined)[],
  limit: number = CANVAS_MENTION_MAX_IMAGES,
): string[] {
  const max = Math.max(0, Math.trunc(Number.isFinite(limit) ? limit : CANVAS_MENTION_MAX_IMAGES))
  const output: string[] = []
  for (const raw of [...existing, ...additions]) {
    if (output.length >= max) break
    const url = textValue(raw).trim()
    if (!url || output.includes(url)) continue
    output.push(url)
  }
  return output
}

/**
 * Replace the `[start, end)` slice with `@title` (the caret is an offset in
 * the original value). A trailing space is inserted unless the following
 * character is already whitespace, so the user can keep typing and the
 * resolver still sees a clean token boundary.
 */
export function insertMentionToken(value: string, start: number, end: number, title: string): CanvasMentionInsertion {
  const safeTitle = textValue(title).trim()
  const from = Math.max(0, Math.min(value.length, Math.trunc(Number.isFinite(start) ? start : value.length)))
  const to = Math.max(from, Math.min(value.length, Math.trunc(Number.isFinite(end) ? end : from)))
  if (!safeTitle) return { value, caret: to }
  const token = `@${safeTitle}`
  const tail = value.slice(to)
  // The resolver ignores `@` glued to an ASCII word (e-mail protection), so a
  // button insertion at the end of e.g. "cat" must not produce "cat@猫".
  const leading = from > 0 && MENTION_WORD_CHAR.test(value[from - 1]) ? ' ' : ''
  const spacer = /^\s/.test(tail) ? '' : ' '
  const next = value.slice(0, from) + leading + token + spacer + tail
  return { value: next, caret: from + leading.length + token.length + spacer.length }
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function clampLimit(value: unknown, fallback: number, minimum = 1): number {
  const numeric = Number(value)
  return Math.max(minimum, Math.trunc(Number.isFinite(numeric) ? numeric : fallback))
}

/**
 * Expand the `@标题` tokens of existing text nodes into readable content.
 *
 * - Only text nodes with non-empty content are candidates. Image-node tokens
 *   are intentionally left in place because their image is already attached
 *   to the request as a reference.
 * - A token must be followed by end-of-string, whitespace or punctuation, so
 *   `@猫` never matches the start of `@猫猫`; titles are matched longest first.
 * - Duplicate text titles resolve to the first matching node in canvas order.
 * - Inserted content is never re-scanned, so a quoted `@token` inside a node
 *   cannot trigger a second expansion.
 * - Unknown or removed node titles are left untouched.
 * - Per-reference and total limits include an ellipsis when content is cut.
 *   When the total budget is exhausted, remaining tokens stay literal text.
 */
export function resolveMentionPrompt(
  prompt: string,
  nodes: readonly CanvasNodeData[],
  options: CanvasMentionResolveOptions = {},
): CanvasMentionResolution {
  const source = textValue(prompt)
  const entries = new Map<string, string>()
  for (const node of nodes) {
    if (!node || node.type !== 'text') continue
    if (options.excludeId && node.id === options.excludeId) continue
    const title = textValue(node.title).trim()
    if (!title || entries.has(title)) continue
    const content = textValue(node.metadata?.content).trim()
    if (!content) continue
    entries.set(title, content)
  }
  if (!entries.size) {
    return { text: source, resolved: 0, truncated: false, resolvedTitles: [] }
  }
  const titles = [...entries.keys()].sort((a, b) => b.length - a.length)
  const pattern = new RegExp(`(?<![A-Za-z0-9_])@(${titles.map(escapeRegExp).join('|')})(?=$|[\\s\\p{P}])`, 'gu')
  const perReference = clampLimit(options.perReferenceLimit, CANVAS_MENTION_PER_REFERENCE_LIMIT)
  const totalLimit = Math.max(0, Math.trunc(Number.isFinite(Number(options.totalLimit))
    ? Number(options.totalLimit)
    : CANVAS_MENTION_TOTAL_LIMIT))
  const promptLimit = clampLimit(options.maxPromptLength, CANVAS_MENTION_MAX_PROMPT_LENGTH, 0)
  let budget = Math.max(0, Math.min(totalLimit, promptLimit - source.length))
  let output = ''
  let lastIndex = 0
  let resolved = 0
  let truncated = false
  const resolvedTitles: string[] = []
  for (const match of source.matchAll(pattern)) {
    const index = match.index ?? 0
    const title = match[1]
    const prefix = `【引用节点「${title}」】\n`
    let content = entries.get(title) || ''
    let refTruncated = false
    if (content.length > perReference) {
      content = `${content.slice(0, Math.max(0, perReference - 1))}…`
      refTruncated = true
    }
    if (budget <= prefix.length) {
      // Not enough budget for the label plus at least one content character.
      truncated = true
      continue
    }
    if (prefix.length + content.length > budget) {
      content = `${content.slice(0, Math.max(0, budget - prefix.length - 1))}…`
      refTruncated = true
    }
    if (refTruncated) truncated = true
    const block = prefix + content
    output += source.slice(lastIndex, index) + block
    lastIndex = index + match[0].length
    budget = Math.max(0, budget - block.length)
    resolved += 1
    resolvedTitles.push(title)
  }
  output += source.slice(lastIndex)
  return { text: output, resolved, truncated, resolvedTitles }
}
