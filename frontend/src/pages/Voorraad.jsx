import TableColumnFilter from '../ui/TableColumnFilter.jsx'
import { matchesTableFilter } from '../ui/dataTableFilter.js'
import React, { useEffect, useMemo, useRef, useState } from "react";
import useBarcodeScanner from "../lib/useBarcodeScanner.js";
import { useBlocker, useNavigate } from "react-router-dom";
import Header from "../ui/Header";
import Table from "../ui/Table";
import Pagination from "../ui/Pagination.jsx";
import { useArticleSelection } from "../ui/ArticleSelection.jsx";
import { downloadCsv } from "../lib/csvExport.js";
import Button from "../ui/Button";
import { useAppFeedback } from "../ui/AppFeedbackProvider.jsx";
import { nextSortState, sortItems, sortStringOptions } from "../ui/sorting";
import { buildTableWidth, ResizableHeaderCell, useResizableColumnWidths } from "../ui/resizableTable.jsx";
import { getAuthHeaders, readStoredAuthContext } from "../lib/authSession.js";
import { limitSearchCandidates } from "../ui/searchCandidatePolicy.js";
import CatalogArticleThumbnail from "../ui/CatalogArticleThumbnail.jsx";

function normalizeName(value) {
  return String(value || '').trim().toLowerCase()
}



function normalizeText(value) {
  return String(value || '').trim().toLowerCase()
}

function extractApiMessage(payload, fallbackMessage) {
  if (typeof payload === "string") {
    const normalized = payload.trim()
    return normalized || fallbackMessage
  }
  if (!payload || typeof payload !== "object") return fallbackMessage

  const directCandidates = [
    payload.message,
    payload.detail,
    payload.error,
    payload.reason,
    payload.lookup_message,
  ]
  for (const candidate of directCandidates) {
    if (typeof candidate === "string" && candidate.trim()) return candidate.trim()
    if (candidate && typeof candidate === "object") {
      const nested = extractApiMessage(candidate, '')
      if (nested) return nested
    }
  }

  if (Array.isArray(payload.errors)) {
    for (const item of payload.errors) {
      const nested = extractApiMessage(item, '')
      if (nested) return nested
    }
  }

  if (Array.isArray(payload.detail)) {
    for (const item of payload.detail) {
      const nested = extractApiMessage(item, '')
      if (nested) return nested
    }
  }

  if (typeof payload.code === "string" && payload.code.trim()) {
    const code = payload.code.trim().toLowerCase()
    if (code === 'not_found') return 'Geen product gevonden in externe databases. Barcode is bewaard; vul de ontbrekende velden handmatig aan.'
    if (code === 'failed' || code === 'error') return 'Barcode controleren mislukt. Probeer het opnieuw of vul de gegevens handmatig aan.'
  }

  if (typeof payload.lookup_status === "string" && payload.lookup_status.trim()) {
    const status = payload.lookup_status.trim().toLowerCase()
    if (status === 'not_found') return 'Geen product gevonden in externe databases. Barcode is bewaard; vul de ontbrekende velden handmatig aan.'
    if (status === 'failed' || status === 'error') return 'Barcode controleren mislukt. Probeer het opnieuw of vul de gegevens handmatig aan.'
  }

  return fallbackMessage
}

function buildPurchaseFormFromBarcodeLookup(previousForm, barcode, lookupResult, locationState) {
  const nextLocation = previousForm.location || (locationState.locations.length === 1 ? locationState.locations[0] : '')
  const availableSublocations = nextLocation ? (locationState.sublocationsByLocation.get(nextLocation) || []) : []
  const nextSublocation = previousForm.sublocation || (availableSublocations.length === 1 ? availableSublocations[0] : '')
  const matchedArticleName = String(lookupResult?.article?.name || '').trim()
  const matchedArticleNumber = String(lookupResult?.article?.article_number || '').trim()
  const hasKnownArticle = Boolean(lookupResult?.found && matchedArticleName)
  const hasExternalArticle = Boolean(lookupResult?.external_match && matchedArticleName)

  return {
    ...previousForm,
    route: 'barcode',
    barcode,
    articleName: hasKnownArticle || hasExternalArticle
      ? matchedArticleName
      : '',
    articleNumber: hasKnownArticle || hasExternalArticle
      ? matchedArticleNumber
      : '',
    quantity: previousForm.quantity || '1',
    purchaseDate: previousForm.purchaseDate || buildTodayInputValue(),
    location: nextLocation,
    sublocation: nextSublocation,
  }
}

function clearBarcodeLinkedFields(previousForm, nextBarcode) {
  const normalizedCurrentBarcode = String(previousForm?.barcode || '').trim()
  const normalizedNextBarcode = String(nextBarcode || '').trim()
  if (normalizedCurrentBarcode === normalizedNextBarcode) return previousForm
  return {
    ...previousForm,
    barcode: normalizedNextBarcode,
    route: normalizedNextBarcode ? 'barcode' : 'manual',
    articleName: '',
    articleNumber: '',
  }
}

async function scanBarcodeArticle(barcode) {
  const response = await fetch('/api/articles/barcode-scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ barcode }),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(extractApiMessage(data, 'Barcode kon niet worden gecontroleerd'))
  }
  return data
}

function validateIncidentalPurchaseForm(form, availableSublocations = []) {
  if (!String(form.location || '').trim()) {
    throw new Error('Locatie is verplicht')
  }
  if (availableSublocations.length > 0 && !String(form.sublocation || '').trim()) {
    throw new Error('Sublocatie is verplicht')
  }
}

