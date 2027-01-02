import { chooseInhuisOption } from './helpers/inhuisSelect.js'
import { test, expect } from '@playwright/test'
import { attachConsoleErrorCollector, expectNoConsoleErrors } from './helpers/rezzervAssertions.js'

const MESSAGE = 'Alleen de beheerder is geautoriseerd voor deze functie.'
const HOUSEHOLD_ID = '1'

async function seedSession(page, permissions = {}, displayRole = 'member') {
  await page.route('**/api/session', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        user: { id: 'authorization-ui-test@rezzerv.local', email: 'authorization-ui-test@rezzerv.local' },
        user_id: 'authorization-ui-test@rezzerv.local',
        email: 'authorization-ui-test@rezzerv.local',
        active_household_id: HOUSEHOLD_ID,
        active_household_name: 'Testhuishouden',
        context_type: 'regular',
        role: displayRole,
        display_role: displayRole,
        permissions,
        supported_permissions: Object.keys(permissions),
        can_manage_member_permissions: Boolean(permissions['permissions.manage']),
        can_manage_members: Boolean(permissions['members.manage']),
        is_viewer: displayRole === 'viewer',
        is_platform_superuser: false,
        is_frontteam: false,
      }),
    })
  })
  // Keep the synthetic authenticated session consistent with the real API contract.
  // These two background requests otherwise reach the real cookie-protected API.
  await page.route('**/api/maintenance/status', async (route) => {
    expect(route.request().method()).toBe('GET')
    await route.fulfill({ status: 200, json: { state: 'normal', announcement: null } })
  })
  await page.route('**/api/session/heartbeat', async (route) => {
    expect(route.request().method()).toBe('POST')
    await route.fulfill({ status: 204 })
  })
  await page.route(/\/api\/session\/households(?:\?.*)?$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        active_household_id: HOUSEHOLD_ID,
        items: [{
          household_id: HOUSEHOLD_ID,
          household_name: 'Testhuishouden',
          context_type: 'regular',
          role: displayRole,
          display_role: displayRole,
        }],
      }),
    })
  })
  await page.route('**/api/action-buttons', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ items: [], welcome_text: 'Fijn dat je er weer bent.' }),
    })
  })
  await page.route('**/api/onboarding', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({}),
    })
  })
  await page.route('**/api/features', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({}),
    })
  })
}

async function dismissSuccessFeedback(page) {
  const overlay = page.getByTestId('app-feedback-success-overlay')
  await expect(overlay).toBeVisible()
  await page.getByTestId('app-feedback-success-ok-button').click()
  await expect(overlay).toHaveCount(0)
}

function householdPayload({ isAdmin = true, name = 'Testhuishouden' } = {}) {
  const members = [
    { email: 'admin@rezzerv.local', display_role: 'admin', is_current_user: true, can_remove: false },
    { email: 'lid@rezzerv.local', display_role: 'lid', is_current_user: false, can_remove: true },
  ]
  return { household_name: name, member_count: members.length, is_household_admin: isAdmin, members }
}

function authorizationPayload() {
  return {
    members: { household_id: HOUSEHOLD_ID, items: [
      { membership_id: 'membership-admin', email: 'admin@rezzerv.local', role_key: 'household.admin' },
      { membership_id: 'membership-member', email: 'lid@rezzerv.local', role_key: 'household.member' },
    ] },
    roles: { household_id: HOUSEHOLD_ID, items: [
      { role_key: 'household.member', name: 'Lid' },
      { role_key: 'household.admin', name: 'Beheerder' },
      { role_key: 'household.owner', name: 'Superuser' },
      { role_key: 'household.frontteam', name: 'Frontteamlid' },
    ] },
    permissions: { household_id: HOUSEHOLD_ID, items: [] },
  }
}

