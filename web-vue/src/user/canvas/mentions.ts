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
 *
 * A suffixed token must not collide with a literal title either: if
 * `@C#1234` could mean title `C#1234` or title `C` plus an id suffix `1234`,
 * candidates escalate to longer suffixes (the plain-title candidate gets its
 * own suffix too) and the ambiguous bare span stays literal in prompts.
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
   * Exact token inserted for this candidate: `@标题` when that plain token
   * resolves uniquely, otherwise `@标题#suffix` so the id picks the right node.
   */
  token: string
  /** Short id-derived suffix (also displayed when the title is shared). */
  idSuffix: string
  /**
   * True when the token needs a `#suffix`: another node shares the normalized
   * title, or the plain title token would collide with an id-suffix token.
   */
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

function mentionSuffixMatches(info: CanvasMentionInfo, suffix: string): boolean {
  return (info.idKey !== '' && info.idKey.endsWith(suffix)) || info.idHash === suffix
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
  titleKey: string
  idKey: string
  idHash: string
  suffix: string
  /** Unique id suffixes, shortest first, then the stable hash fallback. */
  suffixOptions: string[]
  ambiguous: boolean
}

function buildMentionInfos(nodes: readonly CanvasNodeData[], excludeId?: string): CanvasMentionInfo[] {
  const pool = eligibleMentionNodes(nodes, excludeId)
  const infos: CanvasMentionInfo[] = pool.map((node) => ({
    node,
    title: textValue(node.title).trim(),
    titleKey: normalizeMentionTitle(node.title),
    idKey: mentionIdKey(node.id),
    idHash: mentionIdHash(node.id),
    suffix: '',
    suffixOptions: [],
    ambiguous: false,
  }))
  const titleCounts = new Map<string, number>()
  for (const info of infos) {
    titleCounts.set(info.titleKey, (titleCounts.get(info.titleKey) || 0) + 1)
  }
  // Count every suffix alias once per node. One pass over the id suffixes
  // replaces the old per-length O(pool) scans (the main 17x slowdown).
  const aliasCounts = new Map<string, number>()
  for (const info of infos) {
    info.ambiguous = (titleCounts.get(info.titleKey) || 0) > 1
    const aliases = new Set<string>()
    for (let length = MENTION_SUFFIX_MIN_LENGTH; length <= info.idKey.length; length += 1) {
      aliases.add(info.idKey.slice(-length))
    }
    aliases.add(info.idHash)
    for (const alias of aliases) aliasCounts.set(alias, (aliasCounts.get(alias) || 0) + 1)
  }
  for (const info of infos) {
    const options: string[] = []
    for (let length = MENTION_SUFFIX_MIN_LENGTH; length <= info.idKey.length; length += 1) {
      const suffix = info.idKey.slice(-length)
      if (aliasCounts.get(suffix) === 1) options.push(suffix)
    }
    if (aliasCounts.get(info.idHash) === 1 && !options.includes(info.idHash)) options.push(info.idHash)
    info.suffixOptions = options
    info.suffix = options[0] || info.idHash
  }
  return infos
}

interface CanvasMentionContext {
  infos: CanvasMentionInfo[]
  legacyTitles: CanvasMentionInfo[]
  titleGroups: Map<string, CanvasMentionInfo[]>
}

function buildMentionContext(nodes: readonly CanvasNodeData[], excludeId?: string): CanvasMentionContext {
  const infos = buildMentionInfos(nodes, excludeId)
  const titleGroups = new Map<string, CanvasMentionInfo[]>()
  for (const info of infos) {
    const group = titleGroups.get(info.titleKey)
    if (group) group.push(info)
    else titleGroups.set(info.titleKey, [info])
  }
  const legacyTitles = infos.filter((info) => !info.ambiguous).sort((a, b) => b.title.length - a.title.length)
  return { infos, legacyTitles, titleGroups }
}

