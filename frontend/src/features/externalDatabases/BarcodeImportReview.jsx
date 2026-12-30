import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import AppShell from '../../app/AppShell'
import ScreenCard from '../../ui/ScreenCard'
import DataTable from '../../ui/DataTable'
import Button from '../../ui/Button'
import { fetchJsonWithAuth } from '../../lib/authSession'
import { useAppFeedback } from '../../ui/AppFeedbackProvider.jsx'
import './externalDatabases.css'
import { ARTICLE_ENRICHMENT_FORMAT } from './articleEnrichmentCsv.js'

const columns = [
  { key: 'select', label: '', width: 56 },
  { key: 'article', label: 'Artikel', width: 245, sortable: true, filterable: true },
  { key: 'retailer', label: 'Winkelketen', width: 150, sortable: true, filterable: true },
  { key: 'article_number', label: 'Bonartikelnummer', width: 155, sortable: true, filterable: true },
  { key: 'gtin', label: 'Barcode', width: 155, sortable: true, filterable: true },
  { key: 'product_name', label: 'Gevonden product', width: 235, sortable: true, filterable: true },
  { key: 'status', label: 'Status', width: 235, sortable: true, filterable: true },
]

async function readResponse(response) {
  const result = await response.json()
  if (!response.ok) {
    const detail = result.detail
    const error = new Error(typeof detail === 'string' ? detail
      : detail?.message || 'De import kon niet worden verwerkt.')
    if (detail?.code === 'off_identity_mismatch') error.offMismatch = detail
    if (detail?.code === 'enrichment_selection_changed') error.enrichmentChanges = detail.rows
    throw error
  }
  return result
}

async function requestImportPreview(csvText) {
  const response = await fetchJsonWithAuth('/api/catalog/ed2/barcode-import/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ csv_text: csvText }),
  })
  return readResponse(response)
}

