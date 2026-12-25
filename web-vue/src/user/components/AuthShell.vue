<script setup lang="ts">
import { useUserAuthStore } from '../stores/auth'
import UiIcon from './UiIcon.vue'

const auth = useUserAuthStore()
</script>

<template>
  <div class="up-auth">
    <aside class="up-auth__aside">
      <div class="up-auth__brand">
        <span class="up-brandmark"><UiIcon name="sparkles" :size="18" /></span>
        <div>
          <p class="up-auth__brandname">{{ auth.siteTitle }}</p>
          <p class="up-auth__brandsub">用户中心</p>
        </div>
      </div>
      <div class="up-auth__pitch">
        <p class="up-eyebrow up-eyebrow--side">USER CONSOLE</p>
        <h2 class="up-auth__headline">一个账户，<br />管理你的每一次模型调用。</h2>
        <p class="up-auth__desc">余额与充值、套餐、模型价格、API 密钥和调用账单，都在同一个安静的工作台里。</p>
        <ul class="up-auth__points">
          <li><UiIcon name="check" :size="14" /><span>按量计费，调用明细逐条可查</span></li>
          <li><UiIcon name="check" :size="14" /><span>密钥独立管理，完整密钥只展示一次</span></li>
          <li><UiIcon name="check" :size="14" /><span>套餐折扣与赠送余额自动计入账户</span></li>
        </ul>
      </div>
      <p class="up-auth__asidefoot">API · 钱包 · 套餐 · 密钥 · 账单</p>
    </aside>
    <main class="up-auth__main">
      <div class="up-auth__card">
        <RouterLink to="/login" class="up-auth__mobilebrand">
          <span class="up-brandmark up-brandmark--ink"><UiIcon name="sparkles" :size="18" /></span>
          <span>{{ auth.siteTitle }}</span>
        </RouterLink>
        <slot />
      </div>
      <p class="up-auth__foot">© {{ new Date().getFullYear() }} {{ auth.siteTitle }} · 用户中心</p>
    </main>
  </div>
</template>
