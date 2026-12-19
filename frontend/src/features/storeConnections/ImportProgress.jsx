// Shared, accessible progress presentation for supported digital receipt imports.
// Totals are shown only when the provider has supplied a trustworthy count.
export default function ImportProgress({ store, phase, message, processed, total, counts, testId, counterLabel = 'verwerkt', counterUnit = 'bonnen', showPercent = false }) {
  if (!message && !phase) return null
  const hasTotal = Number.isSafeInteger(total) && total >= 0
  const hasProcessed = Number.isSafeInteger(processed) && processed >= 0
  const fraction = hasTotal && total > 0 && hasProcessed ? Math.min(1, processed / total) : null
  const active = ['waiting', 'fetching', 'validating', 'importing', 'queued'].includes(phase)
  const headings = {
    waiting: 'Wachten op verbinding',
    fetching: 'Bonnen ophalen',
    validating: 'Bonnen controleren',
    importing: 'Bonnen verwerken',
    queued: 'Veilig ontvangen, verwerking volgt',
    completed: 'Afgerond',
    partial: 'Deels geslaagd',
    failed: 'Mislukt',
  }
  return (
    <div className="rz-inline-feedback" role="status" aria-live="polite" data-testid={testId} style={{ display: 'grid', gap: 6 }}>
      <strong>{store} — {headings[phase] || 'Importstatus'}</strong>
      {hasTotal && hasProcessed ? (
        <div data-testid={testId + '-counter'}>{processed} van {total} {counterUnit} {counterLabel}{showPercent && fraction !== null ? ' (' + Math.round(fraction * 100) + '%)' : ''}</div>
      ) : hasProcessed ? (
        <div data-testid={testId + '-counter'}>{processed} {counterUnit} {counterLabel} (totaal nog onbekend)</div>
      ) : null}
      {active && fraction !== null ? (
        <progress value={processed} max={total} aria-label={store + ': ' + counterUnit + ' ' + counterLabel} style={{ width: '100%', accentColor: 'var(--color-ui-primary)' }} />
      ) : ['fetching', 'validating', 'importing', 'queued'].includes(phase) ? (
        <progress aria-label={store + ': bonnen ophalen'} style={{ width: '100%', accentColor: 'var(--color-ui-primary)' }} />
      ) : null}
      {message ? <div>{message}</div> : null}
      {counts ? (
        'queued' in counts
          ? <div>{counts.queued || 0} veilig ontvangen · {counts.failed || 0} mislukt</div>
          : <div>{counts.new || 0} nieuw · {counts.known || 0} bekend · {counts.refreshed || 0} bijgewerkt · {counts.failed || 0} mislukt</div>
      ) : null}
    </div>
  )
}
