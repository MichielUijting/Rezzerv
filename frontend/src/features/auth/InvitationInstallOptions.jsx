import { useEffect, useState } from 'react'
import Button from '../../ui/Button.jsx'

// Capture before React mounts or the invitation preview finishes loading.
let deferredInstallPrompt = null
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault()
  deferredInstallPrompt = event
})
window.addEventListener('appinstalled', () => { deferredInstallPrompt = null })

function isInstalled() {
  return Boolean(window.matchMedia?.('(display-mode: standalone)').matches || window.navigator.standalone)
}

export default function InvitationInstallOptions({ encodedToken }) {
  const [installPrompt, setInstallPrompt] = useState(() => deferredInstallPrompt)
  const [installed, setInstalled] = useState(isInstalled)
  const [installPending, setInstallPending] = useState(false)
  const [prepared, setPrepared] = useState(false)
  const [prepareError, setPrepareError] = useState(false)
  const [nativeShell, setNativeShell] = useState(() => Boolean(window.__inhuisNativeShell))
  const isAppleMobile = /iPad|iPhone|iPod/.test(window.navigator.userAgent)

  useEffect(() => {
    function onPrompt(event) {
      event.preventDefault()
      setInstallPrompt(event)
    }
    function onInstalled() {
      setInstalled(true)
      setInstallPrompt(null)
    }
    const onNativeShell = () => setNativeShell(true)
    window.addEventListener('inhuis-native-shell-ready', onNativeShell)
    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('inhuis-native-shell-ready', onNativeShell)
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  async function prepareInstallation() {
    setInstallPending(true)
    setPrepareError(false)
    try {
      const result = await fetch('/api/household/invitations/accept/' + encodedToken + '/prepare-install', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'X-Inhuis-Install': '1', Accept: 'application/json' },
      })
      if (!result.ok) throw Error('prepare failed')
      setPrepared(true)
    } catch { setPrepareError(true) }
    finally { setInstallPending(false) }
  }

  async function requestInstallation() {
    if (!installPrompt || !prepared) return
    const event = installPrompt
    deferredInstallPrompt = null
    setInstallPrompt(null)
    setInstallPending(true)
    try {
      await event.prompt()
      await event.userChoice
    } catch {
      // Browser refusal falls back to the manual installation instructions.
    } finally {
      setInstallPending(false)
    }
  }

  return (
    <section data-testid="invitation-install-options" aria-label="Inhuis installeren" style={{ display: 'grid', gap: 8, marginBottom: 16 }}>
      {installed || nativeShell ? (
        <p data-testid="invitation-already-installed">Je gebruikt de geïnstalleerde Inhuis-app.</p>
      ) : (
        <>
          <p style={{ margin: 0 }}>
            Je kunt Inhuis op je apparaat installeren of direct in de browser gebruiken. Installeren vereist jouw toestemming.
          </p>
          {!prepared && window.isSecureContext ? (
            <Button type="button" onClick={prepareInstallation} disabled={installPending} data-testid="invitation-prepare-install">
              {installPending ? 'Bezig…' : 'Installatie voorbereiden'}
            </Button>
          ) : null}
          {prepareError ? <p>Installatieoverdracht kon niet worden voorbereid. Probeer opnieuw of ga hier verder.</p> : null}
          {prepared && installPrompt ? (
            <Button type="button" onClick={requestInstallation} disabled={installPending} data-testid="invitation-install-button">
              {installPending ? 'Installatie openen…' : 'Inhuis installeren'}
            </Button>
          ) : isAppleMobile ? (
            <p data-testid="invitation-install-manual">
              Op iPhone of iPad: open de link in Safari en kies Deel → Zet op beginscherm.
              De toekomstige native iOS-app is nog niet beschikbaar via deze link.
            </p>
          ) : (
            <p data-testid="invitation-install-manual">
              Geen installatieknop zichtbaar? Kies in Chrome of Edge het browsermenu en daarna App installeren,
              of op Android Toevoegen aan startscherm. Dit vereist een bereikbare beveiligde Inhuis-website.
            </p>
          )}
          <p style={{ margin: 0 }}>
            {prepared ? 'Open Inhuis binnen 15 minuten na installatie. De uitnodiging wordt hervat als de browser de beveiligde gegevens deelt.' : 'Bereid de installatie voor om de uitnodiging bij de eerste start te hervatten.'}
            {' '}Als het platform geen gegevens deelt, open de oorspronkelijke uitnodigingslink opnieuw. Voor de Android-testapp kun je de link ook in het beveiligde startscherm plakken.
          </p>
        </>
      )}
    </section>
  )
}
