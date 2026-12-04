import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  buildMobileAlmostOutRows,
  formatAlmostOutQuantity,
} from '../src/features/almostOut/mobileAlmostOutModel.js'

const rows = buildMobileAlmostOutRows([
  {
    household_article_id: 'article-1',
    household_article_name: 'Halfvolle melk',
    product_name: 'Melk halfvol',
    image_url: 'https://images.example.test/melk.jpg',
    gpc_brick_name: 'Melk',
    gpc_class_name: 'Zuivel',
    gpc_family_name: 'Melkproducten',
    current_quantity: 1,
    min_stock: 2,
    ideal_stock: 4,
    amount_to_buy: 3,
    packaging_quantity: 1,
    packaging_unit: 'liter',
    primary_location: {
      space_name: 'Keuken',
      sublocation_name: 'Koelkast',
    },
  },
])

assert.equal(rows.length, 1)
assert.equal(rows[0].detailId, 'article-1')
assert.equal(rows[0].householdName, 'Halfvolle melk')
assert.equal(rows[0].productName, 'Melk halfvol')
assert.equal(rows[0].imageUrl, 'https://images.example.test/melk.jpg')
assert.equal(rows[0].gpcBrickName, 'Melk')
assert.equal(rows[0].gpcClassName, 'Zuivel')
assert.equal(rows[0].gpcFamilyName, 'Melkproducten')
assert.equal(rows[0].currentQuantity, 1)
assert.equal(rows[0].minStock, 2)
assert.equal(rows[0].idealStock, 4)
assert.equal(rows[0].amountToBuy, 3)
assert.equal(rows[0].packaging, '1 liter')
assert.equal(rows[0].location, 'Keuken / Koelkast')
const missingPhotoRows = buildMobileAlmostOutRows([{
  household_article_id: 'article-without-link',
  household_article_name: 'Goudsalami',
  product_name: 'Goudsalami',
  image_url: '',
  photo_missing_reason: 'Geen bevestigde Cataloguskoppeling',
}])
assert.equal(missingPhotoRows[0].photoMissingReason, 'Geen bevestigde Cataloguskoppeling')
assert.equal(missingPhotoRows[0].detailId, 'article-without-link')
assert.equal(formatAlmostOutQuantity(2.5), '2.5')

const routerSource = readFileSync(new URL('../src/app/router/AppRouter.jsx', import.meta.url), 'utf8')
const responsiveSource = readFileSync(new URL('../src/features/almostOut/AlmostOutResponsive.jsx', import.meta.url), 'utf8')
const mobileSource = readFileSync(new URL('../src/features/almostOut/MobileAlmostOut.jsx', import.meta.url), 'utf8')

assert.match(routerSource, /import AlmostOutResponsive from '\.\.\/\.\.\/features\/almostOut\/AlmostOutResponsive\.jsx'/)
assert.match(routerSource, /path: '\/bijna-op'.*<AlmostOutResponsive \/>/)

assert.match(responsiveSource, /useMobileAppViewport/)
assert.match(responsiveSource, /if \(isMobileViewport\)/)
assert.doesNotMatch(responsiveSource, /isMobileInventoryEligibleContext|isPlatformSuperuser|isHouseholdAdmin/)
assert.match(responsiveSource, /fetchHouseholdOnboarding\(context, \{ force: true \}\)/)
assert.match(responsiveSource, /product_configuration\?\.location_tracking_level/)
assert.match(responsiveSource, /<MobileAlmostOut locationTrackingEnabled=\{locationTrackingEnabled\} \/>/)
assert.match(responsiveSource, /<AlmostOutPage locationTrackingEnabled=\{locationTrackingEnabled\} \/>/)

assert.match(mobileSource, /data-testid="mobile-almost-out-page"/)
assert.match(mobileSource, /\.\.\/\.\.\/pages\/mobileVoorraad\.css/)
assert.match(mobileSource, /\/api\/households\/\$\{encodeURIComponent\(householdId\)\}\/almost-out/)
assert.match(mobileSource, /Zoek artikel, product of locatie/)
assert.match(mobileSource, /Te kopen hoog–laag/)
assert.match(mobileSource, /Huidig laag–hoog/)
assert.match(mobileSource, /data-testid="mobile-almost-out-location-filter"/)
assert.match(mobileSource, /MobileArticleRow/)
assert.match(mobileSource, /imageUrl=\{row\.imageUrl\}/)
assert.doesNotMatch(mobileSource, /Alles naar Winkelen/i)
assert.doesNotMatch(mobileSource, /Naar Winkelen/i)


