import AlmostOutLoadError from './AlmostOutLoadError.jsx'
import TableColumnFilter from '../../ui/TableColumnFilter.jsx'
import { matchesTableFilter } from '../../ui/dataTableFilter.js'
import { useEffect, useMemo, useState } from 'react'
import MobileModuleHeader from '../../ui/MobileModuleHeader.jsx'
import Button from '../../ui/Button'
import Select from '../../ui/Select.jsx'
import MobileArticleRow from '../../ui/MobileArticleRow.jsx'
import AlmostOutDetailOverlay from './AlmostOutDetailOverlay.jsx'
import AlmostOutPredictionTerm from './AlmostOutPredictionTerm.jsx'
import { MobilePaginationControls, useMobilePagination } from '../../ui/MobilePagination.jsx'
import { fetchJsonWithAuth, readStoredAuthContext } from '../../lib/authSession.js'
import {
  buildMobileAlmostOutRows,
  normalizeAlmostOutText,
} from './mobileAlmostOutModel.js'
import '../../pages/mobileVoorraad.css'
import './almostOutCatalogPresentation.css'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import { exportAlmostOutRows, moveAlmostOutToShopping, hideAlmostOutRows, restoreAlmostOutRows } from './almostOutBulk.js'

async function resolveHouseholdId() {
  const storedContext = readStoredAuthContext()
  const storedHouseholdId = String(storedContext?.active_household_id ?? '').trim()
  if (storedHouseholdId) return storedHouseholdId

  const response = await fetchJsonWithAuth('/api/household', { method: 'GET' })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data?.detail || 'Huishouden kon niet worden geladen')
  }
  const resolvedHouseholdId = String(data?.id || '').trim()
  if (!resolvedHouseholdId) throw new Error('Huishouden kon niet worden geladen')
  return resolvedHouseholdId
}

async function loadMobileAlmostOut(level) {
  const householdId = await resolveHouseholdId()
  const response = await fetchJsonWithAuth(
    `/api/households/${encodeURIComponent(householdId)}/almost-out`,
    { method: 'GET', cache: 'no-store' },
  )
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data?.detail || 'Bijna-op-artikelen konden niet worden geladen')
  }
  return buildMobileAlmostOutRows(Array.isArray(data?.items) ? data.items : [], level)
}