async function submitApproval(payload) {
  const response = await fetchJsonWithAuth('/api/catalog/ed2/barcode-import/approve', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return readResponse(response)
}

function barcodeApprovalPayload(row) {
  return {
    receipt_item_id: row.receipt_item_id, retailer: row.retailer,
    article: row.article, article_number: row.article_number, gtin: row.gtin,
  }
}

export default function BarcodeImportReview() {
  const { showFeedback } = useAppFeedback()
  const [preview, setPreview] = useState(null)
  const [previewStale, setPreviewStale] = useState(false)
  const originalCsv = useRef("")
  const [removed, setRemoved] = useState([])
  const [approved, setApproved] = useState([])
  const [failures, setFailures] = useState({})
  const [foundProducts, setFoundProducts] = useState({})
  const [offNames, setOffNames] = useState({})
  const offLookupPending = useRef(new Set())
  const offLookupGeneration = useRef(0)
  const [selectedIds, setSelectedIds] = useState([])
  const [pageIds, setPageIds] = useState([])
  const [filteredIds, setFilteredIds] = useState([])
  const [filters, setFilters] = useState({})
  const [sort, setSort] = useState({ key: 'article', direction: 'asc' })
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const approvalProgressTimer = useRef(null)
  useEffect(() => () => {
    window.clearInterval(approvalProgressTimer.current)
    approvalProgressTimer.current = null
  }, [])

  const onPageRowsChange = useCallback((rows) => {
    const ids = rows.map((row) => row.line)
    setPageIds((previous) => previous.length === ids.length && previous.every((id, i) => id === ids[i]) ? previous : ids)
  }, [])
  const onFilteredRowsChange = useCallback((rows) => {
    const ids = rows.map((row) => row.line)
    setFilteredIds((previous) => previous.length === ids.length && previous.every((id, i) => id === ids[i]) ? previous : ids)
  }, [])

  // Enrich only the visible rows. The CSV never needs a product-name column,
  // and reading OFF must not persist or approve any product information.
  useEffect(() => {
    if (!preview?.items?.length || !pageIds.length || preview.format === ARTICLE_ENRICHMENT_FORMAT) return
    const visible = new Set(pageIds)
    const gtins = [...new Set(preview.items
      .filter((row) => visible.has(row.line) && /^[0-9]{8,14}$/.test(String(row.gtin || '')))
      .map((row) => row.gtin))]
      .filter((gtin) => !Object.prototype.hasOwnProperty.call(offNames, gtin)
        && !offLookupPending.current.has(gtin))
      .slice(0, 10)
    if (!gtins.length) return
    const generation = offLookupGeneration.current
    gtins.forEach((gtin) => offLookupPending.current.add(gtin))
    void (async () => {
      try {
        const response = await fetchJsonWithAuth('/api/catalog/ed2/barcode-import/off-names', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ gtins }),
        })
        const result = await readResponse(response)
        if (offLookupGeneration.current !== generation) return
        setOffNames((current) => {
          const next = { ...current }
          for (const entry of result.items || []) {
            if (gtins.includes(entry.gtin)) next[entry.gtin] = entry
          }
          // Avoid endlessly retrying malformed or missing response entries.
          for (const gtin of gtins) {
            if (!next[gtin]) next[gtin] = { status: 'unavailable', product_name: '' }
          }
          return next
        })
      } catch {
        if (offLookupGeneration.current === generation) {
          setOffNames((current) => Object.fromEntries([
            ...Object.entries(current),
            ...gtins.map((gtin) => [gtin, { status: 'unavailable', product_name: '' }]),
          ]))
        }
      } finally {
        if (offLookupGeneration.current === generation) {
          gtins.forEach((gtin) => offLookupPending.current.delete(gtin))
        }
      }
    })()
  }, [preview, pageIds, offNames])

  function offNameFor(row) {
    if (row.external_proposal) return row.external_proposal['Gevonden productnaam'] || 'Geen product voorgesteld'
    const entry = offNames[row.gtin]
    if (entry?.status === 'found') return entry.product_name
    if (foundProducts[row.line]) return foundProducts[row.line]
    if (entry?.status === 'not_found') return 'Niet gevonden in OFF'
    if (entry?.status === 'no_name') return 'Naam ontbreekt in OFF'
    if (entry?.status === 'unavailable') return 'OFF tijdelijk niet bereikbaar'
    return /^[0-9]{8,14}$/.test(String(row.gtin || '')) ? 'OFF opzoeken…' : 'Geen geldige barcode'
  }

  const items = useMemo(() => (preview?.items || [])
    .filter((row) => !removed.includes(row.line))
    .map((row) => ({
      ...row,
      product_name: offNameFor(row),
      preview_status: approved.includes(row.line) ? 'approved' : row.status,
      reason: approved.includes(row.line) ? 'In deze importsessie bevestigd; wordt niet opnieuw verwerkt.' : row.reason,
      status: approved.includes(row.line) ? 'Goedgekeurd'
        : failures[row.line] ? `Niet opgeslagen: ${failures[row.line]}`
          : row.status === 'manual_candidate' ? 'Kandidaat: individueel te bevestigen'
            : row.status === 'klaar' ? (row.requires_numberless_confirmation ? 'Handmatig te bevestigen' : 'Te beoordelen')
              : row.reason || 'Geblokkeerd',
    })), [preview, removed, approved, failures, foundProducts, offNames])
  // Geblokkeerde voorstellen mogen wel uit de importlijst worden verwijderd,
  // maar kunnen nooit ter goedkeuring worden aangeboden.
  const selectableIds = useMemo(() => new Set(items.filter((row) => (
    row.status !== 'Goedgekeurd'
  )).map((row) => row.line)), [items])
  const selectedRows = useMemo(() => items.filter((row) => (
    selectedIds.includes(row.line) && selectableIds.has(row.line)
  )), [items, selectedIds, selectableIds])
  const selectedCount = selectedRows.length
  const selectedOnPageCount = selectedRows.filter((row) => pageIds.includes(row.line)).length
  const selectedElsewhereCount = selectedCount - selectedOnPageCount
  const externalImport = preview?.format === ARTICLE_ENRICHMENT_FORMAT
  const approvableIds = items.filter((row) => row.preview_status === 'klaar' && row.status !== 'Goedgekeurd').map((row) => row.line)
  const candidateCount = items.filter((row) => row.preview_status === 'manual_candidate').length
  const selectedCandidate = externalImport && selectedCount === 1 && selectedRows[0].preview_status === 'manual_candidate'
    ? selectedRows[0] : null
  const canApproveSelection = selectedCount > 0 && (!externalImport || (!previewStale && selectedCount <= 100)) &&
    (Boolean(selectedCandidate) || selectedRows.every((row) => row.preview_status === 'klaar'))
  const selectionGuidance = !externalImport || !selectedCount || canApproveSelection ? '' :
    previewStale ? 'Actuele controle vereist.'
      : selectedRows.some((row) => row.preview_status === 'manual_candidate') ? 'Selecteer één kandidaat afzonderlijk.'
        : selectedRows.some((row) => row.preview_status !== 'klaar') ? 'Selectie bevat niet-goedkeurbare voorstellen; zie Status.'
          : 'Selecteer maximaal 100 goedkeurbare voorstellen.'
  const selectablePageIds = pageIds.filter((id) => selectableIds.has(id))
  const allPageSelected = selectablePageIds.length > 0 && selectablePageIds.every((id) => selectedIds.includes(id))
  const selectableFilteredIds = filteredIds.filter((id) => selectableIds.has(id))
  const allFilteredSelected = selectableFilteredIds.length > 0 && selectableFilteredIds.every((id) => selectedIds.includes(id))

  const tableColumns = useMemo(() => columns.map((column) => column.key === 'select' ? ({
    ...column,
    renderFilter: () => <input type="checkbox" aria-label="Alles op huidige pagina"
      checked={allPageSelected} disabled={busy || !selectablePageIds.length}
      onChange={() => setSelectedIds((current) => allPageSelected
        ? current.filter((id) => !selectablePageIds.includes(id))
        : [...new Set([...current, ...selectablePageIds])])} />,
  }) : column), [allPageSelected, busy, selectablePageIds])

  async function loadFile(event) {
    const file = event.target.files?.[0]
    setPreview(null)
    setPreviewStale(false)
    originalCsv.current = ""
    setRemoved([])
    setApproved([])
    setFailures({})
    setFoundProducts({})
    setOffNames({})
    setPageIds([])
    offLookupGeneration.current += 1
    offLookupPending.current.clear()
    setSelectedIds([])
    setFilters({})
    setPage(1)
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.csv') || file.size > 2000000) {
      showFeedback({ variant: 'error', title: 'Ongeldig importbestand',
        message: 'Kies een CSV-bestand met artikel, winkelketen, bonartikelnummer en Art./Barcode (maximaal 2 MB).' })
      return
    }
    setBusy(true)
    showFeedback({ variant: 'progress', title: 'Barcodes inlezen',
      message: 'Het importbestand wordt gecontroleerd.', dismissMode: 'blocked',
      key: 'barcode-import-loading', dedupeMs: 0 })
    try {
      const csvText = await file.text()
      const result = await requestImportPreview(csvText)
      originalCsv.current = csvText
      setPreview(result)
      showFeedback({ variant: 'success', title: 'Importbestand ingelezen',
        message: `${result.items.length} voorstellen ingelezen.`,
        detail: result.format === ARTICLE_ENRICHMENT_FORMAT
          ? `${result.ready} goedkeurbaar na broncontrole · ${result.manual_candidate || 0} kandidaten individueel te bevestigen · ${result.review_only} alleen beoordelen · ${result.blocked} geblokkeerd. Nog niets opgeslagen.`
          : `${result.ready} te beoordelen · ${result.blocked} geblokkeerd · ${result.skipped} overgeslagen.`,
        dedupeMs: 0 })
    } catch (err) {
      showFeedback({ variant: 'error', title: 'Importbestand niet ingelezen',
        message: err.message, dedupeMs: 0 })
    } finally {
      setBusy(false)
    }
  }

  function deleteSelected() {
    if (!selectedCount || busy) return
    const ids = selectedRows.map((row) => row.line)
    showFeedback({
      variant: 'warning',
      title: 'Importvoorstellen verwijderen',
      message: `${ids.length} geselecteerde voorstellen uit deze importlijst verwijderen?`,
      detail: 'Er worden geen artikelen, barcodes of andere gegevens uit de database verwijderd.',
      primaryActionLabel: 'Verwijderen',
      secondaryActionLabel: 'Annuleren',
      testId: 'barcode-import-delete-confirmation',
      onPrimaryAction: () => {
        setRemoved((current) => [...new Set([...current, ...ids])])
        setSelectedIds((current) => current.filter((id) => !ids.includes(id)))
      },
    })
  }

  function markApproved(ids) {
    setApproved((current) => [...new Set([...current, ...ids])])
    setSelectedIds((current) => current.filter((id) => !ids.includes(id)))
  }

  function offerOffMismatchOverride(rows, index = 0) {
    const row = rows[index]
    if (!row) return
    showFeedback({
      variant: 'warning',
      title: 'OFF-productgegevens wijken af',
      message: 'De OFF-productgegevens komen niet veilig overeen met dit bonartikel.',
      detail: [
        `Bonartikel: ${row.article} (artikelnummer ${row.article_number || 'onbekend'})`,
        `Voorgestelde barcode: ${row.gtin}`,
        `OFF gevonden product: ${row.offProduct?.product_name || 'Naam ontbreekt'}`,
        row.offProduct?.brand ? `Merk: ${row.offProduct.brand}` : '',
        row.offProduct?.quantity ? `Inhoud: ${row.offProduct.quantity}` : '',
        row.offProduct?.conflict_reason ? `Afwijking: ${row.offProduct.conflict_reason}` : '',
        'Bij Toch koppelen bevestig je als Superuser het OFF-product inclusief beschikbare gegevens, merk, inhoud en foto.',
      ].filter(Boolean).join(' · '),
      dismissMode: 'blocked',
      primaryActionLabel: 'Toch koppelen',
      secondaryActionLabel: 'Annuleren',
      testId: 'barcode-import-off-mismatch',
      onPrimaryAction: async () => {
        const result = await submitApproval({ ...barcodeApprovalPayload(row), allow_off_mismatch: true })
        if (!result.saved || result.source !== 'off' || !result.off_found) {
          throw new Error('De volledige OFF-productkoppeling is niet bevestigd.')
        }
        markApproved([row.line])
        setFailures((current) => {
          const next = { ...current }
          delete next[row.line]
          return next
        })
        if (index + 1 < rows.length) offerOffMismatchOverride(rows, index + 1)
        else showFeedback({ variant: 'success', title: 'Barcode opgeslagen',
          message: 'Barcode en beschikbare OFF-productgegevens gekoppeld aan het Catalogusartikel.', dedupeMs: 0 })
      },
      onSecondaryAction: () => {
        if (index + 1 < rows.length) offerOffMismatchOverride(rows, index + 1)
      },
    })
  }

  async function approveSelected(ids) {
    setBusy(true)
    const started = Date.now()
    let completed = 0
    let currentRow = ''
    let succeeded = 0
    let failed = 0
    const mismatches = []
    const showProgress = () => {
      const elapsed = Math.max(0, Math.floor((Date.now() - started) / 1000))
      const time = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, '0')}`
      showFeedback({ variant: 'progress', title: 'Barcodes verwerken',
        message: `${completed}/${ids.length} verwerkt · ${time} verstreken`,
        detail: [currentRow ? `Bezig met: ${currentRow}` : '',
          `${succeeded} opgeslagen · ${failed} niet opgeslagen · ${mismatches.length} te beoordelen · ${ids.length - completed} resterend`].filter(Boolean).join(' · '),
        progress: Math.round(100 * completed / ids.length),
        dismissMode: 'blocked', key: 'barcode-import-processing', dedupeMs: 0 })
    }
    showProgress()
    approvalProgressTimer.current = window.setInterval(showProgress, 1000)
    try {
      for (const id of ids) {
        const row = selectedRows.find((item) => item.line === id)
        if (!row) {
          completed += 1
          failed += 1
          continue
        }
        currentRow = row.article
        showProgress()
        try {
          const result = await submitApproval(barcodeApprovalPayload(row))
          if (!result.saved) throw new Error('De barcode is niet opgeslagen.')
          markApproved([id])
          succeeded += 1
        } catch (err) {
          if (err.offMismatch) {
            const detail = err.offMismatch
            if (detail.gtin !== row.gtin) {
              setFailures((current) => ({ ...current, [id]: 'OFF gaf een andere barcode terug.' }))
              failed += 1
              continue
            }
            setFoundProducts((current) => ({ ...current, [id]: detail.product_name || '' }))
            mismatches.push({ ...row, offProduct: detail })
          } else {
            setFailures((current) => ({ ...current, [id]: err.message }))
            failed += 1
          }
        } finally {
          completed += 1
        }
      }
    } finally {
      window.clearInterval(approvalProgressTimer.current)
      approvalProgressTimer.current = null
      setBusy(false)
    }
    if (mismatches.length) {
      offerOffMismatchOverride(mismatches)
      return
    }
    showFeedback({
      variant: failed ? 'warning' : 'success',
      title: 'Importresultaat',
      message: `${succeeded} barcodes opgeslagen, ${failed} niet opgeslagen.`,
      detail: failed ? 'Mislukte regels blijven in de tabel staan met hun foutmelding.' : '',
    })
  }

  // A file's source snapshot is immutable. Re-read the same CSV through the
  // existing read-only preview authority; never re-export or replay writes.
  async function refreshEnrichmentPreview(csvText) {
    setPreviewStale(true)
    setSelectedIds([])
    const result = await requestImportPreview(csvText)
    const previousLines = new Set(preview.items.map((row) => row.line))
    if (result.format !== ARTICLE_ENRICHMENT_FORMAT || !Array.isArray(result.items) ||
        result.total !== preview.total || result.items.length !== previousLines.size ||
        new Set(result.items.map((row) => row.line)).size !== previousLines.size ||
        !result.items.every((row) => previousLines.has(row.line))) {
      throw new Error('De actuele controle komt niet overeen met het importbestand.')
    }
    setPreview(result)
    setPreviewStale(false)
    return result
  }

  async function retryEnrichmentPreview() {
    if (busy) return
    setBusy(true)
    showFeedback({ variant: 'progress', title: 'Importvoorstellen controleren',
      message: 'De resterende voorstellen worden opnieuw gelezen.', dismissMode: 'blocked',
      key: 'barcode-import-loading', dedupeMs: 0 })
    try {
      await refreshEnrichmentPreview(originalCsv.current)
      showFeedback({ variant: 'success', title: 'Importvoorstellen bijgewerkt',
        message: 'Selecteer de actuele goedkeurbare voorstellen. Eerdere goedkeuringen zijn behouden.', dedupeMs: 0 })
    } catch (err) {
      showFeedback({ variant: 'error', title: 'Actuele controle niet beschikbaar',
        message: err.message, detail: 'Goedkeuren blijft geblokkeerd totdat de controle slaagt.', dedupeMs: 0 })
    } finally {
      setBusy(false)
    }
  }

  async function approveEnrichment(ids, csvText, confirmNumberlessIdentity = false, confirmCandidateIdentity = false) {
    setBusy(true)
    setPreviewStale(true)
    showFeedback({ variant: 'progress', title: 'Artikelverrijking verwerken',
      message: `${ids.length} gecontroleerde voorstellen worden gezamenlijk verwerkt.`,
      dismissMode: 'blocked', key: 'barcode-import-processing', dedupeMs: 0 })
    let result
    let approvalError
    try {
      const response = await submitApproval({
        export_format: ARTICLE_ENRICHMENT_FORMAT, csv_text: csvText, lines: ids, confirm_evidence: true,
        ...(confirmNumberlessIdentity ? { confirm_numberless_identity: true } : {}),
        ...(confirmCandidateIdentity ? { confirm_candidate_identity: true } : {}),
      })
      if (!response.saved || response.processed !== ids.length || response.items?.length !== ids.length ||
          !ids.every((id) => response.items.some((item) => item.line === id))) {
        throw new Error('De verwerking kon niet worden bevestigd.')
      }
      result = response
      markApproved(ids)
    } catch (err) {
      approvalError = err
    }
    try {
      await refreshEnrichmentPreview(csvText)
      if (approvalError) {
        const changes = Array.isArray(approvalError.enrichmentChanges) ? approvalError.enrichmentChanges : []
        const detail = changes.slice(0, 5).map((row) =>
          `${row.article || 'Artikel'} (regel ${row.line}): ${row.reason}`)
        if (changes.length > 5) detail.push(`Nog ${changes.length - 5} gewijzigde voorstellen; zie de statuskolom.`)
        detail.push('De lijst is opnieuw gecontroleerd. Selecteer de actuele goedkeurbare voorstellen; er is niets automatisch opnieuw verwerkt.')
        showFeedback({ variant: 'error', title: 'Verwerking niet bevestigd',
          message: approvalError.message, detail: detail.join(' · '), dedupeMs: 0 })
      } else {
        showFeedback({ variant: 'success', title: 'Artikelverrijking verwerkt',
          message: `${result.processed} artikelidentiteiten bevestigd · ${result.catalog_products_created} nieuwe Catalogusproducten.`,
          detail: 'Bestaande productgegevens zijn niet overschreven. De resterende voorstellen zijn opnieuw gecontroleerd.', dedupeMs: 0 })
      }
    } catch (err) {
      // Keep confirmed approvals even when the subsequent read fails. Never
      // enable approval again using an old preview or automatically replay a write.
      showFeedback({ variant: result ? 'warning' : 'error', title: 'Actuele controle niet beschikbaar',
        message: result ? `${result.processed} artikelidentiteiten bevestigd; de resterende voorstellen konden niet opnieuw worden gecontroleerd.`
          : approvalError?.message || 'De verwerking kon niet worden bevestigd.',
        detail: `${err.message} · Eerdere bevestigde goedkeuringen zijn behouden. Kies Opnieuw controleren voordat je verdergaat.`, dedupeMs: 0 })
    } finally {
      setBusy(false)
    }
  }

  function confirmApproval() {
    if (!canApproveSelection || busy) return
    const ids = selectedRows.map((row) => row.line)
    if (!externalImport) {
      void approveSelected(ids)
      return
    }
    const csvText = originalCsv.current
    const numberlessCount = selectedRows.filter((row) => row.requires_numberless_confirmation).length
    const numberedCount = ids.length - numberlessCount - Number(Boolean(selectedCandidate))
    const candidateProposal = selectedCandidate?.external_proposal
    showFeedback({
      variant: 'warning', title: selectedCandidate ? 'Kandidaat individueel bevestigen' : 'Externe bronbewijzen goedkeuren',
      message: selectedCandidate ? `Bevestig je ${selectedCandidate.article} als ${selectedCandidate.product_name}?`
        : `${ids.length} geselecteerde artikelidentiteiten definitief bevestigen?`,
      detail: [
        selectedCandidate ? [
          `Winkel: ${selectedCandidate.retailer} · Bonartikelnummer: ${selectedCandidate.article_number} · Barcode: ${selectedCandidate.gtin}`,
          [candidateProposal?.Merk, candidateProposal?.Variant, candidateProposal?.Verpakking].filter(Boolean).join(' · '),
          `Bron: ${candidateProposal?.['Bron-URL'] || ''}`,
          'Ik heb zelf de bron, het exacte winkelartikelnummer, de productvariant, verpakking en barcode gecontroleerd. De externe kandidaat is op zichzelf geen bewezen koppeling.',
        ].filter(Boolean).join(' · ') : '',
        numberedCount ? 'Ik heb de bron, het exacte winkelartikelnummer en de barcode van elk geselecteerd artikel met bonartikelnummer gecontroleerd.' : '',
        numberlessCount ? `Voor ${numberlessCount} artikel(en) zonder bonartikelnummer bevestig ik handmatig dat de winkel, exacte bonomschrijving, productvariant, verpakking en barcode bij de oorspronkelijke aankoop horen. De externe kandidaat is op zichzelf geen bewezen koppeling.` : '',
        'De bevestiging en bronverantwoording worden centraal opgeslagen; bestaande gegevens worden niet overschreven.',
      ].filter(Boolean).join(' '),
      primaryActionLabel: selectedCandidate ? 'Kandidaat bevestigen en verwerken' : 'Goedkeuren en verwerken',
      secondaryActionLabel: 'Annuleren',
      testId: 'barcode-import-enrichment-confirmation',
      onPrimaryAction: () => approveEnrichment(ids, csvText, numberlessCount > 0, Boolean(selectedCandidate)),
    })
  }

  return <AppShell title="Barcodes importeren" showExit={false}>
    <ScreenCard fullWidth>
      <div className="rz-barcode-import-page">
        <h2>Barcodes importeren</h2>
        <p>Importeer een CSV met Artikel, Winkelketen, Bonartikelnummer en Art./Barcode. Bonartikelnummer mag leeg zijn:
          InHuis gebruikt dan uitsluitend een unieke combinatie van winkelketen en exacte bonomschrijving.
          Een kolom Aanvulstatus mag ook. Afgeleide codes uit bonartikelnummers worden ter controle getoond maar niet opgeslagen.
          Goedkeuren slaat alleen toegestane geselecteerde barcodes op; Verwijderen verwijdert alleen voorstellen uit deze lijst.
          Bij een artikelverrijkingsbestand van ChatGPT controleer je de bron en barcode.
          Een genummerde kandidaat bevestig je afzonderlijk na eigen bron- en variantcontrole.
          Zonder bonartikelnummer bevestig je ook de exacte bonomschrijving en oorspronkelijke productvariant. Inlezen wijzigt geen artikelen.</p>
        <label className="rz-input-field">
          <span className="rz-label">CSV-bestand</span>
          <input type="file" className="rz-input" accept=".csv,text/csv"
            onChange={loadFile} disabled={busy} />
        </label>
        {preview ? <>
          {preview.format === ARTICLE_ENRICHMENT_FORMAT ? <p role="status">
            Ingelezen: {preview.total} · Overgeslagen: {preview.skipped} · In importlijst: {items.length} ·
            {previewStale ? 'Actuele controle vereist · ' : <>
              Goedkeurbaar na broncontrole: {approvableIds.length} · Kandidaten individueel te bevestigen: {candidateCount} · Alleen beoordelen: {items.filter((row) => row.preview_status === 'review_only').length} ·
              Geblokkeerd: {items.filter((row) => row.preview_status === 'geblokkeerd').length} · </>}
            Goedgekeurd: {approved.length}</p> : <p role="status">Ingelezen: {preview.total} · Overgeslagen: {preview.skipped} ·
            In importlijst: {items.length} · Geblokkeerd: {items.filter((row) => row.status !== 'Te beoordelen'
              && row.status !== 'Goedgekeurd' && !row.status.startsWith('Niet opgeslagen:')).length} ·
            Goedgekeurd: {approved.length}</p>}
          <div className="rz-mobile-table-select-row">
            {externalImport && previewStale ? <Button type="button" variant="secondary"
              disabled={busy} onClick={retryEnrichmentPreview}>Opnieuw controleren</Button> : null}
            {externalImport && !previewStale && approvableIds.length > 0 ? <Button type="button" variant="secondary"
              disabled={busy} onClick={() => setSelectedIds(approvableIds.slice(0, 100))}>
              Selecteer {approvableIds.length > 100 ? '100' : 'alle'} goedkeurbare voorstellen
            </Button> : null}

            <label><input type="checkbox" aria-label="Alle gefilterde importvoorstellen selecteren"
              checked={allFilteredSelected} disabled={busy || !selectableFilteredIds.length}
              onChange={() => setSelectedIds((current) => allFilteredSelected
                ? current.filter((id) => !selectableFilteredIds.includes(id))
                : [...new Set([...current, ...selectableFilteredIds])])} />
              Alle artikelen op alle pagina’s</label>
          </div>
          <DataTable
            columns={tableColumns}
            data={items}
            getRowKey={(row) => row.line}
            dataTestId="barcode-import-review-table"
            filterState={filters}
            onFilterChange={(key, value) => { setFilters((current) => ({ ...current, [key]: value })); setPage(1) }}
            sortState={sort}
            onSortChange={(next) => { setSort(next); setPage(1) }}
            pageState={page}
            onPageChange={setPage}
            onPageRowsChange={onPageRowsChange}
            onFilteredRowsChange={onFilteredRowsChange}
            emptyMessage="Geen barcodevoorstellen voor deze filters."
            renderRow={(row) => <tr key={row.line}>
              <td><input type="checkbox" aria-label={`Selecteer ${row.article} (regel ${row.line})`}
                checked={selectedIds.includes(row.line)}
                disabled={busy || !selectableIds.has(row.line)}
                onChange={() => setSelectedIds((current) => current.includes(row.line)
                  ? current.filter((id) => id !== row.line) : [...current, row.line])} /></td>
              <td>{row.article}</td>
              <td>{row.retailer}</td>
              <td>{row.article_number}</td>
              <td>{row.gtin}</td>
              <td title={offNames[row.gtin]?.status === 'found' ? [row.product_name,
                offNames[row.gtin]?.brand, offNames[row.gtin]?.quantity].filter(Boolean).join(' · ') : row.product_name}>
                {row.product_name}
                {row.external_proposal ? <div>
                  <small>{[row.external_proposal.Merk, row.external_proposal.Variant, row.external_proposal.Verpakking].filter(Boolean).join(' · ')}</small>
                  <div><small>Bewijsstatus (extern): {row.external_proposal.Bewijsstatus || 'Onbekend'}</small></div>
                  {row.external_proposal['Voorgestelde Catalogusreferentie'] ? <div><small>Catalogusvoorstel: {row.external_proposal['Voorgestelde Catalogusreferentie']}</small></div> : null}
                  {row.external_proposal['Bron-URL'] || row.external_proposal.Onderbouwing ? <details style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
                    <summary>Bron en bewijs</summary>
                    <div><small>Bron: {row.external_proposal['Bron-URL']}</small></div>
                    <div><small>{row.external_proposal.Onderbouwing}</small></div>
                  </details> : null}
                </div> : null}
              </td>
              <td title={[
                row.reason,
                row.existing_catalog_product ? `Catalogusproduct: ${row.existing_catalog_product}` : '',
                row.existing_catalog_gtin ? `Catalogusbarcode: ${row.existing_catalog_gtin}` : '',
                row.existing_manual_gtin ? `Handmatige barcode: ${row.existing_manual_gtin}` : '',
              ].filter(Boolean).join(' · ')}>
                <span style={row.external_proposal ? { whiteSpace: 'normal', overflowWrap: 'anywhere' } : undefined}>{row.status}</span>
                {row.existing_catalog_product && row.status !== 'Te beoordelen'
                  ? <div><small>Catalogus: {row.existing_catalog_product}</small></div> : null}
                {row.has_barcode_conflict ? <div>
                  <small>Catalogus: {row.existing_catalog_gtin || 'geen barcode'}</small>
                  <div><small>Handmatig: {row.existing_manual_gtin || 'geen barcode'}</small></div>
                </div> : null}
              </td>
            </tr>}
          />
          <div className="rz-mobile-table-bulk-actions rz-external-ed2-bulk-actions">
            <span data-testid="barcode-import-selection-count">Op deze pagina geselecteerd: {selectedOnPageCount} ·
              Elders geselecteerd: {selectedElsewhereCount} · Totaal: {selectedCount}
              {selectionGuidance ? ` · ${selectionGuidance}` : ''}</span>
            <Button type="button" variant="secondary" disabled={!selectedCount || busy}
              onClick={deleteSelected}>Verwijderen</Button>
            <Button type="button" disabled={!canApproveSelection || busy}
              onClick={confirmApproval}>Goedkeuren</Button>
          </div>
        </> : null}
      </div>
    </ScreenCard>
  </AppShell>
}
