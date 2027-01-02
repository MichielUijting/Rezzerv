import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const page = readFileSync(new URL('../src/pages/Voorraad.jsx', import.meta.url), 'utf8')
const endpoint = readFileSync(new URL('../../backend/app/api/inventory_desktop_pagination_routes.py', import.meta.url), 'utf8')
const router = readFileSync(new URL('../../backend/app/api/router.py', import.meta.url), 'utf8')

// The first screen must not block on the legacy full-stock/GPC projection.
assert.match(page, /fetchDesktopInventoryPage\(paginationPage\)/)
assert.match(page, /\/api\/voorraad\/desktop-page\?/)
assert.match(page, /page_size: '10'/)
assert.doesNotMatch(page, /const inventoryPromise = fetchInventoryRows\(\)/)
assert.match(page, /setServerTotal\(total\)/)
assert.match(page, /serverPaged \? serverTotal : filteredRows\.length/)
assert.match(page, /fetchDesktopPageClassifications\(sourceRows\)/)
assert.match(page, /setServerLoading\(false\)/)
assert.match(page, /const \[firstPageSettled, setFirstPageSettled\] = useState\(false\)/)
assert.match(page, /if \(!firstPageSettled\) return undefined/)
assert.match(page, /setFirstPageSettled\(true\)/)
assert.match(page, /\[firstPageSettled, showFeedback\]/)

// Sorting and filtering by Brick, family, quantity and location still require
// global rows rather than accidentally filtering just the visible ten.
assert.match(page, /const needsFullInventory =/)
assert.match(page, /if \(!serverPaged \|\| !needsFullInventory\) return undefined/)
assert.match(page, /fetchInventoryRows\(\)/)
assert.match(page, /setServerPaged\(false\)/)
assert.match(page, /visibleLocationColumns\(inventoryColumns, locationTrackingLevel\)/)
assert.match(page, /editableColumns\.map\(column =>/)
assert.match(page, /getValue=\{row => row\[column\.key\]\}/)
assert.match(page, /handleFilterChange\(column\.key, value\)/)
assert.match(page, /key: "brick"/)
assert.match(page, /key: "productfamilie"/)
assert.match(page, /colSpan=\{inventoryTableColumns\.length\}/)
assert.match(page, /reloadInventoryRows = async/)
// Full facet lookup does not block the first page and is reused for full-list filtering.
assert.match(page, /if \(!firstPageSettled \|\| !serverPaged\) return undefined/)
assert.match(page, /const readCompleteFilterRows = \(\) =>/)
assert.match(page, /rows=\{serverPaged \? completeFilterRows : sourceRows\}/)
assert.match(page, /if \(!completeFilterRequest\.current\)/)

// The SQL pages before loading the physical positions. Count and both queries
// must remain scoped to the authenticated household, with positive stock.
assert.match(endpoint, /@router\.get\("\/api\/voorraad\/desktop-page"\)/)
assert.match(endpoint, /@router\.post\("\/api\/voorraad\/desktop-page-classifications"\)/)
assert.match(endpoint, /require_household_context\(authorization\)/)
assert.match(endpoint, /active_household_id/)
assert.match(endpoint, /i\.household_id = :household_id/)
assert.match(endpoint, /COALESCE\(i\.aantal, 0\) > 0/)
assert.match(endpoint, /GROUP BY \{_DESKTOP_GROUP_KEY\}/)
assert.match(endpoint, /LIMIT :page_size OFFSET :offset/)
assert.match(endpoint, /bindparam\("group_keys", expanding=True\)/)
assert.match(endpoint, /dutch_gpc_by_household_article\(conn, household_id, ids\)/)
assert.match(router, /include_router\(inventory_desktop_pagination_router\)/)

// No temporary browser diagnostics or per-request timing reports ship in PR #698.
assert.doesNotMatch(page, /InventoryFirstLoadPanel|markInventoryFirstLoad|voorraadmeting/)
assert.doesNotMatch(endpoint, /desktop_inventory_page_ms|timings_ms|perf_counter/)


// Identical labels are not identities. Multiple locations of the same
// household article remain a complete group; unresolved positions are blocked.
const getFunction = (name, end) => page.slice(page.indexOf('function ' + name + '('), page.indexOf(end, page.indexOf('function ' + name + '(')))
const merge = new Function(
  getFunction('buildArticleDetailId', 'function buildLocalZeroVisibilityKey') +
  getFunction('mergeInventoryRows', 'async function fetchInventoryRows') +
  'return mergeInventoryRows'
)()
const idRows = merge([
  { id: 'one', household_article_id: 'a', artikel: 'Melk', aantal: 2, locatie: 'Keuken' },
  { id: 'two', household_article_id: 'b', artikel: 'Melk', aantal: 7 },
  { id: 'three', household_article_id: 'a', artikel: 'Andere snapshot', aantal: 3, locatie: 'Berging' },
  { id: 'orphan', artikel: 'Melk', aantal: 4 },
])
assert.equal(idRows.length, 3)
assert.equal(idRows.find(row => row.householdArticleId === 'a').aantal, 5)
assert.equal(idRows.find(row => row.householdArticleId === 'b').aantal, 7)
assert.equal(idRows.find(row => row.inventoryId === 'orphan').canOpenDetails, false)
assert.equal(idRows.find(row => row.inventoryId === 'orphan').canInlineEditAantal, false)

console.log('DESKTOP_VOORRAAD_FIRST_PAGE_CONTRACT_GREEN')

// Regression for the PO report: inserting Brick and Productfamilie must never
// hide Aantal instead of Sublocatie. Locationless erases no underlying data.
const { visibleLocationColumns, locationCapabilities, householdLocationTrackingLevel, purchaseLocationFields, locationLabelForLevel } = await import('../src/features/onboarding/locationTrackingPolicy.js')
const ordered = ['select', 'huishoudnaam', 'brick', 'productfamilie', 'aantal', 'locatie', 'sublocatie'].map(key => ({ key }))
assert.deepEqual(visibleLocationColumns(ordered, 'none').map(c => c.key), ['select', 'huishoudnaam', 'brick', 'productfamilie', 'aantal'])
assert.deepEqual(visibleLocationColumns(ordered, 'global').map(c => c.key), ['select', 'huishoudnaam', 'brick', 'productfamilie', 'aantal', 'locatie'])
assert.deepEqual(visibleLocationColumns(ordered, 'exact'), ordered)
assert.deepEqual(locationCapabilities('none'), { level: 'none', locationTrackingEnabled: false, sublocationTrackingEnabled: false })
assert.equal(householdLocationTrackingLevel({ product_configuration: { location_tracking_level: 'none' } }, { context_type: 'regular' }), 'none')
assert.deepEqual(purchaseLocationFields({ location: 'Keuken', sublocation: 'Kast' }, 'none', ['Kast']), { space_name: null, sublocation_name: null })
assert.deepEqual(purchaseLocationFields({ location: 'Keuken', sublocation: 'Kast' }, 'global', ['Kast']), { space_name: 'Keuken', sublocation_name: null })
assert.throws(() => purchaseLocationFields({ location: 'Keuken' }, 'exact', ['Kast']), /Sublocatie is verplicht/)
assert.equal(locationLabelForLevel('Keuken', 'Kast', 'global'), 'Keuken')
assert.equal(locationLabelForLevel('Keuken', 'Kast', 'none'), '—')
