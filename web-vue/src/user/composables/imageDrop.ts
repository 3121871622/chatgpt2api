/**
 * Pure rules behind the non-canvas image drop entries.
 *
 * Only drag events and File objects are read here; nothing touches Vue, the
 * network or a canvas, so the same validation can be exercised from Node.
 */

export const IMAGE_DROP_ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'] as const
export const IMAGE_DROP_FORMAT_LABEL = 'PNG / JPG / WebP / GIF'
export const IMAGE_DROP_MAX_BYTES = 50 * 1024 * 1024

const EXTENSION_TYPES: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  webp: 'image/webp',
  gif: 'image/gif',
}

// Some Windows registries still report the legacy JPEG MIME type.
const TYPE_ALIASES: Record<string, string> = {
  'image/jpg': 'image/jpeg',
  'image/pjpeg': 'image/jpeg',
}

export type ImageDropRejectReason = 'directory' | 'empty' | 'type' | 'size'

export interface ImageDropRejection {
  name: string
  reason: ImageDropRejectReason
  message: string
}

export interface ImageDropCollection {
  accepted: File[]
  rejected: ImageDropRejection[]
  overflow: number
  limit: number
}

export interface ImageDropCollectOptions {
  maxFiles?: number
  maxBytes?: number
  acceptedTypes?: readonly string[]
  directories?: ReadonlySet<string> | readonly string[]
}

/** True only when the drag carries files. Native text drags keep their default behaviour. */
export function isImageDragEvent(event: { dataTransfer?: DataTransfer | null } | null | undefined): boolean {
  const types = event?.dataTransfer?.types
  if (!types) return false
  for (let index = 0; index < types.length; index += 1) {
    if (String(types[index]).toLowerCase() === 'files') return true
  }
  return false
}

/** Chromium exposes dropped folders as entries; the File list alone can look like an empty file. */
export function directoryNamesFromTransfer(dataTransfer: DataTransfer | null | undefined): string[] {
  const names = new Set<string>()
  const items = dataTransfer?.items
  if (!items) return []
  for (let index = 0; index < items.length; index += 1) {
    const item = items[index]
    if (!item || item.kind !== 'file') continue
    try {
      const entry = typeof item.webkitGetAsEntry === 'function' ? item.webkitGetAsEntry() : null
      if (entry?.isDirectory && entry.name) names.add(entry.name)
    } catch {
      /* an item whose entry is locked is simply skipped */
    }
  }
  return [...names]
}

export function imageFileExtension(name: string): string {
  const base = String(name || '').toLowerCase()
  const dot = base.lastIndexOf('.')
  return dot > 0 && dot < base.length - 1 ? base.slice(dot + 1) : ''
}

function resolveImageType(file: File, name: string): string {
  const declared = String(file.type || '').toLowerCase()
  if (declared && declared !== 'application/octet-stream') {
    const aliased = TYPE_ALIASES[declared] || declared
    return aliased.startsWith('image/') ? aliased : ''
  }
  return EXTENSION_TYPES[imageFileExtension(name)] || ''
}

/**
 * Filters a dropped File list with the same accept list as the file inputs.
 * Empty files and folders are rejected before they can reach a decoder, and
 * only the first `maxFiles` valid images are accepted.
 */
export function collectImageFiles(
  input: FileList | readonly File[] | null | undefined,
  options: ImageDropCollectOptions = {},
): ImageDropCollection {
  const requested = Number.isFinite(options.maxFiles) ? Math.floor(options.maxFiles as number) : 1
  const maxFiles = Math.max(0, requested)
  const maxBytes = options.maxBytes ?? IMAGE_DROP_MAX_BYTES
  const acceptedTypes = new Set((options.acceptedTypes ?? IMAGE_DROP_ACCEPTED_TYPES).map((type) => type.toLowerCase()))
  const directories = new Set(options.directories ?? [])
  const files = input ? Array.from(input) : []
  const accepted: File[] = []
  const rejected: ImageDropRejection[] = []
  let overflow = 0

  for (const original of files) {
    if (!original || typeof original.name !== 'string') continue
    const name = original.name || '未命名文件'
    if (directories.has(name)) {
      rejected.push({ name, reason: 'directory', message: `${name} 是文件夹，已忽略` })
      continue
    }
    if (!(original.size > 0)) {
      rejected.push({ name, reason: 'empty', message: `${name} 是空文件，已忽略` })
      continue
    }
    const type = resolveImageType(original, name)
    if (!type || !acceptedTypes.has(type)) {
      rejected.push({ name, reason: 'type', message: `${name} 不是支持的图片格式（${IMAGE_DROP_FORMAT_LABEL}）` })
      continue
    }
    if (original.size > maxBytes) {
      const mb = Math.max(1, Math.round(maxBytes / (1024 * 1024)))
      rejected.push({ name, reason: 'size', message: `${name} 超过 ${mb}MB` })
      continue
    }
    if (accepted.length >= maxFiles) {
      overflow += 1
      continue
    }
    // Extension fallback exists for files whose MIME is blank; normalise it so
    // each view's existing `file.type.startsWith('image/')` guard still passes.
    accepted.push(original.type === type
      ? original
      : new File([original], name, { type, lastModified: original.lastModified || Date.now() }))
  }

  return { accepted, rejected, overflow, limit: maxFiles }
}

/** One-line notice for single-image entries; folders/empty/oversize/overflow are all reported. */
export function describeImageDropResult(result: ImageDropCollection): string {
  const parts: string[] = []
  if (result.rejected.length) parts.push(result.rejected.map((item) => item.message).join('；'))
  if (result.overflow > 0) {
    parts.push(result.limit === 1
      ? `一次只能载入 1 张图片，已使用第一张，忽略其余 ${result.overflow} 张`
      : `最多还能添加 ${result.limit} 张，已忽略 ${result.overflow} 张`)
  }
  return parts.join('；')
}
