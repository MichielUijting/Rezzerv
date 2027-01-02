import { chooseInhuisOption, openInhuisSelect } from './helpers/inhuisSelect.js'
import { createHash } from 'node:crypto'
import { writeFileSync } from 'node:fs'
import { test, expect } from '@playwright/test'

const adminEmail = process.env.PLAYWRIGHT_L4_MEMBERSHIP_ADMIN_EMAIL
const memberEmail = process.env.PLAYWRIGHT_L4_MEMBERSHIP_MEMBER_EMAIL
const password = process.env.PLAYWRIGHT_L4_MEMBERSHIP_PASSWORD
const adminHousehold = process.env.PLAYWRIGHT_L4_MEMBERSHIP_ADMIN_HOUSEHOLD
const memberHousehold = process.env.PLAYWRIGHT_L4_MEMBERSHIP_MEMBER_HOUSEHOLD
const resendSinkUrl = process.env.PLAYWRIGHT_L4_RESEND_SINK_URL

function required(name, value) {
  if (!String(value || '').trim()) throw new Error(`${name} ontbreekt voor L4-02`)
  return String(value).trim()
}

async function registerAndCompleteWatInhuis(page, email, accountPassword, householdName) {
  // The one-screen quick start creates account and configured household atomically.
  // Preserve this P0 journey after the optional store-connection step.
  await page.goto('/registreren')
  await expect(page.getByTestId('register-page')).toBeVisible()
  await expect(page.getByTestId('register-password-repeat')).toHaveCount(0)
  await expect(page.getByTestId('register-quick-start-defaults')).toContainText('Wat Inhuis · Aantallen · Alleen')
  await page.getByTestId('register-email').fill(email)
  await page.getByTestId('register-password').fill(accountPassword)
  await page.getByTestId('register-household-name').fill(householdName)
  const responsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/auth/register'
    && response.request().method() === 'POST'
  ))
  await page.getByTestId('register-submit').click()
  const response = await responsePromise
  expect(response.status()).toBe(201)
  const registration = await response.json()
  expect(registration.onboarding?.onboarding_status).toBe('completed')
  expect(registration.onboarding?.primary_use_case).toBe('wat_inhuis')
  expect(registration.onboarding?.household_usage_mode).toBe('alone')
  expect(registration.onboarding?.household_name).toBe(householdName)
  expect(registration.onboarding?.product_configuration?.inventory_tracking_level).toBe('quantity')
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  // The household journey must use the PO-approved independent store choice
  // instead of the now-retired three-arrow/settings overview walkthrough.
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  await expect(page.getByTestId('receipt-connections-overview')).toHaveCount(0)
  await expect(page.getByTestId('onboarding-store-arrow')).toHaveCount(0)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  for (const store of ['ah', 'jumbo', 'lidl']) {
    const row = page.getByTestId(`onboarding-store-row-${store}`)
    await expect(row).toBeVisible()
    await expect(row).toHaveAttribute('data-result', 'neutral')
    await expect(page.getByTestId(`onboarding-select-${store}`)).not.toBeChecked()
    // The store name is the semantic row header (th); two data cells follow.
    await expect(row.locator('th, td')).toHaveCount(3)
  }
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.getByTestId('onboarding-stores-later').click()
  // PO-approved onboarding ends directly on the dashboard without the retired guide.
  await expect(page).toHaveURL(/\/home$/)
  await expect(page.getByTestId('first-use-dashboard-guide')).toHaveCount(0)
}

async function readSession(page) {
  const response = await page.request.get('/api/session')
  expect(response.ok()).toBeTruthy()
  return response.json()
}

