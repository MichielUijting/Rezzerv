// Onboarding shows only retailers with an existing digital receipt transfer route.
// Browser bookmarklets are not evidence of a connected retailer account.
const ONBOARDING_RECEIPT_STORES = new Set(['ah', 'lidl', 'jumbo'])

export function isFinishedStoreResult(result) {
  return ['success', 'empty', 'partial'].includes(result)
}

export function describeAhPartial(proof) {
  if (proof?.status === 'partial' && Number.isSafeInteger(proof.found) &&
      Number.isSafeInteger(proof.failed) && proof.failed > 0 && proof.failed < proof.found) {
    return (proof.found - proof.failed) + ' kassabonnen ontvangen · ' + proof.failed + ' nog niet verwerkt.'
  }
  return 'Niet alle AH-kassabonnen konden worden verwerkt.'
}

export function shouldOfferStoreConnectionOnboarding(onboarding) {
  return onboarding?.onboarding_status === 'completed'
    && onboarding?.can_manage === true
    // Older completed onboarding responses can omit the optional configuration.
    // Absence is not an explicit decision to disable receipts.
    && onboarding?.product_configuration?.receipt_processing_enabled !== false
}

export function filterOnboardingReceiptStores(rows) {
  if (!Array.isArray(rows)) return []
  return rows.filter((row) => ONBOARDING_RECEIPT_STORES.has(String(row?.providerCode || '').toLowerCase()))
}


