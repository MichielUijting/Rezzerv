/** One presentation mapping for desktop and mobile article purchase history. */
export function mapEventTypeLabel(eventType) {
  if (eventType === 'purchase') return 'Aankoop'
  if (eventType === 'manual_adjustment') return 'Handmatige voorraadaanpassing'
  if (eventType === 'transfer_out') return 'Verplaatst uit sublocatie'
  if (eventType === 'transfer_in') return 'Verplaatst naar sublocatie'
  if (eventType === 'auto_repurchase') return 'Automatisch (herhaalaankoop)'
  if (eventType === 'archive') return 'Archivering'
  return eventType || 'Gebeurtenis'
}

function formatQuantityDelta(value) {
  if (value == null || value === '') return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return String(value)
  if (number > 0) return `+${number}`
  return String(number)
}

export function mapLiveHistoryRows(rows = []) {
  return rows.map((row) => {
    const usesInventoryDelta = ['manual_adjustment', 'purchase', 'auto_repurchase'].includes(row?.event_type)
    return {
      id: row?.id || '',
      datetime: row?.created_at || '',
      type: mapEventTypeLabel(row?.event_type),
      old_value: usesInventoryDelta ? String(row?.old_quantity ?? '—') : '—',
      new_value: usesInventoryDelta ? String(row?.new_quantity ?? '—') : formatQuantityDelta(row?.quantity),
      location: row?.location_label || '',
      source: row?.source || '',
      note: row?.note || '',
      quantity_change: Number(row?.quantity) || 0,
      event_type: row?.event_type || '',
      old_quantity: row?.old_quantity,
      new_quantity: row?.new_quantity,
    }
  })
}

/** Read only backend-proven original purchase mass, NEVER current remaining mass. */
export function getOriginalPurchaseWeight(entry) {
  if (entry?.source !== 'store_import' || entry?.event_type !== 'purchase') return null
  const note = String(entry?.note || '')
  const match = note.match(/;source_mass=;purchase_weight=([0-9]+(?:[.,][0-9]+)?\s*(?:kg|kilogram|kilograms|g|gram|grams))$/i)
  return match?.[1] || null
}


/** Raw receipt description, not independent proof of a loose weighted party. */
export function getSourceMassDescription(entry) {
  if (entry?.source !== 'store_import' || entry?.event_type !== 'purchase') return null
  const note = String(entry?.note || '')
  const match = note.match(/;source_mass=([0-9]+(?:[.,][0-9]+)?\s*(?:kg|kilogram|kilograms|g|gram|grams));purchase_weight=$/i)
  return match?.[1] || null
}
