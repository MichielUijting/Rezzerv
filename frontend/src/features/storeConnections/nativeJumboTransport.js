import { createNativeRetailerRelay } from './nativeRetailerTransport.js'

export const JUMBO_NATIVE_ORIGIN = 'https://www.jumbo.com'
export const INHUIS_NATIVE_EVENT = 'inhuis-native-jumbo-event'

export function acceptsNativeJumboMessage(message, channel, nonce) {
  const data = message?.detail
  return Boolean(data?.channel === channel && data?.nonce === nonce &&
    data?.kind === 'inhuis-native-jumbo-relay' &&
    data?.data && typeof data.data === 'object' &&
    ['inhuis:jumbo-handshake', 'inhuis:jumbo-batch', 'inhuis:jumbo-complete',
      'inhuis:jumbo-error'].includes(data.data.type))
}

export function startNativeJumboTransport(win = globalThis.window) {
  const relay = createNativeRetailerRelay(win, {
    provider: 'jumbo', eventName: INHUIS_NATIVE_EVENT,
    receive(event, channel, nonce) {
      if (!acceptsNativeJumboMessage(event, channel, nonce)) return
      win.dispatchEvent(new CustomEvent('inhuis-jumbo-native-message', {
        detail: { origin: JUMBO_NATIVE_ORIGIN, source, data: event.detail.data },
      }))
    },
  })
  if (!relay) return null
  const source = {
    expectedContext: relay.expectedContext,
    postMessage(data, targetOrigin) {
      if (targetOrigin !== JUMBO_NATIVE_ORIGIN || !data ||
          !['inhuis:jumbo-script', 'inhuis:jumbo-ack'].includes(data.type)) return
      relay.post({ kind: 'inhuis-native-jumbo-command', data })
    },
    close: relay.close,
  }
  return relay.start() ? source : null
}
