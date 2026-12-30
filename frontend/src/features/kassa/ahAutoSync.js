import { AUTH_CONTEXT_CHANGED_EVENT, canCurrentUserPerform, readStoredAuthContext } from '../../lib/authSession.js'
import { jumboImportContextMatches, snapshotJumboImportContext } from '../storeConnections/jumboImportContext.js'

// A client-side eligibility check prevents unsolicited requests from Kassa.
// The server remains the authority for the active canonical membership and
// personal account scope; use its projected runtime role, not display_role.
function eligibleSession() {
  const session = readStoredAuthContext()
  if (session?.context_type !== 'regular') return null
  const role = String(session.role || '').trim().toLowerCase()
  if (!['member', 'advanced_member', 'household.member', 'household.advanced_member'].includes(role)
      && !(['admin', 'household.admin'].includes(role)
        && canCurrentUserPerform('household_settings.manage', session))) return null
  return session
}

export function startAhAutoSync({ fetchJson, onReceiptsProcessed, now = Date.now }) {
  let cancelled = false
  let inFlight = false
  let lastAttempt = null
  let scope = null
  const minimumInterval = 15 * 60 * 1000

  function refreshScope() {
    const session = eligibleSession()
    if (session && jumboImportContextMatches(scope, session)) return scope
    let next = null
    if (session) {
      try { next = snapshotJumboImportContext(session) } catch { /* Missing identity: fail closed. */ }
    }
    if (scope || next) lastAttempt = null
    scope = next
    return scope
  }

  async function syncAlbertHeijn() {
    // Refresh on every trigger, even during an existing request. A changed
    // session invalidates that attempt, including a switch away and back.
    const expected = refreshScope()
    if (cancelled || !expected || inFlight || document.visibilityState === 'hidden') return
    const timestamp = now()
    if (lastAttempt !== null && timestamp - lastAttempt < minimumInterval) return
    lastAttempt = timestamp
    inFlight = true
    try {
      const status = await fetchJson('/api/receipts/retailers/ah/status')
      if (!status?.connected || cancelled || refreshScope() !== expected
          || document.visibilityState === 'hidden') return
      const result = await fetchJson('/api/receipts/retailers/ah/sync', {
        method: 'POST',
        body: JSON.stringify({ limit: 100 }),
      })
      if (!cancelled && refreshScope() === expected && Number(result?.receipts_processed || 0) > 0) {
        onReceiptsProcessed()
      }
    } catch {
      // Other receipt sources and Kassa stay available when AH is offline.
      // Failed AH receipts remain retryable through the existing service.
    } finally {
      inFlight = false
      // An eligible new scope gets its own attempt, never the old result.
      if (!cancelled && refreshScope() !== expected) void syncAlbertHeijn()
    }
  }

  const onVisible = () => {
    if (document.visibilityState === 'visible') void syncAlbertHeijn()
  }
  window.addEventListener(AUTH_CONTEXT_CHANGED_EVENT, syncAlbertHeijn)
  document.addEventListener('visibilitychange', onVisible)
  window.addEventListener('focus', onVisible)
  const interval = window.setInterval(syncAlbertHeijn, minimumInterval)
  void syncAlbertHeijn()
  return () => {
    cancelled = true
    window.clearInterval(interval)
    window.removeEventListener(AUTH_CONTEXT_CHANGED_EVENT, syncAlbertHeijn)
    document.removeEventListener('visibilitychange', onVisible)
    window.removeEventListener('focus', onVisible)
  }
}
