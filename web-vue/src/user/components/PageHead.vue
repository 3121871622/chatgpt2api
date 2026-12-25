<script setup lang="ts">
defineProps<{
  eyebrow: string
  title: string
}>()
</script>

<template>
  <header class="up-pagehead">
    <div class="up-pagehead__copy">
      <p class="up-eyebrow">{{ eyebrow }}</p>
      <div class="up-pagehead__titlerow">
        <h1 class="up-pagehead__title">{{ title }}</h1>
        <slot name="meta" />
      </div>
      <div v-if="$slots.default" class="up-pagehead__desc"><slot /></div>
    </div>
    <div v-if="$slots.actions" class="up-pagehead__actions"><slot name="actions" /></div>
  </header>
</template>
