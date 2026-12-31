import { useState } from 'react'
import Button from '../../ui/Button'
import { fetchJsonWithAuth } from '../../lib/authSession'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import SalePackageFields, { completeSalePackage, emptySalePackage, salePackageLabel } from './SalePackageFields.jsx'

export default function CatalogSalePackageEditor({ product, canEdit, onSaved }) {
  const [value, setValue] = useState(null)
  const [busy, setBusy] = useState(false)
  const { showFeedback } = useAppFeedback()
  const info = product.sale_package
  async function save() {
    setBusy(true)
    try {
      const response = await fetchJsonWithAuth(`/api/catalog/${encodeURIComponent(product.id)}/sale-package`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...value, gtin: product.primary_gtin, confirmed: true }),
      })
      const data = await response.json().catch(() => ({}))
      if (!response.ok || data.sale_package?.state !== 'confirmed') throw new Error(
        typeof data.detail === 'string' ? data.detail : 'Verpakking kon niet worden bevestigd.')
      onSaved(data.sale_package)
      setValue(null)
      showFeedback({ variant: 'success', message: 'Verkoopverpakking bevestigd.' })
    } catch (error) {
      showFeedback({ variant: 'error', message: error.message || 'Verpakking niet opgeslagen.' })
    } finally { setBusy(false) }
  }
  return <section aria-label="Verkoopverpakking" data-testid="catalog-sale-package">
    <h3>Verkoopverpakking</h3>
    <p>{salePackageLabel(info)}{info?.state === 'confirmed' ? ' · Bevestigd' : ''}</p>
    {info?.kind === 'component_pack' && <p>Barcode van één los artikel: {info.component_gtin}. De verkoopverpakking heeft geen bevestigde eigen barcode.</p>}
    {canEdit && product.primary_gtin && info?.state !== 'confirmed' && info?.state !== 'conflict' && !value &&
      <Button type="button" variant="secondary" onClick={() => setValue(emptySalePackage())}>Verpakking bevestigen</Button>}
    {value && <>
      <SalePackageFields value={value} onChange={setValue} disabled={busy} hint={info} />
      <Button type="button" disabled={busy || !completeSalePackage(value)} onClick={save}>Bevestigen</Button>
    </>}
  </section>
}
