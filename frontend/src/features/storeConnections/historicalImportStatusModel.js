// A persisted queue item is not proof of a receipt stored in Kassa.
// The retailer may not disclose a total number of historical receipts.
export function historyCount(value) {
  return Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString('nl-NL') : '—'
}

export function hasPendingHistoryWork(summary) {
  if (!summary || summary.auto_import_paused === true) return false
  const rows = Array.isArray(summary.providers) ? summary.providers : []
  return rows.some(row => Number(row?.queue_pending) > 0 || Number(row?.queue_processing) > 0)
}

const QUEUE_FAILURE_LABELS = Object.freeze({
  decrypt_failed: 'Versleutelde bon niet leesbaar',
  digest_mismatch: 'Integriteitscontrole van bon mislukt',
  payload_invalid: 'Bronbonformaat ongeldig',
  identity_mismatch: 'Bonidentiteit komt niet overeen',
  other_review: 'Overige technische controle nodig',
})

// Only render safe server-authored category codes; never print raw error text.
export function retailerQueueFailureSummary(reasons) {
  if (!Array.isArray(reasons)) return ''
  return reasons.filter(item => Number.isSafeInteger(item?.count) && item.count > 0)
    .map(item => (QUEUE_FAILURE_LABELS[item.code] || QUEUE_FAILURE_LABELS.other_review)
      + ' (' + historyCount(item.count) + ')').join('; ')
}

export function historicalStoreRows(summary) {
  if (!summary || !Array.isArray(summary.providers)) return []
  const names = { ah: 'Albert Heijn', lidl: 'Lidl', jumbo: 'Jumbo' }
  return ['ah', 'lidl', 'jumbo'].map(code => {
    const row = summary.providers.find(item => item?.code === code) || {}
    return { ...row, code, name: names[code] }
  })
}
