import { useEffect, useState } from 'react'
import Button from '../../ui/Button'
import { fetchJson } from '../stores/storeImportShared.jsx'
import { historyCount } from './historicalImportStatusModel.js'
import { formatLastSync } from './storeConnectionsModel.js'

const AH_REASON_LABELS = Object.freeze({
  detail_request_failed: 'Bongegevens ontbreken',
  missing_article_lines: 'Geen herkenbare artikelregels',
  missing_total_amount: 'Bontotaal ontbreekt',
  receipt_not_recognized: 'Bon niet herkend',
  inactive_source: 'Bonbron niet beschikbaar',
  other_validation_failure: 'Bon voldoet niet aan controle',
  other_import_failure: 'Overige importfout',
  sync_unavailable: 'Winkelverbinding niet beschikbaar',
  sync_failed: 'Synchronisatie niet afgerond',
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
