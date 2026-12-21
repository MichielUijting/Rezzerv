import { fetchJsonWithAuth } from '../../../lib/authSession.js'

const PRIVACY_SETTING_KEYS = [
  'share_with_retailers',
  'share_with_partners',
  'allow_smart_features',
  'allow_statistics',
  'allow_personal_offers',
  'allow_loyalty_import',
]

// The backend supplies all six current choices. Never substitute UI defaults
// for missing values or send unknown metadata back as consent.
function requireCompleteSettings(payload) {
  if (!payload || PRIVACY_SETTING_KEYS.some((key) => typeof payload[key] !== 'boolean')) {
    throw new Error('Privacy-instellingen zijn onvolledig. Laad de actuele instellingen opnieuw.')
  }
  return Object.fromEntries(PRIVACY_SETTING_KEYS.map((key) => [key, payload[key]]))
}

async function readSettingsResponse(response, fallback) {
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new Error(data?.detail || fallback)
  return { settings: requireCompleteSettings(data), message: data.settings_message }
}

export async function fetchPrivacyDataSharingSettings() {
  const response = await fetchJsonWithAuth('/api/settings/privacy-data-sharing')
  return (await readSettingsResponse(response, 'Privacy-instellingen konden niet worden geladen.')).settings
}

export async function updatePrivacyDataSharingSettings(payload) {
  const settings = requireCompleteSettings(payload)
  const response = await fetchJsonWithAuth('/api/settings/privacy-data-sharing', {
    method: 'PUT',
    body: JSON.stringify(settings),
  })
  return readSettingsResponse(response, 'Privacy-instellingen konden niet worden opgeslagen.')
}
