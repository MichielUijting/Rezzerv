import assert from 'node:assert/strict'
import fs from 'node:fs'
import { buildJumboImportEnvelope } from '../src/features/storeConnections/jumboReceiptImport.js'
import { jumboDateWindow, selectJumboHistory, jumboDay, importJumboBatch, stageJumboBatch } from '../src/features/storeConnections/jumboReceiptBatch.js'
import {
  JUMBO_BOOKMARKLET_VERSION,
  JUMBO_ORDERS_URL,
  JUMBO_POC_FRAGMENT_PREFIX,
  buildJumboPocBookmarklet,
  parseJumboReceiptLayout,
} from '../src/features/storeConnections/jumboReceiptPocBridge.js'

assert.equal(JUMBO_BOOKMARKLET_VERSION, 14)
assert.equal(JUMBO_ORDERS_URL, 'https://www.jumbo.com/bestellingen')
assert.equal(JUMBO_POC_FRAGMENT_PREFIX, '#jumbo-poc-v14=')
for (const stamp of [
  '2026-10-19',
  '2026-10-19T13:24:35Z',
  '2026-10-19 13:24:35',
  '2026-10-19 13:24:35.123456+0200',
  '2026-10-19T13:24:35.123456+02:00',
]) assert.equal(jumboDay(stamp), '2026-10-19', stamp)
for (const stamp of [
  '2026-02-30 13:24:35',
  '2026-10-19 24:00:00',
  '2026-10-19 13:62:00',
  '2026-10-19 13:24:60',
  '2026-10-19 13:24:35+29:00',
  '2026-10-19 13:24:35 INVALID',
]) assert.equal(jumboDay(stamp), '', stamp)


const syntheticLayout = JSON.stringify({
  documents: [{
    documents: [{
      printSections: [{
        textObjects: [{
          textLines: [
            { texts: [{ text: 'OMSCHRIJVING' }, { text: 'BEDRAG' }] },
            { texts: [{ text: '================' }] },
            { texts: [{ text: 'BANANEN' }, { text: '' }, { text: '0,94' }] },
            { texts: [{ text: '  2 X 0,94' }, { text: '1,88' }] },
            { texts: [{ text: 'KOFFIE' }, { text: 'P' }, { text: '4,99' }] },
            { texts: [{ text: 'STATIEGELD' }, { text: '0,25' }] },
            { texts: [{ text: 'Totaal' }, { text: '7,12' }] },
            { texts: [{ text: 'Betaald' }] },
            { texts: [{ text: 'PIN' }] },
            { texts: [{ text: 'Aantal artikelen: 4' }] },
          ],
        }],
      }],
    }],
  }],
})

const parsed = parseJumboReceiptLayout(syntheticLayout)
assert.equal(parsed.parseError, undefined)
assert.equal(parsed.items.length, 2)
assert.equal(parsed.items[0].name, 'BANANEN')
assert.equal(parsed.items[0].quantity, 2)
assert.equal(parsed.items[0].unitPrice, 0.94)
assert.equal(parsed.items[0].price, 1.88)
assert.equal(parsed.items[1].name, 'KOFFIE')
assert.equal(parsed.items[1].isPromo, true)
assert.equal(parsed.deposits.length, 1)
assert.equal(parsed.deposits[0].name, 'STATIEGELD')
assert.equal(parsed.total, 7.12)
assert.equal(parsed.paymentMethod, 'PIN')
assert.equal(parsed.itemCount, 4)

const bookmarklet = buildJumboPocBookmarklet('http://localhost:5176/instellingen/winkelkoppelingen')
assert.match(bookmarklet, /^javascript:/)
assert.ok(!/[\r\n\t]/.test(bookmarklet), 'Firefox bookmarklets must not contain literal newlines or tabs')
const bookmarkletBody = decodeURIComponent(bookmarklet.slice('javascript:'.length))
assert.match(bookmarkletBody, /function parseReceipt/)
assert.doesNotThrow(() => new Function(decodeURIComponent(bookmarklet.replace(/[\r\n\t]/g, '').slice('javascript:'.length))), 'Document URL normalization must preserve syntax in encoded favorite')
assert.doesNotThrow(() => new Function(decodeURIComponent(bookmarklet.slice('javascript:'.length))), 'Jumbo favorite must be valid standalone JavaScript')

