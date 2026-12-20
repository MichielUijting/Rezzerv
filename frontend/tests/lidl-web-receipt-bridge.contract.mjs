import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  LIDL_BOOKMARKLET_VERSION,
  LIDL_HISTORY_URL,
  LIDL_WEB_ORIGIN,
  buildLidlWebBookmarklet,
  buildLidlWebPageScript,
  awaitLidlDurableAck,
  createLidlDetailPrefetch,
} from '../src/features/storeConnections/lidlWebReceiptBridge.js'

assert.equal(LIDL_WEB_ORIGIN, 'https://www.lidl.nl')
assert.equal(LIDL_BOOKMARKLET_VERSION, 2)
assert.match(LIDL_HISTORY_URL, /\/mre\/purchase-history/)
assert.match(LIDL_HISTORY_URL, /client_id=NetherlandsEcommerceClient/)

const bookmarklet = buildLidlWebBookmarklet('http://localhost:5174')
assert.match(bookmarklet, /^javascript:/)
assert.match(bookmarklet, /http:\/\/localhost:5174/)
assert.match(bookmarklet, /window\.opener/)
assert.match(bookmarklet, /inhuis:lidl-handshake/)
assert.match(bookmarklet, /bookmarklet_version/)
assert.doesNotMatch(bookmarklet, /lidlImport=1/)
assert.doesNotMatch(bookmarklet, /window\.open\s*\(/)

const script = buildLidlWebPageScript('http://localhost:5174')
assert.match(script, /\/mre\/purchase-history/)
assert.match(script, /window\.opener/)
assert.doesNotMatch(script, /window\.open\s*\(/)
assert.match(script, /\/mre\/purchase-detail/)
assert.match(script, /NetherlandsEcommerceClient/)
assert.match(script, /data-art-description/)
assert.match(script, /structuredArticleSpan/)
assert.match(script, /spans\.find/)
assert.match(script, /extractionDiagnostics/)
assert.match(script, /expectedArticleCount/)
assert.doesNotMatch(script, /startsWith\(description\)/)
assert.match(script, /artQuantity/)
assert.match(script, /unitPrice/)
assert.match(script, /artId/)
assert.match(script, /data-tax-type/)
assert.match(script, /taxPercentage/)
assert.match(script, /statiegeld|deposit|pfand/)
assert.match(script, /discountTotal/)
assert.match(script, /depositTotal/)
assert.match(script, /paymentMethod/)
assert.match(script, /codeInput/)
assert.match(script, /retailerSku/)
assert.match(script, /packageSize/)
assert.match(script, /inhuis:lidl-receipt/)
assert.match(script, /inhuis:lidl-complete/)
assert.match(script, /_sourceSnapshotDataUrl/)
assert.match(script, /toDataURL\('image\/png'\)/)
assert.doesNotMatch(script, /document\.cookie/)
assert.doesNotMatch(script, /localStorage/)
assert.doesNotMatch(script, /sessionStorage/)
// A login-form presence check is required to reject a false empty history.
// Only this exact presence selector is permitted; no credential access.
const loginPresenceGuard = `const hasLogin = Boolean(doc?.querySelector('input[type="password"], form[action*="login"]'))`
assert.ok(script.includes(loginPresenceGuard))
assert.match(script, /\(empty \|\| main\) && !hasLogin/)
assert.doesNotMatch(script.replace(loginPresenceGuard, ''), /Password|password/)
// Both paths must reuse the one existing presence-only authority.
assert.match(script, /const hasLogin = hasLoginForm\(doc\)/)
assert.match(script, /else if \(\/\(\?:login\|sign\.\?in\|auth\)\/i\.test\(doc\.location\.pathname\) &&\s*hasLoginForm\(doc\)\)/)
const loginGuardSource = script.slice(script.indexOf('function hasLoginForm('),
  script.indexOf('function terminalDetailError('))
const hasLoginForm = new Function(loginGuardSource + 'return hasLoginForm;')()
let checks = 0
const presenceOnly = new Proxy({}, { get() { throw new Error('Credential element must never be read') } })
assert.equal(hasLoginForm({ querySelector(selector) {
  checks++
  assert.equal(selector, 'input[type="password"], form[action*="login"]')
  return presenceOnly
} }), true)
assert.equal(checks, 1)
assert.equal(hasLoginForm({ querySelector: () => null }), false)
assert.equal(hasLoginForm(null), false)
console.log('LIDL_SHARED_LOGIN_PRESENCE_ONLY_GREEN')

const windowedScript = buildLidlWebPageScript('http://localhost:5174', {
  from_date: '2026-10-01', to_date: '2026-10-11',
})
assert.match(windowedScript, /2026-10-01/)
assert.match(windowedScript, /2026-10-11/)
assert.match(windowedScript, /withinWindow\(rowDate\)/)
assert.match(windowedScript, /withinWindow\(receipt.dateTime\)/)
assert.match(windowedScript, /fromDate/)
assert.match(windowedScript, /toDate/)

console.log('LIDL_WEB_RECEIPT_BRIDGE_CONTRACT_GREEN')

// A single old purchase-detail remains available outside the automatic window.
assert.match(windowedScript, /isHistory && matchesWindow !== true/)
assert.match(windowedScript, /orderedPages >= 2/)
assert.match(windowedScript, /pageNumber === 50/)
assert.match(windowedScript, /if \(!explicitEnd\) throw new Error\('Lidl-historie kon niet volledig worden geladen/)

assert.match(windowedScript, /last_imported_date/)
assert.match(windowedScript, /const acknowledgement = waitForAck\(receipt.id, 90000\)\s+post\(\{ type: 'inhuis:lidl-receipt', receipt \}\)[\s\S]*?await acknowledgement/)



// Regression: the Lidl history UI renders '9 september' without a year.
// Resolve the year from the preceding month heading before applying the
// import window. Unknown years must fail closed instead of scanning 75 rows.
const normalizeSource = windowedScript.slice(
  windowedScript.indexOf('function normalizeDay('),
  windowedScript.indexOf('function withinWindow('),
)
const historySource = windowedScript.slice(
  windowedScript.indexOf('function historyRowDay('),
  windowedScript.indexOf('function parseDateTime('),
)
assert.ok(normalizeSource.includes('function normalizeDay('))
assert.ok(historySource.includes('function historyRowDay('))
const parseHistoryDay = new Function('clean', 'Node',
  normalizeSource + historySource + 'return historyRowDay;')(
  value => String(value || '').replace(/\\s+/g, ' ').trim(),
  { DOCUMENT_POSITION_FOLLOWING: 4 },
)
function historyFixture(row, heading) {
  const anchor = {
    querySelector: () => ({ textContent: row }),
  }
  const doc = {
    querySelectorAll: () => heading === null ? [] : [{
      textContent: heading,
      compareDocumentPosition: node => node === anchor ? 4 : 0,
    }],
  }
  return { anchor, doc }
}
{
  const { anchor, doc } = historyFixture('9 september', 'September 2026')
  assert.equal(parseHistoryDay(anchor, doc), '2026-09-09')
}
{
  const { anchor, doc } = historyFixture('25 augustus', 'Augustus 2026')
  assert.equal(parseHistoryDay(anchor, doc), '2026-08-25')
}
{
  const { anchor, doc } = historyFixture('9 september', null)
  assert.throws(() => parseHistoryDay(anchor, doc), /Jaartal ontbreekt/)
}
assert.match(windowedScript, /anchors\.map\(anchor => historyRowDay\(/)
assert.match(windowedScript, /withinWindow\(rowDate\) !== true/)
assert.match(windowedScript, /entries\.length \+ ' bonnen binnen de ingestelde periode gevonden/)
console.log('LIDL_HISTORY_YEAR_FILTER_REGRESSION_GREEN')

// Existing Lidl import window persists edited dates BEFORE opening the
// retailer. A failed PUT cannot result in an import with stale dates.
const storeConnectionScreen = readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url), 'utf8')
assert.match(storeConnectionScreen, /const lidlPeriodUnsaved =/)
assert.match(storeConnectionScreen, /lidlFrom !== \(lidlWindow\.configured_from_date/)
assert.match(storeConnectionScreen, /const needsSave = !onboardingMode && !mobileRetailer && lidlPeriodUnsaved/)
assert.match(storeConnectionScreen, /data\?\.configured_from_date !== lidlFrom/)
const lidlLaunch = storeConnectionScreen.slice(
  storeConnectionScreen.indexOf('async function openLidlWithSavedPeriod()'),
  storeConnectionScreen.indexOf('useEffect(() => {', storeConnectionScreen.indexOf('async function openLidlWithSavedPeriod()')),
)
assert.match(lidlLaunch, /lidlTab\.location\.replace\(LIDL_HISTORY_URL\)/)
assert.ok(lidlLaunch.indexOf("method: 'PUT'") < lidlLaunch.indexOf('lidlTab.location.replace'),
  'Lidl must not open before the personal period is saved')
console.log('LIDL_SAVED_PERIOD_GUARD_GREEN')

const mobileLidlSource = readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url), 'utf8')
assert.match(mobileLidlSource, /nativeLidlSource \? \{\} : launch\?\.manualPeriod \|\| \{\}/)
assert.match(mobileLidlSource, /verifyRetailerQueueContext\(receiptRun\.expectedContext, receiptRun\.id/)
assert.doesNotMatch(mobileLidlSource, /retailers\/lidl\/complete'/)
assert.match(mobileLidlSource, /hideDates=\{mobileRetailer \|\| onboardingMode\}/)
console.log('LIDL_MOBILE_AUTOMATIC_WINDOW_GREEN')

const nativeId = '11e85250-cee9-44ff-9204-acf550ca85a3'
const nativeScript = buildLidlWebPageScript('https://inhuis.example', {
  from_date: '2026-01-01', to_date: '2026-11-27',
}, nativeId)
assert.match(nativeScript, /__inhuisNativeLidlOpener/)
assert.match(nativeScript, /inhuis-native-lidl-ack/)
assert.match(nativeScript, /native_request_id/)
assert.match(nativeScript, /inhuis:lidl-receipt/)
assert.match(nativeScript, /collectHistory/)
assert.match(nativeScript, /const acknowledgement = waitForAck\(receipt.id, 90000\)\s+post\(\{ type: 'inhuis:lidl-receipt', receipt \}\)[\s\S]*?await acknowledgement/)
assert.throws(() => buildLidlWebPageScript('https://inhuis.example', {}, 'bad'), /Ongeldige native/)

assert.match(windowedScript, /if \(!explicitEnd\) throw new Error/)
assert.match(nativeScript, /if \(!explicitEnd\) throw new Error/)

assert.match(nativeScript, /const useCurrentPage = pageNumber === 1/)
assert.match(nativeScript, /Lidl-historiepagina/)
assert.match(nativeScript, /processed: imported, total: entries.length/)
assert.match(storeConnectionScreen, /testId=\{onboardingMode \? 'lidl-onboarding-progress' : 'lidl-web-progress'\}/)

assert.match(nativeScript, /stage: 'receipts'/)
assert.match(nativeScript, /attempt <= \(nativeRequestId \? 3 : 0\)/)
assert.match(nativeScript, /nativeRequestId \? 60000 : 45000/)
assert.doesNotMatch(nativeScript, /nativeRequestId \? 10000/)
assert.match(nativeScript, /pending = deferred/)
assert.match(nativeScript, /if \(pending.length\) \{\s*throw new Error/)
// The transfer counter reports receipt ACKs; personal onboarding waits for
// canonical Kassa processing and must then report processed receipts instead.
assert.match(storeConnectionScreen, /counterUnit=\{lidlTransferProgress\?\.unit\}\s+counterLabel=\{lidlTransferProgress\?\.label \|\| \(personalImportWaiting \? 'verwerkt' : 'ontvangen'\)\}\s+showPercent=\{onboardingMode\} testId=\{onboardingMode \? 'lidl-onboarding-progress' : 'lidl-web-progress'\}/)

assert.match(nativeScript, /stage: 'known-receipt-check'/)
assert.match(nativeScript, /\(await knownAck\).known === true/)
assert.match(storeConnectionScreen, /Object.hasOwn\(known, receiptId\)/)


// A prior queue hint is never itself a durable ACK for the replacement run.
const knownCheck = storeConnectionScreen.slice(
  storeConnectionScreen.indexOf("data.stage === 'known-receipt-check'"),
  storeConnectionScreen.indexOf("if (data.type === 'inhuis:lidl-progress')", storeConnectionScreen.indexOf("data.stage === 'known-receipt-check'")),
)
assert.match(knownCheck, /verifyRetailerQueueContext\(receiptRun\.expectedContext, receiptRun\.id/)
assert.match(knownCheck, /\/lidl\/history\/known-receipt/)
assert.match(knownCheck, /run_id: receiptRun\.id, receipt_id: receiptId, queue_id: queueId/)
assert.match(knownCheck, /result\?\.known === true && result\.queue_id === queueId/)
assert.ok(knownCheck.indexOf('result?.known === true') < knownCheck.indexOf('receiptRun.queueIds.push(queueId)'))
assert.match(knownCheck, /ok: true, known: reusable/)
assert.match(knownCheck, /ok: false, error: message/)
assert.doesNotMatch(buildLidlWebPageScript('https://inhuis.example', {
  from_date: '2026-01-01', to_date: '2026-11-27',
  known_receipts: { '123456789012': 'private-queue-id' },
}, nativeId), /private-queue-id|123456789012/)
console.log('LIDL_PERSONAL_KNOWN_RECEIPT_CONFIRMATION_CONTRACT_GREEN')


// Actual promise behavior: no duplicate write, positive durable proof only,
// no wait for a late original response, bounded uncertain result.
{
  let writes = 0, reads = 0
  const proof = { queue_id: 'synthetic-queue', status: 'pending' }
  let finishOriginal
  const original = new Promise(resolve => { finishOriginal = resolve })
  const recovered = await awaitLidlDurableAck(
    () => { writes++; return original },
    async () => { reads++; return reads === 1 ? null : proof },
    { intervalMs: 5, deadlineMs: 100 },
  )
  assert.equal(recovered, proof)
  assert.equal(writes, 1)
  assert.equal(reads, 2)
  finishOriginal({ late: true })
  assert.equal(await awaitLidlDurableAck(async () => proof, async () => {
    throw Error('A fast ACK must not probe')
  }, { intervalMs: 100, deadlineMs: 200 }), proof)
  let attempts = 0
  await assert.rejects(awaitLidlDurableAck(
    () => { attempts++; return new Promise(() => {}) },
    async () => null,
    { intervalMs: 5, deadlineMs: 25 },
  ), /nog niet worden bevestigd/)
  assert.equal(attempts, 1)
  await assert.rejects(awaitLidlDurableAck(async () => { throw Error('explicit rejection') },
    async () => proof, { intervalMs: 100, deadlineMs: 200 }), /explicit rejection/)
}
assert.match(storeConnectionScreen, /\/lidl\/history\/receipt-ack/)
assert.match(storeConnectionScreen, /run_id: receiptRun\.id, receipt_id: receiptId, envelope/)
console.log('LIDL_DELAYED_DURABLE_ACK_CONTRACT_GREEN')


// A slow or unreachable proof endpoint may not turn uncertainty into success.
// The bounded waiter cancels its own read, not the original durable write.
{
  let originalWrites = 0, proofReads = 0, readSignal
  let releaseRead
  const stuckRead = new Promise(resolve => { releaseRead = resolve })
  await assert.rejects(awaitLidlDurableAck(
    () => { originalWrites++; return new Promise(() => {}) },
    signal => { proofReads++; readSignal = signal; return stuckRead },
    { intervalMs: 1, deadlineMs: 40 },
  ), /nog niet worden bevestigd/)
  assert.equal(originalWrites, 1)
  assert.equal(proofReads, 1)
  assert.equal(readSignal.aborted, true)
  releaseRead({ queue_id: 'late-proof' })
}
{
  let originalWrites = 0, proofReads = 0
  const proof = { queue_id: 'same-durable-receipt', status: 'completed' }
  const recovered = await awaitLidlDurableAck(
    () => { originalWrites++; return new Promise(() => {}) },
    async () => {
      proofReads++
      if (proofReads === 1) throw Error('Read temporarily unavailable')
      return proof
    },
    { intervalMs: 1, deadlineMs: 200 },
  )
  assert.equal(recovered, proof)
  assert.equal(originalWrites, 1)
  assert.equal(proofReads, 2)
}
console.log('LIDL_ACK_PROBE_CANCELLATION_AND_TRANSIENT_READ_CONTRACT_GREEN')


// Native fresh scans may prepare only one next detail; never disclose the
// server-owned map or use a prefetched result as durable receipt evidence.
const fresh = buildLidlWebPageScript('https://inhuis.example', {known_receipts: {}}, nativeId)
assert.match(fresh, /"check_known_receipts":false/)
assert.doesNotMatch(buildLidlWebPageScript('https://inhuis.example', {
  known_receipts: {'123456789012': 'private-queue-id'},
}, nativeId), /"check_known_receipts":false|private-queue-id|123456789012/)
assert.match(fresh, /if \(allowLookahead && pending\[index \+ 1\]\) detailPrefetch.start/)
assert.match(fresh, /finally \{\s*detailPrefetch.cancel\(\)/)
assert.match(fresh, /if \(!nativeRequestId \|\| error\?\.terminal\) throw error/)
assert.match(fresh, /new MutationObserver\(finish\)/)
assert.match(storeConnectionScreen, /verifyRetailerQueueContext\(receiptRun\.expectedContext, receiptRun\.id, async \(\) => readStoredAuthContext\(\)\)/)
{
  const starts = [], signals = [], releases = []
  const prefetch = createLidlDetailPrefetch((entry, signal) => {
    starts.push(entry.id); signals.push(signal)
    return new Promise(resolve => releases.push(resolve))
  })
  const a = {id:'a'}, b = {id:'b'}
  const first = prefetch.take(a)
  await Promise.resolve()
  releases[0]({id:'a'})
  assert.deepEqual(await first, {id:'a'})
  prefetch.start(b)
  await Promise.resolve()
  // The next detail starts before the previous ACK is allowed to arrive.
  assert.deepEqual(starts, ['a','b'])
  const second = prefetch.take(b)
  releases[1]({id:'b'})
  assert.deepEqual(await second, {id:'b'})
  assert.deepEqual(starts, ['a','b'])
  prefetch.start(a)
  await Promise.resolve()
  prefetch.cancel()
  assert.equal(signals[2].aborted, true)
  releases[2]({id:'a'})
}
console.log('LIDL_BOUNDED_DETAIL_LOOKAHEAD_GREEN')


// History reuses the event-driven detail wait, without the former mandatory
// first timer tick. The explicit empty, page-order and deadline guards stay.
const historyLoop = windowedScript.slice(windowedScript.indexOf('async function collectHistory()'),
  windowedScript.indexOf('const checkKnownReceipts'))
assert.match(historyLoop, /while \(Date\.now\(\) - started < 30000\) \{\s*let doc/)
assert.match(historyLoop, /await waitForDetailChange\(iframe, doc\)/)
assert.doesNotMatch(historyLoop, /await sleep\(/)
assert.match(historyLoop, /if \(!explicitEnd\) throw new Error/)
