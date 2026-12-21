import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchPrivacyDataSharingSettings, updatePrivacyDataSharingSettings } from '../src/features/settings/services/privacyDataSharingService.js'
import { readFileSync } from 'node:fs'

const choices = {
  share_with_retailers: true,
  share_with_partners: false,
  allow_smart_features: true,
  allow_statistics: false,
  allow_personal_offers: false,
  allow_loyalty_import: true,
}

function fakeResponse(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
}

test('GET preserves every authoritative choice, without metadata', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/settings/privacy-data-sharing')
    assert.equal(options.credentials, 'include')
    return fakeResponse({ ...choices, user_email: 'test@example.test' })
  })
  assert.deepEqual(await fetchPrivacyDataSharingSettings(), choices)
})

test('GET rejects outage, malformed JSON, partial values and non-boolean choices', async (t) => {
  const cases = [
    fakeResponse({ detail: 'Tijdelijk niet beschikbaar' }, 503),
    new Response('not json', { status: 200 }),
    fakeResponse({ share_with_retailers: true }),
    fakeResponse({ ...choices, allow_statistics: 'false' }),
  ]
  t.mock.method(globalThis, 'fetch', async () => cases.shift())
  for (let i = 0; i < 4; i++) await assert.rejects(() => fetchPrivacyDataSharingSettings())
})

test('PUT never submits incomplete decisions and sends only the six choices', async (t) => {
  let calls = 0
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls += 1
    assert.equal(url, '/api/settings/privacy-data-sharing')
    assert.equal(options.method, 'PUT')
    assert.equal(options.credentials, 'include')
    assert.deepEqual(JSON.parse(options.body), choices)
    return fakeResponse({ ...choices, settings_message: 'Opgeslagen' })
  })
  await assert.rejects(() => updatePrivacyDataSharingSettings({ allow_statistics: false }))
  assert.equal(calls, 0)
  assert.deepEqual(await updatePrivacyDataSharingSettings({ ...choices, user_email: 'test@example.test' }), { settings: choices, message: 'Opgeslagen' })
  assert.equal(calls, 1)
})

test('PUT rejects apparent success without a complete confirmation', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => fakeResponse({ settings_message: 'Opgeslagen' }))
  await assert.rejects(() => updatePrivacyDataSharingSettings(choices))
})

test('screen has no client defaults or edit path without a confirmed load', () => {
  const source = readFileSync(new URL('../src/features/settings/SettingsPrivacyDataSharingPage.jsx', import.meta.url), 'utf8')
  const uiKeys = [...source.matchAll(/\{ key: '([a-z_]+)', title:/g)].map((match) => match[1])
  assert.deepEqual(uiKeys.sort(), Object.keys(choices).sort())
  assert.doesNotMatch(source, /DEFAULT_SETTINGS/)
  assert.match(source, /const \[settings, setSettings\] = useState\(null\)/)
  assert.match(source, /if \(!isDirty \|\| settings === null \|\| isSaving\) return false/)
  assert.match(source, /settings === null \? \([\s\S]*privacy-settings-retry[\s\S]*\) : \([\s\S]*checked=\{settings\[item\.key\]\}/)
})