async function createIncidentalPurchase(form, options = {}) {
  const { availableSublocations = [] } = options
  validateIncidentalPurchaseForm(form, availableSublocations)

  const quantity = Number(form.quantity || 0)
  if (!Number.isFinite(quantity) || quantity <= 0) {
    throw new Error('Aantal moet groter zijn dan 0 zijn')
  }
  const normalizedPrice = normalizePriceValue(form.price)
  if (Number.isNaN(normalizedPrice)) {
    throw new Error('Prijs moet een geldig bedrag zijn')
  }

  const payload = {
    quantity,
    space_name: form.location || null,
    sublocation_name: form.sublocation || null,
    purchase_date: toBackendPurchaseDate(form.purchaseDate),
    supplier: form.supplier || null,
    article_number: String(form.articleNumber || '').trim() || null,
    price: normalizedPrice,
    currency: normalizedPrice == null ? null : 'EUR',
    note: form.note || null,
  }

  if (String(form.barcode || '').trim()) {
    payload.barcode = String(form.barcode || '').trim()
    payload.article_name = String(form.articleName || '').trim() || null
    if (!payload.barcode) throw new Error('Barcode is verplicht')
    const response = await fetch('/api/purchases/barcode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
      body: JSON.stringify(payload),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(extractApiMessage(data, 'Incidentele aankoop via barcode mislukt'))
    return data
  }

  payload.article_name = String(form.articleName || '').trim()
  if (!payload.article_name) throw new Error('Artikelnaam ontbreekt om op te slaan.')
  const response = await fetch('/api/purchases/manual', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify(payload),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(extractApiMessage(data, 'Incidentele aankoop opslaan mislukt'))
  return data
}


function buildArticleDetailId(articleName, fallbackId = '', householdArticleId = '') {
  const stableHouseholdArticleId = String(householdArticleId || '').trim()
  if (stableHouseholdArticleId) return stableHouseholdArticleId
  const stableId = String(fallbackId || '').trim()
  if (stableId) return stableId
  const normalizedName = String(articleName || '').trim()
  return normalizedName ? `article::${normalizedName}` : ''
}

function buildLocalZeroVisibilityKey(row) {
  return String(row?.detailId || row?.id || row?.artikel || '')
}

function mergeVisibleZeroRows(rows = [], localZeroRows = []) {
  const existingKeys = new Set(rows.map((row) => buildLocalZeroVisibilityKey(row)))
  const appended = [...rows]
  localZeroRows.forEach((row) => {
    const key = buildLocalZeroVisibilityKey(row)
    if (!key || existingKeys.has(key)) return
    appended.push({ ...row, aantal: 0, _localZeroVisible: true })
    existingKeys.add(key)
  })
  return appended
}

function buildLocationOptionState(options = []) {
  const locations = []
  const seenLocations = new Set()
  const sublocationsByLocation = new Map()

  options.forEach((option) => {
    const label = String(option?.label || '').trim()
    if (!label) return
    const parts = label.split(' / ')
    const locationName = String(parts[0] || '').trim()
    const sublocationName = String(parts.slice(1).join(' / ') || '').trim()
    if (!locationName) return

    if (!seenLocations.has(locationName)) {
      seenLocations.add(locationName)
      locations.push(locationName)
    }

    if (!sublocationsByLocation.has(locationName)) {
      sublocationsByLocation.set(locationName, [])
    }

    if (sublocationName) {
      const current = sublocationsByLocation.get(locationName)
      if (!current.includes(sublocationName)) current.push(sublocationName)
    }
  })

  locations.sort((a, b) => a.localeCompare(b, 'nl'))
  sublocationsByLocation.forEach((items, key) => {
    items.sort((a, b) => a.localeCompare(b, 'nl'))
    sublocationsByLocation.set(key, items)
  })

  return { locations, sublocationsByLocation }
}

function buildLocationOptionStateFromRows(rows = []) {
  return buildLocationOptionState(
    rows.flatMap((row) => {
      const locationName = String(row?.locatie || '').trim()
      const sublocationName = String(row?.sublocatie || '').trim()
      if (!locationName) return []
      if (normalizeText(locationName).startsWith('meerdere ')) return []
      if (sublocationName && normalizeText(sublocationName).startsWith('meerdere ')) {
        return [{ label: locationName }]
      }
      return [{ label: sublocationName ? `${locationName} / ${sublocationName}` : locationName }]
    })
  )
}

function mergeLocationOptionStates(primaryState, fallbackState) {
  const mergedLabels = []
  const seen = new Set()
  ;[primaryState, fallbackState].forEach((state) => {
    const locations = Array.isArray(state?.locations) ? state.locations : []
    const sublocationsByLocation = state?.sublocationsByLocation instanceof Map ? state.sublocationsByLocation : new Map()
    locations.forEach((locationName) => {
      const normalizedLocation = String(locationName || '').trim()
      if (!normalizedLocation) return
      const sublocations = sublocationsByLocation.get(normalizedLocation) || []
      if (!sublocations.length) {
        if (!seen.has(normalizedLocation)) {
          seen.add(normalizedLocation)
          mergedLabels.push({ label: normalizedLocation })
        }
        return
      }
      sublocations.forEach((sublocationName) => {
        const label = `${normalizedLocation} / ${String(sublocationName || '').trim()}`.trim()
        if (!label || seen.has(label)) return
        seen.add(label)
        mergedLabels.push({ label })
      })
    })
  })
  return buildLocationOptionState(mergedLabels)
}

async function fetchLocationOptions() {
  const [spacesResponse, sublocationsResponse] = await Promise.all([
    fetch('/api/spaces?_ts=' + Date.now(), { cache: 'no-store', headers: getAuthHeaders() }),
    fetch('/api/sublocations?_ts=' + Date.now(), { cache: 'no-store', headers: getAuthHeaders() }),
  ])
  if (!spacesResponse.ok || !sublocationsResponse.ok) {
    throw new Error('Locatie-opties konden niet worden geladen')
  }
  const spacesData = await spacesResponse.json().catch(() => ({}))
  const sublocationsData = await sublocationsResponse.json().catch(() => ({}))
  const activeSpaces = Array.isArray(spacesData?.items) ? spacesData.items.filter((item) => Boolean(item?.active)) : []
  const activeSublocations = Array.isArray(sublocationsData?.items) ? sublocationsData.items.filter((item) => Boolean(item?.active)) : []
  const sublocationsBySpaceId = new Map()
  activeSublocations.forEach((item) => {
    const key = String(item?.space_id || '')
    if (!key) return
    const current = sublocationsBySpaceId.get(key) || []
    current.push(item)
    sublocationsBySpaceId.set(key, current)
  })
  const rows = []
  activeSpaces.forEach((space) => {
    const spaceName = String(space?.naam || '').trim()
    if (!spaceName) return
    const linked = sublocationsBySpaceId.get(String(space.id)) || []
    if (!linked.length) {
      rows.push({ label: spaceName })
      return
    }
    linked.forEach((sublocation) => {
      const sublocationName = String(sublocation?.naam || '').trim()
      rows.push({ label: sublocationName ? `${spaceName} / ${sublocationName}` : spaceName })
    })
  })
  return buildLocationOptionState(rows)
}

function buildTodayInputValue() {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

function toBackendPurchaseDate(inputValue) {
  const normalized = String(inputValue || '').trim()
  if (!normalized) return null
  const match = normalized.match(/^(\d{4})-(\d{2})-(\d{2})$/)
  if (!match) return normalized
  return `${match[3]}-${match[2]}-${match[1]}`
}

function createInitialPurchaseForm() {
  return {
    route: 'manual',
    barcode: '',
    articleName: '',
    articleNumber: '',
    quantity: '1',
    location: '',
    sublocation: '',
    purchaseDate: buildTodayInputValue(),
    supplier: '',
    price: '',
    note: '',
  }
}

function normalizePriceValue(value) {
  const normalized = String(value || '').trim().replace(',', '.')
  if (!normalized) return null
  const parsed = Number(normalized)
  return Number.isFinite(parsed) ? parsed : Number.NaN
}

function InlineAutocompleteSelect({
  value,
  options,
  placeholder,
  autoFocus = false,
  emptyMessage = 'Geen resultaten',
  onCommit,
  onCancel,
  onInputChange,
}) {
  const [query, setQuery] = useState(value || '')
  const [highlightedIndex, setHighlightedIndex] = useState(0)
  const rootRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    setQuery(value || '')
  }, [value])

  const filteredOptions = useMemo(() => {
    const needle = normalizeText(query)
    if (!needle) return sortStringOptions(options)
    return sortStringOptions(options.filter((option) => normalizeText(option).includes(needle)))
  }, [options, query])

  const visibleOptions = useMemo(() => limitSearchCandidates(filteredOptions), [filteredOptions])

  useEffect(() => {
    setHighlightedIndex(0)
  }, [query])

  useEffect(() => {
    if (!autoFocus) return
    window.setTimeout(() => {
      inputRef.current?.focus()
      inputRef.current?.select?.()
    }, 0)
  }, [autoFocus])

  const commitSelection = (nextValue) => {
    if (!options.includes(nextValue)) return
    onCommit(nextValue)
  }

  const handleBlur = (event) => {
    const nextTarget = event.relatedTarget
    if (nextTarget && rootRef.current?.contains(nextTarget)) return
    if (query === value) {
      onCancel()
      return
    }
    if (options.includes(query)) {
      onCommit(query)
      return
    }
    onCancel()
  }
  return (
    <div className="rz-inline-autocomplete" ref={rootRef}>
      <input
        ref={inputRef}
        className="rz-input rz-inline-input"
        type="text"
        value={query}
        placeholder={placeholder}
        onChange={(e) => {
          const nextValue = e.target.value
          setQuery(nextValue)
          onInputChange?.(nextValue)
        }}
        onBlur={handleBlur}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setHighlightedIndex((prev) => Math.min(prev + 1, Math.max(visibleOptions.length - 1, 0)))
            return
          }
          if (e.key === 'ArrowUp') {
            e.preventDefault()
            setHighlightedIndex((prev) => Math.max(prev - 1, 0))
            return
          }
          if (e.key === 'Enter') {
            e.preventDefault()
            const selected = visibleOptions[highlightedIndex]
            if (selected) commitSelection(selected)
            return
          }
          if (e.key === 'Escape') {
            e.preventDefault()
            onCancel()
          }
        }}
      />
      <div className="rz-inline-autocomplete-menu" role="listbox" aria-label={placeholder}>
        {visibleOptions.length ? visibleOptions.map((option, index) => (
          <button
            key={option}
            type="button"
            className={`rz-inline-autocomplete-option${index === highlightedIndex ? ' is-active' : ''}`}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => commitSelection(option)}
          >
            {option}
          </button>
        )) : (
          <div className="rz-inline-autocomplete-empty">{emptyMessage}</div>
        )}
      </div>
    </div>
  )
}

function normalizeNumber(value, fallbackValue) {
  if (value === "") return "";
  const parsed = Number(String(value).replace(",", "."));
  return Number.isFinite(parsed) ? parsed : fallbackValue;
}

function mergeInventoryRows(liveRows = []) {
  const grouped = new Map()

  liveRows.forEach((row, index) => {
    const aantal = Number(row?.aantal) || 0
    if (aantal <= 0) return

    const artikel = row?.artikel || ''
    const householdArticleId = String(row?.household_article_id || '').trim()
    const inventoryId = String(row?.id || '').trim()
    const key = householdArticleId ? `household:${householdArticleId}` : `inventory:${inventoryId || index}`
    const existing = grouped.get(key)
    const locatie = row?.locatie || ''
    const sublocatie = row?.sublocatie || ''

    if (!existing) {
      grouped.set(key, {
        id: `agg-${key}`,
        inventoryId: row.id || '',
        detailId: buildArticleDetailId(artikel, row.id, row.household_article_id) || `agg-${key}`,
        artikel,
        huishoudnaam: householdArticleId ? (row?.household_article_name || '') : `${artikel || "Onbekend artikel"} (artikelkoppeling ontbreekt)`,
        productnaam: row?.product_name || artikel,
        householdArticleName: row?.household_article_name || '',
        productName: row?.product_name || artikel,
        imageUrl: String(row?.image_url || '').trim(),
        householdArticleId: row?.household_article_id || '',
        articleGroupName: row?.article_group_name || '',
        gpcBrickName: String(row?.gpc_brick_name || '').trim(),
        gpcClassName: String(row?.gpc_class_name || '').trim(),
        gpcFamilyName: String(row?.gpc_family_name || '').trim(),
        aantal,
        locatie,
        sublocatie,
        checked: false,
        _rawCount: 1,
        _firstSeenIndex: index,
        _locationValues: new Set([locatie].filter(Boolean)),
        _sublocationValues: new Set([`${locatie}__${sublocatie}`].filter(() => Boolean(sublocatie || locatie))),
      })
      return
    }

    existing.aantal += aantal
    existing._rawCount += 1
    if (locatie) existing._locationValues.add(locatie)
    if (sublocatie || locatie) existing._sublocationValues.add(`${locatie}__${sublocatie}`)
    if (!existing.inventoryId && row.id) existing.inventoryId = row.id
    if (!existing.detailId) existing.detailId = buildArticleDetailId(existing.artikel, row.id || existing.inventoryId || existing.id, row.household_article_id) || existing.id
    if (!existing.imageUrl && row?.image_url) existing.imageUrl = String(row.image_url).trim()
  })

  const merged = [...grouped.values()].map((row) => {
    const locations = [...row._locationValues]
    const sublocations = [...row._sublocationValues]
    const isAggregated = row._rawCount > 1
    const hasMultipleLocations = locations.length > 1
    const hasMultipleSublocations = sublocations.length > 1
    return {
      id: row.id,
      inventoryId: row.inventoryId || '',
      detailId: row.detailId || buildArticleDetailId(row.artikel, row.inventoryId || row.id, row.household_article_id) || row.id,
      artikel: row.artikel,
      huishoudnaam: row.huishoudnaam || '',
      productnaam: row.productnaam || row.artikel,
      householdArticleName: row.householdArticleName || '',
      productName: row.productName || row.artikel,
      imageUrl: row.imageUrl || '',
      householdArticleId: row.householdArticleId || '',
      artikelgroep: row.articleGroupName || 'Niet ingedeeld',
      articleGroupName: row.articleGroupName || 'Niet ingedeeld',
      gpcBrickName: row.gpcBrickName || '',
      gpcClassName: row.gpcClassName || '',
      gpcFamilyName: row.gpcFamilyName || '',
      brick: row.gpcBrickName || '',
      productfamilie: row.gpcFamilyName || '',
      aantal: row.aantal,
      locatie: hasMultipleLocations ? 'Meerdere locaties' : (locations[0] || ''),
      sublocatie: hasMultipleSublocations ? 'Meerdere sublocaties' : ((sublocations[0] || '').split('__')[1] || ''),
      checked: false,
      isAggregated,
      canOpenDetails: Boolean(row.householdArticleId),
      canInlineEditArtikel: Boolean(row.householdArticleId) && !isAggregated,
      canInlineEditAantal: Boolean(row.householdArticleId) && !isAggregated,
      canInlineEditLocatie: Boolean(row.householdArticleId) && !isAggregated && !hasMultipleLocations,
      canInlineEditSublocatie: Boolean(row.householdArticleId) && !isAggregated && !hasMultipleSublocations,
      _firstSeenIndex: row._firstSeenIndex,
    }
  })

  return merged.sort((a, b) => (a._firstSeenIndex ?? 0) - (b._firstSeenIndex ?? 0))
}
async function fetchInventoryRows() {
  const response = await fetch(`/api/dev/inventory-preview?_ts=${Date.now()}`, { cache: 'no-store', headers: getAuthHeaders() })
  if (!response.ok) throw new Error("Voorraad kon niet worden geladen")
  const data = await response.json()
  if (!Array.isArray(data?.rows)) return []
  return mergeInventoryRows(data.rows)
}

