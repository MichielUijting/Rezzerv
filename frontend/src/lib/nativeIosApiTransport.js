// The bundled iOS WebView has a local origin, not the backend's HTTPS origin.
// Route only Inhuis API fetches through the host-bound native transport.
// Web, Android, the existing HTTPS simulator, assets and retailer WebViews
// retain their existing fetch semantics. Never read or store a session token.
const MAX_BODY_BYTES = 32 * 1024 * 1024
const RESPONSE_HEADERS = new Set([
  'content-type', 'content-disposition', 'cache-control', 'etag',
  'last-modified', 'retry-after',
])
const installed = new WeakSet()

function locallyBundledIos(win) {
  return win?.Capacitor?.isNativePlatform?.() === true &&
    win.Capacitor.getPlatform?.() === 'ios' &&
    win.location?.protocol === 'capacitor:' && win.location?.hostname === 'localhost'
}

function encodeBody(bytes) {
  if (bytes.length > MAX_BODY_BYTES) throw new Error('Bestand is te groot voor de iPhone-verbinding.')
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += 32768) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 32768))
  }
  return btoa(binary)
}

function decodeBody(value) {
  if (typeof value !== 'string' || value.length > Math.ceil(MAX_BODY_BYTES / 3) * 4) {
    throw new Error('Ongeldig antwoord van Inhuis.')
  }
  return Uint8Array.from(atob(value), c => c.charCodeAt(0))
}

function abortError() { return new DOMException('Verzoek geannuleerd.', 'AbortError') }

async function nativeResponse(win, plugin, url, input, init) {
  if (typeof plugin?.request !== 'function' || typeof plugin?.cancel !== 'function') {
    throw new Error('De veilige Inhuis-verbinding is niet beschikbaar.')
  }
  const request = new Request(input instanceof Request ? input : url.href, init)
  if (request.signal.aborted) throw abortError()
  // The backend identity is owned by native configuration, never the JS caller.
  if (request.credentials === 'omit') {
    throw new Error('Dit type Inhuis-verzoek wordt niet ondersteund op de iPhone.')
  }
  const bytes = request.body ? new Uint8Array(await request.arrayBuffer()) : new Uint8Array()
  if (request.signal.aborted) throw abortError()
  const random = win.crypto.getRandomValues(new Uint8Array(16))
  random[6] = (random[6] & 15) | 64
  random[8] = (random[8] & 63) | 128
  const hex = Array.from(random, x => x.toString(16).padStart(2, '0')).join('')
  const requestId = [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-')
  const payload = {
    requestId, path: url.pathname + url.search, method: request.method,
    headers: Object.fromEntries(request.headers), body: encodeBody(bytes),
  }
  const result = await new Promise((resolve, reject) => {
    const abort = () => {
      // Cancellation is not a guarantee of rolling back a server mutation.
      try { void Promise.resolve(plugin.cancel({ requestId })).catch(() => {}) } catch { /* best effort */ }
      reject(abortError())
    }
    request.signal.addEventListener('abort', abort, { once: true })
    if (request.signal.aborted) {
      request.signal.removeEventListener('abort', abort)
      reject(abortError())
      return
    }
    const failed = () => reject(new Error('Verbinding met Inhuis kon niet worden gemaakt. Probeer opnieuw.'))
    try {
      Promise.resolve(plugin.request(payload)).then(resolve, failed)
        .finally(() => request.signal.removeEventListener('abort', abort))
    } catch {
      request.signal.removeEventListener('abort', abort)
      failed()
    }
  })
  const status = result?.status
  if (!Number.isInteger(status) || status < 200 || status > 599 ||
      (status >= 300 && status < 400 && status !== 304)) {
    throw new Error('Ongeldig antwoord van Inhuis.')
  }
  const headers = new Headers()
  for (const [name, value] of Object.entries(result.headers || {})) {
    if (RESPONSE_HEADERS.has(name.toLowerCase())) headers.set(name, value)
  }
  const body = request.method === 'HEAD' || [204, 205, 304].includes(status)
    ? null : decodeBody(result.body)
  return new Response(body, { status, headers })
}

export function installNativeIosApiTransport(win = globalThis.window) {
  if (!locallyBundledIos(win) || installed.has(win)) return false
  const browserFetch = win.fetch.bind(win)
  win.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), win.location.href)
    const api = url.pathname === '/api' || url.pathname.startsWith('/api/')
    if (!api) return browserFetch(input, init)
    if (url.protocol !== 'capacitor:' || url.hostname !== 'localhost' || url.port ||
        url.username || url.password || url.hash || !url.pathname.startsWith('/api/')) {
      throw new Error('Onveilige Inhuis-API-bestemming geweigerd.')
    }
    return nativeResponse(win, win.Capacitor.Plugins?.InhuisApiTransport, url, input, init)
  }
  installed.add(win)
  return true
}
