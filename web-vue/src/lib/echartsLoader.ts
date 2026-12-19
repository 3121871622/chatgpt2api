// The vendored ECharts bundle is ~1MB (≈340KB gzipped). It used to be a
// blocking <script> in index.html, so every console route paid for it even
// though only the Dashboard renders charts. Load it on demand instead: the
// Dashboard starts this promise as soon as its chunk is evaluated, in parallel
// with the overview request, so the chart code never delays first paint of
// other routes.
//
// The bundle lives in public/vendor/echarts/echarts.min.js and exposes
// `window.echarts`; no npm package import is involved, which keeps the Vite
// build output identical apart from the removed index.html tag.

export interface ChartInstance {
  setOption: (
    option: unknown,
    opts?: boolean | { notMerge?: boolean; lazyUpdate?: boolean; replaceMerge?: string[] }
  ) => void
  resize: () => void
  dispose: () => void
  clear?: () => void
}

export interface EChartsGlobal {
  init: (el: HTMLElement) => ChartInstance
}

const ECHARTS_SCRIPT_ID = 'qingmeng-echarts-vendor'
const ECHARTS_SCRIPT_URL = `${import.meta.env.BASE_URL || '/'}vendor/echarts/echarts.min.js`

let echartsLoadPromise: Promise<EChartsGlobal | null> | null = null

function resolveEchartsGlobal(): EChartsGlobal | null {
  if (typeof window === 'undefined') return null
  const candidate = (window as unknown as { echarts?: EChartsGlobal }).echarts
  return candidate && typeof candidate.init === 'function' ? candidate : null
}

export function loadEcharts(): Promise<EChartsGlobal | null> {
  const ready = resolveEchartsGlobal()
  if (ready) return Promise.resolve(ready)
  if (typeof document === 'undefined') return Promise.resolve(null)
  if (echartsLoadPromise) return echartsLoadPromise

  echartsLoadPromise = new Promise<EChartsGlobal | null>((resolve) => {
    // Drop a stale/errored tag from a previous attempt so a retry really
    // re-requests the bundle instead of waiting for an event that already fired.
    document.getElementById(ECHARTS_SCRIPT_ID)?.remove()
    const script = document.createElement('script')
    script.id = ECHARTS_SCRIPT_ID
    script.src = ECHARTS_SCRIPT_URL
    script.async = true
    script.addEventListener('load', () => {
      const loaded = resolveEchartsGlobal()
      if (loaded) {
        resolve(loaded)
        return
      }
      // The file loaded but did not expose the expected global: allow retry.
      echartsLoadPromise = null
      script.remove()
      resolve(null)
    }, { once: true })
    script.addEventListener('error', () => {
      echartsLoadPromise = null
      script.remove()
      resolve(null)
    }, { once: true })
    document.head.appendChild(script)
  })
  return echartsLoadPromise
}
