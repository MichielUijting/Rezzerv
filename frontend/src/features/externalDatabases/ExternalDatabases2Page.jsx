import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import DataTable from '../../ui/DataTable'
import Button from '../../ui/Button'
import { fetchJsonWithAuth, readStoredAuthContext, canCurrentUserPerform } from '../../lib/authSession'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import { useMobileAppViewport } from '../../app/mobileViewport'
import OffCandidatePanel from './OffCandidatePanel'
import Ed2GpcClassificationPanel from './Ed2GpcClassificationPanel'
import Ed2ArticleBarcodeAction from './Ed2ArticleBarcodeAction.jsx'
import Ed2ManualBarcodeEntry from './Ed2ManualBarcodeEntry'
import { displayEd2Gtin, ed2BarcodeIdentityState } from './ed2BarcodeIdentity.js'
import Ed2MatchPage from './Ed2MatchPage'
import ArticleManagementWorkQueue from './ArticleManagementWorkQueue'
import ClassificationWorkMonitor from './ClassificationWorkMonitor'
import ReceiptExclusions from './ReceiptExclusions'
import CombinedClassificationWorkspace from './CombinedClassificationWorkspace'
import ArticleSynonymsPage from '../articleSynonyms/ArticleSynonymsPage'
import ArticleRelationshipOverview from './ArticleRelationshipOverview'
import './externalDatabases.css'
import { buildArticleEnrichmentCsv } from './articleEnrichmentCsv.js'
import { readConflictWorkspace } from './ed2ConflictWorkspace.js'

const RETAILERS = { ah: 'Albert Heijn', albert_heijn: 'Albert Heijn', lidl: 'Lidl', jumbo: 'Jumbo', aldi: 'Aldi', plus: 'PLUS', picnic: 'Picnic' }
const STATUSES = { unlinked: 'Niet gekoppeld', classification_pending: 'Classificatie ontbreekt', linked: 'Gekoppeld' }
const columns = [
  { key: 'select', label: '', width: 54 },
  { key: 'receipt_line_text', label: 'Artikel', width: 320, sortable: true, filterable: true },
  { key: 'retailer', label: 'Winkelketen', width: 170, sortable: true, filterable: true },
  { key: 'receipt_article_number', label: 'Bonartikelnummer', width: 190, sortable: true, filterable: true },
  { key: 'article_code', label: 'Art./Barcode', width: 185, sortable: true, filterable: true,
    getSortValue: (row) => displayEd2Gtin(row.article_code || row.manual_barcode || ''),
    getFilterOptionValue: (row) => {
      const { barcodeConflict, catalogOwnerConflict } = ed2BarcodeIdentityState(row)
      return row.article_code && row.manual_barcode && (barcodeConflict || catalogOwnerConflict)
        ? `${row.article_code} · Handmatig: ${row.manual_barcode}`
        : displayEd2Gtin(row.article_code || row.manual_barcode || '')
    },
    getFilterValue: (row) => [row.article_code, row.manual_barcode,
      displayEd2Gtin(row.article_code || row.manual_barcode || '')].filter(Boolean).join(' '),
    filterPredicate: (row, filter) => [row.article_code, row.manual_barcode,
      displayEd2Gtin(row.article_code || row.manual_barcode || '')].filter(Boolean)
      .join(' ').toLowerCase().includes(String(filter).toLowerCase()),
    renderCell: (row) => {
      const { barcodeConflict, catalogOwnerConflict } = ed2BarcodeIdentityState(row)
      if (row.article_code && row.manual_barcode && (barcodeConflict || catalogOwnerConflict)) {
        return <span title={catalogOwnerConflict
          ? 'Dezelfde GTIN verwijst naar verschillende Catalogusproducten; afzonderlijk beoordelen.'
          : `Barcodeconflict: Catalogus ${row.article_code}; handmatig ${row.manual_barcode}. Geen automatische wijziging.`}>
          <span>{row.article_code}</span>
          <span style={{ display: 'block' }}>Handmatig: {row.manual_barcode}</span>
        </span>
      }
      // Identical, checksum-valid GTIN-13/14 identities need one ordinary
      // barcode display, never an extra conflict label or database mutation.
      const barcode = displayEd2Gtin(row.article_code || row.manual_barcode || '')
      return row.article_code ? barcode : (barcode
        ? <span title="Handmatig ingevoerde barcode; geen bevestigde Cataloguskoppeling">{barcode}</span>
        : '')
    } },
  { key: 'identity_status_label', label: 'Identificatie', width: 225,
    sortable: true, filterable: true,
    getSortValue: (row) => row.identity_status_label || 'Nog identificeren',
    renderCell: (row) => <span>
      <span>{row.identity_status_label || 'Nog identificeren'}</span>
      {row.automatic_match_review_reason ? <span
        className="rz-ed2-match-review-reason"
        role="note"
        title={row.automatic_match_review_reason}>
        <span aria-hidden="true">⚠</span>{' '}
        {row.automatic_match_review_reason}
      </span> : null}
    </span> },
  { key: 'link_status', label: 'GS1-class.', width: 210, sortable: true, filterable: true,
    filterLabel: 'Filter op GS1-class.',
    getSortValue: (row) => STATUSES[row.link_status] || STATUSES.unlinked,
    getFilterOptionValue: (row) => STATUSES[row.link_status] || STATUSES.unlinked,
    filterPredicate: (row, filter) => {
      const normalized = String(filter || '').trim().toLocaleLowerCase('nl')
      const label = STATUSES[row.link_status] || STATUSES.unlinked
      const target = label.toLocaleLowerCase('nl')
      // Een volledige statusnaam filtert exact. Zo toont 'Gekoppeld' niet óók 'Niet gekoppeld'.
      const exactName = Object.values(STATUSES).some((name) => name.toLocaleLowerCase('nl') === normalized)
      return exactName ? target === normalized : target.includes(normalized)
    },
    renderCell: (row) => STATUSES[row.link_status] || STATUSES.unlinked },
  { key: 'quantity_label', label: 'Gekocht aantal', width: 170, sortable: true, filterable: true },
]