interface CanvasMentionLookup {
  /** Chosen target node when exactly one interpretation exists. */
  info?: CanvasMentionInfo
  /** End offset (exclusive) of the token span. */
  end: number
  /** True when valid interpretations point at different nodes. */
  ambiguous: boolean
}

/**
 * Interpret the token starting at `at` (an `@`) against the current nodes.
 *
 * A bare unique title and an id-suffix token can describe the same text:
 * with a title `C#1234` and a node `C` whose id ends in `1234`, both
 * interpretations cover `@C#1234`. When valid interpretations point at
 * different nodes the span is ambiguous and must stay literal. A longer
 * suffix token (`@C#ode-b-1234`) or a suffixed title (`@C#1234#sA`) has a
 * single, longer interpretation and keeps working.
 */
function lookupMentionAt(
  source: string,
  at: number,
  context: CanvasMentionContext,
): CanvasMentionLookup | null {
  const { infos, legacyTitles, titleGroups } = context
  let plain: { info: CanvasMentionInfo; end: number } | null = null
  for (const info of legacyTitles) {
    if (!source.startsWith(info.title, at + 1)) continue
    const end = at + 1 + info.title.length
    if (source[end] === '#') continue
    if (!isMentionBoundaryChar(source[end])) continue
    plain = { info, end }
    break
  }

  // Find the longest '#'-shaped span that starts at this '@' and has a real
  // title before the '#'. Shorter suffix readings of the same text lose.
  let suffixEnd = -1
  let suffixMatches: CanvasMentionInfo[] = []
  let scanEnd = Math.min(source.length, at + 1 + MENTION_LABEL_SCAN_LIMIT)
  const nextAt = source.indexOf('@', at + 1)
  if (nextAt >= 0) scanEnd = Math.min(scanEnd, nextAt)
  const nextLine = source.indexOf('\n', at + 1)
  if (nextLine >= 0) scanEnd = Math.min(scanEnd, nextLine)
  if (at + 2 < scanEnd && !/\s/.test(source[at + 1])) {
    let hashAt = source.indexOf('#', at + 2)
    while (hashAt >= 0 && hashAt < scanEnd) {
      if (!/\s/.test(source[hashAt - 1])) {
        let candidateEnd = hashAt + 1
        while (candidateEnd < source.length && MENTION_SUFFIX_CHAR.test(source[candidateEnd])) candidateEnd += 1
        const suffix = source.slice(hashAt + 1, candidateEnd)
        if (suffix.length >= MENTION_SUFFIX_MIN_LENGTH && isMentionBoundaryChar(source[candidateEnd])) {
          const baseTitle = normalizeMentionTitle(source.slice(at + 1, hashAt))
          if (titleGroups.has(baseTitle) && candidateEnd > suffixEnd) {
            suffixEnd = candidateEnd
            suffixMatches = (titleGroups.get(baseTitle) || []).filter((info) => mentionSuffixMatches(info, suffix))
            if (!suffixMatches.length) {
              // A duplicate once had this title, then was renamed: keep the
              // old suffixed token pointing at the node via its id alone.
              suffixMatches = infos.filter((info) => mentionSuffixMatches(info, suffix))
            }
          }
        }
      }
      hashAt = source.indexOf('#', hashAt + 1)
    }
  }

  const suffixValid = suffixEnd >= 0 && suffixMatches.length === 1
  const suffixAmbiguous = suffixEnd >= 0 && suffixMatches.length > 1
  if (plain && suffixEnd >= 0) {
    if (suffixEnd > plain.end) {
      // The longer suffix span wins. This lets `@猫-1#suffix` resolve the
      // duplicate `猫-1` even though the shorter unique title `猫` ends at a
      // boundary; an unknown longer suffix still keeps the text literal.
      if (suffixValid) return { info: suffixMatches[0], end: suffixEnd, ambiguous: false }
      if (suffixAmbiguous) return { end: suffixEnd, ambiguous: true }
      return null
    }
    if (plain.end > suffixEnd) return { info: plain.info, end: plain.end, ambiguous: false }
    // Same span: a literal title and an id suffix disagree → stay literal.
    if (suffixValid) {
      if (plain.info === suffixMatches[0]) return { info: plain.info, end: plain.end, ambiguous: false }
      return { end: plain.end, ambiguous: true }
    }
    if (suffixAmbiguous) return { end: plain.end, ambiguous: true }
    return { info: plain.info, end: plain.end, ambiguous: false }
  }
  if (plain) return { info: plain.info, end: plain.end, ambiguous: false }
  if (suffixValid) return { info: suffixMatches[0], end: suffixEnd, ambiguous: false }
  if (suffixAmbiguous) return { end: suffixEnd, ambiguous: true }
  return null
}

