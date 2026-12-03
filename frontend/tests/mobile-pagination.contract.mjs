import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const pagination = readFileSync(new URL('../src/ui/MobilePagination.jsx', import.meta.url), 'utf8')
const centralPagination = readFileSync(new URL('../src/ui/Pagination.jsx', import.meta.url), 'utf8')
const dataTable = readFileSync(new URL('../src/ui/DataTable.jsx', import.meta.url), 'utf8')
const inventory = readFileSync(new URL('../src/pages/MobileVoorraad.jsx', import.meta.url), 'utf8')
const catalog = readFileSync(new URL('../src/features/catalog/MobileCatalogPage.jsx', import.meta.url), 'utf8')
const almostOut = readFileSync(new URL('../src/features/almostOut/MobileAlmostOut.jsx', import.meta.url), 'utf8')
const shopping = readFileSync(new URL('../src/features/shopping/MobileShopping.jsx', import.meta.url), 'utf8')
const kassa = readFileSync(new URL('../src/features/kassa/MobileKassa.jsx', import.meta.url), 'utf8')
const support = readFileSync(new URL('../src/features/support/MobileSupportInbox.jsx', import.meta.url), 'utf8')
const receipts = readFileSync(new URL('../src/features/receipts/ReceiptsPage.jsx', import.meta.url), 'utf8')
const storeBatch = readFileSync(new URL('../src/features/stores/StoreBatchDetailPage.jsx', import.meta.url), 'utf8')
const mobileCss = readFileSync(new URL('../src/ui/mobileComponents.css', import.meta.url), 'utf8')