export default function ExternalDatabases2Page() {
  const location = useLocation()
  const navigate = useNavigate()
  const { showFeedback } = useAppFeedback()
  const actor = readStoredAuthContext()
  const isPlatformSuperuser = Boolean(actor?.is_platform_superuser)
  const canMatch = Boolean(isPlatformSuperuser || actor?.is_frontteam)
    && canCurrentUserPerform('platform.external_products.link_existing', actor)
  const canManageExclusions = isPlatformSuperuser && actor?.context_type === 'system'
    && canCurrentUserPerform('platform.external_products.link_existing', actor)
  const conflictWorkspace = readConflictWorkspace(location.search, isPlatformSuperuser && canMatch)
  const focusedIdentityId = conflictWorkspace?.action === 'identify' ? conflictWorkspace.receiptItemId : ''
  const focusedMatchId = conflictWorkspace?.action === 'match' ? conflictWorkspace.receiptItemId : ''
  const selectedItemId = location.state?.selectedItemId || focusedIdentityId
  const restored = location.state?.ed2TableState
  const [items, setItems] = useState([])
  const [previewItems, setPreviewItems] = useState([])
  const fullTableNoticeShownRef = useRef(false)
  const [freshMatchingSelection, setFreshMatchingSelection] = useState(false)
  const [activeArea, setActiveArea] = useState(() => {
    // MobileAppChrome remounts its children when the breakpoint changes.
    // Keep the operator's selected workspace in route state, not component state.
    const savedArea = location.state?.ed2ActiveArea
    if (['identity', 'matching', 'classify', 'synonyms', 'workqueue', 'overview', 'exclusions'].includes(savedArea)
        && (savedArea !== 'matching' || canMatch)
        && (savedArea !== 'exclusions' || canManageExclusions)) return savedArea
    return conflictWorkspace?.area || (location.state?.ed2TableState || location.state?.selectedItemId ? 'identity' : null)
  })
  const [counts, setCounts] = useState({ unlinked: 0, classification_pending: 0, linked: 0 })
  const [filters, setFilters] = useState(() => restored?.filters || (conflictWorkspace?.barcode ? { article_code: displayEd2Gtin(conflictWorkspace.barcode) } : {}))
  const focusedIdentityOpened = useRef('')
  const [activeStatusCounter, setActiveStatusCounter] = useState(() => restored?.activeStatusCounter || '')
  const [tableSort, setTableSort] = useState(() => restored?.sort || { key: 'receipt_line_text', direction: 'asc' })
  const [tablePage, setTablePage] = useState(() => Math.max(1, Number(restored?.page) || 1))
  const [loading, setLoading] = useState(true)
  const [selectedItem, setSelectedItem] = useState(null)
  const [queueTaskFocus, setQueueTaskFocus] = useState(null)
  const [pendingScannedBarcode, setPendingScannedBarcode] = useState(() => {
    // Initialize BEFORE selecting the ED2 row, so the automatic conflict
    // overlay receives the scanned GTIN on its very first render.
    const receiptItemId = String(location.state?.selectedItemId || '')
    const value = String(location.state?.scannedBarcode || '').trim()
    return receiptItemId && value ? { receiptItemId, value } : null
  })
  // A transferred scan is only input for the existing confirmed ED2 workflow.
  // It must not write a Catalogus or household link during navigation.
  const [selectedIds, setSelectedIds] = useState([])
  const [pageIds, setPageIds] = useState([])
  const [filteredIds, setFilteredIds] = useState([])
  const [confirmUnlink, setConfirmUnlink] = useState(false)
  const [exportingEnrichment, setExportingEnrichment] = useState(false)
  const [unlinking, setUnlinking] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [materializing, setMaterializing] = useState(false)
  const [refreshVersion, setRefreshVersion] = useState(0)
  const [offLinkOutcome, setOffLinkOutcome] = useState(() => location.state?.offLinkOutcome || null)
  const isMobile = useMobileAppViewport()
  const returnState = { filters, activeStatusCounter, sort: tableSort, page: tablePage }

  function chooseArea(area) {
    if (area === 'matching' && !canMatch) return
    if (area === 'exclusions' && !canManageExclusions) return
    // An explicit choice starts a fresh check, unlike a breakpoint remount.
    setFreshMatchingSelection(area === 'matching' && activeArea !== 'matching')
    setActiveArea(area)
    // Persist across the mobile/desktop subtree replacement without a new URL
    // and without storing product data or credentials in browser storage.
    const params = new URLSearchParams(location.search)
    if (conflictWorkspace) for (const key of ['conflict_action', 'receipt', 'barcode']) params.delete(key)
    const search = params.toString()
    navigate(location.pathname + (search ? '?' + search : ''), {
      replace: true, state: { ...location.state, ed2ActiveArea: area },
    })
  }
  useEffect(() => {
    if (activeArea !== 'identity') return
    navigate(`${location.pathname}${location.search}`, {
      replace: true, state: { ...location.state, ed2TableState: returnState },
    })
  }, [filters, activeStatusCounter, tableSort, tablePage, activeArea])

  const onPageRowsChange = useCallback((rows) => {
    const ids = rows.map((row) => row.id)
    setPageIds((previous) => previous.length === ids.length && previous.every((id, index) => id === ids[index]) ? previous : ids)
  }, [])
  const onFilteredRowsChange = useCallback((rows) => {
    const ids = rows.map((row) => row.id)
    setFilteredIds((previous) => previous.length === ids.length && previous.every((id, index) => id === ids[index]) ? previous : ids)
  }, [])
  const selectedRows = useMemo(() => (loading ? previewItems : items)
    .filter((row) => selectedIds.includes(row.id)), [items, previewItems, selectedIds, loading])
  const counterFilteredItems = useMemo(() => activeStatusCounter
    ? items.filter((row) => row.link_status === activeStatusCounter) : items, [items, activeStatusCounter])
  const previewActive = loading && previewItems.length > 0
  const canUnlink = selectedRows.length > 0 && selectedRows.length <= 100
    && selectedRows.every((row) => Boolean(row.off_link_id))
  const recoverableRows = useMemo(() => items.filter((row) =>
    row.identity_repairable === true &&
    /^(?:[0-9]{8}|[0-9]{12,14})$/.test(String(row.manual_barcode || '').trim())
  ), [items])
  // No manual bulk selection required for historically saved, safe candidates.
  // Only the existing explicitly authorized POST may perform the repair.
  const repairRows = selectedRows.length ? selectedRows : loading ? [] : recoverableRows.slice(0, 50)
  const canMaterializeSaved = selectedRows.length <= 50
    && repairRows.length > 0 && repairRows.length <= 50
    && repairRows.every((row) =>
      row.identity_status !== 'review' &&
      /^(?:[0-9]{8}|[0-9]{12,14})$/.test(String(row.manual_barcode || '').trim()))
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedIds.includes(id))
  const allFilteredSelected = filteredIds.length > 0 && filteredIds.every((id) => selectedIds.includes(id))

  function togglePageSelection() {
    setSelectedIds((current) => allPageSelected
      ? current.filter((id) => !pageIds.includes(id))
      : [...new Set([...current, ...pageIds])])
  }

  function toggleAllFilteredSelection() {
    setSelectedIds((current) => allFilteredSelected
      ? current.filter((id) => !filteredIds.includes(id))
      : [...new Set([...current, ...filteredIds])])
  }

  const tableColumns = useMemo(() => columns.map((column) => column.key === 'select'
    ? { ...column, header: <input type="checkbox"
      aria-label="Alles op huidige pagina" checked={allPageSelected}
      disabled={(loading && !previewActive) || !pageIds.length || unlinking || deleting}
      onChange={togglePageSelection} /> }
    : column), [allPageSelected, pageIds, unlinking, deleting, loading])
  function notifyGlobalTablePending() {
    if (!loading || fullTableNoticeShownRef.current) return
    fullTableNoticeShownRef.current = true
    showFeedback({
      key: 'ed2-complete-table-loading',
      variant: 'info',
      title: 'De hele tabel wordt geladen',
      message: 'Zoeken, sorteren en filteren worden toegepast zodra alle artikelen beschikbaar zijn.',
      detail: 'Dit kan enkele seconden duren. Je kunt de eerste tien artikelen ondertussen gewoon gebruiken.',
      dismissMode: 'ok-only',
      testId: 'ed2-global-filter-wait',
    })
  }

  async function exportSelected(enrichment = false) {
    if (!selectedRows.length || (enrichment && (!isPlatformSuperuser || loading || exportingEnrichment))) return
    const rows = selectedRows
    let purchaseContext = {}
    if (enrichment) {
      if (rows.length > 3000) {
        showFeedback({ variant: 'warning', title: 'Selectie te groot',
          message: 'Selecteer maximaal 3000 artikelen per verrijkingsbestand.', dismissMode: 'ok-only' })
        return
      }
      setExportingEnrichment(true)
      const controller = new AbortController()
      const timeout = window.setTimeout(() => controller.abort(), 30000)
      try {
        const response = await fetchJsonWithAuth('/api/catalog/ed2/barcode-import/export-context', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
          body: JSON.stringify({ article_references: rows.map((row) => row.id) }),
        })
        const result = await response.json()
        if (!response.ok || !result.items || Array.isArray(result.items) || typeof result.items !== 'object') {
          throw new Error('Export niet bevestigd.')
        }
        purchaseContext = result.items
      } catch (error) {
        if (error.status !== 401) showFeedback({ variant: 'error', title: 'Export niet gelukt',
          message: 'De productgegevens konden niet worden opgehaald. Probeer het opnieuw.', dismissMode: 'ok-only' })
        return
      } finally {
        window.clearTimeout(timeout)
        setExportingEnrichment(false)
      }
    }
    const content = buildArticleEnrichmentCsv(rows, STATUSES, { enrichment, purchaseContext })
    const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = enrichment ? 'inhuis-artikelverrijking-v1.csv' : 'inhuis-artikel-classificeren-artikelen.csv'
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    if (enrichment) {
      const unavailable = rows.filter((row) => !Object.hasOwn(purchaseContext, row.id)).length
      if (unavailable) showFeedback({ variant: 'info', title: 'Export gereed',
        message: `Bij ${unavailable} van de ${rows.length} artikelen zijn geen productgegevens beschikbaar. Daar zijn de extra kolommen leeg.`,
        dismissMode: 'ok-only' })
    }
  }

  async function unlinkSelected() {
    if (!canUnlink || unlinking) return
    setConfirmUnlink(false)
    setUnlinking(true)
    setOffLinkOutcome(null)
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), 30000)
    try {
      const response = await fetchJsonWithAuth('/api/external-databases/off/unlink-selected', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
        body: JSON.stringify({ selections: selectedRows.map((row) => ({
          receipt_item_id: row.id, link_id: row.off_link_id,
        })) }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok || result.ok !== true || result.unlinked_articles !== selectedRows.length) {
        throw new Error(typeof result.detail === 'string' ? result.detail : 'Ontkoppelen is niet bevestigd.')
      }
      setSelectedIds([])
      setSelectedItem(null)
      setOffLinkOutcome({ status: 'success', message: `${result.unlinked_articles} bonartikel(en) ontkoppeld van OFF.` })
    } catch (err) {
      if (err.status !== 401) setOffLinkOutcome({ status: 'error', message: err.name === 'AbortError'
        ? 'Ontkoppeling niet bevestigd. Vernieuw de lijst om de actuele status te controleren.'
        : `Ontkoppeling niet bevestigd: ${err.message || 'Onbekende fout.'}` })
    } finally {
      window.clearTimeout(timeout)
      setUnlinking(false)
      setRefreshVersion((value) => value + 1)
    }
  }

  function confirmMaterializeSaved() {
    if (!canMaterializeSaved || materializing || deleting || unlinking) return
    const selections = repairRows.map((row) => ({
      receipt_item_id: row.id, gtin: String(row.manual_barcode).trim(),
    }))
    showFeedback({
      variant: 'warning',
      title: 'Bewaarde barcodes koppelen',
      message: selections.length + ' eerder opgeslagen barcode(s) aan de Catalogus koppelen?',
      detail: 'Uitsluitend eerder bewaarde barcodes worden verwerkt. Alle bestaande identiteiten worden opnieuw gecontroleerd. Bij één conflict wordt deze hele selectie teruggedraaid; bonnen, huishoudartikelen en voorraad blijven behouden.' + (selectedRows.length === 0 && recoverableRows.length > 50 ? ' Eerst worden maximaal 50 kandidaten verwerkt.' : ''),
      primaryActionLabel: 'Koppelen', secondaryActionLabel: 'Annuleren',
      testId: 'ed2-materialize-existing-confirm',
      onPrimaryAction: async () => {
        setMaterializing(true)
        try {
          const response = await fetchJsonWithAuth('/api/catalog/ed2/manual-barcodes/materialize-existing', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ selections }),
          })
          const result = await response.json().catch(() => ({}))
          if (!response.ok || result.ok !== true || result.processed !== selections.length) {
            throw new Error(typeof result.detail === 'string' ? result.detail
              : 'De bestaande barcodes konden niet volledig worden gekoppeld.')
          }
          setSelectedIds([])
          setSelectedItem(null)
          setRefreshVersion((value) => value + 1)
          showFeedback({
            variant: 'success', title: 'Catalogus bijgewerkt',
            message: result.catalog_links_created + ' barcode(s) gekoppeld; '
              + result.already_confirmed + ' waren al gekoppeld. '
              + result.catalog_products_created + ' nieuw(e) Catalogusproduct(en).',
          })
          return false
        } catch (error) {
          setRefreshVersion((value) => value + 1)
          showFeedback({
            variant: 'error', title: 'Niet gekoppeld',
            message: error.message || 'Er is een conflict; er is niets gewijzigd.',
          })
          return false
        } finally {
          setMaterializing(false)
        }
      },
    })
  }

  function confirmDeleteSelected() {
    if (!isPlatformSuperuser || !selectedRows.length || selectedRows.length > 100 || unlinking || deleting) return
    const count = selectedRows.length
    showFeedback({
      variant: 'warning',
      title: count === 1 ? 'Artikel verwijderen' : 'Artikelen verwijderen',
      message: count === 1
        ? 'Dit artikel verwijderen uit Artikel classificeren en de Catalogus?'
        : `${count} artikelen verwijderen uit Artikel classificeren en de Catalogus?`,
      detail: 'Kassabonnen en voorraad blijven bestaan. Een gedeeld Catalogusartikel wordt niet verwijderd.',
      primaryActionLabel: 'Verwijderen',
      secondaryActionLabel: 'Annuleren',
      testId: 'ed2-delete-confirmation',
      onPrimaryAction: async () => {
        setDeleting(true)
        const controller = new AbortController()
        const timeout = window.setTimeout(() => controller.abort(), 30000)
        try {
          const response = await fetchJsonWithAuth('/api/external-databases/articles/delete-selected', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            signal: controller.signal,
            body: JSON.stringify({ selections: selectedRows.map((row) => ({ receipt_item_id: row.id })) }),
          })
          const payload = await response.json().catch(() => ({}))
          if (!response.ok || payload.ok !== true || payload.removed_articles !== count) {
            throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Verwijderen is niet bevestigd.')
          }
          setSelectedIds([])
          setSelectedItem(null)
          setRefreshVersion((value) => value + 1)
          showFeedback({
            variant: 'success', title: 'Verwijderd',
            message: count === 1 ? 'Artikel verwijderd uit de overzichten.' : `${count} artikelen verwijderd uit de overzichten.`,
          })
          // The dialog provider would otherwise dismiss the new success overlay.
          return false
        } catch (err) {
          setRefreshVersion((value) => value + 1)
          showFeedback({
            variant: 'error', title: 'Niet verwijderd',
            message: err.name === 'AbortError'
              ? 'Geen bevestiging ontvangen. Vernieuw de lijst voordat je opnieuw probeert.'
              : (err.message || 'De artikelen konden niet veilig worden verwijderd.'),
          })
          // Keep the replacement error overlay visible instead of dismissing it.
          return false
        } finally {
          window.clearTimeout(timeout)
          setDeleting(false)
        }
      },
    })
  }

  useEffect(() => {
    const result = location.state?.offLinkOutcome
    if (!result) return
    // A link result is one-time navigation feedback, not a persistent part of
    // browser history. Consume it before a Back/Forward navigation can replay
    // old success messages (or claim that a link just happened again).
    setOffLinkOutcome(result)
    const nextState = { ...(location.state || {}) }
    delete nextState.offLinkOutcome
    navigate(`${location.pathname}${location.search}`, {
      replace: true,
      state: nextState,
    })
  }, [location.key, location.state?.offLinkOutcome])

  useEffect(() => {
    if (!offLinkOutcome?.message) return undefined
    showFeedback({ variant: offLinkOutcome.status === 'success' ? 'success' : (offLinkOutcome.status === 'warning' ? 'warning' : 'error'), message: offLinkOutcome.message })
    const timeout = window.setTimeout(() => setOffLinkOutcome(null), 4000)
    return () => window.clearTimeout(timeout)
  }, [offLinkOutcome, showFeedback])

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()
    async function load() {
      if (activeArea !== 'identity') return
      setLoading(true)
      setPreviewItems([])
      fullTableNoticeShownRef.current = false
      // Fully resolved first-page articles can be used immediately. Global
      // filters and counts remain deferred; restored filters never see a subset.
      const canPreview = tablePage === 1
        && tableSort.key === 'receipt_line_text' && tableSort.direction === 'asc'
        && !activeStatusCounter && !queueTaskFocus?.sourceId
        && !selectedItemId && selectedIds.length === 0
        && !Object.values(filters).some((value) => String(value || '').trim())
      if (canPreview) {
        try {
          const response = await fetchJsonWithAuth(
            '/api/external-databases/articles-preview?limit=10',
            { method: 'GET', signal: controller.signal },
          )
          if (response.ok) {
            const partial = await response.json()
            if (!cancelled && partial.first_page_ready === true && partial.all_articles_ready === false
                && Array.isArray(partial.items)
                && partial.items.length <= 10 && Number.isSafeInteger(partial.total)) {
              setPreviewItems(partial.items.map((item) => ({
                ...item,
                retailer: RETAILERS[item.retailer_code] || item.retailer_code || 'Onbekend',
                manual_barcode: item.manual_barcode || '',
              })))
            }
          }
        } catch {
          // A preview failure must never block the authoritative overview.
        }
      }
      if (controller.signal.aborted) return
      try {
        const response = await fetchJsonWithAuth(
          '/api/external-databases/articles-overview',
          { method: 'GET', signal: controller.signal },
        )
        const payload = await response.json()
        if (!response.ok || !Array.isArray(payload.items)
            || !Number.isSafeInteger(payload.total)
            || payload.total !== payload.items.length) {
          throw new Error('Het artikeloverzicht is niet volledig.')
        }
        if (!cancelled) {
          const loadedItems = payload.items.map((item) => ({
            ...item, retailer: RETAILERS[item.retailer_code] || item.retailer_code || 'Onbekend',
            manual_barcode: item.manual_barcode || '',
          }))
          setItems(loadedItems)
          setCounts(payload.counts || {
            unlinked: loadedItems.filter((item) => item.link_status === 'unlinked' || !item.link_status).length,
            classification_pending: loadedItems.filter((item) => item.link_status === 'classification_pending').length,
            linked: loadedItems.filter((item) => item.link_status === 'linked').length,
          })
          if (queueTaskFocus?.sourceId || selectedItemId) {
            const targetId = queueTaskFocus?.sourceId || selectedItemId
            const target = loadedItems.find((item) => item.id === targetId)
            // Focus the exact live receipt once, without re-opening a saved
            // detail on each refresh. Never select by the CSV's product name.
            if (targetId !== focusedIdentityId || focusedIdentityOpened.current !== targetId) {
              setSelectedItem(target || null)
              if (targetId === focusedIdentityId) {
                focusedIdentityOpened.current = targetId
                if (target) {
                  setFilters({ receipt_line_text: target.receipt_line_text, retailer: target.retailer,
                    ...(target.receipt_article_number ? { receipt_article_number: target.receipt_article_number } : {}) })
                  setActiveStatusCounter('')
                  setTablePage(1)
                } else {
                  showFeedback({ variant: 'warning', title: 'Bonartikel niet gevonden',
                    message: 'Het bonartikel is gewijzigd of bestaat niet meer. Controleer de actuele lijst.' })
                }
              }
            }
          }
        }
      } catch {
        if (!cancelled && !controller.signal.aborted) {
          showFeedback({ variant: 'error', message: 'De artikelen konden niet worden geladen.' })
        }
      } finally {
        if (!cancelled) {
          setPreviewItems([])
          setLoading(false)
        }
      }
    }
    void load()
    return () => { cancelled = true; controller.abort() }
  }, [selectedItemId, focusedIdentityId, queueTaskFocus?.sourceId, refreshVersion, activeArea, showFeedback])

  useEffect(() => {
    const scanned = String(location.state?.scannedBarcode || '').trim()
    if (!selectedItem || !scanned || selectedItem.id !== location.state?.selectedItemId) return
    setPendingScannedBarcode({ receiptItemId: selectedItem.id, value: scanned })
    const nextState = { ...(location.state || {}) }
    delete nextState.scannedBarcode
    delete nextState.scanSource
    navigate(location.pathname + location.search, { replace: true, state: nextState })
  }, [selectedItem?.id, location.state?.selectedItemId, location.state?.scannedBarcode, location.pathname, location.search, navigate])

  return (
    <AppShell title="Artikelbeheer" showExit={false}>
      <ScreenCard fullWidth>
        <h2>Artikelbeheer</h2>
        <ClassificationWorkMonitor activeArea={activeArea} onAreaChange={chooseArea}
          canMatch={canMatch} canManageExclusions={canManageExclusions} />
        {activeArea === 'workqueue' ? <ArticleManagementWorkQueue canMatch={canMatch}
          onOpenTask={(task) => {
            if (task.area === 'matching' && !canMatch) return
            setQueueTaskFocus(task)
            if (task.area === 'identity') {
              setSelectedItem(null)
              setSelectedIds([])
              // Filter on actual source attributes; source ID remains the
              // definitive selection so equal names never identify a task.
              setFilters({
                receipt_line_text: task.name,
                retailer: RETAILERS[task.retailer] || task.retailer,
                ...(task.number ? { receipt_article_number: task.number } : {}),
              })
              setActiveStatusCounter('')
              setTablePage(1)
            }
            chooseArea(task.area)
          }} /> : null}
        {activeArea === 'matching' && canMatch
          ? <Ed2MatchPage forceNewCheckOnEntry={freshMatchingSelection}
            focusedReceiptItemId={focusedMatchId} manualReviewOnly={conflictWorkspace?.action === 'match'} initialReceiptItemId={queueTaskFocus?.area === 'matching' ? queueTaskFocus.sourceId : ''} /> : null}
        {activeArea === "classify" ? <CombinedClassificationWorkspace
          key={queueTaskFocus?.area === 'classify' ? queueTaskFocus.productId : 'classify'}
          initialProductId={queueTaskFocus?.area === 'classify' ? queueTaskFocus.productId : ''} /> : null}
        {activeArea === "synonyms" ? <ArticleSynonymsPage
          key={queueTaskFocus?.area === 'synonyms' ? queueTaskFocus.productId : 'synonyms'}
          embedded initialArticleId={queueTaskFocus?.area === 'synonyms' ? queueTaskFocus.productId : ''} /> : null}
        {activeArea === "overview" ? <ArticleRelationshipOverview /> : null}
        {activeArea === "exclusions" && canManageExclusions ? <ReceiptExclusions /> : null}
        {activeArea === 'identity' ? <div id="ed2-work-table" className="rz-external-receipt-overview">
        <div className="rz-external-ed2-counters" aria-label="Artikelstatussen">
          {Object.entries(STATUSES).map(([status, label]) => <Button
            key={status} type="button" variant="secondary"
            className={`rz-external-ed2-counter--${status}${activeStatusCounter === status ? ' rz-external-ed2-counter--active' : ''}`}
            aria-pressed={activeStatusCounter === status}
            onClick={() => { notifyGlobalTablePending(); setActiveStatusCounter((previous) => previous === status ? '' : status)
              setTablePage(1)
              setFilters((previous) => ({ ...previous, link_status: '' })) }}
          disabled={loading && !previewActive}
          >{label}: {loading ? '...' : (counts[status] || 0)}</Button>)}
        </div>
        <p className="rz-external-databases-muted">
          Identificatie en GS1-classificatie zijn onafhankelijk.
          Dubbelklik op een bonartikel om een passende Cataloguskoppeling te beoordelen.
        </p>
        <div className="rz-mobile-table-select-row">
          <label><input type="checkbox" checked={allFilteredSelected} disabled={loading || !filteredIds.length || unlinking || deleting}
            onChange={toggleAllFilteredSelection} /> Alle artikelen op alle pagina’s</label>
        </div>
        {previewActive ? <p role="status">De eerste tien artikelen zijn klaar voor gebruik. De overige artikelen en globale tellers worden geladen.</p> : null}
        <DataTable
          columns={tableColumns}
          data={previewActive ? previewItems : counterFilteredItems}
          serverSide={previewActive}
          onPageRowsChange={onPageRowsChange}
          onFilteredRowsChange={onFilteredRowsChange}
          filterState={filters}
          onFilterChange={(key, value) => { notifyGlobalTablePending(); setFilters((previous) => ({ ...previous, [key]: value })); setTablePage(1) }}
          sortState={tableSort}
          onSortChange={(value) => { notifyGlobalTablePending(); setTableSort(value); setTablePage(1) }}
          pageState={tablePage}
          onPageChange={setTablePage}
          pageReady={!loading || previewActive}
          getRowKey={(item) => item.id}
          defaultSort={{ key: 'receipt_line_text', direction: 'asc' }}
          emptyMessage={loading ? 'Artikelen laden...' : 'Geen artikelen voor de gekozen filters.'}
          dataTestId="external-databases-2-table"
          renderRow={(item) => <tr key={item.id}
            tabIndex={0}
            aria-selected={selectedItem?.id === item.id}
            className={selectedItem?.id === item.id ? 'rz-row-selected' : ''}
            onClick={() => { if ((!loading || previewActive) && isMobile) setSelectedItem(item) }}
            onDoubleClick={() => { if ((!loading || previewActive) && !isMobile) setSelectedItem(item) }}
            onKeyDown={(event) => {
              if ((loading && !previewActive) || event.target !== event.currentTarget) return
              if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelectedItem(item) }
            }}
          >{columns.map((column) => <td key={column.key}>
            {column.key === 'select' ? <input type="checkbox" aria-label={`Selecteer ${item.receipt_line_text}`}
              checked={selectedIds.includes(item.id)} disabled={(loading && !previewActive) || unlinking || deleting}
              onClick={(event) => event.stopPropagation()}
              onDoubleClick={(event) => event.stopPropagation()}
              onChange={() => setSelectedIds((current) => current.includes(item.id)
                ? current.filter((id) => id !== item.id) : [...current, item.id])} />
              : typeof column.renderCell === 'function' ? column.renderCell(item) : item[column.key]}
          </td>)}</tr>}
        />
        <div className="rz-mobile-table-bulk-actions rz-external-ed2-bulk-actions">
          <span>Geselecteerd: {selectedIds.length}</span>
          <Button type="button" variant="secondary" disabled={!selectedRows.length || unlinking || deleting}
            onClick={() => exportSelected()}>Exporteren</Button>
          {isPlatformSuperuser && !isMobile ? <Button type="button" variant="secondary"
            disabled={!selectedRows.length || loading || unlinking || deleting || exportingEnrichment}
            onClick={() => exportSelected(true)}>{exportingEnrichment ? 'Exporteren...' : 'Exporteren voor ChatGPT'}</Button> : null}
          {isPlatformSuperuser ? <Button type="button" variant="secondary"
            onClick={() => navigate('/externe-databases-2/importeren',
              { state: { ed2TableState: returnState } })}>Importeren</Button> : null}
          <Button type="button" variant="secondary"
            disabled={!canMaterializeSaved || unlinking || deleting || materializing}
            onClick={confirmMaterializeSaved}>
            {materializing ? 'Herstellen...' : 'Bewaarde barcodes koppelen'}
          </Button>
          {recoverableRows.length > 0 ? <span role="status">
            {recoverableRows.length} bewaarde barcode(s) wachten op Catalogusherstel.
            Zonder selectie worden maximaal 50 artikelen voorgesteld.
          </span> : null}
          <Button type="button" variant="secondary" disabled={!canUnlink || unlinking || deleting || materializing}
            onClick={() => setConfirmUnlink(true)}>{unlinking ? 'Ontkoppelen...' : 'Ontkoppelen'}</Button>
          {isPlatformSuperuser ? <Button type="button" variant="secondary"
            disabled={!selectedRows.length || selectedRows.length > 100 || unlinking || deleting}
            onClick={confirmDeleteSelected}>{deleting ? 'Verwijderen...' : 'Verwijderen'}</Button> : null}
        </div>
        {selectedRows.length > 0 && !canUnlink ? <p className="rz-external-databases-muted">
          Ontkoppelen is alleen mogelijk voor geselecteerde OFF-koppelingen (maximaal 100 tegelijk).
          Exporteren kan voor alle geselecteerde artikelen.
        </p> : null}
        {selectedItem?.link_status === 'classification_pending'
          && selectedItem.pending_global_product_id && selectedItem.off_link_id
          ? <div key={selectedItem.id}>
            <Ed2GpcClassificationPanel item={selectedItem}
              onClassified={(message) => {
                setSelectedItem(null)
                setSelectedIds([])
                setActiveStatusCounter('')
                setFilters((previous) => ({ ...previous, link_status: '' }))
                setOffLinkOutcome({ status: 'success', message })
                setRefreshVersion((value) => value + 1)
              }} />
            <section className="rz-external-receipt-detail" aria-label="Artikelidentiteit bevestigen">
              {isMobile ? <Ed2ArticleBarcodeAction item={selectedItem} onSaved={(outcome) => {
                setSelectedItem(null)
                setPendingScannedBarcode(null)
                setOffLinkOutcome(outcome)
                setRefreshVersion((value) => value + 1)
              }} /> : null}
              <Ed2ManualBarcodeEntry item={selectedItem} scannedBarcode={pendingScannedBarcode}
                onSaved={(outcome) => {
                  setSelectedItem(null)
                  setSelectedIds([])
                  setPendingScannedBarcode(null)
                  setOffLinkOutcome(outcome)
                  setRefreshVersion((value) => value + 1)
                }} />
            </section>
          </div>
          : selectedItem ? <div key={selectedItem.id}>
            <OffCandidatePanel item={selectedItem} returnState={returnState} preScannedBarcode={pendingScannedBarcode}
            onLinkOutcome={(outcome) => {
              setOffLinkOutcome(outcome)
              setSelectedItem(null)
              setSelectedIds([])
              // Keep the user's existing filters, sort order and page after
              // saving; the refreshed list determines whether a row remains visible.
              // Re-read canonical ED2 statuses; never infer successful linkage from a preview.
              setRefreshVersion((value) => value + 1)
            }} /></div> : null}
        </div> : null}
        {confirmUnlink ? <div className="rz-modal-backdrop">
          <div className="rz-modal-card" role="alertdialog" aria-modal="true" aria-labelledby="ed2-unlink-confirm">
            <p className="rz-modal-text" id="ed2-unlink-confirm">
              Weet u zeker dat u {selectedRows.length} bonartikel(en) wilt ontkoppelen van OFF?
            </p>
            <div className="rz-modal-actions">
              <Button type="button" variant="secondary" onClick={() => setConfirmUnlink(false)}>Annuleren</Button>
              <Button type="button" onClick={unlinkSelected}>OK</Button>
            </div>
          </div>
        </div> : null}
      </ScreenCard>
    </AppShell>
  )
}
