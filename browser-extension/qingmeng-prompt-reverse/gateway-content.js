(() => {
  const CAPTURE_KEY = 'qmReverseCapture'
  const CAPTURE_MAX_AGE_MS = 5 * 60 * 1000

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

  async function main() {
    let stored
    try { stored = await chrome.storage.local.get(CAPTURE_KEY) } catch { return }
    const capture = stored && stored[CAPTURE_KEY]
    if (!capture || !capture.dataUrl) return
    if (!capture.createdAt || Date.now() - Number(capture.createdAt) > CAPTURE_MAX_AGE_MS) {
      await chrome.storage.local.remove(CAPTURE_KEY)
      return
    }

    overlay('正在检查倾梦GPT登录状态…', { keep: true })
    try {
      const statusResponse = await fetch('/api/user/auth/status', { credentials: 'include', cache: 'no-store' })
      const status = await readJson(statusResponse)
      if (!status.authenticated) {
        overlay('请先登录倾梦GPT；登录后刷新当前页，即可继续反推这张图片。', { error: true, keep: true })
        return
      }
      const csrf = String(status.csrf_token || '')
      if (!csrf) throw new Error('登录状态缺少校验令牌，请刷新页面后重试')
      await chrome.storage.local.remove(CAPTURE_KEY)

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
      if (window.location.hash === hash) window.location.reload()
      else window.location.hash = hash
    } catch (error) {
      overlay('反推失败：' + (error instanceof Error ? error.message : String(error)), { error: true, keep: true })
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => { void main() }, { once: true })
  else void main()
})()