export default function MobileAlmostOut({ locationTrackingEnabled = true, locationTrackingLevel = locationTrackingEnabled ? 'exact' : 'none' }) {
  const [rows, setRows] = useState([])
  const [detailRow, setDetailRow] = useState(null)
  const [selectedIds, setSelectedIds] = useState([])
  const [bulkBusy, setBulkBusy] = useState(false)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState('')
  const { showFeedback } = useAppFeedback()
  const [query, setQuery] = useState('')
  const [locationFilter, setLocationFilter] = useState('')
  const [sortKey, setSortKey] = useState('amountToBuy')

  async function reload() {
    setIsLoading(true)
    setError('')
    try {
      setRows(await loadMobileAlmostOut(locationTrackingLevel))
    } catch (err) {
      setRows([])
      setSelectedIds([])
      setDetailRow(null)
      const message = String(err?.message || 'Bijna-op-artikelen konden niet worden geladen')
      setError(message)
      showFeedback({ variant: 'error', message })
    } finally {
      setIsLoading(false)
    }
  }

  useEffect(() => {
    if (readStoredAuthContext()?.context_type !== 'regular') {
      setIsLoading(false)
      return
    }
    reload()
  }, [locationTrackingLevel])

  useEffect(() => {
    if (locationTrackingEnabled) return
    setLocationFilter('')
    setSortKey((current) => current === 'location' ? 'amountToBuy' : current)
  }, [locationTrackingEnabled])

  const locationOptions = useMemo(() => {
    if (!locationTrackingEnabled) return []
    return [...new Set(rows.map((row) => row.location).filter((value) => value && value !== '—'))]
      .sort((a, b) => a.localeCompare(b, 'nl'))
  }, [locationTrackingEnabled, rows])

  const filteredRows = useMemo(() => {
    const needle = normalizeAlmostOutText(query)
    const nextRows = rows.filter((row) => {
      if (locationTrackingEnabled && !matchesTableFilter(row.location === '—' ? '' : row.location, locationFilter)) return false
      if (!needle) return true
      const searchableValues = [row.householdName, row.primaryName, row.productName, row.packaging, row.gpcBrickName, row.gpcClassName, row.gpcFamilyName]
      if (locationTrackingEnabled) searchableValues.push(row.location)
      return searchableValues.some((value) => normalizeAlmostOutText(value).includes(needle))
    })

    return nextRows.sort((a, b) => {
      if (sortKey === 'amountToBuy') {
        return b.amountToBuy - a.amountToBuy || a.primaryName.localeCompare(b.primaryName, 'nl')
      }
      if (sortKey === 'currentQuantity') {
        return a.currentQuantity - b.currentQuantity || a.primaryName.localeCompare(b.primaryName, 'nl')
      }
      if (locationTrackingEnabled && sortKey === 'location') {
        return a.location.localeCompare(b.location, 'nl') || a.primaryName.localeCompare(b.primaryName, 'nl')
      }
      return a.primaryName.localeCompare(b.primaryName, 'nl')
    })
  }, [locationFilter, locationTrackingEnabled, query, rows, sortKey])

  const almostOutPagination = useMobilePagination(
    filteredRows,
    [query, locationFilter, sortKey, locationTrackingEnabled].join('|'),
  )
  const hasActiveFilters = Boolean(query || (locationTrackingEnabled && locationFilter))

  const currentPageIds = almostOutPagination.pageItems.map((row) => row.id)
  const pageSelected = currentPageIds.length > 0 && currentPageIds.every((id) => selectedIds.includes(id))
  const selectedRows = rows.filter((row) => selectedIds.includes(row.id))
  function toggleSelected(id) {
    setSelectedIds((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id])
  }
  function togglePageSelection() {
    setSelectedIds((current) => pageSelected
      ? current.filter((id) => !currentPageIds.includes(id))
      : [...new Set([...current, ...currentPageIds])])
  }

  async function handleBulkAction(action) {
    if (bulkBusy || (action !== 'restore' && !selectedRows.length)) return
    if (action === 'export') return exportAlmostOutRows(selectedRows, locationTrackingEnabled)
    if (action === 'hide' && !window.confirm(`Verwijder ${selectedRows.length} melding(en) uit Bijna op? De voorraad blijft bewaard. Verborgen meldingen zijn herstelbaar.`)) return
    setBulkBusy(true)
    setError('')
    try {
      if (action === 'shopping') {
        const total = await moveAlmostOutToShopping(selectedRows)
        showFeedback({ variant: 'success', message: `${total} artikel(en) naar Boodschappen overgezet en uit Bijna op verwijderd.` })
      } else {
        if (action === 'hide') await hideAlmostOutRows(selectedRows)
        else await restoreAlmostOutRows()
        setRows(await loadMobileAlmostOut(locationTrackingLevel))
        setSelectedIds([])
        showFeedback({ variant: 'success', message: action === 'hide' ? 'Meldingen verborgen, voorraad behouden.' : 'Verwijderingen ongedaan gemaakt.' })
      }
    } catch (err) {
      const message = String(err?.message || 'Bulkverwerking mislukt')
      setError(message)
      showFeedback({ variant: 'error', message })
    } finally {
      // Reconcile the view also when part of a batch transfer succeeded.
      if (action === 'shopping') {
        try {
          setRows(await loadMobileAlmostOut(locationTrackingLevel))
          setSelectedIds([])
        } catch {
          // Preserve the actionable transfer error.
        }
      }
      setBulkBusy(false)
    }
  }

  function clearFilters() {
    setQuery('')
    setLocationFilter('')
  }

  // Platform/Superuser sessions have no household inventory scope.
  if (readStoredAuthContext()?.context_type !== 'regular') {
    return (
      <div className="rz-screen rz-mobile-inventory-screen" data-testid="mobile-almost-out-page">
        <MobileModuleHeader title="Bijna op" testId="mobile-almost-out-header" />
        <main className="rz-mobile-inventory-content">
          <section className="rz-mobile-inventory-state" role="status">
            Bijna op is alleen beschikbaar binnen een geselecteerd huishouden.
          </section>
        </main>
      </div>
    )
  }

  return (
    <div
      className="rz-screen rz-mobile-inventory-screen"
      data-testid="mobile-almost-out-page"
      data-almost-out-location-tracking={locationTrackingEnabled ? 'enabled' : 'disabled'}
    >
      <MobileModuleHeader title="Bijna op" testId="mobile-almost-out-header" />
      <main className="rz-mobile-inventory-content">
        <AlmostOutPredictionTerm onSaved={reload} />
        <section className="rz-mobile-inventory-toolbar" aria-label="Bijna op zoeken en filteren">
          <label className="rz-mobile-inventory-field rz-mobile-inventory-search">
            <span className="rz-mobile-inventory-label">Zoek</span>
            <input
              className="rz-input"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={locationTrackingEnabled ? 'Zoek artikel, product of locatie' : 'Zoek artikel of product'}
              autoComplete="off"
            />
          </label>

          {locationTrackingEnabled ? (
            <div className="rz-mobile-inventory-filter-grid rz-mobile-inventory-filter-grid--single">
              <div className="rz-mobile-inventory-field" data-testid="mobile-almost-out-location-filter">
                <span id="mobile-almost-out-location-label" className="rz-mobile-inventory-label">Locatie</span>
                <TableColumnFilter rows={rows} getValue={(row) => row.location === '—' ? '' : row.location} ariaLabel="Locatie" placeholder="Alle locaties" value={locationFilter} onChange={setLocationFilter} className="rz-input" />
              </div>
            </div>
          ) : null}

          <div className="rz-mobile-inventory-toolbar-row">
            <div className="rz-mobile-inventory-sort">
              <span id="mobile-almost-out-sort-label" className="rz-mobile-inventory-label">Sorteren</span>
              <Select
                ariaLabelledby="mobile-almost-out-sort-label"
                value={sortKey}
                onChange={setSortKey}
                options={[
                  { value: 'amountToBuy', label: 'Te kopen hoog–laag' },
                  { value: 'name', label: 'Naam A–Z' },
                  { value: 'currentQuantity', label: 'Huidig laag–hoog' },
                  ...(locationTrackingEnabled ? [{ value: 'location', label: 'Locatie A–Z' }] : []),
                ]}
              />
            </div>
            {hasActiveFilters ? (
              <Button type="button" variant="secondary" className="rz-mobile-inventory-clear" onClick={clearFilters}>
                Filters wissen
              </Button>
            ) : null}
          </div>
        </section>

        {error ? <AlmostOutLoadError onRetry={reload} /> : (
          <div className="rz-mobile-inventory-summary" aria-live="polite">
            {isLoading && rows.length === 0 ? 'Bijna-op-artikelen laden…' : `${filteredRows.length} van ${rows.length} artikelen`}
          </div>
        )}


        {!error && !isLoading && filteredRows.length === 0 ? (
          <section className="rz-mobile-inventory-state">
            <strong>
              {rows.length === 0
                ? 'Er zijn op dit moment geen artikelen die aangevuld moeten worden.'
                : 'Geen artikelen gevonden.'}
            </strong>
            {hasActiveFilters ? <span>Pas je zoekopdracht of filters aan.</span> : null}
          </section>
        ) : null}

        <section className="rz-article-selection-toolbar" aria-label="Bijna op selectie">
          <label><input type="checkbox" checked={pageSelected} onChange={togglePageSelection} disabled={bulkBusy || !currentPageIds.length} /> Deze pagina</label>
          <label><input type="checkbox" checked={rows.length > 0 && rows.every(row => selectedIds.includes(row.id))} disabled={bulkBusy || !rows.length} onChange={event => setSelectedIds(event.target.checked ? rows.map(row => row.id) : [])} /> Alle artikelen</label>
        </section>
        {!error && filteredRows.length > 0 ? (
          <section className="rz-mobile-inventory-list" aria-label="Bijna-op-artikelen" aria-busy={isLoading} style={{ pointerEvents: isLoading ? 'none' : undefined }}>
            {almostOutPagination.pageItems.map((row) => {
              const title = row.householdName || row.primaryName
              return <MobileArticleRow key={row.id} title={title} imageUrl={row.imageUrl}
                imageProductName={row.productName || title} zoomEnabled={false} activationRole="button"
                onActivate={() => setDetailRow(row)} testId={`mobile-almost-out-open-detail-${row.detailId}`}
                leading={<input type="checkbox" aria-label={`Selecteer ${title}`} checked={selectedIds.includes(row.id)} disabled={bulkBusy} onChange={() => toggleSelected(row.id)} />}
              />
            })}
          </section>
        ) : null}
        <MobilePaginationControls {...almostOutPagination} ariaLabel="Paginering Bijna op" />
        <section className="rz-article-export-actions" aria-label="Overige Bijna op bulkacties">
          <Button allowMobileExport type="button" variant="secondary" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('export')}>Exporteren</Button>
          <Button type="button" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('shopping')}>Naar Boodschappenlijst</Button>
          <Button type="button" variant="secondary" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('hide')}>Verwijderen</Button>
        </section>
        <div className="rz-article-export-actions"><Button type="button" variant="secondary" disabled={bulkBusy} onClick={() => handleBulkAction('restore')}>Verwijderingen ongedaan maken</Button></div>
      </main>
      {detailRow ? <AlmostOutDetailOverlay row={detailRow} locationTrackingEnabled={locationTrackingEnabled} onClose={() => setDetailRow(null)} /> : null}
    </div>
  )
}
