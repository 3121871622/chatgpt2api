<template>
  <div class="logs-system-view">
    <div v-if="desktopViewport" class="logs-system-desktop">
      <TableShell
        class="logs-system-table"
        :scroll-mode="layoutMode === 'workspace' ? 'contained' : 'page'"
        hover-rows
        sticky-header
        unframed
        :loading="isFetching && visibleLogs.length === 0"
        loading-title="正在加载日志"
        loading-description="正在获取最新日志数据。"
        :show-empty="!isFetching && visibleLogs.length === 0"
        :empty-colspan="9"
        :empty-title="logsLoadError ? '日志加载失败' : '暂无日志'"
        :empty-description="logsLoadError || '换个筛选条件或刷新后再看。'"
        :scroll-class="layoutMode === 'workspace' ? 'max-h-[min(36rem,60dvh)] lg:max-h-none' : ''"
        table-class="w-full min-w-[1080px] table-fixed"
        head-class="normal-case tracking-normal"
        style="--table-shell-footer-padding: 12px 0 0"
      >
        <template #head>
          <tr>
            <th class="w-[3%] py-3 pl-4 pr-2">
              <Checkbox
                :model-value="allVisibleLogsSelected"
                :indeterminate="someVisibleLogsSelected"
                :disabled="visibleLogs.length === 0"
                @update:model-value="emit('toggle-select-all-visible', $event)"
              >
                <span class="sr-only">全选当前页日志</span>
              </Checkbox>
            </th>
            <th class="w-[8%] py-3 pr-5">时间</th>
            <th class="w-[17%] py-3 pr-5">请求</th>
            <th class="w-[13%] py-3 pr-5">执行</th>
            <th class="w-[14%] py-3 pr-5">分辨率</th>
            <th class="w-[8%] py-3 pr-5">耗时</th>
            <th class="w-[7%] py-3 pr-5">图片</th>
            <th class="w-[17%] py-3 pr-5">结果</th>
            <th class="w-[13%] py-3 pr-4 text-right">操作</th>
          </tr>
        </template>

        <LogsSystemRow
          v-for="item in visibleLogs"
          :key="item.id"
          :item="item"
          :signature="rowSignature(item)"
          :selected="isLogSelected(item.id)"
          :first-image-broken="isPreviewBroken(item.imageUrls[0] || '')"
          @toggle-selection="handleToggleLogSelection"
          @open-detail="emit('open-detail', $event)"
          @request-delete-log="emit('request-delete-log', $event)"
          @image-error="emit('image-error', $event)"
        />

        <template #footer>
          <ListPagination
            :page="page"
            :page-size="pageSize"
            :layout-mode="layoutMode"
            :total-count="totalCount"
            :page-size-options="systemLogPageSizeOptions"
            unit="条日志"
            :disabled="isFetching"
            @update:page="emit('update:page', $event)"
            @update:page-size="emit('update:pageSize', $event)"
            @update:layout-mode="emit('update:layoutMode', $event)"
          />
        </template>
      </TableShell>
    </div>

    <div v-else class="logs-system-mobile">
      <div v-if="visibleLogs.length" class="logs-mobile-bar">
        <Checkbox
          class="logs-mobile-bar__select"
          :model-value="allVisibleLogsSelected"
          :indeterminate="someVisibleLogsSelected"
          @update:model-value="emit('toggle-select-all-visible', $event)"
        >
          <span class="logs-mobile-bar__label">全选当前页</span>
        </Checkbox>
        <span class="logs-mobile-bar__count">本页 {{ visibleLogs.length }} 条</span>
      </div>

      <PageLoadingState
        v-if="isFetching && visibleLogs.length === 0"
        title="正在加载日志"
        description="正在获取最新日志数据。"
        compact
      />
      <StateBlock
        v-else-if="visibleLogs.length === 0"
        :title="logsLoadError ? '日志加载失败' : '暂无日志'"
        :description="logsLoadError || '换个筛选条件或刷新后再看。'"
        dashed
        compact
      />
      <ul v-else class="logs-mobile-cards" :aria-busy="isFetching || undefined">
        <li v-for="item in visibleLogs" :key="item.id">
          <LogsMobileCard
            :item="item"
            :selected="isLogSelected(item.id)"
            :first-image-broken="isPreviewBroken(item.imageUrls[0] || '')"
            @toggle-selection="handleToggleLogSelection"
            @open-detail="emit('open-detail', $event)"
            @request-delete-log="emit('request-delete-log', $event)"
            @image-error="emit('image-error', $event)"
          />
        </li>
      </ul>

      <ListPagination
        class="logs-mobile-pagination"
        :page="page"
        :page-size="pageSize"
        :total-count="totalCount"
        :page-size-options="systemLogPageSizeOptions"
        unit="条日志"
        :disabled="isFetching"
        @update:page="emit('update:page', $event)"
        @update:page-size="emit('update:pageSize', $event)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Checkbox, TableShell } from 'nanocat-ui'

