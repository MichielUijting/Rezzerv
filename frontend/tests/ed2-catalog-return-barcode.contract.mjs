import './article-enrichment-csv.contract.mjs'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { manualBarcodeKey } from '../src/features/externalDatabases/ed2ManualBarcodeIdentity.js'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8')

assert.equal(manualBarcodeKey('albert_heijn', 'Mélk  1 L', ' 00012 '),
  manualBarcodeKey('albert-heijn', 'melk 1 l', '00012'))
assert.notEqual(manualBarcodeKey('ah', 'melk', '12'), manualBarcodeKey('jumbo', 'melk', '12'))
assert.notEqual(manualBarcodeKey('jumbo', 'melk', '12'), manualBarcodeKey('jumbo', 'melk', '13'))

const catalog = read('src/features/catalog/CatalogPage.jsx')
const mobile = read('src/features/catalog/MobileCatalogPage.jsx')
const detail = read('src/features/catalog/CatalogDetailPageV2.jsx')
const ed2 = read('src/features/externalDatabases/ExternalDatabases2Page.jsx')
const manual = read('src/features/externalDatabases/Ed2ManualBarcodeEntry.jsx')
const candidates = read('src/features/externalDatabases/OffCandidatePanel.jsx')
const scan = read('src/features/externalDatabases/Ed2ArticleBarcodeAction.jsx')
const sharedScan = read('src/features/barcodes/ArticleBarcodeScanAction.jsx')
const scannerModal = read('src/features/barcodes/BarcodeScannerModal.jsx')
const search = read('src/features/externalDatabases/OffManualSearchPage.jsx')
const table = read('src/ui/DataTable.jsx')
const barcodeImport = read('src/features/externalDatabases/BarcodeImportReview.jsx')

for (const text of [catalog, mobile, ed2]) {
  assert.match(text, /replace: true/)
  assert.match(text, /location\.state/)
}
assert.match(catalog, /catalogTableState/)
assert.match(mobile, /mobileCatalogTableState/)
assert.match(detail, /returnToCatalog/)
assert.match(ed2, /ed2TableState/)
assert.match(ed2, /pageState=\{tablePage\}/)

const ed2SystemRoutes = read('../backend/app/api/system_routes.py')
const ed2OverviewService = read('../backend/app/services/external_unlinked_articles_service.py')
// First ten verified rows are editable while global filtering waits.
assert.match(ed2SystemRoutes, /\/api\/external-databases\/articles-preview/)
assert.match(ed2OverviewService, /def list_external_articles_first_preview/)
assert.match(ed2OverviewService, /"first_page_ready": True/)
assert.match(ed2OverviewService, /source_rows=first_sources/)
assert.match(ed2, /\/api\/external-databases\/articles-preview\?limit=10/)
assert.match(ed2, /partial\.first_page_ready === true/)
assert.match(ed2, /previewActive \? previewItems : counterFilteredItems/)
assert.match(ed2, /serverSide=\{previewActive\}/)
assert.match(ed2, /pageReady=\{!loading \|\| previewActive\}/)
assert.match(ed2, /De eerste tien artikelen zijn klaar voor gebruik/)
assert.match(ed2, /if \(\(!loading \|\| previewActive\) && isMobile\)/)
assert.match(ed2, /if \(\(!loading \|\| previewActive\) && !isMobile\)/)
assert.match(ed2, /\(loading \? previewItems : items\)/)
assert.match(ed2, /notifyGlobalTablePending\(\); setFilters/)
assert.match(ed2, /notifyGlobalTablePending\(\); setTableSort/)
assert.match(ed2, /testId: 'ed2-global-filter-wait'/)
assert.match(ed2, /dismissMode: 'ok-only'/)
assert.match(ed2, /payload\.total !== payload\.items\.length/)
assert.match(ed2, /controller\.abort\(\)/)

