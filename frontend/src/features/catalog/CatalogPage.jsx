import TableColumnFilter from '../../ui/TableColumnFilter.jsx'
import { isExactTableFilter } from '../../ui/dataTableFilter.js'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import Table from '../../ui/Table'
import Button from '../../ui/Button'
import Pagination from '../../ui/Pagination.jsx'
import DelayedTableLoadingOverlay from '../../ui/DelayedTableLoadingOverlay'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import CatalogProductImage from './CatalogProductImage'
import {
  canCurrentUserPerform,
  fetchJsonWithAuth,
  readStoredAuthContext,
} from '../../lib/authSession'
import '../externalDatabases/externalDatabases.css'
import './catalog.css'

const PAGE_SIZE = 10

function text(value, fallback = '-') {
  const normalized = String(value ?? '').trim()
  return normalized || fallback
}

function catalogKindLabel(value) {
  return String(value ?? '').trim().toLowerCase() === 'exact'
    ? 'Exact product'
    : 'Generiek'
}

function sourceLabel(value) {
  const normalized = String(value ?? '').trim().toLowerCase()
  const labels = {
    receipt_user_confirmed: 'Door gebruiker bevestigd',
    receipt: 'Kassabon',
    user: 'Gebruiker',
    manual: 'Handmatig',
    openfoodfacts: 'Open Food Facts',
    open_food_facts: 'Open Food Facts',
    external_databases_generic: 'Generiek via Externe databases',
    gs1: 'GS1',
    ai: 'AI',
    public_reference: 'Openbare referentie',
  }
  return labels[normalized] || text(value)
}

function csvValue(value) {
  return `"${String(value ?? '').replaceAll('"', '""')}"`
}

