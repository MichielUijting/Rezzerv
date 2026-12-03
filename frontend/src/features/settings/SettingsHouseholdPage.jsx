import { useEffect, useMemo, useState } from 'react'
import AppShell from '../../app/AppShell'
import Card from '../../ui/Card'
import Button from '../../ui/Button'
import Input from '../../ui/Input'
import Pagination from '../../ui/Pagination.jsx'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import {
  deleteHouseholdMember,
  fetchHouseholdMembers,
  updateHouseholdName,
} from './services/householdMembersService'
import {
  createHouseholdInvitation,
  renewHouseholdInvitationLink,
  fetchHouseholdInvitations,
  revokeHouseholdInvitation,
} from './services/householdInvitationsService'
import {
  fetchAuthorizationOverview,
  updateAuthorizationRole,
} from './services/authorizationMembershipService'
import { invitationLinkFromToken, invitationNetworkHint, normalizeInvitationOrigin } from './services/invitationLinkOrigin.js'
import './settingsHousehold.css'


// Only an administrator receives the one-time token after creation or renewal.
// Keep the URL in component state, never in persistent browser storage.
const INVITATION_ORIGIN_MISSING = 'Geen bereikbaar uitnodigingsadres ingesteld. Laat de Inhuis-beheerder Tailscale of het centrale uitnodigingsadres controleren.'

// Rich clipboard is optional: messaging apps may only accept plain URL text.
async function copyInvitationUrl(url) {
  if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
    try {
      const escaped = url.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
      await navigator.clipboard.write([new ClipboardItem({
        'text/plain': new Blob([url], { type: 'text/plain' }),
        'text/html': new Blob(['<a href="' + escaped + '">' + escaped + '</a>'], { type: 'text/html' }),
      })])
      return
    } catch {
      // Preserve the plain URL fallback when rich clipboard is unavailable.
    }
  }
  await navigator.clipboard.writeText(url)
}

const ROLE_LABELS = {
  'household.viewer': 'Gebruiker',
  'household.member': 'Gebruiker',
  'household.advanced_member': 'Beheerder',
  'household.admin': 'Beheerder',
  'household.owner': 'Beheerder',
}

const INVITATION_STATUS_LABELS = {
  pending: 'In afwachting',
  accepted: 'Geaccepteerd',
  expired: 'Verlopen',
  revoked: 'Ingetrokken',
}

const ASSIGNABLE_ROLE_KEYS = new Set(['household.member', 'household.admin'])

function displayRoleOptionLabel(role) {
  const label = ROLE_LABELS[role?.role_key] || role?.name || 'Onbekende rol'
  return ASSIGNABLE_ROLE_KEYS.has(role?.role_key) ? label : `${label} (bestaande rol)`
}

function payloadCanManageInvitations(payload) {
  const permissions = payload?.permissions
  if (permissions && Object.prototype.hasOwnProperty.call(permissions, 'members.manage')) {
    return Boolean(permissions['members.manage'])
  }
  return Boolean(payload?.is_household_admin)
}

