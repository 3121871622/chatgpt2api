/**
 * Pure helpers for GenBox「AI 消除」(mask repaint).
 *
 * The shared KlongMaskEditor can only paint on bytes the browser can read, and
 * the paid request is a multipart `images` + `mask` image edit.  Nothing in
 * this file touches Vue or the DOM, so node assertions can cover the
 * same-origin URL gate, the confirmation guard and the exact request body.
 */

export const GENBOX_ERASE_PROMPT_MAX = 2000
export const GENBOX_ERASE_MAX_SOURCE_BYTES = 50 * 1024 * 1024
export const GENBOX_ERASE_DEFAULT_PROMPT = '移除被涂抹区域内的对象，并自然补全背景；保持其它区域不变。'
/** Same wording Klong / Canvas append when an edit request carries a mask. */
export const GENBOX_ERASE_MASK_INSTRUCTION = '已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。'
export const GENBOX_ERASE_SOURCE_MESSAGE = 'AI 消除只读取本地选择的底图或本站同源图片；外链图片请先下载后重新选择底图。'

/**
 * Normalize an AI-erase source to an absolute same-origin URL.
 *
 * Returns '' when the source may not be fetched: external hosts, protocol
 * relative URLs, embedded credentials and non-http schemes are all rejected so
 * the mask editor can never become an open image proxy.  The view only calls
 * this when there is no local File; a same-origin `/images/...` result or a
 * route-provided relative URL is what normally passes.
 */
export function genboxEraseSourceUrl(raw: string, origin: string): string {
  const text = String(raw ?? '').trim()
  if (!text) return ''
  let base: URL
  try {
    base = new URL(origin)
  } catch {
    return ''
  }
  try {
    const resolved = new URL(text, base.href)
    if (resolved.origin !== base.origin) return ''
    if (resolved.protocol !== 'http:' && resolved.protocol !== 'https:') return ''
    if (resolved.username || resolved.password) return ''
    return resolved.href
  } catch {
    return ''
  }
}

/** User-facing reason an erase source cannot be read; '' means it may be fetched. */
export function genboxEraseSourceProblem(raw: string, origin: string): string {
  const text = String(raw ?? '').trim()
  if (!text) return '当前底图缺少可读取的图片地址，请重新选择底图。'
  return genboxEraseSourceUrl(text, origin) ? '' : GENBOX_ERASE_SOURCE_MESSAGE
}

/** Only the submitted copy gets the repaint instruction; the editable prompt stays clean. */
export function genboxErasePrompt(prompt: string): string {
  const text = String(prompt ?? '').trim()
  if (!text) return ''
  return `${text}\n\n${GENBOX_ERASE_MASK_INSTRUCTION}`
}

export interface GenBoxEraseGuardInput {
  hasDraft: boolean
  sourceId: string
  currentSourceId: string
  prompt: string
  model: string
  modelAvailable: boolean
  supportsMask: boolean
}

/**
 * User-facing reason the pending AI-erase draft cannot be submitted; '' means
 * the request may proceed.  The panel renders this message AND `startErase`
 * re-checks it before building the multipart body, so a stale draft, a model
 * without `supports_mask` or an empty prompt can never start a paid call.
 */
export function genboxEraseBlockReason(input: GenBoxEraseGuardInput): string {
  if (!input.hasDraft) return '请先点「AI 消除」，在底图上涂抹并应用蒙版。'
  if (!input.sourceId || input.sourceId !== input.currentSourceId) return '底图已变化，请重新点「AI 消除」涂抹并应用蒙版。'
  if (!String(input.model ?? '').trim()) return '请选择支持蒙版的 AI 消除模型。'
  if (!input.modelAvailable) return '当前没有可用的支持蒙版模型，请稍后重试或更换模型。'
  if (!input.supportsMask) return '当前模型不支持蒙版局部重绘，请更换支持蒙版的模型。'
  const text = String(input.prompt ?? '').trim()
  if (!text) return '请输入消除要求：要移除什么、背景如何补全。'
  if (text.length > GENBOX_ERASE_PROMPT_MAX) return `消除要求不能超过 ${GENBOX_ERASE_PROMPT_MAX} 个字符。`
  return ''
}

export interface GenBoxEraseFormInput {
  prompt: string
  model: string
  quality?: string
  size?: string | null
  image: Blob
  imageName: string
  mask: Blob
  maskName: string
}

/**
 * Build the paid AI-erase multipart body: exactly one source image and one
 * mask, n=1.  It never sends `image_url`, so no server-side URL fetch is
 * introduced; `response_format=url` matches the other GenBox edits.
 */
export function genboxEraseForm(input: GenBoxEraseFormInput): FormData {
  const prompt = genboxErasePrompt(input.prompt)
  if (!prompt) throw new Error('请输入消除要求')
  if (!String(input.model ?? '').trim()) throw new Error('请选择 AI 消除模型')
  if (!input.image || !input.mask) throw new Error('AI 消除缺少底图或蒙版，请重新涂抹并应用蒙版')
  const form = new FormData()
  form.append('prompt', prompt)
  form.append('model', input.model)
  form.append('n', '1')
  form.append('quality', input.quality || 'auto')
  if (input.size) form.append('size', input.size)
  form.append('response_format', 'url')
  form.append('images', input.image, input.imageName || 'genbox-erase-source.png')
  form.append('mask', input.mask, input.maskName || 'genbox-erase-mask.png')
  return form
}
