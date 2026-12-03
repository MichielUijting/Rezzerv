import { useEffect, useMemo, useRef, useState } from 'react'
import Button from '../../ui/Button.jsx'
import SearchCandidateList from '../../ui/SearchCandidateList.jsx'
import MobileArticleRow from '../../ui/MobileArticleRow.jsx'
import { ArticleSelectionToolbar, useArticleSelection } from '../../ui/ArticleSelection.jsx'
import { downloadCsv } from '../../lib/csvExport.js'
import MobileModuleHeader from '../../ui/MobileModuleHeader.jsx'
import QuantityStepper from '../../ui/QuantityStepper.jsx'
import { MobilePaginationControls, useMobilePagination } from '../../ui/MobilePagination.jsx'
import Select from '../../ui/Select.jsx'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import { fetchJsonWithAuth, readStoredAuthContext } from '../../lib/authSession.js'
import {
  SHOPPING_SEARCH_MODE_OPTIONS,
  combineShoppingSearchResults,
  readShoppingSearchModePreference,
  shoppingSearchScopes,
  writeShoppingSearchModePreference,
} from './shoppingSearchMode.js'
import '../../pages/mobileVoorraad.css'
import './mobileShopping.css'

const SOURCE_LABELS = {
  household_article: 'Huishoudartikel',
  global_product: 'Exact Catalogusproduct',
  product_type: 'Producttype',
  article_group: 'Artikelgroep',
}

async function requestJson(url, options = {}) {
  const response = await fetchJsonWithAuth(url, options)
  if (response.status === 204) return null
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = typeof payload?.detail === 'string' ? payload.detail : 'Verzoek mislukt'
    throw new Error(detail)
  }
  return payload
}

function quantityValue(item) {
  const value = Number(item?.quantity ?? 1)
  return Number.isFinite(value) && value > 0 ? value : 1
}