interface CanvasMentionTokenChoice {
  token: string
  suffix: string
  suffixed: boolean
}

/**
 * Pick the shortest candidate token that resolves to exactly this node.
 * A id suffix can collide with another node's literal title (`@C#1234`), so
 * each candidate is tested against the same interpreter the resolver uses
 * and escalated to longer id suffixes/forced suffixing until unique.
 */
function mentionTokenChoice(
  info: CanvasMentionInfo,
  context: CanvasMentionContext,
): CanvasMentionTokenChoice {
  const resolvesToSelf = (body: string): boolean => {
    const lookup = lookupMentionAt(`@${body} `, 0, context)
    return !!lookup && !lookup.ambiguous && lookup.info === info
  }
  if (!info.ambiguous && resolvesToSelf(info.title)) {
    return { token: `@${info.title}`, suffix: info.suffix, suffixed: false }
  }
  for (const suffix of info.suffixOptions) {
    if (resolvesToSelf(`${info.title}#${suffix}`)) {
      return { token: `@${info.title}#${suffix}`, suffix, suffixed: true }
    }
  }
  // No id suffix survived every collision (only possible with adversarial
  // titles): keep the longest suffix so the id still dominates the choice.
  const fallback = info.suffixOptions[info.suffixOptions.length - 1] || info.suffix
  return { token: `@${info.title}#${fallback}`, suffix: fallback, suffixed: true }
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
  const context = buildMentionContext(nodes, options.excludeId)
  const { infos } = context
  const choices = infos.map((info) => mentionTokenChoice(info, context))
  const candidates: CanvasMentionCandidate[] = []
  for (let index = 0; index < infos.length; index += 1) {
    const info = infos[index]
    const choice = choices[index]
    const { node } = info
    const token = choice.token
    const ambiguous = info.ambiguous || choice.suffixed
    const titleNorm = normalizeMentionTitle(info.title)
    const tokenBodyNorm = normalizeMentionTitle(token.slice(1))
    if (query) {
      const matches = titleNorm.includes(query)
        || (ambiguous && tokenBodyNorm.includes(query))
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
        idSuffix: choice.suffix,
        ambiguous,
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
        idSuffix: choice.suffix,
        ambiguous,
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
  const context = buildMentionContext(nodes, options.excludeId)
  const { infos } = context
  if (!infos.length) {
    return { text: source, resolved: 0, truncated: false, resolvedTitles: [] }
  }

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
    const lookup = lookupMentionAt(source, at, context)
    if (!lookup) {
      cursor = at + 1
      continue
    }
    if (lookup.ambiguous || !lookup.info) {
      // A literal unique title and an id suffix (or several suffixes) point
      // at different nodes: leave the whole span untouched.
      cursor = Math.max(at + 1, lookup.end)
      continue
    }
    if (lookup.info.node.type === 'text' && textValue(lookup.info.node.metadata?.content).trim()) {
      tokens.push({ start: at, end: lookup.end, info: lookup.info })
    }
    cursor = Math.max(at + 1, lookup.end)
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
