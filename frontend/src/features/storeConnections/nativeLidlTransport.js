import { createNativeRetailerRelay } from './nativeRetailerTransport.js'
import { LIDL_WEB_ORIGIN, LIDL_BOOKMARKLET_VERSION } from './lidlWebReceiptBridge.js'

export const INHUIS_NATIVE_LIDL_EVENT = 'inhuis-native-lidl-event'
const TYPES = new Set(['inhuis:lidl-handshake', 'inhuis:lidl-progress', 'inhuis:lidl-receipt', 'inhuis:lidl-complete', 'inhuis:lidl-error'])
const REQUEST_ID = /^[0-9a-f-]{36}$/i

export function acceptsNativeLidlMessage(message, channel, nonce, requestId = '') {
  const d = message?.detail
  return Boolean(d?.channel === channel && d?.nonce === nonce && d?.kind === 'inhuis-native-lidl-relay' &&
    TYPES.has(d?.data?.type) && REQUEST_ID.test(String(d?.data?.request_id || '')) &&
    (!requestId || d.data.request_id === requestId))
}

export function startNativeLidlTransport(win = globalThis.window) {
  const relay = createNativeRetailerRelay(win, {
    provider: 'lidl', eventName: INHUIS_NATIVE_LIDL_EVENT,
    receive(event, channel, nonce) {
      if (!acceptsNativeLidlMessage(event, channel, nonce, source.requestId)) return
      if (!source.requestId) {
        if (event.detail.data.type !== 'inhuis:lidl-handshake' ||
            event.detail.data.bookmarklet_version !== LIDL_BOOKMARKLET_VERSION) return
        source.requestId = event.detail.data.request_id
      }
      win.dispatchEvent(new CustomEvent('inhuis-lidl-native-message', {
        detail: { origin: LIDL_WEB_ORIGIN, source, data: event.detail.data },
      }))
    },
  })
  if (!relay) return null
  const source = {
    requestId: '',
    expectedContext: relay.expectedContext,
    postMessage(data, targetOrigin) {
      if (targetOrigin !== LIDL_WEB_ORIGIN || !data ||
          !['inhuis:lidl-script', 'inhuis:lidl-ack', 'inhuis:lidl-finish'].includes(data.type) ||
          !source.requestId) return
      relay.post({ kind: 'inhuis-native-lidl-command', data: { ...data, request_id: source.requestId } })
    },
    close: relay.close,
  }
  return relay.start() ? source : null
}
