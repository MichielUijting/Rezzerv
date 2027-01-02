import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  buildHouseholdSettingsPayload,
  buildMobileArticleInventoryRows,
  buildShoppingListPayload,
  chooseMobileInventoryRow,
  filterPurchaseHistory,
  formatMobileLocation,
  isMobileArticleAlmostOut,
  isMobileArticleLocationTrackingEnabled,
} from '../src/features/articles/mobileArticleDetailModel.js'

const liveRows = [
  {
    id: 'inventory-a',
    household_article_id: 'article-1',
    artikel: 'Broccoli',
    aantal: 2,
    space_id: 'space-kitchen',
    sublocation_id: 'sublocation-cupboard',
    locatie: 'Keuken',
    sublocatie: 'Keukenkast',
    image_url: 'https://example.test/broccoli.jpg',
  },
  {
    id: 'inventory-b',
    household_article_id: 'article-1',
    artikel: 'Broccoli',
    aantal: 1,
    space_id: 'space-cellar',
    sublocation_id: 'sublocation-shelf',
    locatie: 'Kelder',
    sublocatie: 'Plank',
  },
  {
    id: 'inventory-same-name-other-id',
    household_article_id: 'article-2',
    artikel: 'Broccoli',
    aantal: 9,
  },
  {
    id: 'inventory-other',
    household_article_id: 'article-3',
    artikel: 'Kaas',
    aantal: 3,
  },
]

const rows = buildMobileArticleInventoryRows(liveRows, 'article-1', 'Broccoli')
assert.equal(rows.length, 2, 'stable household article id must exclude same-name rows with another id')
assert.equal(rows[0].quantity, 2)
assert.equal(rows[0].imageUrl, 'https://example.test/broccoli.jpg')
assert.equal(formatMobileLocation(rows[0]), 'Keuken / Keukenkast')
assert.equal(chooseMobileInventoryRow(rows, { default_sublocation_id: 'sublocation-shelf' })?.id, 'inventory-b')
assert.equal(chooseMobileInventoryRow(rows, { default_location_id: 'space-kitchen' })?.id, 'inventory-a')
assert.equal(isMobileArticleAlmostOut(2, 2), true)
assert.equal(isMobileArticleAlmostOut(3, 2), false)
assert.equal(isMobileArticleAlmostOut(0, null), false)

assert.equal(isMobileArticleLocationTrackingEnabled(
  { context_type: 'regular' },
  { product_configuration: { location_tracking_level: 'none' } },
), false)
assert.equal(isMobileArticleLocationTrackingEnabled(
  { context_type: 'regular' },
  { product_configuration: { location_tracking_level: 'exact' } },
), true)
assert.equal(isMobileArticleLocationTrackingEnabled(
  { context_type: 'system', active_household_id: '0', is_platform_superuser: true },
  null,
), true)

const legacyRows = buildMobileArticleInventoryRows([
  { id: 'legacy-broccoli', artikel: 'Broccoli', aantal: 1 },
  { id: 'legacy-cheese', artikel: 'Kaas', aantal: 1 },
], 'article::Broccoli', 'Broccoli')
assert.deepEqual(legacyRows.map((row) => row.id), ['legacy-broccoli'])

const settingsPayload = buildHouseholdSettingsPayload({
  min_stock: 2,
  ideal_stock: 4,
  favorite_store: 'Jumbo',
  average_price: 1.79,
  status: 'active',
  default_location_id: 'space-kitchen',
  default_sublocation_id: 'sublocation-cupboard',
  auto_restock: true,
  packaging_unit: 'stuk',
  packaging_quantity: 1,
  notes: 'Bij voorkeur biologisch',
}, 'AH')
assert.equal(settingsPayload.favorite_store, 'AH')
assert.equal(settingsPayload.min_stock, 2)
assert.equal(settingsPayload.default_location_id, 'space-kitchen')
assert.equal(settingsPayload.notes, 'Bij voorkeur biologisch')

const shoppingPayload = buildShoppingListPayload({
  article_name: 'Broccoli',
  article_group_name: 'Groente',
  product_type_name: 'Vers',
}, 'article-1')
assert.deepEqual(shoppingPayload, {
  article_name: 'Broccoli',
  article_group_name: 'Groente',
  product_type_name: 'Vers',
  source_type: 'household_article',
  source_id: 'article-1',
})