async function mockHouseholdScreen(page, { isAdmin = true, denyMutations = false } = {}) {
  const calls = { name: 0, add: 0, invite: 0, role: 0, remove: 0, forbidden: 0 }
  let currentName = 'Testhuishouden'
  let invitations = []
  const auth = authorizationPayload()
  const forbidden = async (route) => {
    calls.forbidden += 1
    await route.fulfill({ status: 403, contentType: 'application/json', body: JSON.stringify({ detail: 'Niet geautoriseerd' }) })
  }

  await page.route('**/api/household/members', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(householdPayload({ isAdmin, name: currentName })) })
      return
    }
    calls.add += 1
    if (denyMutations) return forbidden(route)
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(householdPayload({ isAdmin, name: currentName })) })
  })

  await page.route('**/api/household/name', async (route) => {
    calls.name += 1
    if (denyMutations) return forbidden(route)
    currentName = (await route.request().postDataJSON())?.name || currentName
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(householdPayload({ isAdmin, name: currentName })) })
  })

  await page.route('**/api/household/members/*', async (route) => {
    if (route.request().method() === 'DELETE') calls.remove += 1
    if (denyMutations) return forbidden(route)
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(householdPayload({ isAdmin, name: currentName })) })
  })

  await page.route('**/api/household/invitations', async (route) => {
    if (route.request().method() === 'POST') {
      calls.invite += 1
      if (denyMutations) return forbidden(route)
      const payload = await route.request().postDataJSON()
      expect(payload).toEqual({ link_only: true })
      const invitation = {
        id: 'invite-new',
        household_id: HOUSEHOLD_ID,
        invitee_email: null,
        role_key: 'household.member',
        status: 'pending',
        expires_at: '2026-08-31T07:00:00+00:00',
        delivery_status: 'disabled',
        delivery_attempt_count: 1,
        last_delivery_error: 'Uitnodigingsmail is uitgeschakeld.',
      }
      invitations = [invitation]
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: true,
          invitation,
          invitation_token: 'a'.repeat(43),
        }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ household_id: HOUSEHOLD_ID, items: invitations, total: invitations.length, invitation_base_url: 'https://inhuis.example.test' }),
    })
  })

  await page.route(`**/api/households/${HOUSEHOLD_ID}/authorization/members`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(auth.members) }))
  await page.route(`**/api/households/${HOUSEHOLD_ID}/authorization/roles`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(auth.roles) }))
  await page.route(`**/api/households/${HOUSEHOLD_ID}/authorization/permissions`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(auth.permissions) }))
  await page.route(`**/api/households/${HOUSEHOLD_ID}/authorization/members/*/role`, async (route) => {
    calls.role += 1
    if (denyMutations) return forbidden(route)
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }) })
  })

  return calls
}

