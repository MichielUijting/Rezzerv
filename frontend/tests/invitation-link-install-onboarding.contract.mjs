import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8')
const settings = read('src/features/settings/SettingsHouseholdPage.jsx')
const service = read('src/features/settings/services/householdInvitationsService.js')
const acceptance = read('src/features/auth/InvitationAcceptancePage.jsx')
const installer = read('src/features/auth/InvitationInstallOptions.jsx')

assert.match(settings, /household-invitation-copy-link/)
assert.match(settings, /household-invitation-new-link-/)
assert.match(settings, /readOnly/)
assert.match(settings, /navigator\.clipboard\.writeText/)
assert.match(settings, /setNewInvitationLink\(\(current\) => current\?\.invitationId === String\(currentInvitation\.id\) \? null/)
assert.match(service, /\/new-link/)
assert.match(service, /link_only: true/)
assert.doesNotMatch(settings, /Opnieuw versturen|Uitnodiging versturen/)
assert.match(acceptance, /invitation-household-readonly/)
assert.match(acceptance, /value=\{preview\.household_name\}/)
assert.match(acceptance, /readOnly/)
assert.match(acceptance, /InvitationInstallOptions/)
assert.doesNotMatch(acceptance, /household_name:\s*\w/)
assert.match(installer, /beforeinstallprompt/)
assert.match(installer, /appinstalled/)
assert.match(installer, /event\.prompt\(\)/)
assert.match(installer, /window\.matchMedia/)
assert.match(installer, /De toekomstige native iOS-app is nog niet beschikbaar/)
console.log('INVITATION_LINK_INSTALL_ONBOARDING_CONTRACT_GREEN')
