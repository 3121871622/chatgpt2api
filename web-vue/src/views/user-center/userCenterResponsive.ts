import { onBeforeUnmount, onMounted, ref } from 'vue'

/**
 * Detect whether the user-center content column is wide enough for its table.
 *
 * The admin shell changes its sidebar/padding at different viewport sizes, so
 * viewport media queries do not tell us how much room the table really has.
 * Measure the panel root instead and fall back to the compact card layout when
 * the table would otherwise need horizontal scrolling.
 */
export function useUserCenterWideLayout(threshold: number) {
  const layoutRoot = ref<HTMLElement | null>(null)
  const wideLayout = ref(true)
  let observer: ResizeObserver | null = null

  function measure(): void {
    const width = layoutRoot.value?.clientWidth || 0
    if (width > 0) wideLayout.value = width >= threshold
  }

  onMounted(() => {
    measure()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(measure)
      if (layoutRoot.value) observer.observe(layoutRoot.value)
    } else {
      window.addEventListener('resize', measure)
    }
  })

  onBeforeUnmount(() => {
    observer?.disconnect()
    observer = null
    window.removeEventListener('resize', measure)
  })

  return { layoutRoot, wideLayout }
}
