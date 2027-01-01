import TableColumnFilter from '../../ui/TableColumnFilter.jsx'
import { matchesTableFilter } from '../../ui/dataTableFilter.js'
import { useEffect, useMemo, useState } from 'react'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import Table from '../../ui/Table'
import Pagination from '../../ui/Pagination.jsx'
import Button from '../../ui/Button.jsx'
import { exportAlmostOutRows, moveAlmostOutToShopping, hideAlmostOutRows, restoreAlmostOutRows } from './almostOutBulk.js'
import { fetchJsonWithAuth, readStoredAuthContext } from '../../lib/authSession'
import { buildTableWidth, ResizableHeaderCell, useResizableColumnWidths } from '../../ui/resizableTable.jsx'
import { nextSortState, sortItems } from '../../ui/sorting'
import CatalogArticleThumbnail from '../../ui/CatalogArticleThumbnail.jsx'
import AlmostOutDetailOverlay from './AlmostOutDetailOverlay.jsx'
import AlmostOutPredictionTerm from './AlmostOutPredictionTerm.jsx'
import '../stores/locationlessStoreImport.css'
import './almostOutCatalogPresentation.css'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'

function normalizeNumber(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number : 0
}

function formatQuantity(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '0'
  return Number.isInteger(number) ? String(number) : String(Number(number.toFixed(2)))
}

function buildPackagingLabel(item) {
  const unit = String(item?.packaging_unit || item?.verpakkingseenheid || '').trim()
  const quantity = item?.packaging_quantity ?? item?.verpakkingshoeveelheid
  const normalizedQuantity = Number(quantity)
  if (unit && Number.isFinite(normalizedQuantity) && normalizedQuantity > 0) {
    return `${formatQuantity(normalizedQuantity)} ${unit}`
  }
  if (unit) return unit
  if (Number.isFinite(normalizedQuantity) && normalizedQuantity > 0) return formatQuantity(normalizedQuantity)
  return '—'
}

function buildArticleNames(item) {
  const householdName = String(item?.household_article_name || '').trim()
  const productName = String(item?.product_name || item?.article_name || '').trim()
  const primaryName = householdName || productName || 'Onbekend artikel'
  return {
    primaryName,
    householdName,
    productName,
  }
}

function buildLocationLabel(item) {
  const primary = item?.primary_location && typeof item.primary_location === 'object' ? item.primary_location : null
  const fallback = item?.default_location && typeof item.default_location === 'object' ? item.default_location : null
  const source = primary || fallback
  if (!source) return '—'
  const spaceName = String(source.space_name || source.locatie || '').trim()
  const sublocationName = String(source.sublocation_name || source.sublocatie || '').trim()
  if (spaceName && sublocationName) return `${spaceName} / ${sublocationName}`
  if (spaceName) return spaceName
  if (sublocationName) return sublocationName
  return '—'
}

function normalizeText(value) {
  return String(value || '').trim().toLowerCase()
}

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

async function syncLocationTrackingLevel() {
  try {
    const response = await fetchJsonWithAuth('/api/onboarding/capabilities', { method: 'GET', cache: 'no-store' })
    if (!response.ok) return
    const data = await response.json().catch(() => ({}))
    const level = String(data?.product_configuration?.location_tracking_level || '').trim().toLowerCase()
    if (!['none', 'global', 'exact'].includes(level)) return
    if (typeof document !== 'undefined' && document?.documentElement) {
      document.documentElement.dataset.rezzervLocationTrackingLevel = level
    }
  } catch {
    // Bijna-op blijft bruikbaar als de capability-read tijdelijk niet beschikbaar is.
  }
}

