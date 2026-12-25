<template>
  <ModalShell
    :open="modal === 'create'"
    aria-label="创建用户密钥"
    :z-index="130"
    close-on-backdrop
    @close="$emit('close')"
  >
    <ModalHeader
      title="创建用户密钥"
      subtitle="名称只是备注；创建后会生成一条密钥，之后可在列表里查看和复制。"
      :close-disabled="busy === 'create'"
      :bordered="false"
      @close="$emit('close')"
    />
    <ModalBody class="space-y-3">
      <FormField label="名称">
        <Input v-model.trim="form.name" block placeholder="例如：运营画图账号" />
      </FormField>
      <div class="grid grid-cols-2 gap-3">
        <FormField label="每日图片上限（0=不限）">
          <Input v-model.number="form.image_daily_limit" type="number" min="0" block />
        </FormField>
        <FormField label="每月图片上限（0=不限）">
          <Input v-model.number="form.image_monthly_limit" type="number" min="0" block />
        </FormField>
      </div>
      <FormField label="到期时间（可选，本地时间）">
        <div class="flex flex-wrap items-center gap-2">
          <input
            ref="createExpiryInput"
            v-model="form.expires_at"
            type="datetime-local"
            step="60"
            class="ui-input-sm min-h-10 min-w-0 flex-1 basis-56"
            aria-label="到期时间（可选，本地时间）"
          />
          <Button
            size="sm"
            variant="outline"
            type="button"
            root-class="min-h-10"
            @click="openNativePicker(createExpiryInput)"
          >
            选择时间
          </Button>
          <Button
            v-if="form.expires_at"
            size="sm"
            variant="ghost"
            type="button"
            root-class="min-h-10"
            @click="form.expires_at = ''"
          >
            清除
          </Button>
        </div>
        <p class="mt-1.5 text-[11px] leading-4 text-muted-foreground">
          按当前设备时区选择，留空表示不过期；手机端会打开系统日期时间选择器。
        </p>
      </FormField>
    </ModalBody>
    <ModalFooter :bordered="false">
      <Button size="sm" variant="outline" :disabled="busy === 'create'" @click="$emit('close')">取消</Button>
      <Button size="sm" variant="primary" :disabled="busy === 'create'" @click="$emit('create')">
        {{ busy === 'create' ? '创建中...' : '创建' }}
      </Button>
    </ModalFooter>
  </ModalShell>

  <ModalShell
    :open="modal === 'edit'"
    aria-label="编辑用户密钥"
    :z-index="130"
    close-on-backdrop
    @close="$emit('close')"
  >
    <ModalHeader
      title="编辑用户密钥"
      subtitle="可以修改备注名称；填写新的专用密钥会让旧密钥失效。"
      :close-disabled="isEditBusy"
      :bordered="false"
      @close="$emit('close')"
    />
    <ModalBody class="space-y-3">
      <FormField label="名称">
        <Input v-model.trim="form.name" block placeholder="例如：运营画图账号" />
      </FormField>
      <FormField label="新的专用密钥（可选）">
        <Input v-model.trim="form.key" block root-class="font-mono" placeholder="留空则不修改当前密钥" />
      </FormField>
      <div class="grid grid-cols-2 gap-3">
        <FormField label="每日图片上限（0=不限）">
          <Input v-model.number="form.image_daily_limit" type="number" min="0" block />
        </FormField>
        <FormField label="每月图片上限（0=不限）">
          <Input v-model.number="form.image_monthly_limit" type="number" min="0" block />
        </FormField>
      </div>
      <FormField label="到期时间（可选，本地时间）">
        <div class="flex flex-wrap items-center gap-2">
          <input
            ref="editExpiryInput"
            v-model="form.expires_at"
            type="datetime-local"
            step="60"
            class="ui-input-sm min-h-10 min-w-0 flex-1 basis-56"
            aria-label="到期时间（可选，本地时间）"
          />
          <Button
            size="sm"
            variant="outline"
            type="button"
            root-class="min-h-10"
            @click="openNativePicker(editExpiryInput)"
          >
            选择时间
          </Button>
          <Button
            v-if="form.expires_at"
            size="sm"
            variant="ghost"
            type="button"
            root-class="min-h-10"
            @click="form.expires_at = ''"
          >
            清除
          </Button>
        </div>
        <p class="mt-1.5 text-[11px] leading-4 text-muted-foreground">
          按当前设备时区选择，留空表示不过期；手机端会打开系统日期时间选择器。
        </p>
      </FormField>
    </ModalBody>
    <ModalFooter :bordered="false">
      <Button size="sm" variant="outline" :disabled="isEditBusy" @click="$emit('close')">取消</Button>
      <Button size="sm" variant="primary" :disabled="isEditBusy" @click="$emit('update')">
        {{ isEditBusy ? '保存中...' : '保存' }}
      </Button>
    </ModalFooter>
  </ModalShell>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, FormField, Input } from 'nanocat-ui'
import type { UserKey } from '@/api/userKeys'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import type { UserKeyForm } from '@/views/settings/settingsUserKeysRuntime'

const props = defineProps<{
  modal: 'create' | 'edit' | ''
  form: UserKeyForm
  editingUserKey: UserKey | null
  busy: string
}>()

defineEmits<{
  close: []
  create: []
  update: []
}>()

const isEditBusy = computed(() => Boolean(props.editingUserKey && props.busy === props.editingUserKey.id))
const createExpiryInput = ref<HTMLInputElement | null>(null)
const editExpiryInput = ref<HTMLInputElement | null>(null)

function openNativePicker(input: HTMLInputElement | null) {
  if (!input) return
  const picker = input as HTMLInputElement & { showPicker?: () => void }
  try {
    if (typeof picker.showPicker === 'function') {
      picker.showPicker()
      return
    }
  } catch {
    // Some embedded browsers reject showPicker; focusing the native field is
    // the closest fallback and still opens their own picker on tap.
  }
  input.focus()
}
</script>
