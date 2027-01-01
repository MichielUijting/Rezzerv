/** Deep links start existing workspaces. They carry selection/search input only. */
const path = '/externe-databases-2'
const areas = { identify: 'identity', match: 'matching', unlink: 'identity' }
const validReceiptId = (value) => typeof value === 'string' && value.length > 0 && value.length <= 200
const validBarcode = (value) => /^(?:[0-9]{8}|[0-9]{12,14})$/.test(value || '')

export function conflictWorkspaceHref(action, { receiptItemId = '', barcode = '' } = {}) {
  if (!Object.hasOwn(areas, action)) return path
  const params = new URLSearchParams({ conflict_action: action })
  if ((action === 'identify' || action === 'match') && validReceiptId(receiptItemId)) params.set('receipt', receiptItemId)
  if (action === 'unlink' && validBarcode(barcode)) params.set('barcode', barcode)
  return path + '?' + params
}

export function readConflictWorkspace(search, isSuperuser) {
  if (!isSuperuser) return null
  const params = new URLSearchParams(search)
  const action = params.get('conflict_action')
  if (!Object.hasOwn(areas, action)) return null
  const receipt = params.get('receipt') || ''
  const barcode = params.get('barcode') || ''
  // Without an exact receipt identity, open the authorized workspace for
  // manual selection; reject malformed explicit identifiers.
  if (action !== 'unlink' && params.has('receipt') && !validReceiptId(receipt)) return null
  return { action, area: areas[action], receiptItemId: action === 'unlink' ? '' : receipt,
    barcode: action === 'unlink' && validBarcode(barcode) ? barcode : '' }
}
