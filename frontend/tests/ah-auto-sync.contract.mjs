import assert from 'node:assert/strict'
import fs from 'node:fs'
import { clearAuthSession, storeAuthContext } from '../src/lib/authSession.js'
import { startAhAutoSync } from '../src/features/kassa/ahAutoSync.js'

const source = fs.readFileSync(new URL('../src/features/kassa/KassaPage.jsx', import.meta.url), 'utf8')
assert.match(source, /useEffect\(\(\) => startAhAutoSync\(/)
assert.match(source, /onReceiptsProcessed: \(\) => setSyncRevision/)

const original = { window: globalThis.window, document: globalThis.document }
const session = { context_type: 'regular', user_id: 'user-a', active_household_id: 'household-a', role: 'member' }
const statusPath = '/api/receipts/retailers/ah/status'
const syncPath = '/api/receipts/retailers/ah/sync'
const tick = () => new Promise(resolve => setImmediate(resolve))

function setup(initial, handler) {
  const win = new EventTarget()
  const doc = new EventTarget()
  doc.visibilityState = 'visible'
  let timer
  let time = 0
  win.setInterval = fn => { timer = fn; return 1 }
  win.clearInterval = () => { timer = null }
  globalThis.window = win
  globalThis.document = doc
  if (initial) storeAuthContext(initial)
  else clearAuthSession()
  const calls = []
  let revisions = 0
  const stop = startAhAutoSync({
    fetchJson: async (path, options) => {
      calls.push({ path, options })
      return handler ? handler(path, options) : path === statusPath ? { connected: true } : { receipts_processed: 1 }
    },
    onReceiptsProcessed: () => { revisions++ },
    now: () => time,
  })
  return {
    calls, stop, win, doc, revisions: () => revisions,
    advance: () => { time += 15 * 60 * 1000; timer?.() },
    paths: () => calls.map(c => c.path),
  }
}

try {
  for (const context of [
    null, {}, { ...session, context_type: 'system', active_household_id: '0', role: 'owner', permissions: { 'household_settings.manage': true } },
    { ...session, context_type: 'none' }, { ...session, context_type: '' },
    { ...session, role: 'viewer', permissions: { 'household_settings.manage': true } },
    { ...session, role: 'admin' }, { ...session, role: '', display_role: 'admin' },
    { ...session, active_household_id: '0' }, { ...session, user_id: '' },
  ]) {
    const test = setup(context)
    test.win.dispatchEvent(new Event('focus'))
    test.doc.dispatchEvent(new Event('visibilitychange'))
    test.advance()
    await tick()
    assert.deepEqual(test.calls, [], 'Ineligible context must not make any AH request')
    test.stop()
  }

  for (const role of ['member', 'advanced_member', 'admin', 'household.member', 'household.advanced_member', 'household.admin']) {
    const context = { ...session, role, permissions: role.endsWith('admin') ? { 'household_settings.manage': true } : {} }
    const test = setup(context)
    await tick()
    assert.deepEqual(test.paths(), [statusPath, syncPath])
    assert.equal(test.calls[1].options.method, 'POST')
    assert.deepEqual(JSON.parse(test.calls[1].options.body), { limit: 100 })
    assert.equal(test.revisions(), 1)
    // An ordinary session refresh and a focus event retain the existing throttle.
    storeAuthContext({ ...context, active_household_name: 'Nieuwe naam' })
    test.win.dispatchEvent(new Event('focus'))
    await tick()
    assert.equal(test.calls.length, 2)
    test.advance()
    await tick()
    assert.equal(test.calls.length, 4)
    test.stop()
  }

  const disconnected = setup(session, () => ({ connected: false }))
  await tick()
  assert.deepEqual(disconnected.paths(), [statusPath])
  disconnected.stop()

  const failed = setup(session, () => { throw Error('AH temporary outage') })
  await tick()
  assert.deepEqual(failed.paths(), [statusPath])
  assert.equal(failed.revisions(), 0)
  failed.stop()

  // In-flight status from a previous identity must never launch a sync.
  for (const next of [null, { ...session, role: 'viewer' }, { ...session, active_household_id: 'household-b' }, { ...session, user_id: 'user-b' }]) {
    let release
    let first = true
    const pending = new Promise(resolve => { release = resolve })
    const test = setup(session, path => {
      if (first) { first = false; return pending }
      assert.equal(path, statusPath)
      return { connected: false }
    })
    if (next) storeAuthContext(next)
    else clearAuthSession()
    release({ connected: true })
    await tick()
    const changedToEligible = next?.role === 'member'
    assert.deepEqual(test.paths(), changedToEligible ? [statusPath, statusPath] : [statusPath])
    assert.equal(test.revisions(), 0)
    test.stop()
  }

  // Even switching away and back invalidates the first status response.
  let release
  let first = true
  const test = setup(session, () => {
    if (first) { first = false; return new Promise(resolve => { release = resolve }) }
    return { connected: false }
  })
  clearAuthSession()
  storeAuthContext(session)
  release({ connected: true })
  await tick()
  assert.deepEqual(test.paths(), [statusPath, statusPath])
  test.stop()

  // A stale sync result must not reload the UI of a different household.
  let finishSync
  let statusCount = 0
  const syncing = setup(session, path => {
    if (path === statusPath) return { connected: ++statusCount === 1 }
    return new Promise(resolve => { finishSync = resolve })
  })
  await tick()
  assert.deepEqual(syncing.paths(), [statusPath, syncPath])
  storeAuthContext({ ...session, active_household_id: 'household-b' })
  finishSync({ receipts_processed: 10 })
  await tick()
  assert.deepEqual(syncing.paths(), [statusPath, syncPath, statusPath])
  assert.equal(syncing.revisions(), 0)
  syncing.stop()

  // A hidden page may finish reading status, but may not start a new sync.
  let finishStatus
  const hidden = setup(session, () => new Promise(resolve => { finishStatus = resolve }))
  hidden.doc.visibilityState = 'hidden'
  finishStatus({ connected: true })
  await tick()
  assert.deepEqual(hidden.paths(), [statusPath])
  hidden.stop()

  // Unmount while status is pending: no sync or event/timer requests.
  let finish
  const unmounted = setup(session, () => new Promise(resolve => { finish = resolve }))
  unmounted.stop()
  finish({ connected: true })
  storeAuthContext({ ...session, user_id: 'user-b' })
  unmounted.win.dispatchEvent(new Event('focus'))
  unmounted.advance()
  await tick()
  assert.deepEqual(unmounted.paths(), [statusPath])
} finally {
  clearAuthSession()
  globalThis.window = original.window
  globalThis.document = original.document
}

console.log('AH_AUTO_SYNC_CONTRACT_GREEN')
