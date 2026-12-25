<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import UiIcon from './UiIcon.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    eyebrow?: string
    width?: string
    closable?: boolean
  }>(),
  { closable: true, width: '480px' },
)

const emit = defineEmits<{ (event: 'close'): void }>()

const panel = ref<HTMLElement | null>(null)
let previousFocus: HTMLElement | null = null

function close(): void {
  if (props.closable) emit('close')
}

function onKeydown(event: KeyboardEvent): void {
  if (!props.open) return
  if (event.key === 'Escape') {
    if (props.closable) {
      event.preventDefault()
      emit('close')
    }
    return
  }
  if (event.key !== 'Tab' || !panel.value) return
  const nodes = panel.value.querySelectorAll<HTMLElement>(
    'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )
  if (!nodes.length) return
  const first = nodes[0]
  const last = nodes[nodes.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

function detach(): void {
  document.removeEventListener('keydown', onKeydown)
  document.body.classList.remove('up-modal-open')
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
      document.addEventListener('keydown', onKeydown)
      document.body.classList.add('up-modal-open')
      await nextTick()
      const target = panel.value?.querySelector<HTMLElement>(
        '[data-autofocus], input:not([disabled]), textarea:not([disabled]), button:not([disabled])',
      )
      target?.focus()
    } else {
      detach()
      if (previousFocus && document.contains(previousFocus)) previousFocus.focus()
      previousFocus = null
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  detach()
})
</script>

<template>
  <Teleport to="body">
    <Transition name="up-modal">
      <div v-if="open" class="up-modal" role="presentation" @click.self="close">
        <div
          ref="panel"
          class="up-modal__panel"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          :style="{ width: `min(${width}, calc(100vw - 24px))` }"
        >
          <header class="up-modal__head">
            <div class="up-modal__heading">
              <p v-if="eyebrow" class="up-eyebrow">{{ eyebrow }}</p>
              <h2 class="up-modal__title">{{ title }}</h2>
            </div>
            <button v-if="closable" type="button" class="up-iconbtn" aria-label="关闭对话框" @click="emit('close')">
              <UiIcon name="x" :size="18" />
            </button>
          </header>
          <div class="up-modal__body"><slot /></div>
          <footer v-if="$slots.footer" class="up-modal__foot"><slot name="footer" /></footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
