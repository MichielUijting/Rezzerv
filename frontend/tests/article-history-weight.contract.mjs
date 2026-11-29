import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { mapLiveHistoryRows, getOriginalPurchaseWeight, getSourceMassDescription } from '../src/features/articles/lib/articleHistoryPresentation.js'

const event = (weight, type = 'purchase') => ({
  id: 'event-1', event_type: type, source: 'store_import', quantity: 1,
  old_quantity: 0, new_quantity: 1, note: 'store_import;provider=lidl;raw=champignons;source_mass=;purchase_weight=' + weight,
})
for (const weight of ['122 g', '0.35 kg', '1.25 kg']) {
  const [row] = mapLiveHistoryRows([event(weight)])
  assert.equal(getOriginalPurchaseWeight(row), weight)
  assert.equal(row.new_value, '1') // A complete party; not 122/350/1250 stock units.
}
assert.equal(getOriginalPurchaseWeight(mapLiveHistoryRows([event('122 g', 'consume')])[0]), null)
assert.equal(getOriginalPurchaseWeight({ ...event('122 g'), source: 'manual_inventory' }), null)
assert.equal(getOriginalPurchaseWeight({ ...event('122 g'), note: 'store_import;purchase_weight=122 g;injected;source_mass=;purchase_weight=' }), null)
assert.equal(getOriginalPurchaseWeight({ ...event('122 g'), note: 'store_import;source_mass=;purchase_weight=geen' }), null)
const detail = readFileSync(new URL('../src/features/articles/tabs/ArticleHistoryTab.jsx', import.meta.url), 'utf8')
const mobile = readFileSync(new URL('../src/features/articles/MobileArticlePage.jsx', import.meta.url), 'utf8')
assert.match(detail, /Oorspronkelijk aankoopgewicht/)
assert.match(detail, /getOriginalPurchaseWeight/)
assert.match(mobile, /ArticleHistoryTab/)
assert.match(mobile, /mobile-article-tab-history/)
console.log('PR732_ORIGINAL_WEIGHT_HISTORY_DESKTOP_MOBILE_GREEN')

const sourceMass = { ...event('122 g'), note: 'store_import;source_mass=1,224 kg;purchase_weight=' }
assert.equal(getSourceMassDescription(sourceMass), '1,224 kg')
assert.equal(getOriginalPurchaseWeight(sourceMass), null)
assert.equal(getSourceMassDescription({ ...sourceMass, event_type: 'consume' }), null)
assert.equal(getSourceMassDescription({ ...sourceMass, note: 'store_import;source_mass=onbekend;purchase_weight=' }), null)

// Raw user text mimicking metadata may not be accepted as a backend proof.
const forged = { ...event('122 g'), note: 'store_import;raw=foo;source_mass=;purchase_weight=122 g;source_mass=;purchase_weight=' }
assert.equal(getOriginalPurchaseWeight(forged), null)
assert.equal(getSourceMassDescription(forged), null)
