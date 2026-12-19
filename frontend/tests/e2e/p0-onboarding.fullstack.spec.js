import { test, expect } from '@playwright/test'

const email = process.env.PLAYWRIGHT_L4_ONBOARDING_EMAIL
const password = process.env.PLAYWRIGHT_L4_ONBOARDING_PASSWORD
const householdName = process.env.PLAYWRIGHT_L4_ONBOARDING_HOUSEHOLD

function required(name, value) {
  if (!String(value || '').trim()) throw new Error(`${name} ontbreekt voor L4-01`)
  return String(value).trim()
}

test('L4-01 one-screen registration -> Wat Inhuis defaults -> stores -> usable app', async ({ page, browser }) => {
  const accountEmail = required('PLAYWRIGHT_L4_ONBOARDING_EMAIL', email)
  const accountPassword = required('PLAYWRIGHT_L4_ONBOARDING_PASSWORD', password)
  const expectedHouseholdName = required('PLAYWRIGHT_L4_ONBOARDING_HOUSEHOLD', householdName)

  await page.goto('/registreren')
  await expect(page.getByTestId('register-page')).toBeVisible()
  await expect(page.getByTestId('register-quick-start-defaults')).toContainText('Wat Inhuis · Aantallen · Alleen')
  await expect(page.getByTestId('register-password-repeat')).toHaveCount(0)
  const householdField = page.getByTestId('register-household-name')
  await expect(householdField).toHaveValue('')
  await expect(householdField).toHaveAttribute('placeholder', 'Mijn huishouden')
  await householdField.pressSequentially('H')
  await expect(householdField).toHaveValue('H')
  await householdField.fill('')
  await expect(householdField).toHaveValue('')
  expect(await householdField.evaluate((field) => field.matches(':placeholder-shown'))).toBe(true)
  expect(await householdField.evaluate((field) => field.validity.valueMissing)).toBe(true)

  // The user enters account credentials and a household name explicitly.
  // Inhuis does not navigate through separate onboarding forms or reload the document.
  await page.evaluate(() => { window.__l4RegistrationDocumentMarker = 'single-page-registration' })
  const followUpPosts = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && /\/api\/onboarding\//.test(request.url())) {
      followUpPosts.push(request.url())
    }
  })
  await page.getByTestId('register-email').fill(accountEmail)
  await page.getByTestId('register-password').fill(accountPassword)
  await page.getByTestId('register-household-name').fill(expectedHouseholdName)

  const registrationResponsePromise = page.waitForResponse((response) => (
    response.url().includes('/api/auth/register')
    && response.request().method() === 'POST'
  ))
  await page.getByTestId('register-submit').click()
  const registrationResponse = await registrationResponsePromise
  expect(registrationResponse.status()).toBe(201)
  const registration = await registrationResponse.json()
  expect(registration.onboarding?.onboarding_status).toBe('completed')
  expect(registration.onboarding?.primary_use_case).toBe('wat_inhuis')
  expect(registration.onboarding?.household_usage_mode).toBe('alone')
  expect(registration.onboarding?.household_name).toBe(expectedHouseholdName)
  expect(registration.onboarding?.product_configuration?.inventory_tracking_level).toBe('quantity')
  expect(registration.onboarding?.product_configuration?.receipt_processing_enabled).toBe(true)
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  expect(await page.evaluate(() => window.__l4RegistrationDocumentMarker)).toBe('single-page-registration')
  expect(followUpPosts).toEqual([])

  const onboardingResponse = await page.request.get('/api/onboarding')
  expect(onboardingResponse.ok()).toBeTruthy()
  const initial = await onboardingResponse.json()
  expect(initial.onboarding_status).toBe('completed')
  expect(initial.household_usage_mode).toBe('alone')

  // The new, separate choice screen keeps an independently persisted decision
  // for each available retailer; it does not reuse the settings overview.
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  await expect(page.getByTestId('receipt-connections-overview-table')).toHaveCount(0)
  await expect(page.getByTestId('onboarding-store-arrow')).toHaveCount(0)
  for (const retailer of ['ah', 'jumbo', 'lidl']) {
    await expect(page.getByTestId('onboarding-select-' + retailer)).toBeVisible()
    await expect(page.getByTestId('onboarding-store-row-' + retailer)).toHaveAttribute('data-result', 'neutral')
  }
  for (const [code, mark] of [['ah', 'ah'], ['jumbo', 'J'], ['lidl', 'L']]) {
    await expect(page.getByTestId('onboarding-store-mark-' + code)).toHaveText(mark)
  }
  for (const width of [390, 320, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    const selection = page.getByTestId('store-onboarding-selection')
    // Changing viewport may remount the responsive shell and reload store selection.
    // Wait for the actual table, not the temporary loading panel with the same route.
    const table = selection.locator('table')
    const headers = table.locator('thead th')
    await expect(table).toBeVisible()
    await expect(headers).toHaveCount(3)
    for (let index = 0; index < 3; index++) {
      await expect(headers.nth(index)).toHaveCSS('color', 'rgb(255, 255, 255)')
    }
    await expect.poll(async () => {
      const box = await table.boundingBox()
      return box ? box.x + box.width : Infinity
    }).toBeLessThanOrEqual(width + 1)
    const later = page.getByTestId('onboarding-stores-later')
    await expect(later).toBeVisible()
    await expect.poll(async () => {
      const box = await later.boundingBox()
      return box ? box.x + box.width : Infinity
    }).toBeLessThanOrEqual(width + 1)
  }
  // Checkbox clicks never persist or refresh; several shops can be picked
  // immediately, then adjusted locally before one explicit confirmation.
  const selectionWrites = []
  page.on('request', request => {
    if (request.url().includes('/api/onboarding/stores/selection') && request.method() === 'PUT') {
      selectionWrites.push(JSON.parse(request.postData()))
    }
  })
  await page.evaluate(() => { window.__inhuisSelectionPageMarker = 'same-document' })
  for (const code of ['ah', 'jumbo', 'lidl']) {
    await page.getByTestId('onboarding-store-row-' + code).locator('label').click()
    await expect(page.getByTestId('onboarding-select-' + code)).toBeChecked()
    expect(await page.evaluate(() => window.__inhuisSelectionPageMarker)).toBe('same-document')
  }
  expect(selectionWrites).toEqual([])
  expect(await page.evaluate(() => window.__inhuisSelectionPageMarker)).toBe('same-document')
  let selectionResponse = await page.request.get('/api/onboarding/stores')
  expect(selectionResponse.status()).toBe(200)
  expect(await selectionResponse.json()).toMatchObject({
    available: true, selected: [], results: {}, personal: true, pending: true,
  })
  for (const code of ['ah', 'jumbo']) {
    await page.getByTestId('onboarding-store-row-' + code).locator('label').click()
    await expect(page.getByTestId('onboarding-select-' + code)).not.toBeChecked()
  }
  await expect(page.getByTestId('onboarding-select-lidl')).toBeChecked()
  expect(selectionWrites).toEqual([])

  // Use the real server: no request interception in this full-stack authority.
  const savedSelection = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/onboarding/stores/selection' &&
    response.request().method() === 'PUT')
  await page.getByTestId('onboarding-stores-start').click()
  const savedResponse = await savedSelection
  expect(savedResponse.ok()).toBeTruthy()
  expect(selectionWrites).toEqual([{ selected: ['lidl'] }])
  await expect(page.getByTestId('onboarding-transport-unavailable')).toBeVisible()
  await expect(page.getByTestId('lidl-digital-receipts')).toHaveCount(0)
  await expect(page.getByTestId('lidl-bookmarklet-help')).toHaveCount(0)
  expect(await page.evaluate(() => window.__inhuisSelectionPageMarker)).toBe('same-document')
  selectionResponse = await page.request.get('/api/onboarding/stores')
  expect(selectionResponse.status()).toBe(200)
  expect(await selectionResponse.json()).toMatchObject({
    available: true, selected: ['lidl'], results: {}, personal: true, pending: true,
  })
  await page.reload()
  await expect(page.getByTestId('onboarding-select-ah')).not.toBeChecked()
  await expect(page.getByTestId('onboarding-select-lidl')).toBeChecked()
  await expect(page.getByTestId('onboarding-select-jumbo')).not.toBeChecked()

  // Historical receipt counts remain an independent, scoped read-only source;
  // queued browser transfers are never represented as automatically connected.
  const historyResponse = await page.request.get('/api/receipts/retailers/history-progress')
  expect(historyResponse.ok()).toBeTruthy()
  const history = await historyResponse.json()
  expect(history.history_cutover_enabled).toBe(true)
  expect(history.complete_retailer_history_known).toBe(false)
  expect(history.providers.map(row => row.code)).toEqual(['ah', 'lidl', 'jumbo'])
  for (const row of history.providers) {
    expect(row.kassa_receipts).toBe(0)
    expect(row.historical_receipts).toBe(0)
    expect(row.queue_pending).toBe(0)
    expect(row.queue_processing).toBe(0)
    expect(row.historical_line_count).toBe(0)
    expect(row.physical_candidate_line_count).toBe(0)
    expect(row.directly_linked_line_count).toBe(0)
    expect(row.unlinked_physical_line_count).toBe(0)
    expect(row.uncertain_line_count).toBe(0)
    const evidenceResponse = await page.request.get(
      '/api/receipts/retailers/history-evidence?provider=' + row.code,
    )
    expect(evidenceResponse.status()).toBe(200)
    expect(await evidenceResponse.json()).toMatchObject({ provider: row.code, items: [] })
  }
  // Later never blocks Home, even when stores remain selected.
  await page.getByTestId('onboarding-stores-later').click()
  await expect(page).toHaveURL(/\/home$/)
  await expect(page.getByTestId('first-use-dashboard-guide')).toHaveCount(0)
  // Even an obsolete link must never render the deleted dashboard guide.
  await page.goto('/home?wegwijs=1')
  await expect(page.getByTestId('first-use-dashboard-guide')).toHaveCount(0)
  await page.goto('/home')
  await expect(page.getByTestId('dynamic-home-navigation')).toBeVisible()
  await expect(page.getByTestId('home-tile-voorraad')).toBeVisible()
  await expect(page.getByTestId('home-tile-bijna-op')).toBeVisible()
  await expect(page.getByTestId('home-tile-winkelen')).toBeVisible()
  await expect(page.getByTestId('home-tile-locaties')).toHaveCount(0)

  await page.goto('/instellingen')
  await expect(page.getByTestId('settings-page')).toHaveAttribute('data-settings-mode', 'dynamic')
  await expect(page.getByTestId('settings-active-profile')).toContainText('Wat Inhuis')
  await expect(page.getByTestId('settings-active-profile')).toContainText('Voorraad met aantallen')
  await expect(page.getByTestId('settings-active-profile')).toContainText('Bijna op')
  await expect(page.getByTestId('settings-active-profile')).toContainText('Winkelen')
  await expect(page.getByTestId('settings-tile-locations')).toHaveCount(0)

  const capabilitiesResponse = await page.request.get('/api/onboarding/capabilities')
  expect(capabilitiesResponse.ok()).toBeTruthy()
  const capabilities = await capabilitiesResponse.json()
  expect(capabilities.primary_use_case).toBe('wat_inhuis')
  expect(capabilities.active_use_cases).toEqual(['wat_inhuis'])
  expect(capabilities.onboarding_status).toBe('completed')
  expect(capabilities.household_name).toBe(expectedHouseholdName)
  expect(capabilities.product_configuration.inventory_tracking_level).toBe('quantity')
  expect(capabilities.product_configuration.location_tracking_level).toBe('none')
  expect(capabilities.product_configuration.almost_out_enabled).toBe(true)
  expect(capabilities.product_configuration.shopping_enabled).toBe(true)

  const sessionResponse = await page.request.get('/api/session')
  expect(sessionResponse.ok()).toBeTruthy()
  const session = await sessionResponse.json()
  expect(session.email).toBe(accountEmail.toLowerCase())
  expect(session.context_type).toBe('regular')
  expect(session.role).toBe('admin')

  // Opt-out belongs to the account and cannot reopen completed onboarding.
  const deferred = await page.request.get('/api/onboarding/stores')
  expect(deferred.ok()).toBeTruthy()
  expect(await deferred.json()).toMatchObject({ available: true, selected: [], results: {}, personal: true, pending: false })
  await page.goto('/onboarding/winkels')
  await expect(page).toHaveURL(/\/home$/)

  const mobileContext = await browser.newContext({ baseURL: new URL(page.url()).origin })
  try {
    const mobilePage = await mobileContext.newPage()
    // The same server-owned onboarding must not open a manual retailer flow
    // on a touch-sized browser lacking the automatic bridge.
    await mobilePage.addInitScript(() => {
      Object.defineProperty(navigator, 'userAgent', {
        configurable: true,
        get: () => 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/130.0.0.0 Mobile Safari/537.36',
      })
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText: async value => { window.__inhuisCopiedBookmarklet = value } },
      })
    })
    await mobilePage.setViewportSize({ width: 390, height: 844 })
    await mobilePage.goto('/registreren')
    await mobilePage.getByTestId('register-email').fill(accountEmail.replace('@', '+mobile@'))
    await mobilePage.getByTestId('register-password').fill(accountPassword)
    await mobilePage.getByTestId('register-household-name').fill(expectedHouseholdName + ' mobiel')
    const mobileRegistration = mobilePage.waitForResponse(response => response.url().includes('/api/auth/register') && response.request().method() === 'POST')
    await mobilePage.getByTestId('register-submit').click()
    expect((await mobileRegistration).status()).toBe(201)
    await expect(mobilePage).toHaveURL(/\/onboarding\/winkels$/)
    // Mobile fallback is exercised on its own new account, not by reopening completed onboarding.
    await expect(mobilePage.getByTestId('onboarding-select-lidl')).not.toBeChecked()
    const deferredResponse = await mobilePage.request.get('/api/onboarding/stores')
    expect(deferredResponse.ok()).toBeTruthy()
    expect(await deferredResponse.json()).toMatchObject({ available: true, selected: [], results: {}, personal: true, pending: true })
    await mobilePage.getByTestId('onboarding-store-row-lidl').locator('label').click()
    await expect(mobilePage.getByTestId('onboarding-select-lidl')).toBeChecked()
    await mobilePage.getByTestId('onboarding-store-row-lidl').locator('label').click()
    await expect(mobilePage.getByTestId('onboarding-select-lidl')).not.toBeChecked()
    await mobilePage.getByTestId('onboarding-store-row-lidl').locator('label').click()
    await expect(mobilePage.getByTestId('onboarding-select-lidl')).toBeChecked()
    await mobilePage.getByTestId('onboarding-stores-start').click()
    await expect(mobilePage.getByTestId('onboarding-transport-unavailable')).toBeVisible()
    await expect(mobilePage.getByTestId('lidl-bookmarklet-help')).toHaveCount(0)
    await expect(mobilePage.getByTestId('lidl-digital-receipts')).toHaveCount(0)
    expect(await mobilePage.evaluate(() => window.__inhuisCopiedBookmarklet)).toBeUndefined()
    await expect.poll(async () => (await (await mobilePage.request.get('/api/onboarding/stores')).json()).selected).toEqual(['lidl'])
    expect(await (await mobilePage.request.get('/api/onboarding/stores')).json()).toMatchObject({results: {}, pending: true})
    await mobilePage.reload()
    await expect(mobilePage.getByTestId('onboarding-select-lidl')).toBeChecked()
    await expect(mobilePage.getByTestId('onboarding-transport-unavailable')).toBeVisible()
    await expect(mobilePage.getByTestId('lidl-bookmarklet-help')).toHaveCount(0)
    expect(await mobilePage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2)).toBe(true)
    await mobilePage.getByTestId('onboarding-stores-later').click()
    await expect(mobilePage).toHaveURL(/\/home$/)
    await expect(mobilePage.getByTestId('first-use-dashboard-guide')).toHaveCount(0)
    } finally {
    await mobileContext.close()
  }
  console.log('P0_L4_01_ONBOARDING_BROWSER_GREEN')
})
