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

// Distinguish an empty source proposal from concrete conflicting evidence.
// Never infer identity, permission or a new barcode from an external CSV label.
export function importReviewKind(row) {
  if ((row.preview_status ?? row.status) !== 'review_only') return null
  const proof = row.external_proposal
  if (!['conflict', 'niet_gevonden'].includes(proof?.Bewijsstatus)) return null
  const hasEvidence = Boolean(
    proof['Gevonden productnaam']?.trim() || row.gtin || proof['Voorgestelde barcode'] ||
    proof['Voorgestelde Catalogusreferentie'] || row.conflict_barcode_hints?.length ||
    row.conflict_review || row.component_package_review || row.has_barcode_conflict ||
    row.sale_package?.state === 'conflict'
  )
  if (!row.issue && !hasEvidence) return 'missing'
  return proof.Bewijsstatus === 'conflict' ? 'conflict' : null
}

export function importRowStatus(row) {
  if (row.status === 'al_gekoppeld') return 'Al gekoppeld'
  if (row.status === 'review_only' && row.component_package_review) return 'Verpakkingsverschil'
  if (row.issue?.label && ['geblokkeerd', 'conflict', 'review_only'].includes(row.status)) return row.issue.label
  if (row.status === 'geblokkeerd') return row.reason || 'Geblokkeerd'
  if (row.status === 'conflict') return 'Barcodeconflict'
  if (!row.external_proposal) return row.reason || 'Geblokkeerd'
  if (row.status === 'review_only') {
    if (importReviewKind(row) === 'missing') return 'Onvoldoende informatie'
    if (row.external_proposal.Bewijsstatus === 'conflict') return 'Bronconflict'
    if (row.external_proposal.Bewijsstatus === 'niet_gevonden') return 'Niet gevonden'
    return 'Alleen beoordelen'
  }
  return row.reason || 'Geblokkeerd'
}

