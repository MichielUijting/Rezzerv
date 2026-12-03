import { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import CatalogArticleThumbnail from '../../ui/CatalogArticleThumbnail.jsx'
import { formatAlmostOutQuantity } from './mobileAlmostOutModel.js'

export default function AlmostOutDetailOverlay({ row, onClose, locationTrackingEnabled = true }) {
  const closeRef = useRef(null)
  useEffect(() => {
    const previous = document.activeElement
    closeRef.current?.focus()
    function handleKey(event) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKey)
    return () => {
      document.removeEventListener('keydown', handleKey)
      previous?.focus()
    }
  }, [onClose])
  const title = row.householdName || row.primaryName
  const fields = [
    ['Productnaam', row.productName],
    ['Huidige voorraad', formatAlmostOutQuantity(row.currentQuantity)],
    ['Minimumvoorraad', formatAlmostOutQuantity(row.minStock)],
    ['Streefvoorraad', formatAlmostOutQuantity(row.idealStock)],
    ['Te kopen', formatAlmostOutQuantity(row.amountToBuy)],
    ['Verpakking', row.packaging],
    ['GPC-brick', row.gpcBrickName],
    ['GPC-groep', row.gpcClassName],
    ['GPC-familie', row.gpcFamilyName],
    ['Favoriete winkel', row.favoriteStore],
    ['Verwacht op', row.predictedDepletionDate],
    ['Dagen tot opraken', row.predictedDays],
    ['Voorspeltermijn (dagen)', row.predictionThreshold],
    ...(locationTrackingEnabled ? [['Locatie', row.location]] : []),
    ...(!row.imageUrl && row.photoMissingReason ? [['Foto', row.photoMissingReason]] : []),
  ]
  return createPortal(
    <div className="rz-modal-backdrop" role="presentation">
      <section className="rz-modal-card rz-almost-out-details" role="dialog" aria-modal="true" aria-labelledby="almost-out-detail-title" data-testid="almost-out-detail-overlay">
        <h3 id="almost-out-detail-title" className="rz-modal-title">{title}</h3>
        <CatalogArticleThumbnail imageUrl={row.imageUrl} productName={title} />
        <dl>{fields.map(([label, value]) => value != null && value !== '' ? <div key={label} style={{ display: 'contents' }}><dt>{label}</dt><dd>{value}</dd></div> : null)}</dl>
        <div className="rz-modal-actions">
          {row.detailId ? <Link to={`/voorraad/${encodeURIComponent(row.detailId)}?artikel=${encodeURIComponent(title)}`}>Volledige artikeldetails</Link> : null}
          <button ref={closeRef} type="button" className="rz-button" onClick={onClose}>Sluiten</button>
        </div>
      </section>
    </div>, document.body)
}
