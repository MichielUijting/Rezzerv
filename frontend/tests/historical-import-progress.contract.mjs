import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  hasPendingHistoryWork, historyCount, historicalStoreRows, retailerQueueFailureSummary,
} from '../src/features/storeConnections/historicalImportStatusModel.js'

const summary = {
  auto_import_paused: false,
  providers: [
    { code: 'jumbo', kassa_receipts: 2, queue_pending: 3, queue_processing: 1 },
    { code: 'ah', kassa_receipts: 5, historical_receipts: 3, queue_pending: 0 },
  ],
}
assert.equal(hasPendingHistoryWork(summary), true)
assert.equal(hasPendingHistoryWork({ ...summary, auto_import_paused: true }), false)
assert.equal(hasPendingHistoryWork({ providers: [{ code: 'lidl', queue_pending: 0, queue_processing: 0 }] }), false)
assert.equal(hasPendingHistoryWork(null), false)
assert.equal(historyCount(null), '—')
assert.equal(historyCount(-1), '—')
assert.equal(historyCount('2000'), '—')
assert.equal(historyCount(1000), (1000).toLocaleString('nl-NL'))
assert.deepEqual(historicalStoreRows(summary).map(row => row.code), ['ah', 'lidl', 'jumbo'])
assert.equal(historicalStoreRows(summary)[0].historical_receipts, 3)
assert.deepEqual(historicalStoreRows(null), [])
assert.equal(retailerQueueFailureSummary([{ code: 'decrypt_failed', count: 2 }]),
  'Versleutelde bon niet leesbaar (2)')
assert.equal(retailerQueueFailureSummary([{ code: 'provider_raw_secret', count: 1 }]),
  'Overige technische controle nodig (1)')
assert.equal(retailerQueueFailureSummary([{ code: 'other_review', count: 0 }]), '')

const page = readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url), 'utf8')
const panel = readFileSync(new URL('../src/features/storeConnections/HistoricalImportProgress.jsx', import.meta.url), 'utf8')
const route = readFileSync(new URL('../../backend/app/api/retailer_receipt_routes.py', import.meta.url), 'utf8')
const service = readFileSync(new URL('../../backend/app/services/retailer_history_progress.py', import.meta.url), 'utf8')
assert.match(page, /<HistoricalImportProgress/)
assert.match(page, /\/api\/receipts\/retailers\/history-progress/)
assert.match(page, /hasPendingHistoryWork\(historySummary\)/)
assert.match(page, /refreshHistoricalProgress\(\)/)
assert.match(panel, /historical-import-no-cutover/)
assert.match(panel, /historical-import-paused/)
assert.match(panel, /historical-import-refresh/)
assert.match(panel, /historical-import-evidence-/)
assert.match(panel, /historical-import-queue-reasons-/)
assert.match(panel, /historical-import-ah-outcome/)
const ahPanel = readFileSync(new URL('../src/features/storeConnections/AhImportOutcome.jsx', import.meta.url), 'utf8')
assert.match(ahPanel, /historical-import-ah-pdf-outcome/)
assert.match(ahPanel, /Een ontbrekende PDF betekent niet dat de aankoop ontbreekt/)
assert.match(ahPanel, /\/ah\/import-outcome/)
assert.match(ahPanel, /Nog geen importresultaat vastgelegd/)
assert.match(ahPanel, /laatst bekende resultaat/)
assert.match(ahPanel, /formatLastSync\(result.checked_at\)/)
assert.match(ahPanel, /AH_REASON_LABELS\[item.code\]/)
assert.match(route, /try_save_ah_outcome/)
assert.match(route, /import_outcome_saved/)
assert.match(route, /read_ah_outcome/)
assert.match(service, /_PERSONAL_QUEUE_FAILURE_CODES_SQL/)
assert.match(service, /owner.user_id = :user_id/)
assert.match(service, /queue_failure_reasons/)
assert.match(panel, /\/api\/receipts\/retailers\/history-evidence/)
assert.match(panel, /Opgeslagen bonnen \(niet noodzakelijk in Kassa\)/)
assert.match(panel, /Waarvan nog in Kassa te behandelen/)
assert.match(panel, /historical-stock-outcome/)
assert.match(panel, /historical-stock-recalculate/)
assert.match(panel, /history-recalculate/)
assert.match(panel, /completed !== false/)
assert.ok(route.includes('@router.post("/history-recalculate")'))
assert.match(route, /permission_key="household_settings\.manage"/)
assert.match(route, /signal_receipt_committed\(\)/)
assert.match(panel, /Historische bonregels:/)
assert.match(panel, /Rechtstreeks gekoppelde artikelregels:/)
assert.match(panel, /historical_stock.baseline_article_count/)
assert.match(service, /_HISTORICAL_LINE_COUNTS_SQL/)
assert.match(service, /_HISTORICAL_OUTCOME_SQL/)
assert.match(service, /historical_history_start_date/)
assert.match(panel, /Nog te koppelen fysieke artikelregels/)
assert.match(service, /ha.household_id = :household_id/)
assert.match(service, /kassa_inbox_receipts/)
assert.doesNotMatch(panel, /In Kassa: /)
assert.match(route, /@router\.get\("\/history-evidence"\)/)
assert.match(service, /rt\.household_id = :household_id/)
assert.match(panel, /Bonnen uit de wachtrij zijn nog niet verwerkt in Kassa/)
assert.doesNotMatch(panel, /<progress/)
assert.match(route, /@router\.get\("\/history-progress"\)/)
assert.match(route, /household_id = _authorized_household_id\(authorization\)/)
assert.match(service, /rr\.household_id = :household_id/)
assert.match(service, /rt\.household_id = :household_id/)
assert.match(service, /retailer_import_queue/)
assert.match(service, /purchase_at_source/)
assert.match(service, /auto_import_paused/)
console.log('HISTORICAL_IMPORT_PROGRESS_CONTRACT_GREEN')

// The historical panel supplies the stable prefix; AhImportOutcome appends
// its suffix at render-time. Never assert a non-existent literal in panel.
assert.match(panel, /testId="historical-import-ah-outcome"/)
assert.match(ahPanel, /data-testid=\{testId \+ "-pdf-backfill"\}/)