export default function MobileShopping() {
  const { showFeedback } = useAppFeedback()
  const selection = useArticleSelection()
  const [list, setList] = useState({ items: [], item_count: 0 })
  const [catalogQuery, setCatalogQuery] = useState('')
  const [catalogResults, setCatalogResults] = useState([])
  const [searchMode, setSearchMode] = useState(() => readShoppingSearchModePreference(readStoredAuthContext()))
  const [loading, setLoading] = useState(true)
  const [searching, setSearching] = useState(false)
  const [completedSearchQuery, setCompletedSearchQuery] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (error) showFeedback({ variant: 'error', message: error })
  }, [error, showFeedback])
  const catalogSearchRequestRef = useRef(0)

  async function loadList() {
    setLoading(true)
    setError('')
    try {
      const payload = await requestJson('/api/shopping-list')
      setList(payload)
    } catch (loadError) {
      setError(loadError?.message || 'Boodschappen konden niet worden geladen.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { loadList() }, [])

  function updateCatalogQuery(value) {
    catalogSearchRequestRef.current += 1
    setCatalogQuery(value)
    setCatalogResults([])
    setCompletedSearchQuery('')
    setSearching(false)
  }

  useEffect(() => {
    const query = catalogQuery.trim()
    const requestId = catalogSearchRequestRef.current
    let cancelled = false

    if (query.length < 2) {
      setCatalogResults([])
      setCompletedSearchQuery('')
      return () => { cancelled = true }
    }

    const timer = window.setTimeout(async () => {
      if (cancelled || catalogSearchRequestRef.current !== requestId) return
      setSearching(true)
      setError('')
      try {
        const payloads = await Promise.all(shoppingSearchScopes(searchMode).map((scope) => requestJson(
          `/api/shopping-list/catalog-search?scope=${scope}&query=${encodeURIComponent(query)}&limit=5`,
        )))
        if (cancelled || catalogSearchRequestRef.current !== requestId) return
        setCatalogResults(combineShoppingSearchResults(payloads, 5))
      } catch (searchError) {
        if (cancelled || catalogSearchRequestRef.current !== requestId) return
        setCatalogResults([])
        setError(searchError?.message || 'Artikelen konden niet worden doorzocht.')
      } finally {
        if (!cancelled && catalogSearchRequestRef.current === requestId) {
          setCompletedSearchQuery(query)
          setSearching(false)
        }
      }
    }, 250)

    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [catalogQuery, searchMode])

  function updateSearchMode(value) {
    const nextMode = writeShoppingSearchModePreference(value, readStoredAuthContext())
    catalogSearchRequestRef.current += 1
    setSearchMode(nextMode)
    setCatalogResults([])
    setCompletedSearchQuery('')
    setSearching(false)
  }

  const toBuyItems = useMemo(
    () => (list.items || []).filter((item) => !item.checked),
    [list.items],
  )
  const cartItems = useMemo(
    () => (list.items || []).filter((item) => item.checked),
    [list.items],
  )
  const toBuyPagination = useMobilePagination(toBuyItems, String(toBuyItems.length))
  const cartPagination = useMobilePagination(cartItems, String(cartItems.length))

  const candidateItems = useMemo(() => {
    if (catalogResults.length > 0) return catalogResults
    const query = catalogQuery.trim()
    if (searching || query.length < 2 || completedSearchQuery !== query) return []
    return [{
      source_type: 'manual',
      source_id: '__manual__',
      label: `Toevoegen: ${query}`,
      article_name: query,
      is_manual_add: true,
    }]
  }, [catalogQuery, catalogResults, completedSearchQuery, searching])

  function patchListItem(itemId, patch) {
    setList((current) => ({
      ...current,
      items: (current.items || []).map((item) => item.id === itemId ? { ...item, ...patch } : item),
    }))
  }

  async function addArticle(candidate = null) {
    if (saving) return
    const manualName = catalogQuery.trim()
    if (!candidate && !manualName) return
    const payload = candidate ? {
      article_name: candidate.article_name || candidate.label,
      article_group_name: candidate.article_group_name || '',
      product_type_name: candidate.product_type_name || '',
      source_type: candidate.source_type,
      source_id: candidate.source_id,
    } : {
      article_name: manualName,
      source_type: 'manual',
      source_id: '',
      quantity: 1,
    }
    const addedLabel = candidate?.label || manualName
    setSaving(true)
    setError('')
    try {
      await requestJson('/api/shopping-list/items', { method: 'POST', body: JSON.stringify(payload) })
      updateCatalogQuery('')
      await loadList()
      showFeedback({ variant: 'success', title: 'Toegevoegd', message: `${addedLabel} staat bij Boodschappen.` })
    } catch (saveError) {
      setError(saveError?.message || 'Het artikel kon niet worden toegevoegd.')
    } finally {
      setSaving(false)
    }
  }

  function handleManualAddKeyDown(event) {
    if (event.key !== 'Enter' || saving || catalogResults.length > 0 || !catalogQuery.trim()) return
    event.preventDefault()
    addArticle()
  }

  async function updateItem(item, patch) {
    setSaving(true)
    setError('')
    try {
      const updated = await requestJson(`/api/shopping-list/items/${encodeURIComponent(item.id)}`, {
        method: 'PUT',
        body: JSON.stringify(patch),
      })
      if (updated) patchListItem(item.id, updated)
    } catch (saveError) {
      setError(saveError?.message || 'Boodschappenregel kon niet worden bijgewerkt.')
      await loadList()
    } finally {
      setSaving(false)
    }
  }

  async function moveItem(item) {
    if (!item || saving) return
    await updateItem(item, { checked: !Boolean(item.checked) })
  }

  function deleteItem(item) {
    if (!item || saving) return
    showFeedback({
      variant: 'warning',
      title: 'Artikel verwijderen',
      message: `${item.article_name} verwijderen uit Boodschappen?`,
      testId: 'shopping-delete-confirmation',
      primaryActionLabel: 'Verwijderen',
      secondaryActionLabel: 'Annuleren',
      onPrimaryAction: async () => {
        setSaving(true)
        setError('')
        try {
          await requestJson(`/api/shopping-list/items/${encodeURIComponent(item.id)}`, { method: 'DELETE' })
          await loadList()
          showFeedback({ variant: 'success', title: 'Verwijderd', message: `${item.article_name} is verwijderd.` })
        } catch (deleteError) {
          setError(deleteError?.message || 'Het artikel kon niet worden verwijderd.')
        } finally {
          setSaving(false)
        }
      },
    })
  }

  function completeShopping() {
    showFeedback({
      variant: 'warning',
      title: 'Boodschappen afronden',
      message: 'De actuele boodschappen worden leeggemaakt.',
      detail: 'Voorraad en bronlijsten blijven ongewijzigd.',
      testId: 'shopping-complete-confirmation',
      primaryActionLabel: 'Afronden',
      secondaryActionLabel: 'Annuleren',
      onPrimaryAction: async () => {
        setSaving(true)
        try {
          await requestJson('/api/shopping-list/complete', { method: 'POST' })
          await loadList()
          showFeedback({ variant: 'success', title: 'Boodschappen afgerond', message: 'Boodschappen zijn leeggemaakt.' })
        } finally {
          setSaving(false)
        }
      },
    })
  }

  function renderShoppingRow(item) {
    return (
      <MobileArticleRow
        key={item.id}
        title={item.article_name}
        leading={<input type="checkbox" aria-label={`Selecteer ${item.article_name}`} checked={selection.selectedIds.includes(item.id)} disabled={saving} onChange={event => selection.toggleRows([item], event.target.checked)} />}
        subtitle=""
        meta={[
          item.gpc_brick_name ? `Brick: ${item.gpc_brick_name}` : '',
          item.gpc_class_name ? `GPC-groep: ${item.gpc_class_name}` : '',
          item.gpc_family_name ? `GPC-familie: ${item.gpc_family_name}` : '',
        ].filter(Boolean)}
        imageUrl={item.image_url}
        imageProductName={item.article_name}
        checked={Boolean(item.checked)}
        testId={`mobile-shopping-item-${item.id}`}
        onActivate={() => moveItem(item)}
        activationRole="button"
        side={(
          <div className="rz-mobile-shopping-row-actions">
            <QuantityStepper
              value={String(quantityValue(item))}
              decreaseDisabled={saving || quantityValue(item) <= 1}
              increaseDisabled={saving}
              decreaseLabel={`Verlaag aantal van ${item.article_name}`}
              increaseLabel={`Verhoog aantal van ${item.article_name}`}
              valueLabel={`Aantal ${quantityValue(item)}`}
              valueEditable={false}
              testIdPrefix={`mobile-shopping-quantity-${item.id}`}
              onDecrease={(event) => { event.stopPropagation(); updateItem(item, { quantity: quantityValue(item) - 1 }) }}
              onIncrease={(event) => { event.stopPropagation(); updateItem(item, { quantity: quantityValue(item) + 1 }) }}
            />
            <button
              type="button"
              className="rz-mobile-shopping-delete"
              disabled={saving}
              aria-label={`Verwijder ${item.article_name}`}
              data-testid={`mobile-shopping-delete-${item.id}`}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => { event.stopPropagation(); deleteItem(item) }}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M9 3h6l1 2h4v2H4V5h4l1-2Zm-2 6h10l-1 11H8L7 9Zm3 2v7h2v-7h-2Zm4 0v7h2v-7h-2Z" />
              </svg>
            </button>
          </div>
        )}
      />
    )
  }

  return (
    <div className="rz-screen rz-mobile-inventory-screen rz-mobile-shopping-screen" data-testid="mobile-shopping-page">
      <MobileModuleHeader title="Boodschappen" testId="mobile-shopping-header" />
      <main className="rz-mobile-inventory-content rz-mobile-shopping-content">
        <section className="rz-mobile-inventory-toolbar rz-mobile-shopping-toolbar" aria-label="Artikel toevoegen">
          <div className="rz-mobile-shopping-toolbar-title">Artikel toevoegen</div>

          <div className="rz-mobile-shopping-search-wrap">
            <label className="rz-mobile-inventory-field rz-mobile-inventory-search">
              <span className="rz-mobile-inventory-label">Zoek of typ een artikel</span>
              <input
                className="rz-input"
                type="search"
                value={catalogQuery}
                disabled={saving}
                onChange={(event) => updateCatalogQuery(event.target.value)}
                onKeyDown={handleManualAddKeyDown}
                placeholder="Zoek in de catalogus of voer zelf een naam in"
                aria-label="Artikel toevoegen"
                aria-controls="mobile-shopping-candidate-list"
                aria-expanded={candidateItems.length > 0}
                aria-busy={searching}
                autoComplete="off"
              />
            </label>
            {candidateItems.length > 0 ? (
              <div className="rz-mobile-shopping-candidate-overlay">
                <SearchCandidateList
                  items={candidateItems}
                  getKey={(item) => `${item.source_type}:${item.source_id}`}
                  getLabel={(item) => item.is_manual_add
                    ? item.label
                    : [
                        item.label,
                        item.gpc_brick_name ? `Brick: ${item.gpc_brick_name}` : '',
                        item.gpc_family_name ? `GPC-familie: ${item.gpc_family_name}` : '',
                        SOURCE_LABELS[item.source_type] || item.source_type,
                      ].filter(Boolean).join(' — ')}
                  onSelect={(_key, item) => addArticle(item.is_manual_add ? null : item)}
                  ariaLabel="Kandidaten voor artikel toevoegen"
                  dataTestId="mobile-shopping-candidate-list"
                />
              </div>
            ) : null}
          </div>

          <div className="rz-mobile-inventory-field">
            <span className="rz-mobile-inventory-label" id="mobile-shopping-search-mode-label">Zoekwijze</span>
            <Select
              value={searchMode}
              options={SHOPPING_SEARCH_MODE_OPTIONS}
              disabled={saving}
              onChange={updateSearchMode}
              ariaLabelledby="mobile-shopping-search-mode-label"
              ariaLabel="Zoekwijze specifiek of generiek"
              dataTestId="mobile-shopping-search-mode"
            />
          </div>

        </section>

        <section className="rz-mobile-shopping-summary-card" aria-label="Mijn boodschappen">
          <div>
            <div className="rz-mobile-shopping-summary-title">Mijn boodschappen</div>
            <div className="rz-mobile-shopping-summary-meta">
              {loading && !(list.items || []).length ? 'Boodschappen laden…' : `${Number(list.item_count || 0)} artikelen • ${toBuyItems.length} nog te kopen • ${cartItems.length} in winkelwagen`}
            </div>
          </div>
          <span className="rz-mobile-shopping-count" aria-label={`${toBuyItems.length} nog te kopen`}>{toBuyItems.length}</span>
        </section>


        {!error && !loading && (list.items || []).length === 0 ? <section className="rz-mobile-inventory-state"><strong>Nog geen artikelen bij Boodschappen.</strong></section> : null}

        {!error && (list.items || []).length > 0 ? (
          <div className="rz-mobile-shopping-groups" aria-busy={loading} style={{ pointerEvents: loading ? 'none' : undefined }}>
            <ArticleSelectionToolbar pageRows={[...toBuyPagination.pageItems, ...cartPagination.pageItems]} allRows={list.items || []} selection={selection} disabled={saving || loading} />
            <section className="rz-mobile-shopping-group" aria-label="Nog te kopen" data-testid="mobile-shopping-to-buy">
              <div className="rz-mobile-shopping-group-header">
                <div className="rz-mobile-shopping-group-title">Nog te kopen</div>
                <span>{toBuyItems.length}</span>
              </div>
              {toBuyItems.length ? (
                <div className="rz-mobile-inventory-list">
                  {toBuyPagination.pageItems.map(renderShoppingRow)}
                </div>
              ) : (
                <div className="rz-mobile-shopping-empty-section">Alles uit deze lijst zit in je winkelwagen.</div>
              )}
              <MobilePaginationControls {...toBuyPagination} ariaLabel="Paginering Nog te kopen" />
            </section>

            <section className="rz-mobile-shopping-group" aria-label="In winkelwagen" data-testid="mobile-shopping-cart">
              <div className="rz-mobile-shopping-group-header">
                <div className="rz-mobile-shopping-group-title">In winkelwagen</div>
                <span>{cartItems.length}</span>
              </div>
              {cartItems.length ? (
                <div className="rz-mobile-inventory-list">
                  {cartPagination.pageItems.map(renderShoppingRow)}
                </div>
              ) : null}
              <MobilePaginationControls {...cartPagination} ariaLabel="Paginering In winkelwagen" />
            </section>
            <div className="rz-mobile-shopping-complete rz-article-export-actions">
              <Button type="button" variant="secondary" disabled={saving || !(list.items || []).some(item => selection.selectedIds.includes(item.id))} onClick={() => downloadCsv({ filenamePrefix: 'inhuis-winkelen-selectie', rows: (list.items || []).filter(item => selection.selectedIds.includes(item.id)), columns: [{ label: 'Artikel', key: 'article_name' }, { label: 'Aantal', key: 'quantity' }, { label: 'Gekocht', getValue: item => item.checked ? 'Ja' : 'Nee' }, { label: 'Producttype', key: 'product_type_name' }, { label: 'Omvang', key: 'size' }, { label: 'Opmerking', key: 'note' }] })}>Exporteren</Button>
              <Button type="button" variant="primary" onClick={completeShopping} disabled={saving || Number(list.item_count || 0) === 0} data-testid="mobile-shopping-complete">
                Boodschappen afgerond
              </Button>
            </div>
          </div>
        ) : null}
      </main>
    </div>
  )
}
