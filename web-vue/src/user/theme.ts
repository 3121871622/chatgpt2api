import { ref } from 'vue'

const STORAGE_KEY = 'qm.user.theme'

export const isDarkTheme = ref(false)

function applyTheme(dark: boolean): void {
  isDarkTheme.value = dark
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.dataset.theme = dark ? 'dark' : 'light'
  root.style.colorScheme = dark ? 'dark' : 'light'
}

export function initUserTheme(): void {
  let stored: string | null = null
  try {
    stored = window.localStorage.getItem(STORAGE_KEY)
  } catch {
    stored = null
  }
  const systemDark = typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches
  applyTheme(stored === 'dark' || (stored !== 'light' && systemDark))
}

export function setUserTheme(dark: boolean): void {
  applyTheme(dark)
  try {
    window.localStorage.setItem(STORAGE_KEY, dark ? 'dark' : 'light')
  } catch {
    /* localStorage may be unavailable in private mode */
  }
}

export function toggleUserTheme(): void {
  setUserTheme(!isDarkTheme.value)
}
