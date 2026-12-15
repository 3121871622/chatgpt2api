<template>
  <div
    v-if="totalCount > 0 || layoutMode"
    class="flex min-h-[3.25rem] flex-col gap-3 border-t border-border/60 pt-4 md:flex-row md:items-center md:justify-between"
  >
    <div v-if="totalCount > 0" class="min-w-0 text-xs text-muted-foreground">
      <slot
        name="summary"
        :visible-count="visibleCount"
        :total-count="totalCount"
        :unit="unit"
      >
        当前展示 {{ visibleCount }} / {{ totalCount }} {{ unit }}
      </slot>
    </div>
    <div class="flex w-full flex-wrap items-center gap-2 md:w-auto">
      <div class="flex shrink-0 items-center gap-2">
        <ListLayoutControl
          v-if="layoutMode"
          :model-value="layoutMode"
          @update:model-value="emit('update:layoutMode', $event)"
        />
        <div v-if="totalCount > 0" class="w-24 shrink-0">
          <GroupedSelectMenu
            :model-value="String(pageSize)"
            :groups="pageSizeMenuGroups"
            block
            :placement="placement"
            :aria-label="`${unit}每页数量`"
            @update:model-value="setPageSize"
          />
        </div>
      </div>
      <div v-if="totalCount > 0" class="flex shrink-0 flex-wrap items-center justify-end gap-2">
        <div class="flex shrink-0 items-center gap-2">
          <Button
            v-if="showEdgeButtons"
            size="sm"
            variant="outline"
            :disabled="disabled || safePage <= 1"
            aria-label="首页"
            @click="goToPage(1)"
          >
            首页
          </Button>
          <Button
            size="sm"
            variant="outline"
            :disabled="disabled || safePage <= 1"
            @click="goToPage(safePage - 1)"
          >
            上一页
          </Button>
          <span class="text-sm text-muted-foreground tabular-nums">{{ safePage }} / {{ pageCount }}</span>
          <Button
            size="sm"
            variant="outline"
            :disabled="disabled || safePage >= pageCount"
            @click="goToPage(safePage + 1)"
          >
            下一页
          </Button>
          <Button
            v-if="showEdgeButtons"
            size="sm"
            variant="outline"
            :disabled="disabled || safePage >= pageCount"
            aria-label="末页"
            @click="goToPage(pageCount)"
          >
            末页
          </Button>
        </div>
        <form
          v-if="showPageJump"
          class="flex shrink-0 items-center gap-1.5"
          @submit.prevent="submitPageJump"
        >
          <span class="text-xs text-muted-foreground">跳至</span>
          <input
            v-model="jumpPageText"
            class="h-8 w-14 rounded-md border border-border bg-background px-2 text-center text-sm tabular-nums text-foreground disabled:cursor-not-allowed disabled:opacity-60"
            type="text"
            inputmode="numeric"
            :disabled="disabled"
            aria-label="跳转页码"
            @blur="syncJumpInput"
          />
          <span class="text-xs text-muted-foreground">页</span>
          <Button
            type="submit"
            size="sm"
            variant="outline"
            :disabled="disabled || !jumpPageValid"
          >
            跳转
          </Button>
        </form>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from 'nanocat-ui'
import { GroupedSelectMenu } from 'nanocat-ui'
import ListLayoutControl from '@/components/ai/ListLayoutControl.vue'
import type { ListLayoutMode } from '@/composables/useListLayoutPreference'

type MenuPlacement = 'auto' | 'top' | 'bottom' | 'left' | 'right' | 'up' | 'down'

const props = withDefaults(defineProps<{
  page: number
  pageSize: number
  totalCount: number
  pageSizeOptions?: number[]
  unit?: string
  disabled?: boolean
  placement?: MenuPlacement
  layoutMode?: ListLayoutMode
  /** 增量能力：首/尾页按钮，默认关闭以保持其他页面原有行为。 */
  showEdgeButtons?: boolean
  /** 增量能力：页码输入跳转，默认关闭以保持其他页面原有行为。 */
  showPageJump?: boolean
}>(), {
  pageSizeOptions: () => [20, 50, 100],
  unit: '条',
  disabled: false,
  placement: 'auto',
  showEdgeButtons: false,
  showPageJump: false,
})

const emit = defineEmits<{
  (e: 'update:page', value: number): void
  (e: 'update:pageSize', value: number): void
  (e: 'update:layoutMode', value: ListLayoutMode): void
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.totalCount / Math.max(1, props.pageSize))))
const safePage = computed(() => Math.min(pageCount.value, Math.max(1, props.page)))
const startIndex = computed(() => (props.totalCount ? (safePage.value - 1) * props.pageSize + 1 : 0))
const endIndex = computed(() => Math.min(props.totalCount, safePage.value * props.pageSize))
const visibleCount = computed(() => (props.totalCount ? Math.max(0, endIndex.value - startIndex.value + 1) : 0))
const pageSizeMenuGroups = computed(() => [{
  options: props.pageSizeOptions.map((value) => ({
    label: `${value} / 页`,
    value: String(value),
  })),
}])
const jumpPageText = ref('')
const jumpPageNumber = computed(() => {
  const raw = jumpPageText.value.trim()
  if (!/^\d+$/.test(raw)) return Number.NaN
  return Number(raw)
})
const jumpPageValid = computed(() => (
  Number.isInteger(jumpPageNumber.value)
  && jumpPageNumber.value >= 1
  && jumpPageNumber.value <= pageCount.value
))

watch(safePage, (page) => {
  jumpPageText.value = String(page)
}, { immediate: true })

function goToPage(value: number) {
  const target = Math.min(pageCount.value, Math.max(1, Math.trunc(Number(value) || 1)))
  jumpPageText.value = String(target)
  if (target === safePage.value) return
  emit('update:page', target)
}

function submitPageJump() {
  if (!jumpPageValid.value) return
  goToPage(jumpPageNumber.value)
}

function syncJumpInput() {
  if (!jumpPageValid.value) jumpPageText.value = String(safePage.value)
}

function setPageSize(value: string | string[]) {
  const rawValue = Array.isArray(value) ? value[0] : value
  const next = Number(rawValue)
  if (!Number.isFinite(next) || next <= 0) return
  emit('update:pageSize', next)
}
</script>
