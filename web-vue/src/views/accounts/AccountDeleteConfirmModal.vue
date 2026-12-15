<template>
  <ModalShell
    :open="open"
    aria-label="确认批量删除账号"
    :z-index="150"
    @close="emit('cancel')"
  >
    <ModalHeader
      :title="request?.title || '确认批量删除账号'"
      subtitle="删除后不可恢复，请核对范围与筛选条件"
      compact
      @close="emit('cancel')"
    />

    <ModalBody density="compact" class="space-y-3">
      <SurfaceBox tone="danger" density="compact" class="space-y-1">
        <p class="text-sm font-medium">即将永久删除 {{ request?.targetCount || 0 }} 个账号</p>
        <p class="text-xs leading-5">此操作不可恢复。系统会按下方范围执行删除，请确认无误后再继续。</p>
      </SurfaceBox>

      <div class="rounded-xl border border-border bg-muted/20 px-3 py-2.5 text-xs">
        <dl class="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-[6rem_minmax(0,1fr)]">
          <dt class="text-muted-foreground">删除范围</dt>
          <dd class="font-medium text-foreground">{{ request?.scopeLabel || '-' }}</dd>
          <dt class="text-muted-foreground">账号数量</dt>
          <dd class="font-medium tabular-nums text-foreground">{{ request?.countText || '-' }}</dd>
          <dt class="text-muted-foreground">当前筛选</dt>
          <dd class="break-words text-foreground">{{ request?.filterSummary || '-' }}</dd>
          <dt class="text-muted-foreground">候选范围</dt>
          <dd class="break-words text-foreground">{{ request?.matchingText || '-' }}</dd>
          <dt class="text-muted-foreground">当前分页</dt>
          <dd class="text-foreground">{{ request?.pageText || '-' }}</dd>
          <template v-if="request?.sampleLabels?.length">
            <dt class="text-muted-foreground">示例账号</dt>
            <dd class="break-words text-foreground">{{ request.sampleLabels.join('、') }}</dd>
          </template>
        </dl>
      </div>

      <div
        v-if="request?.strongConfirm"
        class="space-y-2 rounded-xl border border-rose-300/70 bg-rose-50/70 px-3 py-3 text-xs dark:border-rose-700/60 dark:bg-rose-950/20"
      >
        <p class="font-medium text-rose-700 dark:text-rose-300">
          该范围包含 {{ request?.targetCount || 0 }} 个账号（≥ 100 个或全选筛选/全部账号），需要输入确认词后才能删除。
        </p>
        <label class="block space-y-1">
          <span class="ui-field-label">请输入“删除”以确认</span>
          <Input
            :model-value="typedText"
            block
            placeholder="删除"
            autocomplete="off"
            @update:model-value="typedText = $event"
          />
        </label>
        <p class="text-muted-foreground">输入不匹配时删除按钮保持禁用，按取消或关闭弹窗不会删除任何账号。</p>
      </div>
    </ModalBody>

    <ModalFooter :bordered="false">
      <Button size="xs" variant="outline" @click="emit('cancel')">
        取消
      </Button>
      <Button
        size="xs"
        variant="danger"
        :disabled="!canConfirm"
        @click="emit('confirm')"
      >
        {{ request?.confirmText || '确认删除' }}
      </Button>
    </ModalFooter>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button, Input } from 'nanocat-ui'

import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import SurfaceBox from '@/components/ai/SurfaceBox.vue'
import type { AccountDeleteConfirmRequest } from './accountDeleteConfirmRuntime'

const props = defineProps<{
  open: boolean
  request: AccountDeleteConfirmRequest | null
}>()

const emit = defineEmits<{
  (e: 'confirm'): void
  (e: 'cancel'): void
}>()

const typedText = ref('')
const canConfirm = computed(() => (
  Boolean(props.request)
  && (!props.request?.strongConfirm || typedText.value.trim() === '删除')
))

watch(
  () => [props.open, props.request] as const,
  () => {
    typedText.value = ''
  },
)
</script>
