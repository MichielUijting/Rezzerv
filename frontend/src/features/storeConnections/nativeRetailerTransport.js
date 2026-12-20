import { AUTH_CONTEXT_CHANGED_EVENT, readStoredAuthContext } from '../../lib/authSession.js'
import { snapshotJumboImportContext, jumboImportContextMatches } from './jumboImportContext.js'

// Technical capability only. The server and shared onboarding model remain
// authoritative for household, retailer order, import progress and results.
const NONCE = /^[0-9a-f-]{36}$/i

export function nativeRetailerShell(win = globalThis.window) {
  const shell = win?.__inhuisNativeShell
  return shell?.version === 1 && NONCE.test(String(shell.channel || '')) &&
    typeof win?.mobileApp?.postMessage === 'function' ? shell : null
}

// Only capable native shells need a pre-login acknowledgement. Browser and
// older APKs keep their existing login path and renderer isolation checks.
export async function prepareNativeRetailerSessionForLogin(win = globalThis.window) {
  const shell = nativeRetailerShell(win)
  if (!shell?.prepareLogin) return
  const nonce = win.crypto?.randomUUID?.()
  const message = 'Oude winkelsessies konden niet veilig worden voorbereid. Probeer opnieuw.'
  if (!NONCE.test(String(nonce || ''))) throw new Error(message)
  await new Promise((resolve, reject) => {
    let timer
    function finish(ok) {
      win.clearTimeout(timer)
      win.removeEventListener('inhuis-native-login-prepared', receive)
      if (ok) resolve()
      else reject(new Error(message))
    }
    function receive(event) {
      const d = event?.detail
      if (d?.channel !== shell.channel || d?.nonce !== nonce) return
      finish(d.ok === true && nativeRetailerShell(win)?.channel === shell.channel)
    }
    win.addEventListener('inhuis-native-login-prepared', receive)
    timer = win.setTimeout(() => finish(false), 15000)
    try {
      win.mobileApp.postMessage({ detail: { kind: 'inhuis-native-login-prepare', channel: shell.channel, nonce } })
    } catch { finish(false) }
  })
}

export function createNativeRetailerRequest(win = globalThis.window) {
  const shell = nativeRetailerShell(win)
  if (!shell) return null
  let binding
  try { binding = snapshotJumboImportContext(readStoredAuthContext()) }
  catch { return null }
  const nonce = win.crypto?.randomUUID?.()
  if (!NONCE.test(String(nonce || ''))) return null
  return { channel: shell.channel, nonce, binding }
}

// One lifecycle for the two interactive retailer protocols. Provider-specific
// message types, origins and request IDs are still checked by their adapters.
export function createNativeRetailerRelay(win, { provider, eventName, receive }) {
  if (!['jumbo', 'lidl'].includes(provider)) return null
  const request = createNativeRetailerRequest(win)
  if (!request) return null
  const { channel, nonce, binding } = request
  let open = true
  let started = false
  const currentShell = () => nativeRetailerShell(win)?.channel === channel
  const currentContext = () => jumboImportContextMatches(binding, readStoredAuthContext())
  function send(detail) {
    if (!open || !currentShell()) return false
    try {
      win.mobileApp.postMessage({ detail: { ...detail, channel, nonce } })
      return true
    } catch { return false }
  }
  function relay(event) {
    if (!open || !currentShell()) return
    if (!currentContext()) { close(); return }
    receive(event, channel, nonce)
  }
  function authChanged() {
    if (!currentContext()) close()
  }
  function close() {
    if (!open) return
    // A changed household must cancel the old channel, not send a command
    // bound to the new household. Always detach even if the native UI is gone.
    if (started) send({ kind: 'inhuis-native-' + provider + '-cancel' })
    open = false
    win.removeEventListener(eventName, relay)
    win.removeEventListener(AUTH_CONTEXT_CHANGED_EVENT, authChanged)
  }
  function post(detail) {
    if (!currentContext()) { close(); return false }
    return send(detail)
  }
  function start() {
    if (!open || started) return false
    started = true
    win.addEventListener(eventName, relay)
    win.addEventListener(AUTH_CONTEXT_CHANGED_EVENT, authChanged)
    if (!post({ kind: 'inhuis-native-' + provider + '-start', binding })) {
      close()
      return false
    }
    return true
  }
  return { expectedContext: binding, post, start, close }
}
