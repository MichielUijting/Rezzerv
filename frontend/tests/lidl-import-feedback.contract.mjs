import assert from 'node:assert/strict'
import fs from 'node:fs'

const source = fs.readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx', import.meta.url), 'utf8')

// Transport ACK means durable receipt storage, not Kassa processing.
assert.match(source, /let lidlCounts = \{ queued: 0, failed: 0 \}/)
const receiptHandler = source.slice(
  source.indexOf("if (data.type === 'inhuis:lidl-receipt')"),
  source.indexOf("if (data.type === 'inhuis:lidl-complete')"),
)
assert.match(receiptHandler, /const result = await awaitLidlDurableAck\(/)
assert.match(receiptHandler, /\(\) => fetchJson\('\/api\/receipts\/retailers\/import-queue'/)
assert.equal((receiptHandler.match(/\/api\/receipts\/retailers\/import-queue'/g) || []).length, 1)
assert.match(receiptHandler, /\/lidl\/history\/receipt-ack/)
assert.match(receiptHandler, /proof\?\.item \? \{ received: 1, items: \[proof\.item\], import_completed: false \} : null/)
assert.match(source, /result\?\.received !== 1/)
assert.match(source, /result\?\.import_completed !== false/)
assert.match(source, /!result\.items\[0\]\?\.queue_id/)
assert.match(source, /lidlCounts\.queued \+= 1/)
assert.match(source, /lidlCounts\.failed \+= 1/)
assert.doesNotMatch(source, /importedCount \+= 1/)
assert.doesNotMatch(source, /Number\(data\.count \|\| importedCount/)

// Each browser session starts clean; unknown outcome is never acknowledged as received.
assert.match(source, /data\.type === 'inhuis:lidl-handshake'[\s\S]*?lidlCounts = \{ queued: 0, failed: 0 \}/)
assert.match(source, /Inhuis gaf geen herkenbaar importresultaat terug/)
assert.match(source, /lidlCounts\.queued === 0/)
assert.match(source, /await confirmRegularHistory\('lidl', completedRun.id, completedRun.expectedContext\)/)
assert.match(source, /title: name \+ '-bonnen verwerkt'/)
assert.match(source, /const completed = await awaitPersonalHistoryCompletion/)
assert.match(source, /progress\.maintenance_paused/)
assert.doesNotMatch(source, /automatisch zodra onderhoud (dit|dat) toestaat/)

// Scoped feedback cleanup mirrors AH, must not dismiss unrelated app notifications.
assert.match(source, /dismissFeedbackIfKey\('lidl-receipt-import'\)/)
assert.match(source, /lidlImportPageMountedRef\.current = false/)
assert.match(source, /if \(!lidlImportPageMountedRef\.current\) return/)
assert.match(source, /key: 'lidl-receipt-import'/)
assert.match(source, /dismissFeedbackIfKey\('ah-receipt-sync'\)/)

console.log('LIDL_IMPORT_FEEDBACK_CONTRACT_GREEN')
