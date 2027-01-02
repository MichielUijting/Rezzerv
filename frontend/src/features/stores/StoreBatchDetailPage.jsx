import SelectField from '../../ui/SelectField.jsx'
import { locationCapabilities, normalizeLocationTrackingLevel, locationColumnVisible } from '../onboarding/locationTrackingPolicy.js'
import TableColumnFilter from '../../ui/TableColumnFilter.jsx'
import { isExactTableFilter, matchesTableFilter, tableFilterDisplayValue } from '../../ui/dataTableFilter.js'
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { useMobileAppViewport } from '../../app/mobileViewport.js'
import '../receipts/mobileReceipts.css'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import Table from '../../ui/Table'
import Tabs from '../../ui/Tabs'
import Button from '../../ui/Button'
import MobileModuleHeader from '../../ui/MobileModuleHeader.jsx'
import Select from '../../ui/Select.jsx'
import { MobilePaginationControls, useMobilePagination } from '../../ui/MobilePagination.jsx'
import Pagination from '../../ui/Pagination.jsx'
import { getStoreImportSimplificationLabel } from '../settings/services/storeImportSimplificationService'
import { nextSortState, sortItems, sortOptionObjects } from '../../ui/sorting'
import {
  buildActiveLocationOptions,
  buildSelectableLocationIds,
  isLocationSelectionValid,
} from './unpackingLocationPolicy.js'
import { buildTableWidth, ResizableHeaderCell, useResizableColumnWidths } from '../../ui/resizableTable.jsx'
import {
  articleFallbackOptions,
  articleLabel,
  batchStatusLabel,
  buildBatchTitle,
  fetchJson,
  normalizeErrorMessage,
  providerLabel,
  StoreArticleSelector,
} from './storeImportShared'
import { useAppFeedback } from '../../ui/AppFeedbackProvider'
import BarcodeIdentityField from '../barcodes/BarcodeIdentityField.jsx'
import ArticleBarcodeScanAction from '../barcodes/ArticleBarcodeScanAction.jsx'
import { isHouseholdAdminFromContext, isFrontteamMemberFromContext, readStoredAuthContext } from '../../lib/authSession.js'
import {
  DIRECT_CONSUMPTION,
  STOCK,
  fetchInventoryHandlingByArticleIds,
  fetchInventoryHandlingOverridesByLineIds,
  lineInventoryHandlingPresentation,
  resolveEffectiveLineDestination,
  saveInventoryHandlingOverride,
} from '../receipts/dayArticleHandling.js'

const STATUS_FILTERS = [
  { key: 'all', label: 'Alles' },
  { key: 'ready', label: 'Klaar' },
  { key: 'action_needed', label: 'Actie nodig' },
  { key: 'ignored', label: 'Genegeerd' },
  { key: 'processed', label: 'Verwerkt' },
]


const MAPPING_FILTERS = sortOptionObjects([
  { key: 'all', label: 'Alles' },
  { key: 'known', label: 'Bekende mapping' },
  { key: 'new', label: 'Nieuwe mapping' },
  { key: 'unknown', label: 'Onbekend artikel' },
])

const LOCATION_FILTERS = sortOptionObjects([
  { key: 'all', label: 'Alles' },
  { key: 'filled', label: 'Locatie ingevuld' },
  { key: 'missing', label: 'Locatie ontbreekt' },
])

function countUniqueNewMappings(lines) {
  const ids = new Set()
  lines.forEach((line) => {
    if (line?.matched_household_article_id && !line?.suggested_household_article_id) {
      ids.add(String(line.id))
    }
  })
  return ids.size
}

function formatDutchQuantityNumber(value) {
  if (value === null || value === undefined || value === '') return ''
  return String(value).replace('.', ',')
}

function formatDutchReceiptQuantity(value, unit) {
  return [formatDutchQuantityNumber(value), unit].filter(Boolean).join(' ')
}

function detailValue(value, fallback = 'Niet van toepassing') {
  if (value === undefined || value === null || value === '') return fallback
  return String(value)
}

function formatReceiptLineLabel(value) {
  const normalized = String(value || '').trim()
  if (!normalized) return '-'
  return normalized
    .toLocaleLowerCase('nl-NL')
    .replace(/(^|[\s\-/])(\p{L})/gu, (match, prefix, letter) => `${prefix}${letter.toLocaleUpperCase('nl-NL')}`)
}




function standardProductLabel(line) {
  return String(
    line?.matched_global_product_name ||
    line?.global_product_name ||
    line?.standard_product_name ||
    line?.standardized_article_name ||
    ''
  ).trim()
}

function standardProductDetail(line) {
  return standardProductLabel(line)
}


function firstTextValue(...values) {
  for (const value of values) {
    if (value == null) continue
    if (typeof value === 'object') {
      const nested = firstTextValue(value.name, value.label, value.title)
      if (nested) return nested
      continue
    }
    const text = String(value).trim()
    if (text) return text
  }
  return ''
}


function spaceLocationOptions(locationOptions) {
  const bySpace = new Map()
  ;(locationOptions || []).forEach((location) => {
    if (location?.type !== 'space') return
    bySpace.set(String(location.space_id || location.id), location)
  })
  return sortOptionObjects([...bySpace.values()], (location) => location?.label || '')
}

function sublocationOptionsForSpace(locationOptions, spaceId) {
  const key = String(spaceId || '')
  return sortOptionObjects(
    (locationOptions || []).filter((location) => location?.type === 'sublocation' && String(location.space_id || '') === key),
    (location) => location?.sublocation_label || location?.label || ''
  )
}

function deriveLineSelectionState({
  line,
  draft,
  validLocationIds,
  processingStatus,
  locationTrackingLevel,
}) {
  const effectiveArticleId = String(draft?.articleId || '')
  const effectiveGlobalProductId = String(line?.matched_global_product_id || '')
  const effectiveRawArticleName = String(line?.article_name_raw || '').trim()
  const effectiveArticleGroupId = String(draft?.articleGroupId || '')
  const effectiveLocationId = String(draft?.locationId || '')
  const effectiveQuantity = Number(line?.quantity_raw ?? 0)

  const hasValidArticle = Boolean(effectiveArticleId)
  const hasValidProductOrArticle = Boolean(effectiveArticleId || effectiveGlobalProductId)
  const hasProcessSource = Boolean(effectiveArticleId || effectiveGlobalProductId || effectiveRawArticleName)
  const hasArticleGroup = Boolean(effectiveArticleGroupId)
  const hasValidQuantity = Number.isFinite(effectiveQuantity) && effectiveQuantity > 0
  const hasValidLocation = isLocationSelectionValid(
    locationTrackingLevel,
    effectiveLocationId,
    validLocationIds,
  )
  const isProcessable = hasProcessSource
    && hasValidQuantity
    && hasValidLocation
    && processingStatus !== 'processed'

  return {
    effectiveArticleId,
    effectiveGlobalProductId,
    effectiveRawArticleName,
    effectiveArticleGroupId,
    effectiveLocationId,
    effectiveQuantity,
    hasValidArticle,
    hasValidProductOrArticle,
    hasProcessSource,
    hasArticleGroup,
    hasValidQuantity,
    hasValidLocation,
    isProcessable,
  }
}

function buildReceiptLineDetailPath(batchId, lineId) {
  return `/kassabonnen/batch/${encodeURIComponent(batchId)}/regel/${encodeURIComponent(lineId)}`
}

function buildBatchDetailPath(batchId) {
  return `/kassabonnen/batch/${encodeURIComponent(batchId)}`
}

