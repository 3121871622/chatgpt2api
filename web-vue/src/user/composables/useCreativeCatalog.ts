import {
  computed,
  ref,
  toValue,
  watch,
  type ComputedRef,
  type MaybeRefOrGetter,
  type Ref,
} from 'vue'
import { creativeApi, errorMessage } from '../api'
import type {
  CreativeCatalogItem,
  CreativeCatalogResponse,
  CreativeOperation,
} from '../types'

interface CatalogEntry {
  response: Ref<CreativeCatalogResponse | null>
  loading: Ref<boolean>
  error: Ref<string>
  loaded: Ref<boolean>
  inflight: Promise<void> | null
}

const cache = new Map<CreativeOperation, CatalogEntry>()

const EMPTY_MESSAGES: Record<CreativeOperation, string> = {
  'image.generate':
    '当前分组暂无可用于图片生成的模型：模型需已定价、已绑定启用渠道，且渠道具备「绘画」能力。',
  'image.edit':
    '当前分组暂无支持图片编辑的模型：请为渠道勾选「图片编辑」能力，并确认模型已定价、渠道已绑定当前分组。',
  'chat.complete':
    '当前分组暂无可用于文本对话的模型：模型需已定价、已绑定启用渠道，且渠道具备「文本」能力。',
}

function entryFor(operation: CreativeOperation): CatalogEntry {
  let entry = cache.get(operation)
  if (!entry) {
    entry = {
      response: ref<CreativeCatalogResponse | null>(null),
      loading: ref(false),
      error: ref(''),
      loaded: ref(false),
      inflight: null,
    }
    cache.set(operation, entry)
  }
  return entry
}

async function loadOperation(operation: CreativeOperation, force = false): Promise<void> {
  const entry = entryFor(operation)
  if (!force && entry.response.value) return
  if (entry.inflight) return entry.inflight
  entry.loading.value = true
  entry.error.value = ''
  entry.inflight = creativeApi
    .catalog(operation)
    .then((result) => {
      entry.response.value = result
      entry.loaded.value = true
    })
    .catch((err: unknown) => {
      entry.error.value = errorMessage(err, '模型目录加载失败，请稍后重试')
      entry.loaded.value = true
    })
    .finally(() => {
      entry.loading.value = false
      entry.inflight = null
    })
  return entry.inflight
}

/** Ensure an operation's catalog is loaded and return its callable items. */
export async function ensureCreativeCatalog(operation: CreativeOperation): Promise<CreativeCatalogItem[]> {
  await loadOperation(operation)
  return cache.get(operation)?.response.value?.items ?? []
}

/** Drop every cached catalog (on logout / session reset). */
export function resetCreativeCatalog(): void {
  for (const entry of cache.values()) {
    entry.response.value = null
    entry.error.value = ''
    entry.loaded.value = false
    entry.loading.value = false
    entry.inflight = null
  }
  cache.clear()
}

export function creativeCatalogEmptyMessage(
  operation: CreativeOperation,
  emptyReason?: string | null,
): string {
  const reason = (emptyReason || '').trim()
  if (reason && reason !== 'no_models_for_operation' && /[\u3400-\u9fff]/.test(reason)) return reason
  return EMPTY_MESSAGES[operation] || '当前分组暂无可用模型，请联系站点管理员。'
}

export interface CreativeCatalogBinding {
  operation: ComputedRef<CreativeOperation>
  items: ComputedRef<CreativeCatalogItem[]>
  loading: ComputedRef<boolean>
  error: ComputedRef<string>
  loaded: ComputedRef<boolean>
  emptyReason: ComputedRef<string>
  emptyMessage: ComputedRef<string>
  ensureLoaded: (force?: boolean) => Promise<void>
  reload: () => Promise<void>
  findModel: (model: string) => CreativeCatalogItem | null
}

export interface CreativeCatalogOptions {
  /** Defaults to true: load as soon as the composable is created / operation changes. */
  autoLoad?: boolean
}

/**
 * Shared creative model catalog.
 *
 * - loads `/api/user/creative/catalog?operation=...` once per operation (cached
 *   across views and in-flight requests);
 * - lets the caller pass a selected-model ref: when the list is loaded and the
 *   current value is missing (or unsupported for this operation), it falls
 *   back to the first callable item — or clears it when the catalog is empty;
 * - `reload()` bypasses the cache for an explicit retry.
 */
export function useCreativeCatalog(
  operationSource: MaybeRefOrGetter<CreativeOperation>,
  selectedModel?: Ref<string>,
  options: CreativeCatalogOptions = {},
): CreativeCatalogBinding {
  const operation = computed<CreativeOperation>(() => toValue(operationSource))

  const entry = computed<CatalogEntry>(() => entryFor(operation.value))
  const items = computed<CreativeCatalogItem[]>(() => entry.value.response.value?.items ?? [])
  const loading = computed(() => entry.value.loading.value)
  const error = computed(() => entry.value.error.value)
  const loaded = computed(() => entry.value.loaded.value)
  const emptyReason = computed(() => entry.value.response.value?.empty_reason ?? '')
  const emptyMessage = computed(() => creativeCatalogEmptyMessage(operation.value, emptyReason.value))

  const ensureLoaded = (force = false): Promise<void> => loadOperation(operation.value, force)
  const reload = (): Promise<void> => loadOperation(operation.value, true)
  const findModel = (model: string): CreativeCatalogItem | null =>
    items.value.find((item) => item.model === model) ?? null

  if (options.autoLoad !== false) {
    watch(
      operation,
      () => {
        void ensureLoaded()
      },
      { immediate: true },
    )
  }

  if (selectedModel) {
    watch(
      [items, operation, loaded, selectedModel],
      () => {
        if (!loaded.value) return
        const list = items.value
        if (!list.length) {
          if (selectedModel.value) selectedModel.value = ''
          return
        }
        if (!selectedModel.value || !list.some((item) => item.model === selectedModel.value)) {
          selectedModel.value = list[0].model
        }
      },
      { immediate: true },
    )
  }

  return {
    operation,
    items,
    loading,
    error,
    loaded,
    emptyReason,
    emptyMessage,
    ensureLoaded,
    reload,
    findModel,
  }
}
