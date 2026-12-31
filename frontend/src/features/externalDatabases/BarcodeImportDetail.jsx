import { useEffect, useRef, useState } from 'react'
import Button from '../../ui/Button'
import SalePackageFields, { completeSalePackage, emptySalePackage, salePackageLabel } from '../catalog/SalePackageFields.jsx'
import { conflictWorkspaceHref } from './ed2ConflictWorkspace.js'

const evidenceLabels = {
  bewezen: 'Bewezen volgens externe bron',
  kandidaat: 'Kandidaat (nog niet bevestigd)',
  conflict: 'Tegenstrijdig bronbewijs',
  niet_gevonden: 'Geen betrouwbaar bewijs gevonden',
}

// Presentation only: a claim in a CSV is never a new barcode proposal.
// The preview and central approval endpoint remain the only authorities.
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
  if (row.status === 'review_only' && row.component_package_review) return 'Verpakkingsverschil'
  if (row.issue?.label && ['geblokkeerd', 'conflict', 'review_only'].includes(row.status)) return row.issue.label
  if (row.status === 'geblokkeerd') return row.reason || 'Geblokkeerd'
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
  if (row.preview_status === 'approved' || row.preview_status === 'al_gekoppeld') return row.reason || 'Dit artikel is al gekoppeld. Geen actie nodig.'
  if (stale) return 'Kies Opnieuw controleren voordat je verdergaat.'
  if (row.issue || row.preview_status === 'geblokkeerd' || row.preview_status === 'conflict' || row.status === 'Niet opgeslagen') return row.reason
  if (canSelect && row.external_proposal?.Bewijsstatus === 'kandidaat') return 'Kandidaat (nog niet bevestigd). Controleer product, verpakking en barcode.'
  if (canSelect) return 'Controleer product, verpakking en barcode voordat je dit voorstel goedkeurt.'
  if (row.external_proposal?.Bewijsstatus === 'conflict') return 'De bron geeft geen eenduidig bewijs over het product of de verkoopverpakking.'
  if (row.external_proposal?.Bewijsstatus === 'niet_gevonden') return 'Er is nog geen betrouwbare productidentiteit gevonden.'
  return 'Dit artikel kan nog niet worden gekoppeld. Controleer de bestaande registratie.'
}