export default function CatalogPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const restored = location.state?.catalogTableState
  const { showFeedback } = useAppFeedback()
  const authContext = readStoredAuthContext()
  const canUpdateGpc = canCurrentUserPerform('gpc.update', authContext)
  const isPlatformSuperuser = Boolean(authContext?.is_platform_superuser)
  const [items, setItems] = useState([])
  const [filterValues, setFilterValues] = useState(null)
  const [total, setTotal] = useState(0)
  const [selectedRows, setSelectedRows] = useState({})
  const [filters, setFilters] = useState(() => ({
    name: '', catalogKind: '', brand: '', primaryGtin: '', productType: '',
    gpcBrickCode: '', gpcBrickName: '', gpcClass: '', gpcFamily: '',
    householdArticleCount: '', linkedStoreCount: '', articleClassification: '',
    ...(restored?.filters || {}),
  }))
  const [sort, setSort] = useState(() => restored?.sort || { key: 'name', direction: 'asc' })
  const [page, setPage] = useState(() => Math.max(1, Number(restored?.page) || 1))
  const [isLoading, setIsLoading] = useState(true)
  const [isDeleting, setIsDeleting] = useState(false)
  const [reloadToken, setReloadToken] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => { if (error) showFeedback({ variant: 'error', message: error }) }, [error, showFeedback])
  const [message, setMessage] = useState('')
  useEffect(() => { if (message) showFeedback({ variant: 'info', message: message }) }, [message, showFeedback])
  const hasRequestedCatalogRef = useRef(false)
  const returnState = { filters, sort, page }

  useEffect(() => {
    // Keep the current history entry, so browser Back and the detail Back button
    // both restore the exact table view without cross-account session storage.
    navigate(`${location.pathname}${location.search}`, {
      replace: true, state: { ...location.state, catalogTableState: returnState },
    })
  }, [filters, sort, page])

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(async () => {
      setIsLoading(true)
      setError('')
      try {
        const params = new URLSearchParams({
          limit: String(PAGE_SIZE),
          offset: String((page - 1) * PAGE_SIZE),
          sort_by: sort.key,
          sort_direction: sort.direction,
          include_filter_values: String(page === 1 || !filterValues),
        })
        const mappings = {
          name: 'name',
          catalogKind: 'catalog_kind',
          brand: 'brand',
          primaryGtin: 'primary_gtin',
          productType: 'product_type',
          gpcBrickCode: 'gpc_brick_code',
          gpcBrickName: 'gpc_brick_name',
          gpcClass: 'gpc_class',
          gpcFamily: 'gpc_family',
          householdArticleCount: 'household_article_count',
          linkedStoreCount: 'linked_store_count',
          articleClassification: 'article_classification',
        }
        Object.entries(mappings).forEach(([stateKey, parameter]) => {
          const value = String(filters[stateKey] || '').trim()
          if (!value) return
          if (stateKey === 'catalogKind' && !isExactTableFilter(value) && value !== '=leeg' && value !== '=nietleeg') {
            const normalized = value.toLowerCase()
            const apiValue = normalized.startsWith('gener')
              ? 'generic'
              : normalized.startsWith('exact')
                ? 'exact'
                : normalized
            params.set(parameter, apiValue)
            return
          }
          params.set(parameter, value)
        })
        const response = await fetchJsonWithAuth(`/api/catalog?${params.toString()}`, { method: 'GET' })
        const data = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(data?.detail || 'Catalogus kon niet worden geladen')
        if (!cancelled) {
          setItems(Array.isArray(data?.items) ? data.items : [])
          if (data?.filter_values) setFilterValues(data.filter_values)
          setTotal(Number(data?.total || 0))
        }
      } catch (err) {
        if (!cancelled) setError(err?.message || 'Catalogus kon niet worden geladen')
      } finally {
        if (!cancelled) setIsLoading(false)
      }
    }, hasRequestedCatalogRef.current ? 250 : 0)
    hasRequestedCatalogRef.current = true
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [filters, page, sort, reloadToken])

  const selectedIds = useMemo(() => Object.keys(selectedRows), [selectedRows])
  const visibleIds = items.map((item) => item.id)
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => Boolean(selectedRows[id]))
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const currentPage = Math.min(page, pageCount)
  const occupiedBodyRows = items.length === 0 ? 1 : items.length
  const fillerRowCount = Math.max(0, PAGE_SIZE - occupiedBodyRows)

  useEffect(() => {
    if (!isLoading && page > pageCount) setPage(pageCount)
  }, [page, pageCount, isLoading])

  function updateFilter(key, value) {
    setFilters((current) => ({ ...current, [key]: value }))
    setPage(1)
  }

  function updateSort(key) {
    setSort((current) => current.key === key
      ? { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
      : { key, direction: 'asc' })
    setPage(1)
  }

  function sortMark(key) {
    return sort.key === key && sort.direction === 'asc' ? '^' : 'v'
  }

  function goToPage(targetPage) {
    setPage(Math.max(1, Math.min(pageCount, targetPage)))
  }

  function toggleSelected(item) {
    setSelectedRows((current) => {
      const next = { ...current }
      if (next[item.id]) delete next[item.id]
      else next[item.id] = item
      return next
    })
  }

  function toggleVisible() {
    setSelectedRows((current) => {
      const next = { ...current }
      if (allVisibleSelected) items.forEach((item) => { delete next[item.id] })
      else items.forEach((item) => { next[item.id] = item })
      return next
    })
  }

  function clearSelection() {
    setSelectedRows({})
    setMessage('Selectie gewist.')
  }

  function deleteSelected() {
    if (!isPlatformSuperuser || selectedIds.length === 0) return
    const count = selectedIds.length
    showFeedback({
      variant: 'warning',
      title: count === 1 ? 'Catalogusartikel verwijderen' : 'Catalogusartikelen verwijderen',
      message: count === 1
        ? '1 geselecteerd catalogusartikel verwijderen?'
        : `${count} geselecteerde catalogusartikelen verwijderen?`,
      detail: 'De selectie verdwijnt uit de actieve Catalogus. Historische koppelingen blijven behouden.',
      testId: 'catalog-bulk-delete-confirmation',
      primaryActionLabel: 'Verwijderen',
      secondaryActionLabel: 'Annuleren',
      onPrimaryAction: async () => {
        setIsDeleting(true)
        setError('')
        setMessage('')
        try {
          const response = await fetchJsonWithAuth('/api/catalog/bulk-delete', {
            method: 'POST',
            body: JSON.stringify({ global_product_ids: selectedIds }),
          })
          const payload = await response.json().catch(() => ({}))
          if (!response.ok) throw new Error(payload?.detail || 'Catalogusartikelen konden niet worden verwijderd')
          const deletedCount = Number(payload?.deleted_count || 0)
          setSelectedRows({})
          setReloadToken((current) => current + 1)
          setMessage(deletedCount === 1 ? '1 catalogusartikel verwijderd.' : `${deletedCount} catalogusartikelen verwijderd.`)
          showFeedback({
            variant: 'success',
            title: 'Verwijderd',
            message: deletedCount === 1 ? '1 catalogusartikel is verwijderd.' : `${deletedCount} catalogusartikelen zijn verwijderd.`,
          })
        } catch (deleteError) {
          const deleteMessage = deleteError?.message || 'Catalogusartikelen konden niet worden verwijderd.'
          setError(deleteMessage)
          throw new Error(deleteMessage)
        } finally {
          setIsDeleting(false)
        }
      },
    })
  }

  function exportSelected() {
    const selectedItems = Object.values(selectedRows)
    if (!selectedItems.length) {
      setMessage('Selecteer eerst een of meer catalogusartikelen.')
      return
    }
    const rows = [
      ['Universeel artikel', 'Soort', 'Merk', 'Primaire GTIN', 'Producttype', 'Brick-code', 'Brick-naam', 'GPC-groep', 'Productfamilie', 'Bron', 'Huishoudartikelen', 'Gekoppelde winkels'],
      ...selectedItems.map((item) => [
        item.name,
        catalogKindLabel(item.catalog_kind),
        item.brand,
        item.primary_gtin,
        item.product_type,
        item.gpc_brick_code,
        item.gpc_brick_name,
        item.gpc_class_name,
        item.gpc_family_name,
        sourceLabel(item.source),
        item.household_article_count,
        item.linked_store_count,
      ]),
    ]
    const csv = rows.map((row) => row.map(csvValue).join(';')).join('\r\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'inhuis-catalogus-selectie.csv'
    link.click()
    URL.revokeObjectURL(url)
    setMessage(`Export gemaakt voor ${selectedItems.length} catalogusartikel(en).`)
  }

  return (
    <AppShell title="Catalogus" showExit={false}>
      <DelayedTableLoadingOverlay active={isLoading} />
      <div className="rz-catalog-page rz-external-databases" data-testid="catalog-page">
        <ScreenCard fullWidth>
          <div className="rz-catalog-card">
            <div className="rz-catalog-header">
              <div>
                <h2>Catalogus</h2>
                <p>Overzicht van generieke en exacte artikelen. Ontbrekende GS1-classificaties zijn duidelijk gemarkeerd.</p>
              </div>
            </div>



            {!canUpdateGpc ? <p>Alleen-lezen: jouw rol mag de catalogus bekijken, maar niet classificeren of beheren.</p> : null}

            <div className="rz-external-databases-actions" aria-label="Acties Catalogus">
              {canUpdateGpc ? <Button type="button" onClick={() => navigate('/catalogus/gpc-classificeren')}>GPC classificeren</Button> : null}
              {isPlatformSuperuser ? (
                <Button
                  type="button"
                  disabled={isDeleting || !selectedIds.length}
                  onClick={deleteSelected}
                  data-testid="catalog-bulk-delete"
                >
                  {isDeleting ? 'Verwijderen...' : 'Verwijderen'}
                </Button>
              ) : null}
              <Button type="button" variant="secondary" disabled={!selectedIds.length} onClick={exportSelected}>Exporteren</Button>
              <Button type="button" variant="secondary" disabled={!selectedIds.length} onClick={clearSelection}>Selectie wissen</Button>
              <span className="rz-external-databases-muted">Geselecteerd: {selectedIds.length}</span>
            </div>

            <Table
              dataTestId="catalog-table"
              wrapperClassName="rz-catalog-table-wrapper"
              tableClassName="rz-catalog-table rz-data-table--sticky-header rz-data-table--sticky-filters"
              resizableColumns
            >
                <colgroup>
                  <col className="rz-catalog-col-select" /><col className="rz-catalog-col-name" /><col style={{ width: 240 }} /><col className="rz-catalog-col-kind" />
                  <col className="rz-catalog-col-brand" /><col className="rz-catalog-col-gtin" /><col className="rz-catalog-col-product-type" />
                  <col className="rz-catalog-col-gpc-brick-code" /><col className="rz-catalog-col-gpc-brick-name" />
                  <col className="rz-catalog-col-gpc-class" /><col className="rz-catalog-col-gpc-family" />
                  <col className="rz-catalog-col-household-count" /><col className="rz-catalog-col-linked-store-count" />
                </colgroup>
                <thead>
                  <tr className="rz-table-header">
                    <th className="rz-check"><input type="checkbox" checked={allVisibleSelected} onChange={toggleVisible} aria-label="Selecteer alle zichtbare catalogusartikelen" /></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('name')}>Universeel artikel <span>{sortMark('name')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('article_classification')}>Artikelclassificatie <span>{sortMark('article_classification')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('catalog_kind')}>Soort <span>{sortMark('catalog_kind')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('brand')}>Merk <span>{sortMark('brand')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('primary_gtin')}>Primaire GTIN <span>{sortMark('primary_gtin')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('product_type')}>Producttype <span>{sortMark('product_type')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('gpc_brick_code')}>Brick-code <span>{sortMark('gpc_brick_code')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('gpc_brick_name')}>Brick-naam <span>{sortMark('gpc_brick_name')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('gpc_class_name')}>GPC-groep <span>{sortMark('gpc_class_name')}</span></button></th>
                    <th><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('gpc_family_name')}>Productfamilie <span>{sortMark('gpc_family_name')}</span></button></th>
                    <th className="rz-num"><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('household_article_count')}>Huishoudartikelen <span>{sortMark('household_article_count')}</span></button></th>
                    <th className="rz-num"><button type="button" className="rz-external-databases-sort" onClick={() => updateSort('linked_store_count')}>Gekoppelde winkels <span>{sortMark('linked_store_count')}</span></button></th>
                  </tr>
                  <tr className="rz-table-filters rz-external-databases-filter-row">
                    <th />
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.name ?? null} placeholder="Zoek" ariaLabel="Filter op artikel" value={filters.name} onChange={(value) => updateFilter('name', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.article_classification ?? null} placeholder="Filter" ariaLabel="Filter artikelclassificatie" value={filters.articleClassification} onChange={(value) => updateFilter('articleClassification', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.catalog_kind ?? null} formatOptionLabel={catalogKindLabel} placeholder="Filter" ariaLabel="Filter op soort" value={filters.catalogKind} onChange={(value) => updateFilter('catalogKind', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.brand ?? null} placeholder="Filter" ariaLabel="Filter op merk" value={filters.brand} onChange={(value) => updateFilter('brand', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.primary_gtin ?? null} placeholder="Filter" ariaLabel="Filter op barcode" value={filters.primaryGtin} onChange={(value) => updateFilter('primaryGtin', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.product_type ?? null} placeholder="Filter" ariaLabel="Filter op producttype" value={filters.productType} onChange={(value) => updateFilter('productType', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.gpc_brick_code ?? null} placeholder="Filter" ariaLabel="Filter op brickcode" value={filters.gpcBrickCode} onChange={(value) => updateFilter('gpcBrickCode', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.gpc_brick_name ?? null} placeholder="Filter" ariaLabel="Filter op brick" value={filters.gpcBrickName} onChange={(value) => updateFilter('gpcBrickName', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.gpc_class_name ?? null} placeholder="Filter" ariaLabel="Filter op GPC-groep" value={filters.gpcClass} onChange={(value) => updateFilter('gpcClass', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.gpc_family_name ?? null} placeholder="Filter" ariaLabel="Filter op GPC-familie" value={filters.gpcFamily} onChange={(value) => updateFilter('gpcFamily', value)} /></th>
                    <th><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.household_article_count ?? null} placeholder="Filter" ariaLabel="Filter op huishoudartikelen" value={filters.householdArticleCount} onChange={(value) => updateFilter('householdArticleCount', value)} /></th>
                    <th className="rz-num"><TableColumnFilter className="rz-table-filter" optionValues={filterValues?.linked_store_count ?? null} placeholder="Filter" ariaLabel="Filter gekoppelde winkels" value={filters.linkedStoreCount} onChange={(value) => updateFilter('linkedStoreCount', value)} /></th>
                  </tr>
                </thead>
                <tbody aria-busy={isLoading} style={{ pointerEvents: isLoading ? 'none' : undefined }}>
                  {items.length ? items.map((item) => (
                    <tr key={item.id} onDoubleClick={() => navigate(`/catalogus/${encodeURIComponent(item.id)}`, { state: { catalogTableState: returnState } })} data-testid={`catalog-row-${item.id}`}>
                      <td className="rz-check"><input type="checkbox" checked={Boolean(selectedRows[item.id])} onChange={() => toggleSelected(item)} aria-label={`Selecteer ${text(item.name, 'catalogusartikel')}`} /></td>
                      <td>
                        <div className="rz-catalog-name-with-image">
                          <CatalogProductImage imageUrl={item.image_url} productName={item.name} compact />
                          <span>{text(item.name)}</span>
                        </div>
                      </td><td data-testid={`catalog-article-classification-${item.id}`} title={item.article_classification || ''}>{text(item.article_classification, 'Niet geclassificeerd')}</td><td>{catalogKindLabel(item.catalog_kind)}</td><td>{text(item.brand)}</td><td>{text(item.primary_gtin)}</td><td>{text(item.product_type, 'Classificatie ontbreekt')}</td>
                      <td>{text(item.gpc_brick_code, 'Niet geclassificeerd')}</td>
                      <td>{text(item.gpc_brick_name, 'Niet geclassificeerd')}</td>
                      <td>{text(item.gpc_class_name, 'Niet geclassificeerd')}</td>
                      <td>{text(item.gpc_family_name, 'Niet geclassificeerd')}</td>
                      <td className="rz-num">{Number(item.household_article_count || 0)}</td>
                      <td className="rz-num" data-testid={`catalog-linked-stores-${item.id}`}>{Number(item.linked_store_count || 0)}</td>
                    </tr>
                  )) : <tr><td colSpan="13">{isLoading ? 'Catalogus laden…' : 'Geen universele artikelen gevonden.'}</td></tr>}
                  {Array.from({ length: fillerRowCount }, (_, index) => (
                    <tr key={`catalog-filler-${index}`} className="rz-catalog-filler-row" aria-hidden="true" data-testid="catalog-filler-row">
                      <td colSpan="13">&nbsp;</td>
                    </tr>
                  ))}
                </tbody>
            </Table>

            {pageCount > 1 ? <div className="rz-external-databases-pagination" aria-label="Paginering Catalogus">
              <Pagination page={currentPage} pageCount={pageCount} onPageChange={goToPage} disabled={isLoading} />
              <span className="rz-external-databases-muted">{total} artikelen</span>
            </div> : null}
          </div>
        </ScreenCard>
      </div>
    </AppShell>
  )
}
