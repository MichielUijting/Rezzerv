import { useEffect, useRef } from 'react'
import Button from '../../ui/Button'

const evidenceLabels = {
  bewezen: 'Bewezen volgens externe bron',
  kandidaat: 'Kandidaat (nog niet bevestigd)',
  conflict: 'Tegenstrijdig bronbewijs',
  niet_gevonden: 'Geen betrouwbaar bewijs gevonden',
}

// Presentation only: a claim in a CSV is never a new barcode proposal.
// The preview and central approval endpoint remain the only authorities.
function evidenceExcerpt(note) {
  const parts = String(note || '').trim().split(/(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ])/u)
  return parts.filter(Boolean).slice(0, 3)
}

function readableSource(value) {
  try {
    const url = new URL(value)
    if (!['http:', 'https:'].includes(url.protocol) || !url.hostname ||
        url.username || url.password || /\s/.test(value)) return null
    return url
  } catch {
    return null
  }
}

export function importRowStatus(row) {
  if (row.status === 'al_gekoppeld') return 'Al gekoppeld'
  if (row.status === 'geblokkeerd') return 'Geblokkeerd'
  if (row.status === 'conflict') return 'Barcodeconflict'
  if (!row.external_proposal) return row.reason || 'Geblokkeerd'
  if (row.status === 'review_only') {
    if (row.external_proposal.Bewijsstatus === 'conflict') return 'Bronconflict'
    if (row.external_proposal.Bewijsstatus === 'niet_gevonden') return 'Niet gevonden'
    return 'Alleen beoordelen'
  }
  return row.reason || 'Geblokkeerd'
}

function resolutionFor(row, canSelect, stale) {
  if (row.preview_status === 'approved' || row.preview_status === 'al_gekoppeld') return {
    message: 'Dit artikel is al gekoppeld of bevestigd. Je hoeft het niet opnieuw te verwerken.',
    steps: ['Laat de bestaande koppeling intact. Alleen bij een aantoonbare fout onderzoek je die via Artikelbeheer.'],
  }
  if (stale) return {
    message: 'De importlijst moet opnieuw worden gecontroleerd.',
    steps: ['Ga terug naar de lijst en kies Opnieuw controleren. Bevestig niets zolang de actuele controle ontbreekt.'],
  }
  if (canSelect) return {
    message: row.preview_status === 'manual_candidate' || row.requires_numberless_confirmation
      ? 'Bevestig dit voorstel alleen nadat je zelf hebt vastgesteld dat het de oorspronkelijke aankoop betreft.'
      : 'Je kunt dit voorstel na controle van het bronbewijs goedkeuren.',
    steps: [
      'Vergelijk winkel, bonartikelnummer (indien aanwezig), product, variant, verpakking en barcode met de bron of de originele verpakking.',
      'Klopt alles? Selecteer dit voorstel afzonderlijk en gebruik de bestaande actie Goedkeuren. Klopt iets niet, laat het voorstel staan of verwijder het uit deze importlijst.',
    ],
  }
  if (row.preview_status === 'review_only' && row.external_proposal?.Bewijsstatus === 'conflict') return {
    message: 'Er is tegenstrijdig bewijs. Goedkeuren is niet mogelijk; er is niets opgeslagen.',
    steps: [
      'Controleer de bron: komen bonartikelnummer, barcode, merk, variant en verkoopverpakking overeen?',
      'Zelfde product? Controleer de genoemde bestaande artikelen in Catalogus en Identificeren. Behoud de juiste bestaande identiteit en laat een nieuwe export verrijken.',
      'Verschillend product of verkeerde barcode? Onderzoek en corrigeer de identiteit via Artikelbeheer; voeg geen verschillende producten samen. Exporteer en importeer daarna opnieuw.',
      'Nog onzeker? Laat het voorstel staan of verwijder alleen het importvoorstel, niet het Catalogusproduct.',
    ],
  }
  if (row.preview_status === 'review_only' && row.external_proposal?.Bewijsstatus === 'niet_gevonden') return {
    message: 'Er is nog geen betrouwbare productidentiteit gevonden. Goedkeuren is niet mogelijk.',
    steps: [
      'Zoek de exacte winkelartikelcode of controleer de originele verpakking op een productbarcode.',
      'Is er nieuw bewijs? Exporteer het artikel opnieuw en laat de broninformatie aanvullen. Zonder bewijs laat je de koppeling open.',
    ],
  }
  if (row.preview_status === 'geblokkeerd' || row.preview_status === 'conflict') return {
    message: 'Inhuis blokkeert opslag om de bestaande of onzekere artikelidentiteit te beschermen.',
    steps: [
      'Controleer hieronder de reden van de blokkade en de eventueel bestaande productgegevens.',
      'Controleer de actuele identiteit in Identificeren en Catalogus. Corrigeer aantoonbare fouten uitsluitend via de daarvoor bestemde bestaande functies.',
      'Maak daarna een nieuwe export en importeer alleen het opnieuw gecontroleerde voorstel. Forceer geen vervanging van bestaande gegevens.',
    ],
  }
  return {
    message: 'Dit voorstel kan alleen worden beoordeeld; het voldoet nog niet aan de voorwaarden voor goedkeuren.',
    steps: ['Controleer de exacte productidentiteit en bron. Laat het voorstel opnieuw verrijken als je voldoende bewijs hebt; zonder bewijs blijft de koppeling open.'],
  }
}