const selectToolbar = mobileSource.indexOf('aria-label="Bijna op selectie"')
const listView = mobileSource.indexOf('aria-label="Bijna-op-artikelen"')
const actionPanel = mobileSource.indexOf('aria-label="Overige Bijna op bulkacties"')
const moveAction = mobileSource.indexOf('>Naar Boodschappenlijst</Button>', actionPanel)
const deleteAction = mobileSource.indexOf('>Verwijderen</Button>', actionPanel)
assert.ok(selectToolbar > 0 && listView > selectToolbar, 'Selectie moet boven de lijst staan')
assert.match(mobileSource.slice(selectToolbar - 75, selectToolbar), /className="rz-article-selection-toolbar"/) // normalized top-right
assert.match(mobileSource.slice(selectToolbar, listView), /Deze pagina[\s\S]*Alle artikelen/)
assert.match(mobileSource.slice(actionPanel - 115, actionPanel), /rz-article-export-actions/) // normalized bottom-right
assert.ok(actionPanel > listView && moveAction > actionPanel && deleteAction > moveAction, 'Verwijderen moet rechts van Naar Boodschappenlijst in het onderste actiepaneel staan')
assert.ok(!mobileSource.slice(selectToolbar, listView).includes('>Verwijderen</Button>'), 'Verwijderen mag niet in de bovenste selectieregel staan')
assert.match(mobileSource, /Verwijderingen ongedaan maken/)
const desktopSource = readFileSync(new URL('../src/features/almostOut/AlmostOutPage.jsx', import.meta.url), 'utf8')
const horizonSource = readFileSync(new URL('../src/features/almostOut/AlmostOutPredictionTerm.jsx', import.meta.url), 'utf8')
const settingsSource = readFileSync(new URL('../src/features/settings/SettingsAlmostOutPage.jsx', import.meta.url), 'utf8')
assert.match(desktopSource, /photoMissingReason: String\(item\?\.photo_missing_reason/)
assert.match(desktopSource, /<AlmostOutPredictionTerm onSaved=/)
assert.match(mobileSource, /<AlmostOutPredictionTerm onSaved=\{reload\}/)
assert.match(settingsSource, /label="Voorspeltermijn \(dagen\)"/)
assert.doesNotMatch(settingsSource, /Extra voorspeltermijn \(dagen\)/)
assert.match(horizonSource, /Voorspeltermijn:<\/strong>/)
assert.match(horizonSource, /canEditPredictionDays/)
assert.match(horizonSource, /fetchAlmostOutSettings\(\)/)
assert.match(horizonSource, /savePredictionTerm\(days\)/)
assert.match(horizonSource, /onSaved\?\.\(\)/)

const presentationCss = readFileSync(new URL('../src/features/almostOut/almostOutCatalogPresentation.css', import.meta.url), 'utf8')
assert.match(desktopSource, /className="rz-almost-out-article-name"/)
const sharedRow = readFileSync(new URL('../src/ui/MobileArticleRow.jsx', import.meta.url), 'utf8')
const stockCss = readFileSync(new URL('../src/pages/mobileVoorraad.css', import.meta.url), 'utf8')
assert.match(sharedRow, /rz-mobile-inventory-card-title/)
assert.match(stockCss, /\.rz-mobile-inventory-card-title\s*\{[^}]*font-weight: 400;/)
assert.match(mobileSource, /import '\.\/almostOutCatalogPresentation\.css'/)
assert.match(presentationCss, /\.rz-stock-table \.rz-almost-out-article-name,\s*\.rz-mobile-inventory-card \.rz-almost-out-article-name\s*\{\s*font-weight: 400;/)

const detailSource = readFileSync(new URL('../src/features/almostOut/AlmostOutDetailOverlay.jsx', import.meta.url), 'utf8')
assert.match(detailSource, /role="dialog"/)
assert.match(detailSource, /row\.photoMissingReason/)
assert.match(detailSource, /row\.amountToBuy/)
assert.match(detailSource, /row\.predictedDepletionDate/)
for (const source of [desktopSource, mobileSource]) {
  assert.match(source, /<AlmostOutDetailOverlay row=\{detailRow\}/)
  assert.match(source, /zoomEnabled=\{false\}/)
  assert.match(source, /(?:onClick|onActivate)=\{\(\) => setDetailRow\(row\)\}/)
}
assert.doesNotMatch(mobileSource.slice(listView, actionPanel), /row\.(amountToBuy|currentQuantity|minStock|idealStock|photoMissingReason)/)
assert.match(desktopSource, /colSpan=\{2\}/)
console.log('MOBILE_ALMOST_OUT_CONTRACT_GREEN')


// PR #740: page-only selection must never select rows from subsequent pages.
const inventoryPage = readFileSync(new URL('../src/pages/MobileVoorraad.jsx', import.meta.url), 'utf8')
assert.match(inventoryPage, /checked=\{selection\.allSelected\(inventoryPagination\.pageItems\)\}/)
assert.match(inventoryPage, /toggleStockRows\(inventoryPagination\.pageItems, event\.target\.checked\)/)
assert.doesNotMatch(inventoryPage, /toggleStockRows\(filteredRows, event\.target\.checked\)/)
const stockDesktop = readFileSync(new URL('../src/pages/Voorraad.jsx', import.meta.url), 'utf8')
const almostOutDesktop = readFileSync(new URL('../src/features/almostOut/AlmostOutPage.jsx', import.meta.url), 'utf8')
const shoppingDesktop = readFileSync(new URL('../src/features/shopping/ShoppingPage.jsx', import.meta.url), 'utf8')
for (const page of [stockDesktop, almostOutDesktop, shoppingDesktop]) {
  assert.match(page, /Alle rijen in de tabel/)
}
assert.doesNotMatch(almostOutDesktop, /Math\.random\(\)/)
