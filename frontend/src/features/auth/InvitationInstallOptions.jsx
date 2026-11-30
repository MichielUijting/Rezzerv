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

export default function InvitationInstallOptions() {
  const [installPrompt, setInstallPrompt] = useState(() => deferredInstallPrompt)
  const [installed, setInstalled] = useState(isInstalled)
  const [installPending, setInstallPending] = useState(false)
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
    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  async function requestInstallation() {
    if (!installPrompt) return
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
      {installed ? (
        <p data-testid="invitation-already-installed">Je gebruikt de geïnstalleerde Inhuis-app.</p>
      ) : (
        <>
          <p style={{ margin: 0 }}>
            Je kunt Inhuis op je apparaat installeren of direct in de browser gebruiken. Installeren vereist jouw toestemming.
          </p>
          {installPrompt ? (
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
            Blijf op deze uitnodigingspagina voor het aanmelden. Als de geïnstalleerde app op het inlogscherm start,
            open dan deze uitnodigingslink opnieuw in de app of browser.
          </p>
        </>
      )}
    </section>
  )
}
