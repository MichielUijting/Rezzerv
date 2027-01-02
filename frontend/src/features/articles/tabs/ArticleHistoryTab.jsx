import { locationCapabilities } from '../../onboarding/locationTrackingPolicy.js'
import { useMemo } from "react"
import { getOriginalPurchaseWeight, getSourceMassDescription } from "../lib/articleHistoryPresentation.js"

function formatDateTime(value) {
  if (!value) return "Onbekend moment"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString("nl-NL", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

function normalize(value, fallback = "—") {
  return value || fallback
}

function formatSource(value) {
  if (value === 'auto_repurchase') return 'Automatisch (herhaalaankoop)'
  if (value === 'store_import') return 'Winkelimport'
  if (value === 'manual_inventory' || value === 'manual_inventory_api') return 'Handmatige voorraadaanpassing'
  return normalize(value)
}

function formatStoreImportProvider(note) {
  const value = String(note || '')
  const match = value.match(/(?:^|;)provider=([^;]+)/i)
  if (!match?.[1]) return null
  const provider = match[1].trim()
  if (!provider) return null
  return provider.charAt(0).toUpperCase() + provider.slice(1)
}

function formatNote(entry) {
  if (entry?.source === 'store_import') {
    const providerName = formatStoreImportProvider(entry?.note)
    return providerName ? `Geïmporteerd via ${providerName}` : 'Geïmporteerd via winkel'
  }
  return normalize(entry?.note)
}

export default function ArticleHistoryTab({ locationTrackingLevel = 'exact', articleData = {}, isLoading = false, loadError = '' }) {
  const historyEntries = useMemo(() => {
    const items = Array.isArray(articleData.history) ? articleData.history : []
    return [...items].sort((a, b) => new Date(b.datetime || 0) - new Date(a.datetime || 0))
  }, [articleData.history])

  if (isLoading) {
    return <div className="rz-empty-state">Historie wordt geladen.</div>
  }

  if (!historyEntries.length) {
    return (
      <div className="rz-empty-state">
        {loadError
          ? 'Historie is tijdelijk niet beschikbaar.'
          : 'Er is nog geen historie beschikbaar voor dit artikel.'}
      </div>
    )
  }

  return (
    <div className="rz-history-tab" data-testid="history-page">
      <section className="rz-history-group rz-article-detail-section">
        <h3 className="rz-history-group-title rz-article-detail-section-title">Voorraadhistorie</h3>
        <div className="rz-history-group-body rz-article-detail-section-body">
          {historyEntries.map((entry, index) => (
            <article key={entry.id || `${entry.datetime || "moment"}-${entry.type || "event"}-${index}`} className="rz-history-card" data-testid={`history-row-${entry.id || index}`}>
              <div className="rz-history-card-top">
                <div>
                  <div className="rz-history-card-datetime">{formatDateTime(entry.datetime)}</div>
                  <div className="rz-history-card-type">{normalize(entry.type, "Gebeurtenis")}</div>
                </div>
                <div className="rz-history-card-values">
                  <span>{normalize(entry.old_value)}</span>
                  <span aria-hidden="true">→</span>
                  <span>{normalize(entry.new_value)}</span>
                </div>
              </div>

              <div className="rz-history-card-meta">
                {locationCapabilities(locationTrackingLevel).locationTrackingEnabled ? (
                <div className="rz-history-meta-row">
                  <span className="rz-history-meta-label">Locatie</span>
                  <span className="rz-history-meta-value">{normalize(locationTrackingLevel === 'global' ? String(entry.location || '').split(' / ')[0] : entry.location)}</span>
                </div>
                ) : null}
                <div className="rz-history-meta-row">
                  <span className="rz-history-meta-label">Bron</span>
                  <span className={`rz-history-meta-value ${entry.source === 'auto_repurchase' ? 'rz-history-meta-value--auto' : ''}`}>{formatSource(entry.source)}</span>
                </div>
                {getOriginalPurchaseWeight(entry) ? (
                  <div className="rz-history-meta-row" data-testid="original-purchase-weight">
                    <span className="rz-history-meta-label">Oorspronkelijk aankoopgewicht</span>
                    <span className="rz-history-meta-value">{getOriginalPurchaseWeight(entry)} · 1 partij bij aankoop, geen resterend gewicht</span>
                  </div>
                ) : null}
                {getSourceMassDescription(entry) ? (
                  <div className="rz-history-meta-row" data-testid="source-purchase-mass">
                    <span className="rz-history-meta-label">Gewicht volgens kassabon</span>
                    <span className="rz-history-meta-value">{getSourceMassDescription(entry)} · kan verpakkingsinhoud zijn, geen resterend gewicht</span>
                  </div>
                ) : null}
                <div className="rz-history-meta-row">
                  <span className="rz-history-meta-label">Opmerking</span>
                  <span className="rz-history-meta-value">{formatNote(entry)}</span>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  )
}