async function switchHouseholdAndWait(page, switcher, label, expectedHouseholdId) {
  const expectedId = String(expectedHouseholdId || '').trim()
  expect(expectedId).not.toBe('')

  // Header uses the real POST status, refreshes the session and hard-navigates
  // to /home. Chromium may discard that completed POST body at navigation.
  // Verify the exact submitted ID and status, then the live session and the
  // rendered selection after navigation, rather than a discarded transport body.
  const switchResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/session/household'
    && response.request().method() === 'POST'
  )).then((response) => {
    expect(response.status()).toBe(200)
    expect(response.request().postDataJSON()).toEqual({ household_id: expectedId })
  })

  await Promise.all([
    switchResponsePromise,
    chooseInhuisOption(switcher, { label }),
  ])
  await expect(page).toHaveURL(/\/home$/)

  await expect.poll(async () => {
    const response = await page.request.get('/api/session')
    if (!response.ok()) return ''
    const session = await response.json()
    return String(session?.active_household_id || '')
  }, { timeout: 12_000 }).toBe(expectedId)
  await expect(page.getByTestId('household-switcher')).toHaveAttribute('data-select-value', expectedId)
}

test('L4-02 admin invite -> accept -> permissions -> household switch -> isolation', async ({ browser, request }, testInfo) => {
  const expectedAdminEmail = required('PLAYWRIGHT_L4_MEMBERSHIP_ADMIN_EMAIL', adminEmail).toLowerCase()
  const expectedMemberEmail = required('PLAYWRIGHT_L4_MEMBERSHIP_MEMBER_EMAIL', memberEmail).toLowerCase()
  const accountPassword = required('PLAYWRIGHT_L4_MEMBERSHIP_PASSWORD', password)
  const expectedAdminHousehold = required('PLAYWRIGHT_L4_MEMBERSHIP_ADMIN_HOUSEHOLD', adminHousehold)
  const expectedMemberHousehold = required('PLAYWRIGHT_L4_MEMBERSHIP_MEMBER_HOUSEHOLD', memberHousehold)
  const sinkUrl = required('PLAYWRIGHT_L4_RESEND_SINK_URL', resendSinkUrl)
  const baseURL = required('PLAYWRIGHT_BASE_URL', testInfo.project.use.baseURL)

  const adminContext = await browser.newContext({ baseURL })
  const memberContext = await browser.newContext({ baseURL })
  const adminPage = await adminContext.newPage()
  const memberPage = await memberContext.newPage()

  try {
    await registerAndCompleteWatInhuis(adminPage, expectedAdminEmail, accountPassword, expectedAdminHousehold)
    const adminSessionBeforeInvite = await readSession(adminPage)
    expect(adminSessionBeforeInvite.role).toBe('admin')
    expect(adminSessionBeforeInvite.active_household_name).toBe(expectedAdminHousehold)

    await registerAndCompleteWatInhuis(memberPage, expectedMemberEmail, accountPassword, expectedMemberHousehold)
    const memberOwnSession = await readSession(memberPage)
    expect(memberOwnSession.role).toBe('admin')
    expect(memberOwnSession.active_household_name).toBe(expectedMemberHousehold)
    expect(memberOwnSession.active_household_id).not.toBe(adminSessionBeforeInvite.active_household_id)

    await adminPage.goto('/instellingen/huishouden')
    await expect(adminPage.getByTestId('household-settings-page')).toBeVisible()
    await expect(adminPage.getByTestId('household-invitation-email-input')).toHaveCount(0)
    await adminContext.grantPermissions(['clipboard-read', 'clipboard-write'])
    await expect(adminPage.getByTestId('household-invitation-submit')).toBeEnabled()

    const invitationResponsePromise = adminPage.waitForResponse((response) => (
      response.url().includes('/api/household/invitations')
      && response.request().method() === 'POST'
    ))
    await adminPage.getByTestId('household-invitation-submit').click()
    const invitationResponse = await invitationResponsePromise
    expect(invitationResponse.status()).toBe(201)
    const invitationPayload = await invitationResponse.json()
    expect(invitationResponse.request().postDataJSON()).toEqual({ link_only: true })
    expect(invitationPayload.delivery).toBeUndefined()
    expect(invitationPayload.invitation.invitee_email).toBeNull()
    await expect(adminPage.getByTestId('household-invitations-list')).toContainText('Uitnodigingslink')
    await expect(adminPage.getByTestId('household-invitations-list')).toContainText('In afwachting')

    const rawToken = invitationPayload.invitation_token
    expect(rawToken).toMatch(/^[A-Za-z0-9_-]{43}$/)
    const expectedLink = new URL(`/uitnodiging/${rawToken}`, 'https://inhuis.example.test').href
    await expect(adminPage.getByTestId('household-invitation-link')).toHaveValue(expectedLink)
    await expect(adminPage.getByTestId('household-invitation-hyperlink')).toHaveAttribute('href', expectedLink)
    // HTTP Compose endpoints are not secure contexts: exercise the visible fallback there.
    // The secure-context authorization browser test separately verifies real clipboard writes.
    if (await adminPage.evaluate(() => Boolean(navigator.clipboard?.readText))) {
      await expect.poll(() => adminPage.evaluate(() => navigator.clipboard.readText())).toBe(expectedLink)
    } else {
      await expect(adminPage.getByTestId('household-invitation-link')).toHaveValue(expectedLink)
      await expect(adminPage.getByTestId('app-feedback-error')).toContainText('Kopieer de getoonde link handmatig.')
    }
    const mailResponse = await request.get(`${sinkUrl}/latest`)
    expect(mailResponse.status()).toBe(404)
    const acceptedInvitationTokenHash = createHash('sha256')
      .update(rawToken.trim(), 'utf8')
      .digest('hex')
    writeFileSync(
      'p0-l4-02-invitation-token-hash.txt',
      `${acceptedInvitationTokenHash}\n`,
      'utf8',
    )

    // Exercise the same token against the isolated HTTP Compose runtime; the
    // published HTTPS origin is asserted separately above, not contacted in CI.
    await memberPage.goto(new URL(expectedLink).pathname)
    await expect(memberPage.getByTestId('invitation-acceptance-page')).toBeVisible()
    await expect(memberPage.getByTestId('invitation-authenticated-actions')).toBeVisible()
    const invitedHousehold = memberPage.getByTestId('invitation-household-readonly')
    await expect(invitedHousehold).toBeVisible()
    await expect(invitedHousehold).toHaveValue(expectedAdminHousehold)
    await expect(invitedHousehold).not.toBeEditable()
    await expect(invitedHousehold).toHaveAttribute('aria-readonly', 'true')

    const acceptResponsePromise = memberPage.waitForResponse((response) => (
      response.url().includes('/api/household/invitations/accept/')
      && response.request().method() === 'POST'
    ))
    await memberPage.getByTestId('invitation-accept-current').click()
    const acceptResponse = await acceptResponsePromise
    expect(acceptResponse.ok()).toBeTruthy()
    expect(await acceptResponse.json()).toMatchObject({ store_onboarding_required: false })
    await expect(memberPage).toHaveURL(/\/home$/)
    await expect(memberPage.getByTestId('store-onboarding-selection')).toHaveCount(0)
    const personal = await memberPage.request.get('/api/onboarding/stores')
    // An existing account must not acquire a new personal onboarding run.
    if (personal.ok()) {
      const progress = await personal.json()
      expect(Boolean(progress.personal && progress.pending)).toBe(false)
    } else {
      expect(personal.status()).toBe(403)
    }

    const memberInAdminHousehold = await readSession(memberPage)
    expect(memberInAdminHousehold.role).toBe('member')
    expect(memberInAdminHousehold.active_household_name).toBe(expectedAdminHousehold)

    await memberPage.goto('/instellingen/huishouden')
    await expect(memberPage).toHaveURL(/\/instellingen\/huishouden$/)
    await expect(memberPage.getByTestId('household-settings-page')).toBeVisible()
    await expect(memberPage.getByTestId('household-name-input')).toBeDisabled()
    await expect(memberPage.getByTestId('household-invitations-section')).toHaveCount(0)
    await expect(memberPage.getByTestId(`household-role-label-${expectedAdminEmail}`)).toHaveText('Beheerder')

    const switcherInAdminHousehold = memberPage.getByTestId('household-switcher')
    await expect(switcherInAdminHousehold).toBeVisible()
    await expect((await openInhuisSelect(switcherInAdminHousehold)).getByRole('option')).toHaveCount(2)
    await switchHouseholdAndWait(
      memberPage,
      switcherInAdminHousehold,
      expectedMemberHousehold,
      memberOwnSession.active_household_id,
    )

    const memberBackInOwnHousehold = await readSession(memberPage)
    expect(memberBackInOwnHousehold.role).toBe('admin')
    expect(memberBackInOwnHousehold.active_household_name).toBe(expectedMemberHousehold)

    await memberPage.goto('/instellingen/huishouden')
    await expect(memberPage.getByTestId('household-settings-page')).toBeVisible()
    await expect(memberPage.getByTestId('household-invitation-submit')).toBeEnabled()
    await expect(memberPage.getByTestId('household-invitation-email-input')).toHaveCount(0)
    await expect(memberPage.getByTestId(`household-member-${expectedMemberEmail}`)).toBeVisible()
    await expect(memberPage.getByTestId(`household-member-${expectedAdminEmail}`)).toHaveCount(0)

    const switcherInOwnHousehold = memberPage.getByTestId('household-switcher')
    await expect(switcherInOwnHousehold).toBeVisible()
    await switchHouseholdAndWait(
      memberPage,
      switcherInOwnHousehold,
      expectedAdminHousehold,
      adminSessionBeforeInvite.active_household_id,
    )

    const memberBackInAdminHousehold = await readSession(memberPage)
    expect(memberBackInAdminHousehold.role).toBe('member')
    expect(memberBackInAdminHousehold.active_household_name).toBe(expectedAdminHousehold)

    await adminPage.reload()
    await expect(adminPage.getByTestId('household-invitations-list')).toContainText(expectedMemberEmail)
    await expect(adminPage.getByTestId('household-invitations-list')).toContainText('Geaccepteerd')

    const replay = await memberPage.request.get(`/api/household/invitations/accept/${rawToken}`)
    expect(replay.status()).toBe(409)
    // A second invitation is accepted by a brand-new account, rather than a
    // previously registered member. This closes the missing browser chain:
    // link -> registration -> live cookie -> personal AH/Jumbo/Lidl choice.
    const invitedEmail = expectedMemberEmail.replace('@', '+invitation-onboarding@')
    const newInvitationResponsePromise = adminPage.waitForResponse(response => (
      response.url().includes('/api/household/invitations')
      && response.request().method() === 'POST'
    ))
    await adminPage.getByTestId('household-invitation-submit').click()
    const newInvitationResponse = await newInvitationResponsePromise
    expect(newInvitationResponse.status()).toBe(201)
    const newToken = (await newInvitationResponse.json()).invitation_token
    expect(newToken).toMatch(/^[A-Za-z0-9_-]{43}$/)

    const invitedContext = await browser.newContext({ baseURL })
    const invitedPage = await invitedContext.newPage()
    try {
      await invitedPage.goto('/uitnodiging/' + newToken)
      await expect(invitedPage.getByTestId('invitation-register-form')).toBeVisible()
      await expect(invitedPage.getByTestId('invitation-household-readonly')).toHaveValue(expectedAdminHousehold)
      await invitedPage.getByTestId('invitation-register-email').fill(invitedEmail)
      await invitedPage.getByTestId('invitation-register-password').fill(accountPassword)
      await invitedPage.getByTestId('invitation-register-password-repeat').fill(accountPassword)
      const registerResponsePromise = invitedPage.waitForResponse(response => (
        response.url().includes('/api/household/invitations/accept/' + newToken + '/register')
        && response.request().method() === 'POST'
      ))
      await invitedPage.getByTestId('invitation-register-submit').click()
      const registrationResponse = await registerResponsePromise
      expect(registrationResponse.status()).toBe(201)
      expect(await registrationResponse.json()).toMatchObject({
        store_onboarding_required: true,
        active_household_id: adminSessionBeforeInvite.active_household_id,
      })
      // The GET is real, using the Set-Cookie received by this new browser.
      const invitationSession = await readSession(invitedPage)
      expect(invitationSession.email).toBe(invitedEmail.toLowerCase())
      expect(invitationSession.role).toBe('member')
      expect(invitationSession.active_household_id).toBe(adminSessionBeforeInvite.active_household_id)
      await expect(invitedPage).toHaveURL(/\/onboarding\/winkels$/)
      await expect(invitedPage.getByTestId('store-onboarding-selection')).toBeVisible()
      await expect(invitedPage.getByTestId('store-onboarding-unavailable')).toHaveCount(0)
      for (const retailer of ['ah', 'jumbo', 'lidl']) {
        await expect(invitedPage.getByTestId('onboarding-select-' + retailer)).toBeVisible()
      }
      for (const path of [
        '/api/receipts/retailers/ah/status',
        '/api/receipts/retailers/lidl/import-window',
        '/api/receipts/retailers/personal-history/progress?provider=jumbo',
      ]) {
        const response = await invitedPage.request.get(path)
        expect(response.status(), path + ': ' + (await response.text()).slice(0, 300)).toBe(200)
      }
      // A reload mid-onboarding keeps the personal store choice available.
      // No core APIs are mutated directly: this authority uses browser UI only.
      await invitedPage.getByTestId('onboarding-store-row-lidl').locator('label').click()
      await expect(invitedPage.getByTestId('onboarding-select-lidl')).toBeChecked()
      await invitedPage.reload()
      await expect(invitedPage.getByTestId('store-onboarding-selection')).toBeVisible()
      // Unconfirmed checkboxes are deliberately local until the user confirms.
      await expect(invitedPage.getByTestId('onboarding-select-lidl')).not.toBeChecked()
      const laterResponsePromise = invitedPage.waitForResponse(response => (
        new URL(response.url()).pathname === '/api/onboarding/stores/selection'
        && response.request().method() === 'PUT'
      ))
      await invitedPage.getByTestId('onboarding-stores-later').click()
      const laterResponse = await laterResponsePromise
      expect(laterResponse.status()).toBe(200)
      expect((await laterResponse.json()).pending).toBe(false)
      await expect(invitedPage).toHaveURL(/\/home$/)
      await invitedPage.goto('/onboarding/winkels')
      await expect(invitedPage).toHaveURL(/\/home$/)
      // An invited regular member can change just the forecast horizon.
      const settingsPath = '/api/household/almost-out-settings'
      const beforeResponse = await invitedPage.request.get(settingsPath)
      expect(beforeResponse.status()).toBe(200)
      const before = await beforeResponse.json()
      expect(before.can_edit_prediction_days).toBe(true)
      expect(before.is_household_admin).toBe(false)
      const nextDays = before.prediction_days === 13 ? 14 : 13
      await invitedPage.goto('/bijna-op')
      await invitedPage.getByTestId('almost-out-prediction-edit').click()
      await invitedPage.getByTestId('almost-out-prediction-input').fill(String(nextDays))
      const saveTerm = invitedPage.waitForResponse(response => (
        new URL(response.url()).pathname === settingsPath + '/prediction-term'
        && response.request().method() === 'PATCH'
      ))
      await invitedPage.getByTestId('almost-out-prediction-save').click()
      expect((await saveTerm).status()).toBe(200)
      await expect(invitedPage.getByTestId('almost-out-prediction-current')).toContainText(nextDays + ' dagen')
      const after = await (await adminPage.request.get(settingsPath)).json()
      expect(after).toMatchObject({
        prediction_days: nextDays, prediction_enabled: before.prediction_enabled,
        shopping_days: before.shopping_days, policy_mode: before.policy_mode,
      })
      // Full settings management remains administrator-only.
      const forbidden = await invitedPage.request.put(settingsPath, { data: {
        prediction_days: nextDays, prediction_enabled: before.prediction_enabled,
        shopping_days: before.shopping_days, policy_mode: before.policy_mode,
      } })
      expect(forbidden.status()).toBe(403)
      await invitedPage.reload()
      await expect(invitedPage.getByTestId('almost-out-prediction-current')).toContainText(nextDays + ' dagen')
      await invitedPage.setViewportSize({ width: 390, height: 844 })
      await expect(invitedPage.getByTestId('almost-out-prediction-edit')).toBeVisible()

    } finally {
      await invitedContext.close()
    }

    console.log('P0_L4_02_MEMBERSHIP_SWITCH_BROWSER_GREEN')
  } finally {
    await adminContext.close()
    await memberContext.close()
  }
})
