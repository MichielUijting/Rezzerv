import { useEffect, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import Button from '../../ui/Button.jsx'
import { clearAuthSession, fetchAuthContext, readStoredAuthContext } from '../../lib/authSession'
import { fetchHouseholdOnboarding, requiresManagedOnboarding } from '../../features/onboarding/onboardingState.js'

export default function AuthGuard({ children, allowNone = false }) {
  const location = useLocation()
  const [status, setStatus] = useState('checking')
  const [onboarding, setOnboarding] = useState(null)
  const [checkError, setCheckError] = useState('')
  const [retryAttempt, setRetryAttempt] = useState(0)

  useEffect(() => {
    let active = true

    async function checkSessionAndOnboarding() {
      setStatus('checking')
      setCheckError('')
      let context
      try {
        context = readStoredAuthContext() || await fetchAuthContext()
      } catch (error) {
        if (!active) return
        clearAuthSession(error?.message || 'Je sessie is verlopen. Log opnieuw in.')
        setStatus('invalid')
        return
      }
      try {
        const onboardingState = context?.context_type === 'regular'
          ? await fetchHouseholdOnboarding(context) : null
        if (!active) return
        setOnboarding(onboardingState)
        setStatus('ready')
      } catch (error) {
        if (!active) return
        if (error?.status === 401) {
          clearAuthSession(error?.message || 'Je sessie is verlopen. Log opnieuw in.')
          setStatus('invalid')
        } else {
          // A failed onboarding read does not revoke a valid user session.
          // Fail closed until it can be rechecked, rather than skipping onboarding.
          setCheckError(error?.message || 'De onboardingstatus kon niet worden opgehaald.')
          setStatus('error')
        }
      }
    }

    checkSessionAndOnboarding()
    return () => { active = false }
  }, [location.pathname, retryAttempt])

  useEffect(() => {
    if (status !== 'ready') return undefined
    const signalFrontendPresence = () => {
      if (document.visibilityState === 'hidden') return
      void fetch('/api/session/heartbeat', {
        method: 'POST', credentials: 'include', cache: 'no-store',
      }).catch(() => {
        // Offline does not prove that the session is invalid.
      })
    }
    signalFrontendPresence()
    const interval = window.setInterval(signalFrontendPresence, 30_000)
    document.addEventListener('visibilitychange', signalFrontendPresence)
    return () => {
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', signalFrontendPresence)
    }
  }, [status])

  if (status === 'invalid') return <Navigate to="/login" replace />
  if (status === 'error') return (
    <div className="rz-screen"><div className="rz-content"><div className="rz-content-inner" data-testid="onboarding-status-load-error" role="alert">
      <p>{checkError}</p>
      <Button type="button" onClick={() => setRetryAttempt(value => value + 1)}>Opnieuw proberen</Button>
    </div></div></div>
  )
  if (status !== 'ready') return <div className="rz-screen"><div className="rz-content"><div className="rz-content-inner">Sessie controleren…</div></div></div>

  const context = readStoredAuthContext()
  if (context?.context_type === 'none' && !allowNone) {
    return <Navigate to="/home" replace />
  }

  if (context?.context_type === 'regular') {
    const onboardingRequired = requiresManagedOnboarding(onboarding)
    if (onboardingRequired && location.pathname !== '/onboarding') {
      return <Navigate to="/onboarding" replace />
    }
    if (!onboardingRequired && location.pathname === '/onboarding') {
      return <Navigate to="/home" replace />
    }
  }

  return children
}
