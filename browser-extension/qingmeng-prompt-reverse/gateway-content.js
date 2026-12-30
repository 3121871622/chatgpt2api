(() => {
  const CAPTURE_PARAM = 'qmCapture'
  const CAPTURE_DATA_PREFIX = 'qmReverseCapture:'
  const AUTH_PROMPT = '请先登录倾梦GPT；登录后会自动继续（抓图 5 分钟内有效）。若页面未继续，请刷新本页。'

  let activeClaim = null
  let authWatchTimer = 0
  let authWatchUntil = 0

  function overlay(message, { error = false, keep = false } = {}) {
    let box = document.getElementById('qm-reverse-overlay')
    if (!box) {
      box = document.createElement('div')
      box.id = 'qm-reverse-overlay'
      box.setAttribute('role', 'status')
      box.style.cssText = [
        'position:fixed', 'right:18px', 'bottom:18px', 'z-index:2147483647',
        'max-width:min(380px,calc(100vw - 36px))', 'padding:12px 14px',
        'border:1px solid rgba(15,23,42,.16)', 'border-radius:12px',
        'background:#fff', 'box-shadow:0 18px 48px rgba(15,23,42,.22)',
        'color:#0f172a', 'font:13px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif',
        'white-space:pre-wrap',
      ].join(';')
      document.body.appendChild(box)
    }
    box.style.borderColor = error ? '#ef4444' : '#bfdbfe'
    box.style.background = error ? '#fff7f7' : '#ffffff'
    box.style.color = error ? '#991b1b' : '#0f172a'
    box.textContent = message
    if (!keep) window.setTimeout(() => { if (box && box.textContent === message) box.remove() }, 9000)
  }

  function hashParams() {
    const hash = String(window.location.hash || '')
    const queryStart = hash.indexOf('?')
    if (queryStart < 0) return null
    try { return new URLSearchParams(hash.slice(queryStart + 1)) } catch { return null }
  }

  function directCaptureId() {
    const params = hashParams()
    return (params && params.get(CAPTURE_PARAM)) || ''
  }

  function readCaptureId() {
    const params = hashParams()
    if (!params) return ''
    const direct = params.get(CAPTURE_PARAM)
    if (direct) return direct
    // 未登录时用户端路由会把目标地址重定向为 /login?redirect=<原路径>，
    // 从 redirect 里也找回 capture id，才能在登录页继续提示并保留抓图。
    const redirect = params.get('redirect') || ''
    const queryStart = redirect.indexOf('?')
    if (queryStart < 0) return ''
    try { return new URLSearchParams(redirect.slice(queryStart + 1)).get(CAPTURE_PARAM) || '' } catch { return '' }
  }

  function stopAuthWatch() {
    if (!authWatchTimer) return
    window.clearInterval(authWatchTimer)
    authWatchTimer = 0
  }

  // 用户端路由用 history.replaceState 切回 /genbox?qmCapture=…，不会触发
  // hashchange；未登录提示后轮询 hash，登录完成回到目标地址就自动继续。
  function startAuthWatch(deadline) {
    stopAuthWatch()
    authWatchUntil = Number(deadline) || Date.now() + 5 * 60 * 1000
    authWatchTimer = window.setInterval(() => {
      if (Date.now() > authWatchUntil) {
        stopAuthWatch()
        return
      }
      const captureId = directCaptureId()
      if (!captureId) return
      stopAuthWatch()
      void main(captureId)
    }, 800)
  }

  function runtimeMessage(message) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(message, (response) => {
          if (chrome.runtime.lastError) {
            resolve(null)
            return
          }
          resolve(response || null)
        })
      } catch {
        resolve(null)
      }
    })
  }

  function releaseClaim() {
    const claim = activeClaim
    if (!claim) return Promise.resolve()
    activeClaim = null
    return runtimeMessage({ type: 'qm-capture-release', id: claim.id, claimToken: claim.token })
  }

  async function readJson(response) {
    try { return await response.json() } catch { return {} }
  }

  function errorText(body, fallback) {
    const detail = body && body.detail
    if (typeof detail === 'string' && detail) return detail
    if (detail && typeof detail === 'object') {
      if (typeof detail.error === 'string' && detail.error) return detail.error
      if (typeof detail.message === 'string' && detail.message) return detail.message
    }
    if (body && typeof body.error === 'string' && body.error) return body.error
    if (body && typeof body.message === 'string' && body.message) return body.message
    return fallback
  }

  async function main(captureId) {
    // Ordinary /user/* pages must never touch a capture. Only the tab whose
    // hash carries the id of a pending capture may peek at and claim it.
    if (!captureId) return

    const peek = await runtimeMessage({ type: 'qm-capture-peek', id: captureId })
    if (!peek) return
    if (!peek.ok) {
      overlay('这张临时抓图已过期或已被处理，请重新右键网页图片抓取。', { error: true, keep: true })
      return
    }

    overlay('正在检查倾梦GPT登录状态…', { keep: true })
    let status = {}
    try {
      const statusResponse = await fetch('/api/user/auth/status', { credentials: 'include', cache: 'no-store' })
      status = await readJson(statusResponse)
    } catch {
      overlay('无法检查倾梦GPT登录状态，请刷新页面后重试。', { error: true, keep: true })
      return
    }
    if (!status.authenticated) {
      // Deliberately keep the capture unclaimed: after the user logs in the
      // same id is still waiting (within its TTL) for auto-continue or refresh.
      overlay(AUTH_PROMPT, { error: true, keep: true })
      startAuthWatch(peek.expiresAt)
      return
    }
    const csrf = String(status.csrf_token || '')
    if (!csrf) {
      overlay('登录状态缺少校验令牌，请刷新页面后重试。', { error: true, keep: true })
      return
    }

    // claim 是排他的：background 串行处理，只有第一个标签页能拿到 token。
    const claim = await runtimeMessage({ type: 'qm-capture-claim', id: captureId })
    if (!claim || !claim.ok || !claim.claimToken) {
      if (claim && claim.reason === 'busy') overlay('这张图片正在另一个标签页处理中，请稍候。', { keep: true })
      else if (claim && claim.reason === 'missing') overlay('这张临时抓图已过期或已被处理，请重新右键网页图片抓取。', { error: true, keep: true })
      else overlay('无法领取这张临时抓图，请刷新页面后重试。', { error: true, keep: true })
      return
    }
    activeClaim = { id: captureId, token: String(claim.claimToken) }

    try {
      const stored = await chrome.storage.local.get(CAPTURE_DATA_PREFIX + captureId)
      const capture = stored && stored[CAPTURE_DATA_PREFIX + captureId]
      if (!capture || typeof capture.dataUrl !== 'string' || !capture.dataUrl.startsWith('data:image/')) {
        throw new Error('临时抓图已失效，请刷新页面或重新右键抓取')
      }

      overlay('上传网页图片到你的倾梦GPT账号…', { keep: true })
      const blobResponse = await fetch(capture.dataUrl)
      const imageBlob = await blobResponse.blob()
      const form = new FormData()
      form.append('image', imageBlob, capture.name || 'web-image.png')
      const uploadResponse = await fetch('/api/user/workshop/upload', {
        method: 'POST',
        credentials: 'include',
        headers: { 'X-CSRF-Token': csrf },
        body: form,
      })
      const upload = await readJson(uploadResponse)
      if (!uploadResponse.ok || !upload.url) throw new Error(errorText(upload, '图片上传失败'))

      overlay('读取可用的文本模型…', { keep: true })
      const catalogResponse = await fetch('/api/user/creative/catalog?operation=chat.complete', { credentials: 'include' })
      const catalog = await readJson(catalogResponse)
      const models = Array.isArray(catalog.items) ? catalog.items.filter((item) => item && item.callable !== false && item.model) : []
      if (!catalogResponse.ok || !models.length) throw new Error(errorText(catalog, '当前没有可用的文本模型'))

      overlay('正在观察图片、反推提示词…', { keep: true })
      const describeResponse = await fetch('/api/user/workshop/describe', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ model: models[0].model, image_url: String(upload.url) }),
      })
      const described = await readJson(describeResponse)
      if (!describeResponse.ok || !described.prompt) throw new Error(errorText(described, '反推提示词失败，请稍后重试'))

      overlay('反推完成，正在打开图像工坊…')
      const hash = '#/genbox?prompt=' + encodeURIComponent(String(described.prompt).slice(0, 10000)) + '&reverse=1'
      await runtimeMessage({ type: 'qm-capture-finish', id: captureId, claimToken: activeClaim.token })
      activeClaim = null
      if (window.location.hash === hash) window.location.reload()
      else window.location.hash = hash
    } catch (error) {
      await releaseClaim()
      overlay('反推失败：' + (error instanceof Error ? error.message : String(error)), { error: true, keep: true })
    }
  }

  // Refresh/navigation tears the document down without running the catch
  // block; hand the claim back so the reloaded page can claim it again.
  window.addEventListener('pagehide', () => { stopAuthWatch(); void releaseClaim() })

  const initialCaptureId = readCaptureId()
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { if (initialCaptureId) void main(initialCaptureId) }, { once: true })
  } else if (initialCaptureId) {
    void main(initialCaptureId)
  }
})()
