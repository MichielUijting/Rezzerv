import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { acceptsNativeLidlMessage, startNativeLidlTransport } from '../src/features/storeConnections/nativeLidlTransport.js'
const channel = '91c02527-624d-4fe9-a181-75a5a774c7cd'
const nonce = '48cf6232-c930-4c90-9dbb-3c49b5c6fda4'
const requestId = 'b2766412-f716-4b33-a154-7491b2650480'
const relay = { detail: { channel, nonce, kind: 'inhuis-native-lidl-relay',
  data: { type: 'inhuis:lidl-handshake', request_id: requestId, bookmarklet_version: 2 } } }
assert.equal(acceptsNativeLidlMessage(relay, channel, nonce), true)
assert.equal(acceptsNativeLidlMessage(relay, channel, 'other'), false)
assert.equal(acceptsNativeLidlMessage(relay, channel, nonce, 'another'), false)
assert.equal(acceptsNativeLidlMessage({ detail: { ...relay.detail, channel: 'other' } }, channel, nonce), false)
assert.equal(acceptsNativeLidlMessage({ detail: { ...relay.detail, data: { type: 'unsafe', request_id: requestId } } }, channel, nonce), false)
assert.equal(startNativeLidlTransport({}), null)
const src = readFileSync(new URL('../src/features/storeConnections/nativeLidlTransport.js', import.meta.url), 'utf8')
assert.match(src, /createNativeRetailerRelay\(win, \{/)

import { startNativeJumboTransport } from '../src/features/storeConnections/nativeJumboTransport.js'
import { openNativeAhLogin } from '../src/features/storeConnections/nativeAhTransport.js'
import { nativeRetailerShell } from '../src/features/storeConnections/nativeRetailerTransport.js'
import { storeAuthContext, clearAuthSession, AUTH_CONTEXT_CHANGED_EVENT } from '../src/lib/authSession.js'

if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class extends Event {
    constructor(type, options = {}) { super(type); this.detail = options.detail }
  }
}
const initial = { user_id: 'test-user', active_household_id: 'test-household', context_type: 'regular' }
function fixture() {
  const win = new EventTarget()
  const sent = [], delivered = []
  win.__inhuisNativeShell = { version: 1, channel }
  win.crypto = { randomUUID: () => nonce }
  win.location = { origin: 'https://inhuis-work.tailnet-example.ts.net' }
  win.mobileApp = { postMessage: value => sent.push(value.detail) }
  const listeners = new Map()
  const add = win.addEventListener.bind(win), remove = win.removeEventListener.bind(win)
  win.addEventListener = (name, fn, ...args) => {
    if (!listeners.has(name)) listeners.set(name, new Set())
    listeners.get(name).add(fn)
    return add(name, fn, ...args)
  }
  win.removeEventListener = (name, fn, ...args) => {
    listeners.get(name)?.delete(fn)
    return remove(name, fn, ...args)
  }
  globalThis.window = win
  storeAuthContext(initial)
  return { win, sent, delivered, listeners }
}
for (const provider of ['jumbo', 'lidl']) {
  const { win, sent, delivered, listeners } = fixture()
  const start = provider === 'jumbo' ? startNativeJumboTransport : startNativeLidlTransport
  const origin = provider === 'jumbo' ? 'https://www.jumbo.com' : 'https://www.lidl.nl'
  const nativeEvent = 'inhuis-native-' + provider + '-event'
  win.addEventListener('inhuis-' + provider + '-native-message', e => delivered.push(e.detail))
  const source = start(win)
  assert.ok(source)
  assert.ok(Object.isFrozen(source.expectedContext))
  assert.deepEqual(sent[0], { kind: 'inhuis-native-' + provider + '-start',
    channel, nonce, binding: { userId: 'test-user', householdId: 'test-household' } })
  const handshake = { type: 'inhuis:' + provider + '-handshake', request_id: requestId, bookmarklet_version: 2 }
  const event = (data, overrides = {}) => win.dispatchEvent(new CustomEvent(nativeEvent, {
    detail: { kind: 'inhuis-native-' + provider + '-relay', channel, nonce, data, ...overrides },
  }))
  source.postMessage({ type: 'inhuis:' + provider + '-script' }, 'https://wrong.example')
  assert.equal(sent.length, 1)
  event(handshake, { nonce: 'wrong' })
  event(handshake, { channel: 'wrong' })
  assert.equal(delivered.length, 0)
  event(handshake)
  assert.equal(delivered.length, 1)
  assert.equal(delivered[0].source, source)
  assert.equal(delivered[0].origin, origin)
  source.postMessage({ type: 'inhuis:' + provider + '-script' }, origin)
  assert.equal(sent[1].kind, 'inhuis-native-' + provider + '-command')
  if (provider === 'lidl') {
    assert.equal(sent[1].data.request_id, requestId)
    event({ ...handshake, request_id: channel })
    assert.equal(delivered.length, 1)
  }
  // Another active shell cannot receive old commands or relay old receipts.
  win.__inhuisNativeShell = { version: 1, channel: requestId }
  event(handshake)
  source.postMessage({ type: 'inhuis:' + provider + '-script' }, origin)
  assert.equal(delivered.length, 1)
  assert.equal(sent.length, 2)
  win.__inhuisNativeShell = { version: 1, channel }
  // Session/household change must detach and cancel once.
  storeAuthContext({ ...initial, active_household_id: 'other-household' })
  assert.equal(sent[2].kind, 'inhuis-native-' + provider + '-cancel')
  source.close()
  source.postMessage({ type: 'inhuis:' + provider + '-script' }, origin)
  event(handshake)
  assert.equal(sent.length, 3)
  assert.equal(delivered.length, 1)
  assert.equal(listeners.get(nativeEvent).size, 0)
  assert.equal(listeners.get(AUTH_CONTEXT_CHANGED_EVENT).size, 0)

  // A bridge throwing during start must not leave listeners or a live source.
  const failed = fixture()
  failed.win.mobileApp.postMessage = () => { throw Error('synthetic unavailable bridge') }
  assert.equal(start(failed.win), null)
  assert.equal(failed.listeners.get(nativeEvent).size, 0)
  assert.equal(failed.listeners.get(AUTH_CONTEXT_CHANGED_EVENT).size, 0)
}

const ah = fixture()
assert.ok(nativeRetailerShell(ah.win))
const login = ah.win.location.origin + ':8443/ah-oauth/launch/' + 'a'.repeat(40)
assert.equal(openNativeAhLogin(login, ah.win), true)
assert.deepEqual(ah.sent[0], { kind: 'inhuis-native-ah-start', channel, nonce,
  binding: { userId: 'test-user', householdId: 'test-household' }, url: login })
assert.equal(openNativeAhLogin(login + '?bad=1', ah.win), false)
clearAuthSession()
assert.equal(openNativeAhLogin(login, ah.win), false)
assert.equal(startNativeJumboTransport(ah.win), null)
assert.equal(startNativeLidlTransport(ah.win), null)
delete globalThis.window

console.log('Native retailer shared transport lifecycle contracts: OK')
