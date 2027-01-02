import AlmostOutPage from './AlmostOutPage.jsx'
import MobileAlmostOut from './MobileAlmostOut.jsx'
import useHouseholdLocationTracking from '../onboarding/useHouseholdLocationTracking.js'
import { householdLocationTrackingLevel, locationCapabilities } from '../onboarding/locationTrackingPolicy.js'
import { useMobileAppViewport } from '../../app/mobileViewport.js'

export function isAlmostOutLocationTrackingEnabled(onboarding) {
  return locationCapabilities(householdLocationTrackingLevel(onboarding)).locationTrackingEnabled
}

export default function AlmostOutResponsive() {
  const policy = useHouseholdLocationTracking()
  const isMobileViewport = useMobileAppViewport()
  if (isMobileViewport) return <MobileAlmostOut locationTrackingEnabled={policy.locationTrackingEnabled} locationTrackingLevel={policy.level} />
  return <AlmostOutPage locationTrackingEnabled={policy.locationTrackingEnabled} locationTrackingLevel={policy.level} />
}
