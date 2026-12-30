const GATEWAY = 'https://free.317ak.cc'
const CAPTURE_INDEX_KEY = 'qmReverseCaptureIndex'
const CAPTURE_DATA_PREFIX = 'qmReverseCapture:'
const LEGACY_CAPTURE_KEY = 'qmReverseCapture'
const CAPTURE_TTL_MS = 5 * 60 * 1000
const CAPTURE_SWEEP_ALARM = 'qm-reverse-capture-cleanup'
const MAX_PENDING_CAPTURES = 5
const MENU_ID = 'qingmeng-reverse-image'
const MAX_IMAGE_BYTES = 20 * 1024 * 1024

// Every read-modify-write of the capture index goes through this chain, so two
// tabs can never claim the same capture id at the same time.
let captureLock = Promise.resolve()

function withCaptureLock(task) {
  const run = captureLock.then(task, task)
  captureLock = run.then(() => undefined, () => undefined)
  return run
}

function newCaptureId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return `qm-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

function captureExpired(entry, now) {
  const createdAt = Number(entry && entry.createdAt)
  return !Number.isFinite(createdAt) || now - createdAt > CAPTURE_TTL_MS
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ID,
      title: '用倾梦GPT反推提示词',
      contexts: ['image'],
    })
  })
  void initializeCaptureStore()
})

chrome.runtime.onStartup.addListener(() => {
  void sweepCaptures()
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

async function readIndex() {
  const stored = await chrome.storage.local.get(CAPTURE_INDEX_KEY)
  const value = stored && stored[CAPTURE_INDEX_KEY]
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}

async function syncCleanupAlarm(hasCaptures) {
  try {
    if (hasCaptures) {
      const alarm = await chrome.alarms.get(CAPTURE_SWEEP_ALARM)
      if (!alarm) await chrome.alarms.create(CAPTURE_SWEEP_ALARM, { periodInMinutes: 1 })
    } else {
      await chrome.alarms.clear(CAPTURE_SWEEP_ALARM)
    }
  } catch (error) {
    // The alarm is only a safety net: peek/claim/finish still prune on their own.
  }
}

async function writeIndex(index) {
  const ids = Object.keys(index)
  if (!ids.length) await chrome.storage.local.remove(CAPTURE_INDEX_KEY)
  else await chrome.storage.local.set({ [CAPTURE_INDEX_KEY]: index })
  await syncCleanupAlarm(ids.length > 0)
}

async function removeCaptureData(ids) {
  if (!ids.length) return
  await chrome.storage.local.remove(ids.map((id) => CAPTURE_DATA_PREFIX + id))
}

async function removeOrphanCaptureData(index) {
  if (typeof chrome.storage.local.getKeys !== 'function') return
  try {
    const keys = await chrome.storage.local.getKeys()
    const orphanIds = keys
      .filter((key) => typeof key === 'string' && key.startsWith(CAPTURE_DATA_PREFIX))
      .map((key) => key.slice(CAPTURE_DATA_PREFIX.length))
      .filter((id) => !index[id])
    await removeCaptureData(orphanIds)
  } catch (error) {
    // Best effort only; orphan cleanup must never block a capture.
  }
}

// Caller must hold captureLock.
async function sweepExpiredLocked() {
  const index = await readIndex()
  const now = Date.now()
  const expiredIds = Object.keys(index).filter((id) => captureExpired(index[id], now))
  for (const id of expiredIds) delete index[id]
  if (expiredIds.length) {
    await removeCaptureData(expiredIds)
    await writeIndex(index)
  } else {
    await syncCleanupAlarm(Object.keys(index).length > 0)
  }
  await removeOrphanCaptureData(index)
  return index
}

function sweepCaptures() {
  return withCaptureLock(() => sweepExpiredLocked())
}

async function initializeCaptureStore() {
  await withCaptureLock(async () => {
    await chrome.storage.local.remove(LEGACY_CAPTURE_KEY)
    await sweepExpiredLocked()
  })
}

async function storeCapture(capture) {
  const id = newCaptureId()
  await withCaptureLock(async () => {
    const index = await sweepExpiredLocked()
    const overflow = Object.keys(index).length - (MAX_PENDING_CAPTURES - 1)
    if (overflow > 0) {
      const evictable = Object.keys(index)
        .filter((captureId) => !index[captureId].claimedAt)
        .sort((a, b) => Number(index[a].createdAt) - Number(index[b].createdAt))
        .slice(0, overflow)
      await removeCaptureData(evictable)
      for (const captureId of evictable) delete index[captureId]
    }
    const record = { ...capture, id, expiresAt: Number(capture.createdAt) + CAPTURE_TTL_MS }
    await chrome.storage.local.set({ [CAPTURE_DATA_PREFIX + id]: record })
    index[id] = {
      id,
      createdAt: record.createdAt,
      expiresAt: record.expiresAt,
      claimedAt: 0,
      claimToken: '',
      claimedByTabId: null,
    }
    try {
      await writeIndex(index)
    } catch (error) {
      await chrome.storage.local.remove(CAPTURE_DATA_PREFIX + id).catch(() => {})
      throw error
    }
  })
  return id
}

function isGatewaySender(sender) {
  if (!sender || sender.id !== chrome.runtime.id) return false
  const url = String(sender.url || '')
  return url.startsWith('https://free.317ak.cc/user/') || url.startsWith('http://free.317ak.cc/user/')
}

// Caller must hold captureLock.
async function peekCaptureLocked(id) {
  const index = await sweepExpiredLocked()
  const entry = index[id]
  if (!entry) return { ok: false, reason: 'missing' }
  return { ok: true, expiresAt: Number(entry.createdAt) + CAPTURE_TTL_MS }
}

// Caller must hold captureLock. Claim is the only way a tab may read the data.
async function claimCaptureLocked(id, sender) {
  const index = await sweepExpiredLocked()
  const entry = index[id]
  if (!entry) return { ok: false, reason: 'missing' }
  const tabId = sender && sender.tab && Number.isInteger(sender.tab.id) ? sender.tab.id : null
  if (entry.claimedAt) {
    // A reloaded page has a new document but the same tab id. The old document
    // is gone, so it is safe to hand the claim back to that tab.
    if (tabId === null || entry.claimedByTabId !== tabId) return { ok: false, reason: 'busy' }
  }
  const claimToken = newCaptureId()
  entry.claimedAt = Date.now()
  entry.claimToken = claimToken
  entry.claimedByTabId = tabId
  await writeIndex(index)
  return { ok: true, claimToken, expiresAt: Number(entry.createdAt) + CAPTURE_TTL_MS }
}

// Caller must hold captureLock.
async function finishCaptureLocked(id, claimToken) {
  const index = await sweepExpiredLocked()
  const entry = index[id]
  if (!entry) return { ok: true }
  if (typeof claimToken !== 'string' || !claimToken || entry.claimToken !== claimToken) {
    return { ok: false, reason: 'stale' }
  }
  delete index[id]
  await removeCaptureData([id])
  await writeIndex(index)
  return { ok: true }
}

// Caller must hold captureLock.
async function releaseCaptureLocked(id, claimToken) {
  const index = await sweepExpiredLocked()
  const entry = index[id]
  if (!entry) return { ok: true }
  if (typeof claimToken !== 'string' || !claimToken || entry.claimToken !== claimToken) {
    return { ok: false, reason: 'stale' }
  }
  entry.claimedAt = 0
  entry.claimToken = ''
  entry.claimedByTabId = null
  await writeIndex(index)
  return { ok: true }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== 'object') return undefined
  const type = message.type
  if (typeof type !== 'string' || !type.startsWith('qm-capture-')) return undefined
  if (!isGatewaySender(sender)) {
    sendResponse({ ok: false, reason: 'forbidden' })
    return true
  }
  const id = typeof message.id === 'string' ? message.id : ''
  if (!id) {
    sendResponse({ ok: false, reason: 'missing' })
    return true
  }
  let work
  if (type === 'qm-capture-peek') work = withCaptureLock(() => peekCaptureLocked(id))
  else if (type === 'qm-capture-claim') work = withCaptureLock(() => claimCaptureLocked(id, sender))
  else if (type === 'qm-capture-finish') work = withCaptureLock(() => finishCaptureLocked(id, message.claimToken))
  else if (type === 'qm-capture-release') work = withCaptureLock(() => releaseCaptureLocked(id, message.claimToken))
  else return undefined
  work.then((result) => sendResponse(result)).catch(() => sendResponse({ ok: false, reason: 'error' }))
  return true
})

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === CAPTURE_SWEEP_ALARM) void sweepCaptures()
})

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId !== MENU_ID || !info.srcUrl) return
  void (async () => {
    try {
      const capture = await captureFromPage(info.srcUrl)
      const id = await storeCapture(capture)
      await chrome.tabs.create({ url: `${GATEWAY}/user/#/genbox?qmCapture=${encodeURIComponent(id)}` })
    } catch (error) {
      notify('倾梦GPT 反推失败', error instanceof Error ? error.message : String(error))
    }
  })()
})

// Re-arms cleanup whenever the service worker wakes up after a browser restart.
void sweepCaptures()
