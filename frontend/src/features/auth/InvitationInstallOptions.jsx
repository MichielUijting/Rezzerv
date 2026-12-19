import { useEffect, useState } from 'react'
import Button from '../../ui/Button.jsx'
import { nativeJumboShell } from '../storeConnections/nativeJumboTransport.js'
import { detectMobileRetailerEnvironment } from '../storeConnections/retailerMobileEnvironment.js'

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
  const isAndroid = detectMobileRetailerEnvironment().device === 'android'
  const hasNativeShell = () => isAndroid ? Boolean(nativeJumboShell()) : Boolean(window.__inhuisNativeShell)
  const [nativeShell, setNativeShell] = useState(hasNativeShell)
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
    const onNativeShell = () => setNativeShell(hasNativeShell())
    onNativeShell()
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
    <section data-testid="invitation-install-options" aria-label="Inhuis installeren" style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
      {isAndroid && !nativeShell ? (
        <p data-testid="invitation-android-native-hint" style={{ margin: 0 }}>Gebruik voor automatisch koppelen de native Inhuis Android-app. Heb je die al? Open daarin de uitnodigingslink via het beveiligde startscherm. Een webapp op je beginscherm is niet de native app.</p>
      ) : null}
      {installed || nativeShell ? (
        <p data-testid="invitation-already-installed" style={{ margin: 0 }}>{isAndroid && !nativeShell ? 'Je gebruikt de Inhuis-webapp.' : 'Je gebruikt de geïnstalleerde Inhuis-app.'}</p>
      ) : !window.isSecureContext ? (
        <p data-testid="invitation-install-insecure" style={{ margin: 0 }}>
          Installeren vereist de beveiligde Inhuis-link. Je kunt hier verder in de browser.
        </p>
      ) : (
        <>
          {!prepared ? (
            <>
              <Button type="button" onClick={prepareInstallation} disabled={installPending} data-testid="invitation-prepare-install">
                {installPending ? 'Bezig…' : isAndroid ? 'Webapp installeren' : 'Inhuis installeren'}
              </Button>
              <p style={{ margin: 0 }}>Of ga hieronder direct verder in de browser.</p>
            </>
          ) : installPrompt ? (
            <Button type="button" onClick={requestInstallation} disabled={installPending} data-testid="invitation-install-button">
              {installPending ? 'Installatie openen…' : 'Installatie bevestigen'}
            </Button>
          ) : isAppleMobile ? (
            <p data-testid="invitation-install-manual" style={{ margin: 0 }}>
              Open deze link in Safari en kies Deel → Zet op beginscherm.
              De toekomstige native iOS-app is nog niet beschikbaar via deze link.
            </p>
          ) : (
            <p data-testid="invitation-install-manual" style={{ margin: 0 }}>
              Kies App installeren of Toevoegen aan startscherm in het browsermenu.
            </p>
          )}
          {prepareError ? <p role="status" style={{ margin: 0 }}>Installatieoverdracht niet gelukt. Probeer opnieuw of ga hieronder verder.</p> : null}
          {prepared ? (
            <p data-testid="invitation-install-resume-hint" style={{ margin: 0 }}>
              Open Inhuis binnen 15 minuten. Wordt de uitnodiging niet hervat? Open de oorspronkelijke link opnieuw.
              Voor de Android-testapp kun je de link ook in het beveiligde startscherm plakken.
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}
