import { useEffect, useState } from 'react'
import { AUTH_CONTEXT_CHANGED_EVENT, readStoredAuthContext } from '../../lib/authSession.js'
import { fetchHouseholdOnboarding, readHouseholdOnboarding } from './onboardingState.js'
import { householdLocationTrackingLevel, locationCapabilities } from './locationTrackingPolicy.js'

function keyFor(context) {
  return [context?.user_id, context?.active_household_id, context?.context_type].join(':')
}

// One shared read path, using the existing household-scoped onboarding cache.
export default function useHouseholdLocationTracking() {
  const [context, setContext] = useState(readStoredAuthContext)
  const key = keyFor(context)
  const [state, setState] = useState(() => ({
    key, level: householdLocationTrackingLevel(readHouseholdOnboarding(context), context),
  }))
  useEffect(() => {
    const changed = () => setContext(readStoredAuthContext())
    window.addEventListener(AUTH_CONTEXT_CHANGED_EVENT, changed)
    return () => window.removeEventListener(AUTH_CONTEXT_CHANGED_EVENT, changed)
  }, [])
  useEffect(() => {
    let cancelled = false
    const update = onboarding => {
      if (!cancelled) setState({ key, level: householdLocationTrackingLevel(onboarding, context) })
    }
    update(readHouseholdOnboarding(context))
    if (context?.context_type === 'regular') {
      fetchHouseholdOnboarding(context, { force: true }).then(update).catch(() => update(null))
    }
    return () => { cancelled = true }
  }, [key])
  // Never briefly reuse another household's capabilities.
  return locationCapabilities(state.key === key ? state.level : householdLocationTrackingLevel(readHouseholdOnboarding(context), context))
}
