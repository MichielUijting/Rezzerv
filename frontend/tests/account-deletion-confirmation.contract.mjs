import test from 'node:test'
import assert from 'node:assert/strict'
import { requireAccountDeletionPreview, requireAccountDeletionConfirmation } from '../src/features/settings/services/accountDeletionConfirmation.js'
import { readFileSync } from 'node:fs'

test('only an authoritative deletion preview with valid counts permits confirmation', () => {
  const preview = { account_will_be_deleted: true, households_to_keep: 1, households_to_delete: 0 }
  assert.equal(requireAccountDeletionPreview(preview), preview)
  for (const invalid of [null, {}, { ...preview, account_will_be_deleted: false },
    { ...preview, households_to_keep: '1' }, { ...preview, households_to_delete: -1 },
    { ...preview, households_to_delete: 0.5 }]) {
    assert.throws(() => requireAccountDeletionPreview(invalid))
  }
})

test('a successful HTTP status without an explicit deletion confirmation is not success', () => {
  for (const invalid of [null, {}, { deleted: false }, { deleted: 'true' }]) {
    assert.throws(() => requireAccountDeletionConfirmation(invalid))
  }
  assert.doesNotThrow(() => requireAccountDeletionConfirmation({ deleted: true }))
})

test('the existing account panel validates preview and outcome before clearing the session', () => {
  const source = readFileSync(new URL('../src/features/settings/AccountDeletionPanel.jsx', import.meta.url), 'utf8')
  assert.match(source, /const confirmedPreview = requireAccountDeletionPreview\(payload\)/)
  assert.match(source, /requireAccountDeletionConfirmation\(payload\)[\s\S]*setPreview\(null\)[\s\S]*throw reason[\s\S]*clearAuthSession\(/)
  assert.match(source, /disabled=\{!preview \|\| busy \|\| !password \|\| confirmation !== CONFIRMATION\}/)
})