import ListPagination from '@/components/ai/ListPagination.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import StateBlock from '@/components/ai/StateBlock.vue'
import type { SystemLogRow } from '@/api/logs'
import type { ListLayoutMode } from '@/composables/useListLayoutPreference'
import LogsMobileCard from '@/views/logs/LogsMobileCard.vue'
import LogsSystemRow from '@/views/logs/LogsSystemRow.vue'
import {
  systemLogPageSizeOptions,
  systemLogRowSignature,
} from '@/views/logs/logsView'

const props = defineProps<{
  visibleLogs: SystemLogRow[]
  isFetching: boolean
  logsLoadError: string
  allVisibleLogsSelected: boolean
  someVisibleLogsSelected: boolean
  page: number
  pageSize: number
  layoutMode: ListLayoutMode
  totalCount: number
  isLogSelected: (id: string) => boolean
  isPreviewBroken: (url: string) => boolean
}>()

const emit = defineEmits<{
  (e: 'update:page', value: number): void
  (e: 'update:pageSize', value: number): void
  (e: 'update:layoutMode', value: ListLayoutMode): void
  (e: 'toggle-select-all-visible', checked: boolean): void
  (e: 'toggle-log-selection', id: string, checked: boolean): void
  (e: 'open-detail', item: SystemLogRow): void
  (e: 'request-delete-log', item: SystemLogRow): void
  (e: 'image-error', url: string): void
}>()

function rowSignature(item: SystemLogRow) {
  return systemLogRowSignature(item, {
    selected: props.isLogSelected(item.id),
    firstImageBroken: props.isPreviewBroken(item.imageUrls[0] || ''),
  })
}

function handleToggleLogSelection(id: string, checked: boolean) {
  emit('toggle-log-selection', id, checked)
}

// One of the two views is rendered at a time: keeping the hidden table's 20
// rows out of the DOM on a phone avoids doubling nodes and cell rendering.
const DESKTOP_VIEWPORT_QUERY = '(min-width: 1280px)'

function matchesDesktopViewport() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return true
  return window.matchMedia(DESKTOP_VIEWPORT_QUERY).matches
}

const desktopViewport = ref(matchesDesktopViewport())
let desktopViewportQuery: MediaQueryList | null = null

function handleDesktopViewportChange(event: MediaQueryListEvent) {
  desktopViewport.value = event.matches
}

onMounted(() => {
  if (typeof window.matchMedia !== 'function') return
  desktopViewportQuery = window.matchMedia(DESKTOP_VIEWPORT_QUERY)
  desktopViewport.value = desktopViewportQuery.matches
  desktopViewportQuery.addEventListener('change', handleDesktopViewportChange)
})

onBeforeUnmount(() => {
  desktopViewportQuery?.removeEventListener('change', handleDesktopViewportChange)
  desktopViewportQuery = null
})
</script>

<style scoped>
.logs-system-view {
  min-width: 0;
}

/*
 * Desktop (>=1280px) keeps the 9-column table. On phones and narrow tablets
 * the table's fixed layout squeezes every column into a few hundred pixels,
 * so the same rows are rendered as cards instead (matchesDesktopViewport()).
 */
.logs-system-desktop {
  min-width: 0;
}

.logs-system-mobile {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 10px;
}

.logs-mobile-bar {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 2px;
}

.logs-mobile-bar__select {
  flex: 0 0 auto;
  min-width: 32px;
  min-height: 32px;
  align-items: center;
}

.logs-mobile-bar__label {
  font-size: 12px;
  color: hsl(var(--foreground));
}

.logs-mobile-bar__count {
  min-width: 0;
  font-size: 11px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.logs-mobile-cards {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.logs-mobile-cards > li {
  min-width: 0;
}

.logs-mobile-pagination :deep(.ui-select-trigger) {
  min-height: 40px;
}
</style>
