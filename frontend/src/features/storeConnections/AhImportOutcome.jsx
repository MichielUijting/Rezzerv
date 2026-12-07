import { useEffect, useState } from 'react'
import Button from '../../ui/Button'
import { fetchJson } from '../stores/storeImportShared.jsx'
import { historyCount } from './historicalImportStatusModel.js'
import { formatLastSync } from './storeConnectionsModel.js'

export const AH_REASON_LABELS = Object.freeze({
  detail_request_failed: 'Bongegevens ontbreken',
  missing_article_lines: 'Geen herkenbare artikelregels',
  missing_total_amount: 'Bontotaal ontbreekt',
  receipt_not_recognized: 'Bon niet herkend',
  inactive_source: 'Bonbron niet beschikbaar',
  other_validation_failure: 'Bon voldoet niet aan controle',
  other_import_failure: 'Overige importfout',
  sync_unavailable: 'Winkelverbinding niet beschikbaar',
  sync_failed: 'Synchronisatie niet afgerond',
  ah_member_identity_conflict: 'Afwijkende persoonlijke AH-identiteit',
  ah_receipt_identity_conflict: 'Afwijkend AH-bonnummer',
  ah_existing_identity_review: 'Bestaande bonidentiteit vereist controle',
  ah_pdf_unavailable: 'Originele AH-PDF ontbreekt',
  ah_pdf_storage_failed: 'Originele AH-PDF niet veilig opgeslagen',
  ah_pdf_total_conflict: 'Bontotaal wijkt af van originele AH-PDF',
  ah_pdf_source_conflict: 'AH-PDF en API-bron spreken elkaar tegen',
  ah_pdf_unverifiable: 'AH-PDF niet betrouwbaar genoeg om te verwerken',
})
export const AH_SOURCE_DIAGNOSTIC_LABELS = Object.freeze({
  basic_query_has_products: 'Beperkte AH-aanvraag bevat artikelen',
  basic_query_no_products: 'Ook beperkte AH-aanvraag bevat geen artikelen',
  basic_query_unavailable: 'Beperkte AH-aanvraag niet beschikbaar',
  basic_query_identity_conflict: 'Beperkte aanvraag heeft afwijkende identiteit',
  missing_products_pdf_available: 'Originele PDF ontvangen bij ontbrekende artikelen (niet verwerkt)',
  missing_products_pdf_unavailable: 'Originele PDF niet ontvangen bij ontbrekende artikelen',
  ah_pdf_fallback_review_required: 'Artikelregels uit de originele AH-PDF vragen controle; geen automatische voorraad',
})

export default function AhImportOutcome({ refreshKey, testId = 'ah-import-outcome', showEmpty = false }) {
  const [state, setState] = useState({ result: null, error: false, loading: true })
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let cancelled = false
    setState(previous => ({ ...previous, loading: true }))
    fetchJson('/api/receipts/retailers/ah/import-outcome').then(value => {
      if (!cancelled) setState({ result: value?.result || null, error: false, loading: false })
    }).catch(() => {
      if (!cancelled) setState(previous => ({ ...previous, error: true, loading: false }))
    })
    return () => { cancelled = true }
  }, [refreshKey, revision])
  const result = state.result
  return (
    <div style={{ display: 'grid', rowGap: '4px' }} aria-live="polite">
      {showEmpty ? <strong>Laatste vastgelegde AH-import</strong> : null}
      {state.loading && showEmpty ? <span>Importresultaat ophalen…</span> : null}
      {state.error ? <span role="status">Het AH-importresultaat kon niet worden opgehaald. {result ? 'Hieronder staat het laatst bekende resultaat.' : ''}</span> : null}
      {!state.loading && !state.error && !result && showEmpty ? <span>Nog geen importresultaat vastgelegd.</span> : null}
      {result ? (
        <div data-testid={testId} style={{ display: 'grid', rowGap: '4px' }}>
                  <span>Laatste AH-import met resultaat: {formatLastSync(result.checked_at)};
                    {' '}{result.status === 'completed' ? 'afgerond'
                      : result.status === 'partial' ? 'gedeeltelijk gelukt' : 'mislukt'}.
                    {' '}Nieuwe bonnen: {historyCount(result.receipts_new)};
                    {' '}verwerkt: {historyCount(result.receipts_processed)};
                    {' '}mislukt: {historyCount(result.receipts_failed)}.</span>
                  {result.source_pdf ? (
                    <span data-testid={testId === "historical-import-ah-outcome" ? "historical-import-ah-pdf-outcome" : testId + "-pdf"}>
                      Originele AH-PDF bij deze import: opgeslagen {historyCount(result.source_pdf.stored)};
                      {' '}niet ontvangen {historyCount(result.source_pdf.unavailable)};
                      {' '}opslag niet bevestigd {historyCount(result.source_pdf.storage_failed)}.
                      {' '}Een ontbrekende PDF betekent niet dat de aankoop ontbreekt.
                    </span>
                  ) : null}
                  {result.source_pdf_backfill ? (
                    <span data-testid={testId + "-pdf-backfill"}>
                      Aanvulling bestaande AH-bonnen: opgeslagen {historyCount(result.source_pdf_backfill.stored)};
                      {' '}niet ontvangen {historyCount(result.source_pdf_backfill.unavailable)};
                      {' '}opslag niet bevestigd {historyCount(result.source_pdf_backfill.storage_failed)}.
                    </span>
                  ) : null}
                  {result.source_diagnostics?.length > 0 ? (
                    <span>Aanvullende broncontrole (aantallen kunnen overlappen): {result.source_diagnostics.map(item =>
                      (AH_SOURCE_DIAGNOSTIC_LABELS[item.code] || 'Overige broncontrole') +
                        ' (' + historyCount(item.count) + ')').join('; ')}.</span>
                  ) : null}
                  {result.reasons?.length > 0 ? (
                    <span>Blijvend vastgelegde foutcategorieën: {result.reasons.map(item =>
                      (AH_REASON_LABELS[item.code] || AH_REASON_LABELS.other_import_failure) +
                        ' (' + historyCount(item.count) + ')').join('; ')}.</span>
                  ) : null}
                </div>
      ) : null}
      {showEmpty ? <div><Button type="button" variant="secondary" disabled={state.loading}
        onClick={() => setRevision(value => value + 1)}>Vernieuwen</Button></div> : null}
    </div>
  )
}