async function fetchDesktopInventoryPage(page = 1) {
  // Fetch at most ten complete identity groups, not the complete inventory.
  const params = new URLSearchParams({ page: String(page), page_size: '10' })
  const response = await fetch('/api/voorraad/desktop-page?' + params.toString(), {
    cache: 'no-store', headers: getAuthHeaders(),
  })
  if (!response.ok) throw new Error('Eerste Voorraadpagina kon niet worden geladen')
  const data = await response.json()
  if (!Array.isArray(data?.rows) || !Number.isFinite(Number(data?.total))) {
    throw new Error('Voorraad heeft een ongeldig paginaantwoord ontvangen')
  }
  return {
    initialRows: mergeInventoryRows(data.rows),
    sourceRows: data.rows,
    total: Number(data.total),
  }
}

async function fetchDesktopPageClassifications(rawRows = []) {
  const ids = [...new Set(
    rawRows.map((item) => String(item?.household_article_id || '').trim()).filter(Boolean)
  )]
  if (!ids.length) return {}
  const response = await fetch('/api/voorraad/desktop-page-classifications', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ household_article_ids: ids }),
  })
  if (!response.ok) throw new Error('Classificaties konden niet worden opgehaald')
  const data = await response.json()
  return data?.by_article && typeof data.by_article === 'object' ? data.by_article : {}
}

async function fetchArticleGroupAssignments() {
  const response = await fetch(`/api/article-groups/household-articles?_ts=${Date.now()}`, {
    cache: 'no-store',
    headers: getAuthHeaders(),
  })
  if (!response.ok) return { byId: new Map(), byName: new Map() }

  const data = await response.json().catch(() => ({}))
  const items = Array.isArray(data?.items) ? data.items : []
  const byId = new Map()
  const byName = new Map()

  items.forEach((item) => {
    const assignment = {
      articleGroupId: item?.article_group_id || null,
      articleGroupName: item?.article_group_name || 'Niet ingedeeld',
    }

    const id = String(item?.id || item?.household_article_id || '').trim()
    if (id) byId.set(id, assignment)

    const name = normalizeName(item?.article_name || item?.name || '')
    if (name) byName.set(name, assignment)
  })

  return { byId, byName }
}

async function fetchArticleGroupOptions() {
  const householdId = String(readStoredAuthContext()?.active_household_id ?? '').trim()
  const query = new URLSearchParams({ _ts: String(Date.now()) })
  if (householdId) query.set('household_id', householdId)

  const response = await fetch(`/api/article-groups?${query.toString()}`, {
    cache: 'no-store',
    headers: getAuthHeaders(),
  })
  if (!response.ok) throw new Error('Artikelgroepen konden niet worden geladen')

  const data = await response.json().catch(() => ({}))
  return (Array.isArray(data?.items) ? data.items : [])
    .filter((item) => String(item?.status || 'active').toLowerCase() !== 'inactive')
    .map((item) => ({
      id: String(item?.id || '').trim(),
      name: String(item?.name || '').trim(),
    }))
    .filter((item) => item.id && item.name)
    .sort((a, b) => a.name.localeCompare(b.name, 'nl'))
}

async function saveArticleGroupAssignment(row, articleGroupId) {
  const householdArticleId = String(row?.householdArticleId || '').trim()
  if (!householdArticleId) throw new Error('Voorraadregel mist een gekoppeld huishoudartikel')
  const householdId = String(readStoredAuthContext()?.active_household_id ?? '').trim() || null
  const response = await fetch(`/api/household-articles/${encodeURIComponent(householdArticleId)}/article-group`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({
      article_group_id: articleGroupId || null,
      household_id: householdId,
    }),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(extractApiMessage(data, 'Artikelgroep kon niet worden opgeslagen'))
  return data
}

async function createArticleGroup(name) {
  const householdId = String(readStoredAuthContext()?.active_household_id ?? '').trim() || null
  const response = await fetch('/api/article-groups', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ household_id: householdId, name }),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(extractApiMessage(data, 'Artikelgroep kon niet worden toegevoegd'))
  return data
}

