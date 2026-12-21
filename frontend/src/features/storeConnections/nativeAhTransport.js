import { createNativeRetailerRequest } from './nativeRetailerTransport.js'
import { validNativeAhLaunchUrl as validNativeAhLoginUrl } from './nativeAhLaunchPolicy.js'

export { validNativeAhLoginUrl }

export function openNativeAhLogin(loginUrl, win = globalThis.window) {
  if (!validNativeAhLoginUrl(loginUrl, win?.location?.origin)) return false
  const request = createNativeRetailerRequest(win)
  if (!request) return false
  try {
    win.mobileApp.postMessage({ detail: {
      kind: 'inhuis-native-ah-start', ...request, url: loginUrl,
    } })
    return true
  } catch { return false }
}
