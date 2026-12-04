import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { SETTINGS_TILES } from '../src/features/settings/settingsNavigation.js'

const householdSource = readFileSync(new URL('../src/features/settings/SettingsHouseholdPage.jsx', import.meta.url), 'utf8')
const authorizationSource = readFileSync(new URL('../src/features/settings/SettingsAuthorizationPage.jsx', import.meta.url), 'utf8')
const membershipServiceSource = readFileSync(new URL('../../backend/app/services/authorization_membership_service.py', import.meta.url), 'utf8')
const membershipRoutesSource = readFileSync(new URL('../../backend/app/api/authorization_membership_routes.py', import.meta.url), 'utf8')

function settingsTile(key) {
  const tile = SETTINGS_TILES.find((item) => item.key === key)
  assert.ok(tile, `Instelling ${key} moet in de canonical Settings metadata bestaan`)
  return tile
}

assert.equal(
  settingsTile('capabilities').permission,
  'household_settings.view',
  'Mogelijkheden moet voor reguliere leden leesbaar zijn zonder beheermachtiging',
)
assert.equal(
  settingsTile('store-import').permission,
  'household_settings.view',
  'Winkelimport gebruikt inzagerechten; wijzigen blijft afzonderlijk beschermd',
)
assert.notEqual(
  settingsTile('store-import').permission,
  'catalog.manage',
  'Winkelimport mag niet catalog.manage gebruiken',
)
assert.equal(
  settingsTile('article-groups').permission,
  'household_settings.view',
  'Artikelgroepen moet voor reguliere leden leesbaar zijn zonder beheerrechten',
)
assert.equal(
  settingsTile('household').permission,
  'household_settings.view',
  'Huishouden en rollen zijn leesbaar zonder beheermachtiging',
)
assert.equal(
  settingsTile('locations').permission,
  'household_settings.view',
  'Locaties moet voor reguliere leden leesbaar zijn zonder locaties te mogen wijzigen',
)
assert.equal(
  settingsTile('almost-out').permission,
  'household_settings.view',
  'Bijna-op-instellingen gebruiken inzagerechten; server bepaalt afzonderlijke schrijfrechten',
)
assert.notEqual(
  settingsTile('almost-out').permission,
  'almost_out.update',
  'Bijna-op-instellingen mogen niet almost_out.update gebruiken',
)

assert.match(
  householdSource,
  /const ASSIGNABLE_ROLE_KEYS = new Set\(\['household\.member', 'household\.admin'\]\)/,
  'De huishoudrolkeuze moet uitsluitend Gebruiker en Beheerder toewijsbaar maken',
)
for (const [roleKey, label] of [
  ['household.viewer', 'Gebruiker'],
  ['household.advanced_member', 'Beheerder'],
  ['household.owner', 'Beheerder'],
]) {
  assert.ok(householdSource.includes(`'${roleKey}': '${label}'`))
}

for (const [roleKey, label] of [
  ['household.member', 'Gebruiker'],
  ['household.admin', 'Beheerder'],
]) {
  assert.ok(authorizationSource.includes(`'${roleKey}': '${label}'`))
}
assert.doesNotMatch(authorizationSource, /'household\.owner'/)
assert.match(
  authorizationSource,
  /overview\.roles\.filter\(\(role\) => AUTHORIZATION_ROLE_KEYS\.has\(role\.role_key\)\)/,
  'Het autorisatieoverzicht moet uitsluitend canonieke rolprofielen tonen',
)
assert.doesNotMatch(authorizationSource, /'household\.viewer'/)
assert.doesNotMatch(authorizationSource, /'household\.advanced_member'/)
assert.match(householdSource, /\$\{label\} \(bestaande rol\)/)

const assignableRolesBlock = membershipServiceSource.match(/allowed_roles = \{([\s\S]*?)\n    \}/)?.[1] || ''
assert.match(assignableRolesBlock, /"household\.member"/)
assert.match(assignableRolesBlock, /"household\.admin"/)
assert.doesNotMatch(assignableRolesBlock, /"household\.frontteam"/)
assert.doesNotMatch(assignableRolesBlock, /household\.(viewer|advanced_member|owner|frontteam)/)

const canonicalRoleQuery = membershipRoutesSource.match(/SELECT role_key,([\s\S]*?)\n        """\)\)\.mappings\(\)\.all\(\)/)?.[1] || ''
for (const roleKey of [
  'household.member',
  'household.admin',
  'household.owner',
]) {
  assert.ok(canonicalRoleQuery.includes(`'${roleKey}'`))
}
assert.doesNotMatch(canonicalRoleQuery, /household\.(viewer|advanced_member|frontteam)/)

console.log('SETTINGS_ROLE_ALIGNMENT_CONTRACT_GREEN')