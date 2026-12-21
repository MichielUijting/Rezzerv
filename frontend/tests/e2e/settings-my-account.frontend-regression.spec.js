import { test, expect } from '@playwright/test'
import {
  attachConsoleErrorCollector,
  expectNoConsoleErrors,
} from './helpers/rezzervAssertions.js'

async function seedRegularAccountSession(page) {
  await page.route('**/api/session', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        authenticated: true,
        user: { id: 'account-user', email: 'account@example.com' },
        user_id: 'account-user',
        email: 'account@example.com',
        active_household_id: 'household-1',
        active_household_name: 'Account huishouden',
        context_type: 'regular',
        role: 'member',
        display_role: 'member',
        permissions: {},
        supported_permissions: [],
        is_viewer: false,
        is_platform_superuser: false,
        is_frontteam: false,
      }),
    })
  })
  await page.route('**/api/account/profile', async (route) => {
    if (route.request().method() === 'PUT') {
      const payload = await route.request().postDataJSON()
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          email: 'account@example.com',
          display_name: payload?.display_name || 'Account gebruiker',
          message: 'Naam opgeslagen.',
        }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        email: 'account@example.com',
        display_name: 'Account gebruiker',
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

test.describe('Mijn account frontend-regressie', () => {
  test('regular gebruiker ziet eigen e-mail en kan wachtwoord wijzigen', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedRegularAccountSession(page)
    let changePayload = null

    await page.route('**/api/account/password', async (route) => {
      changePayload = await route.request().postDataJSON()
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          password_updated: true,
          other_active_sessions_revoked: 2,
          message: 'Wachtwoord gewijzigd. Andere actieve sessies zijn ingetrokken.',
          context_type: 'regular',
        }),
      })
    })

    await page.goto('/instellingen/mijn-account')
    await expect(page).toHaveURL(/\/instellingen\/mijn-account$/)
    await expect(page.getByTestId('settings-my-account-page')).toBeVisible()
    await expect(page.getByTestId('my-account-email')).toHaveValue('account@example.com')
    await expect(page.getByTestId('my-account-email')).toHaveAttribute('readonly', '')

    await page.getByTestId('my-account-current-password').fill('HuidigWachtwoord123!')
    await page.getByTestId('my-account-new-password').fill('NieuwWachtwoord456!')
    await page.getByTestId('my-account-new-password-repeat').fill('NieuwWachtwoord456!')
    await page.getByTestId('my-account-password-submit').click()

    await expect.poll(() => changePayload).toEqual({
      current_password: 'HuidigWachtwoord123!',
      new_password: 'NieuwWachtwoord456!',
    })
    await expect(page.getByTestId('app-feedback-success')).toContainText('Wachtwoord gewijzigd')
    await expect(page.getByTestId('my-account-current-password')).toHaveValue('')
    await expect(page.getByTestId('my-account-new-password')).toHaveValue('')
    await expect(page.getByTestId('my-account-new-password-repeat')).toHaveValue('')
    await expectNoConsoleErrors(consoleErrors)
  })

  test('client validatie voorkomt mismatch en backendfout blijft zichtbaar', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedRegularAccountSession(page)
    let apiCalls = 0

    await page.route('**/api/account/password', async (route) => {
      apiCalls += 1
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Huidig wachtwoord is onjuist' }),
      })
    })

    await page.goto('/instellingen/mijn-account')
    await page.getByTestId('my-account-current-password').fill('VerkeerdWachtwoord123!')
    await page.getByTestId('my-account-new-password').fill('NieuwWachtwoord456!')
    await page.getByTestId('my-account-new-password-repeat').fill('AnderWachtwoord789!')
    await page.getByTestId('my-account-password-submit').click()

    await expect(page.getByTestId('app-feedback-error')).toContainText('De nieuwe wachtwoorden zijn niet gelijk.')
    await page.getByTestId('app-feedback-error').getByRole('button', { name: 'OK', exact: true }).click()
    expect(apiCalls).toBe(0)

    await page.getByTestId('my-account-new-password-repeat').fill('NieuwWachtwoord456!')
    await page.getByTestId('my-account-password-submit').click()
    await expect.poll(() => apiCalls).toBe(1)
    await expect(page.getByTestId('app-feedback-error')).toContainText('Huidig wachtwoord is onjuist')

    const unexpectedConsoleErrors = consoleErrors.filter((entry) => !(
      entry.includes('400 (Bad Request)')
      && entry.includes('/api/account/password')
    ))
    await expectNoConsoleErrors(unexpectedConsoleErrors)
  })
})

test('accountverwijdering vereist een geldig voorbeeld en expliciete serverbevestiging', async ({ page }) => {
  await seedRegularAccountSession(page)
  let validPreview = false
  let deleteCalls = 0
  await page.route('**/api/account/deletion-preview', async (route) => {
    await route.fulfill({ json: !validPreview ? {} : {
      account_will_be_deleted: true, households_to_keep: 1, households_to_delete: 0,
    } })
  })
  // No real account or data is deleted in this browser regression.
  await page.route('**/api/account', async (route) => {
    expect(route.request().method()).toBe('DELETE')
    deleteCalls += 1
    expect(route.request().postDataJSON()).toEqual({
      current_password: 'Testwachtwoord123!',
      confirmation: 'VERWIJDER MIJN ACCOUNT',
    })
    await route.fulfill({ json: { message: 'Onbevestigde respons' } })
  })
  await page.goto('/instellingen/mijn-account')
  await expect(page.getByTestId('account-deletion-panel')).toBeVisible()
  await page.getByTestId('account-delete-open').click()
  const overlay = page.getByTestId('app-feedback-error')
  await expect(overlay).toContainText('konden niet worden bevestigd')
  await overlay.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(page.getByTestId('account-delete-submit')).toBeDisabled()
  expect(deleteCalls).toBe(0)
  await page.getByTestId('account-delete-form').getByRole('button', { name: 'Annuleren' }).click()
  validPreview = true
  await page.getByTestId('account-delete-open').click()
  await expect(page.getByTestId('account-deletion-preview')).toContainText('1 huishouden(s) blijven behouden')
  await page.getByTestId('account-delete-password').fill('Testwachtwoord123!')
  await page.getByTestId('account-delete-confirmation').fill('VERWIJDER MIJN ACCOUNT')
  await page.getByTestId('account-delete-submit').click()
  await expect(overlay).toContainText('heeft de accountverwijdering niet bevestigd')
  await overlay.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(page).toHaveURL(/\/instellingen\/mijn-account$/)
  await expect(page.getByTestId('account-delete-submit')).toBeDisabled()
  await expect(page.getByTestId('account-delete-password')).toHaveValue('')
  expect(deleteCalls).toBe(1)
})