const purchaseHistory = filterPurchaseHistory([
  { id: '1', event_type: 'purchase' },
  { id: '2', event_type: 'manual_adjustment' },
  { id: '3', type: 'Aankoop' },
])
assert.deepEqual(purchaseHistory.map((item) => item.id), ['1', '3'])

const routerSource = readFileSync(new URL('../src/app/router/AppRouter.jsx', import.meta.url), 'utf8')
const responsiveSource = readFileSync(new URL('../src/features/articles/ArticlePageResponsive.jsx', import.meta.url), 'utf8')
const mobileSource = readFileSync(new URL('../src/features/articles/MobileArticlePage.jsx', import.meta.url), 'utf8')
const mobileCss = readFileSync(new URL('../src/features/articles/mobileArticleDetail.css', import.meta.url), 'utf8')

assert.match(routerSource, /import ArticlePageResponsive from '\.\.\/\.\.\/features\/articles\/ArticlePageResponsive\.jsx'/)
assert.match(routerSource, /path: '\/voorraad\/:articleId'.*<ArticlePageResponsive \/>/)
assert.match(responsiveSource, /useMobileAppViewport/)
assert.match(responsiveSource, /if \(isMobileViewport\)/)
assert.doesNotMatch(responsiveSource, /isMobileInventoryEligibleContext|isPlatformSuperuser|isHouseholdAdmin/)
assert.match(responsiveSource, /<MobileArticlePage locationTrackingLevel=\{level\} \/>/)
assert.match(responsiveSource, /<ArticlePage locationTrackingLevel=\{level\} \/>/)

