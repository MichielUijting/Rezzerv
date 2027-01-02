import SelectField from '../../../ui/SelectField.jsx'
import { locationCapabilities, locationLabelForLevel } from '../../onboarding/locationTrackingPolicy.js'
import { useEffect, useMemo, useState } from 'react'
import Button from '../../../ui/Button'
import { useAppFeedback } from '../../../ui/AppFeedbackProvider.jsx'
import Input from '../../../ui/Input'
import { fetchJsonWithAuth, isHouseholdAdminFromContext, readStoredAuthContext } from '../../../lib/authSession'

function normalizeLocationName(value) {
  return value || 'Onbekende locatie'
}

function normalizeSubLocationName(value) {
  return value || 'Algemeen'
}

function formatQuantity(value) {
  const number = Number(value)
  if (Number.isNaN(number)) return '0'
  return String(number)
}

function getPrimaryLocation(locations) {
  if (!locations.length) return null
  return [...locations].sort((a, b) => (Number(b?.aantal ?? b?.quantity) || 0) - (Number(a?.aantal ?? a?.quantity) || 0))[0]
}

function buildTransferForm() {
  return {
    inventoryId: '',
    sourceSpaceId: '',
    sourceSublocationId: '',
    targetSpaceId: '',
    targetSublocationId: '',
    quantity: '',
    note: '',
  }
}

function groupSpacesWithSublocations(spaces = [], sublocations = []) {
  return spaces.map((space) => ({
    ...space,
    sublocations: sublocations.filter((entry) => String(entry?.space_id || '') === String(space?.id || '')),
  }))
}

