const GATEWAY = 'https://free.317ak.cc'
const CAPTURE_KEY = 'qmReverseCapture'
const MENU_ID = 'qingmeng-reverse-image'
const MAX_IMAGE_BYTES = 20 * 1024 * 1024

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ID,
      title: '用倾梦GPT反推提示词',
      contexts: ['image'],
    })
  })
})

function notify(title, message) {
  void chrome.notifications.create({
    type: 'basic',
    iconUrl: 'icons/icon128.png',
    title,
    message: String(message || '').slice(0, 220),
  }).catch(() => {})
}

function extensionForMime(mime) {
  const value = String(mime || '').split(';')[0].trim().toLowerCase()
  if (value === 'image/jpeg' || value === 'image/jpg') return 'jpg'
  if (value === 'image/webp') return 'webp'
  if (value === 'image/gif') return 'gif'
  if (value === 'image/bmp') return 'bmp'
  return 'png'
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer)
  const chunks = []
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    chunks.push(String.fromCharCode.apply(null, bytes.subarray(offset, offset + 0x8000)))
  }
  return btoa(chunks.join(''))
}

async function captureFromPage(imageUrl) {
  let response
  try {
    response = await fetch(imageUrl, { credentials: 'omit', cache: 'force-cache' })
  } catch (error) {
    throw new Error('无法读取这张图片（可能来自需登录页面或 blob 地址），可改用页面的「复制图片」/截图后到画布反推')
  }
  if (!response.ok) throw new Error(`无法读取这张图片（HTTP ${response.status}）`)
  const blob = await response.blob()
  const mime = (blob.type || response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase()
  if (!mime.startsWith('image/')) throw new Error('这个地址不是图片')
  if (blob.size > MAX_IMAGE_BYTES) throw new Error('图片超过 20MB，请先压缩后再反推')
  const base64 = arrayBufferToBase64(await blob.arrayBuffer())
  return {
    dataUrl: `data:${mime};base64,${base64}`,
    name: `web-image.${extensionForMime(mime)}`,
    mime,
    sourceUrl: imageUrl,
    createdAt: Date.now(),
  }
}

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId !== MENU_ID || !info.srcUrl) return
  void (async () => {
    try {
      const capture = await captureFromPage(info.srcUrl)
      await chrome.storage.local.set({ [CAPTURE_KEY]: capture })
      await chrome.tabs.create({ url: `${GATEWAY}/user/#/genbox` })
    } catch (error) {
      notify('倾梦GPT 反推失败', error instanceof Error ? error.message : String(error))
    }
  })()
})
