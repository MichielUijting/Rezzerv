import { readStoredAuthContext } from '../../lib/authSession.js'
import { snapshotJumboImportContext } from './jumboImportContext.js'
import { nativeJumboShell } from './nativeJumboTransport.js'
import { validNativeAhLaunchUrl as validNativeAhLoginUrl } from './nativeAhLaunchPolicy.js'

export { validNativeAhLoginUrl }

export function openNativeAhLogin(loginUrl, win = globalThis.window) {
  const shell = nativeJumboShell(win)
  if (!shell || !validNativeAhLoginUrl(loginUrl, win.location.origin)) return false
  let binding
  try { binding = snapshotJumboImportContext(readStoredAuthContext()) }
  catch { return false }
  const nonce = win.crypto?.randomUUID?.()
  if (!/^[0-9a-f-]{36}$/i.test(String(nonce || ''))) return false
  win.mobileApp.postMessage({ detail: {
    kind: 'inhuis-native-ah-start', channel: shell.channel, nonce,
    binding, url: loginUrl,
  } })
  return true
}
