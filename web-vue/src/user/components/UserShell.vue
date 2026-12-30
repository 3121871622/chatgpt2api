<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUserAuthStore } from '../stores/auth'
import { usePortalStore } from '../stores/portal'
import { formatMoney, initials } from '../format'
import { cancelWorkshopTaskPolls } from '../api'
import { disposeGenBoxLibraryCloudSync, ensureGenBoxLibraryCloudSync } from '../genboxLibrary'
import { toastSuccess } from '../toast'
import { isDarkTheme, toggleUserTheme } from '../theme'
import UiIcon from './UiIcon.vue'

interface NavItem {
  to: string
  label: string
  icon: string
}

const primaryNavItems: NavItem[] = [
  { to: '/overview', label: '概览', icon: 'dashboard' },
  { to: '/pricing', label: '模型广场', icon: 'tag' },
  { to: '/workshop', label: '创意工坊', icon: 'sparkles' },
  { to: '/genbox', label: '图像工坊', icon: 'image' },
  { to: '/klong', label: '对话画师', icon: 'sparkles' },
  { to: '/canvas', label: '无限画布', icon: 'dashboard' },
  { to: '/assets', label: '我的资产', icon: 'inbox' },
]
const secondaryNavGroups: { title: string; items: NavItem[] }[] = [
  {
    title: '记录与系统',
    items: [
      { to: '/tasks', label: '任务历史', icon: 'clock' },
      { to: '/usage', label: '调用日志', icon: 'chart' },
      { to: '/monitor', label: '监控', icon: 'chart' },
      { to: '/audit', label: '审计日志', icon: 'shield' },
    ],
  },
  {
    title: '账户与设置',
    items: [
      { to: '/keys', label: 'API 密钥', icon: 'key' },
      { to: '/wallet', label: '钱包', icon: 'wallet' },
      { to: '/plans', label: '套餐', icon: 'package' },
      { to: '/invite', label: '邀请新人', icon: 'gift' },
      { to: '/profile', label: '个人资料', icon: 'user' },
    ],
  },
]
const secondaryNavItems = secondaryNavGroups.flatMap((group) => group.items)

const route = useRoute()
const router = useRouter()
const auth = useUserAuthStore()
const portal = usePortalStore()

const navOpen = ref(false)
const menuOpen = ref(false)
const navMoreOpen = ref(false)
const mobileMoreOpen = ref(false)
const loggingOut = ref(false)
const menuRoot = ref<HTMLElement | null>(null)
const navMoreRoot = ref<HTMLElement | null>(null)

const balanceText = computed(() => formatMoney(portal.balanceCents))
const avatarText = computed(() => initials(auth.user))
const fullBleed = computed(() => route.meta.fullBleed === true)
const moreNavActive = computed(() => secondaryNavItems.some((item) => isActive(item.to)))

function isActive(to: string): boolean {
  return route.path === to || route.path.startsWith(to + '/')
}

async function handleLogout(): Promise<void> {
  if (loggingOut.value) return
  loggingOut.value = true
  menuOpen.value = false
  navOpen.value = false
  await auth.logout()
  portal.clear()
  loggingOut.value = false
  toastSuccess('已退出登录')
  await router.replace({ name: 'user-login' }).catch(() => {})
}

function onDocPointerDown(event: PointerEvent): void {
  const target = event.target as Node | null
  if (menuRoot.value && target && !menuRoot.value.contains(target)) menuOpen.value = false
  if (navMoreRoot.value && target && !navMoreRoot.value.contains(target)) navMoreOpen.value = false
}

function onDocKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    menuOpen.value = false
    navMoreOpen.value = false
    mobileMoreOpen.value = false
    navOpen.value = false
  }
}

function onPageHide(): void {
  cancelWorkshopTaskPolls()
}

watch(
  () => route.fullPath,
  () => {
    menuOpen.value = false
    navMoreOpen.value = false
    mobileMoreOpen.value = false
    navOpen.value = false
  },
)

watch(navOpen, (open) => {
  document.body.classList.toggle('up-drawer-open', open)
  if (open) mobileMoreOpen.value = moreNavActive.value
})

onMounted(() => {
  void portal.refresh()
  ensureGenBoxLibraryCloudSync()
  window.addEventListener('pagehide', onPageHide)
  document.addEventListener('pointerdown', onDocPointerDown)
  document.addEventListener('keydown', onDocKeydown)
})

