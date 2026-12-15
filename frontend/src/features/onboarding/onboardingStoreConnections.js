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

// Live telemetry is never the durable receipt/stock completion proof.
// Counts refer to completed checks, not uncommitted inventory writes.
export function describeMeasuredImportActivity(activity, scope) {
  const age = activity?.age_seconds
  if (!Number.isSafeInteger(age) || age < 0) return null
  const checked = activity.checked
  const total = activity.total
  const count = Number.isSafeInteger(checked) && checked >= 0
  const measuredTotal = Number.isSafeInteger(total) && total >= 0 && count && checked <= total
  let phase, message, progress = null
  if (scope === 'ah') {
    phase = 'fetching'
    if (activity.phase === 'listing') {
      message = 'Inhuis leest de AH-bonnenlijst. Het totaal is bekend zodra de lijst volledig is gelezen.'
      if (count) progress = { processed: checked, unit: 'bonnen', label: 'gevonden' }
    } else if (activity.phase === 'receipts') {
      message = 'Inhuis haalt de bonnen op en controleert ze. Je hoeft niets te doen.'
      if (measuredTotal) progress = { processed: checked, total, unit: 'bonnen', label: 'behandeld' }
    } else if (activity.phase === 'documents') {
      phase = 'validating'
      message = 'Inhuis controleert de originele bonbestanden.'
    } else if (activity.phase === 'finalizing') {
      phase = 'validating'
      message = 'Inhuis controleert het definitieve importresultaat.'
    } else return null
  } else if (scope === 'stock') {
    phase = 'importing'
    const messages = {
      preflight: 'Inhuis controleert de historische aankopen van dit huishouden.',
      receipt_lines: 'Inhuis controleert de bonregels en koppelt de artikelen.',
      replay: 'Inhuis berekent de beginvoorraad uit de historische aankopen.',
      stock_positions: 'Inhuis controleert en verwerkt de beginvoorraad.',
      cadences: 'Inhuis berekent de herhaalaankooptermijnen.',
      finalizing: 'Inhuis controleert de beginvoorraad en rondt de opslag af.',
    }
    message = messages[activity.phase]
    if (!message) return null
    if (measuredTotal && activity.phase === 'receipt_lines') {
      progress = { processed: checked, total, unit: 'bonregels', label: 'gecontroleerd' }
    } else if (measuredTotal && activity.phase === 'stock_positions') {
      progress = { processed: checked, total, unit: 'artikelgroepen voor voorraad', label: 'behandeld' }
    }
    message += ' De voorraad is pas definitief na de eindcontrole. Je hoeft niet opnieuw te koppelen.'
  } else return null
  if (age > 30) message += ' Er is al ' + age + ' seconden geen nieuwe voortgang gemeld. De verwerking is nog niet bevestigd.'
  return { phase, message, progress }
}