export default function AlmostOutPage({ locationTrackingEnabled = false }) {
  const [items, setItems] = useState([])
  const [detailRow, setDetailRow] = useState(null)
  const [isLoading, setIsLoading] = useState(true)
  const [refreshTick, setRefreshTick] = useState(0)
  const { showFeedback } = useAppFeedback()
  const [selectedIds, setSelectedIds] = useState([])
  const [bulkBusy, setBulkBusy] = useState(false)
  const [qualityBusy, setQualityBusy] = useState(false)
  const qualityContext = readStoredAuthContext()
  // Explicit local PO diagnostic, not an ordinary navigation or bulk action.
  const showQualityExport = typeof window !== 'undefined'
    && ['localhost', '127.0.0.1'].includes(window.location.hostname)
    && new URLSearchParams(window.location.search).get('kwaliteitsmeting') === '1'
    && qualityContext?.context_type === 'regular'
    && String(qualityContext?.display_role || '').toLowerCase() === 'admin'

  async function downloadQualityProjection() {
    setQualityBusy(true)
    try {
      const householdId = await resolveHouseholdId()
      const response = await fetchJsonWithAuth(`/api/households/${encodeURIComponent(householdId)}/almost-out/quality-projection`, { method: 'GET', cache: 'no-store' })
      const data = await response.json().catch(() => ({}))
      if (!response.ok || data?.writes_database !== false || !data?.status) {
        throw new Error(data?.detail || 'Kwaliteitsmeting niet voltooid.')
      }
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `Inhuis_PR745_R4_BijnaOp_${new Date().toISOString().replace(/[:.]/g, '-')}.json`
      document.body.appendChild(link)
      try { link.click() } finally { link.remove(); window.URL.revokeObjectURL(url) }
      showFeedback({ variant: 'success', message: 'Bijna op-meetrapport gedownload.' })
    } catch (error) {
      showFeedback({ variant: 'error', message: String(error?.message || 'Kwaliteitsmeting niet voltooid.') })
    } finally {
      setQualityBusy(false)
    }
  }
  const [filters, setFilters] = useState({
    householdName: '',
    productName: '',
    gpc: '',
    currentQuantity: '',
    minStock: '',
    idealStock: '',
    amountToBuy: '',
    packaging: '',
    location: '',
  })
  const [tableSort, setTableSort] = useState({ key: 'householdName', direction: 'asc' })
  const almostOutTableColumns = useMemo(() => ([
    { key: 'select', width: 52 },
    { key: 'huishoudnaam', width: 220 },
  ]), [])
  const columnDefaults = useMemo(() => Object.fromEntries(almostOutTableColumns.map(({ key, width }) => [key, width])), [almostOutTableColumns])
  const { widths: tableWidths, startResize: startTableResize } = useResizableColumnWidths(columnDefaults)

  useEffect(() => {
    let cancelled = false

    async function loadAlmostOut() {
      setIsLoading(true)
      try {
        const householdId = await resolveHouseholdId()
        if (cancelled) return
        const response = await fetchJsonWithAuth(`/api/households/${encodeURIComponent(householdId)}/almost-out`, { method: 'GET' })
        const data = await response.json().catch(() => ({}))
        if (!response.ok) {
          throw new Error(data?.detail || 'Bijna-op-artikelen konden niet worden geladen')
        }
        const nextItems = Array.isArray(data?.items) ? data.items : []
        if (!cancelled) setItems(nextItems)
      } catch (err) {
        if (!cancelled) {
          showFeedback({ variant: 'error', message: String(err?.message || 'Bijna-op-artikelen konden niet worden geladen') })
        }
      } finally {
        if (!cancelled) setIsLoading(false)
      }
    }

    syncLocationTrackingLevel()
    loadAlmostOut()
    return () => { cancelled = true }
  }, [showFeedback, refreshTick])

  const rows = useMemo(() => {
    return (items || []).map((item, index) => ({
      id: String(item?.household_article_id || item?.article_id || `almost-out-${index}`),
      ...buildArticleNames(item),
      detailId: String(item?.household_article_id || item?.article_id || '').trim(),
      predictedDepletionDate: item?.predicted_depletion_date,
      predictedDays: item?.predicted_days_until_depletion,
      predictionThreshold: item?.effective_prediction_days,
      favoriteStore: item?.favorite_store,
      imageUrl: String(item?.image_url || '').trim(),
      photoMissingReason: String(item?.photo_missing_reason || '').trim(),
      gpcBrickName: String(item?.gpc_brick_name || '').trim(),
      gpcClassName: String(item?.gpc_class_name || '').trim(),
      gpcFamilyName: String(item?.gpc_family_name || '').trim(),
      gpc: [item?.gpc_brick_name, item?.gpc_class_name, item?.gpc_family_name].map((value) => String(value || '').trim()).filter(Boolean).join(' · '),
      currentQuantity: normalizeNumber(item?.current_quantity ?? item?.huidige_voorraad),
      minStock: normalizeNumber(item?.min_stock ?? item?.minimumvoorraad),
      idealStock: normalizeNumber(item?.ideal_stock ?? item?.streefvoorraad),
      amountToBuy: normalizeNumber(item?.amount_to_buy ?? item?.aantal_te_kopen),
      packaging: buildPackagingLabel(item),
      location: buildLocationLabel(item),
    }))
  }, [items])

  const filteredRows = useMemo(() => {
    const filtered = rows.filter((row) => {
      if (filters.householdName && !matchesTableFilter(row.householdName, filters.householdName)) return false
      if (filters.productName && !normalizeText(row.productName).includes(normalizeText(filters.productName))) return false
      if (filters.gpc && !normalizeText(row.gpc).includes(normalizeText(filters.gpc))) return false
      if (filters.currentQuantity && !normalizeText(formatQuantity(row.currentQuantity)).includes(normalizeText(filters.currentQuantity))) return false
      if (filters.minStock && !normalizeText(formatQuantity(row.minStock)).includes(normalizeText(filters.minStock))) return false
      if (filters.idealStock && !normalizeText(formatQuantity(row.idealStock)).includes(normalizeText(filters.idealStock))) return false
      if (filters.amountToBuy && !normalizeText(formatQuantity(row.amountToBuy)).includes(normalizeText(filters.amountToBuy))) return false
      if (filters.packaging && !normalizeText(row.packaging).includes(normalizeText(filters.packaging))) return false
      if (filters.location && !normalizeText(row.location).includes(normalizeText(filters.location))) return false
      return true
    })

    return sortItems(filtered, tableSort, {
      householdName: (row) => row.householdName || row.primaryName || '',
      productName: (row) => row.productName || '',
      gpc: (row) => row.gpc || '',
      currentQuantity: (row) => Number(row.currentQuantity ?? 0),
      minStock: (row) => Number(row.minStock ?? 0),
      idealStock: (row) => Number(row.idealStock ?? 0),
      amountToBuy: (row) => Number(row.amountToBuy ?? 0),
      packaging: (row) => row.packaging || '',
      location: (row) => row.location || '',
    })
  }, [filters, rows, tableSort])

  const [paginationPage, setPaginationPage] = useState(1)
  const paginationPageCount = Math.max(1, Math.ceil(filteredRows.length / 10))
  const visibleAlmostOutRows = filteredRows.slice((Math.min(paginationPage, paginationPageCount) - 1) * 10, Math.min(paginationPage, paginationPageCount) * 10)
  useEffect(() => { setPaginationPage(1) }, [filters, tableSort])
  useEffect(() => { if (paginationPage > paginationPageCount) setPaginationPage(paginationPageCount) }, [paginationPage, paginationPageCount])

  const visiblePageIds = visibleAlmostOutRows.map((row) => row.id)
  const selectedRows = rows.filter((row) => selectedIds.includes(row.id))
  const pageSelected = visiblePageIds.length > 0 && visiblePageIds.every((id) => selectedIds.includes(id))

  function toggleSelected(id) {
    setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id])
  }
  function toggleVisible() {
    setSelectedIds((current) => pageSelected
      ? current.filter((id) => !visiblePageIds.includes(id))
      : [...new Set([...current, ...visiblePageIds])])
  }

  async function handleBulkAction(action) {
    if (bulkBusy || (action !== 'restore' && !selectedRows.length)) return
    if (action === 'export') {
      exportAlmostOutRows(selectedRows)
      return
    }
    if (action === 'hide' && !window.confirm(`Verwijder ${selectedRows.length} melding(en) uit Bijna op? De voorraadartikelen blijven bestaan en verborgen meldingen kunnen worden hersteld.`)) return
    setBulkBusy(true)
    try {
      if (action === 'shopping') {
        const count = await moveAlmostOutToShopping(selectedRows)
        showFeedback({ variant: 'success', message: `${count} artikel(en) naar Boodschappen overgezet en uit Bijna op verwijderd.` })
      } else {
        if (action === 'hide') await hideAlmostOutRows(selectedRows)
        else await restoreAlmostOutRows()
        const householdId = await resolveHouseholdId()
        const response = await fetchJsonWithAuth(`/api/households/${encodeURIComponent(householdId)}/almost-out`)
        const payload = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(payload?.detail || 'Bijna op kon niet worden bijgewerkt')
        setItems(Array.isArray(payload.items) ? payload.items : [])
        setSelectedIds([])
        showFeedback({ variant: 'success', message: action === 'hide' ? 'Geselecteerde meldingen verborgen. Voorraad is ongewijzigd.' : 'Verwijderingen ongedaan gemaakt.' })
      }
    } catch (err) {
      showFeedback({ variant: 'error', message: String(err?.message || 'Bulkverwerking mislukt') })
    } finally {
      // A partial transfer may already have succeeded before an error.
      // Re-read the authoritative list rather than leaving transferred
      // rows visible or silently discarding a user's selection.
      if (action === 'shopping') {
        try {
          const householdId = await resolveHouseholdId()
          const response = await fetchJsonWithAuth(`/api/households/${encodeURIComponent(householdId)}/almost-out`)
          if (response.ok) {
            const payload = await response.json()
            setItems(Array.isArray(payload.items) ? payload.items : [])
            setSelectedIds([])
          }
        } catch {
          // Keep the original transfer error; a later refresh reconciles.
        }
      }
      setBulkBusy(false)
    }
  }

  function handleFilterChange(key, value) {
    setFilters((current) => ({ ...current, [key]: value }))
  }

  return (
    <AppShell title="Bijna op" showExit={false}>
      <div style={{ display: 'grid', gap: '16px' }} data-testid="almost-out-page">
        <ScreenCard>
          <AlmostOutPredictionTerm onSaved={() => setRefreshTick((tick) => tick + 1)} />
          {showQualityExport ? (
            <Button type="button" variant="secondary" disabled={qualityBusy} onClick={downloadQualityProjection}>
              {qualityBusy ? 'Kwaliteitsmeting wordt uitgevoerd…' : 'Download kwaliteitsmeting Bijna op'}
            </Button>
          ) : null}
          <details className="rz-almost-out-filters">
            <summary>Meer filters en sortering</summary>
            {Object.entries({ productName: 'Productnaam', gpc: 'GPC', currentQuantity: 'Huidig', minStock: 'Minimum', idealStock: 'Streef', amountToBuy: 'Te kopen', packaging: 'Verpakking', location: 'Locatie' }).map(([key, label]) => (
              <label key={key}>{label}<input className="rz-input" value={filters[key]} onChange={event => handleFilterChange(key, event.target.value)} aria-label={'Filter op ' + label} /></label>
            ))}
            <label>Sorteren <select className="rz-input" value={tableSort.key} onChange={event => setTableSort({ key: event.target.value, direction: tableSort.direction })}>
              {Object.entries({ householdName: 'Artikelnaam', productName: 'Productnaam', gpc: 'GPC', currentQuantity: 'Huidig', minStock: 'Minimum', idealStock: 'Streef', amountToBuy: 'Te kopen', packaging: 'Verpakking', location: 'Locatie' }).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <label>Volgorde <select className="rz-input" value={tableSort.direction} onChange={event => setTableSort(current => ({ ...current, direction: event.target.value }))}><option value="asc">Oplopend</option><option value="desc">Aflopend</option></select></label>
          </details>
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}><label><input type="checkbox" checked={rows.length > 0 && rows.every(row => selectedIds.includes(row.id))} onChange={event => setSelectedIds(event.target.checked ? rows.map(row => row.id) : [])} disabled={bulkBusy || !rows.length} /> Alle rijen in de tabel</label></div>
          <Table tableClassName="rz-stock-table rz-data-table--sticky-header rz-data-table--sticky-filters" dataTestId="almost-out-table" tableStyle={{ tableLayout: 'fixed', width: buildTableWidth(tableWidths), minWidth: buildTableWidth(tableWidths) }}>
              <colgroup>
                <col style={{ width: `${tableWidths.select}px` }} />
                <col style={{ width: `${tableWidths.huishoudnaam}px` }} />
              </colgroup>
              <thead>
                <tr className="rz-table-header">
                  <th><input type="checkbox" aria-label="Selecteer alle zichtbare Bijna op-artikelen" checked={pageSelected} onChange={toggleVisible} disabled={bulkBusy || !visiblePageIds.length} /></th>
                  <ResizableHeaderCell columnKey="huishoudnaam" widths={tableWidths} onStartResize={startTableResize} sortable isSorted={tableSort.key === 'householdName'} sortDirection={tableSort.direction} onSort={() => setTableSort((current) => nextSortState(current, 'householdName', { householdName: 'asc', productName: 'asc', currentQuantity: 'desc', minStock: 'asc', idealStock: 'asc', amountToBuy: 'desc', packaging: 'asc', location: 'asc' }))}>Huishoudnaam</ResizableHeaderCell>
                </tr>
                <tr className="rz-table-filters">
                  <th />
                  <th><TableColumnFilter rows={rows} getValue={(row) => row.householdName} value={filters.householdName} onChange={(value) => handleFilterChange('householdName', value)} ariaLabel="Filter op artikel" /></th>
                </tr>
              </thead>
              <tbody>
                {filteredRows.length === 0 ? (
                  <tr><td colSpan={2}>{isLoading ? 'Bijna-op-artikelen laden…' : 'Er zijn op dit moment geen artikelen die aangevuld moeten worden.'}</td></tr>
                ) : visibleAlmostOutRows.map((row) => (
                  <tr key={row.id}>
                    <td><input type="checkbox" aria-label={`Selecteer ${row.householdName || row.primaryName}`} checked={selectedIds.includes(row.id)} onChange={() => toggleSelected(row.id)} disabled={bulkBusy} /></td>
                    <td>
                      <button type="button" className="rz-product-row-identity rz-almost-out-open" onClick={() => setDetailRow(row)} data-testid="almost-out-open-detail">
                        <CatalogArticleThumbnail imageUrl={row.imageUrl} productName={row.productName || row.primaryName} zoomEnabled={false} />
                        <span className="rz-almost-out-article-name">{row.householdName || row.primaryName}</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {paginationPageCount > 1 ? <Pagination page={Math.min(paginationPage, paginationPageCount)} pageCount={paginationPageCount} onPageChange={setPaginationPage} /> : null}
            <div className="rz-stock-table-actions" style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              <Button type="button" variant="secondary" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('export')}>Exporteren</Button>
              <Button type="button" variant="secondary" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('hide')}>Verwijderen</Button>
              <Button type="button" disabled={!selectedRows.length || bulkBusy} onClick={() => handleBulkAction('shopping')}>Naar Boodschappenlijst</Button>
            </div>
        </ScreenCard>
        <div className="rz-stock-table-actions" style={{ display: 'flex', justifyContent: 'flex-end', padding: '0 4px' }}>
          <Button type="button" variant="secondary" disabled={bulkBusy} onClick={() => handleBulkAction('restore')}>Verwijderingen ongedaan maken</Button>
        </div>
        {detailRow ? <AlmostOutDetailOverlay row={detailRow} locationTrackingEnabled={locationTrackingEnabled} onClose={() => setDetailRow(null)} /> : null}
      </div>
    </AppShell>
  )
}