assert.ok(bookmarkletBody.includes('const jumboDay = function(value)'))
assert.ok(bookmarkletBody.includes('const jumboDateWindow = function(from, to)'))
assert.ok(bookmarkletBody.includes('const selectJumboHistory = function(receipts, from, to'))
assert.ok(!bookmarkletBody.includes('tf('), 'The Jumbo favorite must not refer to minified helper names')
const bridgeSource = fs.readFileSync(new URL('../src/features/storeConnections/jumboReceiptPocBridge.js', import.meta.url), 'utf8')
assert.ok(!bridgeSource.includes('parseJumboReceiptLayout.toString()'), 'Bookmarklet parser must not depend on minifier output')
for (const helper of ['jumboDay', 'jumboDateWindow', 'selectJumboHistory']) {
  assert.ok(!bridgeSource.includes(helper + '.toString()'), 'No minifier-dependent helper: ' + helper)
}
assert.match(bookmarkletBody, /\/api\/graphql/)
assert.match(bookmarkletBody, /GetOnlineOrdersAndStoreReceipts/)
assert.match(bookmarkletBody, /GetDigitalReceipt/)
assert.match(bookmarkletBody, /receiptOverview/)
assert.match(bookmarkletBody, /receiptImage/)
assert.match(bookmarkletBody, /OMSCHRIJVING/)
assert.match(bookmarkletBody, /Betaald/)
assert.match(bookmarkletBody, /credentials:"include"/)
assert.match(bookmarkletBody, /JUMBO_WEB-orders/)
assert.match(bookmarkletBody, /#jumbo-poc-v14=/)
assert.match(bookmarkletBody, /location\.href=C\+P/)
assert.match(bookmarkletBody, /source_origin:location\.origin/)
assert.doesNotMatch(bookmarkletBody, /window\.opener/)
assert.doesNotMatch(bookmarklet, /postMessage/)
assert.doesNotMatch(bookmarklet, /inhuis:jumbo-poc-handshake/)
assert.doesNotMatch(bookmarklet, /BOOKMARKLET_START/)
assert.doesNotMatch(bookmarklet, /HANDSHAKE_SENT/)
assert.doesNotMatch(bookmarklet, /document\.cookie/)
assert.doesNotMatch(bookmarklet, /localStorage/)
assert.doesNotMatch(bookmarklet, /sessionStorage/)
assert.doesNotMatch(bookmarklet, /password/i)

const storeConnectionsSource = fs.readFileSync(
  new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url),
  'utf8',
)
assert.match(storeConnectionsSource, /JUMBO_POC_FRAGMENT_PREFIX/)
assert.doesNotMatch(storeConnectionsSource, /decodeURIComponent\(encoded\)/)
assert.match(storeConnectionsSource, /inhuis:jumbo-preview/)
assert.match(storeConnectionsSource, /verifyJumboImportContext\(run.expectedContext/)
assert.match(storeConnectionsSource, /window\.history\.replaceState/)
assert.match(storeConnectionsSource, /retailer="Jumbo"/)
const sharedPanel = fs.readFileSync(new URL('../src/features/storeConnections/RetailerReceiptPanel.jsx', import.meta.url), 'utf8')
assert.match(sharedPanel, /{retailer} digitale kassabonnen/)
assert.match(sharedPanel, /Kies de periode en haal je kassabonnen op\./)
assert.match(storeConnectionsSource, /Gevonden kassabonnen/)
assert.match(storeConnectionsSource, /jumbo-confirm-import/)
assert.match(storeConnectionsSource, /setJumboPocResult\(null\)/)
assert.doesNotMatch(storeConnectionsSource, /Nieuwste bon-ID:/)
assert.doesNotMatch(storeConnectionsSource, /Parsermelding:/)

assert.match(storeConnectionsSource, /helpTestId="jumbo-help-open"/)
assert.match(sharedPanel, /Eerste keer koppelen met {retailer}\?/)
assert.doesNotMatch(storeConnectionsSource, /<strong>POC transport:/)
assert.doesNotMatch(storeConnectionsSource, /<strong>Jumbo-origin:/)
assert.doesNotMatch(storeConnectionsSource, /<strong>Bonformaat:/)
assert.match(storeConnectionsSource, /Geen kassabonnen in de gekozen periode gevonden/)
assert.doesNotMatch(storeConnectionsSource, /buildJumboPocPageScript/)
assert.doesNotMatch(storeConnectionsSource, /jumbo-poc-diagnostics/)
assert.doesNotMatch(storeConnectionsSource, /SOURCE_MISMATCH/)
assert.doesNotMatch(storeConnectionsSource, /HANDSHAKE_OK/)
assert.doesNotMatch(storeConnectionsSource, /sampleReceipt/)
assert.doesNotMatch(storeConnectionsSource, /v4-knop/)
assert.match(storeConnectionsSource, /event\.origin !== JUMBO_WEB_ORIGIN/)
assert.match(storeConnectionsSource, /event\.source !== expectedJumboWindowRef\.current/)
assert.doesNotMatch(storeConnectionsSource, /openHref=.*JUMBO_ORDERS_URL/)
assert.match(storeConnectionsSource, /jumboBrowserLaunchRef.current = \{ window: tab, expectedContext, manualPeriod \}/)
assert.match(storeConnectionsSource, /hideDates={mobileRetailer \|\| onboardingMode}/)
assert.match(storeConnectionsSource, /openTestId="jumbo-poc-open"/)
const jumboLaunch = sharedPanel.slice(
  sharedPanel.indexOf('<a'),
  sharedPanel.indexOf('</a>'),
)
assert.match(jumboLaunch, /href={openHref}/)
assert.match(jumboLaunch, /role="button"/)
assert.match(jumboLaunch, /className="rz-button-primary"/)
const jumboButtonCss = fs.readFileSync(new URL('../src/ui/components/button.css', import.meta.url), 'utf8')
assert.match(jumboButtonCss, /a\.rz-button-primary\[role="button"\]/)
assert.doesNotMatch(jumboLaunch, /target="_blank"/)
assert.doesNotMatch(jumboLaunch, /rel="noopener noreferrer"/)
assert.ok(storeConnectionsSource.includes('Open mijn Jumbo'))
assert.match(storeConnectionsSource, /provider="jumbo"/)
assert.match(storeConnectionsSource, /RetailerBookmarkletHelp/)
const setupModalSource = fs.readFileSync(
  new URL('../src/features/storeConnections/RetailerBookmarkletHelp.jsx', import.meta.url),
  'utf8',
)
assert.match(setupModalSource, /provider \+ '-bookmarklet-help'/)
assert.match(setupModalSource, /data-testid={linkTestId}/)
assert.match(setupModalSource, /onClick={onClose}/)
// The mobile guide launches only after its explicit Open Jumbo action.
assert.match(storeConnectionsSource, /onOpenStore=\{\(\) => \{ if \(openJumboFromInhuis\(\)\) setSetupHelpStore\(''\) \}\}/)
assert.match(storeConnectionsSource, /expectedJumboWindowRef\.current = tab/)
assert.match(storeConnectionsSource, /tab\.location\.replace\(JUMBO_ORDERS_URL\)/)
assert.match(storeConnectionsSource, /currentJumboImportPeriod\(response\.dates\.jumbo\)/)
assert.match(storeConnectionsSource, /buildJumboPocBookmarklet\(/)
assert.doesNotMatch(storeConnectionsSource, /window\.open\(JUMBO_ORDERS_URL/)
assert.doesNotMatch(storeConnectionsSource, /window\.opener/)
// The Lidl bridge legitimately uses postMessage; isolate the Jumbo redirect handler.
const jumboHandler = storeConnectionsSource.slice(
  storeConnectionsSource.indexOf("const hash = String(window.location.hash || '')"),
  storeConnectionsSource.indexOf('async function startAhLogin()'),
)
assert.doesNotMatch(jumboHandler, /postMessage/)

// Synthetic receipt tests: no real Jumbo account or database is touched.
const observation = {
  version: JUMBO_BOOKMARKLET_VERSION,
  ok: true,
  source_origin: 'https://www.jumbo.com',
  first_detail: {
    transactionId: 'TXN-20261013-01',
    purchaseEndOn: '2026-10-13T12:30:00',
    storeName: 'Jumbo Test',
    parsed,
  },
}
const envelope = buildJumboImportEnvelope(observation)
const punctuatedObservation = {
  ...observation,
  first_detail: { ...observation.first_detail, transactionId: 'ABC:123.2026/01' },
}
const punctuatedEnvelope = buildJumboImportEnvelope(punctuatedObservation)
assert.equal(punctuatedEnvelope.external_receipt_id, 'ABC:123.2026/01')
const spacedTimeEnvelope = buildJumboImportEnvelope({
  ...punctuatedObservation,
  first_detail: { ...punctuatedObservation.first_detail, purchaseEndOn: '2026-10-19 13:24:35' },
})
assert.equal(spacedTimeEnvelope.receipt.purchaseDateTime, '2026-10-19 13:24:35')

assert.throws(
  () => buildJumboImportEnvelope({ ...observation, first_detail: { ...observation.first_detail, transactionId: 'ABC:123.2026/01 ' } }),
  /bonnummer/
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'ABC:123.2026/01 ', purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30'),
  /spaties of witruimte/
)
assert.throws(
  () => buildJumboImportEnvelope({ ...observation, first_detail: { ...observation.first_detail, transactionId: 'BAD ID' } }),
  /bonnummer/
)
assert.equal(envelope.provider, 'jumbo')
assert.equal(envelope.external_receipt_id, 'TXN-20261013-01')
assert.equal(envelope.schema_version, '1.0')
assert.equal(envelope.receipt.items.length, 3)
assert.equal(envelope.receipt.items[0].quantity, 2)
assert.equal(envelope.receipt.items[0].lineTotal, 1.88)
assert.equal(envelope.receipt.items[2].lineType, 'deposit')
assert.equal(envelope.receipt.grandTotal, 7.12)
assert.deepEqual(Object.keys(envelope).sort(), ['external_receipt_id', 'provider', 'receipt', 'schema_version'])
// Browser layout only marks literal STATIEGELD; signed alternatives must be
// classified consistently with the canonical financial line classifier.
const signedLayout = (label, amount, total = '2,50', promo = 'P') => JSON.stringify({ documents: [{ documents: [{
  printSections: [{ textObjects: [{ textLines: [
    { texts: [{ text: 'OMSCHRIJVING' }, { text: 'BEDRAG' }] },
    { texts: [{ text: 'BROOD' }, { text: '3,00' }] },
    { texts: [{ text: label }, { text: promo }, { text: amount }] },
    { texts: [{ text: 'Totaal' }, { text: total }] },
  ] }] }],
}] }] })
const signedObservation = (label, promo = 'P') => ({ ...observation, first_detail: {
  ...observation.first_detail, parsed: parseJumboReceiptLayout(signedLayout(label, '-0,50', '2,50', promo)),
} })
for (const label of ['Statiegeld retour', 'Emballage', 'Fust retour', '6pak Ger. statiegeld']) {
  const signed = buildJumboImportEnvelope(signedObservation(label))
  assert.equal(signed.receipt.items[1].lineType, 'deposit', label)
  assert.equal(signed.receipt.items[1].lineTotal, -0.5)
  assert.equal(signed.receipt.items[1].unitPrice, -0.5)
  assert.equal(signed.receipt.depositTotal, -0.5)
  assert.equal(signed.receipt.discountTotal, 0)
  assert.equal(signed.receipt.grandTotal, 2.5)
}
for (const label of ['Korting brood', 'Prijsvoordeel', 'In prijs verlaagd',
  'KIES&MIX BROODJES', 'Kies & Mix fruit', 'Kies& Mix toetjes', 'ACTIE TESTPRODUCT A', 'Actie willekeurige combinatie']) {
  // The documented promotion prefix, not a P flag or amount alone, is evidence.
  const signed = buildJumboImportEnvelope(signedObservation(label, ''))
  assert.equal(signed.receipt.items[1].lineType, 'discount', label)
  assert.equal(signed.receipt.items[1].lineTotal, -0.5)
  assert.equal(signed.receipt.discountTotal, 0.5)
  assert.equal(signed.receipt.depositTotal, 0)
  assert.equal(signed.receipt.grandTotal, 2.5)
  assert.equal(signed.receipt.items[0].lineType, 'product')
}
for (const label of ['BROOD RETOUR', 'Statiegeldvrije fles', 'Onbekende P-regel', 'KIES&MIXER', 'BROOD KIES&MIX']) {
  const signed = buildJumboImportEnvelope(signedObservation(label))
  assert.equal(signed.receipt.items[1].lineType, 'unknown', label)
  assert.equal(signed.receipt.items[1].lineTotal, -0.5)
  assert.equal(signed.receipt.items[1].unitPrice, -0.5)
  assert.equal(signed.receipt.discountTotal, 0)
  assert.equal(signed.receipt.depositTotal, 0)
  assert.equal(signed.receipt.grandTotal, 2.5)
}
// A positive priced article must not be retyped solely from the action prefix.
const positiveMix = buildJumboImportEnvelope({ ...observation, first_detail: {
  ...observation.first_detail, parsed: parseJumboReceiptLayout(signedLayout('KIES&MIX BROODJES', '0,50', '3,50', '')),
} })
assert.equal(positiveMix.receipt.items[1].lineType, 'product')
assert.equal(positiveMix.receipt.discountTotal, 0)
assert.equal(positiveMix.receipt.grandTotal, 3.5)
// Unknown signed credits must not prevent the durable staging of other receipts.
let signedWrites = 0
const unknownDetail = { ...signedObservation('WILLEKEURIGE ONBEKENDE BRONREGEL').first_detail, transactionId: 'TXN-SIGNED-02' }
const promotionDetail = { ...signedObservation('ACTIE TESTPRODUCT B').first_detail, transactionId: 'TXN-SIGNED-03' }
const signedStaged = await stageJumboBatch({ ...observation, details: [
  observation.first_detail, unknownDetail, promotionDetail,
] }, async (envelopes) => {
  signedWrites++
  assert.equal(envelopes.length, 3)
  assert.equal(envelopes[1].receipt.items[1].lineType, 'unknown')
  assert.equal(envelopes[2].receipt.items[1].lineType, 'discount')
  return { received: 3, import_completed: false, items: envelopes.map((_, i) => ({
    queue_id: '00000000-0000-4000-8000-00000000000' + (i + 1), status: 'pending',
  })) }
}, buildJumboImportEnvelope)
assert.equal(signedStaged.length, 3)
assert.equal(signedWrites, 1)
const invalidDetail = { ...unknownDetail, parsed: { ...unknownDetail.parsed, total: 99 } }
await assert.rejects(() => stageJumboBatch({ ...observation, details: [
  observation.first_detail, invalidDetail,
] }, async () => { signedWrites++; throw new Error('Unexpected write') }, buildJumboImportEnvelope), /bontotaal/)
assert.equal(signedWrites, 1)
const inconsistentSign = { ...unknownDetail, parsed: { ...unknownDetail.parsed,
  items: unknownDetail.parsed.items.map((item, i) => i === 1 ? { ...item, unitPrice: 0.5 } : item),
} }
assert.throws(() => buildJumboImportEnvelope({ ...observation, first_detail: inconsistentSign }), /Artikelbedrag|ongeldig/)

const rejected = (obj) => assert.throws(() => buildJumboImportEnvelope(obj), Error)
rejected({ ...observation, source_origin: 'https://jumbo.com' })
rejected({ ...observation, source_origin: 'https://evil.example' })
rejected({ ...observation, ok: false })
rejected({ ...observation, version: 5 })
rejected({ ...observation, version: 6 }) // obsolete favorite must fail closed
rejected({ ...observation, version: 7 }) // production syntax bug in v7
rejected({ ...observation, version: 8 }) // Firefox strips raw newline bytes from v8
rejected({ ...observation, version: 9 }) // previous bookmarklet version
rejected({ ...observation, version: 10 }) // previous diagnostic version
rejected({ ...observation, version: 11 }) // obsolete strict ID limitation
rejected({ ...observation, version: 12 }) // previous version
rejected({ ...observation, version: 13 }) // obsolete date-format limitation
rejected({ ...observation, first_detail: null })
rejected({ ...observation, first_detail: { ...observation.first_detail, transactionId: '' } })
rejected({ ...observation, first_detail: { ...observation.first_detail, purchaseEndOn: '' } })
rejected({ ...observation, first_detail: { ...observation.first_detail, parsed: { ...parsed, items: [] } } })
rejected({ ...observation, first_detail: { ...observation.first_detail, parsed: { ...parsed, total: 7.13 + 0.02 } } })
rejected({ ...observation, first_detail: { ...observation.first_detail, parsed: { ...parsed, parseError: 'invalid' } } })
const ui = storeConnectionsSource
assert.match(ui, /stageJumboBatch\(/)
assert.match(ui, /buildJumboImportEnvelope,/)
assert.match(ui, /jumbo-confirm-import/)
assert.match(ui, /fetchJson\('\/api\/receipts\/retailers\/import-queue'/)
assert.match(ui, /setJumboImportCandidate\(null\)/)
assert.match(ui, /bonnen veilig ontvangen/)
assert.match(ui, /jumbo-from-date/)
assert.match(ui, /jumbo-to-date/)
assert.match(bookmarkletBody, /Jumbo geschiedenis ophalen/)
assert.match(bookmarkletBody, /selectJumboHistory/)
assert.match(bookmarkletBody, /MAX_PAGES/)
assert.match(bookmarkletBody, /Jumbo-paginering wijkt af/)
assert.match(bookmarkletBody, /location\.href=C\+P/)

console.log('JUMBO_RECEIPT_REDIRECT_DETAIL_POC_CONTRACT_GREEN')

assert.equal(jumboDay('2026-02-30'), '')
assert.equal(jumboDay('2026-10-13T09:00:00'), '2026-10-13')
assert.deepEqual(jumboDateWindow('2026-10-01','2026-10-13'), { from_date: '2026-10-01', to_date: '2026-10-13' })
assert.throws(() => jumboDateWindow('2026-10-13','2026-10-01'))
assert.throws(() => jumboDateWindow('2026-02-30','2026-10-01'))
const history = [
  { transactionId:'TX-001', purchaseEndOn:'2026-09-09T14:00:00' },
  { transactionId:'TX-002', purchaseEndOn:'2026-08-25T14:00:00' },
  { transactionId:'TX-003', purchaseEndOn:'2026-07-01T14:00:00' },
]
assert.equal(selectJumboHistory(history, '2026-08-01', '2026-09-30').length, 2)
assert.equal(selectJumboHistory(history, '2026-08-25', '2026-08-25')[0].transactionId, 'TX-002')
assert.throws(() => selectJumboHistory([...history, history[0]], '2026-08-01', '2026-09-30'))
assert.throws(() => selectJumboHistory(history, '2026-08-01', '2026-09-30', 1))
assert.throws(() => selectJumboHistory([{ transactionId:'BAD', purchaseEndOn:'unknown' }], '2026-08-01', '2026-09-30'))
assert.throws(
  () => selectJumboHistory([{ transactionId: null, purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30'),
  /regel 1: bonnummer ontbreekt/
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'SENSITIVE WITH SPACE', purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30'),
  error => /bonnummer heeft een onverwacht formaat/.test(error.message) && !error.message.includes('SENSITIVE')
)
assert.deepEqual(
  selectJumboHistory([{ transactionId: 'VALID:123/01', purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30').map(row => row.transactionId),
  ['VALID:123/01']
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'a.b', purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30'),
  /te kort/
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'LONG PRIVATE ID WITH SPACE', purchaseEndOn: '2026-09-01T12:00:00' }], '2026-08-01', '2026-09-30'),
  error => /bevat spaties of witruimte/.test(error.message) && !error.message.includes('LONG PRIVATE')
)

assert.throws(
  () => selectJumboHistory([{ transactionId: 'JUMBO-12345', purchaseEndOn: null }], '2026-08-01', '2026-09-30'),
  /aankoopdatum ontbreekt/
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'JUMBO-12345', purchaseEndOn: 20261021 }], '2026-08-01', '2026-09-30'),
  /aankoopdatum is geen tekstwaarde/
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'JUMBO-12345', purchaseEndOn: '21/10/2026 PRIVATEDATA' }], '2026-08-01', '2026-09-30'),
  error => /dag-maand-jaar-notatie/.test(error.message) && !error.message.includes('PRIVATEDATA')
)
assert.throws(
  () => selectJumboHistory([{ transactionId: 'JUMBO-12345', purchaseEndOn: '2026-10-41T09:00' }], '2026-08-01', '2026-09-30'),
  /ongeldige datum of tijdsaanduiding/
)
const second = { ...observation.first_detail, transactionId: 'TXN-20261013-02' }
const batch = { ...observation, details: [observation.first_detail, second] }
const imported = []
const counts = await importJumboBatch(batch, async (env) => {
  imported.push(env.external_receipt_id)
  return imported.length === 1 ? { duplicate: false, raw_receipt_id: 'receipt1' } : { duplicate: true }
}, buildJumboImportEnvelope)
assert.deepEqual(counts, { new: 1, known: 1, refreshed: 0, failed: 0 })
assert.deepEqual(imported, ['TXN-20261013-01', 'TXN-20261013-02'])
const queueIdA = '00000000-0000-4000-8000-000000000001'
const queueIdB = '00000000-0000-4000-8000-000000000002'
const stagedBatches = []
const staged = await stageJumboBatch(batch, async (envelopes) => {
  stagedBatches.push(envelopes)
  return { received: 2, import_completed: false, items: [
    { queue_id: queueIdA, status: 'pending' },
    { queue_id: queueIdB, status: 'pending' },
  ] }
}, buildJumboImportEnvelope)
assert.equal(stagedBatches.length, 1) // entire confirmed batch, one durable HTTP request
assert.deepEqual(stagedBatches[0].map(envelope => envelope.external_receipt_id), imported)
assert.deepEqual(staged.map(entry => entry.status), ['pending', 'pending'])
await assert.rejects(
  () => stageJumboBatch({ ...batch, details: [observation.first_detail, observation.first_detail] },
    async () => { throw new Error('No network request allowed') }, buildJumboImportEnvelope),
  /Dubbel Jumbo-bonnummer/,
)
await assert.rejects(
  () => stageJumboBatch(batch, async () => ({ received: 2, import_completed: true, items: [] }), buildJumboImportEnvelope),
  /niet aantoonbaar veilig opgeslagen/,
)
await assert.rejects(() => importJumboBatch({ ...batch, details: [observation.first_detail, observation.first_detail] }, async () => { throw new Error('Should never write') }, buildJumboImportEnvelope))
let countProcessed = 0
await assert.rejects(
  () => importJumboBatch(batch, async () => {
    countProcessed++
    if (countProcessed === 2) throw new Error('Network interrupted')
    return { duplicate: false, raw_receipt_id: 'receipt1' }
  }, buildJumboImportEnvelope),
  (error) => error.jumboProcessed === 1 && error.jumboCounts.failed === 1,
)
const progressEvents = []
const progressCounts = await importJumboBatch(batch, async (_envelope) => ({
  duplicate: true,
}), buildJumboImportEnvelope, (event) => progressEvents.push(event))
assert.deepEqual(progressCounts, { new: 0, known: 2, refreshed: 0, failed: 0 })
assert.deepEqual(progressEvents.map((event) => [event.phase, event.processed, event.total]), [
  ['importing', 0, 2], ['importing', 1, 2], ['importing', 2, 2], ['completed', 2, 2],
])
const failedEvents = []
await assert.rejects(
  () => importJumboBatch(batch, async () => { throw new Error('Network interrupted') },
    buildJumboImportEnvelope, (event) => failedEvents.push(event)),
  (error) => error.jumboProcessed === 0 && error.jumboCounts.failed === 1,
)
assert.deepEqual(failedEvents.at(-1), {
  phase: 'failed', processed: 0, total: 2,
  counts: { new: 0, known: 0, refreshed: 0, failed: 1 },
})
assert.match(ui, /<ImportProgress store="Jumbo"/)
assert.match(ui, /<ImportProgress store="Lidl"/)
assert.match(ui, /<ImportProgress store="Albert Heijn"/)
console.log('UNIFORM_STORE_IMPORT_PROGRESS_CONTRACT_GREEN')

console.log('JUMBO_BATCH_IMPORT_FAIL_CLOSED_GREEN')