function applyArticleGroupsToRows(rows = [], assignments = { byId: new Map(), byName: new Map() }) {
  const byId = assignments?.byId instanceof Map ? assignments.byId : new Map()

  return rows.map((row) => {
    const id = String(row?.householdArticleId || '').trim()
    const assignment = byId.get(id) || null
    const articleGroupName = assignment?.articleGroupName || row?.articleGroupName || 'Niet ingedeeld'

    return {
      ...row,
      artikelgroep: articleGroupName,
      articleGroupId: assignment?.articleGroupId || null,
      articleGroupName,
    }
  })
}
async function saveInventoryRow(row) {
  const inventoryId = String(row?.inventoryId || row?.detailId || '').trim()
  if (!inventoryId) throw new Error('Voorraadregel kan niet worden opgeslagen zonder inventory-id')

  const response = await fetch(`/api/dev/inventory/${encodeURIComponent(inventoryId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({
      naam: row.artikel,
      aantal: Number(row.aantal) || 0,
      space_name: row.locatie || null,
      sublocation_name: row.sublocatie || null,
    }),
  })

  if (!response.ok) {
    let detail = 'Opslaan mislukt'
    try {
      const errorData = await response.json()
      detail = errorData?.detail || detail
    } catch {
      // ignore
    }
    throw new Error(detail)
  }

  return response.json()
}

const initialData = [];
const INVENTORY_VISIBLE_ROW_COUNT = 10;

const editableColumns = [
  { key: "huishoudnaam", label: "Voorraadartikel", type: "text", width: "28%" },
  { key: "brick", label: "Brick", type: "text", width: "20%" },
  { key: "productfamilie", label: "Productfamilie", type: "text", width: "22%" },
  { key: "aantal", label: "Aantal", type: "number", width: "11%" },
  { key: "locatie", label: "Locatie", type: "text", width: "19.5%" },
  { key: "sublocatie", label: "Sublocatie", type: "text", width: "19.5%" }
];

function isColumnEditable(row, key) {
  if (key === 'huishoudnaam') return Boolean(row?.canInlineEditArtikel)
  if (key === 'aantal') return Boolean(row?.canInlineEditAantal)
  if (key === 'locatie') return Boolean(row?.canInlineEditLocatie)
  if (key === 'sublocatie') return Boolean(row?.canInlineEditSublocatie)
  return false
}

function getColumnLockMessage(row, key) {
  if (row?.isAggregated) return 'Deze rij bundelt meerdere voorraadregels en is daarom niet inline bewerkbaar.'
  if (key === 'productnaam') return 'Productnaam is afgeleid van de productcatalogus en niet inline bewerkbaar.'
  if ((key === 'locatie' && !row?.canInlineEditLocatie) || (key === 'sublocatie' && !row?.canInlineEditSublocatie)) {
    return 'Locatievelden met meerdere waarden zijn niet inline bewerkbaar.'
  }
  return 'Niet bewerkbaar'
}

export default function Voorraad() {
  const navigate = useNavigate();
  const { showFeedback } = useAppFeedback();
  const [rows, setRows] = useState(initialData);
  const selection = useArticleSelection();
  const [selectionBusy, setSelectionBusy] = useState(false);
  const [allStockSelected, setAllStockSelected] = useState(false);
  const [paginationPage, setPaginationPage] = useState(1);
  const [serverPaged, setServerPaged] = useState(true);
  const [serverTotal, setServerTotal] = useState(0);
  const [serverLoading, setServerLoading] = useState(true);
  const [serverLoadError, setServerLoadError] = useState('');
  const [firstPageSettled, setFirstPageSettled] = useState(false);
  const [completeFilterRows, setCompleteFilterRows] = useState(null);
  const completeFilterRequest = useRef(null);
  const [completeInventoryLoading, setCompleteInventoryLoading] = useState(false);
  const articleAssignmentsRef = useRef(null);
  const [localZeroRows, setLocalZeroRows] = useState([]);
  const rowsRef = useRef(initialData)
  const draftRowsRef = useRef(new Map())

  useEffect(() => {
    rowsRef.current = rows
  }, [rows])

  const reloadInventoryRows = async () => {
    const [loadedRows, articleGroupAssignments, loadedArticleGroups, loadedOptions] = await Promise.all([
      fetchInventoryRows(),
      fetchArticleGroupAssignments(),
      fetchArticleGroupOptions(),
      fetchLocationOptions().catch(() => buildLocationOptionState([])),
    ])
    const rowsWithArticleGroups = applyArticleGroupsToRows(loadedRows, articleGroupAssignments)
    const mergedLocationOptions = mergeLocationOptionStates(loadedOptions, buildLocationOptionStateFromRows(rowsWithArticleGroups))
    setLocalZeroRows([])
    setRows(rowsWithArticleGroups)
    setCompleteFilterRows(rowsWithArticleGroups)
    completeFilterRequest.current = null
    setServerPaged(false)
    setServerLoading(false)
    setCompleteInventoryLoading(false)
    setArticleGroupOptions(loadedArticleGroups)
    setLocationOptions(mergedLocationOptions)
    return rowsWithArticleGroups
  }
  const [filters, setFilters] = useState({
    huishoudnaam: "",
    brick: "",
    productfamilie: "",
    aantal: "",
    locatie: "",
    sublocatie: ""
  });
  const [tableSort, setTableSort] = useState({ key: "huishoudnaam", direction: "asc" });
  const inventoryTableColumns = useMemo(() => ([
    { key: "select", width: 55 },
    { key: "huishoudnaam", width: 325 },
    { key: "brick", width: 240 },
    { key: "productfamilie", width: 280 },
    { key: "aantal", width: 150 },
    { key: "locatie", width: 200 },
    { key: "sublocatie", width: 200 },
  ]), []);
  const inventoryColumnDefaults = useMemo(() => Object.fromEntries(inventoryTableColumns.map(({ key, width }) => [key, width])), [inventoryTableColumns]);
  const { widths: inventoryColumnWidths, startResize: startInventoryResize } = useResizableColumnWidths(inventoryColumnDefaults);
  const [editingCell, setEditingCell] = useState(null);
  const [saveState, setSaveState] = useState({});
  const [articleGroupOptions, setArticleGroupOptions] = useState([]);
  const [articleGroupCreateTarget, setArticleGroupCreateTarget] = useState(null);
  const [newArticleGroupName, setNewArticleGroupName] = useState('');
  const [articleGroupCreateState, setArticleGroupCreateState] = useState({ status: 'idle', message: '' });
  const [locationOptions, setLocationOptions] = useState({ locations: [], sublocationsByLocation: new Map() });
  const [showLeaveModal, setShowLeaveModal] = useState(false);
  const [showPurchaseModal, setShowPurchaseModal] = useState(false);
  const [purchaseForm, setPurchaseForm] = useState(createInitialPurchaseForm);
  const [purchaseFormSnapshot, setPurchaseFormSnapshot] = useState(() => JSON.stringify(createInitialPurchaseForm()));
  const [purchaseLookupState, setPurchaseLookupState] = useState({ status: 'idle', message: '' });
  const [purchaseSaveState, setPurchaseSaveState] = useState({ status: 'idle', message: '' });
  const purchaseFormRef = useRef(createInitialPurchaseForm());
  const purchaseLookupRequestRef = useRef('');
  const [pendingPurchaseClose, setPendingPurchaseClose] = useState(false);
  const {
    videoRef: purchaseBarcodeVideoRef,
    isOpen: purchaseCameraOpen,
    cameraState: purchaseCameraState,
    cameraMeta: purchaseCameraMeta,
    availableCameras: purchaseAvailableCameras,
    startScanner: startPurchaseBarcodeScanner,
    stopScanner: stopPurchaseBarcodeCamera,
    switchCamera: switchPurchaseBarcodeCamera,
  } = useBarcodeScanner({
    screenContext: 'Voorraad',
    onDetected: async (detectedBarcode, scannerContext = {}) => {
      const { logEvent } = scannerContext
      logEvent?.('BARCODE_NORMALIZED', { normalizedBarcode: String(detectedBarcode || '').trim() })
      const normalizedDetectedBarcode = String(detectedBarcode || '').trim()
      logEvent?.('BARCODE_FIELD_BEFORE_UPDATE', { value: String(purchaseFormRef.current?.barcode || '') })
      setPurchaseForm((current) => {
        const next = clearBarcodeLinkedFields(current, normalizedDetectedBarcode)
        logEvent?.('BARCODE_FIELD_UPDATED', { value: String(next.barcode || '') })
        return next
      })
      await processDetectedBarcode(normalizedDetectedBarcode, scannerContext)
      logEvent?.('BARCODE_FIELD_AFTER_UPDATE', { value: String(detectedBarcode || '') })
    },
  });

  const hasDirtyEditor = Boolean(editingCell && ['huishoudnaam', 'productnaam', 'aantal', 'locatie', 'sublocatie'].some((key) => String((editingCell?.originalRow || {})[key] ?? '') !== String((draftRowsRef.current.get(editingCell?.rowId) || rowsRef.current.find((entry) => entry.id === editingCell?.rowId) || {})[key] ?? '')));
  const hasPendingSave = Object.values(saveState).some((entry) => entry?.status === 'saving');
  const purchaseFormDirty = showPurchaseModal && JSON.stringify(purchaseForm) !== purchaseFormSnapshot;
  const hasPendingPurchaseSave = purchaseSaveState.status === 'saving';
  const shouldWarnBeforeLeaving = hasDirtyEditor || hasPendingSave || purchaseFormDirty || hasPendingPurchaseSave;
  const blocker = useBlocker(shouldWarnBeforeLeaving);

  const observedSaveEntriesRef = useRef(new Map());
  useEffect(() => {
    for (const [rowId, entry] of Object.entries(saveState)) {
      if (entry?.status !== 'error' || !entry?.message) continue;
      if (observedSaveEntriesRef.current.get(rowId) === entry) continue;
      observedSaveEntriesRef.current.set(rowId, entry);
      showFeedback({ variant: 'error', message: entry.message });
    }
  }, [saveState, showFeedback]);

  useEffect(() => {
    if (articleGroupCreateState.status === 'error' && articleGroupCreateState.message) {
      showFeedback({ variant: 'error', message: articleGroupCreateState.message });
    }
  }, [articleGroupCreateState.status, articleGroupCreateState.message, showFeedback]);

  useEffect(() => {
    if (purchaseLookupState.message && ['error', 'warning', 'success'].includes(purchaseLookupState.status)) {
      showFeedback({ variant: purchaseLookupState.status, message: purchaseLookupState.message });
    }
  }, [purchaseLookupState.status, purchaseLookupState.message, showFeedback]);

  useEffect(() => {
    if (purchaseSaveState.message && ['error', 'success'].includes(purchaseSaveState.status)) {
      showFeedback({ variant: purchaseSaveState.status, message: purchaseSaveState.message });
    }
  }, [purchaseSaveState.status, purchaseSaveState.message, showFeedback]);

  useEffect(() => {
    if (purchaseCameraState.status === 'error' && purchaseCameraState.message) {
      showFeedback({ variant: 'error', message: purchaseCameraState.message });
    }
  }, [purchaseCameraState.status, purchaseCameraState.message, showFeedback]);




  useEffect(() => {
    purchaseFormRef.current = purchaseForm;
  }, [purchaseForm]);

  useEffect(() => {
    // Give the first inventory page exclusive priority over household-wide
    // group/location lookups. Initial cold requests can otherwise compete.
    if (!firstPageSettled) return undefined;
    let cancelled = false;
    // Editor choices do not block the first page, and household-wide
    // article-group assignments can enrich whichever page is visible.
    fetchArticleGroupAssignments()
      .then((assignments) => {
        if (cancelled) return;
        articleAssignmentsRef.current = assignments;
        setRows((current) => applyArticleGroupsToRows(current, assignments));
      })
      .catch(() => { /* Group options remain optional for the fast first paint. */ });
    fetchArticleGroupOptions()
      .then((options) => { if (!cancelled) setArticleGroupOptions(options); })
      .catch((error) => {
        if (!cancelled) showFeedback({
          variant: "warning",
          message: "Artikelgroepopties zijn nog niet beschikbaar.",
          technicalDetail: error?.message || String(error || ""),
          showTechnicalToggle: true,
          key: "inventory-article-group-options",
        });
      });
    fetchLocationOptions().catch(() => buildLocationOptionState([]))
      .then((options) => {
        if (!cancelled) {
          setLocationOptions((current) => mergeLocationOptionStates(options, current));
        }
      });
    return () => { cancelled = true; };
  }, [firstPageSettled, showFeedback]);

  useEffect(() => {
    if (!serverPaged) return undefined;
    let cancelled = false;
    setServerLoading(true);
    setServerLoadError('');
    setRows([]);
    fetchDesktopInventoryPage(paginationPage)
      .then(({ initialRows, sourceRows, total }) => {
        if (cancelled) return;
        setRows(applyArticleGroupsToRows(initialRows, articleAssignmentsRef.current));
        setServerTotal(total);
        setServerLoading(false);
        setFirstPageSettled(true);
        setLocationOptions((current) => mergeLocationOptionStates(
          current, buildLocationOptionStateFromRows(initialRows)
        ));
        // After the ten articles are already rendered, enrich only these
        // visible rows with the canonical (potentially expensive) GPC data.
        fetchDesktopPageClassifications(sourceRows)
          .then((gpc) => {
            if (cancelled) return;
            setRows((current) => current.map((row) => {
              const classification = gpc[String(row.householdArticleId || '').trim()] || {};
              return {
                ...row,
                brick: String(classification.gpc_brick_name || '').trim(),
                productfamilie: String(classification.gpc_family_name || '').trim(),
                gpcBrickName: String(classification.gpc_brick_name || '').trim(),
                gpcClassName: String(classification.gpc_class_name || '').trim(),
                gpcFamilyName: String(classification.gpc_family_name || '').trim(),
              };
            }));
          })
          .catch((error) => {
            if (!cancelled) showFeedback({
              variant: 'warning',
              message: 'Classificaties van de zichtbare voorraadartikelen konden niet worden geladen.',
              technicalDetail: error?.message || String(error || ''),
              showTechnicalToggle: true,
              key: 'inventory-visible-classifications',
            });
          });
      })
      .catch((error) => {
        if (cancelled) return;
        setServerLoading(false);
        setFirstPageSettled(true);
        setServerLoadError('De Voorraadpagina kon niet worden geladen.');
        showFeedback({
          variant: 'error',
          message: 'De Voorraadpagina kon niet worden geladen.',
          technicalDetail: error?.message || String(error || ''),
          showTechnicalToggle: true,
          key: 'inventory-fast-page-error',
        });
      });
    return () => { cancelled = true; };
  }, [serverPaged, paginationPage, showFeedback]);

  useEffect(() => {
    if (blocker.state === 'blocked') {
      setShowLeaveModal(true);
    }
  }, [blocker.state]);

  const handleStayOnVoorraad = () => {
    setShowLeaveModal(false);
    if (blocker.state === 'blocked') blocker.reset();
  };

  const handleLeaveVoorraad = () => {
    setShowLeaveModal(false);
    if (blocker.state === 'blocked') blocker.proceed();
  };

  useEffect(() => {
    const handleBeforeUnload = (event) => {
      if (!shouldWarnBeforeLeaving) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [shouldWarnBeforeLeaving]);



  const handleFilterChange = (key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
  };

  // Load the canonical full projection in the background only after the
  // first ten rows are visible. Reuse that same request for global filtering.
  // Never infer column cardinality from the first page.
  const readCompleteFilterRows = () => {
    if (!completeFilterRequest.current) {
      completeFilterRequest.current = fetchInventoryRows()
        .finally(() => { completeFilterRequest.current = null })
    }
    return completeFilterRequest.current
  }
  useEffect(() => {
    if (!firstPageSettled || !serverPaged) return undefined;
    let cancelled = false;
    readCompleteFilterRows().then((items) => {
      if (!cancelled) setCompleteFilterRows(items)
    }).catch(() => { /* Keep the existing text filter until full values are available. */ })
    return () => { cancelled = true }
  }, [firstPageSettled, serverPaged]);

  // Full-list mode is activated only when a global filter or non-default
  // sorting needs all items. Normal name-A-Z browsing stays server-paged.
  const needsFullInventory = Object.values(filters).some(
    (value) => String(value ?? '').trim() !== ''
  ) || tableSort.key !== 'huishoudnaam' || tableSort.direction !== 'asc';

  useEffect(() => {
    if (!serverPaged || !needsFullInventory) return undefined;
    let cancelled = false;
    setCompleteInventoryLoading(true);
    readCompleteFilterRows()
      .then((loadedRows) => {
        if (cancelled) return;
        setRows(applyArticleGroupsToRows(loadedRows, articleAssignmentsRef.current));
        setCompleteFilterRows(loadedRows);
        setLocationOptions((current) => mergeLocationOptionStates(
          current, buildLocationOptionStateFromRows(loadedRows)
        ));
        setLocalZeroRows([]);
        setServerPaged(false);
        setCompleteInventoryLoading(false);
        setServerLoadError('');
      })
      .catch((error) => {
        if (cancelled) return;
        setCompleteInventoryLoading(false);
        setServerLoadError('Volledige Voorraad kon niet worden geladen voor dit filter.');
        showFeedback({
          variant: 'error',
          message: 'Volledige Voorraad kon niet worden geladen voor dit filter.',
          technicalDetail: error?.message || String(error || ''),
          showTechnicalToggle: true,
          key: 'inventory-full-list-error',
        });
      });
    return () => { cancelled = true; };
  }, [serverPaged, needsFullInventory, showFeedback]);

  const sourceRows = useMemo(() => serverPaged ? rows : mergeVisibleZeroRows(rows, localZeroRows), [serverPaged, rows, localZeroRows]);
  const filteredRows = useMemo(() => {
    const filtered = sourceRows.filter((row) =>
      editableColumns.every((column) => {
        return matchesTableFilter(row[column.key], filters[column.key]);
      })
    );
    return sortItems(filtered, tableSort, {
      huishoudnaam: (row) => row.huishoudnaam || row.artikel || '',
      productnaam: (row) => row.productnaam || '',
      brick: (row) => row.brick || '',
      productfamilie: (row) => row.productfamilie || '',
      aantal: (row) => Number(row.aantal ?? 0),
      locatie: (row) => row.locatie || '',
      sublocatie: (row) => row.sublocatie || '',
    });
  }, [sourceRows, filters, tableSort]);

  const paginationPageCount = Math.max(1, Math.ceil((serverPaged ? serverTotal : filteredRows.length) / 10));
  const visibleInventoryRows = (serverLoading || completeInventoryLoading || serverLoadError || (serverPaged && needsFullInventory))
    ? []
    : (serverPaged
      ? filteredRows
      : filteredRows.slice((Math.min(paginationPage, paginationPageCount) - 1) * 10, Math.min(paginationPage, paginationPageCount) * 10));
  useEffect(() => { setPaginationPage(1); }, [filters, tableSort]);
  useEffect(() => { if (paginationPage > paginationPageCount) setPaginationPage(paginationPageCount); }, [paginationPage, paginationPageCount]);

  const inventoryFillerRowCount = Math.max(
    0,
    INVENTORY_VISIBLE_ROW_COUNT - (visibleInventoryRows.length || 1),
  );

  const setRowValue = (rowId, key, value) => {
    setRows((prev) => {
      const nextRows = prev.map((row) =>
        row.id === rowId
          ? { ...row, [key]: key === "aantal" ? normalizeNumber(value, row[key]) : value, ...(key === 'huishoudnaam' ? { artikel: value, householdArticleName: value, huishoudnaam: value } : {}) }
          : row
      )
      const latestRow = nextRows.find((entry) => entry.id === rowId)
      if (latestRow) draftRowsRef.current.set(rowId, { ...latestRow })
      return nextRows
    });
  };

  const toggleRowChecked = (rowId) => {
    setAllStockSelected(false);
    selection.toggleRows([{ id: rowId }], !selection.selectedIds.includes(rowId));
  };
  const allFilteredChecked = selection.allSelected(visibleInventoryRows);
  const toggleAllFiltered = () => {
    setAllStockSelected(false);
    selection.toggleRows(visibleInventoryRows, !allFilteredChecked);
  };
  async function toggleAllStock(checked) {
    if (!checked) { selection.clear(); setAllStockSelected(false); return; }
    setSelectionBusy(true);
    try {
      const allRows = await fetchInventoryRows();
      selection.toggleRows(allRows, true);
      setAllStockSelected(true);
    } catch (error) {
      showFeedback({ variant: 'error', message: error.message || 'Selectie kon niet worden geladen.' });
    } finally { setSelectionBusy(false); }
  }
  async function exportStockSelection() {
    setSelectionBusy(true);
    try {
      const allRows = await fetchInventoryRows();
      const selected = allRows.filter(row => selection.selectedIds.includes(row.id));
      if (!selected.length) return;
      downloadCsv({ filenamePrefix: 'inhuis-voorraad-selectie', rows: selected,
        columns: [{ label: 'Artikel', key: 'huishoudnaam' }, { label: 'Aantal', key: 'aantal' }, { label: 'Product', key: 'productnaam' }, { label: 'Artikelgroep', key: 'artikelgroep' }, { label: 'Locatie', key: 'locatie' }] });
    } catch (error) {
      showFeedback({ variant: 'error', message: error.message || 'Exporteren mislukt.' });
    } finally { setSelectionBusy(false); }
  }

  const startEdit = (row, key) => {
    if (!isColumnEditable(row, key)) return;
    setEditingCell({ rowId: row.id, key, originalRow: { ...row } });
  };

  const stopEdit = () => {
    setEditingCell(null);
  };

  const persistEdit = async (row) => {
    if (!editingCell || editingCell.rowId !== row.id) {
      stopEdit();
      return;
    }

    const latestRow = draftRowsRef.current.get(row.id) || rowsRef.current.find((entry) => entry.id === row.id) || row
    const originalRow = editingCell.originalRow || latestRow;
    const changed = ['huishoudnaam', 'productnaam', 'aantal', 'locatie', 'sublocatie'].some((key) => String(originalRow[key] ?? '') !== String(latestRow[key] ?? ''));

    stopEdit();

    if (!changed) {
      draftRowsRef.current.delete(row.id)
      return;
    }

    setSaveState((prev) => ({ ...prev, [row.id]: { status: 'saving', message: 'Opslaan...' } }));

    try {
      await saveInventoryRow(latestRow)
      if ((Number(latestRow.aantal) || 0) <= 0) {
        setRows((prev) => prev.map((entry) => entry.id === latestRow.id ? { ...entry, aantal: 0, _localZeroVisible: true } : entry))
        setLocalZeroRows((prev) => {
          const key = buildLocalZeroVisibilityKey(latestRow)
          const next = prev.filter((entry) => buildLocalZeroVisibilityKey(entry) !== key)
          next.push({ ...latestRow, aantal: 0, _localZeroVisible: true })
          return next
        })
      } else {
        setLocalZeroRows((prev) => prev.filter((entry) => buildLocalZeroVisibilityKey(entry) !== buildLocalZeroVisibilityKey(latestRow)))
      }
      const refreshedOptions = await fetchLocationOptions().catch(() => locationOptions)
      setLocationOptions(mergeLocationOptionStates(refreshedOptions, buildLocationOptionStateFromRows(rowsRef.current)))
      setSaveState((prev) => ({ ...prev, [row.id]: { status: 'saved', message: 'Opgeslagen' } }));
      draftRowsRef.current.delete(row.id)
      window.setTimeout(() => {
        setSaveState((prev) => {
          const next = { ...prev }
          if (next[row.id]?.status === 'saved') delete next[row.id]
          return next
        })
      }, 1600)
    } catch (error) {
      draftRowsRef.current.delete(row.id)
      setLocalZeroRows((prev) => prev.filter((entry) => buildLocalZeroVisibilityKey(entry) !== buildLocalZeroVisibilityKey(row)))
      setRows((prev) => prev.map((entry) => entry.id === row.id ? { ...entry, ...originalRow } : entry))
      setSaveState((prev) => ({ ...prev, [row.id]: { status: 'error', message: error.message || 'Opslaan mislukt' } }));
    }
  }


  const openRowDetails = (row) => {
    if (!row?.canOpenDetails) return
    const detailId = row?.detailId || row?.id
    const artikel = encodeURIComponent(row?.artikel || '')
    navigate(`/voorraad/${detailId}?artikel=${artikel}`)
  }

  const handleRowDoubleClick = (event, row) => {
    const interactiveAncestor = event.target.closest('button, input, select, textarea, a, label')
    if (interactiveAncestor) return
    openRowDetails(row)
  }

  const handleRowKeyDown = (event, row) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    const interactiveAncestor = event.target.closest('button, input, select, textarea, a, label')
    if (interactiveAncestor) return
    event.preventDefault()
    openRowDetails(row)
  }

  const getEditorOptions = (row, key, typedValue = '') => {
    if (key === 'locatie') return locationOptions.locations
    if (key === 'sublocatie') {
      const activeLocation = row?.locatie || typedValue || ''
      return locationOptions.sublocationsByLocation.get(activeLocation) || []
    }
    return []
  }

  const updatePurchaseForm = (key, value) => {
    setPurchaseForm((prev) => {
      const next = { ...prev, [key]: value }
      if (key === 'location') next.sublocation = ''
      if (key === 'barcode') next.route = String(value || '').trim() ? 'barcode' : 'manual'
      return next
    })
    if (key === 'barcode') {
      setPurchaseLookupState({ status: 'idle', message: '' })
    }
    if (key === 'articleName' || key === 'articleNumber' || key === 'quantity' || key === 'purchaseDate' || key === 'supplier' || key === 'price' || key === 'note' || key === 'location' || key === 'sublocation' || key === 'barcode') {
      setPurchaseSaveState((prev) => (prev.status === 'idle' ? prev : { status: 'idle', message: '' }))
    }
  }

  const openPurchaseModal = () => {
    const initial = createInitialPurchaseForm()
    setPurchaseForm(initial)
    setPurchaseFormSnapshot(JSON.stringify(initial))
    purchaseLookupRequestRef.current = ''
    setPurchaseLookupState({ status: 'idle', message: '' })
    setPurchaseSaveState({ status: 'idle', message: '' })
    setPendingPurchaseClose(false)
    setShowPurchaseModal(true)
  }

  const requestClosePurchaseModal = () => {
    if (purchaseSaveState.status === 'saving') return
    if (JSON.stringify(purchaseForm) !== purchaseFormSnapshot) {
      setPendingPurchaseClose(true)
      return
    }
    stopPurchaseBarcodeCamera()
    setShowPurchaseModal(false)
    setPendingPurchaseClose(false)
  }

  const confirmClosePurchaseModal = () => {
    stopPurchaseBarcodeCamera()
    setShowPurchaseModal(false)
    setPendingPurchaseClose(false)
    purchaseLookupRequestRef.current = ''
    setPurchaseLookupState({ status: 'idle', message: '' })
    setPurchaseSaveState({ status: 'idle', message: '' })
  }

  const cancelClosePurchaseModal = () => {
    setPendingPurchaseClose(false)
  }

  const applyBarcodeLookupResult = (barcode, lookupResult) => {
    const normalizedBarcode = String(barcode || '').trim()
    if (!normalizedBarcode || purchaseLookupRequestRef.current !== normalizedBarcode) return
    if (String(purchaseFormRef.current?.barcode || '').trim() !== normalizedBarcode) return
    setPurchaseForm((prev) => buildPurchaseFormFromBarcodeLookup(prev, normalizedBarcode, lookupResult, locationOptions))
    if (lookupResult?.found && lookupResult?.article?.name) {
      setPurchaseLookupState({ status: 'success', message: `Barcode gescand. Bekend artikel gevonden: ${lookupResult.article.name}` })
      return
    }
    if (lookupResult?.external_match && lookupResult?.article?.name) {
      const brand = String(lookupResult?.article?.brand || '').trim()
      setPurchaseLookupState({ status: 'success', message: brand ? `Barcode gescand. Productvoorstel gevonden: ${lookupResult.article.name} (${brand}).` : `Barcode gescand. Productvoorstel gevonden: ${lookupResult.article.name}.` })
      return
    }
    setPurchaseLookupState({ status: 'warning', message: 'Barcode niet gevonden. Vul artikelgegevens handmatig in.' })
  }


  const processDetectedBarcode = async (barcode, scannerContext = {}) => {
    const { logEvent } = scannerContext
    const normalizedBarcode = String(barcode || '').trim()
    purchaseLookupRequestRef.current = normalizedBarcode
    setPurchaseLookupState({ status: 'loading', message: `Barcode ${normalizedBarcode} controleren…` })
    setPurchaseSaveState({ status: 'idle', message: '' })
    const result = await scanBarcodeArticle(normalizedBarcode)
    applyBarcodeLookupResult(normalizedBarcode, result)
    logEvent?.('ENRICH_TRIGGERED', { barcode: String(barcode || '').trim(), found: Boolean(result?.found || result?.external_match) })
  }

  const handleOpenBarcodeCamera = async () => {
    setPurchaseLookupState({ status: 'idle', message: '' })
    setPurchaseSaveState({ status: 'idle', message: '' })
    await startPurchaseBarcodeScanner(purchaseCameraMeta.deviceId)
  }

  const handlePurchaseSubmit = async () => {
    setPurchaseSaveState({ status: 'saving', message: 'Incidentele aankoop opslaan…' })
    try {
      let formForSave = purchaseFormRef.current
      const normalizedBarcode = String(formForSave?.barcode || '').trim()
      if (normalizedBarcode) {
        purchaseLookupRequestRef.current = normalizedBarcode
        setPurchaseLookupState({ status: 'loading', message: 'Barcode wordt automatisch gecontroleerd…' })
        const lookupResult = await scanBarcodeArticle(normalizedBarcode)
        formForSave = buildPurchaseFormFromBarcodeLookup(formForSave, normalizedBarcode, lookupResult, locationOptions)
        setPurchaseForm(formForSave)
        applyBarcodeLookupResult(normalizedBarcode, lookupResult)
      }
      await createIncidentalPurchase(formForSave, { availableSublocations: purchaseSublocationOptions })
      await reloadInventoryRows()
      setPurchaseLookupState({ status: 'idle', message: '' })
      setPurchaseSaveState({ status: 'success', message: 'Incidentele aankoop toegevoegd aan Voorraad.' })
      setPurchaseFormSnapshot(JSON.stringify(purchaseForm))
      window.setTimeout(() => {
        const resetForm = createInitialPurchaseForm()
        setPurchaseForm(resetForm)
        setPurchaseFormSnapshot(JSON.stringify(resetForm))
        purchaseLookupRequestRef.current = ''
        setPurchaseLookupState({ status: 'idle', message: '' })
        setPurchaseSaveState((prev) => (prev.status === 'success' ? { status: 'idle', message: '' } : prev))
        setShowPurchaseModal(false)
      }, 1400)
    } catch (error) {
      setPurchaseSaveState({ status: 'error', message: error.message || 'Incidentele aankoop opslaan mislukt' })
    }
  }

  const purchaseSublocationOptions = purchaseForm.location
    ? (locationOptions.sublocationsByLocation.get(purchaseForm.location) || [])
    : []
  const locationOptionsEmpty = locationOptions.locations.length === 0

  const isHouseholdAdmin = String(readStoredAuthContext()?.display_role || '').trim().toLowerCase() === 'admin'

  const openCreateArticleGroup = (row) => {
    if (!isHouseholdAdmin) return
    setArticleGroupCreateTarget(row)
    setNewArticleGroupName('')
    setArticleGroupCreateState({ status: 'idle', message: '' })
  }

  const closeCreateArticleGroup = () => {
    if (articleGroupCreateState.status === 'saving') return
    setArticleGroupCreateTarget(null)
    setNewArticleGroupName('')
    setArticleGroupCreateState({ status: 'idle', message: '' })
  }

  const persistArticleGroup = async (row, nextGroupId) => {
    const previousGroupId = String(row?.articleGroupId || '')
    const previousGroupName = row?.artikelgroep || 'Niet ingedeeld'
    const selectedGroup = articleGroupOptions.find((item) => String(item.id) === String(nextGroupId))
    const nextGroupName = selectedGroup?.name || 'Niet ingedeeld'

    setRows((prev) => prev.map((entry) => entry.id === row.id ? {
      ...entry,
      artikelgroep: nextGroupName,
      articleGroupId: nextGroupId || null,
      articleGroupName: nextGroupName,
    } : entry))
    setLocalZeroRows((prev) => prev.map((entry) => entry.id === row.id ? {
      ...entry,
      artikelgroep: nextGroupName,
      articleGroupId: nextGroupId || null,
      articleGroupName: nextGroupName,
    } : entry))
    setSaveState((prev) => ({ ...prev, [row.id]: { status: 'saving', message: '' } }))

    try {
      await saveArticleGroupAssignment({
        ...row,
        articleGroupId: nextGroupId || null,
        articleGroupName: nextGroupName,
        artikelgroep: nextGroupName,
      }, nextGroupId)
      setSaveState((prev) => ({ ...prev, [row.id]: { status: 'saved', message: 'Opgeslagen' } }))
      window.setTimeout(() => {
        setSaveState((prev) => {
          const next = { ...prev }
          if (next[row.id]?.status === 'saved') delete next[row.id]
          return next
        })
      }, 1600)
    } catch (error) {
      setRows((prev) => prev.map((entry) => entry.id === row.id ? {
        ...entry,
        artikelgroep: previousGroupName,
        articleGroupId: previousGroupId || null,
        articleGroupName: previousGroupName,
      } : entry))
      console.error('Artikelgroep opslaan mislukt', error)
      setSaveState((prev) => {
        const next = { ...prev }
        delete next[row.id]
        return next
      })
    }
  }

  const handleCreateArticleGroup = async () => {
    const name = String(newArticleGroupName || '').trim()
    if (!name) {
      setArticleGroupCreateState({ status: 'error', message: 'Artikelgroepnaam is verplicht.' })
      return
    }
    if (!articleGroupCreateTarget || !isHouseholdAdmin) return

    setArticleGroupCreateState({ status: 'saving', message: 'Opslaan...' })
    try {
      const created = await createArticleGroup(name)
      const refreshedGroups = await fetchArticleGroupOptions()
      setArticleGroupOptions(refreshedGroups)
      const createdGroup = refreshedGroups.find((item) => String(item.id) === String(created?.id || created?.article_group_id || ''))
        || refreshedGroups.find((item) => normalizeName(item.name) === normalizeName(name))
      if (!createdGroup) throw new Error('Artikelgroep is toegevoegd, maar kon niet direct worden geselecteerd')
      await persistArticleGroup(articleGroupCreateTarget, createdGroup.id)
      setArticleGroupCreateTarget(null)
      setNewArticleGroupName('')
      setArticleGroupCreateState({ status: 'idle', message: '' })
    } catch (error) {
      setArticleGroupCreateState({ status: 'error', message: error.message || 'Artikelgroep toevoegen mislukt' })
    }
  }

  const renderCell = (row, column) => {
    const isEditing =
      editingCell &&
      editingCell.rowId === row.id &&
      editingCell.key === column.key;
    const editable = isColumnEditable(row, column.key)

    if (isEditing) {
      if (column.key === 'locatie' || column.key === 'sublocatie') {
        return (
          <InlineAutocompleteSelect
            value={row[column.key]}
            options={getEditorOptions(row, column.key)}
            placeholder={column.key === 'locatie' ? 'Kies locatie' : 'Kies sublocatie'}
            autoFocus
            emptyMessage="Geen resultaten"
            onInputChange={(nextValue) => {
              if (column.key === 'locatie') {
                setRows((prev) => {
                  const nextRows = prev.map((entry) => entry.id === row.id ? { ...entry, locatie: nextValue, sublocatie: '' } : entry)
                  const latestRow = nextRows.find((entry) => entry.id === row.id)
                  if (latestRow) draftRowsRef.current.set(row.id, { ...latestRow })
                  return nextRows
                })
                return
              }
              setRowValue(row.id, column.key, nextValue)
            }}
            onCommit={(nextValue) => {
              if (column.key === 'locatie') {
                const validSublocations = locationOptions.sublocationsByLocation.get(nextValue) || []
                setRows((prev) => {
                  const nextRows = prev.map((entry) => entry.id === row.id ? {
                    ...entry,
                    locatie: nextValue,
                    sublocatie: validSublocations.includes(entry.sublocatie) ? entry.sublocatie : ''
                  } : entry)
                  const latestRow = nextRows.find((entry) => entry.id === row.id)
                  if (latestRow) draftRowsRef.current.set(row.id, { ...latestRow })
                  return nextRows
                })
                window.setTimeout(() => persistEdit({ ...row, locatie: nextValue, sublocatie: (locationOptions.sublocationsByLocation.get(nextValue) || []).includes(row.sublocatie) ? row.sublocatie : '' }), 0)
                return
              }
              setRows((prev) => {
                const nextRows = prev.map((entry) => entry.id === row.id ? { ...entry, [column.key]: nextValue } : entry)
                const latestRow = nextRows.find((entry) => entry.id === row.id)
                if (latestRow) draftRowsRef.current.set(row.id, { ...latestRow })
                return nextRows
              })
              window.setTimeout(() => persistEdit({ ...row, [column.key]: nextValue }), 0)
            }}
            onCancel={() => {
              setRows((prev) => prev.map((entry) => entry.id === row.id ? { ...entry, ...editingCell.originalRow } : entry))
              draftRowsRef.current.delete(row.id)
              stopEdit()
            }}
          />
        )
      }

      return (
        <input
          className="rz-input rz-inline-input"
          type={column.type}
          value={row[column.key]}
          autoFocus
          onChange={(e) => setRowValue(row.id, column.key, e.target.value)}
          onBlur={() => persistEdit(row)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault()
              persistEdit(row)
            }
            if (e.key === "Escape") {
              setRows((prev) => prev.map((entry) => entry.id === row.id ? { ...entry, ...editingCell.originalRow } : entry))
              draftRowsRef.current.delete(row.id)
              stopEdit()
            }
          }}
        />
      );
    }

    if (column.key === "huishoudnaam") {
      const label = row?.isAggregated ? `${row.huishoudnaam || row.artikel || ''} (samengevoegd)` : (row.huishoudnaam || row.artikel || '')
      return (
        <div className="rz-inline-cell rz-inline-label rz-stock-article-cell" title={row?.canOpenDetails ? 'Dubbelklik op de rij voor details' : undefined}>
          <div className="rz-product-row-identity">
            <CatalogArticleThumbnail imageUrl={row?.imageUrl} productName={row?.productnaam || row?.productName || label} />
            <div className="rz-article-name-primary">{label || '—'}</div>
          </div>
        </div>
      );
    }

    if (column.key === "productnaam") {
      return (
        <div className="rz-inline-cell rz-inline-label rz-stock-article-cell" title={row?.productnaam || row?.productName || ''}>
          <div className="rz-article-name-secondary" style={{ fontSize: 14 }}>{row?.productnaam || row?.productName || '—'}</div>
        </div>
      )
    }

    if (column.key === "brick" || column.key === "productfamilie") {
      return <span>{row[column.key] || '—'}</span>
    }

    if (column.key === "artikelgroep") {
      const isSavingArticleGroup = saveState[row.id]?.status === 'saving'
      const isViewer = String(readStoredAuthContext()?.display_role || '').trim().toLowerCase() === 'viewer'
      return (
        <div style={{ display: 'grid', gap: 4 }}>
          <select
            className="rz-input rz-inline-input"
            value={String(row?.articleGroupId || '')}
            disabled={!row.householdArticleId || isSavingArticleGroup || isViewer}
            onChange={(event) => {
              const nextValue = event.target.value
              if (nextValue === '__create_article_group__') {
                openCreateArticleGroup(row)
                return
              }
              persistArticleGroup(row, nextValue)
            }}
            aria-label={`Artikelgroep voor ${row?.huishoudnaam || row?.artikel || 'voorraadartikel'}`}
            title={isViewer ? 'Alleen-lezen gebruiker kan de Artikelgroep niet wijzigen' : 'Kies Artikelgroep'}
          >
            <option value="">Niet ingedeeld</option>
            {articleGroupOptions.map((option) => (
              <option key={option.id} value={option.id}>{option.name}</option>
            ))}
            {isHouseholdAdmin ? <option value="__create_article_group__">+ Nieuwe Artikelgroep toevoegen</option> : null}
          </select>
        </div>
      )
    }

    return (
      <button
        type="button"
        className={
          "rz-inline-cell rz-inline-cell-button" +
          (column.key === "aantal" ? " rz-num" : "") +
          (editable ? "" : " rz-inline-cell-disabled")
        }
        onClick={() => startEdit(row, column.key)}
        title={editable ? 'Klik om te bewerken' : getColumnLockMessage(row, column.key)}
        aria-disabled={!editable}
        disabled={!editable}
      >
        {row[column.key]}
      </button>
    );
  };

  return (
    <div className="rz-screen" data-testid="inventory-page">
      <Header title="Voorraad" />
      <div className="rz-content">
        <div className="rz-content-inner rz-inventory-content-inner">
          <div className="rz-card rz-inventory-card">
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 12 }}><label><input type="checkbox" checked={allStockSelected} disabled={selectionBusy || serverLoading || completeInventoryLoading} onChange={event => toggleAllStock(event.target.checked)} /> Alle rijen in de tabel</label></div>
            <Table wrapperClassName="rz-stock-table-wrapper" tableClassName="rz-stock-table rz-data-table--sticky-header rz-data-table--sticky-filters" dataTestId="inventory-table" tableStyle={{ tableLayout: 'fixed', width: buildTableWidth(inventoryColumnWidths), minWidth: buildTableWidth(inventoryColumnWidths) }}>
                <colgroup>
                  <col style={{ width: `${inventoryColumnWidths.select}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.huishoudnaam}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.brick}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.productfamilie}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.aantal}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.locatie}px` }} />
                  <col style={{ width: `${inventoryColumnWidths.sublocatie}px` }} />
                </colgroup>

                <thead>
                  <tr className="rz-table-header">
                    <ResizableHeaderCell columnKey="select" widths={inventoryColumnWidths} onStartResize={startInventoryResize}>
                      <input
                        type="checkbox"
                        checked={allFilteredChecked}
                        disabled={selectionBusy}
                        onChange={toggleAllFiltered}
                        aria-label="Selecteer alle zichtbare artikelen"
                      />
                    </ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="huishoudnaam" widths={inventoryColumnWidths} onStartResize={startInventoryResize} sortable isSorted={tableSort.key === "huishoudnaam"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", productnaam: "asc", artikelgroep: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Voorraadartikel</ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="brick" widths={inventoryColumnWidths} onStartResize={startInventoryResize} sortable isSorted={tableSort.key === "brick"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", brick: "asc", productfamilie: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Brick</ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="productfamilie" widths={inventoryColumnWidths} onStartResize={startInventoryResize} sortable isSorted={tableSort.key === "productfamilie"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", brick: "asc", productfamilie: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Productfamilie</ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="aantal" widths={inventoryColumnWidths} onStartResize={startInventoryResize} className="rz-num" sortable isSorted={tableSort.key === "aantal"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", productnaam: "asc", artikelgroep: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Aantal</ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="locatie" widths={inventoryColumnWidths} onStartResize={startInventoryResize} sortable isSorted={tableSort.key === "locatie"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", productnaam: "asc", artikelgroep: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Locatie</ResizableHeaderCell>
                    <ResizableHeaderCell columnKey="sublocatie" widths={inventoryColumnWidths} onStartResize={startInventoryResize} sortable isSorted={tableSort.key === "sublocatie"} sortDirection={tableSort.direction} onSort={(key) => setTableSort((current) => nextSortState(current, key, { huishoudnaam: "asc", productnaam: "asc", artikelgroep: "asc", aantal: "desc", locatie: "asc", sublocatie: "asc" }))}>Sublocatie</ResizableHeaderCell>
                  </tr>

                  <tr className="rz-table-filters">
                    <th />
                    <th>
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.huishoudnaam} value={filters.huishoudnaam} onChange={(value) => handleFilterChange("huishoudnaam", value)} ariaLabel="Filter op voorraadartikel" />
                    </th>
                    <th>
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.brick} value={filters.brick} onChange={(value) => handleFilterChange("brick", value)} ariaLabel="Filter op Brick" />
                    </th>
                    <th>
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.productfamilie} value={filters.productfamilie} onChange={(value) => handleFilterChange("productfamilie", value)} ariaLabel="Filter op productfamilie" />
                    </th>
                    <th className="rz-num">
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.aantal} value={filters.aantal} onChange={(value) => handleFilterChange("aantal", value)} ariaLabel="Filter op aantal" />
                    </th>
                    <th>
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.locatie} value={filters.locatie} onChange={(value) => handleFilterChange("locatie", value)} ariaLabel="Filter op locatie" />
                    </th>
                    <th>
                      <TableColumnFilter rows={serverPaged ? completeFilterRows : sourceRows} getValue={(row) => row.sublocatie} value={filters.sublocatie} onChange={(value) => handleFilterChange("sublocatie", value)} ariaLabel="Filter op sublocatie" />
                    </th>
                  </tr>
                </thead>

                <tbody>
                  {visibleInventoryRows.map((row) => (
                    <tr
                      key={row.id}
                      data-testid={`inventory-row-${row.detailId || row.id}`}
                      data-open-detail-testid={row.canOpenDetails ? `inventory-open-detail-${row.detailId || row.id}` : undefined}
                      className={`rz-stock-row-interactive${row.isAggregated ? " rz-stock-row-aggregated" : ""}`}
                      onDoubleClick={(event) => handleRowDoubleClick(event, row)}
                      onKeyDown={(event) => handleRowKeyDown(event, row)}
                      tabIndex={row.canOpenDetails ? 0 : -1}
                      aria-label={row.canOpenDetails ? `Open details van ${row.huishoudnaam || row.artikel}${row.isAggregated ? '. Samengevoegde rij, inline aanpassen via details.' : ''}` : undefined}
                      title={row.isAggregated ? 'Samengevoegde rij — pas verdeling aan in details' : (row.canOpenDetails ? 'Dubbelklik voor details' : undefined)}
                    >
                      <td>
                        <input
                          type="checkbox"
                          checked={selection.selectedIds.includes(row.id)}
                          disabled={selectionBusy}
                          onChange={() => toggleRowChecked(row.id)}
                          aria-label={`Selecteer ${row.huishoudnaam || row.artikel}`}
                        />
                      </td>
                      {editableColumns.map((column) => (
                        <td
                          key={column.key}
                          className={column.key === "aantal" ? "rz-num" : ""}
                        >
                          {renderCell(row, column)}
                        </td>
                      ))}
                    </tr>
                  ))}

                  {(serverLoading || completeInventoryLoading) && (
                    <tr><td colSpan={7}>Voorraadartikelen laden…</td></tr>
                  )}
                  {!serverLoading && !completeInventoryLoading && serverLoadError && (
                    <tr><td colSpan={7}>{serverLoadError}</td></tr>
                  )}
                  {!serverLoading && !completeInventoryLoading && !serverLoadError && filteredRows.length === 0 && (
                    <tr><td colSpan={7}>Nog geen live voorraad beschikbaar.</td></tr>
                  )}

                  {Array.from({ length: inventoryFillerRowCount }, (_, index) => (
                    <tr
                      key={`inventory-filler-${index}`}
                      className="rz-inventory-filler-row"
                      aria-hidden="true"
                      data-testid="inventory-filler-row"
                    >
                      <td colSpan={7}>&nbsp;</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              {paginationPageCount > 1 ? <Pagination page={Math.min(paginationPage, paginationPageCount)} pageCount={paginationPageCount} onPageChange={setPaginationPage} /> : null}
            <div className="rz-stock-table-actions" style={{ justifyContent: 'flex-end', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                <Button type="button" variant="primary" onClick={() => navigate('/voorraad/incidentele-aankoop')} data-testid="inventory-add-incidental-purchase">Incidentele aankoop toevoegen</Button>
                <Button type="button" variant="secondary" disabled={selectionBusy || !selection.selectedIds.length} onClick={exportStockSelection}>Exporteren</Button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {articleGroupCreateTarget ? (
        <div className="rz-modal-backdrop" role="presentation" data-testid="inventory-create-article-group-backdrop">
          <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="inventory-create-article-group-title">
            <h3 id="inventory-create-article-group-title" className="rz-modal-title">Nieuwe Artikelgroep</h3>
            <p className="rz-modal-text">
              De nieuwe Artikelgroep wordt direct geselecteerd voor {articleGroupCreateTarget?.huishoudnaam || articleGroupCreateTarget?.artikel || 'het voorraadartikel'}.
            </p>
            <label className="rz-input-field">
              <div className="rz-label">Artikelgroep naam</div>
              <input
                className="rz-input"
                autoFocus
                value={newArticleGroupName}
                onChange={(event) => {
                  setNewArticleGroupName(event.target.value)
                  if (articleGroupCreateState.status === 'error') setArticleGroupCreateState({ status: 'idle', message: '' })
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    handleCreateArticleGroup()
                  }
                  if (event.key === 'Escape') {
                    event.preventDefault()
                    closeCreateArticleGroup()
                  }
                }}
                placeholder="Bijvoorbeeld: Zuivel"
                disabled={articleGroupCreateState.status === 'saving'}
              />
            </label>

            <div className="rz-modal-actions">
              <Button type="button" variant="secondary" onClick={closeCreateArticleGroup} disabled={articleGroupCreateState.status === 'saving'}>Annuleren</Button>
              <Button type="button" variant="primary" onClick={handleCreateArticleGroup} disabled={articleGroupCreateState.status === 'saving'}>
                {articleGroupCreateState.status === 'saving' ? 'Opslaan…' : 'Opslaan'}
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {showPurchaseModal ? (
        <div className="rz-modal-backdrop" role="presentation" data-testid="inventory-incidental-purchase-backdrop">
          <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="inventory-incidental-purchase-title" style={{ width: 'min(760px, 100%)' }}>
            <h3 id="inventory-incidental-purchase-title" className="rz-modal-title">Incidentele aankoop toevoegen</h3>
            <p className="rz-modal-text">Voeg een losse aankoop direct toe aan Voorraad. Kies Barcode scannen om de apparaatcamera te openen of vul de velden hieronder handmatig aan.</p>

            <div style={{ display: 'grid', gap: 14 }}>
              <div style={{ display: 'grid', gap: 12 }}>
                <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
                  <Button type="button" variant="secondary" onClick={handleOpenBarcodeCamera} disabled={purchaseLookupState.status === 'loading' || purchaseCameraState.status === 'loading'} data-testid="inventory-incidental-open-barcode-camera">
                    {purchaseCameraState.status === 'loading' ? 'Camera openen…' : purchaseLookupState.status === 'loading' ? 'Barcode scannen…' : 'Barcode scannen'}
                  </Button>
                  {purchaseCameraOpen ? (
                    <>
                      <Button type="button" variant="secondary" onClick={switchPurchaseBarcodeCamera} disabled={purchaseAvailableCameras.length < 2}>Camera wisselen</Button>
                      <Button type="button" variant="secondary" onClick={() => stopPurchaseBarcodeCamera(true)} data-testid="inventory-incidental-close-barcode-camera">Camera sluiten</Button>
                    </>
                  ) : null}
                  <span style={{ color: '#475467', fontSize: 14 }}>Opent nu een live camerabeeld in deze overlay, leest de barcode live en vult daarna het formulier aan. Bij handmatige invoer wordt de barcode automatisch gecontroleerd tijdens opslaan.</span>
                </div>
                <div style={{ display: 'grid', gap: 10, border: '1px solid #d0d5dd', borderRadius: 18, padding: 12, background: '#f8fafc', opacity: purchaseCameraOpen ? 1 : 0.75 }}>
                  <video
                    ref={purchaseBarcodeVideoRef}
                    autoPlay
                    muted
                    playsInline
                    data-testid="inventory-incidental-barcode-live-camera"
                    style={{ width: '100%', maxHeight: 320, objectFit: 'cover', borderRadius: 14, background: '#101828', display: 'block', visibility: purchaseCameraOpen ? 'visible' : 'hidden' }}
                  />
                  <div style={{ color: '#475467', fontSize: 14 }}>Richt de barcode horizontaal en scherp in beeld. Zodra een leesbare barcode wordt gevonden, wordt het formulier automatisch ingevuld.</div>
                  <div style={{ marginTop: 8 }}>
                    Camera: {purchaseCameraMeta.label || purchaseCameraMeta.deviceId || 'onbekend'} · Decodepogingen: {purchaseCameraMeta.decodeAttempts}
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) auto', gap: 12, alignItems: 'end' }}>
                  <label className="rz-input-field">
                    <div className="rz-label">Barcode</div>
                    <input className="rz-input" value={purchaseForm.barcode} onChange={(event) => updatePurchaseForm('barcode', event.target.value)} placeholder="Scan met camera of vul de barcode handmatig in" />
                  </label>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 12 }}>
                <label className="rz-input-field">
                  <div className="rz-label">Artikelnaam</div>
                  <input className="rz-input" value={purchaseForm.articleName} onChange={(event) => updatePurchaseForm('articleName', event.target.value)} placeholder={String(purchaseForm.barcode || '').trim() ? 'Bekende artikelnaam of nieuwe naam' : 'Bijvoorbeeld: Waterkoker'} />
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Artikelnummer</div>
                  <input className="rz-input" value={purchaseForm.articleNumber} onChange={(event) => updatePurchaseForm('articleNumber', event.target.value)} placeholder="Bijvoorbeeld: SKU-12345" />
                </label>
              </div>





              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 12 }}>
                <label className="rz-input-field">
                  <div className="rz-label">Aantal</div>
                  <input className="rz-input" type="number" min="1" step="1" value={purchaseForm.quantity} onChange={(event) => updatePurchaseForm('quantity', event.target.value)} />
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Aankoopdatum</div>
                  <input className="rz-input" type="date" value={purchaseForm.purchaseDate} onChange={(event) => updatePurchaseForm('purchaseDate', event.target.value)} />
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Locatie</div>
                  <select className="rz-input" value={purchaseForm.location} onChange={(event) => updatePurchaseForm('location', event.target.value)} disabled={locationOptionsEmpty}>
                    <option value="">{locationOptionsEmpty ? 'Nog geen locaties beschikbaar' : 'Kies een locatie'}</option>
                    {locationOptions.locations.map((option) => <option key={option} value={option}>{option}</option>)}
                  </select>
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Sublocatie</div>
                  <select className="rz-input" value={purchaseForm.sublocation} onChange={(event) => updatePurchaseForm('sublocation', event.target.value)} disabled={locationOptionsEmpty || !purchaseForm.location || purchaseSublocationOptions.length === 0}>
                    <option value="">{locationOptionsEmpty ? 'Nog geen sublocaties beschikbaar' : 'Kies een sublocatie'}</option>
                    {purchaseSublocationOptions.map((option) => <option key={option} value={option}>{option}</option>)}
                  </select>
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Winkel / platform</div>
                  <input className="rz-input" value={purchaseForm.supplier} onChange={(event) => updatePurchaseForm('supplier', event.target.value)} placeholder="Bijvoorbeeld: Bol.com" />
                </label>
                <label className="rz-input-field">
                  <div className="rz-label">Prijs (optioneel)</div>
                  <input className="rz-input" inputMode="decimal" value={purchaseForm.price} onChange={(event) => updatePurchaseForm('price', event.target.value)} placeholder="0,00" />
                </label>
              </div>

              <label className="rz-input-field">
                <div className="rz-label">Notitie (optioneel)</div>
                <input className="rz-input" value={purchaseForm.note} onChange={(event) => updatePurchaseForm('note', event.target.value)} placeholder="Extra toelichting" />
              </label>


            </div>

            <div className="rz-modal-actions" style={{ justifyContent: 'space-between' }}>
              <Button type="button" variant="secondary" onClick={requestClosePurchaseModal}>Annuleren</Button>
              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                <Button type="button" variant="secondary" onClick={() => {
                  const resetForm = createInitialPurchaseForm()
                  setPurchaseForm(resetForm)
                  setPurchaseFormSnapshot(JSON.stringify(resetForm))
                  purchaseLookupRequestRef.current = ''
                  setPurchaseLookupState({ status: 'idle', message: '' })
                  setPurchaseSaveState({ status: 'idle', message: '' })
                }}>Leegmaken</Button>
                <Button type="button" variant="primary" onClick={handlePurchaseSubmit} disabled={purchaseSaveState.status === 'saving'}>{purchaseSaveState.status === 'saving' ? 'Opslaan…' : 'Opslaan'}</Button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {pendingPurchaseClose ? (
        <div className="rz-modal-backdrop" role="presentation">
          <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="inventory-incidental-close-title">
            <h3 id="inventory-incidental-close-title" className="rz-modal-title">Wijzigingen niet opgeslagen</h3>
            <p className="rz-modal-text">Je hebt in de flow voor incidentele aankoop nog niet-opgeslagen gegevens staan. Sluit dit scherm alleen als je deze invoer wilt loslaten.</p>
            <div className="rz-modal-actions">
              <Button type="button" variant="secondary" onClick={cancelClosePurchaseModal}>Blijf op dit scherm</Button>
              <Button type="button" variant="primary" onClick={confirmClosePurchaseModal}>Sluit zonder opslaan</Button>
            </div>
          </div>
        </div>
      ) : null}

      {showLeaveModal ? (
        <div className="rz-modal-backdrop" role="presentation">
          <div className="rz-modal-card" role="dialog" aria-modal="true" aria-labelledby="voorraad-leave-title">
            <h3 className="rz-modal-title" id="voorraad-leave-title">Wijziging nog niet opgeslagen</h3>
            <p className="rz-modal-text">
              Je hebt in Voorraad een attribuut gewijzigd of een incidentele aankoop nog niet opgeslagen. Verlaat dit scherm alleen als je zeker weet dat je deze wijziging wilt loslaten.
            </p>
            <div className="rz-modal-actions">
              <Button type="button" variant="secondary" onClick={handleStayOnVoorraad}>Blijf op Voorraad</Button>
              <Button type="button" variant="primary" onClick={handleLeaveVoorraad}>Verlaat Voorraad</Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
