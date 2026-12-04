import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'

const settingsRoot = path.resolve(process.cwd(), 'src/features/settings')
const pageSource = fs.readFileSync(path.join(settingsRoot, 'SettingsHouseholdPage.jsx'), 'utf8')
const memberServiceSource = fs.readFileSync(path.join(settingsRoot, 'services/householdMembersService.js'), 'utf8')
const invitationServiceSource = fs.readFileSync(path.join(settingsRoot, 'services/householdInvitationsService.js'), 'utf8')
const invitationLinkSource = fs.readFileSync(path.join(settingsRoot, 'services/invitationLinkOrigin.js'), 'utf8')

const checks = [
  ['users_roles_heading', pageSource.includes('Gebruikers &amp; rollen')],
  ['invitation_heading', pageSource.includes('Gebruiker uitnodigen')],
  ['account_email_copy', !pageSource.includes('household-invitation-email-input') && pageSource.includes('Plak de link in bijv. Signal of WhatsApp.') && !pageSource.includes('Plak de link in bijv. Signal of WhatsApp of gebruik Link delen.')],
  ['invitation_submit', pageSource.includes('Link aanmaken')],
  ['pending_label', pageSource.includes("pending: 'In afwachting'")],
  ['accepted_label', pageSource.includes("accepted: 'Geaccepteerd'")],
  ['expired_label', pageSource.includes("expired: 'Verlopen'")],
  ['revoked_label', pageSource.includes("revoked: 'Ingetrokken'")],
  ['renew_link_action', pageSource.includes('Nieuwe link') && !pageSource.includes('Opnieuw versturen')],
  ['revoke_action', pageSource.includes('Intrekken')],
  ['link_only_copy', pageSource.includes('copyInvitationUrl(newInvitationLink.url)') && pageSource.includes("from './services/invitationLinkOrigin.js'") && invitationLinkSource.includes('navigator.clipboard.writeText(url)') && invitationLinkSource.includes("'text/html'") && pageSource.includes('Uitnodigingslink gekopieerd.') && invitationServiceSource.includes('JSON.stringify({ link_only: true })')],
  ['configured_invitation_origin', pageSource.includes('invitationPayload?.invitation_base_url') && !pageSource.includes('window.location.origin')],
  ['missing_origin_blocks_token_not_retry', pageSource.includes('!canManageInvitations || isInvitationSaving') && pageSource.includes('if (!origin) throw new Error(INVITATION_ORIGIN_MISSING)') && pageSource.includes('isBusy || !invitationOrigin')],
  ['uses_invitation_service', pageSource.includes("from './services/householdInvitationsService'")],
  ['no_old_create_member_import', !pageSource.includes('createHouseholdMember')],
  ['no_old_heading', !pageSource.includes('Nieuw huishoudlid koppelen')],
  ['no_old_submit', !pageSource.includes('Lid koppelen')],
  ['no_password_input', !pageSource.includes('household-member-password-input') && !pageSource.includes('label="Wachtwoord"')],
  ['member_service_has_no_create_post', !memberServiceSource.includes('createHouseholdMember') && !memberServiceSource.includes("method: 'POST'")],
  ['invitation_create_endpoint', invitationServiceSource.includes("fetchJsonWithAuth('/api/household/invitations'") && invitationServiceSource.includes("method: 'POST'")],
  ['invitation_list_endpoint', invitationServiceSource.includes('fetchHouseholdInvitations')],
  ['invitation_renew_endpoint', invitationServiceSource.includes('/new-link') && invitationServiceSource.includes('link_only: true')],
  ['invitation_revoke_endpoint', invitationServiceSource.includes('/revoke')],
]

const failed = checks.filter(([, ok]) => !ok)
for (const [name, ok] of checks) {
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}`)
}

if (failed.length > 0) {
  console.error(`RESULT ${checks.length - failed.length}/${checks.length} checks passed`)
  process.exit(1)
}

console.log(`RESULT ${checks.length}/${checks.length} checks passed`)
console.log('HOUSEHOLD_INVITATION_UI_CONTRACT_GREEN')
