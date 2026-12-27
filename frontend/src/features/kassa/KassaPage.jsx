import { useEffect, useState } from 'react'
import { useMobileAppViewport } from '../../app/mobileViewport.js'
import DesktopKassaPage from '../receipts/KassaPage.jsx'
import { fetchJson } from '../stores/storeImportShared.jsx'
import { startAhAutoSync } from './ahAutoSync.js'
import MobileKassa from './MobileKassa.jsx'

export default function KassaPage() {
  const isMobile = useMobileAppViewport()
  const [syncRevision, setSyncRevision] = useState(0)
  const [scannerProvider, setScannerProvider] = useState('inhuis')

  useEffect(() => {
    let cancelled = false
    fetchJson('/api/household/store-import-settings')
      .then((settings) => {
        if (!cancelled) setScannerProvider(settings?.receipt_scanner_provider || 'inhuis')
      })
      .catch(() => {
        if (!cancelled) setScannerProvider('inhuis')
      })
    return () => { cancelled = true }
  }, [])

  useEffect(() => startAhAutoSync({
    fetchJson,
    onReceiptsProcessed: () => setSyncRevision((value) => value + 1),
  }), [])

  return isMobile
    ? <MobileKassa key={`mobile-${syncRevision}`} scannerProvider={scannerProvider} />
    : <DesktopKassaPage key={`desktop-${syncRevision}`} scannerProvider={scannerProvider} />
}