export function StoreBatchDetailContent({ batchIdOverride = '', embedded = false }) {
  const navigate = useNavigate()
  const routeLocation = useLocation()
  const isMobileViewport = useMobileAppViewport()
  const params = useParams()
  const batchId = batchIdOverride || params.batchId || ''
  const receiptLineId = String(params.receiptLineId || '').trim()
  const isReceiptLineDetail = Boolean(receiptLineId)
  const [household, setHousehold] = useState(null)
  const locationTrackingLevel = normalizeLocationTrackingLevel(household?.product_configuration?.location_tracking_level ?? household?.location_tracking_level, household ? 'exact' : 'none')
  const { locationTrackingEnabled, sublocationTrackingEnabled } = locationCapabilities(locationTrackingLevel)
  const [providers, setProviders] = useState([])
  const [batch, setBatch] = useState(null)
  const [articleOptions, setArticleOptions] = useState(articleFallbackOptions)
  const [articleGroupOptions, setArticleGroupOptions] = useState([])
  const [newArticleGroupLineId, setNewArticleGroupLineId] = useState('')
  const [newArticleGroupName, setNewArticleGroupName] = useState('')
  const [isCreatingArticleGroup, setIsCreatingArticleGroup] = useState(false)
  const [locationOptions, setLocationOptions] = useState([])
  const [inventoryHandlingByArticleId, setInventoryHandlingByArticleId] = useState({})
  const [inventoryHandlingOverridesByLineId, setInventoryHandlingOverridesByLineId] = useState({})
  const handlingReconcileRef = useRef(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [isLoading, setIsLoading] = useState(true)
  const [busyLineId, setBusyLineId] = useState('')
  const [isProcessingBatch, setIsProcessingBatch] = useState(false)
  const [lastProcessResult, setLastProcessResult] = useState(null)
  const [batchDiagnostics, setBatchDiagnostics] = useState(null)
  const [lineDrafts, setLineDrafts] = useState({})
  const [lineSaveState, setLineSaveState] = useState({})
  const [quantityDrafts, setQuantityDrafts] = useState({})
  const [barcodeDrafts, setBarcodeDrafts] = useState({})
  const [barcodeStates, setBarcodeStates] = useState({})
  const [barcodeSaveConfirm, setBarcodeSaveConfirm] = useState(null)
  const [activeDetailLineId, setActiveDetailLineId] = useState(receiptLineId)
  const [selectedLineIds, setSelectedLineIds] = useState([])
  const [activeSummaryFilter, setActiveSummaryFilter] = useState('all')
  const [searchValue, setSearchValue] = useState('')
  const [locationPickerLineId, setLocationPickerLineId] = useState('')
  const [locationPickerSearch, setLocationPickerSearch] = useState('')
  const [locationPickerMode, setLocationPickerMode] = useState('single')
  const [locationPickerSaveMode, setLocationPickerSaveMode] = useState('legacy')
  const [activeLocationSpaceId, setActiveLocationSpaceId] = useState('')
  const [pendingDefaultLocationChoice, setPendingDefaultLocationChoice] = useState(null)
  const [locationCreateMode, setLocationCreateMode] = useState('')
  const [newLocationName, setNewLocationName] = useState('')
  const [isCreatingLocation, setIsCreatingLocation] = useState(false)
  const locationHoverTimerRef = useRef(null)
  const previousReceiptLineIdRef = useRef(receiptLineId || '')

  const [statusFilter, setStatusFilter] = useState('all')
  const [mappingFilter, setMappingFilter] = useState('all')
  const [locationFilter, setLocationFilter] = useState('')
  const [tableSort, setTableSort] = useState({ key: 'bonartikel', direction: 'asc' })
  const [processConfirm, setProcessConfirm] = useState(null)
  useEffect(() => {
    if (!locationTrackingEnabled) {
      setLocationFilter('')
      setTableSort(current => current.key === 'locatie' ? { key: 'bonartikel', direction: 'asc' } : current)
      setLocationPickerLineId('')
      setPendingDefaultLocationChoice(null)
    }
  }, [locationTrackingEnabled])
  const storeBatchTableColumns = useMemo(() => ([
    { key: 'select', width: 44 },
    { key: 'bonartikel', width: 360 },
    { key: 'aantal', width: 110 },
    { key: 'locatie', width: 260 },
    { key: 'gekoppeld', width: 320 },
  ]).filter(column => locationColumnVisible(column.key, locationTrackingLevel)), [locationTrackingLevel])
  const lineColumnDefaults = useMemo(() => Object.fromEntries(storeBatchTableColumns.map(({ key, width }) => [key, width])), [storeBatchTableColumns])
  const { widths: lineColumnWidths, startResize: startLineResize } = useResizableColumnWidths(lineColumnDefaults)

  const providersByCode = useMemo(
    () => Object.fromEntries(providers.map((provider) => [provider.code, provider])),
    [providers],
  )

  const activeProviderCode = batch?.store_provider_code || null
  const activeProvider = activeProviderCode ? providersByCode[activeProviderCode] || null : null
  const validLocationIds = useMemo(() => buildSelectableLocationIds(locationOptions), [locationOptions])
  const isViewer = Boolean(household?.is_viewer)


  const { showFeedback } = useAppFeedback()
  useEffect(() => { if (error) showFeedback({ variant: 'error', message: error }) }, [error, showFeedback])
  useEffect(() => { if (status) showFeedback({ variant: 'success', message: status }) }, [status, showFeedback])


  function barcodeInitialValue(line) {
    return firstTextValue(line?.barcode, line?.gtin, line?.primary_gtin, line?.matched_global_product_gtin)
  }

  function updateBarcodeDraft(lineId, value) {
    setBarcodeDrafts((current) => ({ ...current, [lineId]: value }))
    setBarcodeStates((current) => ({
      ...current,
      [lineId]: {
        status: 'idle',
        message: '',
        gtin: '',
        matchStatus: '',
        productName: '',
        globalProductId: '',
      },
    }))
  }

  async function validateReceiptLineBarcode(lineId, overrideValue = null) {
    const value = String(overrideValue ?? barcodeDrafts[lineId] ?? '').trim()
    if (!value) {
      setBarcodeStates((current) => ({ ...current, [lineId]: { status: 'warning', message: 'Vul eerst een GTIN in.' } }))
      showUitpakkenFeedback('warning', 'Vul eerst een GTIN in.', { key: `barcode-empty-${lineId}-${Date.now()}` })
      return
    }
    setBarcodeStates((current) => ({ ...current, [lineId]: { status: 'loading', message: 'GTIN controleren…' } }))
    try {
      const validation = await fetchJson('/api/barcodes/validate', {
        method: 'POST',
        body: JSON.stringify({ value, declared_type: 'gtin' }),
      })
      if (!validation?.valid) {
        const message = validation?.message || validation?.reason || 'Dit is geen geldige GTIN-8, 12, 13 of 14.'
        setBarcodeStates((current) => ({ ...current, [lineId]: { status: 'error', message } }))
        showUitpakkenFeedback('error', message, { key: `barcode-invalid-${lineId}-${Date.now()}` })
        return
      }
      const lookup = await fetchJson(`/api/barcodes/${encodeURIComponent(validation.normalized_value || value)}`)
      const matchStatus = String(lookup?.match_status || '')
      if (matchStatus === 'matched') {
        const productName = firstTextValue(
          lookup?.product?.name,
          'bekend universeel artikel'
        )
        const globalProductId = String(
          lookup?.product?.global_product_id || ''
        ).trim()
        const normalizedGtin = String(
          lookup?.gtin || validation.normalized_value || value
        ).trim()
        const message = `Geldige GTIN. Gevonden: ${productName}.`
        setBarcodeStates((current) => ({
          ...current,
          [lineId]: {
            status: 'success',
            message,
            productName,
            gtin: normalizedGtin,
            matchStatus,
            globalProductId,
            product: lookup?.product || null,
          },
        }))
        const line = (batch?.lines || []).find(
          (item) => String(item.id) === String(lineId)
        )
        setBarcodeSaveConfirm({
          lineId: String(lineId),
          gtin: normalizedGtin,
          articleName: String(line?.article_name_raw || '').trim(),
          globalProductId,
          productName,
          matchStatus,
        })
      } else if (matchStatus === 'conflict') {
        const message = 'Conflict: deze GTIN verwijst naar meerdere universele artikelen. Er is niets gewijzigd.'
        setBarcodeStates((current) => ({ ...current, [lineId]: { status: 'error', message } }))
        showUitpakkenFeedback('error', message, { key: `barcode-conflict-${lineId}-${Date.now()}` })
      } else if (
        matchStatus === 'incomplete'
        || matchStatus === 'not_found'
      ) {
        const line = (batch?.lines || []).find(
          (item) => String(item.id) === String(lineId)
        )
        const articleName = String(
          line?.article_name_raw || ''
        ).trim()
        const normalizedGtin = String(
          lookup?.gtin || validation.normalized_value || value
        ).trim()
        const productName = firstTextValue(
          lookup?.product?.name,
          articleName,
          'Nieuw catalogusproduct'
        )
        const globalProductId = String(
          lookup?.product?.global_product_id || ''
        ).trim()
        const message = 'De barcode is geldig.'
        setBarcodeStates((current) => ({
          ...current,
          [lineId]: {
            status: 'success',
            message,
            productName,
            gtin: normalizedGtin,
            matchStatus,
            globalProductId,
            product: lookup?.product || null,
          },
        }))
        setBarcodeSaveConfirm({
          lineId: String(lineId),
          gtin: normalizedGtin,
          articleName,
          globalProductId,
          productName,
          matchStatus,
        })
      }
    } catch (lookupError) {
      const message = normalizeErrorMessage(lookupError?.message || lookupError)
      setBarcodeStates((current) => ({ ...current, [lineId]: { status: 'error', message } }))
      showUitpakkenFeedback('error', message, { key: `barcode-error-${lineId}-${Date.now()}` })
    }
  }

  async function linkReceiptLineBarcode(line, draft) {
    const lineId = String(line?.id || '')
    const state = barcodeStates[lineId] || {}
    const householdArticleId = String(
      draft?.articleId || ''
    ).trim()
    const gtin = String(state.gtin || '').trim()
    const globalProductId = String(
      state.globalProductId || ''
    ).trim()

    if (!householdArticleId) {
      showUitpakkenFeedback(
        'warning',
        'Het technische voorraadartikel bestaat nog niet.',
        { key: `barcode-link-no-article-${lineId}` }
      )
      return
    }

    if (
      state.matchStatus !== 'matched'
      || !gtin
      || !globalProductId
    ) {
      showUitpakkenFeedback(
        'warning',
        'Controleer eerst een bekende, complete GTIN.',
        { key: `barcode-link-no-match-${lineId}` }
      )
      return
    }

    setBusyLineId(lineId)

    try {
      const result = await fetchJson(
        `/api/barcodes/${encodeURIComponent(gtin)}/household-article-link`,
        {
          method: 'POST',
          body: JSON.stringify({
            purchase_import_line_id: lineId,
            household_article_id: householdArticleId,
            global_product_id: globalProductId,
          }),
        }
      )

      await refreshBatch(batch.batch_id)

      const message = result?.idempotent
        ? 'Het voorraadartikel was al aan dit universele artikel gekoppeld.'
        : 'Het voorraadartikel is aan het universele artikel gekoppeld.'

      setBarcodeStates((current) => ({
        ...current,
        [lineId]: {
          ...(current[lineId] || {}),
          status: 'success',
          message,
          linkedHouseholdArticleId: householdArticleId,
        },
      }))

      showUitpakkenFeedback(
        'success',
        message,
        {
          key: `barcode-link-success-${lineId}-${Date.now()}`,
        }
      )
    } catch (linkError) {
      const message = normalizeErrorMessage(
        linkError?.message || linkError
      )

      setBarcodeStates((current) => ({
        ...current,
        [lineId]: {
          ...(current[lineId] || {}),
          status: 'error',
          message,
        },
      }))

      showUitpakkenFeedback(
        'error',
        message,
        {
          key: `barcode-link-error-${lineId}-${Date.now()}`,
        }
      )
    } finally {
      setBusyLineId('')
    }
  }

  async function saveConfirmedReceiptLineBarcode() {
    const confirmation = barcodeSaveConfirm
    if (!confirmation) return

    const line = (batch?.lines || []).find(
      (item) => String(item.id) === String(confirmation.lineId)
    )
    if (!line) {
      setBarcodeSaveConfirm(null)
      showUitpakkenFeedback(
        'error',
        'De bonregel is niet meer beschikbaar.',
        { key: 'barcode-save-line-missing' }
      )
      return
    }

    const draft = getDraftValues(line)
    const householdArticleId = String(
      draft.articleId || ''
    ).trim()

    if (!householdArticleId) {
      showUitpakkenFeedback(
        'warning',
        'Het technische voorraadartikel bestaat nog niet.',
        { key: `barcode-save-no-article-${confirmation.lineId}` }
      )
      return
    }

    setBusyLineId(String(confirmation.lineId))

    try {
      const result = await fetchJson(
        `/api/barcodes/${encodeURIComponent(confirmation.gtin)}/save-household-article`,
        {
          method: 'POST',
          body: JSON.stringify({
            purchase_import_line_id: String(confirmation.lineId),
            household_article_id: householdArticleId,
            article_name: confirmation.articleName,
          }),
        }
      )

      const product = result?.product || {}
      const productName = firstTextValue(
        product?.name,
        confirmation.articleName,
        'Catalogusproduct'
      )
      const globalProductId = String(
        product?.global_product_id || ''
      ).trim()

      await refreshBatch(batch.batch_id)

      setBarcodeStates((current) => ({
        ...current,
        [confirmation.lineId]: {
          ...(current[confirmation.lineId] || {}),
          status: 'success',
          message: result?.catalog_product_created
            ? 'De barcode is opgeslagen en het product is opgenomen in de catalogus.'
            : 'De barcode en productkoppeling zijn opgeslagen.',
          productName,
          gtin: result?.gtin || confirmation.gtin,
          matchStatus: 'matched',
          globalProductId,
          product,
          linkedHouseholdArticleId: householdArticleId,
        },
      }))

      setBarcodeSaveConfirm(null)

      showUitpakkenFeedback(
        'success',
        result?.catalog_product_created
          ? 'Product opgenomen in de catalogus en bijgewerkt in Uitpakken.'
          : 'Product bijgewerkt in Uitpakken.',
        {
          key: `barcode-save-success-${confirmation.lineId}-${Date.now()}`,
        }
      )
    } catch (saveError) {
      const message = normalizeErrorMessage(
        saveError?.message || saveError
      )
      showUitpakkenFeedback(
        'error',
        message,
        {
          key: `barcode-save-error-${confirmation.lineId}-${Date.now()}`,
        }
      )
    } finally {
      setBusyLineId('')
    }
  }

  async function saveDirectScannedReceiptBarcode(line, gtin, { expectedOldBarcode }) {
    const current = barcodeInitialValue(line)
    if (String(current || '').trim() !== expectedOldBarcode) {
      throw new Error('De bestaande barcode is gewijzigd. Open dit bonartikel opnieuw.')
    }
    const householdArticleId = String(getDraftValues(line).articleId || '').trim()
    if (!householdArticleId) {
      throw new Error('Er is nog geen bestaand voorraadartikel voor deze bonregel gekozen. Sla eerst de artikelkeuze op.')
    }
    await fetchJson(
      `/api/barcodes/${encodeURIComponent(gtin)}/save-household-article`,
      {
        method: 'POST',
        body: JSON.stringify({
          purchase_import_line_id: String(line.id),
          household_article_id: householdArticleId,
          expected_old_gtin: expectedOldBarcode,
          article_name: String(line.article_name_raw || ''),
        }),
      },
    )
    await refreshBatch(batch.batch_id)
  }

  function showUitpakkenFeedback(variant, message, options = {}) {
    const normalizedVariant = String(variant || 'info').trim().toLowerCase() || 'info'
    const normalizedMessage = String(message || '').trim()
    if (!normalizedMessage) return

    showFeedback({
      variant: normalizedVariant,
      title: normalizedVariant === 'error'
        ? 'Fout'
        : normalizedVariant === 'warning'
          ? 'Let op'
          : normalizedVariant === 'success'
            ? 'Gelukt'
            : 'Melding',
      message: normalizedMessage,
      dedupeKey: options.key || `uitpakken-${normalizedVariant}-${normalizedMessage}`,
      dedupeMs: options.dedupeMs ?? 1200,
    })
  }

  const householdRole = String(
    household?.display_role
      || household?.role
      || household?.membership_role
      || ''
  ).trim().toLowerCase()
  const canCreateArticleGroup = householdRole === 'admin'
    || Boolean(household?.permissions?.['article_group.create'])

  function getDraftValues(line) {
    const draft = Object.prototype.hasOwnProperty.call(lineDrafts, line.id)
      ? lineDrafts[line.id]
      : {
          articleId: line.matched_household_article_id || '',
          articleGroupId: line.selected_article_group_id || '',
          locationId: line.target_location_id || '',
        }
    return {
      articleId: String((draft?.articleId ?? line.matched_household_article_id) ?? ''),
      articleGroupId: String((draft?.articleGroupId ?? line.selected_article_group_id) ?? ''),
      locationId: String((draft?.locationId ?? line.target_location_id) ?? ''),
    }
  }

  useEffect(() => {
    const nextDrafts = {}
    const nextSaveState = {}
    const nextBarcodeDrafts = {}
    const nextBarcodeStates = {}
    const nextLineIds = []
    ;(batch?.lines || []).forEach((line) => {
      if ((line.processing_status || 'pending') !== 'processed') nextLineIds.push(line.id)
      nextBarcodeDrafts[line.id] = barcodeInitialValue(line)
      nextBarcodeStates[line.id] = barcodeStates[line.id] || { status: 'idle', message: '' }
      nextDrafts[line.id] = {
        articleId: line.matched_household_article_id || '',
        articleGroupId: line.selected_article_group_id || '',
        locationId: line.target_location_id || '',
      }
      const existing = lineSaveState[line.id] || {}
      nextSaveState[line.id] = {
        ...existing,
        dirty: false,
        status: existing.status === 'error' ? 'error' : existing.status === 'saved' ? 'saved' : 'idle',
        currentArticleId: String(line.matched_household_article_id || ''),
        currentArticleGroupId: String(line.selected_article_group_id || ''),
        currentLocationId: String(line.target_location_id || ''),
      }
    })
    setLineDrafts(nextDrafts)
    setLineSaveState(nextSaveState)
    setBarcodeDrafts(nextBarcodeDrafts)
    setBarcodeStates(nextBarcodeStates)
    setSelectedLineIds((current) => current.filter((id) => nextLineIds.includes(id)))
  }, [batch?.batch_id, batch?.lines])

  function setLineDraftValue(lineId, patch) {
    setLineDrafts((current) => ({
      ...current,
      [lineId]: {
        ...(current[lineId] || { articleId: '', articleGroupId: '', locationId: '' }),
        ...patch,
      },
    }))
  }

  async function refreshInventoryHandling(nextBatch = batch, householdData = household) {
    const householdId = String(householdData?.active_household_id ?? householdData?.id ?? nextBatch?.household_id ?? '').trim()
    const lines = Array.isArray(nextBatch?.lines) ? nextBatch.lines : []
    if (!householdId || lines.length === 0) {
      setInventoryHandlingByArticleId({})
      setInventoryHandlingOverridesByLineId({})
      return { defaults: {}, overrides: {} }
    }

    const articleIds = lines.map((line) => line?.matched_household_article_id).filter(Boolean)
    const lineIds = lines.map((line) => line?.id).filter(Boolean)
    const [defaults, overrides] = await Promise.all([
      fetchInventoryHandlingByArticleIds(householdId, articleIds),
      fetchInventoryHandlingOverridesByLineIds(householdId, lineIds),
    ])
    setInventoryHandlingByArticleId(defaults)
    setInventoryHandlingOverridesByLineId(overrides)
    return { defaults, overrides }
  }

  async function refreshBatch(nextBatchId = batchId) {
    const nextBatch = await fetchJson(`/api/purchase-import-batches/${nextBatchId}?_ts=${Date.now()}`)
    setBatch(nextBatch)
    await refreshInventoryHandling(nextBatch)
    return nextBatch
  }

  async function refreshBatchDiagnostics(nextBatchId = batchId) {
    if (!nextBatchId) return null
    setBatchDiagnostics(null)
    return null
  }

  function directLocationOption(options = locationOptions) {
    return (options || []).find((location) => (
      String(location?.label || '').trim().toLowerCase() === 'direct / direct'
      || (String(location?.parent_label || '').trim().toLowerCase() === 'direct'
        && String(location?.sublocation_label || '').trim().toLowerCase() === 'direct')
    )) || null
  }

  async function persistLocationHandlingChoice({
    entry,
    nextOverride,
    nextLocationId,
    previousOverride,
    previousLocationId,
  }) {
    const householdId = String(household?.active_household_id ?? household?.id ?? batch?.household_id ?? '').trim()
    const lineId = String(entry?.line?.id || '')
    let overrideSaved = false
    let locationSaved = false

    try {
      const savedOverride = await saveInventoryHandlingOverride(householdId, lineId, nextOverride)
      overrideSaved = true
      setInventoryHandlingOverridesByLineId((current) => ({ ...current, [lineId]: savedOverride }))

      await persistLineDraft(
        entry.line,
        { locationId: String(nextLocationId || '') },
        { defaultLocationPolicy: 'line_only', suppressSuccessFeedback: true, throwOnError: true },
      )
      locationSaved = true
      return savedOverride
    } catch (saveError) {
      if (locationSaved) {
        await persistLineDraft(
          entry.line,
          { locationId: String(previousLocationId || '') },
          { defaultLocationPolicy: 'line_only', suppressSuccessFeedback: true },
        ).catch(() => null)
      }
      if (overrideSaved) {
        const restoredOverride = await saveInventoryHandlingOverride(
          householdId,
          lineId,
          previousOverride,
        ).catch(() => previousOverride)
        setInventoryHandlingOverridesByLineId((current) => ({
          ...current,
          [lineId]: restoredOverride,
        }))
      }
      throw saveError
    }
  }

  async function handleLocationChoice(entry, nextValue, availableLocationOptions = locationOptions) {
    const householdId = String(household?.active_household_id ?? household?.id ?? batch?.household_id ?? '').trim()
    if (!householdId) {
      showUitpakkenFeedback('error', 'Het actieve huishouden kon niet worden vastgesteld.')
      return false
    }

    const lineId = String(entry?.line?.id || '')
    const previousOverride = entry.inventoryHandlingOverride || null
    const previousLocationId = String(entry?.draft?.locationId || '')
    const directLocation = directLocationOption(availableLocationOptions)
    setBusyLineId(lineId)

    try {
      if (nextValue === '__standard__') {
        const resolution = resolveEffectiveLineDestination({
          defaultHandling: entry.defaultInventoryHandling,
          lineOverride: null,
          currentLocationId: previousLocationId,
          directLocationId: directLocation?.id || '',
        })
        if (resolution.handling === DIRECT_CONSUMPTION && !directLocation?.id) {
          throw new Error('De beschermde locatie Direct / Direct is niet beschikbaar.')
        }
        await persistLocationHandlingChoice({
          entry,
          nextOverride: null,
          nextLocationId: resolution.locationId,
          previousOverride,
          previousLocationId,
        })
        return true
      }

      const selectedLocation = availableLocationOptions.find(
        (location) => String(location.id) === String(nextValue),
      ) || null
      const isDirect = Boolean(selectedLocation && directLocationOption([selectedLocation]))
      const nextOverride = isDirect ? DIRECT_CONSUMPTION : STOCK

      if (!nextValue) {
        await persistLocationHandlingChoice({
          entry,
          nextOverride: STOCK,
          nextLocationId: '',
          previousOverride,
          previousLocationId,
        })
        return true
      }

      if (!isDirect && !selectedLocation) {
        throw new Error('Kies een geldige locatie en sublocatie.')
      }

      await persistLocationHandlingChoice({
        entry,
        nextOverride,
        nextLocationId: String(nextValue || ''),
        previousOverride,
        previousLocationId,
      })
      return true
    } catch (handlingError) {
      const message = normalizeErrorMessage(handlingError?.message || handlingError) || 'Locatie kon niet worden opgeslagen.'
      showUitpakkenFeedback('error', message, { key: `uitpakken-location-handling-${lineId}-${Date.now()}` })
      await refreshInventoryHandling(batch, household).catch(() => null)
      await refreshBatch(batch?.batch_id).catch(() => null)
      return false
    } finally {
      setBusyLineId('')
    }
  }

  async function refreshLocationOptions() {
    const [spacesData, sublocationsData] = await Promise.all([
      fetchJson('/api/spaces?_ts=' + Date.now()).catch(() => ({ items: [] })),
      fetchJson('/api/sublocations?_ts=' + Date.now()).catch(() => ({ items: [] })),
    ])
    const nextLocations = buildActiveLocationOptions(spacesData, sublocationsData, locationTrackingLevel)
    setLocationOptions(nextLocations)
    return nextLocations
  }

  function closeLocationPicker() {
    if (locationHoverTimerRef.current) {
      window.clearTimeout(locationHoverTimerRef.current)
      locationHoverTimerRef.current = null
    }
    setLocationPickerLineId('')
    setLocationPickerSearch('')
    setLocationPickerMode('single')
    setLocationPickerSaveMode('legacy')
    setActiveLocationSpaceId('')
    setLocationCreateMode('')
    setNewLocationName('')
  }

  function activateLocationSpaceDelayed(spaceId) {
    const nextSpaceId = String(spaceId || '')
    if (locationHoverTimerRef.current) {
      window.clearTimeout(locationHoverTimerRef.current)
    }
    locationHoverTimerRef.current = window.setTimeout(() => {
      setActiveLocationSpaceId(nextSpaceId)
    }, 500)
  }

  function activateLocationSpaceNow(spaceId) {
    if (locationHoverTimerRef.current) {
      window.clearTimeout(locationHoverTimerRef.current)
      locationHoverTimerRef.current = null
    }
    setActiveLocationSpaceId(String(spaceId || ''))
  }

  async function openLocationPicker(lineId, saveMode = 'legacy') {
    setLocationPickerMode('single')
    setLocationPickerSaveMode(saveMode)
    setLocationPickerLineId(String(lineId))
    setLocationPickerSearch('')
    if (household?.id) {
      await refreshLocationOptions()
    }
  }

  async function openBulkLocationPicker() {
    if (selectedLineIds.length === 0) {
      setError('Selecteer eerst minstens één bonregel.')
      return
    }
    const selectedSet = new Set(selectedLineIds)
    const targetEntries = lineUiStates.filter((entry) => selectedSet.has(entry.line.id) && entry.processingStatus !== 'processed')
    if (targetEntries.length === 0) {
      setError('Er zijn geen geselecteerde open bonregels om een locatie op toe te passen.')
      return
    }
    setLocationPickerMode('bulk')
    setLocationPickerLineId('bulk')
    setLocationPickerSearch('')
    if (household?.id) {
      await refreshLocationOptions()
    }
  }

  function locationLabelForDraft(draft) {
    return locationOptions.find((location) => String(location.id) === String(draft.locationId || ''))?.label || ''
  }

  function filteredLocationOptions() {
    const needle = locationPickerSearch.trim().toLowerCase()
    const spaces = spaceLocationOptions(locationOptions)
    if (!needle) return spaces.slice(0, 12)
    return spaces
      .filter((location) => String(location.label || '').toLowerCase().includes(needle)
        || sublocationOptionsForSpace(locationOptions, location.space_id || location.id)
          .some((sublocation) => String(sublocation.sublocation_label || sublocation.label || '').toLowerCase().includes(needle)))
      .slice(0, 12)
  }

  function activeSublocationOptions(spaceId = activeLocationSpaceId) {
    const options = sublocationOptionsForSpace(locationOptions, spaceId)
    const needle = locationPickerSearch.trim().toLowerCase()
    if (!needle) return options
    const space = spaceLocationOptions(locationOptions).find((location) => String(location.space_id || location.id) === String(spaceId || ''))
    if (String(space?.label || '').toLowerCase().includes(needle)) return options
    return options.filter((location) => String(location.sublocation_label || location.label || '').toLowerCase().includes(needle))
  }

  const canManageLocations = isHouseholdAdminFromContext()

  function openLocationManagement(lineId = locationPickerLineId, saveMode = locationPickerSaveMode) {
    const params = new URLSearchParams({ returnTo: buildBatchDetailPath(batchId), lineId: String(lineId || ''), saveMode })
    navigate(`/instellingen/locaties?${params.toString()}`)
  }

  function startInlineLocationCreate(mode) {
    if (!canManageLocations) return
    setLocationCreateMode(mode)
    setNewLocationName('')
  }

  function cancelInlineLocationCreate() {
    if (isCreatingLocation) return
    setLocationCreateMode('')
    setNewLocationName('')
  }

  async function saveInlineLocationCreate() {
    if (!canManageLocations || !locationCreateMode) return
    const name = String(newLocationName || '').trim()
    if (!name) {
      showUitpakkenFeedback('warning', locationCreateMode === 'space' ? 'Locatienaam is verplicht.' : 'Sublocatienaam is verplicht.')
      return
    }
    if (locationCreateMode === 'sublocation' && !activeLocationSpaceId) {
      showUitpakkenFeedback('warning', 'Selecteer eerst een locatie.')
      return
    }

    const mode = locationCreateMode
    const parentSpaceId = String(activeLocationSpaceId || '')
    setIsCreatingLocation(true)
    try {
      if (mode === 'space') {
        await fetchJson('/api/spaces', {
          method: 'POST',
          body: JSON.stringify({ naam: name, active: true }),
        })
      } else {
        await fetchJson('/api/sublocations', {
          method: 'POST',
          body: JSON.stringify({ naam: name, space_id: parentSpaceId, active: true }),
        })
      }

      const nextOptions = await refreshLocationOptions()
      const normalizedName = name.toLocaleLowerCase('nl-NL')
      const created = nextOptions.find((option) => {
        if (mode === 'space') {
          return option?.type === 'space'
            && String(option?.label || '').trim().toLocaleLowerCase('nl-NL') === normalizedName
        }
        return option?.type === 'sublocation'
          && String(option?.space_id || '') === parentSpaceId
          && String(option?.sublocation_label || '').trim().toLocaleLowerCase('nl-NL') === normalizedName
      })
      if (!created?.id) {
        throw new Error('De nieuwe locatie is opgeslagen, maar kon niet opnieuw worden geladen.')
      }

      setNewLocationName('')
      if (mode === 'space') {
        setActiveLocationSpaceId(String(created.space_id || created.id))
        if (locationTrackingLevel === 'exact') {
          setLocationCreateMode('sublocation')
          showUitpakkenFeedback('success', `Locatie ${name} toegevoegd. Voeg nu een sublocatie toe.`, { key: `uitpakken-location-created-space-${created.id}` })
          return
        }
      }
      setLocationCreateMode('')
      const locationLinked = await applyPickedLocation(String(created.id), nextOptions)
      if (locationLinked === 'pending') {
        showUitpakkenFeedback('info', `Locatie ${name} aangemaakt. Kies nog hoe deze aan het artikel wordt gekoppeld.`)
        return
      }
      if (!locationLinked) {
        throw new Error('De nieuwe locatie is aangemaakt maar niet aan de bonregel gekoppeld.')
      }
      showUitpakkenFeedback('success', `${mode === 'space' ? 'Locatie' : 'Sublocatie'} ${name} is toegevoegd en geselecteerd.`, { key: `uitpakken-location-created-${mode}-${created.id}` })
    } catch (createError) {
      const message = normalizeErrorMessage(createError?.message || createError)
        || (mode === 'space' ? 'Locatie toevoegen mislukt.' : 'Sublocatie toevoegen mislukt.')
      showUitpakkenFeedback('error', message, { key: `uitpakken-location-create-error-${mode}-${Date.now()}` })
    } finally {
      setIsCreatingLocation(false)
    }
  }

  async function applyPickedLocation(locationId, locationOptionsOverride = null) {
    const nextLocationId = String(locationId ?? '')

    if (locationPickerMode === 'bulk') {
      const selectedSet = new Set(selectedLineIds)
      const targetEntries = lineUiStates.filter((entry) => selectedSet.has(entry.line.id) && entry.processingStatus !== 'processed')
      if (targetEntries.length === 0) {
        setError('Er zijn geen geselecteerde open bonregels om bij te werken.')
        closeLocationPicker()
        return
      }

      for (const entry of targetEntries) {
        const saved = await persistLineDraft(entry.line, { locationId: nextLocationId }, { suppressSuccessFeedback: true })
        if (!saved) return false
      }

      setStatus(nextLocationId
        ? `Locatie toegepast op ${targetEntries.length} geselecteerde regel(s).`
        : `Locatie verwijderd bij ${targetEntries.length} geselecteerde regel(s).`
      )
      closeLocationPicker()
      return true
    }

    const pickerEntry = lineUiStates.find((entry) => String(entry.line.id) === String(locationPickerLineId))
    if (!pickerEntry) {
      closeLocationPicker()
      return false
    }

    if (locationPickerSaveMode === 'handling') {
      const saved = await handleLocationChoice(pickerEntry, nextLocationId, locationOptionsOverride || locationOptions)
      if (saved) closeLocationPicker()
      return saved
    }

    const hasArticle = Boolean(String(pickerEntry.draft?.articleId || pickerEntry.line?.matched_household_article_id || '').trim())

    if (hasArticle && nextLocationId) {
      setPendingDefaultLocationChoice({
        lineId: pickerEntry.line.id,
        locationId: nextLocationId,
      })
      closeLocationPicker()
      return 'pending'
    }

    const saved = await persistLineDraft(
      pickerEntry.line,
      { locationId: nextLocationId },
      { defaultLocationPolicy: 'line_only' }
    )
    if (saved) closeLocationPicker()
    return saved
  }

  async function confirmDefaultLocationChoice(defaultLocationPolicy) {
    const pendingChoice = pendingDefaultLocationChoice
    if (!pendingChoice) return

    const pendingEntry = lineUiStates.find(
      (entry) => String(entry.line.id) === String(pendingChoice.lineId)
    )

    setPendingDefaultLocationChoice(null)

    if (!pendingEntry) return

    await persistLineDraft(
      pendingEntry.line,
      { locationId: pendingChoice.locationId },
      { defaultLocationPolicy }
    )
  }

  function cancelDefaultLocationChoice() {
    setPendingDefaultLocationChoice(null)
  }

  async function saveLineQuantity(line) {
    const values = quantityDrafts[line.id] || {}
    const quantityText = String(values.quantity ?? line.quantity_raw ?? '').trim().replace(',', '.')
    const quantity = Number(quantityText)
    const unit = String(values.unit ?? line.unit_raw ?? '').trim()
    if (!quantityText || !Number.isFinite(quantity) || quantity <= 0 || quantity > 1000000000) {
      showUitpakkenFeedback('error', 'Vul een geldig positief aantal in.', { key: `quantity-validation-${line.id}-${Date.now()}` })
      return
    }
    setBusyLineId(line.id)
    try {
      await fetchJson(`/api/purchase-import-lines/${line.id}/quantity`, {
        method: 'POST',
        body: JSON.stringify({ quantity, unit }),
      })
      const updated = await refreshBatch(batch.batch_id)
      const saved = updated?.lines?.find((candidate) => String(candidate.id) === String(line.id))
      if (!saved || Number(saved.quantity_raw) !== quantity || String(saved.unit_raw || '') !== unit) {
        throw new Error('De gecorrigeerde hoeveelheid kon niet worden bevestigd.')
      }
      setQuantityDrafts((current) => {
        const next = { ...current }
        delete next[line.id]
        return next
      })
      showUitpakkenFeedback('success', 'Aantal opgeslagen. Je kunt de bonregel opnieuw goedkeuren.', { key: `quantity-saved-${line.id}-${Date.now()}` })
    } catch (error) {
      showUitpakkenFeedback('error', normalizeErrorMessage(error?.message) || 'Aantal opslaan is mislukt.', { key: `quantity-error-${line.id}-${Date.now()}` })
    } finally {
      setBusyLineId(null)
    }
  }

  async function persistLineDraft(line, patch = {}, options = {}) {
    if (!batch) return false
    const draftValues = getDraftValues(line)
    const nextArticleId = String(patch.articleId !== undefined ? (patch.articleId ?? '') : draftValues.articleId)
    const nextArticleGroupId = String(patch.articleGroupId !== undefined ? (patch.articleGroupId ?? '') : draftValues.articleGroupId)
    const nextLocationId = String(patch.locationId !== undefined ? (patch.locationId ?? '') : draftValues.locationId)
    const originalArticleId = String(line.matched_household_article_id || '')
    const originalArticleGroupId = String(line.selected_article_group_id || '')
    const originalLocationId = String(line.target_location_id || '')
    const articleChanged = nextArticleId !== originalArticleId
    const articleGroupChanged = nextArticleGroupId !== originalArticleGroupId
    const locationChanged = nextLocationId !== originalLocationId

    setLineDraftValue(line.id, { articleId: nextArticleId, articleGroupId: nextArticleGroupId, locationId: nextLocationId })

    if (!articleChanged && !articleGroupChanged && !locationChanged) {
      setLineSaveState((current) => ({
        ...current,
        [line.id]: {
          ...(current[line.id] || {}),
          dirty: false,
          status: 'idle',
          message: '',
          error: '',
          currentArticleId: originalArticleId,
          currentArticleGroupId: originalArticleGroupId,
          currentLocationId: originalLocationId,
        },
      }))
      return true
    }

    setBusyLineId(line.id)
    setError('')
    setStatus('')
    setLineSaveState((current) => ({
      ...current,
      [line.id]: {
        ...(current[line.id] || {}),
        dirty: true,
        status: 'saving',
        message: 'Opslaan…',
        error: '',
      },
    }))
    try {
      if (articleChanged) {
        await fetchJson(`/api/purchase-import-lines/${line.id}/map`, {
          method: 'POST',
          body: JSON.stringify({ household_article_id: nextArticleId || null }),
        })
      }
      if (articleGroupChanged) {
        await fetchJson(`/api/purchase-import-lines/${line.id}/article-group`, {
          method: 'POST',
          body: JSON.stringify({ article_group_id: nextArticleGroupId || null }),
        })
      }
      if (locationChanged) {
        await fetchJson(`/api/purchase-import-lines/${line.id}/target-location`, {
          method: 'POST',
          body: JSON.stringify({
            target_location_id: nextLocationId || null,
            default_location_policy: options.defaultLocationPolicy || 'line_only',
          }),
        })
      }
      const refreshedBatch = await refreshBatch(batch.batch_id)
      const persistedLine = refreshedBatch?.lines?.find((candidate) => String(candidate.id) === String(line.id))
      if (!persistedLine) {
        throw new Error('De bijgewerkte bonregel kon niet opnieuw worden geladen.')
      }
      if (articleGroupChanged && String(persistedLine.selected_article_group_id || '') !== nextArticleGroupId) {
        throw new Error('De artikelgroep is niet aan de bonregel gekoppeld. Probeer opnieuw.')
      }
      if (locationChanged && String(persistedLine.target_location_id || '') !== nextLocationId) {
        throw new Error('De locatie is niet bij de bonregel opgeslagen. Probeer opnieuw.')
      }
      if (articleChanged && String(persistedLine.matched_household_article_id || '') !== nextArticleId) {
        throw new Error('Het artikel is niet aan de bonregel gekoppeld. Probeer opnieuw.')
      }
      await refreshLocationOptions()
      setLineSaveState((current) => ({
        ...current,
        [line.id]: {
          ...(current[line.id] || {}),
          dirty: false,
          status: 'saved',
          message: 'Opgeslagen',
          savedAt: new Date().toISOString(),
          error: '',
          currentArticleId: nextArticleId,
          currentArticleGroupId: nextArticleGroupId,
          currentLocationId: nextLocationId,
        },
      }))
      if (!options.suppressSuccessFeedback) {
        showUitpakkenFeedback(
          'success',
          articleChanged && articleGroupChanged && locationChanged
            ? 'Artikel, artikelgroep en locatie bijgewerkt.'
            : articleChanged && articleGroupChanged
              ? 'Artikel en artikelgroep bijgewerkt.'
              : articleChanged && locationChanged
                ? 'Artikel en locatie bijgewerkt.'
                : articleGroupChanged && locationChanged
                  ? 'Artikelgroep en locatie bijgewerkt.'
                  : articleChanged
                    ? 'Artikelkoppeling bijgewerkt.'
                    : articleGroupChanged
                      ? 'Artikelgroep gekoppeld.'
                      : 'Locatie bijgewerkt.',
          { key: `uitpakken-line-saved-${String(line.id)}-${Date.now()}` }
        )
      }
      return true
    } catch (err) {
      const message = normalizeErrorMessage(err?.message) || 'Opslaan mislukt'
      setLineDraftValue(line.id, {
        articleId: originalArticleId,
        articleGroupId: originalArticleGroupId,
        locationId: originalLocationId,
      })
      setError(message)
      showUitpakkenFeedback('error', message, { key: `uitpakken-save-error-${String(line.id)}-${Date.now()}` })
      setLineSaveState((current) => ({
        ...current,
        [line.id]: {
          ...(current[line.id] || {}),
          dirty: true,
          status: 'error',
          message: 'Opslaan mislukt',
          error: message,
        },
      }))
      if (options.throwOnError) throw err
      return false
    } finally {
      setBusyLineId('')
    }
  }

  function openCreateArticleGroup(lineId, suggestedName = '') {
    if (!canCreateArticleGroup) return
    setNewArticleGroupLineId(String(lineId || ''))
    setNewArticleGroupName(String(suggestedName || '').trim())
    setError('')
    setStatus('')
  }

  function closeCreateArticleGroup() {
    if (isCreatingArticleGroup) return
    setNewArticleGroupLineId('')
    setNewArticleGroupName('')
  }

  async function createAndSelectArticleGroup() {
    const name = String(newArticleGroupName || '').trim()
    if (!name) {
      setError('Artikelgroepnaam is verplicht.')
      return
    }

    const targetLine = batch?.lines?.find((line) => String(line.id) === String(newArticleGroupLineId))
    if (!targetLine) {
      setError('De kassabonregel voor de nieuwe artikelgroep is niet gevonden.')
      return
    }

    const householdId = String(household?.active_household_id ?? batch?.household_id ?? household?.id ?? '').trim()
    if (!householdId) {
      setError('Het actieve huishouden kon niet worden vastgesteld.')
      return
    }

    setIsCreatingArticleGroup(true)
    setError('')
    setStatus('')
    try {
      const created = await fetchJson('/api/article-groups', {
        method: 'POST',
        body: JSON.stringify({ household_id: householdId, name }),
      })
      const createdId = String(created?.id || created?.item?.id || '').trim()
      if (!createdId) {
        throw new Error('De nieuwe artikelgroep is aangemaakt, maar de artikelgroep-id ontbreekt in het antwoord.')
      }

      const articleGroupsData = await fetchJson(`/api/article-groups?household_id=${encodeURIComponent(householdId)}`)
      const nextGroups = sortOptionObjects(
        Array.isArray(articleGroupsData?.items)
          ? articleGroupsData.items.filter((group) => String(group?.status || 'active') === 'active')
          : [],
        (group) => group?.name || ''
      )
      setArticleGroupOptions(nextGroups)

      const linked = await persistLineDraft(targetLine, { articleGroupId: createdId }, {
        suppressSuccessFeedback: true,
        throwOnError: true,
      })
      if (!linked) throw new Error('De nieuwe artikelgroep kon niet aan de bonregel worden gekoppeld.')
      setNewArticleGroupLineId('')
      setNewArticleGroupName('')
      showUitpakkenFeedback(
        'success',
        `Artikelgroep ${name} aangemaakt en gekoppeld.`,
        { key: `uitpakken-article-group-created-${createdId}-${Date.now()}` }
      )
    } catch (err) {
      setError(normalizeErrorMessage(err?.message) || 'Artikelgroep aanmaken mislukt.')
    } finally {
      setIsCreatingArticleGroup(false)
    }
  }

  async function loadPageData() {
    setIsLoading(true)
    setError('')
    try {
      const householdData = await fetchJson('/api/household')
      setHousehold(householdData)

      const [providerData, backendArticles, articleGroupsData, spacesData, sublocationsData, loadedBatch] = await Promise.all([
        fetchJson('/api/store-providers'),
        fetchJson('/api/store-review-articles').catch(() => articleFallbackOptions),
        fetchJson(`/api/article-groups?household_id=${encodeURIComponent((householdData.active_household_id ?? householdData.id ?? ''))}`).catch(() => ({ items: [] })),
        fetchJson('/api/spaces?_ts=' + Date.now()).catch(() => ({ items: [] })),
        fetchJson('/api/sublocations?_ts=' + Date.now()).catch(() => ({ items: [] })),
        fetchJson(`/api/purchase-import-batches/${batchId}`),
      ])

      setProviders(providerData)
      setArticleOptions(Array.isArray(backendArticles) && backendArticles.length ? sortOptionObjects(backendArticles, (article) => articleLabel(article)) : articleFallbackOptions)
      setArticleGroupOptions(sortOptionObjects(Array.isArray(articleGroupsData?.items) ? articleGroupsData.items.filter((group) => String(group?.status || 'active') === 'active') : [], (group) => group?.name || ''))
      setLocationOptions(buildActiveLocationOptions(spacesData, sublocationsData, normalizeLocationTrackingLevel(householdData?.product_configuration?.location_tracking_level ?? householdData?.location_tracking_level, 'exact')))
      setBatch(loadedBatch)
      await refreshInventoryHandling(loadedBatch, householdData)
      setBatchDiagnostics(null)
    } catch (err) {
      setError(normalizeErrorMessage(err?.message) || 'De kassabon kon niet worden geladen.')
    } finally {
      setIsLoading(false)
    }
  }

  useEffect(() => {
    loadPageData()
  }, [batchId])

  useEffect(() => {
    if (household?.id && batch?.batch_id) {
      refreshLocationOptions(household.id)
    }
  }, [household?.id, batch?.batch_id])


  async function handleCreateArticleFromLine(lineId, articleName) {
    setBusyLineId(lineId)
    setError('')
    setStatus('')
    try {
      const result = await fetchJson(`/api/purchase-import-lines/${lineId}/create-article`, {
        method: 'POST',
        body: JSON.stringify({ article_name: articleName }),
      })
      if (result?.article_option) {
        setArticleOptions((current) => {
          const next = Array.isArray(current) ? [...current] : []
          const exists = next.some((item) => String(item.id) === String(result.article_option.id))
          if (!exists) {
            next.push(result.article_option)
            next.sort((a, b) => articleLabel(a).localeCompare(articleLabel(b), 'nl'))
          }
          return next
        })
      }
      await refreshBatch(batch.batch_id)
      setStatus('Nieuw artikel aangemaakt en gekoppeld aan de bonregel.')
      return result?.article_option || null
    } catch (err) {
      setError(normalizeErrorMessage(err?.message) || 'Het nieuwe artikel kon niet worden aangemaakt.')
      return null
    } finally {
      setBusyLineId('')
    }
  }

  async function syncSelectedReviewDecisions(selectedIds) {
    if (!batch) return
    const selectedSet = new Set(selectedIds.map(String))
    // Only confirm the explicit user selection. A missing checkbox is NOT a
    // request to ignore an article, especially during a partial bulk run.
    const lines = (batch.lines || []).filter((line) => (
      selectedSet.has(String(line.id))
      && (line.processing_status || 'pending') !== 'processed'
      && (line.review_decision || 'pending') !== 'selected'
    ))
    await Promise.all(lines.map((line) => fetchJson(`/api/purchase-import-lines/${line.id}/review`, {
      method: 'POST',
      body: JSON.stringify({ review_decision: 'selected' }),
    })))
    return refreshBatch(batch.batch_id)
  }

  async function handleProcessSelected(mode = 'selected_only') {
    if (!batch) return
    // Snapshot once, before any asynchronous refresh can change the UI selection.
    const selectedIds = [...new Set(selectedLineIds.map(String))]
    if (selectedIds.length === 0) {
      setError('Selecteer eerst minstens één bonregel.')
      return
    }
    try {
      const refreshed = await syncSelectedReviewDecisions(selectedIds)
      await processBatchNow(mode, selectedIds, refreshed)
    } catch (error) {
      showUitpakkenFeedback('error', normalizeErrorMessage(error?.message) || 'De geselecteerde bonregels konden niet worden voorbereid.', {
        key: `uitpakken-selection-sync-error-${Date.now()}`,
      })
    } finally {
      setProcessConfirm(null)
    }
  }

  function handlePrimaryProcessClick() {
    if (!batch) return
    if (selectedLineIds.length === 0) {
      setError('Selecteer eerst minstens één bonregel.')
      return
    }
    const selectedSet = new Set(selectedLineIds)
    const selectedEntries = lineUiStates.filter((entry) => selectedSet.has(entry.line.id))
    const readyEntries = selectedEntries.filter((entry) => entry.isReadyForProcessing)
    const incompleteEntries = selectedEntries.filter((entry) => !entry.isReadyForProcessing)
    if (incompleteEntries.length > 0) {
      setProcessConfirm({ readyCount: readyEntries.length, incompleteCount: incompleteEntries.length })
      return
    }
    handleProcessSelected('selected_only')
  }


  function handleExportSelected() {
    if (!batch || selectedLineIds.length === 0) return
    const selectedSet = new Set(selectedLineIds.map((id) => String(id)))
    const rows = lineUiStates.filter((entry) => selectedSet.has(String(entry.line.id)))
    const header = ['Bonartikel', 'Artikelgroep', ...(locationTrackingEnabled ? ['Locatie'] : []), 'Aantal', 'Universeel artikel', 'Status']
    const csvRows = rows.map((entry) => {
      const articleName = entry.line.resolved_household_article_name || articleLabel(articleOptions.find((option) => String(option.id) === String(entry.draft.articleId))) || ''
      const locationLabel = locationOptions.find((location) => String(location.id) === String(entry.draft.locationId))?.label || ''
      return [
        entry.line.article_name_raw || '',
        articleName,
        ...(locationTrackingEnabled ? [locationLabel] : []),
        formatDutchReceiptQuantity(entry.line.quantity_raw, entry.line.unit_raw),
        standardProductLabel(entry.line),
        entry.statusLabel || '',
      ]
    })
    const csv = [header, ...csvRows]
      .map((row) => row.map((value) => `"${String(value ?? '').replace(/"/g, '""')}"`).join(';'))
      .join('\n')
    window.__rezzervLastDownload = {
      filename: 'inhuis-kassabondetail.csv',
      csv,
      rowCount: rows.length,
      source: 'receipt-detail',
    }
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'inhuis-kassabondetail.csv'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
  }

  async function processBatchNow(mode = 'ready_only', selectedIds = selectedLineIds, currentBatch = batch) {
    if (!currentBatch) return
    if (isViewer) {
      setError('Kijkers mogen kassabonnen wel opvoeren, maar niet naar voorraad verwerken.')
      return
    }
    setIsProcessingBatch(true)
    setError('')
    setStatus('')
    setLastProcessResult(null)
    try {
      const lineNameById = Object.fromEntries((currentBatch.lines || []).map((line) => [line.id, line.article_name_raw]))

      const selectedIdSet = new Set(selectedIds.map(String))
      const linesNeedingArticleLink = (currentBatch.lines || []).filter((line) => {
        if (!selectedIdSet.has(String(line.id))) return false
        if (String(line.processing_status || 'pending') === 'processed') return false
        const draft = getDraftValues(line)
        const hasArticle = Boolean(String(line.matched_household_article_id || '').trim())
        const hasRawArticleName = Boolean(String(line.article_name_raw || '').trim())
        const quantity = Number(line.quantity_raw ?? 0)
        const hasValidQuantity = Number.isFinite(quantity) && quantity > 0
        const hasValidLocation = isLocationSelectionValid(
          locationTrackingLevel,
          draft.locationId,
          validLocationIds,
        )
        return !hasArticle
          && hasRawArticleName
          && hasValidQuantity
          && hasValidLocation
      })

      for (const line of linesNeedingArticleLink) {
        await fetchJson(`/api/purchase-import-lines/${line.id}/create-article`, {
          method: 'POST',
          body: JSON.stringify({
            article_name: String(line.article_name_raw || '').trim(),
          }),
        })
      }

      const result = await fetchJson(`/api/purchase-import-batches/${batch.batch_id}/process`, {
        method: 'POST',
        body: JSON.stringify({ processed_by: 'ui', mode, selected_line_ids: selectedIds.map(String) }),
      })

      const processedLineIds = new Set(
        (result.results || [])
          .filter((item) => item.status === 'processed')
          .map((item) => String(item.line_id || ''))
          .filter(Boolean)
      )

      const refreshedBatch = await refreshBatch(batch.batch_id)
      await refreshLocationOptions()
      setLastProcessResult(result)
      setBatchDiagnostics(result?.diagnostics || null)

      const processedCount = Number(result?.processed_count || 0)
      const failedCount = Number(result?.failed_count || 0)
      const skippedCount = Number(result?.skipped_count || 0)

      const lineFailureReasons = (result.results || [])
        .filter((item) => item.status === 'failed' || item.status === 'skipped')
        .map((item) => {
          const name = String(lineNameById[item.line_id] || 'Bonregel').trim()
          const reason = String(item.error || item.reason || item.diagnostic?.failure_message || '').trim()
          return reason ? `${name}: ${reason}` : `${name}: reden niet beschikbaar`
        })

      const processed = (result.results || []).filter((item) => item.status === 'processed').map((item) => lineNameById[item.line_id]).filter(Boolean)
      const skipped = (result.results || []).filter((item) => item.status === 'skipped').map((item) => lineNameById[item.line_id]).filter(Boolean)
      const failed = (result.results || []).filter((item) => item.status === 'failed').map((item) => lineNameById[item.line_id]).filter(Boolean)
      const parts = []
      if (processed.length) parts.push(`Verwerkt: ${processed.join(', ')}`)
      if (skipped.length) parts.push(`Overgeslagen: ${skipped.join(', ')}`)
      if (failed.length) parts.push(`Mislukt: ${failed.join(', ')}`)
      if (!parts.length) {
        parts.push(`Verwerkt: ${processedCount}`)
        parts.push(`Overgeslagen: ${skippedCount}`)
        parts.push(`Mislukt: ${failedCount}`)
      }
      if (processedCount > 0 || skippedCount > 0 || failedCount > 0) {
        const unresolved = (refreshedBatch?.lines || []).filter(
          (line) => String(line.processing_status || 'pending') !== 'processed',
        ).length
        const summary = [parts.join(' · '), ...lineFailureReasons].filter(Boolean).join(' · ')
        // A partial result is still a processing result, not a transient warning:
        // show exactly one persistent central overlay so users can inspect
        // processed, skipped and failed lines before explicitly confirming OK.
        showFeedback({
          variant: failedCount > 0 ? 'error' : skippedCount > 0 ? 'warning' : 'success',
          title: failedCount > 0
            ? 'Verwerking deels mislukt'
            : unresolved === 0 ? 'Verwerking afgerond' : 'Geselecteerde artikelen verwerkt',
          message: `${summary}. ${unresolved === 0 ? 'Alle bonregels zijn verwerkt.' : `Nog ${unresolved} bonregel(s) niet verwerkt.`}`,
          dismissMode: 'ok-only',
          dedupeKey: `uitpakken-process-result-${batch.batch_id}-${Date.now()}`,
        })
      }
      setSelectedLineIds((current) => current.filter((id) => !processedLineIds.has(String(id))))

      // Uitpakken is alleen voor nog te verwerken bonnen. Na volledige
      // verwerking gaat mobiel direct terug naar het Uitpakken-overzicht.
      if (isMobileViewport && String(refreshedBatch?.import_status || '').toLowerCase() === 'processed') {
        navigate('/kassabonnen', { replace: true })
      }
    } catch (err) {
      const message = normalizeErrorMessage(err?.message) || 'De batch kon niet naar voorraad worden verwerkt.'
      setError(message)
      showUitpakkenFeedback(
        'error',
        message,
        { key: `uitpakken-process-error-${batch.batch_id}-${Date.now()}` }
      )
    } finally {
      setIsProcessingBatch(false)
    }
  }


  const diagByLineId = useMemo(() => {
    const entries = batchDiagnostics?.line_diagnostics || []
    return Object.fromEntries(entries.map((entry) => [entry.line_id, entry]))
  }, [batchDiagnostics])

  const lineUiStates = useMemo(() => {
    const lines = batch?.lines || []
    const selectedSet = new Set(selectedLineIds)
    return lines.map((line) => {
      const draft = getDraftValues(line)
      const saveState = lineSaveState[line.id] || { dirty: false, status: 'idle', message: '', error: '' }
      const processingStatus = line.processing_status || 'pending'
      const reviewDecision = line.review_decision || 'pending'
      const isSelected = selectedSet.has(line.id)
      const articleId = String(draft.articleId || line.matched_household_article_id || '')
      const defaultPresentation = inventoryHandlingByArticleId[articleId] || { handling: 'STOCK' }
      const defaultInventoryHandling = defaultPresentation.handling || 'STOCK'
      const inventoryHandlingOverride = inventoryHandlingOverridesByLineId[String(line.id)] || null
      const inventoryHandling = lineInventoryHandlingPresentation(defaultInventoryHandling, inventoryHandlingOverride)
      const selectionState = deriveLineSelectionState({
        line,
        draft,
        validLocationIds,
        processingStatus,
        locationTrackingLevel,
      })
      const {
        effectiveArticleId,
        hasValidArticle,
        hasValidProductOrArticle,
        hasProcessSource,
        hasArticleGroup,
        hasValidQuantity,
        hasValidLocation,
        isProcessable,
      } = selectionState

      // Display readiness needs the user's chosen group as well as the processing fields.
      // It must not depend on the persisted review_decision or a checkbox.
      const isVisuallyComplete = isProcessable && hasArticleGroup && !saveState.dirty

      let statusKey = 'new'
      let statusLabel = 'Nieuw'
      let statusReason = 'Regel wacht nog op beoordeling.'

      if (processingStatus === 'processed') {
        statusKey = 'processed'
        statusLabel = 'Verwerkt'
        statusReason = 'Regel is al naar voorraad verwerkt.'
      } else if (processingStatus === 'failed') {
        statusKey = 'action_needed'
        statusLabel = 'Actie nodig'
        statusReason = line.processing_error || 'Vorige verwerking mislukte; controleer deze regel.'
      } else if (isVisuallyComplete) {
        statusKey = 'ready'
        statusLabel = 'Klaar'
        statusReason = 'Locatie en artikelgroep zijn ingevuld; regel is klaar voor verwerking.'
      } else if (reviewDecision === 'ignored' && !isSelected) {
        statusKey = 'ignored'
        statusLabel = 'Genegeerd'
        statusReason = 'Door gebruiker overgeslagen.'
      } else if (reviewDecision === 'selected' || isSelected) {
        if (saveState.dirty) {
          statusKey = 'action_needed'
          statusLabel = 'Actie nodig'
          statusReason = 'Wijzigingen zijn nog niet opgeslagen.'
        } else if (!hasProcessSource) {
          statusKey = 'action_needed'
          statusLabel = 'Actie nodig'
          statusReason = 'Bonartikel ontbreekt.'
        } else if (!hasValidQuantity) {
          statusKey = 'action_needed'
          statusLabel = 'Actie nodig'
          statusReason = 'Aantal ontbreekt of is niet geldig.'
        } else if (!hasValidLocation) {
          statusKey = 'action_needed'
          statusLabel = 'Actie nodig'
          statusReason = 'Locatie ontbreekt.'
        } else {
          statusKey = 'ready'
          statusLabel = 'Klaar'
          statusReason = 'Regel is compleet en klaar voor verwerking.'
        }
      }

      let mappingState = 'unknown'
      if (hasValidArticle && line.suggested_household_article_id && String(line.suggested_household_article_id) === effectiveArticleId) {
        mappingState = 'known'
      } else if (hasValidArticle) {
        mappingState = 'new'
      }

      return {
        line,
        draft,
        saveState,
        reviewDecision,
        processingStatus,
        isSelected,
        hasValidArticle,
        hasValidProductOrArticle,
        hasProcessSource,
        hasArticleGroup,
        hasValidQuantity,
        hasValidLocation,
        statusKey,
        statusLabel,
        statusReason,
        mappingState,
        defaultInventoryHandling,
        inventoryHandlingOverride,
        inventoryHandling,
        isReadyForProcessing: isProcessable,
        isSelectionIncomplete: isSelected && !isProcessable && processingStatus !== 'processed',
        searchText: [line.article_name_raw, line.brand_raw, standardProductLabel(line), standardProductDetail(line), line.resolved_household_article_name]
          .filter(Boolean)
          .join(' ')
          .toLowerCase(),
      }
    })
  }, [batch?.lines, lineSaveState, lineDrafts, selectedLineIds, validLocationIds, inventoryHandlingByArticleId, inventoryHandlingOverridesByLineId, locationTrackingLevel])

  useEffect(() => {
    if (handlingReconcileRef.current || isLoading || busyLineId || isProcessingBatch) return
    const directLocation = directLocationOption(locationOptions)
    if (!directLocation?.id) return

    const entry = lineUiStates.find((candidate) => {
      if (candidate.processingStatus === 'processed') return false
      const articleId = String(candidate.draft.articleId || candidate.line.matched_household_article_id || '').trim()
      if (!articleId) return false
      const resolution = resolveEffectiveLineDestination({
        defaultHandling: candidate.defaultInventoryHandling,
        lineOverride: candidate.inventoryHandlingOverride,
        currentLocationId: candidate.draft.locationId,
        directLocationId: directLocation.id,
      })
      return resolution.requiresLocationChange
    })
    if (!entry) return

    const resolution = resolveEffectiveLineDestination({
      defaultHandling: entry.defaultInventoryHandling,
      lineOverride: entry.inventoryHandlingOverride,
      currentLocationId: entry.draft.locationId,
      directLocationId: directLocation.id,
    })
    handlingReconcileRef.current = true
    persistLineDraft(
      entry.line,
      { locationId: resolution.locationId },
      { defaultLocationPolicy: 'line_only', suppressSuccessFeedback: true },
    ).catch((reconcileError) => {
      const message = normalizeErrorMessage(reconcileError?.message || reconcileError)
        || 'De effectieve locatie kon niet worden toegepast.'
      showUitpakkenFeedback('error', message, { key: `uitpakken-handling-reconcile-${entry.line.id}-${Date.now()}` })
    }).finally(() => {
      handlingReconcileRef.current = false
    })
  }, [lineUiStates, locationOptions, isLoading, busyLineId, isProcessingBatch])

  const summaryCounts = useMemo(() => {
    const counts = {
      total: lineUiStates.length,
      ready: lineUiStates.filter((entry) => entry.statusKey === 'ready').length,
      action_needed: lineUiStates.filter((entry) => entry.statusKey === 'action_needed').length,
      ignored: lineUiStates.filter((entry) => entry.statusKey === 'ignored').length,
      processed: lineUiStates.filter((entry) => entry.statusKey === 'processed').length,
      new_mapping: countUniqueNewMappings(lineUiStates.map((entry) => entry.line)),
    }
    return counts
  }, [lineUiStates])

  const returnedLocationRef = useRef('')
  useEffect(() => {
    const params = new URLSearchParams(routeLocation.search)
    const selectedId = params.get('createdLocationId')
    const lineId = params.get('lineId')
    if (!selectedId || !lineId || isLoading || !batch || !locationOptions.some((option) => String(option.id) === selectedId)) return
    const key = `${batchId}:${lineId}:${selectedId}`
    if (returnedLocationRef.current === key) return
    const entry = lineUiStates.find((item) => String(item.line.id) === lineId)
    if (!entry || entry.processingStatus === 'processed') return
    returnedLocationRef.current = key
    navigate(buildBatchDetailPath(batchId), { replace: true })
    if (params.get('saveMode') === 'handling') handleLocationChoice(entry, selectedId, locationOptions)
    else if (String(entry.draft?.articleId || entry.line?.matched_household_article_id || '').trim()) setPendingDefaultLocationChoice({ lineId, locationId: selectedId })
    else persistLineDraft(entry.line, { locationId: selectedId }, { defaultLocationPolicy: 'line_only' })
  }, [routeLocation.search, batch, isLoading, locationOptions, lineUiStates, batchId])


  const filteredLineUiStates = useMemo(() => {
    const searchNeedle = searchValue.trim().toLowerCase()
    return lineUiStates.filter((entry) => {
      if (activeSummaryFilter !== 'all') {
        if (activeSummaryFilter === 'new_mapping' && entry.mappingState !== 'new') return false
        if (activeSummaryFilter !== 'new_mapping' && entry.statusKey !== activeSummaryFilter) return false
      }

      if (!isMobileViewport) {
        if (statusFilter !== 'all' && entry.statusKey !== statusFilter) return false
        if (mappingFilter !== 'all' && entry.mappingState !== mappingFilter) return false
        const value = entry.hasValidLocation
          ? locationOptions.find((location) => String(location.id) === String(entry.draft.locationId || ''))?.label || ''
          : ''
        if (locationTrackingEnabled && !matchesTableFilter(value, locationFilter)) return false
      }

      if (searchNeedle) {
        const locationLabel = locationOptions.find((location) => String(location.id) === String(entry.draft.locationId || ''))?.label || ''
        const articleGroupLabel = articleGroupOptions.find((group) => String(group.id) === String(entry.draft.articleGroupId || ''))?.name || ''
        const mappingLabel = entry.mappingState === 'known'
          ? 'bekende mapping'
          : entry.mappingState === 'new'
            ? 'nieuwe mapping'
            : 'onbekende mapping'
        const processingLabel = entry.processingStatus === 'processed' ? 'al naar voorraad verwerkt' : ''
        const searchableText = isMobileViewport
          ? [entry.searchText, entry.statusLabel, entry.statusReason, mappingLabel, ...(locationTrackingEnabled ? [locationLabel] : []), articleGroupLabel, processingLabel]
            .filter(Boolean)
            .join(' ')
            .toLowerCase()
          : entry.searchText
        const candidate = isExactTableFilter(searchValue) && !isMobileViewport ? formatReceiptLineLabel(entry.line.article_name_raw) : searchableText
        if (!matchesTableFilter(candidate, searchValue)) return false
      }
      return true
    })
  }, [lineUiStates, activeSummaryFilter, statusFilter, mappingFilter, locationFilter, searchValue, isMobileViewport, locationOptions, articleGroupOptions, locationTrackingEnabled])
  const selectedLineStates = useMemo(() => {
    const selectedSet = new Set(selectedLineIds)
    return lineUiStates.filter((entry) => selectedSet.has(entry.line.id))
  }, [lineUiStates, selectedLineIds])

  const visibleLineUiStates = useMemo(() => {
    // Mobiel is dit het kassabondetail: toon daar de volledige kassabon, dus ook
    // reeds verwerkte regels. Desktop behoudt de bestaande werkvoorraad-filter.
    const visible = isMobileViewport
      ? filteredLineUiStates
      : filteredLineUiStates.filter((entry) => entry.processingStatus !== 'processed')
    return sortItems(visible, !locationTrackingEnabled && tableSort.key === 'locatie' ? { key: 'bonartikel', direction: 'asc' } : tableSort, {
      bonartikel: (entry) => entry.line.article_name_raw || '',
      aantal: (entry) => Number(entry.line.quantity_raw ?? 0),
      standaardartikel: (entry) => standardProductLabel(entry.line),
      gekoppeld: (entry) => entry.line.resolved_household_article_name || '',
      artikelgroep: (entry) => (
        articleGroupOptions.find((group) => String(group.id) === String(entry.draft.articleGroupId || ''))?.name || ''
      ),
      locatie: (entry) => (locationOptions.find((location) => String(location.id) === String(entry.draft.locationId || ''))?.label || ''),
      status: (entry) => entry.statusLabel || '',
    })
  }, [filteredLineUiStates, tableSort, locationOptions, articleGroupOptions, isMobileViewport, locationTrackingEnabled])

  const mobileLinePagination = useMobilePagination(
    visibleLineUiStates,
    [searchValue, activeSummaryFilter, statusFilter, mappingFilter, locationFilter, tableSort.key, tableSort.direction].join('|'),
  )
  const [desktopLinePage, setDesktopLinePage] = useState(1)
  const desktopLinePageCount = Math.max(1, Math.ceil(visibleLineUiStates.length / 10))
  const currentDesktopLinePage = Math.min(desktopLinePage, desktopLinePageCount)
  const desktopPageLines = visibleLineUiStates.slice((currentDesktopLinePage - 1) * 10, currentDesktopLinePage * 10)
  useEffect(() => { setDesktopLinePage(1) }, [searchValue, activeSummaryFilter, statusFilter, mappingFilter, locationFilter, tableSort])
  useEffect(() => { if (desktopLinePage > desktopLinePageCount) setDesktopLinePage(desktopLinePageCount) }, [desktopLinePage, desktopLinePageCount])
  const renderedLineUiStates = isMobileViewport ? mobileLinePagination.pageItems : desktopPageLines

  const activeDetailEntry = useMemo(() => (
    lineUiStates.find((entry) => String(entry.line.id) === String(receiptLineId || activeDetailLineId))
      || null
  ), [lineUiStates, receiptLineId, activeDetailLineId])

  useEffect(() => {
    if (receiptLineId) setActiveDetailLineId(receiptLineId)
  }, [receiptLineId])

  useEffect(() => {
    if (!activeDetailLineId) return undefined
    function handleEscape(event) {
      if (event.key === 'Escape') closeReceiptLineDetail()
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [activeDetailLineId, batch?.batch_id])

  useEffect(() => {
    const previousReceiptLineId = previousReceiptLineIdRef.current
    previousReceiptLineIdRef.current = receiptLineId || ''
    if (previousReceiptLineId && !receiptLineId && batch?.batch_id) {
      refreshBatch(batch.batch_id).catch((refreshError) => {
        showUitpakkenFeedback('error', normalizeErrorMessage(refreshError?.message || refreshError) || 'De kassabontabel kon niet worden ververst.')
      })
    }
  }, [receiptLineId, batch?.batch_id])

  const simplificationLevelLabel = getStoreImportSimplificationLabel(household?.store_import_simplification_level || 'gebalanceerd')

  function openReceiptLineDetail(lineId) {
    setActiveDetailLineId(String(lineId || ''))
  }

  async function closeReceiptLineDetail() {
    setActiveDetailLineId('')
    if (batch?.batch_id) {
      try {
        await refreshBatch(batch.batch_id)
      } catch (refreshError) {
        showUitpakkenFeedback('error', normalizeErrorMessage(refreshError?.message || refreshError) || 'De kassabontabel kon niet worden ververst.')
      }
    }
  }

  function handleSummaryTileClick(nextKey) {
    setActiveSummaryFilter(nextKey)
    setStatusFilter(nextKey === 'new_mapping' ? 'all' : nextKey)
  }

  function resetFilters() {
    setActiveSummaryFilter('all')
    setStatusFilter('all')
    setMappingFilter('all')
    setLocationFilter('all')
    setSearchValue('')
    closeLocationPicker()
  }

  function showExceptionsOnly() {
    setActiveSummaryFilter('all')
    setStatusFilter('action_needed')
    setLocationFilter('missing')
    setMappingFilter('all')
  }

  function toggleLineSelection(lineId) {
    setSelectedLineIds((current) => current.includes(lineId) ? current.filter((value) => value !== lineId) : [...current, lineId])
  }

  function toggleSelectAllVisible() {
    const visibleIds = renderedLineUiStates.map((entry) => entry.line.id)
    const visibleIdSet = new Set(visibleIds)
    const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedLineIds.includes(id))
    setSelectedLineIds((current) => {
      const retained = current.filter((id) => !visibleIdSet.has(id))
      return allSelected ? retained : [...retained, ...visibleIds]
    })
  }





  const allVisibleSelected = renderedLineUiStates.length > 0 && renderedLineUiStates.every((entry) => selectedLineIds.includes(entry.line.id))
  const mobileSelectableLineIds = isMobileViewport
    ? mobileLinePagination.pageItems.filter((entry) => entry.processingStatus !== 'processed').map((entry) => entry.line.id)
    : []
  const allMobileLinesSelected = mobileSelectableLineIds.length > 0 && mobileSelectableLineIds.every((id) => selectedLineIds.includes(id))

  function toggleSelectAllMobileLines() {
    if (!isMobileViewport || mobileSelectableLineIds.length === 0) return
    const selectableSet = new Set(mobileSelectableLineIds)
    setSelectedLineIds((current) => {
      const retained = current.filter((id) => !selectableSet.has(id))
      return allMobileLinesSelected ? retained : [...retained, ...mobileSelectableLineIds]
    })
  }

  const tabContent = {
    Bonregels: (
      <>
        <div style={{ display: 'grid', gap: '16px' }} data-testid="receipt-detail-page">
          {!isReceiptLineDetail ? (<>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap', alignItems: 'start' }}>
            {isMobileViewport ? (
              <div className="rz-mobile-unpack-receipt-title" data-testid="mobile-unpack-receipt-title">
                {batch?.store_label || batch?.store_name || providerLabel(activeProvider)} · {batch?.purchase_date || 'Onbekende datum'}
              </div>
            ) : (
              <div style={{ display: 'grid', gap: '4px' }}>
                <div style={{ color: 'var(--color-ui-primary)' }}>{batch?.purchase_date || 'Onbekende datum'} · {batch?.store_label || batch?.store_name || providerLabel(activeProvider)}</div>
                <div style={{ color: 'var(--color-ui-primary)' }}>Status: {batch ? batchStatusLabel(batch.import_status) : 'Laden'} · {summaryCounts.total} regels · Vereenvoudigingsniveau: {simplificationLevelLabel}</div>
              </div>
            )}
            {!isMobileViewport ? (
              <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
                <Button variant="secondary" type="button" onClick={handleExportSelected} disabled={selectedLineIds.length === 0} data-testid="receipt-export-button">Exporteren</Button>
                {locationTrackingEnabled ? <Button variant="secondary" type="button" onClick={openBulkLocationPicker} disabled={selectedLineIds.length === 0 || isProcessingBatch || isViewer} data-testid="receipt-bulk-location-button">Locatie toepassen</Button> : null}
                <Button variant="secondary" onClick={handlePrimaryProcessClick} disabled={isProcessingBatch || isViewer} data-testid="receipt-process-button">Naar voorraad</Button>
              </div>
            ) : null}
          </div>

          {!isMobileViewport ? (
            <div style={{ color: 'var(--color-ui-primary)' }}>Totaal: {summaryCounts.total} · Klaar: {summaryCounts.ready} · Actie nodig: {summaryCounts.action_needed} · Verwerkt: {summaryCounts.processed}</div>
          ) : null}

          {isMobileViewport ? (
            <>
              <section className="rz-mobile-unpack-search-filter" aria-label="Bonregels zoeken en filteren" data-testid="mobile-unpack-search-filter">
                <input
                  className="rz-input"
                  type="search"
                  value={tableFilterDisplayValue(searchValue)}
                  onChange={(event) => setSearchValue(event.target.value)}
                  placeholder="Zoek of filter bonregels"
                  aria-label="Zoek of filter bonregels"
                  data-testid="mobile-unpack-search-filter-input"
                />
              </section>
              <div className="rz-mobile-table-select-row">
                <label className="rz-mobile-unpack-select-all-lines" data-testid="mobile-unpack-select-all-lines">
                  <input
                    type="checkbox"
                    checked={allMobileLinesSelected}
                    onChange={toggleSelectAllMobileLines}
                    aria-label="Selecteer alle artikelregels"
                  />
                  <span>Alles</span>
                </label>
              </div>
            </>
          ) : null}

          <Table wrapperClassName="rz-store-batch-table-wrapper" tableClassName="rz-store-workbench-table rz-data-table--sticky-header rz-data-table--sticky-filters" dataTestId="receipt-lines-table" tableStyle={{ tableLayout: 'fixed', width: buildTableWidth(Object.fromEntries(storeBatchTableColumns.map(({ key, width }) => [key, lineColumnWidths[key] ?? width]))), minWidth: buildTableWidth(Object.fromEntries(storeBatchTableColumns.map(({ key, width }) => [key, lineColumnWidths[key] ?? width]))), '--rz-sticky-header-offset': '36px' }}>
              <colgroup>
                <col style={{ width: `${lineColumnWidths.select}px` }} />
                <col style={{ width: `${lineColumnWidths.bonartikel}px` }} />
                <col style={{ width: `${lineColumnWidths.aantal}px` }} />
                {locationTrackingEnabled ? <col style={{ width: `${lineColumnWidths.locatie ?? 260}px` }} /> : null}
                <col style={{ width: `${lineColumnWidths.gekoppeld}px` }} />
              </colgroup>
              <thead>
                <tr className="rz-table-header">
                  <ResizableHeaderCell columnKey="select" widths={lineColumnWidths} onStartResize={startLineResize} style={{ width: '44px' }}>
                    {!isMobileViewport ? <input type="checkbox" checked={allVisibleSelected} onChange={toggleSelectAllVisible} aria-label="Selecteer alle zichtbare regels" /> : null}
                  </ResizableHeaderCell>
                  <ResizableHeaderCell columnKey="bonartikel" widths={lineColumnWidths} onStartResize={startLineResize} className="rz-store-batch-col-item" sortable isSorted={tableSort.key === 'bonartikel'} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { bonartikel: 'asc', aantal: 'desc', status: 'asc' }))}>Bonartikel</ResizableHeaderCell>
                  <ResizableHeaderCell columnKey="aantal" widths={lineColumnWidths} onStartResize={startLineResize} className="rz-num rz-store-batch-col-quantity" sortable isSorted={tableSort.key === 'aantal'} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { bonartikel: 'asc', aantal: 'desc', verwerking: 'asc', locatie: 'asc', gekoppeld: 'asc' }))}>Aantal</ResizableHeaderCell>
                  {locationTrackingEnabled ? <ResizableHeaderCell columnKey="locatie" widths={lineColumnWidths} onStartResize={startLineResize} sortable isSorted={tableSort.key === 'locatie'} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { bonartikel: 'asc', aantal: 'desc', locatie: 'asc', gekoppeld: 'asc' }))}>Locatie</ResizableHeaderCell> : null}
                  <ResizableHeaderCell columnKey="gekoppeld" widths={lineColumnWidths} onStartResize={startLineResize} sortable isSorted={tableSort.key === 'gekoppeld'} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { bonartikel: 'asc', aantal: 'desc', locatie: 'asc', gekoppeld: 'asc' }))}>Artikelgroep</ResizableHeaderCell>
                </tr>
                <tr className="rz-table-filters">
                  <th />
                  <th><TableColumnFilter rows={lineUiStates.filter((entry) => entry.processingStatus !== 'processed')} getValue={(entry) => formatReceiptLineLabel(entry.line.article_name_raw)} value={searchValue} onChange={setSearchValue} ariaLabel="Filter op bonartikel of artikelgroep" /></th>
                  <th />
                  {locationTrackingEnabled ? <th><TableColumnFilter rows={lineUiStates.filter((entry) => entry.processingStatus !== 'processed')} getValue={(entry) => entry.hasValidLocation ? locationOptions.find((location) => String(location.id) === String(entry.draft.locationId || ''))?.label || '' : ''} value={locationFilter} onChange={setLocationFilter} ariaLabel="Filter op locatie" /></th> : null}
                  <th />
                </tr>
              </thead>
              <tbody>
                {renderedLineUiStates.length === 0 ? (
                  <tr><td colSpan={storeBatchTableColumns.length}>Geen open bonregels in deze selectie.</td></tr>
                ) : renderedLineUiStates.map((entry) => {
                  const { line } = entry
                  const selected = entry.isSelected
                  const mobileReadinessClass = !isMobileViewport
                    ? ''
                    : entry.processingStatus === 'processed'
                      ? 'rz-mobile-unpack-row--processed'
                      : entry.statusKey === 'ready'
                        ? 'rz-mobile-unpack-row--ready'
                        : entry.statusKey === 'action_needed'
                          ? 'rz-mobile-unpack-row--action-needed'
                          : 'rz-mobile-unpack-row--new'
                  const rowClassName = ['rz-store-workbench-row', selected ? 'rz-row-selected' : '', mobileReadinessClass].filter(Boolean).join(' ')
                  return (
                    <tr
                      key={line.id}
                      className={rowClassName}
                      data-testid={`receipt-line-${line.id}`}
                      title={entry.processingStatus === 'processed' ? 'Artikel al naar voorraad overgezet.' : isMobileViewport ? 'Tik voor bonartikeldetails' : 'Dubbelklik om bonartikeldetails te openen'}
                      tabIndex={isMobileViewport ? 0 : undefined}
                      aria-label={isMobileViewport ? `Details van ${formatReceiptLineLabel(line.article_name_raw)} openen` : undefined}
                      onClick={isMobileViewport ? (event) => {
                        // Checkbox, dropdowns en andere rij-acties mogen geen details openen.
                        if (event.target.closest('button, input, select, textarea, a, [role="button"], [role="combobox"]')) return
                        openReceiptLineDetail(line.id)
                      } : undefined}
                      onKeyDown={isMobileViewport ? (event) => {
                        if (event.target !== event.currentTarget) return
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault()
                          openReceiptLineDetail(line.id)
                        }
                      } : undefined}
                      onDoubleClick={isMobileViewport ? undefined : () => openReceiptLineDetail(line.id)}
                    >
                      <td onClick={(event) => event.stopPropagation()}><input type="checkbox" checked={selected} onChange={() => toggleLineSelection(line.id)} aria-label={`Selecteer ${line.article_name_raw}`} data-testid={`receipt-line-select-${line.id}`} /></td>
                      <td className="rz-store-batch-col-item">
                        <div className="rz-store-primary" style={{ fontWeight: 400 }}>{formatReceiptLineLabel(line.article_name_raw)}</div>
                        {isMobileViewport ? (
                          <>
                            <span
                              className={`rz-mobile-unpack-line-status rz-mobile-unpack-line-status--${entry.processingStatus === 'processed' ? 'processed' : entry.statusKey === 'action_needed' ? 'failed' : 'pending'}`}
                              data-testid={`receipt-line-mobile-status-${line.id}`}
                            >
                              {entry.processingStatus === 'processed' ? '✓ Naar voorraad' : entry.statusKey === 'action_needed' ? '⚠ Actie nodig' : '○ Nog te verwerken'}
                            </span>
                            <button
                              type="button"
                              className="rz-mobile-unpack-line-details"
                              onClick={(event) => { event.stopPropagation(); openReceiptLineDetail(line.id) }}
                              data-testid={`receipt-line-mobile-details-${line.id}`}
                            >
                              Details
                            </button>
                          </>
                        ) : null}
                        <span data-testid={`receipt-line-status-${line.id}`} style={{ display: 'none' }}>{entry.statusKey}</span>
                      </td>
                      <td className="rz-num rz-store-batch-col-quantity"><div className="rz-store-amount">{formatDutchReceiptQuantity(line.quantity_raw, line.unit_raw)}</div></td>
                      {locationTrackingEnabled ? (
<td onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
                        {isMobileViewport ? (
                          <div className="rz-mobile-unpack-location-field">
                          <Select
                            className="rz-mobile-unpack-shared-select"
                            value={entry.draft.locationId || ''}
                            options={[
                              { value: '', label: 'Kies locatie' },
                              ...locationOptions.filter((location) => location.type === 'sublocation' || !location.has_sublocations).map((location) => ({ value: String(location.id), label: location.label })),
                              { value: '__choose_location__', label: 'Locatie kiezen of toevoegen...' },
                            ]}
                            disabled={isViewer || entry.processingStatus === 'processed'}
                            ariaLabel={`Locatie voor ${line.article_name_raw}`}
                            dataTestId={`receipt-line-location-select-${line.id}`}
                            onChange={(nextValue) => {
                              if (nextValue === '__choose_location__') {
                                openLocationPicker(line.id, 'handling')
                                return
                              }
                              handleLocationChoice(entry, nextValue)
                            }}
                          />
                          {canManageLocations && !isViewer && entry.processingStatus !== 'processed' ? (
                            <button
                              type="button"
                              className="rz-mobile-unpack-add-location"
                              data-testid={`mobile-unpack-add-location-${line.id}`}
                              onClick={() => openLocationPicker(line.id, 'handling')}
                            >
                              {sublocationTrackingEnabled ? "+ Nieuwe locatie / sublocatie" : "+ Nieuwe locatie"}
                            </button>
                          ) : null}
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="rz-input rz-store-select"
                            disabled={busyLineId === line.id || isProcessingBatch || isViewer}
                            aria-label={`Locatie voor ${line.article_name_raw}`}
                            data-testid={`receipt-line-location-select-${line.id}`}
                            onClick={() => openLocationPicker(line.id, 'handling')}
                            style={{ width: '100%', textAlign: 'left', cursor: busyLineId === line.id || isProcessingBatch || isViewer ? 'not-allowed' : 'pointer' }}
                          >
                            {locationLabelForDraft(entry.draft) || 'Kies locatie'}
                          </button>
                        )}
                      </td>
) : null}
                      <td onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
              {isMobileViewport ? (
                <Select
                  className="rz-mobile-unpack-shared-select"
                  value={entry.draft.articleGroupId || ''}
                  options={[
                    { value: '', label: 'Niet ingedeeld' },
                    ...articleGroupOptions.map((group) => ({ value: String(group.id), label: group.name })),
                    ...(canCreateArticleGroup ? [{ value: '__add_article_group__', label: 'Artikelgroep toevoegen' }] : []),
                  ]}
                  persistentOptionValues={canCreateArticleGroup ? ['__add_article_group__'] : []}
                  disabled={isViewer || entry.processingStatus === 'processed'}
                  ariaLabel={`Artikelgroep voor ${line.article_name_raw}`}
                  dataTestId={`receipt-line-article-group-select-${line.id}`}
                  onChange={(nextValue, searchQuery) => {
                    if (nextValue === '__add_article_group__') {
                      openCreateArticleGroup(line.id, searchQuery)
                      return
                    }
                    persistLineDraft(line, { articleGroupId: nextValue })
                  }}
                />
              ) : (
                <SelectField
                  className="rz-input rz-inline-input"
                  value={entry.draft.articleGroupId || ''}
                  disabled={busyLineId === line.id || isProcessingBatch || isViewer}
                  aria-label={`Artikelgroep voor ${line.article_name_raw}`}
                  data-testid={`receipt-line-article-group-select-${line.id}`}
                  onChange={(event) => {
                    const nextValue = event.target.value
                    if (nextValue === '__add_article_group__') {
                      openCreateArticleGroup(line.id)
                      return
                    }
                    persistLineDraft(line, { articleGroupId: nextValue })
                  }}
                >
                  <option value="">Niet ingedeeld</option>
                  {articleGroupOptions.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}
                  {canCreateArticleGroup ? <option value="__add_article_group__">Artikelgroep toevoegen</option> : null}
                </SelectField>
              )}
            </td>
                    </tr>
                  )
                })}
              </tbody>
            </Table>
            {isMobileViewport ? <MobilePaginationControls {...mobileLinePagination} ariaLabel="Paginering Bonregels Uitpakken" /> : desktopLinePageCount > 1 ? <Pagination page={currentDesktopLinePage} pageCount={desktopLinePageCount} onPageChange={setDesktopLinePage} /> : null}
            {isMobileViewport ? (
              <div className="rz-mobile-table-bulk-actions" data-testid="mobile-unpack-detail-bulk-actions">
                {locationTrackingEnabled ? <Button variant="secondary" type="button" onClick={openBulkLocationPicker} disabled={selectedLineIds.length === 0 || isProcessingBatch || isViewer} data-testid="receipt-bulk-location-button">Pas standaardlocatie toe</Button> : null}
                <Button variant="secondary" onClick={handlePrimaryProcessClick} disabled={isProcessingBatch || isViewer} data-testid="receipt-process-button">Naar voorraad</Button>
              </div>
            ) : null}

          </>) : null}

          {activeDetailEntry ? (() => {
            const { line, draft } = activeDetailEntry
            const lineBusy = busyLineId === line.id || isProcessingBatch
            const selectedLocationLabel = locationLabelForDraft(draft)
            const barcodeState = barcodeStates[line.id] || {}
            const universalProductValue = firstTextValue(
              barcodeState.productName,
              standardProductLabel(line)
            )
            const selectedHouseholdArticleId = String(
              draft.articleId || ''
            ).trim()
            const alreadyLinked = Boolean(
              selectedHouseholdArticleId
              && String(
                barcodeState.linkedHouseholdArticleId || ''
              ) === selectedHouseholdArticleId
            )
            const canLinkBarcode = !lineBusy
              && !isViewer
              && barcodeState.matchStatus === 'matched'
              && Boolean(barcodeState.gtin)
              && Boolean(barcodeState.globalProductId)
              && Boolean(selectedHouseholdArticleId)
              && !alreadyLinked
            return (
              <div className="rz-modal-backdrop rz-receipt-line-detail-backdrop" role="presentation" onMouseDown={closeReceiptLineDetail} data-testid="receipt-line-detail-overlay">
                <div className="rz-modal-card rz-receipt-line-detail-modal" role="dialog" aria-modal="true" aria-labelledby="receipt-line-detail-title" onMouseDown={(event) => event.stopPropagation()}>
                  <section className="rz-receipt-line-detail" data-testid="receipt-line-detail-panel">
                    <div className="rz-receipt-line-detail__header">
                      <h3 id="receipt-line-detail-title">Bonartikel details</h3>
                    </div>
                <dl className="rz-receipt-line-detail__grid">
                  <div><dt>Bonartikel</dt><dd>{formatReceiptLineLabel(line.article_name_raw)}</dd></div>
                  <div><dt>Winkel</dt><dd>{batch?.store_label || batch?.store_name || providerLabel(activeProvider)}</dd></div>
                  <div><dt>Aankoopdatum</dt><dd>{batch?.purchase_date || 'Onbekend'}</dd></div>
                  <div><dt>Aantal</dt><dd style={{ display: 'grid', gap: '6px' }}>
                    <input
                      className="rz-input rz-inline-input"
                      type="text"
                      inputMode="decimal"
                      aria-label="Aantal"
                      data-testid={`receipt-line-quantity-${line.id}`}
                      value={quantityDrafts[line.id]?.quantity ?? formatDutchQuantityNumber(line.quantity_raw)}
                      disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed'}
                      onChange={(event) => setQuantityDrafts((current) => ({
                        ...current,
                        [line.id]: { quantity: event.target.value.replace(/\./g, ','), unit: current[line.id]?.unit ?? String(line.unit_raw ?? '') },
                      }))}
                    />
                    <input
                      className="rz-input rz-inline-input"
                      type="text"
                      aria-label="Eenheid"
                      data-testid={`receipt-line-unit-${line.id}`}
                      value={quantityDrafts[line.id]?.unit ?? String(line.unit_raw ?? '')}
                      disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed'}
                      onChange={(event) => setQuantityDrafts((current) => ({
                        ...current,
                        [line.id]: { quantity: current[line.id]?.quantity ?? formatDutchQuantityNumber(line.quantity_raw), unit: event.target.value },
                      }))}
                    />
                    <Button
                      type="button"
                      variant="primary"
                      disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed' || !quantityDrafts[line.id]}
                      onClick={() => saveLineQuantity(line)}
                      data-testid={`receipt-line-save-quantity-${line.id}`}
                    >Opslaan</Button>
                  </dd></div>
                  {locationTrackingEnabled ? <div className="rz-receipt-line-detail__wide"><dt>{sublocationTrackingEnabled ? "Locatie / sublocatie" : "Locatie"}</dt><dd><button type="button" className="rz-input rz-store-select" data-testid={`receipt-line-location-select-${line.id}`} disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed'} onClick={() => openLocationPicker(line.id)}>{selectedLocationLabel || 'Kies locatie'}</button></dd></div> : null}

                  <div className="rz-receipt-line-detail__wide"><dt>Artikelgroep</dt><dd><SelectField className="rz-input rz-inline-input" data-testid={`receipt-line-article-group-select-${line.id}`} value={draft.articleGroupId || ''} disabled={lineBusy || isViewer} onChange={(event) => { const nextValue = event.target.value; if (nextValue === '__add_article_group__') { openCreateArticleGroup(line.id); return } persistLineDraft(line, { articleGroupId: nextValue }) }}><option value="">Niet ingedeeld</option>{articleGroupOptions.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}{canCreateArticleGroup ? <option value="__add_article_group__">Artikelgroep toevoegen</option> : null}</SelectField></dd></div>
                  <div className="rz-receipt-line-detail__wide"><dt>Barcode / GTIN</dt><dd>
                    <BarcodeIdentityField lineId={line.id} value={barcodeDrafts[line.id] || ''} disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed'} state={barcodeStates[line.id] || { status: 'idle', message: '' }} onChange={(nextValue) => updateBarcodeDraft(line.id, nextValue)} onValidate={() => validateReceiptLineBarcode(line.id)} showScan={false} />
                    {isMobileViewport && (
                      isFrontteamMemberFromContext(readStoredAuthContext())
                      || isHouseholdAdminFromContext(readStoredAuthContext())
                    ) ? (
                      <ArticleBarcodeScanAction articleName={line.article_name_raw || 'Bonartikel'}
                        currentBarcode={barcodeInitialValue(line)}
                        testId={`unpack-line-barcode-scan-${line.id}`}
                        disabled={lineBusy || isViewer || activeDetailEntry.processingStatus === 'processed'}
                        onConfirm={(gtin, options) => saveDirectScannedReceiptBarcode(line, gtin, options)} />
                    ) : null}
                    {isMobileViewport && activeDetailEntry.processingStatus === 'processed'
                      ? <p className="rz-modal-text">Deze bonregel is al verwerkt. De barcode kan hier niet meer worden gewijzigd.</p>
                      : null}
                  </dd></div>
                  <div className="rz-receipt-line-detail__wide">
                    <dt>Universeel artikel</dt>
                    <dd style={{ display: 'grid', gap: '10px' }}>
                      <input
                        className="rz-input rz-inline-input rz-receipt-line-detail__readonly-value"
                        value={universalProductValue}
                        placeholder="Niet gekoppeld"
                        readOnly
                        aria-label={`Universeel artikel voor bonregel ${line.id}`}
                        data-testid={`receipt-line-standard-product-${line.id}`}
                      />
                      {barcodeState.matchStatus === 'matched' ? (
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: '10px',
                            flexWrap: 'wrap',
                          }}
                        >
                          <Button
                            type="button"
                            variant="primary"
                            disabled={!canLinkBarcode}
                            onClick={() => linkReceiptLineBarcode(line, draft)}
                            data-testid={`receipt-line-barcode-link-${line.id}`}
                          >
                            {lineBusy
                              ? 'Koppelen…'
                              : alreadyLinked
                                ? 'Al gekoppeld'
                                : 'Koppelen'}
                          </Button>
                          {!selectedHouseholdArticleId ? (
                            <span>Het technische voorraadartikel bestaat nog niet.</span>
                          ) : null}
                        </div>
                      ) : null}
                    </dd>
                  </div>
                    </dl>
                    <div className="rz-modal-actions">
                      <Button type="button" variant="secondary" onClick={closeReceiptLineDetail}>OK</Button>
                    </div>
                  </section>
                </div>
              </div>
            )
          })() : null}


          {newArticleGroupLineId ? (
            <div
              className="rz-modal-backdrop"
              role="presentation"
              onClick={closeCreateArticleGroup}
            >
              <div
                className="rz-modal-card"
                role="dialog"
                aria-modal="true"
                aria-labelledby="new-article-group-title"
                onClick={(event) => event.stopPropagation()}
              >
                <h3 id="new-article-group-title" className="rz-modal-title">Nieuwe artikelgroep</h3>
                <label className="rz-input-field">
                  <div className="rz-label">Artikelgroepnaam</div>
                  <input
                    className="rz-input"
                    autoFocus
                    value={newArticleGroupName}
                    onChange={(event) => setNewArticleGroupName(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') createAndSelectArticleGroup()
                    }}
                    placeholder="Bijvoorbeeld: Groente"
                    disabled={isCreatingArticleGroup}
                  />
                </label>
                <div className="rz-modal-actions">
                  <Button type="button" variant="secondary" onClick={closeCreateArticleGroup} disabled={isCreatingArticleGroup}>
                    Annuleren
                  </Button>
                  <Button type="button" onClick={createAndSelectArticleGroup} disabled={isCreatingArticleGroup}>
                    {isCreatingArticleGroup ? 'Opslaan?' : 'Opslaan en koppelen'}
                  </Button>
                </div>
              </div>
            </div>
          ) : null}

          {locationTrackingEnabled && pendingDefaultLocationChoice ? (
            <div
              className="rz-modal-backdrop"
              role="presentation"
              onClick={cancelDefaultLocationChoice}
            >
              <div
                className="rz-modal-card"
                role="dialog"
                aria-modal="true"
                aria-labelledby="default-location-choice-title"
                onClick={(event) => event.stopPropagation()}
              >
                <h3 id="default-location-choice-title" className="rz-modal-title">
                  Standaardlocatie instellen
                </h3>
                <p className="rz-modal-text">
                  Wil je deze locatie voortaan als standaardlocatie voor dit artikel gebruiken?
                </p>
                <div className="rz-modal-actions">
                  <Button
                    variant="secondary"
                    type="button"
                    onClick={cancelDefaultLocationChoice}
                  >
                    Annuleren
                  </Button>
                  <Button
                    variant="secondary"
                    type="button"
                    onClick={() => confirmDefaultLocationChoice('line_only')}
                  >
                    Alleen voor deze bonregel
                  </Button>
                  <Button
                    variant="primary"
                    type="button"
                    onClick={() => confirmDefaultLocationChoice('article_default')}
                  >
                    Als standaardlocatie gebruiken
                  </Button>
                </div>
              </div>
            </div>
          ) : null}
          {locationTrackingEnabled && locationPickerLineId ? (() => {
            const pickerIsBulk = locationPickerMode === 'bulk'
            const pickerEntry = pickerIsBulk ? null : lineUiStates.find((entry) => String(entry.line.id) === String(locationPickerLineId))
            if (!pickerIsBulk && !pickerEntry) return null

            const pickerOptions = filteredLocationOptions()
            const activeSpaceMatches = pickerOptions.some((location) => String(location.space_id || location.id) === String(activeLocationSpaceId || ''))
            const visibleSpaceId = locationPickerSearch.trim() && !activeSpaceMatches
              ? String(pickerOptions[0]?.space_id || pickerOptions[0]?.id || '')
              : activeLocationSpaceId
            const visibleSublocations = activeSublocationOptions(visibleSpaceId)
            const selectedSet = new Set(selectedLineIds)
            const pickerTargetCount = pickerIsBulk
              ? lineUiStates.filter((entry) => selectedSet.has(entry.line.id) && entry.processingStatus !== 'processed').length
              : 1
            const pickerLineBusy = isProcessingBatch || (!pickerIsBulk && busyLineId === pickerEntry.line.id)

            return (
              <div className="rz-modal-backdrop" role="presentation" onClick={closeLocationPicker}>
                <div
                  className="rz-modal-card"
                  role="dialog"
                  aria-modal="true"
                  aria-labelledby="location-picker-title"
                  onClick={(event) => event.stopPropagation()}
                  style={{ width: 'min(600px, calc(100vw - 48px))', maxHeight: '90vh', overflow: 'auto' }}
                >
                  <h3 id="location-picker-title" className="rz-modal-title">
                    {pickerIsBulk ? 'Locatie toepassen op geselecteerde regels' : sublocationTrackingEnabled ? 'Locatie / sublocatie kiezen' : 'Locatie kiezen'}
                  </h3>
                  <p className="rz-modal-text">
                    {pickerIsBulk
                      ? `${pickerTargetCount} geselecteerde open regel(s)`
                      : formatReceiptLineLabel(pickerEntry.line.article_name_raw)}
                  </p>
                  <input
                    className="rz-input"
                    type="text"
                    autoFocus
                    placeholder={sublocationTrackingEnabled ? "Zoek locatie of sublocatie..." : "Zoek locatie..."}
                    value={locationPickerSearch}
                    onChange={(event) => setLocationPickerSearch(event.target.value)}
                    data-testid={pickerIsBulk ? 'receipt-bulk-location-search' : `receipt-line-location-search-${pickerEntry.line.id}`}
                  />
                  <div className="rz-unpack-location-picker-columns" style={{ display: 'grid', gridTemplateColumns: sublocationTrackingEnabled ? 'minmax(0, 1fr) minmax(0, 1fr)' : 'minmax(0, 1fr)', gap: '14px', overflow: 'hidden', marginTop: '12px' }}>
                    <div style={{ display: 'grid', gap: '8px', minWidth: 0 }}>
                      <div style={{ color: 'var(--color-ui-primary)', fontSize: 14, fontWeight: 400, letterSpacing: '0' }}>Stap 1: locatie</div>
                      <div style={{ display: 'grid', gap: '6px', height: '246px', overflowY: 'auto', padding: '6px', border: '1px solid #d8e8de', borderRadius: '12px', background: '#f8fbf9', alignContent: 'start', gridAutoRows: '42px' }}>
                        {pickerOptions.length ? pickerOptions.map((location) => {
                          const sublocations = sublocationOptionsForSpace(locationOptions, location.space_id || location.id)
                          const hasSublocations = sublocations.length > 0
                          const active = String(visibleSpaceId || '') === String(location.space_id || location.id)
                          return (
                            <button
                              key={location.id}
                              type="button"
                              disabled={pickerLineBusy}
                              onMouseEnter={() => hasSublocations ? activateLocationSpaceDelayed(location.space_id || location.id) : null}
                              onFocus={() => hasSublocations ? activateLocationSpaceDelayed(location.space_id || location.id) : null}
                              onClick={() => {
                                if (hasSublocations) {
                                  activateLocationSpaceNow(location.space_id || location.id)
                                  return
                                }
                                applyPickedLocation(String(location.id))
                              }}
                              title={hasSublocations ? 'Kies een sublocatie binnen deze locatie' : 'Kies deze locatie'}
                              style={{
                                appearance: 'none',
                                width: '100%',
                                border: active ? '1px solid var(--color-ui-primary)' : '1px solid #d8e8de',
                                background: active ? '#e8f4ec' : '#ffffff',
                                color: 'var(--color-text-primary)',
                                borderRadius: '10px',
                                height: '42px',
                                padding: '0 12px',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'space-between',
                                gap: '12px',
                                fontSize: 14,
                                fontWeight: 500,
                                lineHeight: 1.3,
                                textAlign: 'left',
                                cursor: pickerLineBusy ? 'not-allowed' : 'pointer',
                                boxShadow: active ? '0 0 0 1px color-mix(in srgb, var(--color-ui-primary) 8%, transparent)' : 'none',
                              }}
                            >
                              <span>{location.label}</span>
                              <span style={{ color: hasSublocations ? 'var(--color-ui-primary)' : '#9aa8a0', fontSize: 14, fontWeight: 700 }}>
                                {hasSublocations ? '›' : ''}
                              </span>
                            </button>
                          )
                        }) : (
                          <div style={{ color: '#5f7a68', fontSize: 13, padding: '10px 12px' }}>Geen locatie gevonden.</div>
                        )}
                      </div>
                      {canManageLocations ? (
                        <Button
                          variant="secondary"
                          type="button"
                          disabled={pickerLineBusy || isCreatingLocation}
                          onClick={() => startInlineLocationCreate('space')}
                          data-testid="receipt-location-create-space"
                        >
                          + Nieuwe locatie
                        </Button>
                      ) : null}
                    </div>

                    {sublocationTrackingEnabled ? (
<div style={{ display: 'grid', gap: '8px', minWidth: 0 }}>
                      <div style={{ color: 'var(--color-ui-primary)', fontSize: 14, fontWeight: 400, letterSpacing: '0' }}>Stap 2: sublocatie</div>
                      <div style={{ display: 'grid', gap: '6px', height: '246px', overflowY: 'auto', padding: '6px', border: '1px solid #d8e8de', borderRadius: '12px', background: '#f8fbf9', alignContent: 'start', gridAutoRows: '42px' }}>
                        {visibleSublocations.length ? visibleSublocations.map((location) => (
                          <button
                            key={location.id}
                            type="button"
                            disabled={pickerLineBusy}
                            onClick={() => applyPickedLocation(String(location.id))}
                            style={{
                              appearance: 'none',
                              width: '100%',
                              border: '1px solid #d8e8de',
                              background: '#ffffff',
                              color: 'var(--color-text-primary)',
                              borderRadius: '10px',
                              height: '42px',
                              padding: '0 12px',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'space-between',
                              gap: '12px',
                              fontSize: 14,
                              fontWeight: 500,
                              lineHeight: 1.3,
                              textAlign: 'left',
                              cursor: pickerLineBusy ? 'not-allowed' : 'pointer',
                            }}
                          >
                            <span>{location.sublocation_label || location.label}</span>
                            <span style={{ color: 'var(--color-ui-primary)', fontSize: 14, fontWeight: 700 }}>✓</span>
                          </button>
                        )) : null}
                      </div>
                      {canManageLocations ? (
                        <Button
                          variant="secondary"
                          type="button"
                          disabled={pickerLineBusy || isCreatingLocation}
                          onClick={() => startInlineLocationCreate('sublocation')}
                          data-testid="receipt-location-create-sublocation"
                        >
                          + Nieuwe sublocatie
                        </Button>
                      ) : null}
                    </div>
) : null}
                  </div>
                  {canManageLocations && locationCreateMode ? (
                    <div
                      data-testid="receipt-location-create-panel"
                      style={{ marginTop: 14, padding: 12, border: '1px solid #d8e8de', borderRadius: 12, background: '#f8fbf9', display: 'grid', gap: 10 }}
                    >
                      <div style={{ color: 'var(--color-text-primary)', fontWeight: 600 }}>
                        {locationCreateMode === 'space' ? 'Nieuwe locatie' : 'Nieuwe sublocatie'}
                      </div>
                      {locationCreateMode === 'sublocation' ? (
                        <label className="rz-input-field">
                          <div className="rz-label">Locatie</div>
                          <SelectField
                            className="rz-input"
                            value={activeLocationSpaceId}
                            onChange={(event) => setActiveLocationSpaceId(event.target.value)}
                            data-testid="receipt-location-create-parent-space"
                          >
                            <option value="">Kies een locatie</option>
                            {spaceLocationOptions(locationOptions).map((option) => (
                              <option key={option.id} value={String(option.id)}>{option.label}</option>
                            ))}
                          </SelectField>
                        </label>
                      ) : null}
                      <input
                        className="rz-input"
                        type="text"
                        autoFocus
                        value={newLocationName}
                        onChange={(event) => setNewLocationName(event.target.value)}
                        placeholder={locationCreateMode === 'space' ? 'Naam nieuwe locatie' : 'Naam nieuwe sublocatie'}
                        data-testid="receipt-location-create-name"
                      />
                      <div className="rz-modal-actions">
                        <Button variant="secondary" type="button" disabled={isCreatingLocation} onClick={cancelInlineLocationCreate}>
                          Annuleren
                        </Button>
                        <Button type="button" disabled={isCreatingLocation} onClick={saveInlineLocationCreate} data-testid="receipt-location-create-save">
                          {isCreatingLocation ? 'Opslaan…' : 'Opslaan'}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                  <div
                    className="rz-modal-actions rz-unpack-location-picker-footer"
                    style={{ display: 'grid', gridTemplateColumns: locationPickerMode === 'single' && locationPickerSaveMode === 'handling' ? 'repeat(3, minmax(0, 1fr))' : 'repeat(2, minmax(0, 1fr))', gap: '10px' }}
                  >
                    {locationPickerMode === 'single' && locationPickerSaveMode === 'handling' ? (
                      <Button
                        variant="secondary"
                        type="button"
                        disabled={pickerLineBusy}
                        onClick={async () => {
                          const pickerEntry = lineUiStates.find((entry) => String(entry.line.id) === String(locationPickerLineId))
                          if (!pickerEntry) return
                          await handleLocationChoice(pickerEntry, '__standard__')
                          closeLocationPicker()
                        }}
                        data-testid="receipt-location-use-standard"
                      >
                        Standaard locatie
                      </Button>
                    ) : null}
                    <Button
                      variant="secondary"
                      type="button"
                      disabled={pickerLineBusy}
                      onClick={() => applyPickedLocation('')}
                    >
                      Verwijderen
                    </Button>
                    <Button variant="secondary" type="button" onClick={closeLocationPicker}>
                      Overnemen
                    </Button>
                  </div>
                </div>
              </div>
            )
          })() : null}

          {barcodeSaveConfirm ? (
            <div
              className="rz-modal-backdrop"
              role="presentation"
              data-testid="receipt-line-barcode-save-confirm"
            >
              <div
                className="rz-modal-card"
                role="dialog"
                aria-modal="true"
                aria-labelledby="barcode-save-confirm-title"
              >
                <h3
                  id="barcode-save-confirm-title"
                  className="rz-modal-title"
                >
                  Barcode opslaan
                </h3>
                <p className="rz-modal-text">
                  Dit is een geldige barcode.
                </p>
                <div className="rz-modal-actions">
                  <Button
                    variant="secondary"
                    type="button"
                    disabled={Boolean(busyLineId)}
                    onClick={() => setBarcodeSaveConfirm(null)}
                    data-testid="receipt-line-barcode-save-cancel"
                  >
                    Annuleren
                  </Button>
                  <Button
                    variant="primary"
                    type="button"
                    disabled={Boolean(busyLineId)}
                    onClick={saveConfirmedReceiptLineBarcode}
                    data-testid="receipt-line-barcode-save-confirm-button"
                  >
                    {busyLineId ? 'Opslaan…' : 'Opslaan'}
                  </Button>
                </div>
              </div>
            </div>
          ) : null}

          {processConfirm ? (
            <div className="rz-modal-backdrop" role="presentation">
              <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="process-selected-title">
                <h3 id="process-selected-title" className="rz-modal-title">Niet alle geselecteerde regels zijn compleet</h3>
                <p className="rz-modal-text">{processConfirm.readyCount} geselecteerde regel(s) zijn klaar voor verwerking en {processConfirm.incompleteCount} regel(s) missen nog bonartikel, geldig aantal of locatie.</p>
                <div className="rz-modal-actions">
                  <Button variant="secondary" type="button" onClick={() => setProcessConfirm(null)} disabled={isProcessingBatch}>Annuleren</Button>
                  <Button variant="primary" type="button" onClick={() => handleProcessSelected('ready_only')} disabled={isProcessingBatch || processConfirm.readyCount === 0}>Verwerk alleen complete regels</Button>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </>
    ),
    Diagnose: (
      <div style={{ display: 'grid', gap: '12px' }}>
        <div><strong>Vereenvoudigingsniveau:</strong> {simplificationLevelLabel}</div>
        <div><strong>Huishoudinstelling:</strong> {detailValue(household?.default_consume_mode || household?.consume_mode || 'Uit')}</div>
        <div><strong>Batchstatus:</strong> {batch ? batchStatusLabel(batch.import_status) : '-'}</div>
        <div><strong>Laatst resultaat:</strong> {lastProcessResult ? `Verwerkt ${lastProcessResult.processed_count || 0} · Overgeslagen ${lastProcessResult.skipped_count || 0} · Mislukt ${lastProcessResult.failed_count || 0}` : 'Nog geen verwerking in deze sessie'}</div>
      </div>
    ),
  }

  const content = (
    <ScreenCard>
      <div data-testid="receipt-detail-title" style={{ display: 'none' }}>
        {batch ? buildBatchTitle(batch) : 'Kassabon'}
      </div>
      {isLoading ? (
        <div>Bongegevens laden…</div>
      ) : batch ? (
        isMobileViewport
          ? tabContent.Bonregels
          : (
            <Tabs tabs={['Bonregels', 'Diagnose']}>
              {(activeTab) => tabContent[activeTab]}
            </Tabs>
          )
      ) : (
        <div>Geen kassabon beschikbaar.</div>
      )}
    </ScreenCard>
  )

  if (embedded) return content

  if (isMobileViewport && !isReceiptLineDetail) {
    return (
      <div className="rz-mobile-inventory-screen rz-mobile-unpack-screen rz-mobile-unpack-detail-page" data-testid="mobile-unpack-detail-page">
        <MobileModuleHeader title="Kassabon" testId="mobile-unpack-detail-header" />
        <main className="rz-mobile-inventory-content rz-mobile-unpack-content">
          <div className="rz-mobile-unpack-detail-content">{content}</div>
        </main>
      </div>
    )
  }

  return (
    <AppShell title={batch ? buildBatchTitle(batch) : 'Kassabon'} showExit={false}>
      {content}
    </AppShell>
  )
}

export default function StoreBatchDetailPage() {
  return <StoreBatchDetailContent />
}
