import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const dataTable = readFileSync(new URL('../src/ui/DataTable.jsx', import.meta.url), 'utf8')
const productGroups = readFileSync(new URL('../src/features/productGroups/ProductGroupsPage.jsx', import.meta.url), 'utf8')

assert.match(dataTable, /pagination = true,/)
assert.match(dataTable, /pageSize = 10,/)
assert.match(dataTable, /pageCount > 1 \|\| paginationActions/)
assert.match(dataTable, /pageCount > 1 \? <Pagination/)
assert.match(dataTable, /resizableColumns/)
assert.match(dataTable, /onColumnResize=/)
assert.match(dataTable, /setColumnWidth\(columnKey, width\)/)
assert.doesNotMatch(dataTable, /\[activeFilters, activeSort, data, normalizedPageSize, effectivePagination\]/)
assert.match(productGroups, /Math\.ceil\(filteredRows\.length \/ 10\)/)
assert.match(productGroups, /filteredRows\.slice\(\(currentPage - 1\) \* 10, currentPage \* 10\)/)
assert.match(productGroups, /visibleRows\.map\(\(row\)/)
assert.match(productGroups, /pageCount > 1 \? <Pagination/)
const kassa = readFileSync(new URL('../src/features/receipts/KassaPage.jsx', import.meta.url), 'utf8')
const unpacking = readFileSync(new URL('../src/features/stores/StoreBatchDetailPage.jsx', import.meta.url), 'utf8')
const mobilePagination = readFileSync(new URL('../src/ui/MobilePagination.jsx', import.meta.url), 'utf8')
// The Kassa inbox must fetch a bounded server page, not re-slice a full
// household dataset or drop selections when moving between pages.
for (const marker of [
  '/api/kassa/receipts-page?',
  "page_size: '10'",
  'initialize: false',
  'const pageInboxItems = listItems',
  'setInboxTotal(Number(list?.total || 0))',
  'setInboxSummary({',
  'disabled={isLoading}',
]) assert.ok(kassa.includes(marker), 'Kassa server paging: ' + marker)
assert.doesNotMatch(kassa, /const pageInboxItems = listItems\.slice\(/)
assert.doesNotMatch(kassa, /setSelectedReceiptIds\(\(current\) => current\.filter\(\(id\) => visibleIds\.has\(String\(id\)\)\)\)/)

for (const [label, source, expected] of [
  ['Kassa page count', kassa, 'const inboxPageCount = Math.max(1, Math.ceil(inboxTotal / 10))'],
  ['Kassa server page', kassa, 'const pageInboxItems = listItems'],
  ['Kassa page selection', kassa, 'const allVisibleSelected = pageInboxItems.length > 0'],
  ['Kassa controls', kassa, 'inboxPageCount > 1 ? <Pagination'],
  ['Uitpakken desktop slicing', unpacking, 'const desktopPageLines = visibleLineUiStates.slice((currentDesktopLinePage - 1) * 10, currentDesktopLinePage * 10)'],
  ['Uitpakken viewport', unpacking, 'const renderedLineUiStates = isMobileViewport ? mobileLinePagination.pageItems : desktopPageLines'],
  ['Uitpakken controls', unpacking, 'desktopLinePageCount > 1 ? <Pagination'],
  ['Mobile page size', mobilePagination, 'export const MOBILE_PAGE_SIZE = 10'],
]) {
  assert.ok(source.includes(expected), label + ' ontbreekt')
}
const newlyCovered = [
  ['Stores', '../src/features/stores/StoresPage.jsx', ['visibleBatches.map(', 'visibleStores.map(', 'batchPageCount > 1 ? <Pagination', 'storePageCount > 1 ? <Pagination']],
  ['Authorization', '../src/features/settings/SettingsAuthorizationPage.jsx', ['visibleRows.map(', 'pageCount > 1 ? <Pagination']],
  ['Platform audit', '../src/features/platform/PlatformAuditPage.jsx', ['visibleItems.map(', 'pageCount > 1 ? <Pagination']],
  ['Platform logs', '../src/features/platform/PlatformLogsPage.jsx', ['visibleItems.map(', 'pageCount > 1 ? <Pagination']],
  // Platform users delegates sorting and paging to the canonical DataTable instead
  // of maintaining an independent visibleItems.slice + Pagination implementation.
  ['Platform sessions', '../src/features/platform/PlatformSessionsPage.jsx', ['visibleItems.map(', 'pageCount > 1 ? <Pagination']],
  ['Platform integrations', '../src/features/platform/PlatformIntegrationsPage.jsx', ['visibleItems.map(', 'pageCount > 1 ? <Pagination']],
  ['Platform flags', '../src/features/platform/PlatformFeatureFlagsPage.jsx', ['visibleItems.map(', 'pageCount > 1 ? <Pagination']],
  ['Household support', '../src/features/support/HouseholdSupportPage.jsx', ['visibleThreads.map(', 'threadPageCount > 1 ? <Pagination']],
  ['Platform support', '../src/features/support/PlatformSupportPage.jsx', ['visibleThreads.map(', 'threadPageCount > 1 ? <Pagination']],
]
for (const [label, path, expectations] of newlyCovered) {
  const source = readFileSync(new URL(path, import.meta.url), 'utf8')
  for (const expected of expectations) assert.ok(source.includes(expected), label + ': missing ' + expected)
}

const platformUsers = readFileSync(new URL('../src/features/platform/PlatformUsersPage.jsx', import.meta.url), 'utf8')
// Platform users must not silently lose pagination, row selection, or bulk actions
// when moving from bespoke cards to the reusable DataTable.
for (const marker of [
  '<DataTable',
  'dataTestId="platform-users-table"',
  'data={users}',
  'pageSize={8}',
  'pageState={page}',
  'onPageChange={setPage}',
  'renderRow={(user)',
  'onPageRowsChange={onPageRowsChange}',
  'onFilteredRowsChange={onFilteredRowsChange}',
  'paginationActions={<>',
  'getRowKey={(user) => user.user_id}',
  'selectedIds',
  'Alle rijen in de tabel',
  'Alle rijen op deze pagina',
]) assert.ok(platformUsers.includes(marker), 'Platform users DataTable pagination/selection: missing ' + marker)
assert.doesNotMatch(platformUsers, /visibleItems\.map\(/)

const dashboardDetail = readFileSync(new URL('../src/features/home/DashboardDetailPage.jsx', import.meta.url), 'utf8')
for (const expected of [
  'function useDashboardPagination(rows)',
  'const pageCount = Math.max(1, Math.ceil(rows.length / 10))',
  'rows.slice((currentPage - 1) * 10, currentPage * 10)',
  'visibleRows.map((receipt)',
  'visibleRows.map((group)',
  'visibleRows.map((article)',
  'visibleRows.map((item, index)',
  'pageCount > 1 ? <Pagination',
]) assert.ok(dashboardDetail.includes(expected), 'Dashboard detail: missing ' + expected)

const receiptsPage = readFileSync(new URL('../src/features/receipts/ReceiptsPage.jsx', import.meta.url), 'utf8')
for (const expected of [
  'const [selectedBatchesById, setSelectedBatchesById] = useState({})',
  '.map((id) => selectedBatchesById[id])',
  'const selected = selectedBatches',
  'const rows = selectedBatches',
  'else mobileVisibleItems.forEach((item) => { next[item.batch_id] = item })',
  'if (allVisibleSelected) visibleIds.forEach((id) => { delete next[id] })',
  'setSelectedBatchesById({})',
  'if (selectedBatches.length !== selectedBatchIds.length) return',
]) assert.ok(receiptsPage.includes(expected), 'Uitpakken cross-page selection: missing ' + expected)
assert.doesNotMatch(receiptsPage, /setSelectedBatchIds\(\(current\) => current\.filter\(\(id\) => visibleIds\.has\(id\)\)\)/)
assert.doesNotMatch(receiptsPage, /listItems\.filter\(\(item\) => selectedBatchIds\.includes\(item\.batch_id\)\)/)

// Existing Uitpakken lines must not trigger an unused historic-processing lookup.
const backend = readFileSync(new URL('../../backend/app/main.py', import.meta.url), 'utf8')
const syncStart = backend.indexOf('def sync_unpack_batch_lines_for_receipt(')
const syncEnd = backend.indexOf('def ensure_unpack_batch_for_receipt(', syncStart)
assert.ok(syncStart >= 0 && syncEnd > syncStart, 'Uitpakken synchronization function missing')
const syncBody = backend.slice(syncStart, syncEnd)
const existingBranch = syncBody.indexOf('if existing_line:')
const insertLookup = syncBody.indexOf('prior_processed = get_prior_processed_line_fact(')
const insertStatement = syncBody.indexOf('INSERT INTO purchase_import_lines (')
assert.ok(existingBranch >= 0 && insertLookup > existingBranch && insertStatement > insertLookup,
  'Prior processing lookup must occur only for newly imported lines')
assert.equal(syncBody.match(/prior_processed = get_prior_processed_line_fact\(/g)?.length, 1)

// List requests must not synchronize every existing receipt; detail requests still do.
const unpackStart = backend.indexOf('@app.get("/api/unpack-start-batches")')
const unpackEnd = backend.indexOf('@app.get("/api/receipts")', unpackStart)
const unpackList = backend.slice(unpackStart, unpackEnd)
assert.ok(unpackList.includes('batch_by_reference.get(receipt_reference)'))
assert.ok(unpackList.includes('if not batch_id:'))
assert.ok(unpackList.includes('batch_id = ensure_unpack_batch_for_receipt(conn, serialized)'))
assert.ok(!unpackList.includes('sync_unpack_batch_lines_for_receipt(conn,'))
const batchDetailStart = backend.indexOf('@app.get("/api/purchase-import-batches/{batch_id}")')
const batchDetail = backend.slice(batchDetailStart, batchDetailStart + 2400)
assert.ok(batchDetail.includes('sync_unpack_batch_lines_for_receipt(conn, batch_id, dict(receipt_header))'))

// Stale-while-revalidate contract for paginated UI: keep previously
// received rows visible until the next response has been committed.
const retainedRows = [
  ['../src/features/receipts/ReceiptsPage.jsx', 'listItems.length === 0 ?', 'aria-busy={isLoading}'],
  ['../src/features/receipts/KassaPage.jsx', 'listItems.length === 0 ?', 'pageInboxItems.map((item)'],
  ['../src/features/catalog/CatalogPage.jsx', 'items.length ? items.map((item)', 'DelayedTableLoadingOverlay'],
  ['../src/features/catalog/MobileCatalogPage.jsx', 'items.length > 0 ? (', 'aria-busy={isLoading}'],
  ['../src/features/platform/PlatformAuditPage.jsx', '!error && items.length > 0 ?', 'aria-busy={loading}'],
  ['../src/features/platform/PlatformLogsPage.jsx', '!error && items.length > 0 ?', 'aria-busy={loading}'],
  ['../src/features/platform/PlatformUsersPage.jsx', 'renderRow={(user)', 'setLoading(true)'],
  ['../src/features/platform/PlatformSessionsPage.jsx', 'visibleItems.map((session)', 'setLoading(true)'],
  ['../src/features/stores/StoresPage.jsx', 'batchItems.length === 0 ?', 'aria-busy={isLoading}'],
  ['../src/features/shopping/MobileShopping.jsx', '(list.items || []).length > 0 ?', 'aria-busy={loading}'],
  ['../src/features/kassa/MobileKassa.jsx', 'receiptsLoading && filteredReceipts.length === 0', 'aria-busy={receiptsLoading}'],
  ['../src/features/almostOut/MobileAlmostOut.jsx', 'filteredRows.length > 0 ?', 'aria-busy={isLoading}'],
  ['../src/pages/MobileVoorraad.jsx', 'filteredRows.length > 0 ?', 'aria-busy={isLoading}'],
  ['../src/features/almostOut/AlmostOutPage.jsx', 'filteredRows.length === 0 ?', 'visibleAlmostOutRows.map((row)'],
  ['../src/features/settings/SettingsArticleGroupsPage.jsx', 'filteredGroups.length === 0 ?', 'pageArticles.map((article)'],
  ['../src/features/settings/SettingsSpacesPage.jsx', 'filteredItems.length === 0 ?', 'pageItems.map((item)'],
  ['../src/features/settings/SettingsSublocationsPage.jsx', 'filteredItems.length === 0 ?', 'pageItems.map((item)'],
  ['../src/features/settings/SettingsAuthorizationPage.jsx', 'loading && overview.roles.length === 0', 'authorization-role-matrix'],
  ['../src/features/platform/PlatformIntegrationsPage.jsx', '!error ? visibleItems.map((item)', 'setLoading(true)'],
]
for (const [relative, renderGuard, loadingIndicator] of retainedRows) {
  const content = readFileSync(new URL(relative, import.meta.url), 'utf8')
  assert.ok(content.includes(renderGuard), `Rows not retained while fetching: ${relative}`)
  assert.ok(content.includes(loadingIndicator), `Loading feedback missing: ${relative}`)
}

// Coverage of nested detail lists and less frequently used management screens.
const longListSources = [
  ['../src/features/catalog/CatalogDetailPageV2.jsx', 'identityPagination.pageItems.map(', 'receiptPagination.pageItems.map('],
  ['../src/features/platform/PlatformAuthorizationsPage.jsx', 'visibleUsers.map(', 'pageCount > 1 ? <Pagination'],
  ['../src/features/platform/IpOwnerSuperusersPage.jsx', 'visibleUsers.map(', 'pageCount > 1 ? <Pagination'],
  ['../src/features/settings/SettingsMyHouseholdsPage.jsx', 'visibleHouseholds.map(', 'pageCount > 1 ? <Pagination'],
  ['../src/features/settings/SettingsHouseholdPage.jsx', 'visibleMembers.map(', 'visibleInvitations.map('],
]
for (const [relative, rows, pagination] of longListSources) {
  const source = readFileSync(new URL(relative, import.meta.url), 'utf8')
  assert.ok(source.includes(rows), `Missing paginated rows: ${relative}`)
  assert.ok(source.includes(pagination), `Missing paginator: ${relative}`)
}
const catalogDetail = readFileSync(new URL('../src/features/catalog/CatalogDetailPageV2.jsx', import.meta.url), 'utf8')
for (const pager of ['identityPagination', 'articlePagination', 'receiptPagination']) {
  assert.ok(catalogDetail.includes(`useMobilePagination(`))
  assert.ok(catalogDetail.includes(`<MobilePaginationControls {...${pager}}`))
  assert.ok(catalogDetail.includes(`page={${pager}.page}`))
}

// PR590 follow-up: central numeric pagination and first-screen UX.
const paginationUi = readFileSync(new URL('../src/ui/Pagination.jsx', import.meta.url), 'utf8')
assert.match(paginationUi, /\{currentPage\}/)
assert.doesNotMatch(paginationUi, /Pagina \{currentPage\} van \{totalPages\}/)
const loadingOverlay = readFileSync(new URL('../src/ui/DelayedTableLoadingOverlay.jsx', import.meta.url), 'utf8')
assert.doesNotMatch(loadingOverlay, /inhuis-loading-mark\.svg|table-loading-logo/)
const catalogPage = readFileSync(new URL('../src/features/catalog/CatalogPage.jsx', import.meta.url), 'utf8')
assert.match(catalogPage, /<Pagination page=\{currentPage\}/)
assert.doesNotMatch(catalogPage, />Eerste<|>Vorige<|>Volgende<|>Laatste</)
assert.match(catalogPage, /hasRequestedCatalogRef/)
const kassaPage = readFileSync(new URL('../src/features/receipts/KassaPage.jsx', import.meta.url), 'utf8')
assert.match(kassaPage, /height: '100%'/)
const shoppingPage = readFileSync(new URL('../src/features/shopping/ShoppingPage.jsx', import.meta.url), 'utf8')
assert.match(shoppingPage, /gridTemplateColumns: 'minmax\(0, 1fr\) auto', gap: 8, alignItems: 'end'/)
assert.doesNotMatch(shoppingPage, /paddingTop: '26px', alignSelf: 'start'/)
const almostOutPage = readFileSync(new URL('../src/features/almostOut/AlmostOutPage.jsx', import.meta.url), 'utf8')
const mobileAlmostOutPage = readFileSync(new URL('../src/features/almostOut/MobileAlmostOut.jsx', import.meta.url), 'utf8')
for (const [screen, source] of [['desktop', almostOutPage], ['mobiel', mobileAlmostOutPage]]) {
  assert.match(source, /toggleSelected|selectedIds/, screen)
  assert.match(source, /handleBulkAction\('export'\)/, screen)
  assert.match(source, /handleBulkAction\('hide'\)/, screen)
  assert.match(source, /handleBulkAction\('shopping'\)/, screen)
  assert.match(source, /handleBulkAction\('restore'\)/, screen)
}
// Legacy Externe databases was removed; pagination remains mandatory in ED2
// via the shared DataTable and explicit controlled page state.
const ed2Overview = readFileSync(new URL('../src/features/externalDatabases/ExternalDatabases2Page.jsx', import.meta.url), 'utf8')
assert.match(ed2Overview, /<DataTable/)
assert.match(ed2Overview, /dataTestId="external-databases-2-table"/)
assert.match(ed2Overview, /pageState=\{tablePage\}/)
assert.match(ed2Overview, /onPageChange=\{setTablePage\}/)
assert.match(ed2Overview, /onPageRowsChange=\{onPageRowsChange\}/)
assert.match(ed2Overview, /pageReady=\{!loading \|\| previewActive\}/)
assert.match(ed2Overview, /serverSide=\{previewActive\}/)
assert.doesNotMatch(ed2Overview, />Eerste<|>Vorige<|>Volgende<|>Laatste</)
const inventoryPage = readFileSync(new URL('../src/pages/Voorraad.jsx', import.meta.url), 'utf8')
assert.match(inventoryPage, /fetchDesktopInventoryPage\(paginationPage\)/)
assert.match(inventoryPage, /fetchArticleGroupOptions\(\)/)

// Regression: catalog page reads never launch a full write/backfill of all
// products, and unavailable receipt previews must not render as blank panels.
const catalogRouteSource = readFileSync(new URL('../../backend/app/api/catalog_routes.py', import.meta.url), 'utf8')
const listCatalogBody = catalogRouteSource.split('def list_catalog(', 2)[1]?.split('\ndef ', 1)[0] || ''
assert.ok(listCatalogBody, 'Catalog list route missing')
assert.doesNotMatch(listCatalogBody, /ensure_dutch_gpc_assignments\(/)
assert.match(listCatalogBody, /LIMIT :limit OFFSET :offset/)
assert.match(kassaPage, /previewState\.status === 'error' && previewState\.error/)
assert.match(kassaPage, /showFeedback\(\{ variant: 'error', message: previewState\.error \}\)/)
assert.doesNotMatch(kassaPage, /previewState\.error \|\| 'De originele kassabon kon niet worden geladen\.'/)
assert.match(kassaPage, /Van deze kassabon is geen ondersteund voorbeeld beschikbaar/)

const mobileCatalogSearch = readFileSync(new URL('../src/features/catalog/MobileCatalogPage.jsx', import.meta.url), 'utf8')
assert.match(mobileCatalogSearch, /params\.set\('search', query\.trim\(\)\)/)
assert.match(catalogRouteSource, /normalized_search =/)
assert.match(catalogRouteSource, /"gpc_brick_code", "gpc_brick_name"/)
const mobileInventoryPage = readFileSync(new URL('../src/pages/MobileVoorraad.jsx', import.meta.url), 'utf8')
// Mobile Voorraad no longer waits for a separate whole-household article-group
// request: the server projects complete household articles before page slicing
// and includes global filter options in its first-page response.
assert.match(mobileInventoryPage, /\/api\/voorraad\/mobile-page\?/)
assert.match(mobileInventoryPage, /page_size: '10'/)
assert.match(mobileInventoryPage, /groups: Array\.isArray\(data\.article_group_options\) \? data\.article_group_options : \[\]/)
assert.match(mobileInventoryPage, /setAllGroupOptions\(groups\)/)
assert.match(mobileInventoryPage, /setInventoryTotal\(total\)/)
assert.doesNotMatch(mobileInventoryPage, /groupPromise/)
assert.match(mobileInventoryPage, /setRows\(initialRows\)/)
const mobileHomePage = readFileSync(new URL('../src/features/home/MobileHomePage.jsx', import.meta.url), 'utf8')
assert.match(mobileHomePage, /huishoud-dashboard is alleen beschikbaar/)
assert.match(mobileHomePage, /pendingReceipts\.pending_downloads \?\? 0/)
// Bijna op: only a confirmed Shopping transfer may hide the source alert.
const almostOutBulk = readFileSync(new URL('../src/features/almostOut/almostOutBulk.js', import.meta.url), 'utf8')
const addToShopping = almostOutBulk.indexOf("await almostOutRequest('/api/shopping-list/items'")
const markTransferred = almostOutBulk.indexOf("await almostOutRequest('/api/households/' + id + '/almost-out/mark-in-shopping'")
assert.ok(addToShopping >= 0 && markTransferred > addToShopping, 'Do not hide Bijna op items before Shopping accepts them')
const backendMain = readFileSync(new URL('../../backend/app/main.py', import.meta.url), 'utf8')
assert.match(backendMain, /@app\.post\("\/api\/households\/\{household_id\}\/almost-out\/mark-in-shopping"\)/)
for (const [name, component, containerClose] of [
  ['desktop', almostOutPage, '</ScreenCard>'],
  ['mobile', mobileAlmostOutPage, 'aria-label="Overige Bijna op bulkacties"'],
]) {
  const restoreButton = component.indexOf('>Verwijderingen ongedaan maken</Button>')
  const panelEnd = component.lastIndexOf(containerClose)
  assert.ok(restoreButton > panelEnd, `The undo action must be below the table panel on ${name}`)
  if (name === 'mobile') {
    assert.ok(restoreButton < component.lastIndexOf('</main>'), 'Undo must remain in the scrollable mobile content above fixed navigation')
    assert.ok(restoreButton > component.indexOf('ariaLabel="Paginering Bijna op"'), 'Undo must follow the article pagination')
  }
  assert.ok(component.includes("action === 'shopping'"), `Refresh transferred rows on ${name}`)
  assert.ok(!component.includes('>Verborgen meldingen herstellen</Button>'), `Old undo label remains on ${name}`)
}

const voorraadFirstPage = readFileSync(new URL('../src/pages/Voorraad.jsx', import.meta.url), 'utf8')
assert.match(voorraadFirstPage, /fetchDesktopInventoryPage\(paginationPage\)/)
assert.match(voorraadFirstPage, /articleAssignmentsRef\.current = assignments/)
assert.match(voorraadFirstPage, /fetchDesktopPageClassifications\(sourceRows\)/)
assert.doesNotMatch(voorraadFirstPage, /const inventoryPromise = fetchInventoryRows\(\)/)

console.log('APP_WIDE_PAGINATION_CONTRACT_GREEN')


// Performance-eindcontrole: Overzicht mag bij een ongewijzigd scherm geen
// volledig bonartikeloverzicht ophalen voordat er een artikel is geselecteerd.
// Wisselen tussen Catalogusartikelen hergebruikt daarna dezelfde read-only snapshot.
const relationshipOverview = readFileSync(new URL('../src/features/externalDatabases/ArticleRelationshipOverview.jsx', import.meta.url), 'utf8')
const initialRelationshipLoad = relationshipOverview.slice(
  relationshipOverview.indexOf('  useEffect(() => {'),
  relationshipOverview.indexOf('  }, [reloadCount, showFeedback])') + '  }, [reloadCount, showFeedback])'.length,
)
assert.match(initialRelationshipLoad, /readJson\(SYNONYMS_API, controller\.signal\)/)
assert.doesNotMatch(initialRelationshipLoad, /readJson\(RECEIPTS_API/)
assert.match(relationshipOverview, /if \(!selectedId\) \{ setLoadingLinks\(false\)/)
assert.match(relationshipOverview, /if \(!cached\.promise\)/)
assert.match(relationshipOverview, /cached\.promise = readJson\(RECEIPTS_API\)/)
assert.match(relationshipOverview, /setReceipts\(Array\.isArray\(overview\.items\)/)
assert.match(relationshipOverview, /receiptOverviewRef\.current = \{[\s\S]*householdId: String\(readStoredAuthContext\(\)\?\.active_household_id \|\| ''\)/)
assert.match(relationshipOverview, /if \(cached\.householdId !== householdId\)/)

// Regressieanker voor de snelle eerste pagina van de grote schermen.
// De paginering mag niet uitsluitend client-side een volledige dataset inkorten.
const fastEntryScreens = [
  ['Kassa desktop', '../src/features/receipts/KassaPage.jsx',
    ['/api/kassa/receipts-page?', "page_size: '10'", 'initialize: false']],
  ['Kassa mobiel', '../src/features/kassa/MobileKassa.jsx',
    ['/api/kassa/receipts-page?', "page_size: '10'", 'initialize: false']],
  ['Uitpakken', '../src/features/receipts/ReceiptsPage.jsx',
    ['/api/unpack-start-batches?', "page_size: '10'"]],
  ['Voorraad desktop', '../src/pages/Voorraad.jsx',
    ['/api/voorraad/desktop-page?', "page_size: '10'"]],
  ['Voorraad mobiel', '../src/pages/MobileVoorraad.jsx',
    ['/api/voorraad/mobile-page?', 'page_size:']],
  ['Catalogus desktop', '../src/features/catalog/CatalogPage.jsx',
    ['const PAGE_SIZE = 10', 'limit: String(PAGE_SIZE)', 'offset: String((page - 1) * PAGE_SIZE)']],
  ['Catalogus mobiel', '../src/features/catalog/MobileCatalogPage.jsx',
    ['const PAGE_SIZE = 10', 'limit: String(PAGE_SIZE)', 'offset: String((page - 1) * PAGE_SIZE)']],
  ['Artikelbeheer Identificeren', '../src/features/externalDatabases/ExternalDatabases2Page.jsx',
    ['/api/external-databases/articles-preview?limit=10', 'partial.first_page_ready === true']],
  ['Artikelbeheer Classificeren', '../src/features/externalDatabases/CombinedClassificationWorkspace.jsx',
    ['const PAGE_SIZE = 8', '/api/cbs-classifications/workqueue-page?', 'workqueue-summary']],
]
for (const [label, path, markers] of fastEntryScreens) {
  const source = readFileSync(new URL(path, import.meta.url), 'utf8')
  for (const marker of markers) assert.ok(source.includes(marker), 'Performance-eindcontrole ' + label + ': ' + marker)
}
console.log('APP_WIDE_PERFORMANCE_FINAL_AUDIT_GREEN')
