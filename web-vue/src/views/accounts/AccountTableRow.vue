<template>
  <tr
    v-memo="[signature, selected, syncing, refreshingAccessToken, busy, statusDetail, statusDetailCardClass]"
    class="account-row border-b border-border transition-colors"
    :class="accountSurfaceClass(item, selected, 'row')"
    :aria-selected="selected || undefined"
  >
    <td class="py-3 pr-4 align-middle">
      <Checkbox
        :model-value="selected"
        :aria-label="`选择账号 ${accountPrimaryText(item)}`"
        @update:model-value="emit('toggle-select', item.id, $event)"
      />
    </td>
    <td class="py-3 pr-5 align-middle">
      <AccountCredentialStatus
        :item="item"
        @copy-credential="emit('copy-credential', item, $event)"
      />
    </td>
    <td class="py-3 pr-5 align-middle">
      <div class="space-y-1 text-xs">
        <p class="font-medium text-foreground">{{ accountSourceText(item) }}</p>
      </div>
    </td>
    <td class="py-3 pr-5 align-middle">
      <StatusDetailPill
        :label="statusText(item)"
        :tone="statusTone(item)"
        title="状态详情"
        detail-label="状态说明"
        raw-error-label="原始报错"
        :card-class="statusDetailCardClass"
        :detail="statusDetail"
        :raw-error="statusRawError(item)"
      />
    </td>
    <td class="py-3 pr-5 align-middle">
      <p class="max-w-[16rem] truncate text-sm font-medium text-foreground">{{ accountPrimaryText(item) }}</p>
      <p class="mt-1 max-w-[16rem] truncate font-mono text-xs text-muted-foreground">{{ accountSecondaryText(item) }}</p>
    </td>
    <td class="hidden py-3 pr-5 align-middle text-xs text-muted-foreground md:table-cell">
      {{ accountCreatedText(item) }}
    </td>
    <td class="hidden py-3 pr-5 align-middle md:table-cell">
      <QuotaBadge :account="item" />
    </td>
    <td class="hidden py-3 pr-5 align-middle text-xs text-muted-foreground md:table-cell">
      {{ accountRestoreText(item) }}
    </td>
    <td class="hidden py-3 pr-5 align-middle md:table-cell">
      <div class="font-mono text-sm tabular-nums">
        <span class="text-emerald-600">{{ item.success_count || 0 }}</span>
        <span class="mx-1 text-muted-foreground/60">/</span>
        <span class="text-rose-600">{{ item.failure_count || 0 }}</span>
      </div>
    </td>
    <td class="py-3 pr-3 text-right align-middle">
      <AccountActionButtons
        :item="item"
        :syncing="syncing"
        :refreshing-access-token="refreshingAccessToken"
        :busy="busy"
        align="end"
        @edit="emit('edit', item)"
        @test="emit('test', item)"
        @toggle-enabled="emit('toggle-enabled', item)"
        @sync-account="emit('sync-account', item)"
        @refresh-access-token="emit('refresh-access-token', item)"
        @remove="emit('remove', item)"
      />
    </td>
  </tr>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Checkbox, StatusDetailPill } from 'nanocat-ui'

import AccountActionButtons from '@/components/ai/AccountActionButtons.vue'
import QuotaBadge from '@/components/ai/QuotaBadge.vue'
import type { Account } from '@/api/accounts'
import AccountCredentialStatus from './AccountCredentialStatus.vue'
import type { AccountSelectionHandle } from './accountSelectionRuntime'
import {
  accountCreatedText,
  accountPrimaryText,
  accountRestoreText,
  accountRowSignature,
  accountSecondaryText,
  accountSourceText,
  accountSurfaceClass,
  statusRawError,
  statusText,
  statusTone,
} from './viewUtils'

const props = withDefaults(defineProps<{
  item: Account
  selection: AccountSelectionHandle
  statusDetail: string
  syncing?: boolean
  refreshingAccessToken?: boolean
  busy?: boolean
  statusDetailCardClass?: string
}>(), {
  syncing: false,
  refreshingAccessToken: false,
  busy: false,
  statusDetailCardClass: '',
})

const emit = defineEmits<{
  (e: 'toggle-select', id: string, checked: unknown): void
  (e: 'copy-credential', item: Account, kind: 'access' | 'refresh'): void
  (e: 'edit', item: Account): void
  (e: 'test', item: Account): void
  (e: 'toggle-enabled', item: Account): void
  (e: 'sync-account', item: Account): void
  (e: 'refresh-access-token', item: Account): void
  (e: 'remove', item: Account): void
}>()

// 选中状态由行组件自己按 id 从选择集读取，父组件渲染期不再逐行求值。
const selected = computed(() => props.selection.has(props.item.id))
const signature = computed(() => accountRowSignature(props.item))
</script>
