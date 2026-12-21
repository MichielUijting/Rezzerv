import { test, expect } from '@playwright/test'
import {
  attachConsoleErrorCollector,
  expectNoConsoleErrors,
} from './helpers/rezzervAssertions.js'

async function seedSession(page, { contextType = 'regular', isViewer = false } = {}) {
  await page.route('**/api/session', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        authenticated: true,
        user: { id: 'help-user', email: 'help@example.com' },
        user_id: 'help-user',
        email: 'help@example.com',
        active_household_id: contextType === 'regular' ? 'household-1' : '0',
        active_household_name: contextType === 'regular' ? 'Help huishouden' : 'Systeemhuishouden',
        context_type: contextType,
        role: isViewer ? 'viewer' : 'member',
        display_role: isViewer ? 'viewer' : 'member',
        permissions: {},
        supported_permissions: [],
        is_viewer: isViewer,
        is_platform_superuser: contextType === 'system',
        is_frontteam: false,
      }),
    })
  })
  await page.route('**/api/onboarding', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({}),
    })
  })
}

test.describe('Hulp & Over frontend-regressie', () => {
  test('regular viewer kan pagina lezen zonder versienummer en met canonical bestemmingslinks', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedSession(page, { contextType: 'regular', isViewer: true })

    await page.goto('/instellingen/hulp-over')

    await expect(page).toHaveURL(/\/instellingen\/hulp-over$/)
    await expect(page.getByTestId('settings-help-about-page')).toBeVisible()
    await expect(page.getByTestId('help-about-version')).toHaveCount(0)
    await expect(page.getByTestId('build-tag')).toHaveCount(0)
    await expect(page.getByTestId('help-about-support-link')).toHaveAttribute('href', '/meldingen')
    await expect(page.getByTestId('help-about-privacy-link')).toHaveAttribute('href', '/instellingen/privacy-datadeling')
    await expectNoConsoleErrors(consoleErrors)
  })

  test('Settings toont de Hulp & informatie-sectie met persoonlijke Hulp & Over-tegel', async ({ page }) => {
    await seedSession(page)

    await page.goto('/instellingen')

    await expect(page.getByTestId('settings-section-help')).toBeVisible()
    await expect(page.getByTestId('settings-tile-help-about')).toBeVisible()
    await expect(page.getByTestId('settings-tile-help-about')).toHaveAttribute('data-settings-scope', 'personal')
    await page.getByTestId('settings-tile-help-about').click()
    await expect(page).toHaveURL(/\/instellingen\/hulp-over$/)
    await expect(page.getByTestId('settings-help-about-page')).toBeVisible()
  })

  test('system context kan Hulp & Over rechtstreeks openen', async ({ page }) => {
    await seedSession(page, { contextType: 'system' })

    await page.goto('/instellingen/hulp-over')

    await expect(page).toHaveURL(/\/instellingen\/hulp-over$/)
    await expect(page.getByTestId('settings-help-about-page')).toBeVisible()
  })
})

test('privacykeuzes blijven ontoegankelijk bij ontbrekende serverstatus en laden veilig opnieuw', async ({ page }) => {
  await seedSession(page)
  const choices = {
    share_with_retailers: true,
    share_with_partners: false,
    allow_smart_features: true,
    allow_statistics: false,
    allow_personal_offers: false,
    allow_loyalty_import: true,
  }
  let loadPhase = 0
  let writes = 0
  let submitted
  await page.route('**/api/settings/privacy-data-sharing', async (route) => {
    if (route.request().method() === 'PUT') {
      writes += 1
      submitted = route.request().postDataJSON()
      await route.fulfill({ json: { ...submitted, settings_message: 'Privacy- en datadeelrechten opgeslagen.' } })
      return
    }
    if (loadPhase === 0) {
      await route.fulfill({ status: 503, json: { detail: 'Tijdelijk niet beschikbaar' } })
    } else if (loadPhase === 1) {
      await route.fulfill({ json: { share_with_retailers: false } })
    } else {
      await route.fulfill({ json: { ...choices, user_email: 'help@example.com' } })
    }
  })
  await page.goto('/instellingen/privacy-datadeling')
  const error = page.getByTestId('app-feedback-error')
  await expect(error).toContainText('Tijdelijk niet beschikbaar')
  await error.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(page.getByTestId('privacy-settings-save')).toHaveCount(0)
  await expect(page.getByTestId('privacy-setting-share_with_retailers')).toHaveCount(0)
  loadPhase = 1
  await page.getByTestId('privacy-settings-retry').click()
  await expect(error).toContainText('onvolledig')
  await error.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(page.getByTestId('privacy-settings-save')).toHaveCount(0)
  expect(writes).toBe(0)
  loadPhase = 2
  await page.getByTestId('privacy-settings-retry').click()
  await expect(page.getByTestId('privacy-setting-share_with_retailers')).toBeChecked()
  await expect(page.getByTestId('privacy-setting-allow_loyalty_import')).toBeChecked()
  await expect(page.getByTestId('privacy-settings-save')).toBeDisabled()
  await page.getByTestId('privacy-setting-allow_statistics').check()
  // Revoking an existing choice preserves all unrelated choices.
  await page.getByTestId('privacy-setting-share_with_retailers').uncheck()
  await page.getByTestId('privacy-settings-save').click()
  await expect.poll(() => writes).toBe(1)
  expect(submitted).toEqual({ ...choices, allow_statistics: true, share_with_retailers: false })
  await expect(page.getByTestId('app-feedback-success')).toContainText('opgeslagen')
})