function formatDateTime(value) {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return String(value)
  return new Intl.DateTimeFormat('nl-NL', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(parsed)
}

function ConfirmRemoveModal({ member, onConfirm, onCancel, busy }) {
  if (!member) return null
  return (
    <div className="rz-modal-backdrop" role="presentation">
      <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="household-remove-modal-title" data-testid="household-remove-modal">
        <h3 id="household-remove-modal-title" className="rz-modal-title">Gebruiker ontkoppelen</h3>
        <p className="rz-modal-text">Weet je zeker dat je <strong>{member.email}</strong> uit dit huishouden wilt verwijderen?</p>
        <div className="rz-modal-actions">
          <Button variant="secondary" onClick={onCancel} disabled={busy} data-testid="household-remove-cancel">Annuleren</Button>
          <Button onClick={onConfirm} disabled={busy} data-testid="household-remove-confirm">{busy ? 'Bezig…' : 'Ontkoppelen'}</Button>
        </div>
      </div>
    </div>
  )
}

function ConfirmInvitationRevokeModal({ invitation, onConfirm, onCancel, busy }) {
  if (!invitation) return null
  return (
    <div className="rz-modal-backdrop" role="presentation">
      <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="household-invitation-revoke-modal-title" data-testid="household-invitation-revoke-modal">
        <h3 id="household-invitation-revoke-modal-title" className="rz-modal-title">Uitnodiging intrekken</h3>
        <p className="rz-modal-text">Weet je zeker dat je de uitnodiging voor <strong>{invitation.invitee_email || 'de genodigde'}</strong> wilt intrekken?</p>
        <div className="rz-modal-actions">
          <Button variant="secondary" onClick={onCancel} disabled={busy} data-testid="household-invitation-revoke-cancel">Annuleren</Button>
          <Button onClick={onConfirm} disabled={busy} data-testid="household-invitation-revoke-confirm">{busy ? 'Bezig…' : 'Intrekken'}</Button>
        </div>
      </div>
    </div>
  )
}

export default function SettingsHouseholdPage() {
  const { showFeedback } = useAppFeedback()
  const [data, setData] = useState(null)
  const [authorization, setAuthorization] = useState({ members: [], roles: [] })
  const [invitations, setInvitations] = useState([])
  const [invitationOrigin, setInvitationOrigin] = useState('')
  const [memberPage, setMemberPage] = useState(1)
  const [invitationPage, setInvitationPage] = useState(1)
  const memberCount = data?.members?.length || 0
  const memberPageCount = Math.max(1, Math.ceil(memberCount / 10))
  const invitationPageCount = Math.max(1, Math.ceil(invitations.length / 10))
  const currentMemberPage = Math.min(memberPage, memberPageCount)
  const currentInvitationPage = Math.min(invitationPage, invitationPageCount)
  const visibleMembers = (data?.members || []).slice((currentMemberPage - 1) * 10, currentMemberPage * 10)
  const visibleInvitations = invitations.slice((currentInvitationPage - 1) * 10, currentInvitationPage * 10)
  useEffect(() => { if (memberPage > memberPageCount) setMemberPage(memberPageCount) }, [memberPage, memberPageCount])
  useEffect(() => { if (invitationPage > invitationPageCount) setInvitationPage(invitationPageCount) }, [invitationPage, invitationPageCount])
  const [newInvitationLink, setNewInvitationLink] = useState(null)
  const [isLoading, setIsLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [isInvitationSaving, setIsInvitationSaving] = useState(false)
  const [busyInvitationId, setBusyInvitationId] = useState(null)
  const [memberToRemove, setMemberToRemove] = useState(null)
  const [invitationToRevoke, setInvitationToRevoke] = useState(null)
  const [householdNameDraft, setHouseholdNameDraft] = useState('')

  const isAdmin = Boolean(data?.is_household_admin)
  const canManageInvitations = payloadCanManageInvitations(data)
  const householdSummary = useMemo(() => {
    if (!data) return 'Huishouden laden…'
    return `${data.household_name || 'Mijn huishouden'} · ${data.member_count || 0} gebruikers`
  }, [data])

  const authorizationByEmail = useMemo(() => new Map(
    authorization.members.map((member) => [String(member.email || '').toLowerCase(), member]),
  ), [authorization.members])

  function syncHouseholdName(payload) {
    const nextName = String(payload?.household_name || '').trim()
    if (!nextName) return
    try {
      window.localStorage.setItem('rezzerv_household_name', nextName)
      const rawContext = window.localStorage.getItem('rezzerv_auth_context')
      if (!rawContext) return
      const parsed = JSON.parse(rawContext)
      if (!parsed || typeof parsed !== 'object') return
      parsed.active_household_name = nextName
      window.localStorage.setItem('rezzerv_auth_context', JSON.stringify(parsed))
    } catch {}
  }

  function applyPayload(payload) {
    setData(payload)
    setHouseholdNameDraft(String(payload?.household_name || ''))
    syncHouseholdName(payload)
  }

  async function refreshAuthorization() {
    const payload = await fetchAuthorizationOverview()
    setAuthorization(payload)
    return payload
  }

  async function refreshInvitations() {
    const payload = await fetchHouseholdInvitations()
    setInvitations(Array.isArray(payload?.items) ? payload.items : [])
    setInvitationOrigin(normalizeInvitationOrigin(payload?.invitation_base_url))
    return payload
  }

  useEffect(() => {
    let active = true
    async function load() {
      setIsLoading(true)
      try {
        const householdPayload = await fetchHouseholdMembers()
        // Members need only the ordinary household overview, not the
        // administrator's membership-permission override projections.
        const authorizationPayload = householdPayload?.is_household_admin
          ? await fetchAuthorizationOverview()
          : { members: [], roles: [], permissions: [] }
        let invitationItems = []
        let origin = ''
        if (payloadCanManageInvitations(householdPayload)) {
          const invitationPayload = await fetchHouseholdInvitations()
          invitationItems = Array.isArray(invitationPayload?.items) ? invitationPayload.items : []
          origin = normalizeInvitationOrigin(invitationPayload?.invitation_base_url)
        }
        if (active) {
          applyPayload(householdPayload)
          setAuthorization(authorizationPayload)
          setInvitations(invitationItems)
          setInvitationOrigin(origin)
        }
      } catch (error) {
        if (active) showFeedback({ variant: 'error', title: 'Huishouden niet geladen', message: error?.message || 'De huishoudgegevens konden niet worden geladen.' })
      } finally {
        if (active) setIsLoading(false)
      }
    }
    load()
    return () => { active = false }
  }, [showFeedback])

  async function runMutation(task, successMessage, { refreshRoles = true } = {}) {
    setIsSaving(true)
    try {
      const payload = await task()
      if (payload?.members) applyPayload(payload)
      if (refreshRoles) await refreshAuthorization()
      showFeedback({ variant: 'success', message: successMessage })
      return true
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Wijziging niet opgeslagen', message: error?.message || 'De wijziging kon niet worden opgeslagen.' })
      return false
    } finally {
      setIsSaving(false)
    }
  }

  async function handleHouseholdNameSubmit(event) {
    event.preventDefault()
    if (!isAdmin) return
    await runMutation(() => updateHouseholdName({ name: householdNameDraft }), 'Huishoudnaam opgeslagen.', { refreshRoles: false })
  }

  async function handleCreateInvitation(event) {
    event.preventDefault()
    if (!canManageInvitations || isInvitationSaving) return
    setIsInvitationSaving(true)
    try {
      const current = await refreshInvitations()
      const origin = normalizeInvitationOrigin(current?.invitation_base_url)
      if (!origin) throw new Error(INVITATION_ORIGIN_MISSING)
      const payload = await createHouseholdInvitation()
      const url = invitationLinkFromToken(payload?.invitation_token, origin)
      if (!url) throw new Error('De uitnodigingslink is niet ontvangen.')
      setNewInvitationLink({ url, invitationId: String(payload?.invitation?.id || '') })
      try {
        await copyInvitationUrl(url)
        showFeedback({ variant: 'success', message: 'Uitnodigingslink gekopieerd.' })
      } catch {
        showFeedback({ variant: 'error', message: 'Kopiëren is niet toegestaan. Kopieer de getoonde link handmatig.' })
      }
      await refreshInvitations()
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Uitnodiging niet aangemaakt', message: error?.message || 'De uitnodiging kon niet worden aangemaakt.' })
    } finally {
      setIsInvitationSaving(false)
    }
  }

  async function handleRenewInvitationLink(invitation) {
    if (!invitationOrigin) {
      showFeedback({ variant: 'error', message: INVITATION_ORIGIN_MISSING })
      return
    }
    const invitationId = String(invitation?.id || '')
    if (!invitationId) return
    setBusyInvitationId(invitationId)
    try {
      const payload = await renewHouseholdInvitationLink(invitationId)
      const url = invitationLinkFromToken(payload?.invitation_token, invitationOrigin)
      if (!url) throw new Error('De nieuwe link is niet ontvangen. Probeer het opnieuw.')
      setNewInvitationLink({
        url,
        invitationId,
      })
      await refreshInvitations()
      try {
        await copyInvitationUrl(url)
        showFeedback({ variant: 'success', message: 'Nieuwe uitnodigingslink gekopieerd. De vorige link is niet meer geldig.' })
      } catch {
        showFeedback({ variant: 'error', message: 'Kopieer de getoonde nieuwe link handmatig.' })
      }
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Link niet vernieuwd', message: error?.message || 'De link kon niet worden vernieuwd.' })
    } finally {
      setBusyInvitationId(null)
    }
  }

  async function copyInvitationLink() {
    if (!newInvitationLink?.url) return
    try {
      await copyInvitationUrl(newInvitationLink.url)
      showFeedback({ variant: 'success', message: 'Uitnodigingslink gekopieerd. Deel deze alleen met de bedoelde ontvanger.' })
    } catch {
      showFeedback({ variant: 'error', message: 'Kopiëren is niet toegestaan in deze browser. Selecteer de link en kopieer deze zelf.' })
    }
  }

  async function shareInvitationLink() {
    if (!newInvitationLink?.url) return
    try {
      if (typeof navigator.share !== 'function') {
        await copyInvitationLink()
        return
      }
      await navigator.share({ url: newInvitationLink.url })
    } catch (error) {
      if (error?.name === 'AbortError') return
      showFeedback({ variant: 'error', message: 'Delen is niet gelukt. Gebruik Link kopiëren en plak de URL in je berichtenapp.' })
    }
  }

  async function confirmRevokeInvitation() {
    if (!invitationToRevoke?.id) return
    const currentInvitation = invitationToRevoke
    setBusyInvitationId(String(currentInvitation.id))
    try {
      await revokeHouseholdInvitation(currentInvitation.id)
      setNewInvitationLink((current) => current?.invitationId === String(currentInvitation.id) ? null : current)
      await refreshInvitations()
      setInvitationToRevoke(null)
      showFeedback({ variant: 'success', message: `Uitnodiging voor ${currentInvitation.invitee_email || 'de genodigde'} ingetrokken.` })
    } catch (error) {
      showFeedback({ variant: 'error', title: 'Uitnodiging niet ingetrokken', message: error?.message || 'De uitnodiging kon niet worden ingetrokken.' })
    } finally {
      setBusyInvitationId(null)
    }
  }

  async function handleRoleChange(member, roleKey) {
    if (!isAdmin) return
    const linkedAuthorization = authorizationByEmail.get(String(member.email || '').toLowerCase())
    if (!linkedAuthorization?.membership_id) {
      showFeedback({ variant: 'error', title: 'Rol niet gewijzigd', message: 'Het gekoppelde huishoudlid kon niet worden gevonden.' })
      return
    }
    await runMutation(
      () => updateAuthorizationRole(linkedAuthorization.membership_id, roleKey),
      `De rol van ${member.email} is gewijzigd naar ${ROLE_LABELS[roleKey] || 'de gekozen rol'}.`,
    )
  }

  async function confirmRemoveMember() {
    if (!isAdmin || !memberToRemove) return
    const currentMember = memberToRemove
    const ok = await runMutation(() => deleteHouseholdMember(currentMember.email), `${currentMember.email} is ontkoppeld van het huishouden.`)
    if (ok) setMemberToRemove(null)
  }

  return (
    <AppShell title="Instellingen" showExit={false}>
      <div data-testid="household-settings-page" className="rz-household-page">
        <Card>
          <div className="rz-household-layout">
            <div className="rz-household-header">
              <div>
                <h2 className="rz-household-title">Gebruikers &amp; rollen</h2>
                <p className="rz-household-subtitle">Beheer de naam, gekoppelde gebruikers, uitnodigingen en hun rol binnen het huishouden.</p>
                <p className="rz-household-summary">{householdSummary}</p>
                {!isLoading && !isAdmin ? <p className="rz-household-warning">Alleen een Beheerder kan de huishoudnaam, gebruikers en rollen wijzigen.</p> : null}
              </div>
            </div>

            {isLoading ? <div>Huishouden laden…</div> : (
              <>
                <section className="rz-household-name-section">
                  <div>
                    <h3 className="rz-household-section-title">Naam huishouden</h3>
                    <p className="rz-household-section-copy">Deze naam wordt gebruikt in de actieve huishoudcontext en in uitnodigingen.</p>
                  </div>
                  <form onSubmit={handleHouseholdNameSubmit} className="rz-form rz-household-name-form">
                    <div className="rz-household-form-field rz-household-form-field--wide">
                      <Input label="Huishoudnaam" value={householdNameDraft} onChange={(event) => setHouseholdNameDraft(event.target.value)} disabled={!isAdmin || isSaving} required maxLength={120} data-testid="household-name-input" />
                    </div>
                    {isAdmin ? <div className="rz-household-form-actions"><Button type="submit" disabled={isSaving || !String(householdNameDraft || '').trim() || String(householdNameDraft || '').trim() === String(data?.household_name || '').trim()} data-testid="household-name-save">Naam opslaan</Button></div> : null}
                  </form>
                </section>

                <section className="rz-household-form-section">
                  <div>
                    <h3 className="rz-household-section-title">Gekoppelde gebruikers</h3>
                    <p className="rz-household-section-copy">Kies hier de rol van iedere gebruiker. Bekijk de betekenis van de rollen via Autorisaties.</p>
                  </div>
                  <div className="rz-household-members-list">
                    {visibleMembers.map((member) => {
                      const linkedAuthorization = authorizationByEmail.get(String(member.email || '').toLowerCase())
                      const currentRoleKey = linkedAuthorization?.role_key || ''
                      const assignableRoles = authorization.roles.filter((role) => ASSIGNABLE_ROLE_KEYS.has(role.role_key))
                      const currentRole = authorization.roles.find((role) => role.role_key === currentRoleKey)
                        || (currentRoleKey ? { role_key: currentRoleKey, name: currentRoleKey } : null)
                      const roleOptions = currentRole && !ASSIGNABLE_ROLE_KEYS.has(currentRole.role_key)
                        ? [currentRole, ...assignableRoles]
                        : assignableRoles
                      return (
                        <div key={member.email} data-testid={`household-member-${member.email}`} className="rz-household-member-card">
                          <div className="rz-household-member-content">
                            <div className="rz-household-member-email">{member.email}</div>
                            <div className="rz-household-member-meta">{member.is_current_user ? 'Huidige gebruiker' : 'Gekoppelde gebruiker'}</div>
                          </div>
                          <div className="rz-household-member-actions">
                            <label className="rz-household-form-field" style={{ minWidth: '180px' }}>
                              <span className="rz-label">Rol</span>
                              {isAdmin ? (
                                <select
                                  className="rz-input rz-household-select"
                                  value={currentRoleKey}
                                  onChange={(event) => handleRoleChange(member, event.target.value)}
                                  disabled={isSaving || !linkedAuthorization}
                                  data-testid={`household-role-select-${member.email}`}
                                  aria-label={`Rol ${member.email}`}
                                >
                                  {roleOptions.map((role) => <option key={role.role_key} value={role.role_key}>{displayRoleOptionLabel(role)}</option>)}
                                </select>
                              ) : (
                                <span data-testid={`household-role-label-${member.email}`} className="rz-household-role-readonly">
                                  {String(member.display_role || '').toLowerCase() === 'admin' ? 'Beheerder' : 'Gebruiker'}
                                </span>
                              )}
                            </label>
                            {isAdmin ? <Button variant="secondary" onClick={() => setMemberToRemove(member)} disabled={isSaving || !member.can_remove} data-testid={`household-remove-${member.email}`}>Ontkoppelen</Button> : null}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                  {memberPageCount > 1 ? <Pagination page={currentMemberPage} pageCount={memberPageCount} onPageChange={setMemberPage} /> : null}
                </section>

                {canManageInvitations ? <section className="rz-household-form-section" data-testid="household-invitations-section">
                  <div>
                    <h3 className="rz-household-section-title">Gebruiker uitnodigen</h3>

                    {!canManageInvitations ? <p className="rz-household-warning rz-household-warning--subtle">Je hebt geen bevoegdheid om gebruikers uit te nodigen.</p> : null}
                  </div>
                  <form onSubmit={handleCreateInvitation} className="rz-form rz-household-invitation-form">
                    <div className="rz-household-form-actions">
                      <Button type="submit" disabled={!canManageInvitations || isInvitationSaving} data-testid="household-invitation-submit">
                        {isInvitationSaving ? 'Uitnodigen…' : 'Link aanmaken'}
                      </Button>
                    </div>
                  </form>
                  <p className="rz-household-section-copy">Plak de link in bijv. Signal of WhatsApp of gebruik Link delen.</p>
                  {canManageInvitations && !invitationOrigin ? <p className="rz-household-warning" data-testid="household-invitation-origin-warning">{INVITATION_ORIGIN_MISSING}</p> : null}
                  {canManageInvitations && invitationOrigin ? <p className="rz-household-section-copy" data-testid="household-invitation-network-hint">{invitationNetworkHint(invitationOrigin)}</p> : null}

                  {canManageInvitations && newInvitationLink ? (
                    <div className="rz-household-invitation-share" data-testid="household-invitation-share">
                      <p className="rz-household-section-copy">
                        Kopieer de link nu: na het verlaten van dit scherm is hij niet meer opvraagbaar.
                        Deel hem uitsluitend met de genodigde.
                      </p>
                      <Input
                        label="Uitnodigingslink"
                        value={newInvitationLink.url}
                        readOnly
                        onFocus={(event) => event.target.select()}
                        data-testid="household-invitation-link"
                      />
                      <a href={newInvitationLink.url} target="_blank" rel="noopener noreferrer" data-testid="household-invitation-hyperlink">Uitnodigingslink openen</a>
                      <Button type="button" onClick={copyInvitationLink} data-testid="household-invitation-copy-link">Link kopiëren</Button>
                      {typeof navigator.share === 'function' ? <Button type="button" onClick={shareInvitationLink} data-testid="household-invitation-share-link">Link delen</Button> : null}
                    </div>
                  ) : null}

                  {canManageInvitations ? (
                    <div className="rz-household-invitations-list" data-testid="household-invitations-list">
                      <h4 className="rz-household-invitations-title">Uitnodigingen</h4>
                      {invitations.length === 0 ? <p className="rz-household-section-copy">Er zijn nog geen uitnodigingen voor dit huishouden.</p> : null}
                      {visibleInvitations.map((invitation) => {
                        const lifecycleStatus = String(invitation.status || '')
                        const isPending = lifecycleStatus === 'pending'
                        const isBusy = String(busyInvitationId || '') === String(invitation.id || '')
                        return (
                          <div key={invitation.id} className="rz-household-invitation-card" data-testid={`household-invitation-${invitation.id}`}>
                            <div className="rz-household-invitation-content">
                              <div className="rz-household-member-email">{invitation.invitee_email || 'Uitnodigingslink'}</div>
                              <div className="rz-household-invitation-status-row">
                                <span className={`rz-household-status-badge rz-household-status-badge--${lifecycleStatus || 'unknown'}`} data-testid={`household-invitation-status-${invitation.id}`}>
                                  {INVITATION_STATUS_LABELS[lifecycleStatus] || lifecycleStatus || 'Onbekend'}
                                </span>
                              </div>
                              {invitation.expires_at && isPending ? <div className="rz-household-member-meta">Geldig tot {formatDateTime(invitation.expires_at)}</div> : null}
                            </div>
                            {isPending ? (
                              <div className="rz-household-member-actions">
                                <Button variant="secondary" onClick={() => handleRenewInvitationLink(invitation)} disabled={isBusy || !invitationOrigin} data-testid={`household-invitation-new-link-${invitation.id}`}>
                                  Nieuwe link
                                </Button>
                                <Button variant="secondary" onClick={() => setInvitationToRevoke(invitation)} disabled={isBusy} data-testid={`household-invitation-revoke-${invitation.id}`}>Intrekken</Button>
                              </div>
                            ) : null}
                          </div>
                        )
                      })}
                      {invitationPageCount > 1 ? <Pagination page={currentInvitationPage} pageCount={invitationPageCount} onPageChange={setInvitationPage} /> : null}
                    </div>
                  ) : null}
                </section> : null}
              </>
            )}
          </div>
        </Card>

        <ConfirmRemoveModal member={memberToRemove} onConfirm={confirmRemoveMember} onCancel={() => setMemberToRemove(null)} busy={isSaving} />
        <ConfirmInvitationRevokeModal invitation={invitationToRevoke} onConfirm={confirmRevokeInvitation} onCancel={() => setInvitationToRevoke(null)} busy={Boolean(busyInvitationId)} />
      </div>
    </AppShell>
  )
}