/** Detailpresentation with existing modal/card, button and feedback patterns. */
export default function BarcodeImportDetail({ row, offProduct, onClose, onSelect, onRemove, canSelect, canRemove, stale, busy }) {
  const dialogRef = useRef(null)
  const closeRef = useRef(null)
  useEffect(() => {
    closeRef.current?.focus()
  }, [])
  const proposal = row.external_proposal
  const note = proposal?.Onderbouwing || ''
  const source = proposal?.['Bron-URL'] || row.source || ''
  const url = readableSource(source)
  const guidance = resolutionFor(row, canSelect, stale)
  const excerpts = evidenceExcerpt(note)

  function handleKeyDown(event) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
    }
    if (event.key !== 'Tab') return
    const focusable = [...(dialogRef.current?.querySelectorAll('a[href], button:not([disabled]), summary') || [])]
      .filter((element) => element.getClientRects().length > 0)
    if (!focusable.length) return
    if (event.shiftKey && document.activeElement === focusable[0]) {
      event.preventDefault()
      focusable.at(-1).focus()
    } else if (!event.shiftKey && document.activeElement === focusable.at(-1)) {
      event.preventDefault()
      focusable[0].focus()
    }
  }

  return <div className="rz-modal-backdrop" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onClose()
  }}>
    <section ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="barcode-import-detail-title"
      data-testid="barcode-import-detail" className="rz-modal-card rz-barcode-import-detail"
      onKeyDown={handleKeyDown}>
      <div className="rz-barcode-import-heading">
        <h2 className="rz-modal-title" id="barcode-import-detail-title">{row.article}</h2>
        <button ref={closeRef} type="button" className="rz-modal-close" aria-label="Sluiten" onClick={onClose}>×</button>
      </div>
      <dl className="rz-barcode-import-detail-facts">
        <dt>Winkelketen</dt><dd>{row.retailer || 'Onbekend'}</dd>
        <dt>Bonartikelnummer</dt><dd>{row.article_number || 'Ontbreekt'}</dd>
        <dt>Status in Inhuis</dt><dd>{row.status}</dd>
        <dt>Gevonden product</dt><dd>{row.product_name || 'Niet gevonden'}</dd>
        {proposal && <>
          <dt>Merk / variant / verpakking</dt><dd>{[proposal.Merk, proposal.Variant, proposal.Verpakking].filter(Boolean).join(' · ') || 'Onbekend'}</dd>
          <dt>Extern bewijs</dt><dd>{evidenceLabels[proposal.Bewijsstatus] || 'Onbekend'}</dd>
          {proposal['Voorgestelde Catalogusreferentie'] && <>
            <dt>Voorgestelde Catalogusreferentie</dt><dd>{proposal['Voorgestelde Catalogusreferentie']}</dd>
          </>}
        </>}
        {!proposal && offProduct?.status === 'found' && <>
          <dt>Merk / verpakking (OFF)</dt><dd>{[offProduct.brand, offProduct.quantity].filter(Boolean).join(' · ') || 'Onbekend'}</dd>
        </>}
        <dt>Voorgestelde barcode</dt><dd>{row.gtin || 'Geen barcode voorgesteld'}</dd>
        {(row.existing_catalog_product || row.existing_catalog_gtin || row.existing_manual_gtin) && <>
          <dt>Bestaand Catalogusproduct</dt><dd>{row.existing_catalog_product || 'Onbekend'}</dd>
          <dt>Bestaande Catalogusbarcode</dt><dd>{row.existing_catalog_gtin || 'Geen'}</dd>
          <dt>Bestaande handmatige barcode</dt><dd>{row.existing_manual_gtin || 'Geen'}</dd>
        </>}
      </dl>
      <section>
        <h3>Wat is er aan de hand?</h3>
        <p>{guidance.message}</p>
        {row.reason && row.reason !== guidance.message && <p className="rz-external-databases-muted">{row.reason}</p>}
      </section>
      <section>
        <h3>Bron en bewijs</h3>
        {source ? <p>{url
          ? <a href={url.href} target="_blank" rel="noopener noreferrer">Bron openen ({url.hostname}, nieuw tabblad)</a>
          : <span>Bronvermelding: {source}</span>}</p> : <p>Geen bron vermeld.</p>}
        {excerpts.length > 0 && <>
          <p>Wat de externe bronverantwoording vermeldt (nog geen nieuwe koppeling):</p>
          <ul>{excerpts.map((part, index) => <li key={index}>{part}</li>)}</ul>
          <details>
            <summary>Volledige bronverantwoording</summary>
            {source && <p>Bron-URL: {source}</p>}
            <p className="rz-barcode-import-evidence-text">{note}</p>
          </details>
        </>}
        {!note && proposal && <p>Geen onderbouwing bijgeleverd.</p>}
      </section>
      <section>
        <h3>Wat kun je doen?</h3>
        <ol>{guidance.steps.map((step) => <li key={step}>{step}</li>)}</ol>
        {!canSelect && row.preview_status !== 'approved' && <>
          <div className="rz-external-databases-actions">
            <a href="/catalogus" target="_blank" rel="noopener noreferrer">Catalogus openen (nieuw tabblad)</a>
            <a href="/externe-databases-2" target="_blank" rel="noopener noreferrer">Identificeren openen (nieuw tabblad)</a>
          </div>
        </>}
      </section>
      <div className="rz-modal-actions">
        {canRemove && <Button type="button" variant="secondary" disabled={busy} onClick={onRemove}>Verwijderen uit importlijst</Button>}
        <Button type="button" variant="secondary" onClick={onClose}>Terug naar lijst</Button>
        {canSelect && <Button type="button" disabled={busy} onClick={onSelect}>Alleen dit voorstel selecteren</Button>}
      </div>
    </section>
  </div>
}
