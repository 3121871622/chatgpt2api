/**
 * Pure helpers for the canvas generator's "@ node" mentions.
 *
 * The prompt keeps the short `@标题` token while the user is editing; a text
 * node is expanded to its content only when the request is sent. Image-node
 * tokens stay in the prompt because their primary image is attached to the
 * generator's reference list instead. Nothing in this module touches the DOM,
 * so the behaviour is exercised by `mentions.test.mjs` under plain Node.
 *
 * When two eligible nodes share a normalized title, a plain `@标题` cannot say
 * which node is meant. Selection then inserts `@标题#<short-id>`; the suffix
 * alone identifies the node at resolve time (title comparison is only used to
 * decide whether a bare legacy token is safe). Bare tokens for duplicated
 * titles are deliberately left untouched.
 */
import type { CanvasNodeData } from './types'

export const CANVAS_MENTION_MAX_IMAGES = 10
export const CANVAS_MENTION_QUERY_MAX_LENGTH = 64
export const CANVAS_MENTION_PER_REFERENCE_LIMIT = 2000
export const CANVAS_MENTION_TOTAL_LIMIT = 6000
/** Kept in sync with the workshop prompt field's backend max_length. */
export const CANVAS_MENTION_MAX_PROMPT_LENGTH = 50_000

const MENTION_WORD_CHAR = /[A-Za-z0-9_]/
const MENTION_SUFFIX_CHAR = /[A-Za-z0-9_-]/
const MENTION_SUFFIX_MIN_LENGTH = 4
/** Only scan a reasonable distance between an @ and its #suffix. */
const MENTION_LABEL_SCAN_LIMIT = 200

export interface CanvasMentionToken {
  /** Text typed after the `@`, before the caret (may include `#suffix`). */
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
  /**
   * Exact token inserted for this candidate: `@标题` when that title is
   * unique, otherwise `@标题#suffix` so the id can pick the right node.
   */
  token: string
  /** Short id-derived suffix (also displayed when the title is shared). */
  idSuffix: string
  /** True when another eligible text/image node shares the normalized title. */
  ambiguous: boolean
}