onBeforeUnmount(() => {
  disposeGenBoxLibraryCloudSync()
  window.removeEventListener('pagehide', onPageHide)
  document.removeEventListener('pointerdown', onDocPointerDown)
  document.removeEventListener('keydown', onDocKeydown)
  document.body.classList.remove('up-drawer-open')
})
</script>

<template>
  <div class="up-shell up-shell--top" :class="{ 'up-shell--fullbleed': fullBleed }">
    <a class="up-skiplink" href="#up-main">跳到主要内容</a>

    <header class="up-topnav">
      <div class="up-topnav__inner">
        <RouterLink to="/overview" class="up-topbrand" aria-label="返回用户中心概览">
          <span class="up-topbrand__mark"><UiIcon name="sparkles" :size="17" /></span>
          <span class="up-topbrand__text">
            <strong>{{ auth.siteTitle }}</strong>
            <small>用户中心</small>
          </span>
        </RouterLink>

        <nav class="up-topnav__nav" aria-label="用户中心主导航">
          <RouterLink
            v-for="item in primaryNavItems"
            :key="item.to"
            :to="item.to"
            class="up-toplink"
            :class="{ 'is-active': isActive(item.to) }"
            :aria-current="route.path === item.to ? 'page' : undefined"
          >
            {{ item.label }}
          </RouterLink>
          <div ref="navMoreRoot" class="up-navmore">
            <button
              type="button"
              class="up-toplink up-toplink--more"
              :class="{ 'is-active': moreNavActive }"
              aria-haspopup="menu"
              :aria-expanded="navMoreOpen"
              @click="navMoreOpen = !navMoreOpen"
            >
              更多<span aria-hidden="true">▾</span>
            </button>
            <Transition name="up-pop">
              <div v-if="navMoreOpen" class="up-navmore__menu" role="menu" aria-label="更多栏目">
                <div v-for="group in secondaryNavGroups" :key="group.title" class="up-navmore__group">
                  <p class="up-navmore__title">{{ group.title }}</p>
                  <RouterLink
                    v-for="item in group.items"
                    :key="item.to"
                    :to="item.to"
                    class="up-navmore__item"
                    :class="{ 'is-active': isActive(item.to) }"
                    role="menuitem"
                    @click="navMoreOpen = false"
                  >
                    <UiIcon :name="item.icon" :size="15" />{{ item.label }}
                  </RouterLink>
                </div>
              </div>
            </Transition>
          </div>
        </nav>

        <div class="up-topnav__actions">
          <RouterLink to="/wallet" class="up-balancechip up-topnav__balance" :aria-label="`钱包余额 ${balanceText}，前往钱包充值`">
            <UiIcon name="wallet" :size="14" />
            <span class="up-balancechip__label">余额</span>
            <span class="up-balancechip__value">{{ portal.loading && !portal.summary ? '•••' : balanceText }}</span>
          </RouterLink>
          <button
            type="button"
            class="up-iconbtn"
            :aria-label="isDarkTheme ? '切换到亮色模式' : '切换到暗色模式'"
            :title="isDarkTheme ? '切换到亮色模式' : '切换到暗色模式'"
            @click="toggleUserTheme"
          >
            <UiIcon :name="isDarkTheme ? 'sun' : 'moon'" :size="17" />
          </button>
          <div ref="menuRoot" class="up-usermenu">
            <button
              type="button"
              class="up-avatar"
              aria-haspopup="menu"
              :aria-expanded="menuOpen"
              :aria-label="`账号菜单：${auth.userLabel}`"
              @click="menuOpen = !menuOpen"
            >
              {{ avatarText }}
            </button>
            <Transition name="up-pop">
              <div v-if="menuOpen" class="up-menu" role="menu">
                <div class="up-menu__head">
                  <p class="up-menu__name">{{ auth.userLabel }}</p>
                  <p class="up-menu__mail">{{ auth.user?.email }}</p>
                </div>
                <RouterLink to="/profile" class="up-menu__item" role="menuitem" @click="menuOpen = false">
                  <UiIcon name="user" :size="15" />个人资料
                </RouterLink>
                <RouterLink to="/wallet" class="up-menu__item" role="menuitem" @click="menuOpen = false">
                  <UiIcon name="wallet" :size="15" />钱包与充值
                </RouterLink>
                <RouterLink to="/invite" class="up-menu__item" role="menuitem" @click="menuOpen = false">
                  <UiIcon name="gift" :size="15" />邀请新人
                </RouterLink>
                <div class="up-menu__sep"></div>
                <button
                  type="button"
                  class="up-menu__item up-menu__item--danger"
                  role="menuitem"
                  :disabled="loggingOut"
                  @click="handleLogout"
                >
                  <UiIcon name="logout" :size="15" />{{ loggingOut ? '正在退出…' : '退出登录' }}
                </button>
              </div>
            </Transition>
          </div>
          <button
            type="button"
            class="up-iconbtn up-topnav__menubtn"
            aria-label="打开导航"
            aria-controls="up-mobile-nav"
            :aria-expanded="navOpen"
            @click="navOpen = true"
          >
            <UiIcon name="menu" :size="19" />
          </button>
        </div>
      </div>
    </header>

    <div v-if="navOpen" class="up-mobilebackdrop" aria-hidden="true" @click="navOpen = false"></div>
    <aside v-if="navOpen" id="up-mobile-nav" class="up-mobilenav" aria-label="用户中心导航">
      <div class="up-mobilenav__head">
        <span class="up-topbrand__mark"><UiIcon name="sparkles" :size="17" /></span>
        <div class="up-topbrand__text">
          <strong>{{ auth.siteTitle }}</strong>
          <small>用户中心</small>
        </div>
        <button type="button" class="up-iconbtn up-mobilenav__close" aria-label="关闭导航" @click="navOpen = false">
          <UiIcon name="x" :size="18" />
        </button>
      </div>
      <nav class="up-mobilenav__links" aria-label="用户中心主导航">
        <RouterLink
          v-for="item in primaryNavItems"
          :key="item.to"
          :to="item.to"
          class="up-mobilenav__link"
          :class="{ 'is-active': isActive(item.to) }"
          :aria-current="route.path === item.to ? 'page' : undefined"
          @click="navOpen = false"
        >
          <UiIcon :name="item.icon" :size="17" />
          <span>{{ item.label }}</span>
        </RouterLink>
        <button
          type="button"
          class="up-mobilenav__groupbtn"
          :class="{ 'is-active': moreNavActive }"
          aria-controls="up-mobile-more"
          :aria-expanded="mobileMoreOpen"
          @click="mobileMoreOpen = !mobileMoreOpen"
        >
          <span>更多 · 记录与设置</span><span aria-hidden="true">{{ mobileMoreOpen ? '▴' : '▾' }}</span>
        </button>
        <div v-if="mobileMoreOpen" id="up-mobile-more" class="up-mobilenav__sub">
          <div v-for="group in secondaryNavGroups" :key="group.title" class="up-mobilenav__subgroup">
            <p class="up-mobilenav__subtitle">{{ group.title }}</p>
            <RouterLink
              v-for="item in group.items"
              :key="item.to"
              :to="item.to"
              class="up-mobilenav__link"
              :class="{ 'is-active': isActive(item.to) }"
              :aria-current="route.path === item.to ? 'page' : undefined"
              @click="navOpen = false"
            >
              <UiIcon :name="item.icon" :size="17" />
              <span>{{ item.label }}</span>
            </RouterLink>
          </div>
        </div>
      </nav>
      <div class="up-mobilenav__foot">
        <p class="up-mobilenav__user">{{ auth.userLabel }}</p>
        <p class="up-mobilenav__mail">{{ auth.user?.email }}</p>
        <button type="button" class="up-btn up-btn--block" :disabled="loggingOut" @click="handleLogout">
          <UiIcon name="logout" :size="15" />{{ loggingOut ? '正在退出…' : '退出登录' }}
        </button>
      </div>
    </aside>

    <div class="up-shell__main">
      <main id="up-main" class="up-main" tabindex="-1">
        <RouterView />
      </main>
      <footer v-if="!fullBleed" class="up-footer">
        <span>© {{ new Date().getFullYear() }} {{ auth.siteTitle }}</span>
        <span>用户中心</span>
      </footer>
    </div>
  </div>
</template>
