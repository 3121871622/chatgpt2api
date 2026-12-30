import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'
import UserShell from './components/UserShell.vue'
import { useUserAuthStore } from './stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'user-login',
    component: () => import('./views/LoginView.vue'),
    meta: { public: true, guestOnly: true, title: '登录' },
  },
  {
    path: '/register',
    name: 'user-register',
    component: () => import('./views/RegisterView.vue'),
    meta: { public: true, guestOnly: true, title: '注册' },
  },
  {
    path: '/forgot',
    name: 'user-forgot',
    component: () => import('./views/ForgotView.vue'),
    meta: { public: true, title: '找回密码' },
  },
  {
    path: '/',
    component: UserShell,
    children: [
      { path: '', redirect: { name: 'overview' } },
      {
        path: 'overview',
        name: 'overview',
        component: () => import('./views/OverviewView.vue'),
        meta: { title: '概览' },
      },
      {
        path: 'wallet',
        name: 'wallet',
        component: () => import('./views/WalletView.vue'),
        meta: { title: '钱包充值' },
      },
      {
        path: 'monitor',
        name: 'monitor',
        component: () => import('./views/MonitorView.vue'),
        meta: { title: '监控' },
      },
      {
        path: 'plans',
        name: 'plans',
        component: () => import('./views/PlansView.vue'),
        meta: { title: '套餐订阅' },
      },
      {
        path: 'pricing',
        name: 'pricing',
        component: () => import('./views/PricingView.vue'),
        meta: { title: '模型广场' },
      },
      {
        path: 'workshop',
        name: 'workshop',
        component: () => import('./views/WorkshopView.vue'),
        meta: { title: '创意工坊' },
      },
      {
        path: 'workshop/create',
        name: 'workshop-create',
        component: () => import('./views/WorkshopCreateView.vue'),
        meta: { title: '开始创作' },
      },
      {
        path: 'canvas',
        name: 'canvas-library',
        component: () => import('./views/CanvasLibraryView.vue'),
        meta: { title: '无限画布 · 画布库', fullBleed: true },
      },
      {
        path: 'canvas/:id',
        name: 'canvas-project',
        component: () => import('./views/CanvasWorkbenchView.vue'),
        meta: { title: '无限画布', fullBleed: true },
      },
      {
        path: 'workshop/studio',
        name: 'canvas-legacy',
        component: () => import('./views/WorkshopStudioView.vue'),
        meta: { title: '无限画布 · 旧版画布' },
      },
      {
        path: 'assets',
        name: 'assets',
        component: () => import('./views/UserAssetsView.vue'),
        meta: { title: '我的资产' },
      },
      {
        path: 'tasks',
        name: 'tasks',
        component: () => import('./views/TasksView.vue'),
        meta: { title: '任务历史' },
      },
      {
        path: 'genbox',
        name: 'genbox',
        component: () => import('./views/GenBoxView.vue'),
        meta: { title: '图像工坊' },
      },
      {
        path: 'genbox/edit',
        name: 'genbox-edit',
        component: () => import('./views/GenBoxEditView.vue'),
        meta: { title: '图像工坊 · 精准改图' },
      },
      {
        path: 'genbox/library',
        name: 'genbox-library',
        component: () => import('./views/GenBoxLibraryView.vue'),
        meta: { title: '图像工坊 · 媒体库' },
      },
      {
        path: 'genbox/expand',
        name: 'genbox-expand',
        component: () => import('./views/GenBoxExpandView.vue'),
        meta: { title: '图像工坊 · 扩图' },
      },
      {
        path: 'genbox/cutout',
        name: 'genbox-cutout',
        component: () => import('./views/GenBoxCutoutView.vue'),
        meta: { title: '图像工坊 · 抠图' },
      },
      {
        path: 'klong',
        name: 'klong',
        component: () => import('./views/KlongView.vue'),
        meta: { title: '对话画师 · 智能体工作台' },
      },
      {
        path: 'klong/studio',
        name: 'klong-studio',
        component: () => import('./views/KlongStudioView.vue'),
        meta: { title: '对话画师 · 图片创作台' },
      },
      {
        path: 'klong/video',
        name: 'klong-video',
        component: () => import('./views/KlongVideoView.vue'),
        meta: { title: '对话画师 · 视频（只读占位）' },
      },
      {
        path: 'klong/prompts',
        name: 'klong-prompts',
        component: () => import('./views/KlongPromptsView.vue'),
        meta: { title: '对话画师 · 提示词画廊' },
      },
      {
        path: 'keys',
        name: 'keys',
        component: () => import('./views/KeysView.vue'),
        meta: { title: 'API 密钥' },
      },
      {
        path: 'usage',
        name: 'usage',
        component: () => import('./views/UsageView.vue'),
        meta: { title: '调用与账单' },
      },
      {
        path: 'invite',
        name: 'invite',
        component: () => import('./views/InviteView.vue'),
        meta: { title: '邀请新人' },
      },
      {
        path: 'audit',
        name: 'audit',
        component: () => import('./views/AuditLogView.vue'),
        meta: { title: '审计日志' },
      },
      {
        path: 'profile',
        name: 'profile',
        component: () => import('./views/ProfileView.vue'),
        meta: { title: '个人资料' },
      },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: { name: 'overview' } },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

const USER_ROUTE_NAMES = new Set(['overview', 'monitor', 'wallet', 'plans', 'pricing', 'workshop', 'workshop-create', 'genbox', 'genbox-edit', 'genbox-library', 'genbox-expand', 'genbox-cutout', 'klong', 'klong-studio', 'klong-video', 'klong-prompts', 'canvas-library', 'canvas-project', 'canvas-legacy', 'assets', 'tasks', 'keys', 'usage', 'invite', 'audit', 'profile'])

/**
 * Only same-app protected routes may be used as a post-login target.
 * Rejects protocol-relative URLs, backslashes and auth pages.
 */
export function safeUserRedirect(raw: unknown): string {
  if (typeof raw !== 'string' || !raw.startsWith('/') || raw.startsWith('//') || raw.includes('\\')) {
    return '/overview'
  }
  try {
    const resolved = router.resolve(raw)
    if (typeof resolved.name === 'string' && USER_ROUTE_NAMES.has(resolved.name)) {
      return resolved.fullPath
    }
  } catch {
    /* malformed target: fall through to the default page */
  }
  return '/overview'
}

router.beforeEach(async (to) => {
  const auth = useUserAuthStore()
  if (to.meta.public) {
    void auth.loadConfig()
    if (auth.isLoggedIn && to.meta.guestOnly) return { name: 'overview' }
    return true
  }
  let authenticated = auth.isLoggedIn
  if (!authenticated) {
    try {
      authenticated = await auth.check()
    } catch {
      // Network / 5xx: keep the route mounted and let the page show its own
      // error and retry state instead of bouncing the user into a login loop.
      return true
    }
  }
  if (!authenticated) {
    return {
      name: 'user-login',
      query: to.fullPath && to.fullPath !== '/overview' ? { redirect: to.fullPath } : undefined,
    }
  }
  return true
})

export default router
