import assert from 'node:assert/strict'
import fs from 'node:fs'

const source = fs.readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url), 'utf8')

// A synchronizing request must have a visible, accessible in-progress state.
assert.match(source, /setAhSyncProgress\('AH-bonnen worden opgehaald en gecontroleerd/)
assert.match(source, /data-testid="ah-sync-progress"/)
assert.match(source, /aria-live="polite"/)
assert.match(source, /ahBusy \? 'AH-bonnen ophalen…' : 'Nu synchroniseren'/)

// A result must distinguish imported receipts, already-known receipts and errors.
assert.match(source, /receipts_processed/)
assert.match(source, /receipts_skipped_known/)
assert.match(source, /receipts_failed/)
assert.match(source, /entry\?\.stage === 'details'/)
assert.match(source, /entry\?\.stage === 'import'/)
assert.match(source, /failureDiagnosis/)
assert.match(source, /missing_article_lines/)
assert.match(source, /missing_total_amount/)
assert.match(source, /other_validation_failure/)
assert.match(source, /entry\?\.reason_code/)
assert.match(source, /structure_diagnostic/)
assert.match(source, /AH-structuur:/)
assert.match(source, /raw_products_count/)
assert.match(source, /entry\?\.date_time/)
assert.match(source, /Mislukte bon van/)
assert.match(source, /transactietype niet beschikbaar/)
assert.match(source, /failedReceiptDates/)
assert.match(source, /dismissFeedbackIfKey\('ah-receipt-sync'\)/)
assert.match(source, /ahSyncPageMountedRef\.current = false/)
assert.match(source, /key: 'ah-receipt-sync'/)

assert.doesNotMatch(source, /setAhSyncProgress\([^\n]*entry\.error\b/)
assert.match(source, /'AH-synchronisatie deels gelukt'/)
assert.match(source, /'AH-synchronisatie mislukt/)

console.log('AH_MANUAL_SYNC_FEEDBACK_CONTRACT_GREEN')

assert.match(source, /data-testid="ah-sync-full-history"/)
assert.match(source, /syncAhReceipts\(\{ fullHistory: true \}\)/)
assert.match(source, /source_pdf_backfill/)

assert.match(source, /result\?\.sync_in_progress === true/)
assert.match(source, /status\?\.full_history_confirmed === true/)
assert.match(source, /if \(synced === null \|\| synced === undefined\) return false/)
