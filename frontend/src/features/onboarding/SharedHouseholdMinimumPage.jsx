import { useEffect, useState } from 'react'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import Card from '../../ui/Card.jsx'
import Button from '../../ui/Button.jsx'
import Input from '../../ui/Input.jsx'
import {
  createHouseholdInvitation,
  fetchHouseholdInvitations,
  revokeHouseholdInvitation,
} from '../settings/services/householdInvitationsService.js'
import { copyInvitationUrl, invitationLinkFromToken, normalizeInvitationOrigin } from '../settings/services/invitationLinkOrigin.js'
import { ChoiceSummary, RadioChoices } from './OnboardingChoiceControls.jsx'

export default function SharedHouseholdMinimumPage({
  initialHouseholdName = '',
  primaryUseCaseTitle = '',
  previousChoices = [],
  onSubmit,
  saving = false,
  error = '',
}) {
  const [householdName, setHouseholdName] = useState(String(initialHouseholdName || ''))
  const [usageMode, setUsageMode] = useState('')
  const [newInvitationLink, setNewInvitationLink] = useState(null)
  const [inviteSaving, setInviteSaving] = useState(false)
  const [inviteMessage, setInviteMessage] = useState('')
  const [inviteError, setInviteError] = useState('')
  const [finishError, setFinishError] = useState('')
  const { showFeedback } = useAppFeedback()
  useEffect(() => { if (inviteMessage) showFeedback({ variant: 'success', message: inviteMessage }) }, [inviteMessage, showFeedback])
  useEffect(() => { if (inviteError) showFeedback({ variant: 'error', message: inviteError }) }, [inviteError, showFeedback])
  useEffect(() => { if (finishError) showFeedback({ variant: 'error', message: finishError }) }, [finishError, showFeedback])
  useEffect(() => { if (error) showFeedback({ variant: 'error', message: error }) }, [error, showFeedback])
  const [onboardingInvitations, setOnboardingInvitations] = useState([])

  const canInvite = usageMode === 'together' && !inviteSaving

  async function changeUsageMode(nextMode) {
    if (nextMode === usageMode || inviteSaving) return
    setInviteError('')
    setFinishError('')

    if (nextMode === 'alone' && onboardingInvitations.length) {
      setInviteSaving(true)
      try {
        for (const invitation of onboardingInvitations) {
          await revokeHouseholdInvitation(invitation.id)
        }
        setOnboardingInvitations([])
        setInviteMessage('')
        setNewInvitationLink(null)
      } catch (err) {
        setInviteError(
          err?.message
          || 'De eerder aangemaakte uitnodigingslink kon niet worden ingetrokken. Samen blijft daarom geselecteerd.',
        )
        return
      } finally {
        setInviteSaving(false)
      }
    }

    setUsageMode(nextMode)
    if (nextMode !== 'together') setInviteMessage('')
  }

  async function sendInvitation(event) {
    event.preventDefault()
    if (!canInvite) return
    setInviteSaving(true)
    setInviteError('')
    setInviteMessage('')
    try {
      // Reuse the same origin and link-only service as household Settings.
      // Never derive a shareable origin from localhost/browser location.
      const current = await fetchHouseholdInvitations()
      const origin = normalizeInvitationOrigin(current?.invitation_base_url)
      if (!origin) throw new Error('Geen bereikbaar HTTPS-uitnodigingsadres ingesteld. Controleer Tailscale Serve.')
      const payload = await createHouseholdInvitation()
      const invitationId = String(payload?.invitation?.id || '')
      if (invitationId) {
        // Each newly created invitation is independent; keep all IDs for
        // revocation when the creator switches the household back to Alleen.
        setOnboardingInvitations((existing) => [...existing, { id: invitationId }])
      }
      const url = invitationLinkFromToken(payload?.invitation_token, origin)
      if (!url) throw new Error('De uitnodigingslink is niet ontvangen. Maak een nieuwe link aan.')
      setNewInvitationLink({ url, invitationId })
      try {
        await copyInvitationUrl(url)
        setInviteMessage('Uitnodigingslink gekopieerd.')
      } catch {
        setInviteMessage('Uitnodigingslink aangemaakt. Kopieer de getoonde link handmatig.')
      }
    } catch (err) {
      setInviteError(err?.message || 'De uitnodiging kon niet worden aangemaakt.')
    } finally {
      setInviteSaving(false)
    }
  }

  async function copyLatestInvitationLink() {
    if (!newInvitationLink?.url) return
    try {
      await copyInvitationUrl(newInvitationLink.url)
      setInviteMessage('Uitnodigingslink gekopieerd.')
    } catch {
      setInviteError('Kopiëren is niet toegestaan. Selecteer de getoonde link en kopieer deze zelf.')
    }
  }

  async function shareLatestInvitationLink() {
    if (!newInvitationLink?.url || typeof navigator.share !== 'function') return
    try {
      await navigator.share({ title: 'Inhuis uitnodiging', url: newInvitationLink.url })
    } catch (err) {
      if (err?.name !== 'AbortError') setInviteError('Link delen is niet gelukt. Kopieer de getoonde link.')
    }
  }

  function finish() {
    const normalizedHouseholdName = String(householdName || '').trim()
    if (!normalizedHouseholdName) {
      setFinishError('Vul eerst een naam voor je huishouden in.')
      return
    }
    if (!usageMode) {
      setFinishError('Kies eerst of je Inhuis alleen of samen gebruikt.')
      return
    }

    setFinishError('')
    onSubmit?.({
      household_name: normalizedHouseholdName,
      household_usage_mode: usageMode,
    })
  }

   return (
    <div className="rz-form" data-testid="onboarding-shared-household-minimum">
      <div>
        <h1 style={{ marginTop: 0 }}>Nog even je huishouden</h1>
        <p>
          Rond je huishouden af. Kies je voor Samen, dan kun je meteen een uitnodigingslink delen.
        </p>
      </div>

      <ChoiceSummary
        items={[
          { label: 'Startkeuze', value: primaryUseCaseTitle || 'Nog niet gekozen' },
          ...previousChoices,
          { label: 'Naam huishouden', value: String(householdName || '').trim() || 'Nog niet ingevuld' },
          { label: 'Gebruik huishouden', value: usageMode === 'together' ? 'Samen' : usageMode === 'alone' ? 'Alleen' : 'Nog niet gekozen' },
          ...(usageMode === 'together' ? [{
            label: 'Uitnodigingslinks',
            value: onboardingInvitations.length ? `${onboardingInvitations.length} aangemaakt` : 'Nog geen links aangemaakt',
          }] : []),
        ]}
        title="Jouw volledige inrichting"
      />

      <Card>
        <div className="rz-form">
          <div>
            <h2 style={{ marginTop: 0 }}>Hoe heet je huishouden?</h2>
            <p style={{ marginBottom: 0 }}>
              Deze naam zie je terug bij je gedeelde huishoudcontext. Je kunt hem later wijzigen.
            </p>
          </div>
          <Input
            label="Naam huishouden"
            value={householdName}
            onChange={(event) => {
              setHouseholdName(event.target.value)
              setFinishError('')
            }}
            disabled={saving || inviteSaving}
            required
            maxLength={120}
            placeholder="Bijvoorbeeld Familie Jansen"
            data-testid="shared-household-name"
          />
        </div>
      </Card>

      <Card>
        <div className="rz-form">
          <div>
            <h2 style={{ marginTop: 0 }}>Gebruik je Inhuis alleen of samen?</h2>
            <p style={{ marginBottom: 0 }}>
              Kies één optie. De geselecteerde radioknop laat direct zien wat actief is en je kunt vóór afronden altijd wisselen.
            </p>
          </div>
          <RadioChoices
            name="Gebruik je Inhuis alleen of samen"
            value={usageMode}
            onChange={changeUsageMode}
            disabled={saving || inviteSaving}
            testId="shared-household-usage"
            options={[
              { value: 'alone', label: 'Alleen', testId: 'shared-household-usage-alone' },
              { value: 'together', label: 'Samen', testId: 'shared-household-usage-together' },
            ]}
          />
          {usageMode === 'together' && onboardingInvitations.length ? (
            <small>
              Kies je alsnog Alleen, dan trekt Inhuis de uitnodigingslinks die je in deze stap hebt aangemaakt eerst in.
            </small>
          ) : null}
        </div>
      </Card>

      {usageMode === 'together' ? (
        <Card>
          <form className="rz-form" onSubmit={sendInvitation} data-testid="shared-household-invite-now">
            <div>
              <h2 style={{ marginTop: 0 }}>Iemand uitnodigen</h2>
              <p style={{ marginBottom: 0 }}>
                Maak een aparte link per persoon. Plak de link in bijv. Signal of WhatsApp.
              </p>
            </div>
            <Button
              type="submit"
              variant="secondary"
              disabled={saving || !canInvite}
              data-testid="shared-household-invite-send"
            >
              {inviteSaving ? 'Bezig…' : 'Link aanmaken'}
            </Button>
            {newInvitationLink ? (
              <div data-testid="shared-household-invite-link">
                <p>De link kan later niet opnieuw worden opgehaald. Deel hem alleen met de bedoelde ontvanger.</p>
                <Input
                  label="Uitnodigingslink"
                  value={newInvitationLink.url}
                  readOnly
                  onFocus={(event) => event.target.select()}
                  data-testid="shared-household-invite-url"
                />
                <a
                  href={newInvitationLink.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-testid="shared-household-invite-hyperlink"
                >Uitnodigingslink openen</a>
                <Button type="button" onClick={copyLatestInvitationLink} data-testid="shared-household-invite-copy">
                  Link kopiëren
                </Button>
                {typeof navigator.share === 'function' ? (
                  <Button type="button" onClick={shareLatestInvitationLink} data-testid="shared-household-invite-share">
                    Link delen
                  </Button>
                ) : null}
              </div>
            ) : null}
          </form>
        </Card>
      ) : null}

      <p style={{ marginBottom: 0 }}>
        <strong>Na afronden kun je, als je kassabonnen gebruikt, direct je winkels aansluiten. Anders ga je naar Home.</strong>
      </p>

      <Button
        type="button"
        variant="primary"
        disabled={saving || inviteSaving}
        onClick={finish}
        data-testid="shared-household-finish"
      >
        {saving ? 'Opslaan…' : 'Onboarding afronden'}
      </Button>



    </div>
  )
}
