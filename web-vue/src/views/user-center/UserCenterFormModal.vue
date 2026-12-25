<template>
  <ModalShell
    :open="open"
    :aria-label="title"
    :z-index="130"
    close-on-backdrop
    scrollable
    :close-on-escape="!busy"
    @close="requestClose"
  >
    <ModalHeader
      :title="title"
      :subtitle="subtitle"
      :close-disabled="busy"
      :bordered="false"
      compact
      @close="requestClose"
    />
    <ModalBody class="space-y-3">
      <slot />
    </ModalBody>
    <ModalFooter :bordered="false">
      <slot name="footer" />
      <Button size="sm" variant="outline" :disabled="busy" @click="requestClose">取消</Button>
      <Button size="sm" variant="primary" :disabled="busy || saveDisabled" @click="emit('save')">
        {{ busy ? busyText : confirmText }}
      </Button>
    </ModalFooter>
  </ModalShell>
</template>

<script setup lang="ts">
import { Button } from 'nanocat-ui'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'

const props = withDefaults(defineProps<{
  open: boolean
  title: string
  subtitle?: string
  busy?: boolean
  busyText?: string
  confirmText?: string
  saveDisabled?: boolean
}>(), {
  subtitle: '',
  busy: false,
  busyText: '保存中...',
  confirmText: '保存',
  saveDisabled: false,
})

const emit = defineEmits<{
  close: []
  save: []
}>()

function requestClose() {
  if (props.busy) return
  emit('close')
}
</script>