assert.match(pagination, /export const MOBILE_PAGE_SIZE = 10/)
assert.match(pagination, /slice\(start, start \+ MOBILE_PAGE_SIZE\)/)
assert.match(pagination, /<Pagination[\s\S]*page=\{page\}[\s\S]*pageCount=\{pageCount\}/)
assert.match(pagination, /<Pagination page=\{page\} pageCount=\{pageCount\} onPageChange=\{setPage\} \/>/)
assert.match(centralPagination, /first: labels\?\.first \?\? '1'/)
assert.match(centralPagination, /previous: labels\?\.previous \?\? '-'/)
assert.match(centralPagination, /next: labels\?\.next \?\? '\+'/)
assert.match(centralPagination, /last: labels\?\.last \?\? \(Number\.isFinite/)

assert.match(dataTable, /const effectivePagination = Boolean\(pagination \|\| isMobileViewport\)/)
assert.match(dataTable, /pageSize = 10/)

// Mobile Voorraad deliberately pages on the server; keep the central
// controls while verifying the complete page is not locally re-sliced.
assert.match(inventory, /\/api\/voorraad\/mobile-page/)
assert.match(inventory, /const inventoryPageCount = Math\.max\(1, Math\.ceil\(inventoryTotal \/ 10\)\)/)
assert.match(inventory, /pageItems: filteredRows/)
assert.match(inventory, /<MobilePaginationControls \{\.\.\.inventoryPagination\}/)
assert.doesNotMatch(inventory, /useMobilePagination\(\s*filteredRows/)

for (const [name, source] of [
  ['Bijna op', almostOut],
  ['Boodschappen', shopping],
  ['Meldingen', support],
]) {
  assert.match(source, /useMobilePagination\(/, name + ' moet mobiele paginering gebruiken')
  assert.match(source, /MobilePaginationControls/, name + ' moet de centrale pagineringscomponent tonen')
}

// Uitpakken gebruikt bewust server-side paginering: uitsluitend de actuele
// tien bonnen ophalen, maar wel dezelfde centrale mobiele paginering tonen.
assert.match(receipts, /pageCount: Math\.max\(1, Math\.ceil\(total \/ 10\)\)/)
assert.match(receipts, /const mobileVisibleItems = listItems/)
assert.match(receipts, /<MobilePaginationControls \{\.\.\.mobileReceiptPagination\}/)

assert.match(catalog, /const PAGE_SIZE = 10/)
assert.match(catalog, /<Pagination page=\{currentPage\} pageCount=\{pageCount\}/)

// Kassa inbox is server-paginated; line/detail pagination remains client-side.
assert.match(kassa, /\/api\/kassa\/receipts-page/)
assert.match(kassa, /pageCount: Math\.max\(1, Math\.ceil\(receiptTotal \/ 10\)\)/)
assert.match(kassa, /pageItems: filteredReceipts/)
assert.doesNotMatch(kassa, /useMobilePagination\(filteredReceipts/)
assert.match(kassa, /const linePagination = useMobilePagination\(activeLines/)
assert.match(kassa, /const summaryPagination = useMobilePagination\(lines/)
assert.match(kassa, /Paginering Bonnen/)
assert.match(kassa, /Paginering Bonregels/)

assert.match(storeBatch, /const mobileLinePagination = useMobilePagination\(/)
assert.match(storeBatch, /const desktopPageLines = visibleLineUiStates\.slice\(\(currentDesktopLinePage - 1\) \* 10, currentDesktopLinePage \* 10\)/)
assert.match(storeBatch, /const renderedLineUiStates = isMobileViewport \? mobileLinePagination\.pageItems : desktopPageLines/)
assert.match(storeBatch, /Paginering Bonregels Uitpakken/)

assert.match(mobileCss, /\.rz-mobile-action-bar-icon\s*\{[\s\S]*width:\s*44px;[\s\S]*height:\s*44px;/)
assert.match(mobileCss, /\.rz-mobile-action-bar-icon svg\s*\{[\s\S]*width:\s*44px;[\s\S]*height:\s*44px;/)
assert.match(mobileCss, /\.rz-mobile-action-bar-desktop-icon\s*\{[\s\S]*transform:\s*scale\(2\);/)

// Bonnen blijven de Uitpakken-standaard volgen; artikeloverzichten volgen Voorraad.
const selectAllTargets = [receipts, kassa, storeBatch]
for (const source of selectAllTargets) {
  assert.match(source, /rz-mobile-table-select-row|rz-mobile-inventory-summary-row/, 'Alles-selectie ontbreekt boven tabel')
  assert.match(source, /rz-mobile-table-bulk-actions/, 'Bulkacties ontbreken onder de tabel')
}
for (const source of [inventory, almostOut]) {
  assert.match(source, /rz-article-selection-toolbar/)
  assert.match(source, /Deze pagina/)
  assert.match(source, /Alle artikelen/)
  assert.match(source, /rz-article-export-actions/)
  assert.match(source, /allowMobileExport/)
}
assert.match(shopping, /ArticleSelectionToolbar/)
assert.match(shopping, /rz-article-export-actions/)
assert.match(shopping, /allowMobileExport/)
assert.match(receipts, /mobile-unpack-bulk-actions/)
assert.match(storeBatch, /mobile-unpack-detail-bulk-actions/)
assert.match(storeBatch, /mobileLinePagination\.pageItems\.filter/, 'Uitpakken moet alleen zichtbare regels selecteren')
assert.match(mobileCss, /\.rz-mobile-table-select-row\s*\{[\s\S]*justify-content:\s*flex-end/)
assert.match(mobileCss, /\.rz-mobile-table-bulk-actions\s*\{[\s\S]*justify-content:\s*flex-end/)

// Kassa en Uitpakken delen kaartstructuur en dezelfde statuskleuren.
const mobileReceiptStatus = readFileSync(new URL('../src/features/receipts/mobileReceiptStatus.js', import.meta.url), 'utf8')
const unpackCardCss = readFileSync(new URL('../src/features/receipts/mobileReceipts.css', import.meta.url), 'utf8')
const kassaCardCss = readFileSync(new URL('../src/features/kassa/mobileKassa.css', import.meta.url), 'utf8')
for (const source of [receipts, kassa]) {
  assert.match(source, /mobileReceiptStatusClass\(/)
  assert.match(source, /rz-mobile-inventory-card rz-mobile-unpack-card/)
  assert.match(source, /rz-mobile-inventory-card-title/)
  assert.match(source, /rz-mobile-inventory-card-meta/)
  assert.match(source, /artikelen<\/span>/)
}
assert.match(mobileReceiptStatus, /normalized === 'controle nodig'/)
assert.match(mobileReceiptStatus, /normalized === 'gecontroleerd'/)
assert.match(unpackCardCss, /rz-mobile-unpack-card--needs-review[\s\S]*background:\s*#fff1dc;/)
assert.match(unpackCardCss, /rz-mobile-unpack-card--checked[\s\S]*background:\s*#eef7f0;/)
assert.match(kassaCardCss, /\.rz-mobile-kassa \.rz-mobile-kassa-receipt-card\.rz-mobile-unpack-card/)
assert.doesNotMatch(receipts, /<span>\{item\.statusLabel\}<\/span>/)
assert.doesNotMatch(kassa, /<span>\{item\.po_norm_status_label \|\| item\.inbox_status/)


assert.match(unpackCardCss, /\.rz-mobile-unpack-list\.rz-mobile-inventory-list\s*\{[^}]*border:\s*0;[^}]*background:\s*transparent;/)
assert.match(unpackCardCss, /\.rz-mobile-unpack-list\s*\.rz-mobile-unpack-main\s*\{[^}]*background:\s*#fff;/)
assert.match(unpackCardCss, /\.rz-mobile-unpack-list\s*\.rz-mobile-unpack-card--needs-review\s*\.rz-mobile-unpack-main\s*\{[^}]*background:\s*#fff1dc;/)
assert.match(unpackCardCss, /\.rz-mobile-unpack-list\s*\.rz-mobile-unpack-card--checked\s*\.rz-mobile-unpack-main\s*\{[^}]*background:\s*#eef7f0;/)
assert.match(kassaCardCss, /\.rz-mobile-kassa \.rz-mobile-kassa-receipt-card\.rz-mobile-unpack-card\s*\{[^}]*padding:\s*0;[^}]*background:\s*transparent;/)

console.log('MOBILE_PAGINATION_CONTRACT_GREEN')