// Final historical stock is household-wide, regardless of which personal
// retailer finishes last. Every retailer presents the same measured evidence.
export function describeStockConfirmation(status, stockProgress) {
  const activity = status === 'processing' ? describeMeasuredImportActivity(stockProgress?.activity, 'stock') : null
  const total = stockProgress?.physical_lines
  const linked = stockProgress?.linked_lines
  const measured = Number.isSafeInteger(total) && total >= 0 &&
    Number.isSafeInteger(linked) && linked >= 0 && linked <= total
  const progress = activity ? activity.progress
    : status === 'processing' && measured ? { processed: linked, total, unit: 'artikelregels', label: 'gekoppeld' } : null
  const waitingMessage = status === 'connection_interrupted'
    ? 'Verbinding tijdelijk onderbroken. Inhuis controleert de bestaande bevestiging opnieuw.'
    : status === 'maintenance_paused'
      ? 'De voorraadverwerking is tijdelijk gepauzeerd wegens onderhoud.'
      : 'Bonnen ontvangen. Inhuis wacht op bevestiging van de beginvoorraad. Je hoeft niet opnieuw te koppelen.'
  const baselines = stockProgress?.incomplete_baselines
  const message = (activity?.message || waitingMessage) + (Number.isSafeInteger(baselines) && baselines > 0
    ? ' ' + baselines + ' beginvoorraadposities nog niet bevestigd.' : '')
  return { progress, message }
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
  let response
  try {
    response = await fetch(path, {
      method, credentials: 'include', cache: 'no-store',
      headers: { Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
    })
  } catch (error) {
    // Only transport failures are retryable, and only by the durable
    // confirmation callers below. Never automatically reopen a retailer.
    if (!(error instanceof TypeError)) throw error
    throw Object.assign(new Error('Verbinding tijdelijk onderbroken.'), { confirmationUnavailable: true })
  }
  let payload
  try {
    payload = await response.json()
  } catch {
    if (response.ok) {
      throw Object.assign(new Error('Bevestiging tijdelijk niet ontvangen.'), { confirmationUnavailable: true })
    }
    payload = {}
  }
  if (!response.ok) {
    const detail = payload?.detail
    const error = new Error(typeof detail === 'string' ? detail : detail?.message || 'Winkelonboarding opslaan of ophalen mislukt.')
    if (response.status === 409 && detail?.code === 'historical_stock_processing' &&
        ['processing', 'maintenance_paused'].includes(detail.status)) {
      error.stockProcessing = detail.status
      error.stockProgress = detail.stock_progress
    }
    if ([502, 503, 504].includes(response.status)) error.confirmationUnavailable = true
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

// Retry only the explicit processing status or an ambiguous transport
// interruption of the same idempotent confirmation. Never repeat the scan
// or receipt writes. A completed review or authorization error is terminal.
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
      if (error?.confirmationUnavailable === true) {
        onWaiting('connection_interrupted')
        await delay(5000)
        continue
      }
      if (!['processing', 'maintenance_paused'].includes(error?.stockProcessing)) throw error
      onWaiting(error.stockProcessing, error.stockProgress)
      // A full stock confirmation can be costly. Live progress is lightweight;
      // when no worker measurement is present, check the durable result less often.
      await delay(error.stockProgress?.activity?.age_seconds <= 30 ? 2000 : 5000)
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
  canContinue = () => true,
  delay = ms => new Promise(resolve => setTimeout(resolve, ms)),
} = {}) {
  if (state?.personal !== true || state.pending !== true) return null
  const requireCurrent = () => {
    if (!canContinue()) throw new Error('De Inhuis-sessie is gewijzigd; de hervatting is veilig gestopt.')
  }
  for (const provider of state.selected || []) {
    if (!['jumbo', 'lidl'].includes(provider) || isFinishedStoreResult(state.results?.[provider])) continue
    let progress
    for (let attempt = 0; attempt < 3; attempt++) {
      requireCurrent()
      try {
        progress = await fetchProgress(provider)
        requireCurrent()
        break
      } catch (error) {
        requireCurrent()
        // Retry only transport uncertainty. Never treat an authorization,
        // protocol or server error as proof of an untouched retailer.
        if (error?.confirmationUnavailable !== true || attempt === 2) throw error
        await delay(1000 * (attempt + 1))
      }
    }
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
  onProgress = () => {}, onWaiting = () => {},
  delay = ms => new Promise(resolve => setTimeout(resolve, ms)),
  attempts = Infinity, canContinue = () => true, waitWhilePaused = false,
} = {}) {
  if (!['jumbo', 'lidl'].includes(provider) || !runId) throw new Error('Geen geldige persoonlijke import.')
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (!canContinue()) throw new Error('De Inhuis-sessie is gewijzigd; de verwerking is veilig gestopt.')
    let progress
    try {
      progress = await fetchProgress(provider)
    } catch (error) {
      if (error?.confirmationUnavailable !== true) throw error
      if (!canContinue()) throw new Error('De Inhuis-sessie is gewijzigd; de verwerking is veilig gestopt.')
      onWaiting('connection_interrupted')
      if (attempt < attempts - 1) await delay(5000)
      continue
    }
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


/** Resume a persisted selection through the existing retailer order.
 * No user-agent, role or transport input: AH's existing confirmed-credential
 * recovery is separate from opening an untouched Jumbo/Lidl session.
 * The caller must first check the durable personal runs. Failed stores require
 * an explicit retry and a paused import never opens another retailer.
 */
export function nextStoreForAutomaticResume(state) {
  if (state?.available !== true || state.personal !== true || state.pending !== true ||
      state.auto_import_enabled === false) return ''
  const next = nextStoreForOnboarding(state.selected, state.results)
  return ['jumbo', 'lidl'].includes(next) ? next : ''
}

/** An automatic retailer run requires an available secure transport.
 * AH has its existing OAuth adapter; Jumbo and Lidl require the automatic
 * retailer bridge. Do not select, complete or skip anything here.
 */
export function missingAutomaticStoreTransport(selected, results = {}, automaticBridge = false) {
  if (automaticBridge || !Array.isArray(selected)) return []
  return selected.filter(code => ['jumbo', 'lidl'].includes(code) && !isFinishedStoreResult(results?.[code]))
}