/** Detailpresentation with existing modal/card, button and feedback patterns. */
export default function BarcodeImportDetail({ row, offProduct, onClose, onSelect, onRemove, canSelect, canRemove, stale, busy, onResolve, onOpenWorkspace }) {
  const dialogRef = useRef(null)
  useEffect(() => {
    dialogRef.current?.focus()
  }, [])
  const proposal = row.external_proposal
  const note = proposal?.Onderbouwing || ''
  const source = proposal?.['Bron-URL'] || row.source || ''
  const url = readableSource(source)
  const guidance = resolutionFor(row, canSelect, stale)
  const alreadyLinked = ['approved', 'al_gekoppeld'].includes(row.preview_status)
  const issue = !stale && !alreadyLinked ? row.issue : null
  const isConflict = row.preview_status === 'review_only' && proposal?.Bewijsstatus === 'conflict'
  const review = isConflict && !stale ? row.conflict_review : null
  const component = isConflict && !stale ? row.component_package_review : null
  const targets = review?.targets || []
  const hints = row.conflict_barcode_hints || (review?.barcode ? [review.barcode] : [])
  const canStart = !busy && !stale
  const workspaceLink = (action, label, barcode = '') => <a
    href={action === 'catalog' ? '/catalogus' : action === 'identify' && !row.receipt_item_id
      ? '/externe-databases-2' : conflictWorkspaceHref(action, { receiptItemId: row.receipt_item_id, barcode })}
    target="_blank" rel="noopener noreferrer" onClick={proposal ? onOpenWorkspace : undefined}>{label} (nieuw tabblad)</a>
  const [decision, setDecision] = useState('')
  const [targetIds, setTargetIds] = useState([])
  const [packageChoice, setPackageChoice] = useState(null)
  const startDecision = (action) => {
    setDecision(action)
    setTargetIds([])
    const hint = component?.package
    setPackageChoice(action === 'package' ? {
      units_per_pack: String(hint?.units_per_pack || ''),
      amount_per_unit: String(hint?.amount_per_unit || ''),
      unit: hint?.unit || '',
      component_gtin: component.barcode,
      component_name: component.component_name || '',
    } : null)
  }
  const canConfirmDecision = Boolean(review && decision && review[`can_${decision}`] && (decision === 'link' || targetIds.length) && (!packageChoice || completeSalePackage(packageChoice)))
  const toggleTarget = (id) => setTargetIds((current) => decision === 'match' ? [id]
    : current.includes(id) ? current.filter((value) => value !== id) : [...current, id])


  function handleKeyDown(event) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
    }
    if (event.key !== 'Tab') return
    const focusable = [...(dialogRef.current?.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), summary') || [])]
      .filter((element) => element.getClientRects().length > 0)
    if (!focusable.length) return
    if (event.shiftKey && (document.activeElement === dialogRef.current || document.activeElement === focusable[0])) {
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
    <section ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="barcode-import-detail-title"
      data-testid="barcode-import-detail" className="rz-modal-card rz-barcode-import-detail"
      onKeyDown={handleKeyDown}>
      <h2 className="rz-modal-title" id="barcode-import-detail-title">{row.article}</h2>
      <dl className="rz-barcode-import-detail-facts">
        <dt>Winkelketen</dt><dd>{row.retailer || 'Onbekend'}</dd>
        <dt>Bonartikelnummer</dt><dd>{row.article_number || 'Ontbreekt'}</dd>
        <dt>Status in Inhuis</dt><dd>{row.status}</dd>
        <dt>Gevonden product</dt><dd>{row.product_name || 'Niet gevonden'}</dd>
        {proposal && <>
          <dt>Gekocht aantal</dt><dd>{row.purchase_quantity || 'Onbekend'}</dd>
          <dt>Verkoopverpakking</dt><dd>{salePackageLabel(component?.package || row.sale_package)}{component || row.sale_package?.state === 'candidate' || row.sale_package?.state === 'explicit' ? ' (bronvoorstel)' : ''}</dd>
          {!component && proposal.Verpakking && <><dt>Verpakking volgens bron</dt><dd>{proposal.Verpakking}</dd></>}
        </>}
        {!proposal && offProduct?.status === 'found' && <><dt>Merk / verpakking (OFF)</dt><dd>{[offProduct.brand, offProduct.quantity].filter(Boolean).join(' · ') || 'Onbekend'}</dd></>}
        <dt>{component?.component_claim ? 'Barcode per stuk (bron)' : isConflict ? 'Barcode in bron' : 'Voorgestelde barcode'}</dt><dd>{isConflict
          ? (hints.length ? hints.join(' · ') + ' (niet bevestigd)' : 'Geen eenduidige code')
          : row.gtin || 'Geen barcode voorgesteld'}</dd>
        {(row.existing_catalog_product || row.existing_catalog_gtin || row.existing_manual_gtin) && <>
          <dt>Bestaand Catalogusproduct</dt><dd>{row.existing_catalog_product || 'Onbekend'}</dd>
          <dt>Bestaande Catalogusbarcode</dt><dd>{row.existing_catalog_gtin || 'Geen'}</dd>
          <dt>Bestaande handmatige barcode</dt><dd>{row.existing_manual_gtin || 'Geen'}</dd>
        </>}
      </dl>
      <section>
        <h3>Wat is er aan de hand?</h3>
        <p>{component ? (component.component_claim
          ? 'De bron noemt een barcode van één stuk. De winkel verkoopt een multipack. Koppel met een verpakkingsfactor; de losse barcode blijft bij het losse artikel.'
          : 'De verkoopverpakking is groter dan één stuk. Controleer of de bronbarcode van één stuk of van de hele verpakking is.')
          : isConflict && (row.sale_package?.state === 'conflict' || (row.sale_package?.units_per_pack && !row.sale_package.total))
          ? 'Aantal of inhoud van de verkoopverpakking is niet bevestigd. Controleer of de barcode bij een losse eenheid of multipack hoort.'
          : guidance}</p>
        {review && !component && <>
          {review.product_name && <p>Catalogusartikel: <strong>{review.product_name}</strong></p>}
          <ul aria-label="Bestaande gekoppelde bonartikelen">{targets.map((target) => <li key={target.id}>
            {target.article} · {target.retailer} · {target.article_number || 'zonder nummer'}{target.pending ? ' · Classificatie ontbreekt' : ''}
          </li>)}</ul>
        </>}
        {isConflict && !review && !component && <p>Inhuis kan geen rechtstreekse koppeling bevestigen. Kies zelf hoe je verder wilt; er is niets opgeslagen.</p>}
      </section>
      {issue && <section aria-label="Vervolgacties" data-testid="barcode-import-issue">
        <h3>Wat kun je doen?</h3>
        <p>{issue.next_step}</p>
        <div className="rz-external-databases-actions">
          {issue.workspaces?.includes('identify') && workspaceLink('identify', 'Identificeren openen')}
          {issue.workspaces?.includes('catalog') && workspaceLink('catalog', 'Catalogus openen')}
        </div>
      </section>}
      {isConflict && <section aria-label="Bronconflict oplossen">
        <h3>Wat wil je doen?</h3>
        <div className="rz-external-databases-actions">
          <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === (component ? 'package' : 'link')} onClick={() => startDecision(component ? 'package' : 'link')}>{component ? 'Koppelen met verpakkingsfactor' : 'Alsnog koppelen'}</Button>
          <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === 'match'} onClick={() => startDecision('match')}>Matchen</Button>
          <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === 'unlink'} onClick={() => startDecision('unlink')}>Ontkoppelen</Button>
          <Button type="button" variant="secondary" disabled={busy || !canRemove} onClick={onRemove}>Niet koppelen</Button>
        </div>
        {decision === 'package' && component && packageChoice && <div>
          <p>Bevestig alleen als de barcode werkelijk bij één stuk hoort. Er wordt geen barcode aan de buitenverpakking toegekend.</p>
          <div className="rz-external-off-manual-form">
            <label className="rz-input-field"><span className="rz-label">Naam los Catalogusartikel</span>
              <input className="rz-input" maxLength={200} disabled={busy || Boolean(component.product_id)}
                value={packageChoice.component_name} onChange={(event) => setPackageChoice({ ...packageChoice, component_name: event.target.value })} />
            </label>
            <label className="rz-input-field"><span className="rz-label">Barcode van één stuk</span>
              <input className="rz-input" readOnly value={component.barcode} />
            </label>
          </div>
          <SalePackageFields value={packageChoice} onChange={setPackageChoice} disabled={busy} componentMode />
          <Button type="button" disabled={busy || !completeSalePackage(packageChoice) || Number(packageChoice.units_per_pack) < 2 || !packageChoice.component_name.trim()}
            onClick={() => onResolve('package', [], component.fingerprint, packageChoice)}>Bevestigen</Button>
          {' '}{workspaceLink('identify', 'Andere barcode van de verpakking controleren')}
        </div>}
        {decision && decision !== 'package' && canStart && !review?.[`can_${decision}`] && <div data-testid="barcode-import-conflict-workspace">
          {decision === 'link' && <>
            <p>Controleer de barcode op de juiste verkoopverpakking. In Identificeren kun je zelf een gecontroleerde barcode invoeren of op mobiel scannen. Er wordt geen broncode overgenomen.</p>
            {workspaceLink('identify', 'Dit artikel identificeren')}
          </>}
          {decision === 'match' && <>
            <p>Kies zelf een bestaand bonartikel van precies hetzelfde product en dezelfde verpakking. Matchen opent met dit artikel geselecteerd.</p>
            {workspaceLink('match', 'Dit artikel handmatig matchen')}
          </>}
          {decision === 'unlink' && <>
            <p>Geen veilig ontkoppelbare relatie vastgesteld. Zoek bestaande koppelingen en kies alleen een werkelijk onjuiste relatie. Als er geen koppeling bestaat, hoef je niets te ontkoppelen.</p>
            <ul>{hints.map((barcode) => <li key={barcode}>{workspaceLink('unlink', 'Zoek koppelingen bij ' + barcode, barcode)}</li>)}
              <li>{workspaceLink('unlink', 'Alle bestaande koppelingen zoeken')}</li></ul>
          </>}
        </div>}
        {decision && review && review[`can_${decision}`] && <div>
          <p>{decision === 'link' ? 'Bevestig de bronbarcode bij dit bestaande Catalogusartikel, ondanks het verschil. Andere koppelingen blijven bestaan.'
            : decision === 'match' ? 'Kies het bonartikel dat volgens jou hetzelfde fysieke product is.'
              : 'Kies de onjuiste koppelingen. Alleen de gekozen bevestigingen worden verwijderd; het Catalogusartikel blijft bestaan.'}</p>
          {decision === 'link' && (packageChoice ?
            <SalePackageFields value={packageChoice} onChange={setPackageChoice} hint={row.sale_package} disabled={busy} />
            : <Button type="button" variant="secondary" onClick={() => setPackageChoice(emptySalePackage())}>Verpakking bevestigen (optioneel)</Button>)}
          {decision !== 'link' && <fieldset><legend>{decision === 'match' ? 'Kies één bonartikel' : 'Kies te ontkoppelen bonartikelen'}</legend>
            {targets.map((target) => <div key={target.id}><label>
              <input type={decision === 'match' ? 'radio' : 'checkbox'} name="conflict-target" checked={targetIds.includes(target.id)}
                disabled={decision === 'unlink' ? !target.can_unlink : !target.can_match} onChange={() => toggleTarget(target.id)} /> {target.article} · {target.article_number || 'zonder nummer'}
              {decision === 'unlink' && !target.can_unlink ? ' (niet veilig ontkoppelbaar)' : decision === 'match' && !target.can_match ? ' (geen zelfstandig bevestigd bonartikel)' : ''}
            </label></div>)}
          </fieldset>}
          <Button type="button" disabled={busy || !canConfirmDecision} onClick={() => onResolve(decision, targetIds, review.fingerprint, packageChoice)}>Bevestigen</Button>
          {' '}{decision === 'link' ? workspaceLink('identify', 'Andere barcode controleren')
            : decision === 'match' ? workspaceLink('match', 'Ander bonartikel zoeken')
              : workspaceLink('unlink', 'Andere koppelingen zoeken', review.barcode)}
        </div>}
      </section>}
      <section>
        <h3>Bron en bewijs</h3>
        {url ? <p><a href={url.href} target="_blank" rel="noopener noreferrer">Bron openen ({url.hostname}, nieuw tabblad)</a></p> : null}
        {note || source || row.reason ? <details>
          <summary>Volledige bronverantwoording</summary>
          {source && <p>Bron-URL: {source}</p>}
          {note && <p className="rz-barcode-import-evidence-text">{note}</p>}
          {proposal && <p>Externe bewijsstatus: {evidenceLabels[proposal.Bewijsstatus] || 'Onbekend'}</p>}
          {row.reason && row.reason !== guidance && <p>{row.reason}</p>}
        </details> : <p>Geen bron vermeld.</p>}
        {!canSelect && !alreadyLinked && !issue && <div className="rz-external-databases-actions">
          {workspaceLink('catalog', 'Catalogus openen')}
          {workspaceLink('identify', 'Identificeren openen')}
        </div>}
      </section>
      <div className="rz-modal-actions">
        {canRemove && !isConflict && <Button type="button" variant="secondary" disabled={busy} onClick={onRemove}>Verwijderen uit importlijst</Button>}
        <Button type="button" variant="secondary" onClick={onClose}>OK</Button>
        {canSelect && <Button type="button" disabled={busy} onClick={onSelect}>Alleen dit voorstel selecteren</Button>}
      </div>
    </section>
  </div>
}
