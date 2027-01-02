import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { householdLocationTrackingLevel, locationCapabilities } from '../src/features/onboarding/locationTrackingPolicy.js'

const articlePageUrl = new URL('../src/features/articles/ArticlePage.jsx', import.meta.url)
const source = await readFile(articlePageUrl, 'utf8')

assert.match(source, /TABS_WITH_LOCATIONS\s*=\s*\['Overzicht', 'Voorraad', 'Locaties', 'Historie', 'Analyse'\]/)
assert.match(source, /TABS_WITHOUT_LOCATIONS\s*=\s*\['Overzicht', 'Voorraad', 'Historie', 'Analyse'\]/)

const responsive = await readFile(new URL('../src/features/articles/ArticlePageResponsive.jsx', import.meta.url), 'utf8')
const hook = await readFile(new URL('../src/features/onboarding/useHouseholdLocationTracking.js', import.meta.url), 'utf8')
const mobile = await readFile(new URL('../src/features/articles/MobileArticlePage.jsx', import.meta.url), 'utf8')

assert.match(responsive, /const\s+\{\s*level\s*\}\s*=\s*useHouseholdLocationTracking\(\)/)
assert.match(responsive, /<ArticlePage locationTrackingLevel=\{level\}/)
assert.match(responsive, /<MobileArticlePage locationTrackingLevel=\{level\}/)
assert.match(hook, /fetchHouseholdOnboarding\(context,\s*\{\s*force:\s*true\s*\}\)/)
assert.match(hook, /householdLocationTrackingLevel\(onboarding, context\)/)
assert.match(mobile, /locationCapabilities\(locationTrackingLevel\)/)

const context = { context_type: 'regular' }
for (const primary_use_case of ['wat_inhuis', 'waar_inhuis']) {
  for (const level of ['none', 'global', 'exact']) {
    const actual = householdLocationTrackingLevel({
      primary_use_case,
      product_configuration: { primary_use_case, location_tracking_level: level },
    }, context)
    assert.equal(actual, level)
    assert.deepEqual(locationCapabilities(actual), {
      level,
      locationTrackingEnabled: level !== 'none',
      sublocationTrackingEnabled: level === 'exact',
    })
  }
}
assert.equal(householdLocationTrackingLevel(null, context), 'none')
assert.equal(householdLocationTrackingLevel({ product_configuration: { location_tracking_level: 'unknown' } }, context), 'none')
assert.equal(householdLocationTrackingLevel(null, { context_type: 'system' }), 'exact')
assert.doesNotMatch(
  source,
  /primaryUseCase\s*===\s*['"]waar_inhuis['"]\s*\?\s*TABS_WITH_LOCATIONS/,
  'primary_use_case mag de Locaties-tab niet meer autoriseren',
)
assert.match(
  source,
  /locationTrackingLevel\s*===\s*['"]none['"]\s*\?\s*TABS_WITHOUT_LOCATIONS\s*:\s*TABS_WITH_LOCATIONS/,
  'location_tracking_level=none moet de Locaties-tab fail-closed verbergen',
)
assert.match(
  source,
  /else if \(!tabs\.includes\(activeTab\)\)\s*\{\s*setActiveTab\(['"]Overzicht['"]\)/s,
  'Een reeds actieve Locaties-tab moet veilig terugvallen op Overzicht zodra locaties uitgaan',
)

console.log('PASS article_locations_tab_uses_product_configuration')
console.log('PASS location_tracking_none_hides_locations_tab')
console.log('PASS primary_use_case_no_longer_authorizes_locations_tab')
console.log('PASS stale_locations_tab_falls_back_to_overview')
console.log('F5_13_CONDITIONAL_LOCATIONS_TAB_GREEN')
