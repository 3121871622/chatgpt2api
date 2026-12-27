import {
  computed,
  toValue,
  watch,
  type ComputedRef,
  type MaybeRefOrGetter,
  type Ref,
} from 'vue'
import type { ModelCapabilities, ModelSizeOption } from '../types'

type CapabilityItem = { model: string; capabilities?: ModelCapabilities | null }

export const DEFAULT_SIZE_OPTIONS: ReadonlyArray<ModelSizeOption> = [
  { value: '', label: '自动' },
  { value: '1024x1024', label: '1024 × 1024' },
  { value: '1024x1536', label: '1024 × 1536' },
  { value: '1536x1024', label: '1536 × 1024' },
]

const DEFAULT_OUTPUT_FORMATS = ['png']

function fallbackSizeOptions(): ModelSizeOption[] {
  return DEFAULT_SIZE_OPTIONS.map((option) => ({ ...option }))
}

function normalizeSizeOptions(raw: unknown): ModelSizeOption[] {
  if (!Array.isArray(raw)) return fallbackSizeOptions()
  const options: ModelSizeOption[] = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const record = entry as Record<string, unknown>
    if (typeof record.value !== 'string' || typeof record.label !== 'string') continue
    if (record.value.length > 60 || record.label.length > 60) continue
    if (options.some((option) => option.value === record.value)) continue
    options.push({ value: record.value, label: record.label })
  }
  return options.length ? options : fallbackSizeOptions()
}

/** Missing / malformed capabilities fall back field-by-field to the old hard-coded defaults. */
export function normalizeModelCapabilities(raw: unknown): ModelCapabilities {
  const record = raw && typeof raw === 'object' && !Array.isArray(raw)
    ? raw as Record<string, unknown>
    : null
  if (!record) {
    return {
      size_options: fallbackSizeOptions(),
      max_n: 4,
      supports_mask: true,
      supports_stream: false,
      output_formats: [...DEFAULT_OUTPUT_FORMATS],
    }
  }
  const rawMax = Number(record.max_n)
  const maxN = Number.isFinite(rawMax) ? Math.min(8, Math.max(1, Math.trunc(rawMax))) : 4
  const formats = Array.isArray(record.output_formats)
    ? record.output_formats.filter((value): value is string => typeof value === 'string' && value.length > 0)
    : []
  return {
    size_options: normalizeSizeOptions(record.size_options),
    max_n: maxN,
    supports_mask: typeof record.supports_mask === 'boolean' ? record.supports_mask : true,
    supports_stream: typeof record.supports_stream === 'boolean' ? record.supports_stream : false,
    output_formats: formats.length ? [...new Set(formats)] : [...DEFAULT_OUTPUT_FORMATS],
  }
}

/**
 * Multi-model GenBox compares with one shared size/count control, so the
 * callable intersection is what every selected model accepts. An empty
 * selection (or the old response without capabilities) uses the defaults.
 */
function combineCapabilities(items: CapabilityItem[]): ModelCapabilities {
  if (!items.length) return normalizeModelCapabilities(null)
  let combined = normalizeModelCapabilities(items[0].capabilities)
  for (let index = 1; index < items.length; index += 1) {
    const next = normalizeModelCapabilities(items[index].capabilities)
    combined = {
      size_options: combined.size_options.filter((option) =>
        next.size_options.some((other) => other.value === option.value),
      ),
      max_n: Math.min(combined.max_n, next.max_n),
      supports_mask: combined.supports_mask && next.supports_mask,
      supports_stream: combined.supports_stream && next.supports_stream,
      output_formats: combined.output_formats.filter((format) => next.output_formats.includes(format)),
    }
  }
  return combined
}

export interface UseModelCapabilitiesResult {
  capabilities: ComputedRef<ModelCapabilities>
  sizeOptions: ComputedRef<ModelSizeOption[]>
  maxN: ComputedRef<number>
  countOptions: ComputedRef<number[]>
  supportsMask: ComputedRef<boolean>
  supportsStream: ComputedRef<boolean>
  outputFormats: ComputedRef<string[]>
}

/**
 * Read capabilities from the currently selected catalog item(s) and keep the
 * bound size/count refs inside the new model's allowed range.
 *
 * `selectionSource` may be a single model string (image/editing views) or an
 * array of model strings (GenBox compare; intersection of selected models).
 */
export function useModelCapabilities(
  itemsSource: MaybeRefOrGetter<readonly CapabilityItem[] | null | undefined>,
  selectionSource: MaybeRefOrGetter<string | readonly string[] | null | undefined>,
  size?: Ref<string>,
  count?: Ref<number>,
): UseModelCapabilitiesResult {
  const selectedItems = computed<CapabilityItem[]>(() => {
    const all = toValue(itemsSource) ?? []
    const selection = toValue(selectionSource)
    if (Array.isArray(selection)) {
      const wanted = new Set(selection)
      return all.filter((item) => wanted.has(item.model))
    }
    const wanted = typeof selection === 'string' ? selection : ''
    return wanted ? all.filter((item) => item.model === wanted) : []
  })

  const capabilities = computed<ModelCapabilities>(() => combineCapabilities(selectedItems.value))
  const sizeOptions = computed<ModelSizeOption[]>(() => capabilities.value.size_options)
  const maxN = computed<number>(() => capabilities.value.max_n)
  const countOptions = computed<number[]>(() =>
    Array.from({ length: maxN.value }, (_, index) => index + 1),
  )
  const supportsMask = computed<boolean>(() => capabilities.value.supports_mask)
  const supportsStream = computed<boolean>(() => capabilities.value.supports_stream)
  const outputFormats = computed<string[]>(() => capabilities.value.output_formats)

  if (size) {
    watch(
      [size, sizeOptions, selectedItems],
      () => {
        // During catalog reloads (group switch / first load) there is no
        // selected item yet; wait for the new model instead of clamping to
        // temporary default capabilities.
        if (!selectedItems.value.length) return
        const options = sizeOptions.value
        if (!options.length) {
          if (size.value !== '') size.value = ''
          return
        }
        if (options.some((option) => option.value === size.value)) return
        // Prefer the model's own "auto" option; otherwise use its first size.
        size.value = options.find((option) => option.value === '')?.value ?? options[0].value
      },
      { immediate: true },
    )
  }

  if (count) {
    watch(
      [count, maxN, selectedItems],
      () => {
        if (!selectedItems.value.length) return
        const raw = Number(count.value)
        const safe = Number.isFinite(raw) ? Math.trunc(raw) : 1
        const clamped = Math.min(maxN.value, Math.max(1, safe))
        if (count.value !== clamped) count.value = clamped
      },
      { immediate: true },
    )
  }

  return { capabilities, sizeOptions, maxN, countOptions, supportsMask, supportsStream, outputFormats }
}