assert.match(ed2, /sortState=\{tableSort\}/)
assert.match(ed2, /manual_barcode/)
// Exactly three status counters, even while a filter is active.
assert.match(ed2, /Object\.entries\(STATUSES\)\.map/)
assert.match(ed2, /previous === status \? '' : status/)
assert.doesNotMatch(ed2, /Wis filters/)
assert.doesNotMatch(ed2, /activeStatusCounter \|\| Object\.values\(filters\)\.some\(Boolean\)/)
assert.doesNotMatch(ed2, /manualBarcodeKey/)
// The ordinary per-item save endpoint belongs to the detail component.
// The explicitly selected historical materialization belongs to the overview.
assert.doesNotMatch(ed2, /\/api\/catalog\/ed2\/manual-barcodes['"]/)
assert.match(ed2, /\/api\/catalog\/ed2\/manual-barcodes\/materialize-existing/)
assert.match(ed2, /canMaterializeSaved/)
assert.match(ed2, /selectedRows\.length <= 50/)
assert.match(ed2, /testId: 'ed2-materialize-existing-confirm'/)
assert.match(ed2, /primaryActionLabel: 'Koppelen'/)
assert.ok(ed2.includes("label: 'Art./Barcode'"))
assert.doesNotMatch(ed2, /label: 'Ingevoerde barcode'/)
assert.match(table, /pageReady/)
assert.match(table, /onPageChange/)
assert.match(search, /ed2TableState: state\.ed2TableState/)
assert.match(manual, /ed2-manual-barcode-save/)
assert.match(manual, /\/api\/catalog\/ed2\/manual-barcodes/)
// Phase 1: the saved barcode is proof, independent of OFF or classification.
// A successful save must also have confirmed the central Catalogus identity.
assert.match(manual, /payload\.saved !== true \|\| payload\.catalog_linked !== true/)
assert.match(manual, /payload\.catalog_product_created/)
assert.doesNotMatch(manual, /payload\.(?:off_found|off_unavailable|photo_loaded)/)
assert.match(manual, /useAppFeedback/)
assert.match(manual, /showFeedback\(\{/)
assert.match(manual, /testId: 'ed2-manual-barcode-error'/)
assert.match(manual, /variant: 'error'/)
assert.doesNotMatch(manual, /setError\(/)
assert.doesNotMatch(manual, /\{error \? <p role="alert"/)

// Scanning is now bound to the *opened* bonartikel. No global scanner,
// no implicit target choice and no camera-triggered database mutation.
assert.match(candidates, /<Ed2ArticleBarcodeAction key=\{item.id\} item=\{item\}/)
assert.match(ed2, /<Ed2ArticleBarcodeAction item=\{selectedItem\}/)
assert.doesNotMatch(ed2, /ed2-universal-scan|scan-identificeren/)
assert.match(scan, /ArticleBarcodeScanAction/)
assert.match(scan, /item\.receipt_line_text/)
assert.match(scan, /currentBarcode=\{previous\}/)
assert.match(scan, /onConfirm=\{confirm\}/)
assert.match(scan, /\/api\/catalog\/ed2\/manual-barcodes'/)
assert.match(scan, /\/api\/catalog\/ed2\/manual-barcodes\/conflicts\/preview/)
assert.match(scan, /\/api\/catalog\/ed2\/manual-barcodes\/lidl\/preview-correction/)
assert.match(scan, /preview_fingerprint/)
assert.match(scan, /prepareConfirmation=\{prepare\}/)
assert.match(sharedScan, /useBarcodeScanner/)
assert.match(sharedScan, /BarcodeScannerModal/)
assert.match(sharedScan, /scanImageFile/)
assert.match(sharedScan, /replace \? 'Vervangen' : 'Opslaan'/)
assert.match(sharedScan, /secondaryActionLabel: 'Annuleren'/)
assert.match(sharedScan, /onConfirm\(barcode, \{ replace, expectedOldBarcode: existing, prepared \}\)/)
assert.doesNotMatch(sharedScan, /fetchJsonWithAuth/)
const cameraHook = read('src/lib/useBarcodeScanner.js')
assert.match(cameraHook, /if \(timeoutMs > 0\) timeoutRef\.current = window\.setTimeout/)
// A consciously retried camera failure must show an error again, even
// when the browser returns the exact same message as the previous attempt.
assert.match(scannerModal, /showFeedback\(\{ variant: 'error', message: cameraState\.message, dedupeMs: 0 \}\)/)
assert.match(scannerModal, /onChoosePhoto/)
assert.match(scannerModal, /onRetry/)
assert.match(scannerModal, /Camera opnieuw proberen/)
assert.match(manual, /scannedBarcode\?\.receiptItemId !== item.id/)
assert.match(manual, /setBarcode\(String\(scannedBarcode.value/)
assert.match(manual, /if \(canSave\) \{\s*setConfirm\(true\)\s*\} else if \(item\.receipt_article_number/)
assert.match(manual, /Via Barcode opslaan in Catalogus bevestig je de identificatie/)
assert.match(manual, /receipt_item_id: item.id, gtin: barcode.trim\(\)/)

// The Superuser barcode import uses its own guarded route and canonical DataTable.
const router = read('src/app/router/AppRouter.jsx')
assert.match(ed2, /isPlatformSuperuser\s*\?\s*<Button/)
assert.match(ed2, /externe-databases-2\/importeren/)
assert.match(router, /path: '\/externe-databases-2\/importeren'/)
assert.match(router, /<ProtectedSuperuser><BarcodeImportReview\s*\/><\/ProtectedSuperuser>/)
assert.match(barcodeImport, /<AppShell title="Barcodes importeren"/)
assert.match(barcodeImport, /<DataTable/)
assert.match(barcodeImport, /dataTestId="barcode-import-review-table"/)
assert.match(barcodeImport, /filterState=\{filters\}/)
assert.match(barcodeImport, /onPageRowsChange=\{onPageRowsChange\}/)
assert.match(barcodeImport, /onFilteredRowsChange=\{onFilteredRowsChange\}/)
assert.match(barcodeImport, /Selecteer \$\{row\.article\}/)
assert.match(barcodeImport, /onClick=\{deleteSelected\}>Verwijderen<\/Button>/)
assert.match(barcodeImport, /onClick=\{confirmApproval\}>Goedkeuren<\/Button>/)
assert.match(barcodeImport, /showFeedback\(\{/)
assert.doesNotMatch(barcodeImport, /createPortal\(/)
assert.doesNotMatch(barcodeImport, /Terug naar Artikelbeheer/)
assert.doesNotMatch(barcodeImport, /Selectie wissen/)
console.log('ED2/Catalogus barcode, camera en OFF-opslagcontract OK')

// Exercise the production processed-frame dispatch with a simulated decoded EAN.
await import('./barcode-camera-decoder.contract.mjs')