export default function ArticleLocationsTab({ locationTrackingLevel = 'exact', articleData = {}, onInventoryChanged = async () => {} }) {
  const articleName = String(articleData?.name || articleData?.article_name || '').trim()
  const householdArticleId = String(articleData?.household_article_id || articleData?.article_id || articleData?.id || '').trim()
  const locations = Array.isArray(articleData.locations) ? articleData.locations : []
  const canMutate = isHouseholdAdminFromContext(readStoredAuthContext() || {})
  const [spaces, setSpaces] = useState([])
  const [sublocations, setSublocations] = useState([])
  const [locationsLoading, setLocationsLoading] = useState(false)
  const [locationsError, setLocationsError] = useState('')
  const { showFeedback } = useAppFeedback()
  useEffect(() => { if (locationsError) showFeedback({ variant: 'error', message: locationsError }) }, [locationsError, showFeedback])
  useEffect(() => { if (transferError) showFeedback({ variant: 'error', message: transferError }) }, [transferError, showFeedback])
  useEffect(() => { if (transferSuccess) showFeedback({ variant: 'success', message: transferSuccess }) }, [transferSuccess, showFeedback])

  const [transferBusy, setTransferBusy] = useState(false)
  const [transferError, setTransferError] = useState('')
  const [transferSuccess, setTransferSuccess] = useState('')
  const [transferForm, setTransferForm] = useState(() => buildTransferForm())

  useEffect(() => {
    let cancelled = false
    setLocationsLoading(true)
    setLocationsError('')

    Promise.all([
      fetchJsonWithAuth(`/api/spaces?_ts=${Date.now()}`, { cache: 'no-store' }).then((response) => response.json().then((data) => ({ ok: response.ok, data }))),
      fetchJsonWithAuth(`/api/sublocations?_ts=${Date.now()}`, { cache: 'no-store' }).then((response) => response.json().then((data) => ({ ok: response.ok, data }))),
    ])
      .then(([spacesResponse, sublocationsResponse]) => {
        if (cancelled) return
        if (!spacesResponse.ok) throw new Error(spacesResponse.data?.detail || 'Ruimtes konden niet worden geladen.')
        if (!sublocationsResponse.ok) throw new Error(sublocationsResponse.data?.detail || 'Sublocaties konden niet worden geladen.')
        setSpaces(Array.isArray(spacesResponse.data?.items) ? spacesResponse.data.items.filter((item) => item?.active !== false) : [])
        setSublocations(Array.isArray(sublocationsResponse.data?.items) ? sublocationsResponse.data.items.filter((item) => item?.active !== false) : [])
      })
      .catch((error) => {
        if (cancelled) return
        setSpaces([])
        setSublocations([])
        setLocationsError(error?.message || 'Ruimtes en sublocaties konden niet worden geladen.')
      })
      .finally(() => {
        if (!cancelled) setLocationsLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [])

  const primaryLocation = useMemo(() => getPrimaryLocation(locations), [locations])

  const locationRows = useMemo(() => {
    return locations.map((entry, index) => ({
      key: `${entry?.locatie || 'locatie'}-${entry?.sublocatie || 'algemeen'}-${index}`,
      inventoryId: String(entry?.id || ''),
      sourceSpaceId: String(entry?.space_id || ''),
      sourceSublocationId: String(entry?.sublocation_id || ''),
      locatie: normalizeLocationName(entry?.locatie ?? entry?.space_name),
      sublocatie: normalizeSubLocationName(entry?.sublocatie ?? entry?.sublocation_name),
      aantal: formatQuantity(entry?.aantal ?? entry?.quantity),
      unassigned: !entry?.space_id && !entry?.sublocation_id
        && !String(entry?.locatie ?? entry?.space_name ?? '').trim()
        && !String(entry?.sublocatie ?? entry?.sublocation_name ?? '').trim(),
    }))
  }, [locations])

  const spaceOptions = useMemo(() => groupSpacesWithSublocations(spaces, sublocations), [spaces, sublocations])
  const { sublocationTrackingEnabled } = locationCapabilities(locationTrackingLevel)
  const targetSublocationOptions = useMemo(() => {
    if (!sublocationTrackingEnabled || !transferForm.targetSpaceId) return []
    return sublocations.filter((entry) => String(entry?.space_id || '') === String(transferForm.targetSpaceId))
  }, [transferForm.targetSpaceId, sublocations, sublocationTrackingEnabled])

  const defaultTransferRow = locationRows.find((row) => row.unassigned && Number(row.aantal) > 0) || locationRows[0]
  const selectedRow = useMemo(() => locationRows.find((row) => row.inventoryId === transferForm.inventoryId) || null, [locationRows, transferForm.inventoryId])
  const isLocationAssignment = Boolean(selectedRow?.unassigned)
  const transferMaxQuantity = selectedRow ? Number(selectedRow.aantal) || 0 : 0

  function resetFeedback() {
    setTransferError('')
    setTransferSuccess('')
  }

  function openTransferForm(row) {
    if (!canMutate || !householdArticleId) return
    resetFeedback()
    setTransferForm({
      inventoryId: String(row?.inventoryId || ''),
      sourceSpaceId: String(row?.sourceSpaceId || ''),
      sourceSublocationId: String(row?.sourceSublocationId || ''),
      targetSpaceId: '',
      targetSublocationId: '',
      quantity: row?.aantal || '',
      note: '',
    })
  }

  function closeTransferForm() {
    resetFeedback()
    setTransferForm(buildTransferForm())
  }

  function handleFormChange(field, value) {
    setTransferForm((current) => {
      if (field === 'targetSpaceId') {
        return { ...current, targetSpaceId: value, targetSublocationId: '' }
      }
      if (field === 'quantity') {
        const maxQuantity = Number(selectedRow?.aantal) || 0
        const numeric = Number(value)
        return { ...current, quantity: value === '' ? '' : (Number.isFinite(numeric) && numeric > maxQuantity ? String(maxQuantity) : value) }
      }
      return { ...current, [field]: value }
    })
  }

  async function handleTransferSubmit(event) {
    event.preventDefault()
    if (!canMutate || !householdArticleId) return
    resetFeedback()
    const quantity = Number(transferForm.quantity)
    if (!Number.isFinite(quantity) || quantity <= 0 || quantity > transferMaxQuantity) {
      setTransferError('Kies een aantal groter dan nul en niet hoger dan de beschikbare voorraad.')
      return
    }
    setTransferBusy(true)

    try {
      const response = await fetchJsonWithAuth(`/api/household-articles/${encodeURIComponent(householdArticleId)}/inventory-transfers`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          inventory_id: transferForm.inventoryId || undefined,
          article_name: articleName,
          quantity,
          note: String(transferForm.note || '').trim() || undefined,
          from_space_id: transferForm.sourceSpaceId || undefined,
          from_sublocation_id: transferForm.sourceSublocationId || undefined,
          to_space_id: transferForm.targetSpaceId || undefined,
          to_sublocation_id: transferForm.targetSublocationId || undefined,
        }),
      })
      const data = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(data?.detail || 'Voorraadverplaatsing kon niet worden opgeslagen.')
      }
      await onInventoryChanged()
      setTransferSuccess(isLocationAssignment ? 'Locatie toegewezen. Voorraad en Historie zijn ververst.' : 'Voorraad is verplaatst. Locaties, Voorraad en Historie zijn ververst.')
      setTransferForm(buildTransferForm())
    } catch (error) {
      setTransferError(error?.message || 'Voorraadverplaatsing kon niet worden opgeslagen.')
    } finally {
      setTransferBusy(false)
    }
  }

  if (!locationRows.length) {
    return <div className="rz-empty-state">Er zijn nog geen locatiegegevens bekend voor dit artikel.</div>
  }

  return (
    <div className="rz-locations-tab">
      <section className="rz-locations-summary-card rz-article-detail-section rz-article-detail-section--summary">
        <div className="rz-locations-summary-label">Primaire locatie</div>
        <div className="rz-locations-summary-value">{normalizeLocationName(primaryLocation?.locatie)}</div>
        {sublocationTrackingEnabled ? <div className="rz-locations-summary-subvalue">{normalizeSubLocationName(primaryLocation?.sublocatie)}</div> : null}
      </section>

      <section className="rz-locations-group rz-article-detail-section">
        <div className="rz-stock-actions-header">
          <div>
            <h3 className="rz-locations-group-title rz-article-detail-section-title">Alle locaties</h3>
            <div className="rz-stock-actions-help">{canMutate ? 'Gebruik Locatie toewijzen voor voorraad zonder locatie; anders kun je voorraad verplaatsen.' : 'Je kunt de voorraadlocaties inzien. Alleen een beheerder kan voorraad verplaatsen.'}</div>
          </div>
          <div className="rz-stock-action-buttons" data-testid="article-location-actions">
            <Button type="button" variant="secondary" disabled={!canMutate || !householdArticleId || !locationRows.length} onClick={() => openTransferForm(defaultTransferRow)} data-testid="article-location-action-transfer">{defaultTransferRow?.unassigned ? 'Locatie toewijzen' : 'Verplaatsen'}</Button>
          </div>
        </div>
        <div className="rz-locations-group-body rz-article-detail-section-body">
          {locationsLoading ? <div className="rz-empty-state">Ruimtes en sublocaties worden geladen.</div> : null}




          {canMutate && transferForm.inventoryId ? (
            <form className="rz-stock-mutation-form" onSubmit={handleTransferSubmit} data-testid="article-location-transfer-form">
              <div className="rz-stock-mutation-title">Actie: {isLocationAssignment ? 'Locatie toewijzen' : 'Verplaatsen'}</div>
              {selectedRow ? <div className="rz-stock-selected-row-summary" data-testid="article-location-selected-row">Geselecteerd: {locationLabelForLevel(selectedRow.locatie, selectedRow.sublocatie, locationTrackingLevel)} — huidige voorraad {selectedRow.aantal}</div> : null}
              <label className="rz-input-field">
                <div className="rz-label">Doelruimte</div>
                <SelectField className="rz-input" value={transferForm.targetSpaceId} onChange={(formEvent) => handleFormChange('targetSpaceId', formEvent.target.value)} disabled={transferBusy || locationsLoading}>
                  <option value="">Kies een doelruimte</option>
                  {spaceOptions.map((space) => (
                    <option key={space.id} value={space.id}>{space.naam}</option>
                  ))}
                </SelectField>
              </label>
              {sublocationTrackingEnabled ? (
<label className="rz-input-field">
                <div className="rz-label">Doelsublocatie</div>
                <SelectField className="rz-input" value={transferForm.targetSublocationId} onChange={(formEvent) => handleFormChange('targetSublocationId', formEvent.target.value)} disabled={transferBusy || !transferForm.targetSpaceId}>
                  <option value="">Kies een doelsublocatie</option>
                  {targetSublocationOptions.map((entry) => (
                    <option key={entry.id} value={entry.id}>{entry.naam}</option>
                  ))}
                </SelectField>
              </label>
) : null}
              <Input label="Aantal" type="number" min="0" max={String(transferMaxQuantity)} value={transferForm.quantity} onChange={(formEvent) => handleFormChange('quantity', formEvent.target.value)} disabled={transferBusy} />
              <Input label="Notitie (optioneel)" type="text" value={transferForm.note} onChange={(formEvent) => handleFormChange('note', formEvent.target.value)} disabled={transferBusy} />
              <div className="rz-stock-mutation-actions">
                <Button type="button" variant="secondary" onClick={closeTransferForm} disabled={transferBusy}>Annuleren</Button>
                <Button type="submit" disabled={transferBusy}>{transferBusy ? 'Opslaan...' : 'Opslaan'}</Button>
              </div>
            </form>
          ) : null}

          {locationRows.map((row) => {
            const isSelected = row.inventoryId === transferForm.inventoryId
            return (
              <button
                key={row.key}
                type="button"
                className={`rz-location-row${isSelected ? ' is-selected' : ''}${canMutate ? '' : ' is-readonly'}`}
                onClick={() => openTransferForm(row)}
                aria-disabled={!canMutate}
                tabIndex={canMutate ? 0 : -1}
                data-testid={`article-location-row-${row.inventoryId || row.key}`}
              >
                <div className="rz-location-row-main">
                  <div className="rz-location-row-title">{row.locatie}</div>
                  {sublocationTrackingEnabled ? <div className="rz-location-row-subtitle">{row.sublocatie}</div> : null}
                </div>
                <div className="rz-location-row-meta">
                  <div className="rz-location-row-label">Aantal</div>
                  <div className="rz-location-row-value">{row.aantal}</div>
                </div>
              </button>
            )
          })}
        </div>
      </section>
    </div>
  )
}
