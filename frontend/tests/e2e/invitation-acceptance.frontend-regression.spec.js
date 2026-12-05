import { test, expect } from '@playwright/test'

const wrongAccountToken = 'ui-wrong-account-token'
const newAccountToken = 'ui-new-account-token'

test('invitation keeps its token while switching away from the wrong authenticated account', async ({ page }) => {
  let logoutCalled = false

  await page.route(`**/api/household/invitations/accept/${wrongAccountToken}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'pending',
        household_name: 'Samen thuis',
        invitee_email_masked: 'u***r@example.com',
        account_exists: true,
        expires_at: '2099-01-01T00:00:00+00:00',
        authenticated: true,
        authenticated_email_matches: false,
      }),
    })
  })

  await page.route('**/api/auth/logout', async (route) => {
    logoutCalled = true
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' })
  })

  await page.goto(`/uitnodiging/${wrongAccountToken}`)
  await expect(page.getByTestId('invitation-acceptance-page')).toBeVisible()
  await expect(page.getByTestId('invitation-wrong-account-actions')).toBeVisible()
  await expect(page.getByTestId('invitation-accept-current')).toHaveCount(0)

  await page.getByTestId('invitation-use-another-account').click()
  await expect(page).toHaveURL(new RegExp(`/uitnodiging/${wrongAccountToken}$`))
  await expect(page.getByTestId('invitation-login-form')).toBeVisible()
  expect(logoutCalled).toBe(true)
})

test('new-account invitation UI posts only to invitation-specific registration', async ({ page }) => {
  let registrationPayload = null
  let genericRegistrationCalled = false

  await page.route(`**/api/household/invitations/accept/${newAccountToken}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'pending',
        household_name: 'Samen thuis',
        invitee_email_masked: 'n********n@example.com',
        account_exists: false,
        expires_at: '2099-01-01T00:00:00+00:00',
        authenticated: false,
        authenticated_email_matches: false,
      }),
    })
  })

  await page.route(`**/api/household/invitations/accept/${newAccountToken}/register`, async (route) => {
    registrationPayload = route.request().postDataJSON()
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        context_type: 'regular',
        user_id: 'new-person-id',
        email: 'new-person@example.com',
        active_household_id: 'hh-invite',
        active_household_name: 'Samen thuis',
        role: 'member',
        is_frontteam: false,
        is_superuser: false,
        invitation_accepted: true,
      }),
    })
  })

  await page.route('**/api/auth/register', async (route) => {
    genericRegistrationCalled = true
    await route.abort()
  })

  await page.goto(`/uitnodiging/${newAccountToken}`)
  await expect(page.getByTestId('invitation-register-form')).toBeVisible()
  await expect(page.getByTestId('invitation-household-readonly')).toHaveValue('Samen thuis')
  await expect(page.getByTestId('invitation-household-readonly')).not.toBeEditable()
  await expect(page.getByText('er wordt geen extra leeg huishouden aangemaakt', { exact: false })).toBeVisible()

  await page.getByTestId('invitation-register-email').fill('new-person@example.com')
  await page.getByTestId('invitation-register-password').fill('NewPersonPassword123')
  await page.getByTestId('invitation-register-password-repeat').fill('NewPersonPassword123')

  const requestPromise = page.waitForRequest((request) => (
    request.method() === 'POST'
      && request.url().includes(`/api/household/invitations/accept/${newAccountToken}/register`)
  ))
  await page.getByTestId('invitation-register-submit').click()
  await requestPromise

  expect(registrationPayload).toEqual({
    email: 'new-person@example.com',
    password: 'NewPersonPassword123',
  })
  expect(genericRegistrationCalled).toBe(false)
})


test('invitation registration refuses onboarding when the new server session belongs to another user', async ({ page }) => {
  const token = 'session-mismatch-invitation'
  await page.route('**/api/household/invitations/accept/' + token, route => route.fulfill({
    json: { household_name: 'Samen thuis', account_exists: false, authenticated: false, authenticated_email_matches: false },
  }))
  await page.route('**/api/household/invitations/accept/' + token + '/register', route => route.fulfill({
    status: 201,
    json: { store_onboarding_required: true, user_id: 'invited-user', active_household_id: 'invited-household' },
  }))
  await page.route('**/api/session', route => route.fulfill({
    json: { user_id: 'other-user', context_type: 'regular', active_household_id: 'invited-household', role: 'member' },
  }))
  await page.goto('/uitnodiging/' + token)
  await page.getByTestId('invitation-register-email').fill('new-invitee@example.com')
  await page.getByTestId('invitation-register-password').fill('NewPersonPassword123')
  await page.getByTestId('invitation-register-password-repeat').fill('NewPersonPassword123')
  await page.getByTestId('invitation-register-submit').click()
  await expect(page.getByTestId('invitation-error')).toContainText('sessie kon niet worden bevestigd')
  await expect(page).toHaveURL(new RegExp('/uitnodiging/' + token + '$'))
  await expect(page.getByTestId('store-onboarding-selection')).toHaveCount(0)
})