test.describe('Autorisatiegestuurde disabled-state', () => {
  test('niet-geautoriseerde tegel blijft zichtbaar, blokkeert navigatie en toont uitleg', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedSession(page, { 'permissions.view': true })
    await page.goto('/instellingen')
    await expect(page.getByTestId('settings-page')).toBeVisible()

    const wrapper = page.locator('[data-authorization-message]').filter({ hasText: 'Artikelgroepen' })
    await expect(wrapper.getByText('Artikelgroepen', { exact: true })).toBeVisible()
    await expect(wrapper).toHaveAttribute('aria-label', MESSAGE)
    await wrapper.hover()
    await expect(wrapper.getByRole('tooltip')).toHaveText(MESSAGE)
    await wrapper.focus()
    await expect(wrapper.getByRole('tooltip')).toBeVisible()
    await wrapper.locator('a').click({ force: true })
    await expect(page).toHaveURL(/\/instellingen$/)
    await expectNoConsoleErrors(consoleErrors)
  })

  test('toegekende autorisatie laat normale navigatie toe', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedSession(page, { 'household_settings.view': true, 'permissions.view': true })
    await page.goto('/instellingen')
    const tile = page.getByText('Artikelgroepen', { exact: true })
    await expect(tile.locator('xpath=ancestor::a')).not.toHaveAttribute('aria-disabled', 'true')
    await tile.click()
    await expect(page).toHaveURL(/\/instellingen\/artikelgroepen$/)
    await expectNoConsoleErrors(consoleErrors)
  })

  test('beheerder kan naam, rol, uitnodiging en leden via actiebuttons muteren', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedSession(page, { 'household_settings.view': true, 'household_settings.manage': true, 'members.manage': true, 'roles.manage': true }, 'admin')
    const calls = await mockHouseholdScreen(page, { isAdmin: true })
    await page.goto('/instellingen/huishouden')

    await page.getByTestId('household-name-input').fill('Molenstraat 19 Driel')
    await page.getByTestId('household-name-save').click()
    await expect.poll(() => calls.name).toBe(1)
    await dismissSuccessFeedback(page)

    await chooseInhuisOption(page.getByTestId('household-role-select-lid@rezzerv.local'), 'household.admin')
    await expect.poll(() => calls.role).toBe(1)
    await dismissSuccessFeedback(page)

    await expect(page.getByTestId('household-invitation-email-input')).toHaveCount(0)
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    await expect(page.getByTestId('household-invitation-submit')).toBeEnabled()
    await page.getByTestId('household-invitation-submit').click()
    await expect.poll(() => calls.invite).toBe(1)
    await dismissSuccessFeedback(page)
    await expect(page.getByTestId('household-invitation-hyperlink')).toHaveAttribute('href', 'https://inhuis.example.test/uitnodiging/' + 'a'.repeat(43))

    await page.getByTestId('household-remove-lid@rezzerv.local').click()
    await page.getByTestId('household-remove-confirm').click()
    await expect.poll(() => calls.remove).toBe(1)
    await dismissSuccessFeedback(page)
    await expectNoConsoleErrors(consoleErrors)
  })

  test('niet-beheerder leest huishouden zonder mutatieknoppen en gemanipuleerde mutatie krijgt 403', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page)
    await seedSession(page, { 'permissions.view': true, 'household_settings.view': true }, 'member')
    const calls = await mockHouseholdScreen(page, { isAdmin: false, denyMutations: true })
    await page.goto('/instellingen/huishouden')

    await expect(page).toHaveURL(/\/instellingen\/huishouden$/)
    await expect(page.getByTestId('household-settings-page')).toBeVisible()
    await expect(page.getByTestId('household-name-input')).toBeDisabled()
    await expect(page.getByTestId('household-role-label-lid@rezzerv.local')).toHaveText('Gebruiker')
    await expect(page.getByTestId('household-role-select-lid@rezzerv.local')).toHaveCount(0)
    await expect(page.getByTestId('household-invitations-section')).toHaveCount(0)
    await expect(page.getByTestId('household-name-save')).toHaveCount(0)
    await expect(page.getByTestId('household-remove-lid@rezzerv.local')).toHaveCount(0)
    expect(calls.name + calls.add + calls.invite + calls.role + calls.remove).toBe(0)
    await expectNoConsoleErrors(consoleErrors)

    const status = await page.evaluate(async () => {
      const response = await fetch('/api/household/name', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'Ongeoorloofde wijziging' }),
      })
      return response.status
    })
    expect(status).toBe(403)
    expect(calls.forbidden).toBe(1)
  })

  test('gebruiker kan Functionaliteiten inzien maar niet configureren', async ({ page }) => {
    await seedSession(page, { 'household_settings.view': true }, 'member')
    await page.route('**/api/onboarding/capabilities', route => route.fulfill({ json: {
      household_id: HOUSEHOLD_ID, onboarding_status: 'completed',
      active_use_cases: ['wat_inhuis'], can_manage: false,
      product_configuration: {
        inventory_tracking_level: 'quantity', location_tracking_level: 'global',
        unpacking_enabled: false, shopping_enabled: true, almost_out_enabled: true,
        receipt_processing_enabled: true,
      },
    } }))
    await page.goto('/instellingen/mogelijkheden')
    await expect(page.getByTestId('settings-capabilities-page')).toBeVisible()
    await expect(page.getByTestId('capabilities-read-only')).toBeVisible()
    await expect(page.getByTestId('workflow-location-level')).toBeDisabled()
    await expect(page.getByTestId('workflow-preferences-save')).toBeDisabled()
    await expect(page.locator('[data-testid^="capability-add-"]')).toHaveCount(0)
  })

  test('gebruiker kan Artikelgroepen inzien en exporteren maar niet wijzigen', async ({ page }) => {
    await seedSession(page, { 'household_settings.view': true }, 'member')
    await page.route(/\/api\/article-groups(?:\?.*)?$/, route => route.fulfill({
      json: { items: [{ id: 'group-one', name: 'Koelkast' }] },
    }))
    await page.route(/\/api\/article-groups\/household-articles(?:\?.*)?$/, route => route.fulfill({
      json: { items: [{ id: 'article-one', article_name: 'Melk', article_group_id: 'group-one' }] },
    }))
    await page.route(/\/api\/households\/1\/articles\/inventory-handling\/read-batch$/, route => route.fulfill({
      json: { items: [{ id: 'article-one', default_inventory_handling: 'STOCK' }] },
    }))
    await page.goto('/instellingen/artikelgroepen')
    await expect(page.getByTestId('settings-article-groups-page')).toBeVisible()
    await expect(page.getByTestId('article-groups-read-only')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Toevoegen Artikelgroep' })).toBeDisabled()
    await expect(page.getByRole('button', { name: 'Exporteren' })).toBeVisible()
    await expect(page.locator('tbody .rz-inline-input').first()).toBeDisabled()
    await expect(page.locator('tbody .rz-select-field .rz-inline-input').first()).toBeDisabled()
  })

  test('gebruiker kan Locaties inzien en exporteren zonder mutatiebediening', async ({ page }) => {
    await seedSession(page, { 'household_settings.view': true }, 'member')
    await page.route('**/api/onboarding', route => route.fulfill({ json: {
      onboarding_status: 'completed',
      product_configuration: { inventory_tracking_level: 'quantity', location_tracking_level: 'global' },
    } }))
    await page.route('**/api/spaces', route => route.fulfill({
      json: { items: [{ id: 'space-one', naam: 'Keuken', active: true, sublocation_count: 0 }] },
    }))
    await page.goto('/instellingen/locaties')
    await expect(page.getByTestId('settings-locations-page')).toBeVisible()
    await expect(page.getByTestId('locations-read-only')).toBeVisible()
    await expect(page.getByLabel('Locatienaam Keuken')).toBeDisabled()
    await expect(page.getByTestId('new-main-location-row')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Exporteren' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Verwijderen' })).toBeDisabled()
  })
})