function resolutionFor(row, canSelect, stale) {
  if (row.preview_status === 'approved' || row.preview_status === 'al_gekoppeld') return 'Al gekoppeld; dit importvoorstel wordt niet opnieuw verwerkt.'
  if (stale) return 'Controleer opnieuw.'
  if (row.issue || row.preview_status === 'geblokkeerd' || row.preview_status === 'conflict' || row.status === 'Niet opgeslagen') return row.reason
  if (canSelect && row.external_proposal?.Bewijsstatus === 'kandidaat') return 'Kandidaat (nog niet bevestigd): controleer product en barcode.'
  if (canSelect) return 'Controleer product en barcode.'
  if (importReviewKind(row) === 'missing') return row.article_number
    ? 'Geen product vastgesteld. Barcode ontbreekt.'
    : 'Geen product vastgesteld. Kassabonnummer en barcode ontbreken.'
  if (row.external_proposal?.Bewijsstatus === 'conflict') return row.conflict_review?.product_name
    ? 'De barcode is al bekend bij een ander Catalogusartikel.' : 'Brongegevens spreken elkaar tegen.'
  if (row.external_proposal?.Bewijsstatus === 'niet_gevonden') return 'Nog geen betrouwbare productidentiteit.'
  return 'Controleer de artikelidentiteit.'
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
  const reviewKind = importReviewKind(row)
  const isConflict = reviewKind === 'conflict'
  const missingIdentity = reviewKind === 'missing'
  const review = isConflict && !stale ? row.conflict_review : null
  const component = isConflict && !stale ? row.component_package_review : null
  const targets = review?.targets || []
  const hints = row.conflict_barcode_hints || (review?.barcode ? [review.barcode] : [])
  const packageInfo = component?.package || row.sale_package
  const packageText = packageInfo && packageInfo.state !== 'unknown'
    ? salePackageLabel(packageInfo) : proposal?.Verpakking || ''
  const shortReason = stale ? guidance : component ? (component.component_claim
    ? 'Volgens de bron hoort de barcode bij één stuk, niet bij de verkoopverpakking.'
    : 'Onbekend of de barcode bij één stuk of de hele verpakking hoort.')
    : isConflict && (row.sale_package?.state === 'conflict' || (row.sale_package?.units_per_pack && !row.sale_package.total))
    ? 'Aantal of inhoud van de verpakking is onzeker.'
    : guidance
  // Keep the full source explanation, but do not repeat the visible reason.
  const detailReason = !missingIdentity && row.reason !== shortReason ? row.reason : ''
  const canStart = !busy && !stale
  const workspaceLink = (action, label, barcode = '') => <a
    href={action === 'catalog' ? '/catalogus' : conflictWorkspaceHref(action, { receiptItemId: row.receipt_item_id, barcode })}
    target="_blank" rel="noopener noreferrer" aria-label={label + " (nieuw tabblad)"} onClick={proposal ? onOpenWorkspace : undefined}>{label}</a>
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
        <dt>Winkel / bonnummer</dt><dd>{row.retailer || 'Onbekend'} · {row.article_number || 'zonder nummer'}</dd>
        {!missingIdentity && row.product_name && <><dt>Product (bron)</dt><dd>{row.product_name}</dd></>}
        {proposal && row.purchase_quantity && <><dt>Gekocht aantal</dt><dd>{row.purchase_quantity}</dd></>}
        {proposal && packageText && <><dt>Verkoopverpakking</dt><dd>{packageText}{component || ['candidate', 'explicit'].includes(packageInfo?.state) || !packageInfo || packageInfo.state === 'unknown' ? ' (bronvoorstel)' : ''}</dd></>}
        {!proposal && offProduct?.status === 'found' && <><dt>Merk / verpakking (OFF)</dt><dd>{[offProduct.brand, offProduct.quantity].filter(Boolean).join(' · ') || 'Onbekend'}</dd></>}
        {(isConflict ? hints.length > 0 : Boolean(row.gtin)) && <>
          <dt>{component?.component_claim ? 'Barcode per stuk (bron)' : isConflict ? 'Barcode in bron' : 'Voorgestelde barcode'}</dt>
          <dd>{isConflict ? hints.join(' · ') + ' (niet bevestigd)' : row.gtin}</dd>
        </>}
        {(row.existing_catalog_product || (!component && review?.product_name)) && <><dt>Catalogusartikel</dt><dd>{row.existing_catalog_product || review.product_name}</dd></>}
        {row.existing_catalog_gtin && <><dt>Catalogusbarcode</dt><dd>{row.existing_catalog_gtin}</dd></>}
        {row.existing_manual_gtin && row.existing_manual_gtin !== row.existing_catalog_gtin && <><dt>Handmatige barcode</dt><dd>{row.existing_manual_gtin}</dd></>}
      </dl>
      <p data-testid="barcode-import-short-reason">{shortReason}</p>
      {issue && <section aria-label="Vervolgacties" data-testid="barcode-import-issue">
        <p>{issue.next_step}</p>
        <div className="rz-external-databases-actions">
          {issue.workspaces?.includes('identify') && workspaceLink('identify', 'Identificeren openen')}
          {issue.workspaces?.includes('catalog') && workspaceLink('catalog', 'Catalogus openen')}
        </div>
      </section>}
      {reviewKind && <section aria-label={missingIdentity ? "Artikel verder beoordelen" : "Bronconflict oplossen"}>
        <div className="rz-external-databases-actions">
          <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === (component ? 'package' : 'link')} onClick={() => startDecision(component ? 'package' : 'link')}>{missingIdentity ? 'Identificeren' : component ? 'Koppelen met verpakkingsfactor' : 'Alsnog koppelen'}</Button>
          <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === 'match'} onClick={() => startDecision('match')}>Matchen</Button>
          {isConflict && <Button type="button" variant="secondary" disabled={!canStart} aria-pressed={decision === 'unlink'} onClick={() => startDecision('unlink')}>Ontkoppelen</Button>}
          <Button type="button" variant="secondary" disabled={busy || !canRemove} onClick={onRemove}>Niet koppelen</Button>
        </div>
        {decision === 'package' && component && packageChoice && <div>
          <div className="rz-external-off-manual-form">
            {component.product_id ? <p>Los artikel: {packageChoice.component_name}</p> :
              <label className="rz-input-field"><span className="rz-label">Naam los artikel</span>
                <input className="rz-input" maxLength={200} disabled={busy}
                  value={packageChoice.component_name} onChange={(event) => setPackageChoice({ ...packageChoice, component_name: event.target.value })} />
              </label>}
          </div>
          <SalePackageFields value={packageChoice} onChange={setPackageChoice} disabled={busy} componentMode />
          <Button type="button" disabled={busy || !completeSalePackage(packageChoice) || Number(packageChoice.units_per_pack) < 2 || !packageChoice.component_name.trim()}
            onClick={() => onResolve('package', [], component.fingerprint, packageChoice)}>Bevestigen</Button>
          {' '}{workspaceLink('identify', 'Andere barcode controleren')}
        </div>}
        {decision && decision !== 'package' && canStart && !review?.[`can_${decision}`] && <div data-testid="barcode-import-conflict-workspace">
          {decision === 'link' && <>
            <p>{missingIdentity ? 'Zoek het juiste product en de barcode.' : 'Controleer de verkoopbarcode.'}</p>
            {workspaceLink('identify', 'Dit artikel identificeren')}
          </>}
          {decision === 'match' && <>
            <p>Kies hetzelfde product én dezelfde verpakking.</p>
            {workspaceLink('match', 'Dit artikel handmatig matchen')}
          </>}
          {decision === 'unlink' && <>
            <p>Geen veilige ontkoppeling gevonden. Zoek de onjuiste koppeling.</p>
            <ul>{hints.map((barcode) => <li key={barcode}>{workspaceLink('unlink', 'Zoek koppelingen bij ' + barcode, barcode)}</li>)}
              <li>{workspaceLink('unlink', 'Alle bestaande koppelingen zoeken')}</li></ul>
          </>}
        </div>}
        {decision && review && review[`can_${decision}`] && <div>
          <p>{decision === 'link' ? 'Bevestig de barcode ondanks het conflict.'
            : decision === 'match' ? 'Kies hetzelfde product én dezelfde verpakking.'
              : 'Kies alleen de onjuiste koppelingen.'}</p>
          {decision === 'link' && (packageChoice ?
            <SalePackageFields value={packageChoice} onChange={setPackageChoice} hint={row.sale_package} disabled={busy} />
            : <Button type="button" variant="secondary" onClick={() => setPackageChoice(emptySalePackage())}>Verpakking bevestigen (optioneel)</Button>)}
          {decision !== 'link' && <fieldset><legend>{decision === 'match' ? 'Kies één bonartikel' : 'Kies te ontkoppelen bonartikelen'}</legend>
            {targets.map((target) => <div key={target.id}><label>
              <input type={decision === 'match' ? 'radio' : 'checkbox'} name="conflict-target" checked={targetIds.includes(target.id)}
                disabled={decision === 'unlink' ? !target.can_unlink : !target.can_match} onChange={() => toggleTarget(target.id)} /> {target.article} · {target.article_number || 'zonder nummer'}
              {decision === 'unlink' && !target.can_unlink ? ' (niet ontkoppelbaar)' : decision === 'match' && !target.can_match ? ' (niet bevestigd)' : ''}
            </label></div>)}
          </fieldset>}
          <Button type="button" disabled={busy || !canConfirmDecision} onClick={() => onResolve(decision, targetIds, review.fingerprint, packageChoice)}>Bevestigen</Button>
          {' '}{decision === 'link' ? workspaceLink('identify', 'Andere barcode controleren')
            : decision === 'match' ? workspaceLink('match', 'Ander bonartikel zoeken')
              : workspaceLink('unlink', 'Andere koppelingen zoeken', review.barcode)}
        </div>}
      </section>}
      <section>
        {url ? <p><a href={url.href} target="_blank" rel="noopener noreferrer" aria-label={`Bron openen (${url.hostname}, nieuw tabblad)`}>Bron openen ({url.hostname})</a></p> : null}
        {note || source || detailReason || targets.length || proposal ? <details>
          <summary>Volledige bronverantwoording</summary>
          {source && <p>Bron-URL: {source}</p>}
          {proposal?.Verpakking && <p>Verpakking volgens bron: {proposal.Verpakking}</p>}
          {review?.product_name && <p>Catalogusartikel: {review.product_name}</p>}
          {targets.length > 0 && <ul aria-label="Bestaande gekoppelde bonartikelen">{targets.map((target) => <li key={target.id}>
            {target.article} · {target.retailer} · {target.article_number || 'zonder nummer'}{target.pending ? ' · Classificatie ontbreekt' : ''}
          </li>)}</ul>}
          {note && <p className="rz-barcode-import-evidence-text">{note}</p>}
          {proposal && <p>Externe bewijsstatus: {missingIdentity ? 'Geen concrete product- of barcodeverwijzing' : evidenceLabels[proposal.Bewijsstatus] || 'Onbekend'}</p>}
          {detailReason && <p>{detailReason}</p>}
        </details> : null}
        {!canSelect && !alreadyLinked && !issue && !missingIdentity && <div className="rz-external-databases-actions">
          {workspaceLink('catalog', 'Catalogus openen')}
          {workspaceLink('identify', 'Identificeren openen')}
        </div>}
      </section>
      <div className="rz-modal-actions">
        {canRemove && !reviewKind && <Button type="button" variant="secondary" disabled={busy} onClick={onRemove}>Verwijderen uit importlijst</Button>}
        <Button type="button" variant="secondary" onClick={onClose}>OK</Button>
        {canSelect && <Button type="button" disabled={busy} onClick={onSelect}>Alleen dit voorstel selecteren</Button>}
      </div>
    </section>
  </div>
}