async function mockInvitedOnboardingApi(page, { failStoreReads = 0, failProfileReads = 0 } = {}) {
  let storeReads = 0
  let profileReads = 0
  let storeRecovered = false
  let profileRecovered = false
  // Only test routing and rendering; the separate PostgreSQL P0 authority
  // exercises actual registration, cookies, memberships and personal scope.
  await page.route('**/api/**', route => route.fulfill({ json: {} }))
  await page.route('**/api/session', route => route.fulfill({
    json: { user_id: 'invited-user', email: 'invited@example.com', context_type: 'regular',
      active_household_id: 'invited-house', role: 'member' },
  }))
  await page.route('**/api/onboarding', route => {
    profileReads += 1
    if (failProfileReads && !profileRecovered) return route.fulfill({
      status: 503, json: { detail: 'Tijdelijke fout bij onboardingstatus' },
    })
    return route.fulfill({ json: { onboarding_status: 'completed', can_manage: false } })
  })
  await page.route('**/api/onboarding/stores', route => {
    storeReads += 1
    if (failStoreReads && !storeRecovered) return route.fulfill({
      status: 503, json: { detail: 'Tijdelijke fout bij winkelkeuze' },
    })
    return route.fulfill({
      json: { available: true, personal: true, pending: true, selected: [], results: {} },
    })
  })
  await page.route('**/api/household', route => route.fulfill({
    json: { id: 'invited-house', naam: 'Samen thuis' },
  }))
  await page.route('**/api/store-providers', route => route.fulfill({ json: [] }))
  await page.route('**/api/receipts/retailers/ah/status', route => route.fulfill({
    json: { connected: false, persistence: 'encrypted_database' },
  }))
  await page.route('**/api/receipts/retailers/lidl/import-window', route => route.fulfill({
    json: { from_date: '2026-01-01' },
  }))
  await page.route('**/api/receipts/retailers/last-updated', route => route.fulfill({
    json: { dates: {} },
  }))
  return {
    counts: () => ({ storeReads, profileReads }),
    restoreStore: () => { storeRecovered = true },
    restoreProfile: () => { profileRecovered = true },
  }
}

test('failed retailer progress read shows retry instead of falsely ending onboarding', async ({ page }) => {
  const api = await mockInvitedOnboardingApi(page, { failStoreReads: 1 })
  await page.goto('/onboarding/winkels')
  await expect(page.getByTestId('store-onboarding-route-error')).toContainText('Tijdelijke fout bij winkelkeuze')
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  await expect(page.getByTestId('store-onboarding-unavailable')).toHaveCount(0)
  api.restoreStore()
  await page.getByTestId('store-onboarding-route-retry').click()
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  for (const retailer of ['ah', 'jumbo', 'lidl']) {
    await expect(page.getByTestId('onboarding-select-' + retailer)).toBeVisible()
  }
  expect(api.counts().storeReads).toBeGreaterThanOrEqual(2)
})

test('temporary household onboarding lookup failure preserves the active member session', async ({ page }) => {
  const api = await mockInvitedOnboardingApi(page, { failProfileReads: 1 })
  await page.goto('/onboarding/winkels')
  await expect(page.getByTestId('onboarding-status-load-error')).toContainText('Tijdelijke fout bij onboardingstatus')
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  api.restoreProfile()
  await page.getByTestId('onboarding-status-load-error').getByRole('button', { name: 'Opnieuw proberen' }).click()
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  await expect(page.getByTestId('store-onboarding-unavailable')).toHaveCount(0)
  expect(api.counts().profileReads).toBeGreaterThanOrEqual(2)
})

test('standalone startup resumes only a valid prepared invitation', async ({ page }) => {
  const token = 'a'.repeat(43)
  await page.addInitScript(() => {
    const original = window.matchMedia.bind(window)
    window.matchMedia = query => query === '(display-mode: standalone)' ? { matches: true } : original(query)
  })
  await page.route('**/api/household/invitations/accept/resume-install', route => route.fulfill({
    json: { invitation_path: '/uitnodiging/' + token },
  }))
  await page.route('**/api/household/invitations/accept/' + token, route => route.fulfill({
    json: { status: 'pending', household_name: 'Samen thuis', account_exists: false, authenticated: false, invitee_email_masked: 'a***@example.com' },
  }))
  await page.goto('/')
  await expect(page.getByTestId('invitation-household-readonly')).toHaveValue('Samen thuis')
  await expect(page.getByTestId('invitation-register-form')).toBeVisible()
  await expect(page.getByTestId('invitation-already-installed')).toBeVisible()
})


test('compact invitation keeps browser registration available and reveals install steps only after consent', async ({ page }) => {
  const token = 'compact-install-invitation'
  let prepareCalls = 0
  await page.addInitScript(() => {
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true })
  })
  await page.route('**/api/household/invitations/accept/' + token, route => route.fulfill({
    json: { household_name: 'Samen thuis', account_exists: false, authenticated: false },
  }))
  await page.route('**/api/household/invitations/accept/' + token + '/prepare-install', route => {
    prepareCalls += 1
    expect(route.request().method()).toBe('POST')
    expect(route.request().headers()['x-inhuis-install']).toBe('1')
    return route.fulfill({ json: { ok: true } })
  })
  await page.goto('/uitnodiging/' + token)
  await expect(page.getByTestId('invitation-register-form')).toBeVisible()
  await expect(page.getByTestId('invitation-install-resume-hint')).toHaveCount(0)
  await expect(page.getByTestId('invitation-install-manual')).toHaveCount(0)
  expect(prepareCalls).toBe(0)
  await page.getByTestId('invitation-prepare-install').click()
  await expect(page.getByTestId('invitation-install-resume-hint')).toBeVisible()
  await expect(page.getByTestId('invitation-register-form')).toBeVisible()
  expect(prepareCalls).toBe(1)
})
