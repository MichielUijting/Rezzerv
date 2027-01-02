// The backend household product configuration is the authority.
// UI consumers use these capabilities; they never infer them from existing locations.
export const LOCATION_NONE = 'none'
export const LOCATION_GLOBAL = 'global'
export const LOCATION_EXACT = 'exact'

export function normalizeLocationTrackingLevel(value, fallback = LOCATION_NONE) {
  const level = String(value ?? '').trim().toLowerCase()
  return [LOCATION_NONE, LOCATION_GLOBAL, LOCATION_EXACT].includes(level) ? level : fallback
}

export function householdLocationTrackingLevel(onboarding, context = {}) {
  // Preserve the existing system/management context presentation.
  if (context?.context_type && context.context_type !== 'regular') return LOCATION_EXACT
  return normalizeLocationTrackingLevel(onboarding?.product_configuration?.location_tracking_level)
}

export function locationCapabilities(level) {
  const mode = normalizeLocationTrackingLevel(level)
  return { level: mode, locationTrackingEnabled: mode !== LOCATION_NONE, sublocationTrackingEnabled: mode === LOCATION_EXACT }
}

export function locationColumnVisible(key, level) {
  const { locationTrackingEnabled, sublocationTrackingEnabled } = locationCapabilities(level)
  if (['locatie', 'location'].includes(key)) return locationTrackingEnabled
  if (['sublocatie', 'sublocation'].includes(key)) return sublocationTrackingEnabled
  return true
}

export function visibleLocationColumns(columns, level) {
  return columns.filter(column => locationColumnVisible(column.key, level))
}

export function locationLabelForLevel(location, sublocation, level, fallback = '—') {
  const { locationTrackingEnabled, sublocationTrackingEnabled } = locationCapabilities(level)
  if (!locationTrackingEnabled) return fallback
  return [String(location ?? '').trim(), ...(sublocationTrackingEnabled ? [String(sublocation ?? '').trim()] : [])].filter(Boolean).join(' / ') || fallback
}

// New purchases must not send hidden location values; existing data is not changed.
export function purchaseLocationFields(form, level, availableSublocations = []) {
  const { locationTrackingEnabled, sublocationTrackingEnabled } = locationCapabilities(level)
  const space = locationTrackingEnabled ? String(form?.location || '').trim() : ''
  const sub = sublocationTrackingEnabled ? String(form?.sublocation || '').trim() : ''
  if (locationTrackingEnabled && !space) throw new Error('Locatie is verplicht')
  if (sublocationTrackingEnabled && availableSublocations.length > 0 && !sub) throw new Error('Sublocatie is verplicht')
  return { space_name: space || null, sublocation_name: sub || null }
}
