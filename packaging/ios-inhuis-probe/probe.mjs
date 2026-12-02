// Technical fixture only. No credentials, sessions, retailer URLs or network.
export const screens = Object.freeze(['start', 'navigation', 'result'])
export function nextScreen(current, action) {
  if (!screens.includes(current)) throw new Error('Unknown screen')
  if (action === 'reset') return 'start'
  if (current === 'start' && action === 'open') return 'navigation'
  if (current === 'navigation' && action === 'continue') return 'result'
  if (action === 'back') return current === 'result' ? 'navigation' : 'start'
  return current
}
export function platformEvidence(capacitor) {
  return capacitor?.isNativePlatform?.() === true &&
    capacitor?.getPlatform?.() === 'ios' ? 'ios-native' : 'not-ios-native'
}
