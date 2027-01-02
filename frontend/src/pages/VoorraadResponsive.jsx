import Voorraad from './Voorraad.jsx'
import MobileVoorraad from './MobileVoorraad.jsx'
import useHouseholdLocationTracking from '../features/onboarding/useHouseholdLocationTracking.js'
import { householdLocationTrackingLevel, locationCapabilities } from '../features/onboarding/locationTrackingPolicy.js'
import { useMobileAppViewport } from '../app/mobileViewport.js'
import './voorraadResponsive.css'

export function isInventoryLocationTrackingEnabled(onboarding) {
  return locationCapabilities(householdLocationTrackingLevel(onboarding)).locationTrackingEnabled
}

export default function VoorraadResponsive() {
  const policy = useHouseholdLocationTracking()
  const isMobileViewport = useMobileAppViewport()
  if (isMobileViewport) return <MobileVoorraad locationTrackingEnabled={policy.locationTrackingEnabled} locationTrackingLevel={policy.level} />
  return (
    <div className="rz-inventory-presentation" data-location-tracking-level={policy.level} data-location-tracking={policy.locationTrackingEnabled ? 'enabled' : 'disabled'}>
      <Voorraad locationTrackingLevel={policy.level} />
    </div>
  )
}