assert.match(mobileSource, /data-testid="mobile-article-detail-page"/)
assert.match(mobileSource, /ArticleOverviewSubtabs/)
assert.match(mobileSource, /ArticleStockTab/)
assert.match(mobileSource, /ArticleLocationsTab/)
assert.match(mobileSource, /ArticleHistoryTab/)
assert.doesNotMatch(mobileSource, /ArticleAnalyticsSubtabs/)
assert.match(mobileSource, /tabs=\{detailTabs\}/)
assert.match(mobileSource, /\['Artikel', 'Huishouden', 'Identiteit', 'Productdata', 'Voorraad', 'Locaties', 'Historie'\]/)
assert.match(mobileSource, /activeSubtab=\{currentTab\}/)
assert.match(mobileSource, /showTabs=\{false\}/)
assert.match(mobileSource, /mobile-article-tab-article/)
assert.match(mobileSource, /mobile-article-tab-household/)
assert.match(mobileSource, /mobile-article-tab-identity/)
assert.match(mobileSource, /mobile-article-tab-productdata/)
assert.match(mobileSource, /mobile-article-tab-stock/)
assert.match(mobileSource, /mobile-article-tab-locations/)
assert.match(mobileSource, /mobile-article-tab-history/)
assert.match(mobileSource, /<ArticleHistoryTab\b/)
assert.doesNotMatch(mobileSource, /mobile-article-tab-analysis/)
assert.match(mobileSource, /<MobileModuleHeader title="Artikel in Voorraad" testId="mobile-article-header" \/>/)
assert.match(mobileSource, /CatalogArticleThumbnail/)
assert.doesNotMatch(mobileSource, /mobile-article-back-to-inventory|navigate\('\/voorraad'\)/)
assert.match(mobileSource, /<QuantityStepper/)
assert.match(mobileSource, /valueEditable=\{canDirectEditQuantity\}/)
assert.match(mobileSource, /isStableHouseholdArticleId\(normalizedId\)\s*\? `household_article_id=\$\{encodeURIComponent\(normalizedId\)\}&include_gpc=false&`\s*:\s*''/)
assert.match(mobileSource, /onValueCommit=\{setExactInventoryQuantity\}/)
assert.match(mobileSource, /await submitArticleQuantity\(normalizedQuantity, 'adjustment'/)
assert.match(mobileSource, /decreaseTestId="mobile-article-stock-minus"/)
assert.match(mobileSource, /increaseTestId="mobile-article-stock-plus"/)
assert.match(mobileSource, /data-testid="mobile-article-add-to-shopping-list"/)
assert.match(mobileSource, />Op boodschappenlijst</)
assert.match(mobileSource, /\/api\/shopping-list\/items/)
assert.match(mobileSource, /staat op de boodschappenlijst/)
assert.match(mobileSource, /locationTrackingEnabled\s*\?\s*\[/)
assert.match(responsiveSource, /useHouseholdLocationTracking\(\)/)
assert.match(mobileSource, /locationCapabilities\(locationTrackingLevel\)/)
assert.match(mobileSource, /direction > 0 \? 'adjustment' : 'consume'/)
assert.doesNotMatch(mobileSource, /Naar boodschappen|Naar inkooplijstje/i)
assert.doesNotMatch(mobileSource, /Verbruik registreren/i)
assert.doesNotMatch(mobileSource, />Voorraad aanpassen</)
assert.doesNotMatch(mobileSource, />Afboeken</)
assert.doesNotMatch(mobileSource, />\s*Opslaan(?:…)?\s*</)
assert.match(mobileSource, /useAppFeedback\(\)/)
assert.match(mobileSource, /showFeedback\(\{ variant: 'success'/)
assert.doesNotMatch(mobileSource, /setFeedback|rz-mobile-article-feedback|function MinusIcon|function PlusIcon/)
assert.match(mobileCss, /url\('\/inhuis-green-wallpaper\.svg'\)/)
assert.match(mobileCss, /background-color:\s*#EEF7F0/i)
assert.doesNotMatch(mobileCss, /inhuis-orange-wallpaper|backdrop-filter/i)
assert.match(mobileCss, /\.rz-mobile-article-card\s*\{[\s\S]*background:\s*#ffffff;[\s\S]*box-shadow:\s*none;/i)
assert.match(mobileCss, /\.rz-mobile-article-functional-tabs > \.rz-tabbar\s*\{[\s\S]*overflow-x:\s*auto;/)
assert.match(mobileCss, /\.rz-mobile-article-functional-tabs > \.rz-tabbar \.rz-tab\s*\{[\s\S]*border-radius:\s*999px/)
assert.match(mobileCss, /\.rz-mobile-article-functional-tabs > \.rz-tabbar \.rz-tab\.rz-tab-active\s*\{[\s\S]*background:\s*#edf5f3/)
assert.match(mobileCss, /\.rz-mobile-article-functional-card \.rz-article-subtabs > \.rz-tabbar\s*\{[\s\S]*display:\s*none/)
assert.match(mobileCss, /\.rz-mobile-article-functional-card \.rz-field-row\s*\{[\s\S]*grid-template-columns:\s*minmax\(0, 1fr\)/)
assert.doesNotMatch(mobileCss, /\.rz-mobile-article-back\s*\{/)

// Show the new value before the API completes, then reconcile or roll back.
assert.match(mobileSource, /setLiveRows\(\(current\) => current\.map/)
assert.match(mobileSource, /setLiveRows\(previousRows\)/)
assert.match(mobileSource, /data\?\.row_new_quantity/)
assert.doesNotMatch(mobileSource, /await refreshInventory\(\)/)
assert.doesNotMatch(mobileSource, /showSuccess\('Voorraad/)

// Wat Inhuis -> Waar Inhuis: bestaand voorraadartikel zonder locatie.
const stockTab = readFileSync(new URL('../src/features/articles/tabs/ArticleStockTab.jsx', import.meta.url), 'utf8')
const locationTab = readFileSync(new URL('../src/features/articles/tabs/ArticleLocationsTab.jsx', import.meta.url), 'utf8')
assert.match(stockTab, /row\.isUnassigned[\s\S]*Locatie toewijzen/)
assert.match(stockTab, /quantity: String\(row\.quantity\)/)
assert.match(stockTab, /max=\{String\(selectedAssignmentRow\.quantity\)\}/)
assert.match(locationTab, /defaultTransferRow = locationRows\.find\(\(row\) => row\.unassigned/)
assert.match(locationTab, /data-testid="article-location-action-transfer"[^\n]*Locatie toewijzen/)
assert.match(locationTab, /quantity: row\?\.aantal \|\| ''/)
assert.match(locationTab, /max=\{String\(transferMaxQuantity\)\}/)
assert.match(locationTab, /quantity > transferMaxQuantity/)
assert.doesNotMatch(mobileSource, /selectedStockHasNoLocation\(\)|warnMissingStockLocation/)
assert.match(mobileSource, /onValueCommit=\{setExactInventoryQuantity\}/)

console.log('MOBILE_VOORRAAD_DETAIL_CONTRACT_GREEN')