export interface CanvasMentionCandidateOptions {
  /** The generator's own node; it is never offered as a reference. */
  excludeId?: string
  /** Text after `@`; matches the title or the disambiguated `标题#id` token. */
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

function textValue(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function excerptOf(value: string, limit = 90): string {
  const compact = value.replace(/\s+/g, ' ').trim()
  return compact.length > limit ? `${compact.slice(0, limit)}…` : compact
}

/** Title comparison key: NFKC, trimmed, collapsed whitespace, lower case. */
export function normalizeMentionTitle(value: string): string {
  return textValue(value).normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase()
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

/** ID characters safe inside a `#suffix` (the token is whitespace-delimited). */
function mentionIdKey(id: string): string {
  return textValue(id).replace(/[^A-Za-z0-9_-]/g, '')
}

/** Stable fallback for ids that have no usable alphanumeric suffix. */
function mentionIdHash(id: string): string {
  let hash = 2166136261
  for (let index = 0; index < id.length; index += 1) {
    hash ^= id.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return `h${(hash >>> 0).toString(36).padStart(7, '0')}`
}

function mentionSuffixMatches(node: CanvasNodeData, suffix: string): boolean {
  const key = mentionIdKey(node.id)
  return (key !== '' && key.endsWith(suffix)) || mentionIdHash(node.id) === suffix
}

/**
 * Shortest id suffix (at least 4 chars) that names exactly one eligible node.
 * A 4-char suffix is tried first, then longer ones, so collisions extend it.
 * Ids without usable characters fall back to a stable `h<hash>` suffix.
 */
function mentionSuffixFor(node: CanvasNodeData, pool: readonly CanvasNodeData[]): string {
  const key = mentionIdKey(node.id)
  for (let length = MENTION_SUFFIX_MIN_LENGTH; length <= key.length; length += 1) {
    const suffix = key.slice(-length)
    let matches = 0
    for (const item of pool) {
      if (mentionSuffixMatches(item, suffix)) matches += 1
    }
    if (matches === 1) return suffix
  }
  return mentionIdHash(node.id)
}

function eligibleMentionNodes(nodes: readonly CanvasNodeData[], excludeId?: string): CanvasNodeData[] {
  return nodes.filter((node): node is CanvasNodeData => !!node
    && (node.type === 'text' || node.type === 'image')
    && !(excludeId && node.id === excludeId)
    && textValue(node.title).trim() !== '')
}

interface CanvasMentionInfo {
  node: CanvasNodeData
  title: string
  suffix: string
  ambiguous: boolean
}

function buildMentionInfos(nodes: readonly CanvasNodeData[], excludeId?: string): CanvasMentionInfo[] {
  const pool = eligibleMentionNodes(nodes, excludeId)
  const titleCounts = new Map<string, number>()
  for (const node of pool) {
    const key = normalizeMentionTitle(node.title)
    titleCounts.set(key, (titleCounts.get(key) || 0) + 1)
  }
  return pool.map((node) => {
    const title = textValue(node.title).trim()
    return {
      node,
      title,
      suffix: mentionSuffixFor(node, pool),
      ambiguous: (titleCounts.get(normalizeMentionTitle(title)) || 0) > 1,
    }
  })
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
 *
 * `ambiguous` is true when another eligible node normalizes to the same title
 * (including across text/image types); those candidates carry a `#suffix`.
 */
export function canvasMentionCandidates(
  nodes: readonly CanvasNodeData[],
  options: CanvasMentionCandidateOptions = {},
): CanvasMentionCandidate[] {
  const query = normalizeMentionTitle(textValue(options.query))
  const limit = options.limit === undefined
    ? Number.POSITIVE_INFINITY
    : Math.max(0, Math.trunc(Number.isFinite(options.limit) ? options.limit : Number.POSITIVE_INFINITY))
  const infos = buildMentionInfos(nodes, options.excludeId)
  const candidates: CanvasMentionCandidate[] = []
  for (const info of infos) {
    const { node } = info
    const token = info.ambiguous ? `@${info.title}#${info.suffix}` : `@${info.title}`
    const titleNorm = normalizeMentionTitle(info.title)
    const tokenBodyNorm = normalizeMentionTitle(token.slice(1))
    if (query) {
      const matches = titleNorm.includes(query)
        || (info.ambiguous && tokenBodyNorm.includes(query))
      if (!matches) continue
    }
    if (node.type === 'image') {
      const url = primaryImageUrl(node)
      candidates.push({
        id: node.id,
        type: 'image',
        title: info.title,
        previewUrl: url,
        excerpt: url ? '图片 · 将加入参考图' : '图片 · 暂无可用图片',
        token,
        idSuffix: info.suffix,
        ambiguous: info.ambiguous,
      })
    } else {
      const content = textValue(node.metadata?.content).trim()
      candidates.push({
        id: node.id,
        type: 'text',
        title: info.title,
        previewUrl: '',
        excerpt: content ? `文本 · ${excerptOf(content)}` : '文本 · 暂无内容',
        token,
        idSuffix: info.suffix,
        ambiguous: info.ambiguous,
      })
    }
  }
  if (query) {
    const prefix: CanvasMentionCandidate[] = []
    const rest: CanvasMentionCandidate[] = []
    for (const item of candidates) {
      const body = normalizeMentionTitle(item.token.slice(1))
      if (normalizeMentionTitle(item.title).startsWith(query) || body.startsWith(query)) prefix.push(item)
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
 *
 * Pass the token body without the leading `@` (a disambiguated candidate's
 * `title#suffix` works too).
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

/**
 * When the caret sits inside an existing `@…` token, selecting a candidate
 * must replace the token's tail too, otherwise the residue stays behind as
 * `@新 token旧尾巴`. `tokens` are candidate tokens (`@标题` or
 * `@标题#suffix`) from the current canvas; a matching token covers titles
 * containing spaces/punctuation. Without a match the rest of the
 * non-whitespace run is consumed instead.
 */
export function mentionReplaceEnd(value: string, caret: number, tokens: readonly string[] = []): number {
  const safeCaret = Math.max(0, Math.min(value.length, Math.trunc(Number.isFinite(caret) ? caret : value.length)))
  const token = mentionTokenAt(value, safeCaret)
  if (!token) return safeCaret
  let end = safeCaret
  let matched = false
  for (const text of tokens) {
    const candidate = textValue(text)
    if (!candidate.startsWith('@') || !value.startsWith(candidate, token.start)) continue
    const candidateEnd = token.start + candidate.length
    if (candidateEnd < safeCaret) continue
    end = Math.max(end, candidateEnd)
    matched = true
  }
  if (matched) return end
  while (end < value.length && !/\s/.test(value[end]) && value[end] !== '@') end += 1
  return end
}

function clampLimit(value: unknown, fallback: number, minimum = 1): number {
  const numeric = Number(value)
  return Math.max(minimum, Math.trunc(Number.isFinite(numeric) ? numeric : fallback))
}

function isMentionBoundaryChar(ch: string | undefined): boolean {
  return ch === undefined || /\s/.test(ch) || /\p{P}/u.test(ch)
}

interface CanvasMentionFoundToken {
  start: number
  end: number
  info: CanvasMentionInfo
}

/**
 * Expand the `@标题` / `@标题#suffix` tokens of existing text nodes into
 * readable content.
 *
 * - Only text nodes with non-empty content are expanded. Image tokens (with or
 *   without a suffix) are left in place because their image is already
 *   attached to the request.
 * - A bare `@标题` is expanded only when that normalized title belongs to
 *   exactly one eligible text/image node. Duplicated or cross-type titles
 *   stay literal (never "first node wins"); use the candidate's suffixed
 *   token instead.
 * - `@标题#suffix` is resolved by the id suffix only, so it still points at
 *   the right node after a rename. Unknown or ambiguous suffixes are left
 *   untouched and never fall back to a title match.
 * - Tokens must be followed by end-of-string, whitespace or punctuation and
 *   must not be glued to an ASCII word (e-mail protection). A bare token that
 *   looks like a suffixed token (`@标题#…`) is never resolved by title.
 * - Inserted content is never re-scanned, so a quoted token inside a node
 *   cannot trigger a second expansion.
 * - Duplicate text titles are disambiguated by suffix; the first node is not
 *   silently preferred.
 * - Per-reference and total limits include an ellipsis when content is cut.
 *   When the total budget is exhausted, remaining tokens stay literal text.
 */
export function resolveMentionPrompt(
  prompt: string,
  nodes: readonly CanvasNodeData[],
  options: CanvasMentionResolveOptions = {},
): CanvasMentionResolution {
  const source = textValue(prompt)
  const infos = buildMentionInfos(nodes, options.excludeId)
  if (!infos.length) {
    return { text: source, resolved: 0, truncated: false, resolvedTitles: [] }
  }
  const legacyTitles = infos
    .filter((info) => !info.ambiguous)
    .sort((a, b) => b.title.length - a.title.length)

  // ---- scan the prompt for token spans -------------------------------------
  const tokens: CanvasMentionFoundToken[] = []
  let cursor = 0
  while (cursor < source.length) {
    const at = source.indexOf('@', cursor)
    if (at < 0) break
    if (at > 0 && MENTION_WORD_CHAR.test(source[at - 1])) {
      cursor = at + 1
      continue
    }
    let scanEnd = Math.min(source.length, at + 1 + MENTION_LABEL_SCAN_LIMIT)
    const nextAt = source.indexOf('@', at + 1)
    if (nextAt >= 0) scanEnd = Math.min(scanEnd, nextAt)
    const nextLine = source.indexOf('\n', at + 1)
    if (nextLine >= 0) scanEnd = Math.min(scanEnd, nextLine)

    // Prefer a literal unique title before trying a '#suffix'. This keeps
    // titles such as "C#1234" working and prevents an unrelated node whose id
    // ends in 1234 from hijacking `@C#1234`.
    let plainTitleMatch: { info: CanvasMentionInfo; end: number } | null = null
    for (const info of legacyTitles) {
      if (!source.startsWith(info.title, at + 1)) continue
      const tokenEnd = at + 1 + info.title.length
      if (source[tokenEnd] === '#') continue
      if (!isMentionBoundaryChar(source[tokenEnd])) continue
      plainTitleMatch = { info, end: tokenEnd }
      break
    }
    if (plainTitleMatch) {
      if (plainTitleMatch.info.node.type === 'text' && textValue(plainTitleMatch.info.node.metadata?.content).trim()) {
        tokens.push({ start: at, end: plainTitleMatch.end, info: plainTitleMatch.info })
      }
      cursor = plainTitleMatch.end
      continue
    }

    let suffixToken: { info: CanvasMentionInfo; end: number } | null = null
    let sawSuffixShape = false
    if (at + 2 < scanEnd && !/\s/.test(source[at + 1])) {
      let hashAt = source.indexOf('#', at + 2)
      while (hashAt >= 0 && hashAt < scanEnd) {
        if (!/\s/.test(source[hashAt - 1])) {
          let suffixEnd = hashAt + 1
          while (suffixEnd < source.length && MENTION_SUFFIX_CHAR.test(source[suffixEnd])) suffixEnd += 1
          const suffix = source.slice(hashAt + 1, suffixEnd)
          if (suffix.length >= MENTION_SUFFIX_MIN_LENGTH && isMentionBoundaryChar(source[suffixEnd])) {
            // A '#' inside a real title (e.g. "C#1234") is not an id suffix.
            // The text before '#' must be that node's normalized title before
            // suffix matching is allowed; otherwise an unrelated node whose id
            // happens to end in the same digits could hijack the reference.
            const baseTitle = normalizeMentionTitle(source.slice(at + 1, hashAt))
            const baseHasTitle = infos.some((info) => normalizeMentionTitle(info.title) === baseTitle)
            let matches = infos.filter((info) => (
              normalizeMentionTitle(info.title) === baseTitle
              && mentionSuffixMatches(info.node, suffix)
            ))
            if (!matches.length && baseHasTitle) {
              // Duplicate was renamed after a suffixed token was inserted:
              // the old title still names a sibling, so preserve the stable
              // id-suffix lookup for that legacy token.
              matches = infos.filter((info) => mentionSuffixMatches(info.node, suffix))
            }
            if (matches.length === 1) {
              suffixToken = { info: matches[0], end: suffixEnd }
              break
            }
            if (baseHasTitle) sawSuffixShape = true
          }
        }
        hashAt = source.indexOf('#', hashAt + 1)
      }
    }

    if (suffixToken) {
      if (suffixToken.info.node.type === 'text' && textValue(suffixToken.info.node.metadata?.content).trim()) {
        tokens.push({ start: at, end: suffixToken.end, info: suffixToken.info })
      }
      cursor = suffixToken.end
      continue
    }
    if (sawSuffixShape) {
      // An id-bearing token with an unknown/ambiguous suffix: leave it exactly
      // as written and never interpret its title part as a plain reference.
      cursor = at + 1
      continue
    }

    let matched = false
    for (const info of legacyTitles) {
      if (!source.startsWith(info.title, at + 1)) continue
      const tokenEnd = at + 1 + info.title.length
      if (source[tokenEnd] === '#') continue
      if (!isMentionBoundaryChar(source[tokenEnd])) continue
      matched = true
      if (info.node.type === 'text' && textValue(info.node.metadata?.content).trim()) {
        tokens.push({ start: at, end: tokenEnd, info })
      }
      cursor = tokenEnd
      break
    }
    if (!matched) cursor = at + 1
  }

  // ---- expand the found tokens within the length budgets -------------------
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
  for (const token of tokens) {
    const { info } = token
    const prefix = `【引用节点「${info.title}」】\n`
    let content = textValue(info.node.metadata?.content).trim()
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
    output += source.slice(lastIndex, token.start) + block
    lastIndex = token.end
    budget = Math.max(0, budget - block.length)
    resolved += 1
    resolvedTitles.push(info.title)
  }
  output += source.slice(lastIndex)
  return { text: output, resolved, truncated, resolvedTitles }
}
