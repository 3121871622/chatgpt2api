<script setup lang="ts">
import { watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import ToastHost from './components/ToastHost.vue'
import { useUserAuthStore } from './stores/auth'

const route = useRoute()
const auth = useUserAuthStore()

watchEffect(() => {
  const title = typeof route.meta.title === 'string' ? route.meta.title : ''
  document.title = title ? `${title} · ${auth.siteTitle}` : `${auth.siteTitle} · 用户中心`
})
</script>

<template>
  <RouterView />
  <ToastHost />
</template>
