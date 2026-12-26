import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { setUnauthorizedHandler } from './api'
import { initUserTheme } from './theme'
import { purgeLegacyCreativeStorage } from './creativeStorage'
import { useUserAuthStore } from './stores/auth'
import { usePortalStore } from './stores/portal'
import '../style.css'
import '../styles/signal.css'
import './user.css'

initUserTheme()
// Old creative keys were shared across accounts (see G05); never migrate them
// into a user namespace — clear them once on boot instead.
purgeLegacyCreativeStorage()

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)

setUnauthorizedHandler(() => {
  const auth = useUserAuthStore(pinia)
  const portal = usePortalStore(pinia)
  auth.clearSession()
  portal.clear()
  const current = router.currentRoute.value
  if (current.meta.public) return
  void router
    .replace({
      name: 'user-login',
      query: current.fullPath && current.fullPath !== '/overview' ? { redirect: current.fullPath } : undefined,
    })
    .catch(() => {})
})

app.use(router)
void useUserAuthStore(pinia).loadConfig()
app.mount('#app')