/** Persisted by the server against the authenticated active household. */
async function storeOnboardingRequest(path, method = 'GET', body) {
  const response = await fetch(path, {
    method, credentials: 'include', cache: 'no-store',
    headers: { Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = payload?.detail
    const error = new Error(typeof detail === 'string' ? detail : detail?.message || 'Winkelonboarding opslaan of ophalen mislukt.')
    if (response.status === 409 && detail?.code === 'historical_stock_processing' &&
        ['processing', 'maintenance_paused'].includes(detail.status)) {
      error.stockProcessing = detail.status
      error.stockProgress = detail.stock_progress
    }
    throw error
  }
  return payload
}

export function fetchStoreOnboardingProgress() {
  return storeOnboardingRequest('/api/onboarding/stores')
}

export function saveStoreOnboardingSelection(selected) {
  return storeOnboardingRequest('/api/onboarding/stores/selection', 'PUT', { selected })
}

export function saveStoreOnboardingResult(provider, result, queueId = null, runId = null) {
  return storeOnboardingRequest('/api/onboarding/stores/result', 'POST', {
    provider, result,
    ...(queueId ? { queue_id: queueId } : {}),
    ...(runId ? { run_id: runId } : {}),
  })
}

// Only the server's explicit processing status is retryable. The previous
// scan and receipt writes are never repeated. A completed review is not retryable.
export async function awaitHistoricalStockConfirmation(confirm, {
  canContinue = () => false, onWaiting = () => {},
  delay = ms => new Promise(resolve => setTimeout(resolve, ms)),
} = {}) {
  while (canContinue()) {
    try {
      const confirmed = await confirm()
      if (!canContinue()) break
      return confirmed
    } catch (error) {
      if (!canContinue()) break
      if (!['processing', 'maintenance_paused'].includes(error?.stockProcessing)) throw error
      onWaiting(error.stockProcessing, error.stockProgress)
      await delay(2000)
    }
  }
  throw new Error('De Inhuis-sessie is gewijzigd; de bevestiging is veilig gestopt.')
}

export function hasStoreOnboardingToResume(state) {
  return state?.available === true
    && (state.personal === true ? state.pending === true : (
      Array.isArray(state.selected)
      && state.selected.some(code => !isFinishedStoreResult(state?.results?.[code]))
    ))
}



/** Find a previously scanned personal run without starting a new browser scan.
 * A read error is not proof that no run exists; callers must stop and retry.
 */
export async function findResumablePersonalHistory(state, {
  fetchProgress = code => storeOnboardingRequest('/api/receipts/retailers/personal-history/progress?provider=' + encodeURIComponent(code)),
  skipped = new Set(),
} = {}) {
  if (state?.personal !== true || state.pending !== true) return null
  for (const provider of state.selected || []) {
    if (!['jumbo', 'lidl'].includes(provider) || isFinishedStoreResult(state.results?.[provider])) continue
    const progress = await fetchProgress(provider)
    if (!progress || typeof progress.scan_complete !== 'boolean') throw new Error('De opgeslagen winkelimport kon niet worden gecontroleerd.')
    if (progress.scan_complete !== true) continue
    if (!progress.run_id || !Number.isInteger(progress.total) || progress.total < 0) {
      throw new Error('De opgeslagen winkelimport is onvolledig.')
    }
    const key = provider + ':' + progress.run_id
    if (!skipped.has(key)) return { provider, progress, key }
  }
  return null
}

/** Share one confirmation between the browser callback and durable-run resume.
 * A failed attempt is not cached: explicit retry must still be possible. */
export function confirmStoreOnboardingOnce(inFlight, provider, runId, action) {
  const key = provider + ':' + (runId || '')
  const existing = inFlight.get(key)
  if (existing) return existing
  const task = Promise.resolve().then(action)
  inFlight.set(key, task)
  const release = () => {
    if (inFlight.get(key) === task) inFlight.delete(key)
  }
  void task.then(release, release)
  return task
}

// A paused platform worker is not a failed receipt transfer. The same durable
// personal run can be confirmed after Platformbeheer enables processing again.
export class AutoImportPausedError extends Error {
  constructor() {
    super('Automatische kassabonverwerking is tijdelijk gepauzeerd door Platformbeheer.')
    this.name = 'AutoImportPausedError'
  }
}

/** A browser ACK is not proof that Kassa has processed personal receipts. */
export async function awaitPersonalHistoryCompletion(provider, runId, {
  fetchProgress = code => storeOnboardingRequest('/api/receipts/retailers/personal-history/progress?provider=' + encodeURIComponent(code)),
  onProgress = () => {},
  delay = ms => new Promise(resolve => setTimeout(resolve, ms)),
  attempts = Infinity, canContinue = () => true, waitWhilePaused = false,
} = {}) {
  if (!['jumbo', 'lidl'].includes(provider) || !runId) throw new Error('Geen geldige persoonlijke import.')
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (!canContinue()) throw new Error('De Inhuis-sessie is gewijzigd; de verwerking is veilig gestopt.')
    const progress = await fetchProgress(provider)
    if (!canContinue()) throw new Error('De Inhuis-sessie is gewijzigd; de verwerking is veilig gestopt.')
    if (progress?.run_id !== runId || progress?.scan_complete !== true) {
      throw new Error('Deze persoonlijke import is niet meer actueel. Controleer de winkelkoppeling.')
    }
    onProgress(progress)
    if (progress.review_required > 0) {
      throw new Error('Controleer eerst de kassabonnen die aandacht vereisen in Kassa.')
    }
    if (progress.queue_completed === true) return progress
    if (progress.auto_import_enabled === false && !waitWhilePaused) throw new AutoImportPausedError()
    if (attempt < attempts - 1) await delay(2000)
  }
  throw new Error('De bonnen worden nog verwerkt. De voortgang is bewaard; hervat de onboarding later.')
}

/** Cycle through every selected retailer without letting a failed store block
 * the others. Successful transfers are never attempted again automatically. */
export function nextStoreForOnboarding(selected, results = {}, previous = '', includeFailed = false) {
  if (!Array.isArray(selected)) return ''
  const valid = selected.filter(code => ['ah', 'jumbo', 'lidl'].includes(code))
  const start = valid.indexOf(previous)
  const order = [...valid.slice(start + 1), ...valid.slice(0, start + 1)]
  // OAuth redirects remount the page and clear the previous-attempt ref.
  // Durable failed results therefore come after untouched selections, even
  // when there is no in-memory previous retailer.
  return order.find(code => results?.[code] == null)
    || (includeFailed ? order.find(code => results?.[code] === 'failed') : '')
    || ''
}


/** Explicitly skip a store without recording a false connection or failure. */
export function skipStoreForOnboarding(selected, provider) {
  return Array.isArray(selected) ? selected.filter(code => code !== provider) : []
}
